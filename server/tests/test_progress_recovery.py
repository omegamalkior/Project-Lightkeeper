"""Filesystem failure and recovery checks. Never read an existing profile."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
from progress import Conflict, InvalidSave, Profile, store


def advance(draft):
    draft.system("sample")["step"] = 1
    return True


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "sample"
        self.profile = Profile(self.folder)
        self.profile.register("first")
        self.path = self.profile.path
        self.previous = self.path.with_suffix(".previous")

    def child(self, script, *extra):
        return subprocess.run([sys.executable, "-IB", "-c", script, str(SERVER), str(self.folder), *extra],
                              capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def test_invalid_and_future_input_cannot_be_overwritten_or_auto_restored(self):
        self.profile.register("second")
        old = self.previous.read_bytes()
        base = json.loads(self.path.read_bytes())
        invalid = [b"", b"{", b"[]", b"{}", b'{"roles":{},"roles":{}}', b"NaN", b"\xff"]
        for update in (dict(revision=True), dict(revision=-1), dict(version=store.VERSION + 1),
                       dict(version=True), dict(format="unknown"), dict(roles=[]), dict(settings=None),
                       dict(roles={"first": {}}), dict(roles={"first": dict(systems={}, characters={},
                                                                            receipts={"key": {"id": 1}})})):
            invalid.append(json.dumps({**base, **update}).encode())
        for raw in invalid:
            self.path.write_bytes(raw)
            with self.subTest(raw=raw), self.assertRaises(InvalidSave):
                Profile(self.folder)
            with self.assertRaises(Conflict):
                self.profile.transact("first", advance)
            self.assertEqual(raw, self.path.read_bytes())
            self.assertEqual(old, self.previous.read_bytes())

    def test_repeat_save_preserves_last_distinct_generation(self):
        old = self.path.read_bytes()
        self.profile.transact("first", advance)
        current = self.path.read_bytes()
        with patch.object(store, "exclusive", side_effect=AssertionError("unnecessary writer lock")), \
                patch.object(os, "replace", side_effect=AssertionError("unexpected disk churn")):
            for _ in range(3):
                self.assertFalse(self.profile.transact("first", advance))
        self.assertEqual(self.path.read_bytes(), current)
        self.assertEqual(self.previous.read_bytes(), old)
        self.assertEqual(self.profile.revision, 2)

    def test_noop_still_rechecks_after_a_competing_edit(self):
        competitor = Profile(self.folder)

        def untouched(draft):
            competitor.register("other")
            return True

        with self.assertRaises(Conflict):
            self.profile.transact("first", untouched)
        self.assertEqual(Profile(self.folder).roles(), ("first", "other"))

    def test_unknown_fields_and_json_types_survive_an_update(self):
        payload = json.loads(self.path.read_bytes())
        payload["future"] = {"a": [1, 2, True]}
        payload["roles"]["first"]["extension"] = {"new": "test"}
        payload["settings"]["value"] = 1
        self.path.write_text(json.dumps(payload), encoding="utf8")

        def update(draft):
            draft.settings["value"] = True
            return True

        current = Profile(self.folder)
        self.assertTrue(current.transact("first", update))
        saved = json.loads(self.path.read_bytes())
        self.assertEqual(saved["future"], payload["future"])
        self.assertEqual(saved["roles"]["first"]["extension"], {"new": "test"})
        self.assertIs(saved["settings"]["value"], True)

    def test_non_json_changes_and_failed_flush_leave_no_trace(self):
        old = self.path.read_bytes()
        cycle = []
        cycle.append(cycle)
        for value in ({1: "key"}, (1, 2), float("nan"), float("inf"), object(), cycle):
            def bad(draft):
                draft.system("test")["bad"] = value
                return True

            with self.assertRaises(InvalidSave):
                self.profile.transact("first", bad)
        with patch.object(os, "fsync", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.profile.transact("first", advance)
        self.assertEqual(self.profile.read("first").system("sample"), {})
        self.assertEqual(self.profile.read("first").system("test"), {})
        self.assertEqual(self.path.read_bytes(), old)
        self.assertFalse(list(self.folder.glob("*.pending-*")))
        self.assertTrue(self.profile.transact("first", advance))

    def test_interrupted_first_save_never_becomes_an_empty_profile(self):
        self.profile.register("second")
        for suffix in (".json.tmp", ".previous", ".json.pending-example", ".previous.pending-example"):
            folder = self.root / ("partial" + suffix)
            folder.mkdir()
            orphan = (folder / store.FILENAME).with_suffix(suffix)
            raw = self.path.read_bytes()
            orphan.write_bytes(raw)
            with self.assertRaises(InvalidSave):
                Profile(folder)
            with self.assertRaises(InvalidSave):
                Profile.recover_to(self.folder, folder)
            self.assertFalse((folder / store.FILENAME).exists())
            self.assertEqual(orphan.read_bytes(), raw)

    def test_export_is_explicit_and_does_not_modify_damaged_input(self):
        with self.assertRaises(FileNotFoundError):
            Profile.recover_to(self.root / "missing", self.root / "unused")
        self.assertFalse((self.root / "missing").exists())
        self.profile.register("second")
        old = self.previous.read_bytes()
        self.path.write_bytes(b'{"roles":')
        with self.assertRaises(InvalidSave):
            Profile(self.folder)
        out = self.root / "recovered"
        recovered = Profile.recover_to(self.folder, out)
        self.assertEqual(recovered.roles(), ("first",))
        self.assertEqual(recovered.path.read_bytes(), old)
        self.assertEqual(self.path.read_bytes(), b'{"roles":')
        for dest in (self.folder, out):
            with self.assertRaises(FileExistsError):
                Profile.recover_to(self.folder, dest)
        self.previous.write_bytes(b"{")
        with self.assertRaises(InvalidSave):
            Profile.recover_to(self.folder, self.root / "invalid")
        self.assertFalse((self.root / "invalid" / store.FILENAME).exists())

    def test_process_exits_on_both_sides_of_replace(self):
        script = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from progress import Profile
profile = Profile(sys.argv[2])
real = os.replace
def interrupt(src, dst):
    if Path(dst) == profile.path and sys.argv[3] == 'before':
        os._exit(61)
    real(src, dst)
    if Path(dst) == profile.path:
        os._exit(62)
def finish(draft):
    draft.system("trial")["complete"] = True
    return True
os.replace = interrupt
profile.apply_once("first", "trial", "one", finish)
"""
        original = self.path.read_bytes()
        before = self.child(script, "before")
        self.assertEqual(before.returncode, 61, before.stderr)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(Profile(self.folder).read("first").claimed("trial", "one"))
        after = self.child(script, "after")
        self.assertEqual(after.returncode, 62, after.stderr)
        restored = Profile(self.folder)
        self.assertFalse(restored.apply_once("first", "trial", "one", lambda d: self.fail()))
        self.assertTrue(restored.read("first").system("trial")["complete"])
        self.assertEqual(self.previous.read_bytes(), original)

    def test_competing_process_cannot_write_until_lock_released(self):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
from progress import Profile, Conflict
try:
    Profile(sys.argv[2]).register("other")
except Conflict:
    sys.exit(55)
"""
        old = self.path.read_bytes()
        with store.exclusive(self.path):
            child = self.child(script)
            self.assertEqual(child.returncode, 55, child.stderr)
        self.assertEqual(old, self.path.read_bytes())
        child = self.child(script)
        self.assertEqual(child.returncode, 0, child.stderr)
        with self.assertRaises(Conflict):
            self.profile.transact("first", advance)
        self.assertEqual(Profile(self.folder).roles(), ("first", "other"))


if __name__ == "__main__":
    unittest.main()
