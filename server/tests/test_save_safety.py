"""Character creation and stale-write regressions with disposable local data."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch


class SaveSafety(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(tmp)
        self.path = root / "save.json"
        for filename in ("gate.py", "mpack.py", "team_xp.py"):
            source = Path(__file__).resolve().parents[1] / filename
            if source.exists():
                shutil.copyfile(source, root / filename)
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(self.path)))
        self.enterContext(patch.object(sys, "path", [tmp, *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        for name in ("gate", "mpack", "team_xp"):
            sys.modules.pop(name, None)
        import gate
        self.db = gate.DB
        self.reopen = lambda: gate.GateDb(str(self.path))
        self.db.add_avatar({"roleid": "1", "name": "First"})

    def test_failed_add_never_reappears(self):
        before = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("write failure")):
            with self.assertRaises(OSError):
                self.db.add_avatar({"roleid": "2"})
        self.assertEqual(before, self.path.read_bytes())
        self.db.add_avatar({"roleid": "3"})
        self.assertEqual(set(self.reopen().avatars()), {"1", "3"})

    def test_no_uncommitted_avatar_visible(self):
        original = os.replace

        def observe(src, dest):
            self.assertNotIn("2", self.db.data["avatars"])
            original(src, dest)

        avatar = {"roleid": "2", "nested": {"amount": 1}}
        with patch.object(os, "replace", side_effect=observe):
            self.db.add_avatar(avatar)
        avatar["nested"]["amount"] = 99
        self.assertEqual(self.db.data, self.reopen().data)

    def test_stale_save_and_add_preserve_newer_state(self):
        stale = self.reopen()
        self.db.data["test_state"] = {"credits": 6, "items": 1, "receipt": "demo"}
        self.db.save()
        before = self.path.read_bytes()
        with self.assertRaises(RuntimeError):
            stale.save()
        with self.assertRaises(RuntimeError):
            stale.add_avatar({"roleid": "2"})
        self.assertNotIn("2", stale.data["avatars"])
        self.assertEqual(before, self.path.read_bytes())
        fresh = self.reopen()
        fresh.add_avatar({"roleid": "2"})
        self.assertEqual(self.reopen().data["test_state"], self.db.data["test_state"])

    def test_failed_transaction_cannot_leak_into_next_save(self):
        def grant(data):
            data["test_balance"] = 10
            return True

        with patch.object(os, "replace", side_effect=OSError("write failure")):
            with self.assertRaises(OSError):
                self.db.transact(grant)
        self.db.save()
        self.assertNotIn("test_balance", self.reopen().data)
        stale = self.reopen()
        self.assertTrue(self.db.transact(grant))
        with self.assertRaises(RuntimeError):
            stale.transact(grant)
        self.assertNotIn("test_balance", stale.data)
        self.assertEqual(self.reopen().data["test_balance"], 10)

    def test_duplicate_avatar_preserves_existing_record(self):
        with self.assertRaises(ValueError):
            self.db.add_avatar({"roleid": "1", "name": "Replacement"})
        self.assertEqual(self.reopen().avatars()["1"]["name"], "First")


if __name__ == "__main__":
    unittest.main()
