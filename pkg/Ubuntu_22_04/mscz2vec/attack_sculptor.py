#!/usr/bin/env python3
"""ATTACK SCULPTOR — esculpe la densidad de ataques del acompañamiento.
orchestral_music_course

Dos modos sobre un MIDI con acordes (sostenidos o con reataques):

  --mode thin       en los compases indicados, conserva SOLO el primer ataque
                    del acompañamiento por compás y lo sostiene hasta la barra
                    (elimina los reataques repetidos).
  --mode reattack   en los compases indicados, divide el acorde sostenido en
                    --beat (por defecto 4) para que REATAQUE con las mismas
                    alturas y velocities; el reataque termina en la barra.

En ambos casos se conservan alturas y velocities, y nada se sostiene a través
de un cambio de armonía (cada compás termina en su barra).

El acompañamiento se identifica por registro (notas por debajo de --split,
def. C4) o por pista (--track).

Ejemplos:
  python attack_sculptor.py pieza.mid --mode reattack --bars 4 --beat 4 -o out.mid
  python attack_sculptor.py pieza.mid --mode thin --bars 1-3 -o out.mid
  python attack_sculptor.py pieza.mid --mode reattack --bars 6,7 --track 1
"""
import argparse, os
import mido
from mido import Message, MidiFile, MidiTrack, MetaMessage, bpm2tempo

NOTE = {'C':0,'C#':1,'Db':1,'D':2,'D#':3,'Eb':3,'E':4,'F':5,'F#':6,'Gb':6,
        'G':7,'G#':8,'Ab':8,'A':9,'A#':10,'Bb':10,'B':11}
def pitch(name):
    letter=name[0].upper(); acc=''; octv=''
    for ch in name[1:]:
        if ch in '#b': acc+=ch
        else: octv+=ch
    return NOTE.get(letter+acc, NOTE[letter]+(1 if acc=='#' else -1))+12*(int(octv)+1)

def parse_bars(spec, total_bars):
    if spec is None or spec == 'all':
        return set(range(1, total_bars + 1))
    out=set()
    for part in spec.split(','):
        if '-' in part:
            a,b = part.split('-'); out.update(range(int(a), int(b)+1))
        else:
            out.add(int(part))
    return out

def read_notes(path):
    mid = mido.MidiFile(path); tpb = mid.ticks_per_beat
    notes=[]
    for ti,trk in enumerate(mid.tracks):
        t=0; on={}
        for msg in trk:
            t += msg.time
            if msg.type=='note_on' and msg.velocity>0:
                on.setdefault((msg.channel,msg.note),[]).append((t,msg.velocity))
            elif msg.type=='note_off' or (msg.type=='note_on' and msg.velocity==0):
                key=(msg.channel,msg.note)
                if on.get(key):
                    s,v = on[key].pop(0)
                    notes.append({'trk':ti,'ch':msg.channel,'pitch':msg.note,
                                  'on':s,'off':t,'vel':v})
    return mid, tpb, notes

def write(path, mid, tpb, notes, tempo=80):
    out=MidiFile(ticks_per_beat=tpb)
    meta=MidiTrack(); out.tracks.append(meta)
    found=[]
    for trk in mid.tracks:
        t=0
        for msg in trk:
            t+=msg.time
            if msg.type in ('set_tempo','time_signature','key_signature'):
                found.append((t,msg))
    if not any(m.type=='set_tempo' for _,m in found):
        found.insert(0,(0,MetaMessage('set_tempo', tempo=bpm2tempo(tempo))))
    last=0
    for t,msg in sorted(found, key=lambda x:x[0]):
        meta.append(msg.copy(time=t-last)); last=t
    meta.append(MetaMessage('end_of_track', time=0))
    by_trk={}
    for n in notes: by_trk.setdefault(n['trk'],[]).append(n)
    for ti in sorted(by_trk):
        trk=MidiTrack(); out.tracks.append(trk)
        for msg in mid.tracks[ti]:
            if msg.type=='program_change': trk.append(msg.copy(time=0))
            if msg.type=='track_name': trk.append(msg.copy(time=0))
        evs=[]
        for n in by_trk[ti]:
            evs.append((int(n['on']),1,n['pitch'],n['vel'],n['ch']))
            evs.append((int(n['off']),0,n['pitch'],0,n['ch']))
        evs.sort(key=lambda x:(x[0],x[1]))
        last=0
        for tick,on,pit,vel,ch in evs:
            trk.append(Message('note_on' if on else 'note_off', channel=ch, note=pit,
                               velocity=vel, time=max(0,tick-last))); last=tick
        trk.append(MetaMessage('end_of_track', time=0))
    out.save(path)

def main():
    ap=argparse.ArgumentParser(description='ATTACK SCULPTOR — densidad de ataques del acompañamiento')
    ap.add_argument('midi')
    ap.add_argument('--mode', choices=['thin','reattack'], required=True)
    ap.add_argument('--bars', default='all', help='"4", "1-3", "6,7" o "all"')
    ap.add_argument('--beat', type=int, default=4, help='tiempo del reataque (def: 4)')
    ap.add_argument('--split', default='C4', help='notas de acompañamiento por debajo de (def: C4)')
    ap.add_argument('--track', type=int, default=None, help='pista del acompañamiento (opcional)')
    ap.add_argument('--beats-per-bar', type=int, default=4)
    ap.add_argument('--tempo', type=float, default=80)
    ap.add_argument('--output', '-o', default=None)
    ap.add_argument('--report', default=None, help='guardar un resumen en JSON')
    args=ap.parse_args()

    mid, tpb, notes = read_notes(args.midi)
    bar_ticks = args.beats_per_bar * tpb
    total_bars = (max(n['off'] for n in notes) + bar_ticks - 1) // bar_ticks
    bars = parse_bars(args.bars, total_bars)
    split = pitch(args.split)

    def is_acc(n):
        if args.track is not None:
            return n['trk'] == args.track
        return n['pitch'] < split

    changed = 0
    def split_bars(n):
        # trocea en las barras de los compases seleccionados
        if not is_acc(n):
            return [n]
        cuts = [n['on']]
        for b in range(n['on'] // bar_ticks + 1, (n['off'] - 1) // bar_ticks + 1):
            if b + 1 in bars or b in bars:
                cuts.append(b * bar_ticks)
        cuts.append(n['off'])
        if len(cuts) == 2:
            return [n]
        return [dict(n, on=a, off=z) for a, z in zip(cuts, cuts[1:])]

    new_notes=[]
    for n in [s for m in notes for s in split_bars(m)]:
        if not is_acc(n):
            new_notes.append(n); continue
        bar = n['on'] // bar_ticks + 1
        bar_start = (bar-1)*bar_ticks; bar_end = bar*bar_ticks
        if bar not in bars:
            new_notes.append(n); continue
        if args.mode == 'thin':
            if n['on'] == bar_start:                 # primer ataque: sostiene a la barra
                if n['off'] != bar_end: changed += 1
                n['off'] = bar_end
                new_notes.append(n)
            else:
                changed += 1                          # reataque: se elimina
        else:  # reattack
            if n['on'] == bar_start:
                n['off'] = min(n['off'], bar_start + (args.beat-1)*tpb)   # acorta
                new_notes.append(n)
                copy = dict(n); copy['on'] = bar_start + (args.beat-1)*tpb
                copy['off'] = bar_end
                new_notes.append(copy); changed += 1
            else:
                new_notes.append(n)

    outpath = args.output or (args.midi.rsplit('.',1)[0] + f'_{args.mode}.mid')
    write(outpath, mid, tpb, new_notes, args.tempo)
    print(f'\n  ATTACK SCULPTOR — {args.midi}')
    print(f'  Modo       : {args.mode}' + (f' (tiempo {args.beat})' if args.mode=='reattack' else ''))
    print(f'  Compases   : {sorted(bars)}')
    print(f'  Acompañam. : ' + (f'pista {args.track}' if args.track is not None else f'< {args.split}'))
    print(f'  Notas cambiadas: {changed}')
    print(f'  → {outpath}\n')
    if args.report:
        import json
        with open(args.report, 'w', encoding='utf-8') as fh:
            json.dump({'input': args.midi, 'output': outpath, 'mode': args.mode,
                       'bars': sorted(bars), 'notes_changed': changed},
                      fh, ensure_ascii=False, indent=2)

if __name__=='__main__':
    main()
