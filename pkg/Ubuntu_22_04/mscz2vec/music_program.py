#!/usr/bin/env python3
"""
music_program.py — Music Program: reescribe un MIDI como un PROGRAMA corto y
legible que lo genera nota a nota (inducción de programas con criterio MDL)
(versión 1.1).

────────────────────────────────────────────────────────────────────────────
Fundamento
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
con --min-transform-notes o desactívalos con --ops. No hay motivos dentro de
motivos, y un motivo pertenece a una sola voz (pista + canal).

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
  report    obra.mid [--json F] [--residual-midi F] [--control]   qué explica y qué no
  selftest

Ejemplos:
  python music_program.py compress canon.mid -o canon.mprog
  python music_program.py render canon.mprog -o canon_editado.mid
  python music_program.py verify canon.mprog canon.mid
  python music_program.py report obra.mid --residual-midi singular.mid --control
  python music_program.py compress humana.mid --grid 1/4 --tol 0.75
  python music_program.py compress obra.mid --ops stretch,invert,retro   # sin grados

Códigos de salida: 0 ok · 1 error · 3 (verify) las notas difieren.
Dependencias: mido, numpy. Fichero autocontenido.

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
@params v1
[compress]
midi      file  io=in ext=mid required
--out     file  io=out ext=mprog alias=-o  # default: <obra>.mprog
--json    file  io=out ext=json  # estadísticas
--min-notes           int   default=3 min=2  # notas mínimas de un motivo
--max-notes           int   default=64 min=2 advanced
--min-transform-notes int   default=5 min=2  # mínimo para invert/retro/stretch
--ops     str   default=stretch,invert,retro,diatonic  format="stretch,invert,retro,diatonic | none"
--tol     float default=1.0 min=0.5 max=1.0  # fracción de notas exigida (resto: drop)
--grid    str   format="1/4"  # cuantiza antes (CON pérdida); en pulsos
--window  int   default=200 min=8 advanced  # vecinos explorados por SIA
[report]
midi      file  io=in ext=mid required
--json    file  io=out ext=json
--residual-midi file io=out ext=mid  # solo las notas literales
--control bool default=false  # compara con las alturas barajadas
--min-notes           int   default=3 min=2
--max-notes           int   default=64 min=2 advanced
--min-transform-notes int   default=5 min=2
--ops     str   default=stretch,invert,retro,diatonic
--tol     float default=1.0 min=0.5 max=1.0
--grid    str
--window  int   default=200 min=8 advanced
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
            anchors = np.unique(np.concatenate(found), axis=0)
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


def to_program(piece, motifs, idx, covered, source=""):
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

    free = literal_notes(piece, idx, covered)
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


def parse_program(text):
    """-> (Piece, estadísticas)"""
    tpb, voices, vmap, motifs, events = None, [], {}, {}, []
    in_degrees = set()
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


# ─────────────────────────────── alto nivel ────────────────────────────────
def compress(piece, source="", **kw):
    """-> (texto, estadísticas). Lanza ProgramError si la ida y vuelta no es exacta."""
    motifs, idx, covered = induce(piece, **kw)
    text = to_program(piece, motifs, idx, covered, source)
    back, st = parse_program(text)
    if back.keys() != piece.keys():
        miss, extra = piece.keys() - back.keys(), back.keys() - piece.keys()
        raise ProgramError(f"fallo interno de ida y vuelta: faltan {sum(miss.values())}, "
                           f"sobran {sum(extra.values())} notas")
    n = len(piece.notes)
    size = st["motif_symbols"] + st["call_symbols"] + C_NOTE * st["literal"]
    bar = bar_ticks(piece)
    total, lit = Counter(t // bar + 1 for _, t, _, _, _ in piece.notes), Counter()
    for v, t, p, d in literal_notes(piece, idx, covered):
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
    return text, stats, (idx, covered)


def summary(s):
    st = ", ".join(f"{v} {k}" for k, v in sorted(s["statements"].items())) or "ninguna"
    return (f"{s['notes']} notas en {s['voices']} voces · {s['motifs']} motivos · sentencias: {st}\n"
            f"explicado por reglas: {s['explained']:.0%} ({s['literal_notes']} notas literales)\n"
            f"tamaño: {s['symbols_program']} símbolos frente a {s['symbols_literal']} "
            f"literales → compresión ×{s['ratio']:.2f}")


def build_args(a):
    ops = () if a.ops.strip() == "none" else tuple(x.strip() for x in a.ops.split(",") if x.strip())
    bad = set(ops) - {"stretch", "invert", "retro", "diatonic"}
    if bad:
        raise ProgramError(f"--ops desconocidas: {', '.join(sorted(bad))}")
    if not 0.5 <= a.tol <= 1.0:
        raise ProgramError("--tol debe estar entre 0.5 y 1.0")
    if not 2 <= a.min_notes <= a.max_notes:
        raise ProgramError("se requiere 2 ≤ --min-notes ≤ --max-notes")
    if a.window < 1 or a.min_transform_notes < 2:
        raise ProgramError("--window ≥ 1 y --min-transform-notes ≥ 2")
    return dict(min_notes=a.min_notes, max_notes=a.max_notes, min_tnotes=a.min_transform_notes,
                ops=ops, tol=a.tol, window=a.window)


def load_piece(a):
    piece = read_midi(a.midi, a.grid)
    if not piece.notes:
        raise ProgramError("el MIDI no tiene notas")
    if a.grid:
        print(f"aviso: cuantizado a {a.grid} pulsos; la exactitud es respecto al MIDI cuantizado",
              file=sys.stderr)
    return piece


def cmd_compress(a):
    text, stats, _ = compress(load_piece(a), os.path.basename(a.midi), **build_args(a))
    out = a.out or os.path.splitext(a.midi)[0] + ".mprog"
    ensure_dir(out)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    print(summary(stats))
    print(f"ida y vuelta verificada nota a nota → {out}")
    if a.json:
        dump_json(stats, a.json)
    return 0


def shuffled(piece, seed=1):
    """Misma obra (ritmo, voces, alturas disponibles) con el orden de las alturas al azar."""
    rng = random.Random(seed)
    by_voice = defaultdict(list)
    for n in piece.notes:
        by_voice[n[0]].append(n[2])
    for pitches in by_voice.values():
        rng.shuffle(pitches)
    it = {v: iter(x) for v, x in by_voice.items()}
    notes = [(v, t, next(it[v]), d, vel) for v, t, _, d, vel in piece.notes]
    return Piece(piece.tpb, piece.voices, notes, piece.events)


def cmd_report(a):
    piece = load_piece(a)
    _, s, (idx, covered) = compress(piece, **build_args(a))
    print(summary(s))
    if s["motif_use"]:
        print("\nmotivo  notas  apariciones  transformadas  cubre")
        for m in sorted(s["motif_use"], key=lambda m: -m["covers"])[:20]:
            print(f"{m['name']:<6} {m['notes']:>6} {m['appearances']:>12} {m['transformed']:>14} {m['covers']:>6}")
    print("\nresiduo por compás (fracción de notas que ninguna regla explica)")
    for b in s["bars"]:
        frac = b["literal"] / b["notes"]
        print(f"c.{b['bar']:<4} {'█' * round(frac * 20):<20} {b['literal']:>3}/{b['notes']}")
    if a.control:
        _, c, _ = compress(shuffled(piece), **build_args(a))
        s["control_ratio"] = c["ratio"]
        print(f"\ncontrol (mismas notas con las alturas barajadas por voz): ×{c['ratio']:.2f} "
              f"frente a ×{s['ratio']:.2f} de la obra")
    if a.json:
        dump_json(s, a.json)
    if a.residual_midi:
        left = Counter(literal_notes(piece, idx, covered))
        notes = []
        for n in piece.canonical():
            if left[n[:4]] > 0:
                left[n[:4]] -= 1
                notes.append(n)
        ensure_dir(a.residual_midi)
        write_midi(Piece(piece.tpb, piece.voices, notes, piece.events), a.residual_midi)
        print(f"\nresiduo ({len(notes)} notas) → {a.residual_midi}")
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


def cmd_verify(a):
    prog, orig = read_program(a.program), read_midi(a.midi)
    if Fraction(prog.tpb) != Fraction(orig.tpb):
        print(f"DIFIEREN: resolución {prog.tpb} frente a {orig.tpb}")
        return 3
    # las velocidades no cuentan: verify compara voz, ataque, altura y duración
    ka = Counter((prog.voices[v], t, p, d) for v, t, p, d, _ in prog.notes)
    kb = Counter((orig.voices[v], t, p, d) for v, t, p, d, _ in orig.notes)
    miss, extra = kb - ka, ka - kb
    if not miss and not extra:
        same_vel = prog.keys() == orig.keys()
        print(f"IGUALES: {len(orig.notes)} notas" + ("" if same_vel else " (cambian velocidades)"))
        return 0
    print(f"DIFIEREN: el programa omite {sum(miss.values())} y añade {sum(extra.values())} notas")
    for label, c in (("falta", miss), ("sobra", extra)):
        for (voice, t, p, d) in sorted(c, key=lambda k: k[1])[:8]:
            print(f"  {label}: pulso {Fraction(t, orig.tpb)} {pname(p)} dur {Fraction(d, orig.tpb)} "
                  f"(pista {voice[0]}, canal {voice[1]})")
    return 3


def ensure_dir(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)


def dump_json(obj, path):
    ensure_dir(path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)


# ──────────────────────────────── selftest ─────────────────────────────────
def selftest():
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
        text, stats, _ = compress(piece, **kw)
        with tempfile.TemporaryDirectory() as tmp:
            m1, m2 = os.path.join(tmp, "a.mid"), os.path.join(tmp, "b.mid")
            write_midi(piece, m1)
            write_midi(parse_program(text)[0], m2)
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
    # un programa editado a mano se ejecuta
    piece, _ = parse_program("mprog 1\ntpb 480\nvoice v1 track=0 channel=0\n"
                             "motif A = 0:0:1 1:4:1\nevery A v1 @0 C4 period=2 times=3 step=2\n"
                             "note v1 @6 F#4 3/2  # final\n")
    hand = len(piece.notes) == 7 and max(n[2] for n in piece.notes) == 72 - 4
    print(f"{'ok ' if hand else 'FALLO'} programa escrito a mano")
    results.append(hand)
    print("SELFTEST", "OK" if all(results) else "FALLO")
    return 0 if all(results) else 1


# ──────────────────────────────────  CLI  ──────────────────────────────────
def add_search_args(p):
    p.add_argument("midi")
    p.add_argument("--min-notes", type=int, default=3)
    p.add_argument("--max-notes", type=int, default=64)
    p.add_argument("--min-transform-notes", type=int, default=5)
    p.add_argument("--ops", default="stretch,invert,retro,diatonic")
    p.add_argument("--tol", type=float, default=1.0)
    p.add_argument("--grid")
    p.add_argument("--window", type=int, default=200)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Music Program: un MIDI como programa corto y legible")
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("compress", help="MIDI → programa")
    add_search_args(c)
    c.add_argument("-o", "--out")
    c.add_argument("--json")
    r = sp.add_parser("report", help="qué explica y qué no")
    add_search_args(r)
    r.add_argument("--json")
    r.add_argument("--residual-midi")
    r.add_argument("--control", action="store_true")
    g = sp.add_parser("render", help="programa → MIDI")
    g.add_argument("program")
    g.add_argument("-o", "--out", required=True)
    v = sp.add_parser("verify", help="compara programa y MIDI")
    v.add_argument("program")
    v.add_argument("midi")
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    run = dict(compress=cmd_compress, report=cmd_report, render=cmd_render, verify=cmd_verify,
               selftest=lambda _: selftest())
    try:
        return run[a.cmd](a)
    except (ProgramError, OSError, EOFError, ValueError) as e:
        print("ERROR:", str(e) or f"fichero no válido o truncado ({type(e).__name__})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
