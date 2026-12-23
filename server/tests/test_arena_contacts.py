"""Offline cross-branch checks. Supply the fork's patrol module to run geometry checks."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(1, str(Path(__file__).resolve().parent))
from arena import Arena
from arena_combat import CombatBridge
from arena_contacts import ContactRouter
from test_arena_combat import Dummy

try:
    import patrol
except ModuleNotFoundError as exc:
    if exc.name != "patrol":
        raise
    patrol = None


def started():
    m = Arena(size=6, target=1, duration=10, delay=2, points=1)
    for n in range(6):
        m.join("R" + str(n))
        m.join("B" + str(n))
    if not m.start():
        raise AssertionError("incomplete lobby")
    return m


class PerspectiveTest(unittest.TestCase):
    def test_both_sides(self):
        m = started()
        h = CombatBridge(m, {p: Dummy() for p in m.players})
        self.assertIsNone(h.standing("R0"))
        self.assertTrue(h.hit("first", "B0", "R0", 10))
        for name in m.players:
            self.assertEqual(h.standing(name)["outcome"], "win" if name[0] == "B" else "loss")
        self.assertIsNone(h.standing("spectator"))

    def test_tie_unresolved(self):
        m = started()
        h = CombatBridge(m, {p: Dummy() for p in m.players})
        h.advance(10)
        self.assertEqual(h.standing("B2")["outcome"], "unresolved")


@unittest.skipIf(patrol is None, "requires optional patrol checkout")
class ContactTest(unittest.TestCase):
    def setUp(self):
        m = started()
        actors = {p: patrol.Actor((10 * (p[0] == "B"), 0, 4 * int(p[1]))) for p in m.players}
        self.host = CombatBridge(m, actors)
        self.router = ContactRouter(self.host, patrol)
        self.record = dict(attackerID="R0", bulletuid="a", bulletID=1, harmID=1,
                           harmType=1, groupID=1, startPos=(0, 0, 0), harmPos=(10, 0, 0),
                           direction=(1, 0, 0), emitTime=0, hitSwordDefendShield=False,
                           crossShields=[])

    def test_ambiguous_target(self):
        for other in ("B1", "R1"):
            with self.subTest(other=other):
                actor = self.host.actors[other]
                old = actor.position
                actor.position = (10, 0, 0)
                self.assertFalse(self.router.resolve("R0", self.record, damage=125))
                self.assertEqual(self.host.actors["B0"].shield, 25)
                actor.position = old

    def test_contact_to_standing(self):
        h, route = self.host, self.router.resolve
        self.assertFalse(route("R1", self.record, damage=125))
        self.assertFalse(route("R0", dict(self.record, direction=(-1, 0, 0)), damage=125))
        self.assertFalse(route("R0", dict(self.record, harmPos=(0, 0, 4),
                                          direction=(0, 0, 1)), damage=125))
        self.assertTrue(route("R0", self.record, damage=25))
        self.assertFalse(route("R0", dict(self.record, bulletuid=b"a"), damage=100))
        self.assertIsNone(h.result())
        self.assertTrue(route("R0", dict(self.record, bulletuid="b"), damage=100))
        self.assertEqual(h.standing("R0")["outcome"], "win")
        self.assertEqual(h.standing("B0")["outcome"], "loss")
        self.assertFalse(route("R0", dict(self.record, bulletuid="c"), damage=100))

    def test_missing_and_invalid_geometry(self):
        reject = self.router.resolve
        self.assertFalse(reject("R0", {}, damage=1))
        for point in (None, (0, 1), (float("nan"), 0, 0), (50, 0, 0)):
            self.assertFalse(reject("R0", dict(self.record, startPos=point), damage=1))
        self.assertEqual(self.host.actors["B0"].shield, 25)

    def test_invalid_damage_or_shooter_does_not_consume_bulletuid(self):
        route = self.router.resolve
        self.assertFalse(route(["R0"], self.record, damage=25))
        for bad_damage in (-5, 0, True, float("nan"), float("inf"), 10**400, "25"):
            self.assertFalse(route("R0", self.record, damage=bad_damage))
        self.assertEqual(self.host.actors["B0"].shield, 25)
        self.assertTrue(route("R0", self.record, damage=25))
        self.assertEqual(self.host.actors["B0"].shield, 0)
