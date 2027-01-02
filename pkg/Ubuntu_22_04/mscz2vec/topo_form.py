#!/usr/bin/env python3
"""
topo_form.py — Topo Form: ciclos armónicos por homología persistente
(versión 0.1).

Fundamento
  Cada ventana de --window compases es un punto (sus F1..F6 concatenados, 12
  reales por compás). Sobre la nube se construye el complejo de Vietoris-Rips y
  se calcula H1 (reducción sobre Z2): un ciclo nace a la distancia en que se
  cierra un lazo y muere cuando los triángulos lo rellenan. Persistencia =
  muerte − nacimiento. Control: se repite con los compases barajados; p es la
  fracción de barajados con un ciclo al menos tan persistente.
  Un ciclo en la nube indica un recorrido cerrado del espacio armónico, no que
  se recorra en orden: comprueba los compases y contrasta con form_spectral.

Subcomandos
  analyze obra.mid [--window 2] [--points 60] [--null 50] [--top 5]
  plot    obra.mid -o diagrama.png
  selftest

Limitaciones: submuestreo maxmin a --points puntos (el coste crece como n³);
el ciclo representante no es necesariamente el más corto.
"""
import argparse, itertools, sys
import numpy as np
from mu_core import read_notes, die
from dft_atlas import bar_coeffs

def cloud(C, w):
    R = np.hstack([C.real, C.imag])
    return np.array([R[i:i + w].ravel() for i in range(len(R) - w + 1)])

def landmarks(X, m):
    if len(X) <= m: return np.arange(len(X))
    idx = [0]; d = np.linalg.norm(X - X[0], axis=1)
    while len(idx) < m:
        i = int(d.argmax()); idx.append(i); d = np.minimum(d, np.linalg.norm(X - X[i], axis=1))
    return np.array(sorted(idx))

def h1(X):
    """-> [(persistencia, nace, muere, vértices)] de mayor a menor."""
    n = len(X); D = np.linalg.norm(X[:, None] - X[None], axis=2)
    edges = sorted(itertools.combinations(range(n), 2), key=lambda e: D[e])
    eid = {e: i for i, e in enumerate(edges)}
    tris = sorted((max(eid[i, j], eid[i, k], eid[j, k]), eid[i, j], eid[i, k], eid[j, k])
                  for i, j, k in itertools.combinations(range(n), 3))
    pivots, res = {}, []
    for top, a, b, c in tris:
        col = (1 << a) ^ (1 << b) ^ (1 << c)
        while col:
            p = col.bit_length() - 1
            if p not in pivots:
                pivots[p] = col
                birth, death = D[edges[p]], D[edges[top]]
                if death - birth > 1e-9:
                    verts = {v for i in range(p + 1) if col >> i & 1 for v in edges[i]}
                    res.append((float(death - birth), float(birth), float(death), sorted(verts)))
                break
            col ^= pivots[p]
    return sorted(res, reverse=True)

def analyze(C, window, points):
    X = cloud(C, window)
    if len(X) < 4: die("la obra es demasiado corta")
    idx = landmarks(X, points)
    return [(p, b, d, [int(idx[v]) for v in vs]) for p, b, d, vs in h1(X[idx])]

def null_p(C, window, points, obs, n, seed=0):
    r = np.random.default_rng(seed); hits = 0
    for _ in range(n):
        res = analyze(C[r.permutation(len(C))], window, points)
        hits += bool(res) and res[0][0] >= obs - 1e-9
    return (hits + 1) / (n + 1)

def cmd_analyze(a):
    C = bar_coeffs(read_notes(a.midi)); res = analyze(C, a.window, a.points)
    if not res: print("sin ciclos"); return
    for p, b, d, bars in res[:a.top]:
        print(f"persistencia {p:.3f} ({b:.2f}→{d:.2f})  compases {bars}")
    if a.null:
        if a.window < 2: print("con --window 1 barajar no cambia la nube: no hay control")
        else: print(f"ciclo principal frente a barajado: p = {null_p(C, a.window, a.points, res[0][0], a.null):.3f}")

def cmd_plot(a):
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    res = analyze(bar_coeffs(read_notes(a.midi)), a.window, a.points)
    m = max([d for _, _, d, _ in res] + [1])
    plt.figure(figsize=(6, 6)); plt.plot([0, m], [0, m], "k--", lw=.5)
    plt.scatter([r[1] for r in res], [r[2] for r in res])
    plt.xlabel("nace"); plt.ylabel("muere"); plt.tight_layout(); plt.savefig(a.output, dpi=120)

def selftest(a=None):
    t = np.linspace(0, 2 * np.pi, 24, endpoint=False)
    circle = np.c_[np.cos(t), np.sin(t)]
    r = h1(circle); line = h1(np.c_[t, 0 * t])
    ok = len(r) >= 1 and r[0][0] > 1 and len(r[0][3]) == 24 and not line
    print("SELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Homología persistente de la armonía")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name, f in (("analyze", cmd_analyze), ("plot", cmd_plot)):
        p = sp.add_parser(name); p.add_argument("midi"); p.set_defaults(f=f)
        p.add_argument("--window", type=int, default=2); p.add_argument("--points", type=int, default=60)
        if name == "analyze": p.add_argument("--null", type=int, default=50); p.add_argument("--top", type=int, default=5)
        else: p.add_argument("-o", "--output", required=True)
    sp.add_parser("selftest").set_defaults(f=selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
