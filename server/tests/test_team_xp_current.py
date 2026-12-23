"""Compare optional mission credit with the current offline reward reader and writer."""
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


def load(name):
    path = Path(__file__).resolve().parents[1] / (name + ".py")
    spec = importlib.util.spec_from_file_location("local_" + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def actor(role, level=2, remainder=7):
    return {"roleid": role, "level": 7, "name": "test", "region": 17,
            "showedSeasonID": 6, "role": "trial", "guides": [3], "collected": [5],
            "teamLevel": level, "teamExp": remainder,
            "pub_info": {"teamLevel": level, "name": "label", "region": 9, "lastOnline": 12}}


class CurrentTeamXP(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.curve = self.root / "costs.json"
        self.curve.write_text("[20,40,60]", encoding="utf-8")
        self.enterContext(patch.dict(os.environ, DRGATE_TEAM_XP_CURVE=str(self.curve),
                                     DRGATE_MISSION_XP="33", DRGATE_TEAM_XP_PER_LEVEL="100"))
        self.xp = load("team_xp")
        self.tables = {
            "RoleTeamLevelData": {str(i): {"exp": cost, "rewardLevel": i * 2}
                                  for i, cost in enumerate((20, 40, 60, 0), 1)},
            "ItemTypeData": {"1": {"itemClass": "teamLevelExp"}},
            "ItemData": {"123": {"itemType": 1}},
        }
        self.saves = []
        self.reader = SimpleNamespace(game_table=lambda name: self.tables.get(name, {}),
                                      DB=SimpleNamespace(save=lambda: self.saves.append(True)))
        with patch.dict(sys.modules, {"gate": self.reader, "combat": SimpleNamespace()}):
            self.rewards = load("rewards")
        self.start = {"avatars": {"11": actor("11"), "22": actor("22", 1, 13)}}

    def provider(self, data):
        sink = SimpleNamespace(avatar=data["avatars"]["11"], avatar_id=11,
                               combat=SimpleNamespace(props=lambda: {}),
                               set_props=lambda *_: None, entity_call=lambda *_, **__: None)
        self.reader.DB.data = data
        return self.rewards.Rewards(sink)

    def native_award(self, data, amount):
        self.provider(data).give(test={(123, None): amount})

    def projection(self, data):
        saved = json.loads(json.dumps(data))
        props = self.provider(saved).props({"Backpack_weaponData": {}, "Role_roleData": {}})
        return tuple(props[key] for key in ("TeamLevel_level", "TeamLevel_exp",
                                             "TeamLevel_openLevel", "Reward_rewardLevel"))

    def test_same_credit_matches_current_reward_projection(self):
        self.curve.unlink()  # Must use the same table as the current reader.
        for amount in (1, 32, 33, 74, 93, 106):
            with self.subTest(amount=amount):
                control = copy.deepcopy(self.start)
                self.native_award(control, amount)
                actual = self.xp.award(self.start, "11", "mission:a", amount,
                                       levels=self.rewards.team_levels())
                self.assertEqual(self.projection(actual), self.projection(control))
                self.assertEqual(actual["avatars"]["11"]["pub_info"],
                                 control["avatars"]["11"]["pub_info"])
                self.assertEqual(actual["avatars"]["22"], self.start["avatars"]["22"])
                for key in ("level", "showedSeasonID", "role", "guides", "collected"):
                    self.assertEqual(actual["avatars"]["11"][key], self.start["avatars"]["11"][key])
                self.assertIs(self.xp.award(actual, "11", "mission:a", amount + 7), actual)
        self.assertEqual(len(self.saves), 6)

    def test_current_credit_between_two_mission_claims(self):
        data = self.xp.award(self.start, "11", "mission:a", 10)
        self.native_award(data, 23)
        self.assertEqual(self.projection(data), (3, 0, 4, 6))
        self.assertIs(self.xp.award(data, "11", "mission:a", 100), data)
        self.curve.unlink()
        final = self.xp.award(json.loads(json.dumps(data)), "11", "mission:b", 9)
        self.assertEqual(self.projection(final), (3, 9, 4, 6))
        team = final["team_progress"]["11"]
        self.assertEqual((team["xp"], team["xp_per_level"]), (9, 60))
        self.assertEqual(team["receipts"], {"mission:a": 10, "mission:b": 9})

    def test_mission_callback_updates_the_existing_avatar(self):
        self.curve.unlink()
        avatar = self.start["avatars"]["11"]
        team = {}
        draft = SimpleNamespace(system={"team": team, "avatar": avatar}.__getitem__)
        checkpoint = SimpleNamespace(save_checkpoint=lambda p, r, m, s, fn, **kw: fn(draft))
        with patch.dict(sys.modules, {"progress.checkpoint": checkpoint}):
            self.assertTrue(self.xp.save_mission_with_xp(None, "11", SimpleNamespace(key="a"), {},
                                                         levels=self.rewards.team_levels()))
        self.assertEqual(self.projection(self.start), (3, 0, 4, 6))
        self.assertEqual((team["xp"], team["xp_per_level"]), (0, 60))

    def test_missing_public_fields_are_completed_without_overwriting_existing_values(self):
        avatar = self.start["avatars"]["11"]
        avatar.pop("pub_info")
        data = self.xp.award(self.start, "11", "daily:a", 33)
        info = data["avatars"]["11"]["pub_info"]
        self.assertEqual(info["teamLevel"], 3)
        self.assertEqual(info["name"], "test")
        self.assertEqual(info["region"], 17)
        self.assertIs(type(info["lastOnline"]), int)
        self.assertNotIn("pub_info", avatar)

    def test_preserve_existing_last_online_if_public_row_is_absent(self):
        avatar = self.start["avatars"]["11"]
        del avatar["pub_info"]
        avatar["lastOnline"] = 1234
        updated = self.xp.award(self.start, "11", "one", 1)
        self.assertEqual(updated["avatars"]["11"]["pub_info"]["lastOnline"], 1234)

    def test_wrong_role_cannot_consume_another_characters_credit(self):
        avatar = self.start["avatars"]["22"]
        team = {}
        draft = SimpleNamespace(system={"team": team, "avatar": avatar}.__getitem__)
        checkpoint = SimpleNamespace(save_checkpoint=lambda p, r, m, s, fn, **kw: fn(draft))
        before = copy.deepcopy(self.start)
        with patch.dict(sys.modules, {"progress.checkpoint": checkpoint}), self.assertRaises(ValueError):
            self.xp.save_mission_with_xp(None, "11", SimpleNamespace(key="a"), {})
        self.assertEqual(team, {})
        self.assertEqual(self.start, before)
        with self.assertRaises(ValueError):
            self.xp.award({"avatars": {"11": avatar}}, "11", "one", 1)

    def test_conflicting_paid_level_cannot_be_reset_on_next_credit(self):
        paid = self.xp.award(self.start, "11", "first", 33)
        paid["avatars"]["11"]["teamLevel"] = 2
        before = copy.deepcopy(paid)
        self.assertIs(self.xp.award(paid, "11", "first", 200), paid)
        with self.assertRaises(ValueError):
            self.xp.award(paid, "11", "second", 1)
        self.assertEqual(paid, before)

    def test_only_an_initial_default_roster_level_can_lag_before_first_credit(self):
        info = self.start["avatars"]["11"]["pub_info"]
        info["teamLevel"] = 1
        updated = self.xp.award(self.start, "11", "first", 33)
        self.assertEqual(self.projection(updated), (3, 0, 4, 6))
        for level in (True, 3):
            info["teamLevel"] = level
            with self.subTest(level=level), self.assertRaises(ValueError):
                self.xp.award(self.start, "11", "first", 33)
        self.assertNotIn("team_progress", self.start)

    def test_current_table_and_legacy_balance_survive_reopen(self):
        self.curve.unlink()
        avatar = self.start["avatars"]["11"]
        del avatar["teamLevel"], avatar["teamExp"]
        self.start["team_progress"] = {"11": {"xp": 7, "receipts": {"old": 1}}}
        data = self.xp.award(self.start, "11", "one", 33, levels=self.rewards.team_levels())
        self.assertEqual(self.projection(data), (3, 0, 4, 6))
        self.assertEqual(data["team_progress"]["11"]["xp_costs"], [20, 40, 60])
        other = self.xp.award(json.loads(json.dumps(data)), "11", "two", 60, levels={})
        self.assertEqual(self.projection(other), (4, 0, 4, 8))
        self.assertEqual(other["team_progress"]["11"]["receipts"], {"old": 1, "one": 33, "two": 60})

    def test_partial_conflict_or_incomplete_table_cannot_publish(self):
        for table in ({}, {1: {}}, {1: {"exp": 10}, 3: {}}, {1: {}, 2: {}},
                      {1: {"exp": 0}, 2: {}}, {True: {"exp": 10}, 2: {}}):
            with self.subTest(table=table), self.assertRaises(ValueError):
                self.xp.award(self.start, "11", "one", 33, levels=table)
        self.assertNotIn("team_progress", self.start)
        self.start["team_progress"] = {"11": {"xp": 12, "receipts": {}}}
        del self.start["avatars"]["11"]["teamLevel"]
        before = copy.deepcopy(self.start)
        with self.assertRaises(ValueError):
            self.xp.award(self.start, "11", "one", 33)
        self.assertEqual(self.start, before)

    def test_native_cap_without_a_saved_curve_requires_current_totals(self):
        avatar = self.start["avatars"]["11"] = actor("11", 4, 81)
        self.start["team_progress"] = {
            "11": {"xp_per_level": None, "xp": 81, "receipts": {"original": 8}}}
        control = copy.deepcopy(self.start)
        self.native_award(control, 33)
        paid = self.xp.award(self.start, "11", "next", 33, levels=self.rewards.team_levels())
        self.assertEqual(self.projection(paid), self.projection(control))
        self.assertEqual(self.projection(paid), (4, 114, 4, 8))
        self.assertEqual(paid["team_progress"]["11"], {
            "xp_per_level": None, "xp": 114, "receipts": {"original": 8, "next": 33}})
        self.assertIs(self.xp.award(paid, "11", "next", 999), paid)
        for field in ("teamLevel", "teamExp"):
            value = avatar.pop(field)
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.xp.award(self.start, "11", "next", 33)
            avatar[field] = value


if __name__ == "__main__":
    unittest.main()
