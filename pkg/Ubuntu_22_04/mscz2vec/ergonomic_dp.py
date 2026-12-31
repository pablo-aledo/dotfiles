#!/usr/bin/env python3
"""
ergonomic_dp.py — Ergonomic DP: coste ergonómico ÓPTIMO (Viterbi exacto) para
cuerda frotada, metales, maderas/voz y arpa + reparación por tasa-distorsión
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
playability_auditor.py decide con umbrales por instrumento (rango, notas/s,
respiración, saltos) y su `--fix` es mecánico (transponer octavas / recortar):
dice «tocable / no tocable» pero no cuánto CUESTA tocar una frase, y su arreglo
no sabe si lo que hace empeora la mano. fingering_dp.py resolvió esto para el
piano (camino de coste mínimo en un grafo por capas). Aquí se generaliza:
  capa   = cada ATAQUE (nota o doble/triple cuerda),
  nodo   = estado de ejecución del instrumento,
  coste  = Σ rasgos(nodo) + Σ rasgos(transición) · urgencia(tiempo disponible).
Modelos (todos con pesos A MANO, no aprendidos):
  CUERDA (violín/viola/chelo/contrabajo): estado = (cuerda, posición de la mano
     en semitonos, dedo, extensión ±1); afinación al aire; coste de dedo, de
     extensión, de posición alta, de cambio de posición (shift, descontado si
     se pasa por cuerda al aire), de cruce de cuerdas, dobles/triples cuerdas
     sobre cuerdas ADYACENTES (con cejilla de un dedo solo si la distancia es igual).
  METAL (trompeta/trompa/tuba): estado = (parcial, combinación de válvulas 0-7;
     tuba 4 válvulas); trombón: (parcial, posición de vara 1-7). Coste de cambio
     de válvulas (opuestas = más), saltos de parcial (labios, peor en agudo),
     parciales desafinados (7,11,13), registro agudo.
  MADERA / VOZ: un estado por nota (la altura); coste de registro y de saltos a
     velocidad; la RESPIRACIÓN se resuelve aparte con un Viterbi sobre el aire
     restante (también para metales): respirar en un hueco, «robar» respiración
     (recortando la nota anterior) o quedarse sin aire (deuda).
  ARPA: estado = los 7 pedales (3^7 = 2187 estados, Viterbi exacto);
     cada nota elige su grafía enarmónica; coste = movimientos de pedal.
Salida: digitación por nota, COSTE por compás → dificultad continua
(coste/nota, coste/s, índice 0-10 sin calibrar con intérpretes).
`repair` NO transpone a ciegas: minimiza  D(edición) + λ·C(ergonómico) con
ediciones por nota: octava ±12, eliminar notas no esenciales de un acorde (importancia
como simplify_rd) y, en vientos, abrir una respiración recortando la nota
anterior. El Viterbi de reparación es exacto para fingering+octava+poda; la
respiración se resuelve DESPUÉS (desacoplada).
Modos de uso
  audit      obra.mid [--instrument N=violin …] [--top 5] [--json f.json]
  fingering  obra.mid [--instrument N=violin …] [--json f.json]
  repair     obra.mid -o arreglado.mid [--lam 1.0] [--instrument N=…]
  selftest
Limitaciones honestas: los pesos son heurísticos (sin datos de intérpretes), así
que el selftest comprueba consistencia con la intuición pedagógica y la
exactitud del DP, NO validez empírica. Tempo = el primero del fichero. No hay
arco/golpes de arco, pizzicato, armónicos, trombón en glissando, falsas posiciones
de trompeta ni digitación de maderas (solo registro/saltos/aire). El chelo y el
contrabajo reutilizan el marco de dedos del violín con penalización de extensión
mayor. Arpa: solo auditoría (sin reparación).
Dependencias: numpy, mido (vía mu_core); playability_auditor es opcional
(umbrales y comparación).
"""
import argparse, itertools, json, math, os, re, sys, tempfile
import numpy as np
import mido
from mu_core import read_notes, write_notes, rewrite_notes, Note, die

try:                                     # opcional: nunca importa midi_dna_unified/music21
    import playability_auditor as _pa
except Exception:
    _pa = None

INF = float("inf")
# clave: (rango, tesitura cómoda, segundos de aire máximos) — se sobrescribe con INSTRUMENT_DB si hay auditor
_FALL = {
    "violin": ((55, 105), (55, 96), 0), "viola": ((48, 88), (48, 81), 0),
    "violonchelo": ((36, 84), (36, 76), 0), "contrabajo": ((28, 67), (28, 55), 0),
    "trompeta": ((54, 86), (56, 82), 14), "trompa": ((35, 77), (41, 72), 14),
    "trombon": ((40, 77), (40, 72), 14), "tuba": ((26, 65), (29, 58), 12),
    "flauta": ((60, 98), (62, 93), 18), "flautin": ((74, 108), (76, 103), 18),
    "oboe": ((58, 93), (60, 88), 24), "corno_ingles": ((52, 86), (54, 81), 22),
    "clarinete": ((50, 94), (50, 89), 22), "fagot": ((34, 75), (34, 69), 20),
    "saxofon": ((49, 88), (51, 83), 18), "voz": ((40, 84), (48, 79), 12),
    "arpa": ((24, 103), (31, 96), 0),
}
ALIAS = {"cello": "violonchelo", "chelo": "violonchelo", "horn": "trompa", "trumpet": "trompeta",
         "trombone": "trombon", "flute": "flauta", "harp": "arpa", "bass": "contrabajo",
         "violin": "violin", "voice": "voz", "oboe": "oboe", "clarinet": "clarinete", "bassoon": "fagot",
         "sax": "saxofon", "piccolo": "flautin"}
_NAMEPAT = [(r"violonchelo|chelo|cello|\bvc\b", "violonchelo"), (r"contrabajo|double ?bass|\bcb\b", "contrabajo"),
            (r"viol[ií]n|violin|\bvln\b", "violin"), (r"viola|\bvla\b", "viola"),
            (r"trompeta|trumpet|\btpt\b", "trompeta"), (r"tromb[oó]n|trombone", "trombon"),
            (r"trompa|horn", "trompa"), (r"tuba", "tuba"), (r"flaut[ií]n|piccolo", "flautin"),
            (r"flaut|flute", "flauta"), (r"oboe", "oboe"), (r"clarinet", "clarinete"),
            (r"fagot|bassoon", "fagot"), (r"sax", "saxofon"), (r"arpa|harp", "arpa"),
            (r"voz|voice|soprano|tenor|vocal", "voz")]
_GM = {40: "violin", 41: "viola", 42: "violonchelo", 43: "contrabajo", 46: "arpa", 56: "trompeta",
       57: "trombon", 58: "tuba", 59: "trompeta", 60: "trompa", 68: "oboe", 70: "fagot", 71: "clarinete",
       72: "flautin", 73: "flauta", 74: "flauta", 52: "voz", 53: "voz", 54: "voz",
       64: "saxofon", 65: "saxofon", 66: "saxofon", 67: "saxofon"}

def prof(key):
    """(rango, tesitura, max_breath) — del auditor si está, si no tabla propia."""
    if _pa is not None and key in getattr(_pa, "INSTRUMENT_DB", {}):
        d = _pa.INSTRUMENT_DB[key]; return tuple(d["range"]), tuple(d["sweet"]), d["max_breath"]
    return _FALL[key]

# ═════════════════════════ infraestructura común ═════════════════════════
def urg(dt):
    """Urgencia: 1 ≈ 0,35 s entre ataques; ×4 como máximo (≥ 12 notas/s), ×0,35 si va lento."""
    return float(min(4.0, max(0.35, 0.35 / max(dt, 0.03))))

class SS:
    """Conjunto de estados de una capa: features (arrays), partes del coste de nodo, alt (alternativa de origen)."""
    def __init__(s, feat, parts, alt=None, text=None):
        s.feat, s.np = feat, {k: np.asarray(v, float) for k, v in parts.items()}
        s.n = len(next(iter(s.np.values()))); s.node = sum(s.np.values())
        s.alt = np.zeros(s.n, int) if alt is None else alt
        s.text = text or [""] * s.n
    @staticmethod
    def concat(sets):
        feat = {k: np.concatenate([x.feat[k] for x in sets]) for k in sets[0].feat}
        keys = sorted({k for x in sets for k in x.np})
        parts = {k: np.concatenate([x.np.get(k, np.zeros(x.n)) for x in sets]) for k in keys}
        return SS(feat, parts, np.concatenate([x.alt for x in sets]), sum((x.text for x in sets), []))
    def add(s, name, arr):
        s.np[name] = np.broadcast_to(np.asarray(arr, float), (s.n,)).copy(); s.node = s.node + s.np[name]

def viterbi(nodes, tfun):
    """nodes: lista de arrays (coste de nodo); tfun(i) -> matriz (n_{i-1}, n_i). Devuelve (camino, coste)."""
    dp = nodes[0].copy(); bps = [None]
    for i in range(1, len(nodes)):
        tot = dp[:, None] + tfun(i); bp = tot.argmin(0)
        dp = tot[bp, np.arange(tot.shape[1])] + nodes[i]; bps.append(bp)
    j = int(dp.argmin()); cost = float(dp[j]); path = [j]
    for i in range(len(nodes) - 1, 0, -1): j = int(bps[i][j]); path.append(j)
    return path[::-1], cost

def brute_min(nodes, tfun):
    """Mínimo por enumeración completa (tensor por broadcasting) — independiente de viterbi()."""
    n = len(nodes); tot = 0.0
    def ax(a, i): sh = [1] * n; sh[i] = len(a); return a.reshape(sh)
    tot = ax(nodes[0], 0)
    for i in range(1, n):
        T = tfun(i); sh = [1] * n; sh[i - 1] = T.shape[0]; sh[i] = T.shape[1]
        tot = tot + T.reshape(sh) + (ax(nodes[i], i))
    return float(np.min(tot))

def group_notes(notes, tol=0.02):
    out = []
    for n in sorted(notes, key=lambda n: (n.on, n.pitch)):
        if out and abs(n.on - out[-1][0].on) <= tol: out[-1].append(n)
        else: out.append([n])
    return out

def dts_of(groups, bpm):
    spb = 60.0 / bpm; out = []
    for a, b in zip(groups[:-1], groups[1:]):
        offa = max(n.off for n in a); on_b = b[0].on
        out.append(((on_b - a[0].on) + max(0.0, on_b - offa)) * spb)
    return out

def reg_cost(p, sweet):
    slo, shi = sweet
    return 0.3 * max(0, p - shi) + 0.3 * max(0, slo - p) + 0.012 * max(0, p - (shi - 12)) ** 1.3

# ═════════════════════════ CUERDA FROTADA ═════════════════════════
_STRINGS = {"violin": ([55, 62, 69, 76], "GDAE", 1.0), "viola": ([48, 55, 62, 69], "CGDA", 1.0),
            "violonchelo": ([36, 43, 50, 57], "CGDA", 1.6), "contrabajo": ([28, 33, 38, 43], "EADG", 2.0)}
_BASE = {1: 2, 2: 4, 3: 5, 4: 7}

class StringModel:
    fam, maxk, breath = "cuerda_frotada", 4, False
    def __init__(s, key):
        s.key = key; s.tun, s.names, s.extk = _STRINGS[key]; r, s.sweet, _ = prof(key); s.rng = r
        s.maxd = r[1] - s.tun[-1]; s._c = {}
    def _dbl(s, P, ds):
        k = len(P)
        if k == 1: return 0.0
        if k == 2:
            iv = P[1] - P[0]
            return 0.9 + {7: 0.0, 12: 0.5, 5: 0.3, 3: 0.8, 4: 0.8, 8: 0.9, 9: 0.9}.get(iv, 1.2)
        return 0.9 + 1.5 * (k - 1)
    def layer(s, pitches):
        P = tuple(sorted(set(pitches)))
        if P in s._c: return s._c[P]
        k = len(P); rows = []; ns = len(s.tun)
        for s0 in range(ns - k + 1):
            ds = [p - s.tun[s0 + i] for i, p in enumerate(P)]
            if min(ds) < 0 or max(ds) > s.maxd: continue
            for pos in range(-1, s.maxd - 1):
                opts = []
                for d in ds:
                    o = [(0, 0)] if d == 0 else []
                    for f in (1, 2, 3, 4):
                        e = d - _BASE[f] - pos
                        if -1 <= e <= 1: o.append((f, e))
                    if not o: opts = None; break
                    opts.append(o)
                if opts is None: continue
                for combo in itertools.product(*opts):
                    fs = [c[0] for c in combo]
                    if any(fs[i] and fs[i] == fs[j] and ds[i] != ds[j] for i in range(k) for j in range(i + 1, k)): continue
                    nf = sum(1 for f in fs if f)
                    ded = sum(0.25 + 0.15 * (f == 4) for f in fs if f)
                    bar = 0.3 * sum(1 for i in range(k) for j in range(i + 1, k) if fs[i] and fs[i] == fs[j])
                    rows.append((s0 + (k - 1) / 2, pos, nf == 0, fs, s0, ded, s.extk * sum(abs(c[1]) for c in combo if c[0]),
                                 0.03 * max(0, pos - 4) * nf, s._dbl(P, ds) + bar))
        if not rows: s._c[P] = None; return None
        a = lambda i: np.array([r[i] for r in rows], float)
        Fm = np.full((len(rows), 4), -1); Sm = np.full((len(rows), 4), -1)
        for j, r in enumerate(rows):
            for i, f in enumerate(r[3]): Fm[j, i] = f; Sm[j, i] = r[4] + i
        ss = SS(dict(s=a(0), pos=a(1), open=a(2), p0=np.full(len(rows), P[0], float), F=Fm, S=Sm),
                dict(dedo=a(5), ext=a(6), alta=a(7), doble=a(8)),
                text=[s._txt(Fm[j], Sm[j], rows[j][1]) for j in range(len(rows))])
        s._c[P] = ss; return ss
    def _txt(s, F, S, pos):
        t = " ".join(f"{s.names[S[i]]}:{'0' if F[i] == 0 else 'd' + str(F[i])}" for i in range(4) if S[i] >= 0)
        return t + ("" if all(F[i] <= 0 for i in range(4)) else f" pos≈{max(1, 1 + round(pos * 7 / 12))}")
    def fallback(s, pitches):
        p = min(pitches); return SS(dict(s=np.zeros(1), pos=np.zeros(1), open=np.ones(1), p0=np.array([float(p)]),
                                         F=np.full((1, 4), -1), S=np.full((1, 4), -1)), dict(inviable=[20.0]), text=["¡fuera de rango!"])
    def trans_parts(s, A, B, dt):
        u = urg(dt); dpos = np.abs(B.feat["pos"][None, :] - A.feat["pos"][:, None])
        disc = np.where((A.feat["open"][:, None] > 0) | (B.feat["open"][None, :] > 0), 0.3, 1.0)
        shift = np.where(dpos > 0, 0.5 + 0.12 * dpos, 0.0) * disc * u
        ds = np.abs(B.feat["s"][None, :] - A.feat["s"][:, None])
        cruce = 0.35 * ds * (1 + 0.3 * np.maximum(ds - 1, 0)) * u
        same = (A.feat["p0"][:, None] == B.feat["p0"][None, :])
        diff = (dpos > 0) | (ds > 0)
        return dict(cambio_posicion=shift, cruce_cuerdas=cruce, repite=np.where(same & diff, 0.4, 0.0))

# ═════════════════════════ METALES ═════════════════════════
_SEMI = [0, 12, 19, 24, 28, 31, 34, 36, 38, 40, 42, 43, 44, 46, 47, 48]   # semitonos sobre el parcial 1
_BADP = {7: 1.2, 11: 1.0, 13: 1.0, 14: 0.6}
_BRASS = {"trompeta": (46, (2, 1, 3), 12, False), "trompa": (29, (2, 1, 3), 16, False),
          "tuba": (27, (2, 1, 3, 5), 12, False), "trombon": (34, None, 10, True)}

class BrassModel:
    fam, maxk, breath = "viento_metal", 1, True
    def __init__(s, key):
        s.key = key; s.f1, s.drops, s.hmax, s.slide = _BRASS[key]; s.rng, s.sweet, _ = prof(key); s._c = {}
        s.nv = 7 if s.slide else len(s.drops)
        s.drop = (lambda m: m) if s.slide else (lambda m: sum(d for i, d in enumerate(s.drops) if m >> i & 1))
    def layer(s, pitches):
        p = max(pitches)
        if p in s._c: return s._c[p]
        rows = []
        for h in range(1, s.hmax + 1):
            for m in range(7 if s.slide else 2 ** len(s.drops)):
                if s.f1 + _SEMI[h - 1] - s.drop(m) == p: rows.append((h, m))
        if not rows or not (s.rng[0] <= p <= s.rng[1]): s._c[p] = None; return None
        h = np.array([r[0] for r in rows], float); m = np.array([r[1] for r in rows])
        nb = np.array([bin(x).count("1") for x in m])
        if s.slide: val = 0.1 * np.maximum(0, m - 4) + 0.03 * m
        else: val = np.array([0, 0.05, 0.2, 0.5, 0.8][b] for b in nb) if False else np.array([[0, 0.05, 0.2, 0.5, 0.8][b] for b in nb]) + 0.3 * (m == 5)
        afin = np.array([_BADP.get(int(x), 0.0) for x in h]) + 1.5 * (h == 1) * (0 if s.key == "tuba" else 1)
        ss = SS(dict(h=h, m=m.astype(float), nb=nb.astype(float), p0=np.full(len(rows), float(p))),
                dict(valvulas=val, afinacion=afin, registro=np.full(len(rows), reg_cost(p, s.sweet))),
                text=[(f"parcial {int(a)} pos.{int(b) + 1}" if s.slide else f"parcial {int(a)} " + ("válv. " + "+".join(str(i + 1) for i in range(s.nv) if int(b) >> i & 1) if b else "al aire")) for a, b in zip(h, m)])
        s._c[p] = ss; return ss
    def fallback(s, pitches):
        p = max(pitches); return SS(dict(h=np.ones(1), m=np.zeros(1), nb=np.zeros(1), p0=np.array([float(p)])), dict(inviable=[20.0]), text=["¡fuera de rango!"])
    def trans_parts(s, A, B, dt):
        u = urg(dt); hA, hB = A.feat["h"][:, None], B.feat["h"][None, :]
        mA, mB = A.feat["m"].astype(int)[:, None], B.feat["m"].astype(int)[None, :]
        lab = 0.25 * np.abs(hA - hB) * (0.5 + 0.1 * np.maximum(hA, hB)) * (0.5 + 0.5 * min(u, 3.0))
        if s.slide:
            sl = 0.35 * np.abs(mA - mB).astype(float) ** 1.2 * u
            return dict(labios=lab, vara=sl)
        x = mA ^ mB; pc = np.vectorize(lambda v: bin(v).count("1"))(x)
        opp = (((mA & ~mB) != 0) & ((mB & ~mA) != 0)).astype(float)
        return dict(labios=lab, valvulas=0.3 * pc * u + 0.4 * opp * u)

# ═════════════════════════ MADERA / VOZ ═════════════════════════
class WindModel:
    fam, maxk, breath = "viento_madera", 1, True
    def __init__(s, key):
        s.key = key; s.rng, s.sweet, _ = prof(key); s._c = {}
    def layer(s, pitches):
        p = max(pitches)
        if not (s.rng[0] <= p <= s.rng[1]): return None
        return SS(dict(p0=np.array([float(p)])), dict(registro=[reg_cost(p, s.sweet) * (1.5 if s.key == "voz" else 1.0)]), text=[""])
    def fallback(s, pitches):
        return SS(dict(p0=np.array([float(max(pitches))])), dict(inviable=[20.0]), text=["¡fuera de rango!"])
    def trans_parts(s, A, B, dt):
        u = urg(dt); iv = np.abs(B.feat["p0"][None, :] - A.feat["p0"][:, None])
        return dict(saltos=0.06 * np.maximum(0, iv - 4) * u, repite=np.where(iv == 0, 0.1 * max(0.0, u - 1.5), 0.0))

# ═════════════════════════ RESPIRACIÓN ═════════════════════════
def breath_dp(seq, bpm, cap_s, sweet_hi, mode="audit", lam=1.0, res=0.1, steal=3.0, gmin=0.18,
              over=6.0, comfort=0.6, trim_target=0.25, force=None):
    """seq: [(on, off, pitch)] en pulsos. Devuelve dict(dec, cost_note, ergo, dist, trims).
    dec[i] (i≥1): 0 nada, 1 respirar en el hueco, 2 respiración robada (audit) / recorte (repair).
    force: lista de decisiones para evaluar (fuerza bruta)."""
    n = len(seq); spb = 60.0 / bpm; L = max(1, int(round(cap_s / res)))
    sdur = [(o - a) * spb for a, o, p in seq]
    rate = [1 + 0.015 * max(0, p - (sweet_hi - 12)) for a, o, p in seq]
    u = [max(1, int(round(sdur[i] * rate[i] / res))) for i in range(n)]
    gap = [0.0] + [max(0.0, (seq[i][0] - seq[i - 1][1]) * spb) for i in range(1, n)]
    def bcost(i, code):
        """(ergo, dist, factible) de la decisión en la frontera previa a la nota i"""
        if code == 0: return 0.0, 0.0, True
        g = gap[i]; rush = 0.6 * max(0.0, (0.5 - g) / 0.5)
        if code == 1: return (0.15 + rush, 0.0, g >= gmin)
        if g >= gmin: return 0.0, 0.0, False
        if mode == "audit": return steal, 0.0, True
        trim = trim_target - g; pd = sdur[i - 1]
        if trim > 0.5 * pd: return 0.0, 0.0, False
        return 0.15 + rush, 0.6 + 1.5 * trim / pd, True
    def ccost(i, a):        # (ergo) consumo desde aire a: deuda + incomodidad
        d = max(0, u[i] - a)
        return over * d * res + comfort * sdur[i] * max(0.0, 0.3 - a / L) / 0.3
    def evaluate(dec):
        a = L; er = di = 0.0; per = np.zeros(n)
        for i in range(n):
            if i:
                e, d, ok = bcost(i, dec[i])
                if not ok: return INF, INF, per
                er += e; di += d; per[i] += lam * e + d
                if dec[i]: a = L
            c = ccost(i, a); er += c; per[i] += lam * c; a = max(0, a - u[i])
        return er, di, per
    if force is not None:
        er, di, per = evaluate(force); return dict(dec=list(force), ergo=er, dist=di, cost_note=per, obj=lam * er + di)
    cost = np.full(L + 1, INF); cost[L] = 0.0; back = []
    idx = np.arange(L + 1)
    for i in range(n):
        choice = np.zeros(L + 1, int); prev = idx.copy()
        if i:
            cb = cost.copy(); best = INF
            for code in (1, 2):
                e, d, ok = bcost(i, code)
                if ok:
                    j = int(cost.argmin()); v = cost[j] + lam * e + d
                    if v < cb[L]: cb[L] = v; choice[L] = code; prev[L] = j
            cost = cb
        new = np.full(L + 1, INF); npv = np.zeros(L + 1, int)
        for a in range(L + 1):
            if not np.isfinite(cost[a]): continue
            v = cost[a] + lam * ccost(i, a); t = max(0, a - u[i])
            if v < new[t]: new[t] = v; npv[t] = a
        back.append((choice, prev, npv)); cost = new
    a = int(cost.argmin()); obj = float(cost[a]); dec = [0] * n
    for i in range(n - 1, -1, -1):
        choice, prev, npv = back[i]; a = int(npv[a]); dec[i] = int(choice[a]) if i else 0
        a = int(prev[a])
    er, di, per = evaluate(dec)
    return dict(dec=dec, ergo=er, dist=di, cost_note=per, obj=obj)

# ═════════════════════════ ARPA ═════════════════════════
_HSPELL = {0: [(0, 1), (6, 2)], 1: [(0, 2), (1, 0)], 2: [(1, 1)], 3: [(1, 2), (2, 0)], 4: [(2, 1), (3, 0)],
           5: [(3, 1), (2, 2)], 6: [(3, 2), (4, 0)], 7: [(4, 1)], 8: [(4, 2), (5, 0)], 9: [(5, 1)],
           10: [(5, 2), (6, 0)], 11: [(6, 1), (0, 0)]}
_DIG = np.array([[(s // 3 ** l) % 3 for l in range(7)] for s in range(2187)])

def harp_options(group):
    per = [_HSPELL[p % 12] for p in sorted({n.pitch for n in group})[:6]]; out = []
    for combo in itertools.product(*per):
        ls = [c[0] for c in combo]
        if len(set(ls)) == len(ls): out.append(combo)
    return out

def harp_solve(groups, dts, force=None):
    """Viterbi exacto sobre 2187 estados de pedal. Inicio libre (pedales preparados antes de tocar)."""
    n = len(groups); opts = [harp_options(g) for g in groups]
    if any(not o for o in opts): return None
    if force is not None:                         # evaluación directa (fuerza bruta)
        ped = {}; tot = 0.0
        for i, oi in enumerate(force):
            u = urg(dts[i - 1]) if i else 1.0
            for l, a in opts[i][oi]:
                if l in ped: tot += 0.5 * abs(ped[l] - a) * u
                ped[l] = a
        return tot
    dp = np.zeros(2187); bps = []; ar = np.arange(2187)
    for i in range(n):
        u = urg(dts[i - 1]) if i else 1.0
        best = np.full(2187, INF); bs = np.zeros(2187, int); bo = np.zeros(2187, int)
        for oi, combo in enumerate(opts[i]):
            c = dp.copy(); t = ar.copy()
            for l, a in combo:
                c += (0.5 * np.abs(_DIG[:, l] - a) * u) if i else 0.0
                t = t + (a - _DIG[:, l]) * 3 ** l
            o = np.lexsort((c, t)); ts = t[o]; first = np.r_[True, ts[1:] != ts[:-1]]
            tt, src = ts[first], o[first]; val = c[src]; upd = val < best[tt]
            best[tt[upd]] = val[upd]; bs[tt[upd]] = src[upd]; bo[tt[upd]] = oi
        dp = best; bps.append((bs, bo))
    j = int(dp.argmin()); cost = float(dp[j]); sel = [0] * n
    for i in range(n - 1, -1, -1):
        bs, bo = bps[i]; sel[i] = int(bo[j]); j = int(bs[j])
    ped = {}; per = []; txt = []
    for i, oi in enumerate(sel):
        u = urg(dts[i - 1]) if i else 1.0; c = 0.0; mv = []
        for l, a in opts[i][oi]:
            if l in ped and ped[l] != a: c += 0.5 * abs(ped[l] - a) * u; mv.append("CDEFGAB"[l] + "♭♮♯"[a])
            ped[l] = a
        per.append(c); txt.append("pedal " + " ".join(mv) if mv else "")
    return dict(cost=cost, per=per, text=txt, sel=sel)

# ═════════════════════════ análisis de una pista ═════════════════════════
def make_model(key):
    if key in _STRINGS: return StringModel(key)
    if key in _BRASS: return BrassModel(key)
    if key == "arpa": return None
    if key in _FALL: return WindModel(key)
    raise ValueError(f"instrumento no soportado: {key}")

def importance(g):
    k = len(g); out = []
    for i, n in enumerate(g):                     # g ordenado por altura
        v = 5.0 if k == 1 else (3.0 if i == k - 1 else 2.0 if i == 0 else 1.0)
        out.append(v * (1 + 0.25 * min(n.dur, 4.0)))
    return out

ALPHA, BETA, WDROP = 1.5, 0.8, 1.0

def alts_of(model, g, repair):
    """Alternativas de una capa: lista de (sub, ko, pitches, dist, extra_nodo). g ordenado por altura."""
    g = sorted(g, key=lambda n: n.pitch); k = len(g); imp = importance(g); out = []
    if not repair or k > 6:
        if k > 6 and repair: g = g[:2] + g[-4:]; k = 6; imp = importance(g)
        if not repair:
            sub = tuple(range(max(0, k - model.maxk), k))
            out.append((sub, 0, tuple(g[i].pitch for i in sub), 0.0, 3.0 * (k - len(sub))))
            return out, g
    for r in range(1, min(k, model.maxk) + 1):
        for sub in itertools.combinations(range(k), r):
            drop = sum(imp[i] for i in range(k) if i not in sub) * WDROP
            for ko in (-1, 0, 1):
                out.append((sub, ko, tuple(g[i].pitch + 12 * ko for i in sub), drop + ALPHA * abs(ko) * r, 0.0))
    return out, g

def build_layers(model, groups, repair):
    sets, meta = [], []
    for g in groups:
        al, gs = alts_of(model, g, repair); parts = []; ok = []
        for ai, (sub, ko, ps, dist, extra) in enumerate(al):
            ss = model.layer(ps)
            if ss is None: continue
            ss = SS(ss.feat, ss.np, np.full(ss.n, ai), ss.text)
            if extra: ss.add("polifonia", extra)
            parts.append(ss); ok.append(ai)
        if not parts:
            if repair:  # nada tocable: conservar todas las notas sin transportar
                al = [(tuple(range(len(gs))), 0, tuple(n.pitch for n in gs), 0.0, 0.0)]
            ps = al[0][2]; ss = model.fallback(ps); al = [al[0]]
            ss.alt = np.zeros(1, int); parts = [ss]
        sets.append(SS.concat(parts) if len(parts) > 1 else parts[0]); meta.append((al, gs))
    return sets, meta

def analyze(key, notes, bpm, bb, bars=True):
    """Audita una pista. Devuelve dict con costes por capa/compás y digitación."""
    if not notes: return None
    groups = group_notes(notes); spb = 60.0 / bpm
    lay = [dict(on=g[0].on, off=max(n.off for n in g), bar=int(g[0].on // bb) + 1, pitches=[n.pitch for n in g]) for g in groups]
    parts = [dict() for _ in groups]; txt = [""] * len(groups); dts = dts_of(groups, bpm)
    if key == "arpa":
        r = harp_solve(groups, dts)
        cost = np.array(r["per"]) if r else np.full(len(groups), 20.0); txt = r["text"] if r else txt
        for i, c in enumerate(cost): parts[i]["pedales"] = c
    else:
        model = make_model(key); sets, meta = build_layers(model, groups, False)
        path, _ = viterbi([s.node for s in sets], lambda i: sum(model.trans_parts(sets[i - 1], sets[i], dts[i - 1]).values()))
        cost = np.zeros(len(groups))
        for i, j in enumerate(path):
            for k, v in sets[i].np.items(): parts[i][k] = float(v[j]); cost[i] += v[j]
            txt[i] = sets[i].text[j]
            if i:
                for k, M in model.trans_parts(sets[i - 1], sets[i], dts[i - 1]).items():
                    v = float(M[path[i - 1], j]); parts[i][k] = parts[i].get(k, 0.0) + v; cost[i] += v
        if model.breath:
            seq = [];
            for g in groups:
                t = max(g, key=lambda n: n.pitch); seq.append((t.on, t.off, t.pitch))
            br = breath_dp(seq, bpm, prof(key)[2], prof(key)[1][1])
            for i, c in enumerate(br["cost_note"]):
                cost[i] += c; parts[i]["respiracion"] = float(c)
                if br["dec"][i]: txt[i] += " [respira]" if br["dec"][i] == 1 else " [respiración ROBADA]"
    nb = max(l["bar"] for l in lay); bar_cost = np.zeros(nb + 1); bar_parts = [dict() for _ in range(nb + 1)]
    for l, c, p in zip(lay, cost, parts):
        bar_cost[l["bar"]] += c
        for k, v in p.items(): bar_parts[l["bar"]][k] = bar_parts[l["bar"]].get(k, 0.0) + v
    secs = max(1e-6, (lay[-1]["off"] - lay[0]["on"]) * spb); tot = float(cost.sum())
    cps = tot / secs
    return dict(key=key, n=len(groups), total=tot, per_note=tot / len(groups), per_s=cps,
                index=10 * (1 - math.exp(-cps / 8.0)), cost=cost, layers=lay, text=txt, parts=parts,
                bar_cost=bar_cost, bar_parts=bar_parts, secs=secs)

# ═════════════════════════ reparación ═════════════════════════
def repair_notes(key, notes, bpm, lam=1.0, steal_breath=True):
    """Edición mínima: devuelve (notas nuevas, info). Objetivo D + λ·C."""
    groups = group_notes(notes); dts = dts_of(groups, bpm); model = make_model(key)
    if model is None: raise ValueError("la arpa no tiene reparación")
    sets, meta = build_layers(model, groups, True)
    nodes = []; kos = []; dists = []
    for ss, (al, gs) in zip(sets, meta):
        d = np.array([al[a][3] for a in ss.alt]); ko = np.array([al[a][1] for a in ss.alt], float)
        nodes.append(lam * ss.node + d); kos.append(ko)
    tf = lambda i: lam * sum(model.trans_parts(sets[i - 1], sets[i], dts[i - 1]).values()) + BETA * np.abs(kos[i][None, :] - kos[i - 1][:, None])
    path, obj = viterbi(nodes, tf)
    out = []; dropped = 0; octs = 0
    for ss, (al, gs), j in zip(sets, meta, path):
        sub, ko, ps, dist, extra = al[int(ss.alt[j])]
        dropped += len(gs) - len(sub); octs += len(sub) if ko else 0
        for i in sub:
            n = gs[i]; out.append(Note(n.on, n.dur, n.pitch + 12 * ko, n.vel, n.track, n.ch))
    trims = 0
    if model.breath:
        out.sort(key=lambda n: (n.on, n.pitch)); mono = group_notes(out)
        seq = [(g[-1].on, max(n.off for n in g), g[-1].pitch) for g in mono]
        br = breath_dp(seq, bpm, prof(key)[2], prof(key)[1][1], mode="repair", lam=lam)
        for i, code in enumerate(br["dec"]):
            if code == 2:
                prevg = mono[i - 1]; gap = (mono[i][0].on - max(n.off for n in prevg)) * 60 / bpm
                cut = (0.25 - max(gap, 0)) * bpm / 60
                for n in prevg:
                    if n.off > mono[i][0].on - 0.25 * bpm / 60: n.dur = max(0.05, mono[i][0].on - 0.25 * bpm / 60 - n.on)
                trims += 1
            elif code == 1: trims += 0
    return out, dict(objective=obj, dropped=dropped, octave_moved=octs, trims=trims, n_in=len(notes), n_out=len(out))

# ═════════════════════════ E/S y CLI ═════════════════════════
def track_programs(path):
    pr = {}
    for ti, tr in enumerate(mido.MidiFile(path).tracks):
        for m in tr:
            if m.type == "program_change": pr.setdefault(ti, m.program)
    return pr

def detect_instruments(path, info, overrides):
    progs = track_programs(path); out = {}
    for t in sorted({n.track for n in info["notes"]}):
        if t in overrides: key = ALIAS.get(overrides[t], overrides[t])
        else:
            nm = info["names"].get(t, "").lower(); key = None
            for pat, k in _NAMEPAT:
                if re.search(pat, nm): key = k; break
            if key is None and t in progs: key = _GM.get(progs[t])
        out[t] = key
    return out

def parse_overrides(lst):
    o = {}
    for s in lst or []:
        a, b = s.split("=", 1); o[int(a)] = b
    return o

def pa_verdict(path):
    if _pa is None: return {}
    try:
        rep = _pa.audit_midi(path); return {t.index: (t.score, len(t.errors()), len(t.warnings())) for t in rep.tracks}
    except Exception as e:
        return {}

def cmd_audit(a, quiet=False):
    info = read_notes(a.midi); inst = detect_instruments(a.midi, info, parse_overrides(a.instrument))
    verd = pa_verdict(a.midi); res = {}
    for t, key in inst.items():
        notes = [n for n in info["notes"] if n.track == t]
        if key is None or (key not in _FALL):
            print(f"pista {t}: sin modelo ergonómico (usa --instrument {t}=violin…); piano → fingering_dp"); continue
        r = analyze(key, notes, info["bpm"], info["bar_beats"]); res[t] = r
        v = verd.get(t)
        print(f"\npista {t} [{key}] {r['n']} ataques · coste total {r['total']:.1f} · {r['per_note']:.2f}/nota · {r['per_s']:.2f}/s · índice {r['index']:.1f}/10")
        if v: print(f"   playability_auditor: puntuación {v[0]:.2f} ({v[1]} errores, {v[2]} avisos)")
        bc = r["bar_cost"]; top = np.argsort(-bc)[: a.top]
        for b in top:
            if bc[b] <= 0: continue
            pp = sorted(r["bar_parts"][b].items(), key=lambda kv: -kv[1])[:3]
            print(f"   compás {b:3d}: coste {bc[b]:6.1f}  ← " + ", ".join(f"{k} {v:.1f}" for k, v in pp))
    if a.json:
        json.dump({t: dict(instrument=r["key"], total=r["total"], per_note=r["per_note"], per_s=r["per_s"], index=r["index"],
                           bar_cost=r["bar_cost"].tolist()) for t, r in res.items()}, open(a.json, "w"), indent=1)
    return res

def cmd_fingering(a):
    info = read_notes(a.midi); inst = detect_instruments(a.midi, info, parse_overrides(a.instrument)); rows = []
    for t, key in inst.items():
        if key is None or key not in _FALL: continue
        r = analyze(key, [n for n in info["notes"] if n.track == t], info["bpm"], info["bar_beats"])
        for l, tx, c in zip(r["layers"], r["text"], r["cost"]):
            rows.append(dict(track=t, instrument=key, bar=l["bar"], beat=round(l["on"] % info["bar_beats"], 3),
                             pitches=l["pitches"], fingering=tx, cost=round(float(c), 3)))
    if a.json: json.dump(rows, open(a.json, "w"), indent=1, ensure_ascii=False); print(f"{len(rows)} ataques → {a.json}")
    else:
        for x in rows: print(f"p{x['track']} c{x['bar']:3d} b{x['beat']:5.2f} {x['pitches']} {x['fingering']}  ({x['cost']:.2f})")

def cmd_repair(a):
    info = read_notes(a.midi); inst = detect_instruments(a.midi, info, parse_overrides(a.instrument))
    tracks = sorted({n.track for n in info["notes"]}); outs = []
    for t in tracks:
        notes = [n for n in info["notes"] if n.track == t]; key = inst.get(t)
        if key is None or key not in _FALL or key == "arpa": outs.append(notes)
        else:
            b = analyze(key, notes, info["bpm"], info["bar_beats"])
            new, st = repair_notes(key, notes, info["bpm"], a.lam)
            c = analyze(key, new, info["bpm"], info["bar_beats"])
            print(f"pista {t} [{key}]: coste {b['total']:.1f} → {c['total']:.1f} ({100 * (1 - c['total'] / max(b['total'], 1e-9)):.0f}% menos) · "
                  f"notas {st['n_in']}→{st['n_out']} · en otra octava {st['octave_moved']} · recortes de respiración {st['trims']}")
            outs.append(new)
    rewrite_notes(a.midi, a.out, [n for notes in outs for n in notes])
    print("→", a.out)

# ═════════════════════════ selftest ═════════════════════════
def _mk(pitches, bpm_unused=None, step=0.5, dur=0.45, t0=0.0):
    return [Note(t0 + i * step, dur, p) for i, p in enumerate(pitches)]

def selftest():
    import random
    fails = []; BPM = 120.0; BB = 4.0
    def check(cond, msg):
        print(("  OK   " if cond else "  FALLO ") + msg)
        if not cond: fails.append(msg)
    def an(key, notes, bpm=BPM): return analyze(key, notes, bpm, BB)
    print("1) Orden fácil < difícil (coste por nota / por s)")
    scale = [55, 57, 59, 60, 62, 64, 66, 67, 66, 64, 62, 60, 59, 57, 55, 57] * 2           # G mayor, 1.ª posición
    three = [55, 57, 59, 60, 62, 64, 66, 67, 69, 71, 72, 74, 76, 78, 79, 81]; three = three + three[::-1][1:] + [55] * (32 - len(three) * 2 + 1)
    leaps = [55, 88, 57, 86, 59, 84, 60, 83, 62, 81, 64, 79, 66, 76, 67, 74] * 2
    es, em, eh = (an("violin", _mk(p, step=0.25, dur=0.22)) for p in (scale, three[:32], leaps))
    print(f"   violín 16 notas/4 s: escala 1.ª pos {es['per_note']:.2f}/nota, escala 2 octavas {em['per_note']:.2f}, saltos de cuerda/posición {eh['per_note']:.2f}  (por s: {es['per_s']:.2f} < {em['per_s']:.2f} < {eh['per_s']:.2f})")
    check(es["per_note"] < em["per_note"] < eh["per_note"], "violín: escala fácil < escala con cambios de posición < saltos rápidos")
    easy_t = [58, 65, 70, 74, 77, 74, 70, 65] * 4
    hard_t = [54, 61, 66, 70, 73, 70, 66, 61] * 4            # arpegio de Gb/F#: válvulas 123, 13, 23…
    hard2_t = [59, 62, 66, 71, 74, 71, 66, 62] * 4
    ta, tb, tc_ = (an("trompeta", _mk(p, step=0.25, dur=0.22)) for p in (easy_t, hard_t, hard2_t))
    print(f"   trompeta arpegio: Sib abierto {ta['per_note']:.2f}/nota · arpegio F#-sol♭ {tb['per_note']:.2f} · arpegio Si {tc_['per_note']:.2f}")
    check(ta["per_note"] < tb["per_note"] and ta["per_note"] < tc_["per_note"], "trompeta: arpegio abierto < arpegios con válvulas incómodas")
    ph = [72, 74, 76, 77, 79, 81, 83, 84] * 20                                     # 160 notas, 40 s sin pausa a 240 notas/min
    FB = 60.0                                                                      # flauta: negras a 60 bpm
    mel = [72, 74, 76, 77, 79, 77, 76, 74]
    long40 = _mk([mel[i % 8] for i in range(40)], step=1.0, dur=1.0)               # 40 negras = 40 s legato sin pausa
    fl_br = [Note(n.on + (i // 8) * 1.0, n.dur if i % 8 != 7 else 0.5, n.pitch) for i, n in enumerate(long40)]   # hueco de ≥0,5 s cada 8 s
    fn, fb = an("flauta", long40, FB), an("flauta", fl_br, FB); br = lambda r: sum(p.get("respiracion", 0) for p in r["parts"])
    print(f"   flauta 40 s legato: sin pausa → respiración {br(fn):.1f} (total {fn['total']:.1f}, {sum(1 for t in fn['text'] if 'ROBADA' in t)} robadas) · con hueco cada 8 s → respiración {br(fb):.1f} (total {fb['total']:.1f})")
    check(br(fn) > 5 * br(fb) and fn["total"] > fb["total"], "flauta: frase de 40 s sin pausa ≫ misma frase con respiros (coste de respiración)")
    if _pa is not None:
        import copy
        f = os.path.join(tempfile.mkdtemp(), "fl.mid"); write_notes(f, [long40], names=["Flauta"], programs=[73])
        v = pa_verdict(f); print(f"   playability_auditor sobre la flauta de 40 s: {v}")
        check(bool(v) and any(x[1] + x[2] > 0 for x in v.values()), "el auditor por umbrales también marca la frase de 40 s")
    print("2) Viterbi exacto frente a fuerza bruta")
    rnd = random.Random(3); worst = 0.0
    for trial in range(4):
        ps = [rnd.choice([62, 64, 67, 69, 71, 74, 76, 79]) for _ in range(4)]; g = group_notes(_mk(ps, step=0.25, dur=.2))
        m = StringModel("violin"); sets, _ = build_layers(m, g, False); dts = dts_of(g, BPM)
        tf = lambda i: sum(m.trans_parts(sets[i - 1], sets[i], dts[i - 1]).values()); nd = [s.node for s in sets]
        v = viterbi(nd, tf)[1]; b = brute_min(nd, tf); worst = max(worst, abs(v - b))
    print(f"   cuerda (4 notas, {[s.n for s in sets]} estados/capa): máx |Viterbi−bruta| = {worst:.2e}"); check(worst < 1e-9, "cuerda exacto")
    w2 = 0.0
    for key, ps in (("trompeta", [58, 66, 62, 70, 72, 61]), ("trombon", [46, 53, 50, 58, 55, 41]), ("trompa", [53, 60, 55, 65, 59, 48])):
        m = make_model(key); g = group_notes(_mk(ps, step=0.2, dur=.15)); sets, _ = build_layers(m, g, False); dts = dts_of(g, BPM)
        tf = lambda i: sum(m.trans_parts(sets[i - 1], sets[i], dts[i - 1]).values()); nd = [s.node for s in sets]
        d = abs(viterbi(nd, tf)[1] - brute_min(nd, tf)); w2 = max(w2, d)
    print(f"   metal (trompeta/trombón/trompa, 6 notas): máx diferencia = {w2:.2e}"); check(w2 < 1e-9, "metal exacto")
    seq = [(i * 1.0, i * 1.0 + (0.9 if i % 3 else 0.6), 70 + i) for i in range(9)]
    seq = [(a, o, p) for a, o, p in seq]; best = INF
    for kw in (dict(cap_s=2.5), dict(cap_s=3.0)):
        r = breath_dp(seq, 120, kw["cap_s"], 90, res=0.25)
        bf = min(breath_dp(seq, 120, kw["cap_s"], 90, res=0.25, force=[0] + list(d))["obj"] for d in itertools.product((0, 1, 2), repeat=8))
        best = min(best, abs(r["obj"] - bf)); print(f"   respiración (9 notas, aire {kw['cap_s']} s): DP {r['obj']:.4f} · bruta (3^8={3**8}) {bf:.4f} · decisiones {r['dec']}")
    check(best < 1e-9, "respiración exacta")
    hs = [[Note(i * .25, .2, p)] for i, p in enumerate([61, 62, 63, 61, 66, 60])]; hd = dts_of(hs, BPM); hr = harp_solve(hs, hd)
    opts = [harp_options(g) for g in hs]; hb = min(harp_solve(hs, hd, force=f) for f in itertools.product(*[range(len(o)) for o in opts]))
    print(f"   arpa (6 notas, 2187 estados): DP {hr['cost']:.4f} · bruta {hb:.4f}"); check(abs(hr["cost"] - hb) < 1e-9, "arpa exacta")
    hd1 = an("arpa", _mk([60, 62, 64, 65, 67, 69, 71, 72] * 2, step=.25)); hc = an("arpa", _mk([61, 62, 63, 64, 66, 68, 70, 71, 60, 63, 66, 69, 61, 64, 67, 70], step=.25))
    print(f"   arpa: escala diatónica {hd1['total']:.2f} vs cromática {hc['total']:.2f}"); check(hd1["total"] < hc["total"], "arpa: diatónico < cromático")
    print("3) Reparación (mín. D + λC) y comparación con playability_auditor --fix")
    def rep(key, notes, lam=1.0, bpm=BPM):
        b = an(key, notes, bpm); new, st = repair_notes(key, notes, bpm, lam); c = an(key, new, bpm)
        unch = sum(1 for n in new if any(abs(n.on - o.on) < 1e-6 and n.pitch == o.pitch for o in notes)) / max(len(notes), 1)
        pc = sum(1 for n in new if any(abs(n.on - o.on) < 1e-6 and (n.pitch - o.pitch) % 12 == 0 for o in notes)) / max(len(notes), 1)
        return b, c, st, unch, pc, new
    print("   λ    | caso            | coste antes→después | menos | notas conservadas | misma altura | misma clase de altura | recortes")
    res = {}
    trl = [58, 82, 59, 81, 61, 79, 62, 78] * 4                                      # trompeta: saltos de 2 octavas
    for name, key, notes, bp in (("violín saltos", "violin", _mk(leaps, step=0.25, dur=0.22), BPM), ("trompeta F#", "trompeta", _mk(hard_t, step=0.25, dur=0.22), BPM),
                             ("trompeta saltos", "trompeta", _mk(trl, step=0.25, dur=0.22), BPM), ("flauta 40 s", "flauta", long40, FB)):
        for lam in (0.3, 1.0, 3.0):
            b, c, st, unch, pc, new = rep(key, notes, lam, bp); res[(name, lam)] = (b, c, st, unch, pc)
            print(f"   {lam:<4} | {name:<15} | {b['total']:7.1f} → {c['total']:7.1f}   | {100*(1-c['total']/b['total']):4.0f}% | {100*st['n_out']/st['n_in']:5.0f}%            | {100*unch:5.0f}%       | {100*pc:5.0f}%                 | {st['trims']}")
    for name in ("violín saltos", "trompeta F#", "trompeta saltos", "flauta 40 s"):
        b, c, st, unch, pc = res[(name, 1.0)]
        check(c["total"] <= b["total"] + 1e-9, f"{name}: la reparación (λ=1) nunca empeora el coste")
    b, c, st, unch, pc = res[("violín saltos", 1.0)]
    check(c["total"] < 0.85 * b["total"] and st["n_out"] == st["n_in"] and pc == 1.0, f"violín: coste −{100*(1-c['total']/b['total']):.0f}% con el 100% de las notas y clases de altura")
    b, c, st, unch, pc = res[("flauta 40 s", 1.0)]
    check(c["total"] < 0.5 * b["total"] and st["n_out"] == st["n_in"] and st["trims"] >= 1, f"flauta 40 s: coste −{100*(1-c['total']/b['total']):.0f}% con {st['trims']} respiraciones abiertas y las mismas notas")
    b, c, st, unch, pc = res[("trompeta saltos", 1.0)]
    check(c["total"] < 0.9 * b["total"] and pc == 1.0, f"trompeta saltos de registro: coste −{100*(1-c['total']/b['total']):.0f}% (solo octavas)")
    # fuera de rango + acordes: reparación vs ‘fix’ mecánico del auditor
    outr = [55 + (i % 5) * 2 for i in range(16)]; outr[3] = 47; outr[9] = 107                       # violín fuera de rango
    chords = [Note(i * 0.5, 0.45, p) for i in range(12) for p in (55 + (i % 3), 62, 69, 76)]
    b, c, st, unch, pc, new = rep("violin", _mk(outr, step=0.5), 1.0)
    check(all(55 <= n.pitch <= 105 for n in new), f"violín fuera de rango: tras repair todo en rango (menos notas inviables: coste {b['total']:.0f}→{c['total']:.0f})")
    b, c, st, unch, pc, new = rep("violin", chords, 1.0)
    print(f"   acordes de 4 notas (violín): coste {b['total']:.1f} → {c['total']:.1f}, notas {st['n_in']}→{st['n_out']} (eliminadas {st['dropped']})")
    check(c["total"] < b["total"] and st["dropped"] > 0, "acordes de 4 notas: poda de notas no esenciales reduce el coste")
    if _pa is not None:
        d = tempfile.mkdtemp(); f = os.path.join(d, "v.mid"); o = os.path.join(d, "v_fix.mid")
        mix = _mk(leaps, step=0.25, dur=0.22); mix[5] = Note(mix[5].on, mix[5].dur, 107)
        write_notes(f, [mix], names=["Violín"], programs=[40])
        try:
            _pa.fix_midi(f, o); fx = read_notes(o)["notes"]; fixed = an("violin", fx); rp, st = repair_notes("violin", mix, BPM, 1.0); rr = an("violin", rp)
            base = an("violin", mix)
            print(f"   salto/rango violín: original {base['total']:.1f} · fix mecánico {fixed['total']:.1f} · repair {rr['total']:.1f}")
            check(rr["total"] < fixed["total"], "repair < fix mecánico del auditor (en coste ergonómico)")
        except Exception as e:
            print("   (comparación con fix_midi omitida:", e, ")")
    # E/S de extremo a extremo
    d = tempfile.mkdtemp(); f = os.path.join(d, "in.mid"); o = os.path.join(d, "out.mid")
    write_notes(f, [_mk(leaps, step=.25, dur=.22), long40], names=["Violín", "Flauta"], programs=[40, 73])
    class A: pass
    a = A(); a.midi, a.instrument, a.top, a.json, a.out, a.lam = f, [], 3, None, o, 1.0
    cmd_audit(a); cmd_repair(a); check(os.path.getsize(o) > 0 and len(read_notes(o)["notes"]) > 0, "E/S MIDI audit/repair de extremo a extremo")
    if fails: print("\nselftest FALLÓ:", fails); sys.exit(1)
    print("\nselftest OK")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for nm in ("audit", "fingering", "repair"):
        s = sp.add_parser(nm); s.add_argument("midi"); s.add_argument("--instrument", nargs="*", default=[], help="PISTA=clave (violin, trompeta…)")
        if nm == "audit": s.add_argument("--top", type=int, default=5); s.add_argument("--json")
        if nm == "fingering": s.add_argument("--json")
        if nm == "repair": s.add_argument("-o", "--out", required=True); s.add_argument("--lam", type=float, default=1.0)
    sp.add_parser("selftest"); a = ap.parse_args()
    {"audit": cmd_audit, "fingering": cmd_fingering, "repair": cmd_repair}.get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    main()
