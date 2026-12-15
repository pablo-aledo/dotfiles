#!/usr/bin/env python3
"""
melody_judge.py — Melody Judge: juez único de melodías basado en un modelo
aprendido del corpus + preferencias por pares
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
quality_scorer y melody_critic puntúan con sumas de métricas definidas a mano y
con «ideales» fijos (ámbito 8ª–10ª, clímax al 60–75 %): culturalmente arbitrarios
y distintos en cada herramienta, de modo que cada bucle de selección optimiza una
vara diferente. Aquí el criterio se APRENDE:
  [1] MODELO   n-gramas con descuento absoluto interpolado (orden ≤3, estilo
               Kneser-Ney) sobre (intervalo, clase de IOI) y sobre grados de
               escala. «bits por nota» = −log2 P  (predictor ≡ compresor).
  [2] TIPICIDAD la sorpresa media se compara con la distribución del propio
               corpus: ni demasiado predecible ni caótica (zona típica), no
               «más bits = mejor» ni «menos bits = mejor».
  [3] PREFERENCIAS  Bradley-Terry (regresión logística sobre DIFERENCIAS de
               rasgos) con pares «A mejor que B»: aprende TUS pesos en lugar de
               imponer los de la suite. Los pesos son legibles (explicación).
Es importable: from melody_judge import load_model, judge
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  train     CORPUS_DIR -o model.json      aprende el LM y calibra la tipicidad
  score     obra.mid [...] -m model.json  bits/nota, tipicidad, juicio (--json)
  rank      carpeta|ficheros -m model.json  ordena (usa pesos de preferencia si hay)
  prefer    pares.txt -m model.json -o model.json   «mejor.mid > peor.mid» por línea
  selftest
Opciones: --track N · --order 3 · --discount 0.75
Salida: rc 0 ok · 1 error de uso · 2 sin melodía válida
"""
import argparse, glob, json, math, os, sys, random
from collections import defaultdict
import numpy as np
from mu_core import read_notes, skyline, detect_key, die, Note, write_notes

IOI_CLASSES = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0]

def ioi_cls(x):
    return min(range(len(IOI_CLASSES)), key=lambda i: abs(IOI_CLASSES[i] - x))

def melody_of(path, track=None):
    info = read_notes(path); ns = info["notes"]
    if track is not None: ns = [n for n in ns if n.track == track]
    return skyline(ns), info

def tokens(mel, key=None):
    """-> (seq_intervalo_ritmo, seq_grados, bar index por token)"""
    if len(mel) < 3: return [], [], []
    tonic = (key or detect_key(mel))[0]
    ir, deg = [], []
    for a, b in zip(mel[:-1], mel[1:]):
        ioi = max(0.01, b.on - a.on)
        ir.append(f"{max(-12, min(12, b.pitch - a.pitch))}/{ioi_cls(ioi)}")
    for a, b in zip(mel[:-1], mel[1:]):
        deg.append(f"{(a.pitch - tonic) % 12}>{(b.pitch - tonic) % 12}")
    return ir, deg, None

class NGram:
    """Descuento absoluto interpolado. Contextos = tuplas de tokens previos."""
    def __init__(self, order=3, d=0.75):
        self.order, self.d = order, d
        self.c = [defaultdict(lambda: defaultdict(int)) for _ in range(order + 1)]
        self.vocab = set()
    def fit(self, seq):
        for i, w in enumerate(seq):
            self.vocab.add(w)
            for o in range(self.order + 1):
                if i - o < 0: break
                self.c[o][tuple(seq[i - o:i])][w] += 1
    def prob(self, ctx, w):
        V = len(self.vocab) + 1
        p = 1.0 / V
        for o in range(0, self.order + 1):
            if o > len(ctx): break
            h = tuple(ctx[len(ctx) - o:]) if o else ()
            tab = self.c[o].get(h)
            if not tab: continue
            tot = sum(tab.values()); n1 = len(tab)
            p = max(tab.get(w, 0) - self.d, 0) / tot + (self.d * n1 / tot) * p
        return p
    def bits(self, seq):
        return [-math.log2(self.prob(seq[max(0, i - self.order):i], w)) for i, w in enumerate(seq)]
    def to_json(self):
        return dict(order=self.order, d=self.d, vocab=sorted(self.vocab),
                    c=[{"|".join(k): dict(v) for k, v in lvl.items()} for lvl in self.c])
    @staticmethod
    def from_json(j):
        m = NGram(j["order"], j["d"]); m.vocab = set(j["vocab"])
        for o, lvl in enumerate(j["c"]):
            for k, v in lvl.items():
                m.c[o][tuple(k.split("|")) if k else ()].update(v)
        return m

def features(mel, model=None):
    """Vector de rasgos legibles. Con modelo añade bits y tipicidad."""
    if len(mel) < 4: return None
    p = np.array([n.pitch for n in mel]); iv = np.diff(p)
    ioi = np.diff([n.on for n in mel])
    f = {}
    f["pasos"] = float(np.mean(np.abs(iv) <= 2))
    f["saltos_grandes"] = float(np.mean(np.abs(iv) > 5))
    f["repetidas"] = float(np.mean(iv == 0))
    f["ambito_oct"] = float((p.max() - p.min()) / 12)
    f["clímax_pos"] = float(int(p.argmax()) / max(1, len(p) - 1))
    s = np.sign(iv[iv != 0]); f["cambios_dir"] = float(np.mean(s[1:] != s[:-1])) if len(s) > 2 else 0.0
    leaps = np.nonzero(np.abs(iv[:-1]) > 4)[0]
    f["saltos_sin_compensar"] = float(np.mean([np.sign(iv[i + 1]) == np.sign(iv[i]) for i in leaps])) if len(leaps) else 0.0
    cls = np.array([ioi_cls(x) for x in ioi]); pr = np.bincount(cls, minlength=8) / len(cls)
    f["entropía_ritmo"] = float(-(pr[pr > 0] * np.log2(pr[pr > 0])).sum())
    pc = np.bincount(p % 12, minlength=12) / len(p)
    f["entropía_alturas"] = float(-(pc[pc > 0] * np.log2(pc[pc > 0])).sum())
    f["conf_tonal"] = float(detect_key(mel)[2])
    if model:
        ir, deg, _ = tokens(mel)
        b1 = float(np.mean(model["ir"].bits(ir))); b2 = float(np.mean(model["deg"].bits(deg)))
        f["bits_ir"], f["bits_grados"] = b1, b2
        cal = model["cal"]
        f["desv_tipic"] = float(abs((b1 + b2) - cal["median"]) / max(cal["mad"], 1e-6))
    return f

def load_model(path):
    j = json.load(open(path, encoding="utf-8"))
    j["ir"] = NGram.from_json(j["ir"]); j["deg"] = NGram.from_json(j["deg"])
    return j

def typicality(bits_total, cal):
    """Fracción del corpus que se desvía MÁS que esta obra respecto a la mediana (0-1)."""
    dev = abs(bits_total - cal["median"])
    devs = cal["devs"]
    return float(np.mean(np.array(devs) >= dev)) if devs else 0.5

def judge(mel, model):
    f = features(mel, model)
    if f is None: return None
    tip = typicality(f["bits_ir"] + f["bits_grados"], model["cal"])
    out = dict(features=f, bits_total=round(f["bits_ir"] + f["bits_grados"], 3), tipicidad=round(tip, 3))
    w = model.get("pref")
    if w:
        x = np.array([f[k] for k in w["names"]]); z = (x - np.array(w["mu"])) / np.array(w["sd"])
        s = float(z @ np.array(w["w"])); out["preferencia"] = round(1 / (1 + math.exp(-s)), 3)
        out["contrib"] = {k: round(float(zi * wi), 3) for k, zi, wi in zip(w["names"], z, w["w"])}
        out["score"] = out["preferencia"]
    else:
        out["score"] = out["tipicidad"]
    return out

def cmd_train(a):
    files = sorted(glob.glob(os.path.join(a.corpus, "**", "*.mid*"), recursive=True))
    mels = []
    for f in files:
        try: m, _ = melody_of(f, a.track)
        except Exception: continue
        if len(m) >= 8: mels.append(m)
    if len(mels) < 4: die("corpus demasiado pequeño (<4 melodías válidas)")
    rnd = random.Random(0); idx = list(range(len(mels))); rnd.shuffle(idx)
    ncal = max(2, len(mels) // 5); cal_i, tr_i = idx[:ncal], idx[ncal:]
    def build(ids):
        ir, dg = NGram(a.order, a.discount), NGram(a.order, a.discount)
        for i in ids:
            s1, s2, _ = tokens(mels[i]); ir.fit(s1); dg.fit(s2)
        return ir, dg
    ir, dg = build(tr_i)
    tot = []
    for i in cal_i:   # calibración en piezas RETENIDAS (no sesgada a la baja)
        s1, s2, _ = tokens(mels[i]); tot.append(np.mean(ir.bits(s1)) + np.mean(dg.bits(s2)))
    med = float(np.median(tot)); mad = float(np.median(np.abs(np.array(tot) - med)) * 1.4826 + 0.25)
    ir, dg = build(range(len(mels)))   # modelo final con todo el corpus
    model = dict(ir=ir.to_json(), deg=dg.to_json(), cal=dict(median=med, mad=mad, devs=[abs(t - med) for t in tot]), n=len(mels))
    json.dump(model, open(a.output, "w"), ensure_ascii=False)
    print(f"modelo: {len(mels)} melodías · calibración en {len(cal_i)} retenidas · mediana {med:.2f} bits/nota (MAD {mad:.2f}) → {a.output}")
    return 0

def _expand(paths):
    out = []
    for p in paths:
        out += sorted(glob.glob(os.path.join(p, "*.mid*"))) if os.path.isdir(p) else [p]
    return out

def cmd_score(a, rank=False):
    model = load_model(a.model); res = []
    for f in _expand(a.inputs):
        m, _ = melody_of(f, a.track); j = judge(m, model)
        if j: res.append((f, j))
    if not res: return 2
    if rank: res.sort(key=lambda r: -r[1]["score"])
    if a.json: json.dump([dict(file=f, **j) for f, j in res], open(a.json, "w"), indent=1, ensure_ascii=False)
    for f, j in res:
        extra = f" pref {j['preferencia']:.2f}" if "preferencia" in j else ""
        print(f"{j['score']:.3f}  bits/nota {j['bits_total']:5.2f}  tipicidad {j['tipicidad']:.2f}{extra}  {os.path.basename(f)}")
        if len(res) == 1 and "contrib" in j:
            for k, v in sorted(j["contrib"].items(), key=lambda kv: -abs(kv[1]))[:5]: print(f"    {k:<22} {v:+.2f}")
    return 0

def fit_bt(X, y_pairs, l2=0.1, it=800, lr=0.3):
    """X: dict nombre-> matriz? aquí X = diffs (n_pairs × d) con etiqueta implícita 1 (A>B)."""
    w = np.zeros(X.shape[1])
    D = np.vstack([X, -X])                       # simetrizar para evitar sesgo
    y = np.r_[np.ones(len(X)), np.zeros(len(X))]
    for _ in range(it):
        p = 1 / (1 + np.exp(-(D @ w))); g = D.T @ (p - y) / len(D) + l2 * w / len(D)
        w -= lr * g * 4
    return w

def cmd_prefer(a):
    model = load_model(a.model); pairs = []
    for line in open(a.pairs, encoding="utf-8"):
        line = line.strip()
        if ">" in line and not line.startswith("#"):
            x, y = [s.strip() for s in line.split(">", 1)]; pairs.append((x, y))
    names = None; A, B = [], []
    for x, y in pairs:
        fx, fy = features(melody_of(x, a.track)[0], model), features(melody_of(y, a.track)[0], model)
        if fx is None or fy is None: continue
        names = names or sorted(fx); A.append([fx[k] for k in names]); B.append([fy[k] for k in names])
    if len(A) < 4: die("hacen falta ≥4 pares válidos")
    A, B = np.array(A), np.array(B); allx = np.vstack([A, B]); mu, sd = allx.mean(0), allx.std(0) + 1e-6
    w = fit_bt((A - B) / sd, None)
    acc = float(np.mean(((A - B) / sd) @ w > 0))
    model["pref"] = dict(names=names, mu=mu.tolist(), sd=sd.tolist(), w=w.tolist(), train_acc=acc, n_pairs=len(A))
    out = dict(model); out["ir"] = model["ir"].to_json(); out["deg"] = model["deg"].to_json()
    json.dump(out, open(a.output, "w"), ensure_ascii=False)
    print(f"preferencias: {len(A)} pares · exactitud en entrenamiento {acc:.0%}")
    for k, v in sorted(zip(names, w), key=lambda kv: -abs(kv[1]))[:6]: print(f"  {k:<22} {v:+.2f}")
    return 0

def selftest():
    import tempfile
    rnd = random.Random(1); tmp = tempfile.mkdtemp()
    scale = [0, 2, 4, 5, 7, 9, 11]
    def melody(kind, n=32, seed=0):
        r = random.Random(seed); deg, t, out = 0, 0.0, []
        for _ in range(n):
            if kind == "tonal": deg += r.choice([-1, -1, 1, 1, 1, 0, 2, -2])
            else: deg += r.choice([-9, -6, -5, 5, 6, 9, 7, -7])
            deg = max(-4, min(11, deg)); p = 60 + 12 * (deg // 7) + scale[deg % 7]
            d = r.choice([0.5, 0.5, 1.0, 1.0]) if kind == "tonal" else r.choice([0.25, 0.75, 1.5, 0.5, 2.0, 3.0])
            out.append(Note(t, d * 0.9, p, 80)); t += d
        return out
    cdir = os.path.join(tmp, "corpus"); os.makedirs(cdir)
    for i in range(24): write_notes(os.path.join(cdir, f"t{i}.mid"), [melody("tonal", seed=i)])
    class A: pass
    a = A(); a.corpus, a.output, a.order, a.discount, a.track = cdir, os.path.join(tmp, "m.json"), 3, 0.75, None
    cmd_train(a); model = load_model(a.output)
    good = np.mean([judge(melody("tonal", seed=100 + i), model)["tipicidad"] for i in range(10)])
    bad = np.mean([judge(melody("caos", seed=200 + i), model)["tipicidad"] for i in range(10)])
    okA = good > bad + 0.3
    print(f"tipicidad media: tonal {good:.2f} vs caótica {bad:.2f} → {'OK' if okA else 'FALLO'}")
    # preferencias: el usuario prefiere melodías con muchos pasos → debe aprender 'pasos' > 0
    pf = os.path.join(tmp, "pairs.txt"); lines = []
    for i in range(20):
        w, l = os.path.join(tmp, f"w{i}.mid"), os.path.join(tmp, f"l{i}.mid")
        write_notes(w, [melody("tonal", seed=300 + i)]); write_notes(l, [melody("caos", seed=400 + i)]); lines.append(f"{w} > {l}")
    open(pf, "w").write("\n".join(lines))
    b = A(); b.pairs, b.model, b.output, b.track = pf, a.output, os.path.join(tmp, "m2.json"), None
    cmd_prefer(b); m2 = load_model(b.output)
    sg = judge(melody("tonal", seed=900), m2)["score"]; sb = judge(melody("caos", seed=901), m2)["score"]
    okB = sg > sb
    print(f"preferencia aprendida: tonal {sg:.2f} vs caótica {sb:.2f} → {'OK' if okB else 'FALLO'}")
    print("SELFTEST", "OK" if okA and okB else "FALLO"); return 0 if okA and okB else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Juez de melodías: LM aprendido + preferencias")
    sp = ap.add_subparsers(dest="cmd", required=True)
    t = sp.add_parser("train"); t.add_argument("corpus"); t.add_argument("-o", "--output", required=True)
    t.add_argument("--order", type=int, default=3); t.add_argument("--discount", type=float, default=0.75)
    for nm in ("score", "rank"):
        s = sp.add_parser(nm); s.add_argument("inputs", nargs="+"); s.add_argument("-m", "--model", required=True); s.add_argument("--json")
    p = sp.add_parser("prefer"); p.add_argument("pairs"); p.add_argument("-m", "--model", required=True); p.add_argument("-o", "--output", required=True)
    sp.add_parser("selftest")
    for s in sp.choices.values():
        if s.prog.endswith("selftest"): continue
        s.add_argument("--track", type=int)
    a = ap.parse_args(argv)
    if a.cmd == "train": return cmd_train(a)
    if a.cmd == "score": return cmd_score(a)
    if a.cmd == "rank": return cmd_score(a, True)
    if a.cmd == "prefer": return cmd_prefer(a)
    return selftest()

if __name__ == "__main__":
    sys.exit(main())
