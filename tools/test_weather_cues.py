"""Synthetic checks. Run from the repository root with python -m unittest tools.test_weather_cues."""

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from tools.weather_cues import main, summarize


def cue(at, state, target="example-A"):
    return {"time": at, "properties": {"volumeID": target, "enable": state}}


def track(*frames):
    return {"properties": {"_metacls": "TVolumeControl"}, "frames": list(frames)}


class VolumeCueTests(unittest.TestCase):
    def test_repeat_is_not_a_transition(self):
        result = summarize(track(cue(5, True), cue(0, True)))
        self.assertEqual([c["kind"] for c in result["cues"]], ["observation", "repeat"])
        self.assertNotIn("example-A", json.dumps(result))

    def test_target_is_scoped_across_tracks(self):
        root = {"children": [track(cue(7, False)), track(cue(0, True), cue(3, False, "B"))]}
        result = summarize(root)
        self.assertEqual(result["targets"], 2)
        self.assertEqual([c["kind"] for c in result["cues"]],
                         ["observation", "change", "observation"])

    def test_duplicate_and_conflicting_frames(self):
        frames = track(cue(0, True), cue(0, True), cue(1, True), cue(1, False), cue(2, False))
        rows = summarize(frames)["cues"]
        self.assertEqual([c["kind"] for c in rows], ["observation", "conflict", "observation"])
        self.assertEqual(rows[0]["count"], 2)
        self.assertIsNone(rows[1]["enable"])

    def test_disabled_parent_and_unrelated_track(self):
        child = track(cue(0, True))
        result = summarize({"children": [{"properties": {"disabled": True}, "children": [child]},
                                        {"frames": [cue(0, True)]}]})
        self.assertEqual(result["disabled_tracks"], 1)
        self.assertEqual(result["cues"], [])

    def test_invalid_frames(self):
        for frame in (cue(1, "false"), cue(0, None), cue(True, True), cue(float("nan"), True),
                      cue(1, False, "  "), {}):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                summarize(track(frame))

    def test_disabled_frame_is_not_a_reset(self):
        ignored = dict(cue(2, False), disabled=True)
        result = summarize(track(cue(1, True), ignored, cue(3, True)))
        self.assertEqual(result["disabled_frames"], 1)
        self.assertEqual(result["cues"][-1]["kind"], "repeat")

    def test_unsupported_input_vs_no_tracks(self):
        with self.assertRaises(ValueError):
            summarize({"other": []})
        self.assertEqual(summarize({"children": []})["targets"], 0)

    def test_nested_disabled_frame_does_not_change_state(self):
        middle = cue(2, False)
        middle["properties"]["disabled"] = True
        report = summarize(track(cue(1, True), middle, cue(3, True)))
        self.assertEqual(report["disabled_frames"], 1)
        self.assertEqual([r["kind"] for r in report["cues"]], ["observation", "repeat"])

    def test_flat_parent_disables_child(self):
        result = summarize({"disabled": True, "children": [track(cue(1, True))]})
        self.assertEqual(result["disabled_tracks"], 1)
        self.assertEqual(result["cues"], [])

    def test_conflicting_or_invalid_flags(self):
        for value in (False, 1, None, "true"):
            frame = dict(cue(1, True), disabled=True)
            frame["properties"]["disabled"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                summarize(track(frame))

    def test_malformed_lists_even_on_unrelated_tracks(self):
        for value in (None, True, {}, ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                summarize({"frames": value})

    def test_conflict_stays_unknown_across_later_duplicates(self):
        frames = [cue(1, False), cue(1, False), cue(1, True)] + [cue(1, False)] * 50
        result = summarize(track(*frames, cue(2, True)))
        self.assertEqual(result["cues"][0]["count"], 53)
        self.assertEqual(result["cues"][0]["kind"], "conflict")
        self.assertEqual(result["cues"][1]["kind"], "observation")

    def test_argument_errors_do_not_reveal_user_input(self):
        for args in (["split", "private-part.json"], ["--private-option"], []):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(args=args), patch.object(sys, "argv", ["weather_cues", *args]):
                with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as ex:
                    main()
                self.assertEqual(ex.exception.code, 2)
                self.assertNotIn("private", out.getvalue() + err.getvalue())
                self.assertIn("--help", err.getvalue())


if __name__ == "__main__":
    unittest.main()
