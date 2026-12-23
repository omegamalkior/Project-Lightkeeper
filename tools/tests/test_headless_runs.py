"""Synthetic controls for the report checker. No client is started."""

import json
from pathlib import Path
import runpy
import unittest


checker = runpy.run_path(str(Path(__file__).resolve().parents[1] / "check_headless_runs.py"))
check = checker["check"]


def sample(name, start):
    return dict(
        source="local-client", build="sample", hidden=True, silent=True,
        offline=True, disposable=True, clean_exit=True,
        frame=start, updated=start + 1, selection=start + 2, haven=start + 3,
        movement=start + 6, mission=start + 10, closed=start + 11,
        profile="p" + name, overlay="o" + name, state="s" + name, log="l" + name,
        endpoint="e" + name, marker=name, observed=[name],
    )


class TestHeadlessReports(unittest.TestCase):
    def setUp(self):
        self.a, self.b = sample("a", 20), sample("b", 21)
        self.report = dict(baseline=sample("solo", 0), parallel=[self.a, self.b], headroom=True)

    def test_counts_exclude_the_completed_baseline(self):
        self.assertEqual(check({"baseline": self.report["baseline"]}, "sample"), 1)
        self.assertEqual(check(self.report, "sample"), 2)
        self.report["parallel"].append(sample("c", 22))
        self.assertEqual(check(self.report, "sample"), 3)

    def test_no_service(self):
        self.a["endpoint"] = self.b["endpoint"] = None
        self.assertEqual(check(self.report, "sample"), 2)

    def test_absent_or_false_evidence(self):
        for key, value in (
            ("build", "other"), ("source", "fixture"), ("source", "upstream"),
            ("hidden", 1), ("silent", False), ("disposable", False), ("offline", False),
            ("frame", True), ("updated", None), ("selection", 20), ("movement", None),
            ("mission", None), ("clean_exit", False), ("observed", []), ("observed", ["b", "a"]),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                check(dict(self.report, parallel=[self.a, {**self.b, key: value}]), "sample")

    def test_storage_and_endpoint_reuse(self):
        for key in ("profile", "overlay", "state", "log", "endpoint", "marker"):
            changed = {**self.b, key: self.a[key].upper()}
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "reused " + key):
                check(dict(self.report, parallel=[self.a, changed]), "sample")
        self.b["log"] = self.a["overlay"]
        with self.assertRaisesRegex(ValueError, "reused log"):
            check(self.report, "sample")

    def test_duplicate_evidence_never_overwrites_a_failure(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            json.loads('{"silent": false, "silent": true}', object_pairs_hook=checker["unique_fields"])

    def test_no_simultaneous_movement(self):
        for when in (10, 23, 31, 50):
            with self.subTest(when=when), self.assertRaises(ValueError):
                check(dict(self.report, parallel=[self.a, sample("b", when)]), "sample")

    def test_no_skipping_the_baseline_or_capacity_review(self):
        for change in (dict(baseline=None), dict(headroom=False), dict(parallel=[self.a])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check({**self.report, **change}, "sample")


if __name__ == "__main__":
    unittest.main()
