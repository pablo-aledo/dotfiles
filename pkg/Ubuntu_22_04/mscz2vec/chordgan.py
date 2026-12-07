#!/usr/bin/env python3
r"""
chordgan.py — Chordgan: transferencia de estilo MIDI condicionada por chroma
(sin TF)
(versión 1.1).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
CONCEPTO:
  Inspirado en «ChordGAN» (Lu & Dubnov, UCSD 2021) pero NO es una GAN: no hay
  discriminador y la v1.0 (Ridge/KNN + «ciclo») daba una media emborronada de
  texturas, no un estilo. Desde la v1.1 el solver por defecto es «retrieve»:
  para cada ventana del MIDI de entrada se buscan en el corpus ventanas reales
  con el mismo chroma (en cualquier transposición) y se muestrea una. Así la
  salida conserva la armonía y toma ritmo, textura y registro de música real.
  Limitaciones: no hay continuidad melódica entre ventanas (cada una se elige
  por separado; ventanas de 4 pasos ≈ 0,5 s) y la melodía original se pierde
  (solo se conserva el chroma). Solvers ridge/knn quedan como línea base; train
  valida por obra (armonía conservada vs azar, nitidez, densidad).
  --lambda-cycle e --iters están obsoletos (sin efecto).

REPRESENTACIÓN:
  Piano roll: notas MIDI 24-101 (78 notas, C1–D#7), binarizado
  Canal de ritmo: onset detection (78D extra) → vector de 156D
  Segmentación: ventanas de num_steps pasos a fs=8 step/s
  Chroma: 12 clases por paso, extraído del propio piano roll

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  train      — Aprende el mapeo chroma→roll de un corpus de MIDIs
  transfer   — Aplica el estilo aprendido a un MIDI nuevo
  analyze    — Estadísticas de chroma de un corpus o MIDI concreto
  info       — Muestra los metadatos de un modelo .cgan.pkl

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
--corpus       dir   io=in required  # Carpeta con los MIDIs del corpus
--model        file  default=chordgan.pkl io=out ext=pkl  # Ruta del modelo a guardar [default…
--steps        int   default=4 min=0  # Pasos por ventana de entrenamiento [default: 4]
--solver       enum  default=retrieve values=retrieve|ridge|knn  # retrieve=ventanas reales (recomendado); ridge/knn=regresión base [default: retrieve]
--alpha        float default=1.0 typical=0..1  # Regularización Ridge [default: 1.0]
--k            int   default=5  # Candidatos (retrieve) / vecinos (knn) [default: 5]
--lambda-cycle float default=10.0  # OBSOLETO: sin efecto desde v1.1 [default: 10.0]
--iters        int   default=50 min=0  # OBSOLETO: sin efecto desde v1.1 [default: 50]
--seed         int   default=42
--verbose      bool  default=false
[transfer]
input       file  io=in ext=mid required  # MIDI de entrada a transformar
--model     file  io=in ext=pkl required  # Modelo entrenado (.pkl)
--output    file  default=chordgan_out.mid io=out ext=mid  # MIDI de salida [default…
--intensity float default=1.0 min=0 max=1 typical=0..1  # Intensidad de la transferencia 0-1…
--bpm       float default=120.0 unit=BPM  # Tempo del MIDI de salida [default: 120.0]
--program   int   default=0 min=0 max=127  # Programa GM del instrumento [default: 0 = piano]
--threshold float default=0.35  # Umbral de activación del roll [default: 0.35]
--seed      int   default=42
--verbose   bool  default=false
[analyze]
--input file  io=in ext=mid required  # Fichero MIDI o carpeta con MIDIs
--plot  bool  default=false  # Mostrar perfil chroma en ASCII
[info]
--model file  io=in ext=pkl required  # Modelo entrenado (.pkl)
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
── USO — TRAIN ──
  python chordgan.py train --corpus midis_pop/ --model pop.cgan.pkl

  python chordgan.py train \
      --corpus  midis_pop/ \
      --model   pop.cgan.pkl \
      --steps   4 \
      --solver  ridge \
      --alpha   1.0 \
      --lambda-cycle 10.0 \
      --iters   50 \
      --verbose

  Opciones de train:
    --corpus DIR       Carpeta con MIDIs del corpus a aprender
    --model  FILE      Ruta del modelo a guardar [default: chordgan.pkl]
    --steps  N         Pasos por ventana de entrenamiento [default: 4]
    --solver STR       retrieve | ridge | knn [default: retrieve]
    --alpha  F         Regularización Ridge [default: 1.0]
    --k      N         Vecinos para KNN [default: 5]
    --lambda-cycle F   Peso de la pérdida de ciclo [default: 10.0]
    --iters  N         OBSOLETO (sin efecto) [default: 50]
    --seed   N         Semilla aleatoria [default: 42]
    --verbose          Mostrar pérdidas por iteración

── USO — TRANSFER ──
  python chordgan.py transfer entrada.mid \
      --model pop.cgan.pkl --output resultado.mid

  python chordgan.py transfer entrada.mid \
      --model pop.cgan.pkl \
      --intensity 0.7 \
      --bpm 120 \
      --output resultado.mid \
      --verbose

  Opciones de transfer:
    --model     FILE   Modelo entrenado (.cgan.pkl)
    --output    FILE   MIDI de salida [default: chordgan_out.mid]
    --intensity F      0=sin cambio, 1=transformación total [default: 1.0]
    --bpm       F      Tempo del MIDI de salida [default: 120.0]
    --program   N      Programa GM del instrumento [default: 0 = piano]
    --threshold F      Umbral de activación del roll [default: 0.35]
    --seed      N      Semilla [default: 42]
    --verbose          Detalle del proceso

── USO — ANALYZE ──
  python chordgan.py analyze --input midis_pop/           # corpus
  python chordgan.py analyze --input cancion.mid          # fichero
  python chordgan.py analyze --input midis_pop/ --plot    # con ASCII plot

── USO — INFO ──
  python chordgan.py info --model pop.cgan.pkl

── Más modos ──

  # --solver ridge — Regresor base [default: ridge]
  python chordgan.py train --corpus valor --solver ridge

  # --solver knn — Regresor base [default: ridge]
  python chordgan.py train --corpus valor --solver knn

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
  mido, numpy, scikit-learn
  OPCIONALES:   pretty_midi (para info extendida de corpus)
"""

import argparse
import glob
import os
import pickle
import sys
import textwrap
import time
from pathlib import Path

import numpy as np

# ── Imports opcionales ────────────────────────────────────────────────────────
try:
    import mido
except ImportError:
    print("ERROR: mido no instalado. Ejecuta: pip install mido")
    sys.exit(1)

try:
    from sklearn.linear_model import Ridge
    from sklearn.neighbors import KNeighborsRegressor
    from sklearn.preprocessing import StandardScaler
    HAS_SKLEARN = True
except ImportError:
    print("ERROR: scikit-learn no instalado. Ejecuta: pip install scikit-learn")
    sys.exit(1)

# ══════════════════════════════════════════════════════════════════════════════
#  CONSTANTES
# ══════════════════════════════════════════════════════════════════════════════

MIDI_LO   = 24    # C1
MIDI_HI   = 102   # D#7 (excluido, 78 notas)
N_NOTES   = MIDI_HI - MIDI_LO          # 78
ROLL_DIM  = N_NOTES * 2                # notas + canal de ritmo = 156
CHROMA_DIM = 12
FS        = 8     # steps por segundo (igual que el paper original)

NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']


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
#  CONVERSIÓN MIDI ↔ PIANO ROLL
# ══════════════════════════════════════════════════════════════════════════════

def midi_to_roll(midi_path: str, fs: int = FS) -> np.ndarray:
    """
    Convierte un fichero MIDI en un piano roll binario con canal de ritmo.
    Retorna array (T, ROLL_DIM) = (T, 156).
    La primera mitad [0:78] son notas activas, la segunda [78:156] son onsets.
    """
    try:
        mid = mido.MidiFile(midi_path)
    except Exception as e:
        raise RuntimeError(f"No se pudo leer {midi_path}: {e}")

    tpb = mid.ticks_per_beat or 480
    tempo = 500_000  # 120 BPM por defecto

    # Acumular eventos de nota con tiempo absoluto en segundos
    events = []  # (time_sec, note, velocity)
    for track in mid.tracks:
        abs_ticks = 0
        abs_sec   = 0.0
        prev_ticks = 0
        cur_tempo  = tempo
        for msg in track:
            abs_ticks += msg.time
            # Convertir delta ticks a segundos
            abs_sec += mido.tick2second(msg.time, tpb, cur_tempo)
            if msg.type == 'set_tempo':
                cur_tempo = msg.tempo
            elif msg.type in ('note_on', 'note_off'):
                vel = msg.velocity if msg.type == 'note_on' else 0
                events.append((abs_sec, msg.note, vel))

    if not events:
        return np.zeros((1, ROLL_DIM), dtype=np.float32)

    # Calcular duración total y número de frames
    max_time = max(e[0] for e in events) + 0.5
    n_frames = max(1, int(np.ceil(max_time * fs)))

    notes_roll  = np.zeros((N_NOTES, n_frames), dtype=np.float32)
    rhythm_roll = np.zeros((N_NOTES, n_frames), dtype=np.float32)
    active = {}  # note -> (frame_start, frame_on)

    for t_sec, note, vel in sorted(events):
        if note < MIDI_LO or note >= MIDI_HI:
            continue
        idx = note - MIDI_LO
        frame = int(t_sec * fs)
        frame = min(frame, n_frames - 1)

        if vel > 0:
            active[note] = frame
            if frame < n_frames:
                rhythm_roll[idx, frame] = 1.0
        else:
            if note in active:
                f0 = active.pop(note)
                for f in range(f0, min(frame + 1, n_frames)):
                    notes_roll[idx, f] = 1.0

    # Combinar: (notas, T) + (ritmo, T) → (T, 156)
    combined = np.concatenate([notes_roll, rhythm_roll], axis=0)  # (156, T)
    return combined.T.astype(np.float32)  # (T, 156)


def roll_to_midi(roll: np.ndarray, output_path: str,
                 bpm: float = 120.0, program: int = 0,
                 fs: int = FS, threshold: float = 0.35) -> None:
    """
    Convierte un piano roll (T, ROLL_DIM) en un fichero MIDI.
    Usa el canal de notas [0:78]; el canal de ritmo se ignora en la salida.
    """
    mid = mido.MidiFile()
    track = mido.MidiTrack()
    mid.tracks.append(track)

    tempo_us = int(60_000_000 / bpm)
    tpb = 480
    mid.ticks_per_beat = tpb

    track.append(mido.MetaMessage('set_tempo', tempo=tempo_us, time=0))
    track.append(mido.Message('program_change', program=program, time=0))

    notes_roll = (roll[:, :N_NOTES] >= threshold).astype(np.uint8)  # (T, 78)

    # Detectar eventos note_on / note_off por cambios
    padded = np.pad(notes_roll, [(1, 1), (0, 0)], 'constant')
    diff   = np.diff(padded.astype(np.int8), axis=0)  # (T+1, 78)

    events = []  # (frame, note_midi, type)
    for frame, note_idx in zip(*np.where(diff == 1)):
        events.append((int(frame), note_idx + MIDI_LO, 'on'))
    for frame, note_idx in zip(*np.where(diff == -1)):
        events.append((int(frame), note_idx + MIDI_LO, 'off'))

    events.sort(key=lambda e: (e[0], 0 if e[2] == 'off' else 1))

    ticks_per_step = int(tpb * bpm / 60.0 / fs)
    prev_tick = 0

    for frame, note, etype in events:
        tick = frame * ticks_per_step
        delta = tick - prev_tick
        vel   = 80 if etype == 'on' else 0
        track.append(mido.Message('note_on', note=note, velocity=vel, time=max(0, delta)))
        prev_tick = tick

    # Silencio final de 1 compás
    track.append(mido.MetaMessage('end_of_track', time=tpb * 4))
    mid.save(_ensure_parent(output_path))


# ══════════════════════════════════════════════════════════════════════════════
#  EXTRACCIÓN DE CHROMA
# ══════════════════════════════════════════════════════════════════════════════

def roll_to_chroma(roll: np.ndarray) -> np.ndarray:
    """
    Extrae chroma (T, 12) del piano roll (T, ROLL_DIM).
    Cada clase de pitch acumula la presencia de todas las octavas.
    """
    notes = roll[:, :N_NOTES]  # (T, 78)
    chroma = np.zeros((notes.shape[0], CHROMA_DIM), dtype=np.float32)
    for i in range(N_NOTES):
        midi_note = i + MIDI_LO
        pc = midi_note % 12
        chroma[:, pc] += notes[:, i]
    # Normalizar por frame
    norm = chroma.sum(axis=1, keepdims=True)
    norm[norm == 0] = 1.0
    chroma /= norm
    return chroma


def chroma_global(roll: np.ndarray) -> np.ndarray:
    """Chroma global promediado sobre toda la duración (12,)."""
    return roll_to_chroma(roll).mean(axis=0)


# ══════════════════════════════════════════════════════════════════════════════
#  SEGMENTACIÓN EN VENTANAS
# ══════════════════════════════════════════════════════════════════════════════

def segment_roll(roll: np.ndarray, num_steps: int) -> tuple[np.ndarray, np.ndarray]:
    """
    Divide el roll (T, 156) en ventanas de num_steps pasos.
    Retorna:
      X_roll   (N, num_steps * ROLL_DIM)   — ventanas aplanadas
      X_chroma (N, num_steps * CHROMA_DIM) — chroma de cada ventana aplanado
    """
    T = roll.shape[0]
    n_windows = T // num_steps
    if n_windows == 0:
        return np.zeros((0, num_steps * ROLL_DIM)), np.zeros((0, num_steps * CHROMA_DIM))

    roll_trunc   = roll[:n_windows * num_steps]
    chroma_full  = roll_to_chroma(roll_trunc)

    roll_w   = roll_trunc.reshape(n_windows, num_steps * ROLL_DIM)
    chroma_w = chroma_full.reshape(n_windows, num_steps * CHROMA_DIM)
    return roll_w.astype(np.float32), chroma_w.astype(np.float32)


# ══════════════════════════════════════════════════════════════════════════════
#  CARGA DE CORPUS
# ══════════════════════════════════════════════════════════════════════════════

def load_corpus(directory: str, num_steps: int,
                verbose: bool = False, return_groups: bool = False):
    """
    Carga todos los MIDIs de *directory* y los segmenta.
    Retorna (X_roll, X_chroma) con todas las ventanas concatenadas.
    """
    patterns = [
        os.path.join(directory, '*.mid'),
        os.path.join(directory, '*.midi'),
        os.path.join(directory, '**/*.mid'),
        os.path.join(directory, '**/*.midi'),
    ]
    files = []
    for p in patterns:
        files.extend(glob.glob(p, recursive=True))
    files = sorted(set(files))

    if not files:
        print(f"  AVISO: no se encontraron MIDIs en {directory}")
        z = (np.zeros((0, num_steps * ROLL_DIM)), np.zeros((0, num_steps * CHROMA_DIM)))
        return (*z, np.zeros(0, dtype=int)) if return_groups else z

    all_rolls, all_chromas, all_groups = [], [], []
    ok = 0
    for f in files:
        try:
            roll = midi_to_roll(f)
            rw, cw = segment_roll(roll, num_steps)
            if rw.shape[0] > 0:
                all_rolls.append(rw)
                all_chromas.append(cw)
                all_groups.append(np.full(rw.shape[0], ok, dtype=int))
                ok += 1
                if verbose:
                    print(f"    ✓ {os.path.basename(f):40s}  {rw.shape[0]} ventanas")
        except Exception as e:
            if verbose:
                print(f"    ✗ {os.path.basename(f):40s}  {e}")

    print(f"  {ok}/{len(files)} MIDIs cargados")
    if not all_rolls:
        z = (np.zeros((0, num_steps * ROLL_DIM)), np.zeros((0, num_steps * CHROMA_DIM)))
        return (*z, np.zeros(0, dtype=int)) if return_groups else z

    X_roll   = np.concatenate(all_rolls,   axis=0)
    X_chroma = np.concatenate(all_chromas, axis=0)
    print(f"  Total ventanas: {X_roll.shape[0]}  |  dim roll: {X_roll.shape[1]}  |  dim chroma: {X_chroma.shape[1]}")
    if return_groups:
        return X_roll, X_chroma, np.concatenate(all_groups)
    return X_roll, X_chroma


# ══════════════════════════════════════════════════════════════════════════════
#  MAPPER (generador condicional)
# ══════════════════════════════════════════════════════════════════════════════

def _build_mapper(solver: str, alpha: float, k: int):
    """Construye el regresor base según el solver elegido."""
    if solver == 'knn':
        return KNeighborsRegressor(n_neighbors=k, weights='distance', n_jobs=-1)
    return Ridge(alpha=alpha, fit_intercept=True)


def _shift_notes(win: np.ndarray, num_steps: int, shift: int) -> np.ndarray:
    """Transpone `shift` semitonos una ventana aplanada (steps*ROLL_DIM) sin
    wrap-around: las notas que salen del rango se descartan."""
    w = win.reshape(num_steps, 2, N_NOTES)
    if shift == 0:
        return win.copy()
    out = np.zeros_like(w)
    if shift > 0:
        out[:, :, shift:] = w[:, :, :N_NOTES - shift]
    else:
        out[:, :, :N_NOTES + shift] = w[:, :, -shift:]
    return out.reshape(-1)


class ChordGANModel:
    """
    Transferencia de estilo condicionada por chroma (v1.1).

    DISEÑO (honesto): no es una GAN. Solvers:
      · retrieve (por defecto): para cada ventana del MIDI de entrada se
        recuperan del corpus las ventanas REALES cuyo chroma encaja mejor
        (con transposición a cualquier tonalidad) y se muestrea una. La salida
        conserva armonía (chroma) y toma ritmo/textura/registro de música real
        del estilo; no hay promedios borrosos.
      · ridge / knn: regresión chroma→roll con MSE. Predicen la MEDIA de las
        texturas compatibles (salida emborronada que el umbral binariza); se
        mantienen solo como línea base comparable.
    El «ciclo» de la v1.0 (reajustar con residuos) no era una pérdida de ciclo
    real y se ha eliminado; F(G(x)) se mide una vez como diagnóstico.
    """

    def __init__(self, solver='retrieve', alpha=1.0, k=5,
                 lambda_cycle=10.0, num_steps=4, iters=50):
        self.solver       = solver
        self.alpha        = alpha
        self.k            = k
        self.lambda_cycle = lambda_cycle   # obsoleto (sin efecto)
        self.num_steps    = num_steps
        self.iters        = iters          # obsoleto (sin efecto)

        self.G  = None   # chroma → roll (solo ridge/knn)
        self.F  = None   # roll   → chroma (diagnóstico de ciclo)
        self.scaler_c = StandardScaler()
        self.scaler_r = StandardScaler()
        self.bank_roll = None      # uint8 (N, steps*ROLL_DIM)  (retrieve)
        self.bank_chroma = None    # float32 (N, steps, 12)

        self.corpus_name    = ''
        self.n_train_files  = 0
        self.n_train_wins   = 0
        self.losses_history = []
        self.eval_report    = {}
        self._rng = np.random.RandomState(42)

    # ── Entrenamiento ─────────────────────────────────────────────────────────

    def fit(self, X_roll: np.ndarray, X_chroma: np.ndarray,
            verbose: bool = False) -> None:
        """X_roll (N, steps*ROLL_DIM); X_chroma (N, steps*CHROMA_DIM)."""
        if self.solver == 'retrieve':
            keep = X_chroma.reshape(len(X_chroma), -1).sum(axis=1) > 0  # sin silencios
            self.bank_roll = (X_roll[keep] > 0.5).astype(np.uint8)
            self.bank_chroma = X_chroma[keep].reshape(-1, self.num_steps, CHROMA_DIM).astype(np.float32)
            return
        Xc = self.scaler_c.fit_transform(X_chroma)
        Xr = self.scaler_r.fit_transform(X_roll)
        self.G = _build_mapper(self.solver, self.alpha, self.k)
        self.F = _build_mapper(self.solver, self.alpha, self.k)
        self.G.fit(Xc, Xr)
        self.F.fit(Xr, Xc)
        cyc_G = float(np.mean((self.F.predict(self.G.predict(Xc)) - Xc) ** 2))
        cyc_F = float(np.mean((self.G.predict(self.F.predict(Xr)) - Xr) ** 2))
        self.losses_history = [{'iter': 0, 'cyc_G': cyc_G, 'cyc_F': cyc_F}]
        if verbose:
            print(f"  Diagnóstico de ciclo: cyc_G={cyc_G:.4f}  cyc_F={cyc_F:.4f}")

    # ── Generación por ventanas ──────────────────────────────────────────────

    def _retrieve_windows(self, cw: np.ndarray) -> np.ndarray:
        """cw (M, steps*12) → (M, steps*ROLL_DIM) con ventanas reales transpuestas."""
        M = cw.shape[0]
        q = cw.reshape(M, self.num_steps, CHROMA_DIM)
        N = self.bank_chroma.shape[0]
        out = np.zeros((M, self.num_steps * ROLL_DIM), dtype=np.float32)
        kk = max(1, min(self.k, N))
        for i in range(M):
            if q[i].sum() == 0:
                continue                      # silencio → silencio
            best = np.empty((12, N), dtype=np.float32)
            for sft in range(12):
                shifted = np.roll(self.bank_chroma, sft, axis=2)
                d = ((shifted - q[i]) ** 2).sum(axis=(1, 2))
                best[sft] = d + 0.01 * min(sft, 12 - sft)  # preferir poca transposición
            flat = best.reshape(-1)
            top = np.argpartition(flat, kk - 1)[:kk]
            w = 1.0 / (flat[top] + 1e-3)
            pick = top[self._rng.choice(kk, p=w / w.sum())]
            sft, j = divmod(int(pick), N)
            # chroma roll +sft equivale a transponer +sft semitonos
            out[i] = _shift_notes(self.bank_roll[j].astype(np.float32), self.num_steps, sft)
        return out

    def _gen_windows(self, cw: np.ndarray) -> np.ndarray:
        if self.solver == 'retrieve':
            return self._retrieve_windows(cw)
        Xc = self.scaler_c.transform(cw)
        G = self.scaler_r.inverse_transform(self.G.predict(Xc))
        return np.clip(G, 0.0, 1.0)

    # ── Transformación ────────────────────────────────────────────────────────

    def transform(self, roll: np.ndarray, intensity: float = 1.0) -> np.ndarray:
        """
        Aplica el estilo aprendido a un piano roll (T, ROLL_DIM).
        intensity: 0=original, 1=completamente transformado.
        (retrieve: probabilidad por ventana de sustituir la original;
         ridge/knn: mezcla lineal de la predicción con la original.)
        """
        T = roll.shape[0]
        rw, cw = segment_roll(roll, self.num_steps)
        if rw.shape[0] == 0:
            return roll
        self._rng = np.random.RandomState(int(np.random.randint(0, 2**31 - 1)))
        G_pred = self._gen_windows(cw)

        if self.solver == 'retrieve':
            use = self._rng.rand(rw.shape[0]) < intensity
            G_pred = np.where(use[:, None], G_pred, rw)
        elif intensity < 1.0:
            G_pred = intensity * G_pred + (1.0 - intensity) * rw

        n_windows = rw.shape[0]
        out_roll = G_pred.reshape(n_windows * self.num_steps, ROLL_DIM)
        if T > out_roll.shape[0]:
            pad = np.zeros((T - out_roll.shape[0], ROLL_DIM), dtype=np.float32)
            out_roll = np.concatenate([out_roll, pad], axis=0)
        return out_roll[:T]

    # ── Evaluación ───────────────────────────────────────────────────────────

    def evaluate(self, X_roll_val: np.ndarray, X_chroma_val: np.ndarray,
                 threshold: float = 0.35) -> dict:
        """
        Métricas sobre ventanas de obras NO vistas:
          chroma_cos : coseno entre el chroma medio de entrada y de salida
                       (¿conserva la armonía?). Línea base: ventana al azar.
          sharp      : fracción de valores de salida ya binarios (≈0/1).
          density_ratio : notas activas de salida / notas del corpus de estilo.
        """
        sel = X_chroma_val.reshape(len(X_chroma_val), -1).sum(axis=1) > 0
        cv, rv = X_chroma_val[sel], X_roll_val[sel]
        if len(cv) == 0:
            return {}
        cv = cv[:300]; rv = rv[:300]
        out = self._gen_windows(cv)

        def mean_chroma(rollwin):
            r = rollwin.reshape(-1, 2, N_NOTES)[:, 0, :]      # (steps, 78)
            c = np.zeros(12)
            for i in range(N_NOTES):
                c[(i + MIDI_LO) % 12] += r[:, i].sum()
            return c

        def cos(a, b):
            na, nb = np.linalg.norm(a), np.linalg.norm(b)
            return float(a @ b / (na * nb)) if na > 0 and nb > 0 else 0.0

        c_out = [cos(mean_chroma(rv[i]), mean_chroma(out[i] >= threshold)) for i in range(len(rv))]
        rnd = np.random.RandomState(0).permutation(len(rv))
        c_rand = [cos(mean_chroma(rv[i]), mean_chroma(rv[rnd[i]])) for i in range(len(rv))]
        sharp = float(((out < 0.05) | (out > 0.95)).mean())
        dens_out = float((out.reshape(len(out), self.num_steps, 2, N_NOTES)[:, :, 0] >= threshold).sum(axis=(1, 2)).mean())
        dens_in = float((rv.reshape(len(rv), self.num_steps, 2, N_NOTES)[:, :, 0] > 0.5).sum(axis=(1, 2)).mean())
        rep = {'chroma_cos': float(np.mean(c_out)),
               'chroma_cos_random_baseline': float(np.mean(c_rand)),
               'sharp': sharp, 'density_out': dens_out, 'density_in': dens_in,
               'n_windows': int(len(rv))}
        self.eval_report = rep
        return rep

    # ── Serialización ─────────────────────────────────────────────────────────

    def save(self, path: str) -> None:
        with open(_ensure_parent(path), 'wb') as f:
            pickle.dump(self, f)
        print(f"  Modelo guardado: {path}")

    @staticmethod
    def load(path: str) -> 'ChordGANModel':
        with open(path, 'rb') as f:
            model = pickle.load(f)
        if not isinstance(model, ChordGANModel):
            raise ValueError(f"{path} no contiene un ChordGANModel válido.")
        return model


# ══════════════════════════════════════════════════════════════════════════════
#  SUBCOMANDO: train
# ══════════════════════════════════════════════════════════════════════════════

def cmd_train(args):
    print("═" * 65)
    print("  CHORDGAN v1.1 — TRAIN")
    print("═" * 65)
    print(f"  Corpus       : {args.corpus}")
    print(f"  Modelo       : {args.model}")
    print(f"  Steps/ventana: {args.steps}")
    print(f"  Solver       : {args.solver}")
    print(f"  Alpha (Ridge): {args.alpha}")
    print(f"  K (KNN)      : {args.k}")


    print(f"  Semilla      : {args.seed}")
    print()

    np.random.seed(args.seed)

    if not os.path.isdir(args.corpus):
        print(f"ERROR: {args.corpus} no es un directorio válido.")
        sys.exit(1)

    print("[1/3] Cargando corpus…")
    t0 = time.time()
    X_roll, X_chroma, groups = load_corpus(args.corpus, args.steps, verbose=args.verbose, return_groups=True)
    if X_roll.shape[0] == 0:
        print("ERROR: corpus vacío, no se puede entrenar.")
        sys.exit(1)

    print(f"\n[2/3] Entrenando modelo (solver={args.solver})…")
    model = ChordGANModel(
        solver       = args.solver,
        alpha        = args.alpha,
        k            = args.k,
        lambda_cycle = args.lambda_cycle,
        num_steps    = args.steps,
        iters        = args.iters,
    )
    model.corpus_name   = os.path.basename(args.corpus.rstrip('/'))
    n_files = int(groups.max()) + 1 if len(groups) else 0
    model.n_train_files = n_files
    # Validación por obra: ~20 % de los MIDIs queda fuera del entrenamiento
    rng_ = np.random.RandomState(args.seed)
    val_files = set(rng_.permutation(n_files)[:max(1, n_files // 5)].tolist()) if n_files >= 5 else set()
    is_val = np.isin(groups, list(val_files)) if val_files else np.zeros(len(groups), bool)
    model.n_train_wins = int((~is_val).sum())
    model.fit(X_roll[~is_val], X_chroma[~is_val], verbose=args.verbose)
    if is_val.any():
        rep = model.evaluate(X_roll[is_val], X_chroma[is_val])
        if rep:
            print("\n  Evaluación en obras no vistas:")
            print(f"    Conserva armonía (cos chroma): {rep['chroma_cos']:.3f}  "
                  f"(azar: {rep['chroma_cos_random_baseline']:.3f})")
            print(f"    Nitidez de la salida         : {rep['sharp']:.3f}  (1.0 = binaria)")
            print(f"    Densidad notas/ventana       : salida {rep['density_out']:.1f}  vs  "
                  f"entrada {rep['density_in']:.1f}")
            if rep['chroma_cos'] < rep['chroma_cos_random_baseline'] + 0.1:
                print("    ⚠ La salida apenas respeta el chroma de entrada mejor que el azar.")
            if rep['sharp'] < 0.9:
                print("    ⚠ Salida emborronada (regresión a la media): el umbral decide "
                      "las notas; usa --solver retrieve para texturas reales.")
    else:
        print("  ⚠ Menos de 5 MIDIs: sin validación independiente.")

    print(f"\n[3/3] Guardando modelo…")
    model.save(_ensure_parent(args.model))

    if model.losses_history:
        last = model.losses_history[-1]
        print(f"\n  Diagnóstico ciclo G: {last['cyc_G']:.4f}   F: {last['cyc_F']:.4f}")

    elapsed = time.time() - t0
    print(f"\n  Tiempo total: {elapsed:.1f}s")
    print("═" * 65)
    print(f"  Modelo listo: {args.model}")
    print("═" * 65)


# ══════════════════════════════════════════════════════════════════════════════
#  SUBCOMANDO: transfer
# ══════════════════════════════════════════════════════════════════════════════

def cmd_transfer(args):
    print("═" * 65)
    print("  CHORDGAN v1.1 — TRANSFER")
    print("═" * 65)
    print(f"  Entrada    : {args.input}")
    print(f"  Modelo     : {args.model}")
    print(f"  Salida     : {args.output}")
    print(f"  Intensidad : {args.intensity}")
    print(f"  BPM        : {args.bpm}")
    print(f"  Programa   : {args.program} (GM)")
    print(f"  Umbral     : {args.threshold}")
    print()

    np.random.seed(args.seed)

    # Cargar modelo
    if not os.path.isfile(args.model):
        print(f"ERROR: modelo no encontrado: {args.model}")
        sys.exit(1)

    print("[1/3] Cargando modelo…")
    model = ChordGANModel.load(args.model)
    print(f"  Corpus origen : {model.corpus_name}")
    print(f"  Steps/ventana : {model.num_steps}")
    print(f"  Ventanas entrenamiento: {model.n_train_wins}")

    # Cargar MIDI de entrada
    print("\n[2/3] Procesando MIDI de entrada…")
    if not os.path.isfile(args.input):
        print(f"ERROR: fichero no encontrado: {args.input}")
        sys.exit(1)

    roll = midi_to_roll(args.input)
    print(f"  Frames totales: {roll.shape[0]}")

    chroma_in = chroma_global(roll)
    dominant_pc = int(np.argmax(chroma_in))
    print(f"  Clase de pitch dominante: {NOTE_NAMES[dominant_pc]}")

    if args.verbose:
        rw, _ = segment_roll(roll, model.num_steps)
        print(f"  Ventanas generables: {rw.shape[0]}")

    # Transformar
    print("\n[3/3] Aplicando transferencia de estilo…")
    out_roll = model.transform(roll, intensity=args.intensity)

    roll_to_midi(out_roll, args.output,
                 bpm=args.bpm,
                 program=args.program,
                 threshold=args.threshold)

    # Estadísticas de salida
    if args.verbose:
        active_frames = (out_roll[:, :N_NOTES] >= args.threshold).any(axis=1).sum()
        total_frames  = out_roll.shape[0]
        density = active_frames / max(1, total_frames)
        print(f"  Frames con actividad: {active_frames}/{total_frames}  ({density:.1%})")

    print("\n" + "═" * 65)
    print(f"  Resultado guardado: {args.output}")
    print("═" * 65)


# ══════════════════════════════════════════════════════════════════════════════
#  SUBCOMANDO: analyze
# ══════════════════════════════════════════════════════════════════════════════

def _analyze_roll(roll: np.ndarray, label: str, plot: bool) -> dict:
    """Analiza un piano roll y devuelve estadísticas."""
    chroma = chroma_global(roll)
    dominant_pc  = int(np.argmax(chroma))
    notes_active = (roll[:, :N_NOTES] > 0).sum(axis=1)  # notas activas por frame
    density = (notes_active > 0).mean()

    stats = {
        'label'       : label,
        'frames'      : roll.shape[0],
        'density'     : float(density),
        'avg_polyphony': float(notes_active[notes_active > 0].mean()) if density > 0 else 0.0,
        'dominant_pc' : NOTE_NAMES[dominant_pc],
        'chroma'      : chroma.tolist(),
    }

    print(f"\n  ── {label}")
    print(f"     Frames        : {stats['frames']}")
    print(f"     Densidad      : {stats['density']:.1%}")
    print(f"     Polifonía prom: {stats['avg_polyphony']:.1f} notas/frame")
    print(f"     PC dominante  : {stats['dominant_pc']}")

    if plot:
        # ASCII bar chart del perfil chroma
        print("     Perfil chroma :")
        max_v = max(chroma) if max(chroma) > 0 else 1.0
        for i, (name, val) in enumerate(zip(NOTE_NAMES, chroma)):
            bar_len = int(val / max_v * 30)
            bar = '█' * bar_len
            print(f"     {name:>3}  {bar:<30}  {val:.3f}")

    return stats


def cmd_analyze(args):
    print("═" * 65)
    print("  CHORDGAN v1.1 — ANALYZE")
    print("═" * 65)
    print(f"  Entrada: {args.input}")
    print()

    target = args.input

    if os.path.isfile(target) and target.lower().endswith(('.mid', '.midi')):
        roll = midi_to_roll(target)
        _analyze_roll(roll, os.path.basename(target), args.plot)

    elif os.path.isdir(target):
        patterns = [
            os.path.join(target, '*.mid'),
            os.path.join(target, '*.midi'),
            os.path.join(target, '**/*.mid'),
            os.path.join(target, '**/*.midi'),
        ]
        files = []
        for p in patterns:
            files.extend(glob.glob(p, recursive=True))
        files = sorted(set(files))

        if not files:
            print(f"  AVISO: no se encontraron MIDIs en {target}")
            sys.exit(1)

        print(f"  {len(files)} MIDIs encontrados")
        all_chroma = []
        for f in files:
            try:
                roll = midi_to_roll(f)
                stats = _analyze_roll(roll, os.path.basename(f), args.plot)
                all_chroma.append(stats['chroma'])
            except Exception as e:
                print(f"  ✗ {os.path.basename(f)}: {e}")

        if all_chroma:
            centroid = np.mean(all_chroma, axis=0)
            dom_pc   = int(np.argmax(centroid))
            print(f"\n  ── CENTROIDE DEL CORPUS")
            print(f"     PC dominante del corpus: {NOTE_NAMES[dom_pc]}")
            if args.plot:
                print("     Perfil chroma promedio:")
                max_v = max(centroid) if max(centroid) > 0 else 1.0
                for name, val in zip(NOTE_NAMES, centroid):
                    bar_len = int(val / max_v * 30)
                    print(f"     {name:>3}  {'█' * bar_len:<30}  {val:.3f}")
    else:
        print(f"ERROR: {target} no es un fichero MIDI ni un directorio válido.")
        sys.exit(1)

    print("\n" + "═" * 65)


# ══════════════════════════════════════════════════════════════════════════════
#  SUBCOMANDO: info
# ══════════════════════════════════════════════════════════════════════════════

def cmd_info(args):
    print("═" * 65)
    print("  CHORDGAN v1.1 — INFO")
    print("═" * 65)

    if not os.path.isfile(args.model):
        print(f"ERROR: {args.model} no encontrado.")
        sys.exit(1)

    try:
        model = ChordGANModel.load(args.model)
    except Exception as e:
        print(f"ERROR cargando modelo: {e}")
        sys.exit(1)

    size_kb = os.path.getsize(args.model) / 1024
    print(f"  Fichero          : {args.model}  ({size_kb:.1f} KB)")
    print(f"  Corpus origen    : {model.corpus_name}")
    print(f"  Ventanas entreno : {model.n_train_wins}")
    print(f"  Steps/ventana    : {model.num_steps}")
    print(f"  Solver           : {model.solver}")
    print(f"  Alpha (Ridge)    : {model.alpha}")
    print(f"  K (KNN)          : {model.k}")
    if getattr(model, 'eval_report', None):
        r = model.eval_report
        print(f"  Armonía conservada (cos chroma, obras no vistas): {r['chroma_cos']:.3f}  (azar {r['chroma_cos_random_baseline']:.3f})")
        print(f"  Nitidez de salida: {r['sharp']:.3f}")
    print(f"  Dim chroma input : {model.num_steps * CHROMA_DIM}")
    print(f"  Dim roll output  : {model.num_steps * ROLL_DIM}")

    if model.losses_history:
        last  = model.losses_history[-1]
        first = model.losses_history[0]
        print(f"\n  Pérdida ciclo G  : {first['cyc_G']:.4f} → {last['cyc_G']:.4f}")
        print(f"  Pérdida ciclo F  : {first['cyc_F']:.4f} → {last['cyc_F']:.4f}")

    print("═" * 65)


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        prog='chordgan',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=textwrap.dedent("""\
            CHORDGAN v1.1 — Transferencia de estilo MIDI condicionada por chroma

            Flujo típico:
              1. analyze   — explorar el corpus antes de entrenar
              2. train     — aprender el estilo de un corpus
              3. transfer  — aplicar el estilo a un MIDI concreto
        """),
    )

    sub = parser.add_subparsers(dest='command', metavar='COMANDO')
    sub.required = True

    # ── train ──────────────────────────────────────────────────────────────────
    p = sub.add_parser('train', help='Aprende el estilo de un corpus de MIDIs')
    p.add_argument('--corpus',        required=True,  metavar='DIR',
                   help='Carpeta con los MIDIs del corpus')
    p.add_argument('--model',         default='chordgan.pkl', metavar='FILE',
                   help='Ruta del modelo a guardar [default: chordgan.pkl]')
    p.add_argument('--steps',         type=int,   default=4,   metavar='N',
                   help='Pasos por ventana de entrenamiento [default: 4]')
    p.add_argument('--solver',        default='retrieve', choices=['retrieve', 'ridge', 'knn'],
                   help='retrieve = recuperación de ventanas reales (recomendado); ridge/knn = regresión (línea base) [default: retrieve]')
    p.add_argument('--alpha',         type=float, default=1.0, metavar='F',
                   help='Regularización Ridge [default: 1.0]')
    p.add_argument('--k',             type=int,   default=5,   metavar='N',
                   help='Candidatos (retrieve) / vecinos (knn) [default: 5]')
    p.add_argument('--lambda-cycle',  type=float, default=10.0, metavar='F',
                   help='OBSOLETO: sin efecto desde v1.1 [default: 10.0]')
    p.add_argument('--iters',         type=int,   default=50,  metavar='N',
                   help='OBSOLETO: sin efecto desde v1.1 [default: 50]')
    p.add_argument('--seed',          type=int,   default=42,  metavar='N')
    p.add_argument('--verbose',       action='store_true')
    p.set_defaults(func=cmd_train)

    # ── transfer ───────────────────────────────────────────────────────────────
    p = sub.add_parser('transfer', help='Aplica el estilo aprendido a un MIDI')
    p.add_argument('input',           metavar='FILE',
                   help='MIDI de entrada a transformar')
    p.add_argument('--model',         required=True, metavar='FILE',
                   help='Modelo entrenado (.pkl)')
    p.add_argument('--output',        default='chordgan_out.mid', metavar='FILE',
                   help='MIDI de salida [default: chordgan_out.mid]')
    p.add_argument('--intensity',     type=float, default=1.0, metavar='F',
                   help='Intensidad de la transferencia 0-1 [default: 1.0]')
    p.add_argument('--bpm',           type=float, default=120.0, metavar='F',
                   help='Tempo del MIDI de salida [default: 120.0]')
    p.add_argument('--program',       type=int,   default=0,   metavar='N',
                   help='Programa GM del instrumento [default: 0 = piano]')
    p.add_argument('--threshold',     type=float, default=0.35, metavar='F',
                   help='Umbral de activación del roll [default: 0.35]')
    p.add_argument('--seed',          type=int,   default=42,  metavar='N')
    p.add_argument('--verbose',       action='store_true')
    p.set_defaults(func=cmd_transfer)

    # ── analyze ────────────────────────────────────────────────────────────────
    p = sub.add_parser('analyze', help='Estadísticas de chroma de un MIDI o corpus')
    p.add_argument('--input',         required=True, metavar='PATH',
                   help='Fichero MIDI o carpeta con MIDIs')
    p.add_argument('--plot',          action='store_true',
                   help='Mostrar perfil chroma en ASCII')
    p.set_defaults(func=cmd_analyze)

    # ── info ───────────────────────────────────────────────────────────────────
    p = sub.add_parser('info', help='Muestra los metadatos de un modelo .pkl')
    p.add_argument('--model',         required=True, metavar='FILE',
                   help='Modelo entrenado (.pkl)')
    p.set_defaults(func=cmd_info)

    args = parser.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
