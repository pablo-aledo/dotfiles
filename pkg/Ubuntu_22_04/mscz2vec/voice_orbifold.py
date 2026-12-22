#!/usr/bin/env python3
"""
voice_orbifold.py — Voice Orbifold: conducción de voces SATB como GEOMETRÍA con
Viterbi EXACTO sobre el espacio de voicings
(versión 1.0).
────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
voice_leader.py aplica reglas como penalizaciones con búsqueda en haz (beam 16):
no garantiza el óptimo ni evita siempre paralelas/cruces. Aquí, siguiendo a
Tymoczko, el movimiento de un acorde a otro es una distancia en el espacio de
alturas (L1 por voz) y el problema es un camino mínimo:
  · ESPACIO DE ESTADOS por acorde: todas las colocaciones (B,T,A,S) de las
    notas del acorde en los rangos SATB (con duplicaciones), con orden estricto
    B<T<A<S, espaciado S-A≤12, A-T≤12, T-B≤19, completitud (fundamental, 3ª y 7ª
    obligatorias; la 5ª es opcional en tríadas y 7as) y bajo de la inversión si
    el acorde es «C/E».
  · COSTE de transición = Σ|movimiento por voz| (o −log2 p de un prior
    aprendido de corales con `train`) + penalizaciones blandas (saltos >5ª en
    voces altas, saltos de 7ª, 5as/8as directas entre extremas, duplicar 3ª/7ª/
    sensible, bajo en 2ª inversión...) + restricciones DURAS (peso 1000):
      R01/R02 5as y 8as consecutivas/paralelas entre cualquier par de voces,
      R04/R05 cruces y solapamientos, R09 sensible de V7→I sube en S y B,
      R10 la 7ª del acorde anterior baja por grado (o se retiene si es nota común).
  · Viterbi EXACTO (programación dinámica sobre todos los voicings): el camino
    devuelto es el de coste global mínimo; si no existe camino sin violar duras
    (coste ≥ 1000) lo dice.
  · Soprano fijada (--soprano) = el conjunto de estados de la voz S se reduce a
    esa altura. Si no es nota del acorde se trata como nota extraña (sin exigir
    completitud sobre ella).
  · distancia mínima de voice leading entre acordes (min_vl): emparejamiento de
    coste mínimo en pitch circular o lineal (permutación exacta n≤5, DP exacto
    por máscara de bits para n>5).
  · neo: mínimos movimientos neo-Riemannianos P/L/R entre tríadas (BFS exacta).
────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  voice --chords "Cm G7 Fm Bb7" [--soprano melodia.mid] [--prior prior.json]
        [--beats 4] [--bpm 80] -o out.mid       (acordes "Cm:2 G7:2" = pulsos)
  train DIR_MIDIS -o prior.json [--synth N] [--seed S]
        (MIDIs de 4 voces = 4 pistas; sin corpus genera N corales sintéticos)
  compare [--n 40] [--seed S]       voice_leader vs voice_orbifold vs voraz propio
  neo C Am                          movimientos P/L/R mínimos entre dos tríadas
  selftest                          datos sintéticos con verdad conocida

────────────────────────────────────────────────────────────────────────────
Limitaciones honestas
────────────────────────────────────────────────────────────────────────────
  · Optimiza solo la conducción acorde a acorde (cada acorde = un bloque): no
    modela figuración, retardos ni notas de paso. Las duraciones solo ordenan.
  · R09 se aplica a V7→I (dominante de 7ª que baja una 5ª); no hay análisis de
    tonalidad general. Voces internas: la sensible puede subir, o bajar a la 5ª.
  · Con soprano fijada puede no existir solución sin violar duras: entonces
    devuelve la de mínimo coste y avisa (infeasible).
  · El prior sintético aprende del propio generador (corales con ruido): sirve
    para comprobar la mecánica; con corales reales (p.ej. Bach) el efecto será otro.
  · Rangos/espaciado fijos (los mismos que voice_leader).
Rc: 0 ok · 1 error · 2 sin solución sin violaciones · selftest != 0 si falla.
"""
import argparse, glob, itertools, json, math, os, sys, tempfile, time
import numpy as np
from mu_core import read_notes, write_notes, Note, die, parse_chord, chord_pcs, QUALITIES, NOTE_NAMES

HARD = 1000.0
VN = ["B", "T", "A", "S"]                         # orden interno (grave → agudo)
RNG_ = {"B": (36, 60), "T": (48, 69), "A": (53, 74), "S": (60, 81)}
CENTRE = np.array([48, 57, 63, 69], float)
SEVENTH_Q = {"7", "maj7", "m7", "m7b5"}
FIFTH_OPT = {"", "m", "7", "maj7", "m7"}
PAIRS = [(i, j) for i in range(4) for j in range(i + 1, 4)]

# ─────────────────────────────────────────────────────────────────────────────
#  Geometría: distancia mínima de voice leading y neo-Riemann
# ─────────────────────────────────────────────────────────────────────────────

def _d(x, y, circular):
    d = abs(x - y)
    if circular: d %= 12; d = min(d, 12 - d)
    return d

def _assign(a, b, circular):
    n = len(a)
    C = [[_d(x, y, circular) for y in b] for x in a]
    if n <= 5:
        return min(sum(C[i][p[i]] for i in range(n)) for p in itertools.permutations(range(n)))
    INF = 10 ** 9; dp = [INF] * (1 << n); dp[0] = 0
    for mask in range(1 << n):
        if dp[mask] >= INF: continue
        i = bin(mask).count("1")
        if i >= n: continue
        for j in range(n):
            if not mask >> j & 1:
                v = dp[mask] + C[i][j]
                if v < dp[mask | 1 << j]: dp[mask | 1 << j] = v
    return dp[(1 << n) - 1]

def min_vl(a, b, circular=True):
    """Distancia mínima de voice leading entre dos multiconjuntos (a, b). Si los
    tamaños difieren, se duplican notas de la menor de la mejor forma posible."""
    a, b = list(a), list(b)
    if len(a) > len(b): a, b = b, a
    k = len(b) - len(a)
    if k == 0: return _assign(a, b, circular)
    best = None
    for extra in itertools.combinations_with_replacement(range(len(a)), k):
        v = _assign(a + [a[i] for i in extra], b, circular)
        best = v if best is None else min(best, v)
    return best

def parse_triad(s):
    root, q, _ = parse_chord(s)
    if q not in ("", "m"): raise ValueError(f"neo solo admite tríadas mayores/menores: {s!r}")
    return root, q == "m"

def _plr(t, op):
    r, minor = t
    if not minor: return {"P": (r, True), "L": ((r + 4) % 12, True), "R": ((r + 9) % 12, True)}[op]
    return {"P": (r, False), "L": ((r + 8) % 12, False), "R": ((r + 3) % 12, False)}[op]

def triad_name(t): return NOTE_NAMES[t[0]] + ("m" if t[1] else "")
def triad_pcs(t): return [(t[0] + i) % 12 for i in ((0, 3, 7) if t[1] else (0, 4, 7))]

def neo_paths(a, b):
    """Todas las secuencias P/L/R de longitud mínima de a a b (BFS exacta)."""
    if a == b: return [""]
    frontier = {a: [""]}; seen = {a}
    while frontier:
        nxt = {}
        for s, paths in frontier.items():
            for op in "PLR":
                t = _plr(s, op)
                if t in seen and t not in nxt: continue
                nxt.setdefault(t, []).extend(p + op for p in paths)
        seen |= set(nxt)
        if b in nxt: return sorted(set(nxt[b]))
        frontier = nxt
    return []

def cmd_neo(a):
    try: A, B = parse_triad(a.a), parse_triad(a.b)
    except ValueError as e: die(str(e))
    paths = neo_paths(A, B)
    print(f"{a.a} → {a.b}: {len(paths[0]) if paths[0] else 0} movimiento(s) P/L/R mínimos; "
          f"distancia de voice leading circular mínima = {min_vl(triad_pcs(A), triad_pcs(B))}")
    for p in paths:
        cur = A; tr = [triad_name(A)]
        for op in p: cur = _plr(cur, op); tr.append(triad_name(cur))
        print("  " + (p or "(idéntico)") + "   " + " → ".join(tr))
    return 0

# ─────────────────────────────────────────────────────────────────────────────
#  Acordes y espacio de estados
# ─────────────────────────────────────────────────────────────────────────────

class CInfo:
    def __init__(s, name, beats=4.0):
        s.name = name; s.beats = beats
        s.root, s.q, s.bass = parse_chord(name)
        iv = QUALITIES[s.q]; s.ivs = iv; s.pcs = tuple((s.root + i) % 12 for i in iv)
        req = [0, 1] + ([3] if len(iv) > 3 else [])
        if s.q not in FIFTH_OPT: req.append(2)
        s.req = [s.pcs[i] for i in req]
        s.seventh = s.pcs[3] if (s.q in SEVENTH_Q and len(s.pcs) > 3) else None

def parse_progression(txt, default=4.0):
    out = []
    for tok in txt.replace(",", " ").split():
        nm, _, d = tok.partition(":")
        out.append(CInfo(nm, float(d) if d else default))
    if not out: raise ValueError("progresión vacía")
    return out

def enum_states(c, s_fixed=None):
    cand = []
    for v in VN:
        lo, hi = RNG_[v]
        if v == "S" and s_fixed is not None: cand.append(np.array([s_fixed]))
        else: cand.append(np.array([p for p in range(lo, hi + 1) if p % 12 in c.pcs]))
    B, T, A, S = [x.ravel() for x in np.meshgrid(*cand, indexing="ij")]
    m = (B < T) & (T < A) & (A < S) & (S - A <= 12) & (A - T <= 12) & (T - B <= 19)
    if c.bass is not None: m &= (B % 12 == c.bass)
    st = np.stack([B, T, A, S], axis=1)[m]
    pc = st % 12
    keep = np.ones(len(st), bool)
    for r in c.req: keep &= (pc == r).any(axis=1)
    return st[keep]

def state_cost(c, st, slash):
    n = len(st); cost = np.zeros(n); pc = st % 12
    cnt = np.stack([(pc == p).sum(axis=1) for p in c.pcs], axis=1)           # (n, nchord)
    bidx = np.full(n, -1)
    for k, p in enumerate(c.pcs): bidx[pc[:, 0] == p] = k
    bc = {0: 0.0, 1: 0.6, 2: 0.0 if slash else 2.5, 3: 3.0}
    if c.q == "sus4": bc[1] = 1.0
    cost += np.array([bc.get(k, 3.0) for k in bidx])
    if slash: cost *= 0
    dbl = {0: 0.0, 1: 1.0 if c.q == "sus4" else 3.0, 2: 0.4, 3: 6.0}
    for k in range(len(c.pcs)):
        cost += (cnt[:, k] >= 2) * dbl.get(k, 0.0)
        cost += (cnt[:, k] >= 3) * 2.0
    if c.q == "7": cost += (cnt[:, 1] >= 2) * 3.0                            # sensible duplicada
    if len(c.pcs) > 2 and c.q in FIFTH_OPT:
        cost += (cnt[:, 2] == 0) * (0.3 if c.seventh is not None else 2.0)
    cost += 0.03 * np.abs(st - CENTRE).sum(axis=1)
    return cost

def prior_tables(prior):
    """-> (4, 25) costes −log2 p por voz (orden B,T,A,S) para Δ∈[−12,12]."""
    if prior is None: return None
    tab = np.zeros((4, 25))
    for i, v in enumerate(VN):
        row = prior["voices"][v]; cnts = np.array([row.get(str(d), 0) for d in range(-12, 13)], float)
        tab[i] = -np.log2((cnts + 0.5) / (cnts.sum() + 0.5 * 25))
    return tab

def trans_cost(c0, c1, P, N, ptab=None, lam=1.0):
    """Matriz (n0, n1) de coste (blando + 1000·violaciones duras)."""
    Pp = P[:, None, :]; Nn = N[None, :, :]; D = Nn - Pp; A_ = np.abs(D)
    if ptab is None: cost = A_.sum(-1).astype(float)
    else:
        idx = np.clip(D + 12, 0, 24)
        cost = sum(lam * ptab[v][idx[..., v]] for v in range(4)) + 0.1 * A_.sum(-1)
    cost = cost + 2.0 * (A_[..., 1:] > 7).sum(-1) + 4.0 * ((A_ == 10) | (A_ == 11)).sum(-1)
    hard = np.zeros(cost.shape)
    for i, j in PAIRS:
        ip = (Pp[..., j] - Pp[..., i]) % 12; inn = (Nn[..., j] - Nn[..., i]) % 12
        same = (ip == inn) & ((ip == 0) | (ip == 7))
        hard += same & ((D[..., i] != 0) | (D[..., j] != 0))
    for i in range(3):                                                      # solapamiento
        hard += (Nn[..., i] >= Pp[..., i + 1]) | (Nn[..., i + 1] <= Pp[..., i])
    if c0.seventh is not None and (c0.root, c0.q) != (c1.root, c1.q):
        sev = (P % 12 == c0.seventh)
        ok = (D == -1) | (D == -2)
        if c0.seventh in c1.pcs: ok = ok | (D == 0)                       # 7ª retenida como nota común
        hard += (sev[:, None, :] & ~ok).sum(-1)
    if c0.q == "7" and c1.root == (c0.root - 7) % 12:
        lt = (P % 12 == (c0.root + 4) % 12)
        for v in (0, 3): hard += lt[:, None, v] & (D[..., v] != 1)
        for v in (1, 2): cost += 3.0 * (lt[:, None, v] & ~((D[..., v] == 1) | (D[..., v] == -3) | (D[..., v] == -4)))
    S_, B_ = 3, 0                                                           # directas entre extremas
    ipn = (Nn[..., S_] - Nn[..., B_]) % 12
    cost += 4.0 * ((np.sign(D[..., S_]) == np.sign(D[..., B_])) & (D[..., S_] != 0) & (A_[..., S_] > 2)
                   & ((ipn == 0) | (ipn == 7)))
    return cost + HARD * hard

def build(chords, sops=None, prior=None):
    states = []; sc = []
    for k, c in enumerate(chords):
        sf = None if sops is None else sops[k]
        st = enum_states(c, sf);
        if len(st) == 0: raise ValueError(f"sin voicings posibles para {c.name} (soprano {sf})")
        states.append(st); sc.append(state_cost(c, st, c.bass is not None))
    return states, sc

def viterbi(chords, states, sc, ptab=None, noise=0.0, rng=None, keep=False):
    dp = sc[0].copy(); bps = []; mats = []
    for k in range(1, len(chords)):
        M = trans_cost(chords[k - 1], chords[k], states[k - 1], states[k], ptab)
        if noise: M = M + noise * rng.exponential(1.0, M.shape)
        if keep: mats.append(M)
        tot = dp[:, None] + M; bp = tot.argmin(0)
        dp = tot[bp, np.arange(M.shape[1])] + sc[k]; bps.append(bp)
    j = int(dp.argmin()); cost = float(dp[j]); path = [j]
    for bp in reversed(bps): j = int(bp[j]); path.append(j)
    path = path[::-1]
    return path, cost, mats

def greedy(chords, states, sc, ptab=None):
    i = int(sc[0].argmin()); path = [i]; cost = float(sc[0][i])
    for k in range(1, len(chords)):
        M = trans_cost(chords[k - 1], chords[k], states[k - 1][[i]], states[k], ptab)[0] + sc[k]
        i = int(M.argmin()); path.append(i); cost += float(M[i])
    return path, cost

def to_voicings(states, path):
    """-> lista de tuplas (S,A,T,B)."""
    return [tuple(int(x) for x in states[k][i][::-1]) for k, i in enumerate(path)]

def solve(chords, sops=None, prior=None, noise=0.0, rng=None, method="viterbi"):
    ptab = prior_tables(prior)
    states, sc = build(chords, sops, prior)
    if method == "greedy": path, cost = greedy(chords, states, sc, ptab)
    else: path, cost, _ = viterbi(chords, states, sc, ptab, noise, rng)
    return to_voicings(states, path), cost, [len(s) for s in states]

# ─────────────────────────────────────────────────────────────────────────────
#  Verificador INDEPENDIENTE (bucles escalares, sin reutilizar lo anterior)
# ─────────────────────────────────────────────────────────────────────────────

def verify(chords, V):
    """V: lista de (S,A,T,B). -> dict de contadores de violaciones."""
    r = dict(par5=0, par8=0, cross=0, overlap=0, rango=0, espacio=0, sept=0, sens=0)
    rg = {0: (60, 81), 1: (53, 74), 2: (48, 69), 3: (36, 60)}
    for k, v in enumerate(V):
        for i in range(4):
            if not rg[i][0] <= v[i] <= rg[i][1] and not (i == 0 and k < 0): r["rango"] += 1
        for i in range(3):
            if v[i] < v[i + 1]: r["cross"] += 1
        if v[0] - v[1] > 12 or v[1] - v[2] > 12 or v[2] - v[3] > 19: r["espacio"] += 1
    for k in range(len(V) - 1):
        p, n = V[k], V[k + 1]
        for i in range(4):
            for j in range(i + 1, 4):
                a, b = abs(p[i] - p[j]) % 12, abs(n[i] - n[j]) % 12
                if (p[i], p[j]) == (n[i], n[j]): continue
                if a == 7 and b == 7: r["par5"] += 1
                if a == 0 and b == 0: r["par8"] += 1
        for i in range(3):                              # i = voz superior, i+1 = inferior contigua
            if n[i + 1] >= p[i] or n[i] <= p[i + 1]: r["overlap"] += 1
        c0, c1 = chords[k], chords[k + 1]
        if c0.seventh is not None and (c0.root, c0.q) != (c1.root, c1.q):
            for i in range(4):
                if p[i] % 12 == c0.seventh and (n[i] - p[i]) not in (-1, -2) \
                   and not (n[i] == p[i] and c0.seventh in c1.pcs): r["sept"] += 1
        if c0.q == "7" and c1.root == (c0.root - 7) % 12:
            for i in (0, 3):
                if p[i] % 12 == (c0.root + 4) % 12 and n[i] - p[i] != 1: r["sens"] += 1
    return r

def hard_total(r): return sum(r.values())
def core_total(r): return r["par5"] + r["par8"] + r["cross"] + r["overlap"]

def motion(V):
    return sum(abs(a - b) for p, n in zip(V, V[1:]) for a, b in zip(p, n))

def lower_bound(V):
    return sum(min_vl([x % 12 for x in p], [x % 12 for x in n]) for p, n in zip(V, V[1:]))

# ─────────────────────────────────────────────────────────────────────────────
#  Prior aprendido de corales y corales sintéticos
# ─────────────────────────────────────────────────────────────────────────────

_FUNC = {0: [5, 7, 9, 2], 2: [7], 5: [7, 0, 2], 7: [0, 9], 9: [2, 5]}      # grados (semitonos) mayor
_QDEG = {0: ("", ""), 5: ("", ""), 7: ("", "7"), 2: ("m", "m7"), 9: ("m", "m")}

def synth_progression(rng, n=None):
    n = n or int(rng.integers(6, 10)); key = int(rng.integers(12)); d = 0; out = []
    for k in range(n):
        q = _QDEG[d][1] if (d in (7, 2) and rng.random() < 0.5 or (d == 7 and k >= n - 2)) else _QDEG[d][0]
        out.append(CInfo(NOTE_NAMES[(key + d) % 12] + q, 4.0))
        d = 7 if k == n - 3 else (0 if k == n - 2 else int(rng.choice(_FUNC[d])))
    out[-1] = CInfo(NOTE_NAMES[key], 4.0)
    return out

def synth_chorales(rng, n, noise=1.5):
    res = []
    for _ in range(n):
        ch = synth_progression(rng)
        V, _, _ = solve(ch, noise=noise, rng=rng)
        res.append((ch, V))
    return res

def count_motions(voicings_list):
    cnt = {v: np.zeros(25, int) for v in VN}
    for V in voicings_list:
        for p, n in zip(V, V[1:]):
            for i, v in enumerate(("S", "A", "T", "B")):
                cnt[v][int(np.clip(n[i] - p[i], -12, 12)) + 12] += 1
    return cnt

def make_prior(cnt, n_src):
    return {"tool": "voice_orbifold", "n_sources": n_src,
            "voices": {v: {str(d - 12): int(c) for d, c in enumerate(cnt[v]) if c} for v in VN}}

def read_chorale(path):
    info = read_notes(path); tr = {}
    for n in info["notes"]: tr.setdefault(n.track, []).append(n)
    voices = [sorted(v, key=lambda n: n.on) for v in tr.values() if len(v) >= 4]
    if len(voices) != 4: return None
    voices.sort(key=lambda v: -np.mean([n.pitch for n in v]))
    times = sorted({round(n.on, 4) for v in voices for n in v})
    out = []
    for t in times:
        row = []
        for v in voices:
            cur = [n for n in v if n.on <= t + 1e-6 < n.off + 1e-6]
            if not cur: row = None; break
            row.append(cur[-1].pitch)
        if row: out.append(tuple(row))
    return out if len(out) >= 2 else None

def cmd_train(a):
    files = sorted(glob.glob(os.path.join(a.dir, "*.mid")) + glob.glob(os.path.join(a.dir, "*.midi"))) if os.path.isdir(a.dir) else []
    chor = [c for c in (read_chorale(f) for f in files) if c]
    src = f"{len(chor)} corales de {a.dir}"
    if not chor:
        print(f"[AVISO] sin corales de 4 voces en {a.dir!r}: genero {a.synth} corales sintéticos coherentes")
        rng = np.random.default_rng(a.seed); chor = [V for _, V in synth_chorales(rng, a.synth)]
        src = f"{a.synth} corales sintéticos"
    cnt = count_motions(chor); pr = make_prior(cnt, len(chor))
    json.dump(pr, open(a.output, "w"), indent=1)
    for v in ("S", "A", "T", "B"):
        c = cnt[v]; tot = c.sum(); print(f"  {v}: P(Δ=0)={c[12]/tot:.2f}  P(|Δ|≤2)={c[10:15].sum()/tot:.2f}  n={tot}")
    print(f"[OK] prior de {src} → {a.output}"); return 0

def cross_entropy(prior, voicings_list):
    ptab = prior_tables(prior); tot = 0.0; n = 0
    for V in voicings_list:
        for p, q in zip(V, V[1:]):
            for i, v in enumerate(("S", "A", "T", "B")):
                tot += ptab[VN.index(v)][int(np.clip(q[i] - p[i], -12, 12)) + 12]; n += 1
    return tot / n

# ─────────────────────────────────────────────────────────────────────────────
#  voice
# ─────────────────────────────────────────────────────────────────────────────

def soprano_hints(path, chords):
    notes = read_notes(path)["notes"]; t = 0.0; out = []
    for c in chords:
        cur = [n for n in notes if n.on <= t + 1e-6 < n.off - 1e-6]
        out.append(max(cur, key=lambda n: n.pitch).pitch if cur else None); t += c.beats
    return out

def cmd_voice(a):
    try: ch = parse_progression(a.chords, a.beats)
    except Exception as e: die(f"acordes: {e}")
    sops = None
    if a.soprano:
        sops = soprano_hints(a.soprano, ch)
        if any(s is None for s in sops): die("el soprano no suena al inicio de algún acorde")
    prior = json.load(open(a.prior)) if a.prior else None
    t0 = time.time()
    try: V, cost, ns = solve(ch, sops, prior)
    except ValueError as e: die(str(e))
    dt = time.time() - t0; r = verify(ch, V)
    print(f"{'Acorde':8s}  S   A   T   B    (estados: {ns})")
    for c, v in zip(ch, V): print(f"{c.name:8s} " + " ".join(f"{NOTE_NAMES[x%12]+str(x//12-1):4s}" for x in v))
    mv = motion(V); lb = lower_bound(V)
    print(f"coste óptimo {cost:.2f} · movimiento total {mv} st (cota circular {lb}) · violaciones duras {hard_total(r)} · {dt*1000:.0f} ms")
    infeasible = cost >= HARD
    if infeasible: print("[AVISO] no existe solución sin violar reglas duras:", {k: v for k, v in r.items() if v})
    if a.output:
        tr = [[] for _ in range(4)]; t = 0.0
        for c, v in zip(ch, V):
            for i in range(4): tr[i].append(Note(t, c.beats * 0.98, v[i], 80))
            t += c.beats
        write_notes(a.output, tr, bpm=a.bpm, ts=(4, 4), names=["S", "A", "T", "B"]); print(f"[OK] {a.output}")
    return 2 if infeasible else 0

# ─────────────────────────────────────────────────────────────────────────────
#  compare
# ─────────────────────────────────────────────────────────────────────────────

def load_voice_leader():
    """voice_leader importa midi_dna_unified (opcional), que sale con ERROR si falta
    music21. Se sustituye ese módulo opcional por None (voice_leader ya lo trata como
    ausente: DNA_OK=False). Devuelve el módulo o None."""
    try:
        sys.modules["midi_dna_unified"] = None
        import voice_leader
        return voice_leader
    except BaseException as e:
        return None

def key_for(ch):
    return NOTE_NAMES[ch[0].root] + ("m" if ch[0].q == "m" else " major")

def test_progressions(rng, n):
    P = [synth_progression(rng) for _ in range(n)]
    for s in ("C Am F G7 C", "Cm G7 Fm Bb7 Eb G7 Cm", "C F G7 C", "Am Dm7 G7 C Fmaj7"):
        P.append([CInfo(x) for x in s.split()])
    return P

def run_compare(n, seed, verbose=True):
    rng = np.random.default_rng(seed); progs = test_progressions(rng, n)
    vl = load_voice_leader(); rows = {k: dict(mov=0, core=0, hard=0, ms=0.0, n=0, cost=0.0) for k in ("orbifold", "voraz", "voice_leader")}
    for ch in progs:
        for meth in ("orbifold", "voraz"):
            t0 = time.time(); V, cost, _ = solve(ch, method="greedy" if meth == "voraz" else "viterbi"); dt = time.time() - t0
            rr = verify(ch, V); R = rows[meth]
            R["mov"] += motion(V); R["core"] += core_total(rr); R["hard"] += hard_total(rr); R["ms"] += dt * 1000; R["n"] += 1; R["cost"] += cost
        if vl is not None:
            try:
                t0 = time.time()
                blocks, _ = vl.voice_lead_progression([(c.name, c.beats) for c in ch], key=key_for(ch), style="chorale")
                dt = time.time() - t0
                V = [(b.soprano, b.alto, b.tenor, b.bass) for b in blocks]; rr = verify(ch, V); R = rows["voice_leader"]
                R["mov"] += motion(V); R["core"] += core_total(rr); R["hard"] += hard_total(rr); R["ms"] += dt * 1000; R["n"] += 1
            except Exception as e:
                vl = None; print("[AVISO] voice_leader falló:", e)
    return rows, len(progs), vl is not None

def print_compare(rows, n, have_vl):
    print(f"\n  {n} progresiones (6-9 acordes sintéticos + 4 clásicas). Mismo verificador independiente para todos.")
    print(f"  {'método':14s}{'n':>4s}{'mov. total (st)':>17s}{'mov/trans.':>11s}{'paral+cruce+solap':>19s}{'duras tot.':>11s}{'ms/prog':>9s}")
    trans = None
    for k, R in rows.items():
        if not R["n"]: print(f"  {k:14s}   (no disponible)"); continue
        print(f"  {k:14s}{R['n']:4d}{R['mov']:17d}{R['mov']/max(1,R['n']):11.1f}{R['core']:19d}{R['hard']:11d}{R['ms']/R['n']:9.1f}")
    if not have_vl: print("  (voice_leader no utilizable: comparado solo contra el voraz propio)")

def cmd_compare(a):
    rows, n, hv = run_compare(a.n, a.seed); print_compare(rows, n, hv); return 0

# ─────────────────────────────────────────────────────────────────────────────
#  selftest
# ─────────────────────────────────────────────────────────────────────────────

def cmd_selftest(a):
    ok = True
    def check(c, msg):
        nonlocal ok; print(("  ✔ " if c else "  ✘ ") + msg); ok &= bool(c)
    rng = np.random.default_rng(2024)
    print("— Geometría —")
    cmaj, cmin = [0, 4, 7], [0, 3, 7]
    known = [(cmaj, cmin, 1), (cmaj, [4, 7, 11], 1), (cmaj, [9, 0, 4], 2), (cmaj, cmaj, 0), (cmaj, [1, 5, 8], 3)]
    check(all(min_vl(x, y) == d for x, y, d in known), f"min_vl C→Cm=1, C→Em=1, C→Am=2, C→C=0, C→Db=3 ({[min_vl(x,y) for x,y,_ in known]})")
    try:
        from scipy.optimize import linear_sum_assignment as lsa
        bad = 0
        for _ in range(40):
            n = int(rng.integers(2, 9)); x = rng.integers(0, 12, n); y = rng.integers(0, 12, n)
            Cm = np.array([[_d(p, q, True) for q in y] for p in x]); r_, c_ = lsa(Cm)
            bad += int(Cm[r_, c_].sum() != min_vl(list(x), list(y)))
        check(bad == 0, f"min_vl == scipy linear_sum_assignment en 40 casos aleatorios n=2..8 (discrepancias {bad})")
    except ImportError: print("  · scipy no disponible: salto la comparación con húngaro")
    tri = [(r, m) for r in range(12) for m in (False, True)]
    dist = {}
    for s in tri:
        for t in tri: dist[(s, t)] = len(neo_paths(s, t)[0])
    hist = np.bincount(list(dist.values())); invol = all(_plr(_plr(s, op), op) == s for s in tri for op in "PLR")
    reach = all(len({t for t in tri if dist[(s, t)] >= 0}) == 24 for s in tri[:3])
    check(invol and reach and hist.tolist() == [24, 72, 144, 192, 120, 24] and hist.sum() == 576,
          f"P,L,R involuciones; BFS sobre 24×24 pares: diámetro {len(hist)-1}, histograma {hist.tolist()} (= 24×[1,3,6,8,5,1], grupo diedral de orden 24)")
    check(neo_paths((0, False), (0, True)) == ["P"] and neo_paths((0, False), (9, True)) == ["R"] and neo_paths((0, False), (4, True)) == ["L"],
          "C→Cm=P, C→Am=R, C→Em=L")
    steps_ok = all(min_vl(triad_pcs(s), triad_pcs(_plr(s, op))) == (2 if op == "R" else 1) for s in tri for op in "PLR")
    check(steps_ok, "cada P y L mueve 1 semitono (1 voz) y R mueve 2 (distancia VL circular exacta en las 24 tríadas)")
    print("— Viterbi exacto —")
    bad = 0; nt = 0
    for _ in range(30):
        ch = synth_progression(rng, 4); states, sc = build(ch)
        sub = [rng.choice(len(s), size=min(14, len(s)), replace=False) for s in states]
        st2 = [s[i] for s, i in zip(states, sub)]; sc2 = [c[i] for c, i in zip(sc, sub)]
        path, cost, mats = viterbi(ch, st2, sc2, keep=True)
        best = min(sc2[0][i0] + mats[0][i0, i1] + sc2[1][i1] + mats[1][i1, i2] + sc2[2][i2] + mats[2][i2, i3] + sc2[3][i3]
                   for i0 in range(len(st2[0])) for i1 in range(len(st2[1])) for i2 in range(len(st2[2])) for i3 in range(len(st2[3])))
        nt += 1; bad += int(abs(best - cost) > 1e-6)
    check(bad == 0, f"Viterbi == fuerza bruta en {nt} instancias (14 estados × 4 acordes = 38 416 caminos c/u; discrepancias {bad})")
    print("— Progresiones aleatorias (sin soprano) —")
    P = test_progressions(rng, 60); nviol = 0; infe = 0; worse = 0; gv = 0; mv_o = 0; mv_g = 0; lbs = 0; bsz = []; tms = []
    for ch in P:
        t0 = time.time(); V, c_o, ns = solve(ch); tms.append(time.time() - t0); bsz.append(max(ns))
        Vg, c_g, _ = solve(ch, method="greedy")
        nviol += hard_total(verify(ch, V)); infe += int(c_o >= HARD); worse += int(c_o > c_g + 1e-6)
        gv += hard_total(verify(ch, Vg)); mv_o += motion(V); mv_g += motion(Vg); lbs += lower_bound(V)
    check(infe == 0 and nviol == 0, f"{len(P)} progresiones: violaciones duras (verificador independiente) = {nviol}, sin solución = {infe}")
    check(worse == 0, f"coste Viterbi ≤ coste voraz en las {len(P)} (peor en {worse}); movimiento total Viterbi {mv_o} st vs voraz {mv_g} st; violaciones del voraz: {gv}")
    check(mv_o >= lbs, f"movimiento {mv_o} st ≥ cota inferior circular {lbs} st (ratio {mv_o/lbs:.2f}); estados máx. por acorde ≈ {int(np.mean(bsz))}, {np.mean(tms)*1000:.0f} ms/prog")
    print("— Soprano fijada —")
    bad = 0; inf2 = 0; nfix = 0; worse = 0
    for ch in P[:40]:
        V0, _, _ = solve(ch, noise=2.0, rng=rng); sop = [v[0] for v in V0]
        V, c_o, _ = solve(ch, sop); Vg, c_g, _ = solve(ch, sop, method="greedy")
        nfix += 1; bad += int([v[0] for v in V] != sop); inf2 += int(c_o >= HARD)
        bad += hard_total(verify(ch, V)); worse += int(c_o > c_g + 1e-6)
    check(bad == 0 and inf2 == 0, f"{nfix} progresiones con soprano fijada (viable por construcción): soprano idéntica + violaciones = {bad}, sin solución = {inf2}")
    check(worse == 0, f"con soprano fijada coste Viterbi ≤ voraz en las {nfix}")
    print("— Prior aprendido —")
    trn = synth_chorales(np.random.default_rng(1), 150); tst = synth_chorales(np.random.default_rng(2), 60)
    pr = make_prior(count_motions([V for _, V in trn]), len(trn))
    ce = cross_entropy(pr, [V for _, V in tst]); uni = math.log2(25)
    check(ce < uni - 0.5, f"entropía cruzada sobre corales retenidos {ce:.2f} bits/movimiento vs uniforme {uni:.2f}")
    bad = 0; worse = 0
    for ch in P[:30]:
        V, c_o, _ = solve(ch, prior=pr); Vg, c_g, _ = solve(ch, prior=pr, method="greedy")
        bad += hard_total(verify(ch, V)); worse += int(c_o > c_g + 1e-6)
    check(bad == 0 and worse == 0, f"con prior: violaciones {bad}, coste ≤ voraz (peor en {worse}) en 30 progresiones")
    with tempfile.TemporaryDirectory() as d:
        for i, (ch, V) in enumerate(trn[:20]):
            tr = [[], [], [], []]; t = 0.0
            for v in V:
                for k in range(4): tr[k].append(Note(t, 3.9, v[k], 80))
                t += 4.0
            write_notes(os.path.join(d, f"c{i:02d}.mid"), tr)
        class A_: pass
        A_.dir = d; A_.output = os.path.join(d, "p.json"); A_.synth = 0; A_.seed = 0
        import io, contextlib
        with contextlib.redirect_stdout(io.StringIO()): cmd_train(A_)
        p2 = json.load(open(A_.output)); c_ref = count_motions([V for _, V in trn[:20]])
        same = all(p2["voices"][v].get(str(k - 12), 0) == int(c_ref[v][k]) for v in VN for k in range(25))
        check(same, "train desde un directorio de 20 MIDIs de 4 pistas reproduce exactamente los recuentos")
        out = os.path.join(d, "o.mid"); ch = P[0]
        class B_: pass
        B_.chords = " ".join(c.name for c in ch); B_.soprano = None; B_.prior = None; B_.beats = 4.0; B_.bpm = 80; B_.output = out
        with contextlib.redirect_stdout(io.StringIO()): rc = cmd_voice(B_)
        V, _, _ = solve(ch); got = read_chorale(out)
        check(rc == 0 and got == [tuple(v) for v in V], "voice escribe un MIDI que se relee con las mismas alturas SATB")
    print("— Comparativa —")
    rows, n, hv = run_compare(40, 99); print_compare(rows, n, hv)
    o, g = rows["orbifold"], rows["voraz"]
    check(o["hard"] == 0, f"orbifold: 0 violaciones duras en la comparativa (voraz: {g['hard']})")
    check(o["cost"] <= g["cost"] + 1e-6, f"coste total orbifold {o['cost']:.1f} ≤ voraz {g['cost']:.1f}")
    print("  SELFTEST OK" if ok else "  SELFTEST FALLÓ")
    return 0 if ok else 1

def build_parser():
    ap = argparse.ArgumentParser(prog="voice_orbifold.py", description="Voice leading como geometría con Viterbi exacto.")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("voice", help="Voicing SATB óptimo de una progresión"); p.add_argument("--chords", required=True)
    p.add_argument("--soprano"); p.add_argument("--prior"); p.add_argument("--beats", type=float, default=4.0)
    p.add_argument("--bpm", type=float, default=80.0); p.add_argument("-o", "--output"); p.set_defaults(f=cmd_voice)
    p = sp.add_parser("train", help="Aprende el prior de movimientos por voz"); p.add_argument("dir")
    p.add_argument("-o", "--output", default="prior.json"); p.add_argument("--synth", type=int, default=200)
    p.add_argument("--seed", type=int, default=1); p.set_defaults(f=cmd_train)
    p = sp.add_parser("compare", help="voice_leader vs voice_orbifold vs voraz"); p.add_argument("--n", type=int, default=40)
    p.add_argument("--seed", type=int, default=5); p.set_defaults(f=cmd_compare)
    p = sp.add_parser("neo", help="Movimientos P/L/R mínimos"); p.add_argument("a"); p.add_argument("b"); p.set_defaults(f=cmd_neo)
    p = sp.add_parser("selftest", help="Comprobaciones con verdad conocida"); p.set_defaults(f=cmd_selftest)
    return ap

def main(argv=None):
    a = build_parser().parse_args(argv); sys.exit(a.f(a))

if __name__ == "__main__":
    main()
