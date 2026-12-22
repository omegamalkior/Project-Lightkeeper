# packs.py [FOLDER] [--missing FILE]: which of the game's optional packs does your copy lack?
# Only reads the lists that the game itself keeps, and downloads nothing. The result belongs to your copy: print it,
# or save it below runtime/, but do not commit it.
#
#   FOLDER           the game's data folder, or a folder above it; dump/data if left out
#   --missing FILE   also write the names and sizes (in bytes) of all missing packs to FILE
#
# The lists are in LocalData/Patch/DownloadCenterInfo: PackageTags_Has_Down.txt names the packs that are complete (one
# per line, base64, a pack can come several times), and <patch version>/tag_size.txt holds the size of every pack (JSON).
# Both are scrambled: the first (length % 7) bytes are XORed with one value and the rest with another. The values are not
# written down here. They follow from your own files, because a JSON object starts with { and ends with }.
import argparse, base64, collections, glob, json, os, sys


UNKNOWN = 'the lists are damaged, or scrambled in a way this tool does not know'


def read(path):
    with open(path, 'rb') as f: return f.read()


def unscramble(b, head, tail):
    n = len(b) % 7
    return bytes(c ^ head for c in b[:n]) + bytes(b[n:]).translate(bytes(i ^ tail for i in range(256)))


def find_values(paths):
    """The two XOR values, from the first JSON file that has both parts and then reads as JSON."""
    for path in paths:
        b = read(path)
        if len(b) % 7 == 0 or len(b) < 14: continue
        head, tail = b[0] ^ ord('{'), b[-1] ^ ord('}')
        try: json.loads(unscramble(b, head, tail))
        except ValueError: continue
        return head, tail
    sys.exit(UNKNOWN)


ap = argparse.ArgumentParser(description="Lists the game's optional packs that a copy lacks (read-only, no downloads).")
ap.add_argument('folder', nargs='?', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dump', 'data'))
ap.add_argument('--missing', metavar='FILE')
a = ap.parse_args()

found = glob.glob(os.path.join(glob.escape(a.folder), '**', 'DownloadCenterInfo'), recursive=True)
found = [d for d in found if glob.glob(os.path.join(glob.escape(d), '*', 'tag_size.txt')) and
         os.path.exists(os.path.join(d, 'PackageTags_Has_Down.txt'))]
if not found: sys.exit(f'no pack lists (LocalData/Patch/DownloadCenterInfo) below {os.path.abspath(a.folder)}')
info = found[0]
newest = max(glob.glob(os.path.join(glob.escape(info), '*', 'tag_size.txt')))  # the folders are named after the patch, a date
values = find_values([newest] + sorted(glob.glob(os.path.join(glob.escape(os.path.dirname(newest)), '*_INFO.txt'))))

try:
    size = json.loads(unscramble(read(newest), *values))
    have = {unscramble(base64.b64decode(line), *values).decode() for line in read(os.path.join(info, 'PackageTags_Has_Down.txt')).split()}
except ValueError: sys.exit(UNKNOWN)
missing = sorted(set(size) - have)

print(f'{info}\nlist of patch {os.path.basename(os.path.dirname(newest))}: {len(size)} packs, {sum(size.values()) / 1e9:.1f} GB')
print(f'complete in this copy: {len(size) - len(missing)}, missing: {len(missing)} ({sum(size[p] for p in missing) / 1e9:.1f} GB; '
      'packs share files, so a download can be smaller)')
if missing:
    kinds, lacks, gone = collections.Counter(), collections.Counter(), collections.Counter()
    for p in size: kinds[p.split('$')[0]] += 1
    for p in missing: lacks[p.split('$')[0]] += 1; gone[p.split('$')[0]] += size[p]
    print(f"\n{'missing':>8} {'of':>5} {'size':>10}   kind")
    for kind, total in gone.most_common(): print(f'{lacks[kind]:8} {kinds[kind]:5} {total / 1e6:7,.0f} MB   {kind}')
if a.missing:
    with open(a.missing, 'w', encoding='utf-8', newline='\n') as f: f.writelines(f'{size[p]}\t{p}\n' for p in missing)
    print(f'\nall {len(missing)} names: {a.missing}')
