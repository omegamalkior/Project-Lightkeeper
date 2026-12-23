"""Offline stability and boundary regression tests for server/rewards.py. Synthetic data only. -G"""
from copy import deepcopy
import importlib.util
import itertools
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]


def load_rewards(store, extra_tables=None):
    tables = {
        "ItemData": {
            "11": {"itemType": 1},
            "12": {"itemType": 2},
            "13": {"itemType": 3, "possessItemLimit": 5},
            "14": {"weaponItemID": 12, "perk": [41, 42]},
            "16": {"itemType": 4},
            "17": {"itemType": 5},
            "18": {"itemType": 5},
            "19": {"itemType": 6},
            "90001": {"itemType": 461, "clsParam": {"exp": 100}},
            "90002": {"itemType": 461, "clsParam": {"exp": 10}},
        },
        "ItemTypeData": {
            "1": {"itemClass": "teamLevelExp"},
            "2": {"itemClass": "weapon"},
            "3": {"itemClass": "material"},
            "4": {"itemClass": "glimmer"},
            "5": {"itemClass": "mod"},
            "6": {"itemClass": "artifact"},
        },
        "ItemClassData": {
            "weapon": {"bagType": 30},
            "material": {"bagType": 40},
            "glimmer": {"bagType": 20},
            "mod": {"bagType": 100},
            "artifact": {"bagType": 70},
        },
        "WeaponData": {"fixture": {"itemID": 12}},
        "WeaponModuleData": {
            "m1": {"id": 401, "itemID": 17, "skillID": 1, "attrPool": [1]},
        },
        "WeaponModuleSkillData": {
            "1": {"s1": {"value1": 1, "dropWeight": {"1": 1}}},
        },
        "WeaponModuleAttrData": {
            "a1": {"id": 501, "attrPoolID": 1},
        },
        "ArtifactModuleLaunchData": {
            "art1": {"id": 301, "itemID": 19, "quality": 6, "attrPoolID": 1},
        },
        "ArtifactAttrPoolLaunchData": {
            "1": {"p1": {"attributeID": 101, "weight": 1}, "p2": {"attributeID": 102, "weight": 1}},
        },
        "ArtifactAttrIntervalRandomData": {
            "1": {"level": 1, "low": 10, "mid": 20, "high": 30, "std": 1},
        },
        "RoleTeamLevelData": {"1": {"exp": 10}, "2": {"exp": 50}},
        "RewardControlData": {"7": {"limited": {"limit": 1, "refreshType": 0}}},
        "RewardDetail": {
            "limited": {
                "a": {"dropID": "11", "dropWeight": 4},
                "b": {"dropID": "12", "dropWeight": 1, "LV": 1},
                "c": {"dropID": "13", "dropWeight": 3},
            },
            "fractional": {
                "a": {"dropID": "13", "dropWeight": 0.0},
                "b": {"dropID": "16", "dropWeight": 0.0},
                "c": {"dropID": "11", "dropWeight": 0.0},
            },
            "missing_mod_and_mat": {
                "a": {"dropID": "18", "dropWeight": 1},
                "b": {"dropID": "13", "dropWeight": 1},
            },
            "fixed_perk": {
                "a": {"dropID": "14", "dropWeight": 1},
            },
        },
    }
    if extra_tables:
        tables.update(extra_tables)
    ids = itertools.count(1)
    gate = SimpleNamespace(
        DB=store,
        game_table=lambda k: tables.get(k, {}),
        object_id=lambda: next(ids).to_bytes(4, "big"),
        weapon_record=lambda uid, weapon, now: {"weaponID": weapon},
    )
    spec = importlib.util.spec_from_file_location("rewards_audit_fixture", SERVER / "rewards.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, gate=gate, combat=SimpleNamespace(table=gate.game_table)):
        spec.loader.exec_module(module)
    return module, tables


class Store:
    def __init__(self):
        self.roles = {
            "A": {
                "teamExp": 8,
                "items": {"13": 4},
                "pub_info": {"teamLevel": 1},
                "weapons": {"equipped": {"weaponID": "original"}},
                "equips": {"one": {"slot": "equipped"}},
            },
            "B": {"teamExp": 3},
        }
        self.writes = 0
        self.saved = json.dumps(self.roles)
        self.interrupt = False

    def save(self):
        draft = json.dumps(self.roles)
        if self.interrupt:
            raise OSError("before replace")
        self.saved = draft
        self.writes += 1


class RewardsAuditTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.module, self.tables = load_rewards(self.store)
        self.notices = []
        self.refreshed = []
        self.session = SimpleNamespace(
            avatar=self.store.roles["A"],
            avatar_id=b"A",
            set_attr=lambda *args: self.notices.append(("set_attr", *args)),
            set_props=lambda *args: self.notices.append(("set_props", *args)),
            entity_call=lambda *args, **kwargs: self.notices.append(("entity_call", *args)),
            log=lambda *args: self.notices.append(("log", *args)),
            combat=SimpleNamespace(props=lambda: self.refreshed.append(self.store.writes) or {"hp": 100.0}),
        )
        self.rewards = self.module.Rewards(self.session)
        roles = {"one": {"equips": {}}}
        props = self.rewards.props({"Role_roleData": roles, "Backpack_weaponData": {}})
        self.session.weapons = props["Backpack_weaponData"]

    def test_give_rolls_back_and_defers_level_refresh_on_failed_save(self):
        before_roles = deepcopy(self.store.roles)
        before_bags = deepcopy(self.rewards.bags)
        before_weapons = set(self.session.weapons)
        self.store.interrupt = True
        with self.assertRaisesRegex(OSError, "before replace"):
            self.rewards.give("limited")
        self.assertEqual(self.store.roles, before_roles)
        self.assertEqual(self.rewards.bags, before_bags)
        self.assertEqual(set(self.session.weapons), before_weapons)
        self.assertFalse(self.rewards.moved)
        self.assertEqual((self.refreshed, self.notices), ([], []))

        # Another role saving must not leak A's failed direct grant.
        self.store.interrupt = False
        self.store.roles["B"]["teamExp"] += 1
        self.store.save()
        self.assertEqual(json.loads(self.store.saved)["A"], before_roles["A"])

        # Retry commits once and refreshes combat props strictly after save.
        self.rewards.give("limited")
        self.assertEqual(self.store.writes, 2)
        self.assertEqual(self.refreshed, [2])
        self.assertEqual(self.store.roles["A"]["teamLevel"], 2)

        # Repeated give at exhausted limit skips redundant disk write.
        self.rewards.give("limited")
        self.assertEqual(self.store.writes, 2)

    def test_zero_quantity_fractional_drops_do_not_pollute_latest_or_save(self):
        before_roles = deepcopy(self.store.roles)
        self.rewards.give("fractional")
        self.assertEqual(self.store.writes, 0)
        self.assertEqual(self.store.roles, before_roles)
        self.assertNotIn("latestItems", self.store.roles["A"])
        self.assertNotIn("16", self.store.roles["A"]["items"])
        self.assertEqual(self.notices, [])

    def test_missing_mod_table_entry_skips_cleanly_without_aborting_other_drops(self):
        self.rewards.give("missing_mod_and_mat")
        self.assertEqual(self.store.writes, 1)
        self.assertEqual(self.store.roles["A"]["items"]["13"], 5)
        self.assertEqual(self.store.roles["A"].get("mods", {}), {})
        self.assertTrue(any(n[0] == "log" and "item 18" in n[1] for n in self.notices))

    def test_new_artifact_handles_none_gear_and_bounded_attr_pool(self):
        calls = 0
        real_weighted = self.module.weighted

        def bounded_weighted(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls > 50:
                raise RuntimeError("infinite loop in new_artifact")
            return real_weighted(*args, **kwargs)

        with patch.object(self.module, "weighted", side_effect=bounded_weighted):
            art = self.module.new_artifact(19, None)
            art_lv1 = self.module.new_artifact(19, 1)
        self.assertIsNotNone(art)
        self.assertEqual(art["level"], 1)
        self.assertEqual(set(art["randAttr"]), {101, 102})
        self.assertIsNotNone(art_lv1)
        self.assertEqual(set(art_lv1["randAttr"]), {101, 102})

    def test_fixed_perk_list_is_copied_not_aliased_to_cached_table(self):
        self.rewards.give("fixed_perk")
        weapons = [r for r in self.store.roles["A"]["weapons"].values() if r["weaponID"] == "fixture"]
        self.assertEqual(len(weapons), 1)
        weapons[0]["perkList"].append(999)
        self.assertEqual(self.tables["ItemData"]["14"]["perk"], [41, 42])


if __name__ == "__main__":
    unittest.main()
