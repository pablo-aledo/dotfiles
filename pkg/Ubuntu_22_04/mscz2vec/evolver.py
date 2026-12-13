"""
evolver.py — Evolver: motor de evolución genética sobre los parámetros del
mezclador midi_dna_unified
(versión 2.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Toma N MIDIs fuente (que NO se modifican) y evoluciona el GENOTIPO con el que
midi_dna_unified.py los mezcla: qué fuente dona ritmo / melodía / armonía /
arco emocional / forma, el modo de mezcla, el tempo, la tonalidad, la
sorpresa, la fuerza rítmica, el estilo de acompañamiento y las cinco curvas
temporales por compás (densidad, complejidad armónica, registro, swing y
tensión). Cada individuo se genera llamando al mezclador con esos parámetros
y se puntúa sobre la salida completa.

Cambio respecto a v1.0: la v1.0 mutaba copias de los ADN y las serializaba a
un MIDI monofónico de alturas y duraciones antes de mezclar, de modo que los
cruces de armonía/ritmo y las mutaciones rítmica/emocional nunca llegaban al
mezclador (operadores nulos), y cada hijo recibía una semilla aleatoria nueva
(fitness = ruido). Ahora todos los genes se traducen a flags del mezclador, la
semilla forma parte del genotipo (misma genotipo ⇒ mismo MIDI, verificado) y
el fitness de un genotipo se cachea.

OPERADORES GENÉTICOS (todos actúan sobre genes que llegan al mezclador):
[X1] Cruce de roles: uniforme sobre fuente de ritmo/melodía/armonía/emoción/
     forma, modo y estilo de acompañamiento
[X2] Cruce de curvas: por curva, toma la de un padre o empalma por compás
     (puntos de A antes del corte, de B después)
[X3] Cruce aritmético de escalares: tempo, sorpresa y fuerza rítmica
[M1] Mutación de curva: perturba valores y posiciones de puntos de control
[M2] Mutación de escalares: sorpresa y fuerza rítmica (gaussiana)
[M3] Mutación de tempo: ±5-15 BPM
[M4] Mutación de tonalidad: relativa o dominante de la tonalidad actual
[M5] Mutación de tensión: nueva curva de tensión (arco, crescendo, ola…)
[M6] Mutación de semilla y de roles: explora la parte estocástica del mezclador

FITNESS (sobre la salida completa del mezclador):
- score_candidate() de midi_dna_unified sobre la melodía (canal 0) con el
  resto de pistas armónicas como acompañamiento (consonancia, variedad, rango,
  continuidad, arco)
- Bonus motívico: presencia, en la melodía generada, del motivo (primeros
  intervalos) de las fuentes, invariante a transposición
- Penalización de clones: fitness sharing por similitud coseno entre huellas
  de la salida (histograma de clases de altura, de intervalos melódicos, de
  posición en el compás y densidad por compás); solo penaliza por encima de
  0.92 de similitud con un individuo mejor de la misma generación
- El informe muestra el fitness del individuo base (parámetros sin evolucionar)
  junto al mejor, para ver si la evolución mejora algo sobre el valor por defecto

AVISO: el fitness es un proxy automático de calidad (consonancia, variedad…);
optimizarlo tiende a premiar música "correcta" más que interesante. Úsalo
para generar candidatos que luego se escuchan.

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  --generations N   Número de generaciones (default: 5)
  --population N    Tamaño de la población por generación (default: 10)
  --elite N         Individuos de élite que pasan directamente (default: 2)
  --mutation-rate F Probabilidad de mutación por operador 0-1 (default: 0.3)
  --crossover-rate F Probabilidad de cruce por operador 0-1 (default: 0.6)
  --bars N          Compases de cada individuo (default: 16)
  --mode MODE       Modo de mezcla base de midi_dna_unified (default: auto)
  --output-dir DIR  Carpeta de salida (default: ./evolver_out)
  --save-all        Guardar todos los individuos, no solo los mejores
  --top N           Cuántos mejores individuos exportar (default: 3)
  --listen          Reproducir los mejores al final (requiere pygame)
  --play-seconds N  Segundos de reproducción por MIDI (default: 10)
  --no-percussion   No generar pista de percusión
  --seed N          Semilla aleatoria (default: 42)
  --workers N       Mezclas en paralelo (default: min(4, nº de CPUs))
  --clone-penalty F Peso de la penalización de clones (default: 0.10)
  --motif-bonus F   Peso del bonus motívico (default: 0.08)
  --verbose         Informe detallado de cada generación

── Otras opciones del parser ──
  --mixer MIXER               Ruta al script midi_dna_unified.py (default:
                              detecta automáticamente)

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
inputs           list  of=str required  # MIDIs fuente (genes)
--generations    int   default=5 min=0  # Número de generaciones
--population     int   default=10 min=0  # Tamaño de la población
--elite          int   default=2  # Individuos de élite
--mutation-rate  float default=0.3 min=0 max=1  # Tasa de mutación 0-1
--crossover-rate float default=0.6 min=0 max=1  # Tasa de cruce 0-1
--bars           int   default=16 min=0 unit=compases  # Compases por individuo
--mode           enum  default=auto values=auto|rhythm_melody|harmony_melody|full_blend|custom|mosaic|energy|emotion
--output-dir     dir   default=./evolver_out io=out  # Carpeta de salida
--save-all       bool  default=false  # Guardar todos los individuos
--top            int   default=3 min=0  # Mejores a exportar
--listen         bool  default=false  # Reproducir los mejores al final
--play-seconds   int   default=10 unit=s  # Segundos de reproducción
--seed           int   default=42  # Semilla aleatoria
--workers        int   default=0 min=0  # Mezclas en paralelo (0 = automático)
--clone-penalty  float default=0.10 min=0  # Peso de la penalización de clones
--motif-bonus    float default=0.08 min=0  # Peso del bonus motívico
--verbose        bool  default=false  # Informe detallado
--no-percussion  bool  default=false  # No generar pista de percusión
--mixer          file  io=in  # Ruta al script midi_dna_unified.py
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python evolver.py fuente1.mid fuente2.mid [más MIDIs]
  python evolver.py *.mid --generations 10 --population 20
  python evolver.py a.mid b.mid --generations 5 --elite 3
  python evolver.py a.mid b.mid --mode full_blend --bars 32
  python evolver.py a.mid b.mid --generations 8 --output-dir ./evolved
  python evolver.py a.mid b.mid --listen --play-seconds 8
  python evolver.py a.mid b.mid --seed 99 --verbose --workers 4

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
  las mismas que midi_dna_unified.py (que debe incluir --mt-tension)
"""

import sys
import os
import json
import argparse
import random
import copy
import subprocess
import time
import shutil
import hashlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np

# ── Importar módulos de midi_dna_unified ──────────────────────────────────────
# Se importa solo para extraer ADN de las fuentes (tonalidad, tempo, motivo),
# puntuar con score_candidate() y razonar sobre tonalidades. La generación se
# hace siempre llamando al mezclador como proceso, con los genes como flags.
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import midi_dna_unified as dna_mod
except ImportError:
    print("ERROR: midi_dna_unified.py no encontrado en el mismo directorio.")
    sys.exit(1)

import mido


def _ensure_parent(path):
    """Contrato de la suite: toda salida crea su directorio padre.
    Devuelve `path` sin modificar (solo actúa sobre rutas, no sobre ficheros)."""
    import os as _os
    if isinstance(path, (str, bytes, _os.PathLike)):
        d = _os.path.dirname(_os.path.abspath(_os.fsdecode(path)))
        if d:
            _os.makedirs(d, exist_ok=True)
    return path


# ══════════════════════════════════════════════════════════════════════════════
#  GENOTIPO
# ══════════════════════════════════════════════════════════════════════════════

CURVE_FLAGS = {
    'density':            '--mt-density',
    'harmony_complexity': '--mt-harmony-complexity',
    'register':           '--mt-register',
    'swing':              '--mt-swing',
    'tension':            '--mt-tension',
}
CURVE_NAMES = list(CURVE_FLAGS)
MIX_MODES = ['auto', 'rhythm_melody', 'harmony_melody', 'full_blend', 'emotion']
ACC_STYLES = [None, 'alberti', 'arpeggio', 'block', 'waltz']
ROLE_GENES = ['mode', 'emotion_src', 'form_src',
              'src_rhythm', 'src_melody', 'src_harmony', 'acc_style']


def curve_to_spec(points):
    """[[bar, val], ...] → "bar:val, bar:val" (formato --mt-*)."""
    return ', '.join(f"{int(b)}:{float(v):.3f}" for b, v in points)


def _template_curve(name, n_bars, rng):
    """Curva de control por plantilla (valores 0-1) con jitter."""
    last = max(1, n_bars - 1)
    q = lambda f: int(round(f * last))
    shapes = {
        'arch':        [(0, .25), (q(.5), .9), (last, .25)],
        'crescendo':   [(0, .1), (last, .95)],
        'decrescendo': [(0, .95), (last, .1)],
        'late_climax': [(0, .2), (q(.6), .45), (q(.85), .95), (last, .3)],
        'wave':        [(0, .3), (q(.25), .85), (q(.5), .3), (q(.75), .85), (last, .3)],
        'plateau':     [(0, .2), (q(.2), .7), (q(.8), .7), (last, .2)],
    }
    pts = shapes[rng.choice(list(shapes))]
    out = [[b, float(np.clip(v + rng.gauss(0, 0.07), 0.0, 1.0))] for b, v in pts]
    return out


def _normalize_points(points, n_bars):
    """Ordena, recorta barras al rango, elimina duplicados de compás."""
    seen = {}
    for b, v in points:
        b = int(max(0, min(n_bars - 1, round(b))))
        seen[b] = float(np.clip(v, 0.0, 1.0))
    return [[b, seen[b]] for b in sorted(seen)] or [[0, 0.5]]


class Individual:
    """
    Un individuo: un GENOTIPO completo para el mezclador.

    genes = {
      mode, seed, tempo, key (str|None), surprise, rhythm_strength,
      emotion_src, form_src, src_rhythm, src_melody, src_harmony, acc_style,
      curves: {density|harmony_complexity|register|swing|tension: [[bar,val],…]|None}
    }
    El mismo genotipo produce siempre el mismo MIDI (la semilla es un gen).
    """
    def __init__(self, genes, origin='random'):
        self.genes = genes
        self.origin = origin
        self.generation = 0
        # resultados de evaluación
        self.raw = 0.0          # score_candidate sobre la salida completa
        self.motif = 0.0        # bonus motívico
        self.penalty = 0.0      # penalización de clones (dependiente de la población)
        self.fitness = 0.0      # raw + motif - penalty (guía la selección)
        self.midi_path = None
        self.features = None

    def key(self):
        return hashlib.md5(json.dumps(self.genes, sort_keys=True,
                                      default=float).encode()).hexdigest()[:10]

    @property
    def quality(self):
        """Calidad intrínseca (sin penalización dependiente de la población)."""
        return self.raw + self.motif

    def clone(self):
        c = Individual(copy.deepcopy(self.genes), self.origin)
        c.generation = self.generation
        c.raw, c.motif, c.penalty, c.fitness = self.raw, self.motif, self.penalty, self.fitness
        c.midi_path, c.features = self.midi_path, self.features
        return c


# ══════════════════════════════════════════════════════════════════════════════
#  OPERADORES GENÉTICOS (todos actúan sobre genes que llegan al mezclador)
# ══════════════════════════════════════════════════════════════════════════════

def crossover_roles(a, b, rng=random):
    """[X1] Cruce uniforme de roles de fuente, modo y estilo de acompañamiento."""
    child = copy.deepcopy(a)
    for g in ROLE_GENES:
        if rng.random() < 0.5:
            child[g] = copy.deepcopy(b[g])
    return child


def crossover_curves(a, b, n_bars, rng=random):
    """[X2] Cruce de curvas: por curva, un padre o empalme por compás."""
    child = copy.deepcopy(a)
    for name in CURVE_NAMES:
        ca, cb = a['curves'].get(name), b['curves'].get(name)
        if ca is None and cb is None:
            continue
        if ca is None or cb is None:
            child['curves'][name] = copy.deepcopy(ca if cb is None else cb) \
                if rng.random() < 0.5 else None
            continue
        if n_bars >= 4 and rng.random() < 0.5:
            cp = rng.randint(1, n_bars - 2)
            pts = [p for p in ca if p[0] < cp] + [p for p in cb if p[0] >= cp]
            child['curves'][name] = _normalize_points(pts, n_bars)
        else:
            child['curves'][name] = copy.deepcopy(ca if rng.random() < 0.5 else cb)
    return child


def crossover_scalars(a, b, rng=random):
    """[X3] Cruce aritmético de tempo, sorpresa y fuerza rítmica."""
    child = copy.deepcopy(a)
    alpha = rng.uniform(0.3, 0.7)
    for g in ('tempo', 'surprise', 'rhythm_strength'):
        child[g] = alpha * a[g] + (1 - alpha) * b[g]
    if rng.random() < 0.5:
        child['key'] = b['key']
    return child


def mutate_curve(genes, n_bars, rng=random):
    """[M1] Perturba valores y posiciones de una curva existente (o crea una)."""
    g = copy.deepcopy(genes)
    name = rng.choice([n for n in CURVE_NAMES if n != 'tension'])
    pts = g['curves'].get(name)
    if not pts:
        g['curves'][name] = _template_curve(name, n_bars, rng)
        return g
    new = []
    for b, v in pts:
        v = v + rng.gauss(0, 0.12)
        if rng.random() < 0.3:
            b = b + rng.choice([-2, -1, 1, 2])
        new.append([b, v])
    g['curves'][name] = _normalize_points(new, n_bars)
    return g


def mutate_scalars(genes, rng=random):
    """[M2] Perturbación gaussiana de sorpresa y fuerza rítmica."""
    g = copy.deepcopy(genes)
    g['surprise'] = float(np.clip(g['surprise'] + rng.gauss(0, 0.05), 0.0, 0.4))
    g['rhythm_strength'] = float(np.clip(g['rhythm_strength'] + rng.gauss(0, 0.2), 0.2, 1.5))
    return g


def mutate_tempo(genes, delta_range=(5, 15), rng=random):
    """[M3] Mutación de tempo: ±delta BPM."""
    g = copy.deepcopy(genes)
    delta = rng.randint(*delta_range) * rng.choice([-1, 1])
    g['tempo'] = float(max(60.0, min(200.0, g['tempo'] + delta)))
    return g


def key_to_arg(key_obj):
    """Key de music21 → cadena aceptada por --key (p. ej. "A minor")."""
    return f"{key_obj.tonic.name} {key_obj.mode}"


def mutate_key(genes, base_key_obj, rng=random):
    """[M4] Mutación de tonalidad: relativa o dominante de la actual."""
    g = copy.deepcopy(genes)
    try:
        cur = dna_mod.parse_key_arg(g['key']) if g['key'] else base_key_obj
        new = (dna_mod._get_relative_key(cur) if rng.random() < 0.5
               else dna_mod._get_dominant_key(cur))
        g['key'] = key_to_arg(new)
    except Exception:
        pass
    return g


def mutate_tension(genes, n_bars, rng=random):
    """[M5] Nueva curva de tensión por plantilla (arco, crescendo, ola…)."""
    g = copy.deepcopy(genes)
    g['curves']['tension'] = _template_curve('tension', n_bars, rng)
    return g


def mutate_seed_roles(genes, n_src, rng=random):
    """[M6] Re-sortea la semilla del mezclador y, a veces, reasigna roles."""
    g = copy.deepcopy(genes)
    g['seed'] = rng.randint(1, 99999)
    if n_src > 1 and rng.random() < 0.5:
        r = rng.choice(['src_rhythm', 'src_melody', 'src_harmony',
                        'emotion_src', 'form_src'])
        g[r] = rng.randrange(n_src)
    return g


# ══════════════════════════════════════════════════════════════════════════════
#  GENERACIÓN Y EVALUACIÓN
# ══════════════════════════════════════════════════════════════════════════════

def build_command(genes, out_path, mixer_script, source_paths, settings):
    """Traduce el genotipo a una invocación del mezclador."""
    cmd = [sys.executable, mixer_script] + list(source_paths)
    cmd += ['--output', out_path, '--bars', str(settings['bars']),
            '--mode', genes['mode'], '--seed', str(genes['seed']),
            '--surprise', f"{genes['surprise']:.4f}",
            '--rhythm_strength', f"{genes['rhythm_strength']:.4f}",
            '--emotion_src', str(genes['emotion_src']),
            '--form_src', str(genes['form_src']),
            '--sources', (f"rhythm={genes['src_rhythm']},"
                          f"melody={genes['src_melody']},"
                          f"harmony={genes['src_harmony']}")]
    if genes.get('tempo'):
        cmd += ['--tempo', f"{genes['tempo']:.2f}"]
    if genes.get('key'):
        cmd += ['--key', genes['key']]
    if genes.get('acc_style'):
        cmd += ['--acc-style', genes['acc_style']]
    if settings.get('no_percussion'):
        cmd += ['--no-percussion']
    for name, flag in CURVE_FLAGS.items():
        pts = genes['curves'].get(name)
        if pts:
            cmd += [flag, curve_to_spec(pts)]
    return cmd


def read_notes_by_channel(midi_path):
    """MIDI → {canal: [(onset_beats, pitch, dur_beats, vel), …]} ordenado."""
    mid = mido.MidiFile(midi_path)
    tpb = mid.ticks_per_beat or 480
    out = {}
    for track in mid.tracks:
        t = 0
        pending = {}
        for msg in track:
            t += msg.time
            if msg.type == 'note_on' and msg.velocity > 0:
                pending[(msg.channel, msg.note)] = (t / tpb, msg.velocity)
            elif msg.type == 'note_off' or (msg.type == 'note_on' and msg.velocity == 0):
                k = (msg.channel, msg.note)
                if k in pending:
                    onset, vel = pending.pop(k)
                    dur = max(0.25, t / tpb - onset)
                    out.setdefault(msg.channel, []).append((onset, msg.note, dur, vel))
    for ch in out:
        out[ch].sort()
    return out


def output_features(chans, n_bars, beats_per_bar=4.0):
    """Huella de la salida para medir similitud entre individuos."""
    pitched = [n for ch, ns in chans.items() if ch != 9 for n in ns]
    pc = np.zeros(12)
    for _, p, _, _ in pitched:
        pc[p % 12] += 1
    mel = chans.get(0, [])
    iv = np.zeros(25)
    for (_, p1, _, _), (_, p2, _, _) in zip(mel, mel[1:]):
        iv[int(np.clip(p2 - p1, -12, 12)) + 12] += 1
    pos = np.zeros(16)
    dens = np.zeros(max(1, n_bars))
    for onset, _, _, _ in pitched:
        pos[int((onset % beats_per_bar) / beats_per_bar * 16) % 16] += 1
        b = int(onset // beats_per_bar)
        if b < len(dens):
            dens[b] += 1

    def nz(x):
        n = np.linalg.norm(x)
        return x / n if n > 0 else x
    return np.concatenate([nz(pc), nz(iv), nz(pos), nz(dens)])


def feature_similarity(fa, fb):
    """Coseno entre huellas (cada bloque ya está normalizado; 4 bloques)."""
    if fa is None or fb is None:
        return 0.0
    n = np.linalg.norm(fa) * np.linalg.norm(fb)
    return float(np.dot(fa, fb) / n) if n > 0 else 0.0


def source_motifs(source_dnas, n=3):
    """Primeros n intervalos del motivo de cada fuente (invariante a transposición)."""
    motifs = []
    for d in source_dnas:
        mi = [int(x) for x in (getattr(d, 'motif_intervals', None) or [])]
        if len(mi) >= n:
            motifs.append(tuple(mi[:n]))
    return motifs


def motif_presence(melody_notes, motifs):
    """Nº de apariciones (exactas por intervalos) de los motivos fuente."""
    if not motifs or len(melody_notes) < 4:
        return 0
    ivs = [b[1] - a[1] for a, b in zip(melody_notes, melody_notes[1:])]
    n = len(motifs[0])
    hits = 0
    ms = set(motifs)
    for i in range(len(ivs) - n + 1):
        if tuple(ivs[i:i + n]) in ms:
            hits += 1
    return hits


def score_output(midi_path, key_obj, motifs, n_bars, motif_weight):
    """Fitness de la salida completa. Devuelve (raw, motif_bonus, features)."""
    try:
        chans = read_notes_by_channel(midi_path)
    except Exception:
        return 0.0, 0.0, None
    mel = chans.get(0, [])
    if not mel:
        return 0.0, 0.0, None
    acc = [n for ch in (1, 2, 3) for n in chans.get(ch, [])]
    try:
        raw = float(dna_mod.score_candidate(mel, acc, key_obj))
    except Exception:
        raw = 0.0
    bonus = motif_weight * min(1.0, motif_presence(mel, motifs) / 3.0)
    return raw, float(bonus), output_features(chans, n_bars)


def evaluate_genes(ind, output_dir, mixer_script, source_paths, settings,
                   key_obj, motifs, verbose=False):
    """Genera el MIDI del individuo con el mezclador y lo puntúa."""
    out_path = os.path.join(output_dir, f"gen{ind.generation:02d}_{ind.key()}.mid")
    cmd = build_command(ind.genes, out_path, mixer_script, source_paths, settings)
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except Exception as e:
        if verbose:
            print(f"    ⚠ Excepción en generación: {e}")
        return dict(raw=0.0, motif=0.0, path=None, features=None)
    if res.returncode != 0 or not os.path.exists(out_path):
        if verbose:
            print(f"    ⚠ Error en generación: {res.stderr[-300:]}")
        return dict(raw=0.0, motif=0.0, path=None, features=None)
    ck = dna_mod.parse_key_arg(ind.genes['key']) if ind.genes.get('key') else key_obj
    raw, motif, feat = score_output(out_path, ck or key_obj, motifs,
                                    settings['bars'], settings['motif_weight'])
    return dict(raw=raw, motif=motif, path=out_path, features=feat)


# ══════════════════════════════════════════════════════════════════════════════
#  EVOLUCIÓN
# ══════════════════════════════════════════════════════════════════════════════

def base_genes(source_dnas, args_mode, n_bars, seed):
    n = len(source_dnas)
    return {
        'mode': args_mode,
        'seed': int(seed),
        'tempo': float(source_dnas[0].tempo_bpm or 120.0),
        'key': None,
        'surprise': 0.08,
        'rhythm_strength': 1.0,
        'emotion_src': 0,
        'form_src': 0,
        'src_rhythm': 0,
        'src_melody': 1 if n > 1 else 0,
        'src_harmony': 0,
        'acc_style': None,
        'curves': {name: None for name in CURVE_NAMES},
    }


class GeneticEvolver:
    def __init__(self, source_dnas, source_paths, base, output_dir,
                 mixer_script, settings, population_size=10, elite_size=2,
                 mutation_rate=0.3, crossover_rate=0.6,
                 n_generations=5, top_n=3, workers=1, clone_weight=0.10,
                 verbose=False):
        self.source_dnas   = source_dnas
        self.source_paths  = source_paths
        self.base          = base
        self.output_dir    = output_dir
        self.mixer_script  = mixer_script
        self.settings      = settings
        self.pop_size      = population_size
        self.elite_size    = min(elite_size, population_size)
        self.mut_rate      = mutation_rate
        self.cross_rate    = crossover_rate
        self.n_gen         = n_generations
        self.top_n         = top_n
        self.workers       = max(1, workers)
        self.clone_weight  = clone_weight
        self.verbose       = verbose
        self.n_src         = len(source_dnas)
        self.n_bars        = settings['bars']
        self.key_obj       = source_dnas[0].key_obj
        self.motifs        = source_motifs(source_dnas)
        self.history       = []     # (generation, raw_list)
        self.cache         = {}     # genotipo → resultado de evaluación
        self.archive       = {}     # genotipo → Individual (mejor registro)
        self.baseline      = None
        os.makedirs(output_dir, exist_ok=True)

    # ── Población inicial ─────────────────────────────────────────────────────

    def _random_genes(self):
        g = copy.deepcopy(self.base)
        rng = random
        g['seed'] = rng.randint(1, 99999)
        if rng.random() < 0.5:
            g['mode'] = rng.choice(sorted(set(MIX_MODES + [self.base['mode']])))
        for r in ('src_rhythm', 'src_melody', 'src_harmony', 'emotion_src', 'form_src'):
            g[r] = rng.randrange(self.n_src)
        g['acc_style'] = rng.choice(ACC_STYLES)
        g['tempo'] = float(np.clip(self.base['tempo'] + rng.gauss(0, 12), 60, 200))
        g['surprise'] = float(np.clip(rng.gauss(0.08, 0.05), 0.0, 0.4))
        g['rhythm_strength'] = float(np.clip(rng.gauss(1.0, 0.25), 0.2, 1.5))
        for name in CURVE_NAMES:
            if rng.random() < 0.6:
                g['curves'][name] = _template_curve(name, self.n_bars, rng)
        if rng.random() < 0.3:
            g = mutate_key(g, self.key_obj)
        return g

    def _seed_population(self):
        """El primer individuo es el base (sin evolucionar): sirve de referencia."""
        pop = [Individual(copy.deepcopy(self.base), origin='base')]
        seen = {pop[0].key()}
        while len(pop) < self.pop_size:
            ind = Individual(self._random_genes(), origin='random')
            if ind.key() not in seen:
                seen.add(ind.key())
                pop.append(ind)
        return pop

    # ── Operadores compuestos ─────────────────────────────────────────────────

    def _crossover(self, pa, pb):
        g = copy.deepcopy(pa.genes)
        if random.random() < self.cross_rate:
            g = crossover_roles(g, pb.genes)
        if random.random() < self.cross_rate:
            g = crossover_curves(g, pb.genes, self.n_bars)
        if random.random() < self.cross_rate:
            g = crossover_scalars(g, pb.genes)
        return g

    def _mutate(self, genes, force=False):
        r = self.mut_rate
        g = genes
        changed = False
        ops = [
            (r,        lambda x: mutate_curve(x, self.n_bars)),
            (r,        mutate_scalars),
            (r * 0.5,  mutate_tempo),
            (r * 0.4,  lambda x: mutate_key(x, self.key_obj)),
            (r * 0.5,  lambda x: mutate_tension(x, self.n_bars)),
            (r * 0.4,  lambda x: mutate_seed_roles(x, self.n_src)),
        ]
        for p, op in ops:
            if random.random() < p:
                g = op(g)
                changed = True
        if force and not changed:
            g = mutate_seed_roles(g, self.n_src)
        return g

    # ── Selección ─────────────────────────────────────────────────────────────

    @staticmethod
    def _tournament_select(population, k=3):
        cands = random.sample(population, min(k, len(population)))
        return max(cands, key=lambda ind: ind.fitness)

    # ── Evaluación ────────────────────────────────────────────────────────────

    def _evaluate_population(self, population, generation):
        """Evalúa solo los genotipos nuevos (caché), en paralelo."""
        todo = {}
        for ind in population:
            ind.generation = generation if ind.key() not in self.cache else ind.generation
            if ind.key() not in self.cache and ind.key() not in todo:
                todo[ind.key()] = ind
        print(f"  Evaluando {len(todo)} genotipos nuevos de {len(population)} "
              f"(gen {generation}, {self.workers} en paralelo)…")
        if todo:
            def work(ind):
                return ind.key(), evaluate_genes(
                    ind, self.output_dir, self.mixer_script, self.source_paths,
                    self.settings, self.key_obj, self.motifs, self.verbose)
            with ThreadPoolExecutor(max_workers=self.workers) as ex:
                for k, res in ex.map(work, list(todo.values())):
                    self.cache[k] = res
        for ind in population:
            res = self.cache[ind.key()]
            ind.raw, ind.motif = res['raw'], res['motif']
            ind.midi_path, ind.features = res['path'], res['features']
        self._apply_clone_penalty(population)
        for ind in population:
            self._archive(ind)

    def _apply_clone_penalty(self, population):
        """Fitness sharing: penaliza parecido (>0.92) con un individuo mejor."""
        order = sorted(population, key=lambda i: i.quality, reverse=True)
        for i, ind in enumerate(order):
            sim = max((feature_similarity(ind.features, o.features)
                       for o in order[:i]), default=0.0)
            ind.penalty = self.clone_weight * float(np.clip((sim - 0.92) / 0.08, 0.0, 1.0))
            ind.fitness = ind.quality - ind.penalty if ind.midi_path else 0.0

    def _archive(self, ind):
        if ind.midi_path and os.path.exists(ind.midi_path):
            prev = self.archive.get(ind.key())
            if prev is None or ind.quality > prev.quality:
                self.archive[ind.key()] = ind.clone()

    # ── Bucle principal ───────────────────────────────────────────────────────

    def run(self):
        print("\n" + "═" * 65)
        print("  EVOLVER v2.0  —  Evolución genética de parámetros de mezcla")
        print("═" * 65)
        print(f"  Fuentes      : {self.n_src} MIDIs")
        print(f"  Población    : {self.pop_size}  |  Generaciones: {self.n_gen}")
        print(f"  Élite        : {self.elite_size}  |  Mut.rate: {self.mut_rate:.2f}  |  Cross.rate: {self.cross_rate:.2f}")
        print(f"  Compases     : {self.n_bars}  |  Motivos fuente: {len(self.motifs)}")
        print(f"  Directorio   : {self.output_dir}")

        population = self._seed_population()
        self._evaluate_population(population, generation=0)
        self.baseline = next(i for i in population if i.origin == 'base').clone()
        population.sort(key=lambda i: i.fitness, reverse=True)
        raws = [i.quality for i in population]
        self.history.append((0, raws))
        print(f"\n  Gen 0: mejor={max(raws):.3f}  media={np.mean(raws):.3f}  "
              f"(base sin evolucionar: {self.baseline.quality:.3f})")

        for gen in range(1, self.n_gen + 1):
            print(f"\n  ─── Generación {gen}/{self.n_gen} ───")
            elite = [i.clone() for i in population[:self.elite_size]]
            new_pop = list(elite)
            seen = {i.key() for i in new_pop}
            tries = 0
            while len(new_pop) < self.pop_size:
                pa = self._tournament_select(population)
                pb = self._tournament_select(population)
                g = self._mutate(self._crossover(pa, pb), force=tries > 20)
                child = Individual(g, origin=f"gen{gen}")
                child.generation = gen
                tries += 1
                if child.key() in seen and tries < 200:
                    continue
                seen.add(child.key())
                new_pop.append(child)
            self._evaluate_population(new_pop, gen)
            new_pop.sort(key=lambda i: i.fitness, reverse=True)
            population = new_pop
            raws = [i.quality for i in population]
            self.history.append((gen, raws))
            print(f"  Gen {gen}: mejor={max(raws):.3f}  media={np.mean(raws):.3f}  "
                  f"min={min(raws):.3f}")
        return population

    # ── Resultados ────────────────────────────────────────────────────────────

    def top_individuals(self, n, max_sim=0.97):
        """Mejores por calidad intrínseca, saltando casi-duplicados sonoros."""
        chosen = []
        for ind in sorted(self.archive.values(), key=lambda i: i.quality, reverse=True):
            if all(feature_similarity(ind.features, c.features) < max_sim for c in chosen):
                chosen.append(ind)
            if len(chosen) >= n:
                break
        return chosen


# ══════════════════════════════════════════════════════════════════════════════
#  EXPORTACIÓN DE RESULTADOS
# ══════════════════════════════════════════════════════════════════════════════

def export_top_results(evolver, top_n, output_dir):
    """Copia los mejores MIDIs a la carpeta de salida con nombre descriptivo."""
    top = evolver.top_individuals(top_n)
    exported = []
    print(f"\n  ═══ TOP {top_n} RESULTADOS ═══")
    for rank, ind in enumerate(top, 1):
        dest = os.path.join(output_dir, f"evolved_top{rank:02d}_fit{ind.quality:.3f}.mid")
        shutil.copy2(ind.midi_path, _ensure_parent(dest))
        exported.append(dest)
        g = ind.genes
        print(f"  #{rank}  fitness={ind.quality:.4f} (score {ind.raw:.3f} + motivo {ind.motif:.3f})  gen={ind.generation}")
        print(f"       modo={g['mode']}  tempo={g['tempo']:.0f}  key={g['key'] or 'fuente'}  "
              f"seed={g['seed']}  roles r/m/h={g['src_rhythm']}/{g['src_melody']}/{g['src_harmony']}")
        print(f"       → {dest}")
    if evolver.baseline is not None and top:
        b, best = evolver.baseline.quality, top[0].quality
        print(f"\n  Base sin evolucionar: {b:.4f}  |  mejor evolucionado: {best:.4f}  "
              f"(Δ = {best - b:+.4f})")
    return exported


def save_evolution_report(evolver, output_dir):
    """Guarda un JSON con el historial y los genotipos de los mejores."""
    top = evolver.top_individuals(evolver.top_n)
    report = {
        'generations': evolver.n_gen,
        'population_size': evolver.pop_size,
        'elite_size': evolver.elite_size,
        'mutation_rate': evolver.mut_rate,
        'crossover_rate': evolver.cross_rate,
        'baseline_fitness': evolver.baseline.quality if evolver.baseline else None,
        'history': [
            {'generation': g, 'max_fitness': max(fs), 'mean_fitness': float(np.mean(fs))}
            for g, fs in evolver.history
        ],
        'top_results': [
            {'rank': i + 1, 'fitness': ind.quality, 'score': ind.raw,
             'motif_bonus': ind.motif, 'generation': ind.generation,
             'midi': ind.midi_path,
             'genes': {**{k: v for k, v in ind.genes.items() if k != 'curves'},
                       'curves': {n: (curve_to_spec(p) if p else None)
                                  for n, p in ind.genes['curves'].items()}}}
            for i, ind in enumerate(top)
        ],
    }
    rpt_path = os.path.join(output_dir, 'evolution_report.json')
    with open(_ensure_parent(rpt_path), 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False, default=float)
    print(f"\n  → Informe guardado: {rpt_path}")
    return rpt_path


def play_top_results(midi_paths, play_seconds=10):
    """Reproduce los mejores MIDIs usando pygame."""
    try:
        import pygame
        pygame.init()
        pygame.mixer.init()
        for path in midi_paths:
            if not os.path.exists(path):
                continue
            print(f"\n  ▶ Reproduciendo: {os.path.basename(path)}")
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
            t0 = time.time()
            while pygame.mixer.music.get_busy():
                time.sleep(0.1)
                if time.time() - t0 >= play_seconds:
                    pygame.mixer.music.stop()
                    break
        pygame.quit()
    except Exception as e:
        print(f"  ⚠ No se pudo reproducir: {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description='EVOLVER — Evolución genética de parámetros de mezcla MIDI',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('inputs', nargs='+', help='MIDIs fuente (genes)')
    parser.add_argument('--generations',   type=int,   default=5,   help='Número de generaciones (default: 5)')
    parser.add_argument('--population',    type=int,   default=10,  help='Tamaño de la población (default: 10)')
    parser.add_argument('--elite',         type=int,   default=2,   help='Individuos de élite (default: 2)')
    parser.add_argument('--mutation-rate', type=float, default=0.3, help='Tasa de mutación 0-1 (default: 0.3)')
    parser.add_argument('--crossover-rate',type=float, default=0.6, help='Tasa de cruce 0-1 (default: 0.6)')
    parser.add_argument('--bars',          type=int,   default=16,  help='Compases por individuo (default: 16)')
    parser.add_argument('--mode',          default='auto',
                        choices=['auto','rhythm_melody','harmony_melody','full_blend',
                                 'custom','mosaic','energy','emotion'],
                        help='Modo de mezcla (default: auto)')
    parser.add_argument('--output-dir',    default='./evolver_out', help='Carpeta de salida')
    parser.add_argument('--save-all',      action='store_true',     help='Guardar todos los individuos')
    parser.add_argument('--top',           type=int,   default=3,   help='Mejores a exportar (default: 3)')
    parser.add_argument('--listen',        action='store_true',     help='Reproducir los mejores al final')
    parser.add_argument('--play-seconds',  type=int,   default=10,  help='Segundos de reproducción (default: 10)')
    parser.add_argument('--seed',          type=int,   default=42,  help='Semilla aleatoria (default: 42)')
    parser.add_argument('--workers',       type=int,   default=0,   help='Mezclas en paralelo (0 = automático)')
    parser.add_argument('--clone-penalty', type=float, default=0.10, help='Peso de la penalización de clones (default: 0.10)')
    parser.add_argument('--motif-bonus',   type=float, default=0.08, help='Peso del bonus motívico (default: 0.08)')
    parser.add_argument('--verbose',       action='store_true',     help='Informe detallado')
    parser.add_argument('--no-percussion', action='store_true',     help='No generar pista de percusión')
    parser.add_argument('--mixer',         default=None,
                        help='Ruta al script midi_dna_unified.py (default: detecta automáticamente)')
    args = parser.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)

    # Localizar midi_dna_unified.py
    mixer_script = args.mixer
    if not mixer_script:
        candidates = [
            os.path.join(os.path.dirname(os.path.abspath(__file__)), 'midi_dna_unified.py'),
            'midi_dna_unified.py',
        ]
        for c in candidates:
            if os.path.exists(c):
                mixer_script = c
                break
    if not mixer_script or not os.path.exists(mixer_script):
        print("ERROR: No se encontró midi_dna_unified.py. Usa --mixer para especificar la ruta.")
        sys.exit(1)

    # Validar ficheros de entrada
    midi_paths = [p for p in args.inputs if os.path.exists(p)]
    if not midi_paths:
        print("ERROR: No se encontraron ficheros MIDI válidos.")
        sys.exit(1)

    # Extraer ADN de las fuentes (tonalidad, tempo, motivo). Los índices de
    # rol del genotipo se refieren a las fuentes válidas, en este orden.
    print(f"\nExtrayendo ADN de {len(midi_paths)} fuente(s)…")
    source_dnas, source_paths = [], []
    for path in midi_paths:
        print(f"  ▶ {os.path.basename(path)}")
        dna = dna_mod.UnifiedDNA(path)
        if dna.extract(verbose=args.verbose):
            source_dnas.append(dna)
            source_paths.append(path)
        else:
            print(f"    ⚠ No se pudo extraer ADN de {path}")

    if not source_dnas:
        print("ERROR: No se pudo extraer ADN de ningún fichero.")
        sys.exit(1)
    print(f"  ✓ {len(source_dnas)} ADNs extraídos")

    settings = {
        'bars': args.bars,
        'no_percussion': args.no_percussion,
        'motif_weight': args.motif_bonus,
    }
    workers = args.workers or min(4, os.cpu_count() or 1)

    evolver = GeneticEvolver(
        source_dnas    = source_dnas,
        source_paths   = source_paths,
        base           = base_genes(source_dnas, args.mode, args.bars, args.seed),
        output_dir     = args.output_dir,
        mixer_script   = mixer_script,
        settings       = settings,
        population_size= args.population,
        elite_size     = args.elite,
        mutation_rate  = args.mutation_rate,
        crossover_rate = args.crossover_rate,
        n_generations  = args.generations,
        top_n          = args.top,
        workers        = workers,
        clone_weight   = args.clone_penalty,
        verbose        = args.verbose,
    )

    evolver.run()

    exported = export_top_results(evolver, args.top, args.output_dir)
    save_evolution_report(evolver, args.output_dir)

    # Limpiar MIDIs intermedios si no se pidió guardar todos
    if not args.save_all:
        for fname in os.listdir(args.output_dir):
            if fname.startswith('gen') and fname.endswith('.mid'):
                try:
                    os.remove(os.path.join(args.output_dir, fname))
                except Exception:
                    pass

    print(f"\n  ✓ Evolución completa. {len(exported)} MIDIs en: {args.output_dir}")

    if args.listen and exported:
        print("\n  ▶ Reproduciendo los mejores resultados…")
        play_top_results(exported, args.play_seconds)


if __name__ == '__main__':
    main()
