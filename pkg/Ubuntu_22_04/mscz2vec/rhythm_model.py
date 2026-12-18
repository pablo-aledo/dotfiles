#!/usr/bin/env python3
"""
rhythm_model.py — Rhythm Model: ritmo/batería como MODELO PROBABILÍSTICO por
peso métrico, con objetivos de SÍNCOPA medibles y ritmos euclídeos
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
drummer.py parte de un catálogo de 14 arquetipos (plantillas + reglas de
variación); rhythm_table.py es un catálogo curado; metric_analyzer.py MIDE la
síncopa (LHL, nPVI) pero nada la USA para generar. Aquí el ritmo es un modelo:
    P(patrón)  ∝  Π_{carril,paso} P(ataque | carril, peso métrico del paso)
                  · factores entre carriles (bombo y caja no coinciden)
                  · exp(− (síncopa(patrón) − objetivo)² / 2σ²)
  · Unarias: tablas por paso de 16 (ya incluidas: rock, funk, house) o
    APRENDIDAS de tu corpus de baterías (`train`).
  · Control: el objetivo de síncopa de Longuet-Higgins & Lee (la misma medida
    que analiza metric_analyzer) y de densidad: «quiero un groove con síncopa 6».
  · Muestreo: Metropolis-Hastings sobre el patrón (bombo/caja/charles),
    con relleno variado cada 4 compases partiendo del patrón base.
  · Microtiming: swing y acentuación por peso métrico.
  · Euclidean: E(k,n) de Bjorklund + rotaciones (Toussaint) como generador de
    capas/ostinatos y base de comparación (`euclid`).
`analyze` da por compás la síncopa LHL, el nPVI de los IOI y la densidad de un
MIDI existente: cierra el bucle análisis → generación (usa el resultado como
--sync de `generate` para «hacer algo con la misma síncopa que esta pieza»).

Modos de uso
  generate  --style rock|funk|house|MODELO.json --bars 8 [--sync 6] [--density 0.35]
            [--swing 0.1] [--seed 1] [--bpm 100] -o bateria.mid
  analyze   obra.mid           (batería canal 10 o la pista de más ataques)
  train     CORPUS_DIR -o modelo.json     (tablas P(ataque|carril,paso))
  euclid    K N [--rot R]
  selftest
Solo mido + numpy (vía mu_core).
"""
import argparse, glob, json, math, os, random, sys
import numpy as np
import mido
from mu_core import read_notes, die

LANES = ["kick", "snare", "hat"]; GM = dict(kick=36, snare=38, hat=42)
LANE_OF = {35: "kick", 36: "kick", 37: "snare", 38: "snare", 39: "snare", 40: "snare",
           42: "hat", 44: "hat", 46: "hat", 51: "hat", 59: "hat"}
W16 = [0, -4, -3, -4, -2, -4, -3, -4, -1, -4, -3, -4, -2, -4, -3, -4]      # pesos métricos LHL a 16avos en 4/4

def _r(*xs): return list(xs)
STYLES = {
    "rock": dict(kick=_r(.95, .02, .10, .02, .10, .02, .15, .05, .70, .02, .20, .05, .10, .02, .25, .05),
                 snare=_r(.01, .01, .02, .02, .95, .02, .03, .08, .02, .01, .02, .02, .90, .02, .03, .10),
                 hat=_r(.90, .10, .85, .10, .90, .10, .85, .10, .90, .10, .85, .10, .90, .10, .85, .10)),
    "funk": dict(kick=_r(.95, .05, .15, .35, .05, .05, .45, .10, .30, .05, .40, .05, .05, .30, .15, .10),
                 snare=_r(.01, .05, .02, .08, .95, .05, .06, .25, .02, .15, .05, .10, .90, .05, .06, .25),
                 hat=_r(.95, .85, .95, .85, .95, .85, .95, .85, .95, .85, .95, .85, .95, .85, .95, .85)),
    "house": dict(kick=_r(.98, .01, .01, .01, .98, .01, .01, .01, .98, .01, .01, .01, .98, .01, .01, .01),
                  snare=_r(.01, .01, .01, .01, .90, .01, .01, .02, .01, .01, .01, .01, .90, .01, .01, .02),
                  hat=_r(.05, .05, .95, .05, .05, .05, .95, .05, .05, .05, .95, .05, .05, .05, .95, .05)),
}

# ───────────────────────────── medidas rítmicas ──────────────────────────────
def lhl_sync(onsets, w=W16):
    """Síncopa LHL de un patrón circular (lista 0/1 de longitud n): suma de (w_silencio − w_nota)
    para cada ataque seguido, antes de otro ataque de peso ≥, por un silencio de MAYOR peso."""
    n = len(onsets); tot = 0
    for i in range(n):
        if not onsets[i]: continue
        for k in range(1, n):
            j = (i + k) % n
            if onsets[j]:
                if w[j] >= w[i]: break
                continue
            if w[j] > w[i]: tot += w[j] - w[i]; break
    return tot

def npvi(iois):
    if len(iois) < 2: return 0.0
    return float(100 * np.mean([abs(a - b) / ((a + b) / 2) for a, b in zip(iois, iois[1:])]))

def bjorklund(k, n):
    if k <= 0: return [0] * n
    pat = [[1] for _ in range(k)] + [[0] for _ in range(n - k)]
    while True:
        a = [p for p in pat if p == pat[0]]; b = [p for p in pat if p != pat[0]]
        if len(b) <= 1: break
        m = min(len(a), len(b)); new = [a[i] + b[i] for i in range(m)] + a[m:] + b[m:]
        pat = new
    return [x for p in pat for x in p]

# ───────────────────────────────── modelo ────────────────────────────────────
def energy(P, model, t_sync, sigma, t_dens, kk=1.5):
    e = 0.0
    for li, lane in enumerate(LANES):
        pr = model[lane]
        for s in range(16):
            p = min(0.99, max(0.01, pr[s])); e -= math.log(p if P[li][s] else 1 - p)
    for s in range(16):
        if P[0][s] and P[1][s]: e += kk
    if t_sync is not None:
        u = [1 if (P[0][s] or P[1][s]) else 0 for s in range(16)]
        e += (lhl_sync(u) - t_sync) ** 2 / (2 * sigma ** 2)
    if t_dens is not None:
        d = sum(map(sum, P)) / 48.0; e += (d - t_dens) ** 2 / (2 * 0.05 ** 2)
    return e

def sample_pattern(model, rnd, t_sync=None, t_dens=None, sigma=1.5, steps=4000, init=None):
    P = [list(r) for r in init] if init else [[1 if rnd.random() < model[l][s] else 0 for s in range(16)] for l in LANES]
    E = energy(P, model, t_sync, sigma, t_dens)
    for it in range(steps):
        li, s = rnd.randrange(3), rnd.randrange(16)
        P[li][s] ^= 1; E2 = energy(P, model, t_sync, sigma, t_dens)
        if E2 <= E or rnd.random() < math.exp(E - E2): E = E2
        else: P[li][s] ^= 1
    return P

def measured_sync(P): return lhl_sync([1 if (P[0][s] or P[1][s]) else 0 for s in range(16)])

def get_model(style):
    if style in STYLES: return STYLES[style]
    return json.load(open(style))

def generate(model, bars, rnd, t_sync=None, t_dens=None):
    base = sample_pattern(model, rnd, t_sync, t_dens); out = []
    for b in range(bars):
        if b % 4 == 3:
            fill = sample_pattern(model, rnd, None if t_sync is None else t_sync + 2, t_dens, steps=600, init=base)
            out.append(fill)
        else: out.append(base)
    return out

def write_drums(path, bars_pat, bpm=100, swing=0.0, seed=0):
    rnd = random.Random(seed); tpb = 480; mid = mido.MidiFile(type=1, ticks_per_beat=tpb)
    meta = mido.MidiTrack(); meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0))
    meta.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0)); mid.tracks.append(meta)
    tr = mido.MidiTrack(); ev = []
    for b, P in enumerate(bars_pat):
        for li, lane in enumerate(LANES):
            for s in range(16):
                if not P[li][s]: continue
                t = (b * 16 + s) * (tpb // 4) + (round(swing * tpb / 4) if s % 2 == 1 else 0)
                acc = 1.0 + (W16[s] + 4) / 4.0
                vel = int(max(30, min(120, 55 + 12 * acc + rnd.randint(-4, 4) + (15 if lane == "snare" else 0))))
                ev += [(t, 1, GM[lane], vel), (t + tpb // 8, 0, GM[lane], 0)]
    ev.sort(key=lambda e: (e[0], e[1])); last = 0
    for t, on, n, v in ev:
        tr.append(mido.Message("note_on" if on else "note_off", note=n, velocity=v, channel=9, time=t - last)); last = t
    mid.tracks.append(tr); mid.save(path)

def drum_patterns(path):
    info = read_notes(path, drums=True); notes = info["notes"]; bb = info["bar_beats"]
    dr = [n for n in notes if n.ch == 9] or notes
    nb = int(max(n.on for n in dr) // bb) + 1; pats = [[[0] * 16 for _ in LANES] for _ in range(nb)]
    for n in dr:
        lane = LANE_OF.get(n.pitch)
        if lane is None: continue
        b = int(n.on // bb); s = int(round((n.on % bb) / bb * 16)) % 16
        pats[b][LANES.index(lane)][s] = 1
    return pats, info

def train(dir_, out):
    cnt = {l: np.full(16, 0.5) for l in LANES}; nb = 1.0; files = sorted(glob.glob(os.path.join(dir_, "**", "*.mid"), recursive=True))
    for f in files:
        try: pats, _ = drum_patterns(f)
        except Exception: continue
        for P in pats:
            if not any(map(sum, P)): continue
            nb += 1
            for li, l in enumerate(LANES): cnt[l] += np.array(P[li])
    json.dump({l: (cnt[l] / nb).tolist() for l in LANES}, open(out, "w"))
    print(f"modelo de {int(nb)-1} compases de {len(files)} ficheros → {out}")

def cmd_analyze(a):
    pats, info = drum_patterns(a.midi)
    print(f"{len(pats)} compases")
    for b, P in enumerate(pats):
        u = [1 if (P[0][s] or P[1][s]) else 0 for s in range(16)]
        allo = [1 if any(P[l][s] for l in range(3)) else 0 for s in range(16)]
        pos = [s for s in range(16) if allo[s]]; iois = [(pos[(i + 1) % len(pos)] - pos[i]) % 16 or 16 for i in range(len(pos))] if pos else []
        print(f"  compás {b+1:3d}  síncopa(bombo+caja) {lhl_sync(u):3d}  nPVI {npvi(iois):6.1f}  densidad {sum(map(sum,P))/48:.2f}")

def cmd_generate(a):
    rnd = random.Random(a.seed); model = get_model(a.style)
    bars = generate(model, a.bars, rnd, a.sync, a.density)
    write_drums(a.out, bars, a.bpm, a.swing, a.seed)
    print(f"{a.out}: {a.bars} compases · estilo {a.style} · síncopa del patrón base {measured_sync(bars[0])}")

def selftest():
    import tempfile
    assert bjorklund(3, 8) == [1, 0, 0, 1, 0, 0, 1, 0], bjorklund(3, 8)
    assert sum(bjorklund(5, 16)) == 5 and len(bjorklund(5, 16)) == 16
    four = [1 if s % 4 == 0 else 0 for s in range(16)]; off = [1 if s % 4 == 3 else 0 for s in range(16)]
    assert lhl_sync(four) == 0 and lhl_sync(off) > 0, "LHL: cuatro a la plancha=0, contratiempos>0"
    m = STYLES["rock"]; res = {}
    for ts in (0, 12):
        vals = []
        for seed in range(12):
            P = sample_pattern(m, random.Random(seed), t_sync=ts, steps=2500); vals.append(measured_sync(P))
        res[ts] = float(np.mean(vals))
    print(f"  síncopa objetivo 0 → {res[0]:.1f};  objetivo 12 → {res[12]:.1f}")
    assert res[12] > res[0] + 5, "el objetivo de síncopa debe controlar el groove"
    assert res[0] < 4, "objetivo 0 → casi sin síncopa"
    d = tempfile.mkdtemp(); f = os.path.join(d, "g.mid"); rnd = random.Random(1)
    write_drums(f, generate(m, 8, rnd, 4, None), 110, 0.1, 1)
    pats, info = drum_patterns(f); assert len(pats) == 8 and sum(map(sum, pats[0])) > 4
    os.makedirs(os.path.join(d, "c"));
    for k in range(6): write_drums(os.path.join(d, "c", f"{k}.mid"), generate(STYLES["house"], 4, random.Random(k)), 120, 0, k)
    mj = os.path.join(d, "m.json"); train(os.path.join(d, "c"), mj); L = json.load(open(mj))
    assert L["kick"][0] > 0.8 and L["snare"][4] > 0.4 and L["kick"][1] < 0.3 and L["kick"][4] > 0.8, "el modelo aprendido debe reflejar el corpus house"
    print("selftest OK: Bjorklund, LHL, control de síncopa por MCMC, ida y vuelta MIDI, entrenamiento")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    g = sp.add_parser("generate"); g.add_argument("--style", default="rock"); g.add_argument("--bars", type=int, default=8)
    g.add_argument("--sync", type=float); g.add_argument("--density", type=float); g.add_argument("--swing", type=float, default=0.0)
    g.add_argument("--seed", type=int, default=0); g.add_argument("--bpm", type=float, default=100); g.add_argument("-o", "--out", required=True)
    an = sp.add_parser("analyze"); an.add_argument("midi")
    t = sp.add_parser("train"); t.add_argument("dir"); t.add_argument("-o", "--out", required=True)
    e = sp.add_parser("euclid"); e.add_argument("k", type=int); e.add_argument("n", type=int); e.add_argument("--rot", type=int, default=0)
    sp.add_parser("selftest")
    a = ap.parse_args()
    if a.cmd == "generate": cmd_generate(a)
    elif a.cmd == "analyze": cmd_analyze(a)
    elif a.cmd == "train": train(a.dir, a.out)
    elif a.cmd == "euclid":
        p = bjorklund(a.k, a.n); r = a.rot % a.n; p = p[r:] + p[:r]; print("".join("x" if x else "." for x in p))
    else: selftest()

if __name__ == "__main__":
    main()
