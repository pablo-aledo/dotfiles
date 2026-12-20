#!/usr/bin/env python3
"""
closed_loop.py — Lazo cerrado MEDIR → OPTIMIZAR: edita un MIDI hasta que su curva
de tensión (o de sorpresa) por compás se parezca a la curva objetivo, tocando lo
mínimo
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
modulator.py y tension_designer.py aplican operadores «por receta» (sube la
tensión un 30 % en los compases 8-16) y no comprueban qué curva resulta. Aquí el
lazo se cierra: el objetivo es una CURVA MEDIDA, y cada edición se acepta solo si
acerca la curva medida a la objetivo.

  medida     --metric tension   tension_model.py (tonal + rugosidad + sorpresa
                                 online + actividad; pesos ajustables)
             --metric surprise  info_dynamics.py (nivel de información tipo IDyOM)
  objetivo   forma (arch, rise, fall, valley, wave, flat), puntos «compás:valor»
             o JSON por compás (p. ej. la salida de tension_designer)
  edición    6 operadores locales por compás, cada uno con 2 niveles de dosis:
               vel     escala de velocidades            (actividad)
               thin    retira voces interiores          (rugosidad, actividad)
               dens    parte notas largas de la melodía (actividad)
               snap    lleva notas fuera de escala a la escala (tonal ↓)
               chroma  cromatiza notas de la melodía    (tonal ↑, sorpresa ↑)
               sting   añade una 2ª menor / tritono sobre el bajo (rugosidad ↑)
  búsqueda   descenso por coordenadas sobre compases (de mayor a menor error),
             hasta 2 operadores por compás, coste
                 J = MSE(curva medida, objetivo) + λ · (ediciones / nº de notas)
             El término λ es el «principio de mínima intervención»: si un compás
             ya cumple, no se toca; si ningún operador mejora J, se deja igual.

Lo que NO hace: no entiende estilo ni armonía a nivel de función; sus operadores
son deliberadamente simples y reversibles. Sirve para llevar una pieza a un
arco dado sabiendo cuánto se ha desviado y qué se ha cambiado, no para
recomponerla. La calidad musical del resultado depende de que el objetivo sea
alcanzable con estos operadores (el informe dice el error residual).
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  fit      obra.mid -o salida.mid [--metric tension|surprise]
           [--target-shape arch | --target-points "0:0.2,8:0.9,15:0.3" | --target-file c.json]
           [--lambda 0.02] [--passes 2] [--seed 0] [--budget 120] [--weights w.json]
           [--json informe.json]
  measure  obra.mid [--metric …]       solo imprime la curva medida
  selftest
Salida: rc 0 ok · 1 error · 3 si el RMSE final > --max-rmse (default 0.25)

COMO MÓDULO:
  from closed_loop import fit_midi
  res = fit_midi("obra.mid", "salida.mid", metric="tension", target=[0.2, 0.5, 0.9, 0.3])

DEPENDENCIAS: numpy · mido · mu_core.py · tension_model.py (+ melody_judge.py)
              · info_dynamics.py + score_layers.py (solo --metric surprise)

@params v1
[fit]
midi             file  io=in ext=mid required
--output         file  io=out ext=mid required
--metric         enum  values=tension|surprise default=tension
--target-shape   enum  values=arch|rise|fall|valley|wave|flat default=arch
--target-points  str
--target-file    file  io=in ext=json
--lambda         float default=0.02 min=0 max=1
--passes         int   default=2 min=1 max=6
--max-ops-per-bar int  default=2 min=1 max=4
--seed           int   default=0
--budget         float default=120 unit=s
--weights        file  io=in ext=json
--max-rmse       float default=0.25
--json           file  io=out ext=json
--verbose        bool  default=false
[measure]
midi             file  io=in ext=mid required
--metric         enum  values=tension|surprise default=tension
--weights        file  io=in ext=json
@end
"""
import argparse
import copy
import json
import os
import random
import sys
import tempfile
import time

import numpy as np

try:
    import mido
    from mu_core import read_notes, write_notes, detect_key, skyline, lowline, die, Note
    import tension_model as TM
except ImportError as e:
    print(f"ERROR: faltan dependencias ({e}). Requiere mu_core.py y tension_model.py (+melody_judge.py) "
          "en el mismo directorio y mido instalado.")
    sys.exit(1)

VERSION = "1.0"

def _ensure_parent(path):
    """Crea el directorio de salida si no existe (convención de la suite)."""
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    return path

MAJ = {0, 2, 4, 5, 7, 9, 11}
MIN = {0, 2, 3, 5, 7, 8, 10}
OPS = ["vel", "thin", "dens", "snap", "chroma", "sting"]
LEVELS = {"vel": (-2, -1, 1, 2), "thin": (1, 2), "dens": (1, 2), "snap": (1, 2),
          "chroma": (1, 2), "sting": (1, 2)}


# ══════════════════════════════════════════════════════════════════════════════
#  E/S: conservar pistas y programas del MIDI original
# ══════════════════════════════════════════════════════════════════════════════

def _programs(path):
    """programa GM de cada pista del archivo original (por índice de pista MIDI)."""
    prog = {}
    try:
        mid = mido.MidiFile(path)
        for ti, tr in enumerate(mid.tracks):
            for m in tr:
                if m.type == "program_change":
                    prog[ti] = m.program
                    break
    except Exception:
        pass
    return prog


def write_like(path, info, notes, progs=None):
    """Escribe `notes` agrupadas por su pista original (como las leyó read_notes)."""
    _ensure_parent(path)
    tids = sorted({n.track for n in notes})
    tracks = [[n for n in notes if n.track == t] for t in tids]
    names = [info["names"].get(t) for t in tids] if info.get("names") else None
    programs = [(progs or {}).get(t, 0) for t in tids] if progs else None
    write_notes(path, tracks, bpm=info["bpm"], ts=info["ts"], tpb=info["tpb"], names=names, programs=programs)


# ══════════════════════════════════════════════════════════════════════════════
#  MEDIDA
# ══════════════════════════════════════════════════════════════════════════════

class Measurer:
    def __init__(self, metric, info, weights=None):
        self.metric, self.info = metric, info
        self.weights = weights or TM.DEF_W
        self.nb = max(1, int(np.ceil(max((n.off for n in info["notes"]), default=0) / info["bar_beats"] - 1e-9)))
        self.id = None
        if metric == "surprise":
            try:
                import info_dynamics as idm
            except ImportError:
                die("--metric surprise requiere info_dynamics.py y score_layers.py en el mismo directorio")
            self.id = idm
            self._tmp = tempfile.mkdtemp(prefix="closed_loop_")

    def __call__(self, notes):
        if self.metric == "tension":
            info = dict(self.info, notes=notes)
            cur, _ = TM.measure_notes(info, notes)
            v = np.array(TM.combine(cur, self.weights), dtype=float)
        else:
            p = os.path.join(self._tmp, "probe.mid")
            write_like(p, self.info, notes)
            v = np.asarray(self.id.analyze_info(p, patterns=False)["level"], dtype=float)
        return _fit_len(v, self.nb)

    def close(self):
        if self.id is not None:
            import shutil
            shutil.rmtree(self._tmp, ignore_errors=True)


def _fit_len(v, n):
    v = np.asarray(v, dtype=float)
    if len(v) == n:
        return v
    if len(v) > n:
        return v[:n]
    return np.concatenate([v, np.full(n - len(v), v[-1] if len(v) else 0.0)])


# ══════════════════════════════════════════════════════════════════════════════
#  OBJETIVO
# ══════════════════════════════════════════════════════════════════════════════

def shape_curve(shape, n):
    x = np.linspace(0, 1, max(1, n))
    if shape == "arch":
        return 0.2 + 0.7 * np.sin(np.pi * x)
    if shape == "rise":
        return 0.15 + 0.75 * x
    if shape == "fall":
        return 0.9 - 0.75 * x
    if shape == "valley":
        return 0.85 - 0.65 * np.sin(np.pi * x)
    if shape == "wave":
        return 0.5 + 0.35 * np.sin(2 * np.pi * x * 2)
    if shape == "flat":
        return np.full(len(x), 0.5)
    raise ValueError(f"forma desconocida: {shape}")


def build_target(n, shape="arch", points=None, file=None):
    if file:
        v = json.load(open(file))
        v = v.get("tension", v.get("level")) if isinstance(v, dict) else v
        v = np.asarray(v, dtype=float)
        return np.interp(np.linspace(0, 1, n), np.linspace(0, 1, len(v)), v)
    if points:
        return TM.parse_target(points, n)
    return shape_curve(shape, n)


# ══════════════════════════════════════════════════════════════════════════════
#  OPERADORES (por compás, deterministas dada (compás, operador, nivel))
# ══════════════════════════════════════════════════════════════════════════════

def _clone(n):
    return Note(n.on, n.dur, n.pitch, n.vel, n.track, n.ch)


def _rng(b, op, lvl):
    return random.Random(f"{b}|{op}|{lvl}")


def _in_scale(pc, tonic, mode):
    return ((pc - tonic) % 12) in (MAJ if mode == "major" else MIN)


def apply_op(notes, b, bb, op, lvl, tonic, mode):
    """Aplica `op` a las notas que EMPIEZAN en el compás b. Devuelve (notas, ediciones)."""
    t0, t1 = b * bb, (b + 1) * bb
    inbar = [n for n in notes if t0 <= n.on < t1]
    rest = [n for n in notes if not (t0 <= n.on < t1)]
    if not inbar:
        return notes, 0.0
    rng = _rng(b, op, lvl)
    mel = {id(n) for n in skyline(inbar)}
    low = {id(n) for n in lowline(inbar)}
    out, ed = [], 0.0
    if op == "vel":
        f = {-2: 0.7, -1: 0.85, 1: 1.15, 2: 1.3}[lvl]
        for n in inbar:
            c = _clone(n); c.vel = int(max(1, min(127, round(n.vel * f)))); out.append(c)
            ed += 0.25
    elif op == "thin":
        p = {1: 0.35, 2: 0.7}[lvl]
        for n in inbar:
            if id(n) not in mel and id(n) not in low and rng.random() < p:
                ed += 1; continue
            out.append(_clone(n))
    elif op == "dens":
        mind = {1: 1.0, 2: 0.75}[lvl]
        for n in inbar:
            c = _clone(n)
            if id(n) in mel and n.dur >= mind:
                h = n.dur / 2
                c.dur = h
                d = _clone(n); d.on = n.on + h; d.dur = h
                out += [c, d]; ed += 1
            else:
                out.append(c)
    elif op == "snap":
        p = {1: 0.5, 2: 1.0}[lvl]
        for n in inbar:
            c = _clone(n)
            if not _in_scale(n.pitch % 12, tonic, mode) and rng.random() < p:
                for d in (-1, 1):
                    if _in_scale((n.pitch + d) % 12, tonic, mode):
                        c.pitch = n.pitch + d; ed += 1; break
            out.append(c)
    elif op == "chroma":
        p = {1: 0.25, 2: 0.5}[lvl]
        for n in inbar:
            c = _clone(n)
            if id(n) in mel and _in_scale(n.pitch % 12, tonic, mode) and rng.random() < p:
                opts = [d for d in (-1, 1) if not _in_scale((n.pitch + d) % 12, tonic, mode)]
                if opts:
                    c.pitch = n.pitch + rng.choice(opts); ed += 1
            out.append(c)
    elif op == "sting":
        out = [_clone(n) for n in inbar]
        bass = min(inbar, key=lambda n: n.pitch)
        add = [(0.0, 1)] if lvl == 1 else [(0.0, 1), (2.0 if bb >= 3 else bb / 2, 6)]
        for off, iv in add:
            p = bass.pitch + 12 + iv
            while p > 84:
                p -= 12
            out.append(Note(t0 + off, min(1.0, bb - off), p, 72, bass.track, bass.ch)); ed += 1
    else:
        raise ValueError(op)
    return rest + out, ed


def render(base, plan, bb, tonic, mode):
    """Aplica el plan {compás: [(op, nivel), …]} a una copia de las notas originales."""
    notes = [_clone(n) for n in base]
    edits = 0.0
    for b in sorted(plan):
        for op, lvl in plan[b]:
            notes, e = apply_op(notes, b, bb, op, lvl, tonic, mode)
            edits += e
    notes.sort(key=lambda n: (n.on, n.pitch))
    return notes, edits


# ══════════════════════════════════════════════════════════════════════════════
#  BÚSQUEDA
# ══════════════════════════════════════════════════════════════════════════════

def cost(curve, target, edits, n_notes, lam):
    return float(np.mean((curve - target) ** 2) + lam * edits / max(1, n_notes))


def optimize(info, measure, target, lam=0.02, passes=2, max_ops=2, budget=120.0, seed=0, log=None):
    base = info["notes"]
    bb = info["bar_beats"]
    tonic, mode, _ = detect_key(base)
    nb = len(target)
    n_notes = len(base)
    plan = {}
    notes, edits = render(base, plan, bb, tonic, mode)
    cur = measure(notes)
    J = cost(cur, target, edits, n_notes, lam)
    J0, cur0 = J, cur.copy()
    t_start = time.time()
    evals = 1
    rng = random.Random(seed)
    for ps in range(passes):
        improved = False
        order = sorted(range(nb), key=lambda b: -abs(cur[b] - target[b]) + 1e-6 * rng.random())
        for b in order:
            if time.time() - t_start > budget:
                break
            if len(plan.get(b, [])) >= max_ops:
                continue
            best = (J, None, None, None, None)
            had = {op for op, _ in plan.get(b, [])}
            for op in OPS:
                if op in had:
                    continue
                for lvl in LEVELS[op]:
                    trial = dict(plan)
                    trial[b] = plan.get(b, []) + [(op, lvl)]
                    tn, te = render(base, trial, bb, tonic, mode)
                    if te == 0 and not (op == "vel"):
                        continue          # el operador no tuvo efecto en ese compás
                    tc = measure(tn)
                    evals += 1
                    tj = cost(tc, target, te, n_notes, lam)
                    if tj < best[0] - 1e-5:
                        best = (tj, trial, tc, tn, te)
            if best[1] is not None:
                J, plan, cur, notes, edits = best[0], best[1], best[2], best[3], best[4]
                improved = True
                if log:
                    log(f"  pasada {ps + 1} · compás {b:>3}: {plan[b][-1][0]}({plan[b][-1][1]:+d}) → J {J:.4f}")
        if not improved or time.time() - t_start > budget:
            break
    return dict(plan=plan, notes=notes, edits=edits, curve=cur, curve0=cur0, J0=J0, J=J,
                evals=evals, seconds=time.time() - t_start, key=(tonic, mode))


def rmse(a, b):
    return float(np.sqrt(np.mean((np.asarray(a) - np.asarray(b)) ** 2)))


def spark(v):
    ch = "▁▂▃▄▅▆▇█"
    return "".join(ch[int(min(7, max(0, x * 7.999)))] for x in np.clip(np.asarray(v), 0, 1))


# ══════════════════════════════════════════════════════════════════════════════
#  API Y CLI
# ══════════════════════════════════════════════════════════════════════════════

def fit_midi(path, out_path, metric="tension", target=None, shape="arch", points=None, target_file=None,
             lam=0.02, passes=2, max_ops=2, budget=120.0, seed=0, weights=None, log=None):
    info = read_notes(path)
    if not info["notes"]:
        raise ValueError("el MIDI no contiene notas")
    meas = Measurer(metric, info, weights)
    try:
        tgt = np.asarray(target, dtype=float) if target is not None else build_target(meas.nb, shape, points, target_file)
        tgt = np.interp(np.linspace(0, 1, meas.nb), np.linspace(0, 1, len(tgt)), tgt) if len(tgt) != meas.nb else tgt
        res = optimize(info, meas, tgt, lam, passes, max_ops, budget, seed, log)
    finally:
        meas.close()
    res["target"] = tgt
    res["rmse0"] = rmse(res["curve0"], tgt)
    res["rmse"] = rmse(res["curve"], tgt)
    if out_path:
        write_like(out_path, info, res["notes"], _programs(path))
        res["output"] = out_path
    res["n_notes0"], res["n_notes1"] = len(info["notes"]), len(res["notes"])
    return res


def _load_w(p):
    return json.load(open(p))["weights"] if p else None


def cmd_fit(a):
    res = fit_midi(a.midi, a.output, a.metric, None, a.target_shape, a.target_points, a.target_file, a.lam,
                   a.passes, a.max_ops_per_bar, a.budget, a.seed, _load_w(a.weights),
                   log=(lambda s: print(s)) if a.verbose else None)
    print(f"\nclosed_loop v{VERSION} · métrica {a.metric} · {len(res['target'])} compases · "
          f"tonalidad {res['key'][0]}/{res['key'][1]}")
    print(f"objetivo  {spark(res['target'])}")
    print(f"antes     {spark(res['curve0'])}  RMSE {res['rmse0']:.3f}")
    print(f"después   {spark(res['curve'])}  RMSE {res['rmse']:.3f}")
    print(f"ediciones {res['edits']:.1f} (de {res['n_notes0']} notas → {res['n_notes1']}) · "
          f"{res['evals']} evaluaciones en {res['seconds']:.1f} s")
    for b in sorted(res["plan"]):
        print(f"  compás {b:>3}: " + ", ".join(f"{o}({l:+d})" for o, l in res["plan"][b]))
    if a.json:
        json.dump(dict(metric=a.metric, target=res["target"].tolist(), before=res["curve0"].tolist(),
                       after=res["curve"].tolist(), rmse_before=res["rmse0"], rmse_after=res["rmse"],
                       plan={str(k): v for k, v in res["plan"].items()}, edits=res["edits"]),
                  open(_ensure_parent(a.json), "w"), indent=1)
    print(f"→ {a.output}")
    return 3 if res["rmse"] > a.max_rmse else 0


def cmd_measure(a):
    info = read_notes(a.midi)
    m = Measurer(a.metric, info, _load_w(getattr(a, "weights", None)))
    try:
        v = m(info["notes"])
    finally:
        m.close()
    print(f"{a.metric}: {spark(v)}  media {v.mean():.2f}")
    return 0


def selftest():
    tmp = tempfile.mkdtemp(prefix="cl_selftest_")
    rng = random.Random(1)
    # pieza de partida: compases 0-5 muy tensos y densos, 6-11 calmados → objetivo: arco inverso
    ns = []
    for b in range(12):
        t = b * 4.0
        tense = b < 6
        for p in (48, 55, 64):
            ns.append(Note(t, 4, p, 60))
        for k in range(8 if tense else 4):
            d = 0.5 if tense else 1.0
            base = 72 + (k * 2) % 7
            ns.append(Note(t + k * d, d, base + (1 if tense and k % 2 else 0), 105 if tense else 55))
            if tense:
                ns.append(Note(t + k * d, d, 60 + (k * 5) % 12 + 1, 100))
    p = os.path.join(tmp, "in.mid")
    write_notes(p, [ns], bpm=100)
    out = os.path.join(tmp, "out.mid")
    tgt = np.concatenate([np.linspace(0.15, 0.15, 6), np.linspace(0.45, 0.45, 6)])
    res = fit_midi(p, out, "tension", target=tgt, lam=0.02, passes=2, budget=60)
    ok1 = res["rmse"] < 0.8 * res["rmse0"]
    ok2 = res["J"] <= res["J0"] + 1e-9
    ok3 = os.path.exists(out) and len(read_notes(out)["notes"]) > 0
    ok4 = res["edits"] / max(1, res["n_notes0"]) < 1.5
    # mínima intervención: si ya cumple (objetivo = curva medida) no debe tocar nada
    info = read_notes(p)
    m = Measurer("tension", info)
    cur = m(info["notes"]); m.close()
    res2 = fit_midi(p, None, "tension", target=cur, lam=0.02, passes=1, budget=30)
    ok5 = res2["edits"] == 0 and not res2["plan"]
    print(f"[{'ok' if ok1 else 'FALLO'}] RMSE baja ≥20 %: {res['rmse0']:.3f} → {res['rmse']:.3f}")
    print(f"[{'ok' if ok2 else 'FALLO'}] el coste J nunca empeora: {res['J0']:.4f} → {res['J']:.4f}")
    print(f"[{'ok' if ok3 else 'FALLO'}] MIDI de salida legible")
    print(f"[{'ok' if ok4 else 'FALLO'}] intervención acotada ({res['edits']:.1f} ediciones / {res['n_notes0']} notas)")
    print(f"[{'ok' if ok5 else 'FALLO'}] si la curva ya cumple el objetivo, no se toca nada")
    good = ok1 and ok2 and ok3 and ok4 and ok5
    print("SELFTEST", "OK" if good else "FALLO")
    return 0 if good else 1


def build_parser():
    ap = argparse.ArgumentParser(description="Lazo cerrado medir→optimizar sobre curvas de tensión/sorpresa")
    sp = ap.add_subparsers(dest="cmd", required=True)
    f = sp.add_parser("fit")
    f.add_argument("midi")
    f.add_argument("-o", "--output", required=True)
    f.add_argument("--metric", choices=["tension", "surprise"], default="tension")
    f.add_argument("--target-shape", default="arch", choices=["arch", "rise", "fall", "valley", "wave", "flat"])
    f.add_argument("--target-points")
    f.add_argument("--target-file")
    f.add_argument("--lambda", dest="lam", type=float, default=0.02)
    f.add_argument("--passes", type=int, default=2)
    f.add_argument("--max-ops-per-bar", type=int, default=2)
    f.add_argument("--seed", type=int, default=0)
    f.add_argument("--budget", type=float, default=120.0)
    f.add_argument("--weights")
    f.add_argument("--max-rmse", type=float, default=0.25)
    f.add_argument("--json")
    f.add_argument("-v", "--verbose", action="store_true")
    m = sp.add_parser("measure")
    m.add_argument("midi")
    m.add_argument("--metric", choices=["tension", "surprise"], default="tension")
    m.add_argument("--weights")
    sp.add_parser("selftest")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        if a.cmd == "fit":
            return cmd_fit(a)
        if a.cmd == "measure":
            return cmd_measure(a)
        return selftest()
    except (ValueError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
