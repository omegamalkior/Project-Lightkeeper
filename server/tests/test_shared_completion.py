"""Shared storage regression. Requires server/progress from review/saves."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from completion_profile import SharedCompletion

try:
    from progress import Conflict, Profile
except ModuleNotFoundError as error:
    if error.name != "progress":
        raise
    Profile = None


INITIAL = {"a": {"count": 1, "done": False}, "b": {"seen": False},
           "c": {"claimed": False}}
FINAL = {"a": {"count": 2, "done": True}, "b": {"seen": True},
         "c": {"claimed": True}}


def seed(draft):
    for key, fields in INITIAL.items():
        draft.system(key).update(fields)
    draft.system("other")["value"] = 42
    return True


@unittest.skipIf(Profile is None, "Requires review/saves server/progress")
class SharedTest(unittest.TestCase):
    def test_commit_and_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = Profile(directory)
            for role in ("first", "second"):
                profile.register(role)
                profile.transact(role, seed)
            record = SharedCompletion(profile, "first", INITIAL)
            stale = SharedCompletion(Profile(directory), "first", INITIAL)
            before = profile.path.read_bytes()
            with self.assertRaises(ValueError):
                record.apply({"other": {"value": 99}})
            with self.assertRaises(ValueError):
                record.apply({"a": {"count": 2}, "b": {"seen": 1}}, receipt="event")
            with patch("progress.store.commit", side_effect=OSError("test failure")):
                with self.assertRaises(OSError):
                    record.apply(FINAL, receipt="event")
            self.assertEqual(record.read(), INITIAL)
            self.assertEqual(profile.path.read_bytes(), before)
            self.assertTrue(record.apply(FINAL, receipt="event"))
            committed = profile.path.read_bytes()
            with self.assertRaises(Conflict):
                stale.apply({"a": {"count": 4}})
            subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()),
                            "--verify", directory], check=True, timeout=45)
            self.assertEqual(profile.path.read_bytes(), committed)


def verify(directory):
    profile = Profile(directory)
    checks = unittest.TestCase()
    record = SharedCompletion(profile, "first", INITIAL)
    checks.assertEqual(record.read(), FINAL)
    checks.assertTrue(profile.read("first").claimed("completion", "event"))
    checks.assertFalse(record.apply({"a": {"count": 9}}, receipt="event"))
    checks.assertFalse(record.apply(INITIAL))
    detached = record.read()
    detached["a"]["count"] = 0
    checks.assertEqual(record.read(), FINAL)
    checks.assertEqual(profile.read("first").system("other")["value"], 42)
    checks.assertEqual(SharedCompletion(profile, "second", INITIAL).read(), INITIAL)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--verify":
        verify(sys.argv[2])
    else:
        unittest.main()
