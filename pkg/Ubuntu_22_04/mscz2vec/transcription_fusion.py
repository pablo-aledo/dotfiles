#!/usr/bin/env python3
"""
transcription_fusion.py — Transcription Fusion: fusión acústica + modelo de
lenguaje musical y análisis por síntesis para corregir un MIDI transcrito
— fichero único
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
  QUÉ CARENCIA CUBRE
    transcription_refiner.py corrige dinámicas, duplicados y notas sin
    sustento mirando el audio, pero (1) decide nota a nota solo con evidencia
    acústica, sin saber qué es musicalmente plausible, y (2) nunca renderiza
    el MIDI para comprobar que «suena como» el audio. Aquí se añaden las dos
    ideas clásicas del reconocimiento de voz:

    (a) FUSIÓN ACÚSTICA + MODELO DE LENGUAJE (`fuse`)
        · Evidencia acústica de cada nota candidata: saliencia armónica
          S(p) = Σ_h w_h · log(1 + pico_h / suelo) sobre el STFT propio
          (n_fft 4096, hop 512, 22050 Hz), h = 1..6, promediada en el
          intervalo de la nota. Se calibra contra un fondo (posiciones
          aleatorias sin nota candidata) → log-cociente de verosimilitud
          gaussiano a(p) = κ·(S − τ).
        · Prior musical: n-grama de intervalos (Witten-Bell, orden 2) por
          voz + distribución de clases de altura relativas a la tónica
          (mu_core.detect_key), como cociente respecto a un modelo uniforme.
          Entrenable con --lm-corpus (MIDIs) o, si no hay, con el propio
          MIDI candidato (más débil: aprende también sus errores).
        · Combinación log-lineal  score = a + λ·LLR_LM.  Decisión por beam
          search/Viterbi sobre las notas en orden temporal, con estados
          {mantener, eliminar, bajar octava, subir octava} y contexto de
          las últimas notas MANTENIDAS de cada voz. λ=0 = solo acústica.
        · Preproceso: fusión de duplicados (mismo pitch, ataques a <60 ms) y
          opcionalmente --snap (reajuste del ataque por contraste de
          saliencia, ±0,16 s).

    (b) ANÁLISIS POR SÍNTESIS (`synth-refine`)
        · Sintetizador aditivo mínimo propio (armónicos con decaimiento).
        · Fidelidad independiente del timbre: distancia entre espectrogramas
          de SALIENCIA de altura (no espectro crudo), log-comprimidos y
          normalizados por fotograma.
        · Búsqueda local con propuestas por nota (borrar, ±1 semitono, ±1
          octava, desplazar ataque, cambiar duración) e inserciones guiadas
          por el residuo audio−render; se acepta si baja
          E = coste_fidelidad − λ·LLR_LM. El render se actualiza de forma
          incremental (solo se recalculan los fotogramas afectados).

  COMANDOS:
    fuse         audio.wav in.mid -o out.mid [--lm-corpus mid…] [--lam 1.0]
    synth-refine audio.wav in.mid -o out.mid [--lm-corpus mid…] [--lam L]
    score        audio.wav in.mid   (fidelidad audio↔MIDI renderizado)
    selftest     genera pieza + audio sintético, corrompe el MIDI, mide F1

  LIMITACIONES (honestas)
    · Pensado para audio con un timbre armónico estable; la ventaja medida en
      `selftest` es con audio sintético de OTRO timbre y ruido, pero sigue
      siendo sintético: no se ha validado con grabaciones reales.
    · Resolución espectral: n_fft 4096 a 22050 Hz → graves por debajo de
      ~100 Hz poco resolubles; rango de saliencia MIDI 40-100.
    · `fuse` no inserta notas ni cambia duraciones (solo mantiene, elimina,
      corrige octava y, con --snap, desplaza el ataque); lo que falta solo
      puede añadirlo `synth-refine`.
    · El síntesis-análisis asume tempo/audio alineados con el MIDI (sin
      deriva); un MIDI desalineado más de ~0,2 s converge mal.
    · El LM entrenado en el propio MIDI refuerza sus errores; el beneficio
      del LM depende de que el corpus se parezca al estilo (aquí el corpus
      sintético sale del mismo generador que el test: ventaja optimista).
    · Una sola curva de tempo (bpm inicial); polifonía densa de un solo
      instrumento (piano) puede confundir octavas con armónicos.
    · En synth-refine el LM EMPEORA el resultado en mis pruebas (λ>0 baja el F1
      de forma monótona: inserta/modifica notas «plausibles» sin sustento;
      la reasignación de voces hace ruidoso su ΔLLR). Por eso su λ por
      defecto es 0 (solo fidelidad); en `fuse` el LM sí ayuda, pero poco y
      solo con audio degradado.
    · synth-refine es lento (~decenas de segundos por pieza de 30 s).
"""
import argparse
import glob
import math
import os
import sys
import time
import wave

import mido
import numpy as np

from mu_core import Note, read_notes, write_notes, rewrite_notes, detect_key, die
from similarity_ncd import WBModel

SR = 22050
NFFT = 4096
HOP = 512
MLO = 36                 # primera banda (MIDI)
NB = 104                 # bandas semitonales: MIDI 36..139
SAL_LO, SAL_HI = 40, 100
NP = SAL_HI - SAL_LO + 1
HARM = [1, 2, 3, 4, 5, 6]
H_OFF = [int(round(12 * math.log2(h))) for h in HARM]
H_W = np.array([1.0, 0.8, 0.6, 0.5, 0.4, 0.3])
REL = 0.08
WIN = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(NFFT) / NFFT)).astype(np.float32)


# ────────────────────────────────────────────────────────────────────────────
# E/S de audio y MIDI (segundos)
# ────────────────────────────────────────────────────────────────────────────
def read_wav(path, sr=SR):
    with wave.open(path, "rb") as w:
        n, ch, sw, fr = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(n)
    if sw == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
    elif sw == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    elif sw == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        x = v.astype(np.float32) / (1 << 23)
    elif sw == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / (1 << 31)
    else:
        die(f"anchura de muestra no soportada: {sw}")
    x = x.reshape(-1, ch).mean(1)
    if fr != sr:
        if fr % sr == 0:
            k = fr // sr
            x = x[: len(x) // k * k].reshape(-1, k).mean(1)
        else:
            t = np.arange(int(len(x) * sr / fr)) * fr / sr
            x = np.interp(t, np.arange(len(x)), x).astype(np.float32)
    return x.astype(np.float32)


def write_wav(path, y, sr=SR):
    y = np.asarray(y, np.float32)
    pk = max(1e-9, np.abs(y).max())
    q = np.clip(y / max(pk, 1.0) * 32767, -32768, 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(q.tobytes())


def _tempo_converters(path):
    """(pulsos -> segundos, segundos -> pulsos) con el mapa de tempo completo."""
    mid = mido.MidiFile(path)
    changes = {0.0: 500000}
    for tr in mid.tracks:
        t = 0
        for m in tr:
            t += m.time
            if m.type == "set_tempo":
                changes[t / mid.ticks_per_beat] = m.tempo
    beats = sorted(changes)
    spbs = [changes[b] / 1e6 for b in beats]
    secs = [0.0]
    for i in range(1, len(beats)):
        secs.append(secs[-1] + (beats[i] - beats[i - 1]) * spbs[i - 1])

    def to_sec(b):
        i = max(0, int(np.searchsorted(beats, b, side="right")) - 1)
        return secs[i] + (b - beats[i]) * spbs[i]

    def to_beat(s):
        i = max(0, int(np.searchsorted(secs, s, side="right")) - 1)
        return beats[i] + (s - secs[i]) / spbs[i]

    return to_sec, to_beat


def midi_to_sec(path):
    """-> (notas en SEGUNDOS, bpm, ts, tpb). Mapa de tempo completo; bpm = inicial."""
    info = read_notes(path)
    to_sec, _ = _tempo_converters(path)
    ns = [Note(to_sec(n.on), to_sec(n.on + n.dur) - to_sec(n.on), n.pitch, n.vel, n.track, n.ch)
          for n in info["notes"]]
    return ns, info["bpm"], info["ts"], info["tpb"]


def sec_to_midi(path, notes, bpm=120.0, ts=(4, 4), src=None):
    """Con `src` se reescriben solo sus notas (conserva batería, programas, tempo...)."""
    if src:
        _, to_beat = _tempo_converters(src)
        chans = {}
        for n in read_notes(src)["notes"]:
            chans.setdefault(n.track, n.ch)
        out = [Note(max(0.0, to_beat(n.on)), to_beat(n.on + n.dur) - to_beat(n.on), n.pitch, n.vel,
                    n.track, chans.get(n.track, n.ch)) for n in notes]
        rewrite_notes(src, path, out)
        return
    spb = 60.0 / bpm
    tr = {}
    for n in notes:
        tr.setdefault(n.track, []).append(Note(n.on / spb, n.dur / spb, n.pitch, n.vel))
    tracks = [sorted(tr[k], key=lambda n: (n.on, n.pitch)) for k in sorted(tr)] or [[]]
    write_notes(path, tracks, bpm=bpm, ts=ts)


# ────────────────────────────────────────────────────────────────────────────
# Sintetizador aditivo
# ────────────────────────────────────────────────────────────────────────────
TIMBRE_A = dict(amps=[1, .5, .33, .25, .2, .15, .12, .1], tau=1.2, detune=0.0)   # análisis
TIMBRE_B = dict(amps=[1, .6, .25, .35, .12, .2, .05, .1], tau=0.9, detune=6.0)   # «audio real» del test


def note_signal(on, dur, pitch, vel, timbre=TIMBRE_A, gain=1.0, sr=SR):
    """-> (muestra_inicial, señal float32)."""
    n = int((dur + REL) * sr) + 1
    t = np.arange(n, dtype=np.float32) / sr
    f0 = 440.0 * 2 ** ((pitch - 69 + timbre["detune"] / 100.0) / 12.0)
    att = np.minimum(t / 0.008, 1.0)
    rel = np.where(t > dur, np.exp(-(t - dur) / 0.03), 1.0)
    sig = np.zeros(n, np.float32)
    for h, a in enumerate(timbre["amps"], 1):
        if h * f0 > 0.45 * sr:
            break
        sig += a * np.exp(-t / (timbre["tau"] / (1 + 0.25 * (h - 1)))) * np.sin(2 * np.pi * h * f0 * t)
    sig *= att * rel * (vel / 127.0) * 0.1 * gain
    return int(round(on * sr)), sig.astype(np.float32)


def render(notes, length_s, timbre=TIMBRE_A, gain=1.0, sr=SR):
    y = np.zeros(int(length_s * sr) + 1, np.float32)
    for n in notes:
        s, sig = note_signal(n.on, n.dur, n.pitch, n.vel, timbre, gain, sr)
        e = min(len(y), s + len(sig))
        if s < e and s >= 0:
            y[s:e] += sig[: e - s]
    return y


# ────────────────────────────────────────────────────────────────────────────
# Espectro / saliencia
# ────────────────────────────────────────────────────────────────────────────
class Spec:
    def __init__(self):
        df = SR / NFFT
        k = np.arange(NFFT // 2 + 1)
        freq = np.maximum(k * df, 1e-9)
        pos = 12 * np.log2(freq / 440.0) + 69
        bidx = np.floor(pos + 0.5).astype(int) - MLO
        valid = (bidx >= 0) & (bidx < NB) & (k > 0)
        vb = np.nonzero(valid)[0]
        self.lo = vb[0]; self.hi = vb[-1] + 1
        pres, first = np.unique(bidx[vb], return_index=True)
        self.pres = pres
        self.starts = vb[first] - self.lo
        self.missing = np.array([b for b in range(NB) if b not in set(pres.tolist())], int)
        fc = 440.0 * 2 ** ((MLO + np.arange(NB) - 69) / 12.0)
        self.beyond = fc > 0.95 * SR / 2
        self.near = np.clip(np.round(fc / df).astype(int), 0, NFFT // 2)
        self.miss_ok = np.array([b for b in self.missing if not self.beyond[b]], int)
        self.c = 1.0

    def bands(self, frames):
        """frames (F,NFFT) -> maxima por banda (F,NB)."""
        M = np.abs(np.fft.rfft(frames * WIN, axis=1)).astype(np.float32)
        B = np.zeros((len(frames), NB), np.float32)
        B[:, self.pres] = np.maximum.reduceat(M[:, self.lo:self.hi], self.starts, axis=1)
        if len(self.miss_ok):
            B[:, self.miss_ok] = M[:, self.near[self.miss_ok]]
        B[:, self.beyond] = 0
        return B

    def sal_from_bands(self, B):
        L = np.log1p(B / self.c)
        L = np.maximum(L - np.median(L, axis=1, keepdims=True), 0)
        S = np.zeros((len(B), NP), np.float32)
        base = SAL_LO - MLO
        for w, o in zip(H_W, H_OFF):
            S += w * L[:, base + o: base + o + NP]
        return S

    def frames_of(self, ypad, k0, k1):
        sw = np.lib.stride_tricks.sliding_window_view(ypad, NFFT)[::HOP]
        return sw[k0:k1]

    def full(self, y):
        yp = np.pad(y, (NFFT // 2, NFFT // 2))
        nF = 1 + len(y) // HOP
        yp = np.pad(yp, (0, max(0, (nF - 1) * HOP + NFFT - len(yp))))
        return yp, nF


def calibrate_c(spec, yp, nF):
    Bs = []
    for k in range(0, nF, 400):
        Bs.append(spec.bands(spec.frames_of(yp, k, min(nF, k + 400))))
    B = np.concatenate(Bs)
    spec.c = max(1e-9, 0.01 * float(np.percentile(B, 99.5)))
    return B


def norm_sal(S, eps):
    return S / np.sqrt((S * S).sum(1, keepdims=True) + eps * eps)


class AudioFeat:
    """Saliencia del audio: S (F,NP), normalizada U, centros temporales."""

    def __init__(self, y, spec=None):
        self.spec = spec or Spec()
        self.y = y
        self.yp, self.nF = self.spec.full(y)
        B = calibrate_c(self.spec, self.yp, self.nF)
        self.B = B
        self.S = self.spec.sal_from_bands(B)
        nrm = np.sqrt((self.S ** 2).sum(1))
        self.eps = 0.15 * float(np.median(nrm[nrm > 0.2 * nrm.max()])) if (nrm > 0).any() else 1.0
        self.U = norm_sal(self.S, self.eps)
        self.t = np.arange(self.nF) * HOP / SR

    def evid(self, on, off, p, S=None):
        """Saliencia media del pitch p en [on,off]."""
        S = self.S if S is None else S
        j = p - SAL_LO
        if j < 0 or j >= NP:
            return 0.0
        k0 = int(round(on * SR / HOP)); k1 = int(round(off * SR / HOP))
        k1 = max(k1, k0 + 1); k0 = min(max(0, k0), self.nF - 1); k1 = min(k1, self.nF)
        if k1 <= k0:
            return 0.0
        return float(S[k0:k1, j].mean())


# ────────────────────────────────────────────────────────────────────────────
# Modelo de lenguaje de notas (voces)
# ────────────────────────────────────────────────────────────────────────────
def assign_voices(notes, max_leap=16, tol=0.06):
    """Voz (track, índice) de cada nota; asignación voraz por proximidad."""
    order = sorted(range(len(notes)), key=lambda i: (notes[i].on, notes[i].pitch))
    voices = {}      # track -> list of [last_pitch, last_off]
    vid = [None] * len(notes)
    for i in order:
        n = notes[i]
        vs = voices.setdefault(n.track, [])
        best, bd = None, 1e9
        for k, (lp, lo) in enumerate(vs):
            if lo <= n.on + tol and abs(n.pitch - lp) <= max_leap and abs(n.pitch - lp) < bd:
                best, bd = k, abs(n.pitch - lp)
        if best is None:
            vs.append([n.pitch, n.off]); best = len(vs) - 1
        else:
            vs[best] = [n.pitch, n.off]
        vid[i] = (n.track, best)
    return vid


class NoteLM:
    """P(intervalo | 2 intervalos previos) Witten-Bell por voz + prior de clase
    de altura relativa a la tónica. LLR frente al modelo uniforme."""

    def __init__(self, beta=1.0):
        self.m = WBModel(2, 32)
        self.pc = {"major": np.ones(12), "minor": np.ones(12)}
        self.beta = beta
        self.n = 0
        self.bias = 0.0   # LLR medio por nota del entrenamiento: una nota «normal» no gana premio

    def fit(self, note_lists):
        self.fit_raw(note_lists)
        self._bias_fit(note_lists)
        return self

    def fit_raw(self, note_lists):
        for notes in note_lists:
            if len(notes) < 8:
                continue
            tonic, mode, _ = detect_key(notes)
            for n in notes:
                self.pc[mode][(n.pitch - tonic) % 12] += 1
            vid = assign_voices(notes)
            seqs = {}
            for i in sorted(range(len(notes)), key=lambda i: (notes[i].on, notes[i].pitch)):
                seqs.setdefault(vid[i], []).append(notes[i].pitch)
            for ps in seqs.values():
                iv = [int(np.clip(b - a, -14, 14)) + 14 for a, b in zip(ps[:-1], ps[1:])]
                self.m.train(iv); self.n += len(iv)
        return self

    def _bias_fit(self, note_lists):
        self.bias = 0.0
        lists = [l for l in note_lists if len(l) >= 8]
        if len(lists) >= 4:       # sesgo medio FUERA de muestra (validación cruzada 2 pliegues)
            tot = cnt = 0.0
            for f in (0, 1):
                tr = NoteLM(self.beta); tr.fit_raw([l for i, l in enumerate(lists) if i % 2 != f])
                for i, l in enumerate(lists):
                    if i % 2 == f:
                        k = detect_key(l)[:2]
                        tot += tr.score(l, *k); cnt += len(l)
            self.bias = tot / cnt
        else:
            tot = cnt = 0.0
            for l in lists:
                tot += self.score(l, *detect_key(l)[:2]); cnt += len(l)
            self.bias = tot / cnt if cnt else 0.0
        return self

    def llr(self, q, ctx, tonic, mode):
        """ctx: últimas alturas mantenidas de la voz (≤3)."""
        p = self.pc[mode]
        key = math.log(p[(q - tonic) % 12] / p.sum()) - math.log(1 / 12)
        s = self.beta * key
        if ctx:
            iv = [int(np.clip(b - a, -14, 14)) + 14 for a, b in zip(ctx[:-1], ctx[1:])][-2:]
            cur = int(np.clip(q - ctx[-1], -14, 14)) + 14
            s += math.log(self.m.prob(iv, cur)) - math.log(1 / 32)
        return s - self.bias

    def center(self, notes, tonic, mode):
        """Ajusta el sesgo a la MEDIANA del LLR de las notas candidatas (la
        mayoría son reales): una nota típica del MIDI no gana ni pierde."""
        self.bias = 0.0
        vid = assign_voices(notes)
        seqs = {}
        for i in sorted(range(len(notes)), key=lambda i: (notes[i].on, notes[i].pitch)):
            seqs.setdefault(vid[i], []).append(notes[i].pitch)
        v = [self.llr(q, ps[max(0, i - 3):i], tonic, mode) for ps in seqs.values() for i, q in enumerate(ps)]
        self.bias = float(np.median(v)) if v else 0.0

    def score(self, notes, tonic, mode):
        """LLR total de una lista de notas (por voz, con contexto real)."""
        vid = assign_voices(notes)
        seqs = {}
        for i in sorted(range(len(notes)), key=lambda i: (notes[i].on, notes[i].pitch)):
            seqs.setdefault(vid[i], []).append(notes[i].pitch)
        tot = 0.0
        for ps in seqs.values():
            for i, q in enumerate(ps):
                tot += self.llr(q, ps[max(0, i - 3):i], tonic, mode)
        return tot


def load_corpus(patterns):
    out = []
    for pat in patterns or []:
        fs = glob.glob(os.path.join(pat, "**", "*.mid"), recursive=True) if os.path.isdir(pat) else glob.glob(pat)
        for f in sorted(fs):
            try:
                out.append(midi_to_sec(f)[0])
            except Exception as e:
                print(f"  (corpus: omitido {f}: {e})", file=sys.stderr)
    return out


def make_lm(corpus_notes, fallback_notes, beta=1.0):
    lm = NoteLM(beta)
    if corpus_notes:
        lm.fit(corpus_notes)
        src = f"corpus ({len(corpus_notes)} piezas)"
    else:
        lm.fit([fallback_notes]); src = "el propio MIDI"
    return lm, src


# ────────────────────────────────────────────────────────────────────────────
# (a) FUSE
# ────────────────────────────────────────────────────────────────────────────
def dedup_notes(notes, tol=0.06):
    out, last = [], {}
    for n in sorted(notes, key=lambda n: (n.pitch, n.on)):
        k = (n.pitch, n.track)
        if k in last and n.on - last[k].on < tol or (k in last and n.on < last[k].off - 0.5 * last[k].dur and n.on - last[k].on < 0.12):
            if n.dur > last[k].dur:
                last[k].dur = n.dur
            continue
        out.append(n); last[k] = n
    return sorted(out, key=lambda n: (n.on, n.pitch))


def calibrate_acoustic(af, notes, rng):
    """Gaussiana del fondo (intervalos sin nota candidata) y de las notas
    plausibles → (κ, τ, μ_b, σ_b, μ_f)."""
    T = af.nF * HOP / SR
    occ = {}
    for n in notes:
        occ.setdefault(n.pitch, []).append((n.on - 0.1, n.off + 0.1))
    bg = []
    tries = 0
    while len(bg) < 500 and tries < 5000:
        tries += 1
        p = int(rng.integers(45, 97)); d = float(rng.uniform(0.25, 0.9)); on = float(rng.uniform(0, max(0.1, T - d)))
        if any(a < on + d and on < b for a, b in occ.get(p, [])):
            continue
        bg.append(af.evid(on, on + d, p))
    bg = np.array(bg)
    mb = float(np.median(bg)); sb = float(1.4826 * np.median(np.abs(bg - mb)) + 1e-6)
    sb = max(sb, float(bg.std()) * 0.5, 1e-3)
    S = np.array([af.evid(n.on, n.off, n.pitch) for n in notes])
    good = S[S > mb + 2 * sb]
    mf = float(np.median(good)) if len(good) else mb + 4 * sb
    sf = float(max(1.4826 * np.median(np.abs(good - mf)), sb)) if len(good) > 3 else sb
    sig2 = 0.5 * (sb ** 2 + sf ** 2)
    kappa = (mf - mb) / sig2
    tau = 0.5 * (mf + mb)
    return kappa, tau, mb, sb, mf


def fuse(af, notes, lm, lam=0.5, beam=8, oct_pen=1.0, snap=False, dedup=True, tonic_mode=None, seed=0, verbose=False):
    rng = np.random.default_rng(seed)
    cand = dedup_notes(notes) if dedup else list(notes)
    if not cand:
        return []
    tonic, mode = tonic_mode or detect_key(cand)[:2]
    lm.center(cand, tonic, mode)
    kappa, tau, mb, sb, mf = calibrate_acoustic(af, cand, rng)
    if verbose:
        print(f"  acústica: fondo μ={mb:.2f} σ={sb:.2f}; notas μ={mf:.2f}; κ={kappa:.2f} τ={tau:.2f}")
    vid = assign_voices(cand)
    order = sorted(range(len(cand)), key=lambda i: (cand[i].on, cand[i].pitch))
    acou = lambda n, p: float(np.clip(kappa * (af.evid(n.on, n.off, p) - tau), -8, 8))
    hyps = [(0.0, {}, [])]      # (score, ctx{voz: tuple alturas}, decisiones[(i,dec)])
    for i in order:
        n = cand[i]
        opts = [("keep", n.pitch, acou(n, n.pitch))]
        if n.pitch - 12 >= SAL_LO:
            opts.append(("down", n.pitch - 12, acou(n, n.pitch - 12) - oct_pen))
        if n.pitch + 12 <= SAL_HI:
            opts.append(("up", n.pitch + 12, acou(n, n.pitch + 12) - oct_pen))
        new = {}
        for sc, ctx, dec in hyps:
            v = vid[i]
            c = ctx.get(v, ())
            # eliminar
            key = tuple(sorted(ctx.items()))
            cand_h = [(sc, ctx, dec + [(i, "drop", n.pitch)])]
            for name, q, a in opts:
                s = sc + a + lam * lm.llr(q, list(c), tonic, mode)
                c2 = dict(ctx); c2[v] = (c + (q,))[-3:]
                cand_h.append((s, c2, dec + [(i, name, q)]))
            for h in cand_h:
                k = tuple(sorted(h[1].items()))
                if k not in new or new[k][0] < h[0]:
                    new[k] = h
        hyps = sorted(new.values(), key=lambda h: -h[0])[:beam]
    best = hyps[0][2]
    out = []
    for i, d, q in best:
        if d == "drop":
            continue
        n = cand[i]
        out.append(Note(n.on, n.dur, q, n.vel, n.track, n.ch))
    if snap:
        out = snap_onsets(af, out)
    return sorted(out, key=lambda n: (n.on, n.pitch))


def snap_onsets(af, notes, rng_s=0.16, step=0.01, w=0.2, margin=0.15):
    out = []
    for n in notes:
        j = n.pitch - SAL_LO
        if j < 0 or j >= NP:
            out.append(n); continue
        e = af.S[:, j]
        def at(a, b):
            tt = np.linspace(a, b, 8)
            return float(np.interp(tt, af.t, e).mean())
        best, bs = 0.0, -1e9
        emax = float(e.max()) + 1e-9
        s0 = at(n.on, n.on + w) - at(max(0, n.on - w), n.on)
        for d in np.arange(-rng_s, rng_s + 1e-9, step):
            o = n.on + d
            if o < 0:
                continue
            sc = at(o, o + w) - at(max(0, o - w), o)
            if sc > bs:
                bs, best = sc, d
        if bs < s0 + margin * emax:
            best = 0.0
        out.append(Note(max(0.0, n.on + best), n.dur, n.pitch, n.vel, n.track, n.ch))
    return out


# ────────────────────────────────────────────────────────────────────────────
# (b) SYNTH-REFINE
# ────────────────────────────────────────────────────────────────────────────
class Refiner:
    def __init__(self, af, notes, lm, lam, tonic_mode=None, timbre=TIMBRE_A, verbose=False):
        self.af, self.lm, self.lam, self.timbre, self.verbose = af, lm, lam, timbre, verbose
        self.spec = af.spec
        self.notes = [Note(n.on, n.dur, n.pitch, n.vel, n.track, n.ch) for n in notes]
        self.tonic, self.mode = tonic_mode or detect_key(self.notes)[:2]
        lm.center(self.notes, self.tonic, self.mode)
        self.T = len(af.y) / SR
        # ganancia: iguala el nivel p99.5 de bandas
        self.gain = 1.0
        y0 = render(self.notes, self.T, timbre, 1.0)
        yp, nF = self.spec.full(y0)
        B = np.concatenate([self.spec.bands(self.spec.frames_of(yp, k, min(nF, k + 400))) for k in range(0, nF, 400)])
        ra = float(np.percentile(af.B, 99.5)); rr = float(np.percentile(B, 99.5))
        self.gain = ra / max(rr, 1e-9)
        y = render(self.notes, self.T, timbre, self.gain)
        self.yp, nF = self.spec.full(y)
        self.nF = af.nF
        self.yp = np.pad(self.yp, (0, max(0, (self.nF - 1) * HOP + NFFT - len(self.yp))))
        S = self.spec.sal_from_bands(np.concatenate(
            [self.spec.bands(self.spec.frames_of(self.yp, k, min(self.nF, k + 400))) for k in range(0, self.nF, 400)]))
        self.Ur = norm_sal(S, af.eps)
        self.fc = ((af.U - self.Ur) ** 2).sum(1)
        self.J = float(self.fc.sum())
        self.lm_cache = {}

    # --- LM
    def lm_total(self, notes):
        return self.lm.score(notes, self.tonic, self.mode) if self.lam else 0.0

    # --- cambios locales
    def _local(self, old, new):
        spans = []
        for n in (old, new):
            if n is not None:
                spans.append((n.on, n.off + REL))
        s0 = max(0, int(min(a for a, _ in spans) * SR)); s1 = int(max(b for _, b in spans) * SR) + 2
        k0 = max(0, (s0 - NFFT // 2) // HOP); k1 = min(self.nF, (s1 + NFFT // 2) // HOP + 2)
        if k1 <= k0:
            return None
        a = k0 * HOP; b = (k1 - 1) * HOP + NFFT
        seg = self.yp[a:b].copy()
        for n, sgn in ((old, -1.0), (new, 1.0)):
            if n is None:
                continue
            st, sig = note_signal(n.on, n.dur, n.pitch, n.vel, self.timbre, self.gain)
            st += NFFT // 2 - a
            lo, hi = max(0, st), min(len(seg), st + len(sig))
            if hi > lo:
                seg[lo:hi] += sgn * sig[lo - st: hi - st]
        fr = np.lib.stride_tricks.sliding_window_view(seg, NFFT)[::HOP][: k1 - k0]
        S = self.spec.sal_from_bands(self.spec.bands(fr))
        Ur = norm_sal(S, self.af.eps)
        fc = ((self.af.U[k0:k1] - Ur) ** 2).sum(1)
        dJ = float(fc.sum() - self.fc[k0:k1].sum())
        return dJ, (k0, k1, a, b, seg, Ur, fc)

    def try_change(self, idx, new):
        """idx: índice en self.notes (o None para insertar); new: Note o None
        (borrar). -> (ΔE, payload)."""
        old = self.notes[idx] if idx is not None else None
        r = self._local(old, new)
        if r is None:
            return 1e9, None
        dJ, pay = r
        dL = 0.0
        if self.lam:
            tr = (old or new).track
            before = [n for n in self.notes if n.track == tr]
            after = [n for n in before if n is not old] + ([new] if new is not None else [])
            if old is not None and (new is None or new.pitch == old.pitch):
                dL = 0.0     # borrar/mover/alargar se decide solo por fidelidad (el LM, con
                             # reasignación de voces, es demasiado ruidoso para eso)
            else:
                dL = self.lm_total(after) - self.lm_total(before)
        return dJ - self.lam * dL, (pay, dJ)

    def apply(self, idx, new, payload):
        (k0, k1, a, b, seg, Ur, fc), dJ = payload
        self.yp[a:b] = seg
        self.Ur[k0:k1] = Ur
        self.fc[k0:k1] = fc
        self.J += dJ
        if idx is None:
            self.notes.append(new)
        elif new is None:
            self.notes.pop(idx)
        else:
            self.notes[idx] = new

    def proposals(self, n):
        P = []
        P.append(None)
        for d in (-1, 1, -12, 12):
            q = n.pitch + d
            if SAL_LO <= q <= SAL_HI:
                P.append(Note(n.on, n.dur, q, n.vel, n.track, n.ch))
        for d in (-0.12, -0.08, -0.04, 0.04, 0.08, 0.12):
            if n.on + d >= 0:
                P.append(Note(n.on + d, n.dur, n.pitch, n.vel, n.track, n.ch))
        for f in (0.7, 1.4):
            P.append(Note(n.on, max(0.1, n.dur * f), n.pitch, n.vel, n.track, n.ch))
        return P

    def sweep(self, tol=1e-6):
        acc = 0
        order = sorted(range(len(self.notes)), key=lambda i: self.notes[i].on)
        ids = [id(self.notes[i]) for i in order]
        for nid in ids:
            idx = next((i for i, n in enumerate(self.notes) if id(n) == nid), None)
            if idx is None:
                continue
            n = self.notes[idx]
            best = (-tol, None, None)
            for p in self.proposals(n):
                dE, pay = self.try_change(idx, p)
                if pay is not None and dE < best[0]:
                    best = (dE, p, pay)
            if best[2] is not None:
                self.apply(idx, best[1], best[2]); acc += 1
        return acc

    def insertions(self, max_try=40, thr=0.15, min_frames=4):
        R = self.af.U - self.Ur
        k = np.ones(3) / 3
        Rs = np.apply_along_axis(lambda c: np.convolve(c, k, "same"), 0, R)
        cands = []
        for j in range(NP):
            m = Rs[:, j] > thr
            d = np.diff(np.concatenate([[0], m.astype(int), [0]]))
            for s, e in zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]):
                if e - s >= min_frames:
                    cands.append((float(Rs[s:e, j].sum()), SAL_LO + j, s, e))
        cands.sort(reverse=True)
        acc = 0
        tr_med = {}
        for n in self.notes:
            tr_med.setdefault(n.track, []).append(n.pitch)
        tracks = sorted(tr_med, key=lambda t: np.median(tr_med[t])) if tr_med else [0]
        for w, p, s, e in cands[:max_try]:
            tr = min(tr_med, key=lambda t: abs(np.median(tr_med[t]) - p)) if tr_med else 0
            on = max(0.0, s * HOP / SR - 0.02); dur = max(0.15, (e - s) * HOP / SR)
            new = Note(on, dur, p, 80, tr, 0)
            dE, pay = self.try_change(None, new)
            if pay is not None and dE < -1e-6:
                self.apply(None, new, pay); acc += 1
        return acc

    def run(self, sweeps=2, insert=True):
        J0 = self.J
        for s in range(sweeps):
            a = self.sweep()
            b = self.insertions() if insert else 0
            if self.verbose:
                print(f"  barrido {s + 1}: {a} cambios, {b} inserciones; J={self.J:.1f} (inicial {J0:.1f})")
            if a + b == 0:
                break
        return sorted(self.notes, key=lambda n: (n.on, n.pitch))


def fidelity(af, notes, timbre=TIMBRE_A):
    """Métricas de fidelidad audio↔MIDI renderizado (independientes de timbre)."""
    r = Refiner(af, notes, NoteLM(), 0.0, timbre=timbre)
    cos = (af.U * r.Ur).sum(1) / np.maximum(1e-9, np.linalg.norm(af.U, axis=1) * np.linalg.norm(r.Ur, axis=1))
    act = np.linalg.norm(af.U, axis=1) > 0.5
    def chroma(S):
        c = np.zeros((len(S), 12), np.float32)
        for j in range(NP):
            c[:, (SAL_LO + j) % 12] += S[:, j]
        return c
    Ca, Cr = chroma(af.S), chroma(r.Ur * 0 + norm_sal(af.S, 1e-9) * 0)  # placeholder, se recalcula abajo
    # croma del render: reconstruir saliencia sin normalizar
    Sr = r.Ur * np.sqrt((af.S ** 2).sum(1, keepdims=True) + af.eps ** 2)
    Cr = chroma(Sr)
    cc = (Ca * Cr).sum(1) / np.maximum(1e-9, np.linalg.norm(Ca, axis=1) * np.linalg.norm(Cr, axis=1))
    return dict(coste_medio=r.J / af.nF, coseno_saliencia=float(cos[act].mean()) if act.any() else 0.0,
                coseno_croma=float(cc[act].mean()) if act.any() else 0.0, frames_activos=int(act.sum()))


# ────────────────────────────────────────────────────────────────────────────
# Métricas de notas y datos sintéticos
# ────────────────────────────────────────────────────────────────────────────
def prf(ref, est, tol=0.05):
    used = set(); tp = 0
    est_s = sorted(range(len(est)), key=lambda i: est[i].on)
    for r in sorted(ref, key=lambda n: n.on):
        best, bd = None, 1e9
        for i in est_s:
            if i in used or est[i].pitch != r.pitch:
                continue
            d = abs(est[i].on - r.on)
            if d <= tol and d < bd:
                best, bd = i, d
        if best is not None:
            used.add(best); tp += 1
    p = tp / max(1, len(est)); r_ = tp / max(1, len(ref))
    f = 2 * p * r_ / max(1e-9, p + r_)
    return p, r_, f


def gen_piece(seed, bars=16, bpm=120.0):
    rng = np.random.default_rng(seed)
    spb = 60.0 / bpm
    scale = [0, 2, 4, 5, 7, 9, 11] if rng.random() < 0.65 else [0, 2, 3, 5, 7, 8, 10]
    tonic = 60 + int(rng.integers(-3, 4))
    def pat(n):
        while True:
            c = []; rem = 8
            while rem > 0:
                x = int(rng.integers(1, 5)); x = min(x, rem); c.append(x); rem -= x
            if len(c) == n:
                return [x * 0.5 for x in c]
    mot = {}
    deg = 7 + int(rng.integers(0, 3))
    for L in "ABCD":
        n = int(rng.integers(3, 7)); ds = []
        for _ in range(n):
            deg = int(np.clip(deg + int(rng.choice([-2, -1, -1, 0, 1, 1, 2])), 4, 11)); ds.append(deg)
        mot[L] = (ds, pat(n))
    form = ("AABA" "CABD") * 2
    pitch = lambda d: tonic + 12 * (d // 7) + scale[d % 7] - 12 + 12
    mel, ch, bs = [], [], []
    prog = [0, 5, 3, 4]
    for b in range(bars):
        ds, du = mot[form[b % len(form)]]
        t = b * 4 * spb
        for d, x in zip(ds, du):
            mel.append(Note(t, x * spb * 0.95, pitch(d), 90, 0)); t += x * spb
        r = prog[b % 4]
        root = tonic - 12 + scale[r]
        third = root + (scale[(r + 2) % 7] - scale[r]) % 12
        fifth = root + (scale[(r + 4) % 7] - scale[r]) % 12
        for half in range(2):
            for q in (root, third, fifth):
                ch.append(Note((b * 4 + half * 2) * spb, 1.9 * spb, q, 65, 1))
        bq = root - 12
        while bq < 43:
            bq += 12
        while bq > 55:
            bq -= 12
        for half in range(2):
            bs.append(Note((b * 4 + half * 2) * spb, 1.9 * spb, bq, 80, 2))
    return mel + ch + bs, bars * 4 * spb


def corrupt(notes, rng, T, p_miss=0.10, p_oct=0.10, p_shift=0.15, p_dup=0.08, p_fp=0.15):
    out = []
    for n in notes:
        if rng.random() < p_miss:
            continue
        on, pitch = n.on, n.pitch
        if n.track in (0, 1) and rng.random() < p_oct:
            pitch += 12
        if rng.random() < p_shift:
            on = max(0.0, on + rng.choice([-1, 1]) * rng.uniform(0.07, 0.15))
        out.append(Note(on, n.dur, pitch, n.vel, n.track, n.ch))
        if rng.random() < p_dup:
            out.append(Note(on + rng.uniform(0, 0.03), n.dur, pitch, n.vel, n.track, n.ch))
    for _ in range(int(p_fp * len(notes))):
        out.append(Note(float(rng.uniform(0, T - 0.6)), float(rng.uniform(0.25, 0.8)),
                        int(rng.integers(48, 89)), 70, int(rng.integers(0, 2)), 0))
    return sorted(out, key=lambda n: (n.on, n.pitch))


def make_audio(notes, T, seed, snr_db=25.0):
    rng = np.random.default_rng(seed)
    y = render(notes, T + 0.5, TIMBRE_B, 1.0)
    pw = float(np.mean(y ** 2))
    y = y + rng.normal(0, math.sqrt(pw / 10 ** (snr_db / 10)), len(y)).astype(np.float32)
    return y[: int(T * SR)]


# ────────────────────────────────────────────────────────────────────────────
# CLI
# ────────────────────────────────────────────────────────────────────────────
def _load(args):
    y = read_wav(args.audio)
    notes, bpm, ts, tpb = midi_to_sec(args.midi)
    return y, notes, bpm, ts


def _lm(args, notes):
    corpus = load_corpus(args.lm_corpus)
    lm, src = make_lm(corpus, notes, args.beta)
    print(f"LM entrenado con {src}; λ={args.lam}")
    return lm


def cmd_fuse(args):
    y, notes, bpm, ts = _load(args)
    af = AudioFeat(y)
    lm = _lm(args, notes)
    out = fuse(af, notes, lm, args.lam, args.beam, args.octave_penalty, args.snap, not args.no_dedup, verbose=True)
    print(f"notas: {len(notes)} → {len(out)}")
    sec_to_midi(args.output, out, bpm, ts, src=args.midi)
    print(f"→ {args.output}")
    return 0


def cmd_refine(args):
    y, notes, bpm, ts = _load(args)
    af = AudioFeat(y)
    lm = _lm(args, notes)
    t0 = time.time()
    r = Refiner(af, notes, lm, args.lam, verbose=True)
    out = r.run(args.sweeps, not args.no_insert)
    print(f"notas: {len(notes)} → {len(out)} ({time.time() - t0:.0f}s)")
    sec_to_midi(args.output, out, bpm, ts, src=args.midi)
    print(f"→ {args.output}")
    return 0


def cmd_score(args):
    y, notes, bpm, ts = _load(args)
    af = AudioFeat(y)
    f = fidelity(af, notes)
    print(f"Fidelidad audio ↔ MIDI renderizado ({len(notes)} notas, {f['frames_activos']} fotogramas activos):")
    print(f"  coseno de saliencia medio : {f['coseno_saliencia']:.4f}")
    print(f"  coseno de croma medio     : {f['coseno_croma']:.4f}")
    print(f"  coste medio por fotograma : {f['coste_medio']:.4f}  (0 = idéntico)")
    return 0


def cmd_selftest(args):
    import tempfile
    fails = []
    def check(c, m):
        print(("  OK   " if c else "  FALLA ") + m)
        if not c:
            fails.append(m)

    print("1) Síntesis y saliencia con verdad conocida")
    y = render([Note(0.2, 1.0, 69, 100)], 1.5)
    sp = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    fpk = np.argmax(sp) * SR / len(y)
    check(abs(fpk - 440) < 2, f"nota LA4 renderizada: pico en {fpk:.1f} Hz (esperado 440)")
    af0 = AudioFeat(render([Note(0.2, 1.0, 69, 100), Note(0.2, 1.0, 76, 100)], 1.5, TIMBRE_B))
    S = [af0.evid(0.3, 1.1, p) for p in range(SAL_LO, SAL_HI + 1)]
    top = sorted(range(len(S)), key=lambda i: -S[i])[:2]
    check({SAL_LO + t for t in top} == {69, 76} or SAL_LO + top[0] in (69, 76),
          f"saliencia máxima en pitches {[SAL_LO + t for t in top]} (esperado 69 y 76)")
    af1 = AudioFeat(render([Note(0.2, 1.0, 69, 100)], 1.5, TIMBRE_B))
    check(af1.evid(0.3, 1.1, 69) > 1.5 * af1.evid(0.3, 1.1, 57), "saliencia(69) > 1,5·saliencia(57) (subarmónico, octava inferior sin nota)")

    print("2) Pieza sintética + audio (timbre distinto del de análisis, SNR 25 dB)")
    notes_true, T = gen_piece(100)
    audio = make_audio(notes_true, T, 7)
    with tempfile.TemporaryDirectory() as td:
        wp, mp, cp = (os.path.join(td, x) for x in ("a.wav", "t.mid", "c.mid"))
        write_wav(wp, audio)
        y = read_wav(wp)
        check(len(y) == len(audio) and np.abs(y - audio / max(1.0, float(np.abs(audio).max()))).max() < 1e-3,
              f"WAV ida y vuelta ({len(y)} muestras)")
        sec_to_midi(mp, notes_true, 120.0)
        rt, bpm, _, _ = midi_to_sec(mp)
        check(prf(notes_true, rt)[2] > 0.99, "MIDI ida y vuelta (F1 vs verdad > 0.99)")
        rng = np.random.default_rng(3)
        bad = corrupt(notes_true, rng, T)
        sec_to_midi(cp, bad, 120.0)
        bad_rt = midi_to_sec(cp)[0]
        af = AudioFeat(y)
        corpus = [gen_piece(s)[0] for s in (201, 202, 203, 204, 205, 206)]
        lm_c, _ = make_lm(corpus, bad_rt)
        lm_s, _ = make_lm([], bad_rt)
        L = args.lam
        rows = []
        def rec(name, notes_, t0=None):
            p, r, f = prf(notes_true, notes_)
            rows.append((name, len(notes_), p, r, f, time.time() - t0 if t0 else 0))
        rec("MIDI corrupto (antes)", bad_rt)
        rec("solo fusión de duplicados", dedup_notes(bad_rt))
        t0 = time.time(); fa = fuse(af, bad_rt, lm_c, 0.0); rec("fuse  λ=0 (solo acústica)", fa, t0)
        t0 = time.time(); fb = fuse(af, bad_rt, lm_c, L); rec("fuse  λ=L LM corpus", fb, t0)
        t0 = time.time(); fs_ = fuse(af, bad_rt, lm_s, L); rec("fuse  λ=L LM propio MIDI", fs_, t0)
        t0 = time.time(); fc = fuse(af, bad_rt, lm_c, L, snap=True); rec("fuse  λ=L LM corpus +snap", fc, t0)
        fscores = {r[0]: r for r in rows}
        t0 = time.time()
        r0 = Refiner(af, bad_rt, lm_c, 0.0).run(2); rec("synth-refine λ=0 (sin LM)", r0, t0)
        t0 = time.time()
        r1 = Refiner(af, bad_rt, lm_c, 0.3).run(2); rec("synth-refine λ=0.3 LM corpus", r1, t0)
        t0 = time.time()
        pf = Refiner(af, fc, lm_c, 0.0).run(2); rec("fuse(+snap) → synth-refine λ=0", pf, t0)
        print(f"\n  {'configuración':<34}{'notas':>6}{'prec':>7}{'recall':>8}{'F1':>7}{'s':>6}")
        print(f"  (verdad: {len(notes_true)} notas; onset ±50 ms, pitch exacto)")
        for nme, n_, p, r, f, dt in rows:
            print(f"  {nme:<34}{n_:>6}{p:>7.3f}{r:>8.3f}{f:>7.3f}{dt:>6.0f}")
        fid = {nm: fidelity(af, ns_) for nm, ns_ in (("verdad", notes_true), ("corrupto", bad_rt), ("fuse", fc), ("synth-refine", r0), ("fuse→refine", pf))}
        print("\n  fidelidad audio↔render (coseno de saliencia medio / coste medio):")
        for k, v in fid.items():
            print(f"    {k:<14}{v['coseno_saliencia']:.4f}  /  {v['coste_medio']:.4f}")
        F = {r[0]: r[4] for r in rows}
        f_before = F["MIDI corrupto (antes)"]
        check(F["fuse  λ=L LM corpus +snap"] > f_before + 0.05, f"fuse mejora F1: {f_before:.3f} → {F['fuse  λ=L LM corpus +snap']:.3f}")
        check(F["synth-refine λ=0 (sin LM)"] > f_before + 0.05,
              f"synth-refine mejora F1: {f_before:.3f} → {F['synth-refine λ=0 (sin LM)']:.3f}")
        check(F["fuse(+snap) → synth-refine λ=0"] > F["fuse  λ=L LM corpus +snap"],
              f"fuse+snap → synth-refine ({F['fuse(+snap) → synth-refine λ=0']:.3f}) mejora a fuse+snap solo ({F['fuse  λ=L LM corpus +snap']:.3f})")
        check(fid["synth-refine"]["coste_medio"] < fid["corrupto"]["coste_medio"], "synth-refine baja el coste de fidelidad")
        check(fid["verdad"]["coste_medio"] < fid["corrupto"]["coste_medio"], "la fidelidad distingue verdad de corrupto")
        d_lm = F["fuse  λ=L LM corpus"] - F["fuse  λ=0 (solo acústica)"]
        print(f"  aporte del LM en fuse (F1 λ=L − λ=0, sin snap): {d_lm:+.3f}   (LM propio: {F['fuse  λ=L LM propio MIDI'] - F['fuse  λ=0 (solo acústica)']:+.3f})")
        d_lm2 = F["synth-refine λ=0.3 LM corpus"] - F["synth-refine λ=0 (sin LM)"]
        print(f"  aporte del LM en synth-refine (F1 λ=0.3 − λ=0): {d_lm2:+.3f}  (resultado negativo conocido: ver limitaciones)")
        print("\n  Aporte del LM en fuse según ruido (media de 3 piezas distintas, semillas 100-102, sin snap):")
        print(f"  {'SNR':>8}{'antes':>8}{'λ=0':>8}{f'λ={L:g}':>8}{'Δ LM':>8}")
        deltas = {}
        for snr in (25, 0, -6):
            acc = {"b": [], "0": [], "L": []}
            for sd in (100, 101, 102):
                nt_, T_ = gen_piece(sd); a_ = AudioFeat(make_audio(nt_, T_, sd, snr))
                b_ = corrupt(nt_, np.random.default_rng(sd), T_)
                l_, _ = make_lm(corpus, b_)
                acc["b"].append(prf(nt_, b_)[2]); acc["0"].append(prf(nt_, fuse(a_, b_, l_, 0.0))[2])
                acc["L"].append(prf(nt_, fuse(a_, b_, l_, L))[2])
            m_ = {k: float(np.mean(v)) for k, v in acc.items()}
            deltas[snr] = m_["L"] - m_["0"]
            print(f"  {snr:>6}dB{m_['b']:>8.3f}{m_['0']:>8.3f}{m_['L']:>8.3f}{deltas[snr]:>+8.3f}")
        print("  → Δ LM dentro del ruido (±0,02, signo inconsistente): NO se puede afirmar que el LM aporte en este banco.")
        check(max(abs(v) for v in deltas.values()) < 0.05, "el LM no degrada fuse de forma apreciable (|Δ F1| < 0,05)")
        # CLI de extremo a extremo
        outp = os.path.join(td, "o.mid")
        cdir = os.path.join(td, "corp"); os.makedirs(cdir)
        for i, c in enumerate(corpus[:3]):
            sec_to_midi(os.path.join(cdir, f"{i}.mid"), c, 120.0)
        rc = main(["fuse", wp, cp, "-o", outp, "--lm-corpus", cdir, "--snap"])
        f_cli = prf(notes_true, midi_to_sec(outp)[0])[2]
        check(rc == 0 and f_cli > f_before + 0.05, f"CLI fuse extremo a extremo: F1 {f_before:.3f} → {f_cli:.3f}")
        rc = main(["score", wp, mp])
        check(rc == 0, "CLI score")
    print("RESULTADO:", "OK" if not fails else f"{len(fails)} FALLO(S)")
    return 1 if fails else 0


def build_parser():
    ap = argparse.ArgumentParser(prog="transcription_fusion.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    def common(p, out=True):
        p.add_argument("audio"); p.add_argument("midi")
        if out:
            p.add_argument("-o", "--output", required=True)
            p.add_argument("--lm-corpus", nargs="+", default=None, help="MIDIs/carpetas para entrenar el LM")
            p.add_argument("--lam", type=float, default=0.5, help="peso λ del LM (0 = solo acústica)")
            p.add_argument("--beta", type=float, default=1.0, help="peso del prior de tonalidad dentro del LM")
    p = sub.add_parser("fuse", help="fusión acústica + LM (beam/Viterbi)")
    common(p); p.add_argument("--beam", type=int, default=8)
    p.add_argument("--octave-penalty", type=float, default=1.0)
    p.add_argument("--snap", action="store_true", help="reajusta ataques por contraste de saliencia")
    p.add_argument("--no-dedup", action="store_true"); p.set_defaults(func=cmd_fuse)
    p = sub.add_parser("synth-refine", help="análisis por síntesis con búsqueda local")
    common(p); p.set_defaults(lam=0.0); p.add_argument("--sweeps", type=int, default=2)
    p.add_argument("--no-insert", action="store_true"); p.set_defaults(func=cmd_refine, lam=0.0)
    p = sub.add_parser("score", help="fidelidad audio↔MIDI"); common(p, out=False); p.set_defaults(func=cmd_score)
    p = sub.add_parser("selftest", help="verificación con verdad conocida")
    p.add_argument("--lam", type=float, default=0.5, help="λ del LM para fuse en el selftest"); p.set_defaults(func=cmd_selftest)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
