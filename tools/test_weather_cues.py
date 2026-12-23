"""Synthetic checks. Run from the repository root with python -m unittest tools.test_weather_cues."""

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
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

    def test_duplicate_fields_are_invalid_in_either_order(self):
        for text in ('{"children": [], "children": []}',
                     '{"children": [{"disabled": true, "disabled": false}]}',
                     '{"children": [{"disabled": false, "disabled": true}]}',
                     '{"frames": [{"properties": {"enable": true, "enable": false}}]}'):
            stdout, stderr = io.StringIO(), io.StringIO()
            with self.subTest(text=text), patch.object(sys, "argv", ["weather_cues", "fixture.json"]):
                with patch("pathlib.Path.read_bytes", return_value=text.encode("utf-8")):
                    with redirect_stdout(stdout), redirect_stderr(stderr):
                        self.assertEqual(main(), 2)
            self.assertEqual(stdout.getvalue(), "")
            self.assertNotIn("fixture.json", stderr.getvalue())
            self.assertNotIn(text, stderr.getvalue())

    def test_non_json_constants_in_metadata_are_invalid(self):
        for value in ("NaN", "Infinity", "-Infinity"):
            text = '{"children": [], "metadata": ' + value + '}'
            with self.subTest(value=value), patch.object(sys, "argv", ["weather_cues", "input.json"]):
                with patch("pathlib.Path.read_bytes", return_value=text.encode()):
                    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                        self.assertEqual(main(), 2)

    def test_json_time_precision(self):
        sample = json.dumps(track(cue("first", True), cue("second", False)))
        for first, second, expected in (
            ("1.0", "1.0000000000000001", None),
            ("0", "1e-324", None),
            ("9007199254740992", "9007199254740993.0", ["observation", "change"]),
            ("0.1", "1e-1", ["conflict"]),
            ("0.1", "0.11", ["observation", "change"]),
        ):
            text = sample.replace('"first"', first).replace('"second"', second)
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(first=first, second=second):
                with patch.object(sys, "argv", ["weather_cues", "fixture.json"]), \
                        patch("pathlib.Path.read_bytes", return_value=text.encode()), \
                        redirect_stdout(out), redirect_stderr(err):
                    status = main()
                if expected is None:
                    self.assertEqual(status, 2)
                    self.assertEqual(out.getvalue(), "")
                    self.assertNotIn("fixture.json", err.getvalue())
                else:
                    self.assertEqual(status, 0)
                    rows = json.loads(out.getvalue())["cues"]
                    self.assertEqual([r["kind"] for r in rows], expected)
                    if first == "9007199254740992":
                        self.assertEqual(rows[-1]["time"], 9007199254740993)

    def test_argument_errors_do_not_reveal_user_input(self):
        for args in (["split", "private-part.json"], ["--private-option"], []):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(args=args), patch.object(sys, "argv", ["weather_cues", *args]):
                with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as ex:
                    main()
                self.assertEqual(ex.exception.code, 2)
                self.assertNotIn("private", out.getvalue() + err.getvalue())
                self.assertIn("--help", err.getvalue())

    def test_negative_zero_and_direct_boundaries(self):
        first = summarize(track(cue(-0.0, True), cue(0, False)))["cues"]
        second = summarize(track(cue(0, False), cue(-0.0, True)))["cues"]
        self.assertEqual(first, second)
        self.assertEqual(first[0]["time"], 0)
        self.assertIs(type(first[0]["time"]), int)
        self.assertEqual(first[0]["kind"], "conflict")
        for bad in (1 << 1024, -(1 << 1024), float("inf"), float("-inf"),
                    Decimal("sNaN"), Decimal("1e309"), Decimal("-1e-324"),
                    Decimal("9007199254740991.5")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                summarize(track(cue(bad, True)))
        exact = summarize(track(cue(Decimal("-9007199254740993.0"), True),
                                cue(Decimal("4503599627370495.5"), False),
                                cue(Decimal("5e-324"), True)))["cues"]
        self.assertEqual([c["time"] for c in exact],
                         [-9007199254740993, 5e-324, 4503599627370495.5])
        self.assertIs(type(exact[0]["time"]), int)


if __name__ == "__main__":
    unittest.main()
