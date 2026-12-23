"""Synthetic transition evidence. No server, profile, network or game files."""
from itertools import product
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.transition_check import TransitionCheck


CHANGE = "SetSpaceChangeFinished"
DONE = "Space.OnTeleportDone"


class TransitionTests(unittest.TestCase):
    def setUp(self):
        self.actor = object()

    def confirm(self, check, handle, number):
        self.assertFalse(check.line(CHANGE, attempt=handle, space=number))
        return check.line(DONE, attempt=handle, space=number)

    def test_event_only_mode_requires_a_boolean(self):
        for flag in ("false", "0", 1, 0, None, []):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                TransitionCheck([11], event_only=flag)

    def test_missing_position_cannot_reuse_a_previous_confirmation(self):
        for destination in (11, 22):
            with self.subTest(destination=destination):
                check = TransitionCheck([11, destination], event_only=True)
                start = [1, 2, 3]
                first = check.entry(self.actor, 11, True, position=start)
                start[0] = 90
                self.assertTrue(self.confirm(check, first, 11))
                self.assertIsNone(check.entry(self.actor, destination, True))
                self.assertFalse(self.confirm(check, first, destination))
                self.assertEqual(check.confirmed, (11, (1, 2, 3)))
                self.assertEqual(check.index, 1)
                self.assertFalse(check.finished)
                retry = check.entry(self.actor, destination, True, position=[4, 5, 6])
                self.assertTrue(self.confirm(check, retry, destination))
                self.assertEqual(check.confirmed, (destination, (4, 5, 6)))

    def test_rejection_revokes_queued_follow_up(self):
        for destination in (11, 22):
            with self.subTest(destination=destination):
                check = TransitionCheck([11, destination], event_only=True)
                first = check.entry(self.actor, 11, True)
                self.assertTrue(self.confirm(check, first, 11))
                self.assertFalse(check.cancel(first))
                check.entry(self.actor, destination, False)
                self.assertIsNone(check.take_next(first))
                self.assertIsNone(check.take_next(first))

    def test_event_only_callback_is_single_use(self):
        check = TransitionCheck([11, 22], event_only=True)
        first = check.entry(self.actor, 11, True)
        self.assertTrue(self.confirm(check, first, 11))
        check.entry(object(), 22, False)
        self.assertEqual(check.take_next(first), 22)
        self.assertIsNone(check.take_next(first))
        self.assertIsNone(check.confirmed)

    def test_optional_tags_still_have_to_match(self):
        check = TransitionCheck([11, 22], event_only=True)
        first = check.entry(self.actor, 11, True)
        check.line(CHANGE, attempt=object())
        check.line(CHANGE, space=22)
        self.assertFalse(check.line(DONE))
        self.assertTrue(check.cancel(first))
        retry = check.entry(self.actor, 11, True)
        check.line(CHANGE)
        self.assertFalse(check.line(DONE, attempt=retry, space=11))
        self.assertTrue(self.confirm(check, retry, 11))
        self.assertIsNone(check.take_next(retry))

    def test_unexpected_valid_entry_ends_observation_without_success(self):
        check = TransitionCheck([11, 22])
        first = check.entry(self.actor, 11, True, position=[1, 2, 3])
        self.assertTrue(self.confirm(check, first, 11))
        self.assertIsNone(check.entry(self.actor, 33, True, position=[4, 5, 6]))
        self.assertTrue(check.finished)
        self.assertLess(check.index, len(check.steps))
        self.assertEqual(check.confirmed, (11, (1, 2, 3)))

    def test_missing_participant_cannot_bind_the_first_step(self):
        check = TransitionCheck([11, 22])
        self.assertIsNone(check.entry(None, 11, True, position=[1, 2, 3]))
        self.assertEqual(check.index, 0)
        valid = check.entry(self.actor, 11, True, position=[1, 2, 3])
        self.assertTrue(self.confirm(check, valid, 11))
        self.assertIsNone(check.entry(object(), 22, True, position=[4, 5, 6]))

    def test_malformed_input_cannot_cancel_an_active_attempt(self):
        check = TransitionCheck([11])
        attempt = check.entry(self.actor, 11, True, position=[1, 2, 3])
        for number in (11.0, 0, -1, 1 << 31):
            with self.subTest(number=number):
                self.assertIsNone(check.entry(self.actor, number, True, position=[1, 2, 3]))
                self.assertTrue(check.waiting)
        self.assertIsNone(check.entry(self.actor, 11, "false"))
        self.assertTrue(self.confirm(check, attempt, 11))

    def test_failed_return_cannot_replace_saved_points(self):
        check = TransitionCheck([11, 22, 11])
        saved = {}
        for number, position in [(11, [1, 2, 3]), (22, [4, 5, 6])]:
            handle = check.entry(self.actor, number, True, position=position)
            self.assertTrue(self.confirm(check, handle, number))
            saved[number] = check.confirmed[1]
            self.assertIsNone(check.take_next(handle))
        failed = check.entry(self.actor, 11, True, position=[7, 8, 9])
        check.line(CHANGE, attempt=failed, space=11)
        self.assertTrue(check.cancel(failed))
        retry = check.entry(self.actor, 11, True, position=[10, 11, 12])
        self.assertFalse(check.cancel(failed))
        self.assertFalse(self.confirm(check, failed, 11))
        self.assertFalse(check.line(DONE, attempt=retry, space=11))
        self.assertEqual(check.confirmed, (22, saved[22]))
        self.assertTrue(self.confirm(check, retry, 11))
        self.assertEqual(check.confirmed, (11, (10, 11, 12)))

    def test_primary_completion_only(self):
        check = TransitionCheck([11])
        handle = check.entry(self.actor, 11, True, position=[1, 2, 3])
        check.line(CHANGE, attempt=handle, space=11)
        for event in ("Space.OnTeleportDoneSec", "ignoring Space.OnTeleportDone", None):
            self.assertFalse(check.line(event, attempt=handle, space=11))
        self.assertFalse(check.line(DONE, attempt=handle, space=11.0))
        self.assertFalse(check.line(DONE, space=11))
        self.assertFalse(check.line(DONE, attempt=handle))
        self.assertTrue(check.line(DONE, attempt=handle, space=11))
        self.assertFalse(check.line(DONE, attempt=handle, space=11))

    def test_invalid_inputs_cannot_open_an_attempt(self):
        for destination, accepted, point in [
                (11.0, True, [1, 2, 3]), (11, "false", [1, 2, 3]), (11, True, None),
                (11, True, [1, 2]), (11, True, [True, 2, 3]), (11, True, [1, 2, 1e39]),
                (11, True, [1, float("inf"), 3]), (11, True, [1, float("nan"), 3])]:
            with self.subTest(point=point, destination=destination, status=accepted):
                check = TransitionCheck([11])
                self.assertIsNone(check.entry(self.actor, destination, accepted, position=point))
                self.assertFalse(check.waiting)
                self.assertIsNone(check.confirmed)

    def test_five_event_sequences(self):
        # Only an ordered pair before cancellation can confirm a position.
        for events in product("CDXWS", repeat=5):
            check = TransitionCheck([11])
            ticket = check.entry(self.actor, 11, True, position=[1, 2, 3])
            accepted = 0
            for event in events:
                if event == "X":
                    check.cancel(ticket)
                else:
                    handle = object() if event == "S" else ticket
                    target = 22 if event == "W" else 11
                    name = CHANGE if event in "CS" else DONE
                    accepted += check.line(name, attempt=handle, space=target)
            prefix = "".join(events).partition("X")[0]
            expected = int("D" in prefix.partition("C")[2])
            self.assertEqual((accepted, check.index), (expected, expected), events)
            self.assertEqual(check.confirmed, (11, (1, 2, 3)) if expected else None, events)


if __name__ == "__main__":
    unittest.main()
