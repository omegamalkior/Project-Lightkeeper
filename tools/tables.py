# tables.py DUMP.json [NAME ...] [--out DIR]: the game's data tables (Client/Data/*.py: spaces, items, weapons, quests,
# shops, ...), decoded from a dump of its scripts (tools/pydump.py).
#
#   no NAME          lists the tables with their number of entries
#   NAME ...         prints these tables as JSON (SpaceData, Ets2Data/TroveMapIconData, ...); * and ? work
#   --out DIR        writes NAME.json files to DIR instead
#
# JSON turns keys that are numbers into text. Texts for the player are ids (digits) of the localisation files.
# The output is the game's own data: it belongs in runtime/ and is never committed.
#
# Format ("bindict", the bytes constant that a data module passes to taggeddict):
#   u32 number of strings, u32 end offset of each string (one more, starting with 0), the strings (UTF-8), then the
#   values. They start with the u32 offset of the root; all offsets count from there. Numbers are varints.
#   A value's type is one byte:
#     01 integer, 11 negative integer, 03 bool, 04 None, 05 string (its number), 12 float, 22 double,
#     0b anything from the list below (its offset)
#   At an offset stands a tag, whose low 4 bits give the kind and whose upper bits the layout:
#     x7 list: 20 = one type for all values. [type] count, then the values, each with its type if there is no common one
#     x6 dict: 10 = one type for all keys, 20 = one for all values. [key type] [value type] count, then the pairs. In the
#        root, count times u32 hash and u32 offset of the pair come first
#     86, 96, d6 record: offset of its layout, a bit mask of the optional fields it has (d6: the offset of the mask), then
#        the values. Layout: number of fields, number of optional ones (they come first), then for each field the string
#        number of its name and its type
import fnmatch, json, os, struct, sys


class Table:
    def __init__(self, blob):
        n, = struct.unpack_from('<I', blob, 0)
        ends = struct.unpack_from(f'<{n + 1}I', blob, 4)
        base = 8 + 4 * n
        self.strings = [blob[base + a:base + b].decode('utf-8') for a, b in zip(ends, ends[1:])]
        self.d = blob[base + ends[-1]:]
        self.known = {}

    def varint(self, o):
        v = shift = 0
        while True:
            c = self.d[o]; o += 1
            v |= (c & 0x7f) << shift; shift += 7
            if c < 0x80: return v, o

    def value(self, t, o):
        if t is None: t, o = self.d[o], o + 1  # no common type: it stands before the value
        if t == 0x01: return self.varint(o)
        if t == 0x03: return bool(self.d[o]), o + 1
        if t == 0x04: return None, o
        if t == 0x05: v, o = self.varint(o); return self.strings[v], o
        if t == 0x0b: v, o = self.varint(o); return self.at(v), o
        if t == 0x11: v, o = self.varint(o); return -v, o
        if t == 0x12: return float('%.7g' % struct.unpack_from('<f', self.d, o)[0]), o + 4
        if t == 0x22: return struct.unpack_from('<d', self.d, o)[0], o + 8
        raise ValueError(f'unknown type {t:02x} at {o:x}')

    def at(self, start, root=False):
        if start in self.known: return self.known[start]
        tag, o = self.d[start], start + 1
        if tag in (0x86, 0x96, 0xd6):
            layout, o = self.varint(o)
            fields, layout = self.varint(layout)
            optional, layout = self.varint(layout)
            size = (optional + 7) // 8
            if tag == 0xd6: m, o = self.varint(o); mask = self.d[m:m + size]
            else: mask = self.d[o:o + size]; o += size
            mask = int.from_bytes(mask, 'little')
            r = {}
            for i in range(fields):
                name, layout = self.varint(layout)
                t = self.d[layout]; layout += 1
                if i >= optional or mask >> i & 1: r[self.strings[name]], o = self.value(t, o)
        elif tag in (0x07, 0x27):
            t = None
            if tag & 0x20: t = self.d[o]; o += 1
            n, o = self.varint(o)
            r = []
            for _ in range(n): v, o = self.value(t, o); r.append(v)
        elif tag & 0x8f == 0x06:  # 40: neither keys nor values have a common type
            kt = vt = None
            if tag & 0x10: kt = self.d[o]; o += 1
            if tag & 0x20: vt = self.d[o]; o += 1
            n, o = self.varint(o)
            r = {}
            for i in range(n):
                p = struct.unpack_from('<I', self.d, o + 8 * i + 4)[0] if root else o
                k, p = self.value(kt, p)
                r[tuple(k) if isinstance(k, list) else k], p = self.value(vt, p)
                if not root: o = p
        else: raise ValueError(f'unknown tag {tag:02x} at {start:x}')
        self.known[start] = r
        return r

    def root(self): return self.at(struct.unpack_from('<I', self.d, 0)[0], True)


def text_keys(v):
    """JSON allows only text and numbers as keys."""
    if isinstance(v, dict): return {str(k) if isinstance(k, tuple) else k: text_keys(x) for k, x in v.items()}
    if isinstance(v, list): return [text_keys(x) for x in v]
    return v


def main():
    args = sys.argv[1:]
    out = None
    if '--out' in args: i = args.index('--out'); out = args[i + 1]; del args[i:i + 2]
    if not args: sys.exit('usage: tables.py DUMP.json [NAME ...] [--out DIR]')
    sys.stdout.reconfigure(encoding='utf-8')
    blobs, short = {}, []
    with open(args[0], encoding='utf-8') as f:
        for c in json.load(f):
            name = c['filename'] or ''
            if c['qualname'] != '<module>' or not name.startswith('Client/Data/'): continue
            for const in c['consts']:
                if 'bytes' not in const: continue
                if const['bytes'] is None: short.append(name[12:-3])
                elif len(const['bytes']) > 16: blobs.setdefault(name[12:-3], bytes.fromhex(const['bytes']))
    wanted = [n for n in sorted(blobs) if len(args) == 1 or any(fnmatch.fnmatchcase(n, a) for a in args[1:])]
    for a in args[1:]:
        if fnmatch.filter(blobs, a): continue
        why = 'too large for this dump, make a new one' if a in short else 'not in the dump (the game loads some tables late)'
        print(f'{a}: {why}', file=sys.stderr)
    for n in wanted:
        t = Table(blobs[n]).root()
        if len(args) == 1 and not out: print(f'{len(t):7}  {n}'); continue
        text = json.dumps(text_keys(t), ensure_ascii=False, indent=1)
        if out:
            path = os.path.join(out, n + '.json')
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8', newline='\n') as f: f.write(text + '\n')
        else: print(text)
    if out: print(f'{len(wanted)} tables -> {out}')
    if len(args) == 1 and short:  # dumps made before this tool existed
        print(f'{len(short)} more are too large for this dump, make a new one: {" ".join(sorted(short))}', file=sys.stderr)


if __name__ == '__main__': main()  # livetable.py reads the same format out of the running game
