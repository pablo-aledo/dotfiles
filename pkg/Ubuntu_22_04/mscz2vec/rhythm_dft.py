#!/usr/bin/env python3
"""
rhythm_dft.py — Rhythm DFT: Fourier sobre los ataques de cada compás y
variaciones que conservan el espectro (versión 0.1).

Fundamento
  El compás es un vector binario de N = pulsos × --sub casillas. |F_k| mide la
  regularidad de periodo N/k. Girar o reflejar el patrón conserva todas las
  magnitudes (cambia la fase: dónde cae el acento). En ocasiones existen además
  patrones homométricos no equivalentes. Los ritmos euclídeos E(k,N) concentran
  la máxima energía posible en F_k.

Subcomandos
  analyze obra.mid [--sub 4] [--drums]          magnitudes y distancia a E(k,N)
  vary    obra.mid -o out.mid [--mode rotate|reflect|nearest] [--shift 1] [--keep-first]
          «nearest»: el patrón distinto (no equivalente) de espectro más parecido
  euclid  K N                                   imprime E(K,N) y su espectro
  selftest

Limitaciones: cuantiza a la rejilla (--sub por pulso); vary mueve ataques (los
acordes van juntos) y ajusta duraciones para no solapar el siguiente ataque.
Para N grandes «nearest» prueba una muestra aleatoria, no todos los patrones.
"""
import argparse, itertools, math, sys
import numpy as np
from mu_core import read_notes, write_notes, bars_of, Note, die

def euclid(k, n):
    return [1 if (i * k) % n < k else 0 for i in range(n)]

def spectrum(v):
    v = np.asarray(v, float)
    return np.abs(np.fft.rfft(v))[1:] / max(1, v.sum())

def dihedral(v):
    v = list(v); n = len(v)
    return {tuple(s[i:] + s[:i]) for s in (v, v[::-1]) for i in range(n)}

def nearest(v, samples=20000, seed=0):
    n, k = len(v), int(sum(v))
    if k in (0, n): return list(v)
    target, skip = spectrum(v), dihedral(v)
    if math.comb(n, k) <= samples: cands = itertools.combinations(range(n), k)
    else:
        rng = np.random.default_rng(seed)
        cands = (rng.choice(n, k, replace=False) for _ in range(samples))
    best, bd = list(v), 1e9
    for c in cands:
        w = [0] * n
        for i in c: w[i] = 1
        if tuple(w) in skip: continue
        d = float(np.sum((spectrum(w) - target) ** 2))
        if d < bd: best, bd = w, d
    return best

def pattern(bar, b, bb, sub):
    n = int(round(bb * sub)); v = [0] * n; idx = {}
    for note in bar:
        i = min(n - 1, int(round((note.on - b * bb) * sub)))
        v[i] = 1; idx.setdefault(i, []).append(note)
    return v, idx

def vary(info, mode, shift, sub, keep_first):
    bb, out = info["bar_beats"], []
    for b, bar in enumerate(bars_of(info)):
        v, idx = pattern(bar, b, bb, sub); n = len(v)
        if not idx or (keep_first and b == 0): out += bar; continue
        if mode == "rotate": w = v[-shift % n:] + v[:-shift % n]
        elif mode == "reflect": w = [v[(-i) % n] for i in range(n)]
        else: w = nearest(v)
        new = [i for i, x in enumerate(w) if x]
        if mode == "rotate": order = sorted(idx, key=lambda i: (i + shift) % n)
        else: order = sorted(idx)
        for j, (old, pos) in enumerate(zip(order, new)):
            limit = ((new[j + 1] if j + 1 < len(new) else n) - pos) / sub
            for m in idx[old]:
                out.append(Note(b * bb + pos / sub, min(m.dur, limit), m.pitch, m.vel, m.track, m.ch))
    return out

def cmd_analyze(a):
    info = read_notes(a.midi, drums=a.drums); bb = info["bar_beats"]
    for b, bar in enumerate(bars_of(info)):
        v, _ = pattern(bar, b, bb, a.sub); k, n = sum(v), len(v)
        if not k: print(f"{b:>3} (silencio)"); continue
        d = np.linalg.norm(spectrum(v) - spectrum(euclid(k, n)))
        s = spectrum(v); top = int(s.argmax()) + 1
        print(f"{b:>3} {''.join('x' if x else '.' for x in v)}  dominante F{top}={s[top-1]:.2f}  dist. E({k},{n})={d:.2f}")

def cmd_vary(a):
    info = read_notes(a.midi, drums=a.drums)
    out = vary(info, a.mode, a.shift, a.sub, a.keep_first)
    tr = sorted({(n.track, n.ch) for n in out})
    if a.drums and any(c == 9 for _, c in tr):
        from mu_core import rewrite_notes
        rewrite_drums(a.midi, a.output, out)
    else:
        write_notes(a.output, [[n for n in out if (n.track, n.ch) == t] for t in tr], info["bpm"], info["ts"])
    print("→", a.output)

def rewrite_drums(src, dst, notes):
    """Escribe conservando pistas y canales (incluido el 10)."""
    import mido
    mid = mido.MidiFile(src); tpb = mid.ticks_per_beat
    for ti, tr in enumerate(mid.tracks):
        t, ev = 0, []
        for m in tr:
            t += m.time
            if m.type not in ("note_on", "note_off", "end_of_track"): ev.append((t, 1, m))
        for n in notes:
            if n.track != ti: continue
            s = round(n.on * tpb); e = max(s + 1, round(n.off * tpb))
            ev += [(s, 2, mido.Message("note_on", note=n.pitch, velocity=n.vel, channel=n.ch)),
                   (e, 0, mido.Message("note_off", note=n.pitch, channel=n.ch))]
        last, new = 0, mido.MidiTrack()
        for tick, _, m in sorted(ev, key=lambda x: (x[0], x[1])):
            new.append(m.copy(time=tick - last)); last = tick
        mid.tracks[ti] = new
    mid.save(dst)

def cmd_euclid(a):
    if not 0 <= a.k <= a.n or a.n < 2: die("se requiere 0 ≤ K ≤ N y N ≥ 2")
    v = euclid(a.k, a.n); print("".join("x" if x else "." for x in v)); print(np.round(spectrum(v), 3))

def selftest(a=None):
    v = [1, 0, 0, 1, 0, 0, 1, 0]
    ok = [np.allclose(spectrum(v), spectrum(v[3:] + v[:3])),
          sum(euclid(5, 16)) == 5,
          tuple(nearest(v)) not in dihedral(v)]
    info = dict(notes=[Note(0, 1, 60), Note(1, 1, 62), Note(1.5, .5, 64)], bar_beats=4.0)
    out = vary(info, "rotate", 2, 4, False)
    ok.append(sorted(n.on for n in out) == [0.5, 1.5, 2.0])
    print("SELFTEST", "OK" if all(ok) else f"FALLO {ok}"); return 0 if all(ok) else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Fourier rítmico")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name, f in (("analyze", cmd_analyze), ("vary", cmd_vary)):
        p = sp.add_parser(name); p.set_defaults(f=f); p.add_argument("midi")
        p.add_argument("--sub", type=int, default=4); p.add_argument("--drums", action="store_true")
        if name == "vary":
            p.add_argument("-o", "--output", required=True); p.add_argument("--mode", choices=["rotate", "reflect", "nearest"], default="rotate")
            p.add_argument("--shift", type=int, default=1); p.add_argument("--keep-first", action="store_true")
    p = sp.add_parser("euclid"); p.add_argument("k", type=int); p.add_argument("n", type=int); p.set_defaults(f=cmd_euclid)
    sp.add_parser("selftest").set_defaults(f=selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
