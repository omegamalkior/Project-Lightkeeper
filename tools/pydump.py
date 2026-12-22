# pydump.py PID OUT.json: read-only. Dumps every live Python code object of the running drloader
# process (CPython 3.11.2 layout) to a JSON file: qualname, filename, first line, counts, flags,
# warmup counter, consts, names, local names, the bytecode (co_code_adaptive, as hex) and the
# exception table. The output holds the game's own scripts in compiled form: it belongs in runtime/
# and is never committed. Used by tools/opmap.py to rebuild NetEase's opcode numbering.
import ctypes, ctypes.wintypes as w, json, re, struct, sys
k = ctypes.WinDLL('kernel32', use_last_error=True)
class MBI(ctypes.Structure):
    _fields_ = [('BaseAddress', ctypes.c_void_p), ('AllocationBase', ctypes.c_void_p), ('AllocationProtect', w.DWORD),
                ('PartitionId', w.WORD), ('RegionSize', ctypes.c_size_t), ('State', w.DWORD), ('Protect', w.DWORD), ('Type', w.DWORD)]
k.OpenProcess.restype = w.HANDLE
k.VirtualQueryEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
k.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
pid = int(sys.argv[1]); out = sys.argv[2]
h = k.OpenProcess(0x0410, False, pid)

def rd(a, n):
    b = ctypes.create_string_buffer(n); got = ctypes.c_size_t()
    if not a or not k.ReadProcessMemory(h, ctypes.c_void_p(a), b, n, ctypes.byref(got)) or got.value != n: return None
    return b.raw
def q(a):
    b = rd(a, 8); return struct.unpack('<Q', b)[0] if b else 0
def i32(a):
    b = rd(a, 4); return struct.unpack('<i', b)[0] if b else 0
tpname_cache = {}
def tname(obj):
    if obj < 0x10000: return None
    t = q(obj + 8)
    if not t: return None
    if t not in tpname_cache:
        p = q(t + 24); s = rd(p, 32) if p else None
        tpname_cache[t] = s.split(b'\0')[0].decode('latin-1') if s else None
    return tpname_cache[t]
STR_HDRS = (56, 48, 40)  # NetEase's str header is 56 bytes; see pycode.py
def pystr(obj):
    n = q(obj + 16)
    if n > 1 << 16: return None
    for hdr in STR_HDRS:
        b = rd(obj + hdr, n + 1)
        if b and b[n] == 0 and all(32 <= c < 127 or c in (9, 10, 13) for c in b[:n]):
            return b[:n].decode('latin-1')
    return None
def val(obj, depth=0):
    """A JSON-friendly description of a constant."""
    t = tname(obj)
    if t == 'str':
        s = pystr(obj); return {'str': s} if s is not None else {'str?': q(obj + 16)}
    if t == 'int':
        sz = struct.unpack('<q', rd(obj + 16, 8))[0]
        if abs(sz) <= 3:
            d = rd(obj + 24, 4 * abs(sz)); v = 0
            for i in range(abs(sz)): v |= struct.unpack('<I', d[4*i:4*i+4])[0] << (30 * i)
            return {'int': -v if sz < 0 else v}
        return {'int?': sz}
    if t == 'float': return {'float': struct.unpack('<d', rd(obj + 16, 8))[0]}
    if t == 'NoneType': return {'none': 1}
    if t == 'bool': return {'bool': bool(q(obj + 24))}
    if t == 'ellipsis': return {'ellipsis': 1}
    if t == 'bytes':
        n = q(obj + 16); b = rd(obj + 32, n) if n < 1 << 24 else None  # the largest are data tables (tools/tables.py)
        return {'bytes': b.hex() if b is not None else None}
    if t == 'tuple' and depth < 4:
        n = q(obj + 16)
        return {'tuple': [val(q(obj + 24 + 8 * i), depth + 1) for i in range(min(n, 1000))]}
    if t == 'code': return {'code': f'{obj:x}'}
    return {'type': t}
def tup(p):
    if tname(p) != 'tuple': return None
    n = q(p + 16)
    return [q(p + 24 + 8 * i) for i in range(min(n, 4000))]

regions = []
addr = 0; m = MBI()
while k.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.byref(m), ctypes.sizeof(m)):
    base = m.BaseAddress or 0
    if m.State == 0x1000 and m.Protect & 0xEE and not m.Protect & 0x100 and m.RegionSize < 1 << 30:
        regions.append((base, m.RegionSize))
    addr = base + m.RegionSize

# the code type: a type object whose tp_name points at a C string "code"
names_at = []
for base, size in regions:
    data = rd(base, size)
    if not data: continue
    names_at += [base + mt.start() + 1 for mt in re.finditer(rb'\0code\0', data)]
code_type = None
alt = re.compile(b'|'.join(re.escape(struct.pack('<Q', a)) for a in names_at)) if names_at else None
for base, size in regions if alt else ():
    data = rd(base, size)
    if not data: continue
    for mt in alt.finditer(data):
        if mt.start() % 8: continue
        t = base + mt.start() - 24
        if 0xb0 <= q(t + 32) <= 0x100:  # tp_basicsize of PyCodeObject
            code_type = t; break
    if code_type: break
print(f'code type @ {code_type:x}' if code_type else 'code type not found', file=sys.stderr)
if not code_type: sys.exit(1)

pk = struct.pack('<Q', code_type)
codes = []
for base, size in regions:
    data = rd(base, size)
    if not data: continue
    for mt in re.finditer(re.escape(pk), data):
        if mt.start() % 8 != 0: continue
        o = base + mt.start() - 8
        n = q(o + 16)
        if not 0 < n < 1 << 20: continue
        consts, names, lpn = tup(q(o + 0x18)), tup(q(o + 0x20)), tup(q(o + 0x60))
        if consts is None or names is None or lpn is None: continue
        hdr = rd(o + 0x30, 0x30)
        flags, warm, _es, argc, posonly, kwonly, stack, firstline, nlp, nloc, nplain, ncell, nfree = struct.unpack('<ihhiiiiiiiiii', hdr)
        code = rd(o + 0xb8, 2 * n)
        et = q(o + 0x28)
        etb = rd(et + 32, q(et + 16)) if tname(et) == 'bytes' and q(et + 16) < 1 << 16 else b''
        kinds = q(o + 0x68)
        kb = rd(kinds + 32, q(kinds + 16)) if tname(kinds) == 'bytes' and q(kinds + 16) < 4096 else b''
        codes.append({
            'addr': f'{o:x}', 'qualname': pystr(q(o + 0x80)), 'name': pystr(q(o + 0x78)),
            'filename': pystr(q(o + 0x70)), 'firstlineno': firstline, 'flags': flags, 'warmup': warm,
            'argcount': argc, 'posonly': posonly, 'kwonly': kwonly, 'stacksize': stack,
            'nlocalsplus': nlp, 'nlocals': nloc, 'ncellvars': ncell, 'nfreevars': nfree,
            'consts': [val(c) for c in consts], 'names': [pystr(x) for x in names],
            'localsplusnames': [pystr(x) for x in lpn], 'localspluskinds': kb.hex(),
            'code': code.hex() if code else None, 'exceptiontable': etb.hex() if etb else '',
        })
with open(out, 'w', encoding='utf-8', newline='\n') as f:
    json.dump(codes, f)
print(f'{len(codes)} code objects -> {out}', file=sys.stderr)
