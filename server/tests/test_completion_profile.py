"""Exercise the unified profile implementation with disposable data only."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from completion_profile import CompletionProfile

try:
    from player_state import Profile
except ModuleNotFoundError as error:
    if error.name != "player_state":
        raise
    Profile = None


FIELDS = ("a", "b", "c")
INITIAL = {"a": {"count": 1, "done": False}, "b": {"seen": False},
           "c": {"claimed": False}}
UPDATED = {"a": {"count": 2, "done": True}, "b": {"seen": True},
           "c": {"claimed": True}}


@unittest.skipIf(Profile is None, "Unified profile module required")
class ProfileTest(unittest.TestCase):
    def test_atomic_update(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.json"
            profile = Profile(path)
            for role in ("1", "2"):
                profile.add_avatar(dict(INITIAL, roleid=role, name="unchanged"))
            record = CompletionProfile(profile, "1", FIELDS)
            stale = CompletionProfile(Profile(path), "1", FIELDS)
            detached = record.read()
            detached["b"]["seen"] = True
            self.assertEqual(record.read(), INITIAL)
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                record.apply({"name": True})
            with self.assertRaises(ValueError):
                record.apply({"a": {"count": 2}, "c": {"claimed": 1}})
            with patch("save_store.commit", side_effect=OSError("simulated failure")):
                with self.assertRaises(OSError):
                    record.apply(UPDATED)
            self.assertEqual(record.read(), INITIAL)
            self.assertEqual(path.read_bytes(), before)

            self.assertTrue(record.apply(UPDATED))
            after = path.read_bytes()
            with self.assertRaises(RuntimeError):
                stale.apply({"a": {"count": 3}})
            subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()),
                            "--verify", str(path)], check=True, timeout=45)
            self.assertEqual(path.read_bytes(), after)


def verify(path):
    profile = Profile(path)
    record = CompletionProfile(profile, "1", FIELDS)
    checks = unittest.TestCase()
    checks.assertEqual(record.read(), UPDATED)
    checks.assertEqual(CompletionProfile(profile, "2", FIELDS).read(), INITIAL)
    checks.assertEqual(profile.data["avatars"]["1"]["name"], "unchanged")
    checks.assertFalse(record.apply(UPDATED))
    checks.assertFalse(record.apply(INITIAL))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--verify":
        verify(sys.argv[2])
    else:
        unittest.main()
