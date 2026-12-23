"""Synthetic regression tests for tools/archive_metadata.py."""

import contextlib
import importlib.util
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


source = Path(__file__).resolve().parents[1] / "archive_metadata.py"
spec = importlib.util.spec_from_file_location("archive_metadata", source)
archive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)


def file_header(order="<", ns=False, limit=64, link=1):
    magic = 0xA1B23C4D if ns else 0xA1B2C3D4
    return struct.pack(order + "IHHIIII", magic, 2, 4, 0, 0, limit, link)


def record(fraction=0, body=b"x", order="<", length=None, original=None):
    n = len(body) if length is None else length
    actual = n if original is None else original
    return struct.pack(order + "4I", 1_700_000_000, fraction, n, actual) + body


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.left = Path(temp.name) / "unpublished-left"
        self.right = Path(temp.name) / "unpublished-right"

    def invoke(self, *files):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = archive.main([str(f) for f in files])
        for path in files:
            self.assertNotIn(str(path), out.getvalue() + err.getvalue())
            self.assertNotIn(path.name, out.getvalue() + err.getvalue())
        return status, out.getvalue(), err.getvalue()

    def test_precise_span_in_both_byte_orders(self):
        for order in ("<", ">"):
            for ns in (False, True):
                with self.subTest(order=order, ns=ns):
                    self.left.write_bytes(file_header(order, ns) +
                                          record(3, order=order) + record(4, order=order))
                    status, text, err = self.invoke(self.left)
                    self.assertEqual((status, err), (0, ""))
                    self.assertEqual(json.loads(text), {
                        "reference": {"records": 2, "bytes": 58, "clipped_records": 0,
                                      "span_ns": 1 if ns else 1000}
                    })

    def test_clean_record_boundary_can_still_have_a_clipped_record(self):
        self.left.write_bytes(file_header() + record(original=6) + record(1))
        meta = archive.inspect_files(self.left)["reference"]
        self.assertEqual(meta["records"], 2)
        self.assertEqual(meta["clipped_records"], 1)

    def test_matching_headers_do_not_mean_matching_bodies(self):
        self.left.write_bytes(file_header() + record(body=b"a"))
        self.right.write_bytes(file_header() + record(body=b"b"))
        status, text, err = self.invoke(self.left, self.right)
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(json.loads(text)["relation"], "same_headers")

    def test_prefix_in_each_direction(self):
        common = file_header() + record(5)
        self.left.write_bytes(common)
        self.right.write_bytes(common + record(6) + record(7))
        for left, right, expected, code in (
            (self.left, self.right, "candidate_extends", 0),
            (self.right, self.left, "candidate_shorter", 1),
        ):
            status, output, _ = self.invoke(left, right)
            self.assertEqual(status, code)
            self.assertEqual(json.loads(output)["relation"], expected)

    def test_same_counts_and_duration_can_hide_a_different_record_header(self):
        self.left.write_bytes(file_header() + record(1) + record(2) + record(4))
        self.right.write_bytes(file_header() + record(1) + record(3) + record(4))
        status, text, _ = self.invoke(self.left, self.right)
        result = json.loads(text)
        self.assertEqual(result["candidate"], result["reference"])
        self.assertEqual((status, result["relation"]), (1, "different_headers"))

    def test_extra_records_do_not_override_different_file_header(self):
        self.left.write_bytes(file_header() + record())
        self.right.write_bytes(file_header(link=2) + record() + record(1))
        status, text, _ = self.invoke(self.left, self.right)
        self.assertEqual((status, json.loads(text)["relation"]), (1, "different_headers"))

    def test_invalid_input_reports_no_partial_result(self):
        h = file_header()
        self.left.write_bytes(h + record())
        for bad in (
            b"", b"?" * 24, h, h[:-1], file_header(limit=0) + record(),
            h[:4] + struct.pack("<HH", 1, 1) + h[8:] + record(),
            h + record()[:-1], h + b"?", h + record(1_000_000),
            file_header(ns=True) + record(1_000_000_000),
            h + record(3) + record(2), h + record(original=0),
            h + record(body=b"x" * 65), h + record() + record(length=7),
            h + record(2) + record(4)[:-1],
        ):
            with self.subTest(size=len(bad)):
                self.right.write_bytes(bad)
                status, text, err = self.invoke(self.left, self.right)
                self.assertEqual((status, text), (2, ""))
                self.assertTrue(err)

    def test_unreadable_path_stays_private(self):
        status, text, err = self.invoke(self.left)
        self.assertEqual((status, text), (2, ""))
        self.assertTrue(err)

    def test_detects_changed_input(self):
        self.left.write_bytes(file_header() + record())
        original = archive.headers

        def append_after_scan(stream, size, result):
            yield from original(stream, size, result)
            with self.left.open("ab") as extra:
                extra.write(record(1))

        with patch.object(archive, "headers", append_after_scan):
            with self.assertRaisesRegex(archive.ArchiveError, "file changed"):
                archive.inspect_files(self.left)

    def test_reads_only_headers_with_buffering_disabled(self):
        self.left.write_bytes(file_header() + record(body=b"abcdef") + record(1, body=b"defg"))
        reads = []

        class WatchedFile:
            def __init__(self, path, mode, *, buffering):
                self.raw = open(path, mode, buffering=buffering)
                self.buffering = buffering

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.raw.close()

            def __getattr__(self, name):
                return getattr(self.raw, name)

            def read(self, n):
                reads.append((self.raw.tell(), n, self.buffering))
                return self.raw.read(n)

        with patch.object(archive, "open", WatchedFile, create=True):
            archive.inspect_files(self.left)
        self.assertEqual(reads, [(0, 24, 0), (24, 16, 0), (46, 16, 0)])


if __name__ == "__main__":
    unittest.main()
