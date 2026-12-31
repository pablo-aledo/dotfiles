#!/usr/bin/env python3
"""
chord_lm.py — Chord LM: modelo de lenguaje de acordes de orden variable +
armonización de melodías por Viterbi k-mejores diversos
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
chord_copilot usa n-gramas de orden 2–3 con add-k, y reharmonizer decodifica con
Viterbi pero con transiciones escritas a mano y plantillas por estrategia. Esta
herramienta une las dos mejoras:
  [1] MODELO  n-gramas con descuento absoluto interpolado (el mismo NGram de
              melody_judge): orden variable, retroceso suave, sin add-k.
              Tokens RELATIVOS a la tónica y al modo («M:7», «m:5m»), así que
              mayor y menor no se mezclan y no hay que normalizar por
              transposición. Se entrena con MIDIs (acordes por segmento, vía
              mu_core) o con progresiones de texto.
  [2] ARMONIZAR  melodía + modelo → progresión. Transición = log P del modelo
              (APRENDIDA), emisión = compatibilidad melódica ponderada por
              duración y tiempo fuerte. Decodificación Viterbi de orden 1 o 2
              con lista de los K mejores y DIVERSIDAD por penalización iterada
              (cada solución penaliza lo ya elegido): N alternativas realmente
              distintas, no la misma con un acorde cambiado.
  [3] EVALUAR  puntuar una progresión (bits/acorde) y sugerir el siguiente
              acorde con su probabilidad.
Las salidas usan la sintaxis de --chords de la suite («C Am7:2 F G»).
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  train      CORPUS (carpeta .mid o fichero .txt) -o modelo.json [--seg 4]
  suggest    -m modelo.json --key C --chords "C Am F"       [--top 6]
  score      -m modelo.json --key C --chords "C Am F G C"
  harmonize  melodia.mid -m modelo.json [--key C] [--seg 4] [--k 4] [--diversity 3]
             [--beta 2.0] [--order 1|2] [--midi-out base] [--json F]
  selftest
Formato .txt de corpus: una progresión por línea, «C: C Am F G C» o «Am: Am Dm E Am»
(los acordes aceptan duración «F:2» = 2 segmentos).
Salida: rc 0 ok · 1 error · 2 sin melodía
"""
import argparse, glob, json, math, os, sys
import numpy as np
from mu_core import (read_notes, write_notes, Note, skyline, detect_key, detect_chord, key_name,
                     parse_chord, chord_pcs, chord_name, NOTE_NAMES, bars_of, die, _NAME2PC, QUALITIES)
from melody_judge import NGram

BOS = "<s>"

def tok(root_abs, q, tonic, mode):
    return f"{'M' if mode == 'major' else 'm'}:{(root_abs - tonic) % 12}|{q}"

def untok(t, tonic):
    mode, rest = t.split(":", 1)
    deg, q = rest.split("|", 1)
    return (tonic + int(deg)) % 12, q

def parse_key(s):
    """'C' -> (0,'major'); 'Am' -> (9,'minor'); 'F#m' -> (6,'minor'); admite ':' final."""
    s = s.strip().rstrip(":")
    if s.endswith("m"): return _NAME2PC[s[:-1]], "minor"
    return _NAME2PC[s], "major"

def text_corpus(path):
    seqs = []
    for line in open(path, encoding="utf-8"):
        line = line.split("#")[0].strip()
        if ":" not in line: continue
        k, rest = line.split(":", 1)
        tonic, mode = parse_key(k)
        seq = []
        for c in rest.replace("|", " ").split():
            n = 1
            if ":" in c: c, ns = c.rsplit(":", 1); n = int(ns)
            r, q, _ = parse_chord(c); seq += [tok(r, q, tonic, mode)] * n
        if seq: seqs.append(seq)
    return seqs

def midi_corpus(folder, seg):
    seqs = []
    for f in sorted(glob.glob(os.path.join(folder, "**", "*.mid*"), recursive=True)):
        try: info = read_notes(f)
        except Exception: continue
        tonic, mode, _ = detect_key(info["notes"]); step = seg or info["bar_beats"]
        end = max((n.off for n in info["notes"]), default=0); seq = []
        for i in range(math.ceil(end / step - 1e-9)):
            ns = [n for n in info["notes"] if n.on < (i + 1) * step and n.off > i * step]
            c = detect_chord(ns) if ns else None
            if c: seq.append(tok(c[0], c[1], tonic, mode))
        if len(seq) >= 4: seqs.append(seq)
    return seqs

def load(path):
    j = json.load(open(path, encoding="utf-8"))
    if any("|" not in t for t in j["uni"]): die("modelo con formato antiguo (tokens ambiguos): vuelve a ejecutar train")
    j["lm"] = NGram.from_json(j["lm"]); return j

def cmd_train(a):
    seqs = text_corpus(a.corpus) if os.path.isfile(a.corpus) else midi_corpus(a.corpus, a.seg)
    if not seqs: die("corpus vacío")
    lm = NGram(a.order, a.discount)
    for s in seqs: lm.fit([BOS] + s)
    uni = {}
    for s in seqs:
        for t in s: uni[t] = uni.get(t, 0) + 1
    json.dump(dict(lm=lm.to_json(), uni=uni, seg=a.seg, n=len(seqs)), open(a.output, "w"), ensure_ascii=False)
    print(f"modelo: {len(seqs)} piezas, {sum(len(s) for s in seqs)} acordes, {len(uni)} tipos → {a.output}")
    return 0

def _toks(model, key, chords):
    tonic, mode = parse_key(key); out = []
    for c in chords.split():
        n = 1
        if ":" in c: c, ns = c.rsplit(":", 1); n = int(ns)
        r, q, _ = parse_chord(c); out += [tok(r, q, tonic, mode)] * n
    return tonic, mode, out

def cmd_suggest(a):
    m = load(a.model); tonic, mode, ctx = _toks(m, a.key, a.chords); lm = m["lm"]
    pre = "M:" if mode == "major" else "m:"
    cands = [t for t in m["uni"] if t.startswith(pre)]
    pr = sorted(((lm.prob([BOS] + ctx, t), t) for t in cands), reverse=True)[:a.top]
    for p, t in pr:
        r, q = untok(t, tonic); print(f"{chord_name(r, q):<8} {t:<8} P={p:.3f}  ({-math.log2(p):.2f} bits)")
    return 0

def cmd_score(a):
    m = load(a.model); _, _, seq = _toks(m, a.key, a.chords); lm = m["lm"]
    b = lm.bits(seq if seq[0] == BOS else [BOS] + seq)[1:]
    print(f"{np.mean(b):.2f} bits/acorde · total {sum(b):.1f} · peor transición: {max(b):.1f} bits en posición {int(np.argmax(b)) + 1}")
    return 0

def emission_table(mel, info, seg, nseg, tonic, mode, cands, beta):
    scale = {(tonic + i) % 12 for i in ([0, 2, 4, 5, 7, 9, 11] if mode == "major" else [0, 2, 3, 5, 7, 8, 10])}
    E = np.zeros((nseg, len(cands)))
    for s in range(nseg):
        t0, t1 = s * seg, (s + 1) * seg
        ns = [n for n in mel if t0 - 1e-6 <= n.on < t1 - 1e-6]
        if not ns: continue
        for j, c in enumerate(cands):
            r, q = untok(c, tonic); pcs = set(chord_pcs(r, q)); tot = den = 0.0
            for n in ns:
                w = n.dur * (1.5 if abs(n.on - t0) < 1e-6 else 1.0)
                pc = n.pitch % 12; v = 1.0 if pc in pcs else (0.25 if pc in scale else -0.8)
                tot += w * v; den += w
            E[s, j] = beta * tot / den
    return E

def decode(lm, cands, E, order, pen):
    """Viterbi exacto. Estado = últimos `order` tokens; transición = log2 P del LM;
    pen[s,j] se resta de la emisión (penalización de diversidad)."""
    nseg, cache = E.shape[0], {}
    def lp(ctx, w):
        k = (ctx, w)
        if k not in cache: cache[k] = math.log2(lm.prob(list(ctx), w))
        return cache[k]
    layer = {(BOS,) * order: 0.0}; back = []
    for s in range(nseg):
        new, bp = {}, {}
        for st, b in layer.items():
            for j, c in enumerate(cands):
                v = b + lp(st, c) + E[s, j] - pen[s, j]
                nst = (st + (c,))[-order:]
                if nst not in new or v > new[nst]: new[nst], bp[nst] = v, (st, c)
        layer = new; back.append(bp)
    st = max(layer, key=layer.get); sc = layer[st]; path = []
    for s in range(nseg - 1, -1, -1):
        st, c = back[s][st]; path.append(c)
    return sc, path[::-1]

def harmonize(mel, info, model, key=None, seg=None, K=4, diversity=3.0, beta=2.0, order=1, ncand=30):
    seg = seg or model.get("seg") or info["bar_beats"]
    tonic, mode = parse_key(key) if key else detect_key(mel)[:2]
    pre = "M:" if mode == "major" else "m:"
    cands = [t for t, _ in sorted(model["uni"].items(), key=lambda kv: -kv[1]) if t.startswith(pre)][:ncand]
    end = max(n.off for n in mel); nseg = max(1, int(math.ceil(end / seg - 1e-9)))
    E = emission_table(mel, info, seg, nseg, tonic, mode, cands, beta)
    pen = np.zeros_like(E); sols = []
    for _ in range(K):
        sc, path = decode(model["lm"], cands, E, order, pen)
        if any(path == s["path"] for s in sols): break
        sols.append(dict(path=path, score=sc))
        for s, c in enumerate(path): pen[s, cands.index(c)] += diversity
    for s in sols:
        s["chords"] = [chord_name(*untok(t, tonic)) for t in s["path"]]
        s["lm_bits"] = round(float(np.mean(model["lm"].bits([BOS] + s["path"])[1:])), 2)
    return sols, tonic, mode, seg

def chords_to_midi(path, chords, seg, bpm):
    tr = []
    for i, c in enumerate(chords):
        r, q, _ = parse_chord(c)
        pcs = chord_pcs(r, q); base = 48 + ((pcs[0] - 48) % 12)
        for k, pc in enumerate(pcs): tr.append(Note(i * seg, seg * 0.95, base + (pc - pcs[0]) % 12 + (12 if k else 0), 70))
    write_notes(path, [tr], bpm=bpm, names=["chords"])

def cmd_harm(a):
    model = load(a.model); info = read_notes(a.midi); mel = skyline(info["notes"])
    if not mel: return 2
    sols, tonic, mode, seg = harmonize(mel, info, model, a.key, a.seg, a.k, a.diversity, a.beta, a.order)
    print(f"tonalidad {key_name(tonic, mode)} · segmento {seg:g} pulsos · {len(sols)} alternativas")
    for i, s in enumerate(sols, 1):
        print(f"[{i}] puntuación {s['score']:.1f} · {s['lm_bits']} bits/acorde (LM)\n    " + " ".join(s["chords"]))
        if a.midi_out: chords_to_midi(f"{a.midi_out}_{i}.mid", s["chords"], seg, info["bpm"])
    if a.json: json.dump(sols, open(a.json, "w"), indent=1, ensure_ascii=False, default=str)
    return 0

def selftest():
    import tempfile, random
    r = random.Random(5); tmp = tempfile.mkdtemp()
    nxt = {"C": ["F", "G", "Am", "C"], "F": ["G", "C", "Dm"], "G": ["C", "Am", "C"], "Am": ["F", "Dm", "G"], "Dm": ["G", "G", "F"]}
    lines = []
    for _ in range(120):
        c, seq = "C", ["C"]
        for _ in range(11): c = r.choice(nxt[c]); seq.append(c)
        lines.append("C: " + " ".join(seq))
    open(os.path.join(tmp, "c.txt"), "w").write("\n".join(lines))
    class A: pass
    a = A(); a.corpus, a.output, a.order, a.discount, a.seg = os.path.join(tmp, "c.txt"), os.path.join(tmp, "m.json"), 3, 0.75, None
    cmd_train(a); m = load(a.output)
    cands = sorted(((m["lm"].prob([BOS, "M:0|", "M:5|"], t), t) for t in m["uni"] if t.startswith("M:")), reverse=True)
    ok1 = cands[0][1] in ("M:7|", "M:0|", "M:2|m")  # tras C F: G, C o Dm
    ok_bad = m["lm"].prob([BOS, "M:0|", "M:5|"], "M:7|") > m["lm"].prob([BOS, "M:0|", "M:5|"], "M:1|")
    print("tras C F, top:", cands[0][1], "→", "OK" if ok1 and ok_bad else "FALLO")
    # melodía sobre C Am F G (un acorde por compás, 4/4)
    prog = [("C", [60, 64, 67, 64]), ("Am", [69, 72, 64, 69]), ("F", [65, 69, 72, 69]), ("G", [67, 71, 74, 71])]
    mel = [Note(b * 4 + i, 0.9, p, 90) for b, (_, ps) in enumerate(prog) for i, p in enumerate(ps)]
    mp = os.path.join(tmp, "mel.mid"); write_notes(mp, [mel], bpm=100)
    info = read_notes(mp); sols, tonic, mode, seg = harmonize(skyline(info["notes"]), info, m, "C", 4, K=3, diversity=3.0)
    want = ["C", "Am", "F", "G"]; hit = sum(x == y for x, y in zip(sols[0]["chords"], want))
    distinct = len({tuple(s["chords"]) for s in sols}) == len(sols)
    print("mejor:", sols[0]["chords"], f"({hit}/4)  alternativas distintas:", distinct)
    ok2 = hit >= 3 and distinct and len(sols) >= 2
    for s in sols[1:]: print("  alt:", s["chords"])
    print("SELFTEST", "OK" if ok1 and ok_bad and ok2 else "FALLO"); return 0 if ok1 and ok_bad and ok2 else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="LM de acordes + armonización k-mejores diversa")
    sp = ap.add_subparsers(dest="cmd", required=True)
    t = sp.add_parser("train"); t.add_argument("corpus"); t.add_argument("-o", "--output", required=True)
    t.add_argument("--order", type=int, default=3); t.add_argument("--discount", type=float, default=0.75)
    t.add_argument("--seg", type=float, default=None, help="pulsos por segmento (defecto: 1 compás)")
    for nm in ("suggest", "score"):
        s = sp.add_parser(nm); s.add_argument("-m", "--model", required=True); s.add_argument("--key", required=True)
        s.add_argument("--chords", required=True)
        if nm == "suggest": s.add_argument("--top", type=int, default=6)
    h = sp.add_parser("harmonize"); h.add_argument("midi"); h.add_argument("-m", "--model", required=True)
    h.add_argument("--key"); h.add_argument("--seg", type=float); h.add_argument("--k", type=int, default=4)
    h.add_argument("--diversity", type=float, default=3.0); h.add_argument("--beta", type=float, default=2.0)
    h.add_argument("--order", type=int, default=1, choices=[1, 2]); h.add_argument("--midi-out"); h.add_argument("--json")
    sp.add_parser("selftest")
    a = ap.parse_args(argv)
    return dict(train=cmd_train, suggest=cmd_suggest, score=cmd_score, harmonize=cmd_harm).get(a.cmd, lambda _: selftest())(a)

if __name__ == "__main__":
    sys.exit(main())
