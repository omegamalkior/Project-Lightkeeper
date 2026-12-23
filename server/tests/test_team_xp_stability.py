"""Direct reward rollback, dead level-up rollback, and malformed XP table guards. -G"""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SERVER = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SERVER), *sys.path]):
    from progress import InvalidSave
    from progress.game import CharacterStore


def _load(name):
    spec = importlib.util.spec_from_file_location("xp_stab_" + name, SERVER / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Store:
    def __init__(self, roles):
        self.roles = roles
        self.saved = json.dumps(roles, sort_keys=True)
        self.writes = 0
        self.interrupt = False

    def save(self):
        if self.interrupt:
            raise OSError("synthetic save failure")
        self.saved = json.dumps(self.roles, sort_keys=True)
        self.writes += 1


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
        store = _Store({
            "A": {"roleid": "A", "teamLevel": 1, "teamExp": 0, "pub_info": {"teamLevel": 1}, "items": {"13": 1}},
            "B": {"roleid": "B", "teamLevel": 1, "teamExp": 4, "pub_info": {"teamLevel": 1}},
        })
        gate = SimpleNamespace(
            DB=store,
            game_table=lambda key: tables.get(key, {}),
            GateSession=object,
        )
        with patch.dict(sys.modules, {"gate": gate, "combat": SimpleNamespace(table=lambda k: tables.get(k, {}))}):
            combat_mod = _load("combat")
        with patch.dict(sys.modules, {"gate": gate, "combat": combat_mod}):
            rewards_mod = _load("rewards")
        actor = SimpleNamespace(
            arrived=True,
            dungeon=False,
            spaceno=1,
            avatar=store.roles["A"],
            avatar_id=b"A",
            weapons={},
            abilities=SimpleNamespace(guard=1.0, leave=Mock()),
            entity_call=Mock(),
            teleport=Mock(),
            set_props=Mock(),
            set_attr=Mock(),
            log=Mock(),
            back=None,
            enemies=SimpleNamespace(safe=(7, 8, 9)),
            yaw=0.0,
        )
        fight = actor.combat = combat_mod.Combat(actor)
        fight.props()
        rew = rewards_mod.Rewards(actor)
        rew.props({"Role_roleData": {}, "Backpack_weaponData": {}})
        actor.set_props.reset_mock()
        actor.set_attr.reset_mock()
        actor.entity_call.reset_mock()
        return store, combat_mod, rewards_mod, actor, fight, rew

    def test_give_rolls_back_xp_items_limits_and_dead_level_refresh_on_save_failure(self):
        store, combat_mod, _, actor, fight, rew = self._setup_world()
        fight.bullets[1] = SimpleNamespace(eid=b"e", gun=SimpleNamespace(damage=1e6, skill=1), prefab_id=2)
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

        # Exhausted limit on repeat give() must not perform a redundant disk write.
        rew.give("direct_xp")
        self.assertEqual(store.writes, 1)
        self.assertEqual((actor.avatar["teamLevel"], actor.avatar["teamExp"]), (2, 0))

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
