#!/usr/bin/env python3
"""
fingering_dp.py — Fingering DP: digitación pianística ÓPTIMA GLOBAL (Viterbi
exacto) con pesos APRENDIBLES (perceptrón estructurado)
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
fingering.py (basado en pianoplayer) minimiza el coste ergonómico en una
VENTANA deslizante de 9 notas: decisión local, sin garantía de óptimo global
(una elección razonable al principio de la frase puede forzar un salto 20 notas
después) y con pesos fijos. Aquí el problema se plantea como lo que es, un
camino de coste mínimo en un grafo por capas (Parncutt et al. 1997; Hart et al.
2000; Nakamura et al. HMM de digitación):
  capa  = cada ATAQUE de una mano (nota suelta o acorde de k ≤ 5 notas),
  nodo  = asignación de dedos a sus notas (combinaciones crecientes: ≤ 10),
  coste = Σ rasgos(nodo) + Σ rasgos(transición), con RASGOS interpretables:
          shift      distancia entre el desplazamiento real y el natural
                     de la mano para ese par de dedos
          same_change mismo dedo en notas distintas
          repeat_diff nota repetida con dedos distintos
          cross / cross_nt  cruce (pulgar por debajo/ por encima) / sin pulgar
          black15    pulgar o meñique en tecla negra
          weak4      uso del 4º dedo
          comf_excess / prac_excess  acorde por encima del alcance cómodo/práctico
  Viterbi da el óptimo EXACTO para esos pesos (selftest lo verifica por fuerza
  bruta). Los pesos NO se fijan a mano: `train` los ajusta con un perceptrón
  estructurado a partir de digitaciones de referencia (JSON de fingering.py o
  de un profesor), de modo que el modelo aprende TU mano y TU criterio.
La salida (--json) usa el formato de fingering.py, así que
fingering_to_synthesia.py y el resto de la cadena funcionan sin cambios.
Limitación declarada: en acordes, la transición se mide entre notas ANCLA (la
aguda en MD, la grave en MI); no modela la consistencia entre acordes de misma
calidad que ofrece --chord-mode de fingering.py (son complementarios).

Modos de uso
  solve  obra.mid [--weights w.json] [--json dig.json] [--rh-track N --lh-track M]
  train  gold1.json [gold2.json …] -o w.json [--epochs 30]
  selftest
Solo mido + numpy (vía mu_core).
"""
import argparse, itertools, json, os, sys
import numpy as np
from mu_core import read_notes, NOTE_NAMES, die

FEATS = ["shift", "same_change", "repeat_diff", "cross", "cross_nt", "black15", "weak4",
         "comf_excess", "prac_excess"]
W0 = dict(shift=0.4, same_change=1.0, repeat_diff=0.5, cross=1.2, cross_nt=6.0, black15=0.8,
          weak4=0.3, comf_excess=1.0, prac_excess=8.0)
POS = {1: 0, 2: 2, 3: 4, 4: 5, 5: 8}                      # posición natural de cada dedo (MD), semitonos
COMF = {(1, 2): 5, (2, 3): 3, (3, 4): 2, (4, 5): 3, (1, 3): 7, (1, 4): 9, (1, 5): 10,
        (2, 4): 5, (2, 5): 7, (3, 5): 5}
BLACK = {1, 3, 6, 8, 10}

def states(k, hand):
    if k > 5: k = 5
    combos = list(itertools.combinations(range(1, 6), k))
    return combos if hand == "right" else [tuple(reversed(c)) for c in combos]

def state_feats(pitches, fingers):
    f = dict.fromkeys(FEATS, 0.0)
    for i, (p, fg) in enumerate(zip(pitches, fingers)):
        if fg in (1, 5) and p % 12 in BLACK: f["black15"] += 1
        if fg == 4: f["weak4"] += 1
        if i:
            span = abs(p - pitches[i - 1]); a, b = sorted((fingers[i - 1], fg)); comf = COMF[(a, b)]
            if span > comf: f["comf_excess"] += span - comf
            if span > comf + 2: f["prac_excess"] += span - comf - 2
    return np.array([f[k] for k in FEATS])

def anchor(pitches, fingers, hand):
    i = len(pitches) - 1 if hand == "right" else 0
    return pitches[i], fingers[i]

def trans_feats(pp, pf, cp, cf, hand):
    pa, fa = anchor(pp, pf, hand); pb, fb = anchor(cp, cf, hand)
    f = dict.fromkeys(FEATS, 0.0); d = pb - pa; sgn = 1 if hand == "right" else -1
    nat = sgn * (POS[fb] - POS[fa]); shift = min(abs(d - nat), 8)
    if abs(d) > 12: shift = min(shift, 2)
    f["shift"] = shift
    if fa == fb and d != 0: f["same_change"] = 1
    if d == 0 and fa != fb: f["repeat_diff"] = 1
    cross = (d * (fb - fa) < 0) if hand == "right" else (d * (fb - fa) > 0)
    if cross and fa != fb:
        f["cross"] = 1
        if fa != 1 and fb != 1: f["cross_nt"] = 1
    return np.array([f[k] for k in FEATS])

def groups_of(notes, hand):
    by = {}
    for n in notes: by.setdefault(round(n.on, 3), []).append(n)
    cut = slice(5) if hand == "left" else slice(-5, None)   # MI conserva el bajo; MD la voz superior
    return [(t, sorted(v, key=lambda n: n.pitch)[cut]) for t, v in sorted(by.items())]

def wvec(w): return np.array([w[k] for k in FEATS])

def solve_hand(groups, hand, w, return_feats=False):
    if not groups: return [], np.zeros(len(FEATS))
    W = wvec(w)
    P = [[n.pitch for n in g[1]] for g in groups]
    S = [states(len(p), hand) for p in P]
    sf = [[state_feats(P[i], s) for s in S[i]] for i in range(len(P))]
    dp = [np.array([W @ f for f in sf[0]])]; bp = [None]
    for i in range(1, len(P)):
        cur = np.zeros(len(S[i])); back = np.zeros(len(S[i]), int)
        for b, sb in enumerate(S[i]):
            best, arg = 1e18, 0
            for a, sa in enumerate(S[i - 1]):
                c = dp[i - 1][a] + W @ trans_feats(P[i - 1], sa, P[i], sb, hand)
                if c < best: best, arg = c, a
            cur[b] = best + W @ sf[i][b]; back[b] = arg
        dp.append(cur); bp.append(back)
    j = int(dp[-1].argmin()); path = [j]
    for i in range(len(P) - 1, 0, -1): j = int(bp[i][j]); path.append(j)
    path = path[::-1]
    chosen = [S[i][path[i]] for i in range(len(P))]
    tot = sum_feats(P, chosen, hand)
    return chosen, tot

def sum_feats(P, chosen, hand):
    tot = np.zeros(len(FEATS))
    for i in range(len(P)):
        tot += state_feats(P[i], chosen[i])
        if i: tot += trans_feats(P[i - 1], chosen[i - 1], P[i], chosen[i], hand)
    return tot

def split_hands(info, rh_track=None, lh_track=None):
    ns = info["notes"]; tracks = sorted({n.track for n in ns})
    if rh_track is not None or lh_track is not None:
        return ([n for n in ns if n.track == rh_track] if rh_track is not None else [],
                [n for n in ns if n.track == lh_track] if lh_track is not None else [])
    if len(tracks) >= 2:
        m = {t: np.mean([n.pitch for n in ns if n.track == t]) for t in tracks}
        hi = max(tracks, key=lambda t: m[t]); lo = min(tracks, key=lambda t: m[t])
        # las pistas intermedias van a la mano de registro más cercano
        mid_p = (m[hi] + m[lo]) / 2
        right = {t for t in tracks if t == hi or (t != lo and m[t] >= mid_p)}
        return [n for n in ns if n.track in right], [n for n in ns if n.track not in right]
    return [n for n in ns if n.pitch >= 60], [n for n in ns if n.pitch < 60]

def pname(p): return f"{NOTE_NAMES[p % 12]}{p // 12 - 1}"

def solve(path, w, rh=None, lh=None):
    info = read_notes(path); R, L = split_hands(info, rh, lh); out = []; bb = info["bar_beats"]
    for hand, ns in (("right", R), ("left", L)):
        gs = groups_of(ns, hand); chosen, _ = solve_hand(gs, hand, w)
        for (t, notes), fingers in zip(gs, chosen):
            for n, fg in zip(notes, fingers):
                out.append(dict(measure=int(t // bb) + 1, beat=round(t % bb, 3), hand=hand, note=pname(n.pitch),
                                pitch=n.pitch, fingering=int(fg)))
    out.sort(key=lambda r: (r["measure"], r["beat"], r["hand"], r["pitch"]))
    return dict(midi_file=os.path.basename(path), bpm=info["bpm"], time_signature=f"{info['ts'][0]}/{info['ts'][1]}",
                measures=max((r["measure"] for r in out), default=0), notes=out)

def load_gold(jpath):
    d = json.load(open(jpath)); mp = d["midi_file"]
    mp = mp if os.path.isabs(mp) else os.path.join(os.path.dirname(os.path.abspath(jpath)), mp)
    info = read_notes(mp); bb = info["bar_beats"]
    gold = {(r["hand"], r["pitch"], round((r["measure"] - 1) * bb + r["beat"], 3)): r["fingering"] for r in d["notes"] if r.get("fingering")}
    return info, gold

def train(files, out, epochs=30, lr=0.05):
    w = dict(W0); data = []
    for f in files:
        info, gold = load_gold(f); R, L = split_hands(info)
        for hand, ns in (("right", R), ("left", L)):
            gs = groups_of(ns, hand)
            if gs and all((hand, n.pitch, t) in gold for t, g in gs for n in g): data.append((gs, hand, gold))
    if not data: die("sin referencias utilizables (el JSON debe cubrir todas las notas de una mano)")
    def agree(w):
        ok = tot = 0
        for gs, hand, gold in data:
            ch, _ = solve_hand(gs, hand, w)
            for (t, notes), fs in zip(gs, ch):
                for n, fg in zip(notes, fs): ok += fg == gold[(hand, n.pitch, t)]; tot += 1
        return ok / max(tot, 1)
    a0 = agree(w)
    for ep in range(epochs):
        for gs, hand, gold in data:
            P = [[n.pitch for n in g[1]] for g in gs]
            gold_ch = [tuple(gold[(hand, n.pitch, t)] for n in notes) for t, notes in gs]
            pred, fp = solve_hand(gs, hand, w); fg = sum_feats(P, gold_ch, hand)
            for k, name in enumerate(FEATS): w[name] = max(0.0, w[name] + lr * (fp[k] - fg[k]))
    a1 = agree(w)
    json.dump(w, open(out, "w"), indent=1)
    print(f"acuerdo con la referencia: {a0:.3f} → {a1:.3f}  → {out}")
    return w, a0, a1

def selftest():
    import tempfile, random
    from mu_core import Note, write_notes
    w = dict(W0)
    # 1) exactitud: DP == fuerza bruta en un pasaje corto con una tecla negra
    ps = [60, 62, 64, 65, 67, 70, 72]; gs = [(float(i), [Note(float(i), .5, p)]) for i, p in enumerate(ps)]
    ch, tot = solve_hand(gs, "right", w); cdp = wvec(w) @ tot
    P = [[p] for p in ps]; best = 1e18
    for f in itertools.product(range(1, 6), repeat=len(ps)):
        c = wvec(w) @ sum_feats(P, [(x,) for x in f], "right"); best = min(best, c)
    assert abs(cdp - best) < 1e-9, f"DP no exacto: {cdp} vs {best}"
    # 2) escala de Do mayor, 2 octavas: debe cruzar el pulgar y no usar saltos imposibles
    sc = [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83, 84]
    d = tempfile.mkdtemp(); f = os.path.join(d, "esc.mid")
    write_notes(f, [[Note(i * .5, .45, p) for i, p in enumerate(sc)]])
    res = solve(f, w); fs = [r["fingering"] for r in res["notes"] if r["hand"] == "right"]
    assert fs[0] == 1 and fs.count(1) >= 2, f"escala sin cruce de pulgar: {fs}"
    assert all(abs(fs[i + 1] - fs[i]) <= 3 or fs[i + 1] == 1 or fs[i] == 1 for i in range(len(fs) - 1)), fs
    # 3) aprendizaje: referencias generadas con otros pesos (el '4º dedo' casi prohibido, cruce barato)
    wt = dict(W0, weak4=3.0, cross=0.3); rnd = random.Random(1); gold_files = []
    for k in range(4):
        mf = os.path.join(d, f"g{k}.mid"); ps = [60]
        for _ in range(26): ps.append(max(55, min(84, ps[-1] + rnd.choice([-2, -1, 1, 2, 2, 3, -3, 5]))))
        write_notes(mf, [[Note(i * .5, .45, p) for i, p in enumerate(ps)]])
        jr = solve(mf, wt); jf = os.path.join(d, f"g{k}.json"); json.dump(jr, open(jf, "w")); gold_files.append(jf)
    _, a0, a1 = train(gold_files, os.path.join(d, "w.json"), epochs=25)
    assert a1 >= a0 and a1 > 0.8, f"el perceptrón no aprende ({a0}→{a1})"
    print(f"selftest OK: DP == fuerza bruta, escala con cruce {fs[:9]}…, perceptrón {a0:.2f}→{a1:.2f}")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("solve"); s.add_argument("midi"); s.add_argument("--weights"); s.add_argument("--json")
    s.add_argument("--rh-track", type=int); s.add_argument("--lh-track", type=int)
    t = sp.add_parser("train"); t.add_argument("gold", nargs="+"); t.add_argument("-o", "--out", required=True)
    t.add_argument("--epochs", type=int, default=30)
    sp.add_parser("selftest")
    a = ap.parse_args()
    if a.cmd == "solve":
        w = dict(W0);
        if a.weights: w.update(json.load(open(a.weights)))
        r = solve(a.midi, w, a.rh_track, a.lh_track)
        if a.json: json.dump(r, open(a.json, "w"), indent=1); print(f"{len(r['notes'])} notas → {a.json}")
        else:
            for x in r["notes"]: print(f"c{x['measure']:3d} b{x['beat']:5.2f} {x['hand'][0].upper()} {x['note']:<4} {x['fingering']}")
    elif a.cmd == "train": train(a.gold, a.out, a.epochs)
    else: selftest()

if __name__ == "__main__":
    main()
