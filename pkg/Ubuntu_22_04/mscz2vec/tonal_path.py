#!/usr/bin/env python3
"""
tonal_path.py — Tonal Path: modulación como CAMINO DE COSTE MÍNIMO en un grafo
de acordes (una sola formulación para todas las técnicas)
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
tonicizer.py modela cada técnica de modulación (pivote, nota común, cromática,
enarmónica…) con una lógica ad hoc y el usuario elige a ojo; tonicization_engine
y modulator repiten el planteamiento. Aquí todas son el MISMO problema:
    ir de A:I a B:V7→I pasando por n acordes intermedios
con el mismo coste y una diferencia: qué aristas/nodos permite cada técnica.
  COSTE de arista  = conducción de voces (semitonos mínimos entre conjuntos de
                     clases de altura, asignación óptima) + preferencia de
                     movimiento de fundamental (5ª descendente = 0, tritono = alto).
  COSTE de nodo    = penalización por acorde que no es diatónico de A ni de B.
  RESTRICCIONES    pivot: fase A→B con un acorde común a ambas tonalidades ·
                   common_tone: cada paso comparte ≥1 nota · chromatic: se
                   permiten acordes ajenos a bajo coste · enharmonic: pasa por
                   una 7ª disminuida · direct: sin acordes intermedios.
  `auto` ejecuta todas y ordena por coste total (DP exacta por capas, n=0..N,
  con λ por acorde para no alargar sin necesidad). Además: distancia entre
  tonalidades (quintas + notas distintas) para decidir si hace falta puente.
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  bridge    --from C --to E [--technique auto|pivot|common_tone|chromatic|enharmonic|direct]
            [--max-n 5] [--midi-out puente.mid] [--json F]
  distance  --from C --to F#m
  selftest
Tonalidades: «C», «F#m», «Bb»… Salida: progresión en sintaxis --chords de la suite.
Salida: rc 0 ok · 1 error
"""
import argparse, functools, itertools, json, sys
from mu_core import write_notes, Note, NOTE_NAMES, _NAME2PC, die

QI = {"": (0, 4, 7), "m": (0, 3, 7), "dim": (0, 3, 6), "7": (0, 4, 7, 10), "dim7": (0, 3, 6, 9)}
ROOT_COST = {5: 0.0, 9: 0.3, 7: 0.4, 3: 0.5, 4: 0.6, 8: 0.6, 2: 0.8, 10: 0.8, 11: 1.0, 1: 1.2, 0: 1.5, 6: 1.6}
NODES = [(r, q) for r in range(12) for q in QI]

def pcs(c): return tuple((c[0] + i) % 12 for i in QI[c[1]])
def name(c): return NOTE_NAMES[c[0]] + c[1]
def parse_key(s):
    s = s.strip()
    return (_NAME2PC[s[:-1]], "minor") if s.endswith("m") else (_NAME2PC[s], "major")
def kname(k): return NOTE_NAMES[k[0]] + ("m" if k[1] == "minor" else "")

def diatonic(key):
    t, mode = key
    if mode == "major":
        d = [(0, ""), (2, "m"), (4, "m"), (5, ""), (7, ""), (9, "m"), (11, "dim"), (7, "7")]
    else:
        d = [(0, "m"), (2, "dim"), (3, ""), (5, "m"), (7, "m"), (7, ""), (8, ""), (10, ""), (7, "7"), (11, "dim"), (11, "dim7")]
    return {((t + r) % 12, q) for r, q in d}

def tonic(key): return (key[0], "" if key[1] == "major" else "m")
def dom7(key): return ((key[0] + 7) % 12, "7")

@functools.lru_cache(maxsize=None)
def vl(a, b):
    """Semitonos mínimos entre dos acordes (asignación óptima, distancia circular)."""
    A, B = list(pcs(a)), list(pcs(b))
    n = max(len(A), len(B)); A += A[:n - len(A)]; B += B[:n - len(B)]   # duplicar para igualar
    best = 99
    for perm in itertools.permutations(range(n)):
        s = sum(min((A[i] - B[p]) % 12, (B[p] - A[i]) % 12) for i, p in enumerate(perm))
        best = min(best, s)
    return best

def fifths_dist(r1, r2):
    """Distancia en el círculo de quintas entre dos fundamentales (0..6)."""
    d = ((r1 - r2) * 7) % 12
    return min(d, 12 - d)

@functools.lru_cache(maxsize=None)
def edge_cost(a, b):
    """voz-guía (semitonos) + preferencia de movimiento de fundamental + salto tonal
    (pasos en el círculo de quintas: caminar por quintas es barato, saltar al tritono no)."""
    return 1.0 * vl(a, b) + 1.2 * ROOT_COST[(b[0] - a[0]) % 12] + 0.8 * fifths_dist(a[0], b[0])

TECH = {  # penalización de acorde ajeno a ambas tonalidades; restricciones
    "pivot": dict(out=99.0), "common_tone": dict(out=1.0), "chromatic": dict(out=0.4),
    "enharmonic": dict(out=1.2), "direct": dict(out=99.0)}

def bridge(A, B, technique, max_n=5, lam=0.7):
    dA, dB = diatonic(A), diatonic(B); start, d7, endc = tonic(A), dom7(B), tonic(B)
    cfg = TECH[technique]
    def node_cost(c): return 0.0 if (c in dA or c in dB) else cfg["out"]
    def allowed(c, phase):
        if technique == "pivot": return c in (dA if phase == 0 else dB)
        return True
    best = None
    ns = [0] if technique == "direct" else range(1, max_n + 1)
    for n in ns:
        # estados (acorde, fase, visitó_dim7); capas = acordes intermedios
        layer = {(start, 0, False): (0.0, [start])}
        for _ in range(n):
            new = {}
            for (c, ph, dm), (cost, path) in layer.items():
                for x in NODES:
                    for ph2 in ((ph, 1) if technique == "pivot" and ph == 0 and c in dA and c in dB else (ph,)):
                        if technique == "pivot" and ph2 != ph and x not in dB: continue
                        if not allowed(x, ph2): continue
                        if technique == "common_tone" and not set(pcs(c)) & set(pcs(x)): continue
                        if x == c: continue
                        v = cost + edge_cost(c, x) + node_cost(x)
                        k = (x, ph2, dm or x[1] == "dim7")
                        if k not in new or v < new[k][0]: new[k] = (v, path + [x])
            layer = new
        for (c, ph, dm), (cost, path) in layer.items():
            if technique == "pivot" and n > 0 and ph == 0 and not (c in dA and c in dB): continue
            if technique == "enharmonic" and not dm: continue
            seq = path + [d7, endc]
            tot = cost + edge_cost(c, d7) + edge_cost(d7, endc) + lam * n
            if technique == "common_tone" and not set(pcs(c)) & set(pcs(d7)): continue
            if best is None or tot < best[0]: best = (tot, seq)
    return best

def roman(c, key):
    t, mode = key; deg = (c[0] - t) % 12
    names = ["I", "bII", "II", "bIII", "III", "IV", "#IV", "V", "bVI", "VI", "bVII", "VII"]
    r = names[deg]
    if c[1] in ("m", "dim", "m7"): r = r.lower()
    return r + {"dim": "°", "dim7": "°7", "7": "7"}.get(c[1], "")

def key_distance(A, B):
    pa = {(A[0] + i) % 12 for i in ([0, 2, 4, 5, 7, 9, 11] if A[1] == "major" else [0, 2, 3, 5, 7, 8, 10])}
    pb = {(B[0] + i) % 12 for i in ([0, 2, 4, 5, 7, 9, 11] if B[1] == "major" else [0, 2, 3, 5, 7, 8, 10])}
    rel = lambda k: k[0] if k[1] == "major" else (k[0] + 3) % 12
    f = lambda pc: (pc * 7) % 12
    d5 = min((f(rel(A)) - f(rel(B))) % 12, (f(rel(B)) - f(rel(A))) % 12)
    return dict(notas_distintas=len(pa ^ pb) // 2, quintas=d5, modo_distinto=A[1] != B[1])

def run(A, B, technique, max_n):
    names = list(TECH) if technique == "auto" else [technique]
    res = []
    for t in names:
        r = bridge(A, B, t, max_n)
        if r: res.append(dict(technique=t, cost=round(r[0], 2), chords=[name(c) for c in r[1]],
                              roman=[roman(c, B) for c in r[1]], _raw=r[1]))
    res.sort(key=lambda x: x["cost"]); return res

def cmd_bridge(a):
    A, B = parse_key(a.__dict__["from"]), parse_key(a.to); d = key_distance(A, B)
    print(f"{kname(A)} → {kname(B)} · notas distintas {d['notas_distintas']} · {d['quintas']} quintas"
          + (" · cambio de modo" if d["modo_distinto"] else ""))
    res = run(A, B, a.technique, a.max_n)
    if not res: die("sin camino con esa técnica (prueba --technique auto o --max-n mayor)")
    rec = next((r for r in res if r["technique"] != "direct"), res[0])
    for r in res:
        mark = "★" if r is rec else (" (referencia: salto sin puente)" if r["technique"] == "direct" else " ")
        print(f"{mark if mark=='★' else ' '}[{r['technique']:<11}] coste {r['cost']:>5}: " + " ".join(r["chords"])
              + "\n              " + " ".join(r["roman"]) + f"  (romanos en {kname(B)})" + ("" if mark == "★" else mark))
    if a.midi_out:
        trk, t = [], 0.0
        for c in rec["_raw"]:
            for p in pcs(c): trk.append(Note(t, 3.8, 48 + (p - 48) % 12 + (12 if p != c[0] else 0), 70))
            t += 4.0
        write_notes(a.midi_out, [trk], names=["bridge"])
    if a.json: json.dump([{k: v for k, v in r.items() if k != "_raw"} for r in res], open(a.json, "w"), indent=1, ensure_ascii=False)
    return 0

def cmd_distance(a):
    print(json.dumps(key_distance(parse_key(a.__dict__["from"]), parse_key(a.to)), ensure_ascii=False)); return 0

def selftest():
    C, G, Fs, E = (0, "major"), parse_key("G"), parse_key("F#"), parse_key("E")
    ok = True
    def chk(msg, cond):
        nonlocal ok; ok &= bool(cond); print(("  OK  " if cond else " FALLO ") + msg)
    piv = bridge(C, G, "pivot")
    chk(f"pivote C→G existe y el acorde de giro es diatónico en ambas ({[name(c) for c in piv[1]]})",
        piv and any(c in diatonic(C) and c in diatonic(G) for c in piv[1][1:-2] or piv[1][1:2]))
    chk("pivote C→F# no existe (no comparten ningún acorde diatónico)", bridge(C, Fs, "pivot") is None)
    en = bridge(C, E, "enharmonic")
    chk(f"enarmónica C→E pasa por 7ª disminuida ({[name(c) for c in en[1]]})", en and any(c[1] == "dim7" for c in en[1]))
    ct = bridge(C, Fs, "common_tone")
    chk("nota común: cada paso comparte ≥1 clase de altura",
        ct and all(set(pcs(x)) & set(pcs(y)) for x, y in zip(ct[1][:-1], ct[1][1:-1])))
    chk("todas terminan V7→I de la tonalidad destino", all(bridge(C, E, t)[1][-2:] == [dom7(E), tonic(E)] for t in ("chromatic", "common_tone", "enharmonic")))
    d1, d2 = key_distance(C, G), key_distance(C, Fs)
    chk(f"distancia C→G ({d1['quintas']}q) < C→F# ({d2['quintas']}q)", d1["quintas"] < d2["quintas"])
    r = run(C, E, "auto", 5); rec = next(x for x in r if x["technique"] != "direct")
    print("  auto C→E recomienda:", rec["technique"], " ".join(rec["chords"]))
    print("SELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Modulación como camino de coste mínimo en un grafo de acordes")
    sp = ap.add_subparsers(dest="cmd", required=True)
    b = sp.add_parser("bridge"); b.add_argument("--from", required=True); b.add_argument("--to", required=True)
    b.add_argument("--technique", default="auto", choices=["auto"] + list(TECH)); b.add_argument("--max-n", type=int, default=5)
    b.add_argument("--midi-out"); b.add_argument("--json")
    d = sp.add_parser("distance"); d.add_argument("--from", required=True); d.add_argument("--to", required=True)
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    return dict(bridge=cmd_bridge, distance=cmd_distance).get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    sys.exit(main())
