#!/usr/bin/env python3
"""
critic_pareto.py — Critic Pareto: crítico APRENDIDO y MULTIOBJETIVO para piezas
completas (tipicidad + preferencias por pares + coherencia + variedad) con
selección por frente de Pareto
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
quality_scorer.py (6 dimensiones), arc_supervisor, section_score y melody_critic
suman métricas con pesos escritos a mano e «ideales» fijos. Dos problemas:
  [1] Ley de Goodhart: todo bucle (melody_selector, evolver, pipeline_loop)
      optimiza esa suma y la explota. Una suma escalar además esconde los
      compromisos entre objetivos.
  [2] Los pesos e ideales son arbitrarios; melody_judge ya los APRENDE, pero solo
      para melodías.
Este crítico, para obras enteras (cualquier MIDI):
  typicality  distancia de Mahalanobis (regularizada) del vector de rasgos al
              corpus de referencia: premia lo PLAUSIBLE, no «más = mejor».
  preference  regresión logística de Bradley-Terry sobre DIFERENCIAS de rasgos
              con tus pares «A mejor que B»: aprende TUS pesos.
  coherence   similitud de perfil tonal entre compases adyacentes.
  variety     cuánta música distinta contiene (entropía de perfiles de compás)
              frente a repetir lo mismo.
Los objetivos NO se suman: `pareto` devuelve los frentes no dominados
(ordenación rápida NSGA-II + distancia de apiñamiento), y `choose` elige del
frente la pieza más cercana a un punto de preferencia (--prefer "typicality=1").
`score --judge` imprime un escalar (media de los objetivos pedidos) solo como
compatibilidad con pipeline_loop / neurosym_guide (--judge-cmd / --critic-cmd).

Modos de uso
  fit-typicality  CORPUS_DIR -o typ.json
  fit-preference  pares.txt --typ typ.json -o pref.json   (líneas: mejor.mid peor.mid)
  score   F1.mid F2.mid… --typ typ.json [--pref pref.json]     tabla de objetivos
  pareto  F1.mid F2.mid… --typ typ.json [--pref pref.json] [--copy-front DIR]
  choose  F1.mid …  --typ typ.json --prefer "typicality=1,variety=0.5"
  score   F.mid --typ typ.json --judge          # escalar, para bucles externos
  selftest
Solo mido + numpy (vía mu_core).
"""
import argparse, glob, json, math, os, shutil, sys
import numpy as np
from mu_core import read_notes, skyline, bars_of, detect_key, key_probs, pc_hist, die

FEATS = ["notas/pulso", "rango", "|intervalo|", "pasos", "saltos", "H(pc)", "conf.tono", "en tonalidad",
         "H(IOI)", "contratiempos", "sd vel", "coh.compás", "repetición", "cambios dir."]

def _cos(a, b):
    d = np.linalg.norm(a) * np.linalg.norm(b); return float(a @ b / d) if d > 0 else 0.0

def _ent(counts):
    c = np.array([x for x in counts if x > 0], float)
    if c.sum() == 0: return 0.0
    p = c / c.sum(); return float(-(p * np.log2(p)).sum())

def features(path):
    info = read_notes(path); ns = info["notes"]
    if len(ns) < 4: raise ValueError("muy pocas notas")
    sk = skyline(ns); end = max(n.off for n in ns)
    pit = np.array([n.pitch for n in sk]); iv = np.abs(np.diff(pit)) if len(pit) > 1 else np.zeros(1)
    tonic, mode, conf = detect_key(ns)
    scale = {(tonic + i) % 12 for i in ([0, 2, 4, 5, 7, 9, 11] if mode == "major" else [0, 2, 3, 5, 7, 8, 10])}
    ioi = np.diff([n.on for n in sk]) if len(sk) > 1 else np.ones(1)
    ioi_q = np.round(np.clip(ioi, 0, 4) / 0.25).astype(int)
    on_beats = np.array([n.on % 1.0 for n in ns])
    bars = bars_of(info); prof = [pc_hist(b) for b in bars if b]
    coh = np.mean([_cos(prof[i], prof[i + 1]) for i in range(len(prof) - 1)]) if len(prof) > 1 else 0.0
    rep = np.mean([max(_cos(prof[i], prof[j]) > 0.95 for j in range(i)) for i in range(1, len(prof))]) if len(prof) > 1 else 0.0
    dirs = np.sign(np.diff(pit)); dirs = dirs[dirs != 0]
    chg = float(np.mean(dirs[1:] != dirs[:-1])) if len(dirs) > 1 else 0.0
    f = [len(ns) / max(end, 1.0), (pit.max() - pit.min()) / 24.0, iv.mean() / 12.0, float(np.mean(iv <= 2)),
         float(np.mean(iv >= 5)), _ent(pc_hist(ns)) / math.log2(12), conf,
         float(np.mean([n.pitch % 12 in scale for n in ns])), _ent(np.bincount(ioi_q)) / 3.0,
         float(np.mean(on_beats > 0.01)), float(np.std([n.vel for n in ns]) / 32.0), float(coh), float(rep), chg]
    prof_vecs = np.array([p / p.sum() for p in prof if p.sum() > 0])
    return np.array(f, float), prof_vecs

def variety(prof):
    if len(prof) < 2: return 0.0
    keys = [tuple(np.round(p * 8).astype(int)) for p in prof]
    return float(len(set(keys)) / len(keys))

def coherence(prof):
    return float(np.mean([_cos(prof[i], prof[i + 1]) for i in range(len(prof) - 1)])) if len(prof) > 1 else 0.0

# ─────────────────────────────── modelos ─────────────────────────────────────
def fit_typicality(dir_, out):
    X = []
    for f in sorted(glob.glob(os.path.join(dir_, "**", "*.mid"), recursive=True)):
        try: X.append(features(f)[0])
        except Exception: pass
    if len(X) < 5: die("corpus insuficiente (≥5 MIDIs válidos)")
    X = np.array(X); mu = X.mean(0); sd = np.maximum(X.std(0), 0.05); Z = (X - mu) / sd
    cov = np.cov(Z.T) + 0.1 * np.eye(Z.shape[1])
    json.dump(dict(mu=mu.tolist(), sd=sd.tolist(), prec=np.linalg.inv(cov).tolist(), n=len(X)), open(out, "w"))
    print(f"tipicidad: {len(X)} piezas → {out}")

def load(path): return json.load(open(path)) if path else None

def typicality(x, T):
    z = (x - np.array(T["mu"])) / np.array(T["sd"]); d2 = float(z @ np.array(T["prec"]) @ z)
    return math.exp(-0.5 * d2 / len(x))

def fit_preference(pairs_file, T, out, iters=800, lr=0.2, l2=0.02):
    D = []; base = os.path.dirname(os.path.abspath(pairs_file))
    for line in open(pairs_file):
        t = line.split()
        if len(t) < 2 or line.startswith("#"): continue
        a, b = [x if os.path.isabs(x) else os.path.join(base, x) for x in t[:2]]
        xa, xb = features(a)[0], features(b)[0]
        sd = np.array(T["sd"]); D.append((xa - xb) / sd)
    D = np.array(D); w = np.zeros(D.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(D @ w))); g = D.T @ (1 - p) / len(D) - l2 * w; w += lr * g
    acc = float(np.mean(D @ w > 0))
    json.dump(dict(w=w.tolist(), n=len(D), train_acc=acc), open(out, "w"))
    top = sorted(zip(FEATS, w), key=lambda t: -abs(t[1]))[:5]
    print(f"preferencia: {len(D)} pares, acierto {acc:.2f} → {out}")
    print("  pesos principales: " + ", ".join(f"{n} {v:+.2f}" for n, v in top))

def objectives(path, T, P=None):
    x, prof = features(path)
    o = {"typicality": typicality(x, T) if T else 0.5, "coherence": coherence(prof), "variety": variety(prof)}
    if P:
        z = (x - np.array(T["mu"])) / np.array(T["sd"]); o["preference"] = float(1 / (1 + math.exp(-max(-30.0, min(30.0, float(z @ np.array(P["w"])))))))
    return o

# ─────────────────────────────── Pareto ──────────────────────────────────────
def dominates(a, b): return all(x >= y for x, y in zip(a, b)) and any(x > y for x, y in zip(a, b))

def pareto_fronts(V):
    n = len(V); S = [[] for _ in range(n)]; cnt = [0] * n; fronts = [[]]
    for p in range(n):
        for q in range(n):
            if p == q: continue
            if dominates(V[p], V[q]): S[p].append(q)
            elif dominates(V[q], V[p]): cnt[p] += 1
        if cnt[p] == 0: fronts[0].append(p)
    i = 0
    while fronts[i]:
        nxt = []
        for p in fronts[i]:
            for q in S[p]:
                cnt[q] -= 1
                if cnt[q] == 0: nxt.append(q)
        i += 1; fronts.append(nxt)
    return fronts[:-1]

def crowding(V, front):
    d = {i: 0.0 for i in front}
    for m in range(len(V[0])):
        s = sorted(front, key=lambda i: V[i][m]); d[s[0]] = d[s[-1]] = float("inf")
        rng = V[s[-1]][m] - V[s[0]][m] or 1.0
        for k in range(1, len(s) - 1): d[s[k]] += (V[s[k + 1]][m] - V[s[k - 1]][m]) / rng
    return d

def table(files, T, P):
    rows = [(f, objectives(f, T, P)) for f in files]; names = list(rows[0][1].keys())
    return rows, names

def cmd_score(a):
    T, P = load(a.typ), load(a.pref); rows, names = table(a.files, T, P)
    if a.judge:
        sel = [n for n in (a.only.split(",") if a.only else names) if n in names]
        print(f"{np.mean([rows[0][1][n] for n in sel]):.6f}"); return
    print(f"{'fichero':<32}" + "".join(f"{n:>12}" for n in names))
    for f, o in rows: print(f"{os.path.basename(f):<32}" + "".join(f"{o[n]:12.3f}" for n in names))

def cmd_pareto(a):
    T, P = load(a.typ), load(a.pref); rows, names = table(a.files, T, P)
    V = [[o[n] for n in names] for _, o in rows]; fronts = pareto_fronts(V)
    for k, fr in enumerate(fronts):
        cr = crowding(V, fr)
        print(f"frente {k+1}:")
        for i in sorted(fr, key=lambda i: -cr[i]):
            print(f"  {os.path.basename(rows[i][0]):<30} " + " ".join(f"{n}={V[i][j]:.2f}" for j, n in enumerate(names)))
    if a.copy_front:
        os.makedirs(a.copy_front, exist_ok=True)
        for i in fronts[0]: shutil.copy(rows[i][0], a.copy_front)
        print(f"frente 1 copiado a {a.copy_front}")

def cmd_choose(a):
    T, P = load(a.typ), load(a.pref); rows, names = table(a.files, T, P)
    V = np.array([[o[n] for n in names] for _, o in rows]); front = pareto_fronts(V.tolist())[0]
    want = {k: float(v) for k, v in (kv.split("=") for kv in a.prefer.split(","))}
    tgt = np.array([want.get(n, V[:, j].max()) for j, n in enumerate(names)])
    rng = V.max(0) - V.min(0); rng[rng == 0] = 1
    best = min(front, key=lambda i: float(np.linalg.norm((V[i] - tgt) / rng)))
    print(os.path.basename(rows[best][0]))

# ─────────────────────────────── selftest ────────────────────────────────────
def _make(path, rnd, good=True, n=48):
    from mu_core import Note, write_notes
    scale = [60, 62, 64, 65, 67, 69, 71, 72]; notes = []; t = 0.0; i = 3
    motif = [rnd.choice([-1, 1, 1, 2, -2]) for _ in range(4)]
    for k in range(n):
        if good:
            i = max(0, min(7, i + (motif[k % 4] if (k // 4) % 2 == 0 else rnd.choice([-1, 1])))); p = scale[i]
            d = rnd.choice([0.5, 0.5, 1.0])
        else:
            p = rnd.randint(40, 90); d = rnd.choice([0.25, 0.75, 0.125, 1.5])
        notes.append(Note(t, d * 0.9, p, rnd.randint(40, 110) if not good else rnd.randint(70, 90))); t += d
    write_notes(path, [notes])

def selftest():
    import random, tempfile
    rnd = random.Random(0); d = tempfile.mkdtemp(); corp = os.path.join(d, "c"); os.makedirs(corp)
    for k in range(14): _make(os.path.join(corp, f"g{k}.mid"), rnd, True)
    typ = os.path.join(d, "typ.json"); fit_typicality(corp, typ); T = load(typ)
    good = [os.path.join(d, f"tg{k}.mid") for k in range(4)]; bad = [os.path.join(d, f"tb{k}.mid") for k in range(4)]
    for f in good: _make(f, rnd, True)
    for f in bad: _make(f, rnd, False)
    tg = np.mean([objectives(f, T)["typicality"] for f in good]); tb = np.mean([objectives(f, T)["typicality"] for f in bad])
    assert tg > 2 * tb, f"tipicidad no separa ({tg:.3f} vs {tb:.3f})"
    pairs = os.path.join(d, "pairs.txt")
    with open(pairs, "w") as fh:
        for k in range(10):
            a_, b_ = os.path.join(d, f"pa{k}.mid"), os.path.join(d, f"pb{k}.mid")
            _make(a_, rnd, True); _make(b_, rnd, False); fh.write(f"{a_} {b_}\n")
    pref = os.path.join(d, "pref.json"); fit_preference(pairs, T, pref); P = load(pref)
    ok = np.mean([objectives(g, T, P)["preference"] > objectives(b, T, P)["preference"] for g, b in zip(good, bad)])
    assert ok >= 0.75, f"la preferencia aprendida no generaliza ({ok})"
    V = [[1, 0], [0, 1], [0.5, 0.5], [0.4, 0.4], [0.2, 0.9]]
    fr = pareto_fronts(V)
    assert sorted(fr[0]) == [0, 1, 2, 4] and fr[1] == [3], f"frentes mal: {fr}"
    print(f"selftest OK: tipicidad buena/mala {tg:.3f}/{tb:.3f}, preferencia generaliza {ok:.2f}, Pareto correcto")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("fit-typicality"); p.add_argument("dir"); p.add_argument("-o", "--out", required=True)
    p = sp.add_parser("fit-preference"); p.add_argument("pairs"); p.add_argument("--typ", required=True); p.add_argument("-o", "--out", required=True)
    for c in ("score", "pareto", "choose"):
        p = sp.add_parser(c); p.add_argument("files", nargs="+"); p.add_argument("--typ", required=True); p.add_argument("--pref")
        if c == "score": p.add_argument("--judge", action="store_true"); p.add_argument("--only")
        if c == "pareto": p.add_argument("--copy-front")
        if c == "choose": p.add_argument("--prefer", required=True)
    sp.add_parser("selftest")
    a = ap.parse_args()
    if a.cmd == "fit-typicality": fit_typicality(a.dir, a.out)
    elif a.cmd == "fit-preference": fit_preference(a.pairs, load(a.typ), a.out)
    elif a.cmd == "score": cmd_score(a)
    elif a.cmd == "pareto": cmd_pareto(a)
    elif a.cmd == "choose": cmd_choose(a)
    else: selftest()

if __name__ == "__main__":
    main()
