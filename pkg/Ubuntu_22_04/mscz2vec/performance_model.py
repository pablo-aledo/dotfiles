#!/usr/bin/env python3
"""
performance_model.py — Performance Model: expresividad APRENDIDA de pares
partitura↔interpretación (velocidad, micro-timing, articulación)
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
performer, phrase_breathing, expressive_injector y tempo_designer aplican reglas
tipo KTH fijadas a mano (rubato en arco, melodía 15 ms adelantada, jitter
aleatorio). Las reglas son un buen punto de partida, pero no se adaptan a un
intérprete, estilo o instrumento, y el «jitter humano» es ruido sin estructura.
Aquí la expresividad es una función APRENDIDA:
    desviación(nota) = f(rasgos de la PARTITURA en esa nota)
  [1] ALINEACIÓN  nota a nota (k-ésima aparición de cada altura) + regresión
                  lineal para quitar tempo global y desfase.
  [2] OBJETIVOS   Δvelocidad (respecto a la media), Δataque (pulsos, tras
                  quitar tempo global) y log-razón de duración (articulación).
  [3] RASGOS      fuerza métrica, voz superior/inferior, pico melódico,
                  posición en la frase (polinomio + final de frase), tamaño del
                  acorde, altura, duración, intervalo siguiente.
  [4] MODELO      regresión ridge estandarizada por objetivo + desviación
                  residual (para muestrear variación con estructura:
                  --jitter escala ese residuo, no un ruido uniforme).
Funciona con cualquier fuente de interpretaciones (MIDI grabado en teclado,
salidas de pitch_transcriber/dettato alineadas con midi_align, etc.).
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  train     pares.txt -o modelo.json     (una línea por pieza: «partitura.mid interpretación.mid»)
  evaluate  pares.txt -m modelo.json     R² y correlación por objetivo en piezas NUEVAS
  apply     partitura.mid -m modelo.json -o salida.mid [--strength 1.0] [--jitter 0.0] [--seed N]
  selftest
Salida: rc 0 ok · 1 error. Límites: máx. desplazamiento de ataque ±0.25 pulsos.
"""
import argparse, json, math, os, random, sys
import numpy as np
from mu_core import read_notes, write_notes, skyline, lowline, Note, die

FEATS = ["bias", "fuerza", "top", "bottom", "pitch", "pico", "acorde", "pos", "pos2", "pos3",
         "fin1", "fin2", "fin_decay", "dur", "salto_arr", "salto_abs", "contratiempo"]
MAXSHIFT = 0.25

def phrases_of(mel, bb):
    """Frases por huecos ≥1 pulso; las muy largas se parten cada 4 compases."""
    if not mel: return []
    ph, cur = [], [mel[0]]
    for a, b in zip(mel[:-1], mel[1:]):
        if b.on - a.off >= 1.0 or int(b.on // (4 * bb)) != int(a.on // (4 * bb)): ph.append(cur); cur = []
        cur.append(b)
    ph.append(cur); return [(p[0].on, p[-1].off, p) for p in ph]

def strength(on, bb):
    x = on % bb
    if x < 1e-3: return 1.0
    if abs(x - bb / 2) < 1e-3: return 0.6
    if abs(x - round(x)) < 1e-3: return 0.35
    if abs(x * 2 - round(x * 2)) < 1e-3: return 0.15
    return 0.05

def note_features(info, notes):
    bb = info["bar_beats"]; top = {id(n) for n in skyline(notes)}; bot = {id(n) for n in lowline(notes)}
    mel = skyline(notes); phr = phrases_of(mel, bb); idx = {id(n): i for i, n in enumerate(mel)}
    simul = {}
    for n in notes: simul[round(n.on, 3)] = simul.get(round(n.on, 3), 0) + 1
    F = np.zeros((len(notes), len(FEATS)))
    for i, n in enumerate(notes):
        p0, p1, pn = next(((a, b, p) for a, b, p in phr if a - 1e-6 <= n.on < b + 1e-6), (n.on, n.on + 1, [n]))
        pos = (n.on - p0) / max(p1 - p0, 1e-6); c = pos - 0.5
        j = idx.get(id(n)); nxt = mel[j + 1] if j is not None and j + 1 < len(mel) else None
        left = [m for m in pn if m.on > n.on - 1e-6]; k = len(left)  # notas restantes en la frase (incl. esta)
        peak = 0.0
        if j is not None and 0 < j < len(mel) - 1: peak = float(mel[j].pitch > mel[j - 1].pitch and mel[j].pitch >= mel[j + 1].pitch)
        F[i] = [1, strength(n.on, bb), id(n) in top, id(n) in bot, (n.pitch - 60) / 24, peak, simul[round(n.on, 3)] / 4,
                c, c * c, c ** 3, float(k == 1 and id(n) in top), float(k == 2 and id(n) in top), math.exp(-(k - 1) / 2.0) if id(n) in top else 0.0,
                min(n.dur / 2, 1.0), float(nxt is not None and nxt.pitch > n.pitch) if id(n) in top else 0.0,
                abs(nxt.pitch - n.pitch) / 12 if nxt is not None else 0.0, float(strength(n.on, bb) < 0.2)]
    return F

def align(sinfo, pinfo):
    """-> lista (nota_partitura, nota_interpretación) emparejadas por k-ésima aparición de altura."""
    sp, pp = {}, {}
    for n in sinfo["notes"]: sp.setdefault(n.pitch, []).append(n)
    for n in pinfo["notes"]: pp.setdefault(n.pitch, []).append(n)
    pairs = []
    for p, sl in sp.items():
        pl = pp.get(p, [])
        if len(pl) != len(sl): continue
        pairs += list(zip(sorted(sl, key=lambda n: n.on), sorted(pl, key=lambda n: n.on)))
    return pairs

def targets(pairs):
    s_on = np.array([a.on for a, _ in pairs]); p_on = np.array([b.on for _, b in pairs])
    A = np.vstack([s_on, np.ones_like(s_on)]).T; (sl, ic), *_ = np.linalg.lstsq(A, p_on, rcond=None)
    dt = (p_on - ic) / sl - s_on
    vel = np.array([b.vel for _, b in pairs], float); vel -= vel.mean()
    dr = np.log(np.array([max(b.dur, 1e-3) / max(sl * a.dur, 1e-3) for a, b in pairs]))
    return dict(vel=vel, dt=np.clip(dt, -MAXSHIFT, MAXSHIFT), dr=np.clip(dr, -1.0, 0.7))

def read_pairs(path):
    out = []
    base = os.path.dirname(os.path.abspath(path))
    for l in open(path, encoding="utf-8"):
        l = l.split("#")[0].split()
        if len(l) == 2: out.append(tuple(x if os.path.isabs(x) else os.path.join(base, x) for x in l))
    return out

def dataset(pairs_file, min_match=0.8):
    X, Y, used = [], {"vel": [], "dt": [], "dr": []}, 0
    for s, p in read_pairs(pairs_file):
        si, pi = read_notes(s), read_notes(p); pr = align(si, pi)
        if len(pr) < min_match * len(si["notes"]): print(f"aviso: {os.path.basename(s)} alineada al {len(pr)/max(1,len(si['notes'])):.0%}, omitida", file=sys.stderr); continue
        sn = [a for a, _ in pr]; F = note_features(si, sn); T = targets(pr)
        X.append(F); [Y[k].append(T[k]) for k in Y]; used += 1
    if not X: die("ningún par utilizable")
    return np.vstack(X), {k: np.concatenate(v) for k, v in Y.items()}, used

def ridge(X, y, lam=3.0):
    mu, sd = X.mean(0), X.std(0); sd[sd < 1e-9] = 1; sd[0] = 1; mu[0] = 0
    Z = (X - mu) / sd; I = np.eye(Z.shape[1]); I[0, 0] = 0
    w = np.linalg.solve(Z.T @ Z + lam * I, Z.T @ y)
    return dict(w=w.tolist(), mu=mu.tolist(), sd=sd.tolist(), resid=float(np.std(y - Z @ w)))

def predict(m, X):
    return ((X - np.array(m["mu"])) / np.array(m["sd"])) @ np.array(m["w"])

def cmd_train(a):
    X, Y, used = dataset(a.pairs)
    model = dict(feats=FEATS, n_pieces=used, n_notes=len(X), **{k: ridge(X, y, a.ridge) for k, y in Y.items()})
    json.dump(model, open(a.output, "w"), indent=1)
    print(f"entrenado con {used} piezas / {len(X)} notas → {a.output}")
    for k in ("vel", "dt", "dr"):
        top = sorted(zip(FEATS, model[k]["w"]), key=lambda kv: -abs(kv[1]))[:3]
        print(f"  {k}: residuo {model[k]['resid']:.3f} · rasgos principales " + ", ".join(f"{n} {v:+.2f}" for n, v in top))
    return 0

def cmd_eval(a):
    m = json.load(open(a.model)); X, Y, used = dataset(a.pairs); ok = True
    print(f"{used} piezas, {len(X)} notas")
    for k in ("vel", "dt", "dr"):
        p = predict(m[k], X); y = Y[k]; r = float(np.corrcoef(p, y)[0, 1]) if p.std() > 0 and y.std() > 0 else 0.0
        r2 = 1 - np.var(y - p) / max(np.var(y), 1e-12); print(f"  {k}: correlación {r:.2f} · R² {r2:.2f}")
    return 0

def perform(info, model, strength=1.0, jitter=0.0, seed=0):
    rnd = np.random.RandomState(seed); notes = info["notes"]; F = note_features(info, notes)
    dv = predict(model["vel"], F); dt = predict(model["dt"], F); dr = predict(model["dr"], F)
    if jitter: dv += rnd.randn(len(F)) * model["vel"]["resid"] * jitter; dt += rnd.randn(len(F)) * model["dt"]["resid"] * jitter
    out = []
    for n, v, t, r in zip(notes, dv, dt, dr):
        t = float(np.clip(t * strength, -MAXSHIFT, MAXSHIFT)); on = max(0.0, n.on + t)
        dur = max(0.05, n.dur * math.exp(float(np.clip(r * strength, -1.0, 0.7))))
        out.append(Note(on, dur, n.pitch, int(max(1, min(127, 64 + (n.vel - 64) + v * strength))), n.track, n.ch))
    return out

def cmd_apply(a):
    info = read_notes(a.midi); m = json.load(open(a.model)); out = perform(info, m, a.strength, a.jitter, a.seed)
    tracks = sorted({n.track for n in out}); write_notes(a.output, [[n for n in out if n.track == t] for t in tracks],
                                                      bpm=info["bpm"], ts=info["ts"], names=[info["names"].get(t, f"pista {t}") for t in tracks])
    print(f"{len(out)} notas → {a.output} (strength {a.strength}, jitter {a.jitter})"); return 0

def _synth_piece(seed, tmp, bars=16):
    r = random.Random(seed); sc, pf = [], []
    scale = [0, 2, 4, 5, 7, 9, 11]; deg = 0; t = 0.0
    phr_len = 16.0   # 4 compases
    lt = 0.0
    while t < bars * 4:
        if (t % phr_len) > phr_len - 2 and t % phr_len < phr_len: pass
        d = r.choice([0.5, 1.0, 1.0]); deg = max(-3, min(9, deg + r.choice([-2, -1, 1, 1, 2]))); p = 72 + 12 * (deg // 7) + scale[deg % 7]
        if t % phr_len >= phr_len - 1: d = 1.0
        sc.append(Note(t, d * 0.9, p, 80)); t += d
        if t % phr_len == 0 or (t % phr_len) > phr_len - 0.6: t += 1.0 if (t % phr_len) == 0 else 0
        t = math.ceil(t * 2) / 2
    for b in range(bars):
        for q, off in enumerate((0, 2)): sc.append(Note(b * 4 + off, 1.8, [48, 43][b % 2] + q * 7 % 3, 80))
        sc.append(Note(b * 4, 3.8, 55 + (b % 2) * -3, 80))
    sc = [n for n in sc if n.on < bars * 4]; sc.sort(key=lambda n: (n.on, n.pitch))
    mel_ids = {id(n) for n in skyline(sc)}; ph = phrases_of(skyline(sc), 4.0)
    for n in sc:
        v, shift, dur = 70.0, 0.0, 0.92
        if id(n) in mel_ids:
            v += 14; shift -= 0.03
            a_, b_, pn = next((x for x in ph if x[0] - 1e-6 <= n.on <= x[1] + 1e-6), (n.on, n.on + 1, [n]))
            pos = (n.on - a_) / max(b_ - a_, 1e-6); v += 14 * math.sin(math.pi * pos)         # arco de intensidad
            k = len([m for m in pn if m.on > n.on])
            if k <= 2: shift += 0.10 * (3 - k) / 2                                              # ritardando de final de frase
        v += 10 * strength(n.on, 4.0) + r.gauss(0, 2); shift += r.gauss(0, 0.004)
        pf.append(Note(max(0, n.on + shift), n.dur * dur, n.pitch, int(max(1, min(127, v))), 0, 0))
    s = os.path.join(tmp, f"s{seed}.mid"); p = os.path.join(tmp, f"p{seed}.mid")
    write_notes(s, [sc]); write_notes(p, [pf]); return s, p

def selftest():
    import tempfile
    tmp = tempfile.mkdtemp()
    tr = [_synth_piece(i, tmp) for i in range(8)]; te = [_synth_piece(100 + i, tmp) for i in range(3)]
    open(os.path.join(tmp, "train.txt"), "w").write("\n".join(f"{s} {p}" for s, p in tr))
    open(os.path.join(tmp, "test.txt"), "w").write("\n".join(f"{s} {p}" for s, p in te))
    class A: pass
    a = A(); a.pairs, a.output, a.ridge = os.path.join(tmp, "train.txt"), os.path.join(tmp, "m.json"), 3.0; cmd_train(a)
    m = json.load(open(a.output)); X, Y, _ = dataset(os.path.join(tmp, "test.txt"))
    rv = float(np.corrcoef(predict(m["vel"], X), Y["vel"])[0, 1]); rt = float(np.corrcoef(predict(m["dt"], X), Y["dt"])[0, 1])
    print(f"piezas NUEVAS → correlación velocidad {rv:.2f} · ataque {rt:.2f}")
    info = read_notes(te[0][0]); out = perform(info, m)
    ok_count = len(out) == len(info["notes"]) and sorted(n.pitch for n in out) == sorted(n.pitch for n in info["notes"])
    vs = np.array([n.vel for n in out]); ok_var = vs.std() > 5
    print(f"conserva notas y alturas: {ok_count} · variación de velocidad (σ) {vs.std():.1f}")
    ok = rv > 0.8 and rt > 0.5 and ok_count and ok_var
    print("SELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Expresividad aprendida de pares partitura↔interpretación")
    sp = ap.add_subparsers(dest="cmd", required=True)
    t = sp.add_parser("train"); t.add_argument("pairs"); t.add_argument("-o", "--output", required=True); t.add_argument("--ridge", type=float, default=3.0)
    e = sp.add_parser("evaluate"); e.add_argument("pairs"); e.add_argument("-m", "--model", required=True)
    p = sp.add_parser("apply"); p.add_argument("midi"); p.add_argument("-m", "--model", required=True); p.add_argument("-o", "--output", required=True)
    p.add_argument("--strength", type=float, default=1.0); p.add_argument("--jitter", type=float, default=0.0); p.add_argument("--seed", type=int, default=0)
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    return dict(train=cmd_train, evaluate=cmd_eval, apply=cmd_apply).get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    sys.exit(main())
