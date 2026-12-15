#!/usr/bin/env python3
"""
qd_studio.py — QD Studio: optimización bayesiana + MAP-Elites (calidad-diversidad)
sobre CUALQUIER generador que escriba un MIDI (versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
evolver.py explora con población 10 × 5 generaciones ≈ 50 evaluaciones y
devuelve un único «mejor». Con evaluaciones que cuestan segundos, o minutos
si el generador es pesado, el problema real tiene dos caras:

  · POCAS EVALUACIONES: cada una es cara, hay que elegir bien la siguiente.
    → optimización bayesiana: un proceso gaussiano (GP) aprende cómo la
      calidad y el comportamiento dependen de los parámetros, y un criterio
      de adquisición (mejora esperada) decide qué probar.
  · NO QUEREMOS UN SOLO GANADOR, queremos una paleta de piezas buenas y
    DISTINTAS entre sí → calidad-diversidad (MAP-Elites): el espacio de
    comportamiento (por defecto: sorpresa media × densidad) se divide en una
    rejilla y se guarda el mejor individuo de cada celda.

Se combinan: un GP para la calidad y uno por cada eje de comportamiento
predicen, para un parámetro candidato, en QUÉ CELDA caerá y cuánto vale. La
adquisición es la mejora esperada respecto al élite de ESA celda (o una prima
si está vacía), y el lote elige candidatos de celdas distintas. Es el
esquema de «BOP-Elites» / «MAP-Elites guiado por sustituto», con un GP propio
en numpy (sin dependencias).

TÉCNICA:
  [1] ESPACIO: parámetros float (lineal/log), int, enum, bool, codificados a
      [0,1]^d. Los enum se tratan como ordinales (limitación: no hay kernel
      categórico).
  [2] EVALUADOR: una línea de comandos con huecos {param}, {seed}, {out}
      (sin shell), o el generador de demostración incluido, o cualquier
      función de Python si se usa como módulo.
  [3] FITNESS Y COMPORTAMIENTO: por defecto vienen de info_dynamics.describe_midi
      (crítico en U sobre la sorpresa + descriptores densidad / registro /
      disonancia / sincopa / info / repetición). También: --fitness
      target:info=0.5,density=0.3 (acercarse a unos valores), y PREFERENCIAS
      humanas: «prefer A B» guarda comparaciones y se ajusta un modelo
      Bradley-Terry sobre los descriptores que se mezcla con la calidad.
  [4] ESTADO: fichero JSONL (una evaluación por línea) → se puede parar y
      reanudar, añadir evaluaciones externas con «tell» y pedir candidatos con
      «ask» sin evaluar (para generadores que corre otra máquina o una persona).
  [5] LOTES: --batch candidatos por ronda, con --jobs en paralelo.
  [6] MAPA: rejilla en texto y HTML (con enlace al MIDI de cada celda) y
      métricas: puntuación QD (suma de calidades de élites), cobertura y mejor.

HONESTIDAD (leer antes de confiar):
  · El GP supone que la calidad es suave en el espacio de parámetros. Si un
    parámetro actúa como interruptor (cambia el género de golpe) o el
    generador es muy ruidoso, el GP aprende poco; usa --strategy mapelites
    (mutación pura, no necesita suavidad) o aumenta --init.
  · Los enum como ordinales distorsionan: pon los valores que se parecen
    juntos o conviértelos en varios parámetros bool/float.
  · La «calidad» por defecto es el crítico en U de info_dynamics.py: mide
    equilibrio entre predecible y sorprendente, no belleza. Con --fitness
    pref el criterio pasa a ser tuyo, pero hacen falta unas ≥ 6 comparaciones
    para que el modelo diga algo.
  · Con 2 ejes y --bins 8 hay 64 celdas; con presupuestos de decenas de
    evaluaciones la rejilla se llenará poco: es normal, el mapa dice dónde
    NO se ha encontrado nada, no que sea imposible.
  · Ruido: cada evaluación usa una semilla distinta (seed base + índice); no
    se repite ni promedia. Si el generador es estocástico, dos evaluaciones
    del mismo punto pueden diferir mucho.

COMO MÓDULO:
  from qd_studio import Space, GP, Archive, run_loop, FunctionEvaluator

DEPENDENCIAS: numpy · score_layers.py (E/S MIDI) · info_dynamics.py (opcional;
sin él se usa un crítico básico de reserva)

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  spec      escribe una especificación de ejemplo (generador de demostración)
  run       bucle de evaluación (BO + MAP-Elites, aleatorio o MAP-Elites puro)
  ask       propone N candidatos sin evaluarlos
  tell      registra una evaluación hecha fuera (MIDI o valores)
  prefer    registra «A es mejor que B» (para --fitness pref)
  map       rejilla de élites en texto (+ HTML con --html)
  best      lista los mejores élites con sus parámetros
  selftest  BO frente a aleatorio, reanudación, GP, preferencias, MIDI real

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  spec      [--output F]
  run       SPEC [--state F] [--dir D] [--budget N] [--init N] [--batch N]
            [--strategy bo|random|mapelites] [--axes a,b] [--bins N]
            [--fitness info|target:K=V,…|pref] [--jobs N] [--seed N]
            [--timeout S] [--quiet]
  ask       SPEC --state F [-n N] [--strategy …]
  tell      --state F --params JSON (--midi F | --fitness X --desc JSON)
  prefer    --state F A B
  map       --state F [--html F] [--axes a,b] [--bins N]
  best      --state F [-n N]
  selftest  [--seed N]
  (global)  --no-color

  SPEC               JSON del evaluador (ver «spec»): name, command (lista o
                     cadena con {param} {seed} {out}), params, fixed, timeout,
                     axes. {"builtin": "demo"} usa el generador incluido.
  --state F          Fichero JSONL de estado (default: <name>.qd.jsonl)
  --budget N         Evaluaciones TOTALES (se cuentan las ya hechas; default 60)
  --init N           Evaluaciones iniciales por hipercubo latino (default 12)
  --axes a,b         Descriptores que forman la rejilla (default info,density)
  --bins N           Celdas por eje (default 8)
  --strategy         bo = GP + adquisición por celdas (default) · random ·
                     mapelites = mutación de élites sin sustituto

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[spec]
--output       file  io=out ext=json default=demo.qd.json
[run]
spec           file  io=in ext=json required
--state        file  io=out ext=jsonl
--dir          dir   io=out
--budget       int   default=60 min=1
--init         int   default=12 min=2
--batch        int   default=4 min=1 max=64
--strategy     enum  values=bo|random|mapelites default=bo
--axes         str   default=info,density
--bins         int   default=8 min=2 max=32
--fitness      str   default=info typical=target:info=0.5
--jobs         int   default=1 min=1 max=32
--seed         int   default=0
--timeout      float default=120 min=1 unit=s
--quiet        bool  default=false
[ask]
spec           file  io=in ext=json required
--state        file  io=in ext=jsonl required
-n             int   default=4 min=1 max=64
--strategy     enum  values=bo|random|mapelites default=bo
--axes         str   default=info,density
--bins         int   default=8 min=2 max=32
--seed         int   default=0
[tell]
--state        file  io=out ext=jsonl required
--params       str   required
--midi         file  io=in ext=mid excludes=--fitness
--fitness      float min=0 max=1 excludes=--midi
--desc         str   excludes=--midi
[prefer]
--state        file  io=out ext=jsonl required
a              int   min=0 required
b              int   min=0 required
[map]
--state        file  io=in ext=jsonl required
--html         file  io=out ext=html
--axes         str
--bins         int   min=2 max=32
[best]
--state        file  io=in ext=jsonl required
-n             int   default=8 min=1
[selftest]
--seed         int   default=0
[*]
--no-color     bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python qd_studio.py spec --output demo.qd.json
  python qd_studio.py run demo.qd.json --budget 80 --batch 4 --jobs 4
  python qd_studio.py map --state demo.qd.jsonl --html mapa.html
  python qd_studio.py best --state demo.qd.jsonl -n 5
  python qd_studio.py ask demo.qd.json --state demo.qd.jsonl -n 6
  python qd_studio.py tell --state demo.qd.jsonl --params '{"density":0.5}' --midi pieza.mid
  python qd_studio.py prefer --state demo.qd.jsonl 12 7
  python qd_studio.py selftest

  Spec con un generador propio (la salida debe ser un MIDI en {out}):
    {"name": "mosaico",
     "command": ["python3", "mosaic_composer.py", "--density", "{density}",
                 "--seed", "{seed}", "--output", "{out}"],
     "params": {"density": {"type": "float", "min": 0.1, "max": 1.0}},
     "axes": ["info", "density"], "timeout": 120}
"""

import sys
import os
import json
import math
import shlex
import argparse
import random
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

try:
    from score_layers import read_midi, write_midi, Note, sparkline
except ImportError:
    print("ERROR: requiere score_layers.py en el mismo directorio (E/S MIDI)")
    sys.exit(1)
try:
    import info_dynamics as _idyn
except Exception:       # info_dynamics es opcional
    _idyn = None

VERSION = "1.0"
_COLORS = {"R": "\033[0m", "B": "\033[1m", "G": "\033[90m", "GRN": "\033[92m",
           "YEL": "\033[93m", "RED": "\033[91m"}
_USE_COLOR = sys.stdout.isatty()
DESC_KEYS = ("density", "register", "dissonance", "syncopation", "info", "repetition")


def _c(k):
    return _COLORS.get(k, "") if _USE_COLOR else ""


def _ensure_parent(path):
    p = Path(path)
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
#  ESPACIO DE PARÁMETROS
# ══════════════════════════════════════════════════════════════════════════════

class Space:
    def __init__(self, params: Dict[str, dict]):
        if not params:
            raise ValueError("la especificación no define parámetros")
        self.names = list(params.keys())
        self.specs = {}
        for k, s in params.items():
            t = s.get("type", "float")
            if t in ("float", "int"):
                if "min" not in s or "max" not in s or not s["max"] > s["min"]:
                    raise ValueError(f"parámetro {k}: faltan min/max válidos")
                if s.get("scale") == "log" and s["min"] <= 0:
                    raise ValueError(f"parámetro {k}: escala log requiere min > 0")
            elif t == "enum":
                if not s.get("values"):
                    raise ValueError(f"parámetro {k}: enum sin values")
            elif t == "bool":
                s = dict(s, values=[False, True])
                t = "enum"
            else:
                raise ValueError(f"parámetro {k}: tipo desconocido {t}")
            self.specs[k] = dict(s, type=t)
        self.dim = len(self.names)

    def decode(self, u: Sequence[float]) -> dict:
        out = {}
        for x, k in zip(u, self.names):
            s = self.specs[k]
            x = float(np.clip(x, 0.0, 1.0))
            if s["type"] == "enum":
                v = s["values"]
                out[k] = v[min(len(v) - 1, int(x * len(v)))]
            else:
                lo, hi = s["min"], s["max"]
                val = math.exp(math.log(lo) + x * (math.log(hi) - math.log(lo))) if s.get("scale") == "log" \
                    else lo + x * (hi - lo)
                out[k] = int(round(val)) if s["type"] == "int" else float(f"{val:.5g}")
        return out

    def encode(self, p: dict) -> np.ndarray:
        u = np.zeros(self.dim)
        for i, k in enumerate(self.names):
            s = self.specs[k]
            v = p[k]
            if s["type"] == "enum":
                u[i] = (s["values"].index(v) + 0.5) / len(s["values"])
            else:
                lo, hi = s["min"], s["max"]
                u[i] = ((math.log(max(v, lo)) - math.log(lo)) / (math.log(hi) - math.log(lo))
                        if s.get("scale") == "log" else (v - lo) / (hi - lo))
        return np.clip(u, 0.0, 1.0)

    def lhs(self, n: int, rng: np.random.Generator) -> np.ndarray:
        X = np.zeros((n, self.dim))
        for j in range(self.dim):
            X[:, j] = (rng.permutation(n) + rng.random(n)) / n
        return X


# ══════════════════════════════════════════════════════════════════════════════
#  PROCESO GAUSSIANO (RBF isótropo, hiperparámetros por verosimilitud marginal)
# ══════════════════════════════════════════════════════════════════════════════

class GP:
    def __init__(self):
        self.ok = False

    @staticmethod
    def _k(A, B, ell):
        d2 = ((A[:, None, :] - B[None, :, :]) ** 2).sum(-1)
        return np.exp(-0.5 * d2 / (ell * ell))

    def fit(self, X: np.ndarray, y: np.ndarray):
        n, d = X.shape
        self.mu = float(y.mean())
        self.sd = float(y.std()) if y.std() > 1e-9 else 1.0
        z = (y - self.mu) / self.sd
        best = None
        for fr in (0.12, 0.2, 0.3, 0.5, 0.8):
            ell = fr * math.sqrt(d)
            K0 = self._k(X, X, ell)
            for nz in (1e-4, 1e-2, 1e-1):
                try:
                    Lc = np.linalg.cholesky(K0 + (nz + 1e-8) * np.eye(n))
                except np.linalg.LinAlgError:
                    continue
                a = np.linalg.solve(Lc.T, np.linalg.solve(Lc, z))
                ll = -0.5 * float(z @ a) - float(np.log(np.diag(Lc)).sum())
                if best is None or ll > best[0]:
                    best = (ll, ell, nz, Lc, a)
        if best is None:
            self.ok = False
            return self
        _, self.ell, self.noise, self.L, self.alpha = best
        self.X = X
        self.ok = True
        return self

    def predict(self, Xs: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        if not self.ok:
            return np.full(len(Xs), self.mu if hasattr(self, "mu") else 0.0), np.ones(len(Xs))
        Ks = self._k(Xs, self.X, self.ell)
        m = Ks @ self.alpha
        v = np.linalg.solve(self.L, Ks.T)
        var = np.clip(1.0 - (v * v).sum(0), 1e-12, None)
        return m * self.sd + self.mu, np.sqrt(var) * self.sd


def _phi(z):
    return np.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)


def _Phi(z):
    return 0.5 * (1.0 + np.vectorize(math.erf)(z / math.sqrt(2.0)))


# ══════════════════════════════════════════════════════════════════════════════
#  PREFERENCIAS (Bradley-Terry sobre descriptores)
# ══════════════════════════════════════════════════════════════════════════════

class PrefModel:
    def __init__(self, records: List[dict], pairs: List[Tuple[int, int]]):
        self.n = 0
        self.keys = sorted({k for r in records if r.get("desc") for k in r["desc"]})
        byid = {r["id"]: r for r in records if r.get("desc")}
        rows = [(byid[a], byid[b]) for a, b in pairs if a in byid and b in byid]
        self.n = len(rows)
        self.w = np.zeros(len(self.keys))
        self.m = 0.0
        if not rows or not self.keys:
            return
        D = np.array([[a["desc"][k] - b["desc"][k] for k in self.keys] for a, b in rows])
        w = np.zeros(len(self.keys))
        for _ in range(300):
            p = 1.0 / (1.0 + np.exp(-(D @ w)))
            w += 0.5 * (((1 - p)[:, None] * D).sum(0) - 0.1 * w)
        self.w = w
        allx = np.array([[r["desc"][k] for k in self.keys] for r in records if r.get("desc")])
        self.m = float((allx @ w).mean()) if len(allx) else 0.0

    def score(self, desc: dict) -> float:
        x = np.array([desc.get(k, 0.0) for k in self.keys])
        return float(1.0 / (1.0 + math.exp(-2.0 * (float(x @ self.w) - self.m))))


# ══════════════════════════════════════════════════════════════════════════════
#  ARCHIVO (JSONL) Y MAP-ELITES
# ══════════════════════════════════════════════════════════════════════════════

class Archive:
    def __init__(self, path: str):
        self.path = path
        self.header: dict = {}
        self.records: List[dict] = []
        self.pairs: List[Tuple[int, int]] = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for ln in f:
                    ln = ln.strip()
                    if not ln:
                        continue
                    o = json.loads(ln)
                    if "_header" in o:
                        self.header = o["_header"]
                    elif "_pref" in o:
                        self.pairs.append((int(o["_pref"]["a"]), int(o["_pref"]["b"])))
                    else:
                        self.records.append(o)

    def _append(self, obj: dict):
        _ensure_parent(self.path)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, separators=(",", ":")) + "\n")

    def set_header(self, h: dict):
        if not self.header:
            self.header = h
            self._append({"_header": h})

    def add(self, rec: dict):
        self.records.append(rec)
        self._append(rec)

    def add_pref(self, a: int, b: int):
        self.pairs.append((a, b))
        self._append({"_pref": {"a": a, "b": b}})

    def next_id(self) -> int:
        return (max((r["id"] for r in self.records), default=-1) + 1)

    def valid(self) -> List[dict]:
        return [r for r in self.records if r.get("fit") is not None and r.get("desc")]

    def pref_model(self) -> Optional[PrefModel]:
        pm = PrefModel(self.valid(), self.pairs)
        return pm if pm.n >= 3 else None

    def eff(self, r: dict, pm: Optional[PrefModel]) -> float:
        f = float(r["fit"])
        return 0.5 * f + 0.5 * pm.score(r["desc"]) if pm else f

    def elites(self, axes: Sequence[str], bins: int) -> Dict[Tuple[int, int], dict]:
        pm = self.pref_model()
        out: Dict[Tuple[int, int], dict] = {}
        for r in self.valid():
            if any(a not in r["desc"] for a in axes):
                continue
            cell = cell_of(r["desc"], axes, bins)
            if cell not in out or self.eff(r, pm) > self.eff(out[cell], pm):
                out[cell] = r
        return out

    def metrics(self, axes, bins) -> dict:
        pm = self.pref_model()
        el = self.elites(axes, bins)
        fs = [self.eff(r, pm) for r in el.values()]
        allf = [self.eff(r, pm) for r in self.valid()]
        return {"n": len(self.records), "ok": len(self.valid()), "cells": len(el), "total": bins ** len(axes),
                "coverage": len(el) / bins ** len(axes), "qd": float(sum(fs)),
                "best": float(max(allf)) if allf else 0.0}


def cell_of(desc: dict, axes: Sequence[str], bins: int) -> Tuple[int, ...]:
    return tuple(int(min(bins - 1, max(0, math.floor(float(desc[a]) * bins)))) for a in axes)


# ══════════════════════════════════════════════════════════════════════════════
#  PROPUESTA DE CANDIDATOS
# ══════════════════════════════════════════════════════════════════════════════

def propose(space: Space, arc: Archive, axes: Sequence[str], bins: int, k: int, strategy: str,
            rng: np.random.Generator, n_cand: int = 3000, empty_bonus: float = 0.25) -> List[dict]:
    """k candidatos nuevos (dict con 'u' codificado y datos de la predicción)."""
    d = space.dim
    if strategy == "random" or not arc.valid():
        return [{"u": rng.random(d)} for _ in range(k)]
    pm = arc.pref_model()
    el = arc.elites(axes, bins)
    elite_u = [space.encode(r["params"]) for r in el.values()]
    if strategy == "mapelites":
        out = []
        for _ in range(k):
            base = elite_u[int(rng.integers(len(elite_u)))]
            out.append({"u": np.clip(base + rng.normal(0, 0.1, d), 0, 1)})
        return out
    # BO guiado por celdas
    V = arc.valid()
    if len(V) > 300:
        V = sorted(V, key=lambda r: -arc.eff(r, pm))[:150] + V[-150:]
    X = np.array([space.encode(r["params"]) for r in V])
    y = np.array([arc.eff(r, pm) for r in V])
    gf = GP().fit(X, y)
    gd = [GP().fit(X, np.array([r["desc"][a] for r in V])) for a in axes]
    cands = [rng.random((n_cand // 2, d))]
    for sig in (0.03, 0.08, 0.2):
        base = np.array([elite_u[int(i)] for i in rng.integers(len(elite_u), size=n_cand // 6)])
        cands.append(np.clip(base + rng.normal(0, sig, base.shape), 0, 1))
    C = np.vstack(cands)
    mf, sf = gf.predict(C)
    dm, ds = zip(*[g.predict(C) for g in gd])
    draws = [np.clip(m + s * rng.normal(size=len(C)), 0, 1 - 1e-9) for m, s in zip(dm, ds)]
    cells = [tuple(int(min(bins - 1, math.floor(draws[j][i] * bins))) for j in range(len(axes)))
             for i in range(len(C))]
    best_f = {c: arc.eff(r, pm) for c, r in el.items()}
    acq = np.zeros(len(C))
    for i, c in enumerate(cells):
        if c not in best_f:
            acq[i] = mf[i] + empty_bonus + 0.5 * sf[i]
        else:
            z = (mf[i] - best_f[c]) / max(sf[i], 1e-9)
            acq[i] = float((mf[i] - best_f[c]) * _Phi(z) + sf[i] * _phi(z))
    order = np.argsort(-acq)
    chosen, used = [], set()
    for i in order:
        if cells[i] in used or any(np.linalg.norm(C[i] - C[j]) < 0.05 for j in chosen):
            continue
        used.add(cells[i])
        chosen.append(int(i))
        if len(chosen) == k:
            break
    for i in order:
        if len(chosen) == k:
            break
        if int(i) not in chosen:
            chosen.append(int(i))
    return [{"u": C[i], "pred_fit": float(mf[i]), "pred_sd": float(sf[i]), "cell": list(cells[i]),
             "empty": cells[i] not in best_f, "acq": float(acq[i])} for i in chosen]


# ══════════════════════════════════════════════════════════════════════════════
#  EVALUADORES
# ══════════════════════════════════════════════════════════════════════════════

def _bump(x, c, w):
    return math.exp(-0.5 * ((x - c) / w) ** 2)


def describe_basic(path: str) -> dict:
    """Reserva cuando no hay info_dynamics: calidad y descriptores simples."""
    info = read_midi(path)
    ns = [n for n in info.notes if n.ch != 9 and n.end > n.start]
    if len(ns) < 4:
        return {"score": 0.0, "descriptors": {k: 0.0 for k in DESC_KEYS}}
    total = max(n.end for n in ns)
    dens = len(ns) / max(total, 1.0)
    pcs = np.bincount([n.pitch % 12 for n in ns], minlength=12) / len(ns)
    ent = float(-(pcs[pcs > 0] * np.log2(pcs[pcs > 0])).sum() / math.log2(12))
    iv = np.abs(np.diff([n.pitch for n in sorted(ns, key=lambda n: n.start)]))
    rep = float((iv == 0).mean())
    weak = sum(1 for n in ns if abs(n.start - round(n.start)) > 0.1) / len(ns)
    reg = float(np.mean([n.pitch for n in ns]))
    d = {"density": float(np.clip(dens / 6, 0, 1)), "register": float(np.clip((reg - 36) / 60, 0, 1)),
         "dissonance": float(np.clip((iv % 12 == 1).mean() + (iv % 12 == 6).mean(), 0, 1)),
         "syncopation": float(weak), "info": ent, "repetition": rep}
    return {"score": 0.5 * _bump(ent, 0.6, 0.2) + 0.5 * _bump(d["density"], 0.4, 0.25), "descriptors": d}


def describe(path: str) -> dict:
    if _idyn is not None:
        return _idyn.describe_midi(path)
    return describe_basic(path)


def fitness_from(desc_res: dict, mode: str) -> Tuple[float, dict]:
    d = desc_res["descriptors"]
    if mode.startswith("target:"):
        tg = {}
        for kv in mode[7:].split(","):
            k, v = kv.split("=")
            if k not in d:
                raise ValueError(f"descriptor desconocido en --fitness: {k} (usa {', '.join(d)})")
            tg[k] = float(v)
        return float(np.clip(1.0 - np.mean([abs(d[k] - v) for k, v in tg.items()]) * 2.0, 0, 1)), d
    return float(desc_res["score"]), d


def demo_spec() -> dict:
    return {"name": "demo", "builtin": "demo", "axes": ["info", "density"], "timeout": 60,
            "params": {"density": {"type": "float", "min": 0.15, "max": 1.0},
                       "chroma": {"type": "float", "min": 0.0, "max": 0.5},
                       "leap": {"type": "float", "min": 0.0, "max": 1.0},
                       "repeat": {"type": "float", "min": 0.0, "max": 0.9},
                       "sync": {"type": "float", "min": 0.0, "max": 0.8},
                       "register": {"type": "int", "min": 52, "max": 80},
                       "mode": {"type": "enum", "values": ["major", "minor"]}}}


def gen_demo(p: dict, seed: int, path: str, bars: int = 8):
    """Generador de demostración: melodía+bajo+acordes sobre I-vi-IV-V (o i-VI-iv-V)."""
    rng = random.Random(seed)
    minor = p.get("mode") == "minor"
    sc = [0, 2, 3, 5, 7, 8, 10] if minor else [0, 2, 4, 5, 7, 9, 11]
    prog = [(0, 0), (5, 3), (3, 1), (4, 2)] if not minor else [(0, 0), (5, 3), (3, 1), (4, 2)]
    prog_pcs = []
    for deg, _ in prog:
        r = sc[deg]
        third = sc[(deg + 2) % 7]
        fifth = sc[(deg + 4) % 7]
        prog_pcs.append((r, [r, third, fifth]))
    mel, bass, harm = [], [], []
    reg = int(p.get("register", 66))
    leap = float(p.get("leap", 0.3))
    prev = reg
    bar_cache: List[List[Tuple[float, int, float]]] = []
    for b in range(bars):
        r, tones = prog_pcs[b % 4]
        t0 = b * 4.0
        bass.append(Note(36 + r, t0, t0 + 4.0, 80, 1, 1))
        for tn in tones:
            harm.append(Note(48 + tn, t0, t0 + 4.0, 55, 2, 2))
        if bar_cache and rng.random() < float(p.get("repeat", 0.3)):
            for (o, pit, d) in bar_cache[rng.randrange(len(bar_cache))]:
                mel.append(Note(pit, t0 + o, t0 + o + d, 85, 0, 0))
            bar_cache.append(list(bar_cache[-1]))
            continue
        cur = []
        step = 0.5
        for i in range(8):
            if rng.random() > float(p.get("density", 0.6)):
                continue
            off = i * step
            if rng.random() < float(p.get("sync", 0.2)) and i % 2 == 0:
                off += 0.25
            if rng.random() < 0.55 and i % 2 == 0:
                pit = reg + ((rng.choice(tones) - reg) % 12)
                pit = pit - 12 if pit > reg + 8 else pit
            else:
                span = 2 + int(leap * 9)
                cand = [x for x in range(prev - span, prev + span + 1) if (x - sc[0]) % 12 in sc]
                pit = rng.choice(cand) if cand else prev
            if rng.random() < float(p.get("chroma", 0.1)):
                pit += rng.choice([-1, 1])
            pit = int(np.clip(pit, 45, 96))
            cur.append((off, pit, step * 0.9))
            prev = pit
        for (o, pit, d) in cur:
            mel.append(Note(pit, t0 + o, t0 + o + d, 85, 0, 0))
        bar_cache.append(cur)
    write_midi(path, [mel, bass, harm], bpm=100, names=["melodía", "bajo", "armonía"])


class Evaluator:
    axes: Tuple[str, ...] = ("info", "density")

    def evaluate(self, params: dict, seed: int, idx: int, outdir: str, fitness: str) -> dict:
        raise NotImplementedError


class MidiEvaluator(Evaluator):
    """Genera un MIDI con una función de Python o una línea de comandos y lo describe."""

    def __init__(self, spec: dict, timeout: float = 120.0):
        self.spec = spec
        self.timeout = float(spec.get("timeout", timeout))
        self.axes = tuple(spec.get("axes", ["info", "density"]))
        cmd = spec.get("command")
        self.template = shlex.split(cmd) if isinstance(cmd, str) else cmd
        if spec.get("builtin") != "demo" and not self.template:
            raise ValueError("la especificación necesita «command» o «builtin»")

    def evaluate(self, params, seed, idx, outdir, fitness):
        out = os.path.abspath(os.path.join(outdir, f"{idx:05d}.mid"))
        t0 = time.time()
        try:
            if self.spec.get("builtin") == "demo":
                gen_demo(params, seed, out)
            else:
                fields = dict(self.spec.get("fixed", {}), **params, seed=seed, out=out, id=idx)
                args = [tok.format_map(fields) for tok in self.template]
                r = subprocess.run(args, capture_output=True, text=True, timeout=self.timeout,
                                   cwd=self.spec.get("cwd") or None)
                if r.returncode != 0:
                    return {"error": f"código {r.returncode}: {r.stderr.strip()[-200:]}"}
                if not os.path.exists(out):
                    return {"error": f"el comando no escribió {out}"}
            fit, desc = fitness_from(describe(out), fitness)
        except subprocess.TimeoutExpired:
            return {"error": f"tiempo agotado ({self.timeout:g}s)"}
        except (KeyError, ValueError, OSError) as e:
            return {"error": f"{type(e).__name__}: {e}"}
        return {"fit": fit, "desc": desc, "file": os.path.relpath(out, os.path.dirname(os.path.abspath(
            self.spec.get("_state", out)))), "secs": round(time.time() - t0, 2)}


class FunctionEvaluator(Evaluator):
    """Evaluador en memoria (autotest y uso como módulo): f(params, seed) → (fitness, desc)."""

    def __init__(self, fn: Callable[[dict, int], Tuple[float, dict]], axes=("d1", "d2")):
        self.fn = fn
        self.axes = tuple(axes)

    def evaluate(self, params, seed, idx, outdir, fitness):
        f, d = self.fn(params, seed)
        return {"fit": float(f), "desc": d, "file": None}


# ══════════════════════════════════════════════════════════════════════════════
#  BUCLE
# ══════════════════════════════════════════════════════════════════════════════

def run_loop(space: Space, ev: Evaluator, arc: Archive, budget: int, batch: int = 4, n_init: int = 12,
             strategy: str = "bo", axes: Optional[Sequence[str]] = None, bins: int = 8, seed: int = 0,
             jobs: int = 1, outdir: str = ".", fitness: str = "info", verbose: bool = True,
             on_round: Optional[Callable[[dict], None]] = None) -> dict:
    axes = tuple(axes or ev.axes)
    rng = np.random.default_rng(seed + 7919 * len(arc.records))
    init_pool = space.lhs(max(n_init, 2), np.random.default_rng(seed))
    history = []
    while len(arc.records) < budget:
        n = len(arc.records)
        k = min(batch, budget - n)
        if len(arc.valid()) < n_init and n < n_init:
            cand = [{"u": init_pool[(n + i) % len(init_pool)]} for i in range(min(k, n_init - n))]
        else:
            cand = propose(space, arc, axes, bins, k, strategy, rng)
        idx0 = arc.next_id()
        jobs_list = [(idx0 + i, space.decode(c["u"]), seed * 100003 + idx0 + i, c) for i, c in enumerate(cand)]

        def work(job):
            i, params, sd, _ = job
            return ev.evaluate(params, sd, i, outdir, fitness)
        if jobs > 1:
            with ThreadPoolExecutor(max_workers=jobs) as ex:
                results = list(ex.map(work, jobs_list))
        else:
            results = [work(j) for j in jobs_list]
        for (i, params, sd, c), res in zip(jobs_list, results):
            rec = {"id": i, "params": params, "seed": sd, "t": int(time.time()), "strategy": strategy}
            rec.update(res)
            if "pred_fit" in c:
                rec["pred"] = [round(c["pred_fit"], 4), round(c["pred_sd"], 4)]
            arc.add(rec)
            if "error" in res and verbose:
                print(f"  {_c('YEL')}[fallo #{i}] {res['error']}{_c('R')}")
        m = arc.metrics(axes, bins)
        history.append(m)
        if verbose:
            print(f"  {m['n']:>4}/{budget}  mejor {m['best']:.3f}  QD {m['qd']:.2f}  "
                  f"celdas {m['cells']:>3}/{m['total']} ({m['coverage'] * 100:>3.0f}%)")
        if on_round:
            on_round(m)
    return {"history": history, "metrics": arc.metrics(axes, bins)}


# ══════════════════════════════════════════════════════════════════════════════
#  MAPA (TEXTO Y HTML)
# ══════════════════════════════════════════════════════════════════════════════

def text_map(arc: Archive, axes, bins) -> str:
    el = arc.elites(axes, bins)
    pm = arc.pref_model()
    ramp = "░▒▓█"
    lines = [f"  eje horizontal: {axes[0]} (0→1) · eje vertical: {axes[1]} (1 arriba)   "
             f"celda vacía «·» · calidad ░<.4 ▒<.6 ▓<.8 █≥.8"]
    for j in range(bins - 1, -1, -1):
        row = []
        for i in range(bins):
            r = el.get((i, j))
            if r is None:
                row.append(f"{_c('G')} ·{_c('R')}")
            else:
                f = arc.eff(r, pm)
                ch = ramp[0 if f < .4 else 1 if f < .6 else 2 if f < .8 else 3]
                row.append(f" {ch}")
        lines.append(f"  {j / bins:>4.2f} " + "".join(row))
    lines.append("       " + "".join(f"{i % 10:>2}" for i in range(bins)) + "   (índice de celda en x)")
    return "\n".join(lines)


def html_map(arc: Archive, axes, bins, path: str, title: str):
    el = arc.elites(axes, bins)
    pm = arc.pref_model()
    m = arc.metrics(axes, bins)
    base = os.path.dirname(os.path.abspath(arc.path))
    cells = []
    for j in range(bins - 1, -1, -1):
        for i in range(bins):
            r = el.get((i, j))
            if r is None:
                cells.append('<div class="c e"></div>')
                continue
            f = arc.eff(r, pm)
            tip = f"#{r['id']} · calidad {f:.3f}&#10;" + "&#10;".join(f"{k}={v}" for k, v in r["params"].items())
            inner = f'<span>{r["id"]}</span>'
            if r.get("file"):
                href = os.path.relpath(os.path.join(base, r["file"]), os.path.dirname(os.path.abspath(path)))
                inner = f'<a href="{href}">{r["id"]}</a>'
            cells.append(f'<div class="c" style="--f:{f:.3f}" title="{tip}">{inner}</div>')
    top = sorted(el.values(), key=lambda r: -arc.eff(r, pm))[:12]
    rows = "".join(f"<tr><td>#{r['id']}</td><td>{arc.eff(r, pm):.3f}</td><td>"
                   + ", ".join(f"{k}={v}" for k, v in r["params"].items()) + "</td></tr>" for r in top)
    html = f"""<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>
:root{{--bg:#fafafa;--fg:#1d1d1f;--mut:#6b6b70;--line:#d9d9de;--acc:#2a6fdb}}
@media(prefers-color-scheme:dark){{:root{{--bg:#16161a;--fg:#ececf0;--mut:#9a9aa3;--line:#33333a;--acc:#6ea2ff}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;margin:0;padding:16px;max-width:760px;margin-inline:auto}}
h1{{font-size:1.2rem;margin:.2em 0}}p.s{{color:var(--mut);margin:.2em 0 1em}}
.g{{display:grid;grid-template-columns:repeat({bins},1fr);gap:3px;aspect-ratio:1;max-width:560px}}
.c{{border-radius:4px;display:flex;align-items:center;justify-content:center;font-size:11px;
background:color-mix(in srgb,var(--acc) calc(var(--f)*100%),var(--bg));border:1px solid var(--line)}}
.c.e{{background:transparent;border-style:dashed}}.c a,.c span{{color:var(--fg);text-decoration:none}}
.ax{{color:var(--mut);font-size:12px;margin:6px 0 18px}}table{{border-collapse:collapse;width:100%;font-size:13px}}
td{{border-top:1px solid var(--line);padding:4px 6px;vertical-align:top}}
</style><h1>{title}</h1>
<p class="s">{m['n']} evaluaciones · {m['cells']}/{m['total']} celdas ({m['coverage'] * 100:.0f}%) · puntuación QD {m['qd']:.2f} · mejor {m['best']:.3f}</p>
<div class="g">{"".join(cells)}</div>
<div class="ax">horizontal: {axes[0]} (0→1) · vertical: {axes[1]} (1 arriba) · intensidad = calidad · cada celda enlaza a su MIDI</div>
<table>{rows}</table></html>"""
    _ensure_parent(path)
    Path(path).write_text(html, encoding="utf-8")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDOS
# ══════════════════════════════════════════════════════════════════════════════

def _load_spec(path: str, state: Optional[str] = None) -> dict:
    with open(path, encoding="utf-8") as f:
        sp = json.load(f)
    if sp.get("builtin") == "demo":
        base = demo_spec()
        base.update({k: v for k, v in sp.items() if k != "builtin"})
        sp = dict(base, builtin="demo")
    if "params" not in sp:
        raise ValueError("la especificación no tiene «params»")
    sp["_state"] = state or sp.get("name", "qd") + ".qd.jsonl"
    return sp


def _axes(a, spec) -> Tuple[str, ...]:
    ax = tuple(x.strip() for x in a.axes.split(",")) if getattr(a, "axes", None) else tuple(spec.get("axes", ["info", "density"]))
    if len(ax) != 2:
        raise ValueError("--axes necesita exactamente dos descriptores")
    return ax


def cmd_spec(a) -> int:
    _ensure_parent(a.output)
    with open(a.output, "w", encoding="utf-8") as f:
        json.dump(demo_spec(), f, indent=1, ensure_ascii=False)
    print(f"  especificación de ejemplo → {a.output}")
    print("  edítala o cambia «builtin» por un «command» propio (ver ejemplos en la cabecera)")
    return 0


def cmd_run(a) -> int:
    spec = _load_spec(a.spec, a.state)
    state = a.state or spec["_state"]
    spec["_state"] = state
    outdir = a.dir or (os.path.splitext(os.path.splitext(state)[0])[0] + "_midis")
    Path(outdir).mkdir(parents=True, exist_ok=True)
    space = Space(spec["params"])
    ev = MidiEvaluator(spec, a.timeout)
    axes = _axes(a, spec)
    arc = Archive(state)
    arc.set_header({"name": spec.get("name", "qd"), "axes": list(axes), "bins": a.bins, "fitness": a.fitness})
    print(f"  {spec.get('name', 'qd')} · {space.dim} parámetros · ejes {axes[0]} × {axes[1]} · rejilla {a.bins}×{a.bins}"
          f" · estrategia {a.strategy}")
    if arc.records:
        print(f"  reanudando: {len(arc.records)} evaluaciones previas en {state}")
    r = run_loop(space, ev, arc, a.budget, a.batch, a.init, a.strategy, axes, a.bins, a.seed, a.jobs, outdir,
                 a.fitness, not a.quiet)
    m = r["metrics"]
    print(f"\n{text_map(arc, axes, a.bins)}")
    print(f"\n  FIN · {m['n']} evaluaciones ({m['ok']} válidas) · cobertura {m['coverage'] * 100:.0f}% · QD {m['qd']:.2f} · mejor {m['best']:.3f}")
    print(f"  estado → {state}   MIDIs → {outdir}/")
    return 0


def cmd_ask(a) -> int:
    spec = _load_spec(a.spec, a.state)
    space = Space(spec["params"])
    arc = Archive(a.state)
    axes = _axes(a, spec)
    rng = np.random.default_rng(a.seed + 31 * len(arc.records))
    cands = propose(space, arc, axes, a.bins, a.n, a.strategy, rng)
    for c in cands:
        out = {"params": space.decode(c["u"])}
        for k in ("pred_fit", "pred_sd", "cell", "empty", "acq"):
            if k in c:
                out[k] = round(c[k], 4) if isinstance(c[k], float) else c[k]
        print(json.dumps(out, ensure_ascii=False))
    return 0


def cmd_tell(a) -> int:
    arc = Archive(a.state)
    params = json.loads(a.params)
    rec = {"id": arc.next_id(), "params": params, "seed": 0, "t": int(time.time()), "strategy": "external"}
    if a.midi:
        fit, desc = fitness_from(describe(a.midi), arc.header.get("fitness", "info"))
        rec.update(fit=fit, desc=desc, file=os.path.relpath(os.path.abspath(a.midi), os.path.dirname(os.path.abspath(a.state))))
    else:
        if a.fitness is None or not a.desc:
            raise ValueError("sin --midi hacen falta --fitness y --desc")
        rec.update(fit=float(a.fitness), desc=json.loads(a.desc), file=None)
    arc.add(rec)
    print(f"  registrada la evaluación #{rec['id']} · calidad {rec['fit']:.3f}")
    return 0


def cmd_prefer(a) -> int:
    arc = Archive(a.state)
    ids = {r["id"] for r in arc.records}
    for x in (a.a, a.b):
        if x not in ids:
            raise ValueError(f"no existe la evaluación #{x} en {a.state}")
    arc.add_pref(a.a, a.b)
    pm = arc.pref_model()
    print(f"  #{a.a} > #{a.b} guardado · {len(arc.pairs)} comparaciones"
          f"{'' if pm else ' (se necesitan ≥ 3 para que el modelo influya)'}")
    return 0


def cmd_map(a) -> int:
    arc = Archive(a.state)
    h = arc.header or {}
    axes = tuple(x.strip() for x in a.axes.split(",")) if a.axes else tuple(h.get("axes", ["info", "density"]))
    bins = a.bins or h.get("bins", 8)
    print(text_map(arc, axes, bins))
    m = arc.metrics(axes, bins)
    print(f"\n  {m['n']} evaluaciones · {m['cells']}/{m['total']} celdas ({m['coverage'] * 100:.0f}%) · QD {m['qd']:.2f} · mejor {m['best']:.3f}")
    if a.html:
        html_map(arc, axes, bins, a.html, h.get("name", "mapa QD"))
        print(f"  HTML → {a.html}")
    return 0


def cmd_best(a) -> int:
    arc = Archive(a.state)
    h = arc.header or {}
    axes = tuple(h.get("axes", ["info", "density"]))
    bins = h.get("bins", 8)
    pm = arc.pref_model()
    el = sorted(arc.elites(axes, bins).values(), key=lambda r: -arc.eff(r, pm))[:a.n]
    for r in el:
        print(f"  #{r['id']:<4} calidad {arc.eff(r, pm):.3f}  celda {cell_of(r['desc'], axes, bins)}  "
              + " ".join(f"{k}={v}" for k, v in r["params"].items())
              + (f"  → {r['file']}" if r.get("file") else ""))
    return 0


# ══════════════════════════════════════════════════════════════════════════════
#  AUTOTEST
# ══════════════════════════════════════════════════════════════════════════════

def _toy(params: dict, seed: int) -> Tuple[float, dict]:
    x = np.array([params["x1"], params["x2"], params["x3"], params["x4"]])
    d1 = float(np.clip(0.7 * x[0] + 0.3 * x[2], 0, 1))
    d2 = float(np.clip(0.7 * x[1] + 0.3 * x[3], 0, 1))
    f = math.exp(-5.0 * ((x[2] - (0.25 + 0.5 * x[0])) ** 2 + (x[3] - (0.75 - 0.5 * x[1])) ** 2))
    f *= 0.6 + 0.4 * math.exp(-8.0 * ((x[0] - 0.5) ** 2 + (x[1] - 0.5) ** 2) * 0.5)
    return f, {"d1": d1, "d2": d2}


def run_selftest(seed: int) -> int:
    ok = True
    tmp = tempfile.mkdtemp(prefix="qd_")
    sp = Space({f"x{i}": {"type": "float", "min": 0, "max": 1} for i in range(1, 5)})
    # 1) codificación
    sp2 = Space({"a": {"type": "float", "min": 1e-3, "max": 1.0, "scale": "log"}, "b": {"type": "int", "min": 2, "max": 9},
                 "c": {"type": "enum", "values": ["x", "y", "z"]}, "d": {"type": "bool"}})
    u = np.array([0.5, 0.5, 0.9, 0.2])
    p = sp2.decode(u)
    u2 = sp2.encode(p)
    c = p["c"] == "z" and p["d"] is False and abs(p["a"] - math.sqrt(1e-3)) / math.sqrt(1e-3) < 0.01 and \
        sp2.decode(u2) == p
    print(f"  [{'ok' if c else 'FALLO'}] codificación float-log/int/enum/bool ida y vuelta: {p}")
    ok &= c
    # 2) GP interpola una función 2D conocida
    rng = np.random.default_rng(seed)
    Xt = rng.random((40, 2))
    f2 = lambda X: np.sin(3 * X[:, 0]) + 0.5 * np.cos(4 * X[:, 1])
    g = GP().fit(Xt, f2(Xt))
    Xv = rng.random((200, 2))
    m, s = g.predict(Xv)
    rmse = float(np.sqrt(np.mean((m - f2(Xv)) ** 2)))
    c = rmse < 0.15 and float(s.mean()) < 0.5
    print(f"  [{'ok' if c else 'FALLO'}] GP: RMSE {rmse:.3f} con 40 puntos (σ medio {s.mean():.3f}, ℓ={g.ell:.2f})")
    ok &= c
    # 3) BO vs aleatorio vs MAP-Elites (mismo presupuesto, 3 semillas)
    res = {"bo": [], "random": [], "mapelites": []}
    for sd in range(3):
        for st in res:
            arc = Archive(os.path.join(tmp, f"{st}{sd}.jsonl"))
            r = run_loop(sp, FunctionEvaluator(_toy), arc, 90, 5, 15, st, ("d1", "d2"), 6, seed + sd, 1, tmp, "info", False)
            res[st].append(r["metrics"]["qd"])
    mb, mr, mm = (float(np.mean(res[k])) for k in ("bo", "random", "mapelites"))
    c = mb > mr
    print(f"  [{'ok' if c else 'FALLO'}] puntuación QD con 90 evaluaciones (media de 3): BO {mb:.2f} · "
          f"MAP-Elites {mm:.2f} · aleatorio {mr:.2f}")
    ok &= c
    # 4) reanudación
    path = os.path.join(tmp, "res.jsonl")
    arc = Archive(path)
    arc.set_header({"name": "t", "axes": ["d1", "d2"], "bins": 6})
    run_loop(sp, FunctionEvaluator(_toy), arc, 20, 5, 10, "bo", ("d1", "d2"), 6, seed, 1, tmp, "info", False)
    arc2 = Archive(path)
    n1 = len(arc2.records)
    run_loop(sp, FunctionEvaluator(_toy), arc2, 30, 5, 10, "bo", ("d1", "d2"), 6, seed, 1, tmp, "info", False)
    arc3 = Archive(path)
    ids = [r["id"] for r in arc3.records]
    c = n1 == 20 and len(arc3.records) == 30 and ids == list(range(30))
    print(f"  [{'ok' if c else 'FALLO'}] reanudación: 20 → 30 evaluaciones con ids continuos")
    ok &= c
    # 5) ask devuelve candidatos válidos y celdas distintas
    cands = propose(sp, arc3, ("d1", "d2"), 6, 4, "bo", np.random.default_rng(1))
    cells = {tuple(x["cell"]) for x in cands}
    c = len(cands) == 4 and len(cells) >= 3
    print(f"  [{'ok' if c else 'FALLO'}] ask: 4 candidatos en {len(cells)} celdas distintas (lote diversificado)")
    ok &= c
    # 6) preferencias: Bradley-Terry recupera la dirección
    rr = random.Random(seed)
    recs = [{"id": i, "fit": 0.5, "desc": {"a": rr.random(), "b": rr.random()}, "params": {}} for i in range(40)]
    pairs = []
    for _ in range(30):
        i, j = rr.sample(range(40), 2)
        pairs.append((i, j) if recs[i]["desc"]["a"] > recs[j]["desc"]["a"] else (j, i))
    pm = PrefModel(recs, pairs)
    wd = dict(zip(pm.keys, pm.w))
    c = wd["a"] > 0 and wd["a"] > 3 * abs(wd["b"])
    print(f"  [{'ok' if c else 'FALLO'}] preferencias Bradley-Terry: w(a)={wd['a']:+.2f} (relevante) vs w(b)={wd['b']:+.2f}")
    ok &= c
    # 7) pipeline real sobre MIDI: generador demo + crítico + mapa HTML
    spec = demo_spec()
    spec["_state"] = os.path.join(tmp, "demo.qd.jsonl")
    dsp = Space(spec["params"])
    arc = Archive(spec["_state"])
    arc.set_header({"name": "demo", "axes": ["info", "density"], "bins": 6})
    mid_dir = os.path.join(tmp, "m")
    Path(mid_dir).mkdir()
    r = run_loop(dsp, MidiEvaluator(spec), arc, 14, 4, 8, "bo", ("info", "density"), 6, seed, 2, mid_dir, "info", False)
    nfail = len(arc.records) - len(arc.valid())
    c = nfail == 0 and r["metrics"]["cells"] >= 4 and all(os.path.exists(os.path.join(tmp, x["file"])) for x in arc.valid())
    print(f"  [{'ok' if c else 'FALLO'}] pipeline MIDI real (demo + crítico): {r['metrics']['n']} evaluaciones, "
          f"{r['metrics']['cells']} celdas, {nfail} fallos")
    ok &= c
    hp = os.path.join(tmp, "map.html")
    html_map(arc, ("info", "density"), 6, hp, "demo")
    htxt = Path(hp).read_text(encoding="utf-8")
    c = htxt.count('class="c"') == r["metrics"]["cells"] and "<a href=" in htxt
    print(f"  [{'ok' if c else 'FALLO'}] mapa HTML: {htxt.count('class=\"c\"')} celdas con élite y enlaces a MIDI")
    ok &= c
    # 8) comando externo
    sp3 = {"name": "ext", "command": [sys.executable, "-c",
                                      "import sys;sys.path.insert(0,'.');import qd_studio as q;"
                                      "q.gen_demo(dict(density=float(sys.argv[1])),1,sys.argv[2])", "{density}", "{out}"],
           "params": {"density": {"type": "float", "min": 0.2, "max": 1.0}}, "_state": os.path.join(tmp, "e.jsonl")}
    here = os.path.dirname(os.path.abspath(__file__))
    sp3["cwd"] = here
    e = MidiEvaluator(sp3).evaluate({"density": 0.6}, 1, 0, tmp, "info")
    c = "fit" in e and 0 <= e["fit"] <= 1
    print(f"  [{'ok' if c else 'FALLO'}] evaluador por línea de comandos (sin shell): {e.get('fit', e.get('error'))}")
    ok &= c
    print(f"  resultado: {'APROBADO' if ok else 'REVISAR'}")
    return 0 if ok else 2


def build_parser():
    ap = argparse.ArgumentParser(prog="qd_studio.py",
                                 description="Optimización bayesiana + MAP-Elites sobre cualquier generador de MIDI.")
    ap.add_argument("--no-color", action="store_true")
    sp = ap.add_subparsers(dest="cmd")
    p = sp.add_parser("spec")
    p.add_argument("--output", default="demo.qd.json")
    p.set_defaults(fn=cmd_spec)
    p = sp.add_parser("run")
    p.add_argument("spec")
    p.add_argument("--state")
    p.add_argument("--dir")
    p.add_argument("--budget", type=int, default=60)
    p.add_argument("--init", type=int, default=12)
    p.add_argument("--batch", type=int, default=4)
    p.add_argument("--strategy", default="bo", choices=["bo", "random", "mapelites"])
    p.add_argument("--axes", default="info,density")
    p.add_argument("--bins", type=int, default=8)
    p.add_argument("--fitness", default="info")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--timeout", type=float, default=120.0)
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(fn=cmd_run)
    p = sp.add_parser("ask")
    p.add_argument("spec")
    p.add_argument("--state", required=True)
    p.add_argument("-n", type=int, default=4)
    p.add_argument("--strategy", default="bo", choices=["bo", "random", "mapelites"])
    p.add_argument("--axes", default="info,density")
    p.add_argument("--bins", type=int, default=8)
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(fn=cmd_ask)
    p = sp.add_parser("tell")
    p.add_argument("--state", required=True)
    p.add_argument("--params", required=True)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--midi")
    g.add_argument("--fitness", type=float)
    p.add_argument("--desc")
    p.set_defaults(fn=cmd_tell)
    p = sp.add_parser("prefer")
    p.add_argument("--state", required=True)
    p.add_argument("a", type=int)
    p.add_argument("b", type=int)
    p.set_defaults(fn=cmd_prefer)
    p = sp.add_parser("map")
    p.add_argument("--state", required=True)
    p.add_argument("--html")
    p.add_argument("--axes")
    p.add_argument("--bins", type=int)
    p.set_defaults(fn=cmd_map)
    p = sp.add_parser("best")
    p.add_argument("--state", required=True)
    p.add_argument("-n", type=int, default=8)
    p.set_defaults(fn=cmd_best)
    p = sp.add_parser("selftest")
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(fn=lambda a: run_selftest(a.seed))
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
    print(f"\n{'═' * 78}\n  {_c('B')}QD STUDIO v{VERSION}  ·  {a.cmd}{_c('R')}\n{'═' * 78}")
    try:
        return a.fn(a)
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
