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
def make_handler(mon, scanner, source, page=None):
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
            if u.path == '/':
                self._send(page or PAGE, 'text/html; charset=utf-8')
            elif u.path == '/api/config':
                self._send(json.dumps({'S': mon.S, 'decay': mon.decay, 'source': source}))
            elif u.path == '/api/activity':
                self._send(json.dumps(mon.snapshot(), separators=(',', ':')))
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
            if u.path == '/api/config':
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
#bar{display:flex;gap:16px;align-items:center;padding:6px 10px;background:#1d2026;border-bottom:1px solid #000;flex-wrap:wrap}
#bar label{display:flex;gap:6px;align-items:center}
input{width:78px;background:#0f1114;color:#d5d9e2;border:1px solid #333;padding:2px 4px;border-radius:3px}
button{background:#2a3040;color:#d5d9e2;border:1px solid #444;border-radius:3px;padding:3px 9px;cursor:pointer}
button:hover{background:#364055}
.sw{display:inline-block;width:10px;height:10px;margin-right:4px;vertical-align:-1px}
#wrap{flex:1;position:relative;min-height:0}
canvas{position:absolute;left:0;top:0}
#status{display:flex;justify-content:space-between;gap:20px;padding:3px 10px;background:#1d2026;border-top:1px solid #000;white-space:nowrap;overflow:hidden}
#hov{overflow:hidden;text-overflow:ellipsis}
</style></head><body>
<div id="bar">
  <label>Decaimiento τ (s) <input id="tau" type="number" min="0.1" step="0.5" value="3"></label>
  <label>Sector (bytes) <input id="ss" type="number" min="512" step="512" value="65536"></label>
  <button id="apply">Aplicar sector</button>
  <button id="refresh">Reescanear</button>
  <span><span class="sw" style="background:rgb(46,160,255)"></span>lectura
        <span class="sw" style="background:rgb(255,70,50);margin-left:10px"></span>escritura</span>
  <span id="src" style="opacity:.6"></span>
</div>
<div id="wrap"><canvas id="cv"></canvas></div>
<div id="status"><span id="hov"></span><span id="stats"></span></div>
<script>
const $=id=>document.getElementById(id);
const HEAD=15, PAD=1, MINPX=3, MINCELL=4;
const COL={r:'46,160,255', w:'255,70,50'};
let cfg={S:65536}, tau=3, tree=null, treeVer=-1;
let files=[], dirs=[], fileMap=new Map();
let act={}, actAt=0, actS=0, stats={};
let W=0,H=0,dpr=1, hover=null, hoverTxt='';
const cv=$('cv'), ctx=cv.getContext('2d');
const base=document.createElement('canvas'), bctx=base.getContext('2d');

function fmt(n){const u=['B','KB','MB','GB','TB'];let i=0;while(n>=1024&&i<4){n/=1024;i++}return (i?n.toFixed(n<10?2:1):n)+' '+u[i]}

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

function gridFor(f){
  const a0=f.addr||0, nCells=Math.max(1,Math.floor((a0+f.size-1)/cfg.S)-Math.floor(a0/cfg.S)+1);
  const cap=Math.max(1,Math.floor(f.w*f.h/(MINCELL*MINCELL)));
  const g=Math.ceil(nCells/cap), n=Math.ceil(nCells/g);
  const cellpx=Math.max(MINCELL,Math.sqrt(f.w*f.h/n));
  const cols=Math.max(1,Math.min(n,Math.round(f.w/cellpx)));
  const rows=Math.ceil(n/cols);
  return {g,n,cols,rows,cw:f.w/cols,ch:f.h/rows};
}

function layout(){
  files=[]; dirs=[]; fileMap.clear();
  if(tree&&W>0) rootLayout();
  drawBase();
}
function rootLayout(){
  dirs.push({name:'/ - '+fmt(tree.s),x:0,y:0,w:W,h:H,depth:0});
  const cx=PAD, cy=HEAD, cw=W-2*PAD, ch=H-HEAD-PAD;
  squarify(tree.c.slice().sort((a,b)=>b.s-a.s),cx,cy,cw,ch,(k,rx,ry,rw,rh)=>{
    if(k.c){ if(rw>=MINPX*2&&rh>=HEAD+MINPX) place2(k,k.n,rx,ry,rw,rh,1); }
    else if(rw>=1&&rh>=1){
      const f={path:k.n,name:k.n,size:k.s,addr:k.a||0,x:rx,y:ry,w:rw,h:rh}; f.grid=gridFor(f);
      files.push(f); fileMap.set(f.path,f);
    }
  });
}
function place2(node,path,x,y,w,h,depth){
  dirs.push({name:node.n+' - '+fmt(node.s),x,y,w,h,depth});
  const cx=x+PAD, cy=y+HEAD, cw=w-2*PAD, ch=h-HEAD-PAD;
  if(cw<MINPX||ch<MINPX)return;
  squarify(node.c.slice().sort((a,b)=>b.s-a.s),cx,cy,cw,ch,(k,rx,ry,rw,rh)=>{
    const p=path+'/'+k.n;
    if(k.c){ if(rw>=MINPX*2&&rh>=HEAD+MINPX) place2(k,p,rx,ry,rw,rh,depth+1); }
    else if(rw>=1&&rh>=1){
      const f={path:p,name:k.n,size:k.s,addr:k.a||0,x:rx,y:ry,w:rw,h:rh}; f.grid=gridFor(f);
      files.push(f); fileMap.set(p,f);
    }
  });
}

function label(c,text,x,y,maxw,color){
  if(maxw<20)return; c.save(); c.beginPath(); c.rect(x,y-HEAD/2,maxw,HEAD); c.clip();
  c.fillStyle=color; c.fillText(text,x,y); c.restore();
}

function drawBase(){
  bctx.setTransform(dpr,0,0,dpr,0,0);
  bctx.fillStyle='#14161a'; bctx.fillRect(0,0,W,H);
  bctx.font='11px system-ui,sans-serif'; bctx.textBaseline='middle';
  for(const d of dirs){
    bctx.fillStyle=d.depth%2?'#343a46':'#3b4250'; bctx.fillRect(d.x,d.y,d.w,d.h);
    bctx.strokeStyle='#0c0d10'; bctx.strokeRect(d.x+.5,d.y+.5,d.w-1,d.h-1);
    label(bctx,d.name,d.x+3,d.y+HEAD/2,d.w-6,'#c9d1e0');
  }
  for(const f of files){
    const g=f.grid;
    bctx.fillStyle='#232832'; bctx.fillRect(f.x,f.y,f.w,f.h);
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
    if(f.w>60&&f.h>18) label(bctx,f.name,f.x+3,f.y+9,f.w-6,'rgba(160,170,190,.75)');
  }
}

function frame(){
  ctx.setTransform(1,0,0,1,0,0); ctx.clearRect(0,0,cv.width,cv.height); ctx.drawImage(base,0,0);
  ctx.setTransform(dpr,0,0,dpr,0,0);
  const dt=performance.now()/1000-actAt;
  if(actS===cfg.S){
    for(const k of ['r','w']){
      for(const p in act){
        const a=act[p][k], f=fileMap.get(p); if(!a||!f)continue; const g=f.grid;
        for(let i=0;i<a.length;i+=2){
          const v=Math.exp(-(a[i+1]+dt)/tau); if(v<0.02)continue;
          const grp=Math.floor(a[i]/g.g), col=grp%g.cols, row=(grp-col)/g.cols; if(row>=g.rows)continue;
          ctx.fillStyle='rgba('+COL[k]+','+v.toFixed(3)+')';
          ctx.fillRect(f.x+col*g.cw,f.y+row*g.ch,g.cw,g.ch);
        }
      }
    }
  }
  if(hover){ctx.strokeStyle='#fff'; ctx.lineWidth=1; ctx.strokeRect(hover.x+.5,hover.y+.5,hover.w-1,hover.h-1);}
  requestAnimationFrame(frame);
}

cv.addEventListener('mousemove',ev=>{
  const r=cv.getBoundingClientRect(), x=ev.clientX-r.left, y=ev.clientY-r.top;
  hover=null; hoverTxt='';
  for(let i=files.length-1;i>=0;i--){
    const f=files[i];
    if(x>=f.x&&x<f.x+f.w&&y>=f.y&&y<f.y+f.h){
      hover=f; const g=f.grid;
      const col=Math.min(g.cols-1,Math.floor((x-f.x)/g.cw)), row=Math.min(g.rows-1,Math.floor((y-f.y)/g.ch));
      const s0=(row*g.cols+col)*g.g, s1=s0+g.g-1;
      const a0=f.addr||0, off=Math.max(0,(Math.floor(a0/cfg.S)+s0)*cfg.S-a0);
      hoverTxt='/'+f.path+' · '+fmt(f.size)+(a0?' · 0x'+a0.toString(16):'')+' · sector '+(g.g>1?s0+'–'+s1:s0)+' (offset '+off+')';
      break;
    }
  }
  $('hov').textContent=hoverTxt;
});
cv.addEventListener('mouseleave',()=>{hover=null;$('hov').textContent='';});

async function pollAct(){
  try{const j=await (await fetch('/api/activity')).json();
    act=j.files; actS=j.S; stats=j.stats; actAt=performance.now()/1000;
    $('stats').textContent='lecturas '+stats.reads+' ('+fmt(stats.rbytes)+') · escrituras '+stats.writes+' ('+fmt(stats.wbytes)+')';
  }catch(e){}
  setTimeout(pollAct,200);
}
async function pollTree(){
  try{const j=await (await fetch('/api/tree?v='+treeVer)).json();
    if(!j.same){tree=j.tree; treeVer=j.v; cfg.S=j.S;
      if(document.activeElement!==$('ss'))$('ss').value=cfg.S;
      layout();}
  }catch(e){}
  setTimeout(pollTree,1500);
}

$('tau').addEventListener('input',e=>{const v=parseFloat(e.target.value); if(v>0)tau=v;});
$('apply').addEventListener('click',async()=>{
  await fetch('/api/config',{method:'POST',body:JSON.stringify({sector_size:parseInt($('ss').value)})});
});
$('refresh').addEventListener('click',()=>fetch('/api/refresh',{method:'POST',body:'{}'}));

function resize(){
  const r=$('wrap').getBoundingClientRect(); W=Math.floor(r.width); H=Math.floor(r.height);
  dpr=window.devicePixelRatio||1;
  for(const c of [cv,base]){c.width=W*dpr; c.height=H*dpr;}
  cv.style.width=W+'px'; cv.style.height=H+'px';
  layout();
}
new ResizeObserver(resize).observe($('wrap'));

(async()=>{
  const c=await (await fetch('/api/config')).json();
  cfg.S=c.S; tau=c.decay; $('tau').value=c.decay; $('ss').value=c.S; $('src').textContent=c.source;
  resize(); pollTree(); pollAct(); requestAnimationFrame(frame);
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
