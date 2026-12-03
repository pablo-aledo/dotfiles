#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ---------------------------------------------------------------------------
# extract_functions: saca las funciones de un proyecto (Rust y shell) a ficheros
# "modulo.funcion", que es la entrada que espera specgraph.py.
#
#   extract_functions.py RAIZ_DEL_PROYECTO CARPETA_SALIDA [--modules stem|dir_stem]
#
# modulo  = nombre del fichero sin extension (kms/handler.rs -> "handler").
# funcion = ambito + nombre: "Handler.read_config", "tests.read_config_denied".
#           Si varios ficheros comparten nombre (handler.rs en siete carpetas),
#           la funcion lleva delante la carpeta: "handler.kms.Handler.read_config".
#           Con --modules dir_stem la carpeta pasa al modulo: "kms_handler.Handler.read_config".
#
# Cada fichero lleva una cabecera de comentario con la ruta de origen y el
# bloque (impl, trait, mod) al que pertenece la funcion, y despues la funcion
# con sus comentarios de documentacion y atributos.
#
# En la carpeta de salida queda ademas el indice oculto .origen.tsv (fichero y
# linea de cada funcion, y la raiz del proyecto), que specgraph.py usa para
# abrir cada funcion en el editor.
#
# Rust: funciones libres, metodos de impl y de trait (tambien las declaraciones
# sin cuerpo, como las de los proxies zbus) y las de los `mod` en linea (tests).
# Shell: funciones con nombre.
# ---------------------------------------------------------------------------

import argparse
import bisect
import hashlib
import os
import re
import sys
import textwrap

SKIP_DIRS = {'.git', 'target', 'node_modules', '.pytest_cache', '__pycache__'}


def mask_rust(src):
    """Copia de src con comentarios y literales en blanco (misma longitud y mismos saltos de linea)."""
    out, i, n = list(src), 0, len(src)

    def blank(a, b):
        for k in range(a, b):
            if out[k] != '\n':
                out[k] = ' '

    while i < n:
        c = src[i]
        if src.startswith('//', i):
            j = src.find('\n', i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif src.startswith('/*', i):
            depth, j = 1, i + 2
            while j < n and depth:
                if src.startswith('/*', j):
                    depth, j = depth + 1, j + 2
                elif src.startswith('*/', j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            blank(i, j)
            i = j
        elif c == '"' or (c in 'rb' and re.match(r'(?:b?r#*"|b")', src[i:i + 8]) and not (i and (src[i - 1].isalnum() or src[i - 1] == '_'))):
            m = re.match(r'b?r(#*)"', src[i:])
            if m:                                   # cadena cruda r#"..."#
                end = src.find('"' + m.group(1), i + m.end())
                j = n if end < 0 else end + 1 + len(m.group(1))
            else:
                j = i + (2 if c == 'b' else 1)
                while j < n and src[j] != '"':
                    j += 2 if src[j] == '\\' else 1
                j += 1
            blank(i + 1, j - 1)
            i = j
        elif c == "'":
            m = re.match(r"'(?:\\.[^']*|[^'\\])'", src[i:])   # caracter; si no, es un lifetime
            if m:
                blank(i + 1, i + m.end() - 1)
                i += m.end()
            else:
                i += 1
        else:
            i += 1
    return ''.join(out)


def match_brace(masked, i):
    """Indice de la llave que cierra la abierta en i."""
    depth = 0
    for j in range(i, len(masked)):
        if masked[j] == '{':
            depth += 1
        elif masked[j] == '}':
            depth -= 1
            if depth == 0:
                return j
    return len(masked) - 1


def strip_generics(s):
    out, depth = [], 0
    for ch in s:
        if ch == '<':
            depth += 1
        elif ch == '>':
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    return ''.join(out)


def scope_of(header):
    """(nombre para la ruta de la funcion, variante para deshacer empates) de un impl / trait / mod."""
    h = ' '.join(header.split())
    m = re.search(r'\b(impl|trait|mod)\b(.*)$', h)
    if not m:
        return None
    kind, rest = m.group(1), m.group(2).strip()
    if kind in ('trait', 'mod'):
        return re.match(r'\w+', rest).group(0), ''
    if rest.startswith('<'):                         # impl<A: Authorizer> ...
        depth = 0
        for k, ch in enumerate(rest):
            depth += (ch == '<') - (ch == '>')
            if depth == 0:
                rest = rest[k + 1:].strip()
                break
    rest = re.split(r'\bwhere\b', rest)[0].strip()
    trait, depth, k = '', 0, 0
    while k < len(rest):                             # " for " fuera de <...>
        depth += (rest[k] == '<') - (rest[k] == '>')
        if depth == 0 and rest.startswith(' for ', k):
            trait, rest = rest[:k].strip(), rest[k + 5:].strip()
            break
        k += 1
    name = strip_generics(rest).strip().lstrip('&').split('::')[-1].strip() or 'impl'
    return name, re.sub(r'\W+', '_', trait).strip('_')


def leading_lines(lines, k):
    """Sube desde la linea k (la del fn) por atributos y comentarios pegados a ella."""
    j = k
    while j > 0:
        s = lines[j - 1].strip()
        if s.startswith(('///', '//', '#[', '#![')):
            j -= 1
        elif s.endswith(']') and not s.startswith('#'):          # final de un atributo de varias lineas
            t = j - 1
            while t > 0 and j - t < 20 and not lines[t].strip().startswith('#['):
                t -= 1
            if lines[t].strip().startswith('#['):
                j = t
            else:
                break
        else:
            break
    return j


def rust_functions(src):
    """Lista de (ruta de ambito, variante, cabeceras de ambito, texto)."""
    masked, lines = mask_rust(src), src.split('\n')
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln) + 1)
    line_of = lambda pos: bisect.bisect_right(starts, pos) - 1
    found = []

    def walk(a, b, scopes):
        i = a
        tok = re.compile(r'\bfn\s+([A-Za-z_]\w*)|\b(?:impl|trait|mod)\b|[{]')
        while i < b:
            m = tok.search(masked, i, b)
            if not m:
                return
            if m.group(1):                               # fn nombre ... { cuerpo } | ;
                depth, j = 0, m.end()
                while j < b:
                    ch = masked[j]
                    if ch in '([':
                        depth += 1
                    elif ch in ')]':
                        depth -= 1
                    elif depth == 0 and ch in '{;':
                        break
                    j += 1
                end = match_brace(masked, j) if j < b and masked[j] == '{' else j
                k = line_of(m.start())
                first = leading_lines(lines, k)
                text = '\n'.join(lines[first:line_of(end) + 1])
                found.append((scopes, m.group(1), textwrap.dedent(text).strip('\n'), k + 1))
                i = end + 1
            elif m.group(0) == '{':                      # bloque que no interesa (struct, enum, const...)
                i = match_brace(masked, m.start()) + 1
            else:                                        # impl / trait / mod
                j = m.end()
                while j < b and masked[j] not in '{;':
                    j += 1
                if j >= b or masked[j] == ';':           # "mod x;" o "impl Trait" en una firma
                    i = j + 1
                    continue
                sc = scope_of(src[m.start():j])
                end = match_brace(masked, j)
                if sc:
                    k = line_of(m.start())                # atributos del bloque, p. ej. #[interface(name = ...)]
                    attrs = [x.strip() for x in lines[leading_lines(lines, k):k] if not x.strip().startswith('//')]
                    head = ' '.join(' '.join(attrs + [src[m.start():j]]).split())
                    walk(j + 1, end, scopes + [(sc[0], sc[1], head)])
                i = end + 1

    walk(0, len(masked), [])

    # funciones generadas por macro: macro_rules! m { ($name:ident, ...) => { fn $name() {...} } } y m!(nombre, ...)
    for m in re.finditer(r'\bmacro_rules!\s*(\w+)\s*\{', masked):
        end = match_brace(masked, m.end() - 1)
        body = masked[m.end():end]
        g = re.search(r'\bfn\s+\$(\w+)', body)
        pat = re.search(r'\(([^)]*)\)\s*=>', body)
        if not g or not pat:
            continue
        params = [x.strip() for x in pat.group(1).split(',')]
        idx = next((k for k, x in enumerate(params) if x.startswith('$' + g.group(1) + ':')), None)
        if idx is None:
            continue
        macro_text = '\n'.join(lines[line_of(m.start()):line_of(end) + 1])
        for inv in re.finditer(r'\b%s!\s*\(' % re.escape(m.group(1)), masked):
            if m.start() <= inv.start() <= end:
                continue
            depth, j = 1, inv.end()
            while j < len(masked) and depth:
                depth += (masked[j] == '(') - (masked[j] == ')')
                j += 1
            args, depth, a0 = [], 0, inv.end()
            for k in range(inv.end(), j - 1):
                depth += (masked[k] in '([{') - (masked[k] in ')]}')
                if masked[k] == ',' and depth == 0:
                    args.append(src[a0:k])
                    a0 = k + 1
            args.append(src[a0:j - 1])
            if idx < len(args) and re.match(r'\s*\w+\s*$', args[idx]):
                call = '\n'.join(lines[line_of(inv.start()):line_of(j) + 1])
                found.append(([], args[idx].strip(), call + '\n\n// generated by:\n' + macro_text, line_of(inv.start()) + 1))
    return found


RE_SH_FN = re.compile(r'^(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\s*\)\s*\{?\s*$|^function\s+([A-Za-z_][\w-]*)\s*\{?\s*$')


def shell_functions(src):
    lines, out, i = src.split('\n'), [], 0
    while i < len(lines):
        m = RE_SH_FN.match(lines[i])
        if not m:
            i += 1
            continue
        j = i
        while j < len(lines) and lines[j].rstrip() != '}':
            j += 1
        first = i
        while first > 0 and lines[first - 1].lstrip().startswith('#') and not lines[first - 1].startswith('#!'):
            first -= 1
        out.append(([], m.group(1) or m.group(2), '\n'.join(lines[first:j + 1]), i + 1))
        i = j + 1
    return out


def main():
    ap = argparse.ArgumentParser(description='Extrae las funciones de un proyecto a ficheros modulo.funcion.')
    ap.add_argument('raiz')
    ap.add_argument('salida')
    ap.add_argument('--modules', choices=('stem', 'dir_stem'), default='stem',
                    help='stem: modulo = nombre del fichero; dir_stem: carpeta_fichero cuando el nombre se repite')
    a = ap.parse_args()

    files, seen = [], {}
    for base, dirs, names in os.walk(a.raiz):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            if not name.endswith(('.rs', '.sh')):
                continue
            path = os.path.join(base, name)
            with open(path, encoding='utf-8', errors='replace') as f:
                src = f.read()
            fns = rust_functions(src) if name.endswith('.rs') else shell_functions(src)
            if not fns:
                continue
            digest = hashlib.md5(src.encode()).hexdigest()
            if digest in seen:                           # copia identica de otro fichero
                sys.stderr.write('extract_functions: %s es una copia de %s; se ignora\n'
                                 % (os.path.relpath(path, a.raiz), seen[digest]))
                continue
            seen[digest] = os.path.relpath(path, a.raiz)
            files.append((os.path.relpath(path, a.raiz), fns))

    stems = {}
    for rel, _ in files:
        stems.setdefault(os.path.splitext(os.path.basename(rel))[0], []).append(rel)

    os.makedirs(a.salida, exist_ok=True)
    written, total, origin = {}, 0, []
    for rel, fns in files:
        stem = os.path.splitext(os.path.basename(rel))[0]
        parent = os.path.basename(os.path.dirname(rel))
        shared = len(stems[stem]) > 1
        comment = '//' if rel.endswith('.rs') else '#'
        names = {}
        for scopes, fn, text, line in fns:               # nombre dentro del fichero
            names.setdefault('.'.join([s[0] for s in scopes] + [fn]), []).append((scopes, fn, text, line))
        for qual, group in names.items():
            for idx, (scopes, fn, text, line) in enumerate(group):
                q = qual
                if len(group) > 1:                       # mismo tipo y nombre: se distingue por el trait
                    variant = next((s[1] for s in reversed(scopes) if s[1]), '') or str(idx + 1)
                    q = '.'.join([s[0] for s in scopes] + ['%s@%s' % (fn, variant)])
                if shared and a.modules == 'stem':
                    module, func = stem, parent + '.' + q
                elif shared:
                    module, func = parent + '_' + stem, q
                else:
                    module, func = stem, q
                fname = module + '.' + func
                if fname in written:
                    sys.exit('extract_functions: nombre repetido %s (%s y %s)' % (fname, rel, written[fname]))
                written[fname] = rel
                origin.append('%s\t%s\t%d' % (fname, rel.replace(os.sep, '/'), line))
                head = [comment + ' ' + rel] + [comment + ' ' + s[2] for s in scopes]
                with open(os.path.join(a.salida, fname), 'w', encoding='utf-8') as f:
                    f.write('\n'.join(head) + '\n' + text + '\n')
                total += 1
    # indice oculto: de que fichero y linea sale cada funcion (specgraph.py lo usa para abrirla en el editor)
    with open(os.path.join(a.salida, '.origen.tsv'), 'w', encoding='utf-8') as f:
        f.write('#raiz\t%s\n' % os.path.abspath(a.raiz).replace(os.sep, '/'))
        f.write('\n'.join(origin) + '\n')
    sys.stderr.write('extract_functions: %d funciones de %d ficheros en %s\n' % (total, len(files), a.salida))


if __name__ == '__main__':
    main()
