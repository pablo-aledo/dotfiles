#!/usr/bin/env python3
"""
profile_hmm.py — Profile HMM: aprende qué se conserva y qué muta entre las
variantes de un tema, genera variantes nuevas y las busca en otras obras
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
En bioinformática, un HMM de perfil (Krogh et al. 1994; HMMER) resume una
familia de proteínas. Aquí la familia son las variantes de un tema:

  residuo        → nota: grado de la escala + distancia al siguiente ataque
  columna        → posición estructural del tema (estado M, match)
  inserción      → nota de adorno (estado I)
  deleción       → nota que la variante omite (estado D)
  conservación   → frecuencia de la altura más común en la columna

  [1] La semilla del modelo es la variante más parecida a las demás (medoide).
  [2] Cada variante se alinea con Viterbi, probando todas las transposiciones
      por grados (±7), así que no hace falta que estén en la misma altura.
  [3] Se reestiman emisiones y transiciones con pseudocuentas «musicales»
      (un grado vecino es más probable que uno lejano).
  [4] Cirugía del modelo: una inserción que aparece en la mayoría pasa a ser
      columna; una columna que la mayoría omite desaparece. Se repite.

Al generar, las columnas con conservación ≥ --conserve quedan fijas en el
consenso y las demás mutan como se ha observado.

HONESTIDAD:
  · Con menos de 4-5 variantes la «conservación» es casi anécdota.
  · Solo la línea superior de una voz; sin armonía ni acordes.
  · Las columnas son independientes entre sí (salvo por los estados): una
    variante generada puede combinar mutaciones que nunca aparecieron juntas.
  · Las variantes duplicadas pesan doble (no hay ponderación de secuencias).
  · El ritmo se cuantiza a 1/12 de negra; los silencios se funden en la
    distancia entre ataques y la articulación media de cada columna.
  · La tonalidad se detecta por fichero; en temas cortos conviene --key.

DEPENDENCIAS: mido · numpy

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  profile   alinea las variantes y muestra alineamiento y conservación
  sample    genera variantes nuevas → MIDI
  scan      busca apariciones del tema (variado) dentro de una obra
  selftest  variantes sintéticas con posiciones mutables conocidas

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  files            variantes: un MIDI por variante, o uno solo con --segment
  --segment N      trocea cada MIDI en variantes de N compases
  --voice K        voz a usar, 1 = la más aguda (def. 1)
  --key K          tonalidad de las variantes, p. ej. Am (def. detectada)
  --iters N        rondas de reestimación (def. 6)
  --pseudo F       peso de las pseudocuentas (def. 0.5)
  --n N            (sample) número de variantes (def. 8)
  --temp F         (sample) temperatura; <1 conservador, >1 atrevido (def. 1.0)
  --conserve F     (sample) columnas ≥ F fijas en el consenso (def. 0.9)
  --no-indels      (sample) sin inserciones ni omisiones
  --free-length    (sample) no forzar la duración del tema
  --seed N         semilla (def. 0)
  --threshold F    (scan) puntuación mínima en bits por nota (def. 1.0)

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
@params v1
[profile]
files          list  io=in ext=mid required
--segment      int   min=1
--voice        int   default=1 min=1
--key          str
--iters        int   default=6 min=1
--pseudo       float default=0.5 min=0.01
[sample]
files          list  io=in ext=mid required
--segment      int   min=1
--voice        int   default=1 min=1
--key          str
--iters        int   default=6 min=1
--pseudo       float default=0.5 min=0.01
--n            int   default=8 min=1
--temp         float default=1.0 min=0.05
--conserve     float default=0.9 min=0 max=1.01
--no-indels    bool  default=false
--free-length  bool  default=false
--seed         int   default=0
--output       file  io=out ext=mid default=generado.mid
[scan]
target         file  io=in ext=mid required
files          list  io=in ext=mid required
--segment      int   min=1
--voice        int   default=1 min=1
--key          str
--iters        int   default=6 min=1
--pseudo       float default=0.5 min=0.01
--threshold    float default=1.0
--target-voice int   default=1 min=1
--target-key   str
[selftest]
--seed         int   default=0
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python profile_hmm.py profile var1.mid var2.mid var3.mid var4.mid
  python profile_hmm.py profile tema_y_variaciones.mid --segment 4 --key C
  python profile_hmm.py sample var*.mid --n 12 --temp 1.3 --conserve 0.8
  python profile_hmm.py scan sinfonia.mid var*.mid --target-voice 2
  python profile_hmm.py selftest
"""
import argparse
import math
import os
import random
import sys
import tempfile
from collections import Counter

import mido
import numpy as np

VERSION = "1.0"
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
SCALES = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}
KK = {"major": [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
      "minor": [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]}
LO, HI = -14, 22                 # grados relativos a la tónica central
NP = HI - LO + 1
DURS = [2, 3, 4, 6, 8, 9, 12, 16, 18, 24, 36, 48, 72, 96]   # en 1/12 de negra
ND = len(DURS)


# ── E/S ──────────────────────────────────────────────────────────────────────
def load(path):
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat
    notes, tempo, ts = [], None, None
    for ti, track in enumerate(mid.tracks):
        t, open_ = 0, {}
        for m in track:
            t += m.time
            if m.type == "set_tempo" and tempo is None:
                tempo = m.tempo
            elif m.type == "time_signature" and ts is None:
                ts = (m.numerator, m.denominator)
            elif m.type == "note_on" and m.velocity > 0:
                open_.setdefault((m.channel, m.note), []).append((t, m.velocity))
            elif m.type in ("note_on", "note_off") and open_.get((m.channel, m.note)):
                t0, v = open_[(m.channel, m.note)].pop(0)
                if m.channel != 9:
                    notes.append(((ti, m.channel), t0 / tpb, max(1, t - t0) / tpb, m.note, v))
    if not notes:
        raise ValueError(f"{path}: no contiene notas melódicas")
    ts = ts or (4, 4)
    return dict(notes=notes, tempo=tempo or 500000, ts=ts, bar=ts[0] * 4 / ts[1])


def melody(song, voice, path):
    """Línea superior de la voz K (ordenadas de aguda a grave): [(on, dur, pitch, vel)]."""
    ids = {n[0] for n in song["notes"]}
    order = sorted(ids, key=lambda v: -np.mean([n[3] for n in song["notes"] if n[0] == v]))
    if not 1 <= voice <= len(order):
        raise ValueError(f"{path}: tiene {len(order)} voces, se pidió la {voice}")
    top = {}
    for v, on, dur, p, vel in song["notes"]:
        k = round(on * 12)
        if v == order[voice - 1] and (k not in top or p > top[k][2]):
            top[k] = (on, dur, p, vel)
    return [top[k] for k in sorted(top)]


def detect_key(notes):
    h = np.zeros(12)
    for _, dur, p, _ in notes:
        h[p % 12] += dur
    if h.std() == 0:
        return 0, "major"
    return max(((t, m) for m in KK for t in range(12)),
               key=lambda k: np.corrcoef(h, np.roll(KK[k[1]], k[0]))[0, 1])


def parse_key(text):
    mode = "minor" if text.endswith("m") else "major"
    name = text[:-1] if mode == "minor" else text
    alias = {"Db": 1, "D#": 3, "Gb": 6, "G#": 8, "A#": 10}
    if name in NAMES:
        return NAMES.index(name), mode
    if name in alias:
        return alias[name], mode
    raise ValueError(f"tonalidad desconocida: {text!r}")


def key_name(k):
    return NAMES[k[0]] + ("m" if k[1] == "minor" else "")


def to_degree(pitch, key):
    octave, r = divmod(pitch - (60 + key[0]), 12)
    scale = SCALES[key[1]]
    d = max(i for i, s in enumerate(scale) if s <= r)
    return 7 * octave + d, r - scale[d]


def to_pitch(step, alt, key):
    octave, d = divmod(step, 7)
    p = 60 + key[0] + 12 * octave + SCALES[key[1]][d] + alt
    while p > 127:
        p -= 12
    while p < 0:
        p += 12
    return p


def symbolize(notes, key, bar):
    """Cada nota → (grado, índice de duración, alteración, articulación, velocidad)."""
    out = []
    for i, (on, dur, p, vel) in enumerate(notes):
        if i + 1 < len(notes):
            ioi = notes[i + 1][0] - on
        else:                                   # última: hasta completar el compás
            end = math.ceil((on + dur) / bar - 1e-6) * bar
            ioi = end - on
        d = min(range(ND), key=lambda k: abs(math.log(DURS[k] / max(1.0, ioi * 12))))
        step, alt = to_degree(p, key)
        out.append((min(HI, max(LO, step)), d, alt, min(1.0, dur / max(ioi, 1e-6)), vel))
    return out


def read_variants(a):
    seqs, keys, songs = [], [], []
    for path in a.files:
        song = load(path)
        notes = melody(song, a.voice, path)
        key = parse_key(a.key) if a.key else detect_key(notes)
        if a.segment:
            size, chunks = a.segment * song["bar"], {}
            for n in notes:
                chunks.setdefault(int((n[0] + 1e-6) // size), []).append(n)
            parts = [[(n[0] - k * size, *n[1:]) for n in c] for k, c in sorted(chunks.items())]
        else:
            parts = [notes]
        for i, part in enumerate(parts):
            if len(part) < 2:
                continue
            seqs.append(dict(name=os.path.basename(path) + (f"#{i + 1}" if a.segment else ""),
                             sym=symbolize(part, key, song["bar"])))
            keys.append(key)
            songs.append(song)
    if len(seqs) < 2:
        raise ValueError("hacen falta al menos 2 variantes (o un MIDI con --segment)")
    return seqs, keys, songs


# ── Modelo ───────────────────────────────────────────────────────────────────
M_, I_, D_ = 0, 1, 2


def kernel(n, tau):
    k = np.exp(-np.abs(np.subtract.outer(np.arange(n), np.arange(n))) / tau)
    return k / k.sum(axis=0)


KP, KD = kernel(NP, 0.8), kernel(ND, 0.8)


def emission(counts, K, pseudo, bg):
    """Cuentas + pseudocuentas repartidas entre valores vecinos + fondo."""
    total = counts.sum()
    smooth = K @ (counts / total) if total else bg
    e = counts + pseudo * (0.8 * smooth + 0.2 * bg)
    return e / e.sum()


class Profile:
    def __init__(self, length, pseudo):
        self.L, self.pseudo = length, pseudo
        self.pc = np.zeros((length, NP))
        self.dc = np.zeros((length, ND))
        self.tc = np.zeros((length + 1, 3, 3))
        self.bg_p = np.ones(NP) / NP
        self.bg_d = np.ones(ND) / ND

    def finish(self):
        base = np.array([[0.90, 0.05, 0.05], [0.70, 0.29, 0.01], [0.70, 0.01, 0.29]])
        t = self.tc + self.pseudo * base
        self.lt = np.log(t / t.sum(axis=2, keepdims=True))
        self.ep = np.array([emission(c, KP, self.pseudo, self.bg_p) for c in self.pc])
        self.ed = np.array([emission(c, KD, self.pseudo, self.bg_d) for c in self.dc])
        return self

    def viterbi(self, sym, shift):
        """Alineamiento global. Puntuación en log-odds (nats) frente al fondo."""
        n, L = len(sym), self.L
        p = [min(HI, max(LO, s[0] + shift)) - LO for s in sym]
        d = [s[1] for s in sym]
        V = np.full((n + 1, L + 1, 3), -np.inf)
        back = np.zeros((n + 1, L + 1, 3), int)
        V[0, 0, M_] = 0.0
        lm = np.log(self.ep[:, p] / self.bg_p[p][None, :]) + np.log(self.ed[:, d] / self.bg_d[d][None, :])
        for i in range(n + 1):
            for k in range(L + 1):
                for state, di, dk in ((M_, 1, 1), (I_, 1, 0), (D_, 0, 1)):
                    pi, pk = i - di, k - dk
                    if pi < 0 or pk < 0:
                        continue
                    c = V[pi, pk] + self.lt[pk, :, state]
                    best = int(c.argmax())
                    V[i, k, state] = c[best] + (lm[k - 1, i - 1] if state == M_ else 0.0)
                    back[i, k, state] = best
        end = V[n, L] + self.lt[L, :, M_]
        state = int(end.argmax())
        score, path, i, k = float(end[state]), [], n, L
        while i > 0 or k > 0:
            path.append((state, i - 1 if state != D_ else None, k))
            prev = back[i, k, state]
            i, k = i - (state != D_), k - (state != I_)
            state = int(prev)
        return score, path[::-1]

    def align(self, sym):
        return max(((*self.viterbi(sym, s), s) for s in range(-7, 8)),
                   key=lambda r: r[0] - 0.01 * abs(r[2]))


def estimate(length, seqs, paths, pseudo, bg):
    m = Profile(length, pseudo)
    m.bg_p, m.bg_d = bg
    for seq, (_, path, shift) in zip(seqs, paths):
        prev, pk = M_, 0
        for state, i, k in path:
            m.tc[pk, prev, state] += 1
            if state == M_:
                s = seq["sym"][i]
                m.pc[k - 1, min(HI, max(LO, s[0] + shift)) - LO] += 1
                m.dc[k - 1, s[1]] += 1
            prev, pk = state, k
        m.tc[pk, prev, M_] += 1
    return m.finish()


def seed_model(sym, pseudo, bg):
    path = [(M_, i, i + 1) for i in range(len(sym))]
    return estimate(len(sym), [dict(sym=sym)], [(0, path, 0)], pseudo, bg)


def background(seqs):
    p, d = np.full(NP, 0.2), np.full(ND, 0.2)
    for seq in seqs:
        for s in seq["sym"]:
            p[s[0] - LO] += 1
            d[s[1]] += 1
    p = 0.5 * p / p.sum() + 0.5 / NP       # aplanado: el fondo no es el tema
    return p, 0.5 * d / d.sum() + 0.5 / ND


def train(seqs, iters, pseudo):
    bg = background(seqs)
    total = [sum(seed_model(s["sym"], pseudo, bg).align(o["sym"])[0] for o in seqs) for s in seqs]
    model = seed_model(seqs[int(np.argmax(total))]["sym"], pseudo, bg)
    for it in range(iters):
        paths = [model.align(s["sym"]) for s in seqs]
        model = estimate(model.L, seqs, paths, pseudo, bg)
        if it == iters - 1:
            break
        half = len(seqs) / 2
        inserted = [[] for _ in range(model.L + 1)]        # por hueco
        used = np.zeros(model.L)
        for seq, (_, path, shift) in zip(seqs, paths):
            here = {}
            for state, i, k in path:
                if state == I_:
                    here.setdefault(k, []).append((seq["sym"][i], shift))
                elif state == M_:
                    used[k - 1] += 1
            for k, v in here.items():
                inserted[k].append(v[0])
        cols = []
        for k in range(model.L + 1):
            if k and used[k - 1] >= half:
                cols.append((model.pc[k - 1], model.dc[k - 1]))
            if len(inserted[k]) > half:
                pc, dc = np.zeros(NP), np.zeros(ND)
                for s, shift in inserted[k]:
                    pc[min(HI, max(LO, s[0] + shift)) - LO] += 1
                    dc[s[1]] += 1
                cols.append((pc, dc))
        if len(cols) == model.L or len(cols) < 2:
            continue
        new = Profile(len(cols), pseudo)
        new.bg_p, new.bg_d = bg
        new.pc = np.array([c[0] for c in cols])
        new.dc = np.array([c[1] for c in cols])
        model = new.finish()
    paths = [model.align(s["sym"]) for s in seqs]
    model = estimate(model.L, seqs, paths, pseudo, bg)
    return model, paths


def conservation(model, n):
    return model.pc.max(axis=1) / n


# ── Generación ───────────────────────────────────────────────────────────────
def draw(rng, probs, temp):
    p = np.asarray(probs, float) ** (1.0 / temp)
    return rng.choices(range(len(p)), weights=p / p.sum())[0]


def column_info(model, seqs, paths):
    """Alteraciones, articulación y velocidad observadas; notas insertadas."""
    cols = [dict(alt={}, art=[], vel=[]) for _ in range(model.L)]
    ins = [[] for _ in range(model.L + 1)]
    for seq, (_, path, shift) in zip(seqs, paths):
        for state, i, k in path:
            if state == D_:
                continue
            step, d, alt, art, vel = seq["sym"][i]
            if state == I_:
                ins[k].append((min(HI, max(LO, step + shift)), d, alt, art, vel))
            else:
                c = cols[k - 1]
                c["alt"].setdefault(min(HI, max(LO, step + shift)), []).append(alt)
                c["art"].append(art)
                c["vel"].append(vel)
    return cols, ins


def generate(model, cols, ins, cons, rng, a):
    """Una variante: lista de (grado, índice de duración, alt, articulación, vel)."""
    out, state, k = [], M_, 0
    while True:
        fixed_next = k < model.L and cons[k] >= a.conserve
        t = np.exp(model.lt[k, state])
        if k == model.L:
            t[D_] = 0
        if a.no_indels or not ins[k]:
            t[I_] = 0
        if a.no_indels or fixed_next:
            t[D_] = 0
        state = draw(rng, t, a.temp)
        if state == I_:
            out.append(rng.choice(ins[k]))
            continue
        if k == model.L:
            return out
        k += 1
        if state == D_:
            continue
        c, j = cols[k - 1], k - 1
        fixed = cons[j] >= a.conserve
        # solo se emite lo observado: las pseudocuentas sirven para alinear y puntuar
        pc, dc = model.pc[j], model.dc[j]
        p = int(pc.argmax()) if fixed else draw(rng, pc, a.temp)
        d = int(dc.argmax()) if fixed else draw(rng, dc, a.temp)
        step = p + LO
        alts = c["alt"].get(step, [0])
        out.append((step, d, Counter(alts).most_common(1)[0][0],
                    float(np.mean(c["art"] or [0.95])), int(np.mean(c["vel"] or [80]))))


def fit_length(rng, make, target, tries=200):
    """Muestrea hasta clavar la duración; si no, ajusta la última nota."""
    best = None
    for _ in range(tries):
        v = make()
        if not v:
            continue
        gap = abs(sum(DURS[s[1]] for s in v) - target)
        if best is None or gap < best[0]:
            best = (gap, v)
        if gap == 0:
            break
    notes = [[s[0], DURS[s[1]], *s[2:]] for s in best[1]]
    while len(notes) > 1 and sum(n[1] for n in notes[:-1]) >= target:
        notes.pop()
    notes[-1][1] = target - sum(n[1] for n in notes[:-1])
    return notes


def save_variants(path, variants, key, song):
    tpb = 480
    bar = round(song["bar"] * tpb)
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb)
    mid.tracks.append(mido.MidiTrack([
        mido.MetaMessage("set_tempo", tempo=song["tempo"]),
        mido.MetaMessage("time_signature", numerator=song["ts"][0], denominator=song["ts"][1])]))
    track, events, t = mido.MidiTrack(), [], 0
    for i, v in enumerate(variants, 1):
        events.append((t, 1, mido.MetaMessage("marker", text=f"variante {i}")))
        for step, dur, alt, art, vel in v:
            ticks = dur * tpb // 12
            p = to_pitch(step, alt, key)
            events.append((t, 2, mido.Message("note_on", note=p, velocity=vel)))
            events.append((t + max(1, round(ticks * art)), 0, mido.Message("note_off", note=p)))
            t += ticks
        t = math.ceil(t / bar) * bar            # cada variante empieza en compás
    last = 0
    for when, _, msg in sorted(events, key=lambda e: (e[0], e[1])):
        track.append(msg.copy(time=when - last))
        last = when
    mid.tracks.append(track)
    mid.save(path)


# ── Subcomandos ──────────────────────────────────────────────────────────────
def build(a):
    seqs, keys, songs = read_variants(a)
    model, paths = train(seqs, a.iters, a.pseudo)
    return seqs, keys, songs, model, paths


def degree_name(step):
    o, d = divmod(step, 7)
    return f"{d + 1}" + ("'" * o if o > 0 else "," * -o)


def cmd_profile(a):
    seqs, keys, _, model, paths = build(a)
    cons = conservation(model, len(seqs))
    print(f"  {len(seqs)} variantes · {model.L} columnas · grados 1-7 (' agudo, , grave)")
    width = max(len(s["name"]) for s in seqs)
    for seq, key, (score, path, shift) in zip(seqs, keys, paths):
        cells = ["-"] * model.L
        extra = 0
        for state, i, k in path:
            if state == M_:
                cells[k - 1] = degree_name(seq["sym"][i][0] + shift)
            elif state == I_:
                extra += 1
        print(f"  {seq['name']:<{width}} {key_name(key):<3} " + "".join(f"{c:>4}" for c in cells)
              + f"   +{extra} ins · {score / math.log(2):.1f} bits")
    pad = " " * (width + 7)
    print("  consenso" + pad[8:] + "".join(f"{degree_name(int(c.argmax()) + LO):>4}" for c in model.pc))
    print("  conserv%" + pad[8:] + "".join(f"{round(100 * c):>4}" for c in cons))
    return 0


def cmd_sample(a):
    seqs, keys, songs, model, paths = build(a)
    cons = conservation(model, len(seqs))
    cols, ins = column_info(model, seqs, paths)
    rng = random.Random(a.seed)
    target = int(np.median([sum(DURS[s[1]] for s in q["sym"]) for q in seqs]))
    variants = []
    for _ in range(a.n):
        def make():
            return generate(model, cols, ins, cons, rng, a)
        if a.free_length:
            variants.append([[s[0], DURS[s[1]], *s[2:]] for s in make()])
        else:
            variants.append(fit_length(rng, make, target))
    save_variants(a.output, variants, keys[0], songs[0])
    fixed = int(sum(c >= a.conserve for c in cons))
    print(f"  {a.n} variantes en {key_name(keys[0])} · {fixed}/{model.L} columnas fijas → {a.output}")
    return 0


def find(model, sym, threshold):
    """Ventanas sin solapamiento ordenadas por bits por columna."""
    hits = []
    lo, hi = max(2, int(0.7 * model.L)), int(math.ceil(1.4 * model.L))
    for start in range(len(sym)):
        for size in range(lo, min(hi, len(sym) - start) + 1):
            score, _, shift = model.align(sym[start:start + size])
            bits = score / math.log(2) / model.L
            if bits >= threshold:
                hits.append((bits, start, start + size, shift))
    chosen = []
    for h in sorted(hits, reverse=True):
        if all(h[2] <= c[1] or h[1] >= c[2] for c in chosen):
            chosen.append(h)
    return sorted(chosen, key=lambda h: h[1])


def cmd_scan(a):
    _, _, _, model, _ = build(a)
    song = load(a.target)
    notes = melody(song, a.target_voice, a.target)
    key = parse_key(a.target_key) if a.target_key else detect_key(notes)
    hits = find(model, symbolize(notes, key, song["bar"]), a.threshold)
    print(f"  {a.target} ({key_name(key)}): {len(hits)} apariciones")
    for bits, i, j, shift in hits:
        on = notes[i][0]
        print(f"  compás {int(on // song['bar']) + 1:>3} pulso {on % song['bar'] + 1:4.2f} · "
              f"{j - i:>2} notas · {bits:5.2f} bits/col · transportado {-shift:+d} grados")
    return 0


# ── Selftest ─────────────────────────────────────────────────────────────────
THEME = [0, 2, 4, 3, 1, 5, 4, 2, 1, 0]
MUTABLE = {3: [3, 5, 1], 6: [4, 6, 2]}


def synth(rng, path, shift=0, indel=False, extra=None):
    steps = [rng.choice(MUTABLE[i]) if i in MUTABLE else s for i, s in enumerate(THEME)]
    if indel and rng.random() < 0.5:
        if rng.random() < 0.5:
            del steps[8]
        else:
            steps.insert(5, 6)
    notes = [(s + shift, 12) for s in steps]
    if extra:
        notes = extra[0] + notes + extra[1]
    save_variants(path, [[(s, d, 0, 0.95, 80) for s, d in notes]], (0, "major"),
                  dict(tempo=500000, ts=(4, 4), bar=4))


def cmd_selftest(a):
    rng, results = random.Random(a.seed), []

    def check(name, ok):
        results.append(ok)
        print(f"  [{'OK' if ok else 'FALLO'}] {name}")

    with tempfile.TemporaryDirectory() as d:
        files = [os.path.join(d, f"v{i}.mid") for i in range(12)]
        for i, f in enumerate(files):
            synth(rng, f, shift=rng.choice([0, 0, 2, -3]), indel=i >= 6)
        args = build_parser().parse_args(["profile", *files, "--key", "C"])
        seqs, _, _, model, paths = build(args)
        cons = conservation(model, len(seqs))
        check("recupera la longitud del tema", model.L == len(THEME))
        if model.L == len(THEME):
            rest = [c for i, c in enumerate(cons) if i not in MUTABLE]
            check("las columnas mutables son las menos conservadas",
                  max(cons[i] for i in MUTABLE) < min(rest))
            got = [int(c.argmax()) + LO for c in model.pc]
            offsets = {g - t for i, (g, t) in enumerate(zip(got, THEME)) if i not in MUTABLE}
            check("consenso = tema salvo una transposición global", len(offsets) == 1)
            cols, ins = column_info(model, seqs, paths)
            args.conserve, args.temp, args.no_indels = 0.8, 1.5, True
            vs = [generate(model, cols, ins, cons, rng, args) for _ in range(40)]
            check("las columnas fijas no mutan", all(
                v[i][0] == got[i] for v in vs for i in range(model.L) if cons[i] >= 0.8))
            check("las columnas libres sí mutan", all(len({v[i][0] for v in vs}) > 1 for i in MUTABLE))
        target = os.path.join(d, "obra.mid")
        noise = [(s, 6) for s in [7, -2, 6, -1, 7, -3, 5, -2]]
        synth(rng, target, extra=(noise, noise))
        song = load(target)
        notes = melody(song, 1, target)
        hits = find(model, symbolize(notes, (0, "major"), song["bar"]), 1.0)
        check("scan localiza el tema entre ruido", len(hits) == 1 and abs(hits[0][1] - 8) <= 1)
        out = os.path.join(d, "s.mid")
        check("sample escribe un MIDI legible",
              main(["sample", *files, "--key", "C", "--n", "4", "--output", out], quiet=True) == 0
              and len(load(out)["notes"]) > 20)
    print(f"  {sum(results)}/{len(results)} comprobaciones superadas")
    return 0 if all(results) else 1


# ── CLI ──────────────────────────────────────────────────────────────────────
def _corpus(p):
    p.add_argument("files", nargs="+")
    p.add_argument("--segment", type=int)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--key")
    p.add_argument("--iters", type=int, default=6)
    p.add_argument("--pseudo", type=float, default=0.5)


def build_parser():
    ap = argparse.ArgumentParser(prog="profile_hmm.py",
                                 description="HMM de perfil de las variantes de un tema.")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("profile")
    _corpus(p)
    p.set_defaults(fn=cmd_profile)
    p = sp.add_parser("sample")
    _corpus(p)
    p.add_argument("--n", type=int, default=8)
    p.add_argument("--temp", type=float, default=1.0)
    p.add_argument("--conserve", type=float, default=0.9)
    p.add_argument("--no-indels", action="store_true")
    p.add_argument("--free-length", action="store_true")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--output", default="generado.mid")
    p.set_defaults(fn=cmd_sample)
    p = sp.add_parser("scan")
    p.add_argument("target")
    _corpus(p)
    p.add_argument("--threshold", type=float, default=1.0)
    p.add_argument("--target-voice", type=int, default=1)
    p.add_argument("--target-key")
    p.set_defaults(fn=cmd_scan)
    p = sp.add_parser("selftest")
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(fn=cmd_selftest)
    return ap


def main(argv=None, quiet=False):
    a = build_parser().parse_args(argv)
    stdout = sys.stdout
    sink = open(os.devnull, "w") if quiet else None
    try:
        if getattr(a, "temp", 1.0) <= 0 or getattr(a, "pseudo", 1.0) <= 0:
            raise ValueError("--temp y --pseudo deben ser positivos")
        if sink:
            sys.stdout = sink
        return a.fn(a)
    except (ValueError, OSError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1
    finally:
        sys.stdout = stdout
        if sink:
            sink.close()


if __name__ == "__main__":
    sys.exit(main())
