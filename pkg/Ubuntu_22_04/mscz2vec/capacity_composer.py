#!/usr/bin/env python3
"""
capacity_composer.py — Capacity Composer: las reglas como canal de Shannon
(versión 0.1, prototipo).

Las reglas melódicas forman un autómata. El número de secuencias válidas de n
notas crece como λ^n (λ = mayor autovalor), así que log2 λ son los BITS DE
LIBERTAD POR NOTA que dejan las reglas. La melodía se elige uniformemente entre
TODAS las secuencias válidas de la longitud pedida (conteo exacto hacia atrás;
es la medida de Parry condicionada a empezar y acabar en la tónica).

Reglas: leap (salto máximo, en grados) · gap (tras un salto ≥ 3 grados, paso
contrario) · repeat (no repetir nota) · end (acaba en la tónica).

  capacity  [--key C ...]                 bits/nota y cuánto restringe cada regla
  compose   -o melodia.mid [--seed 1]     muestrea una melodía válida
  selftest

Qué NO es: las reglas son locales; no hay frase, armonía ni forma. El ritmo se
sortea aparte entre las células de --cells.

@params v1
[capacity]
--key   str default=C
--low   str default=C4
--high  str default=C6
--leap  int default=4 min=1
--gap   enum default=on values=on|off
--repeat enum default=off values=on|off  # on = permite repetir nota
[compose]
--out   file io=out ext=mid required alias=-o
--key   str default=C
--low   str default=C4
--high  str default=C6
--leap  int default=4 min=1
--gap   enum default=on values=on|off
--repeat enum default=off values=on|off
--bars  int default=8 min=1
--cells str default="1 1 1 1;2 1 1;1/2 1/2 1 2;4"  # células de un compás, separadas por ;
--seed  int default=1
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


def automaton(n, leap, gap, repeat):
    """Estados (nota, obligación): obligación ±1 = el siguiente movimiento debe ser ese paso."""
    states = [(i, o) for i in range(n) for o in ((-1, 0, 1) if gap else (0,))]
    index = {s: k for k, s in enumerate(states)}
    A = np.zeros((len(states), len(states)))
    for (i, ob), k in index.items():
        for j in range(n):
            d = j - i
            if abs(d) > leap or (d == 0 and not repeat) or (ob and d != ob):
                continue
            new = (-1 if d > 0 else 1) if gap and abs(d) >= 3 else 0
            A[k, index[(j, new)]] = 1
    return A, states


def capacity_bits(A):
    lam = max(abs(np.linalg.eigvals(A)))
    return math.log2(lam) if lam > 0 else float("-inf")


def sample(A, states, start, ends, length, rng):
    """Uniforme entre los caminos de `length` notas. back[k][s] ∝ nº de finales válidos."""
    back = [np.array([1.0 if s[0] in ends else 0.0 for s in states])]
    for _ in range(length - 1):
        v = A @ back[-1]
        back.append(v / (v.max() or 1))
    k = states.index((start, 0))
    if back[-1][k] == 0:
        raise Fail("ninguna secuencia cumple las reglas con esa longitud")
    path = [k]
    for step in range(length - 2, -1, -1):
        w = A[path[-1]] * back[step]
        path.append(int(rng.choice(len(states), p=w / w.sum())))
    return [states[k][0] for k in path]


def setup(a):
    scale, tonic = scale_pitches(a.key, a.low, a.high)
    if a.leap < 1:
        raise Fail("--leap ≥ 1")
    return scale, tonic, dict(leap=a.leap, gap=a.gap == "on", repeat=a.repeat == "on")


def cmd_capacity(a):
    scale, _, rules = setup(a)
    base = capacity_bits(automaton(len(scale), **rules)[0])
    free = math.log2(len(scale))
    print(f"{len(scale)} alturas · sin reglas {free:.3f} bits/nota · con reglas {base:.3f}")
    print(f"≈ {2 ** base:.2f} continuaciones efectivas por nota\n\nregla quitada          bits/nota  cuesta")
    off = dict(leap=dict(leap=len(scale)), gap=dict(gap=False), repeat=dict(repeat=True))
    for name, change in off.items():
        if all(rules[k] == v for k, v in change.items()):
            continue
        h = capacity_bits(automaton(len(scale), **{**rules, **change})[0])
        print(f"{name:<22} {h:9.3f}  {h - base:+.3f}")


def cmd_compose(a):
    scale, tonic, rules = setup(a)
    cells = [[Fraction(x) for x in c.split()] for c in a.cells.split(";") if c.strip()]
    if not cells or any(d <= 0 for c in cells for d in c) or len({sum(c) for c in cells}) != 1:
        raise Fail("--cells: todas las células deben ser positivas y durar lo mismo")
    if a.bars < 1:
        raise Fail("--bars ≥ 1")
    rng = np.random.default_rng(a.seed)
    rhythm = [d for _ in range(a.bars) for d in cells[rng.integers(len(cells))]]
    tonics = [i for i, p in enumerate(scale) if p % 12 == tonic]
    if not tonics:
        raise Fail("la tónica no cabe en el registro")
    A, states = automaton(len(scale), **rules)
    idx = sample(A, states, tonics[0], set(tonics), len(rhythm), rng)
    t, notes = Fraction(0), []
    for i, d in zip(idx, rhythm):
        notes.append((0, t, scale[i], d, 80))
        t += d
    write_notes(a.out, notes)
    print(f"{len(notes)} notas · capacidad {capacity_bits(A):.3f} bits/nota → {a.out}")


def cmd_selftest(a):
    # «nunca dos B seguidas» → razón áurea
    check("capacidad de Fibonacci", abs(capacity_bits(np.array([[1, 1], [1, 0]])) - math.log2((1 + 5 ** .5) / 2)) < 1e-9)
    A, states = automaton(15, 4, True, False)
    rng = np.random.default_rng(0)
    ok = True
    for _ in range(200):
        s = sample(A, states, 0, {0, 7, 14}, 20, rng)
        d = np.diff(s)
        ok &= all(0 < abs(x) <= 4 for x in d) and s[-1] in (0, 7, 14)
        ok &= all(y == -np.sign(x) for x, y in zip(d, d[1:]) if abs(x) >= 3)
    check("200 melodías cumplen las reglas", bool(ok))
    A, states = automaton(3, 2, False, True)
    counts = Counter(tuple(sample(A, states, 0, {0}, 4, rng)) for _ in range(9000))
    check("muestreo uniforme (9 caminos)", len(counts) == 9 and max(counts.values()) < 1.2 * min(counts.values()))
    print("SELFTEST OK")


def add_rules(p):
    p.add_argument("--key", default="C")
    p.add_argument("--low", default="C4")
    p.add_argument("--high", default="C6")
    p.add_argument("--leap", type=int, default=4)
    p.add_argument("--gap", choices=("on", "off"), default="on")
    p.add_argument("--repeat", choices=("on", "off"), default="off")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Las reglas melódicas como canal de Shannon")
    sp = ap.add_subparsers(dest="cmd", required=True)
    cap = sp.add_parser("capacity")
    com = sp.add_parser("compose")
    add_rules(cap)
    add_rules(com)
    com.add_argument("-o", "--out", required=True)
    com.add_argument("--bars", type=int, default=8)
    com.add_argument("--cells", default="1 1 1 1;2 1 1;1/2 1/2 1 2;4")
    com.add_argument("--seed", type=int, default=1)
    sp.add_parser("selftest")
    return run_cli(ap, dict(capacity=cmd_capacity, compose=cmd_compose, selftest=cmd_selftest), argv)


from collections import Counter

if __name__ == "__main__":
    sys.exit(main())
