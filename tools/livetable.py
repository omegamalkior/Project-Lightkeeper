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

TAGGED = 'taggeddict.taggeddict'
_SAFE_NAME = re.compile(r'^[A-Za-z0-9._-]+$')
_MAX_SCRIPTS = 4096


def _safe_filename(name):
    return bool(name and name not in ('.', '..') and _SAFE_NAME.fullmatch(name))


def _write_json(path, data):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write('\n')


class Reader:
    """Read-only inspector over committed memory regions (process or synthetic buffer)."""
    def __init__(self, read_fn, regions):
        self.rd = read_fn
        self.regions = list(regions)
        self.types = {}

    def q(self, a):
        b = self.rd(a, 8)
        return struct.unpack('<Q', b)[0] if b else 0

    def tname(self, o):
        t = self.q(o + 8)
        if t not in self.types:
            s = self.rd(self.q(t + 24), 32) if t else None
            self.types[t] = s.split(b'\0')[0].decode('latin-1') if s else None
        return self.types[t]

    def text(self, o):  # the string headers of this build: see tools/pycode.py
        n, state = self.q(o + 16), self.rd(o + 32, 1) or b'\0'
        if n < 65536 and not state[0] & 0x40:  # not ASCII: 1, 2 or 4 bytes per character, after a longer header
            size = state[0] >> 2 & 7
            b = self.rd(o + 80, n * size) if size in (1, 2, 4) else None
            if b:
                return b.decode({1: 'latin-1', 2: 'utf-16-le', 4: 'utf-32-le'}[size], 'replace')
        for hdr in (56, 48, 40) if n < 65536 else ():
            b = self.rd(o + hdr, n + 1)
            if b and b[n] == 0 and all(32 <= c < 127 or c in (9, 10, 13) for c in b[:n]):
                return b[:n].decode()
        return '<non-ASCII text>'

    def entries(self, keys):  # PyDictKeysObject of CPython 3.11
        head = self.rd(keys, 32)
        if not head or head[9] >= 30:
            return []
        n, stride = struct.unpack_from('<Q', head, 24)[0], 16 if head[10] else 24
        at = keys + 32 + (1 << head[9])
        b = self.rd(at, n * stride) if n < 1 << 20 else None
        return [struct.unpack_from('<QQ', b, i * stride + stride - 16) for i in range(n)] if b else []

    def value(self, o, depth=0):
        t = self.tname(o)
        if t == 'str':
            return self.text(o)
        if t in ('int', 'bool'):
            raw = self.rd(o + 16, 8)
            if not raw:
                return f'<{t}>'
            size = struct.unpack('<q', raw)[0]
            if 0 < abs(size) < 64:
                d = self.rd(o + 24, 4 * abs(size))
                if d is None:
                    return f'<{t}>'
            else:
                d = b''
            v = sum(x << 30 * i for i, x in enumerate(struct.unpack(f'<{len(d) // 4}I', d)))
            return bool(v) if t == 'bool' else -v if size < 0 else v
        if t == 'float':
            raw = self.rd(o + 16, 8)
            return struct.unpack('<d', raw)[0] if raw else f'<{t}>'
        if t == 'NoneType':
            return None
        if depth < 20:
            if t == 'dict' and not self.q(o + 40):  # no split table: those are the attributes of objects
                return {str(self.value(a, depth + 1)): self.value(b, depth + 1) for a, b in self.entries(self.q(o + 32)) if a and b}
            if t in ('list', 'tuple') and self.q(o + 16) < 1 << 20:
                first = self.q(o + 24) if t == 'list' else o + 24
                return [self.value(self.q(first + 8 * i), depth + 1) for i in range(self.q(o + 16))]
            if t == TAGGED:  # the game's own dict: a hash table of (key, value); the low 4 bits of both are a tag
                at, left, out = self.q(o + 16), self.q(o + 24), {}
                while left and (pair := self.rd(at, 16)):
                    a, b = (x & ~15 for x in struct.unpack('<QQ', pair))
                    if a and b:
                        out[str(self.value(a, depth + 1))] = self.value(b, depth + 1)
                        left -= 1
                    at += 16
                return out
        return f'<{t}>'

    def scan(self, pattern):
        rx = re.compile(re.escape(pattern))
        for base, size in self.regions:
            data = self.rd(base, size)
            for mt in rx.finditer(data) if data else ():
                yield base + mt.start()

    def scan_pointers(self, targets):
        """Scan all regions once for any 8-byte aligned pointer in targets (mirrors tools/pydump.py)."""
        if not targets:
            return
        rx = re.compile(b'|'.join(re.escape(struct.pack('<Q', n)) for n in sorted(targets)))
        for base, size in self.regions:
            data = self.rd(base, size)
            if not data:
                continue
            for mt in rx.finditer(data):
                if mt.start() % 8 == 0:
                    yield base + mt.start()

    def is_script(self, o):
        return self.tname(o) == 'dict' and [self.text(k) for k, _ in self.entries(self.q(o + 32)) if self.tname(k) == 'str'] == ['Entities']

    def scripts(self, a):  # the entries (name, script) of _etsName2Data lie next to each other; a is one of them
        steps = 0
        while a >= 16 and steps < _MAX_SCRIPTS and self.is_script(self.q(a - 8)):
            a -= 16
            steps += 1
        emitted = 0
        while emitted < _MAX_SCRIPTS and self.is_script(self.q(a + 8)):
            yield self.text(self.q(a)), self.q(a + 8)
            a += 16
            emitted += 1

    def extract(self, module, levels_mode=False):
        """Return ('module', dict, summary) | ('script', dict, summary) | ('levels', {name: addr}, '') | None."""
        names = {a - hdr for a in self.scan(module.encode() + b'\0') for hdr in (56, 48, 40)
                 if a >= hdr and self.q(a - hdr + 16) == len(module) and self.tname(a - hdr) == 'str'}
        levels = {}
        for a in self.scan_pointers(names):
            at = self.q(a + 8)
            if self.is_script(at):  # a level script
                if levels_mode:
                    levels = max(levels, dict(self.scripts(a)), key=len)  # a shorter one is from before the dict grew
                    continue
                out = self.value(at)
                return 'script', out, f'{len(out["Entities"])} entities'
            if a < 8 or self.tname(self.q(a - 8)) != 'str' or self.text(self.q(a - 8)) != '__name__':
                continue
            out = {}
            for i in range(4096):  # __name__ is the first global of a module
                key, val = self.q(a - 8 + 16 * i), self.q(a + 16 * i)
                if not key or self.tname(key) != 'str':
                    break
                if val and not self.text(key).startswith('__') and self.tname(val) in ('dict', TAGGED, 'list', 'tuple', 'str', 'int', 'bool', 'float'):
                    out[self.text(key)] = self.value(val)
            if len(out) < 2:
                continue  # its __spec__
            return 'module', out, ', '.join(out)
        if levels:
            return 'levels', levels, ''
        return None


def _parse_args(argv):
    if len(argv) < 2:
        sys.exit('usage: livetable.py PID MODULE [--out FILE | --levels FOLDER]')
    try:
        pid = int(argv[0])
    except ValueError:
        sys.exit(f'invalid PID: {argv[0]}')
    module = argv[1]
    out_path = levels_dir = None
    i = 2
    while i < len(argv):
        if argv[i] == '--out':
            if i + 1 >= len(argv):
                sys.exit('--out requires a file path')
            out_path = argv[i + 1]
            i += 2
        elif argv[i] == '--levels':
            if i + 1 >= len(argv):
                sys.exit('--levels requires a folder path')
            levels_dir = argv[i + 1]
            i += 2
        else:
            sys.exit(f'unknown argument: {argv[i]}')
    return pid, module, out_path, levels_dir


def _open_process_reader(pid):
    k = ctypes.WinDLL('kernel32', use_last_error=True)

    class MBI(ctypes.Structure):
        _fields_ = [('BaseAddress', ctypes.c_void_p), ('AllocationBase', ctypes.c_void_p), ('AllocationProtect', w.DWORD),
                    ('PartitionId', w.WORD), ('RegionSize', ctypes.c_size_t), ('State', w.DWORD), ('Protect', w.DWORD), ('Type', w.DWORD)]

    k.OpenProcess.restype = w.HANDLE
    k.CloseHandle.argtypes = [w.HANDLE]
    k.VirtualQueryEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
    k.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    h = k.OpenProcess(0x0410, False, pid)  # PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
    if not h:
        sys.exit(f'cannot open process {pid}')

    def rd(a, n):
        b = ctypes.create_string_buffer(n)
        got = ctypes.c_size_t()
        if not a or not k.ReadProcessMemory(h, ctypes.c_void_p(a), b, n, ctypes.byref(got)) or got.value != n:
            return None
        return b.raw

    regions, addr, m = [], 0, MBI()
    while k.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.byref(m), ctypes.sizeof(m)):
        base = m.BaseAddress or 0
        if m.State == 0x1000 and m.Protect & 0xEE and not m.Protect & 0x100 and m.RegionSize < 1 << 30:
            regions.append((base, m.RegionSize))
        addr = base + m.RegionSize
    return Reader(rd, regions), lambda: k.CloseHandle(h)


def main(argv=None):
    sys.stdout.reconfigure(encoding='utf-8')
    pid, module, out_path, levels_dir = _parse_args(sys.argv[1:] if argv is None else argv)
    reader, close = _open_process_reader(pid)
    try:
        found = reader.extract(module, levels_mode=levels_dir is not None)
        if not found:
            sys.exit(f'{module} is not loaded in process {pid}')
        kind, payload, summary = found
        if kind == 'levels':
            os.makedirs(levels_dir, exist_ok=True)
            written = 0
            for name, script in payload.items():
                if not _safe_filename(name):
                    continue
                _write_json(os.path.join(levels_dir, name + '.json'), reader.value(script))
                written += 1
            print(f'{written} level scripts')
            return
        if out_path:
            _write_json(out_path, payload)
            print(summary)
        else:
            print(json.dumps(payload, indent=1, ensure_ascii=False))
    finally:
        close()


if __name__ == '__main__':
    main()
