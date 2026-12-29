#!/usr/bin/env python3
"""
predictive_info.py — Predictive Info: componer eligiendo cuánta incertidumbre y
cuánta información predictiva (versión 0.1, prototipo).

Para una cadena de Markov sobre los grados de una escala (Abdallah y Plumbley):
  h  entropía        H(x_t+1 | x_t)    cuánta incertidumbre queda
  b  inf. predictiva H(x_t+1 | x_t-1) − H(x_t+1 | x_t)   cuánto de lo nuevo
     sirve para predecir lo que viene. Es baja tanto en lo repetitivo como en
     el ruido; alta en lo que «va a alguna parte».
Se busca (búsqueda aleatoria con escalada) una matriz de transición con los
valores h y b pedidos y se muestrea. --sections encadena secciones h:b.

  compose  -o salida.mid --sections "0.5:0.2,2:0.8,3:0.05"
  map      [--states 7]        región alcanzable: b máximo para cada h
  measure  obra.mid            h y b observados (estimación sesgada si es corta)
  selftest

Qué NO es: un modelo perceptivo. Solo orden 1 y solo alturas; el ritmo es de
corcheas con la primera nota de cada compás más larga.

@params v1
[compose]
--out      file io=out ext=mid required alias=-o
--sections str default="0.8:0.3,1.8:0.8,2.6:0.1"  format="h:b,…  (bits)"
--bars     int default=4 min=1  # compases por sección
--key      str default=C
--low      str default=C4
--high     str default=B4
--steps    int default=4000 min=10 advanced
--seed     int default=1
[map]
--states   int default=7 min=3
--seed     int default=1
[measure]
midi       file io=in ext=mid required
--voice    int min=1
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


def stationary(A):
    p = np.full(len(A), 1 / len(A))
    B = (A + np.eye(len(A))) / 2            # versión perezosa: converge aunque sea periódica
    for _ in range(200):
        p = p @ B
    return p / p.sum()


def rates(A):
    pi = stationary(A)
    H = lambda M: float(-(pi[:, None] * M * np.log2(np.where(M > 0, M, 1))).sum())
    h = H(A)
    return h, H(A @ A) - h


def softmax(L):
    p = np.exp(L - L.max(1, keepdims=True))
    return p / p.sum(1, keepdims=True)


def design(n, h, b, rng, steps):
    """Logits iniciales al azar (permutación o plano) y escalada hacia (h, b)."""
    def cost(L):
        x, y = rates(softmax(L))
        return (x - h) ** 2 + (y - b) ** 2, x, y

    best = None
    for start in range(6):
        L = rng.normal(0, 0.3, (n, n))
        L[np.arange(n), rng.permutation(n)] += (6, 4, 3, 2, 1, 0)[start]
        cur = cost(L)
        for it in range(steps // 6):
            M = L.copy()
            M[rng.integers(n)] += rng.normal(0, 2.0 if it % 3 == 0 else 0.5, n) * (rng.random(n) < 0.4)
            c = cost(M)
            if c[0] < cur[0]:
                L, cur = M, c
        if best is None or cur[0] < best[1][0]:
            best = (L, cur)
        if best[1][0] < 1e-3:
            break
    return softmax(best[0]), best[1][1], best[1][2]


def cmd_compose(a):
    scale, _ = scale_pitches(a.key, a.low, a.high)
    n = len(scale)
    if a.bars < 1 or a.steps < 10:
        raise Fail("--bars ≥ 1 y --steps ≥ 10")
    try:
        goals = [tuple(float(v) for v in s.split(":")) for s in a.sections.split(",")]
        assert all(len(g) == 2 for g in goals)
    except (ValueError, AssertionError):
        raise Fail("--sections: h:b separados por comas")
    rng = np.random.default_rng(a.seed)
    notes, t, state = [], Fraction(0), 0
    print(f"{n} grados · h máxima {math.log2(n):.2f}\nsección  pedido h:b   logrado h:b")
    for k, (h, b) in enumerate(goals, 1):
        A, x, y = design(n, h, b, rng, a.steps)
        print(f"{k:>7}  {h:4.2f}:{b:4.2f}    {x:4.2f}:{y:4.2f}" + ("   (inalcanzable: lo más próximo)" if (x - h) ** 2 + (y - b) ** 2 > 0.02 else ""))
        for _ in range(a.bars):
            for d in [Fraction(1)] + [Fraction(1, 2)] * 6:
                state = int(rng.choice(n, p=A[state]))
                notes.append((0, t, scale[state], d, 80))
                t += d
    write_notes(a.out, notes)
    print(f"{len(notes)} notas → {a.out}")


def cmd_map(a):
    if a.states < 3:
        raise Fail("--states ≥ 3")
    rng = np.random.default_rng(a.seed)
    n = a.states
    print(f"{n} estados\n     h   b máximo hallado")
    for frac in (0.05, 0.2, 0.4, 0.6, 0.8, 0.95):
        h = frac * math.log2(n)
        best = 0.0
        for _ in range(3):
            _, x, y = design_max(n, h, rng)
            best = max(best, y)
        print(f"{h:6.2f}  {best:6.2f}  " + "█" * int(best * 20))


def design_max(n, h, rng, steps=1500):
    L = rng.normal(0, 1, (n, n))
    score = lambda M: (lambda x, y: (y - 4 * (x - h) ** 2, x, y))(*rates(softmax(M)))
    cur = score(L)
    for it in range(steps):
        M = L.copy()
        M[rng.integers(n)] += rng.normal(0, 2.0 if it % 3 == 0 else 0.5, n) * (rng.random(n) < 0.4)
        c = score(M)
        if c[0] > cur[0]:
            L, cur = M, c
    return softmax(L), cur[1], cur[2]


def cmd_measure(a):
    ps = [p for _, p, _ in melody(a.midi, a.voice)]
    sym = sorted(set(ps))
    s = [sym.index(p) for p in ps]
    if len(s) < 3:
        raise Fail("hacen falta al menos 3 notas")
    cond = lambda lag: ent(Counter(zip(s[:-lag], s[lag:]))) - ent(Counter(s[:-lag]))
    h, h2 = cond(1), cond(2)
    print(f"{len(s)} notas, {len(sym)} alturas · h = {h:.2f} bits · b ≈ {h2 - h:.2f} bits")
    if len(s) < 5 * len(sym) ** 2:
        print("aviso: muestra corta para tantas alturas; ambas cifras salen sesgadas")


def ent(c):
    n = sum(c.values())
    return -sum(v / n * math.log2(v / n) for v in c.values())


def cmd_selftest(a):
    cycle = np.roll(np.eye(5), 1, axis=1)
    h, b = rates(cycle)
    check("ciclo: h = 0 y b = 0", abs(h) < 1e-9 and abs(b) < 1e-9)
    h, b = rates(np.full((5, 5), 0.2))
    check("ruido: h máxima y b = 0", abs(h - math.log2(5)) < 1e-9 and abs(b) < 1e-9)
    _, x, y = design(7, 1.5, 0.6, np.random.default_rng(0), 4000)
    check("alcanza un objetivo intermedio", abs(x - 1.5) < 0.15 and abs(y - 0.6) < 0.15, f"h={x:.2f} b={y:.2f}")
    print("SELFTEST OK")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Entropía e información predictiva como mandos")
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("compose")
    c.add_argument("-o", "--out", required=True)
    c.add_argument("--sections", default="0.8:0.3,1.8:0.8,2.6:0.1")
    c.add_argument("--bars", type=int, default=4)
    c.add_argument("--key", default="C")
    c.add_argument("--low", default="C4")
    c.add_argument("--high", default="B4")
    c.add_argument("--steps", type=int, default=4000)
    c.add_argument("--seed", type=int, default=1)
    m = sp.add_parser("map")
    m.add_argument("--states", type=int, default=7)
    m.add_argument("--seed", type=int, default=1)
    e = sp.add_parser("measure")
    e.add_argument("midi")
    e.add_argument("--voice", type=int)
    sp.add_parser("selftest")
    return run_cli(ap, dict(compose=cmd_compose, map=cmd_map, measure=cmd_measure, selftest=cmd_selftest), argv)


from collections import Counter

if __name__ == "__main__":
    sys.exit(main())
