#!/usr/bin/env python3
"""SEED EXPANDER — Convierte una semilla corta en un periodo de 8/16 compases.
orchestral_music_course

Mantiene la semilla LITERAL en la primera mitad (idea reconocible) y la repite
en la segunda aplicando UNA transformacion, como pide el ejercicio
"Give the seed a small journey".

  --change chord    cambia el acorde de soporte del compas penultimo
                    (por defecto bVI en menor / vi en mayor; --substitute)
                    y adapta las notas melodicas de ese compas a los tonos
                    del nuevo acorde.
  --change ending   cambia el final: la ultima nota melodica se resuelve al
                    grado --end-degree y el ultimo compas armoniza con la
                    tonica.
  --change rhythm   diminuye ritmicamente la melodia de los 2 ultimos compases
                    de la repeticion.
  --change both     chord + ending (por defecto).

Salidas: MIDI (1 pista) o MD/MI con --hand-split. Informe con --report.

Ejemplos:
  python seed_expander.py semilla.mid --bars 8 --change both --output tema8.mid
  python seed_expander.py semilla.mid --bars 8 --change chord --substitute IV
  python seed_expander.py semilla.mid --bars 8 --change rhythm --hand-split
"""
import argparse, copy, json
from music21 import converter, stream, note, chord, roman, meter, key as m21key, tempo as m21tempo

SPLIT = [60]  # midi de la nota de corte melodia/acompanamiento


# --------------------------------------------------------------------------
def measure_items(m):
    return [(float(el.offset), el) for el in m.recurse().notes]


def is_melody(el):
    if isinstance(el, note.Note):
        return el.pitch.midi >= SPLIT[0]
    if isinstance(el, chord.Chord):
        return max(p.midi for p in el.pitches) >= SPLIT[0]
    return False


def rebuild(m):
    """Nuevo compas con las notas como hijos directos (sin voces)."""
    nm = stream.Measure(number=m.number)
    for off, el in measure_items(m):
        nm.insert(off, copy.deepcopy(el))
    return nm


def voice_chord(pitches):
    ps = sorted(pitches, key=lambda p: p.midi)
    while ps and ps[0].midi > 59:
        ps = [p.transpose(-12) for p in ps]
    while ps and ps[0].midi < 48:
        ps = [p.transpose(12) for p in ps]
    return ps


def nearest_chord_tone(pitch, chord_pitches):
    """Tono del acorde mas cercano considerando octavas vecinas."""
    best, bestd = None, 999
    for cp in chord_pitches:
        for octv in range(-2, 3):
            cand = cp.transpose(12 * octv)
            d = abs(cand.midi - pitch.midi)
            if d < bestd:
                bestd, best = d, cand
    return best


def remove_harmony(nm):
    off0 = None
    for el in list(nm.notes):
        if not is_melody(el):
            if off0 is None:
                off0 = float(el.offset)
            nm.remove(el)
    return 0.0 if off0 is None else off0


def change_chord(nm, subst_rn, k):
    off0 = remove_harmony(nm)
    rn = roman.RomanNumeral(subst_rn, k)
    pitches = voice_chord(list(rn.pitches))
    nm.insert(off0, chord.Chord(pitches, quarterLength=nm.quarterLength or 4.0))
    for el in nm.notes:
        if isinstance(el, note.Note) and is_melody(el):
            el.pitch = nearest_chord_tone(el.pitch, pitches)


def change_ending(nm, k, end_degree):
    remove_harmony(nm)
    tri = list(roman.RomanNumeral('i' if k.mode == 'minor' else 'I', k).pitches)
    pitches = voice_chord(tri)
    nm.insert(0.0, chord.Chord(pitches, quarterLength=nm.quarterLength or 4.0))
    mels = sorted([el for el in nm.notes
                   if isinstance(el, note.Note) and is_melody(el)],
                  key=lambda e: float(e.offset))
    if mels:
        idx = {1: 0, 3: 1, 5: 2}.get(end_degree, 0)
        target = nearest_chord_tone(mels[-1].pitch, [pitches[idx % len(pitches)]])
        mels[-1].pitch = target


def diminute_melody(nm):
    mel = [el for el in nm.notes if is_melody(el)]
    half = float(nm.barDuration.quarterLength) / 2
    for el in mel:
        off = float(el.offset)
        el.quarterLength = max(0.25, round(el.quarterLength * 0.5 * 4) / 4)
        nm.setElementOffset(el, off / 2)
        nm.insert(half + off / 2, copy.deepcopy(el))   # la figura se repite


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description='SEED EXPANDER — semilla corta -> periodo 8/16 compases')
    ap.add_argument('seed')
    ap.add_argument('--bars', type=int, default=8)
    ap.add_argument('--change', choices=['none', 'chord', 'ending', 'rhythm', 'both'], default='both')
    ap.add_argument('--substitute', default=None, help='numeral romano del acorde sustituto (def: VI menor / vi mayor)')
    ap.add_argument('--end-degree', type=int, default=1, dest='end_degree')
    ap.add_argument('--split', default='C4', help='corte melodia/acompanamiento (def: C4)')
    ap.add_argument('--key', default=None, help='tonalidad forzada (p. ej. "D minor")')
    ap.add_argument('--tempo', type=float, default=None)
    ap.add_argument('--hand-split', action='store_true', dest='hand_split')
    ap.add_argument('--output', default=None)
    ap.add_argument('--report', default=None)
    args = ap.parse_args()

    SPLIT[0] = note.Note(args.split).pitch.midi

    sc = converter.parse(args.seed)
    part = sc.parts[0] if sc.parts else sc
    measures = list(part.getElementsByClass(stream.Measure))
    seed_bars = len(measures) or 4
    reps = max(1, round(args.bars / seed_bars))
    total_bars = seed_bars * reps

    k = m21key.Key(args.key) if args.key else part.analyze('key')
    subst = args.substitute or ('VI' if k.mode == 'minor' else 'vi')

    # time signature / tempo originales
    ts = None
    tss = measures[0].getElementsByClass(meter.TimeSignature)
    if tss:
        ts = tss[0]
    orig_tempo = args.tempo
    if orig_tempo is None:
        tms = sc.recurse().getElementsByClass(m21tempo.MetronomeMark)
        orig_tempo = tms[0].number if tms else None

    out = stream.Part()
    report = []
    for r in range(reps):
        for i, m in enumerate(measures):
            nm = rebuild(m)
            if i == 0 and ts is not None:
                nm.insert(0, copy.deepcopy(ts))
            if r == 0:
                pass  # semilla literal
            else:
                is_penult = (i == seed_bars - 2)
                is_last = (i == seed_bars - 1)
                if args.change in ('chord', 'both') and is_penult:
                    change_chord(nm, subst, k)
                    report.append(f'rep{r+1} c.{i+1}: acorde -> {subst} (+ melodia adaptada)')
                if args.change in ('ending', 'both') and is_last:
                    change_ending(nm, k, args.end_degree)
                    report.append(f'rep{r+1} c.{i+1}: final -> tonica (grado {args.end_degree})')
                if args.change == 'rhythm' and i >= seed_bars - 2:
                    diminute_melody(nm)
                    report.append(f'rep{r+1} c.{i+1}: ritmo -> corcheas')
            out.append(nm)

    if orig_tempo:
        first = list(out.getElementsByClass(stream.Measure))
        if first:
            first[0].insert(0, m21tempo.MetronomeMark(number=float(orig_tempo)))

    if args.hand_split:
        mel = stream.Part(); harm = stream.Part()
        if ts is not None:
            mel.insert(0, copy.deepcopy(ts)); harm.insert(0, copy.deepcopy(ts))
        if orig_tempo:
            mel.insert(0, m21tempo.MetronomeMark(number=float(orig_tempo)))
        for m in out.getElementsByClass(stream.Measure):
            base = float(m.offset)
            for el in m.notes:
                ne = copy.deepcopy(el)
                (mel if is_melody(el) else harm).insert(base + float(el.offset), ne)
        result = stream.Score([mel, harm])
    else:
        result = stream.Score([out])

    outpath = args.output or (args.seed.rsplit('.', 1)[0] + f'_{total_bars}.mid')
    result.write('midi', fp=outpath)

    print(f'\n  SEED EXPANDER — {args.seed}')
    print(f'  Semilla        : {seed_bars} compases')
    print(f'  Salida         : {total_bars} compases ({reps} repeticiones)')
    print(f'  Tonalidad      : {k}')
    print(f'  Cambio         : {args.change}' + (f'  (sustituto={subst})' if args.change in ('chord', 'both') else ''))
    for r in report:
        print('    ·', r)
    print(f'  → {outpath}\n')
    if args.report:
        json.dump({'seed_bars': seed_bars, 'out_bars': total_bars, 'key': str(k),
                   'change': args.change, 'substitute': subst, 'log': report},
                  open(args.report, 'w'), ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()
