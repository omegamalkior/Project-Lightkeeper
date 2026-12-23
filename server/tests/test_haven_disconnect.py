"""PL-SIM-2312 #24. Local membership events only, with synthetic state. -A"""
import gc
from pathlib import Path
import sys
import unittest
import weakref

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from haven_roster import Haven


class Observer:
    """Each appearance permits one removal. Movement requires a prior appearance."""

    def __init__(self, roster, role, point=(1, 2, 3), *, enter=True):
        self.haven, self.haven_member = roster, None
        self.name = str(role)
        self._haven_avatar = self.name, {"uid": role}
        self.guids = {self.name: role}
        self.visible = {}
        self.events = []
        self.after_show = self.after_hide = None
        if enter:
            roster.teleport(self, (100101, "entry", point, 0))

    def ready(self):
        self.haven.ready(self, self.name)
        return self

    def depart(self):
        self.haven.leave(self, clear_view=True)

    def show_peer(self, peer, space):
        if peer.eid == self.name or peer.eid in self.visible:
            raise AssertionError("self or duplicate appearance")
        self.visible[peer.eid] = peer.position
        self.events.append(("show", peer.eid))
        if self.after_show:
            action, self.after_show = self.after_show, None
            action()

    def move_peer(self, peer):
        if peer.eid not in self.visible:
            raise AssertionError("movement before appearance")
        self.visible[peer.eid] = peer.position
        self.events.append(("move", peer.eid))

    def hide_peer(self, peer):
        del self.visible[peer.eid]
        self.events.append(("hide", peer.eid))
        if self.after_hide:
            action, self.after_hide = self.after_hide, None
            action()


class TestDisconnect(unittest.TestCase):
    def setUp(self):
        self.w = Haven("local", lambda: 100)
        self.a = Observer(self.w, 11).ready()
        self.b = Observer(self.w, 22).ready()

    def assert_clean(self, *actors):
        for actor in actors:
            actor.depart()
        self.assertFalse(self.w.members or self.w.pending)
        for actor in actors:
            self.assertFalse(actor.visible)
            self.assertIsNone(actor.haven_member)

    def test_duplicate_events(self):
        old = self.b.haven_member
        self.b.ready()
        self.assertTrue(self.w.observe(old, (8, 7, 6), 1))
        self.assertFalse(self.w.observe(old, (0, 0, 0), 1))
        self.b.depart()
        self.b.depart()
        self.b.ready()
        self.assertFalse(self.w.observe(old, (7, 7, 7), 2))
        self.assertEqual(self.a.events, [("show", "22"), ("move", "22"), ("hide", "22")])
        self.assertEqual(self.b.events, [("show", "11"), ("hide", "11")])
        self.assert_clean(self.a, self.b)

    def test_missing_and_canceled_members(self):
        absent = Observer(self.w, 22, enter=False)
        absent.ready()
        absent.depart()
        self.assertFalse(self.w.observe(None, (7, 8, 9), 1))
        canceled = Observer(self.w, 22)
        canceled.depart()
        canceled.ready()
        self.assertIs(self.w.members[22].player, self.b)
        self.assertEqual(self.a.events, [("show", "22")])
        self.assertFalse(canceled.events or absent.events or self.w.pending)
        self.assert_clean(self.a, self.b)

    def test_joiner_leaves_before_first_reciprocal_appearance(self):
        c = Observer(self.w, 33)
        c.after_show = c.depart
        c.ready()
        self.assertEqual(c.events, [("show", "11"), ("hide", "11")])
        self.assertEqual(self.a.events, [("show", "22")])
        self.assertEqual(self.b.events, [("show", "11")])
        self.assertEqual(set(self.w.members), {11, 22})
        self.assert_clean(self.a, self.b, c)

    def test_joiner_leaves_between_observers(self):
        c = Observer(self.w, 33)
        self.a.after_show = c.depart
        c.ready()
        self.assertEqual(self.a.events[-2:], [("show", "33"), ("hide", "33")])
        self.assertEqual(self.b.events, [("show", "11")])
        self.assertEqual(c.events, [("show", "11"), ("hide", "11")])
        self.assert_clean(self.a, self.b, c)

    def test_movement_during_appearance(self):
        c = Observer(self.w, 33)
        self.a.after_show = lambda: self.w.observe(c.haven_member, (3, 5, 8), 4)
        c.ready()
        self.assertEqual(self.a.events[-2:], [("show", "33"), ("move", "33")])
        self.assertEqual(self.b.events, [("show", "11"), ("show", "33")])
        self.assertEqual(self.a.visible["33"], (3, 5, 8))
        self.assertEqual(self.b.visible["33"], (3, 5, 8))
        self.assert_clean(self.a, self.b, c)

    def test_second_departure_during_cleanup(self):
        c = Observer(self.w, 33).ready()
        self.a.after_hide = self.b.depart
        c.depart()
        self.assertEqual(list(self.w.members), [11])
        self.assertFalse(self.b.visible, "departing observer kept an obsolete member")
        for actor in (self.a, self.b, c):
            self.assertEqual(sum(event == "hide" for event, _ in actor.events), 2)
        self.assert_clean(self.a, self.b, c)

    def test_detached_member_is_released(self):
        c = Observer(self.w, 33).ready()
        retired = weakref.ref(c.haven_member)
        self.w.leave(c)
        self.w.leave(c)
        self.assertFalse(any(event == "hide" for event, _ in c.events))
        for observer in (self.a, self.b):
            self.assertNotIn("33", observer.visible)
            self.assertEqual(observer.events.count(("hide", "33")), 1)
        gc.collect()
        self.assertIsNone(retired())
        self.assert_clean(self.a, self.b)

    def test_replacement_during_cleanup(self):
        c = Observer(self.w, 33).ready()
        old = c.haven_member
        replacement = Observer(self.w, 33, (4, 5, 6))
        self.a.after_hide = replacement.ready
        c.depart()
        c.depart()
        self.assertFalse(self.w.observe(old, (99, 99, 99), 9))
        for actor in (self.a, self.b):
            self.assertEqual(actor.events[-3:], [("show", "33"), ("hide", "33"), ("show", "33")])
            self.assertEqual(actor.visible["33"], (4, 5, 6))
        self.assertIs(self.w.members[33], replacement.haven_member)
        self.assert_clean(self.a, self.b, c, replacement)

    def test_rebuild_in_reverse_order(self):
        first, second = (8, 9, 1), (2, 5, 7)
        old = self.b.haven_member
        self.assertTrue(self.w.observe(self.a.haven_member, first, 1))
        self.assertTrue(self.w.observe(old, second, 1))
        before = self.a.visible.copy(), self.b.visible.copy()
        self.assertEqual(before, ({"22": second}, {"11": first}))
        self.assert_clean(self.a, self.b)
        self.w = Haven("local", lambda: 200)
        b = Observer(self.w, 22, second).ready()
        a = Observer(self.w, 11, first).ready()
        self.assertFalse(self.w.observe(old, (99, 99, 99), 2))
        self.b.depart()
        self.assertEqual((a.visible, b.visible), before)
        self.assertEqual((len(a.events), len(b.events)), (1, 1))
        self.assert_clean(a, b)


if __name__ == "__main__":
    unittest.main()
