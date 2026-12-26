r"""
style_transfer.py — Style Transfer: transferencia de estilo: aplica el ADN de
un MIDI a otro
(versión 2.0).

v2.0 — motor por defecto «notes»: transforma las notas existentes en vez de
  regenerar la pieza. --preserve, --blend-melody, --stretch-melody, --bars,
  --candidates, --no-percussion y --export-fingerprint solo actúan con
  --engine dna.

v1.1 — correcciones de la preservación melódica:
  · contour: el redondeo a escala ya no se acumula (antes cada paso se
    ajustaba sobre la nota ya ajustada y la línea derivaba); el contorno se
    construye sobre la altura ideal y se ajusta nota a nota, plegando por
    octavas (no recortando) al rango 52-84.
  · mezcla --blend-melody: se mezcla por COMPASES (elige el compás preservado o
    el generado en la proporción pedida) en vez de promediar alturas de dos
    melodías sin relación por posición de índice, lo que daba un punto medio
    que no era ninguna de las dos.
  · la melodía de contenido ya no se estira/encoge al nº de compases de salida
    (alteraba su ritmo sin avisar): se trunca o se repite. --stretch-melody
    restaura el reescalado.

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Dado un MIDI de «contenido» (tu idea melódica) y un MIDI de «estilo»,
preserva la esencia melódica del primero mientras aplica el ADN rítmico,
armónico, emocional y de textura del segundo. Es un «filtro de estilo»
musical que mantiene tu voz creativa.

DIMENSIONES DE TRANSFERENCIA (controlables individualmente):
[R] Ritmo/Groove     — patrón rítmico y timing humanizado del estilo
[H] Armonía          — progresión armónica y complejidad del estilo
[E] Emoción          — curvas de tensión/arousal/valencia del estilo
[T] Timbre/Textura   — estilo de acompañamiento (alberti/arpeggio/bloque)
[D] Dinámica         — envolvente de velocidades del estilo
[K] Tonalidad        — transponer contenido a la tonalidad del estilo

ESTRATEGIAS DE PRESERVACIÓN MELÓDICA:
[P1] Preservar contorno: mantiene las subidas/bajadas del original
[P2] Preservar intervalos: mantiene los saltos exactos
[P3] Preservar motivo: extrae y re-siembra el motivo del contenido
[P4] Pitch-snapping: ajusta notas a la escala del estilo

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  --engine E         notes (default): transforma las notas del contenido según
                     la diferencia de perfil con el estilo; con el mismo MIDI
                     como contenido y estilo la salida no cambia.
                     dna: regenera la pieza a partir del ADN (comportamiento
                     de la v1; no preserva las notas).
  --strength F       Intensidad global de transferencia 0-1 (default: 0.7).
                     En notes, tónica, modo y textura se aplican si F ≥ 0.5.
  --transfer DIMS    Dimensiones a transferir (default: todas)
                     rhythm harmony emotion texture dynamics key
  --no-KEY-transfer  Atajo para desactivar dimensiones individuales
  --preserve STRATS  Estrategias de preservación melódica (default: todas)
                     contour intervals motif scale
  --blend-melody F   Mezcla melodía original vs generada 0-1 (default: 0.5)
  --stretch-melody   Estira la melodía de contenido a --bars (por defecto se trunca/repite)
  --bars N           Compases de salida (default: auto desde contenido)
  --candidates N     Candidatos a evaluar (default: 3)
  --output FILE      Fichero de salida (default: transfer_out.mid)
  --export-fingerprint  Exportar fingerprint del resultado
  --seed N           Semilla (default: 42)
  --verbose          Informe detallado

── Otras opciones del parser ──
  --no-rhythm                 No transferir ritmo
  --no-harmony                No transferir armonía
  --no-emotion                No transferir emoción
  --no-texture                No transferir textura
  --no-dynamics               No transferir dinámica
  --no-percussion             No generar pista de percusión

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
content              file  io=in ext=mid required  # MIDI de contenido (tu idea melódica)
style                file  io=in ext=mid required  # MIDI de estilo (el ADN a transferir)
--engine             enum  default=notes values=notes|dna  # notes: transforma las notas; dna: regenera
--strength           float default=0.7 min=0 max=1 typical=0..1  # Intensidad global de…
--transfer           list  of=enum values=rhythm|harmony|emotion|texture|dynamics|key
--no-rhythm          bool  default=false  # No transferir ritmo
--no-harmony         bool  default=false  # No transferir armonía
--no-emotion         bool  default=false  # No transferir emoción
--no-texture         bool  default=false  # No transferir textura
--no-dynamics        bool  default=false  # No transferir dinámica
--no-key             bool  default=false  # No transferir tonalidad
--preserve           list  of=enum values=contour|intervals|motif|scale  # Estrategias de…
--blend-melody       float default=0.5 min=0 max=1  # Mezcla melodía original vs generada 0-1
--stretch-melody     bool  default=false  # Reescala la melodía de contenido al nº de compases (altera su ritmo)
--bars               int   min=0 unit=compases  # Compases de salida
--candidates         int   default=3 min=0  # Candidatos a evaluar
--output             file  default=transfer_out.mid io=out ext=mid
--export-fingerprint bool  default=false
--no-percussion      bool  default=false  # No generar pista de percusión
--seed               int   default=42
--verbose            bool  default=false
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python style_transfer.py contenido.mid estilo.mid
  python style_transfer.py mi_melodia.mid bach.mid --strength 0.8
  python style_transfer.py mi_melodia.mid jazz.mid --no-key
  python style_transfer.py mi_melodia.mid estilo.mid \
      --transfer rhythm harmony --preserve contour motif
  python style_transfer.py mi_melodia.mid estilo.mid \
      --strength 0.5 --blend-melody 0.6 --bars 32
  python style_transfer.py mi_melodia.mid estilo.mid --verbose

── Más modos ──

  # --export-fingerprint
  python style_transfer.py entrada.mid entrada.mid --export-fingerprint
"""

import sys
import os
import json
import argparse
import random
import copy
import math

import numpy as np
import mido

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import midi_dna_unified as dna_mod
    from midi_dna_unified import (
        UnifiedDNA, EmotionalController, FormGenerator,
        MarkovMelody, GrooveMap,
        generate_accompaniment, generate_bass, generate_counterpoint,
        generate_percussion, add_ornamentation, humanize,
        humanize_with_swing, build_midi, score_candidate,
        _snap_to_scale, _get_scale_midi, _get_scale_pcs,
        _get_relative_key, _get_dominant_key,
        _quarter_to_ticks, INSTRUMENT_RANGES,
    )
    from music21 import pitch as m21pitch, key as m21key
except ImportError as e:
    print(f"ERROR: {e}\nmidi_dna_unified.py no encontrado en el mismo directorio.")
    sys.exit(1)

import mido


# ══════════════════════════════════════════════════════════════════════════════
#  EXTRACCIÓN DE MELODÍA CRUDA DEL MIDI DE CONTENIDO
# ══════════════════════════════════════════════════════════════════════════════

def extract_raw_melody(midi_path, verbose=False):
    """
    Extrae la línea melódica del MIDI de contenido como lista de
    (offset_beats, pitch_midi, duration_beats, velocity).
    Devuelve también el tempo y la firma de tiempo.
    """
    try:
        mid = mido.MidiFile(midi_path)
    except Exception as e:
        raise RuntimeError(f"No se pudo abrir {midi_path}: {e}")

    tpb = mid.ticks_per_beat or 480
    tempo_us = 500_000  # 120 BPM por defecto
    ts_num, ts_den = 4, 4

    # Recopilar notas por canal
    notes_by_channel = {}
    pending = {}

    for track in mid.tracks:
        abs_ticks = 0
        for msg in track:
            abs_ticks += msg.time
            abs_beats = abs_ticks / tpb

            if msg.type == 'set_tempo':
                tempo_us = msg.tempo
            elif msg.type == 'time_signature':
                ts_num, ts_den = msg.numerator, msg.denominator

            elif msg.type == 'note_on' and msg.velocity > 0:
                pending[(msg.channel, msg.note)] = (abs_beats, msg.velocity)

            elif (msg.type == 'note_off') or (msg.type == 'note_on' and msg.velocity == 0):
                key_ = (msg.channel, msg.note)
                if key_ in pending:
                    onset, vel = pending.pop(key_)
                    dur = max(0.1, abs_beats - onset)
                    ch = msg.channel
                    if ch != 9:  # ignorar percusión
                        notes_by_channel.setdefault(ch, []).append(
                            (onset, msg.note, dur, vel))

    tempo_bpm = 60_000_000 / max(tempo_us, 1)

    if not notes_by_channel:
        raise RuntimeError(f"No se encontraron notas en {midi_path}")

    # Elegir el canal con pitch medio más alto (probable melodía)
    def _mean_pitch(notes):
        return sum(p for _, p, _, _ in notes) / len(notes) if notes else 0

    melody_ch = max(notes_by_channel.keys(), key=lambda ch: _mean_pitch(notes_by_channel[ch]))
    melody = sorted(notes_by_channel[melody_ch], key=lambda x: x[0])

    if verbose:
        print(f"    Melodía contenido: {len(melody)} notas  |  canal {melody_ch}")
        print(f"    Tempo: {tempo_bpm:.1f} BPM  |  compás: {ts_num}/{ts_den}")

    return melody, tempo_bpm, (ts_num, ts_den)


# ══════════════════════════════════════════════════════════════════════════════
#  PRESERVACIÓN MELÓDICA
# ══════════════════════════════════════════════════════════════════════════════

def _melody_contour(melody):
    """Extrae el contorno relativo (lista de intervalos) de la melodía."""
    pitches = [p for _, p, _, _ in melody]
    return [pitches[i+1] - pitches[i] for i in range(len(pitches) - 1)]


def preserve_contour(original_melody, style_key, register_offset=0):
    """
    [P1] Reconstruye la melodía con el contorno original pero en la
    tonalidad y registro del estilo.
    v1.1: se construye la línea IDEAL (suma de intervalos, sin redondear) y
    cada nota se ajusta a la escala por separado: el error de ajuste ya no se
    acumula. El rango 52-84 se respeta plegando la línea entera por octavas
    (antes se recortaba nota a nota, aplastando el contorno).
    """
    if not original_melody:
        return original_melody
    contour = _melody_contour(original_melody)
    if not contour:
        return original_melody

    tonic_pc = m21pitch.Pitch(style_key.tonic.name).pitchClass
    start = tonic_pc + 60 + register_offset

    ideal = [start]
    for step in contour:
        ideal.append(ideal[-1] + step)
    # centrar por octavas: la media de la línea cerca de 68 (centro de 52-84)
    shift = 12 * round((68 - sum(ideal) / len(ideal)) / 12)
    ideal = [x + shift for x in ideal]
    # si aún excede el rango, se desplaza la línea completa por octavas
    while max(ideal) > 84 and min(ideal) - 12 >= 52:
        ideal = [x - 12 for x in ideal]
    while min(ideal) < 52 and max(ideal) + 12 <= 84:
        ideal = [x + 12 for x in ideal]

    offsets = [o for o, _, _, _ in original_melody]
    durs    = [d for _, _, d, _ in original_melody]
    vels    = [v for _, _, _, v in original_melody]
    return [(offsets[i], max(40, min(96, _snap_to_scale(int(round(ideal[i])), style_key))),
             durs[i], vels[i])
            for i in range(min(len(ideal), len(offsets)))]


def preserve_intervals(original_melody, style_key):
    """
    [P2] Mantiene los intervalos exactos pero ajusta la nota inicial
    a la escala del estilo.
    """
    if not original_melody:
        return original_melody
    start_pitch = original_melody[0][1]
    snapped_start = _snap_to_scale(start_pitch, style_key)
    shift = snapped_start - start_pitch

    return [
        (o, max(40, min(96, p + shift)), d, v)
        for o, p, d, v in original_melody
    ]


def preserve_motif(original_melody, generated_melody, style_key, n_motif=6):
    """
    [P3] Extrae el motivo principal del contenido (primeras n_motif notas)
    y lo siembra al inicio de la melodía generada.
    """
    if not original_melody or not generated_melody or len(original_melody) < 2:
        return generated_melody

    # Extraer motivo del original (intervalos relativos)
    motif_intervals = []
    orig_pitches = [p for _, p, _, _ in original_melody[:n_motif + 1]]
    for i in range(min(n_motif, len(orig_pitches) - 1)):
        motif_intervals.append(orig_pitches[i+1] - orig_pitches[i])

    if not motif_intervals:
        return generated_melody

    # Reconstruir el motivo desde la primera nota de la melodía generada
    start = generated_melody[0][1]
    seeded = [generated_melody[0]]
    current = start
    for i, iv in enumerate(motif_intervals):
        if i + 1 >= len(generated_melody):
            break
        current = _snap_to_scale(current + iv, style_key)
        current = max(52, min(84, current))
        o, _, d, v = generated_melody[i + 1]
        seeded.append((o, current, d, v))

    # Combinar motivo sembrado + resto de la melodía generada
    rest = list(generated_melody[len(seeded):])
    return seeded + rest


def snap_to_style_scale(melody, style_key):
    """[P4] Ajusta todas las notas a la escala del estilo."""
    return [
        (o, _snap_to_scale(p, style_key), d, v)
        for o, p, d, v in melody
    ]


# ══════════════════════════════════════════════════════════════════════════════
#  TRANSFERENCIA DE DIMENSIONES
# ══════════════════════════════════════════════════════════════════════════════

def blend_rhythm_pattern(content_dna, style_dna, strength):
    """[R] Mezcla el patrón rítmico entre contenido y estilo."""
    pat_c = content_dna.rhythm_pattern or [[]]
    pat_s = style_dna.rhythm_pattern or [[]]
    if not pat_s:
        return pat_c
    n = max(len(pat_c), len(pat_s))
    pat_c = (pat_c * (n // max(len(pat_c), 1) + 1))[:n]
    pat_s = (pat_s * (n // max(len(pat_s), 1) + 1))[:n]
    blended = []
    for bar_c, bar_s in zip(pat_c, pat_s):
        if random.random() < strength:
            blended.append(bar_s)  # usar patrón del estilo
        else:
            blended.append(bar_c)  # mantener patrón del contenido
    return blended


def blend_harmony_prog(content_dna, style_dna, strength):
    """[H] Mezcla la progresión armónica."""
    prog_c = content_dna.harmony_prog or [('I', 2.0)]
    prog_s = style_dna.harmony_prog or [('I', 2.0)]
    if strength >= 0.9:
        return prog_s
    if strength <= 0.1:
        return prog_c
    # Mezcla compás a compás
    n = max(len(prog_c), len(prog_s))
    prog_c = (prog_c * (n // max(len(prog_c), 1) + 1))[:n]
    prog_s = (prog_s * (n // max(len(prog_s), 1) + 1))[:n]
    blended = []
    for (fc, dc), (fs, ds) in zip(prog_c, prog_s):
        if random.random() < strength:
            blended.append((fs, ds))
        else:
            blended.append((fc, dc))
    return blended


def blend_emotional_curves(content_dna, style_dna, strength):
    """[E] Mezcla las curvas emocionales."""
    def _interp(ca, cb, alpha, n):
        """Interpola dos curvas de longitud variable a n puntos."""
        def _sample(c, i, n):
            if not c:
                return 0.5
            pos = i * (len(c) - 1) / max(n - 1, 1)
            lo = int(pos)
            hi = min(lo + 1, len(c) - 1)
            t = pos - lo
            return c[lo] * (1 - t) + c[hi] * t
        return [_sample(ca, i, n) * (1 - alpha) + _sample(cb, i, n) * alpha
                for i in range(n)]

    n_bars = max(
        len(style_dna.tension_curve or [0.5]),
        len(content_dna.tension_curve or [0.5]),
        4
    )

    tc = _interp(content_dna.tension_curve, style_dna.tension_curve, strength, n_bars)
    ac = _interp(content_dna.arousal_curve, style_dna.arousal_curve, strength, n_bars)
    vc = _interp(content_dna.valence_curve, style_dna.valence_curve, strength, n_bars)
    sc = _interp(content_dna.stability_curve, style_dna.stability_curve, strength, n_bars)
    ec = _interp(content_dna.activity_curve, style_dna.activity_curve, strength, n_bars)
    return tc, ac, vc, sc, ec


def get_acc_style_from_style_dna(style_dna, strength):
    """[T] Determina el estilo de acompañamiento basándose en el DNA de estilo."""
    if strength < 0.3:
        return None  # dejar que la emoción decida
    style = getattr(style_dna, 'style', 'generic')
    swing = getattr(style_dna, 'swing', False)
    complexity = getattr(style_dna, 'harmony_complexity', 0.3)
    # Inferir estilo de acompañamiento típico
    if swing:
        return 'block'
    elif complexity > 0.6:
        return 'arpeggio'
    elif style == 'baroque':
        return 'alberti'
    elif style == 'romantic':
        return 'arpeggio'
    else:
        return None


def transpose_to_style_key(melody, content_key, style_key):
    """[K] Transpone la melodía a la tonalidad del estilo."""
    if content_key is None or style_key is None:
        return melody
    try:
        src_pc = m21pitch.Pitch(content_key.tonic.name).pitchClass
        tgt_pc = m21pitch.Pitch(style_key.tonic.name).pitchClass
        shift = (tgt_pc - src_pc)
        if shift > 6:  shift -= 12
        if shift < -6: shift += 12
        return [(o, max(40, min(96, p + shift)), d, v) for o, p, d, v in melody]
    except Exception:
        return melody


def blend_groove(content_dna, style_dna, strength):
    """[D] Devuelve el groove_map a usar: del estilo si strength > umbral."""
    if strength > 0.5 and style_dna.groove_map.trained:
        return style_dna.groove_map
    elif content_dna.groove_map.trained:
        return content_dna.groove_map
    return None


# ══════════════════════════════════════════════════════════════════════════════
#  TRANSFERENCIA COMPLETA
# ══════════════════════════════════════════════════════════════════════════════

def run_style_transfer(
    content_dna, style_dna, original_melody,
    strength=0.7, n_bars=16,
    transfer_dims=None,   # conjunto de dimensiones a transferir
    preserve_strats=None, # estrategias de preservación
    blend_melody=0.5,     # 0=todo generado, 1=todo original preservado
    candidates=3,
    seed=42,
    verbose=False,
    stretch_melody=False,
):
    """
    Motor principal de transferencia de estilo.
    Retorna (mel, acc, bass, cp, perc, target_key, tempo, time_sig)
    """
    random.seed(seed)
    np.random.seed(seed)

    ALL_DIMS     = {'rhythm', 'harmony', 'emotion', 'texture', 'dynamics', 'key'}
    ALL_PRESERVE = {'contour', 'intervals', 'motif', 'scale'}

    if transfer_dims is None:
        transfer_dims = ALL_DIMS
    if preserve_strats is None:
        preserve_strats = ALL_PRESERVE

    # ── Tonalidad objetivo ────────────────────────────────────────────────────
    target_key = style_dna.key_obj if 'key' in transfer_dims else content_dna.key_obj
    tempo_bpm  = style_dna.tempo_bpm if 'rhythm' in transfer_dims else content_dna.tempo_bpm
    time_sig   = style_dna.time_sig  if 'rhythm' in transfer_dims else content_dna.time_sig
    bpb = time_sig[0]

    if verbose:
        print(f"    Tonalidad destino: {target_key.tonic.name} {target_key.mode}")
        print(f"    Tempo destino    : {tempo_bpm:.0f} BPM")

    # ── Construir el ADN mezclado ─────────────────────────────────────────────
    mixed_dna = copy.deepcopy(content_dna)

    # [R] Ritmo
    if 'rhythm' in transfer_dims:
        mixed_dna.rhythm_pattern = blend_rhythm_pattern(content_dna, style_dna, strength)
        mixed_dna.rhythm_grid    = style_dna.rhythm_grid
        mixed_dna.groove_map     = style_dna.groove_map if style_dna.groove_map.trained \
                                   else content_dna.groove_map

    # [H] Armonía
    if 'harmony' in transfer_dims:
        mixed_dna.harmony_prog      = blend_harmony_prog(content_dna, style_dna, strength)
        mixed_dna.harmony_functions = [f for f, _ in mixed_dna.harmony_prog]
        mixed_dna.harmony_complexity = (
            content_dna.harmony_complexity * (1 - strength) +
            style_dna.harmony_complexity * strength
        )

    # [E] Emoción → curvas mezcladas
    if 'emotion' in transfer_dims:
        tc, ac, vc, sc, ec_c = blend_emotional_curves(content_dna, style_dna, strength)
        mixed_dna.tension_curve  = tc
        mixed_dna.arousal_curve  = ac
        mixed_dna.valence_curve  = vc
        mixed_dna.stability_curve = sc
        mixed_dna.activity_curve  = ec_c
        mixed_dna.emotional_arc_label = (
            style_dna.emotional_arc_label if strength > 0.5
            else content_dna.emotional_arc_label
        )

    # ── Construir controladores ───────────────────────────────────────────────
    ec = EmotionalController(
        tension_curve   = mixed_dna.tension_curve   or [0.5],
        arousal_curve   = mixed_dna.arousal_curve   or [0.0],
        valence_curve   = mixed_dna.valence_curve   or [0.0],
        stability_curve = mixed_dna.stability_curve or [0.7],
        activity_curve  = mixed_dna.activity_curve  or [0.5],
        emotional_arc_label = mixed_dna.emotional_arc_label,
        n_bars = n_bars,
    )

    fg = FormGenerator(
        form_string       = style_dna.form_string if 'emotion' in transfer_dims
                            else content_dna.form_string,
        section_map       = style_dna.section_map,
        phrase_lengths    = style_dna.phrase_lengths,
        cadence_positions = style_dna.cadence_positions,
        n_bars_out        = n_bars,
    )

    groove = blend_groove(content_dna, style_dna, strength)
    acc_style_forced = get_acc_style_from_style_dna(style_dna, strength) \
                       if 'texture' in transfer_dims else None

    # ── Transformar melodía original ──────────────────────────────────────────
    # Adaptar la melodía al número de compases de salida
    total_beats_out = n_bars * bpb
    if original_melody:
        total_beats_in = max(o + d for o, _, d, _ in original_melody)
        if stretch_melody and total_beats_in > 0:
            # comportamiento v1.0: estira/encoge (altera el ritmo)
            time_scale = total_beats_out / total_beats_in
            scaled_melody = [(o * time_scale, p, d * time_scale, v)
                             for o, p, d, v in original_melody]
        elif total_beats_in > 0:
            # v1.1: se conserva el ritmo; si falta duración se repite la
            # melodía (alineada a compás), si sobra se trunca
            period = max(bpb, bpb * int(np.ceil(total_beats_in / bpb)))
            scaled_melody, k = [], 0
            while k * period < total_beats_out:
                for o, p, d, v in original_melody:
                    if k * period + o < total_beats_out:
                        scaled_melody.append((k * period + o, p, d, v))
                k += 1
        else:
            scaled_melody = []
    else:
        scaled_melody = []

    # Aplicar transferencia de tonalidad
    if 'key' in transfer_dims and scaled_melody:
        scaled_melody = transpose_to_style_key(scaled_melody, content_dna.key_obj, target_key)

    # Aplicar estrategias de preservación
    preserved_melody = scaled_melody
    if 'contour' in preserve_strats and preserved_melody:
        preserved_melody = preserve_contour(preserved_melody, target_key)
    if 'intervals' in preserve_strats and preserved_melody and 'contour' not in preserve_strats:
        preserved_melody = preserve_intervals(preserved_melody, target_key)
    if 'scale' in preserve_strats and preserved_melody:
        preserved_melody = snap_to_style_scale(preserved_melody, target_key)

    # ── Generar melodía desde el estilo (para mezclar con la preservada) ─────
    n_candidates = max(1, candidates)
    best_score = -1.0
    best_result = None

    for cand_idx in range(n_candidates):
        random.seed(seed + cand_idx * 13)
        np.random.seed(seed + cand_idx * 13)

        # Generar melodía con el DNA mezclado
        generated = dna_mod._generate_melody_with_modulation(
            h_prog       = mixed_dna.harmony_prog,
            target_key   = target_key,
            r_pat        = mixed_dna.rhythm_pattern,
            contour      = mixed_dna.pitch_contour or content_dna.pitch_contour,
            reg          = content_dna.pitch_register,
            motif        = content_dna.motif_intervals,
            n_bars       = n_bars,
            ec           = ec,
            fg           = fg,
            bpb          = bpb,
            rhythm_strength = 1.0,
            markov          = style_dna.markov,
            seq_phrases     = style_dna.sequitur_phrases,
            melody_mode     = 'markov',
            surprise_rate   = 0.08,
            use_motif_coherence = True,
            use_tension_markov  = True,
        )

        # Mezclar melodía preservada y generada según blend_melody
        if preserved_melody and generated:
            final_mel = _blend_melodies(preserved_melody, generated, blend_melody, target_key, bpb)
        elif preserved_melody:
            final_mel = preserved_melody
        else:
            final_mel = generated

        # Siembra del motivo del contenido
        if 'motif' in preserve_strats and original_melody and final_mel:
            final_mel = preserve_motif(original_melody, final_mel, target_key)

        # Ornamentación
        final_mel = add_ornamentation(final_mel, target_key, style_dna.style)

        # Humanización
        if groove and groove.trained:
            final_mel = humanize(final_mel, groove, bpb)

        # Acompañamiento
        acc = generate_accompaniment(
            mixed_dna.harmony_prog, target_key, n_bars, ec, fg, bpb,
            groove_map=groove,
            force_style=acc_style_forced,
            harmony_complexity=mixed_dna.harmony_complexity,
        )

        # Bajo
        bass = generate_bass(mixed_dna.harmony_prog, target_key, n_bars, bpb, groove)

        # Contrapunto
        cp = generate_counterpoint(final_mel, mixed_dna.harmony_prog, target_key, n_bars, bpb, ec)

        # Scoring
        sc = score_candidate(final_mel, acc, target_key)
        if verbose:
            print(f"    Candidato {cand_idx+1}/{n_candidates}: score={sc:.3f}")

        if sc > best_score:
            best_score = sc
            best_result = (final_mel, acc, bass, cp)

    mel, acc, bass, cp = best_result

    # Percusión desde el estilo
    perc = generate_percussion(
        style_dna.rhythm_grid,
        style_dna.rhythm_accent_grid,
        n_bars, bpb,
        groove_map=groove,
        style=style_dna.style,
    )

    return mel, acc, bass, cp, perc, target_key, tempo_bpm, time_sig, fg


def _blend_melodies(mel_a, mel_b, alpha, key_obj, bpb=4):
    """
    Mezcla dos melodías POR COMPASES: cada compás sale de mel_a (preservada) o
    de mel_b (generada) de forma que la proporción de compases de mel_a sea
    ≈ alpha (reparto determinista, el primero a mel_a si alpha ≥ 0.5).
    v1.1: antes se promediaban alturas por posición de índice entre dos
    melodías sin relación, produciendo un punto medio que no era ninguna.
    alpha=1.0 → todo mel_a, alpha=0.0 → todo mel_b.
    """
    if alpha >= 0.99:
        return mel_a
    if alpha <= 0.01:
        return mel_b
    bpb = max(1, bpb)
    n_bars = int(max((o for o, _, _, _ in list(mel_a) + list(mel_b)), default=0) // bpb) + 1
    result = []
    for b in range(n_bars):
        use_a = int((b + 1) * alpha + 0.5) > int(b * alpha + 0.5)
        src = mel_a if use_a else mel_b
        alt = mel_b if use_a else mel_a
        seg = [n for n in src if b * bpb <= n[0] < (b + 1) * bpb]
        if not seg:           # compás vacío en la fuente elegida → usa la otra
            seg = [n for n in alt if b * bpb <= n[0] < (b + 1) * bpb]
        result.extend(seg)
    return sorted(result, key=lambda x: x[0])


def _ensure_parent(path):
    """Contrato de la suite: toda salida crea su directorio padre."""
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    return path


# ══════════════════════════════════════════════════════════════════════════════
#  MOTOR DE NOTAS (--engine notes, por defecto)
#
#  No regenera la pieza: transforma sus notas según la DIFERENCIA entre el
#  perfil de origen y el de destino. Si ambos perfiles coinciden, la salida
#  tiene exactamente las mismas notas que la entrada.
#
#    key      transporte a la tónica del destino
#    harmony  cambio de modo mayor↔menor (grados 3, 6 y 7)
#    rhythm   swing/rejilla (deformación monótona dentro del pulso) y articulación
#    texture  patrón de acompañamiento del destino sobre los acordes del origen
#    emotion  tempo y arco dinámico a lo largo de la pieza
#    dynamics distribución de velocidades (transporte por cuantiles)
#
#  Límite conocido: no inventa figuras ni acordes que no estén en la entrada
#  (para regenerar a partir del «ADN» está --engine dna).
# ══════════════════════════════════════════════════════════════════════════════

NOTE_DIMS = ('rhythm', 'harmony', 'emotion', 'texture', 'dynamics', 'key')
_PC_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
_KS_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
_KS_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]


def ne_load(path):
    """MIDI → dict con eventos absolutos por pista y lista de notas editables."""
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat
    notes, others, tempos, beats_per_bar = [], [], [], None
    for ti, track in enumerate(mid.tracks):
        t, pending, keep = 0, {}, []
        for msg in track:
            t += msg.time
            if msg.type == 'note_on' and msg.velocity > 0:
                pending.setdefault((msg.channel, msg.note), []).append((t, msg.velocity))
                continue
            if msg.type in ('note_off', 'note_on'):
                stack = pending.get((msg.channel, msg.note))
                if stack:
                    start, vel = stack.pop(0)
                    notes.append({'track': ti, 'ch': msg.channel, 'pitch': msg.note,
                                  'start': start, 'end': max(t, start + 1), 'vel': vel})
                continue
            if msg.type == 'set_tempo':
                tempos.append((t, msg.tempo))
                continue
            if msg.type == 'time_signature' and beats_per_bar is None:
                beats_per_bar = msg.numerator * 4.0 / msg.denominator
            keep.append((t, msg))
        for (ch, pitch), stack in pending.items():          # notas sin note_off
            for start, vel in stack:
                notes.append({'track': ti, 'ch': ch, 'pitch': pitch, 'start': start,
                              'end': start + tpb, 'vel': vel})
        others.append(keep)
    notes.sort(key=lambda n: (n['start'], n['pitch']))
    return {'mid': mid, 'tpb': tpb, 'notes': notes, 'others': others,
            'tempos': sorted(tempos) or [(0, 500000)],
            'bar': (beats_per_bar or 4.0) * tpb}


def ne_save(song, path):
    """Escribe el MIDI conservando todos los mensajes que no son notas ni tempo."""
    out = mido.MidiFile(ticks_per_beat=song['tpb'], type=song['mid'].type)
    for ti, keep in enumerate(song['others']):
        events = [(t, 1, m) for t, m in keep if m.type != 'end_of_track']
        if ti == 0:
            events += [(t, 1, mido.MetaMessage('set_tempo', tempo=us))
                       for t, us in song['tempos']]
        for n in song['notes']:
            if n['track'] != ti:
                continue
            events.append((n['start'], 2, mido.Message(
                'note_on', channel=n['ch'], note=n['pitch'], velocity=n['vel'])))
            events.append((n['end'], 0, mido.Message(
                'note_off', channel=n['ch'], note=n['pitch'], velocity=0)))
        events.sort(key=lambda e: (e[0], e[1]))
        track, last = mido.MidiTrack(), 0
        for t, _, m in events:
            track.append(m.copy(time=int(t - last)))
            last = t
        out.tracks.append(track)
    out.save(_ensure_parent(path))


def _ne_streams(notes):
    streams = {}
    for n in notes:
        if n['ch'] != 9:
            streams.setdefault((n['track'], n['ch']), []).append(n)
    return streams


def _ne_polyphony(ns):
    return len(ns) / max(1, len({n['start'] for n in ns}))


def ne_roles(notes, bar):
    """(melodía, acompañamiento acórdico) como claves (pista, canal) o None."""
    streams = _ne_streams(notes)
    if not streams:
        return None, None
    mean = lambda ns: sum(n['pitch'] for n in ns) / len(ns)
    melody = max(streams, key=lambda k: mean(streams[k]) / _ne_polyphony(streams[k]) ** 0.5)
    def harmonic(ns):
        # acordes en bloque, o arpegio (≥3 alturas distintas por compás, no grave)
        if _ne_polyphony(ns) >= 1.8:
            return True
        if mean(ns) < 46:
            return False
        bars = {}
        for n in ns:
            bars.setdefault(n['start'] // bar, set()).add(n['pitch'] % 12)
        return float(np.median([len(v) for v in bars.values()])) >= 3

    chordal = [k for k in streams if k != melody and harmonic(streams[k])]
    return melody, (max(chordal, key=lambda k: (_ne_polyphony(streams[k]),
                                                len(streams[k]))) if chordal else None)


def ne_key(notes):
    """(tónica 0-11, 'major'|'minor') por Krumhansl-Schmuckler."""
    hist = np.zeros(12)
    for n in notes:
        if n['ch'] != 9:
            hist[n['pitch'] % 12] += n['end'] - n['start']
    if not hist.any():
        return 0, 'major'
    scores = [(np.corrcoef(hist, np.roll(prof, t))[0, 1], t, mode)
              for mode, prof in (('major', _KS_MAJOR), ('minor', _KS_MINOR))
              for t in range(12)]
    _, tonic, mode = max(scores)
    return tonic, mode


def _ne_bar_patterns(song, stream):
    """Patrón de cada compás: tupla de (posición, duración, voces) en 1/12 de pulso."""
    unit, bar = song['tpb'] / 12.0, song['bar']
    bars = {}
    for n in stream:
        bars.setdefault(int((n['start'] + unit / 2) // bar), []).append(n)
    patterns = []
    for b, ns in sorted(bars.items()):
        pitches = sorted({n['pitch'] for n in ns})
        onsets = {}
        for n in ns:
            pos = int(round((n['start'] - b * bar) / unit))
            rank = pitches.index(n['pitch']) / max(1, len(pitches) - 1)
            dur = max(1, int(round((n['end'] - n['start']) / unit)))
            onsets.setdefault(pos, []).append((round(rank, 2), dur))
        patterns.append(tuple((pos, max(d for _, d in v), tuple(sorted(r for r, _ in v)))
                              for pos, v in sorted(onsets.items())))
    return patterns


def ne_profile(paths):
    """Perfil de estilo (dict serializable) de uno o varios MIDIs."""
    vels, phases, legato, arcs, keys, tempos, patterns = [], [], [], [], [], [], []
    for path in paths:
        try:
            song = ne_load(path)
        except Exception as e:                 # un MIDI corrupto no tumba el corpus
            print(f"[aviso] No se pudo leer {path}: {e}", file=sys.stderr)
            continue
        pitched = [n for n in song['notes'] if n['ch'] != 9]
        if not pitched:
            continue
        melody, chordal = ne_roles(song['notes'], song['bar'])
        streams = _ne_streams(song['notes'])
        vels += [n['vel'] for n in pitched]
        mel = streams[melody]
        phases += [int(round((n['start'] % song['tpb']) * 12 / song['tpb'])) % 12
                   for n in mel]
        ratios = [(a['end'] - a['start']) / (b['start'] - a['start'])
                  for a, b in zip(mel, mel[1:]) if b['start'] > a['start']]
        legato.append(float(np.median(np.clip(ratios, 0.1, 1.0))) if ratios else 1.0)
        bars = {}
        for n in pitched:
            bars.setdefault(int(n['start'] // song['bar']), []).append(n['vel'])
        curve = [np.mean(bars[b]) for b in sorted(bars)]
        arcs.append(np.interp(np.linspace(0, 1, 16), np.linspace(0, 1, len(curve)),
                              curve) / np.mean(curve))
        keys.append(ne_key(song['notes']))
        tempos.append(mido.tempo2bpm(song['tempos'][0][1]))
        if chordal:
            patterns += _ne_bar_patterns(song, streams[chordal])
    if not vels:
        raise ValueError(f"Sin notas afinadas en: {', '.join(map(str, paths))}")
    count = np.bincount(phases, minlength=12) / len(phases)
    grid = sorted({0} | {i for i in range(12) if count[i] >= 0.08})
    common = lambda xs: max(sorted(set(xs)), key=xs.count)
    tonic, mode = common(keys)
    return {'vel': sorted(int(v) for v in vels), 'grid': grid,
            'legato': float(np.median(legato)),
            'arc': [float(x) for x in np.mean(arcs, axis=0)],
            'tonic': int(tonic), 'mode': mode, 'tempo': float(np.median(tempos)),
            'pattern': common(patterns) if patterns else None}


def _ne_cdf(values):
    vals, counts = np.unique(values, return_counts=True)
    return vals.astype(float), (np.cumsum(counts) - counts / 2.0) / counts.sum()


def _ne_velocity(v, src, dst):
    sv, sp = _ne_cdf(src['vel'])
    dv, dp = _ne_cdf(dst['vel'])
    return float(np.interp(np.interp(v, sv, sp), dp, dv))


def _ne_anchors(src, dst, strength):
    """Puntos (fase_origen, fase_destino) en [0, 12] de la deformación del pulso."""
    if src['grid'] == dst['grid']:
        return None
    targets = [p for p in dst['grid'] if p]
    if not targets:
        return None
    anchors = [(0.0, 0.0)]
    for p in src['grid']:
        if p and p not in dst['grid']:
            q = min(targets, key=lambda x: abs(x - p))
            q = p + strength * (q - p)
            if abs(q - p) <= 3 and anchors[-1][1] < q < 12:
                anchors.append((float(p), float(q)))
        elif p and anchors[-1][1] < p:
            anchors.append((float(p), float(p)))
    anchors.append((12.0, 12.0))
    return anchors if any(a != b for a, b in anchors) else None


def _ne_warp(t, tpb, anchors):
    if anchors is None:
        return t
    beat, rest = divmod(t, tpb)
    phase = np.interp(rest * 12.0 / tpb, [a for a, _ in anchors], [b for _, b in anchors])
    return int(round(beat * tpb + phase * tpb / 12.0))


def _ne_retexture(song, stream_key, choose):
    """Sustituye el patrón del acompañamiento; choose(compás) → patrón o None."""
    unit, bar = song['tpb'] / 12.0, song['bar']
    bars = {}
    for n in song['notes']:
        if (n['track'], n['ch']) == stream_key:
            bars.setdefault(int((n['start'] + unit / 2) // bar), []).append(n)
    new, removed, changed = [], set(), 0
    arpeggiated = _ne_polyphony([n for ns in bars.values() for n in ns]) < 1.8
    for b, ns in bars.items():
        pattern = choose(b)
        if pattern is None:
            continue
        vel = int(np.median([n['vel'] for n in ns]))
        for pos, dur, ranks in pattern:
            start = int(round(b * bar + pos * unit))
            if start >= (b + 1) * bar:
                continue
            chord = ns if arpeggiated else \
                [n for n in ns if n['start'] <= start + unit / 2 < n['end']]
            if not chord:                        # último ataque anterior (o el primero)
                prev = [n['start'] for n in ns if n['start'] <= start]
                ref = max(prev) if prev else min(n['start'] for n in ns)
                chord = [n for n in ns if n['start'] == ref]
            pitches = sorted({n['pitch'] for n in chord})
            for i in sorted({int(round(r * (len(pitches) - 1))) for r in ranks}):
                new.append(dict(ns[0], pitch=pitches[i], vel=vel, start=start, fixed=True,
                                end=int(round(min(start + dur * unit, (b + 1) * bar)))))
        removed.update(id(n) for n in ns)
        changed += 1
    song['notes'] = [n for n in song['notes'] if id(n) not in removed] + new
    song['notes'].sort(key=lambda n: (n['start'], n['pitch']))
    return changed


def notes_transform(content_path, src, dst_a, dst_b=None, alpha=None,
                    dims=NOTE_DIMS, strength=1.0):
    """
    Transforma content_path del perfil `src` hacia `dst_a` (o una mezcla
    dst_a↔dst_b según alpha(compás) ∈ [0,1]). Devuelve (song, informe).
    """
    dst_b = dst_b or dst_a
    alpha = alpha or (lambda bar: 0.0)
    strength = float(min(1.0, max(0.0, strength)))
    song = ne_load(content_path)
    tpb, bar = song['tpb'], song['bar']
    dims = set(dims)
    on = strength >= 0.5                       # dimensiones discretas (todo o nada)
    pick = lambda b: dst_b if alpha(b) >= 0.5 else dst_a
    lerp = lambda fa, fb, b: (1 - alpha(b)) * fa + alpha(b) * fb
    n_bars = 1 + max((int(n['start'] // bar) for n in song['notes']), default=0)
    report = []

    melody, chordal = ne_roles(song['notes'], song['bar'])
    if 'texture' in dims:
        if chordal is None or src['pattern'] is None:
            report.append('texture : sin acompañamiento acórdico reconocible → sin cambios')
        else:
            def choose(b):
                p = pick(b)['pattern']
                return p if on and p is not None and p != src['pattern'] else None
            k = _ne_retexture(song, chordal, choose)
            report.append(f'texture : patrón de acompañamiento cambiado en {k} compases')

    tonic, mode = ne_key(song['notes'])
    moved = moded = 0
    for n in song['notes']:
        if n['ch'] == 9 or not on:
            continue
        d = pick(int(n['start'] // bar))
        shift = ((d['tonic'] - src['tonic'] + 6) % 12) - 6 if 'key' in dims else 0
        pitch = n['pitch']
        if 'harmony' in dims and d['mode'] != src['mode'] and mode == src['mode']:
            degree = (pitch - tonic) % 12
            if d['mode'] == 'minor' and degree in (4, 9, 11):
                pitch -= 1
                moded += 1
            elif d['mode'] == 'major' and degree in (3, 8, 10):
                pitch += 1
                moded += 1
        moved += bool(shift)
        n['pitch'] = int(min(127, max(0, pitch + shift)))
    if 'key' in dims:
        report.append(f'key     : {moved} notas transportadas')
    if 'harmony' in dims:
        modes = '/'.join(sorted({pick(b)['mode'] for b in range(n_bars)}))
        report.append(f'harmony : {moded} notas cambian de modo ({mode} → {modes})')

    if 'rhythm' in dims:
        cache = {}
        def anchors(t):
            b = int(t // bar)
            if b not in cache:
                a1 = _ne_anchors(src, dst_a, strength)
                a2 = _ne_anchors(src, dst_b, strength)
                cache[b] = a2 if alpha(b) >= 0.5 else a1
            return cache[b]
        warped = 0
        streams = _ne_streams(song['notes'])
        nxt = {}
        for ns in streams.values():
            starts = sorted({n['start'] for n in ns})
            for n in ns:
                i = int(np.searchsorted(starts, n['start'], side='right'))
                nxt[id(n)] = starts[i] if i < len(starts) else None
        for n in song['notes']:
            if n.get('fixed'):            # ya trae el ritmo del destino
                continue
            b = int(n['start'] // bar)
            ratio = lerp(dst_a['legato'], dst_b['legato'], b) / src['legato']
            ratio = 1.0 + strength * (min(1.5, max(0.5, ratio)) - 1.0)
            start, end = n['start'], n['end']
            if abs(ratio - 1.0) > 1e-6 and n['ch'] != 9:
                new_end = int(round(start + (end - start) * ratio))
                limit = nxt.get(id(n))
                if limit is not None and end <= limit:     # no crear solapes nuevos
                    new_end = min(new_end, limit)
                end = max(start + 1, new_end)
            s2 = _ne_warp(start, tpb, anchors(start))
            warped += s2 != start
            n['start'], n['end'] = s2, max(s2 + 1, _ne_warp(end, tpb, anchors(end)))
        report.append(f'rhythm  : {warped} ataques desplazados (rejilla '
                      f'{src["grid"]} → '
                      f'{" / ".join(sorted({str(pick(b)["grid"]) for b in range(n_bars)}))}, '
                      f'en 1/12 de pulso)')

    for n in song['notes']:
        if n['ch'] == 9:
            continue
        b = int(n['start'] // bar)
        v = float(n['vel'])
        if 'dynamics' in dims:
            q = lerp(_ne_velocity(n['vel'], src, dst_a), _ne_velocity(n['vel'], src, dst_b), b)
            v += strength * (q - n['vel'])
        if 'emotion' in dims:
            x = b / max(1, n_bars - 1)
            grid = np.linspace(0, 1, 16)
            r = lerp(np.interp(x, grid, dst_a['arc']), np.interp(x, grid, dst_b['arc']), b)
            v *= (r / np.interp(x, grid, src['arc'])) ** strength
        n['vel'] = int(min(127, max(1, round(v))))

    if 'emotion' in dims:
        old = song['tempos']
        points = sorted({t for t, _ in old} | {0} | {int(b * bar) for b in range(n_bars)})
        new = []
        for t in points:
            us = next((u for when, u in reversed(old) if when <= t), 500000)
            b = int(t // bar)
            ratio = lerp(dst_a['tempo'], dst_b['tempo'], b) / src['tempo']
            us = int(round(us / (1.0 + strength * (ratio - 1.0))))
            if not new or new[-1][1] != us:
                new.append((t, us))
        song['tempos'] = new
        report.append(f'emotion : tempo {mido.tempo2bpm(old[0][1]):.0f} → '
                      f'{mido.tempo2bpm(new[0][1]):.0f} BPM y arco dinámico')
    if 'dynamics' in dims:
        report.append('dynamics: velocidades remapeadas por cuantiles')
    return song, report


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description='STYLE TRANSFER — Transferencia de estilo entre MIDIs',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('content', help='MIDI de contenido (tu idea melódica)')
    parser.add_argument('style',   help='MIDI de estilo (el ADN a transferir)')
    parser.add_argument('--engine', choices=['notes', 'dna'], default='notes',
                        help='notes: transforma las notas existentes (default). '
                             'dna: regenera la pieza a partir del ADN')
    parser.add_argument('--strength',     type=float, default=0.7,
                        help='Intensidad global de transferencia 0-1 (default: 0.7)')
    parser.add_argument('--transfer',     nargs='+',
                        choices=['rhythm','harmony','emotion','texture','dynamics','key'],
                        default=None,
                        help='Dimensiones a transferir (default: todas)')
    parser.add_argument('--no-rhythm',    action='store_true', help='No transferir ritmo')
    parser.add_argument('--no-harmony',   action='store_true', help='No transferir armonía')
    parser.add_argument('--no-emotion',   action='store_true', help='No transferir emoción')
    parser.add_argument('--no-texture',   action='store_true', help='No transferir textura')
    parser.add_argument('--no-dynamics',  action='store_true', help='No transferir dinámica')
    parser.add_argument('--no-key',       action='store_true', help='No transferir tonalidad')
    parser.add_argument('--preserve',     nargs='+',
                        choices=['contour','intervals','motif','scale'],
                        default=None,
                        help='Estrategias de preservación melódica (default: todas)')
    parser.add_argument('--stretch-melody', action='store_true',
                        help='Estira la melodía de contenido a --bars (altera su ritmo)')
    parser.add_argument('--blend-melody', type=float, default=0.5,
                        help='Mezcla melodía original vs generada 0-1 (default: 0.5)')
    parser.add_argument('--bars',         type=int,   default=None,
                        help='Compases de salida (default: auto)')
    parser.add_argument('--candidates',   type=int,   default=3,
                        help='Candidatos a evaluar (default: 3)')
    parser.add_argument('--output',       default='transfer_out.mid')
    parser.add_argument('--export-fingerprint', action='store_true')
    parser.add_argument('--no-percussion', action='store_true',
                        help='No generar pista de percusión')
    parser.add_argument('--seed',         type=int,   default=42)
    parser.add_argument('--verbose',      action='store_true')
    args = parser.parse_args()

    for path in [args.content, args.style]:
        if not os.path.exists(path):
            print(f"ERROR: No encontrado: {path}")
            sys.exit(1)

    # Resolver dimensiones de transferencia
    ALL_DIMS = {'rhythm', 'harmony', 'emotion', 'texture', 'dynamics', 'key'}
    if args.transfer:
        transfer_dims = set(args.transfer)
    else:
        transfer_dims = set(ALL_DIMS)
    if args.no_rhythm:   transfer_dims.discard('rhythm')
    if args.no_harmony:  transfer_dims.discard('harmony')
    if args.no_emotion:  transfer_dims.discard('emotion')
    if args.no_texture:  transfer_dims.discard('texture')
    if args.no_dynamics: transfer_dims.discard('dynamics')
    if args.no_key:      transfer_dims.discard('key')

    if args.engine == 'notes':
        ignored = [flag for flag, used in [
            ('--preserve', args.preserve), ('--stretch-melody', args.stretch_melody),
            ('--blend-melody', args.blend_melody != 0.5), ('--bars', args.bars),
            ('--candidates', args.candidates != 3), ('--no-percussion', args.no_percussion),
            ('--export-fingerprint', args.export_fingerprint)] if used]
        if ignored:
            print(f"[aviso] Solo con --engine dna, se ignoran: {' '.join(ignored)}")
        song, report = notes_transform(
            args.content, ne_profile([args.content]), ne_profile([args.style]),
            dims=transfer_dims, strength=args.strength)
        ne_save(song, args.output)
        for line in report:
            print(f"  {line}")
        print(f"  Transferencia completada: {args.output}")
        return

    preserve_strats = set(args.preserve) if args.preserve else {'contour', 'motif', 'scale'}

    print("═" * 65)
    print("  STYLE TRANSFER v2.0 (motor dna)")
    print("═" * 65)
    print(f"  Contenido : {os.path.basename(args.content)}")
    print(f"  Estilo    : {os.path.basename(args.style)}")
    print(f"  Strength  : {args.strength:.2f}")
    print(f"  Transfer  : {', '.join(sorted(transfer_dims)) or '(ninguna)'}")
    print(f"  Preserve  : {', '.join(sorted(preserve_strats)) or '(ninguna)'}")
    print(f"  Blend mel.: {args.blend_melody:.2f}")

    # Extraer melodía del contenido
    print("\n[1/4] Extrayendo melodía del contenido…")
    original_melody, content_tempo, content_ts = extract_raw_melody(
        args.content, verbose=args.verbose)
    print(f"  ✓ {len(original_melody)} notas extraídas")

    # Extraer ADN del contenido y del estilo
    print("\n[2/4] Extrayendo ADN…")
    print(f"  ▶ Contenido: {os.path.basename(args.content)}")
    content_dna = UnifiedDNA(args.content)
    content_dna.extract(verbose=args.verbose)

    print(f"  ▶ Estilo   : {os.path.basename(args.style)}")
    style_dna = UnifiedDNA(args.style)
    style_dna.extract(verbose=args.verbose)

    # Determinar número de compases
    if args.bars:
        n_bars = args.bars
    else:
        bpb = (style_dna.time_sig[0] if 'rhythm' in transfer_dims
               else content_dna.time_sig[0])
        if original_melody:
            total_beats = max(o + d for o, _, d, _ in original_melody)
            n_bars = max(4, int(np.ceil(total_beats / bpb)))
        else:
            n_bars = 16
        # Redondear a múltiplo de 4
        n_bars = max(4, (n_bars // 4) * 4)

    print(f"\n[3/4] Transfiriendo estilo ({n_bars} compases, {args.candidates} candidatos)…")

    mel, acc, bass, cp, perc, target_key, tempo_bpm, time_sig, fg = run_style_transfer(
        content_dna      = content_dna,
        style_dna        = style_dna,
        original_melody  = original_melody,
        strength         = args.strength,
        n_bars           = n_bars,
        transfer_dims    = transfer_dims,
        preserve_strats  = preserve_strats,
        blend_melody     = args.blend_melody,
        candidates       = args.candidates,
        seed             = args.seed,
        verbose          = args.verbose,
        stretch_melody   = args.stretch_melody,
    )

    print(f"    → Melodía        : {len(mel)} notas")
    print(f"    → Acompañamiento : {len(acc)} eventos")
    print(f"    → Bajo           : {len(bass)} notas")
    print(f"    → Contrapunto    : {len(cp)} notas")
    if not args.no_percussion:
        print(f"    → Percusión      : {len(perc)} golpes")

    print(f"\n[4/4] Exportando → {args.output}")
    build_midi(mel, acc, bass, cp,
               target_key, tempo_bpm, time_sig, n_bars,
               form_gen=fg, output_path=args.output,
               percussion_notes=None if args.no_percussion else perc)

    if args.export_fingerprint:
        fp = dna_mod.extract_fingerprint(
            mel, bass, acc,
            target_key, tempo_bpm, n_bars, time_sig,
            fg, style_dna, args.output
        )
        json_path = dna_mod.export_fingerprint(fp, args.output)
        print(f"  → Fingerprint: {json_path}")

    print("\n" + "═" * 65)
    print(f"  Transferencia completada: {args.output}")
    print(f"  Tonalidad: {target_key.tonic.name} {target_key.mode}  |  {tempo_bpm:.0f} BPM")
    print("═" * 65)


if __name__ == '__main__':
    main()
