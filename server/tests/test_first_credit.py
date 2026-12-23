"""First credit uses a real price transition and remembers it across reopens."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]):
    from progress import InvalidSave
    from progress.game import CharacterStore


class FirstCreditTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        for key in ("DRGATE_TEAM_XP_CURVE", "DRGATE_TEAM_XP_PER_LEVEL"):
            os.environ.pop(key, None)
        os.environ["DRGATE_MISSION_XP"] = "10"
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "synthetic.json"
        self.rows = {i: {"exp": cost} for i, cost in enumerate((7, 13, 29, 0), 1)}
        self.provider = Mock(return_value=self.rows)
        self.file.write_text(json.dumps({"avatars": {
            role: {"roleid": role, "teamLevel": 2, "teamExp": 3, "pub_info": {"teamLevel": 2}}
            for role in ("11", "22")}}), encoding="utf-8")
        self.step = SimpleNamespace(key="first", steps=("a",), conversations=((),),
                                    points=(SimpleNamespace(xyz=(1, 2, 3), radius=.1),),
                                    reward=62, target=57)
        self.record = dict(step=1, position=[1, 2, 3], equipped=True, unlocked=62, target=57)

    def reopen(self):
        return CharacterStore(self.file, native_levels=self.provider)

    def balance(self, role="11"):
        avatar = self.reopen().avatars()[role]
        self.assertEqual(avatar["pub_info"]["teamLevel"], avatar["teamLevel"])
        return avatar["teamLevel"], avatar["teamExp"]

    def test_first_credit_then_replay_and_cap_do_not_reprice(self):
        self.assertTrue(self.reopen().award_team_xp("11", "first", 10))
        self.assertEqual(self.balance(), (3, 0))
        self.provider.assert_called_once_with()
        self.provider.side_effect = AssertionError("saved costs must win")
        before = self.file.read_bytes()
        self.assertFalse(self.reopen().award_team_xp("11", "first", 999))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertTrue(self.reopen().award_team_xp("11", "next", 31))
        self.assertEqual(self.balance(), (4, 2))
        self.assertEqual(self.balance("22"), (2, 3))

    def test_paid_import_and_real_completion_have_different_first_credits(self):
        self.assertTrue(self.reopen().save_mission("11", self.step, self.record, imported_claim=True))
        self.assertFalse(self.reopen().award_team_xp("11", "mission:first", 10))
        self.provider.assert_not_called()
        self.assertTrue(self.reopen().save_mission("22", self.step, self.record))
        self.assertEqual(self.balance("11"), (2, 3))
        self.assertEqual(self.balance("22"), (3, 0))
        self.assertFalse(self.reopen().save_mission("22", self.step, self.record))
        self.provider.assert_called_once_with()

    def test_invalid_prices_are_retryable_without_writing(self):
        before = self.file.read_bytes()
        for rows in ({}, {1: {}, 3: {}}, {1: {"exp": 7}, 2: None, 3: {}},
                     dict(self.rows, extra={}), {1: {"exp": True}, 2: {}},
                     {1: {"exp": 7}, 2: {"exp": 1 << 31}, 3: {}}):
            with self.subTest(rows=rows):
                self.provider.return_value = rows
                with self.assertRaises(InvalidSave):
                    self.reopen().award_team_xp("11", "retry", 10)
                self.assertEqual(self.file.read_bytes(), before)
        self.provider.return_value = self.rows
        self.assertTrue(self.reopen().award_team_xp("11", "retry", 10))
        self.assertEqual(self.balance(), (3, 0))

    def test_explicit_curves_and_fixed_rates_keep_precedence(self):
        self.provider.side_effect = AssertionError("explicit price must win")
        os.environ["DRGATE_TEAM_XP_PER_LEVEL"] = "100"
        self.assertTrue(self.reopen().award_team_xp("11", "first", 10))
        self.assertEqual(self.balance(), (2, 13))
        curve = self.file.with_name("curve.json")
        curve.write_text("[7, 9, 29]", encoding="utf-8")
        os.environ["DRGATE_TEAM_XP_CURVE"] = str(curve)
        self.assertTrue(self.reopen().save_mission("22", self.step, self.record))
        self.assertEqual(self.balance("22"), (3, 4))
        self.provider.assert_not_called()
