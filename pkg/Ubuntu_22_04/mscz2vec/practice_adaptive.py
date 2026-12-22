#!/usr/bin/env python3
"""
practice_adaptive.py — Practice Adaptive: dificultad APRENDIDA, fragmentación
por frases/armonía, plan con repetición espaciada y entrenamiento de oído
adaptativo (versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
practice_tutor.py suma 5 factores con pesos fijos (que nadie ha contrastado con
datos), da UN número y su plan es «los 3 compases más duros ×4», igual cada día;
ear_trainer.py genera dictados aleatorios sin saber qué nivel tienes. Aquí:
 (a) DIFICULTAD APRENDIDA — regresión ORDINAL (logit acumulado: P(g ≤ k) =
     σ(θ_k − w·x), descenso de gradiente Adam en numpy) sobre 8 rasgos: los 5
     factores de practice_tutor (se importa grade_piece), el COSTE de digitación
     óptima por nota (fingering_dp), densidad de notas y extensión total.
     `grade` devuelve la DISTRIBUCIÓN sobre los grados 1-8, no un número.
 (b) FRAGMENTACIÓN — chunks por silencios, cambios de acorde (mu_core.detect_chord)
     y saltos de dificultad por compás (que incluye el coste de digitación);
     cada chunk lleva su dificultad (0-1).
 (c) PLAN ADAPTATIVO — estado por chunk tipo FSRS simplificado (estabilidad S en
     días, dificultad D, recuperabilidad R = exp(−Δt/S)) + rampa de tempo
     (sube 10 % si acierta ≥ 90 %, baja si < 60 %). `log` anota resultados,
     `plan` decide qué chunks, a qué tempo y cuántas repeticiones; `simulate`
     compara con «repetir siempre los N chunks más duros» con un estudiante sintético.
 (d) OÍDO ADAPTATIVO — IRT 1PL (σ(θ − b)): elige el ítem con P(acierto) ≈ 0,75,
     re-estima θ (MAP, Newton) y ajusta la dificultad del ítem (Elo suave) tras cada respuesta, y
     mantiene la matriz de confusión; genera el MIDI del ítem.
Modos de uso
  train    (--data datos.csv|json | --synthetic N) -o modelo.json
  grade    obra.mid [--model modelo.json]
  chunks   obra.mid [--max-bars 4]
  log      historial.json --chunk c3 --ok 7 --err 3 [--tempo 0.7] [--day N]
  plan     obra.mid --history historial.json [--minutes 20] [--day N]
  simulate [--students 40] [--days 60] [--minutes 12]
  ear      [--state e.json] [--items 20] [--simulate THETA] [--out item.mid]
  selftest
LIMITACIONES HONESTAS
  · Sin datos reales de grados, `train --synthetic` entrena con un corpus
    SINTÉTICO (piezas generadas con parámetros ligados al grado + ruido): el
    modelo aprende la relación rasgos→grado de ESE generador, no la dificultad
    pedagógica real. Para uso real pasa un CSV «ruta_midi,grado».
  · El simulador de estudiante es un modelo propio (aprendizaje con ganancia
    máxima en dificultad «justa» + olvido): la ventaja de la política
    adaptativa que mide depende de esos supuestos; no es un ensayo con personas.
  · Los parámetros FSRS y Elo son fijos y razonables, no ajustados a datos.
Dependencias: numpy, mido; practice_tutor/fingering_dp/mu_core (con respaldo).
"""
import argparse, csv, datetime, json, math, os, random, sys, tempfile
import numpy as np
from mu_core import read_notes, write_notes, Note, detect_chord, chord_name, bars_of, die

try:
    from practice_tutor import grade_piece as _grade_piece
except Exception:
    _grade_piece = None
try:
    import fingering_dp as _fd
except Exception:
    _fd = None

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MODEL = os.path.join(HERE, "practice_adaptive_model.json")
FEATS = ["velocidad", "extensión", "polifonía", "saltos", "independencia", "coste_digitación", "densidad", "extensión_total"]
K_GRADES = 8
def sig(x): return 1.0 / (1.0 + np.exp(-x))

# ═════════════════════ rasgos de una pieza ═════════════════════
def _split(info):
    if _fd is not None: return _fd.split_hands(info)
    ns = info["notes"]; return [n for n in ns if n.pitch >= 60], [n for n in ns if n.pitch < 60]

def fingering_costs(info):
    """-> (coste medio por ataque, lista [(tiempo_pulsos, coste)]) con el DP de fingering_dp; respaldo: |intervalo|/6."""
    out = []
    R, L = _split(info)
    for hand, ns in (("right", R), ("left", L)):
        if not ns: continue
        if _fd is not None:
            gs = _fd.groups_of(ns, hand); ch, _ = _fd.solve_hand(gs, hand, _fd.W0); W = _fd.wvec(_fd.W0)
            P = [[n.pitch for n in g[1]] for g in gs]
            for i, (t, _) in enumerate(gs):
                c = float(W @ _fd.state_feats(P[i], ch[i]))
                if i: c += float(W @ _fd.trans_feats(P[i - 1], ch[i - 1], P[i], ch[i], hand))
                out.append((t, c))
        else:
            ss = sorted(ns, key=lambda n: n.on)
            out += [(b.on, abs(b.pitch - a.pitch) / 6.0) for a, b in zip(ss, ss[1:])]
    return (float(np.mean([c for _, c in out])) if out else 0.0), out

def _factors_fallback(info):
    R, L = _split(info); bb = info["bar_beats"]; bpm = info["bpm"]
    def hm(ns):
        if not ns: return 0, 0, 0, 0
        by = {}
        for n in ns: by.setdefault(round(n.on, 3), []).append(n)
        ts = sorted(by); peak = max(sum(1 for t in ts if t0 <= t < t0 + 2 * bpm / 60) for t0 in ts) / 2.0 * bpm / 60 * 0 + max(
            sum(1 for t in ts if t0 <= t < t0 + 2 * bpm / 60) for t0 in ts) / 2.0
        span = max((max(n.pitch for n in v) - min(n.pitch for n in v)) for v in by.values())
        poly = max(len(v) for v in by.values()); top = [max(n.pitch for n in by[t]) for t in ts]
        return peak, span, poly, sum(1 for a, b in zip(top, top[1:]) if abs(b - a) > 9)
    a, b = hm(R), hm(L); nb = max(1, math.ceil(max(n.off for n in info["notes"]) / bb))
    sr = {round(n.on * 4) for n in R}; sl = {round(n.on * 4) for n in L}
    ind = 1 - len(sr & sl) / max(1, len(sr | sl)) if sr and sl else 0.0
    return dict(velocidad=min(1, max(a[0], b[0]) / 12), extensión=min(1, max(a[1], b[1]) / 14), polifonía=min(1, (max(a[2], b[2]) - 1) / 4),
                saltos=min(1, (a[3] + b[3]) / nb / 2), independencia=min(1, ind / 0.7))

def piece_features(path):
    """-> (vector de 8 rasgos, dict diagnóstico)"""
    info = read_notes(path); ns = info["notes"]
    if not ns: raise ValueError("MIDI sin notas")
    gp = None
    if _grade_piece is not None:
        try: gp = _grade_piece(path)
        except Exception: gp = None
    fac = gp["factors"] if gp else _factors_fallback(info)
    fc, _ = fingering_costs(info)
    dur = max(n.off for n in ns) - min(n.on for n in ns)
    dens = len(ns) / max(dur, 1e-6) * info["bpm"] / 60.0 / 8.0          # notas/s normalizadas
    ext = (max(n.pitch for n in ns) - min(n.pitch for n in ns)) / 72.0
    x = np.array([fac["velocidad"], fac["extensión"], fac["polifonía"], fac["saltos"], fac["independencia"], fc, dens, ext])
    return x, dict(tutor_grade=(gp or {}).get("grade"), bpm=info["bpm"], n_notes=len(ns))

# ═════════════════════ corpus sintético ═════════════════════
def synth_piece(g, rng, path, bars=8, rests=False):
    """Pieza de piano de 2 manos cuyos parámetros (tempo, densidad, acordes, saltos, independencia) crecen con el grado g (1-8) + ruido."""
    j = lambda: float(np.clip(g + rng.normal(0, 0.9), 1, 8))
    gt, gd, gc, gl, gi = j(), j(), j(), j(), j()
    bpm = 52 + 11 * gt; p4 = float(np.clip((gd - 4.5) / 3.5, 0, 1)); R, L = [], []; p = 72
    pc = float(np.clip((gc - 2) / 6, 0, 1)); pl = (gl - 1) / 10.0
    for bar in range(bars):
        if rests and bar % 4 == 3: continue
        for beat in range(4):
            t0 = bar * 4.0 + beat
            n = 1 if gd < 2.5 else (4 if rng.random() < p4 else 2)
            for k in range(n):
                if rng.random() < pl: p += rng.choice([-1, 1]) * int(rng.integers(5, 6 + int(gl * 1.5)))
                else: p += rng.choice([-2, -1, 1, 2])
                p = int(np.clip(p, 60, 91)); t = t0 + k / n; dur = 0.9 / n; R.append(Note(t, dur, p, 80))
                if k == 0:
                    for iv in (rng.choice([3, 4, 7, 9, 12]), rng.choice([5, 8, 12, 16])):
                        if rng.random() < pc * (0.9 if iv < 8 else 0.6): R.append(Note(t, dur, max(48, p - int(iv)), 70))
            ld = 0.0 if gi < 3 else (0.5 if gi >= 5 else 0.0)
            if gi < 3 and beat % 2 == 0: L.append(Note(t0, 1.9, 40 + 7 * (bar % 2), 70))
            elif gi >= 3:
                for sub in range(2 if gi >= 5 else 1):
                    tl = t0 + (0.5 * sub + (0.25 if gi >= 6.5 and sub else 0.0)) + (0.0)
                    root = 36 + 7 * ((bar + beat) % 3)
                    L.append(Note(tl, 0.4 if gi >= 5 else 0.9, root + (12 if sub else 0), 65))
                    if gi >= 4 and rng.random() < pc: L.append(Note(tl, 0.4 if gi >= 5 else 0.9, root + 7, 60))
    write_notes(path, [R, L], bpm=float(bpm), names=["MD", "MI"])

def make_corpus(n, seed, outdir):
    rng = np.random.default_rng(seed); rows = []
    for i in range(n):
        g = 1 + i % K_GRADES; f = os.path.join(outdir, f"s{i:04d}.mid"); synth_piece(g, rng, f); rows.append((f, g))
    return rows

# ═════════════════════ regresión ordinal ═════════════════════
class OrdinalModel:
    def __init__(s, nf=len(FEATS), K=K_GRADES):
        s.K, s.w, s.mu, s.sd = K, np.zeros(nf), np.zeros(nf), np.ones(nf)
        s.th = np.linspace(-2.5, 2.5, K - 1)
    def score(s, X): return ((X - s.mu) / s.sd) @ s.w
    def probs(s, X):
        X = np.atleast_2d(X); sc = s.score(X)
        cum = np.hstack([np.zeros((len(X), 1)), sig(s.th[None, :] - sc[:, None]), np.ones((len(X), 1))])
        return np.clip(np.diff(cum, axis=1), 1e-12, 1)
    def fit(s, X, y, epochs=1500, lr=0.05, l2=1e-3):
        s.mu, s.sd = X.mean(0), X.std(0) + 1e-9; Z = (X - s.mu) / s.sd; y = np.asarray(y) - 1
        params = np.concatenate([s.w, s.th]); m = np.zeros_like(params); v = np.zeros_like(params); nf = Z.shape[1]
        for ep in range(1, epochs + 1):
            w, th = params[:nf], params[nf:]; sc = Z @ w
            Fa = np.hstack([np.zeros((len(Z), 1)), sig(th[None, :] - sc[:, None]), np.ones((len(Z), 1))])
            p = np.clip(Fa[np.arange(len(y)), y + 1] - Fa[np.arange(len(y)), y], 1e-12, 1)
            f = Fa * (1 - Fa)                                           # σ'(·); en los extremos 0
            fc, fp = f[np.arange(len(y)), y + 1], f[np.arange(len(y)), y]
            dsc = (fc - fp) / p
            gw = Z.T @ dsc / len(y) + l2 * w; gth = np.zeros(len(th))
            for k in range(len(th)):                                    # ∂ℓ/∂θ_k, θ_k es el tope de la clase k
                gth[k] = (-(fc[y == k] / p[y == k]).sum() + (fp[y == k + 1] / p[y == k + 1]).sum()) / len(y)
            g = np.concatenate([gw, gth]); m = 0.9 * m + 0.1 * g; v = 0.999 * v + 0.001 * g * g
            params = params - lr * (m / (1 - 0.9 ** ep)) / (np.sqrt(v / (1 - 0.999 ** ep)) + 1e-8)
            params[nf:] = np.maximum.accumulate(params[nf:] + 0) ; params[nf:] = np.maximum(params[nf:], params[nf] + np.arange(len(th)) * 0.05) if False else params[nf:]
            t = params[nf:]
            for k in range(1, len(t)):
                if t[k] < t[k - 1] + 0.02: t[k] = t[k - 1] + 0.02
        s.w, s.th = params[:nf], params[nf:]
        return s
    def nll(s, X, y): return float(-np.mean(np.log(s.probs(X)[np.arange(len(y)), np.asarray(y) - 1])))
    def save(s, path, synthetic, meta=None):
        json.dump(dict(w=s.w.tolist(), th=s.th.tolist(), mu=s.mu.tolist(), sd=s.sd.tolist(), feats=FEATS, synthetic=synthetic, meta=meta or {}), open(path, "w"), indent=1)
    @staticmethod
    def load(path):
        d = json.load(open(path)); m = OrdinalModel(); m.w, m.th, m.mu, m.sd = (np.array(d[k]) for k in ("w", "th", "mu", "sd")); m.synthetic = d.get("synthetic", False); return m

def load_data(path):
    rows = []
    if path.endswith(".json"):
        for r in json.load(open(path)): rows.append((r["midi"], int(r["grade"] if "grade" in r else r["grado"])))
    else:
        for r in csv.reader(open(path)):
            if r and r[0] != "midi" and not r[0].startswith("#"): rows.append((r[0], int(r[1])))
    base = os.path.dirname(os.path.abspath(path))
    return [(f if os.path.isabs(f) else os.path.join(base, f), g) for f, g in rows]

def cmd_train(a):
    if a.data: rows = load_data(a.data); synthetic = False
    else:
        n = a.synthetic or 320; rows = make_corpus(n, a.seed, tempfile.mkdtemp()); synthetic = True
        print(f"AVISO: corpus SINTÉTICO de {n} piezas generadas (grado→parámetros + ruido); no es dificultad pedagógica real.")
    X = np.array([piece_features(f)[0] for f, _ in rows]); y = np.array([g for _, g in rows])
    idx = np.random.default_rng(a.seed).permutation(len(y)); nt = int(0.7 * len(y)); tr, te = idx[:nt], idx[nt:]
    m = OrdinalModel().fit(X[tr], y[tr]); pr = m.probs(X[te]); pred = pr.argmax(1) + 1
    print(f"entrenado con {len(tr)}, prueba {len(te)}: exacto {np.mean(pred == y[te]):.3f} · ±1 grado {np.mean(abs(pred - y[te]) <= 1):.3f} · MAE {np.mean(abs(pred - y[te])):.2f}")
    m.fit(X, y); m.save(a.out or DEFAULT_MODEL, synthetic, dict(n=len(y))); print("→", a.out or DEFAULT_MODEL)

def cmd_grade(a):
    mp = a.model or DEFAULT_MODEL
    if not os.path.exists(mp): die(f"no hay modelo ({mp}); ejecuta `train --synthetic 320` o `train --data datos.csv`")
    m = OrdinalModel.load(mp); x, dg = piece_features(a.midi); p = m.probs(x)[0]
    print(f"{a.midi}" + ("   [modelo entrenado con corpus SINTÉTICO]" if m.synthetic else ""))
    for g in range(K_GRADES): print(f" grado {g + 1}: {p[g]:5.1%} " + "█" * int(round(p[g] * 40)))
    e = float((p * np.arange(1, K_GRADES + 1)).sum()); print(f" esperado {e:.2f} · moda {int(p.argmax()) + 1} · P(±1 de la moda) {p[max(0, p.argmax() - 1): p.argmax() + 2].sum():.0%}"
                                                           + (f" · practice_tutor: {dg['tutor_grade']}" if dg["tutor_grade"] else ""))

# ═════════════════════ fragmentación ═════════════════════
def bar_difficulty(info):
    """Dificultad por compás (0-1): densidad, extensión, saltos, polifonía y coste de digitación."""
    bb, bpm = info["bar_beats"], info["bpm"]; bars = bars_of(info); _, fcs = fingering_costs(info); nb = len(bars)
    fc = np.zeros(nb); fn = np.zeros(nb)
    for t, c in fcs:
        b = min(nb - 1, int(t // bb)); fc[b] += c; fn[b] += 1
    out = np.zeros(nb)
    for b, ns in enumerate(bars):
        if not ns: continue
        nps = len({round(n.on, 3) for n in ns}) / (bb * 60 / bpm); poly = max(len([m for m in ns if abs(m.on - n.on) < 1e-3]) for n in ns)
        top = [max(m.pitch for m in ns if abs(m.on - t) < 1e-3) for t in sorted({round(n.on, 3) for n in ns})]
        leaps = sum(1 for x, y in zip(top, top[1:]) if abs(y - x) > 7)
        span = max(max(m.pitch for m in ns if abs(m.on - n.on) < 1e-3) - min(m.pitch for m in ns if abs(m.on - n.on) < 1e-3) for n in ns)
        out[b] = (0.3 * min(1, nps / 10) + 0.15 * min(1, span / 14) + 0.15 * min(1, leaps / 4) + 0.1 * min(1, (poly - 1) / 4)
                  + 0.3 * min(1, fc[b] / max(fn[b], 1) / 1.5))
    return out

def make_chunks(info, max_bars=4, min_bars=1, jump=0.18):
    """Chunks = grupos de compases cortados en silencios, cambios de acorde y saltos de dificultad."""
    bb = info["bar_beats"]; bars = bars_of(info); nb = len(bars); bd = bar_difficulty(info)
    ch = [detect_chord(b) if b else None for b in bars]; cuts = {}
    for b in range(1, nb):
        why = []
        prev = bars[b - 1]; last_off = max((n.off for n in prev), default=0.0)
        first_on = min((n.on for n in bars[b]), default=1e9)
        if not bars[b] or not prev or (first_on - last_off) >= 1.0 or max((n.off for n in prev), default=0) < b * bb - 1.0: why.append("silencio")
        if ch[b] is not None and ch[b - 1] is not None and ch[b][0] != ch[b - 1][0]: why.append("acorde")
        if abs(bd[b] - bd[b - 1]) >= jump: why.append("dificultad")
        if why: cuts[b] = why
    chunks = []; s = 0
    def close(s, e, why):
        chunks.append(dict(id=f"c{len(chunks) + 1}", bar_from=s + 1, bar_to=e, bars=e - s, why=why))
    b = 1; cur = 0
    while b <= nb:
        n_in = b - cur
        force = n_in >= max_bars
        if b == nb: close(cur, nb, cuts.get(cur, ["inicio"])); break
        if (b in cuts and n_in >= min_bars and (n_in >= 2 or "silencio" in cuts[b])) or force:
            close(cur, b, cuts.get(cur, ["inicio"])); cur = b
            if force and b not in cuts: cuts[b] = ["longitud"]
        b += 1
    # compases vacíos (silencio puro) no son material de estudio: se pegan al chunk anterior
    nonempty = [i for i, b in enumerate(bars) if b]
    for c in list(chunks):
        if not any(c["bar_from"] - 1 <= i < c["bar_to"] for i in nonempty) and chunks.index(c) > 0:
            p = chunks[chunks.index(c) - 1]; p["bar_to"] = c["bar_to"]; p["bars"] = p["bar_to"] - p["bar_from"] + 1; chunks.remove(c)
    merged = []
    for c in chunks:
        if merged and c["bars"] < 2 and "silencio" not in c["why"] and merged[-1]["bars"] + c["bars"] <= max_bars:
            merged[-1]["bar_to"] = c["bar_to"]; merged[-1]["bars"] += c["bars"]
        else: merged.append(c)
    for i, c in enumerate(merged):
        c["id"] = f"c{i + 1}"; seg = bd[c["bar_from"] - 1:c["bar_to"]]
        c["difficulty"] = float(0.6 * seg.mean() + 0.4 * seg.max()); c["secs_at_tempo"] = c["bars"] * bb * 60 / info["bpm"]
    return merged

def cmd_chunks(a):
    info = read_notes(a.midi); cs = make_chunks(info, a.max_bars)
    for c in cs: print(f" {c['id']:<4} compases {c['bar_from']:>3}-{c['bar_to']:<3} dificultad {c['difficulty']:.2f} {'▮' * int(c['difficulty'] * 20):<20} corte por: {', '.join(c['why'])}")

# ═════════════════════ memoria / planificación ═════════════════════
S_MASTER = 6.0
def new_state(diff): return dict(S=0.5, D=float(1 + 9 * diff), last=None, reps=0, tempo=0.6, q=0.0, ok=0, err=0)
def recall(st, day): return 0.0 if st["last"] is None else math.exp(-max(0.0, day - st["last"]) / st["S"])

def fsrs_update(st, ok, err, tempo, day):
    """FSRS simplificado: q = acierto suavizado; S crece más cuanto más olvidado estaba (menor R) y cuanto más fácil (D bajo)."""
    q = (ok + 0.5) / (ok + err + 1.0); R = recall(st, day); S = st["S"]
    if st["last"] is None: S = 0.6 + 1.5 * q
    elif q >= 0.8: S = S * (1 + 1.8 * (11 - st["D"]) / 10 * S ** -0.2 * (math.exp(1.2 * (1 - R)) - 1)) + 0.3 * q
    elif q >= 0.5: S = S * 1.05 + 0.2
    else: S = max(0.3, S * 0.4)
    st["D"] = float(np.clip(st["D"] + 2 * (0.7 - q), 1, 10)); st["S"] = S
    if q >= 0.9: st["tempo"] = min(1.0, st["tempo"] + 0.1)
    elif q < 0.6: st["tempo"] = max(0.5, st["tempo"] - 0.1)
    st["last"], st["reps"], st["q"] = day, st["reps"] + ok + err, q
    st["ok"] += ok; st["err"] += err
    return st

def mastered(st, day): return st["S"] >= S_MASTER and st["tempo"] >= 1.0 - 1e-9 and st["q"] >= 0.9

def rep_seconds(chunk, bpm, tempo, overhead=8.0): return chunk["secs_at_tempo"] * (bpm / 60.0 and 1.0) / max(tempo, 0.3) + overhead

def plan_day(chunks, states, day, minutes, bpm, max_new=2):
    """Elige chunks, tempo (rampa) y repeticiones para el presupuesto. -> lista de dict."""
    budget = minutes * 60.0; items = []; new_left = max_new
    for c in chunks:
        st = states[c["id"]]
        if st["last"] is None: u = 0.6 + c["difficulty"]; new = True
        else:
            R = recall(st, day)
            if mastered(st, day) and R > 0.85: continue
            u = (1 - R) * (0.6 + st["D"] / 10); new = False
            if u < 0.05: continue
        items.append((u, new, c))
    items.sort(key=lambda t: -t[0]); plan = []
    for u, new, c in items:
        st = states[c["id"]]
        if new:
            if new_left <= 0: continue
            new_left -= 1
        R = recall(st, day); reps = int(np.clip(round(2 + 4 * (1 - R) + st["D"] / 5), 2, 8))
        t_end = min(1.0, st["tempo"] + (0.1 if st["q"] >= 0.9 else 0.0)); t0 = max(0.5, t_end - 0.2)
        ramp = [float(x) for x in np.linspace(t0, t_end, reps)]
        cost = sum(rep_seconds(c, bpm, t) for t in ramp)
        if cost > budget:
            if plan: continue
            reps = max(1, int(budget // rep_seconds(c, bpm, t_end))); ramp = ramp[-reps:]; cost = sum(rep_seconds(c, bpm, t) for t in ramp)
        budget -= cost; plan.append(dict(chunk=c["id"], bars=(c["bar_from"], c["bar_to"]), reps=reps, ramp=ramp, R=R, D=st["D"], tempo=t_end, seconds=cost, new=new))
        if budget < 20: break
    while plan and budget > 60:            # presupuesto sobrante → más repeticiones al chunk más lejos de dominado (tempo bajo, S baja)
        cand = [p for p in plan if p["reps"] < 16]
        if not cand: break
        p = min(cand, key=lambda p: (p["tempo"], states[p["chunk"]]["S"])); c = next(c for c in chunks if c["id"] == p["chunk"])
        t = p["ramp"][-1]; sec = rep_seconds(c, bpm, t)
        if sec > budget: break
        p["ramp"].append(t); p["reps"] += 1; p["seconds"] += sec; budget -= sec
    return plan

def load_hist(path):
    return json.load(open(path)) if os.path.exists(path) else None

def today(): return datetime.date.today().toordinal()

def cmd_log(a):
    h = load_hist(a.history)
    if h is None: die("historial inexistente: crea uno con `plan obra.mid --history h.json`")
    if a.chunk not in h["states"]: die(f"chunk desconocido: {a.chunk} (hay {', '.join(h['states'])})")
    day = a.day if a.day is not None else today()
    st = fsrs_update(h["states"][a.chunk], a.ok, a.err, a.tempo if a.tempo else h["states"][a.chunk]["tempo"], day)
    h.setdefault("log", []).append(dict(day=day, chunk=a.chunk, ok=a.ok, err=a.err, tempo=a.tempo))
    json.dump(h, open(a.history, "w"), indent=1)
    print(f"{a.chunk}: acierto {st['q']:.0%} · estabilidad S={st['S']:.1f} d · dificultad D={st['D']:.1f} · tempo objetivo {st['tempo']:.0%}"
          + (" · DOMINADO" if mastered(st, day) else ""))

def cmd_plan(a):
    info = read_notes(a.midi); h = load_hist(a.history)
    if h is None:
        cs = make_chunks(info); h = dict(midi=os.path.basename(a.midi), bpm=info["bpm"], chunks=cs, states={c["id"]: new_state(c["difficulty"]) for c in cs}, log=[])
        json.dump(h, open(a.history, "w"), indent=1); print(f"historial nuevo: {len(cs)} chunks → {a.history}")
    day = a.day if a.day is not None else today(); bpm = h["bpm"]
    pl = plan_day(h["chunks"], h["states"], day, a.minutes, bpm)
    tot = sum(p["seconds"] for p in pl) / 60
    print(f"SESIÓN (día {day}, {a.minutes:g} min, tempo de la obra {bpm:g} bpm) — {len(pl)} chunks, ≈{tot:.1f} min")
    for p in pl:
        print(f"  {p['chunk']:<4} compases {p['bars'][0]}-{p['bars'][1]}  {p['reps']}× tempo {p['ramp'][0]:.0%}→{p['ramp'][-1]:.0%} (≈{p['ramp'][0]*bpm:.0f}→{p['ramp'][-1]*bpm:.0f} bpm)"
              f"   {'NUEVO' if p['new'] else f'recuperabilidad {p['R']:.0%}'} · D={p['D']:.1f}")
    if not pl: print("  nada pendiente: todo dominado y fresco.")

# ═════════════════════ simulación de estudiante ═════════════════════
class Student:
    """Estudiante sintético (verdad oculta): destreza m por chunk, dificultad real d; p(acierto)=σ(7(m − d·τ + 0.3));
    aprende más en dificultad «justa» (4p(1−p)); olvida m·exp(−Δ/(2+40m²))."""
    def __init__(s, diffs, rng, eta):
        s.d = np.array(diffs); s.m = np.zeros(len(s.d)); s.rng, s.eta = rng, eta
    def rep(s, i, tau):
        p = float(sig(7 * (s.m[i] - s.d[i] * tau + 0.3))); ok = s.rng.random() < p
        eff = 0.25 + 0.75 * 4 * p * (1 - p)
        s.m[i] += s.eta * (1 - s.m[i]) * eff * (1.0 if ok else 0.6); return ok
    def night(s, days=1.0): s.m *= np.exp(-days / (2 + 40 * s.m ** 2))
    def all_mastered(s): return bool(np.all(s.m >= s.d + 0.05))

def run_policy(policy, diffs, chunks, bpm, seed, days, minutes, eta, fixed_tau=0.8, nhard=3):
    rng = np.random.default_rng(seed); stu = Student(diffs, rng, eta); states = {c["id"]: new_state(c["difficulty"]) for c in chunks}
    ids = [c["id"] for c in chunks]; hard = sorted(range(len(chunks)), key=lambda i: -chunks[i]["difficulty"])[:nhard]; spent = 0.0
    for day in range(days):
        if stu.all_mastered(): return day, spent
        budget = minutes * 60.0; log = {}
        if policy == "adaptive":
            for p in plan_day(chunks, states, day, minutes, bpm):
                i = ids.index(p["chunk"]); okc = sum(stu.rep(i, t) for t in p["ramp"]); log[p["chunk"]] = (okc, p["reps"] - okc, p["ramp"][-1]); spent += p["seconds"]
            for cid, (o, e, t) in log.items(): fsrs_update(states[cid], o, e, t, day)
        else:                                   # «los N más duros»: una pasada a todo el repertorio + bucles de los N duros hasta agotar el tiempo
            seq = list(range(len(chunks)))[:]; i = 0; extra = [h for h in hard]
            for k in seq:
                budget -= rep_seconds(chunks[k], bpm, fixed_tau); stu.rep(k, fixed_tau)
            while budget > 0 and extra:
                k = extra[i % len(extra)]; i += 1; budget -= rep_seconds(chunks[k], bpm, fixed_tau); stu.rep(k, fixed_tau)
            spent += minutes * 60.0
        stu.night()
    return (days if not stu.all_mastered() else days), spent

def sim_chunks(seed, grade=5, bars=12):
    rng = np.random.default_rng(seed); f = os.path.join(tempfile.mkdtemp(), "sim.mid"); synth_piece(grade, rng, f, bars=bars, rests=True)
    info = read_notes(f); cs = make_chunks(info); return cs, info["bpm"]

def simulate(students=40, days=60, minutes=12.0, verbose=True, seed=0):
    res = {"adaptive": [], "fijo 0.6": [], "fijo 0.8": []}; mins = {k: [] for k in res}
    for s in range(students):
        cs, bpm = sim_chunks(seed + s, grade=4 + s % 3); diffs = [0.25 + 0.6 * c["difficulty"] for c in cs]
        rs = np.random.default_rng(1000 + s); eta = float(rs.uniform(0.03, 0.07))
        for name, pol, tau in (("adaptive", "adaptive", 0), ("fijo 0.6", "fixed", 0.6), ("fijo 0.8", "fixed", 0.8)):
            d, sp = run_policy(pol, diffs, cs, bpm, seed + 77 * s, days, minutes, eta, fixed_tau=tau); res[name].append(d); mins[name].append(sp / 60)
    out = {}
    for k, v in res.items():
        v = np.array(v); out[k] = dict(mean=float(v.mean()), median=float(np.median(v)), done=float(np.mean(v < days)), min_total=float(np.mean(mins[k])))
    for base in ("fijo 0.6", "fijo 0.8"):
        a, b = np.array(res["adaptive"]), np.array(res[base]); out[base]["adaptive_wins"] = float(np.mean(a < b)); out[base]["ties"] = float(np.mean(a == b)); out[base]["losses"] = float(np.mean(a > b))
    if verbose:
        print(f"  {students} estudiantes, presupuesto {minutes:g} min/día, tope {days} días (los no dominados cuentan {days})")
        print("  política   | días hasta dominar todos (media / mediana) | % que domina | min. practicados (media) | adaptativa vs esta (días hasta dominar; empate = ambas sin dominar o iguales)")
        for k in out:
            o = out[k]; w = f"{o['adaptive_wins']:.0%} gana / {o['ties']:.0%} empata / {o['losses']:.0%} pierde" if "adaptive_wins" in o else "—"
            print(f"  {k:<10} | {o['mean']:6.1f} / {o['median']:5.1f}                          | {o['done']:5.0%}        | {o['min_total']:7.1f}                  | {w}")
    return out

# ═════════════════════ oído adaptativo ═════════════════════
IV_NAMES = {1: "2ª menor", 2: "2ª mayor", 3: "3ª menor", 4: "3ª mayor", 5: "4ª justa", 6: "tritono", 7: "5ª justa", 8: "6ª menor", 9: "6ª mayor",
            10: "7ª menor", 11: "7ª mayor", 12: "8ª justa"}
CH = {"mayor": (0, 4, 7), "menor": (0, 3, 7), "disminuido": (0, 3, 6), "aumentado": (0, 4, 8), "7ª dominante": (0, 4, 7, 10),
      "mayor 7": (0, 4, 7, 11), "menor 7": (0, 3, 7, 10), "semidism.": (0, 3, 6, 10)}
PRIOR_B = {("int", 12): -1.5, ("int", 7): -1.2, ("int", 5): -0.8, ("int", 4): -0.5, ("int", 3): -0.2, ("int", 9): 0.0, ("int", 2): 0.2,
           ("int", 10): 0.4, ("int", 1): 0.5, ("int", 8): 0.6, ("int", 11): 0.7, ("int", 6): 1.0,
           ("ch", "mayor"): -1.3, ("ch", "menor"): -1.0, ("ch", "disminuido"): 0.3, ("ch", "aumentado"): 0.6, ("ch", "7ª dominante"): 0.4,
           ("ch", "mayor 7"): 0.7, ("ch", "menor 7"): 0.9, ("ch", "semidism."): 1.4}
def ikey(k): return f"{k[0]}:{k[1]}"

class EarState:
    def __init__(s, d=None):
        d = d or {}; s.theta = d.get("theta", -0.5); s.n = d.get("n", 0)
        s.b = d.get("b") or {ikey(k): v for k, v in PRIOR_B.items()}; s.conf = d.get("conf", {}); s.hits = d.get("hits", 0); s.resp = d.get("resp", [])
    def dump(s): return dict(theta=s.theta, n=s.n, b=s.b, conf=s.conf, hits=s.hits, resp=s.resp)
    def p(s, key): return float(sig(s.theta - s.b[ikey(key)]))
    def choose(s, rng, target=0.75, last=None, eps=0.3):
        cand = sorted((k for k in PRIOR_B if k != last), key=lambda k: abs(s.p(k) - target + rng.normal(0, eps * 0.1)))
        return cand[int(rng.integers(0, min(3, len(cand))))]
    def update(s, key, answer_key, ok):
        p = s.p(key); s.b[ikey(key)] -= 0.03 * (float(ok) - p)          # Elo suave sobre la dificultad del ítem
        s.resp.append([ikey(key), int(ok)]); s.n += 1; s.hits += int(ok)
        th = s.theta                                                     # θ: MAP 1PL con prior N(0.5, 1.5²), 5 pasos de Newton
        for _ in range(5):
            ps = np.array([sig(th - s.b[k]) for k, _ in s.resp]); xs = np.array([x for _, x in s.resp])
            g = float((xs - ps).sum()) - (th - 0.5) / 2.25; h = -float((ps * (1 - ps)).sum()) - 1 / 2.25; th -= g / h
        s.theta = float(np.clip(th, -4, 4))
        t = s.conf.setdefault(ikey(key), {}); t[ikey(answer_key)] = t.get(ikey(answer_key), 0) + 1

def item_midi(key, path, rng, bpm=80):
    root = 60 + int(rng.integers(-5, 6)); q = 1.0
    if key[0] == "int": ns = [Note(0, q, root, 80), Note(q, q, root + key[1], 80)]
    else:
        iv = CH[key[1]]; ns = [Note(k * 0.5, 0.5, root + x, 78) for k, x in enumerate(iv)] + [Note(len(iv) * 0.5, 2.0, root + x, 70) for x in iv]
    write_notes(path, [ns], bpm=bpm); return path

def label(key): return IV_NAMES[key[1]] if key[0] == "int" else key[1]

def sim_answer(key, theta, b_true, rng):
    """Usuario sintético: acierta con σ(θ−b_true); si falla elige una respuesta cercana (±1-2 semitonos / calidad de acorde parecida)."""
    ok = rng.random() < sig(theta - b_true[ikey(key)])
    if ok: return key, True
    if key[0] == "int":
        opts = [(("int", key[1] + d), w) for d, w in ((-1, 3), (1, 3), (-2, 1), (2, 1)) if 1 <= key[1] + d <= 12]
    else:
        near = {"mayor": ["menor", "7ª dominante"], "menor": ["mayor", "menor 7"], "disminuido": ["semidism.", "menor"], "aumentado": ["mayor", "mayor 7"],
                "7ª dominante": ["mayor", "mayor 7"], "mayor 7": ["7ª dominante", "mayor"], "menor 7": ["menor", "semidism."], "semidism.": ["disminuido", "menor 7"]}
        opts = [(("ch", c), 3 if i == 0 else 1) for i, c in enumerate(near[key[1]])]
    w = np.array([o[1] for o in opts], float); return opts[int(rng.choice(len(opts), p=w / w.sum()))][0], False

def ear_session(n_items, theta_true, seed, adaptive=True, prior_noise=0.5, target=0.75):
    rng = np.random.default_rng(seed); st = EarState(); b_true = {ikey(k): v + rng.normal(0, prior_noise) for k, v in PRIOR_B.items()}
    last = None; hist = []; keys = list(PRIOR_B)
    for _ in range(n_items):
        key = st.choose(rng, target=target, last=last) if adaptive else keys[int(rng.integers(len(keys)))]
        ans, ok = sim_answer(key, theta_true, b_true, rng); st.update(key, ans, ok); hist.append((st.p(key), ok)); last = key
    return st, hist

def cmd_ear(a):
    rng = np.random.default_rng(a.seed); st = EarState(json.load(open(a.state)) if a.state and os.path.exists(a.state) else None)
    if a.simulate is not None:
        st, hist = ear_session(a.items, a.simulate, a.seed); print(f"usuario sintético θ={a.simulate:+.2f}: θ̂ tras {a.items} ítems = {st.theta:+.2f}, aciertos {st.hits}/{st.n}")
    else:
        last = None; out = a.out or "ear_item.mid"
        for i in range(a.items):
            key = st.choose(rng, last=last); item_midi(key, out, rng); menu = [k for k in PRIOR_B if k[0] == key[0]]
            print(f"\nítem {i + 1}: toca {out}  ({'intervalo' if key[0] == 'int' else 'acorde'}; P(acierto)≈{st.p(key):.0%})")
            print("  " + " · ".join(f"{j + 1}={label(k)}" for j, k in enumerate(menu)))
            r = input("  respuesta (nº, 'q' salir): ").strip()
            if r.lower() == "q": break
            try: ans = menu[int(r) - 1]
            except Exception: print("  no válido, ítem anulado"); continue
            ok = ans == key; st.update(key, ans, ok); last = key; print("  ✓ correcto" if ok else f"  ✗ era {label(key)}")
        print(f"\nnivel estimado θ={st.theta:+.2f} ({st.hits}/{st.n})")
    errs = sorted(((v, ik, ak) for ik, row in st.conf.items() for ak, v in row.items() if ak != ik), reverse=True)[:5]
    if errs: print("confusiones más frecuentes:", ", ".join(f"{label(tuple(ik.split(':')[:1]) + (int(ik.split(':')[1]) if ik.startswith('int') else ik.split(':')[1],))}→{label(tuple(ak.split(':')[:1]) + (int(ak.split(':')[1]) if ak.startswith('int') else ak.split(':')[1],))} ×{v}" for v, ik, ak in errs))
    if a.state: json.dump(st.dump(), open(a.state, "w"), indent=1)

# ═════════════════════ selftest ═════════════════════
def selftest():
    fails = []
    def check(c, msg):
        print(("  OK   " if c else "  FALLO ") + msg)
        if not c: fails.append(msg)
    d = tempfile.mkdtemp(); print("1) Dificultad aprendida (corpus SINTÉTICO: 400 piezas, 70/30)")
    rows = make_corpus(400, 5, d); X = np.array([piece_features(f)[0] for f, _ in rows]); y = np.array([g for _, g in rows])
    tg = np.array([piece_features(f)[1]["tutor_grade"] or 0 for f, _ in rows])
    idx = np.random.default_rng(1).permutation(len(y)); nt = 280; tr, te = idx[:nt], idx[nt:]
    m = OrdinalModel().fit(X[tr], y[tr]); pr = m.probs(X[te]); pred = pr.argmax(1) + 1
    ex, pm1, mae = np.mean(pred == y[te]), np.mean(abs(pred - y[te]) <= 1), np.mean(abs(pred - y[te]))
    mass = np.mean([pr[i, max(0, y[te][i] - 2):y[te][i] + 1].sum() for i in range(len(te))])
    print(f"   modelo ordinal: exacto {ex:.3f} · ±1 grado {pm1:.3f} · MAE {mae:.2f} · masa de prob. en ±1 del grado real {mass:.2f} · NLL prueba {m.nll(X[te], y[te]):.2f} (azar ln8={math.log(8):.2f})")
    tgt = tg[te]; print(f"   practice_tutor (pesos fijos) sobre los mismos datos: exacto {np.mean(tgt == y[te]):.3f} · ±1 {np.mean(abs(tgt - y[te]) <= 1):.3f} · MAE {np.mean(abs(tgt - y[te])):.2f}")
    check(pm1 >= 0.85, f"el modelo recupera los grados sintéticos con ±1 ≥ 85 % (medido {pm1:.1%})")
    check(abs(m.probs(X[te]).sum(1) - 1).max() < 1e-9 and np.all(np.diff(m.th) > 0), "las probabilidades suman 1 y los umbrales son crecientes")
    print("2) Fragmentación (pieza de 12 compases con frases de 4 compases: acorde distinto + silencio cada 4)")
    nr = []; bb = 4.0
    for ph, (root, notesb) in enumerate(((60, 4), (65, 4), (67, 4))):
        for b in range(3):                                  # 3 compases sonando + 1 compás de silencio
            for beat in range(4):
                t = (ph * 4 + b) * bb + beat; nr += [Note(t, .9, root + 12 * 0 + [0, 4, 7, 4][beat], 80), Note(t, .9, root - 12, 70)]
    f = os.path.join(d, "fr.mid"); write_notes(f, [nr], bpm=100); cs = make_chunks(read_notes(f))
    cuts = sorted({c["bar_from"] - 1 for c in cs} - {0}); true = {4, 8}
    for c in cs: print(f"   {c['id']} compases {c['bar_from']}-{c['bar_to']} dif {c['difficulty']:.2f} corte: {','.join(c['why'])}")
    check(true <= set(cuts), f"los cortes plantados (tras los compases 4 y 8) se detectan: cortes en {[c for c in cuts]}")
    print("3) Repetición espaciada: FSRS simplificado")
    st = new_state(0.5); r0 = recall(st, 0); st = fsrs_update(st, 4, 6, 0.6, 0); S1 = st["S"]; st = fsrs_update(st, 10, 0, 0.7, 3); S2 = st["S"]
    st2 = fsrs_update(st, 1, 9, 0.8, 10); check(S2 > S1 and st2["S"] < S2 and abs(recall(st, st["last"] + st["S"]) - math.exp(-1)) < 1e-9,
                                               f"S crece con aciertos espaciados ({S1:.2f}→{S2:.2f}), cae con un fallo ({st2['S']:.2f}); R(S)=e⁻¹")
    h = os.path.join(d, "h.json"); a = argparse.Namespace(midi=f, history=h, minutes=15, day=0); cmd_plan(a)
    cmd_log(argparse.Namespace(history=h, chunk="c1", ok=9, err=1, tempo=0.6, day=0)); cmd_plan(argparse.Namespace(midi=f, history=h, minutes=15, day=2))
    print("4) Simulación: política adaptativa vs «repetir los 3 chunks más duros» (mismo presupuesto)")
    out = simulate(students=40, days=60, minutes=12.0)
    ad = out["adaptive"]
    for base in ("fijo 0.6", "fijo 0.8"):
        b = out[base]; check(ad["mean"] < b["mean"] and ad["median"] <= b["median"] and ad["done"] >= b["done"] and b["adaptive_wins"] > b["losses"],
                             f"adaptativa domina a «{base}»: {ad['mean']:.1f} vs {b['mean']:.1f} días de media, gana en {b['adaptive_wins']:.0%}, pierde en {b['losses']:.0%}")
    print("5) Oído adaptativo (Elo/1PL) con 30 usuarios sintéticos, 40 ítems")
    th = np.random.default_rng(9).uniform(-1.0, 2.0, 30); ea, er = [], []; pa, pr_ = [], []; conf_adj = conf_tot = 0
    for i, t in enumerate(th):
        sa, ha = ear_session(40, t, i, True); sr, hr = ear_session(40, t, i, False)
        ea.append(abs(sa.theta - t)); er.append(abs(sr.theta - t)); pa.append(np.mean([o for _, o in ha[10:]])); pr_.append(np.mean([o for _, o in hr[10:]]))
        for ik, row in sa.conf.items():
            for ak, v in row.items():
                if ak != ik and ik.startswith("int"): conf_tot += v; conf_adj += v * (abs(int(ak.split(":")[1]) - int(ik.split(":")[1])) <= 2)
    e5 = np.mean([abs(ear_session(40, t, i, True, target=0.5)[0].theta - t) for i, t in enumerate(th)])
    print(f"   (objetivo P=0.5 en vez de 0.75: error {e5:.2f})")
    print(f"   error |θ̂−θ| medio: adaptativo {np.mean(ea):.2f} · aleatorio {np.mean(er):.2f} · tasa de acierto (ítems 11-40): adaptativo {np.mean(pa):.2f} · aleatorio {np.mean(pr_):.2f} (objetivo 0.75)")
    print(f"   confusiones de intervalos a ≤2 semitonos del correcto: {conf_adj}/{conf_tot} = {conf_adj / max(conf_tot, 1):.0%}")
    check(np.mean(ea) < 0.5, f"el adaptativo estima θ con error medio {np.mean(ea):.2f} < 0.5 (el aleatorio, sin buscar acierto del 75 %, da {np.mean(er):.2f}: se paga algo de precisión por mejor experiencia)")
    check(abs(np.mean(pa) - 0.75) < 0.1 and np.mean(pa) > np.mean(pr_), f"el adaptativo mantiene ~75 % de aciertos ({np.mean(pa):.2f})")
    item = item_midi(("ch", "menor 7"), os.path.join(d, "it.mid"), np.random.default_rng(0)); check(len(read_notes(item)["notes"]) == 8, "el MIDI del ítem se genera y se relee (8 notas)")
    if fails: print("\nselftest FALLÓ:", fails); sys.exit(1)
    print("\nselftest OK")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    t = sp.add_parser("train"); t.add_argument("--data"); t.add_argument("--synthetic", type=int); t.add_argument("-o", "--out"); t.add_argument("--seed", type=int, default=0)
    g = sp.add_parser("grade"); g.add_argument("midi"); g.add_argument("--model")
    c = sp.add_parser("chunks"); c.add_argument("midi"); c.add_argument("--max-bars", type=int, default=4)
    l = sp.add_parser("log"); l.add_argument("history"); l.add_argument("--chunk", required=True); l.add_argument("--ok", type=int, required=True)
    l.add_argument("--err", type=int, required=True); l.add_argument("--tempo", type=float); l.add_argument("--day", type=int)
    p = sp.add_parser("plan"); p.add_argument("midi"); p.add_argument("--history", required=True); p.add_argument("--minutes", type=float, default=20); p.add_argument("--day", type=int)
    s = sp.add_parser("simulate"); s.add_argument("--students", type=int, default=40); s.add_argument("--days", type=int, default=60); s.add_argument("--minutes", type=float, default=12)
    e = sp.add_parser("ear"); e.add_argument("--state"); e.add_argument("--items", type=int, default=20); e.add_argument("--simulate", type=float); e.add_argument("--out"); e.add_argument("--seed", type=int, default=0)
    sp.add_parser("selftest"); a = ap.parse_args()
    if a.cmd == "simulate": simulate(a.students, a.days, a.minutes)
    else: {"train": cmd_train, "grade": cmd_grade, "chunks": cmd_chunks, "log": cmd_log, "plan": cmd_plan, "ear": cmd_ear}.get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    main()
