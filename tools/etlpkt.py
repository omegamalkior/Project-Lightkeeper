# etlpkt.py file.etl [ip]: pulls IPv4 packets out of a pktmon .etl without the pktmon formatter.
# Every packet event of Microsoft-Windows-PktMon carries the provider GUID, a timestamp just before
# it and the raw frame. We look for IPv4 headers touching the given address, take the timestamp from
# the nearest event header, drop the copies pktmon logs at each layer and print a summary.
import struct, sys, datetime, collections
with open(sys.argv[1], 'rb') as fh:
    data = fh.read()
ip = bytes(int(x) for x in (sys.argv[2] if len(sys.argv) > 2 else '34.86.93.193').split('.'))
GUID = bytes.fromhex('d9804f4dbdc8734dbb5b19c90402c5ac')  # {4d4f80d9-c8bd-4d73-bb5b-19c90402c5ac}

def ts_before(pos):
    g = data.rfind(GUID, max(0, pos - 0x200), pos)
    if g < 8: return None
    ft = struct.unpack_from('<Q', data, g - 8)[0]
    try: return datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=ft / 10)
    except OverflowError: return None

pkts, seen = [], set()
p = data.find(ip)
while p >= 0:
    for off, direction in ((12, 'out'), (16, 'in')):  # ip is the source (12) or destination (16)
        h = p - off
        if h >= 0 and data[h] == 0x45 and data[h + 9] in (6, 17):
            tot = struct.unpack_from('>H', data, h + 2)[0]
            if 20 <= tot <= 1600 and h + tot <= len(data):
                pkt = data[h:h + tot]
                src, dst = pkt[12:16], pkt[16:20]
                if (src == ip) == (off == 12):
                    direction = 'in' if src == ip else 'out'
                    proto = 'tcp' if pkt[9] == 6 else 'udp'
                    if len(pkt) < (40 if proto == 'tcp' else 28):
                        continue
                    sp, dp = struct.unpack_from('>HH', pkt, 20)
                    if proto == 'tcp':
                        doff = (pkt[32] >> 4) * 4; flags = pkt[33]; seq = struct.unpack_from('>I', pkt, 24)[0]
                        if doff < 20 or 20 + doff > len(pkt):
                            continue
                        payload = pkt[20 + doff:]
                    else:
                        flags = 0; seq = 0; payload = pkt[28:]
                    key = (pkt[4:6], src, dst, sp, dp, seq, payload[:32], len(payload))
                    if key not in seen:
                        seen.add(key)
                        pkts.append((ts_before(h), direction, proto, sp, dp, flags, payload))
    p = data.find(ip, p + 1)
pkts.sort(key=lambda x: (x[0] or datetime.datetime.min))
print(f'{len(pkts)} unique packets with {".".join(map(str, ip))}')
flows = collections.Counter((d, pr, dp if d == 'out' else sp) for _, d, pr, sp, dp, _, pl in pkts)
for k, v in sorted(flows.items()): print('  flow', k, v)
mode = sys.argv[3] if len(sys.argv) > 3 else 'head'
for t, d, pr, sp, dp, fl, pl in pkts[: (100000 if mode == 'all' else 120)]:
    fs = ''.join(c for c, b in zip('FSRPAU', (1, 2, 4, 8, 16, 32)) if fl & b) if pr == 'tcp' else ''
    print(f'{t.strftime("%H:%M:%S.%f")[:-3] if t else "?"} {d:3} {pr} {sp}->{dp} {fs:4} {len(pl):5} {pl[:48].hex()}')
