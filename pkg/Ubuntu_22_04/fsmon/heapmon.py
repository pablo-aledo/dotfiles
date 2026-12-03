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
    ./heapmon.py --record antes.jsonl.gz -- ./mi_programa args...
    ./heapmon.py --replay antes.jsonl.gz [despues.jsonl.gz]

Qué muestra la UI además del treemap en vivo:
  * Frecuencia: el brillo de un sector dice hace cuánto se tocó y el color en
    qué fracción de las muestras (pálido = rara vez, saturado = siempre).
  * Lo no observado se pinta rayado en vez de apagado (objetos fuera de
    --max-pages) y la barra avisa si no se pueden ver lecturas o escrituras.
    Los sectores que comparten página con otro objeto salen atenuados.
  * Vista "Frío": resalta la memoria reservada que nunca se ha tocado, y la
    tabla "Sitios" resume cada sitio de reserva (bytes, % tocado, L/E).
  * Clic en un objeto: franja tiempo × desplazamiento con su historial.
  * Orden estable por sitio y antigüedad; un realloc conserva su recuadro.
  * --record FICHERO graba la sesión; --replay FICHERO [OTRO] la reproduce con
    pausa y retroceso, y con dos ficheros las compara lado a lado.

Limitaciones: solo ve memoria reservada con malloc (no mmap directo ni pymalloc;
en Python usa PYTHONMALLOC=malloc), requiere glibc, un solo proceso. Se pierde
el orden y el número de accesos dentro de un intervalo; si varios objetos
comparten página, todos se iluminan. Para accesos exactos, usa heaptrace.py.
"""
import argparse
import array
import bisect
import gzip
import hashlib
import heapq
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import zlib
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

/* Registro: tipo(1) pid(4) dir(8) tam(8) lon(2) sitio(lon), little-endian.
 * Tipos: A reserva, F liberación, y para realloc sobre un objeto seguido:
 *   r  empieza (dir = bloque viejo)
 *   M  terminó bien (dir/tam = bloque nuevo; "sitio" = dirección vieja en hex)
 *   U  falló: el bloque viejo sigue vivo tal cual */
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
    int tr = 0;
    if (p && g_fd >= 0 && !t_busy) {
        /* Se avisa antes de llamar a libc: si el bloque se muda, otro hilo puede
           recibir la dirección vieja en cuanto libc la suelte. */
        t_busy = 1;
        lock_(); tr = set_del((uintptr_t)p); unlock_();
        if (tr) put('r', (uintptr_t)p, 0, "", 0);
        t_busy = 0;
    }
    void *q = __libc_realloc(p, n);
    if (!tr) { report_alloc(q, n); return q; }
    t_busy = 1;
    if (q) {
        lock_(); int ok = set_add((uintptr_t)q); unlock_();
        if (ok) {
            char old[24];
            int l = snprintf(old, sizeof old, "%lx", (unsigned long)(uintptr_t)p);
            put('M', (uintptr_t)q, n, old, (size_t)l);
        } else put('F', (uintptr_t)p, 0, "", 0);
    } else if (n) {                      /* falló: p sigue siendo válido */
        lock_(); int ok = set_add((uintptr_t)p); unlock_();
        put(ok ? 'U' : 'F', (uintptr_t)p, 0, "", 0);
    } else put('F', (uintptr_t)p, 0, "", 0);   /* realloc(p, 0) libera */
    t_busy = 0;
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
# Tramos de gránulos: (inicios, longitudes) en dos arrays ordenados
# --------------------------------------------------------------------------
def to_runs(granules):
    """Conjunto de gránulos -> (inicios, longitudes), o None si está vacío."""
    if not granules:
        return None
    it = iter(sorted(granules))
    s = prev = next(it)
    starts, lens = array.array('Q'), array.array('Q')
    for g in it:
        if g != prev + 1:
            starts.append(s)
            lens.append(prev - s + 1)
            s = g
        prev = g
    starts.append(s)
    lens.append(prev - s + 1)
    return starts, lens


def enc_runs(runs):
    """Para el fichero: [hueco, longitud, hueco, longitud...]; 0 si no hay nada."""
    if runs is None:
        return 0
    out, end = [], 0
    for s, n in zip(*runs):
        out.append(s - end)
        out.append(n)
        end = s + n
    return out


def dec_runs(flat):
    if not flat:
        return None
    starts, lens, end = array.array('Q'), array.array('Q'), 0
    for i in range(0, len(flat) - 1, 2):
        s = end + flat[i]
        starts.append(s)
        lens.append(flat[i + 1])
        end = s + flat[i + 1]
    return starts, lens


# --------------------------------------------------------------------------
# Grabación de la sesión (JSON por líneas; gzip si el nombre acaba en .gz)
# --------------------------------------------------------------------------
class Recorder:
    """Una línea de cabecera y después un evento por línea, [tipo, t, ...]:
         A t dir tam sitio     reserva            F t dir           liberación
         r t dir               empieza realloc    U t dir           realloc fallido
         M t dir tam vieja     realloc terminado  S t sector        cambio de sector
         T t lect escr         muestra: tramos de gránulos accedidos ('=' = igual que la anterior)
         P t tramos            gránulos que constan como tocados por primera vez
         L t dir               desde qué dirección no se muestrea (0 = todo observado)
    t va en segundos desde el inicio de la grabación."""

    def __init__(self, path, header, lock):
        self.path, self.t0, self.lock = path, header['t0'], lock
        self.f = gzip.open(path, 'wt', compresslevel=5) if path.endswith('.gz') else open(path, 'w')
        self.last, self.unsaved = [None, None], True
        self.f.write(json.dumps(header, separators=(',', ':')) + '\n')
        threading.Thread(target=self._flusher, daemon=True).start()

    def ev(self, kind, t, *rest):
        if self.f is None:
            return
        self.f.write(json.dumps([kind, round(t - self.t0, 4), *rest], separators=(',', ':')) + '\n')
        self.unsaved = True

    def _flusher(self):                 # que un corte brusco pierda como mucho un segundo
        while self.f is not None:
            time.sleep(1)
            with self.lock:
                if self.f is not None and self.unsaved:
                    self.f.flush()
                    self.unsaved = False

    def tick(self, t, rr, wr):
        enc = []
        for i, runs in enumerate((rr, wr)):
            enc.append('=' if runs is not None and runs is self.last[i] else enc_runs(runs))
            self.last[i] = runs
        self.ev('T', t, *enc)

    def close(self):
        f, self.f = self.f, None
        if f is not None:
            f.close()


class Recording:
    """Sesión grabada, cargada entera en memoria."""

    def __init__(self, path):
        self.path, self.header, self.events = path, None, []
        with open(path, 'rb') as f:
            opener = gzip.open if f.read(2) == b'\x1f\x8b' else open
        last = [None, None]
        try:
            with opener(path, 'rt') as f:
                self.header = json.loads(f.readline() or 'null')
                for line in f:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        break           # última línea a medias
                    if e[0] == 'T':
                        for i in (0, 1):
                            last[i] = e[2 + i] = last[i] if e[2 + i] == '=' else dec_runs(e[2 + i])
                    elif e[0] == 'P':
                        e[2] = dec_runs(e[2])
                    self.events.append(e)
        except (EOFError, OSError, zlib.error, ValueError):
            pass                        # grabación cortada: vale lo leído hasta aquí
        if not isinstance(self.header, dict) or 'heaprec' not in self.header:
            sys.exit(f'error: {path} no es una grabación de heapmon/heaptrace')
        ticks = [e for e in self.events if e[0] == 'T']
        self.ht = [e[1] for e in ticks]
        self.hr = [e[2] for e in ticks]
        self.hw = [e[3] for e in ticks]
        self.dur = self.events[-1][1] if self.events else 0.0


# --------------------------------------------------------------------------
# Modelo: objetos vivos + actividad por gránulo (sector alineado en direcciones)
# --------------------------------------------------------------------------
HIST_BUDGET = 4_000_000     # tramos en memoria para el historial en vivo (~64 MB)
HIST_MAXCOLS = 6000         # columnas por respuesta de /api/history


class Obj:
    __slots__ = ('id', 'key', 'addr', 'size', 'site', 't0', 'touched', 'rt', 'wt', 'moves', 'cold', 'cleared')

    def __init__(self, oid, addr, size, site, t0):
        self.id, self.addr, self.size, self.site, self.t0 = oid, addr, size, site, t0
        self.key = f'{site}/#{oid}'     # identidad estable: no cambia aunque realloc mude el bloque
        self.touched = 0                # gránulos de su rango que constan como tocados alguna vez
        self.rt = self.wt = 0           # gránulos·muestra leídos / escritos
        self.moves = None               # [(desde t, dirección)] si realloc lo ha mudado
        self.cold = None                # caché de (touched, tramos tocados) para la vista fría
        self.cleared = False            # en un realloc: su rango viejo ya se limpió

    def copy(self):
        o = Obj.__new__(Obj)
        for s in Obj.__slots__:
            setattr(o, s, getattr(self, s))
        if o.moves:
            o.moves = list(o.moves)
        return o


def _json(d):
    return json.dumps(d, separators=(',', ':')), 'application/json', 200


class HeapModel:
    def __init__(self, sector, decay, retention, min_sector, tick=0.1, history=300.0, replay=False):
        self.S = sector
        self.decay = decay
        self.retention = retention
        self.min_sector = min_sector
        self.tick = tick                # duración de una muestra: unidad del historial y de la frecuencia
        self.hist_secs = history
        self.replay = replay            # se alimenta de una grabación, no de un proceso
        self.auto_tick = False          # True: record_many cierra la muestra por tiempo (heaptrace)
        self.clock = time.time
        self.lock = threading.RLock()
        self.title = 'heapmon'
        self.caps = dict(freq=1, shared=1, cold=1, sites=1, history=1, stable=1,
                         reads=1, writes=1, unobs=0, replay=int(replay), record='')
        self.rec = None                 # Recorder activo
        self.player = None              # Player, en reproducción
        self.ht, self.hr, self.hw = [], [], []   # historial: instante y tramos leídos / escritos por muestra
        self._reset()

    def _reset(self):
        self.starts = []   # direcciones de objetos vivos, ordenadas
        self.objs = {}     # dir -> Obj
        self.byid = {}     # id -> Obj (incluye los que están a mitad de un realloc)
        self.limbo = {}    # dir vieja -> Obj con un realloc en curso
        self.r = {}        # gránulo -> instante del último acceso (lectura)
        self.w = {}        # gránulo -> instante del último acceso (escritura)
        self.rc = {}       # gránulo -> nº de muestras en que se leyó
        self.wc = {}       # gránulo -> nº de muestras en que se escribió
        self.ever = set()  # gránulos de objetos vivos que constan como tocados alguna vez
        self.pend_r, self.pend_w = set(), set()   # accesos de la muestra en curso
        self.tick_t = self.tick_last = 0.0
        self.site_seq = {}  # sitio -> orden de primera aparición
        self.site_tot = {}  # sitio -> [reservas, liberaciones, gránulos·muestra leídos, escritos]
        self.next_id = 1
        self.objver = 0     # cambia con cada alta/baja de objeto
        self.lim = 0        # desde esta dirección no se muestrea (0 = todo observado)
        self._cc = None     # caché de la última muestra aplicada
        self._lp, self._lpv = None, -1
        self.h0 = self.hn = 0   # en reproducción, tramo visible del historial pregrabado
        self.hstart = 0.0 if self.replay else None   # desde cuándo hay historial
        self.hcost = 0
        if not self.replay:
            del self.ht[:], self.hr[:], self.hw[:]
        self.dirty = True
        self.stats = dict(reads=0, writes=0, rbytes=0, wbytes=0, allocs=0, frees=0, reallocs=0)

    # -- índice de objetos
    def _span(self, o):
        S = self.S
        return o.addr // S, (o.addr + max(o.size, 1) - 1) // S

    def _insert(self, o):
        bisect.insort(self.starts, o.addr)
        self.objs[o.addr] = o
        self.byid[o.id] = o

    def _remove(self, o):
        del self.objs[o.addr]
        i = bisect.bisect_left(self.starts, o.addr)
        if i < len(self.starts) and self.starts[i] == o.addr:
            del self.starts[i]

    def _clear(self, addr, size, g_from=None):
        """Olvida los gránulos de un rango que ya no pertenece a ningún objeto. Los de los
        extremos se conservan si los comparte un vecino vivo. El dueño del rango ya no debe
        estar en el índice."""
        S, starts = self.S, self.starts
        g0, g1 = addr // S, (addr + max(size, 1) - 1) // S
        if g_from is not None:
            g0 = max(g0, g_from)
        i = bisect.bisect_left(starts, addr)
        if i > 0:
            g0 = max(g0, self._span(self.objs[starts[i - 1]])[1] + 1)
        if i < len(starts):
            g1 = min(g1, starts[i] // S - 1)
        if g0 > g1:
            return
        n = g1 - g0 + 1
        for tbl in (self.r, self.w, self.rc, self.wc):
            if n < len(tbl):
                for g in range(g0, g1 + 1):
                    tbl.pop(g, None)
            else:
                for g in [g for g in tbl if g0 <= g <= g1]:
                    del tbl[g]
        if n < len(self.ever):
            self.ever.difference_update(range(g0, g1 + 1))
        else:
            self.ever = {g for g in self.ever if not g0 <= g <= g1}

    def _adopt(self, o):
        """Tras colocar un objeto: cuántos gránulos de su rango constan ya como tocados
        (los bordes que comparte con vecinos)."""
        g0, g1 = self._span(o)
        ev = self.ever
        if g1 - g0 < len(ev):
            o.touched = sum(1 for g in range(g0, g1 + 1) if g in ev)
        else:
            o.touched = sum(1 for g in ev if g0 <= g <= g1)
        o.cold = None

    def _evict(self, addr, size):
        old = self.objs.get(addr)
        if old is not None:             # reserva sobre un objeto "vivo": se perdió su liberación
            self._remove(old)
            self.byid.pop(old.id, None)
            self._clear(old.addr, old.size)
        for o in self.limbo.values():   # un realloc en curso ya soltó ese rango
            if not o.cleared and o.addr < addr + max(size, 1) and addr < o.addr + max(o.size, 1):
                self._clear(o.addr, o.size)
                o.cleared = True

    # -- objetos
    def alloc(self, addr, size, site, now=None):
        with self.lock:
            now = self.clock() if now is None else now
            if self.hstart is None:
                self.hstart = now
            self._evict(addr, size)
            o = Obj(self.next_id, addr, size, site, now)
            self.next_id += 1
            self._insert(o)
            self._adopt(o)
            self.site_seq.setdefault(site, o.id)
            self.site_tot.setdefault(site, [0, 0, 0, 0])[0] += 1
            self.stats['allocs'] += 1
            self.objver += 1
            self.dirty = True
            if self.rec:
                self.rec.ev('A', now, addr, size, site)

    def free(self, addr, now=None):
        with self.lock:
            o = self.objs.get(addr)
            if o is not None:
                self._remove(o)
            else:
                o = self.limbo.pop(addr, None)   # realloc(p, 0), o realloc que no se pudo seguir
                if o is None:
                    return
            self.byid.pop(o.id, None)
            if not o.cleared:
                self._clear(o.addr, o.size)
            self.site_tot[o.site][1] += 1
            self.stats['frees'] += 1
            self.objver += 1
            self.dirty = True
            if self.rec:
                self.rec.ev('F', self.clock() if now is None else now, addr)

    def realloc_begin(self, addr, now=None):
        """El programa ha llamado a realloc sobre un objeto seguido. Se aparta sin borrar
        nada hasta saber cómo acaba (realloc_end o realloc_undo)."""
        with self.lock:
            o = self.objs.get(addr)
            if o is None:
                return
            self._remove(o)
            o.cleared = False
            self.limbo[addr] = o
            self.objver += 1
            if self.rec:
                self.rec.ev('r', self.clock() if now is None else now, addr)

    def realloc_end(self, addr, size, old, now=None):
        """realloc terminó: el objeto de `old` es ahora (addr, size). Conserva identidad,
        sitio y contadores, así que en el treemap es el mismo recuadro con otro tamaño."""
        with self.lock:
            now = self.clock() if now is None else now
            o = self.limbo.pop(old, None)
            if o is None:               # no se vio el principio: es una reserva más
                return self.alloc(addr, size, 'realloc', now)
            if addr == old and not o.cleared:
                if size < o.size:       # encogió sin moverse: sobra la cola
                    self._clear(addr, o.size, g_from=(addr + max(size, 1) - 1) // self.S + 1)
                o.size = size
            else:
                if not o.cleared:
                    self._clear(o.addr, o.size)
                if o.moves is None:
                    o.moves = [(o.t0, o.addr)]
                o.moves.append((now, addr))
                o.addr, o.size, o.cleared = addr, size, False
                self._evict(addr, size)
            self._insert(o)
            self._adopt(o)
            self.stats['reallocs'] += 1
            self.objver += 1
            self.dirty = True
            if self.rec:
                self.rec.ev('M', now, addr, size, old)

    def realloc_undo(self, addr, now=None):
        """realloc falló: el bloque original sigue vivo y se repone tal cual."""
        with self.lock:
            o = self.limbo.pop(addr, None)
            if o is None:
                return
            self._insert(o)
            self.objver += 1
            self.dirty = True
            if self.rec:
                self.rec.ev('U', self.clock() if now is None else now, addr)

    # -- accesos
    def record_many(self, items, now):
        """items: iterable de (kind 'r'|'w', dirección, longitud)."""
        with self.lock:
            if self.auto_tick:
                if (self.pend_r or self.pend_w) and now - self.tick_t >= self.tick:
                    self.end_tick(self.tick_last)
                if not self.pend_r and not self.pend_w:
                    self.tick_t = now
                self.tick_last = now
            S, st = self.S, self.stats
            for kind, addr, length in items:
                if length <= 0:
                    continue
                if kind == 'r':
                    tbl, pend = self.r, self.pend_r
                    st['reads'] += 1
                    st['rbytes'] += length
                else:
                    tbl, pend = self.w, self.pend_w
                    st['writes'] += 1
                    st['wbytes'] += length
                span = range(addr // S, (addr + length - 1) // S + 1)
                for g in span:
                    tbl[g] = now
                pend.update(span)

    def end_tick(self, now=None):
        """Cierra la muestra en curso: cuenta frecuencias, la añade al historial y la graba.
        heapmon lo llama al final de cada ciclo; heaptrace lo deja a auto_tick."""
        with self.lock:
            pr, pw = self.pend_r, self.pend_w
            if not pr and not pw:
                return
            now = self.clock() if now is None else now
            self.pend_r, self.pend_w = set(), set()
            c = self._cc
            if c and c[0] == self.objver and c[1] == pr and c[2] == pw:
                rr, wr, sr, sw = c[3:]      # muestra idéntica a la anterior: se reutiliza todo
                fresh = False
            else:
                rr, sr = self._clip(to_runs(pr)) if pr else (None, ())
                wr, sw = self._clip(to_runs(pw)) if pw else (None, ())
                self._cc = (self.objver, pr, pw, rr, wr, sr, sw)
                fresh = True
            if rr is None and wr is None:
                return                      # nada caía dentro de un objeto seguido
            self._apply(now, rr, wr, sr, sw, False, fresh)
            if self.rec:
                self.rec.tick(now, rr, wr)

    def apply_tick(self, t, rr, wr):
        """Reproducción: aplica una muestra grabada."""
        with self.lock:
            c = self._cc
            if c and c[0] == self.objver and c[3] is rr and c[4] is wr:
                sr, sw = c[5], c[6]
                fresh = False
            else:
                sr = self._clip(rr)[1] if rr else ()
                sw = self._clip(wr)[1] if wr else ()
                self._cc = (self.objver, None, None, rr, wr, sr, sw)
                fresh = True
            self._apply(t, rr, wr, sr, sw, True, fresh)
            # los contadores globales no se graban: se estiman a un acceso por gránulo y muestra
            for runs, n_key, b_key in ((rr, 'reads', 'rbytes'), (wr, 'writes', 'wbytes')):
                if runs is not None:
                    n = sum(runs[1])
                    self.stats[n_key] += n
                    self.stats[b_key] += n * self.S

    def _clip(self, runs):
        """Recorta tramos de gránulos a los objetos vivos. Devuelve (tramos dentro de algún
        objeto, [(objeto, primer gránulo, último gránulo)])."""
        S, starts, objs = self.S, self.starts, self.objs
        n = len(starts)
        ms, ml, segs = array.array('Q'), array.array('Q'), []
        for s, length in zip(*runs):
            e = s + length - 1
            j = bisect.bisect_right(starts, s * S + S - 1) - 1
            while j >= 0:               # objetos anteriores que todavía llegan al gránulo s
                o = objs[starts[j]]
                if (o.addr + max(o.size, 1) - 1) // S < s:
                    break
                j -= 1
            j += 1
            while j < n:
                o = objs[starts[j]]
                og0 = o.addr // S
                if og0 > e:
                    break
                a, b = max(s, og0), min(e, (o.addr + max(o.size, 1) - 1) // S)
                if a <= b:
                    segs.append((o, a, b))
                    if ms and a <= ms[-1] + ml[-1]:
                        ml[-1] = max(ms[-1] + ml[-1] - 1, b) - ms[-1] + 1
                    else:
                        ms.append(a)
                        ml.append(b - a + 1)
                j += 1
        return ((ms, ml) if ms else None), segs

    def _apply(self, t, rr, wr, sr, sw, set_times, fresh):
        tot = self.site_tot
        for runs, segs, tbl, cnt, col in ((rr, sr, self.r, self.rc, 2), (wr, sw, self.w, self.wc, 3)):
            if runs is None:
                continue
            get = cnt.get
            for s, length in zip(*runs):
                for g in range(s, s + length):
                    cnt[g] = get(g, 0) + 1
                if set_times:
                    for g in range(s, s + length):
                        tbl[g] = t
            for o, a, b in segs:
                n = b - a + 1
                if col == 2:
                    o.rt += n
                else:
                    o.wt += n
                tot[o.site][col] += n
            if fresh:
                self._mark(segs)
        if self.replay:
            self.hn += 1
            return
        for runs, lst in ((rr, self.hr), (wr, self.hw)):
            if runs is not None and not (lst and lst[-1] is runs):
                self.hcost += len(runs[0])
            lst.append(runs)
        ht = self.ht
        ht.append(t)
        if len(ht) % 64 == 0 and (ht[0] < t - self.hist_secs or self.hcost > HIST_BUDGET):
            k = bisect.bisect_left(ht, t - self.hist_secs)
            if self.hcost > HIST_BUDGET:
                k = max(k, len(ht) // 4)
            del ht[:k], self.hr[:k], self.hw[:k]
            self.hstart = ht[0] if ht else t
            self.hcost = 0
            for lst in (self.hr, self.hw):
                prev = None
                for runs in lst:
                    if runs is not None and runs is not prev:
                        self.hcost += len(runs[0])
                    prev = runs

    def _mark(self, segs):
        """Anota como tocados los gránulos de esos segmentos. Devuelve los que son nuevos."""
        ever, fresh = self.ever, set()
        for o, a, b in segs:
            k = 0
            for g in range(a, b + 1):
                if g not in ever:
                    fresh.add(g)
                    k += 1
            o.touched += k
        if fresh:
            ever |= fresh
        return fresh

    def mark_touched(self, items, now=None):
        """items: [(dirección, longitud)] de memoria que consta como tocada alguna vez aunque
        no se haya visto el acceso (páginas presentes o en swap). Alimenta la vista fría."""
        with self.lock:
            if items == self._lp and self._lpv == self.objver:
                return
            self._lp, self._lpv = items, self.objver
            S, gs = self.S, set()
            for addr, length in items:
                gs.update(range(addr // S, (addr + length - 1) // S + 1))
            if not gs:
                return
            fresh = self._mark(self._clip(to_runs(gs))[1])
            if fresh and self.rec:
                self.rec.ev('P', self.clock() if now is None else now, enc_runs(to_runs(fresh)))

    def set_sector_size(self, n):
        with self.lock:
            if self.replay:
                return                  # el sector de una grabación es el que es
            self._resize(max(int(n), self.min_sector))
            if self.rec:
                self.rec.ev('S', self.clock(), self.S)

    def _resize(self, n):
        self.S = n
        for d in (self.r, self.w, self.rc, self.wc, self.ever, self.pend_r, self.pend_w):
            d.clear()
        for o in list(self.objs.values()) + list(self.limbo.values()):
            o.touched = o.rt = o.wt = 0
            o.cold = None
        for tot in self.site_tot.values():
            tot[2] = tot[3] = 0
        self._cc = self._lp = None
        self.h0 = self.hn               # el historial anterior está en otra unidad
        self.hstart = self.clock()
        if not self.replay:
            del self.ht[:], self.hr[:], self.hw[:]
            self.hcost = 0

    def page_runs(self, P, max_pages):
        runs = []
        with self.lock:
            for a in self.starts:
                size = self.objs[a].size
                p0, p1 = a // P, (a + max(size, 1) - 1) // P + 1
                if runs and p0 <= runs[-1][1]:
                    runs[-1][1] = max(runs[-1][1], p1)
                else:
                    runs.append([p0, p1])
            out, total, lim = [], 0, 0
            for p0, p1 in runs:
                n = min(p1 - p0, max_pages - total)
                if n > 0:
                    out.append((p0, n))
                    total += n
                if n < p1 - p0:         # aquí se acaba el cupo: el resto queda sin observar
                    lim = (p0 + max(n, 0)) * P
                    break
            if lim != self.lim:
                self.lim = lim
                if self.rec:
                    self.rec.ev('L', self.clock(), lim)
        return out

    # -- reproducción
    def apply(self, e):
        k, t = e[0], e[1]
        if k == 'T':
            self.apply_tick(t, e[2], e[3])
        elif k == 'A':
            self.alloc(e[2], e[3], e[4], t)
        elif k == 'F':
            self.free(e[2], t)
        elif k == 'r':
            self.realloc_begin(e[2], t)
        elif k == 'M':
            self.realloc_end(e[2], e[3], e[4], t)
        elif k == 'U':
            self.realloc_undo(e[2], t)
        elif k == 'P':
            if e[2]:
                self._mark(self._clip(e[2])[1])
        elif k == 'L':
            self.lim = e[2]
        elif k == 'S':
            self._resize(e[2])
            self.hstart = t

    def save_state(self):
        with self.lock:
            return dict(
                objs=[o.copy() for o in self.objs.values()],
                limbo=[o.copy() for o in self.limbo.values()],
                r=dict(self.r), w=dict(self.w), rc=dict(self.rc), wc=dict(self.wc), ever=set(self.ever),
                site_seq=dict(self.site_seq), site_tot={k: list(v) for k, v in self.site_tot.items()},
                stats=dict(self.stats),
                scal=(self.S, self.next_id, self.objver, self.lim, self.h0, self.hn, self.hstart))

    def load_state(self, st):
        with self.lock:
            self._reset()
            for o in st['objs']:
                o = o.copy()
                self.objs[o.addr] = self.byid[o.id] = o
            self.starts = sorted(self.objs)
            for o in st['limbo']:
                o = o.copy()
                self.limbo[o.addr] = self.byid[o.id] = o
            self.r, self.w, self.rc, self.wc = dict(st['r']), dict(st['w']), dict(st['rc']), dict(st['wc'])
            self.ever = set(st['ever'])
            self.site_seq = dict(st['site_seq'])
            self.site_tot = {k: list(v) for k, v in st['site_tot'].items()}
            self.stats = dict(st['stats'])
            self.S, self.next_id, self.objver, self.lim, self.h0, self.hn, self.hstart = st['scal']

    def restart(self):
        with self.lock:
            self._reset()

    # -- recording
    def start_recording(self, path, tool, cmd):
        with self.lock:
            t0 = self.clock()
            self.rec = Recorder(path, dict(heaprec=1, tool=tool, cmd=cmd, S=self.S, tick=self.tick, t0=t0,
                                           reads=self.caps['reads'], writes=self.caps['writes'],
                                           unobs=self.caps['unobs']), self.lock)
            self.caps['record'] = path

    def stop_recording(self):
        with self.lock:
            if self.rec:
                self.end_tick()
                self.rec.close()
                self.rec = None

    # -- consultas de la UI
    def snapshot(self):
        with self.lock:
            now = self.clock()
            if self.auto_tick and (self.pend_r or self.pend_w) and now - self.tick_t >= self.tick:
                self.end_tick(self.tick_last)
            cutoff, grace = now - self.retention, now - 1.0
            out = {}
            S, starts, objs, tick = self.S, self.starts, self.objs, self.tick
            for kind, tbl, cnt in (('r', self.r, self.rc), ('w', self.w, self.wc)):
                for g, t in list(tbl.items()):
                    if t < cutoff:
                        del tbl[g]
                        continue
                    base = g * S
                    end = base + S
                    i = max(bisect.bisect_right(starts, base) - 1, 0)
                    hit = []
                    while i < len(starts):
                        a = starts[i]
                        if a >= end:
                            break
                        o = objs[a]
                        if a + o.size > base:
                            hit.append(o)
                        i += 1
                    if not hit:
                        if t < grace:
                            del tbl[g]       # acceso fuera del heap seguido (pila, globals...)
                        continue
                    # un gránulo que cae en varios objetos se marca aparte: puede ser un falso positivo
                    key = kind if len(hit) == 1 else kind + 's'
                    age, c = round(now - t, 3), cnt.get(g, 1)
                    for o in hit:
                        alive = (now - o.t0) / tick
                        lst = out.setdefault(o.key, {}).setdefault(key, [])
                        lst.append(g - o.addr // S)
                        lst.append(age)
                        lst.append(100 if c >= alive else int(100 * c / alive + .5))
            live = sum(o.size for o in objs.values())
            st = dict(self.stats, live=len(objs), livebytes=live)
            d = {'S': S, 'files': out, 'stats': st, 'lim': self.lim, 'now': round(now, 3)}
            if self.player:
                d['clock'] = self.player.state()
            return d

    def build_tree(self, max_objects):
        with self.lock:
            items = [(o.addr, o.size, o) for o in list(self.objs.values()) + list(self.limbo.values())
                     if o.size > 0]
            seq = dict(self.site_seq)
        if len(items) > max_objects:
            items = heapq.nlargest(max_objects, items, key=lambda x: x[1])
        sites = {}
        for a, sz, o in items:
            n = sites.setdefault(o.site, {'n': o.site, 's': 0, 'q': seq.get(o.site, 0), 'c': []})
            n['s'] += sz
            # 'k' es la clave estable del recuadro y 'q' su orden de nacimiento
            n['c'].append({'n': '0x%x' % a, 's': sz, 'a': a, 'k': '#%d' % o.id, 'q': o.id})
        kids = list(sites.values())
        return {'n': '', 's': sum(k['s'] for k in kids), 'c': kids}

    def sites(self):
        """Resumen por sitio de reserva para la tabla."""
        with self.lock:
            lim, agg = self.lim, {}
            for o in list(self.objs.values()) + list(self.limbo.values()):
                g0, g1 = self._span(o)
                a = agg.get(o.site)
                if a is None:
                    a = agg[o.site] = [0, 0, 0.0, 0]
                end = o.addr + o.size
                unobs = min(o.size, end - lim) if lim and end > lim else 0
                a[0] += 1
                a[1] += o.size
                a[2] += min(o.size - unobs, o.size * o.touched / (g1 - g0 + 1))
                a[3] += unobs
            rows = []
            for site, tot in self.site_tot.items():
                a = agg.get(site, (0, 0, 0, 0))
                rows.append({'n': site, 'q': self.site_seq.get(site, 0), 'o': a[0], 'b': a[1], 't': int(a[2]),
                             'u': a[3], 'r': tot[2], 'w': tot[3], 'a': tot[0]})
            tot = {'o': sum(r['o'] for r in rows), 'b': sum(r['b'] for r in rows),
                   't': sum(r['t'] for r in rows), 'u': sum(r['u'] for r in rows),
                   'r': sum(r['r'] for r in rows), 'w': sum(r['w'] for r in rows),
                   'ws': len(self.r.keys() | self.w.keys()) * self.S}
            return {'S': self.S, 'retention': self.retention, 'sites': rows, 'tot': tot}

    def cold(self):
        """Vista fría: por objeto, qué sectores constan como tocados. Los objetos tocados por
        completo se omiten; 0 = nada tocado; si no, tramos [sector, longitud, ...]."""
        with self.lock:
            ev, lim, out = self.ever, self.lim, {}
            for o in self.objs.values():
                if lim and o.addr >= lim:
                    continue            # sin observar: no se sabe
                g0, g1 = self._span(o)
                n = g1 - g0 + 1
                if o.touched >= n:
                    continue
                if o.touched == 0:
                    out[o.key] = 0
                    continue
                c = o.cold
                if c is None or c[0] != o.touched:
                    if n <= 4 * len(ev):
                        idx = [g - g0 for g in range(g0, g1 + 1) if g in ev]
                    else:
                        idx = sorted(g - g0 for g in ev if g0 <= g <= g1)
                    runs = to_runs(idx)
                    c = o.cold = (o.touched, [v for pair in zip(*runs) for v in pair] if runs else [])
                out[o.key] = c[1]
            return {'S': self.S, 'objs': out}

    def history(self, oid, since, span, rows):
        """Historial de un objeto para la franja tiempo x desplazamiento: una columna por
        muestra con actividad, [t, lecturas, escrituras]; cada lista son tramos de filas
        [fila, alto, ...]; 0 = nada y 1 = igual que la última lista enviada de ese tipo."""
        with self.lock:
            now = self.clock()
            o = self.byid.get(oid)
            if o is None:
                return {'gone': True, 'now': round(now, 3)}
            S = self.S
            g0, g1 = self._span(o)
            n = g1 - g0 + 1
            R = max(1, min(rows, n))
            ht, hr, hw = self.ht, self.hr, self.hw
            lo, hi = (self.h0, self.hn) if self.replay else (0, len(ht))
            if since < 0:
                since = now - span if span > 0 else float('-inf')
            i = max(bisect.bisect_right(ht, since, lo, hi), hi - HIST_MAXCOLS)
            cols, prev, moves = [], [None, None], o.moves
            for j in range(i, hi):
                t, base = ht[j], g0
                if moves:               # antes de un realloc el objeto estaba en otra dirección
                    base = moves[0][1] // S
                    for mt, ma in moves:
                        if mt > t:
                            break
                        base = ma // S
                col = [round(t, 3), 0, 0]
                for k, runs in enumerate((hr[j], hw[j])):
                    if runs is None:
                        continue
                    p = prev[k]
                    if p is not None and p[0] is runs and p[1] == base:
                        col[k + 1] = 1 if p[2] else 0
                    else:
                        bins = self._bins(runs, base, n, R)
                        prev[k] = (runs, base, bins) if bins else None
                        col[k + 1] = bins or 0
                if col[1] or col[2]:
                    cols.append(col)
            end = o.addr + o.size
            return {'id': o.id, 'site': o.site, 'addr': o.addr, 'size': o.size, 'S': S, 'n': n, 'rows': R,
                    'now': round(now, 3), 'tick': self.tick, 't0': round(o.t0, 3),
                    'h0': round(now if self.hstart is None else self.hstart, 3),
                    'last': ht[hi - 1] if hi > lo else -1,
                    'pct': round(100 * o.touched / n, 1), 'rt': o.rt, 'wt': o.wt,
                    'unobs': bool(self.lim and end > self.lim), 'cols': cols}

    @staticmethod
    def _bins(runs, base, n, R):
        starts, lens = runs
        end = base + n - 1
        k = bisect.bisect_right(starts, base) - 1
        if k < 0 or starts[k] + lens[k] <= base:
            k += 1
        out, m = [], len(starts)
        while k < m and starts[k] <= end:
            a = max(starts[k], base) - base
            b = min(starts[k] + lens[k] - 1, end) - base
            ba, bb = a * R // n, b * R // n
            if out and ba <= out[-2] + out[-1]:
                out[-1] = max(out[-2] + out[-1] - 1, bb) - out[-2] + 1
            else:
                out.append(ba)
                out.append(bb - ba + 1)
            k += 1
        return out

    def http(self, method, path, q, body):
        """Rutas propias del heap; fsmon.make_handler las consulta antes que las suyas."""
        if path == '/api/sites':
            return _json(self.sites())
        if path == '/api/cold':
            return _json(self.cold())
        if path == '/api/history':
            try:
                oid = int(q.get('id', ['0'])[0])
                since = float(q.get('since', ['-1'])[0])
                span = float(q.get('span', ['120'])[0])
                rows = int(q.get('rows', ['200'])[0])
            except ValueError:
                return '{"error":"parámetros"}', 'application/json', 400
            return _json(self.history(oid, since, span, max(1, min(rows, 1024))))
        if path == '/api/transport' and self.player:
            if method == 'POST':
                self.player.control(body)
            return _json(self.player.state())
        return None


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
                elif t == 114:   # 'r': empieza un realloc
                    self.model.realloc_begin(a)
                elif t == 77:    # 'M': realloc terminado; el "sitio" trae la dirección vieja
                    try:
                        self.model.realloc_end(a, s, int(site, 16))
                    except ValueError:
                        self.model.alloc(a, s, 'realloc')
                elif t == 85:    # 'U': realloc fallido
                    self.model.realloc_undo(a)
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
        model.caps['unobs'] = 1         # lo que no cabe en --max-pages se pinta como no observado
        if not soft_dirty_supported():
            model.caps['writes'] = 0
            print('aviso: este kernel no ofrece soft-dirty (CONFIG_MEM_SOFT_DIRTY): no se verán escrituras. '
                  'Usa heaptrace.py para accesos exactos.', file=sys.stderr, flush=True)
        try:
            self.idle = os.open('/sys/kernel/mm/page_idle/bitmap', os.O_RDWR)
        except OSError:
            model.caps['reads'] = 0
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
        P, now, items, present = self.P, time.time(), [], []
        for p0, n in self.model.page_runs(P, self.max_pages):
            data = os.pread(self.pm, 8 * n, p0 * 8)
            vals = memoryview(data[:len(data) // 8 * 8]).cast('Q')
            ps = -1                       # inicio del tramo de páginas tocadas en curso
            for i, v in enumerate(vals):
                if v >> 62:               # presente (bit 63) o en swap (62): se tocó alguna vez
                    if ps < 0:
                        ps = i
                elif ps >= 0:
                    present.append(((p0 + ps) * P, (i - ps) * P))
                    ps = -1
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
            if ps >= 0:
                present.append(((p0 + ps) * P, (len(vals) - ps) * P))
        with open(self.cr, 'w') as f:
            f.write('4')                  # reinicia soft-dirty
        self.model.mark_touched(present, now)
        self.model.record_many(items, now)
        self.model.end_tick(now)          # cada ciclo es una muestra


# --------------------------------------------------------------------------
# Reproducción de grabaciones
# --------------------------------------------------------------------------
class Player(threading.Thread):
    """Reloj único de la reproducción. Aplica a cada modelo los eventos grabados hasta
    `pos`; retroceder restaura la foto del estado más cercana y avanza desde ahí."""

    def __init__(self, runs, trees):
        super().__init__(daemon=True)
        self.runs, self.trees = runs, trees          # runs: [(HeapModel, Recording)]
        self.dur = max(rec.dur for _, rec in runs)
        self.pos, self.playing, self.speed = 0.0, True, 1.0
        self.lock = threading.RLock()
        self.idx = [0] * len(runs)                   # siguiente evento por aplicar
        self.kf = [{} for _ in runs]                 # nº de foto -> (índice de evento, estado)
        self.step = max(2.0, self.dur / 40)          # una foto cada `step` segundos de sesión
        for model, rec in runs:
            model.player, model.clock = self, self.clock
            model.ht, model.hr, model.hw = rec.ht, rec.hr, rec.hw

    def clock(self):
        return self.pos

    def state(self):
        return {'pos': round(self.pos, 3), 'dur': round(self.dur, 3), 'playing': self.playing, 'speed': self.speed}

    def _advance(self, i, target):
        model, rec = self.runs[i]
        ev, j, kf, step = rec.events, self.idx[i], self.kf[i], self.step
        with model.lock:
            while j < len(ev) and ev[j][1] <= target:
                k = int(ev[j][1] // step)
                if k > 0 and k not in kf and (j == 0 or int(ev[j - 1][1] // step) < k):
                    kf[k] = (j, model.save_state())
                model.apply(ev[j])
                j += 1
        self.idx[i] = j

    def seek(self, target):
        target = min(max(float(target), 0.0), self.dur)
        with self.lock:
            back = target < self.pos
            for i, (model, _) in enumerate(self.runs):
                kf = self.kf[i]
                best = max((k for k in kf if k * self.step <= target), default=None)
                if best is not None and (back or best * self.step > self.pos):
                    self.idx[i] = kf[best][0]
                    model.load_state(kf[best][1])
                elif back:
                    self.idx[i] = 0
                    model.restart()
            self.pos = target
            for i in range(len(self.runs)):
                self._advance(i, target)
            for (model, _), tree in zip(self.runs, self.trees):
                model.dirty = True
                tree.force = True

    def control(self, body):
        with self.lock:
            try:
                if 'speed' in body:
                    self.speed = min(max(float(body['speed']), 0.05), 64.0)
                if 'pos' in body:
                    self.seek(body['pos'])
                if 'playing' in body:
                    self.playing = bool(body['playing'])
                    if self.playing and self.pos >= self.dur:
                        self.seek(0)
            except (TypeError, ValueError):
                pass

    def run(self):
        last = time.time()
        while True:
            time.sleep(0.03)
            now = time.time()
            with self.lock:
                if self.playing:
                    self.pos = min(self.dur, self.pos + (now - last) * self.speed)
                    for i in range(len(self.runs)):
                        self._advance(i, self.pos)
                    if self.pos >= self.dur:
                        self.playing = False
            last = now


COMPARE_PAGE = r'''<!doctype html>
<html lang="es"><head><meta charset="utf-8"><title>heapmon: comparación</title>
<style>
html,body{margin:0;height:100%;background:#14161a;color:#d5d9e2;font:12px system-ui,sans-serif}
body{display:flex;flex-direction:column}
#frames{flex:1;display:flex;min-height:0;gap:2px;background:#000}
iframe{flex:1;border:0;min-width:0}
#cmp{max-height:34%;overflow:auto;border-top:1px solid #000;background:#191c21}
#sum{padding:5px 10px;background:#1d2026;border-bottom:1px solid #000}
table{border-collapse:collapse;width:100%}
th{position:sticky;top:0;background:#232730;text-align:right;padding:4px 8px;font-weight:600}
td{padding:3px 8px;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
th:first-child,td:first-child{text-align:left;max-width:38vw;overflow:hidden;text-overflow:ellipsis}
tbody tr:hover td{background:#252b38}
tr.tot td{font-weight:600;border-bottom:1px solid #333}
.b{border-left:1px solid #333}
.up{color:#ff8a80}.down{color:#7fe0a0}
</style></head><body>
<div id="frames"><iframe id="fa" title="Sesión A"></iframe><iframe id="fb" title="Sesión B"></iframe></div>
<div id="cmp"><div id="sum"></div>
<table><thead><tr><th>Sitio</th><th>objetos A</th><th>B</th><th class="b">vivo A</th><th>B</th>
<th class="b">tocado A</th><th>B</th><th class="b">frío A</th><th>B</th><th class="b">Δ frío (B − A)</th></tr></thead>
<tbody id="tb"></tbody></table></div>
<script>
const $=id=>document.getElementById(id);
function fmt(n){const u=['B','KB','MB','GB','TB'];let i=0;while(n>=1024&&i<4){n/=1024;i++}return (i?n.toFixed(n<10?2:1):n)+' '+u[i]}
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
const cold=r=>Math.max(0,r.b-r.t-r.u), pct=r=>r.b===0?'–':r.b-r.u>0?(100*r.t/(r.b-r.u)).toFixed(0)+' %':'?';
const coldTxt=r=>(r.u>0?'≥ ':'')+fmt(cold(r));   // con parte sin observar, lo frío es un mínimo
const Z={o:0,b:0,t:0,u:0};
function row(name,a,b,cls){
  const d=cold(b)-cold(a);
  return '<tr class="'+(cls||'')+'"><td title="'+esc(name)+'">'+esc(name)+'</td><td>'+a.o+'</td><td>'+b.o+
    '</td><td class="b">'+fmt(a.b)+'</td><td>'+fmt(b.b)+'</td><td class="b">'+pct(a)+'</td><td>'+pct(b)+
    '</td><td class="b">'+coldTxt(a)+'</td><td>'+coldTxt(b)+'</td><td class="b '+(d>0?'up':d<0?'down':'')+'">'+
    (d>0?'+':d<0?'−':'')+fmt(Math.abs(d))+'</td></tr>';
}
async function poll(){
  try{
    const j=await (await fetch('/api/compare')).json(), [A,B]=j.runs;
    const ma=new Map(A.sites.map(r=>[r.n,r])), mb=new Map(B.sites.map(r=>[r.n,r]));
    const names=[...new Set([...ma.keys(),...mb.keys()])];
    names.sort((x,y)=>Math.max((mb.get(y)||Z).b,(ma.get(y)||Z).b)-Math.max((mb.get(x)||Z).b,(ma.get(x)||Z).b));
    $('tb').innerHTML=row('Total',A.tot,B.tot,'tot')+names.map(n=>row(n,ma.get(n)||Z,mb.get(n)||Z)).join('');
    $('sum').textContent='A: '+A.label+'   ·   B: '+B.label+'   ·   memoria activa en los últimos '+A.retention+
      ' s: A '+fmt(A.tot.ws)+', B '+fmt(B.tot.ws);
  }catch(e){}
  setTimeout(poll,1500);
}
$('fa').src='/view?label=A';
$('fb').src=location.protocol+'//'+location.hostname+':__PORT_B__/?label=B';
poll();
</script></body></html>
'''


def replay_main(args):
    if len(args.replay) > 2:
        sys.exit('error: --replay admite una grabación, o dos para compararlas')
    runs = []
    for path in args.replay:
        rec = Recording(path)
        h = rec.header
        model = HeapModel(int(h['S']), args.decay, args.retention, min_sector=int(h['S']),
                          tick=float(h.get('tick', 0.1)), replay=True)
        model.title = h.get('tool', 'heapmon') + ' (reproducción)'
        for cap in ('reads', 'writes', 'unobs'):
            model.caps[cap] = int(h.get(cap, model.caps[cap]))
        runs.append((model, rec))
    trees = [TreeBuilder(model, args.max_objects) for model, _ in runs]
    for tree in trees:
        tree.start()
    player = Player(runs, trees)
    labels = [f'{os.path.basename(rec.path)}: {" ".join(rec.header.get("cmd") or [])}' for _, rec in runs]

    def compare(method, path, q, body):
        if path == '/':
            return COMPARE_PAGE.replace('__PORT_B__', str(args.port + 1)), 'text/html; charset=utf-8', 200
        if path == '/view':
            return fsmon.PAGE, 'text/html; charset=utf-8', 200
        if path == '/api/compare':
            return _json({'runs': [dict(model.sites(), label=label) for (model, _), label in zip(runs, labels)]})
        return None

    for i, ((model, _), tree) in enumerate(zip(runs, trees)):
        start_ui(model, tree, args.host, args.port + i, 'reproducción · ' + labels[i],
                 extra=compare if len(runs) == 2 and i == 0 else None, quiet=i > 0)
    for label, (_, rec) in zip(labels, runs):
        print(f'  {label}  ({len(rec.events)} eventos, {rec.dur:.1f} s)', flush=True)
    if len(runs) == 2:
        print(f'  comparación en la dirección de arriba; la segunda sesión sola está en '
              f'http://{args.host}:{args.port + 1}', flush=True)
    player.start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass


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
    ap.add_argument('--history', type=float, default=300.0,
                    help='segundos de historial en memoria para la franja temporal (def. 300)')
    ap.add_argument('--record', metavar='FICHERO',
                    help='graba la sesión para reproducirla con heapmon.py --replay (.gz = comprimida)')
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


def start_ui(model, tree, host, port, label, extra=None, quiet=False):
    def hook(method, path, q, body):
        res = extra(method, path, q, body) if extra else None
        return res if res is not None else model.http(method, path, q, body)

    srv = ThreadingHTTPServer((host, port), fsmon.make_handler(model, tree, label, extra=hook))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if not quiet:
        print(f'UI: http://{host}:{port}', flush=True)
    return srv


def wait_forever(proc, model=None):
    def stop(*_):                         # SIGTERM cierra igual que Ctrl-C, para no dejar la grabación a medias
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        rc = proc.wait()
        if model is not None and model.rec:
            time.sleep(0.5)               # deja llegar los últimos eventos
            path = model.rec.path
            model.stop_recording()
            print(f'grabación cerrada: {path}', flush=True)
        print(f'proceso terminado (código {rc}); la UI sigue activa, Ctrl-C para salir', flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        proc.terminate()
    finally:
        if model is not None:
            model.stop_recording()


def main():
    ap = argparse.ArgumentParser(description='Visor de accesos al heap (shim malloc + muestreo de páginas)')
    add_common_args(ap, '4K', 30.0, 8766)
    ap.add_argument('--interval', type=float, default=0.1, help='periodo de muestreo en s (def. 0.1)')
    ap.add_argument('--max-pages', type=int, default=50000, help='páginas máximas muestreadas por ciclo')
    ap.add_argument('--replay', nargs='+', metavar='FICHERO',
                    help='reproduce una grabación en vez de lanzar un programa; con dos, las compara')
    args = ap.parse_args()
    if args.replay:
        return replay_main(args)
    cmd = split_cmd(ap, args)

    P = os.sysconf('SC_PAGE_SIZE')
    model = HeapModel(max(fsmon.parse_size(args.sector_size), P), args.decay, args.retention, min_sector=P,
                      tick=args.interval, history=args.history)
    tree = TreeBuilder(model, args.max_objects)
    tree.start()
    so = build_shim()
    proc, rfd = launch_target(cmd, so, args)
    sampler = PageSampler(proc, model, args.interval, args.max_pages)   # fija qué se puede observar
    if args.record:
        model.start_recording(args.record, 'heapmon', cmd)
    ShimReader(rfd, model, proc.pid).start()
    sampler.start()
    start_ui(model, tree, args.host, args.port, ' '.join(cmd))
    wait_forever(proc, model)


if __name__ == '__main__':
    main()
