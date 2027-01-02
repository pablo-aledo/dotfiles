#!/usr/bin/env python3
"""
tension_fit.py — Tension Fit: ¿explican Fourier y los ciclos tu tensión percibida
mejor que tension_model? (versión 0.1).

Fundamento
  Regresión ridge sobre curvas por compás, con grupos de rasgos anidados:
    media      constante (suelo)
    base       los 4 componentes de tension_model (incluye la sorpresa)
    +fourier   |F1..F6| y distancia de fase F5 a la media de la obra
    +ciclos    pertenencia al ciclo principal de topo_form
  Se evalúa SIEMPRE fuera de muestra, dejando fuera bloques contiguos de compases
  (con compases sueltos habría fuga por autocorrelación). λ se elige dentro de
  cada entrenamiento. A diferencia de «tension_model fit», los pesos pueden ser
  negativos.

Subcomandos
  template obra.mid -o notas.csv          plantilla «compas,tension» (0-1)
  tap      obra.mid -o notas.csv [--in P] [--out P] [--cc 0]
           suena la obra y anotas en directo con el fader 1
  eval     obra.mid notas.csv [--block 8]
  selftest
Dependencias: tension_model (y melody_judge) de la suite en el PYTHONPATH.
Limitaciones: una obra y un oyente; con pocos compases nada es concluyente.
"""
import argparse, csv, sys, threading
import numpy as np
import mido
from mu_core import read_notes, die
from dft_atlas import bar_coeffs
from topo_form import analyze

def ridge(X, y, lam):
    mu, sd = X.mean(0), X.std(0) + 1e-9; Z = (X - mu) / sd
    w = np.linalg.solve(Z.T @ Z + lam * np.eye(Z.shape[1]), Z.T @ (y - y.mean()))
    return lambda T: (T - mu) / sd @ w + y.mean()

def folds(n, block):
    return [np.arange(i, min(n, i + block)) for i in range(0, n, block)]

def cv_rmse(X, y, block):
    n, err = len(y), []
    for test in folds(n, block):
        tr = np.setdiff1d(np.arange(n), test)
        if X is None: err += list((y[tr].mean() - y[test]) ** 2); continue
        def inner(lam):
            return np.mean(np.concatenate([(ridge(X[np.delete(tr, f)], y[np.delete(tr, f)], lam)(X[tr[f]]) - y[tr[f]]) ** 2
                                           for f in folds(len(tr), block)]))
        lam = min((.1, 1, 10, 100), key=inner)
        err += list((ridge(X[tr], y[tr], lam)(X[test]) - y[test]) ** 2)
    return float(np.sqrt(np.mean(err)))

def features(path):
    from tension_model import measure_notes, COMP
    info = read_notes(path); cur, _ = measure_notes(info)
    base = np.array([cur[k] for k in COMP]).T
    C = bar_coeffs(info); n = min(len(C), len(base)); C, base = C[:n], base[:n]
    f5 = np.abs(np.angle(C[:, 4] * np.conj(C[:, 4].sum()))) / np.pi
    four = np.c_[np.abs(C), f5]
    res = analyze(C, 2, 60); cyc = np.zeros((n, 1))
    if res: cyc[res[0][3]] = 1
    return {"media": None, "base": base, "+fourier": np.c_[base, four], "+ciclos": np.c_[base, four, cyc]}

def read_csv(path, n):
    pts = [(int(r["compas"]), float(r["tension"])) for r in csv.DictReader(open(path)) if r["tension"].strip()]
    if len(pts) < 4: die("anota al menos 4 compases")
    b, v = zip(*sorted(pts))
    return np.interp(np.arange(n), b, v)

def write_csv(path, values):
    with open(path, "w", newline="") as f:
        w = csv.writer(f); w.writerow(["compas", "tension"]); w.writerows(enumerate(values))

def nbars(path):
    info = read_notes(path)
    return int(np.ceil(max(x.off for x in info["notes"]) / info["bar_beats"] - 1e-9))

def cmd_template(a):
    write_csv(a.output, [""] * nbars(a.midi)); print("→", a.output)

def cmd_tap(a):
    info = read_notes(a.midi); names = [a.inport] if a.inport else [x for x in mido.get_input_names() if "nanokontrol" in x.lower()]
    if not names: die("no encuentro el controlador (usa --in)")
    val = [0.0]; samples = {}
    def cb(m):
        if m.type == "control_change" and m.control == a.cc: val[0] = m.value / 127
    spb = info["bar_beats"] * 60 / info["bpm"]      # asume tempo constante
    with mido.open_input(names[0], callback=cb), mido.open_output(a.outport) as out:
        t = 0.0
        try:
            for m in mido.MidiFile(a.midi):
                left = m.time
                while left > 0:
                    d = min(left, .05); threading.Event().wait(d); left -= d; t += d
                    samples.setdefault(int(t // spb), []).append(val[0])
                if not m.is_meta: out.send(m)
        finally:
            out.reset()
    write_csv(a.output, [round(float(np.mean(samples[b])), 3) if b in samples else "" for b in range(nbars(a.midi))])
    print("→", a.output)

def cmd_eval(a):
    F = features(a.midi); y = read_csv(a.notes, len(F["base"]))
    if len(y) < 3 * a.block: die("se necesitan al menos 3 bloques de compases (baja --block)")
    print(f"{len(y)} compases, bloques de {a.block}. RMSE fuera de muestra (menor es mejor):")
    for k, X in F.items(): print(f"  {k:<9} {cv_rmse(X, y, a.block):.3f}")

def selftest(a=None):
    r = np.random.default_rng(0); X = r.random((64, 3)); extra = r.random((64, 2))
    y = .3 * X[:, 0] + .6 * extra[:, 0] + .02 * r.normal(size=64)
    mean, base, full = cv_rmse(None, y, 8), cv_rmse(X, y, 8), cv_rmse(np.c_[X, extra], y, 8)
    ok = full < base < mean and full < .05
    print(f"media {mean:.3f}  base {base:.3f}  ampliado {full:.3f}\nSELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Ajuste de tensión percibida")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("template"); p.add_argument("midi"); p.add_argument("-o", "--output", required=True); p.set_defaults(f=cmd_template)
    p = sp.add_parser("tap"); p.add_argument("midi"); p.add_argument("-o", "--output", required=True); p.add_argument("--in", dest="inport")
    p.add_argument("--out", dest="outport"); p.add_argument("--cc", type=int, default=0); p.set_defaults(f=cmd_tap)
    p = sp.add_parser("eval"); p.add_argument("midi"); p.add_argument("notes"); p.add_argument("--block", type=int, default=8); p.set_defaults(f=cmd_eval)
    sp.add_parser("selftest").set_defaults(f=selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
