#!/usr/bin/env python3
"""
morpher.py — Morpher: morphing gradual entre dos obras MIDI
(versión 1.2).

v1.2 — el morphing respeta la distancia tonal real:
  · La armadura avanza por el CÍRCULO DE QUINTAS. Tonalidades relativas
    (Do mayor / La menor) no se transportan.
  · La melodía emparejada se interpola por GRADOS de la escala intermedia,
    no en semitonos.
  · Los acordes emparejados cambian UNA VOZ CADA VEZ, conservando las notas
    comunes (antes la media de Do y Lam daba Mi mayor).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Dados A.mid y B.mid, genera N pasos intermedios en los que A se transforma
gradualmente en B. A diferencia de style_transfer (transferencia puntual), el
morpher produce una secuencia continua que va de A a B a través de estados
intermedios. Hay dos motores (--engine):

  notes  (defecto, v1.1) — morphing REAL sobre las notas. Toma una ventana de
         --bars compases de A y de B, asigna a cada nota un rango estable
         (agrupado por compás, para que A y B se alternen en bloques musicales)
         y, en cada paso de alfa, conserva de A las notas con rango ≥ alfa y de
         B las de rango < alfa. A se transporta hacia la tónica de B (y B hacia
         la de A) en proporción a alfa, la velocidad media y el tempo se
         interpolan, y se conservan los programas y la percusión (canal 10).
         Los extremos son exactos (alfa 0 y 1). Avisa si un paso pierde más de
         la mitad de las notas esperadas.
  dna    — motor v1.0 (heredado): extrae el ADN de A y de B y regenera cada
         paso desde el ADN interpolado. Sus pasos intermedios quedan casi
         vacíos; se conserva por compatibilidad.

DIMENSIONES DE MORPHING (--dims; todas por defecto):
  pitch · rhythm · harmony · emotion · dynamics · tempo
  El motor notes actúa sobre pitch (transporte), dynamics (velocidad) y tempo;
  el motor dna usa las seis (Pitch/Melodía, Ritmo, Armonía, Emoción
  —tensión/arousal/valencia—, Dinámica y Tempo).

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  Modos de interpolación (--mode):
    linear       — interpolación lineal A→B
    sigmoid      — aceleración en el centro, suave en los extremos (defecto)
    exponential  — cambio lento al principio, rápido al final
    sinusoidal   — A→B→A (ida y vuelta)
    step         — cambio abrupto en el centro
  Motor (--engine): aligned (defecto: emparejamiento óptimo de notas) | notes | dna.
  Ventana de A (--window-align): start (defecto) | end-start. Con end-start se
    toma el FINAL de A y el INICIO de B: pensado para puentes de transición
    entre dos secciones (así lo usa mosaic_composer.py).
  Extremos: por defecto A y B son la ventana de --bars compases; --full-ends
    los copia completos (motor notes); --no-ends hace que --catalog deje fuera
    A y B y contenga solo la transición.

────────────────────────────────────────────────────────────────────────────
Entradas y salidas
────────────────────────────────────────────────────────────────────────────
  Entrada : source_a y source_b (MIDIs).
  Salida  : en --output-dir (defecto ./morph_out), con prefijo --prefix:
    morph_000_A.mid          — extremo A (ventana, o copia completa con --full-ends)
    morph_001_t0.17.mid      — paso intermedio (alfa = 0.17)
    ...
    morph_00N_B.mid          — extremo B
    morph_catalog.mid        — concatenación de los pasos (con --catalog)
    morph_curves.json        — datos de las curvas de morphing (incluye el motor)

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  source_a source_b        MIDIs de origen (posicionales).
  --steps N               Número total de pasos, incluidos A y B (defecto 6; mínimo 2).
  --mode MODE             linear | sigmoid (defecto) | exponential | sinusoidal | step.
  --dims DIM […]          Dimensiones a interpolar (defecto: todas).
  --bars N                Compases por paso (defecto: 8 con el motor notes; con el
                          motor dna, automático desde A y B).
  --engine E              aligned (defecto) | notes (fundido cruzado) | dna.
  --window-align A        start (defecto) | end-start (puentes: final de A → inicio de B).
  --full-ends             A y B se copian completos (motor notes).
  --no-ends               --catalog sin los extremos A y B (solo la transición).
  --seed N                Semilla del reparto de notas entre A y B (defecto 7).
  --catalog               Genera además un MIDI único que concatena los pasos.
  --plot                  Visualiza las curvas de morphing (requiere matplotlib).
  --listen                Reproduce la secuencia al terminar (requiere pygame).
  --play-seconds N        Segundos por paso en la reproducción (defecto 8).
  --output-dir DIR        Carpeta de salida (defecto ./morph_out).
  --prefix NAME           Prefijo de los ficheros de salida (defecto morph).
  --verbose               Informe detallado.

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
source_a       file  io=in ext=mid required  # MIDI fuente A
source_b       file  io=in ext=mid required  # MIDI fuente B
--steps        int   default=6 min=2  # Número total de pasos incluyendo A y B
--mode         enum  default=sigmoid values=linear|sigmoid|exponential|sinusoidal|step
--dims         list  of=enum values=pitch|rhythm|harmony|emotion|dynamics|tempo  # Dimensiones a…
--bars         int   min=0 unit=compases
--catalog      bool  default=false
--plot         bool  default=false
--listen       bool  default=false
--play-seconds int   default=8 unit=s
--output-dir   dir   default=./morph_out io=out
--prefix       str   default=morph
--verbose      bool  default=false
--engine       enum  default=aligned values=aligned|notes|dna  # notes: morphing real sobre notas; dna: motor…
--window-align enum  default=start values=start|end-start  # ventana de A: inicio o final (puentes…
--full-ends    bool  default=false  # A y B se copian completos (motor notes; por defecto son la…
--no-ends      bool  default=false  # --catalog sin los extremos A y B (solo transición)
--seed         int   default=7
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python morpher.py A.mid B.mid
  python morpher.py A.mid B.mid --steps 8
  python morpher.py A.mid B.mid --steps 10 --mode sigmoid
  python morpher.py A.mid B.mid --steps 6 --dims pitch dynamics
  python morpher.py A.mid B.mid --steps 5 --catalog
  python morpher.py A.mid B.mid --steps 8 --plot
  python morpher.py A.mid B.mid --steps 6 --listen

  # Más compases por paso, otra semilla y carpeta/prefijo propios:
  python morpher.py A.mid B.mid --bars 16 --seed 11 --output-dir morph_ab --prefix ab

  # Extremos completos (A y B enteros, no solo la ventana):
  python morpher.py A.mid B.mid --steps 6 --full-ends

  # Puente entre dos secciones: final de A → inicio de B, solo la transición:
  python morpher.py A.mid B.mid --steps 6 --window-align end-start --catalog --no-ends

  # Motor heredado v1.0 (regenera desde el ADN):
  python morpher.py A.mid B.mid --engine dna --steps 6

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
mido, numpy. midi_dna_unified.py (solo el motor dna). matplotlib para --plot y
pygame para --listen (opcionales).
"""

import sys
import os
import json
import argparse
import copy
import shutil
import time
import threading
import tempfile

import numpy as np

try:
    import mido
    from mido import MidiFile, MidiTrack, Message, MetaMessage
    MIDO_OK = True
except ImportError:
    MIDO_OK = False
    print("ERROR: pip install mido")
    sys.exit(1)

import os as _os
_os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')  # sin banner de pygame en stdout
try:
    import pygame
    pygame.init()
    pygame.mixer.init()
    PYGAME_OK = True
except Exception:
    PYGAME_OK = False

try:
    import matplotlib
    matplotlib.use('TkAgg')
    import matplotlib.pyplot as plt
    MATPLOTLIB_OK = True
except ImportError:
    MATPLOTLIB_OK = False

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import midi_dna_unified as dna_mod
    from midi_dna_unified import UnifiedDNA
    DNA_OK = True
except ImportError:
    DNA_OK = False


def _ensure_parent(path):
    """Contrato de la suite: toda salida crea su directorio padre.
    Devuelve `path` sin modificar (solo actúa sobre rutas, no sobre ficheros)."""
    import os as _os
    if isinstance(path, (str, bytes, _os.PathLike)):
        d = _os.path.dirname(_os.path.abspath(_os.fsdecode(path)))
        if d:
            _os.makedirs(d, exist_ok=True)
    return path

# ══════════════════════════════════════════════════════════════════════════════
#  FUNCIONES DE INTERPOLACIÓN
# ══════════════════════════════════════════════════════════════════════════════

def _interp_alpha(t: float, mode: str) -> float:
    """
    Dado t en [0,1], retorna alpha en [0,1] según el modo de interpolación.
    alpha=0 → todo A,  alpha=1 → todo B.
    """
    t = float(np.clip(t, 0, 1))
    if mode == 'linear':
        return t
    elif mode == 'sigmoid':
        # Sigmoide centrada en 0.5
        k = 10.0
        return float(1 / (1 + np.exp(-k * (t - 0.5))))
    elif mode == 'exponential':
        return float(t ** 2)
    elif mode == 'sinusoidal':
        # Va de A a B y vuelve a A
        return float(0.5 - 0.5 * np.cos(np.pi * t))
    elif mode == 'step':
        return 0.0 if t < 0.5 else 1.0
    return t


def lerp(a, b, alpha: float):
    """Interpolación lineal entre dos valores escalares o arrays."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) * (1 - alpha) + float(b) * alpha
    a_arr = np.array(a, dtype=float)
    b_arr = np.array(b, dtype=float)
    if len(a_arr) != len(b_arr):
        # Resamplear al mismo tamaño
        n = max(len(a_arr), len(b_arr))
        a_arr = np.interp(np.linspace(0, 1, n), np.linspace(0, 1, len(a_arr)), a_arr)
        b_arr = np.interp(np.linspace(0, 1, n), np.linspace(0, 1, len(b_arr)), b_arr)
    return (a_arr * (1 - alpha) + b_arr * alpha).tolist()


def lerp_int_list(a: list, b: list, alpha: float) -> list:
    """Interpolación lineal de listas de enteros (notas MIDI)."""
    result = lerp(a, b, alpha)
    return [int(round(x)) for x in result]


def lerp_harmony(prog_a: list, prog_b: list, alpha: float) -> list:
    """Interpolación de progresiones armónicas: mezcla figuras romanas."""
    n = max(len(prog_a), len(prog_b))
    prog_a_ext = (prog_a * (n // max(len(prog_a), 1) + 1))[:n]
    prog_b_ext = (prog_b * (n // max(len(prog_b), 1) + 1))[:n]
    result = []
    for i in range(n):
        fig_a, dur_a = prog_a_ext[i] if isinstance(prog_a_ext[i], tuple) else (prog_a_ext[i], 2.0)
        fig_b, dur_b = prog_b_ext[i] if isinstance(prog_b_ext[i], tuple) else (prog_b_ext[i], 2.0)
        dur = lerp(dur_a, dur_b, alpha)
        # Para la figura: usa A si alpha < 0.5, B si alpha >= 0.5,
        # con probabilidad proporcional a alpha
        if np.random.random() < alpha:
            result.append((fig_b, dur))
        else:
            result.append((fig_a, dur))
    return result


# ══════════════════════════════════════════════════════════════════════════════
#  EXTRACTOR DE DNA SIMPLE (si midi_dna_unified no está disponible)
# ══════════════════════════════════════════════════════════════════════════════

class SimpleDNA:
    """ADN musical extraído directamente de un MIDI sin depender de UnifiedDNA."""
    def __init__(self, path: str):
        self.path      = path
        self.name      = os.path.basename(path)
        self.notes     = []       # [(pitch, velocity, start_tick, dur_ticks)]
        self.tempo     = 500000   # microsegundos por beat (= 120 BPM)
        self.ticks_per_beat = 480
        self.time_sig  = (4, 4)
        self.n_bars    = 0

    def extract(self) -> bool:
        if not MIDO_OK:
            return False
        try:
            mid = MidiFile(self.path)
            self.ticks_per_beat = mid.ticks_per_beat
            abs_time = 0
            active_notes = {}
            self.notes = []

            for msg in mido.merge_tracks(mid.tracks):
                abs_time += msg.time
                if msg.type == 'set_tempo':
                    self.tempo = msg.tempo
                elif msg.type == 'note_on' and msg.velocity > 0:
                    active_notes[(msg.channel, msg.note)] = (msg.velocity, abs_time)
                elif msg.type in ('note_off', 'note_on') and \
                     (msg.velocity == 0 or msg.type == 'note_off'):
                    key = (msg.channel, msg.note)
                    if key in active_notes:
                        vel, start = active_notes.pop(key)
                        dur = abs_time - start
                        self.notes.append((msg.note, vel, start, max(dur, 1)))

            # Estimar n_bars
            if self.notes:
                last_tick = max(n[2] + n[3] for n in self.notes)
                beats_per_bar = self.time_sig[0]
                total_beats = last_tick / self.ticks_per_beat
                self.n_bars = max(1, int(total_beats / beats_per_bar))

            return bool(self.notes)
        except Exception as e:
            print(f"  ERROR extrayendo {self.path}: {e}")
            return False


# ══════════════════════════════════════════════════════════════════════════════
#  MORPHING DNA
# ══════════════════════════════════════════════════════════════════════════════

class MorphedDNA:
    """
    Representa un estado intermedio entre dos DNAs (A y B) a alpha dado.
    Puede generar el MIDI correspondiente.
    """
    def __init__(self, dna_a, dna_b, alpha: float, dims: list, n_bars: int = None):
        self.alpha  = alpha
        self.dims   = dims
        self.n_bars = n_bars

        # Copiar A como base
        self.tempo          = _interp_attr(dna_a, dna_b, 'tempo_bpm' if DNA_OK else 'tempo',
                                            alpha, 'tempo' in dims)
        self.pitch_sequence = _interp_list_attr(dna_a, dna_b, 'pitch_sequence',
                                                  alpha, 'pitch' in dims)
        self.durations      = _interp_list_attr(dna_a, dna_b, 'durations',
                                                  alpha, 'rhythm' in dims)
        self.tension_curve  = _interp_list_attr(dna_a, dna_b, 'tension_curve',
                                                  alpha, 'emotion' in dims)
        self.velocity_base  = _interp_attr(dna_a, dna_b,
                                            'dynamics_mean' if DNA_OK else 'velocity_base',
                                            alpha, 'dynamics' in dims)
        # Armonía
        if DNA_OK and 'harmony' in dims:
            prog_a = getattr(dna_a, 'harmony_prog', [('I', 2.0)])
            prog_b = getattr(dna_b, 'harmony_prog', [('I', 2.0)])
            self.harmony_prog = lerp_harmony(prog_a, prog_b, alpha)
        elif DNA_OK:
            self.harmony_prog = getattr(dna_a, 'harmony_prog', [('I', 2.0)])
        else:
            self.harmony_prog = [('I', 2.0)]

        # DNA original para generación completa
        self._dna_a = dna_a
        self._dna_b = dna_b

    def write_midi(self, path: str) -> bool:
        """Genera el MIDI para este estado interpolado."""
        if DNA_OK:
            return self._write_via_dna(path)
        return self._write_direct(path)

    def _write_direct(self, path: str) -> bool:
        """Escritura directa interpolando notas y tiempos."""
        a, b = self._dna_a, self._dna_b
        alpha = self.alpha

        notes_a = [(n, v, s, d) for n, v, s, d in a.notes] if hasattr(a, 'notes') else []
        notes_b = [(n, v, s, d) for n, v, s, d in b.notes] if hasattr(b, 'notes') else []

        if not notes_a and not notes_b:
            return False

        tpb = a.ticks_per_beat if hasattr(a, 'ticks_per_beat') else 480
        tempo_a = a.tempo if hasattr(a, 'tempo') else 500000
        tempo_b = b.tempo if hasattr(b, 'tempo') else 500000
        tempo   = int(lerp(tempo_a, tempo_b, alpha))

        # Limitar a n_bars
        n_bars = self.n_bars or max(a.n_bars if hasattr(a,'n_bars') else 8,
                                     b.n_bars if hasattr(b,'n_bars') else 8)
        max_ticks = n_bars * a.time_sig[0] * tpb if hasattr(a,'time_sig') else n_bars * 4 * tpb

        # Emparejamiento MUSICAL (antes: nota i de A con nota i de B, repitiendo la
        # lista corta, lo que interpolaba notas sin relación alguna).
        ba = [(s_ / tpb, d_ / tpb, n_, v_, 0) for n_, v_, s_, d_ in notes_a]
        bb_ = [(s_ / tpb, d_ / tpb, n_, v_, 0) for n_, v_, s_, d_ in notes_b]
        pairs, free_a, free_b = _align_pairs(ba, bb_, 4.0)
        rng = np.random.default_rng(7)
        ra, rb = rng.random(len(ba)), rng.random(len(bb_))
        merged = []
        for i, j in pairs:
            na, va, sa, da = notes_a[i]
            nb, vb, sb, db = notes_b[j]
            merged.append((lerp(na, nb, alpha), lerp(va, vb, alpha),
                           lerp(sa, sb, alpha), lerp(da, db, alpha)))
        merged += [notes_a[i] for i in free_a if ra[i] >= alpha]   # A se desvanece
        merged += [notes_b[j] for j in free_b if rb[j] < alpha]     # B aparece
        n = len(merged)

        mid   = MidiFile(ticks_per_beat=tpb)
        track = MidiTrack()
        mid.tracks.append(track)
        track.append(MetaMessage('set_tempo', tempo=tempo, time=0))

        events = []
        for (note, vel, start, dur) in merged:
            note, vel = int(round(note)), int(round(vel))
            start, dur = int(round(start)), int(round(dur))

            note  = int(np.clip(note, 21, 108))
            vel   = int(np.clip(vel, 10, 120))
            start = max(0, start)
            dur   = max(1, dur)

            if start >= max_ticks:
                continue

            events.append(('on',  start,       note, vel))
            events.append(('off', start + dur, note, 0))

        events.sort(key=lambda x: x[1])

        prev_tick = 0
        for ev_type, tick, note, vel in events:
            delta = tick - prev_tick
            if ev_type == 'on':
                track.append(Message('note_on',  note=note, velocity=vel,  time=delta))
            else:
                track.append(Message('note_off', note=note, velocity=0,    time=delta))
            prev_tick = tick

        try:
            mid.save(_ensure_parent(path))
            return True
        except Exception as e:
            print(f"  ERROR guardando {path}: {e}")
            return False

    def _write_via_dna(self, path: str) -> bool:
        """Generación completa usando midi_dna_unified."""
        try:
            # Crear un DNA sintético con atributos interpolados
            synth_dna = copy.deepcopy(self._dna_a)

            if 'pitch' in self.dims and self.pitch_sequence:
                synth_dna.pitch_sequence = lerp_int_list(
                    self._dna_a.pitch_sequence or [60],
                    self._dna_b.pitch_sequence or [60],
                    self.alpha)

            if 'rhythm' in self.dims and self.durations:
                synth_dna.durations = lerp(
                    self._dna_a.durations or [1.0],
                    self._dna_b.durations or [1.0],
                    self.alpha)

            if 'emotion' in self.dims:
                for curve in ['tension_curve','arousal_curve','valence_curve','activity_curve']:
                    ca = getattr(self._dna_a, curve, [0.5])
                    cb = getattr(self._dna_b, curve, [0.5])
                    setattr(synth_dna, curve, lerp(ca, cb, self.alpha))

            if 'harmony' in self.dims:
                synth_dna.harmony_prog = self.harmony_prog

            if 'dynamics' in self.dims:
                synth_dna.dynamics_mean = int(lerp(
                    self._dna_a.dynamics_mean, self._dna_b.dynamics_mean, self.alpha))

            if 'tempo' in self.dims:
                synth_dna.tempo_bpm = float(lerp(
                    self._dna_a.tempo_bpm, self._dna_b.tempo_bpm, self.alpha))

            n_bars = self.n_bars or max(8, self._dna_a.n_bars if hasattr(self._dna_a,'n_bars') else 8)

            try:
                from midi_dna_unified import generate_midi_from_dna
                generate_midi_from_dna(synth_dna, n_bars, path, verbose=False)
                return True
            except Exception:
                pass

            # Fallback: escribir directamente desde pitch_sequence
            return self._write_from_sequence(synth_dna, path, n_bars)

        except Exception as e:
            print(f"  ERROR _write_via_dna: {e}")
            return False

    def _write_from_sequence(self, dna, path: str, n_bars: int) -> bool:
        """Fallback: escribe MIDI simple desde pitch_sequence y durations."""
        tpb = 480
        tempo = int(mido.bpm2tempo(getattr(dna, 'tempo_bpm', 120)))
        mid   = MidiFile(ticks_per_beat=tpb)
        track = MidiTrack()
        mid.tracks.append(track)
        track.append(MetaMessage('set_tempo', tempo=tempo, time=0))

        notes = getattr(dna, 'pitch_sequence', [60, 62, 64, 65, 67])
        durs  = getattr(dna, 'durations', [1.0] * len(notes))
        vel_base = getattr(dna, 'dynamics_mean', 72)

        max_events = n_bars * 4
        for i in range(max_events):
            idx   = i % len(notes)
            note  = int(np.clip(notes[idx], 21, 108))
            dur_b = float(durs[idx % len(durs)])
            dur_t = int(dur_b * tpb)
            vel   = int(np.clip(vel_base + np.random.randint(-10, 10), 20, 120))
            track.append(Message('note_on',  note=note, velocity=vel, time=0))
            track.append(Message('note_off', note=note, velocity=0,   time=dur_t))

        try:
            mid.save(_ensure_parent(path))
            return True
        except Exception as e:
            print(f"  ERROR write_from_sequence: {e}")
            return False


# Helpers para interpolación de atributos de DNA

def _interp_attr(dna_a, dna_b, attr: str, alpha: float, do_interp: bool):
    a_val = getattr(dna_a, attr, None)
    b_val = getattr(dna_b, attr, None)
    if a_val is None:
        return b_val
    if b_val is None or not do_interp:
        return a_val
    return lerp(a_val, b_val, alpha)


def _interp_list_attr(dna_a, dna_b, attr: str, alpha: float, do_interp: bool):
    a_val = getattr(dna_a, attr, [])
    b_val = getattr(dna_b, attr, [])
    if not a_val:
        return b_val
    if not b_val or not do_interp:
        return a_val
    return lerp(a_val, b_val, alpha)


# ══════════════════════════════════════════════════════════════════════════════
#  PIPELINE DE MORPHING
# ══════════════════════════════════════════════════════════════════════════════

ALL_DIMS = ['pitch', 'rhythm', 'harmony', 'emotion', 'dynamics', 'tempo']


def run_morph(path_a: str, path_b: str, args) -> list:
    """
    Ejecuta el morphing y devuelve la lista de paths generados.
    """
    steps       = args.steps
    mode        = args.mode
    dims        = args.dims or ALL_DIMS
    n_bars      = args.bars
    output_dir  = args.output_dir
    prefix      = args.prefix
    verbose     = args.verbose

    os.makedirs(output_dir, exist_ok=True)

    print()
    print("╔══════════════════════════════════════════════════════════════╗")
    print(f"║  MORPHER v1.0 — {steps} pasos | modo: {mode:<26}║")
    print(f"║  A: {os.path.basename(path_a)[:52]:<52}║")
    print(f"║  B: {os.path.basename(path_b)[:52]:<52}║")
    print(f"║  Dims: {', '.join(dims):<55}║")
    print("╚══════════════════════════════════════════════════════════════╝")
    print()

    # Extraer DNAs
    print("  Extrayendo DNA de A...")
    if DNA_OK:
        dna_a = UnifiedDNA(path_a)
        dna_a.extract(verbose=verbose)
    else:
        dna_a = SimpleDNA(path_a)
        dna_a.extract()

    print("  Extrayendo DNA de B...")
    if DNA_OK:
        dna_b = UnifiedDNA(path_b)
        dna_b.extract(verbose=verbose)
    else:
        dna_b = SimpleDNA(path_b)
        dna_b.extract()

    # Determinar n_bars
    if n_bars is None:
        bars_a = getattr(dna_a, 'n_bars', 8) or 8
        bars_b = getattr(dna_b, 'n_bars', 8) or 8
        n_bars = max(bars_a, bars_b)
        if verbose:
            print(f"  n_bars auto: {n_bars} (A={bars_a}, B={bars_b})")

    # Generar alphas según modo
    t_values = np.linspace(0, 1, steps)
    alphas   = [_interp_alpha(t, mode) for t in t_values]

    output_paths = []
    morph_data   = []

    for i, (t, alpha) in enumerate(zip(t_values, alphas)):
        is_a = (i == 0)
        is_b = (i == steps - 1)

        if is_a:
            fname  = os.path.join(output_dir, f"{prefix}_{i:03d}_A.mid")
            label  = "A (original)"
            shutil.copy(path_a, fname)
            success = True
        elif is_b:
            fname  = os.path.join(output_dir, f"{prefix}_{i:03d}_B.mid")
            label  = "B (original)"
            shutil.copy(path_b, fname)
            success = True
        else:
            fname  = os.path.join(output_dir, f"{prefix}_{i:03d}_t{alpha:.2f}.mid")
            label  = f"t={t:.2f} α={alpha:.2f}"
            morphed = MorphedDNA(dna_a, dna_b, alpha, dims, n_bars)
            success = morphed.write_midi(fname)

        if success:
            output_paths.append(fname)
            morph_data.append({'step': i, 't': float(t), 'alpha': float(alpha),
                                'file': fname, 'label': label})
            print(f"  [{i+1:02d}/{steps}] {label} → {os.path.basename(fname)}")
        else:
            print(f"  [{i+1:02d}/{steps}] ERROR generando {fname}")

    # Guardar catálogo de datos
    curves_path = os.path.join(output_dir, f"{prefix}_curves.json")
    with open(curves_path, 'w') as f:
        json.dump({'steps': morph_data, 'dims': dims, 'mode': mode,
                   'n_bars': n_bars, 'source_a': path_a, 'source_b': path_b},
                  f, indent=2)
    print(f"\n  Datos guardados: {curves_path}")

    # Catálogo MIDI
    if args.catalog:
        cat_path = os.path.join(output_dir, f"{prefix}_catalog.mid")
        _build_catalog(output_paths, cat_path)
        print(f"  Catálogo MIDI: {cat_path}")

    # Plot
    if args.plot and MATPLOTLIB_OK:
        _plot_morph(morph_data, dna_a, dna_b, alphas, dims)

    # Reproducir
    if args.listen and PYGAME_OK:
        _listen_morph(output_paths, getattr(args, 'play_seconds', 8))

    return output_paths



# ══════════════════════════════════════════════════════════════════════════════
#  MOTOR POR NOTAS (v1.1) — morphing gradual real
# ══════════════════════════════════════════════════════════════════════════════
# El motor «dna» original regeneraba cada paso intermedio desde el ADN
# interpolado y producía ~32 notas por paso frente a cientos/miles de A y B
# (no había gradualidad: salto A → casi vacío → B). El motor «notes» trabaja
# sobre las notas reales de ventanas alineadas de A y B:
#   · tonalidad: A se transpone hacia la tonalidad de B (alpha·d) y B hacia la
#     de A (-(1-alpha)·d); ambas coinciden en la tonalidad intermedia;
#   · densidad: cada nota de A se conserva con prob. (1-alpha) y cada nota de B
#     con prob. alpha (rangos estables, agrupados por compás), de modo que el
#     nº de notas pasa gradualmente de nA a nB;
#   · dinámica y tempo se interpolan; instrumentos/canales de cada fuente se
#     conservan (A se desvanece, B aparece).

_KMAJ = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
_KMIN = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]


def _read_notes(path: str) -> dict:
    """Notas (en negras), programas por canal, tempo, compás y tónica estimada."""
    mid = MidiFile(path)
    tpb = mid.ticks_per_beat or 480
    tempo, bar_beats = 500000, 4.0
    got_tempo = got_ts = False
    notes, programs, pending = [], {}, {}
    for tr in mid.tracks:
        t = 0
        for msg in tr:
            t += msg.time
            if msg.type == 'set_tempo' and not got_tempo:
                tempo, got_tempo = msg.tempo, True
            elif msg.type == 'time_signature' and not got_ts:
                bb = msg.numerator * 4.0 / msg.denominator
                # compases declarados absurdos (1/4, 1/8…) se tratan como 4/4
                bar_beats = bb if 2 <= bb <= 7 else 4.0
                got_ts = True
            elif msg.type == 'program_change':
                programs.setdefault(msg.channel, msg.program)
            elif msg.type == 'note_on' and msg.velocity > 0:
                pending.setdefault((msg.channel, msg.note), []).append((t, msg.velocity))
            elif msg.type in ('note_off', 'note_on'):
                lst = pending.get((msg.channel, msg.note))
                if lst:
                    t0, v = lst.pop(0)
                    notes.append((t0 / tpb, max(t - t0, 1) / tpb, msg.note, v, msg.channel))
    notes.sort()
    total = max((n[0] + n[1] for n in notes), default=0.0)
    h = np.zeros(12)
    for st, du, p, v, ch in notes:
        if ch != 9:
            h[p % 12] += du
    tonic, mode, best = 0, 'major', -2.0
    if h.sum() > 0:
        for r in range(12):
            for md, prof in (('major', _KMAJ), ('minor', _KMIN)):
                c = np.corrcoef(h, np.roll(prof, r))[0, 1]
                if c == c and c > best:
                    best, tonic, mode = c, r, md
    return dict(path=path, notes=notes, programs=programs, tempo=tempo,
                bar_beats=bar_beats, total_beats=total, tonic=tonic, mode=mode)


def _window_notes(info: dict, n_bars: int, align: str) -> dict:
    """Ventana de n_bars compases (al inicio, o al final si align='end')."""
    bb = info['bar_beats']
    tot_bars = max(1, int(np.ceil(info['total_beats'] / bb - 1e-9)))
    n = max(1, min(n_bars, tot_bars))
    start_bar = (tot_bars - n) if align == 'end' else 0
    s, e = start_bar * bb, (start_bar + n) * bb
    ws = []
    for st, du, p, v, ch in info['notes']:
        if s <= st < e:
            ws.append((st - s, min(du, e - st), p, v, ch))
    out = dict(info)
    out['notes'] = ws
    out['win_beats'] = e - s
    out['n_bars'] = n
    return out


def _stable_ranks(notes: list, bar_beats: float, seed: int) -> np.ndarray:
    """Rango uniforme en (0,1) por nota, agrupado por compás (60 % compás,
    40 % nota) para que A y B se alternen en bloques musicales."""
    rng = np.random.default_rng(seed)
    n = len(notes)
    if n == 0:
        return np.zeros(0)
    bar_idx = np.array([int(nt[0] // bar_beats) for nt in notes])
    bar_rand = {b: rng.random() for b in set(bar_idx.tolist())}
    raw = 0.6 * np.array([bar_rand[b] for b in bar_idx]) + 0.4 * rng.random(n)
    order = np.argsort(np.argsort(raw))
    return (order + 0.5) / n



def _align_pairs(notes_a: list, notes_b: list, bar_beats: float, key_shift: int = 0,
                 t_tol: float = 0.5, max_cost: float = 2.0):
    """
    Emparejamiento musical de notas de A y B (corrige el emparejamiento por
    índice / por azar). Dentro de cada compás se resuelve una asignación óptima
    (húngaro) con coste  |Δataque|/t_tol + |Δaltura|/7  tras llevar B a la tonalidad
    de A (key_shift = diferencia de tónicas). La percusión solo se empareja con
    percusión de la misma altura. Devuelve (pares, sueltas_A, sueltas_B) con
    índices sobre notes_a / notes_b; las notas son tuplas (inicio, dur, altura, vel, canal).
    """
    try:
        from scipy.optimize import linear_sum_assignment
    except Exception:
        linear_sum_assignment = None
    by_a, by_b = {}, {}
    for i, n in enumerate(notes_a):
        by_a.setdefault(int(n[0] // bar_beats), []).append(i)
    for j, n in enumerate(notes_b):
        by_b.setdefault(int(n[0] // bar_beats), []).append(j)
    pairs, used_a, used_b = [], set(), set()
    BIG = 1e6
    for bar in sorted(set(by_a) & set(by_b)):
        ia, ib = by_a[bar], by_b[bar]
        C = np.full((len(ia), len(ib)), BIG)
        for x, i in enumerate(ia):
            sa, _, pa, _, ca = notes_a[i]
            for y, j in enumerate(ib):
                sb, _, pb, _, cb = notes_b[j]
                if (ca == 9) != (cb == 9):
                    continue
                if ca == 9:
                    if pa != pb:
                        continue
                    dp = 0.0
                else:
                    dp = abs((pb - key_shift) - pa)
                c = abs(sa - sb) / t_tol + dp / 7.0
                if c <= max_cost:
                    C[x, y] = c
        if linear_sum_assignment is not None:
            rows, cols = linear_sum_assignment(C)
            cand = [(x, y) for x, y in zip(rows, cols) if C[x, y] < BIG]
        else:                                    # respaldo voraz por coste creciente
            order = sorted(((C[x, y], x, y) for x in range(len(ia)) for y in range(len(ib))
                            if C[x, y] < BIG))
            ux, uy, cand = set(), set(), []
            for _, x, y in order:
                if x not in ux and y not in uy:
                    ux.add(x); uy.add(y); cand.append((x, y))
        for x, y in cand:
            pairs.append((ia[x], ib[y])); used_a.add(ia[x]); used_b.add(ib[y])
    free_a = [i for i in range(len(notes_a)) if i not in used_a]
    free_b = [j for j in range(len(notes_b)) if j not in used_b]
    return pairs, free_a, free_b


_MAJOR_STEPS = (0, 2, 4, 5, 7, 9, 11)


def _fifth_shifts(wa: dict, wb: dict, alpha: float):
    """(shift_a, shift_b, armadura intermedia) recorriendo el círculo de quintas."""
    def signature(w):
        return (w['tonic'] + (3 if w['mode'] == 'minor' else 0)) % 12
    def semis(fifths):
        return (7 * fifths + 6) % 12 - 6
    sa, sb = signature(wa), signature(wb)
    d = ((sb * 7 - sa * 7) + 6) % 12 - 6
    k = int(np.floor(alpha * d + 0.5)) if d >= 0 else -int(np.floor(-alpha * d + 0.5))
    shift_a, shift_b = semis(k), semis(k - d)
    return shift_a, shift_b, (sa + shift_a) % 12


def _lerp_degree(pa: int, pb: int, alpha: float, sig: int) -> int:
    """Interpola entre dos alturas por grados de la escala de armadura `sig`."""
    def degree(p):
        rel = p - sig
        octave, pc = divmod(rel, 12)
        return 7 * octave + max(i for i, st in enumerate(_MAJOR_STEPS) if st <= pc)
    da, db = degree(pa), degree(pb)
    d = int(np.floor((1 - alpha) * da + alpha * db + 0.5))
    if d == da and alpha < 0.5:
        return pa
    if d == db and alpha >= 0.5:
        return pb
    octave, step = divmod(d, 7)
    return int(np.clip(sig + 12 * octave + _MAJOR_STEPS[step], 0, 127))


def _morph_chord(a: list, b: list, alpha: float) -> list:
    """Conducción parsimoniosa: cambia las voces de A a las de B de una en una,
    empezando por las que menos se mueven. Las notas comunes no cambian."""
    def pc_dist(x, y):
        return min((x - y) % 12, (y - x) % 12)
    free, match = list(range(len(b))), {}
    for dist, i, j in sorted((pc_dist(x, y), i, j) for i, x in enumerate(a) for j, y in enumerate(b)):
        if i not in match and j in free:
            match[i] = j
            free.remove(j)
    changed = sorted((i for i in match if a[i] % 12 != b[match[i]] % 12),
                     key=lambda i: (pc_dist(a[i], b[match[i]]), a[i]))
    switched = set(changed[:int(np.floor(alpha * len(changed) + 0.5))])
    out = []
    for i, x in enumerate(a):
        if i not in match or (i in changed and i not in switched):
            out.append(x)
            continue
        y = b[match[i]]
        target = (1 - alpha) * x + alpha * y
        out.append(int(np.clip(y + 12 * round((target - y) / 12), 0, 127)))
    return out


def _paired_pitches(wa: dict, wb: dict, pairs: list, alpha: float,
                    shift_a: int, shift_b: int, sig: int) -> dict:
    """{índice en A: altura del paso intermedio} para las notas emparejadas."""
    groups = {}
    for i, j in pairs:
        start, _, _, _, channel = wa['notes'][i]
        if channel != 9:
            groups.setdefault((round(start * 4), channel), []).append((i, j))
    result = {}
    for members in groups.values():
        a = [wa['notes'][i][2] + shift_a for i, _ in members]
        b = [wb['notes'][j][2] + shift_b for _, j in members]
        if len(members) == 1:
            pitches = [_lerp_degree(a[0], b[0], alpha, sig)]
        else:
            pitches = _morph_chord(a, b, alpha)
        for (i, _), p in zip(members, pitches):
            result[i] = int(np.clip(p, 0, 127))
    return result


def _write_notes_state(wa: dict, wb: dict, alpha: float, dims: list,
                       path: str, seed: int = 7, aligned=None) -> int:
    """Escribe el paso intermedio de alpha y devuelve el nº de notas."""
    tpb = 480
    bb = wa['bar_beats']
    win = max(wa['win_beats'], wb['win_beats'])
    do_p = 'pitch' in dims
    shift_a, shift_b, sig = _fifth_shifts(wa, wb, alpha) if do_p else (0, 0, 0)
    do_d = 'dynamics' in dims
    va = np.mean([n[3] for n in wa['notes']]) if wa['notes'] else 64
    vb = np.mean([n[3] for n in wb['notes']]) if wb['notes'] else 64
    vt = (1 - alpha) * va + alpha * vb
    tempo = int(round((1 - alpha) * wa['tempo'] + alpha * wb['tempo'])) \
        if 'tempo' in dims else wa['tempo']

    ra = _stable_ranks(wa['notes'], bb, seed)
    rb = _stable_ranks(wb['notes'], bb, seed + 1)
    ev = {}   # (tag, canal) -> [(start, end, pitch, vel)]
    count = 0
    if aligned is not None:
        pairs, free_a, free_b = aligned
        free = {'A': set(free_a), 'B': set(free_b)}
        # notas emparejadas: A se TRANSFORMA en B (ataque, duración, altura y
        # velocidad interpolados); el instrumento cambia a mitad del camino
        morphed = _paired_pitches(wa, wb, pairs, alpha, shift_a, shift_b, sig) if do_p else {}
        for i, j in pairs:
            sa_, da_, pa_, v_a, ca_ = wa['notes'][i]
            sb_, db_, pb_, v_b, cb_ = wb['notes'][j]
            st = (1 - alpha) * sa_ + alpha * sb_
            du = (1 - alpha) * da_ + alpha * db_
            tag, ch = ('A', ca_) if alpha < 0.5 else ('B', cb_)
            if ca_ == 9:
                pp = pa_
            else:
                pp = morphed.get(i, pa_ if alpha < 0.5 else pb_)
            vv0 = (1 - alpha) * v_a + alpha * v_b
            vv = int(np.clip(vv0, 1, 127))
            ev.setdefault((tag, ch), []).append(
                (int(round(st * tpb)), int(round((st + du) * tpb)), pp, vv))
            count += 1
    else:
        free = None
    for tag, w, rk, keep, shift, vsrc in (
            ('A', wa, ra, lambda r: r >= alpha, shift_a, va),
            ('B', wb, rb, lambda r: r < alpha, shift_b, vb)):
        for idx, ((st, du, p, v, ch), r) in enumerate(zip(w['notes'], rk)):
            if free is not None and idx not in free[tag]:
                continue                      # ya tratada como nota emparejada
            if not keep(r):
                continue
            pp = p if ch == 9 else int(np.clip(p + shift, 0, 127))
            vv = int(np.clip(v * (vt / max(vsrc, 1)), 1, 127)) if do_d else v
            ev.setdefault((tag, ch), []).append(
                (int(round(st * tpb)), int(round((st + du) * tpb)), pp, vv))
            count += 1

    mid = MidiFile(ticks_per_beat=tpb)
    master = MidiTrack()
    master.append(MetaMessage('track_name', name='Morph', time=0))
    master.append(MetaMessage('set_tempo', tempo=tempo, time=0))
    num = int(round(bb))
    if abs(bb - num) < 1e-6:
        master.append(MetaMessage('time_signature', numerator=num, denominator=4, time=0))
    master.append(MetaMessage('end_of_track', time=int(win * tpb)))
    mid.tracks.append(master)
    # las pistas de B no comparten canal con las de A (programa y note_off propios)
    used_a = {c for (t_, c) in ev if t_ == 'A'}
    free_ch = [c for c in range(16) if c != 9 and c not in used_a
               and ('B', c) not in ev]
    out_ch = {}
    for (tag, c) in sorted(ev):
        if tag == 'B' and c != 9 and c in used_a and free_ch:
            out_ch[(tag, c)] = free_ch.pop(0)
    for (tag, ch), lst in sorted(ev.items()):
        dst = out_ch.get((tag, ch), ch)
        tr = MidiTrack()
        tr.append(MetaMessage('track_name', name=f'{tag}.ch{ch + 1}', time=0))
        src = wa if tag == 'A' else wb
        if ch != 9 and ch in src['programs']:
            tr.append(Message('program_change', channel=dst, program=src['programs'][ch], time=0))
        evs = []
        for a, b_, p, v in lst:
            evs.append((a, 1, p, v))
            evs.append((max(b_, a + 1), 0, p, 0))
        evs.sort(key=lambda e: (e[0], e[1]))   # note_off antes que note_on
        prev = 0
        for tk, on, p, v in evs:
            tr.append(Message('note_on' if on else 'note_off', channel=dst, note=p,
                              velocity=v, time=tk - prev))
            prev = tk
        mid.tracks.append(tr)
    mid.save(_ensure_parent(path))
    return count


def run_morph_notes(path_a: str, path_b: str, args) -> list:
    steps, mode = args.steps, args.mode
    dims = args.dims or ALL_DIMS
    n_bars = args.bars or 8
    os.makedirs(args.output_dir, exist_ok=True)
    print(f"\n  MORPHER v1.1 (motor notes) — {steps} pasos | modo {mode} | {n_bars} compases/paso")
    ia, ib = _read_notes(path_a), _read_notes(path_b)
    if not ia['notes'] or not ib['notes']:
        print("  ERROR: alguna fuente no tiene notas.")
        return []
    align = getattr(args, 'window_align', 'start')
    wa = _window_notes(ia, n_bars, 'end' if align == 'end-start' else 'start')
    wb = _window_notes(ib, n_bars, 'start')
    print(f"  A: {PITCH_NAMES_M[ia['tonic']]} {ia['mode']} · {len(wa['notes'])} notas en ventana "
          f"({len(ia['notes'])} totales)")
    print(f"  B: {PITCH_NAMES_M[ib['tonic']]} {ib['mode']} · {len(wb['notes'])} notas en ventana "
          f"({len(ib['notes'])} totales)")
    aligned = None
    if getattr(args, 'engine', 'aligned') == 'aligned':
        d_key = (wb['tonic'] - wa['tonic'] + 6) % 12 - 6
        aligned = _align_pairs(wa['notes'], wb['notes'], wa['bar_beats'], d_key)
        print(f"  Alineación: {len(aligned[0])} pares A↔B · {len(aligned[1])} notas solo de A · "
              f"{len(aligned[2])} solo de B")
    t_values = np.linspace(0, 1, steps)
    alphas = [_interp_alpha(t, mode) for t in t_values]
    alphas[0], alphas[-1] = 0.0, 1.0      # extremos exactos (la sigmoide no llega a 0/1)
    seed = getattr(args, 'seed', 7)
    paths, data, counts = [], [], []
    for i, (t, alpha) in enumerate(zip(t_values, alphas)):
        if i == 0 and getattr(args, 'full_ends', False):
            fname = os.path.join(args.output_dir, f"{args.prefix}_{i:03d}_A.mid")
            shutil.copy(path_a, fname); cnt = len(ia['notes']); label = "A (original completo)"
        elif i == steps - 1 and getattr(args, 'full_ends', False):
            fname = os.path.join(args.output_dir, f"{args.prefix}_{i:03d}_B.mid")
            shutil.copy(path_b, fname); cnt = len(ib['notes']); label = "B (original completo)"
        else:
            tag = 'A' if i == 0 else ('B' if i == steps - 1 else f"t{alpha:.2f}")
            fname = os.path.join(args.output_dir, f"{args.prefix}_{i:03d}_{tag}.mid")
            cnt = _write_notes_state(wa, wb, float(alpha), dims, fname, seed, aligned)
            label = f"t={t:.2f} α={alpha:.2f}"
        expected = (1 - alpha) * len(wa['notes']) + alpha * len(wb['notes'])
        flag = ""
        if 0 < i < steps - 1 and expected > 0 and cnt < 0.5 * expected:
            flag = "  [AVISO: el paso pierde >50 % de las notas esperadas]"
        paths.append(fname); counts.append(cnt)
        data.append({'step': i, 't': float(t), 'alpha': float(alpha), 'file': fname,
                     'label': label, 'notes': cnt})
        print(f"  [{i+1:02d}/{steps}] {label} → {os.path.basename(fname)}  ({cnt} notas){flag}")
    curves = os.path.join(args.output_dir, f"{args.prefix}_curves.json")
    with open(curves, 'w') as f:
        json.dump({'steps': data, 'dims': dims, 'mode': mode, 'engine': getattr(args, 'engine', 'aligned'),
                   'n_bars': n_bars, 'source_a': path_a, 'source_b': path_b}, f, indent=2)
    print(f"\n  Datos guardados: {curves}")
    if args.catalog:
        cat = os.path.join(args.output_dir, f"{args.prefix}_catalog.mid")
        sel = paths[1:-1] if getattr(args, 'no_ends', False) and len(paths) > 2 else paths
        _build_catalog(sel, cat)
        print(f"  Catálogo MIDI: {cat}")
    return paths


PITCH_NAMES_M = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']


def _build_catalog(midi_paths: list, output_path: str):
    """Concatena todos los MIDIs en uno."""
    if not MIDO_OK or not midi_paths:
        return
    try:
        catalog = MidiFile()
        tpb = 480
        track = MidiTrack()
        catalog.tracks.append(track)
        catalog.ticks_per_beat = tpb

        for midi_path in midi_paths:
            try:
                mid = MidiFile(midi_path)
                # v1.1: reescalar los ticks si la resolución difiere de 480
                ratio = tpb / (mid.ticks_per_beat or tpb)
                for msg in mido.merge_tracks(mid.tracks):
                    if not msg.is_meta or msg.type == 'set_tempo':
                        track.append(msg.copy(time=int(round(msg.time * ratio))))
                # Silencio breve entre secciones
                track.append(Message('note_off', note=60, velocity=0, time=tpb))
            except Exception as e:
                print(f"  [catalog] Error con {midi_path}: {e}")

        track.append(MetaMessage('end_of_track', time=0))
        catalog.save(_ensure_parent(output_path))
    except Exception as e:
        print(f"  ERROR construyendo catálogo: {e}")


def _plot_morph(morph_data: list, dna_a, dna_b, alphas: list, dims: list):
    """Visualiza las curvas de morphing."""
    fig, axes = plt.subplots(len(dims), 1, figsize=(14, 2.5 * len(dims)))
    fig.patch.set_facecolor('#0d1117')
    if len(dims) == 1:
        axes = [axes]

    steps = len(morph_data)
    xs    = [d['alpha'] for d in morph_data]

    curve_attrs = {
        'pitch':    ('pitch_sequence', 'Pitch medio', lambda v: np.mean(v) if v else 60),
        'rhythm':   ('durations',      'Duración media', lambda v: np.mean(v) if v else 1.0),
        'harmony':  ('harmony_complexity', 'Complejidad armónica', lambda v: v),
        'emotion':  ('tension_curve',  'Tensión media', lambda v: np.mean(v) if v else 0.5),
        'dynamics': ('dynamics_mean',  'Dinámica media', lambda v: v),
        'tempo':    ('tempo_bpm',       'Tempo (BPM)',   lambda v: v),
    }

    for ax, dim in zip(axes, dims):
        ax.set_facecolor('#161b22')
        if dim in curve_attrs:
            attr, label, extract = curve_attrs[dim]
            try:
                val_a = extract(getattr(dna_a, attr, None) or 0)
                val_b = extract(getattr(dna_b, attr, None) or 0)
                ys_linear  = [lerp(val_a, val_b, a) for a in alphas]
                ys_actual  = [lerp(val_a, val_b, _interp_alpha(a, 'sigmoid')) for a in alphas]
                ax.plot(xs, ys_linear, '--', color='#444', linewidth=1, label='lineal')
                ax.plot(xs, ys_actual, color='#3b82f6', linewidth=2, label='actual')
                ax.axhline(val_a, color='#22c55e', linestyle=':', alpha=0.5, linewidth=1)
                ax.axhline(val_b, color='#f97316', linestyle=':', alpha=0.5, linewidth=1)
                ax.set_ylabel(label, color='#8b949e', fontsize=8)
            except Exception:
                pass
        ax.set_xlim(-0.05, 1.05)
        ax.tick_params(colors='#8b949e', labelsize=7)
        ax.spines[:].set_color('#30363d')
        ax.grid(True, color='#21262d', linewidth=0.5)
        ax.legend(fontsize=7, facecolor='#21262d', labelcolor='white')

    fig.suptitle('MORPHER — Curvas de interpolación (verde=A, naranja=B)',
                 color='white', fontsize=11)
    plt.tight_layout()
    plt.show()


def _listen_morph(midi_paths: list, play_seconds: int = 8):
    """Reproduce la secuencia de MIDIs."""
    if not PYGAME_OK:
        return
    print(f"\n  Reproduciendo secuencia ({len(midi_paths)} pasos)...")
    for i, path in enumerate(midi_paths):
        print(f"  [{i+1}/{len(midi_paths)}] {os.path.basename(path)}")
        try:
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
            start = time.time()
            while pygame.mixer.music.get_busy():
                time.sleep(0.05)
                if time.time() - start >= play_seconds:
                    pygame.mixer.music.stop()
                    break
        except Exception as e:
            print(f"    [play] {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  ARGPARSE Y MAIN
# ══════════════════════════════════════════════════════════════════════════════

def parse_args():
    p = argparse.ArgumentParser(
        description='MORPHER v1.0 — Morphing gradual entre dos obras MIDI')
    p.add_argument('source_a', help='MIDI fuente A')
    p.add_argument('source_b', help='MIDI fuente B')
    p.add_argument('--steps',        type=int,   default=6,
                   help='Número total de pasos incluyendo A y B (default: 6)')
    p.add_argument('--mode',         default='sigmoid',
                   choices=['linear', 'sigmoid', 'exponential', 'sinusoidal', 'step'])
    p.add_argument('--dims',         nargs='+', default=None,
                   choices=ALL_DIMS,
                   help='Dimensiones a interpolar (default: todas)')
    p.add_argument('--bars',         type=int,   default=None)
    p.add_argument('--catalog',      action='store_true')
    p.add_argument('--plot',         action='store_true')
    p.add_argument('--listen',       action='store_true')
    p.add_argument('--play-seconds', type=int,   default=8, dest='play_seconds')
    p.add_argument('--output-dir',   default='./morph_out', dest='output_dir')
    p.add_argument('--prefix',       default='morph')
    p.add_argument('--verbose',      action='store_true')
    p.add_argument('--engine',       choices=['aligned', 'notes', 'dna'], default='aligned',
                   help="notes (default): morphing real sobre notas; dna: motor v1.0 "
                        "(regenera desde el ADN; los pasos intermedios quedan casi vacíos)")
    p.add_argument('--window-align', choices=['start', 'end-start'], default='start',
                   dest='window_align',
                   help="ventana de A: inicio (default) o final (puentes: final de A → inicio de B)")
    p.add_argument('--full-ends', action='store_true', dest='full_ends',
                   help="A y B se copian completos (motor notes; por defecto son la ventana)")
    p.add_argument('--no-ends', action='store_true', dest='no_ends',
                   help="--catalog sin los extremos A y B (solo transición)")
    p.add_argument('--seed', type=int, default=7)
    return p.parse_args()


def main():
    args = parse_args()

    if not os.path.exists(args.source_a):
        print(f"ERROR: {args.source_a} no encontrado.")
        sys.exit(1)
    if not os.path.exists(args.source_b):
        print(f"ERROR: {args.source_b} no encontrado.")
        sys.exit(1)
    if args.steps < 2:
        print("ERROR: --steps debe ser al menos 2.")
        sys.exit(1)

    output_paths = (run_morph if args.engine == 'dna' else run_morph_notes)(
        args.source_a, args.source_b, args)
    print(f"\n  ✓ Morphing completado. {len(output_paths)} archivos en: {args.output_dir}")


if __name__ == '__main__':
    main()
