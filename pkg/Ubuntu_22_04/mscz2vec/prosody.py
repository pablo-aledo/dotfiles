#!/usr/bin/env python3
"""
prosody.py — Prosodia musical del español: silabeo, acento léxico y alineación
sílaba↔nota por programación dinámica (la sílaba tónica cae en lo fuerte)
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
lyrics_melody.py, lyrics_writer.py y csl_l2m.py conectan letra y melodía por
emoción, por número de sílabas o por controles globales, pero ninguno modela lo
que más se oye cuando se canta mal una letra: que la sílaba TÓNICA de cada
palabra caiga en una posición métricamente fuerte (o en una nota larga) y que las
átonas (artículos, preposiciones, sílabas débiles) caigan en lo débil. Una melodía
preciosa con «ca-NCIÓN» cantada «CAN-ción» suena a traducción.

Este módulo aporta las tres piezas que faltaban, sin dependencias de PLN:

  1. SILABEO + ACENTO del español, con reglas (diptongos, hiatos con tilde,
     grupos consonánticos inseparables pr/bl/tr…, dígrafos ch/ll/rr/qu/gu) y
     sinalefa opcional (la vocal final se funde con la inicial siguiente, como en
     el verso: «la‿a-gua» = 2 notas, no 3). Cada sílaba recibe una fuerza
     tónica: 1.0 tónica de polisílabo · 0.7 monosílabo tónico · 0.3 tónica de
     palabra-función larga (entre, sobre…) · 0.1 monosílabo átono (el, de, que…)
     · 0.0 sílaba átona.
  2. PESO MÉTRICO de cada posición del compás (simple y compuesto) combinado con
     la duración de la nota: una nota larga «acentúa» aunque caiga en tiempo débil.
  3. ALINEACIÓN ÓPTIMA (programación dinámica, O(sílabas × notas)) de las
     sílabas a las notas de una melodía existente, permitiendo melismas (una sílaba
     sostenida en varias notas) con un coste pequeño, y un informe de las sílabas
     que quedan en contra de la métrica. Y la operación inversa: generar un
     ESQUELETO RÍTMICO desde el texto (DP sobre duraciones) que cierra cada verso
     en compás completo y pone las tónicas en lo fuerte, para que la melodía se
     componga después sobre él (con melody_constrained, lyrics_melody, etc.).

Lo que NO hace: no escoge alturas, no detecta ironía ni rima, y la lista de
palabras átonas es corta y fija (no es un etiquetador morfológico: «como»
interrogativo/relativo no se distingue). Los extranjerismos y siglas se silabean
con las mismas reglas y pueden salir mal.
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  syll     "Qué lejos queda la canción"              sílabas y acento
  align    --text "…" | --text-file f.txt  melodia.mid [--track N] [--out con_letra.mid]
           alinea la letra a la melodía, informa de los acentos en contra y (si hay
           --out) escribe la letra como eventos «lyrics» del MIDI
  rhythm   --text-file f.txt --meter 4/4 [--durs 0.5,1,1.5,2] [--midi esqueleto.mid]
           genera un esqueleto rítmico por verso (una línea de texto = un verso)
  selftest
Salida: rc 0 ok · 1 error · 3 (align) si el acierto métrico < --min-score

COMO MÓDULO:
  from prosody import syllabify_text, align_to_notes, generate_rhythm, metric_weight

DEPENDENCIAS: numpy · mido (solo align --out y rhythm --midi) · mu_core.py (solo align)

@params v1
[syll]
text             str   required
--no-sinalefa    bool  default=false
[align]
midi             file  io=in ext=mid required
--text           str
--text-file      file  io=in ext=txt
--track          int
--out            file  io=out ext=mid
--no-sinalefa    bool  default=false
--min-score      float default=0 min=0 max=1
--json           file  io=out ext=json
[rhythm]
--text           str
--text-file      file  io=in ext=txt
--meter          str   default=4/4
--durs           str   default=0.5,1,1.5,2
--midi           file  io=out ext=mid
--pitch          int   default=67 min=0 max=127
--bpm            float default=100
--no-sinalefa    bool  default=false
--json           file  io=out ext=json
@end
"""
import argparse
import json
import math
import os
import re
import sys
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

VERSION = "1.0"

def _ensure_parent(path):
    """Crea el directorio de salida si no existe (convención de la suite)."""
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    return path


# ══════════════════════════════════════════════════════════════════════════════
#  1. SILABEO Y ACENTO
# ══════════════════════════════════════════════════════════════════════════════

STRONG = set("aeoáéóàèò")
WEAK = set("iuüï")
ACC_WEAK = set("íú")
ACCENTED = set("áéíóú")
VOWELS = STRONG | WEAK | ACC_WEAK
INSEP = {"pr", "pl", "br", "bl", "fr", "fl", "tr", "dr", "cr", "cl", "gr", "gl", "kr", "kl"}

ATONIC = {"a", "al", "ante", "bajo", "con", "contra", "de", "del", "desde", "en", "entre", "hacia",
          "hasta", "para", "por", "según", "sin", "sobre", "tras", "el", "la", "los", "las", "un",
          "una", "unos", "unas", "y", "e", "o", "u", "ni", "que", "pero", "mas", "si", "se", "me",
          "te", "lo", "le", "les", "nos", "os", "mi", "mis", "tu", "tus", "su", "sus"}


def _tokens(word: str) -> List[Tuple[str, str]]:
    """word (minúsculas, solo letras) → [('V'|'C', texto)]."""
    t, i, n = [], 0, len(word)
    while i < n:
        ch = word[i]
        nxt = word[i + 1] if i + 1 < n else ""
        nxt2 = word[i + 2] if i + 2 < n else ""
        if ch in VOWELS:
            t.append(("V", ch))
        elif ch == "y":
            t.append(("V", ch) if i == n - 1 else ("C", ch))
        elif ch in "cl" and nxt == ("h" if ch == "c" else "l"):
            t.append(("C", ch + nxt)); i += 1
        elif ch == "r" and nxt == "r":
            t.append(("C", "rr")); i += 1
        elif ch == "q" and nxt == "u":
            t.append(("C", "qu")); i += 1
        elif ch == "g" and nxt == "u" and nxt2 in ("e", "i", "é", "í"):
            t.append(("C", "gu")); i += 1
        else:
            t.append(("C", ch))
        i += 1
    return t


def _hiatus(prev: str, nxt: str, nucleus: str) -> bool:
    ps, ns = prev in STRONG, nxt in STRONG
    if ps and ns:
        return True
    if prev in ACC_WEAK or nxt in ACC_WEAK:
        return True
    if prev == nxt and prev in WEAK:
        return True
    if ns and prev in WEAK and len(nucleus) >= 2 and nucleus[0] in STRONG:
        return True                       # «a-u-i + e»: diptongo ya cerrado
    return False


def syllabify_word(word: str) -> List[str]:
    w = re.sub(r"[^a-záéíóúüñ]", "", word.lower())
    if not w:
        return []
    toks = _tokens(w)
    # núcleos vocálicos
    units: List[Tuple[str, object]] = []        # ('N', str) | ('C', [tokens])
    i = 0
    while i < len(toks):
        if toks[i][0] == "V":
            nucleus = toks[i][1]
            i += 1
            while i < len(toks) and toks[i][0] == "V":
                if _hiatus(nucleus[-1], toks[i][1], nucleus):
                    units.append(("N", nucleus)); nucleus = toks[i][1]
                else:
                    nucleus += toks[i][1]
                i += 1
            units.append(("N", nucleus))
        else:
            cl = []
            while i < len(toks) and toks[i][0] == "C":
                cl.append(toks[i][1]); i += 1
            units.append(("C", cl))
    # sílabas
    nuc_idx = [k for k, u in enumerate(units) if u[0] == "N"]
    if not nuc_idx:
        return [w]
    sylls = [[] for _ in nuc_idx]
    for si, k in enumerate(nuc_idx):
        sylls[si].append(units[k][1])
    first = nuc_idx[0]
    if first > 0 and units[0][0] == "C":
        sylls[0] = list(units[0][1]) + sylls[0]
    if units[-1][0] == "C":
        sylls[-1] = sylls[-1] + list(units[-1][1])
    for si in range(len(nuc_idx) - 1):
        a, b = nuc_idx[si], nuc_idx[si + 1]
        if b == a + 2 and units[a + 1][0] == "C":
            cl = list(units[a + 1][1]); n = len(cl)
            if n == 1:
                cut = 0
            elif n == 2:
                cut = 0 if (cl[0] + cl[1]) in INSEP and len(cl[0]) == 1 and len(cl[1]) == 1 else 1
            elif n == 3:
                cut = 1 if (cl[1] + cl[2]) in INSEP and len(cl[1]) == 1 and len(cl[2]) == 1 else 2
            else:
                cut = n - 2
            sylls[si] = sylls[si] + cl[:cut]
            sylls[si + 1] = cl[cut:] + sylls[si + 1]
    return ["".join(s) for s in sylls]


def tonic_index(word: str, sylls: Sequence[str]) -> int:
    """índice de la sílaba tónica según las reglas de acentuación."""
    if len(sylls) <= 1:
        return 0
    for k, s in enumerate(sylls):
        if any(c in ACCENTED for c in s):
            return k
    w = re.sub(r"[^a-záéíóúüñ]", "", word.lower())
    last = w[-1]
    return len(sylls) - 2 if (last in VOWELS or last in "ns") else len(sylls) - 1


def _is_vowel_start(word: str) -> bool:
    w = word.lower().lstrip("¿¡«\"'(")
    w = w[1:] if w.startswith("h") and len(w) > 1 else w
    return bool(w) and w[0] in VOWELS


def _ends_vowel(word: str) -> bool:
    w = re.sub(r"[^a-záéíóúüñ]", "", word.lower())
    return bool(w) and (w[-1] in VOWELS or w[-1] == "y" and False)


def syllabify_text(text: str, sinalefa: bool = True) -> List[List[dict]]:
    """Un verso (línea) → lista de unidades. Cada unidad: dict(text, stress, word, line, merged)."""
    out: List[List[dict]] = []
    for li, line in enumerate(l for l in text.splitlines() if l.strip()):
        words = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", line)
        units: List[dict] = []
        for wi, wd in enumerate(words):
            sy = syllabify_word(wd)
            if not sy:
                continue
            ti = tonic_index(wd, sy)
            lw = wd.lower()
            for k, s in enumerate(sy):
                if k != ti:
                    st = 0.0
                elif len(sy) == 1:
                    st = 0.1 if lw in ATONIC else 0.7
                else:
                    st = 0.3 if lw in ATONIC else 1.0
                units.append(dict(text=s, stress=st, word=wd, widx=wi, line=li, merged=False,
                                  last=(k == len(sy) - 1), first=(k == 0)))
        if sinalefa:
            merged: List[dict] = []
            for u in units:
                if merged and u["first"] and merged[-1]["last"] and merged[-1]["widx"] != u["widx"] \
                        and _ends_vowel(merged[-1]["word"]) and _is_vowel_start(u["word"]):
                    p = merged[-1]
                    p["text"] = p["text"] + "‿" + u["text"]
                    p["stress"] = max(p["stress"], u["stress"])
                    p["last"] = u["last"]; p["merged"] = True
                    p["widx"] = u["widx"]; p["word"] = u["word"]
                    continue
                merged.append(u)
            units = merged
        out.append(units)
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  2. PESO MÉTRICO
# ══════════════════════════════════════════════════════════════════════════════

def parse_meter(s: str) -> Tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)\s*", s)
    if not m:
        raise ValueError(f"compás mal formado: {s!r}")
    return int(m.group(1)), int(m.group(2))


def metric_weight(pos: float, meter: Tuple[int, int] = (4, 4)) -> float:
    """Peso 0-1 de una posición (en pulsos de negra, dentro del compás)."""
    num, den = meter
    bb = num * 4.0 / den
    pos = pos % bb
    near = lambda x: abs(pos - x) < 1e-6
    if near(0):
        return 1.0
    compound = den == 8 and num % 3 == 0 and num >= 6
    if compound:
        g = 1.5                                   # grupo = negra con puntillo
        if abs((pos / g) - round(pos / g)) < 1e-6:
            return 0.7 if num == 6 else 0.55
        if abs(pos * 2 - round(pos * 2)) < 1e-6:
            return 0.2
        return 0.08
    if num == 4 and den == 4 and near(2.0):
        return 0.7
    if abs(pos - round(pos)) < 1e-6:
        return 0.45
    if abs(pos * 2 - round(pos * 2)) < 1e-6:
        return 0.2
    if abs(pos * 4 - round(pos * 4)) < 1e-6:
        return 0.1
    return 0.05


def emphasis(pos: float, dur: float, meter=(4, 4)) -> float:
    """Acento percibido: peso métrico + efecto de duración (nota larga acentúa)."""
    return 0.65 * metric_weight(pos, meter) + 0.35 * min(1.0, dur / 2.0)


def mismatch(stress: float, emph: float) -> float:
    d = stress - emph
    return (1.5 * d * d) if d > 0 else (0.6 * d * d)   # tónica en débil pesa más que átona en fuerte


# ══════════════════════════════════════════════════════════════════════════════
#  3. ALINEACIÓN SÍLABA ↔ NOTA (DP)
# ══════════════════════════════════════════════════════════════════════════════

def align_to_notes(units: Sequence[dict], notes: Sequence[Tuple[float, float]], meter=(4, 4),
                   melisma_cost: float = 0.06, lead_cost: float = 0.3) -> dict:
    """notes: [(inicio_en_pulsos, duración)] de la melodía (monofónica, ordenada).
    Devuelve dict(assign=[índice de nota por sílaba], cost, score, bad=[…], feasible)."""
    S, N = len(units), len(notes)
    if S == 0:
        return dict(assign=[], cost=0.0, score=1.0, bad=[], feasible=True, missing=0)
    if S > N:
        return dict(assign=[], cost=float("inf"), score=0.0, bad=[], feasible=False, missing=S - N)
    emph = [emphasis(on, du, meter) for on, du in notes]
    INF = 1e18
    f = np.full((S, N), INF)
    bp = np.full((S, N), -1, dtype=int)
    for i in range(N):
        f[0][i] = mismatch(units[0]["stress"], emph[i]) + lead_cost * i
    for s in range(1, S):
        for i in range(s, N):
            best, arg = INF, -1
            for j in range(s - 1, i):
                v = f[s - 1][j] + melisma_cost * (i - j - 1)
                if v < best:
                    best, arg = v, j
            if arg >= 0:
                f[s][i] = best + mismatch(units[s]["stress"], emph[i])
                bp[s][i] = arg
    tail = [f[S - 1][i] + melisma_cost * (N - 1 - i) for i in range(N)]
    iend = int(np.argmin(tail))
    cost = float(tail[iend])
    assign = [0] * S
    i = iend
    for s in range(S - 1, -1, -1):
        assign[s] = i
        i = bp[s][i] if s > 0 else i
    return _report(units, notes, assign, emph, meter, cost)


def _report(units, notes, assign, emph, meter, cost):
    bad = []
    num = 0.0
    den = 0.0
    for s, (u, i) in enumerate(zip(units, assign)):
        st, e = u["stress"], emph[i]
        w = max(st, 0.15)                              # las átonas pesan poco en el acierto
        den += w
        num += w * max(0.0, 1.0 - 2.0 * abs(st - e) if st >= 0.3 and e < st else 1.0 - min(1.0, abs(st - e)))
        if st >= 0.7 and e < 0.4:
            bad.append(dict(kind="tónica en lo débil", syllable=u["text"], word=u["word"], note=int(i),
                            pos=notes[i][0], stress=st, emphasis=round(e, 2)))
        elif st == 0.0 and e >= 0.85:
            bad.append(dict(kind="átona en lo fuerte", syllable=u["text"], word=u["word"], note=int(i),
                            pos=notes[i][0], stress=st, emphasis=round(e, 2)))
    score = float(num / den) if den else 1.0
    return dict(assign=[int(a) for a in assign], cost=float(cost), score=max(0.0, min(1.0, score)),
                bad=bad, feasible=True, missing=0)


def naive_assign(S, N):
    return list(range(S))


def score_assignment(units, notes, assign, meter=(4, 4), melisma_cost=0.06, lead_cost=0.3):
    """Evalúa una asignación cualquiera con el MISMO coste que optimiza el DP
    (desajuste + melismas + notas iniciales sin sílaba), para poder compararlas."""
    emph = [emphasis(on, du, meter) for on, du in notes]
    cost = sum(mismatch(u["stress"], emph[i]) for u, i in zip(units, assign))
    cost += lead_cost * assign[0]
    cost += melisma_cost * sum(assign[k + 1] - assign[k] - 1 for k in range(len(assign) - 1))
    cost += melisma_cost * (len(notes) - 1 - assign[-1])
    return _report(units, notes, assign, emph, meter, cost)


# ══════════════════════════════════════════════════════════════════════════════
#  4. ESQUELETO RÍTMICO DESDE EL TEXTO (DP)
# ══════════════════════════════════════════════════════════════════════════════

def _line_rhythm(units, meter, durs, grid, n_bars, variety=0.02):
    """DP exacto: cubre n_bars compases con una duración por sílaba. None si no cabe."""
    num, den = meter
    bb = num * 4.0 / den
    # la rejilla debe dividir todas las duraciones (MCD en 1/48 de negra)
    grid = math.gcd(*(int(round(x * 48)) for x in (grid, *durs))) / 48
    T = int(round(n_bars * bb / grid))
    S = len(units)
    D = [int(round(d / grid)) for d in durs]
    INF = 1e18
    # estado (s, t, d_prev_index)
    f = {(0, 0, -1): (0.0, None)}
    for s in range(S):
        layer = {k: v for k, v in f.items() if k[0] == s}
        for (_, t, dp), (c, _prev) in layer.items():
            for di, d in enumerate(D):
                t2 = t + d
                if t2 > T:
                    continue
                if s == S - 1 and t2 != T:
                    continue
                if s < S - 1 and (T - t2) < (S - 1 - s) * min(D):
                    continue
                if s < S - 1 and (T - t2) > (S - 1 - s) * max(D):
                    continue
                pos = t * grid
                dur = durs[di]
                u = units[s]
                cost = mismatch(u["stress"], emphasis(pos, dur, meter))
                if u["last"] and dur < 1.0 and s == S - 1:
                    cost += 0.4                          # el fin del verso se alarga
                cross = (pos % bb) + dur > bb + 1e-9
                if cross and metric_weight(pos, meter) < 0.9:
                    cost += 0.25 * (u["stress"] + 0.2)   # sincopa que cruza barra sin ser el 1
                if di == dp:
                    cost += variety
                key = (s + 1, t2, di)
                tot = c + cost
                if key not in f or tot < f[key][0]:
                    f[key] = (tot, (s, t, dp))
    ends = [(v[0], k) for k, v in f.items() if k[0] == S and k[1] == T]
    if not ends:
        return None
    cost, key = min(ends)
    seq = []
    cur = key
    while cur[0] > 0:
        c, prev = f[cur]
        seq.append((prev[1] * grid, durs[cur[2]]))
        cur = prev
    seq.reverse()
    return cost, seq


def generate_rhythm(text: str, meter=(4, 4), durs=(0.5, 1.0, 1.5, 2.0), sinalefa=True,
                    grid=0.5, target_avg=1.0) -> List[dict]:
    """Un esqueleto por verso. Devuelve lista de dict(line, bars, events=[(texto, inicio, dur, stress)], cost)."""
    num, den = meter
    bb = num * 4.0 / den
    lines = syllabify_text(text, sinalefa)
    out, t_abs = [], 0.0
    for li, units in enumerate(lines):
        S = len(units)
        if S == 0:
            continue
        nmin = max(1, math.ceil(S * min(durs) / bb - 1e-9))
        nmax = max(nmin, math.ceil(S * max(durs) / bb - 1e-9))
        best = None
        for nb in range(nmin, min(nmax, nmin + 4) + 1):
            r = _line_rhythm(units, meter, list(durs), grid, nb)
            if r is None:
                continue
            c, seq = r
            avg = nb * bb / S
            c = c / S + 0.12 * abs(avg - target_avg)
            if best is None or c < best[0]:
                best = (c, nb, seq)
        if best is None:
            raise ValueError(f"verso {li + 1}: no hay forma de repartir {S} sílabas con duraciones {list(durs)}")
        c, nb, seq = best
        events = [(u["text"], t_abs + s0, d, u["stress"]) for u, (s0, d) in zip(units, seq)]
        out.append(dict(line=li, bars=nb, events=events, cost=c, start=t_abs))
        t_abs += nb * bb
    return out


def rhythm_to_midi(path, verses, meter, pitch=67, bpm=100.0, tpb=480):
    import mido
    _ensure_parent(path)
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb)
    meta = mido.MidiTrack()
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0))
    meta.append(mido.MetaMessage("time_signature", numerator=meter[0], denominator=meter[1], time=0))
    mid.tracks.append(meta)
    tr = mido.MidiTrack()
    ev = []
    for v in verses:
        for text, on, dur, st in v["events"]:
            vel = 96 if st >= 0.7 else (78 if st >= 0.3 else 62)
            ev.append((round(on * tpb), 1, vel, text))
            ev.append((round((on + dur) * tpb), 0, 0, text))
    ev.sort(key=lambda e: (e[0], e[1]))
    last = 0
    for t, on, vel, text in ev:
        if on:
            tr.append(mido.MetaMessage("lyrics", text=text.replace("‿", "_"), time=t - last)); last = t
            tr.append(mido.Message("note_on", note=pitch, velocity=vel, time=0))
        else:
            tr.append(mido.Message("note_off", note=pitch, velocity=0, time=t - last)); last = t
    mid.tracks.append(tr)
    mid.save(path)


# ══════════════════════════════════════════════════════════════════════════════
#  5. MELODÍA DESDE MIDI Y ESCRITURA DE LETRA
# ══════════════════════════════════════════════════════════════════════════════

def melody_from_midi(path, track=None):
    from mu_core import read_notes, skyline
    info = read_notes(path)
    ns = [n for n in info["notes"] if track is None or n.track == track]
    if not ns:
        raise ValueError("no hay notas en esa pista")
    if track is None:                                   # pista con la media de altura más alta
        by = {}
        for n in ns:
            by.setdefault(n.track, []).append(n)
        tk = max(by, key=lambda t: np.mean([n.pitch for n in by[t]]))
        ns = by[tk]
    else:
        tk = track
    mel = skyline(ns)
    return info, tk, mel


def write_lyrics_midi(src, dst, track, mel, units, assign, tpb):
    import mido
    mid = mido.MidiFile(src)
    ons = {}
    for u, i in zip(units, assign):
        ons[round(mel[i].on * mid.ticks_per_beat)] = u["text"].replace("‿", "_") + ("" if not u["last"] else " ")
    tr = mid.tracks[track]
    absolute, t = [], 0
    for m in tr:
        t += m.time
        absolute.append((t, m))
    for tick, text in ons.items():
        absolute.append((tick, mido.MetaMessage("lyrics", text=text, time=0)))
    absolute.sort(key=lambda x: (x[0], 0 if x[1].type == "note_off" else (2 if x[1].type == "lyrics" else 1)))
    new, last = [], 0
    for tick, m in absolute:
        m = m.copy(time=tick - last); last = tick
        new.append(m)
    mid.tracks[track] = mido.MidiTrack(new)
    mid.save(_ensure_parent(dst))


# ══════════════════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════════════════

def _text(a):
    if getattr(a, "text_file", None):
        return open(a.text_file, encoding="utf-8").read()
    if getattr(a, "text", None):
        return a.text.replace("\\n", "\n")
    raise ValueError("falta --text o --text-file")


def fmt_units(units):
    return " ".join(("·" if u["stress"] == 0 else ("▲" if u["stress"] >= 0.7 else "△")) + u["text"] for u in units)


def cmd_syll(a):
    for li, units in enumerate(syllabify_text(a.text.replace("\\n", "\n"), not a.no_sinalefa)):
        print(f"verso {li + 1}: {len(units)} sílabas métricas")
        print("  " + fmt_units(units))
    print("  (▲ tónica · △ tónica débil · · átona)")
    return 0


def cmd_align(a):
    meter_default = (4, 4)
    info, tk, mel = melody_from_midi(a.midi, a.track)
    meter = tuple(info["ts"]) if info.get("ts") else meter_default
    notes = [(n.on % 1e9, n.dur) for n in mel]
    lines = syllabify_text(_text(a), not a.no_sinalefa)
    units = [u for l in lines for u in l]
    res = align_to_notes(units, notes, meter)
    print(f"melodía: pista {tk} · {len(mel)} notas · compás {meter[0]}/{meter[1]} · {len(units)} sílabas")
    if not res["feasible"]:
        print(f"✗ faltan {res['missing']} notas para cantar la letra (sinalefa {'activa' if not a.no_sinalefa else 'desactivada'})")
        return 1
    base = score_assignment(units, notes, naive_assign(len(units), len(notes)), meter)
    print(f"acierto métrico: {res['score']:.2f}  (asignación ingenua una-sílaba-por-nota: {base['score']:.2f})")
    for b in res["bad"]:
        print(f"  ⚠ {b['kind']}: «{b['syllable']}» ({b['word']}) en nota {b['note']} · pulso {b['pos']:.2f}")
    ml = len(notes) - len(units)
    print(f"  melismas: {ml} nota(s) sostienen sílaba")
    if a.out:
        write_lyrics_midi(a.midi, a.out, tk, mel, units, res["assign"], info["tpb"])
        print(f"→ {a.out} (letra como eventos 'lyrics')")
    if a.json:
        json.dump(dict(score=res["score"], baseline=base["score"], assign=res["assign"], bad=res["bad"]),
                  open(_ensure_parent(a.json), "w"), ensure_ascii=False, indent=1)
    return 3 if res["score"] < a.min_score else 0


def cmd_rhythm(a):
    meter = parse_meter(a.meter)
    durs = tuple(float(x) for x in a.durs.split(","))
    verses = generate_rhythm(_text(a), meter, durs, not a.no_sinalefa)
    for v in verses:
        print(f"verso {v['line'] + 1}: {v['bars']} compás(es) · coste {v['cost']:.3f}")
        print("  " + "  ".join(f"{'▲' if e[3] >= 0.7 else ('△' if e[3] >= 0.3 else '·')}{e[0]}[{e[2]:g}]" for e in v["events"]))
    if a.midi:
        rhythm_to_midi(a.midi, verses, meter, a.pitch, a.bpm)
        print(f"→ {a.midi}")
    if a.json:
        json.dump(verses, open(_ensure_parent(a.json), "w"), ensure_ascii=False, indent=1)
    return 0


def selftest():
    ok_all = True

    def chk(name, cond):
        nonlocal ok_all
        ok_all &= bool(cond)
        print(f"[{'ok' if cond else 'FALLO'}] {name}")

    cases = {
        "murciélago": ["mur", "cié", "la", "go"], "canción": ["can", "ción"], "árbol": ["ár", "bol"],
        "reina": ["rei", "na"], "país": ["pa", "ís"], "construir": ["cons", "truir"], "ahora": ["a", "ho", "ra"],
        "instrumento": ["ins", "tru", "men", "to"], "teatro": ["te", "a", "tro"], "cantáis": ["can", "táis"],
        "guerra": ["gue", "rra"], "pingüino": ["pin", "güi", "no"], "hielo": ["hie", "lo"],
        "alcohol": ["al", "co", "hol"], "obstáculo": ["obs", "tá", "cu", "lo"], "transporte": ["trans", "por", "te"],
        "examen": ["e", "xa", "men"], "excelente": ["ex", "ce", "len", "te"], "continúa": ["con", "ti", "nú", "a"],
        "muy": ["muy"], "hoy": ["hoy"], "ciudad": ["ciu", "dad"], "chocolate": ["cho", "co", "la", "te"],
        "calle": ["ca", "lle"], "abrazo": ["a", "bra", "zo"], "inglés": ["in", "glés"], "compré": ["com", "pré"],
    }
    bad = [(w, syllabify_word(w), e) for w, e in cases.items() if syllabify_word(w) != e]
    chk(f"silabeo de {len(cases)} palabras" + ("" if not bad else f" — fallan {bad}"), not bad)
    st = {"canción": 1, "árbol": 0, "reina": 0, "país": 1, "música": 0, "corazón": 2, "amor": 1, "casa": 0,
          "lápiz": 0, "murciélago": 1, "examen": 1, "cantáis": 1}
    badst = [(w, tonic_index(w, syllabify_word(w))) for w, e in st.items() if tonic_index(w, syllabify_word(w)) != e]
    chk("acento léxico" + ("" if not badst else f" — fallan {badst}"), not badst)
    u = syllabify_text("la agua clara", True)[0]
    chk("sinalefa: «la agua clara» = 3 unidades (la‿a-gua-cla-ra → la‿a, gua, cla, ra → 4)" if False else
        "sinalefa funde «la‿a»", any("‿" in x["text"] for x in u) and len(u) == 4)
    chk("meter weights: 4/4 1 > 3 > 2 > corchea", metric_weight(0) > metric_weight(2) > metric_weight(1) > metric_weight(0.5))
    # alineación: negras en 4/4 con una anacrusis de notas de relleno; el DP debe mejorar a la ingenua
    text = "El corazón del bosque"
    units = syllabify_text(text)[0]
    # anacrusis (la melodía empieza en el pulso 4) y una nota larga en el 1: la asignación
    # ingenua «una sílaba por nota» pone una átona en el 1; el DP debe hacerlo mejor
    notes = [(3.0, 1.0), (4.0, 2.0), (6.0, 1.0), (7.0, 1.0), (8.0, 2.0), (10.0, 1.0), (11.0, 1.0), (12.0, 1.0), (13.0, 1.0)]
    res = align_to_notes(units, notes)
    base = score_assignment(units, notes, naive_assign(len(units), len(notes)))
    chk(f"DP mejora estrictamente a la asignación ingenua (coste {res['cost']:.3f} < {base['cost']:.3f}; acierto {res['score']:.2f} > {base['score']:.2f})",
        res["cost"] < base["cost"] - 0.5 and res["score"] > base["score"] + 0.2)
    chk("DP no deja tónicas fuertes en lo débil", not [b for b in res["bad"] if b["kind"] == "tónica en lo débil"])
    chk("inviable si faltan notas", not align_to_notes(units, notes[:3])["feasible"])
    # esqueleto rítmico
    poem = "El corazón del bosque canta\nla luna sobre el mar"
    verses = generate_rhythm(poem, (4, 4))
    ws, wu = [], []
    for v in verses:
        for _, on, d, s in v["events"]:
            (ws if s >= 0.7 else wu if s == 0 else []).append(metric_weight(on, (4, 4)) * 0.65 + 0.35 * min(1, d / 2))
    chk(f"esqueleto: énfasis medio tónicas {np.mean(ws):.2f} > átonas {np.mean(wu):.2f} + 0.1", np.mean(ws) > np.mean(wu) + 0.1)
    chk("esqueleto: cada verso cierra en compás completo", all(abs(v["events"][-1][1] + v["events"][-1][2] - v["start"] - v["bars"] * 4) < 1e-6 for v in verses))
    # 6/8
    v68 = generate_rhythm("amor de mis amores", (6, 8), (0.5, 1.0, 1.5), True)
    chk("esqueleto 6/8 viable", bool(v68))
    print("SELFTEST", "OK" if ok_all else "FALLO")
    return 0 if ok_all else 1


def build_parser():
    ap = argparse.ArgumentParser(description="Prosodia musical del español: silabeo, acento y alineación con la métrica")
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("syll"); s.add_argument("text"); s.add_argument("--no-sinalefa", action="store_true")
    al = sp.add_parser("align"); al.add_argument("midi"); al.add_argument("--text"); al.add_argument("--text-file")
    al.add_argument("--track", type=int); al.add_argument("--out"); al.add_argument("--no-sinalefa", action="store_true")
    al.add_argument("--min-score", type=float, default=0.0); al.add_argument("--json")
    r = sp.add_parser("rhythm"); r.add_argument("--text"); r.add_argument("--text-file")
    r.add_argument("--meter", default="4/4"); r.add_argument("--durs", default="0.5,1,1.5,2")
    r.add_argument("--midi"); r.add_argument("--pitch", type=int, default=67); r.add_argument("--bpm", type=float, default=100.0)
    r.add_argument("--no-sinalefa", action="store_true"); r.add_argument("--json")
    sp.add_parser("selftest")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        return {"syll": cmd_syll, "align": cmd_align, "rhythm": cmd_rhythm}.get(a.cmd, lambda _: selftest())(a)
    except (ValueError, OSError, ImportError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
