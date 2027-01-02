#!/usr/bin/env python3
"""
live_accompanist.py — Live Accompanist: toca las pistas restantes siguiendo tu
tempo (versión 0.1).

Fundamento
  score_follower estima dónde estás en tu pista; un filtro de Kalman sobre
  (posición, tempo) suaviza esa estimación usando su incertidumbre como ruido de
  medida. El acompañamiento se dispara con la posición prevista y nunca se
  adelanta más de --wait pulsos a tu siguiente nota: si paras, espera.
  La dinámica sigue a la tuya.

Subcomandos
  tracks   partitura.mid                               lista las pistas
  run      partitura.mid --solo N [--in P] [--out P] [--wait 0.3] [--latency 0.03]
  simulate partitura.mid --solo N -o mezcla.mid        intérprete sintético
  selftest

Limitaciones: no integra performance_model (solo copia tu intensidad media);
si te saltas más de --wait notas tarda un par de notas en reengancharse.
"""
import argparse, queue, sys, time
import numpy as np
import mido
from mu_core import read_notes, write_notes, Note, die
from score_follower import Follower, simulate

class Accompanist:
    def __init__(self, solo, acc, bpm, wait=.3, latency=.03):
        self.f = Follower(solo, bpm)
        self.on = np.unique([n.on for n in solo])
        self.acc = sorted(acc, key=lambda n: (n.on, n.pitch))
        self.i = 0; self.wait, self.latency = wait, latency
        self.x = np.array([self.on[0], bpm / 60]); self.P = np.diag([.05, .1])
        self.t = None; self.heard = self.on[0] - 1; self.vel = 80.0
        self.ref = float(np.mean([n.vel for n in solo]))

    def predict(self, t):
        dt = max(0, t - self.t)
        return self.x[0] + self.x[1] * dt

    def note(self, pitch, vel, t):
        pos, v, sd = self.f.step(pitch, t)
        if self.t is None: self.x = np.array([pos, v])
        else:
            F = np.array([[1, max(0, t - self.t)], [0, 1]])
            self.x = F @ self.x; self.P = F @ self.P @ F.T + np.diag([.02, .03])
            R = max(sd, .05) ** 2
            if abs(pos - self.x[0]) > 2:          # salto: reiniciar y reubicar
                self.x = np.array([pos, v]); self.P = np.diag([.05, .1])
                self.i = int(np.searchsorted([n.on for n in self.acc], pos - .05))
                self.heard = pos
            else:
                K = self.P[:, 0] / (self.P[0, 0] + R)
                self.x = self.x + K * (pos - self.x[0])
                self.P = self.P - np.outer(K, self.P[0])
        self.x[1] = np.clip(self.x[1], self.f.v0 * .4, self.f.v0 * 2.5)
        self.t = t
        near = self.on[np.argmin(np.abs(self.on - pos))]
        if abs(near - pos) < .4: self.heard = max(self.heard, near)
        self.vel = .8 * self.vel + .2 * vel

    def due(self, t):
        """notas de acompañamiento que deben sonar ya: [(nota, vel, dur_s)]"""
        if self.t is None: return []
        pos = self.predict(t + self.latency)
        nxt = self.on[self.on > self.heard + 1e-6]
        if len(nxt): pos = min(pos, nxt[0] + self.wait)
        out = []
        while self.i < len(self.acc) and self.acc[self.i].on <= pos:
            n = self.acc[self.i]; self.i += 1
            if pos - n.on < 1:
                v = int(np.clip(n.vel * self.vel / self.ref, 1, 127))
                out.append((n, v, n.dur / self.x[1]))
        return out

def split(path, solo):
    sc = read_notes(path)
    s = [n for n in sc["notes"] if n.track == solo]; a = [n for n in sc["notes"] if n.track != solo]
    if not s or not a: die(f"pista {solo} vacía o sin acompañamiento (usa tracks)")
    return sc, s, a

def cmd_tracks(a):
    sc = read_notes(a.score)
    for t in sorted({n.track for n in sc["notes"]}):
        ns = [n for n in sc["notes"] if n.track == t]
        print(f"{t}: {sc['names'].get(t, '')} {len(ns)} notas, altura media {np.mean([n.pitch for n in ns]):.0f}")

def cmd_run(a):
    sc, solo, acc = split(a.score, a.solo)
    A = Accompanist(solo, acc, sc["bpm"], a.wait, a.latency); q = queue.Queue(); offs = []
    out = mido.open_output(a.outport) if a.outport else mido.open_output("accompanist", virtual=True)
    print("Empieza a tocar (Ctrl-C para salir)")
    with mido.open_input(a.inport, callback=lambda m: m.type == "note_on" and m.velocity and q.put((m, time.monotonic()))):
        try:
            while A.i < len(A.acc) or offs:
                while not q.empty():
                    m, t = q.get(); A.note(m.note, m.velocity, t)
                now = time.monotonic()
                for n, v, d in A.due(now):
                    ch = n.ch
                    out.send(mido.Message("note_on", note=n.pitch, velocity=v, channel=ch)); offs.append((now + d, n.pitch, ch))
                for o in [o for o in offs if o[0] <= now]:
                    out.send(mido.Message("note_off", note=o[1], channel=o[2])); offs.remove(o)
                time.sleep(.002)
        except KeyboardInterrupt:
            pass
        finally:
            for _, p, ch in offs: out.send(mido.Message("note_off", note=p, channel=ch))
            out.close()

def run_sim(solo, acc, bpm, wait, latency, step=.005):
    A = Accompanist(solo, acc, bpm, wait, latency)
    ev = simulate(solo, bpm, errors=.03); i = 0; t = 0.0; played = []
    while i < len(ev) or t < ev[-1][0] + 3:
        while i < len(ev) and ev[i][0] <= t:
            A.note(ev[i][1], ev[i][2], ev[i][0]); i += 1
        for n, v, d in A.due(t): played.append((t + latency, d, n, v))
        t += step
    truth_t = np.array([e[0] for e in ev]); truth_b = np.array([e[3] for e in ev])
    err = [abs(tp - np.interp(n.on, truth_b, truth_t)) for tp, d, n, v in played if n.on <= truth_b[-1]]
    return ev, played, err

def cmd_simulate(a):
    sc, solo, acc = split(a.score, a.solo)
    ev, played, err = run_sim(solo, acc, sc["bpm"], a.wait, a.latency)
    print(f"{len(played)}/{len(acc)} notas; desfase mediano {1000*np.median(err):.0f} ms")
    write_notes(a.output, [[Note(t * 2, .25, p, v) for t, p, v, _ in ev],
                           [Note(t * 2, d * 2, n.pitch, v) for t, d, n, v in played]], 120)
    print("→", a.output)

def selftest(a=None):
    r = np.random.default_rng(5)
    solo = [Note(i * .5, .5, int(r.integers(65, 85))) for i in range(120)]
    acc = [Note(i, 1, 40 + i % 12) for i in range(60)]
    _, played, err = run_sim(solo, acc, 100, .3, .02)
    ok = len(played) >= 55 and np.median(err) < .12
    print(f"{len(played)}/60 notas, desfase mediano {1000*np.median(err):.0f} ms")
    print("SELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Acompañante que sigue tu tempo")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("tracks"); p.add_argument("score"); p.set_defaults(f=cmd_tracks)
    for name, f in (("run", cmd_run), ("simulate", cmd_simulate)):
        p = sp.add_parser(name); p.add_argument("score"); p.add_argument("--solo", type=int, required=True); p.set_defaults(f=f)
        p.add_argument("--wait", type=float, default=.3); p.add_argument("--latency", type=float, default=.03)
        if name == "run": p.add_argument("--in", dest="inport"); p.add_argument("--out", dest="outport")
        else: p.add_argument("-o", "--output", required=True)
    sp.add_parser("selftest").set_defaults(f=selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
