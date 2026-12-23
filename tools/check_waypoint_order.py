"""Offline ordering checks using the mission-list team's synthetic fixture. -AA

Supply a trusted checkout of review/mission-list. No game or network access.
The unguarded control feeds snapshots straight to the same peer resolver.
"""

import argparse
from copy import deepcopy
from itertools import permutations
from pathlib import Path
import sys
import unittest


class Guidance:
    """Test the caller boundary. Selection changes are separate from deliveries."""

    def __init__(self, flow, resolver, *, guarded=True):
        self.resolver = resolver
        self.guarded = guarded
        self.flow = flow
        self.clear()

    def clear(self):
        self.selection = None
        self.last_sequence = -1
        self.marker = None
        self.journal = None
        self.scene = None

    def select(self, journal, scene="market"):
        self.clear()
        # Bind each subscription to this objective AND scene visit. Capture this
        # handle at registration, never by looking it up when a callback arrives.
        self.selection = object()
        self.journal = deepcopy(journal)
        self.scene = scene
        return self.selection

    def receive(self, selection, sequence, positions):
        if self.selection is None:
            return
        if self.guarded:
            if selection is not self.selection:
                return
            if type(sequence) is not int or sequence <= self.last_sequence:
                return
            # A current snapshot without a target also supersedes older data.
            self.last_sequence = sequence
        try:
            target = self.resolver.arrival_target(self.journal, self.flow, positions)
        except self.resolver.Unresolved:
            self.marker = None
        else:
            self.marker = target if target.scene == self.scene else None


def sample(x):
    return {("market", "desk"): [x, 0, 0]}


class OrderingTests(unittest.TestCase):
    def setUp(self):
        case = fixture.FlowTests()
        case.setUp()
        case.arrival_data()
        # Give a different objective the same physical destination.
        second = case.nodes["join"]
        second["Type"] = "TaskTargetPos"
        second["Param"] = dict(case.nodes["talk"]["Param"], idx=7)
        self.view = Guidance(case.flow, fixture, guarded=not args.unguarded)
        self.first = self.view.select(fixture.book())

    def expect(self, node, x):
        marker = self.view.marker
        self.assertIsNotNone(marker)
        self.assertEqual((marker.step.node, marker.center), (node, (x, 0, 0)))

    def test_current_updates(self):
        self.view.receive(self.first, 0, sample(0))
        self.expect("talk", 0)
        self.view.receive(self.first, 2, sample(42))
        self.expect("talk", 42)

    def test_newer_then_delayed(self):
        self.view.receive(self.first, 2, sample(42))
        self.view.receive(self.first, 1, sample(0))
        self.expect("talk", 42)

    def test_changed_objective_same_placement(self):
        self.view.receive(self.first, 8, sample(0))
        second = self.view.select(fixture.book("join", done=(2,)))
        self.assertIsNone(self.view.marker)
        self.view.receive(second, 1, sample(42))
        self.expect("join", 42)
        self.view.receive(self.first, 0, sample(0))
        self.expect("join", 42)
        self.view.receive(self.first, 9, sample(0))
        self.expect("join", 42)
        self.view.receive(second, 2, sample(43))
        self.expect("join", 43)

    def test_reselect_same_objective_before_fresh_position(self):
        # Use explicit indices as supplied by the current journal on restoration.
        restored = fixture.book()
        restored[fixture.TASK]["nodeMap"]["talk"]["idx"] = 2
        restored[fixture.TASK]["currentNodeIdxs"] = [2]
        self.view.receive(self.first, 9, sample(10))
        self.expect("talk", 10)
        second = self.view.select(fixture.book("join", done=(2,)))
        self.view.receive(second, 1, sample(20))
        self.expect("join", 20)

        # Return to the same scene, objective and placement with a fresh subscription.
        current = self.view.select(restored)
        for stale in (self.first, second):
            self.view.receive(stale, 100, sample(11))
            self.assertIsNone(self.view.marker)
        self.view.receive(current, 0, sample(30))
        self.view.receive(self.first, 103, {})
        self.expect("talk", 30)
        self.view.receive(current, 1, {})
        self.view.receive(current, 1, sample(33))
        self.assertIsNone(self.view.marker)
        self.view.receive(current, 2, sample(35))
        self.expect("talk", 35)

    def test_equal_sequence(self):
        self.view.receive(self.first, 2, sample(42))
        self.view.receive(self.first, 2, sample(42))
        self.expect("talk", 42)
        self.view.receive(self.first, 2, sample(0))
        self.expect("talk", 42)
        self.view.receive(self.first, 2, {})
        self.expect("talk", 42)

    def test_missing_target(self):
        self.view.receive(self.first, 1, sample(0))
        self.view.receive(self.first, 3, {})
        self.assertIsNone(self.view.marker)
        self.view.receive(self.first, 2, sample(42))
        self.assertIsNone(self.view.marker)
        self.view.receive(self.first, 3, sample(43))
        self.assertIsNone(self.view.marker)
        self.view.receive(self.first, 4, sample(44))
        self.expect("talk", 44)

    def test_away_and_back(self):
        away = self.view.select(fixture.book(), "hall")
        self.view.receive(away, 1, sample(0))
        self.assertIsNone(self.view.marker)
        back = self.view.select(fixture.book())
        self.view.receive(back, 1, sample(42))
        self.view.receive(self.first, 8, sample(0))
        self.expect("talk", 42)

    def test_delayed_empty_snapshot(self):
        self.view.receive(self.first, 3, sample(42))
        self.view.receive(self.first, 2, {})
        self.expect("talk", 42)

    def test_invalid_sequence_cannot_block_valid_update(self):
        self.view.receive(self.first, 0, sample(42))
        for seq in (-1, True, 999.5, None):
            self.view.receive(self.first, seq, sample(0))
        self.expect("talk", 42)
        self.view.receive(self.first, 1, sample(43))
        self.expect("talk", 43)

    def test_completed_objective(self):
        self.view.receive(self.first, 1, sample(42))
        finished = fixture.book()
        finished[fixture.TASK]["nodeMap"]["talk"]["finished"] = True
        current = self.view.select(finished)
        self.view.receive(current, 0, sample(0))
        self.assertIsNone(self.view.marker)
        self.view.receive(self.first, 20, sample(43))
        self.assertIsNone(self.view.marker)

    def test_all_delivery_orders(self):
        # A retired subscription can have a higher counter than a new one.
        # Compare every prefix with an independent first-maximum calculation.
        for order in permutations(((1, 0), (2, 42), (3, None), (4, 43),
                                   (4, 44), (99, -1))):
            old = self.view.select(fixture.book())
            current = self.view.select(fixture.book("join", done=(2,)))
            candidates = []
            for seq, x in order:
                if seq != 99:
                    candidates.append((seq, x))
                self.view.receive(old if seq == 99 else current, seq,
                                  {} if x is None else sample(x))
                expected = max(candidates, key=lambda item: item[0], default=(0, None))[1]
                if expected is None:
                    self.assertIsNone(self.view.marker)
                else:
                    self.expect("join", expected)

    def test_clear_and_unavailable(self):
        self.view.receive(self.first, 1, sample(42))
        self.view.receive(self.first, 2, {("hall", "desk"): [4, 0, 0]})
        self.assertIsNone(self.view.marker)
        self.view.receive(self.first, 3, sample(43))
        self.expect("talk", 43)
        self.view.clear()
        self.view.receive(self.first, 4, sample(0))
        self.assertIsNone(self.view.marker)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--unguarded", action="store_true",
                        help="negative control, expected to fail ordering checks")
    args = parser.parse_args()
    server = args.checkout.resolve() / "server"
    if not (server / "tests/test_ikora_flow.py").is_file():
        parser.error("expected the mission-list checkout, including its synthetic tests")
    sys.path[:0] = [str(server / "tests"), str(server)]
    sys.dont_write_bytecode = True
    import test_ikora_flow as fixture

    unittest.main(argv=[sys.argv[0]], verbosity=2)
