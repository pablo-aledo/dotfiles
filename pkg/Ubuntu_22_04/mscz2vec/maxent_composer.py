#!/usr/bin/env python3
"""
maxent_composer.py — Maxent Composer: la melodía más libre que respete las
correlaciones de un original (versión 0.1, prototipo).

Modelo de máxima entropía por pares (Sakellariou, Tria, Loreto y Pachet, 2017):
P(s) ∝ exp( Σ h(s_i) + Σ_k Σ_i J_k(s_i, s_{i+k}) ) sobre las alturas de la voz
superior del corpus, con las distancias k de --distances. Se ajusta por
pseudo-verosimilitud y se muestrea con Gibbs. No memoriza n-gramas largos: solo
relaciones a pares. El ritmo se copia del corpus compás a compás (4 pulsos).

  compose  corpus.mid -o nueva.mid [--temp 1]
  stats    corpus.mid            cuánto reproduce cada distancia y cuánto copia
  selftest

--l2 es el mando memoria/libertad: bajarlo acerca las estadísticas al corpus y
alarga las copias literales.
«copia» = el fragmento más largo de la melodía generada que ya está en el
corpus. Con poco material el modelo copia: súbele --temp o --l2.

@params v1
[compose]
corpus      file io=in ext=mid required
--out       file io=out ext=mid required alias=-o
--distances str   default="1,2,3,4,8"
--temp      float default=1.0 min=0.05
--l2        float default=0.002 min=0.0
--notes     int   min=8  # por defecto, tantas como el corpus
--sweeps    int   default=200 min=1
--seed      int   default=1
[stats]
corpus      file io=in ext=mid required
--distances str   default="1,2,3,4,8"
--temp      float default=1.0 min=0.05
--l2        float default=0.002 min=0.0
--seed      int   default=1
[selftest]
@end
"""
import argparse
import math
import os
import re
import sys
import tempfile
from fractions import Fraction

import mido
import numpy as np

# ───────────────────────────── común: escalas y MIDI ─────────────────────────
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
MODES = {"": (0, 2, 4, 5, 7, 9, 11), "m": (0, 2, 3, 5, 7, 8, 11)}


class Fail(Exception):
    pass


def pitch_of(text):
    m = re.fullmatch(r"([A-G])([#b]?)(-?\d+)", text.strip())
    if not m:
        raise Fail(f"altura no válida: {text}")
    return 12 * (int(m[3]) + 1) + _PC[m[1]] + {"": 0, "#": 1, "b": -1}[m[2]]


def scale_pitches(key, low, high):
    """Alturas MIDI de la escala «C», «Am»… entre low y high, ascendentes."""
    m = re.fullmatch(r"([A-G])([#b]?)(m?)", key)
    if not m:
        raise Fail(f"tonalidad no válida: {key}")
    tonic = (_PC[m[1]] + {"": 0, "#": 1, "b": -1}[m[2]]) % 12
    pcs = {(tonic + s) % 12 for s in MODES[m[3]]}
    out = [p for p in range(pitch_of(low), pitch_of(high) + 1) if p % 12 in pcs]
    if len(out) < 3:
        raise Fail("el registro es demasiado estrecho")
    return out, tonic


def write_notes(path, notes, bpm=96, text=None, tpb=480):
    """notes: [(voz, inicio_en_pulsos, altura, duración_en_pulsos, velocidad)]."""
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb)
    meta = mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm))])
    if text:
        meta.append(mido.MetaMessage("text", text=text))
    mid.tracks.append(meta)
    for v in sorted({n[0] for n in notes}):
        ev = []
        for _, t, p, d, vel in (n for n in notes if n[0] == v):
            a, b = round(float(t) * tpb), round((float(t) + float(d)) * tpb)
            ev.append((a, 1, p, vel))
            ev.append((max(b, a + 1), 0, p, 0))
        track, last = mido.MidiTrack(), 0
        for t, on, p, vel in sorted(ev):
            track.append(mido.Message("note_on" if on else "note_off", channel=v % 9, note=p,
                                      velocity=vel, time=t - last))
            last = t
        mid.tracks.append(track)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    mid.save(path)


def read_voices(path):
    """-> [[(inicio, altura, duración)] por (pista, canal)], en pulsos; sin percusión."""
    mid = mido.MidiFile(path)
    voices = {}
    for ti, track in enumerate(mid.tracks):
        t, opened = 0, {}
        for m in track:
            t += m.time
            if m.type not in ("note_on", "note_off") or m.channel == 9:
                continue
            key = (ti, m.channel, m.note)
            if m.type == "note_on" and m.velocity > 0:
                opened.setdefault(key, []).append(t)
            elif opened.get(key):
                t0 = opened[key].pop(0)
                voices.setdefault((ti, m.channel), []).append(
                    (Fraction(t0, mid.ticks_per_beat), m.note, Fraction(t - t0, mid.ticks_per_beat)))
    if not voices:
        raise Fail(f"{path}: no hay notas")
    return [sorted(v) for _, v in sorted(voices.items())]


def top_line(notes):
    """Una sola nota por ataque (la más aguda)."""
    best = {}
    for t, p, d in notes:
        if d > 0 and (t not in best or p > best[t][0]):
            best[t] = (p, d)
    return [(t, p, d) for t, (p, d) in sorted(best.items())]


def melody(path, voice=None):
    voices = read_voices(path)
    if voice is None:      # la voz de media más aguda con material suficiente
        big = [v for v in voices if len(v) >= max(len(x) for x in voices) / 4]
        return top_line(max(big, key=lambda v: sum(n[1] for n in v) / len(v)))
    if not 1 <= voice <= len(voices):
        raise Fail(f"--voice debe estar entre 1 y {len(voices)}")
    return top_line(voices[voice - 1])


def run_cli(parser, handlers, argv):
    a = parser.parse_args(argv)
    try:
        return handlers[a.cmd](a) or 0
    except (Fail, OSError, EOFError, ValueError) as e:
        print("ERROR:", str(e) or f"fichero no válido o truncado ({type(e).__name__})", file=sys.stderr)
        return 1


def check(label, ok, detail=""):
    print(f"{'ok ' if ok else 'MAL'} {label}{': ' + detail if detail else ''}")
    if not ok:
        raise Fail(f"selftest: {label}")


def fit(seq, q, dists, l2, iters=500, rate=0.3):
    """Pseudo-verosimilitud con Adam. Devuelve (h[q], J[k][q,q])."""
    n = len(seq)
    one = np.eye(q)[seq]
    feats = [np.ones((n, 1))]
    for k in dists:
        left, right = np.zeros((n, q)), np.zeros((n, q))
        left[k:], right[:-k] = one[:-k], one[k:]
        feats += [left, right]
    X = np.hstack(feats)
    W = np.zeros((X.shape[1], q))       # filas: rasgos; columnas: nota i
    m, v = np.zeros_like(W), np.zeros_like(W)
    for it in range(1, iters + 1):
        z = X @ W
        p = np.exp(z - z.max(1, keepdims=True))
        p /= p.sum(1, keepdims=True)
        g = X.T @ (p - one) / n + l2 * W
        m = 0.9 * m + 0.1 * g
        v = 0.99 * v + 0.01 * g * g
        W -= rate * 0.3 * (m / (1 - 0.9 ** it)) / (np.sqrt(v / (1 - 0.99 ** it)) + 1e-8)
    h = W[0]
    J = {}
    for j, k in enumerate(dists):       # simetriza las dos direcciones
        left, right = W[1 + 2 * j * q:1 + (2 * j + 1) * q], W[1 + (2 * j + 1) * q:1 + (2 * j + 2) * q]
        J[k] = (left + right.T) / 2
    return h, J


def gibbs(h, J, n, temp, sweeps, rng):
    q = len(h)
    s = rng.integers(q, size=n)
    for w in range(sweeps):     # recocido: empieza más caliente para evitar «paredes» entre tramos
        heat = temp * max(1.0, 4 ** (1 - 2 * w / sweeps))
        for i in range(n):
            e = h.copy()
            for k, Jk in J.items():
                if i >= k:
                    e += Jk[s[i - k]]
                if i + k < n:
                    e += Jk[:, s[i + k]]
            p = np.exp((e - e.max()) / heat)
            s[i] = np.searchsorted(np.cumsum(p), rng.random() * p.sum())
    return s


def pair_freq(seq, k, q):
    c = np.zeros((q, q))
    np.add.at(c, (seq[:-k], seq[k:]), 1)
    return c / c.sum()


def longest_copy(new, old):
    best, prev = 0, [0] * (len(old) + 1)
    for x in new:
        cur = [0] * (len(old) + 1)
        for j, y in enumerate(old, 1):
            if x == y:
                cur[j] = prev[j - 1] + 1
        best, prev = max(best, max(cur)), cur
    return best


def prepare(a):
    line = melody(a.corpus)
    alphabet = sorted({p for _, p, _ in line})
    seq = np.array([alphabet.index(p) for _, p, _ in line])
    dists = sorted({int(x) for x in a.distances.split(",")})
    if not dists or dists[0] < 1 or dists[-1] >= len(seq):
        raise Fail("--distances: enteros ≥ 1 y menores que el número de notas")
    if a.temp <= 0 or a.l2 < 0 or len(alphabet) < 2:
        raise Fail("--temp > 0, --l2 ≥ 0 y al menos dos alturas distintas")
    return line, alphabet, seq, dists


def rhythm_of(line, n, rng):
    bars = {}
    for t, _, d in line:
        bars.setdefault(int(t // 4), []).append((t % 4, d))
    bars = list(bars.values())
    out, bar = [], 0
    while len(out) < n:
        cell = bars[rng.integers(len(bars))]
        out += [(4 * bar + t, d) for t, d in cell]
        bar += 1
    return out[:n]


def cmd_compose(a):
    line, alphabet, seq, dists = prepare(a)
    rng = np.random.default_rng(a.seed)
    n = a.notes or len(seq)
    if n < 8 or a.sweeps < 1:
        raise Fail("--notes ≥ 8 y --sweeps ≥ 1")
    new = gibbs(*fit(seq, len(alphabet), dists, a.l2), n, a.temp, a.sweeps, rng)
    write_notes(a.out, [(0, t, alphabet[s], d, 80) for s, (t, d) in zip(new, rhythm_of(line, n, rng))])
    print(f"{n} notas · corpus {len(seq)} · copia más larga: {longest_copy(new, seq)} notas → {a.out}")


def cmd_stats(a):
    line, alphabet, seq, dists = prepare(a)
    q = len(alphabet)
    rng = np.random.default_rng(a.seed)
    new = gibbs(*fit(seq, q, dists, a.l2), max(1000, len(seq)), a.temp, 100, rng)
    free = rng.choice(q, size=len(new), p=np.bincount(seq, minlength=q) / len(seq))
    print(f"{len(seq)} notas, {q} alturas\ndistancia  error con modelo  error solo con histograma  (variación total)")
    for k in sorted(set(dists) | {5, 6, 12, 16}):
        if k >= len(seq):
            continue
        ref = pair_freq(seq, k, q)
        em, ef = (np.abs(pair_freq(x, k, q) - ref).sum() / 2 for x in (new, free))
        print(f"{k:>6}{'*' if k in dists else ' '}  {em:>12.3f}  {ef:>18.3f}")
    print(f"(* distancia modelada) · copia más larga: {longest_copy(new[:len(seq)], seq)} notas")


def cmd_selftest(a):
    rng = np.random.default_rng(0)
    seq = [0]
    for _ in range(600):
        seq.append((seq[-1] + (1 if rng.random() < 0.9 else 2)) % 5)
    seq = np.array(seq)
    h, J = fit(seq, 5, [1], 0.001)
    new = gibbs(h, J, 600, 1.0, 100, rng)
    err = np.abs(pair_freq(new, 1, 5) - pair_freq(seq, 1, 5)).sum() / 2
    check("reproduce la estadística de pares aprendida", err < 0.12, f"error {err:.3f}")
    hot = gibbs(h, J, 600, 20.0, 30, rng)
    check("con temperatura alta la olvida", np.abs(pair_freq(hot, 1, 5) - pair_freq(seq, 1, 5)).sum() / 2 > 0.5)
    check("copia más larga", longest_copy([1, 2, 3, 9], [0, 1, 2, 3]) == 3)
    print("SELFTEST OK")


def add_model(p):
    p.add_argument("corpus")
    p.add_argument("--distances", default="1,2,3,4,8")
    p.add_argument("--temp", type=float, default=1.0)
    p.add_argument("--l2", type=float, default=0.002)
    p.add_argument("--seed", type=int, default=1)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Máxima entropía con correlaciones a pares")
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("compose")
    s = sp.add_parser("stats")
    add_model(c)
    add_model(s)
    c.add_argument("-o", "--out", required=True)
    c.add_argument("--notes", type=int)
    c.add_argument("--sweeps", type=int, default=200)
    sp.add_parser("selftest")
    return run_cli(ap, dict(compose=cmd_compose, stats=cmd_stats, selftest=cmd_selftest), argv)


if __name__ == "__main__":
    sys.exit(main())
