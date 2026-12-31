#!/usr/bin/env python3
"""
abc_mixer.py — ABC Mixer: predictor de música ABC por MEZCLA DE CONTEXTOS
(context mixing) con viewpoints musicales y aritmética ENTERA
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
abc_predictor*.py usa un n-grama Witten-Bell + match model (o una GRU) sobre
caracteres. Dos carencias de ese diseño:
  [1] UN solo modelo de lenguaje: el estado del arte en compresión (PAQ, lpaq,
      cmix) MEZCLA muchos modelos de contexto con una red logística que se
      entrena en línea. Lo que un contexto no sabe, otro lo sabe.
  [2] El contexto son solo los últimos N caracteres. La música se predice mejor
      con VIEWPOINTS (Conklin & Witten; IDyOM): intervalo diatónico anterior,
      grado de escala respecto a la tónica de K:, posición en el compás y el
      compás ANTERIOR alineado. Son contextos invariantes a la transposición.
Además toda la cadena (contadores, tabla stretch/squash, mezclador, codificador)
es de enteros: emisor y receptor obtienen probabilidades IDÉNTICAS en cualquier
máquina (desaparece el aviso «misma máquina/versión de librerías»).

  Modelos mezclados (cada uno predice bit a bit, estilo lpaq):
    o1 o2 o3 o4 o6      orden-N de caracteres
    barpos              chars desde la última barra + último char
    prevbar             el char del compás anterior en la misma posición
    interval            último intervalo diatónico + token parcial
    interval2           los dos últimos intervalos + token parcial
    degree              grados de escala (rel. a K:) de las 2 últimas notas
    word                chars desde el último espacio
    match               modelo de coincidencia más larga (>=5 bytes)
  Mezclador: pesos seleccionados por (longitud de match, posición de bit).

Modos de uso
  bpc        fichero.abc [--no-music]   bits/carácter vs zlib/bz2/lzma
  compress   in.abc out.abcm            sin pérdidas (aritmético de 32 bits)
  decompress in.abcm out.abc
  surprise   fichero.abc                sorpresa (bits) por compás
  selftest                              ida y vuelta + determinismo + ablación
Solo biblioteca estándar. Pensado para ficheros pequeños/medios (Python puro).
"""
import argparse, bz2, lzma, math, random, struct, sys, zlib

# ───────────────────────── aritmética entera (estilo lpaq) ──────────────────
_SQ = [1, 2, 3, 6, 10, 16, 27, 45, 73, 120, 194, 310, 488, 747, 1101, 1546, 2047,
       2549, 2994, 3348, 3607, 3785, 3901, 3975, 4022, 4050, 4068, 4079, 4085,
       4089, 4092, 4093, 4094]

def squash(d):
    if d > 2047: return 4095
    if d < -2047: return 0
    w = d & 127
    i = (d >> 7) + 16
    return (_SQ[i] * (128 - w) + _SQ[i + 1] * w + 64) >> 7

def _mk_stretch():
    t, pi = [0] * 4096, 0
    for x in range(-2047, 2048):
        v = squash(x)
        for i in range(pi, v + 1): t[i] = x
        pi = v + 1
    for i in range(pi, 4096): t[i] = 2047
    return t
STRETCH = _mk_stretch()
LIMIT = 40
RATE = [int(65536 / (n + 1.5)) for n in range(LIMIT + 1)]

_LET = {c: i for i, c in enumerate("CDEFGAB")}

# ─────────────────────────────── el modelo ───────────────────────────────────
class CM:
    N_BASE = 5
    def __init__(s, music=True):
        s.music = music
        s.buf = bytearray()
        s.tab = {}
        s.c0, s.bitpos = 1, 0
        # estado musical
        s.line_start = 0; s.hdr = False
        s.tonic = 0
        s.last = []           # índices diatónicos absolutos de las últimas notas
        s.tok = b""           # bytes desde el último inicio de nota
        s.snap = ([], 0)
        s.bar_start = 0; s.prev_bar = b""; s.cur_bar = bytearray()
        s.word = b""
        # match
        s.mh = {}; s.mptr = 0; s.mlen = 0
        s.msm = [[32768, 0] for _ in range(32)]
        s.mpred = None
        self_n = s.N_BASE + 1 + (8 if music else 2)
        s.nin = self_n + 2
        s.w = [[(1 << 14)] * s.nin for _ in range(4 * 8)]
        s.slots = []; s.st = []; s.pr = 0; s.wsel = 0
        s._new_byte()

    # --- tracker musical
    def _feed(s, b):
        buf = s.buf; buf.append(b)
        if b == 10:                               # fin de línea
            if s.hdr:
                s.last, s.tonic = list(s.snap[0]), s.snap[1]
                line = bytes(buf[s.line_start:-1])
                if line[:2] == b"K:":
                    for ch in line[2:].decode("latin1"):
                        if ch in _LET: s.tonic = _LET[ch]; break
            s.line_start = len(buf); s.hdr = False; s.snap = (list(s.last), s.tonic)
        else:
            pos = len(buf) - 1 - s.line_start
            if pos == 1 and b == 58: s.hdr = True
        # compás
        if b in (124, 10):
            if s.cur_bar: s.prev_bar = bytes(s.cur_bar)
            s.cur_bar = bytearray()
        else:
            s.cur_bar.append(b)
        s.word = b"" if b in (32, 10) else (s.word + bytes([b]))[-8:]
        # notas
        ch = chr(b)
        if not s.hdr:
            if ch in "ABCDEFG" or ch in "abcdefg":
                idx = _LET[ch.upper()] + (7 if ch.islower() else 0)
                s.last = (s.last + [idx])[-3:]; s.tok = bytes([b])
            elif s.tok:
                if ch == ",": s.last[-1] -= 7
                elif ch == "'": s.last[-1] += 7
                s.tok = (s.tok + bytes([b]))[-4:]
        # match model
        if s.mlen > 0 and s.mptr < len(buf) - 1 and buf[s.mptr] == b:
            s.mlen += 1; s.mptr += 1
        else:
            s.mlen = 0
        if len(buf) >= 5:
            key = bytes(buf[-5:])
            if s.mlen == 0:
                p = s.mh.get(key)
                if p is not None:
                    s.mptr = p; s.mlen = 1
            s.mh[key] = len(buf)

    def _ivl(s, k=1):
        if len(s.last) < k + 1: return 99
        d = s.last[-k] - s.last[-k - 1]
        return max(-9, min(9, d))

    def _new_byte(s):
        b = s.buf; n = len(b)
        o = lambda k: bytes(b[-k:]) if n >= 1 else b""
        c = [o(1), o(2), o(3), o(4), o(6)]
        off = len(s.cur_bar)
        pb = s.prev_bar
        pa = pb[off:off + 2]
        last1 = o(1)
        if s.music:
            deg = tuple((x - s.tonic) % 7 for x in s.last[-2:])
            c += [(min(off, 31), last1), (pa, last1), (s._ivl(1), s.tok),
                  ((s._ivl(1), s._ivl(2)), s.tok[-1:]), (deg, s.tok[-2:]), (s.word,)]
        else:
            c += [(min(off, 31), last1), (s.word,)]
        c.append(())          # orden 0
        s.ctx = c
        s.mexp = s.buf[s.mptr] if (s.mlen > 0 and s.mptr < n) else None

    # --- predicción de un bit
    def p(s):
        tab, c0 = s.tab, s.c0
        slots, st = [], []
        for i, cx in enumerate(s.ctx):
            k = (i, cx, c0)
            sl = tab.get(k)
            if sl is None: sl = tab[k] = [32768, 0]
            slots.append(sl)
            st.append(STRETCH[sl[0] >> 4] if sl[1] else 0)
        # match
        s.mpred = None
        ml = 0
        if s.mexp is not None:
            e = s.mexp | 256
            if (e >> (8 - s.bitpos)) == c0:
                bit = (e >> (7 - s.bitpos)) & 1
                ml = min(s.mlen, 15)
                s.mpred = (bit, ml)
                m = STRETCH[s.msm[ml][0] >> 4]
                st.append(m if bit else -m)
            else:
                st.append(0)
        else:
            st.append(0)
        st.append(256)                                    # sesgo
        mb = 0 if ml == 0 else (1 if ml < 8 else (2 if ml < 15 else 3))
        s.wsel = mb * 8 + s.bitpos
        w = s.w[s.wsel]
        dot = 0
        for i in range(len(st)): dot += w[i] * st[i]
        pr = squash(max(-2047, min(2047, dot >> 16)))
        s.slots, s.st, s.pr = slots, st, pr
        return min(4095, max(1, pr))

    def update(s, y):
        err = ((y << 12) - s.pr) * 7
        w, st = s.w[s.wsel], s.st
        for i in range(len(st)): w[i] += (st[i] * err + 0x8000) >> 16
        tgt = y << 16
        for sl in s.slots:
            n = sl[1]
            v = sl[0] + (((tgt - sl[0]) * RATE[n]) >> 16)
            sl[0] = max(32, min(65503, v))
            if n < LIMIT: sl[1] = n + 1
        if s.mpred is not None:
            bit, ml = s.mpred
            m = s.msm[ml]
            m[0] = max(32, min(65503, m[0] + ((((1 << 16) if bit == y else 0) - m[0]) >> 5)))
        s.c0 = (s.c0 << 1) | y; s.bitpos += 1
        if s.bitpos == 8:
            byte = s.c0 & 255
            s.c0, s.bitpos = 1, 0
            s._feed(byte); s._new_byte()

# ───────────────────────────── codificador aritmético ────────────────────────
M32 = 0xFFFFFFFF
def compress(data, music=True, costs=None):
    m = CM(music)
    out = bytearray(struct.pack(">I", len(data)))
    x1, x2 = 0, M32
    for byte in data:
        for i in range(7, -1, -1):
            y = (byte >> i) & 1
            p = m.p()
            if costs is not None:
                costs.append(-math.log2((p if y else 4096 - p) / 4096.0))
            xm = x1 + ((x2 - x1) >> 12) * p
            if y: x2 = xm
            else: x1 = xm + 1
            m.update(y)
            while ((x1 ^ x2) & 0xFF000000) == 0:
                out.append(x2 >> 24)
                x1 = (x1 << 8) & M32; x2 = ((x2 << 8) & M32) | 255
    out += struct.pack(">I", x1)
    return bytes(out)

def decompress(blob, music=True):
    n = struct.unpack(">I", blob[:4])[0]
    m = CM(music)
    pos = 4
    def nb():
        nonlocal pos
        v = blob[pos] if pos < len(blob) else 0
        pos += 1; return v
    x = 0
    for _ in range(4): x = (x << 8) | nb()
    x1, x2 = 0, M32
    out = bytearray()
    for _ in range(n):
        c = 0
        for _ in range(8):
            p = m.p()
            xm = x1 + ((x2 - x1) >> 12) * p
            y = 1 if x <= xm else 0
            if y: x2 = xm
            else: x1 = xm + 1
            m.update(y); c = (c << 1) | y
            while ((x1 ^ x2) & 0xFF000000) == 0:
                x1 = (x1 << 8) & M32; x2 = ((x2 << 8) & M32) | 255
                x = ((x << 8) & M32) | nb()
        out.append(c)
    return bytes(out)

# ─────────────────────────────────── CLI ─────────────────────────────────────
def report(data, music=True):
    c = compress(data, music)
    n = len(data)
    rows = [("abc_mixer" + ("" if music else " (sin viewpoints)"), len(c)),
            ("zlib -9", len(zlib.compress(data, 9))), ("bz2 -9", len(bz2.compress(data, 9))),
            ("lzma", len(lzma.compress(data, preset=9 | lzma.PRESET_EXTREME)))]
    return n, rows

def synth_abc(n_tunes=12, seed=0):
    r = random.Random(seed); out = []
    for t in range(n_tunes):
        key = r.choice(["G", "D", "Am", "C"])
        out.append(f"X:{t+1}\nT:Tune {t+1}\nM:4/4\nL:1/8\nK:{key}")
        scale = "GABcdefg" if key in "GD" else "ABcdefga"
        def bar(): return "".join(r.choice(scale) + r.choice(["", "2", ""]) for _ in range(6)) + r.choice(["AB", "cd"])
        A = [bar() for _ in range(4)]; B = [bar() for _ in range(4)]
        form = A + A + B + A
        out.append("|".join(form[:4]) + "|\n" + "|".join(form[4:8]) + "|\n" + "|".join(form[8:12]) + "|\n" + "|".join(form[12:]) + "|")
    return ("\n".join(out) + "\n").encode()

def selftest():
    data = synth_abc()
    blob = compress(data)
    assert decompress(blob) == data, "ida y vuelta falla"
    assert compress(data) == blob, "no determinista"
    nm, rows0 = report(data, music=False)
    n, rows = report(data, music=True)
    print(f"entrada: {n} bytes")
    for (a, b), (c, d) in zip(rows, rows0):
        pass
    for name, sz in rows: print(f"  {name:<28} {sz:>7} B  {8*sz/n:6.3f} bpc")
    print(f"  {rows0[0][0]:<28} {rows0[0][1]:>7} B  {8*rows0[0][1]/n:6.3f} bpc")
    assert rows[0][1] < rows[1][1], "debe batir a zlib"
    print("selftest OK (ida y vuelta, determinismo, < zlib)")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for c in ("bpc", "surprise"):
        p = sp.add_parser(c); p.add_argument("file"); p.add_argument("--no-music", action="store_true")
    for c in ("compress", "decompress"):
        p = sp.add_parser(c); p.add_argument("inp"); p.add_argument("out"); p.add_argument("--no-music", action="store_true")
    sp.add_parser("selftest")
    a = ap.parse_args()
    if a.cmd == "selftest": return selftest()
    music = not getattr(a, "no_music", False)
    if a.cmd == "bpc":
        data = open(a.file, "rb").read(); n, rows = report(data, music)
        for name, sz in rows: print(f"{name:<28} {sz:>8} B  {8*sz/n:6.3f} bpc")
    elif a.cmd == "compress":
        data = open(a.inp, "rb").read(); open(a.out, "wb").write(compress(data, music))
    elif a.cmd == "decompress":
        open(a.out, "wb").write(decompress(open(a.inp, "rb").read(), music))
    elif a.cmd == "surprise":
        data = open(a.file, "rb").read(); costs = []; compress(data, music, costs)
        bar, bits, pos = 1, 0.0, 0
        for line in data.splitlines(keepends=True):
            k0, pos = pos, pos + len(line)
            if line[:1].isalpha() and line[1:2] == b":" or line.startswith(b"%"): continue   # cabeceras
            start = 0
            for k, b in enumerate(line):
                bits += sum(costs[8 * (k0 + k):8 * (k0 + k) + 8])
                if b in (124, 10) or k == len(line) - 1:
                    if line[start:k + 1].strip(b" \t\r\n|:[]"):
                        print(f"compás {bar:4d}  {bits:7.1f} bits"); bar += 1; bits = 0.0
                    start = k + 1

if __name__ == "__main__":
    main()
