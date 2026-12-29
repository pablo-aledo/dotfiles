#!/usr/bin/env python3
"""
music_program.py — Music Program: reescribe un MIDI como un PROGRAMA corto y
legible que lo genera nota a nota (inducción de programas con criterio MDL)
(versión 3.0: unión de dos motores).

────────────────────────────────────────────────────────────────────────────
Dos motores, un programa
────────────────────────────────────────────────────────────────────────────
  figuras  lenguaje «mprog 1»: figuras sobre una armonía, variaciones finas
           (alt, ornament, divide, rest, add), mix, double, call y frases.
  acordes  lenguaje «mprog 2»: cada uso de una figura lleva su acorde; motivos
           con alt/len/split/drop; phrase/use jerárquico y transportado.
compress y report usan --engine auto: prueban los dos y guardan el programa
más corto según una vara común (neutral_bits, heurística). render y verify
reconocen el lenguaje por la cabecera. «variations» usa el motor acordes y
«audit» el motor figuras. --tol sin indicar: 1.0 en figuras, 0.75 en acordes.
Sin harmonic_analyzer.py se usa un estimador interno de acordes, más simple.

────────────────────────────────────────────────────────────────────────────
Fundamento (motor figuras)
────────────────────────────────────────────────────────────────────────────
grammar_induce captura REPETICIÓN (a la altura que sea) y pattern_discovery
traslaciones de conjuntos de puntos. Aquí la pieza se escribe como código con
las operaciones que usa un compositor: repetir, transportar (real o tonal), secuenciar,
aumentar/disminuir, invertir, retrogradar, canon y desfase. Lo que ninguna
regla explica queda como notas literales: el RESIDUO, es decir, las decisiones
singulares de la pieza (o aquello que este lenguaje no sabe expresar).

  [1] CANDIDATOS  motivos por traslación máxima (SIA, dentro de cada voz y
                  entre voces) y por segmentos (compases, frases, grupos de
                  notas consecutivas), para hallar también las formas
                  transformadas, que SIA no ve.
  [2] APARICIONES cada candidato se busca en todas las voces bajo cada
                  transformación. Coincidencia EXACTA de ataque, altura y
                  duración. Con --tol 1 (defecto) cada aparición es completa;
                  con --tol < 1 se admiten notas omitidas («drop»).
  [3] SELECCIÓN   voraz por ganancia MDL: símbolos literales ahorrados menos
                  símbolos gastados en definir el motivo e invocarlo. Cada
                  nota se genera exactamente una vez.
  [4] PLEGADO     apariciones regulares → every (repetición/secuencia), canon
                  o phase (desfase).
  [5] GARANTÍA    el programa se escribe, se vuelve a leer, se ejecuta y se
                  compara con el original. Si difiere en una nota, es un error.

Qué NO es: el programa más corto posible (es incomputable; esto es una
búsqueda voraz en un lenguaje pequeño) ni la intención del autor. Una
inversión o un retrógrado de pocas notas puede ser pura coincidencia: súbelo
con --min-transform-notes o desactívalos con --ops. Los motivos clásicos no se
anidan (las frases de figuras sí) y pertenecen a una sola voz (pista + canal).
La búsqueda voraz propone por número de símbolos; los bits deciden qué se queda.

Cómo leer los resultados: parte de la compresión sale del azar y del ritmo
repetido. «report --control» comprime la misma obra con las alturas barajadas;
solo la diferencia habla de estructura melódica. Las notas literales son lo que
ESTE lenguaje no explica con esta búsqueda, no una prueba de singularidad.

────────────────────────────────────────────────────────────────────────────
El lenguaje (.mprog)
────────────────────────────────────────────────────────────────────────────
Tiempos y duraciones en PULSOS (negras), enteros o fracciones (3/2). C4 = 60.
«#» al principio de línea o tras un espacio abre un comentario.

  mprog 1
  tpb 480                              # resolución del fichero
  voice v1 track=1 channel=0
  motif A = 0:0:1 1:2:1 2:4:1/2        # ataque:semitonos:duración

  play  A v1 @0 C4                     # A desde el pulso 0; su nota 0 es C4
  play  A v2 @8 G4 invert retro stretch=2 drop=3
  every A v1 @16 C4 period=4 times=6 step=2       # secuencia: +2 st cada vez
  canon A @0 C4 voices=v1,v2,v3 delay=2 interval=7
  phase A @0 C4 voices=v1,v2 periods=3,25/8 times=8 interval=0
  degrees B = 0:0:1 1:1:1 2:2:1        # ataque:GRADOS:duración
  every B v1 @24 C4 scale=C period=4 times=3 step=1   # C D E, D E F, E F G
  play  B v1 @36 A3 scale=Am           # el mismo motivo en modo menor
  note v1 @40 F#4 1/2                  # nota literal (residuo)

Un motivo «degrees» se mide en grados de la escala de cada aparición, y sus
step/interval/invert también: es la transposición TONAL. Escalas: C, Db … B
(mayor) y Cm … Bm (menor armónica; la menor natural es el relativo mayor). No
admite notas ajenas a la escala. «scale=» describe las alturas usadas, no
afirma que la pieza esté en esa tonalidad (un motivo corto cabe en varias).

Transformaciones (siempre en este orden): retro invierte el tiempo del motivo;
invert refleja los semitonos; stretch=k multiplica ataques y duraciones.
«vel» guarda las velocidades (en orden voz, ataque, altura, duración) y «event»
los mensajes que no son notas (tempo, compás, programa, CC, pitch bend…).
En percusión (canal 10) no se transporta ni se invierte.
Puedes EDITAR el texto y ejecutar «render»: cambiar un motivo cambia todas sus
apariciones. Si cambia el número de notas, se usa la velocidad más frecuente.

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  compress  obra.mid [-o obra.mprog] [--json F]   MIDI → programa
  render    obra.mprog -o salida.mid              programa → MIDI
  verify    obra.mprog obra.mid                   ¿generan las mismas notas?
  variations obra.mid [--top N] [--json F]        apariciones y cambios
  report    obra.mid [--json F] [--residual-midi F] [--control]   qué explica y qué no
  selftest

Ejemplos:
  python music_program.py compress canon.mid -o canon.mprog
  python music_program.py render canon.mprog -o canon_editado.mid
  python music_program.py verify canon.mprog canon.mid
  python music_program.py report obra.mid --residual-midi singular.mid --control
  python music_program.py compress humana.mid --grid 1/4 --tol 0.75
  python music_program.py compress obra.mid --ops stretch,invert,retro   # sin grados

Figuras, armonía y variaciones (--layers on, por defecto):
  key C
  harmony @0 C                         # estimado con harmonic_analyzer; editable
  figure F1 = 0:1:1/4 1/4:2:1/4        # ataque:POSICIÓN en la disposición:duración
  phrase P1 = F1 F2
  fill F1 v1 @0 on=1,2,3               # on: posiciones en la escalera del acorde
  var  F1 v1 @4 on=1,2,3 alt 2=+1 ornament 1=upper divide 3=0,1,0
  var  F1 v1 @8 on=1,2,3 ornament 1=passing rest 2=- add 3=1/2:+1:1/2
  var  F1 v1 @12 on=1,2,3 divide 1=0,1,2:2,1,1       # pasos:pesos
  phrase Q1 = P1 P2                    # frase de frases; en call: alt 3.2=+1 (hueco.nota)
  mix  rhythm=F1 pitch=F2 v1 @8 on=1,2,3
  double v2 @8 of=v1 interval=-2       # en grados de la escala
  call P1 v1 @12 len=4 on=1,2,3/1,2,4 sub 2=F3
  fill F1 v1 @16 on=1,2,3 every=4 times=4   # también var, mix, call y double
El mismo «on» con otra armonía es la misma figura. Un cambio de una posición
que suena una vez se escribe «alt»; otros cambios de «on» salen en la
derivación como «otra disposición».
Se prueban el programa clásico y la capa (varios tamaños de segmento) y se
guarda el de menos BITS. Los bits usan frecuencias adaptativas y deciden entre
explicaciones, entre motivos y entre programas.
  harmony obra.mid -o obra.harm ; compress obra.mid --harmony obra.harm
  audit   obra.mid [--shuffles 2] [--truth analisis.txt]   # operadores, barajadas, estabilidad
    analisis.txt: «c.9 v1 = c.1 alt» (el compás 9 es el 1 con una nota cambiada)

Códigos de salida: 0 ok · 1 error · 3 (verify) las notas difieren.
Dependencias: mido, numpy; harmonic_analyzer.py solo para estimar acordes.

────────────────────────────────────────────────────────────────────────────
El lenguaje (.mprog, versión 2; también lee programas de la v1)
────────────────────────────────────────────────────────────────────────────
Tiempos en PULSOS (enteros o fracciones). C4 = 60. «#» abre comentario.

  mprog 2
  tpb 480
  voice v1 track=0 channel=0
  motif   A = 0:0:1 1:2:1 2:4:1          # ataque:semitonos:duración
  degrees B = 0:0:1 1:1:1 2:2:1          # ataque:grados:duración
  figure  F = 0:0:1/4 1/4:1:1/4 1/2:2:1/4 3/4:1:1/4   # ataque:orden:duración

  fill  F v1 @0 C/C4                     # posiciones 0,1,2 sobre C desde C4
  fill  F v1 @4 Dm7/C4{0,1,3}            # posiciones explícitas
  prog  F v1 @8 every=1 G7/B3 C/C4{0,2,3} F/C4+0      # una progresión
  play  A v1 @16 C4 alt=2:+1 split=3:0/2 drop=1
  every B v1 @24 C4 scale=C period=4 times=3 step=1
  canon A @40 C4 voices=v1,v2,v3 delay=2 interval=7
  phase A @0 C4 voices=v1,v2 periods=3,25/8 times=8 interval=0
  note  v1 @90 F#4 1/2

  phrase P @16 C4                        # origen: pulso y altura de referencia
    play A v1 @16 C4
    play A v1 @20 G3
  end
  use P @16 C4                           # la frase donde está escrita
  use P @48 D4 without=2                 # otra vez: +32 pulsos, +2 st, sin la 2ª

Acorde «Dm7/C4»: acorde Dm7 contando posiciones hacia arriba desde C4. La
posición 0 es la primera nota del acorde en o sobre ese bajo; «2+1» es un
semitono por encima de la posición 2. Tipos: (mayor) m dim aug sus4 sus2 7
maj7 m7 m7b5 dim7. Cambiar el acorde REARMONIZA la figura.
alt=i:±st · len=i:dur · split=i:o1/o2[/o3/o4] (partes iguales, en semitonos
respecto a la nota original). i cuenta desde 1 en la definición del motivo.
«phrase» no suena hasta que un «use» la invoca.

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
@params v1
[compress]
midi      file  io=in ext=mid required
--engine  str   default=auto  format="auto | figuras | acordes"
--min-phrase int default=8 min=2 advanced
--out     file  io=out ext=mprog alias=-o  # default: <obra>.mprog
--json    file  io=out ext=json  # estadísticas
--min-notes           int   default=3 min=2  # notas mínimas de un motivo
--max-notes           int   default=64 min=2 advanced
--min-transform-notes int   default=5 min=2  # mínimo para invert/retro/stretch
--ops     str   default=stretch,invert,retro,diatonic,figure,alt,ornament,divide,rest,add,mix,double,phrase,alter
--tol     float min=0.5 max=1.0  # fracción de notas exigida (resto: drop)
--grid    str   format="1/4"  # cuantiza antes (CON pérdida); en pulsos
--window  int   default=200 min=8 advanced  # vecinos explorados por SIA
--layers  str   default=on  format="on | off"
--key     str
--harmony file  io=in
--max-edits float default=0.34 min=0.0 max=1.0
--seg     str
[report]
midi      file  io=in ext=mid required
--engine  str   default=auto  format="auto | figuras | acordes"
--min-phrase int default=8 min=2 advanced
--json    file  io=out ext=json
--residual-midi file io=out ext=mid  # solo las notas literales
--control bool default=false  # compara con las alturas barajadas
--min-notes           int   default=3 min=2
--max-notes           int   default=64 min=2 advanced
--min-transform-notes int   default=5 min=2
--ops     str   default=stretch,invert,retro,diatonic,figure,alt,ornament,divide,rest,add,mix,double,phrase,alter
--tol     float min=0.5 max=1.0
--grid    str
--window  int   default=200 min=8 advanced
--layers  str   default=on  format="on | off"
--key     str
--harmony file  io=in
--max-edits float default=0.34 min=0.0 max=1.0
--seg     str
[audit]
midi      file  io=in ext=mid required
--engine  str   default=auto  format="auto | figuras | acordes"
--min-phrase int default=8 min=2 advanced
--shuffles int default=2 min=1
--truth   file  io=in
--ops     str   default=stretch,invert,retro,diatonic,figure,alt,ornament,divide,rest,add,mix,double,phrase,alter
--min-notes           int   default=3 min=2
--max-notes           int   default=64 min=2 advanced
--min-transform-notes int   default=5 min=2
--tol     float min=0.5 max=1.0
--grid    str
--window  int   default=200 min=8 advanced
--layers  str   default=on  format="on | off"
--key     str
--harmony file  io=in
--max-edits float default=0.34 min=0.0 max=1.0
--seg     str
[variations]
midi      file  io=in ext=mid required
--min-phrase int default=8 min=2 advanced
--top     int   default=12 min=1
--json    file  io=out ext=json
--min-notes           int   default=3 min=2  # notas mínimas de un motivo
--max-notes           int   default=64 min=2 advanced
--min-transform-notes int   default=5 min=2  # mínimo para invert/retro/stretch
--ops     str   default=stretch,invert,retro,diatonic,figure,alt,ornament,divide,rest,add,mix,double,phrase,alter
--tol     float min=0.5 max=1.0  # fracción de notas exigida (resto: drop)
--grid    str   format="1/4"  # cuantiza antes (CON pérdida); en pulsos
--window  int   default=200 min=8 advanced  # vecinos explorados por SIA
--layers  str   default=on  format="on | off"
--key     str
--harmony file  io=in
--max-edits float default=0.34 min=0.0 max=1.0
--seg     str
[harmony]
midi      file  io=in ext=mid required
--out     file  io=out required alias=-o
--key     str
[render]
program   file  io=in ext=mprog required
--out     file  io=out ext=mid required alias=-o
[verify]
program   file  io=in ext=mprog required
midi      file  io=in ext=mid required
@end
"""
import argparse
import heapq
import json
import math
import os
import random
import re
import sys
from collections import Counter, defaultdict
from fractions import Fraction

import mido
import numpy as np

NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
STRETCHES = [Fraction(1), Fraction(2), Fraction(1, 2), Fraction(3), Fraction(1, 3),
             Fraction(4), Fraction(1, 4)]
C_NOTE = 3          # símbolos de una nota literal o de motivo: ataque, altura, duración
C_PLAY = 2          # ataque y altura
DRUM = 9


class ProgramError(Exception):
    pass


# escalas para los motivos en grados: «C» = Do mayor, «Am» = La menor ARMÓNICA
# (la menor natural es la misma colección que su relativo mayor)
SCALES = {NAMES[t] + ("" if kind == "" else "m"): (t, steps)
          for kind, steps in (("", (0, 2, 4, 5, 7, 9, 11)), ("m", (0, 2, 3, 5, 7, 8, 11)))
          for t in range(12)}


def to_degree(pitch, scale):
    """Altura MIDI -> índice diatónico en la escala, o None si no pertenece."""
    tonic, steps = SCALES[scale]
    octave, rel = divmod(pitch - tonic, 12)
    return 7 * (octave + 2) + steps.index(rel) if rel in steps else None


def from_degree(q, scale):
    tonic, steps = SCALES[scale]
    return tonic + 12 * (q // 7 - 2) + steps[q % 7]


# ──────────────────────────────── MIDI ─────────────────────────────────────
class Piece:
    """notes: lista de (voz, t, pitch, dur, vel) en ticks; voices: [(track, channel)]."""
    def __init__(self, tpb=480, voices=None, notes=None, events=None):
        self.tpb, self.voices = tpb, voices or []
        self.notes, self.events = notes or [], events or []

    def canonical(self):
        return sorted(self.notes, key=lambda n: (n[0], n[1], n[2], n[3], n[4]))

    def keys(self):
        """Multiconjunto de notas, independiente de la numeración de voces."""
        return Counter((self.voices[v], t, p, d, vel) for v, t, p, d, vel in self.notes)


def read_midi(path, grid=None):
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat
    step = None
    if grid:
        step = Fraction(grid) * tpb
        if step.denominator != 1 or step <= 0:
            raise ProgramError(f"--grid {grid} no es un número entero positivo de ticks (tpb={tpb})")
        step = int(step)
    raw, events, hanging = [], [], 0
    for ti, track in enumerate(mid.tracks):
        t, opened, orphan = 0, defaultdict(list), {}
        for m in track:
            t += m.time
            if m.type == "note_on" and m.velocity > 0:
                if orphan.get((m.channel, m.note)) == t:      # nota de duración cero (off antes que on)
                    del orphan[(m.channel, m.note)]
                    raw.append(((ti, m.channel), t, m.note, 0, m.velocity))
                else:
                    opened[(m.channel, m.note)].append((t, m.velocity))
            elif m.type in ("note_on", "note_off"):
                if opened[(m.channel, m.note)]:
                    t0, vel = opened[(m.channel, m.note)].pop(0)
                    raw.append(((ti, m.channel), t0, m.note, t - t0, vel))
                else:
                    orphan[(m.channel, m.note)] = t
            elif m.type != "end_of_track":
                d = m.dict()
                d.pop("time", None)
                events.append((ti, t, d, m.is_meta))
        for (ch, note), pend in opened.items():
            for t0, vel in pend:
                raw.append(((ti, ch), t0, note, t - t0, vel))
                hanging += 1
    if hanging:
        print(f"aviso: {hanging} notas sin note_off; se cierran al final de su pista", file=sys.stderr)
    if step:
        q = lambda x: (x + step // 2) // step * step
        raw = [(k, q(t0), p, max(step, q(t0 + d) - q(t0)), vel) for k, t0, p, d, vel in raw]
    voices = sorted({r[0] for r in raw})
    idx = {k: i for i, k in enumerate(voices)}
    notes = [(idx[k], t, p, d, vel) for k, t, p, d, vel in raw]
    return Piece(tpb, voices, notes, events)


def write_midi(piece, path):
    n_tracks = 1 + max([k[0] for k in piece.voices] + [e[0] for e in piece.events] + [0])
    buckets = [[] for _ in range(n_tracks)]
    for i, (ti, t, d, is_meta) in enumerate(piece.events):
        d = dict(d)
        kind = d.pop("type")
        try:
            if kind == "unknown_meta":
                msg = mido.UnknownMetaMessage(d["type_byte"], tuple(d["data"]))
            else:
                msg = (mido.MetaMessage if is_meta else mido.Message)(kind, **d)
        except (ValueError, TypeError, KeyError) as e:
            raise ProgramError(f"evento no válido ({kind}): {e}")
        buckets[ti].append((t, 0, i, msg))
    # Orden dentro de un tick: finales; notas de duración cero (on+off juntos);
    # ataques, el más corto primero. Así el emparejado on/off (FIFO) se conserva.
    for i, (v, t, p, d, vel) in enumerate(sorted(piece.notes, key=lambda n: (n[1], n[2], n[3]))):
        ti, ch = piece.voices[v]
        on = mido.Message("note_on", channel=ch, note=p, velocity=vel)
        off = mido.Message("note_off", channel=ch, note=p, velocity=0)
        if d:
            buckets[ti].append((t, 3, i, on))
            buckets[ti].append((t + d, 1, i, off))
        else:
            buckets[ti].append((t, 2, i, on))
            buckets[ti].append((t, 2, i, off))
    mid = mido.MidiFile(type=1 if n_tracks > 1 else 0, ticks_per_beat=piece.tpb)
    for ev in buckets:
        track, last = mido.MidiTrack(), 0
        for t, _, _, msg in sorted(ev, key=lambda e: e[:3]):
            track.append(msg.copy(time=t - last))
            last = t
        mid.tracks.append(track)
    mid.save(path)


# ─────────────────────────── transformaciones ──────────────────────────────
def transform(shape, retro=False, invert=False, stretch=Fraction(1)):
    """shape: [(o, s, d)] en ticks. Devuelve la lista EN EL MISMO ORDEN (para drop),
    o None si el estirado no cae en ticks enteros."""
    out = list(shape)
    if retro:
        end = max(o + d for o, _, d in out)
        out = [(end - o - d, s, d) for o, s, d in out]
    if invert:
        out = [(o, -s, d) for o, s, d in out]
    if stretch != 1:
        num, den = stretch.numerator, stretch.denominator
        if any(o * num % den or d * num % den for o, _, d in out):
            return None
        out = [(o * num // den, s, d * num // den) for o, s, d in out]
    return out


class Play:
    __slots__ = ("voice", "t", "p", "retro", "invert", "stretch", "scale", "drop")

    def __init__(self, voice, t, p, retro=False, invert=False, stretch=Fraction(1), scale=None, drop=()):
        # p es una altura MIDI o, si hay escala, un índice diatónico
        self.voice, self.t, self.p = voice, t, p
        self.retro, self.invert, self.stretch, self.scale = retro, invert, stretch, scale
        self.drop = tuple(drop)

    @property
    def tr(self):
        return (self.retro, self.invert, self.stretch, self.scale)

    def notes(self, shape):
        f = transform(shape, self.retro, self.invert, self.stretch)
        if f is None:
            raise ProgramError(f"stretch={self.stretch} produce tiempos no enteros en ticks")
        pitch = (lambda x: x) if self.scale is None else (lambda x: from_degree(x, self.scale))
        return [(self.voice, self.t + o, pitch(self.p + s), d)
                for i, (o, s, d) in enumerate(f) if i + 1 not in self.drop]


def tr_cost(tr):
    return int(tr[0]) + int(tr[1]) + int(tr[2] != 1) + int(tr[3] is not None)


# ──────────────────────────────── búsqueda ─────────────────────────────────
class Index:
    """Puntos únicos (voz, t, pitch, dur) codificados como enteros para buscar en bloque."""
    def __init__(self, piece):
        pts = sorted({(v, t, p, d) for v, t, p, d, _ in piece.notes})
        self.pts = pts
        a = np.array(pts, dtype=np.int64).reshape(-1, 4)
        self.v, self.t, self.p, self.d = a[:, 0], a[:, 1], a[:, 2], a[:, 3]
        self.durs = np.unique(self.d)
        self.NT = int(self.t.max()) + 1 if len(pts) else 1
        self.ND = len(self.durs) + 1
        self.NV = len(piece.voices) + 1
        if self.NV * self.NT * 128 * self.ND >= 2 ** 62:
            raise ProgramError("obra demasiado larga o con demasiada resolución; usa --grid")
        self.did = np.searchsorted(self.durs, self.d)
        self.keys = self.encode(self.v, self.t, self.p, self.did)     # ordenado como pts
        self.drum = np.array([ch == DRUM for _, ch in piece.voices], dtype=bool)
        self.freq = np.bincount(self.did, minlength=len(self.durs))
        is_drum = self.drum[self.v] if len(pts) else np.zeros(0, dtype=bool)
        self.by_dur = {flag: [np.nonzero((self.did == k) & (is_drum == flag))[0] for k in range(len(self.durs))]
                       for flag in (False, True)}

    def encode(self, v, t, p, did):
        return ((v * self.NT + t) * 128 + p) * self.ND + did

    def occurrences(self, shape, drum, tol, fixed_pitch=None):
        """shape ya transformada. -> (ids [n_occ, len], anclas (v, t, p)); -1 = nota ausente."""
        L = len(shape)
        need = max(2, int(np.ceil(tol * L - 1e-9)))
        offs = np.array(shape, dtype=np.int64)
        dur_id = np.searchsorted(self.durs, offs[:, 2])
        exists = (dur_id < len(self.durs))
        exists[exists] = self.durs[dur_id[exists]] == offs[exists, 2]
        if exists.sum() < need:
            return None
        usable = np.nonzero(exists)[0]
        usable = usable[np.argsort(self.freq[dur_id[usable]], kind="stable")]
        found = []
        for k in usable[:1 + L - need]:
            sel = self.by_dur[drum][dur_id[k]]
            t0, p0 = self.t[sel] - offs[k, 0], self.p[sel] - offs[k, 1]
            ok = (t0 >= 0) & (p0 >= -127) & (p0 <= 254)
            if fixed_pitch is not None:      # percusión: la altura es el instrumento
                ok &= p0 == fixed_pitch
            found.append(np.stack([self.v[sel][ok], t0[ok], p0[ok]], axis=1))
        if len(found) == 1:
            anchors = found[0]
        else:
            a = np.concatenate(found)
            code = (a[:, 0] * self.NT + a[:, 1]) * 512 + a[:, 2] + 128      # ancla en un entero
            code.sort()
            code = code[np.concatenate((np.ones(min(1, len(code)), dtype=bool), code[1:] != code[:-1]))]
            anchors = np.stack([code // 512 // self.NT, code // 512 % self.NT, code % 512 - 128], axis=1)
        if need == L:                        # exacta: descartar anclas nota a nota
            for k in usable[1:]:
                if len(anchors) < 1:
                    break
                t, p = anchors[:, 1] + offs[k, 0], anchors[:, 2] + offs[k, 1]
                valid = (t >= 0) & (t < self.NT) & (p >= 0) & (p < 128)
                key = self.encode(anchors[:, 0], np.where(valid, t, 0), np.where(valid, p, 0), dur_id[k])
                pos = np.minimum(np.searchsorted(self.keys, key), len(self.keys) - 1)
                anchors = anchors[valid & (self.keys[pos] == key)]
        if not len(anchors):
            return None
        t = anchors[:, 1:2] + offs[:, 0]
        p = anchors[:, 2:3] + offs[:, 1]
        valid = (t >= 0) & (t < self.NT) & (p >= 0) & (p < 128) & exists
        keys = self.encode(anchors[:, 0:1], np.where(valid, t, 0), np.where(valid, p, 0),
                           np.where(exists, dur_id, 0))
        pos = np.minimum(np.searchsorted(self.keys, keys), len(self.keys) - 1)
        ids = np.where(valid & (self.keys[pos] == keys), pos, -1)
        keep = (ids >= 0).sum(axis=1) >= need
        return (ids[keep], anchors[keep]) if keep.any() else None


def normalize(points):
    """[(t,p,d)] -> (shape relativa a la primera nota, t0, p0)."""
    pts = sorted(points)
    t0, p0 = pts[0][0], pts[0][1]
    return tuple((t - t0, p - p0, d) for t, p, d in pts), t0, p0


def candidates(idx, piece, min_notes, max_notes, window):
    """-> ({(shape, drum, pitch_base_percusión): nº de veces propuesta},
           {misma clave: una altura real de su primera nota})."""
    found, example = Counter(), {}
    tpb = piece.tpb
    by_voice = defaultdict(list)
    for v, t, p, d in idx.pts:
        by_voice[v].append((t, p, d))

    def add(points, v, weight=1):
        n = len(points)
        if n < min_notes or n > max_notes:
            return
        shape, _, p0 = normalize(points)
        drum = piece.voices[v][1] == DRUM
        key = (shape, drum, p0 if drum else 0)
        found[key] += weight
        example.setdefault(key, p0)

    bar = bar_ticks(piece)
    for v, notes in by_voice.items():
        # segmentos: compases, medios compases y múltiplos
        for size in (bar // 2, bar, 2 * bar, 4 * bar, tpb, 2 * tpb):
            if size <= 0:
                continue
            cells = defaultdict(list)
            for n in notes:
                cells[n[0] // size].append(n)
            for seg in cells.values():
                add(seg, v)
        # frases separadas por silencios
        phrase, end = [], None
        for n in notes:
            if phrase and n[0] > end:
                add(phrase, v, 2)
                phrase, end = [], None
            phrase.append(n)
            end = max(end or 0, n[0] + n[2])
        add(phrase, v, 2)
        # grupos de notas consecutivas
        for k in (3, 4, 5, 6, 8, 12, 16, 24, 32):
            if k < min_notes or k > max_notes:
                continue
            for i in range(0, len(notes) - k + 1):
                add(notes[i:i + k], v)

    # SIA: traslaciones máximas entre cada par de voces (incluida la propia)
    order = sorted(range(len(idx.pts)), key=lambda i: (idx.pts[i][1], idx.pts[i][0]))
    groups = defaultdict(list)
    for a, i in enumerate(order):
        vi, ti, pi, di = idx.pts[i]
        for j in order[a + 1:a + 1 + window]:
            vj, tj, pj, dj = idx.pts[j]
            if di != dj or (idx.drum[vi] != idx.drum[vj]) or (idx.drum[vi] and pi != pj):
                continue
            if tj == ti and vj == vi:
                continue
            groups[(vi, vj, tj - ti, pj - pi)].append((ti, pi, di))
    for (vi, _, _, _), src in groups.items():
        if len(src) < min_notes:
            continue
        src.sort()
        run, end = [], None
        for n in src:
            if run and n[0] - end > tpb * 2:
                add(run, vi, 3)
                run, end = [], None
            run.append(n)
            end = max(end or 0, n[0] + n[2])
        add(run, vi, 3)
    return found, example


def degree_candidates(cands, example, min_notes):
    """Traduce los candidatos cromáticos a grados en cada escala que los contiene."""
    out = Counter()
    for (shape, drum, _), weight in cands.items():
        if drum or len(shape) < min_notes:
            continue
        p0 = example[(shape, drum, 0)]
        forms = set()
        for scale in SCALES:
            q = [to_degree(p0 + st, scale) for _, st, _ in shape]
            if None not in q:
                forms.add(tuple((o, x - q[0], d) for (o, _, d), x in zip(shape, q)))
        for f in forms:
            out[f] += weight
    return out


def degree_views(piece, idx):
    """Una vista por escala: las notas de la escala con la altura sustituida por su grado.
    -> [(escala, Index, ids_en_idx)], las escalas que más notas contienen primero."""
    main = {pt: i for i, pt in enumerate(idx.pts)}
    pitched = [pt for pt in idx.pts if not idx.drum[pt[0]]]
    views = []
    for scale in SCALES:
        notes, back = [], {}
        for v, t, p, d in pitched:
            q = to_degree(p, scale)
            if q is not None:
                notes.append((v, t, q, d, 1))
                back[(v, t, q, d)] = main[(v, t, p, d)]
        if notes:
            view = Index(Piece(piece.tpb, piece.voices, notes))
            views.append((scale, view, np.array([back[pt] for pt in view.pts], dtype=np.int64)))
    views.sort(key=lambda x: -len(x[2]))
    return views


def bar_ticks(piece):
    for _, t, d, _ in sorted(piece.events, key=lambda e: e[1]):
        if d["type"] == "time_signature":
            return int(piece.tpb * 4 * d["numerator"] / d["denominator"])
    return piece.tpb * 4


def pick_instances(shape, occs, covered, min_tnotes, exact):
    """Elige apariciones disjuntas sobre notas aún libres. -> (ganancia, [(Play, ids)])"""
    L = len(shape)
    scored = []
    for tr, (ids, anchors) in occs.items():
        fresh = (ids >= 0) & ~covered[np.where(ids >= 0, ids, 0)]
        count = fresh.sum(axis=1)
        extra = tr_cost(tr)
        gain = C_NOTE * count - (C_PLAY + extra + (L - count))
        ok = gain > 0
        if exact:
            ok &= count == L
        if extra:
            ok &= count >= min(min_tnotes, L)
            if L < min_tnotes:
                continue
        for r in np.nonzero(ok)[0]:
            scored.append((int(gain[r]), -extra, -int(anchors[r, 1]), -int(anchors[r, 0]), tr, int(r)))
    scored.sort(key=lambda s: s[:4], reverse=True)
    used, chosen, total = set(), [], 0
    for _, mextra, _, _, tr, r in scored:
        ids, anchors = occs[tr]
        mine, drop = [], []
        for k in range(L):
            i = int(ids[r, k])
            if i >= 0 and not covered[i] and i not in used:
                mine.append(i)
            else:
                drop.append(k + 1)
        if exact and drop:
            continue
        gain = C_NOTE * len(mine) - (C_PLAY - mextra + len(drop))
        if gain <= 0 or (mextra and len(mine) < min_tnotes):
            continue
        used.update(mine)
        v, t, p = (int(x) for x in anchors[r])
        chosen.append((Play(v, t, p, *tr, drop=drop), mine))
        total += gain
    if len(chosen) < 2:
        return 0, []
    return total - C_NOTE * L, chosen


def induce(piece, min_notes=3, max_notes=64, min_tnotes=5, ops=("stretch", "invert", "retro", "diatonic"),
           tol=1.0, window=200):
    """-> (motivos [(nombre, shape, [sentencias], en_grados)], índice, notas cubiertas)."""
    idx = Index(piece)
    covered = np.zeros(len(idx.pts), dtype=bool)
    if len(idx.pts) < 2 * min_notes:
        return [], idx, covered
    cands, example = candidates(idx, piece, min_notes, max_notes, window)
    ranked = sorted(cands, key=lambda c: (-cands[c] * (len(c[0]) - 1), -len(c[0]), c))[:6000]

    trs = []
    for retro in ([False, True] if "retro" in ops else [False]):
        for inv in ([False, True] if "invert" in ops else [False]):
            for s in (STRETCHES if "stretch" in ops else STRETCHES[:1]):
                trs.append((retro, inv, s, None))

    def search(cand, which):
        shape, drum, base = cand
        res, seen = {}, set()
        for tr in which:
            if drum and tr[1]:
                continue
            f = transform(shape, *tr[:3])
            if f is None:
                continue
            sig = tuple(sorted(f))
            if sig in seen:          # motivo simétrico: no contar la misma forma dos veces
                continue
            seen.add(sig)
            occ = idx.occurrences(f, drum, tol, base if drum else None)
            if occ is not None:
                res[tr] = occ
        return res

    def search_degrees(shape, views):
        """Apariciones en todas las escalas; cada conjunto de notas, una sola vez."""
        seen, res, chromatic = set(), {}, set()
        for inv in ([False, True] if "invert" in ops else [False]):
            f = transform(shape, invert=inv)
            for scale, view, back in views:
                occ = view.occurrences(f, False, tol)
                if occ is None:
                    continue
                ids = np.where(occ[0] >= 0, back[np.maximum(occ[0], 0)], -1)
                rows = []
                for r, row in enumerate(ids.tolist()):
                    key = tuple(sorted(row))
                    if key not in seen:
                        seen.add(key)
                        rows.append(r)
                        if min(row) >= 0:
                            chromatic.add(tuple((idx.p[row] - idx.p[row[0]]).tolist()))
                if rows:
                    res[(False, inv, Fraction(1), scale)] = (ids[rows], occ[1][rows])
        # si todas las apariciones son iguales en semitonos, el motivo cromático es más barato
        return res if len(chromatic) > 1 or tol < 1 else {}

    # Cola perezosa: cota superior optimista, luego ganancia real (solo puede bajar).
    heap = []

    def push(n, cand, occs):
        L = len(cand[0])
        total = sum(len(o[0]) for o in occs.values())
        if total >= 2:
            bound = min(total * (C_NOTE * L - C_PLAY), C_NOTE * len(idx.pts)) - C_NOTE * L
            heapq.heappush(heap, (-bound, -L, n, cand, occs))

    for n, cand in enumerate(ranked):
        push(n, cand, search(cand, trs if len(cand[0]) >= min_tnotes else trs[:1]))
    if "diatonic" in ops:
        degrees = degree_candidates(cands, example, min_tnotes)
        order = sorted(degrees, key=lambda c: (-degrees[c] * (len(c) - 1), -len(c), c))[:2000]
        views = degree_views(piece, idx)
        for n, shape in enumerate(order, len(ranked)):
            push(n, (shape, False, "degrees"), search_degrees(shape, views))

    motifs = []
    while heap:
        _, mL, n, cand, occs = heapq.heappop(heap)
        gain, chosen = pick_instances(cand[0], occs, covered, min_tnotes, tol >= 1)
        if gain <= 0:
            continue
        if heap and gain < -heap[0][0]:
            heapq.heappush(heap, (-gain, mL, n, cand, occs))
            continue
        for _, ids in chosen:
            covered[ids] = True
        motifs.append((cand[0], [p for p, _ in chosen], cand[2] == "degrees"))

    out = []
    for i, (shape, plays, deg) in enumerate(sorted(motifs, key=lambda m: min((p.t, p.voice) for p in m[1]))):
        out.append((motif_name(i), shape, fold(plays), deg))
    return out, idx, covered


def motif_name(i):
    s = ""
    while True:
        s = chr(65 + i % 26) + s
        i = i // 26 - 1
        if i < 0:
            return s


# ───────────────────────────────── plegado ─────────────────────────────────
def fold(plays):
    """Convierte grupos regulares de Play en sentencias ('every'|'canon'|'phase'|'play', dict)."""
    stm, rest = [], []
    plain = defaultdict(list)
    for p in plays:
        (rest if p.drop else plain[p.tr]).append(p)
    for tr, group in plain.items():
        # 1) every: progresiones de 3+ en la misma voz (periodo y paso constantes)
        runs, loose = [], []
        by_voice = defaultdict(list)
        for p in group:
            by_voice[p.voice].append(p)
        for seq in by_voice.values():
            seq.sort(key=lambda p: (p.t, p.p))
            used = [False] * len(seq)
            for i, a in enumerate(seq):
                if used[i]:
                    continue
                best = [i]
                for j in range(i + 1, min(i + 40, len(seq))):
                    per, step = seq[j].t - a.t, seq[j].p - a.p
                    if used[j] or per <= 0:
                        continue
                    chain, nxt = [i, j], 2
                    for k in range(j + 1, len(seq)):
                        if not used[k] and seq[k].t == a.t + nxt * per and seq[k].p == a.p + nxt * step:
                            chain.append(k)
                            nxt += 1
                    if len(chain) > len(best):
                        best = chain
                if len(best) >= 3:
                    for k in best:
                        used[k] = True
                    runs.append(dict(voice=a.voice, t=a.t, p=a.p, period=seq[best[1]].t - a.t,
                                     step=seq[best[1]].p - a.p, times=len(best), tr=tr))
            loose += [p for k, p in enumerate(seq) if not used[k]]
        # 2) phase: dos+ every sin paso, mismo inicio y nº de vueltas, periodos distintos
        groups = defaultdict(list)
        for r in runs:
            groups[(r["t"], r["times"], r["step"])].append(r)
        for (t, times, step), rs in groups.items():
            rs.sort(key=lambda r: r["voice"])
            intervals = {rs[k]["p"] - rs[0]["p"] - k * (rs[1]["p"] - rs[0]["p"])
                         for k in range(len(rs))} if len(rs) > 1 else set()
            if (step == 0 and len(rs) > 1 and intervals == {0}
                    and len({r["voice"] for r in rs}) == len(rs) and len({r["period"] for r in rs}) > 1):
                stm.append(("phase", dict(t=t, p=rs[0]["p"], voices=[r["voice"] for r in rs],
                                          periods=[r["period"] for r in rs], times=times,
                                          interval=rs[1]["p"] - rs[0]["p"], tr=tr)))
            else:
                stm += [("every", r) for r in rs]
        # 3) canon: entradas en voces distintas con retardo e intervalo constantes
        loose.sort(key=lambda p: (p.t, p.voice))
        used = [False] * len(loose)
        for i, a in enumerate(loose):
            if used[i]:
                continue
            best = [i]
            for j in range(i + 1, min(i + 30, len(loose))):
                b = loose[j]
                delay, itv = b.t - a.t, b.p - a.p
                if used[j] or b.voice == a.voice:
                    continue
                chain, voices = [i, j], {a.voice, b.voice}
                for k in range(j + 1, len(loose)):
                    c, m = loose[k], len(chain)
                    if (not used[k] and c.voice not in voices and c.t == a.t + m * delay
                            and c.p == a.p + m * itv):
                        chain.append(k)
                        voices.add(c.voice)
                if len(chain) > len(best):
                    best = chain
            # con 2 voces un canon (4 símbolos + voces) no ahorra: se exigen 3
            if len(best) >= 3:
                for k in best:
                    used[k] = True
                b = loose[best[1]]
                stm.append(("canon", dict(t=a.t, p=a.p, voices=[loose[k].voice for k in best],
                                          delay=b.t - a.t, interval=b.p - a.p, tr=tr)))
        rest += [p for k, p in enumerate(loose) if not used[k]]
    stm += [("play", dict(voice=p.voice, t=p.t, p=p.p, tr=p.tr, drop=p.drop)) for p in rest]
    return sorted(stm, key=lambda s: (s[1]["t"], s[1].get("voice", s[1].get("voices", [0])[0]), s[1]["p"]))


def expand(kind, a):
    """Sentencia -> lista de Play."""
    r, i, s, sc = a["tr"]
    if kind == "play":
        return [Play(a["voice"], a["t"], a["p"], r, i, s, sc, a.get("drop", ()))]
    if kind == "every":
        return [Play(a["voice"], a["t"] + k * a["period"], a["p"] + k * a["step"], r, i, s, sc)
                for k in range(a["times"])]
    if kind == "canon":
        return [Play(v, a["t"] + k * a["delay"], a["p"] + k * a["interval"], r, i, s, sc)
                for k, v in enumerate(a["voices"])]
    return [Play(v, a["t"] + k * per, a["p"] + j * a["interval"], r, i, s, sc)
            for j, (v, per) in enumerate(zip(a["voices"], a["periods"])) for k in range(a["times"])]


def stm_cost(kind, a):
    extra = tr_cost(a["tr"])
    base = {"play": C_PLAY, "every": 4 + int(a.get("step", 0) != 0),
            "canon": 4 + len(a.get("voices", [])), "phase": 4 + 2 * len(a.get("voices", []))}[kind]
    return base + extra + len(a.get("drop", ()))


# ──────────────────────────────── texto ────────────────────────────────────
def pname(p):
    return f"{NAMES[p % 12]}{p // 12 - 1}"


def parse_pitch(s):
    m = re.fullmatch(r"([A-G])([#b]?)(-?\d+)", s)
    if not m:
        raise ProgramError(f"altura no válida: {s!r}")
    return (int(m.group(3)) + 1) * 12 + _PC[m.group(1)] + {"#": 1, "b": -1, "": 0}[m.group(2)]


def to_program(piece, motifs, idx, covered, source="", layer=(), rest=None):
    tpb = piece.tpb
    bar = bar_ticks(piece)
    q = lambda ticks: str(Fraction(ticks, tpb))
    vn = lambda v: f"v{v + 1}"
    lines = ["mprog 1", f"# generado por music_program.py{' desde ' + source if source else ''}",
             f"tpb {tpb}"]
    lines += [f"voice {vn(i)} track={t} channel={c}" for i, (t, c) in enumerate(piece.voices)]

    def trs(tr):
        return ("" if not tr[0] else " retro") + ("" if not tr[1] else " invert") + \
               ("" if tr[2] == 1 else f" stretch={tr[2]}") + ("" if tr[3] is None else f" scale={tr[3]}")

    lines += layer
    for name, shape, stms, deg in motifs:
        lines.append("")
        head_word = "degrees" if deg else "motif"
        lines.append(f"{head_word} {name} = " + " ".join(f"{q(o)}:{s}:{q(d)}" for o, s, d in shape))
        for kind, a in stms:
            ref = pname(a["p"] if a["tr"][3] is None else from_degree(a["p"], a["tr"][3]))
            if kind == "play":
                txt = f"play  {name} {vn(a['voice'])} @{q(a['t'])} {ref}{trs(a['tr'])}"
                if a["drop"]:
                    txt += " drop=" + ",".join(map(str, a["drop"]))
            elif kind == "every":
                txt = (f"every {name} {vn(a['voice'])} @{q(a['t'])} {ref}{trs(a['tr'])}"
                       f" period={q(a['period'])} times={a['times']}"
                       + (f" step={a['step']}" if a["step"] else ""))
            else:
                voices = ",".join(vn(v) for v in a["voices"])
                head = f"{kind} {name} @{q(a['t'])} {ref}{trs(a['tr'])} voices={voices}"
                if kind == "canon":
                    txt = f"{head} delay={q(a['delay'])} interval={a['interval']}"
                else:
                    txt = (f"{head} periods={','.join(q(x) for x in a['periods'])}"
                           f" times={a['times']} interval={a['interval']}")
            lines.append(f"{txt:<52} # c.{a['t'] // bar + 1}")

    free = literal_notes(rest or piece, idx, covered)
    if free:
        lines.append("")
        lines.append(f"# ── residuo: {len(free)} notas literales ──")
        for v, t, p, d in free:
            lines.append(f"{f'note {vn(v)} @{q(t)} {pname(p)} {q(d)}':<52} # c.{t // bar + 1}")

    lines.append("")
    vels = [n[4] for n in piece.canonical()]
    runs = []
    for v in vels:
        if runs and runs[-1][0] == v:
            runs[-1][1] += 1
        else:
            runs.append([v, 1])
    toks = [f"{v}*{n}" if n > 1 else str(v) for v, n in runs]
    lines += ["vel " + " ".join(toks[i:i + 16]) for i in range(0, len(toks), 16)]
    lines.append("")
    for ti, t, d, is_meta in piece.events:
        lines.append(f"event {ti} {q(t)} {int(is_meta)} " + json.dumps(d, ensure_ascii=True))
    return "\n".join(lines) + "\n"


def literal_notes(piece, idx, covered):
    """Notas no generadas por ningún motivo (incluye duplicados exactos)."""
    count = Counter((v, t, p, d) for v, t, p, d, _ in piece.notes)
    for i, pt in enumerate(idx.pts):
        if covered[i]:
            count[pt] -= 1
    return sorted(count.elements(), key=lambda n: (n[1], n[0], n[2]))


def parse_program_f(text):
    """-> (Piece, estadísticas)"""
    tpb, voices, vmap, motifs, events = None, [], {}, {}, []
    in_degrees = set()
    key, chords, figures, phrases, made = "C", {}, {}, {}, {}
    doubles = []
    notes, vels, stats = [], [], dict(motif_symbols=0, call_symbols=0, literal=0, statements=Counter())

    def ticks(s):
        if tpb is None:
            raise ProgramError("falta la línea tpb antes de usar tiempos")
        f = Fraction(s) * tpb
        if f.denominator != 1 or f < 0:
            raise ProgramError(f"tiempo {s} negativo o no representable con tpb={tpb}")
        return int(f)

    def voice(s):
        if s not in vmap:
            raise ProgramError(f"voz no declarada: {s}")
        return vmap[s]

    lines = text.splitlines()
    if not lines or lines[0].split() != ["mprog", "1"]:
        raise ProgramError("no es un programa mprog 1")
    for no, line in enumerate(lines[1:], 2):
        try:
            if line.startswith("event "):
                _, ti, t, meta, js = line.split(" ", 4)
                events.append((int(ti), ticks(t), json.loads(js), bool(int(meta))))
                continue
            tok = re.sub(r"(^|\s)#.*$", "", line).split()
            if not tok:
                continue
            cmd = tok[0]
            if cmd == "tpb":
                tpb = int(tok[1])
                if not 0 < tpb < 32768:
                    raise ProgramError("tpb fuera de rango")
            elif cmd == "voice":
                kv = dict(x.split("=") for x in tok[2:])
                tr, ch = int(kv["track"]), int(kv["channel"])
                if not (0 <= tr < 1024 and 0 <= ch < 16):
                    raise ProgramError("track/channel fuera de rango")
                vmap[tok[1]] = len(voices)
                voices.append((tr, ch))
            elif cmd in ("motif", "degrees"):
                shape = []
                for x in tok[3:]:
                    o, s, d = x.split(":")
                    shape.append((ticks(o), int(s), ticks(d)))
                if tok[2] != "=" or not shape:
                    raise ProgramError("se esperaba: motif NOMBRE = a:s:d …")
                motifs[tok[1]] = shape
                in_degrees.discard(tok[1])
                if cmd == "degrees":
                    in_degrees.add(tok[1])
                stats["motif_symbols"] += C_NOTE * len(shape)
            elif cmd == "key":
                if tok[1] not in SCALES:
                    raise ProgramError(f"tonalidad desconocida: {tok[1]}")
                key = tok[1]
            elif cmd == "harmony":
                parse_chord(tok[2])
                chords[ticks(tok[1].lstrip("@"))] = tok[2]
            elif cmd == "figure":
                figures[tok[1]] = [(ticks(o), int(r), ticks(d)) for o, r, d in (x.split(":") for x in tok[3:])]
                stats["motif_symbols"] += C_NOTE * len(figures[tok[1]])
            elif cmd == "phrase":
                phrases[tok[1]] = tok[3:]
                stats["motif_symbols"] += len(tok) - 3
            elif cmd in ("fill", "var", "mix", "call", "double"):
                rest = tok[1:]
                if cmd in ("fill", "var", "call"):
                    head = rest.pop(0)
                elif cmd == "mix":
                    head, other = rest.pop(0).split("=")[1], rest.pop(0).split("=")[1]
                v, t = voice(rest.pop(0)), ticks(rest.pop(0).lstrip("@"))
                every, times = 0, 1
                for x in [x for x in rest if x.startswith(("every=", "times="))]:
                    k, val = x.split("=")
                    if k == "every":
                        every = ticks(val)
                    else:
                        times = int(val)
                    rest.remove(x)
                if not 1 <= times <= 100000 or (times > 1 and every <= 0):
                    raise ProgramError("every > 0 y 1 ≤ times ≤ 100000")
                stats["statements"][cmd] += 1
                stats["call_symbols"] += 2 * (times > 1)
                starts = [t + i * every for i in range(times)]
                if cmd == "double":                 # al final: su origen puede venir después
                    kv = dict(x.split("=") for x in rest)
                    doubles += [(no, v, at, voice(kv["of"]), int(kv["interval"])) for at in starts]
                    stats["call_symbols"] += 3
                    continue
                known = ("alt", "ornament", "divide", "rest", "add")
                if cmd == "call":
                    size, ons = ticks(rest[0][4:]), rest[1][3:].split("/")

                    def flat(n, depth=0):
                        if depth > 8:
                            raise ProgramError("frase recursiva")
                        return [y for x in phrases[n] for y in (flat(x, depth + 1) if x in phrases else [x])]

                    seq = flat(head)
                    slot_edits = defaultdict(dict)
                    for i in range(2, len(rest), 2):
                        k, val = rest[i + 1].split("=")
                        if rest[i] == "sub":
                            seq[int(k) - 1] = val
                        elif rest[i] in known:
                            slot, note = k.split(".")
                            slot_edits[int(slot) - 1][int(note)] = (rest[i], val)
                        else:
                            raise ProgramError(f"operador desconocido: {rest[i]}")
                    if len(seq) != len(ons):
                        raise ProgramError("call: un on= por cada hueco de la frase")
                    stats["call_symbols"] += C_PLAY + len(ons) + (len(rest) - 2) // 2
                else:
                    edits = {}
                    for i in range(1, len(rest), 2):
                        k, val = rest[i + 1].split("=")
                        if rest[i] not in known:
                            raise ProgramError(f"operador desconocido: {rest[i]}")
                        edits[int(k)] = (rest[i], val)
                    stats["call_symbols"] += C_PLAY + len(edits) * 2 + (cmd == "mix")
                for start in starts:
                    if cmd == "call":
                        new = []
                        for k, (f, on) in enumerate(zip(seq, ons)):
                            at = start + k * size
                            pit = read_on(rank_chords(figures[f], figures[f], at, chords), on)
                            new.append((at, apply_ops(figures[f], figures[f], pit, key, slot_edits.get(k, {}))))
                    else:
                        f = figures[head]
                        ranks = figures[other] if cmd == "mix" else f
                        pit = read_on(rank_chords(f, ranks, start, chords), rest[0][3:])
                        new = [(start, apply_ops(f, ranks, pit, key, edits))]
                    for at, ns in new:
                        made[(v, at)] = ns
                        notes += [(v, at + o, p, d) for o, p, d in ns]
                    if len(notes) > 2_000_000:
                        raise ProgramError("el programa genera demasiadas notas")
            elif cmd == "vel":
                for x in tok[1:]:
                    v, _, n = x.partition("*")
                    vels += [int(v)] * int(n or 1)
            elif cmd == "note":
                v = voice(tok[1])
                notes.append((v, ticks(tok[2].lstrip("@")), parse_pitch(tok[3]), ticks(tok[4])))
                stats["literal"] += 1
            elif cmd in ("play", "every", "canon", "phase"):
                name = tok[1]
                if name not in motifs:
                    raise ProgramError(f"motivo no definido: {name}")
                rest = tok[2:]
                a = {}
                if cmd in ("play", "every"):
                    a["voice"] = voice(rest.pop(0))
                a["t"] = ticks(rest.pop(0).lstrip("@"))
                a["p"] = parse_pitch(rest.pop(0))
                retro = inv = False
                scale = None
                stretch = Fraction(1)
                for x in rest:
                    k, _, val = x.partition("=")
                    if x == "retro":
                        retro = True
                    elif x == "invert":
                        inv = True
                    elif k == "scale":
                        if val not in SCALES:
                            raise ProgramError(f"escala desconocida: {val} (p. ej. C, Bb, Am, F#m)")
                        scale = val
                    elif k == "stretch":
                        stretch = Fraction(val)
                        if stretch <= 0:
                            raise ProgramError("stretch debe ser > 0")
                    elif k == "drop" and cmd == "play":
                        a["drop"] = tuple(int(i) for i in val.split(","))
                    elif k in ("times", "step", "interval"):
                        a[k] = int(val)
                    elif k in ("period", "delay"):
                        a[k] = ticks(val)
                    elif k == "periods":
                        a[k] = [ticks(y) for y in val.split(",")]
                    elif k == "voices":
                        a[k] = [voice(y) for y in val.split(",")]
                    else:
                        raise ProgramError(f"argumento desconocido: {x}")
                a["tr"] = (retro, inv, stretch, scale)
                if (scale is not None) != (name in in_degrees):
                    raise ProgramError("scale= es obligatorio con «degrees» y no se admite con «motif»")
                if scale is not None:
                    q = to_degree(a["p"], scale)
                    if q is None:
                        raise ProgramError(f"{pname(a['p'])} no pertenece a la escala {scale}")
                    a["p"] = q
                a.setdefault("step", 0)
                a.setdefault("interval", 0)
                if a.get("times", 0) > 100000:
                    raise ProgramError("times demasiado grande")
                if cmd == "phase" and len(a["periods"]) != len(a["voices"]):
                    raise ProgramError("phase: un periodo por voz")
                for play in expand(cmd, a):
                    notes += play.notes(motifs[name])
                stats["call_symbols"] += stm_cost(cmd, a)
                stats["statements"][cmd] += 1
                if len(notes) > 2_000_000:
                    raise ProgramError("el programa genera demasiadas notas")
            else:
                raise ProgramError(f"sentencia desconocida: {cmd}")
        except ProgramError as e:
            raise ProgramError(f"línea {no}: {e}")
        except (ValueError, KeyError, IndexError, ZeroDivisionError) as e:
            raise ProgramError(f"línea {no}: sintaxis no válida ({type(e).__name__}: {e})")
    while doubles:                          # un double puede doblar a otro
        waiting = []
        for no, v, at, of, k in doubles:
            if (of, at) not in made:
                waiting.append((no, v, at, of, k))
                continue
            made[(v, at)] = [(o, scale_step(p, k, key), d) for o, p, d in made[(of, at)]]
            notes += [(v, at + o, p, d) for o, p, d in made[(v, at)]]
        if len(waiting) == len(doubles):
            raise ProgramError(f"línea {waiting[0][0]}: double sin voz de origen")
        doubles = waiting
    if tpb is None:
        raise ProgramError("falta la línea tpb")
    bad = [n for n in notes if not (0 <= n[2] < 128 and n[1] >= 0)]
    if bad:
        raise ProgramError(f"{len(bad)} notas fuera del rango MIDI (p. ej. altura {bad[0][2]})")
    order = sorted(range(len(notes)), key=lambda i: notes[i])
    if len(vels) != len(notes):
        common = Counter(vels).most_common(1)[0][0] if vels else 80
        if vels:
            print(f"aviso: el programa genera {len(notes)} notas y hay {len(vels)} velocidades; "
                  f"se usa {common} en todas", file=sys.stderr)
        vels = [common] * len(notes)
    if any(not 1 <= v <= 127 for v in vels):
        raise ProgramError("velocidad fuera de 1..127")
    full = [None] * len(notes)
    for vel, i in zip(vels, order):
        full[i] = notes[i] + (vel,)
    stats["motifs"] = len(motifs)
    return Piece(tpb, voices, full, events), stats


# ─────────────── capa de figuras, armonía, variaciones y frases ─────────────
# harmony = qué acorde; on = disposición (posiciones en la escalera del acorde);
# figure  = orden y ritmo sobre esa disposición. Lo que cambia se escribe aparte.
CHORDS = {"": (0, 4, 7), "m": (0, 3, 7), "dim": (0, 3, 6), "aug": (0, 4, 8),
          "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10), "7": (0, 4, 7, 10),
          "m7b5": (0, 3, 6, 10), "dim7": (0, 3, 6, 9), "6": (0, 4, 7, 9),
          "m6": (0, 3, 7, 9), "sus4": (0, 5, 7), "sus2": (0, 2, 7)}
LAYER_OPS = ("figure", "alt", "ornament", "divide", "rest", "add", "mix", "double", "phrase")
ALL_OPS = ("stretch", "invert", "retro", "diatonic") + LAYER_OPS


def analyzer():
    """harmonic_analyzer solo se usa para ESTIMAR; render y verify no lo necesitan."""
    import importlib
    import types
    try:
        import playability_auditor  # noqa: F401
    except ImportError:          # el analizador lo exige al importar; aquí no se usa su E/S
        stub = types.ModuleType("playability_auditor")
        stub.read_midi = stub.TimeContext = stub.extract_notes = None
        sys.modules["playability_auditor"] = stub
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        return importlib.import_module("harmonic_analyzer")
    except ImportError:
        raise ProgramError("la capa armónica necesita harmonic_analyzer.py junto a este fichero "
                           "(o usa --layers off)")


def analyzer_or_fallback():
    """harmonic_analyzer si está; si no, un estimador interno más simple (y se avisa)."""
    try:
        return analyzer()
    except ProgramError:
        if not _WARNED:
            _WARNED.append(True)
            print("aviso: sin harmonic_analyzer.py; tonalidad y acordes con el estimador interno",
                  file=sys.stderr)
        return InternalAnalyzer


_WARNED = []


class InternalAnalyzer:
    """Perfiles de Krumhansl para la tonalidad; label_chord para el acorde de cada tramo."""
    MAJ = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
    MIN = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)

    @classmethod
    def detect_key(cls, hist):
        if not np.ptp(hist):
            return 0, "maj"
        return max(((t, m) for t in range(12) for m in ("maj", "min")),
                   key=lambda k: np.corrcoef(np.roll(cls.MAJ if k[1] == "maj" else cls.MIN, k[0]), hist)[0, 1])

    @staticmethod
    def detect_chord(weights, bass):
        unit = max(1, min(weights.values()))
        pcs = [pc for pc, w in weights.items() for _ in range(min(16, max(1, round(w / unit))))]
        # label_chord toma min() como bajo: el bajo va como 0..11 y el resto una octava arriba
        root, kind = label_chord_a([bass] + [pc + 12 for pc in pcs])
        return root, kind, 1.0


def parse_chord(s):
    m = re.fullmatch(r"([A-G][#b]?)([a-z0-9]*?)(?:/([A-G][#b]?))?", s)
    if not m or m.group(2) not in CHORDS:
        raise ProgramError(f"acorde no válido: {s!r}")
    pc = lambda n: (_PC[n[0]] + {"#": 1, "b": -1}.get(n[1:], 0)) % 12
    root = pc(m.group(1))
    bass = pc(m.group(3)) if m.group(3) else root
    pcs = {(root + i) % 12 for i in CHORDS[m.group(2)]} | {bass}
    return bass, sorted((p - bass) % 12 for p in pcs)


def ladder(chord, pos):
    """Posición 1 = bajo del acorde en la octava 4; 2 = siguiente nota del acorde…"""
    bass, rel = parse_chord(chord)
    octave, i = divmod(pos - 1, len(rel))
    return 60 + bass + 12 * octave + rel[i]


def to_ladder(chord, pitch):
    """-> (posición, ajuste cromático) con el ajuste más pequeño."""
    n = len(parse_chord(chord)[1])
    base = (pitch - ladder(chord, 1)) // 12 * n + 1
    best = min(range(base - 1, base + n + 2), key=lambda k: (abs(pitch - ladder(chord, k)), k))
    return best, pitch - ladder(chord, best)


def scale_step(pitch, k, key):
    """k grados de la escala; si la nota es ajena, se parte del grado inferior y se conserva el ajuste."""
    off = 0
    while to_degree(pitch - off, key) is None:
        off += 1
    return from_degree(to_degree(pitch - off, key) + k, key) + off


def rank_chords(rhythm, ranks, t, chords):
    """Acorde vigente la primera vez que suena cada posición: así un segmento puede cambiar de acorde."""
    first = {}
    for (o, _, _), (_, r, _) in zip(rhythm, ranks):
        first[r] = min(first.get(r, o), o)
    return [chord_at(chords, t + first.get(r, 0)) for r in range(1, max(first) + 1)]


def fmt_on(chords, pitches):
    out = []
    for i, p in enumerate(pitches):
        k, a = to_ladder(chords[min(i, len(chords) - 1)], p)
        out.append(f"{k}" + (f"~{a:+d}" if a else ""))
    return ",".join(out)


def read_on(chords, text):
    out = []
    for i, x in enumerate(text.split(",")):
        k, _, a = x.partition("~")
        out.append(ladder(chords[min(i, len(chords) - 1)], int(k)) + int(a or 0))
    return out


def apply_ops(rhythm, ranks, pitches, key, edits):
    """figura + disposición + operadores -> [(o, altura, dur)].
    rhythm: figura que da ataques y duraciones; ranks: figura que da el orden."""
    if len(rhythm) != len(ranks):
        raise ProgramError("rhythm y pitch deben tener el mismo número de notas")
    if any(not 1 <= i <= len(rhythm) for i in edits):
        raise ProgramError("operador sobre una nota que la figura no tiene")
    if any(not 1 <= r <= len(pitches) for _, r, _ in ranks):
        raise ProgramError(f"on= da {len(pitches)} alturas y la figura pide más")

    def part(d, x):
        v = d * Fraction(x)
        if v.denominator != 1:
            raise ProgramError("la duración no se reparte en ticks enteros")
        return int(v)

    out = []
    for i, ((o, _, d), (_, r, _)) in enumerate(zip(rhythm, ranks), 1):
        p = pitches[r - 1]
        kind, val = edits.get(i, (None, None))
        if kind == "alt":
            p = p + int(val[:-1]) if val.endswith("c") else scale_step(p, int(val), key)
            out.append((o, p, d))
        elif kind == "ornament" and val == "passing":
            if i >= len(ranks):
                raise ProgramError("passing: hace falta una nota siguiente")
            step = 1 if pitches[ranks[i][1] - 1] > p else -1
            half = part(d, "1/2")
            out += [(o, p, half), (o + half, scale_step(p, step, key), d - half)]
        elif kind == "ornament":
            if val not in ("upper", "lower"):
                raise ProgramError("ornament: upper, lower o passing")
            n = scale_step(p, 1 if val == "upper" else -1, key)
            q = part(d, "1/4")
            out += [(o, p, 2 * q), (o + 2 * q, n, q), (o + 3 * q, p, q)]
        elif kind == "divide":
            head, _, w = val.partition(":")
            steps = [int(x) for x in head.split(",")]
            weights = [int(x) for x in w.split(",")] if w else [1] * len(steps)
            if len(weights) != len(steps):
                raise ProgramError("divide: un peso por nota")
            at = o
            for st, wt in zip(steps, weights):
                u = part(d, Fraction(wt, sum(weights)))
                out.append((at, scale_step(p, st, key), u))
                at += u
        elif kind == "rest":
            pass
        elif kind == "add":
            off, st, dur = val.split(":")
            out += [(o, p, d), (o + part(d, off), scale_step(p, int(st), key), part(d, dur))]
        else:
            out.append((o, p, d))
    return out


def gamma(x):
    return 1 + 2 * np.log2(1 + abs(x))


def text_bits(text):
    """Coste en bits de un programa (sin vel ni event) con un modelo adaptativo por tipo de
    símbolo: lo que se repite es barato; lo nuevo cuesta según su tamaño (los números) o
    lo mismo para todos (nombres, acordes, voces). Las notas literales tienen coste fijo."""
    lines = [re.sub(r"(^|\s)#.*$", "", x).split() for x in text.splitlines()
             if not x.startswith(("event ", "vel ", "mprog", "tpb", "voice ", "key "))]
    lines = [x for x in lines if x]
    defs = ("motif", "degrees", "figure", "phrase")
    names = {x[1] for x in lines if x[0] in defs}
    syms, last_p, last_t = [], 60, {}

    def num(x):
        return Fraction(x)

    literal = []                        # posiciones de los símbolos de notas literales
    for tok in lines:
        cmd = tok[0]
        first = len(syms)
        if literal and literal[-1][1] is None:
            literal[-1][1] = first
        if cmd == "note":
            literal.append([first, None])
        syms.append(("cmd", cmd))
        last_o = Fraction(0)
        for x in tok[1:]:
            if x.startswith("@"):
                key = (cmd, next((y for y in tok if re.fullmatch(r"v\d+", y)), ""))
                syms.append(("dt", num(x[1:]) - last_t.get(key, 0)))
                last_t[key] = num(x[1:])
            elif x in names:
                syms.append(("name", x))
            elif cmd == "harmony":
                syms.append(("chord", x))
            elif re.fullmatch(r"v\d+", x):
                syms.append(("voice", x))
            elif re.fullmatch(r"[A-G][#b]?-?\d+", x):
                p = parse_pitch(x)
                syms.append(("dp", Fraction(p - last_p)))
                last_p = p
            elif cmd in defs and x.count(":") == 2:
                o, r, d = x.split(":")
                syms += [("o", num(o) - last_o), ("r", num(r)), ("d", num(d))]
                last_o = num(o)
            elif x.startswith("on="):
                for chunk in x[3:].split("/"):
                    prev = 0
                    for part in chunk.split(","):
                        k, _, a = part.partition("~")
                        syms.append(("on", Fraction(int(k) - prev - 1)))
                        prev = int(k)
                        if a:
                            syms.append(("adj", Fraction(int(a))))
            else:
                ctx = x.split("=")[0] if "=" in x else "arg"
                for piece in re.split(r"(-?\d+(?:/\d+)?)", x):
                    if re.fullmatch(r"-?\d+(?:/\d+)?", piece):
                        syms.append(("n:" + ctx, num(piece)))
                    elif piece:
                        syms.append(("word", piece))
    fixed = {i for a, b in literal for i in range(a, len(syms) if b is None else b)}
    seen, total, bits = Counter(), Counter(), 0.0
    for i, (ctx, v) in enumerate(syms):
        if isinstance(v, Fraction):
            prior = 0.4 / (1 + abs(float(v))) ** 2 / v.denominator ** 2
        else:
            prior = 1 / 8 if i in fixed else 1 / 32
        if i in fixed:                  # una nota sin explicar no abarata la siguiente
            bits -= np.log2(prior)
            continue
        bits -= np.log2((seen[ctx, v] + prior) / (total[ctx] + 1))
        seen[ctx, v] += 1
        total[ctx] += 1
    return float(bits)


def estimate_harmony(piece, bar, key=None, manual=None):
    """-> (tonalidad, {inicio de compás: acorde})."""
    sounding = {t // bar * bar for v, t, _, _, _ in piece.notes if piece.voices[v][1] != DRUM}
    if key and manual and sounding <= set(manual):
        if key not in SCALES:
            raise ProgramError(f"tonalidad desconocida: {key} (p. ej. C, Bb, Am)")
        return key, dict(manual)
    ha = analyzer_or_fallback()
    if not key:
        hist = np.zeros(12)
        for v, _, p, d, _ in piece.notes:
            if piece.voices[v][1] != DRUM:
                hist[p % 12] += d
        t, mode = ha.detect_key(hist)
        key = NAMES[t] + ("m" if mode == "min" else "")
    if key not in SCALES:
        raise ProgramError(f"tonalidad desconocida: {key} (p. ej. C, Bb, Am)")
    half = bar // 2
    weights, bass = defaultdict(Counter), {}
    for v, t, p, d, _ in piece.notes:
        if piece.voices[v][1] == DRUM:
            continue
        for h in range(t // half, (t + max(d, 1) - 1) // half + 1):
            weights[h][p % 12] += min(t + d, (h + 1) * half) - max(t, h * half)
            bass[h] = min(bass.get(h, 127), p)

    def name(w, low):
        root, suffix, _ = ha.detect_chord(dict(w), low % 12)
        if root is None:
            return None
        return NAMES[root] + suffix + ("/" + NAMES[low % 12] if low % 12 != root else "")

    chords = {}
    for b in sorted({h // 2 for h in weights}):
        hs = [h for h in (2 * b, 2 * b + 1) if h in weights]
        parts = [name(weights[h], bass[h]) for h in hs]
        # el compás se parte solo si cada mitad tiene al menos tres clases de altura y otro acorde
        if (len(hs) == 2 and all(len(weights[h]) >= 3 for h in hs) and None not in parts
                and parts[0] != parts[1] and b * bar not in (manual or {})):
            chords[b * bar], chords[b * bar + half] = parts
        else:
            chord = name(sum((weights[h] for h in hs), Counter()), min(bass[h] for h in hs))
            if chord:
                chords[b * bar] = chord
    chords.update(manual or {})
    return key, chords


def read_harmony_file(path, tpb):
    """Líneas «harmony @pulso ACORDE» (las mismas que escribe compress)."""
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            tok = re.sub(r"(^|\s)#.*$", "", line).split()
            if not tok:
                continue
            if tok[0] != "harmony" or len(tok) != 3:
                raise ProgramError(f"--harmony: línea no válida: {line.strip()!r}")
            parse_chord(tok[2])
            out[int(Fraction(tok[1].lstrip("@")) * tpb)] = tok[2]
    return out


def chord_at(chords, t):
    past = [k for k in chords if k <= t]
    return chords[max(past)] if past else "C"


def segment(piece, seg):
    cells = defaultdict(list)
    for v, t, p, d, _ in piece.notes:
        if piece.voices[v][1] != DRUM and d > 0:
            cells[(t // seg * seg, v)].append((t - t // seg * seg, p, d))
    out = {}
    for k, notes in cells.items():
        notes.sort()
        pitches = sorted({p for _, p, _ in notes})
        shape = tuple((o, pitches.index(p) + 1, d) for o, p, d in notes)
        out[k] = (notes, shape, pitches)
    return out


def explain_variant(notes, fig, key, ops, max_edits):
    """¿Son «notes» la figura con pocos cambios? -> (alturas de on, {nota: (op, valor)}) o None."""
    groups, rest = [], list(notes)
    for o, r, d in fig:                        # cada nota de la figura ocupa su hueco
        exact = [n for n in rest if n[0] == o and n[2] == d][:1]
        g = exact
        if not g:
            inside = [n for n in rest if o <= n[0] and n[0] + n[2] <= o + d]
            if inside and inside[0][0] == o and sum(n[2] for n in inside) == d:
                g = inside
        for n in g:
            rest.remove(n)
        groups.append((o, r, d, g))
    votes = defaultdict(Counter)
    for _, r, _, g in groups:
        if g:
            votes[r][g[0][1]] += 1
    n_ranks = max(r for _, r, _ in fig)
    silent = {r for r in range(1, n_ranks + 1) if r not in votes}
    if silent and ("rest" not in ops or len(silent) == n_ranks):
        return None
    on = [votes[r].most_common(1)[0][0] if r in votes else None for r in range(1, n_ranks + 1)]
    for r in sorted(silent):               # no suena: un valor provisional junto a su vecina
        near = next((on[i] for i in (r - 2, r) if 0 <= i < n_ranks and on[i] is not None), None)
        near = near if near is not None else next(p for p in on if p is not None)
        on[r - 1] = scale_step(near, 1 if r > 1 else -1, key)

    def steps(main, p):
        return next((k for k in sorted(range(-7, 8), key=abs) if scale_step(main, k, key) == p), None)

    edits = {}
    for i, (o, r, d, g) in enumerate(groups, 1):
        main = on[r - 1]
        if not g:
            if "rest" not in ops:
                return None
            edits[i] = ("rest", "-")
            continue
        ks = [steps(main, n[1]) for n in g]
        if len(g) == 1:
            if g[0][1] == main:
                continue
            if "alt" not in ops:
                return None
            edits[i] = ("alt", f"{ks[0]:+d}" if ks[0] is not None else f"{g[0][1] - main:+d}c")
            continue
        if None in ks:
            return None
        durs = [n[2] for n in g]
        towards = steps(main, on[groups[i][1] - 1]) if i < len(groups) else None
        if ("ornament" in ops and len(g) == 3 and ks[0] == ks[2] == 0 and abs(ks[1]) == 1
                and durs == [d // 2, d // 4, d // 4]):
            edits[i] = ("ornament", "upper" if ks[1] > 0 else "lower")
        elif ("ornament" in ops and len(g) == 2 and durs[0] == durs[1] and ks[0] == 0
              and towards in (-2, 2) and ks[1] == towards // 2):
            edits[i] = ("ornament", "passing")
        elif "divide" in ops:
            unit = int(np.gcd.reduce(durs))
            w = [x // unit for x in durs]
            val = ",".join(map(str, ks))
            edits[i] = ("divide", val if len(set(w)) == 1 else val + ":" + ",".join(map(str, w)))
        else:
            return None
    for n in rest:                             # lo que sobra cuelga de una nota de la figura
        i = next((i for i, (o, r, d, g) in enumerate(groups, 1)
                  if o <= n[0] < o + d and i not in edits), None)
        if i is None or "add" not in ops:
            return None
        o, r, d, _ = groups[i - 1]
        k = steps(on[r - 1], n[1])
        if k is None:
            return None
        edits[i] = ("add", f"{Fraction(n[0] - o, d)}:{k:+d}:{Fraction(n[2], d)}")
    if len(edits) > max(1, int(max_edits * len(fig))):
        return None
    if sorted(apply_ops(fig, fig, on, key, edits)) != sorted(notes):
        return None
    return on, edits


def usual_on(stms):
    """Disposición habitual (la más frecuente) de cada figura en cada voz."""
    seen = defaultdict(Counter)
    for c in stms:
        if c["kind"] == "fill":
            seen[(c["fig"], c["v"])][c["on"]] += 1
    return {k: n.most_common(1)[0] for k, n in seen.items()}


def show_alt(stms, figures, key, chords):
    """Un fill que difiere de lo habitual en UNA posición que suena una sola vez
    no es otra disposición: es una nota cambiada, y se escribe como «alt»."""
    usual = usual_on(stms)
    for c in stms:
        words = c.get("edits", "").split()
        muted = [int(v.split("=")[0]) for op, v in zip(words[::2], words[1::2]) if op == "rest"]
        if c["kind"] == "var" and muted and (c["fig"], c["v"]) in usual:
            fig, on = figures[c["fig"]], c["on"][3:].split(",")
            ref = usual[(c["fig"], c["v"])][0][3:].split(",")
            heard = {r for i, (_, r, _) in enumerate(fig, 1) if i not in muted}
            if len(ref) == len(on) and "passing" not in c["edits"]:
                c["on"] = "on=" + ",".join(x if r in heard else ref[r - 1] for r, x in enumerate(on, 1))
        if c["kind"] != "fill":
            continue
        ref, times = usual[(c["fig"], c["v"])]
        a, b = c["on"][3:].split(","), ref[3:].split(",")
        if times < 2 or len(a) != len(b):
            continue
        diff = [r for r, (x, y) in enumerate(zip(a, b), 1) if x != y]
        if len(diff) != 1:
            continue
        where = [i for i, (_, r, _) in enumerate(figures[c["fig"]], 1) if r == diff[0]]
        if len(where) != 1:
            continue
        at = rank_chords(figures[c["fig"]], figures[c["fig"]], c["t"], chords)
        new = read_on(at, c["on"][3:])[diff[0] - 1]
        old = read_on(at, ref[3:])[diff[0] - 1]
        k = next((k for k in sorted(range(-7, 8), key=abs) if scale_step(old, k, key) == new), None)
        val = f"{k:+d}" if k is not None else f"{new - old:+d}c"
        c.update(kind="var", on=ref, edits=f"alt {where[0]}={val}")


def derive(piece, seg, key, chords, ops, max_edits=0.34, min_notes=3):
    """-> (figuras, [sentencias por segmento], claves explicadas)."""
    cells = segment(piece, seg)
    count = Counter(s for notes, s, _ in cells.values() if len(notes) >= min_notes)
    core = [s for s, n in count.most_common() if n >= 2] if "figure" in ops else []
    # sonar a la vez en dos voces no es repetirse: si además es variante, no es figura
    moments = defaultdict(set)
    for (t, _), c in cells.items():
        moments[c[1]].add(t)
    core = [s for s in core if len(moments[s]) > 1 or not any(
        explain_variant(next(c[0] for c in cells.values() if c[1] == s), f, key, ops, max_edits)
        for f in core if f != s and len(moments[f]) > 1)]
    name = {s: f"F{i + 1}" for i, s in enumerate(sorted(core, key=lambda s: min(
        k for k, c in cells.items() if c[1] == s)))}
    out, done = [], {}
    for (t, v), (notes, shape, pitches) in sorted(cells.items()):
        if len(notes) < min_notes:
            continue
        on = "on=" + fmt_on(rank_chords(shape, shape, t, chords), pitches)
        cand = []
        if shape in name:
            cand.append(dict(kind="fill", fig=name[shape], on=on))
        else:
            rhythm = tuple((o, d) for o, _, d in shape)
            for f in core:
                res = explain_variant(notes, f, key, ops, max_edits)
                if res:
                    ed = " ".join(f"{k} {i}={val}" for i, (k, val) in sorted(res[1].items()))
                    cand.append(dict(kind="var", fig=name[f], on="on=" + fmt_on(rank_chords(f, f, t, chords), res[0]), edits=ed))
            if "mix" in ops:
                ra = [f for f in core if tuple((o, d) for o, _, d in f) == rhythm]
                pb = [f for f in core if [r for _, r, _ in f] == [r for _, r, _ in shape]]
                if ra and pb:
                    cand.append(dict(kind="mix", fig=name[ra[0]], pitch=name[pb[0]], on=on))
        if "double" in ops:
            for (t2, w), other in done.items():
                if t2 != t or w == v or [(o, d) for o, _, d in other] != [(o, d) for o, _, d in notes]:
                    continue
                for k in (-7, -5, -2, 2, 5, 7):
                    if sorted((o, scale_step(p, k, key), d) for o, p, d in other) == notes:
                        cand.append(dict(kind="double", of=w, interval=k))
        if not cand:
            continue
        for c in cand:
            c.update(t=t, v=v, n=len(notes))
            c["bits"] = text_bits(stm_text(c, str(t)))
        best = min(cand, key=lambda c: c["bits"])
        literal = text_bits("\n".join(f"note v{v + 1} @{t + o} {pname(p)} {d}" for o, p, d in notes))
        if best["bits"] < literal:
            out.append(best)
            done[(t, v)] = notes
    used = {c[k] for c in out for k in ("fig", "pitch") if k in c}
    figures = {n: s for s, n in name.items() if n in used}
    for c in out:
        if "fig" in c:
            c["shape"] = str(figures[c["fig"]])
    if "alt" in ops:
        show_alt(out, figures, key, chords)
    return figures, out


def stm_text(c, at):
    v = f"v{c['v'] + 1}"
    if c["kind"] == "fill":
        return f"fill {c['fig']} {v} @{at} {c['on']}"
    if c["kind"] == "var":
        return f"var {c['fig']} {v} @{at} {c['on']} {c['edits']}"
    if c["kind"] == "mix":
        return f"mix rhythm={c['fig']} pitch={c['pitch']} {v} @{at} {c['on']}"
    return f"double {v} @{at} of=v{c['of'] + 1} interval={c['interval']}"


def find_phrases(stms, seg):
    """Bloques de 4 o 2 segmentos cuya sucesión de figuras se repite (con sus variaciones,
    y con como mucho 1/4 de figuras sustituidas); después, frases hechas de frases."""
    by_voice = defaultdict(dict)
    for i, c in enumerate(stms):
        if c["kind"] in ("fill", "var"):
            by_voice[c["v"]][c["t"] // seg] = i
    used, phrases, calls = set(), {}, []
    for size in (4, 2):                    # las largas salen de componer estas
        for v, slots in by_voice.items():
            blocks = []
            for start in sorted(slots, key=lambda x: (x % size != 0, x)):
                idx = [slots.get(start + k) for k in range(size)]
                if None not in idx and not used & set(idx):
                    blocks.append(idx)
            for a in blocks:
                if used & set(a):
                    continue
                seq = [stms[i]["fig"] for i in a]
                if len(set(seq)) < 2:             # F F F F no dice nada sobre la forma
                    continue
                group = [a]
                for b in blocks:
                    if used & set(b) or any(set(b) & set(g) for g in group):
                        continue
                    if sum(stms[i]["fig"] != x for i, x in zip(b, seq)) <= size // 4:
                        group.append(b)
                if len(group) < 2:
                    continue
                pn = f"P{len(phrases) + 1}"
                phrases[pn] = seq
                for g in group:
                    used |= set(g)
                    mods = []
                    for k, i in enumerate(g):
                        c = stms[i]
                        if c["fig"] != seq[k]:
                            mods.append(("sub", k + 1, f"={c['fig']}"))
                        if c["kind"] == "var":
                            words = c["edits"].split()
                            mods += [(op, k + 1, "." + val) for op, val in zip(words[::2], words[1::2])]
                    calls.append(dict(name=pn, v=v, t=stms[g[0]]["t"], ids=g, size=size,
                                      on=[stms[i]["on"][3:] for i in g], mods=mods))
    # frases de frases: sucesiones contiguas de llamadas que vuelven a aparecer
    higher = 0
    for v in sorted({c["v"] for c in calls}):
        for length in (4, 3, 2):
            while True:
                line = sorted((c for c in calls if c["v"] == v), key=lambda c: c["t"])
                runs = defaultdict(list)
                for i in range(len(line) - length + 1):
                    run = line[i:i + length]
                    if all(x["t"] + x["size"] * seg == y["t"] for x, y in zip(run, run[1:])):
                        seq = tuple(x["name"] for x in run)
                        if len(set(seq)) > 1 and (not runs[seq] or runs[seq][-1][-1]["t"] < run[0]["t"]):
                            runs[seq].append(run)
                found = next(((s, r) for s, r in runs.items() if len(r) > 1), None)
                if not found:
                    break
                higher += 1
                qn = f"Q{higher}"
                phrases[qn] = list(found[0])
                for run in found[1]:
                    on, mods, ids = [], [], []
                    for c in run:
                        mods += [(op, k + len(on), val) for op, k, val in c["mods"]]
                        on += c["on"]
                        ids += c["ids"]
                        calls.remove(c)
                    calls.append(dict(name=qn, v=v, t=run[0]["t"], ids=ids,
                                      size=len(on), on=on, mods=mods))
    return phrases, calls, used


def fold_regular(items):
    """[(t, voz, texto con «@*»)] -> las sentencias idénticas y equiespaciadas, en una sola."""
    groups = defaultdict(list)
    for t, v, txt in items:
        groups[(v, txt)].append(t)
    out = []
    for (v, txt), times in groups.items():
        left = set(times)
        while left:
            start = min(left)
            period, n = 0, 1
            for other in sorted(left - {start}):
                k = 2
                while start + k * (other - start) in left:
                    k += 1
                if k > n:
                    period, n = other - start, k
            left -= {start + i * period for i in range(n)}
            out.append((start, v, txt, period, n))
    return out


def layer_text(piece, seg, key, chords, figures, stms, ops):
    tpb, bar = piece.tpb, bar_ticks(piece)
    q = lambda x: str(Fraction(x, tpb))
    phrases, calls, used = find_phrases(stms, seg) if "phrase" in ops else ({}, [], set())
    lines = ["", f"key {key}"]
    last = None
    for t, c in sorted(chords.items()):       # solo los cambios: el acorde sigue vigente
        if c != last:
            lines.append(f"harmony @{q(t)} {c}")
        last = c
    lines.append("")
    lines += [f"figure {n} = " + " ".join(f"{q(o)}:{r}:{q(d)}" for o, r, d in s)
              for n, s in sorted(figures.items(), key=lambda x: int(x[0][1:]))]
    lines += [f"phrase {n} = " + " ".join(s) for n, s in phrases.items()]
    body = []
    for c in calls:
        txt = (f"call {c['name']} v{c['v'] + 1} @* len={q(seg)} on=" + "/".join(c["on"]) + " "
               + " ".join(f"{op} {k}{val}" for op, k, val in c["mods"]))
        body.append((c["t"], c["v"], txt.rstrip()))
    body += [(c["t"], c["v"], stm_text(c, "*")) for i, c in enumerate(stms) if i not in used]
    done = []
    for t, v, txt, period, n in fold_regular(body):
        txt = txt.replace("@*", f"@{q(t)}")
        if n > 1:
            txt += f" every={q(period)} times={n}"
        done.append((t, v, txt))
    done.sort(key=lambda x: (x[0], x[2].startswith("double"), x[1]))
    return lines + [f"{x:<52} # c.{t // bar + 1}" for t, _, x in done]


def derivation(stms, seg, bar):
    """Árbol legible: qué es variante de qué y con qué cambios."""
    kids = defaultdict(list)
    usual = usual_on(stms)
    for c in stms:
        where = f"c.{c['t'] // bar + 1}" + (f"+{c['t'] % bar * 1.0 / bar:.2f}" if c["t"] % bar else "") + f" v{c['v'] + 1}"
        if c["kind"] == "fill":
            odd = "~" in c["on"]          # variación, o acorde mal estimado
            ref = usual[(c["fig"], c["v"])][0]
            if c["on"] != ref:
                what = f"otra disposición ({c['on']}; lo habitual es {ref[3:]})"
                what += ", con nota ajena al acorde" if odd else ""
            else:
                what = f"nota ajena al acorde ({c['on']})" if odd else "igual"
            kids[c["fig"]].append(f"{where}: {what}")
        elif c["kind"] == "var":
            kids[c["fig"]].append(f"{where}: {c['edits']}")
        elif c["kind"] == "mix":
            kids[c["fig"]].append(f"{where}: ritmo de {c['fig']}, orden de {c['pitch']}")
        else:
            kids["dobles"].append(f"{where}: dobla v{c['of'] + 1} a {c['interval']:+d} grados")
    out = []
    for f in sorted(kids):
        same = [x for x in kids[f] if x.endswith(": igual")]
        out.append(f"{f}  ({len(same)} veces igual, {len(kids[f]) - len(same)} variadas)")
        out += [f"  └ {x}" for x in kids[f] if x not in same]
    return "\n".join(out)


# ─────────────────────────────── alto nivel ────────────────────────────────
def build_layered(piece, source, seg, kw, layer):
    """Un candidato a programa: capa (si seg) + motivos clásicos sobre lo que sobra."""
    lines, rest, stms = [], piece, []
    if seg:
        figures, stms = derive(piece, seg, layer["key"], layer["chords"], layer["ops"],
                               layer["max_edits"], kw.get("min_notes", 3))
        if not stms:
            return None
        done = {(c["t"], c["v"]) for c in stms}
        rest = Piece(piece.tpb, piece.voices,
                     [n for n in piece.notes if (n[1] // seg * seg, n[0]) not in done or n[3] == 0],
                     piece.events)
        lines = layer_text(piece, seg, layer["key"], layer["chords"], figures, stms, layer["ops"])
    motifs, idx, covered = induce(rest, **kw)
    text = to_program(piece, motifs, idx, covered, source, lines, rest)
    where = {pt: i for i, pt in enumerate(idx.pts)}
    for m in sorted(motifs, key=lambda m: len(m[1]))[:200]:      # quitar motivos que encarecen
        ids = [where[n] for k, a in m[2] for p in expand(k, a) for n in p.notes(m[1])]
        fewer = [x for x in motifs if x is not m]
        cov = covered.copy()
        cov[ids] = False
        trial = to_program(piece, fewer, idx, cov, source, lines, rest)
        if text_bits(trial) < text_bits(text):
            motifs, covered, text = fewer, cov, trial
    return dict(text=text, bits=text_bits(text), motifs=motifs, idx=idx, covered=covered,
                rest=rest, seg=seg, stms=stms)


def compress_f(piece, source="", ops=ALL_OPS, layers=True, key=None, harmony=None,
             max_edits=0.34, seg=None, **kw):
    """-> (texto, estadísticas, …). Lanza ProgramError si la ida y vuelta no es exacta."""
    kw["ops"] = tuple(o for o in ops if o not in LAYER_OPS)
    bar = bar_ticks(piece)
    options = [build_layered(piece, source, 0, kw, None)]
    lops = tuple(o for o in ops if o in LAYER_OPS)
    if layers and "figure" in lops:
        k, chords = estimate_harmony(piece, bar, key, harmony)
        layer = dict(key=k, chords=chords, ops=lops, max_edits=max_edits)
        for size in ([seg] if seg else [bar, bar // 2, 2 * bar]):
            options.append(build_layered(piece, source, size, kw, layer))
    best = min((o for o in options if o), key=lambda o: o["bits"])
    text, motifs, idx, covered = best["text"], best["motifs"], best["idx"], best["covered"]
    back, st = parse_program_f(text)
    if back.keys() != piece.keys():
        miss, extra = piece.keys() - back.keys(), back.keys() - piece.keys()
        raise ProgramError(f"fallo interno de ida y vuelta: faltan {sum(miss.values())}, "
                           f"sobran {sum(extra.values())} notas")
    n = len(piece.notes)
    size = st["motif_symbols"] + st["call_symbols"] + C_NOTE * st["literal"]
    bar = bar_ticks(piece)
    total, lit = Counter(t // bar + 1 for _, t, _, _, _ in piece.notes), Counter()
    for v, t, p, d in literal_notes(best["rest"], idx, covered):
        lit[t // bar + 1] += 1
    stats = dict(notes=n, voices=len(piece.voices), motifs=st["motifs"],
                 statements=dict(st["statements"]), literal_notes=st["literal"],
                 explained=round(1 - st["literal"] / n, 4) if n else 0.0,
                 symbols_literal=C_NOTE * n, symbols_program=size,
                 ratio=round(C_NOTE * n / size, 3) if size else 1.0,
                 bars=[dict(bar=b, notes=total[b], literal=lit[b]) for b in sorted(total)])
    uses = []
    for name, shape, stms, deg in motifs:
        plays = [p for k, a in stms for p in expand(k, a)]
        uses.append(dict(name=name, notes=len(shape), appearances=len(plays),
                         degrees=deg,
                         transformed=sum(p.tr[:3] != (False, False, 1) for p in plays),
                         covers=sum(len(shape) - len(p.drop) for p in plays)))
    stats["motif_use"] = uses
    rel = [str((c["t"], c["v"], c["kind"], c.get("shape"), c.get("edits"), c.get("of"), c.get("interval")))
           for c in best["stms"]]
    rel += [str((p.voice, p.t, shape, p.tr[:3], p.drop))
            for _, shape, stms, _ in motifs for k, a in stms for p in expand(k, a)]
    stats["relations"] = sorted(rel)
    stats["by_bar"] = {}                  # "c.N vM" -> (figuras del compás, operadores)
    for c in sorted(best["stms"], key=lambda c: c["t"]):
        if "fig" in c:
            figs, done = stats["by_bar"].setdefault(f"c.{c['t'] // bar + 1} v{c['v'] + 1}", ([], []))
            figs.append(c["fig"])
            done[:] = sorted(set(done) | set(c.get("edits", "").split()[::2]))
    stats["form"] = [x for x in text.splitlines() if x.startswith("phrase ")]
    lit_bits = text_bits("\n".join(f"note v{v + 1} @{Fraction(t, piece.tpb)} {pname(p)} {Fraction(d, piece.tpb)}"
                                   for v, t, p, d, _ in sorted(piece.notes, key=lambda x: (x[0], x[1]))))
    stats["bits_ratio"] = round(lit_bits / best["bits"], 3) if best["bits"] else 1.0
    stats["classic_bits_ratio"] = round(lit_bits / options[0]["bits"], 3) if options[0]["bits"] else 1.0
    stats["segment"] = str(Fraction(best["seg"], piece.tpb)) if best["seg"] else None
    stats["tree"] = derivation(best["stms"], best["seg"], bar) if best["seg"] else ""
    stats["pairs"] = sorted((c["t"], c["v"]) for c in best["stms"])
    return text, stats, (best["rest"], idx, covered)


def summary_f(s):
    st = ", ".join(f"{v} {k}" for k, v in sorted(s["statements"].items())) or "ninguna"
    return (f"{s['notes']} notas en {s['voices']} voces · {s['motifs']} motivos · sentencias: {st}\n"
            f"explicado por reglas: {s['explained']:.0%} ({s['literal_notes']} notas literales)\n"
            f"tamaño: {s['symbols_program']} símbolos frente a {s['symbols_literal']} "
            f"literales → compresión ×{s['ratio']:.2f}\n"
            f"en bits: ×{s['bits_ratio']:.2f} (solo motivos clásicos: ×{s['classic_bits_ratio']:.2f}) · "
            + (f"capa de figuras, segmento de {s['segment']} pulsos" if s["segment"] else "gana el programa clásico"))


def build_args(a):
    ops = () if a.ops.strip() == "none" else tuple(x.strip() for x in a.ops.split(",") if x.strip())
    bad = set(ops) - set(ALL_OPS)
    if bad:
        raise ProgramError(f"--ops desconocidas: {', '.join(sorted(bad))}")
    if not 0.5 <= a.tol <= 1.0:
        raise ProgramError("--tol debe estar entre 0.5 y 1.0")
    if not 2 <= a.min_notes <= a.max_notes:
        raise ProgramError("se requiere 2 ≤ --min-notes ≤ --max-notes")
    if a.window < 1 or a.min_transform_notes < 2:
        raise ProgramError("--window ≥ 1 y --min-transform-notes ≥ 2")
    return dict(min_notes=a.min_notes, max_notes=a.max_notes, min_tnotes=a.min_transform_notes,
                ops=ops, tol=a.tol, window=a.window, layers=a.layers == "on", key=a.key,
                max_edits=a.max_edits, harmony=a.harmony, seg=a.seg)


def load_piece(a):
    piece = read_midi(a.midi, a.grid)
    if not piece.notes:
        raise ProgramError("el MIDI no tiene notas")
    if isinstance(a.harmony, str):
        a.harmony = read_harmony_file(a.harmony, piece.tpb)
    if isinstance(a.seg, str):
        a.seg = int(Fraction(a.seg) * piece.tpb)
    if a.grid:
        print(f"aviso: cuantizado a {a.grid} pulsos; la exactitud es respecto al MIDI cuantizado",
              file=sys.stderr)
    return piece




def shuffled(piece, seed=1, within=0):
    """Misma obra (ritmo, voces, alturas disponibles) con el orden de las alturas al azar."""
    rng = random.Random(seed)
    by_voice = defaultdict(list)
    for n in piece.notes:
        by_voice[(n[0], n[1] // within if within else 0)].append(n[2])
    for pitches in by_voice.values():
        rng.shuffle(pitches)
    it = {v: iter(x) for v, x in by_voice.items()}
    notes = [(v, t, next(it[(v, t // within if within else 0)]), d, vel) for v, t, _, d, vel in piece.notes]
    return Piece(piece.tpb, piece.voices, notes, piece.events)




def check_truth(path, by_bar):
    """Líneas «c.9 v1 = c.1 [alt …]»: el analista dice que ese compás es variante de aquel."""
    hits = total = 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            tok = re.sub(r"(^|\s)#.*$", "", line).split()
            if not tok:
                continue
            if len(tok) < 4 or tok[2] != "=":
                raise ProgramError(f"--truth: línea no válida: {line.strip()!r}")
            here, there = by_bar.get(f"{tok[0]} {tok[1]}"), by_bar.get(f"{tok[3]} {tok[1]}")
            ok = bool(here and there and here[0] == there[0] and here[1] == sorted(set(tok[4:])))
            total += 1
            hits += ok
            if not ok:
                print(f"  no coincide: {line.strip()}  (programa: {here} frente a {there})")
    print(f"relaciones del analista reconstruidas: {hits}/{total}")


def cmd_audit_f(a):
    """Contra el autoengaño: obra frente a varias barajadas por operador, y estabilidad."""
    piece = load_piece(a)
    bar = bar_ticks(piece)
    noise = [shuffled(piece, seed, within) for seed in range(1, a.shuffles + 1) for within in (0, bar)]
    args = build_args(a)

    def run(p, **over):
        return compress_f(p, **{**args, **over})[1]

    full, ctrl = run(piece), [run(p) for p in noise]
    mean = lambda xs: sum(xs) / len(xs)
    print(f"{'sin operador':<14}{'obra':>8}{'barajadas':>11}   aporta obra / barajada (máx.)")
    print(f"{'(ninguno)':<14}{full['bits_ratio']:>8.2f}{mean([c['bits_ratio'] for c in ctrl]):>11.2f}")
    for op in args["ops"]:
        less = tuple(o for o in args["ops"] if o != op)
        w, c = run(piece, ops=less), [run(p, ops=less) for p in noise]
        dw = full["bits_ratio"] - w["bits_ratio"]
        dc = max(x["bits_ratio"] - y["bits_ratio"] for x, y in zip(ctrl, c))
        verdict = "ok" if dw > max(dc, 0) + 0.005 else "no demostrado en esta obra"
        print(f"{op:<14}{w['bits_ratio']:>8.2f}{mean([x['bits_ratio'] for x in c]):>11.2f}   "
              f"{dw:+.2f} / {dc:+.2f}  {verdict}")
    print("\nestabilidad: relaciones (qué, de qué y con qué cambios) en común con la búsqueda actual")
    base = set(full["relations"])
    for label, over in (("--max-edits 0.25", dict(max_edits=0.25)), ("--max-edits 0.5", dict(max_edits=0.5)),
                        ("--window 100", dict(window=100)), ("--window 400", dict(window=400)),
                        ("--min-notes +1", dict(min_notes=args["min_notes"] + 1)),
                        ("--seg 1 compás*", dict(seg=bar))):
        other = set(run(piece, **over)["relations"])
        union = base | other
        print(f"  {label:<18}{len(base & other) / len(union) if union else 1:.0%}")
    print("  (* cambia la unidad de análisis: un valor bajo puede deberse solo a eso)")
    if a.truth:
        print()
        check_truth(a.truth, run(piece, seg=bar)["by_bar"])   # siempre compás a compás
    return 0


def cmd_harmony(a):
    piece = read_midi(a.midi)
    _, chords = estimate_harmony(piece, bar_ticks(piece), a.key)
    ensure_dir(a.out)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("".join(f"harmony @{Fraction(t, piece.tpb)} {c}  # c.{t // bar_ticks(piece) + 1}\n"
                        for t, c in sorted(chords.items())))
    print(f"{len(chords)} acordes → {a.out} (corrígelos y pásalos con --harmony)")
    return 0


def read_program(path):
    with open(path, encoding="utf-8") as f:
        return parse_program(f.read())[0]


def cmd_render(a):
    piece = read_program(a.program)
    ensure_dir(a.out)
    write_midi(piece, a.out)
    print(f"{len(piece.notes)} notas → {a.out}")
    return 0




def ensure_dir(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)


def dump_json(obj, path):
    ensure_dir(path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)


# ──────────────────────────────── selftest ─────────────────────────────────
def selftest_f():
    import tempfile
    rng = random.Random(7)
    T = 480
    motif = [(0, 0, T), (T, 2, T // 2), (3 * T // 2, 4, T // 2), (2 * T, 7, T), (3 * T, 5, T // 2),
             (7 * T // 2, 11, T // 2)]

    def put(v, t, p, **kw):
        f = transform(motif, **kw)
        return [(v, t + o, p + s, d, 90) for o, s, d in f]

    def check(label, notes, voices, expect, **kw):
        piece = Piece(T, voices, notes, [(0, 0, {"type": "set_tempo", "tempo": 500000}, True)])
        text, stats, _ = compress_f(piece, **kw)
        with tempfile.TemporaryDirectory() as tmp:
            m1, m2 = os.path.join(tmp, "a.mid"), os.path.join(tmp, "b.mid")
            write_midi(piece, m1)
            write_midi(parse_program_f(text)[0], m2)
            exact = read_midi(m1).keys() == piece.keys() == read_midi(m2).keys()
        ok = exact and expect(text, stats)
        print(f"{'ok ' if ok else 'FALLO'} {label}: explicado {stats['explained']:.0%}, ×{stats['ratio']:.2f}")
        if not ok:
            print(text)
        return ok

    three = [(1, 0), (2, 1), (3, 2)]
    results = [
        check("canon a 3 voces", put(0, 0, 60) + put(1, 4 * T, 67) + put(2, 8 * T, 74), three,
              lambda x, s: "canon A" in x and "delay=4" in x and s["literal_notes"] == 0),
        check("inversión y aumentación",
              put(0, 0, 60) + put(0, 8 * T, 64, invert=True) + put(0, 16 * T, 55, stretch=Fraction(2))
              + put(0, 32 * T, 62), [(0, 0)],
              lambda x, s: " invert" in x and "stretch=2" in x and s["literal_notes"] == 0),
        check("retrógrado", put(0, 0, 60) + put(0, 8 * T, 60, retro=True) + put(0, 16 * T, 65), [(0, 0)],
              lambda x, s: " retro" in x and s["literal_notes"] == 0),
        check("secuencia", [n for k in range(5) for n in put(0, k * 4 * T, 60 + 2 * k)], [(0, 0)],
              lambda x, s: "every" in x and "step=2" in x and "times=5" in x),
        check("secuencia tonal y cambio de modo",
              [(0, k * 4 * T + j * T, from_degree(to_degree(60, "C") + k + x, "C"), T, 90)
               for k in range(4) for j, x in enumerate((0, -1, 0, 2, 5))]
              + [(0, 40 * T + j * T, p, T, 90) for j, p in enumerate((60, 59, 60, 63, 68))], [(0, 0)],   # C B C Eb Ab: solo Do menor
              lambda x, s: "degrees" in x and "scale=Cm" in x and "step=1" in x and s["literal_notes"] == 0),
        check("desfase", [(v, k * per + o, 60 + s, d, 90)
                          for v, per in ((0, 4 * T), (1, 4 * T + T // 4)) for k in range(6)
                          for o, s, d in motif], [(1, 0), (2, 1)],
              lambda x, s: "phase" in x and "times=6" in x and s["literal_notes"] == 0),
        check("variante con nota omitida", put(0, 0, 60) + put(0, 8 * T, 62)[:3] + put(0, 8 * T, 62)[4:]
              + put(0, 16 * T, 65), [(0, 0)], lambda x, s: "drop=" in x and s["literal_notes"] == 0, tol=0.75),
        check("ruido: queda como residuo",
              [(0, k * T, rng.randrange(40, 90), rng.choice([60, 120, 180, 240, 360, 480]), 50 + k)
               for k in range(30)], [(0, 0)], lambda x, s: s["explained"] < 0.3),
        check("percusión y notas duplicadas",
              [(0, k * T + o, p, T // 4, 100) for k in range(8) for o, p in ((0, 36), (T // 2, 42), (3 * T // 4, 38))]
              + [(0, 0, 36, T // 4, 100)], [(1, DRUM)], lambda x, s: " invert" not in x and s["literal_notes"] >= 1),
    ]
    # tema con variaciones de relaciones conocidas
    chords = ((60, 64, 67), (62, 65, 69), (59, 62, 67), (60, 64, 67))
    E = T // 2
    theme = []
    for b, ch in enumerate(chords * 3):
        row = [(b * 4 * T + j * T, ch[r], T) for j, r in enumerate((0, 1, 2, 1))]
        if b == 5:                                   # una nota cambiada
            row[3] = (row[3][0], scale_step(row[3][1], 1, "C"), T)
        if b == 9:                                   # disminución en la segunda nota
            t0, p0, _ = row[1]
            row[1:2] = [(t0, p0, E), (t0 + E, scale_step(p0, 1, "C"), E)]
        theme += [(0, t, p, d, 90) for t, p, d in row]
    results.append(check("tema con variaciones: alt y nota de paso", theme, [(0, 0)],
                         lambda x, s: "alt 4=+1" in x and "ornament 2=passing" in x and s["literal_notes"] == 0,
                         key="C", harmony={b * 4 * T: c for b, c in enumerate(("C", "Dm", "G/B", "C") * 3)}))
    # figuras que se alternan (frase), bordadura, mezcla y doblaje
    def bars(rows, v=0):
        return [(v, b * 4 * T + o, p, d, 90) for b, row in enumerate(rows) for o, p, d in row]

    a_, b_ = [0, 1, 2, 1], [2, 0, 1, 0]
    mk = lambda order: [(j * T, (60, 64, 67)[r], T) for j, r in enumerate(order)]
    orn = mk(a_)[:2] + [(2 * T, 67, T // 2), (5 * T // 2, 69, T // 4), (11 * T // 4, 67, T // 4)] + mk(a_)[3:]
    form = [mk(a_), mk(b_), mk(a_), mk(a_)] * 3 + [orn]
    third = [[(o, scale_step(p, 2, "C"), d) for o, p, d in row] for row in form]
    fixed = {b * 4 * T: "C" for b in range(13)}
    results.append(check("frase, bordadura y doblaje", bars(form) + bars(third, 1), [(1, 0), (2, 1)],
                         lambda x, s: all(w in x for w in ("phrase P1", "ornament 3=upper", "double v2"))
                         and s["literal_notes"] == 0, key="C", harmony=fixed))
    for label, pitch, edit in (("alt de una nota ajena", 69, "alt 3=+1"), ("alt de una nota del acorde", 72, "alt 3=+3")):
        rows = [[(j * T, p, T) for j, p in enumerate((60, 64, pitch if b == 2 else 67, 64))] for b in range(4)]
        results.append(check(label, bars(rows), [(1, 0)],
                             lambda x, s: edit in x and "every=" in x and edit in s["tree"],
                             key="C", harmony={b * 4 * T: "C" for b in range(4)}, ops=LAYER_OPS))
    names = ["C", "Am", "Dm", "G", "F", "Em"]
    order = [rng.randrange(6) for _ in range(32)]          # armonía sin periodo: solo vale la figura
    moving = {b * 4 * T: names[k] for b, k in enumerate(order)}

    def under(rows):
        return bars([[(o, ladder(moving[b * 4 * T], p), d) for o, p, d in r] for b, r in enumerate(rows)])

    def rung(ranks):
        return [(j * T, r + 1, T) for j, r in enumerate(ranks)]

    four = rung([0, 1, 2, 1])
    for label, row, edit in (("nota omitida", four[:2] + four[3:], "rest 3=-"),
                             ("nota añadida", four + [(5 * T // 2, 4, T // 2)], "add 3=1/2:")):
        results.append(check(label, under([four] * 21 + [row] + [four] * 2), [(1, 0)],
                             lambda x, s: edit in x and s["literal_notes"] == 0,
                             key="C", harmony=moving, ops=LAYER_OPS, seg=4 * T))
    passing = [(0, 60, T), (T, 64, T // 2), (3 * T // 2, 65, T // 2), (2 * T, 67, T), (3 * T, 64, T)]
    plain = mk([0, 1, 2, 1])
    results.append(check("nota de paso", bars([plain, plain, passing, plain]), [(1, 0)],
                         lambda x, s: "ornament 2=passing" in x and s["literal_notes"] == 0,
                         key="C", harmony={b * 4 * T: "C" for b in range(4)}, ops=LAYER_OPS))
    A, B = rung([0, 1, 2, 1]), rung([2, 0, 1, 0])
    V = A[:3] + [(3 * T, 3, T)]
    results.append(check("frase con variación", under([A, B, A, A, A, B, A, V]), [(1, 0)],
                         lambda x, s: "phrase P1 = F1 F2 F1 F1" in x and "alt 4." in x,
                         key="C", harmony=moving, ops=LAYER_OPS, seg=4 * T))
    C_, D_ = rung([1, 2, 0, 2]), rung([0, 2, 1, 2])
    results.append(check("frases de frases", under([A, B, A, A, C_, D_, C_, C_] * 3), [(1, 0)],
                         lambda x, s: "phrase Q1 = P1 P2" in x,
                         key="C", harmony=moving, ops=LAYER_OPS, seg=4 * T))
    two = [mk([0, 1, 2, 1]), [(j * T, (62, 65, 69)[r], T) for j, r in enumerate((0, 1, 2, 1))]]
    results.append(check("dos acordes en un segmento", bars(two * 4), [(1, 0)],
                         lambda x, s: "~" not in x.split("vel ")[0], key="C", ops=LAYER_OPS, seg=8 * T,
                         harmony={b * 4 * T: ("C", "Dm")[b % 2] for b in range(8)}))
    piece, _ = parse_program_f("mprog 1\ntpb 480\nvoice v1 track=0 channel=0\nvoice v2 track=1 channel=1\n"
                             "key C\nharmony @0 C\nharmony @4 Dm\nfigure F = 0:1:1 1:2:1\n"
                             "double v2 @0 of=v1 interval=2 every=4 times=2\nfill F v1 @0 on=1,2 every=4 times=2\n")
    ok = sorted(n[1] * 1000 + n[2] for n in piece.notes if n[0] == 0) == [60, 480064, 1920062, 2400065] \
        and len(piece.notes) == 8
    print(f"{'ok ' if ok else 'FALLO'} every/times con cambio de armonía")
    results.append(ok)
    piece, _ = parse_program_f("mprog 1\ntpb 480\nvoice v1 track=0 channel=0\nkey C\nharmony @0 C\n"
                             "figure F = 0:1:1 1:2:1\nfigure G = 0:2:2 2:1:2\nmix rhythm=G pitch=F v1 @0 on=1,2\n")
    ok = sorted(n[1:4] for n in piece.notes) == [(0, 60, 960), (960, 64, 960)]
    print(f"{'ok ' if ok else 'FALLO'} mix escrito a mano")
    results.append(ok)
    # un programa editado a mano se ejecuta
    piece, _ = parse_program_f("mprog 1\ntpb 480\nvoice v1 track=0 channel=0\n"
                             "motif A = 0:0:1 1:4:1\nevery A v1 @0 C4 period=2 times=3 step=2\n"
                             "note v1 @6 F#4 3/2  # final\n")
    hand = len(piece.notes) == 7 and max(n[2] for n in piece.notes) == 72 - 4
    print(f"{'ok ' if hand else 'FALLO'} programa escrito a mano")
    results.append(hand)
    print("SELFTEST", "OK" if all(results) else "FALLO")
    return 0 if all(results) else 1

# ═════════════════════════════ motor «acordes» ════════════════════════════
# ──────────────────────────────── búsqueda ─────────────────────────────────
class Index_a:
    """Puntos únicos (voz, t, pitch, dur) codificados como enteros para buscar en bloque."""
    def __init__(self, piece):
        pts = sorted({(v, t, p, d) for v, t, p, d, _ in piece.notes})
        self.pts = pts
        a = np.array(pts, dtype=np.int64).reshape(-1, 4)
        self.v, self.t, self.p, self.d = a[:, 0], a[:, 1], a[:, 2], a[:, 3]
        self.durs = np.unique(self.d)
        self.NT = int(self.t.max()) + 1 if len(pts) else 1
        self.ND = len(self.durs) + 1
        self.NV = len(piece.voices) + 1
        if self.NV * self.NT * 128 * self.ND >= 2 ** 62:
            raise ProgramError("obra demasiado larga o con demasiada resolución; usa --grid")
        self.did = np.searchsorted(self.durs, self.d)
        self.keys = self.encode(self.v, self.t, self.p, self.did)     # ordenado como pts
        self.drum = np.array([ch == DRUM for _, ch in piece.voices], dtype=bool)
        self.freq = np.bincount(self.did, minlength=len(self.durs))
        is_drum = self.drum[self.v] if len(pts) else np.zeros(0, dtype=bool)
        self.by_dur = {flag: [np.nonzero((self.did == k) & (is_drum == flag))[0] for k in range(len(self.durs))]
                       for flag in (False, True)}

    def encode(self, v, t, p, did):
        return ((v * self.NT + t) * 128 + p) * self.ND + did

    def occurrences(self, shape, drum, tol, fixed_pitch=None):
        """shape ya transformada. -> (ids [n_occ, len], anclas (v, t, p)); -1 = nota ausente."""
        L = len(shape)
        need = max(2, int(np.ceil(tol * L - 1e-9)))
        offs = np.array(shape, dtype=np.int64)
        dur_id = np.searchsorted(self.durs, offs[:, 2])
        exists = (dur_id < len(self.durs))
        exists[exists] = self.durs[dur_id[exists]] == offs[exists, 2]
        if exists.sum() < need:
            return None
        usable = np.nonzero(exists)[0]
        usable = usable[np.argsort(self.freq[dur_id[usable]], kind="stable")]
        found = []
        for k in usable[:1 + L - need]:
            sel = self.by_dur[drum][dur_id[k]]
            t0, p0 = self.t[sel] - offs[k, 0], self.p[sel] - offs[k, 1]
            ok = (t0 >= 0) & (p0 >= -127) & (p0 <= 254)
            if fixed_pitch is not None:      # percusión: la altura es el instrumento
                ok &= p0 == fixed_pitch
            found.append(np.stack([self.v[sel][ok], t0[ok], p0[ok]], axis=1))
        if len(found) == 1:
            anchors = found[0]
        else:
            a = np.concatenate(found)
            code = (a[:, 0] * self.NT + a[:, 1]) * 512 + a[:, 2] + 128      # ancla en un entero
            code.sort()
            code = code[np.concatenate(([True], code[1:] != code[:-1]))]
            anchors = np.stack([code // 512 // self.NT, code // 512 % self.NT, code % 512 - 128], axis=1)
        if need == L:                        # exacta: descartar anclas nota a nota
            for k in usable[1:]:
                if len(anchors) < 1:
                    break
                t, p = anchors[:, 1] + offs[k, 0], anchors[:, 2] + offs[k, 1]
                valid = (t >= 0) & (t < self.NT) & (p >= 0) & (p < 128)
                key = self.encode(anchors[:, 0], np.where(valid, t, 0), np.where(valid, p, 0), dur_id[k])
                pos = np.minimum(np.searchsorted(self.keys, key), len(self.keys) - 1)
                anchors = anchors[valid & (self.keys[pos] == key)]
        if not len(anchors):
            return None
        t = anchors[:, 1:2] + offs[:, 0]
        p = anchors[:, 2:3] + offs[:, 1]
        valid = (t >= 0) & (t < self.NT) & (p >= 0) & (p < 128) & exists
        keys = self.encode(anchors[:, 0:1], np.where(valid, t, 0), np.where(valid, p, 0),
                           np.where(exists, dur_id, 0))
        pos = np.minimum(np.searchsorted(self.keys, keys), len(self.keys) - 1)
        ids = np.where(valid & (self.keys[pos] == keys), pos, -1)
        keep = (ids >= 0).sum(axis=1) >= need
        return (ids[keep], anchors[keep]) if keep.any() else None


def degree_views_a(piece, idx):
    """Una vista por escala: las notas de la escala con la altura sustituida por su grado.
    -> [(escala, Index, ids_en_idx)], las escalas que más notas contienen primero."""
    main_a = {pt: i for i, pt in enumerate(idx.pts)}
    pitched = [pt for pt in idx.pts if not idx.drum[pt[0]]]
    views = []
    for scale in SCALES:
        notes, back = [], {}
        for v, t, p, d in pitched:
            q = to_degree(p, scale)
            if q is not None:
                notes.append((v, t, q, d, 1))
                back[(v, t, q, d)] = main_a[(v, t, p, d)]
        if notes:
            view = Index_a(Piece(piece.tpb, piece.voices, notes))
            views.append((scale, view, np.array([back[pt] for pt in view.pts], dtype=np.int64)))
    views.sort(key=lambda x: -len(x[2]))
    return views


# ────────────────────────────── acordes ────────────────────────────────────
CHORDS_a = {"": (0, 4, 7), "m": (0, 3, 7), "dim": (0, 3, 6), "aug": (0, 4, 8), "sus4": (0, 5, 7),
          "sus2": (0, 2, 7), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10),
          "m7b5": (0, 3, 6, 10), "dim7": (0, 3, 6, 9)}


def chord_offsets(root, kind, ref):
    return sorted((root + i - ref) % 12 for i in CHORDS_a[kind])


def pos_pitch(pos, root, kind, ref):
    k, alt = pos
    offs = chord_offsets(root, kind, ref)
    return ref + offs[k % len(offs)] + 12 * (k // len(offs)) + alt


def pitch_pos(p, root, kind, ref):
    """Altura -> (posición del acorde más alta que no la supera, semitonos de más)."""
    offs = chord_offsets(root, kind, ref)
    m = len(offs)
    k = m * ((p - ref) // 12 + 1)
    while ref + offs[k % m] + 12 * (k // m) > p:
        k -= 1
    return k, p - (ref + offs[k % m] + 12 * (k // m))


def label_chord_a(pitches):
    """Acorde que mejor cubre un conjunto de notas. -> (fundamental, tipo)."""
    weight = Counter(p % 12 for p in pitches)
    bass = min(pitches) % 12
    best = None
    for root in range(12):
        for kind, ivs in CHORDS_a.items():
            pcs = {(root + i) % 12 for i in ivs}
            inside = sum(w for pc, w in weight.items() if pc in pcs)
            score = (2 * inside - sum(weight.values()) - 0.6 * len(pcs - set(weight))
                     - 0.1 * len(pcs) + 0.3 * (root == bass)
                     - (0.2 if kind in ("sus2", "sus4", "aug") else 0))
            if best is None or score > best[0]:
                best = (score, root, kind)
    return best[1], best[2]


def default_positions(n):
    return tuple((k, 0) for k in range(n))


class Fill:
    """Una aparición de una figura: voz, tiempo, acorde, bajo de referencia y posiciones."""
    def __init__(self, voice, t, root, kind, ref, positions):
        self.voice, self.t, self.root, self.kind, self.ref = voice, t, root, kind, ref
        self.positions = tuple(positions)

    def notes(self, shape):
        need = 1 + max(r for _, r, _ in shape)
        if len(self.positions) != need:
            raise ProgramError(f"la figura usa {need} posiciones y hay {len(self.positions)}")
        ps = [pos_pitch(x, self.root, self.kind, self.ref) for x in self.positions]
        return [(self.voice, self.t + o, ps[r], d) for o, r, d in shape]

    def chord_text(self):
        txt = f"{NAMES[self.root]}{self.kind}/{pname(self.ref)}"
        if self.positions != default_positions(len(self.positions)):
            txt += "{" + ",".join(f"{k}{a:+d}" if a else str(k) for k, a in self.positions) + "}"
        return txt


def parse_chord_a(token, n):
    m = re.fullmatch(r"([A-G][#b]?)([a-z0-9]*?)/([A-G][#b]?-?\d+)(?:\{([-+\d,]+)\})?([+-]\d+)?", token)
    if not m or m.group(2) not in CHORDS_a:
        raise ProgramError(f"acorde no válido: {token!r}")
    name = m.group(1)
    root = (_PC[name[0]] + {"#": 1, "b": -1, "": 0}[name[1:]]) % 12
    if m.group(4):
        pos = []
        for x in m.group(4).split(","):
            g = re.fullmatch(r"(-?\d+)([+-]\d+)?", x)
            if not g:
                raise ProgramError(f"posición no válida: {x!r}")
            pos.append((int(g.group(1)), int(g.group(2) or 0)))
    else:
        pos = default_positions(n)
    return root, m.group(2), parse_pitch(m.group(3)), tuple(pos)


# ──────────────────────────────── coste ────────────────────────────────────
def gam(n):
    """Bits de un entero con signo (código de Elias gamma): lo pequeño es barato."""
    return 2 * int(math.log2(2 * abs(int(n)) + 1)) + 1


class Cost:
    KIND, NAME, PITCH, CHORD = 3, 6, 7, 7

    def __init__(self, notes):
        onsets = {t for _, t, _, _ in notes}
        self.grid = math.gcd(0, *onsets, *(d for _, _, _, d in notes)) or 1
        self.T = math.log2(len(onsets) + 1)
        self.D = math.log2(len({d for _, _, _, d in notes}) + 1) + 1
        self.V = math.log2(len({v for v, _, _, _ in notes}) or 1)
        self.literal = self.KIND + self.V + self.T + self.PITCH + self.D
        self.head = self.KIND + self.NAME + self.V + self.T       # sentencia: tipo, nombre, voz, tiempo

    def definition(self, shape):
        bits, prev = self.KIND + self.NAME, 0
        for o, s, d in shape:
            bits += gam((o - prev) // self.grid) + gam(s) + self.D
            prev = o
        return bits

    def tr(self, tr):
        return 2 * tr[0] + 2 * tr[1] + 4 * (tr[2] != 1) + 5 * (tr[3] is not None)

    def edits(self, var, drop, length):
        idx = math.log2(length) + 2
        bits = idx * len(drop)
        for _, kind, val in var:
            bits += idx + (gam(val) if kind == "alt" else self.D if kind == "len"
                           else 2 + sum(gam(x) for x in val))
        return bits

    def chord(self, fill):
        bits = self.CHORD + self.PITCH + 1
        if fill.positions != default_positions(len(fill.positions)):
            bits += sum(gam(k - i) + 1 + (gam(a) if a else 0) for i, (k, a) in enumerate(fill.positions))
        return bits

    def statement(self, kind, a, length):
        if kind == "play":
            return self.head + self.PITCH + self.tr(a["tr"]) + self.edits(a.get("var", ()), a.get("drop", ()), length)
        base = self.head + self.PITCH + self.tr(a["tr"])
        if kind == "every":
            return base + self.T + gam(a["times"]) + gam(a.get("step", 0))
        if kind == "canon":
            return base + self.T + gam(a["interval"]) + self.V * len(a["voices"]) + len(a["voices"])
        return base + gam(a["times"]) + gam(a["interval"]) + len(a["voices"]) * (self.V + self.T)

    def use(self, without, length):
        return self.head + self.PITCH + len(without) * (math.log2(length) + 2)


# ──────────────────────────── transformar apariciones ──────────────────────
class Play_a:
    __slots__ = ("voice", "t", "p", "retro", "invert", "stretch", "scale", "drop", "var")

    def __init__(self, voice, t, p, retro=False, invert=False, stretch=Fraction(1), scale=None,
                 drop=(), var=()):
        # p es una altura MIDI o, si hay escala, un índice diatónico
        self.voice, self.t, self.p = voice, t, p
        self.retro, self.invert, self.stretch, self.scale = retro, invert, stretch, scale
        self.drop, self.var = tuple(drop), tuple(var)

    @property
    def tr(self):
        return (self.retro, self.invert, self.stretch, self.scale)

    def slots(self, shape):
        """Las notas sin omisiones ni alteraciones, en el orden de la definición."""
        f = transform(shape, self.retro, self.invert, self.stretch)
        if f is None:
            raise ProgramError(f"stretch={self.stretch} produce tiempos no enteros en ticks")
        pitch = (lambda x: x) if self.scale is None else (lambda x: from_degree(x, self.scale))
        return [(self.voice, self.t + o, pitch(self.p + s), d) for o, s, d in f]

    def notes(self, shape):
        edits = {i: (kind, val) for i, kind, val in self.var}
        if any(not 1 <= i <= len(shape) for i in list(edits) + list(self.drop)):
            raise ProgramError("índice de nota fuera del motivo")
        out = []
        for i, (v, t, p, d) in enumerate(self.slots(shape), 1):
            if i in self.drop:
                continue
            kind, val = edits.get(i, (None, None))
            if kind == "alt":
                out.append((v, t, p + val, d))
            elif kind == "len":
                out.append((v, t, p, val))
            elif kind == "split":
                k = len(val)
                if d % k:
                    raise ProgramError(f"split: la duración no se divide en {k}")
                out += [(v, t + j * d // k, p + off, d // k) for j, off in enumerate(val)]
            else:
                out.append((v, t, p, d))
        return out


def repair(slot, pool, free):
    """Explica una nota que falta como variación. -> (tipo, valor, ids) o None.
    pool: {(voz, ataque): [(id, altura, dur)]} ; free(id) -> bool."""
    v, t, p, d = slot
    here = [(i, q, e) for i, q, e in pool.get((v, t), ()) if free(i)]
    same = [(abs(q - p), i, q) for i, q, e in here if e == d and 0 < abs(q - p) <= 4]
    if same:
        _, i, q = min(same)
        return "alt", q - p, [i]
    for k in (2, 3, 4):
        if d % k:
            continue
        ids, offs = [], []
        for j in range(k):
            opts = [(abs(q - p), i, q - p) for i, q, e in pool.get((v, t + j * d // k), ())
                    if free(i) and e == d // k and abs(q - p) <= 4 and i not in ids]
            if not opts:
                break
            _, i, off = min(opts)
            ids.append(i)
            offs.append(off)
        if len(ids) == k:
            return "split", tuple(offs), ids
    for i, q, e in here:
        if q == p and e != d:
            return "len", e, [i]
    return None


# ──────────────────────────────── selección ────────────────────────────────
def pick_motif(shape, occs, st):
    """Apariciones disjuntas de un motivo sobre notas libres. -> (ganancia en bits, [(Play, ids)])"""
    cost, covered, L = st["cost"], st["covered"], len(shape)
    vary = L >= st["min_tnotes"] and st["tol"] < 1
    need = max(2, int(math.ceil(st["tol"] * L - 1e-9))) if vary else L
    scored = []
    for tr, (ids, anchors) in occs.items():
        transformed = bool(tr[0] or tr[1] or tr[2] != 1 or tr[3] is not None)
        if transformed and L < st["min_tnotes"]:
            continue
        fresh = (ids >= 0) & ~covered[np.where(ids >= 0, ids, 0)]
        count = fresh.sum(axis=1)
        for r in np.nonzero(count >= need)[0]:
            score = cost.literal * int(count[r]) - cost.head - cost.PITCH - cost.tr(tr)
            score -= (L - int(count[r])) * (math.log2(L) + 6)
            if score > 0:
                scored.append((score, -int(anchors[r, 1]), -int(anchors[r, 0]), tr, int(r)))
    scored.sort(key=lambda s: s[:3], reverse=True)
    used, chosen, total = set(), [], 0.0
    free = lambda i: not covered[i] and i not in used
    for _, _, _, tr, r in scored:
        ids, anchors = occs[tr]
        mine, missing = [], []
        for k in range(L):
            i = int(ids[r, k])
            if i >= 0 and free(i) and i not in mine:
                mine.append(i)
            else:
                missing.append(k)
        if len(mine) < need:
            continue
        v, t, p = (int(x) for x in anchors[r])
        play = Play_a(v, t, p, *tr)
        drop, var = [], []
        if missing:
            slots = play.slots(shape)
            for k in missing:
                fix = repair(slots[k], st["pool"], lambda i: free(i) and i not in mine)
                if fix:
                    var.append((k + 1, fix[0], fix[1]))
                    mine += fix[2]
                else:
                    drop.append(k + 1)
        gain = (cost.literal * len(mine) - cost.head - cost.PITCH - cost.tr(tr)
                - cost.edits(var, drop, L))
        if gain <= 0:
            continue
        play.drop, play.var = tuple(drop), tuple(var)
        used.update(mine)
        chosen.append((play, mine))
        total += gain
    if len(chosen) < 2:
        return 0, []
    return total - cost.definition(shape), chosen


def figure_candidates(idx, piece, min_tnotes):
    """-> {forma (ataque, orden, dur): [(Fill, ids)]} con celdas alineadas a pulso/compás."""
    bar, tpb = bar_ticks(piece), piece.tpb
    notes = [(i, pt) for i, pt in enumerate(idx.pts) if not idx.drum[pt[0]]]
    figures = defaultdict(list)
    for size in sorted({bar, 2 * bar, bar // 2, tpb, 2 * tpb} - {0}):
        cells, span = defaultdict(list), defaultdict(list)
        for i, (v, t, p, d) in notes:
            cells[(v, t // size)].append((t % size, p, d, i))
            span[t // size].append(p)
        chords = {c: label_chord_a(ps) for c, ps in span.items()}
        for (v, c), cell in cells.items():
            if len(cell) < min_tnotes:
                continue
            cell.sort()
            pitches = sorted({x[1] for x in cell})
            if len(pitches) > 8:
                continue
            shape = tuple((o, pitches.index(p), d) for o, p, d, _ in cell)
            root, kind = chords[c]
            ref = pitches[0]
            fill = Fill(v, c * size, root, kind, ref, [pitch_pos(p, root, kind, ref) for p in pitches])
            figures[shape].append((fill, [x[3] for x in cell]))
    return figures


def pick_figure(shape, instances, st):
    cost, covered = st["cost"], st["covered"]
    used, chosen, total = set(), [], 0.0
    for fill, ids in instances:
        if covered[ids].any() or used.intersection(ids):
            continue
        gain = cost.literal * len(ids) - cost.head - cost.chord(fill)
        if gain > 0:
            used.update(ids)
            chosen.append((fill, ids))
            total += gain
    if len(chosen) < 2:
        return 0, []
    return total - cost.definition(shape), chosen


# ──────────────────────────────── sentencias ───────────────────────────────
class Stm:
    """Sentencia del programa con las notas que genera (voz, t, altura, dur) y su coste."""
    __slots__ = ("kind", "a", "name", "notes", "bits")

    def __init__(self, kind, a, name, notes, bits):
        self.kind, self.a, self.name, self.notes, self.bits = kind, a, name, sorted(notes, key=lambda n: (n[1], n[0], n[2], n[3])), bits


def fold_a(plays):
    """Agrupa apariciones regulares: ('every'|'canon'|'phase'|'play', args)."""
    stm, rest = [], []
    plain = defaultdict(list)
    for p in plays:
        (rest if p.drop or p.var else plain[p.tr]).append(p)
    for tr, group in plain.items():
        runs, loose = [], []
        by_voice = defaultdict(list)
        for p in group:
            by_voice[p.voice].append(p)
        for seq in by_voice.values():
            seq.sort(key=lambda p: (p.t, p.p))
            used = [False] * len(seq)
            for i, a in enumerate(seq):
                if used[i]:
                    continue
                best = [i]
                for j in range(i + 1, min(i + 40, len(seq))):
                    per, step = seq[j].t - a.t, seq[j].p - a.p
                    if used[j] or per <= 0:
                        continue
                    chain, nxt = [i, j], 2
                    for k in range(j + 1, len(seq)):
                        if not used[k] and seq[k].t == a.t + nxt * per and seq[k].p == a.p + nxt * step:
                            chain.append(k)
                            nxt += 1
                    if len(chain) > len(best):
                        best = chain
                if len(best) >= 3:
                    for k in best:
                        used[k] = True
                    runs.append(dict(voice=a.voice, t=a.t, p=a.p, period=seq[best[1]].t - a.t,
                                     step=seq[best[1]].p - a.p, times=len(best), tr=tr))
            loose += [p for k, p in enumerate(seq) if not used[k]]
        groups = defaultdict(list)
        for r in runs:
            groups[(r["t"], r["times"], r["step"])].append(r)
        for (t, times, step), rs in groups.items():
            rs.sort(key=lambda r: r["voice"])
            intervals = {rs[k]["p"] - rs[0]["p"] - k * (rs[1]["p"] - rs[0]["p"])
                         for k in range(len(rs))} if len(rs) > 1 else set()
            if (step == 0 and len(rs) > 1 and intervals == {0}
                    and len({r["voice"] for r in rs}) == len(rs) and len({r["period"] for r in rs}) > 1):
                stm.append(("phase", dict(t=t, p=rs[0]["p"], voices=[r["voice"] for r in rs],
                                          periods=[r["period"] for r in rs], times=times,
                                          interval=rs[1]["p"] - rs[0]["p"], tr=tr)))
            else:
                stm += [("every", r) for r in rs]
        loose.sort(key=lambda p: (p.t, p.voice))
        used = [False] * len(loose)
        for i, a in enumerate(loose):
            if used[i]:
                continue
            best = [i]
            for j in range(i + 1, min(i + 30, len(loose))):
                b = loose[j]
                delay, itv = b.t - a.t, b.p - a.p
                if used[j] or b.voice == a.voice:
                    continue
                chain, voices = [i, j], {a.voice, b.voice}
                for k in range(j + 1, len(loose)):
                    c, m = loose[k], len(chain)
                    if (not used[k] and c.voice not in voices and c.t == a.t + m * delay
                            and c.p == a.p + m * itv):
                        chain.append(k)
                        voices.add(c.voice)
                if len(chain) > len(best):
                    best = chain
            if len(best) >= 3:
                for k in best:
                    used[k] = True
                b = loose[best[1]]
                stm.append(("canon", dict(t=a.t, p=a.p, voices=[loose[k].voice for k in best],
                                          delay=b.t - a.t, interval=b.p - a.p, tr=tr)))
        rest += [p for k, p in enumerate(loose) if not used[k]]
    stm += [("play", dict(voice=p.voice, t=p.t, p=p.p, tr=p.tr, drop=p.drop, var=p.var)) for p in rest]
    return stm


def expand_a(kind, a):
    """Sentencia -> lista de Play."""
    r, i, s, sc = a["tr"]
    if kind == "play":
        return [Play_a(a["voice"], a["t"], a["p"], r, i, s, sc, a.get("drop", ()), a.get("var", ()))]
    if kind == "every":
        return [Play_a(a["voice"], a["t"] + k * a["period"], a["p"] + k * a["step"], r, i, s, sc)
                for k in range(a["times"])]
    if kind == "canon":
        return [Play_a(v, a["t"] + k * a["delay"], a["p"] + k * a["interval"], r, i, s, sc)
                for k, v in enumerate(a["voices"])]
    return [Play_a(v, a["t"] + k * per, a["p"] + j * a["interval"], r, i, s, sc)
            for j, (v, per) in enumerate(zip(a["voices"], a["periods"])) for k in range(a["times"])]


def group_fills(name, shape, fills, cost):
    """fill sueltos → prog cuando comparten voz y periodo (una progresión sobre una figura)."""
    out = []
    by_voice = defaultdict(list)
    for f in fills:
        by_voice[f.voice].append(f)
    for v, seq in by_voice.items():
        seq.sort(key=lambda f: f.t)
        i = 0
        while i < len(seq):
            j = i + 1
            if j < len(seq):
                per = seq[j].t - seq[i].t
                while j + 1 < len(seq) and seq[j + 1].t - seq[j].t == per and j - i < 7:
                    j += 1
            run = seq[i:j + 1] if j - i >= 2 else seq[i:i + 1]
            notes = [n for f in run for n in f.notes(shape)]
            if len(run) == 1:
                out.append(Stm("fill", run[0], name, notes, cost.head + cost.chord(run[0])))
            else:
                bits = cost.head + cost.T + sum(cost.chord(f) for f in run)
                out.append(Stm("prog", run, name, notes, bits))
            i += len(run)
    return out


# ──────────────────────────────── jerarquía ────────────────────────────────
def find_phrases_a(stms, piece, cost, first_number, min_phrase):
    """Un nivel de jerarquía. -> (frases [(nombre, cuerpo)], sentencias nuevas)."""
    drum = [ch == DRUM for _, ch in piece.voices]
    sigs, anchors = [], []
    for s in stms:
        _, t0, p0, _ = s.notes[0]
        sigs.append(tuple((v, t - t0, p - p0, d) for v, t, p, d in s.notes))
        anchors.append((t0, p0))
    where = defaultdict(dict)
    for i, (sig, anc) in enumerate(zip(sigs, anchors)):
        where[sig].setdefault(anc, []).append(i)
    by_sig = defaultdict(list)
    for i, sig in enumerate(sigs):
        by_sig[sig].append(i)
    vectors = defaultdict(list)
    for sig, members in by_sig.items():
        members.sort(key=lambda i: anchors[i])
        has_drum = any(drum[n[0]] for n in sig)
        for a, i in enumerate(members):
            for j in members[a + 1:a + 41]:
                dt, dp = anchors[j][0] - anchors[i][0], anchors[j][1] - anchors[i][1]
                if dt > 0 and not (has_drum and dp):
                    vectors[(dt, dp)].append(i)
    gap = 2 * bar_ticks(piece)
    patterns = {}
    for (dt, dp), src in vectors.items():
        if len(src) < 2:
            continue
        src.sort(key=lambda i: anchors[i])
        run, end = [], None
        for i in src + [None]:
            if i is None or (run and anchors[i][0] - end > gap):
                if len(run) >= min_phrase:
                    patterns.setdefault(tuple(run), set()).add((dt, dp))
                run, end = [], None
            if i is not None:
                run.append(i)
                end = max(end or 0, max(n[1] + n[3] for n in stms[i].notes))

    def evaluate(body, shifts, used):
        t0, p0 = anchors[body[0]]
        length = len(body)
        allowed = length // 4
        occs, taken = [], set()
        for dt, dp in sorted({(0, 0)} | shifts):
            match, without = [], []
            for k, i in enumerate(body):
                t, p = anchors[i]
                opts = [j for j in where[sigs[i]].get((t + dt, p + dp), ())
                        if j not in used and j not in taken and j not in match]
                if opts and not (dp and any(drum[n[0]] for n in sigs[i])):
                    match.append(opts[0])
                else:
                    without.append(k + 1)
                    if len(without) > allowed:
                        break
            if len(without) <= allowed:
                saved = sum(stms[j].bits for j in match) - cost.use(without, length)
                if saved > 0:
                    taken.update(match)
                    occs.append((t0 + dt, p0 + dp, without, match, saved))
        if len(occs) < 2:
            return 0, []
        return sum(o[4] for o in occs) - sum(stms[i].bits for i in body) - cost.KIND * 2, occs

    # translaciones posibles de cada patrón: todas las que casan su primera sentencia
    heap = []
    for n, (body, shifts) in enumerate(sorted(patterns.items(), key=lambda x: (-len(x[0]) * len(x[1]), x[0]))[:4000]):
        head = body[0]
        for j in by_sig[sigs[head]]:
            dt, dp = anchors[j][0] - anchors[head][0], anchors[j][1] - anchors[head][1]
            if dt > 0:
                shifts.add((dt, dp))
        gain, _ = evaluate(body, shifts, frozenset())
        if gain > 0:
            heapq.heappush(heap, (-gain, n, body, shifts))
    used, phrases, uses = set(), [], []
    while heap:
        _, n, body, shifts = heapq.heappop(heap)
        if used.intersection(body):
            continue
        gain, occs = evaluate(body, shifts, used)
        if gain <= 0:
            continue
        if heap and gain < -heap[0][0]:
            heapq.heappush(heap, (-gain, n, body, shifts))
            continue
        name = f"P{first_number + len(phrases)}"
        content = [stms[i] for i in body]
        t0, p0 = anchors[body[0]]
        phrases.append((name, t0, p0, content))
        for t, p, without, match, _ in occs:
            used.update(match)
            notes = [(v, a + t - t0, b + p - p0, d) for k, s in enumerate(content, 1) if k not in without
                     for v, a, b, d in s.notes]
            uses.append(Stm("use", dict(t=t, p=p, without=tuple(without)), name, notes,
                            cost.use(without, len(content))))
    return phrases, [s for i, s in enumerate(stms) if i not in used] + uses


# ──────────────────────────────── inducción ────────────────────────────────
MIN_PHRASE_a = 8      # sentencias mínimas de una frase: las menores aparecen también por azar


ALL_OPS_a = ("stretch", "invert", "retro", "diatonic", "figure", "alter", "phrase")


def induce_a(piece, min_notes=3, max_notes=64, min_tnotes=5, ops=ALL_OPS_a, tol=0.75, window=200,
           min_phrase=MIN_PHRASE_a):
    """-> dict(defs, phrases, stms)."""
    idx = Index_a(piece)
    cost = Cost(idx.pts)
    covered = np.zeros(len(idx.pts), dtype=bool)
    pool = defaultdict(list)
    for i, (v, t, p, d) in enumerate(idx.pts):
        pool[(v, t)].append((i, p, d))
    st = dict(cost=cost, covered=covered, pool=pool, min_tnotes=min_tnotes,
              tol=tol if "alter" in ops else 1.0)
    heap, chosen = [], []

    if len(idx.pts) >= 2 * min_notes:
        cands, example = candidates(idx, piece, min_notes, max_notes, window)
        ranked = sorted(cands, key=lambda c: (-cands[c] * (len(c[0]) - 1), -len(c[0]), c))[:6000]
        trs = [(retro, inv, s, None)
               for retro in ([False, True] if "retro" in ops else [False])
               for inv in ([False, True] if "invert" in ops else [False])
               for s in (STRETCHES if "stretch" in ops else STRETCHES[:1])]

        def tol_for(L):
            return st["tol"] if L >= min_tnotes else 1.0

        def search(cand, which):
            shape, drum, base = cand
            res, seen = {}, set()
            for tr in which:
                if drum and tr[1]:
                    continue
                f = transform(shape, *tr[:3])
                if f is None:
                    continue
                sig = tuple(sorted(f))
                if sig in seen:
                    continue
                seen.add(sig)
                plain = tr == (False, False, 1, None)       # variaciones solo sin transformar
                occ = idx.occurrences(f, drum, tol_for(len(f)) if plain else 1.0, base if drum else None)
                if occ is not None:
                    res[tr] = occ
            return res

        def search_degrees(shape, views):
            seen, res, chromatic = set(), {}, set()
            for inv in ([False, True] if "invert" in ops else [False]):
                f = transform(shape, invert=inv)
                for scale, view, back in views:
                    occ = view.occurrences(f, False, 1.0)
                    if occ is None:
                        continue
                    ids = np.where(occ[0] >= 0, back[np.maximum(occ[0], 0)], -1)
                    rows = []
                    for r, row in enumerate(ids.tolist()):
                        key = tuple(sorted(row))
                        if key not in seen:
                            seen.add(key)
                            rows.append(r)
                            if min(row) >= 0:
                                chromatic.add(tuple((idx.p[row] - idx.p[row[0]]).tolist()))
                    if rows:
                        res[(False, inv, Fraction(1), scale)] = (ids[rows], occ[1][rows])
            return res if len(chromatic) > 1 else {}

        def push(n, kind, shape, occs):
            L = len(shape)
            total = sum(len(o[0]) for o in occs.values()) if kind != "figure" else len(occs)
            if total < 2:
                return
            covers = total * L if kind != "figure" else sum(len(i) for _, i in occs)
            bound = min(covers, 2 * len(idx.pts)) * cost.literal
            heapq.heappush(heap, (-bound, -L, n, kind, shape, occs))

        n = 0
        for cand in ranked:
            push(n, "motif", cand[0], search(cand, trs if len(cand[0]) >= min_tnotes else trs[:1]))
            n += 1
        if "diatonic" in ops:
            degrees = degree_candidates(cands, example, min_tnotes)
            views = degree_views_a(piece, idx)
            for shape in sorted(degrees, key=lambda c: (-degrees[c] * (len(c) - 1), -len(c), c))[:2000]:
                push(n, "degrees", shape, search_degrees(shape, views))
                n += 1
        if "figure" in ops:
            for shape, inst in sorted(figure_candidates(idx, piece, min_tnotes).items()):
                push(n, "figure", shape, inst)
                n += 1

    while heap:
        _, mL, n, kind, shape, occs = heapq.heappop(heap)
        gain, picked = (pick_figure if kind == "figure" else pick_motif)(shape, occs, st)
        if gain <= 0:
            continue
        if heap and gain < -heap[0][0]:
            heapq.heappush(heap, (-gain, mL, n, kind, shape, occs))
            continue
        for _, ids in picked:
            covered[ids] = True
        chosen.append((kind, shape, [x for x, _ in picked]))

    # nombres por orden de primera aparición: A, B… (motivos y grados), F1, F2… (figuras)
    chosen.sort(key=lambda m: min((x.t, x.voice) for x in m[2]))
    defs, stms, nm, nf = [], [], 0, 0
    for kind, shape, items in chosen:
        if kind == "figure":
            nf += 1
            name = f"F{nf}"
            stms += group_fills(name, shape, items, cost)
        else:
            name = motif_name(nm)
            nm += 1
            for k, a in fold_a(items):
                notes = [x for p in expand_a(k, a) for x in p.notes(shape)]
                stms.append(Stm(k, a, name, notes, cost.statement(k, a, len(shape))))
        defs.append((kind, name, shape))

    count = Counter((v, t, p, d) for v, t, p, d, _ in piece.notes)
    for i, pt in enumerate(idx.pts):
        if covered[i]:
            count[pt] -= 1
    for v, t, p, d in sorted(count.elements(), key=lambda x: (x[1], x[0], x[2])):
        stms.append(Stm("note", None, None, [(v, t, p, d)], cost.literal))

    phrases = []
    if "phrase" in ops:
        for _ in range(3):
            found, stms = find_phrases_a(stms, piece, cost, len(phrases) + 1, min_phrase)
            if not found:
                break
            phrases += found
    stms.sort(key=lambda s: (s.notes[0][1], s.notes[0][0], s.notes[0][2]))
    return dict(defs=defs, phrases=phrases, stms=stms)


def statement_text(s, q, vn):
    a = s.a
    if s.kind == "note":
        v, t, p, d = s.notes[0]
        return f"note  {vn(v)} @{q(t)} {pname(p)} {q(d)}"
    if s.kind == "use":
        txt = f"use   {s.name} @{q(a['t'])} {pname(a['p'])}"
        return txt + (" without=" + ",".join(map(str, a["without"])) if a["without"] else "")
    if s.kind == "fill":
        return f"fill  {s.name} {vn(a.voice)} @{q(a.t)} {a.chord_text()}"
    if s.kind == "prog":
        return (f"prog  {s.name} {vn(a[0].voice)} @{q(a[0].t)} every={q(a[1].t - a[0].t)} "
                + " ".join(f.chord_text() for f in a))
    tr = a["tr"]
    ref = pname(a["p"] if tr[3] is None else from_degree(a["p"], tr[3]))
    flags = ("" if not tr[0] else " retro") + ("" if not tr[1] else " invert") + \
            ("" if tr[2] == 1 else f" stretch={tr[2]}") + ("" if tr[3] is None else f" scale={tr[3]}")
    if s.kind in ("play", "every"):
        txt = f"{s.kind:<5} {s.name} {vn(a['voice'])} @{q(a['t'])} {ref}{flags}"
        if s.kind == "every":
            txt += f" period={q(a['period'])} times={a['times']}" + (f" step={a['step']}" if a["step"] else "")
        by_kind = defaultdict(list)
        for i, kind, val in a.get("var", ()):
            text = f"{val:+d}" if kind == "alt" else q(val) if kind == "len" else "/".join(map(str, val))
            by_kind[kind].append(f"{i}:{text}")
        txt += "".join(f" {k}={','.join(v)}" for k, v in by_kind.items())
        if a.get("drop"):
            txt += " drop=" + ",".join(map(str, a["drop"]))
        return txt
    head = f"{s.kind} {s.name} @{q(a['t'])} {ref}{flags} voices={','.join(vn(v) for v in a['voices'])}"
    if s.kind == "canon":
        return f"{head} delay={q(a['delay'])} interval={a['interval']}"
    return f"{head} periods={','.join(q(x) for x in a['periods'])} times={a['times']} interval={a['interval']}"


def to_program_a(piece, model, source=""):
    tpb, bar = piece.tpb, bar_ticks(piece)
    q = lambda ticks: str(Fraction(ticks, tpb))
    vn = lambda v: f"v{v + 1}"
    lines = ["mprog 2", f"# generado por music_program2.py{' desde ' + source if source else ''}", f"tpb {tpb}"]
    lines += [f"voice {vn(i)} track={t} channel={c}" for i, (t, c) in enumerate(piece.voices)]
    words = {"motif": "motif  ", "degrees": "degrees", "figure": "figure "}
    lines.append("")
    for kind, name, shape in model["defs"]:
        lines.append(f"{words[kind]} {name} = " + " ".join(f"{q(o)}:{s}:{q(d)}" for o, s, d in shape))

    def put(s, indent=""):
        lines.append(f"{indent + statement_text(s, q, vn):<56} # c.{s.notes[0][1] // bar + 1}")

    for name, t0, p0, content in model["phrases"]:
        lines.append("")
        lines.append(f"phrase {name} @{q(t0)} {pname(p0)}")
        for s in content:
            put(s, "  ")
        lines.append("end")
    lines.append("")
    lines.append("# ── la obra ──")
    for s in model["stms"]:
        put(s)
    lines.append("")
    runs = []
    for n in piece.canonical():
        if runs and runs[-1][0] == n[4]:
            runs[-1][1] += 1
        else:
            runs.append([n[4], 1])
    toks = [f"{v}*{n}" if n > 1 else str(v) for v, n in runs]
    lines += ["vel " + " ".join(toks[i:i + 16]) for i in range(0, len(toks), 16)]
    lines.append("")
    for ti, t, d, is_meta in piece.events:
        lines.append(f"event {ti} {q(t)} {int(is_meta)} " + json.dumps(d, ensure_ascii=True))
    return "\n".join(lines) + "\n"


def parse_program_a(text):
    """-> (Piece, estadísticas). El coste en bits se calcula aquí, igual para cualquier programa."""
    tpb, voices, vmap, events, vels = None, [], {}, [], []
    defs, phrases, top, body = {}, {}, [], None       # top/body: (tipo, args, notas, longitud)
    total_notes = 0

    def ticks(s):
        if tpb is None:
            raise ProgramError("falta la línea tpb antes de usar tiempos")
        f = Fraction(s) * tpb
        if f.denominator != 1 or f < 0:
            raise ProgramError(f"tiempo {s} negativo o no representable con tpb={tpb}")
        return int(f)

    def voice(s):
        if s not in vmap:
            raise ProgramError(f"voz no declarada: {s}")
        return vmap[s]

    def definition(name, kind):
        if name not in defs:
            raise ProgramError(f"no definido: {name}")
        if (defs[name][0] == "figure") != (kind == "figure"):
            raise ProgramError(f"{name}: «fill/prog» son para figuras; play/every… para motivos")
        return defs[name]

    def emit(kind, a, notes):
        nonlocal total_notes
        total_notes += len(notes) if body is None else 0
        if total_notes > 2_000_000:
            raise ProgramError("el programa genera demasiadas notas")
        (top if body is None else body[3]).append((kind, a, notes))

    lines = text.splitlines()
    if not lines or lines[0].split() not in (["mprog", "1"], ["mprog", "2"]):
        raise ProgramError("no es un programa mprog")
    for no, line in enumerate(lines[1:], 2):
        try:
            if line.startswith("event "):
                _, ti, t, meta, js = line.split(" ", 4)
                events.append((int(ti), ticks(t), json.loads(js), bool(int(meta))))
                continue
            tok = re.sub(r"(^|\s)#.*$", "", line).split()
            if not tok:
                continue
            cmd = tok[0]
            if cmd == "tpb":
                tpb = int(tok[1])
                if not 0 < tpb < 32768:
                    raise ProgramError("tpb fuera de rango")
            elif cmd == "voice":
                kv = dict(x.split("=") for x in tok[2:])
                tr, ch = int(kv["track"]), int(kv["channel"])
                if not (0 <= tr < 1024 and 0 <= ch < 16):
                    raise ProgramError("track/channel fuera de rango")
                vmap[tok[1]] = len(voices)
                voices.append((tr, ch))
            elif cmd in ("motif", "degrees", "figure"):
                shape = [(ticks(o), int(s), ticks(d)) for o, s, d in (x.split(":") for x in tok[3:])]
                if tok[2] != "=" or not shape:
                    raise ProgramError(f"se esperaba: {cmd} NOMBRE = a:s:d …")
                if cmd == "figure" and {r for _, r, _ in shape} != set(range(1 + max(r for _, r, _ in shape))):
                    raise ProgramError("figure: los órdenes deben ser 0..n-1")
                defs[tok[1]] = (cmd, shape)
            elif cmd == "vel":
                for x in tok[1:]:
                    v, _, n = x.partition("*")
                    if int(n or 1) > 2_000_000:
                        raise ProgramError("repetición de velocidad desmesurada")
                    vels += [int(v)] * int(n or 1)
            elif cmd == "note":
                emit("note", None, [(voice(tok[1]), ticks(tok[2].lstrip("@")), parse_pitch(tok[3]), ticks(tok[4]))])
            elif cmd in ("fill", "prog"):
                _, shape = definition(tok[1], "figure")
                v, t = voice(tok[2]), ticks(tok[3].lstrip("@"))
                every, chords = 0, tok[4:]
                if cmd == "prog":
                    if not chords[0].startswith("every="):
                        raise ProgramError("prog: falta every=")
                    every, chords = ticks(chords[0][6:]), chords[1:]
                elif len(chords) != 1:
                    raise ProgramError("fill admite un solo acorde")
                n = 1 + max(r for _, r, _ in shape)
                fills = [Fill(v, t + k * every, *parse_chord_a(c, n)) for k, c in enumerate(chords)]
                emit(cmd, fills, [x for f in fills for x in f.notes(shape)])
            elif cmd in ("play", "every", "canon", "phase"):
                kind_def, shape = definition(tok[1], "motif")
                rest, a = tok[2:], {}
                if cmd in ("play", "every"):
                    a["voice"] = voice(rest.pop(0))
                a["t"] = ticks(rest.pop(0).lstrip("@"))
                a["p"] = parse_pitch(rest.pop(0))
                retro, inv, scale, stretch = False, False, None, Fraction(1)
                var, drop = [], ()
                for x in rest:
                    k, _, val = x.partition("=")
                    if x == "retro":
                        retro = True
                    elif x == "invert":
                        inv = True
                    elif k == "scale":
                        if val not in SCALES:
                            raise ProgramError(f"escala desconocida: {val}")
                        scale = val
                    elif k == "stretch":
                        stretch = Fraction(val)
                        if stretch <= 0:
                            raise ProgramError("stretch debe ser > 0")
                    elif k == "drop" and cmd == "play":
                        drop = tuple(int(i) for i in val.split(","))
                    elif k in ("alt", "len", "split") and cmd == "play":
                        for item in val.split(","):
                            i, _, w = item.partition(":")
                            w = (int(w) if k == "alt" else ticks(w) if k == "len"
                                 else tuple(int(y) for y in w.split("/")))
                            if k == "split" and not 2 <= len(w) <= 16:
                                raise ProgramError("split: de 2 a 16 partes")
                            var.append((int(i), k, w))
                    elif k in ("times", "step", "interval"):
                        a[k] = int(val)
                    elif k in ("period", "delay"):
                        a[k] = ticks(val)
                    elif k == "periods":
                        a[k] = [ticks(y) for y in val.split(",")]
                    elif k == "voices":
                        a[k] = [voice(y) for y in val.split(",")]
                    else:
                        raise ProgramError(f"argumento desconocido: {x}")
                if (scale is not None) != (kind_def == "degrees"):
                    raise ProgramError("scale= es obligatorio con «degrees» y no se admite con «motif»")
                if scale is not None:
                    degree = to_degree(a["p"], scale)
                    if degree is None:
                        raise ProgramError(f"{pname(a['p'])} no pertenece a la escala {scale}")
                    a["p"] = degree
                a.update(tr=(retro, inv, stretch, scale), var=tuple(var), drop=drop)
                a.setdefault("step", 0)
                a.setdefault("interval", 0)
                if a.get("times", 0) > 100000:
                    raise ProgramError("times demasiado grande")
                if cmd == "phase" and len(a["periods"]) != len(a["voices"]):
                    raise ProgramError("phase: un periodo por voz")
                a["_len"] = len(shape)
                emit(cmd, a, [x for p in expand_a(cmd, a) for x in p.notes(shape)])
            elif cmd == "phrase":
                if body is not None:
                    raise ProgramError("las frases no se anidan en la definición (usa «use» dentro)")
                body = (tok[1], ticks(tok[2].lstrip("@")), parse_pitch(tok[3]), [])
            elif cmd == "end":
                if body is None:
                    raise ProgramError("«end» sin «phrase»")
                phrases[body[0]] = body[1:]
                body = None
            elif cmd == "use":
                if tok[1] not in phrases:
                    raise ProgramError(f"frase no definida: {tok[1]}")
                t0, p0, content = phrases[tok[1]]
                dt, dp = ticks(tok[2].lstrip("@")) - t0, parse_pitch(tok[3]) - p0
                without = ()
                for x in tok[4:]:
                    k, _, val = x.partition("=")
                    if k != "without":
                        raise ProgramError(f"argumento desconocido: {x}")
                    without = tuple(int(i) for i in val.split(","))
                if any(not 1 <= i <= len(content) for i in without):
                    raise ProgramError("without: índice fuera de la frase")
                size = sum(len(s[2]) for i, s in enumerate(content, 1) if i not in without)
                if total_notes + size > 2_000_000:
                    raise ProgramError("el programa genera demasiadas notas")
                notes = [(v, t + dt, p + dp, d) for i, s in enumerate(content, 1) if i not in without
                         for v, t, p, d in s[2]]
                emit("use", dict(without=without, _len=len(content)), notes)
            else:
                raise ProgramError(f"sentencia desconocida: {cmd}")
        except ProgramError as e:
            raise ProgramError(f"línea {no}: {e}")
        except (ValueError, KeyError, IndexError, ZeroDivisionError) as e:
            raise ProgramError(f"línea {no}: sintaxis no válida ({type(e).__name__}: {e})")
    if tpb is None:
        raise ProgramError("falta la línea tpb")
    if body is not None:
        raise ProgramError(f"la frase {body[0]} no tiene «end»")

    notes = [n for _, _, ns in top for n in ns]
    bad = [n for n in notes if not (0 <= n[2] < 128 and n[1] >= 0 and n[3] >= 0)]
    if bad:
        raise ProgramError(f"{len(bad)} notas fuera del rango MIDI (p. ej. altura {bad[0][2]})")
    order = sorted(range(len(notes)), key=lambda i: notes[i])
    if len(vels) != len(notes):
        common = Counter(vels).most_common(1)[0][0] if vels else 80
        if vels:
            print(f"aviso: el programa genera {len(notes)} notas y hay {len(vels)} velocidades; "
                  f"se usa {common} en todas", file=sys.stderr)
        vels = [common] * len(notes)
    if any(not 1 <= v <= 127 for v in vels):
        raise ProgramError("velocidad fuera de 1..127")
    full = [None] * len(notes)
    for vel, i in zip(vels, order):
        full[i] = notes[i] + (vel,)

    cost = Cost(notes) if notes else None
    bits, statements = 0.0, Counter()
    if cost:
        bits = sum(cost.definition(shape) for _, shape in defs.values())

        def price(kind, a, ns):
            if kind == "note":
                return cost.literal
            if kind == "fill":
                return cost.head + cost.chord(a[0])
            if kind == "prog":
                return cost.head + cost.T + sum(cost.chord(f) for f in a)
            if kind == "use":
                return cost.use(a["without"], a["_len"])
            return cost.statement(kind, a, a["_len"])

        for kind, a, ns in top + [s for _, _, content in phrases.values() for s in content]:
            bits += price(kind, a, ns)
            statements[kind] += 1
        bits += 2 * cost.KIND * len(phrases)
    stats = dict(notes=len(notes), statements=dict(statements), phrases=len(phrases),
                 definitions=dict(Counter(k for k, _ in defs.values())),
                 bits_program=round(bits), bits_literal=round(cost.literal * len(notes)) if cost else 0,
                 ratio=round(cost.literal * len(notes) / bits, 3) if bits else 1.0,
                 literal_notes=sum(k == "note" for k, _, _ in top)
                 + sum(k == "note" for c in phrases.values() for k, _, _ in c[2]))
    return Piece(tpb, voices, full, events), stats


# ─────────────────────────────── alto nivel ────────────────────────────────
def literal_of(model):
    """Notas de la obra generadas por «note», incluidas las que llegan dentro de frases."""
    contents = {name: (t0, p0, content) for name, t0, p0, content in model["phrases"]}

    def walk(s, dt, dp):
        if s.kind == "note":
            v, t, p, d = s.notes[0]
            yield v, t + dt, p + dp, d
        elif s.kind == "use":
            t0, p0, content = contents[s.name]
            for i, inner in enumerate(content, 1):
                if i not in s.a["without"]:
                    yield from walk(inner, dt + s.a["t"] - t0, dp + s.a["p"] - p0)

    return [n for s in model["stms"] for n in walk(s, 0, 0)]


def compress_a(piece, source="", **kw):
    """-> (texto, estadísticas, modelo). Lanza ProgramError si la ida y vuelta no es exacta."""
    model = induce_a(piece, **kw)
    text = to_program_a(piece, model, source)
    back, stats = parse_program_a(text)
    if back.keys() != piece.keys():
        miss, extra = piece.keys() - back.keys(), back.keys() - piece.keys()
        raise ProgramError(f"fallo interno de ida y vuelta: faltan {sum(miss.values())}, "
                           f"sobran {sum(extra.values())} notas")
    bar = bar_ticks(piece)
    total = Counter(t // bar + 1 for _, t, _, _, _ in piece.notes)
    lit = Counter(t // bar + 1 for _, t, _, _ in literal_of(model))
    stats["voices"] = len(piece.voices)
    stats["literal_notes"] = sum(lit.values())
    stats["explained"] = round(1 - sum(lit.values()) / max(1, len(piece.notes)), 4)
    stats["bars"] = [dict(bar=b, notes=total[b], literal=lit[b]) for b in sorted(total)]
    return text, stats, model


def summary_a(s):
    st = ", ".join(f"{v} {k}" for k, v in sorted(s["statements"].items())) or "ninguna"
    d = ", ".join(f"{v} {k}" for k, v in sorted(s["definitions"].items())) or "ninguna"
    return (f"{s['notes']} notas en {s['voices']} voces · definiciones: {d} · {s['phrases']} frases\n"
            f"sentencias: {st}\n"
            f"explicado por reglas: {s['explained']:.0%} ({s['literal_notes']} notas literales)\n"
            f"tamaño: {s['bits_program']} bits frente a {s['bits_literal']} literales → compresión ×{s['ratio']:.2f}")


# ─────────────────────────────── variaciones ───────────────────────────────
def variations_a(piece, model):
    """Para cada definición y frase: sus apariciones y en qué difieren de la primera."""
    tpb, bar = piece.tpb, bar_ticks(piece)
    q = lambda t: str(Fraction(t, tpb))
    everything = model["stms"] + [s for _, _, _, c in model["phrases"] for s in c]
    out = []
    for kind, name, shape in model["defs"]:
        rows = []
        for s in everything:
            if s.name != name or s.kind == "use":
                continue
            if kind == "figure":
                for f in (s.a if s.kind == "prog" else [s.a]):
                    rows.append(dict(t=f.t, voice=f.voice + 1, chord=f"{NAMES[f.root]}{f.kind}",
                                     bass=pname(f.ref), positions=[list(x) for x in f.positions]))
            else:
                for p in expand_a(s.kind, s.a):
                    row = dict(t=p.t, voice=p.voice + 1,
                               pitch=p.p if p.scale is None else from_degree(p.p, p.scale))
                    changes = {k: v for k, v in (("retro", p.retro), ("invert", p.invert),
                                                 ("stretch", str(p.stretch) if p.stretch != 1 else None),
                                                 ("scale", p.scale)) if v}
                    if p.var:
                        changes["edits"] = [dict(note=i, op=k, value=v) for i, k, v in p.var]
                    if p.drop:
                        changes["drop"] = list(p.drop)
                    rows.append(dict(row, **changes))
        rows.sort(key=lambda r: (r["t"], r["voice"]))
        if not rows:
            continue
        t0, p0 = rows[0]["t"], rows[0].get("pitch")
        for r in rows:
            r["bar"] = r["t"] // bar + 1
            r["delta_beats"] = q(r["t"] - t0)
            if kind != "figure":
                r["transpose"] = r["pitch"] - p0
                r["pitch"] = pname(r["pitch"])
            r["t"] = q(r["t"])
        out.append(dict(name=name, kind=kind, notes=len(shape), appearances=rows))
    for name, t0, p0, content in model["phrases"]:
        rows = [dict(bar=s.a["t"] // bar + 1, t=q(s.a["t"]), delta_beats=q(s.a["t"] - t0),
                     transpose=s.a["p"] - p0, without=list(s.a["without"]))
                for s in everything if s.kind == "use" and s.name == name]
        rows.sort(key=lambda r: Fraction(r["t"]))
        out.append(dict(name=name, kind="phrase", notes=sum(len(s.notes) for s in content),
                        statements=len(content), appearances=rows))
    return out


def describe_a(kind, row):
    if kind == "figure":
        return f"c.{row['bar']:<4} v{row['voice']}  {row['chord']:<7} bajo {row['bass']}"
    bits = [f"c.{row['bar']:<4}", f"v{row['voice']}" if "voice" in row else "  ", f"{row['transpose']:+d} st"]
    bits += [k for k in ("retro", "invert") if row.get(k)]
    bits += [f"{k}={row[k]}" for k in ("stretch", "scale") if row.get(k)]
    bits += [f"nota {e['note']}: {e['op']} {e['value']}" for e in row.get("edits", ())]
    if row.get("drop"):
        bits.append(f"sin notas {row['drop']}")
    if row.get("without"):
        bits.append(f"sin sentencias {row['without']}")
    return "  ".join(bits)


def shuffled_a(piece, seed=1):
    """Misma obra (ritmo, voces, alturas disponibles) con el orden de las alturas al azar."""
    rng = random.Random(seed)
    by_voice = defaultdict(list)
    for n in piece.notes:
        by_voice[n[0]].append(n[2])
    for pitches in by_voice.values():
        rng.shuffle(pitches)
    it = {v: iter(x) for v, x in by_voice.items()}
    return Piece(piece.tpb, piece.voices, [(v, t, next(it[v]), d, vel) for v, t, _, d, vel in piece.notes],
                 piece.events)


# ──────────────────────────────── selftest ─────────────────────────────────
def selftest_a():
    import tempfile
    rng = random.Random(7)
    T = 480
    motif = [(0, 0, T), (T, 2, T // 2), (3 * T // 2, 4, T // 2), (2 * T, 7, T), (3 * T, 5, T // 2),
             (7 * T // 2, 11, T // 2)]

    def put(v, t, p, **kw):
        return [(v, t + o, p + s, d, 90) for o, s, d in transform(motif, **kw)]

    def check(label, notes, voices, expect, **kw):
        piece = Piece(T, voices, notes, [(0, 0, {"type": "set_tempo", "tempo": 500000}, True)])
        text, stats, model = compress_a(piece, **kw)
        with tempfile.TemporaryDirectory() as tmp:
            m1, m2 = os.path.join(tmp, "a.mid"), os.path.join(tmp, "b.mid")
            write_midi(piece, m1)
            write_midi(parse_program_a(text)[0], m2)
            exact = read_midi(m1).keys() == piece.keys() == read_midi(m2).keys()
        ok = exact and expect(text, stats)
        variations_a(piece, model)
        print(f"{'ok ' if ok else 'FALLO'} {label}: explicado {stats['explained']:.0%}, ×{stats['ratio']:.2f}")
        if not ok:
            print(text)
        return ok

    one, three = [(0, 0)], [(1, 0), (2, 1), (3, 2)]
    # figura de 8 notas sobre cinco acordes distintos
    chords = [(60, 64, 67, 72, 76), (60, 62, 69, 74, 77), (59, 62, 67, 74, 77), (60, 64, 69, 76, 81),
              (60, 62, 66, 69, 74)]
    prelude = [(0, b * 4 * T + j * T // 2, ch[r], T // 2, 80) for b, ch in enumerate(chords)
               for j, r in enumerate((0, 1, 2, 3, 4, 2, 3, 4))]
    varied = put(0, 0, 60) + put(0, 8 * T, 65)
    varied[9] = (0, varied[9][1], varied[9][2] + 1, varied[9][3], 90)            # nota alterada
    third = put(0, 16 * T, 62)
    v, t, p, d, vel = third[0]
    third[0:1] = [(v, t, p, d // 2, vel), (v, t + d // 2, p + 2, d // 2, vel)]   # nota partida
    tune = [[(0, 0, T), (T, 4, T), (2 * T, 7, 2 * T)], [(0, 5, T // 2), (T // 2, 4, T // 2), (T, 2, 3 * T)],
            [(0, 9, 3 * T), (3 * T, 11, T)]]
    form = [(0, at * 4 * T + k * 4 * T + o, 60 + up + s, d, 90) for at, up in ((0, 0), (3, 0), (8, 5))
            for k, m in enumerate(tune) for o, s, d in m]
    results = [
        check("figura y armonía", prelude, one, lambda x, s: "figure  F1" in x and s["literal_notes"] == 0),
        check("alteración y disminución", varied + third, one,
              lambda x, s: "alt=" in x and "split=1:0/2" in x and s["literal_notes"] == 0,
              ops=("stretch", "invert", "retro", "alter")),   # sin grados: daría otra lectura válida
        check("jerarquía: frase repetida y transportada", form, one,
              lambda x, s: x.count("\nuse ") >= 3 and "phrase P1" in x, max_notes=4, min_phrase=2),
        check("canon a 3 voces", put(0, 0, 60) + put(1, 4 * T, 67) + put(2, 8 * T, 74), three,
              lambda x, s: "canon A" in x and s["literal_notes"] == 0),
        check("inversión y aumentación",
              put(0, 0, 60) + put(0, 8 * T, 64, invert=True) + put(0, 16 * T, 55, stretch=Fraction(2))
              + put(0, 32 * T, 62), one,
              lambda x, s: " invert" in x and "stretch=2" in x and s["literal_notes"] == 0),
        check("secuencia tonal",
              [(0, k * 4 * T + j * T, from_degree(to_degree(60, "C") + k + x, "C"), T, 90)
               for k in range(4) for j, x in enumerate((0, -1, 0, 2, 5))], one,
              lambda x, s: "degrees" in x and s["literal_notes"] == 0, ops=("diatonic",)),
        check("ruido: queda como residuo",
              [(0, k * T, rng.randrange(40, 90), rng.choice([60, 120, 180, 240, 360, 480]), 50 + k)
               for k in range(30)], one, lambda x, s: s["explained"] < 0.3 and s["ratio"] < 1.2),
        check("percusión y duplicados",
              [(0, k * 4 * T + o, p, T // 4, 100) for k in range(8)
               for o, p in ((0, 36), (T // 2, 42), (3 * T // 4, 38))] + [(0, 0, 36, T // 4, 100)],
              [(1, DRUM)], lambda x, s: " invert" not in x and s["literal_notes"] >= 1),
    ]
    piece, _ = parse_program_a(
        "mprog 2\ntpb 480\nvoice v1 track=0 channel=0\nfigure F = 0:0:1 1:1:1 2:2:1\n"
        "phrase P @0 C4\n  fill F v1 @0 C/C4\nend\nuse P @0 C4\nuse P @3 D4\n"
        "prog F v1 @6 every=3 Am/A3 G7/B3{0,1,3+1}\n")
    got = [n[2] for n in sorted(piece.notes, key=lambda n: n[1])]
    hand = got == [60, 64, 67, 62, 66, 69, 57, 60, 64, 59, 62, 68]
    print(f"{'ok ' if hand else 'FALLO'} programa escrito a mano" + ("" if hand else f" {got}"))
    results.append(hand)
    print("SELFTEST", "OK" if all(results) else "FALLO")
    return 0 if all(results) else 1


# ═════════════════════════════ unión de motores ════════════════════════════
ENGINES = ("auto", "figuras", "acordes")
ANY_OPS = tuple(dict.fromkeys(ALL_OPS + ALL_OPS_a))


def neutral_bits(text):
    """Vara común para comparar programas de los dos lenguajes (ni sus bits propios son
    comparables entre sí): modelo adaptativo de orden 1 sobre los tokens, sin vel,
    event, cabecera ni comentarios. Es una heurística, no un tamaño absoluto."""
    seen, total, bits, prev = Counter(), Counter(), 0.0, ""
    for line in text.splitlines():
        if line.startswith(("event ", "vel ", "mprog", "tpb ", "voice ", "#")):
            continue
        for tok in re.findall(r"\d+|[A-Za-z_]+|\S", re.sub(r"(^|\s)#.*$", "", line)) + [";"]:
            if tok == "#":
                tok = "sharp"
            prior = 0.4 / (1 + int(tok)) ** 2 if tok.isdigit() else 1 / 64
            ctx = "num:" + prev if tok.isdigit() else prev
            bits -= math.log2((seen[ctx, tok] + prior) / (total[ctx] + 1))
            seen[ctx, tok] += 1
            total[ctx] += 1
            if not tok.isdigit():
                prev = tok
    return bits


def parse_program(text):
    """Elige el intérprete por la cabecera: «mprog 1» (figuras) o «mprog 2» (acordes)."""
    head = text.split("\n", 1)[0].split()
    return (parse_program_a if head == ["mprog", "2"] else parse_program_f)(text)


def compress(piece, source="", engine="auto", ops=ANY_OPS, tol=None, min_phrase=MIN_PHRASE_a,
             layers=True, key=None, harmony=None, max_edits=0.34, seg=None,
             min_notes=3, max_notes=64, min_tnotes=5, window=200):
    """-> (texto, estadísticas, extra). extra["engine"] dice qué motor ganó."""
    common = dict(min_notes=min_notes, max_notes=max_notes, min_tnotes=min_tnotes, window=window)
    found, errors = {}, []
    for name in (("figuras", "acordes") if engine == "auto" else (engine,)):
        try:
            if name == "figuras":
                text, stats, state = compress_f(
                    piece, source, ops=tuple(o for o in ops if o in ALL_OPS), layers=layers, key=key,
                    harmony=harmony, max_edits=max_edits, seg=seg,
                    tol=1.0 if tol is None else tol, **common)
                extra = dict(state=state)
            else:
                mine = {o for o in ops if o in ALL_OPS_a} | ({"alter"} if "alt" in ops else set())
                text, stats, model = compress_a(
                    piece, source, ops=tuple(o for o in ALL_OPS_a if o in mine),
                    tol=0.75 if tol is None else tol, min_phrase=min_phrase, **common)
                extra = dict(model=model)
        except ProgramError as e:
            errors.append(f"{name}: {e}")
            continue
        extra["engine"] = name
        stats["engine"] = name
        found[name] = (neutral_bits(text), text, stats, extra)
    if not found:
        raise ProgramError("; ".join(errors))
    for e in errors:
        print(f"aviso: {e}", file=sys.stderr)
    best = min(found, key=lambda n: found[n][0])
    _, text, stats, extra = found[best]
    stats["neutral_bits"] = {n: round(v[0]) for n, v in found.items()}
    return text, stats, extra


def parse_ops(a):
    ops = () if a.ops.strip() == "none" else tuple(x.strip() for x in a.ops.split(",") if x.strip())
    bad = set(ops) - set(ANY_OPS)
    if bad:
        raise ProgramError(f"--ops desconocidas: {', '.join(sorted(bad))}")
    return ops


def unified_args(a):
    ops = parse_ops(a)
    if a.tol is not None and not 0.5 <= a.tol <= 1.0:
        raise ProgramError("--tol debe estar entre 0.5 y 1.0")
    if not 2 <= a.min_notes <= a.max_notes:
        raise ProgramError("se requiere 2 ≤ --min-notes ≤ --max-notes")
    if a.window < 1 or a.min_transform_notes < 2 or a.min_phrase < 2:
        raise ProgramError("--window ≥ 1, --min-transform-notes ≥ 2 y --min-phrase ≥ 2")
    return dict(engine=a.engine, ops=ops, tol=a.tol, window=a.window, min_phrase=a.min_phrase,
                min_notes=a.min_notes, max_notes=a.max_notes, min_tnotes=a.min_transform_notes,
                layers=a.layers == "on", key=a.key, harmony=a.harmony, max_edits=a.max_edits, seg=a.seg)


def describe_result(stats):
    scores = " · ".join(f"{n} {v}" for n, v in stats["neutral_bits"].items())
    head = f"motor: {stats['engine']} (bits con la vara común: {scores})"
    return head + "\n" + (summary_a if stats["engine"] == "acordes" else summary_f)(stats)


def cmd_compress(a):
    text, stats, _ = compress(load_piece(a), os.path.basename(a.midi), **unified_args(a))
    out = a.out or os.path.splitext(a.midi)[0] + ".mprog"
    ensure_dir(out)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    print(describe_result(stats))
    print(f"ida y vuelta verificada nota a nota → {out}")
    if a.json:
        dump_json(stats, a.json)
    return 0


def cmd_report(a):
    piece = load_piece(a)
    args = unified_args(a)
    _, s, extra = compress(piece, **args)
    print(describe_result(s))
    if extra["engine"] == "figuras":
        rest, idx, covered = extra["state"]
        left = Counter(literal_notes(rest, idx, covered))
        if s["motif_use"]:
            print("\nmotivo  notas  apariciones  transformadas  cubre")
            for m in sorted(s["motif_use"], key=lambda m: -m["covers"])[:20]:
                print(f"{m['name']:<6} {m['notes']:>6} {m['appearances']:>12} {m['transformed']:>14} {m['covers']:>6}")
    else:
        left = Counter(literal_of(extra["model"]))
    print("\nresiduo por compás (fracción de notas que ninguna regla explica)")
    for b in s["bars"]:
        print(f"c.{b['bar']:<4} {'█' * round(b['literal'] / b['notes'] * 20):<20} {b['literal']:>3}/{b['notes']}")
    if s.get("tree"):
        print("\nderivación (qué es variante de qué)\n" + s["tree"])
    if s.get("form"):
        print("\nforma\n" + "\n".join(s["form"]))
    if a.control:
        _, c, _ = compress(shuffled(piece), **{**args, "engine": extra["engine"]})
        s["control_ratio"] = c["ratio"]
        key = "bits_ratio" if extra["engine"] == "figuras" else "ratio"
        print(f"\ncontrol (mismas notas con las alturas barajadas por voz): ×{c[key]:.2f} "
              f"frente a ×{s[key]:.2f} de la obra")
    if a.json:
        dump_json(s, a.json)
    if a.residual_midi:
        notes = []
        for n in piece.canonical():
            if left[n[:4]] > 0:
                left[n[:4]] -= 1
                notes.append(n)
        ensure_dir(a.residual_midi)
        write_midi(Piece(piece.tpb, piece.voices, notes, piece.events), a.residual_midi)
        print(f"\nresiduo ({len(notes)} notas) → {a.residual_midi}")
    return 0


def cmd_variations(a):
    """Informe de apariciones: siempre con el motor «acordes», que guarda el modelo completo."""
    piece = load_piece(a)
    a.engine = "acordes"
    _, stats, extra = compress(piece, **unified_args(a))
    data = variations_a(piece, extra["model"])
    print(summary_a(stats))
    for d in sorted(data, key=lambda d: -d["notes"] * len(d["appearances"]))[:a.top]:
        print(f"\n{d['name']} ({d['kind']}, {d['notes']} notas, {len(d['appearances'])} apariciones)")
        for row in d["appearances"][:12]:
            print("  " + describe_a(d["kind"], row))
        if len(d["appearances"]) > 12:
            print(f"  … y {len(d['appearances']) - 12} más")
    if a.json:
        dump_json(dict(summary=stats, items=data), a.json)
    return 0


def cmd_audit(a):
    """Operador a operador: solo el motor «figuras»."""
    ops = [o for o in parse_ops(a) if o in ALL_OPS]
    a.ops = ",".join(ops) or "none"
    if a.tol is None:
        a.tol = 1.0
    return cmd_audit_f(a)


def cmd_verify(a):
    prog, orig = read_program(a.program), read_midi(a.midi)
    if prog.tpb != orig.tpb:
        print(f"DIFIEREN: resolución {prog.tpb} frente a {orig.tpb}")
        return 3
    ka = Counter((prog.voices[v], t, p, d) for v, t, p, d, _ in prog.notes)
    kb = Counter((orig.voices[v], t, p, d) for v, t, p, d, _ in orig.notes)
    miss, extra = kb - ka, ka - kb
    if not miss and not extra:
        same = prog.keys() == orig.keys()
        print(f"IGUALES: {len(orig.notes)} notas" + ("" if same else " (cambian velocidades)"))
        return 0
    print(f"DIFIEREN: el programa omite {sum(miss.values())} y añade {sum(extra.values())} notas")
    for label, c in (("falta", miss), ("sobra", extra)):
        for (voice, t, p, d) in sorted(c, key=lambda k: k[1])[:8]:
            print(f"  {label}: pulso {Fraction(t, orig.tpb)} {pname(p)} dur {Fraction(d, orig.tpb)} "
                  f"(pista {voice[0]}, canal {voice[1]})")
    return 3


def selftest():
    import tempfile
    print("── motor figuras ──")
    a = selftest_f()
    print("── motor acordes ──")
    b = selftest_a()
    print("── unión ──")
    T = 480
    notes = [(0, k * 4 * T + j * T, p + (k % 3), T, 90) for k in range(8) for j, p in enumerate((60, 64, 67, 72))]
    piece = Piece(T, [(0, 0)], notes)
    ok = True
    for engine in ENGINES:
        text, stats, _ = compress(piece, engine=engine)
        ok &= parse_program(text)[0].keys() == piece.keys()
        with tempfile.TemporaryDirectory() as tmp:           # el camino de render y verify
            path = os.path.join(tmp, "p.mprog")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            ok &= read_program(path).keys() == piece.keys()
    print(f"{'ok ' if ok else 'FALLO'} ida y vuelta con auto, figuras y acordes")
    good = not a and not b and ok
    print("SELFTEST TOTAL", "OK" if good else "FALLO")
    return 0 if good else 1


# ──────────────────────────────────  CLI  ──────────────────────────────────
def add_search_args(p):
    p.add_argument("midi")
    p.add_argument("--engine", choices=ENGINES, default="auto")
    p.add_argument("--min-notes", type=int, default=3)
    p.add_argument("--max-notes", type=int, default=64)
    p.add_argument("--min-transform-notes", type=int, default=5)
    p.add_argument("--ops", default=",".join(ANY_OPS))
    p.add_argument("--tol", type=float)
    p.add_argument("--grid")
    p.add_argument("--window", type=int, default=200)
    p.add_argument("--min-phrase", type=int, default=MIN_PHRASE_a)
    p.add_argument("--layers", choices=("on", "off"), default="on")
    p.add_argument("--key")
    p.add_argument("--harmony")
    p.add_argument("--max-edits", type=float, default=0.34)
    p.add_argument("--seg")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Music Program: un MIDI como programa corto y legible")
    sp = ap.add_subparsers(dest="cmd", required=True)
    subs = {}
    for name, text in (("compress", "MIDI → programa"), ("report", "qué explica y qué no"),
                       ("variations", "cómo varía cada motivo, figura y frase"),
                       ("audit", "cada operador frente a la obra barajada (motor figuras)")):
        subs[name] = sp.add_parser(name, help=text)
        add_search_args(subs[name])
    subs["compress"].add_argument("-o", "--out")
    subs["compress"].add_argument("--json")
    subs["report"].add_argument("--json")
    subs["report"].add_argument("--residual-midi")
    subs["report"].add_argument("--control", action="store_true")
    subs["variations"].add_argument("--json")
    subs["variations"].add_argument("--top", type=int, default=12)
    subs["audit"].add_argument("--shuffles", type=int, default=2)
    subs["audit"].add_argument("--truth")
    h = sp.add_parser("harmony", help="escribe los acordes estimados para corregirlos")
    h.add_argument("midi")
    h.add_argument("-o", "--out", required=True)
    h.add_argument("--key")
    g = sp.add_parser("render", help="programa → MIDI")
    g.add_argument("program")
    g.add_argument("-o", "--out", required=True)
    v = sp.add_parser("verify", help="compara programa y MIDI")
    v.add_argument("program")
    v.add_argument("midi")
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    run = dict(compress=cmd_compress, report=cmd_report, variations=cmd_variations, audit=cmd_audit,
               harmony=cmd_harmony, render=cmd_render, verify=cmd_verify, selftest=lambda _: selftest())
    try:
        return run[a.cmd](a)
    except (ProgramError, OSError, EOFError, ValueError) as e:
        print("ERROR:", str(e) or f"fichero no válido o truncado ({type(e).__name__})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
