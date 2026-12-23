"""Only invented, in-memory evidence. No client, runtime files or network. -A"""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.append(str(Path(__file__).resolve().parents[2] / "tools"))
try:
    from verify_picker_evidence import ExpectedIndex, IndexRead, review
finally:
    sys.path.pop()


class PickerEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.expected = {"first": ExpectedIndex("red", 30, 3),
                         "second": ExpectedIndex("blue", 20, 2)}
        self.reads = {key: IndexRead("A", True, True, spec.generation, spec.size, spec.size,
                                     spec.records, spec.records, 0)
                      for key, spec in self.expected.items()}

    def audit(self, *events):
        rows = [("A", e) if isinstance(e, str) else e for e in events]
        return review(self.expected, self.reads, "A", rows)

    def retained(self):
        return self.audit("begin", "updated", "retained", "end")

    def test_matching_inputs(self):
        r = self.retained()
        self.assertEqual(r.issues, {})
        self.assertTrue(r.complete)
        self.assertEqual(r.picker, "retained")
        self.assertEqual(r.codes, ())

    def test_present_does_not_imply_readable_or_consistent(self):
        good = self.reads["first"]
        for reason, change in (
            ("unreadable", dict(bytes_read=None)),
            ("short read", dict(bytes_read=29)),
            ("invalid read length", dict(bytes_read=31)),
            ("different attempt", dict(attempt="B")),
            ("size mismatch", dict(size=29, bytes_read=29)),
            ("generation mismatch", dict(generation="other")),
            ("invalid records", dict(invalid_records=1)),
            ("invalid records", dict(invalid_records=None)),
            ("invalid records", dict(invalid_records=False)),
            ("record mismatch", dict(declared=2)),
            ("record mismatch", dict(decoded=2)),
            ("record mismatch", dict(declared=2, decoded=2)),
        ):
            with self.subTest(reason=reason, change=change):
                self.reads["first"] = replace(good, **change)
                r = self.retained()
                self.assertIn(reason, r.issues["first"])
                self.assertEqual(r.picker, "unverified")

    def test_archive_and_index_are_independent(self):
        self.reads["first"] = replace(self.reads["first"], archive_present=False)
        self.reads["second"] = replace(self.reads["second"], index_present=False)
        self.assertEqual(self.retained().issues,
                         {"first": ("archive missing",), "second": ("index missing",)})

    def test_unknown_coverage(self):
        for expected in (None, {}, {"first": self.expected["first"]}):
            with self.subTest(expected=expected):
                self.assertEqual(review(expected, self.reads, "A", [
                    ("A", e) for e in ("begin", "updated", "retained", "end")
                ]).picker, "unverified")
        del self.reads["first"]
        self.assertIn("first", self.retained().issues)

    def test_malformed_inputs_are_not_a_pass(self):
        for expected, reads in (({"first": None}, self.reads), (self.expected, None),
                                (self.expected, {"first": {}, "second": self.reads["second"]})):
            with self.subTest(expected=expected, reads=reads):
                r = review(expected, reads, "A", [("A", e) for e in ("begin", "updated", "10050", "end")])
                self.assertTrue(r.issues)
                self.assertEqual(r.codes, (10050,))
                self.assertEqual(r.picker, "unverified")
        for attempt in ("", " unknown ", "unverified"):
            with self.assertRaises(ValueError):
                review(self.expected, self.reads, attempt, [])
        self.assertFalse(review(self.expected, self.reads, "A", None).complete)

    def test_incomplete_and_cross_attempt_tails(self):
        prefix = ("begin", "updated", "retained")
        for tail in ((), ("en",), (("B", "end"),), ("end", "end"),
                     ("end", "warning"), ("begin", "end"), (("B", "warning"), "end")):
            with self.subTest(tail=tail):
                result = self.audit(*prefix, *tail)
                self.assertFalse(result.complete)
                self.assertEqual(result.picker, "unverified")

    def test_no_success_from_a_clean_end_or_warning(self):
        for events in (("begin", "end"), ("begin", "retained", "end"),
                       ("begin", "updated", "end"), ("begin", "updated", "warning", "end")):
            with self.subTest(events=events):
                r = self.audit(*events)
                self.assertEqual(r.picker, "unverified")
                self.assertEqual(r.codes, ())

    def test_post_update_only(self):
        self.assertEqual(self.audit("begin", "updated", "empty", "end").picker, "empty")
        for timeline in (("empty", "updated"), ("10050", "updated"), ("updated", "updated", "empty"),
                         ("1028", "updated", "empty"), ("updated", "1028", "retained")):
            with self.subTest(timeline=timeline):
                self.assertEqual(self.audit("begin", *timeline, "end").picker, "unverified")

    def test_keep_direct_codes_without_inventing_a_result(self):
        for code in ("1028", "10050"):
            with self.subTest(code=code):
                r = self.audit("begin", code)
                self.assertEqual(r.codes, (int(code),))
                self.assertFalse(r.complete)
                self.assertEqual(r.picker, "unverified")
        self.assertEqual(self.audit("begin", "updated", "10050", "end").picker, "10050")
        self.assertEqual(self.audit("begin", "updated", "10050", "warning", "end").picker, "10050")
        self.assertEqual(self.audit("begin", "updated", ("B", "10050"), "end").codes, ())

    def test_conflicting_results_do_not_depend_on_order(self):
        for a, b in (("retained", "empty"), ("empty", "retained"),
                     ("retained", "10050"), ("10050", "retained")):
            with self.subTest(first=a, second=b):
                self.assertEqual(self.audit("begin", "updated", a, b, "end").picker, "unverified")
        self.assertEqual(self.audit("begin", "updated", "empty", "10050", "end").picker, "10050")

    def test_torn_last_record_does_not_erase_code(self):
        for tail in (("A",), None, b"A", ("A", "end", "other"), ("A", None)):
            with self.subTest(tail=tail):
                result = self.audit("begin", "updated", "10050", tail)
                self.assertEqual(result.codes, (10050,))
                self.assertFalse(result.complete)
                self.assertEqual(result.picker, "unverified")

    def test_container_cannot_supply_a_screen_or_code(self):
        ordered = [("A", e) for e in ("begin", "updated", "retained", "end")]
        for bad in (10050, False, "10050", dict.fromkeys(ordered, False), frozenset(ordered)):
            with self.subTest(container=type(bad).__name__):
                r = review(self.expected, self.reads, "A", bad)
                self.assertEqual((r.picker, r.complete, r.codes), ("unverified", False, ()))
        self.assertEqual(review(self.expected, self.reads, "A", iter(ordered)), self.retained())

    def test_restart_keeps_selection_and_errors_local_to_each_attempt(self):
        def sample(attempt, labels, reads):
            rows = None if labels is None else [(attempt, event) for event in labels]
            return review(self.expected, reads, attempt, rows)

        first = sample("A", ["begin", "updated", "10050", "end"], self.reads)
        self.assertEqual((first.picker, first.codes), ("10050", (10050,)))
        fresh = {k: replace(v, attempt="B") for k, v in self.reads.items()}
        # Reopening the diagnostic must not borrow a code or a choice from A.
        for labels, picker in (
            (None, "unverified"),
            ([], "unverified"),
            (["begin", "updated", "empty"], "unverified"),
            (["begin", "updated", "empty", "end"], "empty"),
            (["begin", "updated", None, "end"], "unverified"),
            (["begin", "updated", "warning", "end"], "unverified"),
        ):
            with self.subTest(labels=labels):
                r = sample("B", labels, fresh)
                self.assertEqual((r.picker, r.codes), (picker, ()))
        complete = ["begin", "updated", "retained", "end"]
        self.assertEqual(sample("B", complete, self.reads).picker, "unverified")
        recovered = sample("B", complete, fresh)
        self.assertEqual((recovered.picker, recovered.codes), ("retained", ()))
        restarted = {k: replace(v, attempt="C") for k, v in fresh.items()}
        self.assertEqual(sample("C", None, restarted).picker, "unverified")

    def test_mapping_views_and_byte_buffers_rejected(self):
        ordered = [("A", e) for e in ("begin", "updated", "retained", "end")]
        by_index = dict(enumerate(ordered))
        as_keys = dict.fromkeys(ordered, False)
        for bad in (as_keys.keys(), as_keys.items(), by_index.values(),
                    bytearray(b"10050"), memoryview(b"10050")):
            with self.subTest(container=type(bad).__name__):
                r = review(self.expected, self.reads, "A", bad)
                self.assertEqual((r.picker, r.complete, r.codes), ("unverified", False, ()))
        self.assertEqual(review(self.expected, self.reads, "A", tuple(ordered)), self.retained())


if __name__ == "__main__":
    unittest.main()
