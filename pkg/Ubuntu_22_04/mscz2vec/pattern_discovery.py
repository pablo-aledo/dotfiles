#!/usr/bin/env python3
"""
pattern_discovery.py — Pattern Discovery: descubrimiento de patrones por conjuntos de
puntos (SIA/SIATEC con tolerancia + cobertura MDL tipo COSIATEC)
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
harvester, leitmotif_analyst y grammar_sampler detectan repetición con Re-Pair
sobre una secuencia lineal de tokens: solo ve igualdad EXACTA, secuencial y de
una voz. La música repite con transposición, con notas añadidas u omitidas y en
textura polifónica. Aquí cada nota es un PUNTO (onset, altura) y un patrón es
un subconjunto de puntos que reaparece trasladado por un vector (dt, dp):
  [1] SIA        todos los vectores entre pares de puntos; para cada vector v,
                 el MTP (patrón trasladable máximo) = puntos p con p+v en D.
  [2] CORTE      cada MTP se parte en tramos compactos (huecos > --max-gap
                 pulsos) para obtener motivos y no «media pieza».
  [3] SIATEC     ocurrencias de cada patrón = traslaciones con ≥ --tol de sus
                 puntos presentes (tol<1 tolera ornamentos y notas omitidas).
  [4] MDL        ganancia = números ahorrados al codificar la pieza como
                 patrón + traslaciones frente a listar los puntos.
  [5] COBERTURA  selección voraz: se elige el patrón de más ganancia, se
                 retiran sus puntos y se repite (COSIATEC): la lista final es
                 un conjunto NO redundante de ideas que EXPLICAN la pieza.
Invariante a transposición, tolerante a variación, polifónico, sin umbrales
de similitud arbitrarios (decide la compresión).
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  find      obra.mid [--min-notes 5] [--tol 0.8] [--top 10] [--json F] [--midi-dir D]
  selftest
Opciones comunes: --grid 0.25 (pulsos) · --max-gap 2.0 · --track N · --melody
(solo línea superior) · --max-points 2500
Salida: tabla por consola; rc 0 ok, 1 error de uso.
"""
import argparse, json, os, sys
import numpy as np
from mu_core import read_notes, write_notes, skyline, Note, die, NOTE_NAMES

K = 4096  # t*K + p  (p real en 0..127: los vectores nunca alias­ean con puntos reales)

def to_points(notes, grid):
    seen = {}
    for n in notes:
        t = int(round(n.on / grid)); seen.setdefault((t, n.pitch), n)
    keys = sorted(seen)
    pts = np.array(keys, dtype=np.int64)
    return pts, [seen[k] for k in keys]

def mtps(pts, max_vec_pairs=6_000_000):
    """SIA: dict vector(dt,dp) -> array de índices fuente. Solo dt>0 (traslación hacia delante)."""
    n = len(pts); groups = {}
    T, P = pts[:, 0], pts[:, 1]
    chunk = max(1, max_vec_pairs // max(n, 1))
    allk, alli = [], []
    for s in range(0, n, chunk):
        e = min(n, s + chunk)
        dt = T[None, :] - T[s:e, None]; dp = P[None, :] - P[s:e, None]
        m = dt > 0
        ii, jj = np.nonzero(m)
        allk.append(dt[ii, jj] * K + dp[ii, jj]); alli.append(ii + s)
    keys = np.concatenate(allk); idx = np.concatenate(alli)
    order = np.argsort(keys, kind="stable"); keys, idx = keys[order], idx[order]
    cut = np.nonzero(np.diff(keys))[0] + 1
    for a, b in zip(np.r_[0, cut], np.r_[cut, len(keys)]):
        groups[int(keys[a])] = np.unique(idx[a:b])
    return groups

def split_compact(pts, idx, max_gap_t):
    """Parte un MTP en tramos cuyo hueco temporal consecutivo ≤ max_gap_t."""
    idx = np.asarray(sorted(idx, key=lambda i: (pts[i, 0], pts[i, 1])))
    out, cur = [], [idx[0]]
    for a, b in zip(idx[:-1], idx[1:]):
        if pts[b, 0] - pts[a, 0] > max_gap_t:
            out.append(cur); cur = []
        cur.append(b)
    out.append(cur)
    return out

def occurrences(pts, keysD, pat, tol, min_sep_t):
    """Traslaciones (dt,dp) con ≥tol de los puntos del patrón; incluye v=0 primero."""
    P = pts[pat]; p0 = P[0]
    cand = pts - p0                                  # trasladar p0 sobre cada punto de D
    cand_keys = cand[:, 0] * K + cand[:, 1]
    pk = P[:, 0] * K + P[:, 1]
    M = pk[None, :] + cand_keys[:, None]
    present = np.isin(M, keysD)
    frac = present.mean(axis=1)
    ok = np.nonzero(frac >= tol)[0]
    # quitar solapadas: preferir mayor frac y luego más cerca del origen
    ok = sorted(ok, key=lambda c: (-frac[c], abs(cand[c, 0])))
    taken, res = [], []
    for c in ok:
        t0 = pts[c, 0]
        if all(abs(t0 - tt) >= min_sep_t for tt in taken):
            taken.append(t0); res.append((int(cand[c, 0]), int(cand[c, 1]), float(frac[c]), present[c]))
    res.sort(key=lambda r: r[0])
    return res, P, pk

def discover(notes, grid=0.25, min_notes=5, tol=0.8, max_gap=2.0, top=10, max_candidates=600):
    pts, nl = to_points(notes, grid)
    if len(pts) < min_notes * 2: return [], pts, nl
    keysD = np.sort(pts[:, 0] * K + pts[:, 1])
    groups = mtps(pts)
    cands, seen = [], set()
    for key, idx in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if len(idx) < min_notes: break
        for part in split_compact(pts, idx, int(round(max_gap / grid))):
            if len(part) < min_notes: continue
            sig = tuple(part)
            if sig in seen: continue
            seen.add(sig); cands.append(part)
        if len(cands) >= max_candidates * 3: break
    scored = []
    for pat in cands:
        span_t = pts[pat[-1], 0] - pts[pat[0], 0] + 1
        occ, P, pk = occurrences(pts, keysD, pat, tol, max(1, int(span_t * 0.6)))
        if len(occ) < 2: continue
        covered = set()
        for dt, dp, fr, pres in occ:
            tk = (P[:, 0] + dt) * K + (P[:, 1] + dp)
            for k, ok in zip(tk, pres):
                if ok: covered.add(int(k))
        gain = 2 * len(covered) - (2 * len(pat) + 2 * (len(occ) - 1))
        scored.append(dict(pat=pat, occ=occ, covered=covered, gain=gain, P=P))
    scored.sort(key=lambda s: -s["gain"])
    scored = scored[:max_candidates]
    chosen, used = [], set()
    for _ in range(top):
        best, bg = None, 0
        for s in scored:
            newc = s["covered"] - used
            g = 2 * len(newc) - (2 * len(s["pat"]) + 2 * (len(s["occ"]) - 1))
            if g > bg: best, bg = s, g
        if best is None: break
        used |= best["covered"]
        chosen.append(dict(best, gain=bg)); scored.remove(best)
    return chosen, pts, nl

def describe(chosen, pts, nl, grid, bar_beats, total_pts):
    rows = []
    for i, s in enumerate(chosen, 1):
        P = s["P"]; t0 = P[0, 0]
        occs = []
        for dt, dp, fr, _ in s["occ"]:
            beat = (t0 + dt) * grid; bar = int(beat // bar_beats) + 1
            occs.append(dict(bar=bar, beat=round(beat % bar_beats + 1, 2), transpose=dp, match=round(fr, 2)))
        rows.append(dict(id=i, notes=len(s["pat"]), span_beats=round((P[-1, 0] - P[0, 0] + 1) * grid, 2),
                         pitches=[int(p) for p in P[:, 1]], onsets=[round(float((t - t0) * grid), 3) for t in P[:, 0]],
                         occurrences=occs, gain=int(s["gain"]), covers=len(s["covered"]),
                         coverage=round(len(s["covered"]) / max(1, total_pts), 3)))
    return rows

def write_pattern_midis(rows, d, bpm=100):
    os.makedirs(d, exist_ok=True)
    for r in rows:
        ns = [Note(o, 0.9 * min(0.5, 1.0), p, 90) for o, p in zip(r["onsets"], r["pitches"])]
        write_notes(os.path.join(d, f"pattern_{r['id']:02d}.mid"), [ns], bpm=bpm, names=["pattern"])

def print_table(rows, total):
    print(f"{len(rows)} patrones (cobertura MDL voraz). Puntos totales: {total}")
    cum = 0
    for r in rows:
        cum += r["coverage"]
        items = []
        for o in r["occurrences"]:
            tr = "" if o["transpose"] == 0 else f" {o['transpose']:+d}st"
            mt = "" if o["match"] >= 0.999 else f" ~{o['match']:.2f}"
            items.append(f"c{o['bar']}:{o['beat']:g}{tr}{mt}")
        occ = ", ".join(items)
        print(f"#{r['id']:<2} {r['notes']:>2} notas · {r['span_beats']:>4g} pulsos · ×{len(r['occurrences'])}"
              f" · gana {r['gain']:>3} · cobertura acum. {min(cum,1):.0%}\n     {occ}")

def selftest():
    import random; random.seed(3)
    motif = [(0, 64, 1), (1, 67, 1), (2, 71, 1), (3, 69, 0.5), (3.5, 67, 0.5), (4, 64, 2)]
    def put(bar, tr=0, drop=None):
        return [Note(bar * 4 + o + 0, d, p + tr, 90) for i, (o, p, d) in enumerate(motif) if i != drop]
    mel = []
    mel += put(0) + put(2) + put(4, 5) + put(7, 7, drop=3)           # 3 exactas/transp. + 1 con nota omitida
    for b in (1, 3, 5, 6):                                            # relleno distinto cada vez
        t = b * 4
        for k in range(6): mel.append(Note(t + k * 0.5 + 0.0, 0.5, random.choice([60, 62, 65, 69, 72]), 80))
    acc = [Note(b * 4, 4, p, 60) for b in range(8) for p in ((48, 55, 60) if b % 2 == 0 else (45, 52, 57))]
    rows, pts, nl = discover(mel, grid=0.5, min_notes=5, tol=0.8, max_gap=2.0, top=5)   # voz sola
    rowp, ptsp, nlp = discover(mel + acc, grid=0.5, min_notes=5, tol=0.8, max_gap=2.0, top=5)  # polifonía
    okp = bool(rowp) and len(rowp[0]["occ"]) >= 3
    rows = describe(rows, pts, nl, 0.5, 4.0, len(pts))
    ok = bool(rows) and len(rows[0]["occurrences"]) >= 4 and any(o["transpose"] == 5 for o in rows[0]["occurrences"])
    print_table(rows, len(pts))
    print(f"polifonía (melodía+acordes): patrón principal con {len(rowp[0]['occ']) if rowp else 0} ocurrencias")
    ok = ok and okp
    print("SELFTEST", "OK" if ok else "FALLO: no recupera el motivo con ≥4 apariciones (una +5st) / polifonía ≥3")
    return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Descubrimiento de patrones por conjuntos de puntos (SIA/SIATEC/COSIATEC-lite)")
    sp = ap.add_subparsers(dest="cmd", required=True)
    f = sp.add_parser("find"); f.add_argument("midi")
    f.add_argument("--min-notes", type=int, default=5); f.add_argument("--tol", type=float, default=0.8)
    f.add_argument("--top", type=int, default=10); f.add_argument("--grid", type=float, default=0.25)
    f.add_argument("--max-gap", type=float, default=2.0); f.add_argument("--track", type=int)
    f.add_argument("--melody", action="store_true"); f.add_argument("--max-points", type=int, default=2500)
    f.add_argument("--json"); f.add_argument("--midi-dir")
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    if a.cmd == "selftest": return selftest()
    info = read_notes(a.midi); notes = info["notes"]
    if a.track is not None: notes = [n for n in notes if n.track == a.track]
    if a.melody: notes = skyline(notes)
    if not notes: die("sin notas")
    if len(notes) > a.max_points:
        print(f"aviso: {len(notes)} notas > --max-points; se usan las primeras {a.max_points}", file=sys.stderr)
        notes = notes[:a.max_points]
    chosen, pts, nl = discover(notes, a.grid, a.min_notes, a.tol, a.max_gap, a.top)
    rows = describe(chosen, pts, nl, a.grid, info["bar_beats"], len(pts))
    print_table(rows, len(pts))
    if a.json: json.dump(rows, open(a.json, "w"), indent=1)
    if a.midi_dir: write_pattern_midis(rows, a.midi_dir, info["bpm"])
    return 0

if __name__ == "__main__":
    sys.exit(main())
