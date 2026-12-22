# opmap.py DUMP.json LIBGAME.so OUT.json --py311 PATH: rebuilds the game's opcode numbering.
# Read-only; run with the tools venv (pyelftools). PATH is any CPython 3.11 interpreter (the game
# embeds 3.11.2; every 3.11.x compiles the same bytecode for the same source).
#
# NetEase's interpreter uses its own opcode numbers. How the table is rebuilt:
#  1. Alignment. The game's frozen standard library (importlib, os, codecs, encodings, ...) and the
#     Lib/*.py modules it loads are CPython's own sources. Compiling the same files with CPython
#     3.11 gives the same instruction stream with the standard numbers; pairing the two position by
#     position (only code objects not yet specialised, co_warmup < 0, whose length, arguments and
#     cache slots all agree) gives game opcode -> standard opcode. ~4000 functions, no conflicts.
#  2. The interpreter's own tables in libGame.so: _PyOpcode_Caches (cache entries per opcode) and,
#     right after it, _PyOpcode_Deopt (specialised opcode -> its base opcode). Found as the 256-byte
#     arrays that agree with step 1. Deopt lists the base opcodes and the specialised families.
#  3. The opcodes the standard library never uses (match statements, async for, except*, ...) are
#     named from their handlers in _PyEval_EvalFrameDefault: the computed-goto table
#     (opcode_targets, 256 relocated pointers into the interpreter) gives each handler, and the
#     handlers were identified by what they do (strings they use, the type flag they test, the
#     frame/code fields they touch). HANDLERS below lists them by their distance from the label for
#     unknown opcodes; the numbers themselves are always read from the user's binary.
# The result is derived from the user's copy of the game: it stays in runtime/, like the dump.
import collections, json, os, subprocess, sys
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection

args = [a for a in sys.argv[1:] if not a.startswith('--')]
dump, lib, out = args[:3]
py311 = sys.argv[sys.argv.index('--py311') + 1]

# Distance of the handler from the label for unknown opcodes, which follows all of them -> opcode, with the evidence.
# Clients 1.3.61482375 and 1.4.64158322 have the same interpreter at different addresses.
HANDLERS = {
    0x88e4: 'SETUP_ANNOTATIONS',  # frame f_locals, item "__annotations__", creates a dict
    0x4d76: 'MATCH_SEQUENCE',     # test tp_flags & Py_TPFLAGS_SEQUENCE (0x20)
    0x6b5d: 'CHECK_EG_MATCH',     # issubclass checks of the except* type, exception group match
    0x4d0f: 'GET_LEN',            # PyObject_Size + PyLong_FromSsize_t
    0x4ddd: 'MATCH_MAPPING',      # test tp_flags & Py_TPFLAGS_MAPPING (0x40)
    0x52c8: 'MATCH_KEYS',         # match_keys(): "%.200s is not a mapping"
    0xb1ac: 'GET_ANEXT',          # "'async for' requires an iterator with __anext__ method"
    0xb2d6: 'GET_AITER',          # "'async for' requires an object with __aiter__ method"
    0xa634: 'END_ASYNC_FOR',      # PyErr_GivenExceptionMatches(exc, StopAsyncIteration)
    0xa6ec: 'PREP_RERAISE_STAR',  # _PyExc_PrepReraiseStar (exceptions.c)
    0xb97a: 'PRINT_EXPR',         # "lost sys.displayhook"
    0x939d: 'DELETE_DEREF',       # cell = localsplus[oparg]; cell->ob_ref = NULL
    0x9307: 'LOAD_CLASSDEREF',    # name = co_localsplusnames[oparg], looked up in f_locals
    0x9b91: 'DELETE_GLOBAL',      # PyDict_DelItem(globals, name)
    0x8c3e: 'SET_UPDATE',         # _PySet_Update (setobject.c)
    0x5252: 'MATCH_CLASS',        # "called match pattern must be a type"
}

# --- 1. alignment (the compiling runs in CPython 3.11) ---
REF = r'''
import json, os, sys, opcode
lib = os.path.dirname(os.__file__); out = {}
def walk(co):
    yield co
    for c in co.co_consts:
        if hasattr(c, 'co_code'): yield from walk(c)
for path in json.load(sys.stdin):
    try: ref = compile(open(os.path.join(lib, path), encoding='utf-8').read(), path, 'exec')
    except Exception: continue
    out[path] = [[co.co_qualname, co.co_firstlineno, co.co_code.hex()] for co in walk(ref)]
json.dump({'opmap': opcode.opmap, 'caches': opcode._inline_cache_entries, 'version': sys.version, 'files': out}, sys.stdout)
'''
LIBDIR = subprocess.run([py311, '-I', '-c', 'import os;print(os.path.dirname(os.__file__))'], capture_output=True, text=True, check=True).stdout.strip()
def source_path(fn):
    if not fn: return None
    if fn.startswith('<frozen ') and fn.endswith('>'):
        mod = fn[8:-1].replace('.', '/')
        for p in (mod + '.py', mod + '/__init__.py'):
            if os.path.exists(os.path.join(LIBDIR, p)): return p
        return None
    if fn.startswith('Lib/'): fn = fn[4:]
    return fn if fn.endswith('.py') and os.path.exists(os.path.join(LIBDIR, fn)) else None

C = json.load(open(dump, encoding='utf-8'))
by_file = collections.defaultdict(list)
for c in C:
    p = source_path(c['filename'])
    if p and c['code'] and c['warmup'] < 0: by_file[p].append(c)
R = json.loads(subprocess.run([py311, '-I', '-c', REF], input=json.dumps(sorted(by_file)), capture_output=True, text=True, check=True).stdout)
OPMAP, CACHES = R['opmap'], R['caches']
OPNAME = {v: k for k, v in OPMAP.items()}

votes = collections.defaultdict(collections.Counter)
used = skipped = 0
for path, games in by_file.items():
    refs = collections.defaultdict(list)
    for qn, fl, hx in R['files'].get(path, []): refs[qn].append((fl, bytes.fromhex(hx)))
    for g in games:
        gb = bytes.fromhex(g['code'])
        cands = [r for r in refs.get(g['qualname'], []) if len(r[1]) == len(gb)]
        if not cands: continue
        rb = min(cands, key=lambda r: abs(r[0] - g['firstlineno']))[1]
        pairs, ok, i = [], True, 0
        while i < len(rb):
            op, arg = rb[i], rb[i + 1]
            n = CACHES[op]
            if gb[i + 1] != arg or gb[i + 2:i + 2 + 2 * n] != bytes(2 * n): ok = False; break
            pairs.append((gb[i], op)); i += 2 + 2 * n
        if not ok: skipped += 1; continue
        used += 1
        for go, ro in pairs: votes[go][ro] += 1
table = {}
for go, cnt in votes.items():
    if len(cnt) > 1: sys.exit(f'conflict for game opcode {go:#04x}: {dict(cnt)}')
    table[go] = cnt.most_common(1)[0][0]
print(f'{used} code objects aligned ({skipped} skipped): {len(table)} opcodes', file=sys.stderr)

# --- 2. _PyOpcode_Caches / _PyOpcode_Deopt in libGame.so ---
d = open(lib, 'rb').read()
caches_at = None
run = next(g for g in sorted(table) if all(g + k in table for k in range(4)))
pat = bytes(CACHES[table[run + k]] for k in range(4))
pos = d.find(pat)
while pos >= 0:
    base = pos - run
    if base >= 0 and all(d[base + g] == CACHES[s] for g, s in table.items()) and all(d[base + 256 + g] == g for g in table):
        caches_at = base; break
    pos = d.find(pat, pos + 1)
if caches_at is None: sys.exit('_PyOpcode_Caches/_PyOpcode_Deopt not found')
gcaches, deopt = d[caches_at:caches_at + 256], d[caches_at + 256:caches_at + 512]
print(f'_PyOpcode_Caches at file offset {caches_at:#x}, _PyOpcode_Deopt at {caches_at + 256:#x}', file=sys.stderr)

# --- 3. opcode_targets: 256 relocated pointers; the most common one is the unknown-opcode label ---
with open(lib, 'rb') as f:
    elf = ELFFile(f)
    rel = {}
    for sec in elf.iter_sections():
        if isinstance(sec, RelocationSection):
            for r in sec.iter_relocations():
                if r['r_info_type'] == 8: rel[r['r_offset']] = r['r_addend']  # R_X86_64_RELATIVE
targets = None
for off in sorted(rel):
    if all(off + 8 * k in rel for k in (1, 64, 128, 255)):
        v = [rel.get(off + 8 * k) for k in range(256)]
        if None in v or max(v) - min(v) > 0x40000: continue
        unk = collections.Counter(v).most_common(1)[0][0]
        if all((v[g] == unk) == (deopt[g] == 0) for g in range(1, 255)):
            targets = v; print(f'opcode_targets at {off:#x}', file=sys.stderr); break
if targets is None: sys.exit('opcode_targets not found')
for g in range(256):
    if deopt[g] == g and g not in table and unk - targets[g] in HANDLERS:
        table[g] = OPMAP[HANDLERS[unk - targets[g]]]

base_ops = [g for g in range(256) if deopt[g] == g]
missing = [g for g in base_ops if g not in table and g != 0]
if missing: print('base opcodes still unnamed:', [f'{g:#04x} handler {targets[g]:#x} (distance {unk - targets[g]:#x})' for g in missing], file=sys.stderr)
names = {}
for g in range(256):
    b = deopt[g]
    if g == 0: names[g] = 'CACHE'
    elif b in table: names[g] = OPNAME[table[b]] if b == g else OPNAME[table[b]] + '*'  # * = specialised form
names[255] = 'DO_TRACING'
with open(out, 'w', encoding='utf-8', newline='\n') as f:
    json.dump({'python': '3.11', 'opnames': {f'{g:#04x}': n for g, n in sorted(names.items())},
               'base': {f'{g:#04x}': f'{deopt[g]:#04x}' for g in range(256) if deopt[g] or g == 0},
               'caches': {f'{g:#04x}': gcaches[g] for g in range(256) if gcaches[g]}}, f, indent=0)
print(f'{len([g for g in base_ops if g in table or g == 0])}/{len(base_ops)} base opcodes named -> {out}', file=sys.stderr)
