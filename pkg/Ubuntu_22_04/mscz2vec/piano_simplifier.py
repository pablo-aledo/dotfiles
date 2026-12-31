#!/usr/bin/env python3
r"""
piano_simplifier.py — Simplificador de piano por grados: sustitución
armónica/melódica + optimizador adaptativo + rejilla + preparación automática
(MIDI → MIDI, autocontenido)
(versión 4.0 «arreglo»: sucesor de old/combined_simplifier_hybrid.py v3.0).

NOVEDADES v5 (niveles): --level beginner|intermediate|advanced deriva versiones con un perfil
aprendido de 553 MIDIs graduados (ver bloque [NIVEL]); --target-grade 1..5 usa ese perfil (--legacy
para el motor clasico); --excerpt recorta extractos; --transpose es opt-in (en el corpus la
transposicion automatica coincidia con la real menos que no transponer).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Mismo núcleo que old/combined_simplifier_hybrid.py (sustitución armónica/melódica
que nunca reduce el nº de notas, optimizador de aceptación adaptativa por
pasadas y rejilla de respaldo desde el snapshot estructural; fichero único que
no importa otros módulos del proyecto), más una capa de preparación y de
arreglo pensada para que la salida suene a arreglo pianístico y no solo a
partitura «vaciada». Reduce a un grado --target-grade 1..8.

Novedades de v4 respecto a v3 (son independientes de --no-transforms):
  - Detección y corrección del compás: si el perfil de acentos indica otro
    metro que el declarado (p. ej. un vals en 3/4 exportado como 4/4), se
    corrige. Desactivable con --no-meter-detect.
  - Transposición opcional a la tonalidad con menos teclas negras (se
    pide con --transpose; por defecto se conserva la original).
  - Protección de la melodía: greedy y rejilla no eliminan notas de la línea
    melódica (comportamiento v3 con --no-protect-melody; necesario si se piden
    grados muy bajos a toda costa).
  - Retexturizado: la mano izquierda se regenera como patrón de acompañamiento
    regular y la derecha se adelgaza a la melodía, hasta --retexture-max-grade
    (defecto 6; por encima se respeta la textura original) y solo si la mano
    izquierda es lo bastante irregular. Desactivable con --no-retexture.
  - --max-voices-per-chord N: adelgaza cada bloque de acorde de una mano a N
    voces antes del greedy, uniforme para todos los grados; útil cuando la
    dificultad viene de acordes en bloque densos y el grado no se alcanza.

Técnicas heredadas de v3 (taxonomía de 6 categorías): [ESTRUCTURAL] suelo
schenkeriano + greedy por compás; [REJILLA] garantía de alcanzar el grado;
[ARMÓNICA] simplify_harmony y clarify_bass; [MELÓDICA] resolve_ornaments y
reduce_melodic_leaps; [REGISTRO] close_voicings; [TEXTURA]
arpeggiate_dense_chords y collapse_octave_doubles; [RÍTMICA]
merge_repeated_notes, quantize_light y align_hands; [ADITIVA]
add_connective_notes (solo si mejora el grado medido). trim_overlaps actúa como
red de seguridad tras toda técnica que mueva onsets.

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  Arreglo completo (defecto)   Preparación v4 (metro, transposición, melodía
                               protegida, retexturizado) + capa híbrida +
                               rejilla.
  --no-transforms              Desactiva la capa híbrida (pre-pasada
                               armónica/melódica y optimizador): motor
                               estructural puro (suelo + greedy + rejilla).
  --no-additive                El optimizador no añade notas (add_connective_notes).
  --protect-bars / --soften-bars
                               Compases que se dejan EXACTAMENTE como el
                               original (excluidos del grado; el informe da
                               además el grado real incluyéndolos) / se
                               simplifican con criterio más estricto (cuentan
                               para el grado y quedan protegidos de la rejilla).
                               Combinables, pero un mismo compás en ambas
                               listas produce un error.
  --report-bars                Solo imprime el grado por compás y termina.

────────────────────────────────────────────────────────────────────────────
Entradas y salidas
────────────────────────────────────────────────────────────────────────────
  Entrada : un MIDI de piano (posicional).
  Salida  : <nombre>_grade<N>.mid por cada --target-grade en --outdir (o junto
            al MIDI) e informe por consola con el grado alcanzado y el método
            por grado (p. ej. con "+rejilla" si hubo que recurrir a ella).
            Con --report-bars solo imprime "compás N: grado G/8".
  Códigos de salida: 0 correcto; 1 si algún --target-grade queda fuera de 1-8.

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  Selección y salida
    midi                       Fichero MIDI de entrada (posicional).
    --target-grade N [N …]     Uno o más grados objetivo, 1-8 (obligatorio).
    --floor-level L            Suelo estructural: 'ursatz' (defecto) o índice.
    --split PITCH              Pitch MIDI que separa las manos (defecto 60 = C4).
    --outdir DIR               Carpeta de salida (defecto: la del MIDI).
    --report-bars              Solo grado por compás (numeración interna).
  Capa híbrida (heredada de v3)
    --no-transforms            Desactiva toda la capa híbrida.
    --no-additive              Sin notas añadidas.
    --max-transform-passes N   Pasadas máximas del optimizador (defecto 8).
    --max-voices-per-chord N   Adelgaza cada bloque de acorde a N voces (previo
                               al greedy; defecto: sin límite).
  Compases especiales
    --protect-bars B [B …]     Compases intactos (excluidos del cálculo).
    --soften-bars B [B …]      Compases con simplificación más fiel.
    --soften-span N            Extensión máxima en semitonos (defecto 10).
    --soften-leap N            Salto máximo en semitonos (defecto 7).
    --soften-stretch F         Separación entre ataques, factor (defecto 1.25).
  Preparación v4
    --no-meter-detect          No corregir el compás declarado en el MIDI.
    --transpose                Transportar a la tonalidad con menos negras.
    --no-protect-melody        Permitir eliminar notas de la melodía.
    --no-retexture             No regenerar la mano izquierda ni adelgazar la MD.
    --retexture-max-grade N    Grado máximo al que se retexturiza (defecto 6).

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  # Cuatro grados con todo activado:
  python piano_simplifier.py obra.mid --target-grade 1 3 5 7

  # Carpeta de salida, más pasadas y corte de manos explícito:
  python piano_simplifier.py obra.mid --target-grade 2 \
      --outdir out/ --max-transform-passes 12 --split 60

  # Acordes en bloque densos: limitar a 3 voces por mano y acordes:
  python piano_simplifier.py obra.mid --target-grade 4 --max-voices-per-chord 3

  # Grado muy bajo permitiendo tocar la melodía, sin notas añadidas:
  python piano_simplifier.py obra.mid --target-grade 1 \
      --no-protect-melody --no-additive

  # Conservar tonalidad y compás originales:
  python piano_simplifier.py obra.mid --target-grade 3 --transpose --no-meter-detect

  # Respetar la textura original (sin retexturizar) o retexturizar hasta el grado 4:
  python piano_simplifier.py obra.mid --target-grade 3 --no-retexture
  python piano_simplifier.py obra.mid --target-grade 3 --retexture-max-grade 4

  # Solo motor estructural + rejilla:
  python piano_simplifier.py obra.mid --target-grade 6 --no-transforms

  # Localizar pasajes densos (grado por compás) y luego tratarlos:
  python piano_simplifier.py obra.mid --target-grade 3 --report-bars
  python piano_simplifier.py obra.mid --target-grade 3 \
      --protect-bars 45 46 47 48 --soften-bars 60 61 62 63 64 \
      --soften-span 9 --soften-leap 5 --soften-stretch 1.4

────────────────────────────────────────────────────────────────────────────
Dependencias y relación con otras versiones
────────────────────────────────────────────────────────────────────────────
Solo numpy; fichero único y autocontenido. Predecesor: old/combined_simplifier_hybrid.py
(v3.0). Motor base y escalera schenkeriana: combined_simplifier_schenker.py.

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
@params v1
[*]
--level list of=str  # deriva versiones beginner / intermediate / advanced con el perfil aprendido del corpus (en vez de…
--excerpt str  # [con --level] recorta un extracto contiguo: nº de compases o 'auto' (beginner ≈40%% de la pieza, 8-32…
--excerpt-start int  # [con --excerpt] compas inicial del extracto (defecto: primer compas con notas)
--legacy bool default=false  # usar el motor clasico tambien para --target-grade 1..5 (por defecto esos grados se derivan con el perfil…
--transpose bool default=false  # transportar a la tonalidad con menos teclas negras (OPT-IN desde v5: en el corpus coincide menos con la…
midi file io=in ext=mid required
--target-grade list of=int
--floor-level str default=ursatz
--split int default=60
--outdir dir io=out
--no-transforms bool default=false  # desactiva TODA la capa hibrida (pre-pasada armonica/melodica + optimizador de transformaciones): replica…
--no-additive bool default=false  # el optimizador no probara add_connective_notes (solo tecnicas que nunca añaden notas)
--max-transform-passes int default=8  # numero maximo de pasadas del bucle de aceptacion adaptativa (def. 8)
--protect-bars list of=int  # [OPCION A: excepcion] compas(es) que se dejan EXACTAMENTE como en el original (numeracion interna, la…
--soften-bars list of=int  # [OPCION B: suavizado] compas(es) que se simplifican con criterio mas estricto que el resto…
--soften-span int default=10  # [solo --soften-bars] extension maxima (semitonos) tras close_voicings dentro de los compases suavizados…
--soften-leap int default=7  # [solo --soften-bars] salto maximo (semitonos) tras reduce_melodic_leaps dentro de los compases suavizados…
--soften-stretch float default=1.25  # [solo --soften-bars] factor de separacion entre ataques consecutivos dentro de los compases suavizados…
--no-meter-detect bool default=false  # [v4] no corregir el metro declarado en el MIDI aunque el perfil de acentos indique otro (p.ej. un vals en…
--no-transpose bool default=false  # sin efecto desde v5 (no transportar es el defecto)
--no-protect-melody bool default=false  # [v4] permitir que greedy/rejilla eliminen notas de la linea melodica (comportamiento v3; necesario si se…
--no-retexture bool default=false  # [v4] no regenerar la mano izquierda como patron de acompañamiento regular ni adelgazar la MD a la melodia
--retexture-max-grade int default=6  # [v4] target-grade maximo al que se aplica el retexturizado (def. 6; por encima se respeta la textura original)
--max-voices-per-chord int  # adelgaza cada bloque de acorde de una mano a N voces como paso previo al greedy (uniforme para todos los…
--report-bars bool default=false  # solo imprime el grado por compas (util para localizar clímax o pasajes problematicos) y sale
@end
"""

# ──────────────────────────────────────────────────────────────────────────────
#  NOVEDADES v4.0 [ARREGLO] (derivadas de comparar la salida v3 contra una
#  simplificacion manual de referencia; todas activas por defecto):
#   · detect_and_fix_meter    — corrige metro declarado erroneo (4/4 vs vals 3/4)
#   · choose_transposition    — transporta a la tonalidad con menos teclas negras
#   · protect_melody          — la linea melodica es intocable para greedy/rejilla
#   · _snap_composite         — cuantizacion binaria+tresillos (no destruye tresillos)
#   · retexture_accompaniment — regenera la MI como patron regular desde la armonia
#   · thin_rh_to_melody       — la MD lleva la melodia (+ refuerzo puntual)
#   · normalize_melody_durations — limpia duraciones de MIDI 'de interpretacion'
#   · formula de dificultad de 7 factores (añade teclas negras e irregularidad
#     ritmica: sin ellas el optimizador no podia 'ver' estas ganancias)
#  Flags para desactivar: --no-meter-detect --no-protect-melody
#  --no-retexture --retexture-max-grade N
# ──────────────────────────────────────────────────────────────────────────────

# ══════════════════════════════════════════════════════════════════════════════
#  [ESTRUCTURAL] MOTOR DE ANALISIS — E/S MIDI, armonia, clasificacion de notas, suelo
#  schenkeriano, formula de dificultad de 5 factores y greedy por compas.
# ══════════════════════════════════════════════════════════════════════════════
import sys
import json
import bisect
import argparse
import math
from pathlib import Path
from dataclasses import dataclass, field
from collections import defaultdict
from typing import Optional, List, Dict, Tuple, Literal, Set

import numpy as np

VERSION = "5.0-niveles"

# ── NOTA SOBRE EL COMPORTAMIENTO ESPERADO ─────────────────────────────────
# En piezas densas en acordes en bloque (poca ornamentacion de superficie,
# mucho tono del acorde estructuralmente relevante), es normal que el greedy
# estructural no consiga alcanzar --target-grade bajos: el suelo protege las
# notas de melodia/bajo estructuralmente centrales y, en ese tipo de piezas,
# apenas queda margen de reduccion antes de llegar a esos grados. Cuando eso
# ocurre entra en juego la rejilla de respaldo (ver seccion [REJILLA]), que
# si garantiza alcanzar cualquier grado. No es un fallo del algoritmo, sino
# el resultado esperable de que esta reduccion nunca inventa simplificaciones
# fuera del vocabulario de funciones tonales CT/PT/NT/APP/SUS/ANT/ESC.
#
# La identidad de cada nota se conserva a traves de los distintos niveles de
# reduccion mediante NoteRec.orig_id (indice estable en la lista de notas de
# superficie), ya que la extension de huecos puede desplazar ligeramente el
# tick de notas vecinas de forma distinta segun el nivel: comparar por
# (pitch, tick) no seria fiable para verificar que un grado mas exigente es
# subconjunto de uno menos exigente.
# ───────────────────────────────────────────────────────────────────────────

_COLORS = {"R": "\033[0m", "B": "\033[1m", "G": "\033[90m",
           "GRN": "\033[92m", "YEL": "\033[93m", "RED": "\033[91m", "CYA": "\033[96m"}
_USE_COLOR = sys.stdout.isatty()

LIMITATION_NOTICE = (
    "esta reduccion prioriza coherencia tonal (peso estructural GTTM/Schenker). "
    "No protege motivos ritmicos o gestos de superficie que se repiten pero no "
    "son estructuralmente centrales (ostinatos, sincopas caracteristicas, "
    "riffs). Si la pieza depende fuertemente de un patron reconocible, revisa "
    "manualmente que no se haya eliminado."
)

_LEVELS = ["principiante", "elemental", "elemental-medio", "intermedio",
           "intermedio-alto", "avanzado", "avanzado-alto", "virtuoso"]


def _ensure_parent(path):
    """Contrato de la suite: toda salida crea su directorio padre.
    Devuelve `path` sin modificar (solo actúa sobre rutas, no sobre ficheros)."""
    import os as _os
    if isinstance(path, (str, bytes, _os.PathLike)):
        d = _os.path.dirname(_os.path.abspath(_os.fsdecode(path)))
        if d:
            _os.makedirs(d, exist_ok=True)
    return path


def _c(k):
    return _COLORS.get(k, "") if _USE_COLOR else ""


# ══════════════════════════════════════════════════════════════════════════════
#  [0] E/S MIDI AUTOCONTENIDA (lectura/escritura de MThd/MTrk sin librerias)
# ══════════════════════════════════════════════════════════════════════════════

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
        raise ValueError(f"{path}: division SMPTE no soportada")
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
                ev = MidiEvent(abs=t, kind="meta", meta_type=mtype,
                               data=bytes([0xFF, mtype]) + _write_vlq(mlen) + mdata)
                if mtype == 0x03 and not trk.name:
                    trk.name = mdata.decode("latin-1", errors="replace").strip()
                elif mtype == 0x51 and mlen == 3:
                    mid.tempo_map.append((t, int.from_bytes(mdata, "big")))
                elif mtype == 0x58 and mlen >= 2:
                    mid.timesig_map.append((t, mdata[0], 2 ** mdata[1]))
                if mtype != 0x2F:
                    trk.events.append(ev)
            elif status in (0xF0, 0xF7):
                slen, j = _read_vlq(chunk, j)
                sdata = chunk[j:j + slen]; j += slen
                trk.events.append(MidiEvent(abs=t, kind="sysex",
                                            data=bytes([status]) + _write_vlq(slen) + sdata))
            else:
                hi, ch = status & 0xF0, status & 0x0F
                if hi in (0xC0, 0xD0):
                    d1 = chunk[j]; j += 1
                    trk.events.append(MidiEvent(abs=t, kind="channel", channel=ch,
                                                data=bytes([status, d1])))
                else:
                    d1, d2 = chunk[j], chunk[j + 1]; j += 2
                    if hi == 0x90 and d2 > 0:
                        trk.events.append(MidiEvent(abs=t, kind="note_on", channel=ch,
                                                    pitch=d1, vel=d2))
                    elif hi == 0x80 or (hi == 0x90 and d2 == 0):
                        trk.events.append(MidiEvent(abs=t, kind="note_off", channel=ch,
                                                    pitch=d1, vel=d2))
                    else:
                        trk.events.append(MidiEvent(abs=t, kind="channel", channel=ch,
                                                    data=bytes([status, d1, d2])))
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
        for ev in evs:
            body += _write_vlq(max(0, ev.abs - last))
            last = ev.abs
            if ev.kind == "note_on":
                body += bytes([0x90 | (ev.channel & 0x0F), ev.pitch & 0x7F, ev.vel & 0x7F])
            elif ev.kind == "note_off":
                body += bytes([0x80 | (ev.channel & 0x0F), ev.pitch & 0x7F, ev.vel & 0x7F])
            else:
                body += ev.data
        body += _write_vlq(0) + bytes([0xFF, 0x2F, 0x00])
        chunks.append(b"MTrk" + len(body).to_bytes(4, "big") + bytes(body))
    header = (b"MThd" + (6).to_bytes(4, "big") + mid.fmt.to_bytes(2, "big")
              + len(mid.tracks).to_bytes(2, "big") + mid.tpb.to_bytes(2, "big"))
    _ensure_parent(Path(path)).write_bytes(header + b"".join(chunks))


class TimeContext:
    """Conversion ticks <-> beats/compases/segundos, incluyendo .sec()
    tempo-aware (necesaria para calcular el peak_nps -notas por segundo
    pico- que usa la formula de dificultad)."""

    def __init__(self, mid: MidiData):
        self.tpb = mid.tpb
        self.timesig_map = mid.timesig_map
        self._bars = []
        bar, prev_tick = 1.0, 0
        prev_tpc = self.tpb * 4 * self.timesig_map[0][1] // self.timesig_map[0][2]
        for tick, num, den in self.timesig_map:
            bar += (tick - prev_tick) / prev_tpc
            tpc = max(1, self.tpb * 4 * num // den)
            self._bars.append((tick, bar, tpc))
            prev_tick, prev_tpc = tick, tpc
        if not self._bars or self._bars[0][0] > 0:
            self._bars.insert(0, (0, 1.0, prev_tpc))

        tempo_map = list(mid.tempo_map)
        if not tempo_map or tempo_map[0][0] != 0:
            tempo_map = [(0, 500000)] + tempo_map
        self._tempo_segs = []
        cum_sec = 0.0
        prev_t, prev_us = 0, tempo_map[0][1]
        for tick, us in tempo_map:
            if tick > prev_t:
                cum_sec += (tick - prev_t) * prev_us / 1_000_000.0 / self.tpb
            self._tempo_segs.append((tick, cum_sec, us))
            prev_t, prev_us = tick, us

    def beat(self, tick: int) -> float:
        return tick / self.tpb

    def bar(self, tick: int) -> int:
        seg = self._bars[0]
        for s in self._bars:
            if s[0] <= tick:
                seg = s
            else:
                break
        t0, bar0, tpc = seg
        return int(bar0 + (tick - t0) / tpc)

    def beat_in_bar(self, tick: int, num: int) -> float:
        seg = self._bars[0]
        for s in self._bars:
            if s[0] <= tick:
                seg = s
            else:
                break
        t0, _, tpc = seg
        beats_per_bar = tpc / self.tpb
        offset_ticks = (tick - t0) % tpc
        return (offset_ticks / tpc) * beats_per_bar

    def sec(self, tick: int) -> float:
        seg = self._tempo_segs[0]
        for s in self._tempo_segs:
            if s[0] <= tick:
                seg = s
            else:
                break
        t0, sec0, us = seg
        return sec0 + (tick - t0) * us / 1_000_000.0 / self.tpb

    def bar_start_tick(self, bar: int) -> int:
        tick, step = 0, max(1, self.tpb // 8)
        limit = 20_000_000
        while tick < limit:
            if self.bar(tick) >= bar:
                return tick
            tick += step
        return limit

    def bar_range_ticks(self, bar: int) -> Tuple[int, int]:
        return self.bar_start_tick(bar), self.bar_start_tick(bar + 1)


@dataclass
class Note:
    pitch: int
    start: int      # ticks
    end: int        # ticks
    vel: int = 90
    channel: int = 0

    def start_beat(self, tc: TimeContext) -> float:
        return tc.beat(self.start)

    def end_beat(self, tc: TimeContext) -> float:
        return tc.beat(self.end)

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
        raise ValueError("el MIDI no contiene notas")
    notes.sort(key=lambda n: (n.start, n.pitch))
    return mid, tc, notes


# ══════════════════════════════════════════════════════════════════════════════
#  [1] ARMONIA — solo lo necesario para classify_note / structural_weight /
#      el calculo del suelo estructural (no genera numerales romanos)
# ══════════════════════════════════════════════════════════════════════════════

CHORD_TEMPLATES = {
    "": {0, 4, 7}, "m": {0, 3, 7}, "dim": {0, 3, 6}, "aug": {0, 4, 8},
    "maj7": {0, 4, 7, 11}, "m7": {0, 3, 7, 10}, "7": {0, 4, 7, 10},
    "m7b5": {0, 3, 6, 10}, "dim7": {0, 3, 6, 9},
}

_KS_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52,
                    5.19, 2.39, 3.66, 2.29, 2.88])
_KS_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54,
                    4.75, 3.98, 2.69, 3.34, 3.17])

MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]

_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def pc_name(pc: int) -> str:
    return NOTE_NAMES[pc % 12]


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


def detect_chord(pcs_weight: Dict[int, float], bass_pc: Optional[int]) -> Tuple[Optional[int], str, float]:
    """Devuelve (root_pc, sufijo, puntuación) por mejor ajuste de plantilla,
    ponderado por duración de cada clase de altura (ver _weighted_chord_fit)."""
    best = _weighted_chord_fit(pcs_weight, bass_pc, CHORD_TEMPLATES)
    if best is None:
        return (None, "", 0.0)
    return best[0], best[1], best[2]


def detect_key(pc_hist: np.ndarray) -> Tuple[int, str]:
    best = (0, "maj", -1e9)
    for tonic in range(12):
        maj_prof = np.roll(_KS_MAJ, tonic)
        min_prof = np.roll(_KS_MIN, tonic)
        cm = float(np.corrcoef(pc_hist, maj_prof)[0, 1]) if pc_hist.sum() else 0.0
        cn = float(np.corrcoef(pc_hist, min_prof)[0, 1]) if pc_hist.sum() else 0.0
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
    if not name:
        raise ValueError(f"tonalidad invalida: {key}")
    letter = name[0].upper()
    if letter not in _PC:
        raise ValueError(f"tonalidad invalida: {key}")
    pc = _PC[letter]
    rest = name[1:]
    if rest.startswith("#"):
        pc += 1
    elif rest.lower().startswith("b"):
        pc -= 1
    return pc % 12, mode


@dataclass
class ChordSpan:
    start_beat: float
    end_beat: float
    root: Optional[int]
    quality: str
    bass_pc: Optional[int] = None


def chord_tone_pcs(chord: Optional[ChordSpan]) -> set:
    if chord is None or chord.root is None:
        return set()
    templ = CHORD_TEMPLATES.get(chord.quality, {0, 4, 7})
    return {(chord.root + iv) % 12 for iv in templ}


def _bar_start_tick(tc: TimeContext, bar: int) -> int:
    return tc.bar_start_tick(bar)


def analyze_harmony_local(notes: List[Note], tc: TimeContext,
                           key: Optional[str] = None,
                           window_beats: Optional[float] = None) -> Tuple[int, str, List[ChordSpan]]:
    """Segmentacion armonica autocontenida: un acorde por ventana temporal
    (por defecto, un acorde por compas). No genera numerales romanos, solo
    lo necesario para clasificar notas y calcular el suelo estructural."""
    last_tick = max(n.end for n in notes)
    n_bars = max(1, tc.bar(last_tick - 1))

    pc_hist = np.zeros(12)
    for n in notes:
        pc_hist[n.pitch % 12] += (n.end - n.start)
    if key:
        tonic_pc, mode = _parse_key(key)
    else:
        tonic_pc, mode = detect_key(pc_hist)

    tpb = tc.tpb
    segments = []
    if window_beats:
        step = int(round(window_beats * tpb))
        t = 0
        while t < last_tick:
            segments.append((t, t + step))
            t += step
    else:
        for bar in range(1, n_bars + 1):
            t0 = _bar_start_tick(tc, bar)
            t1 = _bar_start_tick(tc, bar + 1)
            segments.append((t0, t1))

    spans: List[ChordSpan] = []
    for (t0, t1) in segments:
        seg_notes = [n for n in notes if n.start < t1 and n.end > t0]
        b0, b1 = tc.beat(t0), tc.beat(t1)
        if not seg_notes:
            spans.append(ChordSpan(b0, b1, None, "", None))
            continue
        pcs_weight: Dict[int, float] = {}
        for n in seg_notes:
            dur = min(n.end, t1) - max(n.start, t0)
            pcs_weight[n.pitch % 12] = pcs_weight.get(n.pitch % 12, 0) + dur
        bass_pc = min(seg_notes, key=lambda n: n.pitch).pitch % 12
        root, suffix, score = detect_chord(pcs_weight, bass_pc)
        if root is None:
            spans.append(ChordSpan(b0, b1, None, "", bass_pc))
            continue
        spans.append(ChordSpan(b0, b1, root, suffix, bass_pc))

    return tonic_pc, mode, spans


def chord_at(spans: List[ChordSpan], beat: float) -> Optional[ChordSpan]:
    for sp in spans:
        if sp.start_beat <= beat < sp.end_beat:
            return sp
    return spans[-1] if spans else None


def scale_degree(pitch: int, tonic_pc: int, mode: str) -> Optional[int]:
    scale = MAJOR_SCALE if mode == "maj" else MINOR_SCALE
    rel = (pitch - tonic_pc) % 12
    if rel in scale:
        return scale.index(rel) + 1
    return None


# ══════════════════════════════════════════════════════════════════════════════
#  [2] PESO METRICO — cuanto pesa cada posicion dentro del compas segun su
#      nivel de subdivision binaria (el primer tiempo pesa mas, etc.)
# ══════════════════════════════════════════════════════════════════════════════

def metric_weights(num: int, subdiv: int) -> np.ndarray:
    n = num * subdiv
    W = np.zeros(n)
    for i in range(n):
        level, k = 0, i
        while k % 2 == 0 and k != 0:
            k //= 2
            level += 1
        W[i] = level + 1
        if i == 0:
            W[i] = level + num + 2
    return W


def note_metric_weight(note: Note, tc: TimeContext, num: int, subdiv: int,
                        W: np.ndarray) -> float:
    pos = tc.beat_in_bar(note.start, num)
    idx = int(round(pos * subdiv)) % (num * subdiv)
    w_max = float(W.max()) if W.size else 1.0
    return float(W[idx] / w_max)


# ══════════════════════════════════════════════════════════════════════════════
#  [3] SKYLINE
# ══════════════════════════════════════════════════════════════════════════════

def build_skyline(notes: List[Note]) -> Tuple[List[Note], List[Note]]:
    """Reduce la textura a dos lineas monofonicas: voz superior (skyline
    agudo, la nota mas aguda sonando en cada instante) y voz inferior
    (skyline grave, la mas grave). Esta lente de 2 voces es la que se usa
    para clasificar la funcion tonal de cada nota (CT/PT/NT/...); el resto
    de la textura (voces internas) se clasifica despues con una regla mas
    simple basada solo en si la nota pertenece al acorde vigente (ver
    build_note_records)."""
    if not notes:
        return [], []
    bounds = sorted(set(n.start for n in notes) | set(n.end for n in notes))
    melody_segs: List[Tuple[int, Note]] = []
    bass_segs: List[Tuple[int, Note]] = []
    for t0, t1 in zip(bounds[:-1], bounds[1:]):
        mid = (t0 + t1) / 2.0
        active = [n for n in notes if n.start <= mid < n.end]
        if not active:
            continue
        top = max(active, key=lambda n: n.pitch)
        bot = min(active, key=lambda n: n.pitch)
        melody_segs.append((id(top), Note(pitch=top.pitch, start=t0, end=t1, vel=top.vel)))
        bass_segs.append((id(bot), Note(pitch=bot.pitch, start=t0, end=t1, vel=bot.vel)))

    def _merge(segs: List[Tuple[int, Note]]) -> List[Note]:
        out: List[Note] = []
        out_ids: List[int] = []
        for note_id, s in segs:
            if out and out_ids[-1] == note_id and out[-1].end == s.start:
                out[-1].end = s.end
            else:
                out.append(Note(pitch=s.pitch, start=s.start, end=s.end, vel=s.vel))
                out_ids.append(note_id)
        return out

    return _merge(melody_segs), _merge(bass_segs)


# ══════════════════════════════════════════════════════════════════════════════
#  [4] CLASIFICACION DE NOTAS NO-ARMONICAS
#      Determina si cada nota de una voz melodica es tono del acorde (CT) o
#      una de las figuraciones no-armonicas clasicas: nota de paso (PT),
#      nota de bordado (NT), apoyatura (APP), suspension (SUS), anticipacion
#      (ANT) o escapada (ESC).
# ══════════════════════════════════════════════════════════════════════════════

NoteFunction = Literal["CT", "PT", "NT", "APP", "SUS", "ANT", "ESC", "UNCLASSIFIED"]

_STEP_MAX = 2


def classify_note(note: Note,
                   prev_note: Optional[Note],
                   next_note: Optional[Note],
                   chord_now: Optional[ChordSpan],
                   chord_prev: Optional[ChordSpan],
                   chord_next: Optional[ChordSpan],
                   metric_weight: float) -> NoteFunction:
    pc = note.pitch % 12
    ct_now = chord_tone_pcs(chord_now)

    if pc in ct_now:
        return "CT"

    step_in = (note.pitch - prev_note.pitch) if prev_note is not None else None
    step_out = (next_note.pitch - note.pitch) if next_note is not None else None

    if (prev_note is not None and note.pitch == prev_note.pitch and chord_prev is not None
            and pc in chord_tone_pcs(chord_prev) and step_out is not None
            and step_out < 0 and abs(step_out) <= _STEP_MAX):
        target_ct = ct_now | chord_tone_pcs(chord_next)
        if next_note is not None and (next_note.pitch % 12) in target_ct:
            return "SUS"

    if (step_in is not None and abs(step_in) > _STEP_MAX and metric_weight >= 0.5
            and step_out is not None and abs(step_out) <= _STEP_MAX):
        target_ct = ct_now | chord_tone_pcs(chord_next)
        if next_note is not None and (next_note.pitch % 12) in target_ct:
            return "APP"

    if (chord_next is not None and metric_weight < 0.5
            and pc in chord_tone_pcs(chord_next) and pc not in ct_now):
        return "ANT"

    if (step_in is not None and step_out is not None
            and abs(step_in) <= _STEP_MAX and abs(step_out) > _STEP_MAX
            and step_in != 0 and (step_in > 0) != (step_out > 0)):
        return "ESC"

    if (step_in is not None and step_out is not None
            and 0 < abs(step_in) <= _STEP_MAX and 0 < abs(step_out) <= _STEP_MAX):
        if (step_in > 0) == (step_out > 0):
            return "PT"
        return "NT"

    return "UNCLASSIFIED"


# ══════════════════════════════════════════════════════════════════════════════
#  [5] PESO ESTRUCTURAL — combina funcion tonal, peso metrico y duracion en
#      un unico numero que mide cuan importante es una nota para conservar
#      la identidad de la pieza
# ══════════════════════════════════════════════════════════════════════════════

DEFAULT_WEIGHTS = {
    "CT": 1.0, "SUS": 0.7, "APP": 0.5, "ANT": 0.3,
    "PT": 0.25, "NT": 0.2, "ESC": 0.2, "UNCLASSIFIED": 0.4,
}


def structural_weight(function: NoteFunction, metric_weight: float,
                       duration_beats: float,
                       weights: Dict[str, float] = None) -> float:
    weights = weights or DEFAULT_WEIGHTS
    base = weights.get(function, 0.4)
    duration_factor = min(max(duration_beats, 0.0) / 1.0, 1.5) if duration_beats > 0 else 1.0
    duration_factor = max(duration_factor, 0.5)
    return base * (0.5 + 0.5 * metric_weight) * duration_factor


@dataclass
class ScoredNote:
    note: Note
    function: NoteFunction
    weight: float
    beat: float


def _score_voice(voice_notes: List[Note], tc: TimeContext, spans: List[ChordSpan],
                  num: int, subdiv: int, W: np.ndarray,
                  weights_cfg: Dict[str, float]) -> List[ScoredNote]:
    scored: List[ScoredNote] = []
    for i, n in enumerate(voice_notes):
        beat = n.start_beat(tc)
        chord_now = chord_at(spans, beat)
        chord_prev = chord_at(spans, voice_notes[i - 1].start_beat(tc)) if i > 0 else None
        chord_next = chord_at(spans, voice_notes[i + 1].start_beat(tc)) if i < len(voice_notes) - 1 else None
        mweight = note_metric_weight(n, tc, num, subdiv, W)
        func = classify_note(
            n,
            voice_notes[i - 1] if i > 0 else None,
            voice_notes[i + 1] if i < len(voice_notes) - 1 else None,
            chord_now, chord_prev, chord_next, mweight)
        w = structural_weight(func, mweight, n.duration_beats(tc), weights_cfg)
        scored.append(ScoredNote(note=n, function=func, weight=w, beat=beat))
    return scored


# ══════════════════════════════════════════════════════════════════════════════
#  [6] SUELO ESTRUCTURAL — reduccion schenkeriana local por niveles: en cada
#      nivel se eliminan las notas de menor peso estructural (fusionando
#      grupos de notas sobre el mismo acorde en una sola nota representativa)
#      hasta converger. Solo se calcula lo necesario para saber que notas
#      sobreviven en el nivel pedido por --floor-level.
# ══════════════════════════════════════════════════════════════════════════════

def _reduce_level1(scored: List[ScoredNote], threshold: float) -> Tuple[List[ScoredNote], List[Note]]:
    """Primer nivel de reduccion: elimina notas con peso estructural por
    debajo de `threshold` y extiende la nota vecina superviviente para
    cubrir el hueco dejado (extension de huecos)."""
    if not scored:
        return [], []
    n = len(scored)
    keep_mask = [s.weight >= threshold for s in scored]
    if not any(keep_mask):
        best = max(range(n), key=lambda i: scored[i].weight)
        keep_mask[best] = True
        keep_mask[0] = True
        keep_mask[-1] = True

    kept_idx = [i for i in range(n) if keep_mask[i]]
    starts = {i: scored[i].note.start for i in kept_idx}
    ends = {i: scored[i].note.end for i in kept_idx}

    def _next_kept(j):
        return next((k for k in kept_idx if k > j), None)

    def _prev_kept(j):
        return next((k for k in reversed(kept_idx) if k < j), None)

    removed_notes: List[Note] = []
    for j in range(n):
        if keep_mask[j]:
            continue
        removed_notes.append(scored[j].note)
        pulls_backward = scored[j].function in ("APP", "SUS")
        if pulls_backward:
            nxt = _next_kept(j)
            if nxt is not None:
                starts[nxt] = min(starts[nxt], scored[j].note.start)
                continue
            prv = _prev_kept(j)
            if prv is not None:
                ends[prv] = max(ends[prv], scored[j].note.end)
        else:
            prv = _prev_kept(j)
            if prv is not None:
                ends[prv] = max(ends[prv], scored[j].note.end)
                continue
            nxt = _next_kept(j)
            if nxt is not None:
                starts[nxt] = min(starts[nxt], scored[j].note.start)

    result: List[ScoredNote] = []
    for i in kept_idx:
        s = scored[i]
        new_note = Note(pitch=s.note.pitch, start=starts[i], end=ends[i], vel=s.note.vel)
        result.append(ScoredNote(note=new_note, function=s.function, weight=s.weight, beat=s.beat))

    for k in range(1, len(result)):
        if result[k].note.start < result[k - 1].note.end:
            result[k - 1].note.end = result[k].note.start

    return result, removed_notes


def _is_leading_tone_resolution(prev: ScoredNote, cur: ScoredNote, tonic_pc: int, mode: str) -> bool:
    dp = scale_degree(prev.note.pitch, tonic_pc, mode)
    dc = scale_degree(cur.note.pitch, tonic_pc, mode)
    if dp != 7 or dc != 1:
        return False
    return abs(cur.note.pitch - prev.note.pitch) in (1, 2) and cur.note.pitch > prev.note.pitch


def _build_prolongation_spans(scored: List[ScoredNote], spans: List[ChordSpan]) -> List[List[int]]:
    groups: List[List[int]] = []
    cur: List[int] = []
    cur_chord = None
    for i, s in enumerate(scored):
        ch = chord_at(spans, s.beat)
        key = (ch.root, ch.quality) if ch is not None else None
        if cur and key != cur_chord:
            groups.append(cur)
            cur = []
        cur.append(i)
        cur_chord = key
    if cur:
        groups.append(cur)
    return groups


def _collapse_iteration(scored: List[ScoredNote], spans: List[ChordSpan],
                         tonic_pc: int, mode: str) -> Tuple[List[ScoredNote], List[Note], bool]:
    """Segundo nivel de reduccion en adelante: agrupa notas consecutivas que
    caen sobre el mismo acorde (prolongaciones) y las funde en una unica
    nota representativa (la de mayor peso estructural del grupo), salvo que
    el grupo contenga una resolucion de sensible protegida."""
    groups = _build_prolongation_spans(scored, spans)
    protected = set()
    for i in range(1, len(scored)):
        if _is_leading_tone_resolution(scored[i - 1], scored[i], tonic_pc, mode):
            protected.add(i - 1)
            protected.add(i)

    new_scored: List[ScoredNote] = []
    removed: List[Note] = []
    changed = False
    for grp in groups:
        if len(grp) <= 1:
            new_scored.append(scored[grp[0]])
            continue
        if any(idx in protected for idx in grp):
            for idx in grp:
                new_scored.append(scored[idx])
            continue
        head = max(grp, key=lambda idx: scored[idx].weight)
        span_start = min(scored[idx].note.start for idx in grp)
        span_end = max(scored[idx].note.end for idx in grp)
        head_note = Note(pitch=scored[head].note.pitch, start=span_start, end=span_end,
                          vel=scored[head].note.vel)
        new_scored.append(ScoredNote(note=head_note, function=scored[head].function,
                                     weight=scored[head].weight, beat=scored[head].beat))
        for idx in grp:
            if idx != head:
                removed.append(scored[idx].note)
        changed = True

    return new_scored, removed, changed


@dataclass
class FloorResult:
    floor_index: int              # indice del nivel usado como suelo
    n_levels: int                 # niveles totales calculados hasta convergencia
    mel_keys: Set[Tuple[int, int]]   # (start_tick, pitch) protegidos, melodia
    bass_keys: Set[Tuple[int, int]]  # (start_tick, pitch) protegidos, bajo
    reached_ursatz: bool


def compute_structural_floor(all_notes: List[Note], tc: TimeContext, spans: List[ChordSpan],
                              tonic_pc: int, mode: str, num: int, subdiv: int,
                              W: np.ndarray, weights_cfg: Dict[str, float],
                              floor_level: str, threshold: float = 0.35,
                              max_levels: int = 8) -> Tuple[FloorResult, List[ScoredNote], List[ScoredNote]]:
    """Calcula, para melodia y bajo (skyline), la secuencia de niveles de
    reduccion schenkeriana (cada nivel parte del anterior, hasta converger o
    alcanzar max_levels) y devuelve el conjunto de notas (identificadas por
    start_tick+pitch) que sobreviven en el nivel pedido por --floor-level:
    esas notas quedan protegidas de eliminacion para siempre en el greedy
    de la seccion [9]."""
    melody_notes, bass_notes = build_skyline(all_notes)
    scored_mel0 = _score_voice(melody_notes, tc, spans, num, subdiv, W, weights_cfg)
    scored_bass0 = _score_voice(bass_notes, tc, spans, num, subdiv, W, weights_cfg)

    def _levels_for(scored0: List[ScoredNote]) -> List[List[ScoredNote]]:
        levels = [scored0]
        lvl1, _ = _reduce_level1(scored0, threshold)
        levels.append(lvl1)
        cur = lvl1
        n_iter = 1
        while n_iter < max_levels:
            new_cur, _, changed = _collapse_iteration(cur, spans, tonic_pc, mode)
            if not changed:
                break
            cur = new_cur
            levels.append(cur)
            n_iter += 1
        return levels

    mel_levels = _levels_for(scored_mel0)
    bass_levels = _levels_for(scored_bass0)
    n_levels = max(len(mel_levels), len(bass_levels))

    if floor_level == "ursatz":
        floor_idx = n_levels - 1
        reached_ursatz = True
    else:
        floor_idx = max(0, min(int(floor_level), n_levels - 1))
        reached_ursatz = (floor_idx == n_levels - 1)

    mel_floor = mel_levels[min(floor_idx, len(mel_levels) - 1)]
    bass_floor = bass_levels[min(floor_idx, len(bass_levels) - 1)]

    # `beat` se preserva sin recalcular a traves de _reduce_level1 y
    # _collapse_iteration (ver esos ports), asi que cada ScoredNote del nivel
    # suelo se corresponde exactamente con UNA nota original del skyline
    # (mismo pitch, mismo beat de ataque original) — de ahi que podamos
    # recuperar su (start_tick, pitch) real buscandola en scored_mel0/bass0
    # por (pitch, beat), en vez de usar el start/end ya fusionado del nivel.
    def _orig_keys(level_scored: List[ScoredNote], scored0: List[ScoredNote]) -> Set[Tuple[int, int]]:
        by_beat_pitch = {(round(s.beat, 6), s.note.pitch): s.note.start for s in scored0}
        keys = set()
        for s in level_scored:
            k = (round(s.beat, 6), s.note.pitch)
            if k in by_beat_pitch:
                keys.add((by_beat_pitch[k], s.note.pitch))
        return keys

    mel_keys = _orig_keys(mel_floor, scored_mel0)
    bass_keys = _orig_keys(bass_floor, scored_bass0)

    return (FloorResult(floor_idx, n_levels, mel_keys, bass_keys, reached_ursatz),
            scored_mel0, scored_bass0)


# ══════════════════════════════════════════════════════════════════════════════
#  [7] DIFICULTAD PIANISTICA — separacion de manos e independencia ritmica
#      entre ambas, usadas por la formula de dificultad de 5 factores
# ══════════════════════════════════════════════════════════════════════════════

def separate_hands(mid: MidiData, split: int = 60) -> Tuple[List[Note], List[Note]]:
    """Separa las notas en mano derecha (rh) e izquierda (lh). Si el MIDI
    tiene 2 o mas pistas con notas, usa la pista de pitch medio mas agudo
    como mano derecha y el resto como mano izquierda; si no, separa por
    pitch usando `split` como frontera (por defecto 60 = C4)."""
    note_tracks = [(i, extract_notes(t)) for i, t in enumerate(mid.tracks)]
    note_tracks = [(i, ns) for i, ns in note_tracks if ns]
    if len(note_tracks) >= 2:
        avg = [(i, sum(n.pitch for n in ns) / len(ns), ns) for i, ns in note_tracks]
        avg.sort(key=lambda x: -x[1])
        rh = list(avg[0][2])
        lh = [n for _, _, ns in avg[1:] for n in ns]
        return rh, lh
    all_notes = [n for _, ns in note_tracks for n in ns]
    rh = [n for n in all_notes if n.pitch >= split]
    lh = [n for n in all_notes if n.pitch < split]
    return rh, lh


def _chords_at_onsets(notes: List[Note]) -> List[List[Note]]:
    by_start: Dict[int, List[Note]] = {}
    for n in notes:
        by_start.setdefault(n.start, []).append(n)
    return [by_start[s] for s in sorted(by_start)]


def _independence(rh: List[Note], lh: List[Note], tc: TimeContext) -> float:
    """Mide cuanto se mueven las dos manos de forma independiente entre si
    (proporcion de casillas ritmicas donde una mano tiene onset y la otra
    no), en una rejilla de semicorchea."""
    if not rh or not lh:
        return 0.0
    grid = max(1, tc.tpb // 4)
    sr = {n.start // grid for n in rh}
    sl = {n.start // grid for n in lh}
    if not sr or not sl:
        return 0.0
    inter = len(sr & sl)
    union = len(sr | sl)
    return round(1.0 - inter / union, 3) if union else 0.0


def _peak_nps(ctx_notes: List[Note], tc: TimeContext) -> float:
    if not ctx_notes:
        return 0.0
    starts = sorted(tc.sec(n.start) for n in ctx_notes)
    peak, j = 0, 0
    for i in range(len(starts)):
        while starts[i] - starts[j] > 2.0:
            j += 1
        peak = max(peak, i - j + 1)
    return peak / 2.0


def _span_poly_leaps(bar_notes: List[Note]) -> Tuple[int, int, int]:
    chords = _chords_at_onsets(bar_notes)
    spans = [max(c, key=lambda n: n.pitch).pitch - min(c, key=lambda n: n.pitch).pitch
             for c in chords if len(c) > 1]
    max_span = max(spans) if spans else 0
    max_poly = max((len(c) for c in chords), default=0)
    top = [max(c, key=lambda n: n.pitch).pitch for c in chords]
    leaps = sum(1 for a, b in zip(top[:-1], top[1:]) if abs(b - a) > 9)
    return int(max_span), int(max_poly), int(leaps)


_BLACK_PCS = {1, 3, 6, 8, 10}


def _black_key_load(notes: List[Note]) -> float:
    """Fraccion (ponderada por duracion) de notas en tecla negra. Un 50%+
    de teclas negras (p.ej. Fa menor) es objetivamente mas dificil para un
    estudiante que la misma pieza en La menor; la formula original de 5
    factores era ciega a esto."""
    tot = sum(max(1, n.end - n.start) for n in notes)
    if tot <= 0:
        return 0.0
    blk = sum(max(1, n.end - n.start) for n in notes if n.pitch % 12 in _BLACK_PCS)
    return blk / tot


def _irregularity(notes: List[Note], min_iois: int = 6) -> float:
    """Irregularidad ritmica de una mano: 1 - fraccion de IOIs (intervalos
    entre onsets consecutivos) cubierta por los DOS valores de IOI mas
    frecuentes. Un acompañamiento en patron regular (vals, Alberti) puntua
    ~0.1; una textura de duraciones erraticas puntua alto. Es el factor que
    hace visible al optimizador la ganancia real de regularizar la textura
    (la version manual de referencia era mas facil precisamente por esto,
    no por tener menos notas)."""
    onsets = sorted({n.start for n in notes})
    if len(onsets) < min_iois + 1:
        return 0.0
    iois = defaultdict(int)
    for a, b in zip(onsets[:-1], onsets[1:]):
        iois[b - a] += 1
    tot = sum(iois.values())
    top2 = sum(sorted(iois.values(), reverse=True)[:2])
    return 1.0 - top2 / tot


# Pesos de la formula de dificultad de 7 factores (v4.0). Los 5 originales
# se reescalan para hacer sitio a 'negras' e 'irregularidad'.
GRADE_WEIGHTS = {"velocidad": 0.25, "extension": 0.15, "polifonia": 0.17,
                 "saltos": 0.11, "independencia": 0.12,
                 "negras": 0.08, "irregularidad": 0.12}


def bar_factors(rh_bar: List[Note], lh_bar: List[Note],
                 rh_ctx: List[Note], lh_ctx: List[Note],
                 tc: TimeContext) -> Tuple[int, Dict[str, float], float]:
    """Aplica la misma formula de dificultad de 5 factores que
    whole_piece_grade(), pero evaluada compas a compas y con normalizacion
    ABSOLUTA contra constantes fijas (no relativa al maximo de la propia
    pieza). Esto es lo que permite comparar el resultado directamente contra
    --target-grade sin que el umbral se desplace con cada eliminacion que
    hace el greedy."""
    peak = max(_peak_nps(rh_ctx, tc), _peak_nps(lh_ctx, tc))
    rh_span, rh_poly, rh_leaps = _span_poly_leaps(rh_bar)
    lh_span, lh_poly, lh_leaps = _span_poly_leaps(lh_bar)
    indep = _independence(rh_bar, lh_bar, tc)

    speed = float(np.clip(peak / 12.0, 0, 1))
    extension = float(np.clip(max(rh_span, lh_span) / 14.0, 0, 1))
    poly = float(np.clip((max(rh_poly, lh_poly) - 1) / 4.0, 0, 1))
    leaps_f = float(np.clip((rh_leaps + lh_leaps) / 2.0, 0, 1))
    independence = float(np.clip(indep / 0.7, 0, 1))

    negras = float(np.clip(_black_key_load(rh_bar + lh_bar) / 0.5, 0, 1))
    irr = 0.5 * _irregularity(rh_ctx) + 0.5 * _irregularity(lh_ctx)
    irregularidad = float(np.clip(irr / 0.6, 0, 1))

    factors = {"velocidad": speed, "extension": extension, "polifonia": poly,
               "saltos": leaps_f, "independencia": independence,
               "negras": negras, "irregularidad": irregularidad}
    diff = sum(factors[k] * GRADE_WEIGHTS[k] for k in factors)
    grade = int(np.clip(round(diff * 7), 0, 7)) + 1
    return grade, factors, diff


def whole_piece_grade(rh: List[Note], lh: List[Note], tc: TimeContext) -> Tuple[int, float]:
    """Grado global de toda la pieza (para el informe, antes/despues).
    NO reutiliza bar_factors: esa funcion normaliza 'saltos' como cuenta
    ABSOLUTA por compas, lo cual es correcto para UN compas pero saturaria a
    1.0 si se aplicara a la pieza entera sin dividir por el numero de
    compases, asi que aqui se recalcula el factor con esa division."""
    all_notes = rh + lh
    if not all_notes:
        return 1, 0.0
    last = max(n.end for n in all_notes)
    n_bars = max(1, tc.bar(last - 1))

    def hand_metrics(notes):
        if not notes:
            return dict(peak_nps=0.0, max_span=0, max_poly=0, leaps=0)
        starts = sorted(tc.sec(n.start) for n in notes)
        peak, j = 0, 0
        for i in range(len(starts)):
            while starts[i] - starts[j] > 2.0:
                j += 1
            peak = max(peak, i - j + 1)
        chords = _chords_at_onsets(notes)
        spans = [max(c, key=lambda n: n.pitch).pitch - min(c, key=lambda n: n.pitch).pitch
                 for c in chords if len(c) > 1]
        max_span = max(spans) if spans else 0
        max_poly = max((len(c) for c in chords), default=0)
        top = [max(c, key=lambda n: n.pitch).pitch for c in chords]
        leaps = sum(1 for a, b in zip(top[:-1], top[1:]) if abs(b - a) > 9)
        return dict(peak_nps=peak / 2.0, max_span=max_span, max_poly=max_poly, leaps=leaps)

    m_rh, m_lh = hand_metrics(rh), hand_metrics(lh)
    speed = float(np.clip(max(m_rh["peak_nps"], m_lh["peak_nps"]) / 12.0, 0, 1))
    extension = float(np.clip(max(m_rh["max_span"], m_lh["max_span"]) / 14.0, 0, 1))
    poly = float(np.clip((max(m_rh["max_poly"], m_lh["max_poly"]) - 1) / 4.0, 0, 1))
    leaps = float(np.clip((m_rh["leaps"] + m_lh["leaps"]) / max(1, n_bars) / 2.0, 0, 1))
    indep = _independence(rh, lh, tc)
    independence = float(np.clip(indep / 0.7, 0, 1))

    negras = float(np.clip(_black_key_load(all_notes) / 0.5, 0, 1))
    irr = 0.5 * _irregularity(rh) + 0.5 * _irregularity(lh)
    irregularidad = float(np.clip(irr / 0.6, 0, 1))

    factors = {"velocidad": speed, "extension": extension, "polifonia": poly,
               "saltos": leaps, "independencia": independence,
               "negras": negras, "irregularidad": irregularidad}
    diff = sum(factors[k] * GRADE_WEIGHTS[k] for k in factors)
    grade = int(np.clip(round(diff * 7), 0, 7)) + 1
    return grade, diff


# ══════════════════════════════════════════════════════════════════════════════
#  [8] REGISTROS DE NOTA PARA LA TEXTURA COMPLETA — extiende la clasificacion
#      de funcion tonal a toda la pieza, no solo a las voces del skyline
#      (las voces internas se clasifican con la regla simple de pertenencia
#      al acorde vigente, sin el analisis completo CT/PT/NT/...)
# ══════════════════════════════════════════════════════════════════════════════

@dataclass(eq=False)
class NoteRec:
    note: Note
    hand: str                 # "rh" | "lh"
    bar: int
    voice_role: str            # "mel" | "bass" | "inner"
    function: NoteFunction
    weight: float
    floor_protected: bool
    is_octave_dup: bool
    candidate: bool
    orig_id: int = -1          # identidad estable de la nota original de la
                                # superficie (indice en all_notes), preservada
                                # a traves de copias y de la extension de
                                # huecos (que si muta note.start/note.end) —
                                # permite verificar que un grado mas exigente
                                # es subconjunto de uno menos exigente sin que
                                # la comparacion se rompa por ticks distintos
                                # entre niveles


def build_note_records(all_notes: List[Note], rh_notes: List[Note], lh_notes: List[Note],
                        scored_mel0: List[ScoredNote], scored_bass0: List[ScoredNote],
                        spans: List[ChordSpan], tc: TimeContext, num: int, subdiv: int,
                        W: np.ndarray, weights_cfg: Dict[str, float],
                        floor: FloorResult) -> List[NoteRec]:
    mel_by_key = {(s.note.start, s.note.pitch): s for s in scored_mel0}
    bass_by_key = {(s.note.start, s.note.pitch): s for s in scored_bass0}

    rh_set = {(n.start, n.pitch, n.end) for n in rh_notes}

    # duplicacion de octava: mismo pitch-class, mismo onset, en mas de una
    # nota simultanea distinta (comprobacion simple de pitch-class
    # coincidente en el mismo onset entre voces)
    by_onset: Dict[int, List[Note]] = {}
    for n in all_notes:
        by_onset.setdefault(n.start, []).append(n)
    dup_ids: Set[int] = set()
    for onset, group in by_onset.items():
        if len(group) < 2:
            continue
        pcs_seen: Dict[int, List[int]] = {}
        for n in group:
            pcs_seen.setdefault(n.pitch % 12, []).append(id(n))
        for pc, ids in pcs_seen.items():
            if len(ids) > 1:
                dup_ids.update(ids)

    records: List[NoteRec] = []
    for orig_id, n in enumerate(all_notes):
        hand = "rh" if (n.start, n.pitch, n.end) in rh_set else "lh"
        bar = tc.bar(n.start)
        key = (n.start, n.pitch)
        is_dup = id(n) in dup_ids

        role = "inner"
        function: NoteFunction
        weight: float
        floor_protected = False

        s_mel = mel_by_key.get(key)
        s_bass = bass_by_key.get(key)
        if s_mel is not None or s_bass is not None:
            # nota presente en el skyline de melodia y/o bajo: hereda
            # funcion/peso ya calculados por classify_note sobre esa voz.
            # si aparece en ambas (posible en pasajes monofonicos, donde
            # melodia y bajo coinciden), se protege si es CT en cualquiera.
            s = s_mel if s_mel is not None else s_bass
            role = "mel" if s_mel is not None else "bass"
            function = s.function
            weight = s.weight
            in_mel_floor = key in floor.mel_keys
            in_bass_floor = key in floor.bass_keys
            floor_protected = in_mel_floor or in_bass_floor
        else:
            beat = n.start_beat(tc)
            chord_now = chord_at(spans, beat)
            mweight = note_metric_weight(n, tc, num, subdiv, W)
            pc = n.pitch % 12
            if pc in chord_tone_pcs(chord_now):
                function = "CT"
            else:
                function = "UNCLASSIFIED"
            weight = structural_weight(function, mweight, n.duration_beats(tc), weights_cfg)

        # filtro de candidatos a eliminar por el greedy:
        #   - nunca candidatas: notas protegidas por el suelo estructural.
        #   - nunca candidatas: CT de la voz melodica/del bajo (regla dura
        #     adicional, incluso por encima del suelo).
        #   - candidatas: PT/NT/APP/SUS/ANT/ESC, UNCLASSIFIED, o
        #     duplicaciones de octava (incluso si son CT, salvo que ademas
        #     sean CT de la voz melodica/bajo, cubierto por la regla previa).
        if floor_protected:
            candidate = False
        elif role in ("mel", "bass") and function == "CT":
            candidate = False
        elif is_dup:
            candidate = True
        elif function in ("PT", "NT", "APP", "SUS", "ANT", "ESC", "UNCLASSIFIED"):
            candidate = True
        else:  # CT interno, no duplicado: no es candidata a eliminacion
            candidate = False

        records.append(NoteRec(note=n, hand=hand, bar=bar, voice_role=role,
                                function=function, weight=weight,
                                floor_protected=floor_protected,
                                is_octave_dup=is_dup, candidate=candidate,
                                orig_id=orig_id))
    return records


# ══════════════════════════════════════════════════════════════════════════════
#  [8b] ADELGAZADO DE VOICINGS (--max-voices-per-chord)
#
#  La regla de candidatos de la seccion [8] protege TODO tono del acorde (CT)
#  que no sea duplicacion exacta de pitch-class, incluso dentro de un mismo
#  bloque de acorde de una sola mano. Eso deja intocables los factores de
#  "extension" (span de la mano) y "polifonia" del grado de dificultad, que
#  son precisamente los que dominan en piezas con acordes en bloque densos:
#  en esas piezas el greedy por si solo puede quedarse muy por encima del
#  target_grade pedido, porque casi toda la dificultad viene de la anchura y
#  densidad de los bloques de acordes, no de ornamentacion rapida.
#
#  --max-voices-per-chord N activa, como paso PREVIO al greedy de dificultad
#  y de forma UNIFORME para todos los --target-grade pedidos (es una
#  restriccion fija, no ligada a un grado objetivo concreto), un adelgazado
#  de cada bloque simultaneo de notas DENTRO DE UNA MISMA MANO a maximo N
#  voces, eliminando primero las menos esenciales para la identidad del
#  acorde:
#    1º duplicaciones de pitch-class dentro del propio bloque
#    2º la quinta (el tono mas prescindible en voicings reales de piano)
#    3º extensiones/tonos no pertenecientes al acorde
#    4º la sexta/novena si esta presente como color añadido
#    5º la tercera
#    6º la septima
#    7º la fundamental (jamas se elimina si hay alternativa)
#  El extremo agudo y grave de cada bloque (el contorno de esa mano) y toda
#  nota protegida por el suelo estructural NUNCA se tocan aqui, sea cual sea
#  N.
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class VoicingRemoval:
    bar: int
    hand: str
    pitch: int
    beat: float
    reason: str        # "duplicacion_pc" | "quinta" | "extension" | "sexta_novena" | "tercera" | "septima"


def _voicing_priority_score(pitch: int, chord: Optional[ChordSpan], pcs_in_group: List[int]) -> Tuple[int, str]:
    """Puntuacion de removibilidad: MENOR = se elimina antes. Devuelve
    tambien la razon (para el informe)."""
    pc = pitch % 12
    if pcs_in_group.count(pc) > 1:
        return 0, "duplicacion_pc"
    if chord is None or chord.root is None:
        return 2, "extension"
    rel = (pc - chord.root) % 12
    if rel == 7:
        return 1, "quinta"
    if rel == 9:
        return 3, "sexta_novena"
    if rel in (3, 4):
        return 4, "tercera"
    if rel in (10, 11):
        return 5, "septima"
    if rel == 0:
        return 6, "fundamental"
    return 2, "extension"


def apply_voicing_cap(records: List[NoteRec], tc: TimeContext, spans: List[ChordSpan],
                       max_voices: int) -> Tuple[List[NoteRec], List[VoicingRemoval]]:
    """Adelgaza cada bloque simultaneo (misma mano, mismo onset) a maximo
    `max_voices` notas, usando el orden de prioridad de eliminacion descrito
    en la cabecera de esta seccion (con excepcion de los extremos del bloque
    y de las notas protegidas por el suelo estructural)."""
    by_group: Dict[Tuple[str, int], List[NoteRec]] = {}
    for r in records:
        by_group.setdefault((r.hand, r.note.start), []).append(r)

    removed_ids: Set[int] = set()
    log: List[VoicingRemoval] = []
    for (hand, onset), group in by_group.items():
        if len(group) <= max_voices:
            continue
        group_sorted = sorted(group, key=lambda r: r.note.pitch)
        protected_ids = {id(group_sorted[0]), id(group_sorted[-1])}
        pool = [r for r in group if id(r) not in protected_ids and not r.floor_protected]
        n_to_remove = min(len(group) - max_voices, len(pool))
        if n_to_remove <= 0:
            continue
        pcs_in_group = [r.note.pitch % 12 for r in group]
        beat0 = group[0].note.start_beat(tc)
        chord = chord_at(spans, beat0)
        ranked = sorted(pool, key=lambda r: _voicing_priority_score(r.note.pitch, chord, pcs_in_group)[0])
        for r in ranked[:n_to_remove]:
            _, reason = _voicing_priority_score(r.note.pitch, chord, pcs_in_group)
            removed_ids.add(id(r))
            log.append(VoicingRemoval(bar=r.bar, hand=hand, pitch=r.note.pitch,
                                       beat=round(beat0, 3), reason=reason))

    kept = [r for r in records if id(r) not in removed_ids]
    return kept, log


# ══════════════════════════════════════════════════════════════════════════════
#  [9] ALGORITMO GREEDY — elimina notas candidatas compas a compas, por orden
#      de menor peso estructural, hasta alcanzar el target_grade pedido
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class RemovalLogEntry:
    bar: int
    target_grade: int
    pitch: int
    beat: float
    function: str
    weight: float
    delta_difficulty: float


def _copy_bar_state(active: List["NoteRec"], bar_t0: int, bar_t1: int) -> List["NoteRec"]:
    """Copia profunda (de la nota, no de listas globales) del estado activo
    de un compas en el instante en que se llama. Necesario porque el mismo
    objeto Note puede seguir mutando despues (extension de huecos en
    eliminaciones posteriores hacia targets mas agresivos): sin copiar, el
    snapshot de un target mas laxo quedaria corrompido por cambios hechos
    para alcanzar un target mas estricto en el mismo compas."""
    out = []
    for r in active:
        if bar_t0 <= r.note.start < bar_t1:
            n = r.note
            new_note = Note(pitch=n.pitch, start=n.start, end=n.end, vel=n.vel, channel=n.channel)
            out.append(NoteRec(note=new_note, hand=r.hand, bar=r.bar, voice_role=r.voice_role,
                                function=r.function, weight=r.weight,
                                floor_protected=r.floor_protected, is_octave_dup=r.is_octave_dup,
                                candidate=r.candidate, orig_id=r.orig_id))
    return out


@dataclass
class BarOutcome:
    bar: int
    grade_before: int
    grade_after: Dict[int, int]          # target_grade -> grado real alcanzado
    unreachable: Set[int]                # targets que no se pudieron alcanzar
    floor_notes_in_bar: int = 0          # cuantas notas de este compas estan protegidas por el suelo


def _extend_neighbor_on_removal(active: List[NoteRec], removed: NoteRec, bar_t0: int, bar_t1: int):
    """Aplica el relleno de hueco SOLO a notas de voz skyline (melodia/bajo),
    y solo dentro del propio compas (los compases se tratan de forma
    independiente en el greedy). Sigue la misma logica de extension que la
    reduccion schenkeriana del suelo estructural: APP/SUS tiran hacia atras
    (el siguiente absorbe), el resto empuja hacia delante (el anterior
    absorbe)."""
    if removed.voice_role not in ("mel", "bass"):
        return
    same_role = [r for r in active if r.voice_role == removed.voice_role
                 and r.hand == removed.hand and r is not removed
                 and bar_t0 <= r.note.start < bar_t1]
    if not same_role:
        return
    same_role.sort(key=lambda r: r.note.start)
    prevs = [r for r in same_role if r.note.start < removed.note.start]
    nexts = [r for r in same_role if r.note.start > removed.note.start]
    pulls_backward = removed.function in ("APP", "SUS")
    if pulls_backward and nexts:
        nxt = nexts[0]
        nxt.note.start = min(nxt.note.start, removed.note.start)
        return
    if prevs:
        prv = prevs[-1]
        prv.note.end = max(prv.note.end, removed.note.end)
        return
    if nexts:
        nxt = nexts[0]
        nxt.note.start = min(nxt.note.start, removed.note.start)


def reduce_graded(midi_path: str, target_grades: List[int], floor_level: str = "ursatz",
                   split: int = 60, weights_config: Optional[str] = None,
                   threshold: float = 0.35, key: Optional[str] = None,
                   window_beats: Optional[float] = None,
                   max_voices_per_chord: Optional[int] = None,
                   pre_simplify: bool = True,
                   climax_bars: Optional[Set[int]] = None,
                   auto_meter: bool = True,
                   auto_transpose: bool = False,
                   protect_melody: bool = True) -> dict:
    """API publica. Ejecuta el pipeline completo y devuelve un dict con,
    por cada target_grade pedido, la lista de NoteRec activas (la version
    simplificada) y el informe de decisiones por compas.

    max_voices_per_chord: si se especifica, aplica primero el adelgazado de
    voicings de la seccion [8b] de forma uniforme para todos los
    target_grades pedidos, y luego corre el algoritmo greedy de la seccion
    [9] sobre la textura ya adelgazada."""
    mid = read_midi(midi_path)
    all_notes = sorted((n for trk in mid.tracks for n in extract_notes(trk)),
                       key=lambda n: (n.start, n.pitch))
    if not all_notes:
        raise ValueError("el MIDI no contiene notas")

    # [ARREGLO] correccion de metro: el motor entero razona 'por compas',
    # asi que hay que hacerlo ANTES de crear TimeContext y de todo analisis.
    meter_fix = detect_and_fix_meter(mid, all_notes) if auto_meter else None

    # [ARREGLO] transposicion a tonalidad comoda: antes del analisis
    # armonico, para que acordes, suelo y clasificacion vivan ya en la
    # tonalidad final (y el MIDI exportado salga transportado).
    bk_before = _black_key_load(all_notes)
    transpose_shift = choose_transposition(all_notes) if auto_transpose else 0
    if transpose_shift:
        _transpose_events(mid, transpose_shift)
        all_notes = sorted((n for trk in mid.tracks for n in extract_notes(trk)),
                           key=lambda n: (n.start, n.pitch))
    bk_after = _black_key_load(all_notes)

    tc = TimeContext(mid)
    tonic_pc, mode, spans = analyze_harmony_local(all_notes, tc, key=key, window_beats=window_beats)
    rh_notes, lh_notes = separate_hands(mid, split)

    weights_cfg = dict(DEFAULT_WEIGHTS)
    if weights_config:
        weights_cfg.update({k: float(v) for k, v in
                            json.loads(Path(weights_config).read_text(encoding="utf-8")).items()})

    num = mid.timesig_map[0][1]
    subdiv = 4
    W = metric_weights(num, subdiv)

    floor, scored_mel0, scored_bass0 = compute_structural_floor(
        all_notes, tc, spans, tonic_pc, mode, num, subdiv, W, weights_cfg,
        floor_level=floor_level, threshold=threshold)

    records = build_note_records(all_notes, rh_notes, lh_notes, scored_mel0, scored_bass0,
                                  spans, tc, num, subdiv, W, weights_cfg, floor)

    voicing_log: List[VoicingRemoval] = []
    if max_voices_per_chord is not None and max_voices_per_chord > 0:
        records, voicing_log = apply_voicing_cap(records, tc, spans, max_voices_per_chord)

    # [CLIMAX opcion A] si se pide proteger un clímax como excepcion, se
    # marca floor_protected ANTES de nada mas (pre-pasada armonica/melodica
    # incluida y greedy incluido) para que quede identico al original.
    n_climax_protected = 0
    if climax_bars:
        n_climax_protected = mark_climax_protected(records, climax_bars)

    # pre-pasada [ARMONICA]/[MELODICA]: sustituciones que no cambian el
    # numero de notas, uniformes para todos los target_grades, SIEMPRE antes
    # del greedy (para que este ya opere sobre una superficie mas simple).
    pre_simplify_stats = {"armonia_sustituida": 0, "bajo_clarificado": 0, "adornos_resueltos": 0}
    if pre_simplify:
        pre_simplify_stats["armonia_sustituida"] = simplify_harmony(records, spans, tc)
        pre_simplify_stats["bajo_clarificado"] = clarify_bass(records, spans, tc)
        records, n_orn = resolve_ornaments(records, tc)
        pre_simplify_stats["adornos_resueltos"] = n_orn

    # [ARREGLO] la melodia es intocable: se marca DESPUES de la pre-pasada
    # (para que resolve_ornaments aun pueda fundir adornos, la unica
    # simplificacion melodica legitima) y ANTES del greedy/rejilla, que asi
    # jamas podran eliminarla ni recuantizarla — la referencia manual
    # conservaba el 76% de la melodia en posicion exacta; la rejilla del
    # motor v3 a grado 4 solo conservaba el 24%.
    n_melody_protected = 0
    if protect_melody:
        for r in records:
            if r.voice_role == "mel":
                r.floor_protected = True
                r.candidate = False
                n_melody_protected += 1

    last_tick = max(n.end for n in all_notes)
    n_bars = max(1, tc.bar(last_tick - 1))

    targets_sorted = sorted(set(target_grades), reverse=True)
    strictest = targets_sorted[-1]

    # estado activo global (todas las notas presentes en la version actual,
    # se va reduciendo compas a compas)
    active: List[NoteRec] = list(records)

    level_snapshots: Dict[int, List[NoteRec]] = {}
    removal_log: List[RemovalLogEntry] = []
    bar_outcomes: List[BarOutcome] = []

    for bar in range(1, n_bars + 1):
        bar_t0, bar_t1 = tc.bar_range_ticks(bar)
        bar_active = [r for r in active if bar_t0 <= r.note.start < bar_t1]
        rh_bar = [r.note for r in bar_active if r.hand == "rh"]
        lh_bar = [r.note for r in bar_active if r.hand == "lh"]
        bsec0 = tc.sec(bar_t0) - 2.0
        bsec1 = tc.sec(bar_t1) + 2.0
        rh_ctx = [r.note for r in active if r.hand == "rh" and bsec0 <= tc.sec(r.note.start) <= bsec1]
        lh_ctx = [r.note for r in active if r.hand == "lh" and bsec0 <= tc.sec(r.note.start) <= bsec1]
        grade_before, _, _ = bar_factors(rh_bar, lh_bar, rh_ctx, lh_ctx, tc)

        grade_after: Dict[int, int] = {}
        unreachable: Set[int] = set()

        candidates = [r for r in bar_active if r.candidate]
        cur_grade = grade_before
        next_target_idx = 0

        def _recompute_bar_grade():
            nonlocal rh_bar, lh_bar, rh_ctx, lh_ctx
            bar_active_now = [r for r in active if bar_t0 <= r.note.start < bar_t1]
            rh_bar = [r.note for r in bar_active_now if r.hand == "rh"]
            lh_bar = [r.note for r in bar_active_now if r.hand == "lh"]
            rh_ctx2 = [r.note for r in active if r.hand == "rh" and bsec0 <= tc.sec(r.note.start) <= bsec1]
            lh_ctx2 = [r.note for r in active if r.hand == "lh" and bsec0 <= tc.sec(r.note.start) <= bsec1]
            g, _, _ = bar_factors(rh_bar, lh_bar, rh_ctx2, lh_ctx2, tc)
            return g

        bar_snapshots: Dict[int, List[NoteRec]] = {}

        # snapshot inicial (copiado, ver _copy_bar_state) si ya cumple el
        # target mas laxo pedido, antes de que empiece ninguna eliminacion
        while next_target_idx < len(targets_sorted) and cur_grade <= targets_sorted[next_target_idx]:
            t = targets_sorted[next_target_idx]
            grade_after[t] = cur_grade
            bar_snapshots[t] = _copy_bar_state(active, bar_t0, bar_t1)
            next_target_idx += 1

        remaining = list(candidates)
        while remaining and next_target_idx < len(targets_sorted):
            best = None
            best_ratio = -1e18
            best_delta = None
            for r in remaining:
                if r not in active:
                    continue
                # remocion hipotetica: quita r temporalmente, recalcula
                active.remove(r)
                g_after = _recompute_bar_grade()
                active.append(r)  # restaurar (append basta, orden no importa aqui)
                delta = cur_grade - g_after
                ratio = delta / max(r.weight, 1e-6)
                if ratio > best_ratio:
                    best_ratio = ratio
                    best = r
                    best_delta = delta
            if best is None or best_delta is None or best_delta <= 0:
                break
            active.remove(best)
            _extend_neighbor_on_removal(active, best, bar_t0, bar_t1)
            removal_log.append(RemovalLogEntry(
                bar=bar, target_grade=targets_sorted[next_target_idx], pitch=best.note.pitch,
                beat=best.note.start_beat(tc), function=best.function, weight=round(best.weight, 4),
                delta_difficulty=round(best_delta, 4)))
            remaining.remove(best)
            cur_grade = _recompute_bar_grade()
            while next_target_idx < len(targets_sorted) and cur_grade <= targets_sorted[next_target_idx]:
                t = targets_sorted[next_target_idx]
                grade_after[t] = cur_grade
                bar_snapshots[t] = _copy_bar_state(active, bar_t0, bar_t1)
                next_target_idx += 1

        # cualquier target no alcanzado: se entrega el suelo (estado actual,
        # ya no se puede reducir mas sin violar el suelo estructural o sin
        # que ninguna eliminacion siga ayudando)
        for t in targets_sorted[next_target_idx:]:
            grade_after[t] = cur_grade
            unreachable.add(t)
            bar_snapshots[t] = _copy_bar_state(active, bar_t0, bar_t1)

        for t in target_grades:
            level_snapshots.setdefault(t, [])
            level_snapshots[t].extend(bar_snapshots[t])

        n_floor_in_bar = sum(1 for r in bar_active if r.floor_protected)
        bar_outcomes.append(BarOutcome(bar=bar, grade_before=grade_before,
                                        grade_after=grade_after, unreachable=unreachable,
                                        floor_notes_in_bar=n_floor_in_bar))

    rh_final, lh_final = rh_notes, lh_notes  # solo para grado global "antes"
    grade_before_piece, _ = whole_piece_grade(rh_final, lh_final, tc)

    return {
        "mid": mid, "tc": tc, "records": records, "floor": floor,
        "n_bars": n_bars, "target_grades": target_grades,
        "level_snapshots": level_snapshots, "removal_log": removal_log,
        "bar_outcomes": bar_outcomes, "grade_before_piece": grade_before_piece,
        "tonic_pc": tonic_pc, "mode": mode, "spans": spans,
        "voicing_log": voicing_log, "max_voices_per_chord": max_voices_per_chord,
        "pre_simplify_stats": pre_simplify_stats, "n_climax_protected": n_climax_protected,
        "climax_bars": climax_bars,
        "meter_fix": meter_fix, "transpose_shift": transpose_shift,
        "black_keys_before": bk_before, "black_keys_after": bk_after,
        "n_melody_protected": n_melody_protected,
    }


def grade_bars(midi_path: str, split: int = 60) -> List[Tuple[int, int]]:
    """Utilidad publica: (bar, bar_grade) de la pieza tal cual esta, sin
    reducir nada — util para inspeccionar antes de decidir target grades."""
    mid, tc, all_notes = load_notes(midi_path)
    rh_notes, lh_notes = separate_hands(mid, split)
    last_tick = max(n.end for n in all_notes)
    n_bars = max(1, tc.bar(last_tick - 1))
    out = []
    for bar in range(1, n_bars + 1):
        bar_t0, bar_t1 = tc.bar_range_ticks(bar)
        rh_bar = [n for n in rh_notes if bar_t0 <= n.start < bar_t1]
        lh_bar = [n for n in lh_notes if bar_t0 <= n.start < bar_t1]
        bsec0, bsec1 = tc.sec(bar_t0) - 2.0, tc.sec(bar_t1) + 2.0
        rh_ctx = [n for n in rh_notes if bsec0 <= tc.sec(n.start) <= bsec1]
        lh_ctx = [n for n in lh_notes if bsec0 <= tc.sec(n.start) <= bsec1]
        g, _, _ = bar_factors(rh_bar, lh_bar, rh_ctx, lh_ctx, tc)
        out.append((bar, g))
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  [ARREGLO] TECNICAS DE ARREGLISTA (v4.0) — lo que un simplificador manual
#  hace y la resta estructural no: corregir el metro declarado, transportar a
#  una tonalidad comoda, tratar la melodia como intocable, regenerar el
#  acompañamiento como patron idiomatico regular y normalizar duraciones.
#  Derivadas de comparar la salida del motor contra una simplificacion manual
#  de referencia (wchb_0 -> wchb_2): la version manual conservaba el 88% de
#  las notas y aun asi era mucho mas facil — la facilidad venia de estas
#  operaciones, no de borrar notas.
# ══════════════════════════════════════════════════════════════════════════════

def detect_and_fix_meter(mid: MidiData, notes: List[Note],
                          candidates: Tuple[int, ...] = (2, 3, 4, 6),
                          min_ratio: float = 1.12) -> Dict:
    """Estima el metro real a partir del perfil de acentos de los onsets
    (duracion + gravedad de las notas que atacan en cada tick) y, si
    contradice con evidencia suficiente al compas declarado en el MIDI,
    corrige mid.timesig_map in place (incluida la FASE de la barra: donde
    cae el tiempo 1). Todo el motor es 'por compas' (pesos metricos, greedy,
    calificacion, rejilla), asi que operar sobre barras falsas — p.ej. un
    vals en 3/4 exportado con el 4/4 por defecto del secuenciador — degrada
    todas las decisiones. Devuelve un dict informativo."""
    tpb = mid.tpb
    declared = mid.timesig_map[0][1] if mid.timesig_map else 4
    acc: Dict[int, float] = defaultdict(float)
    for n in notes:
        w = 1.0 + min(4.0, (n.end - n.start) / tpb) + max(0.0, (60 - n.pitch) / 24.0)
        acc[n.start] += w
    total = sum(acc.values())
    info = {"declared": declared, "detected": declared, "phase": 0,
            "ratio": 1.0, "changed": False}
    if total <= 0:
        return info

    tol = tpb // 4

    def down_score(num: int, phase: int) -> float:
        barlen = num * tpb
        s = 0.0
        for t, v in acc.items():
            off = (t - phase) % barlen
            if off <= tol or off >= barlen - tol:
                s += v
        return s * num / total  # 1.0 = acentos uniformes (sin evidencia)

    best_by_num: Dict[int, Tuple[float, int]] = {}
    for num in candidates:
        best_by_num[num] = max((down_score(num, ph * tpb), ph * tpb)
                                for ph in range(num))
    # preferencia por el compas MAS CORTO que explique los acentos casi
    # igual de bien: un vals con agrupacion hipermetrica fuerte-debil
    # puntua algo mas alto en 6/4 que en 3/4, pero el compas pedagogica y
    # notacionalmente correcto es 3/4 (el 6/4 solo se elige si su evidencia
    # supera claramente a la de todos sus divisores).
    max_score = max(s for s, _ in best_by_num.values())
    det_num = min((num for num in best_by_num
                   if best_by_num[num][0] >= 0.82 * max_score),
                  default=declared)
    det_score, det_phase = best_by_num[det_num]
    dec_score = best_by_num.get(declared, (1e-9, 0))[0]
    ratio = det_score / max(dec_score, 1e-9)
    info.update(detected=det_num, phase=det_phase, ratio=round(ratio, 3))
    if det_num != declared and ratio >= min_ratio:
        barlen = det_num * tpb
        ph = det_phase % barlen
        mid.timesig_map = [(0, det_num, 4)] if ph == 0 else [(ph, det_num, 4)]
        info["changed"] = True
    return info


def choose_transposition(notes: List[Note], max_shift: int = 6,
                          per_semitone_cost: float = 0.015,
                          min_gain: float = 0.05) -> int:
    """Elige la transposicion (en semitonos, -6..+6) que minimiza la carga
    de teclas negras ponderada por duracion, con una pequeña penalizacion
    por cada semitono de desplazamiento (para preferir quedarse cerca del
    registro original) y exigiendo una ganancia clara (min_gain) antes de
    tocar nada. Cambiar Fa menor (52% de teclas negras) por La menor (6%)
    es la mayor ganancia de facilidad de un arreglo manual tipico y la
    resta de notas no puede reproducirla."""
    tot = sum(max(1, n.end - n.start) for n in notes)
    if tot <= 0:
        return 0

    def black_frac(sh: int) -> float:
        return sum(max(1, n.end - n.start) for n in notes
                   if (n.pitch + sh) % 12 in _BLACK_PCS) / tot

    lo = min(n.pitch for n in notes)
    hi = max(n.pitch for n in notes)
    base = black_frac(0)
    best_sh, best_cost = 0, base
    for sh in range(-max_shift, max_shift + 1):
        if sh == 0 or lo + sh < 21 or hi + sh > 108:
            continue
        cost = black_frac(sh) + per_semitone_cost * abs(sh)
        if cost < best_cost:
            best_cost, best_sh = cost, sh
    if best_sh != 0 and base - black_frac(best_sh) < min_gain:
        return 0
    return best_sh


def _transpose_events(mid: MidiData, shift: int):
    for trk in mid.tracks:
        for ev in trk.events:
            if ev.kind in ("note_on", "note_off"):
                ev.pitch += shift


def _nearest_octave(pc: int, center: int) -> int:
    p = pc % 12
    k = int(round((center - p) / 12.0))
    return int(min(108, max(21, p + 12 * k)))


def _closed_voicing(pcs: List[int], center: int) -> List[int]:
    """Coloca los pitch-classes de un acorde en posicion cerrada (span <=
    octava) alrededor de `center`, para que la mano izquierda no tenga que
    abrirse ni desplazarse: es la disposicion que usa cualquier arreglo
    pedagogico de patron bajo+acorde."""
    out = sorted({_nearest_octave(pc, center) for pc in pcs})
    guard = 0
    while len(out) > 1 and out[-1] - out[0] > 12 and guard < 8:
        out = sorted(set([out[0] + 12] + out[1:]))
        guard += 1
    if out:
        m = sum(out) / len(out)
        while m < center - 8:
            out = [p + 12 for p in out]
            m += 12
        while m > center + 8:
            out = [p - 12 for p in out]
            m -= 12
    return out


def _mk_arr_rec(pitch: int, start: int, end: int, tc: "TimeContext",
                 role: str, vel: int) -> "NoteRec":
    n = Note(pitch=int(min(108, max(21, pitch))), start=start,
             end=max(start + 1, end), vel=vel, channel=1)
    return NoteRec(note=n, hand="lh", bar=tc.bar(start), voice_role=role,
                   function="CT", weight=1.0, floor_protected=True,
                   is_octave_dup=False, candidate=False, orig_id=-2)


def retexture_accompaniment(records: List["NoteRec"], spans: List[ChordSpan],
                             tc: "TimeContext", tpb: int, num: int, target: int,
                             exclude_bars: Optional[Set[int]] = None
                             ) -> Tuple[List["NoteRec"], int, int]:
    """[la carencia conceptual mas grande del motor v3] Sustituye la mano
    izquierda por un patron de acompañamiento REGULAR generado desde el
    analisis armonico (ChordSpan) ya calculado: bajo (fundamental) en el
    tiempo 1 y acordes cerrados en los tiempos restantes (vals en 3/4,
    bajo-acorde en 2/4 y 4/4), con conduccion de voces suave entre compases.
    No es una resta: puede incluso AÑADIR notas — la facilidad viene de la
    regularidad del patron, la posicion cerrada y la estabilidad de la mano,
    exactamente como en una simplificacion manual. La densidad del patron
    depende del target (menos voces y menos ataques en grados bajos). Los
    compases vacios de MI en el original conservan su silencio, y los
    compases en exclude_bars (protegidos/suavizados) se dejan tal cual.
    Devuelve (records, notas_generadas, notas_sustituidas)."""
    lh = [r for r in records if r.hand == "lh"]
    others = [r for r in records if r.hand != "lh"]
    if not lh or not spans:
        return records, 0, 0
    exclude_bars = exclude_bars or set()

    med = sorted(r.note.pitch for r in lh)[len(lh) // 2]
    chord_center = int(min(62, max(50, med + 4)))
    # el bajo vive justo debajo de los acordes (una octava escasa), como en
    # cualquier patron de vals pedagogico: minimiza el vaiven de la mano
    # (el factor 'saltos') en lugar de bajar a la region del bajo original
    bass_center = max(36, chord_center - 12)
    n_chord_voices = 2 if target <= 2 else 3

    last = max(r.note.end for r in records)
    n_bars = max(1, tc.bar(last - 1))
    new_lh: List[NoteRec] = []
    kept_orig: List[NoteRec] = []
    n_replaced = 0
    prev_center = chord_center

    for bar in range(1, n_bars + 1):
        t0, t1 = tc.bar_range_ticks(bar)
        bar_lh = [r for r in lh if t0 <= r.note.start < t1]
        if bar in exclude_bars:
            kept_orig.extend(bar_lh)
            continue
        n_replaced += len(bar_lh)
        # respetar los silencios reales del original: si la MI no sonaba en
        # este compas, no inventar acompañamiento
        if not any(r.note.start < t1 and r.note.end > t0 for r in lh):
            continue
        sp0 = chord_at(spans, tc.beat(t0) + 0.01)
        if sp0 is None or sp0.root is None:
            kept_orig.extend(bar_lh)
            n_replaced -= len(bar_lh)
            continue
        nb = max(1, int(round((t1 - t0) / tpb)))

        # bajo: fundamental en el tiempo 1 (compas entero en grados bajos)
        bass_pitch = _nearest_octave(sp0.root, bass_center)
        bass_end = t1 if target <= 2 else min(t1, t0 + tpb)
        new_lh.append(_mk_arr_rec(bass_pitch, t0, bass_end, tc, "bass", 78))

        # acordes cerrados en el resto de los tiempos, segun target y metro
        if target <= 2:
            chord_beats = [1] if nb >= 2 else []
            chord_end_mode = "hold"          # un solo acorde sostenido
        elif nb >= 4 and target <= 4:
            chord_beats = [1, 3]
            chord_end_mode = "beat2"          # blancas
        else:
            chord_beats = list(range(1, nb))
            chord_end_mode = "beat"           # negras (patron de vals)

        for b in chord_beats:
            bt = t0 + b * tpb
            if bt >= t1:
                continue
            spb = chord_at(spans, tc.beat(bt) + 0.01) or sp0
            pcs = sorted(chord_tone_pcs(spb))
            if not pcs:
                continue
            voicing = _closed_voicing(pcs, prev_center)
            if len(voicing) > n_chord_voices:
                voicing = voicing[-n_chord_voices:]
            while len(voicing) > 1 and voicing[-1] - voicing[0] > 10:
                voicing = voicing[1:]  # nunca exigir mas de una septima justa
            # el acorde nunca invade el registro del bajo
            voicing = [p for p in voicing if p >= bass_pitch + 3] or voicing[-1:]
            # conduccion de voces SIN deriva: el centro sigue al acorde
            # anterior pero siempre dentro de la ventana del registro de
            # acompañamiento (sin esto, la ventana movil de _closed_voicing
            # puede acumular deriva compas a compas hasta el limite del teclado)
            prev_center = int(min(chord_center + 4, max(chord_center - 4,
                                   sum(voicing) / len(voicing))))
            if chord_end_mode == "hold":
                c_end = t1
            elif chord_end_mode == "beat2":
                c_end = min(t1, bt + 2 * tpb)
            else:
                c_end = min(t1, bt + tpb)
            for p in voicing:
                new_lh.append(_mk_arr_rec(p, bt, c_end, tc, "inner", 64))

    out = sorted(others + kept_orig + new_lh, key=lambda r: (r.note.start, r.note.pitch))
    return out, len(new_lh), n_replaced


def thin_rh_to_melody(records: List["NoteRec"], tc: "TimeContext", target: int,
                       exclude_bars: Optional[Set[int]] = None
                       ) -> Tuple[List["NoteRec"], int]:
    """Adelgaza la mano derecha al estilo de un arreglo manual: la MD lleva
    la MELODIA sola (target <= 4) o melodia + un refuerzo puntual solo en
    parte fuerte y cercano a la melodia (target 5). A partir de 6 no toca
    nada. A diferencia del voicing-cap funcional del motor, aqui la
    jerarquia es explicita: la linea melodica manda y las voces internas de
    la MD son siempre las primeras en salir."""
    if target >= 6:
        return records, 0
    exclude_bars = exclude_bars or set()
    mel_at: Dict[int, int] = {}
    for r in records:
        if r.hand == "rh" and r.voice_role == "mel":
            mel_at[r.note.start] = max(mel_at.get(r.note.start, 0), r.note.pitch)
    out: List[NoteRec] = []
    removed = 0
    for r in records:
        if r.hand != "rh" or r.voice_role == "mel" or r.bar in exclude_bars \
           or r.floor_protected:
            out.append(r)
            continue
        if target == 5:
            mp = mel_at.get(r.note.start)
            on_downbeat = tc.beat_in_bar(r.note.start, 0) < 0.26
            if on_downbeat and mp is not None and 0 < mp - r.note.pitch <= 12:
                out.append(r)
                continue
        removed += 1
    return out, removed


def normalize_melody_durations(records: List["NoteRec"], tc: "TimeContext",
                                max_legato_beats: float = 2.0) -> List["NoteRec"]:
    """Limpia los artefactos de duracion de un MIDI 'de interpretacion'
    (duraciones tipo 0.77 o 1.23 tiempos): en la MD, liga cada nota hasta el
    siguiente ataque de la mano si el hueco era pequeño, recorta solapes con
    el ataque siguiente y redondea el final a la rejilla compuesta
    (binaria+tresillos). El patron regenerado de la MI ya nace con
    duraciones limpias, asi que solo hace falta en la MD."""
    tpb = tc.tpb
    rh = sorted([r for r in records if r.hand == "rh"],
                key=lambda r: (r.note.start, -r.note.pitch))
    onsets = sorted({r.note.start for r in rh})
    for r in rh:
        i = bisect.bisect_right(onsets, r.note.start)
        nxt = onsets[i] if i < len(onsets) else None
        if nxt is not None:
            if r.note.end > nxt:
                r.note.end = nxt                     # sin solapes en la MD
            elif 0 < nxt - r.note.end <= tpb // 2 and nxt - r.note.start <= max_legato_beats * tpb:
                r.note.end = nxt                     # legato: cerrar micro-huecos
        dur = max(tpb // 4, r.note.end - r.note.start)
        snapped = _snap_composite(r.note.start + dur, max(1, tpb // 4), tpb)
        if snapped > r.note.start:
            r.note.end = snapped
    return records


# ══════════════════════════════════════════════════════════════════════════════
#  [10] EXPORTACION MIDI POR NIVEL
# ══════════════════════════════════════════════════════════════════════════════

def _conductor_track(tempo_map: List[Tuple[int, int]],
                      timesig_map: List[Tuple[int, int, int]]) -> MidiTrackData:
    """Pista de conductor con los eventos de tempo/compas reales. NECESARIA:
    write_midi() serializa unicamente los MidiEvent ya presentes en cada
    pista — los campos MidiData.tempo_map/timesig_map son solo el resultado
    de haber LEIDO un fichero, write_midi() no los vuelve a convertir en
    eventos meta. Sin esta pista, el MIDI exportado perderia el tempo
    original y caeria al default de 120bpm al releerlo, distorsionando
    cualquier analisis de dificultad basado en tiempo real (peak_nps) hecho
    sobre el fichero ya exportado."""
    trk = MidiTrackData(name="conductor")
    name_b = "conductor".encode("latin-1", "replace")
    trk.events.append(MidiEvent(abs=0, kind="meta", meta_type=0x03,
                                data=bytes([0xFF, 0x03]) + _write_vlq(len(name_b)) + name_b))
    for tick, num, den in (timesig_map or [(0, 4, 4)]):
        dd = int(round(math.log2(max(1, den))))
        trk.events.append(MidiEvent(abs=tick, kind="meta", meta_type=0x58,
                                    data=bytes([0xFF, 0x58]) + _write_vlq(4)
                                    + bytes([num, dd, 24, 8])))
    for tick, us in (tempo_map or [(0, 500000)]):
        trk.events.append(MidiEvent(abs=tick, kind="meta", meta_type=0x51,
                                    data=bytes([0xFF, 0x51]) + _write_vlq(3)
                                    + us.to_bytes(3, "big")))
    trk.events.sort(key=lambda e: e.abs)
    return trk


def export_grade_midi(records: List[NoteRec], tpb: int, out_path: str,
                       tempo_map: List[Tuple[int, int]], timesig_map: List[Tuple[int, int, int]]):
    trk_rh = MidiTrackData(name="MD (simplificada)")
    trk_lh = MidiTrackData(name="MI (simplificada)")
    for r in records:
        trk = trk_rh if r.hand == "rh" else trk_lh
        n = r.note
        trk.events.append(MidiEvent(abs=n.start, kind="note_on", channel=0 if r.hand == "rh" else 1,
                                    pitch=n.pitch, vel=n.vel))
        trk.events.append(MidiEvent(abs=n.end, kind="note_off", channel=0 if r.hand == "rh" else 1,
                                    pitch=n.pitch, vel=0))
    conductor = _conductor_track(tempo_map, timesig_map)
    mid = MidiData(fmt=1, tpb=tpb, tracks=[conductor, trk_rh, trk_lh],
                    tempo_map=list(tempo_map) or [(0, 500000)],
                    timesig_map=list(timesig_map) or [(0, 4, 4)])
    write_midi(mid, out_path)


# ══════════════════════════════════════════════════════════════════════════════
#  [REJILLA] REJILLA PROGRESIVA DE RESPALDO — cuantiza los onsets a una
#  rejilla temporal (en ticks) y recorta la polifonia a un tope de voces.
#  Se activa SOLO cuando el greedy de la seccion [ESTRUCTURAL] no alcanza el
#  target_grade pedido porque el suelo estructural lo bloquea.
# ══════════════════════════════════════════════════════════════════════════════

def _snap_composite(tick: int, grid_ticks: int, tpb: int) -> int:
    """Ajusta un tick a la rejilla COMPUESTA: el punto mas cercano entre la
    rejilla binaria pedida (grid_ticks) y la rejilla de tresillos (tpb/3).
    Sin esto, cuantizar una melodia de tresillos (IOI = tpb/3) a corcheas
    binarias destruye precisamente el ritmo caracteristico de la pieza
    (fallo observado frente a la simplificacion manual de referencia). La
    rejilla ternaria solo participa mientras la binaria siga siendo fina
    (grid_ticks < tpb): en los peldaños gruesos ya se busca simplificar el
    ritmo de verdad y ahi los tresillos si deben desaparecer."""
    q = max(0, int(round(tick / float(grid_ticks))) * grid_ticks)
    if grid_ticks < tpb:
        g3 = max(1, tpb // 3)
        q3 = max(0, int(round(tick / float(g3))) * g3)
        if abs(q3 - tick) < abs(q - tick):
            return q3
    return q


def _grid_ladder(tpb: int) -> List[Tuple[int, int]]:
    """Escala de (rejilla_en_ticks, max_voces_por_mano), de mas fina/fiel a
    mas gruesa/agresiva, con peldaños intermedios suficientes para poder
    apuntar a un target_grade concreto sin saltos bruscos de fidelidad."""
    q = tpb  # negra
    return [
        (q // 2, 3),   # corchea, hasta triada
        (q // 2, 2),   # corchea, hasta dos voces
        (q, 2),        # negra, hasta dos voces
        (q, 1),        # negra, monofonico
        (q * 2, 1),    # blanca, monofonico
        (q * 4, 1),    # redonda (compas 4/4), monofonico
    ]


@dataclass
class _Event:
    start: int
    end: int
    recs: List["NoteRec"]
    importance: float


def _cluster_events(recs: List["NoteRec"], cluster_eps_ticks: int) -> List[_Event]:
    """Agrupa notas casi-simultaneas (dentro de cluster_eps_ticks) en un
    unico evento, para poder tratarlas como una sola unidad al cuantizar."""
    recs = sorted(recs, key=lambda r: r.note.start)
    events = []
    i = 0
    while i < len(recs):
        start = recs[i].note.start
        group = [recs[i]]
        j = i + 1
        while j < len(recs) and recs[j].note.start - start < cluster_eps_ticks:
            group.append(recs[j])
            j += 1
        end = max(r.note.end for r in group)
        importance = sum(r.weight for r in group) / len(group)
        events.append(_Event(start=start, end=end, recs=group, importance=importance))
        i = j
    return events


def _quantize_hand(recs: List["NoteRec"], tc: "TimeContext", grid_ticks: int,
                    max_voices: int, keep: str) -> List["NoteRec"]:
    """Cuantiza los eventos NO protegidos por el suelo de una mano a
    `grid_ticks`, conserva el evento mas importante por casilla (segun el
    structural_weight ya calculado por el motor estructural), le recorta la
    polifonia a `max_voices` (keep='top' agudo-primero para MD, 'bottom'
    grave-primero para MI) y estira legato hasta el siguiente evento
    conservado. Las notas floor_protected pasan intactas, fuera de la
    competicion por casilla."""
    protected = [r for r in recs if r.floor_protected]
    rest = [r for r in recs if not r.floor_protected]
    if not rest:
        return recs

    cluster_eps = max(1, grid_ticks // 6)
    events = _cluster_events(rest, cluster_eps)

    buckets: Dict[int, List[_Event]] = {}
    for ev in events:
        slot = _snap_composite(ev.start, grid_ticks, tc.tpb)
        buckets.setdefault(slot, []).append(ev)

    kept_recs: List["NoteRec"] = []
    for slot in sorted(buckets):
        best = max(buckets[slot], key=lambda e: e.importance)
        pitches = sorted(set(r.note.pitch for r in best.recs))
        if len(pitches) > max_voices:
            pitches = pitches[-max_voices:] if keep == "top" else pitches[:max_voices]
        template = best.recs[0]
        new_start = slot
        for p in pitches:
            src = next((r for r in best.recs if r.note.pitch == p), template)
            new_note = Note(pitch=p, start=new_start, end=max(best.end, new_start + 1),
                             vel=src.note.vel, channel=src.note.channel)
            kept_recs.append(NoteRec(
                note=new_note, hand=src.hand, bar=tc.bar(new_start),
                voice_role="grid", function="UNCLASSIFIED", weight=best.importance,
                floor_protected=False, is_octave_dup=False, candidate=True,
                orig_id=src.orig_id))

    # estirar legato: cada evento llega hasta el siguiente onset conservado
    # en la misma mano, para no dejar huecos raros al fundir varias notas
    # en una casilla.
    all_hand = sorted(protected + kept_recs, key=lambda r: r.note.start)
    for i, r in enumerate(all_hand):
        if r.floor_protected:
            continue
        if i + 1 < len(all_hand):
            nxt_start = all_hand[i + 1].note.start
            if nxt_start > r.note.start:
                r.note.end = nxt_start
            else:
                r.note.end = max(r.note.end, r.note.start + 1)
        else:
            r.note.end = max(r.note.end, r.note.start + 1)
    return all_hand


def grid_fallback(records: List["NoteRec"], tc: "TimeContext",
                   grid_ticks: int, max_voices: int) -> List["NoteRec"]:
    rh = [r for r in records if r.hand == "rh"]
    lh = [r for r in records if r.hand == "lh"]
    rh_out = _quantize_hand(rh, tc, grid_ticks, max_voices, keep="top")
    lh_out = _quantize_hand(lh, tc, grid_ticks, max_voices, keep="bottom")
    return sorted(rh_out + lh_out, key=lambda r: r.note.start)


def apply_grid_fallback_until_target(records: List["NoteRec"], tc: "TimeContext",
                                      tpb: int, target_grade: int,
                                      exclude_bars: Optional[Set[int]] = None) -> Tuple[List["NoteRec"], int, bool, int]:
    """Aplica la escala de rejillas progresivamente (cada peldaño parte del
    resultado del anterior, nunca de las notas originales) hasta que el
    grado <= target_grade o se agote la escala. Devuelve
    (records, grado_alcanzado, objetivo_cumplido, nº_de_peldaños_usados).

    exclude_bars: si se pasa (compases protegidos/suavizados por
    --protect-bars/--soften-bars), el criterio de parada de CADA peldaño se
    mide EXCLUYENDO esos compases del calculo — sin esto, un compas
    protegido/suavizado que por si solo siga marcando un grado alto impide
    que el bucle detecte nunca el exito, y agota TODA la escala recortando
    el resto de la pieza mucho mas de lo necesario (bug real detectado al
    combinar --protect-bars/--soften-bars con targets exigentes)."""
    cur = records

    def _grade(recs):
        if exclude_bars:
            return grade_excluding_bars(recs, tc, exclude_bars)
        rh = [r.note for r in recs if r.hand == "rh"]
        lh = [r.note for r in recs if r.hand == "lh"]
        g, _ = whole_piece_grade(rh, lh, tc)
        return g

    grade = _grade(cur)
    steps = 0
    for grid_ticks, max_voices in _grid_ladder(tpb):
        if grade <= target_grade:
            break
        cur = grid_fallback(cur, tc, grid_ticks, max_voices)
        grade = _grade(cur)
        steps += 1
    return cur, grade, grade <= target_grade, steps


# ══════════════════════════════════════════════════════════════════════════════
#  [HIBRIDO] CAPA DE TRANSFORMACIONES QUE NO SE LIMITAN A ELIMINAR NOTAS
#
#  Fusion de combined_simplifier_schenker.py v2.0 (sustitucion armonica genuina,
#  hallazgo empirico sobre el punto de arranque de la rejilla) y
#  old/combined_simplifier_transformed.py v1.2 (bucle de aceptacion adaptativa,
#  align_hands, merge_repeated_notes, trim_overlaps). Ver cabecera del
#  fichero para el detalle de que se tomo de cada uno y por que.
# ══════════════════════════════════════════════════════════════════════════════

def _clone_records(records: List["NoteRec"]) -> List["NoteRec"]:
    out = []
    for r in records:
        n = Note(pitch=r.note.pitch, start=r.note.start, end=r.note.end,
                  vel=r.note.vel, channel=r.note.channel)
        out.append(NoteRec(note=n, hand=r.hand, bar=r.bar, voice_role=r.voice_role,
                            function=r.function, weight=r.weight,
                            floor_protected=r.floor_protected, is_octave_dup=r.is_octave_dup,
                            candidate=r.candidate, orig_id=r.orig_id))
    return out


def _records_grade(records: List["NoteRec"], tc: "TimeContext") -> int:
    rh = [r.note for r in records if r.hand == "rh"]
    lh = [r.note for r in records if r.hand == "lh"]
    g, _ = whole_piece_grade(rh, lh, tc)
    return g


def _sort_records(records: List["NoteRec"]) -> List["NoteRec"]:
    return sorted(records, key=lambda r: (r.note.start, r.note.pitch))


def _trim_overlaps(records: List["NoteRec"]) -> List["NoteRec"]:
    """[de v1.2] Red de seguridad tras cualquier tecnica que mueva onsets:
    recorta solapamientos obvios dentro de cada mano, sin tocar notas
    protegidas por el suelo. quantize_light/align_hands/arpeggiate_dense_chords
    la llaman siempre al terminar."""
    for hand in ("rh", "lh"):
        hs = sorted([r for r in records if r.hand == hand], key=lambda r: (r.note.start, r.note.pitch))
        for i in range(len(hs) - 1):
            cur, nxt = hs[i], hs[i + 1]
            if cur.note.end > nxt.note.start and not cur.floor_protected:
                cur.note.end = max(cur.note.start + 1, nxt.note.start)
    return records


# ── [ARMONICA] pre-pasada, corre ANTES del greedy, uniforme para todo target ─

def _nearest_chord_tone_pitch(pitch: int, chord: Optional[ChordSpan]) -> int:
    ct_pcs = sorted(chord_tone_pcs(chord))
    if not ct_pcs:
        return pitch
    pc = pitch % 12
    best_pc = min(ct_pcs, key=lambda t: min((t - pc) % 12, (pc - t) % 12))
    delta = ((best_pc - pc + 6) % 12) - 6
    return pitch + delta


def simplify_harmony(records: List["NoteRec"], spans: List[ChordSpan], tc: "TimeContext",
                      min_duration_beats: float = 0.4) -> int:
    """[de v2.0] Sustituye (nunca elimina) tonos de extension de voces
    internas por el tono de acorde mas cercano, cuando la nota dura lo
    suficiente como para no ser una figuracion de superficie."""
    count = 0
    for r in records:
        if r.floor_protected or r.voice_role != "inner" or r.function != "UNCLASSIFIED":
            continue
        if r.note.duration_beats(tc) < min_duration_beats:
            continue
        chord = chord_at(spans, r.note.start_beat(tc))
        if chord is None or chord.root is None:
            continue
        if (r.note.pitch % 12) in chord_tone_pcs(chord):
            continue
        new_pitch = _nearest_chord_tone_pitch(r.note.pitch, chord)
        if 0 <= new_pitch <= 127 and new_pitch != r.note.pitch:
            r.note.pitch = new_pitch
            r.function = "CT"
            count += 1
    return count


def clarify_bass(records: List["NoteRec"], spans: List[ChordSpan], tc: "TimeContext") -> int:
    """[de v2.0] En cada cambio de armonia, desplaza (por semitonos, sin
    cambiar de octava) la nota mas grave de la mano izquierda a la
    fundamental del acorde, si no lo era ya. No retira ninguna nota."""
    count = 0
    lh = [r for r in records if r.hand == "lh"]
    for sp in spans:
        if sp.root is None:
            continue
        in_span = [r for r in lh if sp.start_beat <= r.note.start_beat(tc) < sp.end_beat]
        if not in_span:
            continue
        bass_r = min(in_span, key=lambda r: r.note.pitch)
        if bass_r.floor_protected or bass_r.voice_role == "bass":
            continue
        pc = bass_r.note.pitch % 12
        if pc == sp.root:
            continue
        delta = ((sp.root - pc + 6) % 12) - 6
        new_pitch = bass_r.note.pitch + delta
        if 0 <= new_pitch <= 127:
            bass_r.note.pitch = new_pitch
            count += 1
    return count


def resolve_ornaments(records: List["NoteRec"], tc: "TimeContext",
                       grace_beats: float = 0.2) -> Tuple[List["NoteRec"], int]:
    """[de v2.0, MELODICA] Funde adornos muy breves (NT/APP/ESC) en la nota
    vecina de su propia voz (melodia/bajo)."""
    to_remove: Set[int] = set()
    by_voice: Dict[Tuple[str, str], List["NoteRec"]] = defaultdict(list)
    for r in records:
        if r.voice_role in ("mel", "bass"):
            by_voice[(r.hand, r.voice_role)].append(r)
    for lst in by_voice.values():
        lst.sort(key=lambda r: r.note.start)
        for i, r in enumerate(lst):
            if r.floor_protected or r.function not in ("NT", "APP", "ESC"):
                continue
            if r.note.duration_beats(tc) > grace_beats:
                continue
            prevs = [x for x in lst[:i] if id(x) not in to_remove]
            nexts = [x for x in lst[i + 1:] if id(x) not in to_remove]
            if r.function == "APP" and nexts:
                nexts[0].note.start = min(nexts[0].note.start, r.note.start)
            elif prevs:
                prevs[-1].note.end = max(prevs[-1].note.end, r.note.end)
            elif nexts:
                nexts[0].note.start = min(nexts[0].note.start, r.note.start)
            else:
                continue
            to_remove.add(id(r))
    kept = [r for r in records if id(r) not in to_remove]
    return kept, len(to_remove)


# ── [MELODICA/REGISTRO/TEXTURA/RITMICA/ADITIVA] pool del optimizador ────────

def reduce_melodic_leaps(records: List["NoteRec"], tc: "TimeContext", max_leap: int = 9) -> List["NoteRec"]:
    """[de v1.2 — sustituye a la version restringida a mel/bass de v2.0,
    que en la practica casi nunca se activaba] Para cada mano, sigue la nota
    MAS AGUDA de cada onset (no solo la clasificada como melodia/bajo: en
    bloques de acorde el 'contorno' tambien lo marca la nota superior/
    inferior real) y, si el salto respecto al onset anterior supera
    max_leap, la reubica por octavas al valor que mas lo reduce, siempre que
    no aumente el span del bloque mas alla de max(span_original, 14)."""
    for hand in ("rh", "lh"):
        hand_recs = [r for r in records if r.hand == hand]
        onsets = sorted({r.note.start for r in hand_recs})
        groups_by_onset, top_by_onset = {}, {}
        for onset in onsets:
            group = [r for r in hand_recs if r.note.start == onset]
            groups_by_onset[onset] = group
            top_by_onset[onset] = max(group, key=lambda r: r.note.pitch)
        prev_pitch = None
        for onset in onsets:
            top = top_by_onset[onset]
            if prev_pitch is not None and not top.floor_protected:
                leap = abs(top.note.pitch - prev_pitch)
                if leap > max_leap:
                    group = groups_by_onset[onset]
                    old_span = (max(r.note.pitch for r in group) - min(r.note.pitch for r in group)) if group else 0
                    best_pitch, best_diff = top.note.pitch, leap
                    for cand in (top.note.pitch - 12, top.note.pitch + 12,
                                 top.note.pitch - 24, top.note.pitch + 24):
                        if not (0 <= cand <= 127):
                            continue
                        diff = abs(cand - prev_pitch)
                        if diff >= best_diff:
                            continue
                        pitches = [r.note.pitch if r is not top else cand for r in group]
                        new_span = max(pitches) - min(pitches)
                        if new_span <= max(old_span, 14):
                            best_pitch, best_diff = cand, diff
                    if best_pitch != top.note.pitch:
                        top.note.pitch = best_pitch
            prev_pitch = top.note.pitch
    return _sort_records(records)


def close_voicings(records: List["NoteRec"], max_span: int = 14) -> List["NoteRec"]:
    """[de v1.2 — sustituye a la version que solo tocaba voces internas de
    v2.0, mas facil de bloquear] REGISTRO: cuando un bloque simultaneo supera
    max_span semitonos, mueve por octava el extremo (agudo o grave, el que
    no este protegido) que mas reduzca el span total."""
    groups: Dict[Tuple[str, int], List["NoteRec"]] = defaultdict(list)
    for r in records:
        groups[(r.hand, r.note.start)].append(r)
    for group in groups.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda r: r.note.pitch)
        old_span = group[-1].note.pitch - group[0].note.pitch
        if old_span <= max_span:
            continue
        candidates = []
        top, bottom = group[-1], group[0]
        if not top.floor_protected:
            new_pitch = top.note.pitch - 12
            if 0 <= new_pitch <= 127:
                pitches = [r.note.pitch for r in group[:-1]] + [new_pitch]
                span = max(pitches) - min(pitches)
                if span < old_span:
                    candidates.append((span, top, new_pitch))
        if not bottom.floor_protected:
            new_pitch = bottom.note.pitch + 12
            if 0 <= new_pitch <= 127:
                pitches = [new_pitch] + [r.note.pitch for r in group[1:]]
                span = max(pitches) - min(pitches)
                if span < old_span:
                    candidates.append((span, bottom, new_pitch))
        if candidates:
            _, rec, new_pitch = min(candidates, key=lambda x: x[0])
            rec.note.pitch = new_pitch
    return _sort_records(records)


def collapse_octave_doubles(records: List["NoteRec"]) -> List["NoteRec"]:
    """[de v2.0, TEXTURA] Dentro de un bloque simultaneo, si dos voces
    internas suenan a exactamente una octava, retira la superior."""
    to_remove: Set[int] = set()
    by_group: Dict[Tuple[str, int], List["NoteRec"]] = defaultdict(list)
    for r in records:
        by_group[(r.hand, r.note.start)].append(r)
    for group in by_group.values():
        if len(group) < 3:
            continue
        sg = sorted(group, key=lambda r: r.note.pitch)
        for i in range(len(sg) - 1):
            a, b = sg[i], sg[i + 1]
            if id(a) in to_remove or id(b) in to_remove:
                continue
            if b.note.pitch - a.note.pitch != 12:
                continue
            if a.floor_protected or b.floor_protected:
                continue
            if a.voice_role in ("mel", "bass") or b.voice_role in ("mel", "bass"):
                continue
            to_remove.add(id(b))
    return [r for r in records if id(r) not in to_remove]


def arpeggiate_dense_chords(records: List["NoteRec"], tc: "TimeContext",
                             max_block: int = 3, grid_ticks: Optional[int] = None) -> List["NoteRec"]:
    """[de v1.2 — sustituye a la version de v2.0, que excluia cualquier
    bloque que tocara melodia/bajo y en la practica casi nunca se activaba]
    TEXTURA: en bloques de mas de max_block voces simultaneas, deja un ANCLA
    fija en el extremo que define el contorno (la mas aguda en la mano
    derecha, la mas grave en la izquierda — asi la melodia/bajo no se mueve
    de su ataque) y reparte el resto en un arpegio rapido tras el ancla. No
    retira ninguna nota."""
    if grid_ticks is None:
        grid_ticks = max(1, tc.tpb // 8)
    groups: Dict[Tuple[str, int], List["NoteRec"]] = defaultdict(list)
    for r in records:
        groups[(r.hand, r.note.start)].append(r)
    for (hand, onset), group in groups.items():
        if len(group) <= max_block:
            continue
        group.sort(key=lambda r: r.note.pitch)
        anchor = group[-1] if hand == "rh" else group[0]
        movable = [r for r in group if r is not anchor and not r.floor_protected]
        if not movable:
            continue
        order = sorted(movable, key=lambda r: r.note.pitch)
        for i, r in enumerate(order, start=1):
            dur = max(1, r.note.end - r.note.start)
            new_start = onset + i * grid_ticks
            r.note.start = new_start
            r.note.end = max(new_start + 1, new_start + dur)
            r.bar = tc.bar(new_start)
    _trim_overlaps(records)
    return _sort_records(records)


def merge_repeated_notes(records: List["NoteRec"], tc: "TimeContext") -> List["NoteRec"]:
    """[de v1.2, RITMICA] Funde ataques repetidos contiguos del mismo pitch
    en la misma mano — reduce notas/seg sin tocar el contenido de pitch."""
    out = []
    for hand in ("rh", "lh"):
        hs = sorted([r for r in records if r.hand == hand], key=lambda r: (r.note.start, r.note.pitch))
        merged = []
        for r in hs:
            if (merged and merged[-1].note.pitch == r.note.pitch
                    and merged[-1].note.end >= r.note.start - 1 and not r.floor_protected):
                merged[-1].note.end = max(merged[-1].note.end, r.note.end)
            else:
                merged.append(r)
        out.extend(merged)
    return _sort_records(out)


def quantize_light(records: List["NoteRec"], tc: "TimeContext", grid_ticks: int) -> List["NoteRec"]:
    """[de v2.0, con la red de seguridad trim_overlaps de v1.2, RITMICA]
    Cuantiza ataques no protegidos a `grid_ticks`, conservando la duracion."""
    if grid_ticks <= 1:
        return records
    for r in records:
        if r.floor_protected:
            continue
        dur = max(1, r.note.end - r.note.start)
        q = _snap_composite(r.note.start, grid_ticks, tc.tpb)
        r.note.start = q
        r.note.end = max(q + 1, q + dur)
        r.bar = tc.bar(r.note.start)
    _trim_overlaps(records)
    return _sort_records(records)


def align_hands(records: List["NoteRec"], tc: "TimeContext", max_shift_ticks: Optional[int] = None) -> List["NoteRec"]:
    """[de v1.2, RITMICA] Alinea cada onset de la mano izquierda al onset mas
    cercano existente en la mano derecha (dentro de un margen) — ataca el
    factor de independencia directamente, a diferencia de quantize_light."""
    grid = max(1, tc.tpb // 4)
    if max_shift_ticks is None:
        max_shift_ticks = grid
    rh_onsets = sorted({r.note.start for r in records if r.hand == "rh"})
    if not rh_onsets:
        return records
    for r in records:
        if r.hand != "lh" or r.floor_protected:
            continue
        pos = bisect.bisect_left(rh_onsets, r.note.start)
        cands = []
        if pos < len(rh_onsets):
            cands.append(rh_onsets[pos])
        if pos > 0:
            cands.append(rh_onsets[pos - 1])
        if not cands:
            continue
        nearest = min(cands, key=lambda x: abs(x - r.note.start))
        shift = nearest - r.note.start
        if shift != 0 and abs(shift) <= max_shift_ticks:
            dur = max(1, r.note.end - r.note.start)
            r.note.start = nearest
            r.note.end = max(r.note.start + 1, r.note.start + dur)
            r.bar = tc.bar(r.note.start)
    _trim_overlaps(records)
    return _sort_records(records)


def add_connective_notes(records: List["NoteRec"], tc: "TimeContext",
                          gap_threshold_beats: float = 1.0, min_leap: int = 5) -> List["NoteRec"]:
    """[hibrida, ADITIVA] Como candidate=True/floor_protected=False (criterio
    de v1.2: solo sobrevive si el bucle de aceptacion comprueba que de verdad
    mejora el grado), pero limitada a huecos reales de melodia/bajo (criterio
    de v2.0, evita rellenar huecos arbitrarios de voces internas)."""
    new_records = list(records)
    by_voice: Dict[Tuple[str, str], List["NoteRec"]] = defaultdict(list)
    for r in records:
        if r.voice_role in ("mel", "bass"):
            by_voice[(r.hand, r.voice_role)].append(r)
    for (hand, role), lst in by_voice.items():
        lst.sort(key=lambda r: r.note.start)
        for i in range(len(lst) - 1):
            a, b = lst[i], lst[i + 1]
            gap_beats = (b.note.start - a.note.end) / tc.tpb
            leap = abs(b.note.pitch - a.note.pitch)
            if gap_beats < gap_threshold_beats or leap < min_leap:
                continue
            mid_pitch = (a.note.pitch + b.note.pitch) // 2
            start = a.note.end
            dur = min(tc.tpb // 2, max(1, b.note.start - start - 1))
            if dur < max(1, tc.tpb // 8):
                continue
            new_note = Note(pitch=mid_pitch, start=start, end=start + dur,
                             vel=max(30, a.note.vel - 15), channel=a.note.channel)
            new_records.append(NoteRec(note=new_note, hand=hand, bar=tc.bar(start), voice_role=role,
                                        function="PT", weight=0.2, floor_protected=False,
                                        is_octave_dup=False, candidate=True, orig_id=-1))
    _trim_overlaps(new_records)
    return _sort_records(new_records)


# ── [OPTIMIZADOR] bucle de aceptacion adaptativa (de v1.2) ──────────────────

def apply_musical_transformations(records: List["NoteRec"], tc: "TimeContext",
                                   target_grade: int, tpb: int,
                                   allow_added_notes: bool = True,
                                   max_passes: int = 8) -> Tuple[List["NoteRec"], int, List[str]]:
    """Prueba, en cada pasada, todas las tecnicas del pool [REGISTRO] +
    [TEXTURA] + [RITMICA] (+ [ADITIVA] si allow_added_notes) sobre un clon
    del estado actual, y acepta SOLO la primera que reduce estrictamente el
    grado medido. Repite hasta max_passes o hasta que ninguna mejora ya. La
    pre-pasada [ARMONICA]/[MELODICA] (simplify_harmony/clarify_bass/
    resolve_ornaments) NO entra aqui: ya corrio antes del greedy, de forma
    uniforme para todos los targets."""
    cur = _clone_records(records)
    grade = _records_grade(cur, tc)
    accepted_log: List[str] = []
    if grade <= target_grade:
        return cur, grade, accepted_log

    pool = [
        ("ritmica:fusion_repetidas", lambda rs: merge_repeated_notes(rs, tc)),
        ("ritmica:cuantizado_ligero", lambda rs: quantize_light(rs, tc, max(1, tpb // 4))),
        ("ritmica:alineacion_manos", lambda rs: align_hands(rs, tc)),
        ("registro:voicings_cerrados", lambda rs: close_voicings(rs)),
        ("melodica:reduccion_saltos", lambda rs: reduce_melodic_leaps(rs, tc)),
        ("textura:colapso_octavas", lambda rs: collapse_octave_doubles(rs)),
        ("textura:arpegiado", lambda rs: arpeggiate_dense_chords(
            rs, tc, max_block=2 if target_grade <= 2 else 3, grid_ticks=max(1, tpb // 8))),
    ]
    if allow_added_notes:
        pool.append(("aditiva:notas_conectoras", lambda rs: add_connective_notes(rs, tc)))

    for _ in range(max_passes):
        if grade <= target_grade:
            break
        improved = False
        for name, fn in pool:
            cand = _clone_records(cur)
            try:
                cand = fn(cand)
            except Exception:
                continue
            if not cand:
                continue
            g = _records_grade(cand, tc)
            if g < grade:
                cur, grade, improved = cand, g, True
                accepted_log.append(name)
                break
        if not improved:
            break
    return cur, grade, accepted_log


# ── [CLIMAX] excepciones para pasajes que se quieren mantener intactos ──────

def detect_climax_bars(midi_path: str, split: int = 60) -> List[int]:
    """Auto-detecta el/los compas(es) mas dificiles de la pieza (el/los que
    marcan el grado maximo global) para usarlos como clímax por defecto
    cuando --climax-bars no se especifica explicitamente."""
    bars = grade_bars(midi_path, split=split)
    if not bars:
        return []
    top_grade = max(g for _, g in bars)
    return sorted(b for b, g in bars if g == top_grade)


def grade_excluding_bars(records: List["NoteRec"], tc: "TimeContext", exclude_bars: Set[int]) -> int:
    """Igual que _records_grade, pero fingiendo que los compases en
    exclude_bars no existen — asi se puede comprobar si el RESTO de la pieza
    ya alcanza el target, aunque el clímax (protegido aparte) siga marcando
    un grado mas alto por si solo."""
    rh = [r.note for r in records if r.hand == "rh" and r.bar not in exclude_bars]
    lh = [r.note for r in records if r.hand == "lh" and r.bar not in exclude_bars]
    if not rh and not lh:
        return 1
    g, _ = whole_piece_grade(rh, lh, tc)
    return g


def mark_climax_protected(records: List["NoteRec"], climax_bars: Set[int]) -> int:
    """[OPCION A: excepcion] Marca floor_protected=True en todas las notas de
    los compases del clímax. Como el resto del motor (pre-pasada armonica/
    melodica, greedy, optimizador, rejilla) ya respeta floor_protected en
    todas partes, esto basta para que ni una sola de esas notas cambie de
    pitch, tiempo o desaparezca en ningun paso posterior — quedan
    EXACTAMENTE como en el original. Debe llamarse ANTES del greedy (dentro
    de reduce_graded), no despues."""
    count = 0
    for r in records:
        if r.bar in climax_bars and not r.floor_protected:
            r.floor_protected = True
            count += 1
    return count


def stretch_climax_rhythm(records: List["NoteRec"], tc: "TimeContext",
                           climax_bars: Set[int], stretch: float = 1.25) -> List["NoteRec"]:
    """[OPCION B: suavizado, parte ritmica] Dentro de cada compas del
    clímax, separa los ataques consecutivos de cada mano multiplicando por
    `stretch` el intervalo respecto al anterior (conserva el primer ataque
    del compas en su sitio, conserva el orden y las alturas — el gesto de
    arpegio se reconoce igual, solo un poco menos vertiginoso). Si estirar
    haria que la ultima nota invadiera el siguiente ataque de esa mano fuera
    del clímax, reescala automaticamente para que quepa. Nunca toca notas
    floor_protected."""
    for hand in ("rh", "lh"):
        for bar in sorted(climax_bars):
            s, e = tc.bar_range_ticks(bar)
            group = sorted([r for r in records if r.hand == hand and s <= r.note.start < e],
                            key=lambda r: r.note.start)
            if len(group) < 2:
                continue
            anchor_start = group[0].note.start
            later_starts = [r.note.start for r in records if r.hand == hand and r.note.start >= e]
            ceiling = min(later_starts) if later_starts else e
            ceiling = max(ceiling, e)
            deltas = [group[i].note.start - group[i - 1].note.start for i in range(1, len(group))]
            new_starts = [anchor_start]
            cum = float(anchor_start)
            for d in deltas:
                cum += d * stretch
                new_starts.append(cum)
            last_dur = max(1, group[-1].note.end - group[-1].note.start)
            if new_starts[-1] + last_dur > ceiling - 1:
                available = max(1.0, (ceiling - 1 - last_dur) - anchor_start)
                needed = max(1.0, new_starts[-1] - anchor_start)
                scale = available / needed
                new_starts = [anchor_start + (ns - anchor_start) * scale for ns in new_starts]
            for r, ns in zip(group, new_starts):
                if r.floor_protected:
                    continue
                ns_i = int(round(ns))
                dur = max(1, r.note.end - r.note.start)
                r.note.start = ns_i
                r.note.end = ns_i + dur
                r.bar = tc.bar(ns_i)
    _trim_overlaps(records)
    return _sort_records(records)


def soften_climax(records: List["NoteRec"], tc: "TimeContext", climax_bars: Set[int],
                   max_span: int = 10, max_leap: int = 7, stretch: float = 1.25) -> List["NoteRec"]:
    """[OPCION B: suavizado, orquestador] Aplica, restringidas SOLO a los
    compases del clímax (el resto de la pieza se protege temporalmente para
    que close_voicings/reduce_melodic_leaps no la toquen), umbrales mas
    estrictos que los del optimizador general — el objetivo es bajar el
    grado del propio compas clímax, no solo el de la pieza — y despues
    separa ligeramente los ataques del arpegio en el tiempo. Conserva el
    mismo patron de alturas y el mismo orden; lo unico que cambia es cuanto
    se abren los voicings extremos, cuanto se recortan los saltos mas
    bruscos, y cuanto se espacian los ataques."""
    saved = {id(r): r.floor_protected for r in records}
    for r in records:
        if r.bar not in climax_bars:
            r.floor_protected = True
    records = close_voicings(records, max_span=max_span)
    records = reduce_melodic_leaps(records, tc, max_leap=max_leap)
    for r in records:
        r.floor_protected = saved.get(id(r), r.floor_protected)
    records = stretch_climax_rhythm(records, tc, climax_bars, stretch=stretch)
    return records


# ══════════════════════════════════════════════════════════════════════════════
#  [ORQUESTACION] COMBINACION DE AMBAS TECNICAS Y CLI
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class LevelResult:
    target_grade: int
    achieved_grade: int
    method: str
    n_notes: int
    n_notes_original: int
    records: List["NoteRec"]
    achieved_grade_real: Optional[int] = None


def combined_simplify(midi_path: str, target_grades: List[int], floor_level: str = "ursatz",
                       split: int = 60, use_transforms: bool = True,
                       allow_added_notes: bool = True, max_transform_passes: int = 8,
                       protect_bars: Optional[List[int]] = None,
                       soften_bars: Optional[List[int]] = None,
                       soften_span: int = 10, soften_leap: int = 7,
                       soften_stretch: float = 1.25,
                       auto_meter: bool = True, auto_transpose: bool = False,
                       protect_melody: bool = True, retexture: bool = True,
                       retexture_max_grade: int = 6,
                       max_voices_per_chord: Optional[int] = None) -> Dict:
    """Regiones de interes, independientes entre si y combinables en la
    misma llamada:
       protect_bars — [OPCION A: excepcion] esos compases quedan
                       protegidos byte a byte (floor_protected desde antes
                       del greedy: pre-pasada, greedy, optimizador y rejilla
                       nunca los tocan). El grado por target se decide
                       EXCLUYENDO esos compases del calculo; se informa
                       ademas el grado real incluyendolos.
       soften_bars  — [OPCION B: suavizado] esos compases se pasan por
                       soften_climax (voicing/saltos mas estrictos + ataques
                       algo mas espaciados) y LUEGO quedan protegidos igual
                       que protect_bars, para que la rejilla no les revierta
                       el suavizado si el resto de la pieza aun necesita mas
                       reduccion. El grado SI los incluye (no hay excepcion
                       que reportar): son una version mas simple pero fiel
                       de esos compases, no el original sin tocar.
    Un mismo compas no deberia estar en las dos listas a la vez."""
    protect_set: Set[int] = set(protect_bars or [])
    soften_set: Set[int] = set(soften_bars or [])
    overlap = protect_set & soften_set
    if overlap:
        raise ValueError(f"compases en protect_bars y soften_bars a la vez: {sorted(overlap)}")

    result = reduce_graded(midi_path, target_grades, floor_level=floor_level, split=split,
                            pre_simplify=use_transforms,
                            climax_bars=protect_set if protect_set else None,
                            auto_meter=auto_meter, auto_transpose=auto_transpose,
                            protect_melody=protect_melody,
                            max_voices_per_chord=max_voices_per_chord)
    tc, mid = result["tc"], result["mid"]
    n_original = len(result["records"])

    if soften_set:
        for t in result["level_snapshots"]:
            softened = soften_climax(
                result["level_snapshots"][t], tc, soften_set,
                max_span=soften_span, max_leap=soften_leap, stretch=soften_stretch)
            mark_climax_protected(softened, soften_set)
            result["level_snapshots"][t] = softened

    # exclude_for_grade: SOLO protect_set se saca del grado que se reporta
    #   (soften_set cuenta de verdad, es una version simplificada real, no
    #   una excepcion).
    # stop_bars: protect_set + soften_set. Ambos quedan floor_protected en
    #   este punto -> la rejilla y el optimizador jamas los tocan, asi que
    #   NINGUNO de los dos puede seguir aportando reduccion. Usar esto (no
    #   solo protect_set) como criterio de PARADA evita el bug real que
    #   viste: sin esto, un compas suavizado-y-congelado que por si solo
    #   siga marcando un grado alto impedia detectar el exito y la rejilla
    #   agotaba toda la escala recortando el resto de la pieza de mas.
    exclude_for_grade = protect_set
    stop_bars = protect_set | soften_set

    ts_num = mid.timesig_map[0][1] if mid.timesig_map else 4

    levels: Dict[int, LevelResult] = {}
    for t in sorted(set(target_grades), reverse=True):
        snap = result["level_snapshots"][t]

        # [ARREGLO] retexturizado estilo arreglista: MI regenerada como
        # patron regular desde la armonia + MD adelgazada a la melodia +
        # duraciones normalizadas. Se aplica ANTES de decidir metodo porque
        # su ganancia (regularidad, posicion cerrada, mano estable) es
        # justamente lo que la resta estructural no puede conseguir. Los
        # compases protegidos/suavizados quedan fuera.
        arr_tag = ""
        lh_irr_snap = _irregularity([r.note for r in snap if r.hand == "lh"])
        if retexture and t <= retexture_max_grade and lh_irr_snap >= 0.22:
            arr = _clone_records(snap)
            arr, n_gen, n_repl = retexture_accompaniment(
                arr, result["spans"], tc, mid.tpb, ts_num, t,
                exclude_bars=stop_bars or None)
            arr, n_thin = thin_rh_to_melody(arr, tc, t, exclude_bars=stop_bars or None)
            arr = normalize_melody_durations(arr, tc)
            arr = _sort_records(arr)
            g_arr = (grade_excluding_bars(arr, tc, stop_bars) if stop_bars
                      else _records_grade(arr, tc))
            g_snap = (grade_excluding_bars(snap, tc, stop_bars) if stop_bars
                       else _records_grade(snap, tc))
            if n_gen > 0 and g_arr <= g_snap:
                snap = arr
                arr_tag = (f"+arreglo (MI regenerada: {n_gen} notas de patron, "
                           f"{n_repl} sustituidas; MD melodica: -{n_thin})")

        achieved_stop = (grade_excluding_bars(snap, tc, stop_bars) if stop_bars
                          else _records_grade(snap, tc))

        if achieved_stop <= t:
            method = "estructural"
            chosen = snap
        elif use_transforms:
            transformed, achieved_t_incl, accepted = apply_musical_transformations(
                snap, tc, t, mid.tpb, allow_added_notes=allow_added_notes,
                max_passes=max_transform_passes)
            achieved_t = (grade_excluding_bars(transformed, tc, stop_bars) if stop_bars
                          else achieved_t_incl)
            if achieved_t <= t:
                method = "estructural+transformaciones (" + " → ".join(accepted) + ")" if accepted else "estructural+transformaciones"
                chosen = transformed
            else:
                # [hallazgo empirico de v2.0] si las transformaciones no
                # bastan, la rejilla rinde mas arrancando desde el snapshot
                # ESTRUCTURAL original, no desde el ya transformado.
                reduced, _achieved2, ok_real, gsteps = apply_grid_fallback_until_target(
                    snap, tc, mid.tpb, t, exclude_bars=stop_bars or None)
                base = "estructural+rejilla" if ok_real else f"estructural+rejilla (limite tras {gsteps} peldaños)"
                tag = " (transformaciones intentadas: " + ", ".join(accepted) + ")" if accepted else " (transformaciones sin efecto)"
                method = base + tag
                chosen = reduced
        else:
            reduced, _achieved2, ok, gsteps = apply_grid_fallback_until_target(
                snap, tc, mid.tpb, t, exclude_bars=stop_bars or None)
            method = "estructural+rejilla" if ok else f"estructural+rejilla (limite tras {gsteps} peldaños)"
            chosen = reduced

        # grado OFICIAL reportado: excluye solo protect_set (excepcion de
        # verdad); soften_set cuenta, porque es contenido real, simplificado
        # pero real.
        achieved_final = (grade_excluding_bars(chosen, tc, exclude_for_grade) if exclude_for_grade
                           else _records_grade(chosen, tc))

        if arr_tag:
            method += "  " + arr_tag

        tags = []
        if protect_set:
            tags.append(f"protegidos: {sorted(protect_set)}")
        if soften_set:
            tags.append(f"suavizados: {sorted(soften_set)}")
        if tags:
            method += "  [" + "; ".join(tags) + "]"
        achieved_real = _records_grade(chosen, tc) if protect_set else achieved_final

        levels[t] = LevelResult(t, achieved_final, method, len(chosen), n_original, chosen,
                                 achieved_grade_real=achieved_real)

    return {"mid": mid, "tc": tc, "levels": levels, "result": result,
            "protect_bars": sorted(protect_set), "soften_bars": sorted(soften_set)}


def print_combined_report(midi_path: str, out: Dict):
    mid, tc = out["mid"], out["tc"]
    print(f"\n{'═'*78}\n  COMBINED SIMPLIFIER HYBRID v{VERSION} (autocontenido) — {midi_path}\n{'═'*78}")
    print(f"  grado original estimado: {out['result']['grade_before_piece']}/8")
    mf = out["result"].get("meter_fix")
    if mf and mf.get("changed"):
        print(f"  metro corregido: {mf['declared']}/4 declarado -> {mf['detected']}/4 detectado "
              f"(fase {mf['phase']} ticks, evidencia x{mf['ratio']:.2f}) — todo el analisis "
              f"por compas y el MIDI exportado usan el metro detectado")
    tsh = out["result"].get("transpose_shift", 0)
    if tsh:
        print(f"  transposicion automatica: {tsh:+d} semitonos "
              f"(teclas negras: {out['result']['black_keys_before']:.0%} -> "
              f"{out['result']['black_keys_after']:.0%})")
    nmel = out["result"].get("n_melody_protected", 0)
    if nmel:
        print(f"  melodia protegida: {nmel} notas intocables para greedy/rejilla "
              f"(solo la resolucion de adornos pudo simplificarla antes)")
    pss = out["result"].get("pre_simplify_stats")
    if pss and any(pss.values()):
        print(f"  pre-pasada armonica/melodica (uniforme para todos los grados): "
              f"{pss['armonia_sustituida']} tonos de extension sustituidos, "
              f"{pss['bajo_clarificado']} bajos clarificados, "
              f"{pss['adornos_resueltos']} adornos resueltos")
    if out.get("protect_bars"):
        print(f"  compases protegidos (excepcion, tal cual el original): {out['protect_bars']}")
    if out.get("soften_bars"):
        print(f"  compases suavizados (mismo contenido, mas tocable): {out['soften_bars']}")
    for t in sorted(out["levels"], reverse=True):
        lv = out["levels"][t]
        pct = 100.0 * lv.n_notes / max(1, lv.n_notes_original)
        flag = "" if lv.achieved_grade <= t else "  [AVISO: no se alcanzo el target ni con la rejilla completa]"
        extra = ""
        real = lv.achieved_grade_real if lv.achieved_grade_real is not None else lv.achieved_grade
        if real != lv.achieved_grade:
            extra = f"  (grado real con clímax incluido: {real}/8)"
        print(f"  target-grade {t}: alcanzado {lv.achieved_grade}/8  "
              f"metodo={lv.method}  notas={lv.n_notes}/{lv.n_notes_original} ({pct:.0f}%){flag}{extra}")
    print(f"{'═'*78}\n")


# ══════════════════════════════════════════════════════════════════════════════
#  [NIVEL] DERIVACION DE VERSIONES beginner / intermediate / advanced (v5.0)
#
#  Capa derivada del analisis de un corpus de 553 MIDIs de piano graduados en
#  tres niveles (167 advanced, 231 intermediate, 154 beginner; 76 piezas con
#  version advanced + al menos una inferior). Lo que distingue de forma
#  robusta una version de otra (medido sobre los ficheros cuantizados, p10-p90):
#
#                            beginner        intermediate     advanced
#    voces por acorde (MD/MI)  ~1 (max 3)      1-3 (max 4)      3-4 (max 5)
#    onsets MD con acorde      5%              14% (p75 52%)    39%
#    dobles octavas            0%              0-10%            7-31%
#    ataque mas corto MD/MI    1/2 / 1 pulso   1/4 / 1/2 pulso  1/16 / 1/4
#    extension max acorde      MD 8  MI 7      MD 12 MI 12      MD 14 MI 18
#    MD pitch max (p10-p90)    72-84           74-90            77-100
#    MI pitch min (p10-p90)    37-55           31-45            26-41
#    notas/s pico (p50)        3.0             6.0              10.5
#    saltos MI > 9 st          0%              3%               23%
#
#  y, en 21 pares realmente alineables (misma pieza, mismas notas y tiempos),
#  la version inferior es casi siempre SELECCION de la avanzada (89-90% de sus
#  notas estan en la avanzada; ~6% desplazadas de octava; ~5% nuevas), con estas
#  reglas de seleccion: en acordes de >=3 notas de la MD se conserva la nota
#  superior (85% intermediate / 48% beginner), muy poco el resto; la MI se
#  adelgaza a 1.0-1.3 voces por ataque y se queda en los pulsos (ataques
#  conservados: en pulso 84%/73% MD, 21%/46% MI; en corchea 61%/45% MD; en
#  semicorchea 44%/29% MD).
#
#  derive_level_records() aplica esas reglas como pasos deterministas
#  (cuantizado -> voces/dobles/extension -> registro -> suelo ritmico ->
#  sostenidos -> tope de densidad). level_simplify() la orquesta; si el grado
#  del perfil sigue por encima del tope, recurre a la rejilla de respaldo.
# ══════════════════════════════════════════════════════════════════════════════

LEVEL_PROFILES = {
    "beginner": dict(
        target_grade=4,
        snap=0.25,                       # rejilla de cuantizado previo (pulsos)
        rh_voices=1, lh_voices=1,        # voces maximas por ataque (ajustado con los pares reales)
        rh_span=12, lh_span=12,          # extension maxima (semitonos)
        rh_range=(57, 84), lh_range=(38, 67),   # p10-p90 reales
        rh_min_ioi=0.5, lh_min_ioi=2.0,  # separacion minima entre ataques (pulsos)
        peak_nps=6.0,                    # notas/s maximas por mano (ventana 2 s)
        drop_octave_doubles=True,
        fill_rh=2.0, fill_lh=4.0,        # sostenido maximo (pulsos) al rellenar huecos
        excerpt_frac=0.40, excerpt_min=8, excerpt_max=32,
    ),
    "intermediate": dict(
        target_grade=5,
        snap=0.125,
        rh_voices=1, lh_voices=2,
        rh_span=12, lh_span=16,
        rh_range=(48, 90), lh_range=(31, 74),
        rh_min_ioi=0.25, lh_min_ioi=1.0,
        peak_nps=10.0,
        drop_octave_doubles=True,
        fill_rh=2.0, fill_lh=4.0,
        excerpt_frac=None,
    ),
    "advanced": dict(
        target_grade=8, identity=True, excerpt_frac=None,
    ),
}

# Rango real (p10, p50, p90) de rasgos sobre los ficheros cuantizados de cada
# nivel; solo para el informe de adecuacion al perfil.
LEVEL_REFERENCE = {
    "beginner":     dict(rh_chord_max=(1, 2, 3), lh_chord_max=(1, 1, 3), rh_span_max=(0, 3, 10.4), lh_span_max=(0, 0, 12),
                         rh_pitch_max=(72, 78, 84), lh_pitch_min=(36.8, 47, 55), rh_ioi_min=(0.25, 0.5, 1.0),
                         lh_ioi_min=(0.32, 1.0, 3.0), peak_nps=(2.0, 3.0, 7.6), black=(0.0, 0.11, 0.52)),
    "intermediate": dict(rh_chord_max=(1, 2, 4), lh_chord_max=(1, 2, 3), rh_span_max=(0, 4, 12), lh_span_max=(0, 7, 16),
                         rh_pitch_max=(74, 81, 90), lh_pitch_min=(31, 38, 45), rh_ioi_min=(0.11, 0.25, 0.5),
                         lh_ioi_min=(0.25, 0.5, 1.1), peak_nps=(3.5, 6.0, 10.1), black=(0.0, 0.16, 0.54)),
    "advanced":     dict(rh_chord_max=(3, 4, 5), lh_chord_max=(2, 4, 5), rh_span_max=(12, 12, 18), lh_span_max=(12, 12, 29),
                         rh_pitch_max=(77, 89, 100), lh_pitch_min=(26, 31, 41), rh_ioi_min=(0.05, 0.12, 0.5),
                         lh_ioi_min=(0.06, 0.25, 0.5), peak_nps=(6.5, 10.5, 22.0), black=(0.10, 0.31, 0.62)),
}

_LEVEL_ALIASES = {"beginner": "beginner", "principiante": "beginner", "basico": "beginner", "básico": "beginner",
                  "intermediate": "intermediate", "intermedio": "intermediate",
                  "advanced": "advanced", "avanzado": "advanced"}


def resolve_level(name: str) -> str:
    key = _LEVEL_ALIASES.get(str(name).strip().lower())
    if key is None:
        raise ValueError(f"nivel desconocido: {name!r} (usa beginner | intermediate | advanced)")
    return key


def _lv_clone(records):
    import dataclasses as _dc
    return [_dc.replace(r, note=_dc.replace(r.note)) for r in records]


def _lv_clusters(recs, tol=0):
    recs = sorted(recs, key=lambda r: (r.note.start, r.note.pitch))
    out = []
    for r in recs:
        if out and r.note.start - out[-1][0].note.start <= tol:
            out[-1].append(r)
        else:
            out.append([r])
    return out


def _lv_strength(tick, tc):
    """5 = principio de compas, 4 = pulso, 3 = corchea, 2 = semicorchea, 0 = fuera de rejilla."""
    try:
        bib = tc.beat_in_bar(tick, 4)
    except Exception:
        bib = (tick / tc.tpb) % 4
    if abs(bib) < 0.03 or abs(bib - 4) < 0.03:
        return 5
    if abs(bib - round(bib)) < 0.03:
        return 4
    if abs(bib * 2 - round(bib * 2)) < 0.06:
        return 3
    if abs(bib * 4 - round(bib * 4)) < 0.12:
        return 2
    return 0


def _lv_prio(cluster, hand, tc):
    """Prioridad de un ataque (cluster de notas simultaneas de una mano)."""
    role = "mel" if hand == "rh" else "bass"
    p = 2.0 * _lv_strength(cluster[0].note.start, tc)
    if any(r.voice_role == role for r in cluster):
        p += 3.0
    p += sum(r.weight for r in cluster) / max(1, len(cluster))
    return p


def _lv_pick(group, hand, cap, max_span, drop_dups):
    """Elige las voces que sobreviven en un ataque: ancla (nota superior en la
    MD, inferior en la MI), luego el otro extremo, luego por peso; respeta
    nº de voces y extension. Devuelve la lista de NoteRec conservadas."""
    notes = sorted(group, key=lambda r: r.note.pitch)
    if len(notes) == 1:
        return notes
    anchor = notes[-1] if hand == "rh" else notes[0]
    if drop_dups:
        seen, keep = set(), []
        for r in (reversed(notes) if hand == "rh" else notes):
            pc = r.note.pitch % 12
            if pc in seen:
                continue
            seen.add(pc)
            keep.append(r)
        notes = sorted(keep, key=lambda r: r.note.pitch)
    chosen = [anchor]
    other_end = notes[0] if hand == "rh" else notes[-1]
    ranked = [other_end] + sorted((r for r in notes if r is not anchor and r is not other_end),
                                  key=lambda r: -r.weight)
    for r in ranked:
        if len(chosen) >= cap:
            break
        if r is anchor or r in chosen:
            continue
        ps = [c.note.pitch for c in chosen] + [r.note.pitch]
        if max_span and max(ps) - min(ps) > max_span:
            continue
        chosen.append(r)
    return chosen


def _lv_fold(p, lo, hi):
    if p > hi:
        p -= 12 * ((p - hi + 11) // 12)
    elif p < lo:
        p += 12 * ((lo - p + 11) // 12)
    return p


def _lv_cap_density(cur, hand, tc, cap_nps, win=2.0):
    cl = _lv_clusters([r for r in cur if r.hand == hand], 0)
    if not cl:
        return cur, 0
    secs = [tc.sec(c[0].note.start) for c in cl]
    alive = [True] * len(cl)
    removed = 0
    k = 0
    while k < len(cl):
        if not alive[k]:
            k += 1
            continue
        members, count = [], 0
        for m in range(k, len(cl)):
            if secs[m] - secs[k] >= win:
                break
            if alive[m]:
                members.append(m)
                count += len(cl[m])
        if len(members) > 1 and count / win > cap_nps:
            worst = min(members, key=lambda m: (_lv_prio(cl[m], hand, tc), -secs[m]))
            alive[worst] = False
            removed += len(cl[worst])
            continue
        k += 1
    dead = {id(r) for c, a in zip(cl, alive) if not a for r in c}
    return [r for r in cur if id(r) not in dead], removed


def derive_level_records(records, tc, level, stats=None):
    """Deriva la version `level` a partir de los NoteRec de superficie
    (version avanzada). Devuelve (records, stats)."""
    prof = LEVEL_PROFILES[resolve_level(level)] if isinstance(level, str) else level
    st = stats if stats is not None else {}
    cur = _lv_clone(records)
    if prof.get("identity"):
        return cur, st
    tpb = tc.tpb

    # 1. cuantizado previo (las versiones graduadas viven sobre rejilla)
    if prof.get("snap"):
        g = max(1, int(round(tpb * prof["snap"])))
        for r in cur:
            n = r.note
            s = int(round(n.start / g)) * g
            e = int(round(n.end / g)) * g
            n.start, n.end = s, (e if e > s else s + g)

    # 2. voces por ataque, dobles octavas y extension
    n0 = len(cur)
    dead = set()
    for hand in ("rh", "lh"):
        cap, span = prof[f"{hand}_voices"], prof[f"{hand}_span"]
        for cl in _lv_clusters([r for r in cur if r.hand == hand], 0):
            keep = _lv_pick(cl, hand, cap, span, prof.get("drop_octave_doubles", True))
            kid = {id(r) for r in keep}
            dead.update(id(r) for r in cl if id(r) not in kid)
    cur = [r for r in cur if id(r) not in dead]
    st["voces_y_dobles_eliminadas"] = n0 - len(cur)

    # 3. registro: plegar por octavas al rango del nivel
    nfold = 0
    for r in cur:
        lo, hi = prof[f"{r.hand}_range"]
        q = _lv_fold(r.note.pitch, lo, hi)
        if q != r.note.pitch:
            r.note.pitch = q
            nfold += 1
    st["notas_plegadas_de_octava"] = nfold
    seen, dedup = set(), []
    for r in sorted(cur, key=lambda r: (r.note.start, r.note.pitch)):
        key = (r.hand, r.note.start, r.note.pitch)
        if key in seen:
            continue
        seen.add(key)
        dedup.append(r)
    cur = dedup

    # 4. suelo ritmico por mano: separacion minima entre ataques
    n1 = len(cur)
    drop = set()
    for hand in ("rh", "lh"):
        min_ioi = int(round(tpb * prof[f"{hand}_min_ioi"]))
        kept = []
        for cl in _lv_clusters([r for r in cur if r.hand == hand], 0):
            if not kept or cl[0].note.start - kept[-1][0].note.start >= min_ioi:
                kept.append(cl)
                continue
            better = _lv_prio(cl, hand, tc) > _lv_prio(kept[-1], hand, tc)
            ok_prev = len(kept) < 2 or cl[0].note.start - kept[-2][0].note.start >= min_ioi
            if better and ok_prev:
                drop.update(id(r) for r in kept[-1])
                kept[-1] = cl
            else:
                drop.update(id(r) for r in cl)
    cur = [r for r in cur if id(r) not in drop]
    st["ataques_eliminados_por_ritmo"] = n1 - len(cur)

    # 5. tope de densidad (notas/s pico por mano)
    n2 = len(cur)
    for hand in ("rh", "lh"):
        cur, _ = _lv_cap_density(cur, hand, tc, prof["peak_nps"])
    st["notas_eliminadas_por_densidad"] = n2 - len(cur)

    # 6. sostenidos: cada nota dura hasta el siguiente ataque de su mano (con tope)
    for hand in ("rh", "lh"):
        cap_t = int(round(tpb * prof[f"fill_{hand}"]))
        cl = _lv_clusters([r for r in cur if r.hand == hand], 0)
        for i, c in enumerate(cl):
            nxt = cl[i + 1][0].note.start if i + 1 < len(cl) else None
            for r in c:
                n = r.note
                target = n.start + cap_t if nxt is None else min(nxt, n.start + cap_t)
                if n.end < target:
                    n.end = target

    # 7. superposiciones del mismo tono (MIDI valido) y compas
    for hand in ("rh", "lh"):
        last = {}
        for r in sorted((r for r in cur if r.hand == hand), key=lambda r: (r.note.start, r.note.pitch)):
            prev = last.get(r.note.pitch)
            if prev is not None and prev.note.end > r.note.start:
                prev.note.end = max(prev.note.start + 1, r.note.start)
            last[r.note.pitch] = r
    for r in cur:
        r.bar = tc.bar(r.note.start)
        r.floor_protected = False
    cur.sort(key=lambda r: (r.note.start, r.note.pitch))
    return cur, st


def _lv_hand_feats(recs, tc, hand):
    ns = [r.note for r in recs if r.hand == hand]
    if not ns:
        return dict(chord_max=0, span_max=0, pitch_max=0, pitch_min=0, ioi_min=0)
    by = {}
    for n in ns:
        by.setdefault(n.start, []).append(n.pitch)
    on = sorted(by)
    spans = [max(v) - min(v) for v in by.values() if len(v) > 1]
    iois = [(b - a) / tc.tpb for a, b in zip(on[:-1], on[1:])]
    return dict(chord_max=max(len(v) for v in by.values()), span_max=max(spans) if spans else 0,
                pitch_max=max(n.pitch for n in ns), pitch_min=min(n.pitch for n in ns),
                ioi_min=min(iois) if iois else 0)


def level_profile_report(records, tc, level):
    """Compara el resultado con el rango real (p10-p90) de ese nivel en el corpus."""
    level = resolve_level(level)
    ref = LEVEL_REFERENCE[level]
    rh, lh = _lv_hand_feats(records, tc, "rh"), _lv_hand_feats(records, tc, "lh")
    allns = [r.note for r in records]
    dur = sum(max(1, n.end - n.start) for n in allns) or 1
    black = sum(max(1, n.end - n.start) for n in allns if n.pitch % 12 in (1, 3, 6, 8, 10)) / dur
    from_rh = [r.note for r in records if r.hand == "rh"]
    from_lh = [r.note for r in records if r.hand == "lh"]
    peak = 0.0
    for ns in (from_rh, from_lh):
        ss = sorted(tc.sec(n.start) for n in ns)
        j = 0
        for i in range(len(ss)):
            while ss[i] - ss[j] > 2.0:
                j += 1
            peak = max(peak, (i - j + 1) / 2.0)
    vals = dict(rh_chord_max=rh["chord_max"], lh_chord_max=lh["chord_max"], rh_span_max=rh["span_max"],
                lh_span_max=lh["span_max"], rh_pitch_max=rh["pitch_max"], lh_pitch_min=lh["pitch_min"],
                rh_ioi_min=rh["ioi_min"], lh_ioi_min=lh["ioi_min"], peak_nps=peak, black=black)
    rows = []
    for k, (p10, p50, p90) in ref.items():
        v = vals[k]
        rows.append((k, v, p10, p50, p90, p10 - 1e-9 <= v <= p90 + 1e-9))
    return rows


def _lv_crop(records, tc, start_bar, n_bars):
    """Recorta a [start_bar, start_bar+n_bars) conservando los ticks originales
    (el desplazamiento a 0 se hace al exportar, ver _lv_export)."""
    t0 = tc.bar_range_ticks(start_bar)[0]
    t1 = tc.bar_range_ticks(start_bar + n_bars)[0]
    out = []
    for r in records:
        n = r.note
        if t0 <= n.start < t1:
            n.end = min(n.end, t1)
            out.append(r)
    return out, t0, t1


def _lv_shift_map(m, shift):
    if not shift:
        return list(m)
    before = [e for e in m if e[0] <= shift]
    after = [e for e in m if e[0] > shift]
    out = [(0,) + tuple(before[-1][1:])] if before else []
    out += [(e[0] - shift,) + tuple(e[1:]) for e in after]
    return out or list(m)[:1]


def _lv_export(records, mid, out_path, shift=0):
    import dataclasses as _dc
    if shift:
        recs = _lv_clone(records)
        for r in recs:
            r.note.start -= shift
            r.note.end -= shift
    else:
        recs = records
    export_grade_midi(recs, mid.tpb, out_path, _lv_shift_map(mid.tempo_map, shift),
                      _lv_shift_map(mid.timesig_map, shift))


def level_simplify(midi_path, levels, target_grade=None, floor_level="ursatz", split=60,
                   transpose=False, auto_meter=True, excerpt=None, excerpt_start=None,
                   use_fallback=True, max_transform_passes=8):
    """Deriva una version por nivel. `levels`: lista de beginner/intermediate/advanced.
    `target_grade`: si se da, sustituye el tope de grado del perfil.
    `excerpt`: None | 'auto' | nº de compases (extracto contiguo, como hacen la
    mayoria de versiones beginner reales). `transpose`: opt-in (en el corpus la
    transposicion automatica coincide menos con la real que no transponer)."""
    import inspect as _inspect
    params = _inspect.signature(reduce_graded).parameters
    kw = dict(floor_level=floor_level, split=split)
    if "pre_simplify" in params:
        kw["pre_simplify"] = True
    if "auto_meter" in params:
        kw["auto_meter"] = auto_meter
    if "auto_transpose" in params:
        kw["auto_transpose"] = bool(transpose)
    # grado 8 = nada que eliminar: nos da la superficie completa con roles/pesos
    result = reduce_graded(midi_path, [8], **kw)
    tc, mid = result["tc"], result["mid"]
    surface = result["level_snapshots"][8]
    n_original = len(surface)

    out_levels = {}
    for lv in [resolve_level(x) for x in levels]:
        prof = LEVEL_PROFILES[lv]
        shift, ex_info = 0, None
        recs = _lv_clone(surface)
        if excerpt:
            nb = max(1, result["n_bars"])
            first = excerpt_start or min((r.bar for r in recs), default=1)
            if excerpt == "auto":
                frac = prof.get("excerpt_frac")
                n_ex = nb if not frac else int(max(prof["excerpt_min"], min(prof["excerpt_max"], round(nb * frac))))
            else:
                n_ex = int(excerpt)
            if n_ex < nb - first + 1:
                recs, t0, t1 = _lv_crop(recs, tc, first, n_ex)
                shift = t0
                ex_info = (first, first + n_ex - 1)
        stats = {}
        derived, stats = derive_level_records(recs, tc, lv, stats)
        tgt = target_grade if target_grade else prof["target_grade"]
        rh = [r.note for r in derived if r.hand == "rh"]
        lh = [r.note for r in derived if r.hand == "lh"]
        grade, _ = whole_piece_grade(rh, lh, tc) if derived else (1, 0.0)
        method = f"nivel:{lv}"
        if grade > tgt and use_fallback and derived:
            reduced, g2, ok, steps = apply_grid_fallback_until_target(derived, tc, mid.tpb, tgt)
            derived, grade = reduced, g2
            method += "+rejilla" if ok else f"+rejilla (limite tras {steps} peldaños)"
        out_levels[lv] = LevelResult(tgt, grade, method, len(derived), n_original, derived)
        out_levels[lv].stats = stats
        out_levels[lv].shift = shift
        out_levels[lv].excerpt = ex_info
    return {"mid": mid, "tc": tc, "levels": out_levels, "result": result,
            "shift": 0, "excerpt": None}


def print_level_report(midi_path, out):
    tc = out["tc"]
    print(f"\n{'═' * 78}\n  NIVELES DERIVADOS — {midi_path}\n{'═' * 78}")
    print(f"  grado original estimado: {out['result']['grade_before_piece']}/8")
    for lv, res in out["levels"].items():
        pct = 100.0 * res.n_notes / max(1, res.n_notes_original)
        flag = "" if res.achieved_grade <= res.target_grade else "  [AVISO: grado por encima del tope]"
        ex = getattr(res, "excerpt", None)
        if ex:
            print(f"\n  [{lv}] extracto: compases {ex[0]}-{ex[1]}")
        print(f"\n  {lv}: grado {res.achieved_grade}/8 (tope {res.target_grade})  notas={res.n_notes}/{res.n_notes_original} ({pct:.0f}%)  metodo={res.method}{flag}")
        s = getattr(res, "stats", {})
        if s:
            print("     " + "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in s.items()))
        rows = level_profile_report(res.records, tc, lv)
        ok = sum(1 for r in rows if r[5])
        print(f"     perfil real del nivel (p10-p90 del corpus): {ok}/{len(rows)} rasgos dentro")
        for k, v, p10, p50, p90, good in rows:
            print(f"       {'✔' if good else '✘'} {k:13s} {v:7.2f}   [{p10:g} – {p90:g}]  (mediana {p50:g})")
    print(f"{'═' * 78}\n")


def add_level_arguments(ap):
    g = ap.add_argument_group("derivacion por nivel (v5)")
    g.add_argument("--level", nargs="+", metavar="L",
                   help="deriva versiones beginner / intermediate / advanced con el perfil aprendido del "
                        "corpus (en vez de --target-grade). Salida: <nombre>_<nivel>.mid")
    g.add_argument("--excerpt", metavar="N|auto",
                   help="[con --level] recorta un extracto contiguo: nº de compases o 'auto' (beginner "
                        "≈40%% de la pieza, 8-32 compases; los demas niveles no recortan)")
    g.add_argument("--excerpt-start", type=int, default=None, metavar="BAR",
                   help="[con --excerpt] compas inicial del extracto (defecto: primer compas con notas)")
    g.add_argument("--legacy", action="store_true",
                   help="usar el motor clasico tambien para --target-grade 1..5 (por defecto esos grados se "
                        "derivan con el perfil de nivel: 1-3 -> beginner, 4-5 -> intermediate; el motor "
                        "clasico solo alcanzaba grado 3 en el 2%% de las piezas del corpus)")
    g.add_argument("--transpose", action="store_true",
                   help="transportar a la tonalidad con menos teclas negras (OPT-IN desde v5: en el corpus "
                        "coincide menos con la transposicion real que no transponer)")
    return g


def level_main(args):
    out = level_simplify(args.midi, args.level, target_grade=(args.target_grade[0] if getattr(args, "target_grade", None) else None),
                         floor_level=args.floor_level, split=args.split, transpose=getattr(args, "transpose", False),
                         auto_meter=not getattr(args, "no_meter_detect", False),
                         excerpt=(int(args.excerpt) if args.excerpt and str(args.excerpt).isdigit() else args.excerpt),
                         excerpt_start=args.excerpt_start)
    print_level_report(args.midi, out)
    outdir = Path(args.outdir) if args.outdir else Path(args.midi).parent
    outdir.mkdir(parents=True, exist_ok=True)
    stem = Path(args.midi).stem
    print("  Ficheros generados:")
    for lv, res in out["levels"].items():
        p = outdir / f"{stem}_{lv}.mid"
        _lv_export(res.records, out["mid"], str(p), getattr(res, "shift", 0))
        print(f"    · {p}  ({res.method})")
    print()
    return 0


def level_for_grade(t):
    return "beginner" if t <= 3 else ("intermediate" if t <= 5 else "advanced")


def grade_main(args, grades):
    """--target-grade bajos (<=5) via perfil de nivel; salida <nombre>_grade<N>.mid."""
    outdir = Path(args.outdir) if args.outdir else Path(args.midi).parent
    outdir.mkdir(parents=True, exist_ok=True)
    stem = Path(args.midi).stem
    print("  [v5] --target-grade <= 5 derivado con perfil de nivel (usa --legacy para el motor clasico)")
    for t in sorted(set(grades), reverse=True):
        lv = level_for_grade(t)
        out = level_simplify(args.midi, [lv], target_grade=t, floor_level=args.floor_level, split=args.split,
                             transpose=getattr(args, "transpose", False),
                             auto_meter=not getattr(args, "no_meter_detect", False))
        print_level_report(args.midi, out)
        res = out["levels"][lv]
        p = outdir / f"{stem}_grade{t}.mid"
        _lv_export(res.records, out["mid"], str(p), getattr(res, "shift", 0))
        print(f"    · {p}  (grado {res.achieved_grade}/8; {res.method})")
    return 0


def main():
    ap = argparse.ArgumentParser(
        prog="piano_simplifier.py",
        description="Simplifica un MIDI de piano a un nivel de dificultad pedagogica pedido: "
                     "sustitucion armonica/melodica + optimizador adaptativo de transformaciones "
                     "(registro/textura/ritmica/aditivas) + rejilla garantizada como ultimo recurso, "
                     "con opcion de proteger (tal cual) o suavizar (mas fiel al original, algo mas "
                     "tocable) compases concretos — util para clímax u otros pasajes densos que la "
                     "rejilla distorsiona mas de la cuenta.")
    ap.add_argument("midi")
    ap.add_argument("--target-grade", type=int, nargs="+", required=False)
    ap.add_argument("--floor-level", default="ursatz")
    ap.add_argument("--split", type=int, default=60)
    ap.add_argument("--outdir")
    ap.add_argument("--no-transforms", action="store_true",
                     help="desactiva TODA la capa hibrida (pre-pasada armonica/melodica + "
                          "optimizador de transformaciones): replica el motor estructural puro "
                          "(suelo+greedy+rejilla)")
    ap.add_argument("--no-additive", action="store_true",
                     help="el optimizador no probara add_connective_notes (solo tecnicas que "
                          "nunca añaden notas)")
    ap.add_argument("--max-transform-passes", type=int, default=8,
                     help="numero maximo de pasadas del bucle de aceptacion adaptativa (def. 8)")
    ap.add_argument("--protect-bars", type=int, nargs="+",
                     help="[OPCION A: excepcion] compas(es) que se dejan EXACTAMENTE como en el "
                          "original (numeracion interna, la misma que devuelve --report-bars) y se "
                          "excluyen del calculo de grado. Combinable con --soften-bars (compases "
                          "distintos).")
    ap.add_argument("--soften-bars", type=int, nargs="+",
                     help="[OPCION B: suavizado] compas(es) que se simplifican con criterio mas "
                          "estricto que el resto (voicing/saltos/espaciado de ataques) en vez de "
                          "pasar por la rejilla de respaldo, para sonar mas parecido al original. "
                          "Cuentan en el calculo de grado (no son una excepcion). Combinable con "
                          "--protect-bars (compases distintos).")
    ap.add_argument("--soften-span", type=int, default=10,
                     help="[solo --soften-bars] extension maxima (semitonos) tras close_voicings "
                          "dentro de los compases suavizados (def. 10)")
    ap.add_argument("--soften-leap", type=int, default=7,
                     help="[solo --soften-bars] salto maximo (semitonos) tras reduce_melodic_leaps "
                          "dentro de los compases suavizados (def. 7)")
    ap.add_argument("--soften-stretch", type=float, default=1.25,
                     help="[solo --soften-bars] factor de separacion entre ataques consecutivos "
                          "dentro de los compases suavizados (def. 1.25 = 25%% mas espacio)")
    ap.add_argument("--no-meter-detect", action="store_true",
                     help="[v4] no corregir el metro declarado en el MIDI aunque el perfil de "
                          "acentos indique otro (p.ej. un vals en 3/4 exportado como 4/4)")
    ap.add_argument("--no-transpose", action="store_true",
                     help="sin efecto desde v5: no transportar ya es el defecto")
    ap.add_argument("--no-protect-melody", action="store_true",
                     help="[v4] permitir que greedy/rejilla eliminen notas de la linea melodica "
                          "(comportamiento v3; necesario si se piden grados muy bajos a toda costa)")
    ap.add_argument("--no-retexture", action="store_true",
                     help="[v4] no regenerar la mano izquierda como patron de acompañamiento "
                          "regular ni adelgazar la MD a la melodia")
    ap.add_argument("--retexture-max-grade", type=int, default=6,
                     help="[v4] target-grade maximo al que se aplica el retexturizado (def. 6; "
                          "por encima se respeta la textura original)")
    ap.add_argument("--max-voices-per-chord", type=int, default=None, metavar="N",
                     help="adelgaza cada bloque de acorde de una mano a N voces como paso previo al "
                          "greedy (uniforme para todos los --target-grade). Util cuando la dificultad "
                          "viene de acordes en bloque densos y el grado pedido no se alcanza")
    ap.add_argument("--report-bars", action="store_true",
                     help="solo imprime el grado por compas (util para localizar clímax o pasajes "
                          "problematicos) y sale")
    add_level_arguments(ap)
    args = ap.parse_args()
    if args.level:
        return level_main(args)
    _solo_clasico = [n for n in ("protect_bars", "soften_bars", "max_voices_per_chord", "no_retexture")
                     if getattr(args, n, None)]
    if args.target_grade and _solo_clasico and not args.legacy:
        print("  [aviso] se usa el motor clasico: " +
              ", ".join("--" + n.replace("_", "-") for n in _solo_clasico) + " no existe en el perfil de nivel")
        args.legacy = True
    if args.target_grade and not getattr(args, 'legacy', False) and not getattr(args, 'report_bars', False):
        _low = [t for t in args.target_grade if 1 <= t <= 5]
        if _low:
            grade_main(args, _low)
            args.target_grade = [t for t in args.target_grade if t not in _low]
            if not args.target_grade:
                return 0
    if not args.target_grade and not getattr(args, 'schenker_sequence', None):
        ap.error('hace falta --target-grade N [N ...] o --level L [L ...]')

    if args.report_bars:
        for b, g in grade_bars(args.midi, split=args.split):
            print(f"  compas {b}: grado {g}/8")
        return 0

    for g in args.target_grade:
        if not (1 <= g <= 8):
            print(f"[ERROR] --target-grade debe estar entre 1 y 8 (recibido: {g})", file=sys.stderr)
            return 1

    out = combined_simplify(args.midi, args.target_grade, floor_level=args.floor_level, split=args.split,
                             use_transforms=not args.no_transforms,
                             allow_added_notes=not args.no_additive,
                             max_transform_passes=args.max_transform_passes,
                             protect_bars=args.protect_bars, soften_bars=args.soften_bars,
                             soften_span=args.soften_span, soften_leap=args.soften_leap,
                             soften_stretch=args.soften_stretch,
                             auto_meter=not args.no_meter_detect,
                             auto_transpose=args.transpose,
                             protect_melody=not args.no_protect_melody,
                             retexture=not args.no_retexture,
                             retexture_max_grade=args.retexture_max_grade,
                             max_voices_per_chord=args.max_voices_per_chord)
    print_combined_report(args.midi, out)

    outdir = Path(args.outdir) if args.outdir else Path(args.midi).parent
    outdir.mkdir(parents=True, exist_ok=True)
    stem = Path(args.midi).stem
    mid = out["mid"]
    print("  Ficheros generados:")
    for t in sorted(out["levels"], reverse=True):
        lv = out["levels"][t]
        out_path = outdir / f"{stem}_grade{t}.mid"
        export_grade_midi(lv.records, mid.tpb, str(out_path), mid.tempo_map, mid.timesig_map)
        print(f"    · {out_path}  ({lv.method})")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
