#!/usr/bin/env python3
"""
melody_constrained.py — Melody Constrained: melodía sobre acordes como
INFERENCIA EXACTA en un modelo oculto de Markov con restricciones duras
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
melody_conditioned.py (9 motores), melody_generator.py, completer.py y
ml_inpainter.py generan nota a nota hacia delante: una restricción «termina en
la fundamental del último acorde» o «tiempo fuerte = nota de acorde» se logra
rechazando/ajustando DESPUÉS. Aquí se plantea como el problema que es:
  · estados   = alturas de cada ataque (rejilla rítmica fija por compás),
  · transición= log P(intervalo) (aprendida de un corpus o prior suave),
  · potencial = compatibilidad con el acorde vigente, escala, arco, rango,
  · DURAS     = nota de acorde en tiempos fuertes, nota inicial/final fijadas.
Con eso hay dos operaciones EXACTAS (O(n·S²), instantáneas):
  viterbi   la melodía de máxima probabilidad; --k K soluciones DIVERSAS por
            penalización iterada de lo ya elegido;
  sample    muestreo del POSTERIOR condicionado a todas las restricciones
            (forward-filtering / backward-sampling): cada muestra cumple las
            duras por construcción y la distribución es la correcta, no una
            «aproximación por rechazo». --temp controla la entropía.
La cadencia final y los puntos anclados (--fix) se propagan hacia atrás: el
modelo «sabe» desde el primer compás adónde tiene que llegar.

Modos de uso
  compose   --chords "Am:4 F:4 C:4 G7:4" [--key Am] [--mode viterbi|sample]
            [--k 3] [--temp 1.0] [--arch 0.6] [--lo 57 --hi 81] [--start 69]
            [--end 69] [--fix 2.0=72 ...] [--prior prior.json] [--seed 1]
            -o melodia.mid
  train     CORPUS_DIR -o prior.json     (histograma de intervalos del skyline)
  selftest
Sintaxis de acordes y salida compatibles con el resto de la suite (mu_core).
Solo mido + numpy.
"""
import argparse, glob, json, math, os, random, sys
import numpy as np
from mu_core import (read_notes, write_notes, skyline, Note, parse_chord, chord_pcs,
                     NOTE_NAMES, _NAME2PC, die)

NEG = -1e9
RHYTHMS = [[1, 1, 1, 1], [1, .5, .5, 1, 1], [1.5, .5, 1, 1], [.5, .5, .5, .5, 1, 1],
           [2, 1, 1], [1, 1, 2], [.5, .5, 1, 1, 1], [1, .5, .5, .5, .5, 1]]

def parse_chords(txt, bar_beats=4.0):
    out, t = [], 0.0
    for tok in txt.split():
        sym, _, d = tok.partition(":")
        beats = float(d) if d else bar_beats
        r, q, b = parse_chord(sym); out.append((t, t + beats, r, q)); t += beats
    return out, t

def key_scale(key):
    minor = key.endswith("m"); tonic = _NAME2PC[key[:-1] if minor else key]
    iv = [0, 2, 3, 5, 7, 8, 10, 11] if minor else [0, 2, 4, 5, 7, 9, 11]
    return {(tonic + i) % 12 for i in iv}, tonic

def build_rhythm(total, rnd, bar_beats=4.0):
    ons = []; t = 0.0
    while t < total - 1e-9:
        pat = rnd.choice(RHYTHMS); room = min(bar_beats, total - t); u = 0.0
        for d in pat:
            if u + d > room + 1e-9: d = room - u
            if d <= 1e-9: break
            ons.append((t + u, d)); u += d
            if u >= room - 1e-9: break
        t += bar_beats
    return ons

def load_prior(path):
    if not path: return None
    d = json.load(open(path)); return {int(k): float(v) for k, v in d["logp"].items()}

def trans_matrix(lo, hi, prior):
    S = hi - lo + 1; T = np.full((S, S), NEG)
    for a in range(S):
        for b in range(S):
            iv = b - a
            if abs(iv) > 12: continue
            if prior is not None:
                v = prior.get(iv, math.log(1e-4))
            else:
                v = -abs(iv) / 2.5 - (0.6 if iv == 0 else 0) - (2.0 if abs(iv) > 7 else 0)
            T[a, b] = v
    return T

def emissions(ons, chords, scale, lo, hi, a):
    n, S = len(ons), hi - lo + 1
    E = np.zeros((n, S)); total = ons[-1][0] + ons[-1][1]
    center = (lo + hi) / 2.0; amp = (hi - lo) * 0.28
    for j, (t, d) in enumerate(ons):
        c = next(c for c in chords if c[0] <= t + 1e-9 < c[1] or c is chords[-1])
        pcs = set(chord_pcs(c[2], c[3])); strong = (t % 4.0) in (0.0, 2.0) or d >= 1.5
        tgt = center + amp * math.sin(math.pi * t / max(total, 1e-9)) * a.arch
        for i in range(S):
            p = lo + i; pc = p % 12
            if pc in pcs: e = 2.0 if strong else 0.8
            elif strong and not a.soft: e = NEG
            elif pc in scale: e = 0.0
            else: e = -2.5
            if e > NEG / 2 and pc not in pcs and any((pc - x) % 12 == 1 for x in pcs) and not strong: e -= 1.0
            if e > NEG / 2: e -= a.arch * (p - tgt) ** 2 / (2 * 4.5 ** 2) * 0.35
            E[j, i] = e
    # restricciones duras de inicio/fin/puntos fijos
    if a.start is not None: E[0, :] = np.where(np.arange(S) == a.start - lo, E[0, :], NEG)
    lastc = chords[-1]; lp = chord_pcs(lastc[2], lastc[3])
    for i in range(S):
        pc = (lo + i) % 12
        if a.end is not None:
            if lo + i != a.end: E[-1, i] = NEG
        elif pc not in lp: E[-1, i] = NEG
        elif pc == lp[0]: E[-1, i] += 1.5
    for spec in a.fix or []:
        tt, pp = spec.split("="); tt = float(tt); pp = int(pp)
        j = min(range(n), key=lambda k: abs(ons[k][0] - tt))
        E[j, :] = np.where(np.arange(S) == pp - lo, E[j, :], NEG)
    return E

def viterbi(E, T):
    n, S = E.shape; dp = np.full((n, S), NEG); bp = np.zeros((n, S), int)
    dp[0] = E[0]
    for j in range(1, n):
        M = dp[j - 1][:, None] + T; bp[j] = M.argmax(0)
        dp[j] = M.max(0) + E[j]; dp[j][E[j] <= NEG / 2] = NEG
    i = int(dp[-1].argmax()); sc = dp[-1][i]
    if sc < NEG / 2: return None, NEG
    path = [i]
    for j in range(n - 1, 0, -1): i = bp[j][i]; path.append(int(i))
    return path[::-1], float(sc)

def lse(x, axis=0):
    m = x.max(axis, keepdims=True); m = np.where(np.isfinite(m), m, 0)
    return (m + np.log(np.exp(x - m).sum(axis, keepdims=True) + 1e-300)).squeeze(axis)

def ffbs(E, T, temp, rnd):
    n, S = E.shape; Et, Tt = E / temp, T / temp
    al = np.full((n, S), NEG); al[0] = Et[0]
    for j in range(1, n):
        al[j] = lse(al[j - 1][:, None] + Tt, 0) + Et[j]; al[j][E[j] <= NEG / 2] = NEG
    def draw(lw):
        w = np.exp(lw - lw.max()); w /= w.sum(); return int(np_rng.choice(len(w), p=w))
    np_rng = np.random.default_rng(rnd.randrange(1 << 30))
    i = draw(al[-1]); path = [i]
    for j in range(n - 1, 0, -1):
        i = draw(al[j - 1] + Tt[:, i]); path.append(i)
    return path[::-1]

def score(path, E, T):
    return float(sum(E[j, p] for j, p in enumerate(path)) + sum(T[path[j - 1], path[j]] for j in range(1, len(path))))

def compose(a):
    rnd = random.Random(a.seed)
    chords, total = parse_chords(a.chords)
    key = a.key or (NOTE_NAMES[chords[0][2]] + ("m" if chords[0][3] in ("m", "m7") else ""))
    scale, _ = key_scale(key)
    ons = build_rhythm(total, rnd)
    lo, hi = a.lo, a.hi
    T = trans_matrix(lo, hi, load_prior(a.prior)); E = emissions(ons, chords, scale, lo, hi, a)
    sols = []
    if a.mode == "viterbi":
        E2 = E.copy()
        for k in range(a.k):
            p, s = viterbi(E2, T)
            if p is None:
                if k == 0: die("sin solución: restricciones incompatibles (¿--end/--fix fuera de acorde?)", 2)
                break
            sols.append((p, score(p, E, T)))
            for j, i in enumerate(p):
                if E2[j, i] > NEG / 2: E2[j, i] -= 2.5
    else:
        for k in range(a.k):
            p = ffbs(E, T, a.temp, rnd)
            if score(p, E, T) <= NEG / 2: die("sin solución: restricciones incompatibles (¿--start/--end/--fix fuera de rango?)", 2)
            sols.append((p, score(p, E, T)))
    outs = []
    for k, (p, s) in enumerate(sols):
        notes = [Note(t, d * 0.95, lo + i, 82) for (t, d), i in zip(ons, p)]
        path = a.out if len(sols) == 1 else a.out.replace(".mid", f".{k+1}.mid")
        ch = []
        for (t0, t1, r, q) in chords:
            for pc in chord_pcs(r, q):
                ch.append(Note(t0, t1 - t0, 48 + (pc - 48) % 12, 55))
        write_notes(path, [notes, ch], names=["melodia", "acordes"])
        print(f"{path}: {len(notes)} notas · log-potencial {s:.2f}")
        outs.append((notes, s))
    return outs, E, T, ons, chords

def train(a):
    cnt = {}
    files = sorted(glob.glob(os.path.join(a.dir, "**", "*.mid"), recursive=True))
    for f in files:
        try: sk = skyline(read_notes(f)["notes"])
        except Exception: continue
        for x, y in zip(sk, sk[1:]):
            iv = y.pitch - x.pitch
            if abs(iv) <= 12: cnt[iv] = cnt.get(iv, 0) + 1
    tot = sum(cnt.values()) + 25
    json.dump(dict(logp={str(i): math.log((cnt.get(i, 0) + 1) / tot) for i in range(-12, 13)}), open(a.out, "w"))
    print(f"prior de {len(files)} ficheros → {a.out}")

def selftest():
    import tempfile
    class A: pass
    d = tempfile.mkdtemp(); a = A()
    a.chords = "Am:4 F:4 C:4 G7:4 Am:4 F:4 G7:4 Am:4"; a.key = "Am"; a.mode = "viterbi"; a.k = 3
    a.temp = 1.0; a.arch = 0.6; a.lo, a.hi = 57, 81; a.start = None; a.end = None; a.fix = ["8.0=72"]
    a.prior = None; a.seed = 4; a.out = os.path.join(d, "m.mid"); a.soft = False
    outs, E, T, ons, chords = compose(a)
    assert len(outs) == 3 and len({tuple(n.pitch for n in o[0]) for o in outs}) == 3, "K soluciones diversas"
    best_sc = max(s for _, s in outs)
    def check(notes):
        for n in notes:
            c = next(c for c in chords if c[0] <= n.on + 1e-9 < c[1] or c is chords[-1])
            if ((n.on % 4.0) in (0.0, 2.0) or n.dur >= 1.5 / 0.95 * 0.95 and n.dur >= 1.4) and n.pitch % 12 not in chord_pcs(c[2], c[3]):
                return False
        last = chords[-1]
        return notes[-1].pitch % 12 in chord_pcs(last[2], last[3])
    assert all(check(o[0]) for o in outs), "viola restricciones duras"
    assert any(n.pitch == 72 and abs(n.on - 8.0) < 0.3 for n in outs[0][0]), "--fix no respetado"
    a.mode = "sample"; a.k = 6; a.seed = 9; a.fix = None; a.out = os.path.join(d, "s.mid")
    outs2, E2, T2, ons2, ch2 = compose(a)
    v, vs = viterbi(E2, T2)
    assert all(check(o[0]) for o in outs2), "muestras violan duras"
    assert all(s <= vs + 1e-6 for _, s in outs2), "ninguna muestra puede superar a Viterbi"
    assert len({tuple(n.pitch for n in o[0]) for o in outs2}) > 1, "muestreo sin diversidad"
    print(f"selftest OK: Viterbi k=3 diversas, {len(outs2)} muestras del posterior, duras cumplidas, "
          f"mejor Viterbi {best_sc:.1f}")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("compose")
    c.add_argument("--chords", required=True); c.add_argument("--key")
    c.add_argument("--mode", choices=["viterbi", "sample"], default="viterbi")
    c.add_argument("--k", type=int, default=1); c.add_argument("--temp", type=float, default=1.0)
    c.add_argument("--arch", type=float, default=0.6); c.add_argument("--lo", type=int, default=57)
    c.add_argument("--hi", type=int, default=81); c.add_argument("--start", type=int); c.add_argument("--end", type=int)
    c.add_argument("--fix", nargs="*"); c.add_argument("--prior"); c.add_argument("--seed", type=int, default=0)
    c.add_argument("--soft", action="store_true", help="tiempos fuertes como penalización, no restricción dura")
    c.add_argument("-o", "--out", required=True)
    t = sp.add_parser("train"); t.add_argument("dir"); t.add_argument("-o", "--out", required=True)
    sp.add_parser("selftest")
    a = ap.parse_args()
    if a.cmd == "compose": compose(a)
    elif a.cmd == "train": train(a)
    else: selftest()

if __name__ == "__main__":
    main()
