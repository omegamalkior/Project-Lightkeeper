"""Exercise the offline host with a test actor or the fork's patrol Actor."""

from dataclasses import dataclass
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena import Arena
from arena_combat import CombatBridge
from offline_arena import OfflineSeat


@dataclass
class Dummy:
    hp: float = 10
    shield: float = 0

    def hurt(self, amount):
        self.hp = max(0, self.hp - amount)


class DamageTests(unittest.TestCase):
    def setUp(self):
        self.m = Arena(size=1, target=2, duration=12, delay=2, points=1)
        self.assertTrue(self.m.join("A") and self.m.join("B") and self.m.start())
        self.host = CombatBridge(self.m, {"A": Dummy(), "B": Dummy()})

    def test_validated_once(self):
        h = self.host
        for value in [True, -1, 0, float("inf"), float("nan"), "1", 10**400]:
            self.assertFalse(h.hit("x", "A", "B", value))
        self.assertFalse(h.hit("x", "A", "A", 3))
        self.assertFalse(h.hit("x", "?", "A", 3))
        self.assertTrue(h.hit("x", "A", "B", 3))
        self.assertFalse(h.hit("x", "A", "B", 3))
        self.assertEqual(h.actors["B"].hp, 7)
        self.assertEqual(self.m.score["Red"], 0)
        self.assertTrue(h.hit("y", "A", "B", 7))
        self.assertFalse(h.hit("z", "B", "A", 1))
        h.advance(2)
        self.assertFalse(h.hit("y", "A", "B", 7))
        self.assertEqual(h.actors["B"].hp, 10)
        h.advance(12)
        self.assertEqual(h.result()["winner"], "Red")
        self.assertFalse(h.hit("late", "B", "A", 20))

    def test_deadline_and_snapshot(self):
        h = self.host
        self.assertIsNone(h.result())
        h.advance(10)
        self.assertTrue(h.hit("a", "B", "A", 20))
        h.advance(12)
        self.assertEqual(h.actors["A"].hp, 0)
        self.assertEqual(h.result()["players"]["A"]["returns"], 0)
        h.result()["score"]["Red"] = 1000
        self.assertEqual(h.result()["score"]["Red"], 0)

    def test_tie_and_roster(self):
        a = Dummy()
        with self.assertRaises(ValueError):
            CombatBridge(self.m, {"A": a, "B": a})
        self.host.advance(12)
        self.assertEqual(self.host.result()["phase"], "tie_unresolved")
        self.assertIsNone(self.host.result()["winner"])


def full_match(actor_factory):
    """Return each seat's independently decoded scoreboard and the closed host."""
    m = Arena(size=6, target=100, duration=600, delay=2, points=1)
    seats = [OfflineSeat(m, side + str(i)) for i in range(6) for side in ("Red", "Blue")]
    if not all(s.request("Join") for s in seats) or not m.start():
        raise AssertionError("admission failed")
    h = CombatBridge(m, {s.name: actor_factory() for s in seats})
    for s in seats:
        s.bind_combat(h)
        if s.request("Results") is not None:
            raise AssertionError("early result")
    for i in range(199):
        h.advance(1 + i * 3)
        a, b = ("Red", "Blue") if i % 2 == 0 else ("Blue", "Red")
        src, dst = a + str(i//2 % 6), b + str((i//2 + 2) % 6)
        actor = h.actors[dst]
        before = m.score.copy()
        hp, shield = actor.hp, actor.shield
        if shield and (not h.hit(f"s{i}", src, dst, shield) or actor.hp != hp or actor.shield):
            raise AssertionError("shield mismatch")
        if m.score != before or not h.hit(f"d{i}", src, dst, hp):
            raise AssertionError("damage mismatch")
    views = [s.request("Results") for s in seats]
    for s in seats:
        if not s.request("Leave") or s.request("Results") is not None:
            raise AssertionError("exit failed")
    return views, h


@unittest.skipIf(sys.version_info < (3, 14), "dispatcher requires Python 3.14")
class ScoreboardTests(unittest.TestCase):
    def test_all_seats(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"DRGATE_DB": str(Path(temp) / "unused.json")}):
                views, h = full_match(Dummy)
        self.assertEqual(views, [h.result()] * 12)
        self.assertEqual(h.match.phase, "closed")
        self.assertEqual(h.result()["score"], {"Red": 100, "Blue": 99})
        self.assertEqual(sum(p["returns"] for p in h.result()["players"].values()), 198)


if __name__ == "__main__":
    unittest.main()
