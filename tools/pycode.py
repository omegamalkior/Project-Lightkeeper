# pycode.py PID qualname[|qualname...] [--uses]: read-only. Finds the live Python code objects whose
# co_qualname is the given text in the running drloader process and prints their co_consts and
# co_names tuples (strings, numbers, nested code). No decompiling: just what the code refers to.
# With --uses, finds instead the code objects whose co_names/co_consts tuple holds the text (the
# functions that call or mention a name). --raw also hexdumps each code object. With --dict, prints the live dicts that have the text as a
# key (their str-keyed entries: key -> value).
import ctypes, ctypes.wintypes as w, re, struct, sys
k = ctypes.WinDLL('kernel32', use_last_error=True)
class MBI(ctypes.Structure):
    _fields_ = [('BaseAddress', ctypes.c_void_p), ('AllocationBase', ctypes.c_void_p), ('AllocationProtect', w.DWORD),
                ('PartitionId', w.WORD), ('RegionSize', ctypes.c_size_t), ('State', w.DWORD), ('Protect', w.DWORD), ('Type', w.DWORD)]
k.OpenProcess.restype = w.HANDLE
k.VirtualQueryEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
k.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
sys.stdout.reconfigure(encoding='utf-8')
pid = int(sys.argv[1]); names = sys.argv[2].split('|'); USES = '--uses' in sys.argv; DICT = '--dict' in sys.argv
h = k.OpenProcess(0x0410, False, pid)

def rd(a, n):
    b = ctypes.create_string_buffer(n); got = ctypes.c_size_t()
    if not a or not k.ReadProcessMemory(h, ctypes.c_void_p(a), b, n, ctypes.byref(got)) or got.value != n: return None
    return b.raw
def q(a):
    b = rd(a, 8); return struct.unpack('<Q', b)[0] if b else 0
tpname_cache = {}
def tname(obj):
    t = q(obj + 8)
    if not t: return None
    if t not in tpname_cache:
        p = q(t + 24); s = rd(p, 32) if p else None
        tpname_cache[t] = s.split(b'\0')[0].decode('latin-1') if s else None
    return tpname_cache[t]
# NetEase's build: the str header is 56 bytes (refcnt, type, length, hash, then 24 bytes of state and
# pointers) before the characters; a non-ASCII string has its characters elsewhere and shows as None.
STR_HDRS = (56, 48, 40)
def pystr(obj):
    n = q(obj + 16)
    if n > 4096: return None
    for hdr in STR_HDRS:
        b = rd(obj + hdr, n + 1)
        if b and b[n] == 0 and all(32 <= c < 127 or c in (9, 10, 13) for c in b[:n]):
            return b[:n].decode('latin-1')
    return None
def show(obj, depth=0):
    t = tname(obj)
    if t == 'str': return repr(pystr(obj))
    if t == 'int':
        sz = struct.unpack('<q', rd(obj + 16, 8))[0]
        if abs(sz) <= 2:
            d = rd(obj + 24, 4 * abs(sz)); v = 0
            for i in range(abs(sz)): v |= struct.unpack('<I', d[4*i:4*i+4])[0] << (30 * i)
            return str(-v if sz < 0 else v)
        return '<bigint>'
    if t == 'float': return repr(struct.unpack('<d', rd(obj + 16, 8))[0])
    if t in ('NoneType', 'bool', 'ellipsis'): return {'NoneType': 'None', 'ellipsis': '...'}.get(t, 'True' if q(obj + 24) else 'False')
    if t == 'set' and depth < 2:  # fill, used, mask, table of (key, hash)
        used, mask, table = q(obj + 24), q(obj + 32), q(obj + 40)
        if used > 40 or mask > 255: return f'<set of {used}>'
        keys = [q(table + 16 * i) for i in range(mask + 1)]
        return '{' + ', '.join(show(x, depth + 1) for x in keys if x and tname(x) not in (None, 'object')) + '}'
    if t in ('tuple', 'frozenset') and depth < 2:
        if t == 'tuple':
            n = q(obj + 16)
            return '(' + ', '.join(show(q(obj + 24 + 8 * i), depth + 1) for i in range(min(n, 40))) + ')'
        return '<frozenset>'
    if t == 'code': return '<code>'
    if t == 'function':  # PyFunctionObject: globals, builtins, name, qualname, code
        qn = q(obj + 0x28); co = q(obj + 0x30)
        fn = pystr(q(co + 0x70)) if co and tname(co) == 'code' else None
        return f'<function {pystr(qn) if qn else "?"} ({fn})>'
    if t == 'bytes':
        n = q(obj + 16); b = rd(obj + 32, min(n, 2048)) if n else b''
        return f'<bytes {n}: {b!r}>' if b is not None else f'<bytes {n}>'
    return f'<{t}>'

# 1) unicode objects with the qualname text
regions = []
addr = 0; m = MBI()
while k.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.byref(m), ctypes.sizeof(m)):
    base = m.BaseAddress or 0
    if m.State == 0x1000 and m.Protect & 0xEE and not m.Protect & 0x100 and m.RegionSize < 1 << 30:
        regions.append((base, m.RegionSize))
    addr = base + m.RegionSize
want = {}
for base, size in regions:
    data = rd(base, size)
    if not data: continue
    for nm in names:
        for mt in re.finditer(re.escape(nm.encode()) + b'\0', data):
            for hdr in STR_HDRS:
                o = base + mt.start() - hdr
                if q(o + 16) == len(nm) and tname(o) == 'str':
                    want[o] = nm
# 2) code objects pointing at them: scan for the pointer, check nearby tuples
def find_ptrs(objs):
    pk = {struct.pack('<Q', o): v for o, v in objs.items()}; out = []
    for base, size in regions:
        data = rd(base, size)
        if not data: continue
        for p, v in pk.items():
            for mt in re.finditer(re.escape(p), data):
                if not mt.start() % 8: out.append((base + mt.start(), v))
    return out
if DICT:  # dict entries: {key, value} (16 bytes, str-keyed tables) or {hash, key, value} (24 bytes)
    done = set()
    def is_key(a):
        return q(a) > 0x10000 and tname(q(a)) == 'str'
    for fld, nm in find_ptrs(want):
        best = None
        for stride in (16, 24):
            start = fld
            while is_key(start - stride): start -= stride
            n = 0
            while is_key(start + n * stride) and n < 400: n += 1
            if not best or n > best[2]: best = (stride, start, n)
        stride, start, n = best
        if start in done: continue
        done.add(start)
        print(f'== dict entries with key {nm!r} @ {start:x} ({n} entries, stride {stride})')
        for i in range(n):
            a = start + i * stride
            v = q(a + 8)
            print(f'  {pystr(q(a))!r}: {show(v) if v > 0x10000 else v}')
    sys.exit(0)
if USES:  # string -> tuples holding it -> code objects holding those tuples
    tuples = {}
    for fld, nm in find_ptrs(want):
        for back in range(24, 24 + 8 * 400, 8):
            o = fld - back
            if tname(o) == 'tuple':
                if 24 + 8 * q(o + 16) > back: tuples[o] = nm
                break
    want = tuples
targets = {struct.pack('<Q', o): nm for o, nm in want.items()}
seen = set()
for base, size in regions:
    data = rd(base, size)
    if not data: continue
    for pk, nm in targets.items():
        for mt in re.finditer(re.escape(pk), data):
            if mt.start() % 8: continue
            fld = base + mt.start()
            # walk back to the object header: the code object starts where ob_type is 'code'
            for back in range(0, 0x100, 8):
                o = fld - back
                if tname(o) == 'code' and o not in seen:
                    seen.add(o)
                    print(f'== {nm}: code object @ {o:x}')
                    for off in range(24, 0x90, 8):
                        p = q(o + off)
                        tn = tname(p) if p > 0x10000 else None
                        if tn == 'tuple':
                            n = q(p + 16)
                            items = [show(q(p + 24 + 8 * i)) for i in range(min(n, 200))]
                            print(f'  +{off:#x} tuple[{n}]: ' + ', '.join(items))
                        elif tn == 'str':
                            print(f'  +{off:#x} str: {pystr(p)!r}')
                    if '--raw' in sys.argv:  # the object's first 0x200 bytes (co_code is inline at the end)
                        raw = rd(o, 0x200) or b''
                        for i in range(0, len(raw), 32): print(f'  {i:#05x}: {raw[i:i + 32].hex()}')
                    break
