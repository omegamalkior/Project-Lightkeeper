# kcpdump.py packets.pkl ip port [n]: decodes the game's KCP-over-UDP session (NetEase variant) from a
# packet pickle made by etwpkt.py.
#  - handshake datagrams: conv(4) + 2-byte step (ff00, 0001, 0002, 0003, 0004) + session/cookie bytes
#  - KCP segments: conv(4) cmd(1) frg(1) wnd(2) ts(4) sn(4) una(4) len(4) data; several per datagram
#      cmd 0x51 push, 0x56 ack, 0x55 ack list (len bytes of u32 sns), others printed raw
#  - FEC pieces (cmd 0x85/0x87): conv(4) cmd(1) group(2) idx(2) + piece; the pieces of a group except
#    the last (parity) concatenate to ordinary segments
# Push segments are put in sn order per direction and joined over frg into messages.
import pickle, struct, sys, datetime, collections
with open(sys.argv[1], 'rb') as fh:
    pk = pickle.load(fh)
rip = bytes(map(int, sys.argv[2].split('.'))); rport = int(sys.argv[3])
nshow = int(sys.argv[4]) if len(sys.argv) > 4 else 40
def ft(t): return (datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=t / 10)).strftime('%H:%M:%S.%f')[:-3]
dgrams = []
for t, ip in pk:
    if len(ip) < 28 or ip[9] != 17: continue
    hl = (ip[0] & 15) * 4
    if hl < 20 or len(ip) < hl + 8: continue
    sp, dp = struct.unpack_from('>HH', ip, hl)
    if ip[16:20] == rip and dp == rport: dgrams.append((t, 'C>S', ip[hl + 8:]))
    elif ip[12:16] == rip and sp == rport: dgrams.append((t, 'S>C', ip[hl + 8:]))
dgrams.sort(key=lambda r: r[0])

stats = collections.Counter(); handshake = []; push = {'C>S': {}, 'S>C': {}}
fec = collections.defaultdict(dict)
def segments(t, d, b):
    off = 0
    while off + 24 <= len(b):
        conv, cmd, frg, wnd, ts, sn, una, ln = struct.unpack_from('<IBBHIIII', b, off)
        if cmd in (0x56, 0x52): ln = 0  # client ACKs carry ln=1 with no payload (see server/gate.py)
        if ln > len(b) - off - 24: break
        data = b[off + 24: off + 24 + ln]
        stats[(d, hex(cmd))] += 1
        if cmd == 0x51: push[d].setdefault(sn, (t, frg, data))
        off += 24 + ln
def piece(t, d, b):
    grp = (d, b[4], b[5:7]); idx = struct.unpack_from('<H', b, 7)[0]
    fec[grp][idx] = (t, b[9:])
for t, d, b in dgrams:
    if len(b) >= 6 and b[4:6] in (b'\xff\x00', b'\x00\x01', b'\x00\x02', b'\x00\x03', b'\x00\x04') and len(b) == 30:
        handshake.append((t, d, b)); continue
    if len(b) >= 9 and b[4] in (0x85, 0x87): piece(t, d, b); stats[(d, 'fec ' + hex(b[4]))] += 1; continue
    segments(t, d, b)
for grp, ps in fec.items():
    idxs = sorted(ps)
    if len(idxs) < 2: continue
    joined = b''.join(ps[i][1] for i in idxs[:-1])
    segments(ps[idxs[0]][0], grp[0], joined)
print('handshake:')
for t, d, b in handshake: print(' ', ft(t), d, b.hex())
print('segment counts:', dict(stats))
for d in ('C>S', 'S>C'):
    segs = push[d]; msgs = []; cur = bytearray(); t0 = None
    for sn in sorted(segs):
        t, frg, data = segs[sn]
        t0 = t0 or t; cur.extend(data)
        if frg == 0: msgs.append((t0, sn, bytes(cur))); cur.clear(); t0 = None
    sizes = collections.Counter(len(m) for _, _, m in msgs)
    missing = (max(segs) + 1 - len(segs)) if segs else 0
    print(f'\n{d}: {len(segs)} push segments (sn gaps {missing}), {len(msgs)} messages; commonest sizes {sizes.most_common(8)}')
    for t, sn, m in msgs[:nshow]:
        print(f'  {ft(t)} sn {sn:5} len {len(m):6} {m[:40].hex()}')
with open(sys.argv[1] + '.kcp.pkl', 'wb') as fh:
    pickle.dump({'handshake': handshake, 'push': push}, fh)
