#!/usr/bin/env python3
r"""
ace_anatomia.py — ACE Music V1 Flash, por dentro (script autocontenido y didáctico)
====================================================================================

OBJETIVO
--------
`ace_composer.py` es una cáscara fina: valida argumentos y delega TODO en el
paquete `acemusic` (options, session, pipeline, process, timeline, lm/*, backend/*,
audio_output…). Este fichero vuelve a escribir esa capa, sin importar `acemusic`,
con el mismo reparto de responsabilidades, los mismos nombres de eventos, el mismo
protocolo entre procesos y la misma aritmética, para que puedas leerlo de arriba
abajo y entender cómo se fabrica una canción.

QUÉ ES REAL Y QUÉ ES SIMULADO
-----------------------------
  Fiel al original (código portado, con comentarios):
    · contrato del LM: formato del prompt, plan YAML, presupuesto de tokens
    · opciones y muestreo por etapa (plan / abc / music)
    · máquina de etapas del LM: plan → partitura ABC → tokens de música, con
      cursor reanudable, plan "forzado" por valores dados, reintentos
    · muestreo: máscara de vocabulario, penalización por ventana, temperatura,
      top-k, top-p
    · sampler de flujo del DiT: Euler y Adams-Bashforth de 3.er orden (AB3)
    · ruido determinista del DiT (Threefry2x32, el mismo que MLX)
    · inpainting entre ventanas del DiT (referencia, prefijo bloqueado, "redo")
    · Timeline: ventanas de streaming, fundido cruzado y PCM estable
    · decodificador por trozos con solape (propiedad de cada trozo)
    · Session: estado en disco (state.npz, audio.f32, events.jsonl), retake
    · Pipeline: coordinador con 2 procesos worker hablando JSON-lines
    · masterización: ganancia a −16 LUFS (K-weighting, BS.1770) y soft-clip

  Simulado (sustituye a los pesos neuronales, que no caben en un script):
    · "SimLM": un LM de juguete con vocabulario de bytes + 32 768 tokens de
      música. Su distribución de logits es artificial, pero pasa por el MISMO
      muestreador real, así que ves cómo actúan top-k, top-p, penalización…
    · "SimDiT": un modelo de velocidad de juguete que sí es integrado por el
      solver real (AB3/Euler) a partir de ruido real.
    · "SimDecoder": un sintetizador aditivo en vez de la red espectral + iSTFT.

  Los modelos de verdad (LM de 24 capas con bucle, DSpark, DiT 2B, decodificador
  convolucional) viven en `acemusic/backend/*`. Con `--backend real` este script
  lanza ESOS workers como procesos externos, pero el coordinador, el protocolo y
  todo lo demás siguen siendo los de este fichero (ver "BACKEND REAL").

LAS TRES PIEZAS DEL SISTEMA (resumen de docs/HOW_IT_WORKS.md)
--------------------------------------------------------------
        caption + lyrics
              │
   ┌──────────▼───────────┐  1) PLAN   (YAML: bpm, caption, duration, keyscale,
   │   LM en bucle (2B)   │               language, timesignature)
   │  proceso worker "lm" │  2) ABC    (partitura opcional, notación ABC)
   └──────────┬───────────┘  3) MÚSICA (25 tokens/s, vocabulario de 32 768)
              │ tokens de música (streaming: llegan mientras se escriben)
   ┌──────────▼───────────┐  flow matching: ruido → latente 128 canales a
   │  DiT 2B (+ textos)   │  25 fotogramas/s; 16 evaluaciones por ventana
   │ worker "audio"       │
   └──────────┬───────────┘
              │ latente
   ┌──────────▼───────────┐  predice un espectro y lo pasa por iSTFT →
   │ decodificador audio  │  PCM estéreo a 48 kHz (1 920 muestras por fotograma)
   └──────────────────────┘

MAPA: DÓNDE ESTÁ CADA COSA DE `acemusic` EN ESTE FICHERO
---------------------------------------------------------
  §1  acemusic/lm/contract.py, lm/conditions.py   → contrato del LM y condiciones
  §2  acemusic/options.py                         → validate_options, sampling
  §3  acemusic/solver.py, backend/pytorch/dit_sampling.py, dit_noise.py
  §4  acemusic/timeline.py                        → Timeline, Window
  §5  acemusic/session.py                         → Session
  §6  acemusic/audio_output.py                    → masterización y escritura
  §7  acemusic/process.py                         → Worker (JSON-lines)
  §8  acemusic/lm/stages.py                       → LMStages (máquina de etapas)
  §9  (modelos simulados)                         → sustituye a backend/*
  §10 acemusic/backend/audio.py                   → manejador del worker de audio
  §11 acemusic/pipeline.py                        → Pipeline (coordinador)
  §12 acemusic/backend/__init__.py                → worker_commands
  §13 ace_composer.py / acemusic/generate.py      → comandos de línea de órdenes

QUÉ SE HA DEJADO FUERA (existe en acemusic; no hace falta para entender el flujo)
  · decodificar varias canciones a la vez (run_group, RowGroup, `concurrency`)
  · modo staged (el LM termina y deja la GPU antes de cargar DiT/decoder)
  · pausar el LM mientras renderiza una ventana (ACEMUSIC_LOW_VRAM)
  · retake de partitura (Session.fork_score), cover con SheetSage2
  · warm-up, profiling, cuantización, kernels Triton/GDN, backends C++/MLX/vLLM
  · el servicio Rust (cola HTTP, biblioteca, app de escritorio)

USO
---
  # Aprender sin GPU ni modelos: todo el pipeline con modelos de juguete
  python ace_anatomia.py generate --caption "warm indie folk, soft vocal" \
        --duration 40 --seed 7 --abc --trace -o demo.wav

  # Ver los mensajes crudos entre coordinador y workers (JSON-lines)
  python ace_anatomia.py generate --caption "piano" --duration 20 --trace-wire

  # Herramientas de estudio (no generan audio)
  python ace_anatomia.py prompt   --caption "jazz trio" --lyrics-file letra.txt
  python ace_anatomia.py timeline --seconds 100 --redo 16
  python ace_anatomia.py solver   --sampler ab3 --steps 15 --shift 3

  # Biblioteca de sesiones
  python ace_anatomia.py list
  python ace_anatomia.py retake last --at 12 --seed 9 -o variacion.wav
  python ace_anatomia.py export last -o cancion.flac

  # BACKEND REAL (necesita el código de ACE, los modelos y una GPU/Apple silicon)
  python ace_anatomia.py generate --backend real --ace-dir ~/ACE-Music-V1-Flash-main \
        --model-dir ~/.ace/models --caption "warm indie folk" -o cancion.flac

Dependencias del modo sim: Python ≥ 3.9, numpy, scipy; soundfile (opcional:
FLAC/MP3; sin él solo se escribe WAV); PyYAML (opcional); py3langid (opcional).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
import traceback
import wave
import zlib
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock, RLock, Thread
from time import perf_counter
from uuid import uuid4

import numpy as np

try:
    import soundfile  # opcional: FLAC y MP3
except ImportError:  # pragma: no cover
    soundfile = None


# ══════════════════════════════════════════════════════════════════════════════
#  §0  AJUSTES GLOBALES DE DEPURACIÓN
# ══════════════════════════════════════════════════════════════════════════════

class Debug:
    """Interruptores de depuración (los fija la línea de órdenes)."""
    trace = False   # imprime cada evento de la sesión, resumido
    wire = False    # imprime cada línea JSON que cruza una tubería
    verbose = False  # mensajes de log del coordinador


def log(message: str):
    if Debug.verbose or Debug.trace:
        print(f"  · {message}", file=sys.stderr, flush=True)


def clip(value, n=90):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = text.replace("\n", "⏎")
    return text if len(text) <= n else text[: n - 1] + "…"


# ══════════════════════════════════════════════════════════════════════════════
#  CONSTANTES DE TIEMPO (acemusic/timeline.py)
# ══════════════════════════════════════════════════════════════════════════════
#
#   Un "fotograma" es la unidad común de las tres redes:
#     · el LM escribe 1 token de música por fotograma (25 por segundo)
#     · el DiT produce 1 vector de 128 canales por fotograma (el "latente")
#     · el decodificador saca 1 920 muestras estéreo por fotograma (48 kHz / 25)
#
FRAME_RATE = 25
SAMPLE_RATE = 48_000
SAMPLES_PER_FRAME = SAMPLE_RATE // FRAME_RATE      # 1920
CODEC_TAIL = 480                                   # cola del códec en versiones antiguas
CONTEXT = 256                                      # fotogramas de contexto de cada ventana
HOP = 512                                          # fotogramas nuevos por ventana
WINDOW_FRAMES = CONTEXT + HOP                      # 768 fotogramas = 30.72 s

MUSIC_TOKEN_RATE_HZ = 25
MUSIC_TOKEN_VOCAB = 32_768
MAX_DURATION_SECONDS = 600
MIN_AUTOMATIC_DURATION_SECONDS = 30
MAX_CODE_NEW_TOKENS = MAX_DURATION_SECONDS * MUSIC_TOKEN_RATE_HZ   # 15 000
COT_RETRY_SEED_STRIDE = 1_000_003

# Valor del `shift` del sampler (en el original viene de dit/config.json →
# "sampler"/"shift"; aquí 3.0 es solo el valor de juguete del backend sim).
DIT_SHIFT = 3.0


# ══════════════════════════════════════════════════════════════════════════════
#  §1  CONTRATO DEL LM: prompt, plan YAML, presupuesto de tokens
#      (acemusic/lm/contract.py y acemusic/lm/conditions.py)
# ══════════════════════════════════════════════════════════════════════════════
#
#  El LM es un Qwen3.5-style con plantilla de chat. Recibe UN único texto que
#  contiene la descripción y la letra, y escribe a continuación, en este orden:
#
#     <think>\nbpm: 96\ncaption: …\nduration: 150\nkeyscale: D minor\n
#     language: en\ntimesignature: 4\n</think>          ← PLAN (YAML)
#     \n<abc>\nX:1\n…\nK:Dm\n| … |\n</abc>              ← PARTITURA (opcional)
#     \n\n<|00123|><|20004|>…<|im_end|>                  ← TOKENS DE MÚSICA
#
#  Cada etapa usa un prefijo distinto (el prompt + lo ya escrito) y solo puede
#  emitir su tipo de token (ver máscaras en §9). Así no hay deriva entre texto
#  y música.

SYSTEM_PROMPT = "# Instruction\nGenerate audio semantic tokens based on the given conditions:\n\n"


def usable_caption(value):
    """Un caption del plan solo vale si es texto no vacío y no un "N/A"."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text if text and text.casefold() not in {"n/a", "none", "null"} else None


def is_instrumental_lyric(value) -> bool:
    """Letra vacía o solo etiquetas ([Verse], [Chorus], [00:12]…) = instrumental."""
    text = str(value or "")
    if not text.strip():
        return True
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if re.fullmatch(r"\[\s*\*\s*\]", stripped):
            continue
        if re.fullmatch(r"(?:\[\d{1,2}:\d{2}\]\s*)*(?:\[[^]]+\]\s*)+", stripped):
            continue
        return False
    return True


def prepare_user_prompt(caption: str, lyrics: str) -> str:
    """Mensaje de usuario: caption y letra normalizados, recortados a 4096 caracteres."""
    caption = caption.strip()
    if not caption:
        raise ValueError("LM caption cannot be empty")
    normalized = lyrics.replace("\r\n", "\n").replace("\r", "\n")
    normalized = "\n".join(line.strip() for line in normalized.splitlines())
    if is_instrumental_lyric(normalized):
        normalized = "[Instrumental]"
    return f"# Caption\n{caption}\n\n# Lyric\n{normalized}\n"[:4096]


def build_chat_prompt(user_prompt: str, *, system_prompt: str = SYSTEM_PROMPT) -> str:
    """Plantilla de chat de entrenamiento (sin el bloque <think> vacío por defecto).

    El system prompt va sin espacios finales, igual que en el entrenamiento.
    Termina en "<|im_start|>assistant\\n": a partir de ahí escribe el modelo.
    """
    return (
        f"<|im_start|>system\n{system_prompt.rstrip()}<|im_end|>\n"
        f"<|im_start|>user\n{user_prompt}<|im_end|>\n"
        "<|im_start|>assistant\n"
    )


def extract_cot(text: str):
    """Devuelve (plan hasta </think> incluido, ¿está cerrado?)."""
    marker = "</think>"
    if marker in text:
        return text.split(marker, 1)[0] + marker, True
    return text, False


def _mini_yaml(body: str) -> dict:
    """Plan B si no hay PyYAML: el plan es un YAML plano de `clave: valor`."""
    out = {}
    for line in body.splitlines():
        m = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if not m:
            continue
        v = m.group(2).strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            try:
                v = json.loads(v) if v[0] == '"' else v[1:-1]
            except ValueError:
                v = v[1:-1]
        else:
            for cast in (int, float):
                try:
                    v = cast(v)
                    break
                except ValueError:
                    pass
        out[m.group(1)] = v
    return out


def parse_cot_metadata(cot_text: str) -> dict:
    """Lee los campos del plan. Lanza ValueError/TypeError si no es un YAML válido
    (el coordinador de etapas lo trata como "plan malo" y reintenta)."""
    body = cot_text.replace("<think>", "").replace("</think>", "").strip()
    try:
        import yaml
        try:
            parsed = yaml.safe_load(body)
        except Exception as error:
            raise ValueError(f"CoT is not valid YAML: {error}") from error
    except ImportError:
        parsed = _mini_yaml(body)
    if not isinstance(parsed, dict):
        raise TypeError(f"CoT YAML must be a mapping, got {type(parsed).__name__}")
    result = {}
    for key in ("caption", "bpm", "keyscale", "timesignature", "duration", "language"):
        value = parsed.get(key)
        if key == "caption":
            value = usable_caption(value)
        if value in (None, "", "N/A"):
            continue
        if key == "timesignature":
            value = str(value)
        result[key] = value
    return result


def code_generation_budget(duration_seconds: float, *, configured_max: int = MAX_CODE_NEW_TOKENS) -> int:
    """Tope exacto de tokens de música: floor(duración · 25). Sin holgura."""
    if not math.isfinite(duration_seconds) or not 0 < duration_seconds <= MAX_DURATION_SECONDS:
        raise ValueError(f"duration_seconds must be finite and in (0, {MAX_DURATION_SECONDS}]")
    budget = math.floor(duration_seconds * MUSIC_TOKEN_RATE_HZ)
    if budget < 2:
        raise ValueError("duration_seconds must allow at least one music-token pair")
    if budget > configured_max:
        raise ValueError(f"duration requires {budget} tokens, exceeds configured_max={configured_max}")
    return budget


def inferred_duration_seconds(cot_metadata: dict, *, units_per_second: int = 1) -> float:
    """Duración que el plan declara (algunos checkpoints antiguos la daban en medios)."""
    if units_per_second not in (1, 2):
        raise ValueError("cot_duration_units_per_second must be 1 or 2")
    value = cot_metadata.get("duration")
    if isinstance(value, bool):
        raise TypeError("CoT duration must be a finite number")
    try:
        duration = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError("CoT duration must be a finite number") from error
    if not math.isfinite(duration):
        raise ValueError("CoT duration must be a finite number")
    return duration // 2 if units_per_second == 2 else duration


def automatic_code_generation_budget(cot_metadata: dict, *, units_per_second: int = 1):
    """Cuando el MODELO elige la duración: se fija a [30 s, tope] y se condiciona al DiT."""
    duration = inferred_duration_seconds(cot_metadata, units_per_second=units_per_second)
    ceiling = min(MAX_DURATION_SECONDS, MAX_CODE_NEW_TOKENS / MUSIC_TOKEN_RATE_HZ)
    resolved = max(MIN_AUTOMATIC_DURATION_SECONDS, min(duration, ceiling))
    return code_generation_budget(ceiling), resolved


def replace_cot_field(cot_text: str, key: str, value: str) -> str:
    """Cambia SOLO el valor de un campo del plan (o lo añade antes de </think>)."""
    start = cot_text.index("<think>") + len("<think>")
    end = cot_text.index("</think>", start)
    body = cot_text[start:end]
    m = re.search(rf"(?m)^{re.escape(key)}:[ \t]*(.*)$", body)
    if m:
        return cot_text[: start + m.start(1)] + value + cot_text[start + m.end(1):]
    return cot_text[:end].rstrip() + f"\n{key}: {value}\n" + cot_text[end:]


def replace_cot_duration(cot_text: str, duration_seconds: float, *, units_per_second: int = 1) -> str:
    code_generation_budget(duration_seconds)
    return replace_cot_field(cot_text, "duration", format(duration_seconds * units_per_second, ".15g"))


def cot_retry_seed(actual_seed: int, retry_index: int) -> int:
    """Cada reintento del plan usa otra semilla, separada por un primo grande."""
    if retry_index < 0:
        raise ValueError(f"retry_index must be non-negative, got {retry_index}")
    return actual_seed + retry_index * COT_RETRY_SEED_STRIDE


def raw_music_tokens_from_ids(token_ids, *, music_token_id_offset: int, music_token_id_max: int):
    """Los 32 768 tokens de música son ids contiguos del vocabulario del LM.
    El "código" de música (0..32767) es id − primer_id. Los demás ids se descartan."""
    return [t - music_token_id_offset for t in token_ids if music_token_id_offset <= t <= music_token_id_max]


def completed_abc_prefix(text: str) -> str:
    """Parte de una partitura ABC que llega hasta el último compás COMPLETO.

    Necesita una cabecera `K:` y al menos una nota antes de una barra. Se ignoran
    comentarios, cabeceras `X:` y acordes entre comillas, que pueden contener "|".
    """
    header = re.search(r"^K:[^\n]*\n", text, re.M)
    if header is None:
        return ""
    body = text[header.end():]
    excluded = re.compile(r'^\s*(?:%|[A-Za-z]:).*?$|"[^"\n]*"|%[^\n]*', re.M)
    notation = excluded.sub(lambda match: " " * len(match[0]), body)
    boundary = None
    for match in re.finditer(r"\|(?:\||\]|:)?|:\|", notation):
        boundary = match.end()
    if boundary is None or not re.search(r"[A-Ga-gzZ]", notation[:boundary]):
        return ""
    return text[: header.end() + boundary]


# Orden en que el modelo escribe los campos del plan (así se entrenó).
PLAN_FIELDS = ("bpm", "caption", "duration", "keyscale", "language", "timesignature")


def given_plan_prefix(text: str, given: dict):
    """¿Se aparta el plan escrito de los valores que el usuario fijó?

    `given` mapea campo → texto del valor pedido. Devuelve el plan cortado en el
    primer campo dado que falta o difiere, con ese campo ya escrito como se pidió,
    para que el modelo SIGA desde ahí (así todo lo que escribe después es coherente
    con el valor fijado). Devuelve None si el plan ya respeta todos los valores.
    """
    fields = [(m.start(), m.group(1), m.group(2).strip()) for m in re.finditer(r"(?m)^([a-z_]+):(.*)$", text)]
    for key in PLAN_FIELDS:
        if key not in given:
            continue
        written = next((f for f in fields if f[1] == key), None)
        if written is not None and written[2] == given[key]:
            continue
        if written is not None:
            cut = written[0]
        else:
            later = [f[0] for f in fields if f[1] in PLAN_FIELDS and PLAN_FIELDS.index(f[1]) > PLAN_FIELDS.index(key)]
            cut = min(later) if later else text.index("</think>")
        return text[:cut] + f"{key}: {given[key]}\n"
    return None


def completed_metadata(text: str, parse):
    """Vista previa de metadatos mientras se escribe el plan: solo campos completos."""
    text = text.removeprefix("<think>")
    fields = list(re.finditer(r"(?m)^[a-z][a-z_]*:\s*", text))
    if len(fields) < 2:
        return {}
    try:
        return parse(text[: fields[-1].start()])
    except (ValueError, TypeError):
        return {}


# ---- Condiciones de texto que el LM entrega al DiT (lm/conditions.py) --------
#
#  El DiT NO lee el prompt del LM: recibe dos textos con otro formato, uno para
#  el "prompt encoder" (caption + metas) y otro para el "lyrics encoder".

MUSIC_TOKEN_TASK_INSTRUCTION = "Generate audio semantic tokens based on the given conditions:"
CAPTION_PROMPT = "# Instruction\n{}\n\n# Caption\n{}\n\n# Metas\n{}<|endoftext|>\n"
LYRIC_PROMPT = "# Languages\n{}\n\n# Lyric\n{}<|endoftext|>\n"

_identifier = None


def dit_language(planned, lyrics: str) -> str:
    """Un único código de idioma, como en el entrenamiento ("zxx" = instrumental).

    Letra sin palabras fuera de [etiquetas] → "zxx"; si no, el idioma del plan; si el
    plan no lo da, se identifica con py3langid (si está instalado)."""
    global _identifier
    words = re.sub(r"\[[^\]]*\]", " ", lyrics or "").strip()
    if not words:
        return "zxx"
    first = str(planned or "").split(",")[0].strip()
    if first and first not in ("unknown", "und", "zxx", "None", "none", "null", "N/A"):
        return first
    try:
        if _identifier is None:
            from py3langid.langid import MODEL_FILE, LanguageIdentifier
            _identifier = LanguageIdentifier.from_pickled_model(MODEL_FILE, norm_probs=True)
        return _identifier.classify(words)[0]
    except Exception:
        return "en"


def _meta_text(value) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "N/A"
    text = str(value).strip()
    return "N/A" if text in {"", "-1", "None", "none", "null", "N/A"} else text


def format_condition(condition: dict):
    """(texto del prompt encoder, texto del lyrics encoder) para un `condition`."""
    ts = _meta_text(condition.get("timesignature"))
    if ts != "N/A":
        ts = ts.replace("time signature", "").strip() or "N/A"
    metadata = (
        f"- bpm: {_meta_text(condition.get('bpm'))}\n"
        f"- timesignature: {ts}\n"
        f"- keyscale: {_meta_text(condition.get('keyscale'))}\n"
        f"- duration: {math.ceil(condition['duration_seconds'])} seconds\n"
    )
    prompt_text = CAPTION_PROMPT.format(MUSIC_TOKEN_TASK_INSTRUCTION, condition["caption"], metadata)
    lyrics = condition.get("lyrics", "")
    lyric_text = LYRIC_PROMPT.format(dit_language(condition.get("vocal_language"), lyrics), lyrics)
    return prompt_text, lyric_text


# ══════════════════════════════════════════════════════════════════════════════
#  §2  OPCIONES DE UNA PETICIÓN  (acemusic/options.py)
# ══════════════════════════════════════════════════════════════════════════════

# Muestreo por etapa. "penalty" multiplica (logit negativo) o divide (positivo) el
# logit de cada token que aparece entre los últimos `window` tokens de LA ETAPA,
# una vez por aparición. window = 0 la desactiva.
#   plan : casi determinista y variado (temperature 1, top_p .9, sin penalización)
#   abc  : más frío (0.7), penalización suave contra bucles de notas
#   music: caliente (1.0), top_k 100 y penalización fuerte (1.2) en 50 tokens
SAMPLING_DEFAULTS = {
    "plan": {"temperature": 1.0, "top_k": 30, "top_p": 0.9, "penalty": 1.0, "window": 0},
    "abc": {"temperature": 0.7, "top_k": 30, "top_p": 0.9, "penalty": 1.005, "window": 100},
    "music": {"temperature": 1.0, "top_k": 100, "top_p": 0.95, "penalty": 1.2, "window": 50},
}
SAMPLING_RANGES = {
    "temperature": (0.05, 2.0), "top_k": (1, 1000), "top_p": (0.01, 1.0),
    "penalty": (1.0, 2.0), "window": (0, 100),
}


def validate_sampling(values: dict) -> dict:
    """Muestreo de cada etapa: lo que pide la petición y, si no, los valores por defecto.
    Admite forma anidada {"sampling": {"music": {"top_k": 50}}} o plana "sampling.music.top_k"."""
    nested = values.get("sampling") or {}
    out = {}
    for stage, defaults in SAMPLING_DEFAULTS.items():
        out[stage] = {}
        for name, default in defaults.items():
            value = (nested.get(stage) or {}).get(name, values.get(f"sampling.{stage}.{name}"))
            value = default if value is None or value == "" else float(value)
            low, high = SAMPLING_RANGES[name]
            if not low <= value <= high:
                raise ValueError(f"sampling {name} must be between {low} and {high}")
            if isinstance(default, int):
                if not float(value).is_integer():
                    raise ValueError(f"sampling {name} must be a whole number")
                value = int(value)
            out[stage][name] = value
    return out


def score_metas(abc: str) -> dict:
    """Tonalidad, compás y tempo de una partitura ABC, escritos como los escribe el plan
    ("B♭ major", numerador del compás, negras por minuto). Sirven en un cover: el plan
    se escribe con los valores de la partitura dada."""
    metas = {}
    key = re.search(r"^K:\s*([A-G])([#b]?)(m|min|minor|maj|major)?\s*$", abc, re.M)
    if key:
        mode = "minor" if key[3] in ("m", "min", "minor") else "major"
        metas["keyscale"] = f"{key[1]}{key[2].replace('b', '♭')} {mode}"
    metre = re.search(r"^M:\s*(\d+)/(\d+)\s*$", abc, re.M)
    if metre:
        metas["timesignature"] = metre[1]
    tempo = re.search(r"^Q:\s*(\d+)/(\d+)\s*=\s*(\d+(?:\.\d+)?)\s*$", abc, re.M)
    if tempo:
        bpm = float(tempo[3]) * 4 * int(tempo[1]) / int(tempo[2])
        metas["bpm"] = int(bpm) if bpm.is_integer() else round(bpm, 1)
    return metas


def default_steps(sampler: str) -> int:
    """AB3 con 15 intervalos = 16 evaluaciones del DiT (la receta evaluada)."""
    return {"ab3": 15, "euler50": 50}.get(sampler, 16)


def validate_options(values: dict) -> dict:
    """Valida los controles de la petición ANTES de arrancar ningún modelo."""
    out = {
        "caption": str(values.get("caption") or "").strip(),
        "lyrics": str(values.get("lyrics") or "").strip(),
        "abc": bool(values.get("abc", True)),
        "music": bool(values.get("music", True)),
    }
    if not out["caption"] or len(out["caption"]) + len(out["lyrics"]) > 4096:
        raise ValueError("caption is required and combined text must fit 4096 characters")
    for name in ("duration", "max_duration"):
        value = values.get(name)
        if value is None or value == "":
            out[name] = None
            continue
        seconds = float(value)
        if not math.isfinite(seconds) or seconds < 0.08:
            raise ValueError(f"{name} must be finite and at least 0.08")
        out[name] = min(seconds, MAX_DURATION_SECONDS)
    if out["duration"] is not None and out["max_duration"] is not None:
        out["duration"] = min(out["duration"], out["max_duration"])
    bpm = values.get("bpm")
    out["bpm"] = None if bpm is None or bpm == "" else float(bpm)
    if out["bpm"] is not None and not 0.08 <= out["bpm"] <= 300:
        raise ValueError("bpm must be finite and between 0.08 and 300")
    for name in ("keyscale", "timesignature"):
        out[name] = str(values.get(name) or "").strip() or None
    # Sin semilla (o negativa) se sortea aquí. Se guarda con la sesión: así la canción
    # se puede reproducir a partir de sus entradas guardadas.
    seed = values.get("seed")
    out["seed"] = secrets.randbits(32) if seed is None or seed == "" or int(seed) < 0 else int(seed)
    # `redo`: cuántos fotogramas del solape se RE-renderizan al encadenar ventanas.
    out["redo"] = int(values.get("redo", 16))
    if out["redo"] not in (12, 16, 32):
        raise ValueError("redo must be 12, 16 or 32")
    out["sampler"] = values.get("sampler", "ab3")
    if out["sampler"] not in ("euler", "euler50", "euler16", "ab3"):
        raise ValueError("unknown sampler")
    raw_steps = float(values.get("steps") or default_steps(out["sampler"]))
    if not 1 <= raw_steps <= 100 or not raw_steps.is_integer():
        raise ValueError("DiT steps must be an integer from 1 to 100")
    out["steps"] = int(raw_steps)
    if values.get("fixed_window") is True:
        out["fixed_window"] = True
    # Streaming: renderiza ventanas mientras llegan tokens; si no, una sola pasada al final.
    out["streaming"] = values.get("streaming", True) not in (False, "false", "off", "0", 0)
    raw_cfg = values.get("cfg_scale")
    out["cfg_scale"] = 1.0 if raw_cfg in (None, "") else float(raw_cfg)  # evaluado: sin guía
    if not 1 <= out["cfg_scale"] <= 20:
        raise ValueError("DiT guidance scale must be between 1 and 20")
    out["sampling"] = validate_sampling(values)
    # Partitura dada (cover): el LM escribe su plan, luego toma ESTA partitura en vez de
    # escribir una, y sigue con los tokens de música.
    score = str(values.get("score") or "").strip()
    if score:
        complete = completed_abc_prefix(score + "\n")
        if not complete:
            raise ValueError("The musical score needs a K: header and at least one complete bar")
        out["score"] = complete
        out["abc"] = True
        # Tonalidad/compás/tempo de la partitura fijan el plan, salvo que la petición los dé.
        for name, value in score_metas(complete).items():
            if out.get(name) is None:
                out[name] = value
    out["concurrency"] = int(values.get("concurrency") or 1)
    out["score_batch"] = int(values.get("score_batch", 4))
    return out


# ══════════════════════════════════════════════════════════════════════════════
#  §3  SOLVER DE FLUJO Y RUIDO DEL DiT
#      (backend/pytorch/dit_sampling.py, dit_noise.py, acemusic/solver.py)
# ══════════════════════════════════════════════════════════════════════════════
#
#  El DiT está entrenado con *flow matching*. Con x0 = latente limpio, eps = ruido y
#  t ∈ [0, 1], el estado en el instante t es
#
#                state(t) = (1 − t)·x0 + t·eps            (t = 1: ruido puro)
#
#  y la red predice la velocidad v ≈ eps − x0. Integrar la EDO de t = 1 a t = 0 da x0.
#  El estado se lleva como el PAR (x0, eps): cada paso reconstruye
#      state = (1 − t)·x0 + t·eps
#      x0'   = state − t·v         (con el v de ese paso)
#      eps'  = state + (1 − t)·v
#  Las mallas de tiempos no son uniformes: se "desplazan" (shift) para dedicar más
#  pasos a los instantes ruidosos:  t = shift·u / (1 + (shift − 1)·u),  u: 1 → 0.

def euler_times(steps: int, shift: float) -> np.ndarray:
    """Nodos de tiempo de t=1 a t=0: steps + 1 valores."""
    if steps < 1:
        raise ValueError("steps must be at least 1")
    u = np.linspace(1.0, 0.0, steps + 1, dtype=np.float32)
    return (shift * u / (1 + (shift - 1) * u)).astype(np.float32)


def euler_sample(predict, noise, times):
    """Euler: una evaluación del modelo por intervalo."""
    x0 = np.zeros_like(noise)
    eps = noise
    for index in range(len(times) - 1):
        time = float(times[index])
        velocity = predict(x0, eps, time)
        state = (1 - time) * x0 + time * eps
        x0 = state - time * velocity
        eps = state + (1 - time) * velocity
    return x0


def adams_bashforth_weights(nodes, start: float, end: float):
    """Pesos de la extrapolación polinómica de Adams-Bashforth con paso VARIABLE.

    `nodes` = tiempos de las velocidades pasadas, la más reciente primero. Se integra
    el polinomio de Lagrange que pasa por (nodo, velocidad) sobre [end, start] con
    cuadratura de Gauss-Legendre de 2 puntos (exacta hasta grado 3). Con pasos
    iguales da 1; 3/2, −1/2; 23/12, −16/12, 5/12 (los coeficientes clásicos).
    """
    middle, half = (start + end) / 2, (start - end) / 2
    points = (middle - half / math.sqrt(3), middle + half / math.sqrt(3))

    def basis(index, x):
        value = 1.0
        for other, node in enumerate(nodes):
            if other != index:
                value *= (x - node) / (nodes[index] - node)
        return value

    return [sum(basis(i, x) for x in points) / 2 for i in range(len(nodes))]


def ab3_sample(predict, noise, times):
    """AB3 con arranque de punto medio.

    Paso 0: Euler de punto medio (2 evaluaciones) para sembrar el historial.
    Paso 1: AB2.  Pasos siguientes: AB3. Una evaluación por paso desde el 1.º.
    Con `times` de N intervalos hay N + 1 evaluaciones del modelo en total.
    """
    if len(times) < 2:
        raise ValueError("the ab3 sampler needs at least two grid nodes")
    x0 = np.zeros_like(noise)
    eps = noise
    history = []
    for index in range(len(times) - 1):
        time = float(times[index])
        step = time - float(times[index + 1])
        state = (1 - time) * x0 + time * eps
        velocity = predict(x0, eps, time).astype(np.float32)
        history = [(time, velocity), *history[:2]]
        if index == 0:
            half = (state - time * velocity, state + (1 - time) * velocity)
            increment = predict(*half, time - step / 2).astype(np.float32)
        else:
            weights = adams_bashforth_weights([n for n, _ in history], time, time - step)
            increment = sum(w * v for w, (_, v) in zip(weights, history))
        x0 = state - time * increment
        eps = state + (1 - time) * increment
    return x0


def flow_sample(sampler: str, predict, noise, steps: int, shift: float):
    """Resuelve la EDO con EXACTAMENTE `steps` evaluaciones de la red."""
    if sampler not in ("euler", "ab3"):
        raise ValueError(f"unknown flow sampler {sampler!r}")
    if sampler == "ab3" and steps < 2:
        raise ValueError("the ab3 sampler needs steps >= 2")
    if sampler == "euler":
        return euler_sample(predict, noise, euler_times(steps, shift))
    return ab3_sample(predict, noise, euler_times(steps - 1, shift))


def seeded_noise(frames: int, seed: int) -> np.ndarray:
    """Ruido N(0,1) [frames, 128] idéntico al de `mlx.random.normal` con esa semilla.

    Se implementa a mano Threefry2x32 (20 rondas) con el contador partido en dos
    mitades como hace MLX, y luego uniforme→normal con erfinv. Así el backend MLX
    y el de PyTorch generan EXACTAMENTE la misma canción a igual semilla.
    """
    from scipy.special import erfinv

    half = frames * 128 // 2
    key_hi = (seed >> 32) & 0xFFFFFFFF
    key_lo = seed & 0xFFFFFFFF
    keys = (key_hi, key_lo, key_hi ^ key_lo ^ 0x1BD11BDA)
    left = np.arange(half, dtype=np.uint32) + np.uint32(key_hi)
    right = np.arange(half, 2 * half, dtype=np.uint32) + np.uint32(key_lo)
    rotations = ((13, 15, 26, 6), (17, 29, 16, 24))
    with np.errstate(over="ignore"):
        for block in range(5):
            for shift in rotations[block % 2]:
                left += right
                right = left ^ ((right << np.uint32(shift)) | (right >> np.uint32(32 - shift)))
            left += np.uint32(keys[(block + 1) % 3])
            right += np.uint32((keys[(block + 2) % 3] + block + 1) & 0xFFFFFFFF)
    uniform = np.concatenate((left, right)).astype(np.float32) * np.float32(2.0 ** -32)
    upper = np.nextafter(np.float32(1.0), np.float32(0.0))
    np.minimum(uniform, upper, out=uniform)
    uniform *= 2
    uniform -= upper
    normal = erfinv(uniform).astype(np.float32) * np.float32(2 ** 0.5)
    return normal.reshape(frames, 128)


# ══════════════════════════════════════════════════════════════════════════════
#  §4  TIMELINE: VENTANAS DE STREAMING Y PCM ESTABLE  (acemusic/timeline.py)
# ══════════════════════════════════════════════════════════════════════════════
#
#  El DiT no espera a la canción entera. En cuanto hay 768 fotogramas de tokens
#  (30.72 s) renderiza la 1.ª ventana. Cada ventana siguiente RETROCEDE 256
#  fotogramas (contexto: continúa el audio ya oído en vez de arrancar en frío) y
#  añade 512 nuevos:
#
#     ventana 0:  [0 ........................ 768)
#     ventana 1:            [512 ............................ 1280)
#     ventana 2:                       [1024 ........................ 1792)
#                           └─ solape de 256 fotogramas ─┘
#
#  Del solape, los primeros (overlap − redo) fotogramas están BLOQUEADOS (se copian
#  del latente anterior) y los últimos `redo` se re-renderizan y se funden con el
#  latente anterior con una rampa lineal (ver SimDiT.generate). En el audio, la
#  cola aún "editable" se funde con la ventana siguiente (Timeline.accept).

@dataclass(frozen=True)
class Window:
    start: int      # primer fotograma absoluto de la ventana
    end: int        # último + 1
    overlap: int    # fotogramas que coinciden con la ventana anterior
    redo: int       # de ellos, los que se vuelven a renderizar
    final: bool     # ¿es la última ventana?

    @property
    def locked(self) -> int:
        return self.overlap - self.redo

    @property
    def stable_pcm_end(self) -> int:
        """Muestra absoluta hasta la que ya se puede publicar sin esperar a la siguiente."""
        stable_frames = self.end if self.final else max(0, self.end - CONTEXT)
        return stable_frames * SAMPLES_PER_FRAME


class Timeline:
    """Lleva latente, audio publicado (`committed`) y cola pendiente (`pending`)."""

    def __init__(self, redo: int = 16, *, fixed_window: bool = False):
        if redo not in (12, 16, 32):
            raise ValueError("redo must be 12, 16 or 32 frames")
        self.redo = redo
        self.fixed_window = fixed_window
        self.latent = np.empty((0, 128), np.float32)
        # El primer paquete reproducible puede llegar antes de aceptar la ventana completa.
        self.first_packet_latent = np.empty((0, 128), np.float32)
        self.committed = 0                       # muestras ya publicadas
        self.pending = np.empty((0, 2), np.float32)  # cola editable a fundir con la siguiente
        self.retake = False

    def next_window(self, available: int, closed: bool):
        """¿Hay tokens para otra ventana? Espera la ventana exacta salvo que la fuente
        haya terminado (`closed`), en cuyo caso renderiza lo que quede."""
        previous = len(self.latent)
        if available <= previous:
            return None
        overlap = min(previous, CONTEXT)
        if self.fixed_window:
            target = previous - overlap + WINDOW_FRAMES
        else:
            target = previous + HOP if previous or self.retake else CONTEXT
        if not closed and available < target:
            return None
        end = min(available, target)
        redo = min(overlap, self.redo) if not self.retake else 0
        return Window(previous - overlap, end, overlap, redo, closed and end == available)

    def reference(self, window: Window) -> np.ndarray:
        """Copia del solape anterior (el DiT lo recibe como referencia)."""
        return self.latent[window.start: window.start + window.overlap].copy()

    def accept(self, window: Window, latent: np.ndarray, pcm: np.ndarray, *, pcm_start: int = 0,
               codec_tail: int = CODEC_TAIL):
        """Funde el PCM editable en posiciones absolutas y publica el prefijo estable."""
        if len(self.latent) != window.start + window.overlap:
            raise ValueError("stale DiT window")
        length = window.end - window.start
        expected = length * SAMPLES_PER_FRAME - codec_tail
        if (codec_tail not in (0, CODEC_TAIL) or not 0 <= pcm_start <= expected
                or latent.shape != (length, 128) or pcm.shape != (expected - pcm_start, 2)):
            raise ValueError("invalid latent or decoded sample range")
        if not np.isfinite(latent).all() or not np.isfinite(pcm).all():
            raise ValueError("non-finite latent or PCM")
        if not np.array_equal(latent[: window.locked], self.reference(window)[: window.locked]):
            raise ValueError("locked prefix changed")
        offset = self.committed - window.start * SAMPLES_PER_FRAME - pcm_start
        if not 0 <= offset <= len(pcm):
            raise ValueError("decoded window does not cover next PCM sample")
        continuation = pcm[offset:].astype(np.float32, copy=True)
        # Fundido cruzado lineal entre la cola pendiente de la ventana anterior y el
        # comienzo de esta: 0 → 1 a lo largo de todo el solape pendiente.
        fade = min(len(self.pending), len(continuation))
        if fade:
            weight = np.linspace(0, 1, fade, dtype=np.float32)[:, None]
            continuation[:fade] = (1 - weight) * self.pending[:fade] + weight * continuation[:fade]
        count = min(len(continuation), max(0, window.stable_pcm_end - self.committed))
        begin = self.committed
        self.committed += count
        self.pending = continuation[count:]
        self.latent = np.concatenate((self.latent[: window.start], latent.astype(np.float32, copy=False)))
        self.first_packet_latent = np.empty((0, 128), np.float32)
        self.retake = False
        return begin, continuation[:count]

    def finish(self):
        """Libera la cola guardada cuando el EOS cae justo sobre una ventana ya renderizada."""
        begin, pcm = self.committed, self.pending
        self.committed += len(pcm)
        self.pending = np.empty((0, 2), np.float32)
        return begin, pcm

    def fork(self, frame: int, old_pcm: np.ndarray) -> "Timeline":
        """Rama de retake: conserva el audio anterior intacto y funde solo tras el corte."""
        available = self.first_packet_latent if len(self.first_packet_latent) else self.latent
        if frame < 0 or frame % 2 or frame > len(available):
            raise ValueError("retake must use an available even frame")
        sample = frame * SAMPLES_PER_FRAME
        if sample > self.committed:
            raise ValueError("retake must start within committed audio")
        branch = Timeline(self.redo, fixed_window=self.fixed_window)
        branch.latent = available[:frame].copy()
        branch.committed = sample
        branch.pending = old_pcm[sample: sample + CONTEXT * SAMPLES_PER_FRAME].copy()
        branch.retake = True
        return branch


# ══════════════════════════════════════════════════════════════════════════════
#  §5  SESSION: UNA VERSIÓN DE CANCIÓN EN DISCO  (acemusic/session.py)
# ══════════════════════════════════════════════════════════════════════════════
#
#  Una canción es una carpeta  <out>/<id>/  con:
#     state.npz     metadatos JSON (opciones, estado del LM, estado) + latente +
#                   cola pendiente. Se guarda al terminar o pausar.
#     audio.f32     PCM estéreo float32 little-endian, SOLO APENDIZADO. Su tamaño
#                   debe ser siempre  committed · 8 bytes.
#     events.jsonl  cada evento publicado (plan, abc, dit, decoder, audio…)
#     logs/         lm.log, audio.log: stderr de los workers
#
#  `state` es el cursor REANUDABLE del LM:
#     {"stage": "plan"|"abc"|"music",
#      "prefix": ids del prompt de esta etapa,       "ids": ids ya escritos en la etapa,
#      "music_tokens": códigos 0..32767 ya emitidos, "plan", "metadata", "condition",
#      "abc", "abc_prompt_ids", "abc_tokens", "music_limit", "music_id_range",
#      "lm_complete"}

class Session:
    """Persiste el cursor exacto de tokens, los eventos y el audio publicado."""

    def __init__(self, root: Path, options: dict, key: str | None = None):
        self.id = key or uuid4().hex
        self.directory = root / self.id
        self.directory.mkdir(parents=True, exist_ok=True)
        self.options = options
        self.timeline = Timeline(options["redo"], fixed_window=options.get("fixed_window", False))
        self.state = None
        self.events = []
        self.lock = RLock()
        self.status = "created"
        self.started = perf_counter()
        self.first_pcm = False
        # Cancelación: la petición vive en memoria (`cancelled`); `on_cancel` la reenvía
        # al LM por la tubería mientras corre su trabajo (lo fija el Pipeline).
        self.cancel = self.directory / "cancel"
        self.cancelled = Event()
        self.on_cancel = None
        self.pcm = self.directory / "audio.f32"
        self.pcm.touch(exist_ok=True)

    def request_cancel(self):
        with self.lock:
            if self.cancelled.is_set():
                return
            self.cancelled.set()
            if self.on_cancel is not None:
                self.on_cancel()

    def emit(self, event: str, **fields):
        """Publica un evento con número de secuencia contiguo y tiempo relativo a esta versión."""
        with self.lock:
            entry = dict(event=event, id=self.id, seq=len(self.events) + 1,
                         elapsed=perf_counter() - self.started, **fields)
            with (self.directory / "events.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            self.events.append(entry)
        if Debug.trace and event not in ("checkpoint", "lm_progress"):
            body = {k: v for k, v in fields.items() if k not in ("state",)}
            print(f"  [{entry['elapsed']:7.2f}s] {event:<17} {clip(body, 110)}", file=sys.stderr, flush=True)

    def save(self):
        """Escribe los datos de recuperación sin exponer un cursor a medio escribir
        (fichero temporal + rename atómico)."""
        with self.lock:
            tmp = self.directory / "state.tmp.npz"
            metadata = json.dumps(
                {"id": self.id, "options": self.options, "state": self.state, "status": self.status,
                 "committed": self.timeline.committed, "retake": self.timeline.retake},
                ensure_ascii=False)
            np.savez(tmp, metadata=metadata, latent=self.timeline.latent, pending=self.timeline.pending,
                     first_packet_latent=self.timeline.first_packet_latent)
            tmp.replace(self.directory / "state.npz")

    @classmethod
    def saved_metadata(cls, checkpoint_path: Path):
        with np.load(checkpoint_path, allow_pickle=False) as checkpoint:
            return json.loads(checkpoint["metadata"].item())

    @classmethod
    def restore(cls, root: Path, key: str):
        """Carga el último punto de pausa/finalización."""
        directory = root / key
        with np.load(directory / "state.npz", allow_pickle=False) as checkpoint:
            saved = json.loads(checkpoint["metadata"].item())
            version = cls(root, saved["options"], key)
            version.state = saved["state"]
            version.timeline.latent = checkpoint["latent"]
            version.timeline.pending = checkpoint["pending"]
            if saved["committed"] and not len(version.timeline.latent):
                prefix = checkpoint["first_packet_latent"]
                frames = saved["committed"] // SAMPLES_PER_FRAME
                if prefix.ndim != 2 or prefix.shape[1] != 128 or len(prefix) < frames:
                    raise ValueError("stored first-packet latent does not cover the published audio")
                version.timeline.first_packet_latent = prefix[:frames].copy()
        if version.pcm.stat().st_size != saved["committed"] * 8:
            raise ValueError("stored PCM length does not match the saved cursor")
        version.timeline.committed = saved["committed"]
        version.timeline.retake = saved.get("retake", False)
        version.status = "paused" if saved["status"] == "running" else saved["status"]
        version.events = [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()]
        if version.events:
            version.started = perf_counter() - version.events[-1]["elapsed"]
        version.first_pcm = version.timeline.committed > 0
        return version

    def append(self, start: int, values: np.ndarray, *, retained=False):
        """Añade muestras UNA vez y comprueba que no se sobrescribe el prefijo publicado."""
        if not len(values):
            return
        with self.lock, self.pcm.open("ab") as stream:
            if stream.tell() != start * 8:
                raise RuntimeError("PCM append would overwrite the committed prefix")
            stream.write(np.asarray(values, dtype="<f4").tobytes())
        self.emit("audio", start=start, end=start + len(values), sample_rate=SAMPLE_RATE, retained=retained)
        if not retained and not self.first_pcm:
            self.first_pcm = True
            self.emit("first_pcm", samples=len(values))

    def fork(self, root: Path, seed: int, seconds: float):
        """RETAKE: nueva versión que conserva la canción hasta `seconds` y reescribe el resto.

        Se corta en un fotograma PAR (los tokens van de dos en dos). La rama copia:
          · el audio ya publicado hasta el corte (como audio "retenido"),
          · los tokens de música y los ids del LM hasta ese fotograma,
          · el plan y la partitura.
        y descarta el estado `lm_complete`, de modo que el LM RETOMA la etapa de música
        desde el corte con otra semilla.
        """
        with self.lock:
            if not self.state or self.state["stage"] != "music":
                raise ValueError("audio Retake requires a music-token generation cursor")
            if not 0 <= seconds <= self.timeline.committed / SAMPLE_RATE:
                raise ValueError("cut is outside the committed audio")
            frame = int(seconds * FRAME_RATE) // 2 * 2
            branch = Session(root, validate_options({**self.options, "seed": seed}))
            pcm = np.fromfile(self.pcm, dtype="<f4").reshape(-1, 2)
            branch.timeline = self.timeline.fork(frame, pcm)
            branch.append(0, pcm[: branch.timeline.committed], retained=True)
            branch.state = deepcopy(self.state)
            raw = branch.state["music_tokens"][:frame]
            # Los ids del LM pueden llevar separadores que no son tokens de música:
            # se corta en el id que completa `frame` tokens de música.
            first, last = branch.state["music_id_range"]
            position = 0
            if frame:
                count = 0
                for position, token in enumerate(branch.state["ids"], 1):
                    count += first <= token <= last
                    if count == frame:
                        break
                if count != frame:
                    raise ValueError("cut is outside the retained music-token ID prefix")
            branch.state["ids"] = branch.state["ids"][:position]
            branch.state["music_tokens"] = raw
            branch.state.pop("lm_complete", None)
            branch.emit("plan", text=branch.state.get("plan", ""))
            branch.emit("metadata", metadata=branch.state.get("metadata", {}))
            if branch.state.get("abc"):
                branch.emit("abc", text=branch.state["abc"])
                branch.emit("stage_end", stage="abc", reason="retained")
            branch.emit("fork", source=self.id, cut_frame=frame, seconds=frame / FRAME_RATE,
                        seed=branch.options["seed"])
            branch.save()
            return branch


# ══════════════════════════════════════════════════════════════════════════════
#  §6  MASTERIZACIÓN Y ESCRITURA DE AUDIO  (acemusic/audio_output.py)
# ══════════════════════════════════════════════════════════════════════════════
#
#  El audio.f32 es el PCM "crudo" del decodificador. Al exportar se aplica UNA
#  ganancia constante (no es un compresor) para llevarlo a −16 LUFS integrados, y
#  un limitador suave por sobremuestreo ×4 para que no recorte.

RATE = 48000
BLOCK = RATE * 4
LUFS_HOP = RATE // 10
TARGET_LUFS = -16.0
# Filtro de ponderación K de la norma BS.1770 a 48 kHz: dos biquads
# (shelving de agudos + paso alto), en formato SOS [b0 b1 b2 a0 a1 a2].
K_WEIGHT = np.array([
    [1.53512485958697, -2.69169618940638, 1.19839281085285, 1, -1.69065929318241, 0.73248077421585],
    [1, -2, 1, 1, -1.99004745483398, 0.99007225036621],
])
# Remuestreo ×4 con sinc de ventana de Hann (ancho 32, rolloff 0.95).
_phase = np.arange(-135, 136) * (0.95 / 4)
FIR = (np.sinc(_phase) * np.cos(np.clip(_phase, -32, 32) * np.pi / 64) ** 2 * (0.95 / 4)).astype(np.float32)
CONTEXT_RS = 70  # lookahead combinado de los dos remuestreadores, en muestras originales
FORMATS = {
    "flac": dict(format="FLAC", subtype="PCM_24"),                # sin pérdida, 24 bits
    "mp3": dict(format="MP3", subtype="MPEG_LAYER_III", bitrate_mode="CONSTANT", compression_level=0.0),  # 320 kbps
    "wav": None,                                                  # 24 bits, módulo wave
}


def track_gain(audio) -> float:
    """Ganancia lineal para llevar la pista a −16 LUFS integrados (BS.1770-4).

    1) Filtro K por bloques de 4 s, con el estado del filtro encadenado.
    2) Energía por hop de 100 ms; bloques de 400 ms (4 hops) con solape del 75 %.
    3) Puerta absoluta a −70 LUFS y puerta relativa a −10 dB de la media.
    4) LUFS = −0.691 + 10·log10(media de energías) → gain = 10^((objetivo − LUFS)/20).
    """
    from scipy.signal import sosfilt

    if not len(audio):
        return 1.0
    energies = []
    state = np.zeros((2, 2, 2))
    for start in range(0, len(audio), BLOCK):
        samples = audio[start: start + BLOCK]
        if not np.isfinite(samples).all():
            raise ValueError("Non-finite decoder PCM")
        filtered, state = sosfilt(K_WEIGHT, samples, axis=0, zi=state)
        power = np.square(filtered).sum(axis=1)
        if len(audio) < 4 * LUFS_HOP:
            power = np.pad(power, (0, 4 * LUFS_HOP - len(power)))
        hops = len(power) // LUFS_HOP
        energies.extend(power[: hops * LUFS_HOP].reshape(hops, LUFS_HOP).mean(axis=1))
    blocks = np.convolve(energies, np.full(4, 0.25), mode="valid")
    audible = blocks[blocks > 10 ** ((-70 + 0.691) / 10)]
    if not audible.size:
        return 1.0
    gated = audible[audible >= audible.mean() * 0.1]
    loudness = -0.691 + 10 * np.log10(gated.mean())
    return float(10 ** ((TARGET_LUFS - loudness) / 20))


def soft_clip(audio):
    """Rodilla exponencial sobre señal sobremuestreada ×4 (detecta picos entre muestras)."""
    from scipy.signal import resample_poly

    if not len(audio):
        return audio
    up = resample_poly(audio, 4, 1, axis=0, window=FIR)
    threshold = 10 ** (-0.01 / 20)   # techo ≈ −0.01 dBFS
    knee = 10 ** (-2 / 20)           # la curva empieza a −2 dBFS
    room = threshold - knee
    mag = np.abs(up)
    above = mag > knee
    up[above] = np.sign(up[above]) * (threshold - room * np.exp(-(mag[above] - knee) / room))
    return resample_poly(up, 1, 4, axis=0, window=FIR).clip(-1, 1)


def processed_range(audio, start, end, gain):
    """Incluye las colas de ambos filtros para que bloques contiguos sean una onda continua."""
    left = max(0, start - CONTEXT_RS)
    samples = audio[left: min(len(audio), end + CONTEXT_RS)] * np.float32(gain)
    return soft_clip(samples)[start - left: end - left]


def write_wav(audio, destination):
    gain = track_gain(audio)
    destination = Path(destination)
    tmp = destination.with_suffix(destination.suffix + ".part")
    with wave.open(str(tmp), "wb") as output:
        output.setparams((2, 3, RATE, 0, "NONE", "not compressed"))
        for start in range(0, len(audio), BLOCK):
            chunk = processed_range(audio, start, min(start + BLOCK, len(audio)), gain)
            ints = np.rint(chunk * 8388608).clip(-8388608, 8388607).astype("<i4")
            output.writeframesraw(ints.view(np.uint8).reshape(-1, 4)[:, :3].tobytes())
    tmp.replace(destination)
    return gain


def write_audio(audio, destination, kind):
    """Escribe el máster de escucha (48 kHz estéreo) y devuelve la ganancia aplicada."""
    settings = FORMATS[kind]
    if settings is None:
        return write_wav(audio, destination)
    if soundfile is None:
        raise RuntimeError(f"Para escribir {kind} hace falta `pip install soundfile`; usa .wav")
    gain = track_gain(audio)
    with soundfile.SoundFile(str(destination), "w", samplerate=RATE, channels=2, **settings) as output:
        for start in range(0, len(audio), BLOCK):
            output.write(processed_range(audio, start, min(start + BLOCK, len(audio)), gain))
    return gain


def committed_pcm(path: Path):
    """Instantánea de longitud fija del fichero apendizado (memmap float32 [n, 2])."""
    count = path.stat().st_size // 8
    if not count:
        return np.empty((0, 2), dtype="<f4")
    return np.memmap(path, dtype="<f4", mode="r", shape=(count, 2))


# ══════════════════════════════════════════════════════════════════════════════
#  §7  WORKERS: PROCESOS RESIDENTES CON JSON-LINES  (acemusic/process.py)
# ══════════════════════════════════════════════════════════════════════════════
#
#  Los modelos NO corren en el proceso coordinador. Hay dos procesos hijos que
#  cargan sus pesos una vez y atienden peticiones:
#
#     worker "lm"     stdin ← {options, state, cancel, job_id}   (un trabajo)
#                     stdin ← {"control": "cancel"|"pause"|"resume", job_id}
#                     stdout → {"event": "checkpoint"|"delta"|"stage_end"|…}*
#                              y por fin {"event": "result", …} o {"event": "error"}
#
#     worker "audio"  stdin ← petición (prepare_condition | denoise | decode)
#                     stdout → {"result": {...}}  o  {"error": "..."}
#
#  Una línea = un mensaje JSON UTF-8. stdout SOLO lleva protocolo (las bibliotecas
#  que imprimen se desvían a stderr). Los tensores y el audio no viajan por la
#  tubería: se intercambian por ficheros .npy cuyas rutas van en el mensaje.

UTF8_ENVIRONMENT = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def utf8_streams(*streams):
    for stream in streams or (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="backslashreplace")
            except (ValueError, OSError):
                pass


class Worker:
    """Un proceso modelo del que se lee exactamente un mensaje JSON por línea."""

    def __init__(self, command, logfile: Path, *, quiet=False, name="model", env=None):
        self.quiet, self.name = quiet, name
        log(f"lanzando el worker {name}: {' '.join(map(str, command))}")
        self.log = logfile.open("ab")
        self.process = subprocess.Popen(
            [str(c) for c in command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.log if quiet else subprocess.PIPE, text=True, encoding="utf-8", bufsize=1,
            env={**os.environ, **UTF8_ENVIRONMENT, **(env or {})})
        self.ready = None
        self.tee = None
        if not quiet:
            self.tee = Thread(target=self._copy_stderr, daemon=True)
            self.tee.start()
        self.writing = Lock()  # los mensajes de control llegan desde otros hilos

    def _record(self, text: str):
        self.log.write(text.encode("utf-8"))
        self.log.flush()
        if not self.quiet:
            try:
                sys.stderr.write(text)
                sys.stderr.flush()
            except (ValueError, OSError):
                pass

    def _copy_stderr(self):
        try:
            for line in self.process.stderr:
                self._record(line)
        except (ValueError, OSError):
            pass

    def read(self):
        """Siguiente mensaje de protocolo. Ignora el ruido de bibliotecas (líneas no JSON)
        y los eventos informativos de carga de modelos."""
        while line := self.process.stdout.readline():
            if Debug.wire:
                print(f"  ◀ {self.name:<5} {clip(line.rstrip(), 160)}", file=sys.stderr, flush=True)
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                self._record(line)
                continue
            if isinstance(obj, dict) and obj.get("event") in ("model_load", "model_warmup"):
                if obj.get("event") == "model_load":
                    log(f"{self.name}: {obj.get('name')} {obj.get('status')} "
                        f"{obj.get('seconds', '')}")
                continue
            if isinstance(obj, dict) and any(k in obj for k in ("event", "result", "error", "ready")):
                return obj
        code = self.process.poll()
        raise RuntimeError(f"model worker {self.name} exited: {code} (see {self.log.name})")

    def wait_ready(self):
        if self.ready is None:
            reply = self.read()
            while reply.get("event") != "ready" and "ready" not in reply:
                if "error" in reply or reply.get("event") == "error":
                    raise RuntimeError(f"worker startup failed: {reply}")
                reply = self.read()
            self.ready = reply
            log(f"worker {self.name} listo: { {k: v for k, v in reply.items() if k != 'event'} }")

    def send(self, request: dict):
        self.wait_ready()
        line = json.dumps(request, ensure_ascii=False)
        if Debug.wire:
            print(f"  ▶ {self.name:<5} {clip(line, 160)}", file=sys.stderr, flush=True)
        with self.writing:
            print(line, file=self.process.stdin, flush=True)

    def call(self, request: dict):
        self.send(request)
        return self.receive()

    def receive(self):
        response = self.read()
        if "error" in response:
            raise RuntimeError(response["error"])
        return response["result"]

    def stream(self):
        """Drena los eventos del LM en un hilo hacia una cola, mientras el hilo principal
        renderiza audio. Termina tras un evento `result` o `error`."""
        packets = queue.Queue(maxsize=8192)

        def read_until_done():
            try:
                while True:
                    reply = self.read()
                    packets.put(reply)
                    if reply.get("event") in ("error", "result"):
                        return
            except Exception as error:
                packets.put(error)

        reader = Thread(target=read_until_done, daemon=True)
        reader.start()
        return packets, reader

    def detach(self):
        if self.tee is not None:
            self.tee.join(timeout=5)
        if self.process.stderr is not None:
            self.process.stderr.close()
        self.process.stdout.close()
        self.log.close()

    def close(self):
        try:
            self.process.stdin.close()   # EOF en stdin = "apágate"
        except BrokenPipeError:
            pass
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.detach()


# ══════════════════════════════════════════════════════════════════════════════
#  §8  EL LM POR ETAPAS  (acemusic/lm/stages.py)
# ══════════════════════════════════════════════════════════════════════════════
#
#  `LMStages` es el lado "servidor" del worker del LM. Cada backend real (MLX,
#  vLLM, Transformers, C++…) es una subclase que carga el modelo y sabe MUESTREAR UNA
#  ETAPA (`sample`). Todo lo demás —qué etapa toca, qué prompt lleva cada una, cómo se
#  valida el plan, cuándo se reintenta, cómo se reanuda— está aquí y es común.

class Paused(Exception):
    """El coordinador pidió cancelar el trabajo activo."""


class Cancel:
    """Petición de cancelación de UN trabajo. Los backends llaman a `exists()` por token."""

    def __init__(self, path: Path):
        self.path = path
        self.event = Event()

    def exists(self):
        return self.event.is_set()

    def set(self):
        self.event.set()


class Controls:
    """Mensajes pause/resume/cancel del coordinador, aplicados según llegan.

    `serve_lm` los lee de stdin en un hilo propio MIENTRAS corre un trabajo. Un cancel
    nombra el trabajo por `job_id`; si llega antes de que empiece, espera a su trabajo.
    """

    def __init__(self):
        self.hold = Event()
        self.lock = Lock()
        self.cancels = {}
        self.early = set()

    def register(self, job: dict):
        key = job.get("job_id") or job["cancel"]
        cancel = Cancel(Path(job["cancel"]))
        with self.lock:
            if key in self.early:
                self.early.discard(key)
                cancel.set()
            self.cancels[key] = cancel
        return key, cancel

    def release(self, key):
        with self.lock:
            self.cancels.pop(key, None)

    def apply(self, message: dict):
        kind = message["control"]
        if kind == "pause":
            self.hold.set()
        elif kind == "resume":
            self.hold.clear()
        elif kind == "cancel":
            with self.lock:
                cancel = self.cancels.get(message["job_id"])
                if cancel is None:
                    self.early.add(message["job_id"])
                else:
                    cancel.set()
        else:
            raise ValueError(f"Unknown control message: {kind}")


class LMStages:
    """Protocolo de etapas de una generación.

    Una subclase (runtime) carga el modelo en `__init__`, fija `tokenizer`, el rango de
    ids de música `first`/`last`, `think_id` y `weight_precision`, e implementa `sample`.
    """

    sampling = SAMPLING_DEFAULTS
    max_batch = 1

    @property
    def controls(self):
        if "_controls" not in self.__dict__:
            self._controls = Controls()
        return self._controls

    def encode(self, text: str):
        return self.tokenizer.encode(text, add_special_tokens=False)

    def decode(self, ids):
        return self.tokenizer.decode(ids, skip_special_tokens=False)

    def sample(self, state: dict, *, seed: int, limit: int, cancel: Cancel, emit):
        """Muestrea la etapa actual a partir de state["prefix"] + state["ids"].

        El runtime AÑADE lo que genera a state["ids"] (y los códigos de música a
        state["music_tokens"]), avisa de cada adición con emit("delta", …), lanza
        `Paused` en cuanto `cancel.exists()`, y devuelve (motivo_de_fin, parada)."""
        raise NotImplementedError

    def close(self):
        pass

    def run(self, job: dict, emit):
        key, cancel = self.controls.register(job)
        try:
            return self.run_stages(job, cancel, emit)
        finally:
            self.controls.release(key)

    def run_stages(self, job: dict, cancel: Cancel, emit):
        """Conduce plan → (ABC) → música conservando puntos de control exactos."""
        o = job["options"]
        self.sampling = o.get("sampling") or SAMPLING_DEFAULTS
        seed = o["seed"]
        user = prepare_user_prompt(o["caption"], o["lyrics"])
        # El "# Reference none / use_abc" avisa al modelo de si debe escribir partitura.
        chat = build_chat_prompt(user + f"\n\n# Reference\nnone\nuse_abc: {str(o['abc']).lower()}")
        # Estado inicial: etapa "plan", el prompt como prefijo, nada escrito aún.
        state = job.get("state") or {"stage": "plan", "prefix": self.encode(chat), "ids": [], "music_tokens": []}
        # Se recalcula al reanudar: sesiones antiguas guardaron la estimación del planificador.
        maximum = o.get("max_duration") or MAX_DURATION_SECONDS
        state["music_limit"] = code_generation_budget(o.get("duration") or maximum)
        state["music_id_range"] = [self.first, self.last]
        emit("checkpoint", state=state)

        # Valores que la petición FIJA (bpm, tonalidad, compás, duración; un cover los saca
        # de su partitura). Se escriben dentro del plan, en el orden de campos del plan,
        # para que todo lo que el modelo escribe DESPUÉS siga el valor fijado.
        given = {}
        for key in ("bpm", "keyscale", "timesignature"):
            if o.get(key) is not None:
                value = o[key]
                given[key] = str(int(value) if isinstance(value, float) and value.is_integer() else value)
        if o.get("duration"):
            given["duration"] = format(min(o["duration"], maximum), ".15g")

        preview, preview_lines = {}, 0
        generated_tokens = 0
        last_reported = 0.0
        started = perf_counter()
        sampling_active = False

        def stage_event(event, **fields):
            """Filtro entre el runtime y el coordinador: cuenta tokens, calcula una vista
            previa de metadatos del plan y emite `lm_progress` cada 0.5 s."""
            nonlocal preview, preview_lines, generated_tokens, last_reported
            if event == "delta":
                generated_tokens += len(fields.get("ids", ()))
            if event == "delta" and fields.get("stage") == "plan":
                text = fields.pop("text", "")           # el texto del plan no se retransmite
                lines = text.count("\n")
                if lines != preview_lines:
                    preview_lines = lines
                    metadata = completed_metadata(text, parse_cot_metadata)
                    if metadata != preview:
                        preview = metadata
                        fields["metadata"] = metadata
            emit(event, **fields)
            if event == "delta":
                seconds = perf_counter() - started
                if seconds - last_reported >= 0.5:
                    emit("lm_progress", stage=fields["stage"], tokens=generated_tokens, seconds=seconds)
                    last_reported = seconds

        try:
            while True:
                if cancel.exists():
                    raise Paused
                stage = state["stage"]
                if stage == "plan" and not state["ids"] and "bpm" in given:
                    # El tempo es el PRIMER campo del plan: se escribe antes de que el modelo empiece.
                    state["ids"] = self.encode(f"<think>\nbpm: {given['bpm']}\n")
                    emit("checkpoint", state=state)
                started = perf_counter()
                generated_tokens = 0
                last_reported = 0.0
                sampling_active = True
                emit("lm_progress", stage=stage, tokens=0, seconds=0.0)
                limit = {"plan": 1024, "abc": 8192, "music": state.get("music_limit", 0)}[stage]
                reason, stop = self.sample(
                    state,
                    # El plan usa una semilla distinta en cada reintento; la música seed+1.
                    seed=(cot_retry_seed(seed, state.get("attempt", 0)) if stage == "plan"
                          else seed + int(stage == "music")),
                    limit=limit, cancel=cancel, emit=stage_event)
                ended = perf_counter()
                emit("stage_end", stage=stage, reason=reason, seconds=ended - started, tokens=generated_tokens)
                sampling_active = False

                # ── Fin de la etapa PLAN ───────────────────────────────────────────────
                if stage == "plan":
                    if stop == self.think_id and (not state["ids"] or state["ids"][-1] != self.think_id):
                        state["ids"].append(self.think_id)
                    try:
                        plan, complete = extract_cot(self.decode(state["ids"]))
                        if not complete:
                            raise ValueError("The language model did not close the plan")
                        forced = given_plan_prefix(plan, given)
                        if forced is not None:
                            # El modelo continúa desde el campo dado, escrito tal como se pidió.
                            state["ids"] = self.encode(forced)
                            emit("checkpoint", state=state)
                            continue
                        meta = parse_cot_metadata(plan)
                        if "duration" in given:
                            # Duración pedida: se respeta tal cual (sin el suelo de 30 s).
                            duration = inferred_duration_seconds(meta, units_per_second=1)
                        else:
                            _, duration = automatic_code_generation_budget(meta, units_per_second=1)
                    except (ValueError, TypeError):
                        # Plan inválido (YAML roto, sin cerrar, sin duración…): hasta 5 intentos.
                        attempt = state.get("attempt", 0) + 1
                        if attempt >= 5:
                            raise
                        state.update(ids=[], attempt=attempt)
                        preview_lines = 0
                        if preview:
                            preview = {}
                            emit("metadata_preview", metadata={})
                        emit("checkpoint", state=state)
                        emit("retry", stage="plan", attempt=attempt)
                        continue
                    duration = min(duration, maximum)
                    if duration != inferred_duration_seconds(meta, units_per_second=1):
                        plan = replace_cot_duration(plan, duration, units_per_second=1)
                        meta = parse_cot_metadata(plan)
                    # `condition` = lo que el DiT recibirá como texto (ver §1, format_condition).
                    condition = {
                        "caption": meta.get("caption") or o["caption"],
                        "lyrics": o["lyrics"],
                        "duration_seconds": duration,
                        "bpm": meta.get("bpm"),
                        "timesignature": meta.get("timesignature"),
                        "keyscale": meta.get("keyscale"),
                        "vocal_language": meta.get("language"),
                        "caption_source": "cot" if meta.get("caption") else "user_input",
                    }
                    state.update(plan=plan, metadata=meta, condition=condition)
                    emit("metadata", metadata=meta, condition=condition)
                    if not (o["abc"] or o["music"]):
                        break
                    if o.get("score"):
                        # COVER: la partitura dada ocupa el lugar de la que escribiría el modelo,
                        # con la disposición del entrenamiento "\n<abc>\n" + partitura + "\n</abc>".
                        score = o["score"] + "\n</abc>"
                        state["abc_prompt_ids"] = self.encode(chat + plan + "\n<abc>\n")
                        state["abc_tokens"] = self.encode(score)
                        state["abc"] = o["score"] + "\n"
                        emit("abc_prefix", text=o["score"])
                        emit("stage_end", stage="abc", reason="given", seconds=0.0)
                        if not o["music"]:
                            break
                        state.update(stage="music", prefix=self.encode(chat + plan + "\n<abc>\n" + score + "\n\n"),
                                     ids=[])
                        emit("checkpoint", state=state)
                        continue
                    next_stage = "abc" if o["abc"] else "music"
                    suffix = "\n<abc>\n" if o["abc"] else "\n\n"
                    state.update(stage=next_stage, prefix=self.encode(chat + plan + suffix), ids=[])

                # ── Fin de la etapa ABC ────────────────────────────────────────────────
                elif stage == "abc":
                    score = self.decode(state["ids"])
                    if stop == "</abc>" and "</abc>" in score and not score.endswith("</abc>"):
                        score = score[: score.index("</abc>") + len("</abc>")]
                        state["ids"] = self.encode(score)
                    if stop != "</abc>" or not score.endswith("</abc>"):
                        # Partitura sin cerrar: se queda con los compases completos.
                        complete = completed_abc_prefix(score)
                        emit("warning", message="The score was not closed; complete bars were kept"
                             if complete else "The score has no complete bar")
                        if not complete:
                            if not o["music"]:
                                raise ValueError("The score has no playable bar")
                            # Sin compás válido: se sigue SIN partitura (use_abc: false).
                            without_abc = build_chat_prompt(user + "\n\n# Reference\nnone\nuse_abc: false")
                            state.update(stage="music", prefix=self.encode(without_abc + state["plan"] + "\n\n"),
                                         ids=[])
                            emit("checkpoint", state=state)
                            continue
                        score = complete + "\n</abc>"
                        state["ids"] = self.encode(score)
                        emit("abc_final", text=complete)
                    state["abc"] = score.removesuffix("</abc>")
                    state["abc_prompt_ids"] = state["prefix"]
                    state["abc_tokens"] = state["ids"]
                    if not o["music"]:
                        break
                    # La etapa de música ve: prompt + plan + partitura entera.
                    state.update(stage="music", prefix=self.encode(chat + state["plan"] + "\n<abc>\n" + score + "\n\n"),
                                 ids=[])

                # ── Fin de la etapa MÚSICA ─────────────────────────────────────────────
                else:
                    if not state["music_tokens"]:
                        raise ValueError("The language model emitted no music tokens")
                    break
                emit("checkpoint", state=state)
        except Paused:
            if sampling_active:
                emit("lm_progress", stage=stage, tokens=generated_tokens, seconds=perf_counter() - started)
            emit("checkpoint", state=state)
            return {"status": "paused"}
        state["lm_complete"] = True
        emit("checkpoint", state=state)
        return {"status": "complete", "music_frames": len(state["music_tokens"])}


def serve_lm(load, *, backend: str):
    """Bucle del worker del LM: un trabajo por línea de stdin, sus eventos por stdout."""
    utf8_streams()
    output = sys.stdout
    sys.stdout = sys.stderr   # lo que impriman las bibliotecas NO ensucia el protocolo

    def emit(event, **values):
        print(json.dumps({"event": event, **values}, ensure_ascii=False), file=output, flush=True)

    emit("model_load", name="Language model (simulated)", status="loading", path="-")
    t0 = perf_counter()
    model = load()
    emit("model_load", name="Language model (simulated)", status="loaded", seconds=round(perf_counter() - t0, 3))
    emit("ready", worker="lm", backend=backend, weight_precision=model.weight_precision,
         loop_depth=2, max_batch=model.max_batch)

    jobs = queue.Queue()

    def read_input():
        # Hilo lector: aplica los controles al instante y encola los trabajos.
        try:
            for line in sys.stdin:
                if not line.strip():
                    continue
                request = json.loads(line)
                if "control" in request:
                    model.controls.apply(request)
                else:
                    jobs.put(request)
        finally:
            jobs.put(None)

    Thread(target=read_input, daemon=True).start()
    try:
        while (request := jobs.get()) is not None:
            try:
                result = model.run(request, emit)
                emit("result", **result)
            except Exception as error:
                traceback.print_exc()
                emit("error", message=str(error))
    finally:
        model.close()


# ══════════════════════════════════════════════════════════════════════════════
#  §9  MODELOS SIMULADOS (sustituyen a acemusic/backend/*)
# ══════════════════════════════════════════════════════════════════════════════
#
#  Lo que NO es de juguete en esta sección: el muestreador (máscara, penalización,
#  temperatura, top-k, top-p), el solver del DiT, el ruido y el montaje por ventanas.
#  Lo que SÍ es de juguete: la "inteligencia" que produce los logits, la velocidad
#  del DiT y la síntesis de audio. Están hechos para que la cadena entera tenga
#  sentido de oído: caption → plan → partitura ABC → tokens → latente → sonido.

def sim_sleep(seconds: float):
    """Simula tiempo de cómputo de GPU. ACE_SIM_DELAY=0 lo desactiva; 2 lo duplica."""
    factor = float(os.environ.get("ACE_SIM_DELAY", "1"))
    if factor > 0:
        time.sleep(seconds * factor)


# ---- Vocabulario de juguete ---------------------------------------------------
#
#  Real: tokenizador BPE de Qwen (~248 k ids de texto) + 32 768 ids contiguos
#  "<|00000|>".."<|32767|>" para la música (`validate_music_tokenizer` comprueba que
#  son contiguos). Aquí: 256 bytes + 4 especiales + los 32 768 tokens de música.

ENDOFTEXT, THINK_END, IM_END, IM_START = 256, 257, 258, 259
MUSIC_FIRST = 512
MUSIC_LAST = MUSIC_FIRST + MUSIC_TOKEN_VOCAB - 1
VOCAB_SIZE = MUSIC_LAST + 1
_SPECIALS = {"<|endoftext|>": ENDOFTEXT, "</think>": THINK_END, "<|im_end|>": IM_END, "<|im_start|>": IM_START}
_SPECIAL_SPLIT = re.compile("(" + "|".join(re.escape(s) for s in _SPECIALS) + ")")
_SPECIAL_TEXT = {v: k for k, v in _SPECIALS.items()}


class ToyTokenizer:
    def encode(self, text: str, add_special_tokens: bool = False):
        ids = []
        for part in _SPECIAL_SPLIT.split(text):
            if part in _SPECIALS:
                ids.append(_SPECIALS[part])
            else:
                ids.extend(part.encode("utf-8"))
        return ids

    def decode(self, ids, skip_special_tokens: bool = False):
        out, buffer = [], bytearray()
        for token in ids:
            if token < 256:
                buffer.append(token)
                continue
            out.append(buffer.decode("utf-8", errors="ignore"))
            buffer.clear()
            if token in _SPECIAL_TEXT:
                out.append(_SPECIAL_TEXT[token])
            elif MUSIC_FIRST <= token <= MUSIC_LAST:
                out.append(f"<|{token - MUSIC_FIRST:05d}|>")
        out.append(buffer.decode("utf-8", errors="ignore"))
        return "".join(out)


# ---- MUESTREADOR REAL (port de backend/pytorch/lm_transformers.py, en numpy) -------
#
#  Para cada token nuevo, a partir de los logits que devuelve la red:
#    1. máscara de la etapa  (ids prohibidos → −∞)
#    2. penalización por repetición en una ventana de los últimos tokens DE LA ETAPA
#    3. temperatura
#    4. softmax
#    5. top-k exacto, renormalizar, top-p (ties: gana el id más bajo)
#    6. un sorteo con el generador sembrado

def penalize(logits, history, penalty, window):
    """Un logit se MULTIPLICA por `penalty` (si es negativo) o se DIVIDE (si es positivo)
    una vez por cada aparición del token entre los últimos `window` tokens generados.
    Así un token repetido k veces en la ventana queda dividido por penalty^k."""
    if not window or penalty == 1 or not history:
        return logits
    counts = {}
    for token in history[-window:]:
        counts[token] = counts.get(token, 0) + 1
    rows = np.fromiter(counts.keys(), dtype=np.int64, count=len(counts))
    factor = np.array([float(penalty) ** c for c in counts.values()])
    values = logits[rows]
    logits[rows] = np.where(values < 0, values * factor, values / factor)
    return logits


def truncate(probs, top_p=1.0, top_k=0):
    """Top-k exacto, renormaliza, y top-p sobre el orden descendente.

    Regla del decodificador de referencia: entre empatados en el corte entran los de
    id más bajo (una ordenación estable descendente la da gratis: lexsort por id)."""
    size = probs.size
    top_p = 1.0 if top_p is None else float(top_p)
    top_k = int(top_k or 0)
    limit = min(top_k, size) if 0 < top_k else size
    if limit == size and top_p >= 1.0:
        return probs
    if limit < size:
        kth = np.partition(probs, size - limit)[size - limit]
        candidates = np.nonzero((probs >= kth) & (probs > 0))[0]
    else:
        candidates = np.nonzero(probs > 0)[0]
    order = candidates[np.lexsort((candidates, -probs[candidates]))][:limit]
    values = probs[order]
    keep = np.ones(len(order), dtype=bool)
    if top_p < 1.0:
        # Se mantiene el token que CRUZA el umbral, y siempre el primero.
        before = np.cumsum(values) - values
        keep = (before < top_p * probs.sum()) | (np.arange(len(order)) == 0)
    kept = np.zeros_like(probs)
    kept[order[keep]] = values[keep] / values[keep].sum()
    return kept


# ---- Música y partituras de juguete ---------------------------------------------------
PITCH_CLASS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
SCALES = {"major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10]}
_ABC_NAMES = ["C", "^C", "D", "^D", "E", "F", "^F", "G", "^G", "A", "^A", "B"]


def _hash(*parts) -> int:
    return zlib.crc32("|".join(map(str, parts)).encode("utf-8"))


def parse_key(keyscale: str):
    """"E♭ major" → (3, "major")  (clase de altura de la tónica, modo)."""
    m = re.match(r"\s*([A-G])\s*([#♯b♭]?)\s*(major|minor|maj|min|m)?", str(keyscale or "C major"))
    if not m:
        return 0, "major"
    pc = PITCH_CLASS[m[1]] + {"#": 1, "♯": 1, "b": -1, "♭": -1}.get(m[2], 0)
    return pc % 12, "minor" if (m[3] or "").startswith("m") and m[3] != "major" and m[3] != "maj" else "major"


def abc_key_name(keyscale: str) -> str:
    """"B♭ major" → "Bb";  "D minor" → "Dm"  (campo K: de ABC)."""
    m = re.match(r"\s*([A-G])\s*([#♯b♭]?)\s*(major|minor|maj|min|m)?", str(keyscale or "C major"))
    if not m:
        return "C"
    acc = {"#": "#", "♯": "#", "b": "b", "♭": "b"}.get(m[2], "")
    minor = (m[3] or "").startswith("min") or m[3] == "m"
    return f"{m[1]}{acc}{'m' if minor else ''}"


def generate_melody(meta: dict, seed_hash: int):
    """Melodía de juguete: paseo aleatorio por la escala. Lista de (altura MIDI|None, corcheas).
    Las notas no cruzan barras de compás (6 corcheas en 3/4; 8 en 4/4)."""
    rng = np.random.default_rng(seed_hash)
    bpm = float(meta.get("bpm") or 100)
    duration = float(meta.get("duration") or 45)
    bar = 6 if str(meta.get("timesignature")) == "3" else 8
    total = int(math.ceil(duration * bpm / 60 * 2 / bar)) * bar      # corcheas, compases enteros
    tonic_pc, mode = parse_key(meta.get("keyscale"))
    tonic = 60 + tonic_pc - (12 if tonic_pc > 6 else 0)
    scale = SCALES[mode]
    index, notes, filled, in_bar = 7, [], 0, 0
    while filled < total:
        dur = min(int(rng.choice([1, 2, 2, 2, 4, 4])), bar - in_bar)
        if rng.random() < 0.12:
            pitch = None
        else:
            index = int(np.clip(index + int(rng.choice([-2, -1, -1, 0, 1, 1, 2])), 0, 13))
            pitch = tonic + 12 * (index // 7) + scale[index % 7]
        notes.append((pitch, dur))
        filled += dur
        in_bar = (in_bar + dur) % bar
    return notes


def _midi_to_abc(m: int) -> str:
    name = _ABC_NAMES[m % 12]
    acc, letter = ("^", name[1]) if name[0] == "^" else ("", name[0])
    if m >= 72:
        return acc + letter.lower() + "'" * ((m - 72) // 12)
    if m >= 60:
        return acc + letter
    return acc + letter + "," * ((59 - m) // 12 + 1)


def notes_to_abc(notes, meta: dict, title: str) -> str:
    """Notas → texto ABC (X: T: M: L: Q: K: y compases separados por '|')."""
    ts = int(meta.get("timesignature") or 4)
    bar = 6 if ts == 3 else 8
    out = [f"X:1", f"T:{title[:40]}", f"M:{ts}/4", "L:1/8", f"Q:1/4={int(float(meta.get('bpm') or 100))}",
           f"K:{abc_key_name(meta.get('keyscale'))}"]
    line, in_bar, bars = [], 0, 0
    for pitch, dur in notes:
        line.append(("z" if pitch is None else _midi_to_abc(pitch)) + (str(dur) if dur != 1 else ""))
        in_bar += dur
        if in_bar >= bar:
            line.append("|")
            in_bar, bars = 0, bars + 1
            if bars % 4 == 0:
                out.append(" ".join(line))
                line = []
    if line:
        out.append(" ".join(line))
    out[-1] = out[-1].rstrip("|").rstrip() + " |]"
    return "\n".join(out)


def abc_to_notes(abc: str, default_bpm: float):
    """Mini-intérprete de ABC: notas, silencios, alteraciones explícitas (^ _ =), octavas
    (, ') y duraciones (3, /2, 3/2). Ignora la armadura, los acordes y las decoraciones."""
    unit = 1.0            # corcheas por unidad de L:
    bpm = default_bpm
    body = []
    in_body = False
    for line in abc.splitlines():
        line = line.split("%")[0].strip()
        if not line:
            continue
        m = re.match(r"^([A-Za-z]):\s*(.*)$", line)
        if m and not in_body:
            key, value = m[1], m[2]
            if key == "L":
                a, b = re.match(r"(\d+)/(\d+)", value).groups()
                unit = 8 * int(a) / int(b)
            elif key == "Q":
                q = re.match(r"(\d+)/(\d+)\s*=\s*(\d+(?:\.\d+)?)", value)
                if q:
                    bpm = float(q[3]) * 4 * int(q[1]) / int(q[2])
            elif key == "K":
                in_body = True
            continue
        if m:
            continue
        body.append(re.sub(r'"[^"]*"|![^!]*!|\{[^}]*\}', "", line))
    notes = []
    for acc, letter, octave, d1, slashes, d2 in re.findall(
            r"(\^{1,2}|_{1,2}|=)?([A-Ga-gz])([,']*)(\d*)(/*)(\d*)", " ".join(body)):
        num = int(d1) if d1 else 1
        den = (int(d2) if d2 else 2 ** len(slashes)) if slashes else 1
        eighths = unit * num / den
        if letter == "z":
            notes.append((None, eighths))
            continue
        pitch = PITCH_CLASS[letter.upper()] + 12 * (5 if letter.isupper() else 6)
        pitch += (acc.count("^") - acc.count("_")) if acc != "=" else 0
        pitch += 12 * octave.count("'") - 12 * octave.count(",")
        notes.append((pitch, eighths))
    return notes, bpm


def melody_to_frame_arrays(notes, bpm: float, frames: int):
    """Expande notas a (altura, posición-en-nota, longitud-de-nota) por fotograma.
    Si la melodía es más corta que la canción, se repite."""
    fpe = FRAME_RATE * 60 / bpm / 2          # fotogramas por corchea
    edges, acc = [0], 0.0
    for _, dur in notes:
        acc += dur
        edges.append(int(round(acc * fpe)))
    pitch = np.full(frames, -1, np.int64)
    pos = np.zeros(frames, np.int64)
    length = np.ones(frames, np.int64)
    cycle = max(edges[-1], 1)
    for i in range(frames):
        j = i % cycle
        n = int(np.searchsorted(edges, j, side="right")) - 1
        n = min(n, len(notes) - 1)
        p = notes[n][0]
        pitch[i] = -1 if p is None else p
        pos[i] = j - edges[n]
        length[i] = max(edges[n + 1] - edges[n], 1)
    return pitch, pos, length


# Código de música de juguete (32 768 valores = 4 · 128 · 8 · 8):
#   token = instrumento·8192 + altura·64 + envolvente·8 + textura
def make_token(instrument, pitch, env, texture):
    return int(instrument * 8192 + pitch * 64 + env * 8 + texture)


def instrument_for(caption: str) -> int:
    text = caption.lower()
    for word, inst in (("piano", 0), ("guitar", 1), ("synth", 2), ("bell", 3)):
        if word in text:
            return inst
    return _hash(caption) % 4


# ---- LM de juguete -------------------------------------------------------------------

def _read_prompt(text: str) -> dict:
    """El modelo solo ve TOKENS: la caption, la letra, el plan y la partitura se leen
    del prefijo, igual que haría la red."""
    out = {}
    m = re.search(r"# Caption\n(.*?)\n\n# Lyric\n", text, re.S)
    out["caption"] = m.group(1) if m else "music"
    m = re.search(r"# Lyric\n(.*?)\n+# Reference", text, re.S)
    out["lyrics"] = m.group(1) if m else ""
    out["use_abc"] = "use_abc: true" in text
    m = re.search(r"<think>.*?</think>", text, re.S)
    out["plan"] = m.group(0) if m else ""
    m = re.search(r"<abc>\n(.*?)</abc>", text, re.S)
    out["abc"] = m.group(1) if m else ""
    return out


class SimLM(LMStages):
    """LM de juguete. Para cada token calcula unos logits con un "profesor" (el texto o
    los tokens que debería escribir) más ruido y los pasa por el muestreador real."""

    weight_precision = "sim"
    max_batch = 1
    context = 65536

    def __init__(self):
        self.tokenizer = ToyTokenizer()
        self.first, self.last = MUSIC_FIRST, MUSIC_LAST
        self.think_id = THINK_END
        self.text_limit = ENDOFTEXT
        self.stops = frozenset({ENDOFTEXT, IM_END})
        self.cot_stops = self.stops | {THINK_END}
        self.masks = {}

    def mask(self, stage):
        """Ids PROHIBIDOS en cada etapa (True = prohibido). Es lo que impide que el
        modelo se escape de texto a música o al revés:
          plan : cualquier cosa menos tokens de música (termina con </think>)
          abc  : solo texto, ids por debajo de <|endoftext|>
          music: solo tokens de música y los de parada (EOS)"""
        if stage not in self.masks:
            allowed = np.ones(VOCAB_SIZE, dtype=bool)
            if stage == "plan":
                allowed[self.first: self.last + 1] = False
            elif stage == "abc":
                allowed[self.text_limit:] = False
            else:
                allowed[:] = False
                allowed[self.first: self.last + 1] = True
                for token in self.stops:
                    allowed[token] = True
            self.masks[stage] = ~allowed
        return self.masks[stage]

    def pick(self, logits, stage, recipe, history, rng):
        logits = np.where(self.mask(stage), -np.inf, logits)
        logits = penalize(logits, history, recipe["penalty"], recipe["window"])
        logits = logits / max(float(recipe["temperature"]), 1e-5)
        probs = np.exp(logits - logits.max())
        probs /= probs.sum()
        probs = truncate(probs, top_p=recipe["top_p"], top_k=recipe["top_k"])
        return int(rng.choice(probs.size, p=probs / probs.sum()))

    # -- el "profesor": qué token querría escribir un modelo bien entrenado ----------
    def _plan_own_fields(self, p, seed):
        rng = np.random.default_rng(_hash(p["caption"], seed))
        keys = ["C major", "D minor", "E♭ major", "F major", "G major", "A minor", "B♭ major", "F# minor"]
        instrumental = is_instrumental_lyric(p["lyrics"])
        return {
            "bpm": str(int(rng.integers(72, 148))),
            "caption": json.dumps((p["caption"].strip() + ", clear mix, steady groove")[:220], ensure_ascii=False),
            "duration": str(int(rng.integers(40, 56) if instrumental else rng.integers(50, 75))),
            "keyscale": keys[int(rng.integers(len(keys)))],
            "language": "unknown" if instrumental else "en",
            "timesignature": "3" if rng.random() < 0.2 else "4",
        }

    def _teacher(self, stage, state, seed):
        p = _read_prompt(self.decode(state["prefix"]))
        if stage == "plan":
            own = self._plan_own_fields(p, seed)

            def plan_logits(rng):
                current = bytes(t for t in state["ids"] if t < 256)
                body = current.decode("utf-8", errors="ignore")
                # Campos ya terminados (pueden venir FIJADOS por el usuario) se respetan.
                done = {k: v.strip() for k, v in re.findall(r"(?m)^([a-z_]+):(.*)\n", body.removeprefix("<think>\n"))}
                target = ("<think>\n" + "".join(f"{k}: {done.get(k, own[k])}\n" for k in PLAN_FIELDS)).encode("utf-8")
                want = target[len(current)] if target.startswith(current) and len(current) < len(target) else THINK_END
                return self._noisy(rng, want, 14.0)
            return plan_logits

        if stage == "abc":
            meta = parse_cot_metadata(p["plan"])
            melody = generate_melody(meta, _hash(p["plan"]))
            target = (notes_to_abc(melody, meta, p["caption"]) + "\n</abc>").encode("utf-8")

            def abc_logits(rng):
                current = bytes(t for t in state["ids"] if t < 256)
                want = target[len(current)] if target.startswith(current) and len(current) < len(target) else ENDOFTEXT
                return self._noisy(rng, want, 14.0)
            return abc_logits

        # música: sigue la partitura del prompt si la hay; si no, genera su propia melodía
        meta = parse_cot_metadata(p["plan"])
        frames = int(float(meta.get("duration") or 45) * FRAME_RATE)
        bpm = float(meta.get("bpm") or 100)
        notes = []
        if p["abc"].strip():
            notes, bpm = abc_to_notes(p["abc"], bpm)
        if not notes:
            notes = generate_melody(meta, _hash(p["plan"]))
        pitch, pos, length = melody_to_frame_arrays(notes, bpm, frames)
        inst = instrument_for(p["caption"])
        salt = _hash(p["plan"])

        def music_logits(rng):
            i = len(state["music_tokens"])
            logits = rng.normal(0, 0.5, VOCAB_SIZE).astype(np.float32)
            logits[:MUSIC_FIRST] = -1e9
            if i >= frames:                                # el modelo "decide" terminar
                logits[IM_END] = 14.0
                return logits
            logits[IM_END] = -2.0
            if pitch[i] < 0:
                note, env = 60, 0                          # silencio: envolvente 0
            else:
                note, env = int(pitch[i]), max(2, 7 - int(pos[i]) * 5 // int(length[i]))
            texture = ((i * 2654435761 + salt) >> 7) & 7   # "ruido de grano" por fotograma
            base = make_token(inst, min(note, 127), env, 0)
            logits[MUSIC_FIRST + base: MUSIC_FIRST + base + 8] = 12.0 + rng.random(8)
            logits[MUSIC_FIRST + base + texture] = 14.0    # el token "correcto"
            for neighbour in (note - 2, note + 2):         # alturas vecinas, algo menos probables
                if 0 <= neighbour <= 127:
                    b = make_token(inst, neighbour, env, 0)
                    logits[MUSIC_FIRST + b: MUSIC_FIRST + b + 8] = 8.0
            return logits
        return music_logits

    @staticmethod
    def _noisy(rng, want, boost):
        logits = rng.normal(0, 0.5, VOCAB_SIZE).astype(np.float32)
        logits[260:] = -1e9                                # ids sin uso en el vocabulario de juguete
        logits[want] = boost
        return logits

    def sample(self, state: dict, *, seed: int, limit: int, cancel: Cancel, emit):
        """Prefill del prefijo de la etapa y luego un token por iteración (esquema de
        AceMusicFlashTransformersLM.sample). Los deltas se agrupan en bloques, como los
        que acepta el modelo borrador (DSpark) en una pasada de verificación."""
        stage = state["stage"]
        prefix = state["prefix"] + state["ids"]
        remaining = min(limit - len(state["ids"]), self.context - len(prefix))
        if remaining <= 0:
            return "length", None
        recipe = self.sampling[stage]
        history = list(state["ids"])        # la ventana de penalización cubre SOLO esta etapa
        rng = np.random.default_rng(int(seed))
        teacher = self._teacher(stage, state, seed)
        block = {"plan": 8, "abc": 16, "music": 4}[stage]
        pending_ids, pending_codes = [], []
        sim_sleep(0.002 * len(prefix) / 100)  # "prefill"

        def flush():
            if not pending_ids:
                return
            if stage == "music":
                emit("delta", stage=stage, ids=list(pending_ids), music_tokens=list(pending_codes))
            else:
                emit("delta", stage=stage, ids=list(pending_ids), text=self.decode(state["ids"]))
            pending_ids.clear()
            pending_codes.clear()

        for _ in range(remaining):
            if cancel.exists():
                flush()
                raise Paused
            token = self.pick(teacher(rng), stage, recipe, history, rng)
            history.append(token)
            state["ids"].append(token)
            pending_ids.append(token)
            if stage == "music":
                codes = raw_music_tokens_from_ids([token], music_token_id_offset=self.first,
                                                  music_token_id_max=self.last)
                state["music_tokens"].extend(codes)
                pending_codes.extend(codes)
                if token in self.stops:
                    flush()
                    return "stop", token
            elif stage == "abc":
                if "</abc>" in self.decode(state["ids"][-12:]):
                    flush()
                    return "stop", "</abc>"
                if token in self.cot_stops:
                    flush()
                    return "stop", token
            elif token in self.cot_stops:
                flush()
                return "stop", token
            if len(pending_ids) >= block:
                flush()
                sim_sleep(0.004 * block)           # ≈ 250 tokens/s
        flush()
        return "length", None


# ---- DiT de juguete -------------------------------------------------------------------

class SimDiT:
    """Hace el papel de AceMusicFlashDiT con el algoritmo de `generate` real y una red
    de velocidad de juguete.

    Entradas reales de la red: estado ruidoso [S,128], contexto "source" (silencio),
    máscara de validez, tokens de música [S], tiempo t, y las codificaciones de texto
    de caption y letra. Aquí el "modelo" estima x0 = latente objetivo derivado de los
    tokens, con un error que se desvanece al acercarse a t = 0, de modo que el solver
    SÍ tiene algo que refinar."""

    def __init__(self):
        silence = np.zeros((64, 128), np.float32)
        silence[:, 1] = -1.0                      # canal 1 = amplitud: −1 = silencio
        self.silence = silence
        self.text_cache = {"prompt": {}, "lyric": {}}
        self.shift = DIT_SHIFT

    # -- condiciones de texto (los codificadores reales son dos torres Transformer) ---
    def _conditions(self, condition):
        texts = format_condition(condition)
        hits = {}
        timbre = 0.0
        for name, text in zip(("prompt", "lyric"), texts):
            hits[name] = text in self.text_cache[name]
            if not hits[name]:
                sim_sleep(0.05)
                self.text_cache[name][text] = (_hash(text) % 1000) / 1000.0
            if name == "prompt":
                timbre = self.text_cache[name][text]
        return timbre, hits

    def prepare_condition(self, condition):
        started = perf_counter()
        _, hits = self._conditions(condition)
        finished = perf_counter()
        return {"seconds": finished - started, "finished_at": finished, "cache_hits": hits}

    @staticmethod
    def target_latent(tokens: np.ndarray, timbre: float) -> np.ndarray:
        """Latente "limpio" de juguete que corresponde a unos tokens (ver make_token)."""
        pitch = (tokens // 64) % 128
        env = (tokens // 8) % 8
        inst = tokens // 8192
        tex = tokens % 8
        lat = np.zeros((len(tokens), 128), np.float32)
        lat[:, 0] = (pitch - 64) / 32.0
        lat[:, 1] = env / 7.0 * 2 - 1
        lat[:, 2] = inst / 3.0
        lat[:, 3] = timbre
        k = np.arange(4, 128, dtype=np.float32)
        lat[:, 4:] = 0.3 * np.sin(np.outer(tokens % 977, k) * 0.013 + tex[:, None] * 0.1)
        return lat

    def generate(self, music_tokens, condition, reference, *, seed=None, redo=0, steps=15, scale=1.0,
                 sampler="ab3", full_context=False, noise=None):
        """Desruidar UNA secuencia de tokens (una ventana de streaming, o la canción entera).

        `reference` = los fotogramas del solape con la ventana anterior (latente ya aceptado).
        Es INPAINTING: de ese solape, los primeros `locked` se imponen tal cual en cada paso
        (la red los ve ya "ruidosos" al nivel del instante t) y los últimos `redo` se dejan
        regenerar y se funden con una rampa lineal para que no haya salto.
        """
        started = perf_counter()
        frames = len(music_tokens)
        reference = np.asarray(reference, np.float32)
        if reference.ndim != 2 or reference.shape[1] != 128 or not 0 <= redo <= len(reference) < frames:
            raise ValueError("Invalid reference or overlap for DiT generation")
        if not full_context and frames > WINDOW_FRAMES:
            raise ValueError("music-token input exceeds one streaming window")
        if scale != 1.0:
            raise ValueError("The evaluated Flash DiT recipe uses guidance scale one")
        timbre, hits = self._conditions(condition)
        condition_seconds = perf_counter() - started

        # La canción completa repite el último token y añade una fila de silencio si hay
        # longitud impar (la red trabaja en pares de fotogramas).
        padded = frames + (frames % 2 if full_context else 0)
        source = np.tile(self.silence, (math.ceil(padded / len(self.silence)), 1))[:padded]
        codes = np.asarray(music_tokens, dtype=np.int64)
        codes = np.concatenate((codes, np.repeat(codes[-1:], padded - frames)))
        if noise is None:
            rows = frames if full_context else WINDOW_FRAMES
            # TODAS las ventanas de una canción usan la misma semilla (receta de referencia):
            # el ruido de un fotograma es el mismo se renderice en la ventana que se renderice.
            noise = seeded_noise(rows, seed if seed is not None else secrets.randbits(32))[:frames]
        initial = np.concatenate((noise, source[frames:]))
        mask = np.arange(padded) < frames
        locked = len(reference) - redo
        target = np.where(mask[:, None], self.target_latent(codes, timbre), source)

        def velocity(x0, eps, raw_t):
            """Un paso del modelo: estado (x0, eps) → velocidad."""
            state = (1 - raw_t) * x0 + raw_t * eps
            if locked:
                state[:locked] = (1 - raw_t) * reference[:locked] + raw_t * noise[:locked]
            value = np.where(mask[:, None], state, source)
            # --- aquí iría `self.model(value, source, mask, codes, t, prompt, lyric)` ---
            x0_hat = target + raw_t * 0.4 * np.sin(3 * value)      # error que decae con t
            sim_sleep(0.02)                                         # ≈ una evaluación del DiT
            return ((value - x0_hat) / max(raw_t, 1e-4)).astype(np.float32)

        # Con AB3 los `steps` de la sesión son INTERVALOS: el arranque de punto medio añade
        # una evaluación, así que 15 pasos = 16 evaluaciones del modelo (nfe).
        nfe = steps + int(sampler == "ab3")
        native = "euler" if sampler in ("euler16", "euler50") else sampler
        result = flow_sample(native, velocity, initial, nfe, self.shift)[:frames]
        result[:locked] = reference[:locked]
        if redo:
            blend = np.linspace(0, 1, redo, dtype=np.float32)[:, None]
            result[locked: len(reference)] = (reference[locked:] + blend * (result[locked: len(reference)] - reference[locked:]))
        return result.astype(np.float32), {
            "frames": frames, "model_frames": padded, "steps": steps, "nfe": nfe, "sampler": sampler,
            "condition_cache_hit": all(hits.values()), "condition_seconds": condition_seconds,
            "seconds": perf_counter() - started, "shift": self.shift, "guidance": "none", "cfg_scale": scale,
        }


class SimDecoder:
    """Hace el papel de AceMusicFlashAudioDecoder.

    El decodificador real predice un espectro por canal con una red convolucional y lo
    convierte en onda con una iSTFT centrada. Procesa el latente en TROZOS de 128
    fotogramas solapados 32, y cada trozo "es dueño" del audio hasta mitad de su solape
    (`stable_end`): una vez publicado, ese audio no se vuelve a tocar.
    Aquí la síntesis es un sintetizador aditivo de toda la ventana; los trozos solo
    recortan esa onda, para que NO haya clics en las costuras y puedas estudiar el reparto
    de propiedad (`iter_pcm`) sin ruido de fondo."""

    chunk = 128
    overlap = 32
    samples_per_latent = SAMPLES_PER_FRAME

    def _synthesize(self, latent: np.ndarray) -> np.ndarray:
        n = len(latent)
        pitch = np.clip(latent[:, 0], -2.2, 2.2) * 32 + 64
        amp = np.clip((latent[:, 1] + 1) / 2, 0, 1) ** 1.5
        inst = float(np.clip(np.round(np.mean(latent[:, 2]) * 3), 0, 3))
        timbre = float(np.clip(np.mean(latent[:, 3]), 0, 1))
        centers = (np.arange(n) + 0.5) * SAMPLES_PER_FRAME
        t = np.arange(n * SAMPLES_PER_FRAME) + 0.5
        freq = np.interp(t, centers, 440.0 * 2 ** ((pitch - 69) / 12))
        gain = np.interp(t, centers, amp)
        phase = 2 * np.pi * np.cumsum(freq) / SAMPLE_RATE
        w2, w3 = 0.2 + 0.2 * inst, 0.1 + 0.3 * timbre
        wave = gain * (np.sin(phase) + w2 * np.sin(2 * phase) + w3 * np.sin(3 * phase)) / (1 + w2 + w3)
        pan = 0.35 + 0.3 * timbre
        stereo = np.stack((np.cos(pan * np.pi / 2) * wave, np.sin(pan * np.pi / 2) * wave), axis=1)
        return (0.3 * stereo).astype(np.float32)

    def iter_pcm(self, latent, *, start_sample=0):
        """Entrega trozos consecutivos [muestras, 2] de PCM estable, empezando en un
        desplazamiento local de la ventana."""
        latent = np.asarray(latent, np.float32)
        total = len(latent)
        spl = self.samples_per_latent
        if not 0 <= start_sample <= total * spl:
            raise ValueError("start_sample outside latent window")
        if start_sample == total * spl:
            return
        wave = self._synthesize(latent)
        last = max(0, total - self.chunk)
        starts = list(range(0, last, self.chunk - self.overlap)) + [last]
        position = start_sample
        for start in starts:
            end = min(total, start + self.chunk)
            # El último trozo entrega hasta el final; los demás hasta la mitad de su solape.
            stable_end = end if start == last else end - self.overlap // 2
            if stable_end * spl <= position:
                continue
            sim_sleep(0.01)                             # ≈ decodificar un trozo
            yield wave[position: stable_end * spl]
            position = stable_end * spl

    def decode(self, latent, *, start_sample=0):
        pieces = list(self.iter_pcm(latent, start_sample=start_sample))
        return np.concatenate(pieces) if pieces else np.empty((0, 2), np.float32)


# ══════════════════════════════════════════════════════════════════════════════
#  §10  EL WORKER DE AUDIO: UN PROTOCOLO PARA TODOS LOS BACKENDS
#       (acemusic/backend/audio.py)
# ══════════════════════════════════════════════════════════════════════════════
#
#  Peticiones (una línea JSON cada una), respuestas {"result": …} o {"error": …}:
#    {"prefetch_condition": true}      precarga pesos de texto (opcional)
#    {"prepare_condition": condition}  codifica los textos ANTES de la 1.ª ventana
#    {"music_tokens", "condition", "reference": ruta.npy, "out": ruta.npy, "seed",
#     "redo", "sampler", "steps", "cfg_scale", "full_context"}   → DiT: guarda el latente
#    {"latent": ruta.npy, "out": ruta.npy, "pcm_start", "first_piece"} → decodificador

def audio_handler(dit, decoder, *, backend, to_array, to_numpy):
    def denoise(request):
        sampler = request.get("sampler", "ab3")
        scale = request.get("cfg_scale")
        latent, metrics = dit.generate(
            request["music_tokens"], request["condition"],
            to_array(np.load(request["reference"], allow_pickle=False)),
            seed=request["seed"], redo=request["redo"],
            steps=request.get("steps") or default_steps(sampler),
            scale=1.0 if scale is None else scale, sampler=sampler,
            full_context=bool(request.get("full_context")))
        np.save(request["out"], to_numpy(latent), allow_pickle=False)
        return {**metrics, "backend": backend}

    def decode(request):
        started = perf_counter()
        latent = to_array(np.load(request["latent"], allow_pickle=False))
        start = request.get("pcm_start", 0)
        if request.get("first_piece"):
            # Primer trozo estable de la ventana: se publica mientras el resto aún decodifica.
            audio = next(decoder.iter_pcm(latent, start_sample=start))
        else:
            audio = decoder.decode(latent, start_sample=start)
        pcm = to_numpy(audio)
        np.save(request["out"], pcm, allow_pickle=False)
        return {"samples": len(pcm), "seconds": perf_counter() - started, "pcm_start": start,
                "codec_tail": 0, "backend": backend}

    def handle(request):
        if "prefetch_condition" in request:
            return {"prefetch": False}
        if "prepare_condition" in request:
            return dit.prepare_condition(request["prepare_condition"])
        return decode(request) if "latent" in request else denoise(request)

    return handle


def serve_requests(output, ready, handle):
    """Anuncia disponibilidad UNA vez y atiende una petición por línea hasta EOF."""
    utf8_streams(output, sys.stderr)
    print(json.dumps(ready), file=output, flush=True)
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
            reply = {"result": handle(request)}
        except Exception as error:
            traceback.print_exc(file=sys.stderr)
            reply = {"error": str(error)}
        print(json.dumps(reply), file=output, flush=True)


def serve_audio():
    output = sys.stdout
    sys.stdout = sys.stderr
    utf8_streams(output, sys.stderr)
    print(json.dumps({"event": "model_load", "name": "DiT (simulated)", "status": "loading", "path": "-"}),
          file=output, flush=True)
    dit, decoder = SimDiT(), SimDecoder()
    print(json.dumps({"event": "model_load", "name": "DiT (simulated)", "status": "loaded", "seconds": 0.0}),
          file=output, flush=True)
    handle = audio_handler(dit, decoder, backend="sim", to_array=lambda a: a,
                           to_numpy=lambda a: np.asarray(a, np.float32))
    serve_requests(output, {"ready": "audio", "backend": "sim", "device": "cpu"}, handle)


def worker_main(kind: str):
    """Punto de entrada de los procesos hijo: `python ace_anatomia.py _worker lm|audio`."""
    if kind == "lm":
        serve_lm(SimLM, backend="sim")
    elif kind == "audio":
        serve_audio()
    else:
        raise SystemExit(f"worker desconocido: {kind}")


# ══════════════════════════════════════════════════════════════════════════════
#  §11  PIPELINE: EL COORDINADOR  (acemusic/pipeline.py)
# ══════════════════════════════════════════════════════════════════════════════
#
#  Ejecuta una sesión haciendo que el LM escriba POR DELANTE mientras el audio se
#  renderiza. Hilos:
#     principal  → lee la cola de eventos del LM y, cada vez que hay una ventana
#                  completa de tokens, llama al worker de audio (DiT → decodificador)
#     lector     → (Worker.stream) vuelca stdout del LM a una cola
#  Secuencia típica de una canción:
#
#    LM:  checkpoint · lm_progress · delta(plan)… · stage_end(plan) · metadata ─┐
#    Coordinador: al ver `metadata` manda prepare_condition al worker de audio ◄┘
#                 (los codificadores de texto trabajan MIENTRAS el LM escribe ABC)
#    LM:  delta(abc)… · stage_end(abc) · checkpoint · delta(music, 4 tokens)…
#    Coordinador: con 768 tokens → DiT ventana 0 → decodificador → audio (¡suena!)
#                 con 512 más    → DiT ventana 1 → … (el LM sigue escribiendo)
#    LM:  stage_end(music) · checkpoint · result
#    Coordinador: última ventana (closed=True) · timeline.finish() · save()

class Pipeline:
    def __init__(self, commands: dict, logs: Path, *, quiet=False, env=None):
        logs.mkdir(parents=True, exist_ok=True)
        self.commands, self.logs, self.quiet, self.env = commands, logs, quiet, env
        self.workers = {}
        self.audio = Lock()   # una llamada de audio a la vez
        try:
            self.workers["lm"] = Worker(commands["lm"], logs / "lm.log", quiet=quiet, name="lm", env=env)
            # El DiT y el decodificador comparten proceso: dos nombres, un worker.
            self.workers["dit"] = self.workers["decoder"] = Worker(
                commands["audio"], logs / "audio.log", quiet=quiet, name="audio", env=env)
        except Exception:
            self.close()
            raise

    def call_audio(self, name, request):
        with self.audio:
            return self.workers[name].call(request)

    # -- renderizado por ventanas -------------------------------------------------------
    def render_ready(self, session: Session, closed: bool, *, collect_condition=None):
        """Renderiza todas las ventanas cuyos tokens ya existen."""
        state = session.state
        if not session.options["music"] or not state.get("condition"):
            return
        timeline = session.timeline
        if not session.options.get("streaming", True) and not len(timeline.latent) and not timeline.retake:
            # Sin streaming: esperar al último token y renderizar la canción de una vez.
            if closed and state["music_tokens"] and not session.cancelled.is_set():
                self.render_whole(session, collect_condition)
            return
        while not session.cancelled.is_set():
            window = session.timeline.next_window(len(state["music_tokens"]), closed)
            if not window:
                if closed:
                    session.append(*session.timeline.finish())
                return
            if collect_condition is not None:
                collect_condition()
                if session.cancelled.is_set():
                    return
            self.render_window(session, window)

    def render_window(self, session: Session, window: Window):
        """DiT + decodificador de una ventana, y aceptación en el timeline."""
        state, work = session.state, session.directory
        ref, latent, pcm = (str(work / n) for n in ("overlap.npy", "window.npy", "decoded.npy"))
        np.save(ref, session.timeline.reference(window), allow_pickle=False)
        seed = session.options["seed"]       # todas las ventanas usan la semilla de la canción
        dit = self.call_audio("dit", dict(
            music_tokens=state["music_tokens"][window.start: window.end], condition=state["condition"],
            seed=seed, reference=ref, redo=window.redo, out=latent, sampler=session.options["sampler"],
            steps=session.options.get("steps"), cfg_scale=session.options.get("cfg_scale")))
        session.emit("dit", start=window.start, end=window.end, locked=window.locked, redo=window.redo, **dit)
        if session.cancelled.is_set():
            return
        self.workers["decoder"].wait_ready()
        request = dict(latent=latent, seed=seed, out=pcm)
        first_seconds = 0.0
        # Primera ventana: se publica ya el primer trozo estable (latencia mínima hasta oír algo).
        if (window.start == 0 and window.overlap == 0 and window.stable_pcm_end > 0
                and session.timeline.committed == 0 and not len(session.timeline.pending)):
            first = self.call_audio("decoder", dict(request, first_piece=True))
            first_seconds = first["seconds"]
            prefix = np.load(pcm, allow_pickle=False)[: window.stable_pcm_end]
            with session.lock:
                if session.cancelled.is_set():
                    return
                frames = len(prefix) // SAMPLES_PER_FRAME
                packet_latent = np.load(latent, allow_pickle=False)[:frames].copy()
                session.append(0, prefix)
                session.timeline.first_packet_latent = packet_latent
                session.timeline.committed = len(prefix)
        # El decodificador devuelve solo desde la primera muestra aún no publicada.
        request["pcm_start"] = session.timeline.committed - window.start * SAMPLES_PER_FRAME
        decoded = self.call_audio("decoder", request)
        decoded["seconds"] += first_seconds
        decoded["first_piece_seconds"] = first_seconds
        session.emit("decoder", start=window.start, end=window.end, **decoded)
        if session.cancelled.is_set():
            return
        with session.lock:
            session.append(*session.timeline.accept(
                window, np.load(latent), np.load(pcm), pcm_start=decoded.get("pcm_start", 0),
                codec_tail=decoded.get("codec_tail", CODEC_TAIL)))

    def render_whole(self, session: Session, collect_condition=None):
        """Sin streaming: una pasada del DiT sobre TODOS los fotogramas y una decodificación."""
        if collect_condition is not None:
            collect_condition()
        state, work, seed = session.state, session.directory, session.options["seed"]
        ref, latent, pcm = (str(work / n) for n in ("overlap.npy", "window.npy", "decoded.npy"))
        np.save(ref, np.empty((0, 128), np.float32), allow_pickle=False)
        frames = len(state["music_tokens"])
        dit = self.call_audio("dit", dict(
            music_tokens=state["music_tokens"], condition=state["condition"], seed=seed, reference=ref,
            redo=0, out=latent, sampler=session.options["sampler"], steps=session.options.get("steps"),
            cfg_scale=session.options.get("cfg_scale"), full_context=True))
        session.emit("dit", start=0, end=frames, locked=0, redo=0, **dit)
        if session.cancelled.is_set():
            return
        self.workers["decoder"].wait_ready()
        decoded = self.call_audio("decoder", dict(latent=latent, seed=seed, out=pcm))
        session.emit("decoder", start=0, end=frames, **decoded)
        if session.cancelled.is_set():
            return
        with session.lock:
            audio = np.load(pcm)
            session.timeline.latent = np.load(latent).astype(np.float32, copy=False)
            session.append(0, audio)
            session.timeline.committed = len(audio)

    # -- ejecución de una sesión --------------------------------------------------------
    def run(self, session: Session):
        """Emite eventos, reanuda desde el cursor guardado y finaliza la cola reproducible."""
        session.status = "running"
        session.emit("status", status="running", seed=session.options["seed"])
        sent = False
        reader = None
        preparing = None
        error_stage = "ar"

        def prepare(condition):
            """Manda al worker de audio la codificación de texto SIN esperar la respuesta."""
            nonlocal preparing
            if condition and session.options["music"] and not session.cancelled.is_set() and preparing is None:
                session.emit("dit_condition_start")
                dit = self.workers["dit"]
                dit.send({"prepare_condition": condition})
                preparing = dit

        def collect_condition():
            """Drena la respuesta pendiente ANTES de mandar otra petición al mismo worker."""
            nonlocal preparing
            if preparing is None:
                return
            dit, preparing = preparing, None
            waiting = perf_counter()
            result = dit.receive()
            ready_elapsed = result.pop("finished_at") - session.started
            session.emit("dit_condition", ready_elapsed=ready_elapsed,
                         wait_seconds=perf_counter() - waiting, **result)

        packets = None
        try:
            if session.state and session.state.get("lm_complete"):
                # Sesión ya escrita por el LM (p. ej. reanudada): solo falta audio.
                self.render_ready(session, closed=True)
                session.status = "paused" if session.cancelled.is_set() else "complete"
                return
            lm = self.workers["lm"]
            job_id = uuid4().hex
            lm.send(dict(options=session.options, state=session.state, cancel=str(session.cancel), job_id=job_id))

            def notify():
                try:
                    lm.send({"control": "cancel", "job_id": job_id})
                except OSError:
                    pass
            with session.lock:
                session.on_cancel = notify
                if session.cancelled.is_set():
                    notify()
            packets, reader = lm.stream()
            sent = True
            if session.options["music"]:
                # Que los codificadores de texto carguen mientras el LM escribe el plan.
                error_stage = "audio"
                self.workers["dit"].call({"prefetch_condition": True})
                error_stage = "ar"
            if session.state:
                prepare(session.state.get("condition"))
            while True:
                reply = packets.get()
                if isinstance(reply, Exception):
                    sent = False
                    raise reply
                event = reply.pop("event")
                if event == "error":
                    sent = False
                    raise RuntimeError(reply["message"])
                if event == "checkpoint":
                    # Foto completa del cursor del LM: es lo que se guarda para reanudar.
                    with session.lock:
                        session.state = reply["state"]
                elif event == "abc_prefix":
                    session.emit("abc", text=reply["text"])
                elif event == "delta":
                    stage = reply["stage"]
                    with session.lock:
                        session.state["ids"].extend(reply["ids"])
                        if stage == "music":
                            session.state["music_tokens"].extend(reply["music_tokens"])
                    if stage == "music":
                        # ¡Tokens nuevos! ¿Completan una ventana? Si sí, el DiT trabaja ya.
                        if not session.cancelled.is_set():
                            error_stage = "audio"
                            self.render_ready(session, closed=False, collect_condition=collect_condition)
                            error_stage = "ar"
                    elif stage == "plan":
                        if "metadata" in reply:
                            session.emit("metadata_preview", metadata=reply["metadata"])
                    else:
                        session.emit(stage, text=reply["text"])
                elif event == "result":
                    sent = False
                    with session.lock:
                        session.on_cancel = None
                    status = reply["status"]
                    if status == "complete":
                        error_stage = "audio"
                        self.render_ready(session, closed=True, collect_condition=collect_condition)
                    session.status = "paused" if session.cancelled.is_set() else status
                    break
                else:
                    session.emit(event, **reply)
                    if event == "metadata":
                        # El plan ya está: se codifican los textos del DiT YA.
                        error_stage = "audio"
                        prepare(reply.get("condition"))
                        error_stage = "ar"
        except Exception as error:
            session.status = "failed"
            if Debug.verbose:
                traceback.print_exc()
            session.emit("error", message=str(error), stage=error_stage, error_type=type(error).__name__)
            if sent and packets is not None:
                session.request_cancel()
                while True:
                    reply = packets.get()
                    if isinstance(reply, Exception) or reply.get("event") in ("error", "result"):
                        break
        finally:
            if reader is not None:
                reader.join()
                session.on_cancel = None
            try:
                collect_condition()
            except Exception as error:
                session.emit("warning", message=f"DiT condition preparation: {error}")
            with session.lock:
                session.emit("status", status=session.status, samples=session.timeline.committed)
                session.save()

    def close(self):
        for worker in dict.fromkeys(self.workers.values()):
            worker.close()


# ══════════════════════════════════════════════════════════════════════════════
#  §12  COMANDOS DE LOS WORKERS: SIMULADOS O REALES  (acemusic/backend/__init__.py)
# ══════════════════════════════════════════════════════════════════════════════

def sim_commands():
    me = str(Path(__file__).resolve())
    return {"lm": [sys.executable, me, "_worker", "lm"], "audio": [sys.executable, me, "_worker", "audio"]}, {}


def real_commands(args):
    """BACKEND REAL: lanza los workers de `acemusic` (módulos `python -m acemusic.backend.…`)
    con el MISMO protocolo que los simulados. Resumen de `worker_commands` del original:
      LM:    mlx (Apple) · vllm · nanovllm (solo PyTorch) · transformers (línea base lenta)
      audio: mlx (Apple) · pytorch (CUDA/ROCm/MPS/CPU)
    NO PROBADO en esta entrega (no hay GPU ni pesos aquí): úsalo como guía de lectura."""
    ace = Path(args.ace_dir).expanduser().resolve() if args.ace_dir else None
    if ace is None or not (ace / "acemusic" / "__init__.py").is_file():
        raise SystemExit("--backend real necesita --ace-dir con la carpeta que contiene acemusic/")
    models = Path(args.model_dir or "~/.ace/models").expanduser()
    apple = platform.system() == "Darwin" and platform.machine() == "arm64"
    audio = args.audio_backend or ("mlx" if apple else "pytorch")
    lm = args.lm_backend or ("mlx" if apple else "vllm")
    env = {"PYTHONPATH": os.pathsep.join(filter(None, [str(ace), os.environ.get("PYTHONPATH", "")]))}
    py = sys.executable
    if lm == "mlx":
        env["ACEMUSIC_WEIGHT_BITS"] = "4"
        target = models / "lm-mlx-4bit" if (models / "lm-mlx-4bit" / "config.json").is_file() else models / "lm"
        lm_cmd = [py, "-m", "acemusic.backend.mlx.lm", "--checkpoint", target]
        if target.name == "lm":
            lm_cmd += ["--models", models]
        if (models / "drafter" / "config.json").is_file():
            lm_cmd += ["--drafter", models / "drafter"]
    elif lm == "transformers":
        lm_cmd = [py, "-m", "acemusic.backend.pytorch.lm_transformers", "--checkpoint", models / "lm"]
    elif lm == "nanovllm":
        lm_cmd = [py, "-m", "acemusic.backend.pytorch.lm_nanovllm", "--checkpoint", models / "lm"]
    else:  # vllm: el checkpoint elegido según la precisión
        folder = {"bf16": "lm", "int8": "lm-int8", "int4": "lm-int4", "fp8": "lm-fp8", "mxfp8": "lm-mxfp8"}
        lm_cmd = [py, "-m", "acemusic.backend.pytorch.lm", "--checkpoint", models / folder[args.precision or "bf16"]]
    if audio == "mlx":
        audio_cmd = ["env", "MLX_CONV_WINOGRAD=0", py, "-m", "acemusic.backend.mlx.worker",
                     "--dit", models / "dit", "--decoder", models / "decoder"]
    else:
        audio_cmd = [py, "-m", "acemusic.backend.pytorch.worker", "--dit", models / "dit",
                     "--decoder", models / "decoder"]
        if args.audio_device:
            audio_cmd += ["--device", args.audio_device]
    return {"lm": lm_cmd, "audio": audio_cmd}, env


# ══════════════════════════════════════════════════════════════════════════════
#  §13  LÍNEA DE ÓRDENES  (ace_composer.py / acemusic/generate.py)
# ══════════════════════════════════════════════════════════════════════════════

def die(message: str, code: int = 1):
    print(f"\n  ✗  {message}", file=sys.stderr)
    sys.exit(code)


def out_root(args) -> Path:
    root = Path(args.out or os.environ.get("ACE_OUT_DIR") or Path.home() / ".ace" / "songs").expanduser()
    root.mkdir(parents=True, exist_ok=True)
    return root


def read_text(inline, file_arg, what):
    if inline is not None and file_arg is not None:
        die(f"Usa --{what} o --{what}-file, no ambos.")
    if file_arg:
        path = Path(file_arg).expanduser()
        if not path.is_file():
            die(f"No existe el fichero de {what}: {path}")
        return path.read_text(encoding="utf-8").strip()
    return (inline or "").strip()


def parse_sampling(items):
    """--sampling music.top_k=50 --sampling abc.temperature=0.5 → dict anidado."""
    out = {}
    for item in items or []:
        m = re.fullmatch(r"(plan|abc|music)\.(temperature|top_k|top_p|penalty|window)=(.+)", item)
        if not m:
            die(f"--sampling espera ETAPA.PARAM=VALOR (recibido {item!r})")
        out.setdefault(m[1], {})[m[2]] = float(m[3])
    return out


def fmt_of(output: str, explicit=None) -> str:
    kind = explicit or Path(output).suffix.lstrip(".").lower() or "wav"
    if kind not in FORMATS:
        die(f"Formato no soportado: {kind} (usa flac, mp3 o wav)")
    return kind


def find_song(root: Path, key: str) -> str:
    """ID completo desde un ID, un prefijo único, o 'last' (la más reciente)."""
    recs = []
    for d in root.iterdir():
        f = d / "state.npz"
        if f.is_file():
            try:
                md = Session.saved_metadata(f)
                recs.append((f.stat().st_mtime, md))
            except Exception:
                pass
    recs.sort(key=lambda r: r[0], reverse=True)
    if not recs:
        die(f"No hay canciones en {root}")
    if key == "last":
        return recs[0][1]["id"]
    matches = [md["id"] for _, md in recs if md["id"].startswith(key)]
    if len(matches) == 1:
        return matches[0]
    die(f"'{key}' es ambiguo" if matches else f"No existe la canción '{key}' (usa `list`).")


def execute(args, session: Session):
    """Lanza los workers, corre el pipeline y cierra. Ctrl-C conserva lo generado."""
    if args.backend == "sim":
        commands, env = sim_commands()
        env["ACE_SIM_DELAY"] = str(args.sim_delay)
    else:
        commands, env = real_commands(args)
    print(f"  Sesión {session.id[:8]} → {session.directory}   (backend: {args.backend})", file=sys.stderr)
    pipeline = Pipeline(commands, session.directory / "logs", quiet=args.quiet, env=env)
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
        err = next((e.get("message", "") for e in reversed(session.events) if e.get("event") == "error"), "")
        die(f"La generación terminó en estado '{session.status}': {err}\n     Logs: {session.directory / 'logs'}")
    return interrupted


def publish(session: Session, output: str, fmt=None):
    audio = committed_pcm(session.pcm)
    if not len(audio):
        die("La sesión no tiene audio generado.")
    kind = fmt_of(output, fmt)
    dest = Path(output).expanduser()
    dest.parent.mkdir(parents=True, exist_ok=True)
    gain = write_audio(audio, dest, kind)
    meta = (session.state or {}).get("metadata") or {}
    print(f"\n  ✓  {dest.resolve()}  ({len(audio) / SAMPLE_RATE:.1f} s, {kind}, ganancia ×{gain:.2f})")
    if meta:
        print("     plan: " + ", ".join(f"{k}={meta[k]}" for k in ("bpm", "keyscale", "timesignature", "language")
                                         if meta.get(k)))
    abc = (session.state or {}).get("abc")
    if abc:
        score = dest.with_suffix(".abc")
        score.write_text(abc, encoding="utf-8")
        print(f"     partitura: {score}")
    print(f"     canción: {session.id[:8]}   semilla: {session.options.get('seed')}   estado: {session.status}")


def cmd_generate(args):
    caption = read_text(args.caption, args.caption_file, "caption")
    lyrics = read_text(args.lyrics, args.lyrics_file, "lyrics")
    score = Path(args.score).read_text(encoding="utf-8") if args.score else None
    try:
        options = validate_options(dict(
            caption=caption, lyrics=lyrics, seed=args.seed, duration=args.duration, abc=args.abc, music=True,
            score=score, sampler=args.sampler, steps=args.steps, cfg_scale=args.cfg_scale, fixed_window=True,
            streaming=not args.whole_song, redo=args.redo, bpm=args.bpm, keyscale=args.key,
            timesignature=args.timesignature, sampling=parse_sampling(args.sampling)))
    except ValueError as error:
        die(str(error))
    session = Session(out_root(args), options)
    interrupted = execute(args, session)
    publish(session, args.output, args.format)
    if interrupted:
        sys.exit(130)


def cmd_retake(args):
    root = out_root(args)
    base = Session.restore(root, find_song(root, args.song))
    seed = args.seed if args.seed is not None else secrets.randbits(32)
    try:
        branch = base.fork(root, seed, args.at)
    except ValueError as error:
        die(str(error))
    execute(args, branch)
    publish(branch, args.output, args.format)


def cmd_export(args):
    root = out_root(args)
    session = Session.restore(root, find_song(root, args.song))
    publish(session, args.output, args.format)


def cmd_list(args):
    root = out_root(args)
    rows = []
    for d in root.iterdir():
        f = d / "state.npz"
        if f.is_file():
            try:
                md = Session.saved_metadata(f)
                rows.append((f.stat().st_mtime, md))
            except Exception:
                pass
    for _, md in sorted(rows, key=lambda r: r[0], reverse=True)[: args.limit or None]:
        o = md.get("options") or {}
        print(f"{md['id'][:8]}  {md['status']:<9} {md.get('committed', 0) / SAMPLE_RATE:6.1f}s  "
              f"seed={o.get('seed')}  {clip(o.get('caption', ''), 60)}")


def cmd_show(args):
    root = out_root(args)
    session = Session.restore(root, find_song(root, args.song))
    st = session.state or {}
    print(f"id: {session.id}\nestado: {session.status}   audio: {session.timeline.committed / SAMPLE_RATE:.1f} s")
    print(f"opciones: {json.dumps({k: v for k, v in session.options.items() if k != 'sampling'}, ensure_ascii=False)}")
    print(f"\nplan:\n{st.get('plan', '')}\n\nabc:\n{st.get('abc', '')}")
    print(f"tokens de música: {len(st.get('music_tokens', []))}   etapa: {st.get('stage')}")
    print("\neventos (conteo): " + ", ".join(
        f"{k}={v}" for k, v in sorted({e['event']: sum(1 for x in session.events if x['event'] == e['event'])
                                       for e in session.events}.items())))


def cmd_prompt(args):
    """Muestra EXACTAMENTE lo que ven el LM y el DiT para una petición."""
    caption = read_text(args.caption, args.caption_file, "caption")
    lyrics = read_text(args.lyrics, args.lyrics_file, "lyrics")
    user = prepare_user_prompt(caption, lyrics)
    chat = build_chat_prompt(user + f"\n\n# Reference\nnone\nuse_abc: {str(args.abc).lower()}")
    print("═══ 1. PROMPT DEL LM (etapa plan) ═══\n" + chat)
    print("═══ 2. LO QUE EL LM ESCRIBE DESPUÉS (ejemplo) ═══")
    print("<think>\nbpm: 96\ncaption: ...\nduration: 150\nkeyscale: D minor\nlanguage: en\ntimesignature: 4\n</think>")
    print("<abc>\nX:1\n...\nK:Dm\n| ... |\n</abc>        (solo con use_abc: true)\n\n<|00123|><|20004|>…<|im_end|>\n")
    cond = dict(caption=caption, lyrics=lyrics, duration_seconds=args.duration, bpm=96, timesignature="4",
                keyscale="D minor", vocal_language="en")
    prompt_text, lyric_text = format_condition(cond)
    print("═══ 3. TEXTOS PARA LOS CODIFICADORES DEL DiT ═══\n--- prompt encoder ---\n" + prompt_text
          + "--- lyrics encoder ---\n" + lyric_text)
    print(f"Presupuesto de tokens de música a {args.duration:g} s: {code_generation_budget(args.duration)}")


def cmd_timeline(args):
    """Simula la llegada de tokens (25/s) y enseña qué ventanas del DiT se disparan."""
    tl = Timeline(args.redo, fixed_window=True)
    total = int(args.seconds * FRAME_RATE)
    print(f"Canción de {args.seconds:g} s = {total} fotogramas.  redo={args.redo}\n")
    print(f"{'#':>2} {'se dispara a':>13} {'start':>6} {'end':>6} {'overlap':>7} {'locked':>6} {'redo':>4} "
          f"{'final':>5} {'PCM publicado hasta':>20}")
    n = 0
    for available in range(1, total + 1):
        closed = available == total
        while (w := tl.next_window(available, closed)) is not None:
            tl.latent = np.zeros((w.end, 128), np.float32)    # como si el DiT ya la hubiera hecho
            tl.committed = max(tl.committed, min(w.stable_pcm_end, w.end * SAMPLES_PER_FRAME))
            print(f"{n:>2} {available / FRAME_RATE:>11.2f} s {w.start:>6} {w.end:>6} {w.overlap:>7} {w.locked:>6} "
                  f"{w.redo:>4} {str(w.final):>5} {tl.committed / SAMPLE_RATE:>18.2f} s")
            n += 1
            if w.final:
                return


def cmd_solver(args):
    """Malla de tiempos y pesos de Adams-Bashforth de un sampler del DiT."""
    steps = args.steps or default_steps(args.sampler)
    nfe = steps + int(args.sampler == "ab3")
    native = "euler" if args.sampler in ("euler16", "euler50") else args.sampler
    times = euler_times(nfe if native == "euler" else nfe - 1, args.shift)
    print(f"sampler={args.sampler}  steps={steps}  evaluaciones del DiT (nfe)={nfe}  shift={args.shift}")
    print("malla t (1 = ruido → 0 = limpio):\n  " + "  ".join(f"{t:.3f}" for t in times))
    if native == "ab3":
        print("\npesos AB por paso (historial más reciente primero):")
        nodes = []
        for i in range(min(len(times) - 1, 6)):
            nodes = [float(times[i]), *nodes[:2]]
            kind = "punto medio (2 evaluaciones)" if i == 0 else f"AB{len(nodes)}"
            w = ([] if i == 0 else adams_bashforth_weights(nodes, float(times[i]), float(times[i + 1])))
            print(f"  paso {i}: {kind:<28} " + ", ".join(f"{x:+.4f}" for x in w))


def add_common(p):
    p.add_argument("--out", help="biblioteca de sesiones (default ~/.ace/songs o ACE_OUT_DIR)")
    p.add_argument("--backend", choices=("sim", "real"), default="sim")
    p.add_argument("--trace", action="store_true", help="imprime cada evento de la sesión")
    p.add_argument("--trace-wire", action="store_true", help="imprime cada línea JSON entre procesos")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--quiet", action="store_true", help="stderr de los workers solo a fichero")
    p.add_argument("--sim-delay", type=float, default=1.0, help="factor del tiempo simulado de GPU (0 = instantáneo)")
    p.add_argument("--ace-dir", help="[real] carpeta que contiene acemusic/")
    p.add_argument("--model-dir", help="[real] carpeta con lm/ drafter/ dit/ decoder/")
    p.add_argument("--lm-backend", choices=("mlx", "vllm", "transformers", "nanovllm"))
    p.add_argument("--audio-backend", choices=("mlx", "pytorch"))
    p.add_argument("--precision", choices=("bf16", "int8", "int4", "fp8", "mxfp8"))
    p.add_argument("--audio-device")
    p.add_argument("--format", choices=sorted(FORMATS))


def build_parser():
    ap = argparse.ArgumentParser(prog="ace_anatomia", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="descripción (+ letra) → canción")
    add_common(g)
    g.add_argument("--caption"); g.add_argument("--caption-file")
    g.add_argument("--lyrics"); g.add_argument("--lyrics-file")
    g.add_argument("--duration", type=float, help="segundos (máx. 600); sin él decide el modelo")
    g.add_argument("--seed", type=int)
    g.add_argument("--abc", action="store_true", help="escribir primero una partitura ABC")
    g.add_argument("--score", help="partitura ABC a seguir (como un cover)")
    g.add_argument("--whole-song", action="store_true", help="un solo pase del DiT al final (sin streaming)")
    g.add_argument("--sampler", default="ab3", choices=("euler", "euler50", "euler16", "ab3"))
    g.add_argument("--steps", type=int); g.add_argument("--cfg-scale", type=float, default=1.0)
    g.add_argument("--redo", type=int, default=16, choices=(12, 16, 32))
    g.add_argument("--bpm", type=float); g.add_argument("--key"); g.add_argument("--timesignature")
    g.add_argument("--sampling", action="append", metavar="ETAPA.PARAM=VALOR")
    g.add_argument("-o", "--output", default="ace_output.wav")
    g.set_defaults(fn=cmd_generate)

    r = sub.add_parser("retake", help="conserva el principio de una canción y reescribe el resto")
    add_common(r)
    r.add_argument("song"); r.add_argument("--at", type=float, required=True); r.add_argument("--seed", type=int)
    r.add_argument("-o", "--output", default="ace_retake.wav")
    r.set_defaults(fn=cmd_retake)

    e = sub.add_parser("export", help="guarda una sesión como flac/mp3/wav")
    e.add_argument("song"); e.add_argument("--out"); e.add_argument("--format", choices=sorted(FORMATS))
    e.add_argument("-o", "--output", default="ace_output.flac")
    e.set_defaults(fn=cmd_export)

    l = sub.add_parser("list"); l.add_argument("--out"); l.add_argument("--limit", type=int, default=20)
    l.set_defaults(fn=cmd_list)
    s = sub.add_parser("show"); s.add_argument("song"); s.add_argument("--out"); s.set_defaults(fn=cmd_show)

    p = sub.add_parser("prompt", help="muestra lo que ven el LM y el DiT")
    p.add_argument("--caption"); p.add_argument("--caption-file")
    p.add_argument("--lyrics"); p.add_argument("--lyrics-file")
    p.add_argument("--abc", action="store_true"); p.add_argument("--duration", type=float, default=150)
    p.set_defaults(fn=cmd_prompt)

    t = sub.add_parser("timeline", help="ventanas de streaming de una canción")
    t.add_argument("--seconds", type=float, default=100); t.add_argument("--redo", type=int, default=16, choices=(12, 16, 32))
    t.set_defaults(fn=cmd_timeline)

    v = sub.add_parser("solver", help="malla de tiempos y pesos AB3")
    v.add_argument("--sampler", default="ab3", choices=("euler", "euler50", "euler16", "ab3"))
    v.add_argument("--steps", type=int); v.add_argument("--shift", type=float, default=DIT_SHIFT)
    v.set_defaults(fn=cmd_solver)
    return ap


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "_worker":
        worker_main(sys.argv[2])
        return
    utf8_streams()
    args = build_parser().parse_args()
    Debug.trace = getattr(args, "trace", False)
    Debug.wire = getattr(args, "trace_wire", False)
    Debug.verbose = getattr(args, "verbose", False)
    if args.cmd == "generate" and not (args.caption or args.caption_file):
        die("generate necesita --caption o --caption-file")
    args.fn(args)


if __name__ == "__main__":
    main()
