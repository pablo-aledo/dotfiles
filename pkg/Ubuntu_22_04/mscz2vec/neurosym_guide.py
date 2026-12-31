#!/usr/bin/env python3
"""
neurosym_guide.py — Neurosym Guide: GUIADO de cualquier generador con críticos
simbólicos mediante Monte Carlo secuencial (SMC / filtro de partículas)
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
La suite tiene generadores (diffusion_composer, music_transformer, remi,
melody_conditioned, markov_realtime…) y críticos/solvers simbólicos
(voice_csp, tension_model, melody_judge, info_dynamics, harmony_checker…), pero
nunca se hablan: el generador produce y el crítico solo puntúa DESPUÉS
(melody_selector = mejor-de-N, un guiado muy débil). Aquí se integran en la
forma estándar de generación controlada:
    p(música | restricciones)  ∝  p_generador(música) · Π_compás exp(φ(compás))
y se muestrea con SMC: N partículas avanzan compás a compás; en cada compás el
GENERADOR propone y los CRÍTICOS pesan (potencial φ). Las partículas malas
mueren y las buenas se clonan (remuestreo sistemático cuando el ESS cae). No hace
falta reentrenar ni derivar nada: el crítico es una caja negra.

  Proposal   --proposal builtin     paseo markoviano por escala/acorde (demo)
             --proposal-py modulo:funcion   (RECOMENDADO)
                 f(prefijo, compás, acordes, escala, rng) -> [Note]; en proceso:
                 el modelo se carga una vez, sin proceso por partícula y compás.
             --proposal-cmd "cmd {ctx} {out} {seed} {bars}"
                 generador externo por CLI: recibe el MIDI del contexto y escribe
                 el siguiente compás en {out}. Un proceso por partícula y compás
                 (lento; use --jobs). music_transformer admite --prime pero genera
                 por eventos, no por compás; diffusion_composer, melody_conditioned
                 y markov_realtime no exponen contexto: hace falta un adaptador.
  Críticos   tension  curva de tensión objetivo (--curve "0:.2,4:.9,7:.3"),
             rules    nota ajena a tiempo fuerte, saltos >9ª, 4+ repetidas,
             cmd      --critic-cmd "cmd {midi}" que imprime un número (mayor =
                      mejor; la ganancia respecto al prefijo anterior pesa);
             py       --critic-py modulo:funcion(notas) -> float (en proceso).
  Salida     la mejor partícula (o una muestrada), estimador del log-evidencia,
             ESS y remuestreos por compás, tensión lograda vs objetivo.
tension_bar() es la MISMA medida en 0-1 para objetivo y reporte; puede
sustituirse por tension_model.py sin tocar nada más.

Modos de uso
  guide  --chords "Am:4 F:4 C:4 G7:4" [--key Am] --curve "0:.2,2:.9,4:.3"
         [--particles 128] [--beta 1.0] [--critic-cmd CMD] [--proposal-cmd CMD]
         [--seed 1] -o salida.mid
  selftest
Solo mido + numpy.
"""
import argparse, math, os, random, shlex, subprocess, sys, tempfile
import numpy as np
from mu_core import read_notes, write_notes, Note, chord_pcs, NOTE_NAMES, die
from melody_constrained import parse_chords, key_scale

LO, HI = 57, 81

def chord_at(chords, t):
    return next((c for c in chords if c[0] <= t + 1e-9 < c[1]), chords[-1])

def tension_bar(notes, chords, scale):
    """0-1: no-acorde (fuertes pesan más), fuera de escala, choque de semitono y saltos."""
    if not notes: return 0.0
    nct = chrom = clash = 0.0; w = 0.0; leaps = 0.0
    for i, n in enumerate(notes):
        pcs = set(chord_pcs(*chord_at(chords, n.on)[2:4])); strong = (n.on % 4.0) in (0.0, 2.0)
        wt = 1.0 if strong else 0.5; w += wt; pc = n.pitch % 12
        if pc not in pcs: nct += wt
        if pc not in scale: chrom += wt
        if pc not in pcs and any((pc - x) % 12 in (1, 11) for x in pcs): clash += wt
        if i: leaps += min(abs(n.pitch - notes[i - 1].pitch), 12) / 12.0
    return float(min(1.0, 0.45 * nct / w + 0.25 * chrom / w + 0.2 * clash / w + 0.3 * leaps / max(1, len(notes) - 1)))

def curve_at(curve, bar):
    xs = [p[0] for p in curve]; ys = [p[1] for p in curve]
    return float(np.interp(bar, xs, ys))

def rule_violations(prev_last, notes, chords):
    v = 0; seq = ([prev_last] if prev_last is not None else []) + [n.pitch for n in notes]
    for n in notes:
        pcs = chord_pcs(*chord_at(chords, n.on)[2:4])
        if (n.on % 4.0) in (0.0, 2.0) and n.pitch % 12 not in pcs: v += 1
    for a, b in zip(seq, seq[1:]):
        if abs(b - a) > 9: v += 1
    run = 1
    for a, b in zip(seq, seq[1:]):
        run = run + 1 if a == b else 1
        if run >= 4: v += 1
    return v

def propose_builtin(prev_last, bar, chords, scale, rnd):
    """Generador de demostración: «temperatura» aleatoria por compás (cuán aventurero)."""
    notes, p = [], prev_last if prev_last is not None else 69
    chrom, leap, cbon = rnd.choice([0.0, 0.05, 0.2, 0.45]), rnd.choice([2.0, 3.5, 6.0]), rnd.choice([0.5, 1.0, 3.0])
    for k in range(8):
        t = bar * 4.0 + k * 0.5
        pcs = set(chord_pcs(*chord_at(chords, t)[2:4])); strong = (k % 4 == 0)
        cands = [q for q in range(max(LO, p - 9), min(HI, p + 9) + 1) if q % 12 in scale or rnd.random() < chrom]
        w = [math.exp(-abs(q - p) / leap) * (cbon if (q % 12 in pcs and strong) else 1.0) for q in cands]
        p = rnd.choices(cands, weights=w)[0]
        notes.append(Note(t, 0.45, p, 80))
    return notes

def _run(cmd, **kw):
    """Ejecuta una plantilla de comando SIN shell (los huecos se sustituyen ya
    entrecomillados): rutas con espacios o metacaracteres no rompen ni inyectan."""
    return subprocess.run(shlex.split(cmd), **kw)

def propose_cmd(cmd, prefix, bar, rng, bar_beats=4.0):
    # TemporaryDirectory: antes mkdtemp() dejaba un directorio por partícula y compás
    with tempfile.TemporaryDirectory(prefix="neurosym_") as d:
        ctx = os.path.join(d, "ctx.mid"); out = os.path.join(d, "out.mid")
        write_notes(ctx, [prefix or [Note(0, 0.01, 60, 1)]])
        filled = cmd.format(ctx=shlex.quote(ctx), out=shlex.quote(out),
                            seed=rng.randrange(1 << 20), bars=1)
        _run(filled, check=True, capture_output=True)
        ns = read_notes(out)["notes"]
    return [Note(n.on + bar * bar_beats, n.dur, n.pitch, n.vel) for n in ns if n.on < bar_beats - 1e-9]

def run_critic_cmd(cmd, notes):
    with tempfile.TemporaryDirectory(prefix="neurosym_") as d:
        f = os.path.join(d, "p.mid"); write_notes(f, [notes])
        r = _run(cmd.format(midi=shlex.quote(f)), capture_output=True, text=True)
    return float(r.stdout.strip().split()[-1])

def load_hook(spec):
    """«modulo:funcion» o «ruta/fichero.py:funcion» -> callable (hooks EN PROCESO:
    sin lanzar un proceso ni recargar modelos por partícula y compás)."""
    import importlib, importlib.util
    mod, _, fn = spec.rpartition(":")
    if not mod or not fn:
        raise SystemExit(f"hook inválido {spec!r}: use modulo:funcion")
    if mod.endswith(".py") or os.sep in mod:
        sp = importlib.util.spec_from_file_location(os.path.basename(mod)[:-3], mod)
        m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    else:
        m = importlib.import_module(mod)
    return getattr(m, fn)

def smc(chords, total, scale, curve, N=128, beta=1.0, critic_cmd=None, proposal_cmd=None,
        use_rules=True, seed=0, steer=True, proposal_fn=None, critic_fn=None, jobs=1):
    """SMC por compás.
    Contrato de los hooks:
      proposal_fn(prefix_notes, bar, chords, scale, rng) -> [Note] del compás `bar`
                  (tiempos absolutos en pulsos), condicionado al prefijo.
      critic_fn(notes) -> float (mayor = mejor); pesa la GANANCIA frente al prefijo.
      proposal_cmd / critic_cmd: lo mismo por línea de comandos ({ctx} {out} {seed}
      {bars} / {midi}); son lentos (un proceso por partícula y compás): usar --jobs.
    Cada partícula lleva su propio RNG, así que el resultado no depende de `jobs`."""
    from concurrent.futures import ThreadPoolExecutor
    rnd = random.Random(seed); nbar = math.ceil(total / 4.0 - 1e-9)
    parts = [dict(notes=[], last=None, crit=0.0, rng=random.Random(rnd.randrange(1 << 30)))
             for _ in range(N)]
    logw = np.zeros(N); logZ = 0.0; hist = []

    def step(b, P):
        rng = P["rng"]
        if proposal_fn:
            bar_notes = proposal_fn(P["notes"], b, chords, scale, rng)
        elif proposal_cmd:
            bar_notes = propose_cmd(proposal_cmd, P["notes"], b, rng)
        else:
            bar_notes = propose_builtin(P["last"], b, chords, scale, rng)
        phi, crit = 0.0, P["crit"]
        if steer:
            err = tension_bar(bar_notes, chords, scale) - curve_at(curve, b)
            phi += -beta * err * err / (2 * 0.12 ** 2)
            if use_rules: phi -= beta * 1.5 * rule_violations(P["last"], bar_notes, chords)
            if critic_fn or critic_cmd:
                full = P["notes"] + bar_notes
                crit = critic_fn(full) if critic_fn else run_critic_cmd(critic_cmd, full)
                phi += beta * (crit - P["crit"])
        return bar_notes, phi, crit

    pool = ThreadPoolExecutor(max_workers=jobs) if jobs > 1 else None
    try:
        for b in range(nbar):
            res_b = list(pool.map(lambda P: step(b, P), parts)) if pool else [step(b, P) for P in parts]
            for i, (P, (bar_notes, phi, crit)) in enumerate(zip(parts, res_b)):
                P["notes"] = P["notes"] + bar_notes; P["crit"] = crit
                P["last"] = bar_notes[-1].pitch if bar_notes else P["last"]
                logw[i] += phi
            m = logw.max(); w = np.exp(logw - m); s = w.sum()
            logZ += m + math.log(s / N); w /= s
            ess = 1.0 / float((w ** 2).sum()); res = False
            if ess < N / 2:
                u = (rnd.random() + np.arange(N)) / N; cs = np.cumsum(w); idx = np.searchsorted(cs, u).clip(0, N - 1)
                parts = [dict(notes=list(parts[j]["notes"]), last=parts[j]["last"], crit=parts[j]["crit"],
                              rng=random.Random(rnd.randrange(1 << 30))) for j in idx]
                logw = np.zeros(N); res = True
            else: logw = np.log(w + 1e-300)
            hist.append((b, ess, res))
    finally:
        if pool: pool.shutdown()
    # tras un remuestreo todos pesan igual: argmax devolvería siempre la partícula 0.
    # Se muestrea según los pesos (determinista con la semilla) en lugar de «el mejor».
    w = np.exp(logw - logw.max()); w /= w.sum()
    k = int(np.searchsorted(np.cumsum(w), rnd.random()).clip(0, N - 1))
    return parts[k], logZ, hist

def curve_error(notes, chords, scale, curve, nbar):
    errs = []
    for b in range(nbar):
        bn = [n for n in notes if b * 4.0 <= n.on < (b + 1) * 4.0]
        errs.append(abs(tension_bar(bn, chords, scale) - curve_at(curve, b)))
    return float(np.mean(errs))

def parse_curve(s): return [tuple(float(x) for x in p.split(":")) for p in s.split(",")]

def guide(a):
    chords, total = parse_chords(a.chords)
    key = a.key or (NOTE_NAMES[chords[0][2]] + ("m" if chords[0][3] in ("m", "m7") else ""))
    scale, _ = key_scale(key); curve = parse_curve(a.curve)
    best, logZ, hist = smc(chords, total, scale, curve, a.particles, a.beta, a.critic_cmd, a.proposal_cmd, seed=a.seed,
                           proposal_fn=load_hook(a.proposal_py) if a.proposal_py else None,
                           critic_fn=load_hook(a.critic_py) if a.critic_py else None, jobs=a.jobs)
    best["notes"] = [Note(n.on, min(n.dur, total - n.on), n.pitch, n.vel) for n in best["notes"] if n.on < total - 1e-9]   # recorta el último compás
    ch = [Note(t0, t1 - t0, 48 + (pc - 48) % 12, 55) for (t0, t1, r, q) in chords for pc in chord_pcs(r, q)]
    write_notes(a.out, [best["notes"], ch], names=["melodia", "acordes"])
    nbar = math.ceil(total / 4.0 - 1e-9)
    print(f"{a.out}: {len(best['notes'])} notas · log-evidencia {logZ:.1f} · "
          f"remuestreos {sum(h[2] for h in hist)}/{len(hist)} · error medio de tensión "
          f"{curve_error(best['notes'], chords, scale, curve, nbar):.3f}")
    for b in range(nbar):
        bn = [n for n in best["notes"] if b * 4.0 <= n.on < (b + 1) * 4.0]
        print(f"  compás {b+1:2d} objetivo {curve_at(curve, b):.2f}  logrado {tension_bar(bn, chords, scale):.2f}")

def selftest():
    chords, total = parse_chords("Am:4 F:4 C:4 G7:4 Am:4 F:4 G7:4 Am:4")
    scale, _ = key_scale("Am"); curve = parse_curve("0:0.2,4:0.6,7:0.2"); nbar = 8
    plain, steered, vp, vs = [], [], [], []
    for s in range(6):
        p, _, _ = smc(chords, total, scale, curve, N=1, seed=100 + s, steer=False)
        q, _, _ = smc(chords, total, scale, curve, N=96, seed=100 + s, beta=1.0)
        plain.append(curve_error(p["notes"], chords, scale, curve, nbar)); steered.append(curve_error(q["notes"], chords, scale, curve, nbar))
        vp.append(rule_violations(None, p["notes"], chords)); vs.append(rule_violations(None, q["notes"], chords))
    print(f"error de tensión: sin guiar {np.mean(plain):.3f} → SMC {np.mean(steered):.3f};  "
          f"violaciones de reglas {np.mean(vp):.1f} → {np.mean(vs):.1f}")
    assert np.mean(steered) < 0.75 * np.mean(plain), "SMC debe acercar la tensión a la curva"
    assert np.mean(vs) < np.mean(vp), "SMC debe reducir violaciones"
    # fontanería de críticos/proposal externos
    r, _, _ = smc(chords[:2], 8.0, scale, curve, N=4, critic_cmd=f"{sys.executable} -c \"print(1.0)\"", seed=1)
    assert len(r["notes"]) == 16
    gen = f"{sys.executable} -c \"import sys,mido;m=mido.MidiFile();t=mido.MidiTrack();m.tracks.append(t);" \
          f"[(t.append(mido.Message('note_on',note=69,velocity=70,time=0 if i==0 else 240)),t.append(mido.Message('note_off',note=69,velocity=0,time=240))) for i in range(4)];m.save('{{out}}')\""
    r2, _, _ = smc(chords[:2], 8.0, scale, curve, N=3, proposal_cmd=gen, seed=2)
    assert len(r2["notes"]) >= 8
    # hooks en proceso (sin subprocesos) y --jobs
    pf = lambda prefix, bar, ch, sc, rng: [Note(bar * 4.0 + k * 0.5, 0.45, 69 + rng.choice([0, 2, 4]), 70) for k in range(8)]
    cf = lambda notes: -float(len(notes))
    r3, _, _ = smc(chords[:2], 8.0, scale, curve, N=8, proposal_fn=pf, critic_fn=cf, seed=3)
    r4, _, _ = smc(chords[:2], 8.0, scale, curve, N=8, proposal_fn=pf, critic_fn=cf, seed=3, jobs=4)
    assert len(r3["notes"]) == 16 and [n.pitch for n in r3["notes"]] == [n.pitch for n in r4["notes"]], "jobs no debe cambiar el resultado"
    print("selftest OK: guiado SMC reduce error y violaciones; hooks --critic-cmd/--proposal-cmd operativos")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    g = sp.add_parser("guide"); g.add_argument("--chords", required=True); g.add_argument("--key")
    g.add_argument("--curve", required=True); g.add_argument("--particles", type=int, default=128)
    g.add_argument("--beta", type=float, default=1.0); g.add_argument("--critic-cmd"); g.add_argument("--proposal-cmd")
    g.add_argument("--proposal-py"); g.add_argument("--critic-py"); g.add_argument("--jobs", type=int, default=1)
    g.add_argument("--seed", type=int, default=0); g.add_argument("-o", "--out", required=True)
    sp.add_parser("selftest")
    a = ap.parse_args()
    guide(a) if a.cmd == "guide" else selftest()

if __name__ == "__main__":
    main()
