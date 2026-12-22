#!/usr/bin/env python3
"""
meter_hmm.py — Meter HMM: compás, fase (anacrusa) y CAMBIOS DE COMPÁS por
inferencia probabilística conjunta, con el ritmo armónico como pista
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
midi_meter.py puntúa un compás ÚNICO por periodicidad/acentos, no usa la
armonía y no puede decir "a partir del compás 41 pasa a 3/4". Aquí el problema
se plantea como un HMM sobre la rejilla de corcheas:
  · Estado = (hipótesis de compás h, posición dentro del compás). Hipótesis:
    2/4, 3/4, 4/4, 5/4 (3+2 y 2+3), 6/4 (3+3 y 2+2+2), 7/4 (2+2+3, 3+2+2) y
    6/8 (compuesto). Cada posición tiene un nivel métrico D (1er tiempo),
    G (inicio de grupo), B (pulso) u O (contratiempo).
  · Transición: la posición avanza una corchea; al final del compás se puede
    cambiar de hipótesis con una PENALIZACIÓN (--penalty, en nats) => cambios de
    compás solo si la evidencia los paga. La FASE (anacrusa) es la posición
    inicial, marginalizada con prior uniforme.
  · Emisión (naive Bayes, normalizada, temperada por --tau porque las
    observaciones no son independientes):
      (a) nivel de acento del ataque en esa corchea (duración, registro grave,
          simultaneidad, velocidad, percusión), cuantizado por percentiles de la
          propia pieza (invariante a la dinámica);
      (b) CAMBIO DE ACORDE: mu_core.detect_chord en ventanas de 1 pulso antes y
          después de cada corchea + distancia de croma + máximo local.
  · Inferencia: forward-backward (posteriores, confianza) y Viterbi (segmentos).
    Evidencia global por hipótesis (modelo sin conmutación) => posterior
    por hipótesis; la ganancia de conmutar se informa en nats.
Salida: posterior por hipótesis, segmentos [inicio, fin, compás, confianza],
anacrusa en pulsos, downbeats y JSON con "meter" (N/D, como --meter de
score_layers) y "ts_events" [[pulso, num, den], ...] (formato de su clase Meter).

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  infer obra.mid [--json F|-] [--candidates 3/4,4/4] [--tau F] [--penalty F]
                 [--min-seg N]
  fix   obra.mid -o ok.mid [--inplace] [--min-conf 0.6] [--force]
                 [--single] [--no-pickup]
        Reescribe time_signature (todos los segmentos + compás corto de
        anacrusa) sin mover ninguna nota. --single escribe solo el dominante.
  compare [--seed N] [--per-cell N]   tabla de aciertos HMM vs midi_meter
  selftest                            piezas sintéticas con verdad conocida

────────────────────────────────────────────────────────────────────────────
Limitaciones honestas
────────────────────────────────────────────────────────────────────────────
  · Tablas de emisión fijadas a mano (no entrenadas con corpus); tau/penalty
    se ajustaron con semillas sintéticas distintas a las del selftest, pero
    siguen siendo sintéticas. No hay MIDIs reales en este entorno.
  · Rejilla de corcheas: semicorcheas/tresillos se cuantizan al vecino; 6/8 es
    la única hipótesis compuesta.
  · 2/4 vs 4/4 es ambiguo por naturaleza (solo lo resuelve el ritmo armónico).
  · Los cambios se detectan en el límite de compás y con ≥ --min-seg compases;
    los cambios que no empiezan en el 1er tiempo (compás irregular) no se modelan.
  · MIDI no puede expresar anacrusa: se escribe como un compás corto previo.
Rc: 0 ok · 1 error · selftest != 0 si falla.
"""
import argparse, json, math, os, sys, tempfile, time
import numpy as np
import mido
from mu_core import read_notes, Note, detect_chord, die

NEG = -1e9
TAU = 1.2           # temperatura de emisión para segmentación (Viterbi)
TAU_CONF = 0.6      # temperatura de emisión para el posterior/confianza (calibrada)
PENALTY = 4.0       # nats por cambio de compás
GROUP_PEN = 4.0     # nats por cambiar de agrupación con igual compás
LEV = "DGBO"

def _levels(groups):
    if groups == "c":                      # 6/8
        s = ["B"] * 6; s[0] = "D"; s[3] = "G"; return "".join(s)
    L = sum(groups); s = ["O"] * (2 * L)
    for k in range(L): s[2 * k] = "B"
    p = 0
    for gi, g in enumerate(groups):
        s[2 * p] = "D" if gi == 0 else "G"; p += g
    return "".join(s)

# (etiqueta, agrupación)
_HYP_DEF = [("2/4", (2,)), ("3/4", (3,)), ("4/4", (2, 2)), ("5/4", (3, 2)), ("5/4", (2, 3)),
            ("6/4", (3, 3)), ("6/4", (2, 2, 2)), ("7/4", (2, 2, 3)), ("7/4", (3, 2, 2)),
            ("6/8", "c")]
PRIOR_LABEL = {"2/4": .12, "3/4": .20, "4/4": .28, "5/4": .10, "6/4": .08, "7/4": .06, "6/8": .08}

def _parse(label):
    n, d = label.split("/"); return int(n), int(d)

def beats_of(label):
    n, d = _parse(label); return n * 4.0 / d

# Tablas de emisión (fijadas a mano): P(nivel de acento | nivel métrico), P(cambio acorde | nivel)
_PO = {"D": [.15, .15, .25, .45], "G": [.20, .25, .30, .25],
       "B": [.25, .33, .27, .15], "O": [.55, .28, .12, .05]}
_PC = {"D": .35, "G": .15, "B": .10, "O": .03}
LO = np.log(np.array([[_PO[l][o] for l in LEV] for o in range(4)]))             # [o][lev]
LC = np.log(np.array([[1 - _PC[l] for l in LEV], [_PC[l] for l in LEV]]))        # [c][lev]

# ─────────────────────────────────────────────────────────────────────────────
#  Rasgos observables
# ─────────────────────────────────────────────────────────────────────────────

def features(notes, use_drums=True):
    """-> o (T,) nivel de acento 0..3 por corchea, c (T,) cambio de acorde 0/1."""
    total = max(n.off for n in notes)
    T = int(math.ceil(total * 2)) + 1
    a = np.zeros(T)
    for n in notes:
        x = n.on * 2.0; i = int(round(x))
        if i >= T: continue
        near = 1.0 if abs(x - i) <= 0.26 else 0.4          # ±0.13 pulsos
        v = n.vel / 100.0
        if n.ch == 9:
            if not use_drums: continue
            w = {35: 1.6, 36: 1.6, 38: 1.0, 40: 1.0}.get(n.pitch, 0.35)
        else:
            w = 0.5 + 0.35 * min(n.dur, 4.0) + (0.5 if n.pitch < 52 else 0.0)
        a[i] += w * v * near
    nz = a[a > 0]
    o = np.zeros(T, dtype=int)
    if len(nz):
        q1, q2 = np.percentile(nz, 40), np.percentile(nz, 80)
        o = np.where(a <= 0, 0, np.where(a <= q1, 1, np.where(a <= q2, 2, 3)))
    # acordes por ventanas de 1 pulso que empiezan en cada corchea
    pn = [n for n in notes if n.ch != 9]
    c = np.zeros(T, dtype=int)
    if pn:
        ons = np.array([n.on for n in pn]); offs = np.array([n.off for n in pn])
        order = np.argsort(ons); ons, offs = ons[order], offs[order]
        pn = [pn[i] for i in order]; pit = np.array([n.pitch for n in pn])
        maxd = float((offs - ons).max())
        lab = [None] * T; chroma = np.zeros((T, 12))
        for s in range(T):
            t0, t1 = s / 2.0, s / 2.0 + 1.0
            lo = np.searchsorted(ons, t0 - maxd); hi = np.searchsorted(ons, t1)
            if hi <= lo: continue
            sel = [k for k in range(lo, hi) if offs[k] > t0]
            if not sel: continue
            cl = [Note(max(ons[k], t0), min(offs[k], t1) - max(ons[k], t0), int(pit[k])) for k in sel]
            for x in cl: chroma[s, x.pitch % 12] += x.dur
            lab[s] = detect_chord(cl)
        d = np.zeros(T)
        for t in range(2, T):
            if lab[t] is None or lab[t - 2] is None or lab[t] == lab[t - 2]: continue
            u, v = chroma[t - 2], chroma[t]
            nu, nv = np.linalg.norm(u), np.linalg.norm(v)
            if nu > 0 and nv > 0: d[t] = 1.0 - float(u @ v) / (nu * nv)
        for t in range(T):
            if d[t] > 0.25 and d[t] >= d[max(0, t - 1)] and d[t] > d[min(T - 1, t + 1)] - 1e-12 \
               and d[t] >= d[min(T - 1, t + 1)]:
                c[t] = 1
    return o, c, T

# ─────────────────────────────────────────────────────────────────────────────
#  HMM
# ─────────────────────────────────────────────────────────────────────────────

class Model:
    def __init__(self, labels=None):
        hy = [(l, g) for l, g in _HYP_DEF if labels is None or l in labels]
        if not hy: raise ValueError("sin hipótesis")
        self.hyp = hy; self.H = len(hy)
        self.label = [l for l, _ in hy]
        self.S = np.array([int(round(2 * beats_of(l))) for l in self.label])
        self.start = np.concatenate([[0], np.cumsum(self.S)[:-1]])
        self.end = self.start + self.S - 1
        self.N = int(self.S.sum())
        self.lev = np.array([LEV.index(ch) for l, g in hy for ch in _levels(g)])
        self.hid = np.repeat(np.arange(self.H), self.S)
        cnt = {}
        for l in self.label: cnt[l] = cnt.get(l, 0) + 1
        self.prior = np.array([PRIOR_LABEL[l] / cnt[l] for l in self.label]); self.prior /= self.prior.sum()
        self.init = np.concatenate([np.full(s, math.log(p) - math.log(s)) for s, p in zip(self.S, self.prior)])
        self.labels_u = sorted(set(self.label), key=lambda x: (beats_of(x), x))

    def emis(self, o, c, tau):
        return tau * (LO[o][:, self.lev] + LC[c][:, self.lev])

    def logT(self, penalty=None, gpen=GROUP_PEN):
        H = self.H; M = np.full((H, H), NEG)
        if penalty is None:
            np.fill_diagonal(M, 0.0); return M
        for i in range(H):
            others = [j for j in range(H) if self.label[j] != self.label[i]]
            same = [j for j in range(H) if self.label[j] == self.label[i] and j != i]
            pc, pg = math.exp(-penalty) if others else 0.0, math.exp(-gpen) if same else 0.0
            M[i, i] = math.log1p(-(pc + pg))
            z = sum(self.prior[j] for j in others)
            for j in others: M[i, j] = -penalty + math.log(self.prior[j] / z)
            for j in same: M[i, j] = -gpen - math.log(len(same))
        return M

    def forward(self, E, LT):
        T, N = E.shape; al = np.empty((T, N)); al[0] = self.init + E[0]
        pred = np.arange(N) - 1
        for t in range(1, T):
            p = al[t - 1]; new = p[pred]
            new[self.start] = np.logaddexp.reduce(p[self.end][:, None] + LT, axis=0)
            al[t] = new + E[t]
        return al

    def backward(self, E, LT):
        T, N = E.shape; be = np.zeros((T, N))
        for t in range(T - 2, -1, -1):
            g = E[t + 1] + be[t + 1]; b = np.empty(N)
            b[:-1] = g[1:]
            b[self.end] = np.logaddexp.reduce(LT + g[self.start][None, :], axis=1)
            be[t] = b
        return be

    def viterbi(self, E, LT):
        T, N = E.shape; v = self.init + E[0]; bp = np.empty((T, N), dtype=np.int32)
        pred = np.arange(N) - 1
        for t in range(1, T):
            new = v[pred]; b = pred.copy()
            cand = v[self.end][:, None] + LT
            hb = cand.argmax(axis=0)
            new[self.start] = cand[hb, np.arange(self.H)]; b[self.start] = self.end[hb]
            bp[t] = b; v = new + E[t]
        s = int(v.argmax()); score = float(v[s]); path = [s]
        for t in range(T - 1, 0, -1):
            s = int(bp[t][s]); path.append(s)
        return np.array(path[::-1]), score

def _softmax(x):
    x = np.asarray(x, float); e = np.exp(x - x.max()); return e / e.sum()

# ─────────────────────────────────────────────────────────────────────────────
#  Análisis completo
# ─────────────────────────────────────────────────────────────────────────────

def _fmt(b): return round(float(b), 3)

def analyze(path, tau=TAU, penalty=PENALTY, min_seg=2, labels=None, use_drums=True, tau_conf=TAU_CONF):
    info = read_notes(path, drums=True); notes = info["notes"]
    res = {"tool": "meter_hmm", "file": str(path)}
    if not notes: res.update(ok=False, reason="sin notas"); return res
    total = max(n.off for n in notes)
    if total < 8.0: res.update(ok=False, reason=f"material insuficiente ({total:.1f} pulsos)"); return res
    o, c, T = features(notes, use_drums)
    m = Model(labels); E = m.emis(o, c, tau)
    # 1) evidencia global por hipótesis (sin conmutación) + fase
    LT0 = m.logT(None); Ec = m.emis(o, c, tau_conf)
    al0 = m.forward(Ec, LT0); be0 = m.backward(Ec, LT0)
    ev = np.array([np.logaddexp.reduce(al0[-1][m.start[h]:m.end[h] + 1]) for h in range(m.H)])
    ph = _softmax(ev)
    post = {}
    for h in range(m.H): post[m.label[h]] = post.get(m.label[h], 0.0) + float(ph[h])
    hb = int(ev.argmax())
    g0 = al0[0] + be0[0]; g0 = g0[m.start[hb]:m.end[hb] + 1]; pp = _softmax(g0)
    # 2) con conmutación
    LT = m.logT(penalty)
    al = m.forward(E, LT); be = m.backward(E, LT)
    g = al + be; g = g - np.logaddexp.reduce(g, axis=1, keepdims=True); pr = np.exp(g)
    Ph = np.add.reduceat(pr, m.start, axis=1)                       # (T,H)
    path_, vs = m.viterbi(E, LT)
    _, vs0 = m.viterbi(E, LT0)
    hs = m.hid[path_]; pos = path_ - m.start[hs]
    bars = [(int(t), m.label[hs[t]]) for t in range(T) if pos[t] == 0]
    bars = [b for b in bars if b[0] / 2.0 < total - 0.25]      # sin compás vacío al final
    if not bars: res.update(ok=False, reason="sin compases completos"); return res
    runs = []                                    # [label, [bar steps]]
    for st, lb in bars:
        if runs and runs[-1][0] == lb: runs[-1][1].append(st)
        else: runs.append([lb, [st]])
    changed = True
    while changed and len(runs) > 1:
        changed = False
        for i, (lb, bs) in enumerate(runs):
            if len(bs) < min_seg:
                j = i - 1 if i > 0 else i + 1
                runs[j][1] = sorted(runs[j][1] + bs); del runs[i]; changed = True; break
        merged = []
        for lb, bs in runs:
            if merged and merged[-1][0] == lb: merged[-1][1] += bs
            else: merged.append([lb, list(bs)])
        runs = merged
    labs_idx = {l: [h for h in range(m.H) if m.label[h] == l] for l in m.labels_u}
    PL = {l: Ph[:, idx].sum(axis=1) for l, idx in labs_idx.items()}
    segs = []
    for i, (lb, bs) in enumerate(runs):
        s0 = bs[0] if i > 0 else 0
        s1 = runs[i + 1][1][0] if i + 1 < len(runs) else min(T, bs[-1] + int(round(2 * beats_of(lb))))
        segs.append({"start_beat": _fmt(s0 / 2), "end_beat": _fmt(s1 / 2), "meter": lb, "bars": len(bs),
                     "confidence": _fmt(PL[lb][s0:max(s1, s0 + 1)].mean())})
    tally = {}
    for s in segs: tally[s["meter"]] = tally.get(s["meter"], 0) + s["bars"]
    dom = max(tally, key=lambda k: (tally[k], -beats_of(k)))
    pk = (bars[0][0] / 2.0) % beats_of(runs[0][0]) if bars[0][0] > 0 else 0.0
    if pk < 0.25: pk = 0.0
    if len(segs) == 1: conf = post.get(dom, 0.0)
    else: conf = sum(s["confidence"] * s["bars"] for s in segs) / sum(s["bars"] for s in segs)
    downbeats = [_fmt(st / 2) for st, _ in bars]
    ev_ts = []
    if pk > 0: ev_ts.append([0.0, int(round(pk * 2)), 8])
    for i, s in enumerate(segs):
        n_, d_ = _parse(s["meter"])
        st = (bars[0][0] / 2.0 if i == 0 else s["start_beat"])
        ev_ts.append([_fmt(st if (i > 0 or pk > 0) else 0.0), n_, d_])
    res.update(ok=True, meter=dom, confidence=_fmt(conf),
               posterior={k: _fmt(v) for k, v in sorted(post.items(), key=lambda kv: -kv[1])},
               pickup_beats=_fmt(pk), pickup_phase_posterior=_fmt(pp.max()),
               segments=segs, has_change=len(segs) > 1, switch_gain_nats=_fmt(vs - vs0),
               downbeats=downbeats, ts_events=ev_ts, n_steps=int(T),
               chord_change_steps=int(c.sum()), tau=tau, penalty=penalty)
    return res

# ─────────────────────────────────────────────────────────────────────────────
#  Escritura del metadato
# ─────────────────────────────────────────────────────────────────────────────

def declared_ts(path):
    mid = mido.MidiFile(path); out = []
    for tr in mid.tracks:
        t = 0
        for m in tr:
            t += m.time
            if m.type == "time_signature": out.append((t / mid.ticks_per_beat, m.numerator, m.denominator))
    return sorted(out)

def write_ts(src, dst, events):
    """events: [(pulso, num, den)]. Reemplaza TODOS los time_signature sin mover notas."""
    mid = mido.MidiFile(src); tpb = mid.ticks_per_beat or 480
    absr = []
    for tr in mid.tracks:
        t = 0; ev = []
        for m in tr:
            t += m.time
            if m.type != "time_signature": ev.append((t, 1, m))
        absr.append(ev)
    tgt = next((i for i, tr in enumerate(mid.tracks) if any(m.type == "set_tempo" for m in tr)), 0)
    for b, n, d in events:
        absr[tgt].append((int(round(b * tpb)), 0, mido.MetaMessage("time_signature", numerator=n, denominator=d,
                                                                      clocks_per_click=24, notated_32nd_notes_per_beat=8)))
    absr[tgt].sort(key=lambda e: (e[0], e[1]))
    for tr, ev in zip(mid.tracks, absr):
        tr[:] = []; last = 0
        for t, _, m in ev:
            tr.append(m.copy(time=t - last)); last = t
    mid.save(dst)

def fix_events(res, single=False, pickup=True):
    segs = res["segments"]; ev = []
    pk = res["pickup_beats"] if pickup else 0.0
    first_down = float(res["downbeats"][0])
    if single:
        dom = res["meter"]; n, d = _parse(dom)
        if pk > 0: ev.append((0.0, int(round(pk * 2)), 8)); ev.append((first_down, n, d))
        else: ev.append((0.0, n, d))
        return ev
    for i, s in enumerate(segs):
        n, d = _parse(s["meter"])
        if i == 0:
            if pk > 0: ev.append((0.0, int(round(pk * 2)), 8)); ev.append((first_down, n, d))
            else: ev.append((0.0, n, d))
        else: ev.append((float(s["start_beat"]), n, d))
    return ev

# ─────────────────────────────────────────────────────────────────────────────
#  Generador sintético (verdad conocida)
# ─────────────────────────────────────────────────────────────────────────────

_QUAL = {0: (0, 4, 7), 5: (0, 4, 7), 7: (0, 4, 7), 9: (0, 3, 7), 2: (0, 3, 7), 4: (0, 3, 7)}
_PROGS = [[0, 5, 7, 0], [0, 9, 5, 7], [0, 7, 9, 5], [9, 5, 0, 7], [0, 2, 7, 0], [0, 5, 0, 7]]
_GROUPS = {"2/4": [(2,)], "3/4": [(3,)], "4/4": [(2, 2)], "5/4": [(3, 2), (2, 3)],
           "6/4": [(3, 3), (2, 2, 2)], "7/4": [(2, 2, 3), (3, 2, 2)], "6/8": ["c"]}
_PM = {"D": .92, "G": .75, "B": .70, "O": .35}
_VM = {"D": 100, "G": 90, "B": 80, "O": 68}

def gen_piece(rng, sections, style="full", pickup=0.0, harm=None):
    """sections: [(etiqueta, nº compases)]. style: full | harm | acc.
    -> (notas, verdad{segments,[(start_beat,label,bars)], pickup})."""
    key = int(rng.integers(12)); prog = _PROGS[int(rng.integers(len(_PROGS)))]
    harm = harm or ["bar", "bar", "mix", "two"][int(rng.integers(4))]
    bars = []; t = pickup; truth = []
    for lb, nb in sections:
        grp = _GROUPS[lb][int(rng.integers(len(_GROUPS[lb])))]; L = beats_of(lb)
        truth.append((t, lb, nb))
        for i in range(nb): bars.append((t, lb, grp, i)); t += L
    total = t
    lv0 = _levels(_GROUPS[sections[0][0]][0] if False else bars[0][2]); L0 = beats_of(bars[0][1])
    # eventos de acorde
    chev = []; ci = 0
    for bi, (b0, lb, grp, i) in enumerate(bars):
        L = beats_of(lb); lv = _levels(grp)
        ch_here = (harm in ("bar", "mix")) or (harm == "two" and bi % 2 == 0)
        if ch_here: chev.append(b0)
        if harm == "mix" and len(grp) > 1 and grp != "c" and rng.random() < 0.5 and lb != "6/8":
            chev.append(b0 + grp[0])
    chev = sorted(set(chev))
    def chord_at(tt):
        k = sum(1 for x in chev if x <= tt + 1e-9) - 1
        deg = 7 if k < 0 else prog[k % 4]
        q = _QUAL[deg if deg in _QUAL else 0]
        return (key + deg) % 12, [(key + deg + x) % 12 for x in q]
    notes = []
    def add(on, dur, p, v):
        on += rng.normal(0, 0.012)
        if on < 0: return
        notes.append(Note(float(on), float(max(dur, 0.1)), int(p), int(max(20, min(127, v + rng.integers(-5, 6))))))
    def placed(pc, lo, hi):
        p = lo + (pc - lo) % 12; return p if p <= hi else p - 12
    # ventanas de generación: incluye compás virtual previo si hay anacrusa
    spans = ([(pickup - beats_of(bars[0][1]), bars[0][1], bars[0][2], True)] if pickup > 0 else [])
    spans += [(b0, lb, grp, False) for b0, lb, grp, _ in bars]
    lastp = 72
    for b0, lb, grp, virt in spans:
        L = beats_of(lb); lv = _levels(grp); S = int(round(2 * L))
        if style in ("full", "acc"):
            ons = [k for k in range(S) if rng.random() < _PM[lv[k]]]
            for j, k in enumerate(ons):
                tt = b0 + k / 2; nxt = (ons[j + 1] if j + 1 < len(ons) else S) / 2 + b0
                dur = min(nxt - tt, 2.0) * (0.95 if rng.random() < .8 else .6)
                _, pcs = chord_at(tt)
                if rng.random() < 0.7: pc = pcs[int(rng.integers(3))]; p = placed(pc, 64, 81)
                else: p = int(np.clip(lastp + rng.choice([-2, -1, 1, 2]), 64, 81))
                lastp = p; add(tt, dur, p, _VM[lv[k]])
        if virt and style != "harm": continue
        if style == "full" and not virt:
            if rng.random() < 0.92:
                r, _ = chord_at(b0); add(b0, L * 0.9, placed(r, 36, 47), 100)
            for k in range(S):
                if lv[k] == "G" and rng.random() < 0.5:
                    r, _ = chord_at(b0 + k / 2); add(b0 + k / 2, 1.5, placed(r, 36, 47), 85)
        if style == "acc" and not virt:
            r, _ = chord_at(b0); add(b0, L * 0.9, placed(r, 36, 47), 100)
        if style == "harm":
            for k in range(0, S, 2):
                tt = b0 + k / 2; _, pcs = chord_at(tt)
                r = chord_at(tt)[0]
                for pc in pcs: add(tt, 0.9, placed(pc, 55, 68), 70)
        if style == "full" and not virt:
            for tc in chev:
                if b0 - 1e-9 <= tc < b0 + L - 1e-9:
                    nx = min([x for x in chev if x > tc] + [total])
                    _, pcs = chord_at(tc)
                    for pc in pcs: add(tc, (nx - tc) * 0.97, placed(pc, 55, 67), 62)
    notes.sort(key=lambda n: (n.on, n.pitch))
    return notes, {"segments": truth, "pickup": pickup, "style": style, "harm": harm}

def write_plain(path, notes, tpb=480):
    """MIDI sin time_signature (para no filtrar la verdad al metadato)."""
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb); tr = mido.MidiTrack(); mid.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
    ev = []
    for n in notes:
        ev.append((round(n.on * tpb), 1, n.pitch, n.vel)); ev.append((round(n.off * tpb), 0, n.pitch, 0))
    ev.sort(key=lambda e: (e[0], e[1])); last = 0
    for t, on, p, v in ev:
        tr.append(mido.Message("note_on" if on else "note_off", note=p, velocity=v, channel=0, time=t - last)); last = t
    mid.save(path)

SINGLES = ["2/4", "3/4", "4/4", "5/4", "6/4"]
EXTRA = ["7/4", "6/8"]
STYLES = ["full", "harm", "acc"]
CHANGES = [("4/4", "3/4"), ("3/4", "4/4"), ("4/4", "5/4"), ("5/4", "4/4"), ("2/4", "3/4"), ("3/4", "2/4")]

def build_suite(d, seed, per_cell=4, nbars=14, sec_bars=10):
    rng = np.random.default_rng(seed); suite = []; k = 0
    def mk(kind, secs, style, pk):
        nonlocal k
        notes, tr = gen_piece(rng, secs, style, pk)
        p = os.path.join(d, f"{kind}_{k:03d}.mid"); k += 1; write_plain(p, notes)
        suite.append(dict(path=p, kind=kind, truth=tr, style=style, label=secs[0][0], pickup=pk))
    for lb in SINGLES + EXTRA:
        for st in (STYLES if lb in SINGLES else ["full"]):
            for i in range(per_cell):
                pk = 0.0 if i % 2 == 0 else float(rng.choice([0.5, 1.0, beats_of(lb) - 1.0]))
                mk("single" if lb in SINGLES else "extra", [(lb, nbars)], st, pk)
    for a, b in CHANGES:
        for st in ("full", "harm"):
            for i in range(max(2, per_cell // 2)):
                mk("change", [(a, sec_bars), (b, sec_bars)], st, 0.0 if i % 2 == 0 else 1.0)
    return suite

def _mm(path):
    try:
        import midi_meter
        r = midi_meter.infer_meter(path)
        return r.get("inferred") if r.get("ok") else None
    except Exception:
        return None

def _mm_ok():
    try:
        import midi_meter; return True
    except Exception:
        return False

def eval_suite(suite, tau=TAU, penalty=PENALTY, with_mm=True):
    rows = []
    for it in suite:
        t0 = time.time(); r = analyze(it["path"], tau=tau, penalty=penalty); dt = time.time() - t0
        row = dict(it=it, r=r, dt=dt)
        row["mm"] = _mm(it["path"]) if with_mm else None
        truth = it["truth"]["segments"]
        if it["kind"] in ("single", "extra"):
            row["hit"] = bool(r.get("ok") and r["meter"] == truth[0][1])
            row["mm_hit"] = (row["mm"] == truth[0][1]) if with_mm else None
            row["pk_hit"] = bool(r.get("ok") and abs(r["pickup_beats"] - it["pickup"]) < 0.26)
        else:
            ok = bool(r.get("ok") and len(r["segments"]) == 2 and
                      [s["meter"] for s in r["segments"]] == [truth[0][1], truth[1][1]])
            berr = abs(r["segments"][1]["start_beat"] - truth[1][0]) if ok else None
            row["hit"] = bool(ok and berr <= 1.0); row["berr"] = berr
            row["mm_hit"] = False      # midi_meter solo emite un compás
            row["mm_first"] = (row["mm"] == truth[0][1]) if with_mm else None
        rows.append(row)
    return rows

def _acc(rows, f, key="hit"):
    s = [r[key] for r in rows if f(r)]
    return (sum(s) / len(s), len(s)) if s else (float("nan"), 0)

def print_table(rows, with_mm=True):
    print("\n  ── Piezas de un solo compás (acierto del compás dominante) ──")
    print(f"  {'compás':8s}{'estilo':8s}{'n':>4s}{'HMM':>8s}{'midi_meter':>12s}")
    for lb in SINGLES:
        for st in STYLES:
            f = lambda r: r["it"]["kind"] == "single" and r["it"]["label"] == lb and r["it"]["style"] == st
            a, n = _acc(rows, f); b, _ = _acc(rows, f, "mm_hit")
            print(f"  {lb:8s}{st:8s}{n:4d}{a*100:7.0f}%{(b*100 if with_mm else float('nan')):11.0f}%")
    for lb in EXTRA:
        f = lambda r: r["it"]["kind"] == "extra" and r["it"]["label"] == lb
        a, n = _acc(rows, f); print(f"  {lb:8s}{'full':8s}{n:4d}{a*100:7.0f}%{'   (n/d: fuera de sus hipótesis)':>12s}")
    print("\n  ── Resumen por estilo (solo compases comunes 2/4..6/4) ──")
    for st, nm in (("full", "full (acentos+acordes)"), ("harm", "harm (solo acordes)"), ("acc", "acc (solo acentos)")):
        f = lambda r: r["it"]["kind"] == "single" and r["it"]["style"] == st
        a, n = _acc(rows, f); b, _ = _acc(rows, f, "mm_hit")
        print(f"  {nm:26s} n={n:3d}  HMM {a*100:5.1f}%   midi_meter {b*100:5.1f}%")
    f = lambda r: r["it"]["kind"] == "single"
    a, n = _acc(rows, f); b, _ = _acc(rows, f, "mm_hit")
    print(f"  {'TOTAL':26s} n={n:3d}  HMM {a*100:5.1f}%   midi_meter {b*100:5.1f}%")
    f = lambda r: r["it"]["kind"] == "single" and r["it"]["pickup"] > 0
    a, n = _acc(rows, f, "pk_hit"); print(f"  anacrusa (con pickup) n={n}: fase HMM correcta {a*100:.0f}%")
    f = lambda r: r["it"]["kind"] == "single" and r["it"]["pickup"] == 0
    a, n = _acc(rows, f, "pk_hit"); print(f"  sin anacrusa n={n}: fase 0 correcta {a*100:.0f}%")
    print("\n  ── Cambio de compás a mitad de pieza ──")
    print(f"  {'cambio':10s}{'n':>4s}{'HMM (2 segm.+frontera ±1 pulso)':>34s}{'midi_meter':>12s}")
    for a_, b_ in CHANGES:
        f = lambda r: r["it"]["kind"] == "change" and r["it"]["truth"]["segments"][0][1] == a_ and r["it"]["truth"]["segments"][1][1] == b_
        x, n = _acc(rows, f)
        print(f"  {a_+'→'+b_:10s}{n:4d}{x*100:33.0f}%{0:11.0f}%")
    f = lambda r: r["it"]["kind"] == "change"
    x, n = _acc(rows, f)
    be = [r["berr"] for r in rows if f(r) and r.get("berr") is not None]
    print(f"  {'TOTAL':10s}{n:4d}{x*100:33.0f}%{0:11.0f}%   error medio de frontera {np.mean(be) if be else float('nan'):.2f} pulsos")
    # falsos positivos de cambio en piezas de compás único
    fp = [r for r in rows if r["it"]["kind"] in ("single", "extra") and r["r"].get("ok") and r["r"]["has_change"]]
    ns = sum(1 for r in rows if r["it"]["kind"] in ("single", "extra"))
    print(f"  falsos cambios en piezas de compás único: {len(fp)}/{ns}")
    print(f"  tiempo medio de análisis: {np.mean([r['dt'] for r in rows]):.2f} s/pieza")

def calibration(rows):
    s = [r for r in rows if r["it"]["kind"] == "single" and r["r"].get("ok")]
    hits = [r["r"]["confidence"] for r in s if r["hit"]]; miss = [r["r"]["confidence"] for r in s if not r["hit"]]
    acc = len(hits) / max(1, len(s)); mc = float(np.mean([r["r"]["confidence"] for r in s])) if s else float("nan")
    return acc, mc, (np.mean(hits) if hits else float("nan")), (np.mean(miss) if miss else float("nan")), len(miss)

# ─────────────────────────────────────────────────────────────────────────────
#  Subcomandos
# ─────────────────────────────────────────────────────────────────────────────

def _labels(a):
    return [x.strip() for x in a.candidates.split(",")] if getattr(a, "candidates", None) else None

def cmd_infer(a):
    r = analyze(a.midi, tau=a.tau, penalty=a.penalty, min_seg=a.min_seg, labels=_labels(a))
    if a.json:
        txt = json.dumps(r, indent=1, ensure_ascii=False)
        if a.json == "-": print(txt)
        else: open(a.json, "w", encoding="utf-8").write(txt); print(f"[OK] JSON → {a.json}")
        return 0 if r.get("ok") else 1
    if not r.get("ok"): print("No se pudo inferir:", r.get("reason")); return 1
    print(f"Compás dominante: {r['meter']}   confianza {r['confidence']:.2f}   (anacrusa {r['pickup_beats']} pulsos, "
          f"prob. de fase {r['pickup_phase_posterior']:.2f})")
    print("Posterior por hipótesis (modelo de compás único):")
    for k, v in r["posterior"].items(): print(f"  {k:5s} {v:6.3f}")
    print("Segmentos:")
    for s in r["segments"]:
        print(f"  pulsos {s['start_beat']:7.1f}–{s['end_beat']:7.1f}  {s['meter']:4s} {s['bars']:3d} compases  conf {s['confidence']:.2f}")
    print(f"Ganancia de conmutar vs compás único: {r['switch_gain_nats']:.1f} nats · cambios de acorde vistos: {r['chord_change_steps']}")
    print("Para score_layers:  --meter", r["meter"])
    return 0

def cmd_fix(a):
    r = analyze(a.midi, tau=a.tau, penalty=a.penalty, min_seg=a.min_seg, labels=_labels(a))
    if not r.get("ok"): print("No se pudo inferir:", r.get("reason")); return 1
    decl = declared_ts(a.midi); dst = a.midi if a.inplace else a.output
    if not dst: die("indica -o SALIDA o --inplace")
    ev = fix_events(r, single=a.single, pickup=not a.no_pickup)
    same = (len(decl) == 1 and len(ev) == 1 and (decl[0][1], decl[0][2]) == (ev[0][1], ev[0][2]))
    if not a.force and r["confidence"] < a.min_conf:
        print(f"Confianza {r['confidence']:.2f} < {a.min_conf}: no se toca (usa --force)."); return 2
    if same and not a.force: print(f"El compás declarado {decl[0][1]}/{decl[0][2]} ya coincide: sin cambios."); return 0
    write_ts(a.midi, dst, ev)
    print(f"[OK] declarado {decl or 'ninguno'} → {[(b, n, d) for b, n, d in ev]}  escrito en {dst}")
    return 0

def cmd_compare(a):
    if not _mm_ok(): print("midi_meter no importable: solo se muestra el HMM")
    with tempfile.TemporaryDirectory() as d:
        suite = build_suite(d, a.seed, a.per_cell)
        rows = eval_suite(suite, with_mm=_mm_ok())
        print_table(rows, _mm_ok())
        acc, mc, ch, cm, nm = calibration(rows)
        print(f"\n  calibración (compás único): acierto {acc:.2f} · confianza media {mc:.2f} · "
              f"en aciertos {ch:.2f} · en fallos {cm:.2f} (n={nm})")
    return 0

def cmd_selftest(a):
    ok = True
    def check(c, msg):
        nonlocal ok; print(("  ✔ " if c else "  ✘ ") + msg); ok &= bool(c)
    with tempfile.TemporaryDirectory() as d:
        suite = build_suite(d, 7, per_cell=4)
        mm = _mm_ok()
        rows = eval_suite(suite, with_mm=mm)
        print_table(rows, mm)
        singles = [r for r in rows if r["it"]["kind"] == "single"]
        tot, _ = _acc(rows, lambda r: r["it"]["kind"] == "single")
        chd = lambda r: r["it"]["kind"] == "single" and r["it"]["style"] in ("full", "harm")
        a_h, _ = _acc(rows, chd); a_m, _ = _acc(rows, chd, "mm_hit")
        ch_acc, _ = _acc(rows, lambda r: r["it"]["kind"] == "change")
        pk_acc, _ = _acc(rows, lambda r: r["it"]["kind"] == "single" and r["it"]["pickup"] > 0, "pk_hit")
        print()
        check(tot >= 0.80, f"acierto global compás único {tot*100:.1f}% (≥ 80%)")
        if mm: check(a_h >= a_m, f"piezas con acordes (full+harm): HMM {a_h*100:.1f}% ≥ midi_meter {a_m*100:.1f}%")
        check(ch_acc >= 0.60, f"detección de cambio de compás {ch_acc*100:.1f}% (≥ 60%; midi_meter: 0% por diseño)")
        check(pk_acc >= 0.70, f"fase de anacrusa correcta {pk_acc*100:.1f}% (≥ 70%)")
        fp = sum(1 for r in rows if r["it"]["kind"] in ("single", "extra") and r["r"].get("ok") and r["r"]["has_change"])
        check(fp <= 0.15 * sum(1 for r in rows if r["it"]["kind"] in ("single", "extra")), f"falsos cambios {fp} (≤ 15%)")
        acc, mc, ch, cm, nm = calibration(rows)
        print(f"  calibración: acierto {acc:.3f} · confianza media {mc:.3f} · aciertos {ch:.3f} · fallos {cm:.3f}")
        check(abs(mc - acc) <= 0.12, f"|confianza media − acierto| = {abs(mc-acc):.3f} ≤ 0.12")
        if nm: check(cm < ch, "confianza en fallos < confianza en aciertos")
        # fix: no mueve notas, reescribe metadato
        it = next(r["it"] for r in rows if r["it"]["kind"] == "change" and r["it"]["style"] == "full")
        out = os.path.join(d, "fixed.mid"); res = analyze(it["path"])
        write_ts(it["path"], out, fix_events(res))
        n0 = [(round(n.on, 4), round(n.dur, 4), n.pitch) for n in read_notes(it["path"])["notes"]]
        n1 = [(round(n.on, 4), round(n.dur, 4), n.pitch) for n in read_notes(out)["notes"]]
        check(n0 == n1, f"fix conserva las {len(n0)} notas sin moverlas")
        dec = declared_ts(out)
        check(len(dec) >= 2, f"fix escribe {len(dec)} time_signature: {[(round(b,1),n,dd) for b,n,dd in dec]}")
        try:
            import score_layers
            M = score_layers.Meter([tuple(e) for e in res["ts_events"]], max(n.off for n in read_notes(it["path"])["notes"]))
            sset = set(round(float(x), 2) for x in M.starts)
            miss = [x for x in res["downbeats"] if round(x, 2) not in sset]
            check(not miss, f"score_layers.Meter acepta ts_events y coinciden los {len(res['downbeats'])} downbeats")
        except ImportError:
            print("  · score_layers no importable: salto la comprobación de compatibilidad")
        e = analyze(os.path.join(d, "no.mid")) if False else None
    print("  SELFTEST OK" if ok else "  SELFTEST FALLÓ")
    return 0 if ok else 1

def build_parser():
    ap = argparse.ArgumentParser(prog="meter_hmm.py", description="Compás/fase/cambios de compás por HMM.")
    sp = ap.add_subparsers(dest="cmd", required=True)
    def common(p):
        p.add_argument("--candidates", help="p.ej. 3/4,4/4,6/8")
        p.add_argument("--tau", type=float, default=TAU)
        p.add_argument("--penalty", type=float, default=PENALTY)
        p.add_argument("--min-seg", type=int, default=2)
    p = sp.add_parser("infer", help="Posterior, segmentos y anacrusa"); p.add_argument("midi")
    p.add_argument("--json", help="FICHERO o '-'"); common(p); p.set_defaults(f=cmd_infer)
    p = sp.add_parser("fix", help="Reescribe time_signature sin mover notas"); p.add_argument("midi")
    p.add_argument("-o", "--output"); p.add_argument("--inplace", action="store_true")
    p.add_argument("--min-conf", type=float, default=0.6); p.add_argument("--force", action="store_true")
    p.add_argument("--single", action="store_true"); p.add_argument("--no-pickup", action="store_true")
    common(p); p.set_defaults(f=cmd_fix)
    p = sp.add_parser("compare", help="HMM vs midi_meter sobre un conjunto sintético")
    p.add_argument("--seed", type=int, default=11); p.add_argument("--per-cell", type=int, default=4)
    p.set_defaults(f=cmd_compare)
    p = sp.add_parser("selftest", help="Piezas sintéticas con verdad conocida"); p.set_defaults(f=cmd_selftest)
    return ap

def main(argv=None):
    a = build_parser().parse_args(argv)
    sys.exit(a.f(a))

if __name__ == "__main__":
    main()
