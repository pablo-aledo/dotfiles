#!/usr/bin/env python3
"""PHRASE BREATHING — Fraseo consciente de frases para MIDI.
orchestral_music_course

Aplica, frase por frase:
  * diminuendo de velocidad hacia el final de cada frase (matiz),
  * respiracion: la ultima nota de la frase se alarga un poco mas alla de
    la barra (legato/ring),
  * humanizacion leve de tiempo (fuera de los tiempos fuertes),
  * pedal de resonancia opcional (CC64) al inicio/fin de cada frase.

Es el complemento que falta entre performer.py (humaniza global) y
expressive_injector.py (recurso por compas): ninguno detecta FRASES.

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


def load_notes(path, melody_track=None):
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat
    notes = []
    for ti, trk in enumerate(mid.tracks):
        if melody_track is not None and ti != melody_track:
            continue
        t = 0
        on = {}
        for msg in trk:
            t += msg.time
            if msg.type == 'note_on' and msg.velocity > 0:
                on.setdefault((msg.channel, msg.note), []).append((t, msg.velocity))
            elif msg.type in ('note_off',) or (msg.type == 'note_on' and msg.velocity == 0):
                key = (msg.channel, msg.note)
                if on.get(key):
                    start, vel = on[key].pop(0)
                    notes.append({'trk': ti, 'ch': msg.channel, 'pitch': msg.note,
                                  'on': start, 'off': t, 'vel': vel})
    notes.sort(key=lambda n: (n['on'], n['pitch']))
    return mid, tpb, notes


def detect_phrases(notes, tpb, gap_beats=1.0, phrase_length_bars=None, beats_per_bar=4):
    """Agrupa notas en frases por silencios y/o por longitud fija."""
    phrases = []
    cur = []
    last_off = None
    boundary = None
    if phrase_length_bars:
        boundary = phrase_length_bars * beats_per_bar * tpb
    for n in notes:
        if cur and last_off is not None:
            gap = n['on'] - last_off
            over_len = boundary is not None and (n['on'] // boundary) != (cur[0]['on'] // boundary)
            if gap >= gap_beats * tpb or over_len:
                phrases.append(cur); cur = []
        cur.append(n)
        last_off = max(last_off or 0, n['off'])
    if cur:
        phrases.append(cur)
    return phrases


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
    out = MidiFile(ticks_per_beat=midi.ticks_per_beat)
    # metadatos: conserva el primer track con tempo/compas/nombre/programa
    meta = MidiTrack(); out.tracks.append(meta)
    found = []
    for trk in midi.tracks:
        t = 0
        for msg in trk:
            t += msg.time
            if msg.type in ('set_tempo', 'time_signature', 'key_signature'):
                found.append((t, msg))
    if not any(m.type == 'set_tempo' for _, m in found):
        found.insert(0, (0, MetaMessage('set_tempo', tempo=500000)))
    last = 0
    for t, msg in sorted(found, key=lambda x: x[0]):
        meta.append(msg.copy(time=t - last)); last = t
    meta.append(MetaMessage('end_of_track', time=0))

    by_trk = defaultdict(list)
    for n in notes:
        by_trk[n['trk']].append(n)
    for ti in sorted(by_trk):
        trk = MidiTrack(); out.tracks.append(trk)
        # conserva programa y nombre del track original
        for msg in midi.tracks[ti]:
            if msg.type == 'track_name':
                trk.append(msg.copy(time=0))
            elif msg.type == 'program_change':
                trk.append(msg.copy(time=0))
        evs = []
        for n in by_trk[ti]:
            evs.append((int(n['on']), 1, n['pitch'], n['vel'], n['ch']))
            evs.append((int(n['off']), 0, n['pitch'], n['vel'], n['ch']))
        evs.sort(key=lambda x: (x[0], x[1]))
        last = 0
        for tick, on, pit, vel, ch in evs:
            trk.append(Message('note_on' if on else 'note_off', channel=ch, note=pit,
                               velocity=vel, time=max(0, tick - last)))
            last = tick
        if args.pedal:
            # pedal: on al inicio del primer evento, off al final
            pass
        trk.append(MetaMessage('end_of_track', time=0))
    # pedal opcional: CC64 por frase
    if args.pedal and phrases:
        ptr = MidiTrack(); out.tracks.append(ptr)
        evs = []
        for ph in phrases:
            s = int(min(n['on'] for n in ph)); e = int(max(n['off'] for n in ph))
            evs.append((s, 127)); evs.append((min(e, s + 4 * midi.ticks_per_beat), 0))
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
    ap.add_argument('--tempo', type=float, default=80.0, help='tempo para escalar la humanizacion')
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

    midi, tpb, notes = load_notes(args.midi)
    # --melody-track limita el fraseo a esa pista; las demas se conservan intactas
    melody = [n for n in notes if args.melody_track is None or n['trk'] == args.melody_track]
    if not melody:
        print('No se encontraron notas.'); sys.exit(1)
    phrases = detect_phrases(melody, tpb, args.phrase_gap, args.phrase_length)
    before = [[n['vel'] for n in ph] for ph in phrases]
    changed, report = breathe(midi, tpb, notes, phrases, args)
    if args.verbose:
        for i, (ph, old) in enumerate(zip(phrases, before), 1):
            print(f"  frase {i}: " + ', '.join(
                f"{n['pitch']}@{n['on']} vel {v}→{n['vel']}" for n, v in zip(ph, old)))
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
