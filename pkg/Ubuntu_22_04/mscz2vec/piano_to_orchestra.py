r"""
piano_to_orchestra.py — Piano To Orchestra: piano MIDI → MIDI orquestal
completo, autónomo, sin dependencias
(versión 2.3).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
PROPÓSITO:
─────────
Recibe un MIDI de piano (melodía + armonía, 1 o 2 pistas) y genera
directamente un MIDI orquestal completo con instrumentos reales,
keyswitches, CC1/CC11 y percusión. No requiere orchestrator.py.

PIPELINE INTERNO:
────────────────
piano.mid
  → MIDILoader                Carga notas, tempo, ticks_per_beat; hash MD5
  → MelodyExtractor           Separa melodía / bajo / voces interiores
  → HarmonicAnalyzer          Tonalidad, secciones, acordes, tensión
  → VoicingEngine             4 voces SATB por sección (3 backends)
  → CounterpointEngine        Contrapunto real nota-a-nota
  → TrackSplitter             Pistas Melody / Counterpoint / Acc / Bass
  → EmotionalProfile          Perfil emocional por sección (--caracter)
  → InstrumentAssigner        Instrumentos, KS, CC1/CC11, percusión
  → build_contrasting_orchs   Orquestaciones contrastantes (--review)
  → (HumanReviewLoop)         Exporta MIDIs por candidato, pide elección
  → FingerprintGenerator      JSON por sección (orchestrator.py compatible)

MÓDULOS:
────────

MelodyExtractor
  · Notas solas: decisión puramente posicional (encima/debajo de mediana)
    sin umbral de score — evita pérdida de corcheas en beats débiles
  · Notas simultáneas: puntuación por 5 factores:
      continuidad de contorno, peso métrico, velocidad relativa,
      duración (pedal ≠ melodía), posición en el cluster
  · Bajo: siempre la nota más grave de cada instante
  · Inner: resto → pista Accompaniment

HarmonicAnalyzer
  · Tonalidad: Krumhansl-Schmuckler (perfiles mayor/menor)
  · Secciones: distancia coseno entre vectores chroma, suavizado
    gaussiano + find_peaks; --sections N; --min-bars N;
    cortes alineados al compás más cercano
  · Acorde: template matching, 13 tipos
  · Tensión: 16 puntos — grado funcional + disonancia + registro + densidad
  · Arco emocional: neutral / rise / fall / arch / high

VoicingEngine — tres backends + modo contrastante
  rules    Rimski-Kórsakov: bajo-tenor ≥ 8ª, tenor-alto ≥ 4ª,
           alto-soprano ≥ 2ª; scoring por consonancias
  greedy   Construcción voraz voz a voz; tensión alta → registro agudo
  ml       Candidatos rankeados por GradientBoostingClassifier
  generate_contrasting()  N voicings perceptualmente distintos por
           registro, apertura y textura

CounterpointEngine — primera especie adaptada
  · Movimiento contrario (prioridad máxima), sin quintas/octavas paralelas
  · Resolución de la sensible → tónica
  · Preferencia por terceras y sextas; rango F3–D5 (MIDI 53–74)

EmotionalProfile — sistema de caracteres emocionales
  12 perfiles cubriendo los 4 cuadrantes energía×valencia:
    Energía alta / Valencia positiva:  épico, heroico, festivo
    Energía alta / Valencia negativa:  agresivo, tenso, urgente
    Energía baja / Valencia positiva:  romántico, lírico, sereno
    Energía baja / Valencia negativa:  nostálgico, melancólico, lúgubre
  Cada perfil es un vector de 10 dimensiones:
    register, density, texture, dynamics, melody_family, percussion,
    spread, humanize, mode_sens, tempo_sens
  Operaciones:
    blend(other, weight)   Interpola dimensiones continuas;
                           tabla TEXTURE_BLEND para dimensiones categóricas
    adapt(section, bpm)    Modula según modo (mayor/menor via mode_sens),
                           tempo (via tempo_sens), tensión y arco
    to_orchestration()     Convierte a template + texture + CC1 + humanize
  Especificación en CLI (--caracter):
    nostálgico                           → toda la pieza
    nostálgico:0.7,épico:0.3            → mezcla ponderada
    A:nostálgico,B:épico,C:romántico    → por sección
    A:nostálgico:0.6+épico:0.4,B:sereno → sección + mezcla

InstrumentAssigner — orquestación autónoma
  · Plantillas: strings_only / chamber / full
  · Rangos idiomáticos + sweet spot; fit_to_range transpone por octavas
  · Filtros de sección semánticos: first/last/outer/middle/
    high_tension/peak — resueltos dinámicamente
  · Articulación por duración/tensión/rol/familia:
      strings: legato/sustain/spiccato/pizzicato/tremolo/portato
      winds:   legato/sustain/portato/staccato
      brass:   legato/marcato_l/marcato_s/sustain/staccato
  · KS libraries: nucleus / metropolis / generic
  · CC1: modulado desde tension_curve ± dynamics_cc1_base del perfil
    emocional; suavizado ±15/step; actualización cada corchea
  · CC11: swell en notas ≥ 1.5 beats
  · Percusión: timbal en tónica/dominante, bombo, platos, tam-tam
    según arco emocional; openness activa tam-tam
  · Humanize: micro-jitter configurable (default 0.1)
  · dynamics_cc1_base: override de dinámica base desde EmotionalProfile

build_contrasting_orchestrations() — modo revisión
  N orquestaciones genuinamente distintas variando: plantilla,
  instrumento de melodía, textura de acompañamiento, registro.
  Decisiones contextuales: strings_only cuando tensión < 0.50 o
  sección corta; acompañamiento cuando un viento conduce (pizzicato en
  baja tensión → portato → legato/tremolo en tensión alta).
  section_index rota el pool para variedad entre secciones similares.

HumanReviewLoop — revisión por escucha
  · Exporta por candidato: acorde arpegiado y sección orquestada
  · Cada candidato tiene su propia orquestación contrastante
  · Opciones: 1/2/= empate/s saltar
  · Guarda en preferences.jsonl con contexto completo

PreferenceTrainer
  · GradientBoostingClassifier + StandardScaler → voicing_ranker.pkl
  · --stats: distribución de tonalidades, arcos, índices elegidos

FingerprintGenerator — orchestrator.py compatible
  meta, tension_curve, tension_curve_full, entry, exit, stitching_hints

ARCHIVOS GENERADOS:
──────────────────
  BASE.mid                            MIDI orquestal final
  BASE_voices.mid                     Voces separadas (con --split)
  BASE.secA.fingerprint.json          Fingerprint por sección
  review_midis/sec{L}_{N}_acorde.mid      Acorde para escucha
  review_midis/sec{L}_{N}_orquestado.mid  Sección orquestada
  preferences.jsonl                   Preferencias acumuladas
  voicing_ranker.pkl                  Modelo ML (model + scaler)

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
OPCIONES COMPLETAS:
  ──────────────────

  Entrada / salida
    midi                  MIDI de piano de entrada (posicional)
    --output  BASE        Nombre base de salida (default: <input>_orch)
    --split               Exportar MIDI de voces separadas
    --fingerprints        Exportar fingerprints JSON por sección

  Análisis
    --sections  N|auto    Número exacto de secciones (default: auto)
    --min-bars  N         Mínimo de compases por sección (default: 2)
    --debug               Análisis armónico detallado por sección
    --verbose             Voicings, conteos de notas, transposiciones

  Voicing
    --voicing  rules|greedy|ml   Backend (default: rules)
    --candidates  N       Candidatos en revisión (default: 2)
    --model    FILE        Modelo ML (default: voicing_ranker.pkl)
    --prefs    FILE        Preferencias (default: preferences.jsonl)

  Orquestación
    --template  X         strings_only | chamber | full (default: chamber)
    --library   X         nucleus | metropolis | generic (default: nucleus)
    --no-perc             Sin percusión orquestal
    --no-ks               Sin keyswitches
    --no-cc               Sin CC1/CC11
    --humanize  F         Micro-jitter 0.0–1.0 (default: 0.1)

  Perfil emocional
    --caracter  SPEC      Perfil emocional de orquestación. Formatos:
                          nostálgico                  (toda la pieza)
                          nostálgico:0.7,épico:0.3   (mezcla ponderada)
                          A:nostálgico,B:épico        (por sección)
                          A:nos:0.6+épi:0.4,B:sereno (sección + mezcla)
                Perfiles: épico heroico festivo agresivo tenso urgente
                          romántico lírico sereno nostálgico melancólico
                          lúgubre

  Revisión por escucha
    --review              Activar revisión por escucha
    --review-dir  DIR     Directorio de MIDIs (default: ./review_midis)
    --soundfont   FILE    .sf2 para mostrar comandos timidity
    --no-chord            No exportar acorde solo
    --no-orch-preview     No exportar sección orquestada
    --no-strings-only     Excluir strings_only de candidatos

  ML y preferencias
    --train               Entrenar ranker ML y salir
    --stats               Estadísticas de preferencias y salir

── Otras opciones del parser ──
  --transition-beats TRANSITION_BEATS
                              Suaviza el CC1 (expresión) y vel_scale en los
                              bordes de sección con una rampa lineal de N
                              beats hacia/desde el carácter vecino. 0 = corte
                              duro (default, transición fuerte/contrastante).
                              Ej: --transition-beats 4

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
midi               file  io=in ext=mid  # MIDI de piano de entrada
--voicing          enum  default=rules values=rules|greedy|ml  # Backend de voicing
--candidates       int   default=1 min=0  # Candidatos por sección para revisión
--review           bool  default=false  # Revisión humana interactiva de candidatos
--sections         str   default=auto  # Número exacto de secciones
--min-bars         int   default=2 min=0 unit=compases  # Mínimo de compases por sección
--template         enum  default=chamber values=strings_only|chamber|full  # Plantilla orquestal
--library          enum  default=nucleus values=nucleus|metropolis|generic  # Library de samples /…
--no-perc          bool  default=false  # Sin percusión orquestal
--no-ks            bool  default=false  # Sin keyswitches
--no-cc            bool  default=false  # Sin CC1/CC11
--humanize         float default=0.1 min=0.0 max=1.0 typical=0..1  # Micro-jitter de timing 0.0–1.0
--output           file  io=out  # Nombre base de salida
--split            bool  default=false  # Exportar también el MIDI de voces (Melody/CP/Acc/Bass)
--fingerprints     bool  default=false  # Exportar fingerprints JSON por sección
--prefs            str   default=preferences.jsonl
--model            file  default=voicing_ranker.pkl io=in ext=pkl
--train            bool  default=false  # Entrenar ranker ML y salir
--stats            bool  default=false  # Mostrar estadísticas de preferencias y salir
--caracter         str
--transition-beats float default=0.0 unit=tiempos  # Suaviza el CC1 (expresión) y vel_scale en los…
--review-dir       dir   io=in  # Directorio para MIDIs de revisión
--soundfont        file  io=in  # Ruta al .sf2 para mostrar comandos timidity
--no-chord         bool  default=false  # No exportar MIDI del acorde solo en revisión
--no-orch-preview  bool  default=false  # No exportar MIDI orquestado por sección en revisión
--no-strings-only  bool  default=false  # Excluir strings_only de los candidatos de revisión
--debug            bool  default=false
--verbose          bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  ───────────────

  ① Básico:
       python piano_to_orchestra.py pieza.mid

  ② Con perfil emocional — toda la pieza:
       python piano_to_orchestra.py pieza.mid --caracter romántico
       python piano_to_orchestra.py pieza.mid --caracter épico
       python piano_to_orchestra.py pieza.mid --caracter lúgubre

  ③ Mezcla de perfiles (coma o + como separador):
       python piano_to_orchestra.py pieza.mid \
           --caracter "nostálgico:0.7,épico:0.3"

  ④ Perfil distinto por sección:
       python piano_to_orchestra.py pieza.mid \
           --caracter "A:nostálgico,B:épico,C:romántico"

  ⑤ Sección con mezcla + sección simple:
       python piano_to_orchestra.py pieza.mid \
           --caracter "A:nostálgico:0.6+épico:0.4,B:sereno"

  ⑥ Experimentar comparando perfiles:
       for c in épico romántico nostálgico agresivo lúgubre festivo; do
           python piano_to_orchestra.py pieza.mid --caracter $c --output $c
       done

  ⑦ Revisión por escucha — candidatos contrastantes:
       python piano_to_orchestra.py pieza.mid --review --candidates 2 \
           --soundfont ~/sf2/timbres_of_heaven.sf2

  ⑧ Perfil emocional + revisión combinados:
       python piano_to_orchestra.py pieza.mid --caracter romántico \
           --review --candidates 2

  ⑨ Orquesta completa, greedy, 5 secciones:
       python piano_to_orchestra.py pieza.mid \
           --template full --voicing greedy --sections 5

  ⑩ Debug: inspeccionar análisis armónico:
       python piano_to_orchestra.py pieza.mid --debug --verbose

  ⑪ Exportar voces separadas y fingerprints:
       python piano_to_orchestra.py pieza.mid --split --fingerprints

  ⑫ Entrenar ranker ML, usarlo, ver estadísticas:
       python piano_to_orchestra.py --train
       python piano_to_orchestra.py pieza.mid --voicing ml
       python piano_to_orchestra.py --stats

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
  pip install mido numpy scipy scikit-learn
    mido          lectura/escritura MIDI (obligatoria)
    numpy         álgebra lineal, estadística (obligatoria)
    scipy         detección de secciones (opcional)
    scikit-learn  backend ml (opcional)
"""

import sys
import os
import json
import math
import argparse
import random
import copy
import hashlib
import subprocess
import pickle
from pathlib import Path
from collections import defaultdict, Counter
from datetime import datetime

try:
    import mido
    from mido import MidiFile, MidiTrack, Message, MetaMessage
except ImportError:
    print("ERROR: pip install mido"); sys.exit(1)

try:
    import numpy as np
except ImportError:
    print("ERROR: pip install numpy"); sys.exit(1)

try:
    from scipy.signal import find_peaks
    from scipy.ndimage import gaussian_filter1d
    SCIPY_OK = True
except ImportError:
    SCIPY_OK = False

try:
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.preprocessing import StandardScaler
    SKLEARN_OK = True
except ImportError:
    SKLEARN_OK = False


# ══════════════════════════════════════════════════════════════════════════════
#  CONSTANTES
# ══════════════════════════════════════════════════════════════════════════════

NOTE_NAMES  = ['C','C#','D','D#','E','F','F#','G','G#','A','A#','B']
ENHARMONICS = {'Db':'C#','Eb':'D#','Fb':'E','Gb':'F#','Ab':'G#','Bb':'A#','Cb':'B'}

# Plantillas de acordes: (nombre, intervalos desde raíz)
CHORD_TEMPLATES = [
    ('maj',    [0, 4, 7]),
    ('min',    [0, 3, 7]),
    ('dim',    [0, 3, 6]),
    ('aug',    [0, 4, 8]),
    ('maj7',   [0, 4, 7, 11]),
    ('min7',   [0, 3, 7, 10]),
    ('dom7',   [0, 4, 7, 10]),
    ('dim7',   [0, 3, 6, 9]),
    ('hdim7',  [0, 3, 6, 10]),
    ('sus4',   [0, 5, 7]),
    ('sus2',   [0, 2, 7]),
    ('maj6',   [0, 4, 7, 9]),
    ('min6',   [0, 3, 7, 9]),
]

# Tonalidades y sus grados (para análisis funcional)
MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]  # natural

# Tensión por grado en tonalidad mayor (0=tónica, 6=sensible)
DEGREE_TENSION = {
    0: 0.0,   # I
    1: 0.6,   # II
    2: 0.4,   # III
    3: 0.3,   # IV
    4: 0.8,   # V
    5: 0.3,   # VI
    6: 0.9,   # VII
}

# Tensión por tipo de acorde
CHORD_TENSION = {
    'maj': 0.1, 'min': 0.2, 'dim': 0.7, 'aug': 0.6,
    'maj7': 0.2, 'min7': 0.3, 'dom7': 0.6,
    'dim7': 0.8, 'hdim7': 0.7,
    'sus4': 0.4, 'sus2': 0.3,
    'maj6': 0.2, 'min6': 0.4,
}

# Intervalos consonantes / disonantes
CONSONANCES = {0, 3, 4, 5, 7, 8, 9}   # unísono, 3ª, 4ª, 5ª, 6ª, 8ª
DISSONANCES = {1, 2, 6, 10, 11}         # 2ª, 7ª, tritono

# Reglas de espaciado mínimo entre voces (semitones) según registro
# Rimski-Kórsakov: graves más separados, agudos más juntos
MIN_SPACING = {
    'bass_tenor':  12,   # Entre bajo y tenor: al menos octava
    'tenor_alto':   5,   # Entre tenor y alto: al menos cuarta
    'alto_soprano': 2,   # Entre alto y soprano: al menos segunda
}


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
#  MIDI LOADER
# ══════════════════════════════════════════════════════════════════════════════

class _Tempo(int):
    """Tempo inicial (us/beat) que además lleva el mapa completo [(tick, tempo)]."""
    def __new__(cls, changes):
        changes = sorted(changes, key=lambda c: c[0])
        if not changes or changes[0][0] > 0:
            changes.insert(0, (0, 500000))
        self = int.__new__(cls, [t for k, t in changes if k == 0][-1])
        self.changes = changes
        return self


def _write_tempo_and_markers(track, tempo, sections):
    events = [(k, 0, MetaMessage('set_tempo', tempo=int(t)))
              for k, t in getattr(tempo, 'changes', [(0, tempo)])]
    events += [(sec['start_tick'], 1, MetaMessage('marker', text=f"[{sec['label']}]"))
               for sec in sections]
    prev = 0
    for tick, _, msg in sorted(events, key=lambda e: (e[0], e[1])):
        track.append(msg.copy(time=tick - prev))
        prev = tick


class MIDILoader:
    """Carga un MIDI de piano y separa notas por mano/pista."""

    def __init__(self, path, verbose=False):
        self.path    = path
        self.verbose = verbose
        self.mid     = MidiFile(path)
        self.tpb     = self.mid.ticks_per_beat
        self.tempo   = 500000  # 120 BPM default

    def load(self):
        """
        Devuelve:
          all_notes: [(abs_tick, pitch, dur_ticks, vel, track_idx), ...]
          tempo: microsegundos por beat
          tpb: ticks per beat
        """
        all_notes = []
        tempos = []

        for ti, track in enumerate(self.mid.tracks):
            abs_tick = 0
            note_ons = {}
            for msg in track:
                abs_tick += msg.time
                if msg.type == 'set_tempo':
                    tempos.append((abs_tick, msg.tempo))
                elif msg.type == 'note_on' and msg.velocity > 0:
                    note_ons[msg.note] = (abs_tick, msg.velocity)
                elif msg.type == 'note_off' or (msg.type == 'note_on' and msg.velocity == 0):
                    if msg.note in note_ons:
                        t_on, vel = note_ons.pop(msg.note)
                        dur = abs_tick - t_on
                        if dur > 0:
                            all_notes.append((t_on, msg.note, dur, vel, ti))

        all_notes.sort(key=lambda x: x[0])
        self.tempo = _Tempo(tempos)

        if self.verbose:
            pitches = [n[1] for n in all_notes]
            print(f"  Cargadas {len(all_notes)} notas | "
                  f"rango: {NOTE_NAMES[min(pitches)%12]}{min(pitches)//12-1} – "
                  f"{NOTE_NAMES[max(pitches)%12]}{max(pitches)//12-1}")

        return all_notes, self.tempo, self.tpb

    def midi_hash(self):
        with open(self.path, 'rb') as f:
            return hashlib.md5(f.read()).hexdigest()[:12]


# ══════════════════════════════════════════════════════════════════════════════
#  MELODY EXTRACTOR  (mejora A)
#  Separación melodía/bajo por análisis de contorno melódico real.
#
#  Criterios para identificar la melodía:
#    1. Nota más aguda en cada instante (base)
#    2. Continuidad de contorno: penaliza saltos bruscos entre candidatos
#    3. Inter-Onset Interval (IOI): la melodía tiende a tener IOI más cortos
#       (más activa) o duración coherente, no notas pedal largas en el agudo
#    4. Peso métrico: notas en tiempos fuertes (pulso) ponderan más
#    5. Bajo: nota más grave en cada instante, con continuidad propia
# ══════════════════════════════════════════════════════════════════════════════

class MelodyExtractor:
    """
    Extrae melodía, bajo e interiores de un conjunto de notas simultáneas
    usando análisis de contorno melódico, IOI y peso métrico.
    """

    def __init__(self, tpb, beats_per_bar=4):
        self.tpb          = tpb
        self.beats_per_bar = beats_per_bar
        # Pesos métricos: tiempo 1 > tiempo 3 > tiempos 2,4 > subdivisiones
        self._beat_weights = {0: 1.0, 2: 0.7, 1: 0.4, 3: 0.4}

    def _metric_weight(self, abs_tick):
        """Peso métrico de un tick dentro del compás [0,1]."""
        beat_pos  = (abs_tick / self.tpb) % self.beats_per_bar
        beat_int  = int(beat_pos)
        sub_frac  = beat_pos - beat_int
        w = self._beat_weights.get(beat_int, 0.3)
        return w * (1.0 - sub_frac * 0.3)  # leve decaimiento dentro del tiempo

    def _ioi(self, notes_sorted):
        """
        Calcula el IOI (inter-onset interval) promedio de una lista de notas.
        Lista de (t, p, d, v, ti) ordenada por t.
        """
        if len(notes_sorted) < 2:
            return self.tpb * 4  # silencio largo → no es melodía activa
        iois = [notes_sorted[i+1][0] - notes_sorted[i][0]
                for i in range(len(notes_sorted)-1)]
        return float(np.mean(iois))

    def _contour_score(self, candidate_pitch, prev_pitch):
        """
        Penaliza saltos melódicos grandes (> octava) y bonifica grado conjunto.
        """
        if prev_pitch is None:
            return 1.0
        interval = abs(candidate_pitch - prev_pitch)
        if interval == 0:
            return 0.9   # unísono: repetición, aceptable
        elif interval <= 2:
            return 1.0   # grado conjunto: ideal
        elif interval <= 5:
            return 0.85  # tercera/cuarta
        elif interval <= 7:
            return 0.75  # quinta/sexta
        elif interval <= 12:
            return 0.55  # séptima/octava
        else:
            return 0.25  # salto grande: muy penalizado

    def extract(self, notes):
        """
        Separa notes en (melody, bass, inner).
        Cada grupo: lista de (abs_tick, pitch, dur, vel, track_idx).
        """
        if not notes:
            return [], [], []

        # Agrupar por onset (tick de ataque)
        time_groups = defaultdict(list)
        for n in notes:
            time_groups[n[0]].append(n)

        sorted_ticks = sorted(time_groups.keys())

        melody_notes = []
        bass_notes   = []
        inner_notes  = []

        prev_mel_pitch  = None
        prev_bass_pitch = None

        # Primera pasada: candidatos por grupo de tiempo
        for tick in sorted_ticks:
            group = sorted(time_groups[tick], key=lambda x: x[1])  # grave → agudo

            if len(group) == 1:
                n = group[0]
                # Nota sola: no hay competencia entre candidatos.
                # Decisión puramente posicional: encima de la mediana → melodía.
                # El contorno y peso métrico solo aplican cuando hay que elegir
                # entre notas simultáneas. Un score umbral aquí descarta
                # sistemáticamente las notas en beats débiles (mw bajo).
                all_pitches = [nn[1] for nn in notes]
                median_p    = np.median(all_pitches)
                if n[1] >= median_p:
                    melody_notes.append(n)
                    prev_mel_pitch = n[1]
                else:
                    bass_notes.append(n)
                    prev_bass_pitch = n[1]
                continue

            # Bajo: siempre la nota más grave
            bass_candidate = group[0]
            bass_notes.append(bass_candidate)
            if prev_bass_pitch is not None:
                # Continuidad de bajo: si el salto es > 2 octavas, re-anclar
                if abs(bass_candidate[1] - prev_bass_pitch) > 24:
                    prev_bass_pitch = bass_candidate[1]
            prev_bass_pitch = bass_candidate[1]

            # Melodía: escoger entre las notas agudas del grupo
            # Candidatos: todas las notas excepto el bajo
            upper = group[1:]  # ya ordenadas grave→agudo

            if len(upper) == 1:
                melody_notes.append(upper[0])
                prev_mel_pitch = upper[0][1]
                continue

            # Puntuar cada candidato agudo como melodía
            best_score  = -1
            best_note   = upper[-1]  # fallback: la más aguda

            for n in upper:
                pitch = n[1]
                vel   = n[3]
                dur   = n[2]

                # Factores
                mw      = self._metric_weight(tick)
                cscore  = self._contour_score(pitch, prev_mel_pitch)
                # Velocidad normalizada (la melodía suele sonar más fuerte)
                vel_norm = vel / 127.0
                # Duración: notas muy largas en el agudo son pedal, no melodía
                dur_beats = dur / self.tpb
                dur_score = 1.0 if dur_beats <= 2.0 else max(0.4, 1.0 - (dur_beats-2)*0.1)
                # Posición en el grupo: más aguda = más probable melodía
                pos_score = (upper.index(n) + 1) / len(upper)

                total = (cscore * 0.35 + mw * 0.25 + vel_norm * 0.20
                         + pos_score * 0.15 + dur_score * 0.05)

                if total > best_score:
                    best_score = total
                    best_note  = n

            melody_notes.append(best_note)
            prev_mel_pitch = best_note[1]

            # El resto → interiores
            for n in upper:
                if n is not best_note:
                    inner_notes.append(n)

        return melody_notes, bass_notes, inner_notes


# ══════════════════════════════════════════════════════════════════════════════
#  COUNTERPOINT ENGINE  (mejora B)
#  Genera una voz de contrapunto real para la pista Counterpoint.
#
#  Reglas implementadas:
#    1. Movimiento preferentemente contrario a la melodía
#    2. Evitar quintas y octavas paralelas con soprano
#    3. Resolver la sensible hacia la tónica cuando aparece
#    4. Preferir movimiento por grado conjunto (≤ 2 semitones)
#    5. Mantenerse en rango de alto (F3–D5, MIDI 53–74)
#    6. Notas siempre del acorde de la sección (consonancias armónicas)
# ══════════════════════════════════════════════════════════════════════════════

class CounterpointEngine:
    """
    Genera contrapunto de primera especie adaptado para voz de alto orquestal.
    Opera nota-a-nota sincronizado con la melodía.
    """

    ALTO_LO = 53   # F3
    ALTO_HI = 74   # D5

    # Intervalos prohibidos con soprano (clase de intervalo mod 12)
    PARALLEL_FORBIDDEN = {0, 7}   # octavas y quintas paralelas

    def __init__(self, tpb):
        self.tpb = tpb

    def _chord_pcs(self, section):
        """Clases de altura del acorde de la sección."""
        root      = section['chord_root']
        ctype     = section['chord_type']
        intervals = dict(CHORD_TEMPLATES).get(ctype, [0, 4, 7])
        return [(root + i) % 12 for i in intervals]

    def _scale_pcs(self, section):
        """Clases de altura de la escala de la sección."""
        root  = section['key_root']
        scale = MAJOR_SCALE if section['key_mode'] == 'major' else MINOR_SCALE
        return [(root + i) % 12 for i in scale]

    def _leading_tone(self, section):
        """Clase de altura de la sensible en la tonalidad."""
        root  = section['key_root']
        scale = MAJOR_SCALE if section['key_mode'] == 'major' else MINOR_SCALE
        # Sensible = 7º grado (índice 6 en escala mayor)
        return (root + scale[6]) % 12 if len(scale) > 6 else (root + 11) % 12

    def _tonic_pc(self, section):
        return section['key_root'] % 12

    def _candidates_for_tick(self, section, mel_pitch, prev_alto, prev_mel):
        """
        Genera lista de pitches candidatos para el alto en este instante.
        Ordena por coste (movimiento contrario, grado conjunto, consonancia).
        """
        chord_pcs = self._chord_pcs(section)
        scale_pcs = self._scale_pcs(section)
        leading   = self._leading_tone(section)
        tonic     = self._tonic_pc(section)

        # Movimiento de la melodía (si hay anterior)
        mel_direction = 0
        if prev_mel is not None:
            mel_direction = np.sign(mel_pitch - prev_mel)

        candidates = []
        for p in range(self.ALTO_LO, self.ALTO_HI + 1):
            pc = p % 12

            # Solo notas del acorde (o la escala si el acorde es pequeño)
            if pc not in chord_pcs and pc not in scale_pcs:
                continue

            cost = 0.0

            # 1. Movimiento contrario a melodía (deseable)
            if prev_alto is not None:
                alto_move = np.sign(p - prev_alto)
                if mel_direction != 0 and alto_move == -mel_direction:
                    cost -= 2.0   # contrario: muy bueno
                elif alto_move == 0:
                    cost -= 0.5   # nota tenida: aceptable
                elif alto_move == mel_direction:
                    cost += 1.5   # movimiento directo: malo

                # 2. Preferir grado conjunto
                interval = abs(p - prev_alto)
                if interval <= 2:
                    cost -= 1.0
                elif interval <= 4:
                    cost -= 0.3
                elif interval > 7:
                    cost += 1.0   # salto > quinta: penalizar

                # 3. Quintas/octavas paralelas con melodía
                if prev_mel is not None:
                    prev_interval = abs(prev_mel - prev_alto) % 12
                    curr_interval = abs(mel_pitch - p) % 12
                    if (prev_interval in self.PARALLEL_FORBIDDEN
                            and curr_interval == prev_interval
                            and alto_move == mel_direction):
                        cost += 5.0   # prohibido

            # 4. Resolver sensible hacia tónica
            if prev_alto is not None and (prev_alto % 12) == leading:
                if pc == tonic:
                    cost -= 3.0   # resolución correcta
                else:
                    cost += 2.0   # no resolver la sensible: malo

            # 5. Evitar unísono con melodía
            if p == mel_pitch:
                cost += 2.0

            # 6. Preferir terceras y sextas con soprano (consonancias agradables)
            iv = abs(mel_pitch - p) % 12
            if iv in {3, 4, 8, 9}:   # terceras y sextas
                cost -= 0.8
            elif iv in {0, 7}:         # octava/quinta: no tan interesante
                cost += 0.3

            # 7. Nota del acorde > nota de la escala
            if pc in chord_pcs:
                cost -= 0.5

            candidates.append((p, cost))

        candidates.sort(key=lambda x: x[1])
        return candidates

    def generate(self, melody_notes, section, s_tick, e_tick):
        """
        Genera notas de contrapunto sincronizadas con melody_notes.
        Devuelve lista de (abs_tick, pitch, dur_ticks, vel).
        """
        if not melody_notes:
            # Sin melodía: generar relleno armónico simple
            return self._harmonic_fill(section, s_tick, e_tick)

        result     = []
        prev_alto  = None
        prev_mel   = None

        for i, (t, mel_p, dur, vel, _) in enumerate(melody_notes):
            if t < s_tick or t >= e_tick:
                continue

            candidates = self._candidates_for_tick(section, mel_p, prev_alto, prev_mel)

            if not candidates:
                # Fallback: tercera por debajo de la melodía en el rango
                fb = max(self.ALTO_LO, min(self.ALTO_HI, mel_p - 4))
                chosen = fb
            else:
                chosen = candidates[0][0]

            # Dinámica: ligeramente más suave que la melodía
            alto_vel = max(40, int(vel * 0.80))

            result.append((t, chosen, dur, alto_vel))
            prev_alto = chosen
            prev_mel  = mel_p

        return result

    def _harmonic_fill(self, section, s_tick, e_tick):
        """Relleno armónico cuando no hay melodía de referencia."""
        chord_pcs = self._chord_pcs(section)
        tension   = section['tension_curve']['mean']
        # Elegir una nota del acorde en rango de alto
        target = 62  # D4 como centro
        best_p, best_d = target, 999
        for pc in chord_pcs:
            for oct in range(3, 6):
                p = (oct + 1) * 12 + pc
                if self.ALTO_LO <= p <= self.ALTO_HI and abs(p - target) < best_d:
                    best_d = abs(p - target)
                    best_p = p

        beats_per_note = 4 if tension < 0.5 else 2
        note_dur = int(beats_per_note * self.tpb)
        result   = []
        t = s_tick
        while t < e_tick:
            dur = min(note_dur, e_tick - t)
            result.append((t, best_p, dur, 60))
            t += note_dur
        return result


# ══════════════════════════════════════════════════════════════════════════════
#  HARMONIC ANALYZER
# ══════════════════════════════════════════════════════════════════════════════

class HarmonicAnalyzer:
    """
    Analiza un conjunto de notas MIDI y detecta:
      - Tonalidad global (tónica + modo)
      - Segmentos/secciones
      - Acorde por segmento
      - Curva de tensión
      - Melodía vs bajos
    """

    def __init__(self, notes, tpb, tempo, n_sections='auto', min_bars=2,
                 verbose=False, debug=False):
        self.notes      = notes   # [(abs_tick, pitch, dur, vel, ti), ...]
        self.tpb        = tpb
        self.tempo      = tempo
        self.n_sections = n_sections
        self.min_bars   = min_bars
        self.verbose    = verbose
        self.debug      = debug

    # ── Utilidades ──────────────────────────────────────────────────────────

    def _ticks_to_beats(self, t): return t / self.tpb
    def _beats_to_ticks(self, b): return int(b * self.tpb)

    def _pitch_class(self, pitch): return pitch % 12

    def _chroma_vector(self, notes):
        """Vector de 12 dimensiones con duración acumulada por clase de altura."""
        chroma = np.zeros(12)
        for t, p, d, v, _ in notes:
            chroma[p % 12] += d * (v / 127.0)
        total = chroma.sum()
        return chroma / total if total > 0 else chroma

    # ── Detección de tonalidad (Krumhansl-Schmuckler simplificado) ──────────

    def detect_key(self, notes=None):
        """Devuelve (tónica_int, modo_str) con tónica en [0,11]."""
        if notes is None:
            notes = self.notes
        chroma = self._chroma_vector(notes)

        # Perfiles de Krumhansl-Schmuckler
        major_profile = np.array([6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88])
        minor_profile = np.array([6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17])

        best_r, best_root, best_mode = -np.inf, 0, 'major'
        for root in range(12):
            rotated = np.roll(chroma, -root)
            r_maj = np.corrcoef(rotated, major_profile)[0,1]
            r_min = np.corrcoef(rotated, minor_profile)[0,1]
            if r_maj > best_r:
                best_r, best_root, best_mode = r_maj, root, 'major'
            if r_min > best_r:
                best_r, best_root, best_mode = r_min, root, 'minor'

        return best_root, best_mode

    # ── Detección de secciones (mejora C) ───────────────────────────────────

    def detect_sections(self, min_bars=2):
        """
        Detecta secciones por cambios de densidad armónica.
        v2.0:
          - --sections N fuerza exactamente N secciones
          - Alineación de cortes a barras completas (múltiplos de tpb*4)
          - min_bars: mínimo de compases por sección (evita secciones triviales)
        Devuelve lista de (start_tick, end_tick, notes_in_section).
        """
        if not self.notes:
            return []

        total_ticks   = max(t + d for t, p, d, v, _ in self.notes)
        bar_ticks     = self.tpb * 4   # asumimos 4/4
        min_sec_ticks = bar_ticks * max(1, min_bars)

        window = bar_ticks * 2    # ventana de 2 compases
        step   = bar_ticks        # paso de 1 compás (alineado a barras)

        # Densidad y cambio armónico por ventana
        positions = []
        chromas   = []
        t = 0
        while t < total_ticks:
            win_notes = [(nt,p,d,v,ti) for nt,p,d,v,ti in self.notes
                         if nt >= t and nt < t + window]
            positions.append(t)
            chromas.append(self._chroma_vector(win_notes) if win_notes else np.zeros(12))
            t += step

        if len(chromas) < 2:
            return [(0, total_ticks, self.notes)]

        # Distancia coseno entre ventanas consecutivas
        diffs = []
        for i in range(1, len(chromas)):
            a, b = chromas[i-1], chromas[i]
            na, nb = np.linalg.norm(a), np.linalg.norm(b)
            if na > 0 and nb > 0:
                diffs.append(1 - np.dot(a,b) / (na*nb))
            else:
                diffs.append(0.0)

        diffs_arr = np.array(diffs)

        # Número de cortes objetivo
        if self.n_sections == 'auto':
            n_target = max(1, min(8, len(diffs_arr) // 4))
        else:
            n_target = max(1, int(self.n_sections) - 1)  # N secciones = N-1 cortes

        # Picos de cambio armónico, respetando distancia mínima entre cortes
        min_distance = max(1, min_sec_ticks // step)

        if SCIPY_OK and len(diffs_arr) > 3:
            smooth = gaussian_filter1d(diffs_arr, sigma=1.5)
            peaks, _ = find_peaks(smooth, distance=min_distance)
            if len(peaks) > n_target:
                peak_vals = smooth[peaks]
                top_idx   = np.argsort(peak_vals)[-n_target:]
                peaks     = sorted(peaks[top_idx])
            elif len(peaks) < n_target and len(diffs_arr) >= n_target:
                # Pocos picos naturales: forzar divisiones uniformes
                # pero alineadas a barras
                total_bars   = int(total_ticks / bar_ticks)
                bars_per_sec = max(min_bars, total_bars // (n_target + 1))
                peaks = [int(i * bars_per_sec * bar_ticks / step)
                         for i in range(1, n_target + 1)
                         if i * bars_per_sec < total_bars]
        else:
            total_bars   = int(total_ticks / bar_ticks)
            bars_per_sec = max(min_bars, total_bars // (n_target + 1))
            peaks = [int(i * bars_per_sec * bar_ticks / step)
                     for i in range(1, n_target + 1)
                     if i * bars_per_sec < total_bars]

        # Construir boundaries alineados a barras
        raw_boundaries = [positions[min(p + 1, len(positions)-1)] for p in peaks]
        # Alinear cada boundary al inicio del compás más cercano
        aligned = []
        for b in raw_boundaries:
            aligned_b = round(b / bar_ticks) * bar_ticks
            aligned_b = max(bar_ticks, min(total_ticks - bar_ticks, aligned_b))
            aligned.append(aligned_b)

        boundaries = sorted(set([0] + aligned + [total_ticks]))

        # Filtrar secciones demasiado cortas
        filtered = [boundaries[0]]
        for b in boundaries[1:]:
            if b - filtered[-1] >= min_sec_ticks or b == total_ticks:
                filtered.append(b)
        boundaries = filtered
        if boundaries[-1] != total_ticks:
            boundaries[-1] = total_ticks

        sections = []
        for i in range(len(boundaries) - 1):
            s, e = boundaries[i], boundaries[i+1]
            sec_notes = [(t,p,d,v,ti) for t,p,d,v,ti in self.notes if t >= s and t < e]
            sections.append((s, e, sec_notes))

        if self.verbose:
            print(f"  Secciones detectadas: {len(sections)} "
                  f"(objetivo={n_target+1}, min_bars={min_bars})")

        return sections

    # ── Identificación de acorde ─────────────────────────────────────────────

    def identify_chord(self, notes):
        """
        Identifica el acorde más probable en un conjunto de notas.
        Devuelve (root_int, chord_type_str, score).
        """
        if not notes:
            return 0, 'maj', 0.0

        chroma = self._chroma_vector(notes)
        best_score, best_root, best_type = -1, 0, 'maj'

        for root in range(12):
            for name, intervals in CHORD_TEMPLATES:
                score = sum(chroma[(root + i) % 12] for i in intervals)
                # Penalizar notas fuera del acorde
                chord_pcs = set((root + i) % 12 for i in intervals)
                penalty   = sum(chroma[pc] for pc in range(12) if pc not in chord_pcs) * 0.3
                score -= penalty
                if score > best_score:
                    best_score, best_root, best_type = score, root, name

        return best_root, best_type, best_score

    # ── Separación melodía / bajo ────────────────────────────────────────────

    def split_melody_bass(self, notes):
        """
        Separa notas en melodía, bajo e interiores.
        v2.0: delega en MelodyExtractor (análisis de contorno real).
        Devuelve (melody_notes, bass_notes, inner_notes).
        """
        if not notes:
            return [], [], []
        return MelodyExtractor(self.tpb).extract(notes)

    # ── Curva de tensión ─────────────────────────────────────────────────────

    def compute_tension_curve(self, notes, key_root, key_mode, n_points=16):
        """
        Calcula curva de tensión (lista de floats 0-1) para un conjunto de notas.
        Combina: disonancia intervalar, grado funcional, registro y densidad.
        """
        if not notes:
            return [0.5] * n_points

        total_dur = max(t + d for t,p,d,v,_ in notes) - min(t for t,p,d,v,_ in notes)
        if total_dur <= 0:
            return [0.5] * n_points

        start = min(t for t,p,d,v,_ in notes)
        curve = []

        scale = MAJOR_SCALE if key_mode == 'major' else MINOR_SCALE

        for i in range(n_points):
            pos_start = start + (i / n_points) * total_dur
            pos_end   = start + ((i+1) / n_points) * total_dur
            seg_notes = [(t,p,d,v,ti) for t,p,d,v,ti in notes
                         if t >= pos_start and t < pos_end]

            if not seg_notes:
                curve.append(curve[-1] if curve else 0.3)
                continue

            # 1. Tensión por grado funcional
            pitches = [p for _,p,_,_,_ in seg_notes]
            pcs     = [p % 12 for p in pitches]
            degree_t = []
            for pc in pcs:
                rel = (pc - key_root) % 12
                # Encontrar grado más cercano
                if rel in scale:
                    deg = scale.index(rel)
                    degree_t.append(DEGREE_TENSION.get(deg, 0.5))
                else:
                    degree_t.append(0.85)  # nota cromática = alta tensión
            tension_deg = np.mean(degree_t) if degree_t else 0.5

            # 2. Tensión por disonancia intervalar (todos los pares)
            interval_t = 0.5
            if len(pitches) >= 2:
                intervals = []
                for a in range(len(pitches)):
                    for b in range(a+1, len(pitches)):
                        intervals.append(abs(pitches[a]-pitches[b]) % 12)
                dissonant = sum(1 for iv in intervals if iv in DISSONANCES)
                interval_t = dissonant / len(intervals) if intervals else 0.5

            # 3. Tensión por registro (agudo = más tenso)
            mean_pitch = np.mean(pitches)
            register_t = np.clip((mean_pitch - 48) / 48, 0, 1)

            # 4. Densidad (notas por beat)
            beats_seg  = (pos_end - pos_start) / self.tpb
            density    = min(len(seg_notes) / max(beats_seg, 1) / 4, 1.0)

            # Combinar
            tension = (tension_deg * 0.4 + interval_t * 0.3 +
                       register_t * 0.15 + density * 0.15)
            curve.append(float(np.clip(tension, 0, 1)))

        return curve

    # ── Análisis completo ────────────────────────────────────────────────────

    def analyze(self):
        """
        Ejecuta el análisis completo.
        Devuelve lista de dicts por sección, con toda la info necesaria.
        """
        key_root, key_mode = self.detect_key()
        key_name = NOTE_NAMES[key_root]

        if self.verbose:
            print(f"  Tonalidad global: {key_name} {key_mode}")

        sections_raw = self.detect_sections(min_bars=self.min_bars)
        letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
        results  = []

        for i, (s_tick, e_tick, sec_notes) in enumerate(sections_raw):
            label = letters[i] if i < 26 else letters[i//26-1]+letters[i%26]

            # Tonalidad local
            loc_root, loc_mode = self.detect_key(sec_notes) if sec_notes else (key_root, key_mode)

            # Acorde principal
            chord_root, chord_type, chord_score = self.identify_chord(sec_notes)

            # Curva de tensión
            tension_full = self.compute_tension_curve(sec_notes, loc_root, loc_mode)
            t_mean  = float(np.mean(tension_full))
            t_peak  = float(np.max(tension_full))
            t_entry = tension_full[0]
            t_exit  = tension_full[-1]
            peak_bar = int(np.argmax(tension_full))

            # Arco emocional
            if t_peak > 0.7 and peak_bar > len(tension_full) // 3:
                arc = 'arch'
            elif t_exit > t_entry + 0.2:
                arc = 'rise'
            elif t_exit < t_entry - 0.2:
                arc = 'fall'
            elif t_mean > 0.6:
                arc = 'high'
            else:
                arc = 'neutral'

            # Separar melodía/bajo
            melody_notes, bass_notes, inner_notes = self.split_melody_bass(sec_notes)

            # Harmony complexity: variedad de PCs
            unique_pcs = len(set(p % 12 for _,p,_,_,_ in sec_notes)) if sec_notes else 0
            harm_complexity = min(unique_pcs / 8.0, 1.0)

            # Bars aproximados
            sec_beats = (e_tick - s_tick) / self.tpb
            n_bars    = max(1, int(round(sec_beats / 4)))

            bpm = round(60_000_000 / self.tempo, 1)

            result = {
                'label':      label,
                'start_tick': s_tick,
                'end_tick':   e_tick,
                'notes':      sec_notes,
                'melody_notes':  melody_notes,
                'bass_notes':    bass_notes,
                'inner_notes':   inner_notes,
                'key_root':   loc_root,
                'key_mode':   loc_mode,
                'key_name':   NOTE_NAMES[loc_root],
                'chord_root': chord_root,
                'chord_type': chord_type,
                'tension_full': tension_full,
                'tension_curve': {
                    'mean':     t_mean,
                    'peak':     t_peak,
                    'entry':    t_entry,
                    'exit':     t_exit,
                    'peak_bar': peak_bar,
                },
                'arc':        arc,
                'n_bars':     n_bars,
                'bpm':        bpm,
                'harm_complexity': harm_complexity,
            }
            results.append(result)

            if self.debug:
                ch_name = NOTE_NAMES[chord_root] + chord_type
                print(f"  [{label}] ticks {s_tick}-{e_tick} | "
                      f"key={NOTE_NAMES[loc_root]}{loc_mode[:3]} | "
                      f"chord={ch_name} | arc={arc} | "
                      f"tension_mean={t_mean:.2f} | bars={n_bars}")

        return key_root, key_mode, results


# ══════════════════════════════════════════════════════════════════════════════
#  VOICING ENGINE
# ══════════════════════════════════════════════════════════════════════════════

class VoicingEngine:
    """
    Genera voicings para cada sección.
    Soporta backends: rules, greedy, ml.
    """

    VOICE_RANGES = {
        'soprano': (60, 84),   # C4–C6
        'alto':    (53, 74),   # F3–D5
        'tenor':   (48, 69),   # C3–A4
        'bass':    (36, 60),   # C2–C4
    }

    def __init__(self, backend='rules', prefs_path='preferences.jsonl',
                 model_path='voicing_ranker.pkl', verbose=False):
        self.backend    = backend
        self.prefs_path = prefs_path
        self.model_path = model_path
        self.verbose    = verbose
        self.model      = None
        self.scaler     = None
        if backend == 'ml':
            self._load_model()

    # ── Scoring de voicings ─────────────────────────────────────────────────

    def _score_voicing(self, voices):
        """
        Puntúa un voicing de 4 voces [bajo, tenor, alto, soprano].
        Mayor score = mejor voicing.
        Aplica: Rimski spacing, paralelismos, sensible, duplicación.
        """
        if len(voices) < 2:
            return 0.0

        score = 1.0
        v = sorted(voices)  # bajo → soprano

        # 1. Regla de Rimski: espaciado mínimo entre voces graves
        if len(v) >= 2:
            gap_bt = v[1] - v[0]  # bajo-tenor
            if gap_bt < MIN_SPACING['bass_tenor']:
                score -= 0.4 * (MIN_SPACING['bass_tenor'] - gap_bt) / 12
        if len(v) >= 3:
            gap_ta = v[2] - v[1]  # tenor-alto
            if gap_ta < MIN_SPACING['tenor_alto']:
                score -= 0.2 * (MIN_SPACING['tenor_alto'] - gap_ta) / 5
        if len(v) >= 4:
            gap_as = v[3] - v[2]  # alto-soprano
            if gap_as < MIN_SPACING['alto_soprano']:
                score -= 0.1

        # 2. Penalizar intervalos muy amplios (> 2 octavas entre voces adyacentes)
        for i in range(len(v)-1):
            if v[i+1] - v[i] > 24:
                score -= 0.3

        # 3. Bonificar consonancias
        for i in range(len(v)):
            for j in range(i+1, len(v)):
                iv = (v[j] - v[i]) % 12
                if iv in CONSONANCES:
                    score += 0.05

        # 4. Penalizar duplicación de sensible (tono 11 en escala mayor = si en Do)
        # (simplificado: nota a semitono de la octava)
        pcs = [p % 12 for p in v]
        if pcs.count(pcs[-1]) > 1:  # soprano duplicada
            score -= 0.1

        return max(score, 0.0)

    def _voicing_features(self, voices, section):
        """Extrae features numéricas para el ranker ML."""
        v = sorted(voices)
        feats = []
        # Intervalos entre voces adyacentes
        for i in range(len(v)-1):
            feats.append(v[i+1] - v[i])
        while len(feats) < 3:
            feats.append(0)
        # Registro medio
        feats.append(np.mean(v))
        # Tensión de la sección
        feats.append(section['tension_curve']['mean'])
        # Arco (codificado)
        arc_map = {'neutral':0,'rise':1,'fall':2,'arch':3,'high':4}
        feats.append(arc_map.get(section['arc'], 0))
        return feats

    # ── Generación de candidatos ─────────────────────────────────────────────

    def _chord_pitches(self, root, chord_type):
        """Genera pitches de un acorde en distintas octavas."""
        intervals = dict(CHORD_TEMPLATES).get(chord_type, [0,4,7])
        pcs = [(root + i) % 12 for i in intervals]
        # Generar en 3 octavas (C2–C6)
        pitches = []
        for octave in range(2, 6):
            for pc in pcs:
                p = (octave + 1) * 12 + pc
                if 28 <= p <= 88:
                    pitches.append(p)
        return pitches

    def _generate_candidates_rules(self, section, n=5):
        """Genera N voicings usando reglas de espaciado."""
        root  = section['chord_root']
        ctype = section['chord_type']
        pitches = self._chord_pitches(root, ctype)

        bass_range     = [p for p in pitches if 36 <= p <= 60]
        tenor_range    = [p for p in pitches if 48 <= p <= 69]
        alto_range     = [p for p in pitches if 53 <= p <= 74]
        soprano_range  = [p for p in pitches if 60 <= p <= 84]

        if not bass_range:    bass_range = [pitches[0]] if pitches else [48]
        if not soprano_range: soprano_range = [pitches[-1]] if pitches else [72]
        if not tenor_range:   tenor_range = bass_range
        if not alto_range:    alto_range  = soprano_range

        candidates = []
        attempts   = 0
        while len(candidates) < n * 3 and attempts < 200:
            attempts += 1
            b = random.choice(bass_range)
            t = random.choice(tenor_range)
            a = random.choice(alto_range)
            s = random.choice(soprano_range)
            voices = sorted([b, t, a, s])
            # Filtro básico: no cruce de voces
            if voices[0] < voices[1] < voices[2] < voices[3]:
                score = self._score_voicing(voices)
                candidates.append((voices, score))

        # Ordenar y devolver top N únicos
        candidates.sort(key=lambda x: -x[1])
        seen = set()
        unique = []
        for v, sc in candidates:
            key = tuple(v)
            if key not in seen:
                seen.add(key)
                unique.append((v, sc))
            if len(unique) >= n:
                break

        # Completar si faltan
        while len(unique) < n:
            fallback = [48, 55, 62, 67]
            unique.append((fallback, 0.5))

        return unique

    def _generate_candidates_greedy(self, section, n=5):
        """
        Genera candidatos por optimización voraz:
        fija el bajo, luego elige tenor, alto, soprano minimizando coste.
        """
        root  = section['chord_root']
        ctype = section['chord_type']
        pitches = self._chord_pitches(root, ctype)
        tension = section['tension_curve']['mean']

        # En tensión alta → voicings más abiertos y agudos
        register_offset = int(tension * 12)

        bass_candidates = sorted([p for p in pitches if 36 <= p+register_offset//2 <= 60])
        if not bass_candidates:
            bass_candidates = [48]

        candidates = []
        for bass in bass_candidates[:3]:
            # Tenor: al menos una octava sobre el bajo, mismo PC o quinta
            tenor_options = [p for p in pitches
                             if p > bass + MIN_SPACING['bass_tenor']
                             and p <= bass + 24
                             and 48 <= p <= 69]
            if not tenor_options:
                tenor_options = [bass + 12]
            for tenor in tenor_options[:2]:
                alto_options = [p for p in pitches
                                if p > tenor + MIN_SPACING['tenor_alto']
                                and p <= tenor + 16
                                and 53 <= p <= 74]
                if not alto_options:
                    alto_options = [tenor + 7]
                for alto in alto_options[:2]:
                    sop_options = [p for p in pitches
                                   if p > alto + MIN_SPACING['alto_soprano']
                                   and p <= alto + 14
                                   and 60 <= p <= 84]
                    if not sop_options:
                        sop_options = [alto + 5]
                    for sop in sop_options[:2]:
                        v = [bass, tenor, alto, sop]
                        sc = self._score_voicing(v)
                        candidates.append((v, sc))

        candidates.sort(key=lambda x: -x[1])
        seen = set()
        unique = []
        for v, sc in candidates:
            k = tuple(sorted(v))
            if k not in seen:
                seen.add(k)
                unique.append((v, sc))
            if len(unique) >= n:
                break

        while len(unique) < n:
            unique.append(([48, 55, 62, 67], 0.5))

        return unique

    def _load_model(self):
        if os.path.exists(self.model_path) and SKLEARN_OK:
            try:
                with open(self.model_path, 'rb') as f:
                    saved = pickle.load(f)
                self.model  = saved['model']
                self.scaler = saved['scaler']
                print(f"  Modelo ML cargado: {self.model_path}")
            except Exception as e:
                print(f"  ⚠ No se pudo cargar el modelo ML: {e}")
                self.backend = 'rules'
        else:
            print(f"  ⚠ Modelo ML no encontrado ({self.model_path}). Usando 'rules'.")
            self.backend = 'rules'

    def _generate_candidates_ml(self, section, n=5):
        """Genera candidatos con rules y los rankea con el modelo ML."""
        candidates = self._generate_candidates_rules(section, n=n*3)
        if self.model is None:
            return candidates[:n]

        scored = []
        for v, _ in candidates:
            feats = self._voicing_features(v, section)
            feat_arr = self.scaler.transform([feats])
            prob = self.model.predict_proba(feat_arr)[0][1]  # prob de "elegido"
            scored.append((v, float(prob)))

        scored.sort(key=lambda x: -x[1])
        return scored[:n]

    # ── API pública ─────────────────────────────────────────────────────────

    def generate_contrasting(self, section, n=2):
        """
        Genera N candidatos diseñados para sonar CLARAMENTE distintos
        a lo largo de dimensiones que se perciben al escuchar:
          · Registro: grave/medio/agudo
          · Apertura: cerrado (voces juntas) vs abierto (voces separadas)
          · Posición del bajo: anclado vs activo
        Cada candidato lleva además una etiqueta de 'textura' sugerida
        que HumanReviewLoop usa para variar la orquestación.

        Devuelve lista de (voices, score, descriptor) donde descriptor
        es un dict con: register, spread, texture_hint.
        """
        root  = section['chord_root']
        ctype = section['chord_type']
        tension = section['tension_curve']['mean']
        pitches = self._chord_pitches(root, ctype)

        # Definir perfiles contrastantes
        profiles = [
            # (nombre, bajo_range, registro_offset, spread_target, texture)
            ('grave-cerrado',  (36, 48), 0,  16, 'pizzicato'),
            ('grave-abierto',  (36, 48), 0,  28, 'legato'),
            ('medio-cerrado',  (43, 55), 7,  14, 'portato'),
            ('medio-abierto',  (43, 55), 7,  26, 'sustain'),
            ('agudo-cerrado',  (48, 60), 12, 14, 'spiccato'),
            ('agudo-abierto',  (48, 60), 12, 28, 'tremolo'),
        ]

        # En tensión alta preferir registros más agudos y texturas más activas
        if tension > 0.6:
            profiles = profiles[3:] + profiles[:3]

        results = []
        used_profiles = set()

        for name, bass_r, reg_off, spread_tgt, texture in profiles:
            if len(results) >= n:
                break

            bass_cands = [p for p in pitches if bass_r[0] <= p <= bass_r[1]]
            if not bass_cands:
                bass_cands = [bass_r[0]]

            best_v, best_dist = None, float('inf')
            for bass in bass_cands:
                # Construir voicing con spread próximo al objetivo
                tenor_lo = bass + MIN_SPACING['bass_tenor']
                tenor_hi = bass + 24
                alto_off  = reg_off + 7
                sop_off   = reg_off + spread_tgt

                tenor_cands = [p for p in pitches
                               if tenor_lo <= p <= tenor_hi and 48 <= p <= 69]
                if not tenor_cands:
                    tenor_cands = [min(pitches, key=lambda p: abs(p-(bass+12)))]

                for tenor in tenor_cands[:2]:
                    alto_cands = [p for p in pitches
                                  if p > tenor + MIN_SPACING['tenor_alto']
                                  and 53 <= p <= 74]
                    if not alto_cands:
                        alto_cands = [tenor + 7]
                    alto = min(alto_cands, key=lambda p: abs(p - (bass + alto_off)))

                    sop_cands = [p for p in pitches
                                 if p > alto + MIN_SPACING['alto_soprano']
                                 and 60 <= p <= 88]
                    if not sop_cands:
                        sop_cands = [alto + 5]
                    sop = min(sop_cands, key=lambda p: abs(p - (bass + sop_off)))

                    v = sorted([bass, tenor, alto, sop])
                    spread = v[-1] - v[0]
                    dist = abs(spread - spread_tgt)
                    if dist < best_dist:
                        best_dist = dist
                        best_v = v

            if best_v is not None:
                key = tuple(best_v)
                if key not in used_profiles:
                    used_profiles.add(key)
                    score = self._score_voicing(best_v)
                    spread = best_v[-1] - best_v[0]
                    descriptor = {
                        'profile':  name,
                        'register': 'grave' if best_v[0] < 48 else ('medio' if best_v[0] < 55 else 'agudo'),
                        'spread':   spread,
                        'texture':  texture,
                    }
                    results.append((best_v, score, descriptor))

        # Completar si no hay suficientes perfiles distintos
        while len(results) < n:
            base = self._generate_candidates_greedy(section, n=1)
            v, sc = base[0]
            descriptor = {'profile': 'greedy', 'register': 'medio',
                          'spread': v[-1]-v[0] if v else 0, 'texture': 'sustain'}
            results.append((v, sc, descriptor))

        return results[:n]

    def generate(self, section, n_candidates=1, contrasting=False):
        """
        Genera voicings para una sección.

        contrasting=True: usa generate_contrasting para candidatos
          perceptualmente distintos (recomendado para revisión humana).
        contrasting=False: usa el backend configurado (rules/greedy/ml).

        Devuelve lista de (voices, score) — sin descriptor incluso en
        modo contrasting, para compatibilidad con el resto del pipeline.
        El descriptor se usa internamente en HumanReviewLoop.
        """
        if contrasting and n_candidates >= 2:
            raw = self.generate_contrasting(section, n=n_candidates)
            return [(v, sc) for v, sc, _ in raw]

        if self.backend == 'greedy':
            cands = self._generate_candidates_greedy(section, n=max(n_candidates, 5))
        elif self.backend == 'ml':
            cands = self._generate_candidates_ml(section, n=max(n_candidates, 5))
        else:
            cands = self._generate_candidates_rules(section, n=max(n_candidates, 5))

        return cands[:n_candidates] if n_candidates > 0 else cands


# ══════════════════════════════════════════════════════════════════════════════
#  TRACK SPLITTER
# ══════════════════════════════════════════════════════════════════════════════

class TrackSplitter:
    """
    Toma el análisis de secciones y los voicings elegidos,
    y construye las pistas Melody/Counterpoint/Accompaniment/Bass
    compatibles con orchestrator.py.
    """

    def __init__(self, tpb, verbose=False):
        self.tpb     = tpb
        self.verbose = verbose

    def build_tracks(self, sections_analysis, chosen_voicings):
        """
        sections_analysis: lista de dicts del HarmonicAnalyzer
        chosen_voicings:   lista de [bass, tenor, alto, soprano] por sección

        Devuelve dict:
          {'Melody': [(t,p,d,v),...], 'Counterpoint':..., 'Accompaniment':..., 'Bass':...}
        """
        tracks = {name: [] for name in ['Melody', 'Counterpoint', 'Accompaniment', 'Bass']}
        cp_engine = CounterpointEngine(self.tpb)

        for sec, voicing in zip(sections_analysis, chosen_voicings):
            s_tick = sec['start_tick']
            e_tick = sec['end_tick']
            melody_notes = sec['melody_notes']
            bass_notes   = sec['bass_notes']
            inner_notes  = sec['inner_notes']

            bass_pitch, tenor_pitch, alto_pitch, soprano_pitch = voicing

            # ── Melody: notas originales de melodía ajustadas al rango de soprano
            if melody_notes:
                for t, p, d, v, _ in melody_notes:
                    # Transponer al rango soprano (60–84) conservando el PC
                    new_p = p
                    while new_p < 60: new_p += 12
                    while new_p > 84: new_p -= 12
                    tracks['Melody'].append((t, new_p, d, v))
            else:
                dur = e_tick - s_tick
                tracks['Melody'].append((s_tick, soprano_pitch, dur, 80))

            # ── Counterpoint: contrapunto real con CounterpointEngine (mejora B)
            cp_notes = cp_engine.generate(melody_notes, sec, s_tick, e_tick)
            tracks['Counterpoint'].extend(cp_notes)

            # ── Accompaniment: notas interiores originales o relleno armónico
            if inner_notes:
                for t, p, d, v, _ in inner_notes:
                    # Rango de tenor (48–69)
                    new_p = p
                    while new_p < 48: new_p += 12
                    while new_p > 69: new_p -= 12
                    tracks['Accompaniment'].append((t, new_p, d, v))
            else:
                self._fill_voice(tracks['Accompaniment'], sec, tenor_pitch, s_tick, e_tick)

            # ── Bass: notas originales de bajo ajustadas al rango de bajo
            if bass_notes:
                for t, p, d, v, _ in bass_notes:
                    new_p = p
                    while new_p < 36: new_p += 12
                    while new_p > 60: new_p -= 12
                    tracks['Bass'].append((t, new_p, d, v))
            else:
                dur = e_tick - s_tick
                tracks['Bass'].append((s_tick, bass_pitch, dur, 75))

        # Ordenar todas las pistas por tiempo
        for name in tracks:
            tracks[name].sort(key=lambda x: x[0])

        return tracks

    def _fill_voice(self, track, section, base_pitch, s_tick, e_tick):
        """Rellena una voz interior con notas del acorde según tensión."""
        root   = section['chord_root']
        ctype  = section['chord_type']
        intervals = dict(CHORD_TEMPLATES).get(ctype, [0,4,7])
        pcs    = [(root + i) % 12 for i in intervals]
        tension = section['tension_curve']['mean']

        # Densidad según tensión: tensión alta → más notas
        beats_per_note = 4 if tension < 0.4 else (2 if tension < 0.7 else 1)
        note_dur = int(beats_per_note * self.tpb)

        t = s_tick
        while t < e_tick:
            # Elegir PC del acorde más cercano al base_pitch
            best_p = base_pitch
            best_d = 999
            for pc in pcs:
                for oct in range(2, 6):
                    p = (oct+1)*12 + pc
                    if abs(p - base_pitch) < best_d and 36 <= p <= 84:
                        best_d = abs(p - base_pitch)
                        best_p = p
            dur = min(note_dur, e_tick - t)
            vel = int(60 + tension * 40)
            track.append((t, best_p, dur, vel))
            t += note_dur


# ══════════════════════════════════════════════════════════════════════════════
#  FINGERPRINT GENERATOR
# ══════════════════════════════════════════════════════════════════════════════

class FingerprintGenerator:
    """
    Genera fingerprints JSON por sección compatibles con orchestrator.py.
    Incluye todos los campos que orchestrator.py accede directamente:
      meta, tension_curve, tension_curve_full,
      stitching_hints, entry, exit
    """

    # Traducción acorde → grado romano (simplificado, tonalidad mayor)
    _MAJOR_ROMAN = {0:'I', 1:'bII', 2:'II', 3:'bIII', 4:'III',
                    5:'IV', 6:'bV', 7:'V', 8:'bVI', 9:'VI',
                    10:'bVII', 11:'VII'}
    _MINOR_ROMAN = {0:'i', 1:'bII', 2:'ii°', 3:'III', 4:'iv',
                    5:'iv', 6:'bVI', 7:'V', 8:'VI', 9:'VI',
                    10:'VII', 11:'vii°'}

    def _chord_roman(self, section):
        """Devuelve el grado romano del acorde principal de la sección."""
        key_root   = section['key_root']
        chord_root = section['chord_root']
        chord_type = section['chord_type']
        mode       = section['key_mode']
        rel        = (chord_root - key_root) % 12
        table      = self._MINOR_ROMAN if mode == 'minor' else self._MAJOR_ROMAN
        roman      = table.get(rel, 'I')
        # Añadir calidad al símbolo
        if chord_type in ('dim', 'dim7', 'hdim7') and '°' not in roman:
            roman += '°'
        elif chord_type in ('dom7', 'maj7', 'min7'):
            roman += '7'
        return roman

    def _openness(self, section):
        """
        Calcula 'openness': qué tan abierta/inconclusa queda la sección.
        Alta si la tensión de salida es mayor que la de entrada, o si el
        arco es 'rise'. Baja si termina en tónica con tensión descendente.
        """
        tc  = section['tension_curve']
        arc = section['arc']
        t_exit  = tc['exit']
        t_entry = tc['entry']
        # Apertura base desde tensión de salida
        openness = t_exit * 0.6
        # Arco ascendente = más abierto
        if arc == 'rise':
            openness += 0.3
        elif arc == 'fall':
            openness -= 0.2
        elif arc == 'arch':
            # Clímax ya pasó, resuelto
            openness -= 0.1
        # Si la tensión sube del inicio al final, más abierto
        if t_exit > t_entry + 0.15:
            openness += 0.15
        return float(max(0.0, min(1.0, openness)))

    def generate(self, section):
        """Devuelve un dict fingerprint completo para una sección."""
        tc          = section['tension_curve']
        chord_roman = self._chord_roman(section)
        openness    = self._openness(section)

        return {
            'meta': {
                'key_tonic':          section['key_name'],
                'key_mode':           section['key_mode'],
                'tempo_bpm':          section['bpm'],
                'n_bars':             section['n_bars'],
                'emotional_arc':      section['arc'],
                'harmony_complexity': section['harm_complexity'],
                'section_label':      section['label'],
                'syncopation':        0.3,   # valor neutro; sin análisis rítmico
            },
            'tension_curve': {
                'mean':     tc['mean'],
                'peak':     tc['peak'],
                'entry':    tc['entry'],
                'exit':     tc['exit'],
                'peak_bar': tc['peak_bar'],
            },
            'tension_curve_full': section['tension_full'],
            # Acorde de entrada y salida de la sección (para sugerencias de orquestación)
            'entry': {
                'chord_roman': chord_roman,
                'tension':     tc['entry'],
            },
            'exit': {
                'chord_roman': chord_roman,   # simplificado: mismo acorde
                'tension':     tc['exit'],
            },
            # Apertura hacia la siguiente sección (usado por generate_orchestral_percussion)
            'stitching_hints': {
                'openness':    openness,
                'arc':         section['arc'],
                'tension_exit': tc['exit'],
            },
        }


# ══════════════════════════════════════════════════════════════════════════════
#  HUMAN REVIEW LOOP
# ══════════════════════════════════════════════════════════════════════════════

# Instrumentos de una sola voz: la orquestación no puede asignarles acordes/solapes.
MONOPHONIC_INSTRUMENTS = {'flute', 'oboe', 'clarinet', 'bassoon', 'trumpet'}


def _make_monophonic_events(events, keep='top'):
    """Deja las notas de ``events`` ((t,'note',p,v,d), más 'cc'/'ks') en una
    sola voz: elige una nota por inicio simultáneo y recorta los solapes.
    Los eventos no-nota (CC, keyswitch) pasan intactos."""
    pick = max if keep == 'top' else min
    notes = sorted((e for e in events if e[1] == 'note'), key=lambda e: e[0])
    others = [e for e in events if e[1] != 'note']
    singles, i = [], 0
    while i < len(notes):
        j = i + 1
        while j < len(notes) and notes[j][0] - notes[i][0] <= 1:
            j += 1
        singles.append(pick(notes[i:j], key=lambda e: e[2]))
        i = j
    # Los keyswitch se emiten 5 ticks antes de cada nota (2 ticks de duración):
    # se deja un hueco de 6 ticks para que no solapen con la nota anterior.
    gap = 6 if any(e[1] == 'ks' for e in others) else 0
    out = []
    for k, (t, _, p, v, d) in enumerate(singles):
        if k + 1 < len(singles):
            d = min(d, singles[k + 1][0] - t - gap)
        if d >= 1:
            out.append((t, 'note', p, v, d))
    return sorted(out + others, key=lambda e: e[0])


# MIDI de entrada del que se heredan compás y armadura (lo fija main()).
_SOURCE_META_PATH = None


def _inherit_source_meta(mid):
    """Copia compás y armadura del MIDI de entrada a la pista de conductor.

    Antes la orquestación descartaba time_signature/key_signature y el
    resultado perdía la métrica real (22/42 obras sin compás, 42/42 sin
    armadura). Se inserta en la primera pista (tempo) conservando los
    ticks absolutos y sin duplicar eventos ya presentes.
    """
    if not _SOURCE_META_PATH or not mid.tracks:
        return
    try:
        src = MidiFile(_SOURCE_META_PATH)
    except Exception:
        return
    found = {}
    for trk in src.tracks:
        t = 0
        for msg in trk:
            t += msg.time
            if msg.type in ('time_signature', 'key_signature'):
                found.setdefault((msg.type, t), msg)
    if not found:
        return
    cond = mid.tracks[0]
    present = set()
    t = 0
    for msg in cond:
        t += msg.time
        if msg.type in ('time_signature', 'key_signature'):
            present.add((msg.type, t))
    abs_events = []
    t = 0
    for msg in cond:
        t += msg.time
        if msg.type != 'end_of_track':
            abs_events.append((t, 1, msg))
    for (typ, tick), msg in found.items():
        if (typ, tick) not in present:
            abs_events.append((tick, 0, msg.copy(time=0)))
    abs_events.sort(key=lambda e: (e[0], e[1]))
    new, prev = [], 0
    for tick, _, msg in abs_events:
        new.append(msg.copy(time=tick - prev)); prev = tick
    new.append(MetaMessage('end_of_track', time=0))
    cond[:] = new



class HumanReviewLoop:
    """
    Revisión humana por escucha directa.

    Para cada sección genera MIDIs de cada candidato — la sección completa
    orquestada y/o el acorde solo — los exporta a un directorio temporal
    y espera a que el usuario elija después de escuchar.

    Modos de escucha exportados por candidato:
      sec{L}_{i}_orch.mid    — sección completa orquestada
      sec{L}_{i}_chord.mid   — acorde de 4 voces solo (3 segundos)
    """

    def __init__(self, prefs_path='preferences.jsonl',
                 review_dir=None, soundfont=None):
        self.prefs_path = prefs_path
        self.review_dir = review_dir or os.path.join(
            os.path.dirname(os.path.abspath(prefs_path)), 'review_midis')
        self.soundfont  = soundfont  # ruta al sf2, opcional
        os.makedirs(self.review_dir, exist_ok=True)

    # ── Generación de MIDIs de candidato ────────────────────────────────────

    def _write_chord_midi(self, voices, section, tpb, tempo, path):
        """
        MIDI de 3 segundos con las 4 voces del voicing como notas largas.
        Primero arpegia las voces (grave→agudo) y luego las sostiene juntas.
        """
        mid  = MidiFile(type=0, ticks_per_beat=tpb)
        trk  = MidiTrack(); mid.tracks.append(trk)
        trk.append(MetaMessage('set_tempo', tempo=int(tempo), time=0))

        dur_long  = tpb * 4        # redonda
        dur_arp   = tpb // 3       # corchea de arpegio

        events = []
        sorted_v = sorted(voices)

        # Arpegio inicial
        for i, p in enumerate(sorted_v):
            t_on  = i * dur_arp
            t_off = t_on + dur_long
            events.append((t_on,  'on',  p, 72))
            events.append((t_off, 'off', p, 0))

        events.sort(key=lambda x: (x[0], 0 if x[1] == 'off' else 1))
        prev = 0
        for tick, etype, pitch, vel in events:
            delta = tick - prev; prev = tick
            if etype == 'on':
                trk.append(Message('note_on',  channel=0, note=pitch,
                                   velocity=vel, time=delta))
            else:
                trk.append(Message('note_off', channel=0, note=pitch,
                                   velocity=0, time=delta))
        mid.save(_ensure_parent(path))

    def _write_section_midi(self, voices, section, tracks_dict,
                             tpb, tempo, library, path,
                             orch=None, template='chamber', texture_hint=None):
        """
        MIDI de la sección completa orquestada.

        orch: dict de build_contrasting_orchestrations() con template dinámico
              completo. Si se pasa, ignora template y texture_hint.
        template/texture_hint: modo legado para compatibilidad.
        """
        s_tick = section['start_tick']
        e_tick = section.get('end_tick') or float('inf')

        # Aplicar register_shift al voicing antes de construir las pistas
        reg_shift = orch['register_shift'] if orch else 0
        shifted_voices = [v + reg_shift for v in voices]

        section_tracks = {}
        for name, notes in tracks_dict.items():
            section_tracks[name] = [
                (t - s_tick, p, d, v)
                for t, p, d, v in notes
                if s_tick <= t < e_tick
            ]

        sec_isolated = dict(section)
        sec_isolated['start_tick'] = 0
        sec_isolated['end_tick']   = int(e_tick - s_tick) if e_tick != float('inf') \
                                     else tpb * section['n_bars'] * 4

        # Ajustar tensión para forzar textura
        # Si hay accomp_texture distinto del texture de melodía, usamos
        # el accomp_texture como referencia (es el que afecta a las cuerdas,
        # que son el acompañamiento mayoritario)
        effective_texture = (orch.get('accomp_texture', orch['texture'])
                             if orch else texture_hint)
        if effective_texture in ('pizzicato', 'spiccato'):
            sec_isolated = dict(sec_isolated)
            tc = dict(sec_isolated['tension_curve'])
            tc['mean'] = max(0.0, tc['mean'] - 0.35)
            sec_isolated['tension_curve'] = tc
            sec_isolated['arc'] = 'fall'
        elif effective_texture in ('tremolo',):
            sec_isolated = dict(sec_isolated)
            tc = dict(sec_isolated['tension_curve'])
            tc['mean'] = min(1.0, tc['mean'] + 0.40)
            sec_isolated['tension_curve'] = tc
            sec_isolated['arc'] = 'arch'
        elif effective_texture in ('legato', 'sustain'):
            sec_isolated = dict(sec_isolated)
            tc = dict(sec_isolated['tension_curve'])
            tc['mean'] = min(1.0, tc['mean'] + 0.20)
            sec_isolated['tension_curve'] = tc

        fp = FingerprintGenerator().generate(sec_isolated)

        # Template dinámico o fijo
        if orch:
            tmpl_list = orch['template']
            # Pasar el template dinámico directamente a InstrumentAssigner
            assigner = InstrumentAssigner(
                tpb=tpb, tempo=tempo,
                template=orch['template_name'],   # para KS/percussion logic
                library=library,
                no_perc=True, no_ks=False, no_cc=True,
                humanize=0.0, verbose=False,
            )
            # Sobreescribir el template con el dinámico
            assigner.template = tmpl_list
        else:
            assigner = InstrumentAssigner(
                tpb=tpb, tempo=tempo,
                template=template, library=library,
                no_perc=True, no_ks=False, no_cc=True,
                humanize=0.0, verbose=False,
            )

        assigner.write(section_tracks, [sec_isolated], [fp], path)

    # ── Interfaz de elección ─────────────────────────────────────────────────

    def choose(self, section, candidates, input_hash,
                tracks_dict, tpb, tempo,
                library='nucleus', export_chord=True, export_orch=True,
                orchestrations=None):
        """
        Exporta candidatos como MIDIs y pide elección.

        orchestrations: lista de dicts de build_contrasting_orchestrations().
          Cada candidato se orquesta con su propia orquestación contrastante.
          Si None, usa un template chamber fijo para todos.

        Devuelve (voices_elegidas, idx_elegido).
        """
        label   = section['label']
        key_str = f"{section['key_name']} {section['key_mode'][:3]}"
        arc     = section.get('arc', 'neutral')
        bars    = section['n_bars']

        print(f"\n{'─'*60}")
        print(f"  Sección {label}  —  {key_str}  —  {bars} compases  —  arco: {arc}")
        print(f"{'─'*60}")

        exported = []
        for i, (voices, score) in enumerate(candidates):
            idx  = i + 1
            orch = orchestrations[i] if orchestrations else None

            paths = {}

            if export_chord:
                chord_path = os.path.join(
                    self.review_dir, f'sec{label}_{idx}_acorde.mid')
                self._write_chord_midi(voices, section, tpb, tempo, chord_path)
                paths['acorde'] = chord_path

            if export_orch and tracks_dict:
                orch_path = os.path.join(
                    self.review_dir, f'sec{label}_{idx}_orquestado.mid')
                try:
                    self._write_section_midi(
                        voices, section, tracks_dict,
                        tpb, tempo, library, orch_path,
                        orch=orch)
                    paths['orquestado'] = orch_path
                except Exception as e:
                    paths['orquestado'] = f'(error: {e})'

            exported.append((idx, voices, paths, orch))

        # Mostrar rutas y descripción
        print(f"\n  MIDIs en: {self.review_dir}\n")
        for idx, voices, paths, orch in exported:
            if orch:
                print(f"  Candidato {idx}  —  {orch['label']}")
                print(f"    plantilla={orch['template_name']}  "
                      f"melodía={INSTR_DISPLAY.get(orch['melody_instr'], orch['melody_instr'])}  "
                      f"textura={orch['texture']}")
            else:
                print(f"  Candidato {idx}:")
            for tipo, path in paths.items():
                print(f"    [{tipo}]  {path}")
            if self.soundfont:
                for tipo, path in paths.items():
                    if isinstance(path, str) and os.path.exists(path):
                        print(f"    timidity -x 'soundfont {self.soundfont}' {path}")
        print()

        opts = '/'.join(str(i+1) for i in range(len(candidates)))
        prompt = (f"  ¿Cuál prefieres? [{opts} / = empate / s saltar]: "
                  if len(candidates) == 2
                  else f"  ¿Cuál prefieres? [{opts} / s saltar]: ")

        chosen_idx = 0
        while True:
            try:
                raw = input(prompt).strip().lower()
                if raw in ('', '1'):
                    chosen_idx = 0; break
                elif raw == 's':
                    print("  (saltada — se usa candidato 1)")
                    return candidates[0][0], 0
                elif raw == '=':
                    self._save(section, candidates, 0, input_hash,
                               tie=True, orchestrations=orchestrations)
                    return candidates[0][0], 0
                else:
                    idx = int(raw) - 1
                    if 0 <= idx < len(candidates):
                        chosen_idx = idx; break
                    print(f"  Elige entre 1 y {len(candidates)}")
            except ValueError:
                print(f"  Elige entre 1 y {len(candidates)}")
            except KeyboardInterrupt:
                print("\n  (interrumpido — se usa candidato 1)")
                chosen_idx = 0; break

        chosen_voices = candidates[chosen_idx][0]
        print(f"  → Elegido candidato {chosen_idx + 1}: "
              f"{exported[chosen_idx][3]['label'] if orchestrations else ''}")
        self._save(section, candidates, chosen_idx, input_hash,
                   orchestrations=orchestrations)
        return chosen_voices, chosen_idx

    def _save(self, section, candidates, chosen_idx, input_hash,
              tie=False, orchestrations=None, descriptors=None):
        """Guarda la preferencia en preferences.jsonl."""
        # Serializar orchestrations (eliminar template list que es grande)
        orch_summary = None
        if orchestrations:
            orch_summary = [
                {k: v for k, v in o.items() if k != 'template'}
                for o in orchestrations
            ]
        entry = {
            'input_hash':     input_hash,
            'section':        section['label'],
            'key':            section['key_name'] + section['key_mode'][:3],
            'chord':          NOTE_NAMES[section['chord_root']] + section['chord_type'],
            'arc':            section.get('arc', 'neutral'),
            'tension':        section['tension_curve']['mean'],
            'n_bars':         section['n_bars'],
            'candidates':     [v for v, _ in candidates],
            'scores':         [sc for _, sc in candidates],
            'chosen_idx':     chosen_idx,
            'chosen':         candidates[chosen_idx][0],
            'tie':            tie,
            'orchestrations': orch_summary,
            'timestamp':      datetime.now().isoformat(),
        }
        with open(_ensure_parent(self.prefs_path), 'a', encoding='utf-8') as f:
            f.write(json.dumps(entry) + '\n')


# ══════════════════════════════════════════════════════════════════════════════
#  PREFERENCE TRAINER
# ══════════════════════════════════════════════════════════════════════════════

class PreferenceTrainer:
    """
    Entrena un ranker (GradientBoosting) desde preferences.jsonl.
    """

    def __init__(self, prefs_path='preferences.jsonl',
                 model_path='voicing_ranker.pkl'):
        self.prefs_path = prefs_path
        self.model_path = model_path

    def load_preferences(self):
        if not os.path.exists(self.prefs_path):
            return []
        prefs = []
        with open(self.prefs_path, 'r', encoding='utf-8') as f:
            for line in f:
                try:
                    prefs.append(json.loads(line.strip()))
                except json.JSONDecodeError:
                    pass
        return prefs

    def _extract_features(self, voicing, pref):
        """Extrae features de un voicing en contexto."""
        v = sorted(voicing)
        feats = []
        for i in range(len(v)-1):
            feats.append(v[i+1] - v[i])
        while len(feats) < 3:
            feats.append(0)
        feats.append(np.mean(v))
        feats.append(pref.get('tension', 0.5))
        arc_map = {'neutral':0,'rise':1,'fall':2,'arch':3,'high':4}
        feats.append(arc_map.get(pref.get('arc','neutral'), 0))
        return feats

    def train(self):
        if not SKLEARN_OK:
            print("ERROR: scikit-learn no disponible. pip install scikit-learn")
            return False

        prefs = self.load_preferences()
        if len(prefs) < 10:
            print(f"  Pocas preferencias ({len(prefs)}). Se recomiendan al menos 10.")
            if len(prefs) == 0:
                return False

        X, y = [], []
        for pref in prefs:
            chosen_idx = pref.get('chosen_idx', 0)
            for i, voicing in enumerate(pref.get('candidates', [])):
                feats = self._extract_features(voicing, pref)
                X.append(feats)
                y.append(1 if i == chosen_idx else 0)

        X = np.array(X)
        y = np.array(y)

        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)

        model = GradientBoostingClassifier(n_estimators=100, max_depth=3,
                                           random_state=42)
        model.fit(X_scaled, y)

        with open(_ensure_parent(self.model_path), 'wb') as f:
            pickle.dump({'model': model, 'scaler': scaler}, f)

        pos_rate = y.mean()
        print(f"  Modelo entrenado: {len(prefs)} preferencias | "
              f"{len(X)} ejemplos | tasa_positiva={pos_rate:.2f}")
        print(f"  Guardado en: {self.model_path}")
        return True

    def stats(self):
        prefs = self.load_preferences()
        if not prefs:
            print("  No hay preferencias acumuladas.")
            return

        print(f"\n  ── Estadísticas de preferencias ──")
        print(f"  Total:      {len(prefs)} entradas")

        keys   = Counter(p.get('key','?') for p in prefs)
        arcs   = Counter(p.get('arc','?') for p in prefs)
        chosen = Counter(p.get('chosen_idx',0) for p in prefs)

        print(f"  Tonalidades: {dict(keys.most_common(5))}")
        print(f"  Arcos:       {dict(arcs)}")
        print(f"  Índice elegido: {dict(sorted(chosen.items()))}")

        tensions = [p.get('tension',0.5) for p in prefs]
        print(f"  Tensión media: {np.mean(tensions):.2f} ± {np.std(tensions):.2f}")


# ══════════════════════════════════════════════════════════════════════════════
#  MIDI WRITER
# ══════════════════════════════════════════════════════════════════════════════

class MIDIWriter:
    """
    Escribe el MIDI multitrack de salida (compatible con orchestrator.py)
    y los fingerprints JSON.
    """

    TRACK_PROGRAMS = {
        'Melody':        40,  # Violin
        'Counterpoint':  40,
        'Accompaniment': 42,  # Cello
        'Bass':          43,  # Contrabass
    }

    def __init__(self, tpb, tempo):
        self.tpb   = tpb
        self.tempo = tempo

    def write_midi(self, tracks_dict, sections_analysis, output_path):
        """
        Escribe MIDI tipo 1 con una pista por rol.
        Inserta marcadores de sección en la pista 0.
        """
        mid = MidiFile(type=1, ticks_per_beat=self.tpb)

        # Pista 0: tempo + marcadores de sección
        tempo_track = MidiTrack()
        mid.tracks.append(tempo_track)
        tempo_track.name = 'Tempo'
        _write_tempo_and_markers(tempo_track, self.tempo, sections_analysis)

        # Pistas de instrumentos
        track_order = ['Melody', 'Counterpoint', 'Accompaniment', 'Bass']
        for ch, name in enumerate(track_order):
            notes = tracks_dict.get(name, [])
            track = MidiTrack()
            mid.tracks.append(track)
            track.name = name

            prog = self.TRACK_PROGRAMS.get(name, 40)
            track.append(Message('program_change', channel=ch,
                                 program=prog, time=0))

            # Convertir notas absolutas → delta
            events = []
            for t, p, d, v in notes:
                events.append((t,     'on',  p, v))
                events.append((t + d, 'off', p, 0))
            events.sort(key=lambda x: (x[0], 0 if x[1]=='off' else 1))

            prev = 0
            for tick, etype, pitch, vel in events:
                delta = tick - prev
                prev  = tick
                if etype == 'on':
                    track.append(Message('note_on',  channel=ch,
                                         note=pitch, velocity=vel, time=delta))
                else:
                    track.append(Message('note_off', channel=ch,
                                         note=pitch, velocity=0,  time=delta))

        _inherit_source_meta(mid)
        mid.save(_ensure_parent(output_path))
        return output_path

    def write_fingerprints(self, fps_data, base_path):
        """Escribe un fingerprint JSON por sección."""
        paths = []
        for fp, label in fps_data:
            p = f"{base_path}.sec{label}.fingerprint.json"
            with open(_ensure_parent(p), 'w', encoding='utf-8') as f:
                json.dump(fp, f, indent=2, ensure_ascii=False)
            paths.append(p)
        return paths


# ══════════════════════════════════════════════════════════════════════════════
#  INSTRUMENT ASSIGNER
#  Convierte las cuatro pistas de voz (Melody/Counterpoint/Accompaniment/Bass)
#  en un MIDI orquestal final con instrumentos reales, keyswitches, CC1/CC11
#  y percusión. No depende de orchestrator.py.
# ══════════════════════════════════════════════════════════════════════════════

# ── Rangos idiomáticos (MIDI note numbers) ───────────────────────────────────

INSTR_RANGES = {
    'violin1':    (55, 96),   # G3–C7
    'violin2':    (55, 91),   # G3–G6
    'viola':      (48, 84),   # C3–C6
    'cello':      (36, 76),   # C2–E5
    'contrabass': (28, 60),   # E1–C4
    'flute':      (60, 96),   # C4–C7
    'oboe':       (58, 91),   # Bb3–G6
    'clarinet':   (50, 94),   # D3–Bb6
    'bassoon':    (34, 75),   # Bb1–Eb5
    'horn':       (34, 77),   # Bb1–F5
    'trumpet':    (52, 82),   # E3–Bb5
    'trombone':   (34, 72),   # Bb1–C5
}

INSTR_SWEET = {
    'violin1':    (62, 88),
    'violin2':    (60, 84),
    'viola':      (55, 79),
    'cello':      (43, 72),
    'contrabass': (33, 52),
    'flute':      (65, 90),
    'oboe':       (62, 86),
    'clarinet':   (55, 86),
    'bassoon':    (38, 67),
    'horn':       (40, 70),
    'trumpet':    (56, 77),
    'trombone':   (40, 67),
}

INSTR_FAMILY = {
    'violin1': 'strings', 'violin2': 'strings', 'viola': 'strings',
    'cello': 'strings', 'contrabass': 'strings',
    'flute': 'winds', 'oboe': 'winds', 'clarinet': 'winds', 'bassoon': 'winds',
    'horn': 'brass', 'trumpet': 'brass', 'trombone': 'brass',
}

GM_PROGRAMS = {
    'violin1': 40, 'violin2': 40, 'viola': 41, 'cello': 42, 'contrabass': 43,
    'flute': 73, 'oboe': 68, 'clarinet': 71, 'bassoon': 70,
    'horn': 60, 'trumpet': 56, 'trombone': 57,
    'timpani': 47,
}

INSTR_DISPLAY = {
    'violin1': 'Violin I', 'violin2': 'Violin II', 'viola': 'Viola',
    'cello': 'Cello', 'contrabass': 'Contrabajo',
    'flute': 'Flauta', 'oboe': 'Oboe', 'clarinet': 'Clarinete', 'bassoon': 'Fagot',
    'horn': 'Trompa', 'trumpet': 'Trompeta', 'trombone': 'Trombón',
}

# ── Plantillas ────────────────────────────────────────────────────────────────
# source: pista de voz de la que toma el material
# role:   melody | counterpoint | accompaniment | bass | pad | melody_double | bass_double
# section_filter: lista de labels de sección; None = todas
# octave_shift: desplazamiento en octavas (entero)

ORCH_TEMPLATES = {
    'strings_only': [
        {'name': 'violin1',    'source': 'Melody',        'role': 'melody',        'ch': 0},
        {'name': 'violin2',    'source': 'Counterpoint',  'role': 'counterpoint',  'ch': 1},
        {'name': 'viola',      'source': 'Accompaniment', 'role': 'accompaniment', 'ch': 2},
        {'name': 'cello',      'source': 'Bass',          'role': 'bass',          'ch': 3},
        {'name': 'contrabass', 'source': 'Bass',          'role': 'bass',          'ch': 4, 'octave_shift': -1},
    ],
    'chamber': [
        {'name': 'violin1',    'source': 'Melody',        'role': 'melody',        'ch': 0},
        {'name': 'violin2',    'source': 'Counterpoint',  'role': 'counterpoint',  'ch': 1},
        {'name': 'viola',      'source': 'Accompaniment', 'role': 'accompaniment', 'ch': 2},
        {'name': 'cello',      'source': 'Bass',          'role': 'bass',          'ch': 3},
        {'name': 'contrabass', 'source': 'Bass',          'role': 'bass',          'ch': 4, 'octave_shift': -1},
        {'name': 'oboe',       'source': 'Melody',        'role': 'melody_double', 'ch': 5, 'section_filter': 'first_last'},
        {'name': 'clarinet',   'source': 'Counterpoint',  'role': 'counterpoint',  'ch': 6, 'section_filter': 'middle'},
        {'name': 'bassoon',    'source': 'Bass',          'role': 'bass_double',   'ch': 7, 'section_filter': 'middle'},
        {'name': 'horn',       'source': 'Accompaniment', 'role': 'pad',           'ch': 8, 'section_filter': 'climax'},
    ],
    'full': [
        {'name': 'violin1',    'source': 'Melody',        'role': 'melody',        'ch': 0},
        {'name': 'violin2',    'source': 'Counterpoint',  'role': 'counterpoint',  'ch': 1},
        {'name': 'viola',      'source': 'Accompaniment', 'role': 'accompaniment', 'ch': 2},
        {'name': 'cello',      'source': 'Bass',          'role': 'bass',          'ch': 3},
        {'name': 'contrabass', 'source': 'Bass',          'role': 'bass',          'ch': 4, 'octave_shift': -1},
        {'name': 'flute',      'source': 'Melody',        'role': 'melody_double', 'ch': 5, 'section_filter': 'outer'},
        {'name': 'oboe',       'source': 'Melody',        'role': 'melody_double', 'ch': 6, 'section_filter': 'first'},
        {'name': 'clarinet',   'source': 'Counterpoint',  'role': 'counterpoint',  'ch': 7},
        {'name': 'bassoon',    'source': 'Bass',          'role': 'bass_double',   'ch': 8},
        {'name': 'horn',       'source': 'Accompaniment', 'role': 'pad',           'ch': 10, 'section_filter': 'high_tension'},
        {'name': 'trumpet',    'source': 'Melody',        'role': 'melody_double', 'ch': 11, 'section_filter': 'peak'},
        {'name': 'trombone',   'source': 'Accompaniment', 'role': 'pad',           'ch': 12, 'section_filter': 'high_tension'},
    ],
}
def build_contrasting_orchestrations(section, n=2, base_template='chamber',
                                      include_strings_only=True,
                                      section_index=0):
    """
    Genera N orquestaciones contrastantes para una sección.

    Toma decisiones contextuales según tensión y arco:

    [1] strings_only aparece cuando tiene sentido para la sección,
        no siempre ni nunca. Criterios:
          · tensión baja + arco neutral/fall → cuerdas solas idiomáticas
          · tensión alta + arco arch/rise → cuerdas solas demasiado suaves
          · sección de 1-2 barras → cuerdas solas dan más claridad

    [2] Cuando un viento conduce la melodía, el acompañamiento varía:
          · tensión baja  → pizzicato en cuerdas (ligero, no compite)
          · tensión media → cuerdas en sustained + horn pad (color)
          · tensión alta  → tutti legato (el viento emerge sobre la masa)
          · arco rise     → cuerdas muted/portato aumentando
          · arco fall     → cuerdas disminuyendo, viento solo al final

    Cada orquestación devuelta es un dict con:
      label, template_name, template, texture, register_shift, melody_instr,
      accomp_texture  (textura del acompañamiento, puede diferir de melody)
    """
    tension  = section['tension_curve']['mean']
    arc      = section.get('arc', 'neutral')
    n_bars   = section.get('n_bars', 4)
    t_entry  = section['tension_curve'].get('entry', tension)
    t_exit   = section['tension_curve'].get('exit', tension)

    # ── Decisión contextual: ¿incluir strings_only? ─────────────────────────
    # Solo se añade al pool si tiene sentido musical para esta sección
    use_strings_only = include_strings_only and (
        tension < 0.50                            # baja/media tensión
        or n_bars <= 2                            # sección corta: claridad > masa
        or (arc == 'fall' and t_exit < 0.3)      # resolución final
    )
    # strings_only se excluye explícitamente solo en clímax (alta tensión + arch)
    if tension > 0.65 and arc in ('arch', 'high'):
        use_strings_only = False

    # ── Función de acompañamiento contextual ────────────────────────────────
    def accomp_for_wind(melody_instr):
        """
        Devuelve (accomp_texture, template_adjustments) según el contexto.
        template_adjustments es una lista de (name, key, value) para
        modificar cfgs del template base.
        """
        if tension < 0.35:
            # Tensión baja: pizzicato — el viento emerge nítido
            return 'pizzicato', []
        elif tension < 0.60:
            if arc in ('rise', 'arch'):
                # Crescendo: cuerdas portato que van aumentando
                return 'portato', []
            else:
                # Estable: cuerdas sustained, horn de color
                return 'sustain', [('horn', 'section_filter', None)]
        else:
            if arc in ('arch', 'high'):
                # Tutti fortissimo: el viento conduce sobre la masa
                return 'legato', [
                    ('horn',     'section_filter', None),
                    ('trombone', 'section_filter', None),
                ]
            else:
                # Alta tensión estable: tremolo en cuerdas, viento arriba
                return 'tremolo', []

    # ── Pool de perfiles ─────────────────────────────────────────────────────
    # (label, template_name, melody_instr, texture, reg_shift)

    all_profiles = []

    # Cuerdas solas (solo si use_strings_only)
    if use_strings_only:
        if tension < 0.35:
            all_profiles += [
                ('Cuerdas pizzicato', 'strings_only', None, 'pizzicato', 0),
                ('Cuerdas portato',   'strings_only', None, 'portato',   0),
            ]
        elif tension < 0.60:
            all_profiles += [
                ('Cuerdas legato',    'strings_only', None, 'legato',  0),
                ('Cuerdas portato',   'strings_only', None, 'portato', 0),
            ]
        else:
            all_profiles += [
                ('Cuerdas tremolo',   'strings_only', None, 'tremolo', 0),
                ('Cuerdas legato',    'strings_only', None, 'legato',  +12),
            ]

    # Chamber con vientos
    if tension < 0.50:
        all_profiles += [
            ('Cámara: oboe conduce',      'chamber', 'oboe',     'legato',   0),
            ('Cámara: clarinete conduce', 'chamber', 'clarinet', 'portato',  0),
            ('Cámara: violín legato',     'chamber', None,       'legato',   0),
            ('Cámara: tutti pizzicato',   'chamber', None,       'pizzicato',0),
        ]
    else:
        all_profiles += [
            ('Cámara: oboe fortissimo',   'chamber', 'oboe',  'legato',   0),
            ('Cámara: violín tremolo',    'chamber', None,    'tremolo',  0),
            ('Cámara: tutti sustain',     'chamber', None,    'sustain',  0),
        ]

    # Full orchestra
    if tension > 0.40 or arc in ('arch', 'rise'):
        all_profiles += [
            ('Tutti: flauta conduce',     'full', 'flute',  'legato',  +12),
            ('Tutti: oboe conduce',       'full', 'oboe',   'sustain',   0),
            ('Tutti: fortissimo',         'full', None,     'tremolo',   0),
            ('Tutti: cuerdas + vientos',  'full', None,     'legato',    0),
        ]
    else:
        all_profiles += [
            ('Tutti: oboe ligero',        'full', 'oboe',  'portato',   0),
            ('Tutti: cuerdas + maderas',  'full', None,    'sustain',   0),
        ]

    # Registro agudo o grave como opción extra de contraste
    if arc == 'rise' and tension > 0.45:
        all_profiles.append(
            ('Cámara: registro agudo',    'chamber', None, 'legato', +12))
    elif arc == 'fall' and tension < 0.55:
        all_profiles.append(
            ('Cuerdas registro grave',    'strings_only', None, 'portato', -12))

    # ── Ordenar por idoneidad para la sección ───────────────────────────────
    def profile_score(prof):
        _, tmpl, mel, tex, reg = prof
        s = 0.0
        # Tensión → textura
        if tension < 0.35:
            s += 2 if tex in ('pizzicato', 'portato') else 0
        elif tension > 0.65:
            s += 2 if tex in ('tremolo', 'legato', 'sustain') else 0
        else:
            s += 1 if tex in ('portato', 'sustain', 'legato') else 0
        # Arco → registro
        if arc == 'rise':   s += 1 if reg >= 0  else 0
        if arc == 'fall':   s += 1 if reg <= 0  else 0
        if arc == 'arch':   s += 1 if tmpl == 'full' else 0
        if arc == 'neutral':s += 1 if tmpl == 'chamber' else 0
        # Tamaño de sección
        if n_bars <= 2:     s += 1 if tmpl == 'strings_only' else 0
        return s

    all_profiles.sort(key=profile_score, reverse=True)

    # Rotación por índice de sección: garantiza variedad incluso cuando
    # tensión y arco son similares entre secciones consecutivas.
    # Se rota el pool después de ordenar, desplazando el punto de inicio.
    if section_index > 0 and len(all_profiles) > n:
        rotate_by = section_index % max(1, len(all_profiles) // 2)
        all_profiles = all_profiles[rotate_by:] + all_profiles[:rotate_by]

    # ── Seleccionar N perfiles maximalmente distintos ────────────────────────
    def distance(p1, p2):
        _, t1, m1, x1, r1 = p1
        _, t2, m2, x2, r2 = p2
        d = 0
        if t1 != t2:           d += 2
        if (m1 is None) != (m2 is None): d += 2
        if m1 and m2 and m1 != m2:       d += 1
        if x1 != x2:           d += 1
        if abs(r1 - r2) >= 12: d += 1
        return d

    selected = [all_profiles[0]]
    for prof in all_profiles[1:]:
        if len(selected) >= n:
            break
        if min(distance(prof, s) for s in selected) >= 2:
            selected.append(prof)

    for prof in all_profiles:
        if len(selected) >= n:
            break
        if prof not in selected:
            selected.append(prof)

    # ── Construir templates dinámicos ────────────────────────────────────────
    results = []
    for label, tmpl_name, melody_instr, texture, reg_shift in selected[:n]:
        base = [dict(cfg) for cfg in ORCH_TEMPLATES.get(
                    tmpl_name, ORCH_TEMPLATES['chamber'])]

        accomp_texture = texture
        if melody_instr and melody_instr != 'violin1':
            # Viento conduce: decidir acompañamiento contextualmente
            accomp_texture, adjustments = accomp_for_wind(melody_instr)

            for cfg in base:
                if cfg['name'] == 'violin1':
                    cfg['role']   = 'melody_double'
                    cfg['source'] = 'Melody'
                if cfg['name'] == melody_instr:
                    cfg['role']   = 'melody'
                    cfg['source'] = 'Melody'
                    cfg.pop('section_filter', None)

            # Aplicar ajustes de acompañamiento al template
            for instr_name, key, value in adjustments:
                for cfg in base:
                    if cfg['name'] == instr_name:
                        if value is None:
                            cfg.pop(key, None)
                        else:
                            cfg[key] = value

        results.append({
            'label':          label,
            'template_name':  tmpl_name,
            'template':       base,
            'texture':        texture,
            'accomp_texture': accomp_texture,
            'register_shift': reg_shift,
            'melody_instr':   melody_instr or 'violin1',
        })

    return results



KS_TABLES = {
    'nucleus': {
        'strings': {'legato': 21, 'sustain': 22, 'tremolo': 23,
                    'spiccato': 24, 'pizzicato': 25, 'portato': 22},
        'winds':   {'legato': 21, 'sustain': 22, 'staccato': 23, 'portato': 22},
        'brass':   {'legato': 21, 'sustain': 22, 'staccato': 23, 'portato': 22},
    },
    'metropolis': {
        'strings': {'legato': 21, 'sustain': 22, 'tremolo': 23,
                    'spiccato': 24, 'col_legno': 25, 'portato': 22, 'pizzicato': -1},
        'winds':   {'sustain': 21, 'staccato': 22, 'portato': 21, 'legato': -1},
        'brass':   {'legato': 21, 'sustain': 22, 'marcato_l': 23,
                    'marcato_s': 24, 'staccato': 25, 'swell': 26, 'portato': 22},
    },
    'generic': {
        'strings': {'legato': -1, 'sustain': -1, 'spiccato': -1,
                    'tremolo': -1, 'pizzicato': -1, 'portato': -1},
        'winds':   {'legato': -1, 'sustain': -1, 'staccato': -1, 'portato': -1},
        'brass':   {'legato': -1, 'sustain': -1, 'staccato': -1, 'portato': -1},
    },
}

# Umbrales de duración en beats para clasificar articulación
ART_THR = {'legato': 2.0, 'sustain': 0.75, 'portato': 0.4}

PERC_GM = {'kick': 36, 'snare': 38, 'crash': 49, 'sus_cym': 51, 'tamtam': 54}



# ══════════════════════════════════════════════════════════════════════════════
#  PERFILES EMOCIONALES
#  Cada perfil define una intención emocional como vector de 10 dimensiones.
#  Los perfiles se pueden mezclar, modular por contexto musical, y convertir
#  en parámetros concretos de orquestación.
# ══════════════════════════════════════════════════════════════════════════════

# Tabla de mezcla para texturas categóricas:
# blend_texture[A][B] = resultado al combinar A (dominante) con B (secundario)
TEXTURE_BLEND = {
    'legato':   {'legato':'legato', 'portato':'legato', 'sustain':'legato',
                 'tremolo':'legato', 'marcato':'sustain', 'staccato':'portato',
                 'col_legno':'portato', 'pizzicato':'portato'},
    'portato':  {'legato':'legato', 'portato':'portato', 'sustain':'portato',
                 'tremolo':'portato', 'marcato':'portato', 'staccato':'portato',
                 'col_legno':'portato', 'pizzicato':'pizzicato'},
    'sustain':  {'legato':'legato', 'portato':'portato', 'sustain':'sustain',
                 'tremolo':'sustain', 'marcato':'sustain', 'staccato':'portato',
                 'col_legno':'portato', 'pizzicato':'portato'},
    'tremolo':  {'legato':'legato', 'portato':'portato', 'sustain':'sustain',
                 'tremolo':'tremolo', 'marcato':'tremolo', 'staccato':'portato',
                 'col_legno':'tremolo', 'pizzicato':'portato'},
    'marcato':  {'legato':'sustain', 'portato':'portato', 'sustain':'sustain',
                 'tremolo':'tremolo', 'marcato':'marcato', 'staccato':'marcato',
                 'col_legno':'marcato', 'pizzicato':'staccato'},
    'staccato': {'legato':'portato', 'portato':'portato', 'sustain':'portato',
                 'tremolo':'portato', 'marcato':'marcato', 'staccato':'staccato',
                 'col_legno':'staccato', 'pizzicato':'pizzicato'},
    'col_legno':{'legato':'portato', 'portato':'portato', 'sustain':'portato',
                 'tremolo':'tremolo', 'marcato':'marcato', 'staccato':'staccato',
                 'col_legno':'col_legno', 'pizzicato':'pizzicato'},
    'pizzicato':{'legato':'portato', 'portato':'portato', 'sustain':'portato',
                 'tremolo':'portato', 'marcato':'staccato', 'staccato':'pizzicato',
                 'col_legno':'pizzicato', 'pizzicato':'pizzicato'},
}

# Familia de melodía por textura predominante
MELODY_FAMILY_FOR_TEXTURE = {
    'legato':    ['winds', 'strings'],
    'portato':   ['strings', 'winds'],
    'sustain':   ['strings', 'winds'],
    'tremolo':   ['strings'],
    'marcato':   ['brass', 'winds'],
    'staccato':  ['winds', 'brass'],
    'col_legno': ['strings'],
    'pizzicato': ['strings'],
}

# Instrumento preferido por familia y registro
MELODY_INSTR_BY_FAM_REG = {
    'strings': {0.0: 'cello',   0.5: 'violin2', 1.0: 'violin1'},
    'winds':   {0.0: 'bassoon', 0.5: 'clarinet', 1.0: 'flute'},
    'brass':   {0.0: 'trombone',0.5: 'horn',     1.0: 'trumpet'},
}

def _pick_melody_instr(family, register):
    """Elige el instrumento de melodía más apropiado para familia y registro."""
    opts = MELODY_INSTR_BY_FAM_REG.get(family, MELODY_INSTR_BY_FAM_REG['strings'])
    keys = sorted(opts.keys())
    best = min(keys, key=lambda k: abs(k - register))
    return opts[best]


class EmotionalProfile:
    """
    Perfil emocional como vector de 10 dimensiones continuas.
    Soporta mezcla (blend), adaptación al contexto musical, y
    conversión a parámetros de orquestación concretos.

    Dimensiones:
      register      0.0=muy grave … 1.0=muy agudo
      density       0.0=solo … 1.0=tutti
      texture       str categórico (dominante)
      texture_alt   str categórico (secundario, para blend)
      dynamics      0.0=ppp … 1.0=fff
      melody_family str: strings/winds/brass
      percussion    str: none/timpani/full
      spread        0.0=voicing cerrado … 1.0=muy abierto
      humanize      0.0=preciso … 1.0=muy expresivo
      mode_sens     sensibilidad a modo: +1=amplifica mayor/menor, 0=neutro
      tempo_sens    sensibilidad a tempo: +1=más energía con tempo rápido
    """

    def __init__(self, name, register, density, texture, dynamics,
                 melody_family, percussion, spread, humanize,
                 mode_sens=0.0, tempo_sens=0.0, texture_alt=None,
                 description=''):
        self.name          = name
        self.register      = float(register)
        self.density       = float(density)
        self.texture       = texture
        self.texture_alt   = texture_alt or texture
        self.dynamics      = float(dynamics)
        self.melody_family = melody_family
        self.percussion    = percussion
        self.spread        = float(spread)
        self.humanize      = float(humanize)
        self.mode_sens     = float(mode_sens)
        self.tempo_sens    = float(tempo_sens)
        self.description   = description

    # ── Mezcla entre perfiles ────────────────────────────────────────────────

    def blend(self, other, weight_self=0.5):
        """
        Mezcla este perfil con otro.
        weight_self: peso de este perfil (0.0–1.0); el otro recibe 1-weight_self.
        Dimensiones continuas: interpolación lineal.
        Dimensiones categóricas: el perfil dominante (mayor peso) manda,
          con blend_texture para suavizar la transición.
        """
        w1, w2 = weight_self, 1.0 - weight_self
        dominant, recessive = (self, other) if w1 >= w2 else (other, self)
        w_dom = max(w1, w2)

        # Textura: dominante + tabla de mezcla
        tex = TEXTURE_BLEND.get(dominant.texture, {}).get(
            recessive.texture, dominant.texture)

        # Familia de melodía: la del dominante, salvo si el peso es muy equilibrado
        if abs(w1 - w2) < 0.15:
            # Cerca de 50/50: elegir la familia que más contrasta
            mel_fam = (self.melody_family if self.melody_family != other.melody_family
                       else dominant.melody_family)
        else:
            mel_fam = dominant.melody_family

        # Percusión: la del dominante
        perc = dominant.percussion

        return EmotionalProfile(
            name        = f"{self.name}×{other.name}",
            register    = w1*self.register  + w2*other.register,
            density     = w1*self.density   + w2*other.density,
            texture     = tex,
            texture_alt = recessive.texture,
            dynamics    = w1*self.dynamics  + w2*other.dynamics,
            melody_family= mel_fam,
            percussion  = perc,
            spread      = w1*self.spread    + w2*other.spread,
            humanize    = w1*self.humanize  + w2*other.humanize,
            mode_sens   = w1*self.mode_sens + w2*other.mode_sens,
            tempo_sens  = w1*self.tempo_sens+ w2*other.tempo_sens,
            description = f"Mezcla {weight_self:.0%} {self.name} + {1-weight_self:.0%} {other.name}",
        )

    # ── Adaptación al contexto ───────────────────────────────────────────────

    def adapt(self, section, tempo_bpm):
        """
        Modula el perfil según el contexto musical de la sección.
        Devuelve un nuevo EmotionalProfile adaptado (no modifica self).

        Factores de adaptación:
          · Modo mayor/menor: afecta dinámica y registro según mode_sens
          · Tempo: afecta humanize y textura según tempo_sens
          · Tensión de la sección: amplifica o atenúa energía
          · Arco emocional: sesga hacia el extremo de mayor/menor energía
        """
        key_mode = section.get('key_mode', 'major')
        tension  = section['tension_curve']['mean']
        arc      = section.get('arc', 'neutral')

        # Clonar dimensiones
        reg  = self.register
        dyn  = self.dynamics
        dens = self.density
        hum  = self.humanize
        tex  = self.texture
        spr  = self.spread

        # ── Modo ─────────────────────────────────────────────────────────────
        if self.mode_sens != 0.0:
            if key_mode == 'minor':
                # Menor: oscurece el perfil (baja registro y dinámica si sens>0)
                reg  = np.clip(reg  - 0.10 * self.mode_sens, 0, 1)
                dyn  = np.clip(dyn  - 0.08 * self.mode_sens, 0, 1)
            else:
                # Mayor: ilumina el perfil
                reg  = np.clip(reg  + 0.08 * self.mode_sens, 0, 1)
                dyn  = np.clip(dyn  + 0.06 * self.mode_sens, 0, 1)

        # ── Tempo ─────────────────────────────────────────────────────────────
        if self.tempo_sens != 0.0:
            # Normalizar tempo: 60=lento(0.0), 120=normal(0.5), 180=rápido(1.0)
            tempo_norm = np.clip((tempo_bpm - 60) / 120.0, 0, 1)
            tempo_delta = (tempo_norm - 0.5) * self.tempo_sens
            dyn  = np.clip(dyn  + tempo_delta * 0.15, 0, 1)
            hum  = np.clip(hum  - tempo_delta * 0.10, 0.02, 0.40)
            # Tempo muy rápido con textura legato → portato
            if tempo_bpm > 140 and tex == 'legato':
                tex = 'portato'
            # Tempo muy lento con textura staccato → portato
            if tempo_bpm < 60 and tex in ('staccato', 'col_legno'):
                tex = 'portato'

        # ── Tensión de la sección ────────────────────────────────────────────
        # Amplifica el componente de energía del perfil
        energy = (dyn + dens) / 2.0
        tension_delta = (tension - 0.5) * 0.20
        dyn  = np.clip(dyn  + tension_delta, 0, 1)
        dens = np.clip(dens + tension_delta * 0.5, 0, 1)

        # ── Arco emocional ───────────────────────────────────────────────────
        if arc == 'rise':
            dyn  = np.clip(dyn  + 0.05, 0, 1)
            reg  = np.clip(reg  + 0.05, 0, 1)
        elif arc == 'fall':
            dyn  = np.clip(dyn  - 0.05, 0, 1)
            hum  = np.clip(hum  + 0.05, 0, 0.40)
        elif arc == 'arch':
            dyn  = np.clip(dyn  + 0.08, 0, 1)
        elif arc == 'high':
            dens = np.clip(dens + 0.08, 0, 1)

        return EmotionalProfile(
            name         = self.name + '_ctx',
            register     = float(reg),
            density      = float(dens),
            texture      = tex,
            texture_alt  = self.texture_alt,
            dynamics     = float(dyn),
            melody_family= self.melody_family,
            percussion   = self.percussion,
            spread       = float(spr),
            humanize     = float(hum),
            mode_sens    = self.mode_sens,
            tempo_sens   = self.tempo_sens,
            description  = self.description,
        )

    # ── Conversión a parámetros de orquestación ──────────────────────────────

    def to_orchestration(self, section, sections_all):
        """
        Convierte el perfil en un dict compatible con build_contrasting_orchestrations
        y con los parámetros de InstrumentAssigner.
        Devuelve un dict con: template_name, template, texture, accomp_texture,
          register_shift, melody_instr, dynamics_cc1, no_perc, humanize.
        """
        # Template según densidad
        if self.density < 0.35:
            tmpl_name = 'strings_only'
        elif self.density < 0.70:
            tmpl_name = 'chamber'
        else:
            tmpl_name = 'full'

        # Instrumento de melodía según familia y registro
        melody_instr = _pick_melody_instr(self.melody_family, self.register)

        # Register shift: convierte 0–1 a semitones (-12 … +12)
        reg_shift = int((self.register - 0.5) * 24)
        reg_shift = max(-12, min(12, reg_shift))
        # Redondear a octava o cero (más musical)
        if abs(reg_shift) < 6:
            reg_shift = 0
        elif reg_shift > 0:
            reg_shift = 12
        else:
            reg_shift = -12

        # Percusión
        no_perc = self.percussion == 'none'

        # CC1 base desde dinámica (escala ppp=20 … fff=115)
        dynamics_cc1 = int(20 + self.dynamics * 95)

        # Humanize
        humanize = float(np.clip(self.humanize, 0.02, 0.40))

        # Construir template dinámico
        base = [dict(cfg) for cfg in ORCH_TEMPLATES.get(
                    tmpl_name, ORCH_TEMPLATES['chamber'])]

        # Reasignar instrumento de melodía
        if melody_instr not in ('violin1',):
            for cfg in base:
                if cfg['name'] == 'violin1':
                    cfg['role']   = 'melody_double'
                    cfg['source'] = 'Melody'
                if cfg['name'] == melody_instr:
                    cfg['role']   = 'melody'
                    cfg['source'] = 'Melody'
                    cfg.pop('section_filter', None)

        # vel_scale: escala de velocidad desde dinámica del perfil
        # pp(0.10)→0.45  mp(0.38)→0.65  mf(0.55)→0.80  ff(0.75)→1.10  fff(0.90)→1.35
        vel_scale = 0.40 + self.dynamics * 1.05

        return {
            'label':          self.description or self.name,
            'template_name':  tmpl_name,
            'template':       base,
            'texture':        self.texture,
            'accomp_texture': self.texture_alt,
            'forced_texture': self.texture,      # fuerza articulación en InstrumentAssigner
            'vel_scale':      float(vel_scale),  # escala velocidades de notas
            'register_shift': reg_shift,
            'melody_instr':   melody_instr,
            'dynamics_cc1':   dynamics_cc1,
            'no_perc':        no_perc,
            'humanize':       humanize,
            'spread':         self.spread,
        }

    def __repr__(self):
        return (f"EmotionalProfile({self.name}: reg={self.register:.2f} "
                f"dens={self.density:.2f} tex={self.texture} "
                f"dyn={self.dynamics:.2f} fam={self.melody_family})")


# ── Catálogo de perfiles ──────────────────────────────────────────────────────
# 12 perfiles cubriendo los 4 cuadrantes del espacio energía×valencia,
# con distancia mínima de 3 dimensiones entre cualquier par.

EMOTIONAL_PROFILES = {

    # ── Energía alta / Valencia positiva ─────────────────────────────────────

    'épico': EmotionalProfile(
        # full + trompeta + marcato + fff + percusión completa
        name='épico', description='Tutti fortissimo, trompeta, metales heroicos, percusión solemne',
        register=0.90, density=1.0,  texture='marcato',   texture_alt='sustain',
        dynamics=0.90, melody_family='brass',   percussion='full',
        spread=0.85,   humanize=0.04, mode_sens=0.3,  tempo_sens=0.4,
    ),
    'heroico': EmotionalProfile(
        # chamber + trompa + portato + ff + timbal  (más íntimo que épico)
        name='heroico', description='Chamber brass+cuerdas, trompa, portato enérgico, timbal',
        register=0.65, density=0.65, texture='portato',   texture_alt='legato',
        dynamics=0.75, melody_family='brass',   percussion='timpani',
        spread=0.70,   humanize=0.09, mode_sens=0.2,  tempo_sens=0.3,
    ),
    'festivo': EmotionalProfile(
        # chamber + flauta + staccato + mf + sin percusión
        name='festivo', description='Maderas brillantes en staccato, flauta, ligero y rítmico',
        register=0.92, density=0.50, texture='staccato',  texture_alt='portato',
        dynamics=0.70, melody_family='winds',   percussion='none',
        spread=0.60,   humanize=0.14, mode_sens=0.5,  tempo_sens=0.5,
    ),

    # ── Energía alta / Valencia negativa ─────────────────────────────────────

    'agresivo': EmotionalProfile(
        # full + cuerdas col_legno + ffffff + percusión densa + spread cerrado
        name='agresivo', description='Col legno en cuerdas, violín agresivo, percusión densa',
        register=0.70, density=1.0,  texture='col_legno', texture_alt='spiccato',
        dynamics=0.96, melody_family='strings',  percussion='full',
        spread=0.25,   humanize=0.03, mode_sens=-0.2, tempo_sens=0.5,
    ),
    'tenso': EmotionalProfile(
        # full + cuerdas tremolo + ff + timbal + register agudo
        name='tenso', description='Tremolo en cuerdas, suspense, timbal, sin maderas suaves',
        register=0.82, density=0.75, texture='tremolo',   texture_alt='sustain',
        dynamics=0.70, melody_family='strings',  percussion='timpani',
        spread=0.45,   humanize=0.05, mode_sens=-0.3, tempo_sens=0.2,
    ),
    'urgente': EmotionalProfile(
        # chamber + clarinete + staccato + mf + sin percusión + muy rápido
        name='urgente', description='Clarinete staccato, carácter de huida, ritmo urgente',
        register=0.55, density=0.55, texture='staccato',  texture_alt='portato',
        dynamics=0.65, melody_family='winds',   percussion='none',
        spread=0.38,   humanize=0.06, mode_sens=-0.1, tempo_sens=0.7,
    ),

    # ── Energía baja / Valencia positiva ─────────────────────────────────────

    'romántico': EmotionalProfile(
        # chamber + oboe + legato + mf + mucho humanize + sin percusión
        name='romántico', description='Oboe cantabile, legato expresivo, chamber cálido',
        register=0.60, density=0.55, texture='legato',    texture_alt='sustain',
        dynamics=0.56, melody_family='winds',   percussion='none',
        spread=0.68,   humanize=0.26, mode_sens=0.4,  tempo_sens=-0.2,
    ),
    'lírico': EmotionalProfile(
        # strings_only + violin1 + legato + mp + máximo humanize
        name='lírico', description='Violín solo con vibrato amplio, frases largas, strings only',
        register=0.68, density=0.35, texture='legato',    texture_alt='portato',
        dynamics=0.50, melody_family='strings',  percussion='none',
        spread=0.55,   humanize=0.35, mode_sens=0.3,  tempo_sens=-0.3,
    ),
    'sereno': EmotionalProfile(
        # strings_only + violin2 + portato + pp + spread máximo (diferencia clave vs nostálgico)
        name='sereno', description='Cuerdas solas portato ppp, gran apertura, etéreo',
        register=0.50, density=0.28, texture='portato',   texture_alt='legato',
        dynamics=0.15, melody_family='strings',  percussion='none',
        spread=0.92,   humanize=0.19, mode_sens=0.2,  tempo_sens=-0.4,
    ),

    # ── Energía baja / Valencia negativa ─────────────────────────────────────

    'nostálgico': EmotionalProfile(
        # chamber + viola (violin2) + portato + mp + registro grave-medio
        name='nostálgico', description='Viola portato cálida, registro grave, chamber oscuro',
        register=0.30, density=0.42, texture='portato',   texture_alt='legato',
        dynamics=0.36, melody_family='strings',  percussion='none',
        spread=0.44,   humanize=0.24, mode_sens=-0.3, tempo_sens=-0.3,
    ),
    'melancólico': EmotionalProfile(
        # strings_only + cello + sustain + pp + registro muy grave
        name='melancólico', description='Cello sustain, registro grave, cuerdas solas, pp',
        register=0.18, density=0.35, texture='sustain',   texture_alt='portato',
        dynamics=0.20, melody_family='strings',  percussion='none',
        spread=0.42,   humanize=0.24, mode_sens=-0.5, tempo_sens=-0.4,
    ),
    'lúgubre': EmotionalProfile(
        # strings_only + cello + tremolo + ppp + muy grave + mínimo spread
        name='lúgubre', description='Cello tremolo sotto voce, ppp, registro muy grave',
        register=0.04, density=0.28, texture='tremolo',   texture_alt='legato',
        dynamics=0.09, melody_family='strings',  percussion='none',
        spread=0.32,   humanize=0.13, mode_sens=-0.6, tempo_sens=-0.2,
    ),
}


def parse_caracter(spec, sections):
    """
    Parsea el argumento --caracter en un dict {label_seccion: EmotionalProfile}.

    Formatos soportados:
      nostálgico                          → toda la pieza
      nostálgico:0.7,épico:0.3           → mezcla, toda la pieza
      A:nostálgico,B:épico               → por sección
      A:nostálgico:0.6+épico:0.4,B:sereno → por sección con mezcla
    """
    if not spec:
        return {}

    section_labels = [s['label'] for s in sections]
    result = {}

    def parse_blend(blend_str):
        """Parsea 'nostálgico:0.7+épico:0.3' o 'nostálgico' en EmotionalProfile."""
        parts = blend_str.strip().split('+')
        profiles_weights = []
        for part in parts:
            tokens = part.strip().split(':')
            name = tokens[0].strip()
            weight = float(tokens[1]) if len(tokens) > 1 else None
            if name not in EMOTIONAL_PROFILES:
                raise ValueError(f"Perfil desconocido: '{name}'. "
                                 f"Disponibles: {list(EMOTIONAL_PROFILES.keys())}")
            profiles_weights.append((EMOTIONAL_PROFILES[name], weight))

        # Normalizar pesos
        weights = [w for _, w in profiles_weights]
        if any(w is None for w in weights):
            # Sin pesos explícitos: distribuir uniformemente
            n = len(profiles_weights)
            profiles_weights = [(p, 1.0/n) for p, _ in profiles_weights]
        else:
            total = sum(weights)
            profiles_weights = [(p, w/total) for p, w in profiles_weights]

        # Mezclar
        if len(profiles_weights) == 1:
            return profiles_weights[0][0]
        base_p, base_w = profiles_weights[0]
        result_p = base_p
        accumulated_w = base_w
        for p, w in profiles_weights[1:]:
            total_w = accumulated_w + w
            result_p = result_p.blend(p, weight_self=accumulated_w/total_w)
            accumulated_w = total_w
        return result_p

    # Detectar si hay asignación por sección (contiene 'A:', 'B:', etc.)
    # Heurística: si hay un label de sección seguido de ':'
    has_section_assign = any(
        tok.strip().split(':')[0].strip() in section_labels
        for tok in spec.split(',')
        if ':' in tok
    )

    if has_section_assign:
        # Formato por sección: "A:nostálgico,B:épico" o "A:nos:0.6+ép:0.4,B:sereno"
        segments = []
        current = ''
        for ch in spec:
            if ch == ',':
                parts = current.split(':', 1)
                if parts[0].strip() in section_labels:
                    segments.append(current.strip())
                    current = ''
                else:
                    current += ch
            else:
                current += ch
        if current.strip():
            segments.append(current.strip())

        for seg in segments:
            colon_idx = seg.index(':')
            sec_label = seg[:colon_idx].strip()
            blend_str = seg[colon_idx+1:].strip()
            if sec_label in section_labels:
                result[sec_label] = parse_blend(blend_str)
    else:
        # Formato global: "nostálgico" o "nostálgico:0.7+épico:0.3"
        # Las comas no son separadores aquí — toda la especificación es una mezcla
        # Convertir "nostálgico:0.7,épico:0.3" → "nostálgico:0.7+épico:0.3"
        # (el usuario puede usar coma o + como separador de mezcla)
        global_spec = spec.replace(',', '+')
        profile = parse_blend(global_spec)
        for label in section_labels:
            result[label] = profile

    return result


def apply_caracter(caracter_map, section, tempo_bpm):
    """
    Obtiene el perfil emocional adaptado para una sección concreta.
    Devuelve un dict de orquestación listo para InstrumentAssigner,
    o None si no hay perfil para esta sección.
    """
    if not caracter_map:
        return None
    label = section['label']
    # Buscar perfil exacto o usar el más cercano en el mapa
    profile = caracter_map.get(label)
    if profile is None:
        # Si hay un solo perfil global (todas las secciones), usarlo
        if caracter_map:
            profile = next(iter(caracter_map.values()))
        else:
            return None
    # Adaptar al contexto musical de la sección
    adapted = profile.adapt(section, tempo_bpm)
    return adapted.to_orchestration(section, [section])


class InstrumentAssigner:
    """
    Toma las cuatro pistas de voz y las distribuye a instrumentos reales,
    aplicando rangos idiomáticos, keyswitches, CC1/CC11 y percusión.
    Genera directamente el MIDI orquestal final.
    """

    def __init__(self, tpb, tempo, template='chamber', library='nucleus',
                 no_perc=False, no_ks=False, no_cc=False,
                 humanize=0.1, dynamics_cc1_base=None,
                 forced_texture=None, vel_scale=1.0,
                 verbose=False,
                 trans_ticks=0, sec_start_tick=None, sec_end_tick=None,
                 prev_dyn_cc1=None, next_dyn_cc1=None,
                 prev_vel_scale=None, next_vel_scale=None):
        self.tpb               = tpb
        self.tempo             = tempo
        self.template          = ORCH_TEMPLATES.get(template, ORCH_TEMPLATES['chamber'])
        self.library           = library
        self.ks_table          = KS_TABLES.get(library, KS_TABLES['generic'])
        self.no_perc           = no_perc
        self.no_ks             = no_ks
        self.no_cc             = no_cc
        self.humanize          = humanize
        self.dynamics_cc1_base = dynamics_cc1_base
        # forced_texture: si se especifica, sobreescribe la articulación calculada
        # para todas las notas (usado por EmotionalProfile para col_legno, marcato, etc.)
        self.forced_texture    = forced_texture
        # vel_scale: escala todas las velocidades efectivas (0.5=muy suave, 1.5=muy fuerte)
        self.vel_scale         = float(vel_scale)
        self.verbose           = verbose

        # ── Suavizado opcional de transición entre secciones (--transition-beats) ──
        # trans_ticks=0 → comportamiento original (corte duro, sin rampa)
        self.trans_ticks       = trans_ticks
        self.sec_start_tick    = sec_start_tick
        self.sec_end_tick      = sec_end_tick
        self.prev_dyn_cc1      = prev_dyn_cc1     # dynamics_cc1_base de la sección anterior (o None)
        self.next_dyn_cc1      = next_dyn_cc1     # dynamics_cc1_base de la sección siguiente (o None)
        self.prev_vel_scale    = prev_vel_scale   # vel_scale de la sección anterior (o None)
        self.next_vel_scale    = next_vel_scale   # vel_scale de la sección siguiente (o None)

    def _ramped(self, cur, prev, nxt, t_on):
        """
        Interpola `cur` hacia `prev` al inicio de la sección y hacia `nxt`
        al final, dentro de una ventana de self.trans_ticks. Si trans_ticks
        es 0 o no hay valor vecino, devuelve `cur` sin cambios (comportamiento
        original / transición dura).
        """
        if not self.trans_ticks or cur is None:
            return cur
        # Rampa de entrada: mezcla con la sección anterior justo tras el corte
        if prev is not None and self.sec_start_tick is not None:
            d_in = t_on - self.sec_start_tick
            if 0 <= d_in < self.trans_ticks:
                frac = d_in / self.trans_ticks   # 0 al inicio → 1 tras la rampa
                return prev + (cur - prev) * frac
        # Rampa de salida: mezcla con la sección siguiente justo antes del corte
        if nxt is not None and self.sec_end_tick not in (None, float('inf')):
            d_out = self.sec_end_tick - t_on
            if 0 <= d_out < self.trans_ticks:
                frac = 1.0 - (d_out / self.trans_ticks)  # 0 lejos del borde → 1 en el borde
                return cur + (nxt - cur) * frac
        return cur

    # ── Utilidades ───────────────────────────────────────────────────────────

    def _beats(self, ticks):
        return ticks / self.tpb

    def _fit(self, pitch, name):
        """Transpone por octavas hasta que la nota cabe en el rango idiomático."""
        lo, hi   = INSTR_RANGES.get(name, (48, 84))
        sw_lo, sw_hi = INSTR_SWEET.get(name, (lo+5, hi-5))
        if lo <= pitch <= hi:
            return pitch
        for direction in [1, -1]:
            p = pitch
            for _ in range(4):
                p += 12 * direction
                if lo <= p <= hi:
                    if sw_lo <= p <= sw_hi:
                        return p
            p = pitch
            for _ in range(4):
                p -= 12 * direction
                if lo <= p <= hi:
                    return p
        return max(lo, min(hi, pitch))

    # Polifonía máxima idiomática por instrumento (una línea de viento = 1 voz;
    # la trompa se trata como sección de 4, el trombón como sección de 3).
    MAX_POLY = {'flute': 1, 'oboe': 1, 'clarinet': 1, 'bassoon': 1,
                'trumpet': 1, 'horn': 4, 'trombone': 3}

    def _limit_polyphony(self, notes, cap, role):
        """Adapta el material de piano a un instrumento con polifonía limitada.

        · Ataques simultáneos > cap: bajo → se quedan las más graves; melodía
          (cap=1) → la más aguda (skyline); resto (pads) → la más grave + las
          más agudas.
        · Solapes que superan cap: se acorta la nota activa más antigua en el
          ataque de la nueva (legato), como haría un instrumentista.
        Devuelve notas (t, pitch, dur, vel) ordenadas.
        """
        from collections import defaultdict
        by_t = defaultdict(list)
        for n in notes:
            by_t[n[0]].append(n)
        out = []
        active = []                                  # [t, p, dur, vel] mutables
        for t in sorted(by_t):
            grp = sorted(by_t[t], key=lambda n: n[1])
            # quitar duplicados de altura exacta
            seen, uniq = set(), []
            for n in grp:
                if n[1] not in seen:
                    seen.add(n[1]); uniq.append(n)
            grp = uniq
            if len(grp) > cap:
                if role in ('bass', 'bass_double'):
                    grp = grp[:cap]
                elif cap == 1:
                    grp = grp[-1:]
                else:
                    grp = grp[:1] + grp[-(cap - 1):]
            active = [a for a in active if a[0] + a[2] > t]
            while active and len(active) + len(grp) > cap:
                a = min(active, key=lambda x: x[0])
                a[2] = max(1, t - a[0])              # acortar: termina al entrar la nueva
                active.remove(a)
            for n in grp:
                m = [n[0], n[1], n[2], n[3]]
                out.append(m); active.append(m)
        return [tuple(m) for m in out]

    def _section_for(self, tick, sections):
        for s in sections:
            end = s['end_tick'] if s['end_tick'] else float('inf')
            if s['start_tick'] <= tick < end:
                return s
        return sections[-1]

    def _tension_at(self, tick, section):
        """Interpola la tensión dentro de una sección desde tension_full."""
        s, e   = section['start_tick'], section.get('end_tick')
        if not e:
            return section['tension_curve']['mean']
        dur    = max(e - s, 1)
        pos    = np.clip((tick - s) / dur, 0, 1)
        curve  = section.get('tension_full', [section['tension_curve']['mean']] * 16)
        idx    = min(int(pos * len(curve)), len(curve) - 1)
        return float(curve[idx])

    def _resolve_section_filter(self, filt, sections):
        """
        Convierte filtros semánticos a listas de labels concretos.
        Garantiza que siempre devuelve al menos 1 sección cuando hay material.
        """
        if filt is None:
            return None
        if isinstance(filt, list):
            return filt
        labels = [s['label'] for s in sections]
        n = len(labels)

        if filt == 'first':
            return [labels[0]]
        if filt == 'last':
            return [labels[-1]]
        if filt == 'first_last':
            return [labels[0], labels[-1]] if n > 1 else [labels[0]]
        if filt == 'outer':
            # Primera + última; con 3+ secciones añade también la penúltima
            result = {labels[0], labels[-1]}
            if n >= 3:
                result.add(labels[-2])
            return list(result)
        if filt == 'middle':
            return labels if n <= 2 else labels[1:-1]

        # 'high_tension': umbral bajo (0.45) para que siempre active algo
        if filt in ('high_tension', 'climax'):
            result = [s['label'] for s in sections
                      if s['tension_curve']['mean'] > 0.45
                      or s.get('arc', 'neutral') in ('arch', 'high', 'rise')]
            if not result:
                # Fallback: sección de mayor tensión
                result = [max(sections,
                              key=lambda s: s['tension_curve']['mean'])['label']]
            return result

        # 'peak': solo la sección de mayor tensión (para trompeta)
        if filt == 'peak':
            return [max(sections,
                        key=lambda s: s['tension_curve']['peak'])['label']]

        return None

    # ── Clasificación de articulación ────────────────────────────────────────

    def _articulation(self, note, prev_note, next_note, tension, family, role):
        t_on, pitch, dur_ticks, vel = note
        dur_beats = self._beats(dur_ticks)
        gap_beats = self._beats(t_on - (prev_note[0] + prev_note[2])) if prev_note else 1.0
        high = tension > 0.65
        low  = tension < 0.30

        # Si el perfil emocional fuerza una textura, usarla directamente
        # salvo que sea incompatible con la duración de la nota
        if self.forced_texture:
            ft = self.forced_texture
            # col_legno y pizzicato solo para notas cortas
            if ft in ('col_legno', 'pizzicato') and dur_beats >= ART_THR['legato']:
                ft = 'portato'
            # tremolo solo para cuerdas
            if ft == 'tremolo' and family not in ('strings',):
                ft = 'sustain'
            # marcato solo si la nota es suficientemente larga
            if ft in ('marcato', 'marcato_l', 'marcato_s') and dur_beats < ART_THR['sustain']:
                ft = 'staccato'
            return ft

        if family == 'strings':
            if role in ('melody', 'melody_double') and dur_beats >= ART_THR['legato'] and gap_beats < 0.25:
                return 'legato'
            if role in ('melody', 'melody_double') and dur_beats >= ART_THR['sustain']:
                return 'sustain'
            if high and dur_beats < ART_THR['portato']:
                return 'spiccato'
            if role == 'accompaniment' and high and dur_beats >= 1.0:
                return 'tremolo'
            # Pizzicato: solo notas cortas en acompañamiento de baja tensión
            if role == 'accompaniment' and low and dur_beats < ART_THR['sustain']:
                return 'pizzicato'
            if dur_beats >= ART_THR['legato']:
                return 'legato'
            if dur_beats >= ART_THR['portato']:
                return 'portato'
            return 'spiccato'

        if family == 'winds':
            if dur_beats >= ART_THR['legato'] and gap_beats < 0.2:
                return 'legato'
            if dur_beats >= ART_THR['sustain']:
                return 'sustain'
            if dur_beats >= ART_THR['portato']:
                return 'portato'
            return 'staccato'

        if family == 'brass':
            if dur_beats >= ART_THR['legato']:
                return 'marcato_l' if (high and dur_beats >= 2.0) else 'legato'
            if dur_beats >= ART_THR['sustain']:
                return 'sustain'
            return 'staccato'

        return 'sustain'

    # ── Procesado de un instrumento ──────────────────────────────────────────

    def _process(self, raw_notes, instr_cfg, sections, fingerprints):
        """
        Aplica rango, KS, CC y humanize a las notas de un instrumento.
        Devuelve lista de eventos (abs_tick, type, *data).
        """
        name    = instr_cfg['name']
        role    = instr_cfg.get('role', 'melody')
        family  = INSTR_FAMILY.get(name, 'strings')
        octsh   = instr_cfg.get('octave_shift', 0)
        filt    = self._resolve_section_filter(
                      instr_cfg.get('section_filter'), sections)
        ks_map  = self.ks_table.get(family, {})

        # Filtrar por sección
        if filt is not None:
            keep = []
            for s in sections:
                if s['label'] in filt:
                    st = s['start_tick']
                    en = s['end_tick'] if s['end_tick'] else float('inf')
                    keep += [(t,p,d,v) for t,p,d,v in raw_notes if st <= t < en]
            raw_notes = sorted(keep, key=lambda x: x[0])

        if not raw_notes:
            return []

        # Desplazamiento de octava
        if octsh:
            raw_notes = [(t, p + octsh*12, d, v) for t,p,d,v in raw_notes]

        # Instrumentos de polifonía limitada: ajustar al rango y reducir acordes
        # / solapes ANTES de generar eventos (evita acordes en vientos, 5-7 notas
        # simultáneas en la trompa y solapes en líneas monofónicas).
        cap = self.MAX_POLY.get(name)
        if cap is not None:
            raw_notes = [(t, self._fit(p, name), d, v) for t, p, d, v in raw_notes]
            raw_notes = self._limit_polyphony(raw_notes, cap, role)
            if not raw_notes:
                return []

        events     = []
        prev_art   = None
        prev_note  = None
        cc1_next   = raw_notes[0][0]
        last_cc1   = -1
        last_cc11  = 100   # estado continuo del swell de expresión (CC11)
        cc1_step   = self.tpb // 2   # cada corchea

        # CC inicial
        if not self.no_cc:
            init_sec = self._section_for(raw_notes[0][0], sections)
            init_t   = init_sec['tension_curve'].get('entry', 0.4)
            # Si hay dynamics_cc1_base del perfil emocional, usarlo como base
            # y modular con la tensión (±15 alrededor del base)
            if self.dynamics_cc1_base is not None:
                base = self._ramped(self.dynamics_cc1_base, self.prev_dyn_cc1,
                                     self.next_dyn_cc1, raw_notes[0][0])
                init_cc1 = int(np.clip(base + (init_t - 0.5) * 30, 15, 120))
            else:
                init_cc1 = int(np.clip(init_t * 100 + 15, 20, 115))
            events.append((raw_notes[0][0], 'cc', 1,  init_cc1))
            events.append((raw_notes[0][0], 'cc', 11, 100))
            last_cc1 = init_cc1

        for i, note in enumerate(raw_notes):
            t_on, pitch, dur_ticks, vel = note
            next_n = raw_notes[i+1] if i+1 < len(raw_notes) else None

            # Humanize
            if self.humanize > 0:
                jit = int(self.humanize * self.tpb * 0.04)
                if jit > 0:
                    t_on = max(0, t_on + random.randint(-jit, jit))

            # Rango idiomático
            pitch = self._fit(pitch, name)

            # Tensión
            sec     = self._section_for(t_on, sections)
            tension = self._tension_at(t_on, sec)

            # Articulación y KS
            art = self._articulation(note, prev_note, next_n, tension, family, role)
            if not self.no_ks and art != prev_art:
                ks = ks_map.get(art, ks_map.get('sustain', -1))
                if ks >= 0:
                    events.append((max(0, t_on - 5), 'ks', ks, 100))
                prev_art = art

            # CC1 periódico — modulado por tensión alrededor del base dinámico
            if not self.no_cc and t_on >= cc1_next:
                if self.dynamics_cc1_base is not None:
                    base = self._ramped(self.dynamics_cc1_base, self.prev_dyn_cc1,
                                         self.next_dyn_cc1, t_on)
                    cc1 = int(np.clip(base + (tension - 0.5) * 30, 15, 120))
                else:
                    cc1 = int(np.clip(tension * 100 + 15, 15, 120))
                if last_cc1 >= 0:
                    cc1 = int(np.clip(cc1, last_cc1 - 15, last_cc1 + 15))
                if cc1 != last_cc1:
                    events.append((t_on, 'cc', 1, cc1))
                    last_cc1 = cc1
                cc1_next = t_on + cc1_step

            # CC11 swell en notas largas — oscilación suave y continua,
            # sin caer a un suelo fijo (evita el "bombeo" nota a nota)
            if not self.no_cc and self._beats(dur_ticks) >= 1.5:
                mid_t  = t_on + dur_ticks // 2
                end_t  = t_on + int(dur_ticks * 0.85)
                target_peak = int(np.clip(last_cc11 * 0.4 + (vel * 1.1 + tension * 20) * 0.6,
                                           70, 127))
                target_end  = int(np.clip(target_peak - (12 + tension * 8), 65, 118))
                events.append((mid_t, 'cc', 11, target_peak))
                events.append((end_t, 'cc', 11, target_end))
                last_cc11 = target_end

            # Velocidad efectiva — escalada por vel_scale del perfil emocional
            if family in ('strings', 'brass') and art in ('legato', 'sustain', 'tremolo'):
                eff_vel = 80
            else:
                eff_vel = int(vel * (0.7 + tension * 0.5))
            eff_vel_scale = self._ramped(self.vel_scale, self.prev_vel_scale,
                                          self.next_vel_scale, t_on)
            eff_vel = int(np.clip(eff_vel * eff_vel_scale, 20, 127))

            events.append((t_on, 'note', pitch, eff_vel, dur_ticks))
            prev_note = note

        # El humanize desplaza los ataques ±unos ticks sin tocar las duraciones, lo
        # que reintroduce solapes en instrumentos de polifonía limitada: se
        # vuelve a recortar sobre los eventos finales.
        if cap is not None and self.humanize > 0:
            note_evs = [(e[0], e[2], e[4], e[3]) for e in events if e[1] == 'note']
            fixed = self._limit_polyphony(note_evs, cap, role)
            events = [e for e in events if e[1] != 'note'] + \
                     [(t, 'note', p, v, d) for t, p, d, v in fixed]
            events.sort(key=lambda e: e[0])

        return events

    # ── Percusión ────────────────────────────────────────────────────────────

    def _percussion(self, sections, fingerprints):
        if self.no_perc:
            return [], []

        tpb         = self.tpb
        ticks_bar   = tpb * 4
        timpani_evs = []
        gm_evs      = []
        pc_map      = {'C':0,'C#':1,'Db':1,'D':2,'D#':3,'Eb':3,'E':4,'F':5,
                       'F#':6,'Gb':6,'G':7,'G#':8,'Ab':8,'A':9,'A#':10,'Bb':10,'B':11}

        for sec_i, sec in enumerate(sections):
            fp      = fingerprints[sec_i] if sec_i < len(fingerprints) else {}
            arc     = sec.get('arc', 'neutral')
            tc      = sec['tension_curve']
            t_entry = tc.get('entry', 0.4)
            t_exit  = tc.get('exit', 0.4)
            t_peak  = tc.get('peak', 0.6)
            t_mean  = tc.get('mean', 0.5)
            n_bars  = sec.get('n_bars', 4)
            s_tick  = sec['start_tick']

            key_name = sec.get('key_name', 'C')
            key_pc   = pc_map.get(key_name, 0)
            # Tónica y dominante del timbal
            tonic_t = max(41, min(65, (3)*12 + key_pc))     # octava 2
            dom_t   = max(41, min(65, tonic_t + 7))

            for bar in range(n_bars):
                bar_tick = s_tick + bar * ticks_bar
                pos      = bar / max(n_bars - 1, 1)

                # Tensión interpolada por barra
                if arc == 'arch':
                    tension = t_entry*(1-pos) + t_exit*pos
                    tension = max(tension, 2*t_peak*pos*(1-pos))
                elif arc == 'rise':
                    tension = t_entry + (t_peak - t_entry) * pos
                elif arc == 'fall':
                    tension = t_peak - (t_peak - t_exit) * pos
                else:
                    tension = t_mean
                tension = float(np.clip(tension, 0, 1))
                high = tension > 0.65
                mid  = 0.35 <= tension <= 0.65
                low  = tension < 0.35

                # Timbal
                if arc in ('arch', 'rise') and high:
                    for beat in range(4):
                        t  = bar_tick + beat * tpb
                        pt = tonic_t if beat % 2 == 0 else dom_t
                        vt = int(np.clip(85 + tension*30, 85, 115))
                        timpani_evs.append((t, pt, tpb-5, vt))
                elif arc in ('arch', 'rise') and mid:
                    for beat in [0, 2]:
                        t  = bar_tick + beat * tpb
                        vt = int(np.clip(65 + tension*25, 60, 95))
                        timpani_evs.append((t, tonic_t, tpb-5, vt))
                elif arc == 'neutral' and mid and bar % 2 == 0:
                    vt = int(70 + tension*15)
                    timpani_evs.append((bar_tick, tonic_t, tpb-5, vt))
                elif arc == 'fall' and low and bar % 2 == 0:
                    vt = int(np.clip(45 + tension*20, 40, 70))
                    timpani_evs.append((bar_tick, tonic_t, tpb*2-5, vt))

                # Percusión GM
                if arc in ('rise', 'arch') and high:
                    for beat in range(4):
                        t = bar_tick + beat * tpb
                        if beat % 2 == 0:
                            gm_evs.append((t, PERC_GM['kick'],  tpb//2, int(np.clip(90+tension*25,90,115))))
                        else:
                            gm_evs.append((t, PERC_GM['crash'], tpb-5,  int(np.clip(75+tension*20,70,100))))
                elif arc in ('arch',) and mid:
                    gm_evs.append((bar_tick,          PERC_GM['kick'],  tpb//2, 75))
                    gm_evs.append((bar_tick + 2*tpb,  PERC_GM['snare'], tpb//2, 65))
                elif arc == 'fall' and low and bar % 4 == 0 and tension > 0.2:
                    gm_evs.append((bar_tick, PERC_GM['sus_cym'], tpb*4, 45))

                # Tam-tam: inicio de sección con alta apertura
                sh = fp.get('stitching_hints', {})
                if bar == 0 and sh.get('openness', 0) > 0.7:
                    gm_evs.append((bar_tick, PERC_GM['tamtam'], tpb*6, 85))

        return (sorted(timpani_evs, key=lambda x: x[0]),
                sorted(gm_evs,     key=lambda x: x[0]))

    # ── Escritura del MIDI final ──────────────────────────────────────────────

    def _events_to_track(self, events, channel, name, program):
        """Convierte lista de eventos a MidiTrack."""
        if not events:
            return None
        trk = MidiTrack()
        trk.name = name
        trk.append(MetaMessage('set_tempo', tempo=int(self.tempo), time=0))
        trk.append(Message('program_change', channel=channel,
                            program=program, time=0))

        raw = []
        for ev in events:
            tick, etype = ev[0], ev[1]
            if etype == 'note':
                _, _, pitch, vel, dur = ev
                pitch = max(0, min(127, pitch))
                vel   = max(1, min(127, vel))
                raw.append((tick,       3, Message('note_on',  channel=channel, note=pitch, velocity=vel, time=0)))
                raw.append((tick + dur, 0, Message('note_off', channel=channel, note=pitch, velocity=0,   time=0)))
            elif etype == 'cc':
                _, _, cc_num, val = ev
                raw.append((tick, 1, Message('control_change', channel=channel, control=cc_num, value=max(0,min(127,val)), time=0)))
            elif etype == 'ks':
                _, _, ks_note, vel = ev
                ks_note = max(0, min(127, ks_note))
                raw.append((tick,     2, Message('note_on',  channel=channel, note=ks_note, velocity=vel, time=0)))
                raw.append((tick + 2, 0, Message('note_off', channel=channel, note=ks_note, velocity=0,   time=0)))

        raw.sort(key=lambda x: (x[0], x[1]))
        prev = 0
        for abs_tick, _, msg in raw:
            delta = max(0, abs_tick - prev)
            prev  = abs_tick
            trk.append(msg.copy(time=delta))
        trk.append(MetaMessage('end_of_track', time=0))
        return trk

    def write(self, tracks_dict, sections, fingerprints, output_path):
        """
        Genera el MIDI orquestal final.
        tracks_dict: {'Melody':..., 'Counterpoint':..., 'Accompaniment':..., 'Bass':...}
        sections:    lista de dicts del HarmonicAnalyzer
        fingerprints: lista de dicts de FingerprintGenerator (uno por sección)
        """
        mid = MidiFile(type=1, ticks_per_beat=self.tpb)

        # Pista 0: tempo + marcadores
        t0 = MidiTrack(); mid.tracks.append(t0)
        t0.name = 'Tempo'
        _write_tempo_and_markers(t0, self.tempo, sections)

        # Instrumentos
        n_notes = {}
        for cfg in self.template:
            name   = cfg['name']
            source = cfg['source']
            ch     = cfg['ch']

            raw = [(t,p,d,v) for t,p,d,v in tracks_dict.get(source, [])]
            events = self._process(raw, cfg, sections, fingerprints)
            if not events:
                continue
            if name in MONOPHONIC_INSTRUMENTS:
                events = _make_monophonic_events(
                    events, keep='bottom' if name == 'bassoon' else 'top')

            prog = GM_PROGRAMS.get(name, 40)
            disp = INSTR_DISPLAY.get(name, name)
            trk  = self._events_to_track(events, ch, disp, prog)
            if trk:
                mid.tracks.append(trk)
                note_count = sum(1 for e in events if e[1] == 'note')
                ks_count   = sum(1 for e in events if e[1] == 'ks')
                cc_count   = sum(1 for e in events if e[1] == 'cc')
                n_notes[disp] = (note_count, ks_count, cc_count)
                if self.verbose:
                    print(f"  [{disp:<16}] {note_count:>4} notas  "
                          f"{ks_count:>3} KS  {cc_count:>4} CC")

        # Percusión
        timpani_evs, gm_evs = self._percussion(sections, fingerprints)
        if timpani_evs:
            trk = self._events_to_track(
                [(t,'note',p,v,d) for t,p,d,v in timpani_evs],
                15, 'Timbal', GM_PROGRAMS['timpani'])
            if trk: mid.tracks.append(trk)
        if gm_evs:
            trk = self._events_to_track(
                [(t,'note',n,v,d) for t,n,d,v in gm_evs],
                9, 'Percusión', 0)
            if trk: mid.tracks.append(trk)

        _inherit_source_meta(mid)
        mid.save(_ensure_parent(output_path))
        return n_notes


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description='Piano MIDI → MIDI orquestal completo (sin orchestrator.py)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('midi', nargs='?', help='MIDI de piano de entrada')

    # Análisis
    parser.add_argument('--voicing',    default='rules',
                        choices=['rules','greedy','ml'],
                        help='Backend de voicing (default: rules)')
    parser.add_argument('--candidates', type=int, default=1,
                        help='Candidatos por sección para revisión (default: 1)')
    parser.add_argument('--review',     action='store_true',
                        help='Revisión humana interactiva de candidatos')
    parser.add_argument('--sections',   default='auto',
                        help='Número exacto de secciones (default: auto)')
    parser.add_argument('--min-bars',   type=int, default=2,
                        help='Mínimo de compases por sección (default: 2)')

    # Orquestación
    parser.add_argument('--template',   default='chamber',
                        choices=list(ORCH_TEMPLATES.keys()),
                        help='Plantilla orquestal (default: chamber)')
    parser.add_argument('--library',    default='nucleus',
                        choices=list(KS_TABLES.keys()),
                        help='Library de samples / keyswitches (default: nucleus)')
    parser.add_argument('--no-perc',    action='store_true',
                        help='Sin percusión orquestal')
    parser.add_argument('--no-ks',      action='store_true',
                        help='Sin keyswitches')
    parser.add_argument('--no-cc',      action='store_true',
                        help='Sin CC1/CC11')
    parser.add_argument('--humanize',   type=float, default=0.1,
                        help='Micro-jitter de timing 0.0–1.0 (default: 0.1)')

    # Salida
    parser.add_argument('--output',     default=None,
                        help='Nombre base de salida (default: <input>_orch)')
    parser.add_argument('--split',      action='store_true',
                        help='Exportar también el MIDI de voces (Melody/CP/Acc/Bass)')
    parser.add_argument('--fingerprints', action='store_true',
                        help='Exportar fingerprints JSON por sección')

    # ML y preferencias
    parser.add_argument('--prefs',      default='preferences.jsonl')
    parser.add_argument('--model',      default='voicing_ranker.pkl')
    parser.add_argument('--train',      action='store_true',
                        help='Entrenar ranker ML y salir')
    parser.add_argument('--stats',      action='store_true',
                        help='Mostrar estadísticas de preferencias y salir')

    # Perfil emocional
    parser.add_argument('--caracter',   default=None,
                        help=(
                            'Perfil emocional de orquestación. Formatos:\n'
                            '  nostálgico                           (toda la pieza)\n'
                            '  nostálgico:0.7,épico:0.3            (mezcla ponderada)\n'
                            '  A:nostálgico,B:épico,C:romántico    (por sección)\n'
                            '  A:nostálgico:0.6+épico:0.4,B:sereno (sección + mezcla)\n'
                            f'Perfiles: {", ".join(EMOTIONAL_PROFILES.keys())}'
                        ))

    parser.add_argument('--transition-beats', type=float, default=0.0,
                        help=(
                            'Suaviza el CC1 (expresión) y vel_scale en los bordes de '
                            'sección con una rampa lineal de N beats hacia/desde el '
                            'carácter vecino. 0 = corte duro (default, transición '
                            'fuerte/contrastante). Ej: --transition-beats 4'
                        ))

    # Revisión por escucha
    parser.add_argument('--review-dir', default=None,
                        help='Directorio para MIDIs de revisión (default: ./review_midis)')
    parser.add_argument('--soundfont',  default=None,
                        help='Ruta al .sf2 para mostrar comandos timidity')
    parser.add_argument('--no-chord',   action='store_true',
                        help='No exportar MIDI del acorde solo en revisión')
    parser.add_argument('--no-orch-preview', action='store_true',
                        help='No exportar MIDI orquestado por sección en revisión')
    parser.add_argument('--no-strings-only', action='store_true',
                        help='Excluir strings_only de los candidatos de revisión')

    # Debug
    parser.add_argument('--debug',      action='store_true')
    parser.add_argument('--verbose',    action='store_true')

    args = parser.parse_args()

    print("╔══════════════════════════════════════════╗")
    print("║     PIANO TO ORCHESTRA  v2.1             ║")
    print("╚══════════════════════════════════════════╝\n")

    # ── Modos especiales ──────────────────────────────────────────────────────

    if args.train:
        PreferenceTrainer(args.prefs, args.model).train()
        return
    if args.stats:
        PreferenceTrainer(args.prefs, args.model).stats()
        return
    if not args.midi:
        parser.print_help()
        return
    if not os.path.exists(args.midi):
        print(f"ERROR: No se encuentra {args.midi}"); sys.exit(1)

    base = args.output or Path(args.midi).stem + '_orch'
    # --output es un nombre BASE (se le añade .mid); si ya trae la extensión
    # se quita para no producir 'x.mid.mid'.
    if base.lower().endswith(('.mid', '.midi')):
        base = os.path.splitext(base)[0]

    print(f"  Entrada:   {args.midi}")
    print(f"  Salida:    {base}.mid")
    print(f"  Plantilla: {args.template}  |  Library: {args.library}")
    print(f"  Voicing:   {args.voicing}   |  Secciones: {args.sections}")

    # ── 1. Cargar MIDI ────────────────────────────────────────────────────────
    print(f"\n  [1/5] Cargando MIDI...")
    global _SOURCE_META_PATH
    _SOURCE_META_PATH = args.midi
    loader    = MIDILoader(args.midi, verbose=args.verbose)
    notes, tempo, tpb = loader.load()
    midi_hash = loader.midi_hash()
    print(f"  {len(notes)} notas | {round(60_000_000/tempo,1)} BPM | tpb={tpb}")

    # ── 2. Análisis armónico ──────────────────────────────────────────────────
    print(f"\n  [2/5] Analizando armonía...")
    analyzer = HarmonicAnalyzer(notes, tpb, tempo,
                                 n_sections=args.sections,
                                 min_bars=args.min_bars,
                                 verbose=args.verbose,
                                 debug=args.debug)
    key_root, key_mode, sections = analyzer.analyze()
    print(f"  Tonalidad: {NOTE_NAMES[key_root]} {key_mode} | {len(sections)} secciones")

    # ── 3. Voicing ───────────────────────────────────────────────────────────
    print(f"\n  [3/5] Generando voicings ({args.voicing})...")
    engine   = VoicingEngine(backend=args.voicing, prefs_path=args.prefs,
                              model_path=args.model, verbose=args.verbose)
    review   = HumanReviewLoop(
        prefs_path=args.prefs,
        review_dir=getattr(args, 'review_dir', None),
        soundfont=getattr(args, 'soundfont', None),
    ) if args.review else None
    n_cands  = max(args.candidates, 2 if args.review else 1)
    chosen_voicings = []

    # Necesitamos las pistas de voz antes del loop de revisión
    # pero las construimos iterativamente: para cada sección elegimos
    # el voicing y luego construimos esa sección.
    # Para la revisión necesitamos tracks_dict parcial — lo construimos
    # con el voicing provisional (candidato 0) para generar el preview,
    # luego actualizamos si el usuario elige otro.
    splitter_pre = TrackSplitter(tpb, verbose=False)

    for sec_idx, sec in enumerate(sections):
        if args.review and review:
            raw        = engine.generate_contrasting(sec, n=n_cands)
            candidates = [(v, sc) for v, sc, _ in raw]

            orchestrations = build_contrasting_orchestrations(
                section=sec,
                n=n_cands,
                base_template=args.template,
                include_strings_only=not getattr(args, 'no_strings_only', False),
                section_index=sec_idx,
            )

            # Construir tracks para el candidato 0 (usado como base)
            candidate_tracks = splitter_pre.build_tracks([sec], [candidates[0][0]])

            chosen, chosen_idx = review.choose(
                section=sec,
                candidates=candidates,
                input_hash=midi_hash,
                tracks_dict=candidate_tracks,
                tpb=tpb,
                tempo=tempo,
                library=args.library,
                export_chord=not getattr(args, 'no_chord', False),
                export_orch=not getattr(args, 'no_orch_preview', False),
                orchestrations=orchestrations,
            )
        else:
            candidates = engine.generate(sec, n_candidates=n_cands)
            chosen = candidates[0][0]

        chosen_voicings.append(chosen)
        if args.verbose:
            v = chosen
            print(f"  [{sec['label']}] B={NOTE_NAMES[v[0]%12]}{v[0]//12-1} "
                  f"T={NOTE_NAMES[v[1]%12]}{v[1]//12-1} "
                  f"A={NOTE_NAMES[v[2]%12]}{v[2]//12-1} "
                  f"S={NOTE_NAMES[v[3]%12]}{v[3]//12-1}")

    # ── 4. Pistas de voces ───────────────────────────────────────────────────
    print(f"\n  [4/5] Construyendo voces...")
    splitter = TrackSplitter(tpb, verbose=args.verbose)
    tracks   = splitter.build_tracks(sections, chosen_voicings)
    for name, nts in tracks.items():
        print(f"  {name:<15} {len(nts):>4} notas")

    # ── 5. Orquestar y escribir ───────────────────────────────────────────────
    print(f"\n  [5/5] Orquestando → {base}.mid ...")
    fp_gen      = FingerprintGenerator()
    fingerprints = [fp_gen.generate(sec) for sec in sections]

    # Parsear perfil emocional si se especificó
    caracter_map = {}
    tempo_bpm    = round(60_000_000 / tempo, 1)
    if getattr(args, 'caracter', None):
        try:
            caracter_map = parse_caracter(args.caracter, sections)
            print(f"\n  Perfil emocional: {args.caracter}")
            for label, prof in caracter_map.items():
                adapted = prof.adapt(sections[[s['label'] for s in sections].index(label)],
                                     tempo_bpm)
                print(f"    [{label}] {adapted.name} → "
                      f"template={adapted.to_orchestration(sections[0],[sections[0]])['template_name']} "
                      f"tex={adapted.texture} dyn_cc1={adapted.to_orchestration(sections[0],[sections[0]])['dynamics_cc1']}")
        except ValueError as e:
            print(f"\n  ⚠ Error en --caracter: {e}")
            caracter_map = {}

    # Si hay perfil emocional, generar un MIDI por sección con sus parámetros
    # y combinarlos; si no, usar InstrumentAssigner estándar
    if caracter_map:
        # Generar un MIDI donde cada sección usa sus propios parámetros emocionales
        mid_out = MidiFile(type=1, ticks_per_beat=tpb)
        t0 = MidiTrack(); mid_out.tracks.append(t0)
        t0.name = 'Tempo'
        _write_tempo_and_markers(t0, tempo, sections)

        # Acumular eventos por canal a través de todas las secciones
        all_events  = {}   # ch → list of events
        n_notes_total = {}
        last_assigner = None

        # Registrar qué instrumento corresponde a cada canal (puede variar por sección)
        # Usamos el último que lo haya definido (la última sección manda el nombre)
        ch_to_instr = {}  # ch → (name, prog, display)

        # ── Precalcular parámetros de todas las secciones ──────────────────────
        # Necesario para conocer los valores de la sección vecina (anterior y
        # siguiente) y así poder construir una rampa con --transition-beats.
        all_orch_params = [apply_caracter(caracter_map, s, tempo_bpm) for s in sections]
        trans_ticks = int(round(getattr(args, 'transition_beats', 0.0) * tpb))

        for i, sec in enumerate(sections):
            orch_params = all_orch_params[i]

            if orch_params:
                sec_tmpl     = orch_params['template']
                sec_humanize = orch_params['humanize']
                sec_dyn_cc1  = orch_params['dynamics_cc1']
                sec_no_perc  = orch_params['no_perc']
                tex = orch_params.get('accomp_texture', orch_params['texture'])
                sec_mod = dict(sec)
                tc = dict(sec_mod['tension_curve'])
                if tex in ('tremolo',):
                    tc['mean'] = min(1.0, tc['mean'] + 0.35)
                elif tex in ('pizzicato', 'staccato', 'col_legno'):
                    tc['mean'] = max(0.0, tc['mean'] - 0.30)
                sec_mod['tension_curve'] = tc
            else:
                sec_tmpl     = ORCH_TEMPLATES.get(args.template, ORCH_TEMPLATES['chamber'])
                sec_humanize = args.humanize
                sec_dyn_cc1  = None
                sec_no_perc  = args.no_perc
                sec_mod      = sec

            # Parámetros de la sección anterior/siguiente, para la rampa de
            # --transition-beats (None si es la primera/última sección o si
            # esa sección vecina no tiene perfil emocional asignado)
            prev_params = all_orch_params[i - 1] if i > 0 else None
            next_params = all_orch_params[i + 1] if i + 1 < len(sections) else None
            prev_dyn_cc1   = prev_params.get('dynamics_cc1') if prev_params else None
            next_dyn_cc1   = next_params.get('dynamics_cc1') if next_params else None
            prev_vel_scale = prev_params.get('vel_scale') if prev_params else None
            next_vel_scale = next_params.get('vel_scale') if next_params else None

            assigner_sec = InstrumentAssigner(
                tpb=tpb, tempo=tempo,
                template=args.template,
                library=args.library,
                no_perc=sec_no_perc,
                no_ks=args.no_ks,
                no_cc=args.no_cc,
                humanize=sec_humanize,
                dynamics_cc1_base=sec_dyn_cc1,
                forced_texture=orch_params.get('forced_texture') if orch_params else None,
                vel_scale=orch_params.get('vel_scale', 1.0) if orch_params else 1.0,
                verbose=False,
                trans_ticks=trans_ticks,
                sec_start_tick=sec['start_tick'],
                sec_end_tick=sec.get('end_tick') or float('inf'),
                prev_dyn_cc1=prev_dyn_cc1, next_dyn_cc1=next_dyn_cc1,
                prev_vel_scale=prev_vel_scale, next_vel_scale=next_vel_scale,
            )
            assigner_sec.template = sec_tmpl
            last_assigner = assigner_sec

            # Registrar canales del template de esta sección
            for cfg in sec_tmpl:
                ch = cfg['ch']
                nm = cfg['name']
                ch_to_instr[ch] = (nm, GM_PROGRAMS.get(nm, 40),
                                   INSTR_DISPLAY.get(nm, nm))

            # Recortar tracks a esta sección
            s_tick = sec['start_tick']
            e_tick = sec.get('end_tick') or float('inf')
            sec_tracks = {
                nm: [(t, p, d, v) for t, p, d, v in nts if s_tick <= t < e_tick]
                for nm, nts in tracks.items()
            }

            for cfg in sec_tmpl:
                nm  = cfg['name']
                src = cfg['source']
                ch  = cfg['ch']
                raw = sec_tracks.get(src, [])
                evs = assigner_sec._process(raw, cfg, [sec_mod], fingerprints)
                all_events.setdefault(ch, []).extend(evs)
                nc  = sum(1 for e in evs if e[1] == 'note')
                nk  = sum(1 for e in evs if e[1] == 'ks')
                ncc = sum(1 for e in evs if e[1] == 'cc')
                if nc:
                    disp = INSTR_DISPLAY.get(nm, nm)
                    prev = n_notes_total.get(disp, (0, 0, 0))
                    n_notes_total[disp] = (prev[0]+nc, prev[1]+nk, prev[2]+ncc)

        # Escribir una pista por canal usando ch_to_instr para nombres correctos
        if last_assigner:
            for ch, (nm, prog, disp) in sorted(ch_to_instr.items()):
                evs = all_events.get(ch, [])
                if not evs:
                    continue
                trk = last_assigner._events_to_track(evs, ch, disp, prog)
                if trk:
                    mid_out.tracks.append(trk)

        out_orch = base + '.mid'
        _inherit_source_meta(mid_out)
        mid_out.save(_ensure_parent(out_orch))
        n_notes = n_notes_total

    else:
        assigner = InstrumentAssigner(
            tpb=tpb, tempo=tempo,
            template=args.template,
            library=args.library,
            no_perc=args.no_perc,
            no_ks=args.no_ks,
            no_cc=args.no_cc,
            humanize=args.humanize,
            verbose=args.verbose,
        )
        out_orch = base + '.mid'
        n_notes  = assigner.write(tracks, sections, fingerprints, out_orch)

    print(f"\n  Instrumentos generados:")
    for disp, vals in n_notes.items():
        nn, nks, ncc = vals if isinstance(vals, tuple) else (vals, 0, 0)
        print(f"  {disp:<18} {nn:>4} notas  {nks:>3} KS  {ncc:>4} CC")

    # ── Exportaciones opcionales ──────────────────────────────────────────────

    if args.split:
        out_split = base + '_voices.mid'
        writer    = MIDIWriter(tpb, tempo)
        writer.write_midi(tracks, sections, out_split)
        print(f"\n  Voces exportadas: {out_split}")

    if args.fingerprints:
        writer   = MIDIWriter(tpb, tempo)
        fps_data = [(fp, sec['label']) for fp, sec in zip(fingerprints, sections)]
        fp_paths = writer.write_fingerprints(fps_data, base)
        print(f"\n  Fingerprints exportados:")
        for p in fp_paths:
            print(f"    {p}")

    print(f"\n{'═'*55}")
    print(f"  Secciones:   {len(sections)}")
    instr_list = [INSTR_DISPLAY.get(c['name'], c['name'])
                  for c in ORCH_TEMPLATES.get(args.template, [])]
    print(f"  Instrumentos: {', '.join(instr_list)}")
    print(f"  Salida:      {out_orch}")
    print(f"{'═'*55}")

    print(f"\n  Reproducir:")
    print(f"  timidity -x 'soundfont ~/sf2/timbres_of_heaven.sf2' {out_orch}")


if __name__ == '__main__':
    main()

