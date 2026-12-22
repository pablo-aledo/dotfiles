#!/usr/bin/env python3
"""
dna_poe.py — DNA PoE: MEZCLA de MIDIs fuente como PRODUCTO DE EXPERTOS + muestreo SMC por compás
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
midi_dna_unified.py «dona» rasgos entre fuentes (elige/copia por compás o por rasgo) y luego
repara con muchas pasadas. Dos carencias: (1) la donación es discreta: no existe una perilla
continua «70 % del ritmo de A y 30 % de B»; (2) las restricciones globales (curva de tensión,
cadencia, forma AABA) solo se logran reparando después. Aquí:
    p(música)  ∝  Π_{experto e} Π_{fuente s} p_{e,s}(música)^{w_{e,s}}  ·  Π_compás exp(φ_restr)
  · Cada fuente se convierte en EXPERTOS (distribuciones aprendidas de sus notas):
      rhythm   P(ataque | paso de semicorchea, ataque previo)          (≈ rhythm_model por peso métrico)
      melody   n-gramas: P(Δ | Δ previo) · P(clase de altura relativa al acorde | calidad, tiempo)
               · P(grado respecto a la tónica)                          (todo transportable)
      harmony  transiciones de acordes (grado, calidad), un acorde por compás (mu_core.detect_chord)
      shape    curvas por compás de registro (a nivel de altura), densidad y tensión (gaussianas)
  · MEZCLA = pesos log-lineales por experto y fuente (`--mix`): media geométrica, NO donación.
    Los pesos no tienen que sumar 1 (suma>1 = más afilado). Experto no citado → pesos iguales.
  · RESTRICCIONES como potenciales: `--curve` (tensión/densidad objetivo por compás), cadencia
    final (V–I y melodía acabando en la tónica) y forma (`--form AABA`: los compases repetidos
    copian al de referencia con variación objetivo `--var`).
  · Muestreo SMC (como neurosym_guide.py): N partículas avanzan compás a compás; el propuesto es el
    PoE (con la cadencia/forma metidas en la propuesta de acorde de forma localmente óptima,
    peso = Z) y M hijos por partícula (se elige uno ∝ e^φ, peso = media de e^φ); remuestreo
    sistemático cuando ESS < N/2; estimador del log-evidencia. Latentes por compás (temperatura τ y
    sesgo de densidad δ) se activan solo si hay curvas.
  · Baselines en el selftest: «donación» ingenua (por compás, una fuente al azar, sin restricciones)
    y PoE sin SMC (N=1).
Modos de uso
  mix     --src A=a.mid --src B=b.mid@G --mix "rhythm=A:0.7,B:0.3;melody=B:1;harmony=A:1"
          [--bars 16] [--key Am] [--curve "tension=0:.2,8:.5,15:.2;density=0:.4,15:.6"]
          [--form AABA] [--var .15] [--cadence/--no-cadence] [--particles 64] [--branch 3]
          [--rhythm-track] [--seed 1] -o salida.mid      (pistas: melodía, bajo/acordes, ritmo)
  explain (mismos argumentos) tabla por compás: fuente dominante por experto, log-evidencia, ESS
  sweep   --src A=.. --src B=.. [--expert all|rhythm|melody] [--steps 6] [--reps 5]
  demo    -d DIR            escribe las fuentes sintéticas A.mid (la menor, sincopado/arpegiado)
                            y B.mid (sol mayor, regular/escalar)
  selftest
Limitaciones: solo 4/4 y un acorde por compás; la «tensión» es la tension_bar de neurosym_guide (la
misma medida que el objetivo, no independiente); si la curva pide algo fuera de lo que los expertos
pueden producir, el SMC solo se acerca; la melodía de la fuente = skyline de su pista más aguda;
mezclar modos (menor+mayor) da cromatismo que sube la tensión; la forma es similitud de
ritmo/contorno, no tema reconocible. Solo mido + numpy.
"""
import argparse, math, os, random, sys, tempfile
import numpy as np
from mu_core import (read_notes, write_notes, Note, skyline, detect_key, detect_chord, chord_pcs,
                     bars_of, NOTE_NAMES, die)
from neurosym_guide import tension_bar
from melody_constrained import key_scale

STEPS, BB, LO, HI = 16, 4.0, 48, 90
QG = {"": 0, "maj7": 0, "sus4": 0, "aug": 0, "m": 1, "m7": 1, "7": 2, "dim": 3, "m7b5": 3}
EXPERTS = ("rhythm", "melody", "harmony", "shape")
PC = np.arange(LO, HI + 1)

def clipi(x, lo=-12, hi=12): return max(lo, min(hi, int(x)))
def softmax(z): z = z - z.max(); e = np.exp(z); return e / e.sum()
def interp_rel(arr, b, nb):
    return float(np.interp(b / max(1, nb - 1), np.linspace(0, 1, len(arr)), arr))

# ───────────────────────────── modelo de una fuente ──────────────────────────
class Source:
    def __init__(s, name, path, key=None):
        if key is None and "@" in path: path, _, key = path.rpartition("@")
        info = read_notes(path); notes = info["notes"]
        if not notes: die(f"{path}: sin notas")
        if abs(info["bar_beats"] - 4.0) > 1e-6: die(f"{path}: solo se admite 4/4")
        s.name = name; tr = {}
        for n in notes: tr.setdefault(n.track, []).append(n)
        mt = max(tr, key=lambda t: np.mean([n.pitch for n in tr[t]])) if len(tr) >= 2 else None
        s.mel = sorted(skyline(tr[mt] if mt is not None else notes), key=lambda n: n.on)
        s.tonic, s.mode, _ = detect_key(notes)
        if key:   # tonalidad forzada: --src B=fichero.mid@G (o @Am)
            from mu_core import _NAME2PC
            mi = key.endswith("m"); s.tonic, s.mode = _NAME2PC[key[:-1] if mi else key], ("minor" if mi else "major")
        bars = bars_of(info, notes); s.nbar = nb = len(bars)
        toks, prev = [], None
        for b in bars:
            c = detect_chord(b, bass_bonus=0.6) if b else None
            toks.append(c or prev); prev = toks[-1]
        first = next((c for c in toks if c), (s.tonic, ""))
        s.chords = [c or first for c in toks]; s.ctok = [((r - s.tonic) % 12, q) for r, q in s.chords]
        # ritmo
        g = np.zeros(nb * STEPS, int)
        for n in s.mel:
            k = int(round(n.on * 4))
            if 0 <= k < len(g): g[k] = 1
        s.grid = g; C = np.zeros((STEPS, 2, 2))
        for k in range(len(g)): C[k % STEPS, g[k - 1] if k else 0, g[k]] += 1
        s.Lrh = np.log((C + 0.5) / (C.sum(2, keepdims=True) + 1.0))           # [paso, prev, x]
        # melodía
        Ci = np.zeros((25, 25)); Cr = np.zeros((4, 2, 12)); Cd = np.zeros(12); m = s.mel
        for i in range(1, len(m)):
            d0 = clipi(m[i - 1].pitch - m[i - 2].pitch) if i >= 2 else 0; d = clipi(m[i].pitch - m[i - 1].pitch)
            b = min(nb - 1, max(0, int(m[i].on // BB))); r, q = s.chords[b]
            Ci[d0 + 12, d + 12] += 1; Cr[QG.get(q, 0), int(round(m[i].on * 4) % 4 == 0), (m[i].pitch - r) % 12] += 1
            Cd[(m[i].pitch - s.tonic) % 12] += 1
        pu = (Ci.sum(0) + 1) / (Ci.sum() + 25)
        s.Lint = np.log((Ci + 2 * pu) / (Ci.sum(1, keepdims=True) + 2))
        base = (Cr.sum((0, 1)) + 1) / (Cr.sum() + 12)
        s.Lrel = np.log((Cr + 2 * base) / (Cr.sum(2, keepdims=True) + 2)); s.Ldeg = np.log((Cd + 0.5) / (Cd.sum() + 6))
        # armonía
        s.Cb, s.Cu = {}, {}
        for a, b_ in zip([None] + s.ctok, s.ctok):
            s.Cb[(a, b_)] = s.Cb.get((a, b_), 0) + 1; s.Cu[b_] = s.Cu.get(b_, 0) + 1
        # forma (curvas por compás)
        scale, _ = key_scale(NOTE_NAMES[s.tonic] + ("m" if s.mode == "minor" else ""))
        s.dens, s.reg, s.tens = [], [], []; lastreg = float(np.mean([n.pitch for n in m]))
        for b in range(nb):
            bn = [n for n in m if b * BB <= n.on < (b + 1) * BB]; s.dens.append(min(1.0, len(bn) / STEPS))
            lastreg = float(np.mean([n.pitch for n in bn])) if bn else lastreg; s.reg.append(lastreg)
            r, q = s.chords[b]; s.tens.append(tension_bar(bn, [(b * BB, (b + 1) * BB, r, q)], scale))
        s.sd_dens, s.sd_tens = max(0.08, float(np.std(s.dens))), max(0.08, float(np.std(s.tens)))

    def hlog(s, V):
        ix = {t: i for i, t in enumerate(V)}; n = len(V); Cu = np.array([s.Cu.get(t, 0) for t in V], float)
        pu = (Cu + 0.1) / (Cu.sum() + 0.1 * n); H = np.zeros((n + 1, n))
        for p in range(n + 1):
            row = np.array([s.Cb.get((V[p] if p < n else None, t), 0) for t in V], float)
            H[p] = np.log((row + pu) / (row.sum() + 1.0))
        return H

def parse_mix(txt, names):
    mix = {e: {n: 1.0 / len(names) for n in names} for e in EXPERTS}
    for part in filter(None, (txt or "").split(";")):
        e, _, rest = part.partition("=")
        e = e.strip()
        if e not in EXPERTS: die(f"experto desconocido {e!r}; válidos: {', '.join(EXPERTS)}")
        mix[e] = {n: 0.0 for n in names}
        for it in rest.split(","):
            n, _, w = it.partition(":"); n = n.strip()
            if n not in names: die(f"fuente {n!r} no declarada con --src")
            mix[e][n] = float(w) if w else 1.0
    return mix

def parse_curves(txt):
    out = {}
    for part in filter(None, (txt or "").split(";")):
        name, eq, rest = part.partition("=")
        if not eq: name, rest = "tension", part
        out[name.strip()] = sorted(tuple(float(x) for x in p.split(":")) for p in rest.split(","))
    for k in out:
        if k not in ("tension", "density"): die(f"curva desconocida {k!r} (tension|density)")
    return out

def curve_val(pts, b): return float(np.interp(b, [p[0] for p in pts], [p[1] for p in pts]))

# ───────────────────────────── generador PoE ─────────────────────────────────
class Task:
    def __init__(s, curves=None, form=None, var=0.15, cadence=True, beta=1.0):
        s.curves, s.form, s.var, s.cadence, s.beta = curves or {}, form, var, cadence, beta

class Gen:
    G_CAD, G_FORM_C, G_FORM_R, SIG_C, SIG_FORM, REG_SD = 4.0, 2.0, 2.5, 0.10, 0.10, 7.0
    def __init__(s, srcs, mix, tonic, mode, nbar, V):
        s.srcs, s.mix, s.tonic, s.mode, s.nbar, s.V = srcs, mix, tonic, mode, nbar, V
        s.names = list(srcs); s.NV = len(V); s.vix = {t: i for i, t in enumerate(V)}
        s.scale, _ = key_scale(NOTE_NAMES[tonic] + ("m" if mode == "minor" else ""))
        s.Hs = {n: srcs[n].hlog(V) for n in s.names}
        s.Hmix = sum(mix["harmony"][n] * s.Hs[n] for n in s.names)
        s.Rl = sum(mix["rhythm"][n] * (srcs[n].Lrh[:, :, 1] - srcs[n].Lrh[:, :, 0]) for n in s.names)
        ws = sum(mix["shape"].values()) or 1.0
        s.mu_reg = np.array([sum(mix["shape"][n] * (interp_rel(srcs[n].reg, b, nbar) + ((tonic - srcs[n].tonic + 6) % 12 - 6))
                                 for n in s.names) / ws for b in range(nbar)])
        s.shape = {k: [(n, mix["shape"][n], [interp_rel(getattr(srcs[n], k), b, nbar) for b in range(nbar)], getattr(srcs[n], "sd_" + k))
                       for n in s.names if mix["shape"][n] > 0] for k in ("dens", "tens")}
        s.tonic_idx = [s.vix[t] for t in ((0, ""), (0, "m"))]; s.dom_idx = [s.vix[t] for t in ((7, ""), (7, "7"))]

    def latent(s, rnd, active):
        if not active: return 1.0, 0.0
        return rnd.choice([0.8, 1.0, 1.4, 2.0]), rnd.choice([-1.0, -0.5, 0.0, 0.5, 1.0])

    def propose(s, st, b, rnd, lat, ref, steer, task):
        cprev, last_on, p0, d0 = st; tau, delta = lat; con = {e: {n: 0.0 for n in s.names} for e in ("rhythm", "melody", "harmony")}
        # ── acorde (propuesta localmente óptima con cadencia/forma; peso = Z)
        p = softmax(s.Hmix[cprev]); g = np.zeros(s.NV)
        if steer and task.cadence:
            if b == s.nbar - 1: g[s.tonic_idx] += s.G_CAD
            elif b == s.nbar - 2: g[s.dom_idx] += s.G_CAD
        if steer and ref is not None: g[ref["c"]] += s.G_FORM_C
        q = p * np.exp(g); Zg = q.sum(); q /= Zg; c = int(np.searchsorted(np.cumsum(q), rnd.random())); c = min(c, s.NV - 1)
        for n in s.names: con["harmony"][n] = s.mix["harmony"][n] * float(s.Hs[n][cprev][c] + math.log(s.NV))
        root_rel, qual = s.V[c]; root = (s.tonic + root_rel) % 12; qg = QG.get(qual, 0)
        # ── ritmo
        on = np.zeros(STEPS, int); lo = last_on
        for k in range(STEPS):
            z = s.Rl[k, lo] / tau + delta
            if steer and ref is not None: z += s.G_FORM_R * (2 * ref["on"][k] - 1)
            x = 1 if rnd.random() < 1 / (1 + math.exp(-max(-30, min(30, z)))) else 0
            if k == 0 and b == 0: x = 1
            on[k] = x; lo = x
            for n in s.names: con["rhythm"][n] += s.mix["rhythm"][n] * float(s.srcs[n].Lrh[k, int(on[k - 1]) if k else last_on, x] - math.log(0.5))
        if on.sum() == 0: on[0] = 1
        # ── melodía
        if p0 is None: p0 = int(round(s.mu_reg[b]))
        pitches = {}; mu = s.mu_reg[b]
        for k in np.nonzero(on)[0]:
            strong = int(k % 4 == 0); di = np.clip(PC - p0, -12, 12) + 12; rel = (PC - root) % 12; deg = (PC - s.tonic) % 12
            E = -(PC - mu) ** 2 / (2 * s.REG_SD ** 2) - 0.25 * np.maximum(0, np.abs(PC - p0) - 12); Ls = {}
            for n in s.names:
                S = s.srcs[n]; Ls[n] = S.Lint[d0 + 12][di] + S.Lrel[qg, strong][rel] + S.Ldeg[deg]; E = E + s.mix["melody"][n] * Ls[n]
            if steer and ref is not None and int(k) in ref["pit"]:
                dd = np.abs(PC - ref["pit"][int(k)]); E = E + 3.0 * (dd == 0) + 1.0 * (dd <= 2)
            pr = softmax(E / tau); j = min(len(PC) - 1, int(np.searchsorted(np.cumsum(pr), rnd.random())))
            for n in s.names: con["melody"][n] += s.mix["melody"][n] * float(Ls[n][j] - Ls[n].mean())
            pnew = int(PC[j]); d0 = clipi(pnew - p0); p0 = pnew; pitches[int(k)] = pnew
        ks = sorted(pitches); notes = []
        for i, k in enumerate(ks):
            end = ks[i + 1] if i + 1 < len(ks) else STEPS
            notes.append(Note(b * BB + k * 0.25, max(0.2, (end - k) * 0.25 * (0.92 if i + 1 < len(ks) else 0.98)), pitches[k], 88 if k % 8 == 0 else 72))
        return dict(c=c, tok=(root, qual), on=on, pit=pitches, notes=notes, tau=tau, delta=delta, con=con,
                    logZg=math.log(Zg), st=(c, int(on[-1]), p0, d0), b=b)

    # medidas del compás (las mismas para el objetivo y para el informe)
    def feats(s, rec):
        b = rec["b"]; r, q = rec["tok"]
        return dict(tension=tension_bar(rec["notes"], [(b * BB, (b + 1) * BB, r, q)], s.scale), density=min(1.0, len(rec["notes"]) / STEPS))

    def phi(s, rec, b, task, ref):
        f = s.feats(rec); comp = {}; beta = task.beta
        for k in ("tension", "density"):
            if k in task.curves: comp[k] = -beta * (f[k] - curve_val(task.curves[k], b)) ** 2 / (2 * s.SIG_C ** 2)
        for k, fk in (("dens", "density"), ("tens", "tension")):
            if fk not in task.curves:
                comp["shape_" + fk] = -sum(w * (f[fk] - mu[b]) ** 2 / (2 * sd ** 2) for _, w, mu, sd in s.shape[k]) * 0.5
        if ref is not None:
            d = bar_dist(rec["pit"], ref["pit"]); comp["form"] = -beta * (d - task.var) ** 2 / (2 * s.SIG_FORM ** 2)
        if task.cadence and b == s.nbar - 1 and rec["notes"]:
            comp["cadencia"] = -3.0 * float((rec["notes"][-1].pitch - s.tonic) % 12 != 0)
        return float(sum(comp.values())), comp

def bar_dist(pa, pb):
    """0-1: Hamming de ataques (semicorcheas) + diferencia de altura en los ataques comunes."""
    sa, sb = set(pa), set(pb); ham = len(sa ^ sb) / STEPS
    com = sa & sb; pit = np.mean([min(abs(pa[k] - pb[k]), 12) / 12 for k in com]) if com else 0.5
    return 0.5 * ham + 0.5 * pit

def form_refs(form, nbar):
    if not form: return [None] * nbar
    if nbar % len(form): die(f"--form {form}: {nbar} compases no es múltiplo de {len(form)}")
    L = nbar // len(form); first = {}; out = []
    for b in range(nbar):
        sec = b // L; ch = form[sec]; first.setdefault(ch, sec)
        out.append(None if first[ch] == sec else first[ch] * L + b % L)
    return out

# ───────────────────────────── SMC ───────────────────────────────────────────
def smc(gen, task, N=64, M=3, steer=True, seed=0, pick=None):
    """pick: callable(bar)->Gen para donación (un generador por compás)."""
    rnd = random.Random(seed); nbar = gen.nbar; refs = form_refs(task.form, nbar) if steer else [None] * nbar
    parts = [dict(bars=[], st=(gen.NV, 0, None, 0)) for _ in range(N)]
    W = np.full(N, 1.0 / N); logZ = 0.0; diag = []; has_curve = bool(task.curves) and steer
    for b in range(nbar):
        inc = np.zeros(N); new = []
        g = pick(b, rnd) if pick else gen
        for i, P in enumerate(parts):
            ref = P["bars"][refs[b]] if refs[b] is not None else None; kids = []
            for _ in range((M * (4 if b == nbar - 1 else 1)) if steer else 1):
                rec = g.propose(P["st"], b, rnd, g.latent(rnd, has_curve), ref, steer, task)
                if steer:
                    ph, comp = g.phi(rec, b, task, ref)
                else: ph, comp = 0.0, {}
                rec["phi"], rec["comp"] = ph, comp; kids.append(rec)
            ph = np.array([k["phi"] for k in kids]); mx = ph.max(); w = np.exp(ph - mx)
            j = min(len(kids) - 1, int(np.searchsorted(np.cumsum(w / w.sum()), rnd.random()))); rec = kids[j]
            inc[i] = (rec["logZg"] if steer else 0.0) + mx + math.log(w.mean())
            new.append(dict(bars=P["bars"] + [rec], st=rec["st"]))
        parts = new; m = inc.max(); Zt = float((W * np.exp(inc - m)).sum()); linc = m + math.log(Zt)
        logZ += linc; W = W * np.exp(inc - m) / Zt; ess = 1.0 / float((W ** 2).sum()); res = False
        if ess < N / 2 and b < nbar - 1:
            u = (rnd.random() + np.arange(N)) / N; idx = np.minimum(np.searchsorted(np.cumsum(W), u), N - 1)
            parts = [dict(bars=list(parts[j]["bars"]), st=parts[j]["st"]) for j in idx]; W = np.full(N, 1.0 / N); res = True
        diag.append(dict(b=b, ess=ess, res=res, linc=linc))
    best = parts[int(W.argmax())]
    return best, logZ, diag

# ───────────────────────────── salida y medidas ──────────────────────────────
def render(gen, best, rhythm_track=False, bass_oct=40):
    mel = [n for r in best["bars"] for n in r["notes"]]; bass, rhy = [], []
    for r in best["bars"]:
        b = r["b"]; root, q = r["tok"]; t0 = b * BB; rp = bass_oct + (root - bass_oct) % 12
        bass += [Note(t0, 1.9, rp, 70), Note(t0 + 2, 1.9, rp, 62)]
        bass += [Note(t0, 3.9, 52 + (pc - 52) % 12 if pc != root else 64 + (pc - 64) % 12, 45) for pc in chord_pcs(root, q)[:3]]
        if rhythm_track: rhy += [Note(t0 + k * 0.25, 0.1, 76, 70 if k % 4 == 0 else 55) for k in np.nonzero(r["on"])[0]]
    tracks, names = [mel, bass], ["melodia", "bajo/acordes"]
    if rhythm_track: tracks.append(rhy); names.append("ritmo")
    return tracks, names

def onset_vec(notes):
    nb = max(1, int(max(n.on for n in notes) // BB) + 1); v = np.zeros(STEPS)
    for n in notes: v[int(round(n.on * 4)) % STEPS] += 1
    return v / nb

def int_hist(notes):
    ns = sorted(notes, key=lambda n: n.on); h = np.zeros(25)
    for a, b in zip(ns, ns[1:]): h[clipi(b.pitch - a.pitch) + 12] += 1
    return h / max(1, h.sum())

def pos_index(x, a, b):
    da, db = float(np.abs(x - a).sum()), float(np.abs(x - b).sum()); return da / max(1e-9, da + db)

def spearman(x, y):
    rx, ry = np.argsort(np.argsort(x)).astype(float), np.argsort(np.argsort(y)).astype(float)
    return float(np.corrcoef(rx, ry)[0, 1]) if rx.std() and ry.std() else 0.0

def curve_error(gen, best, task, key):
    return float(np.mean([abs(gen.feats(r)[key] - curve_val(task.curves[key], r["b"])) for r in best["bars"]]))

def cadence_ok(gen, best):
    bs = best["bars"]; last, pen = bs[-1], bs[-2]
    return dict(chord=last["tok"][0] == gen.tonic and last["tok"][1] in ("", "m"), dom=(pen["tok"][0] - gen.tonic) % 12 == 7,
                note=(last["notes"][-1].pitch - gen.tonic) % 12 == 0)

# ───────────────────────────── construcción común ────────────────────────────
def build(a_srcs, mixtxt, key, nbar):
    srcs = {}
    for it in a_srcs:
        n, eq, p = it.partition("=")
        if not eq: die("--src NOMBRE=fichero.mid")
        srcs[n] = Source(n, p)
    mix = parse_mix(mixtxt, list(srcs))
    return finish(srcs, mix, key, nbar)

def finish(srcs, mix, key, nbar):
    if key:
        minor = key.endswith("m"); from mu_core import _NAME2PC
        tonic, mode = _NAME2PC[key[:-1] if minor else key], ("minor" if minor else "major")
    else:
        top = max(srcs, key=lambda n: mix["harmony"][n]); tonic, mode = srcs[top].tonic, srcs[top].mode
    V = sorted({t for S in srcs.values() for t in S.ctok} | {(0, ""), (0, "m"), (7, ""), (7, "7")}, key=lambda t: (t[0], t[1]))
    return srcs, mix, Gen(srcs, mix, tonic, mode, nbar, V)

def task_from(a):
    return Task(parse_curves(a.curve), a.form, a.var, a.cadence, a.beta)

def run_mix(a):
    srcs, mix, gen = build(a.src, a.mix, a.key, a.bars); task = task_from(a)
    best, logZ, diag = smc(gen, task, a.particles, a.branch, True, a.seed)
    return gen, task, best, logZ, diag

def cmd_mix(a):
    gen, task, best, logZ, diag = run_mix(a); tracks, names = render(gen, best, a.rhythm_track)
    write_notes(a.out, tracks, bpm=a.bpm, names=names)
    print(f"{a.out}: {len(tracks[0])} notas melodía · log-evidencia {logZ:.1f} · remuestreos {sum(d['res'] for d in diag)}/{len(diag)} · "
          f"ESS medio {np.mean([d['ess'] for d in diag]):.1f}/{a.particles}")
    for k in task.curves: print(f"  error medio de curva {k}: {curve_error(gen, best, task, k):.3f}")
    if task.cadence: print("  cadencia:", {k: ("sí" if v else "no") for k, v in cadence_ok(gen, best).items()})
    return gen, task, best, diag

def cmd_explain(a):
    gen, task, best, diag = cmd_mix(a) if a.out else (lambda r: (r[0], r[1], r[2], r[4]))(run_mix(a))
    ab = {"rhythm": "rit", "melody": "mel", "harmony": "arm"}
    print(f"\n{'cmp':>3} {'acorde':<7} {'τ':>4} {'δ':>5} │ {'tensión obj→log':^15} │ {'dens obj→log':^13} │ dominante (fuente:afinidad) │ {'logZ+':>6} {'ESS':>6} R")
    for r, d in zip(best["bars"], diag):
        f = gen.feats(r); b = r["b"]; dom = []
        for e in ("rhythm", "melody", "harmony"):
            c = r["con"][e]; n = max(c, key=c.get); dom.append(f"{ab[e]}={n}:{c[n]:+.1f}" if len(c) > 1 and max(c.values()) > 1e-9 else f"{ab[e]}=-")
        t = (f"{curve_val(task.curves['tension'], b):.2f}→{f['tension']:.2f}" if "tension" in task.curves else f"  –→{f['tension']:.2f}")
        dn = (f"{curve_val(task.curves['density'], b):.2f}→{f['density']:.2f}" if "density" in task.curves else f" –→{f['density']:.2f}")
        print(f"{b+1:>3} {NOTE_NAMES[r['tok'][0]] + r['tok'][1]:<7} {r['tau']:>4.1f} {r['delta']:>+5.1f} │ {t:^15} │ {dn:^13} │ {' '.join(dom):<27} │ {d['linc']:>+6.2f} {d['ess']:>6.1f} {'*' if d['res'] else ' '}")
    print("(afinidad = peso·(log p_fuente − log p_azar) de lo elegido; * = remuestreo)")

# ───────────────────────────── sweep ─────────────────────────────────────────
def sweep_run(srcs, expert, steps=6, reps=5, N=24, M=2, nbar=8, key=None, quiet=False, seed0=0):
    names = list(srcs)
    if len(names) != 2: die("sweep necesita exactamente dos fuentes")
    A, B = names; ref = {n: (onset_vec(srcs[n].mel), int_hist(srcs[n].mel)) for n in names}; rows = []
    ws = np.linspace(0, 1, steps)
    for w in ws:
        mix = {e: {A: 0.5, B: 0.5} for e in EXPERTS}
        for e in (EXPERTS if expert == "all" else (expert,)): mix[e] = {A: 1 - w, B: w}
        if expert == "all":                       # la perilla se mueve en ritmo, melodía y armonía
            mix["shape"] = {A: 1 - w, B: w}
        _, _, gen = finish(srcs, mix, key or "C", nbar); tr, ti = [], []
        for r in range(reps):
            best, _, _ = smc(gen, Task(), N, M, True, seed0 + 17 * r + int(w * 100))
            mel = [n for x in best["bars"] for n in x["notes"]]
            tr.append(pos_index(onset_vec(mel), ref[A][0], ref[B][0])); ti.append(pos_index(int_hist(mel), ref[A][1], ref[B][1]))
        rows.append((float(w), float(np.mean(tr)), float(np.mean(ti))))
    R = np.array(rows); out = {}
    for j, nm in ((1, "ritmo"), (2, "intervalos")):
        v = R[:, j]; out[nm] = dict(rho=spearman(R[:, 0], v), viol=int((np.diff(v) < -0.03).sum()), lo=float(v[0]), hi=float(v[-1]))
    if not quiet:
        print(f"barrido «{expert}» (índice 0=A … 1=B según medida independiente sobre las notas de salida; {reps} réplicas)")
        print(f"{'w(B)':>5} {'ritmo':>7} {'intervalos':>11}")
        for w, x, y in rows: print(f"{w:5.2f} {x:7.3f} {y:11.3f}")
        for nm, o in out.items(): print(f"  {nm}: Spearman {o['rho']:+.3f} · retrocesos >0.03: {o['viol']} · extremos {o['lo']:.2f}→{o['hi']:.2f}")
    return out, rows

def cmd_sweep(a):
    srcs = {}
    for it in a.src:
        n, _, p = it.partition("="); srcs[n] = Source(n, p)
    sweep_run(srcs, a.expert, a.steps, a.reps, a.particles, a.branch, a.bars, a.key)

# ───────────────────────────── fuentes sintéticas ────────────────────────────
def synth_source(kind, seed=0, nbar=16):
    rnd = random.Random(seed); mel, bass = [], []
    if kind == "A":
        prog = [(9, "m"), (5, ""), (0, ""), (4, "7")]; pats = [[0, 3, 6, 8, 11, 14], [1, 3, 6, 7, 10, 13], [0, 3, 4, 8, 10, 11, 14], [0, 2, 3, 6, 9, 11, 14]]
        idx = 3
        for b in range(nbar):
            r, q = prog[b % 4]; ct = sorted(p for p in range(58, 90) if p % 12 in chord_pcs(r, q)); pat = rnd.choice(pats); idx = min(max(idx, 1), len(ct) - 4)
            for i, k in enumerate(pat):
                idx = min(max(idx + rnd.choice([1, 2, 1, -2, 1, -1, 2, -3]), 0), len(ct) - 1)
                end = pat[i + 1] if i + 1 < len(pat) else 16; mel.append(Note(b * 4 + k * .25, (end - k) * .25 * .85, ct[idx], 80))
            bass += [Note(b * 4, 1.5, 36 + r % 12, 70), Note(b * 4 + 2.5, 1.0, 36 + r % 12, 65)]
    else:
        prog = [(7, ""), (0, ""), (2, ""), (7, "")]; pats = [[0, 4, 8, 12], [0, 4, 8, 10, 12, 14], [0, 4, 6, 8, 12], [0, 4, 8, 12, 14]]
        sc = [p for p in range(64, 85) if p % 12 in (7, 9, 11, 0, 2, 4, 6)]; i = len(sc) // 2
        for b in range(nbar):
            r, q = prog[b % 4]; pat = rnd.choice(pats)
            for j, k in enumerate(pat):
                i = min(max(i + rnd.choices([-2, -1, 0, 1, 2], [.1, .3, .1, .4, .1])[0], 0), len(sc) - 1)
                end = pat[j + 1] if j + 1 < len(pat) else 16; mel.append(Note(b * 4 + k * .25, (end - k) * .25 * .9, sc[i], 80))
            bass += [Note(b * 4, 1.9, 36 + r % 12, 70), Note(b * 4 + 2, 1.9, 36 + r % 12, 65)]
    return [mel, bass]

def write_synth(d, seed=0):
    paths = {}
    for k in "AB":
        p = os.path.join(d, k + ".mid"); write_notes(p, synth_source(k, seed), names=["melodia", "bajo"]); paths[k] = p
    return paths

def cmd_demo(a):
    os.makedirs(a.dir, exist_ok=True); p = write_synth(a.dir); print("escrito:", ", ".join(p.values()))

# ───────────────────────────── selftest ──────────────────────────────────────
def make_donor(srcs, mix, tonic, mode, nbar, V):
    gens = {}; w = {}
    for n in srcs:
        m1 = {e: {k: (1.0 if k == n else 0.0) for k in srcs} for e in EXPERTS}; gens[n] = Gen(srcs, m1, tonic, mode, nbar, V)
        w[n] = sum(mix[e][n] for e in EXPERTS)
    names = list(srcs)
    return lambda b, rnd: gens[rnd.choices(names, weights=[w[n] for n in names])[0]]

def selftest():
    import time; t0 = time.time(); bad = []
    def chk(ok, msg):
        print(("OK    " if ok else "FALLA ") + msg)
        if not ok: bad.append(msg)
    d = tempfile.mkdtemp(); paths = write_synth(d)
    srcs = {k: Source(k, p, "G" if k == "B" else None) for k, p in paths.items()}
    A, B = srcs["A"], srcs["B"]
    chk((A.tonic, A.mode) == (9, "minor") and (B.tonic, B.mode) == (7, "major"), f"tonalidad A detectada, B forzada con @G (la autodetección KK da {NOTE_NAMES[detect_key(read_notes(paths['B'])['notes'])[0]]} para B: ambigüedad G/C en material diatónico) A={NOTE_NAMES[A.tonic]} {A.mode}, B={NOTE_NAMES[B.tonic]} {B.mode}")
    offA, offB = float(A.grid.reshape(-1, 16)[:, 1::2].mean()), float(B.grid.reshape(-1, 16)[:, 1::2].mean())
    chk(offA > offB + 0.1, f"experto de ritmo: ataques en semicorcheas impares A {offA:.2f} vs B {offB:.2f} (A sincopado)")
    chk(A.ctok[:4] == [(0, "m"), (8, ""), (3, ""), (7, "7")] and [t[0] for t in B.ctok[:4]] == [0, 5, 7, 0], f"experto de armonía aprendido (B: solo raíces; detect_chord añade 7ª por notas de paso): A {A.ctok[:4]} · B {B.ctok[:4]}")
    # 1) barrido monótono
    res = {}
    for ex in ("rhythm", "melody", "all"):
        o, rows = sweep_run(srcs, ex, steps=6, reps=5, N=24, M=2, nbar=8, quiet=(ex != "all")); res[ex] = o
        if ex != "all":
            m = "ritmo" if ex == "rhythm" else "intervalos"; x = o[m]
            print(f"  barrido «{ex}»: {m} Spearman {x['rho']:+.3f}, retrocesos {x['viol']}, extremos {x['lo']:.2f}→{x['hi']:.2f}")
            chk(x["rho"] >= 0.9 and x["viol"] <= 1 and x["hi"] - x["lo"] >= 0.3 and x["lo"] < 0.45 and x["hi"] > 0.55, f"perilla «{ex}» monótona, con recorrido ≥0.3 en la medida independiente ({m})")
    x = res["all"]; chk(min(x["ritmo"]["rho"], x["intervalos"]["rho"]) >= 0.9, "perilla global monótona en ritmo e intervalos")
    # 2) curvas, cadencia, forma, ESS: SMC vs PoE N=1 vs donación
    nbar = 12; V = sorted({t for S in srcs.values() for t in S.ctok} | {(0, ""), (0, "m"), (7, ""), (7, "7")})
    mix = parse_mix("rhythm=A:.5,B:.5;melody=A:.5,B:.5;harmony=A:.5,B:.5", ["A", "B"])
    gen = Gen(srcs, mix, 0, "major", nbar, V)
    task = Task(parse_curves("tension=0:.15,6:.45,11:.2;density=0:.25,6:.7,11:.3"), "AABA", 0.15, True, 1.0)
    don = make_donor(srcs, mix, 0, "major", nbar, V); R = {k: dict(te=[], de=[], ess=[], cad=[], res=[]) for k in ("donacion", "poe1", "smc")}
    form = {"AA": [], "AB": [], "AA_free": []}; seeds = range(8)
    for sd in seeds:
        for k in R:
            if k == "donacion": best, lz, dg = smc(gen, task, 1, 1, False, sd, pick=don)
            elif k == "poe1": best, lz, dg = smc(gen, task, 1, 1, False, sd)
            else: best, lz, dg = smc(gen, task, 64, 3, True, sd)
            R[k]["te"].append(curve_error(gen, best, task, "tension")); R[k]["de"].append(curve_error(gen, best, task, "density"))
            c = cadence_ok(gen, best); R[k]["cad"].append(np.mean(list(c.values()))); R[k].setdefault('cp', []).append(list(c.values())); R[k]["ess"].append(np.mean([x["ess"] for x in dg])); R[k]["res"].append(np.mean([x["res"] for x in dg]))
            if k == "smc":
                bs = best["bars"]; L = nbar // 4
                form["AA"].append(np.mean([bar_dist(bs[L + i]["pit"], bs[i]["pit"]) for i in range(L)]))
                form["AB"].append(np.mean([bar_dist(bs[2 * L + i]["pit"], bs[i]["pit"]) for i in range(L)]))
            if k == "poe1":
                bs = best["bars"]; form["AA_free"].append(np.mean([bar_dist(bs[nbar // 4 + i]["pit"], bs[i]["pit"]) for i in range(nbar // 4)]))
    print(f"\n{'método':<10} {'err tensión':>11} {'err densidad':>12} {'cadencia (3 partes)':>20} {'ESS medio':>10} {'remuestreo/compás':>18}")
    for k, nm in (("donacion", "donación"), ("poe1", "PoE N=1"), ("smc", "PoE+SMC")):
        r = R[k]; print(f"{nm:<10} {np.mean(r['te']):11.3f} {np.mean(r['de']):12.3f} {np.mean(r['cad']):20.2f} {np.mean(r['ess']):10.1f} {np.mean(r['res']):18.2f}  [acorde, dominante, nota final] = {np.round(np.mean(r['cp'], 0), 2).tolist()}")
    print(f"forma AABA (SMC): distancia A'–A {np.mean(form['AA']):.3f} · B–A {np.mean(form['AB']):.3f} · sin forma (PoE N=1) compases 4-6 vs 1-3 {np.mean(form['AA_free']):.3f}")
    te, de = [np.mean(R[k]["te"]) for k in R], [np.mean(R[k]["de"]) for k in R]
    chk(te[2] < 0.6 * te[0] and de[2] < 0.6 * de[0], f"SMC reduce el error de curva a <60 % de la donación (tensión {te[2]:.3f} vs {te[0]:.3f}; densidad {de[2]:.3f} vs {de[0]:.3f})")
    chk(te[2] < te[1] and de[2] < de[1], "SMC mejora al PoE sin SMC (N=1) en ambas curvas")
    chk(np.mean(R["smc"]["cad"]) >= 0.9 and np.mean(R["smc"]["cad"]) > np.mean(R["donacion"]["cad"]), f"cadencia: SMC {np.mean(R['smc']['cad']):.2f} vs donación {np.mean(R['donacion']['cad']):.2f}")
    chk(np.mean(R["smc"]["ess"]) > 0.15 * 64, f"ESS medio {np.mean(R['smc']['ess']):.1f}/64 (>15 %): sin colapso de partículas")
    chk(np.mean(form["AA"]) < np.mean(form["AB"]) - 0.1 and np.mean(form["AA"]) > 0.02, f"forma: A' más parecido a A ({np.mean(form['AA']):.3f}) que B ({np.mean(form['AB']):.3f}) y con variación (>0)")
    # 3) E/S y pistas
    best, lz, dg = smc(gen, Task(), 16, 2, True, 3); tr, nm = render(gen, best, True); out = os.path.join(d, "o.mid"); write_notes(out, tr, names=nm)
    info = read_notes(out); chk(len({n.track for n in info["notes"]}) == 3 and len(info["notes"]) > 50, f"MIDI de salida con 3 pistas, {len(info['notes'])} notas (releído)")
    import subprocess
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "explain", "--src", f"A={paths['A']}", "--src", f"B={paths['B']}", "--mix",
                        "rhythm=A:.7,B:.3;melody=B:1;harmony=A:1", "--bars", "4", "--particles", "8", "--branch", "2", "--curve", "0:.2,3:.5"], capture_output=True, text=True)
    chk(r.returncode == 0 and "dominante" in r.stdout, "subcomando explain funciona por CLI"); print(r.stdout[-700:] if r.returncode == 0 else r.stderr[-500:])
    print(f"({time.time() - t0:.0f} s)")
    if bad: print(f"selftest FALLÓ ({len(bad)})"); sys.exit(1)
    print("selftest OK")

def common(p):
    p.add_argument("--src", action="append", required=True, help="NOMBRE=fichero.mid (repetible)")
    p.add_argument("--mix", default=""); p.add_argument("--bars", type=int, default=16); p.add_argument("--key")
    p.add_argument("--curve", default=""); p.add_argument("--form"); p.add_argument("--var", type=float, default=0.15)
    p.add_argument("--cadence", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--particles", type=int, default=64); p.add_argument("--branch", type=int, default=3)
    p.add_argument("--beta", type=float, default=1.0); p.add_argument("--seed", type=int, default=0)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("mix"); common(m); m.add_argument("-o", "--out", required=True); m.add_argument("--rhythm-track", action="store_true"); m.add_argument("--bpm", type=float, default=100)
    e = sp.add_parser("explain"); common(e); e.add_argument("-o", "--out"); e.add_argument("--rhythm-track", action="store_true"); e.add_argument("--bpm", type=float, default=100)
    s = sp.add_parser("sweep"); s.add_argument("--src", action="append", required=True); s.add_argument("--expert", default="all", choices=["all", "rhythm", "melody", "harmony", "shape"])
    s.add_argument("--steps", type=int, default=6); s.add_argument("--reps", type=int, default=5); s.add_argument("--particles", type=int, default=24)
    s.add_argument("--branch", type=int, default=2); s.add_argument("--bars", type=int, default=8); s.add_argument("--key")
    dm = sp.add_parser("demo"); dm.add_argument("-d", "--dir", required=True); sp.add_parser("selftest")
    a = ap.parse_args()
    {"mix": cmd_mix, "explain": cmd_explain, "sweep": cmd_sweep, "demo": cmd_demo}.get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    main()
