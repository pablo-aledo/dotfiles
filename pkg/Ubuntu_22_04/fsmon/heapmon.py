#!/usr/bin/env python3
"""
heapmon — visualiza en tiempo real qué objetos del heap (y qué "sectores" de
cada uno) toca un programa, con la misma UI treemap de fsmon.py.

Versión 1 (ligera): sin instrumentar el código ejecutado.
  * Un shim LD_PRELOAD (C embebido, se compila solo con cc) intercepta
    malloc/calloc/realloc/free/memalign/... y envía cada objeto vivo
    (dirección, tamaño, pila de llamadas) por una tubería.
  * Un hilo muestrea las páginas de esos objetos cada --interval segundos:
      - escrituras: bit soft-dirty de /proc/PID/pagemap (+ clear_refs)
      - lecturas:   /sys/kernel/mm/page_idle/bitmap (requiere root y
                    CONFIG_IDLE_PAGE_TRACKING); sin él solo se ven escrituras.
  * El "sector" es la página (o un múltiplo): la granularidad no puede bajar de ahí.

Uso:
    ./heapmon.py [opciones] -- ./mi_programa args...
    # abrir http://127.0.0.1:8766

Limitaciones: solo ve memoria reservada con malloc (no mmap directo ni pymalloc;
en Python usa PYTHONMALLOC=malloc), requiere glibc, un solo proceso. Se pierde
el orden y el número de accesos dentro de un intervalo; si varios objetos
comparten página, todos se iluminan. Para accesos exactos, usa heaptrace.py.
"""
import argparse
import bisect
import hashlib
import heapq
import json
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fsmon  # noqa: E402  (UI y servidor HTTP compartidos)

# --------------------------------------------------------------------------
# Shim C (LD_PRELOAD)
# --------------------------------------------------------------------------
SHIM_C = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <execinfo.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern void *__libc_malloc(size_t);
extern void  __libc_free(void *);
extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);
extern void *__libc_memalign(size_t, size_t);

static int g_fd = -1, g_depth = 3, g_sync = 0;
static size_t g_min = 0;
static void *g_self_base;
static int g_pid;
static __thread int t_busy;
static volatile int g_lock;
static char g_buf[1 << 16];
static size_t g_len;

/* Conjunto de punteros seguidos (direccionamiento abierto, sin malloc). */
#define SET_BITS 21
#define SET_SIZE (1u << SET_BITS)
#define TOMB ((uintptr_t)1)
static uintptr_t *g_set;
static size_t g_used;

static void lock_(void)   { while (__sync_lock_test_and_set(&g_lock, 1)) sched_yield(); }
static void unlock_(void) { __sync_lock_release(&g_lock); }

static size_t hsh(uintptr_t p) { return (size_t)(((uint64_t)(p >> 4) * 0x9E3779B97F4A7C15ULL) >> (64 - SET_BITS)); }

static int set_add(uintptr_t p) {
    if (!g_set) return 0;
    size_t i = hsh(p), tomb = (size_t)-1;
    for (;;) {
        uintptr_t v = g_set[i];
        if (v == 0) break;
        if (v == p) return 1;
        if (v == TOMB && tomb == (size_t)-1) tomb = i;
        i = (i + 1) & (SET_SIZE - 1);
    }
    if (tomb != (size_t)-1) { g_set[tomb] = p; return 1; }
    if (g_used > SET_SIZE / 4 * 3) return 0;   /* tabla casi llena: no seguir más objetos */
    g_set[i] = p; g_used++;
    return 1;
}
static int set_del(uintptr_t p) {
    if (!g_set) return 0;
    size_t i = hsh(p);
    for (;;) {
        uintptr_t v = g_set[i];
        if (v == 0) return 0;
        if (v == p) { g_set[i] = TOMB; return 1; }
        i = (i + 1) & (SET_SIZE - 1);
    }
}

static void flush_locked(void) {
    size_t off = 0;
    while (off < g_len) {
        ssize_t n = write(g_fd, g_buf + off, g_len - off);
        if (n < 0) { if (errno == EINTR) continue; break; }
        off += (size_t)n;
    }
    g_len = 0;
}

/* Registro: tipo(1) pid(4) dir(8) tam(8) lon(2) sitio(lon), little-endian. */
static void put(char t, uintptr_t a, size_t s, const char *site, size_t sl) {
    lock_();
    if (g_len + 23 + sl > sizeof g_buf) flush_locked();
    char *q = g_buf + g_len;
    uint64_t a64 = a, s64 = s; uint16_t l16 = (uint16_t)sl; uint32_t p32 = (uint32_t)g_pid;
    q[0] = t; memcpy(q + 1, &p32, 4); memcpy(q + 5, &a64, 8); memcpy(q + 13, &s64, 8); memcpy(q + 21, &l16, 2);
    memcpy(q + 23, site, sl);
    g_len += 23 + sl;
    if (g_sync) flush_locked();
    unlock_();
}

static size_t make_site(char *out, size_t cap) {
    if (g_depth <= 0) return 0;
    void *bt[24];
    int n = backtrace(bt, g_depth + 8 > 24 ? 24 : g_depth + 8);
    size_t len = 0; int shown = 0;
    for (int i = 0; i < n && shown < g_depth; i++) {
        Dl_info di; char tmp[96]; const char *name;
        if (!dladdr(bt[i], &di)) continue;
        if (di.dli_fbase == g_self_base) continue;           /* frames del propio shim */
        if (di.dli_sname) {
            name = di.dli_sname;
            if (!strncmp(name, "_Znw", 4) || !strncmp(name, "_Zna", 4)) continue;  /* operator new */
        } else if (di.dli_fname) {
            const char *b = strrchr(di.dli_fname, '/'); b = b ? b + 1 : di.dli_fname;
            snprintf(tmp, sizeof tmp, "%s+0x%lx", b, (unsigned long)((char *)bt[i] - (char *)di.dli_fbase));
            name = tmp;
        } else continue;
        size_t l = strlen(name);
        if (len + l + 3 >= cap) break;
        if (len) { memcpy(out + len, " < ", 3); len += 3; }
        memcpy(out + len, name, l); len += l; shown++;
    }
    return len;
}

static void report_alloc(void *p, size_t n) {
    if (!p || g_fd < 0 || t_busy || n < g_min) return;
    t_busy = 1;
    char site[240]; size_t sl = make_site(site, sizeof site);
    lock_(); int ok = set_add((uintptr_t)p); unlock_();
    if (ok) put('A', (uintptr_t)p, n, site, sl);
    t_busy = 0;
}
static void report_free(void *p) {
    if (!p || g_fd < 0 || t_busy) return;
    t_busy = 1;
    lock_(); int tr = set_del((uintptr_t)p); unlock_();
    if (tr) put('F', (uintptr_t)p, 0, "", 0);
    t_busy = 0;
}

void *malloc(size_t n)               { void *p = __libc_malloc(n); report_alloc(p, n); return p; }
void *calloc(size_t a, size_t b)     { void *p = __libc_calloc(a, b); report_alloc(p, a * b); return p; }
void *memalign(size_t al, size_t n)  { void *p = __libc_memalign(al, n); report_alloc(p, n); return p; }
void *aligned_alloc(size_t al, size_t n) { void *p = __libc_memalign(al, n); report_alloc(p, n); return p; }
int posix_memalign(void **out, size_t al, size_t n) {
    if (al % sizeof(void *) || (al & (al - 1))) return EINVAL;
    void *p = __libc_memalign(al, n);
    if (!p) return ENOMEM;
    *out = p; report_alloc(p, n); return 0;
}
void free(void *p)                   { report_free(p); __libc_free(p); }
void *realloc(void *p, size_t n) {
    report_free(p);
    void *q = __libc_realloc(p, n);
    report_alloc(q, n);
    return q;
}
void *reallocarray(void *p, size_t a, size_t b) {
    if (b && a > (size_t)-1 / b) { errno = ENOMEM; return NULL; }
    return realloc(p, a * b);
}

static void *flusher(void *arg) {
    (void)arg; t_busy = 1;
    for (;;) { usleep(20000); lock_(); if (g_len) flush_locked(); unlock_(); }
    return NULL;
}

static void atfork_child(void) { g_pid = getpid(); }

__attribute__((constructor)) static void init(void) {
    const char *s = getenv("HEAPMON_FD");
    if (!s) return;
    if (!strncmp(program_invocation_short_name, "valgrind", 8)) return;   /* no seguir al propio valgrind */
    const char *tg = getenv("HEAPMON_TARGET");
    if (tg && strcmp(tg, program_invocation_short_name)) return;  /* solo el programa objetivo */
    g_pid = getpid();
    pthread_atfork(NULL, NULL, atfork_child);
    t_busy = 1;
    int fd = atoi(s);
    if ((s = getenv("HEAPMON_MIN")))   g_min = (size_t)atoll(s);
    if ((s = getenv("HEAPMON_DEPTH"))) g_depth = atoi(s);
    if ((s = getenv("HEAPMON_SYNC")))  g_sync = atoi(s);
    g_set = mmap(NULL, SET_SIZE * sizeof(uintptr_t), PROT_READ | PROT_WRITE,
                 MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    if (g_set == MAP_FAILED) g_set = NULL;
    void *b[2]; backtrace(b, 2);                       /* precarga libgcc fuera de malloc */
    Dl_info di; if (dladdr((void *)make_site, &di)) g_self_base = di.dli_fbase;
    pthread_t th;
    if (!g_sync && pthread_create(&th, NULL, flusher, NULL) == 0) pthread_detach(th);
    g_fd = fd;
    t_busy = 0;
}
__attribute__((destructor)) static void fini(void) {
    if (g_fd < 0) return;
    lock_(); if (g_len) flush_locked(); unlock_();
}
'''


def build_shim():
    cc = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')
    if not cc:
        sys.exit('error: hace falta un compilador C (cc/gcc/clang) para el shim de malloc')
    h = hashlib.sha1(SHIM_C.encode()).hexdigest()[:12]
    d = os.path.expanduser('~/.cache/heapmon')
    os.makedirs(d, exist_ok=True)
    so = os.path.join(d, f'shim-{h}.so')
    if not os.path.exists(so):
        src = os.path.join(d, f'shim-{h}.c')
        with open(src, 'w') as f:
            f.write(SHIM_C)
        subprocess.check_call([cc, '-O2', '-shared', '-fPIC', '-o', so + '.tmp', src, '-ldl', '-lpthread'])
        os.replace(so + '.tmp', so)
    return so


# --------------------------------------------------------------------------
# Modelo: objetos vivos + actividad por granulo (sector alineado en direcciones)
# --------------------------------------------------------------------------
def objpath(site, addr):
    return f'{site}/0x{addr:x}'


class HeapModel:
    def __init__(self, sector, decay, retention, min_sector):
        self.S = sector
        self.decay = decay
        self.retention = retention
        self.min_sector = min_sector
        self.lock = threading.RLock()
        self.starts = []   # direcciones de objetos vivos, ordenadas
        self.objs = {}     # dir -> (tamaño, sitio)
        self.r = {}        # granulo -> instante del último acceso (lectura)
        self.w = {}        # granulo -> instante del último acceso (escritura)
        self.dirty = True
        self.stats = dict(reads=0, writes=0, rbytes=0, wbytes=0, allocs=0, frees=0)

    # -- objetos
    def alloc(self, addr, size, site):
        with self.lock:
            if addr not in self.objs:
                bisect.insort(self.starts, addr)
            self.objs[addr] = (size, site)
            self.stats['allocs'] += 1
            self.dirty = True

    def free(self, addr):
        with self.lock:
            ent = self.objs.pop(addr, None)
            if ent is None:
                return
            i = bisect.bisect_left(self.starts, addr)
            if i < len(self.starts) and self.starts[i] == addr:
                del self.starts[i]
            S = self.S
            g0, g1 = addr // S, (addr + max(ent[0], 1) - 1) // S
            for tbl in (self.r, self.w):
                if g1 - g0 < len(tbl):
                    for g in range(g0, g1 + 1):
                        tbl.pop(g, None)
                else:
                    for g in [g for g in tbl if g0 <= g <= g1]:
                        del tbl[g]
            self.stats['frees'] += 1
            self.dirty = True

    # -- accesos
    def record_many(self, items, now):
        """items: iterable de (kind 'r'|'w', dirección, longitud)."""
        with self.lock:
            S = self.S
            for kind, addr, length in items:
                if length <= 0:
                    continue
                tbl = self.r if kind == 'r' else self.w
                for g in range(addr // S, (addr + length - 1) // S + 1):
                    tbl[g] = now
                if kind == 'r':
                    self.stats['reads'] += 1
                    self.stats['rbytes'] += length
                else:
                    self.stats['writes'] += 1
                    self.stats['wbytes'] += length

    def set_sector_size(self, n):
        with self.lock:
            self.S = max(int(n), self.min_sector)
            self.r.clear()
            self.w.clear()

    def page_runs(self, P, max_pages):
        runs = []
        with self.lock:
            for a in self.starts:
                size = self.objs[a][0]
                p0, p1 = a // P, (a + max(size, 1) - 1) // P + 1
                if runs and p0 <= runs[-1][1]:
                    runs[-1][1] = max(runs[-1][1], p1)
                else:
                    runs.append([p0, p1])
        out, total = [], 0
        for p0, p1 in runs:
            n = min(p1 - p0, max_pages - total)
            if n <= 0:
                break
            out.append((p0, n))
            total += n
        return out

    def snapshot(self):
        now = time.time()
        cutoff, grace = now - self.retention, now - 1.0
        out = {}
        with self.lock:
            S, starts, objs = self.S, self.starts, self.objs
            for kind, tbl in (('r', self.r), ('w', self.w)):
                for g, t in list(tbl.items()):
                    if t < cutoff:
                        del tbl[g]
                        continue
                    base = g * S
                    end = base + S
                    i = max(bisect.bisect_right(starts, base) - 1, 0)
                    mapped = False
                    while i < len(starts):
                        a = starts[i]
                        if a >= end:
                            break
                        size, site = objs[a]
                        if a + size > base:
                            mapped = True
                            lst = out.setdefault(objpath(site, a), {}).setdefault(kind, [])
                            lst.append(g - a // S)
                            lst.append(round(now - t, 3))
                        i += 1
                    if not mapped and t < grace:
                        del tbl[g]       # acceso fuera del heap seguido (pila, globals...)
            live = sum(v[0] for v in objs.values())
            st = dict(self.stats, live=len(objs), livebytes=live)
        return {'S': S, 'files': out, 'stats': st}

    def build_tree(self, max_objects):
        with self.lock:
            items = [(a, sz, site) for a, (sz, site) in self.objs.items() if sz > 0]
        if len(items) > max_objects:
            items = heapq.nlargest(max_objects, items, key=lambda x: x[1])
        sites = {}
        for a, sz, site in items:
            n = sites.setdefault(site, {'n': site, 's': 0, 'c': []})
            n['s'] += sz
            n['c'].append({'n': '0x%x' % a, 's': sz, 'a': a})
        kids = list(sites.values())
        return {'n': '', 's': sum(k['s'] for k in kids), 'c': kids}


class TreeBuilder(threading.Thread):
    """Mismo contrato que fsmon.Scanner: version, payload, force, bump()."""

    def __init__(self, model, max_objects):
        super().__init__(daemon=True)
        self.model, self.max_objects = model, max_objects
        self.payload, self.version, self.force = b'null', 0, True

    def bump(self):
        self.version += 1

    def run(self):
        last = 0.0
        while True:
            now = time.time()
            if self.force or (self.model.dirty and now - last >= 1.0):
                self.force = False
                self.model.dirty = False
                payload = json.dumps(self.model.build_tree(self.max_objects), separators=(',', ':')).encode()
                if payload != self.payload:
                    self.payload = payload
                    self.version += 1
                last = time.time()
            time.sleep(0.25)


# --------------------------------------------------------------------------
# Eventos del shim
# --------------------------------------------------------------------------
class ShimReader(threading.Thread):
    HDR = struct.Struct('<BIQQH')

    def __init__(self, fd, model, pid):
        super().__init__(daemon=True)
        self.fd, self.model, self.pid = fd, model, pid

    def run(self):
        buf = bytearray()
        hs = self.HDR.size
        while True:
            try:
                chunk = os.read(self.fd, 1 << 16)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            pos, n = 0, len(buf)
            while n - pos >= hs:
                t, pid, a, s, sl = self.HDR.unpack_from(buf, pos)
                if n - pos < hs + sl:
                    break
                site = bytes(buf[pos + hs:pos + hs + sl]).decode('utf-8', 'replace') or 'heap'
                pos += hs + sl
                if pid != self.pid:      # eventos de procesos hijo (otro espacio de direcciones)
                    continue
                if t == 65:      # 'A'
                    self.model.alloc(a, s, site)
                elif t == 70:    # 'F'
                    self.model.free(a)
            del buf[:pos]


# --------------------------------------------------------------------------
# Muestreo de páginas (soft-dirty + page_idle)
# --------------------------------------------------------------------------
PFN_MASK = (1 << 55) - 1


def soft_dirty_supported():
    """Prueba en el propio proceso si el kernel marca el bit soft-dirty."""
    import ctypes
    import mmap
    try:
        m = mmap.mmap(-1, 4096)
        m[0:1] = b'x'
        addr = ctypes.addressof(ctypes.c_char.from_buffer(m))
        with open('/proc/self/clear_refs', 'w') as f:
            f.write('4')
        m[0:1] = b'y'
        fd = os.open('/proc/self/pagemap', os.O_RDONLY)
        try:
            v = struct.unpack('=Q', os.pread(fd, 8, (addr // 4096) * 8))[0]
        finally:
            os.close(fd)
        del addr
        return bool(v >> 55 & 1)
    except (OSError, ValueError, BufferError):
        return False


class PageSampler(threading.Thread):
    def __init__(self, proc, model, interval, max_pages):
        super().__init__(daemon=True)
        self.proc, self.model = proc, model
        self.interval, self.max_pages = interval, max_pages
        self.P = os.sysconf('SC_PAGE_SIZE')
        self.pm = os.open(f'/proc/{proc.pid}/pagemap', os.O_RDONLY)
        self.cr = f'/proc/{proc.pid}/clear_refs'
        self.idle = None
        if not soft_dirty_supported():
            print('aviso: este kernel no ofrece soft-dirty (CONFIG_MEM_SOFT_DIRTY): no se verán escrituras. '
                  'Usa heaptrace.py para accesos exactos.', file=sys.stderr, flush=True)
        try:
            self.idle = os.open('/sys/kernel/mm/page_idle/bitmap', os.O_RDWR)
        except OSError:
            print('aviso: sin page_idle (¿no eres root o falta CONFIG_IDLE_PAGE_TRACKING?): '
                  'solo se verán escrituras', file=sys.stderr, flush=True)

    def run(self):
        try:
            self.cycle(True)
            while self.proc.poll() is None:
                time.sleep(self.interval)
                self.cycle(False)
        except (OSError, ValueError) as e:
            if self.proc.poll() is None:
                print(f'aviso: muestreo detenido: {e}', file=sys.stderr, flush=True)

    def cycle(self, prime):
        P, now, items = self.P, time.time(), []
        for p0, n in self.model.page_runs(P, self.max_pages):
            data = os.pread(self.pm, 8 * n, p0 * 8)
            vals = memoryview(data[:len(data) // 8 * 8]).cast('Q')
            for i, v in enumerate(vals):
                if not v >> 63:           # página no presente
                    continue
                kind = 'w' if (not prime and v >> 55 & 1) else None
                pfn = v & PFN_MASK
                if self.idle is not None and pfn:
                    off, bit = (pfn >> 6) << 3, 1 << (pfn & 63)
                    if not prime and kind is None:
                        if not struct.unpack('=Q', os.pread(self.idle, 8, off))[0] & bit:
                            kind = 'r'
                    os.pwrite(self.idle, struct.pack('=Q', bit), off)
                if kind:
                    items.append((kind, (p0 + i) * P, P))
        with open(self.cr, 'w') as f:
            f.write('4')                  # reinicia soft-dirty
        self.model.record_many(items, now)


# --------------------------------------------------------------------------
# Piezas comunes con heaptrace.py
# --------------------------------------------------------------------------
def add_common_args(ap, sector, retention, port):
    ap.add_argument('--sector-size', default=sector, help=f'tamaño de sector/granulo (def. {sector})')
    ap.add_argument('--decay', type=float, default=3.0, help='constante de tiempo τ del desvanecimiento (s)')
    ap.add_argument('--retention', type=float, default=retention, help='segundos que se recuerda un acceso')
    ap.add_argument('--min-size', type=int, default=256, help='ignorar reservas menores de N bytes (def. 256)')
    ap.add_argument('--depth', type=int, default=3, help='frames de pila para agrupar por sitio de reserva')
    ap.add_argument('--max-objects', type=int, default=20000, help='objetos máximos en el treemap (los mayores)')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=port)
    ap.add_argument('cmd', nargs=argparse.REMAINDER, help='-- programa y argumentos')


def split_cmd(ap, args):
    cmd = args.cmd[1:] if args.cmd and args.cmd[0] == '--' else args.cmd
    if not cmd:
        ap.error('falta el programa a ejecutar (después de --)')
    return cmd


def launch_target(cmd, so, args, wrapper=None, sync=False, extra_fds=(), target=None):
    r, w = os.pipe()
    env = dict(os.environ)
    env['LD_PRELOAD'] = so + (':' + env['LD_PRELOAD'] if env.get('LD_PRELOAD') else '')
    env.update(HEAPMON_FD=str(w), HEAPMON_MIN=str(args.min_size),
               HEAPMON_DEPTH=str(args.depth), HEAPMON_SYNC='1' if sync else '0')
    if target:
        env['HEAPMON_TARGET'] = target
    proc = subprocess.Popen((wrapper or []) + cmd, env=env, pass_fds=[w, *extra_fds])
    os.close(w)
    return proc, r


def start_ui(model, tree, host, port, label):
    page = (fsmon.PAGE.replace('<title>fsmon</title>', '<title>heapmon</title>')
            .replace('min="512" step="512"', 'min="8" step="8"'))
    srv = ThreadingHTTPServer((host, port), fsmon.make_handler(model, tree, label, page))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f'UI: http://{host}:{port}', flush=True)
    return srv


def wait_forever(proc):
    try:
        rc = proc.wait()
        print(f'proceso terminado (código {rc}); la UI sigue activa, Ctrl-C para salir', flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        proc.terminate()


def main():
    ap = argparse.ArgumentParser(description='Visor de accesos al heap (shim malloc + muestreo de páginas)')
    add_common_args(ap, '4K', 30.0, 8766)
    ap.add_argument('--interval', type=float, default=0.1, help='periodo de muestreo en s (def. 0.1)')
    ap.add_argument('--max-pages', type=int, default=50000, help='páginas máximas muestreadas por ciclo')
    args = ap.parse_args()
    cmd = split_cmd(ap, args)

    P = os.sysconf('SC_PAGE_SIZE')
    model = HeapModel(max(fsmon.parse_size(args.sector_size), P), args.decay, args.retention, min_sector=P)
    model.min_sector = P
    tree = TreeBuilder(model, args.max_objects)
    tree.start()
    so = build_shim()
    proc, rfd = launch_target(cmd, so, args)
    ShimReader(rfd, model, proc.pid).start()
    PageSampler(proc, model, args.interval, args.max_pages).start()
    start_ui(model, tree, args.host, args.port, ' '.join(cmd))
    wait_forever(proc)


if __name__ == '__main__':
    main()
