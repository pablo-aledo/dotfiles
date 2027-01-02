#!/usr/bin/env python3
"""
phase_morpher.py — Phase Morpher: metamorfosis de una obra hacia otra en el
espacio de Fourier de alturas (versión 0.1).

Fundamento
  Para cada compás de salida se fija un objetivo T = magnitud interpolada entre
  A y B, con la fase interpolada por el arco corto. Partiendo del compás de A se
  busca qué desplazamiento (−5..+6 semitonos) aplicar a cada clase de altura
  para acercarse a T, penalizando moverse (--stick). Búsqueda local por
  coordenadas: no garantiza el óptimo. El ritmo, las pistas y el contorno
  aproximado salen de A; B solo aporta su armonía.
  (voice_orbifold solo resuelve bloques SATB, por eso no se usa aquí.)

Subcomandos
  morph A.mid B.mid -o out.mid [--bars 16] [--curve linear|smooth] [--stick 0.15]
  show  A.mid B.mid [--bars 16]     objetivo frente a resultado, sin escribir
  selftest

Limitaciones: A y B se recorren en bucle si son más cortas que --bars. Las
notas que cruzan el compás se asignan al compás donde empiezan.
"""
import argparse, sys
import numpy as np
from mu_core import read_notes, write_notes, bars_of, Note, die
from dft_atlas import coeffs, pc_vector, spark

def interp(Fa, Fb, al):
    mag = (1 - al) * np.abs(Fa) + al * np.abs(Fb)
    d = np.angle(Fb * np.conj(Fa))
    return mag * np.exp(1j * (np.angle(Fa) + al * d))

def fit_bar(x, T, stick):
    """x: peso por pc. -> {pc: desplazamiento}"""
    pcs = [p for p in np.argsort(-x) if x[p] > 0]
    shift = {int(p): 0 for p in pcs}
    def cost(s):
        y = np.zeros(12)
        for p, d in s.items(): y[(p + d) % 12] += x[p]
        return np.sum(np.abs(coeffs(y) - T) ** 2) + stick * sum(abs(d) * x[p] for p, d in s.items()) / x.sum()
    best = cost(shift)
    for _ in range(8):
        changed = False
        for p in shift:
            for d in range(-5, 7):
                c = cost({**shift, p: d})
                if c < best - 1e-9: best, shift[p], changed = c, d, True
        if not changed: break
    return shift

def morph(ia, ib, nbars, curve="smooth", stick=0.15):
    A = [b for b in bars_of(ia)]; B = [b for b in bars_of(ib)]
    bb = ia["bar_beats"]; out, trace = [], []
    for i in range(nbars):
        al = i / max(1, nbars - 1)
        if curve == "smooth": al = al * al * (3 - 2 * al)
        src = A[i % len(A)]; tgt = B[i % len(B)]
        if not src: trace.append((0, 0)); continue
        x = pc_vector(src); Fa = coeffs(x); Fb = coeffs(pc_vector(tgt)) if tgt else Fa
        T = interp(Fa, Fb, al); s = fit_bar(x, T, stick)
        new = []
        for n in src:
            p = n.pitch + s[n.pitch % 12]
            new.append(Note(i * bb + (n.on - (i % len(A)) * bb), n.dur, max(0, min(127, p)), n.vel, n.track, n.ch))
        out += new
        trace.append((float(np.linalg.norm(Fa - T)), float(np.linalg.norm(coeffs(pc_vector(new)) - T))))
    return out, trace

def run(a, write):
    ia, ib = read_notes(a.a), read_notes(a.b)
    if not ia["notes"] or not ib["notes"]: die("A y B deben tener notas")
    out, tr = morph(ia, ib, a.bars, a.curve, a.stick)
    print("distancia al objetivo sin cambiar ", spark([min(1, t[0]) for t in tr]))
    print("distancia al objetivo tras ajustar", spark([min(1, t[1]) for t in tr]))
    if write:
        tracks = sorted({n.track for n in out})
        write_notes(a.output, [[n for n in out if n.track == t] for t in tracks], ia["bpm"], ia["ts"])
        print("→", a.output)

def selftest(a=None):
    def piece(pcs): return dict(notes=[Note(b * 4 + i * .5, .5, 60 + pcs[i % len(pcs)]) for b in range(8) for i in range(8)], bar_beats=4.0)
    ia, ib = piece([0, 2, 4, 5, 7, 9, 11]), piece([0, 2, 4, 6, 8, 10])
    out, tr = morph(ia, ib, 8, stick=0.01)
    first = [n.pitch for n in out if n.on < 4]; orig = [n.pitch for n in ia["notes"] if n.on < 4]
    ok = first == orig and tr[-1][1] < tr[-1][0] * 0.6
    print("SELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Morphing por Fourier de alturas")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("morph", "show"):
        p = sp.add_parser(name); p.add_argument("a"); p.add_argument("b")
        p.add_argument("--bars", type=int, default=16); p.add_argument("--curve", choices=["linear", "smooth"], default="smooth")
        p.add_argument("--stick", type=float, default=0.15)
        if name == "morph": p.add_argument("-o", "--output", required=True)
        p.set_defaults(f=lambda a, w=(name == "morph"): run(a, w))
    sp.add_parser("selftest").set_defaults(f=selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
