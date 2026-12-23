"""Local lifecycle tests with synthetic views. No client or service is started."""
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from haven_roster import Haven
from progress.world import Checkpoints


class View:
    """Supply only the state read by the current map-entry and arrival methods."""

    def __init__(self, gate_mod, roster, name, role, *, props=None, position=(5, 6, 7), enter=True):
        self._gate = gate_mod
        self.haven, self.haven_member = roster, None
        self.avatar_id = name
        self._haven_avatar = name, (dict(props) if props is not None
                                    else {"uid": role, "name": name, "unknown": "local"})
        self.guids = {name: role}
        self.visible, self.events = {}, []
        self.after_hide = None
        self.scripts, self.people = [], set()
        self.filled = None
        self.enemies = SimpleNamespace(leave=lambda: self.events.append("leave"),
                                       arrive=lambda: self.events.append("enemies"))
        self.rewards = SimpleNamespace(ground={}, new_day=lambda: self.events.append("rewards"))
        self.combat = SimpleNamespace(arrive=lambda: self.events.append("combat"))
        self.quests = SimpleNamespace(prepare=lambda: self.events.append("prepare"),
                                      arrive=lambda: self.events.append("quests"))
        if enter:
            self.enter(point=position)

    def enter(self, place=100101, point=(5, 6, 7)):
        self._gate.GateSession.enter_space(self, place, point, 0.)

    def entity_call(self, name, *args, **kwargs):
        if self.haven and name == "OnTeleportIn":
            self.haven.teleport(self, args)

    def arrive(self):
        self._gate.GateSession.cs_Space__OnTeleportDone(self, self.avatar_id)
        if self.haven:
            self.haven.ready(self, self.avatar_id)

    def join_scripts(self):
        self.events.append("scripts")

    def show_people(self):
        self.in_space["marker"] = self.spaceno
        self.events.append("people")

    def show_peer(self, member, space):
        if member.eid in self.visible or member.eid == self.avatar_id or space != self.space_id:
            raise AssertionError("Unexpected peer")
        self.visible[member.eid] = member.position

    def move_peer(self, member):
        if member.eid not in self.visible:
            raise AssertionError("Moved an absent peer")
        self.visible[member.eid] = member.position

    def hide_peer(self, member):
        del self.visible[member.eid]
        if self.after_hide:
            call, self.after_hide = self.after_hide, None
            call()


def tracker(profile):
    return SimpleNamespace(profile=profile, role="2", space=100101, last=[5, 6, 7],
                           stale=False, candidate=None, next_save=0)


class TestRoster(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ))
        for key in list(os.environ):
            if key.startswith(("DRGATE_", "LIGHTKEEPER_")):
                del os.environ[key]
        os.environ["DRGATE_DB"] = str(self.root / "unused.json")
        self.enterContext(patch.dict(sys.modules))
        for name in ("gate", "abilities", "characters", "combat", "enemies", "prologue", "quests", "rewards"):
            sys.modules.pop(name, None)
        import gate
        self.gate = gate
        self.world = Haven("shared", lambda: 100)
        self.a, self.b = View(self.gate, self.world, "A", 1), View(self.gate, self.world, "B", 2)
        self.a.arrive()
        self.b.arrive()

    def test_arrival_preserves_current_release_population(self):
        sequence = ["rewards", "scripts", "people", "enemies", "combat"]
        if hasattr(self.gate, "quests"):
            sequence.insert(2, "prepare")
            sequence.append("quests")
        for roster in (None, self.world):
            with self.subTest(enabled=bool(roster)):
                actor = View(self.gate, roster, "visitor", 3)
                for step, count in enumerate((1, 1, 1, 2, 3, 4)):
                    if step == 2:
                        self.gate.prologue.Prologue.teleport(actor, (9, 8, 7))
                    elif step >= 3:
                        actor.enter(321 if step == 4 else 100101)
                    actor.arrive()
                    self.assertEqual(actor.in_space.get("marker"), actor.spaceno)
                    for event in ("enemies", "scripts", "rewards", "combat", "people"):
                        self.assertEqual(actor.events.count(event), count, (step, event))
                    self.assertEqual([e for e in actor.events if e != "leave"], sequence * count)
                    self.assertEqual(len(actor.visible), 2 if roster and step != 4 else 0)

    def test_same_role_numbers_in_another_instance(self):
        w = Haven("shared", lambda: 100)
        x, y = View(self.gate, w, "A", 1), View(self.gate, w, "B", 2)
        x.arrive()
        y.arrive()
        self.assertTrue(self.world.observe(self.a.haven_member, (10, 2, 3), 1))
        self.assertTrue(self.world.observe(self.b.haven_member, (21, 8, 13), 1))
        self.assertEqual(x.visible, {"B": (5, 6, 7)})
        self.assertEqual(y.visible, {"A": (5, 6, 7)})
        self.assertTrue(w.observe(y.haven_member, (7, 6, 1), 1))
        self.assertFalse(w.observe(self.b.haven_member, (77, 6, 8), 2))
        w.leave(self.b)
        self.assertIs(self.b.haven_member, self.world.members[2])
        self.assertEqual(self.a.visible, {"B": (21, 8, 13)})
        self.assertEqual(self.b.visible, {"A": (10, 2, 3)})
        self.assertEqual(x.visible, {"B": (7, 6, 1)})

    def test_appearance_omits_other_local_state(self):
        self.assertEqual(self.world.members[2].props, {"uid": 2, "name": "B"})

    def test_canceled_replacement_during_departure(self):
        new = View(self.gate, self.world, "C", 2)
        self.a.after_hide = lambda: self.world.leave(new)
        new.arrive()
        self.assertFalse(self.a.visible or self.world.pending)
        self.assertEqual(list(self.world.members), [1])

    def test_third_view_supersedes_loading_replacement(self):
        new = View(self.gate, self.world, "C", 2)
        third = []
        self.a.after_hide = lambda: third.append(View(self.gate, self.world, "D", 2))
        new.arrive()
        self.assertFalse(self.a.visible)
        third[0].arrive()
        self.world.leave(new)
        self.assertEqual(self.a.visible, {"D": (5, 6, 7)})
        self.assertEqual(third[0].visible, {"A": (5, 6, 7)})
        self.assertFalse(self.world.pending)

    def test_late_sample_after_map_change_or_rejoin(self):
        departed = self.b.haven_member
        self.b.enter(321)
        self.assertFalse(self.a.visible or self.b.visible)
        self.b.enter()
        self.b.arrive()
        current = self.b.haven_member
        self.assertFalse(self.world.observe(departed, (77, 6, 8), 33))
        self.world.leave(self.b)
        self.world.leave(self.b)
        new = View(self.gate, self.world, "C", 2)
        new.arrive()
        self.b.arrive()
        self.assertFalse(self.world.observe(current, (77, 6, 8), 34))
        self.assertTrue(self.world.observe(new.haven_member, (7, 8, 9), 1))
        self.assertEqual(self.a.visible, {"C": (7, 8, 9)})
        self.world.leave(new)
        self.world.leave(self.a)
        self.assertFalse(self.world.members or self.world.pending)

    def test_reposition_preserves_visibility_and_ignores_old_movement(self):
        hides = []
        self.a.after_hide = lambda: hides.append("B")
        self.gate.prologue.Prologue.teleport(self.b, (8, 10, 11))
        self.assertEqual(self.a.visible, {"B": (5, 6, 7)})
        self.assertEqual(self.b.visible, {"A": (5, 6, 7)})
        self.assertFalse(self.world.observe(self.b.haven_member, (70, 2, 1), 50))
        self.b.arrive()
        self.b.arrive()
        self.assertEqual(self.a.visible, {"B": (8, 10, 11)})
        self.assertFalse(hides)
        self.assertTrue(self.world.observe(self.b.haven_member, (9, 10, 11), 1))
        self.assertEqual(self.a.visible, {"B": (9, 10, 11)})
        self.b.enter(321)
        self.assertEqual(hides, ["B"])
        self.assertFalse(self.a.visible or self.b.visible)

    def test_new_checkpoint_and_buffered_pose_have_distinct_lifetimes(self):
        for leave_first in (True, False):
            for serial in (None, 4):
                with self.subTest(leave_first=leave_first, serial=serial):
                    w = Haven("other", lambda: 100)
                    a, old = View(self.gate, w, "A", 1), View(self.gate, w, "B", 2)
                    a.arrive()
                    old.arrive()
                    profile = object()
                    old._checkpoints = tracker(profile)
                    new = View(self.gate, w, "C", 2)
                    new._checkpoints = tracker(profile)
                    old._checkpoints.last = [21, 8, 13]
                    old._checkpoints.candidate = ([90, 7, 8], 140)
                    old._checkpoints.next_save = 148
                    if leave_first:
                        w.leave(old)
                    self.assertFalse(w.observe(new.haven_member, (31, 12, 4), serial))
                    new.arrive()
                    new.arrive()
                    self.assertEqual(a.visible, {"C": (31, 12, 4)})
                    self.assertEqual(new._checkpoints.last, [21, 8, 13])
                    self.assertIsNot(old._checkpoints.last, new._checkpoints.last)
                    self.assertEqual(new._checkpoints.next_save, 148)
                    self.assertIsNone(new._checkpoints.candidate)

    def test_saves_transfer_only_between_compatible_views(self):
        for field, value in ((None, None), ("stale", True), ("role", "1"), ("space", 321),
                             ("profile", object()), ("last", [1, 2, 3])):
            with self.subTest(changed=field):
                w = Haven("other", lambda: 100)
                a, old = View(self.gate, w, "A", 1), View(self.gate, w, "B", 2)
                a.arrive()
                old.arrive()
                profile = object()
                old._checkpoints = tracker(profile)
                new = View(self.gate, w, "C", 2)
                new._checkpoints = tracker(profile)
                if field:
                    setattr(new._checkpoints, field, value)
                initial = list(new._checkpoints.last)
                old._checkpoints.last = [21, 8, 13]
                new.arrive()
                self.assertEqual(new._checkpoints.last, initial if field else [21, 8, 13])
                self.assertEqual(a.visible["C"], (5, 6, 7) if field else (21, 8, 13))

    def test_rejected_positions_do_not_consume_a_serial(self):
        m = self.b.haven_member
        for value in ((float("nan"), 1, 2), (1, 2), (0, 1, 1e9), (0, False, 1)):
            self.assertFalse(self.world.observe(m, value, 7))
        self.assertEqual(self.a.visible, {"B": (5, 6, 7)})
        self.assertTrue(self.world.observe(m, (2, 3, 4), 7))
        self.assertFalse(self.world.observe(m, (4, 5, 6), 6))
        self.assertFalse(self.world.observe(m, (4, 5, 6), 7))
        self.assertEqual(self.a.visible, {"B": (2, 3, 4)})

    def test_wrap_and_multiple_samples_in_one_tick(self):
        m = self.b.haven_member
        self.assertTrue(self.world.observe(m, (8, 9, 10), 0xffffffff, (1., 2., 3.)))
        self.assertTrue(self.world.observe(m, (9, 10, 11), 0, (4.,)))
        self.assertEqual(m.direction, (4., 2., 3.))
        self.assertEqual(m.stamp, 102)
        self.assertEqual(self.a.visible["B"], (9, 10, 11))

    def test_malformed_teleport_and_bounds_are_rejected(self):
        """Stability audit guards: bad teleport args, float32 direction, u32 clock, re-entrant teleport. -G"""
        # Short teleport args do not raise.
        self.assertEqual(self.world.teleport(self.b, (100101, "shared")), (100101, "shared"))
        self.assertEqual(self.a.visible, {"B": (5, 6, 7)})

        # Malformed reposition coordinates never broadcast NaN/Inf/bool/out-of-range to peers.
        for bad in ((float("nan"), 0, 0), (float("inf"), 1, 2), (0, False, 1), (0, 1, 1e9), (1, 2)):
            self.world.teleport(self.b, (100101, "shared", bad, 0.0))
            self.b.arrive()
            self.assertEqual(self.a.visible, {"B": (5, 6, 7)})
            self.assertIsNone(self.b.haven_member.reposition)

        # Malformed initial Haven entry does not register a poisoned pending member.
        stranger = View(self.gate, self.world, "X", 99, enter=False)
        self.world.teleport(stranger, (100101, "fresh", (float("nan"), 2, 3), 0.0))
        self.assertIsNone(stranger.haven_member)
        self.assertNotIn(99, self.world.pending)

        # Float32-overflow direction is ignored while valid position still updates.
        m = self.b.haven_member
        before_dir = m.direction
        self.assertTrue(self.world.observe(m, (6, 7, 8), 1, (1e308, 0.0, 0.0)))
        self.assertEqual(m.direction, before_dir)
        struct.pack("<fff", *m.direction)

        # Clocks above 32 bits are masked to u32 on both teleport and movement notifications.
        ticks = iter((0x1_0000_0005, 0x1_0000_0006))
        w = Haven("u32", lambda: next(ticks))
        p = View(self.gate, w, "U", 55)
        p.arrive()
        self.assertEqual(p.haven_member.stamp, 5)
        self.assertTrue(w.observe(p.haven_member, (6, 7, 8), 1))
        self.assertEqual(p.haven_member.stamp, 6)

        # Re-entrant teleport during leave() hide callback is not clobbered by the outer call.
        def reenter():
            self.b._haven_avatar = ("B", {"uid": 2, "name": "inner"})
            self.b._haven_retired = False
            self.world.teleport(self.b, (100101, "inner", (9, 9, 9), 0.0))

        self.a.after_hide = reenter
        self.world.teleport(self.b, (100101, "outer", (8, 8, 8), 0.0))
        self.assertEqual(self.b.haven_member.position, (9, 9, 9))
        self.assertEqual(self.b.haven_member.props["name"], "inner")
        self.b.arrive()
        self.assertEqual(self.a.visible, {"B": (9, 9, 9)})

    def test_selection_and_checkpoints_survive_replacement_and_reopen(self):
        """Combined path with Characters selection/equip, fast-travel validation, CharacterStore and Checkpoints. -G"""
        tables = {
            "RoleData": {
                "h308": {"isFormal": True, "charid": "a803", "bodyType": 0},
                "h42": {"isFormal": True, "charid": "p42", "bodyType": 1},
            },
            "ReliquaryData": {},
            "WeaponData": {},
            "SpaceData": {"100101": {"NonCombatArea": True}},
            "DestinationMapData": {
                "bad_pin": {"transportSpace": 100101, "transportPosition": [float("nan"), 0, 0]},
                "haven_pin": {"transportSpace": 100101, "transportPosition": [12.0, 6.0, 14.0], "transportYaw": 1.5},
            },
        }
        gate = self.gate
        gate.characters.everybody.cache_clear()
        self.addCleanup(gate.characters.everybody.cache_clear)

        def make_view(db, world, name, role_num):
            key = str(role_num)
            avatar = db.avatars()[key]
            saved = db.profile.read(key).system("world").get("positions", {}).get("100101")
            start = list(saved) if saved else [5, 6, 7]
            actor = View(gate, world, name, role_num, enter=False)
            actor.avatar = avatar
            actor.ammo, actor.slot, actor.equipped = {}, "", {}
            actor.abilities = SimpleNamespace(first=lambda *args: {}, leave=Mock(), become=Mock())
            actor.combat = SimpleNamespace(arrive=lambda: actor.events.append("combat"), recover=Mock())
            actor.quests = SimpleNamespace(prepare=lambda: actor.events.append("prepare"),
                                           arrive=lambda: actor.events.append("quests"),
                                           event=Mock())
            actor.set_props = Mock()
            actor.set_attr = Mock()
            actor.arm = Mock()
            actor.draw = Mock()
            actor.log = Mock()
            actor.take = Mock()
            actor.enter_space = lambda sp, pos, yaw=0.0, ex=None: gate.GateSession.enter_space(actor, sp, pos, yaw, ex)
            chars = gate.characters.Characters(actor)
            props = chars.props(role_num, avatar.get("role", gate.characters.WOLF))
            actor.weapons = props["Backpack_weaponData"]
            chars.ready(props)
            props.update(uid=role_num, name=avatar["name"], localOnly="omit")
            actor.characters = chars
            actor._haven_avatar = (name, props)
            actor._checkpoints = Checkpoints(db.profile, key, 100101, start)
            actor.enter(point=start)
            return actor

        def commit_move(world, actor, point, at, serial):
            for step in (0, 1):
                with patch.object(time, "monotonic", return_value=at + 2 * step):
                    self.assertTrue(world.observe(actor.haven_member, point, serial + step))
                    actor._checkpoints.observe(point)

        with (patch.object(gate.combat, "table", side_effect=lambda name: tables.get(name, {})),
              patch.object(gate, "game_table", side_effect=lambda name: tables.get(name, {}))):
            for leave_first in (True, False):
                with self.subTest(leave_first=leave_first):
                    path = self.root / f"combined-{leave_first}.json"
                    db = gate.DB = gate.GateDb(str(path))
                    for role_id in ("11", "22"):
                        db.add_avatar({"roleid": role_id, "name": "P" + role_id, "prefabID": "a803"})
                    w = Haven("shared", lambda: 100)
                    a = make_view(db, w, "A", 11)
                    b = make_view(db, w, "B", 22)
                    a.arrive()
                    b.arrive()

                    # Switch character selection while in Haven (non-combat area stays unarmed).
                    b.characters.take("h42")
                    self.assertEqual(db.avatars()["22"]["role"], "h42")
                    self.assertEqual(db.profile.read("22").system("play")["character"], 42)
                    self.assertEqual(b.ammo, {})
                    b.arm.assert_not_called()

                    # Transactional equip on current main (#21/#32) preserves Haven peer visibility.
                    w_uid = next(iter(b.weapons))
                    b.characters.equip("h42", "kinetic", w_uid)
                    self.assertEqual(a.visible, {"B": (5, 6, 7)})

                    # Invalid fast-travel pin (#35) leaves Haven membership untouched.
                    gate.GateSession.cs_Map__InteractPin(b, b.avatar_id, "bad_pin")
                    self.assertEqual(a.visible, {"B": (5, 6, 7)})

                    # Rejected selection save keeps current selection and Haven visibility intact.
                    with patch.object(db.profile, "transact", return_value=False):
                        b.characters.take("h308")
                    self.assertEqual(b.characters.role, "h42")
                    self.assertEqual(a.visible, {"B": (5, 6, 7)})

                    # Save movement checkpoints on the shared profile while a replacement loads.
                    commit_move(w, a, (10, 2, 3), 100, 1)
                    commit_move(w, b, (6, 9, 14), 100, 1)
                    old_handle = b.haven_member
                    replacement = make_view(db, w, "C", 22)
                    commit_move(w, b, (21, 8, 13), 120, 5)
                    if leave_first:
                        w.leave(b)
                    replacement.arrive()
                    self.assertFalse(w.observe(old_handle, (99, 99, 99), 9))
                    self.assertEqual(w.members[22].props, {
                        "uid": 22, "name": "P22", "charid": "p42", "bodyType": 1,
                        "Reliquary_nowReliquaryID": 42, "Role_roleID": "h42",
                    })
                    self.assertEqual(a.visible, {"C": (21, 8, 13)})
                    self.assertEqual(replacement._checkpoints.last, [21, 8, 13])
                    w.leave(a)
                    w.leave(replacement)
                    self.assertFalse(w.members or w.pending)

                    # Cold reopen in reverse order restores both selection and saved positions.
                    before_reopen = path.read_bytes()
                    db2 = gate.DB = gate.GateDb(str(path))
                    w2 = Haven("shared", lambda: 200)
                    b2 = make_view(db2, w2, "B2", 22)
                    b2.arrive()
                    a2 = make_view(db2, w2, "A2", 11)
                    a2.arrive()
                    self.assertEqual(b2.characters.role, "h42")
                    self.assertEqual(db2.profile.read("22").system("play")["character"], 42)
                    self.assertEqual(w2.members[22].props["Role_roleID"], "h42")
                    self.assertEqual(w2.members[22].props["Reliquary_nowReliquaryID"], 42)
                    self.assertEqual(w2.members[22].props["charid"], "p42")
                    self.assertEqual(w2.members[22].props["bodyType"], 1)
                    self.assertNotIn("localOnly", w2.members[22].props)
                    self.assertNotIn("Backpack_weaponData", w2.members[22].props)
                    self.assertEqual(a2.visible, {"B2": (21, 8, 13)})
                    self.assertEqual(b2.visible, {"A2": (10, 2, 3)})
                    w2.leave(a2)
                    w2.leave(b2)
                    self.assertEqual(path.read_bytes(), before_reopen)


if __name__ == "__main__":
    unittest.main()
