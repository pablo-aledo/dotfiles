"""heaptrace sin valgrind: se alimenta LackeyReader con una traza con el formato de Lackey."""
import os, sys, time, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fsmon, heapmon, heaptrace
m = heapmon.HeapModel(64, 3.0, 30.0, min_sector=8, tick=0.1); m.auto_tick = True; m.title = 'heaptrace'
REC = os.path.join(__import__('tempfile').mkdtemp(), 'lackey.jsonl')
m.start_recording(REC, 'heaptrace', ['./x'])
A = 0x4a3f040
m.alloc(A, 4096, 'buf < main'); m.alloc(A + 8192, 256, 'peq < main')
r, w = os.pipe(); rd = heaptrace.LackeyReader(r, m); rd.start()
for step in range(12):                    # 12 ráfagas separadas 60 ms: deben salir ~7 muestras de 0,1 s
    lines = ['I  0401000,3\n'] + [' S %x,8\n' % (A + 64 * (step * 4 + k)) for k in range(4)] + [' L %x,4\n' % (A + 8192)]
    lines += [' M 1ffeffe000,8\n', '==123== ruido\n']        # pila y mensajes: fuera del heap seguido
    os.write(w, ''.join(lines).encode()); time.sleep(0.06)
os.close(w); rd.join(); time.sleep(0.15)
snap = m.snapshot()
f = snap['files']
assert sorted(f) == ['buf < main/#1', 'peq < main/#2'], sorted(f)
assert sorted(f['buf < main/#1']['w'][0::3]) == list(range(48)) and f['peq < main/#2']['r'][0::3] == [0]
assert 5 <= len(m.ht) <= 12, len(m.ht)
assert m.objs[A].touched == 48 and m.objs[A].wt == 48 and m.objs[A + 8192].rt == len(m.ht)
assert not (set(m.wc) - set(range(A // 64, A // 64 + 64))), 'la pila no debe contar'
h = m.history(1, -1, 0, 64); assert sum(len(c[2]) // 2 for c in h['cols'] if isinstance(c[2], list)) >= 5
m.stop_recording()
rec = heapmon.Recording(REC); assert rec.header['tool'] == 'heaptrace' and rec.header['S'] == 64
print('heaptrace simulado: OK ·', len(m.ht), 'muestras ·', len(rec.events), 'eventos grabados (JSON sin comprimir)')
