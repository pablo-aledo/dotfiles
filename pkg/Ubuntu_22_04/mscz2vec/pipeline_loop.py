#!/usr/bin/env python3
"""
pipeline_loop.py — Pipeline Loop: bucle CERRADO generar → juzgar → proponer sobre
cualquier herramienta de la suite (optimización bayesiana con proceso gaussiano)
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
runner.py ejecuta un plan una sola vez, en lazo abierto: nada mide si el
resultado es bueno ni reintenta con otros parámetros; melody_selector cierra el
bucle solo para melodías. Esta herramienta cierra el bucle de cualquier comando:
  ESPECIFICACIÓN (JSON)
    command   plantilla con {parámetro} y {out} (fichero MIDI de salida)
    params    nombre → [min,max] (continuo) | {"int":[a,b]} | ["a","b",…] (categórico)
  JUEZ
    --judge-model m.json   melody_judge (preferencias si el modelo las trae)
    --judge-cmd "cmd {midi}"   cualquier programa que imprima un número (mayor = mejor)
  BÚSQUEDA   n0 puntos aleatorios y luego proceso gaussiano (núcleo RBF) +
             mejora esperada sobre 400 candidatos: pocas evaluaciones caras,
             sin población de 10×5. Los categóricos se codifican one-hot.
  SALIDA     historial JSON + el mejor MIDI copiado a --best; semillas fijas
             por evaluación (reproducible con --seed).
Para calidad-DIVERSIDAD (paleta de piezas distintas) usa qd_studio.py; esto es el
caso de «dame el mejor» con presupuesto pequeño.
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  run   spec.json --judge-model m.json [--budget 30] [--n0 8] [--best mejor.mid] [--history h.json]
  selftest
Salida: rc 0 ok · 1 error de uso · 2 ninguna evaluación válida
"""
import argparse, json, math, os, random, shlex, shutil, subprocess, sys, tempfile
import numpy as np
from mu_core import die

def encode(params, x):
    v = []
    for k, spec in params.items():
        if isinstance(spec, list) and spec and isinstance(spec[0], str):
            v += [1.0 if x[k] == c else 0.0 for c in spec]
        else:
            lo, hi = (spec["int"] if isinstance(spec, dict) else spec); v.append((x[k] - lo) / max(hi - lo, 1e-9))
    return np.array(v, float)

def sample(params, rnd):
    x = {}
    for k, spec in params.items():
        if isinstance(spec, dict): x[k] = rnd.randint(*spec["int"])
        elif isinstance(spec[0], str): x[k] = rnd.choice(spec)
        else: x[k] = rnd.uniform(*spec)
    return x

def gp_fit(X, y, ls=0.35, noise=1e-3):
    d = ((X[:, None, :] - X[None, :, :]) ** 2).sum(-1); K = np.exp(-d / (2 * ls ** 2)) + noise * np.eye(len(X))
    L = np.linalg.cholesky(K); a = np.linalg.solve(L.T, np.linalg.solve(L, y)); return X, L, a, ls

def gp_pred(m, Xs):
    X, L, a, ls = m
    ks = np.exp(-((Xs[:, None, :] - X[None, :, :]) ** 2).sum(-1) / (2 * ls ** 2))
    mu = ks @ a; v = np.linalg.solve(L, ks.T); var = np.clip(1.0 - (v ** 2).sum(0), 1e-9, None); return mu, np.sqrt(var)

def ei(mu, sd, best):
    z = (mu - best) / sd; cdf = 0.5 * (1 + np.vectorize(math.erf)(z / math.sqrt(2))); pdf = np.exp(-0.5 * z ** 2) / math.sqrt(2 * math.pi)
    return (mu - best) * cdf + sd * pdf

def evaluate(spec, x, judge, workdir, i, seed):
    out = os.path.join(workdir, f"cand_{i:03d}.mid"); vals = dict(x, out=out, seed=seed)
    cmd = spec["command"].format(**{k: (f"{v:.5g}" if isinstance(v, float) else v) for k, v in vals.items()})
    r = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=spec.get("timeout", 120))
    if r.returncode != 0 or not os.path.exists(out): return None, out
    return judge(out), out

def make_judge(a):
    if a.judge_model:
        from melody_judge import load_model, judge as jd, melody_of
        model = load_model(a.judge_model)
        def f(p):
            j = jd(melody_of(p)[0], model); return None if j is None else float(j["score"])
        return f
    if a.judge_cmd:
        def f(p):
            r = subprocess.run(shlex.split(a.judge_cmd.format(midi=p)), capture_output=True, text=True)
            try: return float(r.stdout.strip().split()[-1])
            except Exception: return None
        return f
    die("falta --judge-model o --judge-cmd")

def optimize(spec, judge, budget=30, n0=8, seed=0, workdir=None):
    rnd = random.Random(seed); np.random.seed(seed); params = spec["params"]
    workdir = workdir or tempfile.mkdtemp(); hist = []
    def add(x):
        i = len(hist); s, path = evaluate(spec, x, judge, workdir, i, rnd.randint(0, 99999) if "seed" in spec["command"] else 0)
        hist.append(dict(i=i, x=x, score=s, file=path)); return s
    while len(hist) < n0: add(sample(params, rnd))
    while len(hist) < budget:
        ok = [h for h in hist if h["score"] is not None]
        if len(ok) < 3: add(sample(params, rnd)); continue
        X = np.array([encode(params, h["x"]) for h in ok]); y = np.array([h["score"] for h in ok]); mu_y, sd_y = y.mean(), y.std() + 1e-9
        m = gp_fit(X, (y - mu_y) / sd_y); cands = [sample(params, rnd) for _ in range(400)]
        mu, sd = gp_pred(m, np.array([encode(params, c) for c in cands])); e = ei(mu, sd, ((y - mu_y) / sd_y).max())
        add(cands[int(np.argmax(e))])
    return hist

def cmd_run(a):
    spec = json.load(open(a.spec)); judge = make_judge(a)
    hist = optimize(spec, judge, a.budget, a.n0, a.seed)
    ok = [h for h in hist if h["score"] is not None]
    if not ok: print("ninguna evaluación válida (¿falla el comando?)"); return 2
    best = max(ok, key=lambda h: h["score"]); first = ok[:a.n0]
    print(f"{len(ok)}/{len(hist)} evaluaciones válidas · inicial (aleatorio) media {np.mean([h['score'] for h in first]):.3f} · mejor {best['score']:.3f}")
    print("mejores parámetros:", json.dumps(best["x"]))
    if a.best: shutil.copy(best["file"], a.best); print("→", a.best)
    if a.history: json.dump([{k: v for k, v in h.items() if k != "file"} for h in hist], open(a.history, "w"), indent=1)
    return 0

def selftest():
    import tempfile
    from mu_core import Note, write_notes
    import melody_judge as mj
    tmp = tempfile.mkdtemp(); scale = [0, 2, 4, 5, 7, 9, 11]
    gen = os.path.join(tmp, "gen.py")
    open(gen, "w").write('''import sys, random
sys.path.insert(0, %r)
from mu_core import Note, write_notes
leap, seed, out = float(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
r = random.Random(seed); sc = [0,2,4,5,7,9,11]; deg = 0; t = 0.0; ns = []
for _ in range(32):
    deg += int(round(r.choice([-1,1,1,-1,2,-2]) * (1 + 4 * leap * r.random()))); deg = max(-4, min(11, deg))
    d = r.choice([0.5, 1.0]); ns.append(Note(t, d*0.9, 60 + 12*(deg//7) + sc[deg%%7], 80)); t += d
write_notes(out, [ns])
''' % os.path.dirname(os.path.abspath(__file__)))
    cdir = os.path.join(tmp, "c"); os.makedirs(cdir)
    r = random.Random(1)
    for i in range(20):
        deg, t, ns = 0, 0.0, []
        for _ in range(32):
            deg = max(-4, min(11, deg + r.choice([-1, -1, 1, 1, 0, 2, -2]))); d = r.choice([0.5, 1.0])
            ns.append(Note(t, d * 0.9, 60 + 12 * (deg // 7) + scale[deg % 7], 80)); t += d
        write_notes(os.path.join(cdir, f"c{i}.mid"), [ns])
    class A: pass
    a = A(); a.corpus, a.output, a.order, a.discount, a.track = cdir, os.path.join(tmp, "m.json"), 3, 0.75, None; mj.cmd_train(a)
    spec = dict(command=f"{sys.executable} {gen} {{leap}} {{seed}} {{out}}", params={"leap": [0.0, 1.0]})
    judge = make_judge(type("J", (), dict(judge_model=a.output, judge_cmd=None))())
    hist = optimize(spec, judge, budget=16, n0=5, seed=2, workdir=tmp)
    ok = [h for h in hist if h["score"] is not None]
    init = np.mean([h["x"]["leap"] for h in ok[:5]]); best = max(ok, key=lambda h: h["score"])
    top3 = np.mean([h["x"]["leap"] for h in sorted(ok, key=lambda h: -h["score"])[:3]])
    print(f"{len(ok)} evaluaciones; salto medio inicial {init:.2f}; los 3 mejores tienen salto medio {top3:.2f}; mejor {best['x']['leap']:.2f} (score {best['score']:.2f})")
    good = top3 < 0.45 and len(ok) == 16
    print("SELFTEST", "OK" if good else "FALLO"); return 0 if good else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Bucle cerrado generar→juzgar→proponer (BO con GP)")
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("run"); r.add_argument("spec"); r.add_argument("--judge-model"); r.add_argument("--judge-cmd")
    r.add_argument("--budget", type=int, default=30); r.add_argument("--n0", type=int, default=8); r.add_argument("--seed", type=int, default=0)
    r.add_argument("--best"); r.add_argument("--history")
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    return cmd_run(a) if a.cmd == "run" else selftest()

if __name__ == "__main__":
    sys.exit(main())
