#!/usr/bin/env python3
"""
mu_core.py — Mu Core: núcleo común mínimo para las herramientas nuevas de la suite
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
La suite reimplementa read_midi / detect_key / detección de acordes en decenas
de ficheros, y cada copia decide distinto. Este módulo NO es otra herramienta
más: es la ÚNICA implementación que usan pattern_discovery, melody_judge,
chord_lm, tonal_path, tension_model, performance_model y voice_csp.
  · Notas en PULSOS (negras), independientes del tpb del fichero.
  · Tonalidad: Krumhansl-Kessler (24 tonalidades) con distribución de
    probabilidad, no solo el ganador.
  · Acordes por plantilla ponderada por duración, para tríadas/7ª.
  · Escritura MIDI sencilla (tipo 1, una pista por lista de notas).
Solo mido + numpy. Se importa:  from mu_core import read_notes, write_notes
"""
import sys, math
import numpy as np
import mido

NOTE_NAMES = ["C","C#","D","Eb","E","F","F#","G","Ab","A","Bb","B"]
_NAME2PC = {"C":0,"C#":1,"Db":1,"D":2,"D#":3,"Eb":3,"E":4,"F":5,"F#":6,"Gb":6,"G":7,
            "G#":8,"Ab":8,"A":9,"A#":10,"Bb":10,"B":11}
KK_MAJ = np.array([6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88])
KK_MIN = np.array([6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17])
QUALITIES = {  # nombre -> intervalos
    "": (0,4,7), "m": (0,3,7), "dim": (0,3,6), "aug": (0,4,8), "7": (0,4,7,10),
    "maj7": (0,4,7,11), "m7": (0,3,7,10), "m7b5": (0,3,6,10), "sus4": (0,5,7),
}

class Note:
    __slots__ = ("on", "dur", "pitch", "vel", "track", "ch")
    def __init__(s, on, dur, pitch, vel=80, track=0, ch=0):
        s.on, s.dur, s.pitch, s.vel, s.track, s.ch = on, dur, pitch, vel, track, ch
    @property
    def off(s): return s.on + s.dur
    def __repr__(s): return f"Note({s.on:.2f},{s.dur:.2f},{s.pitch})"

def read_notes(path, drums=False):
    """-> dict(notes=[Note], tpb, ts=(n,d), bpm, bar_beats, names={track:name})"""
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat
    notes, names, ts, bpm = [], {}, (4, 4), None
    for ti, tr in enumerate(mid.tracks):
        t, open_ = 0, {}
        for m in tr:
            t += m.time
            if m.type == "track_name": names[ti] = m.name
            elif m.type == "time_signature" and t == 0: ts = (m.numerator, m.denominator)
            elif m.type == "set_tempo" and bpm is None: bpm = mido.tempo2bpm(m.tempo)
            elif m.type == "note_on" and m.velocity > 0:
                open_.setdefault((m.channel, m.note), []).append((t, m.velocity))
            elif m.type in ("note_off", "note_on"):
                k = (m.channel, m.note)
                if open_.get(k):
                    t0, v = open_[k].pop(0)
                    if m.channel == 9 and not drums: continue
                    notes.append(Note(t0 / tpb, max(1e-3, (t - t0) / tpb), m.note, v, ti, m.channel))
    notes.sort(key=lambda n: (n.on, n.pitch))
    bar_beats = ts[0] * 4.0 / ts[1]
    return dict(notes=notes, tpb=tpb, ts=ts, bpm=120.0 if bpm is None else bpm, bar_beats=bar_beats, names=names)

def write_notes(path, tracks, bpm=120.0, ts=(4, 4), tpb=480, names=None, programs=None):
    """tracks: lista de listas de Note (pulsos). Una pista MIDI por lista."""
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb)
    meta = mido.MidiTrack()
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0))
    meta.append(mido.MetaMessage("time_signature", numerator=ts[0], denominator=ts[1], time=0))
    mid.tracks.append(meta)
    for i, ns in enumerate(tracks):
        tr = mido.MidiTrack()
        if names and i < len(names): tr.append(mido.MetaMessage("track_name", name=names[i], time=0))
        ch = i % 9 if i % 9 < 9 else 0
        if programs and i < len(programs): tr.append(mido.Message("program_change", program=programs[i], channel=ch, time=0))
        ev = []
        for n in ns:
            ev.append((round(n.on * tpb), 1, n.pitch, int(max(1, min(127, n.vel)))))
            ev.append((round((n.on + n.dur) * tpb), 0, n.pitch, 0))
        ev.sort(key=lambda e: (e[0], e[1]))
        last = 0
        for t, on, p, v in ev:
            tr.append(mido.Message("note_on" if on else "note_off", note=p, velocity=v, channel=ch, time=t - last))
            last = t
        mid.tracks.append(tr)
    mid.save(path)

def rewrite_notes(src, out, notes):
    """Sustituye las notas (no percusivas) de `src` por `notes` (leídas con read_notes, n.track/n.ch)
    conservando el resto: batería, tempo/compás, CC, programas y demás eventos."""
    mid = mido.MidiFile(src); tpb = mid.ticks_per_beat
    for ti, tr in enumerate(mid.tracks):
        t, ev = 0, []                                  # (tick, orden, mensaje)
        for m in tr:
            t += m.time
            if m.type in ("note_on", "note_off") and m.channel != 9: continue
            if m.type != "end_of_track": ev.append((t, 1, m))
        end = t
        for n in notes:
            if n.track != ti: continue
            a = round(n.on * tpb); b = max(a + 1, round((n.on + n.dur) * tpb))
            ev.append((a, 2, mido.Message("note_on", note=n.pitch, velocity=int(max(1, min(127, n.vel))), channel=n.ch)))
            ev.append((b, 0, mido.Message("note_off", note=n.pitch, velocity=0, channel=n.ch)))
        ev.sort(key=lambda e: (e[0], e[1]))
        new, last = mido.MidiTrack(), 0
        for tick, _, m in ev:
            new.append(m.copy(time=tick - last)); last = tick
        new.append(mido.MetaMessage("end_of_track", time=max(0, end - last)))
        mid.tracks[ti] = new
    mid.save(out)

def skyline(notes):
    """Línea superior monofónica: en cada ataque, la nota más aguda."""
    by = {}
    for n in notes: by.setdefault(round(n.on, 4), []).append(n)
    out = [max(v, key=lambda n: n.pitch) for _, v in sorted(by.items())]
    return out

def lowline(notes):
    by = {}
    for n in notes: by.setdefault(round(n.on, 4), []).append(n)
    return [min(v, key=lambda n: n.pitch) for _, v in sorted(by.items())]

def pc_hist(notes, weight="dur"):
    h = np.zeros(12)
    for n in notes: h[n.pitch % 12] += n.dur if weight == "dur" else 1.0
    return h

def key_probs(notes):
    """-> (vector 24, softmax) índices 0-11 mayores, 12-23 menores."""
    h = pc_hist(notes)
    if h.sum() == 0: return np.ones(24) / 24
    sc = np.zeros(24)
    for k in range(12):
        sc[k] = np.corrcoef(h, np.roll(KK_MAJ, k))[0, 1]
        sc[12 + k] = np.corrcoef(h, np.roll(KK_MIN, k))[0, 1]
    sc = np.nan_to_num(sc)
    e = np.exp(sc * 8.0); return e / e.sum()

def detect_key(notes):
    """-> (tónica pc, 'major'|'minor', confianza 0-1)"""
    p = key_probs(notes); i = int(p.argmax())
    return i % 12, ("major" if i < 12 else "minor"), float(p[i])

def key_name(pc, mode): return NOTE_NAMES[pc] + ("" if mode == "major" else "m")

def parse_chord(sym):
    """'Am7', 'C/E', 'F#dim' -> (root_pc, quality, bass_pc|None)"""
    bass = None
    if "/" in sym:
        sym, b = sym.split("/"); bass = _NAME2PC[b]
    root = sym[:2] if len(sym) > 1 and sym[1] in "#b" else sym[:1]
    q = sym[len(root):]
    if q in ("min", "-"): q = "m"
    if q in ("M7", "Maj7", "maj"): q = "maj7" if q != "maj" else ""
    if q not in QUALITIES: raise ValueError(f"calidad desconocida: {sym!r}")
    return _NAME2PC[root], q, bass

def chord_pcs(root, q): return [(root + i) % 12 for i in QUALITIES[q]]
def chord_name(root, q): return NOTE_NAMES[root] + q

_TEMPL = [(r, q) for q in ("", "m", "dim", "7", "m7", "maj7") for r in range(12)]
def detect_chord(notes, bass_bonus=0.25):
    """Plantilla ponderada por duración (+ bonus si el bajo es la fundamental)."""
    h = pc_hist(notes)
    if h.sum() == 0: return None
    h = h / h.sum()
    low = min(notes, key=lambda n: n.pitch).pitch % 12
    best, bs = None, -1e9
    for r, q in _TEMPL:
        pcs = chord_pcs(r, q)
        s = sum(h[p] for p in pcs) - 0.5 * sum(h[p] for p in range(12) if p not in pcs)
        s -= 0.05 * len(pcs)
        if low == r: s += bass_bonus
        if s > bs: best, bs = (r, q), s
    return best

def bars_of(info, notes=None):
    notes = info["notes"] if notes is None else notes
    bb = info["bar_beats"]
    end = max((n.off for n in notes), default=0)
    nb = max(1, int(math.ceil(end / bb - 1e-9)))
    out = [[] for _ in range(nb)]
    for n in notes:
        b = int(n.on // bb)
        if 0 <= b < nb: out[b].append(n)
    return out

def sounding(notes, t0, t1):
    return [n for n in notes if n.on < t1 and n.off > t0]

def die(msg, rc=1):
    print("ERROR:", msg, file=sys.stderr); sys.exit(rc)
