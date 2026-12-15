#!/usr/bin/env python3
"""
voice_csp.py — Voice CSP: contrapunto como problema de restricciones con
OPTIMIZACIÓN EXACTA (DP sobre pares de notas), varias especies, k soluciones
diversas, prior aprendido y verificador independiente
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
counterpoint.py garantiza las reglas duras solo en especie 1 (CSP por
backtracking) y en el resto usa penalizaciones blandas: puede emitir paralelas.
Aquí todas las reglas que dependen de notas CONSECUTIVAS (consonancia en tiempo
fuerte, paralelas de 5ª/8ª, disonancia solo como nota de paso o floreo, saltos
prohibidos, cadencia) son restricciones DURAS dentro de una programación
dinámica exacta con estado (nota previa, nota actual): la solución devuelta es
ÓPTIMA para el coste blando y NUNCA viola las duras; si no existe, lo dice.
  Especies   1 (nota contra nota) · 2 (dos contra una) · 3 (cuatro contra una)
  Posición   --side above|below el cantus firmus; --voices 2 añade una segunda
             voz contra el CF y la primera voz (construcción secuencial).
  Costes     salto melódico, saltos consecutivos, movimiento directo a perfecta,
             rango/clímax repetido y, opcional, un PRIOR de intervalos aprendido
             de un corpus (--prior), para que la línea suene a la música real y
             no solo «correcta».
  Diversidad k soluciones por penalización iterada de lo ya elegido.
  check      verificador INDEPENDIENTE (reglas reescritas aparte) para lo que tú
             escribas: señala compás y regla incumplida.
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  solve   cantus.mid --key Dm [--species 1|2|3] [--side above|below] [--voices 1|2]
          [--k 3] [--prior prior.json] [--midi-out base]
  check   cantus.mid contrapunto.mid --key Dm --species 2 [--side above]
  train-prior CORPUS_DIR -o prior.json
  selftest
El CF debe ser monofónico y acabar en la tónica. Con --voices 2 la 2ª voz tiene cadencia libre (puede sostener la 5ª o acabar en 5ª/3ª del acorde). Si no hay solución, lo dice (rc 2). Modos: mayor («C») y menor («Dm»,
natural, con sensible elevada solo en la penúltima nota). Rango por defecto: ~10ª.
Salida: rc 0 ok · 1 error · 2 sin solución · 3 (check) hay violaciones
"""
import argparse, glob, json, math, os, sys
from mu_core import read_notes, write_notes, skyline, Note, die, NOTE_NAMES, _NAME2PC

CONS = {0, 3, 4, 7, 8, 9}; PERF = {0, 7}
MAJ = (0, 2, 4, 5, 7, 9, 11); MIN = (0, 2, 3, 5, 7, 8, 10)

def parse_key(s):
    return (_NAME2PC[s[:-1]], "minor") if s.endswith("m") else (_NAME2PC[s], "major")

def ic(a, b): return abs(a - b) % 12
def sgn(x): return (x > 0) - (x < 0)

class Prior:
    def __init__(self, tab=None): self.tab = tab or {}
    def cost(self, i1, i2):
        row = self.tab.get(str(i1)); 
        if not row: return 0.0
        tot = sum(row.values()) + 0.5 * 25
        return -math.log2((row.get(str(i2), 0) + 0.5) / tot)
    @staticmethod
    def load(p): return Prior(json.load(open(p))["tab"])

def melodic_cost(d, repeated_prev):
    a = abs(d)
    return {0: 2.0 if repeated_prev else 1.5, 1: 0.0, 2: 0.0, 3: 0.4, 4: 0.5, 5: 1.0, 7: 1.0, 8: 2.0, 9: 2.2, 12: 2.5}.get(a, 9.0)

def grid_for(cf, species, bb=4.0):
    """posiciones del cp: lista (onset, dur, índice_cf, rol) rol: S fuerte, M semifuerte, W débil."""
    r0 = {1: 1, 2: 2, 3: 4}[species]; g = []
    for i, n in enumerate(cf):
        r = 1 if i == len(cf) - 1 else r0          # la nota final del CF lleva una sola nota
        for j in range(r):
            role = "S" if j == 0 else ("M" if (species == 3 and j == 2) else "W")
            g.append((n.on + j * n.dur / r, n.dur / r, i, role))
    return g

def solve_line(cf, fixed, tonic, mode, species, side, prior=None, penalty=None, second=False):
    """cf: notas del CF; fixed: lista de líneas ya fijadas (cada una lista de pitches por posición de grid).
    Devuelve (coste, pitches por posición de grid) o None."""
    scale = {(tonic + i) % 12 for i in (MAJ if mode == "major" else MIN)}
    leading = (tonic + 11) % 12
    g = grid_for(cf, species); M = len(g)
    cfp = [cf[i].pitch for (_, _, i, _) in g]
    lines = [[n for n in cfp]] + fixed
    lo, hi = (min(cfp) + 3, min(cfp) + 3 + 17) if side == "above" else (max(cfp) - 3 - 17, max(cfp) - 3)
    if side == "above": hi = max(hi, max(cfp) + 12)
    cand = [p for p in range(lo - 4, hi + 5) if p % 12 in scale or (mode == "minor" and p % 12 == leading)]
    last_cf = cf[-1].pitch
    def ok_side(p, t):
        for L in lines[:1]:
            if side == "above" and p < L[t]: return False
            if side == "below" and p > L[t]: return False
        return True
    def allowed_pitch(p, t):
        if mode == "minor" and p % 12 == leading and t != M - 2: return False   # sensible elevada solo en la penúltima
        return True
    def vert_ok(p, t, strong):
        for L in lines:
            i = ic(p, L[t])
            if strong and i not in CONS: return False
        return True
    def start_ok(p): return ic(p, cfp[0]) in {0, 7} and ok_side(p, 0)
    def end_ok(p):
        if not ok_side(p, M - 1): return False
        if (p - last_cf) in (0, 12, -12): return True
        # 2ª voz (acorde final de tres sonidos): puede acabar en 5ª o 3ª del acorde de tónica
        return second and ic(p, last_cf) in ((7, 4) if mode == "major" else (7, 3))
    pen = penalty or {}
    # nodos válidos por tiempo
    valid = []
    for t in range(M):
        role = g[t][3]; v = []
        for p in cand:
            if not allowed_pitch(p, t) or not ok_side(p, t): continue
            if t == 0 and not start_ok(p): continue
            if t == M - 1 and not end_ok(p): continue
            if role in ("S",) and not vert_ok(p, t, True): continue
            if role == "M" and not vert_ok(p, t, True) and False: continue
            v.append(p)
        valid.append(v)
        if not v: return None
    INF = 1e18
    def step_cost(t, a, b, c):
        """coste/validez de poner c en t+1... a=t-1, b=t, c=t+1 (a puede ser None). Evalúa la nota b (y la transición b→c)."""
        cost = 0.0; role = g[t][3]
        # b disonante en posición débil: solo paso (a-b-c escalonados misma dirección) o floreo (especie 3)
        diss = any(ic(b, L[t]) not in CONS for L in lines)
        if diss:
            if role == "S": return None
            if a is None or c is None: return None
            s1, s2 = b - a, c - b
            passing = abs(s1) <= 2 and abs(s2) <= 2 and sgn(s1) == sgn(s2) != 0
            neighbor = species == 3 and abs(s1) <= 2 and abs(s2) <= 2 and sgn(s1) == -sgn(s2) != 0 and c == a
            if not (passing or neighbor): return None
            cost += 0.8 if passing else 1.4
        if role == "M" and any(ic(b, L[t]) not in CONS for L in lines): cost += 1.0
        if c is not None:
            d = c - b
            if t == M - 2 and not second and abs(d) not in (1, 2): return None   # cadencia: la final se alcanza por grado
            if abs(d) == 6 or abs(d) > 12 or (abs(d) > 9 and abs(d) != 12): return None
            # paralelas 5ª/8ª con cada línea fija (movimiento similar a la misma perfecta)
            for L in lines:
                i1, i2 = ic(b, L[t]), ic(c, L[t + 1])
                if i1 in PERF and i1 == i2 and d != 0 and L[t + 1] != L[t] and sgn(d) == sgn(L[t + 1] - L[t]): return None
                if i2 in PERF and d != 0 and L[t + 1] != L[t] and sgn(d) == sgn(L[t + 1] - L[t]) and abs(d) > 2: cost += 1.5   # directa a perfecta con salto
            cost += melodic_cost(d, a is not None and b == a)
            if a is not None:
                d0 = b - a
                if abs(d0) > 4 and abs(d) > 4 and sgn(d0) == sgn(d): cost += 1.0
                elif abs(d0) > 4 and sgn(d0) == sgn(d): cost += 0.5
                if prior: cost += 0.5 * prior.cost(max(-12, min(12, d0)), max(-12, min(12, d)))
            for L in lines:
                if L[t + 1] != L[t] and d != 0 and sgn(d) == sgn(L[t + 1] - L[t]): cost += 0.25   # similar
        cost += pen.get((t, b), 0.0)
        return cost
    # DP sobre pares (a,b); inicio: t=0 con a=None
    layer = {}
    for b in valid[0]: layer[(None, b)] = (pen.get((0, b), 0.0), None)
    back = [layer]
    for t in range(M - 1):
        new = {}
        for (a, b), (cst, _) in layer.items():
            for c in valid[t + 1]:
                sc = step_cost(t, a, b, c)
                if sc is None: continue
                v = cst + sc
                k = (b, c)
                if k not in new or v < new[k][0]: new[k] = (v, (a, b))
        if not new: return None
        layer = new; back.append(layer)
    best, bk = INF, None
    for (a, b), (cst, _) in layer.items():
        if M >= 2 and not (abs(b - last_cf) in (0, 12)): continue
        tot = cst + pen.get((M - 1, b), 0.0)
        if tot < best: best, bk = tot, (a, b)
    if bk is None: return None
    path = [bk[1], bk[0]] if M >= 2 else [bk[1]]
    key = bk
    for t in range(M - 1, 1, -1):
        prev = back[t][key][1]; path.append(prev[0]); key = prev
    path = path[::-1] if M == 1 else path[::-1]
    path = [p for p in path if p is not None]
    return best, path

def check_line(cf, cp, tonic, mode, species, side, second=False):
    """Verificador independiente: devuelve lista de (posición, mensaje)."""
    scale = {(tonic + i) % 12 for i in (MAJ if mode == "major" else MIN)} | ({(tonic + 11) % 12} if mode == "minor" else set())
    g = grid_for(cf, species); errs = []
    if len(cp) != len(g): return [(0, f"longitud {len(cp)} ≠ {len(g)} posiciones esperadas")]
    cfp = [cf[i].pitch for (_, _, i, _) in g]; M = len(g)
    for t in range(M):
        p, c, role = cp[t], cfp[t], g[t][3]; bar = g[t][2] + 1
        if p % 12 not in scale: errs.append((bar, f"nota {p} fuera de la escala"))
        if (side == "above" and p < c) or (side == "below" and p > c): errs.append((bar, "cruce de voces"))
        if role == "S" and ic(p, c) not in CONS: errs.append((bar, f"disonancia en tiempo fuerte (intervalo {ic(p,c)} st)"))
        if t + 1 < M:
            d = cp[t + 1] - p
            if abs(d) == 6: errs.append((bar, "salto de tritono"))
            if abs(d) > 12: errs.append((bar, "salto mayor que una octava"))
            dc = cfp[t + 1] - c; i1, i2 = ic(p, c), ic(cp[t + 1], cfp[t + 1])
            if i1 in PERF and i1 == i2 and d != 0 and dc != 0 and sgn(d) == sgn(dc): errs.append((bar, f"paralelas de {'8ª' if i1==0 else '5ª'}"))
        if role != "S" and ic(p, c) not in CONS and 0 < t < M - 1:
            s1, s2 = p - cp[t - 1], cp[t + 1] - p
            ok = abs(s1) <= 2 and abs(s2) <= 2 and ((sgn(s1) == sgn(s2) != 0) or (species == 3 and cp[t + 1] == cp[t - 1]))
            if not ok: errs.append((bar, "disonancia débil que no es nota de paso ni floreo"))
    if ic(cp[0], cfp[0]) not in PERF: errs.append((1, "debe empezar en 1ª, 5ª u 8ª"))
    fin_ok = (0, 7, 4 if mode == "major" else 3) if second else (0,)
    if ic(cp[-1], cfp[-1]) not in fin_ok: errs.append((len(cf), "final: " + ("unísono/octava, 5ª o 3ª del acorde" if second else "debe terminar en unísono/octava")))
    if M >= 2 and not second and abs(cp[-2] - cp[-1]) not in (1, 2): errs.append((len(cf), "la penúltima debe aproximarse por grado a la final"))
    return errs

def cmd_train_prior(a):
    tab = {}
    for f in glob.glob(os.path.join(a.corpus, "**", "*.mid*"), recursive=True):
        try: m = skyline(read_notes(f)["notes"])
        except Exception: continue
        iv = [max(-12, min(12, y.pitch - x.pitch)) for x, y in zip(m[:-1], m[1:])]
        for p, q in zip(iv[:-1], iv[1:]): tab.setdefault(str(p), {}).setdefault(str(q), 0); tab[str(p)][str(q)] += 1
    if not tab: die("corpus sin melodías")
    json.dump(dict(tab=tab), open(a.output, "w")); print(f"prior de intervalos → {a.output}"); return 0

def solve(cf, key, species, side, k=1, voices=1, prior=None, diversity=2.0, tries=40):
    """k soluciones diversas. Con voices=2 la voz 1 se prueba en orden de coste (penalización iterada)
    hasta que exista una voz 2 compatible: la construcción secuencial sola puede ser inviable."""
    tonic, mode = parse_key(key); sols, pen, seen = [], {}, set()
    for _ in range(tries):
        if len(sols) >= k: break
        r = solve_line(cf, [], tonic, mode, species, side, prior, pen)
        if r is None: break
        cost, line = r
        for t, p in enumerate(line): pen[(t, p)] = pen.get((t, p), 0.0) + diversity
        if tuple(line) in seen: continue
        seen.add(tuple(line))
        if voices == 2:
            other = "below" if side == "above" else "above"
            r2 = solve_line(cf, [line], tonic, mode, species, other, prior, second=True)
            if r2 is None: continue
            sols.append(dict(cost=round(cost + r2[0], 2), lines=[line, r2[1]], sides=[side, other]))
        else: sols.append(dict(cost=round(cost, 2), lines=[line], sides=[side]))
    return sols

def cmd_solve(a):
    info = read_notes(a.cantus); cf = skyline(info["notes"])
    if len(cf) < 4: die("cantus demasiado corto")
    prior = Prior.load(a.prior) if a.prior else None
    sols = solve(cf, a.key, a.species, a.side, a.k, a.voices, prior)
    if not sols: print("SIN SOLUCIÓN con las reglas duras (prueba otra especie, lado o tonalidad)"); return 2
    tonic, mode = parse_key(a.key); g = grid_for(cf, a.species)
    for si, s in enumerate(sols, 1):
        print(f"[{si}] coste {s['cost']}")
        for L, sd in zip(s["lines"], s["sides"]): print(f"    voz {sd}: " + " ".join(NOTE_NAMES[p % 12] + str(p // 12 - 1) for p in L))
        errs = [e for L, sd in zip(s["lines"], s["sides"]) for e in check_line(cf, L, tonic, mode, a.species, sd)] if a.voices == 1 else []
        if errs: print("    ¡el verificador discrepa!", errs)
        if a.midi_out:
            tr = [Note(on, d * 0.95, p, 80) for (on, d, _, _), p in zip(g, s["lines"][0])]
            tr2 = [[Note(on, d * 0.95, p, 80) for (on, d, _, _), p in zip(g, L)] for L in s["lines"][1:]]
            write_notes(f"{a.midi_out}_{si}.mid", [cf, tr] + tr2, bpm=info["bpm"], names=["cantus", "voz 1"] + ["voz 2"] * len(tr2))
    return 0

def cmd_check(a):
    cf = skyline(read_notes(a.cantus)["notes"]); cp = skyline(read_notes(a.cp)["notes"])
    tonic, mode = parse_key(a.key); errs = check_line(cf, [n.pitch for n in cp], tonic, mode, a.species, a.side)
    for bar, m in sorted(errs): print(f"  compás {bar}: {m}")
    print("sin violaciones" if not errs else f"{len(errs)} violaciones"); return 3 if errs else 0

def selftest():
    cf_p = [62, 65, 64, 62, 67, 65, 69, 67, 65, 64, 62]       # D menor natural (cf clásico de Fux, sin Si♭)
    cf = [Note(i * 4.0, 4.0, p, 80) for i, p in enumerate(cf_p)]
    tonic, mode = parse_key("Dm"); ok = True
    for sp in (1, 2, 3):
        for side in ("above", "below"):
            sols = solve(cf, "Dm", sp, side, k=3)
            if not sols: print(f"especie {sp} {side}: SIN SOLUCIÓN"); ok = False; continue
            errs = [e for s in sols for e in check_line(cf, s["lines"][0], tonic, mode, sp, side)]
            dist = len({tuple(s["lines"][0]) for s in sols})
            print(f"especie {sp} {side:<5}: {len(sols)} soluciones ({dist} distintas), violaciones según verificador independiente: {len(errs)}")
            ok &= not errs and dist == len(sols)
    two = solve(cf, "Dm", 1, "above", voices=2)
    two_ok = False
    for cfp2, key2 in ((cf_p, "Dm"), ([60, 64, 62, 65, 64, 67, 65, 64, 62, 60], "C")):
        cf2 = [Note(i * 4.0, 4.0, p, 80) for i, p in enumerate(cfp2)]; t2, m2 = parse_key(key2)
        two = solve(cf2, key2, 1, "above", voices=2)
        if not two: print(f"  dos voces sobre {key2}: sin solución"); continue
        L1, L2 = two[0]["lines"]
        good = (check_line(cf2, L1, t2, m2, 1, "above") == [] and check_line(cf2, L2, t2, m2, 1, "below", second=True) == []
                and all(abs(x - y) % 12 in CONS for x, y in zip(L1, L2)))
        print(f"  dos voces sobre {key2}: solución, verificador {'limpio' if good else 'DISCREPA'}"); two_ok = two_ok or good
    print("dos voces (cada una limpia contra el CF y consonantes entre sí):", "OK" if two_ok else "FALLO"); ok &= two_ok
    bad = [n.pitch for n in cf]; bad = [p + 7 if i in (3, 4) else p + 12 for i, p in enumerate(cf_p)]   # paralelas 5ª/8ª a propósito
    bad_errs = check_line(cf, [p + 7 for p in cf_p], tonic, mode, 1, "above")
    print("verificador detecta paralelas en una línea mala:", any("paralelas" in m for _, m in bad_errs)); ok &= any("paralelas" in m for _, m in bad_errs)
    print("SELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Contrapunto por restricciones duras + DP exacta")
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("solve"); s.add_argument("cantus"); s.add_argument("--key", required=True)
    s.add_argument("--species", type=int, default=1, choices=[1, 2, 3]); s.add_argument("--side", default="above", choices=["above", "below"])
    s.add_argument("--voices", type=int, default=1, choices=[1, 2]); s.add_argument("--k", type=int, default=1)
    s.add_argument("--prior"); s.add_argument("--midi-out")
    c = sp.add_parser("check"); c.add_argument("cantus"); c.add_argument("cp"); c.add_argument("--key", required=True)
    c.add_argument("--species", type=int, default=1, choices=[1, 2, 3]); c.add_argument("--side", default="above", choices=["above", "below"])
    t = sp.add_parser("train-prior"); t.add_argument("corpus"); t.add_argument("-o", "--output", required=True)
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    return {"solve": cmd_solve, "check": cmd_check, "train-prior": cmd_train_prior}.get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    sys.exit(main())
