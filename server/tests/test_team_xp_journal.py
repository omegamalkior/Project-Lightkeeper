"""Role-specific XP checks for the shared progress journal, with synthetic data."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


def load_xp():
    source = Path(__file__).resolve().parents[1] / "team_xp.py"
    spec = importlib.util.spec_from_file_location("xp_journal_test", source)
    xp = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, DRGATE_TEAM_XP_PER_LEVEL="100", DRGATE_MISSION_XP="27"):
        spec.loader.exec_module(xp)
    return xp


class JournalTest(unittest.TestCase):
    def setUp(self):
        self.xp = load_xp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.costs = self.root / "synthetic-costs.json"
        self.costs.write_text("[20, 40]", encoding="utf-8")
        self.enterContext(patch.dict(os.environ, DRGATE_TEAM_XP_CURVE=str(self.costs)))
        self.key = "trial:one"
        self.event = "mission:" + self.key
        self.data = {
            "avatars": {r: {"roleid": r, "level": 7, "pub_info": {"teamLevel": 1, "tag": r}}
                        for r in ("a", "b")},
            "lightkeeper_progress": {
                "format": "lightkeeper-progress", "version": 1,
                "roles": {"a": {"receipts": {"missions": {self.key: True}}},
                          "b": {"receipts": {}}},
            },
        }

    def test_paid_import_survives_restart_and_amount_change(self):
        path = self.root / "profile.json"
        old = self.xp.commit(path, None, self.data)
        after = json.loads(self.xp.read(path))
        self.assertIs(self.xp.award(after, "a", self.event, 999), after)
        self.assertEqual(self.xp.read(path), old)
        other = self.xp.award(after, "b", self.event, 27)
        self.assertEqual(other["avatars"]["a"], after["avatars"]["a"])
        self.assertNotIn("a", other["team_progress"])
        self.assertEqual(other["team_progress"]["b"]["receipts"], {self.event: 27})
        self.assertIs(self.xp.award(other, "b", self.event, 999), other)

    def test_different_events_remain_independent(self):
        a = self.xp.award(self.data, "a", "daily:" + self.key, 2)
        b = self.xp.award(a, "a", "mission:trial:two", 3)
        self.assertEqual(b["team_progress"]["a"]["xp"], 5)
        self.assertIs(self.xp.award(b, "a", self.event, 27), b)
        self.assertNotIn("team_progress", self.data)

    def test_unreadable_receipt_is_not_an_unpaid_mission(self):
        journal = self.data["lightkeeper_progress"]
        for update in ({"version": 2}, {"version": True}, {"roles": {}}, {"roles": None},
                       {"roles": {"a": {"receipts": None}}},
                       {"roles": {"a": {"receipts": {"missions": []}}}},
                       {"roles": {"a": {"receipts": {"missions": {self.key: 1}}}}}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.xp.award(dict(self.data, lightkeeper_progress={**journal, **update}),
                              "a", self.event, 27)
        self.assertNotIn("team_progress", self.data)

    def test_credit_uses_the_first_curve_and_preserves_existing_receipts(self):
        # Only the callback contract is needed on the standalone XP branch.
        # The optional store owns validation, claim reservation and commit.
        systems = {"avatar": copy.deepcopy(self.data["avatars"]["b"]), "team": {"extra": 9}}
        draft = SimpleNamespace(system=systems.__getitem__)
        definition = SimpleNamespace(key=self.key)
        profile, record = object(), object()

        def save_checkpoint(p, role, mission, marker, credit, *, imported_claim):
            self.assertEqual((p, role, mission, marker), (profile, "b", definition, record))
            self.assertIs(imported_claim, False)
            return credit(draft)

        checkpoint = SimpleNamespace(save_checkpoint=save_checkpoint)
        with patch.dict(sys.modules, {"progress.checkpoint": checkpoint}):
            def pay():
                return self.xp.save_mission_with_xp(profile, "b", definition, record,
                                                  imported_claim=False)
            self.assertTrue(pay())
            info = systems["avatar"]["pub_info"]
            self.assertIs(type(info["lastOnline"]), int)
            self.assertEqual(info, {"teamLevel": 2, "tag": "b", "name": "", "region": 0,
                                    "lastOnline": info["lastOnline"]})
            self.assertEqual((systems["avatar"]["teamLevel"], systems["avatar"]["teamExp"]), (2, 7))
            self.assertEqual(systems["avatar"]["level"], 7)
            self.assertEqual(systems["team"], {"extra": 9, "xp_costs": [20, 40],
                                               "xp_per_level": 40, "xp": 7,
                                               "receipts": {self.event: 27}})
            prior = copy.deepcopy(systems)
            self.costs.unlink()
            self.assertTrue(pay())
            self.assertEqual(systems, prior)


if __name__ == "__main__":
    unittest.main()
