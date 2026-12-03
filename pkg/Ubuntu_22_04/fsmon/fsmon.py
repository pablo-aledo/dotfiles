#!/usr/bin/env python3
"""
fsmon — sistema de ficheros FUSE (passthrough) que muestra en tiempo real
qué ficheros y qué sectores se leen/escriben, como un treemap tipo SpaceSniffer.

Stack: Python 3 + fusepy (el mismo `fuse` que cachefs2.py) + http.server de la
stdlib. La interfaz es una página con <canvas> servida por el propio proceso:
sin npm, sin build, sin dependencias de JS.

Uso:
    pip install fusepy            # y libfuse2 en el sistema (apt install libfuse2)
    ./fsmon.py /ruta/origen /ruta/montaje --sector-size 64K --decay 3
    # abrir http://127.0.0.1:8765  y trabajar con los ficheros en /ruta/montaje

Notas:
  * El kernel sirve lecturas repetidas desde la page cache sin pasar por FUSE.
    Por defecto se monta con direct_io para ver cada acceso real; con
    --no-direct-io se ve solo lo que llega al sistema de ficheros (y mmap
    compartido funciona).
  * El readahead del kernel puede leer más de lo que pide la aplicación; eso es
    lo que realmente llega al almacenamiento y es lo que se muestra.
"""
import argparse
import errno
import json
import os
import stat
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

try:
    from fuse import FUSE, FuseOSError, Operations
except ImportError:  # permite reutilizar la UI y el servidor sin fusepy (heapmon.py)
    FUSE = FuseOSError = None
    Operations = object


# --------------------------------------------------------------------------
# Registro de actividad
# --------------------------------------------------------------------------
class Monitor:
    def __init__(self, sector_size, decay, retention):
        self.S = sector_size
        self.decay = decay
        self.retention = retention
        self.lock = threading.Lock()
        self.act = {}      # ruta -> {'r': {sector: t}, 'w': {sector: t}}
        self.sizes = {}    # ruta -> último tamaño visto en escrituras
        self.dirty = True  # el árbol necesita reescanearse
        self.stats = dict(reads=0, writes=0, rbytes=0, wbytes=0)

    def record(self, path, kind, offset, length):
        if length <= 0:
            return
        now = time.time()
        with self.lock:
            S = self.S
            first, last = offset // S, (offset + length - 1) // S
            d = self.act.setdefault(path, {'r': {}, 'w': {}})[kind]
            for i in range(first, last + 1):
                d[i] = now
            if kind == 'r':
                self.stats['reads'] += 1
                self.stats['rbytes'] += length
            else:
                self.stats['writes'] += 1
                self.stats['wbytes'] += length

    def note_size(self, path, size):
        with self.lock:
            if self.sizes.get(path) != size:
                self.sizes[path] = size
                self.dirty = True

    def forget(self, path):
        pre = path + '/'
        with self.lock:
            for table in (self.act, self.sizes):
                for k in [k for k in table if k == path or k.startswith(pre)]:
                    del table[k]
            self.dirty = True

    def rename(self, old, new):
        pre = old + '/'
        with self.lock:
            for table in (self.act, self.sizes):
                for k in [k for k in table if k == old or k.startswith(pre)]:
                    table[new + k[len(old):]] = table.pop(k)
            self.dirty = True

    def set_sector_size(self, n):
        with self.lock:
            self.S = n
            self.act.clear()

    def snapshot(self):
        now = time.time()
        cutoff = now - self.retention
        out = {}
        with self.lock:
            for path in list(self.act):
                e = self.act[path]
                o = {}
                for k in ('r', 'w'):
                    d = e[k]
                    for i in [i for i, t in d.items() if t < cutoff]:
                        del d[i]
                    if d:
                        o[k] = [v for i, t in d.items() for v in (i, round(now - t, 3))]
                if o:
                    out[path] = o
                else:
                    del self.act[path]
            return {'S': self.S, 'files': out, 'stats': dict(self.stats)}


# --------------------------------------------------------------------------
# Escáner del árbol (tamaños) en segundo plano
# --------------------------------------------------------------------------
def scan(path, name=''):
    total, kids = 0, []
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        sub = scan(e.path, e.name)
                        if sub['s'] > 0:
                            kids.append(sub)
                            total += sub['s']
                    else:
                        st = e.stat(follow_symlinks=False)
                        if stat.S_ISREG(st.st_mode) and st.st_size > 0:
                            kids.append({'n': e.name, 's': st.st_size})
                            total += st.st_size
                except OSError:
                    pass
    except OSError:
        pass
    return {'n': name, 's': total, 'c': kids}


class Scanner(threading.Thread):
    def __init__(self, root, mon, rescan):
        super().__init__(daemon=True)
        self.root, self.mon, self.rescan = root, mon, rescan
        self.payload = b'null'
        self.version = 0
        self.force = True

    def bump(self):
        self.version += 1

    def run(self):
        last = 0.0
        while True:
            now = time.time()
            due = (self.force
                   or (self.mon.dirty and now - last >= 2)
                   or (self.rescan and now - last >= self.rescan))
            if due:
                self.force = False
                self.mon.dirty = False
                payload = json.dumps(scan(self.root), separators=(',', ':')).encode()
                if payload != self.payload:
                    self.payload = payload
                    self.version += 1
                last = time.time()
            time.sleep(0.5)


# --------------------------------------------------------------------------
# Sistema de ficheros FUSE passthrough con instrumentación
# --------------------------------------------------------------------------
class MonFS(Operations):
    def __init__(self, root, mon):
        self.root = os.path.abspath(root)
        self.mon = mon

    def _full(self, path):
        return os.path.join(self.root, path.lstrip('/'))

    @staticmethod
    def _key(path):
        return path.lstrip('/')

    # metadatos
    def access(self, path, mode):
        if not os.access(self._full(path), mode):
            raise FuseOSError(errno.EACCES)

    def chmod(self, path, mode):
        return os.chmod(self._full(path), mode)

    def chown(self, path, uid, gid):
        return os.chown(self._full(path), uid, gid)

    def getattr(self, path, fh=None):
        st = os.lstat(self._full(path))
        return {k: getattr(st, k) for k in (
            'st_atime', 'st_ctime', 'st_gid', 'st_mode',
            'st_mtime', 'st_nlink', 'st_size', 'st_uid')}

    def readdir(self, path, fh):
        return ['.', '..'] + os.listdir(self._full(path))

    def readlink(self, path):
        return os.readlink(self._full(path))

    def statfs(self, path):
        s = os.statvfs(self._full(path))
        return {k: getattr(s, k) for k in (
            'f_bavail', 'f_bfree', 'f_blocks', 'f_bsize',
            'f_favail', 'f_ffree', 'f_files', 'f_flag', 'f_frsize', 'f_namemax')}

    def utimens(self, path, times=None):
        return os.utime(self._full(path), times)

    # estructura
    def mknod(self, path, mode, dev):
        self.mon.dirty = True
        return os.mknod(self._full(path), mode, dev)

    def mkdir(self, path, mode):
        return os.mkdir(self._full(path), mode)

    def rmdir(self, path):
        os.rmdir(self._full(path))
        self.mon.forget(self._key(path))

    def unlink(self, path):
        os.unlink(self._full(path))
        self.mon.forget(self._key(path))

    def symlink(self, name, target):
        return os.symlink(target, self._full(name))

    def link(self, target, source):
        self.mon.dirty = True
        return os.link(self._full(source), self._full(target))

    def rename(self, old, new):
        os.rename(self._full(old), self._full(new))
        self.mon.rename(self._key(old), self._key(new))

    # datos
    def open(self, path, flags):
        if flags & os.O_TRUNC:
            self.mon.dirty = True
        return os.open(self._full(path), flags)

    def create(self, path, mode, fi=None):
        self.mon.dirty = True
        return os.open(self._full(path), os.O_RDWR | os.O_CREAT, mode)

    def read(self, path, length, offset, fh):
        data = os.pread(fh, length, offset)
        self.mon.record(self._key(path), 'r', offset, len(data))
        return data

    def write(self, path, buf, offset, fh):
        n = os.pwrite(fh, buf, offset)
        key = self._key(path)
        self.mon.record(key, 'w', offset, n)
        self.mon.note_size(key, os.fstat(fh).st_size)
        return n

    def truncate(self, path, length, fh=None):
        self.mon.dirty = True
        if fh is not None:
            os.ftruncate(fh, length)
        else:
            os.truncate(self._full(path), length)

    def flush(self, path, fh):
        return 0

    def release(self, path, fh):
        return os.close(fh)

    def fsync(self, path, datasync, fh):
        return os.fdatasync(fh) if datasync else os.fsync(fh)


# --------------------------------------------------------------------------
# Servidor HTTP
# --------------------------------------------------------------------------
def make_handler(mon, scanner, source, page=None, extra=None):
    """`extra(método, ruta, query, cuerpo)` puede atender rutas propias antes que las de aquí:
    devuelve (cuerpo, tipo, código) o None. Lo usa heapmon.py."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body, ctype='application/json', code=200):
            if isinstance(body, str):
                body = body.encode()
            try:
                self.send_response(code)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            u = urlparse(self.path)
            res = extra('GET', u.path, parse_qs(u.query), None) if extra else None
            if res is not None:
                self._send(*res)
            elif u.path == '/':
                self._send(page or PAGE, 'text/html; charset=utf-8')
            elif u.path == '/api/config':
                self._send(json.dumps({'S': mon.S, 'decay': mon.decay, 'source': source,
                                       'title': getattr(mon, 'title', 'fsmon'),
                                       'min_sector': getattr(mon, 'min_sector', 512),
                                       'caps': getattr(mon, 'caps', {})}))
            elif u.path == '/api/activity':
                snap = mon.snapshot()
                snap['tv'] = scanner.version      # la UI recarga el árbol en cuanto cambia
                self._send(json.dumps(snap, separators=(',', ':')))
            elif u.path == '/api/tree':
                try:
                    v = int(parse_qs(u.query).get('v', ['-1'])[0])
                except ValueError:
                    v = -1
                if v == scanner.version:
                    self._send('{"same":true}')
                else:
                    self._send(b'{"v":%d,"S":%d,"tree":%s}' % (scanner.version, mon.S, scanner.payload))
            else:
                self._send('not found', 'text/plain', 404)

        def do_POST(self):
            u = urlparse(self.path)
            n = int(self.headers.get('Content-Length') or 0)
            try:
                body = json.loads(self.rfile.read(n) or b'{}')
            except ValueError:
                body = {}
            if not isinstance(body, dict):
                body = {}
            res = extra('POST', u.path, parse_qs(u.query), body) if extra else None
            if res is not None:
                self._send(*res)
            elif u.path == '/api/config':
                s = int(body.get('sector_size', 0))
                if s >= getattr(mon, 'min_sector', 512):
                    mon.set_sector_size(s)
                    scanner.bump()
                    self._send('{"ok":true}')
                else:
                    self._send('{"ok":false}', code=400)
            elif u.path == '/api/refresh':
                scanner.force = True
                self._send('{"ok":true}')
            else:
                self._send('not found', 'text/plain', 404)
    return Handler


# --------------------------------------------------------------------------
# Interfaz (HTML + canvas)
# --------------------------------------------------------------------------
PAGE = r'''<!doctype html>
<html lang="es"><head><meta charset="utf-8"><title>fsmon</title>
<style>
html,body{margin:0;height:100%;background:#14161a;color:#d5d9e2;font:12px system-ui,sans-serif}
body{display:flex;flex-direction:column}
[hidden]{display:none!important}
#bar,#tp{display:flex;gap:14px;align-items:center;padding:6px 10px;background:#1d2026;border-bottom:1px solid #000;flex-wrap:wrap}
#bar label,#tp label{display:flex;gap:6px;align-items:center}
input,select{background:#0f1114;color:#d5d9e2;border:1px solid #333;padding:2px 4px;border-radius:3px;font:inherit}
input[type=number]{width:78px}
button{background:#2a3040;color:#d5d9e2;border:1px solid #444;border-radius:3px;padding:3px 9px;cursor:pointer;font:inherit}
button:hover{background:#364055}
button.on{background:#3d5a8a;border-color:#6d8fc7}
button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid #8fb4ff;outline-offset:1px}
.sw{display:inline-block;width:10px;height:10px;margin-right:4px;vertical-align:-1px}
.gr{display:inline-block;width:34px;height:10px;margin-right:4px;vertical-align:-1px}
.hat{background:repeating-linear-gradient(135deg,#8a909c 0 2px,#22252b 2px 5px)}
#leg span+span{margin-left:10px}
.badge{padding:1px 8px;border-radius:9px;background:#4a3a12;color:#ffd98a}
.rec{background:#4a1c1c;color:#ff9c94}
#lab{font-weight:700;font-size:13px}
#src{opacity:.6}
#tp input[type=range]{flex:1;min-width:160px;padding:0}
#tpt{font-variant-numeric:tabular-nums;min-width:110px}
#main{flex:1;display:flex;min-height:0}
#wrap{flex:1;position:relative;min-width:0}
canvas{position:absolute;left:0;top:0}
#side{width:540px;max-width:55%;overflow:auto;border-left:1px solid #000;background:#191c21}
#side table{border-collapse:collapse;width:100%;table-layout:fixed}
#side th{position:sticky;top:0;background:#232730;text-align:right;padding:4px 6px;cursor:pointer;user-select:none;font-weight:600;white-space:nowrap}
#side td{padding:3px 6px;text-align:right;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-variant-numeric:tabular-nums}
#side th:first-child,#side td:first-child{text-align:left}
#side tbody tr{cursor:pointer}
#side tbody tr:hover td{background:#252b38}
#side tbody tr.sel td{background:#2c3a55}
#side tfoot td{border-top:1px solid #333;font-weight:600}
.pb{display:inline-block;width:40px;height:8px;background:#0f1114;vertical-align:middle;margin-left:5px;position:relative}
.pb i{position:absolute;left:0;top:0;bottom:0}
#detail{height:230px;display:flex;flex-direction:column;border-top:1px solid #000;background:#191c21}
#dh{display:flex;gap:12px;align-items:center;padding:4px 10px;white-space:nowrap}
#dname{font-weight:600;overflow:hidden;text-overflow:ellipsis}
#dinfo{opacity:.75;overflow:hidden;text-overflow:ellipsis;flex:1}
#dwrap{flex:1;position:relative;min-height:0}
#status{display:flex;justify-content:space-between;gap:20px;padding:3px 10px;background:#1d2026;border-top:1px solid #000;white-space:nowrap;overflow:hidden}
#hov{overflow:hidden;text-overflow:ellipsis}
</style></head><body>
<div id="bar">
  <span id="lab" hidden></span>
  <label>Decaimiento τ (s) <input id="tau" type="number" min="0.1" step="0.5" value="3"></label>
  <label id="ssl">Sector (bytes) <input id="ss" type="number" min="512" step="512" value="65536"></label>
  <button id="apply">Aplicar sector</button>
  <button id="refresh">Reescanear</button>
  <label id="model" hidden>Vista <select id="mode"><option value="act">Actividad</option><option value="cold">Frío (nunca tocado)</option></select></label>
  <label id="ordl" hidden>Orden <select id="ord"><option value="stable">Estable</option><option value="size">Por tamaño</option></select></label>
  <button id="bsites" hidden>Sitios</button>
  <button id="bpause">Pausa</button>
  <span id="leg"></span>
  <span id="badges"></span>
  <span id="src"></span>
</div>
<div id="tp" hidden>
  <button id="tp0" title="Volver al principio">⏮</button>
  <button id="tpp" title="Reproducir o pausar (espacio)">⏸</button>
  <input id="tps" type="range" min="0" max="1" step="0.05" value="0" aria-label="Posición en la grabación">
  <span id="tpt"></span>
  <label>Velocidad <select id="tpv"><option value="0.25">0,25×</option><option value="0.5">0,5×</option><option value="1" selected>1×</option><option value="2">2×</option><option value="4">4×</option><option value="16">16×</option></select></label>
</div>
<div id="main">
  <div id="wrap"><canvas id="cv"></canvas></div>
  <div id="side" hidden><table>
    <colgroup><col><col style="width:40px"><col style="width:66px"><col style="width:98px"><col style="width:78px"><col style="width:56px"></colgroup>
    <thead><tr><th data-c="n" title="Sitio de reserva (pila de llamadas)">Sitio</th><th data-c="o" title="Objetos vivos">obj.</th>
      <th data-c="b" title="Bytes vivos">vivo</th><th data-c="p" title="Parte de lo observado que se ha tocado alguna vez">tocado</th>
      <th data-c="c" title="Bytes reservados que nunca se han tocado">frío</th>
      <th data-c="l" title="Proporción de lecturas (azul) y escrituras (rojo), en sectores por muestra">L / E</th></tr></thead>
    <tbody id="stb"></tbody><tfoot id="stf"></tfoot></table></div>
</div>
<div id="detail" hidden>
  <div id="dh"><span id="dname"></span><span id="dinfo"></span>
    <label>Ventana <select id="dspan"><option value="30">30 s</option><option value="120" selected>2 min</option><option value="600">10 min</option><option value="0">todo</option></select></label>
    <button id="dclose" title="Cerrar el historial">✕</button></div>
  <div id="dwrap"><canvas id="tl"></canvas></div>
</div>
<div id="status"><span id="hov"></span><span id="stats"></span></div>
<script>
const $=id=>document.getElementById(id);
const HEAD=15, PAD=1, MINPX=3, MINCELL=4;
const COL={r:'46,160,255', w:'255,70,50'};
// Con frecuencia: el color va de "rara vez" (pálido) a "en todas las muestras" (saturado).
const LOW={r:[130,236,208], w:[255,218,100]}, HIGH={r:[36,104,255], w:[255,48,40]};
const KINDS=['r','w','rs','ws'], TILE='#232832', COLD='rgba(96,200,255,.6)';
const PAL={r:[],w:[]};
for(const k of ['r','w']) for(let i=0;i<=20;i++)
  PAL[k].push('rgba('+LOW[k].map((v,j)=>Math.round(v+(HIGH[k][j]-v)*i/20)).join(',')+',');
const noMotion=matchMedia('(prefers-reduced-motion: reduce)').matches;
let cfg={S:65536}, caps={}, tau=3, tree=null, treeVer=-1;
let files=[], dirs=[], fileMap=new Map();
let act={}, actAt=0, actS=0, stats={}, lim=0, clock=null;
let W=0,H=0,dpr=1, hover=null, hoverTxt='', hoverCell=-1;
let mode='act', order='size', paused=false, pausedDt=0, anim=null, hatch=null;
let coldData=null, sites=null, sortCol='b', sortDir=-1, selSite=null;
let sel=null, hist=null, TW=0, TH=0, tpDrag=false, tpSent=0;
const cv=$('cv'), ctx=cv.getContext('2d');
const base=document.createElement('canvas'), bctx=base.getContext('2d');
const tl=$('tl'), tctx=tl.getContext('2d');

function fmt(n){const u=['B','KB','MB','GB','TB'];let i=0;while(n>=1024&&i<4){n/=1024;i++}return (i?n.toFixed(n<10?2:1):n)+' '+u[i]}
function num(n){return n>=1e9?(n/1e9).toFixed(1)+' G':n>=1e6?(n/1e6).toFixed(1)+' M':n>=1e4?(n/1e3).toFixed(0)+' k':String(n)}
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function secs(s){
  if(s<10)return s.toFixed(1)+' s'; s=Math.round(s); if(s<60)return s+' s';
  return Math.floor(s/60)+' min'+(s%60?' '+s%60+' s':'');
}

function squarify(items,x,y,w,h,emit){
  const total=items.reduce((a,b)=>a+b.s,0); if(!total)return;
  const scale=w*h/total; let i=0;
  while(i<items.length && w>0.5 && h>0.5){
    const short=Math.min(w,h), row=[]; let rowArea=0, worst=Infinity, j=i;
    while(j<items.length){
      const a=items[j].s*scale, nArea=rowArea+a; let mx=a, mn=a;
      for(const r of row){const ra=r.s*scale; if(ra>mx)mx=ra; if(ra<mn)mn=ra;}
      const nw=Math.max(short*short*mx/(nArea*nArea), nArea*nArea/(short*short*mn));
      if(row.length&&nw>worst)break;
      row.push(items[j]); rowArea=nArea; worst=nw; j++;
    }
    if(w>=h){const rw=rowArea/h; let cy=y;
      for(const it of row){const ih=it.s*scale/rw; emit(it,x,cy,rw,ih); cy+=ih;}
      x+=rw; w-=rw;
    }else{const rh=rowArea/w; let cx=x;
      for(const it of row){const iw=it.s*scale/rh; emit(it,cx,y,iw,rh); cx+=iw;}
      y+=rh; h-=rh;
    }
    i=j;
  }
}

function nSect(f){const a0=f.addr||0; return Math.max(1,Math.floor((a0+f.size-1)/cfg.S)-Math.floor(a0/cfg.S)+1)}
function gridFor(f){
  const nCells=nSect(f);
  const cap=Math.max(1,Math.floor(f.w*f.h/(MINCELL*MINCELL)));
  const g=Math.ceil(nCells/cap), n=Math.ceil(nCells/g);
  const cellpx=Math.max(MINCELL,Math.sqrt(f.w*f.h/n));
  const cols=Math.max(1,Math.min(n,Math.round(f.w/cellpx)));
  const rows=Math.ceil(n/cols);
  return {g,n,cols,rows,cw:f.w/cols,ch:f.h/rows};
}
// Rellena las celdas que contienen los sectores s0..s1 de un recuadro, fila a fila.
function fillCells(c,f,s0,s1){
  const g=f.grid, a=Math.floor(s0/g.g), b=Math.min(g.n-1,Math.floor(s1/g.g)); if(a>b)return;
  const r0=Math.floor(a/g.cols), r1=Math.floor(b/g.cols), c0=a-r0*g.cols, c1=b-r1*g.cols;
  if(r0===r1){c.fillRect(f.x+c0*g.cw,f.y+r0*g.ch,(c1-c0+1)*g.cw,g.ch);return;}
  c.fillRect(f.x+c0*g.cw,f.y+r0*g.ch,(g.cols-c0)*g.cw,g.ch);
  if(r1>r0+1)c.fillRect(f.x,f.y+(r0+1)*g.ch,f.w,(r1-r0-1)*g.ch);
  c.fillRect(f.x,f.y+r1*g.ch,(c1+1)*g.cw,g.ch);
}

// Orden estable: por antigüedad ('q'), así un recuadro conserva a sus vecinos aunque cambien los tamaños.
function ordered(items){
  const a=items.slice();
  if(order==='stable') a.sort((x,y)=>(x.q===undefined?1e18:x.q)-(y.q===undefined?1e18:y.q)||y.s-x.s);
  else a.sort((x,y)=>y.s-x.s);
  return a;
}
function layout(animate){
  const old=new Map();
  if(animate&&!noMotion){for(const f of files)old.set('f'+f.path,f); for(const d of dirs)old.set('d'+d.key,d);}
  files=[]; dirs=[]; fileMap.clear(); anim=null;
  if(tree&&W>0) rootLayout();
  const items=files.concat(dirs);
  if(old.size&&items.length<=3000){
    const moving=[];
    for(const it of items){
      const o=old.get((it.grid?'f':'d')+(it.grid?it.path:it.key));
      if(!o||(Math.abs(o.x-it.x)<.5&&Math.abs(o.y-it.y)<.5&&Math.abs(o.w-it.w)<.5&&Math.abs(o.h-it.h)<.5))continue;
      it.fr={x:o.x,y:o.y,w:o.w,h:o.h}; it.to={x:it.x,y:it.y,w:it.w,h:it.h}; moving.push(it);
    }
    if(moving.length)anim={t0:performance.now(),items:moving};
  }
  if(sel&&fileMap.has(sel.path))sel.label=fileMap.get(sel.path).label;
  if(hover)hover=fileMap.get(hover.path)||null;   // el recuadro bajo el ratón es ahora otro objeto JS
  drawBase();
}
function addFile(k,path,label,rx,ry,rw,rh){
  const f={path,label,name:k.n,size:k.s,addr:k.a||0,id:k.k?k.q:0,x:rx,y:ry,w:rw,h:rh}; f.grid=gridFor(f);
  files.push(f); fileMap.set(path,f);
}
function rootLayout(){
  dirs.push({name:'/ - '+fmt(tree.s),key:'',x:0,y:0,w:W,h:H,depth:0});
  const cx=PAD, cy=HEAD, cw=W-2*PAD, ch=H-HEAD-PAD;
  squarify(ordered(tree.c),cx,cy,cw,ch,(k,rx,ry,rw,rh)=>{
    if(k.c){ if(rw>=MINPX*2&&rh>=HEAD+MINPX) place2(k,k.n,k.n,rx,ry,rw,rh,1); }
    else if(rw>=1&&rh>=1) addFile(k,k.k||k.n,k.n,rx,ry,rw,rh);
  });
}
function place2(node,path,label,x,y,w,h,depth){
  dirs.push({name:node.n+' - '+fmt(node.s),key:path,x,y,w,h,depth});
  const cx=x+PAD, cy=y+HEAD, cw=w-2*PAD, ch=h-HEAD-PAD;
  if(cw<MINPX||ch<MINPX)return;
  squarify(ordered(node.c),cx,cy,cw,ch,(k,rx,ry,rw,rh)=>{
    const p=path+'/'+(k.k||k.n), l=label+'/'+k.n;
    if(k.c){ if(rw>=MINPX*2&&rh>=HEAD+MINPX) place2(k,p,l,rx,ry,rw,rh,depth+1); }
    else if(rw>=1&&rh>=1) addFile(k,p,l,rx,ry,rw,rh);
  });
}

function label(c,text,x,y,maxw,color){
  if(maxw<20)return; c.save(); c.beginPath(); c.rect(x,y-HEAD/2,maxw,HEAD); c.clip();
  c.fillStyle=color; c.fillText(text,x,y); c.restore();
}
// Fracción de sectores nunca tocados según /api/cold (null si no hay dato).
function coldFrac(f){
  if(!coldData)return null; const d=coldData[f.path];
  if(d===undefined)return 0; if(d===0)return 1;
  let t=0; for(let i=1;i<d.length;i+=2)t+=d[i];
  return Math.max(0,1-t/nSect(f));
}
function unobserved(f){return lim>0&&f.addr>0&&f.addr+f.size>lim}

function drawBase(){
  bctx.setTransform(dpr,0,0,dpr,0,0);
  bctx.fillStyle='#14161a'; bctx.fillRect(0,0,W,H);
  bctx.font='11px system-ui,sans-serif'; bctx.textBaseline='middle';
  for(const d of dirs){
    bctx.fillStyle=d.depth%2?'#343a46':'#3b4250'; bctx.fillRect(d.x,d.y,d.w,d.h);
    bctx.strokeStyle='#0c0d10'; bctx.strokeRect(d.x+.5,d.y+.5,d.w-1,d.h-1);
    label(bctx,d.name,d.x+3,d.y+HEAD/2,d.w-6,'#c9d1e0');
  }
  const coldOn=mode==='cold'&&coldData&&actS===cfg.S;
  for(const f of files){
    const g=f.grid; let name=f.name;
    bctx.fillStyle=TILE; bctx.fillRect(f.x,f.y,f.w,f.h);
    if(coldOn&&!unobserved(f)){          // lo nunca tocado en azul hielo; lo tocado se queda neutro
      const d=coldData[f.path];
      if(d!==undefined){
        bctx.fillStyle=COLD; fillCells(bctx,f,0,g.n*g.g-1);
        if(d!==0){bctx.fillStyle=TILE; for(let i=0;i<d.length;i+=2)fillCells(bctx,f,d[i],d[i]+d[i+1]-1);}
        name+='  '+Math.round(100*coldFrac(f))+' % frío';
      }
    }
    if(g.n<g.cols*g.rows){ // zona más allá del final del fichero
      const c0=g.n-(g.rows-1)*g.cols, x0=f.x+c0*g.cw;
      bctx.fillStyle='#16191f'; bctx.fillRect(x0,f.y+(g.rows-1)*g.ch,f.x+f.w-x0,g.ch);
    }
    if(g.cw>=6&&g.ch>=6){
      bctx.strokeStyle='rgba(255,255,255,0.07)'; bctx.beginPath();
      for(let i=1;i<g.cols;i++){const x=Math.round(f.x+i*g.cw)+.5; bctx.moveTo(x,f.y); bctx.lineTo(x,f.y+f.h);}
      for(let j=1;j<g.rows;j++){const y=Math.round(f.y+j*g.ch)+.5; bctx.moveTo(f.x,y); bctx.lineTo(f.x+f.w,y);}
      bctx.stroke();
    }
    bctx.strokeStyle='#0c0d10'; bctx.strokeRect(f.x+.5,f.y+.5,f.w-1,f.h-1);
    if(f.w>60&&f.h>18) label(bctx,name,f.x+3,f.y+9,f.w-6,coldOn?'rgba(235,240,250,.95)':'rgba(160,170,190,.75)');
  }
}

function mkHatch(){
  const p=document.createElement('canvas'); p.width=p.height=8; const x=p.getContext('2d');
  x.fillStyle='rgba(20,22,26,.78)'; x.fillRect(0,0,8,8);
  x.strokeStyle='rgba(150,158,172,.6)'; x.lineWidth=1.4; x.beginPath();
  x.moveTo(-2,6); x.lineTo(6,-2); x.moveTo(2,10); x.lineTo(10,2); x.stroke();
  return ctx.createPattern(p,'repeat');
}
// Segundos transcurridos desde la última instantánea, en tiempo de la sesión.
function sinceSnap(){
  if(paused)return pausedDt;
  const d=performance.now()/1000-actAt;
  return clock?(clock.playing?d*clock.speed:0):d;
}

function frame(){
  if(anim){
    const k=Math.min(1,(performance.now()-anim.t0)/260), e=1-Math.pow(1-k,3);
    for(const it of anim.items){
      for(const p of ['x','y','w','h'])it[p]=it.fr[p]+(it.to[p]-it.fr[p])*e;
      if(it.grid)it.grid=gridFor(it);
    }
    if(k>=1)anim=null;
    drawBase();
  }
  ctx.setTransform(1,0,0,1,0,0); ctx.clearRect(0,0,cv.width,cv.height); ctx.drawImage(base,0,0);
  ctx.setTransform(dpr,0,0,dpr,0,0);
  const dt=sinceSnap();
  if(mode==='act'&&actS===cfg.S){
    const st=caps.freq?3:2;
    for(const key of KINDS){
      const k=key[0], dim=key.length>1?.4:1;     // sector compartido con otro objeto: atenuado
      for(const p in act){
        const a=act[p][key], f=fileMap.get(p); if(!a||!f)continue; const g=f.grid;
        for(let i=0;i<a.length;i+=st){
          const v=Math.exp(-(a[i+1]+dt)/tau)*dim; if(v<0.02)continue;
          const grp=Math.floor(a[i]/g.g), col=grp%g.cols, row=(grp-col)/g.cols; if(row>=g.rows)continue;
          ctx.fillStyle=(st===3?PAL[k][Math.round(a[i+2]/5)]:'rgba('+COL[k]+',')+v.toFixed(3)+')';
          ctx.fillRect(f.x+col*g.cw,f.y+row*g.ch,g.cw,g.ch);
        }
      }
    }
  }
  if(lim>0){                                      // fuera del cupo de muestreo: rayado, no "apagado"
    if(!hatch)hatch=mkHatch();
    ctx.fillStyle=hatch;
    for(const f of files){
      if(!unobserved(f))continue;
      const s0=Math.floor(lim/cfg.S)-Math.floor(f.addr/cfg.S);
      if(s0<=0)ctx.fillRect(f.x,f.y,f.w,f.h); else fillCells(ctx,f,s0,f.grid.n*f.grid.g-1);
    }
  }
  if(selSite!==null)for(const d of dirs)if(d.key===selSite){ctx.strokeStyle='#7fd4ff'; ctx.lineWidth=2; ctx.strokeRect(d.x+1,d.y+1,d.w-2,d.h-2);}
  if(sel){const f=fileMap.get(sel.path); if(f){ctx.strokeStyle='#ffe27a'; ctx.lineWidth=2; ctx.strokeRect(f.x+1,f.y+1,f.w-2,f.h-2);}}
  if(hover){ctx.strokeStyle='#fff'; ctx.lineWidth=1; ctx.strokeRect(hover.x+.5,hover.y+.5,hover.w-1,hover.h-1);}
  requestAnimationFrame(frame);
}

function describe(f,cell){
  const g=f.grid, s0=cell*g.g, s1=s0+g.g-1;
  const a0=f.addr||0, off=Math.max(0,(Math.floor(a0/cfg.S)+s0)*cfg.S-a0);
  let t='/'+f.label+' · '+fmt(f.size)+(a0?' · 0x'+a0.toString(16):'')+' · sector '+(g.g>1?s0+'–'+s1:s0)+' (offset '+off+')';
  if(unobserved(f)&&Math.floor(lim/cfg.S)-Math.floor(a0/cfg.S)<=s1) return t+' · no observado: queda fuera de --max-pages';
  if(mode==='cold'){const c=coldFrac(f); return c===null?t:t+' · '+Math.round(100*c)+' % del objeto nunca tocado';}
  const e=act[f.path], st=caps.freq?3:2, dt=sinceSnap();
  if(e&&actS===cfg.S)for(const key of KINDS){
    const a=e[key]; if(!a)continue; let best=-1;
    for(let i=0;i<a.length;i+=st)if(Math.floor(a[i]/g.g)===cell&&(best<0||a[i+1]<a[best+1]))best=i;
    if(best<0)continue;
    t+=' · '+(key[0]==='r'?'lectura':'escritura')+' hace '+secs(a[best+1]+dt);
    if(st===3)t+=', en el '+a[best+2]+' % de las muestras';
    if(key.length>1)t+=' (página compartida con otro objeto: puede ser un falso positivo)';
  }
  return t;
}
function pick(ev){
  const r=cv.getBoundingClientRect(), x=ev.clientX-r.left, y=ev.clientY-r.top;
  for(let i=files.length-1;i>=0;i--){
    const f=files[i];
    if(x>=f.x&&x<f.x+f.w&&y>=f.y&&y<f.y+f.h){
      const g=f.grid, col=Math.min(g.cols-1,Math.floor((x-f.x)/g.cw)), row=Math.min(g.rows-1,Math.floor((y-f.y)/g.ch));
      return [f,row*g.cols+col];
    }
  }
  return [null,-1];
}
cv.addEventListener('mousemove',ev=>{
  [hover,hoverCell]=pick(ev);
  $('hov').textContent=hoverTxt=hover?describe(hover,hoverCell):'';
});
cv.addEventListener('mouseleave',()=>{hover=null;$('hov').textContent='';});
cv.addEventListener('click',ev=>{
  const [f]=pick(ev); if(!f||!caps.history||!f.id)return;
  if(sel&&sel.path===f.path)closeDetail(); else openDetail(f);
});

// ---- franja temporal de un objeto: tiempo en horizontal, desplazamiento en vertical ----
function openDetail(f){
  sel={path:f.path,id:f.id,label:f.label}; hist=null;
  $('dname').textContent='/'+f.label; $('dinfo').textContent='cargando historial…';
  $('detail').hidden=false; pollHist(true);
}
function closeDetail(){sel=null; hist=null; $('detail').hidden=true;}
$('dclose').addEventListener('click',closeDetail);
$('dspan').addEventListener('change',()=>{hist=null; pollHist(true);});
let histTimer=0;
async function pollHist(now){
  clearTimeout(histTimer);
  if(sel&&TH>30&&(!paused||now)){
    try{
      const span=parseFloat($('dspan').value), rows=Math.max(8,Math.min(512,Math.floor(TH-24)));
      const fresh=!hist||hist.id!==sel.id||hist.span!==span||hist.rows0!==rows;
      const id=sel.id, j=await (await fetch('/api/history?id='+id+'&rows='+rows+(fresh?'&since=-1&span='+span:'&since='+hist.last))).json();
      if(!sel||sel.id!==id){/* cambió la selección mientras tanto */}
      else if(j.gone){$('dinfo').textContent='objeto liberado'; if(hist)hist.gone=true;}
      else if(!fresh&&(j.last<hist.last||j.rows!==hist.R||j.n!==hist.n)){hist=null; return pollHist(true);}  // retroceso o cambio de tamaño
      else{
        if(fresh)hist={id,span,rows0:rows,cols:[],last:-1};
        Object.assign(hist,{R:j.rows,n:j.n,now:j.now,tick:j.tick,t0:j.t0,h0:j.h0,size:j.size,last:j.last,gone:false});
        let lr=[],lw=[];
        for(const c of j.cols){
          if(c[1]&&c[1]!==1)lr=c[1]; if(c[2]&&c[2]!==1)lw=c[2];
          hist.cols.push({t:c[0],r:c[1]?lr:null,w:c[2]?lw:null});
        }
        const from=j.now-tlSpan()-1; let k=0; while(k<hist.cols.length&&hist.cols[k].t<from)k++;
        if(k)hist.cols.splice(0,k);
        $('dname').textContent='/'+sel.label;
        $('dinfo').textContent=fmt(j.size)+' · 0x'+j.addr.toString(16)+' · '+j.n+' sectores de '+fmt(j.S)+
          ' · tocado el '+j.pct+' %'+(j.unobs?' · parte sin observar (fuera de --max-pages)':'')+
          ' · lecturas '+num(j.rt)+', escrituras '+num(j.wt)+' (sectores × muestra)';
      }
    }catch(e){}
    drawTL();
  }
  histTimer=setTimeout(pollHist,300);
}
function tlSpan(){return hist.span>0?hist.span:Math.max(5,hist.now-Math.max(hist.h0,hist.t0))}
function tlGeom(){return {x0:74,y0:4,w:Math.max(10,TW-74-10),h:Math.max(10,TH-4-18)}}
function drawTL(){
  tctx.setTransform(dpr,0,0,dpr,0,0); tctx.clearRect(0,0,TW,TH);
  if(!hist||!hist.R)return;
  const {x0,y0,w,h}=tlGeom(), span=tlSpan(), now=hist.now, X=t=>x0+w*(1-(now-t)/span);
  tctx.fillStyle='#101216'; tctx.fillRect(x0,y0,w,h);
  const born=Math.max(hist.t0,hist.h0);            // antes de esto no hay nada que mostrar
  if(born>now-span){
    if(!hatch)hatch=mkHatch();
    tctx.fillStyle=hatch; tctx.fillRect(x0,y0,Math.min(w,X(born)-x0),h);
  }
  const cw=Math.max(1,w*hist.tick/span), rh=h/hist.R;
  for(const [k,style] of [['r','rgba('+COL.r+',.9)'],['w','rgba('+COL.w+',.9)']]){
    tctx.fillStyle=style;
    for(const c of hist.cols){
      const a=c[k]; if(!a)continue;
      const xe=Math.min(x0+w,Math.round(X(c.t))), x=Math.max(x0,Math.min(xe-1,Math.round(X(c.t)-cw))); if(xe<=x0)continue;
      for(let i=0;i<a.length;i+=2)tctx.fillRect(x,y0+a[i]*rh,xe-x,Math.max(1,a[i+1]*rh));   // a píxeles enteros: sin rendijas entre columnas
    }
  }
  tctx.strokeStyle='#333'; tctx.lineWidth=1; tctx.strokeRect(x0+.5,y0+.5,w-1,h-1);
  tctx.fillStyle='#9aa3b5'; tctx.font='11px system-ui,sans-serif'; tctx.textBaseline='middle'; tctx.textAlign='right';
  tctx.fillText('offset 0',x0-6,y0+6); tctx.fillText(fmt(hist.size/2),x0-6,y0+h/2); tctx.fillText(fmt(hist.size),x0-6,y0+h-6);
  tctx.textBaseline='top'; tctx.textAlign='left'; tctx.fillText('hace '+secs(span),x0,y0+h+3);
  tctx.textAlign='center'; tctx.fillText('hace '+secs(span/2),x0+w/2,y0+h+3);
  tctx.textAlign='right'; tctx.fillText(clock?'posición actual':'ahora',x0+w,y0+h+3);
  tctx.textAlign='left';
}
tl.addEventListener('mousemove',ev=>{
  if(!hist||!hist.R)return;
  const r=tl.getBoundingClientRect(), {x0,y0,w,h}=tlGeom(), x=ev.clientX-r.left, y=ev.clientY-r.top;
  if(x<x0||x>x0+w||y<y0||y>y0+h){$('hov').textContent='';return;}
  $('hov').textContent='hace '+secs((1-(x-x0)/w)*tlSpan())+' · offset '+fmt(Math.floor((y-y0)/h*hist.size));
});
tl.addEventListener('mouseleave',()=>{$('hov').textContent='';});

// ---- tabla de sitios ----
const sCold=r=>Math.max(0,r.b-r.t-r.u), sPct=r=>r.b-r.u>0?r.t/(r.b-r.u):-1, sRead=r=>r.r+r.w>0?r.r/(r.r+r.w):-1;
const SKEY={n:r=>r.n,o:r=>r.o,b:r=>r.b,p:sPct,c:sCold,l:sRead};
function siteRow(r,tag){
  const p=sPct(r), l=sRead(r);
  return '<td title="'+esc(r.n)+'">'+esc(r.n)+'</td><td>'+r.o+'</td><td>'+fmt(r.b)+'</td><td>'+
    (r.b===0?'–':p<0?'?':Math.round(100*p)+' %<span class="pb"><i style="width:'+(100*p).toFixed(0)+'%;background:#9aa3b5"></i></span>')+
    '</td><td'+(r.u>0?' title="Como mínimo: hay '+fmt(r.u)+' sin observar">≥ ':'>')+fmt(sCold(r))+'</td><td title="lecturas '+num(r.r)+', escrituras '+num(r.w)+' (sectores × muestra)">'+
    (l<0?'–':'<span class="pb" style="background:rgb('+COL.w+')"><i style="width:'+(100*l).toFixed(0)+'%;background:rgb('+COL.r+')"></i></span>')+'</td>';
}
function renderSites(){
  if(!sites)return;
  const key=SKEY[sortCol], rows=sites.sites.slice().sort((a,b)=>{
    const x=key(a), y=key(b); return (x<y?-1:x>y?1:0)*sortDir||b.b-a.b;});
  $('stb').innerHTML=rows.map(r=>'<tr data-s="'+esc(r.n)+'"'+(r.n===selSite?' class="sel"':'')+'>'+siteRow(r)+'</tr>').join('');
  $('stf').innerHTML='<tr>'+siteRow(Object.assign({n:'Total'},sites.tot))+'</tr>';
  for(const th of document.querySelectorAll('#side th')){
    const b=th.textContent.replace(/ [▲▼]$/,''); th.textContent=b+(th.dataset.c===sortCol?(sortDir>0?' ▲':' ▼'):'');
  }
}
document.querySelector('#side thead').addEventListener('click',ev=>{
  const c=ev.target.closest('th'); if(!c)return;
  if(sortCol===c.dataset.c)sortDir=-sortDir; else{sortCol=c.dataset.c; sortDir=sortCol==='n'?1:-1;}
  renderSites();
});
$('stb').addEventListener('click',ev=>{
  const tr=ev.target.closest('tr'); if(!tr)return;
  selSite=selSite===tr.dataset.s?null:tr.dataset.s; renderSites();
});
async function fetchSide(){
  try{
    if(caps.sites&&!$('side').hidden){sites=await (await fetch('/api/sites')).json(); renderSites();}
    if(caps.cold&&mode==='cold'){coldData=(await (await fetch('/api/cold')).json()).objs; if(!anim)drawBase();}
  }catch(e){}
}
async function pollSites(){
  if(!paused)await fetchSide();
  setTimeout(pollSites,1500);
}

// ---- sondeo ----
async function pollAct(){
  if(!paused){
    try{const j=await (await fetch('/api/activity')).json();
      if(!paused){
        act=j.files; actS=j.S; stats=j.stats; actAt=performance.now()/1000; lim=j.lim||0;
        let s='lecturas '+num(stats.reads)+' ('+fmt(stats.rbytes)+') · escrituras '+num(stats.writes)+' ('+fmt(stats.wbytes)+')';
        if(stats.live!==undefined)s+=' · '+stats.live+(stats.live===1?' objeto vivo (':' objetos vivos (')+fmt(stats.livebytes)+')';
        $('stats').textContent=s;
        if(j.clock){clock=j.clock; showClock();}
        if(j.tv!==undefined&&j.tv!==treeVer)pollTree(true);
        if(hover)$('hov').textContent=hoverTxt=describe(hover,hoverCell);
      }
    }catch(e){}
  }
  setTimeout(pollAct,200);
}
let treeTimer=0, treeBusy=false;
async function pollTree(now){
  if(now&&treeBusy)return;
  clearTimeout(treeTimer); treeBusy=true;
  if(!paused){
    try{const j=await (await fetch('/api/tree?v='+treeVer)).json();
      if(!j.same){tree=j.tree; treeVer=j.v; cfg.S=j.S;
        if(document.activeElement!==$('ss'))$('ss').value=cfg.S;
        layout(true);}
    }catch(e){}
  }
  treeBusy=false; treeTimer=setTimeout(pollTree,1500);
}

// ---- controles ----
$('tau').addEventListener('input',e=>{const v=parseFloat(e.target.value); if(v>0)tau=v;});
$('apply').addEventListener('click',async()=>{
  await fetch('/api/config',{method:'POST',body:JSON.stringify({sector_size:parseInt($('ss').value)})});
  hist=null; coldData=null;
});
$('refresh').addEventListener('click',()=>fetch('/api/refresh',{method:'POST',body:'{}'}));
$('mode').addEventListener('change',e=>{mode=e.target.value; coldData=null; legend(); drawBase(); fetchSide();});
$('ord').addEventListener('change',e=>{order=e.target.value; layout(true);});
$('bsites').addEventListener('click',()=>{
  const s=$('side'); s.hidden=!s.hidden; $('bsites').classList.toggle('on',!s.hidden);
  if(s.hidden)selSite=null; else fetchSide();
});
function setPaused(p){
  if(p===paused)return;
  if(p)pausedDt=sinceSnap(); else actAt=performance.now()/1000-pausedDt;
  paused=p; $('bpause').textContent=p?'Reanudar':'Pausa'; $('bpause').classList.toggle('on',p);
}
$('bpause').addEventListener('click',()=>setPaused(!paused));

// transporte de la reproducción (el reloj vive en el servidor: todas las vistas van a la par)
function transport(o){return fetch('/api/transport',{method:'POST',body:JSON.stringify(o)}).catch(()=>{});}
function showClock(){
  $('tpp').textContent=clock.playing?'⏸':'▶';
  $('tps').max=clock.dur;
  if(!tpDrag)$('tps').value=clock.pos;
  $('tpt').textContent=(tpDrag?parseFloat($('tps').value):clock.pos).toFixed(1)+' / '+clock.dur.toFixed(1)+' s';
  if(document.activeElement!==$('tpv'))$('tpv').value=String(clock.speed);
}
$('tpp').addEventListener('click',()=>transport({playing:!(clock&&clock.playing)}));
$('tp0').addEventListener('click',()=>transport({pos:0}));
$('tpv').addEventListener('change',e=>transport({speed:parseFloat(e.target.value)}));
$('tps').addEventListener('input',e=>{
  tpDrag=true; const t=performance.now();
  if(t-tpSent>80){tpSent=t; transport({pos:parseFloat(e.target.value)});}
  if(clock)showClock();
});
$('tps').addEventListener('change',async e=>{await transport({pos:parseFloat(e.target.value)}); tpDrag=false;});
document.addEventListener('keydown',ev=>{
  if(ev.code!=='Space'||/INPUT|SELECT|BUTTON/.test(ev.target.tagName))return;
  ev.preventDefault();
  if(caps.replay)transport({playing:!(clock&&clock.playing)}); else setPaused(!paused);
});

function legend(){
  const g=k=>'linear-gradient(90deg,rgb('+LOW[k]+'),rgb('+HIGH[k]+'))';
  let h;
  if(mode==='cold') h='<span><span class="sw" style="background:'+COLD+'"></span>nunca tocado</span><span><span class="sw" style="background:'+TILE+';outline:1px solid #555"></span>tocado alguna vez</span>';
  else if(caps.freq) h='<span title="El brillo indica hace cuánto; el color, en qué fracción de las muestras: pálido = rara vez, saturado = siempre"><span class="gr" style="background:'+g('r')+'"></span>lectura</span>'+
    '<span title="El brillo indica hace cuánto; el color, en qué fracción de las muestras: pálido = rara vez, saturado = siempre"><span class="gr" style="background:'+g('w')+'"></span>escritura</span><span style="opacity:.6">rara vez → siempre</span>';
  else h='<span><span class="sw" style="background:rgb('+COL.r+')"></span>lectura</span><span><span class="sw" style="background:rgb('+COL.w+')"></span>escritura</span>';
  if(caps.unobs)h+='<span title="Fuera del cupo de --max-pages: no se muestrea, así que no se sabe si se usa"><span class="sw hat"></span>no observado</span>';
  $('leg').innerHTML=h;
}

function resize(){
  const r=$('wrap').getBoundingClientRect(); W=Math.floor(r.width); H=Math.floor(r.height);
  dpr=window.devicePixelRatio||1; hatch=null;
  for(const c of [cv,base]){c.width=W*dpr; c.height=H*dpr;}
  cv.style.width=W+'px'; cv.style.height=H+'px';
  layout(false);
}
new ResizeObserver(resize).observe($('wrap'));
new ResizeObserver(()=>{
  const r=$('dwrap').getBoundingClientRect(); TW=Math.floor(r.width); TH=Math.floor(r.height);
  tl.width=TW*dpr; tl.height=TH*dpr; tl.style.width=TW+'px'; tl.style.height=TH+'px'; drawTL();
}).observe($('dwrap'));

(async()=>{
  const c=await (await fetch('/api/config')).json();
  cfg.S=c.S; caps=c.caps||{}; tau=c.decay; $('tau').value=c.decay; $('ss').value=c.S; $('src').textContent=c.source;
  if(c.title)document.title=c.title;
  if(c.min_sector){$('ss').min=c.min_sector; $('ss').step=c.min_sector;}
  const lab=new URLSearchParams(location.search).get('label');
  if(lab){$('lab').textContent=lab; $('lab').hidden=false;}
  $('model').hidden=!caps.cold; $('ordl').hidden=!caps.stable; $('bsites').hidden=!caps.sites;
  order=caps.stable?'stable':'size';
  if(caps.replay){for(const id of ['ssl','apply','refresh','bpause'])$(id).hidden=true; $('tp').hidden=false;}
  let b='';
  if(caps.reads===0)b+='<span class="badge" title="Sin page_idle (hace falta root y CONFIG_IDLE_PAGE_TRACKING) no hay forma de ver lecturas: un sector apagado puede estar leyéndose">lecturas no observables</span> ';
  if(caps.writes===0)b+='<span class="badge" title="Este kernel no ofrece soft-dirty: no se ven escrituras">escrituras no observables</span> ';
  if(caps.record)b+='<span class="badge rec" title="'+esc(caps.record)+'">● grabando</span>';
  $('badges').innerHTML=b;
  legend(); resize(); pollTree(); pollAct(); pollSites(); requestAnimationFrame(frame);
})();
</script></body></html>
'''


# --------------------------------------------------------------------------
def parse_size(s):
    s = s.strip().upper()
    mult = {'K': 1024, 'M': 1024 ** 2, 'G': 1024 ** 3}
    if s and s[-1] in mult:
        return int(float(s[:-1]) * mult[s[-1]])
    return int(s)


def main():
    ap = argparse.ArgumentParser(description='FUSE passthrough con visor treemap de accesos por sector')
    ap.add_argument('source', help='directorio real a observar')
    ap.add_argument('mountpoint', help='punto de montaje (directorio vacío, fuera de source)')
    ap.add_argument('--sector-size', default='64K', help='tamaño de sector, p. ej. 4096, 64K, 1M (def. 64K)')
    ap.add_argument('--decay', type=float, default=3.0,
                    help='constante de tiempo τ del desvanecimiento exponencial, en segundos (def. 3)')
    ap.add_argument('--retention', type=float, default=120.0,
                    help='segundos tras los que se descarta un acceso del registro (def. 120)')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--rescan', type=float, default=30.0,
                    help='reescaneo periódico del árbol en segundos, 0 = solo por cambios (def. 30)')
    ap.add_argument('--no-direct-io', action='store_true', help='no usar direct_io (permite page cache y mmap)')
    ap.add_argument('--allow-other', action='store_true')
    args = ap.parse_args()
    if FUSE is None:
        sys.exit('error: falta fusepy (pip install fusepy)')

    source = os.path.abspath(args.source)
    mnt = os.path.abspath(args.mountpoint)
    if not os.path.isdir(source):
        sys.exit(f'error: {source} no es un directorio')
    if mnt == source or mnt.startswith(source + os.sep):
        sys.exit('error: el punto de montaje no puede estar dentro del directorio origen')
    os.makedirs(mnt, exist_ok=True)

    sector = parse_size(args.sector_size)
    if sector < 512:
        sys.exit('error: el sector mínimo es 512 bytes')

    mon = Monitor(sector, args.decay, args.retention)
    scanner = Scanner(source, mon, args.rescan)
    scanner.start()

    srv = ThreadingHTTPServer((args.host, args.port), make_handler(mon, scanner, source))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f'UI: http://{args.host}:{args.port}   (origen {source} -> montaje {mnt})', flush=True)

    opts = {}
    if not args.no_direct_io:
        opts['direct_io'] = True
    if args.allow_other:
        opts['allow_other'] = True
    FUSE(MonFS(source, mon), mnt, foreground=True, **opts)


if __name__ == '__main__':
    main()
