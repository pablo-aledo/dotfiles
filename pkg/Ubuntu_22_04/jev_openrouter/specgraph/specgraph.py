#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ---------------------------------------------------------------------------
# specgraph: relaciona una especificacion Markdown con las funciones que la
# implementan.
#
#   specgraph.py CARPETA_FUNCIONES ESPEC.md TOPICS [-o specgraph.html]
#
# Entradas:
#   CARPETA_FUNCIONES  ficheros "modulo.funcion" cuyo contenido es la funcion
#   ESPEC.md           especificacion del proyecto en texto libre
#   TOPICS             taxonomia: cada linea es un camino de temas separados por
#                      espacios (el mismo fichero topics/topics de jev_classifier)
#
# Pasos:
#   1. Cada funcion se clasifica con Jev (descenso por el arbol, una pregunta por
#      nivel, igual que jev_classifier.zsh) y se le calcula un embedding.
#   2. El Markdown se trocea en bloques de informacion (parrafo, lista, tabla,
#      diagrama, codigo...) y cada bloque se clasifica y se vectoriza igual.
#   3. Todo se guarda en ficheros de texto plano dentro de --cache, con clave md5
#      del contenido: una segunda ejecucion solo pregunta por lo que ha cambiado.
#   4. Se genera una pagina HTML autocontenida (texto | grafo) y se abre.
#
# Delimitadores opcionales dentro del Markdown (ademas de las reglas heuristicas):
#   <!-- bloque -->  ...  <!-- /bloque -->     todo lo de dentro es UN bloque
#   <!-- bloque tabla: Titulo -->  ...          idem, con tipo y titulo
#   <!-- corte -->                               fuerza el fin del bloque en curso
#
# --labels FICHERO fija a mano la clasificacion de lo que se quiera («nombre ->
# camino», el formato de .specgraph/funciones.txt y bloques.txt): sirve para
# corregir a Jev o para trabajar sin el.
#
# La pagina (version 2) tiene tres vistas del resultado (grafo, lista de pares y
# cobertura), admite revision manual de los pares (se exporta y vuelve con
# --verdicts), guarda su estado en la URL, abre cada funcion en el editor
# (--source-root, --editor-url) y dibuja los diagramas Mermaid (--mermaid FICHERO
# incrusta la biblioteca; sin el, se descarga al pedirlo).
#
# Requiere:  export OPENROUTER_API_KEY=...     (no hace falta con --offline)
# Solo usa la biblioteca estandar; si numpy esta instalado se aprovecha.
# ---------------------------------------------------------------------------

import argparse
import array
import base64
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import webbrowser
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed

MARK = '__SPECGRAPH_DATA__'
MARK_MERMAID = '/*__SPECGRAPH_MERMAID__*/'
# de aqui se descarga Mermaid al pedir los diagramas dibujados, si no se ha incrustado con --mermaid
MERMAID_URL = 'https://cdn.jsdelivr.net/npm/mermaid@11.16.1/dist/mermaid.min.js'
MAX_OPTIONS = 255   # limite por pregunta de los clientes oficiales de TypeSafe
DMAX = 2.0          # la distancia coseno vive en [0, 2]; se cuantiza a 16 bits

DIAGRAM_LANGS = {
    'mermaid', 'plantuml', 'puml', 'uml', 'dot', 'graphviz', 'ditaa', 'd2', 'nomnoml',
    'wavedrom', 'blockdiag', 'seqdiag', 'actdiag', 'nwdiag', 'svgbob', 'pikchr', 'tikz',
    'ascii', 'asciiart', 'diagram', 'diagrama',
}


def log(msg):
    sys.stderr.write('specgraph: %s\n' % msg)
    sys.stderr.flush()


def die(msg):
    log(msg)
    sys.exit(1)


def md5(*parts):
    h = hashlib.md5()
    for p in parts:
        h.update(p.encode('utf-8', 'replace'))
        h.update(b'\0')
    return h.hexdigest()


def clip(text, max_bytes):
    raw = text.encode('utf-8', 'replace')
    if len(raw) <= max_bytes:
        return text
    return raw[:max_bytes].decode('utf-8', 'ignore')


class Fatal(Exception):
    """Error de configuracion (clave, modelo, URL): no tiene sentido seguir."""


class ItemError(Exception):
    """Fallo de un elemento concreto: se queda sin resultado y se reintenta en la proxima ejecucion."""


# ---------------------------------------------------------------------------
# Taxonomia: cada linea de TOPICS es un camino, tema = ultima palabra
# ---------------------------------------------------------------------------
class Node:
    __slots__ = ('name', 'children', 'is_tag')

    def __init__(self, name):
        self.name = name
        self.children = {}
        self.is_tag = False


def load_tree(fname):
    root, n = Node(''), 0
    try:
        with open(fname, 'rb') as f:
            raw = f.read()
    except OSError as e:
        die('no se puede leer %s: %s' % (fname, e))
    for line in raw.decode('utf-8', 'replace').splitlines():
        w = line.split()
        if not w:
            continue
        if len(w) > 1:
            w[0] = w[0].lower()   # tolera "Science" frente a "science" en la raiz
        node = root
        for word in w:
            if word not in node.children:
                node.children[word] = Node(word)
            node = node.children[word]
        node.is_tag = True
        n += 1
    if not root.children:
        die('%s esta vacio' % fname)
    return root, n, hashlib.md5(raw).hexdigest()


def check_tree(root):
    """Devuelve (mayor numero de opciones en una pregunta, donde, profundidad maxima)."""
    worst, wpath, depth, stack = 0, '', 0, [(root, [])]
    while stack:
        node, path = stack.pop()
        depth = max(depth, len(path))
        k = len(node.children) + (1 if node.is_tag and path else 0)
        if k > worst:
            worst, wpath = k, ' > '.join(path) or '(raiz)'
        stack.extend((c, path + [name]) for name, c in node.children.items())
    return worst, wpath, depth


# ---------------------------------------------------------------------------
# HTTP con reintentos solo para errores transitorios (limite de peticiones, 5xx, red)
# ---------------------------------------------------------------------------
def post_json(url, key, payload, timeout=90, tries=4):
    body = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(url, data=body, method='POST', headers={
        'Authorization': 'Bearer ' + key,
        'Content-Type': 'application/json',
        'User-Agent': 'specgraph/1.0',
    })
    last = None
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = 'HTTP %d: %s' % (e.code, e.read().decode('utf-8', 'replace')[:500])
            if e.code in (401, 402, 403, 404):
                raise Fatal(last)
            if e.code not in (408, 429, 500, 502, 503, 504):
                raise ItemError(last)
        except ValueError:
            last = 'la respuesta no es JSON valido'
        except OSError as e:           # URLError, TimeoutError, ConnectionError...
            last = str(e)
        if attempt < tries - 1:
            time.sleep(2 ** attempt)
    raise ItemError('sin respuesta tras reintentos (%s)' % last)


# ---------------------------------------------------------------------------
# Clasificadores: devuelven (camino completo en la taxonomia, probabilidad)
# ---------------------------------------------------------------------------
class JevClassifier:
    """Descenso por el arbol con una pregunta 'choice' por nivel (como jev_classifier.zsh)."""

    def __init__(self, root, taxo_md5, model, url, key, instructions, max_bytes):
        self.root, self.model, self.url, self.key = root, model, url, key
        self.max_bytes = max_bytes
        self.base = instructions or \
            'Which topic best describes the main subject of this document? Choose the single best fit.'
        self.ident = md5('jev', model, self.base, taxo_md5, str(max_bytes))

    @staticmethod
    def describe(node, path):
        d = ' > '.join(path)
        kids = list(node.children)
        if kids:
            d += ' (' + ', '.join(kids[:12]) + (', ...' if len(kids) > 12 else '') + ')'
        return d

    def ask(self, text, instructions, criteria):
        resp = post_json(self.url, self.key, {
            'model': self.model,
            'state': text,
            'questions': {'topic': {'type': 'choice', 'instructions': instructions,
                                    'criteria': criteria}},
        })
        try:
            ans = resp['answers']['topic']
            choice = ans['choice']
        except (KeyError, TypeError):
            raise ItemError('respuesta inesperada: %s' % json.dumps(resp)[:300])
        if choice not in criteria:
            raise ItemError('Jev devolvio una opcion que no estaba en la lista: %r' % (choice,))
        p = (ans.get('probabilities') or {}).get(choice)
        if p is None:
            p = ans.get('confidence', 1.0)
        return choice, float(p)

    def classify(self, text):
        text = clip(text, self.max_bytes)
        node, path, total = self.root, [], 1.0
        while node.children:
            options = {name: self.describe(c, path + [name]) for name, c in node.children.items()}
            stop = None
            if path and node.is_tag:
                stop = node.name + ' (general)'
                options[stop] = ('General: %s as a whole, when none of the more specific options fit'
                                 % ' > '.join(path))
            if len(options) == 1:          # un unico camino posible: no hace falta preguntar
                name = next(iter(options))
                node, path = node.children[name], path + [name]
                continue
            instr = self.base
            if path:
                instr += (' The document is already known to belong to: %s. '
                          'Choose the most specific option that fits.' % ' > '.join(path))
            choice, p = self.ask(text, instr, options)
            total *= p
            if choice == stop:
                break
            node, path = node.children[choice], path + [choice]
        return path, total


STOP = set('''de la que el en los del las por con para una uno unos unas como mas pero sus este esta
estos estas entre cuando muy sin sobre tambien hasta hay donde desde todo nos cada the and for with
this that from are was not but all any can has have its into than then you your self def return
import none true false else elif var let const function class end pass int str pub impl mut use
crate async await struct enum match some unwrap clone string vec option super mod expect'''.split())


def tokens(text):
    text = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))
    text = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', text)          # camelCase
    return [t[:6] for t in re.split(r'[^a-z0-9]+', text.lower()) if len(t) > 2 and t not in STOP]


class LexicalClassifier:
    """--offline: elige el camino cuyas palabras aparecen mas en el texto. Solo para pruebas."""

    def __init__(self, root, taxo_md5):
        self.ident = md5('lexico', taxo_md5)
        self.paths, stack = [], [(root, [])]
        while stack:
            node, path = stack.pop()
            if node.is_tag and path:
                self.paths.append((path, [(d + 1, t) for d, w in enumerate(path) for t in tokens(w)]))
            stack.extend((c, path + [name]) for name, c in node.children.items())
        self.paths.sort()

    def classify(self, text):
        tf = {}
        for t in tokens(text):
            tf[t] = tf.get(t, 0) + 1
        best, second, bpath = 0.0, 0.0, []
        for path, toks in self.paths:
            s = sum((1 + math.log(tf[t])) * (1 + 0.5 * d) for d, t in toks if t in tf)
            s /= math.sqrt(len(toks) or 1)
            if s > best:
                best, second, bpath = s, best, path
            elif s > second:
                second = s
        return (bpath, best / (best + second)) if best > 0 else ([], 0.0)


# ---------------------------------------------------------------------------
# Embeddings: devuelven una lista de vectores (uno por texto)
# ---------------------------------------------------------------------------
class ApiEmbedder:
    """Endpoint compatible con OpenAI: POST {model, input: [...]} -> data[i].embedding"""

    def __init__(self, model, url, key, max_bytes):
        self.model, self.url, self.key, self.max_bytes = model, url, key, max_bytes
        self.ident = md5('emb', model, str(max_bytes))

    def embed(self, texts):
        resp = post_json(self.url, self.key, {
            'model': self.model,
            'input': [clip(t, self.max_bytes) for t in texts],
        })
        try:
            data = sorted(resp['data'], key=lambda d: d.get('index', 0))
            vecs = [[float(x) for x in d['embedding']] for d in data]
        except (KeyError, TypeError, ValueError):
            raise ItemError('respuesta inesperada: %s' % json.dumps(resp)[:300])
        if len(vecs) != len(texts):
            raise ItemError('se pidieron %d embeddings y llegaron %d' % (len(texts), len(vecs)))
        return vecs


class LexicalEmbedder:
    """--offline: TF-IDF sobre bolsa de palabras con hashing. Las palabras raras en el
    conjunto (funciones + bloques) pesan mas que las comunes. No es un embedding
    semantico: solo acerca textos que comparten vocabulario."""
    DIM = 4096

    def __init__(self, corpus):
        df = {}
        for text in corpus:
            for t in set(tokens(text)):
                df[t] = df.get(t, 0) + 1
        n = len(corpus)
        self.idf = {t: math.log((n + 1.0) / (c + 1.0)) + 1.0 for t, c in df.items()}
        # el IDF depende del conjunto: si cambia, los vectores se recalculan
        self.ident = md5('emb-tfidf', str(self.DIM), md5(*sorted(corpus)))

    def embed(self, texts):
        out = []
        for text in texts:
            tf = {}
            for t in tokens(text):
                tf[t] = tf.get(t, 0) + 1
            v = [0.0] * self.DIM
            for t, c in tf.items():
                h = zlib.crc32(t.encode())
                v[h % self.DIM] += (1 if (h >> 16) & 1 else -1) * (1 + math.log(c)) * self.idf.get(t, 1.0)
            out.append(v)
        return out


# ---------------------------------------------------------------------------
# Cache en texto plano: una linea por resultado, campos separados por tabulador.
# Se escribe segun llegan los resultados, asi que interrumpir no pierde trabajo.
# ---------------------------------------------------------------------------
class Cache:
    def __init__(self, path, header, nfields):
        self.path, self.data, self.lock = path, {}, threading.Lock()
        tail_ok = True
        if os.path.exists(path):
            with open(path, encoding='utf-8', errors='replace') as f:
                text = f.read()
            tail_ok = not text or text.endswith('\n')
            lines = text.split('\n')
            if not tail_ok:
                lines.pop()           # ultima linea a medio escribir
            for line in lines:
                if not line or line[0] == '#':
                    continue
                p = line.split('\t')
                if len(p) == nfields + 1:
                    self.data[p[0]] = p[1:]
        new = not os.path.exists(path) or os.path.getsize(path) == 0
        self.fh = open(path, 'a', encoding='utf-8')
        if new:
            self.fh.write('# ' + header + '\n')
        elif not tail_ok:
            self.fh.write('\n')
        self.fh.flush()

    def get(self, key):
        return self.data.get(key)

    def put(self, key, *fields):
        fields = [str(x).replace('\t', ' ').replace('\n', ' ') for x in fields]
        with self.lock:
            self.data[key] = fields
            self.fh.write(key + '\t' + '\t'.join(fields) + '\n')
            self.fh.flush()


# ---------------------------------------------------------------------------
# Entradas
# ---------------------------------------------------------------------------
RE_ORIGIN = re.compile(r'^(?://|#)\s*([\w./+-]+\.\w+)\s*$')


def load_functions(folder, warn):
    """Ficheros 'modulo.funcion' (se parte por el primer punto, como en taxograph).

    Devuelve (funciones, raiz del proyecto). Si extract_functions.py dejo su indice
    .origen.tsv en la carpeta, cada funcion sabe de que fichero y linea viene.
    """
    try:
        names = sorted(os.listdir(folder))
    except OSError as e:
        die('no se puede leer la carpeta %s: %s' % (folder, e))
    origin, root = {}, ''
    try:
        with open(os.path.join(folder, '.origen.tsv'), encoding='utf-8') as f:
            for line in f:
                p = line.rstrip('\n').split('\t')
                if p[0] == '#raiz' and len(p) > 1:
                    root = p[1]
                elif len(p) >= 3 and p[2].isdigit():
                    origin[p[0]] = [p[1], int(p[2])]
    except OSError:
        pass
    funcs = []
    for name in names:
        p = os.path.join(folder, name)
        if name.startswith('.') or not os.path.isfile(p):
            continue
        k = name.find('.')
        if k <= 0 or k == len(name) - 1:
            warn('%s: el nombre no es «modulo.funcion»; se ignora' % name)
            continue
        try:
            with open(p, 'rb') as f:
                text = f.read().decode('utf-8', 'replace').strip('\n')
        except OSError as e:
            warn('%s: no se puede leer (%s)' % (name, e))
            continue
        if not text.strip():
            warn('%s: fichero vacio; se ignora' % name)
            continue
        loc = origin.get(name)
        if not loc:                                  # sin indice: la cabecera «// ruta» que deja el extractor
            m = RE_ORIGIN.match(text.split('\n', 1)[0])
            loc = [m.group(1), 0] if m else None
        funcs.append({'m': name[:k], 'f': name[k + 1:], 'name': name, 'src': text, 'loc': loc,
                      'text': name + '\n\n' + text})
    if not funcs:
        die('no hay ningun fichero «modulo.funcion» en %s' % folder)
    return funcs, root


RE_FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
RE_HEAD = re.compile(r'^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$')
RE_RULE = re.compile(r'^ {0,3}([-*_])(?:\s*\1){2,}\s*$')
RE_SETEXT = re.compile(r'^ {0,3}(=+|-+)\s*$')
RE_LIST = re.compile(r'^\s*(?:[-*+]|\d{1,9}[.)])\s+\S')
RE_QUOTE = re.compile(r'^ {0,3}>')
RE_IMG = re.compile(r'^\s*!\[[^\]]*\]\([^)]*\)\s*$')
RE_TDELIM = re.compile(r'^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$')
RE_OPEN = re.compile(r'^\s*<!--\s*(?:bloque|block)\b[ \t]*([\w-]+)?\s*(?::\s*(.*?))?\s*-->\s*$', re.I)
RE_CLOSE = re.compile(r'^\s*<!--\s*/\s*(?:bloque|block)\s*-->\s*$', re.I)
RE_CUT = re.compile(r'^\s*<!--\s*(?:corte|cut)\s*-->\s*$', re.I)
RE_COMMENT = re.compile(r'^\s*<!--.*-->\s*$')


def split_markdown(lines, warn):
    """Trocea el Markdown. Devuelve segmentos {s, e, k, info, ...} con lineas 1..N inclusive.

    info=True  -> bloque de informacion (se clasifica y se vectoriza)
    info=False -> estructura (titulos, reglas, marcas, metadatos): solo se pinta

    Reglas: las vallas ``` y ~~~ son un bloque (diagrama si el lenguaje lo es); una
    fila con | seguida de una fila |---| abre una tabla; las lineas vacias separan
    parrafos, salvo dentro de una lista, que sigue mientras lo siguiente sea otro
    elemento o texto sangrado; los titulos no son bloques, pero dan contexto
    («Section: A > B») a los que tienen debajo; un parrafo de entradilla («...:»)
    se une a la lista, tabla o diagrama que le sigue.
    """
    n, segs, heads, run, i = len(lines), [], [], None, 0

    def add(s, e, k, info=True, **kw):
        seg = dict(s=s + 1, e=e + 1, k=k, info=info, **kw)
        if info:
            if not re.search(r'\w', ' '.join(lines[s:e + 1])):
                seg['info'] = False
            else:
                seg['ctx'] = [t for _, t in heads]
        segs.append(seg)

    def flush(end):
        nonlocal run
        if run:
            s, e = run[0], end - 1
            while e > s and not lines[e].strip():
                e -= 1
            add(s, e, run[1])
            run = None

    def heading(level, title):
        while heads and heads[-1][0] >= level:
            heads.pop()
        heads.append((level, title))

    if n and lines[0].strip() == '---':                 # metadatos YAML iniciales
        for j in range(1, n):
            if lines[j].strip() in ('---', '...'):
                add(0, j, 'meta', False)
                i = j + 1
                break

    while i < n:
        line = lines[i]
        m = RE_OPEN.match(line)
        if m:                                           # bloque explicito
            flush(i)
            j = i + 1
            while j < n and not RE_CLOSE.match(lines[j]):
                j += 1
            add(i, i, 'marca', False)
            s, e = i + 1, j - 1
            while s <= e and not lines[s].strip():
                s += 1
            while e >= s and not lines[e].strip():
                e -= 1
            if s <= e:
                add(s, e, (m.group(1) or 'bloque').lower(), title=m.group(2) or '')
            if j < n:
                add(j, j, 'marca', False)
            else:
                warn('linea %d: «bloque» sin cierre; llega hasta el final del documento' % (i + 1))
            i = j + 1
            continue
        if RE_CLOSE.match(line) or RE_CUT.match(line):
            flush(i)
            add(i, i, 'marca', False)
            if RE_CLOSE.match(line):
                warn('linea %d: cierre de bloque sin apertura' % (i + 1))
            i += 1
            continue
        m = RE_FENCE.match(line)
        if m:                                           # valla de codigo o diagrama
            flush(i)
            fence = m.group(1)
            lang = (m.group(2).strip().split() or [''])[0].strip('{}.').lower()
            close = re.compile(r'^ {0,3}%s{%d,}\s*$' % (re.escape(fence[0]), len(fence)))
            j = i + 1
            while j < n and not close.match(lines[j]):
                j += 1
            e = min(j, n - 1)
            add(i, e, 'diagrama' if lang in DIAGRAM_LANGS else 'codigo', lang=lang)
            i = e + 1
            continue
        if not line.strip():
            if run and run[1] == 'lista':               # una lista sobrevive a las lineas vacias
                j = i + 1
                while j < n and not lines[j].strip():
                    j += 1
                if j < n and (RE_LIST.match(lines[j]) or lines[j].startswith(('  ', '\t'))):
                    i = j
                    continue
            flush(i)
            i += 1
            continue
        m = RE_HEAD.match(line)
        if m:
            flush(i)
            heading(len(m.group(1)), m.group(2))
            add(i, i, 'titulo', False, lv=len(m.group(1)))
            i += 1
            continue
        if run and run[1] == 'parrafo' and RE_SETEXT.match(line):   # titulo subrayado
            s, run = run[0], None
            lv = 1 if '=' in line else 2
            heading(lv, ' '.join(x.strip() for x in lines[s:i]))
            add(s, i, 'titulo', False, lv=lv)
            i += 1
            continue
        if RE_RULE.match(line):
            flush(i)
            add(i, i, 'regla', False)
            i += 1
            continue
        if not run and RE_COMMENT.match(line):
            add(i, i, 'marca', False)
            i += 1
            continue
        if '|' in line and i + 1 < n and '|' in lines[i + 1] and RE_TDELIM.match(lines[i + 1]):
            flush(i)
            j = i + 2
            while j < n and lines[j].strip() and '|' in lines[j]:
                j += 1
            add(i, j - 1, 'tabla')
            i = j
            continue
        if not run:
            run = [i, 'lista' if RE_LIST.match(line) else 'cita' if RE_QUOTE.match(line)
                   else 'figura' if RE_IMG.match(line) else 'parrafo']
        elif run[1] == 'parrafo' and RE_LIST.match(line):
            run[1] = 'lista'                            # «Pasos:» + lista sin linea vacia
        i += 1
    flush(n)

    # Entradilla: un parrafo que acaba en «:» (o una sola linea en negrita) justo antes de
    # una lista, tabla, diagrama o codigo se une a lo que presenta, porque sola no dice nada.
    out = []
    for seg in segs:
        prev = out[-1] if out else None
        if (prev and prev['info'] and seg['info'] and prev['k'] == 'parrafo' and 'title' not in prev
                and seg['k'] in ('lista', 'tabla', 'diagrama', 'codigo', 'figura') and 'title' not in seg
                and not any(x.strip() for x in lines[prev['e']:seg['s'] - 1])):
            last = lines[prev['e'] - 1].strip()
            if last.rstrip('*_ ').endswith(':') or (prev['s'] == prev['e'] and re.match(r'^\*\*[^*]+\*\*$', last)):
                seg['s'] = prev['s']
                out.pop()
        out.append(seg)
    return out


def load_labels(fname, root, warn):
    """Clasificaciones dadas a mano: lineas «nombre -> camino», con el formato de
    funciones.txt y bloques.txt (modulo.funcion, o fichero.md:INICIO-FIN [tipo])."""
    labels = {}
    try:
        with open(fname, encoding='utf-8') as f:
            rows = f.read().splitlines()
    except OSError as e:
        die('no se puede leer %s: %s' % (fname, e))
    for n, line in enumerate(rows, 1):
        line = line.strip()
        if not line or line[0] == '#':
            continue
        left, sep, right = line.partition('->')
        name, path = (left.split() or [''])[0], right.split()
        node = root
        for w in path:
            node = node.children.get(w) if node else None
        if not sep or not name or not path or node is None or not node.is_tag:
            warn('%s, linea %d: camino que no esta en la taxonomia; se ignora: %s' % (fname, n, line[:90]))
            continue
        labels[name] = path
    return labels


def read_markdown(fname):
    try:
        with open(fname, 'rb') as f:
            text = f.read().decode('utf-8', 'replace')
    except OSError as e:
        die('no se puede leer %s: %s' % (fname, e))
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    if not lines:
        die('%s esta vacio' % fname)
    return lines


# ---------------------------------------------------------------------------
# Trabajo con cache
# ---------------------------------------------------------------------------
class Progress:
    def __init__(self, what, total):
        self.what, self.total, self.done, self.t = what, total, 0, 0.0
        self.tty = sys.stderr.isatty()

    def step(self, k=1):
        self.done += k
        now = time.time()
        if self.done >= self.total or now - self.t > (0.2 if self.tty else 10):
            self.t = now
            msg = 'specgraph: %s %d/%d' % (self.what, self.done, self.total)
            sys.stderr.write(('\r' + msg) if self.tty else (msg + '\n'))
            if self.tty and self.done >= self.total:
                sys.stderr.write('\n')
            sys.stderr.flush()


def run_pool(jobs, tasks, what, warn):
    """tasks: lista de (etiqueta, funcion sin argumentos). Aborta con Fatal; el resto de fallos se avisan."""
    if not tasks:
        return
    prog, ok, bad = Progress(what, len(tasks)), 0, 0
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        futs = {ex.submit(fn): label for label, fn in tasks}
        try:
            for fut in as_completed(futs):
                try:
                    fut.result()
                    ok += 1
                except ItemError as e:
                    bad += 1
                    warn('%s: %s' % (futs[fut], e))
                    if not ok and bad >= 8:
                        raise Fatal('fallan todas las peticiones; ultima: %s' % e)
                prog.step()
        except (Fatal, KeyboardInterrupt) as e:
            for f in futs:
                f.cancel()
            sys.stderr.write('\n')
            die('interrumpido (%s). Lo ya calculado queda en la cache.'
                % (e if isinstance(e, Fatal) else 'Ctrl-C'))


def fmt_vec(v):
    return ' '.join('%.6g' % x for x in v)


def normalize(v):
    s = math.sqrt(sum(x * x for x in v))
    return [x / s for x in v] if s > 0 else list(v)


def distance_matrix(bv, fv):
    """Distancia coseno bloque x funcion, cuantizada a uint16 (fila = bloque)."""
    B, F = len(bv), len(fv)
    out = array.array('H')
    scale = 65535.0 / DMAX
    try:
        import numpy as np
        d = 1.0 - np.asarray(bv, dtype=np.float32) @ np.asarray(fv, dtype=np.float32).T
        q = np.rint(np.clip(d, 0.0, DMAX) * scale).astype('<u2')
        out.frombytes(q.tobytes())
        if sys.byteorder == 'big':
            out.byteswap()
        return out
    except ImportError:
        pass
    dot = getattr(math, 'sumprod', None) or (lambda a, b: sum(map(float.__mul__, a, b)))
    prog = Progress('distancias (sin numpy), bloque', B)
    for b in bv:
        out.extend(int(round(min(max(1.0 - dot(b, f), 0.0), DMAX) * scale)) for f in fv)
        prog.step()
    return out


def default_distance(dist, B, F, k=5):
    """Umbral inicial: la mitad de los bloques tienen al menos k funciones dentro."""
    k = min(k, F)
    kth = sorted(sorted(dist[b * F:(b + 1) * F])[k - 1] for b in range(B))
    return kth[len(kth) // 2] * DMAX / 65535.0


# ---------------------------------------------------------------------------
def main():
    env = os.environ
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(
        description='Relaciona una especificacion Markdown con las funciones que la implementan.',
        epilog='Las opciones de Jev y de embeddings tambien se leen del entorno '
               '(JEV_MODEL, JEV_URL, JEV_MIN_CONF, JEV_MAX_BYTES, JEV_INSTRUCTIONS, '
               'EMBED_MODEL, EMBED_URL, EMBED_MAX_BYTES, EMBED_API_KEY).')
    ap.add_argument('funciones', help='carpeta con ficheros modulo.funcion')
    ap.add_argument('spec', help='especificacion en Markdown')
    ap.add_argument('topics', help='taxonomia: un camino de temas por linea')
    ap.add_argument('-o', '--output', default='specgraph.html', help='pagina generada (specgraph.html)')
    ap.add_argument('--cache', default='.specgraph', help='carpeta de la cache en texto plano (.specgraph)')
    ap.add_argument('--template', default=os.path.join(here, 'specgraph_template.html'))
    ap.add_argument('--no-open', action='store_true', help='no abrir la pagina en el navegador')
    ap.add_argument('--blocks', action='store_true',
                    help='solo mostrar como se trocea el Markdown (no llama a ningun servicio)')
    ap.add_argument('--labels', metavar='FICHERO',
                    help='clasificaciones dadas a mano («nombre -> camino», como funciones.txt y bloques.txt); '
                         'lo que aparece aqui no se pregunta al clasificador')
    ap.add_argument('--verdicts', metavar='FICHERO',
                    help='revision manual exportada desde la pagina (ok/no, bloque, funcion): la pagina arranca con ella')
    ap.add_argument('--source-root', metavar='CARPETA',
                    help='raiz del proyecto en disco, para abrir cada funcion en el editor '
                         '(por defecto, la que anoto extract_functions.py)')
    ap.add_argument('--editor-url', default=env.get('SPECGRAPH_EDITOR_URL', 'vscode://file/{path}:{line}'),
                    help='plantilla del enlace al editor (vscode://file/{path}:{line})')
    ap.add_argument('--mermaid', metavar='FICHERO', default=env.get('SPECGRAPH_MERMAID'),
                    help='mermaid.min.js para incrustarlo en la pagina; sin esto se descarga al pedir los diagramas')
    ap.add_argument('--offline', action='store_true',
                    help='clasificador y embeddings lexicos locales, sin red (solo para probar la pagina)')
    ap.add_argument('--jobs', type=int, default=4, help='peticiones simultaneas (4)')
    ap.add_argument('--jev-model', default=env.get('JEV_MODEL', 'typesafe/jev-1.14'))
    ap.add_argument('--jev-url', default=env.get('JEV_URL', 'https://openrouter.ai/api/alpha/decisions'))
    ap.add_argument('--jev-min-confidence', type=float, default=float(env.get('JEV_MIN_CONF', 0)),
                    help='probabilidad minima del camino completo; por debajo queda sin clasificar (0)')
    ap.add_argument('--jev-max-bytes', type=int, default=int(env.get('JEV_MAX_BYTES', 12000)))
    ap.add_argument('--jev-instructions', default=env.get('JEV_INSTRUCTIONS', ''))
    ap.add_argument('--embed-model', default=env.get('EMBED_MODEL', 'openai/text-embedding-3-small'))
    ap.add_argument('--embed-url', default=env.get('EMBED_URL', 'https://openrouter.ai/api/v1/embeddings'))
    ap.add_argument('--embed-max-bytes', type=int, default=int(env.get('EMBED_MAX_BYTES', 12000)))
    ap.add_argument('--embed-batch', type=int, default=64, help='textos por peticion de embeddings (64)')
    ap.add_argument('--distance', type=float, help='distancia coseno inicial de la pagina (automatica)')
    ap.add_argument('--levels', type=int, default=2, help='niveles taxonomicos coincidentes iniciales (2)')
    ap.add_argument('--max-source-bytes', type=int, default=8000,
                    help='bytes de cada funcion que se incluyen en la pagina; 0 = no incluir (8000)')
    a = ap.parse_args()

    warnings = []

    def warn(msg):
        warnings.append(msg)
        log('aviso: ' + msg)

    # ---- entradas
    lines = read_markdown(a.spec)
    segs = split_markdown(lines, warn)
    blocks = [s for s in segs if s['info']]
    if a.blocks:
        for s in blocks:
            head = lines[s['s'] - 1].strip()
            print('%5d-%-5d %-9s %s%s' % (s['s'], s['e'], s['k'],
                                           (' > '.join(s['ctx']) + ' | ') if s['ctx'] else '',
                                           head[:70] + ('...' if len(head) > 70 else '')))
        log('%d lineas, %d bloques de informacion' % (len(lines), len(blocks)))
        return
    if not blocks:
        die('%s no contiene ningun bloque de informacion' % a.spec)
    root, ntopics, taxo_md5 = load_tree(a.topics)
    worst, wpath, depth = check_tree(root)
    if worst > MAX_OPTIONS and not a.offline:
        die('%s tiene %d opciones; el maximo por pregunta es %d' % (wpath, worst, MAX_OPTIONS))
    funcs, source_root = load_functions(a.funciones, warn)
    if a.source_root is not None:
        source_root = a.source_root
    for i, s in enumerate(blocks):
        s['i'] = i
        s['name'] = '%s:%d-%d' % (os.path.basename(a.spec), s['s'], s['e'])
        text = '\n'.join(lines[s['s'] - 1:s['e']])
        if s.get('title'):
            text = s['title'] + '\n\n' + text
        if s['ctx']:
            text = 'Section: ' + ' > '.join(s['ctx']) + '\n\n' + text
        s['text'] = text
    items = funcs + blocks
    log('%d funciones, %d bloques (%d lineas), %d temas en %d niveles'
        % (len(funcs), len(blocks), len(lines), ntopics, depth))

    # ---- servicios
    labels = load_labels(a.labels, root, warn) if a.labels else {}
    nlab = 0
    for it in items:
        if it['name'] in labels:
            it['label'] = labels[it['name']]
            nlab += 1
    if a.offline:
        clf, emb = LexicalClassifier(root, taxo_md5), LexicalEmbedder([it['text'] for it in items])
        jev_name, emb_name = 'lexico local (--offline)', 'TF-IDF lexico local (--offline)'
    else:
        key = env.get('OPENROUTER_API_KEY', '')
        clf = JevClassifier(root, taxo_md5, a.jev_model, a.jev_url, key, a.jev_instructions, a.jev_max_bytes)
        emb = ApiEmbedder(a.embed_model, a.embed_url, env.get('EMBED_API_KEY') or key, a.embed_max_bytes)
        jev_name, emb_name = a.jev_model, a.embed_model

    # ---- cache: clave = md5(servicio y su configuracion, texto)
    os.makedirs(a.cache, exist_ok=True)
    ccls = Cache(os.path.join(a.cache, 'clasificacion.cache.tsv'),
                 'clave(md5 de modelo+instrucciones+taxonomia+texto)\tprobabilidad\tcamino\tnombre', 3)
    cemb = Cache(os.path.join(a.cache, 'embeddings.cache.tsv'),
                 'clave(md5 de modelo+texto)\tnombre\tvector', 2)
    for it in items:
        it['kc'], it['ke'] = md5(clf.ident, it['text']), md5(emb.ident, it['text'])
    todo_c = [it for it in items if 'label' not in it and not ccls.get(it['kc'])]
    todo_e = [it for it in items if not cemb.get(it['ke'])]
    log('pendientes: %d clasificaciones y %d embeddings (el resto esta en %s)'
        % (len(todo_c), len(todo_e), a.cache))
    if (todo_c or todo_e) and not a.offline and not env.get('OPENROUTER_API_KEY'):
        die('falta la variable OPENROUTER_API_KEY')

    def classify(it):
        path, p = clf.classify(it['text'])
        ccls.put(it['kc'], '%.4f' % p, ' '.join(path) or '-', it['name'])

    def embed(batch):
        for it, v in zip(batch, emb.embed([it['text'] for it in batch])):
            cemb.put(it['ke'], it['name'], fmt_vec(v))

    seen, uniq = set(), []                       # textos identicos: una sola peticion
    for it in todo_c:
        if it['kc'] not in seen:
            seen.add(it['kc'])
            uniq.append(it)
    run_pool(a.jobs, [(it['name'], lambda it=it: classify(it)) for it in uniq],
             'clasificando con %s' % jev_name, warn)
    seen, uniq = set(), []
    for it in todo_e:
        if it['ke'] not in seen:
            seen.add(it['ke'])
            uniq.append(it)
    nb = max(1, a.embed_batch)
    batches = [uniq[i:i + nb] for i in range(0, len(uniq), nb)]
    run_pool(a.jobs, [('%s (+%d)' % (b[0]['name'], len(b) - 1), lambda b=b: embed(b)) for b in batches],
             'embeddings con %s, lote' % emb_name, warn)

    # ---- resultados
    dim = None
    for it in items:
        c = ccls.get(it['kc'])
        it['path'], it['p'] = [], 0.0
        if 'label' in it:
            it['path'], it['p'] = it['label'], 1.0
        elif c:
            it['p'] = float(c[0])
            if c[1] != '-' and it['p'] >= a.jev_min_confidence:
                it['path'] = c[1].split()
        e = cemb.get(it['ke'])
        it['vec'] = None
        if e:
            v = [float(x) for x in e[1].split()]
            if dim is None:
                dim = len(v)
            if len(v) == dim:
                it['vec'] = normalize(v)
    for kind, group in (('funciones', funcs), ('bloques', blocks)):
        nc = sum(1 for it in group if not it['path'])
        ne = sum(1 for it in group if it['vec'] is None)
        if nc:
            warn('%d %s sin clasificar' % (nc, kind))
        if ne:
            warn('%d %s sin embedding: no se pueden relacionar por distancia' % (ne, kind))
    if dim is None:
        die('no hay ningun embedding; no se puede generar la pagina')
    zero = [0.0] * dim                           # sin vector: distancia 1 a todo
    dist = distance_matrix([b['vec'] or zero for b in blocks], [f['vec'] or zero for f in funcs])
    B, F = len(blocks), len(funcs)

    # ---- clasificaciones legibles (funciones.txt se puede cargar tal cual en taxograph)
    with open(os.path.join(a.cache, 'funciones.txt'), 'w', encoding='utf-8') as f:
        for it in funcs:
            if it['path']:
                f.write('%s -> %s\n' % (it['name'], ' '.join(it['path'])))
    with open(os.path.join(a.cache, 'bloques.txt'), 'w', encoding='utf-8') as f:
        for it in blocks:
            f.write('%s %s -> %s\n' % (it['name'], it['k'], ' '.join(it['path']) or '-'))

    # ---- pagina
    verdict_rows = []
    if a.verdicts:                                   # ok|no <TAB> bloque <TAB> funcion [<TAB> distancia]
        try:
            with open(a.verdicts, encoding='utf-8') as f:
                for line in f:
                    p = line.rstrip('\n').split('\t')
                    if len(p) >= 3 and p[0] in ('ok', 'no'):
                        verdict_rows.append([p[1], p[2], 1 if p[0] == 'ok' else -1])
        except OSError as e:
            die('no se puede leer %s: %s' % (a.verdicts, e))
    mermaid_js = ''
    if a.mermaid:
        try:
            with open(a.mermaid, encoding='utf-8') as f:
                mermaid_js = f.read().replace('</script', '<\\/script')
        except OSError as e:
            die('no se puede leer %s: %s' % (a.mermaid, e))
    if nlab:
        jev_name = ('%d etiquetas de %s' % (nlab, os.path.basename(a.labels))
                    + ('' if nlab == len(items) else ' + %s' % jev_name))
    note = ''
    if a.offline:
        note = ('Sin red: las distancias son lexicas (TF-IDF), no embeddings semanticos'
                + ('' if nlab == len(items) else ', y el clasificador tambien es lexico')
                + '. Solo orientativas.')
    lo, hi = min(dist) * DMAX / 65535.0, max(dist) * DMAX / 65535.0
    d0 = a.distance if a.distance is not None else default_distance(dist, B, F)
    data = {
        'meta': {
            'spec': os.path.basename(a.spec), 'funcs': a.funciones,
            'topics': os.path.basename(a.topics), 'jev': jev_name, 'emb': emb_name,
            'note': note, 'when': time.strftime('%Y-%m-%d %H:%M'),
            'root': source_root, 'editor': a.editor_url, 'mermaid': MERMAID_URL,
        },
        'lines': lines,
        'segs': [{k: s[k] for k in ('s', 'e', 'k', 'lv', 'i', 'lang') if k in s} for s in segs],
        'blocks': [{'s': b['s'], 'e': b['e'], 'k': b['k'], 'path': b['path'], 'p': round(b['p'], 4),
                    'ctx': b['ctx'], 'title': b.get('title', '')} for b in blocks],
        'funcs': [{'m': f['m'], 'f': f['f'], 'path': f['path'], 'p': round(f['p'], 4), 'loc': f['loc'],
                   'src': clip(f['src'], a.max_source_bytes) if a.max_source_bytes > 0 else '',
                   'cut': a.max_source_bytes > 0 and len(f['src'].encode('utf-8', 'replace')) > a.max_source_bytes}
                  for f in funcs],
        'dist': {'B': B, 'F': F, 'max': DMAX, 'lo': round(lo, 4), 'hi': round(hi, 4),
                 'b64': base64.b64encode(dist.tobytes()).decode('ascii')},
        'defaults': {'distance': round(d0, 3), 'levels': max(1, a.levels), 'depth': depth},
        'verdicts': verdict_rows,
        'warnings': warnings,
    }
    try:
        with open(a.template, encoding='utf-8') as f:
            tpl = f.read()
    except OSError as e:
        die('no se puede leer la plantilla %s: %s' % (a.template, e))
    if tpl.count(MARK) != 1:
        die('la plantilla %s no contiene la marca %s' % (a.template, MARK))
    # "<" escapado para que ningun texto pueda cerrar el <script> que lleva los datos
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    with open(a.output, 'w', encoding='utf-8', errors='replace') as f:
        f.write(tpl.replace(MARK_MERMAID, mermaid_js).replace(MARK, payload))
    log('pagina: %s (%.1f MB) · distancia inicial %.3f (observadas: %.3f a %.3f)'
        % (a.output, os.path.getsize(a.output) / 1e6, d0, lo, hi))
    if not a.no_open:
        webbrowser.open('file://' + os.path.abspath(a.output))


if __name__ == '__main__':
    main()
