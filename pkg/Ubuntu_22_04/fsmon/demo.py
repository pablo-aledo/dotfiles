"""Genera sesiones grabadas sintéticas (los modos de patron.c, simulados) para ver toda la UI
sin depender del kernel ni lanzar ningún programa:

    python3 pruebas/demo.py a b
    ./heapmon.py --replay /tmp/demo-a.jsonl.gz                          # una sesión
    ./heapmon.py --replay /tmp/demo-a.jsonl.gz /tmp/demo-b.jsonl.gz     # comparación

La variante b es la a "arreglada": el búfer de cuarto pasa de 8 MB a 2 MB usados por completo
y desaparece el objeto que nunca se toca.
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import heapmon
P, MB = 4096, 1 << 20

def session(path, variant):
    m = heapmon.HeapModel(P, 3.0, 30.0, min_sector=P)
    m.now = 5000.0; m.clock = lambda: m.now
    m.caps['unobs'] = 1
    m.start_recording(path, 'heapmon', ['./patron', 'demo-' + variant])
    base = 0x7f1000000000
    def at(i): return base + i * 64 * MB + 16
    def site(n): return f'reserva_{n} < modo_{n} < main'
    cu = at(0); pa = at(1); ba = at(2); le = at(3); t1 = at(4); nt = at(5); cr = at(6); ra = at(7); far = at(40)
    cu_size = 8 * MB if variant == 'a' else 2 * MB
    m.alloc(cu, cu_size, site('cuarto')); m.alloc(pa, 4 * MB, site('pares')); m.alloc(ba, 8 * MB, site('barrido'))
    m.alloc(le, 4 * MB, site('lectura')); m.alloc(t1, 4 * MB, 'reserva_tocado_una_vez < modo_quieto < main')
    if variant == 'a':
        m.alloc(nt, 4 * MB, 'reserva_nunca_tocado < modo_quieto < main')
    m.alloc(ra, 2 * MB, site('raro')); m.alloc(far, 6 * MB, site('lejos'))
    vec = [0x55d000001010 + i * 1040 for i in range(12)]
    for v in vec: m.alloc(v, 1024, site('vecinos'))
    lib = []
    crece_n, crece_addr = 1 * MB, cr
    m.alloc(crece_addr, crece_n, 'modo_crece < main < libc.so.6+0x2a1ca')
    pg = lambda a: a // P * P
    present = {}
    def run(kind, addr, off, length):       # un tramo de páginas
        return [(kind, pg(addr) + off + i * P, P) for i in range(max(1, length // P))]
    for i in range(600):
        t = i / 10
        m.now = 5000.0 + t
        if i % 30 == 0:                      # libera: 8 bloques, uno menos cada 3 s
            if lib: m.free(lib.pop())
            else:
                lib = [at(10 + k) for k in range(8)]
                for a in lib: m.alloc(a, MB, site('libera'))
        if i and i % 20 == 0:                # crece 1 MB cada 2 s; a los 4 s se muda
            m.realloc_begin(crece_addr)
            if crece_n >= 8 * MB: m.free(crece_addr); crece_n, crece_addr = MB, cr; m.alloc(cr, MB, 'modo_crece < main < libc.so.6+0x2a1ca')
            else:
                new = at(8) if i == 40 else crece_addr
                if new != crece_addr: present.pop(crece_addr, None)
                crece_n += MB; m.realloc_end(new, crece_n, crece_addr); crece_addr = new
        if i == 300:                         # realloc fallido: no debe notarse
            m.realloc_begin(cu); m.realloc_undo(cu)
        items = []
        frac = cu_size // 4 if variant == 'a' else cu_size
        items += run('w', cu, 0, frac)
        items += [('w', pg(pa) + k * 2 * P, P) for k in range(4 * MB // (2 * P))]
        w = 8 * MB // 32; items += run('w', ba, ((i // 5) % 32) * w, w)
        if i == 0: items += run('w', le, 0, 4 * MB)
        else: items += run('r', le, 0, 2 * MB)
        if i == 20: items += run('w', t1, 0, 4 * MB)
        if i % 10 == 0: items += run('w', ra, 0, 2 * MB)
        items += [('w', vec[0], 1024)]
        for a in lib: items += run('w', a, 0, MB)
        items += run('w', crece_addr, crece_n - MB, MB)
        items += run('w', far, 0, 6 * MB)     # el programa lo usa, pero queda fuera del cupo
        m.page_runs(P, 11000)
        lim = m.lim or 1 << 62
        items = [it for it in items if it[1] < lim]
        for k, a, n in items: present[a // P] = 1
        m.mark_touched(sorted((p * P, P) for p in present if p * P < lim))
        m.record_many(items, m.now); m.end_tick(m.now)
    m.stop_recording()
    return os.path.getsize(path)

if __name__ == '__main__':
    for v in sys.argv[1:] or ['a', 'b']:
        path = os.path.join(tempfile.gettempdir(), f'demo-{v}.jsonl.gz')
        print(path, session(path, v), 'bytes')
