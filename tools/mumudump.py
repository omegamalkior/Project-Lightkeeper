# mumudump.py [MUMU] [--out DIR] [--apks DIR] [--check] [--force]: fills dump/ with the game that is installed in
# MuMu Player, read from the disk image of its virtual phone (data.vdi). Needs no root, no adb and no packages.
# Close MuMu first: the image is only opened for reading, and it has to hold still.
#
#   dump/apk/base.apk                  base.apk plus the asset packs of a Google Play install (drloader opens one APK)
#   dump/apk/lib/x86_64/*.so           the native libraries
#   dump/data/com.netease.g108na/...   what the game has downloaded
#
# Run it again after a download or a game update: it copies what is new or changed. Files that the game has removed
# since then are moved to dump/no-longer-in-mumu, so that the launcher finds the same files as on the phone.
# The app's internal storage is left out: it holds your login tokens and the loader does not need it.
#
#   MUMU         MuMu's folder or a data.vdi, if it is not below C:\Program Files\Netease
#   --out DIR    another folder instead of dump/
#   --apks DIR   also keep the installed APK files as they are (signed, so they can be installed again)
#   --check      write nothing: compare the copy with the phone, byte for byte
#   --force      copy even if the phone holds much less data than the copy (after "Repair Game" or a reinstall)
import argparse, bisect, glob, io, os, re, shutil, struct, sys, time, zipfile, zlib

PKG = 'com.netease.g108na'
PATCH = 'files/LocalData/Patch'
GB = 1 << 30
MB = 1 << 20


# ---- the disk image: a dynamic VirtualBox VDI ----
class Vdi:
    def __init__(self, path):
        self.f = open(path, 'rb')
        head = self.f.read(512)
        if len(head) < 512 or struct.unpack_from('<I', head, 0x40)[0] != 0xbeda107f: sys.exit(f'{path} is not a VDI image')
        table, self.data = struct.unpack_from('<II', head, 0x154)
        self.block, extra, n = struct.unpack_from('<III', head, 0x178)
        if extra: sys.exit(f'{path}: unknown VDI layout')
        self.f.seek(table)
        self.map = struct.unpack(f'<{n}I', self.f.read(4 * n))

    def read(self, off, n):
        out = []
        while n > 0:
            b, i = divmod(off, self.block)
            k = min(n, self.block - i)
            if self.map[b] >= 0xfffffffe: out.append(bytes(k))  # never written
            else:
                self.f.seek(self.data + self.map[b] * self.block + i)
                out.append(self.f.read(k))
                if len(out[-1]) != k: sys.exit('the disk image is cut short')
            off += k; n -= k
        return b''.join(out)


# ---- the phone's /data partition: ext4 ----
class Ext4:
    def __init__(self, dev, start):
        self.dev, self.start = dev, start
        sb = dev.read(start + 1024, 1024)
        self.valid = struct.unpack_from('<H', sb, 0x38)[0] == 0xef53
        self.bs = 1024 << (struct.unpack_from('<I', sb, 0x18)[0] & 7)
        self.first, = struct.unpack_from('<I', sb, 0x14)
        self.per_group, = struct.unpack_from('<I', sb, 0x28)
        self.isize, = struct.unpack_from('<H', sb, 0x58)
        incompat, = struct.unpack_from('<I', sb, 0x60)
        self.dirty = bool(incompat & 4)  # the journal is in use: mounted right now, or not unmounted properly
        self.wide = bool(incompat & 0x80)  # 64-bit block numbers
        self.gdsize = struct.unpack_from('<H', sb, 0xfe)[0] if self.wide else 32
        self.mounted_at = sb[0x88:0xc8].split(b'\0')[0]

    def inode(self, n):
        group, i = divmod(n - 1, self.per_group)
        d = self.dev.read(self.start + (self.first + 1) * self.bs + group * self.gdsize, self.gdsize)
        table = struct.unpack_from('<I', d, 8)[0] | (struct.unpack_from('<I', d, 0x28)[0] << 32 if self.wide else 0)
        return self.dev.read(self.start + table * self.bs + i * self.isize, self.isize)


class Node:
    """A file or folder of the phone."""
    def __init__(self, fs, ino=2):
        r = fs.inode(ino)
        self.fs, self.raw = fs, r[40:100]
        self.kind = struct.unpack_from('<H', r, 0)[0] >> 12  # 4 folder, 8 file
        self.size = struct.unpack_from('<I', r, 4)[0] | struct.unpack_from('<I', r, 0x6c)[0] << 32
        self.mtime, = struct.unpack_from('<I', r, 16)
        self.flags, = struct.unpack_from('<I', r, 32)

    def extents(self, b):
        """(first byte in the file, length, position on the disk) of every piece that has been written."""
        magic, n, _, depth = struct.unpack_from('<HHHH', b, 0)
        if magic != 0xf30a: sys.exit('the file system of the phone is damaged')
        for p in range(12, 12 + 12 * n, 12):
            if depth:
                lo, hi = struct.unpack_from('<IH', b, p + 4)
                yield from self.extents(self.fs.dev.read(self.fs.start + (hi << 32 | lo) * self.fs.bs, self.fs.bs))
            else:
                first, count, hi, lo = struct.unpack_from('<IHHI', b, p)
                if count <= 32768: yield first * self.fs.bs, count * self.fs.bs, self.fs.start + (hi << 32 | lo) * self.fs.bs
                # a longer one is reserved but not written yet: zeros, like a hole

    def open(self):
        if self.size and not self.flags & 0x80000 or self.flags & 0x10000800: sys.exit('the phone uses a file layout this tool does not know')
        return io.BufferedReader(Stream(self), MB)

    def ls(self):
        data, out = self.open().read(), {}
        for base in range(0, len(data), self.fs.bs):
            p = base
            while p + 8 <= base + self.fs.bs:
                ino, rec, ln, kind = struct.unpack_from('<IHBB', data, p)
                if rec < 8: break
                name = data[p + 8:p + 8 + ln]
                if ino and ln and kind != 0xde and name not in (b'.', b'..'): out[name.decode('utf-8', 'replace')] = ino
                p += rec
        return out

    def find(self, path):
        node = self
        for part in path.split('/'):
            ino = node.ls().get(part) if node.kind == 4 else None
            if ino is None: return None
            node = Node(self.fs, ino)
        return node

    def files(self, prefix=''):
        for name, ino in sorted(self.ls().items()):
            node = Node(self.fs, ino)
            if node.kind == 4: yield from node.files(prefix + name + '/')
            elif node.kind == 8: yield prefix + name, node


class Stream(io.RawIOBase):
    """The content of a Node, for io.BufferedReader. Holes are zeros."""
    def __init__(self, node):
        super().__init__()
        self.dev, self.size, self.pos = node.fs.dev, node.size, 0
        self.map = sorted(node.extents(node.raw)) if node.size else []

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos
    def seek(self, off, whence=0):
        self.pos = off + (0, self.pos, self.size)[whence]
        return self.pos

    def readinto(self, buf):
        n = max(0, min(len(buf), self.size - self.pos))
        i = bisect.bisect_right(self.map, (self.pos, 1 << 62))
        first, length, at = self.map[i - 1] if i else (0, 0, 0)
        if self.pos < first + length:
            n = min(n, first + length - self.pos)
            buf[:n] = self.dev.read(at + self.pos - first, n)
        else:
            if i < len(self.map): n = min(n, self.map[i][0] - self.pos)
            buf[:n] = bytes(n)
        self.pos += n
        return n


# ---- finding the game ----
def find_game(where):
    """(root folder of /data, folder of the installed APKs) in the most recently used phone that has the game."""
    images = [where] if where and os.path.isfile(where) else []
    if not images:
        roots = [where] if where else glob.glob(r'C:\Program Files\Netease\*')
        images = [f for r in roots for d in range(3) for f in glob.glob(os.path.join(glob.escape(r), *['*'] * d, 'vms', '*', 'data.vdi'))]
    if not images: sys.exit('MuMu Player was not found: give its folder as the first argument')
    for path in sorted(set(images), key=os.path.getmtime, reverse=True):
        dev = Vdi(path)
        table = dev.read(446, 64)  # the four entries of the MBR partition table
        for start in struct.unpack_from('<8xI12xI12xI12xI4x', table):
            fs = Ext4(dev, start * 512)
            if not start or not fs.valid or fs.mounted_at != b'/data': continue
            root = Node(fs)
            apps = root.find('app')
            for ino in apps.ls().values() if apps else ():  # /data/app/<random>/<package>-<random>/*.apk
                folder = Node(fs, ino)
                for name, sub in folder.ls().items() if folder.kind == 4 else ():
                    if not name.startswith(PKG + '-'): continue
                    if fs.dirty: sys.exit('the virtual phone is running, or it was not shut down properly: close MuMu Player and try again\n'
                                          '(if it is closed already, start it once and close it normally)')
                    print(f'phone: {path}')
                    return root, Node(fs, sub)
    sys.exit('Destiny Rising is not installed in MuMu Player')


# ---- copying ----
def same(path, node):
    return os.path.isfile(path) and os.path.getsize(path) == node.size and abs(os.path.getmtime(path) - node.mtime) < 3

def copy(node, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with node.open() as src, open(path, 'wb') as out: shutil.copyfileobj(src, out, 4 * MB)
    if os.path.getsize(path) != node.size: sys.exit(f'{path} was not copied completely')
    os.utime(path, (node.mtime, node.mtime))  # last: an interrupted copy does not look finished

def equal(node, path):
    if not os.path.isfile(path) or os.path.getsize(path) != node.size: return False
    with node.open() as a, open(path, 'rb') as b:
        while x := a.read(4 * MB):
            if x != b.read(len(x)): return False
    return True

def copy_entry(src, e, out):
    """Copies a ZIP entry as it is, checks its CRC on the way, and returns its record for the central directory."""
    src.seek(e.header_offset)
    n, extra = struct.unpack_from('<HH', src.read(30), 26)
    src.seek(n + extra, 1)
    name, at = e.filename.encode(), out.tell()
    flags = e.flag_bits & ~8  # the sizes go into the header, not behind the data
    pad = -(at + 30 + len(name)) % 4 if e.compress_type == 0 else 0  # aligned, as in every APK
    common = struct.pack('<HHIIIIH', flags, e.compress_type, 0x00210000, e.CRC, e.compress_size, e.file_size, len(name))
    out.write(struct.pack('<IH', 0x04034b50, 20) + common + struct.pack('<H', pad) + name + bytes(pad))
    left, crc, z = e.compress_size, 0, zlib.decompressobj(-15) if e.compress_type == 8 else None
    while left:
        d = src.read(min(left, 4 * MB))
        if not d: break
        left -= len(d)
        out.write(d)
        crc = zlib.crc32(z.decompress(d) if z else d, crc)
    if left or e.compress_type not in (0, 8) or crc != e.CRC: sys.exit(f'{e.filename} in the APK is damaged')
    return struct.pack('<IHH', 0x02014b50, 20, 20) + common + struct.pack('<HHHHII', 0, 0, 0, 0, 0, at) + name

def merge(apks, path):
    """base.apk plus the assets/ of the other APKs. Android shows them to the game as one set, too."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    seen, table = set(), []
    with open(path, 'wb') as out:
        for name in sorted(apks, key=lambda n: (n != 'base.apk', n)):
            with apks[name].open() as src:
                for e in zipfile.ZipFile(src).infolist():
                    if e.is_dir() or e.filename in seen or not (name == 'base.apk' or e.filename.startswith('assets/')): continue
                    seen.add(e.filename)
                    table.append(copy_entry(src, e, out))
        at, size = out.tell(), sum(map(len, table))
        if at + size >= 1 << 32 or len(table) > 0xffff: sys.exit('the merged APK is over 4 GB, which drloader cannot open')
        out.write(b''.join(table) + struct.pack('<IHHHHIIH', 0x06054b50, 0, 0, len(table), len(table), size, at, 0))
    return len(table)

def index_ok(path):
    """A Patch*.mpkinfo is a list of (u32 path length, path, 60 bytes). Switching the phone off during a download can
    leave zeros in it, and then the launcher wants to repair the game, which only the official servers can do."""
    b, p = open(path, 'rb').read(), 0
    while p + 4 <= len(b):
        n, = struct.unpack_from('<I', b, p)
        if not 0 < n < 1024: return False
        p += 64 + n
    return p == len(b)


def main():
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(usage='mumudump.py [MUMU] [--out DIR] [--apks DIR] [--check] [--force]')
    ap.add_argument('mumu', nargs='?')
    ap.add_argument('--out', default=os.path.join(root_dir, 'dump'))
    ap.add_argument('--apks')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args()

    root, app = find_game(a.mumu)
    apks = {n: Node(root.fs, i) for n, i in app.ls().items() if n.endswith('.apk')}
    if 'base.apk' not in apks: sys.exit('the installed game has no base.apk')
    folder = root.find(f'media/0/Android/data/{PKG}')
    data = dict(folder.files()) if folder else {}
    here = os.path.join(a.out, 'data', PKG)
    at = lambda rel: os.path.join(here, *rel.split('/'))
    have = {os.path.relpath(os.path.join(d, f), here).replace(os.sep, '/'): os.path.join(d, f) for d, _, fs in os.walk(here) for f in fs}
    known = {rel.lower() for rel in data}  # Windows does not tell upper from lower case
    gone = {rel: p for rel, p in have.items() if rel.lower() not in known}
    total, had = sum(n.size for n in data.values()), sum(map(os.path.getsize, have.values()))
    with apks['base.apk'].open() as f: xml = zipfile.ZipFile(f).read('AndroidManifest.xml').replace(b'\0', b'')
    version = re.search(rb'\d+\.\d+\.\d{6,}', xml)
    print(f'game:  {version[0].decode() if version else "unknown version"}, {len(apks)} APK files, {len(data)} data files, {total / GB:.2f} GB of data')
    base = os.path.join(a.out, 'apk', 'base.apk')

    if a.check:
        bad = [rel for rel, n in data.items() if not equal(n, at(rel))] + sorted(gone)
        for rel in bad: print('differs:', rel)
        broken = zipfile.ZipFile(base).testzip() if os.path.isfile(base) else 'missing'
        print(f'{len(data)} data files compared, {len(bad)} different; base.apk: {broken or "checksums right"}')
        sys.exit(bool(bad or broken))

    if had > total * 1.05 and not a.force:
        sys.exit(f'the phone holds {total / GB:.2f} GB of game data but your copy has {had / GB:.2f} GB: nothing copied (--force overrides)')
    if a.apks:
        for name, node in apks.items():
            if not same(os.path.join(a.apks, name), node): copy(node, os.path.join(a.apks, name))
    newest = max(n.mtime for n in apks.values())
    if not os.path.isfile(base) or abs(os.path.getmtime(base) - newest) >= 3:
        libs = 0
        for node in apks.values():
            with node.open() as f, zipfile.ZipFile(f) as z:
                for name in z.namelist():
                    if not re.fullmatch(r'lib/x86_64/[^/]+\.so', name): continue
                    os.makedirs(os.path.join(a.out, 'apk', 'lib', 'x86_64'), exist_ok=True)
                    with open(os.path.join(a.out, 'apk', *name.split('/')), 'wb') as out: out.write(z.read(name))
                    libs += 1
        if not libs: sys.exit('the installed game has no x86_64 libraries')
        n = merge(apks, base)
        os.utime(base, (newest, newest))
        print(f'base.apk: {n} entries from {len(apks)} APK files; {libs} libraries')
    todo = {rel: n for rel, n in data.items() if not same(at(rel), n)}
    print(f'copying {len(todo)} data files ({sum(n.size for n in todo.values()) / GB:.2f} GB)', flush=True)
    for rel, node in todo.items(): copy(node, at(rel))
    for rel, p in gone.items():
        to = os.path.join(a.out, 'no-longer-in-mumu', time.strftime('%Y-%m-%d_%H%M'), *rel.split('/'))
        os.makedirs(os.path.dirname(to), exist_ok=True)
        os.replace(p, to)
    if gone: print(f'{len(gone)} files that the phone no longer has are now in no-longer-in-mumu')

    half = data.get(PATCH + '/DownloadCenterInfo/PackageTags_Halfway.txt')
    if half and half.size > 2: print('NOTE: a resource pack was still downloading. Let it finish in MuMu, close MuMu and run this again.')
    for path in glob.glob(os.path.join(glob.escape(at(PATCH)), 'Patch*.mpkinfo')):
        if not index_ok(path): print(f'NOTE: {os.path.basename(path)} is damaged. Start the game in MuMu once, so that its launcher repairs it, and run this again.')
    old = os.path.join(root_dir, 'runtime', 'external', *PATCH.split('/'))
    if (todo or gone) and os.path.isdir(old): print(f"NOTE: {old} has the launcher's changes to your previous copy, which hide the new files: delete it, and runtime\\whiteouts.txt too.")
    print('done')


if __name__ == '__main__': main()
