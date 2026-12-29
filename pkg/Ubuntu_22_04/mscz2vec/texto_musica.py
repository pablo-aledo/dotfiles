#!/usr/bin/env python3
"""texto_musica.py — texto <-> melodía, con paridad por bloques.

  compose "texto" -o obra.mid [--block word|sentence] [--redundancy 0.8 | --bars N] [--style 0-3]
  recover obra.mid            (no necesita parámetros)
  read obra.mid               lectura libre de cualquier melodía (aproximada)
  eval                        mide similitud y tolerancia a errores

Un compás (4/4, rejilla de corcheas) = un byte. Cada bloque (palabra o frase) es
[cabecera: k, p, 2 de paridad][k bytes: texto comprimido + CRC][p bytes de paridad].
Los bloques iguales suenan igual si coinciden el estilo y la redundancia.
Un bloque irrecuperable sale como […] sin arrastrar a los demás.
El estilo sale de un SimHash del texto y se detecta al recuperar.
Depende de: mido, numpy, reedsolo.
"""
import argparse, collections, difflib, functools, hashlib, heapq, random, re, sys, zlib
import mido, numpy as np
from reedsolo import RSCodec, ReedSolomonError

# ── compresor fijo: Huffman de orden 1 ─────────────────────────────────────
SAMPLE = """el gato duerme en la ventana mientras llueve sobre la ciudad. La música es una forma
de ordenar el tiempo, y cada persona la escucha de manera distinta. Cuando llegamos a casa,
los niños ya estaban dormidos; nadie quiso despertarlos. ¿Puedes decirme qué hora es? No lo sé,
pero creo que todavía es temprano. El programa lee un texto, lo convierte en notas y después
recupera el mensaje original. Había una vez un pequeño pueblo junto al río, donde vivían
pescadores, artesanos y algún que otro poeta. ¡Qué alegría verte otra vez! Mañana iremos
al mercado para comprar fruta, pan y queso. La información, como el agua, busca su camino."""
ESC, END = "\x00", "\x01"
ALPHA = sorted(set(SAMPLE.replace("\n", " ") + "kwxzKWXZ0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ()-:,;.!?¡¿\"'")) + [ESC, END]
UNI = collections.Counter(SAMPLE.replace("\n", " "))
BI = collections.defaultdict(collections.Counter)
for a, b in zip(" " + SAMPLE, SAMPLE.replace("\n", " ")):
    BI[a][b] += 1

@functools.lru_cache(maxsize=None)
def table(prev):
    """Código Huffman del carácter siguiente a prev."""
    heap = []
    for i, c in enumerate(ALPHA):
        w = 0.05 + UNI[c] / 20 + 4 * BI.get(prev, {}).get(c, 0) + (2 if c == END else 0)
        heapq.heappush(heap, (w, i, {c: ""}))
    n = len(heap)
    while len(heap) > 1:
        a, b = heapq.heappop(heap), heapq.heappop(heap)
        heapq.heappush(heap, (a[0] + b[0], n, {**{k: "0" + v for k, v in a[2].items()},
                                               **{k: "1" + v for k, v in b[2].items()}}))
        n += 1
    return heap[0][2]

def pack(text):
    out = bytearray()
    for seg in re.findall(r"[^.!?;\n]*[.!?;\n]+\s*|[^.!?;\n]+$", text):
        bits, prev = "", " "
        for ch in seg:
            code = table(prev)
            if ch in code and ch not in (ESC, END):
                bits += code[ch]
            else:
                bits += code[ESC] + format(ord(ch), "021b")
            prev = ch
        bits += table(prev)[END]
        bits += "1" * (-len(bits) % 8)
        out += int(bits, 2).to_bytes(len(bits) // 8, "big")
    return bytes(out)

def unpack(data):
    bits = "".join(format(b, "08b") for b in data)
    pos, out = 0, ""
    while pos < len(bits):
        prev = " "
        while True:
            inv = {v: k for k, v in table(prev).items()}
            cur = ""
            while cur not in inv:
                if pos >= len(bits):
                    return out
                cur += bits[pos]; pos += 1
            ch = inv[cur]
            if ch == END:
                break
            if ch == ESC:
                ch = chr(int(bits[pos:pos + 21], 2)); pos += 21
            out += ch; prev = ch
        pos += -pos % 8
    return out

# ── estilos y libro de compases ────────────────────────────────────────────
STYLES = [  # nombre, escala, pesos de duración en corcheas (1,2,3,4)
    ("mayor cantabile", (0, 2, 4, 5, 7, 9, 11), (3, 6, 1, 2)),
    ("dórico danzante", (0, 2, 3, 5, 7, 9, 10), (8, 3, 1, 1)),
    ("pentatónico", (0, 2, 4, 7, 9), (4, 5, 2, 1)),
    ("frigio solemne", (0, 1, 3, 5, 7, 8, 10), (2, 5, 2, 4)),
]
DEGREES = 10

def pitch(style, deg):
    scale = STYLES[style][1]
    return 60 + 12 * (deg // len(scale)) + scale[deg % len(scale)]

def features(bar):
    """bar: {corchea: grado}, con la 0 presente -> (altura por corchea, ataques)."""
    held, cur = [], bar.get(0, 0)
    for s in range(8):
        cur = bar.get(s, cur); held.append(cur)
    return np.array(held), np.array([s in bar for s in range(8)])

@functools.lru_cache(maxsize=None)
def codebook(style):
    """256 compases plausibles, elegidos para parecerse lo menos posible."""
    rng = random.Random(1000 + style)
    weights = STYLES[style][2]
    bars = []
    for _ in range(12000):
        s, d, bar = 0, rng.choice((0, 2, 4, 3, 5, 7)), {}
        while s < 8:
            bar[s] = d
            s += rng.choices((1, 2, 3, 4), weights)[0]
            moves = [m for m in range(-4, 5) if 0 <= d + m < DEGREES]
            d += rng.choices(moves, [(0.15, 1, .35, .12, .06)[abs(m)] for m in moves])[0]
        bars.append(bar)
    H = np.array([features(b)[0] for b in bars]); O = np.array([features(b)[1] for b in bars])
    chosen, best = [0], np.full(len(bars), 99.0)
    while len(chosen) < 256:
        i = chosen[-1]
        best = np.minimum(best, (H != H[i]).sum(1) + 0.5 * (O != O[i]).sum(1))
        chosen.append(int(best.argmax()))
    return [bars[i] for i in chosen], H[chosen], O[chosen]

def simhash(text):
    t = " ".join(re.findall(r"\w+", text.lower()))
    v = np.zeros(64)
    for i in range(max(1, len(t) - 3)):
        h = int.from_bytes(hashlib.sha256(t[i:i + 4].encode()).digest()[:8], "big")
        v += np.array([1 if h >> k & 1 else -1 for k in range(64)])
    return sum(1 << k for k in range(64) if v[k] > 0)

# ── componer y recuperar ───────────────────────────────────────────────────
HEAD = 4   # compases de cabecera por bloque: k, p y 2 de paridad

def split(text, block):
    if block == "word":
        return re.findall(r"\s*\S+\s*", text)
    return re.findall(r"[^.!?;\n]*[.!?;\n]+\s*|[^.!?;\n]+$", text)

def encode(text, block="word", redundancy=0.8, bars=None, style=None):
    """-> (símbolos, estilo, ppm, [(inicio, fin) de cada bloque])"""
    blocks = []
    for seg in split(text, block):
        data = pack(seg)
        blocks.append(data + bytes([zlib.crc32(data) & 255]))
    if not blocks:
        raise ValueError("texto vacío")
    ks = [len(b) for b in blocks]
    if max(ks) > 255:
        raise ValueError("bloque demasiado largo: usa --block word")
    if bars is None:
        if redundancy < 0:
            raise ValueError("--redundancy no puede ser negativa")
        ps = [min(255 - k, round(redundancy * k)) for k in ks]
    else:
        extra = bars - HEAD * len(ks) - sum(ks)
        room = sum(255 - k for k in ks)
        if not 0 <= extra <= room:
            low = HEAD * len(ks) + sum(ks)
            raise ValueError(f"--bars debe estar entre {low} y {low + room} para este texto")
        ps = [0] * len(ks)
        for _ in range(extra):    # al bloque proporcionalmente menos protegido
            i = min((i for i in range(len(ks)) if ks[i] + ps[i] < 255), key=lambda i: (ps[i] + 1) / ks[i])
            ps[i] += 1
    syms, spans = [], []
    for b, k, p in zip(blocks, ks, ps):
        start = len(syms)
        syms += list(RSCodec(2).encode(bytes([k, p])))
        syms += list(RSCodec(p).encode(b) if p else b)
        spans.append((start, len(syms)))
    h = simhash(text)
    return syms, h % 4 if style is None else style, 84 + 6 * (h >> 2 & 7), spans

def to_notes(symbols, style):
    """[(inicio en pulsos, altura)]"""
    book = codebook(style)[0]
    return [(4 * i + s / 2, pitch(style, d)) for i, b in enumerate(symbols) for s, d in sorted(book[b].items())]

def save(path, notes, bpm, bars):
    mid = mido.MidiFile(ticks_per_beat=480)
    mel = []
    for k, (t, p) in enumerate(notes):
        end = notes[k + 1][0] if k + 1 < len(notes) else 4 * bars
        mel += [(t, "note_on", p, 85), (end - 0.02, "note_off", p, 0)]
    bass = []
    for i in range(bars):   # pedal fijo tónica/quinta; el decodificador lo ignora
        p = 36 if i % 4 != 2 else 43
        bass += [(4 * i, "note_on", p, 45), (4 * i + 3.9, "note_off", p, 0)]
    for ch, events in enumerate((mel, bass)):
        track, last = mido.MidiTrack(), 0
        if ch == 0:
            track.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm)))
        for t, kind, p, vel in sorted(events):
            tick = round(t * 480)
            track.append(mido.Message(kind, channel=ch, note=p, velocity=vel, time=tick - last)); last = tick
        mid.tracks.append(track)
    mid.save(path)

def load(path):
    mid = mido.MidiFile(path)
    notes = []
    for track in mid.tracks:
        t = 0
        for m in track:
            t += m.time
            if m.type == "note_on" and m.velocity > 0 and m.channel != 9 and m.note >= 55:
                notes.append((t / mid.ticks_per_beat, m.note))
    return sorted(notes)

def quantize(notes):
    """Corcheas, siguiendo pequeñas desviaciones de tiempo y tempo."""
    ref, period, slot, out = notes[0][0], 0.5, 0, {}
    for t, p in notes:
        k = max(0, round((t - ref) / period))
        err = t - (ref + k * period)
        ref += k * period + 0.3 * err
        if k:
            period = min(0.55, max(0.45, period + 0.05 * err / k))
        slot += k
        out.setdefault(slot, p)
    return out

def read_free(notes):
    """Lee cualquier melodía como texto, sin cabeceras, paridad ni CRC.
    Espera notas entre Do4 y Mi5 aprox.; las de fuera se ajustan al extremo."""
    grid = quantize(notes)
    nbars = max(grid) // 8 + 1
    best = None
    for style in range(4):
        _, H, O = codebook(style)
        degs = [pitch(style, d) for d in range(DEGREES)]
        g = {s: min(range(DEGREES), key=lambda d: abs(degs[d] - p)) for s, p in grid.items()}
        syms, cost, prev = [], 0.0, 0
        for i in range(nbars):
            h, o = features({0: prev, **{s: g[8 * i + s] for s in range(8) if 8 * i + s in g}})
            dist = (H != h).sum(1) + 0.5 * (O != o).sum(1)
            syms.append(int(dist.argmin())); cost += float(dist.min()); prev = h[-1]
        if best is None or cost < best[0]:
            best = (cost, style, syms)
    cost, style, syms = best
    bits = "".join(f"{b:08b}" for b in syms)
    pos, prev, out = 0, " ", ""
    while True:
        inv = {v: k for k, v in table(prev).items()}
        cur = ""
        while cur not in inv and pos < len(bits):
            cur += bits[pos]; pos += 1
        if cur not in inv:
            return out, style, cost / nbars
        ch = inv[cur]
        if ch in (ESC, END):
            prev = " "
        else:
            out += ch; prev = ch

def decode(notes):
    grid = quantize(notes)
    best = None
    for style in range(4):
        _, H, O = codebook(style)
        degs = [pitch(style, d) for d in range(DEGREES)]
        for shift in (0, 1, 2):     # por si faltan las primeras notas
            g = {s + shift: min(range(DEGREES), key=lambda d: abs(degs[d] - p)) for s, p in grid.items()}
            nbars = max(g) // 8 + 1
            syms, erased, cost, prev = [], [], 0.0, 0
            for i in range(nbars):
                bar = {s: g[8 * i + s] for s in range(8) if 8 * i + s in g}
                if not bar:
                    syms.append(0); erased.append(i); cost += 8; continue
                h, o = features({0: prev, **bar})
                o[0] = 0 in bar
                dist = (H != h).sum(1) + 0.5 * (O != o).sum(1)
                a, b = np.partition(dist, 1)[:2]
                if a == b:
                    erased.append(i)    # empate: posición dudosa
                syms.append(int(dist.argmin())); cost += float(a); prev = h[-1]
            if best is None or cost / nbars < best[0]:
                best = (cost / nbars, style, syms, erased)
    _, style, syms, erased = best
    return parse(syms, set(erased)), style

def correct(nsym, word, bad):
    """-> (datos, corregidos)"""
    rs = RSCodec(nsym)
    try:
        out = rs.decode(bytearray(word), erase_pos=bad if len(bad) <= nsym else None)
    except (ReedSolomonError, ZeroDivisionError):
        out = rs.decode(bytearray(word))
    return bytes(out[0]), len(out[2])

def read_block(syms, erased, pos):
    """-> (texto, fin, cabecera intacta) o None."""
    try:
        if pos + HEAD > len(syms):
            return None
        (k, p), fixed = correct(2, syms[pos:pos + HEAD], [i - pos for i in erased if pos <= i < pos + HEAD])
        a, end = pos + HEAD, pos + HEAD + k + p
        if k < 2 or k + p > 255 or end > len(syms):
            return None
        word = syms[a:end]
        data = correct(p, word, [i - a for i in erased if a <= i < end])[0] if p else bytes(word)
        if zlib.crc32(data[:-1]) & 255 != data[-1]:
            return None
        return unpack(data[:-1]), end, fixed == 0
    except (ReedSolomonError, ValueError, ZeroDivisionError, OverflowError):
        return None

def parse(syms, erased):
    pos, out, lost = 0, "", False
    while pos < len(syms):
        got = read_block(syms, erased, pos)
        if got and (not lost or got[2]):     # al resincronizar se exige cabecera intacta
            out += got[0]; pos = got[1]; lost = False
        else:
            if not lost:
                out += "[…] "
            lost = True; pos += 1
    return out

# ── evaluación ─────────────────────────────────────────────────────────────
TEXT = "El gato duerme en la ventana. Llueve sobre la ciudad desde temprano. Nadie quiere salir de casa."

def damage(notes, rng, rate, jitter):
    out = []
    for t, p in notes:
        r = rng.random()
        if r < rate / 3:
            continue                                    # nota omitida
        if r < 2 * rate / 3:
            p += rng.choice((-2, -1, 1, 2))             # nota falsa
        elif r < rate:
            out.append((t + 0.25, p + 2))               # nota de más
        out.append((max(0, t + rng.gauss(0, jitter)), p))
    return sorted(out)

def bar_list(enc):
    syms, style = enc[0], enc[1]
    return [str(sorted(codebook(style)[0][b].items())) for b in syms]

def evaluate(trials=40):
    print("Similitud (fracción de compases en común)")
    for block in ("word", "sentence"):
        base = bar_list(encode(TEXT, block, style=0))
        for label, other in [("una letra cambiada", TEXT.replace("gato", "pato")),
                             ("palabra insertada", TEXT.replace("la ciudad", "la gran ciudad")),
                             ("texto distinto", "Mañana compraremos fruta en el mercado. El río baja crecido. ¿Vienes?")]:
            r = difflib.SequenceMatcher(None, base, bar_list(encode(other, block, style=0)), autojunk=False).ratio()
            print(f"  {block:9} {label:20} {r:.2f}")
    print("Robustez (exacta / palabras recuperadas)")
    words = TEXT.split()
    for block in ("word", "sentence"):
        for red in (0.8, 1.5):
            syms, style, _, _ = encode(TEXT, block, red)
            clean = to_notes(syms, style)
            row = f"  {block:9} red. {red}: {len(syms):3} comp. "
            for rate in (0, .02, .05, .10):
                exact = found = 0
                for t in range(trials):
                    got = decode(damage(clean, random.Random(t), rate, 0.04))[0]
                    exact += got == TEXT
                    found += sum(m.size for m in difflib.SequenceMatcher(None, words, got.split(), autojunk=False).get_matching_blocks())
                row += f"  {rate:.0%}: {100 * exact / trials:3.0f}/{100 * found / trials / len(words):3.0f}"
            print(row)

def main():
    ap = argparse.ArgumentParser(description="texto <-> melodía")
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("compose"); c.add_argument("text"); c.add_argument("-o", "--out", default="obra.mid")
    c.add_argument("--block", choices=("word", "sentence"), default="word")
    size = c.add_mutually_exclusive_group()
    size.add_argument("--redundancy", type=float, default=0.8, help="paridad por byte de texto")
    size.add_argument("--bars", type=int, help="compases totales de la obra")
    c.add_argument("--style", type=int, choices=range(4))
    r = sp.add_parser("recover"); r.add_argument("midi")
    f = sp.add_parser("read"); f.add_argument("midi")
    sp.add_parser("eval")
    a = ap.parse_args()
    if a.cmd == "eval":
        return evaluate()
    try:
        if a.cmd == "compose":
            syms, style, bpm, spans = encode(a.text, a.block, a.redundancy, a.bars, a.style)
            save(a.out, to_notes(syms, style), bpm, len(syms))
            print(f"{len(syms)} compases en {len(spans)} bloques, {STYLES[style][0]}, {bpm} ppm -> {a.out}")
        else:
            notes = load(a.midi)
            if not notes:
                raise ValueError("no hay notas de melodía")
            if a.cmd == "read":
                text, style, dist = read_free(notes)
                print(text)
                print(f"(lectura libre, {STYLES[style][0]}, distancia media {dist:.2f} de 8)", file=sys.stderr)
            else:
                print(decode(notes)[0])
    except (ValueError, OSError, ReedSolomonError) as e:
        sys.exit(f"ERROR: {e or 'demasiados errores para corregir'}")

if __name__ == "__main__":
    main()
