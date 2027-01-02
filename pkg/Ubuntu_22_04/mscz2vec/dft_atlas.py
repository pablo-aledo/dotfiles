#!/usr/bin/env python3
"""
dft_atlas.py — DFT Atlas: coeficientes de Fourier de clases de altura por compás
(versión 0.1).

Fundamento
  El vector x[0..11] (peso de cada clase de altura en una ventana) se transforma
  con F_k = Σ x_n·e^(−2πikn/12). |F_k|/F_0 (0..1) no cambia al transportar ni al
  invertir; la fase sí.
    k=1 cromatismo      k=2 díadas/tritono    k=3 hexatónico/aumentado
    k=4 octatónico      k=5 diatonicidad      k=6 tonos enteros
  La fase de F5 da la posición media en el círculo de quintas (0=C, 1=G, …).

Subcomandos
  curve  obra.mid [--window 1] [--json c.json]     curvas por compás
  plot   obra.mid -o curvas.png [--window 1]
  index  DIR -o atlas.json [--window 2]            indexa un corpus
  search atlas.json --k 4 --trend up [--top 10] [--len 8]
         pasajes cuya |F_k| crece (up), decrece (down) o es alta (high)
  selftest

Limitaciones: compás fijo (el primer compás declarado); la batería se ignora;
|F_k| describe el contenido de alturas, no la función armónica.
Dependencias: mu_core, numpy (matplotlib para plot).
"""
import argparse, glob, json, os, sys
import numpy as np
from mu_core import read_notes, bars_of, sounding, die

LABEL = ["", "cromático", "díadas", "hexatónico", "octatónico", "diatónico", "tonos ent."]

def pc_vector(notes, t0=None, t1=None):
    x = np.zeros(12)
    for n in notes:
        d = n.dur if t0 is None else max(0.0, min(n.off, t1) - max(n.on, t0))
        x[n.pitch % 12] += d
    return x

def coeffs(x):
    """-> 6 complejos F1..F6 normalizados por el peso total."""
    s = x.sum()
    return np.fft.fft(x)[1:7] / s if s > 0 else np.zeros(6, complex)

def bar_coeffs(info, window=1):
    notes, bb = info["notes"], info["bar_beats"]
    nb = len(bars_of(info))
    out = []
    for b in range(nb):
        t0, t1 = max(0, b - window + 1) * bb, (b + 1) * bb
        out.append(coeffs(pc_vector(sounding(notes, t0, t1), t0, t1)))
    return np.array(out)

def fifths_position(F):
    return (np.angle(F[..., 4]) * 12 / (2 * np.pi)) % 12

def spark(v):
    return "".join("▁▂▃▄▅▆▇█"[int(min(7, max(0, x * 7.999)))] for x in v)

def cmd_curve(a):
    C = bar_coeffs(read_notes(a.midi), a.window); M = np.abs(C)
    for k in range(6):
        print(f"F{k+1} {LABEL[k+1]:<11} {spark(M[:, k])}  media {M[:, k].mean():.2f}")
    print("quintas (fase F5):", " ".join(f"{v:.0f}" for v in fifths_position(C)))
    if a.json:
        json.dump(dict(mag=M.tolist(), phase=np.angle(C).tolist()), open(a.json, "w"))

def cmd_plot(a):
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    C = bar_coeffs(read_notes(a.midi), a.window)
    fig, ax = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    for k in range(6): ax[0].plot(np.abs(C[:, k]), label=f"F{k+1} {LABEL[k+1]}")
    ax[0].legend(ncol=3); ax[0].set_ylabel("magnitud")
    ax[1].scatter(range(len(C)), fifths_position(C), s=10 + 60 * np.abs(C[:, 4]))
    ax[1].set_ylabel("posición en quintas"); ax[1].set_xlabel("compás")
    fig.tight_layout(); fig.savefig(a.output, dpi=120)

def cmd_index(a):
    files = sorted(f for f in glob.glob(os.path.join(a.dir, "**", "*"), recursive=True)
                   if f.lower().endswith((".mid", ".midi")))
    db = {}
    for f in files:
        try: db[f] = np.abs(bar_coeffs(read_notes(f), a.window)).round(4).tolist()
        except Exception as e: print(f"aviso: {f}: {e}", file=sys.stderr)
    json.dump(db, open(a.output, "w")); print(f"{len(db)}/{len(files)} obras → {a.output}")

def rank(db, k, trend, length):
    res = []
    for f, mags in db.items():
        v = np.array(mags)[:, k - 1]
        L = min(length, len(v))
        if L < 2: continue
        t = np.arange(L) - (L - 1) / 2
        best = None
        for i in range(len(v) - L + 1):
            w = v[i:i + L]
            if trend == "high": s = w.mean()
            else:
                slope = float(t @ w / (t @ t))
                r = np.corrcoef(t, w)[0, 1] if w.std() > 1e-9 else 0.0
                s = slope * (L - 1) * abs(r) * (1 if trend == "up" else -1)
            if best is None or s > best[0]: best = (float(s), i)
        res.append((best[0], f, best[1], best[1] + L - 1))
    return sorted(res, reverse=True)

def cmd_search(a):
    for s, f, i, j in rank(json.load(open(a.atlas)), a.k, a.trend, a.len)[:a.top]:
        print(f"{s:6.3f}  compases {i}-{j}  {f}")

def selftest(a=None):
    def F(pcs):
        x = np.zeros(12); x[list(pcs)] = 1; return coeffs(x)
    dia = [0, 2, 4, 5, 7, 9, 11]
    ok = [np.allclose(np.abs(F(dia)), np.abs(F([(p + 5) % 12 for p in dia]))),
          np.abs(F(dia)).argmax() == 4,
          np.abs(F([0, 2, 4, 6, 8, 10]))[5] > .99,
          np.abs(F([0, 1, 3, 4, 6, 7, 9, 10])).argmax() == 3,
          np.isclose(fifths_position(F([7])), 1)]
    db = dict(sube=[[0, 0, 0, i / 8, 0, 0] for i in range(8)], plano=[[0, 0, 0, .5, 0, 0]] * 8)
    ok.append(rank(db, 4, "up", 8)[0][1] == "sube")
    print("SELFTEST", "OK" if all(ok) else f"FALLO {ok}"); return 0 if all(ok) else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Fourier de clases de altura")
    sp = ap.add_subparsers(dest="cmd", required=True)
    def add(n, f):
        p = sp.add_parser(n); p.set_defaults(f=f); return p
    p = add("curve", cmd_curve); p.add_argument("midi"); p.add_argument("--window", type=int, default=1); p.add_argument("--json")
    p = add("plot", cmd_plot); p.add_argument("midi"); p.add_argument("-o", "--output", required=True); p.add_argument("--window", type=int, default=1)
    p = add("index", cmd_index); p.add_argument("dir"); p.add_argument("-o", "--output", required=True); p.add_argument("--window", type=int, default=2)
    p = add("search", cmd_search); p.add_argument("atlas"); p.add_argument("--k", type=int, choices=range(1, 7), default=5)
    p.add_argument("--trend", choices=["up", "down", "high"], default="up"); p.add_argument("--top", type=int, default=10); p.add_argument("--len", type=int, default=8)
    add("selftest", selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
