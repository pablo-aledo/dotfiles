#!/usr/bin/env python3
r"""
ace_composer.py — ACE Composer: canciones completas con ACE Music V1 Flash
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
ACE Music V1 Flash genera canciones completas (hasta 10 min, 48 kHz estéreo,
voz en ~30 idiomas o instrumental) a partir de una descripción y, si se quiere,
una letra.  Todo corre en local.

ARQUITECTURA INTERNA (tres modelos en cadena, el audio se emite mientras se escribe):
  LM en bucle (Qwen3.5 2B)  — escribe un plan (tempo, tonalidad, compás, idioma,
                              duración), una partitura opcional en notación ABC
                              y después 25 tokens de música por segundo
  DSpark (drafter)          — modelo borrador que acelera el LM (propone varios
                              tokens; el LM conserva los que habría muestreado)
  DiT 2B + decoder          — convierten los tokens en audio, una ventana de
                              30.72 s cada vez

Este script sustituye al programa original `acemusic` (servicio en Rust + web +
app de escritorio) por un único programa Python con subcomandos, igual que
yue_composer.py.  Usa SOLO el paquete Python `acemusic/` de ACE: lanza en
procesos aparte el worker del LM y el del audio (DiT + decoder) y ejecuta el
pipeline de ACE dentro de este mismo proceso.  No hace falta servicio residente.

QUÉ INCLUYE: install, check, examples, generate, cover, retake, score, export,
list, show, rm.
QUÉ NO INCLUYE (existe en `acemusic`, no aquí): servicio HTTP y página web,
app de escritorio, pause/resume entre procesos, biblioteca de prompts guardados,
subida de canciones, `profile` (benchmark) y varias canciones simultáneas.
Los modelos se cargan en cada ejecución y se descargan al terminar (unos
segundos a un minuto según la máquina); para muchas canciones seguidas, usa el
servicio original.

CONFIGURACIÓN DE RUTAS (por orden de prioridad):
  Código de ACE   1. --ace-dir   2. ACE_SRC   3. junto a este script
                  (carpeta con acemusic/, o ACE-Music-V1-Flash-main/)  4. ~/.ace/src
  Modelos         1. --model-dir 2. ACE_MODEL_DIR 3. la carpeta que ya use una
                  instalación de acemusic (~/.config/acemusic/settings.json)
                  4. ~/.ace/models
  Canciones       1. --out       2. ACE_OUT_DIR   3. ~/.ace/songs
  SheetSage2      1. --sheetsage2 2. ACE_SHEETSAGE2 3. la guardada por acemusic

CONFIGURACIÓN AUTOMÁTICA POR HARDWARE (equivale a `acemusic hardware`):
  Apple silicon   MLX para los tres modelos; LM a 4 bits; chips Max/Ultra generan
                  en streaming, el resto en modo staged
  NVIDIA          vLLM (LM) + PyTorch (DiT y decoder); precisión y conmutadores
                  de memoria según la VRAM:
                     4 GB int4 staged · 6 GB int4 staged · 8 GB int4 (fp8 en
                     RTX 40, mxfp8 en RTX 50) · 10 GB int8 · 12 GB int8 ·
                     16–20 GB int8 · ≥ 24 GB bf16
  AMD / otros     PyTorch; tienes que preparar tú el entorno ROCm
  --no-auto-config desactiva todo esto; las variables ACEMUSIC_LOW_VRAM,
  ACEMUSIC_SPLIT_VOCAB, ACEMUSIC_DECODER_HALF y ACEMUSIC_AUDIO_VRAM_GIB que
  definas en el entorno siempre tienen prioridad.

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  install      — Descarga el código de ACE, instala dependencias y modelos
  check        — Verifica entorno: código, dependencias, GPU, modelos
  examples     — Lista/vuelca los 200 ejemplos incluidos (descripción + letra)
  generate     — Descripción (+ letra) → canción completa
  cover        — Nuevo arreglo conservando melodía y acordes de otra canción
  retake       — Conserva el principio de una canción y reescribe el resto
  score        — Partitura de una canción o audio (ABC, MIDI, MusicXML)
  export       — Guarda una canción de la biblioteca como FLAC, MP3 o WAV
  list / show  — Biblioteca de canciones y detalle de una
  rm           — Borra una canción de la biblioteca

Una canción es una carpeta bajo --out con su estado (state.npz), el audio sin
procesar (audio.f32), eventos y logs.  Se identifica por su ID, por un prefijo
único del ID o por `last` (la más reciente).

────────────────────────────────────────────────────────────────────────────
Opciones
────────────────────────────────────────────────────────────────────────────
OPCIONES GENERATE (las comparten cover y retake en lo que aplica):
    --caption TEXTO     Descripción: estilo, instrumentos, ánimo, voz, tempo
    --caption-file FILE Descripción desde fichero (análogo a --genre de yue)
    --example ID        Descripción y letra de un ejemplo incluido
    --lyrics TEXTO      Letra con etiquetas [Verse] [Chorus]… (sin letra: instrumental)
    --lyrics-file FILE  Letra desde fichero ('-' = stdin)
    --duration SEG      Duración objetivo, máx. 600 (default: la decide el modelo)
    --seed N            Semilla (default: aleatoria; queda guardada con la canción)
    --abc               Escribir primero una partitura ABC y seguirla
    --score FILE        Partitura ABC a seguir (ver cover)
    --whole-song        Renderizar el audio una vez al final, sin streaming
    --output FILE       Audio de salida (default: ace_output.flac)
    --format FMT        flac | mp3 | wav (default: por la extensión)
    --score-output FILE Partitura (.abc, .mid, .musicxml); default: junto al audio
    --listen            Reproducir el resultado al terminar
    --no-keep           Borrar la sesión al terminar

CONTROL DEL MODELO (avanzado):
    --sampler S  --steps N  --cfg-scale F  --redo N
    --bpm F  --key TONO  --timesignature N
    --sampling ETAPA.PARAM=VALOR   (repetible; etapas plan|abc|music)

EJECUCIÓN:
    --backend B  --lm-backend B  --precision P  --staged  --no-auto-config
    --audio-device D  --lm-device D  --kv-cache-memory-bytes N
    --gpu-memory-utilization F  --draft-text N  --draft-music N
    --quiet  --verbose  --json

RUTAS:  --model-dir  --ace-dir  --out

────────────────────────────────────────────────────────────────────────────
Parámetros (spec)
────────────────────────────────────────────────────────────────────────────
Una línea por parámetro: <nombre> <tipo> [clave=valor …] [# descripción].
Tipos: int float str bool enum file dir list kv. Claves: default min max typical
unit values of io ext format required advanced when excludes alias. Sin min/max =
sin límite conocido. Se verifica contra el argparse con «suite_index.py lint
--check spec-vs-code». Las opciones de [*] valen para todo comando que las
declare; una sección de comando tiene prioridad sobre [*].

@params v1
[*]
--model-dir             dir   io=in  # Directorio de modelos
--ace-dir               dir   io=in  # Carpeta con el código de ACE (la que contiene acemusic/)
--out                   dir   io=out # Biblioteca de canciones
--backend               enum  values=mlx|pytorch|cpp  # Backend de audio (DiT y decoder)
--lm-backend            enum  values=mlx|vllm|transformers|cpp|nanovllm  # Runtime del modelo de lenguaje
--precision             enum  values=bf16|int8|int4|fp8|mxfp8  # Precisión del LM
--staged                bool  default=false  # Terminar el LM antes de cargar DiT y decoder
--no-auto-config        bool  default=false  # No aplicar el plan automático por hardware
--audio-device          str   # Dispositivo PyTorch de DiT y decoder
--lm-device             str   # Dispositivo del LM (transformers/nanovllm)
--kv-cache-memory-bytes int   min=0 advanced  # Presupuesto de KV cache de vLLM
--gpu-memory-utilization float min=0 max=1 advanced  # Fracción de GPU para vLLM
--draft-text            int   min=0 max=8 advanced  # Propuestas del drafter en texto
--draft-music           int   min=0 max=8 advanced  # Propuestas del drafter en música
--quiet                 bool  default=false  # Logs de workers solo a fichero
--verbose               bool  default=false  # Informe detallado de progreso
--json                  bool  default=false  # Resultado como JSON en stdout
--caption               str   # Descripción de la canción
--caption-file          file  io=in ext=txt  # Descripción desde fichero
--example               str   # ID de un ejemplo incluido
--lyrics                str   # Letra con etiquetas [Verse] [Chorus]…
--lyrics-file           file  io=in ext=txt  # Letra desde fichero
--duration              float min=0.08 max=600 unit=s typical=150  # Duración objetivo
--seed                  int   # Semilla
--abc                   bool  default=false  # Escribir primero una partitura ABC
--whole-song            bool  default=false  # Renderizar el audio una vez al final
--sampler               enum  default=ab3 values=euler|euler50|euler16|ab3 advanced  # Solver del DiT
--steps                 int   min=1 max=100 advanced  # Pasos del DiT (default: el del solver; ab3=15)
--cfg-scale             float default=1.0 min=1 max=20 advanced  # Guía del DiT
--redo                  enum  default=16 values=12|16|32 advanced  # Fotogramas re-renderizados entre ventanas
--bpm                   float min=0.08 max=300 unit=bpm  # Tempo fijo
--key                   str   # Tonalidad fija (p. ej. "D minor")
--timesignature         str   # Compás fijo (numerador)
--sampling              list  of=kv advanced  # Muestreo del LM: ETAPA.PARAM=VALOR (repetible)
--format                enum  values=flac|mp3|wav  # Formato del audio
--score-output          file  io=out  # Dónde guardar la partitura (.abc/.mid/.musicxml)
--listen                bool  default=false  # Reproducir el resultado al terminar
--sheetsage2            dir   io=in  # Carpeta de SheetSage2
--melody-only           bool  default=false  # Transcribir sin acordes
--no-keep               bool  default=false  # Borrar la sesión al terminar
[install]
--model-dir  dir   io=in  # Directorio de instalación de modelos
--ace-dir    dir   io=in  # Dónde está o dónde instalar el código de ACE
--precision  enum  values=bf16|int8|int4|fp8|mxfp8  # Precisión del LM a descargar
--lm-backend enum  values=mlx|vllm|nanovllm|transformers|cpp  # Runtime para el que preparar
--source     enum  default=huggingface values=huggingface|modelscope  # Hub de modelos
--extras     str   # Extras de pyproject (mlx,pytorch,vllm,encoder-quant) o 'none'
--no-src     bool  default=false  # No descargar el código de ACE
--no-deps    bool  default=false  # No instalar dependencias Python
--no-models  bool  default=false  # No descargar modelos
--dry-run    bool  default=false  # Mostrar lo que se haría sin hacerlo
[check]
--model-dir  dir   io=in  # Directorio de modelos a verificar
--ace-dir    dir   io=in  # Código de ACE
--precision  enum  values=bf16|int8|int4|fp8|mxfp8  # Precisión del LM a verificar
--lm-backend enum  values=mlx|vllm|nanovllm|transformers|cpp  # Runtime a verificar
--sheetsage2 dir   io=in  # Carpeta de SheetSage2 a comprobar
[examples]
id               str   # ID del ejemplo a mostrar
--language       str   # Idioma (en, es, zh, ja…) o 'instrumental'
--style          str   # Filtrar por estilo (contiene)
--family         str   # Filtrar por familia (contiene)
--write-caption  file  io=out ext=txt  # Con un ID: volcar la descripción
--write-lyrics   file  io=out ext=txt  # Con un ID: volcar la letra
--ace-dir        dir   io=in  # Código de ACE
--json           bool  default=false  # Salida como JSON
[generate]
--score   file  io=in ext=abc  # Partitura ABC a seguir en vez de escribir una
--output  file  default=ace_output.flac io=out  # Audio de salida (flac|mp3|wav)
[cover]
--reference file  io=in  # Audio de la canción original (SheetSage2 lo transcribe)
--score     file  io=in ext=abc  # Partitura ABC ya hecha, en lugar de --reference
--output    file  default=ace_cover.flac io=out  # Audio de salida (flac|mp3|wav)
[retake]
song      str    required  # ID, prefijo único o 'last'
--at      float  required unit=s min=0  # Segundo hasta el que se conserva el audio
--seed    int    # Semilla de la nueva versión
--output  file   default=ace_retake.flac io=out  # Audio de salida (flac|mp3|wav)
[score]
--song        str   excludes=--audio  # Canción de la biblioteca (ID, prefijo o 'last')
--audio       file  io=in excludes=--song  # Audio a transcribir con SheetSage2
--output      file  io=out  # Salida; formato por extensión (.abc .mid .musicxml)
--format      enum  values=abc|midi|musicxml  # Formato de la partitura
[export]
song      str   required  # ID, prefijo único o 'last'
--output  file  default=ace_output.flac io=out  # Audio de salida (flac|mp3|wav)
[list]
--limit   int   default=20 min=0  # Máximo de canciones (0 = todas)
[show]
song       str   required  # ID, prefijo único o 'last'
--caption  bool  default=false  # Solo la descripción
--lyrics   bool  default=false  # Solo la letra
--score    bool  default=false  # Solo la partitura ABC
[rm]
song   str   required  # ID o prefijo único
--yes  bool  default=false  # No pedir confirmación
@end

────────────────────────────────────────────────────────────────────────────
Ejemplos de uso
────────────────────────────────────────────────────────────────────────────
── USO RÁPIDO ──
  # 1. Instalar (una sola vez): código + dependencias + modelos según tu GPU
  python ace_composer.py install
  python ace_composer.py install --dry-run
  python ace_composer.py install --ace-dir ~/ACE-Music-V1-Flash-main --no-src

  # 2. Verificar
  python ace_composer.py check

  # 3. Generar una canción:
  python ace_composer.py generate --caption "warm indie folk, soft female vocal"
  python ace_composer.py generate --caption-file genre.txt --lyrics-file letra.txt \
      --duration 150 --seed 42 --output cancion.flac --listen
  python ace_composer.py generate --example 009 --output duo.mp3

  # 4. Con partitura ABC (se guarda junto al audio):
  python ace_composer.py generate --caption "acoustic guitar ballad" --abc

  # 5. Partir de ejemplos y retocarlos:
  python ace_composer.py examples --language en --style jazz
  python ace_composer.py examples 009 --write-caption cap.txt --write-lyrics letra.txt

  # 6. Variaciones y exportación:
  python ace_composer.py list
  python ace_composer.py retake last --at 30 --seed 43 --output variacion.flac
  python ace_composer.py export 71e7e6b0 --output cancion.mp3
  python ace_composer.py score --song last --output cancion.mid

  # 7. Cover (necesita SheetSage2 para transcribir un audio):
  python ace_composer.py cover --reference original.flac \
      --caption "jazz trio, brushed drums, gentle vocal" --sheetsage2 ~/sheetsage2

────────────────────────────────────────────────────────────────────────────
Dependencias
────────────────────────────────────────────────────────────────────────────
REQUISITOS: Python ≥ 3.12; ~13 GB de disco para los modelos; GPU desde 4 GB
(NVIDIA), Apple silicon, o AMD con entorno ROCm propio.

── LO QUE INSTALA `install` ──
  Las dependencias de pyproject.toml de ACE (numpy scipy soundfile transformers
  loguru safetensors tinytag py3langid …) más el extra que toque:
    Apple silicon → mlx          NVIDIA/Linux → pytorch + vllm
    NVIDIA/Windows → vllm (instala antes PyTorch CUDA)
  y huggingface_hub para descargar.  Se recomienda un venv.

── OPCIONALES ──
  abc2midi, abc2xml   exportar partituras a MIDI / MusicXML
  ffmpeg              leer M4A/AAC como referencia de cover
  SheetSage2          audio → partitura (cover y `score --audio`); licencia
                      CC BY-NC 4.0, se instala aparte en su propio entorno

Licencias: el código de ACE es Apache 2.0; los pesos del modelo siguen la
«ACE Music v1 Flash Community License Agreement» (ver su repositorio en HF).
"""

import sys
import os
import json
import argparse
import textwrap
import shutil
import subprocess
import platform
import re
import tarfile
import tempfile
import time
from pathlib import Path


# ══════════════════════════════════════════════════════════════════════════════
#  CONSTANTES Y CONFIGURACIÓN
# ══════════════════════════════════════════════════════════════════════════════

VERSION = "1.0"

# Código fuente de ACE (solo se descarga el paquete Python `acemusic/`;
# el servicio Rust, la web, la app de escritorio y el backend C++ no se usan).
ACE_TARBALL_URL = ("https://codeload.github.com/ACE-Music/ACE-Music-V1-Flash/"
                   "tar.gz/refs/heads/main")

# Repositorios de modelos (un único repo con una carpeta por modelo)
HF_REPO = "ACE-Music/ACE-Music-V1-Flash"
MS_REPO = "ACEMusic/ACE-Music-V1-Flash"

# Rutas por defecto
DEFAULT_HOME      = Path.home() / ".ace"
DEFAULT_MODEL_DIR = DEFAULT_HOME / "models"
DEFAULT_SRC_DIR   = DEFAULT_HOME / "src"
DEFAULT_OUT_DIR   = DEFAULT_HOME / "songs"

# Carpeta del modelo de lenguaje según la precisión
PRECISIONS = ("bf16", "int8", "int4", "fp8", "mxfp8")
PRECISION_DIR = {
    "bf16": "lm", "int8": "lm-int8", "int4": "lm-int4",
    "fp8": "lm-fp8", "mxfp8": "lm-mxfp8",
}
# Si la precisión pedida no está instalada/publicada: la más cercana que no
# necesite más memoria (misma tabla que el programa original)
PRECISION_SUBSTITUTES = {
    "bf16": ("int8", "int4"), "int8": ("int4",), "int4": (),
    "fp8": ("int4",), "mxfp8": ("fp8", "int4"),
}
# Modelos de lenguaje que MLX cuantiza de antemano (Apple silicon)
MLX_DIRS = {4: "lm-mlx-4bit", 8: "lm-mlx-8bit"}
PRECISION_BITS = {"int4": 4, "int8": 8, "bf16": 16}

AUDIO_FORMATS = ("flac", "mp3", "wav")
SAMPLE_RATE = 48000
MAX_DURATION = 600.0

# Subcarpetas del directorio de modelos
MODEL_FOLDERS = ("lm", "drafter", "dit", "decoder")

# Conmutadores de memoria del runtime NVIDIA: se fijan solo si el usuario
# no los ha definido ya en el entorno
_ENV_SWITCHES = (
    ("low_vram",    "ACEMUSIC_LOW_VRAM"),
    ("split_vocab", "ACEMUSIC_SPLIT_VOCAB"),
    ("decoder_half", "ACEMUSIC_DECODER_HALF"),
)

# Tabla de configuración por memoria de GPU NVIDIA:
# (hasta_GiB, etiqueta, precisión, staged, low_vram, split_vocab, decoder_half,
#  audio_vram_gib, kv_cache_MiB, gpu_memory_utilization)
_NVIDIA_ROWS = (
    (5.5,  "4 GB",  "int4", True,  True,  True,  True,  3.0,  512,  0.5),
    (6.5,  "6 GB",  "int4", True,  True,  True,  True,  4.0,  512,  0.5),
    (8.5,  "8 GB",  "int4", False, True,  True,  True,  3.5,  512,  0.3),
    (10.5, "10 GB", "int8", False, True,  True,  True,  4.0,  512,  0.3),
    (12.5, "12 GB", "int8", False, True,  False, True,  4.0,  1024, 0.4),
    (22.0, "16 GB", "int8", False, False, False, False, None, 2048, 0.5),
    (float("inf"), "24 GB", "bf16", False, False, False, False, None, 4096, 0.6),
)


def _ensure_parent(path):
    """Contrato de la suite: toda salida crea su directorio padre.
    Devuelve `path` sin modificar (solo actúa sobre rutas, no sobre ficheros)."""
    import os as _os
    if isinstance(path, (str, bytes, _os.PathLike)):
        d = _os.path.dirname(_os.path.abspath(_os.fsdecode(path)))
        if d:
            _os.makedirs(d, exist_ok=True)
    return path


def _die(msg: str, code: int = 1):
    print(f"\n  ✗  {msg}", file=sys.stderr)
    sys.exit(code)


def _run_out(cmd, timeout=6) -> str:
    """Salida de un comando auxiliar; cadena vacía si falta o falla."""
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL,
                                       timeout=timeout).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _acemusic_settings() -> dict:
    """Ajustes que ya haya guardado el programa original (~/.config/acemusic)."""
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    f = base / "acemusic" / "settings.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    except (OSError, ValueError):
        return {}


def _resolve_model_dir(arg) -> Path:
    """Directorio de modelos. Prioridad: --model-dir, ACE_MODEL_DIR, el que
    ya use una instalación de acemusic (settings.json), ~/.ace/models."""
    if arg:
        return Path(arg).expanduser()
    env = os.environ.get("ACE_MODEL_DIR")
    if env:
        return Path(env).expanduser()
    saved = _acemusic_settings().get("models")
    if saved and Path(saved).expanduser().is_dir():
        return Path(saved).expanduser()
    return DEFAULT_MODEL_DIR


def _resolve_out_dir(arg) -> Path:
    """Biblioteca de canciones. Prioridad: --out, ACE_OUT_DIR, ~/.ace/songs."""
    if arg:
        return Path(arg).expanduser()
    env = os.environ.get("ACE_OUT_DIR")
    return Path(env).expanduser() if env else DEFAULT_OUT_DIR


def _looks_like_src(p: Path) -> bool:
    return (p / "acemusic" / "__init__.py").is_file()


def _resolve_src_dir(arg):
    """Raíz del código de ACE (la carpeta que contiene `acemusic/`).
    Prioridad: --ace-dir (si se da, solo él), ACE_SRC, junto a este script,
    ~/.ace/src.  Devuelve None si no se encuentra."""
    script_dir = Path(__file__).resolve().parent
    candidates = []
    if arg:
        # Una ruta explícita manda: si no es válida no se busca en otro sitio
        # (así `install --ace-dir X` puede significar «instala en X»)
        c = Path(arg).expanduser()
        if _looks_like_src(c):
            return c.resolve()
        for sub in sorted(c.glob("*/acemusic/__init__.py")) if c.is_dir() else []:
            return sub.parents[1].resolve()
        return None
    if os.environ.get("ACE_SRC"):
        candidates.append(Path(os.environ["ACE_SRC"]).expanduser())
    candidates += [script_dir, script_dir / "ACE-Music-V1-Flash-main",
                   DEFAULT_SRC_DIR, DEFAULT_SRC_DIR / "ACE-Music-V1-Flash-main"]
    for c in candidates:
        if _looks_like_src(c):
            return c.resolve()
        # --ace-dir apuntando a un directorio que contiene la carpeta del repo
        if c.is_dir():
            for sub in sorted(c.glob("*/acemusic/__init__.py")):
                return sub.parents[1].resolve()
    return None


def _activate_src(src: Path):
    """Hace importable `acemusic` aquí y en los procesos worker que lanza
    (python -m acemusic.backend.…), que heredan PYTHONPATH."""
    s = str(src)
    if s not in sys.path:
        sys.path.insert(0, s)
    parts = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    if s not in parts:
        os.environ["PYTHONPATH"] = os.pathsep.join([s] + parts)


def _need_src(args) -> Path:
    src = _resolve_src_dir(getattr(args, "ace_dir", None))
    if src is None:
        _die("No encuentro el código de ACE (carpeta con `acemusic/`).\n"
             "     Opciones:\n"
             "       python ace_composer.py install            (lo descarga a ~/.ace/src)\n"
             "       --ace-dir RUTA   o   export ACE_SRC=RUTA  (usar uno existente)")
    _activate_src(src)
    return src


def _ace_version(src: Path) -> str:
    try:
        import tomllib
        data = tomllib.loads((src / "pyproject.toml").read_text(encoding="utf-8"))
        return data["project"]["version"]
    except Exception:
        return "?"


def _import_ace(args):
    """Importa los módulos de ACE que usa el compositor, con errores claros."""
    _need_src(args)
    try:
        from acemusic.host.encoding import utf8_streams
        from acemusic.host.logging_setup import configure
        from acemusic.options import validate_options
        from acemusic.session import Session
        from acemusic.audio_output import committed_pcm, write_audio
        from acemusic.pipeline import Pipeline
        from acemusic import backend as ace_backend
    except ImportError as e:
        _die(f"Falta una dependencia de ACE: {e}\n"
             f"     Ejecuta:  python ace_composer.py install --no-models")
    return argparse.Namespace(
        utf8_streams=utf8_streams, configure=configure,
        validate_options=validate_options, Session=Session,
        committed_pcm=committed_pcm, write_audio=write_audio,
        Pipeline=Pipeline, backend=ace_backend,
    )


# ══════════════════════════════════════════════════════════════════════════════
#  HARDWARE Y PLAN DE CONFIGURACIÓN (equivalente a `acemusic hardware`)
# ══════════════════════════════════════════════════════════════════════════════

def _detect_gpu() -> dict:
    """GPU principal: kind = apple | nvidia | amd | none. Sin cargar frameworks."""
    system = platform.system()
    if system == "Darwin" and platform.machine() == "arm64":
        chip = _run_out(["sysctl", "-n", "machdep.cpu.brand_string"]) or "Apple Silicon"
        try:
            mem = int(_run_out(["sysctl", "-n", "hw.memsize"]) or 0)
        except ValueError:
            mem = 0
        return dict(kind="apple", name=chip, total_gib=mem / 2**30, free_gib=None)

    smi = _run_out(["nvidia-smi", "--query-gpu=index,name,memory.total,memory.free",
                    "--format=csv,noheader,nounits"])
    gpus = []
    for row in smi.splitlines():
        f = [x.strip() for x in row.split(",")]
        if len(f) == 4:
            try:
                gpus.append(dict(kind="nvidia", name=f[1], index=int(f[0]),
                                 total_gib=int(f[2]) / 1024, free_gib=int(f[3]) / 1024))
            except ValueError:
                pass
    if gpus:
        return max(gpus, key=lambda g: g["total_gib"])

    if system == "Linux":
        for dev in sorted(Path("/sys/class/drm").glob("card[0-9]*/device")):
            try:
                if (dev / "vendor").read_text().strip() != "0x1002":
                    continue
                total = int((dev / "mem_info_vram_total").read_text())
                name = ((dev / "product_name").read_text().strip()
                        if (dev / "product_name").exists() else "AMD GPU")
                return dict(kind="amd", name=name, total_gib=total / 2**30, free_gib=None)
            except (OSError, ValueError):
                continue
    return dict(kind="none", name=None, total_gib=0.0, free_gib=None)


def _nvidia_family(name: str) -> str:
    n = name or ""
    if re.search(r"RTX\s*50\d\d|B[12]00|GB20\d", n):
        return "blackwell"
    if re.search(r"RTX\s*40\d\d|\bL4\b|\bL40|RTX\s*\d{4}\s*Ada", n):
        return "ada"
    return "other"


def _plan_for(gpu: dict) -> dict:
    """Configuración recomendada para esta máquina (misma lógica que el
    programa original). Claves: runtime, precision, staged, env, kv_cache,
    gpu_util, tier, notes."""
    notes = []
    plan = dict(runtime=None, precision="int4", staged=False, env={},
                kv_cache=None, gpu_util=None, tier=None, notes=notes, supported=True)
    kind = gpu["kind"]
    if kind == "apple":
        plan.update(runtime="mlx", precision="int4")
        big = bool(re.search(r"\b(Max|Ultra)\b", gpu["name"] or ""))
        plan["staged"] = not big
        plan["tier"] = "Apple " + ("Max/Ultra" if big else "estándar")
        if not big:
            notes.append("Chip sin GPU Max/Ultra: se genera en modo staged "
                         "(el LM termina antes de cargar los modelos de audio).")
        return plan
    if kind == "nvidia":
        gib = gpu["total_gib"]
        row = next(r for r in _NVIDIA_ROWS if gib <= r[0])
        (_, tier, prec, staged, low, split, half, avram, kv, util) = row
        if tier == "8 GB":
            fam = _nvidia_family(gpu["name"])
            if fam == "blackwell":
                prec = "mxfp8"
                notes.append("MXFP8 elegido por el nombre de la GPU; el runtime debe confirmarlo.")
            elif fam == "ada":
                prec = "fp8"
                notes.append("FP8 elegido por el nombre de la GPU; el runtime debe confirmarlo.")
        if gib < 3.5:
            plan["supported"] = False
            notes.append(f"{gib:.1f} GiB está por debajo de la configuración más pequeña probada (3.5 GiB).")
        env = {}
        for key, var in _ENV_SWITCHES:
            flag = {"low_vram": low, "split_vocab": split, "decoder_half": half}[key]
            if flag:
                env[var] = "1"
        if avram is not None:
            env["ACEMUSIC_AUDIO_VRAM_GIB"] = f"{avram:g}"
        plan.update(runtime="vllm", precision=prec, staged=staged, env=env,
                    kv_cache=kv * 2**20, gpu_util=util, tier=tier)
        free = gpu.get("free_gib")
        if free is not None and gpu["total_gib"] - free > 2:
            notes.append(f"Otros programas ocupan {gpu['total_gib'] - free:.1f} GiB de la GPU.")
        return plan
    if kind == "amd":
        plan.update(runtime="vllm" if platform.system() == "Linux" else "nanovllm",
                    precision="int4", tier="AMD")
        notes.append("AMD: prepara tú el entorno con PyTorch ROCm (ver docs/INSTALL.md de ACE).")
        return plan
    notes.append("No se detectó GPU compatible: solo funcionará el backend lento "
                 "(--lm-backend transformers / --backend cpp).")
    plan.update(runtime="transformers", precision="bf16", supported=False)
    return plan


def _folders_for(runtime: str, precision: str, remote_files) -> list:
    """Carpetas del repositorio que necesita una configuración. `remote_files`
    es la lista de rutas publicadas (o None para no filtrar por publicadas)."""
    def published(folder):
        if remote_files is None:
            return True
        return any(p.startswith(folder + "/") for p in remote_files)

    if runtime == "mlx":
        bits = PRECISION_BITS.get(precision, 4)
        lm = MLX_DIRS.get(bits)
        lm = lm if (lm and published(lm)) else "lm"
        return [lm, "drafter", "dit", "decoder"]
    if runtime == "vllm":
        chain = [precision, *PRECISION_SUBSTITUTES[precision]]
        lm = next((PRECISION_DIR[p] for p in chain if published(PRECISION_DIR[p])), "lm")
        return [lm, "dit", "decoder"]
    return ["lm", "dit", "decoder"]


def _installed_lm(models: Path, precision: str):
    """Carpeta del LM instalada más cercana a `precision` (o None)."""
    for p in [precision, *PRECISION_SUBSTITUTES[precision]]:
        d = models / PRECISION_DIR[p]
        if (d / "config.json").is_file():
            return d, p
    d = models / "lm"
    return ((d, "bf16") if (d / "config.json").is_file() else (None, None))


def _fmt_gib(x):
    return "?" if x is None else f"{x:.1f} GiB"


def _banner(title: str, file=None):
    f = file or sys.stdout
    print("╔══════════════════════════════════════════════════════════════╗", file=f)
    print(f"║  {title:<60}║", file=f)
    print("╚══════════════════════════════════════════════════════════════╝", file=f)


# ══════════════════════════════════════════════════════════════════════════════
#  UTILIDADES DE AUDIO, TEXTO Y FICHEROS
# ══════════════════════════════════════════════════════════════════════════════

def _listen(path: str, verbose: bool = False):
    """Reproduce un fichero de audio usando el player disponible."""
    players = ["mpg123", "ffplay", "aplay", "afplay", "mplayer", "cvlc"]
    for player in players:
        if shutil.which(player):
            if verbose:
                print(f"[listen] Reproduciendo con {player}: {path}")
            try:
                if player == "ffplay":
                    subprocess.run([player, "-nodisp", "-autoexit", path],
                                   check=True, capture_output=not verbose)
                elif player == "cvlc":
                    subprocess.run([player, "--play-and-exit", path],
                                   check=True, capture_output=not verbose)
                else:
                    subprocess.run([player, path],
                                   check=True, capture_output=not verbose)
                return
            except subprocess.CalledProcessError:
                continue
    print("[listen] ⚠  No se encontró player de audio.")
    print(f"[listen]    Fichero generado en: {path}")


def _read_text_arg(inline, file_arg, what: str):
    """Texto dado en línea de comandos o desde fichero ('-' = stdin)."""
    if inline is not None and file_arg is not None:
        _die(f"Usa --{what} o --{what}-file, no ambos.")
    if file_arg is not None:
        if file_arg == "-":
            return sys.stdin.read().strip()
        p = Path(file_arg).expanduser()
        if not p.is_file():
            _die(f"No existe el fichero de {what}: {p}")
        return p.read_text(encoding="utf-8").strip()
    return (inline or "").strip()


def _load_examples(src: Path) -> list:
    f = src / "acemusic" / "data" / "examples.json"
    if not f.is_file():
        _die(f"No encuentro la lista de ejemplos: {f}")
    return json.loads(f.read_text(encoding="utf-8"))


def _parse_sampling(items) -> dict:
    """['music.top_k=50', 'abc.temperature=0.6'] → {'music': {'top_k': 50}, …}."""
    out = {}
    for it in items or []:
        m = re.fullmatch(r"(plan|abc|music)\.(temperature|top_k|top_p|penalty|window)=(.+)", it.strip())
        if not m:
            _die(f"--sampling espera ETAPA.PARÁMETRO=VALOR (p. ej. music.top_k=50); recibido: {it!r}\n"
                 "     Etapas: plan | abc | music.  Parámetros: temperature top_k top_p penalty window")
        stage, name, value = m.groups()
        try:
            out.setdefault(stage, {})[name] = float(value)
        except ValueError:
            _die(f"Valor no numérico en --sampling: {it!r}")
    return out


def _audio_seconds(path: Path) -> float:
    """Duración de un audio: soundfile y, si no puede, ffprobe."""
    try:
        import soundfile as sf
        info = sf.info(str(path))
        return info.frames / info.samplerate
    except Exception:
        out = _run_out(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(path)], timeout=30)
        try:
            return float(out)
        except ValueError:
            _die(f"No puedo leer la duración de {path} (¿falta ffprobe/ffmpeg?)")


def _format_of(output: str, explicit=None) -> str:
    if explicit:
        return explicit
    ext = Path(output).suffix.lower().lstrip(".")
    return ext if ext in AUDIO_FORMATS else "flac"


# ══════════════════════════════════════════════════════════════════════════════
#  PARTITURAS: ABC → MIDI / MusicXML (conversores opcionales abc2midi, abc2xml)
# ══════════════════════════════════════════════════════════════════════════════

_SCORE_EXT = {".abc": "abc", ".mid": "midi", ".midi": "midi",
              ".xml": "musicxml", ".musicxml": "musicxml"}


def _convert_score(abc: str, kind: str, dest: Path):
    """Convierte ABC a `kind` (midi | musicxml) y lo escribe en `dest`.
    Los conversores son ejecutables opcionales: abc2midi / abc2xml en el PATH,
    o las variables ACEMUSIC_ABC2MIDI / ACEMUSIC_ABC2XML."""
    for line in abc.splitlines():
        s = line.lstrip()
        if s.startswith("%%abc-include") or s.startswith("I:abc-include"):
            _die("La exportación de partituras no admite ficheros abc-include externos.")
    var, name = (("ACEMUSIC_ABC2MIDI", "abc2midi") if kind == "midi"
                 else ("ACEMUSIC_ABC2XML", "abc2xml"))
    exe = os.environ.get(var) or shutil.which(name) or name
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "score.abc"
        out = Path(tmp) / "score.mid"
        src.write_text(abc.rstrip() + "\n", encoding="utf-8")
        cmd = [sys.executable, exe] if str(exe).endswith(".py") else [exe]
        cmd.append(str(src))
        if kind == "midi":
            cmd += ["-o", str(out)]
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        try:
            res = subprocess.run(cmd, capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", env=env)
        except OSError:
            _die(f"La exportación a {kind} necesita {name}: instálalo o define {var}.")
        diag = (res.stderr or "") + "\n" + (res.stdout if kind == "midi" else "")
        bad = any(l.strip("- ").lower().startswith(("error", "conversion error"))
                  for l in diag.splitlines())
        if res.returncode != 0 or bad:
            _die(f"{name} falló: {diag.strip()}")
        data = out.read_bytes() if kind == "midi" and out.is_file() else res.stdout.encode("utf-8")
        ok = data.startswith(b"MThd") if kind == "midi" else b"<score-partwise" in data
        if not ok:
            _die(f"{name} no produjo una partitura {kind} válida: {diag.strip()}")
    _ensure_parent(dest)
    Path(dest).write_bytes(data)


def _write_score(abc: str, dest: Path, kind=None):
    kind = kind or _SCORE_EXT.get(Path(dest).suffix.lower(), "abc")
    if kind == "abc":
        _ensure_parent(dest)
        Path(dest).write_text(abc.rstrip() + "\n", encoding="utf-8")
    else:
        _convert_score(abc, kind, Path(dest))
    return kind


# ══════════════════════════════════════════════════════════════════════════════
#  SHEETSAGE2 (audio → partitura ABC, para covers). Se ejecuta en SU entorno.
# ══════════════════════════════════════════════════════════════════════════════

SHEETSAGE_GUIDE = """\
  SheetSage2 no está instalado (no forma parte de ACE; licencia CC BY-NC 4.0).
  Instalación única, en una carpeta propia (≈2.7 GB, Python 3.10/3.11, FFmpeg):

    mkdir sheetsage2 && cd sheetsage2
    hf download m-a-p/SheetSage2 --local-dir SheetSage2
    hf download m-a-p/MERT-v2-FullSong --local-dir MERT-v2-FullSong
    python3.11 -m venv .venv
    .venv/bin/pip install torch==2.8.0 torchaudio==2.8.0 -r SheetSage2/requirements.txt

  Después: --sheetsage2 RUTA/sheetsage2   (o export ACE_SHEETSAGE2=RUTA/sheetsage2)"""


def _sheetsage_folder(args):
    v = (getattr(args, "sheetsage2", None) or os.environ.get("ACE_SHEETSAGE2")
         or _acemusic_settings().get("sheetsage2"))
    return Path(v).expanduser() if v else None


def _sheetsage_python(folder: Path) -> Path:
    if platform.system() == "Windows":
        return folder / ".venv" / "Scripts" / "python.exe"
    return folder / ".venv" / "bin" / "python"


def _run_sheetsage(args, src: Path, *extra) -> dict:
    folder = _sheetsage_folder(args)
    if folder is None or not folder.is_dir():
        print(SHEETSAGE_GUIDE, file=sys.stderr)
        sys.exit(1)
    py = _sheetsage_python(folder)
    if not py.is_file():
        _die(f"No hay entorno Python de SheetSage2 en {py}; créalo como indica la guía.")
    runner = src / "acemusic" / "cover" / "sheetsage2_runner.py"
    with tempfile.TemporaryDirectory() as tmp:
        result = Path(tmp) / "result.json"
        cmd = [str(py), str(runner), "--root", str(folder), "--result", str(result), *extra]
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", env=env)
        if res.returncode != 0 or not result.is_file():
            lines = (res.stderr or res.stdout).strip().splitlines()
            _die("SheetSage2: " + (" ".join(lines[-3:]) if lines else "no arrancó"))
        return json.loads(result.read_text(encoding="utf-8"))


def _transcribe(args, src: Path, audio: Path, melody_only: bool = False) -> str:
    """Partitura ABC de un audio, con SheetSage2."""
    print(f"  Transcribiendo {audio.name} con SheetSage2 (puede tardar)...", file=sys.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        extra = ["--audio", str(audio), "--out", tmp]
        if melody_only:
            extra.append("--melody-only")
        res = _run_sheetsage(args, src, *extra)
    if res.get("abc_error") or not res.get("abc"):
        _die(f"SheetSage2 no escribió partitura: {res.get('abc_error') or 'sin ABC'}")
    for w in res.get("warnings") or []:
        print(f"  ⚠  SheetSage2: {w}", file=sys.stderr)
    return res["abc"]


# ══════════════════════════════════════════════════════════════════════════════
#  BIBLIOTECA DE CANCIONES (una carpeta por canción bajo --out)
# ══════════════════════════════════════════════════════════════════════════════

def _say(args, msg=""):
    """Mensajes para humanos: a stderr con --json, para no mezclar con el JSON."""
    print(msg, file=sys.stderr if getattr(args, "json", False) else sys.stdout)


def _records(ace, root: Path) -> list:
    out = []
    if not root.is_dir():
        return out
    for d in root.iterdir():
        f = d / "state.npz"
        if not f.is_file():
            continue
        try:
            md = ace.Session.saved_metadata(f)
        except Exception:
            continue
        opts = md.get("options") or {}
        out.append(dict(
            id=md.get("id", d.name),
            status=md.get("status", "?"),
            seconds=(md.get("committed") or 0) / SAMPLE_RATE,
            seed=opts.get("seed"),
            caption=opts.get("caption", ""),
            modified=f.stat().st_mtime,
        ))
    out.sort(key=lambda r: r["modified"], reverse=True)
    return out


def _find_song(ace, root: Path, key: str) -> str:
    """ID completo a partir del ID, un prefijo único del ID, o el último ('last')."""
    recs = _records(ace, root)
    if not recs:
        _die(f"No hay canciones en {root}")
    if key == "last":
        return recs[0]["id"]
    exact = [r for r in recs if r["id"] == key]
    if exact:
        return exact[0]["id"]
    pref = [r for r in recs if r["id"].startswith(key)]
    if len(pref) == 1:
        return pref[0]["id"]
    if len(pref) > 1:
        _die(f"'{key}' es ambiguo: " + ", ".join(r["id"][:8] for r in pref))
    _die(f"No existe la canción '{key}' en {root} (usa `list`).")


def _load_song(ace, root: Path, key: str):
    sid = _find_song(ace, root, key)
    try:
        return ace.Session.restore(root, sid)
    except Exception as e:
        _die(f"No se pudo restaurar la canción {sid[:8]}: {e}")


def _session_abc(session) -> str:
    st = session.state or {}
    if st.get("abc"):
        return st["abc"]
    for e in reversed(session.events):
        if e.get("event") == "abc" and e.get("text"):
            return e["text"]
    return ""


def _session_seconds(session) -> float:
    return session.timeline.committed / SAMPLE_RATE


def _publish(ace, args, session, output: str, fmt=None, score_output=None) -> dict:
    """Escribe el audio de la sesión (48 kHz estéreo, nivelado a −16 LUFS) y,
    si la canción tiene partitura, la guarda junto al audio."""
    audio = ace.committed_pcm(session.pcm)
    if not len(audio):
        _die("La sesión no tiene audio generado.")
    kind = _format_of(output, fmt)
    dest = Path(_ensure_parent(output)).expanduser()
    gain = ace.write_audio(audio, dest, kind)
    result = dict(id=session.id, file=str(dest.resolve()), format=kind,
                  seconds=round(len(audio) / SAMPLE_RATE, 2),
                  seed=session.options.get("seed"), status=session.status,
                  session_dir=str(session.directory), gain=gain)
    meta = (session.state or {}).get("metadata") or {}
    if meta:
        result["plan"] = meta
    abc = _session_abc(session)
    if abc:
        target = Path(score_output) if score_output else dest.with_suffix(".abc")
        result["score_format"] = _write_score(abc, target)
        result["score_file"] = str(target.resolve())
    return result


def _print_result(args, r: dict):
    _say(args, f"\n  ✓  {r['file']}  ({r['seconds']:.1f} s, {r['format']})")
    if r.get("plan"):
        p = r["plan"]
        _say(args, "     plan: " + ", ".join(
            f"{k}={p[k]}" for k in ("bpm", "keyscale", "timesignature", "language") if p.get(k)))
    if r.get("score_file"):
        _say(args, f"     partitura: {r['score_file']}")
    _say(args, f"     canción: {r['id'][:8]}   semilla: {r['seed']}   estado: {r['status']}")
    if getattr(args, "json", False):
        print(json.dumps(r, ensure_ascii=False))


# ══════════════════════════════════════════════════════════════════════════════
#  EJECUCIÓN: workers (LM + DiT/decoder) y pipeline
# ══════════════════════════════════════════════════════════════════════════════

def _worker_namespace(ace, args, models: Path, plan: dict, auto: bool):
    """Namespace que entiende acemusic.backend.worker_commands()."""
    apple = platform.system() == "Darwin" and platform.machine() == "arm64"
    audio = args.backend or ("mlx" if apple else "pytorch")
    lm = args.lm_backend or ace.backend.language_model_default(audio, apple, sys.executable)
    precision = args.precision or plan["precision"]
    explicit = args.precision is not None
    target, bits = None, None

    if lm == "mlx":
        if precision not in PRECISION_BITS:
            print(f"  ⚠  MLX no usa {precision}; se usa int4.", file=sys.stderr)
            precision = "int4"
        bits = PRECISION_BITS[precision]
    elif lm == "vllm":
        d, got = _installed_lm(models, precision)
        if d is None:
            _die(f"No hay modelo de lenguaje instalado en {models}.\n"
                 f"     Ejecuta: python ace_composer.py install --model-dir {models}")
        if got != precision:
            print(f"  ℹ  {PRECISION_DIR[precision]}/ no está instalado; se carga {d.name}/",
                  file=sys.stderr)
        target = d
    elif lm in ("nanovllm", "cpp") and explicit and precision in PRECISION_BITS:
        bits = PRECISION_BITS[precision]

    kv, util = args.kv_cache_memory_bytes, args.gpu_memory_utilization
    if auto and lm == "vllm" and plan["runtime"] == "vllm":
        kv = kv if kv is not None else plan["kv_cache"]
        util = util if util is not None else plan["gpu_util"]
        for var, val in plan["env"].items():
            os.environ.setdefault(var, val)

    ns = argparse.Namespace(
        models=models, target=target, drafter=None, dit=None, decoder=None,
        backend=args.backend, lm_backend=lm,
        kv_cache_memory_bytes=kv, gpu_memory_utilization=util,
        staged=False, audio_device=args.audio_device, lm_device=args.lm_device,
        bits=bits, draft_text=args.draft_text, draft_music=args.draft_music,
        ar_python=sys.executable, audio_python=sys.executable,
    )
    return ns, precision


def _execute(ace, args, session) -> bool:
    """Corre el pipeline completo sobre una sesión. Devuelve True si el usuario
    lo interrumpió con Ctrl-C (lo generado hasta ahora se conserva)."""
    models = _resolve_model_dir(args.model_dir)
    gpu = _detect_gpu()
    plan = _plan_for(gpu)
    auto = not args.no_auto_config
    ns, precision = _worker_namespace(ace, args, models, plan, auto)
    staged = bool(args.staged or (auto and plan["staged"]))
    ns.staged = staged

    _say(args, f"  Hardware:   {gpu['name'] or 'sin GPU'} ({_fmt_gib(gpu['total_gib'])})")
    _say(args, f"  Backends:   audio={ns.backend or 'auto'}  LM={ns.lm_backend}  "
               f"precisión={precision}{'  staged' if staged else ''}")
    _say(args, f"  Modelos:    {models}")
    _say(args, f"  Sesión:     {session.id[:8]}  →  {session.directory}")

    try:
        commands = ace.backend.worker_commands(ns)
    except (FileNotFoundError, ValueError) as e:
        _die(str(e))
    try:
        pipeline = ace.Pipeline(commands, session.directory / "logs",
                                staged=staged, quiet=args.quiet)
    except Exception as e:
        _die(f"No se pudieron arrancar los modelos: {e}")

    interrupted = False
    try:
        pipeline.run(session)
    except KeyboardInterrupt:
        interrupted = True
        session.status = "paused"
        session.save()
        print("\n  ⚠  Interrumpido: se conserva lo generado hasta ahora.", file=sys.stderr)
    finally:
        pipeline.close()

    if not interrupted and session.status != "complete":
        err = next((e.get("message", "") for e in reversed(session.events)
                    if e.get("event") == "error"), "")
        _die(f"La generación terminó en estado '{session.status}': {err}\n"
             f"     Logs: {session.directory / 'logs'}")
    return interrupted


def _setup_ace(args):
    ace = _import_ace(args)
    ace.utf8_streams()
    ace.configure("cli", level="DEBUG" if getattr(args, "verbose", False) else None)
    return ace


def _text_inputs(args, src: Path):
    """(caption, lyrics) a partir de --example, --caption[-file], --lyrics[-file]."""
    caption = _read_text_arg(args.caption, args.caption_file, "caption")
    lyrics = _read_text_arg(args.lyrics, args.lyrics_file, "lyrics")
    ex_id = getattr(args, "example", None)
    if ex_id:
        wanted = ex_id.zfill(3) if ex_id.isdigit() else ex_id
        ex = next((e for e in _load_examples(src) if e["id"] == wanted), None)
        if ex is None:
            _die(f"No existe el ejemplo '{ex_id}' (usa `examples`).")
        caption = caption or ex["caption"]
        lyrics = lyrics or ("" if ex["language"] == "instrumental" else ex["lyrics"])
    return caption, lyrics


def _generation_options(args, caption, lyrics, score=None, duration=None) -> dict:
    if args.steps is not None and not 1 <= args.steps <= 100:
        _die(f"--steps debe estar entre 1 y 100 (recibido {args.steps}).")
    if duration is not None and duration > MAX_DURATION:
        print(f"  ⚠  La duración máxima es {MAX_DURATION:g} s: se recorta {duration:g} → {MAX_DURATION:g}.",
              file=sys.stderr)
    return dict(
        caption=caption, lyrics=lyrics, seed=args.seed, duration=duration,
        abc=args.abc, music=True, score=score, sampler=args.sampler,
        steps=args.steps, cfg_scale=args.cfg_scale, fixed_window=True,
        streaming=not args.whole_song, redo=args.redo, bpm=args.bpm,
        keyscale=args.key, timesignature=args.timesignature,
        sampling=_parse_sampling(args.sampling),
    )


def _run_new_song(ace, args, options: dict) -> dict:
    """Valida opciones, crea la sesión, genera y publica el audio."""
    try:
        opts = ace.validate_options(options)
    except ValueError as e:
        _die(str(e))
    root = _resolve_out_dir(args.out)
    root.mkdir(parents=True, exist_ok=True)
    session = ace.Session(root, opts)
    interrupted = _execute(ace, args, session)
    result = _publish(ace, args, session, args.output, args.format, args.score_output)
    if interrupted:
        result["status"] = "paused"
    _print_result(args, result)
    if args.no_keep:
        shutil.rmtree(session.directory, ignore_errors=True)
        _say(args, "     (sesión borrada: --no-keep)")
    if getattr(args, "listen", False):
        _listen(result["file"], verbose=getattr(args, "verbose", False))
    if interrupted:
        sys.exit(130)
    return result


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: install
# ══════════════════════════════════════════════════════════════════════════════

def _fetch_source(dest: Path):
    """Descarga de GitHub solo lo necesario: el paquete `acemusic/`,
    pyproject.toml y LICENSE. Sustituye una copia anterior."""
    import urllib.request
    dest = dest.expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tgz = Path(tmp) / "ace.tar.gz"
        print(f"  Descargando {ACE_TARBALL_URL}")
        urllib.request.urlretrieve(ACE_TARBALL_URL, str(tgz))
        wanted = []
        with tarfile.open(tgz) as tf:
            for m in tf.getmembers():
                parts = Path(m.name).parts
                if len(parts) < 2:
                    continue
                rel = Path(*parts[1:])
                if rel.parts[0] == "acemusic" or rel.as_posix() in ("pyproject.toml", "LICENSE"):
                    wanted.append((m, rel))
            if (dest / "acemusic").exists():
                shutil.rmtree(dest / "acemusic")
            for m, rel in wanted:
                target = (dest / rel).resolve()
                if dest != target and dest not in target.parents:
                    continue                      # nunca escribir fuera de `dest`
                if m.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif m.isfile():
                    _ensure_parent(target)
                    f = tf.extractfile(m)
                    target.write_bytes(f.read())
    if not _looks_like_src(dest):
        _die("La descarga no contiene el paquete `acemusic/` (¿cambió la estructura del repo?).")
    return dest


def _project_requirements(src: Path, extras) -> list:
    import tomllib
    data = tomllib.loads((src / "pyproject.toml").read_text(encoding="utf-8"))
    reqs = list(data["project"].get("dependencies", []))
    opt = data["project"].get("optional-dependencies", {})
    for e in extras:
        if e not in opt:
            _die(f"El proyecto no tiene el extra '{e}' (disponibles: {', '.join(opt)})")
        reqs += opt[e]
    return list(dict.fromkeys(reqs))


def _pip_install(reqs: list, dry_run: bool) -> bool:
    import importlib.util
    in_venv = sys.prefix != sys.base_prefix
    if importlib.util.find_spec("pip") is not None:
        cmd = [sys.executable, "-m", "pip", "install", *reqs]
        if not in_venv:
            cmd.append("--break-system-packages")
    elif shutil.which("uv"):
        cmd = ["uv", "pip", "install", "--python", sys.executable, *reqs]
    else:
        _die("No hay pip ni uv para instalar dependencias.")
    if dry_run:
        print("  [dry-run] " + " ".join(f'"{c}"' if ";" in c or " " in c else c for c in cmd))
        return True
    return subprocess.run(cmd).returncode == 0


def _hf_listing() -> dict:
    from huggingface_hub import HfApi
    info = HfApi().model_info(HF_REPO, files_metadata=True,
                              token=os.environ.get("HF_TOKEN") or None)
    return {s.rfilename: (s.size or 0) for s in info.siblings}


def _download_models(model_dir: Path, runtime: str, precision: str,
                     source: str, dry_run: bool) -> bool:
    patterns_of = lambda folders: [f"{f}/*" for f in folders]
    if source == "huggingface":
        try:
            listing = _hf_listing()
        except ImportError:
            if dry_run:
                folders = _folders_for(runtime, precision, None)
                print(f"  Carpetas: {', '.join(folders)}  (huggingface_hub aún no instalado: sin tamaños)")
                return True
            raise
        except Exception as e:
            print(f"  ⚠  No pude consultar Hugging Face: {e}")
            print("     Pruebo con ModelScope (--source modelscope) o revisa HF_TOKEN/red.")
            return False
        folders = _folders_for(runtime, precision, listing.keys())
        total = sum(s for p, s in listing.items()
                    if any(p.startswith(f + "/") for f in folders))
        print(f"  Carpetas: {', '.join(folders)}  (≈{total / 2**30:.1f} GiB en el repositorio)")
        if dry_run:
            return True
        from huggingface_hub import snapshot_download
        snapshot_download(repo_id=HF_REPO, local_dir=str(model_dir),
                          allow_patterns=patterns_of(folders),
                          token=os.environ.get("HF_TOKEN") or None)
        return True

    folders = _folders_for(runtime, precision, None)
    print(f"  Carpetas: {', '.join(folders)}")
    if dry_run:
        return True
    try:
        from modelscope import snapshot_download as ms_download
    except ImportError:
        print("  ⚠  Falta el paquete 'modelscope':  pip install modelscope")
        return False
    ms_download(MS_REPO, local_dir=str(model_dir), allow_patterns=patterns_of(folders))
    return True


def cmd_install(args):
    model_dir = _resolve_model_dir(args.model_dir)
    dry = args.dry_run
    _banner("ACE Composer — Instalación")
    print(f"  Código ACE:            {args.ace_dir or _resolve_src_dir(None) or DEFAULT_SRC_DIR}")
    print(f"  Directorio de modelos: {model_dir}")
    if dry:
        print("  (modo --dry-run: no se descarga ni instala nada)")

    gpu = _detect_gpu()
    plan = _plan_for(gpu)
    runtime = args.lm_backend or plan["runtime"]
    precision = args.precision or plan["precision"]
    print(f"\n  Hardware: {gpu['name'] or 'sin GPU compatible'} ({_fmt_gib(gpu['total_gib'])})")
    print(f"  Plan:     runtime LM = {runtime}, precisión = {precision}"
          + (f", nivel {plan['tier']}" if plan["tier"] else ""))
    for n in plan["notes"]:
        print(f"  ℹ  {n}")
    if runtime == "cpp":
        _die("El backend cpp necesita modelos GGUF convertidos a mano; no los instala este comando "
             "(ver acemusic/backend/README.md, sección C++).")
    if sys.version_info < (3, 12):
        print(f"  ⚠  ACE requiere Python ≥ 3.12 (tienes {sys.version.split()[0]}).")

    # ── [1/4] Código fuente ────────────────────────────────────────────────
    print("\n[1/4] Código de ACE...")
    src = _resolve_src_dir(args.ace_dir)
    if args.no_src:
        print("  (omitido: --no-src)")
    elif src is not None:
        print(f"  ✓  Usando {src}  (versión {_ace_version(src)})")
    elif dry:
        print(f"  [dry-run] se descargaría a {args.ace_dir or DEFAULT_SRC_DIR}")
    else:
        src = _fetch_source(Path(args.ace_dir) if args.ace_dir else DEFAULT_SRC_DIR)
        print(f"  ✓  Código instalado en {src}  (versión {_ace_version(src)})")
    if src is None and not dry and not args.no_deps:
        _die("Sin código de ACE no puedo leer sus dependencias; quita --no-src.")

    # ── [2/4] Dependencias Python ─────────────────────────────────────────
    print("\n[2/4] Dependencias Python...")
    if args.no_deps:
        print("  (omitido: --no-deps)")
    elif src is None:
        print("  [dry-run] se leerían de pyproject.toml tras descargar el código")
    else:
        if args.extras is not None:
            extras = [] if args.extras.strip().lower() == "none" else \
                     [e.strip() for e in args.extras.split(",") if e.strip()]
        elif runtime == "mlx":
            extras = ["mlx"]
        elif runtime == "vllm":
            extras = ["pytorch", "vllm"] if platform.system() == "Linux" else ["vllm"]
        else:
            extras = ["pytorch"]
        print(f"  Extras de pyproject: {', '.join(extras) or '(ninguno)'}")
        if platform.system() == "Windows" and "vllm" in extras:
            print("  ⚠  Windows/NVIDIA: pip tomaría torch de PyPI (sin CUDA). Instala antes PyTorch CUDA\n"
                  "     (https://download.pytorch.org/whl/cu130) o usa `uv sync` en el proyecto de ACE.")
        if gpu["kind"] == "amd":
            print("  ⚠  AMD: instala antes PyTorch ROCm en este entorno (docs/INSTALL.md de ACE).")
        reqs = _project_requirements(src, extras) + ["huggingface_hub"]
        if not _pip_install(reqs, dry):
            _die("No se pudieron instalar las dependencias.\n"
                 "     Crea un venv (Python ≥ 3.12) y repite:\n"
                 "       python3 -m venv ~/venvs/ace && source ~/venvs/ace/bin/activate\n"
                 "       python ace_composer.py install")
        if not dry:
            print("  ✓  Dependencias listas")

    # ── [3/4] Modelos ─────────────────────────────────────────────────────
    print("\n[3/4] Modelos...")
    if args.no_models:
        print("  (omitido: --no-models)")
    else:
        model_dir.mkdir(parents=True, exist_ok=True) if not dry else None
        if not dry:
            import importlib.util
            if importlib.util.find_spec("huggingface_hub") is None and args.source == "huggingface":
                _pip_install(["huggingface_hub"], False)
        try:
            ok = _download_models(model_dir, runtime, precision, args.source, dry)
        except KeyboardInterrupt:
            _die("Descarga interrumpida; al repetir el comando continúa donde quedó.", 130)
        except Exception as e:
            _die(f"Falló la descarga: {e}\n     (HF_TOKEN, HF_ENDPOINT o --source modelscope pueden ayudar)")
        if not ok:
            sys.exit(1)
        if not dry:
            print(f"  ✓  Modelos en {model_dir}")

    # ── [4/4] Verificación ────────────────────────────────────────────────
    print("\n[4/4] Verificación...\n")
    if dry:
        print("  (omitida en --dry-run)")
        return
    args.ace_dir = str(src) if src else args.ace_dir
    _check_report(args, model_dir, precision_hint=precision)


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: check
# ══════════════════════════════════════════════════════════════════════════════

def _has_module(name: str) -> bool:
    import importlib.util
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _check_report(args, model_dir: Path, precision_hint=None) -> bool:
    ok = True
    print(f"  Python:      {sys.version.split()[0]}"
          + ("" if sys.version_info >= (3, 12) else "   ⚠  ACE requiere ≥ 3.12"))
    if sys.version_info < (3, 12):
        ok = False

    src = _resolve_src_dir(getattr(args, "ace_dir", None))
    if src:
        print(f"  Código ACE:  ✓  {src}  (versión {_ace_version(src)})")
    else:
        print("  Código ACE:  ✗  no encontrado  →  python ace_composer.py install")
        ok = False

    # Dependencias base y de runtime (sin importarlas: solo se comprueba que existan)
    base = ["numpy", "scipy", "soundfile", "transformers", "loguru",
            "safetensors", "yaml", "tinytag", "py3langid"]
    missing = [m for m in base if not _has_module(m)]
    if missing:
        print(f"  Base:        ✗  faltan: {', '.join(missing)}")
        ok = False
    else:
        print("  Base:        ✓  numpy scipy soundfile transformers loguru …")
    libs = [("mlx", "mlx"), ("mlx_lm", "mlx-lm"), ("torch", "torch"),
            ("vllm", "vllm"), ("fla", "flash-linear-attention"),
            ("compressed_tensors", "compressed-tensors"),
            ("huggingface_hub", "huggingface_hub")]
    present = [label for mod, label in libs if _has_module(mod)]
    print(f"  Runtimes:    {', '.join(present) or '(ninguno: instala con `install`)'}")

    gpu = _detect_gpu()
    plan = _plan_for(gpu)
    print(f"  GPU:         {gpu['name'] or '✗ ninguna compatible'}"
          + (f"  ({_fmt_gib(gpu['total_gib'])})" if gpu["total_gib"] else ""))
    if gpu["kind"] != "none":
        print(f"  Plan:        LM {plan['runtime']} · {plan['precision']}"
              f"{' · staged' if plan['staged'] else ''}"
              + (f" · nivel {plan['tier']}" if plan["tier"] else ""))
    for n in plan["notes"]:
        print(f"               ℹ  {n}")
    if not plan["supported"]:
        ok = False

    # Modelos
    print(f"\n  Modelos en {model_dir}")
    precision = precision_hint or getattr(args, "precision", None) or plan["precision"]
    runtime = getattr(args, "lm_backend", None) or plan["runtime"]
    needed = set(_folders_for(runtime, precision, None))
    found_any_lm = False
    names = list(dict.fromkeys(
        [*PRECISION_DIR.values(), *MLX_DIRS.values(), "drafter", "dit", "decoder"]))
    for name in names:
        has = (model_dir / name / "config.json").is_file()
        found_any_lm = found_any_lm or (has and name.startswith("lm"))
        if has:
            print(f"    ✓  {name}/")
        elif name in needed and not name.startswith("lm"):
            print(f"    ✗  {name}/   (necesario)")
            ok = False
    if not found_any_lm:
        print("    ✗  ningún modelo de lenguaje (lm*, necesario)")
        ok = False
    elif runtime == "mlx":
        cand = [MLX_DIRS.get(PRECISION_BITS.get(precision, 4)), "lm"]
        if not any(c and (model_dir / c / "config.json").is_file() for c in cand):
            print(f"    ✗  falta {cand[0]}/ o lm/ para MLX a {precision}")
            ok = False

    # Herramientas opcionales
    print("\n  Herramientas opcionales:")
    for tool, why in (("ffmpeg", "audio M4A/AAC en covers"), ("abc2midi", "exportar partitura a MIDI"),
                      ("abc2xml", "exportar partitura a MusicXML")):
        print(f"    {'✓' if shutil.which(tool) else '·'}  {tool:<9} {why}")
    folder = _sheetsage_folder(args) if hasattr(args, "sheetsage2") else None
    if folder and _sheetsage_python(folder).is_file():
        print(f"    ✓  SheetSage2 en {folder}")
    else:
        print("    ·  SheetSage2   (solo para covers y para transcribir audio; ver `cover --help`)")

    print("\n  " + ("✓  Todo listo para `generate`." if ok else
                    "✗  Hay problemas (arriba). `python ace_composer.py install` suele resolverlos."))
    return ok


def cmd_check(args):
    model_dir = _resolve_model_dir(args.model_dir)
    _banner("ACE Composer — Verificación del entorno")
    print()
    ok = _check_report(args, model_dir)
    sys.exit(0 if ok else 1)


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: examples
# ══════════════════════════════════════════════════════════════════════════════

def cmd_examples(args):
    src = _need_src(args)
    items = _load_examples(src)

    if args.id:
        wanted = args.id.zfill(3) if args.id.isdigit() else args.id
        ex = next((e for e in items if e["id"] == wanted), None)
        if ex is None:
            _die(f"No existe el ejemplo '{args.id}'.")
        if args.write_caption:
            Path(_ensure_parent(args.write_caption)).write_text(ex["caption"] + "\n", encoding="utf-8")
            print(f"  ✓  {args.write_caption}")
        if args.write_lyrics:
            Path(_ensure_parent(args.write_lyrics)).write_text(ex["lyrics"] + "\n", encoding="utf-8")
            print(f"  ✓  {args.write_lyrics}")
        if args.json:
            print(json.dumps(ex, ensure_ascii=False))
        elif not (args.write_caption or args.write_lyrics):
            print(f"[{ex['id']}] {ex['language']} · {ex['family']} · {ex['style']}\n")
            print(ex["caption"])
            if ex["language"] != "instrumental":
                print("\n" + ex["lyrics"])
        return

    if args.write_caption or args.write_lyrics:
        _die("--write-caption y --write-lyrics necesitan un ID de ejemplo.")
    if args.language:
        items = [e for e in items if e["language"] == args.language]
    if args.style:
        s = args.style.lower()
        items = [e for e in items if s in e["style"].lower()]
    if args.family:
        f = args.family.lower()
        items = [e for e in items if f in e["family"].lower()]
    if args.json:
        print(json.dumps(items, ensure_ascii=False))
        return
    print(f"{'ID':<5} {'IDIOMA':<13} {'FAMILIA':<22} {'ESTILO':<20} DESCRIPCIÓN")
    for e in items:
        cap = re.sub(r"\s+", " ", e["caption"])[:60]
        print(f"{e['id']:<5} {e['language']:<13} {e['family'][:21]:<22} {e['style'][:19]:<20} {cap}…")
    print(f"\n  {len(items)} ejemplos.  Usa:  examples ID   |   generate --example ID")


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: generate
# ══════════════════════════════════════════════════════════════════════════════

def cmd_generate(args):
    ace = _setup_ace(args)
    src = _need_src(args)
    caption, lyrics = _text_inputs(args, src)
    if not caption:
        _die("Falta la descripción: --caption TEXTO, --caption-file FICHERO o --example ID.")
    score = None
    if args.score:
        p = Path(args.score).expanduser()
        if not p.is_file():
            _die(f"No existe la partitura ABC: {p}")
        score = p.read_text(encoding="utf-8")

    _banner("ACE Composer — Generación", file=sys.stderr if args.json else None)
    _say(args, f"  Descripción: {re.sub(r'\s+', ' ', caption)[:70]}")
    _say(args, f"  Letra:       {'sí (' + str(len(lyrics.splitlines())) + ' líneas)' if lyrics else 'instrumental'}")
    _say(args, f"  Duración:    {f'{args.duration:g} s' if args.duration else 'la decide el modelo'}"
               f"{'   ·   partitura ABC: ' + ('dada' if score else 'sí') if (args.abc or score) else ''}")
    _say(args, f"  Salida:      {args.output}")
    options = _generation_options(args, caption, lyrics, score=score, duration=args.duration)
    _run_new_song(ace, args, options)


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDO: cover (audio de referencia → partitura → nueva canción)
# ══════════════════════════════════════════════════════════════════════════════

def cmd_cover(args):
    ace = _setup_ace(args)
    src = _need_src(args)
    caption, lyrics = _text_inputs(args, src)
    if not caption:
        _die("Falta la descripción del nuevo arreglo: --caption, --caption-file o --example.")
    if bool(args.reference) == bool(args.score):
        _die("Indica exactamente una fuente de melodía: --reference AUDIO o --score FICHERO.abc")

    duration, score = args.duration, None
    _banner("ACE Composer — Cover", file=sys.stderr if args.json else None)
    if args.reference:
        ref = Path(args.reference).expanduser()
        if not ref.is_file():
            _die(f"No existe el audio de referencia: {ref}")
        duration = duration or _audio_seconds(ref)
        if not lyrics:
            try:
                from acemusic.cover.library import read_tags
                lyrics = read_tags(ref.read_bytes()).get("lyrics", "")
            except Exception:
                lyrics = ""
        score = _transcribe(args, src, ref, args.melody_only)
        saved = Path(args.output).with_suffix(".source.abc")
        _ensure_parent(saved)
        saved.write_text(score.rstrip() + "\n", encoding="utf-8")
        _say(args, f"  Transcripción guardada en {saved}\n"
                   f"  (edítala y repite con --score {saved.name} para no volver a transcribir)")
    else:
        p = Path(args.score).expanduser()
        if not p.is_file():
            _die(f"No existe la partitura ABC: {p}")
        score = p.read_text(encoding="utf-8")
        if not duration:
            _die("Con --score indica la duración (--duration SEGUNDOS) del original.")
    _say(args, f"  Duración:    {duration:.1f} s   Letra: {'sí' if lyrics else 'instrumental'}")
    options = _generation_options(args, caption, lyrics, score=score, duration=duration)
    options["abc"] = True
    _run_new_song(ace, args, options)


# ══════════════════════════════════════════════════════════════════════════════
#  COMANDOS: retake, export, score, list, show, rm
# ══════════════════════════════════════════════════════════════════════════════

def cmd_retake(args):
    import secrets
    ace = _setup_ace(args)
    _need_src(args)
    root = _resolve_out_dir(args.out)
    source = _load_song(ace, root, args.song)
    total = _session_seconds(source)
    if not 0 <= args.at <= total:
        _die(f"--at {args.at:g} está fuera del audio generado (0–{total:.2f} s).")
    seed = args.seed if args.seed is not None else secrets.randbits(32)
    try:
        branch = source.fork(root, seed, args.at)
    except ValueError as e:
        _die(str(e))
    _banner("ACE Composer — Retake", file=sys.stderr if args.json else None)
    _say(args, f"  Original:  {source.id[:8]}  ({total:.1f} s)")
    _say(args, f"  Se conserva hasta {branch.timeline.committed / SAMPLE_RATE:.2f} s "
               f"y se reescribe el resto (semilla {seed}).")
    interrupted = _execute(ace, args, branch)
    result = _publish(ace, args, branch, args.output, args.format, args.score_output)
    if interrupted:
        result["status"] = "paused"
    _print_result(args, result)
    if args.listen:
        _listen(result["file"], verbose=args.verbose)
    if interrupted:
        sys.exit(130)


def cmd_export(args):
    ace = _setup_ace(args)
    _need_src(args)
    session = _load_song(ace, _resolve_out_dir(args.out), args.song)
    if session.status != "complete":
        _say(args, f"  ⚠  La canción está '{session.status}': se exporta lo generado hasta ahora.")
    result = _publish(ace, args, session, args.output, args.format, args.score_output)
    _print_result(args, result)
    if args.listen:
        _listen(result["file"])


def cmd_score(args):
    if bool(args.song) == bool(args.audio):
        _die("Indica exactamente uno: --song ID o --audio FICHERO")
    ace = _setup_ace(args)
    src = _need_src(args)
    if args.audio:
        a = Path(args.audio).expanduser()
        if not a.is_file():
            _die(f"No existe el audio: {a}")
        abc = _transcribe(args, src, a, args.melody_only)
    else:
        session = _load_song(ace, _resolve_out_dir(args.out), args.song)
        abc = _session_abc(session)
        if not abc:
            print("  La canción no tiene partitura propia: se transcribe su audio.", file=sys.stderr)
            with tempfile.TemporaryDirectory() as tmp:
                wav = Path(tmp) / "song.wav"
                ace.write_audio(ace.committed_pcm(session.pcm), wav, "wav")
                abc = _transcribe(args, src, wav, args.melody_only)
    if args.output:
        kind = _write_score(abc, Path(args.output), args.format)
        print(f"  ✓  {args.output}  ({kind})")
    else:
        if args.format not in (None, "abc"):
            _die("Para MIDI o MusicXML indica --output FICHERO.")
        print(abc.rstrip())


def cmd_list(args):
    ace = _setup_ace(args)
    _need_src(args)
    recs = _records(ace, _resolve_out_dir(args.out))
    if args.limit:
        recs = recs[:args.limit]
    if args.json:
        print(json.dumps(recs, ensure_ascii=False))
        return
    if not recs:
        print(f"  (no hay canciones en {_resolve_out_dir(args.out)})")
        return
    print(f"{'ID':<9}{'DURACIÓN':<10}{'ESTADO':<10}{'MODIFICADA':<18}DESCRIPCIÓN")
    for r in recs:
        m, s = divmod(int(r["seconds"]), 60)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["modified"]))
        cap = re.sub(r"\s+", " ", r["caption"])[:50]
        print(f"{r['id'][:8]:<9}{f'{m}:{s:02d}':<10}{r['status']:<10}{when:<18}{cap}")


def cmd_show(args):
    ace = _setup_ace(args)
    _need_src(args)
    s = _load_song(ace, _resolve_out_dir(args.out), args.song)
    caption = s.options.get("caption", "")
    lyrics = s.options.get("lyrics", "")
    abc = _session_abc(s)
    plan = (s.state or {}).get("plan", "")
    meta = (s.state or {}).get("metadata") or {}
    if args.caption:
        print(caption); return
    if args.lyrics:
        print(lyrics); return
    if args.score:
        print(abc.rstrip()); return
    if args.json:
        print(json.dumps(dict(id=s.id, status=s.status, seconds=_session_seconds(s),
                              seed=s.options.get("seed"), caption=caption, lyrics=lyrics,
                              plan=plan, metadata=meta, score=abc,
                              directory=str(s.directory)), ensure_ascii=False))
        return
    print(f"ID:        {s.id}\nEstado:    {s.status}\nDuración:  {_session_seconds(s):.1f} s\n"
          f"Semilla:   {s.options.get('seed')}\nCarpeta:   {s.directory}")
    if meta:
        print("Plan:      " + ", ".join(f"{k}={v}" for k, v in meta.items()))
    print(f"\nDescripción:\n{caption}")
    if lyrics:
        print(f"\nLetra:\n{lyrics}")
    if plan:
        print(f"\nPlan escrito por el modelo:\n{plan}")
    if abc:
        print(f"\nPartitura ABC:\n{abc.rstrip()}")


def cmd_rm(args):
    ace = _setup_ace(args)
    _need_src(args)
    root = _resolve_out_dir(args.out).resolve()
    sid = _find_song(ace, root, args.song)
    d = (root / sid).resolve()
    if d.parent != root:
        _die("Ruta de sesión inesperada; no se borra nada.")
    if not args.yes:
        if input(f"  ¿Borrar la canción {sid[:8]} ({d})? [s/N] ").strip().lower() not in ("s", "si", "sí", "y", "yes"):
            print("  Cancelado.")
            return
    shutil.rmtree(d)
    print(f"  ✓  Borrada {sid[:8]}")


# ══════════════════════════════════════════════════════════════════════════════
#  CONSTRUCCIÓN DEL PARSER CLI
# ══════════════════════════════════════════════════════════════════════════════

def _draft_len(value):
    n = int(value)
    if not 0 <= n <= 8:
        raise argparse.ArgumentTypeError(f"se esperaba 0–8, recibido {value}")
    return n


def _add_paths(p, out=True):
    p.add_argument("--model-dir", default=None, metavar="DIR", dest="model_dir",
                   help="Directorio de modelos (default: ~/.ace/models o ACE_MODEL_DIR)")
    p.add_argument("--ace-dir", default=None, metavar="DIR", dest="ace_dir",
                   help="Carpeta con el código de ACE, la que contiene acemusic/ "
                        "(default: junto al script, ACE_SRC o ~/.ace/src)")
    if out:
        p.add_argument("--out", default=None, metavar="DIR",
                       help="Biblioteca de canciones (default: ~/.ace/songs o ACE_OUT_DIR)")


def _add_runtime(p):
    """Opciones de ejecución de modelos, compartidas por generate, cover y retake."""
    p.add_argument("--backend", default=None, choices=["mlx", "pytorch", "cpp"],
                   help="Backend de audio (default: mlx en Apple silicon, si no pytorch)")
    p.add_argument("--lm-backend", default=None, dest="lm_backend",
                   choices=["mlx", "vllm", "transformers", "cpp", "nanovllm"],
                   help="Runtime del modelo de lenguaje (default: automático)")
    p.add_argument("--precision", default=None, choices=list(PRECISIONS),
                   help="Precisión del modelo de lenguaje (default: la recomendada para tu GPU)")
    p.add_argument("--staged", action="store_true",
                   help="Terminar el LM antes de cargar DiT y decoder (GPUs que no caben ambos)")
    p.add_argument("--no-auto-config", action="store_true", dest="no_auto_config",
                   help="No aplicar el plan automático por hardware (precisión, staged, VRAM)")
    p.add_argument("--audio-device", default=None, metavar="DEV", dest="audio_device",
                   help="Dispositivo PyTorch de DiT y decoder (cuda, mps, cpu)")
    p.add_argument("--lm-device", default=None, metavar="DEV", dest="lm_device",
                   help="Dispositivo del LM con --lm-backend transformers o nanovllm")
    p.add_argument("--kv-cache-memory-bytes", type=int, default=None, metavar="N",
                   dest="kv_cache_memory_bytes", help="Presupuesto de KV cache de vLLM en bytes")
    p.add_argument("--gpu-memory-utilization", type=float, default=None, metavar="F",
                   dest="gpu_memory_utilization", help="Fracción de GPU para vLLM")
    p.add_argument("--draft-text", type=_draft_len, default=None, metavar="N", dest="draft_text",
                   help="Propuestas del drafter por ronda en texto (plan y partitura); 0 lo apaga")
    p.add_argument("--draft-music", type=_draft_len, default=None, metavar="N", dest="draft_music",
                   help="Propuestas del drafter por ronda en tokens de música; 0 lo apaga")
    p.add_argument("--quiet", action="store_true",
                   help="Logs de los workers solo a fichero (carpeta logs/ de la sesión)")
    p.add_argument("--verbose", action="store_true", help="Informe detallado de progreso")
    p.add_argument("--json", action="store_true",
                   help="Resultado como un objeto JSON en stdout (mensajes a stderr)")


def _add_text(p, caption_required=False):
    p.add_argument("--caption", default=None, metavar="TEXTO",
                   help="Descripción de la canción: estilo, instrumentos, ánimo, voz, tempo")
    p.add_argument("--caption-file", default=None, metavar="FILE", dest="caption_file",
                   help="Descripción desde un fichero de texto ('-' = stdin)")
    p.add_argument("--example", default=None, metavar="ID",
                   help="Usar descripción y letra de un ejemplo incluido (ver `examples`)")
    p.add_argument("--lyrics", default=None, metavar="TEXTO",
                   help="Letra con etiquetas [Verse], [Chorus]… (sin letra: instrumental)")
    p.add_argument("--lyrics-file", default=None, metavar="FILE", dest="lyrics_file",
                   help="Letra desde un fichero de texto ('-' = stdin)")


def _add_generation(p):
    p.add_argument("--duration", type=float, default=None, metavar="SEG",
                   help="Duración objetivo en segundos, máx. 600 (default: la decide el modelo)")
    p.add_argument("--seed", type=int, default=None, metavar="N",
                   help="Semilla (default: aleatoria; se guarda con la canción)")
    p.add_argument("--abc", action="store_true",
                   help="Escribir primero una partitura (ABC) y seguirla")
    p.add_argument("--whole-song", action="store_true", dest="whole_song",
                   help="Renderizar el audio una vez al final en vez de por ventanas")
    p.add_argument("--sampler", default="ab3", choices=["euler", "euler50", "euler16", "ab3"],
                   help="Solver del DiT (default: ab3)")
    p.add_argument("--steps", type=int, default=None, metavar="N",
                   help="Pasos del DiT 1–100 (default: el del solver; ab3 = 15)")
    p.add_argument("--cfg-scale", type=float, default=1.0, metavar="F", dest="cfg_scale",
                   help="Guía del DiT 1–20 (default: 1.0, sin guía)")
    p.add_argument("--redo", type=int, default=16, choices=[12, 16, 32],
                   help="Fotogramas que se vuelven a renderizar entre ventanas (default: 16)")
    p.add_argument("--bpm", type=float, default=None, metavar="F",
                   help="Tempo fijo en BPM (0.08–300)")
    p.add_argument("--key", default=None, metavar="TONO",
                   help='Tonalidad fija, p. ej. "D minor" o "B♭ major"')
    p.add_argument("--timesignature", default=None, metavar="N",
                   help="Compás fijo (numerador, p. ej. 3 para 3/4)")
    p.add_argument("--sampling", action="append", default=None, metavar="ETAPA.PARAM=VALOR",
                   help="Muestreo del LM, repetible: music.top_k=50, abc.temperature=0.6 "
                        "(etapas plan|abc|music; temperature top_k top_p penalty window)")


def _add_output(p, default):
    p.add_argument("--output", default=default, metavar="FILE",
                   help=f"Fichero de audio de salida (default: {default})")
    p.add_argument("--format", default=None, choices=list(AUDIO_FORMATS),
                   help="flac | mp3 | wav (default: según la extensión de --output)")
    p.add_argument("--score-output", default=None, metavar="FILE", dest="score_output",
                   help="Dónde guardar la partitura; formato por extensión "
                        "(.abc, .mid, .musicxml) (default: junto al audio, .abc)")
    p.add_argument("--listen", action="store_true",
                   help="Reproducir el resultado al terminar")


def build_parser() -> argparse.ArgumentParser:
    F = argparse.RawDescriptionHelpFormatter
    parser = argparse.ArgumentParser(
        prog="ace_composer.py",
        formatter_class=F,
        description=textwrap.dedent("""\
            ACE Composer v{ver} — Canciones completas con ACE Music V1 Flash
            Descripción (+ letra opcional) → canción de hasta 10 min, 48 kHz estéreo.
            Modelo y código: ACE Music  |  código Apache 2.0
        """.format(ver=VERSION)),
    )
    sub = parser.add_subparsers(dest="command", metavar="COMANDO")
    sub.required = True

    # ── install ────────────────────────────────────────────────────────────
    p = sub.add_parser(
        "install", help="Descarga el código de ACE, dependencias y modelos", formatter_class=F,
        description=textwrap.dedent("""\
            Prepara todo en cuatro pasos: código de ACE (solo el paquete Python),
            dependencias (leídas de su pyproject.toml), modelos (Hugging Face o
            ModelScope) y verificación.  Elige la configuración según tu GPU.
            Las descargas se reanudan si se interrumpen.

            Ejemplos:
              install
              install --dry-run                      # ver qué haría
              install --model-dir ~/modelos/ace --precision int8
              install --ace-dir ~/ACE-Music-V1-Flash-main --no-src
              install --extras none --no-models      # solo comprobar el código
        """))
    p.add_argument("--model-dir", default=None, metavar="DIR", dest="model_dir",
                   help=f"Directorio de instalación de modelos (default: {DEFAULT_MODEL_DIR})")
    p.add_argument("--ace-dir", default=None, metavar="DIR", dest="ace_dir",
                   help=f"Dónde está (o dónde instalar) el código de ACE (default: {DEFAULT_SRC_DIR})")
    p.add_argument("--precision", default=None, choices=list(PRECISIONS),
                   help="Precisión del LM a descargar (default: la recomendada para tu GPU)")
    p.add_argument("--lm-backend", default=None, dest="lm_backend",
                   choices=["mlx", "vllm", "nanovllm", "transformers", "cpp"],
                   help="Runtime del LM para el que preparar (default: el de tu hardware)")
    p.add_argument("--source", default="huggingface", choices=["huggingface", "modelscope"],
                   help="Hub de modelos (default: huggingface)")
    p.add_argument("--extras", default=None, metavar="LISTA",
                   help="Extras de pyproject a instalar, separados por comas, o 'none' "
                        "(mlx, pytorch, vllm, encoder-quant)")
    p.add_argument("--no-src", action="store_true", dest="no_src",
                   help="No descargar el código de ACE")
    p.add_argument("--no-deps", action="store_true", dest="no_deps",
                   help="No instalar dependencias Python")
    p.add_argument("--no-models", action="store_true", dest="no_models",
                   help="No descargar modelos")
    p.add_argument("--dry-run", action="store_true", dest="dry_run",
                   help="Mostrar lo que se haría sin descargar ni instalar")
    p.set_defaults(func=cmd_install)

    # ── check ──────────────────────────────────────────────────────────────
    p = sub.add_parser(
        "check", help="Verifica el entorno: código, dependencias, GPU, modelos", formatter_class=F,
        description=textwrap.dedent("""\
            Comprueba código de ACE, dependencias, GPU y plan recomendado,
            modelos instalados y herramientas opcionales.  Código de salida 0
            si todo está listo, 1 si no.

            Ejemplos:
              check
              check --model-dir ~/modelos/ace --precision int4
        """))
    _add_paths(p, out=False)
    p.add_argument("--precision", default=None, choices=list(PRECISIONS),
                   help="Precisión del LM que se quiere usar (default: la recomendada)")
    p.add_argument("--lm-backend", default=None, dest="lm_backend",
                   choices=["mlx", "vllm", "nanovllm", "transformers", "cpp"],
                   help="Runtime del LM a verificar (default: el de tu hardware)")
    p.add_argument("--sheetsage2", default=None, metavar="DIR",
                   help="Carpeta de SheetSage2 a comprobar (default: ACE_SHEETSAGE2)")
    p.set_defaults(func=cmd_check)

    # ── examples ───────────────────────────────────────────────────────────
    p = sub.add_parser(
        "examples", help="Lista los 200 ejemplos incluidos; vuelca descripción y letra", formatter_class=F,
        description=textwrap.dedent("""\
            Los ejemplos traen descripción y letra en 30 idiomas (más instrumentales).
            Con un ID se muestra uno; con --write-caption/--write-lyrics se vuelca
            a ficheros listos para --caption-file / --lyrics-file.

            Ejemplos:
              examples
              examples --language en --style jazz
              examples 009
              examples 009 --write-caption cap.txt --write-lyrics letra.txt
        """))
    p.add_argument("id", nargs="?", default=None, metavar="ID", help="ID del ejemplo a mostrar")
    p.add_argument("--language", default=None, metavar="LANG",
                   help="Filtrar por idioma (en, es, zh, ja…) o 'instrumental'")
    p.add_argument("--style", default=None, metavar="TEXTO", help="Filtrar por estilo (contiene)")
    p.add_argument("--family", default=None, metavar="TEXTO", help="Filtrar por familia (contiene)")
    p.add_argument("--write-caption", default=None, metavar="FILE", dest="write_caption",
                   help="Con un ID: escribir la descripción en este fichero")
    p.add_argument("--write-lyrics", default=None, metavar="FILE", dest="write_lyrics",
                   help="Con un ID: escribir la letra en este fichero")
    p.add_argument("--ace-dir", default=None, metavar="DIR", dest="ace_dir",
                   help="Carpeta con el código de ACE (default: automático)")
    p.add_argument("--json", action="store_true", help="Salida como JSON")
    p.set_defaults(func=cmd_examples)

    # ── generate ───────────────────────────────────────────────────────────
    p = sub.add_parser(
        "generate", help="Genera una canción desde una descripción (y letra opcional)", formatter_class=F,
        description=textwrap.dedent("""\
            Canción completa: el LM escribe un plan, una partitura opcional (ABC)
            y tokens de música; un DiT y un decoder los convierten en audio por
            ventanas de 30.72 s.  Sin letra → instrumental.  Salida nivelada a
            −16 LUFS.  La sesión queda en la biblioteca (para retake/export).

            Ejemplos:
              generate --caption "warm indie folk, fingerpicked guitar, soft female vocal"
              generate --caption-file genre.txt --lyrics-file letra.txt \\
                  --duration 150 --seed 42 --output cancion.flac --listen
              generate --example 009 --output duo.mp3
              generate --caption "acoustic guitar ballad" --abc          # + cancion.abc
              generate --caption "string quartet" --score melodia.abc --duration 120
        """))
    _add_paths(p)
    _add_runtime(p)
    _add_text(p)
    _add_generation(p)
    p.add_argument("--score", default=None, metavar="FILE",
                   help="Partitura ABC a seguir en vez de escribir una (necesita K: y un compás completo)")
    _add_output(p, "ace_output.flac")
    p.add_argument("--no-keep", action="store_true", dest="no_keep",
                   help="Borrar la sesión al terminar (no habrá retake ni export después)")
    p.set_defaults(func=cmd_generate)

    # ── cover ──────────────────────────────────────────────────────────────
    p = sub.add_parser(
        "cover", help="Nuevo arreglo que conserva melodía y acordes de una canción", formatter_class=F,
        description=textwrap.dedent("""\
            Un cover mantiene la melodía y los acordes y cambia estilo, instrumentos,
            voz y letra.  La melodía sale de una partitura ABC: o la dás tú (--score),
            o SheetSage2 transcribe un audio (--reference).  SheetSage2 no viene con
            ACE: instálalo aparte (se explica si falta).  El cover dura lo mismo que
            el original y, sin --lyrics, usa su letra (tags del fichero).

            La transcripción se guarda como SALIDA.source.abc: puedes corregirla y
            repetir con --score sin volver a transcribir.

            Ejemplos:
              cover --reference original.flac --caption "jazz trio, brushed drums, gentle vocal" \\
                  --sheetsage2 ~/sheetsage2 --output cover.flac
              cover --score cover.source.abc --duration 185 --caption "8-bit chiptune"
        """))
    _add_paths(p)
    _add_runtime(p)
    _add_text(p)
    p.add_argument("--reference", default=None, metavar="FILE",
                   help="Audio de la canción original (SheetSage2 lo transcribe)")
    p.add_argument("--score", default=None, metavar="FILE",
                   help="Partitura ABC ya hecha, en lugar de --reference")
    p.add_argument("--sheetsage2", default=None, metavar="DIR",
                   help="Carpeta de SheetSage2 (default: ACE_SHEETSAGE2 o la guardada por acemusic)")
    p.add_argument("--melody-only", action="store_true", dest="melody_only",
                   help="Transcribir sin acordes (más libertad al acompañamiento)")
    _add_generation(p)
    _add_output(p, "ace_cover.flac")
    p.add_argument("--no-keep", action="store_true", dest="no_keep",
                   help="Borrar la sesión al terminar")
    p.set_defaults(func=cmd_cover)

    # ── retake ─────────────────────────────────────────────────────────────
    p = sub.add_parser(
        "retake", help="Conserva el principio de una canción y reescribe el resto", formatter_class=F,
        description=textwrap.dedent("""\
            Crea una canción nueva (la original se conserva) que mantiene el audio
            hasta --at y vuelve a generar el resto con otra semilla.  El corte se
            redondea hacia abajo a un token de música (80 ms).

            Ejemplos:
              retake 71e7e6b0 --at 30
              retake last --at 45 --seed 43 --output variacion.flac
        """))
    p.add_argument("song", metavar="CANCIÓN", help="ID (o prefijo único) de la canción, o 'last'")
    p.add_argument("--at", type=float, required=True, metavar="SEG",
                   help="Segundo hasta el que se conserva el audio")
    p.add_argument("--seed", type=int, default=None, metavar="N",
                   help="Semilla de la nueva versión (default: aleatoria)")
    _add_paths(p)
    _add_runtime(p)
    _add_output(p, "ace_retake.flac")
    p.set_defaults(func=cmd_retake)

    # ── score ──────────────────────────────────────────────────────────────
    p = sub.add_parser(
        "score", help="Partitura de una canción o de un audio (ABC, MIDI, MusicXML)", formatter_class=F,
        description=textwrap.dedent("""\
            Imprime o guarda la partitura de una canción de la biblioteca.  Si no
            tiene (se generó sin --abc) o se da --audio, la transcribe con
            SheetSage2.  MIDI y MusicXML necesitan abc2midi / abc2xml (PATH o
            ACEMUSIC_ABC2MIDI / ACEMUSIC_ABC2XML).

            Ejemplos:
              score --song 71e7e6b0
              score --song last --output cancion.mid
              score --audio original.mp3 --output original.abc --sheetsage2 ~/sheetsage2
        """))
    p.add_argument("--song", default=None, metavar="ID", help="Canción de la biblioteca (ID, prefijo o 'last')")
    p.add_argument("--audio", default=None, metavar="FILE", help="Audio a transcribir con SheetSage2")
    p.add_argument("--output", default=None, metavar="FILE",
                   help="Fichero de salida; formato por extensión (.abc, .mid, .musicxml). Sin él: ABC por stdout")
    p.add_argument("--format", default=None, choices=["abc", "midi", "musicxml"],
                   help="Formato de la partitura (default: según la extensión de --output)")
    p.add_argument("--sheetsage2", default=None, metavar="DIR",
                   help="Carpeta de SheetSage2 (default: ACE_SHEETSAGE2)")
    p.add_argument("--melody-only", action="store_true", dest="melody_only",
                   help="Transcribir sin acordes")
    _add_paths(p)
    p.add_argument("--verbose", action="store_true", help="Informe detallado de progreso")
    p.set_defaults(func=cmd_score)

    # ── export ─────────────────────────────────────────────────────────────
    p = sub.add_parser(
        "export", help="Guarda una canción de la biblioteca como FLAC, MP3 o WAV", formatter_class=F,
        description=textwrap.dedent("""\
            48 kHz estéreo, nivelado a −16 LUFS.  FLAC es 24 bits sin pérdida; MP3
            es 320 kbps.  Una canción detenida se exporta con lo generado.

            Ejemplos:
              export 71e7e6b0 --output cancion.mp3
              export last --output cancion.wav --listen
        """))
    p.add_argument("song", metavar="CANCIÓN", help="ID (o prefijo único) de la canción, o 'last'")
    _add_paths(p)
    _add_output(p, "ace_output.flac")
    p.add_argument("--json", action="store_true", help="Resultado como JSON")
    p.add_argument("--verbose", action="store_true", help="Informe detallado de progreso")
    p.set_defaults(func=cmd_export)

    # ── list ───────────────────────────────────────────────────────────────
    p = sub.add_parser("list", help="Lista las canciones de la biblioteca", formatter_class=F,
                       description="Canciones guardadas en --out, de la más reciente a la más antigua.")
    _add_paths(p)
    p.add_argument("--limit", type=int, default=20, metavar="N",
                   help="Máximo de canciones a listar, 0 = todas (default: 20)")
    p.add_argument("--json", action="store_true", help="Salida como JSON")
    p.add_argument("--verbose", action="store_true", help="Informe detallado de progreso")
    p.set_defaults(func=cmd_list)

    # ── show ───────────────────────────────────────────────────────────────
    p = sub.add_parser("show", help="Detalles de una canción: plan, letra, partitura", formatter_class=F,
                       description="Muestra una canción; con --caption, --lyrics o --score solo esa parte.")
    p.add_argument("song", metavar="CANCIÓN", help="ID (o prefijo único) de la canción, o 'last'")
    p.add_argument("--caption", action="store_true", help="Solo la descripción")
    p.add_argument("--lyrics", action="store_true", help="Solo la letra")
    p.add_argument("--score", action="store_true", help="Solo la partitura ABC")
    _add_paths(p)
    p.add_argument("--json", action="store_true", help="Salida como JSON")
    p.add_argument("--verbose", action="store_true", help="Informe detallado de progreso")
    p.set_defaults(func=cmd_show)

    # ── rm ─────────────────────────────────────────────────────────────────
    p = sub.add_parser("rm", help="Borra una canción de la biblioteca", formatter_class=F,
                       description="Borra la carpeta de la sesión (audio, estado y logs).")
    p.add_argument("song", metavar="CANCIÓN", help="ID (o prefijo único) de la canción")
    p.add_argument("--yes", action="store_true", help="No pedir confirmación")
    _add_paths(p)
    p.add_argument("--verbose", action="store_true", help="Informe detallado de progreso")
    p.set_defaults(func=cmd_rm)

    return parser


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)
