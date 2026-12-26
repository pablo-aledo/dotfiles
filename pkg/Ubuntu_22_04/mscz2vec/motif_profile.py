#!/usr/bin/env python3
"""
motif_profile.py — Motif Profile: motivos, pasajes únicos y citas de un MIDI
mediante el «matrix profile»
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
El matrix profile (Keogh, Mueen y col.) responde, para CADA ventana de una
serie temporal: ¿a qué distancia está la ventana más parecida del resto? Los
valores bajos son material que vuelve (motivos); los altos, pasajes sin igual
(«discords»). No hay que decir qué se busca ni entrenar nada.

TÉCNICA:
  [1] La música se muestrea en una rejilla (--steps por pulso). Rasgos:
        melody / bass   altura de la línea superior/inferior, ataques y
                        silencios
        chroma          las 12 clases de altura de todo lo que suena
  [2] Ventanas de --window pulsos que empiezan cada --hop pulsos.
  [3] Distancia = RMS de la diferencia. Con transporte libre (defecto) se
      resta la altura media de cada ventana (melody/bass) o se prueban las
      12 rotaciones (chroma).
  [4] Las ventanas que se solapan no cuentan como vecinas. Se ignoran las
      casi vacías (menos de 3 ataques en melody, 2 en bass/chroma).

HONESTIDAD (leer antes de confiar):
  · Compara tiempo con tiempo: no reconoce aumentaciones, disminuciones ni
    variaciones que desplacen las notas. Para transposición diatónica
    (misma figura sobre otros grados) sube --max-dist.
  · No usa la z-normalización clásica: en música la amplitud del intervalo
    importa (una tercera no es una octava).
  · Un «discord» es distinto, no necesariamente bueno ni malo.
  · El cálculo es exacto y cuadrático: miles de ventanas van bien.

COMO MÓDULO:
  from motif_profile import load_series, matrix_profile, find_motifs
  S = load_series("obra.mid")
  dist, nn = matrix_profile(S, window=4, hop=1)
  motivos = find_motifs(S, window=4)

DEPENDENCIAS: mido · numpy

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  profile    MIDI → distancia al vecino más próximo, compás a compás
  motifs     MIDI → motivos recurrentes (+ exporta cada uno a MIDI)
  discords   MIDI → los pasajes más singulares
  compare    MIDI A y B → qué pasajes de B aparecen en A
  selftest   comprobaciones sintéticas

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  profile   midi [comunes] [--output F]
  motifs    midi [comunes] [--top N] [--max-dist D] [--export-dir D]
            [--output F]
  discords  midi [comunes] [--top N] [--export-dir D] [--output F]
  compare   a b [comunes] [--max-dist D] [--output F]
  selftest
  (global)  --no-color

  comunes:
  --feature       melody (defecto) | bass | chroma
  --window B      Longitud de la ventana en pulsos (defecto 4)
  --hop B         Cada cuántos pulsos empieza una ventana (defecto 1)
  --steps N       Muestras por pulso (defecto 4 = semicorcheas; 6 o 12 para
                  tresillos)
  --no-transpose  Exige las mismas alturas (no admite transporte)
  --max-dist D    Distancia máxima para considerar dos pasajes «iguales»

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[profile]
midi            file  io=in ext=mid required
--feature       enum  values=melody|bass|chroma default=melody
--window        float default=4 min=1
--hop           float default=1 min=0.25
--steps         int   default=4 min=1
--no-transpose  bool  default=false
--output        file  io=out ext=json
[motifs]
midi            file  io=in ext=mid required
--feature       enum  values=melody|bass|chroma default=melody
--window        float default=4 min=1
--hop           float default=1 min=0.25
--steps         int   default=4 min=1
--no-transpose  bool  default=false
--top           int   default=5 min=1
--max-dist      float default=0.15 min=0
--export-dir    dir   io=out
--output        file  io=out ext=json
[discords]
midi            file  io=in ext=mid required
--feature       enum  values=melody|bass|chroma default=melody
--window        float default=4 min=1
--hop           float default=1 min=0.25
--steps         int   default=4 min=1
--no-transpose  bool  default=false
--top           int   default=3 min=1
--export-dir    dir   io=out
--output        file  io=out ext=json
[compare]
a               file  io=in ext=mid required
b               file  io=in ext=mid required
--feature       enum  values=melody|bass|chroma default=melody
--window        float default=4 min=1
--hop           float default=1 min=0.25
--steps         int   default=4 min=1
--no-transpose  bool  default=false
--max-dist      float default=0.15 min=0
--output        file  io=out ext=json
[selftest]
[*]
--no-color      bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python motif_profile.py profile obra.mid
  python motif_profile.py motifs obra.mid --window 8 --export-dir motivos/
  python motif_profile.py motifs obra.mid --feature chroma --max-dist 0.1
  python motif_profile.py discords obra.mid --top 5
  python motif_profile.py compare referencia.mid mi_obra.mid --window 8
  python motif_profile.py selftest
"""

import argparse
import json
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

try:
    import mido
    import numpy as np
except ImportError:
    print("ERROR: pip install mido numpy")
    sys.exit(1)

VERSION = "1.0"
_C = {"R": "\033[0m", "B": "\033[1m"}
_USE_COLOR = sys.stdout.isatty()


def _c(k):
    return _C[k] if _USE_COLOR else ""


# ─────────────────────────────── E/S y series ───────────────────────────────

def load_series(path, feature="melody", steps=4):
    """Muestrea el MIDI: matriz (pasos × canales) + notas y compases."""
    if steps < 1:
        raise ValueError("--steps ≥ 1")
    mid = mido.MidiFile(str(path))
    tpb = mid.ticks_per_beat
    notes, sigs, tempo = [], {0.0: (4, 4)}, 500000
    for track in mid.tracks:
        t, opened = 0, defaultdict(list)
        for msg in track:
            t += msg.time
            if msg.type == "time_signature":
                sigs[t / tpb] = (msg.numerator, msg.denominator)
            elif msg.type == "set_tempo" and t == 0:
                tempo = msg.tempo
            elif msg.type == "note_on" and msg.velocity > 0:
                opened[(msg.channel, msg.note)].append((t, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                stack = opened.get((msg.channel, msg.note))
                if stack:
                    s, v = stack.pop(0)
                    if msg.channel != 9 and t > s:
                        notes.append((s / tpb, t / tpb, msg.note, v))
    if not notes:
        raise ValueError(f"{path}: no contiene notas afinadas")
    notes.sort()
    n = int(np.ceil(max(x[1] for x in notes) * steps - 1e-6))
    active = [[] for _ in range(n)]
    onset = [set() for _ in range(n)]
    for k, (s, e, p, _) in enumerate(notes):
        a = min(n - 1, int(round(s * steps)))
        b = min(n, max(a + 1, int(round(e * steps))))
        onset[a].add(k)
        for i in range(a, b):
            active[i].append(k)
    line = []
    if feature == "chroma":
        X = np.zeros((n, 12))
        for i, ks in enumerate(active):
            for k in ks:
                X[i, notes[k][2] % 12] = 1
            norm = np.linalg.norm(X[i])
            if norm:
                X[i] /= norm
        sounding = np.array([bool(ks) for ks in active])
        attacks = np.array([bool(o) for o in onset])
        line = notes
    else:
        pick = max if feature == "melody" else min
        X = np.zeros((n, 3))
        sounding, attacks = np.zeros(n, bool), np.zeros(n, bool)
        held, chosen = None, set()
        for i, ks in enumerate(active):
            if ks:
                k = pick(ks, key=lambda j: notes[j][2])
                held, sounding[i] = notes[k][2], True
                attacks[i] = k in onset[i]
                chosen.add(k)
            X[i] = (held if held is not None else 0, attacks[i], not sounding[i])
        first = next(i for i in range(n) if sounding[i])
        X[:first, 0] = X[first, 0]
        X *= (1 / 12, 0.5, 0.5)
        line = [notes[k] for k in sorted(chosen)]
    return {"path": str(path), "X": X, "feature": feature, "steps": steps,
            "sounding": sounding, "attacks": attacks, "notes": line,
            "sigs": sorted(sigs.items()), "tempo": tempo}


def bar_of(S, beat):
    """(compás desde 1, pulso dentro del compás desde 1)."""
    bar, t = 1, 0.0
    while True:
        num, den = [s for q, s in S["sigs"] if q <= t + 1e-6][-1]
        length = num * 4 / den
        if beat < t + length - 1e-6:
            return bar, 1 + (beat - t) * den / 4
        t, bar = t + length, bar + 1


def _where(S, start, window):
    b, p = bar_of(S, start / S["steps"])
    e, _ = bar_of(S, (start + window) / S["steps"] - 1e-3)
    pulse = f" p{p:g}" if abs(p - 1) > 1e-6 else ""
    return f"c.{b}{pulse}" + (f"–{e}" if e != b else "")


# ─────────────────────────────── Matrix profile ─────────────────────────────

def _sizes(S, window, hop):
    w, h = int(round(window * S["steps"])), int(round(hop * S["steps"]))
    if w < 2 or h < 1:
        raise ValueError("--window u --hop demasiado pequeños para --steps")
    return w, h


def _starts(S, w, h):
    """Inicios de ventana con contenido: bastantes ataques y poco silencio."""
    attacks = 3 if S["feature"] == "melody" else 2
    return np.array([i for i in range(0, len(S["X"]) - w + 1, h)
                     if S["attacks"][i:i + w].sum() >= attacks
                     and S["sounding"][i:i + w].mean() >= 0.5], dtype=int)


def _windows(S, starts, w, transpose, rotation=0):
    out = []
    for i in starts:
        block = S["X"][i:i + w]
        if S["feature"] == "chroma":
            block = np.roll(block, rotation, axis=1)
        elif transpose:
            block = block.copy()
            block[:, 0] -= block[:, 0].mean()
        out.append(block.ravel())
    return np.array(out)


def distances(A, sa, B, sb, w, transpose=True):
    """Matriz de distancias RMS entre las ventanas de A (filas) y B (columnas)."""
    U = _windows(A, sa, w, transpose)
    best = None
    for rot in range(12 if A["feature"] == "chroma" and transpose else 1):
        V = _windows(B, sb, w, transpose, rot)
        d = (U ** 2).sum(1)[:, None] + (V ** 2).sum(1)[None, :] - 2 * U @ V.T
        best = d if best is None else np.minimum(best, d)
    return np.sqrt(np.maximum(best, 0) / w)


def self_distances(S, window, hop, transpose=True):
    w, h = _sizes(S, window, hop)
    starts = _starts(S, w, h)
    if len(starts) < 2:
        raise ValueError("material insuficiente: baja --window o revisa --feature")
    D = distances(S, starts, S, starts, w, transpose)
    D[np.abs(starts[:, None] - starts[None, :]) < w] = np.inf    # solapes
    return D, starts, w


def matrix_profile(S, window=4, hop=1, transpose=True):
    """(distancia al vecino, inicio del vecino) por ventana; y sus inicios en .starts"""
    D, starts, _ = self_distances(S, window, hop, transpose)
    j = D.argmin(axis=1)
    dist = D[np.arange(len(starts)), j]
    S["starts"] = starts
    return dist, np.where(np.isfinite(dist), starts[j], -1)


def find_motifs(S, window=4, hop=1, top=5, max_dist=0.15, transpose=True):
    D, starts, w = self_distances(S, window, hop, transpose)
    free = np.ones(len(starts), bool)
    motifs = []
    while len(motifs) < top:
        close = (D <= max_dist + 1e-6) & free[None, :] & free[:, None]
        if not close.any():
            break
        counts = close.sum(axis=1)
        # el representante con más repeticiones; a igualdad, las más fieles
        score = np.where(counts > 0,
                         counts - np.where(close, D, 0).sum(1) / np.maximum(counts, 1),
                         -np.inf)
        seed = int(score.argmax())
        occ = [seed]
        for j in np.argsort(D[seed], kind="stable"):
            if close[seed, j] and all(abs(starts[j] - starts[k]) >= w for k in occ):
                occ.append(int(j))
        occ.sort(key=lambda k: starts[k])
        motifs.append({"seed": int(starts[seed]), "window": w,
                       "occurrences": [int(starts[k]) for k in occ],
                       "distance": float(np.mean([D[seed, k] for k in occ if k != seed]))})
        for k in occ:
            free &= np.abs(starts - starts[k]) >= w
    motifs.sort(key=lambda m: (-len(m["occurrences"]), m["distance"]))
    return motifs


def find_discords(S, window=4, hop=1, top=3, transpose=True):
    dist, _ = matrix_profile(S, window, hop, transpose)
    starts, (w, _) = S["starts"], _sizes(S, window, hop)
    out = []
    for i in np.argsort(-np.where(np.isfinite(dist), dist, -1), kind="stable"):
        if len(out) == top or not np.isfinite(dist[i]):
            break
        if all(abs(starts[i] - d["start"]) >= w for d in out):
            out.append({"start": int(starts[i]), "window": w, "distance": float(dist[i])})
    return out


def export_window(S, start, w, out_path):
    a, b = start / S["steps"], (start + w) / S["steps"]
    tpb = 480
    events = []
    for s, e, p, v in S["notes"]:
        s2, e2 = max(s, a), min(e, b)
        if e2 - s2 > 0.05:
            events.append((round((s2 - a) * tpb), 1, "note_on", p, v))
            events.append((round((e2 - a) * tpb), 0, "note_off", p, 0))
    mid = mido.MidiFile(ticks_per_beat=tpb)
    track = mido.MidiTrack()
    mid.tracks.append(track)
    track.append(mido.MetaMessage("set_tempo", tempo=S["tempo"], time=0))
    prev = 0
    for t, _, kind, p, v in sorted(events):
        track.append(mido.Message(kind, note=p, velocity=v, time=t - prev))
        prev = t
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(out_path))


# ─────────────────────────────── Subcomandos ────────────────────────────────

def _load(a, path):
    return load_series(path, a.feature, a.steps)


def _dump(a, data):
    if a.output:
        Path(a.output).write_text(json.dumps(data, indent=2))
        print(f"\n  JSON → {a.output}")


def cmd_profile(a):
    S = _load(a, a.midi)
    dist, nn = matrix_profile(S, a.window, a.hop, not a.no_transpose)
    w, _ = _sizes(S, a.window, a.hop)
    rows = {}
    for start, d, j in zip(S["starts"], dist, nn):
        if not np.isfinite(d):
            continue
        bar = bar_of(S, start / S["steps"])[0]
        if bar not in rows or d < rows[bar][0]:
            rows[bar] = (float(d), int(j))
    if not rows:
        raise ValueError("ninguna ventana tiene vecina sin solape: baja --window")
    top = max(v[0] for v in rows.values()) or 1
    print("  comp  distancia  vecina más parecida\n")
    for bar, (d, j) in sorted(rows.items()):
        print(f"  {bar:4d}  {d:9.3f}  {_where(S, j, w):10s} "
              f"{'█' * int(round(24 * d / top))}")
    _dump(a, [{"bar": b, "distance": d, "neighbor": _where(S, j, w)}
              for b, (d, j) in sorted(rows.items())])
    return 0


def cmd_motifs(a):
    S = _load(a, a.midi)
    motifs = find_motifs(S, a.window, a.hop, a.top, a.max_dist, not a.no_transpose)
    if not motifs:
        print("  sin motivos repetidos: sube --max-dist o baja --window")
    data = []
    for k, m in enumerate(motifs, 1):
        places = [_where(S, s, m["window"]) for s in m["occurrences"]]
        print(f"  M{k}: {len(places)} apariciones · distancia {m['distance']:.3f}")
        print(f"      {', '.join(places)}")
        if a.export_dir:
            out = Path(a.export_dir) / f"{Path(a.midi).stem}.motivo{k:02d}.mid"
            export_window(S, m["seed"], m["window"], out)
            print(f"      → {out}")
        data.append({"motif": k, "places": places, "distance": m["distance"]})
    _dump(a, data)
    return 0


def cmd_discords(a):
    S = _load(a, a.midi)
    data = []
    for k, d in enumerate(find_discords(S, a.window, a.hop, a.top,
                                        not a.no_transpose), 1):
        place = _where(S, d["start"], d["window"])
        print(f"  D{k}: {place:12s} distancia {d['distance']:.3f}")
        if a.export_dir:
            out = Path(a.export_dir) / f"{Path(a.midi).stem}.discord{k:02d}.mid"
            export_window(S, d["start"], d["window"], out)
            print(f"      → {out}")
        data.append({"discord": k, "place": place, "distance": d["distance"]})
    _dump(a, data)
    return 0


def cmd_compare(a):
    A, B = _load(a, a.a), _load(a, a.b)
    w, h = _sizes(A, a.window, a.hop)
    sa, sb = _starts(A, w, h), _starts(B, w, h)
    if not len(sa) or not len(sb):
        raise ValueError("material insuficiente en A o en B: baja --window")
    D = distances(B, sb, A, sa, w, not a.no_transpose)
    j, dist = D.argmin(axis=1), D.min(axis=1)
    found = [(int(sb[i]), int(sa[j[i]]), float(dist[i]))
             for i in range(len(sb)) if dist[i] <= a.max_dist + 1e-6]
    covered = np.zeros(len(B["X"]), bool)
    regions = []                              # fundir ventanas con igual desfase
    for b, x, d in found:
        covered[b:b + w] = True
        for r in regions:
            if x - b == r["offset"] and b <= r["end"]:
                r["end"] = max(r["end"], b + w)
                break
        else:
            regions.append({"start": b, "end": b + w, "offset": x - b})
    kept, shown = [], np.zeros(len(B["X"]), bool)
    for r in sorted(regions, key=lambda r: (r["start"] - r["end"], r["start"])):
        if not shown[r["start"]:r["end"]].all():         # no repetir lo ya citado
            kept.append(r)
            shown[r["start"]:r["end"]] = True
    regions = sorted(kept, key=lambda r: r["start"])
    share = covered[B["sounding"]].mean() if B["sounding"].any() else 0.0
    print(f"  {share:.0%} del material sonoro de B tiene un pasaje parecido en A\n")
    data = []
    for r in regions:
        n = r["end"] - r["start"]
        src, dst = _where(A, r["start"] + r["offset"], n), _where(B, r["start"], n)
        print(f"  B {dst:12s} ≈  A {src}")
        data.append({"b": dst, "a": src})
    _dump(a, {"covered": float(share), "regions": data})
    return 0


def cmd_selftest(a):
    """X · Y transportado · X · material único."""
    tpb = 480
    X = [60, 62, 64, 60, 67, 65, 64, 62]
    Y = [72, 71, 67, 69, 64, 65, 62, 64]
    odd = [61, 73, 58, 75, 66, 56, 70, 63]
    pieces = [X, Y, [p + 5 for p in X], Y, X, odd, Y]
    mid = mido.MidiFile(ticks_per_beat=tpb)
    track = mido.MidiTrack()
    mid.tracks.append(track)
    for section in pieces:
        for p in section:
            track.append(mido.Message("note_on", note=p, velocity=80, time=0))
            track.append(mido.Message("note_off", note=p, velocity=0, time=tpb // 2))
    with tempfile.TemporaryDirectory() as d:
        src, out = Path(d) / "a.mid", Path(d) / "m.mid"
        mid.save(src)
        S = load_series(src)
        motifs = find_motifs(S, 4, 4, top=3)
        strict = find_motifs(S, 4, 4, top=3, transpose=False)
        discords = find_discords(S, 4, 4, top=1)
        groups = [m["occurrences"] for m in motifs]
        export_window(S, 0, 16, out)
        C = load_series(src, "chroma")
        chroma = find_motifs(C, 4, 4, top=3)
        checks = [
            ("motivo X con transporte", [0, 32, 64] in groups),
            ("motivo Y", [16, 48, 96] in groups),
            ("sin transporte X pierde la copia", [0, 64] in [m["occurrences"] for m in strict]),
            ("el discord es el material único", discords[0]["start"] == 80),
            ("exportación", len(load_series(out)["notes"]) == 8),
            ("chroma también encuentra repeticiones", len(chroma) >= 2),
        ]
    ok = True
    for name, passed in checks:
        ok &= bool(passed)
        print(f"  {'✓' if passed else '✗'} {name}")
    return 0 if ok else 1


def build_parser():
    ap = argparse.ArgumentParser(description="Matrix profile musical")
    ap.add_argument("--no-color", action="store_true")
    sp = ap.add_subparsers(dest="cmd")

    def common(p):
        p.add_argument("--feature", choices=["melody", "bass", "chroma"], default="melody")
        p.add_argument("--window", type=float, default=4)
        p.add_argument("--hop", type=float, default=1)
        p.add_argument("--steps", type=int, default=4)
        p.add_argument("--no-transpose", action="store_true")
        p.add_argument("--output")

    p = sp.add_parser("profile", help="curva compás a compás")
    p.add_argument("midi")
    common(p)
    p.set_defaults(fn=cmd_profile)

    p = sp.add_parser("motifs", help="motivos recurrentes")
    p.add_argument("midi")
    common(p)
    p.add_argument("--top", type=int, default=5)
    p.add_argument("--max-dist", type=float, default=0.15)
    p.add_argument("--export-dir")
    p.set_defaults(fn=cmd_motifs)

    p = sp.add_parser("discords", help="pasajes singulares")
    p.add_argument("midi")
    common(p)
    p.add_argument("--top", type=int, default=3)
    p.add_argument("--export-dir")
    p.set_defaults(fn=cmd_discords)

    p = sp.add_parser("compare", help="pasajes de B presentes en A")
    p.add_argument("a")
    p.add_argument("b")
    common(p)
    p.add_argument("--max-dist", type=float, default=0.15)
    p.set_defaults(fn=cmd_compare)

    p = sp.add_parser("selftest", help="comprobaciones sintéticas")
    p.set_defaults(fn=cmd_selftest)
    for sub in sp.choices.values():
        sub.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS)
    return ap


def main(argv=None):
    global _USE_COLOR
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.no_color:
        _USE_COLOR = False
    if not getattr(a, "fn", None):
        ap.print_help()
        return 1
    print(f"\n{'═' * 78}\n  {_c('B')}MOTIF PROFILE v{VERSION}  ·  {a.cmd}{_c('R')}\n{'═' * 78}")
    try:
        return a.fn(a)
    except (ValueError, OSError, KeyError, EOFError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
