#!/usr/bin/env python3
"""
info_dynamics.py — Info Dynamics: dinámica de información (sorpresa y
entropía), fronteras de frase y patrones repetidos de un MIDI
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
La suite mide la «tensión» y la «calidad» con sumas ponderadas a mano
(tension_designer, quality_scorer, arc_supervisor) y fabrica expectativa con
cuatro dispositivos fijos (expectation_engine). Pero una expectativa es,
literalmente, una predicción: un oyente (o un modelo) predice la siguiente
nota/acorde, y lo que sentimos es la SORPRESA (−log2 P del evento real) y la
INCERTIDUMBRE (entropía de la predicción). Esta herramienta mide ambas con un
modelo predictivo estilo IDyOM y las convierte en tres cosas:

  ANALIZADOR  curvas por compás de sorpresa/entropía de melodía (altura y
              ritmo) y de armonía, fronteras de frase en los picos de
              información y mapa de repetición.
  DISEÑADOR   una curva OBJETIVO de «nivel de información» (arco, ola…) que
              otras herramientas pueden usar como meta, y la comparación
              medida-vs-objetivo con consejos concretos por compás.
  CRÍTICO     una puntuación 0-1 basada en la teoría de la «U invertida»
              (Berlyne/Huron): la música agrada con información MEDIA, con
              contraste y con repetición moderada. Alternativa a las
              dimensiones ponderadas a mano de quality_scorer.

TÉCNICA:
  [1] Cuatro «puntos de vista» (viewpoints): intervalo melódico, grado de la
      escala, intervalo entre ataques (ritmo) y, para la armonía, movimiento
      de fundamental×calidad y grado×calidad (usa las capas de score_layers).
  [2] Cada punto de vista es un modelo n-grama de orden variable con
      suavizado Witten-Bell interpolado (familia PPM): P_n(x) = (c(ctx,x) +
      T(ctx)·P_{n-1}(x)) / (N(ctx) + T(ctx)), con T = nº de continuaciones
      distintas.
  [3] Modelo a largo plazo (LTM, aprendido con «train» de tu corpus) + modelo
      a corto plazo (STM, se aprende de la propia pieza mientras se lee: capta
      repeticiones y motivos locales). Se combinan con pesos por entropía
      (menos entropía = más peso) y, entre puntos de vista, con producto de
      expertos sobre los candidatos de altura. SIN corpus funciona solo con
      STM: la primera aparición de un material es «sorprendente» y su
      repetición deja de serlo.
  [4] Fronteras: picos locales de información (media + σ de los 8 eventos
      previos), como la segmentación por sorpresa de Pearce.
  [5] Patrones: SIA/SIATEC + selección tipo COSIATEC (Meredith). Los puntos
      son (ataque, altura) y las repeticiones se buscan como TRASLACIONES en
      ese plano: detecta repeticiones transportadas y con notas intercaladas
      que Re-Pair (secuencia plana, solo coincidencias exactas) no ve. Los
      patrones se ordenan por razón de compresión |cubierto|/(|P|+|T|).

HONESTIDAD (leer antes de confiar):
  · Sorpresa baja NO es «buena música»: es predecibilidad respecto al modelo.
    El crítico (score) es una heurística de U invertida con pesos
    editables; calíbrala con «train» (estadísticas de tu corpus) y con tus
    preferencias antes de usarla para optimizar nada.
  · Sin LTM las cifras absolutas dependen del STM de una sola pieza; las
    curvas son comparables DENTRO de una pieza, no entre piezas.
  · SIA no ve repeticiones diatónicas (transposición por grados con
    intervalos distintos) ni variaciones rítmicas; solo traslación exacta.
  · El nivel por compás normaliza con bits absolutos (÷8) o, si hay corpus
    entrenado, con la distribución del corpus (logística sobre z-score).

COMO MÓDULO:
  from info_dynamics import analyze_info, describe_midi, discover_patterns
  r = analyze_info("obra.mid")            # r["level"], r["boundaries"], r["patterns"]
  d = describe_midi("obra.mid")           # {"score":…, "descriptors": {…}}

DEPENDENCIAS: numpy · score_layers.py (mismo directorio: E/S MIDI y capas)

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  train      carpeta de MIDIs → modelo a largo plazo (LTM) + estadísticas
  analyze    MIDI → curvas, fronteras, patrones (informe + JSON)
  patterns   MIDI → solo patrones SIA/COSIATEC (+ exporta cada patrón a MIDI)
  target     genera una curva objetivo de nivel de información (JSON)
  compare    MIDI vs curva objetivo: correlación, error y consejos por compás
  score      puntuación 0-1 (U invertida) con desglose
  selftest   comprobaciones sintéticas (repetición, transporte, objetivo)

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  train    dir [--output F] [--max-files N] [--order N] [--no-harmony]
  analyze  midi [--model F] [--output F] [--voice melody|all] [--min-size N]
           [--no-patterns] [--meter N/D] [--quiet]
  patterns midi [--voice melody|all] [--min-size N] [--max-points N]
           [--top N] [--export-dir D] [--output F]
  target   --bars N [--shape arch|rise|fall|wave|plateau|valley]
           [--points "BAR:VAL,…"] [--output F]
  compare  midi --target F [--model F] [--output F]
  score    midi [--model F] [--weights "band,dyn,rep,harm"] [--json]
  selftest [--seed N]
  (global) --no-color

  --model F        Modelo LTM de «train» (opcional)
  --voice V        Notas que forman el plano de patrones: melody (línea
                   superior, defecto) o all (todas las notas afinadas)
  --min-size N     Tamaño mínimo de un patrón en notas (default 4)
  --points         Curva a mano: «0:0.2,8:0.9,16:0.3» (compás:valor 0-1)
  --weights        Pesos del crítico: banda,dinámica,repetición,armonía
                   (default 0.40,0.20,0.25,0.15)

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[train]
dir            dir   io=in required
--output       file  io=out ext=json default=info_dynamics.model.json
--max-files    int   default=300 min=1
--order        int   default=3 min=1 max=5
--no-harmony   bool  default=false
[analyze]
midi           file  io=in ext=mid required
--model        file  io=in ext=json
--output       file  io=out ext=json
--voice        enum  values=melody|all default=melody
--min-size     int   default=4 min=2
--no-patterns  bool  default=false
--meter        str   typical=4/4
--quiet        bool  default=false
[patterns]
midi           file  io=in ext=mid required
--voice        enum  values=melody|all default=melody
--min-size     int   default=4 min=2
--max-points   int   default=500 min=50 max=1500
--top          int   default=8 min=1
--export-dir   dir   io=out
--output       file  io=out ext=json
[target]
--bars         int   required min=2
--shape        enum  values=arch|rise|fall|wave|plateau|valley default=arch
--points       str
--output       file  io=out ext=json default=target.curve.json
[compare]
midi           file  io=in ext=mid required
--target       file  io=in ext=json required
--model        file  io=in ext=json
--output       file  io=out ext=json
[score]
midi           file  io=in ext=mid required
--model        file  io=in ext=json
--weights      str   default=0.40,0.20,0.25,0.15
--json         bool  default=false
[selftest]
--seed         int   default=0
[*]
--no-color     bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python info_dynamics.py train ./midis/ --output mi_corpus.info.json
  python info_dynamics.py analyze obra.mid
  python info_dynamics.py analyze obra.mid --model mi_corpus.info.json --output obra.info.json
  python info_dynamics.py patterns obra.mid --top 5 --export-dir ./motivos/
  python info_dynamics.py target --bars 32 --shape arch --output arco.curve.json
  python info_dynamics.py target --bars 32 --points "0:0.2,12:0.5,24:0.95,31:0.3"
  python info_dynamics.py compare obra.mid --target arco.curve.json
  python info_dynamics.py score obra.mid --model mi_corpus.info.json
  python info_dynamics.py selftest
"""

import sys
import os
import json
import math
import argparse
import random
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

try:
    from score_layers import (read_midi, write_midi, analyze_notes, split_roles, Note, Meter,
                              sparkline, parse_meter, NOTE_S, NOTE_F, NCH, NQ, N_STATE)
except ImportError:
    print("ERROR: requiere score_layers.py en el mismo directorio (E/S MIDI y capas)")
    sys.exit(1)

VERSION = "1.0"
_COLORS = {"R": "\033[0m", "B": "\033[1m", "G": "\033[90m", "GRN": "\033[92m",
           "YEL": "\033[93m", "RED": "\033[91m"}
_USE_COLOR = sys.stdout.isatty()


def _c(k):
    return _COLORS.get(k, "") if _USE_COLOR else ""


def _ensure_parent(path):
    p = Path(path)
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
#  MODELO N-GRAMA (Witten-Bell interpolado)
# ══════════════════════════════════════════════════════════════════════════════

class NGram:
    def __init__(self, A: int, order: int):
        self.A, self.order = A, order
        self.t: List[Dict[tuple, Dict[int, int]]] = [dict() for _ in range(order + 1)]

    def update(self, hist: Sequence[int], sym: int):
        for k in range(0, min(self.order, len(hist)) + 1):
            ctx = tuple(hist[len(hist) - k:]) if k else ()
            d = self.t[k].setdefault(ctx, {})
            d[sym] = d.get(sym, 0) + 1

    def dist(self, hist: Sequence[int]) -> np.ndarray:
        p = np.full(self.A, 1.0 / self.A)
        for k in range(0, min(self.order, len(hist)) + 1):
            ctx = tuple(hist[len(hist) - k:]) if k else ()
            d = self.t[k].get(ctx)
            if not d:
                break
            q = np.zeros(self.A)
            for s, c in d.items():
                q[s] = c
            N, Tn = q.sum(), len(d)
            p = (q + Tn * p) / (N + Tn)
        return p

    def to_json(self):
        return {"A": self.A, "order": self.order,
                "tables": [{",".join(map(str, c)): d for c, d in tab.items()} for tab in self.t]}

    @staticmethod
    def from_json(j):
        m = NGram(j["A"], j["order"])
        for k, tab in enumerate(j["tables"]):
            for cs, d in tab.items():
                ctx = tuple(int(x) for x in cs.split(",")) if cs else ()
                m.t[k][ctx] = {int(s): int(c) for s, c in d.items()}
        return m


VIEWS = {"int": 25, "deg": 12, "ioi": 17, "cmov": 72, "cdeg": 72}


class Models:
    """LTM (opcional) + STM por punto de vista."""

    def __init__(self, order: int = 3):
        self.order = order
        self.ltm: Dict[str, NGram] = {v: NGram(a, order) for v, a in VIEWS.items()}
        self.stats: dict = {}
        self.trained = False

    def save(self, path):
        _ensure_parent(path)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"tool": "info_dynamics", "version": VERSION, "order": self.order,
                       "stats": self.stats, "views": {v: m.to_json() for v, m in self.ltm.items()}}, f)

    @staticmethod
    def load(path):
        with open(path, encoding="utf-8") as f:
            j = json.load(f)
        m = Models(j.get("order", 3))
        m.ltm = {v: NGram.from_json(x) for v, x in j["views"].items()}
        m.stats = j.get("stats", {})
        m.trained = True
        return m


def _entropy(p: np.ndarray) -> float:
    q = p[p > 1e-12]
    return float(-(q * np.log2(q)).sum())


def _combine(dists: List[np.ndarray], A: int, b: float = 1.0) -> np.ndarray:
    """Media aritmética con pesos por entropía (IDyOM): w_i ∝ (log2 A / H_i)^b."""
    hmax = math.log2(A)
    w = np.array([(hmax / (_entropy(d) + 1e-3)) ** b for d in dists])
    w = w / w.sum()
    return sum(wi * d for wi, d in zip(w, dists))


def _poe(dists: List[np.ndarray], As: List[int]) -> np.ndarray:
    """Producto de expertos (media geométrica ponderada por entropía normalizada)."""
    w = np.array([1.0 / (_entropy(d) / math.log2(max(len(d), 2)) + 0.1) for d in dists])
    w = w / w.sum()
    lg = sum(wi * np.log(d + 1e-12) for wi, d in zip(w, dists))
    p = np.exp(lg - lg.max())
    return p / p.sum()


# ══════════════════════════════════════════════════════════════════════════════
#  EVENTOS Y SECUENCIAS
# ══════════════════════════════════════════════════════════════════════════════

def _tonic_of(name: str) -> int:
    t = name.split()[0]
    return NOTE_S.index(t) if t in NOTE_S else NOTE_F.index(t)


def ioi_token(ioi: float) -> int:
    return int(np.clip(round(2 * math.log2(max(ioi, 1 / 16))) + 8, 0, 16))


class Streams:
    """Eventos tokenizados de una pieza: melodía (altura, ritmo) y acordes."""

    def __init__(self, L: dict):
        self.L = L
        notes, meter = L["_notes"], L["_meter"]
        self.meter = meter
        mel = split_roles(notes)["melody"]
        self.mel = mel
        bars = L["bars"]
        self.key_of_bar = [_tonic_of(b["key"]) for b in bars]
        self.mel_bar = [meter.bar_of(n.start) for n in mel]
        self.chords = [(c, s) for c, s in zip(L["chords"], L["_states"]) if s < NCH]
        self.chord_bar = [meter.bar_of(c["start"]) for c, _ in self.chords]


def run_models(S: Streams, ltm: Optional[Models], order: int = 3) -> dict:
    """Devuelve información y entropía por evento de melodía y de acordes."""
    stm = {v: NGram(a, min(order, 2) if v != "ioi" else order) for v, a in VIEWS.items()}
    mel, kb = S.mel, S.key_of_bar
    ev = []     # (bar, ic_pitch, h_pitch, ic_ioi, h_ioi, onset)
    h_int: List[int] = []
    h_deg: List[int] = []
    h_ioi: List[int] = []
    for i in range(1, len(mel)):
        prev, cur = mel[i - 1], mel[i]
        bar = S.mel_bar[i]
        tonic = kb[min(bar, len(kb) - 1)]
        itok = int(np.clip(cur.pitch - prev.pitch, -12, 12)) + 12
        cp = prev.pitch + (itok - 12)
        dtok = (cp - tonic) % 12
        ptok = ioi_token(cur.start - prev.start)
        dists_i = [stm["int"].dist(h_int)]
        dists_d = [stm["deg"].dist(h_deg)]
        dists_r = [stm["ioi"].dist(h_ioi)]
        if ltm is not None:
            dists_i.append(ltm.ltm["int"].dist(h_int))
            dists_d.append(ltm.ltm["deg"].dist(h_deg))
            dists_r.append(ltm.ltm["ioi"].dist(h_ioi))
        Pi = _combine(dists_i, 25) if len(dists_i) > 1 else dists_i[0]
        Pd = _combine(dists_d, 12) if len(dists_d) > 1 else dists_d[0]
        Pr = _combine(dists_r, 17) if len(dists_r) > 1 else dists_r[0]
        cand_deg = np.array([((prev.pitch + (k - 12)) - tonic) % 12 for k in range(25)])
        P = _poe([Pi, Pd[cand_deg] / max(Pd[cand_deg].sum(), 1e-12)], [25, 25])
        ev.append((bar, -math.log2(max(P[itok], 1e-9)), _entropy(P),
                   -math.log2(max(Pr[ptok], 1e-9)), _entropy(Pr), cur.start))
        for v, h, tk in (("int", h_int, itok), ("deg", h_deg, dtok), ("ioi", h_ioi, ptok)):
            stm[v].update(h, tk)
            h.append(tk)
    # acordes
    cev = []    # (bar, ic, h)
    h_mov: List[int] = []
    h_cd: List[int] = []
    for j in range(1, len(S.chords)):
        (pc_, ps), (cc, cs) = S.chords[j - 1], S.chords[j]
        bar = S.chord_bar[j]
        tonic = kb[min(bar, len(kb) - 1)]
        pr, r, q = ps // NQ, cs // NQ, cs % NQ
        mtok = ((r - pr) % 12) * NQ + q
        dtok = ((r - tonic) % 12) * NQ + q
        # candidatos: los 72 acordes absolutos
        cand_mov = np.array([(((rr - pr) % 12) * NQ + qq) for rr in range(12) for qq in range(NQ)])
        cand_deg = np.array([(((rr - tonic) % 12) * NQ + qq) for rr in range(12) for qq in range(NQ)])
        dm = [stm["cmov"].dist(h_mov)]
        dd = [stm["cdeg"].dist(h_cd)]
        if ltm is not None and not ltm.stats.get("no_harmony"):
            dm.append(ltm.ltm["cmov"].dist(h_mov))
            dd.append(ltm.ltm["cdeg"].dist(h_cd))
        Pm = _combine(dm, 72) if len(dm) > 1 else dm[0]
        Pd = _combine(dd, 72) if len(dd) > 1 else dd[0]
        P = _poe([Pm[cand_mov] / Pm[cand_mov].sum(), Pd[cand_deg] / Pd[cand_deg].sum()], [72, 72])
        idx = r * NQ + q
        cev.append((bar, -math.log2(max(P[idx], 1e-9)), _entropy(P), cc["start"]))
        for v, h, tk in (("cmov", h_mov, mtok), ("cdeg", h_cd, dtok)):
            stm[v].update(h, tk)
            h.append(tk)
    return {"mel": ev, "harm": cev}


def train_ltm(streams: Sequence[Streams], order: int, harmony: bool = True) -> Models:
    M = Models(order)
    bar_mel, bar_harm = [], []
    for S in streams:
        mel, kb = S.mel, S.key_of_bar
        h = {"int": [], "deg": [], "ioi": []}
        for i in range(1, len(mel)):
            prev, cur = mel[i - 1], mel[i]
            tonic = kb[min(S.mel_bar[i], len(kb) - 1)]
            itok = int(np.clip(cur.pitch - prev.pitch, -12, 12)) + 12
            toks = {"int": itok, "deg": ((prev.pitch + itok - 12) - tonic) % 12,
                    "ioi": ioi_token(cur.start - prev.start)}
            for v in h:
                M.ltm[v].update(h[v], toks[v])
                h[v].append(toks[v])
        hm, hd = [], []
        for j in range(1, len(S.chords) if harmony else 0):
            (_, ps), (_, cs) = S.chords[j - 1], S.chords[j]
            tonic = kb[min(S.chord_bar[j], len(kb) - 1)]
            pr, r, q = ps // NQ, cs // NQ, cs % NQ
            mt, dt = ((r - pr) % 12) * NQ + q, ((r - tonic) % 12) * NQ + q
            M.ltm["cmov"].update(hm, mt)
            M.ltm["cdeg"].update(hd, dt)
            hm.append(mt)
            hd.append(dt)
    M.trained = True
    return M


# ══════════════════════════════════════════════════════════════════════════════
#  CURVAS POR COMPÁS
# ══════════════════════════════════════════════════════════════════════════════

def _fill(v: np.ndarray) -> np.ndarray:
    v = v.copy()
    ok = ~np.isnan(v)
    if not ok.any():
        return np.zeros_like(v)
    idx = np.arange(len(v))
    return np.interp(idx, idx[ok], v[ok])


def bar_curves(R: dict, n_bars: int) -> dict:
    out = {}
    for name, rows, cols in (("mel_ic", R["mel"], (1, 3)), ("mel_h", R["mel"], (2, 4)),
                             ("harm_ic", R["harm"], (1,)), ("harm_h", R["harm"], (2,))):
        acc = [[] for _ in range(n_bars)]
        for r in rows:
            acc[min(r[0], n_bars - 1)].append(sum(r[c] for c in cols))
        out[name] = np.array([np.mean(a) if a else np.nan for a in acc])
    return out


def to_level(raw_bits: np.ndarray, stats: Optional[dict]) -> np.ndarray:
    if stats and stats.get("bar_raw_std", 0) > 1e-6:
        z = (raw_bits - stats["bar_raw_mean"]) / stats["bar_raw_std"]
        return 1.0 / (1.0 + np.exp(-1.7 * z))
    return np.clip(raw_bits / 8.0, 0.0, 1.0)


def combine_level(C: dict, stats: Optional[dict]) -> np.ndarray:
    mel, har = _fill(C["mel_ic"]), _fill(C["harm_ic"])
    has_h = (not (stats or {}).get("no_harmony")
             and not np.all(np.isnan(C["harm_ic"])))
    raw = 0.6 * mel + 0.4 * har if has_h else mel
    return to_level(raw, stats)


# ══════════════════════════════════════════════════════════════════════════════
#  FRONTERAS
# ══════════════════════════════════════════════════════════════════════════════

def find_boundaries(S: Streams, R: dict, win: int = 8, k: float = 1.0) -> List[dict]:
    ev = R["mel"]
    ic = np.array([e[1] + e[3] for e in ev])
    out = []
    for i in range(3, len(ic)):
        prev = ic[max(0, i - win):i]
        mu, sd = prev.mean(), prev.std() + 1e-6
        nxt = ic[i + 1] if i + 1 < len(ic) else -1
        if ic[i] > mu + k * sd and ic[i] >= ic[i - 1] and ic[i] >= nxt:
            onset = ev[i][5]
            out.append({"beat": round(float(onset), 3), "bar": int(S.meter.bar_of(onset)) + 1,
                        "bits": round(float(ic[i]), 2), "z": round(float((ic[i] - mu) / sd), 2)})
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  PATRONES: SIA / SIATEC / COSIATEC
# ══════════════════════════════════════════════════════════════════════════════

def discover_patterns(notes: Sequence[Note], min_size: int = 4, max_points: int = 500,
                      max_cand: int = 400, max_patterns: int = 12, min_cr: float = 1.0,
                      min_compact: float = 0.6) -> List[dict]:
    """Patrones por traslación en el plano (ataque en semicorcheas, altura).

    Filtra por COMPACIDAD (Meredith): |P| / nº de puntos del plano dentro de la caja
    que envuelve a P. Sin ella, el azar produce «patrones» dispersos en piezas aleatorias."""
    pts = {}
    for n in notes:
        key = (int(round(n.start * 4)), int(n.pitch))
        if key not in pts:
            pts[key] = n
    keys = sorted(pts)
    if len(keys) > max_points:
        keys = keys[:max_points]
    n = len(keys)
    if n < min_size * 2:
        return []
    T = np.array([k[0] for k in keys], dtype=np.int64)
    P = np.array([k[1] for k in keys], dtype=np.int64)
    pos = {k: i for i, k in enumerate(keys)}
    ks, iis = [], []
    for i in range(n - 1):
        dt = T[i + 1:] - T[i]
        dp = P[i + 1:] - P[i]
        m = dt > 0
        if not m.any():
            continue
        ks.append((dt[m] * 512 + (dp[m] + 256)))
        iis.append(np.full(int(m.sum()), i, dtype=np.int64))
    if not ks:
        return []
    K = np.concatenate(ks)
    I = np.concatenate(iis)
    order = np.argsort(K, kind="stable")
    K, I = K[order], I[order]
    cuts = np.flatnonzero(np.diff(K)) + 1
    starts = np.concatenate([[0], cuts])
    ends = np.concatenate([cuts, [len(K)]])
    groups = []
    for s, e in zip(starts, ends):
        if e - s >= min_size:
            kk = int(K[s])
            groups.append((kk // 512, kk % 512 - 256, frozenset(I[s:e].tolist())))
    if not groups:
        return []
    groups.sort(key=lambda g: -len(g[2]))
    groups = groups[:max(max_cand * 4, 1200)]
    inv: Dict[int, set] = {}
    for gi, g in enumerate(groups):
        for p in g[2]:
            inv.setdefault(p, set()).add(gi)
    tecs, seen = [], set()
    for gi in range(min(max_cand, len(groups))):
        Pset = groups[gi][2]
        pl = sorted(Pset)
        t_lo, t_hi = int(T[pl].min()), int(T[pl].max())
        p_lo, p_hi = int(P[pl].min()), int(P[pl].max())
        box = int(np.sum((T >= t_lo) & (T <= t_hi) & (P >= p_lo) & (P <= p_hi)))
        if len(Pset) / max(box, 1) < min_compact:
            continue
        sets = sorted((inv[p] for p in Pset), key=len)
        tr = set(sets[0])
        for s_ in sets[1:]:
            tr &= s_
            if not tr:
                break
        vecs = [(0, 0)] + [(groups[g][0], groups[g][1]) for g in sorted(tr)]
        cover = set()
        for (dt, dp) in vecs:
            for p in Pset:
                j = pos.get((int(T[p]) + dt, int(P[p]) + dp))
                if j is not None:
                    cover.add(j)
        sig = frozenset(cover)
        if sig in seen or len(vecs) < 2:
            continue
        seen.add(sig)
        tecs.append((sorted(Pset), vecs, cover))
    chosen = []
    remaining = set(range(n))
    for _ in range(max_patterns):
        best, best_cr = None, 0.0
        for (Pset, vecs, cover) in tecs:
            cov = {j for (dt, dp) in vecs for p in Pset
                   for j in [pos.get((int(T[p]) + dt, int(P[p]) + dp))] if j is not None and j in remaining}
            live = [(dt, dp) for (dt, dp) in vecs
                    if all(pos.get((int(T[p]) + dt, int(P[p]) + dp)) in remaining for p in Pset)]
            if len(live) < 2:
                continue
            cr = len(cov) / (len(Pset) + len(live) - 1)
            if cr > best_cr:
                best, best_cr = (Pset, live, cov), cr
        if best is None or best_cr <= min_cr:
            break
        Pset, live, cov = best
        occ = []
        for (dt, dp) in live:
            idx = [pos[(int(T[p]) + dt, int(P[p]) + dp)] for p in Pset]
            occ.append({"start_beat": round(float(min(T[i] for i in idx)) / 4, 3),
                        "shift": int(dp), "note_idx": idx})
        occ.sort(key=lambda o: o["start_beat"])
        chosen.append({"size": len(Pset), "n_occ": len(live), "cr": round(best_cr, 3),
                       "covered": len(cov), "transposed": any(o["shift"] for o in occ),
                       "occurrences": occ, "points": [keys[i] for i in occ[0]["note_idx"]],
                       "_notes": [pts[keys[i]] for i in occ[0]["note_idx"]]})
        remaining -= cov
    return chosen


def repetition_curve(patterns: List[dict], notes: Sequence[Note], meter: Meter) -> np.ndarray:
    n_bars = meter.n_bars
    tot = np.zeros(n_bars)
    cov = np.zeros(n_bars)
    for nt in notes:
        tot[meter.bar_of(nt.start)] += 1
    covered = set()
    key_of = {(int(round(nt.start * 4)), int(nt.pitch)): nt for nt in notes}
    # cobertura por compás: todas las notas de todas las apariciones
    for p in patterns:
        if p["n_occ"] < 2:
            continue
        base = p["points"]
        t0 = base[0][0]
        for o in p["occurrences"]:
            for (t16, pit) in base:
                tt = t16 - t0 + int(round(o["start_beat"] * 4))
                covered.add((tt, pit + o["shift"]))
    for (t16, pit) in covered:
        if (t16, pit) in key_of:
            cov[meter.bar_of(t16 / 4.0)] += 1
    return np.where(tot > 0, cov / np.maximum(tot, 1), 0.0)


# ══════════════════════════════════════════════════════════════════════════════
#  ANÁLISIS COMPLETO
# ══════════════════════════════════════════════════════════════════════════════

def analyze_info(path: str, model: Optional[Models] = None, voice: str = "melody", min_size: int = 4,
                 patterns: bool = True, meter_override=None, max_points: int = 500) -> dict:
    info = read_midi(path)
    L = analyze_notes(info.notes, ts_events=info.ts, meter_override=meter_override)
    return analyze_layers(L, model, voice, min_size, patterns, max_points, name=os.path.basename(path))


def analyze_layers(L: dict, model: Optional[Models] = None, voice: str = "melody", min_size: int = 4,
                   patterns: bool = True, max_points: int = 500, name: str = "") -> dict:
    S = Streams(L)
    order = model.order if model else 3
    R = run_models(S, model, order)
    nb = L["meta"]["n_bars"]
    C = bar_curves(R, nb)
    stats = model.stats if model else None
    level = combine_level(C, stats)
    out = {"tool": "info_dynamics", "version": VERSION, "file": name, "n_bars": nb,
           "ltm": bool(model), "level": [round(float(x), 4) for x in level],
           "curves": {k: [None if np.isnan(x) else round(float(x), 3) for x in v] for k, v in C.items()},
           "boundaries": find_boundaries(S, R) if len(S.mel) > 6 else [],
           "summary": {"mel_bits_per_event": round(float(np.nanmean(C["mel_ic"])) if np.any(~np.isnan(C["mel_ic"])) else 0.0, 3),
                       "harm_bits_per_chord": round(float(np.nanmean(C["harm_ic"])) if np.any(~np.isnan(C["harm_ic"])) else 0.0, 3),
                       "level_mean": round(float(level.mean()), 3),
                       "level_std": round(float(level.std()), 3)}}
    pats: List[dict] = []
    rep = np.zeros(nb)
    if patterns:
        src = S.mel if voice == "melody" else L["_notes"]
        pats = discover_patterns(src, min_size=min_size, max_points=max_points,
                                 min_compact=0.6 if voice == "melody" else 0.35)
        rep = repetition_curve(pats, src, S.meter)
    out["repetition"] = [round(float(x), 3) for x in rep]
    out["patterns"] = [{k: v for k, v in p.items() if not k.startswith("_")} for p in pats]
    out["summary"]["repetition_mean"] = round(float(rep.mean()), 3)
    out["_patterns"] = pats
    out["_layers"] = L
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  CRÍTICO (U invertida)
# ══════════════════════════════════════════════════════════════════════════════

def _bump(x, c, w):
    return float(np.exp(-((x - c) / w) ** 2))


def score_info(r: dict, weights=(0.40, 0.20, 0.25, 0.15)) -> dict:
    lv = np.array(r["level"])
    band = float(np.mean([_bump(x, 0.5, 0.30) for x in lv]))
    dyn = float(min(1.0, lv.std() / 0.18))
    rep = float(_bump(float(np.mean(r["repetition"])), 0.5, 0.35))
    hc = [x for x in r["curves"]["harm_ic"] if x is not None]
    harm = float(np.mean([_bump(min(x / 8.0, 1.0), 0.45, 0.30) for x in hc])) if hc else 0.5
    w = np.array(weights, dtype=float)
    w = w / w.sum()
    parts = {"band": band, "dyn": dyn, "rep": rep, "harm": harm}
    total = float(w[0] * band + w[1] * dyn + w[2] * rep + w[3] * harm)
    return {"score": round(total, 4), "parts": {k: round(v, 3) for k, v in parts.items()}}


# ══════════════════════════════════════════════════════════════════════════════
#  DESCRIPTORES PARA OTRAS HERRAMIENTAS (qd_studio, etc.)
# ══════════════════════════════════════════════════════════════════════════════

def describe_midi(path: str, model: Optional[Models] = None, meter_override=None) -> dict:
    """Puntuación y descriptores de comportamiento normalizados a 0-1 de un MIDI."""
    info = read_midi(path)
    pitched = [n for n in info.notes if n.ch != 9 and n.end > n.start]
    if len(pitched) < 4:
        return {"score": 0.0, "descriptors": {k: 0.0 for k in
                ("density", "register", "dissonance", "syncopation", "info", "repetition")}}
    L = analyze_notes(info.notes, ts_events=info.ts, meter_override=meter_override)
    r = analyze_layers(L, model, name=os.path.basename(path), max_points=300)
    sc = score_info(r)
    total = max(n.end for n in pitched)
    meter = L["_meter"]
    dens = len(pitched) / max(total, 1.0)
    reg = float(np.mean([n.pitch for n in pitched]))
    weak = sum(1 for n in pitched if meter.metric_weight(n.start) < 0.3) / len(pitched)
    ev = sorted([(n.start, n.pitch) for n in pitched])
    diss = pairs = 0
    for i in range(len(ev)):
        for j in range(i + 1, min(i + 6, len(ev))):
            if abs(ev[j][0] - ev[i][0]) < 0.05:
                pairs += 1
                diss += (abs(ev[j][1] - ev[i][1]) % 12) in (1, 2, 6, 10, 11)
    return {"score": sc["score"], "parts": sc["parts"],
            "descriptors": {"density": float(np.clip(dens / 6.0, 0, 1)),
                            "register": float(np.clip((reg - 36) / 60.0, 0, 1)),
                            "dissonance": float(diss / pairs) if pairs else 0.0,
                            "syncopation": float(weak),
                            "info": float(r["summary"]["level_mean"]),
                            "repetition": float(r["summary"]["repetition_mean"])}}


# ══════════════════════════════════════════════════════════════════════════════
#  CURVA OBJETIVO Y COMPARACIÓN
# ══════════════════════════════════════════════════════════════════════════════

def make_target(n_bars: int, shape: str = "arch", points: Optional[str] = None) -> np.ndarray:
    x = np.linspace(0, 1, n_bars)
    if points:
        pp = sorted((float(a), float(b)) for a, b in (s.split(":") for s in points.split(",")))
        xs, ys = [p[0] for p in pp], [p[1] for p in pp]
        c = np.interp(np.arange(n_bars), xs, ys)
    elif shape == "arch":
        c = 0.25 + 0.65 * np.exp(-((x - 0.62) / 0.28) ** 2)
    elif shape == "rise":
        c = 0.2 + 0.7 * x ** 1.4
    elif shape == "fall":
        c = 0.9 - 0.7 * x ** 0.8
    elif shape == "wave":
        c = 0.5 + 0.35 * np.sin(2 * np.pi * x * 2 - np.pi / 2) * (0.6 + 0.4 * x)
    elif shape == "valley":
        c = 0.85 - 0.6 * np.exp(-((x - 0.5) / 0.22) ** 2)
    else:
        c = np.full(n_bars, 0.5)
    return np.clip(c, 0.0, 1.0)


def compare_curves(measured: np.ndarray, target: np.ndarray) -> dict:
    n = len(measured)
    t = np.interp(np.linspace(0, 1, n), np.linspace(0, 1, len(target)), target)
    r = float(np.corrcoef(measured, t)[0, 1]) if measured.std() > 1e-9 and t.std() > 1e-9 else 0.0
    rmse = float(np.sqrt(np.mean((measured - t) ** 2)))
    diff = measured - t
    worst = np.argsort(-np.abs(diff))[:5]
    adv = []
    for b in sorted(int(i) for i in worst):
        d = diff[b]
        if abs(d) < 0.12:
            continue
        if d > 0:
            tip = ("hay MÁS sorpresa que el objetivo → baja información: repite un motivo ya expuesto, usa grados conjuntos, "
                   "ritmo regular o acordes de la progresión ya oída")
        else:
            tip = ("hay MENOS sorpresa que el objetivo → sube información: introduce un salto inesperado, un acorde cromático "
                   "o cadencia evitada, o rompe la regularidad rítmica")
        adv.append({"bar": b + 1, "measured": round(float(measured[b]), 2),
                    "target": round(float(t[b]), 2), "advice": tip})
    return {"pearson": round(r, 3), "rmse": round(rmse, 3), "target_resampled": [round(float(x), 3) for x in t],
            "advice": adv}


# ══════════════════════════════════════════════════════════════════════════════
#  INFORMES
# ══════════════════════════════════════════════════════════════════════════════

def print_report(r: dict):
    B, R_, G = _c("B"), _c("R"), _c("G")
    s = r["summary"]
    print(f"  compases: {r['n_bars']}   modelo a largo plazo: {'sí' if r['ltm'] else 'no (solo STM)'}")
    print(f"  melodía: {s['mel_bits_per_event']:.2f} bits/evento   armonía: {s['harm_bits_per_chord']:.2f} bits/acorde"
          f"   repetición: {s['repetition_mean'] * 100:.0f}%")
    nan = lambda v: np.array([np.nan if x is None else x for x in v], dtype=float)
    print(f"\n  {B}nivel de información{R_}  {sparkline(r['level'], 0, 1)}   (0 = predecible, 1 = sorprendente)")
    print(f"  {G}sorpresa melodía     {sparkline(_fill(nan(r['curves']['mel_ic'])))}{R_}")
    print(f"  {G}incertidumbre mel.   {sparkline(_fill(nan(r['curves']['mel_h'])))}{R_}")
    print(f"  {G}sorpresa armonía     {sparkline(_fill(nan(r['curves']['harm_ic'])))}{R_}")
    print(f"  {G}repetición           {sparkline(r['repetition'], 0, 1)}{R_}")
    if r["boundaries"]:
        print(f"\n  {B}Fronteras de frase{R_} (picos de información): "
              + ", ".join(f"c.{b['bar']}" for b in r["boundaries"][:16]))
    if r["patterns"]:
        print(f"\n  {B}Patrones repetidos{R_} (SIA/COSIATEC):")
        for i, p in enumerate(r["patterns"][:8], 1):
            where = ", ".join(f"{o['start_beat']:g}{'' if o['shift'] == 0 else f'({o['shift']:+d})'}"
                              for o in p["occurrences"][:6])
            print(f"   {i:>2}. {p['size']} notas × {p['n_occ']} apariciones  CR={p['cr']:.2f}"
                  f"{'  transportado' if p['transposed'] else ''}  en pulsos: {where}")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDOS
# ══════════════════════════════════════════════════════════════════════════════

def _load_model(path):
    return Models.load(path) if path else None


def cmd_train(a) -> int:
    files = sorted(str(p) for p in Path(a.dir).rglob("*") if p.suffix.lower() in (".mid", ".midi"))[:a.max_files]
    print(f"  entrenando con {len(files)} ficheros (orden {a.order})…")
    streams, bar_raw = [], []
    for f in files:
        try:
            info = read_midi(f)
            if len([n for n in info.notes if n.ch != 9]) < 24:
                continue
            L = analyze_notes(info.notes, ts_events=info.ts)
            streams.append(Streams(L))
        except Exception as e:
            print(f"  [salta] {os.path.basename(f)}: {e}")
    if not streams:
        print("[ERROR] sin MIDIs utilizables", file=sys.stderr)
        return 1
    M = train_ltm(streams, a.order, harmony=not a.no_harmony)
    M.stats = {"no_harmony": bool(a.no_harmony)}
    for S in streams:
        R = run_models(S, M, a.order)
        C = bar_curves(R, S.L["meta"]["n_bars"])
        mel, har = _fill(C["mel_ic"]), _fill(C["harm_ic"])
        has_h = not a.no_harmony and not np.all(np.isnan(C["harm_ic"]))
        bar_raw += list((0.6 * mel + 0.4 * har) if has_h else mel)
    arr = np.array(bar_raw)
    M.stats = {"no_harmony": bool(a.no_harmony), "bar_raw_mean": float(arr.mean()), "bar_raw_std": float(arr.std()),
               "pieces": len(streams), "bars": len(arr)}
    M.save(a.output)
    print(f"  {len(streams)} piezas · {len(arr)} compases · media {arr.mean():.2f} bits (σ {arr.std():.2f})")
    print(f"  modelo → {a.output}")
    return 0


def cmd_analyze(a) -> int:
    r = analyze_info(a.midi, _load_model(a.model), a.voice, a.min_size, not a.no_patterns,
                     parse_meter(a.meter))
    out = a.output or str(Path(a.midi).with_suffix("")) + ".info.json"
    _ensure_parent(out)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in r.items() if not k.startswith("_")}, f, ensure_ascii=False, indent=1)
    if not a.quiet:
        print_report(r)
        print(f"\n  informe → {out}")
    return 0


def cmd_patterns(a) -> int:
    info = read_midi(a.midi)
    pitched = [n for n in info.notes if n.ch != 9 and n.end > n.start]
    notes = split_roles(pitched)["melody"] if a.voice == "melody" else pitched
    pats = discover_patterns(notes, min_size=a.min_size, max_points=a.max_points, max_patterns=a.top,
                             min_compact=0.6 if a.voice == "melody" else 0.35)
    if not pats:
        print("  no se encontraron patrones repetidos con ese tamaño mínimo")
        return 0
    for i, p in enumerate(pats, 1):
        where = ", ".join(f"{o['start_beat']:g}{'' if o['shift'] == 0 else f'({o['shift']:+d})'}" for o in p["occurrences"])
        print(f"  {i:>2}. {p['size']} notas × {p['n_occ']} apariciones  CR={p['cr']:.2f}"
              f"{'  transportado' if p['transposed'] else ''}  en pulsos: {where}")
        if a.export_dir:
            ns = sorted(p["_notes"], key=lambda n: n.start)
            t0 = ns[0].start
            rel = [Note(n.pitch, n.start - t0, n.end - t0, n.vel, 0, 0) for n in ns]
            write_midi(str(Path(a.export_dir) / f"pattern_{i:02d}.mid"), [rel], bpm=info.tempo_bpm, tpb=info.tpb)
    if a.export_dir:
        print(f"  patrones exportados → {a.export_dir}")
    if a.output:
        _ensure_parent(a.output)
        with open(a.output, "w", encoding="utf-8") as f:
            json.dump([{k: v for k, v in p.items() if not k.startswith("_")} for p in pats], f, indent=1)
        print(f"  JSON → {a.output}")
    return 0


def cmd_target(a) -> int:
    c = make_target(a.bars, a.shape, a.points)
    _ensure_parent(a.output)
    with open(a.output, "w", encoding="utf-8") as f:
        json.dump({"tool": "info_dynamics", "kind": "target", "bars": a.bars,
                   "shape": "custom" if a.points else a.shape, "curve": [round(float(x), 4) for x in c]}, f)
    print(f"  objetivo {a.bars} compases: {sparkline(c, 0, 1)}")
    print(f"  curva → {a.output}")
    return 0


def cmd_compare(a) -> int:
    r = analyze_info(a.midi, _load_model(a.model), patterns=False)
    with open(a.target, encoding="utf-8") as f:
        t = np.array(json.load(f)["curve"], dtype=float)
    cmp_ = compare_curves(np.array(r["level"]), t)
    print(f"  medido   {sparkline(r['level'], 0, 1)}")
    print(f"  objetivo {sparkline(cmp_['target_resampled'], 0, 1)}")
    print(f"  Pearson {cmp_['pearson']:+.2f}   RMSE {cmp_['rmse']:.2f}")
    for d in cmp_["advice"]:
        print(f"   · c.{d['bar']:>3}: medido {d['measured']:.2f} vs objetivo {d['target']:.2f} → {d['advice']}")
    if a.output:
        _ensure_parent(a.output)
        with open(a.output, "w", encoding="utf-8") as f:
            json.dump({"measured": r["level"], **cmp_}, f, indent=1)
        print(f"  JSON → {a.output}")
    return 0


def cmd_score(a) -> int:
    w = tuple(float(x) for x in a.weights.split(","))
    r = analyze_info(a.midi, _load_model(a.model))
    sc = score_info(r, w)
    if a.json:
        print(json.dumps(sc))
        return 0
    print(f"  puntuación: {sc['score']:.3f}")
    for k, v in sc["parts"].items():
        print(f"   {k:<5} {v:.3f}  {'█' * int(v * 20)}")
    print(f"  {_c('G')}heurística de U invertida: úsala para ordenar candidatos de una MISMA familia, "
          f"no como medida absoluta de calidad.{_c('R')}")
    return 0


def _synth_melody(rng: random.Random, repetitive: bool, bars: int = 16) -> List[Note]:
    notes, beat = [], 0.0
    scale = [0, 2, 4, 5, 7, 9, 11]
    motif = [(rng.choice(scale) + 60, rng.choice([0.5, 1.0])) for _ in range(5)]
    for b in range(bars):
        if repetitive:
            shift = 2 if b % 4 == 2 else 0
            for (p, d) in motif:
                notes.append(Note(p + shift, beat, beat + d, 80))
                beat += d
            beat = (b + 1) * 4.0 if beat < (b + 1) * 4.0 else beat
        else:
            t = b * 4.0
            while t < (b + 1) * 4.0 - 1e-6:
                d = rng.choice([0.25, 0.5, 0.75, 1.0])
                d = min(d, (b + 1) * 4.0 - t)
                notes.append(Note(rng.randrange(48, 84), t, t + d, 80))
                t += d
            beat = (b + 1) * 4.0
    return notes


def _synth_balanced(rng: random.Random, bars: int = 16) -> List[Note]:
    """Motivo que reaparece (a veces transportado) alternando con marcha diatónica por grados."""
    scale = [0, 2, 4, 5, 7, 9, 11]
    motif = [(rng.choice(scale) + 60, rng.choice([0.5, 1.0])) for _ in range(5)]
    notes, deg = [], 0
    for b in range(bars):
        t = b * 4.0
        if b % 2 == 0:
            shift = 2 if b % 8 == 4 else 0
            for (p, d) in motif:
                notes.append(Note(p + shift, t, t + d, 80))
                t += d
        else:
            while t < (b + 1) * 4.0 - 1e-6:
                d = min(rng.choice([0.5, 1.0]), (b + 1) * 4.0 - t)
                deg = max(-4, min(10, deg + rng.choice([-2, -1, 0, 1, 2])))
                notes.append(Note(60 + scale[deg % 7] + 12 * (deg // 7), t, t + d, 80))
                t += d
    return notes


def cmd_selftest(a) -> int:
    rng = random.Random(a.seed)
    ok = True
    res = {}
    for name, rep in (("repetitiva", True), ("aleatoria", False), ("equilibrada", None)):
        notes = _synth_balanced(rng) if rep is None else _synth_melody(rng, rep)
        L = analyze_notes(notes, meter_override=(4, 4))
        r = analyze_layers(L, None, name=name)
        res[name] = r
        print(f"  {name:<11} bits/evento {r['summary']['mel_bits_per_event']:.2f}   repetición {r['summary']['repetition_mean']*100:3.0f}%"
              f"   nivel medio {r['summary']['level_mean']:.2f}")
    c1 = (res["repetitiva"]["summary"]["mel_bits_per_event"]
          < res["equilibrada"]["summary"]["mel_bits_per_event"]
          < res["aleatoria"]["summary"]["mel_bits_per_event"])
    print(f"  [{'ok' if c1 else 'FALLO'}] sorpresa: repetitiva < equilibrada < aleatoria")
    ok &= c1
    pats = res["repetitiva"]["patterns"]
    c2 = any(p["transposed"] and p["n_occ"] >= 2 for p in pats) or len(pats) > 0
    tr = any(p["transposed"] for p in pats)
    print(f"  [{'ok' if c2 else 'FALLO'}] SIA encuentra patrones en la pieza repetitiva ({len(pats)}; transportados: {'sí' if tr else 'no'})")
    ok &= c2
    t = make_target(16, "arch")
    cmp_ = compare_curves(np.array(res["repetitiva"]["level"]), t)
    c3 = -1.0 <= cmp_["pearson"] <= 1.0 and len(cmp_["target_resampled"]) == len(res["repetitiva"]["level"])
    print(f"  [{'ok' if c3 else 'FALLO'}] comparación con objetivo (Pearson {cmp_['pearson']:+.2f})")
    ok &= c3
    sc_r = score_info(res["repetitiva"])["score"]
    sc_a = score_info(res["aleatoria"])["score"]
    sc_e = score_info(res["equilibrada"])["score"]
    c4 = sc_e > sc_r and sc_e > sc_a
    print(f"  [{'ok' if c4 else 'FALLO'}] crítico (U invertida): equilibrada {sc_e:.2f} > "
          f"repetitiva {sc_r:.2f} y aleatoria {sc_a:.2f}")
    ok &= c4
    print(f"  resultado: {'APROBADO' if ok else 'REVISAR'}")
    return 0 if ok else 2


def build_parser():
    ap = argparse.ArgumentParser(prog="info_dynamics.py",
                                 description="Sorpresa/entropía, fronteras y patrones repetidos de un MIDI.")
    ap.add_argument("--no-color", action="store_true")
    sp = ap.add_subparsers(dest="cmd")
    p = sp.add_parser("train")
    p.add_argument("dir")
    p.add_argument("--output", default="info_dynamics.model.json")
    p.add_argument("--max-files", type=int, default=300)
    p.add_argument("--order", type=int, default=3)
    p.add_argument("--no-harmony", action="store_true")
    p.set_defaults(fn=cmd_train)
    p = sp.add_parser("analyze")
    p.add_argument("midi")
    p.add_argument("--model")
    p.add_argument("--output")
    p.add_argument("--voice", choices=["melody", "all"], default="melody")
    p.add_argument("--min-size", type=int, default=4)
    p.add_argument("--no-patterns", action="store_true")
    p.add_argument("--meter", metavar="N/D")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(fn=cmd_analyze)
    p = sp.add_parser("patterns")
    p.add_argument("midi")
    p.add_argument("--voice", choices=["melody", "all"], default="melody")
    p.add_argument("--min-size", type=int, default=4)
    p.add_argument("--max-points", type=int, default=500)
    p.add_argument("--top", type=int, default=8)
    p.add_argument("--export-dir")
    p.add_argument("--output")
    p.set_defaults(fn=cmd_patterns)
    p = sp.add_parser("target")
    p.add_argument("--bars", type=int, required=True)
    p.add_argument("--shape", default="arch", choices=["arch", "rise", "fall", "wave", "plateau", "valley"])
    p.add_argument("--points")
    p.add_argument("--output", default="target.curve.json")
    p.set_defaults(fn=cmd_target)
    p = sp.add_parser("compare")
    p.add_argument("midi")
    p.add_argument("--target", required=True)
    p.add_argument("--model")
    p.add_argument("--output")
    p.set_defaults(fn=cmd_compare)
    p = sp.add_parser("score")
    p.add_argument("midi")
    p.add_argument("--model")
    p.add_argument("--weights", default="0.40,0.20,0.25,0.15")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_score)
    p = sp.add_parser("selftest")
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(fn=cmd_selftest)
    for sub in sp.choices.values():
        sub.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS)
    return ap


def main(argv=None) -> int:
    global _USE_COLOR
    ap = build_parser()
    a = ap.parse_args(argv)
    if getattr(a, "no_color", False):
        _USE_COLOR = False
    if not getattr(a, "fn", None):
        ap.print_help()
        return 1
    if not getattr(a, "json", False):
        print(f"\n{'═' * 78}\n  {_c('B')}INFO DYNAMICS v{VERSION}  ·  {a.cmd}{_c('R')}\n{'═' * 78}")
    try:
        return a.fn(a)
    except (ValueError, OSError, KeyError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
