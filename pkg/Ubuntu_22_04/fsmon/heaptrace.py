#!/usr/bin/env python3
"""
heaptrace — versión exacta de heapmon.py: cada load/store del programa llega a
la visualización, con granularidad de sector tan fina como quieras (def. 64 B).

Cómo funciona:
  * Valgrind --tool=lackey --trace-mem=yes emite cada acceso a memoria
    (L = lectura, S = escritura, M = modificar) por un descriptor de log.
  * El mismo shim LD_PRELOAD de heapmon.py informa de los objetos del heap
    (dirección, tamaño, sitio de reserva). Aquí se envía de forma síncrona para
    que el objeto se conozca antes de que el programa lo toque.
  * Los accesos se agrupan por trozos (se deduplican) y se asocian a objetos
    al generar cada instantánea, así que el orden relativo entre ambos flujos
    no importa.

Requisitos: valgrind instalado y heapmon.py en el mismo directorio.
Coste: el programa va entre 20 y 100 veces más lento y Python puede ser el
cuello de botella con trazas enormes (la tubería aplica contrapresión): usa
cargas de trabajo pequeñas.

Uso:
    ./heaptrace.py [opciones] -- ./mi_programa args...
    # abrir http://127.0.0.1:8767
    ./heaptrace.py --record traza.jsonl.gz -- ./mi_programa args...
    ./heapmon.py --replay traza.jsonl.gz      # las grabaciones se reproducen con heapmon.py
"""
import argparse
import os
import re
import shutil
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fsmon  # noqa: E402
import heapmon  # noqa: E402


class LackeyReader(threading.Thread):
    # Lackey escribe " L addr,size", " S addr,size", " M addr,size"; las
    # instrucciones ("I  addr,size") y los mensajes "==pid==" no coinciden.
    RX = re.compile(rb' ([LSM]) ([0-9a-fA-F]+),(\d+)\n')

    def __init__(self, fd, model):
        super().__init__(daemon=True)
        self.fd, self.model = fd, model

    def run(self):
        tail = b''
        while True:
            try:
                chunk = os.read(self.fd, 1 << 20)
            except OSError:
                break
            if not chunk:
                break
            data = tail + chunk
            cut = data.rfind(b'\n') + 1
            if cut == 0:
                tail = data
                continue
            tail, data = data[cut:], data[:cut]
            items = [('r' if k == b'L' else 'w', int(a, 16), int(s))
                     for k, a, s in set(self.RX.findall(data))]
            self.model.record_many(items, time.time())


def main():
    ap = argparse.ArgumentParser(description='Visor exacto de accesos al heap (Valgrind Lackey + shim malloc)')
    heapmon.add_common_args(ap, '64', 30.0, 8767)
    args = ap.parse_args()
    cmd = heapmon.split_cmd(ap, args)
    if not shutil.which('valgrind'):
        sys.exit('error: valgrind no está instalado (apt install valgrind)')

    model = heapmon.HeapModel(max(fsmon.parse_size(args.sector_size), 8), args.decay,
                              args.retention, min_sector=8, tick=0.1, history=args.history)
    model.title = 'heaptrace'
    model.auto_tick = True      # no hay ciclos de muestreo: los accesos se agrupan en muestras de 0,1 s
    tree = heapmon.TreeBuilder(model, args.max_objects)
    tree.start()
    so = heapmon.build_shim()

    log_r, log_w = os.pipe()
    wrapper = ['valgrind', '--tool=lackey', '--trace-mem=yes', '--basic-counts=no',
               '-q', f'--log-fd={log_w}']
    proc, rfd = heapmon.launch_target(cmd, so, args, wrapper=wrapper, sync=True, extra_fds=[log_w],
                                         target=os.path.basename(cmd[0]))
    os.close(log_w)
    if args.record:
        model.start_recording(args.record, 'heaptrace', cmd)
    heapmon.ShimReader(rfd, model, proc.pid).start()
    LackeyReader(log_r, model).start()
    heapmon.start_ui(model, tree, args.host, args.port, 'valgrind lackey: ' + ' '.join(cmd))
    heapmon.wait_forever(proc, model)


if __name__ == '__main__':
    main()
