#!/usr/bin/env python3
"""
midi_merge.py — Midi Merge: combina varios MIDIs en un único MIDI multitracks
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Toma N MIDIs (stems) y los combina en un único archivo MIDI donde cada
stem de entrada se convierte en un track separado. Útil para combinar
stems exportados y compararlos entre sí o con un MIDI de
referencia usando analyzer.py.

GESTIÓN DE CANALES:
  · Por defecto: reasigna canales automáticamente para evitar colisiones
  · Canal 9 reservado para percusión (no se reasigna)
  · Los program_change originales de cada stem se preservan
  · Con --channels: fuerza canales concretos para stems específicos

GESTIÓN DE TPB:
  · Por defecto: usa el TPB máximo de todos los stems de entrada
  · Con --tpb N: usa el valor indicado
  · Todos los stems se reescalan al TPB de salida

────────────────────────────────────────────────────────────────────────────
Entradas y salidas
────────────────────────────────────────────────────────────────────────────
COMPÁS DE ENTRADA:
  Cada stem admite sufijo ':N' indicando el compás en el que debe
  empezar dentro de la pieza mergeada (compás 1 = inicio). Sin sufijo
  se asume compás 1.
  Ejemplo:
    python midi_merge.py stem_violin.mid:8 stem_viola.mid:3 stem_cello.mid
  → violin empieza en el compás 8, viola en el 3, cello en el 1
  La duración del compás se calcula con el primer time_signature
  encontrado entre los stems (por defecto 4/4) y el TPB de salida.

── SALIDA ──
  merged.mid  — MIDI multitracks con un track por stem de entrada

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  --output FILE        MIDI de salida (default: merged.mid)
  --tpb N              Ticks per beat de salida (default: máximo de
                       los stems de entrada)
  --channels S:N [...] Mapeo manual de canal: nombre_stem:canal
                       El nombre puede ser el fichero completo o solo
                       la parte antes del primer punto
                       Ejemplo: violin:0 viola:1 cello:2
  --preview            Mostrar plan de merge sin generar MIDI
  --verbose            Informe detallado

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
stems      list  of=str required  # MIDIs de entrada (stems). Admite sufijo ':N' para indicar el…
--output   file  default=merged.mid io=out ext=mid  # MIDI de salida
--tpb      int    # Ticks per beat de salida
--channels list  of=str  # Mapeo manual de canal: nombre_stem:canal (ej: violin:0 viola:1 cello:2)
--preview  bool  default=false  # Mostrar plan de merge sin generar MIDI
--verbose  bool  default=false  # Informe detallado
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python midi_merge.py stem_violin.mid stem_viola.mid stem_cello.mid
  python midi_merge.py stems/*.mid --output merged.mid
  python midi_merge.py stems/*.mid --tpb 480
  python midi_merge.py stems/*.mid --channels violin:0 viola:1 cello:2
  python midi_merge.py stems/*.mid --preview
  python midi_merge.py stems/*.mid --verbose

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
  mido
"""

import os
import sys
import argparse
import math

try:
    import mido
    from mido import MidiFile, MidiTrack, Message, MetaMessage
except ImportError:
    print("ERROR: pip install mido")
    sys.exit(1)

PERCUSSION_CHANNEL = 9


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
#  ANÁLISIS DE STEMS
# ══════════════════════════════════════════════════════════════════════════════

def stem_name(path: str) -> str:
    """Extrae el nombre base de un stem (sin extensión)."""
    return os.path.splitext(os.path.basename(path))[0]


def stem_key(path: str) -> str:
    """Clave de búsqueda para mapeo de canales: nombre antes del primer punto."""
    name = os.path.basename(path)
    return name.split('.')[0]


def get_channels_used(mid: MidiFile) -> set:
    """Devuelve el conjunto de canales usados en el MIDI."""
    channels = set()
    for track in mid.tracks:
        for msg in track:
            if hasattr(msg, 'channel'):
                channels.add(msg.channel)
    return channels


def get_program_changes(mid: MidiFile) -> dict:
    """Devuelve dict de canal → programa para el MIDI."""
    programs = {}
    for track in mid.tracks:
        for msg in track:
            if msg.type == 'program_change':
                programs[msg.channel] = msg.program
    return programs


def get_tpb(mid: MidiFile) -> int:
    return mid.ticks_per_beat


def get_time_signature(stems: list) -> tuple:
    """Devuelve (numerador, denominador) del primer time_signature encontrado
    entre los stems de entrada. Por defecto 4/4 si no hay ninguno."""
    for path, mid, compas in stems:
        for track in mid.tracks:
            for msg in track:
                if msg.type == 'time_signature':
                    return msg.numerator, msg.denominator
    return 4, 4


def ticks_per_bar(target_tpb: int, numerator: int, denominator: int) -> int:
    """Duración de un compás en ticks, para el TPB de salida indicado."""
    beats_per_bar = numerator * (4.0 / denominator)
    return int(round(target_tpb * beats_per_bar))


def get_track_name(track: MidiTrack) -> str:
    """Extrae el nombre del track de sus metadatos."""
    for msg in track:
        if msg.type == 'track_name':
            return msg.name
    return ''


def get_midi_duration_ticks(mid: MidiFile) -> int:
    """Duración total del MIDI en ticks."""
    max_tick = 0
    for track in mid.tracks:
        abs_tick = 0
        for msg in track:
            abs_tick += msg.time
        max_tick = max(max_tick, abs_tick)
    return max_tick


# ══════════════════════════════════════════════════════════════════════════════
#  REESCALADO DE TPB
# ══════════════════════════════════════════════════════════════════════════════

def rescale_ticks(mid: MidiFile, target_tpb: int) -> MidiFile:
    """Reescala todos los tiempos del MIDI al TPB de destino."""
    src_tpb = mid.ticks_per_beat
    if src_tpb == target_tpb:
        return mid

    ratio = target_tpb / src_tpb
    out   = MidiFile(ticks_per_beat=target_tpb)

    for track in mid.tracks:
        new_track = MidiTrack()
        abs_t = last = 0
        for msg in track:
            abs_t += msg.time                    # redondeo en absoluto: sin deriva
            t = int(round(abs_t * ratio))
            new_track.append(msg.copy(time=t - last))
            last = t
        out.tracks.append(new_track)

    return out


# ══════════════════════════════════════════════════════════════════════════════
#  ASIGNACIÓN DE CANALES
# ══════════════════════════════════════════════════════════════════════════════

def build_channel_map(stems: list, manual_map: dict) -> dict:
    """Construye el mapa de (path, canal_original) → canal_destino.

    Reglas:
    - Canal 9 (percusión) siempre se mantiene en canal 9
    - Si hay mapeo manual para el stem, se usa ese canal
    - El resto se asigna secuencialmente evitando colisiones y canal 9
    """
    # Recopilar todos los canales usados por cada stem
    stem_channels = {}   # path → set de canales usados
    for path, mid, compas in stems:
        stem_channels[path] = get_channels_used(mid)

    channel_map = {}   # (path, canal_src) → canal_dst
    used_dst    = {PERCUSSION_CHANNEL}   # canal 9 siempre reservado

    # Aplicar mapeos manuales primero
    for path, mid, compas in stems:
        key  = stem_key(path)
        name = stem_name(path)
        if key in manual_map or name in manual_map:
            forced = manual_map.get(key, manual_map.get(name))
            for ch in stem_channels[path]:
                if ch == PERCUSSION_CHANNEL:
                    channel_map[(path, ch)] = PERCUSSION_CHANNEL
                else:
                    channel_map[(path, ch)] = forced
                    used_dst.add(forced)

    # Asignar el resto automáticamente
    next_ch = 0
    for path, mid, compas in stems:
        key  = stem_key(path)
        name = stem_name(path)
        if key in manual_map or name in manual_map:
            continue   # ya asignado

        for ch in sorted(stem_channels[path]):
            if ch == PERCUSSION_CHANNEL:
                channel_map[(path, ch)] = PERCUSSION_CHANNEL
                continue
            # Buscar siguiente canal libre
            # con más de 15 canales se reutilizan (nunca el 9)
            for _ in range(16):
                if next_ch != PERCUSSION_CHANNEL and next_ch not in used_dst:
                    break
                next_ch = (next_ch + 1) % 16
                if next_ch == PERCUSSION_CHANNEL:
                    next_ch += 1
            channel_map[(path, ch)] = next_ch
            used_dst.add(next_ch)
            next_ch = (next_ch + 1) % 16
            if next_ch == PERCUSSION_CHANNEL:
                next_ch += 1

    return channel_map


# ══════════════════════════════════════════════════════════════════════════════
#  MERGE
# ══════════════════════════════════════════════════════════════════════════════

def merge_stems(stems: list, target_tpb: int, channel_map: dict,
                verbose: bool, bar_ticks: int) -> MidiFile:
    """Combina los stems en un único MIDI multitracks.

    Cada stem de entrada → un track en el MIDI de salida.
    Los tracks de tempo del primer stem se incluyen en el track 0.
    Cada stem se desplaza al compás indicado (offset = (compás-1) * bar_ticks).
    """
    out = MidiFile(ticks_per_beat=target_tpb)

    # Track 0: tempo y metadatos globales del primer stem
    tempo_track = MidiTrack()
    tempo_track.append(MetaMessage('track_name', name='Master', time=0))

    # Primer set_tempo / time_signature / key_signature de cada tipo, buscando
    # primero en el primer stem y, si falta alguno, en los siguientes.
    # (Antes el `break` cortaba tras el PRIMER meta de cualquier tipo, así que un
    # time_signature posterior a set_tempo nunca se copiaba.)
    # Mapa completo (con todos sus cambios) de cada tipo de meta, tomado del
    # primer stem que lo define y desplazado a su compás de inicio.
    seen_meta = set()
    meta_events = []
    for _path, _mid, _compas in stems:
        offset = (_compas - 1) * bar_ticks
        found = []
        for track in rescale_ticks(_mid, target_tpb).tracks:
            abs_tick = 0
            for msg in track:
                abs_tick += msg.time
                if (msg.is_meta and msg.type in ('set_tempo', 'time_signature',
                                                  'key_signature')
                        and msg.type not in seen_meta):
                    # el valor inicial del stem rige también antes de su entrada
                    found.append((abs_tick + offset if abs_tick else 0, msg))
        meta_events += found
        seen_meta |= {m.type for _, m in found}

    # Asegurar tempo al principio
    if not any(t == 0 and m.type == 'set_tempo' for t, m in meta_events):
        meta_events.append((0, MetaMessage('set_tempo', tempo=500000, time=0)))

    prev = 0
    for tick, msg in sorted(meta_events, key=lambda e: e[0]):
        tempo_track.append(msg.copy(time=tick - prev))
        prev = tick

    tempo_track.append(MetaMessage('end_of_track', time=0))
    out.tracks.append(tempo_track)

    # Un track por stem
    for path, mid, compas in stems:
        scaled = rescale_ticks(mid, target_tpb)
        name   = stem_name(path)
        offset = (compas - 1) * bar_ticks

        # Fusionar todos los tracks del stem en uno solo
        all_events = []   # (tick_abs, msg)
        for track in scaled.tracks:
            abs_tick = 0
            for msg in track:
                abs_tick += msg.time
                if msg.is_meta:
                    if msg.type == 'track_name':
                        continue   # usaremos el nombre del fichero
                    if msg.type == 'end_of_track':
                        continue
                    if msg.type in ('set_tempo', 'time_signature', 'key_signature'):
                        continue   # ya en track 0
                all_events.append((abs_tick + offset, msg))

        # Reasignar canales
        remapped = []
        for (tick, msg) in all_events:
            if hasattr(msg, 'channel'):
                dst_ch = channel_map.get((path, msg.channel), msg.channel)
                remapped.append((tick, msg.copy(channel=dst_ch)))
            else:
                remapped.append((tick, msg))

        # Ordenar por tick
        remapped.sort(key=lambda x: (x[0], 0 if x[1].is_meta else 1))

        # Construir track con deltas
        new_track = MidiTrack()
        new_track.append(MetaMessage('track_name', name=name, time=0))

        prev_tick = 0
        for (tick, msg) in remapped:
            delta = max(0, tick - prev_tick)
            new_track.append(msg.copy(time=delta))
            prev_tick = tick

        new_track.append(MetaMessage('end_of_track', time=0))
        out.tracks.append(new_track)

        if verbose:
            ch_used = sorted({channel_map.get((path, ch), ch)
                               for ch in get_channels_used(mid)})
            programs = get_program_changes(mid)
            print(f"  {name:30s}  compás={compas:<4d}  canales={ch_used}  "
                  f"programas={dict(sorted(programs.items()))}")

    return out


# ══════════════════════════════════════════════════════════════════════════════
#  PREVIEW
# ══════════════════════════════════════════════════════════════════════════════

def show_preview(stems: list, target_tpb: int, channel_map: dict,
                 out_path: str, bar_ticks: int, numerator: int, denominator: int):
    """Muestra el plan de merge sin generar el MIDI."""
    print(f"\n── PREVIEW ──────────────────────────────────────────────────")
    print(f"  Stems de entrada : {len(stems)}")
    print(f"  TPB de salida    : {target_tpb}")
    print(f"  Compás           : {numerator}/{denominator}  "
          f"({bar_ticks} ticks/compás)")
    print(f"  Fichero de salida: {out_path}")
    print()
    print(f"  {'Stem':32s}  {'Compás':7s}  {'TPB src':8s}  {'Canales src':14s}  "
          f"{'Canales dst':14s}  {'Programas'}")
    print(f"  {'─'*32}  {'─'*7}  {'─'*8}  {'─'*14}  {'─'*14}  {'─'*20}")
    for path, mid, compas in stems:
        name     = stem_name(path)
        src_tpb  = get_tpb(mid)
        channels = sorted(get_channels_used(mid))
        programs = get_program_changes(mid)
        dst_chs  = sorted({channel_map.get((path, ch), ch) for ch in channels})
        prog_str = ' '.join(f"ch{k}→p{v}" for k, v in sorted(programs.items()))
        print(f"  {name:32s}  {compas:7d}  {src_tpb:8d}  "
              f"{str(channels):14s}  {str(dst_chs):14s}  {prog_str}")
    print()


# ══════════════════════════════════════════════════════════════════════════════
#  PARSER
# ══════════════════════════════════════════════════════════════════════════════

def parse_channel_map(args_channels: list) -> dict:
    """Parsea lista de 'nombre:canal' a dict."""
    result = {}
    if not args_channels:
        return result
    for item in args_channels:
        if ':' not in item:
            print(f"AVISO: formato de canal no válido '{item}' "
                  f"(usar nombre:N, ej: violin:0) — ignorado")
            continue
        parts = item.rsplit(':', 1)
        name  = parts[0].strip()
        try:
            ch = int(parts[1].strip())
            if not 0 <= ch <= 15:
                print(f"AVISO: canal {ch} fuera de rango 0-15 — ignorado")
                continue
            result[name] = ch
        except ValueError:
            print(f"AVISO: canal no válido en '{item}' — ignorado")
    return result


def parse_stem_arg(arg: str) -> tuple:
    """Parsea 'ruta.mid:compás' o 'ruta.mid' → (ruta, compás).

    Compás por defecto: 1 (inicio de la pieza). El sufijo ':N' solo se
    interpreta como compás si N es un entero válido; si no, se asume que
    ':' forma parte del nombre del fichero y no hay compás explícito.
    """
    if ':' in arg:
        path_part, _, compas_part = arg.rpartition(':')
        try:
            compas = int(compas_part)
            if compas < 1:
                print(f"AVISO: compás {compas} inválido en '{arg}' "
                      f"— usando compás 1")
                compas = 1
            return path_part, compas
        except ValueError:
            pass   # no era un número de compás, forma parte del nombre
    return arg, 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Combina varios MIDIs en un único MIDI multitracks",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("stems", nargs="+",
                   help="MIDIs de entrada (stems). Admite sufijo ':N' para "
                        "indicar el compás de inicio (ej: stem.mid:8). "
                        "Sin sufijo se asume compás 1")
    p.add_argument("--output", default="merged.mid",
                   help="MIDI de salida (default: merged.mid)")
    p.add_argument("--tpb", type=int, default=None, metavar="N",
                   help="Ticks per beat de salida (default: máximo de los stems)")
    p.add_argument("--channels", nargs="+", metavar="S:N",
                   help="Mapeo manual de canal: nombre_stem:canal "
                        "(ej: violin:0 viola:1 cello:2)")
    p.add_argument("--preview", action="store_true",
                   help="Mostrar plan de merge sin generar MIDI")
    p.add_argument("--verbose", action="store_true",
                   help="Informe detallado")
    return p


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════════

def main():
    parser = build_parser()
    args   = parser.parse_args()

    # ── Cargar stems ─────────────────────────────────────────────────────────
    stems = []
    for raw_arg in args.stems:
        path, compas = parse_stem_arg(raw_arg)
        if not os.path.isfile(path):
            print(f"ERROR: no se encuentra el archivo: {path}")
            sys.exit(1)
        try:
            mid = MidiFile(path)
            stems.append((path, mid, compas))
        except Exception as e:
            print(f"ERROR al leer {path}: {e}")
            sys.exit(1)

    if not stems:
        print("ERROR: no se encontraron stems válidos")
        sys.exit(1)

    # ── TPB de salida ─────────────────────────────────────────────────────────
    if args.tpb:
        target_tpb = args.tpb
    else:
        target_tpb = max(get_tpb(mid) for _, mid, _ in stems)

    # ── Duración del compás (para los offsets de inicio) ────────────────────
    numerator, denominator = get_time_signature(stems)
    bar_ticks = ticks_per_bar(target_tpb, numerator, denominator)

    if args.verbose:
        print(f"\n[INFO] Stems       : {len(stems)}")
        print(f"[INFO] TPB salida  : {target_tpb}")
        print(f"[INFO] Compás      : {numerator}/{denominator} "
              f"({bar_ticks} ticks/compás)")
        print(f"[INFO] Fichero     : {args.output}")

    # ── Mapeo de canales ──────────────────────────────────────────────────────
    manual_map  = parse_channel_map(args.channels)
    channel_map = build_channel_map(stems, manual_map)

    # ── Preview ───────────────────────────────────────────────────────────────
    if args.preview:
        show_preview(stems, target_tpb, channel_map, args.output,
                     bar_ticks, numerator, denominator)
        return

    if args.verbose:
        show_preview(stems, target_tpb, channel_map, args.output,
                     bar_ticks, numerator, denominator)

    # ── Merge ────────────────────────────────────────────────────────────────
    out_mid = merge_stems(stems, target_tpb, channel_map, args.verbose, bar_ticks)

    # ── Guardar ──────────────────────────────────────────────────────────────
    try:
        out_mid.save(_ensure_parent(args.output))
        n_tracks = len(out_mid.tracks) - 1   # sin contar el track de tempo
        print(f"MIDI merged guardado en: {args.output}  "
              f"({n_tracks} stems, TPB={target_tpb})")
    except Exception as e:
        print(f"ERROR al guardar el MIDI: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
