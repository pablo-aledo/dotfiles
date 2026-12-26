#!/usr/bin/env python3
"""
evo_mutator.py — Evo Mutator: variaciones melódicas que mutan como lo hace la
tradición oral, con alineamiento y árbol genealógico
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Savage et al. (Current Biology, 2022) alinearon melodías folclóricas
emparentadas como se alinean secuencias genéticas. Las variaciones no son
uniformes: las notas que sostienen el ritmo cambian menos que las
ornamentales, se inserta y borra más que se sustituye y las sustituciones
tienden a notas vecinas. Esta herramienta convierte esas regularidades en
operadores de mutación, y usa el mismo alineamiento para medir parentescos.

TÉCNICA:
  [1] Melodía = línea superior de la pista elegida; el resto no se toca.
  [2] Mutabilidad de cada nota según su posición métrica, su duración y si
      cierra compás. La primera y la última nota se protegen.
  [3] Tres operadores que conservan la duración total:
        sustituir   peso 0.8^semitonos (≈ −20 % por semitono), en la escala
        insertar    parte una nota y añade una vecina
        borrar      la nota anterior absorbe su duración
  [4] Alineamiento global (Needleman-Wunsch) probando los 3 transportes
      más probables según el histograma de alturas.
  [5] Árbol por unión de vecinos (neighbor joining) sobre 1 − identidad.

HONESTIDAD (leer antes de confiar):
  · Las TENDENCIAS vienen de la literatura; los NÚMEROS por defecto (razón
    inserción-borrado/sustitución = 1.5 y pesos métricos) son elecciones
    propias. La caída del 20 % por semitono y la mutabilidad del final de
    compás proceden de un preprint que reanaliza esos datos
    (arXiv 2607.12673). Con «train» puedes estimarlos de tus MIDIs.
  · Se ha descrito en folclore británico-estadounidense y japonés cantado;
    no es una ley para cualquier estilo.
  · El árbol muestra parecido, no prueba quién derivó de quién.

COMO MÓDULO:
  from evo_mutator import load_melody, mutate, align, neighbor_joining
  mel = load_melody("tema.mid")
  nuevas, cambios = mutate(mel, rate=0.15, seed=3)

DEPENDENCIAS: mido · numpy

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  mutate     MIDI → N variaciones
  align      dos MIDIs → alineamiento nota a nota e identidad
  train      carpeta de variantes → modelo de mutación (JSON)
  tree       varios MIDIs → árbol genealógico (Newick)
  selftest   comprobaciones sintéticas

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  mutate   midi [--variants N] [--generations N] [--rate R]
           [--indel-ratio R] [--model F] [--track N] [--chromatic]
           [--seed N] [--output-dir D]
  align    a b [--track N] [--output F]
  train    dir [--min-identity X] [--track N] [--output F]
  tree     midis… [--track N] [--output F]
  selftest
  (global) --no-color

  --rate          Fracción esperada de notas que cambian por generación
  --generations   Generaciones encadenadas por variación (deriva)
  --indel-ratio   Inserciones+borrados por cada sustitución
  --model         Modelo de «train»; --indel-ratio lo sustituye
  --track         Pista (0 = primera con notas; defecto: la más aguda)
  --chromatic     Permite alturas fuera de la escala detectada
  --min-identity  «train» solo usa parejas al menos así de parecidas

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code».

@params v1
[mutate]
midi            file  io=in ext=mid required
--variants      int   default=4 min=1
--generations   int   default=1 min=1
--rate          float default=0.15 min=0 max=1
--indel-ratio   float min=0
--model         file  io=in ext=json
--track         int   min=0
--chromatic     bool  default=false
--seed          int   default=0
--output-dir    dir   io=out
[align]
a               file  io=in ext=mid required
b               file  io=in ext=mid required
--track         int   min=0
--output        file  io=out ext=json
[train]
dir             dir   io=in required
--min-identity  float default=0.6 min=0 max=1
--track         int   min=0
--output        file  io=out ext=json default=evo.model.json
[tree]
midis           list  of=file io=in required
--track         int   min=0
--output        file  io=out ext=nwk
[selftest]
[*]
--no-color      bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python evo_mutator.py mutate tema.mid --variants 6 --output-dir hijas/
  python evo_mutator.py mutate tema.mid --generations 10 --rate 0.08
  python evo_mutator.py align tema.mid hijas/tema.var01.mid
  python evo_mutator.py train ./variantes/ --output mi.evo.json
  python evo_mutator.py mutate tema.mid --model mi.evo.json
  python evo_mutator.py tree tema.mid hijas/*.mid --output arbol.nwk
  python evo_mutator.py selftest
"""

import argparse
import itertools
import json
import random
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
DEFAULT_MODEL = {"indel_ratio": 1.5, "semitone_decay": 0.8, "octave_bonus": 3.0,
                 "metric": {"downbeat": 0.5, "beat": 0.7, "offbeat": 1.0,
                            "fine": 1.3}, "bar_end": 1.3}
_C = {"R": "\033[0m", "B": "\033[1m"}
_USE_COLOR = sys.stdout.isatty()


def _c(k):
    return _C[k] if _USE_COLOR else ""


# ─────────────────────────────── E/S MIDI ───────────────────────────────────

def _read_track(track):
    t, notes, events, opened = 0, [], [], defaultdict(list)
    for msg in track:
        t += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            opened[(msg.channel, msg.note)].append((t, msg.velocity))
        elif msg.type in ("note_off", "note_on"):
            stack = opened.get((msg.channel, msg.note))
            if stack:
                s, v = stack.pop(0)
                notes.append([s, t, msg.note, v, msg.channel])
        elif msg.type != "end_of_track":
            events.append((t, msg.copy(time=0)))
    for (ch, p), stack in opened.items():
        notes += [[s, max(t, s + 1), p, v, ch] for s, v in stack]
    return sorted(notes), events, t


def load_melody(path, track=None):
    """Melodía (línea superior de una pista) y todo lo necesario para reescribir."""
    mid = mido.MidiFile(str(path))
    if mid.type == 2:
        raise ValueError("MIDI tipo 2 no soportado")
    parsed = [_read_track(t) for t in mid.tracks]
    pitched = [i for i, (n, _, _) in enumerate(parsed) if any(x[4] != 9 for x in n)]
    if not pitched:
        raise ValueError(f"{path}: no contiene notas afinadas")
    if track is None:
        long_enough = [i for i in pitched if len(parsed[i][0]) >= 8] or pitched
        chosen = max(long_enough,
                     key=lambda i: np.mean([x[2] for x in parsed[i][0] if x[4] != 9]))
    elif 0 <= track < len(pitched):
        chosen = pitched[track]
    else:
        raise ValueError(f"--track fuera de rango (hay {len(pitched)} pistas con notas)")
    line, rest = [], []
    for n in sorted((x for x in parsed[chosen][0] if x[4] != 9),
                    key=lambda x: (x[0], -x[2])):
        if line and n[0] - line[-1][0] < mid.ticks_per_beat // 16:
            rest.append(n)                               # nota inferior del acorde
        else:
            line.append(n)
    rest += [x for x in parsed[chosen][0] if x[4] == 9]
    sigs = {0: (4, 4)}
    for _, events, _ in parsed:
        for t, m in events:
            if m.type == "time_signature":
                sigs[t] = (m.numerator, m.denominator)
    return {"path": str(path), "mid": mid, "parsed": parsed, "track": chosen,
            "notes": line, "rest": rest, "tpb": mid.ticks_per_beat,
            "sigs": sorted(sigs.items())}


def save_variant(melody, notes, out_path):
    """Sustituye la melodía y deja el resto del fichero intacto."""
    mid = mido.MidiFile(ticks_per_beat=melody["tpb"], type=melody["mid"].type)
    for i, track in enumerate(melody["mid"].tracks):
        if i != melody["track"]:
            mid.tracks.append(track)
            continue
        _, events, end = melody["parsed"][i]
        items = [(t, 1, m) for t, m in events]
        for s, e, p, v, ch in notes + melody["rest"]:
            items.append((s, 2, mido.Message("note_on", channel=ch, note=p, velocity=v)))
            items.append((e, 0, mido.Message("note_off", channel=ch, note=p, velocity=0)))
        out, prev = mido.MidiTrack(), 0
        for t, _, m in sorted(items, key=lambda x: (x[0], x[1])):
            out.append(m.copy(time=t - prev))
            prev = t
        out.append(mido.MetaMessage("end_of_track", time=max(0, end - prev)))
        mid.tracks.append(out)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(out_path))


# ─────────────────────────────── Tonalidad y métrica ────────────────────────

_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]


def detect_scale(melody):
    """Clases de altura de la escala (Krumhansl sobre todas las pistas)."""
    hist = np.zeros(12)
    for notes, _, _ in melody["parsed"]:
        for s, e, p, _, ch in notes:
            if ch != 9:
                hist[p % 12] += e - s
    best = max(((np.corrcoef(np.roll(prof, k), hist)[0, 1] if hist.std() else 0, k, steps)
                for prof, steps in ((_MAJOR, (0, 2, 4, 5, 7, 9, 11)),
                                    (_MINOR, (0, 2, 3, 5, 7, 8, 10)))
                for k in range(12)), key=lambda x: x[0])
    scale = {(best[1] + s) % 12 for s in best[2]}
    return scale | {n[2] % 12 for n in melody["notes"]}     # y lo que ya usa


def metric_info(melody, tick):
    """(clase métrica, inicio y fin del compás) de un instante."""
    sig_t, (num, den) = [s for s in melody["sigs"] if s[0] <= tick][-1]
    beat = max(1, melody["tpb"] * 4 // den)
    bar = beat * num
    start = sig_t + (tick - sig_t) // bar * bar
    off = (tick - start) % beat
    tol = melody["tpb"] // 16
    near = lambda a, b: min(a % b, b - a % b) <= tol
    if near(tick - start, bar):
        cls = "downbeat"
    elif near(off, beat):
        cls = "beat"
    elif near(off, max(1, beat // 2)):
        cls = "offbeat"
    else:
        cls = "fine"
    return cls, start, start + bar


def mutability(melody, notes, model):
    weights = []
    for i, (s, e, _, _, _) in enumerate(notes):
        cls, _, bar_end = metric_info(melody, s)
        w = model["metric"][cls]
        w *= min(1.3, max(0.5, (melody["tpb"] / max(1, e - s)) ** 0.5))
        if i + 1 == len(notes) or notes[i + 1][0] >= bar_end - melody["tpb"] // 16:
            w *= model["bar_end"]
        weights.append(w)
    weights = np.array(weights)
    if len(weights):
        weights[0] = weights[-1] = 0.0
    return weights


# ─────────────────────────────── Mutación ───────────────────────────────────

def _neighbor(pitch, scale, lo, hi, model, rng, exclude=()):
    options = [p for p in range(max(0, pitch - 12, lo), min(127, pitch + 12, hi) + 1)
               if p != pitch and p % 12 in scale and p not in exclude]
    if not options:
        return None
    weights = [model["semitone_decay"] ** abs(p - pitch)
               * (model["octave_bonus"] if abs(p - pitch) == 12 else 1) for p in options]
    return rng.choices(options, weights)[0]


def mutate(melody, rate=0.15, seed=0, generations=1, model=None, scale=None):
    """Devuelve (notas nuevas, lista de cambios)."""
    model = model or DEFAULT_MODEL
    rng = random.Random(seed)
    scale = scale or detect_scale(melody)
    notes = [list(n) for n in melody["notes"]]
    if len(notes) < 3:
        raise ValueError("la melodía necesita al menos 3 notas")
    lo = min(n[2] for n in notes) - 2
    hi = max(n[2] for n in notes) + 2
    p_indel = model["indel_ratio"] / (1 + model["indel_ratio"])
    shortest = melody["tpb"] // 4
    log = []
    for gen in range(1, generations + 1):
        w = mutability(melody, notes, model)
        inner = w[w > 0]
        probs = np.minimum(0.95, rate * w / (inner.mean() if len(inner) else 1))
        chosen = [i for i, p in enumerate(probs) if rng.random() < p]
        for i in reversed(chosen):                  # de atrás adelante: índices válidos
            s, e, pitch, vel, ch = notes[i]
            op = ("sust" if rng.random() >= p_indel
                  else rng.choice(["insertar", "borrar"]))
            if op == "borrar":
                prev = notes[i - 1]
                if abs(prev[1] - s) <= melody["tpb"] // 8:
                    prev[1] = e
                del notes[i]
                log.append((gen, op, s, pitch, None))
            elif op == "insertar":
                if e - s < 2 * shortest:
                    continue
                new = _neighbor(pitch, scale, lo, hi, model, rng)
                if new is None:
                    continue
                mid = s + (e - s) // 2
                if rng.random() < 0.5:              # adorno después de la nota
                    notes[i] = [s, mid, pitch, vel, ch]
                    notes.insert(i + 1, [mid, e, new, max(1, vel - 6), ch])
                    log.append((gen, op, mid, None, new))
                else:                               # apoyatura delante
                    notes[i] = [s, mid, new, max(1, vel - 6), ch]
                    notes.insert(i + 1, [mid, e, pitch, vel, ch])
                    log.append((gen, op, s, None, new))
            else:
                new = _neighbor(pitch, scale, lo, hi, model, rng)
                if new is None:
                    continue
                notes[i][2] = new
                log.append((gen, op, s, pitch, new))
    return notes, log


# ─────────────────────────────── Alineamiento ───────────────────────────────

def _nw(a, b, gap=-10):
    """Needleman-Wunsch vectorizado por filas (enteros: traza exacta)."""
    a, b = np.asarray(a), np.asarray(b)
    n, m = len(a), len(b)
    diff = np.abs(a[:, None] - b[None, :])
    S = np.where(diff == 0, 20, -5 - np.minimum(diff, 12))
    score = np.zeros((n + 1, m + 1), np.int64)
    score[0] = gap * np.arange(m + 1)
    ramp = gap * np.arange(m + 1)
    for i in range(1, n + 1):
        row = np.empty(m + 1, np.int64)
        row[0] = gap * i
        row[1:] = np.maximum(score[i - 1, :-1] + S[i - 1], score[i - 1, 1:] + gap)
        # huecos horizontales: max_k(row[k] + gap·(j−k))
        score[i] = np.maximum.accumulate(row - ramp) + ramp
    pairs, i, j = [], n, m
    while i or j:
        if i and j and score[i, j] == score[i - 1, j - 1] + S[i - 1, j - 1]:
            pairs.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif i and score[i, j] == score[i - 1, j] + gap:
            pairs.append((i - 1, None))
            i -= 1
        else:
            pairs.append((None, j - 1))
            j -= 1
    return int(score[n, m]), pairs[::-1]


def align(a, b):
    """Alinea dos secuencias de alturas probando transportes de b."""
    if not a or not b:
        raise ValueError("melodía vacía")
    base = int(round(np.median(a) - np.median(b)))
    ha = np.bincount(a, minlength=128) / len(a)
    hb = np.bincount(b, minlength=128) / len(b)
    overlap = lambda k: float(np.minimum(ha, np.roll(hb, k)).sum())
    # solo se alinean los 3 transportes cuyos histogramas más coinciden
    shifts = sorted(range(base - 12, base + 13),
                    key=lambda k: (-overlap(k), abs(k)))[:3]
    best = max(((*_nw(a, [p + k for p in b]), k) for k in shifts),
               key=lambda x: (x[0], -abs(x[2])))
    _, pairs, shift = best
    same = sum(1 for i, j in pairs
               if i is not None and j is not None and a[i] == b[j] + shift)
    subs = sum(1 for i, j in pairs
               if i is not None and j is not None and a[i] != b[j] + shift)
    return {"pairs": pairs, "shift": shift, "identity": same / len(pairs),
            "same": same, "substitutions": subs,
            "indels": len(pairs) - same - subs}


def pitches(melody):
    return [n[2] for n in melody["notes"]]


def train_model(melodies, min_identity=0.6):
    """Estima el modelo a partir de parejas de variantes."""
    subs, indels, used = defaultdict(int), 0, 0
    changed, seen = defaultdict(int), defaultdict(int)
    end_changed = end_seen = 0
    for a, b in itertools.combinations(melodies, 2):
        r = align(pitches(a), pitches(b))
        if r["identity"] < min_identity:
            continue
        used += 1
        indels += r["indels"]
        for i, j in r["pairs"]:
            if i is None:
                continue
            diff = None if j is None else abs(a["notes"][i][2] - b["notes"][j][2]
                                              - r["shift"])
            s = a["notes"][i][0]
            cls, _, bar_end = metric_info(a, s)
            last = (i + 1 == len(a["notes"])
                    or a["notes"][i + 1][0] >= bar_end - a["tpb"] // 16)
            seen[cls] += 1
            changed[cls] += diff != 0
            end_seen += last
            end_changed += last and diff != 0
            if diff:
                subs[min(12, diff)] += 1
    if not used:
        raise ValueError("ninguna pareja supera --min-identity")
    model = json.loads(json.dumps(DEFAULT_MODEL))
    total_subs = sum(subs.values())
    if total_subs:
        model["indel_ratio"] = round(indels / total_subs, 3)
    xs = [d for d in subs if d < 12]
    if len(xs) >= 3:                              # pendiente de log(frecuencia)
        slope = np.polyfit(xs, np.log([subs[d] for d in xs]), 1,
                           w=np.sqrt([subs[d] for d in xs]))[0]
        model["semitone_decay"] = round(float(np.clip(np.exp(slope), 0.3, 1.0)), 3)
    overall = sum(changed.values()) / max(1, sum(seen.values()))
    if overall:
        for cls in seen:                          # suavizado hacia la media
            rate = (changed[cls] + 5 * overall) / (seen[cls] + 5)
            model["metric"][cls] = round(rate / overall, 3)
        model["bar_end"] = round((end_changed + 5 * overall) / (end_seen + 5) / overall, 3)
    model["pairs"] = used
    return model


def neighbor_joining(names, dist):
    """Árbol sin raíz en formato Newick."""
    nodes = list(names)
    D = np.array(dist, float)
    if len(nodes) < 2:
        raise ValueError("«tree» necesita al menos 2 ficheros")
    while len(nodes) > 2:
        n = len(nodes)
        total = D.sum(axis=1)
        Q = (n - 2) * D - total[:, None] - total[None, :]
        np.fill_diagonal(Q, np.inf)
        i, j = sorted(np.unravel_index(np.argmin(Q), Q.shape))
        li = 0.5 * D[i, j] + (total[i] - total[j]) / (2 * (n - 2))
        li = float(np.clip(li, 0, D[i, j]))
        joined = f"({nodes[i]}:{li:.3f},{nodes[j]}:{D[i, j] - li:.3f})"
        row = np.maximum(0, 0.5 * (D[i] + D[j] - D[i, j]))
        keep = [k for k in range(n) if k not in (i, j)]
        D = np.block([[D[np.ix_(keep, keep)], row[keep][:, None]],
                      [row[keep][None, :], np.zeros((1, 1))]])
        nodes = [nodes[k] for k in keep] + [joined]
    return f"({nodes[0]}:{D[0, 1] / 2:.3f},{nodes[1]}:{D[0, 1] / 2:.3f});"


# ─────────────────────────────── Subcomandos ────────────────────────────────

def cmd_mutate(a):
    if not 0 <= a.rate <= 1 or a.variants < 1 or a.generations < 1:
        raise ValueError("--rate en [0,1]; --variants y --generations ≥ 1")
    melody = load_melody(a.midi, a.track)
    model = json.loads(Path(a.model).read_text()) if a.model else dict(DEFAULT_MODEL)
    if a.indel_ratio is not None:
        if a.indel_ratio < 0:
            raise ValueError("--indel-ratio no puede ser negativo")
        model["indel_ratio"] = a.indel_ratio
    scale = set(range(12)) if a.chromatic else detect_scale(melody)
    out_dir = Path(a.output_dir) if a.output_dir else Path(a.midi).parent
    print(f"  melodía: {len(melody['notes'])} notas (pista MIDI {melody['track']})\n")
    for k in range(1, a.variants + 1):
        notes, log = mutate(melody, a.rate, a.seed * 1000 + k, a.generations,
                            model, scale)
        out = out_dir / f"{Path(a.midi).stem}.var{k:02d}.mid"
        save_variant(melody, notes, out)
        ops = defaultdict(int)
        for entry in log:
            ops[entry[1]] += 1
        ident = align(pitches(melody), [n[2] for n in notes])["identity"]
        print(f"  {out.name}: sust {ops['sust']:3d} · ins {ops['insertar']:3d} · "
              f"borr {ops['borrar']:3d} · identidad {ident:.2f}")
    print(f"\n  → {out_dir}")
    return 0


def cmd_align(a):
    x, y = load_melody(a.a, a.track), load_melody(a.b, a.track)
    r = align(pitches(x), pitches(y))
    names = "C C# D D# E F F# G G# A A# B".split()
    cell = lambda p: f"{names[p % 12]}{p // 12 - 1}"
    top, mid, bot = [], [], []
    for i, j in r["pairs"]:
        u = cell(pitches(x)[i]) if i is not None else "-"
        v = cell(pitches(y)[j] + r["shift"]) if j is not None else "-"
        top.append(f"{u:4s}")
        bot.append(f"{v:4s}")
        mid.append("|   " if u == v else ("    " if "-" in (u, v) else ".   "))
    for k in range(0, len(top), 18):
        print("  A " + "".join(top[k:k + 18]))
        print("    " + "".join(mid[k:k + 18]))
        print("  B " + "".join(bot[k:k + 18]) + "\n")
    print(f"  identidad {r['identity']:.2f} · iguales {r['same']} · sustituciones "
          f"{r['substitutions']} · inserciones/borrados {r['indels']} · "
          f"transporte aplicado a B {r['shift']:+d}")
    if a.output:
        Path(a.output).write_text(json.dumps(
            {k: r[k] for k in r if k != "pairs"}, indent=2))
        print(f"  JSON → {a.output}")
    return 0


def cmd_train(a):
    files = sorted(p for p in Path(a.dir).rglob("*") if p.suffix.lower() in (".mid", ".midi"))
    melodies = []
    for f in files:
        try:
            melodies.append(load_melody(f, a.track))
        except (ValueError, OSError, EOFError) as e:
            print(f"  omitido {f.name}: {e}")
    if len(melodies) < 2:
        raise ValueError("se necesitan al menos 2 MIDIs legibles")
    model = train_model(melodies, a.min_identity)
    Path(a.output).write_text(json.dumps(model, indent=2))
    print(f"  {model['pairs']} parejas · indel/sust {model['indel_ratio']} · "
          f"decaimiento por semitono {model['semitone_decay']}")
    print(f"  mutabilidad métrica {model['metric']} · fin de compás {model['bar_end']}")
    print(f"  modelo → {a.output}")
    return 0


def cmd_tree(a):
    melodies = [load_melody(f, a.track) for f in a.midis]
    names = []
    for f in a.midis:
        base = "".join(c if c.isalnum() or c in "._-" else "_" for c in Path(f).stem)
        name, k = base, 2
        while name in names:
            name, k = f"{base}_{k}", k + 1
        names.append(name)
    n = len(melodies)
    D = np.zeros((n, n))
    for i, j in itertools.combinations(range(n), 2):
        D[i, j] = D[j, i] = 1 - align(pitches(melodies[i]), pitches(melodies[j]))["identity"]
    newick = neighbor_joining(names, D)
    print("  distancias (1 − identidad)\n")
    for i, name in enumerate(names):
        print(f"  {name[:22]:22s} " + " ".join(f"{d:.2f}" for d in D[i]))
    print(f"\n  {newick}")
    if a.output:
        Path(a.output).write_text(newick + "\n")
        print(f"  Newick → {a.output}")
    return 0


def cmd_selftest(a):
    tpb = 480
    scale = [60, 62, 64, 65, 67, 69, 71, 72]
    mid = mido.MidiFile(ticks_per_beat=tpb)
    track = mido.MidiTrack()
    mid.tracks.append(track)
    for bar in range(32):
        for k in range(8):
            p = scale[(bar + k) % 8]
            track.append(mido.Message("note_on", note=p, velocity=80, time=0))
            track.append(mido.Message("note_off", note=p, velocity=0, time=tpb // 2))
    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d) / "a.mid", Path(d) / "b.mid"
        mid.save(src)
        m = load_melody(src)
        changed, total = defaultdict(int), defaultdict(int)
        ops, jumps = defaultdict(int), []
        for seed in range(60):
            _, log = mutate(m, 0.15, seed)
            for _, op, tick, old, new in log:
                ops[op] += 1
                changed[metric_info(m, tick)[0]] += 1
                if op == "sust":
                    jumps.append(abs(new - old))
        for n in m["notes"]:
            total[metric_info(m, n[0])[0]] += 1
        notes, _ = mutate(m, 0.3, 1, generations=3)
        save_variant(m, notes, dst)
        back = load_melody(dst)
        same, same_log = mutate(m, 0.0, 1)
        r = align([60, 62, 64, 65, 67], [62, 64, 67, 69])     # borra F, transpuesta
        tree = neighbor_joining("abcd", [[0, .1, .8, .8], [.1, 0, .8, .8],
                                         [.8, .8, 0, .1], [.8, .8, .1, 0]])
        model = train_model([m, back], 0.0)
        checks = [
            ("tiempos fuertes cambian menos",
             changed["downbeat"] / total["downbeat"] < changed["offbeat"] / total["offbeat"]),
            ("más inserciones+borrados que sustituciones",
             ops["insertar"] + ops["borrar"] > ops["sust"]),
            ("sustituciones cercanas dominan", np.median(jumps) <= 4),
            ("duración total conservada",
             max(n[1] for n in back["notes"]) == max(n[1] for n in m["notes"])),
            ("sin solapes", all(x[1] <= y[0] for x, y in zip(back["notes"], back["notes"][1:]))),
            ("extremos protegidos", back["notes"][0][2] == 60
             and back["notes"][-1][2] == m["notes"][-1][2]),
            ("rate 0 no cambia nada", same == m["notes"] and not same_log),
            ("alineamiento con transporte", r["shift"] == -2 and r["indels"] == 1
             and r["substitutions"] == 0),
            ("árbol agrupa parientes", "(a:" in tree and ",b:" in tree),
            ("train produce modelo", model["pairs"] == 1 and model["indel_ratio"] > 0),
        ]
    ok = True
    for name, passed in checks:
        ok &= bool(passed)
        print(f"  {'✓' if passed else '✗'} {name}")
    return 0 if ok else 1


def build_parser():
    ap = argparse.ArgumentParser(description="Mutación evolutiva de melodías")
    ap.add_argument("--no-color", action="store_true")
    sp = ap.add_subparsers(dest="cmd")

    p = sp.add_parser("mutate", help="generar variaciones")
    p.add_argument("midi")
    p.add_argument("--variants", type=int, default=4)
    p.add_argument("--generations", type=int, default=1)
    p.add_argument("--rate", type=float, default=0.15)
    p.add_argument("--indel-ratio", type=float)
    p.add_argument("--model")
    p.add_argument("--track", type=int)
    p.add_argument("--chromatic", action="store_true")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--output-dir")
    p.set_defaults(fn=cmd_mutate)

    p = sp.add_parser("align", help="alinear dos melodías")
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("--track", type=int)
    p.add_argument("--output")
    p.set_defaults(fn=cmd_align)

    p = sp.add_parser("train", help="estimar el modelo")
    p.add_argument("dir")
    p.add_argument("--min-identity", type=float, default=0.6)
    p.add_argument("--track", type=int)
    p.add_argument("--output", default="evo.model.json")
    p.set_defaults(fn=cmd_train)

    p = sp.add_parser("tree", help="árbol genealógico")
    p.add_argument("midis", nargs="+")
    p.add_argument("--track", type=int)
    p.add_argument("--output")
    p.set_defaults(fn=cmd_tree)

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
    print(f"\n{'═' * 78}\n  {_c('B')}EVO MUTATOR v{VERSION}  ·  {a.cmd}{_c('R')}\n{'═' * 78}")
    try:
        return a.fn(a)
    except (ValueError, OSError, KeyError, EOFError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
