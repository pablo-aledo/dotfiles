#!/usr/bin/env python3
"""
voice_coupling.py — Voice Coupling: dos voces con la dependencia dosificada en
bits (versión 0.1, prototipo).

La voz guía es un paseo por la escala. La que sigue responde un tiempo después:
  P ∝ paso_natural(nota | anterior) · exp(β · encaje(nota, guía anterior))
donde «encaje» premia 3ª/6ª bajo la guía (y algo 5ª/8ª). La ENTROPÍA DE
TRANSFERENCIA guía→seguidora, H(F_t | F_t-1) − H(F_t | F_t-1, G_t-1), se calcula
EXACTA sobre la cadena conjunta y β se ajusta por bisección al valor pedido:
0 bits = voces independientes; más bits = la seguidora obedece más.
--plan reparte el liderazgo: "A:0,A:0.5,B:0.5" = compases guiados por la voz
superior (A) o la inferior (B) con esos bits.

  compose  -o duo.mid [--plan ...]
  measure  obra.mid            transferencia en ambos sentidos entre dos voces
  selftest

«measure» estima cuánto ayuda la distancia a la otra voz (un ataque antes) a
predecir el movimiento, y resta la media con esa voz rotada al azar (sesgo de
muestra corta); no es la cifra exacta del modelo. Qué NO es: contrapunto; no vigila paralelas ni resoluciones.

@params v1
[compose]
--out   file io=out ext=mid required alias=-o
--plan  str default="A:0,A:0.3,A:0.6,B:0.6"  format="voz:bits,…"
--bars  int default=4 min=1  # compases por tramo
--key   str default=C
--seed  int default=1
[measure]
midi    file io=in ext=mid required
--lead  int default=1 min=1
--follow int default=2 min=1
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


def walk_matrix(n):
    d = np.abs(np.subtract.outer(np.arange(n), np.arange(n)))
    M = np.where(d == 0, 0.15, np.exp(-d / 1.3))
    return M / M.sum(1, keepdims=True)


def affinity(lead, follow, sign):
    """sign = +1 si sigue la voz grave (queda debajo), −1 si sigue la aguda."""
    iv = sign * (lead[:, None] - follow[None, :])
    return np.select([iv == 2, iv == 5, iv == 9, iv % 7 == 0, iv % 7 == 4], [3.0, 2.0, 1.5, 0.5, 0.5], 0.0)


class Duo:
    """Guía y seguidora sobre grados absolutos; los registros dan el signo."""

    def __init__(self, scale_len, lead_range, follow_range, sign):
        self.lead, self.follow = np.arange(*lead_range), np.arange(*follow_range)
        self.G, self.F = walk_matrix(len(self.lead)), walk_matrix(len(self.follow))
        self.aff = affinity(self.lead, self.follow, sign)

    def conditional(self, beta):
        """P[f_prev, g, f]."""
        e = beta * self.aff
        P = self.F[:, None, :] * np.exp(e - e.max(1, keepdims=True))[None, :, :]
        return P / P.sum(2, keepdims=True)

    def transfer(self, beta):
        P = self.conditional(beta)
        nf, ng = len(self.follow), len(self.lead)
        J = np.full((nf, ng), 1 / (nf * ng))          # estado: (f_t-1, g_t-1)
        for _ in range(150):
            new = np.einsum("fg,fgx,gy->xy", J, P, self.G, optimize=True)
            done = np.abs(new - J).sum() < 1e-10
            J = new
            if done:
                break
        full = J[:, :, None] * P                      # (f_prev, g_prev, f)
        marg = full.sum(1)                            # (f_prev, f)
        H = lambda p: float(-(p[p > 0] * np.log2(p[p > 0])).sum())
        return (H(marg) - H(marg.sum(1))) - (H(full) - H(J))

    def beta_for(self, bits):
        if bits <= 0:
            return 0.0, 0.0
        lo, hi = 0.0, 8.0
        top = self.transfer(hi)
        if bits >= top:
            return hi, top
        for _ in range(18):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if self.transfer(mid) < bits else (lo, mid)
        return mid, self.transfer(mid)


def cmd_compose(a):
    scale, tonic = scale_pitches(a.key, "C2", "B6")
    base = next(i for i, p in enumerate(scale) if p % 12 == tonic and p >= 48)
    ranges = {"A": (base + 7, base + 15), "B": (base, base + 8)}
    try:
        plan = [(s.split(":")[0].strip().upper(), float(s.split(":")[1])) for s in a.plan.split(",")]
        assert all(v in ranges and bits >= 0 for v, bits in plan)
    except (ValueError, IndexError, AssertionError):
        raise Fail("--plan: elementos A:bits o B:bits separados por comas")
    if a.bars < 1:
        raise Fail("--bars ≥ 1")
    rng = np.random.default_rng(a.seed)
    pos, notes, t = {"A": 3, "B": 0}, [], 0
    print("tramo  guía  pedido  logrado (bits de transferencia)")
    for k, (who, bits) in enumerate(plan, 1):
        other = "B" if who == "A" else "A"
        duo = Duo(len(scale), ranges[who], ranges[other], 1 if who == "A" else -1)
        beta, got = duo.beta_for(bits)
        P = duo.conditional(beta)
        print(f"{k:>5}  {who:>4}  {bits:6.2f}  {got:7.2f}" + ("   (máximo del modelo)" if bits - got > 0.05 else ""))
        for _ in range(a.bars * 4):
            heard = pos[who]
            pos[who] = int(rng.choice(len(duo.lead), p=duo.G[heard]))
            pos[other] = int(rng.choice(len(duo.follow), p=P[pos[other], heard]))
            for voice, name in enumerate("AB"):
                notes.append((voice, t, scale[ranges[name][0] + pos[name]], 1, 80 if name == who else 68))
            t += 1
    write_notes(a.out, notes)
    print(f"{len(notes)} notas en 2 voces → {a.out}")


def cond_entropy(target, ctx):
    return ent(Counter(zip(ctx, target))) - ent(Counter(ctx))


def ent(c):
    n = sum(c.values())
    return -sum(v / n * math.log2(v / n) for v in c.values())


def estimate(lead, follow, rng):
    """Alineadas. ¿La distancia a la otra voz (t−1) predice el movimiento (t)?"""
    f, g = np.asarray(follow), np.asarray(lead)
    move = np.clip(np.diff(f), -5, 5).tolist()
    own = [0] + [int(np.sign(x)) for x in move[:-1]]

    def te(other):
        gap = other[:-1] - f[:-1]
        gap = (np.clip(gap - int(np.median(gap)), -9, 9) // 2).tolist()   # centrada en el registro
        return cond_entropy(move, own) - cond_entropy(move, list(zip(own, gap)))

    null = [te(np.roll(g, int(rng.integers(5, len(g) - 5)))) for _ in range(200)]
    return te(g) - float(np.mean(null)), float(np.quantile(null, 0.95) - np.mean(null))


def sampled(voice, onsets):
    """Altura que suena (o sonó por última vez) en cada ataque de la rejilla."""
    ts = [t for t, _, _ in voice]
    return [voice[max(0, bisect.bisect_right(ts, t) - 1)][1] for t in onsets]


def cmd_measure(a):
    voices = [top_line(v) for v in read_voices(a.midi)]
    if not (1 <= a.lead <= len(voices) and 1 <= a.follow <= len(voices)) or a.lead == a.follow:
        raise Fail(f"--lead y --follow: dos voces distintas entre 1 y {len(voices)}")
    x, y = voices[a.lead - 1], voices[a.follow - 1]
    onsets = sorted({t for t, _, _ in x} | {t for t, _, _ in y})
    if len(onsets) < 20:
        raise Fail("hacen falta al menos 20 ataques")
    rng = np.random.default_rng(0)
    g, f = sampled(x, onsets), sampled(y, onsets)
    for label, pair in ((f"voz {a.lead} → voz {a.follow}", (g, f)), (f"voz {a.follow} → voz {a.lead}", (f, g))):
        te, noise = estimate(*pair, rng)
        print(f"{label}: {te:+.3f} bits (ruido hasta {noise:.3f}){'' if te > noise else '  no distinguible'}")


def cmd_selftest(a):
    duo = Duo(50, (21, 29), (14, 22), 1)
    check("β=0 → transferencia nula", duo.transfer(0) < 1e-9)
    beta, got = duo.beta_for(0.5)
    check("bisección al objetivo", abs(got - 0.5) < 0.01, f"{got:.3f}")
    rng = np.random.default_rng(1)
    P = duo.conditional(beta)
    i, j, g, f = 0, 0, [], []
    for _ in range(3000):
        j = int(rng.choice(8, p=P[j, i]))
        i = int(rng.choice(8, p=duo.G[i]))
        g.append(21 + i)
        f.append(14 + j)
    te, noise = estimate(g, f, rng)
    back = estimate(f, g, rng)[0]
    check("el estimador ve quién guía", te > noise and te > 3 * back, f"{te:.3f} frente a {back:.3f}")
    print("SELFTEST OK")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Acoplamiento entre voces en bits")
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("compose")
    c.add_argument("-o", "--out", required=True)
    c.add_argument("--plan", default="A:0,A:0.3,A:0.6,B:0.6")
    c.add_argument("--bars", type=int, default=4)
    c.add_argument("--key", default="C")
    c.add_argument("--seed", type=int, default=1)
    m = sp.add_parser("measure")
    m.add_argument("midi")
    m.add_argument("--lead", type=int, default=1)
    m.add_argument("--follow", type=int, default=2)
    sp.add_parser("selftest")
    return run_cli(ap, dict(compose=cmd_compose, measure=cmd_measure, selftest=cmd_selftest), argv)


import bisect
from collections import Counter

if __name__ == "__main__":
    sys.exit(main())
