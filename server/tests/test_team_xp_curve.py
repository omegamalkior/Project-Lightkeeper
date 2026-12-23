"""Synthetic, role-scoped Team XP transitions and restart coverage."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


class TeamXPCurveTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.curve = self.root / "rates.json"
        self.curve.write_text("[10, 25, 5]", encoding="utf-8")
        self.enterContext(patch.dict(os.environ, DRGATE_TEAM_XP_CURVE=str(self.curve),
                                     DRGATE_TEAM_XP_PER_LEVEL="20", DRGATE_MISSION_XP="37"))
        server = Path(__file__).resolve().parents[1]
        self.enterContext(patch.object(sys, "path", [str(server), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        sys.modules.pop("team_xp", None)
        import team_xp
        self.api = team_xp
        self.initial = {"avatars": {"1": {"level": 7}, "2": {"level": 3}}}

    def test_exact_boundaries_and_overflow_at_last_level(self):
        data = self.initial
        for index, (award, level, xp, rate) in enumerate([
            (9, 1, 9, 10), (1, 2, 0, 25), (28, 3, 3, 5), (2, 4, 0, None), (7, 4, 7, None)
        ]):
            data = self.api.award(data, "1", str(index), award)
            self.assertEqual(data["avatars"]["1"]["pub_info"]["teamLevel"], level)
            team = data["team_progress"]["1"]
            self.assertEqual((team["xp"], team["xp_per_level"]), (xp, rate))
            self.assertIs(self.api.award(data, "1", str(index), award + 1), data)
        self.assertEqual(data["avatars"]["1"]["level"], 7)
        self.assertNotIn("team_progress", self.initial)
        self.assertNotIn("2", data["team_progress"])

    def test_existing_fixed_rate_and_new_curve_can_coexist(self):
        with patch.dict(os.environ, DRGATE_TEAM_XP_CURVE=""):
            data = self.api.award(self.initial, "1", "a", 15)
        data = self.api.award(data, "1", "b", 5)
        data = self.api.award(data, "2", "a", 15)
        fixed, curved = data["team_progress"]["1"], data["team_progress"]["2"]
        self.assertEqual((fixed["xp"], fixed["xp_per_level"]), (0, 20))
        self.assertNotIn("xp_costs", fixed)
        self.assertEqual((curved["xp"], curved["xp_per_level"]), (5, 25))
        self.curve.write_text("[100]", encoding="utf-8")
        data = self.api.award(data, "2", "b", 20)
        self.assertEqual(data["avatars"]["2"]["pub_info"]["teamLevel"], 3)
        self.assertEqual(data["team_progress"]["2"]["xp"], 0)

    def test_curve_and_receipt_survive_restart_without_original_file(self):
        save = self.root / "profile.json"
        save.write_text(json.dumps(self.initial), encoding="utf-8")
        # Run the producer in another process. The separate CLI only reads
        # the result, so its report cannot hide a missing write.
        write = [sys.executable, "-IB", "-c", """
import json, sys
sys.path.insert(0, sys.argv[1])
import team_xp
path = sys.argv[2]
raw = team_xp.read(path)
before = json.loads(raw)
after = team_xp.award(before, '1', 'mission:q', team_xp.MISSION_XP)
if after is not before:
    team_xp.commit(path, raw, after)
""", str(Path(self.api.__file__).parent), str(save)]
        subprocess.run(write, check=True)
        cmd = [sys.executable, "-IB", self.api.__file__, str(save)]
        first = subprocess.check_output(cmd, text=True)
        self.assertIn("Role 1: Team Level 3, XP 2/5, claims 1", first)
        snapshot = save.read_bytes()
        self.curve.unlink()
        with patch.dict(os.environ, DRGATE_TEAM_XP_CURVE="", DRGATE_MISSION_XP="900"):
            subprocess.run(write, check=True)
            second = subprocess.check_output(cmd, text=True)
            self.assertIn("Role 1: Team Level 3, XP 2/5, claims 1", second)
            self.assertEqual(snapshot, save.read_bytes())
            data = self.api.award(json.loads(snapshot), "1", "extra", 5)
            self.api.commit(save, snapshot, data)
            final = subprocess.check_output(cmd, text=True)
            self.assertIn("Role 1: Team Level 4, XP 2 (at cap), claims 2", final)

    def test_invalid_curve_or_incompatible_level_does_not_pay(self):
        for invalid in ([], [True], [0], [1, -2], [1.5], ["5"], None, {"1": 3}):
            with self.subTest(invalid=invalid):
                self.curve.write_text(json.dumps(invalid), encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.api.award(self.initial, "1", "a", 1)
        self.curve.write_text("[1]", encoding="utf-8")
        self.initial["avatars"]["1"]["pub_info"] = {"teamLevel": 3}
        with self.assertRaises(ValueError):
            self.api.award(self.initial, "1", "a", 1)
        self.assertNotIn("team_progress", self.initial)

    def test_failed_report_does_not_print_partial_results(self):
        with patch.dict(os.environ, DRGATE_TEAM_XP_CURVE=""):
            data = self.api.award(self.initial, "1", "first", 5)
        data["local_missions"] = {"1": {"q": dict(step=2, target=11, unlocked=12, equipped=True)}}
        save = self.root / "profile.json"
        snapshot = json.dumps(data).encode()
        save.write_bytes(snapshot)
        # Only the second, uninitialized role needs the invalid local file.
        self.curve.write_text("[0]", encoding="utf-8")
        cmd = [sys.executable, "-IB", self.api.__file__, str(save)]
        result = subprocess.run(cmd, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"XP cost", result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(save.read_bytes(), snapshot)

    def test_unverified_marker_cannot_pay(self):
        self.initial["local_missions"] = {
            "1": {"q": dict(step=1, target=11, unlocked=12, equipped=True)}}
        self.assertIs(self.api.settle(self.initial), self.initial)
        save = self.root / "profile.json"
        cmd = [sys.executable, "-IB", self.api.__file__, str(save), "--settle"]
        for extra, message in [({}, b"mission definition"),
                               ({"lightkeeper_progress": {}}, b"shared checkpoint")]:
            with self.subTest(extra=extra), patch.dict(os.environ, LIGHTKEEPER_HAVEN_TRIAL=""):
                snapshot = json.dumps({**self.initial, **extra}).encode()
                save.write_bytes(snapshot)
                result = subprocess.run(cmd, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(result.stdout, b"")
                self.assertEqual(save.read_bytes(), snapshot)

    def test_failed_write_then_stale_retry(self):
        save = self.root / "profile.json"
        snapshot = self.api.commit(save, None, self.initial)
        earned = self.api.award(self.initial, "1", "a", 10)
        with patch.object(self.api.os, "replace", side_effect=OSError("write refused")):
            with self.assertRaises(OSError):
                self.api.commit(save, snapshot, earned)
        self.assertEqual(save.read_bytes(), snapshot)
        saved = self.api.commit(save, snapshot, earned)
        with self.assertRaisesRegex(RuntimeError, "changed on disk"):
            self.api.commit(save, snapshot, self.initial)
        self.assertEqual(save.read_bytes(), saved)
