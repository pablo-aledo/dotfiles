#!/usr/bin/env python3
"""
harmonic_gnn_analyzer.py — análisis armónico compás a compás con croma
ponderado por duración, grafo de notas (simultaneidad + sucesión) y
clasificación estructural/ornamental por conducción de voces
(versión 1.2).

QUÉ ES Y QUÉ NO ES (medido, no presupuesto)
────────────────────────────────────────────────────────────────────────────
NO es una red neuronal entrenada y el paso de mensajes NO mejora el análisis.
El nombre del fichero se conserva solo por compatibilidad con el resto de la
suite (schenkerian_reducer.py, suite_index.py).

Resultado de «selftest» (piezas sintéticas I-vi-IV-V…, exactitud de la
fundamental por compás; cifras de referencia con --pieces 40 --seed 0):

  textura  adornos  sin_dur  plano  propagado(2)  refinado
  block      0.55    0.85    1.00      0.94         1.00
  arpeggio   0.30    0.83    0.90      0.78         0.90
  arpeggio   0.55    0.57    0.71      0.57         0.71
  («sin_dur» = croma plano sin ponderar por duración; «plano» = default.)

  · Lo que aporta valor: ponderar por duración (la fundamental larga pesa
    más que una corchea de adorno). NO necesita grafo.
  · La propagación (--layers > 0) EMPEORA en toda textura con adornos: es un
    suavizado lineal sin parámetros; sumada por compás equivale a reponderar
    las notas por su grado y a filtrar croma entre compases contiguos.
  · --refine (descarte de ornamentos por conducción de voces) iguala al plano
    en exactitud de fundamental: no mejora esta métrica en este benchmark.
  · Lo que sí hace el grafo: las aristas de SUCESIÓN dan la conducción de
    voces (nota anterior/siguiente por pista) con la que classify-notes
    etiqueta paso/bordadura/apoyatura/anticipación (precisión ~0.9-1.0,
    recall ~0.3-0.45 en el selftest). Las aristas de SIMULTANEIDAD solo se
    usan para propagar (--layers > 0) y para exportar el grafo.
  · Limitación: benchmark sintético y favorable al bajo largo; no equivale a
    una evaluación con anotaciones humanas.

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Complementa a harmonic_analyzer.py. Pipeline por defecto (--layers 0):
croma por compás ponderado por duración -> plantilla de acorde -> numeral
romano. Sobre ese resultado, classify-notes etiqueta CADA NOTA como
"estructural" (nota del acorde), "ornamental" (no-acorde CON evidencia
melódica: paso, bordadura, apoyatura, anticipación, deducida de la conducción
de voces —vecinos de sucesión y posición métrica—, no de pertenecer al acorde)
o "no-acorde" (fuera del acorde sin evidencia de adorno).

El grafo de notas (simultaneidad + sucesión) y la propagación se conservan
como EXPERIMENTO (--layers K, modo «compare»), no como ventaja demostrada.
Para una GNN entrenada con etiquetas ver chord_analyst.py.

COMO MÓDULO:
  from harmonic_gnn_analyzer import (
      extract_notes, build_graph, propagate, analyze_harmony_gnn,
      classify_notes_voiceleading, refine_analysis,
  )
  (classify_notes, la versión circular, queda DEPRECADA: no usar.)

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
    selftest         — valida contra piezas sintéticas de acordes conocidos:
                       sin_dur vs. plano (baseline) vs. propagación vs. refinado
    graph           — construye el grafo de notas y lo exporta (JSON)
    analyze          — análisis armónico compás a compás (croma plano por duración)
    classify-notes   — nota a nota: estructural vs. ornamental
    compare          — croma plano vs. propagación en grafo (experimental)

  PIPELINE (analyze):
  [1] NOTAS        — extrae notas del MIDI (pitch, inicio/fin en tiempos)
  [2] GRAFO         — construye aristas de simultaneidad y de sucesión
  [3] PROPAGACIÓN   — K rondas de message passing sobre croma 12-dim
  [4] AGREGACIÓN    — combina los vectores de nota por compás
  [5] TONALIDAD     — Krumhansl-Schmuckler sobre el croma global
  [6] PLANTILLAS    — empareja cada compás con la plantilla de acorde más
                      cercana (tríadas y tétradas, 12 raíces)
  [7] ROMANOS       — numeral + función (T/S/D) respecto a la tonalidad
  [8] INFORME       — tabla por compás + JSON opcional

────────────────────────────────────────────────────────────────────────────
Entradas y salidas
────────────────────────────────────────────────────────────────────────────
  (stdout)                 tabla por compás/nota + informe
  --json FILE              análisis completo en JSON
  --export-graph FILE      nodos + aristas del grafo en JSON

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  midi                 MIDI de entrada
  --key KEY             Fuerza la tonalidad (p.ej. Cmaj, Am, F#min)
  --beats-per-bar N     Pulsos por compás (default: 4)
  --window N            Compases por ventana de análisis (default: 1)
  --layers K            Rondas de propagación en el grafo (default: 0; compare usa 2)
  --w-self F            Peso del propio nodo en cada ronda (default: 0.34)
  --w-simul F           Peso de vecinos por simultaneidad (default: 0.44)
  --w-succ F            Peso de vecinos por sucesión (default: 0.22)
  --track N             Analiza solo la pista N (default: todas)
  --refine              Recalcula acordes excluyendo notas ornamentales
  --pieces N / --seed N (selftest) nº de piezas sintéticas por condición / semilla
  --explain             Añade una explicación por compás/nota
  --json FILE           Escribe un sidecar JSON con el análisis completo
  --export-graph FILE   (modo graph) Escribe el grafo en JSON
  --only-changed        (modo compare) Solo muestra compases en desacuerdo
  --max-bars N          Limita la tabla impresa (default: 64)
  --no-color            Desactivar colores ANSI
  --quiet               Salida mínima (útil en scripts)

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[*]
midi            file  io=in ext=mid required  # Fichero MIDI de entrada
--key           str    # Fuerza la tonalidad (p.ej. Cmaj, Am, F#min)
--beats-per-bar float default=4.0 unit=tiempos
--window        int   default=1  # Compases por ventana de análisis
--layers        int   default=0  # Rondas de propagación experimental (0 = croma plano ponderado por duración)
--w-self        float default=0.34
--w-simul       float default=0.44
--w-succ        float default=0.22
--track         int
--explain       bool  default=false
--json          file  io=out ext=json
--max-bars      int   default=64 min=0 unit=compases
--no-color      bool  default=false
--quiet         bool  default=false
[graph]
--export-graph str
[compare]
--only-changed bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python harmonic_gnn_analyzer.py analyze obra.mid
  python harmonic_gnn_analyzer.py analyze obra.mid --key Cmaj
  python harmonic_gnn_analyzer.py analyze obra.mid --layers 3 --explain
  python harmonic_gnn_analyzer.py analyze obra.mid --json obra.gnn.json
  python harmonic_gnn_analyzer.py graph obra.mid --export-graph obra.g.json
  python harmonic_gnn_analyzer.py classify-notes obra.mid
  python harmonic_gnn_analyzer.py classify-notes obra.mid --explain
  python harmonic_gnn_analyzer.py compare obra.mid
  python harmonic_gnn_analyzer.py compare obra.mid --only-changed

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
  Siempre:   mido, numpy
  Integración conceptual: harmonic_analyzer.py (mismo repertorio de
  plantillas/numerales), schenkerian_reducer.py (consume classify-notes)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import mido


def _ensure_parent(path):
    """Contrato de la suite: toda salida crea su directorio padre.
    Devuelve `path` sin modificar (solo actúa sobre rutas, no sobre ficheros)."""
    import os as _os
    if isinstance(path, (str, bytes, _os.PathLike)):
        d = _os.path.dirname(_os.path.abspath(_os.fsdecode(path)))
        if d:
            _os.makedirs(d, exist_ok=True)
    return path

# ─────────────────────────────────────────────────────────────────────────
#  Colores ANSI (desactivables con --no-color)
# ─────────────────────────────────────────────────────────────────────────

class _C:
    ON = True
    HDR = "\033[1;36m"
    DIM = "\033[2m"
    OK = "\033[1;32m"
    WARN = "\033[1;33m"
    BOLD = "\033[1m"
    RESET = "\033[0m"

    @classmethod
    def wrap(cls, s, code):
        return f"{code}{s}{cls.RESET}" if cls.ON else s


PITCH_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# Perfiles de Krumhansl-Schmuckler (mayor / menor)
KS_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KS_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

# Plantillas de acorde: pitch-classes relativas a la raíz, y símbolo/calidad
CHORD_TEMPLATES = {
    "maj":  [0, 4, 7],
    "min":  [0, 3, 7],
    "dim":  [0, 3, 6],
    "aug":  [0, 4, 8],
    "dom7": [0, 4, 7, 10],
    "maj7": [0, 4, 7, 11],
    "min7": [0, 3, 7, 10],
    "hdim7": [0, 3, 6, 10],
    "dim7": [0, 3, 6, 9],
}

# Grados diatónicos mayor/menor -> numeral romano + función (T/S/D)
DIATONIC_MAJOR = {0: ("I", "T"), 2: ("ii", "S"), 4: ("iii", "T"), 5: ("IV", "S"),
                  7: ("V", "D"), 9: ("vi", "T"), 11: ("vii°", "D")}
DIATONIC_MINOR = {0: ("i", "T"), 2: ("ii°", "S"), 3: ("III", "T"), 5: ("iv", "S"),
                  7: ("v", "D"), 8: ("VI", "T"), 10: ("VII", "D")}


# ─────────────────────────────────────────────────────────────────────────
#  Estructuras
# ─────────────────────────────────────────────────────────────────────────

@dataclass
class Note:
    idx: int
    pitch: int
    start: float          # en pulsos (beats)
    end: float             # en pulsos (beats)
    track: int
    velocity: int

    @property
    def dur(self) -> float:
        return max(self.end - self.start, 1e-6)

    @property
    def pc(self) -> int:
        return self.pitch % 12


@dataclass
class Graph:
    notes: list
    edges_simul: list = field(default_factory=list)   # lista de (i, j, peso)
    edges_succ: list = field(default_factory=list)     # lista de (i, j, peso)


# ─────────────────────────────────────────────────────────────────────────
#  [1] Extracción de notas
# ─────────────────────────────────────────────────────────────────────────

def extract_notes(path: str, track_filter: Optional[int] = None) -> list:
    """Lee un MIDI y devuelve una lista de Note con tiempos en pulsos (beats).
    Ignora tempo/microsegundos: trabaja en unidades de ticks_per_beat, que es
    la unidad natural para razonar sobre compases y métrica."""
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat or 480
    notes = []
    idx = 0
    for track_no, track in enumerate(mid.tracks):
        if track_filter is not None and track_no != track_filter:
            continue
        t = 0
        active = {}  # (pitch) -> (start_tick, velocity)  [por pista, monofónico-safe]
        for msg in track:
            t += msg.time
            if getattr(msg, "channel", None) == 9:
                continue                          # percusión: no son alturas
            if msg.type == "note_on" and msg.velocity > 0:
                active.setdefault(msg.note, []).append((t, msg.velocity))
            elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
                stack = active.get(msg.note)
                if stack:
                    start_tick, vel = stack.pop(0)
                    notes.append(Note(
                        idx=idx, pitch=msg.note,
                        start=start_tick / tpb, end=max(t, start_tick + 1) / tpb,
                        track=track_no, velocity=vel,
                    ))
                    idx += 1
    notes.sort(key=lambda n: (n.start, n.pitch))
    for i, n in enumerate(notes):
        n.idx = i
    return notes


# ─────────────────────────────────────────────────────────────────────────
#  [2] Construcción del grafo
# ─────────────────────────────────────────────────────────────────────────

def build_graph(notes: list, simul: bool = True) -> Graph:
    """Construye dos tipos de arista:
      - SIMULTANEIDAD (solo si simul=True; solo la consumen propagate() y la
        exportación del grafo, así que con --layers 0 se omite el coste O(n²)): notas cuyos intervalos [start, end) se solapan
        (peso = fracción de solape respecto a la nota más corta)
      - SUCESIÓN: dentro de cada pista, cada nota conecta con la siguiente
        nota (por tiempo de inicio) de esa misma pista (peso = 1, decayendo
        si hay silencio entre ambas)
    """
    g = Graph(notes=notes)
    n = len(notes)

    # --- simultaneidad: barrido por eventos (mucho más rápido que O(n^2) puro
    #     para MIDIs largos, pero para piezas de tutorial n^2 ya es instantáneo)
    for i in range(n if simul else 0):
        ni = notes[i]
        for j in range(i + 1, n):
            nj = notes[j]
            if nj.start >= ni.end:
                break  # ordenado por start: ya no hay más solapes posibles
            overlap = min(ni.end, nj.end) - max(ni.start, nj.start)
            if overlap > 1e-6:
                shorter = min(ni.dur, nj.dur)
                w = float(np.clip(overlap / shorter, 0.0, 1.0))
                g.edges_simul.append((i, j, w))
                g.edges_simul.append((j, i, w))

    # --- sucesión: cadena cronológica por pista
    by_track = defaultdict(list)
    for note in notes:
        by_track[note.track].append(note.idx)
    for track_no, idxs in by_track.items():
        idxs.sort(key=lambda k: notes[k].start)
        for a, b in zip(idxs, idxs[1:]):
            gap = max(0.0, notes[b].start - notes[a].end)
            w = 1.0 / (1.0 + gap)  # decae con el silencio entre notas
            g.edges_succ.append((a, b, w))
            g.edges_succ.append((b, a, w))

    return g


def _adjacency(n: int, edges: list) -> np.ndarray:
    A = np.zeros((n, n), dtype=np.float64)
    for i, j, w in edges:
        A[i, j] += w
    return A


def _row_normalize(A: np.ndarray) -> np.ndarray:
    deg = A.sum(axis=1, keepdims=True)
    deg[deg == 0] = 1.0
    return A / deg


# ─────────────────────────────────────────────────────────────────────────
#  [3] Propagación (message passing sobre croma 12-dim)
# ─────────────────────────────────────────────────────────────────────────

def propagate(g: Graph, layers: int = 2, w_self: float = 0.34,
              w_simul: float = 0.44, w_succ: float = 0.22) -> np.ndarray:
    """EXPERIMENTAL: suavizado lineal del croma sobre el grafo (sin parámetros
    aprendidos, sin no-linealidad). Cada nota-nodo empieza como un one-hot de
    su clase de altura (12-dim); la duración NO se conserva aquí (la
    renormalización por fila la anula) y se aplica después, en
    aggregate_chroma(). En cada ronda el vector se mezcla con el promedio
    (normalizado por grado) de sus vecinos de simultaneidad y de sucesión.
    Al ser lineal, el croma agregado por compás es una reponderación de las
    notas más fuga entre compases; en el selftest EMPEORA el croma plano.
    Con layers=0 devuelve el one-hot sin tocar (línea base).
    """
    n = len(g.notes)
    H = np.zeros((n, 12), dtype=np.float64)
    for note in g.notes:
        H[note.idx, note.pc] += note.dur
    row_sums = H.sum(axis=1, keepdims=True)
    row_sums[row_sums == 0] = 1.0
    H = H / row_sums

    A_simul = _row_normalize(_adjacency(n, g.edges_simul))
    A_succ = _row_normalize(_adjacency(n, g.edges_succ))

    total_w = w_self + w_simul + w_succ
    w_self, w_simul, w_succ = w_self / total_w, w_simul / total_w, w_succ / total_w

    for _ in range(max(layers, 0)):
        msg_simul = A_simul @ H
        msg_succ = A_succ @ H
        H = w_self * H + w_simul * msg_simul + w_succ * msg_succ
        row_sums = H.sum(axis=1, keepdims=True)
        row_sums[row_sums == 0] = 1.0
        H = H / row_sums  # renormaliza a distribución de probabilidad

    return H  # (n_notas, 12)


# ─────────────────────────────────────────────────────────────────────────
#  Utilidades de teoría musical compartidas
# ─────────────────────────────────────────────────────────────────────────

def estimate_key(chroma_global: np.ndarray) -> tuple:
    """Krumhansl-Schmuckler: correlaciona el croma agregado de toda la pieza
    contra los 24 perfiles (12 raíces x mayor/menor) y devuelve el mejor."""
    best = None
    for root in range(12):
        maj = np.roll(KS_MAJOR, root)
        minr = np.roll(KS_MINOR, root)
        c_maj = np.corrcoef(chroma_global, maj)[0, 1]
        c_min = np.corrcoef(chroma_global, minr)[0, 1]
        for corr, mode in ((c_maj, "major"), (c_min, "minor")):
            if best is None or corr > best[0]:
                best = (corr, root, mode)
    _, root, mode = best
    name = PITCH_NAMES[root] + ("maj" if mode == "major" else "min")
    return root, mode, name


def parse_key_arg(key_str: str) -> tuple:
    key_str = key_str.strip()
    mode = "minor" if key_str.lower().endswith(("min", "m")) and not key_str.lower().endswith("maj") else "major"
    base = key_str
    for suf in ("maj", "min", "Maj", "Min", "MAJ", "MIN", "m", "M"):
        if base.endswith(suf) and len(base) > len(suf):
            base = base[: -len(suf)]
            break
    base = base.strip()
    name_to_pc = {n: i for i, n in enumerate(PITCH_NAMES)}
    aliases = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}
    base = aliases.get(base, base)
    if base not in name_to_pc:
        raise ValueError(f"Tonalidad no reconocida: {key_str!r}")
    return name_to_pc[base], mode, key_str


def match_chord_template(chroma: np.ndarray) -> tuple:
    """Empareja un vector de croma (12,) con la plantilla de acorde más
    cercana (coseno) entre 12 raíces x 9 calidades. Devuelve
    (root_pc, quality, score, chord_tones_pc)."""
    best = None
    for root in range(12):
        for quality, intervals in CHORD_TEMPLATES.items():
            tpl = np.zeros(12)
            for iv in intervals:
                tpl[(root + iv) % 12] = 1.0
            tpl = tpl / tpl.sum()
            denom = (np.linalg.norm(chroma) * np.linalg.norm(tpl))
            score = float(chroma @ tpl / denom) if denom > 0 else 0.0
            if best is None or score > best[0]:
                best = (score, root, quality, [(root + iv) % 12 for iv in intervals])
    score, root, quality, tones = best
    return root, quality, score, tones


def roman_numeral(chord_root_pc: int, quality: str, key_root_pc: int, key_mode: str) -> tuple:
    degree = (chord_root_pc - key_root_pc) % 12
    table = DIATONIC_MAJOR if key_mode == "major" else DIATONIC_MINOR
    fits = False
    if degree in table:
        numeral, func = table[degree]
        if "°" in numeral:
            fits = quality in ("dim", "hdim7", "dim7")
        elif numeral.islower():
            fits = quality in ("min", "min7")
        elif numeral in ("V", "VII"):
            fits = quality in ("maj", "dom7")
        else:
            fits = quality in ("maj", "maj7")
    if key_mode != "major" and degree == 7 and quality in ("maj", "dom7"):
        numeral, func, fits = "V", "D", True      # dominante de la menor armonica
    if fits:
        if quality in ("maj7", "min7", "hdim7", "dim7", "dom7"):
            numeral = numeral + "7"
        return numeral, func, True
    # cromático / dominante secundario: expresarlo como V/x si es dom7 o maj
    if quality in ("maj", "dom7"):
        target_degree = (degree + 5) % 12   # V/x resuelve una 4a arriba
        table_here = table
        if target_degree in table_here:
            target_numeral, _ = table_here[target_degree]
            return f"V{'7' if quality=='dom7' else ''}/{target_numeral}", "D", False
    return f"chr({PITCH_NAMES[chord_root_pc]}{'' if quality=='maj' else quality})", "?", False


CHORD_SYMBOL_SUFFIX = {
    "maj": "", "min": "m", "dim": "°", "aug": "+", "dom7": "7",
    "maj7": "maj7", "min7": "m7", "hdim7": "ø7", "dim7": "°7",
}


def chord_symbol(root_pc: int, quality: str) -> str:
    return PITCH_NAMES[root_pc] + CHORD_SYMBOL_SUFFIX[quality]


# ─────────────────────────────────────────────────────────────────────────
#  Segmentación en compases / ventanas
# ─────────────────────────────────────────────────────────────────────────

def bar_index(note: Note, beats_per_bar: float) -> int:
    return int(note.start // beats_per_bar)


def make_windows(notes: list, beats_per_bar: float, window: int) -> list:
    """Devuelve lista de (win_start_bar, win_end_bar_exclusive, [idx notas])."""
    if not notes:
        return []
    max_bar = max(bar_index(n, beats_per_bar) for n in notes) + 1
    wins = []
    for wb in range(0, max_bar, window):
        we = wb + window
        idxs = [n.idx for n in notes
                if wb <= bar_index(n, beats_per_bar) < we]
        wins.append((wb, we, idxs))
    return wins


def aggregate_chroma(H: np.ndarray, idxs: list, w: Optional[np.ndarray] = None) -> np.ndarray:
    """Croma agregado de un conjunto de notas. Si se pasa `w` (peso por nota,
    p.ej. duración en pulsos) cada nota contribuye proporcionalmente: una
    fundamental de 3 pulsos debe pesar más que una corchea de adorno."""
    if not idxs:
        return np.ones(12) / 12
    if w is not None:
        v = (H[idxs] * np.asarray(w)[idxs, None]).sum(axis=0)
    else:
        v = H[idxs].sum(axis=0)
    s = v.sum()
    return v / s if s > 0 else np.ones(12) / 12


# ─────────────────────────────────────────────────────────────────────────
#  [4]-[8] Análisis armónico completo
# ─────────────────────────────────────────────────────────────────────────

def analyze_harmony_gnn(notes: list, g: Graph, H: np.ndarray, beats_per_bar: float,
                         window: int, key_arg: Optional[str] = None,
                         use_duration: bool = True) -> dict:
    """use_duration=False desactiva la ponderación por duración (solo para
    medir su aportación en el selftest; en uso normal debe ser True)."""
    if not notes:
        return {"key": None, "bars": []}

    dur_w = (np.array([n.dur for n in notes], dtype=float) if use_duration
             else np.ones(len(notes)))
    global_chroma = aggregate_chroma(H, list(range(len(notes))), dur_w)
    if key_arg:
        key_root, key_mode, key_label = parse_key_arg(key_arg)
    else:
        key_root, key_mode, key_label = estimate_key(global_chroma)
        key_label = PITCH_NAMES[key_root] + ("maj" if key_mode == "major" else "min")

    wins = make_windows(notes, beats_per_bar, window)
    bars = []
    for wb, we, idxs in wins:
        chroma = aggregate_chroma(H, idxs, dur_w)
        root, quality, score, tones = match_chord_template(chroma)
        numeral, func, diatonic = roman_numeral(root, quality, key_root, key_mode)
        bars.append({
            "bar_start": wb, "bar_end": we,
            "chord": chord_symbol(root, quality),
            "root_pc": root, "quality": quality,
            "roman": numeral, "function": func, "diatonic": diatonic,
            "confidence": round(score, 3),
            "n_notes": len(idxs),
        })
    return {
        "key": key_label, "key_root_pc": key_root, "key_mode": key_mode,
        "beats_per_bar": beats_per_bar, "window": window, "bars": bars,
    }


def baseline_bar_chroma(notes: list, beats_per_bar: float, window: int) -> list:
    """Croma 'plano' por compás, sin ningún paso de grafo/propagación —
    la línea base equivalente a lo que hace un analizador solo-secuencial."""
    wins = make_windows(notes, beats_per_bar, window)
    out = []
    for wb, we, idxs in wins:
        v = np.zeros(12)
        for i in idxs:
            v[notes[i].pc] += notes[i].dur
        s = v.sum()
        out.append(v / s if s > 0 else np.ones(12) / 12)
    return out


def classify_notes(notes: list, analysis: dict, H: np.ndarray, beats_per_bar: float) -> list:
    """DEPRECADA (circular: juzga cada nota contra el acorde deducido de esas
    mismas notas). Usar classify_notes_voiceleading().
    Nota a nota: ¿su clase de altura pertenece al acorde detectado en el
    compás donde suena? Si sí -> 'estructural'; si no -> 'ornamental'
    (nota de paso / bordadura / apoyatura / anticipación...). Además reporta
    la 'sorpresa' de la nota respecto a su propio vecindario en el grafo
    (cuánto diverge H[nota] de su propio pitch-class puro): una nota muy
    'sorprendida' por su contexto es un candidato fuerte a no-chord-tone."""
    bars_by_range = analysis["bars"]

    def bar_for(note):
        for b in bars_by_range:
            if b["bar_start"] <= bar_index(note, beats_per_bar) < b["bar_end"]:
                return b
        return None

    out = []
    for note in notes:
        b = bar_for(note)
        if b is None:
            continue
        # tonos del acorde reconstruidos directamente de la plantilla ya elegida
        # (raíz + calidad) para el compás de esta nota
        chord_tones = {(b["root_pc"] + iv) % 12 for iv in CHORD_TEMPLATES[b["quality"]]}
        own = np.eye(12)[note.pc]
        own_h = H[note.idx]
        surprise = float(1.0 - (own @ own_h) / (np.linalg.norm(own_h) + 1e-9))
        role = "estructural" if note.pc in chord_tones else "ornamental"
        out.append({
            "idx": note.idx, "pitch": note.pitch, "pitch_class": PITCH_NAMES[note.pc],
            "start": round(note.start, 3), "track": note.track,
            "bar": bar_index(note, beats_per_bar),
            "chord": b["chord"], "role": role,
            "surprise": round(surprise, 3),
        })
    return out


# ─────────────────────────────────────────────────────────────────────────
#  Clasificación por conducción de voces (no circular) y refinado
# ─────────────────────────────────────────────────────────────────────────

def _succ_neighbors(g: Graph) -> dict:
    """idx -> (prev_idx|None, next_idx|None) según las aristas de sucesión
    (una cadena cronológica por pista)."""
    prev, nxt = {}, {}
    for a, b, _w in g.edges_succ:
        if g.notes[a].track == g.notes[b].track:
            if g.notes[a].start < g.notes[b].start or (
                    g.notes[a].start == g.notes[b].start and a < b):
                nxt.setdefault(a, b)
                prev.setdefault(b, a)
    return {i: (prev.get(i), nxt.get(i)) for i in range(len(g.notes))}


def ornament_type(notes: list, g: Graph, idx: int, chord_tones: set,
                  chord_of_note, nbrs: dict, beats_per_bar: float):
    """Tipo de adorno de una nota NO perteneciente al acorde, a partir de la
    conducción de voces. Devuelve (tipo, evidencia) o (None, motivo).
      paso        — entre dos notas por grado conjunto en la misma dirección
      bordadura   — sale y vuelve a la misma altura por grado conjunto
      apoyatura   — en tiempo fuerte, resuelve por grado a un tono del acorde
      anticipación— la siguiente nota repite su altura (y ésta no es del acorde)
    """
    note = notes[idx]
    p_i, n_i = nbrs.get(idx, (None, None))
    prev = notes[p_i] if p_i is not None else None
    nxt = notes[n_i] if n_i is not None else None
    step = lambda a, b: 1 <= abs(a.pitch - b.pitch) <= 2
    if prev is not None and nxt is not None:
        d1, d2 = note.pitch - prev.pitch, nxt.pitch - note.pitch
        if step(prev, note) and step(note, nxt):
            if d1 * d2 > 0:
                return "paso", "grado conjunto en la misma dirección"
            if prev.pitch == nxt.pitch:
                return "bordadura", "sale y vuelve por grado conjunto"
    if nxt is not None:
        beat_in_bar = note.start % beats_per_bar
        strong = abs(beat_in_bar) < 1e-6 or abs(beat_in_bar - beats_per_bar / 2) < 1e-6
        if strong and step(note, nxt):
            nxt_tones = chord_of_note(nxt)
            if nxt.pc in nxt_tones:
                return "apoyatura", "tiempo fuerte, resuelve por grado a tono del acorde"
        if nxt.pitch == note.pitch:
            return "anticipación", "se repite en la nota siguiente"
    return None, "sin evidencia melódica de adorno"


def classify_notes_voiceleading(notes: list, g: Graph, analysis: dict,
                                 beats_per_bar: float) -> list:
    """Clasifica cada nota: estructural / ornamental / no-acorde.
    Estructural = pertenece al acorde del compás (hecho, no inferencia);
    ornamental = fuera del acorde Y con patrón melódico de adorno;
    no-acorde  = fuera del acorde sin evidencia (puede ser nota real de otra
    armonía, cromatismo, error del detector de acordes)."""
    bars = analysis["bars"]
    nbrs = _succ_neighbors(g)

    def bar_for(note):
        b_i = bar_index(note, beats_per_bar)
        for b in bars:
            if b["bar_start"] <= b_i < b["bar_end"]:
                return b
        return None

    def tones_of(note):
        b = bar_for(note)
        if b is None:
            return set()
        return {(b["root_pc"] + iv) % 12 for iv in CHORD_TEMPLATES[b["quality"]]}

    out = []
    for note in notes:
        b = bar_for(note)
        if b is None:
            continue
        tones = tones_of(note)
        if note.pc in tones:
            role, tipo, ev = "estructural", "tono de acorde", "pertenece al acorde"
        else:
            tipo, ev = ornament_type(notes, g, note.idx, tones, tones_of, nbrs,
                                     beats_per_bar)
            role = "ornamental" if tipo else "no-acorde"
            tipo = tipo or "—"
        out.append({
            "idx": note.idx, "pitch": note.pitch, "pitch_class": PITCH_NAMES[note.pc],
            "start": round(note.start, 3), "track": note.track,
            "bar": bar_index(note, beats_per_bar),
            "chord": b["chord"], "role": role, "type": tipo, "evidence": ev,
        })
    return out


def refine_analysis(notes: list, g: Graph, H: np.ndarray, analysis: dict,
                    beats_per_bar: float, window: int,
                    key_arg: Optional[str] = None, rounds: int = 2,
                    w_nonchord: float = 0.35) -> dict:
    """Reestimación robusta del acorde de cada ventana (estilo EM):
    las notas ornamentales (con evidencia de conducción de voces) pesan 0 y
    las no-acorde sin evidencia pesan w_nonchord (<1) en el croma agregado;
    las estructurales pesan 1. Se repite `rounds` veces."""
    cur = analysis
    for _ in range(rounds):
        rows = classify_notes_voiceleading(notes, g, cur, beats_per_bar)
        Hm = H.copy()
        for r in rows:
            if r["role"] == "ornamental":
                Hm[r["idx"]] = 0.0
            elif r["role"] == "no-acorde":
                Hm[r["idx"]] *= w_nonchord
        cur = analyze_harmony_gnn(notes, g, Hm, beats_per_bar, window, key_arg)
    return cur


# ─────────────────────────────────────────────────────────────────────────
#  Autoevaluación con piezas sintéticas de verdad conocida
# ─────────────────────────────────────────────────────────────────────────

_PROG_C = [(0, "maj"), (9, "min"), (5, "maj"), (7, "maj"), (0, "maj"),
           (2, "min"), (7, "maj"), (0, "maj")]   # I vi IV V I ii V I


def _synth_piece(rng, n_orn: float, texture: str, n_bars: int = 8):
    """Genera (notas, verdad_acordes, verdad_ornamentos).
    texture: 'block' | 'arpeggio'.
    Voz grave: fundamental (negra con puntillo). Voz superior: melodía sobre
    tonos del acorde con notas de paso/bordadura intercaladas con prob n_orn."""
    notes, truth_chords, truth_orn = [], [], set()
    idx = 0
    major = [0, 2, 4, 5, 7, 9, 11]

    def add(pitch, start, end, track):
        nonlocal idx
        notes.append(Note(idx=idx, pitch=int(pitch), start=float(start),
                          end=float(end), track=track, velocity=80))
        idx += 1
        return idx - 1

    for b in range(n_bars):
        root, qual = _PROG_C[b % len(_PROG_C)]
        tones = [(root + iv) % 12 for iv in CHORD_TEMPLATES[qual]]
        truth_chords.append((root, qual))
        t0 = b * 4.0
        add(36 + root, t0, t0 + 3.0, 0)                      # bajo
        if texture == "block":
            for k, pc in enumerate(tones[1:]):
                add(52 + ((pc - 52) % 12), t0, t0 + 4.0, 1)
        # melodía en corcheas con adornos
        prev_pitch = None
        for k in range(8):
            ts = t0 + k * 0.5
            if rng.random() < n_orn and prev_pitch is not None:
                # nota de paso/bordadura: grado conjunto desde la anterior,
                # elegida FUERA del acorde
                cands = [prev_pitch + d for d in (-2, -1, 1, 2)
                         if (prev_pitch + d) % 12 not in tones]
                if cands:
                    pit = rng.choice(cands)
                    i = add(pit, ts, ts + 0.5, 2)
                    truth_orn.add(i)
                    prev_pitch = pit
                    continue
            pc = rng.choice(tones)
            pit = 60 + ((pc - 60) % 12) + (12 if rng.random() < 0.3 else 0)
            add(pit, ts, ts + 0.5, 2)
            prev_pitch = pit
    notes.sort(key=lambda n: (n.start, n.pitch))
    remap = {}
    for i, n in enumerate(notes):
        remap[n.idx] = i
        n.idx = i
    truth_orn = {remap[i] for i in truth_orn}
    return notes, truth_chords, truth_orn


def run_selftest(n_pieces: int = 40, seed: int = 0, quiet: bool = False) -> dict:
    import random
    rng = random.Random(seed)
    conds = {}
    for texture in ("block", "arpeggio"):
        for n_orn in (0.0, 0.3, 0.55):
            key = (texture, n_orn)
            acc = {"sin_dur": [0, 0], "baseline": [0, 0], "propagado": [0, 0], "refinado": [0, 0]}
            tp = fp = fn = 0
            for _ in range(n_pieces):
                notes, truth, orn_truth = _synth_piece(rng, n_orn, texture)
                g = build_graph(notes)
                variants = {
                    "baseline": propagate(g, 0, 1.0, 0.0, 0.0),
                    "propagado": propagate(g, 2, 0.34, 0.44, 0.22),
                }
                base_an = analyze_harmony_gnn(notes, g, variants["baseline"], 4.0, 1, "Cmaj")
                variants_an = {
                    "sin_dur": analyze_harmony_gnn(notes, g, variants["baseline"], 4.0, 1,
                                                   "Cmaj", use_duration=False),
                    "baseline": base_an,
                    "propagado": analyze_harmony_gnn(notes, g, variants["propagado"], 4.0, 1, "Cmaj"),
                }
                variants_an["refinado"] = refine_analysis(
                    notes, g, variants["baseline"], base_an, 4.0, 1, "Cmaj")
                for name, an in variants_an.items():
                    for b, (r, q) in zip(an["bars"], truth):
                        acc[name][1] += 1
                        if b["root_pc"] == r:
                            acc[name][0] += 1
                rows = classify_notes_voiceleading(notes, g, base_an, 4.0)
                pred = {r["idx"] for r in rows if r["role"] == "ornamental"}
                tp += len(pred & orn_truth)
                fp += len(pred - orn_truth)
                fn += len(orn_truth - pred)
            conds[key] = {
                "root_acc": {k: v[0] / max(v[1], 1) for k, v in acc.items()},
                "orn_precision": tp / max(tp + fp, 1) if (tp + fp) else None,
                "orn_recall": tp / max(tp + fn, 1) if (tp + fn) else None,
            }
    if not quiet:
        _hr("SELFTEST: exactitud de la fundamental por compás (piezas sintéticas)")
        print(f"{'textura':<9}{'adornos':>8}  {'sin_dur':>8} {'baseline':>9} {'propagado':>10} "
              f"{'refinado':>9}   {'orn.prec':>8} {'orn.rec':>8}")
        for (texture, n_orn), r in conds.items():
            pr = r["orn_precision"]; rc = r["orn_recall"]
            print(f"{texture:<9}{n_orn:>8.2f}  {r['root_acc']['sin_dur']:>8.2f} {r['root_acc']['baseline']:>9.2f} "
                  f"{r['root_acc']['propagado']:>10.2f} {r['root_acc']['refinado']:>9.2f}"
                  f"   {('—' if pr is None else f'{pr:.2f}'):>8} "
                  f"{('—' if rc is None else f'{rc:.2f}'):>8}")
        print(_C.wrap("Lectura: «sin_dur» -> «baseline» mide lo que aporta ponderar por "
                       "duración; si «propagado» o «refinado» no superan a «baseline», "
                       "el grafo no aporta en esa textura (hasta ahora no lo hace).", _C.DIM))
    return conds


# ─────────────────────────────────────────────────────────────────────────
#  Presentación en terminal
# ─────────────────────────────────────────────────────────────────────────

def _hr(title, width=70):
    print(_C.wrap(f"── {title} " + "─" * max(0, width - len(title) - 4), _C.HDR))


def print_analyze(analysis: dict, explain: bool, max_bars: int):
    key_label = analysis["key"]
    print(_C.wrap(f"Tonalidad estimada: {key_label}", _C.BOLD))
    _hr("ANÁLISIS ARMÓNICO (croma ponderado por duración)")
    print(f"{'compás':>8}  {'acorde':<8} {'numeral':<12} {'func':<5} {'conf.':>6}  notas")
    for b in analysis["bars"][:max_bars]:
        rango = f"{b['bar_start']}" if b["bar_end"] - b["bar_start"] == 1 else f"{b['bar_start']}-{b['bar_end']-1}"
        conf_col = _C.OK if b["confidence"] >= 0.7 else (_C.WARN if b["confidence"] >= 0.45 else _C.DIM)
        conf_str = f"{b['confidence']:.3f}"
        print(f"{rango:>8}  {b['chord']:<8} {b['roman']:<12} {b['function']:<5} "
              f"{_C.wrap(conf_str, conf_col):>6}  {b['n_notes']}")
        if explain:
            diat = "diatónico" if b["diatonic"] else "cromático / préstamo o secundario"
            print(_C.wrap(f"           → {diat}, similitud con la plantilla de "
                           f"{b['chord']} = {b['confidence']:.3f}", _C.DIM))
    if len(analysis["bars"]) > max_bars:
        print(_C.wrap(f"... ({len(analysis['bars']) - max_bars} compases más, usa --max-bars)", _C.DIM))


def print_classify(rows: list, explain: bool, max_bars: int):
    _hr("CLASIFICACIÓN DE NOTAS (estructural / ornamental / no-acorde)")
    print(f"{'compás':>6} {'inicio':>7} {'pista':>5} {'nota':<5} {'acorde':<7} "
          f"{'rol':<12} {'tipo':<13}")
    shown_bars = set()
    for r in rows:
        if len(shown_bars) >= max_bars and r["bar"] not in shown_bars:
            continue
        shown_bars.add(r["bar"])
        role_col = _C.OK if r["role"] == "estructural" else _C.WARN
        print(f"{r['bar']:>6} {r['start']:>7.2f} {r['track']:>5} {r['pitch_class']:<5} "
              f"{r['chord']:<7} {_C.wrap(r['role'], role_col):<12} {r['type']:<13}")
        if explain and r["role"] != "estructural":
            print(_C.wrap(f"        → {r['pitch_class']} fuera de {r['chord']}: "
                           f"{r['evidence']}", _C.DIM))


def print_compare(base_rows: list, gnn_rows: list, only_changed: bool):
    _hr("COMPARACIÓN: croma plano vs. propagación en grafo (experimental)")
    print(f"{'compás':>8}  {'plano':<10} {'propag.':<10}  {'¿coincide?':<10}")
    n_diff = 0
    for a, b in zip(base_rows, gnn_rows):
        same = a["chord"] == b["chord"]
        if not same:
            n_diff += 1
        if only_changed and same:
            continue
        rango = f"{a['bar_start']}" if a["bar_end"] - a["bar_start"] == 1 else f"{a['bar_start']}-{a['bar_end']-1}"
        mark = _C.wrap("✓", _C.OK) if same else _C.wrap("✗ difiere", _C.WARN)
        print(f"{rango:>8}  {a['chord']:<10} {b['chord']:<10}  {mark}")
    total = len(gnn_rows)
    print()
    print(f"Compases en desacuerdo: {n_diff}/{total} "
          f"({(100*n_diff/total) if total else 0:.1f}%)")
    if n_diff:
        print(_C.wrap("En esos compases la propagación cambió la decisión respecto al croma "
                       "plano. Cambiar no es mejorar: en «selftest» la propagación "
                       "empeoró al croma plano ponderado por duración.",
                       _C.DIM))


# ─────────────────────────────────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────────────────────────────────

def _common_args(p):
    p.add_argument("midi", help="Fichero MIDI de entrada")
    p.add_argument("--key", help="Fuerza la tonalidad (p.ej. Cmaj, Am, F#min)")
    p.add_argument("--beats-per-bar", type=float, default=4.0)
    p.add_argument("--window", type=int, default=1, help="Compases por ventana de análisis")
    p.add_argument("--layers", type=int, default=0,
                   help="Rondas de propagación EXPERIMENTAL (default 0: en el selftest "
                        "empeora al croma plano ponderado por duración)")
    p.add_argument("--w-self", type=float, default=0.34)
    p.add_argument("--w-simul", type=float, default=0.44)
    p.add_argument("--w-succ", type=float, default=0.22)
    p.add_argument("--track", type=int, default=None)
    p.add_argument("--refine", action="store_true",
                   help="Recalcula el acorde excluyendo notas ornamentales "
                        "(conducción de voces; en el selftest iguala al plano, no lo mejora)")
    p.add_argument("--explain", action="store_true")
    p.add_argument("--json", default=None)
    p.add_argument("--max-bars", type=int, default=64)
    p.add_argument("--no-color", action="store_true")
    p.add_argument("--quiet", action="store_true")


def cmd_graph(args):
    notes = extract_notes(args.midi, args.track)
    g = build_graph(notes)
    if not args.quiet:
        _hr("GRAFO DE NOTAS")
        print(f"Notas (nodos):           {len(notes)}")
        print(f"Aristas de simultaneidad: {len(g.edges_simul)//2} (no dirigidas)")
        print(f"Aristas de sucesión:      {len(g.edges_succ)//2} (no dirigidas)")
        pistas = sorted(set(n.track for n in notes))
        print(f"Pistas involucradas:      {pistas}")
    if args.export_graph:
        payload = {
            "nodes": [{"idx": n.idx, "pitch": n.pitch, "pitch_class": PITCH_NAMES[n.pc],
                       "start": n.start, "end": n.end, "track": n.track,
                       "velocity": n.velocity} for n in notes],
            "edges_simultaneity": [{"a": i, "b": j, "w": w} for i, j, w in g.edges_simul if i < j],
            "edges_succession": [{"a": i, "b": j, "w": w} for i, j, w in g.edges_succ if i < j],
        }
        with open(_ensure_parent(args.export_graph), "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        if not args.quiet:
            print(f"\nGrafo exportado a {args.export_graph}")


def cmd_analyze(args):
    notes = extract_notes(args.midi, args.track)
    if not notes:
        print(_C.wrap("No se encontraron notas en el MIDI.", _C.WARN))
        return
    g = build_graph(notes, simul=args.layers > 0)
    H = propagate(g, args.layers, args.w_self, args.w_simul, args.w_succ)
    analysis = analyze_harmony_gnn(notes, g, H, args.beats_per_bar, args.window, args.key)
    if getattr(args, "refine", False):
        analysis = refine_analysis(notes, g, H, analysis, args.beats_per_bar,
                                   args.window, args.key)
    if not args.quiet:
        print_analyze(analysis, args.explain, args.max_bars)
    if args.json:
        with open(_ensure_parent(args.json), "w", encoding="utf-8") as f:
            json.dump(analysis, f, indent=2, ensure_ascii=False)
        if not args.quiet:
            print(f"\nJSON escrito en {args.json}")


def cmd_classify_notes(args):
    notes = extract_notes(args.midi, args.track)
    if not notes:
        print(_C.wrap("No se encontraron notas en el MIDI.", _C.WARN))
        return
    g = build_graph(notes, simul=args.layers > 0)
    H = propagate(g, args.layers, args.w_self, args.w_simul, args.w_succ)
    analysis = analyze_harmony_gnn(notes, g, H, args.beats_per_bar, args.window, args.key)
    if getattr(args, "refine", False):
        analysis = refine_analysis(notes, g, H, analysis, args.beats_per_bar,
                                   args.window, args.key)
    rows = classify_notes_voiceleading(notes, g, analysis, args.beats_per_bar)
    if not args.quiet:
        print_classify(rows, args.explain, args.max_bars)
        n_struct = sum(1 for r in rows if r["role"] == "estructural")
        n_orn = sum(1 for r in rows if r["role"] == "ornamental")
        n_na = len(rows) - n_struct - n_orn
        print(f"\nEstructurales: {n_struct}/{len(rows)}  ·  "
              f"Ornamentales (con evidencia): {n_orn}/{len(rows)}  ·  "
              f"No-acorde sin evidencia: {n_na}/{len(rows)}")
    if args.json:
        with open(_ensure_parent(args.json), "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2, ensure_ascii=False)
        if not args.quiet:
            print(f"\nJSON escrito en {args.json}")


def cmd_compare(args):
    notes = extract_notes(args.midi, args.track)
    if not notes:
        print(_C.wrap("No se encontraron notas en el MIDI.", _C.WARN))
        return
    g = build_graph(notes)

    H_gnn = propagate(g, args.layers, args.w_self, args.w_simul, args.w_succ)
    gnn_analysis = analyze_harmony_gnn(notes, g, H_gnn, args.beats_per_bar, args.window, args.key)

    H_flat = propagate(g, 0, 1.0, 0.0, 0.0)  # layers=0 -> sin propagación (baseline)
    base_analysis = analyze_harmony_gnn(notes, g, H_flat, args.beats_per_bar, args.window, args.key)

    if not args.quiet:
        print_compare(base_analysis["bars"], gnn_analysis["bars"], args.only_changed)
    if args.json:
        payload = {"baseline": base_analysis, "gnn": gnn_analysis}
        with open(_ensure_parent(args.json), "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        if not args.quiet:
            print(f"\nJSON escrito en {args.json}")


def cmd_selftest(args):
    run_selftest(args.pieces, args.seed, args.quiet)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="harmonic_gnn_analyzer.py",
        description="Análisis armónico (croma ponderado por duración) + grafo de notas experimental",
    )
    sub = parser.add_subparsers(dest="mode", required=True)

    p_graph = sub.add_parser("graph", help="Construye y exporta el grafo de notas")
    _common_args(p_graph)
    p_graph.add_argument("--export-graph", default=None)
    p_graph.set_defaults(func=cmd_graph)

    p_analyze = sub.add_parser("analyze", help="Análisis armónico compás a compás (croma plano ponderado por duración)")
    _common_args(p_analyze)
    p_analyze.set_defaults(func=cmd_analyze)

    p_classify = sub.add_parser("classify-notes", help="Nota a nota: estructural vs. ornamental")
    _common_args(p_classify)
    p_classify.set_defaults(func=cmd_classify_notes)

    p_compare = sub.add_parser("compare", help="Croma plano vs. propagación en grafo (experimental; --layers 2)")
    _common_args(p_compare)
    p_compare.add_argument("--only-changed", action="store_true")
    p_compare.set_defaults(layers=2)
    p_compare.set_defaults(func=cmd_compare)

    p_self = sub.add_parser("selftest", help="Valida contra piezas sintéticas de verdad conocida")
    p_self.add_argument("--pieces", type=int, default=40)
    p_self.add_argument("--seed", type=int, default=0)
    p_self.add_argument("--no-color", action="store_true")
    p_self.add_argument("--quiet", action="store_true")
    p_self.set_defaults(func=cmd_selftest)

    args = parser.parse_args(argv)
    _C.ON = not args.no_color
    args.func(args)


if __name__ == "__main__":
    main()
