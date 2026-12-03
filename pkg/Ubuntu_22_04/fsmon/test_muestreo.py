"""PageSampler.cycle contra un pagemap y un bitmap page_idle de mentira."""
import os, struct, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import heapmon
P = 4096; PRESENT, SWAP, SOFT = 1 << 63, 1 << 62, 1 << 55
tmp = tempfile.mkdtemp()
pm = os.open(os.path.join(tmp, 'pagemap'), os.O_RDWR | os.O_CREAT)
idle = os.open(os.path.join(tmp, 'idle'), os.O_RDWR | os.O_CREAT)
class Proc:
    pid = 0
    def poll(self): return None
def sampler(model, with_idle, max_pages=1000):
    s = heapmon.PageSampler.__new__(heapmon.PageSampler)
    s.proc, s.model, s.interval, s.max_pages, s.P = Proc(), model, 0.1, max_pages, P
    s.pm, s.cr, s.idle = pm, os.path.join(tmp, 'clear_refs'), idle if with_idle else None
    return s
def setpages(first, entries):
    os.pwrite(pm, struct.pack('=%dQ' % len(entries), *entries), first * 8)
def pfn(i): return 64 * (i + 10) + 5          # cada página en su propia palabra del bitmap
def set_idle(i, on): os.pwrite(idle, struct.pack('=Q', (1 << 5) if on else 0), (pfn(i) >> 6) << 3)

A = 0x10000010; p0 = A // P
m = heapmon.HeapModel(P, 3, 30, min_sector=P)
m.alloc(A, 64 * P, 'a')                        # 65 páginas: 0..64
ent = [PRESENT | SOFT | pfn(i) for i in range(16)] + [PRESENT | pfn(i) for i in range(16, 32)] + [0] * 32 + [SWAP]
setpages(p0, ent)
for i in range(16, 24): set_idle(i, False)     # leídas desde el último ciclo
for i in range(24, 32): set_idle(i, True)      # siguen ociosas
s = sampler(m, with_idle=True)
s.cycle(True)                                  # ciclo de cebado: no cuenta accesos, pero sí lo presente
assert not m.w and not m.r and m.objs[A].touched == 33, m.objs[A].touched
for i in range(16, 24): set_idle(i, False)
s.cycle(False)
f = m.snapshot()['files']['a/#1']
assert f['w'][0::3] == list(range(16)) and f['r'][0::3] == list(range(16, 24)), f
assert open(s.cr).read() == '4'
cold = m.cold()['objs']['a/#1']
assert cold == [0, 32, 64, 1], cold            # tocado: 32 presentes + 1 en swap
assert len(m.ht) == 1 and m.objs[A].wt == 16 and m.objs[A].rt == 8
# sin page_idle solo se ven escrituras
m2 = heapmon.HeapModel(P, 3, 30, min_sector=P); m2.alloc(A, 64 * P, 'a')
s2 = sampler(m2, with_idle=False); s2.cycle(True); s2.cycle(False)
f = m2.snapshot()['files']['a/#1']; assert 'r' not in f and len(f['w']) == 48
# cupo de páginas: lo que no cabe queda marcado como no observado
m3 = heapmon.HeapModel(P, 3, 30, min_sector=P); m3.alloc(A, 64 * P, 'a')
s3 = sampler(m3, with_idle=False, max_pages=20); s3.cycle(True); s3.cycle(False)
assert m3.lim == (p0 + 20) * P and m3.objs[A].touched == 20
assert m3.snapshot()['lim'] == m3.lim and m3.history(1, -1, 0, 65)['unobs']
print('muestreador: OK')
