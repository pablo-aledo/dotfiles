#!/usr/bin/env python3
"""
rate_distortion.py — Rate Distortion: el esqueleto de una melodía a distintos
niveles de detalle (versión 0.1, prototipo).

Comprimir CON pérdida: se conservan algunas notas (la TASA, en bits) y un
decodificador rellena los huecos entre ellas (la DISTORSIÓN es la distancia al
original). Cada hueco se rellena con uno de cuatro gestos: hold (mantener),
line (escala hacia la siguiente), upper/lower (bordadura). Para cada λ se
minimiza  tasa + λ·distorsión  EXACTAMENTE por programación dinámica. λ grande
= casi el original; λ pequeño = solo el esqueleto. El ritmo de ataques del
original se mantiene salvo en «hold», que alarga la nota.

  curve    obra.mid                        curva tasa-distorsión
  reduce   obra.mid -o r.mid --level L     L = 0 (original) … 1 (esqueleto)
  vary     obra.mid -o v.mid --level L     mismo esqueleto, otros gestos (--seed)
  selftest

--program añade a «curve» los bits del programa que escribe
music_program_combined.py (debe estar junto a este fichero) para cada versión.
Qué NO es: un análisis schenkeriano; la distancia es solo de altura en
semitonos, ponderada por duración y posición métrica (compases de 4).

@params v1
[curve]
midi      file io=in ext=mid required
--voice   int min=1
--key     str default=C
--program bool default=false
[reduce]
midi      file io=in ext=mid required
--out     file io=out ext=mid required alias=-o
--level   float default=0.5 min=0.0 max=1.0
--voice   int min=1
--key     str default=C
[vary]
midi      file io=in ext=mid required
--out     file io=out ext=mid required alias=-o
--level   float default=0.5 min=0.0 max=1.0
--voice   int min=1
--key     str default=C
--seed    int default=1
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


GESTURES = ("hold", "line", "upper", "lower")
MAXGAP = 16


def rebuild(i, j, gesture, pitches, scale):
    """Alturas de las notas i+1 … j-1 a partir de las notas conservadas i y j (j puede ser n)."""
    a = pitches[i]
    b = pitches[j] if j < len(pitches) else a
    n = j - i - 1
    if gesture == "hold":
        return [None] * n
    near = lambda x: min(scale, key=lambda s: (abs(s - x), s))
    if gesture == "line":
        ia, ib = scale.index(near(a)), scale.index(near(b))
        return [scale[round(ia + (ib - ia) * k / (n + 1))] for k in range(1, n + 1)]
    k = scale.index(near(a))
    step = 1 if gesture == "upper" else -1
    other = scale[min(len(scale) - 1, max(0, k + step))]
    return [other if x % 2 == 0 else a for x in range(n)]


def weights(line):
    return [float(d) * (2 if t % 4 == 0 else 1.5 if t % 1 == 0 else 1) for t, _, d in line]


def optimise(line, scale, lam):
    """-> [(i, gesto, j)] óptimo. La primera nota siempre se conserva."""
    n = len(line)
    pitches, w = [p for _, p, _ in line], weights(line)
    note_bits = math.log2(len(scale)) + 2        # altura + «hasta dónde»
    best, back = [math.inf] * (n + 1), [None] * (n + 1)
    best[0] = 0.0
    for i in range(n):
        if best[i] == math.inf:
            continue
        for j in range(i + 1, min(n, i + MAXGAP) + 1):
            for g in GESTURES if j > i + 1 else ("hold",):
                got = rebuild(i, j, g, pitches, scale)
                dist = sum(w[i + 1 + k] * min(12, abs((pitches[i] if x is None else x) - pitches[i + 1 + k]))
                           for k, x in enumerate(got))
                rate = note_bits + (2 if j > i + 1 else 0)
                cost = best[i] + rate + lam * dist
                if cost < best[j]:
                    best[j], back[j] = cost, (i, g)
    path, j = [], n
    while j > 0:
        i, g = back[j]
        path.append((i, g, j))
        j = i
    return path[::-1]


def decode(line, scale, path):
    pitches = [p for _, p, _ in line]
    out = []
    for i, g, j in path:
        t, p, d = line[i]
        got = rebuild(i, j, g, pitches, scale)
        if g == "hold" and j > i + 1:
            out.append((t, p, line[j - 1][0] + line[j - 1][2] - t))
            continue
        out.append((t, p, d))
        out += [(line[k][0], x, line[k][2]) for k, x in zip(range(i + 1, j), got)]
    return out


def measure(line, scale, path):
    n = len(line)
    bits = len(path) * (math.log2(len(scale)) + 2) + 2 * sum(j > i + 1 for i, _, j in path)
    pitches, w = [p for _, p, _ in line], weights(line)
    err = 0.0
    for i, g, j in path:
        for k, x in zip(range(i + 1, j), rebuild(i, j, g, pitches, scale)):
            err += w[k] * min(12, abs((pitches[i] if x is None else x) - pitches[k]))
    return bits / n, err / sum(w), len(path)


def lam_of(level):
    return 1e9 if level <= 0 else 0.0 if level >= 1 else 30 * 0.01 ** level    # escala logarítmica de λ


def setup(a):
    line = melody(a.midi, a.voice)
    scale, _ = scale_pitches(a.key, "C0", "C9")
    # las notas cromáticas del original entran en la escala solo como notas conservadas
    scale = sorted(set(scale))
    return line, scale


def emit(path, notes):
    write_notes(path, [(0, t, p, d, 80) for t, p, d in notes])


def program_bits(notes, tmp):
    try:
        import music_program_combined as mp
    except ImportError:
        raise Fail("--program necesita music_program_combined.py junto a este fichero")
    f = os.path.join(tmp, "x.mid")
    emit(f, notes)
    text, _, _ = mp.compress(mp.read_midi(f), engine="acordes")
    return mp.neutral_bits(text)


def cmd_curve(a):
    line, scale = setup(a)
    print(f"{len(line)} notas\n  nivel  conservadas  bits/nota  distorsión (st)" + ("  bits programa" if a.program else ""))
    with tempfile.TemporaryDirectory() as tmp:
        for level in (0, 0.2, 0.4, 0.6, 0.8, 1):
            path = optimise(line, scale, lam_of(level))
            r, d, k = measure(line, scale, path)
            extra = f"  {program_bits(decode(line, scale, path), tmp):>13.0f}" if a.program else ""
            print(f"  {level:>5}  {k:>11}  {r:>9.2f}  {d:>15.2f}{extra}")


def cmd_reduce(a):
    line, scale = setup(a)
    path = optimise(line, scale, lam_of(a.level))
    emit(a.out, decode(line, scale, path))
    r, d, k = measure(line, scale, path)
    print(f"{k}/{len(line)} notas conservadas · {r:.2f} bits/nota · distorsión {d:.2f} st → {a.out}")


def cmd_vary(a):
    line, scale = setup(a)
    path = optimise(line, scale, lam_of(a.level))
    rng = np.random.default_rng(a.seed)
    new = [(i, str(rng.choice(["line", "upper", "lower", g], p=[.3, .15, .15, .4])) if j > i + 1 else g, j)
           for i, g, j in path]
    out = decode(line, scale, new)
    emit(a.out, out)
    changed = sum(x[1] != y[1] for x, y in zip(path, new))
    print(f"{len(path)} notas de esqueleto · {changed} huecos con otro gesto · {len(out)} notas → {a.out}")


def cmd_selftest(a):
    scale, _ = scale_pitches("C", "C0", "C9")
    ps = [60, 62, 64, 65, 67, 65, 64, 62, 60, 72, 60, 72]
    line = [(Fraction(k), p, Fraction(1)) for k, p in enumerate(ps)]
    exact = optimise(line, scale, 1e9)
    check("nivel 0 devuelve el original", decode(line, scale, exact) == line)
    curve = [measure(line, scale, optimise(line, scale, lam_of(v))) for v in (0, .3, .6, .9, 1)]
    check("tasa no creciente y distorsión no decreciente",
          all(a[0] >= b[0] - 1e-9 and a[1] <= b[1] + 1e-9 for a, b in zip(curve, curve[1:])))
    check("una escala recta se resume en sus extremos",
          len(optimise(line[:5], scale, 5.0)) <= 2, str(optimise(line[:5], scale, 5.0)))
    print("SELFTEST OK")


def add_input(p):
    p.add_argument("midi")
    p.add_argument("--voice", type=int)
    p.add_argument("--key", default="C")


def add_output(p):
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--level", type=float, default=0.5)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Tasa-distorsión melódica")
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("curve")
    r = sp.add_parser("reduce")
    v = sp.add_parser("vary")
    add_input(c)
    add_input(r)
    add_input(v)
    c.add_argument("--program", action="store_true")
    add_output(r)
    add_output(v)
    v.add_argument("--seed", type=int, default=1)
    sp.add_parser("selftest")
    return run_cli(ap, dict(curve=cmd_curve, reduce=cmd_reduce, vary=cmd_vary, selftest=cmd_selftest), argv)


if __name__ == "__main__":
    sys.exit(main())
