# livetable.py PID MODULE [--out FILE]: read-only. Prints the global variables of a Python module that is
# loaded in the running drloader process as JSON, nested dicts and lists included. For data the game loads
# late or frees the code of, which tools/tables.py cannot rebuild (the Supers of the characters:
# MODULE = Data.SkillLite.CustomLE.SkillLiteTransformData; the quests: with quest 10001 started,
# MODULE = Universal.UData.TaskFlowData.taskData_10001). The result is game data: keep it below runtime/.
# MODULE can also be a level script that the client has loaded (RedSea_Human_Battle): its entities with their
# places, as in ParseEtsDataMgr._etsName2Data. SpaceData and DungeonData (startEvent) name the scripts. The
# client loads one for an entity that names it in belongEtsName. --levels FOLDER saves it and all others that are
# loaded, one NAME.json each (FOLDER = runtime/levels).
import ctypes, ctypes.wintypes as w, json, os, re, struct, sys
k = ctypes.WinDLL('kernel32', use_last_error=True)
class MBI(ctypes.Structure):
    _fields_ = [('BaseAddress', ctypes.c_void_p), ('AllocationBase', ctypes.c_void_p), ('AllocationProtect', w.DWORD),
                ('PartitionId', w.WORD), ('RegionSize', ctypes.c_size_t), ('State', w.DWORD), ('Protect', w.DWORD), ('Type', w.DWORD)]
k.OpenProcess.restype = w.HANDLE
k.VirtualQueryEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
k.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
sys.stdout.reconfigure(encoding='utf-8')
pid, module = int(sys.argv[1]), sys.argv[2]
h = k.OpenProcess(0x0410, False, pid)  # PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
if not h: sys.exit(f'cannot open process {pid}')

def rd(a, n):
    b = ctypes.create_string_buffer(n); got = ctypes.c_size_t()
    if not a or not k.ReadProcessMemory(h, ctypes.c_void_p(a), b, n, ctypes.byref(got)) or got.value != n: return None
    return b.raw
def q(a):
    b = rd(a, 8); return struct.unpack('<Q', b)[0] if b else 0
types, TAGGED = {}, 'taggeddict.taggeddict'
def tname(o):
    t = q(o + 8)
    if t not in types:
        s = rd(q(t + 24), 32) if t else None
        types[t] = s.split(b'\0')[0].decode('latin-1') if s else None
    return types[t]
def text(o):  # the string headers of this build: see tools/pycode.py
    n, state = q(o + 16), rd(o + 32, 1) or b'\0'
    if n < 65536 and not state[0] & 0x40:  # not ASCII: 1, 2 or 4 bytes per character, after a longer header
        size = state[0] >> 2 & 7
        b = rd(o + 80, n * size) if size in (1, 2, 4) else None
        if b: return b.decode({1: 'latin-1', 2: 'utf-16-le', 4: 'utf-32-le'}[size], 'replace')
    for hdr in (56, 48, 40) if n < 65536 else ():
        b = rd(o + hdr, n + 1)
        if b and b[n] == 0 and all(32 <= c < 127 or c in (9, 10, 13) for c in b[:n]): return b[:n].decode()
    return '<non-ASCII text>'
def entries(keys):  # PyDictKeysObject of CPython 3.11
    head = rd(keys, 32)
    if not head: return []
    n, stride = struct.unpack_from('<Q', head, 24)[0], 16 if head[10] else 24
    at = keys + 32 + (1 << head[9])
    b = rd(at, n * stride) if n < 1 << 20 else None
    return [struct.unpack_from('<QQ', b, i * stride + stride - 16) for i in range(n)] if b else []
def value(o, depth=0):
    t = tname(o)
    if t == 'str': return text(o)
    if t in ('int', 'bool'):
        size = struct.unpack('<q', rd(o + 16, 8))[0]
        d = rd(o + 24, 4 * abs(size)) if 0 < abs(size) < 64 else b''
        v = sum(x << 30 * i for i, x in enumerate(struct.unpack(f'<{len(d) // 4}I', d)))
        return bool(v) if t == 'bool' else -v if size < 0 else v
    if t == 'float': return struct.unpack('<d', rd(o + 16, 8))[0]
    if t == 'NoneType': return None
    if depth < 20:
        if t == 'dict' and not q(o + 40):  # no split table: those are the attributes of objects
            return {str(value(a, depth + 1)): value(b, depth + 1) for a, b in entries(q(o + 32)) if a and b}
        if t in ('list', 'tuple') and q(o + 16) < 1 << 20:
            first = q(o + 24) if t == 'list' else o + 24
            return [value(q(first + 8 * i), depth + 1) for i in range(q(o + 16))]
        if t == TAGGED:  # the game's own dict: a hash table of (key, value); the low 4 bits of both are a tag
            at, left, out = q(o + 16), q(o + 24), {}
            while left and (pair := rd(at, 16)):
                a, b = (x & ~15 for x in struct.unpack('<QQ', pair))
                if a and b: out[str(value(a, depth + 1))] = value(b, depth + 1); left -= 1
                at += 16
            return out
    return f'<{t}>'

regions, addr, m = [], 0, MBI()
while k.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.byref(m), ctypes.sizeof(m)):
    base = m.BaseAddress or 0
    if m.State == 0x1000 and m.Protect & 0xEE and not m.Protect & 0x100 and m.RegionSize < 1 << 30: regions.append((base, m.RegionSize))
    addr = base + m.RegionSize
def scan(pattern):
    for base, size in regions:
        data = rd(base, size)
        for mt in re.finditer(re.escape(pattern), data) if data else (): yield base + mt.start()

def save(out, what):
    s = json.dumps(out, indent=1, ensure_ascii=False)
    if '--out' in sys.argv: open(sys.argv[sys.argv.index('--out') + 1], 'w', encoding='utf-8', newline='\n').write(s); print(what)
    else: print(s)
    sys.exit(0)

def is_script(o): return tname(o) == 'dict' and [text(k) for k, _ in entries(q(o + 32)) if tname(k) == 'str'] == ['Entities']
def scripts(a):  # the entries (name, script) of _etsName2Data lie next to each other; a is one of them
    while is_script(q(a - 8)): a -= 16
    while is_script(q(a + 8)): yield text(q(a)), q(a + 8); a += 16

names = {a - hdr for a in scan(module.encode() + b'\0') for hdr in (56, 48, 40) if q(a - hdr + 16) == len(module) and tname(a - hdr) == 'str'}
levels = {}
for name in names:
    for a in scan(struct.pack('<Q', name)):
        if a % 8: continue
        at = q(a + 8)
        if is_script(at):  # a level script
            if '--levels' in sys.argv: levels = max(levels, dict(scripts(a)), key=len); continue  # a shorter one is from before the dict grew
            out = value(at)
            save(out, f'{len(out["Entities"])} entities')
        if tname(q(a - 8)) != 'str' or text(q(a - 8)) != '__name__': continue
        out = {}
        for i in range(4096):  # __name__ is the first global of a module
            key, val = q(a - 8 + 16 * i), q(a + 16 * i)
            if not key or tname(key) != 'str': break
            if val and not text(key).startswith('__') and tname(val) in ('dict', TAGGED, 'list', 'tuple', 'str', 'int', 'bool', 'float'): out[text(key)] = value(val)
        if len(out) < 2: continue  # its __spec__
        save(out, ', '.join(out))
if levels:
    folder = sys.argv[sys.argv.index('--levels') + 1]; os.makedirs(folder, exist_ok=True)
    for name, script in levels.items():
        with open(os.path.join(folder, name + '.json'), 'w', encoding='utf-8', newline='\n') as f: json.dump(value(script), f, indent=1, ensure_ascii=False)
    print(f'{len(levels)} level scripts'); sys.exit(0)
sys.exit(f'{module} is not loaded in process {pid}')
