"""Two independent offline gameplay views. No server sockets or game data. -AA"""
import asyncio
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as box, patch.dict(os.environ, {"DRGATE_DB": str(Path(box)/"empty")}):
    import gate

field = gate.pb_field
parse = gate.pb_parse


class View(gate.GateSession):
    """Read only outbound frames to determine who this player sees."""

    def __init__(self, world, role):
        super().__init__(world, None, bytes(6))
        self.roster = {}
        self.visible = {}
        self.events = []
        self.stamps = []
        self.space = None
        self.avatar_login(role)

    def log(self, message):
        pass

    def send_message(self, frame):
        n, op = struct.unpack_from("<IH", frame)
        assert n == len(frame) - 4
        f = parse(frame[6:])
        self.events.append(op)
        if op == gate.CLIENT["entity_method"]:
            args = gate.mpack.unpack(f[11][0])
            self.map_id, self.space = args[:2]
        elif op == gate.CLIENT["area_create_entity"] and f[4] == [0]:
            assert f[12] == [self.space.encode()] and f[11] == [0]
            assert f[1] == [b"Avatar"]
            assert f[3][0] not in self.roster
            self.roster[f[3][0]] = f[2][0]
        elif op == gate.CLIENT["update_aoi_guid"]:
            assert f[1] == [self.guids[self.avatar_id]]
            for g in f.get(3, []):
                self.visible[self.roster[g]] = None
            for g in f.get(4, []):
                del self.visible[self.roster.pop(g)]
        elif op == gate.CLIENT["update_aoi_info"]:
            for raw in f[1]:
                info = parse(raw)
                eid = self.roster[info[1][0]]
                assert eid != self.avatar_id and eid in self.visible and info[9] == [eid]
                pos = parse(info[4][0])
                self.stamps.append(info[7][0])
                self.visible[eid] = tuple(struct.unpack("<d", pos[i][0])[0] for i in (4, 5, 6))
        elif op == gate.CLIENT["destroy_entity"]:
            assert f[3][0] not in self.visible

    def submit(self, method, body):
        self.game_message(struct.pack("<IH", len(body) + 2, gate.GAME_SERVICE.index(method)) + body)

    def ready(self, name="Space.OnTeleportDone", eid=None):
        method = field(2, gate.zigzag(gate.rpc_index(name)))
        self.submit("entity_method", field(1, eid or self.avatar_id) + field(3, method))

    def step(self, xyz, stamp, outer=False, double=False, eid=None):
        key, fmt = (33, "<Bd") if double else (13, "<Bf")
        pos = b"".join(struct.pack(fmt, key + 8*i, v) for i, v in enumerate(xyz))
        body = field(1, self.avatar_id) + field(2, field(4, pos) + field(9, eid or self.avatar_id)
                                                + field(18, stamp))
        if outer:
            self.rpc(gate.SERVICE.index("update_pos_info"), body)
        else:
            self.submit("update_pos_info", body)

    def exit_map(self):
        self.submit("client_lose_connection", b"")


class TestHaven(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"DRGATE_HAVEN_COOP": "1", "DRGATE_SPACENO": "100101",
                                     "DRGATE_AVATAR": "1", "DRGATE_PEER_CLASS": "Avatar",
                                     "DRGATE_PROPS_IN": "aoi"})
        env.start()
        self.addCleanup(env.stop)
        with tempfile.TemporaryDirectory() as empty:
            db = gate.GateDb(str(Path(empty) / "empty"))
        db.data["avatars"] = {str(i): {"name": "Player" + str(i)} for i in range(1, 5)}
        change = patch.object(gate, "DB", db)
        change.start()
        self.addCleanup(change.stop)
        self.world = gate.GateUdp()
        self.a, self.b = View(self.world, 1), View(self.world, 2)

    def test_reciprocal_movement(self):
        a, b = self.a, self.b
        self.assertEqual((a.map_id, a.space), (100101, b.space))
        a.ready()
        a.step((-29, 6, 110), 1)
        b.step((-32, 6, 108), 1, outer=True)
        self.assertEqual((a.visible, b.visible), ({}, {}))
        b.ready(eid=b"other")
        self.assertFalse(a.visible)
        b.ready("AvatarLogin.OnLoginProcessComplete")
        b.ready()
        self.assertEqual(a.visible, {b.avatar_id: (-32, 6, 108)})
        self.assertEqual(b.visible, {a.avatar_id: (-29, 6, 110)})
        for i in range(2, 52):
            left = (-29 + i/8, 6., 110.5)
            right = (-32., 6., 108 + i/8)
            a.step(left, i, double=True)
            b.step(right, i, outer=True)
            self.assertEqual(a.visible, {b.avatar_id: right})
            self.assertEqual(b.visible, {a.avatar_id: left})

    def test_other_instance_and_map(self):
        self.a.ready()
        other = View(gate.GateUdp(), 3)
        other.ready()
        self.assertNotEqual(other.space, self.a.space)
        with patch.dict(os.environ, {"DRGATE_SPACENO": "1234"}):
            elsewhere = View(self.world, 4)
            elsewhere.ready()
        self.b.ready()
        self.a.step((2, 3, 4), 3)
        self.assertFalse(other.visible or elsewhere.visible)
        self.assertEqual(len(self.a.visible), 1)

    def test_replacement_and_late_leave(self):
        a, b = self.a, self.b
        a.ready()
        b.ready()
        replacement = View(self.world, 2)
        self.assertIn(b.avatar_id, a.visible)
        replacement.ready()
        self.assertFalse(b.visible or b.roster)
        replacement.step((1, 2, 3), 4)
        b.step((7, 8, 9), 5)
        b.exit_map()
        b.ready()
        self.assertEqual(a.visible, {replacement.avatar_id: (1, 2, 3)})
        replacement.exit_map()
        replacement.exit_map()
        self.assertFalse(a.visible or a.roster)
        again = View(self.world, 2)
        again.ready()
        self.assertEqual(list(a.visible), [again.avatar_id])

    def test_late_ready_after_newer_departure(self):
        self.a.ready()
        newer = View(self.world, 2)
        newer.ready()
        newer.exit_map()
        self.b.ready()
        self.b.step((5, 6, 7), 12)
        self.assertFalse(self.a.visible or self.a.roster)
        self.assertFalse(self.world.haven.pending)

    def test_idle_cleanup(self):
        self.a.ready()
        self.b.ready()
        self.world.sessions["expired"] = self.b
        self.b.last_seen = gate.time.monotonic() - 121
        with patch.object(asyncio, "sleep", side_effect=[None, asyncio.CancelledError()]):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(self.world.ticker())
        self.assertFalse(self.world.sessions or self.a.visible or self.a.roster)
        self.b.step((9, 9, 9), 2)
        self.assertFalse(self.a.visible)

    def test_switch_character(self):
        self.a.ready()
        self.b.ready()
        self.b.avatar_login(3)
        self.assertFalse(self.a.visible or self.b.visible)
        self.b.ready()
        self.assertEqual(list(self.a.visible), [self.b.avatar_id])
        self.assertEqual(list(self.b.visible), [self.a.avatar_id])

    def test_repeat_selection(self):
        self.a.ready()
        self.b.ready()
        before = list(self.a.events), list(self.b.events)
        for role in ("2", 2, "unknown", 999):
            self.b.cs_ReqAvatarLogin(None, role)
        self.assertEqual(before, (self.a.events, self.b.events))

    def test_burst(self):
        self.a.ready()
        self.b.ready()
        start = self.a.stamps[-1]
        self.world.haven.clock = lambda: start
        for i in range(1, 5):
            self.b.step((i, 1, 1), i)
        self.assertEqual(self.a.stamps, [(start+i) % 2**32 for i in range(5)])

    def test_invalid_and_out_of_order(self):
        a, b = self.a, self.b
        a.ready()
        b.ready()
        b.step((4, 5, 6), 0xffffffff)
        b.step((7, 8, 9), 1)
        count = len(a.events)
        b.step((1, 1, 1), 1)
        b.step((1, 1, 1), 0xffffffff)
        b.step((4, float("nan"), 9), 2)
        b.step((1, 1, 1), 2, eid=a.avatar_id)
        for raw in (b"", b"\xff", field(3, b"compressed"), field(4, b"x")):
            b.submit("update_pos_info", field(1, b.avatar_id) + field(2, raw))
        self.assertEqual(len(a.events), count)
        self.assertEqual(a.visible[b.avatar_id], (7, 8, 9))

    def test_solo_default(self):
        os.environ.pop("DRGATE_HAVEN_COOP")
        world = gate.GateUdp()
        a, b = View(world, 1), View(world, 2)
        a.ready()
        b.ready()
        self.assertNotEqual(a.space, b.space)
        self.assertFalse(a.visible or b.visible)


if __name__ == "__main__":
    unittest.main()
