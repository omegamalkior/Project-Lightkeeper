"""Test the original journal with disposable profiles and a fresh interpreter."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from field_journal import SECTION, observe, render
from progress import Profile


class JournalTests(unittest.TestCase):
    def test_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Profile(directory)
            p.register("first")
            p.register("other")
            self.assertTrue(observe(p, "first", "one", "Robin"))
            self.assertFalse(observe(p, "first", "one", "Wren"))
            self.assertTrue(observe(p, "first", "two", " robin "))
            self.assertEqual(render(p, "first").count("Locked"), 3)
            self.assertTrue(observe(p, "first", "three", "robin"))
            self.assertEqual(p.read("first").system(SECTION)["unlocked"], {"achievement": True})
            with patch("progress.store.commit", side_effect=OSError("test")):
                with self.assertRaises(OSError):
                    observe(p, "first", "four", "Wren")
            p = Profile(directory)
            self.assertEqual(render(p, "first").count("Unlocked"), 1)
            self.assertTrue(observe(p, "first", "four", "Wren"))
            before = p.path.read_bytes()
            output = subprocess.check_output(
                [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--read", directory],
                timeout=45).decode("utf-8")
            self.assertEqual(output, render(p, "first"))
            self.assertEqual(output.count("Unlocked"), 3)
            self.assertEqual(p.path.read_bytes(), before)
            self.assertEqual(render(p, "other").count("Locked"), 3)

    def test_collection_first(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Profile(directory)
            p.register("first")
            observe(p, "first", "one", "tern")
            observe(p, "first", "two", "<owl>")
            self.assertIn("&lt;owl&gt;", render(p, "first"))
            self.assertEqual(p.read("first").system(SECTION)["unlocked"], {"collection": True})
            observe(p, "first", "three", "tern")
            self.assertEqual(render(p, "first").count("Unlocked"), 3)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--read":
        profile = Profile(sys.argv[2])
        if observe(profile, "first", "four", "heron"):
            raise AssertionError("Duplicate observation accepted")
        sys.stdout.buffer.write(render(profile, "first").encode("utf-8"))
    else:
        unittest.main()
