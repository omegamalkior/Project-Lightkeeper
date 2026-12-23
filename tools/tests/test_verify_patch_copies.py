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


if __name__ == "__main__":
    unittest.main()
