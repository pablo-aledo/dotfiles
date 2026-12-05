#!/usr/bin/env python3
"""PHRASE ANSWER — 'Repeat, Change, Breathe' como herramienta.
orchestral_music_course

Toma una frase corta (p. ej. 4 compases), la copia para formar un periodo
(p. ej. 8 compases) y modifica SOLO el ultimo compas de la melodia copiada,
probando distintos finales:

  --ending unchanged    repeticion literal (control)
  --ending longer       la ultima nota se alarga hasta llenar el compas (respira)
  --ending pause        la ultima nota es corta y deja silencio (pregunta)
  --ending interrupted  corte seco muy breve (interrumpe)

Opcional: --ending-note cambia la altura de esa ultima nota (p. ej. "D5").
Opcional: --ab escribe un MIDI de comparacion con todos los finales seguidos.

Reutiliza los helpers de `seed_expander.py` (rebuild, is_melody) para no
duplicar codigo. La mano/acompanamiento NO se toca: solo la melodia del
ultimo compas.

Ejemplos:
  python new_tools/phrase_answer.py frase4.mid --ending longer --output tema8.mid
  python new_tools/phrase_answer.py frase4.mid --ab --output comparacion.mid
  python new_tools/phrase_answer.py frase4.mid --ending pause --ending-note D5
"""
import argparse, copy, json, os
from music21 import converter, stream, note, meter, tempo as m21tempo
import seed_expander as se

STYLES = ['unchanged', 'longer', 'pause', 'interrupted']


def apply_ending_style(nm, style, end_note=None):
    """Modifica SOLO la ultima nota melodica del compas."""
    mels = sorted([el for el in nm.notes if isinstance(el, note.Note) and se.is_melody(el)],
                  key=lambda e: float(e.offset))
    if not mels:
        return
    last = mels[-1]
    if end_note:
        last.pitch = note.Note(end_note).pitch
    bar_len = float(nm.quarterLength) or 4.0
    if style == 'longer':
        last.quarterLength = max(last.quarterLength, bar_len - float(last.offset))
    elif style == 'pause':
        last.quarterLength = 1.0
    elif style == 'interrupted':
        last.quarterLength = 0.5


def make_block(measures, ts, style='unchanged', end_note=None):
    out = []
    for i, m in enumerate(measures):
        nm = se.rebuild(m)
        if i == 0 and ts is not None:
            nm.insert(0, copy.deepcopy(ts))
        if i == len(measures) - 1 and style != 'unchanged':
            apply_ending_style(nm, style, end_note)
        nm.offset = None
        out.append(nm)
    return out


def part_from_blocks(measures_flat):
    """Ensambla una lista plana de compases en un Part secuencial."""
    p = stream.Part()
    for m in measures_flat:
        p.append(m)
    return p


def main():
    ap = argparse.ArgumentParser(description='PHRASE ANSWER — repetir una frase y probar el final')
    ap.add_argument('phrase')
    ap.add_argument('--ending', choices=STYLES, default='longer')
    ap.add_argument('--ending-note', default=None, dest='ending_note')
    ap.add_argument('--reps', type=int, default=2, help='numero de bloques (def: 2 = periodo)')
    ap.add_argument('--split', default='C4', help='corte melodia/acompanamiento (def: C4)')
    ap.add_argument('--hand-split', action='store_true', dest='hand_split')
    ap.add_argument('--ab', action='store_true', help='escribe tambien la comparacion de finales')
    ap.add_argument('--output', default=None)
    ap.add_argument('--report', default=None)
    args = ap.parse_args()

    se.SPLIT[0] = note.Note(args.split).pitch.midi
    sc = converter.parse(args.phrase)
    part = sc.parts[0] if sc.parts else sc
    measures = list(part.getElementsByClass(stream.Measure))
    ts = (measures[0].getElementsByClass(meter.TimeSignature) or [None])[0]
    tms = sc.recurse().getElementsByClass(m21tempo.MetronomeMark)
    tempo = tms[0].number if tms else None

    # periodo: apertura + (reps-1) repeticiones con el final elegido
    blocks = [make_block(measures, ts, 'unchanged')]
    for _ in range(max(0, args.reps - 1)):
        blocks.append(make_block(measures, ts, args.ending, args.ending_note))
    result = stream.Part()
    for b in blocks:
        for m in b:
            result.append(m)
    if tempo:
        mm = list(result.getElementsByClass(stream.Measure))
        if mm:
            mm[0].insert(0, m21tempo.MetronomeMark(number=float(tempo)))

    outpath = args.output or (args.phrase.rsplit('.', 1)[0] + f'_{args.ending}.mid')
    stream.Score([result]).write('midi', fp=outpath)

    print(f'\n  PHRASE ANSWER — {args.phrase}')
    print(f'  Frase        : {len(measures)} compases x {args.reps} = {len(measures)*args.reps}')
    print(f'  Final        : {args.ending}' + (f'  (nota {args.ending_note})' if args.ending_note else ''))
    print(f'  → {outpath}')

    if args.ab:
        ab = (make_block(measures, ts, 'unchanged')
              + make_block(measures, ts, 'unchanged')
              + make_block(measures, ts, 'longer', args.ending_note)
              + make_block(measures, ts, 'pause', args.ending_note))
        p = part_from_blocks(ab)
        if tempo:
            mm = list(p.getElementsByClass(stream.Measure))
            if mm:
                mm[0].insert(0, m21tempo.MetronomeMark(number=float(tempo)))
        abpath = outpath.rsplit('.', 1)[0] + '_AB.mid'
        stream.Score([p]).write('midi', fp=abpath)
        print(f'  Comparacion  : apertura | repeat | longer | pause')
        print(f'  → {abpath}')
    print()

    if args.report:
        json.dump({'phrase_bars': len(measures), 'reps': args.reps, 'ending': args.ending,
                   'ending_note': args.ending_note, 'output': outpath},
                  open(args.report, 'w'), ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()
