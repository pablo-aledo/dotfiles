#!/usr/bin/env python3
"""
plan_composer.py — Plan Composer: compone una obra ejecutando un plan por
secciones con los operadores de la suite (versión 0.1).

Fundamento
  El tema (YAML) aporta melodía y acordes. El plan dice, por sección, su papel,
  longitud, armonía, textura, tensión y tempo. Internamente todo se trabaja en
  La menor y se transporta a la tonalidad del tema al final.

Papeles
  intro       solo acompañamiento
  exponer     tema literal (también para el regreso)
  variar      tema con ornamentos automáticos
  contraste   cabeza del motivo llevada a notas del acorde (armonía: plr: PLPL…)
  desarrollar motivo con operadores de group_program (ops) en secuencia
  transicion  subdominante y dominante; la línea baja y frena antes del regreso
  coda        notas largas; el último acorde puede transformarse (last: P)

Operadores usados
  plr_variations (armonía), group_program (inversión, retrógrado), rhythm_dft
  (rotate_bass), performer (fraseo y pedal), tempo_designer (tempo).

Subcomandos
  render plan.yaml tema.yaml -o obra.mid [--seed 1]
  show   plan.yaml tema.yaml          compases, papel, acorde y tensión
  narrator obra_plan.json -o plan.yaml   convierte el plan de narrator (no usa
                                         sus tonalidades por sección)
  selftest
En el plan, «chords: tema» y «start: tema» derivan la armonía del tema.

Ejemplo de plan (plan.yaml)
  Campos por sección: role, bars; opcionales tension (valor o lista), bpm,
  texture (abierto|arpegio|332|octavas), chords (lista o «tema»), plr + start,
  ops (invert|retro), rotate_bass (compases de la sección, desde 0), last.

    sections:
      - {role: intro, bars: 4, chords: [Am, F, Dm, E], texture: abierto, tension: [0.15, 0.3], bpm: 82}
      - {role: exponer, bars: 8, tension: [0.3, 0.45], bpm: 92}
      - {role: variar, bars: 8, tension: [0.45, 0.65], bpm: 92}
      - {role: contraste, bars: 8, start: C, plr: PLPLPLR, texture: abierto, tension: [0.3, 0.5], bpm: 86}
      - {role: desarrollar, bars: 8, chords: [F, Dm, Bb, G, Am, F, E, E], ops: [invert, retro],
         tension: [0.55, 0.75, 1.0, 0.8], rotate_bass: [4, 5], bpm: 104}
      - {role: exponer, bars: 8, tension: [0.4, 0.5, 0.35], bpm: 90}
      - {role: coda, bars: 4, chords: [Am, Dm, E, Am], last: P, texture: abierto, tension: [0.3, 0.08], bpm: 70}

Ejemplo de tema (tema.yaml)
  8 compases de 4/4; nota+octava:duración en pulsos (C4 = do central, -:1 =
  silencio); acordes mayores o menores, entre comillas si hay dos en un compás.

    key: Am
    chords: [Am, G, F, E, Am, C, Dm, "E Am"]
    bars:
      - "A4:.5 C5:.5 E5:1.5 D5:.5 C5:1"
      - "D5:1.5 B4:.5 G4:1 B4:1"
      - "C5:.5 D5:.5 E5:1 A5:1.5 G5:.5"
      - "F5:.5 E5:.5 D5:.5 E5:.5 B4:2"
      - "A4:.5 C5:.5 E5:1.5 F5:.5 E5:1"
      - "G5:1.5 E5:.5 C5:1 E5:1"
      - "F5:1 A5:1.5 F5:.5 E5:.5 D5:.5"
      - "C5:1 B4:1 A4:2"

Limitaciones: 4/4; tema de 8 compases en modo menor; acordes mayores o menores;
performer y tempo_designer deben estar en el PYTHONPATH o junto a este fichero.
"""
import argparse, json, os, subprocess, sys, tempfile
import numpy as np, mido, yaml
from mu_core import Note, write_notes, NOTE_NAMES
from plr_variations import plr, pcs, name
from group_program import apply, Fr
import rhythm_dft

PC = dict(C=0, D=2, E=4, F=5, G=7, A=9, B=11)
SCALE = [9, 11, 0, 2, 4, 5, 7]

def chord(s):
    minor = s.endswith("m"); r = s[:-1] if minor else s
    return (PC[r[0]] + r.count("#") - r[1:].count("b")) % 12, minor

def pitch(s):
    return 12 * (int(s[-1]) + 1) + PC[s[0]] + s.count("#") - s[1:-1].count("b")

def parse_bar(s):
    t, out = 0.0, []
    for tok in s.split():
        n, d = tok.split(":"); d = float(d)
        if n != "-": out.append((t, d, pitch(n)))
        t += d
    if abs(t - 4) > 1e-6: raise ValueError(f"el compás no suma 4 pulsos: {s}")
    return out

def load_theme(th):
    key = chord(th["key"]); shift = (key[0] - 9 + 6) % 12 - 6
    mel = [[(o, d, p - shift) for o, d, p in parse_bar(b)] for b in th["bars"]]
    ch = [[((r - shift) % 12, m) for r, m in (chord(x) for x in str(c).split())] for c in th["chords"]]
    if len(mel) != 8 or len(ch) != 8: raise ValueError("el tema necesita 8 compases y 8 acordes")
    return mel, ch, shift

def snap(p, ch, strong=True):
    ok = set(pcs(ch)) | (set() if strong else {x for x in SCALE if all((x - c) % 12 not in (1, 11) for c in pcs(ch))})
    return min((p + d for d in (0, -1, 1, -2, 2, -3, 3) if (p + d) % 12 in ok), key=lambda q: abs(q - p))

def theme_derived(theme_ch):
    """recorrido con los acordes del tema: 3 7 6 2 1 3 y dos compases de dominante"""
    V = [(4, False)]                                  # Mi mayor, en el marco de La menor
    return [theme_ch[i] for i in (2, 6, 5, 1, 0, 2)] + [V, V]

def section_chords(s, n, theme_ch):
    if s["role"] == "transicion":                     # subdominante y luego dominante
        return [[(2, True)] if i < n // 2 else [(4, False)] for i in range(n)]
    if "plr" in s:
        start = s.get("start", "C")
        first_major = next((c[0] for c in theme_ch if not c[0][1]), (0, False))
        seq = [first_major if start == "tema" else chord(start)]
        for op in s["plr"]: seq.append(plr(seq[-1], op))
        base = [[c] for c in seq]
    elif s.get("chords") == "tema": base = theme_derived(theme_ch)
    elif "chords" in s: base = [[chord(x) for x in str(c).split()] for c in s["chords"]]
    else: base = theme_ch
    out = [list(base[i % len(base)]) for i in range(n)]
    if s.get("last"): out[-1] = [plr(out[-1][-1], s["last"])]
    return out

def melody(role, s, chs, theme):
    n = len(chs); out = []
    head = theme[0][:4]
    motif = [(Fr(o).limit_denominator(16), p - head[0][2], Fr(d).limit_denominator(16)) for o, d, p in theme[0]]
    for i in range(n):
        ch = chs[i][0]
        if role == "intro": bar = []
        elif role == "exponer": bar = theme[i % 8]
        elif role == "variar":
            bar = []
            for o, d, p in theme[i % 8]:
                if d >= 1.5 and i % 2 == 0:          # nota vecina superior antes de sostener
                    up = next(p + k for k in (1, 2) if (p + k) % 12 in SCALE)
                    bar += [(o, .25, p), (o + .25, .25, up), (o + .5, d - .5, p)]
                else: bar.append((o, d, p))
        elif role == "contraste":
            lift = 12 if (i // 2) % 2 else 0
            bar = [(o + 1, d if o + d < 2.5 else 3 - o, snap(p + lift - 5, ch)) for o, d, p in head if o < 3]
        elif role == "desarrollar":
            ops = s.get("ops", ["invert", "retro"])
            m = apply(motif, ops[(i // 2) % len(ops)]) if i % 2 else motif
            start = head[0][2] + [0, 3, 5, 7, 10, 12, 15, 14][min(7, i * 8 // n)]
            if i >= n - 2:                           # clímax y caída
                top = snap(head[0][2] + 19, ch)
                bar = [(0, 1, top - 5), (1, 1, snap(top - 3, ch)), (2, 2, top)] if i == n - 2 else \
                      [(k * .5, .5, snap(top - 2 * k, ch, k % 2 == 0)) for k in range(6)]
            else:
                bar = [(float(o), float(d), snap(start + p - (m[0][1] if i % 2 else 0), ch, float(o) % 2 == 0))
                       for o, p, d in m]
        elif role == "transicion":                   # la línea baja hasta la sensible
            if i == n - 1: bar = [(0, 1.5, 71), (1.5, .5, 72), (2, 2, 68)]
            else:
                top = 84 - int(round(12 * i / max(1, n - 1)))
                a = snap(top, ch); b2 = snap(a - 3, ch); c = snap(b2 - 2, ch)
                bar = [(0, 2, a), (2, 1, b2), (3, 1, c)]
        else:                                        # coda
            top = snap(head[0][2] + (7 if i == 0 else 4), ch)
            bar = [(0, 4, snap(head[0][2], ch))] if i == n - 1 else [(0, 2, top), (2, 2, snap(top - 4, ch))]
        out.append(bar)
    return out

def accompaniment(chs, texture):
    out = []
    for k, (r, _) in enumerate(chs):
        c = chs[k]; d = 4 / len(chs); o = k * d
        a, third, fifth = pcs(c); root = 40 + (a - 40) % 12; f5 = root + (fifth - a) % 12
        t3 = root + 12 + (third - a) % 12; oct_ = root + 12
        if texture == "abierto": ev = [(0, d, root), (.5, d - .5, f5), (1, d - 1, t3)]
        elif texture == "332":
            ev = [(s + e, l - e, p) for s, l in ((0, 1.5), (1.5, 1.5), (3, 1)) if s < d
                  for e, p in ((0, root), (.5, f5), (.5, t3))]
        elif texture == "octavas":
            ev = [(b, .9, p) for b in range(int(d)) for p in ((root - 12, root) if b % 2 == 0 else (f5, oct_, t3))]
        else:
            fig = [root, f5, oct_, t3, f5 + 12, t3, oct_, f5]
            ev = [(i * .5, .8, p) for i, p in enumerate(fig[:int(d * 2)])]
        out += [(o + s, l, p) for s, l, p in ev]
    return out

def build(plan, th):
    theme, theme_ch, shift = load_theme(th)
    bars = []
    for s in plan["sections"]:
        role = s["role"]; n = s["bars"]
        chs = section_chords(s, n, theme_ch)
        mel = melody(role, s, chs, theme)
        t = s.get("tension", .4); t = t if isinstance(t, list) else [t, t]
        ten = np.interp(np.linspace(0, 1, n), np.linspace(0, 1, len(t)), t)
        for i in range(n):
            x = float(ten[i])
            tex = s.get("texture") or ("arpegio" if x < .55 else "332" if x < .8 else "octavas")
            acc = accompaniment(chs[i], tex)
            if i in [j % n for j in s.get("rotate_bass", [])]:
                ns = rhythm_dft.vary(dict(notes=[Note(o, d, p) for o, d, p in acc], bar_beats=4.0), "rotate", 2, 4, False)
                acc = [(m.on, m.dur, m.pitch) for m in ns]
            bars.append(dict(role=role, chords=chs[i], mel=mel[i], acc=acc, ten=x, bpm=s.get("bpm", 92)))
    return bars, shift

def helper(script, *args):
    here = [os.path.dirname(os.path.abspath(__file__))] + sys.path
    path = next((os.path.join(d, script) for d in here if os.path.exists(os.path.join(d, script))), None)
    if not path: sys.exit(f"no encuentro {script}")
    r = subprocess.run([sys.executable, path, *args], capture_output=True, text=True)
    if r.returncode: sys.exit(f"{script} falló:\n{r.stdout[-400:]}{r.stderr[-800:]}")

def render(bars, shift, output, seed=1):
    M, A = [], []
    for b, bar in enumerate(bars):
        M += [Note(b * 4 + o, d, p + shift, 80) for o, d, p in bar["mel"]]
        if bar["ten"] >= .85: M += [Note(b * 4 + o, d, p + shift - 12, 70) for o, d, p in bar["mel"]]
        A += [Note(b * 4 + o, d, p + shift, 60) for o, d, p in bar["acc"]]
    with tempfile.TemporaryDirectory() as tmp:
        a, b_, c = (os.path.join(tmp, f"{k}.mid") for k in "abc")
        write_notes(a, [M, A], bars[0]["bpm"], (4, 4))
        helper("performer.py", a, "--output", b_, "--style", "romantico", "--melody-track", "1", "--no-rubato", "--seed", str(seed))
        mid = mido.MidiFile(b_)
        for k, tr in enumerate([t for t in mid.tracks if any(m.type == "note_on" for m in t)]):
            at = 0
            for m in tr:
                at += m.time
                if m.type == "note_on" and m.velocity:
                    x = bars[min(len(bars) - 1, int(at / mid.ticks_per_beat // 4))]["ten"]
                    m.velocity = int(np.clip((55 + 58 * x if k == 0 else 30 + 45 * x) + (m.velocity - 64) * .25, 20, 122))
        mid.save(c)
        secs = []
        for i, bar in enumerate(bars):
            nxt = bars[i + 1] if i + 1 < len(bars) else None
            if i == 0 or bar["bpm"] != bars[i - 1]["bpm"]: secs += ["--section", f"{i+1}:{bar['bpm']}"]
            if nxt and nxt["role"] == "exponer" and bar["role"] in ("desarrollar", "transicion"):   # frena antes del regreso
                secs += ["--section", f"{i+1}:{int(bar['bpm'] * .72)}"]
        helper("tempo_designer.py", c, "--output", os.path.abspath(output), *secs, "--shape", "smooth", "--final-rit", "3", "--no-json")

def from_narrator(p):
    """plan JSON de narrator -> plan por secciones: exposición, contraste (máx. 8),
    desarrollo que SUBE hasta 4 compases antes del regreso, transición que baja, regreso y coda.
    Los bloques intermedios de narrator se funden y se redistribuyen."""
    secs, ten, bpm = p["sections"], p["curves"]["tension"], int(p["tempo_bpm"])
    first, last = int(secs[0]["bars"]), int(secs[-1]["bars"])
    ret = int(secs[-1]["start_bar"])
    con = min(8, (ret - first) // 2)
    end = ret - 4                       # 4 compases de bajada antes del regreso
    if end - first - con < 4: sys.exit("plan demasiado corto entre exposición y regreso")
    at = lambda i: round(float(ten[min(len(ten) - 1, max(0, i))]), 2)
    low = min(0.5, at(first + con // 2))
    out = [dict(role="exponer", bars=first, bpm=bpm, tension=[at(0), at(first - 1)]),
           dict(role="contraste", bars=con, bpm=int(bpm * .95), start="tema", plr="PLPLPLR",
                texture="abierto", tension=[at(first - 1), low]),
           dict(role="desarrollar", bars=end - first - con, bpm=int(bpm * 1.12), chords="tema",
                ops=["invert", "retro"], tension=[low, .65, .8, 1.0, .95]),
           dict(role="transicion", bars=ret - end, bpm=int(bpm * .95), tension=[.7, .25]),
           dict(role="exponer", bars=min(8, last), bpm=bpm, tension=[.35, .5, .3])]
    if last > 8:
        out.append(dict(role="coda", bars=last - 8, chords=["Am", "Dm", "E", "Am"], last="P",
                        texture="abierto", tension=[.25, .08], bpm=int(bpm * .75)))
    return dict(sections=out)

def cmd_narrator(a):
    plan = from_narrator(json.load(open(a.narrator)))
    yaml.safe_dump(plan, open(a.output, "w"), sort_keys=False, allow_unicode=True)
    for s in plan["sections"]: print(f"{s['role']:<12}{s['bars']:>3} compases  tensión {s['tension']}")

def cmd_show(a):
    bars, shift = build(yaml.safe_load(open(a.plan)), yaml.safe_load(open(a.theme)))
    for i, b in enumerate(bars):
        ch = " ".join(name(((r + shift) % 12, m)) for r, m in b["chords"])
        print(f"{i+1:>3} {b['role']:<12}{ch:<10}{b['ten']:.2f}")

def cmd_render(a):
    bars, shift = build(yaml.safe_load(open(a.plan)), yaml.safe_load(open(a.theme)))
    render(bars, shift, a.output, a.seed); print(f"{len(bars)} compases → {a.output}")

def selftest(a=None):
    th = dict(key="Dm", bars=["D4:1 F4:1 A4:2"] * 8, chords=["Dm"] * 8)
    plan = dict(sections=[dict(role="exponer", bars=8), dict(role="contraste", bars=4, plr="PL", start="C")])
    bars, shift = build(plan, th)
    ok = (len(bars) == 12 and [p + shift for _, _, p in bars[0]["mel"]] == [62, 65, 69]
          and all((p % 12) in pcs(b["chords"][0]) for b in bars[8:] for _, _, p in b["mel"]))
    print("SELFTEST", "OK" if ok else "FALLO"); return 0 if ok else 1

def main(argv=None):
    ap = argparse.ArgumentParser(description="Compositor por plan")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n, f in (("render", cmd_render), ("show", cmd_show)):
        p = sp.add_parser(n); p.add_argument("plan"); p.add_argument("theme"); p.set_defaults(f=f)
        if n == "render": p.add_argument("-o", "--output", required=True); p.add_argument("--seed", type=int, default=1)
    p = sp.add_parser("narrator"); p.add_argument("narrator"); p.add_argument("-o", "--output", required=True); p.set_defaults(f=cmd_narrator)
    sp.add_parser("selftest").set_defaults(f=selftest)
    a = ap.parse_args(argv); return a.f(a) or 0

if __name__ == "__main__":
    sys.exit(main())
