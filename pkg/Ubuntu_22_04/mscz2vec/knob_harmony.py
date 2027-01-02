#!/usr/bin/env python3
"""
knob_harmony.py — Knob Harmony: armonía en vivo moviendo coeficientes de Fourier
con un Korg nanoKONTROL2 (versión 0.1).

Fundamento
  Se precalculan todos los conjuntos de N clases de altura y sus F1..F6. En cada
  compás se elige el que minimiza Σ w_k·|F_k − T_k|², con w_k = valor del fader
  (fader a cero = «me da igual»), más un coste por cambiar notas respecto al
  acorde anterior (--stick). Se muestrea entre los mejores (--temp).

Controles (scene por defecto, modo CC)
  faders 1-6  (CC 0-5)    magnitud objetivo de F1..F6
  knobs  1-6  (CC 16-21)  fase objetivo de F1..F6 (knob 5 = círculo de quintas)
  fader 7     (CC 6)      densidad de notas
  fader 8     (CC 7)      tempo (40-180)
  CYCLE (46)  alterna fase libre (solo cuentan las magnitudes)
  STOP  (42)  salir

Subcomandos
  ports
  run    [--korg nanoKONTROL2] [--out PUERTO] [--size 5] [--temp 0.02] [--stick 0.05]
  render -o out.mid --from "F5=1" --to "F4=1" [--bars 16]   sin hardware
  selftest
Dependencias: numpy, mido; run necesita python-rtmidi y un sintetizador escuchando
(sin --out crea un puerto virtual «knob_harmony», no disponible en Windows).
"""
import argparse, itertools, sys, time
import numpy as np
import mido
from mu_core import write_notes, Note, NOTE_NAMES, die
from dft_atlas import coeffs

class Space:
    def __init__(self, size):
        self.sets = list(itertools.combinations(range(12), size))
        X = np.zeros((len(self.sets), 12))
        for i, s in enumerate(self.sets): X[i, list(s)] = 1
        self.X = X
        self.F = np.array([coeffs(x) for x in X])

    def choose(self, mags, phases, prev=None, free=False, stick=0.05, temp=0.0, rng=None):
        w = np.asarray(mags, float)
        if w.sum() < 1e-6:
            return prev if prev is not None else self.sets.index(tuple(range(len(self.sets[0]))))
        if free: err = (np.abs(self.F) - w) ** 2
        else: err = np.abs(self.F - w * np.exp(1j * np.asarray(phases))) ** 2
        cost = err @ w / w.sum()
        if prev is not None:
            cost = cost + stick * (self.X @ (1 - self.X[prev])) / len(self.sets[0])
        if temp <= 0: return int(cost.argmin())
        p = np.exp(-(cost - cost.min()) / temp)
        return int((rng or np.random.default_rng()).choice(len(p), p=p / p.sum()))

def voice(pcs, centre=60):
    return sorted(centre - 6 + ((p - (centre - 6)) % 12) for p in pcs)

def bar_events(chord, density, rng):
    """-> [(inicio_en_pulsos, dur, altura, vel)] para un compás de 4/4."""
    ev = [(0, 4, p - 12, 55) for p in chord[:2]]
    for i in range(8):
        if rng.random() < density:
            ev.append((i * .5, .45, int(rng.choice(chord)) + 12, 80 if i % 2 == 0 else 64))
    return ev

def parse_spec(s):
    m = np.zeros(6)
    for part in s.split(","):
        k, v = part.split("=")
        if not k.upper().startswith("F") or not 1 <= int(k[1:]) <= 6: die(f"coeficiente no válido: {k}")
        m[int(k[1:]) - 1] = float(v)
    return m

def cmd_render(a):
    sp, rng = Space(a.size), np.random.default_rng(a.seed)
    A, B, prev, notes = parse_spec(a.from_), parse_spec(a.to), None, []
    for i in range(a.bars):
        al = i / max(1, a.bars - 1)
        prev = sp.choose((1 - al) * A + al * B, np.zeros(6), prev, True, a.stick, a.temp, rng)
        notes += [Note(i * 4 + t, d, p, v) for t, d, p, v in bar_events(voice(sp.sets[prev]), a.density, rng)]
        print(f"compás {i:>3}: {' '.join(NOTE_NAMES[p] for p in sp.sets[prev])}")
    write_notes(a.output, [notes], a.bpm); print("→", a.output)

class State:
    def __init__(self):
        self.mag = np.zeros(6); self.mag[4] = 1
        self.ph = np.zeros(6); self.density = .5; self.bpm = 90; self.free = False; self.stop = False
    def cc(self, c, v):
        x = v / 127
        if 0 <= c < 6: self.mag[c] = x
        elif 16 <= c < 22: self.ph[c - 16] = x * 2 * np.pi
        elif c == 6: self.density = x
        elif c == 7: self.bpm = 40 + 140 * x
        elif c == 46 and v >= 64: self.free = not self.free
        elif c == 42 and v >= 64: self.stop = True

def cmd_run(a):
    st, sp, rng, prev = State(), Space(a.size), np.random.default_rng(), None
    names = [n for n in mido.get_input_names() if a.korg.lower() in n.lower()]
    if not names: die(f"no encuentro el controlador «{a.korg}» (usa ports)")
    out = mido.open_output(a.out) if a.out else mido.open_output("knob_harmony", virtual=True)
    on = set()
    with mido.open_input(names[0], callback=lambda m: m.type == "control_change" and st.cc(m.control, m.value)):
        try:
            while not st.stop:
                prev = sp.choose(st.mag, st.ph, prev, st.free, a.stick, a.temp, rng)
                print("\r" + " ".join(NOTE_NAMES[p] for p in sp.sets[prev]).ljust(30), end="", flush=True)
                msgs = []
                for t, d, p, v in bar_events(voice(sp.sets[prev]), st.density, rng):
                    msgs += [(t, 1, p, v), (t + d - .02, 0, p, 0)]
                t0, spb = time.monotonic(), 60 / st.bpm
                for t, isn, p, v in sorted(msgs):
                    time.sleep(max(0, t0 + t * spb - time.monotonic()))
                    out.send(mido.Message("note_on" if isn else "note_off", note=p, velocity=v))
                    on.add(p) if isn else on.discard(p)
                time.sleep(max(0, t0 + 4 * spb - time.monotonic()))
        except KeyboardInterrupt:
            pass
        finally:
            for p in on: out.send(mido.Message("note_off", note=p))
            out.close()

def cmd_ports(a):
    print("entradas:", mido.get_input_names()); print("salidas:", mido.get_output_names())

def selftest(a=None):
    sp = Space(7); m = np.zeros(6); m[4] = 1
    s = sp.sets[sp.choose(m, np.zeros(6), free=True)]
    ok1 = sorted((p * 7) % 12 for p in s) in [sorted((k + i) % 12 for i in range(7)) for k in range(12)]
    st = State(); st.cc(3, 127); st.cc(46, 127)
    ok = ok1 and st.mag[3] == 1 and st.free
    print("SELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Armonía Fourier en vivo")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("ports").set_defaults(f=cmd_ports)
    for name, f in (("run", cmd_run), ("render", cmd_render)):
        p = sp.add_parser(name); p.set_defaults(f=f)
        p.add_argument("--size", type=int, default=5, choices=range(2, 10)); p.add_argument("--temp", type=float, default=0.02)
        p.add_argument("--stick", type=float, default=0.05)
        if name == "run": p.add_argument("--korg", default="nanoKONTROL2"); p.add_argument("--out")
        else:
            p.add_argument("-o", "--output", required=True); p.add_argument("--from", dest="from_", default="F5=1")
            p.add_argument("--to", default="F4=1"); p.add_argument("--bars", type=int, default=16)
            p.add_argument("--bpm", type=float, default=90); p.add_argument("--density", type=float, default=.6); p.add_argument("--seed", type=int, default=1)
    sp.add_parser("selftest").set_defaults(f=selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
