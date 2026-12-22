#!/usr/bin/env python3
"""
voice_stream.py — Voice Stream: separación de VOCES como optimización global
(segregación de flujos auditivos, Bregman) + elección de la voz melódica por saliencia
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
midi_split_harmony.py separa «melodía/armonía» con skyline mejorado + continuidad
(heurístico, decide nota a nota o por canal). Falla cuando la nota más aguda NO es la
melodía (arpegios que suben por encima, cruces de registro) y no produce voces.
Aquí el problema se plantea como ASIGNACIÓN GLOBAL de notas a K voces:
  (a) Coste de enlace entre dos notas consecutivas de una misma voz =
        proximidad de altura |Δ| (con penalización creciente de saltos > 9 y > 12 st)
      + hueco temporal (barato) / SOLAPE con la nota anterior de la voz (caro: una
        voz es monofónica)
      − bonus de continuidad de contorno (seguir en la misma dirección o rellenar el
        salto contrario tras un salto > 4 st, «gap-fill» de Meyer).
      Arrancar una voz tiene coste fijo + un a priori de registro; descartar una nota
      (no asignada) cuesta más que arrancar una voz.
  (b) Programación dinámica: Viterbi por capas (una capa por nota, agrupadas por
      «simultaneidad» = mismo ataque; dentro de un grupo cada voz se usa una vez). El
      estado es (última nota y dirección de cada voz); se fusionan estados iguales y se
      poda con haz (beam). Con haz ilimitado es exacto. Alternativa `--method greedy`:
      húngaro (Munkres) por grupo con el estado actual, sin deshacer decisiones
      (línea base local para medir qué aporta la optimización global).
  (c) Voz melódica = argmax de una SALIENCIA explícita (ver `saliency`): registro
      relativo .30, pasos conjuntos .20, variedad de duración .15, cobertura temporal
      .15, movimiento (no repetir) .10, velocidad relativa .10.
  (d) K automático (`--voices auto`): se ejecuta K=1..Kmax y se minimiza
      coste_DP(K) + λ·K; después se podan las voces con <4 notas o <4 % (pérdida de
      voz → K efectivo menor) y se informa de los silencios largos de cada voz.

Modos de uso
  split   MIDI --voices K|auto [--method dp|greedy] -o salida.mid   (una pista por voz)
  melody  MIDI -o mel.mid                    (solo la voz melódica elegida)
  compare MIDI                               (acuerdo con skyline de mu_core.skyline y con
                                              midi_split_harmony.py vía CLI)
  eval    [--reps 8]                         (tabla F1 con polifonía sintética de verdad conocida)
  selftest
Limitaciones: sin verdad de campo real no hay garantía; notas de acordes con más notas
simultáneas que voces se descartan (pista «sin asignar»); el haz puede perder el óptimo
exacto; el tempo/compás no se usan. Los parámetros de coste son a mano, no aprendidos.
Solo mido + numpy (vía mu_core).
"""
import argparse, itertools, math, os, random, subprocess, sys, tempfile, zlib
import numpy as np
from mu_core import read_notes, write_notes, skyline, Note, die

HERE = os.path.dirname(os.path.abspath(__file__))
DROP = 14.0        # coste de dejar una nota sin voz
START = 5.0        # coste de arrancar una voz
W_DUR = 1.5        # coste por octava de cambio de duración entre notas de una voz
W_VEL = 0.1        # coste por unidad de MIDI-velocity de cambio (poner 0 para ignorar dinámica)
LAM_K = 20.0       # penalización por voz en K automático

# ───────────────────────────── costes de enlace ──────────────────────────────
def link_cost(a, lastint, b):
    """Coste de continuar una voz cuya última nota es `a` (con último intervalo `lastint`) con `b`."""
    d = abs(b.pitch - a.pitch)
    c = d + 1.5 * max(0, d - 9) + 4.0 * max(0, d - 12)
    gap = b.on - a.off
    if gap >= -0.1: c += 2.0 * min(gap, 4.0)
    else: c += min(30.0, 6.0 * (-gap - 0.1))
    c += W_DUR * min(3.0, abs(math.log2(b.dur / a.dur))) + W_VEL * abs(b.vel - a.vel)   # textura/timbre: duración y velocidad
    di = b.pitch - a.pitch; s = (di > 0) - (di < 0)
    if lastint and s:
        ls = (lastint > 0) - (lastint < 0)
        if s == ls: c -= 1.0
        elif abs(lastint) > 4 and s == -ls: c -= 1.0
    return c, di

def start_cost(b, reg):
    return START + 0.15 * abs(b.pitch - reg)

def groups_of(notes, eps=0.05):
    idx = sorted(range(len(notes)), key=lambda i: (notes[i].on, -notes[i].pitch))
    gs, cur, t0 = [], [], None
    for i in idx:
        if t0 is None or notes[i].on - t0 > eps:
            if cur: gs.append(cur)
            cur, t0 = [i], notes[i].on
        else: cur.append(i)
    if cur: gs.append(cur)
    return gs

def reg_targets(notes, K):
    ps = np.array([n.pitch for n in notes], float)
    return [float(np.percentile(ps, 100 * (1 - (v + 0.5) / K))) for v in range(K)]

# ───────────────────────────── Viterbi por capas ─────────────────────────────
def track_dp(notes, K, beam=48):
    """-> (asignación [voz|-1] por nota, coste total)."""
    if not notes: return [], 0.0
    reg = reg_targets(notes, K); gs = groups_of(notes)
    cls = lambda x: (x > 0) - (x < 0) if abs(x) <= 4 else 2 * ((x > 0) - (x < 0))
    states = [(0.0, (-1,) * K, (0,) * K, None)]
    for g in gs:
        cur = [(c, t, l, frozenset(), h) for c, t, l, h in states]
        for i in g:
            b = notes[i]; nxt = {}
            for c, t, l, used, h in cur:
                for v in list(range(K)) + [-1]:
                    if v >= 0 and v in used: continue
                    if v == -1: nc, nt, nl, nu = c + DROP, t, l, used
                    else:
                        if t[v] < 0: lc, di = start_cost(b, reg[v]), 0
                        else: lc, di = link_cost(notes[t[v]], l[v], b)
                        nc = c + lc; nt = t[:v] + (i,) + t[v + 1:]; nl = l[:v] + (di,) + l[v + 1:]; nu = used | {v}
                    key = (nt, tuple(cls(x) for x in nl), nu)
                    if key not in nxt or nxt[key][0] > nc: nxt[key] = (nc, nt, nl, nu, (h, i, v))
            cur = sorted(nxt.values(), key=lambda s: s[0])[:beam]
        # fin de grupo: fusionar por estado (sin `used`)
        merged = {}
        for c, t, l, used, h in cur:
            key = (t, tuple(cls(x) for x in l))
            if key not in merged or merged[key][0] > c: merged[key] = (c, t, l, h)
        states = sorted(merged.values(), key=lambda s: s[0])[:beam]
    c, t, l, h = states[0]; asg = [-1] * len(notes)
    while h is not None: h, i, v = h; asg[i] = v
    return asg, c

# ───────────────────────────── húngaro por grupo (línea base) ────────────────
def hungarian(C):
    """Asignación mínima para matriz n×m (n ≤ m). -> col asignada por fila."""
    n, m = len(C), len(C[0]); INF = 1e18
    u = [0.0] * (n + 1); v = [0.0] * (m + 1); p = [0] * (m + 1); way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i; j0 = 0; minv = [INF] * (m + 1); used = [False] * (m + 1)
        while True:
            used[j0] = True; i0 = p[j0]; delta = INF; j1 = 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = C[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]: minv[j] = cur; way[j] = j0
                    if minv[j] < delta: delta = minv[j]; j1 = j
            for j in range(m + 1):
                if used[j]: u[p[j]] += delta; v[j] -= delta
                else: minv[j] -= delta
            j0 = j1
            if p[j0] == 0: break
        while True:
            j1 = way[j0]; p[j0] = p[j1]; j0 = j1
            if j0 == 0: break
    res = [0] * n
    for j in range(1, m + 1):
        if p[j]: res[p[j] - 1] = j - 1
    return res

def track_greedy(notes, K):
    reg = reg_targets(notes, K); asg = [-1] * len(notes)
    tails = [-1] * K; lints = [0] * K; total = 0.0
    for g in groups_of(notes):
        m = len(g); C = []
        for i in g:
            row = []
            for v in range(K):
                row.append(start_cost(notes[i], reg[v]) if tails[v] < 0 else link_cost(notes[tails[v]], lints[v], notes[i])[0])
            row += [DROP] * m; C.append(row)
        col = hungarian(C)
        for r, i in enumerate(g):
            v = col[r]
            if v >= K: total += DROP; continue
            total += C[r][v]; asg[i] = v
            lints[v] = 0 if tails[v] < 0 else notes[i].pitch - notes[tails[v]].pitch; tails[v] = i
    return asg, total

# ───────────────────────────── K automático y poda ───────────────────────────
def max_poly(notes):
    ev = sorted([(n.on, 1) for n in notes] + [(n.off - 0.05, -1) for n in notes]); c = m = 0
    for _, d in ev: c += d; m = max(m, c)
    return m

def prune(notes, asg, min_notes=4, min_frac=0.04):
    cnt = {}
    for a in asg:
        if a >= 0: cnt[a] = cnt.get(a, 0) + 1
    keep = sorted(v for v, c in cnt.items() if c >= max(min_notes, min_frac * len(notes)))
    remap = {v: k for k, v in enumerate(keep)}
    return [remap.get(a, -1) for a in asg], len(keep)

def separate(notes, K="auto", method="dp", beam=48, kmax=6, do_prune=True):
    """-> (asg, K_efectivo, info)"""
    run = (lambda k: track_dp(notes, k, beam)) if method == "dp" else (lambda k: track_greedy(notes, k))
    info = {}
    if K == "auto":
        top = max(1, min(kmax, max_poly(notes))); best = None; costs = {}
        for k in range(1, top + 1):
            a, c = run(k); costs[k] = c + LAM_K * k
            if best is None or costs[k] < best[0]: best = (costs[k], k, a)
        _, K, asg = best; info["costs"] = costs
    else: asg, _ = run(int(K))
    if do_prune or K == "auto": asg, Ke = prune(notes, asg)
    else: Ke = int(K)
    info["K"] = Ke
    return asg, Ke, info

# ───────────────────────────── saliencia melódica ────────────────────────────
SAL_W = dict(reg=.30, step=.20, dur=.15, cov=.15, mov=.10, vel=.10)

def saliency(notes, asg, Ke):
    """-> lista de dict(score, componentes) por voz. Todas las componentes en 0-1."""
    vs = [sorted([notes[i] for i in range(len(notes)) if asg[i] == v], key=lambda n: n.on) for v in range(Ke)]
    means = [np.mean([n.pitch for n in vs_]) if vs_ else 0 for vs_ in vs]
    lo, hi = min(means), max(means); T = max(n.off for n in notes) - min(n.on for n in notes)
    vels = [np.mean([n.vel for n in vs_]) if vs_ else 0 for vs_ in vs]; vlo, vhi = min(vels), max(vels)
    out = []
    for v, ns in enumerate(vs):
        if len(ns) < 2: out.append(dict(score=0.0)); continue
        iv = np.array([b.pitch - a.pitch for a, b in zip(ns, ns[1:])])
        comp = dict(
            reg=(means[v] - lo) / (hi - lo) if hi > lo else 1.0,
            step=float(np.mean((np.abs(iv) >= 1) & (np.abs(iv) <= 2))),
            mov=float(np.mean(iv != 0)),
            cov=float(min(1.0, sum(n.dur for n in ns) / max(T, 1e-6))),
            vel=(vels[v] - vlo) / (vhi - vlo) if vhi > vlo else 0.5)
        d = np.round(np.array([n.dur for n in ns]) * 8).astype(int); _, c = np.unique(d, return_counts=True); pr = c / c.sum()
        comp["dur"] = float(min(1.0, -(pr * np.log(pr)).sum() / math.log(6)))
        comp["score"] = float(sum(SAL_W[k] * comp[k] for k in SAL_W)); out.append(comp)
    return out

def melody_voice(notes, asg, Ke):
    s = saliency(notes, asg, Ke); return int(np.argmax([x["score"] for x in s])), s

def voice_gaps(notes, asg, Ke, min_gap=2.0):
    out = {}
    for v in range(Ke):
        ns = sorted([notes[i] for i in range(len(notes)) if asg[i] == v], key=lambda n: n.on)
        out[v] = [(a.off, b.on) for a, b in zip(ns, ns[1:]) if b.on - a.off >= min_gap]
    return out

def analyze(notes, K="auto", method="dp", beam=48):
    asg, Ke, info = separate(notes, K, method, beam); mv, sal = melody_voice(notes, asg, Ke) if Ke else (-1, [])
    return dict(asg=asg, K=Ke, mel=mv, sal=sal, info=info)

# ───────────────────────────── datos sintéticos con verdad ───────────────────
CMAJ = [0, 2, 4, 5, 7, 9, 11]
def scale_pitches(lo, hi, pcs=CMAJ): return [p for p in range(lo, hi + 1) if p % 12 in pcs]
PROG = [(0, [0, 4, 7]), (5, [5, 9, 0]), (7, [7, 11, 2]), (9, [9, 0, 4]), (2, [2, 5, 9])]

def gen_satb(rnd, nslot=32):
    rng = dict(S=(60, 81), A=(55, 74), T=(48, 69), B=(38, 62)); order = ["B", "T", "A", "S"]
    prev = dict(S=67, A=62, T=55, B=45); slots = []; lab = {}
    for s in range(nslot):
        root, pcs = rnd.choice(PROG); low = 0; row = {}
        for v in order:
            lo, hi = rng[v]; c = [p for p in range(max(lo, low + 1), hi + 1) if (p % 12) in [x % 12 for x in pcs]]
            if v == "B": c = [p for p in range(lo, hi + 1) if p % 12 == root % 12]
            if not c: c = [min(hi, low + 1)]
            w = [math.exp(-abs(p - prev[v]) / 2.5) for p in c]
            if rnd.random() < 0.3 and prev[v] in c and v != "B": row[v] = prev[v]
            else: row[v] = rnd.choices(c, weights=w)[0]
            low = row[v]
        for v in order: prev[v] = row[v]
        slots.append(row)
    notes = []; lab = {}
    for vi, v in enumerate(["S", "A", "T", "B"]):
        s = 0
        while s < nslot:
            e = s + 1
            while e < nslot and slots[e][v] == slots[s][v]: e += 1
            n = Note(float(s), (e - s) * 0.97, slots[s][v], 80 + (8 if v == "S" else 0)); notes.append(n); lab[id(n)] = vi; s = e
    return notes, lab, 0   # voz melódica = 0 (S)

def gen_fugue(rnd, T=32.0):
    notes, lab = [], {}; sc = scale_pitches(46, 84)
    for v in range(3):
        P = [11.0, 17.0, 23.0][v] * rnd.uniform(0.9, 1.1); ph = rnd.uniform(0, 6.28); cen = 64 + rnd.uniform(-2, 2); amp = rnd.uniform(8, 11)
        t = rnd.choice([0.0, 0.5]) if v else 0.0
        while t < T:
            d = rnd.choice([0.5, 1.0, 1.0, 1.0, 2.0]); target = cen + amp * math.sin(2 * math.pi * t / P + ph)
            p = min(sc, key=lambda x: abs(x - target - rnd.gauss(0, 1.2)))
            n = Note(t, d * 0.95, p, 80); notes.append(n); lab[id(n)] = v; t += d
    return notes, lab, None

def gen_melarp(rnd, cross=False, nbar=8):
    lo, hi = (60, 70) if cross else (66, 77); sc = scale_pitches(lo, hi); notes, lab = [], {}
    i = len(sc) // 2; t = 0.0
    while t < nbar * 4:
        d = rnd.choice([1.0, 1.0, 2.0, 0.5, 0.5, 1.5]); d = min(d, nbar * 4 - t)
        i = max(0, min(len(sc) - 1, i + rnd.choice([-2, -1, -1, 0, 1, 1, 2, 3, -3])))
        n = Note(t, d * 0.95, sc[i], 90); notes.append(n); lab[id(n)] = 0; t += d
    tones = [p for p in range(36, 90) if p % 12 in (0, 4, 7)]
    base = 14 if cross else 8
    for b in range(nbar):
        root, pcs = PROG[b % 4 if b % 4 < 4 else 0]; ct = [p for p in range(36, 90) if p % 12 in [x % 12 for x in pcs]]
        s = min(range(len(ct)), key=lambda k: abs(ct[k] - (50 if not cross else 52)))
        pat = [0, 1, 2, 3, 4, 3, 2, 1] if cross else [0, 1, 2, 1, 0, 1, 2, 1]
        for k, o in enumerate(pat):
            n = Note(b * 4 + k * 0.5, 0.48, ct[min(len(ct) - 1, s + o)], 65); notes.append(n); lab[id(n)] = 1
    return notes, lab, 0

CASES = {"satb": (gen_satb, "coral SATB"), "fuga3": (gen_fugue, "fuga 3 voces con cruces"),
         "mel+arp": (lambda r: gen_melarp(r, False), "melodía + arpegio por debajo"),
         "mel+arp×": (lambda r: gen_melarp(r, True), "melodía + arpegio que la cruza")}

def cross_rate(notes, lab, mv):
    top = {id(n) for n in skyline(notes)}; mel = [n for n in notes if lab[id(n)] == mv]
    return 1 - sum(id(n) in top for n in mel) / max(1, len(mel))

# ───────────────────────────── métricas ──────────────────────────────────────
def key_of(n): return (round(n.on * 100), n.pitch)

def f1(pred, truth):
    tp = len(pred & truth); p = tp / max(1, len(pred)); r = tp / max(1, len(truth))
    return 0.0 if tp == 0 else 2 * p * r / (p + r)

def voice_acc(notes, asg, lab, Kt):
    """Exactitud de asignación con la mejor permutación de etiquetas."""
    Kp = max(max(asg) + 1, Kt) if asg else Kt; best = 0
    for perm in itertools.permutations(range(Kp), Kt):
        best = max(best, sum(1 for n, a in zip(notes, asg) if a >= 0 and a in perm and perm.index(a) == lab[id(n)]))
    return best / max(1, len(notes))

def run_msh(notes):
    """midi_split_harmony por CLI. -> set de claves melódicas, o None si no funciona."""
    d = tempfile.mkdtemp(); f = os.path.join(d, "in.mid"); write_notes(f, [notes])
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, "midi_split_harmony.py"), f, "--out-dir", d, "--output", "x"],
                           capture_output=True, text=True, timeout=120)
        out = os.path.join(d, "x_split.mid")
        if r.returncode != 0 or not os.path.exists(out): return None
        info = read_notes(out); tr = sorted({n.track for n in info["notes"]})
        names = info["names"]; mt = next((t for t in tr if "mel" in names.get(t, "").lower()), tr[0] if tr else None)
        return {key_of(n) for n in info["notes"] if n.track == mt}
    except Exception: return None

def evaluate(reps=8, beam=32, with_msh=True, seed0=0, verbose=True):
    rows = {}; msh_ok = with_msh
    for case, (gen, desc) in CASES.items():
        acc = dict(sky=[], msh=[], vs=[], vs_auto=[], greedy=[], acc_vs=[], acc_auto=[], acc_greedy=[], kok=[], cross=[], mel_voice_ok=[])
        for r in range(reps):
            rnd = random.Random(seed0 + zlib.crc32(case.encode()) % 997 + r); notes, lab, mv = gen(rnd)
            notes.sort(key=lambda n: (n.on, n.pitch)); Kt = len(set(lab.values()))
            if mv is not None:
                truth = {key_of(n) for n in notes if lab[id(n)] == mv}
                acc["sky"].append(f1({key_of(n) for n in skyline(notes)}, truth)); acc["cross"].append(cross_rate(notes, lab, mv))
                if msh_ok:
                    m = run_msh(notes)
                    if m is None: msh_ok = False
                    else: acc["msh"].append(f1(m, truth))
            for name, K, meth in (("vs", Kt, "dp"), ("vs_auto", "auto", "dp"), ("greedy", Kt, "greedy")):
                a = analyze(notes, K, meth, beam)
                if mv is not None and name != "vs_auto" or (mv is not None and name == "vs_auto"):
                    acc[name].append(f1({key_of(notes[i]) for i in range(len(notes)) if a["asg"][i] == a["mel"]}, truth))
                if name == "vs": acc["acc_vs"].append(voice_acc(notes, a["asg"], lab, Kt))
                if name == "vs_auto": acc["acc_auto"].append(voice_acc(notes, a["asg"], lab, Kt)); acc["kok"].append(float(a["K"] == Kt))
                if name == "greedy": acc["acc_greedy"].append(voice_acc(notes, a["asg"], lab, Kt))
        rows[case] = {k: (float(np.mean(v)) if v else None) for k, v in acc.items()}
    if verbose:
        f = lambda x: "  n/d " if x is None else f"{x:6.3f}"
        print(f"{'caso':<10}│ cruce │ F1 melodía: skyline  msh   vs(K)  vs(auto) greedy │ acc. voces: vs(K) vs(auto) greedy │ K auto ok")
        for c, r in rows.items():
            print(f"{c:<10}│{f(r['cross'])}│            {f(r['sky'])} {f(r['msh'])} {f(r['vs'])} {f(r['vs_auto'])}  {f(r['greedy'])} │"
                  f"          {f(r['acc_vs'])} {f(r['acc_auto'])} {f(r['acc_greedy'])} │ {f(r['kok'])}")
        if not msh_ok: print("(midi_split_harmony no disponible o falló: columna msh = n/d)")
    return rows

# ───────────────────────────── CLI ───────────────────────────────────────────
def load(path):
    info = read_notes(path)
    if not info["notes"]: die("el MIDI no contiene notas")
    return info

def cmd_split(a):
    info = load(a.midi); ns = info["notes"]; K = "auto" if a.voices == "auto" else int(a.voices)
    r = analyze(ns, K, a.method, a.beam); asg, Ke = r["asg"], r["K"]
    tracks = [[ns[i] for i in range(len(ns)) if asg[i] == v] for v in range(Ke)]
    names = [f"voz {v+1}" + (" (melodía)" if v == r["mel"] else "") for v in range(Ke)]
    un = [ns[i] for i in range(len(ns)) if asg[i] < 0]
    if un: tracks.append(un); names.append("sin asignar")
    write_notes(a.out, tracks, bpm=info["bpm"], ts=info["ts"], names=names)
    print(f"{a.out}: K={Ke} · método {a.method} · melodía = voz {r['mel']+1} · sin asignar {len(un)}")
    for v, s in enumerate(r["sal"]):
        print(f"  voz {v+1}: notas {len(tracks[v]):4d}  saliencia {s['score']:.2f}  " + " ".join(f"{k}={s[k]:.2f}" for k in SAL_W if k in s))
    for v, g in voice_gaps(ns, asg, Ke).items():
        if g: print(f"  voz {v+1} calla: " + ", ".join(f"{x:.1f}–{y:.1f}" for x, y in g[:6]) + " (pulsos)")

def cmd_melody(a):
    info = load(a.midi); ns = info["notes"]; r = analyze(ns, "auto", "dp", a.beam)
    mel = [ns[i] for i in range(len(ns)) if r["asg"][i] == r["mel"]]
    write_notes(a.out, [mel], bpm=info["bpm"], ts=info["ts"], names=["melodía"])
    print(f"{a.out}: {len(mel)} notas de {len(ns)} (K={r['K']}, voz {r['mel']+1})")

def cmd_compare(a):
    info = load(a.midi); ns = info["notes"]; r = analyze(ns, "auto", "dp", a.beam)
    vsm = {key_of(ns[i]) for i in range(len(ns)) if r["asg"][i] == r["mel"]}; sky = {key_of(n) for n in skyline(ns)}
    def agree(x, y): return f"{len(x & y)} comunes · Jaccard {len(x & y) / max(1, len(x | y)):.2f} · F1 {f1(x, y):.2f}"
    print(f"notas {len(ns)} · K estimado {r['K']} · melodía voice_stream {len(vsm)} notas · skyline {len(sky)} notas")
    print("voice_stream vs skyline:", agree(vsm, sky))
    m = run_msh(ns)
    if m is None: print("midi_split_harmony: no disponible/falló (se compara solo con skyline)")
    else: print(f"midi_split_harmony: {len(m)} notas;  vs voice_stream:", agree(vsm, m), "·  vs skyline:", agree(sky, m))

def cmd_eval(a): evaluate(a.reps, a.beam, not a.no_msh)

def selftest():
    rows = evaluate(reps=8, beam=32, with_msh=True); bad = []
    chk = lambda ok, msg: (print(("OK   " if ok else "FALLA ") + msg), None if ok else bad.append(msg))
    x = rows["mel+arp×"]
    chk(x["cross"] > 0.15, f"el caso de cruce realmente cruza (nota más aguda ≠ melodía en {x['cross']:.0%} de las notas melódicas)")
    chk(x["sky"] < 0.9, f"skyline falla en el cruce (F1 {x['sky']:.3f})")
    chk(x["vs"] > x["sky"] + 0.25, f"voice_stream(K) mejora al skyline en cruce: {x['vs']:.3f} vs {x['sky']:.3f}")
    chk(x["vs_auto"] > x["sky"] + 0.25, f"voice_stream(auto) mejora al skyline en cruce: {x['vs_auto']:.3f}")
    chk(rows["satb"]["acc_vs"] >= 0.8, f"SATB: exactitud de voces {rows['satb']['acc_vs']:.3f} ≥ 0.80")
    chk(rows["satb"]["vs"] >= 0.9, f"SATB: F1 melodía {rows['satb']['vs']:.3f} ≥ 0.90")
    chk(rows["fuga3"]["acc_vs"] >= 0.40, f"fuga con cruces (caso DIFÍCIL, débil): exactitud {rows['fuga3']['acc_vs']:.3f} ≥ 0.40 (azar≈0.33)")
    chk(rows["satb"]["acc_vs"] > rows["satb"]["acc_greedy"], f"DP global > húngaro local en SATB ({rows['satb']['acc_vs']:.3f} vs {rows['satb']['acc_greedy']:.3f})")
    global W_VEL; w0 = W_VEL; W_VEL = 0.0; nv = evaluate(reps=8, beam=32, with_msh=False, verbose=False)["mel+arp×"]; W_VEL = w0
    chk(nv["vs"] > nv["sky"], f"INFO sin cue de velocidad (W_VEL=0) en cruce: F1 {nv['vs']:.3f} vs skyline {nv['sky']:.3f} (la ventaja depende en buena parte de la dinámica)")
    chk(np.mean([r["kok"] for r in rows.values()]) >= 0.5, f"K automático acierta en {np.mean([r['kok'] for r in rows.values()]):.0%} de los casos")
    # hungarian correcto frente a fuerza bruta
    rr = np.random.RandomState(3); ok = True
    for _ in range(30):
        C = rr.rand(4, 6).tolist(); h = hungarian(C); cst = sum(C[i][h[i]] for i in range(4))
        bf = min(sum(C[i][p[i]] for i in range(4)) for p in itertools.permutations(range(6), 4)); ok &= abs(cst - bf) < 1e-9
    chk(ok, "húngaro propio = fuerza bruta en 30 matrices 4×6")
    if bad: print(f"selftest FALLÓ ({len(bad)})"); sys.exit(1)
    print("selftest OK")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for nm in ("split", "melody", "compare"):
        p = sp.add_parser(nm); p.add_argument("midi"); p.add_argument("--beam", type=int, default=48)
        if nm != "compare": p.add_argument("-o", "--out", required=True)
        if nm == "split": p.add_argument("--voices", default="auto"); p.add_argument("--method", choices=["dp", "greedy"], default="dp")
    e = sp.add_parser("eval"); e.add_argument("--reps", type=int, default=8); e.add_argument("--beam", type=int, default=32); e.add_argument("--no-msh", action="store_true")
    sp.add_parser("selftest")
    a = ap.parse_args()
    {"split": cmd_split, "melody": cmd_melody, "compare": cmd_compare, "eval": cmd_eval}.get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    main()
