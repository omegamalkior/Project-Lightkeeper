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

    def test_two_file_isolation_malformed_types_and_sidecar_coexistence(self):
        first = self.seed("first.json")
        second = self.seed("second.json")
        original_path = list(sys.path)
        self.cmd.open_inventory(first).equip_primary("11", 42, "b")
        before_first = first.read_bytes()
        self.cmd.open_inventory(second).equip_primary("11", 42, "a")
        self.assertEqual(first.read_bytes(), before_first)
        self.assertEqual(self.cmd.open_inventory(first).primary_weapon("11", 42), ("b", 101))
        self.assertEqual(self.cmd.open_inventory(second).primary_weapon("11", 42), ("a", 101))
        self.assertEqual(sys.path, original_path)

        # Reject bool, float, negative, overflow, and blank copy IDs without altering either generation.
        invalid_path = self.root / "invalid_types.json"
        invalid_prev = self.root / "invalid_types.json.previous"
        invalid_prev.write_bytes(before_first)
        base = json.loads(before_first)
        for key, stored, req in (("bad", True, "1"), ("bad", 101.0, "101"), ("bad", -1, "-1"),
                                 ("bad", 2**31, str(2**31)), (" ", 101, "101")):
            base["equipment_v1"]["11"]["weapons"] = {"b": 101, key: stored}
            for flags in ((), ("--equip-owned",)):
                with self.subTest(key=key, stored=stored, flags=flags):
                    invalid_path.write_text(json.dumps(base), encoding="utf-8")
                    snap = (invalid_path.read_bytes(), invalid_prev.read_bytes())
                    with contextlib.redirect_stderr(io.StringIO()):
                        with self.assertRaises(SystemExit) as exited:
                            self.run_command(invalid_path, "11", "42", key, req, *flags)
                        self.assertEqual(exited.exception.code, 2)
                    self.assertEqual((invalid_path.read_bytes(), invalid_prev.read_bytes()), snap)

        # File-mode sidecar isolation (#37 c538965): lightkeeper-progress.json vs lightkeeper-progress.
        from progress import store
        from progress.game import GameProfile
        f_json = self.seed(store.FILENAME)
        f_noext = self.seed(Path(store.FILENAME).stem)
        gen_json, gen_noext = f_json.read_bytes(), f_noext.read_bytes()
        self.run_command(f_json, "11", "42", "b", "101", "--equip-owned")
        self.run_command(f_noext, "11", "42", "c", "105")
        out_json, out_noext = self.root / "rec_json.json", self.root / "rec_noext.json"
        GameProfile.recover_to(f_json, out_json)
        GameProfile.recover_to(f_noext, out_noext)
        self.assertEqual(out_json.read_bytes(), gen_json)
        self.assertEqual(out_noext.read_bytes(), gen_noext)
        self.assertEqual(self.cmd.open_inventory(f_json).primary_weapon("11", 42), ("b", 101))
        self.assertEqual(self.cmd.open_inventory(f_noext).primary_weapon("11", 42), ("c", 105))
