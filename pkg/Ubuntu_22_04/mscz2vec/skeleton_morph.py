#!/usr/bin/env python3
"""
skeleton_morph.py — Skeleton Morph: metamorfosis entre dos piezas por
transporte óptimo jerárquico (esqueleto estructural + ornamentos que
cuelgan de él) (versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
El motor «notes» de morpher.py es en realidad un fundido cruzado estocástico:
cada nota sale de A o de B según un rango aleatorio estable y un alfa. Eso
mezcla pero no TRANSFORMA: no hay ninguna noción de «esta nota de A se
convierte en aquella nota de B», así que el resultado salta de una voz a otra
y la distancia a A/B no tiene por qué ser monótona con alfa.

Aquí el morphing se plantea como un problema de TRANSPORTE ÓPTIMO sobre el
ESQUELETO de cada pieza y no sobre todas las notas:

  [1] CAPAS: score_layers.py calcula el árbol de prolongación de la melodía
      (nivel estructural de cada nota) y la métrica (peso de cada pulso).
      El bajo toma como nivel su posición métrica (compás/pulso/subdivisión).
  [2] ESQUELETO: las notas de nivel más alto (--skeleton, 35 % por defecto)
      de cada pieza. El resto son ORNAMENTOS, cada uno colgado de la nota de
      esqueleto más cercana.
  [3] TRANSPORTE: emparejamiento óptimo (algoritmo húngaro exacto) entre los
      esqueletos de A y B con coste = tiempo normalizado + tono + nivel
      estructural + peso métrico. Es DESBALANCEADO: una nota puede «nacer» o
      «morir» (coste --birth, 3.0 por defecto: los costes típicos de pareja están entre 2 y 5) en lugar de forzar un emparejamiento absurdo.
  [4] INTERPOLACIÓN: cada pareja se convierte en UNA nota cuyo tiempo, tono,
      duración y velocidad son la interpolación (1-α)·A + α·B. Las notas sin
      pareja sobreviven o se desvanecen según su nivel (las estructurales
      resisten más).
  [5] ORNAMENTOS: se mueven CON su padre (conservan su desplazamiento
      relativo en tiempo y tono, o sea, la conducción de voces local) y entran
      o salen por un rango determinista (importancia), no al azar.
  [6] ESCALA: las notas cuyo tono ha sido interpolado se ajustan a un
      conjunto de clases de altura que es la interpolación de los perfiles de
      A y B (con tantas clases como la interpolación de ambos tamaños), para
      no caer entre dos escalas. --align-key transporta B a la tónica de A.
  [7] CURVA: α puede variar a lo largo de la pieza (--curve "compás:alfa,…")
      para transformaciones graduales, o se barre en pasos (subcomando steps).
  [8] INFORME: distancia de rasgos A→M y M→B por paso y su monotonía
      (Spearman), saltos melódicos bruscos, y comparación con el fundido
      cruzado estocástico equivalente.

HONESTIDAD (leer antes de confiar):
  · Solo se morfan MELODÍA y BAJO. La armonía interna (acordes tocados) no se
    transporta: si la necesitas, regenérala con los acordes de score_layers.
  · Se necesita un árbol de prolongación razonable; con melodías de menos de
    4 notas o muy poco tonales el esqueleto degenera en «las notas más
    largas/métricas».
  · Las piezas se normalizan en tiempo por su duración total, así que dos
    piezas con tempo/compás distinto producen una pieza intermedia con duración
    interpolada (redondeada a compases); no se hace alineamiento rítmico fino.
  · El morphing no «entiende» tonalidad relativa: con --align-key tonic
    se igualan tónicas, no modos.
  · La monotonía de distancia se mide con rasgos globales simples (perfil de
    clases de altura, densidad, registro, duración, intervalos); es un
    diagnóstico, no una prueba de que «suene» a transición.

COMO MÓDULO:
  from skeleton_morph import morph_files, hungarian, ot_match

DEPENDENCIAS: numpy · score_layers.py (mismo directorio) · scipy opcional
(si está, se usa para verificar el húngaro propio; no se necesita).

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  morph     A.mid B.mid → una pieza intermedia (α fijo o curva)
  steps     A.mid B.mid → N+1 piezas de α=0…1 + informe de monotonía
  match     muestra el emparejamiento óptimo del esqueleto (sin escribir MIDI)
  selftest  húngaro vs fuerza bruta, monotonía, saltos y MIDI legible

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  morph  A B [--alpha F | --curve "BAR:VAL,…"] [--bars N] [--voices V]
         [--skeleton F] [--birth F] [--align-key none|tonic]
         [--w-time F] [--w-pitch F] [--w-level F] [--w-metric F]
         [--bpm F] [--output F]
  steps  A B [--steps N] [--output-dir D] [--prefix P] (+ opciones de morph)
  match  A B [--skeleton F] [--birth F] [--align-key …] [--voices V]
  selftest [--seed N]
  (global) --no-color

  --alpha F        0 = A, 1 = B (default 0.5)
  --curve C        α por compás de la pieza resultante, interpolado linealmente:
                   «1:0,8:1» = de A a B a lo largo de 8 compases
  --voices V       melody, bass o melody,bass (default melody,bass)
  --skeleton F     Fracción de notas que forman el esqueleto (default 0.35)
  --birth F        Coste de nacer/morir de una nota de esqueleto (default 3.0);
                   más alto = más emparejamientos forzados, más bajo = más
                   sustituciones en bloque
  --align-key      tonic transporta B a la tónica de A (default tonic)

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[morph]
a              file  io=in ext=mid required
b              file  io=in ext=mid required
--alpha        float default=0.5 min=0 max=1 excludes=--curve
--curve        str   typical=1:0,8:1 excludes=--alpha
--bars         int   min=1
--voices       str   default=melody,bass
--skeleton     float default=0.35 min=0.05 max=1
--birth        float default=3.0 min=0 max=10
--align-key    enum  values=none|tonic default=tonic
--w-time       float default=3.0 min=0
--w-pitch      float default=2.0 min=0
--w-level      float default=0.6 min=0
--w-metric     float default=0.5 min=0
--bpm          float default=100 min=30 max=240 unit=bpm
--output       file  io=out ext=mid default=morph.mid
[steps]
a              file  io=in ext=mid required
b              file  io=in ext=mid required
--steps        int   default=4 min=1 max=32
--output-dir   dir   io=out default=.
--prefix       str   default=morph
--voices       str   default=melody,bass
--skeleton     float default=0.35 min=0.05 max=1
--birth        float default=3.0 min=0 max=10
--align-key    enum  values=none|tonic default=tonic
--bpm          float default=100 min=30 max=240 unit=bpm
[match]
a              file  io=in ext=mid required
b              file  io=in ext=mid required
--voices       str   default=melody
--skeleton     float default=0.35 min=0.05 max=1
--birth        float default=3.0 min=0 max=10
--align-key    enum  values=none|tonic default=tonic
[selftest]
--seed         int   default=0
[*]
--no-color     bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python skeleton_morph.py morph minueto.mid tango.mid --alpha 0.5 --output mezcla.mid
  python skeleton_morph.py morph a.mid b.mid --curve "1:0,12:1" --bars 12
  python skeleton_morph.py steps a.mid b.mid --steps 6 --output-dir pasos/
  python skeleton_morph.py match a.mid b.mid --skeleton 0.5
  python skeleton_morph.py selftest
"""

import sys
import os
import math
import argparse
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

try:
    from score_layers import (read_midi, write_midi, analyze_notes, split_roles, Note, sparkline,
                              NOTE_S, NOTE_F, synth_piece)
except ImportError:
    print("ERROR: requiere score_layers.py en el mismo directorio (E/S MIDI y capas)")
    sys.exit(1)

VERSION = "1.0"
_COLORS = {"R": "\033[0m", "B": "\033[1m", "G": "\033[90m", "GRN": "\033[92m",
           "YEL": "\033[93m", "RED": "\033[91m"}
_USE_COLOR = sys.stdout.isatty()
BIG = 1e6


def _c(k):
    return _COLORS.get(k, "") if _USE_COLOR else ""


def _ensure_parent(path):
    p = Path(path)
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
#  ALGORITMO HÚNGARO (exacto, O(n³), vectorizado por filas)
# ══════════════════════════════════════════════════════════════════════════════

def hungarian(cost: np.ndarray) -> List[Tuple[int, int]]:
    """Asignación de coste mínimo (matriz n×m, n ≤ m). Devuelve pares (fila, columna)."""
    cost = np.asarray(cost, dtype=float)
    n, m = cost.shape
    if n > m:
        return [(i, j) for (j, i) in hungarian(cost.T)]
    u = np.zeros(n + 1)
    v = np.zeros(m + 1)
    p = np.zeros(m + 1, dtype=int)
    way = np.zeros(m + 1, dtype=int)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = np.full(m + 1, np.inf)
        used = np.zeros(m + 1, dtype=bool)
        while True:
            used[j0] = True
            i0 = p[j0]
            cur = cost[i0 - 1] - u[i0] - v[1:]
            free = ~used[1:]
            upd = free & (cur < minv[1:])
            idx = np.nonzero(upd)[0] + 1
            minv[idx] = cur[idx - 1]
            way[idx] = j0
            cand = np.where(free, minv[1:], np.inf)
            j1 = int(cand.argmin()) + 1
            delta = cand[j1 - 1]
            for j in np.nonzero(used)[0]:
                u[p[j]] += delta
                v[j] -= delta
            minv[~used] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    return [(int(p[j]) - 1, j - 1) for j in range(1, m + 1) if p[j]]


def ot_match(C: np.ndarray, birth: float) -> Tuple[List[Tuple[int, int]], List[int], List[int], float]:
    """Transporte desbalanceado: empareja filas con columnas o las deja nacer/morir (coste `birth`).
    Devuelve (parejas, muertas_de_A, nacidas_de_B, coste_total)."""
    nA, nB = C.shape
    N = nA + nB
    M = np.full((N, N), BIG)
    M[:nA, :nB] = C
    for i in range(nA):
        M[i, nB + i] = birth
    for j in range(nB):
        M[nA + j, j] = birth
    M[nA:, nB:] = 0.0
    pairs, dead, born, tot = [], [], [], 0.0
    for (i, j) in hungarian(M):
        tot += M[i, j]
        if i < nA and j < nB:
            pairs.append((i, j))
        elif i < nA:
            dead.append(i)
        elif j < nB:
            born.append(j)
    return sorted(pairs), sorted(dead), sorted(born), float(tot)


# ══════════════════════════════════════════════════════════════════════════════
#  CARGA DE PIEZAS: VOCES, NIVELES, ESQUELETO
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class V:
    pitch: int
    start: float
    dur: float
    vel: int
    level: float          # menor = más estructural
    mw: float             # peso métrico
    u: float = 0.0        # tiempo normalizado 0..1
    skel: bool = False
    parent: int = -1      # índice (dentro de la voz) de la nota de esqueleto de la que cuelga
    prio: float = 0.0


def _pc_hist(notes: Sequence[Note]) -> np.ndarray:
    h = np.zeros(12)
    for n in notes:
        h[n.pitch % 12] += max(n.end - n.start, 0.05)
    s = h.sum()
    return h / s if s > 0 else h


def _key_tonic(L: dict) -> Tuple[int, int]:
    from collections import Counter
    cnt = Counter(b["key"] for b in L["bars"])
    name, _ = cnt.most_common(1)[0]
    t, md = name.split()
    tonic = NOTE_S.index(t) if t in NOTE_S else NOTE_F.index(t)
    return tonic, (1 if md == "minor" else 0)


@dataclass
class Piece:
    path: str
    voices: Dict[str, List[V]]
    length: float
    bpb: float
    ts: Tuple[int, int]
    hist: np.ndarray
    tonic: int
    mode: int
    tempo: float
    notes: List[Note]


def load_piece(path: str, voices: Sequence[str], skeleton: float, shift: int = 0,
               cap: int = 220) -> Piece:
    info = read_midi(path)
    L = analyze_notes(info.notes, ts_events=info.ts, with_tree=True)
    meter = L["_meter"]
    notes = L["_notes"]
    length = float(meter.starts[-1] + meter.lens[-1])
    roles = split_roles(notes)
    tree = L.get("tree")
    out: Dict[str, List[V]] = {}
    for vname in voices:
        ns = sorted(roles["melody" if vname == "melody" else "bass"], key=lambda n: n.start)
        if not ns:
            continue
        lv: Dict[int, int] = {}
        maxlv = 0
        if vname == "melody" and tree:
            lv = {int(k): v for k, v in tree["level_of_note"].items()}
            maxlv = tree["max_level"]
        vs: List[V] = []
        for i, n in enumerate(ns):
            mw = float(meter.metric_weight(n.start))
            if vname == "melody" and tree:
                level = float(lv.get(i, maxlv + 1))
            else:
                b = meter.bar_of(n.start)
                off = n.start - meter.starts[b]
                level = 0.0 if off < 1e-3 else (1.0 if abs(off - round(off)) < 1e-3 else 2.0)
            vs.append(V(n.pitch + shift, n.start, max(n.end - n.start, 0.05), n.vel, level, mw,
                        n.start / length))
        order = sorted(range(len(vs)), key=lambda i: (vs[i].level, -vs[i].mw, vs[i].start))
        n_sk = min(len(vs), cap, max(4, int(math.ceil(skeleton * len(vs)))))
        sk = set(order[:n_sk]) | {0, len(vs) - 1}
        for i in sk:
            vs[i].skel = True
        sk_idx = sorted(sk)
        sk_t = np.array([vs[i].start for i in sk_idx])
        for i, v in enumerate(vs):
            if v.skel:
                v.parent = i
            else:
                v.parent = sk_idx[int(np.abs(sk_t - v.start).argmin())]
            v.prio = v.level * 10.0 - v.mw
        out[vname] = vs
    if not out:
        raise ValueError(f"{os.path.basename(path)}: sin notas en las voces pedidas")
    tonic, mode = _key_tonic(L)
    hist = np.roll(_pc_hist(notes), shift)
    ts = info.ts[0][1:3] if info.ts else (4, 4)
    return Piece(path, out, length, float(meter.lens[0]), (int(ts[0]), int(ts[1])), hist,
                 (tonic + shift) % 12, mode, info.tempo_bpm, notes)


# ══════════════════════════════════════════════════════════════════════════════
#  MORPH DE UNA VOZ
# ══════════════════════════════════════════════════════════════════════════════

def parse_curve(s: str) -> Callable[[float, float], float]:
    pts = sorted((float(a), float(b)) for a, b in (p.split(":") for p in s.split(",")))
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]

    def f(t_beats: float, bpb: float) -> float:
        return float(np.clip(np.interp(t_beats / bpb + 1.0, xs, ys), 0.0, 1.0))
    return f


def const_alpha(a: float) -> Callable[[float, float], float]:
    return lambda t, bpb: a


def snap_set(hA: np.ndarray, hB: np.ndarray, alpha: float) -> Tuple[set, np.ndarray]:
    h = (1 - alpha) * hA + alpha * hB
    kA = int(np.clip((hA >= 0.03).sum(), 5, 9))
    kB = int(np.clip((hB >= 0.03).sum(), 5, 9))
    K = int(round((1 - alpha) * kA + alpha * kB))
    return set(np.argsort(-h)[:K].tolist()), h


def snap_pitch(pitch: int, allowed: set, h: np.ndarray) -> int:
    if pitch % 12 in allowed:
        return pitch
    best, bd = pitch, 99
    for d in (1, -1, 2, -2, 3, -3):
        if (pitch + d) % 12 in allowed:
            if abs(d) < bd or (abs(d) == bd and h[(pitch + d) % 12] > h[best % 12]):
                best, bd = pitch + d, abs(d)
            if abs(d) > bd:
                break
    return best


def skeleton_cost(SA: List[V], SB: List[V], W: dict, maxA: float, maxB: float) -> np.ndarray:
    ua = np.array([v.u for v in SA])[:, None]
    ub = np.array([v.u for v in SB])[None, :]
    pa = np.array([v.pitch for v in SA], dtype=float)[:, None]
    pb = np.array([v.pitch for v in SB], dtype=float)[None, :]
    la = np.array([v.level for v in SA])[:, None] / (maxA + 1.0)
    lb = np.array([v.level for v in SB])[None, :] / (maxB + 1.0)
    ma = np.array([v.mw for v in SA])[:, None]
    mb = np.array([v.mw for v in SB])[None, :]
    return (W["time"] * np.abs(ua - ub) + W["pitch"] * np.abs(pa - pb) / 12.0
            + W["level"] * np.abs(la - lb) + W["metric"] * np.abs(ma - mb))


def morph_voice(VA: List[V], VB: List[V], LA: float, LB: float, Lout: float, bpb: float,
                alpha_fn: Callable[[float, float], float], W: dict, hA: np.ndarray,
                hB: np.ndarray) -> Tuple[List[Note], dict]:
    sA, sB = Lout / LA, Lout / LB
    ia = [i for i, v in enumerate(VA) if v.skel]
    ib = [i for i, v in enumerate(VB) if v.skel]
    SA, SB = [VA[i] for i in ia], [VB[i] for i in ib]
    maxA = max(v.level for v in VA)
    maxB = max(v.level for v in VB)
    C = skeleton_cost(SA, SB, W, maxA, maxB)
    pairs, dead, born, tot = ot_match(C, W["birth"])
    # posición resultante de cada nota de esqueleto: (t, pitch) nueva y original
    posA: Dict[int, Tuple[float, float]] = {}
    posB: Dict[int, Tuple[float, float]] = {}
    items = []          # (t, pitch, dur, vel, prio, alpha, snap, tag)
    for (i, j) in pairs:
        a, b = SA[i], SB[j]
        al = alpha_fn((a.u + b.u) / 2 * Lout, bpb)
        t = ((1 - al) * a.u + al * b.u) * Lout
        p = (1 - al) * a.pitch + al * b.pitch
        posA[ia[i]] = (t, p)
        posB[ib[j]] = (t, p)
        items.append((t, p, (1 - al) * a.dur * sA + al * b.dur * sB, (1 - al) * a.vel + al * b.vel,
                      0.0, al, True, "M"))
    for i in dead:
        a = SA[i]
        t = a.u * Lout
        al = alpha_fn(t, bpb)
        tau = 0.55 + 0.45 * (1 - a.level / (maxA + 1.0))
        posA[ia[i]] = (t, float(a.pitch))
        if al < tau:
            items.append((t, float(a.pitch), a.dur * sA, a.vel, 0.5 + a.level, al, False, "A"))
    for j in born:
        b = SB[j]
        t = b.u * Lout
        al = alpha_fn(t, bpb)
        tau = 0.55 + 0.45 * (1 - b.level / (maxB + 1.0))
        posB[ib[j]] = (t, float(b.pitch))
        if (1 - al) < tau:
            items.append((t, float(b.pitch), b.dur * sB, b.vel, 0.5 + b.level, al, False, "B"))
    # ornamentos: rango determinista por importancia (más estructural = más resistente)
    stats = {"pairs": len(pairs), "dead": len(dead), "born": len(born), "cost": tot,
             "skel_A": len(SA), "skel_B": len(SB), "orn_A": 0, "orn_B": 0}
    for side, V_, pos, sc, mx, tag in (("A", VA, posA, sA, maxA, "a"), ("B", VB, posB, sB, maxB, "b")):
        orn = [i for i, v in enumerate(V_) if not v.skel]
        orn.sort(key=lambda i: V_[i].prio)
        M = len(orn)
        for r, i in enumerate(orn):
            v = V_[i]
            tau = 0.9 - 0.8 * r / max(M - 1, 1)
            t0 = v.u * Lout
            al = alpha_fn(t0, bpb)
            on = (al < tau) if side == "A" else ((1 - al) < tau)
            if not on:
                continue
            par = V_[v.parent]
            tp_new, pp_new = pos.get(v.parent, (par.u * Lout, float(par.pitch)))
            t = tp_new + (v.u - par.u) * Lout
            p = pp_new + (v.pitch - par.pitch)
            items.append((t, p, v.dur * sc, v.vel, 5.0 + v.prio, al, abs(pp_new - par.pitch) > 0.5, tag))
            stats["orn_" + side] += 1
    # colisiones: se conserva la de mejor prioridad si dos notas empiezan casi a la vez
    items.sort(key=lambda it: (it[4], it[0]))
    kept: List[tuple] = []
    onsets = np.empty(0)
    for it in items:
        t = it[0]
        if t < -1e-6 or t >= Lout - 1e-6:
            continue
        if len(onsets) and np.abs(onsets - t).min() < (0.04 if it[7] in ("M", "A", "B") else 0.09):
            continue
        kept.append(it)
        onsets = np.append(onsets, t)
    kept.sort(key=lambda it: it[0])
    cache: Dict[int, Tuple[set, np.ndarray]] = {}
    out: List[Note] = []
    for k, (t, p, d, vel, prio, al, snap, tag) in enumerate(kept):
        pi = int(round(p))
        if snap:
            key = int(round(al * 20))
            if key not in cache:
                cache[key] = snap_set(hA, hB, key / 20.0)
            pi = snap_pitch(pi, *cache[key])
        pi = int(np.clip(pi, 21, 108))
        nxt = kept[k + 1][0] if k + 1 < len(kept) else Lout
        end = min(t + max(d, 0.1), nxt, Lout)
        if end - t < 0.05:
            end = t + 0.05
        out.append(Note(pi, max(t, 0.0), end, int(np.clip(vel, 20, 127)), 0, 0))
    stats["kept"] = len(out)
    stats["pairs_detail"] = [(SA[i], SB[j], float(C[i, j])) for (i, j) in pairs]
    return out, stats


# ══════════════════════════════════════════════════════════════════════════════
#  FUNDIDO CRUZADO ESTOCÁSTICO (línea base, lo que hace morpher.py en «notes»)
# ══════════════════════════════════════════════════════════════════════════════

def crossfade_voice(VA: List[V], VB: List[V], LA: float, LB: float, Lout: float, bpb: float,
                    alpha_fn, seed: int) -> List[Note]:
    rng = random.Random(seed)
    items = []
    for V_, L_, tag in ((VA, LA, "A"), (VB, LB, "B")):
        for v in V_:
            t = v.u * Lout
            al = alpha_fn(t, bpb)
            r = rng.random()
            if (tag == "A" and r >= al) or (tag == "B" and r < al):
                items.append((t, v.pitch, v.dur * Lout / L_, v.vel))
    items.sort()
    out = []
    for k, (t, p, d, vel) in enumerate(items):
        nxt = items[k + 1][0] if k + 1 < len(items) else Lout
        out.append(Note(int(p), t, max(t + 0.05, min(t + d, nxt)), vel, 0, 0))
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  RASGOS Y MÉTRICAS
# ══════════════════════════════════════════════════════════════════════════════

def features(notes_by_voice: Dict[str, Sequence[Note]]) -> np.ndarray:
    allv = [n for ns in notes_by_voice.values() for n in ns]
    if not allv:
        return np.zeros(16)
    span = max(n.end for n in allv) - min(n.start for n in allv)
    h = _pc_hist(allv)
    mel = sorted(notes_by_voice.get("melody", []) or allv, key=lambda n: n.start)
    iv = np.abs(np.diff([n.pitch for n in mel])) if len(mel) > 1 else np.array([0.0])
    f = np.concatenate([h, [np.mean([n.pitch for n in allv]) / 60.0, len(allv) / max(span, 1.0) / 4.0,
                            np.mean([n.end - n.start for n in allv]) / 2.0, float(np.mean(iv)) / 12.0]])
    return f


def feat_dist(a: np.ndarray, b: np.ndarray) -> float:
    w = np.concatenate([np.full(12, 2.0), np.ones(4)])
    return float(np.sqrt((w * (a - b) ** 2).sum()))


def leap_stats(melody: Sequence[Note]) -> Tuple[float, float]:
    ns = sorted(melody, key=lambda n: n.start)
    if len(ns) < 2:
        return 0.0, 0.0
    iv = np.abs(np.diff([n.pitch for n in ns]))
    return float(iv.mean()), float((iv > 7).mean())


def spearman(x: Sequence[float], y: Sequence[float]) -> float:
    if len(x) < 3:
        return 1.0
    rx = np.argsort(np.argsort(x)).astype(float)
    ry = np.argsort(np.argsort(y)).astype(float)
    if rx.std() == 0 or ry.std() == 0:
        return 0.0
    return float(np.corrcoef(rx, ry)[0, 1])


# ══════════════════════════════════════════════════════════════════════════════
#  API
# ══════════════════════════════════════════════════════════════════════════════

DEFAULT_W = {"time": 3.0, "pitch": 2.0, "level": 0.6, "metric": 0.5, "birth": 3.0}


def prepare(a_path: str, b_path: str, voices: Sequence[str], skeleton: float, align: str):
    A = load_piece(a_path, voices, skeleton)
    shift = 0
    if align == "tonic":
        shift = ((A.tonic - _tonic_only(b_path) + 6) % 12) - 6
    B = load_piece(b_path, voices, skeleton, shift)
    return A, B, shift


def _tonic_only(path: str) -> int:
    info = read_midi(path)
    return _key_tonic(analyze_notes(info.notes, ts_events=info.ts))[0]


def morph_pieces(A: Piece, B: Piece, alpha_fn, W: dict, bars: Optional[int] = None,
                 seed: int = 0, baseline: bool = False) -> dict:
    bpb = A.bpb
    ts_ = np.linspace(0, max(A.length, B.length), 64)
    am = float(np.mean([alpha_fn(t, bpb) for t in ts_]))
    Lout = bars * bpb if bars else max(bpb, round(((1 - am) * A.length + am * B.length) / bpb) * bpb)
    res, stats = {}, {}
    for vname in A.voices:
        if vname not in B.voices:
            continue
        if baseline:
            res[vname] = crossfade_voice(A.voices[vname], B.voices[vname], A.length, B.length, Lout, bpb,
                                         alpha_fn, seed)
        else:
            res[vname], stats[vname] = morph_voice(A.voices[vname], B.voices[vname], A.length, B.length,
                                                   Lout, bpb, alpha_fn, W, A.hist, B.hist)
    if not res:
        raise ValueError("las dos piezas no comparten ninguna voz (melodía/bajo)")
    return {"voices": res, "stats": stats, "length": Lout, "bpb": bpb}


def write_morph(res: dict, path: str, bpm: float, ts: Tuple[int, int]):
    names, tracks = [], []
    for k, ch in (("melody", 0), ("bass", 1)):
        if k in res["voices"]:
            tracks.append([Note(n.pitch, n.start, n.end, n.vel, ch, ch) for n in res["voices"][k]])
            names.append("melodía" if k == "melody" else "bajo")
    write_midi(path, tracks, bpm=bpm, ts=ts, names=names)


def morph_files(a_path: str, b_path: str, alpha: float = 0.5, curve: Optional[str] = None,
                voices=("melody", "bass"), skeleton: float = 0.35, align: str = "tonic",
                W: Optional[dict] = None, bars: Optional[int] = None) -> dict:
    A, B, shift = prepare(a_path, b_path, voices, skeleton, align)
    fn = parse_curve(curve) if curve else const_alpha(alpha)
    return morph_pieces(A, B, fn, dict(DEFAULT_W, **(W or {})), bars)


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDOS
# ══════════════════════════════════════════════════════════════════════════════

def _W(a) -> dict:
    return {"time": getattr(a, "w_time", 3.0), "pitch": getattr(a, "w_pitch", 2.0),
            "level": getattr(a, "w_level", 0.6), "metric": getattr(a, "w_metric", 0.5), "birth": a.birth}


def _voices(a) -> List[str]:
    v = [x.strip() for x in a.voices.split(",") if x.strip()]
    for x in v:
        if x not in ("melody", "bass"):
            raise ValueError(f"voz no válida: {x} (melody o bass)")
    return v


def cmd_morph(a) -> int:
    A, B, shift = prepare(a.a, a.b, _voices(a), a.skeleton, a.align_key)
    fn = parse_curve(a.curve) if a.curve else const_alpha(a.alpha)
    res = morph_pieces(A, B, fn, _W(a), a.bars)
    print(f"  A: {os.path.basename(a.a)} · {A.length / A.bpb:.0f} compases · tónica {NOTE_S[A.tonic]}"
          f"{'m' if A.mode else ''}")
    print(f"  B: {os.path.basename(a.b)} · {B.length / B.bpb:.0f} compases · tónica {NOTE_S[B.tonic]}"
          f"{'m' if B.mode else ''}{f' (transportada {shift:+d})' if shift else ''}")
    print(f"  resultado: {res['length'] / res['bpb']:.0f} compases · "
          f"{'α=' + format(a.alpha, '.2f') if not a.curve else 'curva ' + a.curve}")
    for k, st in res["stats"].items():
        print(f"  {k}: esqueleto A {st['skel_A']} · B {st['skel_B']} → {st['pairs']} parejas, "
              f"{st['dead']} mueren, {st['born']} nacen · ornamentos A {st['orn_A']} / B {st['orn_B']}"
              f" · {st['kept']} notas · coste OT {st['cost']:.2f}")
    write_morph(res, a.output, a.bpm, A.ts)
    print(f"  MIDI → {a.output}")
    return 0


def cmd_match(a) -> int:
    A, B, shift = prepare(a.a, a.b, _voices(a), a.skeleton, a.align_key)
    for vname in A.voices:
        if vname not in B.voices:
            continue
        VA, VB = A.voices[vname], B.voices[vname]
        SA = [v for v in VA if v.skel]
        SB = [v for v in VB if v.skel]
        C = skeleton_cost(SA, SB, dict(DEFAULT_W, birth=a.birth), max(v.level for v in VA), max(v.level for v in VB))
        pairs, dead, born, tot = ot_match(C, a.birth)
        print(f"\n  {vname}: esqueleto A {len(SA)} · B {len(SB)} · coste OT {tot:.2f}")
        print(f"  {'A (compás.pulso · tono)':<26}{'B (compás.pulso · tono)':<26}{'coste':>7}")
        pn = lambda v, bpb: f"c.{int(v.start // bpb) + 1} p.{(v.start % bpb) + 1:.1f} · {v.pitch}"
        for (i, j) in pairs:
            print(f"  {pn(SA[i], A.bpb):<26}{pn(SB[j], B.bpb):<26}{C[i, j]:>7.2f}")
        print(f"  mueren {len(dead)} notas de A · nacen {len(born)} de B")
    return 0


def cmd_steps(a) -> int:
    voices = _voices(a)
    A, B, shift = prepare(a.a, a.b, voices, a.skeleton, a.align_key)
    W = _W(a)
    Path(a.output_dir).mkdir(parents=True, exist_ok=True)
    fA = features({k: [Note(v.pitch, v.start, v.start + v.dur, v.vel) for v in vs] for k, vs in A.voices.items()})
    fB = features({k: [Note(v.pitch, v.start, v.start + v.dur, v.vel) for v in vs] for k, vs in B.voices.items()})
    print(f"  distancia de rasgos A↔B: {feat_dist(fA, fB):.3f}")
    print(f"\n  {'α':>5} {'notas':>6} {'d(A,M)':>8} {'d(M,B)':>8} {'salto medio':>12} {'saltos>5ª':>10}   "
          f"{'fundido: d(A,M)':>16} {'salto':>7} {'>5ª':>6}")
    al, dA, dB, dAx = [], [], [], []
    for k in range(a.steps + 1):
        alpha = k / a.steps
        res = morph_pieces(A, B, const_alpha(alpha), W)
        base = morph_pieces(A, B, const_alpha(alpha), W, seed=k, baseline=True)
        out = os.path.join(a.output_dir, f"{a.prefix}_{k:02d}.mid")
        write_morph(res, out, a.bpm, A.ts)
        fM = features(res["voices"])
        fX = features(base["voices"])
        mel = res["voices"].get("melody", [])
        lm, lf = leap_stats(mel)
        lxm, lxf = leap_stats(base["voices"].get("melody", []))
        n = sum(len(v) for v in res["voices"].values())
        al.append(alpha)
        dA.append(feat_dist(fA, fM))
        dB.append(feat_dist(fM, fB))
        dAx.append(feat_dist(fA, fX))
        print(f"  {alpha:>5.2f} {n:>6} {dA[-1]:>8.3f} {dB[-1]:>8.3f} {lm:>12.2f} {lf * 100:>9.0f}%   "
              f"{dAx[-1]:>16.3f} {lxm:>7.2f} {lxf * 100:>5.0f}%")
    rho = spearman(al, dA)
    rhoB = spearman(al, [-x for x in dB])
    rhoX = spearman(al, dAx)
    print(f"\n  monotonía (Spearman, 1 = perfecta): d(A,M) {rho:+.2f} · d(M,B) {rhoB:+.2f}"
          f"   |   fundido cruzado {rhoX:+.2f}")
    print(f"  {_c('G')}d(A,M) {sparkline(dA)}   d(M,B) {sparkline(dB)}{_c('R')}")
    print(f"  {a.steps + 1} ficheros en {a.output_dir}/{a.prefix}_NN.mid")
    return 0


def run_selftest(seed: int) -> int:
    import tempfile
    rng = random.Random(seed)
    ok = True
    # 1) húngaro vs fuerza fuerza bruta (exacto) y vs scipy si existe
    import itertools
    r = np.random.default_rng(seed)
    for n, m in ((6, 6), (5, 7)):
        Cm = r.random((n, m)) * 10
        h = hungarian(Cm)
        hc = sum(Cm[i, j] for i, j in h)
        bf = min(sum(Cm[i, p[i]] for i in range(n)) for p in itertools.permutations(range(m), n))
        c = abs(hc - bf) < 1e-9
        print(f"  [{'ok' if c else 'FALLO'}] húngaro {n}×{m} = fuerza bruta: {hc:.4f} vs {bf:.4f}")
        ok &= c
    try:
        from scipy.optimize import linear_sum_assignment
        Cm = r.random((60, 60)) * 10
        ri, ci = linear_sum_assignment(Cm)
        c = abs(sum(Cm[i, j] for i, j in hungarian(Cm)) - Cm[ri, ci].sum()) < 1e-6
        print(f"  [{'ok' if c else 'FALLO'}] húngaro propio = scipy (60×60)")
        ok &= c
    except ImportError:
        print("  [--] scipy no disponible: se omite la comparación")
    # 2) desbalanceado: no más parejas que min(n, m) y nacen/mueren el resto
    Cm = r.random((9, 4)) * 3
    pairs, dead, born, tot = ot_match(Cm, 1.0)
    c = len(pairs) <= 4 and len(pairs) + len(dead) == 9 and len(pairs) + len(born) == 4
    print(f"  [{'ok' if c else 'FALLO'}] transporte desbalanceado: {len(pairs)} parejas, {len(dead)} mueren, {len(born)} nacen")
    ok &= c
    # 3) piezas sintéticas: 4 parejas, se juzga la mediana (una pareja degenerada no decide)
    tmp = tempfile.mkdtemp(prefix="sm_")
    alphas = [0.0, 0.25, 0.5, 0.75, 1.0]
    toN = lambda P: {k: [Note(v.pitch, v.start, v.start + v.dur, v.vel) for v in vs] for k, vs in P.voices.items()}
    rhos, btws, near0, ldiff, lbase = [], [], [], [], []
    mids, A0 = None, None
    for k in range(4):
        pa, pb = os.path.join(tmp, f"a{k}.mid"), os.path.join(tmp, f"b{k}.mid")
        for p in (pa, pb):
            notes, _, _, _ = synth_piece(rng)
            write_midi(p, [notes], bpm=100)
        A, B, sh = prepare(pa, pb, ("melody", "bass"), 0.35, "tonic")
        fA, fB = features(toN(A)), features(toN(B))
        dAB = max(feat_dist(fA, fB), 1e-9)
        dA, dB_, cur = [], [], {}
        for al in alphas:
            res = morph_pieces(A, B, const_alpha(al), dict(DEFAULT_W))
            base = morph_pieces(A, B, const_alpha(al), dict(DEFAULT_W), seed=7, baseline=True)
            cur[al] = res
            fM = features(res["voices"])
            dA.append(feat_dist(fA, fM))
            dB_.append(feat_dist(fM, fB))
            if 0 < al < 1:
                ldiff.append(leap_stats(res["voices"]["melody"])[1])
                lbase.append(leap_stats(base["voices"]["melody"])[1])
        rhos.append(spearman(alphas, dA))
        btws.append(float(np.mean([(x + y) / dAB for x, y in zip(dA[1:-1], dB_[1:-1])])))
        near0.append(dA[0] / dAB)
        if mids is None:
            mids, A0 = cur, A
    mr, mb = float(np.median(rhos)), float(np.median(btws))
    c = mr >= 0.8
    print(f"  [{'ok' if c else 'FALLO'}] monotonía d(A,M) vs α (4 parejas): Spearman mediana {mr:+.2f}"
          f"  ({', '.join(f'{x:+.2f}' for x in rhos)})")
    ok &= c
    c = mb <= 1.7
    print(f"  [{'ok' if c else 'FALLO'}] intermedias cerca del camino A→B: (d(A,M)+d(M,B))/d(A,B) mediana {mb:.2f} (1 = sobre el camino)")
    ok &= c
    c = max(near0) <= 0.35
    print(f"  [{'ok' if c else 'FALLO'}] α=0 queda cerca de A: d(A,M)/d(A,B) máx {max(near0):.2f}")
    ok &= c
    c = np.mean(ldiff) <= np.mean(lbase) + 1e-9
    print(f"  [{'ok' if c else 'FALLO'}] saltos >5ª: transporte {np.mean(ldiff) * 100:.0f}% ≤ fundido cruzado {np.mean(lbase) * 100:.0f}%")
    ok &= c
    A = A0
    out = os.path.join(tmp, "m.mid")
    write_morph(mids[0.5], out, 100, A0.ts)
    chk = read_midi(out)
    c = len(chk.notes) > 10
    print(f"  [{'ok' if c else 'FALLO'}] MIDI intermedio legible ({len(chk.notes)} notas)")
    ok &= c
    fn = parse_curve("1:0,8:1")
    c = abs(fn(0, 4.0) - 0.0) < 1e-9 and abs(fn(7 * 4.0, 4.0) - 1.0) < 1e-9
    print(f"  [{'ok' if c else 'FALLO'}] curva por compases: α(1)=0, α(8)=1")
    ok &= c
    print(f"  resultado: {'APROBADO' if ok else 'REVISAR'}")
    return 0 if ok else 2


def _common(p):
    p.add_argument("--voices", default="melody,bass")
    p.add_argument("--skeleton", type=float, default=0.35)
    p.add_argument("--birth", type=float, default=3.0)
    p.add_argument("--align-key", default="tonic", choices=["none", "tonic"])


def build_parser():
    ap = argparse.ArgumentParser(prog="skeleton_morph.py",
                                 description="Metamorfosis entre dos piezas por transporte óptimo del esqueleto.")
    ap.add_argument("--no-color", action="store_true")
    sp = ap.add_subparsers(dest="cmd")
    p = sp.add_parser("morph")
    p.add_argument("a")
    p.add_argument("b")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--alpha", type=float, default=0.5)
    g.add_argument("--curve")
    p.add_argument("--bars", type=int)
    _common(p)
    p.add_argument("--w-time", type=float, default=3.0)
    p.add_argument("--w-pitch", type=float, default=2.0)
    p.add_argument("--w-level", type=float, default=0.6)
    p.add_argument("--w-metric", type=float, default=0.5)
    p.add_argument("--bpm", type=float, default=100.0)
    p.add_argument("--output", default="morph.mid")
    p.set_defaults(fn=cmd_morph)
    p = sp.add_parser("steps")
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("--steps", type=int, default=4)
    p.add_argument("--output-dir", default=".")
    p.add_argument("--prefix", default="morph")
    _common(p)
    p.add_argument("--bpm", type=float, default=100.0)
    p.set_defaults(fn=cmd_steps)
    p = sp.add_parser("match")
    p.add_argument("a")
    p.add_argument("b")
    _common(p)
    p.set_defaults(fn=cmd_match, voices="melody")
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
    print(f"\n{'═' * 78}\n  {_c('B')}SKELETON MORPH v{VERSION}  ·  {a.cmd}{_c('R')}\n{'═' * 78}")
    try:
        return a.fn(a)
    except (ValueError, OSError, KeyError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
