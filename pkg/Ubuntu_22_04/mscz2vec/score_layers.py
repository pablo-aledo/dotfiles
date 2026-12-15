#!/usr/bin/env python3
"""
score_layers.py — Score Layers: capas de anotación compartidas de un MIDI
(compás, tonalidad, acorde, función de nota y árbol de prolongación)
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
La suite reimplementa el mismo análisis en cada herramienta: detect_key está
definida en ~19 ficheros, hay ~20 detectores de acordes por plantillas y
read_midi aparece en 13. Cada copia decide por su cuenta («acorde = plantilla
por compás»), así que un mismo MIDI recibe armonías distintas según quién lo
mire. Esta herramienta es el SERVICIO ÚNICO: analiza una vez y deja el
resultado como CAPAS ALINEADAS EN EL TIEMPO (JSON) que cualquier otra
herramienta puede leer en lugar de re-analizar.

TÉCNICA (en vez de plantillas por compás):
  [1] ACORDES por inferencia semi-markoviana (Viterbi por segmentos): el
      ritmo armónico NO se supone «un acorde por compás»; se infiere. Cada
      segmento de 1-8 pulsos se puntúa con un modelo de emisión a nivel de
      NOTA: cada nota es «nota de acorde» (probabilidad alta) o «nota
      ornamental» (probabilidad que sube si la nota es corta y cae en parte
      débil). Así el análisis separa acorde y adorno a la vez, sin reglas
      ad hoc de notas de paso.
  [2] TONALIDAD con un HMM de 24 estados sobre el perfil de clases de altura
      (Krumhansl-Kessler) con penalización de cambio ligada a la distancia
      en el círculo de quintas (modular a una tonalidad vecina es barato).
  [3] INFERENCIA CONJUNTA por coordenadas alternas: tonalidad → acordes →
      tonalidad reestimada con la evidencia de los acordes → acordes (2
      rondas). Las transiciones entre acordes se expresan en GRADOS relativos
      a la tonalidad vigente (72×72 estados), no en acordes absolutos.
  [4] APRENDIZAJE: la tabla de transiciones parte de un prior funcional
      (quintas descendentes, resoluciones V→I, diatonismo, dominantes
      secundarias) y se refina con «train» (EM duro / Viterbi training) sobre
      tu corpus: decodifica, cuenta transiciones y mezcla con el prior.
  [5] REDUCCIÓN con un análisis sintáctico global (CKY, O(n³)) de ÁRBOLES DE
      PROLONGACIÓN sobre la línea superior: cada triángulo (i, j, k) dice que
      la nota j elabora la conexión estructural i→k (nota de paso, bordadura,
      arpegio, repetición). Se obtiene el árbol óptimo, el reparto a
      posteriori de la división raíz (ambigüedad del análisis) y los niveles
      de reducción. A diferencia de una reducción greedy por umbrales, el
      óptimo es GLOBAL y sus pesos son rasgos explícitos y ajustables.

HONESTIDAD (leer antes de confiar):
  · El prior funcional es de teoría tonal occidental (barroco-romántico).
    Para jazz, modal o música no tonal entrena con «train».
  · El vocabulario de acordes es M, m, dim, 7, m7, maj7 (72 estados + N).
    Las sus, aumentadas y novenas se proyectan al más cercano.
  · El árbol de prolongación es una HIPÓTESIS analítica (hay varios análisis
    válidos); por eso se informa la ambigüedad. No es un análisis de Schenker.
  · Usa el compás declarado (primer cambio de compás y siguientes). Si el
    MIDI declara un compás falso, corrígelo antes con midi_meter.py o fuerza
    --meter N/D.

CAPAS DE SALIDA (JSON, extensión .layers.json):
  meta     fichero, tpb, tempo, compás(es), nº de compases, versión
  keys     tramos de tonalidad: compases, tónica, modo, confianza
  chords   segmentos: inicio/fin en pulsos, compás, símbolo, número romano,
           función (T/S/D/X), tonalidad vigente, confianza
  bars     por compás: tonalidad, acordes y % de notas ornamentales
  notes    (con --notes) por nota: rol CT/NCT, grado del acorde (R/3/5/7) y
           subtipo (paso, bordadura, apoyatura, retardo, escapada, anticip.)
  tree     (con --tree) árbol de prolongación, niveles y ambigüedad

COMO MÓDULO:
  from score_layers import read_midi, write_midi, analyze_midi, analyze_notes
  layers = analyze_midi("obra.mid", with_notes=True, with_tree=True)
  for ch in layers["chords"]: print(ch["start"], ch["symbol"], ch["roman"])

DEPENDENCIAS: numpy (nada más; lee y escribe MIDI con su propio lector SMF)

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  analyze    MIDI → capas JSON (+ tabla por compás con --text)
  show       MIDI o JSON de capas → tabla legible por compás y cifrado
  reduce     MIDI → MIDI con la línea superior reducida a un nivel N
  train      carpeta de MIDIs → modelo de transiciones (EM duro)
  selftest   piezas sintéticas con acordes conocidos → exactitud medida

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  analyze  midi [--output F] [--notes] [--tree] [--text] [--model F]
           [--meter N/D] [--trans-weight F] [--min-seg N] [--max-tree-notes N]
           [--rounds N] [--quiet]
  show     entrada [--model F] [--meter N/D] [--notes]
  reduce   midi [--level N | --keep FRAC] [--output F] [--max-tree-notes N] [--with-bass]
  train    dir [--output F] [--iters N] [--max-files N] [--meter N/D]
  selftest [--pieces N] [--seed N]
  (global) --no-color

  --trans-weight F   Peso de las transiciones entre acordes (default 0.6).
                     Más alto = menos cambios de acorde.
  --min-seg N        Duración mínima de un acorde en pulsos (default 1)
  --rounds N         Rondas de inferencia conjunta clave↔acorde (default 2)
  --level N          Nivel de reducción: 0 = solo extremos, mayor = más notas
  --keep FRAC        Alternativa a --level: conserva ≈ esa fracción de notas (0-1)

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
midi             file  io=in ext=mid required
--output         file  io=out ext=json
--notes          bool  default=false
--tree           bool  default=false
--text           bool  default=false
--model          file  io=in ext=json
--meter          str   typical=4/4
--trans-weight   float default=0.6 min=0 max=3
--min-seg        int   default=1 min=1 max=8
--max-tree-notes int   default=100 min=8 max=160
--rounds         int   default=2 min=1 max=4
--quiet          bool  default=false
[show]
input            file  io=in required
--model          file  io=in ext=json
--meter          str
--notes          bool  default=false
[reduce]
midi             file  io=in ext=mid required
--level          int   default=2 min=0 max=12
--output         file  io=out ext=mid
--max-tree-notes int   default=100 min=8 max=160
--with-bass      bool  default=false
--keep           float min=0 max=1
[train]
dir              dir   io=in required
--output         file  io=out ext=json default=score_layers.model.json
--iters          int   default=2 min=1 max=6
--max-files      int   default=200 min=1
--meter          str
[selftest]
--pieces         int   default=24 min=1
--seed           int   default=0
[*]
--no-color       bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python score_layers.py analyze obra.mid --text
  python score_layers.py analyze obra.mid --notes --tree --output obra.layers.json
  python score_layers.py show obra.layers.json
  python score_layers.py show obra.mid --notes
  python score_layers.py reduce obra.mid --level 2 --output obra_nivel2.mid
  python score_layers.py train ./midis/ --iters 3 --output mi_corpus.model.json
  python score_layers.py analyze obra.mid --model mi_corpus.model.json
  python score_layers.py selftest --pieces 40
"""

import sys
import os
import json
import math
import bisect
import argparse
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

VERSION = "1.0"
_COLORS = {"R": "\033[0m", "B": "\033[1m", "G": "\033[90m",
           "GRN": "\033[92m", "YEL": "\033[93m", "RED": "\033[91m"}
_USE_COLOR = sys.stdout.isatty()
_SPARK = "▁▂▃▄▅▆▇█"


def _c(k):
    return _COLORS.get(k, "") if _USE_COLOR else ""


def sparkline(v, lo=None, hi=None) -> str:
    v = np.asarray(v, dtype=float)
    if v.size == 0:
        return ""
    lo = float(np.min(v)) if lo is None else lo
    hi = float(np.max(v)) if hi is None else hi
    if hi - lo < 1e-9:
        return _SPARK[0] * len(v)
    x = np.clip((v - lo) / (hi - lo), 0, 1)
    return "".join(_SPARK[min(7, int(round(t * 7)))] for t in x)


def _ensure_parent(path):
    p = Path(path)
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
#  E/S MIDI (lector/escritor SMF propio, sin dependencias)
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class Note:
    pitch: int
    start: float          # en pulsos (negras)
    end: float
    vel: int = 80
    ch: int = 0
    track: int = 0

    @property
    def dur(self) -> float:
        return self.end - self.start


@dataclass
class MidiInfo:
    notes: List[Note]
    tpb: int
    tempo_bpm: float
    tempos: List[Tuple[float, float]]            # (pulso, bpm)
    ts: List[Tuple[float, int, int]]             # (pulso, num, den)
    key_sig: Optional[Tuple[int, int]]
    n_tracks: int
    track_names: Dict[int, str]
    programs: Dict[int, int]                     # pista → programa GM
    path: str = ""


def _read_vlq(buf: bytes, i: int) -> Tuple[int, int]:
    val = 0
    for _ in range(4):
        if i >= len(buf):
            raise ValueError("VLQ truncado")
        b = buf[i]
        i += 1
        val = (val << 7) | (b & 0x7F)
        if not b & 0x80:
            break
    return val, i


def read_midi(path: str) -> MidiInfo:
    """Lee un SMF (formato 0/1/2) tolerando cabeceras envueltas y pistas truncadas."""
    data = Path(path).read_bytes()
    k = data.find(b"MThd")
    if k < 0:
        raise ValueError("no es un MIDI (falta MThd)")
    data = data[k:]
    hlen = int.from_bytes(data[4:8], "big")
    fmt = int.from_bytes(data[8:10], "big")
    ntrk = int.from_bytes(data[10:12], "big")
    div = int.from_bytes(data[12:14], "big")
    tpb = 480 if div & 0x8000 or div == 0 else div
    pos = 8 + max(hlen, 6)
    notes: List[Note] = []
    tempos: List[Tuple[float, float]] = []
    tss: List[Tuple[float, int, int]] = []
    key_sig = None
    names: Dict[int, str] = {}
    programs: Dict[int, int] = {}
    ti = 0
    while pos + 8 <= len(data) and ti < max(ntrk, 1) + 64:
        cid = data[pos:pos + 4]
        ln = int.from_bytes(data[pos + 4:pos + 8], "big")
        body = data[pos + 8:pos + 8 + ln]
        pos += 8 + ln
        if cid != b"MTrk":
            continue
        i, tick, run = 0, 0, 0
        open_notes: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
        try:
            while i < len(body):
                dt, i = _read_vlq(body, i)
                tick += dt
                st = body[i]
                if st == 0xFF:
                    mt = body[i + 1]
                    ml, i2 = _read_vlq(body, i + 2)
                    md = body[i2:i2 + ml]
                    i = i2 + ml
                    if mt == 0x51 and len(md) == 3:
                        us = int.from_bytes(md, "big")
                        if us > 0:
                            tempos.append((tick / tpb, 60e6 / us))
                    elif mt == 0x58 and len(md) >= 2:
                        tss.append((tick / tpb, md[0], 1 << md[1]))
                    elif mt == 0x59 and len(md) == 2:
                        sf = md[0] - 256 if md[0] > 127 else md[0]
                        if key_sig is None:
                            key_sig = (sf, md[1])
                    elif mt == 0x03:
                        names[ti] = md.decode("latin-1", "replace")
                    elif mt == 0x2F:
                        break
                    continue
                if st in (0xF0, 0xF7):
                    ml, i2 = _read_vlq(body, i + 1)
                    i = i2 + ml
                    continue
                if st & 0x80:
                    run = st
                    i += 1
                else:
                    st = run
                hi, ch = st & 0xF0, st & 0x0F
                if hi in (0xC0, 0xD0):
                    arg = body[i]
                    i += 1
                    if hi == 0xC0 and ti not in programs:
                        programs[ti] = arg
                    continue
                a, b = body[i], body[i + 1]
                i += 2
                if hi == 0x90 and b > 0:
                    open_notes.setdefault((ch, a), []).append((tick, b))
                elif hi == 0x80 or (hi == 0x90 and b == 0):
                    lst = open_notes.get((ch, a))
                    if lst:
                        t0, v = lst.pop(0)
                        notes.append(Note(a, t0 / tpb, max(tick, t0 + 1) / tpb, v, ch, ti))
        except (IndexError, ValueError):
            pass
        for (ch, a), lst in open_notes.items():
            for t0, v in lst:
                notes.append(Note(a, t0 / tpb, max(tick, t0 + 1) / tpb, v, ch, ti))
        ti += 1
    notes.sort(key=lambda n: (n.start, n.pitch))
    tempos.sort()
    bpm = tempos[0][1] if tempos else 120.0
    tss.sort()
    return MidiInfo(notes, tpb, bpm, tempos, tss, key_sig, ti, names, programs, str(path))


def _vlq(v: int) -> bytes:
    out = [v & 0x7F]
    v >>= 7
    while v:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    return bytes(reversed(out))


def write_midi(path: str, tracks: Sequence[Sequence[Note]], bpm: float = 120.0,
               ts: Tuple[int, int] = (4, 4), tpb: int = 480,
               names: Optional[Sequence[str]] = None,
               programs: Optional[Sequence[Optional[int]]] = None,
               tempo_events: Optional[Sequence[Tuple[float, float]]] = None) -> None:
    """Escribe un SMF formato 1: pista 0 = meta (tempo, compás), pistas 1.. = notas."""
    _ensure_parent(path)
    chunks = []
    meta = bytearray()
    evs = list(tempo_events) if tempo_events else [(0.0, bpm)]
    last = 0
    meta += b"\x00\xFF\x58\x04" + bytes([ts[0], int(round(math.log2(ts[1]))), 24, 8])
    for beat, b in sorted(evs):
        tk = int(round(beat * tpb))
        meta += _vlq(tk - last) + b"\xFF\x51\x03" + int(round(60e6 / max(b, 1.0))).to_bytes(3, "big")
        last = tk
    meta += b"\x00\xFF\x2F\x00"
    chunks.append(bytes(meta))
    for ti, tr in enumerate(tracks):
        ev = []
        for n in tr:
            t0 = max(0, int(round(n.start * tpb)))
            t1 = max(t0 + 1, int(round(n.end * tpb)))
            ch = n.ch & 0x0F
            ev.append((t0, 1, 0x90 | ch, int(n.pitch) & 0x7F, max(1, min(127, int(n.vel)))))
            ev.append((t1, 0, 0x80 | ch, int(n.pitch) & 0x7F, 0))
        ev.sort(key=lambda e: (e[0], e[1]))
        out = bytearray()
        if names and ti < len(names) and names[ti]:
            nm = names[ti].encode("latin-1", "replace")
            out += b"\x00\xFF\x03" + _vlq(len(nm)) + nm
        if programs and ti < len(programs) and programs[ti] is not None and tr:
            out += b"\x00" + bytes([0xC0 | (tr[0].ch & 0x0F), int(programs[ti]) & 0x7F])
        last = 0
        for tk, _, st, a, b in ev:
            out += _vlq(tk - last) + bytes([st, a, b])
            last = tk
        out += b"\x00\xFF\x2F\x00"
        chunks.append(bytes(out))
    with open(path, "wb") as f:
        f.write(b"MThd" + (6).to_bytes(4, "big") + (1).to_bytes(2, "big")
                + len(chunks).to_bytes(2, "big") + tpb.to_bytes(2, "big"))
        for c in chunks:
            f.write(b"MTrk" + len(c).to_bytes(4, "big") + c)


# ══════════════════════════════════════════════════════════════════════════════
#  COMPÁS Y POSICIÓN MÉTRICA
# ══════════════════════════════════════════════════════════════════════════════

class Meter:
    """Rejilla de compases (en pulsos de negra) con cambios de compás."""

    def __init__(self, ts_events: Sequence[Tuple[float, int, int]], total_beats: float,
                 override: Optional[Tuple[int, int]] = None):
        evs = [(0.0, 4, 4)]
        if override:
            evs = [(0.0, override[0], override[1])]
        elif ts_events:
            evs = sorted(ts_events)
            if evs[0][0] > 1e-6:
                evs.insert(0, (0.0, evs[0][1], evs[0][2]))
        starts, lens, nums, dens = [], [], [], []
        pos, idx = 0.0, 0
        total = max(total_beats, 1.0)
        while pos < total - 1e-6 or not starts:
            while idx + 1 < len(evs) and evs[idx + 1][0] <= pos + 1e-6:
                idx += 1
            num, den = evs[idx][1], evs[idx][2]
            bl = num * 4.0 / den
            starts.append(pos)
            lens.append(bl)
            nums.append(num)
            dens.append(den)
            pos += bl
        self.starts = np.array(starts)
        self.lens = np.array(lens)
        self.nums = nums
        self.dens = dens
        self.n_bars = len(starts)
        self.end = pos

    def bar_of(self, beat: float) -> int:
        i = int(np.searchsorted(self.starts, beat + 1e-9, side="right")) - 1
        return min(max(i, 0), self.n_bars - 1)

    def metric_weight(self, beat: float) -> float:
        b = self.bar_of(beat)
        pos = beat - self.starts[b]
        num, den = self.nums[b], self.dens[b]
        compound = den >= 8 and num % 3 == 0 and num >= 6
        unit = 1.5 if compound else 4.0 / den
        n_units = num // 3 if compound else num
        u = pos / unit
        k = int(round(u))
        if abs(u - k) < 0.02:
            if k == 0:
                return 1.0
            if n_units >= 4 and n_units % 2 == 0 and k == n_units // 2:
                return 0.75
            return 0.55
        frac = u - math.floor(u)
        if abs(frac - 0.5) < 0.03:
            return 0.30
        if abs(frac * 4 - round(frac * 4)) < 0.05:
            return 0.20
        return 0.12

    def describe(self) -> str:
        return ",".join(sorted({f"{n}/{d}" for n, d in zip(self.nums, self.dens)}))


# ══════════════════════════════════════════════════════════════════════════════
#  TEORÍA: ACORDES, TONALIDADES, NOMBRES
# ══════════════════════════════════════════════════════════════════════════════

NOTE_S = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
NOTE_F = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
FLAT_MAJ = {5, 10, 3, 8, 1, 6}
FLAT_MIN = {2, 7, 0, 5, 10, 3}
QUALS = ["", "m", "dim", "7", "m7", "maj7"]
QPCS = {0: (0, 4, 7), 1: (0, 3, 7), 2: (0, 3, 6), 3: (0, 4, 7, 10),
        4: (0, 3, 7, 10), 5: (0, 4, 7, 11)}
NQ, NCH, NST = 6, 72, 73
N_STATE = 72
QPRIOR = np.array([0.0, -0.1, -0.9, -0.6, -0.8, -0.9])

TM = np.zeros((NST, 12))
ROOT_OF = np.zeros(NCH, dtype=int)
for _r in range(12):
    for _q in range(NQ):
        for _iv in QPCS[_q]:
            TM[_r * NQ + _q, (_r + _iv) % 12] = 1.0
        ROOT_OF[_r * NQ + _q] = _r
TM_CH = TM[:NCH]
TM_SUM = TM_CH.sum(1)

KK_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
KEY_PROF = np.zeros((24, 12))
for _k in range(12):
    KEY_PROF[_k] = np.roll(KK_MAJ, _k)
    KEY_PROF[12 + _k] = np.roll(KK_MIN, _k)
KEY_PROF = (KEY_PROF - KEY_PROF.mean(1, keepdims=True)) / KEY_PROF.std(1, keepdims=True)

DIAT = [
    {(0, 0), (2, 1), (4, 1), (5, 0), (7, 0), (9, 1), (11, 2),
     (0, 5), (2, 4), (4, 4), (5, 5), (7, 3), (9, 4)},
    {(0, 1), (2, 2), (3, 0), (5, 1), (7, 0), (7, 1), (8, 0), (10, 0), (11, 2),
     (0, 4), (3, 5), (5, 4), (7, 3), (7, 4), (8, 5), (10, 3)},
]
SEC_TARGETS = [{2, 4, 5, 7, 9}, {3, 5, 7, 8, 10}]
ROMAN_MAJ = ["I", "bII", "II", "bIII", "III", "IV", "#IV", "V", "bVI", "VI", "bVII", "VII"]
ROMAN_MIN = ["I", "bII", "II", "III", "#III", "IV", "#IV", "V", "VI", "#VI", "VII", "#VII"]
ROOT_MOTION = {0: -0.8, 1: -0.4, 2: 0.6, 3: 0.3, 4: 0.3, 5: 1.2, 6: -0.8,
               7: 0.8, 8: 0.1, 9: 0.6, 10: 0.4, 11: 0.0}
FUNC = [
    {0: "T", 9: "T", 4: "T", 2: "S", 5: "S", 7: "D", 11: "D"},
    {0: "T", 3: "T", 5: "S", 2: "S", 8: "S", 7: "D", 10: "D", 11: "D"},
]


def pc_name(pc: int, flats: bool = False) -> str:
    return (NOTE_F if flats else NOTE_S)[pc % 12]


def key_uses_flats(tonic: int, mode: int) -> bool:
    return tonic in (FLAT_MIN if mode else FLAT_MAJ)


def key_name(k: int) -> str:
    mode, tonic = divmod(k, 12)
    return f"{pc_name(tonic, key_uses_flats(tonic, mode))} {'minor' if mode else 'major'}"


def chord_symbol(state: int, flats: bool = False) -> str:
    if state >= NCH:
        return "N"
    return pc_name(state // NQ, flats) + QUALS[state % NQ]


def is_secdom(deg: int, q: int, mode: int) -> bool:
    return q in (0, 3) and (deg, q) not in DIAT[mode] and ((deg + 7) % 12) in SEC_TARGETS[mode]


def roman_of(deg: int, q: int, mode: int) -> str:
    tab = ROMAN_MIN if mode else ROMAN_MAJ
    base = tab[deg]
    low = q in (1, 2, 4)
    s = base.lower() if low else base
    suf = {0: "", 1: "", 2: "°", 3: "7", 4: "7", 5: "M7"}[q]
    if is_secdom(deg, q, mode):
        tgt = (deg + 7) % 12
        tq = 1 if (tgt, 1) in DIAT[mode] else 0
        return "V" + ("7" if q == 3 else "") + "/" + (tab[tgt].lower() if tq else tab[tgt])
    return s + suf


def function_of(deg: int, q: int, mode: int) -> str:
    if (deg, q) not in DIAT[mode] and not is_secdom(deg, q, mode):
        return "X"
    if is_secdom(deg, q, mode):
        return "D"
    return FUNC[mode].get(deg, "X")


def _logsumexp(a, axis=None):
    a = np.asarray(a, dtype=float)
    m = np.max(a, axis=axis, keepdims=True)
    m = np.where(np.isfinite(m), m, 0.0)
    r = np.log(np.sum(np.exp(a - m), axis=axis, keepdims=True)) + m
    return float(r.reshape(-1)[0]) if axis is None else np.squeeze(r, axis=axis)


def build_prior_logR(mode: int) -> np.ndarray:
    """Prior funcional de transiciones entre acordes en grados relativos (72×72)."""
    s = np.zeros((NCH, NCH))
    diat = DIAT[mode]
    for a in range(NCH):
        da, qa = divmod(a, NQ)
        a_dom = (qa == 3) or (qa == 0 and da == 7) or is_secdom(da, qa, mode)
        for b in range(NCH):
            db, qb = divmod(b, NQ)
            iv = (db - da) % 12
            v = ROOT_MOTION[iv] + QPRIOR[qb]
            if a == b:
                v -= 3.0
            if (db, qb) in diat:
                v += 0.9
            elif is_secdom(db, qb, mode):
                v += 0.3
            else:
                v -= 0.6
            if a_dom and da == 7 and db == 0:
                v += 1.5
            elif a_dom and da == 7 and db == (8 if mode else 9):
                v += 0.7
            elif a_dom and da != 7 and iv == 5:
                v += 1.0
            elif a_dom:
                v -= 0.3
            if da == 11 and qa == 2 and db == 0:
                v += 1.2
            s[a, b] = v
    return s - _logsumexp(s, axis=1)[:, None]


class Model:
    """Tabla de transiciones en grados relativos (mayor/menor) + contadores de entrenamiento."""

    def __init__(self, logR=None, counts=None, meta=None):
        self.prior = [build_prior_logR(0), build_prior_logR(1)]
        self.logR = logR if logR is not None else [p.copy() for p in self.prior]
        self.counts = counts if counts is not None else [np.zeros((NCH, NCH)), np.zeros((NCH, NCH))]
        self.meta = meta or {}
        self._abs = None

    def refit(self, alpha: float = 25.0):
        """Mezcla prior y contadores (suavizado Dirichlet por fila)."""
        for m in range(2):
            pr = np.exp(self.prior[m])
            tot = self.counts[m].sum(1, keepdims=True)
            self.logR[m] = np.log((alpha * pr + self.counts[m]) / (alpha + tot))
        self._abs = None

    def abs_logA(self) -> np.ndarray:
        if self._abs is None:
            A = np.full((24, NST, NST), -1.5)
            for k in range(24):
                mode, kt = divmod(k, 12)
                perm = np.array([((r - kt) % 12) * NQ + q for r in range(12) for q in range(NQ)])
                A[k, :NCH, :NCH] = self.logR[mode][np.ix_(perm, perm)]
                A[k, :NCH, N_STATE] = -2.0
                A[k, N_STATE, :NCH] = -1.0
                A[k, N_STATE, N_STATE] = -0.2
            self._abs = A
        return self._abs

    def save(self, path: str):
        _ensure_parent(path)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"tool": "score_layers", "version": VERSION, "meta": self.meta,
                       "counts": [c.tolist() for c in self.counts]}, f)

    @staticmethod
    def load(path: str) -> "Model":
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        m = Model(counts=[np.array(c) for c in d["counts"]], meta=d.get("meta", {}))
        m.refit(float(d.get("meta", {}).get("alpha", 25.0)))
        return m


# ══════════════════════════════════════════════════════════════════════════════
#  CARACTERÍSTICAS POR PULSO Y TONALIDAD
# ══════════════════════════════════════════════════════════════════════════════

def slot_features(notes: Sequence[Note], T: int, meter: Meter):
    """Por pulso: base (log-lik. si todo fuera ornamento), D (ganancia por clase de altura
    si es nota de acorde), W (peso por clase), B (bajo) y peso métrico del pulso."""
    base = np.zeros(T)
    D = np.zeros((T, 12))
    W = np.zeros((T, 12))
    low_p = np.full(T, 999)
    low_w = np.zeros(T)
    for n in notes:
        if n.end <= n.start:
            continue
        m = meter.metric_weight(n.start)
        dfac = min(n.dur, 2.0) / 2.0
        eps = min(0.45, 0.04 + 0.40 * (1 - m) * (1 - 0.6 * dfac))
        L1, L0 = math.log(1 - eps), math.log(eps)
        pc = n.pitch % 12
        for t in range(max(0, int(n.start)), min(T, int(math.ceil(n.end - 1e-9)))):
            ov = min(n.end, t + 1) - max(n.start, t)
            if ov <= 1e-6:
                continue
            w = ov * (0.5 + 0.5 * m)
            base[t] += w * L0
            D[t, pc] += w * (L1 - L0)
            W[t, pc] += w
            if ov >= 0.4 and n.pitch < low_p[t]:
                low_p[t], low_w[t] = n.pitch, ov
    B = np.zeros((T, 12))
    for t in range(T):
        if low_p[t] < 999:
            B[t, low_p[t] % 12] = low_w[t]
    mw = np.array([meter.metric_weight(float(t)) for t in range(T)])
    return base, D, W, B, mw


def _fifths_pos(k: int) -> int:
    mode, tonic = divmod(k, 12)
    return (7 * ((tonic + (3 if mode else 0)) % 12)) % 12


_KEY_DIST = np.zeros((24, 24))
for _a in range(24):
    for _b in range(24):
        _d = abs(_fifths_pos(_a) - _fifths_pos(_b))
        _KEY_DIST[_a, _b] = min(_d, 12 - _d) + (0.0 if _a // 12 == _b // 12 else 0.3)


def key_hmm(bar_prof: np.ndarray, extra: Optional[np.ndarray] = None,
            change_pen: float = 2.5) -> Tuple[np.ndarray, np.ndarray]:
    """HMM de 24 tonalidades por compás. Devuelve (ruta, confianza por compás)."""
    nb = bar_prof.shape[0]
    sm = bar_prof.copy()
    sm[1:] += 0.4 * bar_prof[:-1]
    sm[:-1] += 0.4 * bar_prof[1:]
    z = sm - sm.mean(1, keepdims=True)
    sd = sm.std(1, keepdims=True)
    sd[sd < 1e-9] = 1.0
    z = z / sd
    obs = 8.0 * (z @ KEY_PROF.T) / 12.0
    silent = sm.sum(1) < 1e-9
    obs[silent] = 0.0
    if extra is not None:
        obs = obs + extra
    P = -(change_pen + 0.4 * _KEY_DIST)
    np.fill_diagonal(P, 0.0)
    delta = np.zeros((nb, 24))
    bp = np.zeros((nb, 24), dtype=int)
    delta[0] = obs[0]
    for b in range(1, nb):
        M = delta[b - 1][:, None] + P
        bp[b] = M.argmax(0)
        delta[b] = M.max(0) + obs[b]
    path = np.zeros(nb, dtype=int)
    path[-1] = int(delta[-1].argmax())
    for b in range(nb - 1, 0, -1):
        path[b - 1] = bp[b, path[b]]
    srt = np.sort(obs, axis=1)
    conf = 1 - np.exp(-(srt[:, -1] - srt[:, -2]) * 1.5)
    return path, conf


DURS = (1, 2, 3, 4, 6, 8)
DPRIOR = {1: -0.9, 2: -0.25, 3: -0.35, 4: 0.0, 6: -0.35, 8: -0.7}


def decode_chords(feat, kslot: np.ndarray, model: Model, trans_w: float = 0.6,
                  min_seg: int = 1, l_cov: float = 1.5, l_bass: float = 1.5,
                  l_start: float = 0.5) -> List[Tuple[int, int, int]]:
    """Viterbi semi-markoviano: devuelve [(t0, t1, estado)] con estado 0..71 o 72 (N)."""
    base, D, W, B, mw = feat
    T = len(base)
    cb = np.concatenate([[0.0], np.cumsum(base)])
    cD = np.vstack([np.zeros((1, 12)), np.cumsum(D, 0)])
    cW = np.vstack([np.zeros((1, 12)), np.cumsum(W, 0)])
    cB = np.vstack([np.zeros((1, 12)), np.cumsum(B, 0)])
    A = model.abs_logA() * trans_w
    NEG = -1e18
    delta = np.full((T + 1, NST), NEG)
    bp_prev = np.zeros((T + 1, NST), dtype=int)
    bp_dur = np.zeros((T + 1, NST), dtype=int)
    delta[0, :] = 0.0
    durs = [d for d in DURS if d >= min_seg]
    qp = np.tile(QPRIOR, 12)
    for t in range(1, T + 1):
        for d in durs:
            t0 = t - d
            if t0 < 0:
                continue
            sb = cb[t] - cb[t0]
            Dseg = cD[t] - cD[t0]
            Wseg = cW[t] - cW[t0]
            Bseg = cB[t] - cB[t0]
            em = sb + TM_CH @ Dseg
            pres = np.clip(Wseg / (0.6 * d), 0, 1)
            cov = (TM_CH @ pres) / TM_SUM
            btot = Bseg.sum()
            rb = Bseg[ROOT_OF] / (btot + 1e-9)
            seg = np.empty(NST)
            seg[:NCH] = em + l_cov * cov + l_bass * rb + qp + DPRIOR[d] + l_start * mw[t0]
            silent = Wseg.sum() < 1e-6
            seg[N_STATE] = sb + (2.0 if silent else -1.0) + DPRIOR[d]
            if t0 == 0:
                cand, arg = seg, np.zeros(NST, dtype=int)
            else:
                M = delta[t0][:, None] + A[kslot[min(t0, T - 1)]]
                arg = M.argmax(0)
                cand = M[arg, np.arange(NST)] + seg
            better = cand > delta[t]
            delta[t][better] = cand[better]
            bp_prev[t][better] = arg[better]
            bp_dur[t][better] = d
    segs = []
    c = int(delta[T].argmax())
    t = T
    while t > 0:
        d = int(bp_dur[t, c])
        a = int(bp_prev[t, c])
        segs.append((t - d, t, c))
        t -= d
        c = a
    segs.reverse()
    EXT = {(0, 3), (3, 0), (1, 4), (4, 1), (0, 5), (5, 0)}
    merged = []
    for s in segs:
        if merged and merged[-1][2] == s[2]:
            merged[-1] = (merged[-1][0], s[1], s[2])
        elif (merged and merged[-1][2] < NCH and s[2] < NCH
              and merged[-1][2] // NQ == s[2] // NQ
              and (merged[-1][2] % NQ, s[2] % NQ) in EXT
              and min(merged[-1][1] - merged[-1][0], s[1] - s[0]) <= 2):
            # parpadeo triada↔séptima sobre la misma fundamental: gana el tramo más largo
            keep = merged[-1][2] if (merged[-1][1] - merged[-1][0]) >= (s[1] - s[0]) else s[2]
            merged[-1] = (merged[-1][0], s[1], keep)
        else:
            merged.append(s)
    return merged


def segment_confidence(feat, seg, l_cov=1.5, l_bass=1.5) -> float:
    base, D, W, B, mw = feat
    t0, t1, c = seg
    d = max(t1 - t0, 1)
    sb = base[t0:t1].sum()
    Dseg, Wseg, Bseg = D[t0:t1].sum(0), W[t0:t1].sum(0), B[t0:t1].sum(0)
    em = sb + TM_CH @ Dseg
    pres = np.clip(Wseg / (0.6 * d), 0, 1)
    sc = em + l_cov * (TM_CH @ pres) / TM_SUM + l_bass * Bseg[ROOT_OF] / (Bseg.sum() + 1e-9) + np.tile(QPRIOR, 12)
    if c >= NCH:
        return 0.5
    srt = np.sort(sc)
    return float(1 - math.exp(-max(0.0, sc[c] - (srt[-2] if sc[c] >= srt[-1] else srt[-1])) * 0.8)) \
        if sc[c] >= srt[-1] else 0.05


# ══════════════════════════════════════════════════════════════════════════════
#  VOCES: MELODÍA / BAJO / ARMONÍA
# ══════════════════════════════════════════════════════════════════════════════

def skyline(notes: Sequence[Note], tol: float = 0.06) -> List[Note]:
    """Nota más aguda por ataque (línea superior)."""
    by: Dict[int, Note] = {}
    for n in notes:
        k = int(round(n.start / tol))
        if k not in by or n.pitch > by[k].pitch:
            by[k] = n
    return [by[k] for k in sorted(by)]


def lowline(notes: Sequence[Note], tol: float = 0.06) -> List[Note]:
    by: Dict[int, Note] = {}
    for n in notes:
        k = int(round(n.start / tol))
        if k not in by or n.pitch < by[k].pitch:
            by[k] = n
    return [by[k] for k in sorted(by)]


def _polyphony(ns: Sequence[Note]) -> float:
    if not ns:
        return 0.0
    ev = sorted([(n.start, 1) for n in ns] + [(n.end, -1) for n in ns])
    cur, tot, last = 0, 0.0, ev[0][0]
    span = max(ev[-1][0] - ev[0][0], 1e-9)
    for t, d in ev:
        tot += cur * (t - last)
        cur += d
        last = t
    return tot / span


def split_roles(notes: Sequence[Note]) -> Dict[str, List[Note]]:
    """Reparte las notas en melody / bass / harmony (por pistas si las hay; si no, por altura)."""
    pitched = [n for n in notes if n.ch != 9]
    tracks: Dict[int, List[Note]] = {}
    for n in pitched:
        tracks.setdefault(n.track, []).append(n)
    out = {"melody": [], "bass": [], "harmony": []}
    if len(tracks) >= 2:
        info = {t: (float(np.mean([n.pitch for n in ns])), _polyphony(ns), len(ns))
                for t, ns in tracks.items()}
        mono = [t for t, (mp, po, ln) in info.items() if po < 1.4 and ln >= 4]
        mel_t = max(mono, key=lambda t: info[t][0]) if mono else None
        bass_t = None
        low = [t for t in mono if t != mel_t]
        if low:
            cand = min(low, key=lambda t: info[t][0])
            if info[cand][0] < 55 or (mel_t is not None and info[cand][0] < info[mel_t][0] - 12):
                bass_t = cand
        for t, ns in tracks.items():
            if t == mel_t:
                out["melody"] += ns
            elif t == bass_t:
                out["bass"] += ns
            else:
                out["harmony"] += ns
        if not out["melody"]:
            out["melody"] = skyline(out["harmony"])
            ids = {id(n) for n in out["melody"]}
            out["harmony"] = [n for n in out["harmony"] if id(n) not in ids]
        if not out["bass"]:
            lo = [n for n in lowline(pitched) if n.pitch < 60]
            out["bass"] = lo
    else:
        out["melody"] = skyline(pitched)
        out["bass"] = [n for n in lowline(pitched) if n.pitch < 60]
        ids = {id(n) for n in out["melody"]} | {id(n) for n in out["bass"]}
        out["harmony"] = [n for n in pitched if id(n) not in ids]
    for k in out:
        out[k].sort(key=lambda n: (n.start, n.pitch))
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  FUNCIÓN DE CADA NOTA: CT / NCT y subtipo
# ══════════════════════════════════════════════════════════════════════════════

def classify_nct(prev: Optional[Note], cur: Note, nxt: Optional[Note], strong: bool,
                 prev_ct: Optional[bool], next_ct: Optional[bool]) -> str:
    p = prev.pitch if prev else None
    n = cur.pitch
    q = nxt.pitch if nxt else None
    if p is not None and q is not None:
        if 0 < abs(n - p) <= 2 and 0 < abs(q - n) <= 2 and (n - p) * (q - n) > 0:
            return "paso"
        if p == q and 0 < abs(n - p) <= 2:
            return "bordadura"
        if strong and abs(q - n) <= 2 and abs(n - p) > 2:
            return "apoyatura"
        if abs(n - p) <= 2 and abs(q - n) > 2 and (n - p) * (q - n) < 0:
            return "escapada"
    if p is not None and n == p and q is not None and 0 < n - q <= 2:
        return "retardo"
    if q is not None and n == q and next_ct and not strong:
        return "anticipacion"
    if strong and q is not None and 0 < abs(q - n) <= 2:
        return "apoyatura"
    return "otra"


def note_layer(notes: Sequence[Note], chords: List[dict], meter: Meter,
               state_of_chord: List[int]) -> List[dict]:
    starts = [c["start"] for c in chords]
    roles = split_roles(notes)
    mel_ids = {id(n): i for i, n in enumerate(roles["melody"])}
    mel = roles["melody"]
    out = []
    for n in sorted(notes, key=lambda x: (x.start, x.pitch)):
        if n.ch == 9:
            continue
        mid = n.start + min(n.dur, 0.5) * 0.25
        ci = max(0, bisect.bisect_right(starts, mid + 1e-9) - 1) if chords else -1
        d = {"start": round(n.start, 4), "end": round(n.end, 4), "pitch": n.pitch,
             "track": n.track}
        if ci >= 0 and state_of_chord[ci] < NCH:
            st = state_of_chord[ci]
            root = st // NQ
            iv = (n.pitch - root) % 12
            pcs = QPCS[st % NQ]
            if iv in pcs:
                d["role"] = "CT"
                d["degree"] = {0: "R", 3: "3", 4: "3", 6: "5", 7: "5", 10: "7", 11: "7"}.get(iv, "?")
            else:
                d["role"] = "NCT"
                k = mel_ids.get(id(n))
                prev = mel[k - 1] if k is not None and k > 0 else None
                nxt = mel[k + 1] if k is not None and k + 1 < len(mel) else None
                strong = meter.metric_weight(n.start) >= 0.55
                d["type"] = classify_nct(prev, n, nxt, strong, None, None) if k is not None else "otra"
            d["chord"] = ci
        else:
            d["role"] = "N"
        out.append(d)
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  PROLONGACIÓN: CKY GLOBAL SOBRE LA LÍNEA SUPERIOR
# ══════════════════════════════════════════════════════════════════════════════

W_PASS, W_PASS2, W_NEIGH, W_ARP, W_REP = 2.0, 1.2, 1.8, 1.2, 1.0
W_LEAP, W_SUB = 0.25, 1.2


def triangle_scores(p, sw, cid, ct) -> np.ndarray:
    """tri[i, j, k]: puntuación de que j elabore la conexión i→k (−inf si i<j<k falla)."""
    n = len(p)
    pi = p[:, None, None].astype(np.float32)
    pj = p[None, :, None].astype(np.float32)
    pk = p[None, None, :].astype(np.float32)
    dij, djk, dik = np.abs(pi - pj), np.abs(pj - pk), np.abs(pi - pk)
    lo, hi = np.minimum(pi, pk), np.maximum(pi, pk)
    between = (pj >= lo) & (pj <= hi)
    s = np.zeros((n, n, n), dtype=np.float32)
    s += W_PASS * (between & (dij <= 2) & (djk <= 2) & (dik > 0))
    s += W_PASS2 * (between & (dij <= 4) & (djk <= 4) & (dik > 0) & ~((dij <= 2) & (djk <= 2)))
    s += W_NEIGH * ((dik <= 1) & (dij <= 2) & (dij > 0) & ~between)
    same = (cid[:, None, None] == cid[None, :, None]) & (cid[None, :, None] == cid[None, None, :])
    allct = ct[:, None, None] & ct[None, :, None] & ct[None, None, :]
    s += W_ARP * (same & allct)
    s += W_REP * ((dij == 0) | (djk == 0))
    s -= W_LEAP * (np.maximum(0, dij - 4) + np.maximum(0, djk - 4))
    sw32 = sw.astype(np.float32)
    s += W_SUB * (np.minimum(sw32[:, None, None], sw32[None, None, :]) - sw32[None, :, None])
    idx = np.arange(n)
    valid = (idx[:, None, None] < idx[None, :, None]) & (idx[None, :, None] < idx[None, None, :])
    s[~valid] = -1e9
    return s


def cky_prolongation(tri: np.ndarray):
    n = tri.shape[0]
    best = np.zeros((n, n))
    inside = np.zeros((n, n))
    split = np.full((n, n), -1, dtype=int)
    for L in range(2, n):
        for i in range(0, n - L):
            k = i + L
            js = slice(i + 1, k)
            t = tri[i, js, k].astype(float)
            cand = t + best[i, js] + best[js, k]
            jj = int(np.argmax(cand))
            best[i, k] = cand[jj]
            split[i, k] = i + 1 + jj
            inside[i, k] = _logsumexp(t + inside[i, js] + inside[js, k])
    return best, inside, split


def prolongation_tree(melody: Sequence[Note], chords: List[dict], states: List[int],
                      meter: Meter, tonic: int, mode: int, max_notes: int = 100) -> Optional[dict]:
    mel = list(melody)
    if len(mel) < 4:
        return None
    starts = [c["start"] for c in chords]

    def chord_idx(n):
        return max(0, bisect.bisect_right(starts, n.start + 1e-9) - 1) if chords else 0

    feats = []
    for n in mel:
        ci = chord_idx(n)
        st = states[ci] if chords else N_STATE
        is_ct = st < NCH and ((n.pitch - st // NQ) % 12) in QPCS[st % NQ]
        m = meter.metric_weight(n.start)
        feats.append((ci, is_ct, (0.5 + 0.5 * m) * (0.4 + 0.6 * min(n.dur, 2.0) / 2.0)
                      * (1.0 if is_ct else 0.45)))
    sel = list(range(len(mel)))
    if len(sel) > max_notes:
        order = sorted(sel[1:-1], key=lambda i: -feats[i][2])[:max_notes - 2]
        sel = sorted([0, len(mel) - 1] + order)
    p = np.array([mel[i].pitch for i in sel])
    sw = np.array([feats[i][2] for i in sel])
    cid = np.array([feats[i][0] for i in sel])
    ct = np.array([feats[i][1] for i in sel])
    tri = triangle_scores(p, sw, cid, ct)
    best, inside, split = cky_prolongation(tri)
    n = len(sel)
    level = np.full(n, -1, dtype=int)
    level[0] = level[n - 1] = 0

    def build(i, k, depth):
        if k - i < 2:
            return None
        j = int(split[i, k])
        level[j] = depth
        return {"span": [sel[i], sel[k]], "head": sel[j], "level": depth,
                "left": build(i, j, depth + 1), "right": build(j, k, depth + 1)}

    root = build(0, n - 1, 1)
    top = tri[0, 1:n - 1, n - 1].astype(float) + inside[0, 1:n - 1] + inside[1:n - 1, n - 1] - inside[0, n - 1]
    post = np.exp(top - _logsumexp(top))
    order = np.argsort(-post)[:3]
    ent = float(-(post * np.log(post + 1e-12)).sum() / max(math.log(len(post)), 1e-9)) if len(post) > 1 else 0.0
    tonic_triad = {tonic % 12, (tonic + (3 if mode else 4)) % 12, (tonic + 7) % 12}
    ursatz = bool(p[0] % 12 in tonic_triad and p[-1] % 12 == tonic % 12)
    lv = {sel[i]: int(level[i]) for i in range(n)}
    max_lv = int(level.max())
    cumulative = [int((level <= L_).sum()) for L_ in range(max_lv + 1)]
    return {"notes_total": len(mel), "notes_used": n, "score": round(float(best[0, n - 1]), 3),
            "root_alternatives": [{"head": sel[1 + int(j)], "posterior": round(float(post[j]), 3)}
                                  for j in order],
            "ambiguity": round(ent, 3), "ursatz_plausible": ursatz,
            "max_level": max_lv, "cumulative_notes": cumulative, "level_of_note": {str(k): v for k, v in lv.items()},
            "tree": root,
            "melody": [{"i": i, "start": round(m.start, 4), "pitch": m.pitch} for i, m in enumerate(mel)]}


def reduced_notes(melody: Sequence[Note], tree: dict, level: int) -> List[Note]:
    lv = {int(k): v for k, v in tree["level_of_note"].items()}
    keep = [i for i in range(len(melody)) if i in lv and lv[i] <= level]
    if not keep:
        return []
    out = []
    for a, i in enumerate(keep):
        n = melody[i]
        end = melody[keep[a + 1]].start if a + 1 < len(keep) else n.end
        out.append(Note(n.pitch, n.start, max(end, n.start + 0.25), n.vel, n.ch, n.track))
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  PIPELINE PRINCIPAL
# ══════════════════════════════════════════════════════════════════════════════

def _bar_profiles(notes, meter: Meter) -> np.ndarray:
    prof = np.zeros((meter.n_bars, 12))
    for n in notes:
        b0, b1 = meter.bar_of(n.start), meter.bar_of(max(n.start, n.end - 1e-6))
        for b in range(b0, b1 + 1):
            ov = min(n.end, meter.starts[b] + meter.lens[b]) - max(n.start, meter.starts[b])
            if ov > 0:
                prof[b, n.pitch % 12] += ov
    return prof


def _chord_key_evidence(segs, meter: Meter) -> np.ndarray:
    ev = np.zeros((meter.n_bars, 24))
    for (t0, t1, c) in segs:
        if c >= NCH:
            continue
        root, q = divmod(c, NQ)
        for b in range(meter.bar_of(t0), meter.bar_of(max(t0, t1 - 1e-6)) + 1):
            ov = min(t1, meter.starts[b] + meter.lens[b]) - max(t0, meter.starts[b])
            if ov <= 0:
                continue
            frac = ov / meter.lens[b]
            for k in range(24):
                mode, kt = divmod(k, 12)
                deg = (root - kt) % 12
                if (deg, q) in DIAT[mode]:
                    v = 1.2
                elif is_secdom(deg, q, mode):
                    v = 0.2
                else:
                    v = -0.8
                ev[b, k] += 4.0 * frac * v
    return ev


def analyze_notes(notes: Sequence[Note], meter: Optional[Meter] = None, model: Optional[Model] = None,
                  with_notes: bool = False, with_tree: bool = False, trans_w: float = 0.6,
                  min_seg: int = 1, rounds: int = 2, max_tree_notes: int = 100,
                  meta: Optional[dict] = None, meter_override: Optional[Tuple[int, int]] = None,
                  ts_events: Sequence[Tuple[float, int, int]] = ()) -> dict:
    """Analiza una lista de notas (pulsos de negra) y devuelve el dict de capas."""
    pitched = [n for n in notes if n.ch != 9 and n.end > n.start]
    if not pitched:
        raise ValueError("el MIDI no contiene notas afinadas")
    model = model or Model()
    total = max(n.end for n in pitched)
    meter = meter or Meter(ts_events, total, meter_override)
    T = int(math.ceil(total - 1e-9))
    feat = slot_features(pitched, T, meter)
    prof = _bar_profiles(pitched, meter)
    kpath, kconf = key_hmm(prof)
    segs: List[Tuple[int, int, int]] = []
    for _ in range(max(1, rounds)):
        kslot = np.array([kpath[meter.bar_of(float(t))] for t in range(T)])
        segs = decode_chords(feat, kslot, model, trans_w=trans_w, min_seg=min_seg)
        kpath, kconf = key_hmm(prof, extra=_chord_key_evidence(segs, meter))
    kslot = np.array([kpath[meter.bar_of(float(t))] for t in range(T)])
    segs = decode_chords(feat, kslot, model, trans_w=trans_w, min_seg=min_seg)

    # tonalidades por tramos
    keys, b0 = [], 0
    for b in range(1, meter.n_bars + 1):
        if b == meter.n_bars or kpath[b] != kpath[b0]:
            k = int(kpath[b0])
            keys.append({"bar_from": b0 + 1, "bar_to": b, "tonic": pc_name(k % 12, key_uses_flats(k % 12, k // 12)),
                         "mode": "minor" if k >= 12 else "major", "name": key_name(k),
                         "confidence": round(float(np.mean(kconf[b0:b])), 3)})
            b0 = b
    chords, states = [], []
    for (t0, t1, c) in segs:
        b = meter.bar_of(float(t0))
        k = int(kpath[b])
        mode, kt = divmod(k, 12)
        flats = key_uses_flats(kt, mode)
        if c >= NCH:
            chords.append({"start": float(t0), "end": float(t1), "bar": b + 1, "symbol": "N",
                           "roman": "N", "function": "-", "key": key_name(k), "confidence": 0.5})
        else:
            root, q = divmod(c, NQ)
            deg = (root - kt) % 12
            chords.append({"start": float(t0), "end": float(t1), "bar": b + 1,
                           "beat_in_bar": round(float(t0 - meter.starts[b]), 3),
                           "symbol": chord_symbol(c, flats), "root": pc_name(root, flats),
                           "quality": QUALS[q] or "M", "roman": roman_of(deg, q, mode),
                           "function": function_of(deg, q, mode), "key": key_name(k),
                           "confidence": round(segment_confidence(feat, (t0, t1, c)), 3)})
        states.append(c)
    # por compás
    bars = []
    nct_frac = np.zeros(meter.n_bars)
    note_l = note_layer(pitched, chords, meter, states)
    cnt = np.zeros(meter.n_bars)
    for d in note_l:
        b = meter.bar_of(d["start"])
        cnt[b] += 1
        if d["role"] == "NCT":
            nct_frac[b] += 1
    nct_frac = np.where(cnt > 0, nct_frac / np.maximum(cnt, 1), 0.0)
    for b in range(meter.n_bars):
        cs = [c["symbol"] for c in chords if c["start"] < meter.starts[b] + meter.lens[b] - 1e-6
              and c["end"] > meter.starts[b] + 1e-6]
        bars.append({"bar": b + 1, "start": float(meter.starts[b]), "beats": float(meter.lens[b]),
                     "key": key_name(int(kpath[b])), "chords": cs, "nct_fraction": round(float(nct_frac[b]), 3)})
    layers = {
        "meta": dict(meta or {}, tool="score_layers", version=VERSION, meter=meter.describe(),
                     n_bars=meter.n_bars, n_notes=len(pitched), model_trained=bool(model.meta)),
        "keys": keys, "chords": chords, "bars": bars,
    }
    if with_notes:
        layers["notes"] = note_l
    if with_tree:
        mel = split_roles(pitched)["melody"]
        k0 = int(np.bincount(kpath, minlength=24).argmax())
        layers["tree"] = prolongation_tree(mel, chords, states, meter, k0 % 12, k0 // 12, max_tree_notes)
    layers["_notes"] = pitched
    layers["_meter"] = meter
    layers["_states"] = states
    return layers


def analyze_midi(path: str, model: Optional[Model] = None, meter_override: Optional[Tuple[int, int]] = None,
                 **kw) -> dict:
    info = read_midi(path)
    meta = {"file": os.path.basename(path), "tpb": info.tpb, "tempo_bpm": round(info.tempo_bpm, 2)}
    L = analyze_notes(info.notes, model=model, meta=meta, meter_override=meter_override,
                      ts_events=info.ts, **kw)
    L["_info"] = info
    return L


def public(layers: dict) -> dict:
    return {k: v for k, v in layers.items() if not k.startswith("_")}


def chords_text(layers: dict) -> str:
    """Cifrado en la sintaxis --chords de la suite: «Dm:4 Gm:4 A7:4»."""
    parts = []
    for c in layers["chords"]:
        d = c["end"] - c["start"]
        ds = f"{d:.1f}".rstrip("0").rstrip(".")
        parts.append(f"{c['symbol']}:{ds}")
    return " ".join(parts)


def chord_at(layers: dict, beat: float) -> Optional[dict]:
    cs = layers["chords"]
    i = bisect.bisect_right([c["start"] for c in cs], beat + 1e-9) - 1
    return cs[i] if 0 <= i < len(cs) else None


def parse_meter(s: Optional[str]) -> Optional[Tuple[int, int]]:
    if not s:
        return None
    a, b = s.split("/")
    return int(a), int(b)


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRENAMIENTO (EM duro)
# ══════════════════════════════════════════════════════════════════════════════

def train_model(files: List[str], iters: int, meter_override=None, verbose=True, alpha: float = 25.0) -> Model:
    cache = []
    for f in files:
        try:
            info = read_midi(f)
            if len([n for n in info.notes if n.ch != 9]) >= 16:
                cache.append(info)
        except Exception as e:
            if verbose:
                print(f"  [salta] {os.path.basename(f)}: {e}")
    if not cache:
        raise ValueError("ningún MIDI utilizable en el corpus")
    model = Model()
    model.meta = {"alpha": alpha, "files": len(cache), "iters": iters}
    for it in range(iters):
        counts = [np.zeros((NCH, NCH)), np.zeros((NCH, NCH))]
        n_tr = 0
        for info in cache:
            try:
                L = analyze_notes(info.notes, model=model, ts_events=info.ts, meter_override=meter_override)
            except Exception:
                continue
            meter, st = L["_meter"], L["_states"]
            kb = {}
            for kk in L["keys"]:
                for b in range(kk["bar_from"], kk["bar_to"] + 1):
                    kb[b] = kk
            for a, b_ in zip(range(len(st) - 1), range(1, len(st))):
                if st[a] >= NCH or st[b_] >= NCH:
                    continue
                ch = L["chords"][a]
                kk = kb.get(ch["bar"])
                if not kk:
                    continue
                tonic = NOTE_S.index(kk["tonic"]) if kk["tonic"] in NOTE_S else NOTE_F.index(kk["tonic"])
                mode = 1 if kk["mode"] == "minor" else 0
                ra, qa = divmod(st[a], NQ)
                rb, qb = divmod(st[b_], NQ)
                counts[mode][((ra - tonic) % 12) * NQ + qa, ((rb - tonic) % 12) * NQ + qb] += 1
                n_tr += 1
        model.counts = counts
        model.refit(alpha)
        if verbose:
            print(f"  iteración {it + 1}/{iters}: {n_tr} transiciones "
                  f"(mayor {int(counts[0].sum())}, menor {int(counts[1].sum())})")
    return model


# ══════════════════════════════════════════════════════════════════════════════
#  INFORMES
# ══════════════════════════════════════════════════════════════════════════════

def print_table(layers: dict, show_notes: bool = False):
    B, R, G = _c("B"), _c("R"), _c("G")
    meta = layers["meta"]
    print(f"  compás {meta.get('meter')} · {meta['n_bars']} compases · {meta['n_notes']} notas"
          f"{' · modelo entrenado' if meta.get('model_trained') else ''}")
    print(f"  tonalidades: " + " → ".join(f"{k['name']} (c.{k['bar_from']}-{k['bar_to']})" for k in layers["keys"]))
    print(f"\n  {B}{'c.':>3}  {'tonalidad':<11} {'acordes (símbolo · romano)':<54} orn.{R}")
    for bar in layers["bars"]:
        b0, b1 = bar["start"], bar["start"] + bar["beats"]
        cs = [c for c in layers["chords"] if c["start"] < b1 - 1e-6 and c["end"] > b0 + 1e-6]
        txt = "  ".join(("‥" if c["start"] < b0 - 1e-6 else "") + f"{c['symbol']}·{c['roman']}" for c in cs)
        print(f"  {bar['bar']:>3}  {bar['key']:<11} {txt:<54} {bar['nct_fraction'] * 100:3.0f}%")
    print(f"\n  {G}cifrado: {chords_text(layers)}{R}")
    nct = np.array([b["nct_fraction"] for b in layers["bars"]])
    print(f"  {G}ornamentos por compás: {sparkline(nct, 0, 1)}{R}")
    if show_notes and "notes" in layers:
        from collections import Counter
        cn = Counter(d.get("type", d["role"]) for d in layers["notes"] if d["role"] != "CT")
        print(f"  notas ornamentales por tipo: {dict(cn)}")
    tr = layers.get("tree")
    if tr:
        print(f"\n  {B}Prolongación{R}: {tr['notes_used']}/{tr['notes_total']} notas, niveles 0-{tr['max_level']}, "
              f"ambigüedad {tr['ambiguity']:.2f}, Ursatz plausible: {'sí' if tr['ursatz_plausible'] else 'no'}")
        for a in tr["root_alternatives"]:
            print(f"     raíz alternativa: nota #{a['head']} (posterior {a['posterior']:.2f})")


# ══════════════════════════════════════════════════════════════════════════════
#  SELFTEST: piezas sintéticas con acordes conocidos
# ══════════════════════════════════════════════════════════════════════════════

PROGS_MAJ = [[(0, 0), (9, 1), (5, 0), (7, 0)], [(0, 0), (5, 0), (7, 3), (0, 0)],
             [(0, 0), (2, 1), (7, 3), (0, 0)], [(0, 0), (4, 1), (9, 1), (5, 0), (7, 0), (0, 0)]]
PROGS_MIN = [[(0, 1), (8, 0), (3, 0), (10, 0)], [(0, 1), (5, 1), (7, 3), (0, 1)],
             [(0, 1), (8, 0), (7, 0), (0, 1)], [(0, 1), (2, 2), (7, 3), (0, 1)]]


def synth_piece(rng: random.Random):
    mode = rng.choice([0, 1])
    tonic = rng.randrange(12)
    prog = rng.choice(PROGS_MIN if mode else PROGS_MAJ)
    texture = rng.choice(["block", "arp", "melody", "alberti"])
    reps = 3
    notes, truth = [], []
    beat = 0.0
    last_mel = 72
    for _ in range(reps):
        for (deg, q) in prog:
            root = (tonic + deg) % 12
            pcs = [(root + iv) % 12 for iv in QPCS[q]]
            L = 4.0
            truth.append((beat, beat + L, root * NQ + q))
            bass = 36 + root if root < 6 else 24 + root
            notes.append(Note(bass, beat, beat + L, 80))
            tones = [48 + ((p - 48) % 12) for p in pcs]
            if texture == "block":
                for t in tones:
                    notes.append(Note(t + 12, beat, beat + L, 70))
            elif texture == "arp":
                for i in range(8):
                    notes.append(Note(tones[i % len(tones)] + 12, beat + i * 0.5, beat + i * 0.5 + 0.5, 70))
            elif texture == "alberti":
                seq = [tones[0], tones[min(2, len(tones) - 1)], tones[1], tones[min(2, len(tones) - 1)]]
                for i in range(8):
                    notes.append(Note(seq[i % 4] + 12, beat + i * 0.5, beat + i * 0.5 + 0.5, 70))
            else:
                for t in tones[:3]:
                    notes.append(Note(t, beat, beat + L, 55))
                cur = last_mel
                for i in range(4):
                    ct = min([60 + ((p - 60) % 12) for p in pcs] + [99], key=lambda x: abs(x - cur) + 0.1 * x)
                    notes.append(Note(ct + 12, beat + i, beat + i + 0.5, 85))
                    if rng.random() < 0.7:
                        notes.append(Note(ct + 12 + rng.choice([-2, -1, 1, 2]), beat + i + 0.5, beat + i + 1, 70))
                    cur = ct
                last_mel = cur
            beat += L
    return notes, truth, tonic, mode


def run_selftest(n_pieces: int, seed: int) -> int:
    rng = random.Random(seed)
    root_ok = tot = key_ok = 0
    qual_ok = 0
    for _ in range(n_pieces):
        notes, truth, tonic, mode = synth_piece(rng)
        L = analyze_notes(notes, meter_override=(4, 4))
        starts = [c["start"] for c in L["chords"]]
        st = L["_states"]
        for (t0, t1, c) in truth:
            for beat in np.arange(t0, t1, 1.0):
                i = max(0, bisect.bisect_right(starts, beat + 1e-9) - 1)
                tot += 1
                if st[i] < NCH:
                    if st[i] // NQ == c // NQ:
                        root_ok += 1
                        qa, qb = st[i] % NQ, c % NQ
                        if qa == qb or (qa, qb) in ((0, 3), (3, 0), (1, 4), (4, 1), (0, 5), (5, 0)):
                            qual_ok += 1
        k = max(L["keys"], key=lambda x: x["bar_to"] - x["bar_from"])
        kt = NOTE_S.index(k["tonic"]) if k["tonic"] in NOTE_S else NOTE_F.index(k["tonic"])
        key_ok += int(kt == tonic and (k["mode"] == "minor") == bool(mode))
    print(f"  piezas: {n_pieces}   pulsos evaluados: {tot}")
    print(f"  exactitud de la FUNDAMENTAL por pulso : {root_ok / tot * 100:5.1f}%")
    print(f"  exactitud de la calidad (tríada ±7ª)  : {qual_ok / tot * 100:5.1f}%")
    print(f"  tonalidad dominante correcta         : {key_ok}/{n_pieces}")
    # prolongación: ejecuta una vez y comprueba monotonía de niveles
    notes, truth, tonic, mode = synth_piece(random.Random(seed + 1))
    L = analyze_notes(notes, with_tree=True, meter_override=(4, 4))
    tr = L["tree"]
    ok_tree = tr is not None and tr["max_level"] >= 1
    print(f"  árbol de prolongación: {'ok' if ok_tree else 'FALLO'}"
          + (f" (niveles 0-{tr['max_level']}, ambigüedad {tr['ambiguity']:.2f})" if tr else ""))
    good = root_ok / tot > 0.85 and ok_tree
    print(f"  resultado: {'APROBADO' if good else 'REVISAR'}")
    return 0 if good else 2


# ══════════════════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════════════════

def cmd_analyze(a) -> int:
    model = Model.load(a.model) if a.model else None
    L = analyze_midi(a.midi, model=model, meter_override=parse_meter(a.meter), with_notes=a.notes,
                     with_tree=a.tree, trans_w=a.trans_weight, min_seg=a.min_seg, rounds=a.rounds,
                     max_tree_notes=a.max_tree_notes)
    out = a.output or str(Path(a.midi).with_suffix("")) + ".layers.json"
    _ensure_parent(out)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(public(L), f, ensure_ascii=False, indent=1)
    if not a.quiet:
        if a.text:
            print_table(L, a.notes)
        else:
            print(f"  {len(L['chords'])} acordes · {len(L['keys'])} tramos de tonalidad · "
                  f"{L['meta']['n_bars']} compases")
        print(f"  capas → {out}")
    return 0


def cmd_show(a) -> int:
    if a.input.lower().endswith(".json"):
        with open(a.input, encoding="utf-8") as f:
            L = json.load(f)
    else:
        model = Model.load(a.model) if a.model else None
        L = analyze_midi(a.input, model=model, meter_override=parse_meter(a.meter), with_notes=a.notes)
    print_table(L, a.notes)
    return 0


def cmd_reduce(a) -> int:
    L = analyze_midi(a.midi, with_tree=True, max_tree_notes=a.max_tree_notes)
    tr = L.get("tree")
    if not tr:
        print("[ERROR] melodía demasiado corta para reducir", file=sys.stderr)
        return 1
    mel = split_roles(L["_notes"])["melody"]
    level = a.level
    if a.keep is not None:
        target = a.keep * tr["notes_used"]
        level = next((i for i, c in enumerate(tr["cumulative_notes"]) if c >= target), tr["max_level"])
    out_notes = reduced_notes(mel, tr, level)
    tracks = [out_notes]
    names = ["reduccion"]
    if a.with_bass:
        tracks.append(split_roles(L["_notes"])["bass"])
        names.append("bajo")
    out = a.output or str(Path(a.midi).with_suffix("")) + f"_nivel{level}.mid"
    info = L["_info"]
    write_midi(out, tracks, bpm=info.tempo_bpm, ts=(L["_meter"].nums[0], L["_meter"].dens[0]),
               tpb=info.tpb, names=names)
    print(f"  nivel {level} de {tr['max_level']}: {len(out_notes)} de {tr['notes_total']} notas → {out}")
    return 0


def cmd_train(a) -> int:
    files = sorted(str(p) for p in Path(a.dir).rglob("*") if p.suffix.lower() in (".mid", ".midi"))
    files = files[:a.max_files]
    print(f"  entrenando con {len(files)} ficheros, {a.iters} iteraciones…")
    m = train_model(files, a.iters, parse_meter(a.meter))
    m.save(a.output)
    print(f"  modelo → {a.output}")
    return 0


def cmd_selftest(a) -> int:
    return run_selftest(a.pieces, a.seed)


def build_parser():
    ap = argparse.ArgumentParser(prog="score_layers.py",
                                 description="Capas de anotación compartidas: compás, tonalidad, acorde, "
                                             "función de nota y prolongación.")
    ap.add_argument("--no-color", action="store_true")
    sp = ap.add_subparsers(dest="cmd")
    p = sp.add_parser("analyze", help="MIDI → capas JSON")
    p.add_argument("midi")
    p.add_argument("--output")
    p.add_argument("--notes", action="store_true")
    p.add_argument("--tree", action="store_true")
    p.add_argument("--text", action="store_true")
    p.add_argument("--model")
    p.add_argument("--meter", metavar="N/D")
    p.add_argument("--trans-weight", type=float, default=0.6)
    p.add_argument("--min-seg", type=int, default=1)
    p.add_argument("--max-tree-notes", type=int, default=100)
    p.add_argument("--rounds", type=int, default=2)
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(fn=cmd_analyze)
    p = sp.add_parser("show", help="tabla legible por compás")
    p.add_argument("input")
    p.add_argument("--model")
    p.add_argument("--meter", metavar="N/D")
    p.add_argument("--notes", action="store_true")
    p.set_defaults(fn=cmd_show)
    p = sp.add_parser("reduce", help="reducción de la línea superior a un nivel")
    p.add_argument("midi")
    p.add_argument("--level", type=int, default=2)
    p.add_argument("--output")
    p.add_argument("--max-tree-notes", type=int, default=100)
    p.add_argument("--with-bass", action="store_true")
    p.add_argument("--keep", type=float, default=None, metavar="FRAC")
    p.set_defaults(fn=cmd_reduce)
    p = sp.add_parser("train", help="aprende transiciones de un corpus")
    p.add_argument("dir")
    p.add_argument("--output", default="score_layers.model.json")
    p.add_argument("--iters", type=int, default=2)
    p.add_argument("--max-files", type=int, default=200)
    p.add_argument("--meter", metavar="N/D")
    p.set_defaults(fn=cmd_train)
    p = sp.add_parser("selftest", help="exactitud sobre piezas sintéticas")
    p.add_argument("--pieces", type=int, default=24)
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(fn=cmd_selftest)
    for sub in sp.choices.values():          # --no-color también tras el subcomando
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
    print(f"\n{'═' * 78}\n  {_c('B')}SCORE LAYERS v{VERSION}  ·  {a.cmd}{_c('R')}\n{'═' * 78}")
    try:
        return a.fn(a)
    except (ValueError, OSError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
