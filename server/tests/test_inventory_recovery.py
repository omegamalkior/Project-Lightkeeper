"""Offline inventory checks using disposable two-role files and the shared writer. -G"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


class InventoryRecoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        script = Path(__file__).resolve().parents[1] / "equip_primary.py"
        spec = importlib.util.spec_from_file_location("inventory_command", script)
        self.cmd = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cmd)

    def seed(self, name):
        path = self.root / name
        data = {
            "avatars": {r: {"roleid": r, "showedSeasonID": int(r)} for r in ("11", "22")},
            "equipment_v1": {
                r: {"weapons": {"a": n, "b": n}, "primary": {"42": "a"}}
                for r, n in (("11", 101), ("22", 102))
            },
            "untouched": {"example": 7},
        }
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def run_command(self, path, *args):
        argv = ["equip_primary.py", str(path), *args]
        with patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
            self.cmd.main()

    def read_pair(self, path):
        db = self.cmd.open_inventory(path)
        self.assertEqual(db.data["untouched"], {"example": 7})
        for role, n in (("11", 101), ("22", 102)):
            bag = db.data["equipment_v1"][role]
            self.assertEqual(bag["weapons"], {"a": n, "b": n})
        return db.primary_weapon("11", 42), db.primary_weapon("22", 42)

    def test_partial_package_cannot_write(self):
        path = self.seed("partial.json")
        before = path.read_bytes()
        with patch.object(self.cmd, "__file__", str(self.root / "equip_primary.py")):
            with self.assertRaisesRegex(ValueError, "Incomplete progress package"):
                self.cmd.open_inventory(path)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_reject_mixed_progress_package(self):
        path = self.seed("mismatch.json")
        before = path.read_bytes()
        with patch.dict(sys.modules, {"progress": object()}):
            with self.assertRaisesRegex(ValueError, "different progress package"):
                self.cmd.open_inventory(path)
        self.assertEqual(path.read_bytes(), before)

    def test_reject_invalid_boundaries_and_lock_contention(self):
        path = self.seed("bounds.json")
        self.run_command(path, "11", "42", "b", "101", "--equip-owned")
        before = path.read_bytes()
        previous = Path(str(path) + ".previous").read_bytes()
        invalid_cases = (
            ("11", "42", "a", "102"),
            ("11", "42", "missing", "101", "--equip-owned"),
            ("11", "42", "c", "0"),
            ("11", "2147483648", "c", "101"),
        )
        for args in invalid_cases:
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exited:
                    self.run_command(path, *args)
                self.assertEqual(exited.exception.code, 2)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(Path(str(path) + ".previous").read_bytes(), previous)

        # Locked save refuses without modifying either generation; explicit retry succeeds after release.
        from progress import store
        with store.exclusive(path), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as exited:
                self.run_command(path, "11", "42", "a", "101", "--equip-owned")
            self.assertEqual(exited.exception.code, 2)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(Path(str(path) + ".previous").read_bytes(), previous)
        self.run_command(path, "11", "42", "a", "101", "--equip-owned")
        self.assertEqual(self.read_pair(path), (("a", 101), ("a", 102)))

    def test_swap_and_clear_in_either_order(self):
        for clear_first in (True, False):
            with self.subTest(clear_first=clear_first):
                path = self.seed(str(clear_first) + ".json")
                stale = self.cmd.open_inventory(path)
                from progress.game import GameProfile
                from progress.store import Conflict

                def clear():
                    other = self.cmd.open_inventory(path)
                    other.data["equipment_v1"]["22"]["primary"].clear()
                    other.save()

                def swap():
                    self.run_command(path, "11", "42", "b", "101", "--equip-owned")

                first, second = (clear, swap) if clear_first else (swap, clear)
                first()
                predecessor = path.read_bytes()
                second()
                active = path.read_bytes()
                previous = Path(str(path) + ".previous")
                self.assertEqual(previous.read_bytes(), predecessor)

                # Stale non-season edit must be rejected without touching active or predecessor.
                stale.data["avatars"]["22"]["guides"] = [55]
                with self.assertRaises(Conflict):
                    stale.save()
                self.run_command(path, "11", "42", "a", "101")
                self.assertEqual(self.read_pair(path), (("b", 101), None))
                destination = path.with_suffix(".recovered")
                GameProfile.recover_to(path, destination)
                expected = (("a", 101), None) if clear_first else (("b", 101), ("a", 102))
                self.assertEqual(self.read_pair(destination), expected)
                self.assertEqual(destination.read_bytes(), predecessor)
                self.assertEqual(path.read_bytes(), active)
                self.assertEqual(previous.read_bytes(), predecessor)

                # Pure monotonic season advance replays over newer progress without losing B or reviving role 22.
                stale.data["avatars"]["22"]["showedSeasonID"] = 55
                self.assertTrue(stale.save())
                self.assertEqual(self.read_pair(path), (("b", 101), None))
                reopened = self.cmd.open_inventory(path)
                self.assertEqual(reopened.avatars()["22"]["showedSeasonID"], 55)
                self.assertEqual(previous.read_bytes(), active)
