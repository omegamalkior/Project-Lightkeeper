"""Check the offline save across independent Python processes and reward retries."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class TeamXPRestartTest(unittest.TestCase):
    def test_restart_keeps_remainder_and_claims_per_role(self):
        with tempfile.TemporaryDirectory() as folder:
            save = Path(folder) / "trial.json"
            script = Path(__file__).resolve().parents[1] / "team_xp.py"
            cmd = [sys.executable, "-IB", str(script), str(save)]
            # Both roles use the same mission ID. The second has not finished.
            completed = dict(step=2, target=10, unlocked=20, equipped=False)
            save.write_text(json.dumps({
                "avatars": {"1": {"level": 7}, "2": {"level": 3}},
                "local_missions": {"1": {"trial": completed}, "2": {"trial": {"step": 1}}},
            }), encoding="utf-8")

            def relaunch(*args, reward, rate):
                env = dict(os.environ, DRGATE_TEAM_XP_CURVE="", DRGATE_MISSION_XP=str(reward),
                           DRGATE_TEAM_XP_PER_LEVEL=str(rate))
                return subprocess.check_output([*cmd, *args], env=env, text=True)

            report = relaunch("--settle", reward=137, rate=100)
            self.assertIn("Role 1: Team Level 2, XP 37/100, claims 1", report)
            self.assertIn("Role 2: Team Level 1, XP 0/100, claims 0", report)
            after = save.read_bytes()
            self.assertEqual(relaunch(reward=137, rate=100), report)
            self.assertEqual(relaunch("--settle", reward=137, rate=100), report)
            self.assertEqual(save.read_bytes(), after)

            # Another role earns the same mission after the defaults change.
            # The first role must keep the old balance, receipt and exchange rate.
            data = json.loads(after)
            data["local_missions"]["1"]["trial"]["equipped"] = True
            data["local_missions"]["2"]["trial"] = completed
            save.write_text(json.dumps(data), encoding="utf-8")
            report = relaunch("--settle", reward=55, rate=50)
            self.assertIn("Role 1: Team Level 2, XP 37/100, claims 1", report)
            self.assertIn("Role 2: Team Level 2, XP 5/50, claims 1", report)
            latest = save.read_bytes()
            self.assertEqual(relaunch("--settle", reward=999, rate=1), report)
            self.assertEqual(save.read_bytes(), latest)
            data = json.loads(latest)
            for role, reward, level in (("1", 137, 7), ("2", 55, 3)):
                self.assertEqual(data["team_progress"][role]["receipts"], {"mission:trial": reward})
                self.assertEqual(data["avatars"][role]["pub_info"]["teamLevel"], 2)
                self.assertEqual(data["avatars"][role]["level"], level)
