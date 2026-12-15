#!/usr/bin/env python3
"""
tension_model.py — Tension Model: UNA definición medible de tensión por compás
(distancia tonal + rugosidad + sorpresa online + actividad), con pesos ajustables
a tu propia curva
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
tension_designer dibuja curvas a mano; arc_supervisor, mosaic_composer y
quality_scorer miden «tensión» cada uno a su manera (intervalos disonantes,
disonancia + fuera de tonalidad + densidad…). El diseño y la medida no hablan el
mismo idioma, y expectation_engine edita sin saber cuánta tensión produce. Aquí
hay una definición compartida con cuatro componentes, todos en 0-1 y absolutos
(comparables entre obras):
  tonal         distancia del acorde de cada pulso a la tónica global: pasos en
                el círculo de quintas de su fundamental + fracción de notas
                fuera de la escala (idea de Lerdahl, versión ligera).
  rugosidad     disonancia sensorial de las notas simultáneas (pesos por clase
                de intervalo: 2ª menor/7ª mayor/tritono altas, 3ªs/6ªs nulas).
  sorpresa      −log2 P de cada nota de la melodía bajo un modelo n-grama
                ONLINE (solo aprende de lo ya sonado: expectativa del oyente
                dentro de la pieza, sin corpus; estilo IDyOM de memoria corta).
  actividad     ataques por pulso × velocidad media.
  tensión       combinación lineal con pesos (por defecto 0.25/0.30/0.20/0.25).
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  measure  obra.mid [--weights w.json] [--json curvas.json]
  compare  obra.mid --target "0:0.2,8:0.9,16:0.3"  | --target-file objetivo.json
           → RMSE, correlación y compases que se desvían, con el componente a tocar
  fit      obra.mid --target "…" -o w.json        ajusta pesos (ridge ≥0) a tu curva
  selftest
Los objetivos son puntos «compás:valor» interpolados linealmente (compases desde 0)
o una lista JSON por compás (p. ej. la curva de tension_designer).
Salida: rc 0 ok · 1 error · 3 (compare) si RMSE > --max-rmse
"""
import argparse, json, math, sys
import numpy as np
from mu_core import read_notes, skyline, detect_key, detect_chord, bars_of, die, Note, write_notes
from melody_judge import NGram, ioi_cls

COMP = ["tonal", "rugosidad", "sorpresa", "actividad"]
DEF_W = {"tonal": 0.25, "rugosidad": 0.30, "sorpresa": 0.20, "actividad": 0.25}
IC_W = {0: 0.0, 1: 1.0, 2: 0.3, 3: 0.05, 4: 0.0, 5: 0.1, 6: 0.7}
MAJ = {0, 2, 4, 5, 7, 9, 11}; MIN = {0, 2, 3, 5, 7, 8, 10}

def fifths_dist(a, b):
    d = ((a - b) * 7) % 12; return min(d, 12 - d)

def roughness(notes, t0, t1, step=0.25):
    vals = []
    t = t0
    while t < t1 - 1e-9:
        snd = sorted({n.pitch for n in notes if n.on <= t + 1e-9 < n.off})
        if len(snd) >= 2:
            ps = [(snd[i], snd[j]) for i in range(len(snd)) for j in range(i + 1, len(snd))]
            vals.append(np.mean([IC_W[min((b - a) % 12, 12 - (b - a) % 12)] for a, b in ps]))
        else: vals.append(0.0)
        t += step
    return float(np.mean(vals)) if vals else 0.0

def measure_notes(info, notes=None):
    notes = notes or info["notes"]; bb = info["bar_beats"]
    tonic, mode, conf = detect_key(notes); scale = {(tonic + i) % 12 for i in (MAJ if mode == "major" else MIN)}
    bars = bars_of(info, notes); nb = len(bars)
    mel = skyline(notes); lm = NGram(2, 0.75); seq_hist = []
    surp = [[] for _ in range(nb)]
    for i in range(1, len(mel)):                               # sorpresa ONLINE (prequential)
        tokn = f"{max(-12, min(12, mel[i].pitch - mel[i-1].pitch))}/{ioi_cls(max(0.01, mel[i].on - mel[i-1].on))}"
        if seq_hist:
            lm.vocab.add(tokn); b = -math.log2(lm.prob(seq_hist[-2:], tokn))
        else: b = 6.0
        bi = min(nb - 1, int(mel[i].on // bb)); surp[bi].append(b)
        for o in range(3):
            if len(seq_hist) - o >= 0 and len(seq_hist) >= o: lm.c[o][tuple(seq_hist[len(seq_hist) - o:])][tokn] += 1
        lm.vocab.add(tokn); seq_hist.append(tokn)
    out = {k: [] for k in COMP}
    for b in range(nb):
        t0, t1 = b * bb, (b + 1) * bb
        snd = [n for n in notes if n.on < t1 and n.off > t0]
        # tonal por pulso
        tv = []
        for beat in range(int(bb)):
            ns = [n for n in snd if n.on < t0 + beat + 1 and n.off > t0 + beat]
            if not ns: continue
            c = detect_chord(ns); out_frac = np.mean([n.pitch % 12 not in scale for n in ns])
            tv.append((fifths_dist(c[0], tonic) / 6.0 if c else 0.0) * 0.6 + out_frac * 0.4 * 2)
        out["tonal"].append(float(min(1.0, np.mean(tv) if tv else 0.0)))
        out["rugosidad"].append(min(1.0, roughness(notes, t0, t1) * 1.6))
        out["sorpresa"].append(min(1.0, (np.mean(surp[b]) if surp[b] else 0.0) / 6.0))
        ons = [n for n in notes if t0 <= n.on < t1]
        out["actividad"].append(float(min(1.0, (len(ons) / bb / 4.0) * (np.mean([n.vel for n in ons]) / 100 if ons else 0))))
    return out, dict(key=(tonic, mode), conf=conf)

def combine(curves, w):
    W = np.array([w.get(k, 0) for k in COMP]); W = W / max(W.sum(), 1e-9)
    return (np.array([curves[k] for k in COMP]).T @ W).tolist()

def parse_target(spec, nbars, file=None):
    if file:
        v = json.load(open(file)); v = v["tension"] if isinstance(v, dict) else v
        return np.interp(np.linspace(0, 1, nbars), np.linspace(0, 1, len(v)), v)
    pts = sorted((float(a), float(b)) for a, b in (p.split(":") for p in spec.split(",")))
    return np.interp(np.arange(nbars), [p[0] for p in pts], [p[1] for p in pts])

def load_w(path): return json.load(open(path))["weights"] if path else DEF_W

def spark(v):
    ch = "▁▂▃▄▅▆▇█"; v = np.asarray(v); return "".join(ch[int(min(7, max(0, x * 7.999)))] for x in v)

def cmd_measure(a):
    info = read_notes(a.midi); cur, meta = measure_notes(info); w = load_w(a.weights); cur["tension"] = combine(cur, w)
    print(f"compases {len(cur['tension'])} · tonalidad {meta['key'][0]}/{meta['key'][1]} (conf {meta['conf']:.2f})")
    for k in COMP + ["tension"]: print(f"{k:<10} {spark(cur[k])}  media {np.mean(cur[k]):.2f}")
    if a.json: json.dump(dict(curves=cur, weights=w, bar_beats=info["bar_beats"]), open(a.json, "w"), indent=1)
    return 0

def cmd_compare(a):
    info = read_notes(a.midi); cur, _ = measure_notes(info); w = load_w(a.weights); m = np.array(combine(cur, w))
    t = parse_target(a.target, len(m), a.target_file)
    rmse = float(np.sqrt(np.mean((m - t) ** 2))); r = float(np.corrcoef(m, t)[0, 1]) if m.std() > 0 and t.std() > 0 else 0.0
    print(f"objetivo  {spark(t)}\nmedido    {spark(m)}\nRMSE {rmse:.3f} · correlación {r:.2f}")
    W = np.array([w.get(k, 0) for k in COMP]); W = W / W.sum()
    for b in np.argsort(-np.abs(m - t))[:a.top]:
        d = m[b] - t[b]
        if abs(d) < 0.15: continue
        contrib = {k: W[i] * cur[k][b] for i, k in enumerate(COMP)}
        key = max(contrib, key=contrib.get) if d > 0 else min(contrib, key=contrib.get)
        print(f"  compás {b:>3}: medido {m[b]:.2f} vs objetivo {t[b]:.2f} → {'BAJAR' if d > 0 else 'SUBIR'} «{key}» (ahora {cur[key][b]:.2f})")
    return 3 if rmse > a.max_rmse else 0

def cmd_fit(a):
    info = read_notes(a.midi); cur, _ = measure_notes(info); X = np.array([cur[k] for k in COMP]).T
    y = parse_target(a.target, len(X), a.target_file); lam = 0.05
    w = np.linalg.solve(X.T @ X + lam * np.eye(4), X.T @ y); w = np.clip(w, 0, None)
    for _ in range(50):   # no-negatividad por proyección
        w = np.clip(w - 0.5 * (X.T @ (X @ w - y) + lam * w) / len(X), 0, None)
    w = w / max(w.sum(), 1e-9); pred = X @ w
    r = float(np.corrcoef(pred, y)[0, 1]) if pred.std() > 0 and y.std() > 0 else 0.0
    json.dump(dict(weights=dict(zip(COMP, map(float, w))), fit_corr=r), open(a.output, "w"), indent=1)
    print("pesos:", {k: round(float(v), 2) for k, v in zip(COMP, w)}, f"· correlación {r:.2f} → {a.output}"); return 0

def selftest():
    import tempfile, os
    tmp = tempfile.mkdtemp(); ns = []
    for b in range(8):                      # compases 0-3: calma; 4-7: denso, disonante, cromático
        t = b * 4
        if b < 4:
            for p in ([48, 55, 64], [53, 60, 65], [48, 55, 64], [55, 62, 67])[b]: ns.append(Note(t, 4, p, 60))
            ns += [Note(t, 2, 72, 60), Note(t + 2, 2, 71 if b % 2 else 72, 60)]
        else:
            for k in range(8):
                x = 48 + (k * 3 + b) % 12
                ns += [Note(t + k * 0.5, 0.5, x, 100), Note(t + k * 0.5, 0.5, x + 1, 100), Note(t + k * 0.5, 0.5, x + 6 + b % 3, 100)]
    p = os.path.join(tmp, "t.mid"); write_notes(p, [ns]); info = read_notes(p)
    cur, _ = measure_notes(info); T = combine(cur, DEF_W)
    ok1 = np.mean(T[4:]) > np.mean(T[:4]) + 0.2
    print("tensión medida:", spark(T), " calma/denso:", round(float(np.mean(T[:4])), 2), round(float(np.mean(T[4:])), 2), "OK" if ok1 else "FALLO")
    tgt = np.interp(np.arange(8), [0, 3, 4, 7], [0.1, 0.15, 0.7, 0.95])
    r = float(np.corrcoef(T, tgt)[0, 1]); ok2 = r > 0.8; print(f"correlación con rampa objetivo: {r:.2f}", "OK" if ok2 else "FALLO")
    # fit: objetivo generado solo con rugosidad → el peso de rugosidad debe ser el mayor
    class A: pass
    f = A(); f.midi, f.target, f.target_file, f.output = p, ",".join(f"{i}:{v:.4f}" for i, v in enumerate(cur["rugosidad"])), None, os.path.join(tmp, "w.json")
    cmd_fit(f); w = json.load(open(f.output))["weights"]; ok3 = max(w, key=w.get) == "rugosidad"
    print("SELFTEST", "OK" if ok1 and ok2 and ok3 else "FALLO"); return 0 if ok1 and ok2 and ok3 else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Modelo único de tensión por compás")
    sp = ap.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("measure"); m.add_argument("midi"); m.add_argument("--weights"); m.add_argument("--json")
    for nm in ("compare", "fit"):
        c = sp.add_parser(nm); c.add_argument("midi"); c.add_argument("--target"); c.add_argument("--target-file")
        c.add_argument("--weights")
        if nm == "compare": c.add_argument("--top", type=int, default=6); c.add_argument("--max-rmse", type=float, default=0.25)
        else: c.add_argument("-o", "--output", required=True)
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    if a.cmd in ("compare", "fit") and not (a.target or a.target_file): die("falta --target o --target-file")
    return dict(measure=cmd_measure, compare=cmd_compare, fit=cmd_fit).get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    sys.exit(main())
