"""Check the adapter against a trusted Saves checkout using disposable data."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from completion_profile import CompletionProfile, SharedCompletion
from completion_update import update_completion

FIELDS = {"achievement": {"badge": {"count": 0, "earned": False}},
          "collection": {"seen": False}, "triumph": {"claimed": False}}
ONE = {"achievement": {"badge": {"count": 1, "earned": True}}}
TWO = {"achievement": {"badge": {"count": 2}}}
FINISH = {"collection": {"seen": True}, "triumph": {"claimed": True}}


class Boundary(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="completion-test-")))
        self.path = self.folder / "isolated.json"
        self.db = CharacterStore(self.path)
        self.db.add_avatar({"roleid": "11", "other": {"kept": True}})
        self.db.add_avatar({"roleid": "22"})
        self.profile = self.db.profile
        self.record = SharedCompletion(self.profile, "11", FIELDS)

    def test_blank(self):
        before = self.path.read_bytes()
        self.assertEqual(self.record.read(), {k: {} for k in FIELDS})
        self.assertEqual(before, self.path.read_bytes())
        self.assertTrue(self.record.apply(ONE, receipt="one"))
        self.assertEqual(self.record.read()["achievement"], ONE["achievement"])

    def test_legacy_transaction_does_not_replace_an_avatar(self):
        record = CompletionProfile(self.db, "11", FIELDS)
        self.assertEqual(record.read(), {k: {} for k in FIELDS})
        self.assertTrue(record.apply(ONE))
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.db.add_avatar({"roleid": "11"})
        self.assertFalse(record.apply(ONE))
        self.assertEqual(before, self.path.read_bytes())
        for key, values in FINISH.items():
            self.assertTrue(update_completion(self.db, "11", key, values, shape=FIELDS[key]))
        fresh = CharacterStore(self.path)
        self.assertEqual(CompletionProfile(fresh, "11", FIELDS).read(), dict(ONE, **FINISH))
        self.assertEqual(fresh.avatars()["11"]["other"], {"kept": True})
        self.assertEqual(CompletionProfile(fresh, "22", FIELDS).read(), {k: {} for k in FIELDS})

    def test_neutral_first_event(self):
        before = self.path.read_bytes()
        self.assertFalse(self.record.apply(FIELDS))
        self.assertEqual(before, self.path.read_bytes())
        self.assertFalse(self.record.apply(FIELDS, receipt="neutral"))
        fresh = CharacterStore(self.path)
        record = SharedCompletion(fresh.profile, "11", FIELDS)
        self.assertEqual(record.read(), {k: {} for k in FIELDS})
        self.assertTrue(fresh.profile.read("11").claimed("completion", "neutral"))
        self.assertFalse(record.apply(ONE, receipt="neutral"))
        self.assertTrue(record.apply(ONE, receipt="first"))

    def test_interleaved_quest_save(self):
        # Existing writers keep the avatar dictionary between save calls.
        avatar = self.db.avatars()["11"]
        avatar.update(quests={"101": {"step": 1}}, questsDone={"99": 1}, topTask=101)
        self.db.save()
        self.assertTrue(self.record.apply(ONE, receipt="one"))
        self.assertIs(avatar, self.db.avatars()["11"])
        self.assertEqual(avatar["quests"], {"101": {"step": 1}})
        avatar["quests"]["101"]["step"] = 2
        avatar["questsDone"]["101"] = 1
        self.db.save()
        self.assertTrue(self.record.apply(FINISH, receipt="finish"))
        fresh = CharacterStore(self.path)
        row = fresh.avatars()["11"]
        self.assertEqual(row["quests"], {"101": {"step": 2}})
        self.assertEqual(row["questsDone"], {"99": 1, "101": 1})
        self.assertEqual(row["topTask"], 101)
        self.assertEqual(SharedCompletion(fresh.profile, "11", FIELDS).read(), dict(ONE, **FINISH))
        self.assertTrue(fresh.profile.read("11").claimed("completion", "one"))
        self.assertNotIn("quests", fresh.avatars()["22"])

    def test_empty_nested_does_not_reserve(self):
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.record.apply({"achievement": {"badge": {}}}, receipt="one")
        self.assertEqual(before, self.path.read_bytes())
        self.assertFalse(self.profile.read("11").claimed("completion", "one"))
        self.assertTrue(self.record.apply(ONE, receipt="one"))

    def test_unchanged_then_conflicting_replay(self):
        self.assertTrue(self.record.apply(ONE, receipt="one"))
        first = self.path.read_bytes()
        self.assertFalse(self.record.apply(ONE))
        self.assertEqual(first, self.path.read_bytes())
        with patch("progress.store._replace", side_effect=OSError("injected")):
            with self.assertRaises(OSError):
                self.record.apply(ONE, receipt="second")
        self.assertFalse(self.profile.read("11").claimed("completion", "second"))
        self.assertEqual(first, self.path.read_bytes())
        self.assertFalse(self.record.apply(ONE, receipt="second"))
        before = self.path.read_bytes()
        fresh = CharacterStore(self.path).profile
        self.assertTrue(fresh.read("11").claimed("completion", "second"))
        self.assertFalse(SharedCompletion(fresh, "11", FIELDS).apply(TWO, receipt="second"))
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(SharedCompletion(fresh, "11", FIELDS).read()["achievement"],
                         ONE["achievement"])

    def test_partial_failure_replay(self):
        stale = SharedCompletion(CharacterStore(self.path).profile, "11", FIELDS)
        self.assertTrue(self.record.apply(ONE, receipt="one"))
        before = self.path.read_bytes()
        with self.assertRaises(Conflict):
            stale.apply(ONE, receipt="stale")
        with self.assertRaises(ValueError):
            self.db.add_avatar({"roleid": "11"})
        with self.assertRaises(ValueError):
            self.record.apply(dict(TWO, triumph={"claimed": 1}), receipt="finish")
        with patch("progress.store._replace", side_effect=OSError("injected")):
            with self.assertRaises(OSError):
                self.record.apply(FINISH, receipt="finish")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.profile.read("11").claimed("completion", "finish"))
        self.assertTrue(self.record.apply(FINISH, receipt="finish"))
        saved = self.path.read_bytes()
        subprocess.run([sys.executable, "-IB", __file__, str(SAVES), "--verify", str(self.path)],
                       timeout=60, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(saved, self.path.read_bytes())


if __name__ == "__main__":
    if len(sys.argv) != 2 and not (len(sys.argv) == 4 and sys.argv[2] == "--verify"):
        raise SystemExit("Usage: python -IB check_completion_saves.py <Saves server directory>")
    SAVES = Path(sys.argv[1]).resolve()
    if not (SAVES / "progress" / "game.py").is_file():
        raise SystemExit("Expected a Saves server directory with progress/game.py")
    sys.path.insert(0, str(SAVES))
    from progress import Conflict
    from progress.game import CharacterStore

    if len(sys.argv) == 4 and sys.argv[2] == "--verify":
        path = Path(sys.argv[3]).resolve()
        if (path.parent.parent != Path(tempfile.gettempdir()).resolve()
                or not path.parent.name.startswith("completion-test-")
                or path.name != "isolated.json" or not path.is_file()):
            raise ValueError("Expected temporary fixture")
        db = CharacterStore(path)
        c = unittest.TestCase()
        record = SharedCompletion(db.profile, "11", FIELDS)
        c.assertEqual(record.read(), dict(ONE, **FINISH))
        c.assertEqual(SharedCompletion(db.profile, "22", FIELDS).read(), {k: {} for k in FIELDS})
        c.assertEqual(db.avatars()["11"]["other"], {"kept": True})
        for receipt in ("one", "finish"):
            c.assertTrue(db.profile.read("11").claimed("completion", receipt))
        c.assertFalse(record.apply(TWO, receipt="one"))
        c.assertFalse(record.apply(TWO, receipt="finish"))
    else:
        unittest.main(argv=[sys.argv[0], "-v"])
