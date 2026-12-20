#!/usr/bin/env python3
"""
roll_codec.py — Codificación de notas en piano roll SIN perder las notas repetidas.

PROBLEMA. El roll de un solo canal (compases × pasos × 128 alturas) solo dice «esta
altura suena ahora». Dos notas seguidas de la misma altura sin hueco (lo normal en
una partitura o un MIDI cuantizado) dan celdas contiguas y el decodificador, que
interpreta cada borde de subida como una nota nueva, las funde en una. Medido sobre
45 piezas reales: se pierde el 30 % de las notas (8 % con articulación humana).

DOS SOLUCIONES (este módulo contiene las dos):

 1. separate_repeats(...)   — «modo hueco». Antes de rasterizar, acorta cada nota que
    toca a la siguiente de igual altura para dejar UN paso vacío entre ambas. La forma
    del tensor no cambia (compases, pasos, 128), así que los modelos y los
    decodificadores existentes sirven tal cual; solo hay que reentrenar. Es lo que
    aplican los 8 scripts. Límite: el hueco es un detalle de alta frecuencia que un
    modelo generativo continuo puede suavizar; si en la salida las repeticiones vuelven
    a fundirse, hay que pasar al modo 2.

 2. encode_two_channel / decode_two_channel — «ataque + sostenido». Canal 0 = ataque
    (1 solo en el paso donde empieza la nota), canal 1 = sostenido. Es la
    representación sin pérdida (salvo unísonos exactos) y la que recomienda la
    literatura de transcripción de piano. Cambia las dimensiones de entrada/salida de
    los modelos (1 → 2 canales), por eso no se ha integrado en los scripts.

Autoprueba:  python roll_codec.py corpus_dir_o_midis...  (recall de notas de cada modo)
"""
import sys


def separate_repeats(notes, ticks_bar_raw, resolution, end_inclusive=False):
    """
    notes = [(start, end, pitch, vel, extra), ...] en ticks reales del MIDI.
    Devuelve una copia en la que, para cada par de notas CONSECUTIVAS de la misma
    altura cuyos pasos de roll se tocarían, la primera termina un paso antes.

    ticks_bar_raw : ticks reales por compás (el roll cuantiza con q = ticks_bar_raw/resolution)
    end_inclusive : True si el rasterizador marca también el paso del final
                    (cycle_gan_style_transfer usa tick_e + 1)

    La nota acortada conserva al menos 2 pasos: los decodificadores borran celdas
    aisladas de 1 paso. Si no cabe (notas de ≤ 2 pasos pegadas), se deja como estaba.
    """
    q = ticks_bar_raw / float(resolution)
    inc = 1 if end_inclusive else 0
    by_pitch = {}
    for i, n in enumerate(notes):
        by_pitch.setdefault(n[2], []).append(i)
    out = list(notes)
    for idx in by_pitch.values():
        idx.sort(key=lambda i: notes[i][0])
        for a, b in zip(idx, idx[1:]):
            na, nb = out[a], out[b]
            qs_a, qs_b = int(na[0] / q), int(nb[0] / q)
            qe_a = int(na[1] / q) + inc                 # fin EXCLUSIVO en pasos de roll
            if qs_b <= qs_a or qe_a < qs_b:             # unísono simultáneo / ya hay hueco
                continue
            new_qe = qs_b - 1                           # deja el paso qs_b-1 vacío
            if new_qe - qs_a < 2:
                continue
            new_end = (new_qe - inc + 0.5) * q          # +0.5q: robusto al redondeo
            out[a] = (na[0], new_end) + tuple(na[2:])
    return out


# ── Referencia: rasterizado y decodificación equivalentes a los de los scripts ──────────
def notes_to_roll(notes, ticks_bar_raw, resolution, n_bars, gap_mode=True):
    import numpy as np
    if gap_mode:
        notes = separate_repeats(notes, ticks_bar_raw, resolution)
    roll = np.zeros((n_bars, resolution, 128), dtype=np.float32)
    q = ticks_bar_raw / resolution
    for (s, e, p, *_rest) in notes:
        a, b = int(s / q), int(e / q)
        for t in range(a, min(b, n_bars * resolution)):
            roll[t // resolution, t % resolution, p] = 1.0
    return roll


def roll_to_notes(roll, ticks_bar_raw, clean_isolated=True):
    """Borde de subida = nota nueva, como los decodificadores de los scripts."""
    import numpy as np
    nb, res, _ = roll.shape
    q = ticks_bar_raw / res
    flat = (roll > 0.5).reshape(nb * res, 128).astype(np.int8)
    out = []
    for p in range(128):
        col = flat[:, p].copy()
        if clean_isolated:
            iso = (col[1:-1] == 1) & (col[:-2] == 0) & (col[2:] == 0)
            col[1:-1][iso] = 0
        d = np.diff(np.concatenate([[0], col, [0]]))
        for a, b in zip(np.where(d == 1)[0], np.where(d == -1)[0]):
            out.append((int(a * q), int(b * q), p))
    return out


def encode_two_channel(notes, ticks_bar_raw, resolution, n_bars):
    import numpy as np
    q = ticks_bar_raw / float(resolution)
    T = n_bars * resolution
    roll = np.zeros((2, T, 128), dtype=np.float32)
    for (s, e, p, *_r) in notes:
        a = int(s / q)
        if a >= T:
            continue
        b = min(max(int(e / q), a + 1), T)
        roll[0, a, p] = 1.0
        roll[1, a:b, p] = 1.0
    return roll.reshape(2, n_bars, resolution, 128)


def decode_two_channel(roll, ticks_bar_raw, on_thr=0.5, sus_thr=0.5):
    import numpy as np
    _, nb, res, _ = roll.shape
    q = ticks_bar_raw / res
    on = (roll[0].reshape(nb * res, 128) > on_thr)
    su = (roll[1].reshape(nb * res, 128) > sus_thr)
    out = []
    for p in range(128):
        for a in np.where(on[:, p])[0]:
            b = a + 1
            while b < len(su) and su[b, p] and not on[b, p]:
                b += 1
            out.append((int(a * q), int(b * q), p))
    return out


# ── Autoprueba sobre MIDIs ───────────────────────────────────────────────────────────
def _main(paths):
    import glob, os
    import numpy as np
    import mido
    from collections import Counter
    files = []
    for x in paths:
        files += sorted(glob.glob(os.path.join(x, '**', '*.mid*'), recursive=True)) if os.path.isdir(x) else [x]
    res, tot = 48, Counter()
    for f in files:
        try:
            m = mido.MidiFile(f)
        except Exception:
            continue
        tpb, notes, open_ = m.ticks_per_beat, [], {}
        for tr in m.tracks:
            t = 0
            for g in tr:
                t += g.time
                if not hasattr(g, 'channel') or g.channel == 9:
                    continue
                k = (id(tr), g.channel, getattr(g, 'note', None))
                if g.type == 'note_on' and g.velocity > 0:
                    open_.setdefault(k, []).append(t)
                elif g.type in ('note_off', 'note_on') and open_.get(k):
                    s = open_[k].pop(0)
                    if t > s:
                        notes.append((s, t, g.note, 64, 0))
        if len(notes) < 20:
            continue
        tb = tpb * 4
        nbars = int(max(n[1] for n in notes) // tb) + 2
        truth = Counter((int(n[0] / (tb / res)), n[2]) for n in notes)
        n = len(notes)
        for name, dec in (
            ('un canal (antes)', roll_to_notes(notes_to_roll(notes, tb, res, nbars, False), tb)),
            ('un canal + hueco', roll_to_notes(notes_to_roll(notes, tb, res, nbars, True), tb)),
            ('ataque + sostenido', decode_two_channel(encode_two_channel(notes, tb, res, nbars), tb)),
        ):
            D = Counter((int(a / (tb / res)), p) for a, b, p in dec)
            tot[name] += sum(min(c, D.get(k, 0)) for k, c in truth.items())
        tot['n'] += n
    print(f"{tot['n']} notas")
    for name in ('un canal (antes)', 'un canal + hueco', 'ataque + sostenido'):
        print(f"  {name:20s} recall de notas {tot[name] / tot['n']:.3f}")


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
    else:
        _main(sys.argv[1:])
