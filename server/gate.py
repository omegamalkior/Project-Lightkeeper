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
import contextlib
import copy
import hashlib
import importlib
import os
import random
import socket
import struct
import subprocess
import sys
import time
import json
import math
from compression import zstd

from progress import Conflict
from progress.game import CharacterStore, GameProfile, _prepare_legacy
from progress.store import StaleWrite

import abilities
import archive
import artifacts
import battlepass
import bounties
import bulwark
import catalysts
import chase
import characters
import chat
import combat
import commander
import commissions
import conditions
import cordon
import draws
import duels
import emanare
import enchant
import enemies
import feats
import fishing
import football
import friends
import handbook
import haven
import highs
import legacy
import leviathan
import mail
import missions
import nine
import mpack
import others
import mutated
import perks
import platforms
import playercard
import prey
import prologue
import quests
import races
import rankings
import relics
import research
import resonance
import rewards
import season
import shops
import social
import shields
import sparrow
import strikes
import synthesis
import talents
import traits
import training
import triumphs
import trove
import wardrobe
import weaponry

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
QUIET = "ReqSyncByClient", "RespSyncByClient"  # not in the log: as long as a ball rolls, ten a second (football.py)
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
# When the live server opened: the worldwide release, 2025-08-28 (UTC). Some schedules of the client (ScheduleData, "4,[ST]09:00:00")
# count the days from there; the raids open on the fourth
OPENED = 1756339200
KEEPALIVE = float(os.environ.get("DRGATE_KEEPALIVE", "1.0"))  # seconds of silence before a keepalive

HS_STEPS = (b"\xff\x00", b"\x00\x01", b"\x00\x02", b"\x00\x03", b"\x00\x04")
PUSH, ACK, ACKLIST, ACK2 = 0x51, 0x56, 0x55, 0x52
MSS = 960


def now_ms():
    return int(time.monotonic() * 1000) & 0xFFFFFFFF


class GateSession(prologue.Prologue, quests.Handlers, handbook.Handlers, season.Handlers, battlepass.Handlers, cordon.Handlers, nine.Handlers,
                  commander.Handlers, strikes.Handlers, football.Handlers, haven.Handlers, bounties.Handlers, fishing.Handlers, rankings.Handlers,
                  training.Handlers, chase.Handlers,
                  sparrow.Handlers, races.Handlers, relics.Handlers, artifacts.Handlers, weaponry.Handlers, prey.Handlers, bulwark.Handlers,
                  archive.Handlers, duels.Handlers, mutated.Handlers, research.Handlers, emanare.Handlers,
                  enchant.Handlers, resonance.Handlers, catalysts.Handlers, synthesis.Handlers, social.Handlers, playercard.Handlers,
                  mail.Handlers, commissions.Handlers, wardrobe.Handlers, triumphs.Handlers, chat.Handlers, others.Handlers, friends.Handlers):
    def __init__(self, proto, addr, prefix):
        self.proto, self.addr, self.prefix = proto, addr, prefix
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
        self.scripts, self.people, self.free = [], set(), set()  # level scripts and characters of the place, and those of them that move
        self.arrived = False  # the player stands in the place (OnTeleportDone), no longer on the way
        self.settled = False  # and the loading screen is gone (OnTeleportDoneSec)
        self.filled = None  # the space that has its characters and enemies
        self.in_space = {}  # entity id -> its area_create_entity message, for the entities of the place
        self.landed = True  # the player stands on the ground, or is in the air
        self.enemies = enemies.Enemies(self)
        self.combat = combat.Combat(self)
        self.abilities = abilities.Abilities(self)
        self.characters = characters.Characters(self)
        self.rewards = rewards.Rewards(self)
        self.shops = shops.Shops(self)
        self.draws = draws.Draws(self)
        self.quests = quests.Quests(self)
        self.handbook = handbook.Handbook(self)
        self.mail = mail.Mail(self)
        self.commissions = commissions.Commissions(self)
        self.wardrobe = wardrobe.Wardrobe(self)
        self.season = season.Season(self)
        self.triumphs = triumphs.Triumphs(self)
        self.battlepass = battlepass.BattlePass(self)
        self.cordon = cordon.Cordon(self)
        self.commander = commander.Commander(self)
        self.highs = highs.Highs(self)
        self.nine = nine.Nine(self)
        self.prey, self.legacy, self.bulwark = prey.Prey(self), legacy.Legacy(self), bulwark.Bulwark(self)
        self.leviathan, self.trove, self.research = leviathan.Leviathan(self), trove.Trove(self), research.Research(self)
        self.training = training.Training(self)
        self.perks, self.emanare = perks.Perks(self), emanare.Emanare(self)
        self.enchant, self.resonance = enchant.Enchant(self), resonance.Resonance(self)
        self.catalysts, self.synthesis = catalysts.Catalysts(self), synthesis.Synthesis(self)
        self.playercard = playercard.PlayerCard(self)
        self.archive = archive.Archive(self)
        self.strikes = strikes.Strikes(self)
        self.shields, self.mutated = shields.Shields(self), mutated.Mutated(self)
        self.race = races.Race(self)
        self.football = football.Football(self)
        self.haven = haven.Haven(self)
        self.others = others.Others(self)
        self.over = False
        self.bounties = bounties.Bounties(self)
        self.fishing = fishing.Fishing(self)
        self.duels = duels.Duels(self)
        self.sparrow = sparrow.Sparrow(self)
        self.platforms = platforms.Platforms(self)
        self.relics = relics.Relics(self)
        self.artifacts, self.feats, self.talents = artifacts.Artifacts(self), feats.Feats(self), talents.Talents(self)
        self.traits = traits.Traits(self)
        self.weaponry = weaponry.Weaponry(self)
        self.conditions = conditions.Conditions(self)
        self.prologue_init()
        self.avatar_id = None  # the player
        path = os.environ.get("DRGATE_CONSOLE", "")
        self.console_at = os.path.getsize(path) if os.path.exists(path) else 0  # how far that file has been read
        self.seed = None
        self.pending_acks = []
        self.last_seen = self.last_tx = time.monotonic()
        self.handshake_done = False
        self.closed = False

    def log(self, msg):
        LOGF(f"[gate {self.name}] {msg}")

    def is_established(self):
        return bool(
            self.handshake_done or self.rcv_nxt or self.snd_nxt or self.rcv_buf
            or self.snd_buf or self.inbuf or self.rx is not None or self.tx is not None
            or self.zc is not None or self.zd is not None or self.seed is not None
            or self.avatar_id is not None or getattr(self, "entity_id", None) is not None
        )

    def close(self):
        self.closed = True
        self.pending_acks.clear()
        self.snd_buf.clear()
        self.rcv_buf.clear()
        self.fec.clear()
        self.frags = b""
        self.inbuf = b""

    def send_raw(self, payload):
        if getattr(self, "closed", False):
            return
        transport = getattr(getattr(self, "proto", None), "transport", None)
        if transport is None:
            return
        is_closing = getattr(transport, "is_closing", None)
        if is_closing and is_closing():
            return
        self.last_tx = time.monotonic()
        transport.sendto(self.prefix + payload, self.addr)

    def keepalive(self, now=None):
        """The client drops a link that receives nothing for a few seconds (timer at
        libGame.so+0x3db4870: per-link last-receive time against a timeout, then a step-0000
        probe and the disconnect). The real server is never quiet that long; when we have nothing
        to send, repeat the ack of the last segment received."""
        if getattr(self, "closed", False):
            return
        if now is None:
            now = time.monotonic()
        if self.rcv_nxt and now - self.last_tx > KEEPALIVE:
            self.send_raw(self.seg(ACK, 0, now_ms(), self.rcv_nxt - 1))

    # ---- datagrams from the client ----
    def datagram(self, b):
        if self.over:  # somebody else plays this character now
            return None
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
            self.handshake_done = True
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
        if getattr(self, "closed", False):
            return
        out = bytearray()
        if self.pending_acks:
            for ts, sn in self.pending_acks:
                ack = self.seg(ACK, 0, ts, sn)
                if len(out) + len(ack) > 1200 and out:
                    self.send_raw(bytes(out))
                    out.clear()
                out += ack
            self.pending_acks = []
        if self.snd_buf:
            t = now_ms()
            for sn in sorted(self.snd_buf):
                ent = self.snd_buf[sn]
                if ent[1] is None or (t - ent[1]) & 0xFFFFFFFF > 300:
                    if len(out) + len(ent[0]) > 1200 and out:
                        self.send_raw(bytes(out))
                        out.clear()
                    out += ent[0]
                    ent[1] = t
                    ent[2] += 1
        if out:
            self.send_raw(bytes(out))

    def send_message(self, msg):
        parts = [msg[i:i + MSS] for i in range(0, len(msg), MSS)] or [b""]
        for k, p in enumerate(parts):
            sn = self.snd_nxt
            self.snd_nxt += 1
            self.snd_buf[sn] = [self.seg(PUSH, len(parts) - 1 - k, now_ms(), sn, p), None, 0]
        self.flush()

    # ---- RPC ----
    def call(self, method, body=b"", quiet=False):
        if getattr(self, "closed", False):
            return
        idx = CLIENT[method]
        frame = struct.pack("<IH", 2 + len(body), idx) + body
        if not quiet:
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
            if n < 2 or i + 4 + n > len(data):
                self.log(f"bad game RPC frame header (len={n}, remaining={len(data) - i}): dropped")
                return
            body = data[i + 6:i + 4 + n]
            i += 4 + n
            name = GAME_SERVICE[m] if m < len(GAME_SERVICE) else f"method {m}"
            handler = getattr(self, "on_game_" + name, None)
            if handler:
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
        elif 4 in f:  # AreaMessage.param: the arguments as a PropItem (with bytes, vectors or many floats)
            args = prop_read(f[4][0]) or []
        extra = {k: v for k, v in f.items() if k not in (1, 2, 3, 4, 5, 6, 9, 11)}
        if name not in QUIET:
            self.log(f"<- {eid.decode(errors='replace')}.{name}({', '.join(repr(a)[:LOG_ARG] for a in args)})"
                     + (f" other fields {extra}" if extra else ""))
        handler = getattr(self, "cs_" + name.replace(".", "__"), None)  # "Comp.Method" -> cs_Comp__Method
        if handler:
            handler(eid, *args)

    def entity_call(self, name, *args, eid=None):
        """Call a method of a client entity (IGateClient.entity_method, AreaMessage MT_GAME_CLIENT)."""
        eid = eid or self.entity_id
        RPC_NAMES.setdefault(rpc_index(name), name)
        body = (pb_field(1, eid) + pb_field(2, self.guids[eid]) + pb_field(3, pb_field(2, zigzag(rpc_index(name)))) +
                pb_field(6, 1) + pb_field(9, 1) + pb_field(11, mpack.pack(list(args))))
        if name not in QUIET:
            self.log(f"-> {eid.decode()}.{name}({', '.join(repr(a)[:LOG_ARG] for a in args)})")
        self.call("entity_method", body, quiet=name in QUIET)

    # ---- server-side Account (Client/Login/Account.py on the client) ----
    def cs_ReqClientRecorderUploadRate(self, eid):
        self.entity_call("RefreshClientRecorderUploadRate", 0)

    def cs_ReqCreateAvatar(self, eid, prefab_id, name, param):
        """Character creation (START). The reply is Account.OnCreateAvatarResult(erroCode, roleId);
        0 = UConst.CreateAvatarDefines.CREATE_AVATAR_SUCC (assumed). The character is kept in
        runtime/gate_db.json and listed by GameDBAvatarsRet at the next login."""
        try:
            roleid = DB.create_avatar(prefab_id, name, param)
        except (ValueError, OSError, Conflict):
            self.entity_call("OnCreateAvatarResult", 1, 0)
            return
        self.entity_call("OnCreateAvatarResult", 0, roleid)
        self.avatar_login(roleid)

    def cs_ReqAvatarLogin(self, eid, uid, *rest):
        """Log in with an existing character: Account.OnLoginAvatarResult(erroCode, roleId,
        detailStr), 0 = LoginAvatarDefines.LOGIN_AVATAR_SUCC (assumed)."""
        role = DB.resolve_avatar_id(uid)
        if role is None:
            self.entity_call("OnLoginAvatarResult", 1, 0, "Unknown character")
            return
        self.entity_call("OnLoginAvatarResult", 0, int(role), "")
        self.avatar_login(int(role))

    def avatar_login(self, roleid):
        """Experimental: create the player's entity (PlayerAvatar). DRGATE_AVATAR=0 turns it off."""
        self.take_over(str(roleid))
        if os.environ.get("DRGATE_AVATAR", "1") == "1":
            self.avatar = avatar = DB.avatars().get(str(roleid), {})
            step = avatar.get("login_step", LOGIN_STEP_DONE)
            mission = step == LOGIN_STEP_M1
            # who plays: a new account starts as Wolf (docs/prologue.md). DRGATE_RELIQUARY: somebody else, for experiments
            role = characters.WOLF if mission else avatar.get("role", characters.WOLF)
            if os.environ.get("DRGATE_RELIQUARY"):
                role = "h" + os.environ["DRGATE_RELIQUARY"]
            # Role_roleID, Role_roleData: without them Ghost -> Characters fails in
            # CharacterListUI.UpdateCurRoleReliquaryRedDot (roleID '')
            props = {**self.characters.props(roleid, role, alone=mission), "name": avatar.get("name", ""),
                     "uid": int(roleid), "aid": 1, "voice": avatar.get("voice", 0),
                     "pronoun": avatar.get("pronoun", 0), "level": 1,
                     # MainBloodNewUI.SetHpProgress divides by maxhp
                     "hp": 100.0, "maxhp": 100.0, "shield": 100.0, "maxshield": 100.0,
                     "camp": 2,  # UConst.CampRelation: without it, the enemies' health bars are green
                     "aoiLevels": [0],  # of the things that he sees; a strike can hide parts of the scene only in these
                     # current season (issue #27): without it the player stays in the pre-season,
                     # whose title picture is missing; 6 = Season of Revival, 7 = Season of
                     # Afterglow, live since 2026-12-24
                     "TowerDefense_scheAffixID": bulwark.schedule(),
                     "Season_seasonID": SEASON,
                     "Season_showedSeasonID": avatar.get("showedSeasonID", 0),
                     # and its battle pass, whose shop fails without it (BattlePassShopUI); the live server's number
                     "Seasonpass_seasonID": SEASON_PASS,
                     "Guide_triggeredTutor": dict.fromkeys(avatar.get("guides", []), True),
                     "Guide_likeGuideInfo": {"triggerCnt": 1000},  # never ask for a review in the app store
                     # The activities (FunOpenData "Gameplay") are open. Elsewhere a missing state means open
                     # too, but not in ActivityMainUIProxy, and not for the pages of the Characters screen. The rewards
                     # that the activities preview (RewardDetail) begin at 1.
                     "FunctionOpen_funStateDict": {**dict.fromkeys((2015, *relics.PAGES), 0), **self.handbook.functions()},
                     "Reward_rewardLevel": 1,
                     "Gameplay_finishGameplays": {int(k): v for k, v in avatar.get("finished", {}).items()},
                     # the butterflies the player has touched
                     "Destination_offlineBoxRecord": dict.fromkeys(avatar.get("collected", []), 1)}
            props["AvatarLogin_step"] = step
            if mission:  # as a later change, its listeners fail: there is no space yet
                props["Dungeon_dgNo"] = PROLOGUE_M1
                props.update(prologue.skills(later=[prologue.FLAMES_SKILL]), **prologue.HEALTH)
                # the weapons he finds on the way are in the backpack already, in no slot (Prologue.give_weapon)
                found = loadout(roleid, int(role[1:]), [prologue.RIFLE, prologue.LAUNCHER, prologue.SWORD])
                props.update(Equip_weaponUid={"kinetic": "", "energy": "", "superability": ""},
                             Backpack_weaponData=found["Backpack_weaponData"])
                if avatar.get("prologue_step"):
                    props["AvatarLogin_isM1VideoEnd"] = True  # not the narrated intro again
            props.update(self.rewards.props(props), **self.combat.props(), **self.shops.props(), **self.draws.props(), **self.quests.props(),
                         **self.handbook.props(), **self.weaponry.props())
            eid = base64.b64encode(object_id())
            props.update(strikes.team(eid.decode(), avatar, role))
            self.weapons = props["Backpack_weaponData"]
            if not mission:
                self.characters.ready(props)
                props.update(**self.bounties.props(), **self.strikes.props(), **self.fishing.props(), **self.relics.props(props),
                             **self.duels.props(), **self.mutated.login(),
                             **self.artifacts.login(), **self.wardrobe.props(props), **self.sparrow.props(props), **self.research.props(), **self.emanare.props(),
                             **self.enchant.props(), **self.resonance.props(), **self.catalysts.props(), **self.synthesis.props())
                props.update(self.season.props())  # after all that its quests can ask for
                props.update({**self.battlepass.props(), **self.cordon.props(), **self.nine.props(), **self.commander.props(), **self.archive.props(),
                              **self.playercard.props(), **self.commissions.props(), **self.triumphs.props(),
                              "Gameplay_highRewardDict": self.highs.all(),
                              "Gameplay_mutatorWish": {int(k): wish for k, wish in avatar.get("wishes", {}).items()}})
            props.update(self.chat_props())
            # Bare hands are a weapon too, in a slot of their own. The client shows the player when he has a weapon in his hands.
            # In Haven, and before the first weapon in the first mission, it takes these
            props["Backpack_tempWeaponData"] = {BARE_HANDS: dict(weapon_record(BARE_HANDS, BARE_HANDS, int(time.time())),
                                                                 bulletNumMask=25)}  # loaded, or the client reloads them for ever
            props["Equip_weaponUid"][NO_WEAPON] = BARE_HANDS
            props["Equip_showWeaponItems"] = {NO_WEAPON: {"weaponID": BARE_HANDS}}
            props["Weapon_usingSlot"] = NO_WEAPON
            # DRGATE_PROPS: extra or replaced properties as a JSON object, for experiments
            props.update(json.loads(os.environ.get("DRGATE_PROPS") or "{}"))
            self.others.login(props)
            self.avatar_id = self.area_create(os.environ.get("DRGATE_AVATAR_CLASS", "PlayerAvatar"), props, eid)
            self.entity_call("ServerOpenTimestamp", OPENED, SERVER_ZONE, "", eid=eid)  # first: the client remembers what is open
            self.shops.open()
            self.draws.open()
            # What the parts have put into the save at this login. Unsaved, it would be in the way of the store's check at the
            # first real save: after another writer's change (server/equip_primary.py) only the season marker can be saved.
            DB.save()
            if mission:
                reached = avatar.get("prologue_step")
                self.enter_dungeon(PROLOGUE_M1, prologue.STORY[prologue.checkpoint(reached)]["back"] if reached else None)
            else:
                try:
                    spaceno = int(os.environ.get("DRGATE_SPACENO", str(DEFAULT_HAVEN_SPACE)))
                except ValueError:
                    self.log("Skipping map entry: invalid DRGATE_SPACENO")
                    return
                if spaceno:
                    try:
                        position = spawn_position(spaceno)
                    except ValueError as error:
                        self.log(f"Skipping map entry: {error}")
                        return
                    self.enter_space(spaceno, position, 0.0)

    def enter_dungeon(self, dungeon, start=None, **more):
        """Experimental: a dungeon (DungeonData) is a space plus {"dungeon": id} in exData. The client
        plays its startVideoData by itself (VideoController.TryDungeonStartMovie). start: position and yaw.
        more: other exData."""
        spaceno = game_table("DungeonData").get(str(dungeon), {}).get("spaceno")
        place = game_table("SpaceData").get(str(spaceno))
        if place is None:
            self.log(f"dungeon {dungeon}: DungeonData and SpaceData are missing in runtime/tables (tools/tables.py)")
            return
        x, y, z, yaw = place["location"][0][:4]
        position, yaw = start or prologue.begin(dungeon) or ([x, y, z], yaw)
        self.enter_space(spaceno, list(position), yaw, {"dungeon": dungeon, **more})

    def enter_space(self, spaceno, position, direction, ex_data=None, out=False):
        """Experimental: PlayerAvatar.TeleportIn(spaceno, spaceid, position, direction, pitchAngle,
        exData, checkSpace) loads a map on the client. It also works while the player is in another
        space, or elsewhere in the same one."""
        leaving = getattr(self, "in_space", None) or {}
        out = out or bool(self.race.data) or bool(ex_data and ex_data.get("isMatchEnter"))
        self.spaceno, self.space_id, self.arrived, self.settled = spaceno, base64.b64encode(object_id()).decode(), False, False
        self.position, self.in_space = tuple(position), {}  # the client only tells it when the player moves
        self.dungeon = (ex_data or {}).get("dungeon")
        self.begin_mission(self.dungeon)
        self.perks.reset()
        self.feats.reset()
        self.traits.reset()
        self.enemies.leave()
        self.strikes.leave()
        self.prey.leave()
        self.legacy.leave()
        self.bulwark.leave()
        self.leviathan.leave()
        self.trove.leave()
        self.training.leave()
        self.race.leave()
        self.football.leave()
        self.haven.leave()
        self.others.reset()
        self.fishing.leave()
        self.duels.leave()
        self.sparrow.leave()
        self.platforms.leave()
        for uid in list(self.rewards.ground):
            self.rewards.remove(uid)
        guids = getattr(self, "guids", None)
        if guids is not None and leaving:
            keep = {getattr(self, "avatar_id", None), getattr(self, "entity_id", None)}
            for eid in leaving:
                if eid not in keep:
                    guids.pop(eid, None)
        if self.scripts:  # the client drops everything of the old place by itself
            self.set_props(self.avatar_id, {name: {} for name in PLACE_MAPS})
            self.scripts = []
        self.people, self.free = set(), set()  # also when the old place had no level scripts
        if out:
            # a player who goes to a match leaves first: the menus close, and the loading screen shows who comes (matchData). On the way
            # out of a race or the Legendary Campaign its display closes
            self.entity_call("OnTeleportOut", spaceno, position, direction, ex_data or {}, eid=self.avatar_id)
        self.entity_call(os.environ.get("DRGATE_TELEPORT", "OnTeleportIn"), spaceno, self.space_id,
                         position, direction, 0.0, ex_data or {}, eid=self.avatar_id)

    def join_scripts(self):
        """The part of a place that every player has a copy of. The client creates it on its own, for the
        level scripts (SpaceData) that the player takes part in (joinEtsData): chests and butterflies
        (DestinationComponent, OfflineTreasureBoxData) and the bystanders (OfflineObjMgr,
        OfflineStaticNpcData). For sounds and areas, it wants to know which ones: the entity keys
        (ClientOfflineLogicComponent)."""
        place = game_table("SpaceData").get(str(self.spaceno), {})
        dungeon = game_table("DungeonData").get(str(self.dungeon), {}) if self.dungeon else {}
        self.scripts = [s for key in ("commonSpaceEvents", "serverSpaceEvents", "serverSpaceTaskOppositePhaseEvents")
                        for s in place.get(key, [])] + dungeon.get("startEvent", [])
        shut = missions.shut(self.mission) if self.mission and self.mission not in prologue.MISSIONS else ()
        if leviathan.raid(self.dungeon):  # its map is one of the open world, whose areas are in the way
            self.scripts, shut = dungeon["startEvent"], leviathan.shut(self.dungeon)
        for name, table in PLACE_MAPS.items():
            entities = game_table(table) if table else {}
            self.set_map(self.avatar_id, name, {s: [key for key in entities[s] if key not in shut] if table else 1
                                                for s in self.scripts if not table or s in entities})

    def show_people(self):
        """The characters of a place belong to its level scripts (SpaceData, serverSpaceEvents) and are
        entities of the server (NpcEtsExportData); their looks, name and icon come from NpcPrefab."""
        scripts = level_scripts(self.spaceno)
        if not scripts:
            return
        cast = self.quests.everybody()  # who is somewhere else because of a quest is not in his usual place as well
        places = combat.table("DestinationMapData")
        # the pins of this place, once for all of them (create_character turns each to the nearest one)
        self._pins = [pos for p in (places.values() if isinstance(places, dict) else ())
                      if isinstance(p, dict) and p.get("transportSpace") == self.spaceno
                      and (pos := _pin_position(p, prefer_override=False)) is not None]
        try:
            for key, npc in game_table("Ets2Data/NpcEtsExportData").items():
                if npc["etsName"] in scripts and cast.get(npc["prefabID"], key) == key:
                    self.create_character(npc)
        finally:
            self._pins = None

    def create_character(self, npc, quest=False, pins=None):
        """Create one of NpcEtsExportData. quest: he is there for a quest, which says what one can do with him, and not in
        his usual place: Radegast stands (NpcPrefab), he only sits on his throne (NPC_MOVES)."""
        prefab, places = combat.table("BasePrefab/NpcPrefab").get(npc["prefabID"]), combat.table("DestinationMapData")
        if prefab is None:
            return None
        x, y, z = npc["position"]
        yaw = npc.get("yaw", NPC_YAW.get(npc["entityKey"], NPC_YAW.get(npc["prefabID"])))
        if yaw is None:  # towards the nearest pin
            if pins is None:
                pins = getattr(self, "_pins", None)
            if pins is None:
                pins = [pos for p in (places.values() if isinstance(places, dict) else ())
                        if isinstance(p, dict) and p.get("transportSpace") == self.spaceno
                        and (pos := _pin_position(p, prefer_override=False)) is not None]
            to = min(pins, key=lambda p: math.dist((x, z), (p[0], p[2])), default=(x, y, z + 1))
            yaw = math.degrees(math.atan2(to[0] - x, to[2] - z))
        choices = []
        if not quest:
            choices = NPC_CHOICES.get(npc["prefabID"], [])
            pin = places.get(npc["mapDataID"] or prefab["Property"].get("mapDataID")) if isinstance(places, dict) else None
            if isinstance(pin, dict) and "destinyCard" in pin.get("functionType", []) and DUEL not in choices:
                choices = [DUEL, *choices]
            if not combat.table("VendorItem"):  # the other shops say that they are closed, the card shop fails (CardBattleShopUI)
                choices = [c for c in choices if c[1] != "EnterCardShop"]
            if not combat.table("BasicDailyTaskData"):
                choices = [c for c in choices if c != commissions.CHOICE]
        # with showWeapon (the default) they stand as if they held a rifle; with belongEtsName and
        # entityKey the client finds them in its own copy of the level script (ParseEtsDataMgr): their
        # voice lines, the camera and how near one has to be to talk to them
        eid = self.create_in_space("Npc", dict(
            prefab["Property"], prefabID=npc["prefabID"], belongEtsName=npc["etsName"], entityKey=npc["entityKey"],
            rotation=[0.0, yaw, 0.0], showWeapon=False, Interact_cfgs=[interact_cfg(*c) for c in choices],
            **npc_moves(None if quest else npc["prefabID"], prefab["Conf"]["loopAnim"])), (x, y, z))
        self.people.add(eid)
        self.duels.meet(eid, npc, prefab)
        if not quest:
            self.quests.standing[eid] = f"{npc['etsName']}_{npc['entityKey']}"
        return eid

    def create_in_space(self, cls, props, position, eid=None):
        """Create an entity of class cls in the place the player is in, with this id or a new one. Where it looks (the property
        "rotation", in degrees) also comes with its place, in radians. Most classes do well without that, but the goals of the football
        do not."""
        eid = eid or base64.b64encode(object_id())
        guid = self.guids[eid] = random.randrange(1, 1 << 62)
        xyz = b"".join(struct.pack("<Bf", i << 3 | 5, v) for i, v in enumerate(position, 1))
        turn = struct.pack("<Bf", 1 << 3 | 5, math.remainder(math.radians((props.get("rotation") or (0, 0, 0))[1]), math.tau))
        place = pb_field(2, pb_field(1, guid) + pb_field(4, xyz) + pb_field(5, turn))  # AoiProp.pos: PositionInfo
        # type 0 = CT_ENTITY, an entity of the space spaceid (field 12)
        self.in_space[eid] = (pb_field(1, cls.encode()) + pb_field(2, eid) + pb_field(3, guid) + pb_field(4, 0) +
                              pb_field(6, aoi_prop(guid, props) + place) + pb_field(12, self.space_id.encode()))
        self.call("area_create_entity", self.in_space[eid])
        return eid

    def cs_Space__RefreshAoiEntityListToClient(self, eid, missing):
        """The client has lost entities (GGameController.CheckRequestEntity): when many come at once, soon after
        a travel, some do not get created. It wants them again. But one that was sent just before it asks is not lost,
        only late: a second one would stay there forever, as a ghost. So the first one leaves."""
        for who in missing:
            if self.others.again(who.encode()):
                continue
            if who.encode() in self.in_space:
                self.call("update_aoi_guid", pb_field(1, self.guids[self.avatar_id]) + pb_field(5, self.guids[who.encode()]))
                self.call("area_create_entity", self.in_space[who.encode()])

    # ---- server-side PlayerAvatar ----
    def cs_Map__InteractPin(self, eid, pin, *rest):
        """FAST TRAVEL on the map (RadarMapComponent.TransportInMap); pin is a DestinationMapData key."""
        table = game_table("DestinationMapData")
        to = table.get(pin) if isinstance(table, dict) and isinstance(pin, (str, int)) and type(pin) is not bool else None
        target = pin_target(to)
        if target is not None:
            self.enter_space(*target)
        elif isinstance(to, dict) and "transportSpace" in to:
            self.log(f"fast travel to {pin}: invalid destination record in runtime/tables/DestinationMapData.json")
        else:
            self.log(f"fast travel to {pin}: no such place in runtime/tables/DestinationMapData.json (tools/tables.py)")

    def cs_Space__OnTeleportDone(self, eid, *rest):
        """The player stands in the new space, after the login too, or in another spot of the same one."""
        self.arrived = True
        if self.filled == self.space_id:
            return
        self.filled = self.space_id
        self.chat_place()
        for state in (enemies.IDLE, enemies.ALIVE, enemies.ENTER_SPACE):  # the live server does it at every arrival
            self.entity_call("State.HandleFromRPC", state, eid=self.avatar_id)
        self.rewards.new_day()  # the client leaves out the chests when the player has opened enough of them today
        self.join_scripts()
        self.quests.prepare()
        self.show_people()
        self.furnish()
        self.enemies.arrive()
        self.combat.arrive()
        self.strikes.arrive()
        self.nine.arrive()
        self.race.arrive()
        self.football.arrive()
        self.haven.arrive()
        self.training.arrive()
        self.fishing.arrive()
        self.conditions.arrive()
        self.rewards.arrive()
        self.wardrobe.arrive()
        self.playercard.arrive()
        self.commissions.arrive()
        self.triumphs.arrive()
        self.quests.arrive()
        DB.save()  # as at the login: nothing of the arrival stays unsaved

    def cs_Destination__OnInteractDestEntity(self, eid, key, kind, *rest):
        """The player has opened a chest or touched a butterfly (OfflineTreasureBoxData), and the client has
        removed it. A chest is back after removePickedAvatarTime (600 s), a butterfly (-1) never."""
        box = game_table("Ets2Data/OfflineTreasureBoxData").get(str(key))
        if kind != 1 or box is None:  # UConst.DestClientEntityType: 1 NORMAL_BOX, 2 COLLECTION, 3 COLLECT_DESTRUCTIBLE
            return
        wait = box["removePickedAvatarTime"]
        if wait > 0:
            def mark():
                self.set_attr(eid, ["Destination_normalBoxCDData", key], int(time.time()) + wait)
                asyncio.get_running_loop().call_later(wait, self.set_attr, eid, ["Destination_normalBoxCDData", key], None)
            self.rewards.save_box(box)(mark)
            return
        collected = self.avatar.get("collected")
        if collected and key in collected:
            return
        self.avatar["collected"] = sorted({*(collected or ()), key})
        try:
            notify = self.rewards.save_box(box, save_step=True)
        except Exception:
            if collected is None:
                self.avatar.pop("collected", None)
            else:
                self.avatar["collected"] = collected
            raise
        notify(lambda: self.set_attr(eid, ["Destination_offlineBoxRecord", key], 1))

    def cs_Backpack__ChangeArtifactFragmentIsNewFlag(self, eid, uid, *rest):
        self.rewards.seen(uid)

    def way_back(self, script="", key=""):
        """Where a player comes back, position and yaw: the last checkpoint of a mission or a strike, the nearest spot that an area
        (OfflineLandMineData) names, or else the one for everybody who falls out of the place (fallRebornPos). A table that is
        missing or broken is passed over."""
        if self.back:
            return self.comeback()
        if script and key:
            by_script = game_table("Ets2Data/OfflineLandMineData").get(script)
            area = by_script.get(key) if isinstance(by_script, dict) else None
            if isinstance(area, dict):
                origin = area.get("position")
                if isinstance(origin, (list, tuple)) and len(origin) == 3 and all(
                        type(v) in (int, float) and math.isfinite(v) for v in origin):
                    spots = [
                        spot["landminePos"]
                        for spot in (area.get("revivePosList") or ())
                        if isinstance(spot, dict) and isinstance(spot.get("landminePos"), (list, tuple))
                        and len(spot["landminePos"]) == 3
                        and all(type(v) in (int, float) and math.isfinite(v) for v in spot["landminePos"])
                    ]
                    if spots:
                        angle = area.get("teleportAngle", 0.0)
                        yaw = math.radians(angle) if type(angle) in (int, float) and math.isfinite(angle) else 0.0
                        return min(spots, key=lambda p: math.dist(p, origin)), yaw
        place = game_table("SpaceData").get(str(self.spaceno))
        reborn = place.get("fallRebornPos") if isinstance(place, dict) else None
        if isinstance(reborn, (list, tuple)) and len(reborn) >= 4 and all(  # some have a fifth number
                type(v) in (int, float) and math.isfinite(v) for v in reborn[:4]):
            return list(reborn[:3]), reborn[3]
        return list(SPAWN), 0.0

    def cs_ClientOfflineLogic__OnLeaveVolumeAfterTime(self, eid, script, key, *rest):
        """The player has been in deep water, in an abyss or out of bounds for too long: this is a death."""
        self.combat.fall(*self.way_back(script, key))

    def cs_ClientOfflineLogic__OnLeaveVolumeAfterTimeTeleport(self, eid, script, key, *rest):
        """The same, but an area of this kind only brings the player back."""
        self.teleport(*self.way_back(script, key))

    def cs_AvatarLogin__OnM1VideoEnd(self, eid, *rest):
        """The narrated intro of the first mission is over."""
        self.set_props(self.avatar_id, {"AvatarLogin_isM1VideoEnd": True})

    def cs_AvatarLogin__SelectAvatarFeature(self, eid, body_type, voice, pronoun):
        """The arrow of the body type and voice screen (LoginManager.OnCreateBodyDone)."""
        chosen = {"bodyType": body_type, "voice": voice, "pronoun": pronoun}
        self.avatar.update(chosen)
        self.avatar.setdefault("pub_info", {}).update(chosen)
        DB.save()
        self.set_props(self.avatar_id, chosen)
        if self.avatar.get("login_step") == LOGIN_STEP_M1 and self.step < 0:
            self.next_step()

    def cs_Space__OnTeleportDoneSec(self, eid, *rest):
        self.settled = True
        if self.avatar.get("login_step") == LOGIN_STEP_M1 and self.step < 0:
            if self.avatar.get("prologue_step"):
                self.resume(prologue.checkpoint(self.avatar["prologue_step"]))
            else:
                self.entity_call("OpenUIFromEts", "CreateRoleFastUI", 0, {}, eid=self.avatar_id)
        elif self.equipped and not game_table("SpaceData").get(str(self.spaceno), {}).get("NonCombatArea"):
            self.arm()
            if strikes.HAND not in self.ammo:  # a weapon that he has found stays in his hands
                self.draw(self.slot if self.slot in self.equipped else next(iter(self.equipped)))
            if self.story and self.step < 0:
                self.next_step()
        elif not self.beginner:  # nobody has a weapon in his hands in Haven; in the mission, back at a checkpoint, he keeps them
            self.ammo = {}
        # DRGATE_CALLS: [[method, args...], ...] sent to the player once it is in the place, for experiments
        for name, *args in json.loads(os.environ.get("DRGATE_CALLS") or "[]"):
            self.entity_call(name, *args, eid=self.avatar_id)

    def cs_SuperAbility__OnExitTransform(self, eid, *rest):
        self.trove.surprises.put_down()
        self.acts.drop()
        self.abilities.leave()

    def cs_Role__SwitchRole(self, eid, role, *rest):
        """CHARACTERS -> SELECT."""
        self.characters.take(role)

    def cs_State__GetStateDataFromClient(self, eid, who, *rest):
        """The client asks for the states of an entity it has created (EntityState.RequestInitServerStateData).
        The characters of a place are in the state Interact: only there idleAnim and showWeapon apply. But it holds them where they are
        (CharCtrl.ApplyMotion), so those that move or shoot are in the BattleState."""
        if who.encode() == self.avatar_id:  # without an answer he is in no state at all, and cannot use an ability
            self.entity_call("State.SyncStateData", who, {"activeStateKeys": ["LowerIdle", "UpperIdle"], "activeStateParams": {},
                                                          "suspendStateKeys": [], "suspendStateParams": {}}, eid=self.avatar_id)
        elif who.encode() in self.others.shown:
            self.entity_call("State.SyncStateData", who, others.IDLE, eid=who.encode())
        elif who.encode() in self.monsters or who.encode() in self.parts or who.encode() in self.ships:
            if not self.enemies.waits(who.encode()):
                self.monster_state(eid, who.encode())
                self.enemies.ready(who.encode())
        elif who.encode() in self.people:
            state = "BattleState" if who.encode() in self.free else "Interact"
            self.entity_call("State.SyncStateData", eid.decode(), {"activeStateKeys": ["LowerIdle", state], "activeStateParams": {},
                                                                  "suspendStateKeys": [], "suspendStateParams": {}}, eid=who.encode())
        elif who.encode() not in self.guids:
            self.enemies.ship_comes()

    def cs_SyncEntityLocationInfo(self, eid, *rest):
        """The model of a character is there (Npc.OnSkeletonLoaded), or all of an enemy with turrets (CompositeMonster.LoadFinsh)."""
        if eid == self.zev.eid:
            self.zev.shine()
        else:
            self.enemies.heads(eid)

    def cs_Perception__UpdateCandidateDataPacked(self, eid, who, flags):
        """What an enemy sees, whenever it changes (NonPlayerPerceptionComponent)."""
        if enemy := self.enemies.find(eid):
            self.enemies.look(enemy, flags)

    def cs_Skill__ReportSkillTimelineActionData(self, eid, report, *rest):
        """The blow of an enemy has hit somebody."""
        self.combat.struck(eid, report.get("skillID"), report.get("frameID"), report.get("data", {}).get("hitInfoList", []))

    def cs_MoveAnimation__SyncMoveAnimationPos(self, eid, position, *rest):
        self.enemies.moved(eid, position)

    def cs_Behavior__OnLandedChanged(self, eid, landed, *rest):
        self.landed = landed
        self.touch_ground()

    def cs_Revive__ReqSyncKillInfo(self, eid, *rest):
        self.combat.report()

    def cs_Revive__Revive(self, eid, *rest):
        """The player is dead and has tapped the screen."""
        self.combat.revive()

    def cs_SpaceDrop__PickDrops(self, eid, uids, *rest):
        """The player has walked over something that an enemy has left."""
        for uid in uids:
            self.rewards.pick_up(uid)

    def cs_SpaceDrop__PickSceneDrops(self, eid, uids, *rest):
        """The same for things of an activity, like the Data of Shifting Gates. The client waits for a word before it shows the effect."""
        for uid in uids:
            if uid in self.rewards.ground:
                self.entity_call("SpaceDrop.PickSceneDropSuccess", uid, eid=self.avatar_id)
            self.rewards.pick_up(uid)

    def cs_Backpack__CheckNewEquip(self, eid, uid, *rest):
        self.rewards.seen(uid)

    def cs_Backpack__ChangeItemRedDotState(self, eid, item, *rest):
        self.rewards.look(item)

    def cs_Backpack__ChangeEquipLvItemRedDotState(self, eid, item, level, *rest):
        self.rewards.look(item, level)

    def cs_ShopVendor__OnBuy(self, eid, shop, goods, times, *rest):
        self.shops.buy(shop, goods, times)

    def cs_Item__UseItem(self, eid, item, number=1, how=None, *rest):
        self.rewards.use(item, number, how or {})

    def cs_Gacha__StartGacha(self, eid, pool, multi, *rest):
        self.draws.draw(pool, multi)

    def cs_Gacha__ConvertAndGacha(self, eid, silver, leaves, product, pool, multi, *rest):
        """The player has not enough charms and takes Lumia Leaves for the rest. (Nobody has silver here.)"""
        self.draws.draw(pool, multi, leaves)

    def cs_Gacha__SetOptionalRole(self, eid, pool, role, *rest):
        self.draws.select(pool, role)

    def cs_Gacha__ReceiveTreasureCardReward(self, eid, card, *rest):
        self.draws.claim(card)

    def cs_Gacha__ReceivePoolCollectReward(self, eid, pool, *rest):
        self.draws.claim_all(pool)

    def cs_Gacha__StandardSelfSelect(self, eid, item, *rest):
        self.draws.choose(item)

    def cs_ItemBreakDown__BreakDownEquip(self, eid, uid, *rest):
        self.rewards.break_down([uid])

    def cs_ItemBreakDown__BreakDownMultiItem(self, eid, items, weapons, artifacts, stickers, modules, gems=(), stones=(), *rest):
        """The player dismantles what he has marked in the inventory. Weapons and artifacts come as [bag, uid]. The
        answer closes the dialog; the screen of the weapon mods only takes note of it when it names nothing else."""
        equips = [uid for _, uid in [*weapons, *artifacts]]
        self.rewards.break_down([*equips, *(modules or ()), *(gems or ()), *(stones or ())])
        self.entity_call("Backpack.VerifyBreakDownMultiItem", True, {"items": [], "equips": equips}, eid=self.avatar_id)

    def cs_Backpack__PutOn(self, eid, uid, role, *rest):
        """The player has chosen another weapon (character screen, RoleComponent.RequestSwitchRoleWeapon)."""
        self.rewards.put_on(uid, role)

    def cs_Interact__PreGetInteractChoiceList(self, eid, *rest):
        """The player has come near something: what can be done with it? The client adds the choices of
        its Interact_cfgs by itself; the list is for more, such as those of a mission. Until the answer
        there is no prompt."""
        self.entity_call("InteractAvatar.OnReciveInteractChoiceList", eid.decode(), self.quests.choices(eid), 0, eid=self.avatar_id)

    def cs_Interact__OnInteractEnd(self, eid, choice, *rest):
        """The player has chosen something (an InteractData key). The answer lets the client open its panel."""
        self.entity_call("InteractAvatar.OnInteractAct", choice, eid.decode(), eid=self.avatar_id)
        self.strikes.use(eid)
        self.acts.use(eid)
        self.leviathan.use(eid)
        self.trove.use(eid)
        self.training.use(eid, choice)
        self.nine.use(eid)
        self.football.use(eid)
        self.haven.use(eid)
        self.picks_up(eid)
        self.quests.use(eid, choice)

    def cs_TriggerInTrap(self, eid, *rest):
        """An electric ray (GroupingRayTrap) has touched the player."""
        self.trove.hunt.touched(eid)
        self.acts.touched()

    # An orb that the player has thrown (orbs.py). The client says where it is, and what it has hit
    def thrown(self, eid):
        """The orb, or the slag of a mission, with this entity id."""
        return next((one for one in (self.leviathan.orb, *self.acts.slag) if one and eid == one.eid), None)

    def cs_MissileEntity__CalibrationEntityPosition(self, eid, spot, *rest):
        if orb := self.thrown(eid):
            orb.fly(spot)

    def cs_MissileEntity__OnHitEnemy(self, eid, enemy, spot, *rest):
        if orb := self.thrown(eid):
            orb.land(spot, enemy.encode())

    def cs_MissileEntity__OnHitScene(self, eid, spot, *rest):
        if orb := self.thrown(eid):
            orb.land(spot)

    def cs_MissileEntity__OnEnterFallDeadHeight(self, eid, *rest):
        if orb := self.thrown(eid):
            orb.land()

    def cs_Season__SetShowedSeason(self, eid, *rest):
        """The start screen of the season has opened (SeasonS4Component.PopSeasonHud). It comes back
        after every login and travel while Season_showedSeasonID is lower than Season_seasonID."""
        seen = self.avatar.get("showedSeasonID", 0)
        if type(seen) is not int or seen < 0:
            raise ValueError("Invalid saved season marker")
        self.avatar["showedSeasonID"] = max(SEASON, seen)
        DB.save()
        self.set_props(eid, {"Season_showedSeasonID": self.avatar["showedSeasonID"]})

    def cs_Guide__RecordGuidanceProgress(self, eid, guide, *rest):
        """The player has followed a guide (GuideInfo), such as the first look at the Black Market.
        The client shows it again until it is in Guide_triggeredTutor."""
        self.avatar["guides"] = sorted({*self.avatar.get("guides", []), guide})
        self.guided(guide)
        DB.save()
        self.set_props(eid, {"Guide_triggeredTutor": dict.fromkeys(self.avatar["guides"], True)})
        self.duels.guided(guide)

    def cs_System__ClientPing(self, eid, ts, *rest):
        """PlayerSystemComponent: without PlayerSystem.ClientPong(ts) the client counts the link as dead
        (IsTimeOut, DISCONNECT_CHECK_TIME) and shows "Network unstable" (error 11250)."""
        if eid not in self.guids:
            self.log(f"client ping for unknown entity {eid!r}: ignored")
            return
        self.entity_call("PlayerSystem.ClientPong", ts, eid=eid)  # client-side component name

    def cs_System__ClientKeepAlive(self, eid, *rest):
        """Once a second. DRGATE_CONSOLE names a file for experiments with a running game: each line appended to it is
        ["call", method, args...], ["props", {...}], ["attr", [property, ..., field], value]
        or ["create", class, {...}, [x, y, z]] for the player."""
        path = os.environ.get("DRGATE_CONSOLE")
        if not path or not self.avatar_id or not os.path.exists(path):
            return
        with open(path, encoding="utf-8") as f:
            if os.fstat(f.fileno()).st_size < self.console_at:
                self.console_at = 0
            f.seek(self.console_at)
            lines = f.readlines()
            self.console_at = f.tell()
        for line in filter(str.strip, lines):
            try:
                kind, *args = json.loads(line)
                if kind == "call":
                    self.entity_call(args[0], *args[1:], eid=self.avatar_id)
                elif kind == "props":
                    self.set_props(self.avatar_id, args[0])
                elif kind == "attr":
                    self.set_attr(self.avatar_id, *args)
                elif kind == "reload":  # this file, prologue.py or quests.py has changed: go on with the new code
                    importlib.reload(sys.modules["unsheathed"])
                    importlib.reload(prologue)
                    self.handbook.__class__ = importlib.reload(handbook).Handbook
                    self.quests.__class__ = importlib.reload(quests).Quests
                    module = sys.modules[type(self).__module__]
                    keep = {k: getattr(module, k) for k in ("LOGF", "LOGIN_KEY")}
                    importlib.reload(module).__dict__.update(keep)
                    self.__class__ = getattr(module, type(self).__name__)
                elif kind == "create":
                    self.log(f"console: created {self.create_in_space(*args).decode()}")
                else:
                    self.console(kind, args)
            except (ValueError, KeyError, TypeError, IndexError) as e:
                self.log(f"console: {line.strip()[:80]}: {e!r}")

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
        if handler:
            handler(pb_parse(body))

    def on_seed_request(self, f):
        self.seed = random.randrange(1 << 20, 1 << 31)
        self.call("seed_reply", pb_field(1, self.seed))

    def on_session_key(self, f):
        if LOGIN_KEY is None:
            self.log("session key: emulator login key is not initialized")
            return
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
        if not key:
            self.log(f"session key: padding {mode} gave empty RC4 key: ignored")
            return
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

    def area_create(self, cls, props=None, eid=None):
        """Create a client entity of class cls with initial properties props; returns its id."""
        # Entity ids are text: a BSON ObjectId in base64 (16 characters), like the clientid the client
        # sends in connect_server; the client decodes ids as UTF-8.
        eid = eid or base64.b64encode(object_id())
        guid = self.guids[eid] = random.randrange(1, 1 << 62)
        # type CT_GLOBAL (1): CT_ENTITY needs a loaded space (area manager lambda at
        # libGame.so+0x349c6f0); a global entity goes straight to the class lookup (+0x33d6660).
        body = (pb_field(1, cls.encode()) + pb_field(2, eid) + pb_field(3, guid) +
                pb_field(4, 1) + pb_field(11, 1))  # nospace
        if props and os.environ.get("DRGATE_PROPS_IN", "aoi") == "param":
            body += pb_field(5, prop_item(props))
        elif props:
            # Entity properties: AoiProp.props, one PropItem {name, value} each, applied by the
            # native area manager before init_from_dict (libGame.so+0x33d6b1b -> +0x3012f30).
            # The param field (5) only becomes the unused bdict argument of init_from_dict.
            # PropItem.oper selects the operation (switch at +0x3012fde); 0 is ignored.
            body += pb_field(6, aoi_prop(guid, props))
        self.log(f"create {cls} {eid.decode()}")
        self.call("area_create_entity", body)
        return eid

    def set_props(self, eid, props):
        """Change properties of an entity the client already has; its listeners (AddPropertyNotify) run."""
        self.call("update_aoi_props", aoi_prop(self.guids[eid], props))
        if eid == self.avatar_id:
            self.others.changed(props)

    def set_attr(self, eid, path, value, oper=None):
        """Change one field inside a property: path is [property, ..., field]. Listeners of the field run
        (custom_property_notify), which those of the property do not (PropItem.path). In a map, the field is a key,
        which can be new, and None deletes it."""
        if eid == self.avatar_id:
            self.others.changed_at(path, value, oper)
        *path, name = path
        item = prop_field(value, name, element=False) + b"".join(pb_field(6, prop_value(p)) for p in path)
        if value is None:
            item = pb_field(1, PROP_DELETE) + item
        elif oper:
            item = pb_field(1, oper) + item[2:]
        self.call("update_aoi_props", pb_field(1, self.guids[eid]) + pb_field(3, item))

    def list_append(self, eid, name, value):
        """A number, a text or a map more in a list property. Its listeners run only for a change like this one, not when it is replaced."""
        self.set_attr(eid, [name, 0], value, LIST_APPEND + (4 if isinstance(value, dict) else 2 if isinstance(value, str) else 0))

    def list_put(self, eid, name, index, value):
        """Another number in the place of one in a list property."""
        self.set_attr(eid, [name, index], value, LIST_PUT)

    def list_pop(self, eid, name, index):
        self.set_attr(eid, [name, index], index, LIST_POP)

    def set_map(self, eid, name, value):
        """Replace a map property. The client runs the callbacks of the map itself (on_modify, such as
        PlayerAvatar._OnChangeJoinEtsData) only when one entry changes, so the last one follows on its own."""
        self.set_props(eid, {name: value})
        for key in list(value)[-1:]:
            self.set_attr(eid, [name, key], value[key])

    def empty_map(self, eid, name):
        """Empty a map property. The client runs the callback of the map (on_modify), which {} in its place would not do."""
        self.call("update_aoi_props", pb_field(1, self.guids[eid]) + pb_field(3, pb_field(1, PROP_CLEAR) + pb_field(6, prop_value(name))))

    def empty_list(self, eid, *path):
        """The same for a list, which can be inside of a map."""
        item = pb_field(1, LIST_CLEAR) + b"".join(pb_field(6, prop_value(p)) for p in path)
        self.call("update_aoi_props", pb_field(1, self.guids[eid]) + pb_field(3, item))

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
        username) with the characters ({roleid: {...}}), read by LoginManager.OnAvatarDataPushed."""
        # aid is an int (AccountManager.OnServerLogin stores it with SetPropInt); a str fails the
        # client's native argument conversion (ConvertError ... [OnLogin]).
        self.entity_call("OnLogin", "local", "local", 1)
        DB.offer_character()
        self.entity_call("GameDBAvatarsRet", self.free_characters(), "local")

    def take_over(self, roleid):
        """Nobody plays a character twice: two sessions would write to the same save. Whoever comes last has it, so that one can also come
        back after a crash. The other one is not answered any more, and its client says that the connection is lost."""
        for one in list(self.proto.sessions.values()):
            if one is not self and not one.over and str((getattr(one, "avatar", None) or {}).get("roleid")) == roleid:
                one.log(f"character {roleid} is played on another connection now")
                one.over = True
                if roleid in DB.avatars():  # what the other one still does later (a reward, a timer) changes the old copy, which nobody saves
                    DB.data["avatars"][roleid] = copy.deepcopy(DB.avatars()[roleid])

    def free_characters(self):
        """The characters that nobody plays right now, so that a second game window gets another one. All of them if none is free: after a
        crash, the old connection is still there for a while."""
        now = time.monotonic()
        taken = {str(one.avatar.get("roleid")) for one in self.proto.sessions.values()
                 if one is not self and not one.over and getattr(one, "avatar", None) and now - one.last_seen < others.SILENT}
        return {roleid: one for roleid, one in DB.avatars().items() if roleid not in taken} or DB.avatars()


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
# With PropItem.path (the name of a map property) they set one entry of the map, 4 deletes it, and 3 empties the map.
PROP_INT, PROP_FLOAT, PROP_STR, PROP_ALIST, PROP_AMAP, PROP_DELETE, PROP_CLEAR = 6, 7, 8, 9, 10, 4, 3
# The same for a list property (switch at libGame.so+0x3012ff6, table +0x1870704): 12 empties it, 14-18 insert an element
# (int, float, str, list, map), 20-24 append one, 25 takes one out, 26 extends it, 27 assigns it, 29-33 replace an element.
LIST_CLEAR, LIST_APPEND, LIST_POP, LIST_PUT = 12, 20, 25, 29


def prop_read(b):
    """The Python value of a PropItem (the inverse of prop_item)."""
    f = pb_parse(b)
    if f.get(1, [0])[0] in (PROP_LIST, PROP_DICT):
        items = pb_parse(f[4][0]).get(2, []) if 4 in f else []
        if f[1][0] == PROP_LIST:
            return [prop_read(i) for i in items]
        return {prop_scalar(pb_parse(i)[2][0]): prop_read(i) for i in items}
    return prop_scalar(f[3][0]) if 3 in f else None


def prop_scalar(b):
    """The Python value of a PropValue (the inverse of prop_value)."""
    f = pb_parse(b)
    if 1 in f:
        v = f[1][0]
        return v - (1 << 64) if v >> 63 else v
    if 2 in f or 3 in f:
        v = f[2][0] if 2 in f else f[3][0]
        if isinstance(v, (bytes, bytearray)):
            return struct.unpack("<f" if len(v) == 4 else "<d", v)[0]
        return struct.unpack("<f", struct.pack("<I", v))[0] if 2 in f else struct.unpack("<d", struct.pack("<Q", v))[0]
    if 4 in f:
        return bytes(f[4][0]) if 7 in f else f[4][0].decode(errors="replace")
    return None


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


def prop_field(v, name=None, element=True):
    """A PropItem {oper, name, value or items} of an entity property. oper is prop_oper's number for
    the property itself; the elements of a list or map (libGame.so+0x30201b0) have their own:
    34 int, 35 float, 36 str, 37 list, 38 map. In a map, name is the key (int or str)."""
    name = pb_field(2, prop_value(name)) if name is not None else b""
    if v is None:  # no oper: the client skips a property like that, and an element becomes None
        return name
    if isinstance(v, dict):
        value = pb_field(4, b"".join(pb_field(2, prop_field(x, k)) for k, x in v.items()))
    elif isinstance(v, (list, tuple)):
        value = pb_field(4, b"".join(pb_field(2, prop_field(x)) for x in v))
    else:
        value = pb_field(3, prop_value(v))
    return pb_field(1, prop_oper(v) + (28 if element else 0)) + name + value


def aoi_prop(guid, props):
    """AoiProp {guid, props}: properties of an entity."""
    return pb_field(1, guid) + b"".join(pb_field(3, prop_field(v, k, element=False)) for k, v in props.items())


# The weapons of a role when the user has no RoleData table (those of 308, Wolf: a broken auto rifle and
# a broken grenade launcher, as a new player starts)
DEFAULT_WEAPONS = ["aw01c02", "aw13c02"]


def weapon_record(uid, weapon_id, now):
    """A weapon in Backpack_weaponData: the fields of its schema (live PlayerAvatar property types),
    a new level 1 weapon, only with the perks that every one of its kind has."""
    data = combat.table("WeaponData").get(weapon_id, {})
    return {"uid": uid, "weaponID": weapon_id, "level": 1, "exp": 0, "enhanceLevel": 0, "fixPerk": data.get("fixPerkPropID") or "",
            "masterWorkPerk": data.get("featurePerk") or "", "catalystPerk": "", "gotTime": now, "isNew": 0, "isFocus": False,
            "isSpare": False, "equipTime": now, "bulletNum": 30, "bulletNumMask": 0, "ammoNum": 180, "score": 0,
            "dyeColor": 0, "perkList": [], "canSelectFixPerkList": [], "canSelectPerkList": [], "enhanceCost": {},
            "moduleDict": {}, "perkLevel": [], "resonancePerk": {}, "exoticResonance": {}, "perkEchoLevel": 0}


def weapon_slot(weapon_id, default=1):
    """WeaponData's energyType: 1 kinetic, 2 energy."""
    return "energy" if combat.table("WeaponData").get(weapon_id, {}).get("energyType", default) == 2 else "kinetic"


def loadout(roleid, reliquary, ids=()):
    """The role and its two weapons, for the character screen (Ghost -> CHARACTERS).
    Role_roleData[roleId].equips and Equip_weaponUid map a slot (UConst.EQUIP_SLOT_KINETIC "kinetic",
    EQUIP_SLOT_ENERGY "energy") to a weapon uid; Backpack_weaponData holds the weapons by uid.
    The weapons are the role's own in RoleData ("h" + reliquary: Slot1Weapon, Slot2Weapon), or else those
    of its trial version ("g" + reliquary), unless given (ids)."""
    role, now = f"h{reliquary}", int(time.time())
    roles = game_table("RoleData")
    for key in (f"h{reliquary}", f"g{reliquary}"):
        ids = ids or [roles.get(key, {})[k] for k in ("Slot1Weapon", "Slot2Weapon") if k in roles.get(key, {})]
    ids = ids or DEFAULT_WEAPONS
    weapons, equips = {}, {}
    for n, weapon_id in enumerate(ids):
        slot = weapon_slot(weapon_id, n + 1)
        uid = f"{roleid}{role if role != characters.WOLF else ''}w{n + 1}"
        weapons[uid] = weapon_record(uid, weapon_id, now)
        equips.setdefault(slot, uid)
    return {"Backpack_weaponData": weapons, "Equip_weaponUid": equips,
            "Role_roleData": {role: {"roleId": role, "level": 1, "exp": 0, "primeLevel": 0, "equips": equips,
                                     "dresses": {}, "showHelmet": True, "isNew": False}}}


LOG_ARG = int(os.environ.get("DRGATE_LOG_ARG", "80"))  # characters of each argument in the log

# Where the characters look, in degrees (0 = north, 90 = east), read from the client's own copy of the level scripts
# (Edit.localDirection in NewHaven_npcLayout, LvCtrl_veridia, test_jsc_city_POI_npc). Others look at the nearest pin.
NPC_YAW = {"n2050": -172, "n2060": 176, "n2070": 143, "n2100": -175, "n2120": -49, "n2133": 180, "n2135": -132,
           "n2138": -175, "n2139": 82, "n2146": -110, "n2147": -22, "n2217": 133,  # Haven
           "NPC_Kris": 2, "n2110": 160, "n2333": -160, "n2372": -67, "n2373": -50, "n2374": -51, "n2375": 45,
           "n2376": 180,  # Red Sea Rift
           "n2080": -170, "n2090": -92, "n2169": 140, "n2170": 108, "n2171": -70, "n2172": 79, "n2173": -36,
           "n2174": 152, "n2175": -6, "n2176": 163, "n2177": 144, "n2194": 135,  # Jiangshi
           # "A Great Expedition" (PQ-C0-02, by entityKey): Radegast at the door and inside, Kevarrh
           "MpTY2VrWJfMdyoW6pB5FuR": 145, "rio2KyCUv8iYTQxSca3UGM": 171, "YxqDibh7Q2B35W99PWvd66": -18}

# The names of a character's own animations begin with this (AnimActOnFace, NPCItem; mostly the name of the
# skeleton in BaseModel). The others stand as NpcPrefab says.
NPC_MOVES = {"n2050": "drifter_stand", "n2060": "eris_stand", "n2070": "skorri_stand", "n2080": "muying_stand",
             "n2090": "ayuela_stand", "n2100": "radegas_sit", "n2110": "saladin_stand", "n2120": "kevarrh_stand",
             "n2133": "speaker_stand", "n2135": "bazinet_stand", "n2146": "daria26_stand", "n2147": "mishra_stand",
             "n2175": "child_stand", "n2197": "thintank_stand", "n2198": "xander_stand", "n2217": "donovan_stand",
             "n2333": "shara_stand"}


def npc_moves(prefab_id, idle):
    """What a character does while it waits and while one talks to it (NPCInteractComponent)."""
    name = NPC_MOVES.get(prefab_id)
    if name is None:
        return {"idleAnim": idle}
    return {"idleAnim": name + "_idle", "idleAnim1": name + "_idle1", "idleAnim2": name + "_idle2",
            "stand_interaction": name + "_interaction", "stand_interaction_idle": name + "_interaction_idle",
            "stand_interaction_exit": name + "_interaction_exit"}


# What one can do with a character: prefabID -> (InteractData key, PanelJumpLogic key). The client has the texts and
# the panels, but not who offers what. That is matched by the names in the two tables, by the names of the voice
# lines and by the character's functionType on the map. show_people adds the duel (130). Radegast and Morgran share a spot at the
# throne and have nothing here: in a recording Morgran has nothing to choose, and Radegast only what two old quests want (11002, 11003).
DUEL = 130, "RequestCardBattle"  # Challenge to a Duel
NPC_CHOICES = {
    "n2050": [(158, "BlackMarketerInteractive"), DUEL, (131, "CheckCardCompetitorLevel"),
              (132, "EnterCardShop")],  # Wu Ming, as in a recording: Black Market, the duel, View Duelist Level, Card Vendor
    "n2060": [(180, "Vendor_ARTIFACT")],  # Saoirse: Artifact Institute
    "n2080": [(77, "RenownReward_JSM"), commissions.CHOICE],  # Mu Ying: Your Reputation (Jiangshi), the daily commissions
    "n2120": [(13, "ActivityPanel_PVE_Strike")],  # Kevarrh: Strike Entrance
    "n2135": [(114, "Vendor_WEAPON"), (145, "")],  # Bazinet: Decrypt Engrams, and the way to the Training Ground (training.py; ours)
    "n2139": [(50, "ActivityPanel_PVE_DC_Total"), (56, "Vendor_DC")],  # Xur: Enter the Realm of the IX, Paraverse
    "n2146": [(184, "GachaUI"), (155, "FishLevelUI"), (156, "FishSkillUI"),
              (161, "Exchange_FISH")],  # Pandora-7, as in a recording: the draws, Fishing Level, Fishing Ability, Fishing Supplies
    "n2177": [(122, "Vendor_TREASURE_BEACON")],  # Ata: Specialty Exchange
    "n2217": [(135, "Vendor_TROVE")],  # Donovan-17: Donovan's Exchange
    "n2333": [(77, "RenownReward1"), commissions.CHOICE],  # Shira: Your Reputation (Red Sea Rift), the daily commissions
    "n2373": [(122, "Vendor_TREASURE_BEACON_REDSEA")],  # Ahmed: Specialty Exchange
}


def level_scripts(spaceno):
    """The level scripts of a place that its characters belong to."""
    place = combat.table("SpaceData").get(str(spaceno), {})
    return [*place.get("serverSpaceEvents", []), *place.get("serverSpacePhaseEvents", [])]


def interact_cfg(choice, panel):
    """An element of an entity's Interact_cfgs: a choice (InteractData key) and the panel it opens."""
    return {"interactID": choice, "num": -1, "interactResult": {"haveInteractResult": bool(panel), "jumpToPanelID": panel}}


# New players play the first mission before the role screen (server/prologue.py, docs/prologue.md). It cannot run without
# these tables: whoever has not made them yet begins with the role screen.
PROLOGUE_TABLES = ("DungeonData", "SpaceData", "WeaponData", "RoleData", "SkillLite/SkillInfo", "BasePrefab/MonsterPrefab",
                   "BasePrefab/NpcPrefab")

# The player's properties that say which parts of a place's level scripts the client creates by itself
# (GateSession.join_scripts), and the tables with the entities of the last two.
PLACE_MAPS = {"joinEtsData": None,
              "ClientOfflineLogic_offlineAudioDataMap": "Ets2Data/OfflineAudioPrefabData",
              "ClientOfflineLogic_landmineByVolumeMap": "Ets2Data/OfflineLandMineData"}

# Where the player appears with DRGATE_SPACENO (x, y, z; y is up). Only Haven (100101) defaults to
# this recorded spot on the ground; other spaces require DRGATE_SPAWN_<spaceno> or DRGATE_SPAWN.
DEFAULT_HAVEN_SPACE = 100101
DEFAULT_HAVEN_SPAWN = (-31.0, 6.0, 110.0)
_MAX_SPACE = 0x7fffffff
_MAX_COORD = 3.4028234663852886e38


def _valid_space(spaceno):
    return type(spaceno) is int and 0 < spaceno <= _MAX_SPACE


def _valid_coord(value):
    return type(value) in (int, float) and math.isfinite(value) and abs(value) <= _MAX_COORD


def _parse_spawn_coords(raw, key):
    try:
        coords = [float(v) for v in raw.split(",")]
    except ValueError:
        coords = []
    if len(coords) != 3 or not all(math.isfinite(v) and abs(v) <= _MAX_COORD for v in coords):
        raise ValueError(f"{key} must contain three finite float32 coordinates (x,y,z)")
    return coords


def spawn_position(spaceno):
    """Resolve login spawn x, y (up), z for one space. Never borrow another space's default."""
    if not _valid_space(spaceno):
        raise ValueError("invalid space number")
    key = f"DRGATE_SPAWN_{spaceno}"
    if key not in os.environ:
        raw_space = os.environ.get("DRGATE_SPACENO", str(DEFAULT_HAVEN_SPACE))
        try:
            configured = int(raw_space)
        except ValueError:
            configured = None
        if spaceno == configured and "DRGATE_SPAWN" in os.environ:
            key = "DRGATE_SPAWN"
    raw = os.environ.get(key)
    if raw is None:
        if spaceno == DEFAULT_HAVEN_SPACE:
            return list(DEFAULT_HAVEN_SPAWN)
        raise ValueError(f"no default for space {spaceno}, set DRGATE_SPAWN_{spaceno}")
    return _parse_spawn_coords(raw, key)


def _pin_position(to, *, prefer_override=True):
    if not isinstance(to, dict):
        return None
    primary, fallback = ("transportPosition", "Position") if prefer_override else ("Position", "transportPosition")
    raw_pos = to[primary] if primary in to else to.get(fallback)
    if not isinstance(raw_pos, (list, tuple)) or len(raw_pos) < 3:
        return None
    pos = list(raw_pos[:3])
    if not all(_valid_coord(v) for v in pos):
        return None
    return pos


def pin_target(to):
    """Validate a DestinationMapData row and return (spaceno, [x, y, z], yaw) or None."""
    if not isinstance(to, dict):
        return None
    spaceno = to.get("transportSpace")
    if not _valid_space(spaceno):
        return None
    pos = _pin_position(to, prefer_override=True)
    if pos is None:
        return None
    yaw = to.get("transportYaw", 0.0)
    if not _valid_coord(yaw):
        return None
    return spaceno, pos, yaw


try:
    SPAWN = _parse_spawn_coords(os.environ.get("DRGATE_SPAWN", "-31,6,110"), "DRGATE_SPAWN")
except ValueError:
    SPAWN = list(DEFAULT_HAVEN_SPAWN)

# A player without a weapon in his hands: the slot (UConst.EQUIP_SLOT_EMPTYHAND) and what he has there (WeaponData)
NO_WEAPON, BARE_HANDS = "emptyhand", "aw00000"

# The game's data tables as JSON, from the user's own copy: tools/tables.py DUMP NAME --out runtime/tables
TABLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime", "tables")


def pb_float(v):
    """The value of a float field as pb_parse gives it."""
    return struct.unpack("<f", v if isinstance(v, bytes) else struct.pack("<I", v))[0]


_TABLE_CACHE = {}
MISSING = set()  # the tables that we have asked for


def game_table(name):
    """A data table of the game, its keys as str; empty if the user has not made it."""
    path = os.path.abspath(os.path.join(TABLES, name + ".json"))
    try:
        st = os.stat(path)
    except OSError:
        _TABLE_CACHE.pop(path, None)
        if name not in MISSING:
            MISSING.add(name)
            LOGF(f"runtime/tables/{name}.json is missing (tools/gamedata.py makes it)")
        return {}
    MISSING.discard(name)
    stamp = (st.st_mtime_ns, st.st_size)
    cached = _TABLE_CACHE.get(path)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    _TABLE_CACHE[path] = (stamp, data)
    return data


# The newest season that the user's copy has (a copy from before 2026-12-24 ends with 6); see GateSession.avatar_login
SEASON = int(os.environ.get("DRGATE_SEASON") or max(map(int, game_table("BountySeasonRewardData")), default=7))
# Its battle pass. 12 is from a recording of December 2026. BattlePassSeasonData gives season 7 the passes 13 and 14, one
# for each half, as 11 and 12 in season 6; the second half begins on 2027-01-28 (SeasonData.partTwoTime)
SEASON_PASS = 12 if SEASON == 6 else 13

# UConst.AvatarLoginStep: M1 10, M2 20, M2Done 29 (opens the role screen), Done 30. A new
# character starts with M1 and goes from there to M2Done: M2 is played later, from Haven.
LOGIN_STEP_M1, LOGIN_STEP_M2DONE, LOGIN_STEP_DONE = 10, 29, 30
DEFAULT_PREFAB = "a803"  # what the role screen sends for body type 0
PROLOGUE_M1 = 602201  # DungeonData: the first mission (docs/prologue.md)


def new_roleid():
    """roleId is an int in the RPC (a str fails the client's conversion; it calls str(roleId)) and a
    str in the character list (LoginManager.OnAvatarDataPushed: strRoleid = v["roleid"]); ten digits
    (Account._IsTenDigitNumber)."""
    return random.randrange(10 ** 9, 10 ** 10)


# The client's calls arrive by index, so every method the emulator handles must be in RPC_NAMES or
# its handler never runs (a fresh setup has no runtime/rpc_names.json; issue #1).
RPC_NAMES.update({rpc_index(n[3:].replace("__", ".")): n[3:].replace("__", ".")
                  for n in dir(GateSession) if n.startswith("cs_")})  # dir: with those of Prologue


def _valid_role_id(uid):
    if type(uid) not in (int, str):
        return None
    role = str(uid)
    if (not role.isascii() or not role.isdecimal()
            or len(role) > 19 or role.startswith("0") or int(role) > 0x7fffffffffffffff):
        return None
    return role


def _seed_fresh_avatar(avatar, now=None):
    """Populate canonical fresh-profile fields before persisting so read-only
    login/arrival paths do not dirty the in-memory snapshot."""
    now = int(time.time()) if now is None else now
    avatar.setdefault("region", 0)
    info = avatar.setdefault("pub_info", {})
    if type(info) is dict:
        info.setdefault("teamLevel", avatar.get("teamLevel", 1))
        info.setdefault("region", avatar.get("region", 0))
        info.setdefault("name", avatar.get("name", ""))
        info.setdefault("lastOnline", now)
        for key, default in ("bodyType", 0), ("voice", 2), ("pronoun", 2):
            info.setdefault(key, avatar.get(key, default))
    counts = avatar.setdefault("rewardCounts", {})
    if type(counts) is dict:
        counts.setdefault("dailyCounts", {})
        counts.setdefault("lifeCounts", {})
    return avatar


def _plain(value):
    """What json.dump made of the saved state by itself, before the store checks it (progress/store.py takes only text as a key,
    and only a dict and a list): a number that is a key becomes text, a tuple a list. Where both 5 and "5" are keys nothing is
    done, and the store refuses that. Returns the value, which is another object only where its type had to change."""
    if isinstance(value, dict):
        out = value if type(value) is dict else dict(value)
        if any(type(key) in (int, float) for key in out):
            named = {(str(key) if type(key) is int else repr(key)) if type(key) in (int, float) else key: item
                     for key, item in out.items()}
            if len(named) == len(out):
                out.clear()
                out.update(named)
        for key, item in out.items():
            plain = _plain(item)
            if plain is not item:
                out[key] = plain
        return out
    if isinstance(value, (list, tuple)):
        out = value if type(value) is list else list(value)
        for at, item in enumerate(out):
            plain = _plain(item)
            if plain is not item:
                out[at] = plain
        return out
    return value


def _kept(old, new):
    """new, in the objects that old is made of: the dicts and lists that the handlers hold stay the ones that are saved."""
    if old is new:
        return old
    if type(old) is dict and type(new) is dict:
        for key in [key for key in old if key not in new]:
            del old[key]
        for key, item in new.items():
            old[key] = _kept(old.get(key), item)
        return old
    if type(old) is list and type(new) is list:
        old[:] = [_kept(a, b) for a, b in zip(old, new)] + new[len(old):]
        return old
    return new


class GateProfile(GameProfile):
    """The store's profile for the gate's handlers. They are written for a plain dict that json.dump writes: they keep parts of
    a character between saves (fishing.mine, sparrow.items, a local name across rewards.give) and use numbers as keys. The store
    reloads what it has written, so that only the character itself stayed the same object, and what was changed through such a part
    afterwards was lost; and it refuses a key that is not text."""

    def _write(self, edit, *, pending_save=False):
        with self._lock:
            if not self._editing:
                _plain(self._data["_game"])
            return super()._write(edit, pending_save=pending_save)

    def _publish(self, raw, updated):
        roster = self._data["_game"].get("avatars")
        held = {key: dict(avatar) for key, avatar in roster.items() if type(avatar) is dict} if type(roster) is dict else {}
        super()._publish(raw, updated)
        for key, avatar in self._data["_game"]["avatars"].items():
            for name, old in held.get(key, {}).items():
                if name in avatar:
                    avatar[name] = _kept(old, avatar[name])


class GateDb(CharacterStore):
    """The emulator's saved state (characters), a JSON file in runtime/. It is kept in the store of progress/game.py, which checks what
    it saves, replaces the file in one step and keeps the generation before: the current creation and roster logic over one shared file."""

    def __init__(self, path):
        # as CharacterStore.__init__, with the profile above
        self.profile = GateProfile(path, native_levels=lambda: rewards.team_levels())
        self.path = os.fspath(self.profile.path)
        self.held, self.wanted = 0, False  # inside whole(); something in there wanted to save

    @contextlib.contextmanager
    def whole(self):
        """What happens in here is saved at once, at the end: a reward and that he has had it. The server may stop at any moment, and
        what is saved in between would give the reward again."""
        self.held += 1
        try:
            yield
        finally:
            self.held -= 1
            if self.wanted and not self.held:
                self.save()

    def save(self):
        self.wanted = bool(self.held)
        if not self.held:
            return self.write()

    def write(self):
        """Now, through the store, as CharacterStore.save does it: a newer season of another writer is replayed, and what the store
        refuses is undone and raised, so that nobody is told of something that is not saved. Only a file that is in use for a
        moment is tried again, and then left for the next time."""
        profile = self.profile
        with profile._lock:
            try:
                for _ in range(20):
                    try:
                        return profile._write(lambda data: _prepare_legacy(data["_game"]), pending_save=True)
                    except StaleWrite:
                        return profile._retry_season()
                    except PermissionError:  # Windows: another program reads the file at this moment (OneDrive, a virus scanner)
                        time.sleep(0.02)
            except BaseException:
                raw = profile._snapshot
                profile._publish(raw, profile._decode(raw))
                raise
        LOGF(f"{self.path} is in use, nothing was saved. The next time everything is")

    def resolve_avatar_id(self, uid):
        """Validate a requested login role ID against existing characters."""
        role = _valid_role_id(uid)
        return role if role is not None and role in self.data["avatars"] else None

    def avatars(self):
        teams = self.data.get("team_progress")
        now = None
        for a in self.data["avatars"].values():
            # LoginManager.UploadLoginInfo reads pub_info["teamLevel"/"region"/"name"/"lastOnline"]
            team = teams.get(a["roleid"]) if teams else None
            info = a.setdefault("pub_info", {})
            info.setdefault("teamLevel", a.get("teamLevel", 1))
            info.setdefault("region", a.get("region", 0))
            info.setdefault("name", a.get("name", ""))
            if "lastOnline" not in info:
                if now is None:
                    now = int(time.time())
                info["lastOnline"] = now
            if team is not None:
                a.setdefault("teamLevel", info["teamLevel"])
                a.setdefault("teamExp", team["xp"])
            # OnUnDoneAvatarLogin opens the role screen with these (body type 0 or 1; the other two
            # are what client 1.4 picks for body type 0)
            for key, default in ("bodyType", 0), ("voice", 2), ("pronoun", 2):
                info.setdefault(key, a.get(key, default))
            a.setdefault("region", 0)
            # LoginManager.OnUnDoneAvatarLogin: 0 is not a step ("UnKnown AvatarLoginStep")
            if not a.get("login_step"):
                a["login_step"] = LOGIN_STEP_DONE
        return self.data["avatars"]

    def offer_character(self):
        """A new player gets an unfinished character: with it, he plays the first mission, and then the client opens the full
        role screen (body, face, hair, name). With an empty list and isFullLogin, client 1.4 asks for a
        character without a name by itself (issue #29)."""
        if not self.data["avatars"]:
            missing = [name for name in PROLOGUE_TABLES if not game_table(name)]
            if missing:
                LOGF(f"a new player: no first mission without {', '.join(missing)} (tools/gamedata.py)")
            self.add_avatar(_seed_fresh_avatar({
                "roleid": str(new_roleid()),
                "name": "",
                "login_step": LOGIN_STEP_M2DONE if missing else LOGIN_STEP_M1,
            }))

    def create_avatar(self, prefab_id, name, param):
        """Only an explicit pending slot can be completed. A retry must not allocate a new role."""
        if type(param) is not dict or type(name) is not str or type(prefab_id) not in (str, int):
            raise ValueError("Invalid character details")
        details = param.copy()
        if type(details.get("pub_info")) is dict:
            details["pub_info"] = details["pub_info"].copy()
        if type(details.get("rewardCounts")) is dict:
            details["rewardCounts"] = {k: v.copy() if type(v) is dict else v for k, v in details["rewardCounts"].items()}
        uid = details.pop("uid", None)
        is_new = uid is None or (type(uid) in (int, str) and uid in (0, "0", ""))
        if is_new:
            roleid = new_roleid()
            if str(roleid) in self.data["avatars"]:
                raise ValueError("Duplicate character ID")
        else:
            role = _valid_role_id(uid)
            if role is None or self.data["avatars"].get(role, {}).get("login_step") != LOGIN_STEP_M2DONE:
                raise ValueError("Unknown or finished character slot")
            roleid = int(role)
        now = int(time.time())
        details.update(roleid=str(roleid), name=name, prefabID=prefab_id, login_step=LOGIN_STEP_DONE,
                       tutorial_complete=False, first_game=True, createTime=now)
        if is_new:
            _seed_fresh_avatar(details, now=now)
        self.add_avatar(details)
        return roleid

    def add_avatar(self, avatar):
        role = avatar["roleid"]
        if role not in self.data["avatars"]:
            return self.profile.register(role, avatar=avatar)

        # Creation can complete an existing slot. Preserve everything already
        # earned in the prologue and reject any other attempt to reuse an ID.
        def finish(draft):
            saved = draft.system("avatar")
            if saved.get("login_step") != LOGIN_STEP_M2DONE or avatar.get("login_step") != LOGIN_STEP_DONE:
                raise ValueError("Character slot is no longer pending")
            for key, value in avatar.items():
                if key in ("name", "prefabID", "bodyType", "voice", "pronoun", "region", "login_step"):
                    saved[key] = value
                else:
                    saved.setdefault(key, value)
            info = saved.setdefault("pub_info", {})
            for key in ("name", "bodyType", "voice", "pronoun", "region"):
                if key in saved:
                    info[key] = saved[key]
            _seed_fresh_avatar(saved, now=saved.get("createTime"))
            return True

        return self.profile.transact(role, finish)


DB = GateDb(os.environ.get("DRGATE_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                                     "runtime", "gate_db.json")))


def object_id():
    """A 12-byte BSON ObjectId: 4-byte time, 5 random bytes, 3-byte counter."""
    global _oid_counter
    _oid_counter = (_oid_counter + 1) & 0xFFFFFF
    return struct.pack(">I", int(time.time())) + os.urandom(5) + _oid_counter.to_bytes(3, "big")


def udp_socket(host, port):
    """The gate's UDP socket. On Windows a datagram sent to a port that is no longer open (a client
    that has exited, still getting keepalives) comes back as ICMP port unreachable; by default that
    makes the next receive fail with WSAECONNRESET, and asyncio's proactor then stops reading the
    socket, so the next client is never heard. SIO_UDP_CONNRESET off ignores those reports."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if sys.platform == "win32":
        import ctypes
        off, ret = ctypes.c_uint32(0), ctypes.c_uint32(0)
        ctypes.windll.ws2_32.WSAIoctl(sock.fileno(), 0x9800000C, ctypes.byref(off), 4, None, 0,
                                      ctypes.byref(ret), None, None)  # SIO_UDP_CONNRESET
    sock.bind((host, port))
    return sock


class GateUdp(asyncio.DatagramProtocol):
    def __init__(self):
        self.sessions = {}
        self.transport = None
        self._ticker = None

    def connection_made(self, transport):
        self.transport = transport
        self._ticker = asyncio.get_running_loop().create_task(self.ticker())

    def connection_lost(self, exc):
        if self._ticker is not None:
            self._ticker.cancel()
            self._ticker = None
        for s in list(self.sessions.values()):
            s.close()
        self.sessions.clear()

    def error_received(self, exc):
        LOGF(f"gate UDP: {type(exc).__name__}: {exc}")

    def datagram_received(self, data, addr):
        if len(data) < 6:
            return
        prefix, payload = data[:6], data[6:]
        port = prefix[4] << 8 | prefix[5]
        if port == 9999:  # latency probe: "n+<ms>" plus padding, echoed back
            if self.transport is not None and not getattr(self.transport, "is_closing", lambda: False)():
                self.transport.sendto(data, addr)
            return
        key = (addr, prefix)
        s = self.sessions.get(key)
        if s is not None and len(payload) == 30 and payload[4:6] == b"\xff\x00" and s.is_established():
            s.log(f"same-port reconnect from {addr}: resetting stale session")
            s.close()
            s = None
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
                    s.close()
                    del self.sessions[key]
                    continue
                if s.over:
                    continue
                try:
                    if s.snd_buf:
                        s.flush()
                    s.keepalive(t)
                except Exception as e:  # never let one bad session kill the ticker
                    s.log(f"transport: error {type(e).__name__}: {e}")
                try:
                    s.enemies.tick()
                    s.strikes.tick(time.monotonic())
                    s.shields.tick(time.monotonic())
                    s.mutated.tick(time.monotonic())
                    s.prey.tick(time.monotonic())
                    s.legacy.tick(time.monotonic())
                    s.bulwark.tick(time.monotonic())
                    s.leviathan.tick(time.monotonic())
                    s.trove.tick(time.monotonic())
                    s.training.tick(time.monotonic())
                    s.nine.tick(time.monotonic())
                    s.season.tick(time.monotonic())
                    s.race.tick(time.monotonic())
                    s.combat.tick(time.monotonic())
                    s.abilities.tick(time.monotonic())
                    s.bounties.tick(time.monotonic())
                    s.fishing.tick(time.monotonic())
                    s.duels.tick(time.monotonic())
                    s.sparrow.tick(time.monotonic())
                    s.others.tick(time.monotonic())
                except Exception as e:  # keep the emulator running
                    s.log(f"enemies: error {type(e).__name__}: {e}")
