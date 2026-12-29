#!/usr/bin/env python3
"""
program_sampler.py — Program Sampler: variar e inventar música editando
programas .mprog (versión 0.1, prototipo).

En vez de generar notas se genera el PROGRAMA. Una edición pequeña en el código
(un motivo, un acorde, el orden de las frases) cambia coherentemente todas las
apariciones. De muchos programas mutados se elige uno al azar con peso
2^(−bits/temp): los más cortos (más regulares) salen más.

Necesita music_program_combined.py junto a este fichero.

  mutate  obra.mid|obra.mprog -o var.mid [--edits 3] [--ops motif,chord,...]
  invent  -o nueva.mid [--form AABA]       programa escrito desde cero
  selftest

Operadores: motif (cambia un intervalo de una definición) · chord (otro acorde
en fill, prog o harmony) · transform (retro/invert en un play) · shift
(transporta un play o use) · swap (intercambia dos motivos o frases).
Junto al MIDI se guarda el .mprog resultante. Un MIDI de entrada se comprime
antes con el motor «acordes» (puede tardar más de un minuto).
Qué NO es: «más corto» no significa «mejor»; hay que escucharlo.

@params v1
[mutate]
input      file io=in required  # .mid o .mprog
--out      file io=out ext=mid required alias=-o
--edits    int default=3 min=1
--ops      str default=motif,chord,transform,shift,swap
--samples  int default=40 min=1
--temp     float default=8.0 min=0.1
--seed     int default=1
[invent]
--out      file io=out ext=mid required alias=-o
--form     str default=AABA
--chords   str default="C Am F G7"
--seed     int default=1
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


def engine():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import music_program_combined as mp
    except ImportError:
        raise Fail("falta music_program_combined.py junto a este fichero")
    return mp


OPS = ("motif", "chord", "transform", "shift", "swap")
CHORD_RE = r"(?<![\w/])([A-G](?:#|b)?)(maj7|m7b5|dim7|sus4|sus2|m7|dim|aug|m|7)?(?=/|\s|$)"


def code_of(line):
    """(código, comentario): «#» solo abre comentario al principio o tras un espacio."""
    m = re.search(r"(^|\s)#(\s.*)?$", line)
    return (line[:m.start()], line[m.start():]) if m else (line, "")


def heads(lines, *kinds):
    return [i for i, x in enumerate(lines) if x.split() and x.split()[0] in kinds]


def mut_motif(lines, rng):
    cand = [i for i in heads(lines, "motif", "degrees") if len(code_of(lines[i])[0].split()) > 4]
    if not cand:
        return None
    i = int(rng.choice(cand))
    code, comment = code_of(lines[i])
    parts = code.split()
    j = int(rng.integers(4, len(parts)))
    o, s, d = parts[j].split(":")
    step = int(rng.choice([-2, -1, 1, 2]))
    parts[j] = f"{o}:{int(s) + step}:{d}"
    lines[i] = " ".join(parts) + comment
    return f"{parts[0]} {parts[1]}: nota {j - 2} {step:+d}"


def mut_chord(lines, rng):
    found = []
    for i in heads(lines, "fill", "prog", "harmony"):
        code = code_of(lines[i])[0]
        start = re.search(r"@\S+", code)
        if start:
            found += [(i, start.end() + m.start(), m) for m in re.finditer(CHORD_RE, code[start.end():])]
    if not found:
        return None
    i, at, m = found[int(rng.integers(len(found)))]
    root = NAMES.index(m[1]) if m[1] in NAMES else (_PC[m[1][0]] + (1 if "#" in m[1] else -1)) % 12
    step, kind = [(9, "m"), (4, "m"), (5, ""), (7, "7"), (2, "m")][int(rng.integers(5))]
    new = NAMES[(root + step) % 12] + kind
    end = at + len(m.group(0))
    lines[i] = lines[i][:at] + new + lines[i][end:]
    return f"línea {i + 1}: acorde {m.group(0)} → {new}"


def mut_transform(lines, rng):
    cand = heads(lines, "play")
    if not cand:
        return None
    i = int(rng.choice(cand))
    code, comment = code_of(lines[i])
    op = str(rng.choice(["retro", "invert"]))
    parts = code.split()
    if op in parts:
        parts.remove(op)
    else:
        parts.insert(5, op)
    lines[i] = lines[i][:len(lines[i]) - len(lines[i].lstrip())] + " ".join(parts) + comment
    return f"{parts[1]} @{parts[3].lstrip('@')}: {op}"


def mut_shift(lines, rng):
    cand = heads(lines, "use", "play")
    if not cand:
        return None
    i = int(rng.choice(cand))
    code, comment = code_of(lines[i])
    parts = code.split()
    k = 3 if parts[0] == "use" else 4
    m = re.fullmatch(r"([A-G])([#b]?)(-?\d+)", parts[k])
    if not m:
        return None
    step = int(rng.choice([-7, -5, 5, 7, 12, -12]))
    p = pitch_of(parts[k]) + step
    if not 24 <= p <= 100:
        return None
    parts[k] = NAMES[p % 12] + str(p // 12 - 1)
    lines[i] = lines[i][:len(lines[i]) - len(lines[i].lstrip())] + " ".join(parts) + comment
    return f"{parts[0]} {parts[1]} @{parts[k - 1 if parts[0] == 'use' else 3].lstrip('@')}: {step:+d} st"


def mut_swap(lines, rng):
    """Dos frases distintas en dos «use», o dos motivos del mismo nº de notas en dos «play»."""
    uses = heads(lines, "use")
    size = {}
    for i in heads(lines, "motif", "degrees"):
        p = code_of(lines[i])[0].split()
        size[p[1]] = (p[0], len(p) - 3)
    pairs = [(i, j, 1) for i in uses for j in uses if i < j and lines[i].split()[1] != lines[j].split()[1]]
    if not pairs:
        plays = heads(lines, "play")
        pairs = [(i, j, 1) for i in plays for j in plays if i < j
                 and lines[i].split()[1] != lines[j].split()[1]
                 and size.get(lines[i].split()[1]) == size.get(lines[j].split()[1])]
    if not pairs:
        return None
    i, j, _ = pairs[int(rng.integers(len(pairs)))]
    a, b = lines[i].split()[1], lines[j].split()[1]
    lines[i] = re.sub(rf"^(\s*\S+\s+){a}\b", rf"\g<1>{b}", lines[i])
    lines[j] = re.sub(rf"^(\s*\S+\s+){b}\b", rf"\g<1>{a}", lines[j])
    return f"intercambio {a} ↔ {b} (líneas {i + 1} y {j + 1})"


def valid(mp, text):
    try:
        piece, _ = mp.parse_program(text)
    except (mp.ProgramError, ValueError, KeyError, IndexError):
        return None
    ok = piece.notes and all(0 <= p <= 127 and t >= 0 for _, t, p, _, _ in piece.notes)
    return piece if ok else None


def mutate(mp, text, edits, ops, samples, temp, rng):
    base = valid(mp, text)
    if base is None:
        raise Fail("el programa de entrada no es válido")
    keys = Counter(base.keys())
    pool = []
    for _ in range(samples):
        lines, log = text.splitlines(), []
        for _ in range(edits * 6):
            if len(log) == edits:
                break
            trial = list(lines)
            what = globals()["mut_" + str(rng.choice(ops))](trial, rng)
            if what and valid(mp, "\n".join(trial) + "\n") is not None:
                lines = trial
                log.append(what)
        new = "\n".join(lines) + "\n"
        piece = valid(mp, new)
        same = sum((keys & Counter(piece.keys())).values())
        if log and same < len(base.notes):
            pool.append((mp.neutral_bits(new), new, piece, log, 1 - same / len(base.notes)))
    if not pool:
        raise Fail("ninguna edición aplicable cambió las notas")
    bits = np.array([c[0] for c in pool])
    w = np.exp(-(bits - bits.min()) * math.log(2) / temp)
    return pool[int(rng.choice(len(pool), p=w / w.sum()))], mp.neutral_bits(text), len(pool)


def save(mp, out, text, piece):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    mp.write_midi(piece, out)
    prog = os.path.splitext(out)[0] + ".mprog"
    with open(prog, "w", encoding="utf-8") as f:
        f.write(text)
    return prog


def cmd_mutate(a):
    mp = engine()
    ops = [x.strip() for x in a.ops.split(",") if x.strip()]
    if not ops or set(ops) - set(OPS):
        raise Fail(f"--ops: elige entre {', '.join(OPS)}")
    if a.edits < 1 or a.samples < 1 or a.temp <= 0:
        raise Fail("--edits y --samples ≥ 1, --temp > 0")
    if a.input.lower().endswith(".mprog"):
        with open(a.input, encoding="utf-8") as f:
            text = f.read()
    else:
        print("comprimiendo (motor acordes)…")
        try:
            text = mp.compress(mp.read_midi(a.input), os.path.basename(a.input), engine="acordes")[0]
        except mp.ProgramError as e:
            raise Fail(str(e))
    rng = np.random.default_rng(a.seed)
    (bits, new, piece, log, changed), before, n = mutate(mp, text, a.edits, ops, a.samples, a.temp, rng)
    prog = save(mp, a.out, new, piece)
    for x in log:
        print("  " + x)
    print(f"{n} candidatos · programa {before:.0f} → {bits:.0f} bits · {changed:.0%} de las notas cambian → {a.out}, {prog}")


def invent(form, chords, rng):
    head = ["mprog 2", "tpb 480", "voice v1 track=1 channel=0", "voice v2 track=2 channel=0"]
    order = rng.permutation(3).tolist() + [1]
    head.append("figure F = " + " ".join(f"{Fraction(i, 2)}:{p}:1/2" for i, p in enumerate((order * 2)[:8])))
    body = []
    for k, letter in enumerate(sorted(set(form))):
        contour = np.cumsum([0] + [int(x) for x in rng.choice([-2, -1, 1, 2], 4)])
        head.append(f"degrees M{letter} = " + " ".join(f"{t}:{s}:{d}" for t, s, d in
                    zip(("0", "1/2", "1", "2", "3"), contour, ("1/2", "1/2", "1", "1", "1"))))
        prog = chords[k % len(chords):] + chords[:k % len(chords)]
        body.append(f"phrase {letter} @0 C5")
        body.append("  prog F v2 @0 every=4 " + " ".join(f"{c}/C3" for c in prog))
        for bar in range(len(prog)):
            start = ["C5", "A4", "E5", "G4"][int(rng.integers(4))] if bar % 2 else "C5"
            body.append(f"  play M{letter} v1 @{4 * bar} {start} scale=C" + (" invert" if bar == len(prog) - 1 else ""))
        body.append("end")
    length = 4 * len(chords)
    body += [f"use {letter} @{i * length} C5" for i, letter in enumerate(form)]
    return "\n".join(head + [""] + body) + "\n"


def cmd_invent(a):
    mp = engine()
    form, chords = a.form.upper(), a.chords.split()
    if not re.fullmatch(r"[A-Z]+", form) or not chords or not all(re.fullmatch(CHORD_RE, c) for c in chords):
        raise Fail("--form: letras; --chords: acordes separados por espacios (C Am F G7)")
    text = invent(form, chords, np.random.default_rng(a.seed))
    try:
        piece, _ = mp.parse_program(text)
    except mp.ProgramError as e:
        raise Fail(str(e))
    prog = save(mp, a.out, text, piece)
    print(f"{len(piece.notes)} notas · {mp.neutral_bits(text):.0f} bits → {a.out}, {prog}")


def cmd_selftest(a):
    mp = engine()
    rng = np.random.default_rng(0)
    text = invent("AABA", ["C", "Am", "F", "G7"], rng)
    base = valid(mp, text)
    check("el programa inventado es válido", base is not None and len(base.notes) > 100, f"{len(base.notes)} notas")
    for op in OPS:
        (_, new, piece, log, changed), _, _ = mutate(mp, text, 1, [op], 12, 8.0, rng)
        check(f"operador {op}", changed > 0 and valid(mp, new) is not None, f"{log[0]} ({changed:.0%})")
    print("SELFTEST OK")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Muestreo y mutación de programas .mprog")
    sp = ap.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("mutate")
    m.add_argument("input")
    m.add_argument("-o", "--out", required=True)
    m.add_argument("--edits", type=int, default=3)
    m.add_argument("--ops", default=",".join(OPS))
    m.add_argument("--samples", type=int, default=40)
    m.add_argument("--temp", type=float, default=8.0)
    m.add_argument("--seed", type=int, default=1)
    i = sp.add_parser("invent")
    i.add_argument("-o", "--out", required=True)
    i.add_argument("--form", default="AABA")
    i.add_argument("--chords", default="C Am F G7")
    i.add_argument("--seed", type=int, default=1)
    sp.add_parser("selftest")
    return run_cli(ap, dict(mutate=cmd_mutate, invent=cmd_invent, selftest=cmd_selftest), argv)


from collections import Counter

if __name__ == "__main__":
    sys.exit(main())
