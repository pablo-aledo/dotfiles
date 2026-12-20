#!/usr/bin/env python3
"""
style_models.py — El ESTILO como modelo probabilístico: entrenar, puntuar, MEZCLAR
modelos, TRANSFERIR por búsqueda guiada por verosimilitud y PUENTEAR dos
fragmentos con inferencia exacta
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
style_blender.py interpola PARÁMETROS entre dos estilos, style_transfer.py y
genetic_style_transfer.py transforman con operadores globales (transponer,
adelgazar, duplicar al azar), y completer.py rellena un hueco A→?→B eligiendo entre
ocho estrategias a posteriori. Los tres comparten un hueco: no hay un objeto que
SEA el estilo. Aquí el estilo es un modelo de lenguaje melódico de orden variable
(Witten-Bell sobre intervalos, orden ≤ 3, más un modelo rítmico sobre clases de IOI),
y las tres tareas se convierten en preguntas sobre ese modelo:

  score     −log2 p de una melodía bajo un estilo (bits/nota por compás): «¿cuánto
            suena a B?». Es la medida que le faltaba a la transferencia de estilo.
  blend     generar mezclando los MODELOS compás a compás, p = (1−w_t)·p_A + w_t·p_B
            con w_t sobre una curva. Cada paso se muestrea de una distribución
            válida, así que los compases intermedios son música de un estilo
            intermedio y no una colisión de parámetros.
  transfer  llevar una melodía existente hacia el estilo B conservando la que ya
            tiene: recocido simulado sobre las alturas (ritmo intacto) minimizando
               J = bits/nota bajo B + μ·|Δaltura|/12 + ν·fuera_de_escala
            μ es la «fidelidad al original»: es el compromiso explícito que
            genetic_style_transfer solo tenía implícito. Informa de log-verosimilitud
            antes/después bajo B y bajo A, de la fracción de notas conservadas y de
            la correlación de contorno.
  bridge    rellenar un hueco entre dos fragmentos: la secuencia de N notas más
            probable (Viterbi) o una muestra exacta (forward-filtering/backward-
            sampling) condicionada a AMBOS extremos, sobre estados (altura,
            último intervalo). Garantiza el enlace con el fragmento derecho, que
            un muestreo hacia delante no puede garantizar.

Lo que NO hace: un modelo de intervalos no sabe de armonía ni de forma. blend y
bridge restringen a la escala de la tonalidad detectada (máscara suave) y nada
más; transfer no cambia el ritmo. Con corpus pequeños el modelo de orden 3 se
sobreajusta (el suavizado Witten-Bell lo mitiga, no lo elimina). El estilo aquí es
«estadística de intervalos y ritmo de la voz superior»: útil para contorno y
saltos, ciego a textura, registro por voces y acompañamiento.
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  train     carpeta_o_ficheros… -o estilo.json [--name folk]
  score     estilo.json obra.mid [--per-bar]
  blend     A.json B.json -o mezcla.mid --bars 16 [--curve "0:0,15:1"] [--key C|Am] [--seed 0]
  transfer  obra.mid --to B.json [--from A.json] -o salida.mid [--mu 0.6] [--nu 0.5] [--iters 40] [--seed 0]
  bridge    izq.mid der.mid --model estilo.json -o unido.mid --notes 8 [--dur 0.5] [--mode viterbi|sample]
  selftest
Salida: rc 0 ok · 1 error

COMO MÓDULO:
  from style_models import StyleModel, melody_of, blend_generate, transfer, bridge

DEPENDENCIAS: numpy · mido · mu_core.py

@params v1
[train]
inputs           list  of=file io=in required
--output         file  io=out ext=json required
--name           str
[score]
model            file  io=in ext=json required
midi             file  io=in ext=mid required
--per-bar        bool  default=false
[blend]
a                file  io=in ext=json required
b                file  io=in ext=json required
--output         file  io=out ext=mid required
--bars           int   default=16 min=1
--curve          str   default=0:0,15:1
--key            str
--seed           int   default=0
[transfer]
midi             file  io=in ext=mid required
--to             file  io=in ext=json required
--from           file  io=in ext=json
--output         file  io=out ext=mid required
--mu             float default=0.6 min=0
--nu             float default=0.5 min=0
--iters          int   default=40 min=1
--seed           int   default=0
[bridge]
left             file  io=in ext=mid required
right            file  io=in ext=mid required
--model          file  io=in ext=json required
--output         file  io=out ext=mid required
--notes          int   default=8 min=1
--dur            float default=0.5
--mode           enum  values=viterbi|sample default=viterbi
--seed           int   default=0
@end
"""
import argparse
import glob
import json
import math
import os
import random
import sys
import tempfile
from collections import defaultdict
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

try:
    from mu_core import read_notes, write_notes, skyline, detect_key, die, Note
except ImportError as e:
    print(f"ERROR: requiere mu_core.py (y mido) en el mismo directorio ({e})")
    sys.exit(1)

VERSION = "1.0"

def _ensure_parent(path):
    """Crea el directorio de salida si no existe (convención de la suite)."""
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    return path

IV_MAX = 12
IVS = list(range(-IV_MAX, IV_MAX + 1))               # 25 intervalos
IV_IDX = {v: i for i, v in enumerate(IVS)}
NV = len(IVS)
IOI_CLASSES = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0]
NR = len(IOI_CLASSES)
MAJ = {0, 2, 4, 5, 7, 9, 11}
MIN = {0, 2, 3, 5, 7, 8, 10}
ORDER = 3


def ioi_class(x: float) -> int:
    return int(np.argmin([abs(math.log(max(x, 1e-3) / c)) for c in IOI_CLASSES]))


def clip_iv(d: int) -> int:
    return max(-IV_MAX, min(IV_MAX, d))


# ══════════════════════════════════════════════════════════════════════════════
#  MODELO (Witten-Bell de orden variable)
# ══════════════════════════════════════════════════════════════════════════════

class Ngram:
    """Witten-Bell interpolado sobre un vocabulario cerrado de tamaño V."""

    def __init__(self, V: int, order: int):
        self.V, self.order = V, order
        self.c: List[Dict[tuple, np.ndarray]] = [defaultdict(lambda: np.zeros(V)) for _ in range(order + 1)]
        self._cache: Dict[tuple, np.ndarray] = {}

    def add(self, seq: Sequence[int]):
        self._cache.clear()
        for t, tok in enumerate(seq):
            for o in range(self.order + 1):
                if t - o < 0:
                    break
                self.c[o][tuple(seq[t - o:t])][tok] += 1

    def dist(self, ctx: Sequence[int]) -> np.ndarray:
        ctx = tuple(ctx[-self.order:]) if self.order else ()
        hit = self._cache.get(ctx)
        if hit is not None:
            return hit
        p = np.full(self.V, 1.0 / self.V)
        for o in range(0, min(len(ctx), self.order) + 1):
            cc = self.c[o].get(ctx[len(ctx) - o:] if o else ())
            if cc is None:
                continue
            n, T = cc.sum(), np.count_nonzero(cc)
            if n == 0:
                continue
            lam = n / (n + T)
            p = lam * cc / n + (1 - lam) * p
        p = p / p.sum()
        self._cache[ctx] = p
        return p

    def logp(self, ctx: Sequence[int], tok: int) -> float:
        return math.log2(max(self.dist(ctx)[tok], 1e-12))

    def to_json(self):
        return [{",".join(map(str, k)): v.astype(int).tolist() for k, v in lvl.items()} for lvl in self.c]

    @staticmethod
    def from_json(d, V, order):
        m = Ngram(V, order)
        for o, lvl in enumerate(d):
            for k, v in lvl.items():
                m.c[o][tuple(int(x) for x in k.split(",")) if k else ()] = np.array(v, dtype=float)
        return m


class StyleModel:
    def __init__(self, name="estilo"):
        self.name = name
        self.iv = Ngram(NV, ORDER)       # intervalos con contexto de intervalos previos
        self.rh = Ngram(NR, 2)           # clases de IOI con contexto de IOI previos
        self.n_pieces = 0
        self.n_notes = 0

    def add_melody(self, mel: Sequence[Note]):
        if len(mel) < 3:
            return
        ivs = [IV_IDX[clip_iv(mel[i].pitch - mel[i - 1].pitch)] for i in range(1, len(mel))]
        rh = [ioi_class(mel[i].on - mel[i - 1].on) for i in range(1, len(mel))]
        self.iv.add(ivs)
        self.rh.add(rh)
        self.n_pieces += 1
        self.n_notes += len(mel)

    def save(self, path):
        _ensure_parent(path)
        json.dump(dict(tool="style_models", version=VERSION, name=self.name, n_pieces=self.n_pieces,
                       n_notes=self.n_notes, iv=self.iv.to_json(), rh=self.rh.to_json()),
                  open(path, "w"))

    @staticmethod
    def load(path):
        d = json.load(open(path))
        m = StyleModel(d.get("name", os.path.basename(path)))
        m.iv = Ngram.from_json(d["iv"], NV, ORDER)
        m.rh = Ngram.from_json(d["rh"], NR, 2)
        m.n_pieces, m.n_notes = d.get("n_pieces", 0), d.get("n_notes", 0)
        return m

    # bits/nota de una melodía (solo intervalos) y por compás
    def bits(self, mel: Sequence[Note], bar_beats: float = 4.0):
        ivs = [IV_IDX[clip_iv(mel[i].pitch - mel[i - 1].pitch)] for i in range(1, len(mel))]
        per_bar: Dict[int, List[float]] = defaultdict(list)
        tot = []
        for t, tok in enumerate(ivs):
            b = -self.iv.logp(ivs[max(0, t - ORDER):t], tok)
            tot.append(b)
            per_bar[int(mel[t + 1].on // bar_beats)].append(b)
        return (float(np.mean(tot)) if tot else 0.0), {k: float(np.mean(v)) for k, v in sorted(per_bar.items())}


# ══════════════════════════════════════════════════════════════════════════════
#  E/S
# ══════════════════════════════════════════════════════════════════════════════

def melody_of(path: str, track: Optional[int] = None):
    info = read_notes(path)
    ns = [n for n in info["notes"] if track is None or n.track == track]
    if not ns:
        raise ValueError(f"{path}: sin notas")
    if track is None:
        by: Dict[int, List[Note]] = {}
        for n in ns:
            by.setdefault(n.track, []).append(n)
        tk = max(by, key=lambda t: np.mean([n.pitch for n in by[t]]))
        ns = by[tk]
    return info, skyline(ns)


def scale_of(notes: Sequence[Note], key: Optional[str] = None):
    if key:
        names = {"C": 0, "C#": 1, "Db": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "Ab": 8,
                 "A": 9, "Bb": 10, "B": 11}
        minor = key.endswith("m")
        tonic, mode = names[key[:-1] if minor else key], ("minor" if minor else "major")
    else:
        tonic, mode, _ = detect_key(list(notes))
    return tonic, mode, {(tonic + i) % 12 for i in (MAJ if mode == "major" else MIN)}


# ══════════════════════════════════════════════════════════════════════════════
#  score / train
# ══════════════════════════════════════════════════════════════════════════════

def train_model(paths: Sequence[str], name="estilo") -> StyleModel:
    m = StyleModel(name)
    files = []
    for p in paths:
        files += sorted(glob.glob(os.path.join(p, "**", "*.mid"), recursive=True)) if os.path.isdir(p) else [p]
    for f in files:
        try:
            _, mel = melody_of(f)
            m.add_melody(mel)
        except Exception as e:
            print(f"  (omitido {f}: {e})", file=sys.stderr)
    if m.n_pieces == 0:
        raise ValueError("no se pudo leer ninguna melodía")
    return m


# ══════════════════════════════════════════════════════════════════════════════
#  blend: mezcla de MODELOS por compás
# ══════════════════════════════════════════════════════════════════════════════

def parse_curve(spec: str, n: int) -> np.ndarray:
    pts = sorted((float(a), float(b)) for a, b in (p.split(":") for p in spec.split(",")))
    return np.clip(np.interp(np.arange(n), [p[0] for p in pts], [p[1] for p in pts]), 0, 1)


def blend_generate(A: StyleModel, B: StyleModel, bars: int, curve: np.ndarray, tonic_pc: int = 0,
                   mode: str = "major", bar_beats: float = 4.0, seed: int = 0, lo: int = 60, hi: int = 84) -> List[Note]:
    rng = np.random.default_rng(seed)
    scale = {(tonic_pc + i) % 12 for i in (MAJ if mode == "major" else MIN)}
    pitch = 60 + tonic_pc if 60 + tonic_pc <= hi else 48 + tonic_pc
    pitch = min(hi, max(lo, pitch))
    ivh: List[int] = []
    rhh: List[int] = []
    out: List[Note] = []
    t = 0.0
    for b in range(bars):
        w = float(curve[min(b, len(curve) - 1)])
        t_end = (b + 1) * bar_beats
        while t < t_end - 1e-6:
            pr = (1 - w) * A.rh.dist(rhh[-2:]) + w * B.rh.dist(rhh[-2:])
            ri = int(rng.choice(NR, p=pr / pr.sum()))
            dur = min(IOI_CLASSES[ri], t_end - t)
            out.append(Note(t, dur, pitch, 80))
            rhh.append(ri)
            # siguiente altura: intervalo mezclado, restringido a escala y registro
            pi = (1 - w) * A.iv.dist(ivh[-ORDER:]) + w * B.iv.dist(ivh[-ORDER:])
            mask = np.array([1.0 if (lo <= pitch + d <= hi) else 0.0 for d in IVS])
            mask *= np.array([1.0 if ((pitch + d) % 12) in scale else 0.03 for d in IVS])
            pi = pi * mask
            if pi.sum() <= 0:
                pi = mask + 1e-9
            k = int(rng.choice(NV, p=pi / pi.sum()))
            ivh.append(k)
            pitch += IVS[k]
            t += IOI_CLASSES[ri] if IOI_CLASSES[ri] <= t_end - t else t_end - t
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  transfer: recocido guiado por verosimilitud
# ══════════════════════════════════════════════════════════════════════════════

def _local_bits(model: StyleModel, pitches: List[int], k: int) -> float:
    """−log2 p de los intervalos t=k..k+ORDER que dependen de la altura k."""
    n = len(pitches)
    tot = 0.0
    for t in range(max(1, k), min(n, k + ORDER + 1)):
        ctx = [IV_IDX[clip_iv(pitches[i] - pitches[i - 1])] for i in range(max(1, t - ORDER), t)]
        tok = IV_IDX[clip_iv(pitches[t] - pitches[t - 1])]
        tot += -model.iv.logp(ctx, tok)
    return tot


def transfer(mel: Sequence[Note], B: StyleModel, scale: set, mu: float = 0.6, nu: float = 0.5,
             iters: int = 40, seed: int = 0, move_set=(-2, -1, 1, 2, -12, 12)) -> List[int]:
    """Devuelve las nuevas alturas (mismo ritmo). J se mide en bits/nota."""
    rng = random.Random(seed)
    orig = [n.pitch for n in mel]
    cur = list(orig)
    n = len(cur)

    def pen(k, p):
        return mu * abs(p - orig[k]) / 12.0 * 4.0 + nu * (0.0 if (p % 12) in scale else 3.0)

    T0, T1 = 1.5, 0.05
    total = iters * n
    for step in range(total):
        T = T0 * (T1 / T0) ** (step / max(1, total - 1))
        k = rng.randrange(n)
        d = rng.choice(move_set)
        p2 = cur[k] + d
        if not (36 <= p2 <= 96):
            continue
        before = _local_bits(B, cur, k) + pen(k, cur[k])
        old = cur[k]
        cur[k] = p2
        after = _local_bits(B, cur, k) + pen(k, p2)
        dJ = after - before
        if dJ > 0 and rng.random() >= math.exp(-dJ / T):
            cur[k] = old
    return cur


def contour_corr(a: Sequence[int], b: Sequence[int]) -> float:
    da, db = np.diff(a), np.diff(b)
    if len(da) == 0:
        return 1.0
    return float(np.mean(np.sign(da) == np.sign(db)))


# ══════════════════════════════════════════════════════════════════════════════
#  bridge: inferencia exacta con ambos extremos fijados
# ══════════════════════════════════════════════════════════════════════════════

def bridge(model: StyleModel, left: Sequence[Note], right: Sequence[Note], n_notes: int, scale: set,
           mode: str = "viterbi", seed: int = 0, lo: int = None, hi: int = None, scale_penalty: float = 0.05):
    """N notas entre left[-1] y right[0]. Estados (altura, último intervalo); modelo de
    orden 1 sobre intervalos (el contexto largo del modelo se usa para el último
    intervalo del fragmento izquierdo). Devuelve (alturas generadas, log2 p total)."""
    p0 = left[-1].pitch
    pend = right[0].pitch
    i0 = IV_IDX[clip_iv(left[-1].pitch - left[-2].pitch)] if len(left) >= 2 else IV_IDX[0]
    lo = lo if lo is not None else min(p0, pend, min(n.pitch for n in left)) - 7
    hi = hi if hi is not None else max(p0, pend, max(n.pitch for n in left)) + 7
    P = list(range(lo, hi + 1))
    nP = len(P)
    # T[i_prev] = dist sobre intervalos siguientes (orden 1)
    T1 = np.array([model.iv.dist([k]) for k in range(NV)])          # (NV, NV)
    logT = np.log(np.maximum(T1, 1e-12))
    smask = np.array([0.0 if (p % 12) in scale else math.log(scale_penalty) for p in P])
    NEG = -1e18
    # alpha[t][pi, k] = mejor log-prob de llegar a la nota t (altura P[pi]) con último intervalo k
    alpha = np.full((n_notes, nP, NV), NEG)
    back = np.zeros((n_notes, nP, NV, 2), dtype=int)                 # (pi_prev, k_prev)
    pi0 = p0 - lo
    for k in range(NV):                                              # primera nota generada
        pj = p0 + IVS[k] - lo
        if 0 <= pj < nP:
            alpha[0][pj, k] = logT[i0, k] + smask[pj]
            back[0][pj, k] = (pi0, i0)
    for t in range(1, n_notes):
        for kp in range(NV):
            col = alpha[t - 1][:, kp]
            idx = np.where(col > NEG / 2)[0]
            for pi in idx:
                base = col[pi]
                for k in range(NV):
                    pj = pi + IVS[k]
                    if 0 <= pj < nP:
                        v = base + logT[kp, k] + smask[pj]
                        if v > alpha[t][pj, k]:
                            alpha[t][pj, k] = v
                            back[t][pj, k] = (pi, kp)
    # transición final hacia right[0]
    fin = np.full((nP, NV), NEG)
    for pi in range(nP):
        d = pend - P[pi]
        if abs(d) <= IV_MAX:
            kf = IV_IDX[d]
            for kp in range(NV):
                if alpha[n_notes - 1][pi, kp] > NEG / 2:
                    fin[pi, kp] = alpha[n_notes - 1][pi, kp] + logT[kp, kf]
    if fin.max() <= NEG / 2:
        raise ValueError("no hay camino de esa longitud que enlace ambos extremos (aumenta --notes o el rango)")
    if mode == "viterbi":
        pi, kp = np.unravel_index(int(np.argmax(fin)), fin.shape)
        score = float(fin[pi, kp])
    else:                                  # muestreo exacto condicionado (FFBS por log-sum-exp)
        rng = np.random.default_rng(seed)
        # beta hacia atrás para muestrear la trayectoria completa
        beta = np.full((n_notes, nP, NV), NEG)
        for pi in range(nP):
            d = pend - P[pi]
            if abs(d) <= IV_MAX:
                kf = IV_IDX[d]
                for kp in range(NV):
                    beta[n_notes - 1][pi, kp] = logT[kp, kf]
        for t in range(n_notes - 2, -1, -1):
            for pi in range(nP):
                for kp in range(NV):
                    acc = []
                    for k in range(NV):
                        pj = pi + IVS[k]
                        if 0 <= pj < nP and beta[t + 1][pj, k] > NEG / 2:
                            acc.append(logT[kp, k] + smask[pj] + beta[t + 1][pj, k])
                    if acc:
                        m = max(acc)
                        beta[t][pi, kp] = m + math.log(sum(math.exp(a - m) for a in acc))
        # muestreo hacia delante usando beta
        seq, pi, kp = [], pi0, i0
        score = 0.0
        for t in range(n_notes):
            ws, cand = [], []
            for k in range(NV):
                pj = pi + IVS[k]
                if 0 <= pj < nP and beta[t][pj, k] > NEG / 2:
                    ws.append(logT[kp, k] + smask[pj] + beta[t][pj, k]); cand.append((pj, k))
            ws = np.array(ws); pr = np.exp(ws - ws.max()); pr /= pr.sum()
            j = int(rng.choice(len(cand), p=pr))
            pj, k = cand[j]
            score += logT[kp, k] + smask[pj]
            seq.append(P[pj]); pi, kp = pj, k
        score += logT[kp, IV_IDX[pend - P[pi]]]
        return seq, float(score) / math.log(2)
    # recuperar camino de Viterbi
    seq = []
    t = n_notes - 1
    cur_pi, cur_k = int(pi), int(kp)
    while t >= 0:
        seq.append(P[cur_pi])
        cur_pi, cur_k = back[t][cur_pi, cur_k]
        t -= 1
    seq.reverse()
    return seq, score / math.log(2)


def brute_force_bridge(model, p0, i0, pend, n_notes, scale, lo, hi, scale_penalty=0.05):
    """Referencia por enumeración (solo para tests con N pequeño)."""
    import itertools
    best, arg = -1e18, None
    T1 = np.array([model.iv.dist([k]) for k in range(NV)])
    for seq in itertools.product(range(lo, hi + 1), repeat=n_notes):
        pr, k, s = p0, i0, 0.0
        ok = True
        for p in seq:
            d = p - pr
            if abs(d) > IV_MAX:
                ok = False; break
            kk = IV_IDX[d]
            s += math.log(max(T1[k, kk], 1e-12)) + (0.0 if (p % 12) in scale else math.log(scale_penalty))
            pr, k = p, kk
        if not ok or abs(pend - pr) > IV_MAX:
            continue
        s += math.log(max(T1[k, IV_IDX[pend - pr]], 1e-12))
        if s > best:
            best, arg = s, list(seq)
    return arg, best / math.log(2)


# ══════════════════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════════════════

def _write_mel(path, notes, bpm=100.0, ts=(4, 4), tpb=480):
    _ensure_parent(path)
    write_notes(path, [notes], bpm=bpm, ts=ts, tpb=tpb)


def cmd_train(a):
    m = train_model(a.inputs, a.name or os.path.splitext(os.path.basename(a.output))[0])
    m.save(a.output)
    print(f"modelo «{m.name}»: {m.n_pieces} piezas, {m.n_notes} notas → {a.output}")
    return 0


def cmd_score(a):
    m = StyleModel.load(a.model)
    info, mel = melody_of(a.midi)
    tot, per = m.bits(mel, info["bar_beats"])
    print(f"{os.path.basename(a.midi)} bajo «{m.name}»: {tot:.3f} bits/nota ({len(mel)} notas)")
    if a.per_bar:
        for b, v in per.items():
            print(f"  compás {b:>3}: {v:5.2f} {'█' * int(min(40, v * 4))}")
    return 0


def cmd_blend(a):
    A, B = StyleModel.load(a.a), StyleModel.load(a.b)
    curve = parse_curve(a.curve, a.bars)
    tonic, mode = 0, "major"
    if a.key:
        tonic, mode, _ = scale_of([], a.key)
    notes = blend_generate(A, B, a.bars, curve, tonic, mode, seed=a.seed)
    _write_mel(a.output, notes)
    print(f"mezcla «{A.name}»→«{B.name}»: {len(notes)} notas, {a.bars} compases → {a.output}")
    return 0


def cmd_transfer(a):
    B = StyleModel.load(a.to)
    A = StyleModel.load(a.from_) if a.from_ else None
    info, mel = melody_of(a.midi)
    tonic, mode, scale = scale_of(mel)
    new = transfer(mel, B, scale, a.mu, a.nu, a.iters, a.seed)
    out = [Note(n.on, n.dur, p, n.vel, n.track, n.ch) for n, p in zip(mel, new)]
    b0, _ = B.bits(mel); b1, _ = B.bits(out)
    print(f"bajo «{B.name}»: {b0:.3f} → {b1:.3f} bits/nota")
    if A:
        a0, _ = A.bits(mel); a1, _ = A.bits(out)
        print(f"bajo «{A.name}»: {a0:.3f} → {a1:.3f} bits/nota")
    keep = np.mean([p == n.pitch for n, p in zip(mel, new)])
    print(f"notas conservadas {keep:.0%} · contorno conservado {contour_corr([n.pitch for n in mel], new):.0%}")
    _write_mel(a.output, out, info["bpm"], info["ts"], info["tpb"])
    print(f"→ {a.output}")
    return 0


def cmd_bridge(a):
    M = StyleModel.load(a.model)
    li, left = melody_of(a.left)
    ri, right = melody_of(a.right)
    _, _, scale = scale_of(left)
    seq, lp = bridge(M, left, right, a.notes, scale, a.mode, a.seed)
    t = left[-1].off
    gen = [Note(t + i * a.dur, a.dur, p, 80) for i, p in enumerate(seq)]
    t2 = t + a.notes * a.dur
    shift = t2 - right[0].on
    rnotes = [Note(n.on + shift, n.dur, n.pitch, n.vel) for n in right]
    _write_mel(a.output, list(left) + gen + rnotes, li["bpm"], li["ts"], li["tpb"])
    print(f"puente de {a.notes} notas ({a.mode}) · log2 p = {lp:.2f} · alturas {seq}")
    print(f"→ {a.output}")
    return 0


# ── selftest ───────────────────────────────────────────────────────────────────

def _synth(style: str, rng: random.Random, bars=8):
    """A: movimiento por grado conjunto · B: arpegios y saltos de tercera/quinta."""
    ns, t, p = [], 0.0, 67
    sc = [0, 2, 4, 5, 7, 9, 11]
    steps = [-1, 1, -1, 1, 0] if style == "A" else None
    while t < bars * 4:
        if style == "A":
            d = rng.choice([-2, -1, -1, 1, 1, 2])
            p = min(79, max(60, p + d))
        else:
            d = rng.choice([4, 3, 5, 7, -4, -3, -5, -7, 12 if p < 66 else -12])
            p = min(84, max(55, p + d))
        ns.append(Note(t, 0.5, p, 80)); t += 0.5
    return ns


def selftest():
    ok_all = True

    def chk(name, c):
        nonlocal ok_all
        ok_all &= bool(c)
        print(f"[{'ok' if c else 'FALLO'}] {name}")

    rng = random.Random(4)
    tmp = tempfile.mkdtemp(prefix="style_models_")
    A, B = StyleModel("A-grado"), StyleModel("B-arpegio")
    for _ in range(30):
        A.add_melody(_synth("A", rng)); B.add_melody(_synth("B", rng))
    held_a, held_b = _synth("A", rng), _synth("B", rng)
    ba_a, _ = A.bits(held_a); bb_a, _ = B.bits(held_a)
    ba_b, _ = A.bits(held_b); bb_b, _ = B.bits(held_b)
    chk(f"discrimina estilos: pieza A {ba_a:.2f}<{bb_a:.2f} bits bajo A/B; pieza B {bb_b:.2f}<{ba_b:.2f}", ba_a < bb_a and bb_b < ba_b)
    mp = os.path.join(tmp, "m.json"); A.save(mp); A2 = StyleModel.load(mp)
    chk("guardar/cargar conserva las probabilidades", np.allclose(A.iv.dist([3, 5]), A2.iv.dist([3, 5])))
    # blend: primeros compases ≈ A (saltos pequeños), últimos ≈ B (saltos grandes)
    notes = blend_generate(A, B, 16, parse_curve("0:0,15:1", 16), seed=2)
    iv = np.abs(np.diff([n.pitch for n in notes]))
    nb = np.array([int(n.on // 4) for n in notes[1:]])
    first, last = iv[nb < 4].mean(), iv[nb >= 12].mean()
    chk(f"blend: salto medio compases 0-3 ({first:.1f}) < compases 12-15 ({last:.1f})", first + 1.5 < last)
    chk("blend: cada compás queda completo", all(abs(sum(n.dur for n in notes if int(n.on // 4) == b) - 4) < 1e-6 for b in range(16)))
    # transfer: A → hacia B
    mel = _synth("A", rng)
    scale = {0, 2, 4, 5, 7, 9, 11}
    newp = transfer(mel, B, scale, mu=0.3, nu=0.5, iters=40, seed=1)
    out = [Note(n.on, n.dur, p, 80) for n, p in zip(mel, newp)]
    b0, _ = B.bits(mel); b1, _ = B.bits(out)
    a0, _ = A.bits(mel); a1, _ = A.bits(out)
    chk(f"transfer: bits bajo B {b0:.2f} → {b1:.2f} (baja ≥25 %)", b1 < 0.75 * b0)
    chk(f"transfer: se aleja de A ({a0:.2f} → {a1:.2f})", a1 > a0)
    keep = float(np.mean([p == n.pitch for n, p in zip(mel, newp)]))
    cc = contour_corr([n.pitch for n in mel], newp)
    chk(f"transfer: conserva algo del original (notas {keep:.0%}, contorno {cc:.0%})", keep > 0.1 and cc > 0.45)
    hi_mu = transfer(mel, B, scale, mu=3.0, nu=0.5, iters=40, seed=1)
    chk("transfer: mayor μ → mayor fidelidad", np.mean([p == n.pitch for n, p in zip(mel, hi_mu)]) > keep)
    free = transfer(mel, B, scale, mu=0.3, nu=0.0, iters=40, seed=1)
    tied = transfer(mel, B, scale, mu=0.3, nu=2.0, iters=40, seed=1)
    f0 = float(np.mean([(p % 12) in scale for p in free])); f2 = float(np.mean([(p % 12) in scale for p in tied]))
    chk(f"transfer: ν mantiene la tonalidad (en escala {f0:.0%} con ν=0 → {f2:.0%} con ν=2)", f2 >= 0.95 and f2 > f0)
    # bridge: exactitud frente a fuerza bruta
    left = [Note(0, .5, 65, 80), Note(.5, .5, 67, 80)]
    right = [Note(3, .5, 72, 80)]
    lo, hi = 62, 74
    seq, lp = bridge(B, left, right, 3, scale, "viterbi", lo=lo, hi=hi)
    ref, rlp = brute_force_bridge(B, 67, IV_IDX[2], 72, 3, scale, lo, hi)
    chk(f"bridge Viterbi == fuerza bruta ({seq} vs {ref}; {lp:.3f} vs {rlp:.3f} bits)", seq == ref and abs(lp - rlp) < 1e-6)
    seq2, _ = bridge(A, left, right, 6, scale, "sample", seed=3)
    ok_link = abs(seq2[-1] - 72) <= IV_MAX and all(abs(b - a) <= IV_MAX for a, b in zip([67] + seq2, seq2))
    chk(f"bridge (muestreo exacto) enlaza ambos extremos: {seq2}", ok_link)
    # reproducibilidad de muestreo
    s3, _ = bridge(A, left, right, 6, scale, "sample", seed=3)
    chk("bridge: misma semilla, mismo resultado", s3 == seq2)
    print("SELFTEST", "OK" if ok_all else "FALLO")
    return 0 if ok_all else 1


def build_parser():
    ap = argparse.ArgumentParser(description="Estilo como modelo probabilístico: train/score/blend/transfer/bridge")
    sp = ap.add_subparsers(dest="cmd", required=True)
    t = sp.add_parser("train"); t.add_argument("inputs", nargs="+"); t.add_argument("-o", "--output", required=True); t.add_argument("--name")
    s = sp.add_parser("score"); s.add_argument("model"); s.add_argument("midi"); s.add_argument("--per-bar", action="store_true")
    b = sp.add_parser("blend"); b.add_argument("a"); b.add_argument("b"); b.add_argument("-o", "--output", required=True)
    b.add_argument("--bars", type=int, default=16); b.add_argument("--curve", default="0:0,15:1")
    b.add_argument("--key"); b.add_argument("--seed", type=int, default=0)
    x = sp.add_parser("transfer"); x.add_argument("midi"); x.add_argument("--to", required=True)
    x.add_argument("--from", dest="from_"); x.add_argument("-o", "--output", required=True)
    x.add_argument("--mu", type=float, default=0.6); x.add_argument("--nu", type=float, default=0.5)
    x.add_argument("--iters", type=int, default=40); x.add_argument("--seed", type=int, default=0)
    g = sp.add_parser("bridge"); g.add_argument("left"); g.add_argument("right"); g.add_argument("--model", required=True)
    g.add_argument("-o", "--output", required=True); g.add_argument("--notes", type=int, default=8)
    g.add_argument("--dur", type=float, default=0.5); g.add_argument("--mode", choices=["viterbi", "sample"], default="viterbi")
    g.add_argument("--seed", type=int, default=0)
    sp.add_parser("selftest")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        return {"train": cmd_train, "score": cmd_score, "blend": cmd_blend, "transfer": cmd_transfer,
                "bridge": cmd_bridge}.get(a.cmd, lambda _: selftest())(a)
    except (ValueError, OSError, KeyError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
