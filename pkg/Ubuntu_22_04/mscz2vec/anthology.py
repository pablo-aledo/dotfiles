#!/usr/bin/env python3
"""
anthology.py — Anthology: los k pasajes que mejor REPRESENTAN una obra o un
corpus MIDI, por maximización submodular
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
El resumen automático de textos (Lin y Bilmes, ACL 2011) elige frases
maximizando una función submodular que premia cobertura y diversidad.
Traducción: frase → pasaje de N compases; documento → obra o corpus.
Sirve para decidir qué estudiar, qué practicar o con qué material quedarse.
ref_extract.py busca motivos que se REPITEN; aquí se busca el conjunto que
mejor CUBRE el resto, se repita o no.

SIMILITUD entre pasajes (0-1, invariante a la transposición):
    0.35 intervalos de la voz superior (unigramas y bigramas)
    0.30 rejilla rítmica de ataques
    0.25 contenido interválico vertical: |DFT| 1-6 del histograma de
         clases de altura (no cambia al transportar)
    0.10 densidad y registro
  Se eleva a --sharpness: con 1 casi todo «se parece algo»; más alto exige
  parecido de verdad.

OBJETIVOS (--objective):
    facility   F(S) = Σ_i max_{j∈S} w_ij      cada pasaje, por su mejor
                                              representante (default)
    linbilmes  F(S) = Σ_i min(C_i(S), α·C_i(V)) + λ Σ_k √(Σ_{j∈S∩P_k} r_j)
               cobertura saturada + diversidad por grupos (k-medoides)

GARANTÍAS. Ambas funciones son monótonas y submodulares. Con límite de
número (-k) y --allow-overlap, el voraz logra ≥ 63 % (1−1/e) del óptimo de F.
Sin --allow-overlap (default: no repetir compases) o con --budget-bars ese
teorema no se aplica. Por eso se informa además una cota CALCULADA sobre los
datos, válida en todos los casos: óptimo ≤ F(S_i) + suma de las mayores
ganancias marginales desde S_i (el mínimo sobre los pasos i del voraz). «certificado 80 %» = la elección alcanza al
menos el 80 % del óptimo DE ESA FUNCIÓN. Es conservadora (la elección puede
ser óptima y certificar bastante menos) y no dice nada del valor musical.

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  pick      MIDIs / carpetas → pasajes elegidos (.mid) + anthology.json
  curve     Cobertura según k (para decidir cuántos)
  coverage  ¿Cuánto cubre una antología otro material?
  list      Tabla de un anthology.json
  selftest  Prueba con MIDIs sintéticos

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  pick, curve, coverage:
    --bars N            compases por pasaje (default: 2; 0 = archivo entero)
    --hop N             avance de la ventana (default: 1)
    --sharpness X       exponente de la similitud (default: 3)
    --max-candidates N  límite de pasajes, muestreo uniforme (default: 3000)
  pick, curve:
    --objective         facility | linbilmes
    --alpha X           saturación de linbilmes (default: 0.1)
    --lam X             peso de la diversidad de linbilmes (default: 4)
    --allow-overlap     permite pasajes solapados
  pick:
    -k N                número de pasajes (default: 8)
    --budget-bars N     límite en compases totales (sustituye a -k)
    --out DIR           carpeta de salida (default: anthology/)
    --no-concat         no escribir anthology.mid (todos seguidos)
  curve:
    --max-k N           (default: 20)   --json FILE
  coverage:
    --threshold X       similitud bajo la cual un pasaje «no está cubierto»
                        (default: 0.5)   --json FILE

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
@params v1
[pick]
inputs            list  of=file io=in required
-k                int   default=8 min=1
--budget-bars     int   default=0 min=0 unit=compases
--out             dir   io=out default=anthology
--no-concat       bool  default=false
--bars            int   default=2 min=0 unit=compases
--hop             int   default=1 min=1 unit=compases
--sharpness       float default=3.0 min=0.1
--max-candidates  int   default=3000 min=10 advanced
--objective       enum  default=facility values=facility|linbilmes
--alpha           float default=0.1 min=0 max=1 advanced
--lam             float default=4.0 min=0 advanced
--allow-overlap   bool  default=false
--no-color        bool  default=false
[curve]
inputs            list  of=file io=in required
--max-k           int   default=20 min=1
--json            file  io=out ext=json
--bars            int   default=2 min=0 unit=compases
--hop             int   default=1 min=1 unit=compases
--sharpness       float default=3.0 min=0.1
--max-candidates  int   default=3000 min=10 advanced
--objective       enum  default=facility values=facility|linbilmes
--alpha           float default=0.1 min=0 max=1 advanced
--lam             float default=4.0 min=0 advanced
--allow-overlap   bool  default=false
--no-color        bool  default=false
[coverage]
anthology         file  io=in ext=json required
inputs            list  of=file io=in required
--threshold       float default=0.5 min=0 max=1
--json            file  io=out ext=json
--bars            int   default=2 min=0 unit=compases
--hop             int   default=1 min=1 unit=compases
--sharpness       float default=3.0 min=0.1
--max-candidates  int   default=3000 min=10 advanced
--no-color        bool  default=false
[list]
anthology         file  io=in ext=json required
--no-color        bool  default=false
[selftest]
--no-color        bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
    python anthology.py pick obra.mid -k 8 --out antologia/
    python anthology.py pick midis/ --bars 4 --hop 2 -k 12 --objective linbilmes
    python anthology.py pick motivos/ --bars 0 -k 5
    python anthology.py curve midis/ --max-k 30 --json curva.json
    python anthology.py coverage antologia/anthology.json otra_obra.mid
    python anthology.py list antologia/anthology.json
    python anthology.py selftest

  NOTAS
    · |DFT| tampoco distingue un conjunto de su inversión (mayor/menor);
      esa diferencia la aportan los intervalos.
    · La percusión (canal 10) no cuenta para la similitud ni se exporta.
    · «representa» = pasajes cuyo representante más parecido es ese.
    · Una nota que entra desde el compás anterior se recorta al inicio.
    · coverage usa los rasgos guardados en anthology.json: no necesita los
      MIDI originales. Se usa el --sharpness de la línea de órdenes.

  CÓDIGOS DE SALIDA: 0 ok · 1 error de entrada o de valores · 2 argumentos
  mal formados o selftest fallido

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
  numpy (lector y escritor MIDI propios)
"""
import argparse
import glob
import heapq
import json
import math
import os
import sys
import tempfile
from bisect import bisect_right

import numpy as np

VERSION = "1.0"
_USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(k):
    if not _USE_COLOR:
        return ""
    return {"B": "\033[1m", "R": "\033[0m", "G": "\033[90m", "YEL": "\033[93m"}.get(k, "")


def _ensure_parent(path):
    """Contrato de la suite: toda salida crea su directorio padre."""
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    return path


def _write_json(obj, path):
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    if path == "-":
        print(text)
    else:
        with open(_ensure_parent(path), "w", encoding="utf-8") as f:
            f.write(text + "\n")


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
    """→ dict(tpb, notes=[(ini, fin, altura, vel, canal, pista, programa)], sigs, tempos)."""
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:4] != b"MThd":
        raise ValueError("no es un archivo MIDI")
    n_tracks = int.from_bytes(raw[10:12], "big")
    tpb = int.from_bytes(raw[12:14], "big")
    if tpb & 0x8000 or tpb == 0:
        raise ValueError("división de tiempo no soportada")
    notes, sigs, tempos, prog = [], [], [], {}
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
                    elif mt == 0x51 and ml == 3:
                        tempos.append((t, int.from_bytes(b[j:j + 3], "big")))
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
        for (ch, a), (s, v) in active.items():
            if t > s:
                notes.append((s, t, a, v, ch, ti, prog.get(ch, 0)))
    notes.sort()
    sigs.sort()
    tempos.sort()
    return {"tpb": tpb, "notes": notes, "sigs": sigs, "tempos": tempos}


def bar_grid(mid, notes):
    end = max(n[1] for n in notes)
    sigs = list(mid["sigs"])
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


def _meta_at(seq, tick, default):
    cur = default
    for x in seq:
        if x[0] > tick:
            break
        cur = x[1:]
    return cur


def write_midi(path, segments, tpb=480):
    """segments: lista de dict(notes, length, tempo, sig) en ticks de `tpb`, seguidos."""
    meta, voices, off = [], {}, 0
    for sg in segments:
        num, den = sg["sig"]
        meta.append((off, 0, b"\xFF\x51\x03" + sg["tempo"].to_bytes(3, "big")))
        meta.append((off, 0, b"\xFF\x58\x04" + bytes([num, int(math.log2(den)), 24, 8])))
        for s, e, p, v, ch, prg in sg["notes"]:
            ev = voices.setdefault(ch, [])
            ev.append((off + s, 0, bytes([0xC0 | ch, prg])))
            ev.append((off + s, 2, bytes([0x90 | ch, p, v])))
            ev.append((off + e, 1, bytes([0x80 | ch, p, 0])))
        off += sg["length"]
    chunks = []
    for evs in [meta] + [voices[c] for c in sorted(voices)]:
        body, last, prog = b"", 0, None
        for t, order, data in sorted(evs, key=lambda x: (x[0], x[1])):
            if order == 0 and data[0] & 0xF0 == 0xC0:
                if data == prog:
                    continue
                prog = data
            body += _vlq_w(t - last) + data
            last = t
        body += b"\x00\xFF\x2F\x00"
        chunks.append(b"MTrk" + len(body).to_bytes(4, "big") + body)
    with open(_ensure_parent(path), "wb") as f:
        f.write(b"MThd" + bytes([0, 0, 0, 6, 0, 1]) + len(chunks).to_bytes(2, "big")
                + tpb.to_bytes(2, "big") + b"".join(chunks))


# ══════════════════════════════════════════════════════════════════════════════
#  Pasajes y rasgos
# ══════════════════════════════════════════════════════════════════════════════

GRID = 16
_BLOCKS = (("interval", 625 + 25, 0.35), ("rhythm", GRID * 8, 0.30), ("pc", 6, 0.25), ("scalar", 8, 0.10))


def expand_inputs(inputs):
    out = []
    for x in inputs:
        if os.path.isdir(x):
            for root, _d, files in os.walk(x):
                out += [os.path.join(root, f) for f in files if f.lower().endswith((".mid", ".midi"))]
        elif os.path.isfile(x):
            out.append(x)
        else:
            out += glob.glob(x, recursive=True)
    return sorted(dict.fromkeys(out))


def features(notes, bar_starts, bar_lens):
    """notes: [(ini, fin, altura, …)] del pasaje → vector ya ponderado (norma ≤ 1)."""
    onset = {}
    for s, e, p, *_ in notes:
        k = int(round(s * 32 / bar_lens[0]))        # agrupa acordes con micro-timing
        onset[k] = max(p, onset.get(k, 0))
    line = [onset[k] for k in sorted(onset)]
    iv = [max(-12, min(12, y - x)) + 12 for x, y in zip(line, line[1:])]
    v = {name: np.zeros(size) for name, size, _w in _BLOCKS}
    for x in iv:
        v["interval"][625 + x] += 1
    for x, y in zip(iv, iv[1:]):
        v["interval"][x * 25 + y] += 1
    nb = len(bar_starts)
    pcs = np.zeros(12)
    for s, e, p, *_ in notes:
        b = max(0, bisect_right(bar_starts, s) - 1)
        pos = int(round((s - bar_starts[b]) * GRID / bar_lens[b])) % GRID
        v["rhythm"][(b * 8 // nb if nb > 8 else b) * GRID + pos] += 1
        pcs[p % 12] += max(0, e - s) / bar_lens[0]
    v["pc"] = np.abs(np.fft.rfft(pcs))[1:7] / max(pcs.sum(), 1e-9)
    dens = len(notes) / nb
    reg = sum(n[2] for n in notes) / len(notes)
    for i, c in enumerate((0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5)):
        v["scalar"][i] = math.exp(-(math.log2(1 + dens) - c) ** 2) + math.exp(-(reg - 24 - 12 * i) ** 2 / 100)
    parts = []
    for name, _size, w in _BLOCKS:
        n = np.linalg.norm(v[name])
        parts.append(v[name] / n * math.sqrt(w) if n > 0 else v[name])
    return np.concatenate(parts).astype(np.float32)


def candidates(files, n_bars, hop, max_candidates, warn=True):
    out, skipped = [], []
    for path in files:
        try:
            mid = read_midi(path)
            notes = [x for x in mid["notes"] if x[4] != 9]
            if not notes:
                raise ValueError("sin notas melódicas")
            bars = bar_grid(mid, notes)
        except (OSError, ValueError, IndexError) as e:
            skipped.append((path, str(e)))
            continue
        starts = [b[0] for b in bars]
        ons = [x[0] for x in notes]
        width = n_bars or len(bars)
        firsts = [0] if not n_bars or len(bars) <= width else range(0, len(bars) - width + 1, hop)
        longest = max(e - s for s, e, *_ in notes)
        for a in firsts:
            win = bars[a:a + width]
            t0, t1 = win[0][0], win[-1][1]
            q = mid["tpb"] // 16                    # nota adelantada unos ms: es de este pasaje
            lo, hi = bisect_right(ons, t0 - longest - 1), bisect_right(ons, t1 - q - 1)
            seg = [(max(x[0], t0) - t0, min(x[1], t1) - t0, *x[2:]) for x in notes[lo:hi]
                   if x[1] > t0 + q]
            seg = [x for x in seg if x[1] > x[0]]
            if len(seg) < 2:
                continue
            out.append({"file": path, "bar": a + 1, "n_bars": len(win), "t0": t0, "length": t1 - t0,
                        "tpb": mid["tpb"], "raw": seg,
                        "vec": features(seg, [b[0] - t0 for b in win], [b[1] - b[0] for b in win]),
                        "tempo": _meta_at(mid["tempos"], t0, (500000,))[0],
                        "sig": (win[0][2], win[0][3])})
    if warn:
        for p, why in skipped:
            print(f"  ⚠ omitido {p}: {why}", file=sys.stderr)
    if len(out) > max_candidates:
        print(f"  ⚠ {len(out)} pasajes: se muestrean {max_candidates} (--max-candidates)", file=sys.stderr)
        out = [out[int(i * len(out) / max_candidates)] for i in range(max_candidates)]
    if not out:
        raise ValueError("no hay ningún pasaje utilizable en las entradas")
    return out


def similarity(A, B, sharpness):
    return np.clip(A @ B.T, 0.0, 1.0) ** sharpness


# ══════════════════════════════════════════════════════════════════════════════
#  Funciones submodulares y voraz perezoso
# ══════════════════════════════════════════════════════════════════════════════

class Facility:
    def __init__(self, W):
        self.W = W
        self.best = np.zeros(len(W), dtype=np.float32)

    def gain(self, j):
        return float(np.maximum(self.W[:, j] - self.best, 0).sum())

    def gains(self):
        return np.concatenate([np.maximum(self.W[:, i:i + 256] - self.best[:, None], 0).sum(axis=0)
                               for i in range(0, len(self.W), 256)])

    def add(self, j):
        self.best = np.maximum(self.best, self.W[:, j])

    def value(self):
        return float(self.best.sum())


class LinBilmes:
    def __init__(self, W, alpha, lam, part):
        n = len(W)
        self.W, self.lam = W, lam
        self.cap = alpha * W.sum(axis=1)
        self.cov = np.zeros(n)
        self.r = W.mean(axis=1)
        self.part = part
        self.acc = np.zeros(int(self.part.max()) + 1)

    def gain(self, j):
        cover = np.minimum(self.cov + self.W[:, j], self.cap) - np.minimum(self.cov, self.cap)
        k = self.part[j]
        return float(cover.sum()) + self.lam * (math.sqrt(self.acc[k] + self.r[j]) - math.sqrt(self.acc[k]))

    def gains(self):
        return np.array([self.gain(j) for j in range(len(self.W))])

    def add(self, j):
        self.cov += self.W[:, j]
        self.acc[self.part[j]] += self.r[j]

    def value(self):
        return float(np.minimum(self.cov, self.cap).sum() + self.lam * np.sqrt(self.acc).sum())


def _kmedoids(W, k, iters=20):
    cent = [int(W.sum(axis=1).argmax())]
    while len(cent) < min(k, len(W)):
        cent.append(int(W[:, cent].max(axis=1).argmin()))
    lab = W[:, cent].argmax(axis=1)
    for _ in range(iters):
        for c in range(len(cent)):
            members = np.flatnonzero(lab == c)
            if len(members):
                cent[c] = int(members[W[np.ix_(members, members)].sum(axis=1).argmax()])
        new = W[:, cent].argmax(axis=1)
        if (new == lab).all():
            break
        lab = new
    return lab


def _overlaps(a, b):
    return a["file"] == b["file"] and a["bar"] < b["bar"] + b["n_bars"] and b["bar"] < a["bar"] + a["n_bars"]


def greedy(fn, cands, k=0, budget=0, allow_overlap=False):
    """Voraz perezoso (Minoux). Con budget: ganancia por compás."""
    cost = [c["n_bars"] if budget else 1 for c in cands]
    heap = [(-fn.gain(j) / cost[j], j, 0) for j in range(len(cands))]
    heapq.heapify(heap)
    chosen, spent = [], 0
    while heap and (budget or len(chosen) < k):
        neg, j, stamp = heapq.heappop(heap)
        if budget and spent + cost[j] > budget:
            continue
        if not allow_overlap and any(_overlaps(cands[j], cands[i]) for i in chosen):
            continue
        if stamp != len(chosen):
            heapq.heappush(heap, (-fn.gain(j) / cost[j], j, len(chosen)))
            continue
        if -neg <= 1e-9:
            break
        fn.add(j)
        chosen.append(j)
        spent += cost[j]
    return chosen


def upper_bound(fn, cands, chosen, k=0, budget=0):
    """Cota del óptimo en el punto S de `fn`: F(S) + mejores ganancias (mochila: fraccionaria)."""
    gains = fn.gains()
    if not budget:
        return fn.value() + float(np.sort(gains)[::-1][:k].sum())
    total, room = fn.value(), budget
    cost = np.array([c["n_bars"] for c in cands])
    for j in np.argsort(-gains / cost):
        take = min(1.0, room / cost[j])
        total += float(gains[j]) * take
        room -= cost[j] * take
        if room <= 0:
            break
    return total


def select(W, cands, a, k, budget=0):
    part = None
    if a.objective == "linbilmes":
        part = _kmedoids(W, max(2, int(round(math.sqrt(len(W) / 2)))))

    def fresh():
        return Facility(W) if part is None else LinBilmes(W, a.alpha, a.lam, part)

    fn = fresh()
    chosen = greedy(fn, cands, k, budget, a.allow_overlap)
    value = fn.value()
    if budget:                                      # el mejor pasaje solo puede ganar al voraz
        first = fresh().gains()
        first[[c["n_bars"] > budget for c in cands]] = -1
        best = int(first.argmax())
        one = fresh()
        one.add(best)
        if one.value() > value:
            chosen, value = [best], one.value()
    walk = fresh()
    ub = upper_bound(walk, cands, chosen, k, budget)
    for j in chosen:
        walk.add(j)
        ub = min(ub, upper_bound(walk, cands, chosen, k, budget))
    return chosen, value, min(1.0, value / ub) if ub > 0 else 1.0


# ══════════════════════════════════════════════════════════════════════════════
#  Subcomandos
# ══════════════════════════════════════════════════════════════════════════════

def _prepare(a):
    files = expand_inputs(a.inputs)
    cands = candidates(files, a.bars, a.hop, a.max_candidates)
    X = np.stack([c["vec"] for c in cands])
    return files, cands, X, similarity(X, X, a.sharpness)


def cmd_pick(a):
    files, cands, X, W = _prepare(a)
    if a.budget_bars and a.budget_bars < min(c["n_bars"] for c in cands):
        raise ValueError("--budget-bars es menor que cualquier pasaje")
    chosen, value, cert = select(W, cands, a, a.k, a.budget_bars)
    owner = np.array(chosen)[W[:, chosen].argmax(axis=1)]
    best = W[:, chosen].max(axis=1)
    os.makedirs(a.out, exist_ok=True)
    items, segs = [], []
    for rank, j in enumerate(chosen, 1):
        c = cands[j]
        scale = 480 / c["tpb"]
        notes = [(round(s * scale), max(round(s * scale) + 1, round(e * scale)), p, v, ch, prg)
                 for s, e, p, v, ch, _t, prg in c["raw"]]
        seg = {"notes": notes, "length": round(c["length"] * scale), "tempo": c["tempo"], "sig": c["sig"]}
        segs.append(seg)
        name = f"pick_{rank:02d}.mid"
        write_midi(os.path.join(a.out, name), [seg])
        items.append({"rank": rank, "midi": name, "source": c["file"], "start_bar": c["bar"],
                      "n_bars": c["n_bars"], "represents": int((owner == j).sum()),
                      "vector": {str(i): round(float(x), 5) for i, x in enumerate(c["vec"]) if x > 0}})
    if not a.no_concat:
        write_midi(os.path.join(a.out, "anthology.mid"), segs)
    report = {"tool": "anthology", "version": VERSION, "n_files": len(files), "n_candidates": len(cands),
              "objective": a.objective, "value": round(value, 3), "certified": round(cert, 3),
              "mean_similarity": round(float(best.mean()), 3),
              "covered_at_0.5": round(float((best >= 0.5).mean()), 3), "items": items}
    _write_json(report, os.path.join(a.out, "anthology.json"))
    _table(report)
    print(f"  → {a.out}")
    return 0


def _table(r):
    print(f"\n  {_c('B')}ANTHOLOGY{_c('R')} · {r['n_files']} archivo(s) · {r['n_candidates']} pasajes · {r['objective']}")
    print(f"  similitud media {r['mean_similarity']:.2f} · cubiertos {r['covered_at_0.5'] * 100:.0f} % "
          f"· certificado ≥ {r['certified'] * 100:.0f} % del óptimo\n")
    print(f"  {_c('G')} #  compases     representa  origen{_c('R')}")
    for x in r["items"]:
        rng = f"{x['start_bar']}–{x['start_bar'] + x['n_bars'] - 1}"
        print(f"  {x['rank']:>2}  {rng:<11}  {x['represents']:>10}  {x['source']}")


def cmd_curve(a):
    _f, cands, _X, W = _prepare(a)
    rows = []
    for k in range(1, min(a.max_k, len(cands)) + 1):
        chosen, value, cert = select(W, cands, a, k)
        best = W[:, chosen].max(axis=1)
        rows.append({"k": len(chosen), "mean_similarity": round(float(best.mean()), 4),
                     "covered_at_0.5": round(float((best >= 0.5).mean()), 4), "certified": round(cert, 3)})
        if len(chosen) < k:
            break
    if a.json != "-":
        print(f"\n   k   similitud  cubiertos")
        for r in rows:
            print(f"  {r['k']:>2}   {r['mean_similarity']:.3f}      {r['covered_at_0.5'] * 100:>4.0f} %  "
                  + "█" * int(r["mean_similarity"] * 30))
    if a.json:
        _write_json(rows, a.json)
    return 0


def load_anthology(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if d.get("tool") != "anthology" or not d.get("items"):
        raise ValueError(f"{path}: no es un anthology.json")
    return d


def cmd_coverage(a):
    d = load_anthology(a.anthology)
    size = sum(s for _n, s, _w in _BLOCKS)
    Y = np.zeros((len(d["items"]), size), dtype=np.float32)
    for i, it in enumerate(d["items"]):
        for k, v in it["vector"].items():
            Y[i, int(k)] = v
    cands = candidates(expand_inputs(a.inputs), a.bars, a.hop, a.max_candidates)
    W = similarity(np.stack([c["vec"] for c in cands]), Y, a.sharpness)
    best = W.max(axis=1)
    orphans = [{"file": cands[i]["file"], "start_bar": cands[i]["bar"], "n_bars": cands[i]["n_bars"],
                "similarity": round(float(best[i]), 3)} for i in np.argsort(best) if best[i] < a.threshold]
    res = {"n_candidates": len(cands), "mean_similarity": round(float(best.mean()), 3),
           "covered": round(float((best >= a.threshold).mean()), 3), "uncovered": orphans[:50]}
    if a.json != "-":
        print(f"\n  cubiertos {res['covered'] * 100:.0f} % · similitud media {res['mean_similarity']:.2f}")
        for o in orphans[:8]:
            print(f"    lejos: {o['file']} c.{o['start_bar']}  ({o['similarity']:.2f})")
    if a.json:
        _write_json(res, a.json)
    return 0


def cmd_list(a):
    _table(load_anthology(a.anthology))
    return 0


# ══════════════════════════════════════════════════════════════════════════════
#  selftest
# ══════════════════════════════════════════════════════════════════════════════

def cmd_selftest(_a):
    import contextlib
    import io
    ideas = [([0, 2, 4, 5, 7, 5, 4, 2], 240), ([0, 7, 0, 7], 960), ([12, 11, 8, 6, 5, 2, 1, 0, 3, 6, 9, 0], 160)]
    fails = 0

    def check(ok, msg):
        nonlocal fails
        fails += not ok
        print(f"  {'✓' if ok else '✗'} {msg}")

    with tempfile.TemporaryDirectory() as d:
        order = [0, 0, 1, 1, 2, 2, 0, 1, 2]
        segs = []
        for n, i in enumerate(order):               # cada idea, transportada a distinta altura
            pitches, dur = ideas[i]
            base = 60 + (0, 0, 2, 5)[n % 4]
            notes = [(t, t + dur - 10, base + pitches[(t // dur) % len(pitches)], 80, 0, 0)
                     for t in range(0, 1920, dur)]
            segs.append({"notes": notes, "length": 1920, "tempo": 500000, "sig": (4, 4)})
        src, out = os.path.join(d, "obra.mid"), os.path.join(d, "out")
        write_midi(src, segs)
        with contextlib.redirect_stdout(io.StringIO()):
            rc = main(["pick", src, "--bars", "1", "-k", "3", "--out", out])
        r = load_anthology(os.path.join(out, "anthology.json"))
        got = sorted(order[x["start_bar"] - 1] for x in r["items"])
        check(rc == 0 and got == [0, 1, 2], f"elige una de cada idea: {got}")
        check(sum(x["represents"] for x in r["items"]) == len(order), "todos los pasajes tienen representante")
        first = read_midi(os.path.join(out, "pick_01.mid"))
        check(bool(first["notes"]) and max(n[1] for n in first["notes"]) <= 1920, "el MIDI exportado dura 1 compás")
        # la cota certificada no puede superar lo que dice la fuerza bruta
        from itertools import combinations
        cands = candidates([src], 1, 1, 3000)
        X = np.stack([c["vec"] for c in cands])
        W = similarity(X, X, 3.0)
        opt = max(float(W[:, list(s)].max(axis=1).sum()) for s in combinations(range(len(cands)), 2))
        args = argparse.Namespace(objective="facility", allow_overlap=True, alpha=0.1, lam=4.0)
        _ch, val, cert = select(W, cands, args, 2)
        check(val >= (1 - 1 / math.e) * opt - 1e-6 and cert <= val / opt + 1e-6,
              f"voraz {val / opt:.3f} del óptimo, certificado {cert:.3f}")
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            main(["coverage", os.path.join(out, "anthology.json"), src, "--bars", "1", "--json", "-"])
        check(json.loads(buf.getvalue())["covered"] == 1.0, "coverage sobre el origen = 100 %")
    print(f"  {'OK' if not fails else f'{fails} fallo(s)'}")
    return 0 if not fails else 2


# ══════════════════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════════════════

def _args_cut(p):
    p.add_argument("--bars", type=int, default=2)
    p.add_argument("--hop", type=int, default=1)
    p.add_argument("--sharpness", type=float, default=3.0)
    p.add_argument("--max-candidates", type=int, default=3000)
    p.add_argument("--no-color", action="store_true")


def _args_objective(p):
    p.add_argument("--objective", choices=("facility", "linbilmes"), default="facility")
    p.add_argument("--alpha", type=float, default=0.1)
    p.add_argument("--lam", type=float, default=4.0)
    p.add_argument("--allow-overlap", action="store_true")


def build_parser():
    ap = argparse.ArgumentParser(prog="anthology.py", description="Antología mínima por maximización submodular.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick", help="Elegir pasajes")
    _args_cut(p)
    _args_objective(p)
    p.add_argument("inputs", nargs="+")
    p.add_argument("-k", type=int, default=8)
    p.add_argument("--budget-bars", type=int, default=0)
    p.add_argument("--out", default="anthology")
    p.add_argument("--no-concat", action="store_true")
    p = sub.add_parser("curve", help="Cobertura según k")
    _args_cut(p)
    _args_objective(p)
    p.add_argument("inputs", nargs="+")
    p.add_argument("--max-k", type=int, default=20)
    p.add_argument("--json")
    p = sub.add_parser("coverage", help="Cobertura de otro material")
    _args_cut(p)
    p.add_argument("anthology")
    p.add_argument("inputs", nargs="+")
    p.add_argument("--threshold", type=float, default=0.5)
    p.add_argument("--json")
    p = sub.add_parser("list", help="Tabla de un anthology.json")
    p.add_argument("anthology")
    p.add_argument("--no-color", action="store_true")
    p = sub.add_parser("selftest", help="Prueba con MIDIs sintéticos")
    p.add_argument("--no-color", action="store_true")
    return ap


def main(argv=None):
    global _USE_COLOR
    a = build_parser().parse_args(argv)
    if a.no_color:
        _USE_COLOR = False
    if getattr(a, "bars", 0) < 0 or getattr(a, "hop", 1) < 1 or getattr(a, "k", 1) < 1:
        print("ERROR: --bars ≥ 0, --hop ≥ 1 y -k ≥ 1", file=sys.stderr)
        return 1
    try:
        return {"pick": cmd_pick, "curve": cmd_curve, "coverage": cmd_coverage,
                "list": cmd_list, "selftest": cmd_selftest}[a.cmd](a)
    except (OSError, ValueError, KeyError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
