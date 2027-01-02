#!/usr/bin/env python3
"""
score_follower.py — Score Follower: seguimiento de partitura con filtro de
partículas (versión 0.1).

Fundamento
  Cada partícula es una hipótesis (posición en pulsos, tempo en pulsos/s).
  Entre notas tocadas avanza con su tempo más ruido; al llegar una nota se pondera
  por lo cerca que está de un ataque de la partitura con esa altura. Una nota
  errónea apenas penaliza (suelo de verosimilitud) y una pequeña fracción de
  partículas se reinyecta en otros lugares para recuperar saltos y repeticiones.

Subcomandos
  follow   partitura.mid toma.mid [--particles 1500]   alinea una grabación
  live     partitura.mid [--in PUERTO]                 posición y tempo en vivo
  simulate partitura.mid -o toma.mid [--errors 0.05] [--rubato 0.15]
  selftest

Limitaciones: ignora duraciones y dinámica; los saltos a pasajes idénticos son
ambiguos por naturaleza; en follow la toma se lee en segundos (mapa de tempo).
"""
import argparse, sys, time
import numpy as np
import mido
from mu_core import read_notes, write_notes, Note, die

class Follower:
    def __init__(self, notes, bpm=120, n=1500, seed=0, sigma=0.15, floor=0.05, jump=0.005):
        self.rng = np.random.default_rng(seed)
        self.n, self.sigma, self.floor, self.jump = n, sigma, floor, jump
        by = {}
        for x in notes: by.setdefault(x.pitch, []).append(x.on)
        self.by = {p: np.unique(v) for p, v in by.items()}
        self.end = max(x.on for x in notes); self.start = min(x.on for x in notes)
        self.v0 = bpm / 60
        self.pos = self.start + self.rng.normal(0, .1, n)
        self.vel = self.v0 * np.exp(self.rng.normal(0, .2, n))
        self.t = None; self.est = (self.start, self.v0, 0.1)

    def step(self, pitch, t):
        """nota `pitch` en el instante t (s) -> (posición, tempo, desviación)"""
        r, n = self.rng, self.n
        dt = 0 if self.t is None else max(0, t - self.t); self.t = t
        self.vel *= np.exp(r.normal(0, .08 * np.sqrt(min(dt, 1)), n))
        self.vel = np.clip(self.vel, self.v0 * .33, self.v0 * 3)
        self.pos += self.vel * dt + r.normal(0, .02 + .04 * min(dt, 1), n)
        on = self.by.get(pitch)
        if on is None: return self.est
        jumpers = np.flatnonzero(r.random(n) < self.jump)
        self.pos[jumpers] = r.choice(on, len(jumpers)) + r.normal(0, .05, len(jumpers))
        i = np.searchsorted(on, self.pos)
        d = np.minimum(np.abs(on[np.clip(i, 0, len(on) - 1)] - self.pos),
                       np.abs(on[np.clip(i - 1, 0, len(on) - 1)] - self.pos))
        w = np.exp(-d ** 2 / (2 * self.sigma ** 2)) + self.floor
        w /= w.sum()
        # moda: la casilla de medio pulso con más peso, y media local
        bins = np.round(self.pos * 2).astype(int); base = bins.min()
        mode = (np.bincount(bins - base, weights=w).argmax() + base) / 2
        sel = np.abs(self.pos - mode) <= .5
        ws = w[sel] / w[sel].sum()
        p = float(ws @ self.pos[sel])
        self.est = (p, float(ws @ self.vel[sel]), float(np.sqrt(ws @ (self.pos[sel] - p) ** 2)))
        u = (r.random() + np.arange(n)) / n
        k = np.minimum(np.searchsorted(np.cumsum(w), u), n - 1)
        self.pos, self.vel = self.pos[k], self.vel[k]
        return self.est

def performance(path):
    """[(segundos, altura, velocidad)] respetando el mapa de tempo."""
    t, out = 0.0, []
    for m in mido.MidiFile(path):
        t += m.time
        if m.type == "note_on" and m.velocity and m.channel != 9: out.append((t, m.note, m.velocity))
    return out

def simulate(notes, bpm, errors=.05, rubato=.15, seed=1):
    """-> [(segundos, altura, vel, pulso_real)]"""
    r = np.random.default_rng(seed); out = []; t = 0.0; last = None
    for x in sorted(notes, key=lambda n: (n.on, n.pitch)):
        if last is not None:
            f = 1 + rubato * np.sin(x.on / 6)
            t += (x.on - last) * 60 / (bpm * f)
        last = x.on
        p = x.pitch + (int(r.choice([-2, -1, 1, 2])) if r.random() < errors else 0)
        out.append((max(0, t + r.normal(0, .012)), p, x.vel, x.on))
    return sorted(out)

def cmd_follow(a):
    sc = read_notes(a.score); f = Follower(sc["notes"], sc["bpm"], a.particles)
    bb = sc["bar_beats"]
    for t, p, v in performance(a.take):
        pos, vel, sd = f.step(p, t)
        print(f"{t:8.2f}s nota {p:>3} → compás {int(pos // bb):>3} pulso {pos % bb:4.2f}  {vel*60:5.0f} bpm  ±{sd:.2f}")

def cmd_live(a):
    sc = read_notes(a.score); f = Follower(sc["notes"], sc["bpm"], a.particles)
    bb = sc["bar_beats"]
    print("Toca (Ctrl-C para salir)")
    try:
        with mido.open_input(a.inport) as port:
            for m in port:
                if m.type == "note_on" and m.velocity:
                    pos, vel, sd = f.step(m.note, time.monotonic())
                    print(f"\rcompás {int(pos // bb):>3} pulso {pos % bb:4.2f}  {vel*60:4.0f} bpm ±{sd:.2f}   ", end="", flush=True)
    except KeyboardInterrupt:
        pass

def cmd_simulate(a):
    sc = read_notes(a.score)
    ev = simulate(sc["notes"], sc["bpm"], a.errors, a.rubato)
    write_notes(a.output, [[Note(t * 2, .25, p, v) for t, p, v, _ in ev]], 120); print("→", a.output)

def selftest(a=None):
    r = np.random.default_rng(3)
    notes = [Note(i * .5, .5, int(r.integers(55, 80))) for i in range(160)]
    f = Follower(notes, 100)
    err = [abs(f.step(p, t)[0] - true) for t, p, _, true in simulate(notes, 100)]
    ok = np.median(err) < .25 and np.mean(np.array(err) < .5) > .9
    print(f"error mediano {np.median(err):.3f} pulsos; {100*np.mean(np.array(err)<.5):.0f}% a menos de 0.5")
    print("SELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Seguimiento de partitura")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("follow"); p.add_argument("score"); p.add_argument("take"); p.add_argument("--particles", type=int, default=1500); p.set_defaults(f=cmd_follow)
    p = sp.add_parser("live"); p.add_argument("score"); p.add_argument("--in", dest="inport"); p.add_argument("--particles", type=int, default=1500); p.set_defaults(f=cmd_live)
    p = sp.add_parser("simulate"); p.add_argument("score"); p.add_argument("-o", "--output", required=True)
    p.add_argument("--errors", type=float, default=.05); p.add_argument("--rubato", type=float, default=.15); p.set_defaults(f=cmd_simulate)
    sp.add_parser("selftest").set_defaults(f=selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
