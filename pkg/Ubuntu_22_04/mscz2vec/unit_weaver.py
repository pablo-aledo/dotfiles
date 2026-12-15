#!/usr/bin/env python3
"""
unit_weaver.py — Unit Weaver: compositor por selección de unidades
(banco de fragmentos + Viterbi con coste de encaje y coste de unión)
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
El ensamblado de fragmentos de la suite decide mal por construcción:
mosaic_composer puntúa cada hueco POR SEPARADO con una suma ponderada fija y
no tiene coste de unión entre huecos consecutivos; stitcher ordena de forma
exhaustiva hasta 7 fragmentos y greedy a partir de ahí. Es el mismo problema
que la síntesis de voz por concatenación (Hunt y Black, 1996): elegir, de un
banco de unidades, la SECUENCIA que minimiza

      Σ_huecos coste_de_encaje(unidad, objetivo)
    + Σ_pares  coste_de_unión(unidad_i → unidad_i+1)

y eso se resuelve de forma exacta con programación dinámica (Viterbi), no
hueco a hueco.

TÉCNICA:
  [1] BANCO: los MIDIs se trocean en unidades de 2/4 compases alineadas a
      compás, con tonalidad constante. De cada unidad se guardan sus notas
      (melodía/bajo/armonía) y los rasgos de FRONTERA: nota y bajo inicial y
      final, acorde inicial y final (grados), cadencia, tensión (inicio/fin).
      El análisis armónico viene de score_layers.py (un solo análisis).
  [2] COSTE DE ENCAJE: tensión vs curva objetivo, cadencia exigida, modo,
      registro y cuánto hay que transportar la unidad a la tonalidad del hueco.
  [3] COSTE DE UNIÓN: salto melódico y de bajo entre el final de una unidad y
      el inicio de la siguiente, distancia en el círculo de quintas entre los
      acordes de frontera (bonus dominante→tónica), continuidad de tensión y
      un bonus por encadenar dos unidades que ya eran consecutivas en su obra.
  [4] VITERBI exacto sobre los candidatos de cada hueco (beam por hueco). Con
      FORMA (AABA…) las secciones iguales comparten unidades y se resuelven
      por descenso de coordenadas con las fronteras de los vecinos incluidas
      en el coste (exacto dentro de cada sección).
  [5] REUSO como RESTRICCIÓN (no como penalización fija): multiplicadores de
      Lagrange por unidad que se suben hasta cumplir --max-reuse.
  [6] ORDEN de fragmentos (subcomando «order»): Held-Karp EXACTO (TSP
      asimétrico) hasta 16 fragmentos (hasta 18 con --exact-max) y, por
      encima, vecino más cercano + Or-opt con reinicios.
  [7] RELLENO (subcomando «fill»): cuando no hay unidad adecuada, genera una
      melodía sobre una progresión con MONTE CARLO SECUENCIAL: miles de
      partículas, el crítico se evalúa sobre PREFIJOS (potenciales
      incrementales) y se remuestrea cuando los pesos degeneran. Se compara con
      el muestreo por rechazo (mejor de N) para el mismo N.

HONESTIDAD (leer antes de confiar):
  · El coste de encaje y los pesos son una hipótesis razonable, no verdad:
    se exponen como --w-*. Aprenderlos (perceptrón estructurado sobre obras
    ensambladas a mano) es el siguiente paso natural y no está hecho.
  · La «tensión» de cada unidad es un proxy barato (disonancia, notas
    cromáticas, densidad, registro). Para una curva mejor usa los niveles de
    info_dynamics.py como --curve.
  · Con un banco pequeño u homogéneo el resultado repite material; el
    informe indica cuántas unidades distintas y fuentes se usaron.
  · Solo ensambla unidades con el mismo número de pulsos por compás.
  · El relleno SMC es un generador con críticos de reglas, no un modelo
    aprendido: sirve para huecos y bocetos.

COMO MÓDULO:
  from unit_weaver import build_bank, load_bank, weave, held_karp, smc_melody

DEPENDENCIAS: numpy · score_layers.py (mismo directorio)

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  bank      carpeta de MIDIs → banco de unidades (.bank.json[.gz])
  info      estadísticas de un banco
  weave     banco + objetivo (compases, tonalidad, tensión, forma) → MIDI
  order     fragmentos MIDI → mejor orden de encadenado (Held-Karp) + MIDI
  fill      progresión de acordes → melodía por Monte Carlo secuencial
  selftest  banco sintético, ensamblado, TSP exacto y SMC contra rechazo

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  bank   dir [--output F] [--lengths 2,4] [--hop N] [--min-notes N]
         [--max-files N] [--meter N/D]
  info   bank
  weave  --bank F [--bars N | --form AABA --section-bars N] [--slot-bars N]
         [--key Am] [--key-plan "0:Am,16:C"] [--shape S | --curve F |
         --points "BAR:VAL,…"] [--cadence auto|none] [--plan F]
         [--max-reuse N] [--beam N] [--bpm F] [--temperature F] [--seed N]
         [--w-tension F] [--w-cad F] [--w-join F] [--w-orig F] [--w-shift F]
         [--output F]
  order  fragmentos… [--dir D] [--start F] [--end F] [--no-transpose]
         [--exact-max N] [--output F]
  fill   --chords "Am:4 F:4 C:4 G:4" [--key Am] [--particles N] [--seed N]
         [--variants N] [--no-resample] [--with-chords] [--bpm F] [--output F]
  selftest [--seed N]
  (global) --no-color

  --lengths L      Longitudes de unidad en compases (default 2,4)
  --hop N          Salto entre ventanas en compases (default 1)
  --form F         Forma por letras: AABA = 4 secciones; las letras iguales
                   comparten unidades
  --cadence auto   Final de sección: auténtica en la primera letra y en la
                   última, semicadencia en las demás; media frase: semicadencia
  --plan F         JSON {"slots":[{"bars":4,"tension":0.3,"cadence":"half",
                   "key":"Am"},…]} para control total (anula forma y curva)
  --max-reuse N    Veces máximas que puede usarse una misma unidad (default 1)
  --temperature F  Ruido de Gumbel sobre el coste de encaje para variar (0 = determinista)

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[bank]
dir            dir   io=in required
--output       file  io=out default=unit_bank.bank.json.gz
--lengths      str   default=2,4
--hop          int   default=1 min=1 max=8
--min-notes    int   default=8 min=1
--max-files    int   default=300 min=1
--meter        str   typical=4/4
[info]
bank           file  io=in required
[weave]
--bank         file  io=in required
--bars         int   default=16 min=2
--form         str   typical=AABA
--section-bars int   default=8 min=2
--slot-bars    int   default=4 min=2 max=4
--key          str   default=C typical=Am
--key-plan     str
--shape        enum  values=arch|rise|fall|wave|plateau|valley default=arch
--curve        file  io=in ext=json
--points       str
--cadence      enum  values=auto|none default=auto
--plan         file  io=in ext=json
--max-reuse    int   default=1 min=1
--beam         int   default=60 min=5 max=400
--bpm          float default=100 min=30 max=240 unit=bpm
--temperature  float default=0 min=0 max=3
--seed         int   default=0
--w-tension    float default=1.0 min=0
--w-cad        float default=1.0 min=0
--w-join       float default=1.0 min=0
--w-orig       float default=1.0 min=0
--w-shift      float default=0.08 min=0
--output       file  io=out ext=mid default=weave.mid
[order]
fragments      list  io=in ext=mid
--dir          dir   io=in
--start        file  io=in ext=mid
--end          file  io=in ext=mid
--no-transpose bool  default=false
--exact-max    int   default=16 min=2 max=18
--output       file  io=out ext=mid default=order.mid
[fill]
--chords       str   required
--key          str
--particles    int   default=400 min=20
--seed         int   default=0
--variants     int   default=1 min=1 max=8
--no-resample  bool  default=false
--with-chords  bool  default=false
--bpm          float default=100 min=30 max=240 unit=bpm
--output       file  io=out ext=mid default=fill.mid
[selftest]
--seed         int   default=0
[*]
--no-color     bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python unit_weaver.py bank ./midis/ --output corpus.bank.json.gz
  python unit_weaver.py info corpus.bank.json.gz
  python unit_weaver.py weave --bank corpus.bank.json.gz --bars 32 --key Am --shape arch
  python unit_weaver.py weave --bank corpus.bank.json.gz --form AABA --section-bars 8 --key C
  python unit_weaver.py weave --bank corpus.bank.json.gz --bars 24 --curve arco.curve.json
  python unit_weaver.py order frag1.mid frag2.mid frag3.mid frag4.mid --output orden.mid
  python unit_weaver.py fill --chords "Am:4 F:4 C:4 G:4 Am:4 F:4 E7:4 Am:4" --key Am --variants 3
  python unit_weaver.py selftest
"""

import sys
import os
import json
import gzip
import math
import argparse
import random
import itertools
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

try:
    from score_layers import (read_midi, write_midi, analyze_notes, split_roles, Note,
                              sparkline, parse_meter, NOTE_S, NOTE_F, NCH, NQ, QPCS, QUALS,
                              synth_piece)
except ImportError:
    print("ERROR: requiere score_layers.py en el mismo directorio (E/S MIDI y capas)")
    sys.exit(1)

VERSION = "1.0"
_COLORS = {"R": "\033[0m", "B": "\033[1m", "G": "\033[90m", "GRN": "\033[92m",
           "YEL": "\033[93m", "RED": "\033[91m"}
_USE_COLOR = sys.stdout.isatty()
ROLE_NAME = {"m": "melodía", "b": "bajo", "h": "armonía"}
SCALE = [{0, 2, 4, 5, 7, 9, 11}, {0, 2, 3, 5, 7, 8, 10, 11}]


def _c(k):
    return _COLORS.get(k, "") if _USE_COLOR else ""


def _ensure_parent(path):
    p = Path(path)
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)


def _tonic_mode(name: str) -> Tuple[int, int]:
    """«Am», «C», «F#m», «Bb», «C minor» → (tónica, modo)."""
    s = name.strip()
    mode = 0
    low = s.lower()
    if low.endswith(" minor") or low.endswith("min"):
        mode, s = 1, s.split()[0] if " " in s else s[:-3]
    elif s.endswith("m") and not s.endswith("dim"):
        mode, s = 1, s[:-1]
    elif low.endswith(" major"):
        s = s.split()[0]
    if s in NOTE_S:
        return NOTE_S.index(s), mode
    if s in NOTE_F:
        return NOTE_F.index(s), mode
    raise ValueError(f"tonalidad no válida: {name}")


# ══════════════════════════════════════════════════════════════════════════════
#  BANCO DE UNIDADES
# ══════════════════════════════════════════════════════════════════════════════

def tension_proxy(notes: Sequence[Note], t0: float, t1: float, tonic: int, mode: int) -> float:
    ns = [n for n in notes if t0 - 1e-6 <= n.start < t1 - 1e-6]
    if not ns:
        return 0.0
    span = max(t1 - t0, 1e-6)
    chrom = sum(1 for n in ns if (n.pitch - tonic) % 12 not in SCALE[mode]) / len(ns)
    den = min(1.0, (len(ns) / span) / 4.0)
    reg = float(np.clip((np.mean([n.pitch for n in ns]) - 48) / 36.0, 0, 1))
    vel = float(np.mean([n.vel for n in ns])) / 127.0
    pairs = diss = 0.0
    onsets: Dict[int, List[int]] = {}
    for n in ns:
        onsets.setdefault(int(round(n.start * 4)), []).append(n.pitch)
    for ps in onsets.values():
        for i in range(len(ps)):
            for j in range(i + 1, len(ps)):
                pairs += 1
                ic = abs(ps[i] - ps[j]) % 12
                diss += 1.0 if ic in (1, 6, 11) else (0.5 if ic in (2, 10) else 0.0)
    dis = diss / pairs if pairs else 0.0
    return float(np.clip(0.35 * dis + 0.25 * min(1.0, chrom * 3) + 0.25 * den + 0.10 * reg + 0.05 * vel, 0, 1))


def _cadence(prev_deg: Optional[int], last_deg: int, last_q: int) -> str:
    if last_deg == 0 and prev_deg == 7:
        return "auth"
    if last_deg == 0 and prev_deg == 5:
        return "plag"
    if last_deg == 7:
        return "half"
    if prev_deg == 7 and last_deg in (8, 9):
        return "dec"
    return "none"


def _build_unit(L: dict, role_of: dict, b0: int, nb: int, src: str, uid: str) -> Optional[dict]:
    meter = L["_meter"]
    bars = L["bars"]
    t0 = float(meter.starts[b0])
    t1 = t0 + float(sum(meter.lens[b0:b0 + nb]))
    keys = {bars[b]["key"] for b in range(b0, b0 + nb)}
    key = bars[b0]["key"] if len(keys) == 1 else max(keys, key=lambda k: sum(1 for b in range(b0, b0 + nb) if bars[b]["key"] == k))
    tname, kmode = key.split()
    tonic = NOTE_S.index(tname) if tname in NOTE_S else NOTE_F.index(tname)
    mode = 1 if kmode == "minor" else 0
    notes = [n for n in L["_notes"] if t0 - 1e-6 <= n.start < t1 - 1e-6]
    chords = [(c, s) for c, s in zip(L["chords"], L["_states"]) if c["start"] < t1 - 1e-6 and c["end"] > t0 + 1e-6 and s < NCH]
    if not notes or not chords:
        return None
    mel = sorted([n for n in notes if role_of.get(id(n)) == "m"], key=lambda n: n.start)
    bas = sorted([n for n in notes if role_of.get(id(n)) == "b"], key=lambda n: n.start)
    c0, s0 = chords[0]
    c1, s1 = chords[-1]
    d0 = ((s0 // NQ) - tonic) % 12
    d1 = ((s1 // NQ) - tonic) % 12
    pd = ((chords[-2][1] // NQ) - tonic) % 12 if len(chords) > 1 else None
    half = nb // 2 if nb >= 2 else 1
    tm = t0 + float(sum(meter.lens[b0:b0 + half]))
    unit = {"id": uid, "src": src, "bar0": b0, "n_bars": nb, "bpb": round(float(meter.lens[b0]), 4),
            "tonic": tonic, "mode": mode,
            "tension": round(tension_proxy(notes, t0, t1, tonic, mode), 4),
            "t_start": round(tension_proxy(notes, t0, tm, tonic, mode), 4),
            "t_end": round(tension_proxy(notes, tm, t1, tonic, mode), 4),
            "density": round(len(notes) / (t1 - t0), 3),
            "reg": round(float(np.mean([n.pitch for n in mel])) if mel else float(np.mean([n.pitch for n in notes])), 2),
            "first_mel": mel[0].pitch if mel else -1, "last_mel": mel[-1].pitch if mel else -1,
            "first_bass": bas[0].pitch if bas else -1, "last_bass": bas[-1].pitch if bas else -1,
            "start_root": s0 // NQ, "end_root": s1 // NQ, "start_deg": d0, "end_deg": d1,
            "end_q": s1 % NQ, "cad": _cadence(pd, d1, s1 % NQ),
            "notes": [[n.pitch, round(n.start - t0, 3), round(min(n.end, t1) - n.start, 3), n.vel,
                       role_of.get(id(n), "h")] for n in sorted(notes, key=lambda x: (x.start, x.pitch))]}
    return unit


def extract_units(path: str, lengths: Sequence[int], hop: int, min_notes: int,
                  meter_override=None, whole: bool = False) -> List[dict]:
    info = read_midi(path)
    pitched = [n for n in info.notes if n.ch != 9 and n.end > n.start]
    if len(pitched) < min_notes:
        return []
    L = analyze_notes(info.notes, ts_events=info.ts, meter_override=meter_override)
    meter = L["_meter"]
    roles = split_roles(L["_notes"])
    role_of = {}
    for r, tag in (("melody", "m"), ("bass", "b"), ("harmony", "h")):
        for n in roles[r]:
            role_of[id(n)] = tag
    nb_tot = meter.n_bars
    base = os.path.basename(path)
    out = []
    if whole:
        u = _build_unit(L, role_of, 0, nb_tot, base, f"{base}#all")
        return [u] if u else []
    for nb in lengths:
        for b0 in range(0, nb_tot - nb + 1, hop):
            if len(set(np.round(meter.lens[b0:b0 + nb], 4))) > 1:
                continue
            if len({L["bars"][b]["key"] for b in range(b0, b0 + nb)}) > 1:
                continue
            u = _build_unit(L, role_of, b0, nb, base, f"{base}#{b0}x{nb}")
            if u and len(u["notes"]) >= min_notes:
                out.append(u)
    return out


def build_bank(files: Sequence[str], lengths=(2, 4), hop=1, min_notes=8, meter_override=None,
               verbose=True) -> dict:
    units = []
    for f in files:
        try:
            us = extract_units(f, lengths, hop, min_notes, meter_override)
            units += us
            if verbose:
                print(f"  {os.path.basename(f):<40} {len(us):>4} unidades")
        except Exception as e:
            if verbose:
                print(f"  [salta] {os.path.basename(f)}: {e}")
    return {"tool": "unit_weaver", "version": VERSION, "lengths": list(lengths), "units": units}


def save_bank(bank: dict, path: str):
    _ensure_parent(path)
    data = json.dumps(bank, separators=(",", ":")).encode()
    if path.endswith(".gz"):
        with gzip.open(path, "wb") as f:
            f.write(data)
    else:
        Path(path).write_bytes(data)


def load_bank(path: str) -> dict:
    raw = Path(path).read_bytes()
    if path.endswith(".gz") or raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode())


class BankArr:
    """Vistas numpy de los rasgos de frontera para evaluar costes vectorizados."""

    def __init__(self, units: List[dict]):
        self.units = units
        g = lambda k, dt=float: np.array([u[k] for u in units], dtype=dt)
        self.n_bars, self.bpb = g("n_bars", int), g("bpb")
        self.tonic, self.mode = g("tonic", int), g("mode", int)
        self.tension, self.t_start, self.t_end = g("tension"), g("t_start"), g("t_end")
        self.reg = g("reg")
        self.first_mel, self.last_mel = g("first_mel"), g("last_mel")
        self.first_bass, self.last_bass = g("first_bass"), g("last_bass")
        self.start_root, self.end_root = g("start_root", int), g("end_root", int)
        self.start_deg, self.end_deg = g("start_deg", int), g("end_deg", int)
        self.cad = np.array([u["cad"] for u in units])
        self.src = np.array([u["src"] for u in units])
        self.bar0 = g("bar0", int)
        self.fifths = lambda r: (7 * r) % 12


def _fifths_dist(ra: np.ndarray, rb: np.ndarray) -> np.ndarray:
    d = np.abs(((7 * ra) % 12)[:, None] - ((7 * rb) % 12)[None, :])
    return np.minimum(d, 12 - d)


def join_matrix(A: BankArr, ia: np.ndarray, sa: np.ndarray, ib: np.ndarray, sb: np.ndarray,
                w_join: float = 1.0, w_orig: float = 1.0) -> np.ndarray:
    """Coste de unir las unidades ia (transportadas sa) con ib (transportadas sb): matriz |ia|×|ib|."""
    lm = (A.last_mel[ia] + sa)[:, None]
    fm = (A.first_mel[ib] + sb)[None, :]
    dm = np.abs(lm - fm)
    ok = (A.last_mel[ia][:, None] >= 0) & (A.first_mel[ib][None, :] >= 0)
    cm = np.where(ok, 0.15 * np.maximum(dm - 2, 0) + 3.0 * (dm > 12), 0.0)
    lb = (A.last_bass[ia] + sa)[:, None]
    fb = (A.first_bass[ib] + sb)[None, :]
    db = np.abs(lb - fb)
    okb = (A.last_bass[ia][:, None] >= 0) & (A.first_bass[ib][None, :] >= 0)
    cb = np.where(okb, 0.09 * np.maximum(db - 2, 0) + 1.5 * (db > 14), 0.0)
    ra = (A.end_root[ia] + sa) % 12
    rb = (A.start_root[ib] + sb) % 12
    ch = 0.35 * _fifths_dist(ra, rb)
    dom = (A.end_deg[ia][:, None] == 7) & (A.start_deg[ib][None, :] == 0)
    ch = ch - 0.8 * dom
    ct = 0.8 * np.abs(A.t_end[ia][:, None] - A.t_start[ib][None, :])
    seq = (A.src[ia][:, None] == A.src[ib][None, :]) & (A.bar0[ib][None, :] == (A.bar0[ia] + A.n_bars[ia])[:, None])
    return w_join * (cm + cb + ch + ct) - w_orig * 2.0 * seq


# ══════════════════════════════════════════════════════════════════════════════
#  OBJETIVO: HUECOS, TENSIÓN, CADENCIA, FORMA
# ══════════════════════════════════════════════════════════════════════════════

def shape_curve(shape: str, x: float) -> float:
    if shape == "arch":
        return 0.25 + 0.65 * math.exp(-((x - 0.62) / 0.28) ** 2)
    if shape == "rise":
        return 0.2 + 0.7 * x ** 1.4
    if shape == "fall":
        return 0.9 - 0.7 * x ** 0.8
    if shape == "wave":
        return 0.5 + 0.35 * math.sin(4 * math.pi * x - math.pi / 2) * (0.6 + 0.4 * x)
    if shape == "valley":
        return 0.85 - 0.6 * math.exp(-((x - 0.5) / 0.22) ** 2)
    return 0.5


def make_slots(a) -> Tuple[List[dict], List[Tuple[str, List[int]]]]:
    """Devuelve (huecos, secciones[(letra, [índices de hueco])])."""
    if a.plan:
        with open(a.plan, encoding="utf-8") as f:
            P = json.load(f)
        slots, pos = [], 0
        for s in P["slots"]:
            slots.append({"bars": int(s["bars"]), "bar0": pos, "tension": float(s.get("tension", 0.5)),
                          "cadence": s.get("cadence", "none"),
                          "key": _tonic_mode(s["key"]) if s.get("key") else _tonic_mode(a.key)})
            pos += int(s["bars"])
        return slots, [("X", list(range(len(slots))))]
    sb = a.slot_bars
    if a.form:
        sec_bars = a.section_bars
        nsec = len(a.form)
        total = nsec * sec_bars
    else:
        total = a.bars
        sec_bars = total
        nsec = 1
    if sec_bars % sb:
        raise ValueError(f"los {sec_bars} compases de sección no son múltiplo de --slot-bars={sb}")
    keyplan = []
    for part in (a.key_plan or "").split(","):
        if part.strip():
            b, k = part.split(":")
            keyplan.append((int(b), _tonic_mode(k)))
    keyplan.sort()
    base_key = _tonic_mode(a.key)
    curve = None
    if a.curve:
        with open(a.curve, encoding="utf-8") as f:
            curve = np.array(json.load(f)["curve"], dtype=float)
    pts = None
    if a.points:
        pts = sorted((float(x), float(y)) for x, y in (p.split(":") for p in a.points.split(",")))
    slots = []
    per_sec = sec_bars // sb
    for i in range(nsec * per_sec):
        bar0 = i * sb
        centre = bar0 + sb / 2.0
        x = centre / total
        if curve is not None:
            t = float(np.interp(x, np.linspace(0, 1, len(curve)), curve))
        elif pts:
            t = float(np.interp(centre, [p[0] for p in pts], [p[1] for p in pts]))
        else:
            t = shape_curve(a.shape, x)
        key = base_key
        for (b, k) in keyplan:
            if bar0 >= b:
                key = k
        slots.append({"bars": sb, "bar0": bar0, "tension": t, "cadence": "none", "key": key})
    sections: List[Tuple[str, List[int]]] = []
    if a.form:
        for si, letter in enumerate(a.form):
            sections.append((letter, list(range(si * per_sec, (si + 1) * per_sec))))
    else:
        sections.append(("X", list(range(len(slots)))))
    if a.cadence == "auto":
        first_letter = a.form[0] if a.form else None
        for si, (letter, idxs) in enumerate(sections):
            last_sec = si == len(sections) - 1
            for pi, sidx in enumerate(idxs):
                end_bar = slots[sidx]["bar0"] + slots[sidx]["bars"]
                if pi == len(idxs) - 1:
                    slots[sidx]["cadence"] = "auth" if (last_sec or not a.form or letter == first_letter) else "half"
                elif (end_bar // 4) % 2 == 1 and end_bar % 4 == 0:
                    slots[sidx]["cadence"] = "half"
    return slots, sections


# ══════════════════════════════════════════════════════════════════════════════
#  SOLUCIÓN: VITERBI + DESCENSO DE COORDENADAS + LAGRANGE
# ══════════════════════════════════════════════════════════════════════════════

CAD_COST = {("auth", "auth"): 0.0, ("auth", "plag"): 1.0, ("auth", "half"): 2.5, ("auth", "dec"): 2.5,
            ("auth", "none"): 3.0, ("half", "half"): 0.0, ("half", "auth"): 1.5, ("half", "plag"): 2.0,
            ("half", "dec"): 2.0, ("half", "none"): 2.5, ("none", "none"): 0.0, ("none", "auth"): 1.0,
            ("none", "half"): 0.5, ("none", "plag"): 0.3, ("none", "dec"): 0.3}


def shifts_for(A: BankArr, key: Tuple[int, int]) -> np.ndarray:
    return ((key[0] - A.tonic + 6) % 12) - 6


def target_cost(A: BankArr, slot: dict, W: dict, reg_target: float) -> np.ndarray:
    ok = (A.n_bars == slot["bars"]) & (np.abs(A.bpb - W["bpb"]) < 1e-6)
    sh = shifts_for(A, slot["key"])
    c = W["tension"] * 4.0 * np.abs(A.tension - slot["tension"])
    cc = np.array([CAD_COST.get((slot["cadence"], x), 2.0) for x in A.cad])
    c = c + W["cad"] * cc
    c = c + 3.0 * (A.mode != slot["key"][1])
    c = c + W["shift"] * np.abs(sh)
    c = c + 0.5 * np.abs(A.reg + sh - reg_target) / 12.0
    return np.where(ok, c, np.inf)


def viterbi(nodes: List[np.ndarray], edges: List[np.ndarray], left: Optional[np.ndarray] = None,
            right: Optional[np.ndarray] = None) -> Tuple[List[int], float]:
    n = len(nodes)
    d = nodes[0] + (left if left is not None else 0.0)
    bp = []
    for k in range(1, n):
        M = d[:, None] + edges[k - 1]
        a = M.argmin(0)
        bp.append(a)
        d = M[a, np.arange(M.shape[1])] + nodes[k]
    if right is not None:
        d = d + right
    j = int(d.argmin())
    best = float(d[j])
    path = [j]
    for k in range(n - 2, -1, -1):
        j = int(bp[k][j])
        path.append(j)
    path.reverse()
    return path, best


def weave(bank: dict, slots: List[dict], sections: List[Tuple[str, List[int]]], beam: int = 60,
          max_reuse: int = 1, W: Optional[dict] = None, temperature: float = 0.0, seed: int = 0,
          verbose: bool = False) -> dict:
    W = dict({"tension": 1.0, "cad": 1.0, "join": 1.0, "orig": 1.0, "shift": 0.08, "bpb": 4.0}, **(W or {}))
    units = bank["units"]
    if not units:
        raise ValueError("el banco está vacío")
    A = BankArr(units)
    rng = np.random.default_rng(seed)
    reg_target = float(np.median(A.reg))
    n_slots = len(slots)
    tcost = [target_cost(A, s, W, reg_target) for s in slots]
    if temperature > 0:
        tcost = [t + temperature * rng.gumbel(size=len(t)) * np.isfinite(t) for t in tcost]
    for i, t in enumerate(tcost):
        if not np.isfinite(t).any():
            raise ValueError(f"hueco {i + 1} ({slots[i]['bars']} compases): el banco no tiene unidades de esa "
                             f"longitud con {W['bpb']:g} pulsos por compás")
    sh_all = [shifts_for(A, s["key"]) for s in slots]
    # secciones por letra: ocurrencias
    letters: Dict[str, List[List[int]]] = {}
    order_letters: List[str] = []
    for (lt, idxs) in sections:
        if lt not in letters:
            letters[lt] = []
            order_letters.append(lt)
        letters[lt].append(idxs)
    lam = np.zeros(len(units))
    assign: Dict[int, Tuple[int, int]] = {}      # hueco → (unidad, shift)

    def solve_letter(lt: str):
        occs = letters[lt]
        m = len(occs[0])
        cands, nodes = [], []
        for k in range(m):
            tot = sum(tcost[o[k]] for o in occs) + lam
            ci = np.argsort(tot)[:beam]
            ci = ci[np.isfinite(tot[ci])]
            cands.append(ci)
            nodes.append(tot[ci])
        edges = []
        for k in range(m - 1):
            M = np.zeros((len(cands[k]), len(cands[k + 1])))
            for o in occs:
                M += join_matrix(A, cands[k], sh_all[o[k]][cands[k]], cands[k + 1], sh_all[o[k + 1]][cands[k + 1]],
                                 W["join"], W["orig"])
            edges.append(M)
        left = right = None
        for o in occs:
            p = o[0] - 1
            if p >= 0 and p in assign and p not in o:
                u, s = assign[p]
                v = join_matrix(A, np.array([u]), np.array([s]), cands[0], sh_all[o[0]][cands[0]], W["join"], W["orig"])[0]
                left = v if left is None else left + v
            q = o[-1] + 1
            if q < n_slots and q in assign and q not in o:
                u, s = assign[q]
                v = join_matrix(A, cands[-1], sh_all[o[-1]][cands[-1]], np.array([u]), np.array([s]), W["join"], W["orig"])[:, 0]
                right = v if right is None else right + v
        path, _ = viterbi(nodes, edges, left, right)
        for k in range(m):
            u = int(cands[k][path[k]])
            for o in occs:
                assign[o[k]] = (u, int(sh_all[o[k]][u]))

    rounds = 0
    for rounds in range(1, 13):
        for _sweep in range(1 if len(letters) == 1 else 3):
            for lt in order_letters:
                solve_letter(lt)
        use: Dict[int, int] = {}
        for lt in order_letters:
            for k in range(len(letters[lt][0])):
                u = assign[letters[lt][0][k]][0]
                use[u] = use.get(u, 0) + 1
        viol = [u for u, c in use.items() if c > max_reuse]
        if verbose:
            print(f"    ronda {rounds}: {len(viol)} unidades sobre-usadas")
        if not viol:
            break
        for u in viol:
            lam[u] += 0.8 * (use[u] - max_reuse)
    total = total_cost(A, slots, assign, tcost, W, sh_all)
    # baseline: mosaico independiente por hueco (lo que hace mosaic_composer)
    base_assign, used = {}, {}
    for i in range(n_slots):
        t = tcost[i].copy()
        for u, c in used.items():
            if c >= max_reuse:
                t[u] = np.inf
        u = int(np.argmin(t))
        used[u] = used.get(u, 0) + 1
        base_assign[i] = (u, int(sh_all[i][u]))
    base_total = total_cost(A, slots, base_assign, tcost, W, sh_all)
    return {"assign": assign, "slots": slots, "cost": total, "baseline_cost": base_total, "rounds": rounds,
            "array": A, "units": units, "reuse_ok": not viol, "sections": sections}


def total_cost(A, slots, assign, tcost, W, sh_all) -> dict:
    t = sum(float(tcost[i][assign[i][0]]) for i in range(len(slots)))
    j = 0.0
    for i in range(len(slots) - 1):
        u, s = assign[i]
        v, r = assign[i + 1]
        j += float(join_matrix(A, np.array([u]), np.array([s]), np.array([v]), np.array([r]), W["join"], W["orig"])[0, 0])
    return {"target": round(t, 3), "join": round(j, 3), "total": round(t + j, 3)}


def render_weave(res: dict, path: str, bpm: float):
    units, slots, assign = res["units"], res["slots"], res["assign"]
    bpb = res["array"].bpb[0]
    tracks = {"m": [], "b": [], "h": []}
    for i, s in enumerate(slots):
        u, sh = assign[i]
        un = units[u]
        t0 = s["bar0"] * float(un["bpb"])
        for (p, st, d, v, r) in un["notes"]:
            pp = p + sh
            while pp < 21:
                pp += 12
            while pp > 108:
                pp -= 12
            tracks[r].append(Note(pp, t0 + st, t0 + st + d, v, {"m": 0, "b": 1, "h": 2}[r], {"m": 0, "b": 1, "h": 2}[r]))
    order = [r for r in ("m", "b", "h") if tracks[r]]
    write_midi(path, [tracks[r] for r in order], bpm=bpm, ts=(int(round(bpb)), 4), names=[ROLE_NAME[r] for r in order])


def print_weave(res: dict):
    B, R, G = _c("B"), _c("R"), _c("G")
    slots, assign, units = res["slots"], res["assign"], res["units"]
    print(f"\n  {B}{'hueco':<6}{'compases':<10}{'tens.obj':>9}{'tens.uni':>9}  {'cad.obj':<8}{'cad.uni':<8}{'trans.':>7}  unidad{R}")
    for i, s in enumerate(slots):
        u, sh = assign[i]
        un = units[u]
        print(f"  {i + 1:<6}{s['bar0'] + 1:>3}-{s['bar0'] + s['bars']:<6}{s['tension']:>9.2f}{un['tension']:>9.2f}  "
              f"{s['cadence']:<8}{un['cad']:<8}{sh:>+7d}  {un['id']}")
    c, b = res["cost"], res["baseline_cost"]
    gain = (b["total"] - c["total"]) / max(abs(b["total"]), 1e-9) * 100
    print(f"\n  coste total (encaje + unión): {c['total']:.2f}  [encaje {c['target']:.2f} · unión {c['join']:.2f}]")
    print(f"  mosaico independiente por hueco: {b['total']:.2f}  [encaje {b['target']:.2f} · unión {b['join']:.2f}]"
          f"  → mejora {gain:+.0f}%")
    uu = {assign[i][0] for i in range(len(slots))}
    ss = {units[u]["src"] for u in uu}
    print(f"  unidades distintas: {len(uu)} de {len(slots)} huecos · obras fuente: {len(ss)}"
          f" · restricción de reuso: {'cumplida' if res['reuse_ok'] else 'NO cumplida (banco insuficiente)'}")
    t_obj = [s["tension"] for s in slots]
    t_got = [units[assign[i][0]]["tension"] for i in range(len(slots))]
    print(f"  {G}tensión objetivo {sparkline(t_obj, 0, 1)}   obtenida {sparkline(t_got, 0, 1)}{R}")


# ══════════════════════════════════════════════════════════════════════════════
#  ORDEN DE FRAGMENTOS: HELD-KARP EXACTO
# ══════════════════════════════════════════════════════════════════════════════

def held_karp(C: np.ndarray, start: Optional[int] = None, end: Optional[int] = None) -> Tuple[List[int], float]:
    """Camino hamiltoniano de coste mínimo en un grafo dirigido (TSP asimétrico exacto)."""
    n = C.shape[0]
    if n == 1:
        return [0], 0.0
    INF = float("inf")
    dp = np.full((1 << n, n), INF)
    par = np.full((1 << n, n), -1, dtype=np.int16)
    for i in range(n):
        if start is None or i == start:
            dp[1 << i, i] = 0.0
    for mask in range(1, 1 << n):
        row = dp[mask]
        if not np.isfinite(row).any():
            continue
        cand = row[:, None] + C
        for j in range(n):
            if mask >> j & 1:
                continue
            if end is not None and j == end and mask != (1 << n) - 1 - (1 << j):
                continue
            col = cand[:, j]
            l = int(col.argmin())
            v = col[l]
            nm = mask | (1 << j)
            if v < dp[nm, j]:
                dp[nm, j] = v
                par[nm, j] = l
    full = (1 << n) - 1
    last_row = dp[full]
    if end is not None:
        j = end
    else:
        j = int(last_row.argmin())
    best = float(last_row[j])
    path, mask = [j], full
    while True:
        p = int(par[mask, j])
        if p < 0:
            break
        mask ^= 1 << j
        j = p
        path.append(j)
    path.reverse()
    return path, best


def path_cost(C: np.ndarray, path: Sequence[int]) -> float:
    return float(sum(C[a, b] for a, b in zip(path[:-1], path[1:])))


def heuristic_order(C: np.ndarray, start=None, end=None, restarts: int = 40, seed: int = 0):
    """Vecino más cercano + Or-opt (segmentos de 1-3) con reinicios, para n grande."""
    n = C.shape[0]
    rng = random.Random(seed)
    best, bc = None, float("inf")
    for r in range(restarts):
        cur = start if start is not None else rng.randrange(n)
        path, left = [cur], set(range(n)) - {cur}
        if end is not None:
            left.discard(end)
        while left:
            nxt = min(left, key=lambda j: C[path[-1], j] + (rng.random() * 0.2 if r else 0))
            path.append(nxt)
            left.discard(nxt)
        if end is not None and end not in path:
            path.append(end)
        improved = True
        while improved:
            improved = False
            for seg in (1, 2, 3):
                for i in range(0 if start is None else 1, len(path) - seg + 1):
                    if end is not None and (len(path) - 1) in range(i, i + seg):
                        continue
                    piece = path[i:i + seg]
                    rest = path[:i] + path[i + seg:]
                    base = path_cost(C, path)
                    for k in range(0 if start is None else 1, len(rest) + 1):
                        if end is not None and k == len(rest):
                            continue
                        cand = rest[:k] + piece + rest[k:]
                        c = path_cost(C, cand)
                        if c < base - 1e-9:
                            path, base, improved = cand, c, True
                            break
                    if improved:
                        break
                if improved:
                    break
        c = path_cost(C, path)
        if c < bc:
            best, bc = path, c
    return best, bc


def nearest_neighbour(C: np.ndarray, start: Optional[int] = None) -> Tuple[List[int], float]:
    n = C.shape[0]
    cur = start if start is not None else 0
    path, left = [cur], set(range(n)) - {cur}
    while left:
        nxt = min(left, key=lambda j: C[path[-1], j])
        path.append(nxt)
        left.discard(nxt)
    return path, path_cost(C, path)


# ══════════════════════════════════════════════════════════════════════════════
#  RELLENO: MONTE CARLO SECUENCIAL
# ══════════════════════════════════════════════════════════════════════════════

def parse_chords(text: str) -> List[Tuple[int, int, float]]:
    out = []
    for tok in text.split():
        name, _, d = tok.partition(":")
        beats = float(d) if d else 4.0
        i = 2 if len(name) > 1 and name[1] in "#b" else 1
        r = name[:i]
        suf = name[i:]
        root = NOTE_S.index(r) if r in NOTE_S else NOTE_F.index(r)
        q = {"": 0, "M": 0, "m": 1, "min": 1, "-": 1, "dim": 2, "°": 2, "7": 3, "m7": 4, "min7": 4, "-7": 4,
             "maj7": 5, "M7": 5, "Maj7": 5}.get(suf)
        if q is None:
            raise ValueError(f"acorde no reconocido: {tok}")
        out.append((root, q, beats))
    return out


def smc_melody(chords: List[Tuple[int, int, float]], key: Tuple[int, int], n_particles: int = 400,
               seed: int = 0, resample: bool = True, low: int = 57, high: int = 81, grid: float = 0.5) -> dict:
    rng = np.random.default_rng(seed)
    total = sum(c[2] for c in chords)
    steps = int(round(total / grid))
    N = n_particles
    P = np.arange(low, high + 1)
    C_ = len(P)
    chord_at, bounds = [], []
    t = 0.0
    for (r, q, b) in chords:
        for _ in range(int(round(b / grid))):
            chord_at.append((r, q))
        bounds.append(len(chord_at))
    ct_mask = []
    for (r, q) in chord_at:
        m = np.zeros(12, dtype=bool)
        for iv in QPCS[q]:
            m[(r + iv) % 12] = True
        ct_mask.append(m)
    scale = np.zeros(12, dtype=bool)
    for iv in SCALE[key[1]]:
        scale[(key[0] + iv) % 12] = True
    cur = np.full(N, -1)
    last_iv = np.zeros(N, dtype=int)
    i1 = np.zeros(N, dtype=int)
    run_same = np.zeros(N, dtype=int)
    hist = np.full((N, steps), -1, dtype=int)
    codes = np.full((N, steps), -1, dtype=int)
    n_on = np.zeros(N, dtype=int)
    logw = np.zeros(N)
    score = np.zeros(N)
    ess_log = []
    mid = (low + high) / 2.0
    for s in range(steps):
        pos_beats = (s * grid) % 4.0
        strong = abs(pos_beats - round(pos_beats)) < 1e-6 and int(round(pos_beats)) in (0, 2)
        ct = ct_mask[s]
        p_hold = 0.0 if s == 0 else (0.18 if strong else 0.42)
        hold = (rng.random(N) < p_hold) & (cur > 0)
        base = np.where(cur > 0, cur, mid)[:, None]
        iv = P[None, :] - base
        w = np.exp(-np.abs(iv) / 2.5)
        pcs = P % 12
        w = w * np.where(scale[pcs], 3.0, 0.15)[None, :] * np.where(ct[pcs], 3.0 if strong else 1.6, 1.0)[None, :]
        w = w * (1 + 0 * iv)
        cum = np.cumsum(w, axis=1)
        u = rng.random(N)[:, None] * cum[:, -1:]
        pick = (cum < u).sum(1)
        newp = P[np.minimum(pick, C_ - 1)]
        phi = np.zeros(N)
        # cambio de acorde con nota mantenida
        if s > 0 and chord_at[s] != chord_at[s - 1]:
            held = hold & ~ct[np.where(cur > 0, cur, 0) % 12]
            phi -= 0.8 * held
        onset = ~hold
        ivn = np.where(cur > 0, newp - cur, 0)
        a = np.abs(ivn)
        phi += onset * (-0.25 * np.maximum(0, a - 4) - 1.0 * (a > 9))
        nct = ~ct[newp % 12]
        phi += onset * (strong * np.where(nct, -1.0, 0.6) + (0.0 if strong else 1.0) * (~scale[newp % 12]) * -1.5)
        leap_prev = np.abs(last_iv) > 4
        resolved = (np.sign(ivn) == -np.sign(last_iv)) & (a <= 2) & (a > 0)
        phi += onset * leap_prev * np.where(resolved, 0.5, -0.6)
        same = onset & (ivn == 0) & (cur > 0)
        run_new = np.where(same, run_same + 1, 0)
        phi += onset * (-0.5 * (run_new >= 2))
        peak = 0.62
        arch = low + 6 + (high - low - 8) * math.exp(-(((s / max(steps - 1, 1)) - peak) / 0.3) ** 2)
        phi += onset * (-0.04 * np.abs(newp - arch))
        code = (np.clip(ivn, -12, 12) + 12) * 625 + (np.clip(last_iv, -12, 12) + 12) * 25 + (np.clip(i1, -12, 12) + 12)
        if s > 0:
            seen = (codes[:, :s] == code[:, None]).any(1) & onset & (cur > 0)
            phi += 0.4 * seen
        if s == steps - 1:
            fin = np.where(onset, newp, cur)
            phi += 1.5 * ct[fin % 12] - 2.0 * ~ct[fin % 12]
        # aplicar
        newcur = np.where(onset, newp, cur)
        hist[:, s] = np.where(onset, newp, -1)
        codes[:, s] = np.where(onset & (cur > 0), code, -1)
        i1 = np.where(onset, last_iv, i1)
        last_iv = np.where(onset & (cur > 0), ivn, last_iv)
        run_same = np.where(onset, run_new, run_same)
        cur = newcur
        logw += phi
        score += phi
        # remuestreo por ESS
        wn = np.exp(logw - logw.max())
        ess = wn.sum() ** 2 / (wn ** 2).sum()
        if resample and ess < N / 2 and s < steps - 1:
            ess_log.append((s, round(float(ess), 1)))
            cs = np.cumsum(wn / wn.sum())
            idx = np.searchsorted(cs, (rng.random() + np.arange(N)) / N)
            idx = np.minimum(idx, N - 1)
            cur, last_iv, i1, run_same = cur[idx], last_iv[idx], i1[idx], run_same[idx]
            hist, codes, score = hist[idx], codes[idx], score[idx]
            logw = np.zeros(N)
    order = np.argsort(-score)
    return {"hist": hist, "score": score, "order": order, "grid": grid, "resampled": len(ess_log),
            "best": float(score[order[0]]), "mean": float(score.mean())}


def melody_notes(h: np.ndarray, grid: float, vel: int = 85) -> List[Note]:
    notes, i, n = [], 0, len(h)
    while i < n:
        if h[i] > 0:
            j = i + 1
            while j < n and h[j] < 0:
                j += 1
            notes.append(Note(int(h[i]), i * grid, j * grid, vel, 0, 0))
            i = j
        else:
            i += 1
    return notes


def chord_notes(chords, vel: int = 60) -> Tuple[List[Note], List[Note]]:
    bass, harm, t = [], [], 0.0
    for (r, q, b) in chords:
        bass.append(Note(36 + r if r < 6 else 24 + r, t, t + b, 80, 1, 1))
        for iv in QPCS[q][:3]:
            harm.append(Note(48 + ((r + iv) % 12), t, t + b, vel, 2, 2))
        t += b
    return bass, harm


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDOS
# ══════════════════════════════════════════════════════════════════════════════

def _list_midis(d: str) -> List[str]:
    return sorted(str(p) for p in Path(d).rglob("*") if p.suffix.lower() in (".mid", ".midi"))


def cmd_bank(a) -> int:
    files = _list_midis(a.dir)[:a.max_files]
    lengths = tuple(int(x) for x in a.lengths.split(","))
    print(f"  construyendo banco con {len(files)} ficheros (longitudes {lengths}, salto {a.hop})…")
    bank = build_bank(files, lengths, a.hop, a.min_notes, parse_meter(a.meter))
    if not bank["units"]:
        print("[ERROR] no se extrajo ninguna unidad", file=sys.stderr)
        return 1
    save_bank(bank, a.output)
    print(f"  {len(bank['units'])} unidades → {a.output}")
    return 0


def cmd_info(a) -> int:
    bank = load_bank(a.bank)
    us = bank["units"]
    from collections import Counter
    print(f"  {len(us)} unidades de {len({u['src'] for u in us})} obras")
    print(f"  longitudes: {dict(Counter(u['n_bars'] for u in us))}")
    print(f"  pulsos/compás: {dict(Counter(u['bpb'] for u in us))}")
    print(f"  modos: major {sum(1 for u in us if u['mode'] == 0)} · minor {sum(1 for u in us if u['mode'] == 1)}")
    print(f"  cadencias: {dict(Counter(u['cad'] for u in us))}")
    t = np.array([u["tension"] for u in us])
    print(f"  tensión (proxy): media {t.mean():.2f}  σ {t.std():.2f}  {sparkline(np.histogram(t, bins=20, range=(0, 1))[0])}")
    return 0


def cmd_weave(a) -> int:
    bank = load_bank(a.bank)
    slots, sections = make_slots(a)
    bpbs = sorted({u["bpb"] for u in bank["units"]})
    bpb = max(bpbs, key=lambda b: sum(1 for u in bank["units"] if u["bpb"] == b))
    W = {"tension": a.w_tension, "cad": a.w_cad, "join": a.w_join, "orig": a.w_orig, "shift": a.w_shift, "bpb": bpb}
    print(f"  banco: {len(bank['units'])} unidades · {len(slots)} huecos · compás de {bpb:g} pulsos"
          f"{' · forma ' + a.form if a.form else ''}")
    res = weave(bank, slots, sections, beam=a.beam, max_reuse=a.max_reuse, W=W, temperature=a.temperature,
                seed=a.seed)
    print_weave(res)
    render_weave(res, a.output, a.bpm)
    rep = {"slots": [{"slot": i + 1, "bars": s["bars"], "bar0": s["bar0"] + 1, "tension": round(s["tension"], 3),
                      "cadence": s["cadence"], "unit": res["units"][res["assign"][i][0]]["id"],
                      "shift": res["assign"][i][1]} for i, s in enumerate(res["slots"])],
           "cost": res["cost"], "baseline_cost": res["baseline_cost"], "reuse_ok": res["reuse_ok"]}
    rp = str(Path(a.output).with_suffix("")) + ".weave.json"
    with open(rp, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    print(f"\n  MIDI → {a.output}\n  informe → {rp}")
    return 0


def order_matrix(units: List[dict], transpose: bool = True, common: Optional[Tuple[int, int]] = None):
    A = BankArr(units)
    key0 = common or (int(A.tonic[0]), int(A.mode[0]))
    sh = shifts_for(A, key0) if transpose else np.zeros(len(units), dtype=int)
    idx = np.arange(len(units))
    C = join_matrix(A, idx, sh, idx, sh, 1.0, 0.0)
    C = C + 0.5 * (A.mode[:, None] != A.mode[None, :])
    np.fill_diagonal(C, 1e6)
    return C, sh, A


def cmd_order(a) -> int:
    files = list(a.fragments or [])
    if a.dir:
        files += _list_midis(a.dir)
    files = list(dict.fromkeys(files))
    if len(files) < 2:
        print("[ERROR] se necesitan al menos 2 fragmentos", file=sys.stderr)
        return 1
    units = []
    for f in files:
        us = extract_units(f, (), 1, 4, whole=True)
        if not us:
            print(f"  [salta] {f}: sin notas o sin acordes analizables")
            continue
        units.append(us[0])
    names = [u["src"] for u in units]
    if len(units) < 2:
        print("[ERROR] fragmentos utilizables insuficientes", file=sys.stderr)
        return 1
    C, sh, A = order_matrix(units, not a.no_transpose)
    st = names.index(os.path.basename(a.start)) if a.start else None
    en = names.index(os.path.basename(a.end)) if a.end else None
    n = len(units)
    if n <= a.exact_max:
        path, cost = held_karp(C, st, en)
        how = f"Held-Karp exacto (n={n})"
    else:
        path, cost = heuristic_order(C, st, en)
        how = f"heurística NN + Or-opt (n={n} > {a.exact_max}; no se garantiza el óptimo)"
    nn_path, nn_cost = nearest_neighbour(C, st)
    print(f"  método: {how}")
    print(f"  coste del orden: {cost:.2f}   vecino más cercano: {nn_cost:.2f}   mejora {(nn_cost - cost) / max(nn_cost, 1e-9) * 100:+.0f}%")
    for k, i in enumerate(path):
        j = (f"  ← unión {C[path[k - 1], i]:.2f}" if k else "")
        print(f"   {k + 1:>2}. {names[i]}{j}")
    tracks = {"m": [], "b": [], "h": []}
    t0 = 0.0
    for i in path:
        un = units[i]
        for (p, st_, d, v, r) in un["notes"]:
            tracks[r].append(Note(int(np.clip(p + int(sh[i]), 21, 108)), t0 + st_, t0 + st_ + d, v, 0, 0))
        t0 += un["n_bars"] * un["bpb"]
    order_ = [r for r in ("m", "b", "h") if tracks[r]]
    write_midi(a.output, [tracks[r] for r in order_], ts=(int(round(units[0]["bpb"])), 4),
               names=[ROLE_NAME[r] for r in order_])
    print(f"  MIDI → {a.output}")
    return 0


def cmd_fill(a) -> int:
    chords = parse_chords(a.chords)
    if a.key:
        key = _tonic_mode(a.key)
    else:
        key = (chords[0][0], 1 if chords[0][1] in (1, 4) else 0)
    print(f"  {len(chords)} acordes · {sum(c[2] for c in chords):g} pulsos · tonalidad "
          f"{NOTE_S[key[0]]}{'m' if key[1] else ''} · {a.particles} partículas")
    r = smc_melody(chords, key, a.particles, a.seed, not a.no_resample)
    base = smc_melody(chords, key, a.particles, a.seed, False)
    print(f"  SMC (remuestreos {r['resampled']}): mejor {r['best']:+.2f}  media {r['mean']:+.2f}")
    print(f"  rechazo (mejor de {a.particles}, sin remuestreo): mejor {base['best']:+.2f}  media {base['mean']:+.2f}")
    seen, outs = set(), []
    for i in r["order"]:
        k = tuple(r["hist"][i].tolist())
        if k in seen:
            continue
        seen.add(k)
        outs.append(int(i))
        if len(outs) >= a.variants:
            break
    for v, i in enumerate(outs):
        notes = melody_notes(r["hist"][i], r["grid"])
        tr = [notes]
        names = ["melodía"]
        if a.with_chords:
            b, h = chord_notes(chords)
            tr += [b, h]
            names += ["bajo", "armonía"]
        out = a.output if len(outs) == 1 else str(Path(a.output).with_suffix("")) + f"_{v + 1}.mid"
        write_midi(out, tr, bpm=a.bpm, names=names)
        print(f"  variante {v + 1}: puntuación {r['score'][i]:+.2f} · {len(notes)} notas → {out}")
    return 0


def run_selftest(seed: int) -> int:
    import tempfile
    rng = random.Random(seed)
    ok = True
    tmp = tempfile.mkdtemp(prefix="uw_")
    files = []
    for i in range(14):
        notes, _, _, _ = synth_piece(rng)
        p = os.path.join(tmp, f"s{i:02d}.mid")
        write_midi(p, [notes], bpm=100)
        files.append(p)
    bank = build_bank(files, (2, 4), 1, 8, verbose=False)
    c1 = len(bank["units"]) > 50
    print(f"  [{'ok' if c1 else 'FALLO'}] banco sintético: {len(bank['units'])} unidades")
    ok &= c1

    class A_:
        plan = None
        bars = 16
        form = None
        section_bars = 8
        slot_bars = 4
        key = "C"
        key_plan = None
        shape = "arch"
        curve = None
        points = None
        cadence = "auto"
    slots, secs = make_slots(A_)
    res = weave(bank, slots, secs, beam=60, max_reuse=1, W={"bpb": 4.0}, seed=seed)
    c2 = res["cost"]["total"] <= res["baseline_cost"]["total"] + 1e-6 and res["reuse_ok"]
    print(f"  [{'ok' if c2 else 'FALLO'}] Viterbi {res['cost']['total']:.2f} ≤ mosaico independiente "
          f"{res['baseline_cost']['total']:.2f}; reuso cumplido: {res['reuse_ok']}")
    ok &= c2
    A_.form, A_.bars = "AABA", 32
    A_.section_bars = 8
    slots, secs = make_slots(A_)
    res2 = weave(bank, slots, secs, beam=60, max_reuse=2, W={"bpb": 4.0}, seed=seed)
    same = all(res2["assign"][i][0] == res2["assign"][i + 2 * 0][0] for i in range(2))
    a_units = [res2["assign"][i][0] for i in secs[0][1]]
    a2_units = [res2["assign"][i][0] for i in secs[1][1]]
    c3 = a_units == a2_units
    print(f"  [{'ok' if c3 else 'FALLO'}] forma AABA: las dos secciones A comparten unidades")
    ok &= c3
    out = os.path.join(tmp, "w.mid")
    render_weave(res, out, 100)
    chk = read_midi(out)
    c4 = len(chk.notes) > 20
    print(f"  [{'ok' if c4 else 'FALLO'}] MIDI ensamblado legible ({len(chk.notes)} notas)")
    ok &= c4
    r2 = np.random.default_rng(seed)
    Cm = r2.random((7, 7)) * 5
    np.fill_diagonal(Cm, 1e6)
    hk, hc = held_karp(Cm)
    bf = min(itertools.permutations(range(7)), key=lambda p: path_cost(Cm, p))
    c5 = abs(hc - path_cost(Cm, bf)) < 1e-9
    print(f"  [{'ok' if c5 else 'FALLO'}] Held-Karp = fuerza bruta (n=7): {hc:.3f} vs {path_cost(Cm, bf):.3f}")
    ok &= c5
    hk2, hc2 = held_karp(Cm, start=2, end=5)
    c6 = hk2[0] == 2 and hk2[-1] == 5
    print(f"  [{'ok' if c6 else 'FALLO'}] extremos fijos respetados")
    ok &= c6
    ch = parse_chords("Am:4 F:4 C:4 G:4 Am:4 F:4 E7:4 Am:4")
    s1 = smc_melody(ch, (9, 1), 300, seed, True)
    s0 = smc_melody(ch, (9, 1), 300, seed, False)
    c7 = s1["best"] >= s0["best"]
    print(f"  [{'ok' if c7 else 'FALLO'}] SMC {s1['best']:+.2f} ≥ rechazo {s0['best']:+.2f} (misma N, {s1['resampled']} remuestreos)")
    ok &= c7
    print(f"  resultado: {'APROBADO' if ok else 'REVISAR'}")
    return 0 if ok else 2


def build_parser():
    ap = argparse.ArgumentParser(prog="unit_weaver.py",
                                 description="Compositor por selección de unidades (Viterbi) con orden Held-Karp y relleno SMC.")
    ap.add_argument("--no-color", action="store_true")
    sp = ap.add_subparsers(dest="cmd")
    p = sp.add_parser("bank")
    p.add_argument("dir")
    p.add_argument("--output", default="unit_bank.bank.json.gz")
    p.add_argument("--lengths", default="2,4")
    p.add_argument("--hop", type=int, default=1)
    p.add_argument("--min-notes", type=int, default=8)
    p.add_argument("--max-files", type=int, default=300)
    p.add_argument("--meter", metavar="N/D")
    p.set_defaults(fn=cmd_bank)
    p = sp.add_parser("info")
    p.add_argument("bank")
    p.set_defaults(fn=cmd_info)
    p = sp.add_parser("weave")
    p.add_argument("--bank", required=True)
    p.add_argument("--bars", type=int, default=16)
    p.add_argument("--form")
    p.add_argument("--section-bars", type=int, default=8)
    p.add_argument("--slot-bars", type=int, default=4)
    p.add_argument("--key", default="C")
    p.add_argument("--key-plan")
    p.add_argument("--shape", default="arch", choices=["arch", "rise", "fall", "wave", "plateau", "valley"])
    p.add_argument("--curve")
    p.add_argument("--points")
    p.add_argument("--cadence", default="auto", choices=["auto", "none"])
    p.add_argument("--plan")
    p.add_argument("--max-reuse", type=int, default=1)
    p.add_argument("--beam", type=int, default=60)
    p.add_argument("--bpm", type=float, default=100.0)
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--w-tension", type=float, default=1.0)
    p.add_argument("--w-cad", type=float, default=1.0)
    p.add_argument("--w-join", type=float, default=1.0)
    p.add_argument("--w-orig", type=float, default=1.0)
    p.add_argument("--w-shift", type=float, default=0.08)
    p.add_argument("--output", default="weave.mid")
    p.set_defaults(fn=cmd_weave)
    p = sp.add_parser("order")
    p.add_argument("fragments", nargs="*")
    p.add_argument("--dir")
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--no-transpose", action="store_true")
    p.add_argument("--exact-max", type=int, default=16)
    p.add_argument("--output", default="order.mid")
    p.set_defaults(fn=cmd_order)
    p = sp.add_parser("fill")
    p.add_argument("--chords", required=True)
    p.add_argument("--key")
    p.add_argument("--particles", type=int, default=400)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--variants", type=int, default=1)
    p.add_argument("--no-resample", action="store_true")
    p.add_argument("--with-chords", action="store_true")
    p.add_argument("--bpm", type=float, default=100.0)
    p.add_argument("--output", default="fill.mid")
    p.set_defaults(fn=cmd_fill)
    p = sp.add_parser("selftest")
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(fn=lambda a: run_selftest(a.seed))
    for sub in sp.choices.values():
        sub.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS)
    return ap


def main(argv=None) -> int:
    global _USE_COLOR
    ap = build_parser()
    a = ap.parse_args(argv)
    if getattr(a, "no_color", False):
        _USE_COLOR = False
    if not getattr(a, "fn", None):
        ap.print_help()
        return 1
    print(f"\n{'═' * 78}\n  {_c('B')}UNIT WEAVER v{VERSION}  ·  {a.cmd}{_c('R')}\n{'═' * 78}")
    try:
        return a.fn(a)
    except (ValueError, OSError, KeyError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
