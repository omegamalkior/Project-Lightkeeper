"""Synthetic tests for the offline patch checker. No game installation required."""

from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


CHECK = Path(__file__).resolve().parents[1] / "verify_patch_copies.py"


def row(data, number=0, offset=0):
    digest = hashlib.md5(data, usedforsecurity=False).hexdigest()
    return [len(data), number, digest, 0, 0, offset]


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def make_copy(self, label, manifest, packs):
        folder = self.base / label
        folder.mkdir()
        (folder / "loadJson.txt").write_text(json.dumps(manifest), encoding="utf-8-sig")
        for name, data in packs.items():
            (folder / name).write_bytes(data)
        return folder

    def check(self, expected, *folders):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(CHECK), *map(str, folders)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn(str(self.base), result.stdout)
        self.assertNotIn("private-label", result.stdout)
        return result.stdout

    def test_valid_multiblock_and_repeated_content(self):
        payload = b"abc" * 400000
        folder = self.make_copy("one", {
            "private-label": row(payload, 0, 5),
            "second": row(payload, 1),
            "empty": row(b""),
        }, {"Patch.mpk": b"start" + payload, "Patch1.mpk": payload})
        before = {p: p.read_bytes() for p in folder.iterdir()}
        output = self.check(0, folder)
        self.assertIn("verified 2/2", output)
        self.assertIn("Combined coverage 1/1", output)
        self.assertEqual(before, {p: p.read_bytes() for p in folder.iterdir()})

    def test_bad_copy_and_intact_alternate(self):
        first = self.make_copy("first", {"private-label": row(b"abc")},
                               {"Patch.mpk": bytes(3)})
        other = self.make_copy("other", {"renamed": row(b"abc", 2, 1)},
                               {"Patch2.mpk": b"xabc"})
        output = self.check(1, first, other)
        self.assertIn("checksum mismatch 1", output)
        self.assertIn("Combined coverage 1/1", output)
        self.assertIn("Unverified 0 (0 bytes)", output)

    def test_short_missing_and_wrong_revision(self):
        first = self.make_copy("a", {
            "same": row(b"old"), "alias": row(b"old", 1), "other": row(b"four", 2)
        }, {"Patch.mpk": b"ol", "Patch2.mpk": b"bad!"})
        second = self.make_copy("b", {"same": row(b"new")}, {"Patch.mpk": b"new"})
        output = self.check(1, first, second)
        self.assertIn("Unavailable 1, short 1, checksum mismatch 1", output)
        self.assertIn("Unverified 2 (7 bytes)", output)

    def test_invalid_numbers_never_count_as_complete(self):
        folder = self.make_copy("one", {}, {"Patch.mpk": b"abc"})
        for value in (float("nan"), float("inf"), float("-inf")):
            data = row(b"abc")
            data[3] = value
            with self.subTest(value=value):
                (folder / "loadJson.txt").write_text(json.dumps({"one": data}), encoding="utf-8")
                self.assertNotIn("Combined coverage", self.check(2, folder))

    def test_first_copy_changes_before_second_is_read(self):
        main = runpy.run_path(str(CHECK))["main"]
        original_open = Path.open
        second = self.make_copy("second", {"item": row(b"abc")}, {"Patch.mpk": b"abc"})
        for name in ("loadJson.txt", "Patch.mpk"):
            first = self.make_copy(name, {"item": row(b"abc")}, {"Patch.mpk": b"abc"})
            changed = first / name
            original = changed.read_bytes()

            def during_next(path, *args, **kwargs):
                if path == second / "loadJson.txt":
                    changed.write_bytes(b"{")
                return original_open(path, *args, **kwargs)

            output = io.StringIO()
            with self.subTest(name=name), redirect_stdout(output), patch.object(
                    sys, "argv", ["check", str(first), str(second)]), patch.object(Path, "open", during_next):
                self.assertEqual(main(), 2)
            self.assertNotIn("Combined coverage", output.getvalue())
            self.assertIn("Input changed", output.getvalue())
            changed.write_bytes(original)
            self.assertIn("Combined coverage 1/1", self.check(0, first, second))

    def test_no_misleading_success_for_broken_input(self):
        folder = self.make_copy("broken", {}, {})
        for contents in (
            "", "{", "{}", '{"a": [], "a": []}',
            json.dumps({"private-label": row(b"")}),
            json.dumps({"private-label": row(b"a", -1)}),
            json.dumps({"private-label": row(b"a", offset=-1)}),
            json.dumps({"private-label": [1, False, "x", 0, 0, 0]}),
        ):
            with self.subTest(contents=contents):
                (folder / "loadJson.txt").write_text(contents, encoding="utf-8")
                self.assertNotIn("Combined coverage", self.check(2, folder))
        self.check(2, self.base / "missing")

    def run_inprocess(self, mod, *folders):
        output = io.StringIO()
        with redirect_stdout(output), patch.object(sys, "argv", ["check", *map(str, folders)]):
            return mod["main"](), output.getvalue()

    def test_overlapping_aliased_and_fault_recovery(self):
        mod = runpy.run_path(str(CHECK))
        upper = row(b"ABCDEF", 0, 10)
        upper[2] = upper[2].upper()
        layout = self.make_copy("layout", {
            "z_tail": row(b"tail", 0, 20),
            "a_first": row(b"012345", 0, 0),
            "b_overlap": row(b"3456789A", 0, 3),
            "c_alias_upper": upper,
            "d_alias_lower": row(b"ABCDEF", 0, 10),
            "e_short": row(b"tailXXXX", 0, 20),
            "f_after_short": row(b"tail", 0, 20),
        }, {"Patch.mpk": b"0123456789ABCDEF____tail"})
        rc, out = self.run_inprocess(mod, layout)
        self.assertEqual(rc, 1, out)
        self.assertIn("verified 6/7 nonempty records. Unavailable 0, short 1, checksum mismatch 0.", out)
        self.assertIn("Combined coverage 4/5 distinct contents.", out)

        fault = self.make_copy("fault", {
            "a": row(b"abc", 0, 0), "b": row(b"def", 0, 3), "c": row(b"ghi", 0, 6),
        }, {"Patch.mpk": b"abcdefghi"})
        real_check = mod["check_range"]
        calls = [0]

        def fail_second(stream, *args):
            calls[0] += 1
            if calls[0] == 2:
                raise OSError("transient read fault")
            return real_check(stream, *args)

        with patch.dict(mod["main"].__globals__, {"check_range": fail_second}):
            rc, out = self.run_inprocess(mod, fault)
        self.assertEqual(rc, 1, out)
        self.assertIn("verified 2/3 nonempty records. Unavailable 1, short 0, checksum mismatch 0.", out)

    def test_partial_reads_and_midrun_pack_changes(self):
        mod = runpy.run_path(str(CHECK))

        class OneByteStream:
            def __init__(self, data):
                self.data = data
                self.pos = 0
                self.seeks = 0

            def seek(self, offset):
                self.seeks += 1
                self.pos = offset
                return offset

            def read(self, n=-1):
                if self.pos >= len(self.data) or n == 0:
                    return b""
                chunk = self.data[self.pos:self.pos + 1]
                self.pos += len(chunk)
                return chunk

        expected = hashlib.md5(b"abc", usedforsecurity=False).digest()
        self.assertEqual(mod["check_range"](OneByteStream(b"xabc"), 1, 3, expected), "verified")
        self.assertEqual(mod["check_range"](OneByteStream(b"xab"), 1, 3, expected), "short")
        self.assertEqual(mod["check_range"](OneByteStream(b"xabz"), 1, 3, expected), "mismatch")
        seq = OneByteStream(b"abcdef")
        self.assertEqual(mod["check_range"](seq, 0, 3, expected, 0), "verified")
        self.assertEqual(mod["check_range"](seq, 3, 3, hashlib.md5(b"def", usedforsecurity=False).digest(), 3), "verified")
        self.assertEqual(seq.seeks, 0)

        for label, raw in (("bad_utf8", b"\xff\xfe\x00\x01"), ("bom_only", b"\xef\xbb\xbf")):
            folder = self.base / label
            folder.mkdir()
            (folder / "loadJson.txt").write_bytes(raw)
            rc, out = self.run_inprocess(mod, folder)
            self.assertEqual(rc, 2, out)
            self.assertNotIn("Combined coverage", out)

        single = self.make_copy("single_mut", {"a": row(b"abc", 0, 0), "b": row(b"def", 0, 3)}, {"Patch.mpk": b"abcdef"})
        real_check = mod["check_range"]
        mutated = [False]

        def mutate_once(stream, *args):
            res = real_check(stream, *args)
            if not mutated[0]:
                mutated[0] = True
                (single / "Patch.mpk").write_bytes(b"abcdefXXXX")
            return res

        with patch.dict(mod["main"].__globals__, {"check_range": mutate_once}):
            rc, out = self.run_inprocess(mod, single)
        self.assertEqual(rc, 2, out)
        self.assertIn("Input changed", out)
        self.assertNotIn("Combined coverage", out)

        missing_first = self.make_copy("appear_1", {"a": row(b"abc")}, {})
        second = self.make_copy("appear_2", {"b": row(b"def")}, {"Patch.mpk": b"def"})
        original_open = Path.open

        def appear_during_second(path, *args, **kwargs):
            if path == second / "loadJson.txt":
                (missing_first / "Patch.mpk").write_bytes(b"abc")
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", appear_during_second):
            rc, out = self.run_inprocess(mod, missing_first, second)
        self.assertEqual(rc, 2, out)
        self.assertIn("Input changed", out)
        self.assertNotIn("Combined coverage", out)


if __name__ == "__main__":
    unittest.main()
