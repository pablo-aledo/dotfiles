#!/usr/bin/env python3
r"""
schenker_composer.py — Schenker Composer: recomposición neuronal por niveles
de reducción schenkeriana
(versión 2.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Entrena una red que aprende a "elaborar" un nivel schenkeriano n hacia el
nivel n+1 (más cercano a la superficie). El corpus de entrenamiento se
construye reduciendo automáticamente MIDIs reales con un analizador
schenkeriano interno (inspirado en schenkerian_reducer.py / GTTM de
Lerdahl & Jackendoff, pero reimplementado aquí de forma autocontenida y
simplificada — sin depender de ningún fichero externo del ecosistema).

CONVENCIÓN DE NIVELES (es la INVERSA de un reductor clásico). Cada nivel es
una duración de tramo con una sola nota cabeza por voz:
  0 = 2 compases · 1 = compás · 2 = medio compás · 3 = pulso
  4 = medio pulso · 5 = superficie (cuantizada a semicorchea)
"nivel n → n+1" = ELABORACIÓN. La entrada del modelo (tonalidad, acordes,
notas vecinas) sale solo del nivel n; el bajo se elabora primero y la melodía
lo ve ya elaborado.

ALCANCE: es una reducción jerárquica por tramos al estilo GTTM. No modela
Urlinie, arpegiación del bajo ni prolongaciones: el nivel 0 no es un Ursatz.
Solo usa el primer compás indicado y no detecta anacrusas.

HONESTIDAD EPISTEMOLÓGICA: igual que en schenkerian_reducer.py, el
análisis schenkeriano automático NO es determinista ni "la verdad" — es
una heurística de puntuación (peso métrico + armónico + duración) que
aproxima el proceso de reducción de forma tratable computacionalmente.
La red neuronal aprende el ESTILO de elaboración presente en el corpus
de entrenamiento, no reglas schenkerianas universales.

PIPELINE:
  [1] synth-corpus  — (opcional) genera MIDIs sintéticos para pruebas
  [2] prepare        — corpus de MIDIs → niveles de reducción → pares
                       (nivel n, nivel n+1) tokenizados → dataset .npz
  [3] train          — entrena el Transformer encoder-decoder
  [4] generate       — MIDI de un nivel arbitrario → nivel n+1 generado
  [5] inspect        — muestra la reducción schenkeriana de un MIDI
                       (equivalente ligero de schenkerian_reducer.py,
                       útil para depurar el paso [2])

COMO MÓDULO:
  from schenker_composer import reduce_piece_depths, prepare_dataset

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  synth-corpus  Genera MIDIs sintéticos para probar el pipeline
  inspect       Muestra la reducción schenkeriana interna de un MIDI
  prepare       Corpus de MIDIs → dataset de pares (nivel n, nivel n+1)
  train         Entrena el Transformer encoder-decoder
  generate      Eleva un MIDI de un nivel n al nivel n+1 (elaboración)

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  synth-corpus
    out_dir OUT_DIR
    --n N                       (defecto 30)
    --seed SEED                 (defecto 42)

  inspect
    midi MIDI
    --key KEY
    --window WINDOW
    --export-levels EXPORT_LEVELS

  prepare
    corpus CORPUS
    --out OUT                   (defecto dataset.npz)
    --key KEY
    --window WINDOW             solo para elegir las cabezas
    --chunk-spans N             (defecto 4)
    --max-src-len MAX_SRC_LEN   (defecto 64)
    --max-tgt-len MAX_TGT_LEN   (defecto 96)
    --val-frac VAL_FRAC         (defecto 0.15)
    --seed SEED                 (defecto 42)

  train
    dataset DATASET
    --model-dir MODEL_DIR       (defecto modelo_schenker/)
    --epochs EPOCHS             (defecto 100)
    --batch-size BATCH_SIZE     (defecto 32)
    --lr LR                     (defecto 0.0003)
    --patience PATIENCE         (defecto 20)
    --d-model D_MODEL           (defecto 128)
    --nhead NHEAD               (defecto 4)
    --num-layers NUM_LAYERS     (defecto 3)
    --dim-ff DIM_FF             (defecto 256)
    --dropout DROPOUT           (defecto 0.1)
    --resume

  generate
    midi MIDI
    --model-dir MODEL_DIR       (defecto modelo_schenker/)
    --output OUTPUT             (defecto salida_elaborada.mid)
    --level LEVEL               nivel de la entrada 0..4 (defecto: estimado)
    --iterations ITERATIONS     niveles consecutivos a elaborar (defecto 1)
    --voices VOICES             mel | bass | mel,bass (defecto mel,bass)
    --key KEY
    --temperature TEMPERATURE   (defecto 0.9)
    --top-k TOP_K               (defecto 0)
    --seed SEED                 (defecto 42)

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[synth-corpus]
out_dir dir   io=out required
--n     int   default=30
--seed  int   default=42
[inspect]
midi            file  io=in ext=mid required
--key           str
--window        float
--export-levels str
[prepare]
corpus        str   required
--out         file  default=dataset.npz io=out ext=npz
--key         str
--window      float
--chunk-spans int   default=4 min=1
--max-src-len int   default=64 min=0
--max-tgt-len int   default=96 min=0
--val-frac    float default=0.15
--seed        int   default=42
[train]
dataset      str   required
--model-dir  dir   default=modelo_schenker/ io=in
--epochs     int   default=100 min=0 unit=épocas
--batch-size int   default=32 min=0
--lr         float default=0.0003
--patience   int   default=20
--d-model    int   default=128
--nhead      int   default=4
--num-layers int   default=3 min=0
--dim-ff     int   default=256
--dropout    float default=0.1
--resume     bool  default=false
[generate]
midi          file  io=in ext=mid required
--model-dir   dir   default=modelo_schenker/ io=in
--output      file  default=salida_elaborada.mid io=out ext=mid
--level       int   min=0 max=4  # nivel de la entrada; sin él se estima
--iterations  int   default=1 min=1  # niveles consecutivos a elaborar
--voices      str   default=mel,bass  # mel | bass | mel,bass
--key         str
--temperature float default=0.9 typical=0..1
--top-k       int   default=0 min=0
--seed        int   default=42
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python schenker_composer.py synth-corpus corpus/ --n 40
  python schenker_composer.py prepare corpus/ --out dataset.npz
  python schenker_composer.py train dataset.npz --model-dir modelo/
  python schenker_composer.py generate entrada.mid --model-dir modelo/ \
         --output salida.mid --level 0 --iterations 5
  python schenker_composer.py inspect obra.mid

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
  numpy siempre; torch SOLO para train/generate (import
  perezoso, no hace falta para prepare/inspect/synth-corpus). E/S MIDI,
  teoría armónica y tokenización están reimplementadas aquí sin importar
  schenkerian_reducer.py ni ningún otro fichero del ecosistema — el
  programa es autocontenido en un solo fichero.
"""

import sys
import os
import json
import math
import random
import argparse
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Tuple

import numpy as np

VERSION = "2.0"

# ══════════════════════════════════════════════════════════════════════════════
#  [0] E/S MIDI AUTOCONTENIDA (SMF 0/1, solo stdlib)
# ══════════════════════════════════════════════════════════════════════════════

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def _ensure_parent(path):
    """Contrato de la suite: toda salida crea su directorio padre.
    Devuelve `path` sin modificar (solo actúa sobre rutas, no sobre ficheros)."""
    import os as _os
    if isinstance(path, (str, bytes, _os.PathLike)):
        d = _os.path.dirname(_os.path.abspath(_os.fsdecode(path)))
        if d:
            _os.makedirs(d, exist_ok=True)
    return path


def pc_name(pc: int) -> str:
    return NOTE_NAMES[pc % 12]


@dataclass
class MidiEvent:
    abs: int
    kind: str            # note_on | note_off | meta | channel | sysex
    channel: int = 0
    data: bytes = b""
    pitch: int = 0
    vel: int = 0
    meta_type: int = -1


@dataclass
class MidiTrackData:
    name: str = ""
    events: List[MidiEvent] = field(default_factory=list)


@dataclass
class MidiData:
    fmt: int = 1
    tpb: int = 480
    tracks: List[MidiTrackData] = field(default_factory=list)
    tempo_map: List[Tuple[int, int]] = field(default_factory=list)
    timesig_map: List[Tuple[int, int, int]] = field(default_factory=list)


def _read_vlq(buf: bytes, i: int) -> Tuple[int, int]:
    val = 0
    while True:
        b = buf[i]; i += 1
        val = (val << 7) | (b & 0x7F)
        if not b & 0x80:
            return val, i


def _write_vlq(val: int) -> bytes:
    out = [val & 0x7F]
    val >>= 7
    while val:
        out.append((val & 0x7F) | 0x80)
        val >>= 7
    return bytes(reversed(out))


def read_midi(path: str) -> MidiData:
    raw = Path(path).read_bytes()
    if raw[:4] != b"MThd":
        raise ValueError(f"{path}: no es un archivo MIDI (falta MThd)")
    fmt = int.from_bytes(raw[8:10], "big")
    n_tracks = int.from_bytes(raw[10:12], "big")
    division = int.from_bytes(raw[12:14], "big")
    if division & 0x8000:
        raise ValueError(f"{path}: división SMPTE no soportada")
    mid = MidiData(fmt=fmt, tpb=division)

    i = 14
    for _ in range(n_tracks):
        if raw[i:i + 4] != b"MTrk":
            raise ValueError(f"{path}: chunk de pista corrupto en offset {i}")
        length = int.from_bytes(raw[i + 4:i + 8], "big")
        chunk = raw[i + 8:i + 8 + length]
        i += 8 + length
        trk = MidiTrackData()
        t = 0
        j = 0
        status = 0
        while j < len(chunk):
            delta, j = _read_vlq(chunk, j)
            t += delta
            b0 = chunk[j]
            if b0 & 0x80:
                status = b0
                j += 1
            if status == 0xFF:
                mtype = chunk[j]; j += 1
                mlen, j = _read_vlq(chunk, j)
                mdata = chunk[j:j + mlen]; j += mlen
                if mtype == 0x03 and not trk.name:
                    trk.name = mdata.decode("latin-1", errors="replace").strip()
                elif mtype == 0x51 and mlen == 3:
                    mid.tempo_map.append((t, int.from_bytes(mdata, "big")))
                elif mtype == 0x58 and mlen >= 2:
                    mid.timesig_map.append((t, mdata[0], 2 ** mdata[1]))
            elif status in (0xF0, 0xF7):
                slen, j = _read_vlq(chunk, j)
                j += slen
            else:
                hi, ch = status & 0xF0, status & 0x0F
                if hi in (0xC0, 0xD0):
                    j += 1
                else:
                    d1, d2 = chunk[j], chunk[j + 1]; j += 2
                    if hi == 0x90 and d2 > 0:
                        trk.events.append(MidiEvent(abs=t, kind="note_on", channel=ch,
                                                    pitch=d1, vel=d2))
                    elif hi == 0x80 or (hi == 0x90 and d2 == 0):
                        trk.events.append(MidiEvent(abs=t, kind="note_off", channel=ch,
                                                    pitch=d1, vel=d2))
        mid.tracks.append(trk)

    if not mid.tempo_map:
        mid.tempo_map = [(0, 500000)]
    mid.tempo_map.sort()
    if not mid.timesig_map:
        mid.timesig_map = [(0, 4, 4)]
    mid.timesig_map.sort()
    return mid


def write_midi(mid: MidiData, path: str):
    chunks = []
    for trk in mid.tracks:
        evs = sorted(trk.events, key=lambda e: (e.abs, 0 if e.kind == "note_off" else 1))
        body = bytearray()
        last = 0
        if trk.name:
            name = trk.name.encode("latin-1", errors="replace")
            body += _write_vlq(0) + bytes([0xFF, 0x03]) + _write_vlq(len(name)) + name
        for ev in evs:
            body += _write_vlq(max(0, ev.abs - last))
            last = ev.abs
            if ev.kind == "note_on":
                body += bytes([0x90 | (ev.channel & 0x0F), ev.pitch & 0x7F, ev.vel & 0x7F])
            elif ev.kind == "note_off":
                body += bytes([0x80 | (ev.channel & 0x0F), ev.pitch & 0x7F, ev.vel & 0x7F])
            elif ev.kind == "meta":
                body += ev.data
            else:
                body += ev.data
        body += _write_vlq(0) + bytes([0xFF, 0x2F, 0x00])
        chunks.append(b"MTrk" + len(body).to_bytes(4, "big") + bytes(body))
    header = (b"MThd" + (6).to_bytes(4, "big") + mid.fmt.to_bytes(2, "big")
              + len(mid.tracks).to_bytes(2, "big") + mid.tpb.to_bytes(2, "big"))
    _ensure_parent(Path(path)).write_bytes(header + b"".join(chunks))


def make_tempo_track(tpb: int, bpm: float = 100.0, num: int = 4, den: int = 4) -> MidiTrackData:
    usec = int(60_000_000 / bpm)
    trk = MidiTrackData(name="tempo")
    tempo_data = bytes([0xFF, 0x51, 0x03]) + usec.to_bytes(3, "big")
    denom_pow = int(math.log2(den))
    ts_data = bytes([0xFF, 0x58, 0x04, num, denom_pow, 24, 8])
    trk.events.append(MidiEvent(abs=0, kind="meta", meta_type=0x51, data=tempo_data))
    trk.events.append(MidiEvent(abs=0, kind="meta", meta_type=0x58, data=ts_data))
    return trk


class TimeContext:
    """Conversión ticks <-> beats/compases."""

    def __init__(self, mid: MidiData):
        self.tpb = mid.tpb
        self.timesig_map = mid.timesig_map
        self._bars = []
        bar, prev_tick = 1.0, 0
        prev_tpc = self.tpb * 4 * self.timesig_map[0][1] // self.timesig_map[0][2]
        for tick, num, den in self.timesig_map:
            bar += (tick - prev_tick) / prev_tpc
            tpc = max(1, self.tpb * 4 * num // den)
            self._bars.append((tick, bar, tpc, num))
            prev_tick, prev_tpc = tick, tpc
        if not self._bars or self._bars[0][0] > 0:
            self._bars.insert(0, (0, 1.0, prev_tpc, self.timesig_map[0][1]))

    def beat(self, tick: int) -> float:
        return tick / self.tpb

    def tick(self, beat: float) -> int:
        return int(round(beat * self.tpb))

    def numerator_at(self, tick: int) -> int:
        seg = self._bars[0]
        for s in self._bars:
            if s[0] <= tick:
                seg = s
            else:
                break
        return seg[3]


@dataclass
class Note:
    pitch: int
    start: int      # ticks
    end: int        # ticks
    vel: int = 90
    channel: int = 0

    def start_beat(self, tc: TimeContext) -> float:
        return tc.beat(self.start)

    def duration_beats(self, tc: TimeContext) -> float:
        return (self.end - self.start) / tc.tpb


def extract_notes(trk: MidiTrackData) -> List[Note]:
    out: List[Note] = []
    stack: Dict[Tuple[int, int], List[int]] = {}
    for ev in trk.events:
        if ev.kind == "note_on":
            stack.setdefault((ev.channel, ev.pitch), []).append(ev.abs)
        elif ev.kind == "note_off":
            key = (ev.channel, ev.pitch)
            if stack.get(key):
                start = stack[key].pop(0)
                if ev.abs > start:
                    out.append(Note(pitch=ev.pitch, start=start, end=ev.abs, channel=ev.channel))
    out.sort(key=lambda n: (n.start, n.pitch))
    return out


def load_notes(path: str) -> Tuple[MidiData, TimeContext, List[Note]]:
    mid = read_midi(path)
    tc = TimeContext(mid)
    notes: List[Note] = []
    for trk in mid.tracks:
        notes.extend(extract_notes(trk))
    if not notes:
        raise ValueError(f"{path}: el MIDI no contiene notas")
    notes.sort(key=lambda n: (n.start, n.pitch))
    return mid, tc, notes


# ══════════════════════════════════════════════════════════════════════════════
#  [1] TEORÍA ARMÓNICA (tonalidad + acordes por ventana, reimplementación
#      compacta del mismo tipo de idea que schenkerian_reducer.py)
# ══════════════════════════════════════════════════════════════════════════════

_KS_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52,
                    5.19, 2.39, 3.66, 2.29, 2.88])
_KS_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54,
                    4.75, 3.98, 2.69, 3.34, 3.17])

MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]   # natural minor, aproximación razonable
CHORD_TEMPLATES = {"": {0, 4, 7}, "m": {0, 3, 7}, "dim": {0, 3, 6}, "aug": {0, 4, 8}}
_MAJ_DEGREES = {0: "I", 2: "ii", 4: "iii", 5: "IV", 7: "V", 9: "vi", 11: "vii°"}
_MIN_DEGREES = {0: "i", 2: "ii°", 3: "III", 5: "iv", 7: "v", 8: "VI", 10: "VII"}


def detect_key(pc_hist: np.ndarray) -> Tuple[int, str]:
    best = (0, "maj", -1e9)
    total = pc_hist.sum()
    for tonic in range(12):
        maj_prof = np.roll(_KS_MAJ, tonic)
        min_prof = np.roll(_KS_MIN, tonic)
        cm = float(np.corrcoef(pc_hist, maj_prof)[0, 1]) if total else 0.0
        cn = float(np.corrcoef(pc_hist, min_prof)[0, 1]) if total else 0.0
        if np.isnan(cm):
            cm = -1e9
        if np.isnan(cn):
            cn = -1e9
        if cm > best[2]:
            best = (tonic, "maj", cm)
        if cn > best[2]:
            best = (tonic, "min", cn)
    return best[0], best[1]


def _parse_key(key: str) -> Tuple[int, str]:
    key = key.strip()
    mode = "min" if key.lower().endswith("m") and not key.lower().endswith("maj") else "maj"
    name = key[:-1] if mode == "min" else (key[:-3] if key.lower().endswith("maj") else key)
    name = name.strip()
    letter = name[0].upper()
    if letter not in _PC:
        raise ValueError(f"tonalidad inválida: {key}")
    pc = _PC[letter]
    for ch in name[1:]:
        if ch == "#":
            pc += 1
        elif ch == "b":
            pc -= 1
    return pc % 12, mode


def _weighted_chord_fit(pcs_weight, bass_pc, templates):
    """Mejor (raíz, sufijo, puntuación) ajustando plantillas a la MASA de cada
    clase de altura (duración), no a su mera presencia. Una nota de paso breve
    pesa poco; una sensible sostenida, mucho.

    puntuación = dentro − 0.6·fuera − 0.25·(notas del acorde casi ausentes)
                 − pequeña penalización por acordes de 4 notas / aug / sus
                 + 0.12 si la raíz es el bajo.
    Un acorde de 4 notas solo es admisible si su 7ª/6ª suena ≥7 % de la masa
    (evita ver séptimas donde solo hay una nota de paso).
    Devuelve None si no hay masa. (Criterio de midi_index_v2.)"""
    total = sum(w for w in pcs_weight.values() if w > 0)
    if total <= 0:
        return None
    mass = [0.0] * 12
    for pc, w in pcs_weight.items():
        if w > 0:
            mass[pc % 12] += w / total
    best = (None, "", -1e9)
    for root in range(12):
        for suffix, templ in templates.items():
            ivs = sorted(templ)
            seventh = ivs[-1] if len(ivs) >= 4 else None
            if seventh is not None and mass[(root + seventh) % 12] < 0.07:
                continue
            inside = sum(mass[(root + i) % 12] for i in ivs)
            miss = sum(1 for i in ivs if mass[(root + i) % 12] < 0.04)
            pen = (0.05 if seventh is not None else 0.0) \
                + (0.12 if suffix == "aug" else 0.0) \
                + (0.05 if suffix.startswith("sus") else 0.0)
            score = inside - 0.6 * (1.0 - inside) - 0.25 * miss - pen
            if bass_pc is not None and (bass_pc - root) % 12 == 0:
                score += 0.12
            if score > best[2]:
                best = (root, suffix, score)
    return best if best[0] is not None else None


def detect_chord(pcs_weight: Dict[int, float], bass_pc: Optional[int]) -> Tuple[Optional[int], str]:
    """Devuelve (root_pc, sufijo) por mejor ajuste de plantilla ponderado por duración."""
    best = _weighted_chord_fit(pcs_weight, bass_pc, CHORD_TEMPLATES)
    if best is None:
        return (None, "")
    return best[0], best[1]


def roman_of(root_pc: int, tonic_pc: int, mode: str) -> str:
    rel = (root_pc - tonic_pc) % 12
    degs = _MAJ_DEGREES if mode == "maj" else _MIN_DEGREES
    return degs.get(rel, f"?{rel}")


@dataclass
class ChordSpan:
    start_beat: float
    end_beat: float
    root_pc: Optional[int]
    suffix: str
    roman: str


def analyze_harmony(notes: List[Note], tc: TimeContext, key: Optional[str] = None,
                     window_beats: float = 1.0) -> Tuple[int, str, List[ChordSpan]]:
    if key:
        tonic_pc, mode = _parse_key(key)
    else:
        hist = np.zeros(12)
        for n in notes:
            hist[n.pitch % 12] += n.duration_beats(tc)
        tonic_pc, mode = detect_key(hist)

    last_beat = max(n.start_beat(tc) + n.duration_beats(tc) for n in notes)
    n_windows = max(1, int(math.ceil(last_beat / window_beats)))
    spans: List[ChordSpan] = []
    for w in range(n_windows):
        w0, w1 = w * window_beats, (w + 1) * window_beats
        weights: Dict[int, float] = {}
        bass_candidates = []
        for n in notes:
            s, e = n.start_beat(tc), n.start_beat(tc) + n.duration_beats(tc)
            overlap = min(e, w1) - max(s, w0)
            if overlap > 0:
                weights[n.pitch % 12] = weights.get(n.pitch % 12, 0.0) + overlap
                bass_candidates.append(n.pitch)
        bass_pc = (min(bass_candidates) % 12) if bass_candidates else None
        root, suffix = detect_chord(weights, bass_pc)
        roman = roman_of(root, tonic_pc, mode) if root is not None else "?"
        spans.append(ChordSpan(w0, w1, root, suffix, roman))
    return tonic_pc, mode, spans


def chord_at(spans: List[ChordSpan], beat: float) -> Optional[ChordSpan]:
    for sp in spans:
        if sp.start_beat <= beat < sp.end_beat:
            return sp
    return spans[-1] if spans else None


def chord_tone_pcs(chord: Optional[ChordSpan]) -> set:
    if chord is None or chord.root_pc is None:
        return set()
    return {(chord.root_pc + iv) % 12 for iv in CHORD_TEMPLATES.get(chord.suffix, {0, 4, 7})}


def scale_degree(pitch: int, tonic_pc: int, mode: str) -> Optional[int]:
    scale = MAJOR_SCALE if mode == "maj" else MINOR_SCALE
    rel = (pitch - tonic_pc) % 12
    if rel in scale:
        return scale.index(rel) + 1
    return None


# ══════════════════════════════════════════════════════════════════════════════
#  [2] SKYLINE (voz superior / voz inferior) Y PESO MÉTRICO
# ══════════════════════════════════════════════════════════════════════════════

def build_skyline(notes: List[Note]) -> Tuple[List[Note], List[Note]]:
    """Separa la textura en línea superior (melodía) e inferior (bajo) por
    'skyline': en cada instante, la nota más aguda que suena va a melodía y
    la más grave a bajo. Si solo hay una voz, ambas coinciden."""
    if not notes:
        return [], []
    times = sorted(set(n.start for n in notes) | set(n.end for n in notes))
    mel_segs: List[Tuple[int, int, int]] = []
    bass_segs: List[Tuple[int, int, int]] = []
    for t0, t1 in zip(times[:-1], times[1:]):
        active = [n for n in notes if n.start <= t0 < n.end]
        if not active:
            continue
        top = max(active, key=lambda n: n.pitch)
        low = min(active, key=lambda n: n.pitch)
        mel_segs.append((t0, t1, top.pitch))
        bass_segs.append((t0, t1, low.pitch))

    def _merge(segs: List[Tuple[int, int, int]], channel: int) -> List[Note]:
        out: List[Note] = []
        for t0, t1, p in segs:
            if out and out[-1].pitch == p and out[-1].end == t0:
                out[-1] = Note(pitch=p, start=out[-1].start, end=t1, channel=channel)
            else:
                out.append(Note(pitch=p, start=t0, end=t1, channel=channel))
        return out

    mel = _merge(mel_segs, 0)
    bass = _merge(bass_segs, 1)
    return mel, bass


def metric_weights(num: int, subdiv: int) -> np.ndarray:
    """Peso métrico por posición dentro del compás (subdiv subdivisiones por
    tiempo). Tiempo 1 = 1.0, resto decrece por jerarquía métrica simple."""
    n = num * subdiv
    w = np.zeros(n)
    for i in range(n):
        beat_idx = i // subdiv
        sub_idx = i % subdiv
        if beat_idx == 0 and sub_idx == 0:
            w[i] = 1.0
        elif sub_idx == 0 and beat_idx % 2 == 0:
            w[i] = 0.75
        elif sub_idx == 0:
            w[i] = 0.55
        elif sub_idx == subdiv // 2:
            w[i] = 0.35
        else:
            w[i] = 0.15
    return w


def note_metric_weight(note: Note, tc: TimeContext, num: int, subdiv: int, W: np.ndarray) -> float:
    beat = note.start_beat(tc)
    pos_in_bar = beat % num
    idx = int(round(pos_in_bar * subdiv)) % len(W)
    return float(W[idx])


# ══════════════════════════════════════════════════════════════════════════════
#  [3] CLASIFICACIÓN DE NOTAS Y PESO ESTRUCTURAL (heurística simplificada,
#      NO pretende ser un análisis schenkeriano "correcto" — ver cabecera)
# ══════════════════════════════════════════════════════════════════════════════

DEFAULT_WEIGHTS = {
    "CT": 1.0, "PT": 0.4, "NT": 0.35, "APP": 0.3,
    "SUS": 0.45, "ANT": 0.3, "ESC": 0.25, "UNCLASSIFIED": 0.5,
}


def classify_note(note: Note, prev: Optional[Note], nxt: Optional[Note],
                   chord_now: Optional[ChordSpan], mweight: float) -> str:
    pcs_now = chord_tone_pcs(chord_now)
    if (note.pitch % 12) in pcs_now:
        return "CT"
    if prev is not None and nxt is not None:
        d1 = note.pitch - prev.pitch
        d2 = nxt.pitch - note.pitch
        if abs(d1) in (1, 2) and abs(d2) in (1, 2) and (d1 > 0) == (d2 > 0):
            return "PT"
        if abs(d1) in (1, 2) and abs(d2) in (1, 2) and (d1 > 0) != (d2 > 0):
            return "NT"
    if prev is not None and abs(note.pitch - prev.pitch) in (1, 2) and mweight >= 0.5:
        return "APP"
    if nxt is not None and abs(nxt.pitch - note.pitch) in (1, 2) and mweight < 0.4:
        return "ESC"
    if prev is not None and note.pitch == prev.pitch:
        return "SUS"
    return "UNCLASSIFIED"


def structural_weight(function: str, metric_weight: float, duration_beats: float,
                       weights: Optional[Dict[str, float]] = None) -> float:
    weights = weights or DEFAULT_WEIGHTS
    base = weights.get(function, 0.4)
    duration_factor = min(max(duration_beats, 0.0) / 1.0, 1.5) if duration_beats > 0 else 1.0
    duration_factor = max(duration_factor, 0.5)
    return base * (0.5 + 0.5 * metric_weight) * duration_factor


@dataclass
class ScoredNote:
    note: Note
    function: str
    weight: float
    beat: float


def score_voice(voice_notes: List[Note], tc: TimeContext, spans: List[ChordSpan],
                 num: int, subdiv: int, W: np.ndarray) -> List[ScoredNote]:
    scored: List[ScoredNote] = []
    for i, n in enumerate(voice_notes):
        beat = n.start_beat(tc)
        chord_now = chord_at(spans, beat)
        mweight = note_metric_weight(n, tc, num, subdiv, W)
        func = classify_note(n, voice_notes[i - 1] if i > 0 else None,
                              voice_notes[i + 1] if i < len(voice_notes) - 1 else None,
                              chord_now, mweight)
        w = structural_weight(func, mweight, n.duration_beats(tc))
        scored.append(ScoredNote(note=n, function=func, weight=w, beat=beat))
    return scored


# ══════════════════════════════════════════════════════════════════════════════
#  [4] REDUCCIÓN JERÁRQUICA POR TRAMOS (time-span, al estilo GTTM)
#
#  Cada nivel es una DURACIÓN DE TRAMO fija, igual para todas las piezas:
#    0 = 2 compases, 1 = compás, 2 = medio compás, 3 = pulso,
#    4 = medio pulso, 5 = superficie.
#  En cada tramo sobrevive una sola cabeza (la de mayor peso) que ocupa el
#  tramo. Las cabezas se eligen entre las del nivel inmediatamente más fino,
#  así que los niveles están anidados.
# ══════════════════════════════════════════════════════════════════════════════

SURFACE_LEVEL = 5
N_TRANSITIONS = SURFACE_LEVEL      # transiciones k → k+1, k = 0..4
SUBDIV = 4                         # rejilla de semicorchea (en negras)


@dataclass(frozen=True)
class Meter:
    num: int
    den: int
    tpb: int

    @property
    def bar_beats(self) -> float:          # en negras
        return self.num * 4 / self.den

    @property
    def pulse_beats(self) -> float:
        compound = self.den == 8 and self.num in (6, 9, 12)
        return 1.5 if compound else 4 / self.den

    def span_beats(self, level: int) -> float:
        bar, pulse = self.bar_beats, self.pulse_beats
        n_pulses = int(round(bar / pulse))
        half = bar / 2 if n_pulses % 2 == 0 else pulse
        return [2 * bar, bar, half, pulse, pulse / 2][level]

    def span_ticks(self, level: int) -> int:
        return max(1, int(round(self.span_beats(level) * self.tpb)))


def meter_of(mid: MidiData) -> Meter:
    _, num, den = mid.timesig_map[0]
    return Meter(num, den, mid.tpb)


def quantize(notes: List[Note], tpb: int) -> List[Note]:
    grid = tpb / SUBDIV
    out = []
    for n in notes:
        s = int(round(round(n.start / grid) * grid))
        e = int(round(round(n.end / grid) * grid))
        if e > s:
            out.append(Note(pitch=n.pitch, start=s, end=e, channel=n.channel))
    return out


def merge_repeated(notes: List[Note]) -> List[Note]:
    """Funde notas contiguas de igual altura, como hace build_skyline al releer
    un MIDI: así un nivel exportado y releído es idéntico al del dataset."""
    out: List[Note] = []
    for n in notes:
        if out and out[-1].pitch == n.pitch and out[-1].end >= n.start:
            out[-1] = Note(n.pitch, out[-1].start, max(out[-1].end, n.end), channel=n.channel)
        else:
            out.append(n)
    return out


def load_voices(path: str) -> Tuple[MidiData, TimeContext, List[Note], List[Note]]:
    """Melodía y bajo cuantizados. Si el MIDI tiene pistas 'melodia' y 'bajo'
    (las que escribe este programa) se respetan; si no, se usa el skyline.
    La usan igual 'prepare', 'inspect' y 'generate'."""
    mid, tc, all_notes = load_notes(path)
    named = {t.name.lower(): quantize(extract_notes(t), mid.tpb)
             for t in mid.tracks if t.name.lower() in ("melodia", "bajo")}
    if len(named) == 2:
        mel = build_skyline(named["melodia"])[0]
        bass = build_skyline(named["bajo"])[1]
    else:
        mel, bass = build_skyline(quantize(all_notes, mid.tpb))
    return mid, tc, mel, bass


def build_levels(scored: List[ScoredNote], meter: Meter) -> List[List[Note]]:
    """Devuelve [nivel0, ..., nivel4, superficie]."""
    surface = [sn.note for sn in scored]
    levels = [surface]
    heads = list(scored)
    for level in range(SURFACE_LEVEL - 1, -1, -1):
        span = meter.span_ticks(level)
        groups: Dict[int, List[ScoredNote]] = {}
        for sn in heads:
            groups.setdefault(sn.note.start // span, []).append(sn)
        # a igual peso gana la cabeza más temprana
        heads = [max(g, key=lambda x: (x.weight, -x.note.start)) for _, g in sorted(groups.items())]
        end_all = max((n.end for n in surface), default=0)
        notes = []
        for i, sn in enumerate(heads):
            idx = sn.note.start // span
            start = idx * span
            nxt = heads[i + 1].note.start // span * span if i + 1 < len(heads) else None
            # un tramo sin ataques prolonga la cabeza anterior si algo suena en él
            limit = nxt if nxt is not None else -(-end_all // span) * span
            sounding = max(n.end for n in surface if n.start < limit)
            end = min(limit, -(-sounding // span) * span)
            notes.append(Note(sn.note.pitch, start, end, channel=sn.note.channel))
        levels.append(notes)
    levels.reverse()
    return [merge_repeated(lv) for lv in levels]


def estimate_level(mel: List[Note], bass: List[Note], meter: Meter) -> int:
    """Nivel más reducido cuyos tramos contienen como mucho un ataque por voz."""
    for level in range(SURFACE_LEVEL):
        span = meter.span_ticks(level)
        if all(len({n.start // span for n in v}) == len(v) and all(n.start % span == 0 for n in v)
               for v in (mel, bass)):
            return level
    return SURFACE_LEVEL


@dataclass
class PieceReduction:
    path: str
    tpb: int
    tc: TimeContext
    meter: Meter
    tonic_pc: int
    mode: str
    mel_levels: List[List[Note]]       # [0]=más reducido ... [5]=superficie
    bass_levels: List[List[Note]]


def reduce_piece_depths(path: str, key: Optional[str] = None,
                        window_beats: Optional[float] = None) -> PieceReduction:
    """`key` y `window_beats` solo afectan a la elección de cabezas, nunca al
    condicionamiento del modelo (ver conditioning_harmony)."""
    mid, tc, mel, bass = load_voices(path)
    meter = meter_of(mid)
    all_notes = mel + bass
    tonic_pc, mode, spans = analyze_harmony(all_notes, tc, key=key,
                                            window_beats=window_beats or meter.bar_beats)
    num = max(1, int(round(meter.bar_beats)))
    W = metric_weights(num, SUBDIV)
    return PieceReduction(
        path=path, tpb=mid.tpb, tc=tc, meter=meter, tonic_pc=tonic_pc, mode=mode,
        mel_levels=build_levels(score_voice(mel, tc, spans, num, SUBDIV, W), meter),
        bass_levels=build_levels(score_voice(bass, tc, spans, num, SUBDIV, W), meter))


# ══════════════════════════════════════════════════════════════════════════════
#  [6] VOCABULARIO Y TOKENIZACIÓN
# ══════════════════════════════════════════════════════════════════════════════

PAD, BOS, EOS = 0, 1, 2
_N_SPECIAL = 3
_N_LEVEL_TOK = N_TRANSITIONS                           # LEVEL_0..LEVEL_4
_VOICES = ["mel", "bass"]
_N_VOICE_TOK = len(_VOICES)
_KEYS = [f"{pc_name(pc)}_{m}" for pc in range(12) for m in ("maj", "min")]
_N_KEY_TOK = len(_KEYS)                                 # 24
_ROMANS = sorted(set(list(_MAJ_DEGREES.values()) + list(_MIN_DEGREES.values()) + ["?"]))
_N_CHORD_TOK = len(_ROMANS)
_MAX_DUR_BIN = 256                                       # en unidades de semicorchea (subdiv=4)
_N_DUR_TOK = _MAX_DUR_BIN                                # DUR_1..DUR_256
_MIN_PITCH, _MAX_PITCH = 0, 127
_N_PITCH_TOK = (_MAX_PITCH - _MIN_PITCH + 1) + 1         # + REST

_OFF_LEVEL = _N_SPECIAL
_OFF_VOICE = _OFF_LEVEL + _N_LEVEL_TOK
_OFF_KEY = _OFF_VOICE + _N_VOICE_TOK
_OFF_CHORD = _OFF_KEY + _N_KEY_TOK
_OFF_DUR = _OFF_CHORD + _N_CHORD_TOK
_OFF_PITCH = _OFF_DUR + _N_DUR_TOK
_OFF_MARK = _OFF_PITCH + _N_PITCH_TOK
SEP_PREV, SEP_CUR, SEP_NEXT, SEP_OTHER = range(_OFF_MARK, _OFF_MARK + 4)
VOCAB_SIZE = _OFF_MARK + 4
REST_ID = _OFF_PITCH + (_MAX_PITCH - _MIN_PITCH + 1)


def id_level(bucket: int) -> int:
    return _OFF_LEVEL + max(0, min(bucket, _N_LEVEL_TOK - 1))


def id_voice(voice: str) -> int:
    return _OFF_VOICE + (_VOICES.index(voice) if voice in _VOICES else 0)


def id_key(tonic_pc: int, mode: str) -> int:
    name = f"{pc_name(tonic_pc)}_{'maj' if mode == 'maj' else 'min'}"
    return _OFF_KEY + _KEYS.index(name)


def id_chord(roman: str) -> int:
    if roman not in _ROMANS:
        roman = "?"
    return _OFF_CHORD + _ROMANS.index(roman)


def dur_to_bin(duration_beats: float, subdiv: int = 4) -> int:
    units = max(1, int(round(duration_beats * subdiv)))
    return max(1, min(units, _MAX_DUR_BIN))


def bin_to_beats(bin_val: int, subdiv: int = 4) -> float:
    return max(1, bin_val) / subdiv


def id_dur(duration_beats: float, subdiv: int = 4) -> int:
    return _OFF_DUR + (dur_to_bin(duration_beats, subdiv) - 1)


def dur_of_id(tid: int, subdiv: int = 4) -> float:
    return bin_to_beats((tid - _OFF_DUR) + 1, subdiv)


def id_pitch(pitch: Optional[int]) -> int:
    if pitch is None:
        return REST_ID
    p = max(_MIN_PITCH, min(_MAX_PITCH, int(pitch)))
    return _OFF_PITCH + (p - _MIN_PITCH)


def pitch_of_id(tid: int) -> Optional[int]:
    if tid == REST_ID:
        return None
    return _MIN_PITCH + (tid - _OFF_PITCH)


def is_pitch_id(tid: int) -> bool:
    return _OFF_PITCH <= tid < _OFF_PITCH + _N_PITCH_TOK


def is_dur_id(tid: int) -> bool:
    return _OFF_DUR <= tid < _OFF_DUR + _N_DUR_TOK


def window_events(notes: List[Note], t0: int, t1: int) -> List[Tuple[Optional[int], int, int]]:
    """(altura | None=silencio, inicio, fin) que teselan exactamente [t0, t1)."""
    out: List[Tuple[Optional[int], int, int]] = []
    cursor = t0
    for n in notes:
        s, e = max(n.start, cursor), min(n.end, t1)
        if e <= s:
            continue
        if s > cursor:
            out.append((None, cursor, s))
        out.append((n.pitch, s, e))
        cursor = e
    if cursor < t1:
        out.append((None, cursor, t1))
    return out


def conditioning_harmony(mel: List[Note], bass: List[Note], tc: TimeContext, meter: Meter,
                         level: int, key: Optional[str]) -> Tuple[int, str, List[ChordSpan]]:
    """Tonalidad y acordes calculados SOLO a partir del nivel fuente. La usan
    igual 'prepare' y 'generate', así que el objetivo no se filtra a la entrada."""
    window = max(meter.bar_beats, meter.span_beats(level))
    return analyze_harmony(mel + bass, tc, key=key, window_beats=window)


def tokenize_source(own: List[Note], other: List[Note], t0: int, t1: int, level: int,
                    voice: str, tonic_pc: int, mode: str, tc: TimeContext,
                    spans: List[ChordSpan]) -> List[int]:
    """Condicionamiento: nota anterior, ventana, nota siguiente y la otra voz."""
    def note_toks(pitch, s, e):
        ch = chord_at(spans, tc.beat(s))
        return [id_chord(ch.roman if ch else "?"), id_pitch(pitch), id_dur(tc.beat(e - s))]

    toks = [BOS, id_level(level), id_voice(voice), id_key(tonic_pc, mode)]
    prev = [n for n in own if n.start < t0]
    nxt = [n for n in own if n.start >= t1]
    toks.append(SEP_PREV)
    if prev:
        toks += note_toks(prev[-1].pitch, prev[-1].start, prev[-1].end)
    toks.append(SEP_CUR)
    for ev in window_events(own, t0, t1):
        toks += note_toks(*ev)
    toks.append(SEP_NEXT)
    if nxt:
        toks += note_toks(nxt[0].pitch, nxt[0].start, nxt[0].end)
    toks.append(SEP_OTHER)
    for pitch, s, e in window_events(other, t0, t1):
        toks += [id_pitch(pitch), id_dur(tc.beat(e - s))]
    toks.append(EOS)
    return toks


def tokenize_target(notes: List[Note], t0: int, t1: int, tc: TimeContext) -> List[int]:
    toks = [BOS]
    for pitch, s, e in window_events(notes, t0, t1):
        toks += [id_pitch(pitch), id_dur(tc.beat(e - s))]
    toks.append(EOS)
    return toks


def detokenize_notes(token_ids: List[int], start_tick: int, tpb: int,
                     channel: int = 0) -> List[Note]:
    """Pares PITCH,DUR → notas consecutivas; los REST solo avanzan el cursor."""
    notes: List[Note] = []
    cursor, pitch_id = start_tick, None
    for tid in token_ids:
        if is_pitch_id(tid):
            pitch_id = tid
        elif is_dur_id(tid) and pitch_id is not None:
            end = cursor + max(1, int(round(dur_of_id(tid) * tpb)))
            if pitch_of_id(pitch_id) is not None:
                notes.append(Note(pitch_of_id(pitch_id), cursor, end, channel=channel))
            cursor, pitch_id = end, None
    return notes


# ══════════════════════════════════════════════════════════════════════════════
#  [7] CONSTRUCCIÓN DE PARES DE ENTRENAMIENTO (nivel n → nivel n+1)
#
#  Orden de elaboración en cada paso: primero el bajo (viendo la melodía del
#  nivel n) y después la melodía (viendo el bajo ya elaborado, nivel n+1).
# ══════════════════════════════════════════════════════════════════════════════

DEFAULT_CHUNK_SPANS = 4     # tramos del nivel fuente por ventana
DEFAULT_MAX_SRC_LEN = 64
DEFAULT_MAX_TGT_LEN = 96


def windows(mel: List[Note], bass: List[Note], meter: Meter, level: int,
            chunk_spans: int) -> List[Tuple[int, int]]:
    size = meter.span_ticks(level) * chunk_spans
    end = max((n.end for n in mel + bass), default=0)
    bar = int(round(meter.bar_beats * meter.tpb))
    end = -(-end // bar) * bar
    return [(t, min(t + size, end)) for t in range(0, end, size)]


def build_training_pairs(pr: PieceReduction, key: Optional[str] = None,
                         chunk_spans: int = DEFAULT_CHUNK_SPANS
                         ) -> List[Tuple[List[int], List[int]]]:
    pairs: List[Tuple[List[int], List[int]]] = []
    for level in range(N_TRANSITIONS):
        # en algunos compases dos niveles comparten tramo: no hay nada que aprender
        if level + 1 < SURFACE_LEVEL and pr.meter.span_ticks(level) == pr.meter.span_ticks(level + 1):
            continue
        mel, bass = pr.mel_levels[level], pr.bass_levels[level]
        tonic, mode, spans = conditioning_harmony(mel, bass, pr.tc, pr.meter, level, key)
        jobs = (("bass", bass, mel, pr.bass_levels[level + 1]),
                ("mel", mel, pr.bass_levels[level + 1], pr.mel_levels[level + 1]))
        for t0, t1 in windows(mel, bass, pr.meter, level, chunk_spans):
            for voice, own, other, target in jobs:
                if all(ev[0] is None for ev in window_events(own, t0, t1)):
                    continue
                pairs.append((
                    tokenize_source(own, other, t0, t1, level, voice, tonic, mode, pr.tc, spans),
                    tokenize_target(target, t0, t1, pr.tc)))
    return pairs


def _pad(seq: List[int], length: int) -> List[int]:
    if len(seq) > length:
        raise ValueError(f"secuencia de {len(seq)} tokens > máximo {length}")
    return seq + [PAD] * (length - len(seq))


def prepare_dataset(corpus_dir: str, out_path: str, chunk_spans: int = DEFAULT_CHUNK_SPANS,
                    window_beats: Optional[float] = None, key: Optional[str] = None,
                    val_frac: float = 0.15, seed: int = 42,
                    max_src_len: int = DEFAULT_MAX_SRC_LEN,
                    max_tgt_len: int = DEFAULT_MAX_TGT_LEN, verbose: bool = True) -> dict:
    corpus = Path(corpus_dir)
    files = sorted(list(corpus.rglob("*.mid")) + list(corpus.rglob("*.midi")))
    if not files:
        raise ValueError(f"no se encontraron ficheros .mid/.midi en {corpus_dir}")

    file_list = list(files)
    random.Random(seed).shuffle(file_list)
    n_val_files = max(1, int(round(len(file_list) * val_frac))) if len(file_list) > 3 else 0
    val_files = set(str(f) for f in file_list[:n_val_files])

    all_src, all_tgt, all_split = [], [], []
    n_ok, n_fail, n_long = 0, 0, 0
    for f in files:
        try:
            pr = reduce_piece_depths(str(f), key=key, window_beats=window_beats)
            pairs = build_training_pairs(pr, key=key, chunk_spans=chunk_spans)
        except Exception as e:
            n_fail += 1
            if verbose:
                print(f"  [aviso] omitido {f.name}: {e}")
            continue
        got = 0
        for src_tok, tgt_tok in pairs:
            if len(src_tok) > max_src_len or len(tgt_tok) > max_tgt_len:
                n_long += 1
                continue
            all_src.append(_pad(src_tok, max_src_len))
            all_tgt.append(_pad(tgt_tok, max_tgt_len))
            all_split.append(1 if str(f) in val_files else 0)
            got += 1
        n_ok += bool(got)
        if verbose:
            print(f"  [ok] {f.name}: {got} pares")

    if not all_src:
        raise ValueError("no se generó ningún par de entrenamiento válido a partir del corpus")

    split_arr = np.array(all_split, dtype=np.int8)
    meta = {
        "version": VERSION, "vocab_size": VOCAB_SIZE,
        "max_src_len": max_src_len, "max_tgt_len": max_tgt_len,
        "chunk_spans": chunk_spans, "n_pairs": len(all_src),
        "n_files_ok": n_ok, "n_files_failed": n_fail, "n_pairs_too_long": n_long,
        "n_val_pairs": int(split_arr.sum()), "n_train_pairs": int((split_arr == 0).sum()),
    }
    np.savez_compressed(_ensure_parent(out_path), src=np.array(all_src, dtype=np.int32),
                        tgt=np.array(all_tgt, dtype=np.int32), split=split_arr,
                        meta=json.dumps(meta))
    if verbose:
        print(f"\nDataset guardado en {out_path}")
        print(f"  ficheros OK: {n_ok}   ficheros omitidos: {n_fail}   pares demasiado largos: {n_long}")
        print(f"  pares train: {meta['n_train_pairs']}   pares val: {meta['n_val_pairs']}")
    return meta


# ══════════════════════════════════════════════════════════════════════════════
#  [8] MODELO — Transformer encoder-decoder pequeño (torch, import perezoso)
# ══════════════════════════════════════════════════════════════════════════════

def _build_model(vocab_size: int, d_model: int = 128, nhead: int = 4,
                  num_layers: int = 3, dim_ff: int = 256, dropout: float = 0.1,
                  max_len: int = 96):
    import torch
    import torch.nn as nn
    import warnings
    warnings.filterwarnings("ignore", message=".*nested tensor.*", category=UserWarning)

    class Seq2SeqTransformer(nn.Module):
        def __init__(self):
            super().__init__()
            self.d_model = d_model
            self.tok_emb = nn.Embedding(vocab_size, d_model, padding_idx=PAD)
            self.pos_emb = nn.Embedding(max_len, d_model)
            enc_layer = nn.TransformerEncoderLayer(d_model, nhead, dim_ff, dropout,
                                                    batch_first=True)
            dec_layer = nn.TransformerDecoderLayer(d_model, nhead, dim_ff, dropout,
                                                    batch_first=True)
            self.encoder = nn.TransformerEncoder(enc_layer, num_layers)
            self.decoder = nn.TransformerDecoder(dec_layer, num_layers)
            self.out_proj = nn.Linear(d_model, vocab_size)
            self.dropout = nn.Dropout(dropout)

        def _embed(self, ids):
            L = ids.size(1)
            pos = torch.arange(L, device=ids.device).unsqueeze(0).clamp(max=max_len - 1)
            return self.dropout(self.tok_emb(ids) * math.sqrt(self.d_model) + self.pos_emb(pos))

        def encode(self, src):
            src_pad_mask = (src == PAD)
            memory = self.encoder(self._embed(src), src_key_padding_mask=src_pad_mask)
            return memory, src_pad_mask

        def decode(self, tgt_in, memory, src_pad_mask):
            L = tgt_in.size(1)
            causal = torch.triu(torch.ones(L, L, device=tgt_in.device, dtype=torch.bool), diagonal=1)
            tgt_pad_mask = (tgt_in == PAD)
            out = self.decoder(self._embed(tgt_in), memory, tgt_mask=causal,
                                tgt_key_padding_mask=tgt_pad_mask,
                                memory_key_padding_mask=src_pad_mask)
            return self.out_proj(out)

        def forward(self, src, tgt_in):
            memory, src_pad_mask = self.encode(src)
            return self.decode(tgt_in, memory, src_pad_mask)

    return Seq2SeqTransformer()


# ══════════════════════════════════════════════════════════════════════════════
#  [9] ENTRENADOR
# ══════════════════════════════════════════════════════════════════════════════

class Trainer:
    CHECKPOINT_NAME = "checkpoint.pt"
    BEST_NAME = "best_model.pt"
    HISTORY_NAME = "history.json"
    CONFIG_NAME = "model_config.json"

    def __init__(self, model, optimizer, model_dir: Path, patience: int = 20):
        self.model = model
        self.optimizer = optimizer
        self.model_dir = model_dir
        self.patience = patience
        self.history = {"train": [], "val": []}
        self.best_val_loss = float("inf")
        self.no_improve = 0
        self.start_epoch = 0

    def save_checkpoint(self, epoch: int, val_loss: float, is_best: bool):
        import torch
        state = {"epoch": epoch, "model_state": self.model.state_dict(),
                  "optimizer_state": self.optimizer.state_dict(),
                  "best_val_loss": self.best_val_loss, "no_improve": self.no_improve,
                  "history": self.history}
        torch.save(_ensure_parent(state), self.model_dir / self.CHECKPOINT_NAME)
        if is_best:
            torch.save(_ensure_parent(state), self.model_dir / self.BEST_NAME)
        with open(_ensure_parent(self.model_dir / self.HISTORY_NAME), "w") as f:
            json.dump(self.history, f, indent=2)

    def load_checkpoint(self):
        import torch
        path = self.model_dir / self.CHECKPOINT_NAME
        if not path.exists():
            print("[train] Entrenando desde cero.")
            return
        state = torch.load(path, map_location="cpu", weights_only=False)
        self.model.load_state_dict(state["model_state"])
        self.optimizer.load_state_dict(state["optimizer_state"])
        self.best_val_loss = state["best_val_loss"]
        self.no_improve = state["no_improve"]
        self.history = state["history"]
        self.start_epoch = state["epoch"] + 1
        print(f"[train] Reanudando desde época {self.start_epoch} "
              f"(mejor val={self.best_val_loss:.4f})")

    def _run_epoch(self, loader, training: bool):
        import torch
        import torch.nn.functional as F
        self.model.train(training)
        total, n_batches = 0.0, 0
        device = next(self.model.parameters()).device
        ctx = torch.enable_grad() if training else torch.no_grad()
        with ctx:
            for src, tgt in loader:
                src, tgt = src.to(device), tgt.to(device)
                tgt_in, tgt_out = tgt[:, :-1], tgt[:, 1:]
                logits = self.model(src, tgt_in)
                loss = F.cross_entropy(logits.reshape(-1, logits.size(-1)),
                                        tgt_out.reshape(-1), ignore_index=PAD)
                if training:
                    self.optimizer.zero_grad()
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                    self.optimizer.step()
                total += loss.item()
                n_batches += 1
        return total / max(n_batches, 1)

    def train(self, train_loader, val_loader, n_epochs: int, resume: bool = False):
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model.to(device)
        self.model_dir.mkdir(parents=True, exist_ok=True)
        if resume:
            self.load_checkpoint()

        print(f"\n{'═'*64}")
        print("  SCHENKER COMPOSER — Entrenamiento")
        print(f"  Épocas máx.: {n_epochs}   Early stopping: {self.patience}")
        print(f"  Dispositivo: {device}   Modelo dir: {self.model_dir}")
        print(f"{'═'*64}\n")

        for epoch in range(self.start_epoch, n_epochs):
            train_loss = self._run_epoch(train_loader, training=True)
            val_loss = self._run_epoch(val_loader, training=False) if val_loader is not None else train_loss
            self.history["train"].append(train_loss)
            self.history["val"].append(val_loss)
            is_best = val_loss < self.best_val_loss
            if is_best:
                self.best_val_loss = val_loss
                self.no_improve = 0
            else:
                self.no_improve += 1
            print(f"  época {epoch+1:>4}/{n_epochs}  train={train_loss:.4f}  "
                  f"val={val_loss:.4f}{'  *mejor*' if is_best else ''}")
            self.save_checkpoint(epoch, val_loss, is_best)
            if self.no_improve >= self.patience:
                print(f"\n  Early stopping tras {self.patience} épocas sin mejora.")
                break
        print(f"\n  Mejor val loss: {self.best_val_loss:.4f}")
        print(f"  Checkpoints en: {self.model_dir}/")


# ══════════════════════════════════════════════════════════════════════════════
#  [10] ENTRENAMIENTO — dataset PyTorch + comando CLI
# ══════════════════════════════════════════════════════════════════════════════

def _load_npz_dataset(path: str):
    data = np.load(path, allow_pickle=False)
    meta = json.loads(str(data["meta"]))
    return data["src"], data["tgt"], data["split"], meta


def cmd_prepare(args):
    prepare_dataset(args.corpus, args.out, chunk_spans=args.chunk_spans,
                     window_beats=args.window, key=args.key,
                     val_frac=args.val_frac, seed=args.seed,
                     max_src_len=args.max_src_len, max_tgt_len=args.max_tgt_len)
    return 0


def cmd_train(args):
    import torch
    from torch.utils.data import TensorDataset, DataLoader

    src, tgt, split, meta = _load_npz_dataset(args.dataset)
    if meta.get("version") != VERSION or meta["vocab_size"] != VOCAB_SIZE:
        raise ValueError("dataset de otra versión: regenéralo con 'prepare'")

    src_t = torch.tensor(src, dtype=torch.long)
    tgt_t = torch.tensor(tgt, dtype=torch.long)
    train_mask = split == 0
    val_mask = split == 1
    if not val_mask.any():
        val_mask = train_mask

    train_ds = TensorDataset(src_t[train_mask], tgt_t[train_mask])
    val_ds = TensorDataset(src_t[val_mask], tgt_t[val_mask])
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False)

    max_len = max(meta["max_src_len"], meta["max_tgt_len"])
    model = _build_model(VOCAB_SIZE, d_model=args.d_model, nhead=args.nhead,
                          num_layers=args.num_layers, dim_ff=args.dim_ff,
                          dropout=args.dropout, max_len=max_len)
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)

    model_dir = Path(args.model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    config = {
        "vocab_size": VOCAB_SIZE, "d_model": args.d_model, "nhead": args.nhead,
        "num_layers": args.num_layers, "dim_ff": args.dim_ff, "dropout": args.dropout,
        "max_len": max_len, "max_src_len": meta["max_src_len"], "max_tgt_len": meta["max_tgt_len"],
        "chunk_spans": meta["chunk_spans"], "version": VERSION,
    }
    with open(model_dir / Trainer.CONFIG_NAME, "w") as f:
        json.dump(config, f, indent=2)

    trainer = Trainer(model, optimizer, model_dir, patience=args.patience)
    trainer.train(train_loader, val_loader, n_epochs=args.epochs, resume=args.resume)
    return 0


def _load_trained_model(model_dir: Path):
    import torch
    with open(model_dir / Trainer.CONFIG_NAME) as f:
        config = json.load(f)
    if config.get("version") != VERSION:
        raise ValueError("modelo de otra versión: regenera el dataset y reentrena")
    model = _build_model(config["vocab_size"], d_model=config["d_model"], nhead=config["nhead"],
                          num_layers=config["num_layers"], dim_ff=config["dim_ff"],
                          dropout=config["dropout"], max_len=config["max_len"])
    best_path = model_dir / Trainer.BEST_NAME
    ckpt_path = model_dir / Trainer.CHECKPOINT_NAME
    path = best_path if best_path.exists() else ckpt_path
    if not path.exists():
        raise FileNotFoundError(f"no hay ningún checkpoint en {model_dir}; entrena primero con 'train'")
    state = torch.load(path, map_location="cpu", weights_only=False)
    model.load_state_dict(state["model_state"])
    model.eval()
    return model, config


def generate_tokens(model, src_ids: List[int], total_units: int, max_len: int,
                    temperature: float = 0.9, top_k: int = 0, device: str = "cpu",
                    step: int = 1) -> List[int]:
    """Decodificación restringida: alterna PITCH/DUR y las duraciones suman
    exactamente la ventana, así no hace falta reescalar después. `step` es la
    duración mínima (semicorcheas) que admite el nivel de destino."""
    import torch
    model.to(device)
    src = torch.tensor([src_ids], dtype=torch.long, device=device)
    ys, remaining = [BOS], total_units
    with torch.no_grad():
        memory, src_pad_mask = model.encode(src)
        while remaining > 0 and len(ys) + 3 <= max_len:
            for want_dur in (False, True):
                y = torch.tensor([ys], dtype=torch.long, device=device)
                logits = model.decode(y, memory, src_pad_mask)[0, -1]
                lo, n = (_OFF_DUR, min(remaining, _N_DUR_TOK)) if want_dur \
                    else (_OFF_PITCH, _N_PITCH_TOK)
                allowed = logits[lo:lo + n]
                if want_dur:
                    units = torch.arange(1, n + 1, device=allowed.device)
                    ok = (units % step == 0) | (units == remaining)
                    allowed = allowed.masked_fill(~ok, float("-inf"))
                if temperature <= 0:
                    choice = int(torch.argmax(allowed))
                else:
                    allowed = allowed / max(temperature, 1e-6)
                    if top_k and top_k < allowed.size(-1):
                        cut = torch.topk(allowed, top_k).values[-1]
                        allowed = allowed.masked_fill(allowed < cut, float("-inf"))
                    choice = int(torch.multinomial(torch.softmax(allowed, -1), 1))
                ys.append(lo + choice)
            remaining -= choice + 1
    if remaining > 0:               # se agotó la longitud: alarga la última nota
        extra = (ys[-1] - _OFF_DUR + 1) + remaining
        ys[-1] = _OFF_DUR + min(extra, _N_DUR_TOK) - 1
    return ys + [EOS]


# ══════════════════════════════════════════════════════════════════════════════
#  [11] GENERACIÓN (comando 'generate')
# ══════════════════════════════════════════════════════════════════════════════

def elaborate_voice(own: List[Note], other: List[Note], voice: str, model, config: dict,
                    level: int, tonic_pc: int, mode: str, tc: TimeContext, meter: Meter,
                    spans: List[ChordSpan], win: List[Tuple[int, int]],
                    temperature: float, top_k: int, device: str) -> List[Note]:
    out: List[Note] = []
    for t0, t1 in win:
        if all(ev[0] is None for ev in window_events(own, t0, t1)):
            continue
        src = tokenize_source(own, other, t0, t1, level, voice, tonic_pc, mode, tc, spans)
        units = int(round(tc.beat(t1 - t0) * SUBDIV))
        step = 1 if level + 1 == SURFACE_LEVEL else \
            max(1, int(round(meter.span_beats(level + 1) * SUBDIV)))
        ids = generate_tokens(model, _pad(src, config["max_src_len"]), units,
                              config["max_tgt_len"], temperature, top_k, device, step)
        out.extend(detokenize_notes(ids, t0, meter.tpb, channel=own[0].channel))
    return merge_repeated(out)


def write_voices(path: str, mel: List[Note], bass: List[Note], meter: Meter,
                 tempo_map: List[Tuple[int, int]]):
    tempo_trk = make_tempo_track(meter.tpb, bpm=60_000_000 / tempo_map[0][1],
                                 num=meter.num, den=meter.den)
    tracks = [tempo_trk]
    for name, notes, ch, vel in (("melodia", mel, 0, 88), ("bajo", bass, 1, 78)):
        trk = MidiTrackData(name=name)
        for n in notes:
            trk.events.append(MidiEvent(abs=n.start, kind="note_on", channel=ch, pitch=n.pitch, vel=vel))
            trk.events.append(MidiEvent(abs=n.end, kind="note_off", channel=ch, pitch=n.pitch, vel=0))
        tracks.append(trk)
    write_midi(MidiData(fmt=1, tpb=meter.tpb, tracks=tracks), path)


def cmd_generate(args):
    import torch
    torch.manual_seed(args.seed)
    model, config = _load_trained_model(Path(args.model_dir))
    device = "cuda" if torch.cuda.is_available() else "cpu"

    mid, tc, mel, bass = load_voices(args.midi)
    meter = meter_of(mid)

    voices = set(args.voices.split(","))
    if not voices or voices - {"mel", "bass"}:
        raise ValueError("--voices admite mel, bass o mel,bass")
    level = args.level if args.level is not None else estimate_level(mel, bass, meter)
    if not 0 <= level < SURFACE_LEVEL:
        raise ValueError(f"nivel fuente {level}: solo se puede elaborar desde 0..{SURFACE_LEVEL - 1}")

    densest = estimate_level(mel, bass, meter)
    if densest > level:
        raise ValueError(f"la entrada es más densa que el nivel {level} (corresponde al {densest}); "
                         f"redúcela antes con 'inspect --export-levels'")

    done = 0
    tonic_pc, mode = None, None
    for lv in range(level, SURFACE_LEVEL):
        if done >= max(1, args.iterations):
            break
        if lv + 1 < SURFACE_LEVEL and meter.span_ticks(lv) == meter.span_ticks(lv + 1):
            continue
        tonic_pc, mode, spans = conditioning_harmony(mel, bass, tc, meter, lv, args.key)
        win = windows(mel, bass, meter, lv, config["chunk_spans"])
        common = (model, config, lv, tonic_pc, mode, tc, meter, spans, win,
                  args.temperature, args.top_k, device)
        if "bass" in voices:
            bass = elaborate_voice(bass, mel, "bass", *common)
        if "mel" in voices:
            mel = elaborate_voice(mel, bass, "mel", *common)
        done += 1
        print(f"  nivel {lv} → {lv + 1}: melodía {len(mel)} notas, bajo {len(bass)} notas")

    write_voices(args.output, mel, bass, meter, mid.tempo_map)
    if done < args.iterations:
        print(f"  [aviso] superficie alcanzada tras {done} iteraciones")
    print(f"\n  Tonalidad del condicionamiento: {pc_name(tonic_pc)}{'m' if mode == 'min' else ''}")
    print(f"  MIDI generado: {args.output}")
    return 0


# ══════════════════════════════════════════════════════════════════════════════
#  [12] INSPECCIÓN (comando 'inspect' — versión ligera de schenkerian_reducer.py)
# ══════════════════════════════════════════════════════════════════════════════

def cmd_inspect(args):
    pr = reduce_piece_depths(args.midi, key=args.key, window_beats=args.window)
    print(f"\n  Reducción de {args.midi}  "
          f"({pc_name(pr.tonic_pc)}{'m' if pr.mode == 'min' else ''}, {pr.meter.num}/{pr.meter.den})")
    for lv, notes in enumerate(pr.mel_levels):
        span = f"tramo {pr.meter.span_beats(lv):g} negras" if lv < SURFACE_LEVEL else "superficie"
        names = [pc_name(n.pitch) + str(n.pitch // 12 - 1) for n in notes[:12]]
        print(f"    nivel {lv} ({span}): mel {len(notes)}, bajo {len(pr.bass_levels[lv])}  "
              f"{names}{' ...' if len(notes) > 12 else ''}")
    if args.export_levels:
        mid = read_midi(args.midi)
        stem = Path(args.midi).stem
        for lv in range(SURFACE_LEVEL + 1):
            write_voices(str(Path(args.export_levels) / f"{stem}.nivel{lv}.mid"),
                         pr.mel_levels[lv], pr.bass_levels[lv], pr.meter, mid.tempo_map)
        print(f"\n  Niveles exportados en: {args.export_levels}/")
    return 0


# ══════════════════════════════════════════════════════════════════════════════
#  [13] CORPUS SINTÉTICO (comando 'synth-corpus' — para pruebas sin corpus real)
# ══════════════════════════════════════════════════════════════════════════════

def _make_synthetic_piece(rng: random.Random, tpb: int = 480) -> MidiData:
    """Genera una melodía tonal simple (progresión I-IV-V-I con ornamentación
    de notas de paso/vecinas) más un bajo por fundamentales, útil solo para
    probar el pipeline end-to-end con datos sintéticos controlados."""
    tonic = rng.choice([60, 62, 64, 65, 67])
    scale = [tonic + iv for iv in MAJOR_SCALE] + [tonic + 12]
    progression = rng.choice([
        [0, 3, 4, 0], [0, 5, 3, 4, 0], [0, 4, 0, 3, 4, 0], [0, 3, 4, 4, 0],
    ])
    chord_tones = {0: [0, 2, 4], 3: [3, 5, 0], 4: [4, 6, 1], 5: [5, 0, 2]}

    trk_mel = MidiTrackData(name="melodia")
    trk_bass = MidiTrackData(name="bajo")
    t = 0
    prev_deg = 0
    for deg in progression:
        for _ in range(rng.choice([2, 4])):
            ct = chord_tones.get(deg, [0, 2, 4])
            if rng.random() < 0.55:
                target_deg = rng.choice(ct)
            else:
                target_deg = (prev_deg + rng.choice([-1, 1])) % 7
            pitch = scale[target_deg % len(scale)]
            dur = rng.choice([tpb, tpb, tpb // 2, tpb // 2, tpb * 2])
            trk_mel.events.append(MidiEvent(abs=t, kind="note_on", pitch=pitch, vel=92, channel=0))
            trk_mel.events.append(MidiEvent(abs=t + dur, kind="note_off", pitch=pitch, vel=0, channel=0))
            t += dur
            prev_deg = target_deg
        bass_pitch = scale[deg % len(scale)] - 12
        bass_dur = 4 * tpb
        b_start = t - bass_dur if t >= bass_dur else 0
    # bajo simple: una fundamental por acorde de la progresión, alineada por compás
    bt = 0
    bar_ticks = 4 * tpb
    for deg in progression:
        bass_pitch = scale[deg % len(scale)] - 12
        trk_bass.events.append(MidiEvent(abs=bt, kind="note_on", pitch=bass_pitch, vel=80, channel=1))
        trk_bass.events.append(MidiEvent(abs=bt + bar_ticks, kind="note_off", pitch=bass_pitch, vel=0, channel=1))
        bt += bar_ticks
    total = max(t, bt)
    tempo_trk = make_tempo_track(tpb, bpm=100, num=4, den=4)
    return MidiData(fmt=1, tpb=tpb, tracks=[tempo_trk, trk_mel, trk_bass],
                     tempo_map=[(0, 500000)], timesig_map=[(0, 4, 4)])


def cmd_synth_corpus(args):
    rng = random.Random(args.seed)
    outdir = Path(args.out_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    for i in range(args.n):
        mid = _make_synthetic_piece(rng)
        write_midi(mid, str(outdir / f"synth_{i:03d}.mid"))
    print(f"  {args.n} MIDIs sintéticos escritos en {outdir}/")
    print("  (uso exclusivo de prueba: melodías tonales I-IV-V-I con vecinas/pasos, "
          "no pretenden tener valor musical propio)")
    return 0


# ══════════════════════════════════════════════════════════════════════════════
#  [14] CLI
# ══════════════════════════════════════════════════════════════════════════════

def build_argparser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="schenker_composer.py",
        description="Recomposición neuronal por niveles de reducción schenkeriana.")
    sub = ap.add_subparsers(dest="command", required=True)

    p_synth = sub.add_parser("synth-corpus", help="Genera MIDIs sintéticos para probar el pipeline")
    p_synth.add_argument("out_dir")
    p_synth.add_argument("--n", type=int, default=30)
    p_synth.add_argument("--seed", type=int, default=42)

    p_insp = sub.add_parser("inspect", help="Muestra la reducción schenkeriana interna de un MIDI")
    p_insp.add_argument("midi")
    p_insp.add_argument("--key")
    p_insp.add_argument("--window", type=float, default=None)
    p_insp.add_argument("--export-levels")

    p_prep = sub.add_parser("prepare", help="Corpus de MIDIs → dataset de pares (nivel n, nivel n+1)")
    p_prep.add_argument("corpus")
    p_prep.add_argument("--out", default="dataset.npz")
    p_prep.add_argument("--key")
    p_prep.add_argument("--window", type=float, default=None)
    p_prep.add_argument("--chunk-spans", type=int, default=DEFAULT_CHUNK_SPANS)
    p_prep.add_argument("--max-src-len", type=int, default=DEFAULT_MAX_SRC_LEN)
    p_prep.add_argument("--max-tgt-len", type=int, default=DEFAULT_MAX_TGT_LEN)
    p_prep.add_argument("--val-frac", type=float, default=0.15)
    p_prep.add_argument("--seed", type=int, default=42)

    p_train = sub.add_parser("train", help="Entrena el Transformer encoder-decoder")
    p_train.add_argument("dataset")
    p_train.add_argument("--model-dir", default="modelo_schenker/")
    p_train.add_argument("--epochs", type=int, default=100)
    p_train.add_argument("--batch-size", type=int, default=32)
    p_train.add_argument("--lr", type=float, default=3e-4)
    p_train.add_argument("--patience", type=int, default=20)
    p_train.add_argument("--d-model", type=int, default=128)
    p_train.add_argument("--nhead", type=int, default=4)
    p_train.add_argument("--num-layers", type=int, default=3)
    p_train.add_argument("--dim-ff", type=int, default=256)
    p_train.add_argument("--dropout", type=float, default=0.1)
    p_train.add_argument("--resume", action="store_true")

    p_gen = sub.add_parser("generate", help="Eleva un MIDI de un nivel n al nivel n+1 (elaboración)")
    p_gen.add_argument("midi")
    p_gen.add_argument("--model-dir", default="modelo_schenker/")
    p_gen.add_argument("--output", default="salida_elaborada.mid")
    p_gen.add_argument("--level", type=int, default=None,
                        help="nivel de la entrada, 0..4 (por defecto se estima por densidad)")
    p_gen.add_argument("--iterations", type=int, default=1,
                        help="niveles consecutivos a elaborar")
    p_gen.add_argument("--voices", default="mel,bass", help="mel | bass | mel,bass")
    p_gen.add_argument("--key")
    p_gen.add_argument("--temperature", type=float, default=0.9)
    p_gen.add_argument("--top-k", type=int, default=0)
    p_gen.add_argument("--seed", type=int, default=42)

    return ap


def main():
    ap = build_argparser()
    args = ap.parse_args()
    if getattr(args, "seed", None) is not None:
        random.seed(args.seed)
    dispatch = {
        "synth-corpus": cmd_synth_corpus,
        "inspect": cmd_inspect,
        "prepare": cmd_prepare,
        "train": cmd_train,
        "generate": cmd_generate,
    }
    try:
        return dispatch[args.command](args)
    except Exception as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
