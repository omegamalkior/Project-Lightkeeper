"""Boundaries between the offline arena and the synthetic result checker."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", sys.path.copy()):
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root / "server"), str(root / "server/tests")]
    sys.path.append(str(root / "tools"))  # Keep the standard library's dis module first.
    from arena import Arena
    from arena_combat import CombatBridge
    from check_team_results import sample, verify
    from test_arena_combat import Dummy


class ResultChecks(unittest.TestCase):
    def test_equal_score_timeout_recount(self):
        events, _ = sample()
        m = Arena(size=6, target=100, duration=4, delay=2, points=1)
        for party in events[:2]:
            self.assertTrue(m.join(*party["players"]))
        self.assertTrue(m.start() and m.advance(1))
        self.assertTrue(m.credit("d", "Red0", "Blue0"))
        self.assertTrue(m.advance(3) and m.credit("equal", "Blue0", "Red0"))
        self.assertTrue(m.advance(4))
        final = m.result()
        self.assertEqual(final["phase"], "tie_unresolved")
        self.assertIsNone(final["winner"])
        self.assertEqual(final["players"]["Red0"]["returns"], 0)
        events.insert(5, dict(event="defeat", time=3, id="equal", attacker="Blue0",
                              victim="Red0", score={"Red": 1, "Blue": 1}))
        saved = deepcopy((events, final))
        for _ in range(2):
            self.assertEqual(verify(events, final), {"Red": 1, "Blue": 1})
        self.assertEqual((events, final), saved)
        with self.assertRaises(ValueError):
            verify(events, dict(final, winner="Red"))
        events[6]["reason"] = "target"
        with self.assertRaises(ValueError):
            verify(events, dict(final, reason="target"))

    def test_finish_reason_and_event_identity(self):
        events, final = sample()
        events[5]["reason"] = "unknown"
        with self.subTest(reason="unknown"), self.assertRaises(ValueError):
            verify(events, dict(final, reason="unknown"))
        # A goal reached by the first defeat finishes before the scheduled return.
        del events[4]
        events[4].update(reason="target", time=1)
        final.update(reason="target", time=1)
        final["players"]["Blue0"]["returns"] = 0
        self.assertEqual(verify(events, final), {"Red": 1, "Blue": 0})
        events[3]["id"] = ""
        with self.subTest(replay="empty"), self.assertRaises(ValueError):
            verify(events, final)

    def test_final_state_cannot_still_be_active_or_pending_return(self):
        events, final = sample()
        with self.subTest(state="active"), self.assertRaises(ValueError):
            verify(events, dict(final, phase="active"))
        final["players"]["Blue0"]["ready_at"] = 5
        with self.subTest(state="pending"), self.assertRaises(ValueError):
            verify(events, final)

    def test_reject_noninteger_counts(self):
        # Python considers True == 1 and 0.0 == 0 even after a codec round trip.
        for field, value in [("score", True), ("kills", 1.0), ("deaths", False),
                             ("returns", 0.0), ("time", 4.0), ("event_score", True),
                             ("event_time", True)]:
            with self.subTest(field=field):
                events, final = sample()
                if field == "score":
                    final["score"]["Red"] = value
                elif field == "time":
                    final["time"] = value
                elif field == "event_score":
                    events[3]["score"]["Red"] = value
                elif field == "event_time":
                    events[3]["time"] = value
                else:
                    final["players"]["Red0"][field] = value
                with self.assertRaises(ValueError):
                    verify(events, final)

    def test_incomplete_result_rejected_then_clean_replay(self):
        events, final = sample()
        for key in ("winner", "score", "players", "time", "reason"):
            with self.subTest(missing=key):
                broken = final.copy()
                del broken[key]
                with self.assertRaises(ValueError):
                    verify(events, broken)
        broken = deepcopy(final)
        broken["players"]["Blue0"] = None
        with self.assertRaises(ValueError):
            verify(events, broken)
        self.assertEqual(verify(events, final), {"Red": 1, "Blue": 0})

    def test_replayed_stop_and_exit(self):
        events, final = sample()
        for index in (5, 6):
            with self.subTest(index=index), self.assertRaises(ValueError):
                verify(events[:index] + [events[index]] + events[index:], final)
        self.assertEqual(verify(events, final), {"Red": 1, "Blue": 0})

    def test_malformed_events_raise_value_error(self):
        events, final = sample()
        bad_batches = [
            ("string_events", "not-a-list"),
            ("non_dict_event", [None]),
            ("missing_event_key", [dict(time=0)]),
            ("str_players_split", [
                dict(event="joined", time=0, team="Red", players="ABCDEF"),
                dict(event="joined", time=0, team="Blue", players="GHIJKL"),
                dict(event="start", time=0),
                dict(event="stop", time=1, reason="timeout"),
            ]),
            ("unknown_attacker", [
                events[0], events[1], events[2],
                dict(event="defeat", time=1, id="x", attacker="Ghost", victim="Blue0",
                     score={"Red": 1, "Blue": 0}),
            ]),
            ("bool_event_id", [
                events[0], events[1], events[2],
                dict(events[3], id=True),
            ]),
            ("unhashable_id", [
                events[0], events[1], events[2],
                dict(events[3], id=["d"]),
            ]),
            ("unhashable_return_player", [
                events[0], events[1], events[2], events[3],
                dict(event="return", time=3, player=["Blue0"]),
            ]),
            ("unhashable_exit_player", events[:6] + [dict(event="exit", time=4, player=["Red0"])]),
        ]
        for label, batch in bad_batches:
            with self.subTest(case=label), self.assertRaises(ValueError):
                verify(batch, final)


class CreditChecks(unittest.TestCase):
    def setUp(self):
        self.m = Arena(size=1, target=2, duration=10, delay=2, points=1)
        self.assertTrue(self.m.join("A") and self.m.join("B") and self.m.start())
        self.h = CombatBridge(self.m, {"A": Dummy(), "B": Dummy()})

    def test_host_credit_cannot_reappear_as_partial_damage(self):
        actor = self.h.actors["B"]
        actor.hurt(10)
        self.assertTrue(self.m.credit("first", "A", "B"))
        self.assertTrue(self.h.advance(2))
        before = self.m.snapshot()
        self.assertFalse(self.h.hit("first", "A", "B", 1))
        self.assertEqual(actor.hp, 10)
        self.assertEqual(self.m.snapshot(), before)
        self.assertTrue(self.h.hit("second", "A", "B", 10))
        self.assertEqual(self.h.result()["score"], {"Red": 2, "Blue": 0})

    def test_partial_damage_cannot_be_recredited_as_defeat(self):
        self.assertTrue(self.h.hit("partial", "A", "B", 1))
        before = self.m.snapshot()
        self.assertFalse(self.m.credit("partial", "A", "B"))
        self.assertEqual(self.m.snapshot(), before)
        self.assertTrue(self.h.hit("final", "A", "B", 9))
        self.assertEqual(self.m.score["Red"], 1)

    def test_rejection_does_not_consume_id_and_restart_is_clean(self):
        for m in (self.m, Arena(size=1, target=2, duration=10, delay=2, points=1)):
            if m is not self.m:
                self.assertTrue(m.join("A") and m.join("B") and m.start())
                self.assertIsNone(m.result())
                self.assertEqual(m.score, {"Red": 0, "Blue": 0})
            self.assertFalse(m.credit("same", "A", "A"))
            self.assertTrue(m.credit("same", "A", "B"))
            self.assertTrue(m.advance(10))
            self.assertFalse(m.credit("same", "A", "B"))
            self.assertEqual(m.result()["score"], {"Red": 1, "Blue": 0})
            self.assertTrue(m.leave("A") and m.leave("B"))

    def test_arena_and_bridge_reject_nonstring_bool_overflow_and_sync_external_return(self):
        for bad_id in (True, 1, 1.0, ["x"], {"k": 1}, ""):
            self.assertFalse(self.m.accepts_event(bad_id))
            self.assertFalse(self.m.record_damage(bad_id))
            self.assertFalse(self.m.credit(bad_id, "A", "B"))
            self.assertFalse(self.h.hit(bad_id, "A", "B", 1))
        self.assertFalse(self.m.credit("ok", ["A"], "B"))
        self.assertFalse(self.m.leave(["A"]))
        self.assertFalse(self.h.hit("ok", ["A"], "B", 1))
        # CombatBridge rejects bool, huge-int overflow, and non-numeric initial health.
        for bad_actor in (Dummy(hp=True, shield=0), Dummy(hp=10, shield=False),
                          Dummy(hp=10**400, shield=0), Dummy(hp="10", shield=0)):
            with self.assertRaises(ValueError):
                CombatBridge(self.m, {"A": bad_actor, "B": Dummy()})
        # External match.advance crossing a return tick still restores actor HP on next bridge tick.
        self.assertTrue(self.h.hit("k1", "A", "B", 10))
        self.assertEqual(self.h.actors["B"].hp, 0)
        self.assertTrue(self.m.advance(2))
        self.assertEqual(self.m.players["B"].returns, 1)
        self.assertTrue(self.h.advance(3))
        self.assertEqual(self.h.actors["B"].hp, 10)
        self.assertTrue(self.h.advance(10))
        self.assertIsNone(self.m.standing(["A"]))
