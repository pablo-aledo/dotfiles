#!/usr/bin/env python3
"""
code_composer.py — Code Composer: motivos como palabras de un código corrector
(versión 0.1, prototipo).

Cada motivo es una palabra de un código Reed-Solomon sobre GF(7): siete símbolos
= siete grados de la escala. Con n notas y k libres, dos motivos cualesquiera
difieren en al menos d = n − k + 1 notas. Por eso una repetición con hasta
(d − 1) // 2 «erratas» sigue identificando sin duda a su motivo: variación
garantizadamente reconocible (en el sentido de Hamming, no del oído).

  compose  -o obra.mid [--form ABACA] [--errors 1] [--table F.json]
  decode   obra.mid --table F.json     qué motivo es cada compás y sus erratas
  selftest

La octava de cada nota es libre y se toma la más cercana. Entre las 7^k palabras
(desplazadas por un vector fijo) se eligen las de saltos más pequeños. Cada compás es un
motivo; el ritmo es propio de cada letra. --errors crece en cada reaparición
hasta el máximo corregible.

@params v1
[compose]
--out    file io=out ext=mid required alias=-o
--form   str default=ABACABA
--length int default=6 min=3 max=7  # n: notas por motivo
--free   int default=2 min=1 max=4  # k: notas libres; d = n-k+1
--errors int default=1 min=0  # erratas por reaparición (acumulativas hasta el máximo)
--key    str default=C
--table  file io=out ext=json
--seed   int default=1
[decode]
midi     file io=in ext=mid required
--table  file io=in ext=json required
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


import itertools
import json

Q = 7


def codewords(n, k):
    return [tuple(sum(c * x ** i for i, c in enumerate(msg)) % Q for x in range(n))
            for msg in itertools.product(range(Q), repeat=k)]


def hamming(a, b):
    return sum(x != y for x, y in zip(a, b))


def roughness(w):
    return sum(min((a - b) % Q, (b - a) % Q) ** 2 for a, b in zip(w, w[1:]))


def choose(n, k, count, rng):
    shift = [int(x) for x in rng.integers(Q, size=n)]     # clase lateral: no cambia las distancias
    pool = [tuple((x + s) % Q for x, s in zip(w, shift)) for w in codewords(n, k)]
    pool = sorted((w for w in pool if len(set(w)) > 2), key=roughness)[:max(count * 3, 12)]
    if count > len(pool):
        raise Fail("demasiados motivos distintos para este código: sube --free")
    return [pool[i] for i in rng.choice(len(pool), count, replace=False)]


def corrupt(word, errors, rng):
    w = list(word)
    for i in rng.choice(len(w), errors, replace=False):
        options = [(w[i] - 1) % Q, (w[i] + 1) % Q]
        w[i] = int(rng.choice(options))
    return tuple(w)


def nearest(word, table):
    ranked = sorted((hamming(word, w), name) for name, w in table.items())
    return ranked[0][1], ranked[0][0], len(ranked) > 1 and ranked[1][0] == ranked[0][0]


def cell(n, rng):
    """n duraciones (en corcheas) que suman un compás de 4/4 (múltiplo si n > 8)."""
    d = [1] * n
    while sum(d) < 8:
        d[int(rng.integers(n))] += 1
    return [Fraction(x, 2) for x in d]


def cmd_compose(a):
    n, k = a.length, a.free
    if not (3 <= n <= 7 and 1 <= k <= 4 and k < n and a.errors >= 0):
        raise Fail("se requiere 3 ≤ --length ≤ 7, 1 ≤ --free ≤ 4, --free < --length y --errors ≥ 0")
    form = a.form.upper()
    if not re.fullmatch(r"[A-Z]+", form):
        raise Fail("--form: solo letras")
    rng = np.random.default_rng(a.seed)
    letters = sorted(set(form))
    table = dict(zip(letters, choose(n, k, len(letters), rng)))
    rhythm = {x: cell(n, rng) for x in letters}
    scale, tonic = scale_pitches(a.key, "C4", "B5")
    base = next(i for i, p in enumerate(scale) if p % 12 == tonic)
    limit, seen, notes, t = (n - k) // 2, Counter(), [], Fraction(0)
    print(f"RS[{n},{k}] sobre GF(7): distancia {n - k + 1}, corrige {limit} erratas")
    for bar, letter in enumerate(form, 1):
        errors = min(limit, a.errors * seen[letter])
        seen[letter] += 1
        word = corrupt(table[letter], errors, rng)
        print(f"c.{bar:<3} {letter}  {' '.join(map(str, word))}   erratas {errors}")
        for s, d in zip(word, rhythm[letter]):     # la octava es libre: la más cercana a la nota anterior
            last = notes[-1][2] if notes else scale[base]
            p = min((scale[i] for i in range(len(scale)) if (i - base) % Q == s), key=lambda x: abs(x - last))
            notes.append((0, t, p, d, 80))
            t += d
    write_notes(a.out, notes)
    if a.table:
        with open(a.table, "w", encoding="utf-8") as f:
            json.dump(dict(n=n, k=k, key=a.key, motifs=table), f)
    print(f"→ {a.out}" + (f" y {a.table}" if a.table else ""))


def decode(line, cfg):
    scale, tonic = scale_pitches(cfg["key"], "C4", "B5")
    base = next(i for i, p in enumerate(scale) if p % 12 == tonic)
    n = cfg["n"]
    out = []
    for i in range(0, len(line), n):
        word = tuple((scale.index(p) - base) % Q if p in scale else -1 for _, p, _ in line[i:i + n])
        out.append(nearest(word, cfg["motifs"]))
    return out


def cmd_decode(a):
    with open(a.table, encoding="utf-8") as f:
        cfg = json.load(f)
    limit = (cfg["n"] - cfg["k"]) // 2
    for bar, (name, dist, tie) in enumerate(decode(melody(a.midi), cfg), 1):
        note = "  AMBIGUO" if tie else "  fuera de la garantía" if dist > limit else ""
        print(f"c.{bar:<3} {name}  erratas {dist}{note}")


def cmd_selftest(a):
    words = codewords(6, 2)
    check("distancia mínima 5 en RS[6,2]", min(hamming(x, y) for x, y in itertools.combinations(words, 2)) == 5)
    rng = np.random.default_rng(0)
    table = dict(zip("ABCD", choose(6, 2, 4, rng)))
    ok = True
    for _ in range(500):
        name = "ABCD"[rng.integers(4)]
        got = nearest(corrupt(table[name], int(rng.integers(3)), rng), table)
        ok &= got[0] == name and not got[2]
    check("500 motivos con hasta 2 erratas se reconocen", ok)
    print("SELFTEST OK")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Motivos como código Reed-Solomon")
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("compose")
    c.add_argument("-o", "--out", required=True)
    c.add_argument("--form", default="ABACABA")
    c.add_argument("--length", type=int, default=6)
    c.add_argument("--free", type=int, default=2)
    c.add_argument("--errors", type=int, default=1)
    c.add_argument("--key", default="C")
    c.add_argument("--table")
    c.add_argument("--seed", type=int, default=1)
    d = sp.add_parser("decode")
    d.add_argument("midi")
    d.add_argument("--table", required=True)
    sp.add_parser("selftest")
    return run_cli(ap, dict(compose=cmd_compose, decode=cmd_decode, selftest=cmd_selftest), argv)


from collections import Counter

if __name__ == "__main__":
    sys.exit(main())
