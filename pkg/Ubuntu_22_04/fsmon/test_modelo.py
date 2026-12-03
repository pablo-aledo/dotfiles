"""Pruebas unitarias del modelo (sin kernel ni procesos)."""
import os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import heapmon
from heapmon import HeapModel, Recording, Player, to_runs, enc_runs, dec_runs

P = 4096
def model(**kw):
    m = HeapModel(P, 3.0, 30.0, min_sector=P, **kw)
    m.now = 1000.0
    m.clock = lambda: m.now
    return m
def tick(m, items, dt=0.1):
    m.now += dt
    m.record_many(items, m.now)
    m.end_tick(m.now)
def pages(kind, addr, first, n):
    return [(kind, addr // P * P + (first + i) * P, P) for i in range(n)]

# --- tramos
r = to_runs({5, 6, 7, 10, 20, 21})
assert list(r[0]) == [5, 10, 20] and list(r[1]) == [3, 1, 2]
assert [list(a) for a in dec_runs(enc_runs(r))] == [list(a) for a in r]
assert enc_runs(None) == 0 and dec_runs(0) is None

# --- frecuencia: un sector escrito siempre frente a otro escrito 1 de cada 10 veces
m = model()
A = 0x7f0000000010
m.alloc(A, 64 * P, 'sitio_a')
for i in range(50):
    tick(m, pages('w', A, 0, 1) + (pages('w', A, 5, 1) if i % 10 == 0 else []))
snap = m.snapshot()
w = snap['files']['sitio_a/#1']['w']
f = {w[i]: w[i + 2] for i in range(0, len(w), 3)}
assert f[0] == 100 and 5 <= f[5] <= 15, f
print('frecuencia: sector 0 ->', f[0], '% · sector 5 ->', f[5], '%')

# --- página compartida: se marca aparte, y liberar un vecino no borra al otro
m = model()
a, b, c = 0x1000100, 0x1000100 + 1040, 0x1000100 + 5000
for addr in (a, b, c):
    m.alloc(addr, 1024, 'vecinos')
tick(m, [('w', a, 1024)])
files = m.snapshot()['files']
assert 'ws' in files['vecinos/#1'] and 'ws' in files['vecinos/#2'] and 'w' not in files['vecinos/#1']
assert 'vecinos/#3' not in files
assert m.objs[a].touched == 1 and m.objs[b].touched == 1 and m.objs[c].touched == 0
m.free(a)
assert m.objs[b].touched == 1 and (b // P) in m.ever and (b // P) in m.w, 'liberar a no debe borrar el sector de b'
files = m.snapshot()['files']
assert 'w' in files['vecinos/#2'] and 'ws' not in files['vecinos/#2']
m.free(b)
assert not m.ever and not m.w and not m.wc
print('página compartida: ok')

# --- realloc: misma identidad, sitio y contadores; fallo; liberación
m = model()
m.alloc(A, 16 * P, 'crece')
tick(m, pages('w', A, 0, 16))
o = m.objs[A]
m.realloc_begin(A)
assert A not in m.objs and m.byid[1] is o and m.build_tree(100)['c'][0]['c'][0]['k'] == '#1'
m.realloc_end(A, 32 * P, A)                       # crece sin moverse
assert m.objs[A] is o and o.size == 32 * P and o.touched == 16 and o.wt == 16
B = 0x7f0000900010
m.realloc_begin(A); m.realloc_end(B, 48 * P, A)   # se muda
assert m.objs[B] is o and o.key == 'crece/#1' and o.site == 'crece' and o.touched == 0 and A not in m.objs
assert not m.w and o.moves[-1][1] == B
m.realloc_begin(B); m.realloc_undo(B)             # falla: sigue vivo
assert m.objs[B] is o and m.stats['frees'] == 0 and m.stats['reallocs'] == 2
m.realloc_begin(B); m.free(B)                     # realloc(p, 0)
assert not m.objs and not m.limbo and not m.byid and m.stats['frees'] == 1
m.alloc(A, 32 * P, 'encoge'); tick(m, pages('w', A, 0, 32))
m.realloc_begin(A); m.realloc_end(A, 8 * P, A)    # encoge sin moverse
assert m.objs[A].touched == 9 and max(m.w) == A // P + 8
print('realloc: ok')

# --- lo no observado y la vista fría
m = model()
m.alloc(A, 100 * P, 'grande'); m.alloc(A + 200 * P, 100 * P, 'lejos')
runs = m.page_runs(P, 150)
assert sum(n for _, n in runs) == 150 and m.lim == (A + 200 * P) // P * P + 49 * P, hex(m.lim)
assert m.page_runs(P, 1000) and m.lim == 0
m.mark_touched([(A // P * P, 10 * P), (A // P * P + 50 * P, 5 * P)])
cold = m.cold()['objs']
assert cold['grande/#1'] == [0, 10, 50, 5] and cold['lejos/#2'] == 0, cold
s = {r['n']: r for r in m.sites()['sites']}
assert s['grande']['o'] == 1 and abs(s['grande']['t'] - 100 * P * 15 / 101) < P and s['lejos']['t'] == 0
print('no observado y frío: ok')

# --- historial por objeto, con reducción a filas
m = model()
A0 = A - 16                      # alineado a página: 1000 sectores justos
m.alloc(A0, 1000 * P, 'h')
for i in range(20):
    tick(m, pages('w', A0, i * 50, 50))
h = m.history(1, -1, 0, 100)
assert h['rows'] == 100 and len(h['cols']) == 20
assert h['cols'][0][2] == [0, 5] and h['cols'][3][2] == [15, 5], h['cols'][:4]
h2 = m.history(1, m.ht[9], 0, 100)     # la UI pide desde 'last', sin redondear
assert len(h2['cols']) == 10 and h2['last'] == h['last']
for i in range(5):
    tick(m, pages('r', A0, 0, 100))
h3 = m.history(1, h['last'], 0, 100)
assert [c[1] for c in h3['cols']] == [[0, 10], 1, 1, 1, 1], h3['cols']
assert m.hr[-1] is m.hr[-2], 'muestras idénticas deben compartir los arrays'
print('historial: ok')

# --- grabación y reproducción: el estado reproducido coincide con el original
def state(mm):
    snap = mm.snapshot(); snap.pop('clock', None)
    for k in ('reads', 'writes', 'rbytes', 'wbytes'):   # en reproducción son una estimación
        snap['stats'].pop(k)
    h = mm.history(1, -1, 0, 64)
    return snap, mm.sites(), mm.cold(), mm.build_tree(100), h
tmp = tempfile.mkdtemp()
path = os.path.join(tmp, 'ses.jsonl.gz')
m = model()
m.caps['reads'] = 0
m.start_recording(path, 'heapmon', ['./patron', 'x'])
t0 = m.now
m.alloc(A, 256 * P, 'uno'); m.alloc(B, 64 * P, 'dos')
for i in range(100):
    if i == 30: m.alloc(0x5000100, 2000, 'peq'); m.alloc(0x5000100 + 2100, 2000, 'peq')
    if i == 50: m.realloc_begin(B); m.realloc_end(B + 0x100000, 128 * P, B)
    if i == 60: m.realloc_begin(A); m.realloc_undo(A)
    if i == 70: m.free(0x5000100)
    if i == 40: m.page_runs(P, 300)
    items = pages('w', A, 0, 64) + pages('w', A, 100 + i, 4)
    if i >= 30: items += [('w', 0x5000100, 100)]
    if i % 2: items += pages('r', B if i < 50 else B + 0x100000, 0, 8)
    m.mark_touched([(A // P * P, (64 + i) * P)])
    tick(m, items)
want = state(m)
m.stop_recording()

rec = Recording(path)
assert rec.header['tool'] == 'heapmon' and rec.header['reads'] == 0
assert abs(rec.dur - 10.0) < 0.01, rec.dur
kinds = ''.join(sorted({e[0] for e in rec.events}))
assert kinds == 'AFLMPTUr', kinds
eq = sum(1 for e in rec.events if e[0] == 'T' and e[2] is not None) , len(rec.ht)
rm = HeapModel(P, 3.0, 30.0, min_sector=P, replay=True)
class FakeTree: force = False
pl = Player([(rm, rec)], [FakeTree()])
def norm(st, base):   # tiempos relativos al inicio
    snap, sites, cold, tree, h = st
    snap = dict(snap, now=round(snap['now'] - base, 2))
    h = dict(h, now=round(h['now'] - base, 2), t0=round(h['t0'] - base, 2), h0=round(h['h0'] - base, 2),
             last=round(h['last'] - base, 2), cols=[[round(c[0] - base, 2)] + c[1:] for c in h['cols']])
    return snap, sites, cold, tree, h
pl.seek(rec.dur)
got = norm(state(rm), 0); exp = norm(want, t0)
for name, g, e in zip(('actividad', 'sitios', 'frío', 'árbol', 'historial'), got, exp):
    assert g == e, name
print('reproducción completa == original: ok (%d eventos, %d bytes)' % (len(rec.events), os.path.getsize(path)))

# --- retroceso: con fotos de estado y sin ellas se llega al mismo sitio
pl.step = 2.0
ref = HeapModel(P, 3.0, 30.0, min_sector=P, replay=True)
pr = Player([(ref, rec)], [FakeTree()]); pr.step = 1e9      # sin fotos: siempre desde el principio
for target in (3.3, 7.77, 1.0, 9.99, 5.0, 0.0, 6.2, 6.1):
    pl.seek(target); pr.seek(target)
    assert state(rm) == state(ref), target
assert len(pl.kf[0]) >= 3 and not pr.kf[0]
print('retroceso con fotos de estado: ok (%d fotos)' % len(pl.kf[0]))

# --- grabación cortada a medias: se aprovecha lo que haya
raw = open(path, 'rb').read()
cut = os.path.join(tmp, 'cortada.jsonl.gz'); open(cut, 'wb').write(raw[:len(raw) * 2 // 3])
rc = Recording(cut)
assert 0 < len(rc.events) < len(rec.events)
print('grabación truncada: %d de %d eventos recuperados' % (len(rc.events), len(rec.events)))

# --- cambio de sector: se reinicia todo lo que depende de la unidad
m = model(); m.alloc(A, 64 * P, 's'); tick(m, pages('w', A, 0, 64)); m.mark_touched([(A // P * P, 64 * P)])
m.set_sector_size(4 * P)
assert m.S == 4 * P and not m.w and not m.ever and m.objs[A].touched == 0 and not m.ht
tick(m, pages('w', A, 0, 64))
assert m.objs[A].touched == 16 and len(m.wc) == 16
print('TODO OK')
