#!/usr/bin/env python3
"""
arithmetic_composer.py — Arithmetic Composer: el descompresor como compositor
(versión 0.1, prototipo).

Un compresor convierte música probable en pocos bits. Al revés: cualquier cadena
de bits, decodificada con un modelo musical, da música probable. Aquí los bits
de un texto o fichero se decodifican aritméticamente (exacto, con enteros) y
«recover» los devuelve desde el MIDI.

Modelo: cada símbolo es (movimiento en grados de la escala, duración); contexto
= movimiento anterior. Se aprende de --train (su voz superior) y, sin corpus,
favorece los pasos. --curve fija, compás a compás (4 pulsos), la INFORMACIÓN
objetivo en bits por nota: se ajusta la temperatura del modelo para que su
entropía valga eso.

  compose  --text "..." | --data F | --seed N   -o salida.mid
  recover  salida.mid [--out F]                 recupera los bytes
  selftest

Los parámetros del modelo se guardan en el MIDI (evento de texto); si usaste
--train, «recover» necesita el mismo fichero. Si editas las notas, el mensaje
se pierde. Qué NO es: un modelo de estilo serio (orden 1, sin armonía).

@params v1
[compose]
--out    file io=out ext=mid required alias=-o
--text   str
--data   file io=in
--seed   int  # si no hay --text ni --data: 32 bytes al azar
--train  file io=in ext=mid
--curve  str default="2.5"  format="bits por nota, por compás: 1.5,2,3,3.5"
--key    str default=C
--low    str default=C4
--high   str default=C6
[recover]
midi     file io=in ext=mid required
--train  file io=in ext=mid
--out    file io=out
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


import json

DURS = [Fraction(1, 2), Fraction(1), Fraction(3, 2), Fraction(2)]
MOVES = list(range(-7, 8))
SYMS = [(m, d) for m in MOVES for d in DURS]
TOTAL = 1 << 16


def train_counts(path, scale):
    counts = {m: np.full(len(SYMS), 0.02) for m in MOVES}
    if path is None:
        for ctx in MOVES:
            for k, (m, d) in enumerate(SYMS):
                prior = math.exp(-abs(m) / 1.6) * (0.15 if m == 0 else 1) * {Fraction(1, 2): 3, Fraction(1): 4,
                        Fraction(3, 2): .7, Fraction(2): 1}[d]
                if abs(ctx) >= 3 and m * ctx >= 0:
                    prior *= 0.3
                counts[ctx][k] += prior * 20
        return counts
    line = melody(path)
    steps = [min(range(len(scale) * 3), key=lambda i: abs(scale[i % len(scale)] + 12 * (i // len(scale) - 1) - p))
             for _, p, _ in line]
    per_oct = max(1, sum(1 for p in scale if p < scale[0] + 12))
    degree = []
    for _, p, _ in line:        # grado absoluto: octava·7 + posición en la escala
        octave, rel = divmod(p - scale[0], 12)
        degree.append(octave * per_oct + min(range(per_oct), key=lambda i: abs(scale[i] - scale[0] - rel)))
    ctx = 0
    for (a, b, (_, _, d)) in zip(degree, degree[1:], line[1:]):
        m = max(-7, min(7, b - a))
        dur = min(DURS, key=lambda x: abs(x - d))
        counts[ctx][SYMS.index((m, dur))] += 1
        ctx = m
    return counts


def frequencies(counts, allowed, target):
    """Frecuencias enteras (suman TOTAL) con entropía ≈ target bits."""
    base = np.log(counts[allowed])

    def dist(temp):
        x = base / temp
        p = np.exp(x - x.max())
        return p / p.sum()

    lo, hi = 0.05, 50.0
    for _ in range(40):
        mid = math.sqrt(lo * hi)
        p = dist(mid)
        if -(p * np.log2(p + 1e-300)).sum() < target:
            lo = mid
        else:
            hi = mid
    p = dist(mid)
    f = np.maximum(1, np.floor(p * (TOTAL - len(p))).astype(int))
    f[int(f.argmax())] += TOTAL - int(f.sum())
    return [int(x) for x in f]


class State:
    def __init__(self, scale, tonic, counts, curve):
        self.scale, self.counts, self.curve = scale, counts, curve
        start = [i for i, p in enumerate(scale) if p % 12 == tonic]
        self.i, self.ctx, self.t = start[0], 0, Fraction(0)

    def table(self):
        allowed = [k for k, (m, _) in enumerate(SYMS) if 0 <= self.i + m < len(self.scale)]
        bar = int(self.t // 4)
        return allowed, frequencies(self.counts[self.ctx], allowed, self.curve[bar % len(self.curve)])

    def take(self, k):
        m, d = SYMS[k]
        self.i += m
        note = (0, self.t, self.scale[self.i], d, 80)
        self.ctx, self.t = m, self.t + d
        return note


def decode(data, state):
    """bytes → notas. Se emite hasta que el intervalo es menor que 2^-L."""
    msg = len(data).to_bytes(2, "big") + data
    L = 8 * len(msg)
    x = int.from_bytes(msg, "big")          # el mensaje es x / 2^L
    low, width, scale, notes = 0, 1, 1, []  # intervalo [low, low+width) / scale
    while width << L > scale:
        allowed, f = state.table()
        scale *= TOTAL
        pos = x * scale - (low * TOTAL << L)      # posición de x dentro del intervalo
        cum = 0
        for k, fk in zip(allowed, f):
            if pos < (width * (cum + fk)) << L:
                break
            cum += fk
        low, width = low * TOTAL + width * cum, width * fk
        notes.append(state.take(k))
    return notes


def encode(symbols, state):
    low, width, scale = 0, 1, 1
    for k in symbols:
        allowed, f = state.table()
        if k not in allowed:
            raise Fail("las notas no corresponden a este modelo")
        j = allowed.index(k)
        low, width, scale = low * TOTAL + width * sum(f[:j]), width * f[j], scale * TOTAL
        state.take(k)
    head = (low << 16) // scale
    for n in (head, head + 1):
        L = 8 * (n + 2)
        x = -((-low << L) // scale)         # primer múltiplo de 2^-L ≥ low
        if x * scale < (low + width) << L and x >> (8 * n) == n:
            return x.to_bytes(n + 2, "big")[2:]
    raise Fail("el MIDI no contiene un mensaje completo (¿notas editadas o parámetros distintos?)")


def make_state(cfg, train):
    scale, tonic = scale_pitches(cfg["key"], cfg["low"], cfg["high"])
    curve = [float(v) for v in cfg["curve"].split(",")]
    if not curve or any(not 0.1 <= v <= 5.5 for v in curve):
        raise Fail("--curve: valores entre 0.1 y 5.5 bits")
    return State(scale, tonic, train_counts(train, scale), curve), scale


def cmd_compose(a):
    if a.text is not None:
        data = a.text.encode()
    elif a.data:
        with open(a.data, "rb") as f:
            data = f.read()
    else:
        data = np.random.default_rng(a.seed or 0).bytes(32)
    if len(data) > 4000:
        raise Fail("máximo 4000 bytes")
    cfg = dict(key=a.key, low=a.low, high=a.high, curve=a.curve, trained=bool(a.train))
    state, _ = make_state(cfg, a.train)
    notes = decode(data, state)
    write_notes(a.out, notes, text="arith " + json.dumps(cfg))
    print(f"{len(data)} bytes → {len(notes)} notas ({8 * (len(data) + 2) / len(notes):.2f} bits/nota) → {a.out}")


def recover(path, train):
    cfg = None
    for track in mido.MidiFile(path).tracks:
        for m in track:
            if m.type == "text" and m.text.startswith("arith "):
                cfg = json.loads(m.text[6:])
    if cfg is None:
        raise Fail("el MIDI no lo generó arithmetic_composer")
    if cfg["trained"] != bool(train):
        raise Fail("usa --train igual que al componer")
    state, scale = make_state(cfg, train)
    i, symbols = state.i, []
    for _, p, d in melody(path):
        if p not in scale or (scale.index(p) - i, d) not in SYMS:
            raise Fail("hay notas que este modelo no puede haber generado")
        symbols.append(SYMS.index((scale.index(p) - i, d)))
        i = scale.index(p)
    return encode(symbols, state)


def cmd_recover(a):
    data = recover(a.midi, a.train)
    if a.out:
        with open(a.out, "wb") as f:
            f.write(data)
        print(f"{len(data)} bytes → {a.out}")
    else:
        print(data.decode("utf-8", "replace"))


def cmd_selftest(a):
    rng = np.random.default_rng(0)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "a.mid")
        ok = True
        for n in [0, 1, 2, 5, 40] + [int(rng.integers(1, 60)) for _ in range(25)]:
            data = rng.bytes(n) if n % 3 else bytes(n)
            cfg = dict(key="Am", low="A3", high="A5", curve="1,2.5,4", trained=False)
            write_notes(path, decode(data, make_state(cfg, None)[0]), text="arith " + json.dumps(cfg))
            ok &= recover(path, None) == data
        check("ida y vuelta bytes → MIDI → bytes (30 casos)", ok)
        lens = []
        for h in ("1", "4"):
            cfg = dict(key="C", low="C4", high="C6", curve=h, trained=False)
            lens.append(len(decode(bytes(range(64)), make_state(cfg, None)[0])))
        check("menos bits por nota = más notas para el mismo mensaje", lens[0] > 2 * lens[1], str(lens))
    print("SELFTEST OK")


def main(argv=None):
    ap = argparse.ArgumentParser(description="El descompresor como compositor")
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("compose")
    c.add_argument("-o", "--out", required=True)
    c.add_argument("--text")
    c.add_argument("--data")
    c.add_argument("--seed", type=int)
    c.add_argument("--train")
    c.add_argument("--curve", default="2.5")
    c.add_argument("--key", default="C")
    c.add_argument("--low", default="C4")
    c.add_argument("--high", default="C6")
    r = sp.add_parser("recover")
    r.add_argument("midi")
    r.add_argument("--train")
    r.add_argument("--out")
    sp.add_parser("selftest")
    return run_cli(ap, dict(compose=cmd_compose, recover=cmd_recover, selftest=cmd_selftest), argv)


if __name__ == "__main__":
    sys.exit(main())
