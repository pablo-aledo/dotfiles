#!/usr/bin/env python3
"""
plr_variations.py — PLR Variations: rearmonización por operaciones
neo-riemannianas (versión 0.1).

Fundamento
  P (paralelo), L (Leittonwechsel) y R (relativo) convierten una tríada mayor en
  menor, y viceversa, moviendo una sola voz. Las palabras en P/L/R forman caminos
  armónicos; vary detecta la tríada de cada compás, le aplica una operación y
  mueve cada nota del acorde a la nota correspondiente por el camino más corto.

Subcomandos
  path  C Ab --len 3             caminos de longitud exacta entre dos tríadas
  cycle C --ops PL -o out.mid    repite las operaciones hasta volver al inicio
  vary  obra.mid -o out.mid [--ops P,R,L] [--every 2] [--cumulative]
        las operaciones de --ops se turnan en los compases variados;
        «-» deja el compás igual; admite palabras (PL)
  selftest

Limitaciones: un acorde por compás; séptimas reducidas a su tríada y compases
disminuidos/aumentados/sus sin tocar; las notas extrañas al acorde se conservan
(pueden chocar con la armonía nueva: escúchalo).
"""
import argparse, itertools, sys
from mu_core import (read_notes, write_notes, rewrite_notes, bars_of, detect_chord, parse_chord,
                     Note, NOTE_NAMES, die)

def plr(t, op):
    r, minor = t
    step = {"P": 0, "L": 8, "R": 3} if minor else {"P": 0, "L": 4, "R": 9}
    return (r + step[op]) % 12, not minor

def pcs(t):
    return [(t[0] + i) % 12 for i in ((0, 3, 7) if t[1] else (0, 4, 7))]

def name(t):
    return NOTE_NAMES[t[0]] + ("m" if t[1] else "")

def mapping(a, b):
    """{pc de a: desplazamiento en semitonos} de movimiento total mínimo hacia b"""
    signed = lambda x, y: (y - x + 6) % 12 - 6
    best = min(itertools.permutations(pcs(b)), key=lambda p: sum(abs(signed(x, y)) for x, y in zip(pcs(a), p)))
    return {x: signed(x, y) for x, y in zip(pcs(a), best)}

def apply_word(t, word):
    for op in word:
        if op != "-": t = plr(t, op)
    return t

def walks(a, b, length):
    """palabras de longitud exacta sin repetir operación consecutiva (PP = identidad)"""
    out = []
    def rec(t, w):
        if len(w) == length:
            if t == b: out.append(w)
            return
        for op in "PLR":
            if not w or w[-1] != op: rec(plr(t, op), w + op)
    rec(a, "")
    return out

def parse(s):
    r, q, _ = parse_chord(s)
    if q not in ("", "m"): die(f"solo tríadas mayores o menores: {s}")
    return r, q == "m"

def cmd_path(a):
    ws = walks(parse(a.a), parse(a.b), a.len)
    if not ws: print("sin caminos de esa longitud (la paridad cambia mayor↔menor)")
    for w in ws:
        t = parse(a.a); seq = [name(t)]
        for op in w: t = plr(t, op); seq.append(name(t))
        print(w, " → ".join(seq))

def cycle(start, ops):
    t, seq = start, [start]
    for i in range(96):
        t = plr(t, ops[i % len(ops)])
        if t == start and (i + 1) % len(ops) == 0: break
        seq.append(t)
    return seq

def cmd_cycle(a):
    if not a.ops or set(a.ops) - set("PLR"): die("--ops solo admite P, L, R")
    seq = cycle(parse(a.chord), a.ops); voicing = [60 + (p - 60) % 12 for p in pcs(seq[0])]
    notes, prev = [], seq[0]
    for i, t in enumerate(seq):
        if i:
            m = mapping(prev, t); voicing = [v + m[v % 12] for v in voicing]; prev = t
        notes += [Note(i * 4, 4, v, 70) for v in voicing]
    write_notes(a.output, [notes], a.bpm); print(" ".join(name(t) for t in seq), "→", a.output)

def vary(info, ops, every=1, cumulative=False):
    out, log, k, acc = [], [], 0, ""
    for b, bar in enumerate(bars_of(info)):
        ch = detect_chord(bar) if bar else None
        q = ch and {"": False, "7": False, "maj7": False, "m": True, "m7": True}.get(ch[1])
        if q is None or (b + 1) % every:
            if not (cumulative and q is not None and acc):
                out += bar; continue
        src = (ch[0], q)
        if (b + 1) % every == 0:
            w = ops[k % len(ops)]; k += 1
            if cumulative: acc += w
        word = acc if cumulative else w
        dst = apply_word(src, word); m = mapping(src, dst)
        for n in bar:
            out.append(Note(n.on, n.dur, n.pitch + m.get(n.pitch % 12, 0), n.vel, n.track, n.ch))
        log.append((b, name(src), word, name(dst)))
    return out, log

def cmd_vary(a):
    ops = a.ops.upper().split(",")
    if any(set(o) - set("PLR-") or not o for o in ops): die("--ops solo admite P, L, R, -")
    info = read_notes(a.midi); out, log = vary(info, ops, a.every, a.cumulative)
    for b, s, w, d in log: print(f"compás {b:>3}: {s} —{w}→ {d}")
    rewrite_notes(a.midi, a.output, out); print("→", a.output)

def selftest(a=None):
    C = (0, False)
    ok = [name(plr(C, "P")) == "Cm", name(plr(C, "R")) == "Am", name(plr(C, "L")) == "Em",
          all(apply_word(C, o + o) == C for o in "PLR"),
          len(cycle(C, "PL")) == 6, len(cycle(C, "LR")) == 24,
          "PL" in walks(C, apply_word(C, "PL"), 2)]
    info = dict(notes=[Note(0, 4, p) for p in (48, 64, 67)], bar_beats=4.0)
    ok.append(sorted(n.pitch for n in vary(info, ["P"])[0]) == [48, 63, 67])
    print("SELFTEST", "OK" if all(ok) else f"FALLO {ok}"); return 0 if all(ok) else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Variaciones P/L/R")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("path"); p.add_argument("a"); p.add_argument("b"); p.add_argument("--len", type=int, default=3, choices=range(1, 13)); p.set_defaults(f=cmd_path)
    p = sp.add_parser("cycle"); p.add_argument("chord"); p.add_argument("--ops", default="PL"); p.add_argument("-o", "--output", required=True); p.add_argument("--bpm", type=float, default=90); p.set_defaults(f=cmd_cycle)
    p = sp.add_parser("vary"); p.add_argument("midi"); p.add_argument("-o", "--output", required=True); p.add_argument("--ops", default="P,R,L")
    p.add_argument("--every", type=int, default=1); p.add_argument("--cumulative", action="store_true"); p.set_defaults(f=cmd_vary)
    sp.add_parser("selftest").set_defaults(f=selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
