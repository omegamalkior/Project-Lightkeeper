"""Direct reward rollback, dead level-up rollback, and malformed XP table guards. -G"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from _gate_fixture import forget_server_modules, wire_free_session

SERVER = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SERVER), *sys.path]):
    from progress import InvalidSave
    from progress.game import CharacterStore


class _Store:
    """The real store of a fresh gate module, with a count of its writes and a switch that makes them fail."""
    def __init__(self, db):
        self.db = db
        self.roles = db.avatars()
        self.writes = 0
        self.interrupt = False
        self._write = db.write
        db.write = self.write

    def write(self):
        if self.interrupt:
            raise OSError("synthetic save failure")
        self.writes += 1
        return self._write()


class TeamXpStabilityTest(unittest.TestCase):
    def _setup_world(self):
        tables = {
            "RoleTeamLevelData": {
                "1": {"exp": 10, "rewardLevel": 1, "baseHp": 73, "baseShield": 17},
                "2": {"exp": 20, "rewardLevel": 2, "baseHp": 97, "baseShield": 23},
                "3": {"exp": 0, "rewardLevel": 3, "baseHp": 120, "baseShield": 30},
            },
            "ItemTypeData": {"1": {"itemClass": "teamLevelExp"}, "2": {"itemClass": "currency"}},
            "ItemClassData": {"currency": {"bagType": 20}},
            "ItemData": {
                "123": {"itemType": 1},
                "13": {"itemType": 2, "possessItemLimit": 99},
            },
            "RewardDetail": {
                "direct_xp": {
                    "xp": {"dropID": "123", "dropWeight": 10},
                    "mat": {"dropID": "13", "dropWeight": 2},
                },
                "zero_xp": {"xp": {"dropID": "123", "dropWeight": 0}},
            },
            "RewardControlData": {"5": {"direct_xp": {"limit": 1, "refreshType": 0}}},
        }
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(root / "gate_db.json")))
        self.enterContext(patch.object(sys, "path", [str(SERVER), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        forget_server_modules()
        import gate  # first: the other server modules import one another through it
        import combat as combat_mod
        import rewards as rewards_mod
        self.enterContext(patch.object(gate, "LOGF", lambda *a: None))
        self.enterContext(patch.object(gate, "game_table", side_effect=lambda key: tables.get(key, {})))
        gate.DB.add_avatar({"roleid": "1001", "teamLevel": 1, "teamExp": 0, "pub_info": {"teamLevel": 1}, "items": {"13": 1}})
        gate.DB.add_avatar({"roleid": "1002", "teamLevel": 1, "teamExp": 4, "pub_info": {"teamLevel": 1}})
        store = _Store(gate.DB)
        # A real session: upstream's give() and team_xp() read the season stage and tell several parts of a new level.
        actor = wire_free_session(gate, store.roles["1001"], b"A")
        actor.arrived, actor.dungeon, actor.spaceno = True, None, 1
        actor.entity_call, actor.set_props, actor.set_attr, actor.log = Mock(), Mock(), Mock(), Mock()
        fight = actor.combat
        fight.props()
        rew = actor.rewards
        actor.weapons = rew.props({"Role_roleData": {}, "Backpack_weaponData": {}})["Backpack_weaponData"]
        store.writes = 0
        actor.set_props.reset_mock()
        actor.set_attr.reset_mock()
        actor.entity_call.reset_mock()
        return store, combat_mod, rewards_mod, actor, fight, rew

    def test_give_rolls_back_xp_items_limits_and_dead_level_refresh_on_save_failure(self):
        store, combat_mod, _, actor, fight, rew = self._setup_world()
        self.assertEqual(fight.full, {"hp": 73.0, "shield": 17.0})
        fight.bullets[1] = (None, 1e6, 1)  # upstream's bullet: who shot, the damage, the skill
        fight.hit(1)
        self.assertTrue(fight.dead)
        actor.set_props.reset_mock()
        actor.set_attr.reset_mock()
        actor.entity_call.reset_mock()

        before_roles = json.dumps(store.roles, sort_keys=True)
        before_bags = json.dumps(rew.bags, sort_keys=True)
        store.interrupt = True
        with self.assertRaisesRegex(OSError, "synthetic save failure"):
            rew.give("direct_xp")
        self.assertEqual(json.dumps(store.roles, sort_keys=True), before_roles)
        self.assertEqual(json.dumps(rew.bags, sort_keys=True), before_bags)
        self.assertFalse(rew.moved)
        self.assertEqual(fight.full, {"hp": 73.0, "shield": 17.0})
        self.assertEqual(fight.life, {"hp": 0.0, "shield": 0.0})
        actor.set_props.assert_not_called()
        actor.set_attr.assert_not_called()
        actor.entity_call.assert_not_called()

        store.interrupt = False
        rew.give("direct_xp")
        self.assertEqual(store.writes, 1)
        self.assertEqual((actor.avatar["teamLevel"], actor.avatar["teamExp"]), (2, 0))
        self.assertEqual(actor.avatar["items"]["13"], 3)
        self.assertEqual(actor.avatar["rewardCounts"]["lifeCounts"]["5"][0], 1)
        self.assertTrue(fight.dead)
        self.assertEqual(fight.full, {"hp": 97.0, "shield": 23.0})
        self.assertEqual(fight.life, {"hp": 0.0, "shield": 0.0})

        # An exhausted limit gives nothing more. (The fork also skipped the disk write here; upstream's callers count on
        # it that give() saves, so the merged give() always does.)
        saved = json.dumps(store.roles, sort_keys=True)
        rew.give("direct_xp")
        self.assertEqual(json.dumps(store.roles, sort_keys=True), saved)
        self.assertEqual((actor.avatar["teamLevel"], actor.avatar["teamExp"]), (2, 0))
        self.assertEqual(actor.avatar["items"]["13"], 3)

    def test_team_xp_ignores_non_positive_and_boolean_amounts(self):
        _, _, _, actor, _, rew = self._setup_world()
        actor.avatar["teamExp"] = 3
        before = json.dumps(actor.avatar, sort_keys=True)
        for bad in (0, -5, True, False, None, "10"):
            with self.subTest(bad=bad):
                rew.team_xp(bad)
                self.assertEqual(json.dumps(actor.avatar, sort_keys=True), before)
                actor.set_props.assert_not_called()

    def test_team_xp_guards_malformed_or_non_positive_level_costs(self):
        _, _, rewards_mod, actor, _, rew = self._setup_world()
        for label, bad_table in (
            ("missing_exp", {1: {}, 2: {"exp": 10}}),
            ("sparse_key", {2: {"exp": 10}}),
            ("none_row", {1: None, 2: {"exp": 10}}),
            ("zero_exp", {1: {"exp": 0}, 2: {"exp": 10}, 3: {"exp": 0}}),
            ("neg_exp", {1: {"exp": -5}, 2: {"exp": 10}, 3: {"exp": 0}}),
            ("bool_exp", {1: {"exp": True}, 2: {"exp": 10}, 3: {"exp": 0}}),
        ):
            with self.subTest(label=label):
                actor.avatar.update(teamLevel=1, teamExp=2)
                actor.avatar["pub_info"]["teamLevel"] = 1
                with patch.object(rewards_mod, "team_levels", return_value=bad_table):
                    rew.team_xp(5)
                self.assertEqual((actor.avatar["teamLevel"], actor.avatar["teamExp"]), (1, 7))

    def test_native_rate_fails_closed_with_invalid_save_on_non_dict_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.json"
            path.write_text(json.dumps({"avatars": {
                "11": {"roleid": "11", "teamLevel": 1, "teamExp": 0, "pub_info": {"teamLevel": 1}},
            }}), encoding="utf-8")
            good = {1: {"exp": 10}, 2: {"exp": 20}, 3: {"exp": 0}}
            bad = {1: None, 2: {"exp": 20}, 3: {"exp": 0}}
            db = CharacterStore(path, native_levels=lambda: good)
            self.assertTrue(db.award_team_xp("11", "seed", 5))
            before = path.read_bytes()
            db_bad = CharacterStore(path, native_levels=lambda: bad)
            db_bad.avatars()["11"]["teamExp"] = 8
            with self.assertRaises(InvalidSave):
                db_bad.save()
            self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
