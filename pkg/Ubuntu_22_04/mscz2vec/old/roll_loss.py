#!/usr/bin/env python3
"""
roll_loss.py — Cuánta información pierde el piano roll de un solo canal (el de
flow_composer, diffusion_composer, cyclegan_composer, latent_*) frente a una
representación ataque+sostenido, sobre TUS MIDIs. No entrena nada: mide la pérdida
pura de codificar → decodificar.

Uso:
    python roll_loss.py DIR_O_FICHEROS... [--steps-per-beat 12] [--max 2000]
                        [--gap-ms 0] [--csv salida.csv]

  --steps-per-beat   12 = 48 pasos por compás 4/4 (la resolución por defecto de flow_composer)
  --gap-ms           simula articulación (acorta cada nota hasta N ms al azar); 0 = MIDI tal cual
  Percusión (canal 10) excluida. Métrica: recall de (paso de ataque, altura).
"""
import argparse, csv, glob, os, random, sys
from collections import Counter
import numpy as np
import mido


def read_notes(path):
    """→ lista (inicio_en_negras, fin_en_negras, altura) emparejando on/off por canal+altura."""
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat
    notes, open_ = [], {}
    for tr in mid.tracks:
        t = 0
        for m in tr:
            t += m.time
            if not hasattr(m, 'channel') or m.channel == 9:
                continue
            key = (id(tr), m.channel, getattr(m, 'note', None))
            if m.type == 'note_on' and m.velocity > 0:
                open_.setdefault(key, []).append(t)
            elif m.type in ('note_off', 'note_on'):
                if open_.get(key):
                    s = open_[key].pop(0)
                    if t > s:
                        notes.append((s / tpb, t / tpb, m.note))
    return notes


def analyse(notes, spb, rng=None, gap_beats=0.0):
    if gap_beats > 0:
        notes = [(s, max(s + 0.02, e - rng.uniform(0, gap_beats)), p) for s, e, p in notes]
    q = lambda x: int(x * spb)
    T = max(q(e) for s, e, p in notes) + 2
    old = np.zeros((T, 128), bool)
    for s, e, p in notes:
        old[q(s):q(e), p] = True
    truth = Counter((q(s), p) for s, e, p in notes)
    n = len(notes)
    # decodificación del roll de un canal: cada borde de subida = nota
    dec = Counter()
    for p in np.where(old.any(0))[0]:
        d = np.diff(np.concatenate([[0], old[:, p].astype(int)]))
        for a in np.where(d == 1)[0]:
            dec[(a, p)] += 1
    hit_old = sum(min(c, dec.get(k, 0)) for k, c in truth.items())
    # ataque + sostenido (misma rejilla): solo se pierden ataques coincidentes en paso y altura
    hit_new = len(truth)          # ataques distintos (paso, altura): los unísonos coinciden
    merged = sum(1 for s, e, p in notes if q(s) > 0 and old[q(s) - 1, p] and q(e) > q(s))
    short = sum(1 for s, e, p in notes if q(e) <= q(s))
    return n, hit_old, hit_new, merged, short


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('inputs', nargs='+')
    ap.add_argument('--steps-per-beat', type=int, default=12)
    ap.add_argument('--max', type=int, default=2000)
    ap.add_argument('--gap-ms', type=float, default=0.0)
    ap.add_argument('--csv')
    a = ap.parse_args()
    files = []
    for x in a.inputs:
        files += sorted(glob.glob(os.path.join(x, '**', '*.mid*'), recursive=True)) if os.path.isdir(x) else [x]
    random.Random(1).shuffle(files)
    files = files[:a.max]
    rng = random.Random(0)
    gap_beats = a.gap_ms / 1000 * 2.0          # a 120 bpm: 1 s = 2 negras
    rows, N = [], Counter()
    for f in files:
        try:
            notes = read_notes(f)
            if len(notes) < 20:
                continue
            n, ho, hn, mg, sh = analyse(notes, a.steps_per_beat, rng, gap_beats)
        except Exception as e:
            print('  [omitido]', os.path.basename(f), e, file=sys.stderr); continue
        rows.append((f, n, ho / n, hn / n, mg / n, sh / n))
        N.update(n=n, old=ho, new=hn, merged=mg, short=sh)
    if not rows:
        sys.exit('Sin MIDIs válidos.')
    print(f"\n{len(rows)} ficheros · {N['n']} notas · {a.steps_per_beat} pasos/negra · hueco {a.gap_ms:.0f} ms")
    print(f"  roll de un canal : recall de notas {N['old']/N['n']:.3f}   (pierde {100*(1-N['old']/N['n']):.1f} %)")
    print(f"  ataque+sostenido : recall de notas {N['new']/N['n']:.3f}   (pierde {100*(1-N['new']/N['n']):.1f} %, unísonos)")
    print(f"  notas fusionadas con la anterior: {100*N['merged']/N['n']:.1f} % · desaparecen por cortas: {100*N['short']/N['n']:.1f} %")
    worst = sorted(rows, key=lambda r: r[2])[:5]
    print('  peores ficheros:'); [print(f"    {r[2]:.2f}  {os.path.basename(r[0])}") for r in worst]
    if a.csv:
        with open(a.csv, 'w', newline='') as fh:
            w = csv.writer(fh); w.writerow(['fichero', 'notas', 'recall_actual', 'recall_ataque_sost', 'frac_fusionadas', 'frac_cortas']); w.writerows(rows)


if __name__ == '__main__':
    main()
