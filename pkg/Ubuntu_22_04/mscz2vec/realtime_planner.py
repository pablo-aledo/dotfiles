#!/usr/bin/env python3
"""
realtime_planner.py — Realtime Planner: PLANIFICACIÓN en horizonte deslizante,
FACTOR ORACLE y SORPRESA OBJETIVO para generación en tiempo (casi) real
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
markov_realtime.py y jev_realtime.py muestrean paso a paso: cada compás se
decide sin mirar lo que viene (su «lookahead» es solo de programación de
eventos MIDI). Así no pueden llegar a una cadencia marcada, ni seguir una
curva de tensión que exige preparar el registro/armonía con antelación, ni
mantener un nivel de predictibilidad. Este módulo añade tres técnicas
offline-simulables (sin hardware; salida .mid):

 (a) PLANIFICACIÓN (MPC / «random shooting» con pesos): en cada compás, N
     partículas simulan H compases con un proposal markoviano propio por
     grados/acordes; se ponderan con potenciales (curva de tensión objetivo
     por compás, cadencia V→I en los compases marcados, sorpresa objetivo) y
     se EJECUTA SOLO el primer compás de la partícula elegida. Presupuesto
     --budget-ms por compás: las partículas se simulan hasta agotarlo
     (mín. 4) → degradación elegante (menos partículas, peor ajuste).
 (b) FACTOR ORACLE (Allauzen–Crochemore–Raffinot, construcción ONLINE con
     enlaces de sufijo) sobre símbolos (nota = intervalo+duración, o compás
     cuantizado). Navegación tipo OMax/Somax: con prob. p se sigue el hilo
     (transición hacia delante) y con 1−p se salta a un estado con sufijo
     común (≥ --min-ctx símbolos) vía enlaces de sufijo y sus inversos.
     Transposición: los símbolos de nota son intervalos (invariantes) y al
     saltar se recoloca la altura para continuar desde la última nota emitida.
 (c) SORPRESA OBJETIVO: n-grama online (orden ≤3, descuento absoluto
     interpolado) estima P(evento); se muestrea con temperatura τ y un
     controlador PI (integral con anti-windup) ajusta log τ para que la
     sorpresa media (bits/nota) siga --surprise-target («fader de
     predictibilidad» medible).

Modos de uso
  plan     --bars 16 --curve "0:.2,6:.85,15:.2" --cadences 7,15
           [--particles 64 --horizon 3 --seeds 5 --budget-ms 0
            --surprise-target B] -o plan.mid
  oracle   in.mid -o out.mid [--notes 64] [--p 0.8] [--min-ctx 2]
           [--symbols note|bar] [--transpose 1] [--seed 1]
  surprise --target 3.0 [--notes 400] [--corpus in.mid] -o out.mid
  live     --bars 16 --bpm 120 --budget-ms 30 [--realtime]
           [--particle-cost-ms 0] -o live.mid
  selftest
Importable: Key, Planner, FactorOracle, OracleNavigator, NGram, SurpriseFader.
Solo mido + numpy (vía mu_core).

Limitaciones honestas
  · El «proposal» es un juguete markoviano (acordes funcionales + paseo por la
    escala); la tensión es una heurística propia 0-1 (armonía, notas ajenas,
    registro, densidad, saltos) SIN validar con oyentes. Planificar solo
    optimiza ESA medida.
  · Las partículas se simulan sin actualizar el n-grama (aproximación) y el
    presupuesto se mide en tiempo real de CPU: las latencias dependen de la
    máquina y del intérprete (Python puro).
  · El factor oracle es un sobre-aceptor (reconoce algo más que los factores);
    lrs se calcula exactamente por DP O(n²) vectorizada (no por el truco
    lineal) por fiabilidad; el sufijo es el del algoritmo online.
  · La sorpresa se mide con el MISMO tipo de modelo que genera: es
    consistencia interna, no percepción humana.
"""
import argparse, math, os, random, sys, time
import numpy as np
from mu_core import read_notes, write_notes, Note, skyline, die

# ════════════════════════════════════════════════════════════════════════════
#  Tonalidad, proposal markoviano y tensión
# ════════════════════════════════════════════════════════════════════════════
MAJ = [0, 2, 4, 5, 7, 9, 11]
MIN = [0, 2, 3, 5, 7, 8, 11]          # menor armónica
LO_D, HI_D = -2, 11                    # rango de grados de la melodía
HARM_T = [0.0, 0.5, 0.3, 0.4, 0.85, 0.25, 0.7]   # tensión armónica por grado de la fundamental
TRANS = {0: {3: .25, 4: .25, 5: .2, 1: .15, 0: .1, 2: .05},
         1: {4: .6, 0: .1, 3: .1, 1: .1, 5: .1},
         2: {5: .4, 3: .3, 1: .2, 4: .1},
         3: {4: .35, 0: .2, 1: .2, 3: .1, 5: .15},
         4: {0: .5, 5: .2, 3: .15, 4: .1, 2: .05},
         5: {1: .3, 3: .35, 4: .15, 0: .1, 5: .1}}
TRANS_L = {k: (list(v.keys()), list(v.values())) for k, v in TRANS.items()}
PATTERNS = [[2, 2], [1, 1, 1, 1], [1.5, .5, 1, .5, .5], [.5] * 8, [1, .5, .5, 1, 1], [2, 1, 1], [1, 1, .5, .5, .5, .5]]
PMIN, PMAX = 57, 79

class Key:
    def __init__(s, tonic=0, mode=0):
        s.tonic, s.mode = tonic % 12, mode
        s.sc = MIN if mode else MAJ
        s.ct = [frozenset(s.pitch(r + k) % 12 for k in (0, 2, 4)) for r in range(7)]
        s.pit = {d: s.pitch(d) for d in range(LO_D - 8, HI_D + 9)}
        s.root_pc = [s.pitch(r) % 12 for r in range(7)]
    def pitch(s, d): return 60 + s.tonic + 12 * (d // 7) + s.sc[d % 7]
    def chord_of_bass_pc(s, pc):
        return s.root_pc.index(pc) if pc in s.root_pc else 0
    @staticmethod
    def parse(txt):
        names = {"C": 0, "C#": 1, "Db": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "Ab": 8, "A": 9, "Bb": 10, "B": 11}
        mode = 1 if txt.endswith("m") else 0
        return Key(names[txt[:-1] if mode else txt], mode)

def bar_tension(chord, notes, key):
    """Tensión 0-1 de un compás: notes = [(on, dur, pitch)], chord = grado de la fundamental."""
    ct = key.ct[chord]
    tot = sum(n[1] for n in notes) or 1.0
    nct = sum(n[1] for n in notes if n[2] % 12 not in ct) / tot
    reg = min(1.0, max(0.0, (sum(n[2] for n in notes) / len(notes) - PMIN) / (PMAX - PMIN)))
    dens = min(1.0, max(0.0, (len(notes) - 2) / 6.0))
    leap = 0.0
    if len(notes) > 1:
        leap = sum(1 for a, b in zip(notes, notes[1:]) if abs(b[2] - a[2]) > 4) / (len(notes) - 1)
    t = 0.30 * HARM_T[chord] + 0.25 * min(nct / 0.5, 1) + 0.20 * reg + 0.15 * dens + 0.10 * min(leap / 0.5, 1)
    return min(1.0, max(0.0, t))

def cadence_ok(prev_chord, chord, first_pitch, key):
    return prev_chord == 4 and chord == 0 and first_pitch % 12 in key.ct[0]

def _nearest_ct(key, chord, d):
    cts = {chord % 7, (chord + 2) % 7, (chord + 4) % 7}
    for off in (0, 1, -1, 2, -2, 3, -3):
        if (d + off) % 7 in cts and LO_D <= d + off <= HI_D:
            return d + off
    return d

# estado: (acorde, grado, centro_registro, ctx_eventos(2), altura_previa)
def init_state(key):
    return (0, 7, 5, (), key.pit[7])

class Proposal:
    """Proposal markoviano: acorde funcional, centro de registro con inercia, patrón rítmico
    y probabilidad de nota ajena ρ muestreados por compás; notas por pasos hacia el centro."""
    def __init__(self, key): self.key = key
    def sample_bar(self, rng, st, model=None):
        key = self.key
        chord_prev, d, centre, ctx, lastp = st
        ks, ws = TRANS_L[chord_prev]
        chord = rng.choices(ks, ws)[0]
        centre = min(9, max(0, centre + rng.choice((-2, -1, -1, 0, 0, 1, 1, 2))))
        pat = rng.choice(PATTERNS)
        rho = rng.random() * 0.6
        leapy = rng.random() * 0.3
        notes, t, bits = [], 0.0, 0.0
        pit = key.pit
        for dur in pat:
            strong = (t % 2.0) == 0.0
            r = rng.random()
            if r < leapy: step = rng.choice((-4, -3, 3, 4))
            elif r < leapy + 0.3: step = 1 if centre > d else (-1 if centre < d else rng.choice((-1, 1)))
            else: step = rng.choice((-2, -1, -1, 0, 1, 1, 2))
            nd = min(HI_D, max(LO_D, d + step))
            if rng.random() > rho * (0.4 if strong else 1.0):
                nd = _nearest_ct(key, chord, nd)
            p = pit[nd]
            notes.append((t, dur, p))
            if model is not None:
                idx = ev_index(p - lastp, dur)
                bits -= math.log2(model.prob(ctx, idx))
                ctx = (ctx + (idx,))[-2:]
            lastp, d, t = p, nd, t + dur
        return (chord, notes, bits / len(notes)), (chord, d, centre, ctx, lastp)

# ════════════════════════════════════════════════════════════════════════════
#  n-grama online con descuento absoluto interpolado (orden ≤ 3)
# ════════════════════════════════════════════════════════════════════════════
DURS = (0.5, 1.0, 2.0)
IVMAX = 9
V = (2 * IVMAX + 1) * len(DURS)

def ev_index(interval, dur):
    iv = max(-IVMAX, min(IVMAX, int(interval)))
    di = min(range(len(DURS)), key=lambda i: abs(DURS[i] - dur))
    return (iv + IVMAX) * len(DURS) + di

def ev_decode(idx): return idx // len(DURS) - IVMAX, DURS[idx % len(DURS)]

class NGram:
    def __init__(self, order=3, D=0.75, V_=V):
        self.order, self.D, self.V = min(order, 3), D, V_
        self.c = {}      # ctx(tuple) -> [vector de cuentas, N, T]
    def update(self, ctx, idx):
        for k in range(0, self.order):
            if k > len(ctx): break
            key = tuple(ctx[len(ctx) - k:]) if k else ()
            row = self.c.get(key)
            if row is None: row = self.c[key] = [np.zeros(self.V), 0, 0]
            if row[0][idx] == 0: row[2] += 1
            row[0][idx] += 1; row[1] += 1
    def prob(self, ctx, idx):
        p = 1.0 / self.V
        for k in range(1, self.order):
            if k > len(ctx): break
            row = self.c.get(tuple(ctx[len(ctx) - k:]))
            if row and row[1] > 0:
                p = (max(row[0][idx] - self.D, 0.0) + self.D * row[2] * p) / row[1]
        return p
    def dist(self, ctx):
        p = np.full(self.V, 1.0 / self.V)
        for k in range(1, self.order):
            if k > len(ctx): break
            row = self.c.get(tuple(ctx[len(ctx) - k:]))
            if row and row[1] > 0:
                p = (np.maximum(row[0] - self.D, 0.0) + self.D * row[2] * p) / row[1]
        return p

# ════════════════════════════════════════════════════════════════════════════
#  (a) Planificador MPC con partículas
# ════════════════════════════════════════════════════════════════════════════
def parse_curve(txt):
    pts = sorted((float(a), float(b)) for a, b in (p.split(":") for p in txt.split(",")))
    return pts

def curve_at(pts, b):
    if b <= pts[0][0]: return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if b <= x1: return y0 + (y1 - y0) * (b - x0) / max(x1 - x0, 1e-9)
    return pts[-1][1]

class Planner:
    def __init__(self, key, nbars, curve, cadences=(), particles=64, horizon=3, mode="plan",
                 beta=1.0, sigma=0.15, budget_ms=0.0, surprise_target=None, sigma_s=1.0,
                 select="best", particle_cost_ms=0.0, seed=0, model=None):
        self.key, self.nbars, self.curve = key, nbars, curve
        self.cad = set(cadences)
        self.N = particles
        self.H = {"none": 1, "greedy": 1}.get(mode, horizon)
        if mode == "none": self.N = 1
        self.mode, self.beta, self.sigma = mode, beta, sigma
        self.budget_ms, self.st_target, self.sigma_s = budget_ms, surprise_target, sigma_s
        self.select, self.pcost = select, particle_cost_ms
        self.rng = random.Random(seed)
        self.prop = Proposal(key)
        self.model = model if model is not None else (NGram() if surprise_target is not None else None)
        self.state = init_state(key)
        self.bars, self.lat_ms, self.n_used = [], [], []

    def _potential(self, a, h, prev_chord, bar):
        """log-potencial de una barra simulada en el compás absoluto a."""
        chord, notes, bits = bar
        lw = -((bar_tension(chord, notes, self.key) - curve_at(self.curve, a)) ** 2) / (2 * self.sigma ** 2)
        if (a + 1) in self.cad and chord == 4: lw += 2.0
        if a in self.cad and cadence_ok(prev_chord, chord, notes[0][2], self.key): lw += 4.0
        if self.st_target is not None:
            lw -= (bits - self.st_target) ** 2 / (2 * self.sigma_s ** 2)
        return lw

    def step(self, b):
        """Un paso MPC: G primeros compases candidatos × M rollouts de H−1 compases futuros.
        Valor del candidato = potencial exacto del 1.º compás + log-media-exp de los futuros
        (evita que un solo rollout afortunado decida el primer compás). Se ejecuta SOLO el 1.º."""
        t0 = time.perf_counter()
        H = min(self.H, self.nbars - b)
        if H <= 1: G, M = self.N, 1
        else: G = max(1, int(round(math.sqrt(self.N)))); M = max(1, self.N // G)
        cands, scores, used = [], [], 0
        for g in range(G):
            bar0, s1 = self.prop.sample_bar(self.rng, self.state, self.model)
            lw0 = self._potential(b, 0, self.state[0], bar0)
            fut = []
            for m in range(M if H > 1 else 1):
                s, lw, prev_chord = s1, 0.0, bar0[0]
                for h in range(1, H):
                    bar, s2 = self.prop.sample_bar(self.rng, s, self.model)
                    lw += (0.9 ** h) * self._potential(b + h, h, prev_chord, bar)
                    prev_chord = bar[0]; s = s2
                fut.append(lw); used += 1
                if self.pcost > 0:
                    te = time.perf_counter() + self.pcost / 1000.0
                    while time.perf_counter() < te: pass
                if self.budget_ms > 0 and (time.perf_counter() - t0) * 1000 > 0.85 * self.budget_ms:
                    break
            f = np.array(fut); fm = f.max() + math.log(np.exp(f - f.max()).mean())
            cands.append((bar0, s1)); scores.append(self.beta * (lw0 + (fm if H > 1 else 0.0)))
            if self.budget_ms > 0 and (time.perf_counter() - t0) * 1000 > 0.85 * self.budget_ms:
                break
        if self.select == "best" or self.mode == "none":
            i = int(np.argmax(scores))
        else:
            w = np.exp(np.array(scores) - max(scores)); i = int(self.rng.choices(range(len(w)), w)[0])
        bar, new_state = cands[i]
        if self.model is not None:
            ctx, pl = self.state[3], self.state[4]
            for (_, dur, p) in bar[1]:
                idx = ev_index(p - pl, dur); self.model.update(ctx, idx); ctx = (ctx + (idx,))[-2:]; pl = p
        self.state = new_state
        self.bars.append(bar)
        self.lat_ms.append((time.perf_counter() - t0) * 1000); self.n_used.append(used)
        return bar

    def run(self):
        for b in range(self.nbars): self.step(b)
        return self.bars

def bars_to_notes(bars, key, nbar_beats=4.0):
    mel, bass, chords = [], [], []
    for b, (chord, notes, _) in enumerate(bars):
        for (t, dur, p) in notes: mel.append(Note(b * nbar_beats + t, dur * 0.95, p, 85))
        bass.append(Note(b * nbar_beats, nbar_beats, 36 + key.root_pc[chord], 75))
        for k in (0, 2, 4):
            pc = key.pitch(chord + k) % 12
            chords.append(Note(b * nbar_beats, nbar_beats, 48 + (pc - 48) % 12, 50))
    return mel, bass, chords

def measure(mel, bass, key, nbars, curve, cadences):
    """Mide DESDE LAS NOTAS: tensión por compás y cadencias logradas."""
    errs, tens = [], []
    chords = []
    for b in range(nbars):
        bn = [(n.on - b * 4.0, n.dur, n.pitch) for n in mel if b * 4.0 <= n.on < (b + 1) * 4.0 - 1e-6]
        bs = [n for n in bass if abs(n.on - b * 4.0) < 1e-6]
        ch = key.chord_of_bass_pc(bs[0].pitch % 12) if bs else 0
        chords.append(ch)
        t = bar_tension(ch, bn, key) if bn else 0.0
        tens.append(t); errs.append(abs(t - curve_at(curve, b)))
    ok = 0
    for m in cadences:
        if m < 1 or m >= nbars: continue
        bn = sorted((n for n in mel if m * 4.0 <= n.on < (m + 1) * 4.0), key=lambda n: n.on)
        ok += int(bool(bn) and cadence_ok(chords[m - 1], chords[m], bn[0].pitch, key))
    nc = len([m for m in cadences if 1 <= m < nbars])
    return float(np.mean(errs)), (ok / nc if nc else float("nan")), tens

def run_plan(key, nbars, curve, cadences, seed, **kw):
    pl = Planner(key, nbars, curve, cadences, seed=seed, **kw)
    bars = pl.run()
    mel, bass, ch = bars_to_notes(bars, key)
    e, c, tens = measure(mel, bass, key, nbars, curve, cadences)
    return dict(err=e, cad=c, mel=mel, bass=bass, chords=ch, tens=tens, planner=pl)

# ════════════════════════════════════════════════════════════════════════════
#  (b) Factor Oracle online + navegación
# ════════════════════════════════════════════════════════════════════════════
class FactorOracle:
    def __init__(self):
        self.T = [None]; self.trans = [{}]; self.S = [-1]; self.lrs = [0]; self.rev = {}
        self._cs = np.zeros(1, dtype=np.int32); self._arr = []
    @property
    def n(self): return len(self.T) - 1
    def add(self, sym):
        m = self.n
        self.T.append(sym); self.trans.append({}); self.trans[m][sym] = m + 1
        k = self.S[m]
        while k > -1 and sym not in self.trans[k]:
            self.trans[k][sym] = m + 1; k = self.S[k]
        s = 0 if k == -1 else self.trans[k][sym]
        self.S.append(s); self.rev.setdefault(s, []).append(m + 1)
        # lrs exacta: sufijo común más largo con prefijos anteriores (DP vectorizada)
        code = self._code(sym)
        self._arr.append(code)
        arr = np.array(self._arr, dtype=np.int64)
        new = np.zeros(m + 2, dtype=np.int32)
        eq = arr == code
        new[1:] = np.where(eq, self._cs[:m + 1] + 1, 0)
        self.lrs.append(int(new[1:m + 1].max()) if m >= 1 else 0)
        self._cs = new
    _codes = None
    def _code(self, sym):
        if self._codes is None: self._codes = {}
        return self._codes.setdefault(sym, len(self._codes))
    def accepts(self, word):
        q = 0
        for c in word:
            q = self.trans[q].get(c)
            if q is None: return False
        return True
    def candidates(self, i, min_ctx):
        """estados j≠i con sufijo común ≥ min_ctx con i y j<n (existe T[j+1]) -> {j: long. común}"""
        out, n = {}, self.n
        q, cur = self.S[i], self.lrs[i]
        while q > 0 and cur >= min_ctx:
            if q < n and q != i: out[q] = max(out.get(q, 0), cur)
            for ch in self.rev.get(q, ()):
                com = min(cur, self.lrs[ch])
                if ch != i and ch < n and com >= min_ctx: out[ch] = max(out.get(ch, 0), com)
            cur = min(cur, self.lrs[q]); q = self.S[q]
        return out

class OracleNavigator:
    """Genera una sucesión de estados: sigue el hilo con prob. p; si no, salta por sufijo común."""
    def __init__(self, fo, p=0.8, min_ctx=2, recent=8, rng=None):
        self.fo, self.p, self.min_ctx, self.recent = fo, p, min_ctx, recent
        self.rng = rng or random.Random(0)
    def generate(self, n_out, start=0):
        fo, rng = self.fo, self.rng
        i, seq, jumps = start, [], 0
        for _ in range(n_out):
            nxt, jumped = None, False
            if i < fo.n and rng.random() < self.p: nxt = i + 1
            else:
                for mc in (self.min_ctx, max(1, self.min_ctx - 1), 0):
                    cand = fo.candidates(i, mc) if mc > 0 else {}
                    if cand: break
                if cand:
                    ws = []
                    for j, com in cand.items():
                        w = float(com)
                        if (j + 1) in seq[-self.recent:]: w *= 0.05
                        ws.append(w)
                    j = rng.choices(list(cand.keys()), ws)[0]; nxt = j + 1; jumped = True
                else:
                    nxt = 1 if i >= fo.n or self.p < 1 else i + 1; jumped = nxt != i + 1
            jumps += jumped
            seq.append(nxt); i = nxt
        return seq, jumps

def melody_symbols(notes, kind="note", transpose=True, bar_beats=4.0):
    """-> (símbolos, contenido por estado [(rel_on,dur,pitch)], first, last, longitud en pulsos)"""
    mel = skyline(notes)
    if not mel: raise ValueError("sin notas")
    syms, content, first, last, length = [], [], [], [], []
    if kind == "note":
        for i, n in enumerate(mel):
            ioi = (mel[i + 1].on - n.on) if i + 1 < len(mel) else n.dur
            d = min(4.0, max(0.25, round(ioi * 4) / 4))
            iv = n.pitch - mel[i - 1].pitch if i else 0
            syms.append((iv, d) if transpose else (n.pitch, d))
            content.append([(0.0, d, n.pitch)]); first.append(n.pitch); last.append(n.pitch); length.append(d)
    else:
        nb = int(math.ceil((mel[-1].on + 1e-6) / bar_beats))
        slots = int(round(bar_beats / 0.5))
        for b in range(nb):
            bn = [n for n in mel if b * bar_beats <= n.on < (b + 1) * bar_beats - 1e-6]
            if not bn: continue
            row = [-2] * slots
            for n in bn:
                s0 = int(round((n.on - b * bar_beats) / 0.5))
                if 0 <= s0 < slots:
                    row[s0] = n.pitch
                    for s1 in range(s0 + 1, min(slots, s0 + max(1, int(round(n.dur / 0.5))))):
                        if row[s1] == -2: row[s1] = -1
            ons = [i for i, v in enumerate(row) if v >= 0]
            if not ons: continue
            cont = []
            for k, s0 in enumerate(ons):
                s1 = ons[k + 1] if k + 1 < len(ons) else slots
                cont.append((s0 * 0.5, (s1 - s0) * 0.5, row[s0]))
            f0 = row[ons[0]]
            syms.append(tuple((v - f0) if v >= 0 and transpose else v for v in row))
            content.append(cont); first.append(cont[0][2]); last.append(cont[-1][2]); length.append(bar_beats)
    return syms, content, first, last, length

def realise(seq, content, first, last, length, transpose=True, pitch_range=None):
    """Convierte estados navegados en notas; al saltar, recoloca para continuar desde la última altura."""
    out, t, offset, prev, out_last = [], 0.0, 0, None, None
    lo, hi = pitch_range or (48, 84)
    for st in seq:
        k = st - 1
        if transpose and prev is not None and st != prev + 1:
            offset = out_last - last[st - 2] if st >= 2 else 0
            mean = np.mean([c[2] for c in content[k]]) + offset
            while mean > hi + 6: offset -= 12; mean -= 12
            while mean < lo - 6: offset += 12; mean += 12
        for (ro, d, p) in content[k]:
            out.append(Note(t + ro, d * 0.95, int(p + offset), 80)); out_last = p + offset
        t += length[k]; prev = st
    return out

def build_oracle(syms):
    fo = FactorOracle()
    for s in syms: fo.add(s)
    return fo

# ════════════════════════════════════════════════════════════════════════════
#  (c) Sorpresa objetivo con controlador integral
# ════════════════════════════════════════════════════════════════════════════
def prior_events(rng, n=800):
    """Corpus sintético tonal: motivos de 4 eventos repetidos con variación, pasos frecuentes."""
    evs, steps = [], (-2, -1, -1, 0, 1, 1, 2, 2, -3, 3, 4, -4)
    while len(evs) < n:
        motif = [(rng.choice(steps), rng.choice(DURS)) for _ in range(4)]
        for _ in range(rng.randint(2, 5)):
            for (iv, d) in motif:
                if rng.random() < 0.1: iv = rng.choice(steps)
                evs.append(ev_index(iv, d))
    return evs[:n]

def events_from_midi(path):
    notes = skyline(read_notes(path)["notes"])
    return [ev_index(b.pitch - a.pitch, b.on - a.on) for a, b in zip(notes, notes[1:])]

class SurpriseFader:
    def __init__(self, target, seed=0, prior=None, kp=0.5, ki=0.05, window=8, lo=48, hi=84, start_pitch=66):
        self.target, self.rng = target, np.random.default_rng(seed)
        self.model = NGram(3)
        ctx = ()
        for idx in (prior if prior is not None else prior_events(random.Random(seed + 7))):
            self.model.update(ctx, idx); ctx = (ctx + (idx,))[-2:]
        self.kp, self.ki, self.win, self.lo, self.hi = kp, ki, window, lo, hi
        self.pitch, self.ctx = start_pitch, ()
        self.I, self.ema, self.logtau = 0.0, target, 0.0
        self.surp, self.taus, self.events = [], [], []
    def step(self):
        P = self.model.dist(self.ctx)
        ivs = np.array([ev_decode(i)[0] for i in range(V)])
        ok = (self.pitch + ivs >= self.lo) & (self.pitch + ivs <= self.hi)
        tau = math.exp(self.logtau)
        q = np.where(ok, P ** (1.0 / tau), 0.0); q /= q.sum()
        idx = int(self.rng.choice(V, p=q))
        bits = -math.log2(P[idx])
        e = self.target - self.ema
        sat = self.logtau >= 2.0 and e > 0 or self.logtau <= -3.0 and e < 0
        if not sat: self.I += e
        a = 2.0 / (self.win + 1)
        self.ema += a * (bits - self.ema)
        self.logtau = min(2.0, max(-3.0, self.kp * (self.target - self.ema) + self.ki * self.I))
        self.model.update(self.ctx, idx)
        self.ctx = (self.ctx + (idx,))[-2:]
        iv, d = ev_decode(idx)
        self.pitch += iv
        self.surp.append(bits); self.taus.append(tau); self.events.append((self.pitch, d))
    def run(self, n):
        for _ in range(n): self.step()
        return self

def surprise_notes(events):
    t, out = 0.0, []
    for p, d in events: out.append(Note(t, d * 0.95, p, 80)); t += d
    return out

# ════════════════════════════════════════════════════════════════════════════
#  CLI
# ════════════════════════════════════════════════════════════════════════════
def _stats(xs): return float(np.mean(xs)), float(np.std(xs))

def cmd_plan(a):
    key = Key.parse(a.key); curve = parse_curve(a.curve)
    cads = [int(x) for x in a.cadences.split(",") if x.strip()]
    res = {}
    for mode in ("none", "greedy", "plan"):
        rs = [run_plan(key, a.bars, curve, cads, 1000 + s, mode=mode, particles=a.particles,
                       horizon=a.horizon, budget_ms=a.budget_ms, surprise_target=a.surprise_target) for s in range(a.seeds)]
        res[mode] = rs
        e = [r["err"] for r in rs]; c = [r["cad"] for r in rs]
        print(f"  {mode:7s} error medio |tensión−objetivo| = {np.mean(e):.3f} ± {np.std(e):.3f}   "
              f"cadencias logradas = {100*np.nanmean(c):5.1f}%   ({a.seeds} semillas)")
    r = res["plan"][0]
    write_notes(a.out, [r["mel"], r["bass"], r["chords"]], names=["melodia", "bajo", "acordes"])
    print(f"{a.out}: compases={a.bars} (semilla 1000)")
    return 0

def cmd_oracle(a):
    d = read_notes(a.input)
    kind, tr = a.symbols, bool(a.transpose)
    syms, content, first, last, length = melody_symbols(d["notes"], kind, tr, d["bar_beats"])
    fo = build_oracle(syms)
    nav = OracleNavigator(fo, a.p, a.min_ctx, rng=random.Random(a.seed))
    seq, jumps = nav.generate(a.notes, start=0)
    pr = (min(c[2] for cs in content for c in cs), max(c[2] for cs in content for c in cs))
    out = realise(seq, content, first, last, length, tr, pr)
    write_notes(a.out, [out], bpm=d["bpm"])
    print(f"{a.out}: {len(out)} notas · estados oracle {fo.n} · saltos {jumps}/{len(seq)} · p={a.p}")
    return 0

def cmd_surprise(a):
    prior = events_from_midi(a.corpus) if a.corpus else None
    f = SurpriseFader(a.target, a.seed, prior).run(a.notes)
    w = a.notes // 4
    got = float(np.mean(f.surp[w:]))
    write_notes(a.out, [surprise_notes(f.events)])
    print(f"sorpresa objetivo {a.target:.2f} bits/nota · lograda (sin calentamiento) {got:.2f} · "
          f"error {abs(got-a.target):.2f} · τ final {f.taus[-1]:.2f}")
    return 0

def cmd_live(a):
    key = Key.parse(a.key); curve = parse_curve(a.curve)
    cads = [int(x) for x in a.cadences.split(",") if x.strip()]
    pl = Planner(key, a.bars, curve, cads, particles=a.particles, horizon=a.horizon, budget_ms=a.budget_ms,
                 particle_cost_ms=a.particle_cost_ms, seed=a.seed, surprise_target=a.surprise_target)
    bar_s = 4 * 60.0 / a.bpm
    clock0 = time.perf_counter()
    for b in range(a.bars):
        pl.step(b)
        if a.realtime:
            wait = clock0 + b * bar_s - time.perf_counter()   # el compás b+1 se planifica durante el b
            if wait > 0: time.sleep(wait)
    mel, bass, ch = bars_to_notes(pl.bars, key)
    write_notes(a.out, [mel, bass, ch], bpm=a.bpm, names=["melodia", "bajo", "acordes"])
    lat = np.array(pl.lat_ms)
    miss = int((lat > a.budget_ms * 1.1).sum()) if a.budget_ms > 0 else 0
    print(f"{a.out}: latencia por compás media {lat.mean():.1f} ms · p95 {np.percentile(lat,95):.1f} · máx {lat.max():.1f} · "
          f"partículas usadas media {np.mean(pl.n_used):.1f}/{a.particles} · fallos de presupuesto {miss}/{a.bars}")
    return 0

# ── selftest ────────────────────────────────────────────────────────────────
def _brute_lrs(T):
    out = [0] * (len(T) + 1)
    for i in range(1, len(T) + 1):
        best = 0
        for L in range(1, i):
            suf = T[i - L:i]
            if any(T[e - L:e] == suf for e in range(L, i)): best = L
        out[i] = best
    return out

def cmd_selftest(a):
    fails = []
    def check(cond, msg):
        print(f"  [{'OK' if cond else 'FALLO'}] {msg}")
        if not cond: fails.append(msg)
    rng = random.Random(5)
    print("== Factor Oracle ==")
    bad = 0
    for _ in range(60):
        T = [rng.randrange(rng.choice([2, 3, 5])) for _ in range(rng.randint(2, 40))]
        fo = build_oracle(T)
        bad += fo.lrs != _brute_lrs(T)
    check(bad == 0, f"lrs == fuerza bruta en 60 cadenas aleatorias (discrepancias: {bad})")
    T = [rng.randrange(4) for _ in range(150)]
    fo = build_oracle(T)
    tot = acc = 0
    for _ in range(3000):
        L = rng.randint(1, 10); s0 = rng.randrange(0, len(T) - L)
        tot += 1; acc += fo.accepts(T[s0:s0 + L])
    check(acc == tot, f"el oracle acepta todos los factores: {acc}/{tot}")
    fa = sum(fo.accepts([rng.randrange(4) for _ in range(8)]) for _ in range(2000)) / 2000
    print(f"  (informativo) aceptación de palabras aleatorias de long. 8 (sobre-aceptor): {fa*100:.1f}%")
    ok_s = sum(1 for i in range(1, fo.n + 1) if fo.S[i] > 0 and fo.lrs[i] >= 1)
    check(all(fo.lrs[i] >= 1 for i in range(1, fo.n + 1) if fo.S[i] > 0), "todo enlace de sufijo no trivial tiene lrs ≥ 1")
    # navegación sobre un tema sintético AABA con notas (intervalo,dur)
    mot = [(0, 1.0), (2, 0.5), (2, 0.5), (-1, 1.0), (-3, 1.0), (4, 0.5), (-2, 0.5), (-2, 1.0)]
    seq_syms = []
    for sec in "AABAABA":
        m = mot if sec == "A" else [(rng.choice((-2, -1, 1, 2, 3)), rng.choice((0.5, 1.0))) for _ in range(8)]
        seq_syms += m
    fo = build_oracle(seq_syms)
    corpus_ng = {tuple(seq_syms[i:i + 5]) for i in range(len(seq_syms) - 4)}
    runs, novel = {}, {}
    for p in (0.3, 0.6, 0.9, 0.98):
        rl, nv = [], []
        for s in range(12):
            nav = OracleNavigator(fo, p, 2, rng=random.Random(s))
            seq, _ = nav.generate(200)
            r, cur = [], 1
            for x, y in zip(seq, seq[1:]):
                if y == x + 1: cur += 1
                else: r.append(cur); cur = 1
            r.append(cur); rl.append(np.mean(r))
            out = [seq_syms[i - 1] for i in seq]
            ng = [tuple(out[i:i + 5]) for i in range(len(out) - 4)]
            nv.append(np.mean([g not in corpus_ng for g in ng]))
        runs[p], novel[p] = np.mean(rl), np.mean(nv)
        print(f"  p={p:4.2f}: longitud media del hilo copiado {runs[p]:5.1f} (teoría ~{1/(1-p):.1f}) · 5-gramas nuevos {novel[p]*100:4.1f}%")
    check(runs[0.3] < runs[0.6] < runs[0.9] < runs[0.98], "la continuidad p aumenta la longitud del hilo (monótono)")
    check(novel[0.3] > novel[0.98] * 0.999 and novel[0.3] >= 0.0, "menor p → no menos material nuevo")
    # extremo a extremo con MIDI sintético
    import tempfile
    tmp = tempfile.mkdtemp()
    nt, t = [], 0.0; pc = 64
    for (iv, d) in seq_syms:
        pc += iv; pc = min(76, max(55, pc)); nt.append(Note(t, d, pc, 80)); t += d
    src = os.path.join(tmp, "src.mid"); write_notes(src, [nt])
    for kind in ("note", "bar"):
        class A: pass
        aa = A(); aa.input, aa.symbols, aa.transpose, aa.notes = src, kind, 1, 40
        aa.p, aa.min_ctx, aa.seed, aa.out = 0.8, 2, 3, os.path.join(tmp, f"o_{kind}.mid")
        cmd_oracle(aa)
        check(len(read_notes(aa.out)["notes"]) > 0, f"comando oracle ({kind}) escribe un MIDI con notas")
    print("== n-grama y sorpresa objetivo ==")
    ng = NGram(3)
    ctx = ()
    for idx in prior_events(random.Random(1), 500): ng.update(ctx, idx); ctx = (ctx + (idx,))[-2:]
    d = ng.dist(ctx)
    check(abs(d.sum() - 1) < 1e-9 and abs(d[7] - ng.prob(ctx, 7)) < 1e-12, f"n-grama normalizado (Σ={d.sum():.12f}) y prob()==dist()")
    got = {}
    for tg in (1.0, 2.0, 3.0, 4.0):
        gs = []
        for s in range(5):
            f = SurpriseFader(tg, seed=s).run(600); gs.append(np.mean(f.surp[150:]))
        got[tg] = np.mean(gs)
        print(f"  objetivo {tg:.1f} bits → logrado {got[tg]:.2f} ± {np.std(gs):.2f} (5 semillas, 450 notas tras calentar)")
    check(all(abs(got[t] - t) < 0.35 for t in got), "sorpresa lograda a ±0.35 bits del objetivo en todos los niveles")
    check(got[1.0] < got[2.0] < got[3.0] < got[4.0], "sorpresa lograda monótona en el objetivo")
    print("== Planificación ==")
    key = Key(0, 0); nb = 16
    curve = parse_curve("0:.2,3:.8,6:.25,9:.85,12:.3,15:.2"); cads = [7, 11, 15]
    R = {}
    for name, kw in (("sin planificar (N=1)", dict(mode="none")), ("codicioso (H=1,N=64)", dict(mode="greedy", particles=64)),
                     ("planificado (H=3,N=64)", dict(mode="plan", particles=64, horizon=3))):
        rs = [run_plan(key, nb, curve, cads, 2000 + s, **kw) for s in range(12)]
        R[name] = (np.mean([r["err"] for r in rs]), np.mean([r["cad"] for r in rs]), np.std([r["err"] for r in rs]))
        print(f"  {name:24s} error tensión {R[name][0]:.3f} ± {R[name][2]:.3f} · cadencias {R[name][1]*100:5.1f}%  (12 semillas, {nb} compases, {len(cads)} cadencias marcadas)")
    k0, k1, k2 = list(R)
    check(R[k2][0] < 0.7 * R[k0][0], f"planificar reduce el error de tensión ({R[k0][0]:.3f} → {R[k2][0]:.3f})")
    check(R[k2][1] > R[k0][1] + 0.3, f"planificar logra más cadencias ({R[k0][1]*100:.0f}% → {R[k2][1]*100:.0f}%)")
    print("  barrido de partículas (H=3):")
    for N in (1, 4, 16, 64):
        rs = [run_plan(key, nb, curve, cads, 2000 + s, mode="plan", particles=N, horizon=3) for s in range(8)]
        print(f"    N={N:3d}: error {np.mean([r['err'] for r in rs]):.3f} · cadencias {np.mean([r['cad'] for r in rs])*100:5.1f}%")
    print("== Tiempo real simulado (presupuesto) ==")
    lat = {}
    for bud in (0, 25, 10):
        pl = Planner(key, 16, curve, cads, particles=64, horizon=3, budget_ms=bud, particle_cost_ms=0.5, seed=3)
        for b in range(16): pl.step(b)
        lat[bud] = (np.mean(pl.lat_ms), np.max(pl.lat_ms), np.mean(pl.n_used))
        mel, bass, _ = bars_to_notes(pl.bars, key)
        e, c, _ = measure(mel, bass, key, 16, curve, cads)
        print(f"  presupuesto {bud:3d} ms (coste simulado 0.5 ms/partícula): latencia media {lat[bud][0]:6.1f} ms · máx {lat[bud][1]:6.1f} · partículas {lat[bud][2]:5.1f} · error {e:.3f}")
    check(lat[10][2] < lat[25][2] < lat[0][2], "menos presupuesto → menos partículas (degradación)")
    check(lat[10][1] < 10 * 1.5 and lat[25][1] < 25 * 1.5, "latencia máxima ≤ 1.5× presupuesto")
    print(f"selftest: {'APROBADO' if not fails else 'FALLOS: ' + str(len(fails))}")
    return 1 if fails else 0

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    def common(p):
        p.add_argument("--bars", type=int, default=16); p.add_argument("--key", default="C")
        p.add_argument("--curve", default="0:.2,3:.8,6:.25,9:.85,12:.3,15:.2")
        p.add_argument("--cadences", default="7,11,15"); p.add_argument("--particles", type=int, default=64)
        p.add_argument("--horizon", type=int, default=3); p.add_argument("--budget-ms", type=float, default=0.0)
        p.add_argument("--surprise-target", type=float, default=None); p.add_argument("-o", "--out", required=True)
    p = sp.add_parser("plan"); common(p); p.add_argument("--seeds", type=int, default=5)
    p = sp.add_parser("oracle"); p.add_argument("input"); p.add_argument("-o", "--out", required=True)
    p.add_argument("--notes", type=int, default=64); p.add_argument("--p", type=float, default=0.8)
    p.add_argument("--min-ctx", type=int, default=2); p.add_argument("--symbols", choices=("note", "bar"), default="note")
    p.add_argument("--transpose", type=int, default=1); p.add_argument("--seed", type=int, default=1)
    p = sp.add_parser("surprise"); p.add_argument("--target", type=float, required=True)
    p.add_argument("--notes", type=int, default=400); p.add_argument("--corpus"); p.add_argument("--seed", type=int, default=1)
    p.add_argument("-o", "--out", required=True)
    p = sp.add_parser("live"); common(p); p.add_argument("--bpm", type=float, default=120.0)
    p.add_argument("--realtime", action="store_true"); p.add_argument("--particle-cost-ms", type=float, default=0.0)
    p.add_argument("--seed", type=int, default=1)
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    return {"plan": cmd_plan, "oracle": cmd_oracle, "surprise": cmd_surprise, "live": cmd_live, "selftest": cmd_selftest}[a.cmd](a)

if __name__ == "__main__":
    sys.exit(main())
