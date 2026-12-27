# recording.py RECORDING [--grep TEXT] [--from N] [--to N] [--moves] [--out FILE]: prints what the live server and a client
# said to each other, one line for each thing. RECORDING is a zip or a folder with one file for each message, as the recorder
# of the team writes them: NNNN_c2s.bin and NNNN_s2c.bin, in readable form ([u32 length] [u16 message] [protobuf], several
# in a row are fine), and index.json. The reader only reads such files; it does not record, and it decrypts nothing.
#   12   0.4 client  me.State.Handle(196)                          the client calls the server
#   13   0.4 server  Monster3.State.HandleFromRPC(5, {...})        the server calls the client
#   14   0.5 server  me.Slot_slotData.50.curEnergy = 0.0           a property has a new value
#   15   0.6 server  new Monster4 {'maxhp': 3619.5, ...}           something appears
# The first two columns are the number of the file and the seconds since the start (index.json has them as t_ms; if not,
# the pings say it to 2 seconds). --moves also prints where everything moves.
#
# Names need two files, made from the user's own copy of the game with the game running. Without them there are numbers.
#   tools/pydump.py PID dump.json, then tools/rpcnames.py dump.json runtime/rpc_names.json
#   tools/livetable.py PID Universal.UPublic.UPropertyPath --out runtime/tables/UPropertyPath.json
#
# Recordings hold account ids and the names of other players. They are private: never commit or publish them.
import argparse, collections, json, os, re, struct, sys, zipfile
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, os.path.join(ROOT, 'server'))
import gate, mpack

MOVES = {'update_aoi_info', 'update_pos_info', 'update_aoi_guid'}
QUIET = {'ping', 'traceroute', 'reg_md5_index', 'ctrl_message'}
CLIENT = {number: name for name, number in gate.CLIENT.items()}
LONGEST = 16 << 20  # bytes; a length above this is none
OPER_CALL = 48  # PropItem.oper: not a property, but a call (field 5, AreaMessage). The live server packs all its calls that way
LISTS = {9, 37, 42, 44}
paths = os.path.join(ROOT, 'runtime', 'tables', 'UPropertyPath.json')
PATHS = json.load(open(paths, encoding='utf-8'))['Data'] if os.path.exists(paths) else []


def files(recording):
    """(number, seconds or None, content) of each message file, in order."""
    if os.path.isdir(recording):
        names = [os.path.join(d, f) for d, _, fs in os.walk(recording) for f in fs]
        read = lambda name: open(name, 'rb').read()
    else:
        z = zipfile.ZipFile(recording)
        names, read = z.namelist(), z.read
    index = next((json.loads(read(n)) for n in names if n.endswith('index.json')), {})
    times = {f['file']: f['t_ms'] / 1000 for f in index.get('frames', []) if 't_ms' in f}
    found = sorted((int(m[1]), n) for n in names if (m := re.search(r'(\d+)_(?:c2s|s2c)\.bin$', n)))
    open_ = {}  # c2s or s2c -> a long message whose end is still missing: number, seconds, content
    for number, name in found:
        way, data, seconds = name[-7:-4], read(name), times.get(os.path.basename(name))
        if way in open_:
            first, since, start = open_[way]
            if missing(start + data) is not None:
                number, seconds, data = first, since, start + data
            else:  # it does not go on here: what there is of it stays as it was
                yield open_[way]
            del open_[way]
        if missing(data):
            open_[way] = number, seconds, data
        else:
            yield number, seconds, data
    yield from open_.values()


def missing(data):
    """How much of the last message in it is not there: 0 if it is whole, None if these are no messages. The recorder writes a long message, such as
    the player at the login, as several files of up to 128 KB, and only the first of them begins with a length."""
    i = 0
    while i + 6 <= len(data):
        n = int.from_bytes(data[i:i + 4], 'little')
        if not 2 <= n <= LONGEST:
            return None
        i += 4 + n
    return max(i - len(data), 0) if i >= len(data) else None


def split(data):
    """The frames that are in a row in it: (message, body)."""
    i = 0
    while i + 6 <= len(data):
        n, message = struct.unpack_from('<IH', data, i)
        if n < 2 or i + 4 + n > len(data):
            break
        yield message, data[i + 6:i + 4 + n]
        i += 4 + n


def messages(recording):
    """(number, seconds, from the client?, name, fields). The message number says who sent it, not the name of the file. The
    recorder catches what the server sends in several places, so what was there a moment ago is left out."""
    last = collections.deque(maxlen=60)
    for number, seconds, data in files(recording):
        for message, body in split(data):
            if message == gate.TO_GAME:
                for inner, body in split(body):
                    name = gate.GAME_SERVICE[inner] if inner < len(gate.GAME_SERVICE) else f'message {inner}'
                    yield number, seconds, True, name, gate.pb_parse(body)
            elif (message, body) not in last:
                last.append((message, body))
                yield number, seconds, False, CLIENT.get(message, f'message {message}'), gate.pb_parse(body)


def scalar(b):
    """A PropValue. The live server sends the names of properties as numbers: their place in UPropertyPath, from 1."""
    f = gate.pb_parse(b)
    if 8 in f:
        return PATHS[f[8][0] - 1] if 0 < f[8][0] <= len(PATHS) else f'property {f[8][0]}'
    return gate.prop_scalar(b)


def content(f):
    """The value of a PropItem, whose fields these are."""
    if 4 in f:
        items = [gate.pb_parse(i) for i in gate.pb_parse(f[4][0]).get(2, [])]
        if f.get(1, [0])[0] in LISTS or not any(2 in i for i in items):
            return [content(i) for i in items] or ([] if f.get(1, [0])[0] in LISTS else {})
        return {scalar(i[2][0]) if 2 in i else None: content(i) for i in items}
    return scalar(f[3][0]) if 3 in f else None


def call(f):
    """An AreaMessage: whose method, its name, the arguments."""
    method = gate.pb_parse(f.get(3, [b''])[0])
    index = gate.unzigzag(method[2][0]) if 2 in method else None
    name = method[1][0].decode('utf-8', 'replace') if method.get(1, [b''])[0] else gate.RPC_NAMES.get(index, f'#{index}')
    args = mpack.unpack(f[11][0]) if 11 in f else gate.prop_read(f[4][0]) if 4 in f else []
    return f.get(1, [b''])[0].decode('utf-8', 'replace'), name, ', '.join(map(repr, args or []))


def change(f):
    """What a PropItem of update_aoi_props does."""
    oper = f.get(1, [0])[0]
    name = scalar(f[2][0]) if 2 in f else None
    path = '.'.join(str(p) for p in [*map(scalar, f.get(6, [])), *([] if name is None else [name])])
    if oper in (1, 2):
        return f'{path} = {"[]" if oper == 1 else "{}"}'
    if oper in (3, 12):
        return f'{path} is emptied'
    if oper in (4, 25):
        return f'{path} is removed'
    if 20 <= oper < 25 or oper == 26:
        return f'{path} gets one more: {content(f)!r}'
    return f'{path} = {content(f)!r}'


class Names:
    """Who is who: the class and a number for what appears in the recording, `me` for the one who recorded it."""
    def __init__(self, recording):
        self.ids, self.guids, pings = {}, {}, collections.Counter()
        numbers = collections.Counter()
        for _, _, client, name, f in messages(recording):
            if name == 'area_create_entity':
                eid, cls = f[2][0].decode(), f[1][0].decode()
                if eid not in self.ids:
                    numbers[cls] += 1
                    self.ids[eid] = f'{cls}{numbers[cls]}'
                self.guids[f[3][0]] = eid
            elif name == 'update_aoi_props':
                for item in map(gate.pb_parse, f.get(3, [])):
                    if item.get(1, [0])[0] == OPER_CALL and 5 in item:
                        area = gate.pb_parse(item[5][0])
                        if 1 in area and 2 in area:
                            self.guids.setdefault(area[2][0], area[1][0].decode('utf-8', 'replace'))
            elif client and name == 'entity_method' and call(f)[1] == 'System.ClientPing':
                pings[call(f)[0]] += 1
        for eid, _ in pings.most_common(1):
            self.ids[eid] = 'me'

    def of(self, eid):
        return self.ids.get(eid, eid)

    def by_guid(self, guid):
        return self.of(self.guids.get(guid, f'entity {guid}'))


def lines(recording, moves):
    names, start, ping, before = Names(recording), None, 0.0, 0.0
    for number, seconds, client, name, f in messages(recording):
        if seconds is None:
            if client and name == 'entity_method' and call(f)[1] == 'System.ClientPing':
                ping = float(call(f)[2].split(',')[0])
            seconds = ping
        if start is None and seconds:
            start = seconds
        if before and abs(seconds - before) > 10:  # older messages once more, and back again
            yield f'{number:5} ------ {abs(seconds - before):.0f} s {"later" if seconds > before else "earlier"}'
        before = seconds
        head = f'{number:5} {seconds - start if start else 0:6.1f} {"client" if client else "server"}  '
        if name in QUIET or name in MOVES and not moves:
            continue
        if name == 'entity_method':
            who, method, args = call(f)
            yield f'{head}{names.of(who)}.{method}({args})'
        elif name == 'area_create_entity':
            props = {}
            for item in gate.pb_parse(f[6][0]).get(3, []) if 6 in f else []:
                more = content(gate.pb_parse(item))
                props.update(more if isinstance(more, dict) else {})
            yield f'{head}new {names.of(f[2][0].decode())} {props}'
        elif name == 'update_aoi_props':
            for item in map(gate.pb_parse, f.get(3, [])):
                if item.get(1, [0])[0] == OPER_CALL and 5 in item:
                    who, method, args = call(gate.pb_parse(item[5][0]))
                    yield f'{head}{names.of(who)}.{method}({args})'
                else:
                    yield f'{head}{names.by_guid(f[1][0])}.{change(item)}'
        else:
            yield f'{head}{name} ' + str({k: v[0] if len(v) == 1 else v for k, v in f.items()})


def main():
    p = argparse.ArgumentParser(description='Prints a recording of the live game.')
    p.add_argument('recording')
    p.add_argument('--grep', help='only lines with this (a regular expression)')
    p.add_argument('--from', dest='first', type=int, default=0, help='from this file number')
    p.add_argument('--to', dest='last', type=int, default=1 << 60)
    p.add_argument('--moves', action='store_true', help='positions as well')
    p.add_argument('--out', help='into this file')
    a = p.parse_args()
    out = open(a.out, 'w', encoding='utf-8', newline='\n') if a.out else sys.stdout
    if not a.out:
        sys.stdout.reconfigure(encoding='utf-8')
    if not PATHS:
        print('no runtime/tables/UPropertyPath.json: properties are numbers (see the top of this file)', file=sys.stderr)
    for line in lines(a.recording, a.moves):
        if a.first <= int(line[:5]) <= a.last and (not a.grep or re.search(a.grep, line)):
            print(line, file=out)


if __name__ == '__main__':
    main()
