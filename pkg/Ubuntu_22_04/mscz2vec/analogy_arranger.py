#!/usr/bin/env python3
"""
analogy_arranger.py — Analogy Arranger: arreglar por ejemplo, A : A′ :: B : B′
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
«Image analogies» (Hertzmann et al., 2001): dado un par (imagen, imagen
filtrada), se aplica «el mismo filtro» a otra imagen sin saber cuál era. Aquí
el par es un boceto A y su arreglo A′ (tu orquestación, tu acompañamiento, tu
versión para otro conjunto) y B es un boceto nuevo. El programa devuelve B′.
No entrena redes: aprende de UN ejemplo.

TÉCNICA:
  [1] A, A′ y B se cortan en segmentos de 1 compás (o --unit beat). En cada
      segmento se extraen melodía (línea superior), bajo (línea inferior) y
      acorde (plantillas M, m, dim, aum, 7, maj7, m7, sus4).
  [2] Cada pista de A′ se clasifica respecto a A:
        sigue-melodía   dobla la melodía (se guarda el desplazamiento)
        sigue-bajo      dobla el bajo
        figuración      material propio: cada nota se guarda como «grado del
                        acorde + octava respecto al bajo» con su ritmo
        percusión       (canal 10) se copia tal cual
  [3] Para cada segmento de B se busca el segmento de A más parecido (ritmo
      y contorno de la melodía, ritmo del bajo, color del acorde, densidad,
      dinámica y posición en la obra). Una programación dinámica (Viterbi)
      premia encadenar segmentos consecutivos de A (--coherence).
  [4] Transferencia: las pistas que siguen melodía o bajo toman las NOTAS de
      B con la octava aprendida; las de figuración toman el RITMO de A′ y lo
      rellenan con el acorde de B. La dinámica se traslada como diferencia
      respecto a la del boceto, y cada pista se pliega a su registro en A′.
  [5] Se conservan nombres, canales, programas y CC de A′; tempo, compás y
      armadura son los de B.

HONESTIDAD (leer antes de confiar):
  · A y A′ deben tener la MISMA forma, compás a compás. Si A′ tiene una
    introducción que A no tiene, recórtala antes.
  · No sabe nada de conducción de voces ni de armonía funcional: puede
    producir paralelas o saltos. Pásalo por tus auditores.
  · Las notas de paso y apoyaturas de A′ se aproximan a la escala del acorde.
  · Un solo ejemplo da un solo «estilo»: B muy distinto de A (otro compás,
    otro carácter) dará resultados pobres. «check» mide cuánto generaliza.

COMO MÓDULO:
  from analogy_arranger import load_score, learn, apply_recipe
  recipe = learn(load_score("A.mid"), load_score("A_arreglo.mid"))
  apply_recipe(recipe, load_score("B.mid"), "B_arreglo.mid")

DEPENDENCIAS: mido · numpy

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  run        A A′ B → B′ (todo en un paso)
  learn      A A′ → receta JSON reutilizable
  apply      receta B → B′
  inspect    A A′ → qué papel se ha asignado a cada pista
  check      A A′ → prueba a ciegas: aprende de unos compases y predice otros
  selftest   comprobaciones sintéticas

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  run      a a2 b [--output F] [--unit bar|beat] [--coherence X]
           [--tracks "1,3"] [--report F]
  learn    a a2 [--output F] [--unit bar|beat]
  apply    recipe b [--output F] [--coherence X] [--tracks "1,3"]
           [--report F]
  inspect  a a2 [--unit bar|beat]
  check    a a2 [--unit bar|beat] [--coherence X] [--fold N]
  selftest
  (global) --no-color

  --unit        Tamaño del segmento que se copia (defecto bar)
  --coherence   0 = cada segmento por separado; valores altos encadenan
                tramos consecutivos de A (defecto 0.3)
  --tracks      Solo estas pistas de A′ (números según «inspect»)
  --report      JSON con el segmento de A usado para cada segmento de B
  --fold        «check» deja fuera 1 de cada N compases (defecto 4)

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[run]
a           file  io=in ext=mid required
a2          file  io=in ext=mid required
b           file  io=in ext=mid required
--output    file  io=out ext=mid alias=-o
--unit      enum  values=bar|beat default=bar
--coherence float default=0.3 min=0
--tracks    str
--report    file  io=out ext=json
[learn]
a           file  io=in ext=mid required
a2          file  io=in ext=mid required
--output    file  io=out ext=json default=analogy.recipe.json alias=-o
--unit      enum  values=bar|beat default=bar
[apply]
recipe      file  io=in ext=json required
b           file  io=in ext=mid required
--output    file  io=out ext=mid alias=-o
--coherence float default=0.3 min=0
--tracks    str
--report    file  io=out ext=json
[inspect]
a           file  io=in ext=mid required
a2          file  io=in ext=mid required
--unit      enum  values=bar|beat default=bar
[check]
a           file  io=in ext=mid required
a2          file  io=in ext=mid required
--unit      enum  values=bar|beat default=bar
--coherence float default=0.3 min=0
--fold      int   default=4 min=2
[selftest]
[*]
--no-color  bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python analogy_arranger.py inspect boceto.mid orquesta.mid
  python analogy_arranger.py run boceto.mid orquesta.mid nuevo.mid -o nuevo_orq.mid
  python analogy_arranger.py learn boceto.mid orquesta.mid -o mi_estilo.json
  python analogy_arranger.py apply mi_estilo.json nuevo.mid --coherence 0.6
  python analogy_arranger.py check boceto.mid orquesta.mid
  python analogy_arranger.py selftest
"""

import argparse
import json
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

try:
    import mido
    import numpy as np
except ImportError:
    print("ERROR: pip install mido numpy")
    sys.exit(1)

VERSION = "1.0"
DRUMS = 9
CHORDS = {"": (0, 4, 7), "m": (0, 3, 7), "dim": (0, 3, 6), "aug": (0, 4, 8),
          "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10),
          "sus4": (0, 5, 7)}
_C = {"R": "\033[0m", "B": "\033[1m"}
_USE_COLOR = sys.stdout.isatty()


def _c(k):
    return _C[k] if _USE_COLOR else ""


# ─────────────────────────────── E/S MIDI ───────────────────────────────────

def load_score(path):
    """Notas en NEGRAS (independiente de la resolución), pistas y compases."""
    mid = mido.MidiFile(str(path))
    if mid.type == 2:
        raise ValueError("MIDI tipo 2 no soportado")
    tpb = mid.ticks_per_beat
    tracks, meta, sigs = [], [], {0.0: (4, 4)}
    for index, track in enumerate(mid.tracks):
        t, name = 0, f"pista {index}"
        opened = defaultdict(list)
        parts = defaultdict(lambda: {"notes": [], "cc": [], "program": 0})
        for msg in track:
            t += msg.time
            q = t / tpb
            if msg.type == "track_name":
                name = msg.name
            elif msg.type in ("set_tempo", "time_signature", "key_signature"):
                meta.append((q, msg.dict()))
                if msg.type == "time_signature":
                    sigs[q] = (msg.numerator, msg.denominator)
            elif msg.type == "program_change":
                parts[msg.channel]["program"] = msg.program
            elif msg.type == "control_change":
                parts[msg.channel]["cc"].append((q, msg.control, msg.value))
            elif msg.type == "note_on" and msg.velocity > 0:
                opened[(msg.channel, msg.note)].append((q, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                stack = opened.get((msg.channel, msg.note))
                if stack:
                    s, v = stack.pop(0)
                    if q > s:
                        parts[msg.channel]["notes"].append((s, q - s, msg.note, v))
        for (ch, pitch), stack in opened.items():
            parts[ch]["notes"] += [(s, max(t / tpb - s, 0.25), pitch, v)
                                   for s, v in stack]
        for ch in sorted(parts):
            if parts[ch]["notes"]:
                parts[ch]["notes"].sort()
                tracks.append({"name": name, "channel": ch, **parts[ch]})
    if not tracks:
        raise ValueError(f"{path}: no contiene notas")
    end = max(n[0] + n[1] for tr in tracks for n in tr["notes"])
    return {"path": str(path), "tracks": tracks, "meta": sorted(meta, key=lambda m: m[0]),
            "sigs": sorted(sigs.items()), "end": end}


def segments_of(score, unit):
    """[(inicio, duración)] en negras, por compás o por pulso."""
    out, t = [], 0.0
    sigs = score["sigs"]
    while t < score["end"] - 1e-6:
        num, den = [s for q, s in sigs if q <= t + 1e-6][-1]
        length = 4.0 / den if unit == "beat" else num * 4.0 / den
        out.append((t, length))
        t += length
    return out


# ─────────────────────────────── Análisis ───────────────────────────────────

def _skyline(notes, highest=True):
    """Línea superior (o inferior) monofónica: lista de (ini, dur, altura, vel)."""
    pick = max if highest else min
    by_onset = defaultdict(list)
    for n in notes:
        by_onset[round(n[0] * 24) / 24].append(n)
    line = []
    for onset in sorted(by_onset):
        n = pick(by_onset[onset], key=lambda x: x[2])
        if line:
            s, d, p, v = line[-1]
            inside = onset < s + d - 0.05
            if inside and (p > n[2] if highest else p < n[2]):
                continue                        # tapada por una voz sostenida
            if inside:
                line[-1] = (s, onset - s, p, v)
        line.append((onset, n[1], n[2], n[3]))
    return line


def _detect_chord(notes, start, length, previous):
    weight = np.zeros(12)
    lowest = None
    for s, d, p, _ in notes:
        ov = min(s + d, start + length) - max(s, start)
        if ov > 0:
            weight[p % 12] += ov * (1.5 if abs(s - start) < 0.05 else 1.0)
            if lowest is None or p < lowest:
                lowest = p
    if not weight.any():
        return previous
    best, best_score = previous, -1e9
    for root in range(12):
        for quality, steps in CHORDS.items():
            tones = [(root + s) % 12 for s in steps]
            score = (weight[tones].sum() - 0.6 * (weight.sum() - weight[tones].sum())
                     - 0.08 * weight.sum() * (len(steps) - 3)
                     + 0.25 * weight[root] + (0.2 * weight.sum() if lowest % 12 == root else 0))
            if quality in ("sus4", "aug", "dim"):
                score -= 0.05 * weight.sum()
            if score > best_score:
                best, best_score = (root, quality), score
    return best


def analyze_sketch(score, unit):
    """Descripción de un boceto: melodía, bajo, acordes y rasgos por segmento."""
    notes = sorted(n for tr in score["tracks"] if tr["channel"] != DRUMS
                   for n in tr["notes"])
    if not notes:
        raise ValueError(f"{score['path']}: solo tiene percusión")
    melody = _skyline(notes, True)
    median = float(np.median([n[2] for n in notes]))
    bass = _skyline([n for n in notes if n[2] <= median] or notes, False)
    mean_vel = float(np.mean([n[3] for n in notes]))
    segs, chord = [], (notes[0][2] % 12, "")
    spans = segments_of(score, unit)
    for index, (start, length) in enumerate(spans):
        chord = _detect_chord(notes, start, length, chord)
        inside = [n for n in notes if start - 0.02 <= n[0] < start + length - 0.02]
        mel = [n for n in melody if start - 0.02 <= n[0] < start + length - 0.02]
        low = [n for n in bass if start - 0.02 <= n[0] < start + length - 0.02]
        rhythm, bass_rhythm, contour = np.zeros(16), np.zeros(16), np.zeros(8)
        for line, grid in ((mel, rhythm), (low, bass_rhythm)):
            for n in line:
                grid[min(15, max(0, int(16 * (n[0] - start) / length + 0.25)))] = 1
        if mel:
            for k in range(8):
                t = start + length * (k + 0.5) / 8
                current = [n for n in mel if n[0] <= t] or mel[:1]
                contour[k] = current[-1][2]
            contour = np.clip((contour - contour.mean()) / 12, -1, 1)
        third = 1.0 if 4 in CHORDS[chord[1]] else 0.0
        feats = np.concatenate([
            rhythm * 0.35, contour * 0.6, bass_rhythm * 0.25,
            [third * 0.5, len(inside) / length / 6,
             np.mean([n[3] for n in inside]) / 127 if inside else 0.0,
             0.5 * index / max(1, len(spans) - 1),
             1.0 if not inside else 0.0]])
        vel = float(np.mean([n[3] for n in inside])) if inside else mean_vel
        segs.append({"start": start, "len": length, "chord": chord,
                     "vel": vel, "feats": feats.round(4).tolist()})
    return {"segments": segs, "melody": melody, "bass": bass}


def _at(line, t):
    """Nota de una línea que suena en t (o la última atacada)."""
    current = None
    for n in line:
        if n[0] > t + 0.02:
            break
        current = n
    return current or (line[0] if line else None)


def _classify(track, sketch):
    """Papel de una pista de A′ y su desplazamiento de octava respecto a A."""
    if track["channel"] == DRUMS:
        return "percusion", 0, 1.0
    best = ("figuracion", 0, 0.0)
    for role, line in (("melodia", sketch["melody"]), ("bajo", sketch["bass"])):
        offsets = []
        for s, _, p, _ in track["notes"]:
            hit = [n for n in line if abs(n[0] - s) < 0.07 and (p - n[2]) % 12 == 0]
            if hit:
                offsets.append(p - hit[0][2])
        share = len(offsets) / len(track["notes"])
        if share < 0.7:
            continue
        values, counts = np.unique(offsets, return_counts=True)
        offset = int(values[counts.argmax()])
        # a igualdad de coincidencias gana la línea más cercana en registro
        if (round(share, 1), -abs(offset)) > (round(best[2], 1), -abs(best[1])):
            best = (role, offset, share)
    return best


def _encode(note, seg, bass_line):
    """Nota de figuración → (posición, duración, grado, octava, semitono)."""
    s, d, p, v = note
    root, quality = seg["chord"]
    tones = CHORDS[quality]
    anchor_note = _at(bass_line, seg["start"])
    anchor = (anchor_note[2] if anchor_note else 48)
    anchor = anchor - ((anchor - root) % 12)            # fundamental bajo el bajo
    rel = p - anchor
    octave, pc = divmod(rel, 12)
    degree = min(range(len(tones)), key=lambda i: (abs(tones[i] - pc), i))
    return [round((s - seg["start"]) / seg["len"], 5), round(d / seg["len"], 5),
            degree, int(octave), int(pc - tones[degree]),
            int(round(v - seg["vel"]))]


def learn(a, a2, unit="bar"):
    """Receta: rasgos de A + lo que hace cada pista de A′ en cada segmento."""
    sketch = analyze_sketch(a, unit)
    segs = sketch["segments"]
    total_a, total_a2 = len(segs), len(segments_of(a2, unit))
    if abs(total_a - total_a2) > max(1, 0.1 * total_a):
        raise ValueError(f"A tiene {total_a} segmentos y A′ {total_a2}: "
                         "deben tener la misma forma")
    tracks = []
    for tr in a2["tracks"]:
        role, offset, share = _classify(tr, sketch)
        cells, ccs = [], []
        for seg in segs:
            start, end = seg["start"], seg["start"] + seg["len"]
            inside = [n for n in tr["notes"] if start - 0.02 <= n[0] < end - 0.02]
            if role == "figuracion":
                cells.append([_encode(n, seg, sketch["bass"]) for n in inside])
            elif role == "percusion":
                cells.append([[(n[0] - start) / seg["len"], n[1] / seg["len"], n[2],
                               int(round(n[3] - seg["vel"]))] for n in inside])
            else:   # sigue una línea: basta saber si toca, cómo de largo y fuerte
                line = sketch["melody" if role == "melodia" else "bass"]
                ref = [n for n in line if start - 0.02 <= n[0] < end - 0.02]
                if not inside or not ref:
                    cells.append(None)
                else:
                    cells.append([float(np.clip(np.median([n[1] for n in inside])
                                                / np.median([n[1] for n in ref]), 0.1, 2)),
                                  int(round(np.mean([n[3] for n in inside]) - seg["vel"]))])
            ccs.append([[(q - start) / seg["len"], c, v] for q, c, v in tr["cc"]
                        if start <= q < end])
        pitches = [n[2] for n in tr["notes"]]
        tracks.append({"name": tr["name"], "channel": tr["channel"],
                       "program": tr["program"], "role": role, "offset": offset,
                       "share": round(share, 3), "range": [min(pitches), max(pitches)],
                       "cells": cells, "cc": ccs})
    return {"version": VERSION, "unit": unit, "source": a["path"],
            "arrangement": a2["path"], "segments": segs, "tracks": tracks}


# ─────────────────────────────── Aplicación ─────────────────────────────────

def match_segments(a_segs, b_segs, coherence=0.3, allowed=None):
    """Viterbi: para cada segmento de B, el índice del segmento de A."""
    idx = list(range(len(a_segs))) if allowed is None else list(allowed)
    A = np.array([a_segs[i]["feats"] for i in idx])
    B = np.array([s["feats"] for s in b_segs])
    dist = np.linalg.norm(B[:, None, :] - A[None, :, :], axis=2)
    for j, seg in enumerate(b_segs):                  # un compás 3/4 no vale en 4/4
        dist[j] += [2.0 * abs(a_segs[i]["len"] - seg["len"]) for i in idx]
    positions = np.array(idx)
    follows = positions[None, :] == positions[:, None] + 1   # [anterior, actual]
    trans = np.where(follows, 0.0, coherence)
    cost, back = dist[0].copy(), []
    for j in range(1, len(b_segs)):
        total = cost[:, None] + trans
        back.append(total.argmin(axis=0))
        cost = total.min(axis=0) + dist[j]
    path = [int(cost.argmin())]
    for pointers in reversed(back):
        path.append(int(pointers[path[-1]]))
    return [idx[k] for k in reversed(path)]


def _fold(pitch, lo, hi):
    while pitch < lo and pitch + 12 <= 127:
        pitch += 12
    while pitch > hi and pitch - 12 >= 0:
        pitch -= 12
    return max(0, min(127, pitch))


def transfer(recipe, b_score, coherence=0.3, allowed=None, only=None):
    sketch = analyze_sketch(b_score, recipe["unit"])
    segs = sketch["segments"]
    path = match_segments(recipe["segments"], segs, coherence, allowed)
    out = []
    for number, tr in enumerate(recipe["tracks"], 1):
        if only and number not in only:
            continue
        notes, cc = [], []
        lo, hi = tr["range"]
        for seg, i in zip(segs, path):
            start, length, cell = seg["start"], seg["len"], tr["cells"][i]
            cc += [(start + f * length, c, v) for f, c, v in tr["cc"][i]]
            if not cell:
                continue
            vel = lambda delta: int(max(1, min(127, seg["vel"] + delta)))
            if tr["role"] == "percusion":
                notes += [(start + o * length, d * length, p, vel(dv))
                          for o, d, p, dv in cell]
            elif tr["role"] == "figuracion":
                root, quality = seg["chord"]
                tones = CHORDS[quality]
                low = _at(sketch["bass"], start)
                anchor = low[2] if low else 48
                anchor -= (anchor - root) % 12
                for o, d, degree, octave, chroma, dv in cell:
                    pitch = anchor + 12 * octave + tones[degree % len(tones)] + chroma
                    notes.append((start + o * length, d * length,
                                  _fold(pitch, lo, hi), vel(dv)))
            else:
                line = sketch["melody" if tr["role"] == "melodia" else "bass"]
                ratio, dv = cell
                for s, d, p, _ in line:
                    if start - 0.02 <= s < start + length - 0.02:
                        notes.append((s, d * ratio, _fold(p + tr["offset"], lo, hi),
                                      vel(dv)))
        out.append({**{k: tr[k] for k in ("name", "channel", "program", "role")},
                    "notes": sorted(notes), "cc": sorted(cc)})
    return out, path


def write_score(tracks, meta, out_path, tpb=480):
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb)

    def add(items):
        track, prev = mido.MidiTrack(), 0
        for t, _, m in sorted(items, key=lambda x: (x[0], x[1])):
            track.append(m.copy(time=t - prev))
            prev = t
        mid.tracks.append(track)

    add([(round(q * tpb), 1, mido.MetaMessage(**{**d, "time": 0})) for q, d in meta])
    for tr in tracks:
        ch = tr["channel"]
        items = [(0, -2, mido.MetaMessage("track_name", name=tr["name"])),
                 (0, -1, mido.Message("program_change", channel=ch,
                                      program=tr["program"]))]
        items += [(round(q * tpb), 1, mido.Message("control_change", channel=ch,
                                                   control=c, value=v))
                  for q, c, v in tr["cc"]]
        by_pitch = defaultdict(list)
        for s, d, p, v in tr["notes"]:
            by_pitch[p].append([round(s * tpb), round((s + d) * tpb), v])
        for p, group in by_pitch.items():             # sin solapes de una altura
            group.sort()
            for i, (s, e, v) in enumerate(group):
                if i + 1 < len(group):
                    e = min(e, group[i + 1][0])
                if e > s:
                    items.append((s, 2, mido.Message("note_on", channel=ch, note=p,
                                                     velocity=v)))
                    items.append((e, 0, mido.Message("note_off", channel=ch, note=p,
                                                     velocity=0)))
        add(items)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(out_path))


def apply_recipe(recipe, b_score, out_path, coherence=0.3, only=None):
    tracks, path = transfer(recipe, b_score, coherence, only=only)
    if not any(t["notes"] for t in tracks):
        raise ValueError("el resultado no tiene notas (revisa --tracks)")
    write_score(tracks, b_score["meta"], out_path)
    return tracks, path


# ─────────────────────────────── Evaluación ─────────────────────────────────

def note_f1(predicted, truth):
    """F1 de (ataque, clase de altura) con rejilla de 1/12 de negra."""
    key = lambda notes: {(round(n[0] * 12), n[2] % 12) for n in notes}
    p, t = key(predicted), key(truth)
    if not p and not t:
        return None
    return 2 * len(p & t) / (len(p) + len(t))


def cross_check(a, a2, unit="bar", coherence=0.3, fold=4):
    """Deja fuera compases, los predice y compara con lo que hay en A′."""
    recipe = learn(a, a2, unit)
    segs = recipe["segments"]
    per_bar = max(1, round(len(segs) / len(segments_of(a, "bar"))))
    group = [i // per_bar for i in range(len(segs))]
    hits = [[0, 0, 0] for _ in recipe["tracks"]]          # comunes, pred, real
    base = [[0, 0, 0] for _ in recipe["tracks"]]
    rng = np.random.default_rng(0)
    for k in range(fold):
        test = [i for i in range(len(segs)) if group[i] % fold == k]
        train = [i for i in range(len(segs)) if group[i] % fold != k]
        if not test or not train:
            continue
        predicted, _ = transfer(recipe, a, coherence, allowed=train)
        # línea base: misma transferencia eligiendo el segmento al azar
        shuffled = dict(recipe)
        choice = rng.choice(train, size=len(segs))
        shuffled["tracks"] = [{**t, "cells": [t["cells"][i] for i in choice],
                               "cc": [[]] * len(segs)} for t in recipe["tracks"]]
        shuffled["segments"] = [dict(s) for s in segs]
        random_tracks, _ = transfer(shuffled, a, 0.0)
        for n, truth in enumerate(a2["tracks"]):
            for table, tracks in ((hits, predicted), (base, random_tracks)):
                for i in test:
                    s, e = segs[i]["start"], segs[i]["start"] + segs[i]["len"]
                    cut = lambda ns: {(round(x[0] * 12), x[2] % 12) for x in ns
                                      if s - 0.02 <= x[0] < e - 0.02}
                    p, t = cut(tracks[n]["notes"]), cut(truth["notes"])
                    table[n][0] += len(p & t)
                    table[n][1] += len(p)
                    table[n][2] += len(t)
    f1 = lambda h: 2 * h[0] / (h[1] + h[2]) if h[1] + h[2] else 0.0
    return [{"name": t["name"], "role": t["role"], "f1": f1(h), "random": f1(r)}
            for t, h, r in zip(recipe["tracks"], hits, base)], recipe


# ─────────────────────────────── Subcomandos ────────────────────────────────

def _print_tracks(recipe):
    print(f"  {len(recipe['segments'])} segmentos ({recipe['unit']})\n")
    for i, t in enumerate(recipe["tracks"], 1):
        extra = f" {t['offset']:+d} semitonos" if t["role"] in ("melodia", "bajo") else ""
        print(f"  {i:2d}  {t['name'][:24]:24s} prog {t['program']:3d}  "
              f"{t['role']}{extra}")


def _only(text):
    return {int(x) for x in text.split(",")} if text else None


def _finish(recipe, a):
    b = load_score(a.b)
    out = a.output or str(Path(a.b).with_name(Path(a.b).stem + ".analogy.mid"))
    protected = [a.b] + [getattr(a, k) for k in ("a", "a2", "recipe") if hasattr(a, k)]
    if Path(out).resolve() in {Path(p).resolve() for p in protected}:
        raise ValueError("la salida no puede pisar una entrada")
    tracks, path = apply_recipe(recipe, b, out, a.coherence, _only(a.tracks))
    for t in tracks:
        print(f"  {t['name'][:24]:24s} {t['role']:11s} {len(t['notes']):5d} notas")
    print(f"\n  segmentos de A usados: {len(set(path))} de {len(recipe['segments'])}")
    print(f"  MIDI → {out}")
    if a.report:
        Path(a.report).write_text(json.dumps(
            {"output": out, "unit": recipe["unit"],
             "match": [{"b": j + 1, "a": i + 1} for j, i in enumerate(path)]}, indent=2))
        print(f"  informe → {a.report}")
    return 0


def cmd_run(a):
    return _finish(learn(load_score(a.a), load_score(a.a2), a.unit), a)


def cmd_learn(a):
    if Path(a.output).resolve() in {Path(a.a).resolve(), Path(a.a2).resolve()}:
        raise ValueError("la salida no puede pisar una entrada")
    recipe = learn(load_score(a.a), load_score(a.a2), a.unit)
    Path(a.output).write_text(json.dumps(recipe))
    _print_tracks(recipe)
    print(f"\n  receta → {a.output}")
    return 0


def cmd_apply(a):
    recipe = json.loads(Path(a.recipe).read_text())
    if recipe.get("version") != VERSION:
        raise ValueError("receta de otra versión: vuelve a ejecutar «learn»")
    return _finish(recipe, a)


def cmd_inspect(a):
    _print_tracks(learn(load_score(a.a), load_score(a.a2), a.unit))
    return 0


def cmd_check(a):
    rows, _ = cross_check(load_score(a.a), load_score(a.a2), a.unit,
                          a.coherence, a.fold)
    print("  F1 de notas (ataque + clase de altura) en compases no vistos\n")
    print(f"  {'pista':24s} {'papel':11s} {'F1':>5s}  {'azar':>5s}")
    for r in rows:
        print(f"  {r['name'][:24]:24s} {r['role']:11s} {r['f1']:5.2f}  {r['random']:5.2f}")
    print("\n  Si F1 no supera al azar, elegir segmento no aporta en esa pista.")
    return 0


def cmd_selftest(a):
    """A = melodía+bajo; A′ = melodía 8ª alta, bajo 8ª baja y arpegio."""
    def build(roots, qualities):
        melody, bass, arp = [], [], []
        for bar, (root, q) in enumerate(zip(roots, qualities)):
            t, tones = bar * 4.0, CHORDS[q]
            for k, deg in enumerate((0, 1, 2, 1)):
                melody.append((t + k, 1.0, 72 + root + tones[deg], 80))
            bass.append((t, 4.0, 36 + root, 70))
            for k in range(8):
                arp.append((t + k / 2, 0.5, 48 + root + tones[k % 3], 60))
        return melody, bass, arp

    def score(named):
        tracks = [{"name": n, "channel": i, "program": 0, "cc": [], "notes": sorted(x)}
                  for i, (n, x) in enumerate(named)]
        return {"path": "mem", "tracks": tracks, "meta": [], "sigs": [(0.0, (4, 4))],
                "end": max(n[0] + n[1] for t in tracks for n in t["notes"])}

    mel, bass, arp = build([0, 5, 7, 0, 2, 7, 5, 0], ["", "", "", "", "m", "", "", ""])
    up = lambda notes, k: [(s, d, p + k, v) for s, d, p, v in notes]
    A = score([("m", mel), ("b", bass)])
    A2 = score([("flauta", up(mel, 12)), ("contrabajo", up(bass, -12)), ("arpa", arp)])
    mel_b, bass_b, arp_b = build([3, 8, 10, 3], ["", "", "", ""])
    B = score([("m", mel_b), ("b", bass_b)])
    recipe = learn(A, A2)
    roles = [t["role"] for t in recipe["tracks"]]
    tracks, _ = transfer(recipe, B)
    checks = [("papeles", roles == ["melodia", "bajo", "figuracion"]),
              ("melodía de B doblada", note_f1(tracks[0]["notes"], mel_b) > 0.99),
              ("bajo de B doblado", note_f1(tracks[1]["notes"], bass_b) > 0.99),
              ("arpegio en los acordes de B", note_f1(tracks[2]["notes"], arp_b) > 0.99)]
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "o.mid"
        write_score(tracks, [], out)
        again = load_score(out)
        checks.append(("ida y vuelta MIDI",
                       [len(t["notes"]) for t in again["tracks"]]
                       == [len(t["notes"]) for t in tracks]))
    ok = True
    for name, passed in checks:
        ok &= bool(passed)
        print(f"  {'✓' if passed else '✗'} {name}")
    return 0 if ok else 1


def build_parser():
    ap = argparse.ArgumentParser(description="Arreglar por analogía A:A′::B:B′")
    ap.add_argument("--no-color", action="store_true")
    sp = ap.add_subparsers(dest="cmd")

    def unit(p):
        p.add_argument("--unit", choices=["bar", "beat"], default="bar")

    def apply_options(p):
        p.add_argument("--output", "-o")
        p.add_argument("--coherence", type=float, default=0.3)
        p.add_argument("--tracks")
        p.add_argument("--report")

    p = sp.add_parser("run", help="A A′ B → B′")
    p.add_argument("a")
    p.add_argument("a2")
    p.add_argument("b")
    unit(p)
    apply_options(p)
    p.set_defaults(fn=cmd_run)

    p = sp.add_parser("learn", help="A A′ → receta")
    p.add_argument("a")
    p.add_argument("a2")
    p.add_argument("--output", "-o", default="analogy.recipe.json")
    unit(p)
    p.set_defaults(fn=cmd_learn)

    p = sp.add_parser("apply", help="receta + B → B′")
    p.add_argument("recipe")
    p.add_argument("b")
    apply_options(p)
    p.set_defaults(fn=cmd_apply)

    p = sp.add_parser("inspect", help="papel de cada pista")
    p.add_argument("a")
    p.add_argument("a2")
    unit(p)
    p.set_defaults(fn=cmd_inspect)

    p = sp.add_parser("check", help="prueba a ciegas")
    p.add_argument("a")
    p.add_argument("a2")
    unit(p)
    p.add_argument("--coherence", type=float, default=0.3)
    p.add_argument("--fold", type=int, default=4)
    p.set_defaults(fn=cmd_check)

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
    if getattr(a, "fold", 2) < 2:
        ap.error("--fold debe ser ≥ 2")
    print(f"\n{'═' * 78}\n  {_c('B')}ANALOGY ARRANGER v{VERSION}  ·  {a.cmd}{_c('R')}\n{'═' * 78}")
    try:
        return a.fn(a)
    except (ValueError, OSError, KeyError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
