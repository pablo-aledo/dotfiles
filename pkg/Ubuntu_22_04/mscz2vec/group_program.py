#!/usr/bin/env python3
"""
group_program.py — Group Program: acorta un .mprog de music_program expresando
unos motivos como transformaciones de otros (versión 0.1).

Fundamento
  Un motivo B puede ser g(A) + T, con g compuesta (hasta dos) de:
    retro    retrógrado             invert   inversión de intervalos
    m5, m7   intervalo×5 / ×7 (intercambia cromatismo y quintas)
    prot=r   rota las ALTURAS r posiciones sobre el mismo ritmo
    rrot=r   rota el RITMO (intervalos entre ataques) sin mover las alturas
    x=k      aumenta o disminuye el tiempo por k
  Se admiten --max-fix notas que no cumplen (se guardan literales). La línea
  «derive» solo se usa si cuesta menos símbolos que el motivo literal. La
  expansión reproduce la línea «motif» original, en su mismo orden.
  P/L/R no se incluyen: solo están definidas sobre tríadas, no sobre motivos.

Formato
  derive B = A retro invert T=2 fix=3:1:5:1/2     (índice:ataque:semitonos:dur)

Subcomandos
  compress obra.mprog -o obra.gprog [--max-fix 1]
  expand   obra.gprog -o obra.mprog              (ya se puede usar «render»)
  verify   obra.mprog obra.gprog
  selftest

Limitaciones: solo motivos «motif» (no «degrees»); una base siempre es literal
(sin cadenas). Con motivos de pocas notas hay coincidencias sin valor musical:
por eso --min-notes es 4.
"""
import argparse, itertools, sys
from fractions import Fraction as Fr

def parse_motif(line):
    tok = line.split()
    return tok[1], [(Fr(o), int(s), Fr(d)) for o, s, d in (x.split(":") for x in tok[3:])]

def fmt_note(n): return f"{n[0]}:{n[1]}:{n[2]}"

def apply(m, op):
    if op == "retro":
        end = max(o + d for o, _, d in m); first = min(end - o - d for o, _, d in m)
        return sorted((end - o - d - first, s, d) for o, s, d in m)
    if op == "invert": return [(o, -s, d) for o, s, d in m]
    if op in ("m5", "m7"): return [(o, s * int(op[1]), d) for o, s, d in m]
    k, v = op.split("=")
    if k == "prot":
        r = int(v) % len(m)
        return [(o, m[(i + r) % len(m)][1], d) for i, (o, _, d) in enumerate(m)]
    if k == "rrot":
        r = int(v) % len(m)
        iois = [m[i + 1][0] - m[i][0] for i in range(len(m) - 1)] + [m[-1][2]]
        durs = [d for _, _, d in m]; iois = iois[r:] + iois[:r]; durs = durs[r:] + durs[:r]
        t, out = m[0][0], []
        for (_, s, _), i, d in zip(m, iois, durs): out.append((t, s, d)); t += i
        return out
    if k == "x": return [(o * Fr(v), s, d * Fr(v)) for o, s, d in m]
    raise ValueError(f"operación desconocida: {op}")

def chain(m, ops):
    for op in ops: m = apply(m, op)
    return m

def all_ops(n):
    return (["retro", "invert", "m5", "m7"] + [f"prot={r}" for r in range(1, n)]
            + [f"rrot={r}" for r in range(1, n)] + [f"x={k}" for k in ("2", "1/2", "3", "1/3")])

def relate(base, target, max_fix):
    """-> (coste, ops, T, fixes) o None"""
    if len(base) != len(target): return None
    ops = all_ops(len(base)); best = None
    for seq in itertools.chain([()], ((o,) for o in ops), itertools.permutations(ops, 2)):
        c = chain(base, seq)
        for T in {t[1] - x[1] for t, x in zip(target, c)}:
            fix = [(i, t) for i, (t, x) in enumerate(zip(target, c)) if t != (x[0], x[1] + T, x[2])]
            if len(fix) <= max_fix:
                cost = 2 + len(seq) + 4 * len(fix)
                if best is None or cost < best[0]: best = (cost, seq, T, fix)
        if best and best[0] <= 2 + len(seq): break
    return best

def compress(text, max_fix=1, min_notes=4):
    out, literal, saved, count = [], {}, 0, 0
    for line in text.splitlines():
        if not line.startswith("motif "): out.append(line); continue
        nm, m = parse_motif(line)
        found = None
        if len(m) >= min_notes:
            for bn, b in literal.items():
                r = relate(b, m, max_fix)
                if r and r[0] < 3 * len(m) and (found is None or r[0] < found[1][0]): found = (bn, r)
        if found:
            bn, (cost, seq, T, fix) = found
            d = " ".join([f"derive {nm} = {bn}", *seq, f"T={T}"] + [f"fix={i}:{fmt_note(n)}" for i, n in fix])
            out.append(d); saved += 3 * len(m) - cost; count += 1
        else:
            literal[nm] = m; out.append(line)
    return "\n".join(out) + "\n", count, len(literal), saved

def expand(text):
    out, motifs = [], {}
    for line in text.splitlines():
        if line.startswith("motif "):
            nm, m = parse_motif(line); motifs[nm] = m
        elif line.startswith("derive "):
            tok = line.split(); nm, bn = tok[1], tok[3]
            ops = [t for t in tok[4:] if not t.startswith(("T=", "fix="))]
            T = next(int(t[2:]) for t in tok[4:] if t.startswith("T="))
            m = [(o, s + T, d) for o, s, d in chain(motifs[bn], ops)]
            for t in tok[4:]:
                if t.startswith("fix="):
                    i, o, s, d = t[4:].split(":"); m[int(i)] = (Fr(o), int(s), Fr(d))
            motifs[nm] = m
            line = f"motif {nm} = " + " ".join(map(fmt_note, m))
        out.append(line)
    return "\n".join(out) + "\n"

def cmd_compress(a):
    src = open(a.input, encoding="utf-8").read()
    g, n, lit, saved = compress(src, a.max_fix, a.min_notes)
    if expand(g).splitlines() != src.splitlines(): sys.exit("ERROR: la ida y vuelta no es exacta; no se escribe")
    open(a.output, "w", encoding="utf-8").write(g)
    print(f"{n} motivos derivados de {lit} literales; ahorro {saved} símbolos → {a.output}")
    for l in g.splitlines():
        if l.startswith("derive"): print("  " + l)

def cmd_expand(a):
    open(a.output, "w", encoding="utf-8").write(expand(open(a.input, encoding="utf-8").read())); print("→", a.output)

def cmd_verify(a):
    ok = expand(open(a.gprog, encoding="utf-8").read()).splitlines() == open(a.mprog, encoding="utf-8").read().splitlines()
    print("idéntico" if ok else "DIFIERE"); return 0 if ok else 1

def selftest(a=None):
    A = "motif A = 0:0:1 1:2:1/2 3/2:4:1/2 2:7:2 4:5:1"
    _, m = parse_motif(A)
    B = "motif B = " + " ".join(map(fmt_note, [(o, s + 3, d) for o, s, d in apply(m, "invert")]))
    C = "motif C = " + " ".join(map(fmt_note, chain(m, ["retro"])))
    src = "\n".join(["mprog 1", "tpb 480", A, B, C]) + "\n"
    g, n, _, _ = compress(src)
    ok = n == 2 and expand(g) == src
    print(g + "SELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Operadores de grupo sobre .mprog")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("compress"); p.add_argument("input"); p.add_argument("-o", "--output", required=True)
    p.add_argument("--max-fix", type=int, default=1); p.add_argument("--min-notes", type=int, default=4); p.set_defaults(f=cmd_compress)
    p = sp.add_parser("expand"); p.add_argument("input"); p.add_argument("-o", "--output", required=True); p.set_defaults(f=cmd_expand)
    p = sp.add_parser("verify"); p.add_argument("mprog"); p.add_argument("gprog"); p.set_defaults(f=cmd_verify)
    sp.add_parser("selftest").set_defaults(f=selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
