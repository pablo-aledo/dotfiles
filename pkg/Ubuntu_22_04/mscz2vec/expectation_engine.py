#!/usr/bin/env python3
"""
expectation_engine.py — Expectation Engine: manipulación de expectativas
armónicas para intensificar emoción
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Según Meyer/Huron, la emoción musical nace de generar expectativas y
retrasarlas, negarlas o cumplirlas en el momento justo. Esta herramienta
localiza los puntos de resolución previstos (cadencias V→I) e inyecta
dispositivos emotivos, reservando la resolución plena para el final.
Complementa a reharmonizer y voice_leader, que optimizan corrección,
no sorpresa.

DISPOSITIVOS:
  cadencia_rota — V→I se convierte en V→vi (la dominante del acorde de
                  llegada sube a la submediante; el bajo tónica baja a
                  la sexta) — la resolución esperada se niega
  suspension    — la nota melódica previa se prolonga sobre el cambio
                  de acorde y la resolución llega tarde (retardo 4–3)
  appoggiatura  — nota extraña acentuada sobre la meta melódica, que
                  resuelve descendiendo (anhelo)
  evasion       — el bajo de la resolución se mueve a la tercera
                  (I en primera inversión): llegada debilitada

FLUJO:
[1] ANÁLISIS   — tonalidad (Krumhansl) + acorde por compás (plantillas)
[2] CADENCIAS  — detección de movimientos V→I
[3] SELECCIÓN  — qué cadencias tratar (densidad + semilla); la última
                 se preserva intacta (o reforzada) con --climax-resolve
[4] INYECCIÓN  — aplicación de dispositivos sobre las notas
[5] ESCRITURA  — MIDI transformado + informe de cadencias

COMO MÓDULO:
  from expectation_engine import process_midi, find_cadences

DEPENDENCIAS: numpy · playability_auditor.py (mismo directorio, E/S MIDI)
              · info_dynamics.py + score_layers.py (solo para --surprise-guided)

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  midi               MIDI de entrada
  --output FILE      MIDI de salida (default: <obra>_expect.mid)
  --devices D...     Dispositivos a usar (default: todos)
  --density F        Fracción de cadencias tratadas 0–1 (default: 0.7)
  --climax-resolve   Negar todas menos la última, que se refuerza
  --seed N           Semilla aleatoria (default: 42)
  --surprise-guided  (v1.1) elige cadencia y dispositivo midiendo la sorpresa con info_dynamics
  --target-shape S / --target-points P / --target-file F   curva objetivo del modo guiado
  --lambda X         penalización por intervención (default 0.05)
  --report           SOLO informe de cadencias: no escribe MIDI (si se da también
                     --output se ignora y se avisa por stderr)
  --no-color         Desactivar colores ANSI

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[*]
midi             file  io=in ext=mid required
--output         file  io=out
--devices        list  of=enum values=cadencia_rota|suspension|appoggiatura|evasion
--density        float default=0.7 max=1.0 typical=0..1
--climax-resolve bool  default=false
--seed           int   default=42
--surprise-guided bool default=false  # elige por sorpresa medida (requiere info_dynamics.py)
--target-shape   str   default=arch
--target-points  str
--target-file    file  io=in ext=json
--lambda         float default=0.05 min=0 max=1
--report         bool  default=false  # SOLO informe de cadencias: no escribe MIDI (ignora --output)
--no-color       bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python expectation_engine.py obra.mid
  python expectation_engine.py obra.mid --devices cadencia_rota suspension
  python expectation_engine.py obra.mid --density 0.5 --seed 7
  python expectation_engine.py obra.mid --climax-resolve
  python expectation_engine.py obra.mid --report
"""

import sys
import os
import copy
import argparse
import random
import tempfile
from pathlib import Path
from dataclasses import dataclass
from typing import List, Optional

import numpy as np

try:
    from playability_auditor import (read_midi, write_midi, MidiEvent,
                                     extract_notes, pitch_name)
except ImportError:
    print("ERROR: requiere playability_auditor.py en el mismo directorio (E/S MIDI)")
    sys.exit(1)

VERSION = "1.0"
_COLORS = {"R": "\033[0m", "B": "\033[1m", "G": "\033[90m",
           "GRN": "\033[92m", "YEL": "\033[93m"}
_USE_COLOR = sys.stdout.isatty()


def _c(k):
    return _COLORS.get(k, "") if _USE_COLOR else ""


ALL_DEVICES = ["cadencia_rota", "suspension", "appoggiatura", "evasion"]
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

_KK_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09,
                      2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_KK_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53,
                      2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


# ══════════════════════════════════════════════════════════════════════════════
#  ANÁLISIS: TONALIDAD, ACORDES, CADENCIAS
# ══════════════════════════════════════════════════════════════════════════════

def detect_key(all_notes) -> tuple:
    """(pc_tonica, 'major'|'minor') por correlación de Krumhansl."""
    hist = np.zeros(12)
    for n in all_notes:
        hist[n.pitch % 12] += n.end - n.start
    if hist.sum() == 0:
        return 0, "major"
    best = (0, "major", -2.0)
    for k in range(12):
        for mode, prof in (("major", _KK_MAJOR), ("minor", _KK_MINOR)):
            r = float(np.corrcoef(np.roll(prof, k), hist)[0, 1])
            if r > best[2]:
                best = (k, mode, r)
    return best[0], best[1]


def bar_chord(notes, bar, bar_ticks) -> Optional[tuple]:
    """Acorde dominante del compás: (pc_raiz, 'maj'|'min') o None."""
    t0, t1 = bar * bar_ticks, (bar + 1) * bar_ticks
    hist = np.zeros(12)
    for n in notes:
        ov = min(n.end, t1) - max(n.start, t0)
        if ov > 0:
            hist[n.pitch % 12] += ov
    if hist.sum() == 0:
        return None
    hist /= hist.sum()
    best = (None, -1.0)
    for root in range(12):
        for qual, third in (("maj", 4), ("min", 3)):
            score = hist[root] * 1.2 + hist[(root + third) % 12] + hist[(root + 7) % 12]
            if score > best[1]:
                best = ((root, qual), score)
    return best[0]


@dataclass
class Cadence:
    bar_v: int            # compás de la dominante
    bar_i: int            # compás de resolución
    device: Optional[str] = None


def find_cadences(all_notes, bar_ticks, n_bars, key_pc) -> List[Cadence]:
    dom_pc, ton_pc = (key_pc + 7) % 12, key_pc
    chords = [bar_chord(all_notes, b, bar_ticks) for b in range(n_bars)]
    out = []
    for b in range(n_bars - 1):
        c0, c1 = chords[b], chords[b + 1]
        if c0 and c1 and c0[0] == dom_pc and c1[0] == ton_pc:
            out.append(Cadence(bar_v=b + 1, bar_i=b + 2))     # 1-based
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  DISPOSITIVOS
# ══════════════════════════════════════════════════════════════════════════════

def _notes_in_bar(notes, bar0, bar_ticks):
    t0, t1 = bar0 * bar_ticks, (bar0 + 1) * bar_ticks
    return [n for n in notes if t0 <= n.start < t1]


def apply_cadencia_rota(tracks_notes, cad, bar_ticks, key_pc, bass_idx, mode="major"):
    """V→I pasa a V→vi: la dominante de la llegada sube +2; el bajo tónica −3."""
    changed = 0
    dom_pc, ton_pc = (key_pc + 7) % 12, key_pc
    for idx, notes in tracks_notes.items():
        for n in _notes_in_bar(notes, cad.bar_i - 1, bar_ticks):
            if idx == bass_idx and n.pitch % 12 == ton_pc:
                n.pitch -= 4 if mode == "minor" else 3         # tónica → submediante
                changed += 1
            elif n.pitch % 12 == dom_pc:
                n.pitch += 1 if mode == "minor" else 2         # 5ª → 6ª grado
                changed += 1
    return changed


def apply_suspension(tracks_notes, cad, bar_ticks, key_pc, mel_idx, tpb):
    """La melodía previa se prolonga sobre el downbeat; la meta llega tarde."""
    notes = tracks_notes[mel_idx]
    t_db = (cad.bar_i - 1) * bar_ticks
    target = next((n for n in sorted(notes, key=lambda x: x.start)
                   if n.start >= t_db), None)
    prev = max((n for n in notes if n.start < t_db), default=None,
               key=lambda n: n.start)
    if not target or not prev:
        return 0
    delay = tpb // 2
    prev.end = t_db + delay                                    # retardo
    target.start = min(target.start + delay, target.end - 1)   # resolución tardía
    target.vel = max(1, target.vel - 6)                        # resolución suave
    return 2


def apply_appoggiatura(tracks_notes, cad, bar_ticks, key_pc, mel_idx, tpb):
    """Nota extraña acentuada un tono sobre la meta, resolviendo en ella."""
    from playability_auditor import Note
    notes = tracks_notes[mel_idx]
    t_db = (cad.bar_i - 1) * bar_ticks
    target = next((n for n in sorted(notes, key=lambda x: x.start)
                   if n.start >= t_db), None)
    if not target:
        return 0
    dur = max(tpb // 2, (target.end - target.start) // 2)
    app = Note(pitch=target.pitch + 2, vel=min(127, target.vel + 10),
               start=target.start, end=target.start + dur, channel=target.channel)
    target.start = app.end                                     # la meta se retrasa
    if target.end <= target.start:
        target.end = target.start + tpb // 2
    target.vel = max(1, target.vel - 4)
    notes.append(app)
    notes.sort(key=lambda n: (n.start, n.pitch))
    return 1


def apply_evasion(tracks_notes, cad, bar_ticks, key_pc, bass_idx, mode="major"):
    """I en primera inversión: el bajo tónica se mueve a la tercera."""
    changed = 0
    for n in _notes_in_bar(tracks_notes[bass_idx], cad.bar_i - 1, bar_ticks):
        if n.pitch % 12 == key_pc:
            n.pitch += 3 if mode == "minor" else 4
            changed += 1
    return changed


# ══════════════════════════════════════════════════════════════════════════════
#  MOTOR PRINCIPAL
# ══════════════════════════════════════════════════════════════════════════════

def _rebuild(trk, notes):
    others = [e for e in trk.events
              if e.kind not in ("note_on", "note_off") or e.channel == 9]
    evs = list(others)
    for n in notes:
        evs.append(MidiEvent(abs=n.start, kind="note_on", channel=n.channel,
                             pitch=n.pitch, vel=n.vel))
        evs.append(MidiEvent(abs=n.end, kind="note_off", channel=n.channel,
                             pitch=n.pitch, vel=0))
    trk.events = sorted(evs, key=lambda e: (e.abs, 0 if e.kind == "note_off" else 1))


# ══════════════════════════════════════════════════════════════════════════════
#  MODO GUIADO POR SORPRESA (v1.1) — la expectativa se MIDE, no se sortea
# ══════════════════════════════════════════════════════════════════════════════
# Hasta v1.0 las cadencias tratadas se sorteaban (--density) y los dispositivos
# se repartían por turno. Aquí cada decisión se evalúa con info_dynamics (modelo
# de información tipo IDyOM): para cada cadencia se simula cada dispositivo, se
# mide la curva de nivel de información por compás y se aplica el que más acerca
# esa curva a la curva objetivo (U invertida: ni plano ni caótico), con una
# penalización por intervención para no tocar lo que ya funciona. Si ningún
# dispositivo mejora el objetivo, la cadencia se deja intacta.

def _load_info_dynamics():
    try:
        import info_dynamics as _id
        return _id
    except ImportError:
        raise RuntimeError("--surprise-guided requiere info_dynamics.py (y score_layers.py) "
                           "en el mismo directorio")


def _apply_device(dev, tracks_notes, cad, bar_ticks, key_pc, mel_idx, bass_idx, tpb, mode="major"):
    if dev == "cadencia_rota":
        return apply_cadencia_rota(tracks_notes, cad, bar_ticks, key_pc, bass_idx, mode)
    if dev == "suspension":
        return apply_suspension(tracks_notes, cad, bar_ticks, key_pc, mel_idx, tpb)
    if dev == "appoggiatura":
        return apply_appoggiatura(tracks_notes, cad, bar_ticks, key_pc, mel_idx, tpb)
    if dev == "evasion":
        return apply_evasion(tracks_notes, cad, bar_ticks, key_pc, bass_idx, mode)
    return 0


def _info_level(mid, tracks_notes, id_mod, tmpdir):
    """Curva de nivel de información (0-1 por compás) de la obra con esas notas."""
    m = copy.deepcopy(mid)
    for idx, trk in enumerate(m.tracks):
        if idx in tracks_notes:
            _rebuild(trk, tracks_notes[idx])
    tmp = os.path.join(tmpdir, "probe.mid")
    write_midi(m, tmp)
    r = id_mod.analyze_info(tmp, patterns=False)
    return np.asarray(r["level"], dtype=float)


def _resample(v, n):
    v = np.asarray(v, dtype=float)
    if len(v) == n:
        return v
    return np.interp(np.linspace(0, 1, n), np.linspace(0, 1, len(v)), v)


def _surprise_cost(level, target, changed, n_notes, lam):
    t = _resample(target, len(level))
    return float(np.mean((level - t) ** 2) + lam * changed / max(1, n_notes))


def choose_by_surprise(mid, tracks_notes, cadences, devices, target, key_pc,
                       mel_idx, bass_idx, bar_ticks, tpb, lam=0.05, min_gain=1e-4, mode="major"):
    """Greedy cadencia a cadencia. Devuelve (tracks_notes final, decisiones, J0, J1)."""
    id_mod = _load_info_dynamics()
    n_notes = sum(len(v) for v in tracks_notes.values())
    decisions, changed_total = [], 0
    with tempfile.TemporaryDirectory() as tmpdir:
        cur = copy.deepcopy(tracks_notes)
        lvl = _info_level(mid, cur, id_mod, tmpdir)
        j0 = j_cur = _surprise_cost(lvl, target, 0, n_notes, lam)
        for cad in cadences:
            best = (j_cur, None, None, 0)
            for dev in devices:
                trial = copy.deepcopy(cur)
                ch = _apply_device(dev, trial, cad, bar_ticks, key_pc, mel_idx, bass_idx, tpb, mode)
                if ch == 0:
                    continue
                lv = _info_level(mid, trial, id_mod, tmpdir)
                j = _surprise_cost(lv, target, changed_total + ch, n_notes, lam)
                if j < best[0] - min_gain:
                    best = (j, dev, trial, ch)
            j_new, dev, trial, ch = best
            if dev is None:
                cad.device = None
                decisions.append((cad.bar_v, None, 0.0))
            else:
                decisions.append((cad.bar_v, dev, j_cur - j_new))
                cad.device = dev
                cur, j_cur = trial, j_new
                changed_total += ch
        final_lvl = _info_level(mid, cur, id_mod, tmpdir)
    return cur, decisions, j0, j_cur, changed_total, final_lvl


def process_midi(path: str, out_path: Optional[str] = None,
                 devices: Optional[List[str]] = None, density: float = 0.7,
                 climax_resolve: bool = False, seed: int = 42,
                 report_only: bool = False, surprise_target=None,
                 surprise_lambda: float = 0.05) -> dict:
    """API pública. Devuelve {'key','cadences':[Cadence], 'changed': int}.

    surprise_target: None (modo v1.0: sorteo por --density) o una curva objetivo de
    nivel de información por compás (array 0-1); activa la elección medida."""
    rng = random.Random(seed)
    devices = devices or ALL_DEVICES
    mid = read_midi(path)
    tpb = mid.tpb
    num, den = mid.timesig_map[0][1], mid.timesig_map[0][2]
    bar_ticks = tpb * 4 * num // den

    tracks_notes = {i: [n for n in extract_notes(t) if n.channel != 9]
                    for i, t in enumerate(mid.tracks)}
    tracks_notes = {i: ns for i, ns in tracks_notes.items() if ns}
    if not tracks_notes:
        raise ValueError("el MIDI no contiene notas")
    all_notes = [n for ns in tracks_notes.values() for n in ns]
    n_bars = max(n.end for n in all_notes) // bar_ticks + 1

    key_pc, mode = detect_key(all_notes)
    mel_idx = max(tracks_notes, key=lambda i: sum(n.pitch for n in tracks_notes[i])
                  / len(tracks_notes[i]))
    bass_idx = min(tracks_notes, key=lambda i: sum(n.pitch for n in tracks_notes[i])
                   / len(tracks_notes[i]))

    cadences = find_cadences(all_notes, bar_ticks, n_bars, key_pc)
    changed = 0
    warning = None
    surprise_info = None
    if not report_only and cadences:
        treatable = cadences[:-1] if climax_resolve and len(cadences) > 1 else cadences
        if surprise_target is not None:
            tracks_notes, decisions, j0, j1, changed, lvl = choose_by_surprise(
                mid, tracks_notes, treatable, devices, surprise_target, key_pc,
                mel_idx, bass_idx, bar_ticks, tpb, lam=surprise_lambda, mode=mode)
            surprise_info = {"cost_before": j0, "cost_after": j1, "decisions": decisions,
                             "level_after": [round(float(x), 3) for x in lvl]}
        else:
            k = max(1, round(len(treatable) * density)) if treatable else 0
            chosen = rng.sample(treatable, min(k, len(treatable)))
            chosen.sort(key=lambda c: c.bar_v)
            for j, cad in enumerate(chosen):
                dev = devices[j % len(devices)]
                cad.device = dev
                changed += _apply_device(dev, tracks_notes, cad, bar_ticks,
                                         key_pc, mel_idx, bass_idx, tpb, mode)
        if climax_resolve and len(cadences) > 1:
            last = cadences[-1]
            last.device = "resolucion_plena"
            for ns in tracks_notes.values():                    # refuerzo final
                for n in _notes_in_bar(ns, last.bar_i - 1, bar_ticks):
                    n.vel = min(127, n.vel + 10)
                    changed += 1
        for idx, trk in enumerate(mid.tracks):
            if idx in tracks_notes:
                _rebuild(trk, tracks_notes[idx])
        out = out_path or str(Path(path).with_name(Path(path).stem + "_expect.mid"))
        write_midi(mid, out)
    else:
        out = None
        if out_path and not report_only:
            # Se pidió --output pero no hay cadencias V→I que tratar: se escribe
            # igualmente el MIDI sin cambios (para no romper pipelines) y se avisa.
            write_midi(mid, out_path)
            out = out_path
            warning = ("no se detectaron cadencias V→I: no se aplicó ningún "
                       "dispositivo; el MIDI de salida es una copia sin cambios")

    return {"key": f"{NOTE_NAMES[key_pc]} {mode}", "key_pc": key_pc,
            "melody_track": mel_idx, "bass_track": bass_idx,
            "cadences": cadences, "changed": changed, "output": out,
            "warning": warning, "surprise": surprise_info}


# ══════════════════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════════════════

def main():
    global _USE_COLOR
    ap = argparse.ArgumentParser(prog="expectation_engine.py",
                                 description="Manipulación de expectativas armónicas.")
    ap.add_argument("midi")
    ap.add_argument("--output")
    ap.add_argument("--devices", nargs="+", choices=ALL_DEVICES, default=ALL_DEVICES)
    ap.add_argument("--density", type=float, default=0.7)
    ap.add_argument("--climax-resolve", action="store_true")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--surprise-guided", action="store_true",
                    help="elegir dispositivo y cadencia midiendo el nivel de información "
                         "(info_dynamics) en vez de sortear (ignora --density)")
    ap.add_argument("--target-shape", default="arch",
                    help="forma de la curva objetivo de sorpresa: arch|rise|fall|flat|... (default arch)")
    ap.add_argument("--target-points", help='puntos "compás:valor,…" (0-1) en vez de --target-shape')
    ap.add_argument("--target-file", help="curva objetivo en JSON (lista por compás)")
    ap.add_argument("--lambda", dest="lam", type=float, default=0.05,
                    help="penalización por intervención en el modo guiado (default 0.05)")
    ap.add_argument("--report", action="store_true",
                    help="SOLO informe de cadencias: no escribe MIDI "
                         "(ignora --output)")
    ap.add_argument("--no-color", action="store_true")
    args = ap.parse_args()
    if args.no_color:
        _USE_COLOR = False

    if args.report and args.output:
        print("[AVISO] --report es solo informe: se ignora --output y no se escribe MIDI "
              "(quita --report para generar el fichero)", file=sys.stderr)
    B, R, G, Y = _c("B"), _c("R"), _c("GRN"), _c("YEL")
    print(f"\n{'═' * 78}")
    print(f"  {B}EXPECTATION ENGINE v{VERSION}  ·  {args.midi}{R}")
    print(f"{'═' * 78}")
    try:
        tgt = None
        if args.surprise_guided and not args.report:
            idm = _load_info_dynamics()
            if args.target_file:
                import json as _json
                tgt = _json.load(open(args.target_file))
                tgt = tgt["level"] if isinstance(tgt, dict) else tgt
            else:
                nb = 32
                tgt = idm.make_target(nb, args.target_shape, args.target_points)
        res = process_midi(args.midi, args.output, devices=args.devices,
                           density=max(0.0, min(1.0, args.density)),
                           climax_resolve=args.climax_resolve,
                           seed=args.seed, report_only=args.report,
                           surprise_target=tgt, surprise_lambda=args.lam)
    except Exception as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1

    print(f"  Tonalidad: {res['key']}   melodía: pista {res['melody_track']}   "
          f"bajo: pista {res['bass_track']}")
    print(f"  Cadencias V→I detectadas: {len(res['cadences'])}")
    for cad in res["cadences"]:
        dev = cad.device or "—"
        mark = Y + "⚑" if cad.device and cad.device != "resolucion_plena" \
            else G + "✔"
        print(f"    {mark} c.{cad.bar_v}→c.{cad.bar_i}: {dev}{R}")
    if res.get("surprise"):
        sp = res["surprise"]
        print(f"  {B}Modo guiado por sorpresa{R}: coste objetivo {sp['cost_before']:.4f} → {sp['cost_after']:.4f}")
        for bar, dev, gain in sp["decisions"]:
            print(f"    c.{bar}: {dev or 'sin tocar'}" + (f"  (ganancia {gain:.4f})" if dev else ""))
    if res.get("warning"):
        print(f"  {Y}⚠ {res['warning']}{R}")
    if res["output"]:
        print(f"  Notas modificadas/añadidas: {res['changed']}")
        print(f"  {G}MIDI transformado: {res['output']}{R}")
    else:
        print(f"  {_c('G')}(solo informe){R}")
    print(f"{'═' * 78}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
