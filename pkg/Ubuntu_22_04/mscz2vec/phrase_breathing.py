#!/usr/bin/env python3
"""PHRASE BREATHING — Fraseo consciente de frases para MIDI.
orchestral_music_course

Aplica, frase por frase:
  * diminuendo de velocidad hacia el final de cada frase (matiz),
  * respiracion: la ultima nota de la frase se alarga un poco mas alla de
    la barra (legato/ring),
  * humanizacion leve de tiempo (fuera de los tiempos fuertes),
  * pedal de resonancia opcional (CC64) al inicio/fin de cada frase.

Complementa a performer.py (humaniza global, con su propio detect_phrases por
pico melodico) y expressive_injector.py (recurso por compas); aqui las frases
se delimitan por silencios/longitud sobre la linea melodica y el matiz se aplica
a TODAS las voces de cada frase.

v1.1:
  * Sin --melody-track, las frases se detectan sobre la linea superior
    (skyline), no sobre la mezcla de todas las pistas (donde casi nunca hay
    silencios y toda la obra salia como una sola frase).
  * La reconstruccion NO es destructiva: se modifica el MIDI original en su
    sitio (solo velocidad / tiempos de notas); CC, pitch bend, sysex, nombres,
    programas y demas eventos se conservan.
  * La humanizacion usa el tempo real del MIDI (--tempo solo lo fuerza).

Uso:
  python phrase_breathing.py obra.mid --output obra_breath.mid
  python phrase_breathing.py piano.mid --intensity 0.8 --legato 0.4 --pedal
  python phrase_breathing.py piano.mid --phrase-length 4 --taper 0.3

Salida: MIDI + informe por stdout (y JSON con --report).
"""
import argparse, json, math, random, sys
from collections import defaultdict
import mido
from mido import Message, MidiFile, MidiTrack, MetaMessage


def _skyline_ids(notes, tol):
    """Indices (id) de las notas de la linea superior."""
    ns = sorted(notes, key=lambda n: (n['on'], -n['pitch']))
    keep, out = set(), []
    i = 0
    while i < len(ns):
        j, grp = i, [ns[i]]
        while j + 1 < len(ns) and ns[j + 1]['on'] - ns[i]['on'] <= tol:
            j += 1
            grp.append(ns[j])
        top = max(grp, key=lambda n: n['pitch'])
        if not any(o['pitch'] > top['pitch'] and o['on'] < top['on']
                   and o['off'] > top['on'] + tol for o in out[-4:]):
            out.append(top)
            keep.add(id(top))
        i = j + 1
    return keep


def load_notes(path, melody_track=None):
    """Devuelve (mid, tpb, notes). Cada nota guarda la posicion de sus eventos
    originales (e_on/e_off) para reconstruir sin perder nada mas."""
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat
    notes = []
    for ti, trk in enumerate(mid.tracks):
        if melody_track is not None and ti != melody_track:
            continue
        t = 0
        on = {}
        for ei, msg in enumerate(trk):
            t += msg.time
            if msg.type == 'note_on' and msg.velocity > 0:
                on.setdefault((msg.channel, msg.note), []).append((t, ei))
            elif msg.type in ('note_off',) or (msg.type == 'note_on' and msg.velocity == 0):
                key = (msg.channel, msg.note)
                if on.get(key):
                    start, e_on = on[key].pop(0)
                    notes.append({'trk': ti, 'ch': msg.channel, 'pitch': msg.note,
                                  'on': start, 'off': t, 'vel': msg.velocity,
                                  'orig_vel': None, 'e_on': e_on, 'e_off': ei,
                                  'on0': start, 'off0': t})
    for n in notes:
        n['orig_vel'] = mid.tracks[n['trk']][n['e_on']].velocity
        n['vel'] = n['orig_vel']
    notes.sort(key=lambda n: (n['on'], n['pitch']))
    # linea melodica (para delimitar frases)
    if melody_track is not None:
        mel = set(id(n) for n in notes)
    else:
        mel = _skyline_ids(notes, max(1, tpb // 8))
    for n in notes:
        n['mel'] = id(n) in mel
    return mid, tpb, notes


def detect_phrases(notes, tpb, gap_beats=1.0, phrase_length_bars=None, beats_per_bar=4):
    """Agrupa notas en frases: las FRONTERAS salen de la linea melodica
    (silencios >= gap o corte cada N compases) y cada nota de cualquier voz
    se asigna a la frase cuyo intervalo temporal la contiene."""
    mel = [n for n in notes if n.get('mel', True)]
    if not mel:
        mel = notes
    boundary = phrase_length_bars * beats_per_bar * tpb if phrase_length_bars else None
    starts = [mel[0]['on']]
    last_off = mel[0]['off']
    cur_first = mel[0]['on']
    for n in mel[1:]:
        gap = n['on'] - last_off
        over_len = boundary is not None and (n['on'] // boundary) != (cur_first // boundary)
        if gap >= gap_beats * tpb or over_len:
            starts.append(n['on'])
            cur_first = n['on']
        last_off = max(last_off, n['off'])
    phrases = [[] for _ in starts]
    for n in notes:
        k = 0
        for i, st in enumerate(starts):
            if n['on'] >= st:
                k = i
            else:
                break
        phrases[k].append(n)
    return [ph for ph in phrases if ph]


def breathe(midi, tpb, notes, phrases, args):
    rnd = random.Random(args.seed)
    changed = 0
    report = []
    for pi, ph in enumerate(phrases):
        if not ph:
            continue
        start = min(n['on'] for n in ph)
        end = max(n['off'] for n in ph)
        span = max(1, end - start)
        # diminuendo suave: quadratico, la mayor parte de la frase se mantiene
        for n in ph:
            frac = (n['on'] - start) / span
            target = 1.0 - args.intensity * 0.5 * (frac ** 2)
            # realce del final de frase: un poco mas suave aun
            if frac > 1.0 - args.taper:
                target *= (1.0 - 0.15 * args.intensity)
            newvel = int(round(n['vel'] * target))
            newvel = max(1, min(127, newvel))
            if newvel != n['vel']:
                changed += 1
            n['vel'] = newvel
        # respiracion: alarga la(s) nota(s) que terminan la frase
        last_off = end
        for n in ph:
            if n['off'] >= last_off - tpb // 8:
                n['off'] = n['off'] + int(args.legato * tpb)
                # mantiene el inicio para no descolocar (solo suelta mas tarde)
        # humanizacion de tiempo (solo subdivisiones, no tiempos fuertes)
        if not args.no_timing:
            for n in ph:
                if n['on'] % tpb != 0:
                    jitter = int(rnd.uniform(-1, 1) * args.humanize_ms / 1000.0 * tpb * (args.tempo / 60.0))
                    n['on'] = max(0, n['on'] + jitter)
        report.append({'frase': pi + 1, 'compases': f"{start/(tpb*4):.2f}-{end/(tpb*4):.2f}",
                       'notas': len(ph),
                       'vel_media': round(sum(n['vel'] for n in ph) / len(ph), 1)})
    return changed, report


def rebuild(midi, notes, args, phrases=None):
    """Copia el MIDI original y solo modifica velocidad y tiempos de las notas
    tratadas; el resto de eventos (CC, pitch bend, sysex, meta...) se conserva."""
    out = MidiFile(type=midi.type, ticks_per_beat=midi.ticks_per_beat)
    by_trk = defaultdict(list)
    for n in notes:
        by_trk[n['trk']].append(n)
    for ti, trk in enumerate(midi.tracks):
        mods = {}
        for n in by_trk.get(ti, []):
            mods[n['e_on']] = ('on', n)
            mods[n['e_off']] = ('off', n)
        evs, t = [], 0
        for ei, msg in enumerate(trk):
            t += msg.time
            if ei in mods:
                kind, n = mods[ei]
                if kind == 'on':
                    evs.append((int(n['on']), 1, ei, msg.copy(velocity=n['vel'])))
                else:
                    evs.append((int(max(n['off'], n['on'] + 1)), 0, ei, msg))
            else:
                # eventos no tocados: orden estable; meta de fin al final
                evs.append((t, 2 if msg.type == 'end_of_track' else 1, ei, msg))
        evs.sort(key=lambda x: (x[0], 0 if x[1] == 0 else (2 if x[1] == 2 else 1), x[2]))
        new = MidiTrack()
        last = 0
        for tick, _, _, msg in evs:
            new.append(msg.copy(time=max(0, tick - last)))
            last = tick
        out.tracks.append(new)
    # pedal opcional: CC64 por frase
    if args.pedal and phrases:
        ptr = MidiTrack(); out.tracks.append(ptr)
        evs = []
        for ph in phrases:
            s_ = int(min(n['on'] for n in ph)); e_ = int(max(n['off'] for n in ph))
            evs.append((s_, 127)); evs.append((min(e_, s_ + 4 * midi.ticks_per_beat), 0))
        evs.sort()
        last = 0
        for tick, val in evs:
            ptr.append(Message('control_change', channel=0, control=64, value=val,
                               time=max(0, tick - last))); last = tick
        ptr.append(MetaMessage('end_of_track', time=0))
    return out


def main():
    ap = argparse.ArgumentParser(description='PHRASE BREATHING — fraseo consciente de frases')
    ap.add_argument('midi')
    ap.add_argument('--output', default=None)
    ap.add_argument('--intensity', type=float, default=0.7, help='0-1, profundidad del diminuendo')
    ap.add_argument('--taper', type=float, default=0.25, help='fraccion final de frase realzada')
    ap.add_argument('--legato', type=float, default=0.3, help='tiempos que se alarga la ultima nota')
    ap.add_argument('--humanize-ms', type=float, default=6.0, dest='humanize_ms')
    ap.add_argument('--tempo', type=float, default=None, help='fuerza el tempo (BPM) para escalar la humanizacion; por defecto el del MIDI')
    ap.add_argument('--phrase-gap', type=float, default=1.0, dest='phrase_gap', help='silencios (tiempos) que separan frases')
    ap.add_argument('--phrase-length', type=int, default=None, dest='phrase_length', help='tambien corta cada N compases')
    ap.add_argument('--melody-track', type=int, default=None, dest='melody_track')
    ap.add_argument('--no-timing', action='store_true', dest='no_timing')
    ap.add_argument('--no-legato', action='store_true', dest='no_legato')
    ap.add_argument('--pedal', action='store_true')
    ap.add_argument('--report', default=None)
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--verbose', action='store_true')
    args = ap.parse_args()
    if args.no_legato:
        args.legato = 0.0

    midi, tpb, notes = load_notes(args.midi, args.melody_track)
    if args.tempo is None:
        us = 500000
        for trk in midi.tracks:
            for msg in trk:
                if msg.type == 'set_tempo':
                    us = msg.tempo
                    break
            else:
                continue
            break
        args.tempo = 60_000_000 / us
    if not notes:
        print('No se encontraron notas.'); sys.exit(1)
    phrases = detect_phrases(notes, tpb, args.phrase_gap, args.phrase_length)
    changed, report = breathe(midi, tpb, notes, phrases, args)
    out = rebuild(midi, notes, args, phrases)
    outpath = args.output or (args.midi.rsplit('.', 1)[0] + '_breath.mid')
    out.save(outpath)

    print(f'\n  PHRASE BREATHING — {args.midi}')
    print(f'  Frases detectadas : {len(phrases)}')
    print(f'  Notas matizadas   : {changed}')
    print(f'  Legato final      : +{args.legato} tiempos')
    print(f'  Humanizacion      : {"off" if args.no_timing else str(args.humanize_ms)+" ms"}')
    print(f'  Pedal CC64        : {"si" if args.pedal else "no"}')
    for r in report:
        print(f"    frase {r['frase']}: cc.{r['compases']}  {r['notas']} notas  vel.media={r['vel_media']}")
    print(f'  → {outpath}\n')
    if args.report:
        json.dump(report, open(args.report, 'w'), ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()
