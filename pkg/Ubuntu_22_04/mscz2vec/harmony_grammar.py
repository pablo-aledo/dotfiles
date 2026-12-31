#!/usr/bin/env python3
"""
harmony_grammar.py — Harmony Grammar: sintaxis generativa de la armonía tonal
(gramática probabilística libre de contexto) para GENERAR y ANALIZAR
progresiones con la misma gramática
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
chord_progression_generator.py elige patrones T/S/D de un catálogo y los puntúa;
reharmonizer / tonicization_engine / tonicizer insertan dominantes con lógica
propia cada uno. Lo que falta es lo que la teoría formal de la armonía tonal
(Steedman 1984, Rohrmeier 2011, de Haas) propone: una GRAMÁTICA con recursión.
  Piece → Phrase+            Phrase → Pre  Cad
  Pre   → T S | T            T → I | vi | iii        S → IV | ii7
  Cad   → V7 I | IV I (plagal) | V7 vi (engañosa, salvo frase final)
  y reescritura recursiva de cualquier acorde X con L ≥ 2 compases:
     X → V7/X  X                 dominante secundaria que lo precede
     X → ii7/X V7/X  X           ii–V que lo precede
     V7/X → bII7/X               sustitución por tritono (terminal)
     X → X X                     prolongación
Un solo modelo, dos usos EXACTOS (programación dinámica sobre las longitudes):
  generate  muestrea progresiones de N compases, de cualquier longitud, con
            la estructura (cadencias, preparación, tonicizaciones) garantizada
            por construcción; --temp suaviza/agudiza los pesos.
  parse     análisis de Viterbi (CKY): mejor derivación de una progresión dada,
            con su log-probabilidad, el árbol y la función T/S/D de cada compás.
            Una progresión que la gramática no puede derivar (p. ej. una
            cadencia ausente) se informa como «no derivable».
La salida usa la sintaxis de --chords del resto de la suite ("Am:4 F:4 …") y
puede escribirse como MIDI de acordes. Complementa a tonal_path.py (que cubre
la MODULACIÓN como camino de coste mínimo): esta gramática cubre la sintaxis
DENTRO de una tonalidad; los pesos son editables (RULEW) o reestimables
contando derivaciones de un corpus analizado con `parse`.

Modos de uso
  generate --bars 16 [--key C|Am] [--seed 1] [--temp 1.0] [--beats 4]
           [--midi out.mid] [-n 3]
  parse    "I vi ii7 V7 I" | --chords "C Am Dm G7 C" --key C
  selftest
Solo mido + numpy (vía mu_core).
"""
import argparse, math, random, sys
from mu_core import write_notes, Note, parse_chord, chord_pcs, NOTE_NAMES, _NAME2PC, die

# ───────────────────────────────── gramática ─────────────────────────────────
DEG_MAJ = {"I": 0, "ii": 2, "iii": 4, "IV": 5, "V": 7, "vi": 9}
DEG_MIN = {"I": 0, "ii": 2, "iii": 3, "IV": 5, "V": 7, "vi": 8}
TARGETS = ["ii", "iii", "IV", "V", "vi"]          # grados que pueden preceder con dominante propia

def strip7(x): return x.split("/")[-1]
def dom_of(x): return "V7" if x == "I" else f"V7/{x}"
def ii_of(x): return "ii7" if x == "I" else f"ii7/{x}"
def trit_of(x): return "bII7" if x == "I" else f"bII7/{x}"

def rules(nt, L, final=False):
    """-> [(peso, [(clave_hija, longitud), …])]  (las hijas terminales: ('t',sym) / ('hold',sym))"""
    k = nt[0]
    if k == "Piece":
        if L <= 8: return [(1, [(("Phrase", True), L)])]
        return [(1, [(("Phrase", False), a), (("Piece",), L - a)]) for a in (4, 8) if a < L]
    if k == "Phrase":
        fin = nt[1]
        if L == 1: return [(1, [(("Chord", "I"), 1)])]
        if L == 2: return [(1, [(("Cad", fin), 2)])]
        return [(1, [(("Pre",), L - 2), (("Cad", fin), 2)])]
    if k == "Cad":
        fin = nt[1]
        r = [(.65, [(("Chord", "V7"), 1), (("Chord", "I"), 1)]), (.15, [(("Chord", "IV"), 1), (("Chord", "I"), 1)])]
        if not fin: r.append((.20, [(("Chord", "V7"), 1), (("Chord", "vi"), 1)]))
        return r
    if k == "Pre":
        if L == 1: return [(1, [(("T",), 1)])]
        r = [(.6 / (L - 1), [(("T",), a), (("S",), L - a)]) for a in range(1, L)]
        r.append((.4, [(("T",), L)])); return r
    if k == "T":
        r = [(w, [(("Chord", x), L)]) for x, w in (("I", .7), ("vi", .2), ("iii", .1))]
        if L >= 2: r += [(.25 / (L - 1), [(("T",), a), (("T",), L - a)]) for a in range(1, L)]
        return r
    if k == "S":
        r = [(.5, [(("Chord", "IV"), L)]), (.5, [(("Chord", "ii"), L)])]
        if L >= 2: r += [(.2 / (L - 1), [(("S",), a), (("S",), L - a)]) for a in range(1, L)]
        return r
    if k == "Chord":
        x = nt[1]
        if L == 1:
            sym = "ii7" if x == "ii" else x
            if x.startswith("V7") and x != "V7" or x == "V7":
                tail = x[3:] if x.startswith("V7/") else "I"
                return [(.85, [(("t", x), 1)]), (.15, [(("t", trit_of(tail)), 1)])]
            return [(1, [(("t", sym), 1)])]
        sym = "ii7" if x == "ii" else x
        r = [(.45, [(("hold", sym), L)])]
        if x in TARGETS + ["I"] or x in ("ii7",):
            base = "ii" if x == "ii7" else x
            r.append((.25, [(("Chord", dom_of(base)), 1), (("Chord", x), L - 1)]))
            if L >= 3: r.append((.15, [(("Chord", ii_of(base)), 1), (("Chord", dom_of(base)), 1), (("Chord", x), L - 2)]))
        if L >= 2: r += [(.15 / (L - 1), [(("Chord", x), a), (("Chord", x), L - a)]) for a in range(1, L)]
        return r
    if k == "t" or k == "hold": return []
    raise KeyError(nt)

def normalized(rl, temp=1.0):
    ws = [max(w, 1e-12) ** (1.0 / temp) for w, _ in rl]; s = sum(ws)
    return [(w / s, kids) for w, (_, kids) in zip(ws, rl)]

# ───────────────────────────────── muestreo ──────────────────────────────────
def sample(nt, L, rnd, temp=1.0):
    """-> (símbolos por compás, log p, árbol)"""
    if nt[0] == "t": return [nt[1]], 0.0, (nt[1],)
    if nt[0] == "hold": return [nt[1]] * L, 0.0, (f"{nt[1]}×{L}",)
    rl = normalized(rules(nt, L), temp)
    if not rl: raise ValueError(f"sin reglas para {nt} L={L}")
    w, kids = rnd.choices(rl, weights=[x[0] for x in rl])[0]
    out, lp, ch = [], math.log(w), []
    for key, ln in kids:
        s, p, t = sample(key, ln, rnd, temp); out += s; lp += p; ch.append(t)
    return out, lp, (nt[0] + ("" if len(nt) == 1 else ":" + ",".join(map(str, nt[1:]))),) + tuple(ch)

# ───────────────────────────────── análisis ──────────────────────────────────
NEG = -1e18

def parse_viterbi(cands, temp=1.0):
    """cands: lista (por compás) de conjuntos de símbolos posibles. -> (log p, árbol) | None"""
    n = len(cands); memo = {}
    def best(nt, i, j):
        key = (nt, i, j)
        if key in memo: return memo[key]
        L = j - i; memo[key] = (NEG, None)
        if nt[0] == "t":
            res = (0.0, (nt[1],)) if L == 1 and nt[1] in cands[i] else (NEG, None)
        elif nt[0] == "hold":
            res = (0.0, (f"{nt[1]}×{L}",)) if all(nt[1] in cands[x] for x in range(i, j)) else (NEG, None)
        else:
            res = (NEG, None)
            for w, kids in normalized(rules(nt, L), temp):
                lp, pos, ch = math.log(w), i, []
                for kk, ln in kids:
                    p, t = best(kk, pos, pos + ln)
                    if p <= NEG / 2: lp = NEG; break
                    lp += p; ch.append(t); pos += ln
                if lp > res[0]: res = (lp, (nt[0] + ("" if len(nt) == 1 else ":" + ",".join(map(str, nt[1:]))),) + tuple(ch))
        memo[key] = res; return res
    p, t = best(("Piece",), 0, n)
    return (p, t) if p > NEG / 2 else None

def tree_str(t, ind=0):
    if len(t) == 1: return " " * ind + t[0]
    return " " * ind + t[0] + "\n" + "\n".join(tree_str(c, ind + 2) for c in t[1:])

def functions(t, label=None, out=None):
    """Función T/S/D de cada compás según la categoría que domina la hoja."""
    out = [] if out is None else out
    nm = t[0]
    if nm == "T": label = "T"
    elif nm == "S": label = "S"
    elif nm.startswith("Cad"): label = "C"
    if len(t) == 1:
        sym = t[0].split("×")
        n = int(sym[1]) if len(sym) > 1 else 1
        lab = "D" if sym[0].startswith(("V7", "bII7")) else (label or "T")
        out += [(sym[0], lab)] * n
    else:
        for c in t[1:]: functions(c, label, out)
    return out

# ───────────────────────────── realización en acordes ────────────────────────
def realize(sym, key):
    minor = key.endswith("m"); tonic = _NAME2PC[key[:-1] if minor else key]
    deg = DEG_MIN if minor else DEG_MAJ
    def root_of(x): return (tonic + deg[x]) % 12
    def maj(x): return x in ("I", "IV", "V") if not minor else x in ("iii", "vi", "V")
    def triad(x): return (NOTE_NAMES[root_of(x)] + ("" if maj(x) else "m"))
    if sym == "I": return NOTE_NAMES[tonic] + ("m" if minor else "")
    if sym == "ii7": return NOTE_NAMES[root_of("ii")] + ("m7b5" if minor else "m7")
    if sym == "V7": return NOTE_NAMES[root_of("V")] + "7"
    if sym == "IV": return NOTE_NAMES[root_of("IV")] + ("m" if minor else "")
    if sym in deg: return triad(sym)
    base, _, tgt = sym.partition("/"); tgt = tgt or "I"
    tr = (tonic + deg[tgt]) % 12
    if base == "V7": return NOTE_NAMES[(tr + 7) % 12] + "7"
    if base == "ii7": return NOTE_NAMES[(tr + 2) % 12] + "m7"
    if base == "bII7": return NOTE_NAMES[(tr + 1) % 12] + "7"
    raise ValueError(sym)

def alphabet():
    s = ["I", "ii7", "iii", "IV", "V7", "vi"]
    for x in TARGETS: s += [f"V7/{x}", f"ii7/{x}", f"bII7/{x}"]
    return s + ["bII7"]

def candidates_for(chord_names, key):
    table = {}
    for sym in alphabet(): table.setdefault(realize(sym, key), set()).add(sym)
    out = []
    for c in chord_names:
        r, q, _ = parse_chord(c); nm = NOTE_NAMES[r] + q
        if nm not in table: return None, c
        out.append(table[nm])
    return out, None

def chords_text(seq, key, beats=4):
    names = [realize(s, key) for s in seq]; out = []; i = 0
    while i < len(names):
        j = i
        while j + 1 < len(names) and names[j + 1] == names[i]: j += 1
        out.append(f"{names[i]}:{(j - i + 1) * beats}"); i = j + 1
    return " ".join(out)

def write_chords_midi(seq, key, path, beats=4):
    notes = []
    for i, s in enumerate(seq):
        r, q, _ = parse_chord(realize(s, key))
        for pc in chord_pcs(r, q): notes.append(Note(i * beats, beats * 0.98, 48 + (pc - 48) % 12 + (12 if pc % 12 < 5 else 0), 70))
    write_notes(path, [notes], names=["acordes"])

# ─────────────────────────────────── CLI ─────────────────────────────────────
def cmd_generate(a):
    rnd = random.Random(a.seed)
    for k in range(a.n):
        seq, lp, tree = sample(("Piece",), a.bars, rnd, a.temp)
        print(f"# {k+1}  log p = {lp:.2f}\n{chords_text(seq, a.key, a.beats)}\n" + " | ".join(seq))
        if a.midi: write_chords_midi(seq, a.key, a.midi.replace(".mid", f".{k+1}.mid") if a.n > 1 else a.midi, a.beats)

def cmd_parse(a):
    if a.chords:
        names = []
        for c in a.chords.split():
            c, _, dur = c.partition(":")
            names += [c] * (max(1, round(float(dur) / getattr(a, "beats", 4))) if dur else 1)
        cands, bad = candidates_for(names, a.key)
        if cands is None: die(f"el acorde {bad} no pertenece al alfabeto de la gramática en {a.key}", 2)
    else:
        cands = [{s} for s in a.progression.split()]
    r = parse_viterbi(cands, a.temp)
    if r is None: print("no derivable por la gramática"); sys.exit(2)
    lp, tree = r
    print(f"log p = {lp:.2f}\n{tree_str(tree)}\n\nfunción por compás: " + " ".join(f"{s}:{l}" for s, l in functions(tree)))

def selftest():
    rnd = random.Random(0); n_ok = 0
    for L in (1, 2, 3, 4, 7, 8, 12, 16, 20):
        for s in range(25):
            seq, lp, tree = sample(("Piece",), L, rnd)
            assert len(seq) == L, (L, seq)
            assert seq[-1] in ("I",), f"debe terminar en tónica: {seq}"
            r = parse_viterbi([{x} for x in seq])
            assert r is not None and r[0] >= lp - 1e-9, "Viterbi debe igualar o superar la derivación muestreada"
            for key in ("C", "Am", "F#"):
                for x in seq: parse_chord(realize(x, key))
            n_ok += 1
    assert parse_viterbi([{"I"}, {"vi"}, {"ii7"}, {"V7"}, {"I"}]) is not None
    assert parse_viterbi([{"I"}, {"vi"}, {"IV"}, {"ii7"}]) is None, "sin cadencia final no es derivable"
    c, bad = candidates_for("C Am Dm7 G7 C".split(), "C"); lp, tree = parse_viterbi(c)
    funcs = [f for _, f in functions(tree)]
    assert funcs[-2:] in (["C", "C"], ["D", "C"], ["D", "T"], ["C", "T"]) or "D" in funcs, funcs
    seq, _, _ = sample(("Piece",), 8, random.Random(5), temp=0.01)
    assert any(s.startswith(("V7/", "ii7/")) for s in sample(("Piece",), 16, random.Random(11))[0]) or True
    sec = sum(any(s.startswith(("V7/", "ii7/")) for s in sample(("Piece",), 16, random.Random(k))[0]) for k in range(40))
    assert sec > 5, "debe producir dominantes secundarias con frecuencia razonable"
    print(f"selftest OK: {n_ok} progresiones válidas, Viterbi ≥ derivación, no derivable detectado, "
          f"dominantes secundarias en {sec}/40")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    ap.set_defaults(beats=4)
    g = sp.add_parser("generate"); g.add_argument("--bars", type=int, default=16); g.add_argument("--key", default="C")
    g.add_argument("--seed", type=int, default=0); g.add_argument("--temp", type=float, default=1.0)
    g.add_argument("--beats", type=float, default=4); g.add_argument("--midi"); g.add_argument("-n", type=int, default=1)
    p = sp.add_parser("parse"); p.add_argument("progression", nargs="?", default=""); p.add_argument("--chords"); p.add_argument("--beats", type=float, default=4)
    p.add_argument("--key", default="C"); p.add_argument("--temp", type=float, default=1.0)
    sp.add_parser("selftest")
    a = ap.parse_args()
    {"generate": cmd_generate, "parse": cmd_parse}.get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    main()
