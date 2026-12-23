"""Local lifecycle tests with synthetic views. No client or service is started."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from haven_roster import Haven

with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, DRGATE_DB=str(Path(tmp) / "unused")):
    import gate


class View:
    """Supply only the state read by the current map-entry and arrival methods."""

    def __init__(self, roster, name, role):
        self.haven, self.haven_member = roster, None
        self.avatar_id = name
        self._haven_avatar = name, {"uid": role, "name": name, "unknown": "local"}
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
        self.enter()

    def enter(self, place=100101, point=(5, 6, 7)):
        gate.GateSession.enter_space(self, place, point, 0.)

    def entity_call(self, name, *args, **kwargs):
        if self.haven:
            self.haven.teleport(self, args)

    def arrive(self):
        gate.GateSession.cs_Space__OnTeleportDone(self, self.avatar_id)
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
        self.world = Haven("shared", lambda: 100)
        self.a, self.b = View(self.world, "A", 1), View(self.world, "B", 2)
        self.a.arrive()
        self.b.arrive()

    def test_arrival_preserves_current_release_population(self):
        sequence = ["rewards", "scripts", "people", "enemies", "combat"]
        if hasattr(gate, "quests"):
            sequence.insert(2, "prepare")
            sequence.append("quests")
        for roster in (None, self.world):
            with self.subTest(enabled=bool(roster)):
                actor = View(roster, "visitor", 3)
                for step, count in enumerate((1, 1, 1, 2, 3, 4)):
                    if step == 2:
                        gate.prologue.Prologue.teleport(actor, (9, 8, 7))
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
        x, y = View(w, "A", 1), View(w, "B", 2)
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
        new = View(self.world, "C", 2)
        self.a.after_hide = lambda: self.world.leave(new)
        new.arrive()
        self.assertFalse(self.a.visible or self.world.pending)
        self.assertEqual(list(self.world.members), [1])

    def test_third_view_supersedes_loading_replacement(self):
        new = View(self.world, "C", 2)
        third = []
        self.a.after_hide = lambda: third.append(View(self.world, "D", 2))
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
        new = View(self.world, "C", 2)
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
        gate.prologue.Prologue.teleport(self.b, (8, 10, 11))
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
                    a, old = View(w, "A", 1), View(w, "B", 2)
                    a.arrive()
                    old.arrive()
                    profile = object()
                    old._checkpoints = tracker(profile)
                    new = View(w, "C", 2)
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
                a, old = View(w, "A", 1), View(w, "B", 2)
                a.arrive()
                old.arrive()
                profile = object()
                old._checkpoints = tracker(profile)
                new = View(w, "C", 2)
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


if __name__ == "__main__":
    unittest.main()
