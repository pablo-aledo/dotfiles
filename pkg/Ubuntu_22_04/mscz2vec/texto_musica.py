#!/usr/bin/env python3
"""texto_musica.py — texto <-> melodía, con paridad por bloques.

  compose "texto" -o obra.mid [--block word|sentence] [--redundancy 0.8 | --bars N] [--style 0-3]
  recover obra.mid            (no necesita parámetros)
  read obra.mid               lectura libre de cualquier melodía (aproximada)
  midi2txt obra.mid [-o obra.txt]   MIDI -> texto editable, sin pérdidas
  txt2midi obra.txt [-o obra.mid]   operación inversa
  ocultar obra.mid "texto" --clave K [--ciego] [-o marcada.mid]
  extraer marcada.mid --clave K (--original obra.mid | --ciego)
  eval-oculto [obra.mid]            mide la resistencia de la esteganografía
  eval                        mide similitud y tolerancia a errores

Un compás (4/4, rejilla de corcheas) = un byte. Cada bloque (palabra o frase) es
[cabecera: k, p, 2 de paridad][k bytes: texto comprimido + CRC][p bytes de paridad].
Los bloques iguales suenan igual si coinciden el estilo y la redundancia.
Un bloque irrecuperable sale como […] sin arrastrar a los demás.
El estilo sale de un SimHash del texto y se detecta al recuperar.
Depende de: mido, numpy, reedsolo.
La esteganografía solo cambia intensidades; usa el mismo --size al ocultar y extraer.
"""
import argparse, collections, difflib, functools, hashlib, heapq, random, re, sys, zlib, json
import mido, numpy as np
from mido.midifiles.meta import _META_SPEC_BY_TYPE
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

# ── MIDI <-> texto sin pérdidas ────────────────────────────────────────────
META = {spec.type for spec in _META_SPEC_BY_TYPE.values()}
NAMES = "C C# D D# E F F# G G# A A# B".split()
NOTE = {f"{NAMES[n % 12]}{n // 12 - 1}": n for n in range(128)}
NAME = {n: k for k, n in NOTE.items()}

def midi_to_text(path):
    """Una línea por evento: espera en ticks, tipo y datos."""
    mid = mido.MidiFile(path)
    lines = [f"midi {mid.type} {mid.ticks_per_beat}"]
    for track in mid.tracks:
        lines.append("track")
        for m in track:
            if m.type in ("note_on", "note_off"):
                lines.append(f"{m.time} {m.type[5:]} {NAME[m.note]} {m.velocity} {m.channel}")
            else:
                d = m.dict()
                kind, time = d.pop("type"), d.pop("time")
                if kind == "unknown_meta":
                    d = {"type_byte": m.type_byte, "data": list(m.data)}
                lines.append(f"{time} {kind} {json.dumps(d, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"

def text_to_midi(text):
    lines = [x for x in text.split("\n") if x.strip()]
    tag, kind, tpb = lines[0].split()
    if tag != "midi":
        raise ValueError("falta la cabecera 'midi'")
    mid = mido.MidiFile(type=int(kind), ticks_per_beat=int(tpb), charset="latin1")
    for number, line in enumerate(lines[1:], 2):
        try:
            if line.strip() == "track":
                mid.tracks.append(mido.MidiTrack())
                continue
            time, kind, rest = line.strip().split(" ", 2)
            if kind in ("on", "off"):
                name, vel, ch = rest.split()
                m = mido.Message("note_" + kind, note=NOTE[name], velocity=int(vel), channel=int(ch), time=int(time))
            else:
                d = json.loads(rest)
                if kind == "unknown_meta":
                    m = mido.UnknownMetaMessage(d["type_byte"], d["data"], time=int(time))
                else:
                    cls = mido.MetaMessage if kind in META else mido.Message
                    m = cls(kind, time=int(time), **d)
            mid.tracks[-1].append(m)
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise ValueError(f"línea {number} (sin contar vacías) no válida: {line!r} ({e})")
    return mid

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

# ── esteganografía: texto oculto en las intensidades de un MIDI ────────────
# Informado (con el original): espectro ensanchado. Ciego: STDM.
AMP, DELTA = 3, 16

def notes_of(mid):
    """[(pulso, altura, canal, mensaje)] ordenadas."""
    out = []
    for track in mid.tracks:
        t = 0
        for m in track:
            t += m.time
            if m.type == "note_on" and m.velocity > 0:
                out.append((t / mid.ticks_per_beat, m.note, m.channel, m))
    return sorted(out, key=lambda n: n[:3])

def place(note, key, nbits):
    """Bit y signo de una nota: dependen de su contenido, no de su posición en la lista,
    para que perder o añadir notas no descuadre las demás."""
    t, p, ch, _ = note
    h = hashlib.sha256(f"{key}|{p}|{ch}|{round(t * 2)}".encode()).digest()
    return int.from_bytes(h[:4], "big") % nbits, 1 if h[4] & 1 else -1

# ── código convolucional (K=7, tasa 1/2) con Viterbi blando ────────────────
G = (0o171, 0o133)
def bit_parity(x): return bin(x).count("1") & 1
OUT = [[[bit_parity((b << 6 | s) & g) for g in G] for b in (0, 1)] for s in range(64)]

def conv(bits):
    s, out = 0, []
    for b in list(bits) + [0] * 6:
        out += OUT[s][b]; s = (b << 6 | s) >> 1
    return out

def viterbi(soft):
    """soft > 0 favorece 1."""
    score, paths = [0.0] + [-1e9] * 63, [[] for _ in range(64)]
    for i in range(0, len(soft), 2):
        new, np_ = [float("-inf")] * 64, [None] * 64
        for s in range(64):
            for b in (0, 1):
                v = score[s] + sum(x if o else -x for x, o in zip(soft[i:i + 2], OUT[s][b]))
                n = (b << 6 | s) >> 1
                if v > new[n]:
                    new[n], np_[n] = v, paths[s] + [b]
        score, paths = new, np_
    return paths[0][:-6]

def nbits(size): return 2 * (8 * (size + 2) + 6)

def stream(key, n):
    return np.frombuffer(hashlib.shake_256(("cifra|" + key).encode()).digest(n), np.uint8)

def frame(text, key, size):
    data = text.encode()
    if len(data) > size:
        raise ValueError(f"el texto ocupa {len(data)} bytes y --size es {size}")
    data = data.ljust(size, b"\0")
    data += (zlib.crc32(data) & 0xFFFF).to_bytes(2, "big")
    data = np.frombuffer(data, np.uint8) ^ stream(key, len(data))
    return conv(np.unpackbits(data).tolist())

def unframe(soft, key, size):
    data = np.packbits(viterbi(soft)) ^ stream(key, size + 2)
    body, crc = data[:size].tobytes(), data[size:].tobytes()
    if (zlib.crc32(body) & 0xFFFF).to_bytes(2, "big") != crc:
        raise ValueError("no se puede recuperar (clave, modo o --size erróneos, o demasiado ruido)")
    return body.rstrip(b"\0").decode()

# ── ocultar y extraer ──────────────────────────────────────────────────────
def groups(notes, key, n):
    g = [[] for _ in range(n)]
    for i, note in enumerate(notes):
        bit, sign = place(note, key, n)
        g[bit].append((i, sign))
    return g

def embed(mid, text, key, size=4, blind=False):
    """Modifica mid en el sitio. -> (cambio medio, cambio máximo)"""
    notes = notes_of(mid)
    bits = frame(text, key, size)
    g = groups(notes, key, len(bits))
    empty = sum(not x for x in g)
    if len(notes) < 3 * len(bits) or empty > len(bits) // 20:
        raise ValueError(f"pocas notas: {len(notes)} para {len(bits)} bits (usa al menos {6 * len(bits)})")
    orig = np.array([n[3].velocity for n in notes], float)
    v = orig.copy()
    if blind:
        for _ in range(4):                      # la media cambia un poco: se itera
            mean = v.mean()
            for bit, members in zip(bits, g):
                if not members:
                    continue
                idx, s = map(np.array, zip(*members))
                x = (s * (v[idx] - mean)).sum() / len(idx) ** 0.5
                target = DELTA * (2 * round((x / DELTA - bit) / 2) + bit)
                v[idx] = np.clip(v[idx] + s * (target - x) / len(idx) ** 0.5, 1, 127)
    else:
        for bit, members in zip(bits, g):
            for i, s in members:
                v[i] = np.clip(v[i] + AMP * s * (1 if bit else -1), 1, 127)
    v = np.rint(v)
    for note, new in zip(notes, v):
        note[3].velocity = int(new)
    return float(np.abs(v - orig).mean()), int(np.abs(v - orig).max())

def align(received, original):
    """Parejas (índice original, índice recibido): misma altura y canal, tiempo cercano."""
    free = {}
    for j, (t, p, ch, _) in enumerate(received):
        free.setdefault((p, ch), []).append((t, j))
    pairs = {}
    for i, (t, p, ch, _) in enumerate(original):
        near = [c for c in free.get((p, ch), []) if abs(c[0] - t) < 0.25]
        if near:
            best = min(near, key=lambda c: abs(c[0] - t))
            free[(p, ch)].remove(best); pairs[i] = best[1]
    return pairs

def extract(mid, key, size=4, original=None):
    rec = notes_of(mid)
    if not rec:
        raise ValueError("el MIDI no tiene notas")
    n = nbits(size)
    v = np.array([x[3].velocity for x in rec], float)
    if original is None:
        v -= v.mean()
        soft = []
        for members in groups(rec, key, n):
            if not members:
                soft.append(0.0); continue
            idx, s = map(np.array, zip(*members))
            x = (s * v[idx]).sum() / len(idx) ** 0.5
            d = [abs(x - DELTA * (2 * round((x / DELTA - b) / 2) + b)) for b in (0, 1)]
            soft.append((d[0] - d[1]) / DELTA)
    else:
        org = notes_of(original)
        pairs = align(rec, org)
        if not pairs:
            raise ValueError("no coincide ninguna nota con el original")
        offset = np.mean([v[j] - org[i][3].velocity for i, j in pairs.items()])
        soft = [sum(s * float(np.clip(v[pairs[i]] - org[i][3].velocity - offset, -30, 30))
                    for i, s in members if i in pairs) for members in groups(org, key, n)]
    return unframe(soft, key, size)

# ── evaluación ─────────────────────────────────────────────────────────────
def demo(count=1200, seed=0):
    r = np.random.default_rng(seed)
    mid, tr, p = mido.MidiFile(), mido.MidiTrack(), 64
    mid.tracks.append(tr)
    for i in range(count):
        p = int(np.clip(p + r.integers(-4, 5), 48, 84))
        v = int(np.clip(75 + 10 * np.sin(i / 20) + r.normal(0, 8), 20, 115))
        tr += [mido.Message("note_on", note=p, velocity=v), mido.Message("note_off", note=p, time=240)]
    return mid

def noisy(mid, rng, sigma, drop):
    out = mido.MidiFile(ticks_per_beat=mid.ticks_per_beat)
    for track in mid.tracks:
        new, carry = mido.MidiTrack(), 0
        for m in track:
            m = m.copy(time=m.time + carry); carry = 0
            if m.type == "note_on" and m.velocity > 0:
                if rng.random() < drop:
                    carry = m.time; continue
                m.velocity = int(np.clip(round(m.velocity + rng.normal(0, sigma)), 1, 127))
            new.append(m)
        out.tracks.append(new)
    return out

def steg_eval(path, size, trials=20):
    load = lambda: mido.MidiFile(path) if path else demo()
    print(f"notas: {len(notes_of(load()))}; mensaje de {size} bytes; {trials} intentos")
    for blind in (False, True):
        marked = load()
        mean, mx = embed(marked, "clave"[:size], "k", size, blind)
        print(f"{'ciego' if blind else 'informado'}: cambio medio {mean:.1f}, máximo {mx}")
        for sigma, drop in ((0, 0), (2, 0), (4, 0), (8, 0), (12, 0), (0, .02), (0, .10), (4, .05)):
            ok = 0
            for t in range(trials):
                try:
                    got = extract(noisy(marked, np.random.default_rng(t), sigma, drop), "k", size,
                                  None if blind else load())
                    ok += got == "clave"[:size]
                except (ValueError, UnicodeDecodeError):
                    pass
            print(f"   ruido σ={sigma:<2} notas perdidas {drop:>4.0%}: {100 * ok / trials:3.0f}%")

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
    for name, default in (("midi2txt", None), ("txt2midi", "salida.mid")):
        q = sp.add_parser(name); q.add_argument("file"); q.add_argument("-o", "--out", default=default)
    sp.add_parser("eval")
    h = sp.add_parser("ocultar"); h.add_argument("midi"); h.add_argument("texto")
    h.add_argument("-o", "--out", default="marcada.mid"); h.add_argument("--ciego", action="store_true")
    x = sp.add_parser("extraer"); x.add_argument("midi")
    mode = x.add_mutually_exclusive_group(required=True)
    mode.add_argument("--original"); mode.add_argument("--ciego", action="store_true")
    ev = sp.add_parser("eval-oculto"); ev.add_argument("midi", nargs="?")
    for q in (h, x, ev):
        q.add_argument("--size", type=int, default=4, help="bytes del mensaje oculto")
    for q in (h, x):
        q.add_argument("--clave", required=True)
    a = ap.parse_args()
    if a.cmd == "eval":
        return evaluate()
    try:
        if a.cmd == "midi2txt":
            text = midi_to_text(a.file)
            if a.out:
                with open(a.out, "w", encoding="utf-8") as fh:
                    fh.write(text)
            else:
                print(text, end="")
        elif a.cmd == "txt2midi":
            with open(a.file, encoding="utf-8") as fh:
                text_to_midi(fh.read()).save(a.out)
            print("->", a.out)
        elif a.cmd == "eval-oculto":
            steg_eval(a.midi, a.size)
        elif a.cmd == "ocultar":
            mid = mido.MidiFile(a.midi)
            mean, mx = embed(mid, a.texto, a.clave, a.size, a.ciego)
            mid.save(a.out)
            print(f"-> {a.out} (cambio medio {mean:.1f}, máximo {mx})")
        elif a.cmd == "extraer":
            original = mido.MidiFile(a.original) if a.original else None
            print(extract(mido.MidiFile(a.midi), a.clave, a.size, original))
        elif a.cmd == "compose":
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
