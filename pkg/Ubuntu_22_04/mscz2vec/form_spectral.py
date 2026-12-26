#!/usr/bin/env python3
"""
form_spectral.py — Form Spectral: forma JERÁRQUICA de un MIDI por el espectro
del grafo de sus compases
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
McFee y Ellis, «Analyzing Song Structure with Spectral Clustering» (ISMIR
2014), unen en un grafo los instantes consecutivos y los que se repiten; los
primeros autovectores del laplaciano separan sus componentes a varias escalas.
form_analyzer.py da UNA forma (fronteras por novedad + etiquetas A A' B);
esta herramienta da una por cada número M de tipos de sección, de la gran
forma (M=2) a la frase. El artículo trabaja sobre audio; aquí se adapta a
MIDI y la adaptación NO está validada contra anotaciones humanas.

Traducción:
  instante            → compás
  afinidad armónica   → clases de altura, bajo, contorno (repeticiones, largas)
  afinidad de timbre  → ritmo, densidad, registro, dinámica, instrumentos
                        (continuidad entre compases vecinos)

MÉTODO:
[1] RASGOS      — por compás; los armónicos se apilan con sus vecinos (±1) para
                  que repetir una SECUENCIA pese más que repetir un acorde
[2] REPETICIÓN  — k vecinos más próximos MUTUOS y voto por mayoría en la
                  diagonal (quita enlaces sueltos, rellena huecos)
[3] SECUENCIA   — enlaces i↔i+1 según la semejanza de textura
[4] MEZCLA      — A = μ·R + (1−μ)·P, con μ que equilibra el grado de ambos
[5] ESPECTRO    — laplaciano normalizado; m primeros autovectores + k-means
                  determinista, para m = 2 … M
[6] SECCIONES   — cambios de etiqueta; los tramos de menos de --min-bars se
                  funden con el vecino
[7] NIVEL       — «auto»: el de mayor entropía de etiquetas con una duración
                  media de sección ≥ --min-mean-bars (criterio del artículo,
                  en compases en vez de segundos)

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  detect    Imprime la forma en todos los niveles
  plan      Exporta UN nivel como JSON de secciones
  mark      Copia del MIDI con marcadores de sección (para el DAW)
  compare   Acuerdo entre dos análisis (MIDI o JSON, también de form_analyzer)
  selftest  MIDIs sintéticos con forma conocida

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  detect, plan, mark, compare:
    --levels M       número máximo de tipos de sección (default: 8)
    --min-bars N     longitud mínima de sección (default: 2)
    --min-mean-bars X  duración media mínima para el nivel auto (default: 4)
    --neighbors K    vecinos del grafo de repetición (default: 0 = √compases)
    --timesig N/D    fuerza el compás (si el MIDI lo declara mal)
    --track N […]    usa solo estas pistas (default: todas salvo percusión)
  detect:  --json FILE ('-' = stdout)
  plan:    --level N (0 = auto)   --output FILE ('-' = stdout)
  mark:    --level N (0 = auto)   --output FILE (default: <nombre>_form.mid)
  compare: --level N (0 = auto)   --tolerance N (compases)   --json FILE
  todos:   --no-color

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
@params v1
[detect]
midi            file  io=in ext=mid required
--levels        int   default=8 min=2 max=16
--min-bars      int   default=2 min=1 unit=compases
--min-mean-bars float default=4.0 min=1 unit=compases
--neighbors     int   default=0 min=0 advanced
--timesig       str   format="6/8"
--track         list  of=int
--json          file  io=out ext=json
--no-color      bool  default=false
[plan]
midi            file  io=in ext=mid required
--level         int   default=0 min=0 max=16
--output        file  io=out ext=json default=-
--levels        int   default=8 min=2 max=16
--min-bars      int   default=2 min=1 unit=compases
--min-mean-bars float default=4.0 min=1 unit=compases
--neighbors     int   default=0 min=0 advanced
--timesig       str   format="6/8"
--track         list  of=int
--no-color      bool  default=false
[mark]
midi            file  io=in ext=mid required
--level         int   default=0 min=0 max=16
--output        file  io=out ext=mid
--levels        int   default=8 min=2 max=16
--min-bars      int   default=2 min=1 unit=compases
--min-mean-bars float default=4.0 min=1 unit=compases
--neighbors     int   default=0 min=0 advanced
--timesig       str   format="6/8"
--track         list  of=int
--no-color      bool  default=false
[compare]
input_a         file  io=in ext=mid,json required
input_b         file  io=in ext=mid,json required
--level         int   default=0 min=0 max=16
--tolerance     int   default=1 min=0 unit=compases
--json          file  io=out ext=json
--levels        int   default=8 min=2 max=16
--min-bars      int   default=2 min=1 unit=compases
--min-mean-bars float default=4.0 min=1 unit=compases
--neighbors     int   default=0 min=0 advanced
--timesig       str   format="6/8"
--track         list  of=int
--no-color      bool  default=false
[selftest]
--no-color      bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
    python form_spectral.py detect obra.mid
    python form_spectral.py detect obra.mid --levels 6 --json forma.json
    python form_spectral.py plan obra.mid --level 3 --output plan.json
    python form_spectral.py mark obra.mid --output obra_marcada.mid
    python form_spectral.py compare obra.mid forma_analyzer.json
    python form_spectral.py compare original.mid reconstruccion.mid --level 3
    python form_spectral.py selftest

  NOTAS
    · Las etiquetas (A, B…) son TIPOS de sección; no hay A' como en
      form_analyzer. No se comparten letras entre niveles.
    · Dos secciones contiguas del mismo tipo se funden: AABA sale «A B A».
    · Los niveles no tienen por qué anidarse: cada uno es una partición propia.
    · Con material muy homogéneo (arpegios continuos) las fronteras son
      arbitrarias: se avisa.
    · compare mide fronteras (F con tolerancia) y agrupación (F por pares de
      compases con la misma etiqueta). Acuerdo no es acierto.

  CÓDIGOS DE SALIDA: 0 ok · 1 error de entrada o de valores · 2 argumentos
  mal formados o selftest fallido

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
  numpy (lector y escritor MIDI propios)
"""
import argparse
import json
import math
import os
import re
import sys
import tempfile
from bisect import bisect_right

import numpy as np

VERSION = "1.0"
_USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(k):
    if not _USE_COLOR:
        return ""
    return {"B": "\033[1m", "R": "\033[0m", "G": "\033[90m", "GRN": "\033[92m",
            "YEL": "\033[93m"}.get(k, "")


def _ensure_parent(path):
    """Contrato de la suite: toda salida crea su directorio padre."""
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    return path


def _emit_json(obj, path):
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    if path == "-":
        print(text)
    else:
        with open(_ensure_parent(path), "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"  JSON → {path}", file=sys.stderr)


# ══════════════════════════════════════════════════════════════════════════════
#  MIDI (lector y escritor autocontenidos)
# ══════════════════════════════════════════════════════════════════════════════

def _vlq(b, i):
    v = 0
    while True:
        c = b[i]
        i += 1
        v = (v << 7) | (c & 0x7F)
        if not c & 0x80:
            return v, i


def _vlq_w(v):
    out = [v & 0x7F]
    v >>= 7
    while v:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    return bytes(reversed(out))


def read_midi(path):
    """→ dict(tpb, notes=[(ini, fin, altura, vel, canal, pista, programa)], sigs)."""
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:4] != b"MThd":
        raise ValueError(f"{path}: no es un archivo MIDI")
    n_tracks = int.from_bytes(raw[10:12], "big")
    tpb = int.from_bytes(raw[12:14], "big")
    if tpb & 0x8000:
        raise ValueError(f"{path}: división SMPTE no soportada")
    notes, sigs, prog = [], [], {}
    i = 8 + int.from_bytes(raw[4:8], "big")
    for ti in range(n_tracks):
        if raw[i:i + 4] != b"MTrk":
            break
        ln = int.from_bytes(raw[i + 4:i + 8], "big")
        b = raw[i + 8:i + 8 + ln]
        i += 8 + ln
        t, j, status, active = 0, 0, 0, {}
        try:
            while j < len(b):
                d, j = _vlq(b, j)
                t += d
                if b[j] & 0x80:
                    status = b[j]
                    j += 1
                if status == 0xFF:
                    mt = b[j]
                    ml, j = _vlq(b, j + 1)
                    if mt == 0x58 and ml >= 2 and b[j] > 0:
                        sigs.append((t, b[j], 2 ** min(b[j + 1], 6)))
                    j += ml
                elif status in (0xF0, 0xF7):
                    ml, j = _vlq(b, j)
                    j += ml
                else:
                    hi, ch = status & 0xF0, status & 0x0F
                    if hi in (0xC0, 0xD0):
                        if hi == 0xC0:
                            prog[ch] = b[j]
                        j += 1
                        continue
                    a, v = b[j], b[j + 1]
                    j += 2
                    if hi not in (0x80, 0x90):
                        continue
                    if (ch, a) in active:
                        s, sv = active.pop((ch, a))
                        if t > s:
                            notes.append((s, t, a, sv, ch, ti, prog.get(ch, 0)))
                    if hi == 0x90 and v > 0:
                        active[(ch, a)] = (t, v)
        except IndexError:
            pass                                    # pista truncada: se usa lo leído
        for (ch, a), (s, v) in active.items():      # notas sin cerrar
            if t > s:
                notes.append((s, t, a, v, ch, ti, prog.get(ch, 0)))
    notes.sort()
    sigs.sort()
    return {"tpb": tpb, "notes": notes, "sigs": sigs}


def bar_grid(mid, notes, force=None):
    """Lista de (tick_ini, tick_fin, num, den) hasta la última nota."""
    end = max(n[1] for n in notes)
    sigs = [(0, *force)] if force else list(mid["sigs"])
    if not sigs or sigs[0][0] > 0:
        sigs.insert(0, (0, 4, 4))
    bars, t, si = [], 0, 0
    while t < end:
        while si + 1 < len(sigs) and sigs[si + 1][0] <= t:
            si += 1
        _, num, den = sigs[si]
        step = max(1, mid["tpb"] * 4 * num // den)
        bars.append((t, t + step, num, den))
        t += step
    return bars


def write_markers(src, dst, markers):
    """Copia `src` añadiendo una pista con marcadores [(tick, texto)]."""
    with open(src, "rb") as f:
        raw = bytearray(f.read())
    body, last = b"", 0
    for tick, text in sorted(markers):
        data = text.encode("latin-1", "replace")
        body += _vlq_w(tick - last) + b"\xFF\x06" + _vlq_w(len(data)) + data
        last = tick
    body += b"\x00\xFF\x2F\x00"
    ntr = int.from_bytes(raw[10:12], "big")
    raw[8:10] = (1).to_bytes(2, "big")              # formato 1 (admite pista extra)
    raw[10:12] = (ntr + 1).to_bytes(2, "big")
    with open(_ensure_parent(dst), "wb") as f:
        f.write(bytes(raw) + b"MTrk" + len(body).to_bytes(4, "big") + body)


# ══════════════════════════════════════════════════════════════════════════════
#  Rasgos por compás
# ══════════════════════════════════════════════════════════════════════════════

GRID = 16


def _unit_rows(m):
    n = np.linalg.norm(m, axis=1, keepdims=True)
    return np.divide(m, n, out=np.zeros_like(m), where=n > 1e-12)


def bar_features(bars, notes, tpb):
    """→ (armonía n×D, textura n×D, ataques por compás)."""
    n = len(bars)
    starts = [b[0] for b in bars]
    pc = np.zeros((n, 12))
    bass = np.zeros((n, 12))
    cont = np.zeros((n, 49))
    onset = np.zeros((n, GRID))
    inst = np.zeros((n, 16))
    stats = np.zeros((n, 4))                        # nº notas, velocidad, registro, duración
    top, low = [dict() for _ in bars], [dict() for _ in bars]
    q = max(1, tpb // 8)                            # tolerancia al micro-timing
    for s, e, p, v, ch, trk, prg in notes:
        b0 = bisect_right(starts, s + q // 2) - 1
        if b0 < 0 or b0 >= n:
            continue
        for b in range(b0, n):
            if bars[b][0] >= e:
                break
            ov = min(e, bars[b][1]) - max(s, bars[b][0])
            if ov > 0:
                pc[b, p % 12] += ov / tpb
        lo, hi = bars[b0][0], bars[b0][1]
        pos = int(round((s - lo) * GRID / (hi - lo))) % GRID
        onset[b0, pos] += 1
        inst[b0, prg // 8] += (e - s) / tpb
        stats[b0] += (1, v, p, (e - s) / tpb)
        k = int(round(s / q))
        top[b0][k] = max(p, top[b0].get(k, 0))
        low[b0][k] = min(p, low[b0].get(k, 127))
    for b in range(n):
        seq = [top[b][k] for k in sorted(top[b])]
        iv = [max(-3, min(3, int(math.copysign(math.ceil(abs(y - x) / 3), y - x)))) if y != x else 0
              for x, y in zip(seq, seq[1:])]
        for x, y in zip(iv, iv[1:]):
            cont[b, (x + 3) * 7 + (y + 3)] += 1
        for p in low[b].values():
            bass[b, p % 12] += 1
    count = stats[:, 0].copy()
    means = stats[:, 1:] / np.maximum(count, 1)[:, None]
    scal = np.column_stack([np.log1p(count), means])
    std = scal.std(axis=0)
    scal = (scal - scal.mean(axis=0)) / np.where(std > 1e-9, std, 1)
    harm = np.hstack([_unit_rows(pc) * 0.8, _unit_rows(bass) * 0.4, _unit_rows(cont) * 0.45])
    text = np.hstack([_unit_rows(onset), _unit_rows(inst), scal * 0.5])
    return harm, text, count


def _sqdist(x):
    s = (x * x).sum(axis=1)
    return np.maximum(s[:, None] + s[None, :] - 2 * x @ x.T, 0)


# ══════════════════════════════════════════════════════════════════════════════
#  Grafo, espectro y niveles
# ══════════════════════════════════════════════════════════════════════════════

def build_graph(harm, text, neighbors=0):
    n = len(harm)
    pad = np.pad(harm, ((1, 1), (0, 0)), mode="edge")
    stacked = np.hstack([pad[:-2] * 0.6, pad[1:-1], pad[2:] * 0.6])
    d = _sqdist(stacked)
    far = d.copy()
    ii = np.arange(n)
    far[np.abs(ii[:, None] - ii[None, :]) < 2] = np.inf      # sin sí mismo ni vecinos
    k = neighbors or max(2, int(math.ceil(math.sqrt(n))))
    k = min(k, max(1, n - 3))
    kth = np.sort(far, axis=1)[:, k - 1]
    knn = (far <= kth[:, None] + 1e-9) & np.isfinite(far)
    R = (knn & knn.T).astype(float)
    # voto por mayoría de 3 a lo largo de cada diagonal
    sm = R.copy()
    if n > 2:
        inner = R[1:-1, 1:-1] + R[:-2, :-2] + R[2:, 2:]
        sm[1:-1, 1:-1] = (inner >= 2).astype(float)
    nn = np.sort(far, axis=1)[:, 0]
    nn = nn[np.isfinite(nn)]
    sigma = max(float(np.median(nn)) if len(nn) else 0.0, 0.1)
    R = sm * np.exp(-d / (2 * sigma))
    dt = _sqdist(text)
    step = np.array([dt[i, i + 1] for i in range(n - 1)])
    st = max(float(np.median(step)), 0.25)
    P = np.zeros((n, n))
    for i in range(n - 1):
        P[i, i + 1] = P[i + 1, i] = math.exp(-step[i] / (2 * st)) + 1e-3
    dr, dp = R.sum(axis=1), P.sum(axis=1)
    both = dr + dp
    mu = float(dp @ both / max(float(both @ both), 1e-12))
    return mu * R + (1 - mu) * P, mu


def spectrum(A):
    d = A.sum(axis=1)
    inv = 1 / np.sqrt(np.maximum(d, 1e-12))
    L = np.eye(len(A)) - inv[:, None] * A * inv[None, :]
    return np.linalg.eigh((L + L.T) / 2)


def kmeans(X, k, iters=60):
    """Determinista: semillas por el punto más lejano desde varios arranques."""
    n = len(X)
    best, best_in = None, float("inf")
    for first in sorted({int(i * n / 8) for i in range(8)}):
        cent = [X[first]]
        dmin = ((X - cent[0]) ** 2).sum(axis=1)
        for _ in range(1, k):
            cent.append(X[int(dmin.argmax())])
            dmin = np.minimum(dmin, ((X - cent[-1]) ** 2).sum(axis=1))
        C = np.array(cent)
        lab = None
        for _ in range(iters):
            d = ((X[:, None, :] - C[None, :, :]) ** 2).sum(axis=2)
            new = d.argmin(axis=1)
            if lab is not None and (new == lab).all():
                break
            lab = new
            for c in range(k):
                if (lab == c).any():
                    C[c] = X[lab == c].mean(axis=0)
        inertia = float(((X - C[lab]) ** 2).sum())
        if inertia < best_in - 1e-9:
            best, best_in = lab, inertia
    return [int(x) for x in best]


def merge_short(labels, min_bars):
    """Funde los tramos cortos con el vecino (el más largo)."""
    labels = list(labels)
    while True:
        runs = _runs(labels)
        short = [r for r in runs if r[1] - r[0] < min_bars]
        if not short or len(runs) < 2:
            return labels
        a, b, _ = min(short, key=lambda r: (r[1] - r[0], r[0]))
        i = next(x for x, r in enumerate(runs) if r[0] == a)
        near = [runs[x] for x in (i - 1, i + 1) if 0 <= x < len(runs)]
        target = max(near, key=lambda r: r[1] - r[0])[2]
        labels[a:b] = [target] * (b - a)


def _runs(labels):
    out, a = [], 0
    for i in range(1, len(labels) + 1):
        if i == len(labels) or labels[i] != labels[a]:
            out.append((a, i, labels[a]))
            a = i
    return out


def _letter(i):
    return chr(ord("A") + i) if i < 26 else f"S{i}"


def make_level(m, labels):
    names = {}
    for x in labels:
        names.setdefault(x, _letter(len(names)))
    secs = [{"index": i + 1, "label": names[g], "start_bar": a + 1, "end_bar": b, "n_bars": b - a}
            for i, (a, b, g) in enumerate(_runs(labels))]
    n = len(labels)
    freq = [labels.count(g) / n for g in names]
    return {"level": m, "n_types": len(names), "form": " ".join(s["label"] for s in secs),
            "sections": secs, "bar_labels": [names[x] for x in labels],
            "entropy": round(-sum(p * math.log(p) for p in freq), 4) + 0.0,
            "mean_section_bars": round(n / len(secs), 2)}


def analyze(path, levels=8, min_bars=2, min_mean_bars=4.0, neighbors=0, timesig=None, track=None):
    mid = read_midi(path)
    notes = [x for x in mid["notes"] if x[4] != 9]
    if track:
        notes = [x for x in notes if x[5] in track]
    if not notes:
        raise ValueError(f"{path}: sin notas melódicas (¿pistas mal elegidas?)")
    force = None
    if timesig:
        mt = re.fullmatch(r"(\d+)/(\d+)", timesig)
        if not mt or int(mt[1]) < 1 or int(mt[2]) not in (1, 2, 4, 8, 16, 32):
            raise ValueError("--timesig debe tener la forma N/D, p. ej. 6/8")
        force = (int(mt[1]), int(mt[2]))
    bars = bar_grid(mid, notes, force)
    n = len(bars)
    if n < 4:
        raise ValueError(f"{path}: solo {n} compases; hacen falta al menos 4")
    if n > 2000:
        raise ValueError(f"{path}: {n} compases; el máximo es 2000 (revisa --timesig)")
    harm, text, count = bar_features(bars, notes, mid["tpb"])
    A, mu = build_graph(harm, text, neighbors)
    vals, vecs = spectrum(A)
    # suavizado por mediana de 3 compases de los autovectores (como en el artículo)
    top = min(levels, n - 1)
    V = vecs[:, :top].copy()
    V[1:-1] = np.median(np.stack([V[:-2], V[1:-1], V[2:]]), axis=0)
    out = []
    for m in range(2, top + 1):
        X = _unit_rows(V[:, :m])
        out.append(make_level(m, merge_short(kmeans(X, m), min_bars)))
    fit = [x for x in out if x["mean_section_bars"] >= min_mean_bars and x["n_types"] > 1]
    auto = max(fit, key=lambda x: (x["entropy"], -x["level"]))["level"] if fit else 2
    notes_out = []
    if float(np.median(_sqdist(harm))) < 0.05:
        notes_out.append("material muy homogéneo: las fronteras son poco fiables")
    if not fit:
        notes_out.append("ningún nivel cumple --min-mean-bars; se usa M=2")
    if n < 16:
        notes_out.append("pieza corta: la jerarquía aporta poco")
    return {"file": str(path), "tool": "form_spectral", "version": VERSION, "n_bars": n,
            "time_signature": f"{bars[0][2]}/{bars[0][3]}", "mu": round(mu, 3),
            "eigenvalues": [round(float(v), 4) for v in vals[:top]],
            "auto_level": auto, "levels": out, "notes": notes_out,
            "bar_ticks": [b[0] for b in bars]}


def get_level(res, level):
    level = level or res["auto_level"]
    for x in res["levels"]:
        if x["level"] == level:
            return x
    raise ValueError(f"--level {level} no existe (disponibles: 2…{res['levels'][-1]['level']})")


def _analyze_args(path, a):
    return analyze(path, a.levels, a.min_bars, a.min_mean_bars, a.neighbors, a.timesig, a.track)


# ══════════════════════════════════════════════════════════════════════════════
#  Comparación
# ══════════════════════════════════════════════════════════════════════════════

def load_sections(path, a):
    """→ etiqueta por compás, desde un MIDI o un JSON (propio, plan o form_analyzer)."""
    if not str(path).lower().endswith(".json"):
        return get_level(_analyze_args(path, a), a.level)["bar_labels"]
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if "levels" in d:
        return get_level(d, a.level)["bar_labels"]
    if "sections" not in d:
        raise ValueError(f"{path}: JSON sin «sections» ni «levels»")
    out = []
    for s in d["sections"]:
        out += [s["label"]] * int(s["n_bars"])
    return out


def agreement(a, b, tol=1):
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]

    def cuts(x):
        return [i for i in range(1, n) if x[i] != x[i - 1]]

    ca, cb = cuts(a), cuts(b)
    used, hit = set(), 0
    for x in ca:
        cand = [y for y in cb if y not in used and abs(x - y) <= tol]
        if cand:
            used.add(min(cand, key=lambda y: abs(x - y)))
            hit += 1
    bf = 1.0 if not ca and not cb else 2 * hit / (len(ca) + len(cb))
    A = np.array(a)
    B = np.array(b)
    up = np.triu_indices(n, 1)
    pa, pb = (A[:, None] == A[None, :])[up], (B[:, None] == B[None, :])[up]
    tot = int(pa.sum() + pb.sum())
    pf = 2 * int((pa & pb).sum()) / tot if tot else 1.0
    return {"boundary_f": round(bf, 3), "pairwise_f": round(pf, 3), "bars_compared": n,
            "boundaries_a": [c + 1 for c in ca], "boundaries_b": [c + 1 for c in cb]}


# ══════════════════════════════════════════════════════════════════════════════
#  Subcomandos
# ══════════════════════════════════════════════════════════════════════════════

def cmd_detect(a):
    r = _analyze_args(a.midi, a)
    if a.json != "-":
        print(f"\n  {_c('B')}FORM SPECTRAL v{VERSION}{_c('R')} · {a.midi}")
        print(f"  {r['n_bars']} compases · {r['time_signature']} · μ={r['mu']}\n")
        width = min(r["n_bars"], 72)
        for lv in r["levels"]:
            line = "".join(lv["bar_labels"][int(i * r["n_bars"] / width)][0] for i in range(width))
            mark = f"{_c('GRN')}▶" if lv["level"] == r["auto_level"] else " "
            print(f"  {mark} M={lv['level']:<2} {line}{_c('R')}   ({len(lv['sections'])} secc.)")
        best = get_level(r, 0)
        print(f"\n  Nivel auto M={best['level']}: {best['form']}")
        for s in best["sections"]:
            print(f"    {s['label']}  c.{s['start_bar']:>4}–{s['end_bar']:<4} ({s['n_bars']})")
        for t in r["notes"]:
            print(f"  {_c('YEL')}⚠ {t}{_c('R')}")
    if a.json:
        _emit_json(r, a.json)
    return 0


def cmd_plan(a):
    r = _analyze_args(a.midi, a)
    lv = get_level(r, a.level)
    _emit_json({"source": a.midi, "tool": "form_spectral", "level": lv["level"], "n_bars": r["n_bars"],
                "time_signature": r["time_signature"], "form": lv["form"],
                "sections": [dict(s, fragment=f"--fragment-start {s['start_bar']} --fragment-end {s['end_bar']}")
                             for s in lv["sections"]]}, a.output)
    return 0


def cmd_mark(a):
    r = _analyze_args(a.midi, a)
    lv = get_level(r, a.level)
    out = a.output or os.path.splitext(a.midi)[0] + "_form.mid"
    if os.path.abspath(out) == os.path.abspath(a.midi):
        raise ValueError("--output no puede ser el MIDI de entrada")
    write_markers(a.midi, out, [(r["bar_ticks"][s["start_bar"] - 1], s["label"]) for s in lv["sections"]])
    print(f"  M={lv['level']}: {lv['form']}\n  MIDI con marcadores → {out}")
    return 0


def cmd_compare(a):
    x, y = load_sections(a.input_a, a), load_sections(a.input_b, a)
    res = agreement(x, y, a.tolerance)
    if a.json != "-":
        if len(x) != len(y):
            print(f"  ⚠ longitudes distintas ({len(x)} y {len(y)}): se comparan {res['bars_compared']} compases")
        print(f"  Fronteras (±{a.tolerance}): F = {res['boundary_f']:.3f}")
        print(f"  Agrupación por pares: F = {res['pairwise_f']:.3f}")
    if a.json:
        _emit_json(res, a.json)
    return 0


# ══════════════════════════════════════════════════════════════════════════════
#  selftest
# ══════════════════════════════════════════════════════════════════════════════

def _synth(path, form, bars_per=8):
    """MIDI sintético: cada letra = progresión, patrón rítmico y registro propios."""
    tpb = 480
    spec = {"A": ([0, 5, 7, 0], 1.0, 60), "B": ([9, 2, 4, 9], 0.5, 72), "C": ([8, 3, 10, 5], 2.0, 48)}
    ev, t = [], 0
    for letter in form:
        roots, step, base = spec[letter]
        for bar in range(bars_per):
            r = roots[bar % 4]
            for p in (36 + r, 48 + r, 52 + r, 55 + r):
                ev += [(t, 1, p), (t + tpb * 4, 0, p)]
            k = 0.0
            while k < 4:
                p = base + r + (0, 4, 7, 12)[int(k / step) % 4]
                ev += [(t + int(k * tpb), 1, p), (t + int((k + step) * tpb) - 1, 0, p)]
                k += step
            t += tpb * 4
    ev.sort(key=lambda e: (e[0], e[1]))
    body, last = b"", 0
    for tick, on, p in ev:
        body += _vlq_w(tick - last) + bytes([0x90 if on else 0x80, p, 80 if on else 0])
        last = tick
    body += b"\x00\xFF\x2F\x00"
    with open(path, "wb") as f:
        f.write(b"MThd" + bytes([0, 0, 0, 6, 0, 0, 0, 1]) + tpb.to_bytes(2, "big")
                + b"MTrk" + len(body).to_bytes(4, "big") + body)


def cmd_selftest(_a):
    fails = 0
    with tempfile.TemporaryDirectory() as d:
        for form in ("AABA", "ABAB", "ABCA", "AABBCCAA"):
            p = os.path.join(d, form + ".mid")
            _synth(p, form)
            r = analyze(p)
            truth = [ch for ch in form for _ in range(8)]
            lv = get_level(r, len(set(form)))
            g = agreement(truth, lv["bar_labels"])
            ok = g["pairwise_f"] >= 0.9 and g["boundary_f"] >= 0.9
            fails += not ok
            print(f"  {'✓' if ok else '✗'} {form:<9} → {lv['form']:<16} pares={g['pairwise_f']} fronteras={g['boundary_f']}")
        out = os.path.join(d, "m.mid")
        write_markers(os.path.join(d, "AABA.mid"), out, [(0, "A")])
        ok = read_midi(out)["notes"] == [n[:5] + (0, n[6]) for n in read_midi(os.path.join(d, "AABA.mid"))["notes"]]
        fails += not ok
        print(f"  {'✓' if ok else '✗'} mark conserva las notas")
    print(f"  {'OK' if not fails else f'{fails} fallo(s)'}")
    return 0 if not fails else 2


# ══════════════════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════════════════

def _args_analysis(p):
    p.add_argument("--levels", type=int, default=8)
    p.add_argument("--min-bars", type=int, default=2)
    p.add_argument("--min-mean-bars", type=float, default=4.0)
    p.add_argument("--neighbors", type=int, default=0)
    p.add_argument("--timesig")
    p.add_argument("--track", type=int, nargs="+")
    p.add_argument("--no-color", action="store_true")


def build_parser():
    ap = argparse.ArgumentParser(prog="form_spectral.py", description="Forma jerárquica por espectro del grafo.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("detect", help="Forma en todos los niveles")
    _args_analysis(p)
    p.add_argument("midi")
    p.add_argument("--json")
    p = sub.add_parser("plan", help="Un nivel como JSON de secciones")
    _args_analysis(p)
    p.add_argument("midi")
    p.add_argument("--level", type=int, default=0)
    p.add_argument("--output", default="-")
    p = sub.add_parser("mark", help="MIDI con marcadores de sección")
    _args_analysis(p)
    p.add_argument("midi")
    p.add_argument("--level", type=int, default=0)
    p.add_argument("--output")
    p = sub.add_parser("compare", help="Acuerdo entre dos análisis")
    _args_analysis(p)
    p.add_argument("input_a")
    p.add_argument("input_b")
    p.add_argument("--level", type=int, default=0)
    p.add_argument("--tolerance", type=int, default=1)
    p.add_argument("--json")
    p = sub.add_parser("selftest", help="Prueba con MIDIs sintéticos")
    p.add_argument("--no-color", action="store_true")
    return ap


def main(argv=None):
    global _USE_COLOR
    a = build_parser().parse_args(argv)
    if a.no_color:
        _USE_COLOR = False
    if getattr(a, "levels", 2) < 2 or getattr(a, "min_bars", 1) < 1:
        print("ERROR: --levels ≥ 2 y --min-bars ≥ 1", file=sys.stderr)
        return 1
    try:
        return {"detect": cmd_detect, "plan": cmd_plan, "mark": cmd_mark,
                "compare": cmd_compare, "selftest": cmd_selftest}[a.cmd](a)
    except (OSError, ValueError, KeyError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
