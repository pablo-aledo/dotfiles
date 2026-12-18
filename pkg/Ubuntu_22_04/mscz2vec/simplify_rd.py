#!/usr/bin/env python3
"""
simplify_rd.py — Simplify RD: simplificación de piano como OPTIMIZACIÓN
TASA-DISTORSIÓN exacta, con la dificultad medida por el modelo de digitación
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
piano_simplifier.py / combined_simplifier_schenker.py reducen a un «grado» con
sustituciones, un optimizador de aceptación adaptativa y una rejilla de
respaldo: buenos heurísticos, pero (a) no hay función objetivo explícita que
diga qué se pierde y qué se gana, (b) «dificultad» es un perfil estadístico, no
lo que cuesta TOCAR esas notas con dedos concretos, y (c) un grado es un punto
suelto, no una frontera.
Aquí la simplificación es teoría de tasa-distorsión:
      minimizar   D(selección) + λ · R(selección)
  D  distorsión = importancia de lo que se ELIMINA (melodía > bajo > tiempos
     fuertes y notas largas > notas esenciales del acorde > dobles),
  R  «tasa» = dificultad = coste de digitación ÓPTIMA (rasgos y pesos de
     fingering_dp.py: cruces, tecla negra, alcance de acorde, saltos…) + µ por
     nota tocada.
El estado de cada ataque es (subconjunto de notas conservadas, dedos), y la
programación dinámica es EXACTA (las transiciones solo dependen de la nota
ancla y su dedo: ≤ 25×25 por paso). λ recorre la frontera: λ=0 conserva todo;
λ grande deja solo lo esencial. `frontier` imprime la curva completa
(retención vs dificultad) y `solve` escribe la versión para un λ o un
--max-cost de dificultad por nota. Complementa a los simplificadores actuales:
da su cota («¿se podía perder menos para esta dificultad?») y un modelo de
dificultad común con fingering_dp.

Modos de uso
  frontier obra.mid [--lambdas 0,0.1,0.2,…]
  solve    obra.mid -o simple.mid (--lam 0.8 | --max-cost 1.5) [--mu 0.3]
  selftest
Solo mido + numpy (vía mu_core y fingering_dp).
"""
import argparse, itertools, math, os, sys
import numpy as np
from mu_core import read_notes, write_notes, Note, detect_chord, chord_pcs, bars_of, die
from fingering_dp import (W0, wvec, states, state_feats, trans_feats, groups_of, split_hands)

LAMS = [0, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.4]

def importance(notes, hand, bar_beats, chord_by_bar):
    """-> lista paralela a notes (ordenadas por altura) con la importancia de cada una"""
    k = len(notes); out = []
    mel = max(range(k), key=lambda i: notes[i].pitch) if hand == "right" else None
    bass = min(range(k), key=lambda i: notes[i].pitch) if hand == "left" else None
    for i, n in enumerate(notes):
        v = 1.0
        if i == mel: v += 4.0
        if i == bass: v += 3.0
        t = n.on % bar_beats
        v += 1.5 if t < 1e-6 else (0.5 if abs(t % 1.0) < 1e-6 else 0.0)
        v += 0.4 * min(n.dur, 4.0)
        ch = chord_by_bar.get(int(n.on // bar_beats))
        if ch:
            r, q = ch; pcs = chord_pcs(r, q); rel = (n.pitch - r) % 12
            if rel in (0, 3, 4, 10, 11): v += 1.0
            if any(m.pitch != n.pitch and (m.pitch - n.pitch) % 12 == 0 for m in notes): v -= 0.6   # doble a la octava
        out.append(max(0.1, v))
    return out

class HandProblem:
    def __init__(self, groups, hand, bar_beats, chord_by_bar, lam, mu, w):
        self.groups, self.hand, self.lam, self.mu, self.W = groups, hand, lam, mu, wvec(w)
        self.imp = [importance(g[1], hand, bar_beats, chord_by_bar) for g in groups]
        self.S = []                                   # por grupo: lista de (idx_subset, dedos, coste_estado, ancla)
        for gi, (t, notes) in enumerate(groups):
            k = len(notes); lst = []
            for r in range(1, min(k, 5) + 1):
                for sub in itertools.combinations(range(k), r):
                    ps = [notes[i].pitch for i in sub]; dropped = sum(self.imp[gi][i] for i in range(k) if i not in sub)
                    for fs in states(r, hand):
                        c = dropped + lam * (self.W @ state_feats(ps, fs) + mu * r)
                        ia = len(ps) - 1 if hand == "right" else 0
                        lst.append((sub, fs, c, (ps[ia], fs[ia])))
            self.S.append(lst)

    def tcost(self, a, b):
        return self.lam * float(self.W @ trans_feats([a[0]], [a[1]], [b[0]], [b[1]], self.hand))

    def solve(self):
        if not self.groups: return [], 0.0
        dp = [np.array([s[2] for s in self.S[0]])]; bp = [None]
        for i in range(1, len(self.groups)):
            prev_best = {}
            for j, s in enumerate(self.S[i - 1]):
                a = s[3]
                if a not in prev_best or dp[-1][j] < prev_best[a][0]: prev_best[a] = (dp[-1][j], j)
            cur_best = {}
            for s in self.S[i]:
                b = s[3]
                if b in cur_best: continue
                cur_best[b] = min(((v + self.tcost(a, b), j) for a, (v, j) in prev_best.items()))
            dp.append(np.array([cur_best[s[3]][0] + s[2] for s in self.S[i]]))
            bp.append([cur_best[s[3]][1] for s in self.S[i]])
        j = int(dp[-1].argmin()); total = float(dp[-1][j]); path = [j]
        for i in range(len(self.groups) - 1, 0, -1): j = bp[i][j]; path.append(j)
        path = path[::-1]
        return [self.S[i][path[i]] for i in range(len(path))], total

    def objective(self, choice):               # evaluación directa (para pruebas)
        tot = 0.0
        for i, s in enumerate(choice):
            tot += s[2]
            if i: tot += self.tcost(choice[i - 1][3], s[3])
        return tot

def prepare(path):
    info = read_notes(path); R, L = split_hands(info); bb = info["bar_beats"]
    chord_by_bar = {}
    for b, ns in enumerate(bars_of(info)):
        if ns: chord_by_bar[b] = detect_chord(ns)
    return info, R, L, bb, chord_by_bar

def run(path, lam, mu, w=None):
    w = w or W0; info, R, L, bb, cb = prepare(path)
    kept_notes, stats = [], dict(imp_all=0.0, imp_kept=0.0, n_all=0, n_kept=0, cost=0.0)
    for hand, ns in (("right", R), ("left", L)):
        gs = groups_of(ns, hand); hp = HandProblem(gs, hand, bb, cb, lam, mu, w); ch, _ = hp.solve(); out = []
        for gi, (g, s) in enumerate(zip(gs, ch)):
            sub, fs = s[0], s[1]
            ps = [g[1][i].pitch for i in sub]
            stats["cost"] += float(hp.W @ state_feats(ps, fs)) + (float(hp.W @ trans_feats([ch[gi-1][3][0]], [ch[gi-1][3][1]], [s[3][0]], [s[3][1]], hand)) if gi else 0)
            stats["imp_all"] += sum(hp.imp[gi]); stats["n_all"] += len(g[1])
            for i in sub:
                out.append(g[1][i]); stats["imp_kept"] += hp.imp[gi][i]; stats["n_kept"] += 1
        kept_notes.append(out)
    return kept_notes, stats, info

def row(lam, st):
    return (f"λ={lam:<5g} retención={100*st['imp_kept']/max(st['imp_all'],1e-9):5.1f}% "
            f"notas={100*st['n_kept']/max(st['n_all'],1):5.1f}% dificultad/nota={st['cost']/max(st['n_kept'],1):5.2f}")

def cmd_frontier(a):
    lams = [float(x) for x in a.lambdas.split(",")] if a.lambdas else LAMS
    for lam in lams:
        _, st, _ = run(a.midi, lam, a.mu); print(row(lam, st))

def cmd_solve(a):
    if a.lam is None and a.max_cost is None: die("indica --lam o --max-cost")
    if a.lam is not None: lam = a.lam
    else:                                       # la λ más baja cuya dificultad/nota cumple el tope
        lam = None
        for l in LAMS:
            _, st, _ = run(a.midi, l, a.mu)
            if st["cost"] / max(st["n_kept"], 1) <= a.max_cost: lam = l; break
        if lam is None: lam = LAMS[-1]
    kept, st, info = run(a.midi, lam, a.mu)
    write_notes(a.out, kept, bpm=info["bpm"], ts=info["ts"], names=["MD", "MI"])
    print(f"{a.out}: {row(lam, st)}")

def selftest():
    import tempfile
    d = tempfile.mkdtemp(); f = os.path.join(d, "p.mid"); RH, LH = [], []
    mel = [72, 74, 76, 77, 79, 77, 76, 74] * 3
    for i, p in enumerate(mel):                       # MD: melodía + acorde de 4 notas cada 2 negras
        t = i * 1.0; RH.append(Note(t, .9, p, 80))
        if i % 2 == 0:
            for q in (p - 12, p - 8, p - 5): RH.append(Note(t, .9, q, 70))
    for b in range(len(mel) // 2):                    # MI: octava grave + acorde amplio
        t = b * 2.0; r = [48, 53, 55, 48][b % 4]
        LH += [Note(t, 1.9, r - 12, 70), Note(t, 1.9, r, 70), Note(t, 1.9, r + 7, 70), Note(t, 1.9, r + 16, 70)]
    write_notes(f, [RH, LH])
    prev = None; rows = []
    for lam in LAMS:
        _, st, _ = run(f, lam, 0.3); rows.append((lam, st))
    assert rows[0][1]["n_kept"] == rows[0][1]["n_all"], "λ=0 debe conservar todo"
    ret = [s["imp_kept"] / s["imp_all"] for _, s in rows]; nk = [s["n_kept"] for _, s in rows]
    assert all(ret[i] >= ret[i + 1] - 1e-9 for i in range(len(ret) - 1)), "la retención debe ser monótona"
    assert all(nk[i] >= nk[i + 1] for i in range(len(nk) - 1)), "nº de notas monótono"
    assert nk[-1] < nk[0] * 0.7, "λ grande debe simplificar"
    kept, st, info = run(f, 3.2, 0.3)
    mel_kept = sum(1 for n in kept[0] if n.pitch in mel and n.pitch >= 72) / len(mel)
    assert mel_kept > 0.9, f"la melodía debe sobrevivir ({mel_kept:.2f})"
    # exactitud frente a fuerza bruta en un caso pequeño
    gs = groups_of([Note(i * 1.0, .9, p) for i, p in enumerate([60, 64, 67])] + [Note(1.0, .9, 71), Note(2.0, .9, 72)], "right")
    hp = HandProblem(gs, "right", 4.0, {}, 1.0, 0.3, W0); ch, v = hp.solve(); best = 1e18
    for combo in itertools.product(*[range(len(s)) for s in hp.S]):
        best = min(best, hp.objective([hp.S[i][j] for i, j in enumerate(combo)]))
    assert abs(v - best) < 1e-6, f"DP no exacto {v} vs {best}"
    for lam, st in rows[::2]: print("  " + row(lam, st))
    print("selftest OK: frontera monótona, melodía preservada, DP == fuerza bruta")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    f = sp.add_parser("frontier"); f.add_argument("midi"); f.add_argument("--lambdas"); f.add_argument("--mu", type=float, default=0.3)
    s = sp.add_parser("solve"); s.add_argument("midi"); s.add_argument("-o", "--out", required=True)
    s.add_argument("--lam", type=float); s.add_argument("--max-cost", type=float); s.add_argument("--mu", type=float, default=0.3)
    sp.add_parser("selftest")
    a = ap.parse_args()
    {"frontier": cmd_frontier, "solve": cmd_solve}.get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    main()
