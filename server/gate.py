"""Game server ("gate") emulator: NetEase's KCP variant over UDP and the asiocore RPC on top of it.

drloader redirects every UDP datagram the game sends to a public address to the emulator's UDP port,
prefixed with 6 bytes: the intended destination (IPv4 address, port; network order). Replies carry
the same prefix. Layers, as recorded from the real client (docs/port.md, M5 step 10):

1. Handshake: 30-byte datagrams conv(4) step(2) data(24).
   C ff00 -> S ff00 id(4) cookie(20) -> C 0001 id -> S 0002 id cookie2(20) -> C 0003 cookie2' -> S 0004.
2. KCP segments: conv(4) cmd(1) frg(1) wnd(2) ts(4) sn(4) una(4) len(4) data, several per datagram.
   cmd 0x51 push, 0x56 ack, 0x55 ack list (cumulative una is what we use). The client may wrap
   segments in XOR-FEC groups (cmd 0x85/0x87): conv(4) cmd(1) group(2) idx(2) piece; the data pieces
   concatenated are ordinary segments.
3. RPC frames on the KCP message stream: u32 length (of what follows) + u16 method index + protobuf
   (client_gate.proto, package mobile.server). IGateService methods are client -> server,
   IGateClient methods are server -> client.
4. Session key: the client asks for a seed (seed_request), gets SessionSeed, and sends SessionKey
   encrypted with the RSA login key. drloader makes the client use this emulator's key (see
   loader/src/gate_key.c), so we can read it. From then on both directions are encrypted with the
   session key (RC4 is the default crypter; the emulator checks the first decrypted frame).
"""
import asyncio
import base64
import hashlib
import os
import random
import struct
import subprocess
import time
import json
from compression import zstd

import mpack

LOGF = print  # replaced by drserver.log


# ---- minimal protobuf ----
def pb_varint(v):
    v &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def pb_field(num, value):
    if isinstance(value, (bytes, bytearray)):
        return pb_varint(num << 3 | 2) + pb_varint(len(value)) + bytes(value)
    if isinstance(value, bool) or isinstance(value, int):
        return pb_varint(num << 3) + pb_varint(int(value))
    raise TypeError(value)


def pb_parse(b):
    """{field: [values]} with varints as int and length-delimited as bytes."""
    out = {}
    i = 0
    while i < len(b):
        key = shift = 0
        while True:
            c = b[i]; i += 1
            key |= (c & 0x7F) << shift; shift += 7
            if not c & 0x80:
                break
        fn, wt = key >> 3, key & 7
        if wt == 0:
            v = shift = 0
            while True:
                c = b[i]; i += 1
                v |= (c & 0x7F) << shift; shift += 7
                if not c & 0x80:
                    break
        elif wt == 2:
            n = shift = 0
            while True:
                c = b[i]; i += 1
                n |= (c & 0x7F) << shift; shift += 7
                if not c & 0x80:
                    break
            v = bytes(b[i:i + n]); i += n
        elif wt == 1:
            v = bytes(b[i:i + 8]); i += 8
        elif wt == 5:
            v = bytes(b[i:i + 4]); i += 4
        else:
            raise ValueError(f"wire type {wt}")
        out.setdefault(fn, []).append(v)
    return out


# ---- RC4 ----
class Rc4:
    def __init__(self, key):
        s = list(range(256))
        j = 0
        for i in range(256):
            j = (j + s[i] + key[i % len(key)]) & 0xFF
            s[i], s[j] = s[j], s[i]
        self.s, self.i, self.j = s, 0, 0

    def crypt(self, data):
        s, i, j = self.s, self.i, self.j
        out = bytearray(len(data))
        for k, c in enumerate(data):
            i = (i + 1) & 0xFF
            j = (j + s[i]) & 0xFF
            s[i], s[j] = s[j], s[i]
            out[k] = c ^ s[(s[i] + s[j]) & 0xFF]
        self.i, self.j = i, j
        return bytes(out)


# ---- the emulator's RSA login key (never the official one) ----
class LoginKey:
    def __init__(self, folder, openssl):
        self.openssl = openssl
        self.key = os.path.join(folder, "gate_login.key")
        self.pub = os.path.join(folder, "gate_login.pub")
        if not os.path.exists(self.pub):
            subprocess.run([openssl, "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
                            "-out", self.key], check=True, capture_output=True)
            subprocess.run([openssl, "pkey", "-in", self.key, "-pubout", "-out", self.pub],
                           check=True, capture_output=True)
            LOGF(f"GATE: created the emulator's login key {self.pub}")
        with open(self.pub, "rb") as f:
            self.pem = f.read()

    def decrypt(self, blob):
        """(padding, plaintext). Raw RSA first, then the padding is read from the result: OpenSSL 3
        answers a wrong PKCS#1 guess with random bytes instead of an error, so do not guess."""
        r = subprocess.run([self.openssl, "pkeyutl", "-decrypt", "-inkey", self.key,
                            "-pkeyopt", "rsa_padding_mode:none"], input=blob, capture_output=True)
        if r.returncode or not r.stdout:
            return None, None
        raw = r.stdout.rjust(len(blob), b"\0")
        if raw[:2] == b"\0\2" and b"\0" in raw[2:]:
            return "pkcs1", raw[raw.index(b"\0", 2) + 1:]
        if raw[0] == 0:
            r = subprocess.run([self.openssl, "pkeyutl", "-decrypt", "-inkey", self.key,
                                "-pkeyopt", "rsa_padding_mode:oaep"], input=blob, capture_output=True)
            if r.returncode == 0 and r.stdout:
                return "oaep", r.stdout
        return "none", raw


LOGIN_KEY = None

SERVICE = ["seed_request", "session_key", "connect_server", "entity_message", "reg_md5_index",
           "update_pos_info", "interest_entity", "traceroute", "ctrl_message"]
CLIENT = {name: i for i, name in enumerate(
    ["seed_reply", "session_key_ok", "connect_reply", "create_entity", "destroy_entity", "entity_message",
     "chat_to_client", "reg_md5_index", "update_aoi_info", "update_aoi_guid", "update_aoi_props",
     "entity_method", "area_create_entity", "filter_entity_method", "set_space_data", "traceroute", "ping"])}

# conv words (client build 1.3.61482375; AsioGateClient.__init__ calls
# asiocore.set_kcp_sync_magic(679942943, 1675735946)). The native code keeps
#   handshake conv H = magic1 | 0x80000001, data conv C = H & ~1, mask M = magic2 | 1
# and a peer's conv is valid when ((conv ^ H or C) & M) == 0: the bits outside M are random.
KCP_MAGIC1, KCP_MAGIC2 = 679942943, 1675735946
CONV_H = KCP_MAGIC1 | 0x80000001
CONV_C = CONV_H & ~1
CONV_M = KCP_MAGIC2 | 1


# IGameService: the client reaches the game service through the gate with frame method 0x8000,
# whose body is itself a frame stream (u32 len + u16 method + protobuf) for this service.
GAME_SERVICE = ["connect_server", "entity_message", "client_lose_connection", "forward_entity_message",
                "gate_callback", "reg_gateserver", "reg_md5_index", "update_pos_info", "interest_entity",
                "entity_method", "forward_entity_method", "forward_game_method", "migrate_method",
                "migrate_reply", "migrate_entity_method", "migrate_db_find_doc", "migrate_db_update_doc",
                "migrate_db_find_and_modify_doc", "migrate_db_count_doc", "migrate_db_insert_doc",
                "migrate_db_oper_index", "migrate_db_delete_doc", "migrate_db_create_collection",
                "migrate_on_write_to_db", "migrate_db_finished", "traceroute", "ping"]
TO_GAME = 0x8000


# Entity RPC method ids: Md5OrIndex.index = the low 31 bits of the last 4 bytes (big endian) of
# md5(name + salt) (Client/Core/RPC/RpcIndex.py calculate_rpc_index). The client's SEND_RPC_SALT and
# RECV_RPC_SALT are both "0".
RPC_SALT = "0"


def rpc_index(name):
    b = hashlib.md5((name + RPC_SALT).encode()).digest()
    return ((b[-4] & 0x7F) << 24) | (b[-3] << 16) | (b[-2] << 8) | b[-1]


# index -> name for logging the client's calls: runtime/rpc_names.json (from tools/rpcnames.py, built
# from the user's own dump) if present, plus every method the emulator implements.
RPC_NAMES = {}
_names = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime", "rpc_names.json")
if os.path.exists(_names):
    RPC_NAMES.update({int(k): v for k, v in json.load(open(_names, encoding="utf-8")).items()})


def zigzag(n):
    return (n << 1) ^ (n >> 63)


def unzigzag(n):
    return (n >> 1) ^ -(n & 1)


def make_conv(handshake):
    base = CONV_H if handshake else CONV_C
    return struct.pack("<I", (random.getrandbits(32) & ~CONV_M) | (base & CONV_M) | (1 if handshake else 0))


# The 4 bytes after the step in the server's ff00/0002 replies are not a session id but an option
# word the client applies (handlers around libGame.so+0x3e94850): bit 2 = enforce session encryption
# (seed/session key/RC4), bit 7 and bit 29 set other connection flags, bit 6 switches to an FEC
# setup, bit 0 a socket flag. Random bytes here made every session pick different options. This is
# the word the real server sent (encryption on, no FEC frames from the client).
SESSION_FLAGS = bytes.fromhex(os.environ.get("DRGATE_FLAGS", "a727c206"))
SESSION_FLAGS_WORD = struct.unpack("<I", SESSION_FLAGS)[0]  # bit 5 (0x20) = zstd channel
STEP2_CONV = bytes.fromhex("5f5f9fac")
STEP4_CONV = bytes.fromhex(os.environ.get("DRGATE_STEP4_CONV", "5f5f87ac"))
STEP4_DATA = bytes.fromhex(os.environ.get("DRGATE_STEP4_DATA", "00000000000000000000"))
CTL0_CONV = bytes.fromhex("1f1f87a8")
SERVER_ZONE = os.environ.get("DRGATE_ZONE", "UTC")  # pytz time zone name sent in AllowLoginNow
KEEPALIVE = float(os.environ.get("DRGATE_KEEPALIVE", "1.0"))  # seconds of silence before a keepalive

HS_STEPS = (b"\xff\x00", b"\x00\x01", b"\x00\x02", b"\x00\x03", b"\x00\x04")
PUSH, ACK, ACKLIST, ACK2 = 0x51, 0x56, 0x55, 0x52
MSS = 960


def now_ms():
    return int(time.monotonic() * 1000) & 0xFFFFFFFF


class GateSession:
    # Some offline gameplay adapters provide their own constructor.
    haven = haven_member = None
    _haven_avatar = None
    _haven_retired = False

    def __init__(self, proto, addr, prefix):
        self.proto, self.addr, self.prefix = proto, addr, prefix
        self.haven = getattr(proto, "haven", None)
        self.haven_member = None
        ip = ".".join(str(x) for x in prefix[:4])
        self.name = f"{ip}:{prefix[4] << 8 | prefix[5]}"
        self.conv = None          # raw 4 conv bytes the client last used
        self.sid = SESSION_FLAGS
        self.cookie = os.urandom(20)
        self.cookie2 = os.urandom(20)
        self.rcv_nxt = 0
        self.rcv_buf = {}         # sn -> (frg, data)
        self.frags = b""
        self.snd_nxt = 0
        self.snd_buf = {}         # sn -> [segment bytes, last sent ms, times]
        self.fec = {}             # (cmd, group) -> {idx: piece}
        self.inbuf = b""          # RPC stream from the client (decrypted)
        self.rx = self.tx = None  # RC4 states once the session key is set
        self.zc = self.zd = None
        self.guids = {}  # entity id -> guid  # zstd streams once the channel is compressed
        self.seed = None
        self.pending_acks = []
        self.last_seen = self.last_tx = time.monotonic()

    def log(self, msg):
        LOGF(f"[gate {self.name}] {msg}")

    def send_raw(self, payload):
        self.last_tx = time.monotonic()
        self.proto.transport.sendto(self.prefix + payload, self.addr)

    def keepalive(self):
        """The client drops a link that receives nothing for a few seconds (timer at
        libGame.so+0x3db4870: per-link last-receive time against a timeout, then a step-0000
        probe and the disconnect). The real server is never quiet that long; when we have nothing
        to send, repeat the ack of the last segment received."""
        if self.rcv_nxt and time.monotonic() - self.last_tx > KEEPALIVE:
            self.send_raw(self.seg(ACK, 0, now_ms(), self.rcv_nxt - 1))

    # ---- datagrams from the client ----
    def datagram(self, b):
        self.last_seen = time.monotonic()
        if len(b) == 30 and b[4:6] in HS_STEPS:
            return self.handshake(b)
        if len(b) >= 6 and b[0] & 1:  # conv bit 0: a control datagram in the handshake format
            self.log(f"control datagram {b[4:6].hex()}: {b.hex()}")
            if b[4:6] == b"\x00\x00" and not b[0] & 0x04 and os.environ.get("DRGATE_PROBE_ECHO", "1") == "1":
                # step 0000: sent every 5 s by the client's link timer (libGame.so+0x3db4870), the
                # same bytes each time within a session. Echoed with bit 2 set, like the real
                # server's own step-0000 datagram; whether the client needs the echo is unconfirmed.
                self.send_raw(bytes([b[0] | 0x04]) + b[1:])
            return
        if len(b) >= 9 and b[4] in (0x85, 0x87):
            return self.fec_piece(b)
        if len(b) >= 20 and b[4] == 0x13:
            # FEC frame seen on some ports: conv(4) 13 kind(1) u16 group, u16 index, u16 header
            # size (20), u32 ts, u32 length, then ordinary segments. Kind 1 carries data; other
            # kinds (parity) are skipped: loopback loses nothing.
            hdr = struct.unpack_from("<H", b, 10)[0]
            ln = struct.unpack_from("<I", b, 16)[0]
            if b[5] == 1 and 20 <= hdr <= len(b):
                self.segments(b[hdr:hdr + ln])
            self.flush()
            return
        self.segments(b)
        self.flush()

    def handshake(self, b):
        conv, step, data = b[:4], b[4:6], b[6:]
        self.log(f"handshake {step.hex()} conv {conv.hex()}")
        if step == b"\xff\x00":
            self.send_raw(struct.pack("<I", CONV_H) + b"\xff\x00" + self.sid + self.cookie)
        elif step == b"\x00\x01":
            self.send_raw(STEP2_CONV + b"\x00\x02" + self.sid + self.cookie2)
        elif step == b"\x00\x03":
            # conv and data as the real server sent them (the client stores the 10 data bytes and
            # echoes them in its control datagrams)
            self.send_raw(STEP4_CONV + b"\x00\x04" + STEP4_DATA + bytes(14))
            self.log("handshake complete")

    def fec_piece(self, b):
        key = (b[4], b[5:7])
        idx = struct.unpack_from("<H", b, 7)[0] & 0x3F
        group = self.fec.setdefault(key, {})
        group[idx] = b[9:]
        joined = b""
        i = 0
        while i in group:
            joined += group[i]
            i += 1
            self.segments(joined, quiet=True)  # parity or partial data is rejected by the checks
        if len(self.fec) > 64:
            self.fec.pop(next(iter(self.fec)))
        self.flush()

    def segments(self, b, quiet=False):
        off = 0
        while off + 24 <= len(b):
            conv = b[off:off + 4]
            cmd, frg, wnd, ts, sn, una, ln = struct.unpack_from("<BBHIIII", b, off + 4)
            if cmd in (ACK, ACK2):  # the client's acks carry len 1 and no data
                ln = 0
            if cmd not in (PUSH, ACK, ACKLIST, ACK2) or ln > len(b) - off - 24 or ln > 65536:
                if not quiet:
                    self.log(f"unknown segment cmd {cmd:#x} ({len(b) - off} bytes): {b[off:off + 200].hex()}")
                return
            data = b[off + 24:off + 24 + ln]
            off += 24 + ln
            self.conv = conv
            self.ack_upto(una)
            if cmd == PUSH:
                self.pending_acks.append((ts, sn))
                if sn >= self.rcv_nxt and sn not in self.rcv_buf:
                    self.rcv_buf[sn] = (frg, data)
            elif cmd in (ACK, ACK2):
                self.snd_buf.pop(sn, None)
        while self.rcv_nxt in self.rcv_buf:
            frg, data = self.rcv_buf.pop(self.rcv_nxt)
            self.rcv_nxt += 1
            self.frags += data
            if frg == 0:
                msg, self.frags = self.frags, b""
                self.message(msg)

    def ack_upto(self, una):
        for sn in [s for s in self.snd_buf if s < una]:
            del self.snd_buf[sn]

    # ---- KCP output ----
    def seg(self, cmd, frg, ts, sn, data=b""):
        return struct.pack("<I", CONV_C) + struct.pack("<BBHIIII", cmd, frg, 128, ts, sn, self.rcv_nxt, len(data)) + data

    def flush(self):
        out = b""
        for ts, sn in self.pending_acks:
            out += self.seg(ACK, 0, ts, sn)
        self.pending_acks = []
        t = now_ms()
        for sn in sorted(self.snd_buf):
            ent = self.snd_buf[sn]
            if ent[1] is None or (t - ent[1]) & 0xFFFFFFFF > 300:
                if len(out) + len(ent[0]) > 1200 and out:
                    self.send_raw(out)
                    out = b""
                out += ent[0]
                ent[1] = t
                ent[2] += 1
        if out:
            self.send_raw(out)

    def send_message(self, msg):
        parts = [msg[i:i + MSS] for i in range(0, len(msg), MSS)] or [b""]
        for k, p in enumerate(parts):
            sn = self.snd_nxt
            self.snd_nxt += 1
            self.snd_buf[sn] = [self.seg(PUSH, len(parts) - 1 - k, now_ms(), sn, p), None, 0]
        self.flush()

    # ---- RPC ----
    def call(self, method, body=b""):
        idx = CLIENT[method]
        frame = struct.pack("<IH", 2 + len(body), idx) + body
        self.log(f"-> {method} ({len(body)} bytes) {body[:64].hex()}")
        if self.zc:  # one zstd stream for the whole channel, flushed at every message
            frame = self.zc.compress(frame, zstd.ZstdCompressor.FLUSH_BLOCK)
        self.send_message(self.tx.crypt(frame) if self.tx else frame)

    def message(self, msg):
        if self.rx:
            msg = self.rx.crypt(msg)
        if self.zd:
            try:
                msg = self.zd.decompress(msg)
            except zstd.ZstdError as e:
                self.log(f"zstd: cannot decompress a {len(msg)}-byte message ({e}): {msg[:32].hex()}")
                return
        self.inbuf += msg
        while len(self.inbuf) >= 6:
            n, idx = struct.unpack_from("<IH", self.inbuf)
            if n < 2 or n > 1 << 24:
                self.log(f"bad RPC frame header {self.inbuf[:16].hex()}: stream lost")
                self.inbuf = b""
                return
            if len(self.inbuf) < 4 + n:
                return
            body = self.inbuf[6:4 + n]
            self.inbuf = self.inbuf[4 + n:]
            if idx == TO_GAME:
                self.game_message(body)
            else:
                self.rpc(idx, body)

    def game_message(self, data):
        i = 0
        while i + 6 <= len(data):
            n, m = struct.unpack_from("<IH", data, i)
            body = data[i + 6:i + 4 + n]
            i += 4 + n
            name = GAME_SERVICE[m] if m < len(GAME_SERVICE) else f"method {m}"
            handler = getattr(self, "on_game_" + name, None)
            if name == "update_pos_info":
                self._dispatch_position(body, handler)
            elif handler:
                handler(pb_parse(body))
            else:
                self.log(f"<- game {name} ({len(body)} bytes) {body[:96].hex()}")

    def on_game_ping(self, f):
        """Ping{clientid, entityid, stamp} every 2 s once in a space; echoed through IGateClient.ping
        (PlayerSystemComponent.on_protobuf_ping). Unanswered, the client decides the network is
        lagging and ends with "Network unstable" (error 11250)."""
        self.call("ping", pb_field(1, f.get(1, [b""])[0]) + pb_field(2, f.get(2, [b""])[0]) +
                  pb_field(3, f.get(3, [0])[0]))

    def on_game_entity_method(self, f):
        """AreaMessage from the client: an entity calling a method of its server-side twin."""
        eid = f.get(1, [b""])[0]
        meth = pb_parse(f.get(3, [b""])[0])
        md5 = meth.get(1, [b""])[0]
        index = unzigzag(meth[2][0]) if 2 in meth else None
        name = md5.decode(errors="replace") if md5 else RPC_NAMES.get(index, f"#{index}")
        args = []
        if 11 in f:
            args = mpack.unpack(f[11][0])
        extra = {k: v for k, v in f.items() if k not in (1, 2, 3, 5, 6, 9, 11)}
        self.log(f"<- {eid.decode(errors='replace')}.{name}({', '.join(repr(a)[:80] for a in args)})"
                 + (f" other fields {extra}" if extra else ""))
        handler = getattr(self, "cs_" + name.replace(".", "__"), None)  # "Comp.Method" -> cs_Comp__Method
        member = self.haven_member
        if member and name == "Space.OnTeleportDone":
            if eid != member.eid or member.teleported:
                return
        if handler:
            handler(eid, *args)
        # Compose with a map's own arrival handler (for example NPC population).
        if member and self.haven_member is member and eid == member.eid:
            if name == "Space.OnTeleportDone":
                member.teleported = True
                self.haven.ready(self, eid)
            elif name == "AvatarLogin.OnLoginProcessComplete":
                self.haven.ready(self, eid)

    def entity_call(self, name, *args, eid=None):
        """Call a method of a client entity (IGateClient.entity_method, AreaMessage MT_GAME_CLIENT)."""
        eid = eid or self.entity_id
        if (self.haven and self._haven_avatar and eid == self._haven_avatar[0]
                and name == os.environ.get("DRGATE_TELEPORT", "OnTeleportIn") and len(args) >= 3):
            # Mission and save handlers may have replaced the spawn with a checkpoint.
            args = self.haven.teleport(self, args)
        RPC_NAMES.setdefault(rpc_index(name), name)
        body = (pb_field(1, eid) + pb_field(2, self.guids[eid]) + pb_field(3, pb_field(2, zigzag(rpc_index(name)))) +
                pb_field(6, 1) + pb_field(9, 1) + pb_field(11, mpack.pack(list(args))))
        self.log(f"-> {eid.decode()}.{name}({', '.join(repr(a)[:80] for a in args)})")
        self.call("entity_method", body)

    # ---- server-side Account (Client/Login/Account.py on the client) ----
    def cs_ReqClientRecorderUploadRate(self, eid):
        self.entity_call("RefreshClientRecorderUploadRate", 0)

    def cs_ReqCreateAvatar(self, eid, prefab_id, name, param):
        """Character creation (START). The reply is Account.OnCreateAvatarResult(erroCode, roleId);
        0 = UConst.CreateAvatarDefines.CREATE_AVATAR_SUCC (assumed). The character is kept in
        runtime/gate_db.json and listed by GameDBAvatarsRet at the next login."""
        # roleId is an int in the RPC (a str fails the client's conversion; it calls str(roleId)) and
        # a str in the character list (LoginManager.OnAvatarDataPushed: strRoleid = v["roleid"]);
        # ten digits (Account._IsTenDigitNumber).
        roleid = random.randrange(10 ** 9, 10 ** 10)
        avatar = dict(param, roleid=str(roleid), name=name, prefabID=prefab_id, login_step=LOGIN_STEP_DONE,
                      tutorial_complete=False, first_game=True, createTime=int(time.time()))
        DB.add_avatar(avatar)
        self.entity_call("OnCreateAvatarResult", 0, roleid)
        self.avatar_login(roleid)

    def cs_ReqAvatarLogin(self, eid, uid, *rest):
        """Log in with an existing character: Account.OnLoginAvatarResult(erroCode, roleId,
        detailStr), 0 = LoginAvatarDefines.LOGIN_AVATAR_SUCC (assumed)."""
        if self.haven:
            try:
                uid = int(uid)
            except (TypeError, ValueError, OverflowError):
                return
            if str(uid) not in DB.avatars():
                self.log("Haven: ignoring unknown character")
                return
            if self.haven_member and self.haven_member.role == uid:
                return
        self.entity_call("OnLoginAvatarResult", 0, int(uid), "")
        self.avatar_login(int(uid))

    def avatar_login(self, roleid):
        """Experimental: create the player's entity (PlayerAvatar). DRGATE_AVATAR=0 turns it off."""
        if self.haven:
            self.haven.leave(self, clear_view=True)
        if os.environ.get("DRGATE_AVATAR", "1") == "1":
            avatar = DB.avatars().get(str(roleid), {})
            props = {"charid": avatar.get("prefabID", ""), "name": avatar.get("name", ""),
                     "uid": int(roleid), "aid": 1,
                     "bodyType": avatar.get("bodyType", 0), "voice": avatar.get("voice", 0),
                     "pronoun": avatar.get("pronoun", 0), "level": 1,
                     # MainBloodNewUI.SetHpProgress divides by maxhp
                     "hp": 100.0, "maxhp": 100.0, "shield": 100.0, "maxshield": 100.0,
                     # the playable character (ReliquaryData key); skills and jumps come from it
                     "Reliquary_nowReliquaryID": int(os.environ.get("DRGATE_RELIQUARY", "108"))}
            if self.haven:
                # An experimental property override must not alias two characters.
                props["uid"] = int(roleid)
                # The old roster has already been cleared. Keep unrelated entities.
                previous = getattr(self, "avatar_id", None)
                if previous is not None:
                    self.guids.pop(previous, None)
            self.avatar_id = self.area_create(os.environ.get("DRGATE_AVATAR_CLASS", "PlayerAvatar"), props)
            spaceno = int(os.environ.get("DRGATE_SPACENO", "100101"))
            if spaceno:
                # Experimental: PlayerAvatar.TeleportIn(spaceno, spaceid, position, direction,
                # pitchAngle, exData, checkSpace) loads a map on the client.
                self.entity_call(os.environ.get("DRGATE_TELEPORT", "OnTeleportIn"), spaceno, base64.b64encode(object_id()).decode(), SPAWN, 0.0, 0.0, {},
                                 eid=self.avatar_id)

    # ---- opt-in Haven player visibility ----
    def _dispatch_position(self, body, handler):
        # Dispatch the same accepted sample to the existing map/mission handler.
        if self._haven_retired or (not self.haven_member and not handler):
            return
        fields = pb_parse(body)
        if self.haven_member and not self.haven.move(self, fields, pb_parse):
            return
        if handler:
            handler(fields)

    def on_game_client_lose_connection(self, fields):
        if self.haven:
            self.haven.leave(self)

    def show_peer(self, peer, space):
        # A remote character is a spatial entity, never a second local PlayerAvatar.
        self._send_area_entity(os.environ.get("DRGATE_PEER_CLASS", "Avatar"), peer.props,
                               peer.eid, peer.guid, space, peer.position)
        self.call("update_aoi_guid", pb_field(1, self.guids[self.avatar_id]) + pb_field(3, peer.guid))
        self.move_peer(peer)

    def move_peer(self, peer):
        # AoiInfo.pos -> PositionInfo. Send a complete transform even on first sight.
        pos = b"".join(struct.pack("<Bd", (i << 3) | 1, v) for i, v in enumerate(peer.position, 4))
        direction = b"".join(struct.pack("<Bf", (i << 3) | 5, v) for i, v in enumerate(peer.direction, 1))
        info = (pb_field(1, peer.guid) + pb_field(4, pos) + pb_field(5, direction) +
                pb_field(7, peer.stamp) + pb_field(9, peer.eid))
        self.call("update_aoi_info", pb_field(1, info))

    def hide_peer(self, peer):
        self.call("update_aoi_guid", pb_field(1, self.guids[self.avatar_id]) + pb_field(4, peer.guid))
        self.call("destroy_entity", pb_field(3, peer.eid))

    # ---- server-side PlayerAvatar ----
    def cs_System__ClientPing(self, eid, ts, *rest):
        """PlayerSystemComponent: without PlayerSystem.ClientPong(ts) the client counts the link as dead
        (IsTimeOut, DISCONNECT_CHECK_TIME) and shows "Network unstable" (error 11250)."""
        if self.haven and eid and eid not in self.guids:
            return  # delayed ping from a retired avatar
        self.entity_call("PlayerSystem.ClientPong", ts, eid=eid)  # client-side component name

    def cs_System__ClientKeepAlive(self, eid, *rest):
        pass

    def cs_AccountName__FetchNames(self, eid, sex, only_random, language):
        """Character creation asks for suggested names (LoginManager.FetchNames). The reply is
        Account.RefreshRandomNewName(usedNames, randomNames, registerName): randomNames is appended
        to the male or female suggestion list, registerName (if any) pre-fills the field."""
        names = [f"{random.choice(NAME_PARTS[0])}{random.choice(NAME_PARTS[1])}" for _ in range(10)]
        self.entity_call("RefreshRandomNewName", [], names, "")

    def rpc(self, idx, body):
        name = SERVICE[idx] if idx < len(SERVICE) else f"method {idx}"
        self.log(f"<- {name} ({len(body)} bytes) {body[:96].hex()}")
        handler = getattr(self, "on_" + name, None)
        if name == "update_pos_info":
            self._dispatch_position(body, handler)
        elif handler:
            handler(pb_parse(body))

    def on_seed_request(self, f):
        self.seed = random.randrange(1 << 20, 1 << 31)
        self.call("seed_reply", pb_field(1, self.seed))

    def on_session_key(self, f):
        blob = f.get(1, [b""])[0]
        mode, plain = LOGIN_KEY.decrypt(blob)
        if plain is None:
            self.log(f"session key: cannot decrypt {len(blob)} bytes with the emulator's key "
                     "(is the client using it? see 'gate key' in drloader.log)")
            return
        try:
            sk = pb_parse(plain)
        except (IndexError, ValueError):
            self.log(f"session key: RSA padding {mode} gave no SessionKey ({len(plain)} bytes): {plain.hex()}")
            return
        key = sk.get(2, [b""])[0]
        seed = sk.get(3, [None])[0]
        crypto = sk.get(5, [0])[0]
        self.log(f"session key: padding {mode}, {len(key)}-byte key, seed {seed} "
                 f"({'matches' if seed == self.seed else 'DOES NOT match ' + str(self.seed)}), crypto {crypto}")
        self.rx, self.tx = Rc4(key), Rc4(key)
        self.call("session_key_ok")

    def on_connect_server(self, f):
        typ = f.get(2, [0])[0]
        self.log(f"connect_server: type {typ}, clientid {f.get(3, [b''])[0].hex()}, "
                 f"entityid {f.get(4, [b''])[0].hex()}, opt {f.get(6, [None])[0]}")
        if os.environ.get("DRGATE_HOLD_CONNECT"):  # debugging: keep the client waiting
            return
        # Compressed channel. Right after sending connect_server the client calls
        # enable_compressor(True) (AsioGateClient.on_server_connected, zipped_channel = 3 = zstd).
        # With option bit 5 in the handshake (zstd) every later message, both ways, is one zstd
        # stream for the whole session, flushed per message, then RC4: the client feeds each
        # decrypted KCP message to ZSTD_decompressStream.
        if SESSION_FLAGS_WORD & 0x20:
            self.zc, self.zd = zstd.ZstdCompressor(), zstd.ZstdDecompressor()
        self.call("connect_reply", pb_field(2, 1))  # ConnectServerReply.type = CONNECTED
        # The real server sends one control datagram in the handshake format ~2.6 s after the handshake
        # (after the login messages): conv | 0x04 in the first byte, step 0000, ffb968b8e4, then bytes 5-9
        # of the step-4 data. Mirrored here; no visible effect so far (the disconnect after 5 s was
        # the link timeout, fixed by GateSession.keepalive).
        if os.environ.get("DRGATE_CTL0", "1") == "1":
            self.send_raw(CTL0_CONV + b"\x00\x00" + bytes.fromhex("ffb968b8e4") + STEP4_DATA[5:10] + bytes(14))

        if os.environ.get("DRGATE_ENTITY", "Account") not in ("", "none"):
            self.create_player_entity()

    def create_player_entity(self):
        # Experimental: the first server entity (the account). The client's gate handler
        # (AsioGateFirstClient) has no create_entity method, so entities come through
        # area_create_entity (AreaCreateEntityMsg): the native area manager looks the class up by
        # name among those registered with asiocore.regist_class, calls init_from_dict and then
        # on_create_entity. DRGATE_ENTITY=<class> picks the class (default Account; none = off).
        name = os.environ.get("DRGATE_ENTITY", "Account")
        self.entity_id = self.area_create(name)
        if name == "Account" and os.environ.get("DRGATE_LOGIN", "1") == "1":
            self.account_login()

    def area_create(self, cls, props=None, *, spatial=None):
        """Create a client entity of class cls with initial properties props; returns its id."""
        if spatial is not None:
            eid, guid, space = spatial
            self._send_area_entity(cls, props, eid, guid, space)
            return eid
        # Entity ids are text: a BSON ObjectId in base64 (16 characters), like the clientid the client
        # sends in connect_server; the client decodes ids as UTF-8.
        eid = base64.b64encode(object_id())
        guid = self.guids[eid] = random.randrange(1, 1 << 62)
        self._send_area_entity(cls, props, eid, guid)
        if (self.haven and cls == os.environ.get("DRGATE_AVATAR_CLASS", "PlayerAvatar")
                and props and "uid" in props):
            self._haven_avatar = (eid, self.haven.appearance(props))
            self._haven_retired = False
        return eid

    def _send_area_entity(self, cls, props, eid, guid, space=None, position=None):
        if space is None:
            placement = pb_field(4, 1) + pb_field(11, 1)  # global, no space
        else:
            placement = pb_field(4, 0) + pb_field(11, 0) + pb_field(12, space.encode())
        body = pb_field(1, cls.encode()) + pb_field(2, eid) + pb_field(3, guid) + placement
        initial = b""
        if position is not None:
            # Spatial entities carry the initial XYZ in AoiProp.pos before AOI updates.
            xyz = b"".join(struct.pack("<Bf", 13 + 8*i, v) for i, v in enumerate(position))
            initial = pb_field(2, pb_field(1, guid) + pb_field(4, xyz))
        if props and os.environ.get("DRGATE_PROPS_IN", "aoi") == "param":
            body += pb_field(5, prop_item(props))
            if initial:
                body += pb_field(6, pb_field(1, guid) + initial)
        elif props:
            # Entity properties: AoiProp.props, one PropItem {name, value} each, applied by the
            # native area manager before init_from_dict (libGame.so+0x33d6b1b -> +0x3012f30).
            # The param field (5) only becomes the unused bdict argument of init_from_dict.
            # PropItem.oper selects the operation (switch at +0x3012fde); 0 is ignored.
            items = b"".join(pb_field(3, pb_field(1, prop_oper(v)) + pb_field(2, prop_value(k)) + prop_item(v, top=False))
                             for k, v in props.items())
            body += pb_field(6, pb_field(1, guid) + items + initial)
        self.log(f"create {cls} {eid.decode()}")
        self.call("area_create_entity", body)

    def account_login(self):
        """Server side of the account login. First Account.AllowLoginNow(timestamp, zone,
        isFullLogin): it sets the server time zone (TimeUtil.UpdateServerTimezone, a pytz name; the
        player's components need it) and makes the client send its login (LoginSAuth with the
        sauth from the login server, or LoginDirectly / DebugLogin), answered by login_reply."""
        self.entity_call("AllowLoginNow", int(time.time()), SERVER_ZONE, True)

    def cs_LoginSAuth(self, eid, *args):
        self.login_reply()

    def cs_LoginDirectly(self, eid, *args):
        self.login_reply()

    def cs_DebugLogin(self, eid, *args):
        self.login_reply()

    def login_reply(self):
        """Account.OnLogin(sdkUid, access_token, aid), then Account.GameDBAvatarsRet(dictRoles,
        username) with the characters ({roleid: {...}}; empty = none yet), read by
        LoginManager.OnAvatarDataPushed."""
        # aid is an int (AccountManager.OnServerLogin stores it with SetPropInt); a str fails the
        # client's native argument conversion (ConvertError ... [OnLogin]).
        self.entity_call("OnLogin", "local", "local", 1)
        self.entity_call("GameDBAvatarsRet", DB.avatars(), "local")


_oid_counter = random.randrange(1 << 24)


# Our own name generator for character creation suggestions.
NAME_PARTS = (["Ash", "Brin", "Cael", "Dor", "Eri", "Fen", "Gal", "Hale", "Iro", "Jas", "Kel", "Lio",
               "Mar", "Nyx", "Orr", "Pell", "Quin", "Ros", "Sol", "Tam", "Vex", "Wren", "Yor", "Zan"],
              ["a", "en", "ric", "wyn", "eth", "ion", "ara", "ok", "is", "orn", "ell", "ix"])


def prop_value(v):
    """PropValue -> Python (libGame.so+0x3ee1a30): ivalue (1) -> int, fvalue (2) / dvalue (3) ->
    float, svalue (4) -> str, or bytes when isbyte (7) is set."""
    if isinstance(v, bool):
        return pb_field(1, int(v))
    if isinstance(v, int):
        return pb_field(1, v & 0xFFFFFFFFFFFFFFFF)
    if isinstance(v, float):
        return struct.pack("<B", 3 << 3 | 1) + struct.pack("<d", v)
    if isinstance(v, (bytes, bytearray)):
        return pb_field(4, bytes(v)) + pb_field(7, 1)
    return pb_field(4, str(v).encode())


PROP_LIST, PROP_DICT = 44, 45  # PropItem.oper values the client converts to list / dict


# PropItem.oper that assigns an entity property (switch at libGame.so+0x3012f30), by value type:
# 6 int, 7 float, 8 str (an int sent with 8 arrives as str), 9 area_list, 10 area_map.
PROP_INT, PROP_FLOAT, PROP_STR, PROP_ALIST, PROP_AMAP = 6, 7, 8, 9, 10


def prop_oper(v):
    if isinstance(v, (bool, int)):
        return PROP_INT
    if isinstance(v, float):
        return PROP_FLOAT
    if isinstance(v, (list, tuple)):
        return PROP_ALIST
    if isinstance(v, dict):
        return PROP_AMAP
    return PROP_STR


def prop_item(v, top=True):
    """The fields of a PropItem holding v (libGame.so+0x3ee1aa0): oper 45 = dict, its PropDict
    items carry the key in name and the value in their own fields (+0x36cedc0); oper 44 = list,
    one PropItem per element; anything else is the PropValue in value. None is sent as an empty
    item, which the client reads as None."""
    if isinstance(v, dict):
        items = b"".join(pb_field(2, pb_field(2, prop_value(k)) + prop_item(x)) for k, x in v.items())
        return pb_field(1, PROP_DICT) + pb_field(4, items)
    if isinstance(v, (list, tuple)):
        items = b"".join(pb_field(2, prop_item(x)) for x in v)
        return pb_field(1, PROP_LIST) + pb_field(4, items)
    if v is None:
        return b""
    return pb_field(3, prop_value(v))  # (top: unused for now)


# Where the player appears with DRGATE_SPACENO (x, y, z; y is up). The default is a spot on the
# ground of space 100101.
SPAWN = [float(v) for v in os.environ.get("DRGATE_SPAWN", "-31,6,110").split(",")]

# UConst.AvatarLoginStep: M1 10, M2 20, M2Done 29 (opens the role screen), Done 30. The tutorial
# steps are not emulated: characters start as Done.
LOGIN_STEP_DONE = 30


class GateDb:
    """The emulator's saved state (characters), a JSON file in runtime/."""
    def __init__(self, path):
        self.path = path
        self.data = {"avatars": {}}
        if os.path.exists(path):
            self.data = json.load(open(path, encoding="utf-8"))

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1)
        os.replace(tmp, self.path)

    def avatars(self):
        for a in self.data["avatars"].values():
            # LoginManager.UploadLoginInfo reads pub_info["teamLevel"/"region"/"name"/"lastOnline"]
            a.setdefault("pub_info", {"teamLevel": 1, "region": 0, "name": a.get("name", ""),
                                      "lastOnline": int(time.time())})
            a.setdefault("region", 0)
            # LoginManager.OnUnDoneAvatarLogin: 0 is not a step ("UnKnown AvatarLoginStep")
            if not a.get("login_step"):
                a["login_step"] = LOGIN_STEP_DONE
        return self.data["avatars"]

    def add_avatar(self, avatar):
        self.data["avatars"][avatar["roleid"]] = avatar
        self.save()


DB = GateDb(os.environ.get("DRGATE_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                                     "runtime", "gate_db.json")))


def object_id():
    """A 12-byte BSON ObjectId: 4-byte time, 5 random bytes, 3-byte counter."""
    global _oid_counter
    _oid_counter = (_oid_counter + 1) & 0xFFFFFF
    return struct.pack(">I", int(time.time())) + os.urandom(5) + _oid_counter.to_bytes(3, "big")


class GateUdp(asyncio.DatagramProtocol):
    def __init__(self):
        self.sessions = {}
        self.haven = None
        if os.environ.get("DRGATE_HAVEN_COOP") == "1":
            from haven import Haven
            self.haven = Haven(base64.b64encode(object_id()).decode(), now_ms)
            for name in ("Space.OnTeleportDone", "AvatarLogin.OnLoginProcessComplete"):
                RPC_NAMES.setdefault(rpc_index(name), name)

    def connection_made(self, transport):
        self.transport = transport
        asyncio.get_running_loop().create_task(self.ticker())

    def datagram_received(self, data, addr):
        if len(data) < 6:
            return
        prefix, payload = data[:6], data[6:]
        port = prefix[4] << 8 | prefix[5]
        if port == 9999:  # latency probe: "n+<ms>" plus padding, echoed back
            self.transport.sendto(data, addr)
            return
        key = (addr, prefix)
        s = self.sessions.get(key)
        if s is None:
            s = self.sessions[key] = GateSession(self, addr, prefix)
            s.log(f"new UDP session from {addr}")
        try:
            s.datagram(payload)
        except Exception as e:  # keep the emulator running
            s.log(f"error {type(e).__name__}: {e}")

    async def ticker(self):
        while True:
            await asyncio.sleep(0.1)
            t = time.monotonic()
            for key, s in list(self.sessions.items()):
                if t - s.last_seen > 120:
                    s.log("session idle for 120 s: dropped")
                    if self.haven:
                        self.haven.leave(s)
                    del self.sessions[key]
                    continue
                if s.snd_buf:
                    s.flush()
                s.keepalive()
