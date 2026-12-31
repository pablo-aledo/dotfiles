#!/usr/bin/env python3
"""
midi2yaml.py — Midi2Yaml: convierte fragmentos MIDI a sintaxis de
partitura.yaml
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
Lee un MIDI generado por cualquier herramienta del ecosistema y produce
bloques YAML listos para insertar en partitura.yaml: melodia, armonia
y/o marcato, en la sintaxis [compas, beat, duracion, nota, velocidad].

NOTAS DE USO:
  · Los nombres de nota usan la convención del ecosistema:
    C4, Cs4 (Do#4), Ds3 (Re#3), Bb3 (Sib3), Fs4 (Fa#4)
  · Con --modo todos genera los tres bloques: melodia + armonia + marcato
  · El track con más notas se usa como melodía; el resto como armonía
  · Usa --track para forzar un track concreto como melodía

────────────────────────────────────────────────────────────────────────────
Entradas y salidas
────────────────────────────────────────────────────────────────────────────
  Imprime por stdout el bloque YAML listo para pegar en partitura.yaml.
  Formato melodia:  [compas, beat, duracion, nota, velocidad]
  Formato armonia:  {compas: N, acorde: X, grado: "?", funcion: auto}
  Formato marcato:  notas_bajo: [nota, ...]  (una por compás)

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
  --compas-inicio N   Compás real de inicio en la partitura (default: 1)
  --bpm N             Tempo en BPM (default: detectado del MIDI)
  --compas 4/4        Compás de la obra (default: 4/4)
  --modo M            Qué extraer: melodia | armonia | marcato | todos
                      (default: melodia)
  --track N           Track MIDI a usar como melodía (default: auto)
  --umbral-silencio F Duración mínima de nota en beats (default: 0.0625)
  --redondear F       Cuantizar beats a múltiplo de F (default: 0.25)
  --preview           Mostrar estructura sin generar YAML
  --verbose           Informe detallado del análisis

── Otras opciones del parser ──
  -o, --output FILE           Escribe el YAML generado en FILE (crea el
                              directorio si no existe) en lugar de imprimirlo
                              por stdout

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
midi              file  io=in ext=mid required  # Ruta al archivo MIDI de entrada
--compas-inicio   int   default=1  # Compás real de inicio en la partitura
--bpm             float unit=BPM  # Tempo en BPM
--compas          str   default=4/4  # Compás de la obra, ej: 4/4 3/4
--modo            enum  default=melodia values=melodia|armonia|marcato|todos  # Qué extraer
--track           int    # Índice del track a usar como melodía
--umbral-silencio float default=0.0625 unit=tiempos  # Duración mínima de nota en beats
--redondear       float default=0.25  # Cuantizar beats a múltiplo de F
--preview         bool  default=false  # Mostrar estructura sin generar YAML
--output          file  io=out ext=yaml,yml alias=-o  # Escribe el YAML generado en FILE (crea el…
--verbose         bool  default=false  # Informe detallado del análisis
--skyline         bool  default=false  # Si la pista de melodía es polifónica, conserva solo la nota más aguda de cada ataque
--strict          bool  default=false  # rc=3 (sin emitir YAML) si la melodía es polifónica y no se ha pedido --skyline
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
  python midi2yaml.py fragmento.mid
  python midi2yaml.py fragmento.mid --compas-inicio 15
  python midi2yaml.py fragmento.mid --modo melodia
  python midi2yaml.py fragmento.mid --modo armonia
  python midi2yaml.py fragmento.mid --modo todos
  python midi2yaml.py fragmento.mid --compas-inicio 9 --bpm 72
  python midi2yaml.py fragmento.mid --track 0
  python midi2yaml.py fragmento.mid --umbral-silencio 0.25
  python midi2yaml.py fragmento.mid --redondear 0.125
  python midi2yaml.py fragmento.mid --compas-inicio 15 --preview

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
    from mido import MidiFile
except ImportError:
    print("ERROR: pip install mido")
    sys.exit(1)


TPB_REF = 480   # ticks per beat de referencia


# ══════════════════════════════════════════════════════════════════════════════
#  CONVERSIÓN DE NOTAS
# ══════════════════════════════════════════════════════════════════════════════

NOTE_NAMES  = ['C', 'Cs', 'D', 'Ds', 'E', 'F', 'Fs', 'G', 'Gs', 'A', 'As', 'B']
FLAT_NAMES  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']

# Pitch classes que suenan mejor con bemol en contexto menor (Re menor)
PREFER_FLAT = {1, 3, 6, 8, 10}   # Db Eb Gb Ab Bb


def midi_to_note(n: int, usar_bemoles: bool = True) -> str:
    """Convierte número MIDI a nombre en convención del ecosistema.

    Ejemplos: 50→D3, 61→Cs4, 58→Bb3, 66→Fs4
    Usa bemoles para alteraciones típicas de tonalidades menores.
    """
    pc = n % 12
    octave = (n // 12) - 1
    if usar_bemoles and pc in PREFER_FLAT:
        return f"{FLAT_NAMES[pc]}{octave}"
    return f"{NOTE_NAMES[pc]}{octave}"


def ticks_to_beats(ticks: int, tpb: int) -> float:
    """Convierte ticks MIDI a beats."""
    return ticks / tpb


def redondear_beat(beat: float, resolucion: float) -> float:
    """Cuantiza un valor de beat al múltiplo más cercano de resolucion."""
    if resolucion <= 0:
        return round(beat, 4)
    return round(round(beat / resolucion) * resolucion, 4)


# ══════════════════════════════════════════════════════════════════════════════
#  LECTURA DE MIDI
# ══════════════════════════════════════════════════════════════════════════════

def detectar_tempo(mid: MidiFile) -> float:
    """Extrae el primer tempo del MIDI. Devuelve BPM."""
    for track in mid.tracks:
        for msg in track:
            if msg.type == 'set_tempo':
                return mido.tempo2bpm(msg.tempo)
    return 120.0


def extraer_notas_track(track, tpb: int, sin_percusion: bool = False) -> list:
    """Extrae notas con tiempo absoluto en ticks de un track MIDI.

    Devuelve lista de (tick_on, tick_off, pitch, velocity).
    """
    abs_tick = 0
    activas  = {}   # pitch → (tick_on, velocity)
    notas    = []

    for msg in track:
        abs_tick += msg.time
        if sin_percusion and getattr(msg, 'channel', None) == 9:
            continue
        if msg.type == 'note_on' and msg.velocity > 0:
            activas[msg.note] = (abs_tick, msg.velocity)
        elif msg.type == 'note_off' or (msg.type == 'note_on' and msg.velocity == 0):
            if msg.note in activas:
                t_on, vel = activas.pop(msg.note)
                notas.append((t_on, abs_tick, msg.note, vel))

    # Cerrar notas que quedaron abiertas al final del track
    for pitch, (t_on, vel) in activas.items():
        notas.append((t_on, abs_tick + tpb, pitch, vel))

    return sorted(notas, key=lambda x: x[0])


def fraccion_polifonica(notas: list) -> float:
    """Fracción de ataques que caen en un tick con más de una nota."""
    por_tick = {}
    for (t_on, _t_off, _p, _v) in notas:
        por_tick[t_on] = por_tick.get(t_on, 0) + 1
    total = sum(por_tick.values())
    return sum(v for v in por_tick.values() if v > 1) / total if total else 0.0


def skyline(notas: list) -> list:
    """Conserva la nota más aguda de cada ataque (melodía monofónica)."""
    mejor = {}
    for n in notas:
        if n[0] not in mejor or n[2] > mejor[n[0]][2]:
            mejor[n[0]] = n
    return sorted(mejor.values(), key=lambda x: x[0])


def elegir_track_melodia(mid: MidiFile, track_forzado: int = None) -> int:
    """Elige la pista melódica, o usa track_forzado.

    Criterio (por orden): 1) nombre de pista semántico (melody/melodía/lead/vocal/
    voz); 2) entre las pistas NO percusivas (canal 10), la de más notas; 3) si solo
    hay percusión, la de más notas. Avisa por stderr cuando la elegida es claramente
    polifónica (probablemente armonía): usar --track para forzarla.
    """
    if track_forzado is not None:
        return track_forzado
    info = []
    for i, track in enumerate(mid.tracks):
        ons = [msg for msg in track if msg.type == 'note_on' and msg.velocity > 0]
        if not ons:
            continue
        perc = any(m.channel == 9 for m in ons)
        nombre = (track.name or '').casefold()
        semantico = any(k in nombre for k in ('melod', 'melody', 'lead', 'vocal', 'voz'))
        info.append((i, len(ons), perc, semantico))
    if not info:
        return 0
    sem = [r for r in info if r[3] and not r[2]]
    nop = [r for r in info if not r[2]]
    pool = sem or nop or info
    idx = max(pool, key=lambda r: r[1])[0]
    # aviso de polifonía: ataques simultáneos (mismo tick) en >30 % de los ataques
    ticks, abs_t = {}, 0
    for msg in mid.tracks[idx]:
        abs_t += msg.time
        if msg.type == 'note_on' and msg.velocity > 0:
            ticks[abs_t] = ticks.get(abs_t, 0) + 1
    total = sum(ticks.values())
    if total and sum(v for v in ticks.values() if v > 1) / total > 0.3:
        print(f"AVISO: la pista {idx} elegida como melodía es muy polifónica "
              f"(posible armonía); use --track N para forzar otra.", file=sys.stderr)
    return idx


# ══════════════════════════════════════════════════════════════════════════════
#  CONVERSIÓN A COMPÁS / BEAT
# ══════════════════════════════════════════════════════════════════════════════

def tick_a_compas_beat(tick: int, tpb: int, beats_por_compas: float,
                        compas_inicio: int) -> tuple:
    """Convierte tick absoluto a (compas_real, beat).

    compas_inicio: número de compás real en la partitura (ej: 15).
    beat: 0.0 = primer tiempo del compás.
    """
    beats_totales  = tick / tpb
    compas_relativo = int(beats_totales // beats_por_compas)
    beat            = beats_totales % beats_por_compas
    compas_real     = compas_inicio + compas_relativo
    return compas_real, beat


# ══════════════════════════════════════════════════════════════════════════════
#  INFERENCIA DE ACORDES
# ══════════════════════════════════════════════════════════════════════════════

_NOMBRES_PC = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
# tríadas mayores y menores antes que las séptimas (desempate) para las 12 fundamentales
CHORD_TEMPLATES = {
    nombre + sufijo: {(pc + i) % 12 for i in intervalos}
    for sufijo, intervalos in (('', (0, 4, 7)), ('m', (0, 3, 7)), ('7', (0, 4, 7, 10)), ('m7', (0, 3, 7, 10)))
    for pc, nombre in enumerate(_NOMBRES_PC)
}
CHORD_TEMPLATES['Eo7'] = {4, 7, 10, 2}


def inferir_acorde(pcs: set) -> str:
    """Infiere el acorde más probable dado un conjunto de pitch classes."""
    if not pcs:
        return '?'
    mejor       = '?'
    mejor_score = -1
    for nombre, template in CHORD_TEMPLATES.items():
        interseccion = len(pcs & template)
        score = interseccion / max(len(template), len(pcs))
        if score > mejor_score:
            mejor_score = score
            mejor       = nombre
    return mejor if mejor_score > 0.4 else '?'


def extraer_acordes_por_compas(tracks_armonia: list, tpb: int,
                                beats_por_compas: float,
                                compas_inicio: int,
                                n_compases: int) -> list:
    """Agrupa notas por compás e infiere el acorde de cada uno."""
    notas_por_compas = {
        c: set()
        for c in range(compas_inicio, compas_inicio + n_compases)
    }
    for track in tracks_armonia:
        notas = extraer_notas_track(track, tpb, sin_percusion=True)
        for (t_on, t_off, pitch, vel) in notas:
            # la nota cuenta en todos los compases donde suena (margen 1/8 de
            # pulso para no contar colas de ligado ni anticipaciones)
            margen = min(tpb // 8, max(0, (t_off - t_on - 1) // 2))
            c0, _ = tick_a_compas_beat(t_on + margen, tpb, beats_por_compas,
                                        compas_inicio)
            c1, _ = tick_a_compas_beat(t_off - 1 - margen, tpb, beats_por_compas,
                                        compas_inicio)
            for compas in range(c0, c1 + 1):
                if compas in notas_por_compas:
                    notas_por_compas[compas].add(pitch % 12)

    acordes = []
    for compas in sorted(notas_por_compas):
        pcs    = notas_por_compas[compas]
        acorde = inferir_acorde(pcs)
        acordes.append({'compas': compas, 'acorde': acorde})
    return acordes


# ══════════════════════════════════════════════════════════════════════════════
#  GENERADORES DE BLOQUES YAML
# ══════════════════════════════════════════════════════════════════════════════

def generar_bloque_melodia(notas: list, tpb: int, beats_por_compas: float,
                            compas_inicio: int, umbral: float,
                            resolucion: float, verbose: bool) -> str:
    """Genera el bloque 'melodia:' en sintaxis YAML del ecosistema."""
    lineas = ["        melodia:"]
    compas_actual = None

    for (t_on, t_off, pitch, vel) in notas:
        dur_beats = ticks_to_beats(t_off - t_on, tpb)
        if dur_beats < umbral:
            if verbose:
                print(f"  [omitida] {midi_to_note(pitch)} "
                      f"dur={dur_beats:.3f} < umbral={umbral}", file=sys.stderr)
            continue

        # cuantizar el tiempo absoluto antes de separar compás/beat
        t_q = redondear_beat(ticks_to_beats(t_on, tpb), resolucion)
        compas, beat = tick_a_compas_beat(t_q * tpb, tpb, beats_por_compas,
                                           compas_inicio)
        beat_r  = redondear_beat(beat, resolucion)
        dur_r   = redondear_beat(dur_beats, resolucion)
        dur_r   = max(resolucion, dur_r)   # duración mínima = resolución
        nota_str = midi_to_note(pitch)

        if compas != compas_actual:
            lineas.append(f"          # c.{compas}")
            compas_actual = compas

        lineas.append(
            f"          - [{compas}, {beat_r}, {dur_r}, {nota_str}, {vel}]"
        )

        if verbose:
            print(f"  c.{compas} beat={beat_r} dur={dur_r} "
                  f"{nota_str} vel={vel}", file=sys.stderr)

    return "\n".join(lineas)


def generar_bloque_armonia(acordes: list) -> str:
    """Genera el bloque 'armonia:' en sintaxis YAML del ecosistema."""
    lineas = ["        armonia:"]
    for item in acordes:
        c = item['compas']
        a = item['acorde']
        lineas.append(
            f"          - {{compas: {c}, acorde: {a}, "
            f"grado: \"?\", funcion: auto}}"
        )
    return "\n".join(lineas)


def generar_bloque_marcato(notas: list, tpb: int, beats_por_compas: float,
                            compas_inicio: int, n_compases: int) -> str:
    """Genera el campo 'notas_bajo:' del marcato — una nota grave por compás."""
    notas_por_compas = {}
    for (t_on, t_off, pitch, vel) in notas:
        compas, _ = tick_a_compas_beat(t_on, tpb, beats_por_compas,
                                        compas_inicio)
        if compas not in notas_por_compas or pitch < notas_por_compas[compas]:
            notas_por_compas[compas] = pitch

    notas_bajo = []
    for c in range(compas_inicio, compas_inicio + n_compases):
        if c in notas_por_compas:
            notas_bajo.append(midi_to_note(notas_por_compas[c]))
        else:
            notas_bajo.append('D2')   # fallback: tónica de Re menor

    return f"          notas_bajo: [{', '.join(notas_bajo)}]"


# ══════════════════════════════════════════════════════════════════════════════
#  PREVIEW
# ══════════════════════════════════════════════════════════════════════════════

def mostrar_preview(mid: MidiFile, bpm: float, num: int, den: int,
                     beats_por_compas: float, track_melodia: int) -> None:
    """Muestra un resumen del MIDI sin generar YAML."""
    tpb = mid.ticks_per_beat
    total_ticks = max(
        (sum(msg.time for msg in track) for track in mid.tracks),
        default=0
    )
    total_beats   = total_ticks / tpb
    total_compases = max(1, math.ceil(total_beats / beats_por_compas))

    print(f"\n── PREVIEW ──────────────────────────────────────────────")
    print(f"  Tracks      : {len(mid.tracks)}")
    print(f"  TPB         : {tpb}")
    print(f"  Tempo       : {bpm:.1f} BPM")
    print(f"  Compás      : {num}/{den}  ({beats_por_compas} beats/compás)")
    print(f"  Duración    : ~{total_compases} compases / {total_beats:.1f} beats")
    print(f"  Track mel.  : {track_melodia}")
    print()
    for i, track in enumerate(mid.tracks):
        n_notas = sum(
            1 for m in track if m.type == 'note_on' and m.velocity > 0
        )
        marca = " ← melodía" if i == track_melodia else ""
        nombre_track = track.name or "(sin nombre)"
        print(f"  Track {i:2d}: {nombre_track:24s}  {n_notas:4d} notas{marca}")
    print(f"────────────────────────────────────────────────────────\n")


# ══════════════════════════════════════════════════════════════════════════════
#  PARSER
# ══════════════════════════════════════════════════════════════════════════════

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Convierte un MIDI a sintaxis de partitura.yaml",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("midi",
                   help="Ruta al archivo MIDI de entrada")
    p.add_argument("--compas-inicio", type=int, default=1, metavar="N",
                   help="Compás real de inicio en la partitura (default: 1)")
    p.add_argument("--bpm", type=float, default=None,
                   help="Tempo en BPM (default: detectado del MIDI)")
    p.add_argument("--compas", default="4/4", metavar="N/N",
                   help="Compás de la obra, ej: 4/4  3/4 (default: 4/4)")
    p.add_argument("--modo", default="melodia",
                   choices=["melodia", "armonia", "marcato", "todos"],
                   help="Qué extraer (default: melodia)")
    p.add_argument("--track", type=int, default=None,
                   help="Índice del track a usar como melodía (default: auto)")
    p.add_argument("--umbral-silencio", type=float, default=0.0625,
                   metavar="F",
                   help="Duración mínima de nota en beats (default: 0.0625)")
    p.add_argument("--redondear", type=float, default=0.25, metavar="F",
                   help="Cuantizar beats a múltiplo de F (default: 0.25)")
    p.add_argument("--preview", action="store_true",
                   help="Mostrar estructura sin generar YAML")
    p.add_argument("-o", "--output", default=None, metavar="FILE",
                   help="Escribe el YAML generado en FILE (crea el directorio si "
                        "no existe) en lugar de imprimirlo por stdout")
    p.add_argument("--skyline", action="store_true",
                   help="Si la pista de melodía es polifónica, conserva solo la nota "
                        "más aguda de cada ataque (así 'melodia:' es monofónica)")
    p.add_argument("--strict", action="store_true",
                   help="rc=3 (sin emitir YAML) si la melodía es polifónica y no se "
                        "ha pedido --skyline")
    p.add_argument("--verbose", action="store_true",
                   help="Informe detallado del análisis")
    return p


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════════

def main():
    parser = build_parser()
    args   = parser.parse_args()

    # ── Cargar MIDI ──────────────────────────────────────────────
    if not os.path.isfile(args.midi):
        print(f"ERROR: no se encuentra el archivo: {args.midi}")
        sys.exit(1)

    try:
        mid = MidiFile(args.midi)
    except Exception as e:
        print(f"ERROR al leer el MIDI: {e}")
        sys.exit(1)

    tpb = mid.ticks_per_beat

    # ── Parámetros ───────────────────────────────────────────────
    bpm = args.bpm or detectar_tempo(mid)

    try:
        num_str, den_str = args.compas.split("/")
        num, den = int(num_str), int(den_str)
    except ValueError:
        print(f"ERROR: formato de compás no válido: '{args.compas}'  "
              f"(usar ej: 4/4  o  3/4)")
        sys.exit(1)

    beats_por_compas = num * (4.0 / den)
    track_melodia    = elegir_track_melodia(mid, args.track)

    # ── Preview ──────────────────────────────────────────────────
    if args.preview:
        mostrar_preview(mid, bpm, num, den, beats_por_compas, track_melodia)
        return

    # ── Extraer notas de melodía ─────────────────────────────────
    notas_mel = extraer_notas_track(mid.tracks[track_melodia], tpb)

    # Polifonía en la melodía (también con --track forzado, donde elegir_track_melodia
    # no avisa): 'melodia:' debe ser monofónica para sus consumidores.
    if args.modo in ("melodia", "todos"):
        frac = fraccion_polifonica(notas_mel)
        if args.skyline:
            n0 = len(notas_mel)
            notas_mel = skyline(notas_mel)
            if frac > 0 and args.verbose:
                print(f"[INFO] --skyline: {n0} → {len(notas_mel)} notas", file=sys.stderr)
        elif frac > 0.3:
            if args.strict:
                print(f"[ERROR] la pista {track_melodia} es polifónica "
                      f"({frac:.0%} de ataques simultáneos): 'melodia:' no sería "
                      f"monofónica. Use --skyline o --modo armonia.", file=sys.stderr)
                sys.exit(3)
            if args.track is not None:
                print(f"AVISO: la pista {track_melodia} es polifónica ({frac:.0%} de "
                      f"ataques simultáneos); 'melodia:' mezclará acordes. "
                      f"Use --skyline para quedarse con la voz aguda.", file=sys.stderr)

    # Calcular número de compases totales
    if notas_mel:
        tick_max = max(t_off for (_, t_off, _, _) in notas_mel)
    else:
        tick_max = sum(
            sum(msg.time for msg in track) for track in mid.tracks
        )
    total_beats = ticks_to_beats(tick_max, tpb)
    n_compases  = max(1, math.ceil(total_beats / beats_por_compas))

    if args.verbose:
        print(f"\n[INFO] BPM={bpm:.1f}  compás={num}/{den}  "
              f"beats/compás={beats_por_compas}", file=sys.stderr)
        print(f"[INFO] track melodía={track_melodia}  "
              f"notas={len(notas_mel)}  compases≈{n_compases}",
              file=sys.stderr)

    # ── Tracks de armonía (todos menos el de melodía) ────────────
    tracks_arm = [t for i, t in enumerate(mid.tracks) if i != track_melodia]

    # ── Generar bloques según modo ───────────────────────────────
    bloques = []

    if args.modo in ("melodia", "todos"):
        bloques.append(generar_bloque_melodia(
            notas_mel, tpb, beats_por_compas,
            args.compas_inicio, args.umbral_silencio,
            args.redondear, args.verbose
        ))

    if args.modo in ("armonia", "todos"):
        fuentes_arm = tracks_arm if tracks_arm else [mid.tracks[track_melodia]]
        acordes = extraer_acordes_por_compas(
            fuentes_arm, tpb, beats_por_compas,
            args.compas_inicio, n_compases
        )
        bloques.append(generar_bloque_armonia(acordes))

    if args.modo in ("marcato", "todos"):
        fuentes_arm = tracks_arm if tracks_arm else [mid.tracks[track_melodia]]
        notas_arm   = []
        for t in fuentes_arm:
            notas_arm.extend(extraer_notas_track(t, tpb, sin_percusion=True))
        notas_arm.sort(key=lambda x: x[0])
        bloques.append(generar_bloque_marcato(
            notas_arm, tpb, beats_por_compas,
            args.compas_inicio, n_compases
        ))

    # ── Cabecera informativa ─────────────────────────────────────
    nombre = os.path.basename(args.midi)
    texto = (f"        # ── generado por midi2yaml.py desde {nombre} ──\n"
             f"        # compas-inicio: {args.compas_inicio}  "
             f"bpm: {bpm:.1f}  modo: {args.modo}\n\n"
             + "\n\n".join(bloques) + "\n")
    if args.output:
        # Contrato de la suite: la salida crea su directorio padre.
        d = os.path.dirname(os.path.abspath(args.output))
        os.makedirs(d, exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(texto)
        print(f"[OK] YAML → {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(texto)


if __name__ == "__main__":
    main()
