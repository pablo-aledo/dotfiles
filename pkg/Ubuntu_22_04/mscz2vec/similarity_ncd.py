#!/usr/bin/env python3
"""
similarity_ncd.py — Similarity NCD: similitud entre MIDIs por compresión,
cross-entropía de n-gramas y alineamiento (con métrica aprendida) — fichero único
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
  QUÉ CARENCIA CUBRE
    mscz2vec / analyzer / select / corpus_explorer / reference_finder
    comparan MIDIs con UN vector global de rasgos + distancia euclídea o
    coseno. Un histograma pierde el ORDEN (dos temas con las mismas notas en
    otro orden son «iguales») y la ESTRUCTURA (repeticiones, frases), y si
    incluye clases de altura absolutas, un tema transpuesto parece otro.
    Esta herramienta mide similitud sobre la SECUENCIA, con tres familias:

    (a) Compresión. Cada MIDI se serializa a símbolos INVARIANTES a la
        transposición y al tempo global:
          · línea superior real (skyline: se descarta lo cubierto por una
            nota aguda que aún suena) tras reducir notas más cortas que
            --min-dur (adornos);
          · símbolo «joint» = intervalo (±12) × razón rítmica entre IOI
            consecutivos (log2 redondeado a medios, ±4); símbolo «pitch» =
            solo el intervalo (robusto a cambios rítmicos);
          · opcional (--chroma): cromas por compás relativos a la tónica
            estimada con mu_core.detect_key (máscara de las 3 clases más
            pesadas).
        NCD = (C(xy) − min(Cx,Cy)) / max(Cx,Cy) con lzma/bz2/zlib reales
        (C(xy) = mínimo de ambas concatenaciones).
        Cross-entropía condicional con un modelo propio Witten-Bell
        interpolado (orden ≤ 4, suavizado hacia uniforme 1/|V|):
            d(A,B) = ½ [ H(B|A)/H(B) + H(A|B)/H(A) ]
        H(B|A) = bits/símbolo de B con el modelo entrenado en A (estático);
        H(B) = bits/símbolo de B con un modelo adaptativo que parte de cero
        (código de longitud real, no sobreajustado). Variante `xent_ad`:
        el modelo de A sigue adaptándose mientras codifica B.

    (b) Estructural por alineamiento. Sobre la secuencia reducida (intervalo,
        razón rítmica): edit distance y DTW con coste musical (sustitución =
        0,6·|Δintervalo|/7 + 0,4·|Δrazón|/4; indel 0,6), vectorizados en
        numpy. Además Wasserstein-1 (transporte óptimo 1D) entre
        distribuciones de clases de altura en el círculo de 12 (mínimo sobre
        las 12 rotaciones → invariante a la transposición) y entre
        distribuciones de ataques dentro del compás (círculo).

    (c) Métrica aprendida. `learn` ajusta pesos NO negativos para combinar
        las distancias anteriores a partir de preferencias «a se parece más
        a b que a c» (JSON propio o tripletas sintéticas): regresión
        logística por gradiente proyectado (Adam) o perceptrón de ranking.

  COMANDOS:
    dist A.mid B.mid           todas las distancias entre dos MIDIs
    nearest Q.mid carpeta/     los N más cercanos (--top)
    matrix carpeta/ [--csv F]  matriz de distancias
    learn                      aprende pesos (--prefs JSON o --synthetic)
    eval                       recuperación sobre banco sintético: tabla
    selftest                   verificación con verdad conocida

  FORMATO --prefs: [{"a":"x.mid","b":"y.mid","c":"z.mid"}, ...] o [[a,b,c],…]

  LIMITACIONES (honestas)
    · La línea superior es una heurística: en polifonía densa o con la
      melodía en el bajo, la «melodía» extraída puede ser otra cosa.
    · La reducción de adornos por duración (--min-dur, en unidades
      normalizadas por el IOI típico) está calibrada con adornos sintéticos
      de 1/8 de pulso; adornos más largos no se eliminan.
    · La normalización de tempo es por potencias de 2 (IOI ponderado); un
      cambio de tempo no binario (×1,5) solo lo absorben las razones de IOI.
    · Con secuencias muy cortas (<~30 símbolos) NCD/cross-entropía son ruidosos.
    · Los bancos sintéticos usan un generador propio de temas de 8 compases;
      las cifras de `eval` NO son extrapolables a música real sin repetirlas
      con un corpus (p.ej. variantes de mutopia).
    · La métrica aprendida con pocas tripletas se sobreajusta; `eval` la
      prueba en un banco con otra semilla que el de entrenamiento.
"""
import argparse
import bz2
import csv
import glob
import json
import lzma
import math
import os
import sys
import zlib

import numpy as np

from mu_core import Note, read_notes, write_notes, detect_key, bars_of, die

MIN_DUR_DEF = 0.25
ORDER_DEF = 4
G_INDEL = 0.6
FEATS = ["ncd_lzma", "ncd_bz2", "ncd_zlib", "ncd_p", "xent", "xent_p", "xent_ad",
         "xent_c", "edit", "dtw", "w1pc", "w1on"]
# distancia por defecto cuando no hay pesos aprendidos (pesos unidad)
DEFAULT_W = {"ncd_bz2": 1.0, "xent": 1.0, "edit": 1.0}


# ────────────────────────────────────────────────────────────────────────────
# Serialización
# ────────────────────────────────────────────────────────────────────────────
def true_skyline(notes):
    """Línea superior: en cada ataque la nota más aguda, solo si no está
    cubierta por una nota más aguda que ya sonaba."""
    ns = sorted(notes, key=lambda n: (n.on, -n.pitch))
    groups = {}
    for n in ns:
        groups.setdefault(round(n.on, 4), []).append(n)
    out, active = [], []
    for t in sorted(groups):
        active = [a for a in active if a.off > t + 1e-6]
        top = max(groups[t], key=lambda n: n.pitch)
        if not active or top.pitch >= max(a.pitch for a in active):
            out.append(top)
        active.extend(groups[t])
    return out


def _wmedian_ioi(line):
    if len(line) < 3:
        return 1.0
    on = np.array([n.on for n in line])
    ioi = np.diff(on)
    ioi = ioi[ioi > 1e-4]
    if len(ioi) == 0:
        return 1.0
    o = np.sort(ioi)
    c = np.cumsum(o)
    return float(o[np.searchsorted(c, c[-1] / 2)])


def _scaled(notes, s):
    return [Note(n.on * s, n.dur * s, n.pitch, n.vel) for n in notes]


def normalize_notes(notes, min_dur=MIN_DUR_DEF, tempo_norm=True):
    """-> notas (copia) con tempo normalizado por potencia de 2 y sin adornos."""
    notes = [n for n in notes if n.dur > 1e-3]
    if not notes:
        return []
    s = 1.0
    if tempo_norm:
        s = 2.0 ** (-round(math.log2(max(1e-3, _wmedian_ioi(true_skyline(notes))))))
        base = [n for n in _scaled(notes, s) if n.dur >= min_dur]
        if len(base) >= 3:
            s *= 2.0 ** (-round(math.log2(max(1e-3, _wmedian_ioi(true_skyline(base))))))
    out = [n for n in _scaled(notes, s) if n.dur >= min_dur]
    return out


class Rep:
    """Representación de un MIDI: secuencias simbólicas + histogramas + vector
    base. Cachea modelos y tamaños comprimidos."""

    def __init__(self, notes, bar_beats=4.0, min_dur=MIN_DUR_DEF, tempo_norm=True, name=""):
        self.name = name
        self.raw = [n for n in notes if n.dur > 1e-3]
        nn = normalize_notes(self.raw, min_dur, tempo_norm)
        self.line = true_skyline(nn)
        if len(self.line) < 4:
            raise ValueError(f"{name or 'MIDI'}: línea melódica demasiado corta ({len(self.line)} notas)")
        pit = np.array([n.pitch for n in self.line])
        on = np.array([n.on for n in self.line])
        ioi = np.append(np.diff(on), max(self.line[-1].dur, 0.25))
        ioi = np.maximum(ioi, 1e-3)
        self.iv = np.clip(np.diff(pit), -12, 12).astype(int)
        self.rc = np.clip(np.round(2 * np.log2(ioi[1:] / ioi[:-1])), -4, 4).astype(int)
        self.joint = [int((a + 12) * 9 + (b + 4)) for a, b in zip(self.iv, self.rc)]
        self.pitch = [int(a + 12) for a in self.iv]
        # croma por compás relativo a la tónica
        tonic, _, _ = detect_key(nn)
        self.chroma = []
        bb = bar_beats
        nb = max(1, int(math.ceil(max(n.off for n in nn) / bb - 1e-9)))
        h = np.zeros((nb, 12))
        for n in nn:
            b = int(n.on // bb)
            if 0 <= b < nb:
                h[b, (n.pitch - tonic) % 12] += n.dur
        for row in h:
            if row.sum() <= 0:
                continue
            top = np.argsort(-row)[:3]
            self.chroma.append(int(sum(1 << int(k) for k in top if row[k] > 0)))
        # histogramas para Wasserstein
        pc = np.zeros(12)
        for n in nn:
            pc[n.pitch % 12] += n.dur
        self.pc = pc / max(pc.sum(), 1e-9)
        ob = np.zeros(16)
        for n in nn:
            ob[int(((n.on % bb) / bb) * 16 + 1e-6) % 16] += 1
        self.onb = ob / max(ob.sum(), 1e-9)
        # vector global tipo mscz2vec (BASELINE; sobre notas crudas, sin normalizar)
        self.vec = global_vector(self.raw)
        self._clen = {}
        self._models = {}

    def bytes_of(self, stream):
        if stream == "joint":
            return bytes(self.joint)
        if stream == "pitch":
            return bytes(self.pitch)
        raise KeyError(stream)

    def model(self, stream):
        if stream not in self._models:
            seq, V = self.seqV(stream)
            m = WBModel(ORDER_DEF, V)
            m.train(seq)
            self._models[stream] = m
        return self._models[stream]

    def seqV(self, stream):
        return {"joint": (self.joint, 256), "pitch": (self.pitch, 32),
                "chroma": (self.chroma, 4096)}[stream]


def global_vector(notes):
    """Baseline tipo mscz2vec: hist. de intervalos de la línea superior (25),
    clases de altura ABSOLUTAS ponderadas por duración (12) y duraciones (8)."""
    line = true_skyline(notes)
    iv = np.zeros(25)
    for a, b in zip(line[:-1], line[1:]):
        iv[int(np.clip(b.pitch - a.pitch, -12, 12)) + 12] += 1
    pc = np.zeros(12)
    du = np.zeros(8)
    for n in notes:
        pc[n.pitch % 12] += n.dur
        du[int(np.clip(round(math.log2(max(n.dur, 0.125)) + 3), 0, 7))] += 1
    nz = lambda v: v / max(v.sum(), 1e-9)
    return np.concatenate([nz(iv), nz(pc), nz(du)])


# ────────────────────────────────────────────────────────────────────────────
# Modelo Witten-Bell interpolado
# ────────────────────────────────────────────────────────────────────────────
class WBModel:
    def __init__(self, order=ORDER_DEF, V=256):
        self.order, self.V = order, V
        self.c = {}     # ctx(tuple) -> {sym: count}
        self.tot = {}   # ctx -> total

    def _upd(self, hist, s, log=None):
        for k in range(0, min(self.order, len(hist)) + 1):
            ctx = tuple(hist[len(hist) - k:]) if k else ()
            d = self.c.setdefault(ctx, {})
            d[s] = d.get(s, 0) + 1
            self.tot[ctx] = self.tot.get(ctx, 0) + 1
            if log is not None:
                log.append((ctx, s))

    def _undo(self, log):
        for ctx, s in log:
            d = self.c[ctx]
            d[s] -= 1
            if d[s] == 0:
                del d[s]
                if not d:
                    del self.c[ctx]
            self.tot[ctx] -= 1
            if self.tot[ctx] == 0:
                del self.tot[ctx]

    def train(self, seq):
        for i, s in enumerate(seq):
            self._upd(seq[max(0, i - self.order):i], s)

    def prob(self, hist, s):
        p = 1.0 / self.V
        for k in range(0, min(self.order, len(hist)) + 1):
            ctx = tuple(hist[len(hist) - k:]) if k else ()
            d = self.c.get(ctx)
            if d is None:
                break
            T, N = len(d), self.tot[ctx]
            p = (d.get(s, 0) + T * p) / (N + T)
        return p

    def bits(self, seq, adapt=False):
        """bits/símbolo de seq. adapt=True: el modelo sigue aprendiendo (se
        deshace al terminar, el modelo queda intacto)."""
        log = [] if adapt else None
        tot = 0.0
        for i, s in enumerate(seq):
            h = seq[max(0, i - self.order):i]
            tot -= math.log2(self.prob(h, s))
            if adapt:
                self._upd(h, s, log)
        if adapt:
            self._undo(log)
        return tot / max(1, len(seq))


def self_bits(seq, V):
    m = WBModel(ORDER_DEF, V)
    tot = 0.0
    for i, s in enumerate(seq):
        h = seq[max(0, i - ORDER_DEF):i]
        tot -= math.log2(m.prob(h, s))
        m._upd(h, s)
    return tot / max(1, len(seq))


def xent_dist(ra, rb, stream, adapt=False):
    seqA, V = ra.seqV(stream)
    seqB, _ = rb.seqV(stream)
    if not seqA or not seqB:
        return 1.0
    hA = ra._clen.setdefault(("self", stream), self_bits(seqA, V))
    hB = rb._clen.setdefault(("self", stream), self_bits(seqB, V))
    hBA = ra.model(stream).bits(seqB, adapt)
    hAB = rb.model(stream).bits(seqA, adapt)
    return 0.5 * (hBA / max(hB, 1e-6) + hAB / max(hA, 1e-6))


# ────────────────────────────────────────────────────────────────────────────
# NCD
# ────────────────────────────────────────────────────────────────────────────
_LZ = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": 1 << 16}]


def _comp(data, comp):
    if comp == "zlib":
        return len(zlib.compress(data, 9))
    if comp == "bz2":
        return len(bz2.compress(data, 9))
    return len(lzma.compress(data, format=lzma.FORMAT_RAW, filters=_LZ))


def ncd(ra, rb, stream="joint", comp="lzma"):
    x, y = ra.bytes_of(stream), rb.bytes_of(stream)
    cx = ra._clen.setdefault((comp, stream), _comp(x, comp))
    cy = rb._clen.setdefault((comp, stream), _comp(y, comp))
    cxy = min(_comp(x + y, comp), _comp(y + x, comp))
    return (cxy - min(cx, cy)) / max(cx, cy)


# ────────────────────────────────────────────────────────────────────────────
# Alineamiento (vectorizado con gaps lineales / prefijos)
# ────────────────────────────────────────────────────────────────────────────
def _subcost(a, b):
    di = np.minimum(np.abs(a.iv[:, None] - b.iv[None, :]), 7) / 7.0
    dr = np.minimum(np.abs(a.rc[:, None] - b.rc[None, :]), 4) / 4.0
    return 0.6 * di + 0.4 * dr


def edit_dist(a, b, g=G_INDEL):
    C = _subcost(a, b)
    n, m = C.shape
    k = np.arange(m + 1)
    prev = g * k
    for i in range(n):
        E = np.empty(m + 1)
        E[0] = (i + 1) * g
        E[1:] = np.minimum(prev[1:] + g, prev[:-1] + C[i])
        prev = np.minimum.accumulate(E - k * g) + k * g
    return float(prev[m] / max(n, m))


def dtw_dist(a, b):
    C = _subcost(a, b)
    n, m = C.shape
    prev = np.full(m, np.inf)
    for i in range(n):
        sh = np.empty(m)
        sh[0] = 0.0 if i == 0 else np.inf
        sh[1:] = prev[:-1]
        E = np.minimum(prev, sh)
        S = np.cumsum(C[i])
        D = S + np.minimum.accumulate(E - (S - C[i]))
        prev = D
    return float(prev[m - 1] / (n + m))


def w1_circle(p, q):
    d = np.cumsum(p - q)
    return float(np.abs(d - np.median(d)).sum())


def w1_pc(ra, rb):
    return min(w1_circle(ra.pc, np.roll(rb.pc, r)) for r in range(12)) / 12.0


def w1_onset(ra, rb):
    return w1_circle(ra.onb, rb.onb) / 16.0


def baseline_dist(ra, rb):
    return float(np.linalg.norm(ra.vec - rb.vec))


def pair_features(ra, rb):
    f = {}
    f["ncd_lzma"] = ncd(ra, rb, "joint", "lzma")
    f["ncd_bz2"] = ncd(ra, rb, "joint", "bz2")
    f["ncd_zlib"] = ncd(ra, rb, "joint", "zlib")
    f["ncd_p"] = ncd(ra, rb, "pitch", "bz2")
    f["xent"] = xent_dist(ra, rb, "joint")
    f["xent_p"] = xent_dist(ra, rb, "pitch")
    f["xent_ad"] = xent_dist(ra, rb, "joint", adapt=True)
    f["xent_c"] = xent_dist(ra, rb, "chroma") if ra.chroma and rb.chroma else 2.0
    f["edit"] = edit_dist(ra, rb)
    f["dtw"] = dtw_dist(ra, rb)
    f["w1pc"] = w1_pc(ra, rb)
    f["w1on"] = w1_onset(ra, rb)
    f["base"] = baseline_dist(ra, rb)
    return f


def combine(f, weights, scales=None):
    s = 0.0
    for k, w in weights.items():
        s += w * f[k] / (scales[k] if scales else 1.0)
    return s


# ────────────────────────────────────────────────────────────────────────────
# Banco sintético
# ────────────────────────────────────────────────────────────────────────────
def _patterns():
    pats = {}
    def rec(rem, cur):
        if rem == 0:
            pats.setdefault(len(cur), []).append(tuple(x * 0.5 for x in cur))
            return
        for p in (1, 2, 3, 4):
            if p <= rem:
                rec(rem - p, cur + [p])
    rec(8, [])
    return pats
PATS = _patterns()
MAJ = [0, 2, 4, 5, 7, 9, 11]
MIN = [0, 2, 3, 5, 7, 8, 10]


def _deg2pitch(deg, scale, tonic):
    o, d = divmod(deg, 7)
    return tonic + 12 * o + scale[d]


def gen_theme(rng, bars=8):
    """Tema de 8 compases (forma A B A C A B D E) con bajo y acorde.
    -> dict(bars=[(pitches, durs)], tonic, scale, notes)"""
    scale = MAJ if rng.random() < 0.6 else MIN
    tonic = int(rng.integers(0, 12))
    letters = {}
    form = "ABACABDE"[:bars]
    deg = 7 + int(rng.integers(0, 4))
    for L in sorted(set(form)):
        n = int(rng.integers(3, 8))
        durs = PATS[n][int(rng.integers(len(PATS[n])))]
        ds = []
        for _ in range(n):
            deg = int(np.clip(deg + rng.choice([-3, -2, -1, -1, 0, 1, 1, 2, 3]), 3, 13))
            ds.append(deg)
        letters[L] = (ds, durs)
    return dict(form=form, letters=letters, tonic=tonic, scale=scale)


def theme_notes(th, rhythm_alt=None, rng=None):
    """Genera las notas (melodía + acompañamiento). rhythm_alt: prob. de
    redibujar el ritmo de un compás (misma cantidad de notas)."""
    scale, tonic = th["scale"], 60 + th["tonic"] - 12 + 12  # tónica 60..71
    mel, acc = [], []
    for b, L in enumerate(th["form"]):
        ds, durs = th["letters"][L]
        if rhythm_alt and rng.random() < rhythm_alt:
            opts = [p for p in PATS[len(ds)] if p != tuple(durs)]
            if opts:
                durs = opts[int(rng.integers(len(opts)))]
        t = 4.0 * b
        for d, du in zip(ds, durs):
            mel.append(Note(t, du, _deg2pitch(d, scale, tonic) + 0, 90))
            t += du
        r = tonic - 24 + (scale[[0, 3, 4, 0][b % 4]])
        acc.append(Note(4.0 * b, 4.0, r, 70))
        acc.append(Note(4.0 * b, 4.0, r + 12 + scale[2] - scale[[0, 3, 4, 0][b % 4]] + 0 if False else r + 19, 60))
    return mel, acc


def make_variant(th, kind, rng):
    if kind == "transposed":
        mel, acc = theme_notes(th)
        k = int(rng.choice([-6, -5, -4, -3, -2, -1, 1, 2, 3, 4, 5, 6]))
        return [Note(n.on, n.dur, n.pitch + k, n.vel) for n in mel + acc]
    if kind == "tempo":
        mel, acc = theme_notes(th)
        s = 0.5 if rng.random() < 0.5 else 2.0
        return [Note(n.on * s, n.dur * s, n.pitch, n.vel) for n in mel + acc]
    if kind == "ornamented":
        mel, acc = theme_notes(th)
        out = []
        for i, n in enumerate(mel):
            if i > 0 and rng.random() < 0.35 and out[-1].dur > 0.25:
                prev = out[-1]
                g = 0.125
                prev.dur -= g
                out.append(Note(n.on - g, g, n.pitch + int(rng.choice([-2, -1, 1, 2])), 70))
            out.append(Note(n.on, n.dur, n.pitch, n.vel))
        return out + acc
    if kind == "rhythm":
        mel, acc = theme_notes(th, rhythm_alt=0.5, rng=rng)
        return mel + acc
    if kind == "reordered":
        mel, acc = theme_notes(th)
        return [Note((n.on + 16.0) % 32.0, n.dur, n.pitch, n.vel) for n in mel + acc]
    if kind == "composite":   # transpuesta + tempo + ornamentada a la vez
        ns = make_variant(th, "ornamented", rng)
        k = int(rng.choice([-5, -3, -2, 2, 3, 5])); s = 0.5 if rng.random() < 0.5 else 2.0
        return [Note(n.on * s, n.dur * s, n.pitch + k, n.vel) for n in ns]
    raise KeyError(kind)


VARIANTS = ["transposed", "tempo", "ornamented", "rhythm", "reordered", "composite"]


def make_bank(n_themes, n_distract, seed):
    rng = np.random.default_rng(seed)
    items = []   # (label, kind, notes)
    for i in range(n_themes):
        th = gen_theme(rng)
        m, a = theme_notes(th)
        items.append((i, "orig", m + a))
        for k in VARIANTS:
            items.append((i, k, make_variant(th, k, rng)))
    for j in range(n_distract):
        th = gen_theme(rng)
        m, a = theme_notes(th)
        items.append((-1 - j, "distractor", m + a))
    return items


def bank_features(items):
    """Features de cada original contra todos los elementos (≠ él mismo)."""
    reps = [Rep(n) for _, _, n in items]
    out = {}
    for qi, (lab, kind, _) in enumerate(items):
        if kind != "orig":
            continue
        for j in range(len(items)):
            if j == qi:
                continue
            out[(qi, j)] = pair_features(reps[qi], reps[j])
    return reps, out


# ────────────────────────────────────────────────────────────────────────────
# Aprendizaje de la métrica
# ────────────────────────────────────────────────────────────────────────────
def learn_weights(F_ab, F_ac, names, algo="logistic", iters=600, l2=1e-3, seed=0):
    """F_ab, F_ac: (T,K) características de (a,b) y (a,c), b más cercano que c.
    Minimiza logística(w·(f_ac − f_ab)) con w ≥ 0 (proyectado)."""
    X = np.asarray(F_ac) - np.asarray(F_ab)   # queremos w·X > 0
    T, K = X.shape
    w = np.full(K, 1.0 / K)
    if algo == "perceptron":
        rng = np.random.default_rng(seed)
        wavg = np.zeros(K)
        for ep in range(60):
            for i in rng.permutation(T):
                if w @ X[i] <= 0.05 * np.abs(X[i]).mean():
                    w = np.maximum(0, w + 0.05 * X[i])
            wavg += w
        w = wavg / 60
    else:
        m = np.zeros(K); v = np.zeros(K); lr = 0.05
        for t in range(1, iters + 1):
            z = X @ w
            g = -(X * (1 / (1 + np.exp(np.clip(z, -30, 30))))[:, None]).mean(0) + l2 * w
            m = 0.9 * m + 0.1 * g
            v = 0.999 * v + 0.001 * g * g
            w = np.maximum(0, w - lr * (m / (1 - 0.9 ** t)) / (np.sqrt(v / (1 - 0.999 ** t)) + 1e-8))
    acc = float(np.mean(X @ w > 0))
    return w, acc


def triplet_matrix(feats, names, scales, triplets):
    A = np.array([[feats[b][k] / scales[k] for k in names] for (a, b, c) in triplets])
    B = np.array([[feats[c][k] / scales[k] for k in names] for (a, b, c) in triplets])
    return A, B


def synthetic_triplets(items, feats, rng, per=6):
    """tripletas (a=original, b=variante del mismo tema, c=otro tema/distractor)
    -> pares de claves (qi,j)."""
    trip = []
    for (qi, j) in list(feats.keys()):
        pass
    origs = [i for i, it in enumerate(items) if it[1] == "orig"]
    for qi in origs:
        pos = [j for j, it in enumerate(items) if it[0] == items[qi][0] and it[1] != "orig"]
        neg = [j for j, it in enumerate(items) if it[0] != items[qi][0]]
        for b in pos:
            for c in rng.choice(neg, size=min(per, len(neg)), replace=False):
                trip.append(((qi, b), (qi, int(c))))
    return trip


def fit_from_bank(items, feats, names, algo="logistic", seed=0):
    rng = np.random.default_rng(seed)
    allf = np.array([[f[k] for k in names] for f in feats.values()])
    scales = {k: float(max(allf[:, i].std(), 1e-6)) for i, k in enumerate(names)}
    trip = synthetic_triplets(items, feats, rng)
    X_ab = np.array([[feats[ab][k] / scales[k] for k in names] for ab, _ in trip])
    X_ac = np.array([[feats[ac][k] / scales[k] for k in names] for _, ac in trip])
    w, acc = learn_weights(X_ab, X_ac, names, algo)
    return dict(names=list(names), weights={k: float(x) for k, x in zip(names, w)},
                scales=scales, train_triplets=len(trip), train_acc=acc, algo=algo)


def load_weights(path):
    with open(path) as fh:
        j = json.load(fh)
    return {k: v for k, v in j["weights"].items() if v > 0}, j["scales"]


# ────────────────────────────────────────────────────────────────────────────
# Evaluación de recuperación
# ────────────────────────────────────────────────────────────────────────────
def eval_bank(items, feats, methods):
    """methods: {nombre: f(featdict)->distancia}. Devuelve tabla
    {metodo: {tipo: p@1, 'MIX_p1', 'MIX_mrr'}}."""
    origs = [i for i, it in enumerate(items) if it[1] == "orig"]
    res = {m: {} for m in methods}
    for m, fn in methods.items():
        for kind in VARIANTS + ["MIX"]:
            hits, rr = [], []
            for qi in origs:
                lab = items[qi][0]
                db = [j for j, it in enumerate(items)
                      if it[1] == "distractor" or (it[1] == kind if kind != "MIX" else it[1] in VARIANTS)
                      or (it[1] in VARIANTS and kind == "MIX")]
                db = [j for j in db if (qi, j) in feats]
                d = np.array([fn(feats[(qi, j)]) for j in db])
                order = np.argsort(d, kind="stable")
                rel = np.array([items[db[o]][0] == lab for o in order])
                first = int(np.argmax(rel)) if rel.any() else len(rel)
                hits.append(first == 0)
                rr.append(1.0 / (first + 1))
            res[m][kind + "_p1"] = float(np.mean(hits))
            res[m][kind + "_mrr"] = float(np.mean(rr))
    return res


def format_table(res):
    cols = VARIANTS + ["MIX"]
    hdr = f"{'método':<14}" + "".join(f"{c[:10]:>11}" for c in cols) + f"{'MIX MRR':>10}"
    lines = [hdr, "-" * len(hdr)]
    for m, r in res.items():
        lines.append(f"{m:<14}" + "".join(f"{r[c + '_p1']:>11.2f}" for c in cols) + f"{r['MIX_mrr']:>10.3f}")
    return "\n".join(lines)


def standard_methods(learned=None):
    ms = {"baseline": lambda f: f["base"], "ncd_lzma": lambda f: f["ncd_lzma"],
          "ncd_bz2": lambda f: f["ncd_bz2"], "ncd_zlib": lambda f: f["ncd_zlib"],
          "ncd_pitch": lambda f: f["ncd_p"], "xent": lambda f: f["xent"],
          "xent_pitch": lambda f: f["xent_p"], "xent_adapt": lambda f: f["xent_ad"],
          "xent_chroma": lambda f: f["xent_c"], "edit": lambda f: f["edit"],
          "dtw": lambda f: f["dtw"], "w1_pc": lambda f: f["w1pc"], "w1_onset": lambda f: f["w1on"]}
    if learned:
        w, sc = learned
        ms["aprendida"] = lambda f: combine(f, w, sc)
    return ms


def run_eval(n_themes, n_distract, seed, train_seed, algo, verbose=True, save=None):
    import time
    t0 = time.time()
    tr_items = make_bank(max(8, n_themes // 2 + 4), max(8, n_distract // 2 + 4), train_seed)
    _, tr_feats = bank_features(tr_items)
    names = [k for k in FEATS]
    model = fit_from_bank(tr_items, tr_feats, names, algo)
    if save:
        with open(save, "w") as fh:
            json.dump(model, fh, indent=1)
    items = make_bank(n_themes, n_distract, seed)
    _, feats = bank_features(items)
    w = {k: v for k, v in model["weights"].items() if v > 0}
    res = eval_bank(items, feats, standard_methods((w, model["scales"])))
    if verbose:
        print(f"Banco de test: {n_themes} temas × (orig + {len(VARIANTS)} variantes) + {n_distract} distractores "
              f"(semilla {seed}); aprendida en otro banco (semilla {train_seed}, "
              f"{model['train_triplets']} tripletas, acierto de entrenamiento {model['train_acc']:.3f})")
        print("p@1 por tipo de variante (la base de datos = variantes de ese tipo + distractores); MIX = todas")
        print(format_table(res))
        print("Pesos aprendidos (≥0, sobre distancias normalizadas por su desviación):")
        print("  " + ", ".join(f"{k}={v:.2f}" for k, v in sorted(model['weights'].items(), key=lambda x: -x[1]) if v > 1e-3))
        print(f"({time.time() - t0:.0f}s)")
    return res, model


# ────────────────────────────────────────────────────────────────────────────
# CLI
# ────────────────────────────────────────────────────────────────────────────
def load_rep(path, args):
    info = read_notes(path)
    return Rep(info["notes"], info["bar_beats"], getattr(args, "min_dur", MIN_DUR_DEF),
               not getattr(args, "no_tempo_norm", False), os.path.basename(path))


def metric_fn(args):
    if getattr(args, "weights", None):
        w, sc = load_weights(args.weights)
        return (lambda f: combine(f, w, sc)), "aprendida"
    m = getattr(args, "metric", None)
    if m and m != "default":
        return (lambda f: f[m]), m
    return (lambda f: combine(f, DEFAULT_W)), "media(ncd_bz2,xent,edit)"


def cmd_dist(args):
    a, b = load_rep(args.a, args), load_rep(args.b, args)
    f = pair_features(a, b)
    print(f"{os.path.basename(args.a)} ↔ {os.path.basename(args.b)}  "
          f"(líneas: {len(a.line)} / {len(b.line)} notas)")
    for k in FEATS + ["base"]:
        print(f"  {k:<10}{f[k]:8.4f}")
    fn, nm = metric_fn(args)
    print(f"  COMBINADA [{nm}] = {fn(f):.4f}")
    return 0


def _midis(folder):
    fs = []
    for ext in ("*.mid", "*.midi", "*.MID"):
        fs += glob.glob(os.path.join(folder, "**", ext), recursive=True)
    return sorted(set(fs))


def cmd_nearest(args):
    q = load_rep(args.query, args)
    fn, nm = metric_fn(args)
    res = []
    for p in _midis(args.folder):
        if os.path.abspath(p) == os.path.abspath(args.query):
            continue
        try:
            res.append((fn(pair_features(q, load_rep(p, args))), p))
        except Exception as e:
            print(f"  (omitido {p}: {e})", file=sys.stderr)
    res.sort()
    print(f"Más cercanos a {os.path.basename(args.query)} con métrica {nm}:")
    for d, p in res[:args.top]:
        print(f"  {d:8.4f}  {p}")
    return 0


def cmd_matrix(args):
    fs = _midis(args.folder)
    reps, ok = [], []
    for p in fs:
        try:
            reps.append(load_rep(p, args)); ok.append(p)
        except Exception as e:
            print(f"  (omitido {p}: {e})", file=sys.stderr)
    fn, nm = metric_fn(args)
    n = len(reps)
    M = np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            M[i, j] = M[j, i] = fn(pair_features(reps[i], reps[j]))
    names = [os.path.basename(p) for p in ok]
    if args.csv:
        with open(args.csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow([""] + names)
            for i in range(n):
                w.writerow([names[i]] + [f"{x:.5f}" for x in M[i]])
        print(f"→ {args.csv}  ({n}×{n}, métrica {nm})")
    else:
        print(f"Matriz {n}×{n} (métrica {nm})")
        for i in range(n):
            print(f"{names[i][:24]:<25}" + " ".join(f"{x:6.3f}" for x in M[i]))
    return 0


def cmd_learn(args):
    names = FEATS
    if args.prefs:
        with open(args.prefs) as fh:
            prefs = json.load(fh)
        trip = [(p["a"], p["b"], p["c"]) if isinstance(p, dict) else tuple(p) for p in prefs]
        cache = {}
        def rep(p):
            if p not in cache:
                cache[p] = load_rep(p, args)
            return cache[p]
        fab, fac = [], []
        for a, b, c in trip:
            fa, fb, fc = rep(a), rep(b), rep(c)
            fab.append(pair_features(fa, fb)); fac.append(pair_features(fa, fc))
        allf = np.array([[f[k] for k in names] for f in fab + fac])
        scales = {k: float(max(allf[:, i].std(), 1e-6)) for i, k in enumerate(names)}
        Xab = np.array([[f[k] / scales[k] for k in names] for f in fab])
        Xac = np.array([[f[k] / scales[k] for k in names] for f in fac])
        w, acc = learn_weights(Xab, Xac, names, args.algo)
        model = dict(names=names, weights={k: float(x) for k, x in zip(names, w)}, scales=scales,
                     train_triplets=len(trip), train_acc=acc, algo=args.algo)
    else:
        items = make_bank(args.themes, args.themes, args.seed)
        _, feats = bank_features(items)
        model = fit_from_bank(items, feats, names, args.algo, args.seed)
    with open(args.out, "w") as fh:
        json.dump(model, fh, indent=1)
    print(f"Aprendida con {model['train_triplets']} tripletas ({args.algo}); "
          f"acierto en entrenamiento {model['train_acc']:.3f}")
    for k, v in sorted(model["weights"].items(), key=lambda x: -x[1]):
        if v > 1e-3:
            print(f"  {k:<10}{v:7.3f}")
    print(f"→ {args.out}")
    return 0


def cmd_eval(args):
    run_eval(args.themes, args.distractors, args.seed, args.train_seed, args.algo, save=args.save)
    return 0


def cmd_selftest(args):
    import tempfile
    fails = []
    def check(cond, msg):
        print(("  OK   " if cond else "  FALLA ") + msg)
        if not cond:
            fails.append(msg)

    print("1) E/S MIDI + invariancias (verdad conocida)")
    rng = np.random.default_rng(5)
    th = gen_theme(rng)
    mel, acc = theme_notes(th)
    th2 = gen_theme(rng)
    m2, a2 = theme_notes(th2)
    with tempfile.TemporaryDirectory() as td:
        pA, pT, pD = (os.path.join(td, x) for x in ("a.mid", "t.mid", "d.mid"))
        write_notes(pA, [mel, acc]); write_notes(pD, [m2, a2])
        write_notes(pT, [[Note(n.on, n.dur, n.pitch + 5) for n in mel], [Note(n.on, n.dur, n.pitch + 5) for n in acc]])
        ns = lambda: argparse.Namespace()
        A, T, D = load_rep(pA, ns()), load_rep(pT, ns()), load_rep(pD, ns())
        fAT, fAD, fAA = pair_features(A, T), pair_features(A, D), pair_features(A, A)
        check(len(A.line) == len(mel), f"línea extraída = melodía original ({len(A.line)}/{len(mel)} notas)")
        for k in ("ncd_lzma", "ncd_bz2", "ncd_zlib", "xent", "xent_p", "edit", "dtw", "w1pc"):
            print(f"       {k:<9} A↔A={fAA[k]:.3f}  A↔transp.={fAT[k]:.3f}  A↔otro={fAD[k]:.3f}")
        for k in ("ncd_bz2", "xent", "xent_p", "edit", "dtw", "w1pc"):
            check(fAT[k] < fAD[k], f"{k}: transpuesta ({fAT[k]:.3f}) más cercana que distinta ({fAD[k]:.3f})")
        check(fAT["edit"] < 1e-9 and fAT["dtw"] < 1e-9 and fAT["w1pc"] < 1e-9,
              "edit/dtw/w1pc exactamente 0 ante transposición")
        check(fAT["base"] > 0.05, f"baseline global NO es invariante a transposición (d={fAT['base']:.3f})")
        # orden: mismas notas, otro orden -> el histograma no lo ve, la secuencia sí
        idx = list(range(len(mel)))
        rr = np.random.default_rng(1).permutation(idx)
        shuf = []
        t = 0.0
        for i in rr:
            shuf.append(Note(t, mel[i].dur, mel[i].pitch)); t += mel[i].dur
        S = Rep(shuf + acc)
        fAS = pair_features(A, S)
        check(fAS["base"] < fAD["base"] * 1.5 and fAS["edit"] > fAT["edit"],
              f"orden barajado: edit={fAS['edit']:.3f} > transp={fAT['edit']:.3f}; baseline={fAS['base']:.3f}")

    print("2) Modelo Witten-Bell: probabilidades suman 1 y aprende")
    m = WBModel(4, 256)
    seq = [1, 2, 3, 1, 2, 3, 1, 2, 3, 1, 2, 3]
    m.train(seq)
    tot = sum(m.prob([1, 2, 3], s) for s in range(256))
    check(abs(tot - 1) < 1e-9, f"Σ_s P(s|ctx)=1 (={tot:.12f})")
    check(m.bits([1, 2, 3, 1, 2, 3]) < m.bits([3, 3, 1, 1, 2, 2]) and m.bits([1, 2, 3]) < 8,
          "bits/símbolo menor sobre secuencia conocida que sobre una barajada")
    c0 = dict(m.tot)
    m.bits([1, 2, 3, 3, 3], adapt=True)
    check(c0 == m.tot, "adapt=True deja el modelo intacto")

    print("3) Banco sintético: recuperación y métrica aprendida (entrena semilla 11, prueba semilla 12)")
    res, model = run_eval(16, 16, 12, 11, "logistic")
    w, sc = {k: v for k, v in model["weights"].items() if v > 0}, model["scales"]
    best_single = max(res[m]["MIX_mrr"] for m in res if m not in ("baseline", "aprendida"))
    check(res["xent"]["transposed_p1"] >= 0.9, f"xent p@1 en transpuestas = {res['xent']['transposed_p1']:.2f} ≥ 0.9")
    check(res["ncd_bz2"]["transposed_p1"] >= 0.9, f"ncd_bz2 p@1 en transpuestas = {res['ncd_bz2']['transposed_p1']:.2f} ≥ 0.9")
    check(res["baseline"]["transposed_p1"] < res["xent"]["transposed_p1"],
          f"baseline en transpuestas ({res['baseline']['transposed_p1']:.2f}) < xent")
    check(res["aprendida"]["MIX_mrr"] >= best_single - 0.05,
          f"aprendida MRR={res['aprendida']['MIX_mrr']:.3f} ≥ mejor única−0.05 ({best_single:.3f})")
    check(res["aprendida"]["composite_p1"] > res["baseline"]["composite_p1"],
          f"variante compuesta: aprendida p@1 {res['aprendida']['composite_p1']:.2f} > baseline {res['baseline']['composite_p1']:.2f}")

    print("4) learn con preferencias JSON sobre ficheros MIDI")
    with tempfile.TemporaryDirectory() as td:
        its = make_bank(5, 4, 3)
        paths = []
        for i, (lab, kind, ns_) in enumerate(its):
            p = os.path.join(td, f"{i}.mid")
            write_notes(p, [[n for n in ns_ if n.pitch > 62], [n for n in ns_ if n.pitch <= 62]])
            paths.append(p)
        prefs = []
        for qi, it in enumerate(its):
            if it[1] != "orig":
                continue
            for j, jt in enumerate(its):
                if jt[0] == it[0] and jt[1] != "orig":
                    for c in [k for k, kt in enumerate(its) if kt[0] != it[0]][:3]:
                        prefs.append({"a": paths[qi], "b": paths[j], "c": paths[c]})
        pj, wj = os.path.join(td, "p.json"), os.path.join(td, "w.json")
        json.dump(prefs, open(pj, "w"))
        rc = main(["learn", "--prefs", pj, "--out", wj])
        check(rc == 0 and os.path.exists(wj), "learn --prefs escribe pesos")
        w2, _ = load_weights(wj)
        check(all(v >= 0 for v in w2.values()) and len(w2) > 0, "pesos no negativos")
        rc = main(["nearest", paths[0], td, "--top", "3", "--weights", wj])
        check(rc == 0, "nearest con pesos aprendidos")
    print("RESULTADO:", "OK" if not fails else f"{len(fails)} FALLO(S)")
    return 1 if fails else 0


def build_parser():
    ap = argparse.ArgumentParser(prog="similarity_ncd.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--min-dur", type=float, default=MIN_DUR_DEF, help="reducción de adornos (pulsos normalizados)")
        p.add_argument("--no-tempo-norm", action="store_true", help="no normalizar el tempo")
        p.add_argument("--weights", default=None, help="JSON de `learn` (métrica aprendida)")
        p.add_argument("--metric", default="default", choices=["default"] + FEATS + ["base"],
                       help="métrica simple en vez de la combinada")
    p = sub.add_parser("dist", help="distancias entre dos MIDIs"); p.add_argument("a"); p.add_argument("b")
    common(p); p.set_defaults(func=cmd_dist)
    p = sub.add_parser("nearest", help="más cercanos de una carpeta"); p.add_argument("query"); p.add_argument("folder")
    p.add_argument("--top", type=int, default=5); common(p); p.set_defaults(func=cmd_nearest)
    p = sub.add_parser("matrix", help="matriz de distancias"); p.add_argument("folder")
    p.add_argument("--csv", default=None); common(p); p.set_defaults(func=cmd_matrix)
    p = sub.add_parser("learn", help="aprende pesos de la métrica combinada")
    p.add_argument("--prefs", default=None, help="JSON de tripletas (a,b,c)")
    p.add_argument("--themes", type=int, default=16, help="temas del banco sintético si no hay --prefs")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--algo", choices=["logistic", "perceptron"], default="logistic")
    p.add_argument("--out", default="similarity_weights.json")
    common(p); p.set_defaults(func=cmd_learn)
    p = sub.add_parser("eval", help="recuperación en banco sintético")
    p.add_argument("--themes", type=int, default=20); p.add_argument("--distractors", type=int, default=20)
    p.add_argument("--seed", type=int, default=2); p.add_argument("--train-seed", type=int, default=1)
    p.add_argument("--algo", choices=["logistic", "perceptron"], default="logistic")
    p.add_argument("--save", default=None, help="guarda los pesos aprendidos")
    p.set_defaults(func=cmd_eval)
    p = sub.add_parser("selftest", help="verificación con verdad conocida"); p.set_defaults(func=cmd_selftest)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
