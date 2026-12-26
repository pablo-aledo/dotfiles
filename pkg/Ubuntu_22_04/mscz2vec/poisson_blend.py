#!/usr/bin/env python3
"""
poisson_blend.py — Poisson Blend: inserta un fragmento MIDI en otra obra sin
costuras, editando en el dominio del intervalo (versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Poisson image editing (Pérez, Gangnet y Blake, 2003) pega un recorte
conservando sus GRADIENTES y tomando los VALORES del borde de la imagen
destino. Traducción musical:

  píxel         → nota insertada (incógnita: su altura, y aparte su velocidad)
  gradiente     → intervalo: melódico (notas sucesivas de una voz) y armónico
                  (notas simultáneas)
  borde         → notas del destino que se conservan: la anterior y la
                  posterior al hueco, y las voces que no se sustituyen

Se minimiza, con x = alturas de las notas insertadas:

    Σ w_e (x_j − x_i − g_e)²   +   λ Σ (x_i − s_i)²

g_e es el intervalo guía (el del fragmento origen) y s_i el fragmento
simplemente transportado. λ=0 es Poisson puro; λ grande, pegado directo.

Por defecto se resuelve en GRADOS de la escala, no en semitonos: un fragmento
en La menor entra en Do mayor como grados y después se redondea, de modo que
las notas diatónicas quedan diatónicas. Las alteraciones del origen se
conservan.

  --guide import  los intervalos vienen del origen (seamless cloning)
  --guide mixed   en cada arista gana el intervalo de mayor magnitud entre
                  origen y destino original (mixed gradients): el destino
                  «se transparenta» en el fragmento

HONESTIDAD:
  · Con UNA voz, λ=0 y dos bordes, la solución es repartir el desajuste en una
    rampa. Lo interesante aparece con varias voces y ciclos en el grafo.
  · Si los dos bordes piden correcciones muy distintas, muchos intervalos
    internos cambian (en ±1 grado) para absorber la diferencia. Sube --lam
    para conservar el contorno a cambio de una costura más marcada.
  · --space chromatic puede sacar notas de la escala.
  · No se tocan ritmo ni duraciones, ni hay análisis armónico: el resultado
    encaja en intervalos y escala, no necesariamente en los acordes.
  · El redondeo a grados es nota a nota; puede alterar un intervalo en ±1.
  · Voz = (pista, canal). Un piano con las dos manos en una pista es una sola
    voz. La percusión (canal 10) no se sustituye.
  · La tonalidad es una sola por fichero (usa --src-key/--dst-key si falla).
  · La salida conserva notas, tempo inicial, compás inicial y programa de cada
    voz; no conserva pedal, pitch bend ni cambios de tempo.

DEPENDENCIAS: mido · numpy

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  paste     ORIGEN DESTINO → destino con el fragmento integrado
  ab        igual, pero escribe naive / poisson / mixed y los compara
  heal      suaviza las costuras de unos compases de un MIDI ya pegado
  inspect   voces, tonalidad y compases de un MIDI
  selftest  comprobaciones con MIDIs sintéticos

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  --from A:B       compases del origen, desde 1, ambos incluidos (def. todo)
  --at N           compás del destino donde empieza (def. tras el final)
  --voices LIST    voces del destino a sustituir, 1 = la más aguda
                   (def. tantas como tenga el origen)
  --guide          import | mixed (def. import)
  --space          diatonic | chromatic (def. diatonic)
  --lam F          fidelidad a la altura original (def. 0.02)
  --harmony F      peso de los intervalos armónicos (def. 0.5)
  --vel-lam F      fidelidad de la velocidad (def. 0.05)
  --no-velocity    deja las velocidades del origen
  --octave         auto (la que menos desajuste deja en el borde) | keep
  --src-key K      p. ej. Am, Eb, F#m (def. detectada); ídem --dst-key
  --max-leap N     (heal) salto máximo, en grados, en cada costura (def. 1)

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
@params v1
[paste]
src            file  io=in ext=mid required
dst            file  io=in ext=mid required
--from         str   typical=1:4
--at           int   min=1
--voices       str   typical=1
--guide        enum  values=import|mixed default=import
--space        enum  values=diatonic|chromatic default=diatonic
--lam          float default=0.02 min=0
--harmony      float default=0.5 min=0
--vel-lam      float default=0.05 min=0
--no-velocity  bool  default=false
--octave       enum  values=auto|keep default=auto
--src-key      str
--dst-key      str
--output       file  io=out ext=mid default=blend.mid
[ab]
src            file  io=in ext=mid required
dst            file  io=in ext=mid required
--from         str   typical=1:4
--at           int   min=1
--voices       str
--space        enum  values=diatonic|chromatic default=diatonic
--lam          float default=0.02 min=0
--harmony      float default=0.5 min=0
--vel-lam      float default=0.05 min=0
--no-velocity  bool  default=false
--octave       enum  values=auto|keep default=auto
--src-key      str
--dst-key      str
--output-dir   dir   io=out default=ab_out
[heal]
file           file  io=in ext=mid required
--bars         str   required typical=9:12
--voices       str
--space        enum  values=diatonic|chromatic default=diatonic
--lam          float default=0.02 min=0
--harmony      float default=0.5 min=0
--vel-lam      float default=0.05 min=0
--no-velocity  bool  default=false
--max-leap     int   default=1 min=0
--dst-key      str
--output       file  io=out ext=mid default=healed.mid
[inspect]
file           file  io=in ext=mid required
[selftest]
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python poisson_blend.py inspect tema.mid
  python poisson_blend.py paste motivo.mid obra.mid --from 1:4 --at 9
  python poisson_blend.py paste motivo.mid obra.mid --at 9 --voices 1 --harmony 1.5
  python poisson_blend.py ab motivo.mid obra.mid --from 5:8 --at 13
  python poisson_blend.py heal collage.mid --bars 9:12
  python poisson_blend.py selftest
"""
import argparse
import math
import os
import sys
import tempfile

import mido
import numpy as np

VERSION = "1.0"
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
SCALES = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}
KK = {"major": [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
      "minor": [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]}
EPS = 1e-6


class Note:
    def __init__(self, on, dur, pitch, vel=80, voice=(0, 0)):
        self.on, self.dur, self.pitch, self.vel, self.voice = on, dur, pitch, vel, voice

    @property
    def off(self):
        return self.on + self.dur

    def copy(self, **kw):
        d = dict(on=self.on, dur=self.dur, pitch=self.pitch, vel=self.vel, voice=self.voice)
        d.update(kw)
        return Note(**d)


# ── E/S ──────────────────────────────────────────────────────────────────────
def load(path):
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat
    notes, programs, names = [], {}, {}
    tempo, ts = None, None
    for ti, track in enumerate(mid.tracks):
        t, open_ = 0, {}
        for m in track:
            t += m.time
            if m.type == "set_tempo" and tempo is None:
                tempo = m.tempo
            elif m.type == "time_signature" and ts is None:
                ts = (m.numerator, m.denominator)
            elif m.type == "track_name":
                names[ti] = m.name
            elif m.type == "program_change":
                programs.setdefault((ti, m.channel), m.program)
            elif m.type == "note_on" and m.velocity > 0:
                open_.setdefault((m.channel, m.note), []).append((t, m.velocity))
            elif m.type in ("note_on", "note_off") and open_.get((m.channel, m.note)):
                t0, v = open_[(m.channel, m.note)].pop(0)
                notes.append(Note(t0 / tpb, max(1, t - t0) / tpb, m.note, v, (ti, m.channel)))
    if not notes:
        raise ValueError(f"{path}: no contiene notas")
    ts = ts or (4, 4)
    return dict(notes=sorted(notes, key=lambda n: (n.on, n.pitch)), tpb=tpb, ts=ts,
                tempo=tempo or 500000, bar=ts[0] * 4 / ts[1], programs=programs, names=names)


def save(path, song, notes):
    tpb = song["tpb"]
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb)
    meta = mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=song["tempo"]),
                           mido.MetaMessage("time_signature", numerator=song["ts"][0],
                                            denominator=song["ts"][1])])
    mid.tracks.append(meta)
    for voice in sorted({n.voice for n in notes}):
        track, ch = mido.MidiTrack(), voice[1]
        if voice[0] in song["names"]:
            track.append(mido.MetaMessage("track_name", name=song["names"][voice[0]]))
        if voice in song["programs"]:
            track.append(mido.Message("program_change", channel=ch, program=song["programs"][voice]))
        events = []
        for n in (n for n in notes if n.voice == voice):
            a, b = round(n.on * tpb), round(n.off * tpb)
            events.append((a, 1, n.pitch, n.vel))
            events.append((max(b, a + 1), 0, n.pitch, 0))
        last = 0
        for t, on, p, v in sorted(events):
            track.append(mido.Message("note_on" if on else "note_off", channel=ch,
                                      note=p, velocity=v, time=t - last))
            last = t
        mid.tracks.append(track)
    mid.save(path)


# ── Tonalidad y espacio de alturas ───────────────────────────────────────────
def detect_key(notes):
    h = np.zeros(12)
    for n in notes:
        if n.voice[1] != 9:
            h[n.pitch % 12] += n.dur
    if h.std() == 0:
        return 0, "major"
    return max(((t, m) for m in KK for t in range(12)),
               key=lambda k: np.corrcoef(h, np.roll(KK[k[1]], k[0]))[0, 1])


def parse_key(text, notes):
    if not text:
        return detect_key(notes)
    mode = "minor" if text.endswith("m") else "major"
    name = text[:-1] if mode == "minor" else text
    flats = {"Db": 1, "D#": 3, "Gb": 6, "G#": 8, "A#": 10}
    if name in NAMES:
        return NAMES.index(name), mode
    if name in flats:
        return flats[name], mode
    raise ValueError(f"tonalidad desconocida: {text!r}")


def key_name(k):
    return NAMES[k[0]] + ("m" if k[1] == "minor" else "")


class Space:
    """Altura MIDI ↔ (grado, alteración, sensible_de_menor)."""

    def __init__(self, key, kind):
        self.tonic, self.mode = key
        self.kind = kind

    def encode(self, pitch):
        if self.kind == "chromatic":
            return pitch, 0, False
        octave, r = divmod(pitch - self.tonic, 12)
        scale = SCALES[self.mode]
        if self.mode == "minor" and r in (9, 11):      # 6ª y 7ª elevadas
            return 7 * octave + (5 if r == 9 else 6), 0, True
        deg = max(i for i, s in enumerate(scale) if s <= r)
        return 7 * octave + deg, r - scale[deg], False

    def decode(self, step, alt=0, raised=False):
        if self.kind == "chromatic":
            return int(step)
        octave, deg = divmod(int(step), 7)
        up = 1 if raised and self.mode == "minor" and deg in (5, 6) else 0
        return self.tonic + 12 * octave + SCALES[self.mode][deg] + alt + up

    @property
    def octave(self):
        return 12 if self.kind == "chromatic" else 7


# ── Voces ────────────────────────────────────────────────────────────────────
def voices_by_register(notes):
    ids = {n.voice for n in notes if n.voice[1] != 9}
    mean = {v: np.mean([n.pitch for n in notes if n.voice == v]) for v in ids}
    return sorted(ids, key=lambda v: (-mean[v], v))


def onsets(notes):
    """[(ataque, [notas de la más aguda a la más grave])]"""
    by = {}
    for n in notes:
        by.setdefault(round(n.on, 3), []).append(n)
    return [(t, sorted(by[t], key=lambda n: -n.pitch)) for t in sorted(by)]


def sounding_top(notes, t):
    c = [n for n in notes if n.on <= t + EPS and n.off > t + EPS]
    return max(c, key=lambda n: n.pitch) if c else None


# ── Sistema de Poisson ───────────────────────────────────────────────────────
class System:
    """Mínimos cuadrados sobre un grafo: aristas entre incógnitas y con bordes."""

    def __init__(self, n):
        self.n, self.rows, self.rhs = n, [], []

    def add(self, i, j, g, w):
        """x_j − x_i = g"""
        if w > 0:
            self.rows.append(([(j, 1.0), (i, -1.0)], math.sqrt(w)))
            self.rhs.append(math.sqrt(w) * g)

    def fix(self, i, value, w):
        """x_i = value"""
        if w > 0:
            self.rows.append(([(i, 1.0)], math.sqrt(w)))
            self.rhs.append(math.sqrt(w) * value)

    def solve(self, prior, lam):
        for i, p in enumerate(prior):
            self.fix(i, p, max(lam, EPS))       # EPS: evita un sistema singular
        A = np.zeros((len(self.rows), self.n))
        for r, (terms, w) in enumerate(self.rows):
            for i, c in terms:
                A[r, i] += c * w
        return np.linalg.lstsq(A, np.array(self.rhs), rcond=None)[0]


def mix(src_g, dst_g, guide):
    if guide == "mixed" and dst_g is not None and abs(dst_g) > abs(src_g):
        return dst_g
    return src_g


def blend(frag, vmap, src_all, dst_all, kept, offset, length, src_space, dst_space, a, healing=False):
    """Resuelve alturas y velocidades del fragmento.

    frag      notas del origen, con `on` relativo al inicio del fragmento
    vmap      {voz_origen: voz_destino}
    src_all   obra origen con `on` relativo al inicio del fragmento
    dst_all   obra destino; kept = sus notas que sobreviven
    """
    n = len(frag)
    idx = {id(x): i for i, x in enumerate(frag)}
    enc = [src_space.encode(x.pitch) for x in frag]
    step = np.array([e[0] for e in enc], float)

    def sstep(x):
        return src_space.encode(x.pitch)[0]

    def dstep(x):
        return dst_space.encode(x.pitch)[0]

    inverse = {v: k for k, v in vmap.items()}
    original = {v: [x for x in dst_all if x.voice == v and offset - EPS <= x.on < offset + length - EPS]
                for v in inverse}

    def original_top(v, t):
        return sounding_top(original[v], offset + t)

    # bordes por voz: (nota insertada, nota conservada, contexto origen, lado)
    borders = []
    for sv, dv in vmap.items():
        line = onsets([x for x in frag if x.voice == sv])
        if not line:
            continue
        for side in (-1, 1):
            inner = line[0][1][0] if side < 0 else line[-1][1][0]
            if side < 0:
                ctx = [x for x in kept if x.voice == dv and x.on < offset - EPS]
                outer = max(ctx, key=lambda x: (x.on, x.pitch)) if ctx else None
                sctx = [x for x in src_all if x.voice == sv and x.on < -EPS]
                souter = max(sctx, key=lambda x: (x.on, x.pitch)) if sctx else None
            else:
                ctx = [x for x in kept if x.voice == dv and x.on >= offset + length - EPS]
                outer = min(ctx, key=lambda x: (x.on, -x.pitch)) if ctx else None
                sctx = [x for x in src_all if x.voice == sv and x.on >= length - EPS]
                souter = min(sctx, key=lambda x: (x.on, -x.pitch)) if sctx else None
            if outer is not None:
                borders.append((inner, outer, souter, side))

    # octava por voz: la que menos desajuste medio deja en sus bordes
    if a.octave == "auto" and not healing:
        for sv, dv in vmap.items():
            diffs = [dstep(outer) + (sstep(inner) - sstep(souter) if souter else 0) - sstep(inner)
                     for inner, outer, souter, _ in borders if inner.voice == sv]
            mask = np.array([x.voice == sv for x in frag])
            if not mask.any():
                continue
            if not diffs:
                ref = [dstep(x) for x in dst_all if x.voice == dv]
                diffs = [np.mean(ref) - step[mask].mean()]
            step[mask] += dst_space.octave * round(float(np.mean(diffs)) / dst_space.octave)
    s = {id(x): step[i] for i, x in enumerate(frag)}

    P, V = System(n), System(n)
    for sv, dv in vmap.items():
        line = onsets([x for x in frag if x.voice == sv])
        for (t0, c0), (t1, c1) in zip(line, line[1:]):          # melódicas
            i, j = idx[id(c0[0])], idx[id(c1[0])]
            d0, d1 = original_top(dv, t0), original_top(dv, t1)
            dg = dstep(d1) - dstep(d0) if d0 and d1 else None
            P.add(i, j, mix(s[id(c1[0])] - s[id(c0[0])], dg, a.guide), 1.0)
            V.add(i, j, c1[0].vel - c0[0].vel, 1.0)
        for _, chord in line:                                    # acorde interno
            for x in chord[1:]:
                P.add(idx[id(chord[0])], idx[id(x)], s[id(x)] - s[id(chord[0])], 2.0)
                V.add(idx[id(chord[0])], idx[id(x)], x.vel - chord[0].vel, 2.0)

    # armónicas entre voces insertadas
    vs = list(vmap)
    for k, va in enumerate(vs):
        for vb in vs[k + 1:]:
            lb = [x for x in frag if x.voice == vb]
            for t, chord in onsets([x for x in frag if x.voice == va]):
                y = sounding_top(lb, t)
                if y:
                    x = chord[0]
                    P.add(idx[id(x)], idx[id(y)], s[id(y)] - s[id(x)], a.harmony)

    # armónicas con las voces conservadas del destino (borde vertical)
    dst_order, src_order = voices_by_register(dst_all), voices_by_register(src_all)
    for kv in (v for v in dst_order if v not in inverse):
        rank = dst_order.index(kv)
        others = [v for v in src_order if v not in vmap]
        if not others:
            break
        sv_ref = min(others, key=lambda v: abs(src_order.index(v) - rank))
        kline = [x for x in kept if x.voice == kv]
        sline = [x for x in src_all if x.voice == sv_ref]
        for x in frag:
            d, r = sounding_top(kline, offset + x.on), sounding_top(sline, x.on)
            if d and r:
                t = dstep(d) + sstep(x) - sstep(r)       # intervalo vertical del origen
                t += dst_space.octave * round((s[id(x)] - t) / dst_space.octave)
                P.fix(idx[id(x)], t, a.harmony)

    # bordes horizontales (Dirichlet)
    for inner, outer, souter, side in borders:
        first = original_top(vmap[inner.voice], inner.on)
        if healing:
            raw = s[id(inner)] - dstep(outer)
            g = float(np.clip(raw, -a.max_leap, a.max_leap))
        elif souter:
            g = s[id(inner)] - (sstep(souter) + (s[id(inner)] - sstep(inner)))
        elif first:
            g = float(np.clip(dstep(first) - dstep(outer), -2, 2))
        else:
            g = 0.0
        P.fix(idx[id(inner)], dstep(outer) + g, 4.0)
        V.fix(idx[id(inner)], outer.vel, 1.0)

    x = P.solve(step, a.lam)
    vel = V.solve([f.vel for f in frag], a.vel_lam)
    out = []
    for i, f in enumerate(frag):
        p = dst_space.decode(math.floor(x[i] + 0.5), enc[i][1], enc[i][2])
        while p > 127:
            p -= 12
        while p < 0:
            p += 12
        v = f.vel if a.no_velocity else int(np.clip(round(vel[i]), 1, 127))
        out.append(f.copy(on=f.on + offset, pitch=p, vel=v, voice=vmap[f.voice]))
    return out


# ── Operaciones ──────────────────────────────────────────────────────────────
def parse_bars(text, total):
    if not text:
        return 1, total
    a, _, b = text.partition(":")
    a, b = int(a), int(b or a)
    if not 1 <= a <= b:
        raise ValueError(f"rango de compases no válido: {text}")
    return a, b


def n_bars(song):
    return max(1, math.ceil(max(n.off for n in song["notes"]) / song["bar"] - EPS))


def split_destination(notes, targets, t0, t1):
    kept = []
    for n in notes:
        if n.voice not in targets:
            kept.append(n)
        elif n.on < t0 - EPS:
            kept.append(n.copy(dur=min(n.dur, t0 - n.on)))
        elif n.on >= t1 - EPS:
            kept.append(n)
    return kept


def pick_voices(text, order, default):
    if not text:
        return order[:default]
    nums = sorted({int(x) for x in text.split(",")})
    if any(k < 1 or k > len(order) for k in nums):
        raise ValueError(f"--voices: el destino tiene {len(order)} voces")
    return [order[k - 1] for k in nums]


def prepare_paste(a):
    src, dst = load(a.src), load(a.dst)
    first, last = parse_bars(a.bars_from, n_bars(src))
    t0, length = (first - 1) * src["bar"], (last - first + 1) * src["bar"]
    at = a.at or n_bars(dst) + 1
    if at < 1:
        raise ValueError("--at empieza en 1")
    offset = (at - 1) * dst["bar"]
    rel = [n.copy(on=n.on - t0) for n in src["notes"]]
    frag = [n.copy(dur=min(n.dur, length - n.on)) for n in rel
            if -EPS <= n.on < length - EPS and n.voice[1] != 9]
    if not frag:
        raise ValueError("el fragmento elegido no tiene notas")
    sorder, dorder = voices_by_register(frag), voices_by_register(dst["notes"])
    targets = pick_voices(a.voices, dorder, min(len(sorder), len(dorder)))
    if len(sorder) != len(targets):
        print(f"  aviso: origen {len(sorder)} voces, destino {len(targets)} elegidas; "
              f"se emparejan por registro y sobran {abs(len(sorder) - len(targets))}")
    vmap = dict(zip(sorder, targets))
    frag = [n for n in frag if n.voice in vmap]
    kept = split_destination(dst["notes"], set(vmap.values()), offset, offset + length)
    if src["ts"] != dst["ts"]:
        print(f"  aviso: compases distintos {src['ts']} → {dst['ts']}; el ritmo no se adapta")
    skey, dkey = parse_key(a.src_key, src["notes"]), parse_key(a.dst_key, dst["notes"])
    print(f"  origen {key_name(skey)} c.{first}-{last} → destino {key_name(dkey)} c.{at}")
    return dict(dst=dst, frag=frag, vmap=vmap, src_all=rel, kept=kept, offset=offset,
                length=length, ss=Space(skey, a.space), ds=Space(dkey, a.space))


def run_blend(ctx, a, healing=False):
    return blend(ctx["frag"], ctx["vmap"], ctx["src_all"], ctx["dst"]["notes"], ctx["kept"],
                 ctx["offset"], ctx["length"], ctx["ss"], ctx["ds"], a, healing)


def naive(ctx, a):
    """Pegado directo: transporte entre armaduras (relativos mayores)."""
    rel = lambda sp: sp.tonic + (3 if sp.mode == "minor" else 0)    # relativo mayor
    shift = (rel(ctx["ds"]) - rel(ctx["ss"]) + 6) % 12 - 6
    return [n.copy(on=n.on + ctx["offset"], pitch=int(np.clip(n.pitch + shift, 0, 127)),
                   voice=ctx["vmap"][n.voice]) for n in ctx["frag"]]


def metrics(ctx, ins):
    """Salto medio en las costuras, % de intervalos conservados, % fuera de escala."""
    seams, same, total = [], 0, 0
    t0, t1 = ctx["offset"], ctx["offset"] + ctx["length"]
    for sv, dv in ctx["vmap"].items():
        line = [c[0] for _, c in onsets([n for n in ins if n.voice == dv])]
        src = [c[0] for _, c in onsets([n for n in ctx["frag"] if n.voice == sv])]
        if not line:
            continue
        left = [n for n in ctx["kept"] if n.voice == dv and n.on < t0 - EPS]
        right = [n for n in ctx["kept"] if n.voice == dv and n.on >= t1 - EPS]
        if left:
            seams.append(abs(line[0].pitch - max(left, key=lambda n: (n.on, n.pitch)).pitch))
        if right:
            seams.append(abs(min(right, key=lambda n: (n.on, -n.pitch)).pitch - line[-1].pitch))
        for i in range(min(len(line), len(src)) - 1):
            g0 = ctx["ss"].encode(src[i + 1].pitch)[0] - ctx["ss"].encode(src[i].pitch)[0]
            g1 = ctx["ds"].encode(line[i + 1].pitch)[0] - ctx["ds"].encode(line[i].pitch)[0]
            same += g0 == g1
            total += 1
    scale = {(ctx["ds"].tonic + s) % 12 for s in SCALES[ctx["ds"].mode]}
    if ctx["ds"].mode == "minor":
        scale |= {(ctx["ds"].tonic + 9) % 12, (ctx["ds"].tonic + 11) % 12}
    out = sum(n.pitch % 12 not in scale for n in ins)
    return (float(np.mean(seams)) if seams else 0.0,
            100.0 * same / total if total else 100.0, 100.0 * out / max(1, len(ins)))


def report(label, m):
    print(f"  {label:<10} salto en costuras {m[0]:5.1f} st · intervalos conservados "
          f"{m[1]:5.1f} % · fuera de escala {m[2]:4.1f} %")


def cmd_paste(a):
    ctx = prepare_paste(a)
    ins = run_blend(ctx, a)
    save(a.output, ctx["dst"], ctx["kept"] + ins)
    report(a.guide, metrics(ctx, ins))
    print(f"  → {a.output}")
    return 0


def cmd_ab(a):
    ctx = prepare_paste(a)
    os.makedirs(a.output_dir, exist_ok=True)
    for label in ("naive", "import", "mixed"):
        a.guide = label
        ins = naive(ctx, a) if label == "naive" else run_blend(ctx, a)
        name = "poisson" if label == "import" else label
        save(os.path.join(a.output_dir, f"{name}.mid"), ctx["dst"], ctx["kept"] + ins)
        report(name, metrics(ctx, ins))
    print(f"  → {a.output_dir}/ (naive.mid, poisson.mid, mixed.mid)")
    return 0


def cmd_heal(a):
    song = load(a.file)
    first, last = parse_bars(a.bars, n_bars(song))
    offset, length = (first - 1) * song["bar"], (last - first + 1) * song["bar"]
    inside = [n for n in song["notes"]
              if offset - EPS <= n.on < offset + length - EPS and n.voice[1] != 9]
    if not inside:
        raise ValueError("no hay notas en esos compases")
    order = voices_by_register(song["notes"])
    targets = pick_voices(a.voices, order, len(order))
    frag = [n.copy(on=n.on - offset) for n in inside if n.voice in targets]
    vmap = {v: v for v in targets}
    ids = {id(n) for n in inside if n.voice in targets}
    kept = [n for n in song["notes"] if id(n) not in ids]
    key = parse_key(a.dst_key, song["notes"])
    space = Space(key, a.space)
    a.guide, a.octave = "import", "keep"
    ctx = dict(dst=song, frag=frag, vmap=vmap, src_all=[n.copy(on=n.on - offset) for n in song["notes"]],
               kept=kept, offset=offset, length=length, ss=space, ds=space)
    print(f"  {key_name(key)} · compases {first}-{last}")
    report("antes", metrics(ctx, inside))
    ins = run_blend(ctx, a, healing=True)
    report("después", metrics(ctx, ins))
    save(a.output, song, kept + ins)
    print(f"  → {a.output}")
    return 0


def cmd_inspect(a):
    song = load(a.file)
    print(f"  {key_name(detect_key(song['notes']))} · {song['ts'][0]}/{song['ts'][1]} · "
          f"{n_bars(song)} compases · {mido.tempo2bpm(song['tempo']):.0f} bpm")
    for k, v in enumerate(voices_by_register(song["notes"]), 1):
        p = [n.pitch for n in song["notes"] if n.voice == v]
        print(f"  voz {k}: pista {v[0]} canal {v[1] + 1} · {len(p)} notas · rango {min(p)}-{max(p)}")
    return 0


# ── Selftest ─────────────────────────────────────────────────────────────────
def make_song(path, lines, key_offset=0):
    """lines: listas de alturas en negras; una voz por lista."""
    song = dict(tpb=480, ts=(4, 4), tempo=500000, programs={}, names={})
    notes = [Note(float(i), 1.0, p + key_offset, 80, (v + 1, v))
             for v, line in enumerate(lines) for i, p in enumerate(line)]
    save(path, song, notes)


def cmd_selftest(a):
    results = []

    def check(name, ok):
        results.append(ok)
        print(f"  [{'OK' if ok else 'FALLO'}] {name}")

    with tempfile.TemporaryDirectory() as d:
        p = lambda f: os.path.join(d, f)
        bar_c, bass_c = [60, 64, 67, 64], [48, 43, 48, 43]
        make_song(p("dst.mid"), [bar_c * 4, bass_c * 4])
        # origen en La mayor, una octava más arriba
        make_song(p("src.mid"), [[81, 83, 85, 86, 88, 86, 85, 83], [57, 52, 57, 52] * 2])
        base = ["paste", p("src.mid"), p("dst.mid"), "--at", "2", "--output", p("o.mid")]
        run = lambda extra: main(base + extra, quiet=True)

        check("paste termina sin error", run([]) == 0)
        out = load(p("o.mid"))
        check("conserva el número de compases", n_bars(out) == 4)
        check("resultado diatónico", all(n.pitch % 12 in (0, 2, 4, 5, 7, 9, 11) for n in out["notes"]))
        outside = [(n.on, n.pitch) for n in out["notes"] if n.on < 4 or n.on >= 12]
        orig = [(n.on, n.pitch) for n in load(p("dst.mid"))["notes"] if n.on < 4 or n.on >= 12]
        check("fuera del hueco no cambia nada", sorted(outside) == sorted(orig))
        mel = [n.pitch for n in out["notes"] if 4 <= n.on < 12 and n.voice == (1, 0)]
        check("octava ajustada al registro del destino", 55 <= np.mean(mel) <= 76)

        run(["--lam", "1000", "--harmony", "0"])
        mel = [n.pitch for n in load(p("o.mid"))["notes"] if 4 <= n.on < 12 and n.voice == (1, 0)]
        steps = [Space((0, "major"), "diatonic").encode(x)[0] for x in mel]
        check("λ grande conserva el contorno", list(np.diff(steps)) == [1, 1, 1, 1, -1, -1, -1])

        sys_ = System(3)
        sys_.add(0, 1, 0, 1)
        sys_.add(1, 2, 0, 1)
        sys_.fix(0, 0, 1e6)
        sys_.fix(2, 4, 1e6)
        check("1D con dos bordes = rampa", np.allclose(sys_.solve([0, 0, 0], 0), [0, 2, 4], atol=1e-3))

        for space in ("diatonic", "chromatic"):
            check(f"espacio {space}: ida y vuelta", all(
                Space((t, m), space).decode(*Space((t, m), space).encode(x)) == x
                for t in range(12) for m in SCALES for x in range(128)))

        check("ab escribe tres ficheros", main(["ab", p("src.mid"), p("dst.mid"), "--at", "2",
                                                 "--output-dir", p("ab")], quiet=True) == 0
              and len(os.listdir(p("ab"))) == 3)
        check("append al final", main(base[:3] + ["--output", p("a.mid")], quiet=True) == 0
              and n_bars(load(p("a.mid"))) == 6)

        make_song(p("seam.mid"), [bar_c + [p_ + 12 for p_ in bar_c] + bar_c])
        main(["heal", p("seam.mid"), "--bars", "2", "--output", p("h.mid")], quiet=True)
        jump = lambda f: abs(load(p(f))["notes"][4].pitch - load(p(f))["notes"][3].pitch)
        check("heal reduce el salto de la costura", jump("h.mid") < jump("seam.mid"))
    print(f"  {sum(results)}/{len(results)} comprobaciones superadas")
    return 0 if all(results) else 1


# ── CLI ──────────────────────────────────────────────────────────────────────
def _common(p):
    p.add_argument("--voices")
    p.add_argument("--space", choices=["diatonic", "chromatic"], default="diatonic")
    p.add_argument("--lam", type=float, default=0.02)
    p.add_argument("--harmony", type=float, default=0.5)
    p.add_argument("--vel-lam", type=float, default=0.05)
    p.add_argument("--no-velocity", action="store_true")
    p.add_argument("--dst-key")

def _pasting(p):
    p.add_argument("src")
    p.add_argument("dst")
    p.add_argument("--from", dest="bars_from")
    p.add_argument("--at", type=int)
    p.add_argument("--octave", choices=["auto", "keep"], default="auto")
    p.add_argument("--src-key")


def build_parser():
    ap = argparse.ArgumentParser(prog="poisson_blend.py",
                                 description="Inserta fragmentos MIDI sin costuras (Poisson blending).")
    sp = ap.add_subparsers(dest="cmd", required=True)

    p = sp.add_parser("paste")
    _pasting(p)
    _common(p)
    p.add_argument("--guide", choices=["import", "mixed"], default="import")
    p.add_argument("--output", default="blend.mid")
    p.set_defaults(fn=cmd_paste)
    p = sp.add_parser("ab")
    _pasting(p)
    _common(p)
    p.add_argument("--output-dir", default="ab_out")
    p.set_defaults(fn=cmd_ab, guide="import")
    p = sp.add_parser("heal")
    p.add_argument("file")
    p.add_argument("--bars", required=True)
    p.add_argument("--max-leap", type=int, default=1)
    p.add_argument("--output", default="healed.mid")
    _common(p)
    p.set_defaults(fn=cmd_heal)
    p = sp.add_parser("inspect")
    p.add_argument("file")
    p.set_defaults(fn=cmd_inspect)
    p = sp.add_parser("selftest")
    p.set_defaults(fn=cmd_selftest)
    return ap


def main(argv=None, quiet=False):
    a = build_parser().parse_args(argv)
    stdout = sys.stdout
    sink = open(os.devnull, "w") if quiet else None
    try:
        if sink:
            sys.stdout = sink
        return a.fn(a)
    except (ValueError, OSError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1
    finally:
        sys.stdout = stdout
        if sink:
            sink.close()


if __name__ == "__main__":
    sys.exit(main())
