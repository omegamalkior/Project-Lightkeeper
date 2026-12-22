"""Run with Python 3.14, -I and -B. No network or client required."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena import Arena
from offline_arena import OfflineSeat


def fixture(**changes):
    rules = dict(size=6, target=100, duration=600, delay=2, points=1)
    return Arena(**(rules | changes))


class HostTest(unittest.TestCase):
    def test_party_capacity(self):
        m = fixture()
        self.assertFalse(m.join("A", "A"))
        self.assertFalse(m.join(*"ABCDEFG"))
        self.assertTrue(m.join(*"ABC"))
        self.assertTrue(m.join(*"DEFGHI"))
        self.assertFalse(m.join(*"JKLM"))
        self.assertFalse(m.start())
        self.assertTrue(m.join(*"JKL"))
        self.assertEqual({m.players[p].team for p in "ABCJKL"}, {"Red"})
        self.assertFalse(m.join("extra"))
        self.assertTrue(m.start())
        self.assertFalse(m.leave("A"))
        self.assertFalse(m.credit("friendly", "A", "B"))
        self.assertFalse(m.credit("unknown", "A", "X"))

    def started(self):
        m = fixture(size=1)
        self.assertTrue(m.join("A") and m.join("B") and m.start())
        return m

    def test_return_and_duplicate(self):
        m = self.started()
        self.assertTrue(m.credit("1", "A", "B"))
        m.advance(1)
        self.assertFalse(m.credit("2", "A", "B"))
        self.assertFalse(m.credit("3", "B", "A"))
        m.advance(2)
        self.assertFalse(m.credit("1", "A", "B"))
        self.assertTrue(m.credit("3", "B", "A"))
        with self.assertRaises(ValueError):
            m.advance(1)
        m.advance(601)
        self.assertEqual(m.phase, "tie_unresolved")
        self.assertIsNone(m.winner)
        self.assertEqual(m.players["A"].returns, 1)

    def test_deadline_and_clean_restart(self):
        m = self.started()
        m.advance(598)
        self.assertTrue(m.credit("1", "B", "A"))
        m.advance(600)
        self.assertEqual((m.winner, m.reason), ("Blue", "timeout"))
        self.assertEqual(m.players["A"].returns, 0)
        self.assertFalse(m.credit("2", "B", "A"))
        self.assertTrue(m.leave("B"))
        self.assertFalse(m.leave("B"))
        self.assertTrue(m.leave("A"))
        self.assertEqual(m.phase, "closed")
        self.assertFalse(m.players)
        self.assertEqual(self.started().score, {"Red": 0, "Blue": 0})


@unittest.skipIf(sys.version_info < (3, 14), "gate requires Python 3.14 compression")
class DispatchTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"DRGATE_DB": str(Path(temp) / "unused.json")}))

    def request(self, seat, verb, name=None):
        return seat.request(verb, participant=name)

    def test_full_match(self):
        m = fixture()
        seats = [OfflineSeat(m, side + str(i))
                 for i in range(6) for side in ("Red", "Blue")]
        self.assertIsNone(self.request(seats[0], "Join", "Blue0"))
        for seat in seats:
            self.assertEqual(self.request(seat, "Join")["team"], seat.name[:-1])
            self.assertIsNone(self.request(seat, "Join"))
        self.assertTrue(m.start())
        self.assertIsNone(self.request(seats[0], "Credit"))
        self.assertEqual(m.score, {"Red": 0, "Blue": 0})
        for i in range(199):
            self.assertTrue(m.advance(1 + 3*i))
            a, b = ("Red", "Blue") if i % 2 == 0 else ("Blue", "Red")
            self.assertTrue(m.credit(str(i), a + str(i//2 % 6), b + str((i//2 + 2) % 6)))
            if i == 0:
                view = self.request(seats[5], "Read")
                self.assertEqual(view["players"]["Blue2"]["ready_at"], 3)
                m.advance(3)
                self.assertEqual(self.request(seats[5], "Read")["players"]["Blue2"]["returns"], 1)
            if i == 197:
                self.assertEqual(m.score, {"Red": 99, "Blue": 99})
        final = self.request(seats[0], "Read")
        self.assertEqual(final["score"], {"Red": 100, "Blue": 99})
        self.assertEqual((final["winner"], final["reason"]), ("Red", "target"))
        self.assertEqual(sum(p["returns"] for p in final["players"].values()), 198)
        self.assertFalse(m.advance(600))
        self.assertFalse(m.credit("late", "Blue0", "Red0"))
        for seat in seats:
            self.assertEqual(self.request(seat, "Read"), final)
            self.assertEqual(self.request(seat, "Leave"), {"left": True})
            self.assertIsNone(self.request(seat, "Read"))
        self.assertEqual(m.phase, "closed")


if __name__ == "__main__":
    unittest.main()
