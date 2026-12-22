"""Two independent offline gameplay views. No server sockets or game data. -AA"""
import asyncio
import os
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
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
        self.entity_id = b"selection"
        self.guids[self.entity_id] = 1
        self.roster = {}
        self.visible = {}
        self.creates = {}
        self.facing = {}
        self.events = []
        self.stamps = []
        self.wire_space = None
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
            if f[1] == [self.entity_id]:
                # Save-aware adapters may answer an invalid selection explicitly.
                assert args[0] != 0
                return
            self.map_id, self.wire_space = args[:2]
        elif op == gate.CLIENT["area_create_entity"] and f[4] == [0]:
            assert f[12] == [self.wire_space.encode()] and f[11] == [0]
            assert f[1] == [b"Avatar"]
            assert f[3][0] not in self.roster
            self.roster[f[3][0]] = f[2][0]
            self.creates[f[2][0]] = frame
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
                angles = parse(info[5][0])
                self.facing[eid] = tuple(struct.unpack("<f", angles[i][0])[0] for i in (1, 2, 3))
                self.stamps.append(info[7][0])
                self.visible[eid] = tuple(struct.unpack("<d", pos[i][0])[0] for i in (4, 5, 6))
        elif op == gate.CLIENT["destroy_entity"]:
            assert f[3][0] not in self.visible
            del self.creates[f[3][0]]
            del self.facing[f[3][0]]

    def submit(self, method, body):
        self.game_message(struct.pack("<IH", len(body) + 2, gate.GAME_SERVICE.index(method)) + body)

    def ready(self, name="Space.OnTeleportDone", eid=None):
        method = field(2, gate.zigzag(gate.rpc_index(name)))
        self.submit("entity_method", field(1, eid or self.avatar_id) + field(3, method))

    def step(self, xyz, stamp, outer=False, double=False, eid=None, direction=()):
        key, fmt = (33, "<Bd") if double else (13, "<Bf")
        pos = b"".join(struct.pack(fmt, key + 8*i, v) for i, v in enumerate(xyz))
        info = field(4, pos) + field(9, eid or self.avatar_id) + field(18, stamp)
        if direction:
            info += field(5, b"".join(struct.pack("<Bf", 13 + 8*i, v) for i, v in enumerate(direction)))
        body = field(1, self.avatar_id) + field(2, info)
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
        directory = self.enterContext(tempfile.TemporaryDirectory())
        db = gate.GateDb(str(Path(directory) / "empty"))
        for i in range(1, 5):
            db.add_avatar({"roleid": str(i), "name": "Player" + str(i), "level": 1})
        change = patch.object(gate, "DB", db)
        change.start()
        self.addCleanup(change.stop)
        self.world = gate.GateUdp()
        self.a, self.b = View(self.world, 1), View(self.world, 2)

    def test_reciprocal_movement(self):
        a, b = self.a, self.b
        self.assertEqual((a.map_id, a.wire_space), (100101, b.wire_space))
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
        self.assertNotEqual(other.wire_space, self.a.wire_space)
        with patch.dict(os.environ, {"DRGATE_SPACENO": "1234"}):
            elsewhere = View(self.world, 4)
            elsewhere.ready()
        self.b.ready()
        self.a.step((2, 3, 4), 3)
        self.assertFalse(other.visible or elsewhere.visible)
        self.assertEqual(len(self.a.visible), 1)

    def test_yaw_only_keeps_other_axes(self):
        a, b = self.a, self.b
        a.ready()
        b.step((1, 2, 3), 1, direction=(0.5, 0.25, -0.5))
        b.ready()
        self.assertEqual(a.facing[b.avatar_id], (0.5, 0.25, -0.5))
        b.step((2, 3, 4), 2, outer=True, direction=(1.5,))
        self.assertEqual(a.facing[b.avatar_id], (1.5, 0.25, -0.5))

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

    def test_character_switch_keeps_only_current_avatar(self):
        a, b = self.a, self.b
        a.ready()
        b.ready()
        extra = b.area_create("LocalMarker")
        keep = {b.entity_id, extra}
        for role in (3, 2, 4, 3, 2):
            old = b.avatar_id
            b.avatar_login(role)
            self.assertEqual(set(b.guids), keep | {b.avatar_id})
            before = len(b.events)
            b.cs_System__ClientPing(old, 123)
            self.assertEqual(len(b.events), before)
            b.ready()
            self.assertEqual(list(a.visible), [b.avatar_id])

    def test_final_appearance_and_checkpoint(self):
        class Trial(View):
            def area_create(self, cls, props=None):
                # Gameplay adapters can choose an unlocked character here.
                return super().area_create(cls, dict(props, charid="TrialAppearance",
                                                      local_only="PrivateCheckpoint"))

            def entity_call(self, name, *args, eid=None):
                if name == "OnTeleportIn":
                    args = (*args[:2], [3, 4, 5], *args[3:])
                super().entity_call(name, *args, eid=eid)

        a = self.a
        trial = Trial(self.world, 3)
        a.ready()
        trial.ready()
        create = a.creates[trial.avatar_id]
        self.assertIn(b"TrialAppearance", create)
        self.assertNotIn(b"PrivateCheckpoint", create)
        self.assertEqual(a.visible, {trial.avatar_id: (3, 4, 5)})
        self.assertIn(a.avatar_id, trial.visible)

    def test_parallel_handlers_stop_on_replacement(self):
        class Tracker(View):
            samples = 0

            def on_game_update_pos_info(self, fields):
                self.samples += 1

            on_update_pos_info = on_game_update_pos_info

        a = self.a
        old = Tracker(self.world, 3)
        a.ready()
        old.ready()
        old.step((1, 2, 3), 1)
        old.step((4, 5, 6), 2, outer=True)
        old.step((7, 8, 9), 1)
        self.assertEqual(a.visible, {old.avatar_id: (4, 5, 6)})
        self.assertEqual(old.samples, 2)
        new = Tracker(self.world, 3)
        new.ready()
        old.step((9, 9, 9), 3)
        old.step((9, 9, 9), 4, outer=True)
        new.step((2, 3, 4), 1)
        self.assertEqual((old.samples, new.samples), (2, 1))
        self.assertEqual(a.visible, {new.avatar_id: (2, 3, 4)})

    def test_map_departure_and_return(self):
        a, b = self.a, self.b
        a.ready()
        b.ready()
        b.entity_call("OnTeleportIn", 1234, "other", [1, 2, 3], eid=b.avatar_id)
        b.ready()
        b.step((7, 8, 9), 1)
        self.assertFalse(a.visible or b.visible)
        b.entity_call("OnTeleportIn", 100101, "solo", [8, 9, 10], eid=b.avatar_id)
        self.assertFalse(a.visible or b.visible)
        b.ready()
        self.assertEqual(a.wire_space, b.wire_space)
        self.assertEqual(a.visible, {b.avatar_id: (8, 9, 10)})

    def test_world_adapter_shares_id_and_waits_for_its_own_map(self):
        loaded = []

        class WorldView(View):
            on_space_loaded_hooks = [lambda player: loaded.append(player.wire_space)]

            def entity_call(self, name, *args, eid=None):
                if name == "OnTeleportIn":
                    self.space = SimpleNamespace(spaceno=args[0], spaceid=args[1].encode(), loaded=False)
                return super().entity_call(name, *args, eid=eid)

            def cs_Space__OnTeleportDone(self, eid):
                self.space.loaded = True
                for hook in self.on_space_loaded_hooks:
                    hook(self)

        a, b = WorldView(self.world, 3), WorldView(self.world, 4)
        self.assertIsNot(a.space, b.space)
        self.assertEqual(a.space.spaceid, b.space.spaceid)
        self.assertEqual(a.space.spaceid, a.wire_space.encode())
        a.ready()
        b.ready("AvatarLogin.OnLoginProcessComplete")
        self.assertFalse(a.visible or b.visible)
        b.ready()
        self.assertEqual(loaded, [a.wire_space, b.wire_space])
        self.assertEqual(len(WorldView.on_space_loaded_hooks), 1)
        self.assertEqual(list(a.visible), [b.avatar_id])
        self.assertEqual(list(b.visible), [a.avatar_id])

    def test_map_handler_and_peer_share_placement(self):
        arrivals = []

        class Travel(View):
            def entity_call(self, name, *args, eid=None):
                if name == "OnTeleportIn":
                    self.spaceno, self.space_id = args[:2]
                return super().entity_call(name, *args, eid=eid)

            def cs_Space__OnTeleportDone(self, eid, *rest):
                arrivals.append(self.space_id)

        a, b = self.a, Travel(self.world, 3)
        a.ready()
        b.ready(eid=b"wrong")
        self.assertFalse(arrivals)
        b.step((1, 2, 3), 1)
        b.ready()
        b.ready()
        self.assertEqual(arrivals, [a.wire_space])
        self.assertEqual(b.space_id, b.wire_space)
        self.assertEqual(a.visible, {b.avatar_id: (1, 2, 3)})
        create = parse(a.creates[b.avatar_id][6:])
        props = parse(create[6][0])
        initial = parse(props[2][0])
        self.assertEqual(initial[1], create[3])
        pos = parse(initial[4][0])
        self.assertEqual(tuple(struct.unpack("<f", pos[i][0])[0] for i in (1, 2, 3)), (1, 2, 3))

    def test_repeat_selection(self):
        self.a.ready()
        self.b.ready()
        before = list(self.a.events), list(self.b.events)
        for role in ("2", 2):
            self.b.cs_ReqAvatarLogin(None, role)
        self.assertEqual(before, (self.a.events, self.b.events))
        original = self.b.avatar_id
        for role in ("unknown", 999):
            self.b.cs_ReqAvatarLogin(None, role)
            self.assertEqual(self.b.avatar_id, original)
            self.assertEqual(before[0], self.a.events)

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
        self.assertNotEqual(a.wire_space, b.wire_space)
        self.assertFalse(a.visible or b.visible)


if __name__ == "__main__":
    unittest.main()
