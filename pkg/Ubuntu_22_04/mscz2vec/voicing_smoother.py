#!/usr/bin/env python3
"""VOICING SMOOTHER — conduccion de voces suave para acordes en bloque.
orchestral_music_course

Dada una progresion de acordes, elige un reparto de voces que minimiza el
movimiento entre acordes (notas comunes / grado conjunto), con opcion de
mantener la fundamental en el bajo y de fijar la voz superior.

Motivacion: `voice_leader.py` es de tipo SATB (4 voces, programa 52) y con
entrada `--chords "Dm Gm A7 Dm"` puede omitir notas del acorde; para un
acompanamiento pianistico sostenido de 3 voces hace falta algo mas simple y
exacto (conserva TODAS las notas del acorde).

Ejemplos:
  python voicing_smoother.py --chords "Dm Gm A7 Dm" --output smooth.mid
  python voicing_smoother.py --chords "Dm:4 Gm:4 A7:4 Dm:4" --bass-root --voices 3
  python voicing_smoother.py --chords "Dm Gm A7 Dm" --range C3 G4 --report rep.json
"""
import argparse, itertools, json, os
import mido
from mido import Message, MidiFile, MidiTrack, MetaMessage, bpm2tempo

ROOT = os.path.dirname(os.path.abspath(__file__))
NOTE = {'C':0,'C#':1,'Db':1,'D':2,'D#':3,'Eb':3,'E':4,'F':5,'F#':6,'Gb':6,
        'G':7,'G#':8,'Ab':8,'A':9,'A#':10,'Bb':10,'B':11}
QUALITY = {
    '': [0,4,7], 'maj':[0,4,7], 'M':[0,4,7], 'm':[0,3,7], 'min':[0,3,7], '-':[0,3,7],
    'dim':[0,3,6], 'o':[0,3,6], 'aug':[0,4,8], '+':[0,4,8],
    '7':[0,4,7,10], 'maj7':[0,4,7,11], 'M7':[0,4,7,11], 'm7':[0,3,7,10],
    'min7':[0,3,7,10], '-7':[0,3,7,10], 'dim7':[0,3,6,9], 'm7b5':[0,3,6,10],
    '6':[0,4,7,9], 'm6':[0,3,7,9], 'sus4':[0,5,7], 'sus2':[0,2,7],
    '9':[0,4,7,10,14], 'maj9':[0,4,7,11,14], 'm9':[0,3,7,10,14],
}

def p(name):
    letter=name[0].upper(); acc=''; octv=''
    for ch in name[1:]:
        if ch in '#b': acc+=ch
        else: octv+=ch
    return NOTE.get(letter+acc, NOTE[letter]+(1 if acc=='#' else -1))+12*(int(octv)+1)

def parse_chords(text):
    out=[]
    for token in text.split():
        sym,_,dur = token.partition(':')
        dur = float(dur) if dur else 4.0
        import re
        m=re.match(r'^([A-G][#b]?)(.*)$', sym)
        root, qual = m.group(1), m.group(2)
        iv = QUALITY.get(qual)
        if iv is None:
            for q in sorted(QUALITY, key=len, reverse=True):
                if qual.startswith(q): iv=QUALITY[q]; break
        if iv is None: iv=QUALITY['']
        pcs=[(NOTE[root]+i) % 12 for i in iv]
        out.append({'root': NOTE[root] % 12, 'pcs': pcs, 'dur': dur, 'sym': sym})
    return out

def candidate_voicings(pcs, lo, hi, nvoices, bass_pc=None):
    pcs=list(pcs)
    while len(pcs) < nvoices:
        pcs.append(pcs[0])                      # dobla la fundamental
    opts=[[p for p in range(lo,hi+1) if p % 12 == pc] for pc in pcs]
    out=set()
    for combo in itertools.product(*opts):
        v=tuple(sorted(combo))
        if len(set(v)) < len(v):
            continue
        out.add(v)
    res=[list(v) for v in sorted(out)]
    if bass_pc is not None:
        res=[v for v in res if v[0] % 12 == bass_pc % 12]
    return res

def smooth_voicings(chords, lo, hi, nvoices, bass_root=False, top_pitch=None):
    cands=[candidate_voicings(c['pcs'], lo, hi, nvoices,
                              bass_pc=(c['root'] if bass_root else None)) for c in chords]
    n=len(cands)
    cost=[0.5*abs(v[-1]-top_pitch) if top_pitch is not None else 0 for v in cands[0]]; backs=[]
    for i in range(1,n):
        newcost=[1e18]*len(cands[i]); back=[0]*len(cands[i])
        for j,v in enumerate(cands[i]):
            for k,u in enumerate(cands[i-1]):
                base=sum(abs(a-b) for a,b in zip(u,v))
                if top_pitch is not None:
                    base += 0.5*abs(v[-1]-top_pitch)
                c=cost[k]+base
                if c < newcost[j]:
                    newcost[j]=c; back[j]=k
        backs.append(back); cost=newcost
    j=min(range(len(cost)), key=lambda x: cost[x])
    path=[j]
    for i in range(n-2,-1,-1):
        j=backs[i][j]; path.append(j)
    path.reverse()
    return [cands[i][path[i]] for i in range(n)], cost[min(range(len(cost)), key=lambda x: cost[x])]

def write(chords, voicings, path, tempo=80):
    mid=MidiFile(ticks_per_beat=480); trk=MidiTrack(); mid.tracks.append(trk)
    trk.append(MetaMessage('set_tempo', tempo=bpm2tempo(tempo), time=0))
    trk.append(MetaMessage('time_signature', numerator=4, denominator=4, time=0))
    trk.append(Message('program_change', channel=0, program=0, time=0))
    evs=[]; t=0.0
    for c,v in zip(chords,voicings):
        for pit in v:
            on=int(round(t*480)); off=on+max(1,int(round(c['dur']*0.95*480)))
            evs.append((on,1,pit,54)); evs.append((off,0,pit,54))
        t+=c['dur']
    evs.sort(key=lambda x:(x[0],x[1])); last=0
    for tick,on,pit,vel in evs:
        trk.append(Message('note_on' if on else 'note_off', channel=0, note=pit,
                           velocity=vel, time=max(0,tick-last))); last=tick
    trk.append(MetaMessage('end_of_track', time=0)); mid.save(path)

def motion(vs):
    return sum(sum(abs(a-b) for a,b in zip(u,v)) for u,v in zip(vs,vs[1:]))

def main():
    ap=argparse.ArgumentParser(description='VOICING SMOOTHER — conduccion suave para acordes en bloque')
    ap.add_argument('--chords', required=True, help='progresion: "Dm Gm A7 Dm" o con duracion "Dm:2 Gm:2"')
    ap.add_argument('--voices', type=int, default=3)
    ap.add_argument('--range', nargs=2, default=['C3','G4'], metavar=('LOW','HIGH'))
    ap.add_argument('--bass-root', action='store_true', dest='bass_root')
    ap.add_argument('--top', default=None, help='fija la voz superior cerca de esta nota (p. ej. A4)')
    ap.add_argument('--tempo', type=float, default=80)
    ap.add_argument('--output', default='smooth_voicing.mid')
    ap.add_argument('--report', default=None)
    args=ap.parse_args()
    lo,hi=p(args.range[0]),p(args.range[1])
    top=p(args.top) if args.top else None
    chords=parse_chords(args.chords)
    vs,cost=smooth_voicings(chords,lo,hi,args.voices,args.bass_root,top)
    write(chords,vs,args.output,args.tempo)
    print(f'\n  VOICING SMOOTHER — {args.chords}')
    print(f'  Voces={args.voices}  rango={args.range[0]}-{args.range[1]}  bass-root={"si" if args.bass_root else "no"}')
    for c,v in zip(chords,vs):
        print(f'    {c["sym"]:5s} -> {[hex(x) if False else x for x in v]}')
    print(f'  Movimiento total: {motion(vs)} semitonos')
    print(f'  → {args.output}\n')
    if args.report:
        json.dump({'chords':[c['sym'] for c in chords],'voicings':vs,'motion':motion(vs)},
                  open(args.report,'w'), ensure_ascii=False, indent=2)

if __name__=='__main__':
    main()
