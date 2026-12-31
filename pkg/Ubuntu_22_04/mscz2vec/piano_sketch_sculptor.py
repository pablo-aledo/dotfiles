#!/usr/bin/env python3
"""PIANO SKETCH SCULPTOR — Glue: acordes (+ melodia) -> boceto de piano.
orchestral_music_course

Encadena herramientas de la suite para producir un boceto de piano a partir
de una progresion de acordes y, opcionalmente, una melodia:

  1. (si no das --chords-midi) construye un MIDI de acordes en bloque
  2. chord_pattern_voicer.py   -> patrón del acompañamiento
  3. bass_line_composer.py     -> línea de bajo (--bass)
  4. midi_merge.py             -> une acompañamiento + bajo (+ melodia)
  5. phrase_breathing.py       -> fraseo/respiración (--breathe)

Los pasos 2-5 son las herramientas REALES de la suite; este script solo aporta
el pegamento, el parseo de cifrados y una salida limpia de piano.

Ejemplos:
  python piano_sketch_sculptor.py --chords "Dm Gm A7 Dm" --key Dm \
      --pattern arpeggio-updown --bass pedal --breathe --output boceto.mid
  python piano_sketch_sculptor.py --chords "Dm:2 Gm:2 A7:2 Dm:2" \
      --melody tema.mid --pattern alberti --bass walking --output boceto2.mid
"""
import argparse, os, re, subprocess, sys, json, shutil, tempfile
import mido
from mido import Message, MidiFile, MidiTrack, MetaMessage, bpm2tempo

NEW = os.path.dirname(os.path.abspath(__file__))
# disposición plana (herramientas junto al script) o, como reserva, el padre
ROOT = (NEW if os.path.exists(os.path.join(NEW, 'midi_merge.py'))
        else os.path.dirname(NEW))

NOTE = {'C': 0, 'C#': 1, 'Db': 1, 'D': 2, 'D#': 3, 'Eb': 3, 'E': 4, 'F': 5,
        'F#': 6, 'Gb': 6, 'G': 7, 'G#': 8, 'Ab': 8, 'A': 9, 'A#': 10, 'Bb': 10, 'B': 11}

QUALITY = {
    '': [0, 4, 7], 'maj': [0, 4, 7], 'M': [0, 4, 7],
    'm': [0, 3, 7], 'min': [0, 3, 7], '-': [0, 3, 7],
    'dim': [0, 3, 6], 'o': [0, 3, 6], 'aug': [0, 4, 8], '+': [0, 4, 8],
    '7': [0, 4, 7, 10], 'maj7': [0, 4, 7, 11], 'M7': [0, 4, 7, 11],
    'm7': [0, 3, 7, 10], 'min7': [0, 3, 7, 10], '-7': [0, 3, 7, 10],
    'dim7': [0, 3, 6, 9], 'm7b5': [0, 3, 6, 10], 'ø': [0, 3, 6, 10],
    '6': [0, 4, 7, 9], 'm6': [0, 3, 7, 9],
    'sus4': [0, 5, 7], 'sus2': [0, 2, 7],
    '9': [0, 4, 7, 10, 14], 'maj9': [0, 4, 7, 11, 14], 'm9': [0, 3, 7, 10, 14],
}


def parse_chords(text):
    """'Dm:2 Gm:2 A7:4' -> [(pitches, beats), ...]"""
    out = []
    for token in text.split():
        sym, _, dur = token.partition(':')
        dur = float(dur) if dur else 4.0
        m = re.match(r'^([A-G][#b]?)(.*)$', sym)
        if not m:
            raise ValueError(f'Cifrado no reconocido: {sym}')
        root, qual = m.group(1), m.group(2)
        iv = QUALITY.get(qual)
        if iv is None:
            # prefijo (p. ej. m7b5 antes que m7)
            for q in sorted(QUALITY, key=len, reverse=True):
                if qual.startswith(q):
                    iv = QUALITY[q]; break
        if iv is None:
            iv = QUALITY['']
        base = 48 + NOTE[root]          # raiz en octava 3
        out.append(([base + i for i in iv], dur))
    return out


def build_block_chords(chords, tempo, path):
    mid = MidiFile(ticks_per_beat=480)
    trk = MidiTrack(); mid.tracks.append(trk)
    trk.append(MetaMessage('set_tempo', tempo=bpm2tempo(tempo), time=0))
    trk.append(MetaMessage('time_signature', numerator=4, denominator=4, time=0))
    trk.append(Message('program_change', channel=0, program=0, time=0))
    evs = []
    t = 0.0
    for pitches, dur in chords:
        for p in pitches:
            on = int(round(t * 480)); off = on + max(1, int(round(dur * 0.95 * 480)))
            evs.append((on, 1, p, 64)); evs.append((off, 0, p, 64))
        t += dur
    evs.sort(key=lambda x: (x[0], x[1]))
    last = 0
    for tick, on, p, v in evs:
        trk.append(Message('note_on' if on else 'note_off', channel=0, note=p,
                           velocity=v, time=max(0, tick - last))); last = tick
    trk.append(MetaMessage('end_of_track', time=0))
    mid.save(path)
    return path


def run_step(name, cmd, cwd, outfile):
    """Ejecuta una herramienta de la suite y comprueba su salida."""
    print(f'  [{name}] {" ".join(os.path.basename(c) for c in cmd[:2])} …')
    try:
        cp = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=900)
    except subprocess.TimeoutExpired:
        print(f'    ! timeout'); return None
    if cp.returncode != 0 or not (outfile and os.path.exists(outfile)):
        tail = '\n'.join(cp.stdout.strip().splitlines()[-4:])
        print(f'    ! fallo (exit {cp.returncode}) {tail}')
        return None
    print(f'    ok -> {os.path.relpath(outfile, ROOT)}')
    return outfile


def main():
    ap = argparse.ArgumentParser(description='PIANO SKETCH SCULPTOR — acordes (+melodia) -> boceto de piano')
    ap.add_argument('--chords', default=None, help='cifrados: "Dm Gm A7 Dm" o con duracion "Dm:2 Gm:2"')
    ap.add_argument('--chords-midi', default=None, dest='chords_midi')
    ap.add_argument('--key', default='C major')
    ap.add_argument('--pattern', default='arpeggio-updown',
                    choices=['block', 'bombo-caja', 'alberti', 'arpeggio-up', 'arpeggio-down', 'arpeggio-updown'])
    ap.add_argument('--bass', default='pedal', choices=['none', 'root', 'pedal', 'walking', 'ostinato'])
    ap.add_argument('--melody', default=None)
    ap.add_argument('--breathe', action='store_true')
    ap.add_argument('--tempo', type=float, default=80.0)
    ap.add_argument('--bars', type=int, default=None)
    ap.add_argument('--output', default=None)
    ap.add_argument('--workdir', default=None)
    ap.add_argument('--keep', action='store_true', help='conserva los intermedios')
    ap.add_argument('--report', default=None)
    args = ap.parse_args()

    if not args.chords and not args.chords_midi:
        ap.error('da --chords o --chords-midi')

    work = args.workdir or tempfile.mkdtemp(prefix='sculpt_')
    os.makedirs(work, exist_ok=True)
    steps = []

    # 1) MIDI de acordes en bloque
    if args.chords_midi:
        chords_mid = os.path.abspath(args.chords_midi)
    else:
        chords = parse_chords(args.chords)
        chords_mid = os.path.join(work, 'chords_block.mid')
        build_block_chords(chords, args.tempo, chords_mid)
        print(f'  [1] acordes en bloque: {len(chords)} acordes')

    # 2) patron de acompanamiento (suite)
    acc = os.path.join(work, 'acc.mid')
    run_step('2', ['python3', os.path.join(ROOT, 'chord_pattern_voicer.py'), chords_mid,
                   '--pattern', args.pattern, '--out', acc], ROOT, acc)
    if not os.path.exists(acc):
        acc = chords_mid  # fallback: acordes en bloque

    stems = [acc]

    # 3) bajo (suite)
    if args.bass != 'none':
        bass = os.path.join(work, 'bass.mid')
        bcmd = ['python3', os.path.join(ROOT, 'bass_line_composer.py'),
                '--key', args.key.split()[0], '--style', 'pedal' if args.bass == 'root' else args.bass,
                '--tempo', str(int(args.tempo)), '--output', bass]
        if args.chords:
            bcmd += ['--chords', args.chords]
        else:
            bcmd += ['--chords-midi', chords_mid]
        if args.bars:
            bcmd += ['--bars', str(args.bars)]
        run_step('3', bcmd, ROOT, bass)
        if os.path.exists(bass):
            stems.append(bass)

    # 4) melodia opcional
    if args.melody:
        stems.append(os.path.abspath(args.melody))

    # 5) merge (suite)
    merged = os.path.join(work, 'merged.mid')
    run_step('4', ['python3', os.path.join(ROOT, 'midi_merge.py')] + stems +
             ['--output', merged], ROOT, merged)
    if not os.path.exists(merged):
        merged = acc

    # 6) respiracion (nueva herramienta)
    final = merged
    if args.breathe:
        breathed = os.path.join(work, 'breathed.mid')
        run_step('5', ['python3', os.path.join(NEW, 'phrase_breathing.py'), merged,
                       '--phrase-length', '4', '--output', breathed], NEW, breathed)
        if os.path.exists(breathed):
            final = breathed

    outpath = args.output or os.path.join(ROOT, 'boceto_piano.mid')
    shutil.copyfile(final, outpath)

    if args.bars:
        pass
    print(f'\n  PIANO SKETCH SCULPTOR')
    print(f'  Progresion : {args.chords or args.chords_midi}')
    print(f'  Patron     : {args.pattern}')
    print(f'  Bajo       : {args.bass}')
    print(f'  Respiracion: {"si" if args.breathe else "no"}')
    print(f'  Salida     : {outpath}\n')
    if args.report:
        json.dump({'chords': args.chords, 'pattern': args.pattern, 'bass': args.bass,
                   'breathe': args.breathe, 'output': outpath, 'workdir': work},
                  open(args.report, 'w'), ensure_ascii=False, indent=2)
    if not args.keep and not args.workdir:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
