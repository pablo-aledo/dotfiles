#!/usr/bin/env python3
"""
grammar_induce.py — Grammar Induce: inducción de gramáticas melódicas
INVARIANTES A LA TRANSPOSICIÓN, con criterio MDL y tolerancia a la variación
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
grammar_transformer / grammar_composer / grammar_sampler / harvester /
leitmotif_analyst usan Re-Pair sobre tokens (altura, duración): solo ve
igualdad EXACTA (la misma frase una 3ª más alta es otra cosa), es voraz y no
decide cuándo una regla DEJA de compensar. Aquí:
  [1] Tokens RELATIVOS: (intervalo respecto a la nota previa, IOI cuantizado).
      Una frase repetida en otra altura es la MISMA regla; se informa el
      desplazamiento (transposición) de cada aparición.
  [2] Criterio MDL: una regla solo se crea si reduce la longitud de descripción
      total (secuencia + reglas) en bits.
  [3] Niveles de abstracción (--abstract):
        exact    (intervalo, IOI)
        contour  (signo + tamaño: unísono/grado/salto, IOI corto/largo):
                 reconoce la VARIACIÓN del mismo gesto.
  [4] Cada no terminal guarda las REALIZACIONES concretas observadas (con sus
      cuentas): es una gramática probabilística de sustitución. `sample`
      regenera una melodía eligiendo realizaciones ∝ cuentas^(1/T), de modo que
      una frase vuelve variada pero reconocible.
Es complementario (no sustituye) a pattern_discovery.py (SIATEC, puntos
(tiempo,altura)): aquello descubre motivos; esto da una GRAMÁTICA jerárquica
generativa sobre ellos.

Modos de uso
  learn    obra.mid [--abstract exact|contour] [--min-count 2] [--json g.json]
  sample   obra.mid -o nueva.mid [--abstract contour] [--temp 1.0] [--seed 1]
  selftest
Solo mido + numpy (vía mu_core).
"""
import argparse, json, math, random, sys
from collections import Counter, defaultdict
from mu_core import read_notes, write_notes, skyline, Note, die

Q = 0.25   # cuantización de IOI (pulsos)

def tokens_of(notes):
    sky = skyline(notes)
    toks = []
    for i, n in enumerate(sky):
        ioi = (sky[i + 1].on - n.on) if i + 1 < len(sky) else n.dur
        d = max(1, round(ioi / Q))
        iv = 0 if i == 0 else n.pitch - sky[i - 1].pitch
        toks.append((iv, d))
    return sky, toks

def abstract_tok(t, mode):
    iv, d = t
    if mode == "exact": return t
    mag = 0 if iv == 0 else (1 if abs(iv) <= 2 else 2)
    return ((mag if iv >= 0 else -mag), 0 if d <= 2 else 1)

def dl_bits(nsym_seq, nrules, alphabet):
    return (nsym_seq + 2 * nrules) * math.log2(max(2, alphabet))

def induce(toks, mode="exact", min_count=2):
    """Re-Pair con parada MDL. -> dict(seq, rules, spans, dl0, dl1)"""
    ab = [abstract_tok(t, mode) for t in toks]
    alpha = {a: i for i, a in enumerate(sorted(set(ab)))}
    seq = [alpha[a] for a in ab]
    spans = [(i, i + 1) for i in range(len(seq))]      # tramo de notas de cada símbolo
    nxt = len(alpha); rules = {}
    dl0 = dl_bits(len(seq), 0, nxt)
    while True:
        cnt, last_pos = Counter(), {}
        for i in range(len(seq) - 1):
            p = (seq[i], seq[i + 1])
            if last_pos.get(p, -9) == i - 1 and seq[i] == seq[i + 1]:
                last_pos[p] = -9; continue          # solapamiento aa|a
            cnt[p] += 1; last_pos[p] = i
        if not cnt: break
        p, c = max(cnt.items(), key=lambda kv: (kv[1], -min(kv[0])))
        if c < max(2, min_count): break
        before = dl_bits(len(seq), len(rules), nxt)
        after = dl_bits(len(seq) - c, len(rules) + 1, nxt + 1)
        if after >= before: break
        rules[nxt] = p
        ns, nsp, i = [], [], 0
        while i < len(seq):
            if i + 1 < len(seq) and (seq[i], seq[i + 1]) == p:
                ns.append(nxt); nsp.append((spans[i][0], spans[i + 1][1])); i += 2
            else:
                ns.append(seq[i]); nsp.append(spans[i]); i += 1
        seq, spans = ns, nsp; nxt += 1
    return dict(seq=seq, spans=spans, rules=rules, alpha={v: k for k, v in alpha.items()},
                dl0=dl0, dl1=dl_bits(len(seq), len(rules), nxt), ntok=len(toks))

def expand(sym, rules, out):
    if sym in rules:
        for s in rules[sym]: expand(s, rules, out)
    else: out.append(sym)

def occurrences(g, toks, sky):
    """no terminal -> lista de (inicio_nota, nº_notas, transposición_vs_1ª, tokens concretos)"""
    occ = defaultdict(list)
    for sym, (a, b) in zip(g["seq"], g["spans"]):
        if sym in g["rules"]: occ[sym].append((a, b))
    # las apariciones anidadas también cuentan: reconstruye por expansión
    full = defaultdict(list)
    def walk(sym, a):
        if sym in g["rules"]:
            sub = []; expand(sym, g["rules"], sub); full[sym].append((a, a + len(sub)))
            x, y = g["rules"][sym]
            la = []; expand(x, g["rules"], la); walk(x, a); walk(y, a + len(la))
    for sym, (a, b) in zip(g["seq"], g["spans"]): walk(sym, a)
    res = {}
    for sym, lst in full.items():
        base = sky[lst[0][0]].pitch if lst else 0
        res[sym] = [(a, b - a, sky[a].pitch - base, tuple(toks[a:b])) for a, b in lst]
    return res

def rule_text(sym, g):
    out = []; expand(sym, g["rules"], out)
    return " ".join(_tk(g["alpha"][x]) for x in out)

def _tk(a):
    return "%+d/%g" % (a[0], a[1] * Q)

def cmd_learn(a, notes=None):
    info = read_notes(a.midi); sky, toks = tokens_of(info["notes"])
    g = induce(toks, a.abstract, a.min_count)
    occ = occurrences(g, toks, sky)
    print(f"{len(sky)} notas · modo {a.abstract} · {len(g['rules'])} reglas · "
          f"DL {g['dl0']:.0f} → {g['dl1']:.0f} bits ({100*(1-g['dl1']/g['dl0']):.1f}% menos)")
    bb = info["bar_beats"]
    for sym in sorted(occ, key=lambda s: -len(occ[s]) * occ[s][0][1])[:a.top]:
        o = occ[sym]
        reals = Counter(x[3] for x in o)
        tr = sorted({x[2] % 12 for x in o})
        print(f"  R{sym}: {rule_text(sym, g)}  ×{len(o)}  notas={o[0][1]}  realizaciones={len(reals)}  "
              f"transposiciones(mod12)={tr}  compases={sorted({int(sky[x[0]].on//bb)+1 for x in o})[:8]}")
    if a.json:
        json.dump(dict(rules={str(k): v for k, v in g["rules"].items()}, dl=[g["dl0"], g["dl1"]],
                       root=g["seq"]), open(a.json, "w"), indent=1)

def realizations(g, toks):
    """terminal/no terminal -> Counter de secuencias concretas"""
    R = defaultdict(Counter)
    for sym, (a, b) in zip(g["seq"], g["spans"]):
        R[sym][tuple(toks[a:b])] += 1
    def walk(sym, a):
        if sym in g["rules"]:
            sub = []; expand(sym, g["rules"], sub)
            R[sym][tuple(toks[a:a + len(sub)])] += 0   # asegurar clave
            x, y = g["rules"][sym]; la = []; expand(x, g["rules"], la)
            walk(x, a); walk(y, a + len(la))
    for sym, (a, b) in zip(g["seq"], g["spans"]): walk(sym, a)
    # cuentas reales de cada no terminal anidado
    cnt = defaultdict(Counter)
    def walk2(sym, a):
        sub = []; expand(sym, g["rules"], sub)
        cnt[sym][tuple(toks[a:a + len(sub)])] += 1
        if sym in g["rules"]:
            x, y = g["rules"][sym]; la = []; expand(x, g["rules"], la)
            walk2(x, a); walk2(y, a + len(la))
    for sym, (a, b) in zip(g["seq"], g["spans"]): walk2(sym, a)
    return cnt

def cmd_sample(a):
    rnd = random.Random(a.seed)
    info = read_notes(a.midi); sky, toks = tokens_of(info["notes"])
    g = induce(toks, a.abstract, a.min_count); cnt = realizations(g, toks)
    out_toks = []
    for sym in g["seq"]:
        c = cnt[sym]; items = list(c.items())
        w = [max(v, 1e-9) ** (1.0 / max(a.temp, 1e-3)) for _, v in items]
        out_toks += list(rnd.choices([k for k, _ in items], weights=w)[0])
    p0 = sky[0].pitch; lo, hi = min(n.pitch for n in sky), max(n.pitch for n in sky)
    notes, t, p = [], 0.0, p0
    for i, (iv, d) in enumerate(out_toks):
        p = p + iv
        while p > hi: p -= 12
        while p < lo: p += 12
        notes.append(Note(t, d * Q * 0.95, p, 80)); t += d * Q
    write_notes(a.out, [notes], bpm=info["bpm"], ts=info["ts"])
    print(f"escrito {a.out}: {len(notes)} notas ({len(g['rules'])} reglas, T={a.temp})")

def selftest():
    import os, tempfile
    motif = [0, 2, 4, 2, 0, -1, 0]
    notes, t = [], 0.0
    start = 60
    for rep, shift in enumerate([0, 3, 0, 5, 0, 2, 7, 0]):     # el mismo motivo en otras alturas
        p = start + shift
        for k, iv in enumerate(motif):
            p += iv if k else 0
            notes.append(Note(t, 0.45, p, 80)); t += 0.5
        for q in (67, 65):                                       # relleno distinto cada vez
            notes.append(Note(t, 0.45, q + rep % 3, 80)); t += 0.5
    d = tempfile.mkdtemp(); f = os.path.join(d, "t.mid"); write_notes(f, [notes])
    info = read_notes(f); sky, toks = tokens_of(info["notes"])
    g = induce(toks, "exact"); occ = occurrences(g, toks, sky)
    assert g["rules"] and g["dl1"] < g["dl0"], "MDL no reduce"
    best = max(occ, key=lambda s: len(occ[s]) * occ[s][0][1])
    trs = {x[2] for x in occ[best]}
    assert len(occ[best]) >= 4 and len(trs) >= 3, "debe reutilizar la regla a varias alturas"
    gc = induce(toks, "contour"); assert gc["dl1"] <= g["dl1"] + 1e-9 or len(gc["rules"]) >= 1
    class A: pass
    a = A(); a.midi, a.out, a.abstract, a.min_count, a.temp, a.seed = f, os.path.join(d, "o.mid"), "contour", 2, 1.0, 3
    cmd_sample(a)
    assert len(read_notes(a.out)["notes"]) > 10
    print(f"selftest OK: regla ×{len(occ[best])} a {len(trs)} alturas distintas; "
          f"DL {g['dl0']:.0f}→{g['dl1']:.0f} bits")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for c in ("learn", "sample"):
        p = sp.add_parser(c); p.add_argument("midi")
        p.add_argument("--abstract", choices=["exact", "contour"], default="exact")
        p.add_argument("--min-count", type=int, default=2)
        if c == "learn": p.add_argument("--json"); p.add_argument("--top", type=int, default=12)
        else:
            p.add_argument("-o", "--out", required=True); p.add_argument("--temp", type=float, default=1.0)
            p.add_argument("--seed", type=int, default=0)
    sp.add_parser("selftest")
    a = ap.parse_args()
    {"learn": cmd_learn, "sample": cmd_sample}.get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    main()
