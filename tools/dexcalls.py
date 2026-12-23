"""Minimal DEX reader: for classes matching a prefix, list fields, native methods and, per method,
the sequence of invoked methods and string constants. Enough to understand how Java drives the engine.

usage: dexcalls.py <out.txt> <class-prefix>[,<prefix>...] classes.dex [classes2.dex ...]
"""
import sys, struct

def uleb(b, o):
    r = s = 0
    while True:
        x = b[o]; o += 1
        r |= (x & 0x7f) << s; s += 7
        if x < 0x80: return r, o

# Code units per opcode (Dalvik formats)
SIZE = [1] * 256
for op, n in {0x02: 2, 0x03: 3, 0x05: 2, 0x06: 3, 0x08: 2, 0x09: 3, 0x13: 2, 0x14: 3, 0x15: 2, 0x16: 2,
              0x17: 3, 0x18: 5, 0x19: 2, 0x1a: 2, 0x1b: 3, 0x1c: 2, 0x1f: 2, 0x20: 2, 0x22: 2, 0x23: 2,
              0x24: 3, 0x25: 3, 0x26: 3, 0x29: 2, 0x2a: 3, 0x2b: 3, 0x2c: 3, 0xfa: 4, 0xfb: 4, 0xfc: 3,
              0xfd: 3, 0xfe: 2, 0xff: 2}.items():
    SIZE[op] = n
for r, n in [((0x2d, 0x3d), 2), ((0x44, 0x6d), 2), ((0x6e, 0x72), 3), ((0x74, 0x78), 3), ((0x90, 0xaf), 2), ((0xd0, 0xe2), 2)]:
    for op in range(r[0], r[1] + 1): SIZE[op] = n

class Dex:
    def __init__(self, path):
        b = self.b = open(path, 'rb').read()
        (self.str_n, self.str_off, self.type_n, self.type_off, self.proto_n, self.proto_off,
         self.field_n, self.field_off, self.meth_n, self.meth_off, self.cls_n, self.cls_off) = struct.unpack_from('<12I', b, 0x38)
        self._s = {}

    def s(self, i):
        if i not in self._s:
            o = struct.unpack_from('<I', self.b, self.str_off + 4 * i)[0]
            _, o = uleb(self.b, o)
            e = self.b.index(b'\0', o)
            self._s[i] = self.b[o:e].decode('utf-8', 'replace')
        return self._s[i]

    def t(self, i): return self.s(struct.unpack_from('<I', self.b, self.type_off + 4 * i)[0])

    def proto(self, i):
        shorty, ret, params = struct.unpack_from('<III', self.b, self.proto_off + 12 * i)
        args = ''
        if params:
            n = struct.unpack_from('<I', self.b, params)[0]
            args = ''.join(self.t(struct.unpack_from('<H', self.b, params + 4 + 2 * k)[0]) for k in range(n))
        return f'({args}){self.t(ret)}'

    def meth(self, i):
        c, p, n = struct.unpack_from('<HHI', self.b, self.meth_off + 8 * i)
        return self.t(c), self.s(n), self.proto(p)

    def field(self, i):
        c, ty, n = struct.unpack_from('<HHI', self.b, self.field_off + 8 * i)
        return self.t(c), self.s(n), self.t(ty)

    def classes(self):
        for k in range(self.cls_n):
            cls, flags, sup, ifs, src, ann, data, sv = struct.unpack_from('<8I', self.b, self.cls_off + 32 * k)
            yield self.t(cls), self.t(sup) if sup != 0xffffffff else None, data

    def walk(self, code_off):
        b = self.b
        regs, ins, outs, tries, dbg, n = struct.unpack_from('<HHHHII', b, code_off)
        o, end = code_off + 16, code_off + 16 + 2 * n
        out = []
        while o < end:
            u = struct.unpack_from('<H', b, o)[0]
            op = u & 0xff
            if op == 0 and u != 0:  # payload pseudo-instructions
                if u == 0x0100: sz = struct.unpack_from('<H', b, o + 2)[0]; units = sz * 2 + 4
                elif u == 0x0200: sz = struct.unpack_from('<H', b, o + 2)[0]; units = sz * 4 + 2
                elif u == 0x0300:
                    w, sz = struct.unpack_from('<HI', b, o + 2); units = (sz * w + 1) // 2 + 4
                else: units = 1
                o += 2 * units; continue
            if 0x6e <= op <= 0x72 or 0x74 <= op <= 0x78:
                c, nm, sig = self.meth(struct.unpack_from('<H', b, o + 2)[0])
                kind = ['virtual', 'super', 'direct', 'static', 'interface'][(op - 0x6e) if op < 0x74 else (op - 0x74)]
                out.append(f'    {kind:9} {c}->{nm}{sig}')
            elif op == 0x1a:
                out.append(f'    const-string "{self.s(struct.unpack_from("<H", b, o + 2)[0])[:120]}"')
            elif op == 0x1b:
                out.append(f'    const-string "{self.s(struct.unpack_from("<I", b, o + 2)[0])[:120]}"')
            elif 0x52 <= op <= 0x6d:
                c, nm, ty = self.field(struct.unpack_from('<H', b, o + 2)[0])
                if op >= 0x60: out.append(f'    {"sget" if op < 0x67 else "sput"}      {c}->{nm}:{ty}')
            o += 2 * SIZE[op]
        return out

def dump(dex, cls, sup, data, w):
    b = dex.b
    w.write(f'\nclass {cls} extends {sup}\n')
    if not data: return
    o = data
    sf, inf, dm, vm = [0] * 4
    sf, o = uleb(b, o); inf, o = uleb(b, o); dm, o = uleb(b, o); vm, o = uleb(b, o)
    for kind, cnt in (('static', sf), ('field', inf)):
        idx = 0
        for _ in range(cnt):
            d, o = uleb(b, o); fl, o = uleb(b, o); idx += d
            _, nm, ty = dex.field(idx)
            w.write(f'  {kind} {nm}: {ty}\n')
    for cnt in (dm, vm):
        idx = 0
        for _ in range(cnt):
            d, o = uleb(b, o); fl, o = uleb(b, o); code, o = uleb(b, o); idx += d
            _, nm, sig = dex.meth(idx)
            tag = ' native' if fl & 0x100 else ''
            w.write(f'  method{tag} {nm}{sig}\n')
            if code:
                for line in dex.walk(code): w.write(line + '\n')

out, prefixes, files = sys.argv[1], sys.argv[2].split(','), sys.argv[3:]
if not out.endswith('.txt') or not files: sys.exit(__doc__)  # the output comes first: never write over an APK or dex
with open(out, 'w', encoding='utf-8') as w:
    for f in files:
        dex = Dex(f)
        for cls, sup, data in dex.classes():
            if any(cls.startswith(p) for p in prefixes):
                dump(dex, cls, sup, data, w)
print('ok')
