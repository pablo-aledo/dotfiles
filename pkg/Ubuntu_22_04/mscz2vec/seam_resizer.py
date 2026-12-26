#!/usr/bin/env python3
"""
seam_resizer.py — Seam Resizer: cambia la duración de un MIDI quitando o
repitiendo lo prescindible (seam carving musical)
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
El «seam carving» (Avidan y Shamir, 2007) cambia el tamaño de una imagen
quitando los caminos de píxeles de menor ENERGÍA, en vez de recortar un
borde o deformarlo todo. Aquí la imagen es la obra, la columna es el pulso y
la energía es cuánto se perdería musicalmente si ese pulso desapareciera.
Una programación dinámica elige QUÉ tramos quitar (o repetir) para llegar a
la duración pedida con el menor daño y las junturas más suaves.

TÉCNICA:
  [1] Rejilla de pulsos a partir de los cambios de compás del fichero.
  [2] Energía por pulso = suma ponderada (0-1) de:
        sorpresa   −log2 P de los intervalos de la línea superior con un
                   n-grama que aprende mientras lee (la 2ª vez es barata)
        novedad    1 − máxima similitud con un compás ANTERIOR
        cadencia   bajo que salta 4ª/5ª hacia una nota larga, o reposo
        clímax     cercanía al máximo de densidad × dinámica × registro
  [3] Coste de juntura (p → q): distancia entre lo que sonaba originalmente
      después de p y lo que ahora suena (q): croma, bajo, registro,
      densidad, dinámica y notas cortadas. Si son iguales, cuesta 0.
  [4] Programación dinámica sobre tramos. Un tramo quitado o repetido mide
      siempre compases enteros y empieza y acaba en la MISMA posición
      métrica (con --grid beat puede empezar a mitad de compás sin romper
      el metro).
  [5] Reescritura: se conservan pistas, canales y programas; en cada juntura
      se restituye el estado (tempo, compás, armadura, programa, CC, pedal,
      pitch bend) y se vuelven a atacar las notas que venían sostenidas.

HONESTIDAD (leer antes de confiar):
  · La energía es una heurística, no un modelo de lo que un oyente echaría
    de menos. Revisa «analyze» y protege lo importante con --keep.
  · No reescribe material: no modula ni compone puentes. Una juntura entre
    tonalidades distintas puede sonar brusca (míralo en el coste).
  · La duración se ajusta a compases enteros, así que el objetivo es
    aproximado; el informe dice lo conseguido.
  · Alargar es repetir tramos (como mucho una vez cada uno), no variar.

COMO MÓDULO:
  from seam_resizer import load_piece, energy_map, plan_resize, render
  pc = load_piece("obra.mid")
  E  = energy_map(pc)["energy"]                     # un valor por pulso
  plan = plan_resize(pc, E, target_beats=96)
  render(pc, plan["ranges"], "corta.mid")

DEPENDENCIAS: mido · numpy

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  analyze    MIDI → mapa de energía por compás (informe + JSON)
  resize     MIDI → versión más corta o más larga
  selftest   comprobaciones sintéticas

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  analyze  midi [--weights "sorp,nov,cad,cli"] [--output F]
  resize   midi (--ratio R | --bars N | --seconds S) [--output F]
           [--method seam|trim] [--grid bar|beat] [--keep "1-4,17"]
           [--min-cut N] [--max-cut N] [--weights W] [--splice-weight X]
           [--plan F]
  selftest
  (global) --no-color

  --ratio R        Duración final respecto a la original, en compases
                   (0.75 = 75 %; 1.25 = alargar un cuarto)
  --bars N         Compases finales deseados
  --seconds S      Segundos finales deseados (vía compases, aproximado)
  --method         seam (defecto) o trim: recorte simple del final dejando
                   la coda, como línea base para comparar de oído
  --grid           Dónde puede empezar un corte: bar (defecto) o beat
  --keep           Compases intocables (numerados desde 1). El primero y el
                   último se protegen siempre
  --min-cut/--max-cut  Longitud de cada tramo, en compases
  --splice-weight  Cuánto pesa la suavidad de la juntura frente a la energía
  --plan F         Guarda el plan (compases de origen y junturas) en JSON

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[analyze]
midi            file  io=in ext=mid required
--weights       str   default=0.30,0.30,0.20,0.20
--output        file  io=out ext=json
[resize]
midi            file  io=in ext=mid required
--ratio         float min=0.1 max=3 excludes=--bars,--seconds
--bars          int   min=2 excludes=--ratio,--seconds
--seconds       float min=1 unit=s excludes=--ratio,--bars
--output        file  io=out ext=mid alias=-o
--method        enum  values=seam|trim default=seam
--grid          enum  values=bar|beat default=bar
--keep          str
--min-cut       int   default=1 min=1
--max-cut       int   default=8 min=1
--weights       str   default=0.30,0.30,0.20,0.20
--splice-weight float default=1.0 min=0
--plan          file  io=out ext=json
[selftest]
[*]
--no-color      bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python seam_resizer.py analyze obra.mid
  python seam_resizer.py resize obra.mid --ratio 0.75
  python seam_resizer.py resize obra.mid --seconds 90 --keep "1-8,33-40"
  python seam_resizer.py resize obra.mid --bars 48 --grid beat --plan p.json
  python seam_resizer.py resize obra.mid --ratio 0.75 --method trim -o base.mid
  python seam_resizer.py resize obra.mid --ratio 1.3 --max-cut 4
  python seam_resizer.py selftest
"""

import argparse
import json
import math
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

try:
    import mido
    import numpy as np
except ImportError:
    print("ERROR: pip install mido numpy")
    sys.exit(1)

VERSION = "1.0"
DEFAULT_WEIGHTS = "0.30,0.30,0.20,0.20"
_C = {"R": "\033[0m", "B": "\033[1m", "G": "\033[90m", "YEL": "\033[93m"}
_USE_COLOR = sys.stdout.isatty()


def _c(k):
    return _C[k] if _USE_COLOR else ""


# ─────────────────────────────── E/S MIDI ───────────────────────────────────

class Piece:
    """Obra cargada: notas y eventos en ticks absolutos, más la rejilla."""


def load_piece(path):
    mid = mido.MidiFile(str(path))
    if mid.type == 2:
        raise ValueError("MIDI tipo 2 (secuencias independientes) no soportado")
    pc = Piece()
    pc.tpb, pc.type = mid.ticks_per_beat, mid.type
    pc.tracks, end = [], 0
    for track in mid.tracks:
        t, notes, events, open_notes = 0, [], [], defaultdict(list)
        for msg in track:
            t += msg.time
            if msg.type == "note_on" and msg.velocity > 0:
                open_notes[(msg.channel, msg.note)].append((t, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                stack = open_notes.get((msg.channel, msg.note))
                if stack:
                    s, v = stack.pop(0)
                    if t > s:
                        notes.append((s, t, msg.channel, msg.note, v))
            elif msg.type != "end_of_track":
                events.append((t, msg.copy(time=0)))
        for (ch, p), stack in open_notes.items():   # notas sin cerrar
            notes += [(s, max(t, s + 1), ch, p, v) for s, v in stack]
        notes.sort()
        end = max([end] + [n[1] for n in notes])
        pc.tracks.append({"notes": notes, "events": events})
    if not any(t["notes"] for t in pc.tracks):
        raise ValueError(f"{path}: no contiene notas")
    _build_grid(pc, end)
    return pc


def _build_grid(pc, end):
    """Pulsos [inicio, fin), su compás y posición, según los cambios de compás."""
    sigs = {0: (4, 4)}
    for tr in pc.tracks:
        for t, m in tr["events"]:
            if m.type == "time_signature":
                sigs[t] = (m.numerator, m.denominator)
    changes = sorted(sigs)
    pc.beats, pc.bars, t = [], [], 0
    while t < end:
        sig_t = max(c for c in changes if c <= t)
        num, den = sigs[sig_t]
        step = max(1, pc.tpb * 4 // den)
        following = [c for c in changes if c > t]
        first = len(pc.beats)
        for i in range(num):
            a = t + i * step
            if following and a >= following[0]:
                break
            b = min(a + step, following[0]) if following else a + step
            pc.beats.append({"start": a, "end": b, "bar": len(pc.bars),
                             "pos": i, "meter": (num, den)})
        pc.bars.append((first, len(pc.beats)))
        t = pc.beats[-1]["end"]


def tempo_events(pc):
    ev = [(t, m.tempo) for tr in pc.tracks for t, m in tr["events"]
          if m.type == "set_tempo"]
    return sorted(ev, key=lambda e: e[0])


def ticks_to_seconds(pc, a, b):
    total, cur, tempo = 0.0, a, 500000
    for t, tp in tempo_events(pc):
        if t <= a:
            tempo = tp
        elif t < b:
            total += mido.tick2second(t - cur, pc.tpb, tempo)
            cur, tempo = t, tp
    return total + mido.tick2second(b - cur, pc.tpb, tempo)


# ─────────────────────────────── Energía ────────────────────────────────────

def _pitched(pc):
    return sorted((n for tr in pc.tracks for n in tr["notes"] if n[2] != 9))


def beat_features(pc):
    """Por pulso: croma, rítmica, bajo, registro, densidad, velocidad, ligaduras."""
    notes = _pitched(pc) or sorted(n for tr in pc.tracks for n in tr["notes"])
    n = len(pc.beats)
    starts = np.array([b["start"] for b in pc.beats])
    F = {"chroma": np.zeros((n, 12)), "rhythm": np.zeros((n, 4)),
         "bass": np.full(n, np.nan), "reg": np.full(n, np.nan),
         "dens": np.zeros(n), "vel": np.zeros(n), "tied": np.zeros(n),
         "long": np.zeros(n)}
    sounding = [[] for _ in range(n)]
    for s, e, _, p, v in notes:
        i = max(0, int(np.searchsorted(starts, s, "right")) - 1)
        while i < n and pc.beats[i]["start"] < e:
            b = pc.beats[i]
            span = b["end"] - b["start"]
            ov = min(e, b["end"]) - max(s, b["start"])
            if ov > 0:
                F["chroma"][i, p % 12] += ov / span
                sounding[i].append(p)
                if s < b["start"]:
                    F["tied"][i] += 1
                else:
                    F["rhythm"][i, min(3, 4 * (s - b["start"]) // span)] = 1
                    F["dens"][i] += 1
                    F["vel"][i] += v
                    F["long"][i] = max(F["long"][i], (e - s) / span)
            i += 1
    for i in range(n):
        if sounding[i]:
            F["bass"][i], F["reg"][i] = min(sounding[i]), float(np.mean(sounding[i]))
        if F["dens"][i]:
            F["vel"][i] /= F["dens"][i]
    norm = np.linalg.norm(F["chroma"], axis=1, keepdims=True)
    F["chroma"] = F["chroma"] / np.where(norm == 0, 1, norm)
    return F


def _surprise(pc):
    """Sorpresa media por pulso de los intervalos de la línea superior."""
    top = {}
    for s, _, _, p, _ in _pitched(pc):
        top[s] = max(p, top.get(s, 0))
    onsets = sorted(top)
    starts = np.array([b["start"] for b in pc.beats])
    models = [defaultdict(Counter) for _ in range(3)]
    hist, total, count = [], np.zeros(len(pc.beats)), np.zeros(len(pc.beats))
    for prev, cur in zip(onsets, onsets[1:]):
        sym = max(-12, min(12, top[cur] - top[prev]))
        prob = 1 / 25
        for order, model in enumerate(models):       # Witten-Bell interpolado
            ctx = tuple(hist[len(hist) - order:]) if order <= len(hist) else None
            if ctx is None:
                break
            c = model[ctx]
            seen, types = sum(c.values()), len(c)
            if seen:
                prob = (c[sym] + types * prob) / (seen + types)
        i = max(0, int(np.searchsorted(starts, cur, "right")) - 1)
        total[i] += -math.log2(prob)
        count[i] += 1
        for order, model in enumerate(models):
            if order <= len(hist):
                model[tuple(hist[len(hist) - order:])][sym] += 1
        hist.append(sym)
    return total / np.maximum(count, 1)


def _scale01(x):
    lo, hi = float(np.min(x)), float(np.max(x))
    return (x - lo) / (hi - lo) if hi > lo else np.zeros_like(x)


def parse_weights(text):
    w = [float(x) for x in str(text).split(",")]
    if len(w) != 4 or min(w) < 0 or sum(w) == 0:
        raise ValueError("--weights necesita 4 números ≥0: sorp,nov,cad,cli")
    return [x / sum(w) for x in w]


def energy_map(pc, weights=DEFAULT_WEIGHTS):
    w = parse_weights(weights)
    F = beat_features(pc)
    n = len(pc.beats)
    bar_vecs, novelty = [], np.zeros(n)
    for a, b in pc.bars:
        width = max(bb - aa for aa, bb in pc.bars)
        v = np.zeros(width * 16)
        for k, i in enumerate(range(a, b)):
            v[16 * k:16 * k + 16] = np.concatenate([F["chroma"][i], F["rhythm"][i]])
        norm = np.linalg.norm(v)
        v = v / norm if norm else v
        sim = max((float(u @ v) for u in bar_vecs if len(u) == len(v)), default=0.0)
        novelty[a:b] = max(0.0, 1 - sim)
        bar_vecs.append(v)
    cadence = np.zeros(n)
    for i in range(1, n):
        a, b = F["bass"][i - 1], F["bass"][i]
        if not (np.isnan(a) or np.isnan(b)) and (b - a) % 12 == 5 and F["long"][i] >= 1.5:
            cadence[i - 1] = cadence[i] = 1.0
        elif F["long"][i] >= 2 and F["dens"][min(i + 1, n - 1)] == 0:
            cadence[i] = 0.7
    reg = np.nan_to_num(F["reg"], nan=0.0)
    intensity = _scale01(F["dens"]) + _scale01(F["vel"]) + _scale01(reg)
    climax = _scale01(intensity) ** 3
    parts = {"surprise": _scale01(_surprise(pc)), "novelty": _scale01(novelty),
             "cadence": cadence, "climax": climax}
    energy = sum(wi * parts[k] for wi, k in zip(w, parts))
    return {"energy": energy, "parts": parts, "features": F}


# ─────────────────────────── Junturas y planes ──────────────────────────────

def splice_cost(F, expected, actual):
    """Distancia entre el pulso que debía sonar y el que suena."""
    if expected == actual:
        return 0.0
    cost = 1.0 - float(F["chroma"][expected] @ F["chroma"][actual])
    if not F["chroma"][expected].any() and not F["chroma"][actual].any():
        cost = 0.0
    for key, scale, weight in (("bass", 12, 0.3), ("reg", 12, 0.3)):
        a, b = F[key][expected], F[key][actual]
        if not (np.isnan(a) or np.isnan(b)):
            cost += weight * min(1.0, abs(a - b) / scale)
    for key, weight in (("dens", 0.3), ("vel", 0.2)):
        a, b = F[key][expected], F[key][actual]
        cost += weight * abs(a - b) / max(a, b, 1)
    cost += 0.15 * min(3.0, max(0.0, F["tied"][actual] - F["tied"][expected]))
    return cost


def parse_keep(text, n_bars):
    keep = {0, n_bars - 1}
    for part in filter(None, (text or "").split(",")):
        a, _, b = part.partition("-")
        a, b = int(a), int(b or a)
        if not 1 <= a <= b <= n_bars:
            raise ValueError(f"--keep fuera de rango: {part} (hay {n_bars} compases)")
        keep.update(range(a - 1, b))
    return keep


def _segments(pc, keep, grid, min_cut, max_cut):
    """Tramos [a, b) de pulsos que se pueden quitar o repetir sin romper el metro."""
    n = len(pc.beats)
    segs = defaultdict(list)
    for a in range(n):
        if grid == "bar" and pc.beats[a]["pos"] != 0:
            continue
        for b in range(a + 1, n + 1):
            bars = pc.beats[b - 1]["bar"] - pc.beats[a]["bar"]
            if bars > max_cut:
                break
            if pc.beats[b - 1]["bar"] in keep or pc.beats[a]["bar"] in keep:
                break
            if b < n and (pc.beats[b]["pos"] != pc.beats[a]["pos"]
                          or pc.beats[b]["meter"] != pc.beats[a]["meter"]):
                continue
            if b == n:
                continue
            n_bars = pc.beats[b]["bar"] - pc.beats[a]["bar"]
            if min_cut <= n_bars <= max_cut:
                segs[b].append(a)
    return segs


def plan_resize(pc, energy, target_beats, grid="bar", keep=None, min_cut=1,
                max_cut=8, splice_weight=1.0, features=None):
    """DP sobre tramos. Devuelve rangos de pulsos [a, b) en orden de salida."""
    n = len(pc.beats)
    F = features or beat_features(pc)
    keep = parse_keep(keep, len(pc.bars)) if not isinstance(keep, set) else keep
    delta = target_beats - n
    if delta == 0:
        return {"ranges": [(0, n)], "beats": n, "cuts": [], "cost": 0.0}
    shrink = delta < 0
    want = abs(delta)
    segs = _segments(pc, keep, grid, min_cut, max_cut)
    longest = max((b - a for b, al in segs.items() for a in al), default=0)
    if not longest:
        raise ValueError("no hay ningún tramo que se pueda cortar o repetir "
                         "(revisa --keep, --min-cut y --max-cut)")
    size = want + longest
    INF = float("inf")
    # best[i][flag, k]: coste mínimo tras consumir i pulsos cambiando k de ellos;
    # flag=1 si lo último fue un tramo (obliga a dejar algo entre operaciones)
    best = [np.full((2, size + 1), INF) for _ in range(n + 1)]
    back = [dict() for _ in range(n + 1)]
    best[0][0, 0] = 0.0
    prefix = np.concatenate([[0.0], np.cumsum(energy)])
    for i in range(1, n + 1):
        stacked = best[i - 1]                       # avanzar un pulso tal cual
        arg = np.argmin(stacked, axis=0)
        best[i][0] = stacked[arg, np.arange(size + 1)]
        for k in np.flatnonzero(np.isfinite(best[i][0])):
            back[i][(0, int(k))] = (i - 1, int(arg[k]), int(k))
        for a in segs.get(i, []):
            L = i - a
            if L > size:
                continue
            if shrink:
                cost = float(prefix[i] - prefix[a]) + splice_weight * splice_cost(F, a, i)
            else:   # repetir: se salta de i de vuelta a a
                cost = (splice_weight * splice_cost(F, i, a)
                        + 0.25 * float(np.mean(prefix[a + 1:i + 1] - prefix[a:i])) * L / 4)
            cost += 0.15                            # preferir pocas junturas
            src = best[a][0]                        # solo desde «no-tramo»
            cand = src[:size + 1 - L] + cost
            better = np.flatnonzero(cand < best[i][1, L:])
            for k in better:
                best[i][1, k + L] = cand[k]
                back[i][(1, int(k) + L)] = (a, 0, int(k))
    finite = [(abs(k - want), best[n][f, k], k, f)
              for f in (0, 1) for k in range(size + 1) if np.isfinite(best[n][f, k])]
    _, cost, k, flag = min(finite)
    ops, i = [], n
    while i > 0:
        j, pflag, pk = back[i][(int(flag), int(k))]
        if flag == 1:
            ops.append((j, i))
        i, flag, k = j, pflag, pk
    ops.reverse()
    ranges, cur, cuts = [], 0, []
    for a, b in ops:
        if shrink:
            ranges.append((cur, a))
            cur = b
            jump = splice_cost(F, a, b)
        else:
            ranges.append((cur, b))
            cur = a
            jump = splice_cost(F, b, a)
        cuts.append({"from_bar": pc.beats[a]["bar"] + 1,
                     "beat": pc.beats[a]["pos"] + 1,
                     "bars": pc.beats[b]["bar"] - pc.beats[a]["bar"],
                     "splice_cost": round(jump, 3),
                     "action": "quitar" if shrink else "repetir"})
    ranges.append((cur, n))
    ranges = [r for r in ranges if r[1] > r[0]]
    return {"ranges": ranges, "beats": sum(b - a for a, b in ranges),
            "cuts": cuts, "cost": float(cost)}


def plan_trim(pc, target_beats):
    """Línea base: conserva el principio y la coda (último compás)."""
    n = len(pc.beats)
    a, b = pc.bars[-1]
    tail = b - a
    if target_beats >= n:
        raise ValueError("--method trim solo sirve para acortar")
    heads = [first for first, _ in pc.bars[1:-1]] or [pc.bars[0][1]]
    head = min(heads, key=lambda h: abs(h + tail - target_beats))
    return {"ranges": [(0, head), (a, b)], "beats": head + tail, "cost": 0.0,
            "cuts": [{"from_bar": pc.beats[head]["bar"] + 1, "beat": 1,
                      "bars": len(pc.bars) - 1 - pc.beats[head]["bar"],
                      "action": "recortar"}]}


# ─────────────────────────────── Reescritura ────────────────────────────────

_GLOBAL = ("set_tempo", "time_signature", "key_signature")


def _state_key(m):
    if m.type in _GLOBAL:
        return (m.type,)
    if m.type in ("program_change", "pitchwheel", "aftertouch"):
        return (m.type, m.channel)
    if m.type == "control_change":
        return (m.type, m.channel, m.control)
    return None


def render(pc, ranges, out_path):
    """Escribe los rangos de pulsos [a, b) en orden, preservando las pistas."""
    spans = []
    for a, b in ranges:                                    # fundir contiguos
        s, e = pc.beats[a]["start"], pc.beats[b - 1]["end"]
        if spans and spans[-1][1] == s:
            spans[-1] = (spans[-1][0], e)
        else:
            spans.append((s, e))
    out = mido.MidiFile(ticks_per_beat=pc.tpb, type=pc.type)
    for tr in pc.tracks:
        items, offset, state = [], 0, {}                   # (tick, orden, msg)
        stateful = [(t, m) for t, m in tr["events"] if _state_key(m)]
        for idx, (s, e) in enumerate(spans):
            at_s = {}
            for t, m in stateful:
                if t <= s:
                    at_s[_state_key(m)] = m
            # restituir el estado en la juntura
            for key, m in at_s.items():
                if key not in state or state[key] != m:
                    items.append((offset, 1, m))
                    state[key] = m
            for key, m in list(state.items()):             # lo que aún no existía
                if key not in at_s and key[0] in ("control_change", "pitchwheel"):
                    if m.type == "pitchwheel":
                        neutral = m.copy(pitch=0)
                    elif m.control in (64, 66, 67, 1):
                        neutral = m.copy(value=0)
                    else:
                        continue
                    items.append((offset, 1, neutral))
                    state[key] = neutral
            for t, m in tr["events"]:
                key = _state_key(m)
                if s < t < e or (t == s and not key):
                    items.append((offset + t - s, 1, m))
                    if key:
                        state[key] = m
            for ns, ne, ch, p, v in tr["notes"]:
                a, b = max(ns, s), min(ne, e)
                if a >= b:
                    continue
                if ns < s and b - a < pc.tpb // 8:         # cola residual
                    continue
                on = mido.Message("note_on", channel=ch, note=p, velocity=v)
                off = mido.Message("note_off", channel=ch, note=p, velocity=0)
                items.append((offset + a - s, 2, on))
                items.append((offset + b - s, 0, off))
            offset += e - s
        track, prev = mido.MidiTrack(), 0
        for t, _, m in sorted(items, key=lambda x: (x[0], x[1])):
            track.append(m.copy(time=t - prev))
            prev = t
        track.append(mido.MetaMessage("end_of_track", time=max(0, offset - prev)))
        out.tracks.append(track)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    out.save(str(out_path))


# ─────────────────────────────── Subcomandos ────────────────────────────────

def _spark(values):
    blocks = "▁▂▃▄▅▆▇█"
    return "".join(blocks[min(7, int(v * 8))] for v in _scale01(np.array(values)))


def cmd_analyze(a):
    pc = load_piece(a.midi)
    em = energy_map(pc, a.weights)
    bars = [{"bar": i + 1, "energy": round(float(np.mean(em["energy"][s:e])), 3),
             **{k: round(float(np.mean(v[s:e])), 3) for k, v in em["parts"].items()}}
            for i, (s, e) in enumerate(pc.bars)]
    print(f"  {len(pc.bars)} compases · {len(pc.beats)} pulsos\n")
    print(f"  energía {_spark([b['energy'] for b in bars])}\n")
    print("  comp  energía  sorpresa  novedad  cadencia  clímax")
    for b in bars:
        print(f"  {b['bar']:4d}  {b['energy']:7.2f}  {b['surprise']:8.2f}  "
              f"{b['novelty']:7.2f}  {b['cadence']:8.2f}  {b['climax']:6.2f}")
    if a.output:
        Path(a.output).write_text(json.dumps({"file": a.midi, "bars": bars}, indent=2))
        print(f"\n  JSON → {a.output}")
    return 0


def _target_beats(pc, a):
    given = [x for x in (a.ratio, a.bars, a.seconds) if x is not None]
    if len(given) != 1:
        raise ValueError("indica exactamente uno de --ratio, --bars o --seconds")
    n_bars = len(pc.bars)
    if given[0] <= 0:
        raise ValueError("el objetivo debe ser positivo")
    if a.ratio is not None:
        bars = a.ratio * n_bars
    elif a.bars is not None:
        bars = a.bars
    else:
        total = ticks_to_seconds(pc, 0, pc.beats[-1]["end"])
        bars = a.seconds / total * n_bars
    return int(round(bars * len(pc.beats) / n_bars))


def cmd_resize(a):
    if not 1 <= a.min_cut <= a.max_cut:
        raise ValueError("se requiere 1 ≤ --min-cut ≤ --max-cut")
    pc = load_piece(a.midi)
    target = _target_beats(pc, a)
    out = a.output or str(Path(a.midi).with_name(Path(a.midi).stem + f".{a.method}.mid"))
    if Path(out).resolve() == Path(a.midi).resolve():
        raise ValueError("la salida no puede pisar el original")
    if a.method == "trim":
        plan = plan_trim(pc, target)
    else:
        em = energy_map(pc, a.weights)
        plan = plan_resize(pc, em["energy"], target, a.grid, a.keep, a.min_cut,
                           a.max_cut, a.splice_weight, em["features"])
    render(pc, plan["ranges"], out)
    bars_out = plan["beats"] * len(pc.bars) / len(pc.beats)
    secs = sum(ticks_to_seconds(pc, pc.beats[s]["start"], pc.beats[e - 1]["end"])
               for s, e in plan["ranges"])
    print(f"  {len(pc.bars)} → {bars_out:.1f} compases  "
          f"(objetivo {target * len(pc.bars) / len(pc.beats):.1f}) · {secs:.0f} s")
    for c in plan["cuts"]:
        extra = f"  juntura {c['splice_cost']:.2f}" if "splice_cost" in c else ""
        print(f"  · {c['action']:8s} {c['bars']} comp. desde el {c['from_bar']}"
              f" (pulso {c['beat']}){extra}")
    if abs(plan["beats"] - target) > pc.beats[0]["meter"][0]:
        print(f"  {_c('YEL')}AVISO: no se alcanza el objetivo con estas restricciones"
              f"{_c('R')}")
    print(f"\n  MIDI → {out}")
    if a.plan:
        data = {"source": a.midi, "output": out, "cuts": plan["cuts"],
                "ranges_beats": plan["ranges"]}
        Path(a.plan).write_text(json.dumps(data, indent=2))
        print(f"  plan → {a.plan}")
    return 0


def cmd_selftest(a):
    """Forma A A B A' con el segundo A redundante: debe ser lo primero en caer."""
    tpb = 480
    A = [60, 62, 64, 65, 67, 65, 64, 62]
    B = [69, 72, 71, 68, 74, 70, 66, 73]
    form = [A, A, A, A, B, B, A, A]
    mid = mido.MidiFile(ticks_per_beat=tpb)
    track = mido.MidiTrack()
    mid.tracks.append(track)
    for section in form:
        for p in section:
            track.append(mido.Message("note_on", note=p, velocity=80, time=0))
            track.append(mido.Message("note_off", note=p, velocity=0, time=tpb))
    ok = True
    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d) / "a.mid", Path(d) / "b.mid"
        mid.save(src)
        pc = load_piece(src)
        em = energy_map(pc)
        checks = [("rejilla", len(pc.bars) == 16 and len(pc.beats) == 64),
                  ("2ª exposición más barata que la 1ª",
                   em["energy"][8:32].mean() < em["energy"][0:8].mean())]
        for grid in ("bar", "beat"):
            for target in (48, 80):
                plan = plan_resize(pc, em["energy"], target, grid=grid)
                render(pc, plan["ranges"], dst)
                got = load_piece(dst)
                checks.append((f"{grid} → {target} pulsos", len(got.beats) == target))
        short = plan_resize(pc, em["energy"], 48)
        kept = {i for s, e in short["ranges"] for i in range(s, e)}
        checks.append(("conserva el contraste B", set(range(32, 48)) <= kept))
        prot = plan_resize(pc, em["energy"], 48, keep="1-4")
        checks.append(("--keep respetado", prot["ranges"][0][1] >= 16))
        render(pc, [(0, len(pc.beats))], dst)
        checks.append(("identidad", load_piece(dst).tracks[0]["notes"]
                       == pc.tracks[0]["notes"]))
    for name, passed in checks:
        ok &= bool(passed)
        print(f"  {'✓' if passed else '✗'} {name}")
    return 0 if ok else 1


def build_parser():
    ap = argparse.ArgumentParser(description="Seam carving musical")
    ap.add_argument("--no-color", action="store_true")
    sp = ap.add_subparsers(dest="cmd")

    p = sp.add_parser("analyze", help="mapa de energía")
    p.add_argument("midi")
    p.add_argument("--weights", default=DEFAULT_WEIGHTS)
    p.add_argument("--output")
    p.set_defaults(fn=cmd_analyze)

    p = sp.add_parser("resize", help="acortar o alargar")
    p.add_argument("midi")
    p.add_argument("--ratio", type=float)
    p.add_argument("--bars", type=int)
    p.add_argument("--seconds", type=float)
    p.add_argument("--output", "-o")
    p.add_argument("--method", choices=["seam", "trim"], default="seam")
    p.add_argument("--grid", choices=["bar", "beat"], default="bar")
    p.add_argument("--keep")
    p.add_argument("--min-cut", type=int, default=1)
    p.add_argument("--max-cut", type=int, default=8)
    p.add_argument("--weights", default=DEFAULT_WEIGHTS)
    p.add_argument("--splice-weight", type=float, default=1.0)
    p.add_argument("--plan")
    p.set_defaults(fn=cmd_resize)

    p = sp.add_parser("selftest", help="comprobaciones sintéticas")
    p.set_defaults(fn=cmd_selftest)
    for sub in sp.choices.values():
        sub.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS)
    return ap


def main(argv=None):
    global _USE_COLOR
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.no_color:
        _USE_COLOR = False
    if not getattr(a, "fn", None):
        ap.print_help()
        return 1
    print(f"\n{'═' * 78}\n  {_c('B')}SEAM RESIZER v{VERSION}  ·  {a.cmd}{_c('R')}\n{'═' * 78}")
    try:
        return a.fn(a)
    except (ValueError, OSError, KeyError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
