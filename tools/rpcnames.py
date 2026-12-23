# rpcnames.py DUMP.json OUT.json: index -> name table for the game's entity RPC methods, so the
# emulator can name the client's calls in its log. Entity methods travel as
# low31(md5(name + "0")[-4:]) (Client/Core/RPC/RpcIndex.py); every identifier-like string constant
# or name in the dumped code objects (tools/pydump.py) is hashed. What the server calls is not there as
# text: it is a method of a component, so PlayerWeaponComponent.ServerSetWeapon is hashed as
# Weapon.ServerSetWeapon too. Generated from the user's copy of
# the game: keep the output in runtime/ (server/gate.py loads runtime/rpc_names.json).
import hashlib, json, re, sys
dump, out = sys.argv[1], sys.argv[2]
IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$')  # dotted = Component.Method

def index(name):
    b = hashlib.md5((name + '0').encode()).digest()
    return ((b[-4] & 0x7F) << 24) | (b[-3] << 16) | (b[-2] << 8) | b[-1]

def strings(v):
    (k, x), = v.items()
    if k == 'str' and x: yield x
    elif k == 'tuple':
        for i in x: yield from strings(i)

def components(cls):
    """The names that an entity could have this component by."""
    found = {cls}
    for end in ('Component', 'Controller', 'Comp'):
        found |= {n[:-len(end)] for n in found if n.endswith(end)}
    for start in ('Player', 'Avatar', 'NonPlayer', 'Monster', 'Npc', 'Entity', 'Role', 'Skill'):
        found |= {n[len(start):] for n in found if n.startswith(start)}
    return found - {''}

names, methods = set(), set()
for c in json.load(open(dump, encoding='utf-8')):
    if re.fullmatch(r'\w+\.\w+', c['qualname']):
        cls, method = c['qualname'].split('.')
        methods.update(f'{n}.{method}' for n in components(cls))
    for v in c['consts']:
        names.update(s for s in strings(v) if IDENT.match(s))
    names.update(n for n in c['names'] + [c['name']] if n and IDENT.match(n))
table, clashes = {}, 0
for n in [*sorted(names), *sorted(methods - names)]:
    i = index(n)
    if i in table and table[i] != n: clashes += 1
    table.setdefault(i, n)
with open(out, 'w', encoding='utf-8', newline='\n') as f:
    json.dump({str(k): v for k, v in sorted(table.items())}, f)
print(f'{len(table)} names -> {out} ({clashes} index clashes)', file=sys.stderr)
