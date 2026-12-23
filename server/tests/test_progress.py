"""Cross-feature saves with disposable profiles and synthetic objectives only."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from progress import Conflict, InvalidSave, Profile
from progress.checkpoint import save_checkpoint, set_reward_equipped


def set_flag(draft):
    draft.system("world")["opened"] = True
    return True


def credit(draft):
    stats = draft.system("progress")
    stats["count"] = stats.get("count", 0) + 1
    return True


def example():
    points = [SimpleNamespace(xyz=(1, 2, 3), radius=1), SimpleNamespace(xyz=(4, 5, 6), radius=1)]
    return SimpleNamespace(key="demo", steps=(1, 2), points=points, conversations=((), (1, 2)),
                           reward=20, target=90)


PARTIAL = {"step": 1, "position": [1, 2, 3]}
FINAL = dict(step=2, position=[4, 5, 6], unlocked=20, equipped=True, target=90)


class ProgressTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.directory = self.root / "a"
        self.profile = Profile(self.directory)
        self.profile.register(11)
        self.profile.register(22)
        self.spec = example()

    def reopen(self):
        return Profile(self.directory)

    def test_first_open_and_duplicate_or_missing_roles(self):
        untouched = self.root / "untouched"
        self.assertEqual(Profile(untouched).roles(), ())
        self.assertFalse(untouched.exists())
        before = self.profile.path.read_bytes()
        with self.assertRaises(ValueError):
            self.profile.register("11")
        with self.assertRaises(KeyError):
            self.profile.transact(33, set_flag)
        with self.assertRaises(KeyError):
            self.profile.read(33)
        for role in (True, None, "", " ", 0):
            with self.assertRaises(ValueError):
                self.profile.register(role)
        self.assertEqual(self.profile.path.read_bytes(), before)
        self.assertEqual(self.reopen().roles(), ("11", "22"))

    def test_scopes_and_detached_reads(self):
        retained = []

        def update(draft):
            draft.settings["captions"] = True
            draft.system("world")["flags"] = ["first"]
            draft.character(7)["progress"] = {"counter": 4}
            draft.character(8)["progress"] = {"counter": 9}
            retained.append(draft)
            return True

        self.profile.transact(11, update)
        retained[0].character(7)["progress"]["counter"] = 0
        read = self.profile.read("11")
        self.assertEqual(read.character(7)["progress"]["counter"], 4)
        read.character(7).clear()
        self.assertEqual(self.profile.read(11).character("7")["progress"]["counter"], 4)
        self.assertEqual(self.reopen().read(11).character(8)["progress"]["counter"], 9)
        self.assertTrue(self.reopen().read(22).settings["captions"])
        self.assertEqual(self.reopen().read(22).system("world"), {})
        self.assertEqual(self.reopen().read(22).character(7), {})
        other = Profile(self.root / "b")
        other.register(11)
        self.assertEqual(other.read(11).settings, {})
        self.assertEqual(other.read(11).character(7), {})

    def test_failed_callback_cannot_leak_into_another_save(self):
        def reject(draft):
            draft.settings["failed"] = True
            set_flag(draft)
            return False

        def abort(draft):
            reject(draft)
            raise OSError("feature could not finish")

        self.assertFalse(self.profile.apply_once(11, "events", "day-1", reject))
        with self.assertRaises(OSError):
            self.profile.apply_once(11, "events", "day-1", abort)
        with self.assertRaises(TypeError):
            self.profile.transact(11, lambda d: d.settings.update(failed=True))
        with self.assertRaises(RuntimeError):
            self.profile.transact(11, lambda d: self.profile.transact(22, set_flag))
        self.profile.transact(22, credit)
        player = self.reopen().read(11)
        self.assertEqual(player.system("world"), {})
        self.assertEqual(player.settings, {})
        self.assertFalse(player.claimed("events", "day-1"))
        self.assertTrue(self.profile.apply_once(11, "events", "day-1", set_flag))

    def test_reused_defaults_have_the_same_isolation_before_and_after_reload(self):
        def initialize(draft):
            shared = {"counter": 0}
            draft.system("one")["sample"] = shared
            draft.system("two")["sample"] = shared
            return True

        def update(draft):
            draft.system("one")["sample"]["counter"] += 1
            return True

        self.profile.transact(11, initialize)
        self.profile.transact(11, update)
        for source in (self.profile, self.reopen()):
            player = source.read(11)
            self.assertEqual(player.system("one")["sample"]["counter"], 1)
            self.assertEqual(player.system("two")["sample"]["counter"], 0)

    def test_concurrent_retries_share_a_single_receipt(self):
        def retry(_):
            return self.profile.apply_once(11, "sample", "same", credit)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(retry, range(8)))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(self.reopen().read(11).system("progress")["count"], 1)

    def test_receipt_namespace_and_replay_after_restart(self):
        self.assertTrue(self.profile.apply_once(11, "one", "same", credit))
        self.assertTrue(self.profile.apply_once(11, "two", "same", credit))
        self.assertTrue(self.profile.apply_once(22, "one", "same", credit))
        before = self.profile.path.read_bytes()
        self.assertFalse(self.reopen().apply_once(11, "one", "same", lambda draft: self.fail()))
        self.assertEqual(self.profile.path.read_bytes(), before)
        self.assertEqual(self.reopen().read(11).system("progress")["count"], 2)
        self.assertEqual(self.reopen().read(22).system("progress")["count"], 1)

    def test_stale_writers_preserve_newer_roles_and_receipts(self):
        stale = self.reopen()
        self.profile.apply_once(11, "one", "event", credit)
        with self.assertRaises(Conflict):
            stale.transact(22, set_flag)
        with self.assertRaises(Conflict):
            stale.register(33)
        fresh = self.reopen()
        self.assertTrue(fresh.transact(22, set_flag))
        self.assertFalse(fresh.apply_once(11, "one", "event", credit))
        self.assertTrue(self.reopen().read(22).system("world")["opened"])
        self.assertEqual(self.reopen().read(11).system("progress")["count"], 1)

    def test_change_between_validation_and_commit_does_not_overwrite(self):
        competitor = self.reopen()

        def delayed(draft):
            set_flag(draft)
            competitor.transact(22, credit)
            return True

        with self.assertRaises(Conflict):
            self.profile.transact(11, delayed)
        self.assertEqual(self.reopen().read(11).system("world"), {})
        self.assertEqual(self.reopen().read(22).system("progress")["count"], 1)

    def test_accept_resume_and_finish_once_across_processes(self):
        for record in ({"step": 0}, PARTIAL, dict(step=1, line=1, position=[4, 5, 6])):
            self.assertTrue(save_checkpoint(self.reopen(), 11, self.spec, record, credit))
        before = self.reopen().read(11)
        self.assertEqual(before.system("missions")["demo"]["line"], 1)
        self.assertFalse(before.claimed("missions", "demo"))
        self.assertEqual(before.system("progress"), {})
        self.assertTrue(save_checkpoint(self.reopen(), 11, self.spec, FINAL, credit))
        self.assertTrue(set_reward_equipped(self.reopen(), 11, self.spec, False))
        raw = self.profile.path.read_bytes()
        script = """
import sys
sys.path.insert(0, sys.argv[1])
from test_progress import Profile, example, save_checkpoint, FINAL, credit
profile = Profile(sys.argv[2])
assert profile.read(11).claimed("missions", "demo")
assert profile.read(11).system("progress")["count"] == 1
assert not save_checkpoint(profile, 11, example(), FINAL, credit)
assert not save_checkpoint(profile, 11, example(), dict(FINAL, equipped=False), credit)
assert not profile.read(11).system("missions")["demo"]["equipped"]
assert not profile.read(22).claimed("missions", "demo")
"""
        subprocess.run([sys.executable, "-IB", "-c", script, str(Path(__file__).resolve().parent),
                        str(self.directory)], check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(raw, self.profile.path.read_bytes())

    def test_selection_and_replay_preserve_checkpoint_extensions(self):
        save_checkpoint(self.profile, 11, self.spec, dict(PARTIAL, room={"opened": True}), credit)
        with self.assertRaises(InvalidSave):
            set_reward_equipped(self.profile, 11, self.spec, True)
        save_checkpoint(self.profile, 11, self.spec, dict(step=1, line=1, position=[4, 5, 6]), credit)
        self.assertEqual(self.reopen().read(11).system("missions")["demo"]["room"], {"opened": True})
        save_checkpoint(self.profile, 11, self.spec, dict(FINAL, summary={"doors": 1}), credit)
        self.assertTrue(set_reward_equipped(self.profile, 11, self.spec, False))
        before = self.profile.path.read_bytes()
        self.assertFalse(set_reward_equipped(self.profile, 11, self.spec, False))
        self.assertFalse(save_checkpoint(self.profile, 11, self.spec, dict(FINAL, room={}), credit))
        with self.assertRaises(InvalidSave):
            set_reward_equipped(self.profile, 11, self.spec, 1)
        self.assertEqual(self.profile.path.read_bytes(), before)
        self.assertTrue(set_reward_equipped(self.profile, 11, self.spec, True))
        self.assertEqual(self.reopen().read(11).system("missions")["demo"], dict(FINAL, summary={"doors": 1}))

    def test_invalid_checkpoint_never_grants_credit(self):
        before = self.profile.path.read_bytes()
        bad = [FINAL, dict(FINAL, step=1, position=[1, 2, 3]), dict(PARTIAL, line=3),
               dict(PARTIAL, step=False), dict(PARTIAL, position=[9, 9, 9]),
               dict(PARTIAL, position=[1, 2, float("nan")]), {"step": 0, "line": 0}, {}]
        for record in bad:
            with self.subTest(record=record), self.assertRaises(InvalidSave):
                save_checkpoint(self.profile, 11, self.spec, record, credit)
        self.assertEqual(before, self.profile.path.read_bytes())
        save_checkpoint(self.profile, 11, self.spec, PARTIAL, credit)
        for field, value in (("target", 11), ("unlocked", 21), ("equipped", 1), ("line", 1)):
            with self.subTest(field=field), self.assertRaises(InvalidSave):
                save_checkpoint(self.profile, 11, self.spec, {**FINAL, field: value}, credit)
        self.profile.transact(11, set_flag)
        player = self.reopen().read(11)
        self.assertFalse(player.claimed("missions", "demo"))
        self.assertEqual(player.system("progress"), {})

    def test_explicit_import_of_validated_legacy_completion(self):
        old = FINAL.copy()
        del old["target"]
        with self.assertRaises(InvalidSave):
            save_checkpoint(self.profile, 11, self.spec, old, credit)
        with self.assertRaises(InvalidSave):
            save_checkpoint(self.profile, 11, self.spec, dict(old, step=1), credit, imported_claim=False)
        save_checkpoint(self.profile, 11, self.spec, old, credit, imported_claim=False)
        save_checkpoint(self.profile, 22, self.spec, old, credit, imported_claim=True)
        self.assertFalse(save_checkpoint(self.profile, 11, self.spec, old, credit, imported_claim=False))
        self.assertEqual(self.reopen().read(11).system("progress"), {"count": 1})
        self.assertEqual(self.reopen().read(22).system("progress"), {})
        self.assertTrue(self.reopen().read(22).claimed("missions", "demo"))
        self.assertNotIn("target", old)

    def test_checkpoint_and_receipt_roll_back_together(self):
        save_checkpoint(self.profile, 11, self.spec, PARTIAL, credit)
        before = self.profile.path.read_bytes()
        real = os.replace

        def fail_primary(src, dest):
            if Path(dest) == self.profile.path:
                raise OSError("primary replace failed")
            real(src, dest)

        with self.assertRaises(InvalidSave):
            save_checkpoint(self.profile, 11, self.spec, FINAL, lambda draft: False)
        with patch.object(os, "replace", side_effect=fail_primary), self.assertRaises(OSError):
            save_checkpoint(self.profile, 11, self.spec, FINAL, credit)
        self.assertEqual(before, self.profile.path.read_bytes())
        for profile in (self.profile, self.reopen()):
            player = profile.read(11)
            self.assertEqual(player.system("missions")["demo"], PARTIAL)
            self.assertFalse(player.claimed("missions", "demo"))
            self.assertEqual(player.system("progress"), {})
        self.assertTrue(save_checkpoint(self.profile, 11, self.spec, FINAL, credit))
        self.assertEqual(self.reopen().read(11).system("progress"), {"count": 1})


if __name__ == "__main__":
    unittest.main()
