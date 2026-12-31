#!/usr/bin/env python3
"""
orch_optimizer.py — Orch Optimizer: ORQUESTACIÓN como optimización
combinatoria guiada por un OBJETIVO TÍMBRICO (aproximación espectral)
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
piano_to_orchestra.py / orchestrator.py / piano_expander.py / orchestral_
colorist.py reparten el material con reglas por rol y emoción («melancolía →
violonchelo en registro medio»): el resultado es idiomático pero el timbre
global no es una VARIABLE que se pueda pedir ni medir. La orquestación
computacional (Orchids, Orchidea; Carpentier, Esling, Cella) la plantea como
búsqueda: dado un objetivo perceptual, encontrar la combinación de
instrumentos/registros/capas cuyo espectro sumado lo aproxima.
Aquí:
  Plantillas   cada instrumento tiene un espectro armónico paramétrico (pendiente,
               sesgo impar tipo clarinete, brillo que crece con el registro) →
               la combinación se evalúa SUMANDO espectros (semitonos).
  Objetivo     curva de TIMBRE por compás (--timbre "0:dark,4:brilliant,7:warm"
               o dB/octava numéricos): pendiente espectral objetivo.
  Búsqueda     por rebanada (--slice pulsos) el conjunto de voces (≤4) se asigna a
               (instrumento, desplazamiento de octava, ¿capa doblada?) de forma
               CONJUNTA minimizando
                 (pendiente lograda − objetivo)² + mezcla de familias +
                 incomodidad de registro + desplazamientos de octava,
               y una programación dinámica con haz (--beam) entre rebanadas
               penaliza cambiar de instrumento una misma voz (continuidad).
  Restricción  todas las notas caen dentro del rango físico del instrumento.
La salida es un MIDI multipista (programas GM) y un informe por rebanada con el
timbre pedido vs logrado. Es COMPLEMENTARIO a piano_to_orchestra: este decide
quién toca qué para conseguir un timbre; el otro sigue encargándose de
keyswitches, CC y percusión (se puede encadenar: este fija el reparto, aquel
ejecuta la escritura).

Modos de uso
  orchestrate piano.mid -o orq.mid --timbre "0:dark,4:brilliant"
              [--slice 2] [--beam 30] [--continuity 0.6] [--layers]
  catalog                       lista instrumentos, rangos y brillo
  selftest
Solo mido + numpy (vía mu_core).
"""
import argparse, itertools, math, os, sys
import numpy as np
from mu_core import read_notes, write_notes, Note, die

NB = 170                                    # bins de semitono (0..169)
# nombre, programa GM, lo, hi, familia, pendiente, sesgo_impar
CATALOG = [
    ("Flauta", 73, 60, 96, "madera", 1.8, 0.0), ("Oboe", 68, 58, 91, "madera", 0.9, 0.3),
    ("Clarinete", 71, 50, 94, "madera", 1.3, 0.7), ("Fagot", 70, 34, 75, "madera", 1.2, 0.2),
    ("Trompa", 60, 34, 77, "metal", 1.5, 0.0), ("Trompeta", 56, 55, 82, "metal", 0.6, 0.0),
    ("Violin", 40, 55, 100, "cuerda", 1.0, 0.0), ("Viola", 41, 48, 88, "cuerda", 1.2, 0.0),
    ("Violonchelo", 42, 36, 81, "cuerda", 1.1, 0.0),
]
TILT = dict(dark=-12.0, warm=-9.0, neutral=-6.0, bright=-4.0, brilliant=-2.0)

def template(inst, pitch):
    name, prog, lo, hi, fam, slope, odd = inst
    reg = (pitch - lo) / max(1, hi - lo)
    s = slope * (1.5 - 0.9 * reg); v = np.zeros(NB)
    for h in range(1, 11):
        a = h ** (-s) * (1.0 if (h % 2 == 1) else (1.0 - odd))
        b = int(round(pitch + 12 * math.log2(h)))
        if 0 <= b < NB: v[b] += a
    return v

def tilt_of(power_vec):
    idx = np.where(power_vec > 1e-4)[0]
    if len(idx) < 3: return -6.0
    y = 20 * np.log10(power_vec[idx]); x = idx / 12.0
    xm, ym = x.mean(), y.mean(); den = ((x - xm) ** 2).sum()
    return float(((x - xm) * (y - ym)).sum() / den) if den > 1e-9 else -6.0

def parse_timbre(s):
    pts = []
    for p in s.split(","):
        b, v = p.split(":"); pts.append((float(b), TILT[v] if v in TILT else float(v)))
    return pts

def target_at(pts, bar): return float(np.interp(bar, [p[0] for p in pts], [p[1] for p in pts]))

def candidates(pitch, layers):
    out = []
    for ii, inst in enumerate(CATALOG):
        for sh in (0, -12, 12):
            p = pitch + sh
            if inst[2] <= p <= inst[3]: out.append(((ii, sh), None))
    if layers:
        singles = [c[0] for c in out]
        for a, b in itertools.combinations(singles, 2):
            if CATALOG[a[0]][4] != CATALOG[b[0]][4] and a[1] == b[1] == 0: out.append((a, b))
    return out

def cand_vec(c, pitch):
    (ii, sh), sec = c
    v = template(CATALOG[ii], pitch + sh)
    if sec is not None: v = 0.7 * v + 0.7 * template(CATALOG[sec[0]], pitch + sec[1])
    return v

def comfort(c, pitch):
    pen = 0.0
    for part in (c[0], c[1]):
        if part is None: continue
        ii, sh = part; lo, hi = CATALOG[ii][2], CATALOG[ii][3]; r = (pitch + sh - lo) / max(1, hi - lo)
        pen += 0.6 * (max(0, 0.12 - r) + max(0, r - 0.88)) + 0.15 * abs(sh) / 12.0
    return pen

def slice_problem(pitches, tgt, layers, top=40, mixw=0.15):
    """-> lista de (coste_estático, [candidato por voz]) de las `top` mejores combinaciones"""
    cands = []
    for p in pitches:
        cs = candidates(p, layers)
        if not cs: return None
        # prefiltro: menos candidatos por voz para que la combinatoria sea tratable
        cs.sort(key=lambda c: comfort(c, p)); cands.append(cs[:9])
    V = [np.array([cand_vec(c, p) for c in cs]) for cs, p in zip(cands, pitches)]
    cf = [np.array([comfort(c, p) for c in cs]) for cs, p in zip(cands, pitches)]
    fam = [[{CATALOG[part[0]][4] for part in (c[0], c[1]) if part} for c in cs] for cs in cands]
    res = []
    for idx in itertools.product(*[range(len(cs)) for cs in cands]):
        spec = sum(V[v][i] for v, i in enumerate(idx))
        fams = set().union(*[fam[v][i] for v, i in enumerate(idx)])
        cost = ((tilt_of(spec ** 2) - tgt) / 3.0) ** 2 + mixw * (len(fams) - 1) + sum(cf[v][i] for v, i in enumerate(idx))
        res.append((cost, [cands[v][i] for v, i in enumerate(idx)], tilt_of(spec ** 2)))
    res.sort(key=lambda r: r[0]); return res[:top]

def switch_cost(prev, cur, w):
    n = min(len(prev), len(cur)); c = 0.0
    for k in range(n):
        if prev[k][0][0] != cur[k][0][0]: c += w
    return c

def orchestrate(notes, bar_beats, timbre, slice_beats=2.0, beam=30, continuity=0.6, layers=False):
    end = max(n.off for n in notes); nsl = int(math.ceil(end / slice_beats))
    slices = []
    for s in range(nsl):
        t0, t1 = s * slice_beats, (s + 1) * slice_beats
        ns = [n for n in notes if t0 - 1e-9 <= n.on < t1 - 1e-9]
        if not ns: continue
        groups = [ns]
        if len(ns) > 4:                    # el límite de 4 es por ataque simultáneo, no por rebanada
            by_on = {}
            for n in ns: by_on.setdefault(round(n.on, 6), []).append(n)
            groups = [by_on[k] for k in sorted(by_on)]
        for g in groups:
            g.sort(key=lambda n: n.pitch)
            if len(g) > 4:
                keep = [g[0], g[-1]] + sorted(g[1:-1], key=lambda n: -n.vel)[:2]; g = sorted(keep, key=lambda n: n.pitch)
            pit = sorted({n.pitch for n in g}); bar = t0 / bar_beats
            slices.append((t0, g, pit, target_at(timbre, bar)))
    dp = []; probs = []
    for (t0, ns, pit, tgt) in slices:
        pr = slice_problem(pit, tgt, layers)
        if pr is None: die(f"nota sin instrumento posible en t={t0}")
        probs.append(pr)
    prev = [(c, [], 0.0) for c in [0.0]]
    layers_dp = []
    cur = [(r[0], [r], None) for r in probs[0][:beam]]           # (coste acumulado, camino, _)
    cur = [(r[0], [r]) for r in probs[0][:beam]]
    for si in range(1, len(probs)):
        nxt = []
        for r in probs[si][:beam]:
            best = min(cur, key=lambda c: c[0] + switch_cost(c[1][-1][1], r[1], continuity))
            nxt.append((best[0] + switch_cost(best[1][-1][1], r[1], continuity) + r[0], best[1] + [r]))
        nxt.sort(key=lambda c: c[0]); cur = nxt[:beam]
    best = min(cur, key=lambda c: c[0])
    # montar pistas
    tracks = {}; report = []
    for (t0, ns, pit, tgt), r in zip(slices, best[1]):
        assign = dict(zip(pit, r[1]))
        report.append((t0, tgt, r[2], sorted({CATALOG[part[0]][0] for c in r[1] for part in (c[0], c[1]) if part})))
        for n in ns:
            c = assign[n.pitch]
            for part in (c[0], c[1]):
                if part is None: continue
                ii, sh = part; tracks.setdefault(ii, []).append(Note(n.on, n.dur, n.pitch + sh, n.vel))
    return tracks, report

def write_orch(path, tracks, info):
    order = sorted(tracks); write_notes(path, [tracks[i] for i in order], bpm=info["bpm"], ts=info["ts"],
                                         names=[CATALOG[i][0] for i in order], programs=[CATALOG[i][1] for i in order])

def cmd_orchestrate(a):
    info = read_notes(a.midi); tl = parse_timbre(a.timbre)
    tr, rep = orchestrate(info["notes"], info["bar_beats"], tl, a.slice, a.beam, a.continuity, a.layers)
    write_orch(a.out, tr, info)
    print(f"{a.out}: {sum(len(v) for v in tr.values())} notas en {len(tr)} instrumentos")
    for t0, tg, got, names in rep: print(f"  t={t0:6.1f}  timbre objetivo {tg:6.1f} dB/oct → logrado {got:6.1f}   {', '.join(names)}")

def cmd_catalog(a):
    for n, pg, lo, hi, fam, sl, od in CATALOG:
        print(f"{n:<12} GM{pg:<3} {lo}-{hi}  {fam:<7} pendiente {sl} impar {od}")

def selftest():
    chords = [(48, 55, 64, 72), (50, 57, 65, 74), (47, 55, 62, 71), (48, 55, 64, 72)] * 2
    notes = [Note(i * 2.0, 1.9, p, 80 - 5 * k) for i, ch in enumerate(chords) for k, p in enumerate(ch)]
    res = {}
    for nm in ("dark", "brilliant"):
        tr, rep = orchestrate(notes, 4.0, parse_timbre(f"0:{nm}"), 2.0, 20, 0.6)
        res[nm] = (tr, rep, float(np.mean([r[2] for r in rep])))
        for ii, ns in tr.items():
            lo, hi = CATALOG[ii][2], CATALOG[ii][3]
            assert all(lo <= n.pitch <= hi for n in ns), "nota fuera de rango"
    d, b = res["dark"][2], res["brilliant"][2]
    print(f"  pendiente lograda: dark {d:.1f} dB/oct (objetivo {TILT['dark']}), brilliant {b:.1f} (objetivo {TILT['brilliant']})")
    assert b > d + 2.0, "el objetivo 'brilliant' debe dar espectro más brillante que 'dark'"
    assert abs(d - TILT["dark"]) < abs(b - TILT["dark"]), "dark debe quedar más cerca de su objetivo"
    assert abs(b - TILT["brilliant"]) < abs(d - TILT["brilliant"]), "brilliant más cerca de su objetivo"
    sw = []
    for w in (0.0, 2.0):
        tr, rep = orchestrate(notes, 4.0, parse_timbre("0:dark,4:brilliant,7:dark"), 2.0, 20, w)
        sw.append(sum(len(v) for v in tr.values()) and len(tr))
    tr0, _ = orchestrate(notes, 4.0, parse_timbre("0:dark,4:brilliant,7:dark"), 2.0, 20, 0.0)
    tr1, _ = orchestrate(notes, 4.0, parse_timbre("0:dark,4:brilliant,7:dark"), 2.0, 20, 3.0)
    assert len(tr1) <= len(tr0), "más continuidad no debe aumentar el nº de instrumentos"
    import tempfile; f = os.path.join(tempfile.mkdtemp(), "o.mid"); write_orch(f, res["dark"][0], dict(bpm=100, ts=(4, 4)))
    assert len(read_notes(f)["notes"]) > 0
    print(f"selftest OK: rangos respetados, el timbre pedido se refleja; instrumentos con continuidad 0 / 3: {len(tr0)} / {len(tr1)}")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    o = sp.add_parser("orchestrate"); o.add_argument("midi"); o.add_argument("-o", "--out", required=True)
    o.add_argument("--timbre", default="0:neutral"); o.add_argument("--slice", type=float, default=2.0)
    o.add_argument("--beam", type=int, default=30); o.add_argument("--continuity", type=float, default=0.6)
    o.add_argument("--layers", action="store_true")
    sp.add_parser("catalog"); sp.add_parser("selftest")
    a = ap.parse_args()
    {"orchestrate": cmd_orchestrate, "catalog": cmd_catalog}.get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    main()
