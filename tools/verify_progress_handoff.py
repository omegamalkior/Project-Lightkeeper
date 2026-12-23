"""Compare the optional profile writer to the Haven adapter using only toy data.

Pass the server folder of a separate checkout with the progress package.
With --xp, also exercise a first credit, interrupted write and cold reopen.
No existing profile is used.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import haven_state


class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(tmp)
        self.store = Profile(self.folder)
        self.store.register("trial")
        self.definition = Obj(key="demo", steps=("begin", "end"), conversations=((), ()),
                              reward=20, target=30,
                              points=(Obj(xyz=(1, 2, 3), radius=1), Obj(xyz=(5, 6, 7), radius=1)))
        self.old = dict(step=2, position=[5, 6, 7], unlocked=20, equipped=True)
        self.awards = 0

    def credit(self, draft):
        self.awards += 1
        draft.system("rewards")["earned"] = True
        return True

    def transfer(self, previous_claim):
        record = haven_state.checkpoint(self.definition, self.old)
        save_checkpoint(self.store, "trial", self.definition, record, self.credit,
                        imported_claim=previous_claim)
        # Importing the same checkpoint after a process reopens the profile
        # must not repeat the callback or mutate the old save.
        reopened = Profile(self.folder)
        save_checkpoint(reopened, "trial", self.definition, record, self.credit,
                        imported_claim=previous_claim)
        self.assertNotIn("target", self.old)

    def test_paid_legacy_record_does_not_issue_another_reward(self):
        self.transfer(True)
        self.assertEqual(self.awards, 0)

    def test_unpaid_legacy_record_earns_once(self):
        self.transfer(False)
        self.assertEqual(self.awards, 1)

    def test_bad_imports_rejected_by_both_checks(self):
        for change in ({"step": 1}, {"target": 99}, {"position": [0, 0, 0]},
                       {"unlocked": 20.0}, {"equipped": 1}, {"line": 1}):
            with self.subTest(change=change):
                record = {**self.old, **change}
                with self.assertRaises(ValueError):
                    haven_state.checkpoint(self.definition, record)
                with self.assertRaises(ValueError):
                    save_checkpoint(self.store, "trial", self.definition, record, self.credit,
                                    imported_claim=False)
        self.assertEqual(self.awards, 0)


class CombinedTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = folder / "toy.json"
        self.mission = Obj(key="demo", steps=("one",), conversations=((),), reward=20,
                           target=30, points=(Obj(xyz=(5, 6, 7), radius=1),))
        self.done = dict(step=1, position=[5, 6, 7], unlocked=20, target=30, equipped=False)
        self.avatar = dict(roleid="11", role="h17", teamLevel=3, teamExp=88, name="fixture",
                           lastOnline=7, region=4, questsDone={"42": True})
        self.seed = dict(avatars={"11": self.avatar, "22": {"roleid": "22"}},
                         equipment_v1={"11": {"weapons": {"mine": 55}, "primary": {"17": "mine"}}})
        self.path.write_text(json.dumps(self.seed), encoding="utf-8")
        self.db = CharacterStore(self.path)

    def complete(self):
        return haven_state.save_mission(self.db.profile, 11, self.mission, self.done)

    def test_interrupted_primary_write_does_not_pay_or_consume_the_claim(self):
        original = os.replace
        before = self.path.read_bytes()

        def fail_primary(src, dst):
            if Path(dst).resolve() == self.path.resolve():
                raise OSError("test interruption")
            return original(src, dst)

        with patch.object(os, "replace", fail_primary), self.assertRaisesRegex(OSError, "interruption"):
            self.complete()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.db.data, self.seed)
        self.assertEqual(CharacterStore(self.path).data, self.seed)
        self.complete()
        self.assertEqual(self.db.data["team_progress"]["11"]["receipts"], {"mission:demo": 27})

    def test_credit_survives_an_independent_interpreter_and_a_retry(self):
        self.complete()
        content = self.path.read_bytes()
        # Pass only our temporary file and the reviewed package location.
        code = """
from progress.game import CharacterStore
import json
db = CharacterStore(sys.argv[2])
print(json.dumps([db.data, db.primary_weapon("11", 17)]))
"""
        completed = subprocess.run(
            [sys.executable, "-IB", "-c", "import sys; sys.path.insert(0, sys.argv[1])\n" + code,
             str(directory), str(self.path)], capture_output=True, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data, primary = json.loads(completed.stdout)
        self.assertEqual(primary, ["mine", 55])
        avatar, team = data["avatars"]["11"], data["team_progress"]["11"]
        self.assertEqual((avatar["teamLevel"], avatar["teamExp"]), (4, 15))
        self.assertEqual((avatar["pub_info"]["teamLevel"], team["xp"]), (4, 15))
        self.assertEqual(avatar["questsDone"], self.avatar["questsDone"])
        self.assertEqual(data["avatars"]["22"], self.seed["avatars"]["22"])
        self.assertEqual(team["receipts"], {"mission:demo": 27})
        self.db = CharacterStore(self.path)
        self.complete()
        self.assertEqual(self.path.read_bytes(), content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", type=Path)
    parser.add_argument("--xp", type=Path, help="team XP checkout's server folder")
    args = parser.parse_args()
    directory = args.server.resolve()
    if not (directory / "progress/checkpoint.py").is_file():
        parser.error("Expected the server directory of the progress checkout")
    sys.path.insert(0, str(directory))
    from progress import Profile
    from progress.checkpoint import save_checkpoint
    suites = [unittest.defaultTestLoader.loadTestsFromTestCase(HandoffTests)]
    if args.xp:
        xp = args.xp.resolve()
        if not (xp / "team_xp.py").is_file() or not (directory / "progress/game.py").is_file():
            parser.error("Expected the team XP and game profile modules")
        sys.path.insert(0, str(xp))
        from progress.game import CharacterStore
        with patch.dict(os.environ, DRGATE_TEAM_XP_PER_LEVEL="100", DRGATE_MISSION_XP="27"):
            import team_xp
        if Path(team_xp.__file__).resolve() != xp / "team_xp.py":
            parser.error("Unexpected team XP module")
        suites.append(unittest.defaultTestLoader.loadTestsFromTestCase(CombinedTests))
    with patch.dict(os.environ, DRGATE_TEAM_XP_CURVE=""):
        outcome = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(suites))
    raise SystemExit(0 if outcome.wasSuccessful() else 1)
