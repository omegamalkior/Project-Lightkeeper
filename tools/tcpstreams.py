# tcpstreams.py packets.pkl remote_ip port: reassembles each TCP connection to remote ip:port
# (both directions, by sequence number) and saves them to <pkl>.streams.pkl; prints a summary.
import pickle, struct, sys, collections, datetime
with open(sys.argv[1], 'rb') as fh:
    pk = pickle.load(fh)
rip = bytes(map(int, sys.argv[2].split('.'))); rport = int(sys.argv[3])
conns = collections.defaultdict(lambda: {'out': {}, 'in': {}, 'syn': {}, 't0': None, 'events': []})
for t, ip in pk:
    if len(ip) < 20 or ip[9] != 6: continue
    hl = (ip[0] & 15) * 4
    if hl < 20 or len(ip) < hl + 20: continue
    sp, dp, seq = struct.unpack_from('>HHI', ip, hl)
    doff = (ip[hl + 12] >> 4) * 4; fl = ip[hl + 13]
    if doff < 20 or hl + doff > len(ip): continue
    if ip[16:20] == rip and dp == rport: d, lp = 'out', sp
    elif ip[12:16] == rip and sp == rport: d, lp = 'in', dp
    else: continue
    c = conns[lp]; c['t0'] = min(c['t0'] or t, t)
    if fl & 2: c['syn'][d] = seq + 1
    pl = ip[hl + doff:]
    if pl:
        c[d].setdefault(seq, (t, pl))
def assemble(segs, isn):
    if not segs: return b'', []
    base = isn if isn is not None else min(segs)
    out = bytearray(); chunks = []
    for s in sorted(segs, key=lambda s: (s - base) & 0xffffffff):
        t, pl = segs[s]; off = (s - base) & 0xffffffff
        if off > len(out) + (1 << 20): continue
        if off < len(out): pl = pl[len(out) - off:]
        elif off > len(out): out += b'\0' * (off - len(out))  # gap (lost capture)
        if pl: chunks.append((t, len(out), len(pl))); out += pl
    return bytes(out), chunks
res = {}
for lp, c in sorted(conns.items(), key=lambda x: x[1]['t0']):
    o, oc = assemble(c['out'], c['syn'].get('out')); i, ic = assemble(c['in'], c['syn'].get('in'))
    res[lp] = {'t0': c['t0'], 'out': o, 'in': i, 'outc': oc, 'inc': ic}
    t = datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=c['t0'] / 10)
    print(f'conn local:{lp} {t:%H:%M:%S} out {len(o)} B ({len(oc)} segs) in {len(i)} B ({len(ic)} segs) syn={sorted(c["syn"])}')
with open(sys.argv[1] + '.streams.pkl', 'wb') as fh:
    pickle.dump(res, fh)
