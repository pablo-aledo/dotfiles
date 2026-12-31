#!/usr/bin/env python3
"""
variation_skeleton.py — Variation Skeleton: variar CONSERVANDO el esqueleto y
RE-ELABORANDO la superficie (versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
variation_engine.py aplica un catálogo FIJO de 15 operadores sin mirar la
estructura: no sabe qué notas son «el tema» y cuáles adorno. Una variación
clásica hace lo contrario: mantiene la reducción (línea estructural) y cambia
el adorno. Técnica:
  [1] score_layers.analyze_midi(with_tree=True) da el árbol de prolongación de
      la línea superior; sus niveles (level_of_note) definen la reducción. El
      esqueleto a --keep = notas con nivel ≤ k (k entero «L3», o fracción de
      notas de la melodía, p. ej. 0.35). Si el árbol no existe (<4 notas) se
      usa una reducción propia por peso estructural métrico+armónico+duración.
  [2] Entre notas estructurales consecutivas a→b se muestrean ELABORACIONES
      (paso, bordadura, apoyatura, arpegio, escapada, retardo, repetición) con
      una gramática probabilística: frecuencias de cada figura OBSERVADAS en
      las notas no estructurales del propio tema (clasificador por tríadas de
      alturas) mezcladas con un prior (pseudo-cuentas); ritmo muestreado de las
      duraciones del tema + prior, alineado a pulsos; sesgo a tonos de acorde
      en tiempo fuerte y a llegar a b con paso/salto corto.
  [3] SESGO DE DISTANCIA: --novelty ν∈[0,1] es la distancia objetivo a la
      melodía original. Por hueco se generan K candidatos (+ el hueco original)
      y se elige el que deja la distancia ACUMULADA más cerca de ν (control
      por realimentación), con la verosimilitud de la gramática como desempate.
  [4] Distancia propia: edición (Levenshtein con sustitución graduada) sobre
      tokens (intervalo, log2 razón de IOI), normalizada 0-1 por la longitud
      mayor. Identidad de esqueleto = fracción de notas estructurales
      (onset, altura) presentes en la variación; además, con --reanalyze, la
      fracción RECUPERADA por un nuevo análisis de la variación.

Modos de uso
  vary      in.mid -o salida.mid [--n 4] [--seed 1] [--keep 0.35] [--novelty 0.5]
  ladder    in.mid|--synthetic [--targets 0.1,0.2,...,0.8] [--seeds 3] [--keep 0.35]
            [--reanalyze] [-o prefijo]
  dimension in.mid --dim ritmo|armonia|registro -o salida.mid [--amount 0.5] [--seed 1]
  selftest
Importable: load_theme, skeleton_of, learn_grammar, vary_theme, distance.
Solo numpy + mido (vía mu_core/score_layers).

Limitaciones honestas
  · La distancia ignora el REGISTRO absoluto (una transposición o un
    desplazamiento de octava mide 0) y no ve la armonía; por eso `dimension
    registro` se verifica con otras medidas.
  · Las elaboraciones son monofónicas sobre la línea superior; el
    acompañamiento se conserva tal cual (salvo `dimension armonia`). No se
    garantiza consonancia con el acorde en las notas no estructurales.
  · El árbol (CKY) solo usa las ~100 notas de mayor peso (--max-tree-notes);
    el nivel k es profundidad del árbol, no «importancia» perceptiva.
  · La distancia alcanzable tiene techo (<1) porque las notas estructurales y
    los límites de hueco se conservan; `ladder` informa de lo realmente medido.
"""
import argparse, bisect, math, os, random, sys, tempfile
import numpy as np
import score_layers as SL
from mu_core import write_notes, Note as MNote, die

LABELS = ["paso", "bordadura", "arpegio", "apoyatura", "escapada", "retardo", "repeticion", "otra"]
PRIOR = {"paso": .35, "bordadura": .12, "arpegio": .15, "apoyatura": .06, "escapada": .04,
         "retardo": .04, "repeticion": .15, "otra": .09}
DGRID = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0]
DPRIOR = [.05, .30, .05, .30, .10, .12, .04, .04]

# ════════════════════════════════════════════════════════════════════════════
#  Carga, tonalidad, esqueleto
# ════════════════════════════════════════════════════════════════════════════
class Theme:
    pass

def _scale_grid(tonic, mode):
    sc = [0, 2, 3, 5, 7, 8, 11] if mode else [0, 2, 4, 5, 7, 9, 11]
    return [p for p in range(0, 128) if (p - tonic) % 12 in sc]

def theme_from_layers(L):
    th = Theme()
    th.L = L
    th.meter = L["_meter"]
    roles = SL.split_roles(L["_notes"])
    th.mel = roles["melody"]
    th.acc = roles["bass"] + roles["harmony"]
    k = max(L["keys"], key=lambda x: x["bar_to"] - x["bar_from"])
    ton = None
    for nm_list in (getattr(SL, "NOTE_S", []), getattr(SL, "NOTE_F", [])):
        if k["tonic"] in nm_list: ton = nm_list.index(k["tonic"])
    th.tonic = ton if ton is not None else 0
    th.mode = 1 if k["mode"] == "minor" else 0
    th.grid = _scale_grid(th.tonic, th.mode)
    segs = []
    for c, st in zip(L["chords"], L["_states"]):
        if st < SL.NCH:
            r, q = divmod(st, SL.NQ)
            segs.append((c["start"], c["end"], {(r + iv) % 12 for iv in SL.QPCS[q]}))
    th.chords = segs
    th.tree = L.get("tree")
    return th

def load_theme(path, max_tree_notes=100):
    return theme_from_layers(SL.analyze_midi(path, with_tree=True, max_tree_notes=max_tree_notes))

def theme_from_notes(notes, max_tree_notes=100, meter_override=(4, 4)):
    notes = [SL.Note(n.pitch, n.on, n.on + n.dur, n.vel, n.ch, n.track) for n in notes]
    return theme_from_layers(SL.analyze_notes(notes, with_tree=True, max_tree_notes=max_tree_notes,
                                              meter_override=meter_override))

def chord_pcs_at(th, beat):
    for (a, b, pcs) in th.chords:
        if a - 1e-9 <= beat < b - 1e-9: return pcs
    return None

def own_levels(th):
    """Reducción propia (si no hay árbol): peso métrico × duración × tono de acorde; niveles por rango."""
    mel = th.mel; n = len(mel)
    w = []
    for i, m in enumerate(mel):
        pcs = chord_pcs_at(th, m.start)
        ct = 1.0 if (pcs is None or m.pitch % 12 in pcs) else 0.45
        w.append((0.5 + 0.5 * th.meter.metric_weight(m.start)) * (0.4 + 0.6 * min(m.dur, 2.0) / 2.0) * ct)
    order = sorted(range(1, n - 1), key=lambda i: -w[i])
    lv = {0: 0, n - 1: 0}
    for r, i in enumerate(order): lv[i] = 1 + int(8 * r / max(1, len(order)))
    cum = [int(sum(1 for v in lv.values() if v <= L)) for L in range(max(lv.values()) + 1)]
    return {"level_of_note": {str(k): v for k, v in lv.items()}, "cumulative_notes": cum, "max_level": len(cum) - 1}

def skeleton_of(th, keep=0.35):
    """-> (índices estructurales ordenados, nivel k, 'arbol'|'propio')"""
    tree, src = th.tree, "arbol"
    if tree is None or len(th.mel) < 4:
        tree, src = own_levels(th), "propio"
    n = len(th.mel); lv = {int(k): v for k, v in tree["level_of_note"].items()}
    cum = tree["cumulative_notes"]
    if isinstance(keep, str) and keep.upper().startswith("L"): k = int(keep[1:])
    else:
        f = float(keep)
        if f >= 1.0 and float(f).is_integer() and isinstance(keep, int): k = int(f)
        else:
            k = next((L for L, c in enumerate(cum) if c / n >= f), len(cum) - 1)
    k = max(0, min(k, len(cum) - 1))
    idx = sorted(i for i, v in lv.items() if v <= k)
    if n - 1 not in idx: idx.append(n - 1)
    if 0 not in idx: idx.insert(0, 0)
    return sorted(set(idx)), k, src

# ════════════════════════════════════════════════════════════════════════════
#  Distancia de edición sobre intervalos + razón de duración
# ════════════════════════════════════════════════════════════════════════════
def tokens(seq):
    """seq: [(onset, dur, pitch)] → tokens (Δaltura, log2 razón de IOI) de la 2.ª nota en adelante."""
    ioi = [(seq[i + 1][0] - seq[i][0]) if i + 1 < len(seq) else seq[i][1] for i in range(len(seq))]
    return [(seq[i][2] - seq[i - 1][2], math.log2(max(ioi[i], 1e-3) / max(ioi[i - 1], 1e-3))) for i in range(1, len(seq))]

def _sub(x, y):
    if abs(x[0] - y[0]) < 1e-9 and abs(x[1] - y[1]) < 1e-6: return 0.0
    return 0.6 * min(1.0, abs(x[0] - y[0]) / 7.0) + 0.4 * min(1.0, abs(x[1] - y[1]) / 2.0) + 0.05

def edit_cost(a, b):
    n, m = len(a), len(b)
    prev = [float(j) for j in range(m + 1)]
    for i in range(1, n + 1):
        cur = [float(i)] + [0.0] * m
        for j in range(1, m + 1):
            cur[j] = min(prev[j] + 1.0, cur[j - 1] + 1.0, prev[j - 1] + min(1.0, _sub(a[i - 1], b[j - 1])))
        prev = cur
    return prev[m]

def distance(seq_a, seq_b):
    """Distancia normalizada 0-1 entre dos melodías [(onset, dur, pitch)]."""
    ta, tb = tokens(seq_a), tokens(seq_b)
    L = max(len(ta), len(tb))
    return edit_cost(ta, tb) / L if L else 0.0

def skeleton_identity(skel, var, tol=0.02):
    """fracción de notas estructurales (onset, altura) presentes en la variación"""
    if not skel: return 1.0
    ok = sum(1 for (o, d, p) in skel if any(abs(o - o2) <= tol and p == p2 for (o2, d2, p2) in var))
    return ok / len(skel)

# ════════════════════════════════════════════════════════════════════════════
#  Gramática de elaboración
# ════════════════════════════════════════════════════════════════════════════
def classify(prev, cur, nxt):
    if cur == prev:
        return "retardo" if (nxt is not None and -2 <= nxt - cur < 0) else "repeticion"
    if nxt is None: return "otra"
    d1, d2 = cur - prev, nxt - cur
    if abs(d1) <= 2 and abs(d2) <= 2 and d1 * d2 > 0: return "paso"
    if nxt == prev and abs(d1) <= 2: return "bordadura"
    if abs(d1) >= 3 and abs(d2) <= 2 and d1 * d2 < 0: return "apoyatura"
    if abs(d1) <= 2 and abs(d2) >= 3 and d1 * d2 < 0: return "escapada"
    if abs(d1) >= 3: return "arpegio"
    return "otra"

class Grammar:
    pass

def learn_grammar(th, skel_idx, alpha=6.0, alpha_d=4.0):
    mel = th.mel; S = set(skel_idx)
    cnt = {l: 0.0 for l in LABELS}
    for i in range(1, len(mel) - 1):
        if i in S: continue
        cnt[classify(mel[i - 1].pitch, mel[i].pitch, mel[i + 1].pitch)] += 1
    g = Grammar(); g.observed = dict(cnt); g.n_obs = int(sum(cnt.values()))
    tot = sum(cnt.values())
    g.p = {l: (cnt[l] + alpha * PRIOR[l]) / (tot + alpha) for l in LABELS}
    dc = np.zeros(len(DGRID))
    for i, m in enumerate(mel):
        ioi = (mel[i + 1].start - m.start) if i + 1 < len(mel) else m.dur
        dc[min(range(len(DGRID)), key=lambda j: abs(DGRID[j] - ioi))] += 1
    g.pd = (dc + alpha_d * np.array(DPRIOR)) / (dc.sum() + alpha_d)
    ratios = [m.dur / max(1e-3, (mel[i + 1].start - m.start)) for i, m in enumerate(mel[:-1])]
    g.art = float(np.clip(np.median(ratios) if ratios else 0.95, 0.5, 1.0))
    g.pmin, g.pmax = min(m.pitch for m in mel) - 4, max(m.pitch for m in mel) + 4
    return g

def _idx(grid, p): return min(bisect.bisect_left(grid, p), len(grid) - 1) if p in grid else min(range(max(0, bisect.bisect_left(grid, p) - 1), min(len(grid), bisect.bisect_left(grid, p) + 1)), key=lambda i: abs(grid[i] - p))

def _sstep(grid, p, n):
    return grid[max(0, min(len(grid) - 1, _idx(grid, p) + n))]

def sample_gap(th, g, rng, a, b, ta, G):
    """Elaboración de a→b (pitch a, pitch b) en un hueco de G pulsos que empieza en ta.
    -> ([(onset, dur, pitch)] incluyendo la nota a, logverosimilitud)"""
    grid = th.grid
    durs, rem, t, ll = [], G, 0.0, 0.0
    while rem > 1e-9:
        cand = [(d, w) for d, w in zip(DGRID, g.pd) if d <= rem + 1e-9]
        if not cand: durs[-1] += rem if durs else 0; break
        ws = [w * (2.0 if abs((t + d) % 1.0) < 1e-9 else 1.0) for d, w in cand]
        d = rng.choices([c[0] for c in cand], ws)[0]
        if 0 < rem - d < 0.25: d = rem
        durs.append(d); t += d; rem -= d
        ll += math.log(ws[[c[0] for c in cand].index(d)] / sum(ws)) if d in [c[0] for c in cand] else 0.0
    if not durs: durs = [G]
    out = [(ta, durs[0], a)]
    p, onset = a, ta + durs[0]
    pending = None
    for k, d in enumerate(durs[1:]):
        kleft = len(durs) - 2 - k
        D = _idx(grid, b) - _idx(grid, p)
        dirn = (1 if D > 0 else -1) if D != 0 else rng.choice((-1, 1))
        pcs = chord_pcs_at(th, onset)
        strong = th.meter.metric_weight(onset) >= 0.55
        cands = []
        for lab in LABELS:
            if lab == "paso": q = _sstep(grid, p, dirn)
            elif lab == "bordadura": q = _sstep(grid, p, rng.choice((-1, 1)))
            elif lab == "arpegio": q = _sstep(grid, p, dirn * rng.choice((2, 2, 3)))
            elif lab == "apoyatura":
                if kleft != 0: continue
                q = _sstep(grid, b, rng.choice((-1, 1)))
            elif lab == "escapada": q = _sstep(grid, p, -dirn)
            elif lab in ("retardo", "repeticion"): q = p
            else: q = _sstep(grid, p, rng.choice((-1, 1)))
            q = max(g.pmin, min(g.pmax, q))
            Dn = abs(_idx(grid, b) - _idx(grid, q))
            feas = 1.0 if Dn <= 2 * kleft + 2 else 0.02
            if kleft == 0 and Dn > 2: feas = min(feas, 0.05)
            w = g.p[lab] * feas
            if pcs is not None and strong and q % 12 in pcs: w *= 1.8
            if pending and pending[0] == q: w *= 3.0
            cands.append((lab, q, w))
        tw = sum(c[2] for c in cands)
        lab, q, w = rng.choices(cands, [c[2] for c in cands])[0]
        ll += math.log(w / tw)
        pending = (p,) if lab == "bordadura" else (_sstep(grid, q, -1),) if lab == "retardo" else None
        out.append((onset, d, q)); p = q; onset += d
    return out, ll

def vary_theme(th, g, skel_idx, rng, novelty=0.5, K=48):
    """-> variación [(onset, dur, pitch)] de la melodía (esqueleto conservado, huecos re-elaborados)."""
    mel = th.mel
    orig = [(m.start, m.dur, m.pitch) for m in mel]
    out, cum_cost, cum_o, cum_v = [], 0.0, 0, 0
    for a_i, b_i in zip(skel_idx, skel_idx[1:]):
        seg_o = orig[a_i:b_i + 1]
        ta, tb = orig[a_i][0], orig[b_i][0]
        G = tb - ta
        tok_o = tokens(seg_o)
        cands = [(seg_o[:-1], 0.0)]
        if G >= 0.5 - 1e-9:
            for _ in range(K):
                seq, ll = sample_gap(th, g, rng, orig[a_i][2], orig[b_i][2], ta, G)
                cands.append((seq, ll))
        best, bs = None, 1e9
        for seq, ll in cands:
            full = seq + [orig[b_i]]
            tk = tokens(full)
            cost = edit_cost(tok_o, tk)
            Dn = (cum_cost + cost) / max(1, max(cum_o + len(tok_o), cum_v + len(tk)))
            score = abs(Dn - novelty) - 0.003 * (ll / max(1, len(seq)))
            if score < bs: bs, best, bcost, btk = score, seq, cost, tk
        out += best
        cum_cost += bcost; cum_o += len(tok_o); cum_v += len(btk)
    out.append(orig[skel_idx[-1]])
    return out

def to_notes(seq, art):
    notes = []
    for i, (o, d, p) in enumerate(seq):
        notes.append(MNote(o, max(0.1, d * (art if i + 1 < len(seq) else 1.0)), int(p), 85))
    return notes

def acc_notes(th):
    return [MNote(n.start, n.dur, n.pitch, n.vel) for n in th.acc]

# ════════════════════════════════════════════════════════════════════════════
#  Escalera, dimensiones
# ════════════════════════════════════════════════════════════════════════════
def recovered_skeleton(th, var_seq, skel_seq, n_skel):
    """Re-analiza melodía variada + acompañamiento y mide qué fracción del esqueleto ORIGINAL
    aparece en la reducción de la variación con el mismo nº de notas."""
    notes = [SL.Note(p, o, o + d, 85, 0, 0) for (o, d, p) in var_seq] + \
            [SL.Note(n.pitch, n.start, n.end, n.vel, n.ch, n.track + 1) for n in th.acc]
    try:
        L = SL.analyze_notes(notes, with_tree=True, meter_override=(4, 4))
    except Exception:
        return float("nan")
    tr = L.get("tree")
    if tr is None: return float("nan")
    mel = SL.split_roles(L["_notes"])["melody"]
    lv = {int(k): v for k, v in tr["level_of_note"].items()}
    order = sorted(lv, key=lambda i: lv[i])
    keep = order[:max(2, n_skel)]
    red = [(mel[i].start, mel[i].dur, mel[i].pitch) for i in keep]
    return skeleton_identity(skel_seq, red)

def ladder(th, targets, seeds, keep, reanalyze=False, verbose=True):
    sk, k, src = skeleton_of(th, keep)
    g = learn_grammar(th, sk)
    orig = [(m.start, m.dur, m.pitch) for m in th.mel]
    skel_seq = [orig[i] for i in sk]
    rows = []
    for t in targets:
        ds, ids, recs = [], [], []
        for s in range(seeds):
            var = vary_theme(th, g, sk, random.Random(1000 * s + int(t * 100)), novelty=t)
            ds.append(distance(orig, var)); ids.append(skeleton_identity(skel_seq, var))
            if reanalyze: recs.append(recovered_skeleton(th, var, skel_seq, len(sk)))
        rows.append((t, float(np.mean(ds)), float(np.std(ds)), float(np.min(ids)), float(np.nanmean(recs)) if recs else float("nan"),
                     len(var)))
        if verbose:
            print(f"  objetivo {t:.2f} → distancia medida {rows[-1][1]:.3f} ± {rows[-1][2]:.3f} · esqueleto conservado (mín.) "
                  f"{rows[-1][3]*100:5.1f}% · notas {rows[-1][5]} (orig {len(orig)})"
                  + (f" · esqueleto recuperado por re-análisis {rows[-1][4]*100:5.1f}%" if reanalyze else ""))
    ceil = max(r[1] for r in rows)
    reach = [r for r in rows if r[0] <= ceil + 0.05]          # objetivos alcanzables (techo medido)
    mono = all(r2[1] >= r1[1] - 1e-9 for r1, r2 in zip(reach, reach[1:]))
    strict = sum(1 for r1, r2 in zip(reach, reach[1:]) if r2[1] > r1[1])
    if verbose:
        print(f"  techo de distancia medido {ceil:.3f}: {len(reach)}/{len(rows)} objetivos alcanzables; "
              f"los {len(rows)-len(reach)} restantes saturan (no verificados como monótonos)")
    info = dict(skeleton=len(sk), melody=len(orig), level=k, source=src, grammar=g)
    return rows, mono, strict, info

def synthetic_theme(seed=3):
    """Tema de 8 compases en Do mayor con esqueleto CONOCIDO (2 notas/compás, tonos de acorde) +
    elaboraciones muestreadas (50% paso, 30% bordadura, 20% arpegio) y bajo/acordes."""
    rng = random.Random(seed)
    sc = [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79]
    roots = [0, 5, 3, 4, 0, 3, 4, 0]      # I vi IV V I IV V I (grados 0-based: 0=I,5=vi,3=IV,4=V)
    rootpc = [0, 9, 5, 7, 0, 5, 7, 0]
    tri = [{0, 4, 7}, {9, 0, 4}, {5, 9, 0}, {7, 11, 2}, {0, 4, 7}, {5, 9, 0}, {7, 11, 2}, {0, 4, 7}]
    skel, mel, p = [], [], 67
    for b in range(8):
        for h in range(2):
            cands = [q for q in range(64, 80) if q % 12 in tri[b]]
            if b == 7 and h == 1: q = 72
            else: q = min(cands, key=lambda x: abs(x - p) + rng.random() * 3)
            skel.append((b * 4.0 + h * 2.0, q)); p = q
    truth = []
    for i, (t, q) in enumerate(skel):
        nxt = skel[i + 1][1] if i + 1 < len(skel) else q
        if i == len(skel) - 1:
            mel.append((t, 4.0 if False else 2.0, q)); truth.append(len(mel) - 1); continue
        truth.append(len(mel))
        r = rng.random(); dirn = 1 if nxt > q else -1
        if r < 0.5 and abs(nxt - q) > 2:   # paso(s)
            mid = [x for x in range(min(q, nxt) + 1, max(q, nxt)) if x % 12 in {0, 2, 4, 5, 7, 9, 11}]
            mid = mid[::dirn][:2] if dirn > 0 else mid[::-1][:2] if False else (mid if dirn > 0 else mid[::-1])[:2]
            ns = [q] + mid
        elif r < 0.8:                       # bordadura
            ns = [q, q + rng.choice((1, 2)) if (q + 1) % 12 in {0, 2, 4, 5, 7, 9, 11} else q + 2]
        else:                               # arpegio
            ns = [q, q + 4 * dirn if (q + 4 * dirn) % 12 in tri[i // 2] else q + 3 * dirn]
        dur = 2.0 / len(ns)
        for k, x in enumerate(ns): mel.append((t + k * dur, dur, x))
    notes = [MNote(o, d * 0.95, p_, 85, 0, 0) for (o, d, p_) in mel]
    bass = [MNote(b * 4.0, 4.0, 36 + rootpc[b], 70, 1, 1) for b in range(8)]
    chords = [MNote(b * 4.0, 4.0, 48 + (pc - 48) % 12, 55, 2, 2) for b in range(8) for pc in sorted(tri[b])]
    return notes, bass, chords, truth

def ode_to_joy():
    """«Oda a la alegría» (Beethoven, dominio público), 16 compases, melodía + bajo."""
    E, F, G, D, C = 64, 65, 67, 62, 60
    bars = [[(E, 1), (E, 1), (F, 1), (G, 1)], [(G, 1), (F, 1), (E, 1), (D, 1)], [(C, 1), (C, 1), (D, 1), (E, 1)], [(E, 1.5), (D, .5), (D, 2)],
            [(E, 1), (E, 1), (F, 1), (G, 1)], [(G, 1), (F, 1), (E, 1), (D, 1)], [(C, 1), (C, 1), (D, 1), (E, 1)], [(D, 1.5), (C, .5), (C, 2)]]
    notes, t = [], 0.0
    for b in bars:
        for (p, d) in b: notes.append(MNote(t, d * 0.95, p, 85, 0, 0)); t += d
    bass = [MNote(i * 4.0, 4.0, 36 if i % 2 == 0 else 43, 70, 1, 1) for i in range(8)]
    chords = [MNote(i * 4.0, 4.0, p, 55, 2, 2) for i in range(8) for p in ((48, 52, 55) if i % 2 == 0 else (50, 55, 59))]
    return notes + bass + chords

# dimensiones ---------------------------------------------------------------
def dim_ritmo(th, rng, amount):
    """Mismas alturas y orden; nuevas duraciones por compás (misma cantidad de notas por compás)."""
    g = learn_grammar(th, list(range(len(th.mel))))
    out = []
    bl = th.meter.lens[0] if len(th.meter.lens) else 4.0
    bars = {}
    for m in th.mel: bars.setdefault(th.meter.bar_of(m.start), []).append(m)
    for b, ms in sorted(bars.items()):
        start = float(th.meter.starts[b]); L = float(th.meter.lens[b])
        if len(ms) < 2 or rng.random() > 0.5 + amount / 2:
            out += [(m.start, m.dur, m.pitch) for m in ms]; continue
        n = len(ms)
        L, start = start + L - float(ms[0].start), float(ms[0].start)   # respeta silencio/anacrusa inicial
        ds, rem = [], L
        for i in range(n - 1):
            left = n - 1 - i
            ok = [(d, (1 - amount) * w + amount * q) for d, w, q in zip(DGRID, g.pd, DPRIOR) if rem - d >= 0.25 * left - 1e-9]
            d = rng.choices([x[0] for x in ok], [x[1] for x in ok])[0] if ok else 0.25
            ds.append(d); rem -= d
        ds.append(max(0.25, rem))
        t = start
        for m, d in zip(ms, ds): out.append((t, d * g.art, m.pitch)); t += d
    return out

def dim_registro(th, rng, amount):
    """Mismos ataques y clases de altura; octava desplazada por compás con prob. amount."""
    out, bars = [], {}
    for m in th.mel: bars.setdefault(th.meter.bar_of(m.start), []).append(m)
    for b, ms in sorted(bars.items()):
        sh = rng.choice((-12, 12)) if rng.random() < amount else 0
        out += [(m.start, m.dur, m.pitch + sh) for m in ms]
    return out

def dim_armonia(th, rng, amount):
    """Melodía intacta; acompañamiento re-armonizado: acorde sustituto compatible con la melodía."""
    notes_acc, changed, tot = [], 0, 0
    mel = th.mel
    tri = []
    for r in range(12):
        tri.append((r, {r, (r + 4) % 12, (r + 7) % 12})); tri.append((r, {r, (r + 3) % 12, (r + 7) % 12}))
    scale = {p % 12 for p in th.grid}
    diat = [(r, s) for r, s in tri if s <= scale]
    for c, st in zip(th.L["chords"], th.L["_states"]):
        a, b = c["start"], c["end"]
        if st >= SL.NCH or b - a < 0.5: continue
        tot += 1
        ms = [m for m in mel if a - 1e-9 <= m.start < b - 1e-9]
        r0, q0 = divmod(st, SL.NQ)
        cur = {(r0 + iv) % 12 for iv in SL.QPCS[q0]}
        def fit(s): return sum(m.dur for m in ms if m.pitch % 12 in s) / max(1e-9, sum(m.dur for m in ms))
        use, root = cur, r0
        if rng.random() < amount and ms:
            opts = [(r, s) for r, s in diat if s != cur and fit(s) >= fit(cur) - 0.15]
            if opts:
                root, use = rng.choice(opts); changed += 1
        pcs = sorted(use)
        notes_acc.append(MNote(a, b - a, 36 + root % 12 + (12 if root % 12 < 4 else 0) - 12 * 0, 70))
        for pc in pcs: notes_acc.append(MNote(a, b - a, 48 + (pc - 48) % 12, 50))
    return notes_acc, changed, tot

# ════════════════════════════════════════════════════════════════════════════
#  CLI
# ════════════════════════════════════════════════════════════════════════════
def _keep(s):
    try: return int(s) if s.isdigit() else float(s)
    except ValueError: return s

def cmd_vary(a):
    th = load_theme(a.input, a.max_tree_notes)
    sk, k, src = skeleton_of(th, _keep(a.keep))
    g = learn_grammar(th, sk)
    orig = [(m.start, m.dur, m.pitch) for m in th.mel]
    skel_seq = [orig[i] for i in sk]
    print(f"{a.input}: melodía {len(orig)} notas · esqueleto {len(sk)} (nivel {k}, {src}) · "
          f"figuras observadas {g.n_obs}: " + ", ".join(f"{l}={g.observed[l]:.0f}" for l in LABELS if g.observed[l]))
    base, ext = os.path.splitext(a.out)
    for i in range(a.n):
        var = vary_theme(th, g, sk, random.Random(a.seed * 100 + i), a.novelty)
        path = a.out if a.n == 1 else f"{base}_{i+1:02d}{ext or '.mid'}"
        write_notes(path, [to_notes(var, g.art), acc_notes(th)], names=["melodia", "acompanamiento"])
        print(f"  {path}: distancia {distance(orig, var):.3f} (objetivo {a.novelty}) · esqueleto conservado "
              f"{skeleton_identity(skel_seq, var)*100:.0f}% · notas {len(var)}")
    return 0

def cmd_ladder(a):
    if a.synthetic or not a.input:
        n, b, c, _ = synthetic_theme()
        th = theme_from_notes(n + b + c)
    else:
        th = load_theme(a.input, a.max_tree_notes)
    targets = [float(x) for x in a.targets.split(",")]
    rows, mono, strict, info = ladder(th, targets, a.seeds, _keep(a.keep), a.reanalyze)
    print(f"  monotonía de la escalera: {'sí' if mono else 'NO'} ({strict}/{len(rows)-1} pasos estrictamente crecientes)")
    return 0 if mono else 2

def cmd_dimension(a):
    th = load_theme(a.input, a.max_tree_notes); rng = random.Random(a.seed)
    orig = [(m.start, m.dur, m.pitch) for m in th.mel]
    if a.dim == "armonia":
        acc, ch, tot = dim_armonia(th, rng, a.amount)
        write_notes(a.out, [[MNote(m.start, m.dur, m.pitch, 85) for m in th.mel], acc], names=["melodia", "acompanamiento"])
        print(f"{a.out}: melodía intacta; acordes sustituidos {ch}/{tot}")
        return 0
    var = (dim_ritmo if a.dim == "ritmo" else dim_registro)(th, rng, a.amount)
    write_notes(a.out, [to_notes(var, 0.95), acc_notes(th)], names=["melodia", "acompanamiento"])
    same_p = [p for _, _, p in orig] == [p for _, _, p in var]
    same_pc = [p % 12 for _, _, p in orig] == [p % 12 for _, _, p in var]
    same_on = all(abs(o1 - o2) < 1e-6 for (o1, _, _), (o2, _, _) in zip(orig, var))
    print(f"{a.out}: dimensión {a.dim} · alturas idénticas {same_p} · clases de altura idénticas {same_pc} · "
          f"ataques idénticos {same_on} · distancia {distance(orig, var):.3f}")
    return 0

def cmd_selftest(a):
    fails = []
    def check(c, m):
        print(f"  [{'OK' if c else 'FALLO'}] {m}")
        if not c: fails.append(m)
    # distancia: propiedades básicas
    s1 = [(i * 1.0, 1.0, 60 + (i * 3) % 7) for i in range(12)]
    s2 = [(o, d, p + 5) for o, d, p in s1]
    s3 = [(i * 0.5, 0.5, 60 + (i * 5) % 9) for i in range(20)]
    check(distance(s1, s1) == 0 and abs(distance(s1, s2)) < 1e-12, "distancia: d(x,x)=0 e invariante a transposición")
    check(abs(distance(s1, s3) - distance(s3, s1)) < 1e-9 and 0 < distance(s1, s3) <= 1, f"distancia simétrica y en (0,1]: {distance(s1, s3):.3f}")
    # tema sintético con esqueleto conocido
    n, b, c, truth = synthetic_theme()
    th = theme_from_notes(n + b + c)
    mel_on = [(m.start, m.pitch) for m in th.mel]
    check(len(th.mel) == len(n), f"melodía separada del acompañamiento ({len(th.mel)} notas)")
    sk, k, src = skeleton_of(th, 0.2)
    true_set = {(round(n[i].on, 3), n[i].pitch) for i in truth}
    got = {(round(th.mel[i].start, 3), th.mel[i].pitch) for i in sk}
    rec = len(true_set & got) / len(true_set); prec = len(true_set & got) / len(got)
    print(f"  tema sintético: {len(th.mel)} notas, esqueleto verdadero {len(true_set)}; reducción ({src}, nivel {k}) conserva {len(sk)} → "
          f"recall del esqueleto verdadero {rec*100:.0f}%, precisión {prec*100:.0f}%")
    g = learn_grammar(th, sk)
    tot = sum(g.observed.values())
    print("  gramática aprendida (observado→mezcla con prior): " + ", ".join(f"{l} {g.observed[l]:.0f}→{g.p[l]:.2f}" for l in LABELS))
    targets = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
    print("  escalera sobre el tema sintético (3 semillas):")
    rows, mono, strict, info = ladder(th, targets, 3, 0.2, reanalyze=True)
    check(mono, f"distancia medida crece monótonamente con el objetivo en el tramo alcanzable ({strict} pasos estrictos)")
    check(min(r[3] for r in rows) >= 0.999, "esqueleto conservado 100% en todas las variaciones")
    check(max(r[1] for r in rows) > rows[0][1] + 0.1, f"rango alcanzado {rows[0][1]:.3f} → {max(r[1] for r in rows):.3f}")
    # tema real (Oda a la alegría)
    notes = ode_to_joy()
    th2 = theme_from_notes(notes)
    sk2, k2, src2 = skeleton_of(th2, 0.5)
    print(f"  «Oda a la alegría» (melodía {len(th2.mel)} notas, esqueleto {len(sk2)}, nivel {k2}, {src2}); no hay .mid en el directorio")
    rows2, mono2, strict2, _ = ladder(th2, targets[:6], 3, 0.5, reanalyze=True)
    check(mono2, f"escalera monótona también en el tema real (tramo alcanzable, {strict2} pasos estrictos)")
    check(min(r[3] for r in rows2) >= 0.999, "esqueleto conservado 100% en el tema real")
    # E/S y comandos
    tmp = tempfile.mkdtemp(); src_mid = os.path.join(tmp, "t.mid")
    write_notes(src_mid, [n, b, c])
    class A: pass
    aa = A(); aa.input, aa.out, aa.n, aa.seed, aa.keep, aa.novelty, aa.max_tree_notes = src_mid, os.path.join(tmp, "v.mid"), 2, 1, "0.35", 0.5, 100
    cmd_vary(aa)
    from mu_core import read_notes
    check(len(read_notes(os.path.join(tmp, "v_01.mid"))["notes"]) > len(b), "vary escribe MIDIs con melodía y acompañamiento")
    for dim in ("ritmo", "registro", "armonia"):
        d = A(); d.input, d.dim, d.out, d.amount, d.seed, d.max_tree_notes = src_mid, dim, os.path.join(tmp, f"d_{dim}.mid"), 0.6, 2, 100
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): cmd_dimension(d)
        print("   ", buf.getvalue().strip())
        o = buf.getvalue()
        if dim == "ritmo": check("alturas idénticas True" in o and "ataques idénticos False" in o, "dimension ritmo: alturas intactas, ataques cambiados")
        if dim == "registro": check("clases de altura idénticas True" in o and "ataques idénticos True" in o, "dimension registro: clases de altura y ataques intactos")
        if dim == "armonia":
            mel_out = [x for x in read_notes(d.out)["notes"] if x.track == 1]
            check(len(mel_out) == len(n), "dimension armonia: melodía intacta (mismo nº de notas)")
    print(f"selftest: {'APROBADO' if not fails else 'FALLOS: ' + str(len(fails))}")
    return 1 if fails else 0

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("vary"); p.add_argument("input"); p.add_argument("-o", "--out", required=True)
    p.add_argument("--n", type=int, default=1); p.add_argument("--seed", type=int, default=1)
    p.add_argument("--keep", default="0.35"); p.add_argument("--novelty", type=float, default=0.5)
    p.add_argument("--max-tree-notes", type=int, default=100)
    p = sp.add_parser("ladder"); p.add_argument("input", nargs="?"); p.add_argument("--synthetic", action="store_true")
    p.add_argument("--targets", default="0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8"); p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--keep", default="0.35"); p.add_argument("--reanalyze", action="store_true")
    p.add_argument("--max-tree-notes", type=int, default=100)
    p = sp.add_parser("dimension"); p.add_argument("input"); p.add_argument("--dim", choices=("ritmo", "armonia", "registro"), required=True)
    p.add_argument("-o", "--out", required=True); p.add_argument("--amount", type=float, default=0.5)
    p.add_argument("--seed", type=int, default=1); p.add_argument("--max-tree-notes", type=int, default=100)
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    return {"vary": cmd_vary, "ladder": cmd_ladder, "dimension": cmd_dimension, "selftest": cmd_selftest}[a.cmd](a)

if __name__ == "__main__":
    sys.exit(main())
