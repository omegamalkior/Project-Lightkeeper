"""Offline tests. Run with python -I server/tests/test_team_xp.py."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


class TeamXPTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "save.json"
        for name in ("gate.py", "mpack.py", "team_xp.py"):
            shutil.copyfile(Path(__file__).resolve().parents[1] / name, self.root / name)
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(self.path), DRGATE_SPACENO="0",
                                     DRGATE_TEAM_XP_CURVE="",
                                     DRGATE_TEAM_XP_PER_LEVEL="100", DRGATE_MISSION_XP="100"))
        self.enterContext(patch.object(sys, "path", [str(self.root), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        for name in ("gate", "mpack", "team_xp"):
            sys.modules.pop(name, None)
        import gate
        self.gate = gate
        self.db = gate.DB
        self.db.add_avatar({"roleid": "1", "name": "A", "level": 7,
                            "pub_info": {"teamLevel": 4, "name": "A"}})
        self.db.add_avatar({"roleid": "2", "name": "B", "level": 3})

    def test_boundary_carry_and_restart(self):
        self.assertTrue(self.db.award_team_xp(1, "first", 99))
        self.assertEqual(self.db.avatars()["1"]["pub_info"]["teamLevel"], 4)
        self.assertTrue(self.db.award_team_xp(1, "second", 1))
        self.assertTrue(self.db.award_team_xp(1, "third", 217))
        db = self.gate.GateDb(self.path)
        before = self.path.read_bytes()
        self.assertFalse(db.award_team_xp("1", "first", 500))
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(db.data["team_progress"]["1"]["xp"], 17)
        self.assertEqual(db.avatars()["1"]["pub_info"]["teamLevel"], 7)
        self.assertEqual(db.avatars()["2"]["pub_info"]["teamLevel"], 1)
        self.assertTrue(db.award_team_xp("2", "first", 100))
        self.assertEqual(db.avatars()["2"]["pub_info"]["teamLevel"], 2)
        self.assertEqual(db.avatars()["2"]["level"], 3)
        self.assertEqual(db.avatars()["1"]["pub_info"]["teamLevel"], 7)

    def test_mission_checkpoint_and_roster(self):
        self.db.data["local_missions"] = {"1": {"demo": {"step": 1}}}
        self.db.save()
        self.assertNotIn("team_progress", self.db.data)
        self.db.data["local_missions"]["1"]["demo"].update(
            step=2, target=10, unlocked=20, equipped=True)
        self.db.save()
        self.db.data["local_missions"]["1"]["demo"]["equipped"] = False
        self.db.save()
        self.gate.DB = self.gate.GateDb(self.path)
        calls = {}

        class Observer:
            def entity_call(self, name, *args):
                calls[name] = args

        self.gate.GateSession.login_reply(Observer())
        roster = calls["GameDBAvatarsRet"][0]
        self.assertEqual(roster["1"]["pub_info"]["teamLevel"], 5)
        self.assertEqual(roster["1"]["level"], 7)
        self.assertEqual(roster["2"]["pub_info"]["teamLevel"], 1)
        self.assertNotIn("receipts", json.dumps(roster))
        self.assertEqual(self.gate.DB.data["team_progress"]["1"]["receipts"], {"mission:demo": 100})

    def test_existing_mission_in_fresh_processes(self):
        data = self.db.data
        data["local_missions"] = {"2": {"demo": dict(step=2, target=10, unlocked=20, equipped=False)}}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        cmd = [sys.executable, "-IB", str(self.root / "team_xp.py"), str(self.path)]
        self.assertIn(b"claims 0", subprocess.check_output(cmd))
        first = subprocess.check_output(cmd + ["--settle"])
        snapshot = self.path.read_bytes()
        self.assertIn(b"Role 2: Team Level 2, XP 0/100, claims 1", first)
        self.assertEqual(first, subprocess.check_output(cmd + ["--settle"]))
        self.assertEqual(snapshot, self.path.read_bytes())

    def test_write_failure_then_retry(self):
        before = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("simulated write failure")):
            with self.assertRaises(OSError):
                self.db.award_team_xp(1, "first", 100)
        self.assertEqual(before, self.path.read_bytes())
        self.assertNotIn("team_progress", self.db.data)
        self.assertTrue(self.db.award_team_xp(1, "first", 100))
        self.assertEqual(self.db.avatars()["1"]["pub_info"]["teamLevel"], 5)

    def test_stale_writer(self):
        other = self.gate.GateDb(self.path)
        self.db.award_team_xp(1, "first", 100)
        with self.assertRaises(RuntimeError):
            other.award_team_xp(1, "first", 100)
        with self.assertRaises(RuntimeError):
            other.save()
        fresh = self.gate.GateDb(self.path)
        self.assertFalse(fresh.award_team_xp(1, "first", 100))
        self.assertEqual(fresh.avatars()["1"]["pub_info"]["teamLevel"], 5)

    def test_invalid(self):
        before = self.path.read_bytes()
        for amount in (0, -1, True, 1.5, "10"):
            with self.assertRaises(ValueError):
                self.db.award_team_xp(1, "test", amount)
        with self.assertRaises(KeyError):
            self.db.award_team_xp(3, "test", 1)
        with self.assertRaises(ValueError):
            self.db.award_team_xp(1, " ", 1)
        self.assertEqual(before, self.path.read_bytes())

    def test_new_rate_does_not_reprice_saved_xp(self):
        self.db.award_team_xp(1, "one", 75)
        with patch.object(self.gate.team_xp, "XP_PER_LEVEL", 50):
            fresh = self.gate.GateDb(self.path)
            fresh.award_team_xp(1, "two", 30)
            fresh.award_team_xp(2, "one", 105)
        self.assertEqual(fresh.avatars()["1"]["pub_info"]["teamLevel"], 5)
        self.assertEqual(fresh.avatars()["2"]["pub_info"]["teamLevel"], 3)
        for role in ("1", "2"):
            self.assertEqual(fresh.data["team_progress"][role]["xp"], 5)

    def test_failure_during_mission_save(self):
        self.db.data["local_missions"] = {"1": {"demo": {"step": 1}}}
        self.db.save()
        self.db.data["local_missions"]["1"]["demo"].update(
            step=2, target=10, unlocked=20, equipped=True)
        with patch.object(os, "replace", side_effect=OSError("simulated failure")):
            with self.assertRaises(OSError):
                self.db.save()
        fresh = self.gate.GateDb(self.path)
        self.assertEqual(fresh.data["local_missions"]["1"]["demo"], {"step": 1})
        self.assertNotIn("team_progress", fresh.data)
        self.assertNotIn("team_progress", self.db.data)
        self.db.save()
        self.assertEqual(self.gate.GateDb(self.path).avatars()["1"]["pub_info"]["teamLevel"], 5)


if __name__ == "__main__":
    unittest.main()
