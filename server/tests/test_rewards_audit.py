"""Offline stability and boundary regression tests for server/rewards.py. Synthetic data only. -G"""
from copy import deepcopy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from _gate_fixture import forget_server_modules, wire_free_session

SERVER = Path(__file__).resolve().parents[1]


def make_tables():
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
    return tables


class Store:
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
            raise OSError("before replace")
        self.writes += 1
        return self._write()

    def save(self):
        self.db.save()

    @property
    def saved(self):
        """What is on the disk now."""
        return self.db.__class__(self.db.path).avatars()


class RewardsAuditTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(root / "gate_db.json")))
        self.enterContext(patch.object(sys, "path", [str(SERVER), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        forget_server_modules()
        import gate  # first: the other server modules import one another through it
        import rewards
        self.module, self.tables = rewards, make_tables()
        self.enterContext(patch.object(gate, "LOGF", lambda *a: None))
        self.enterContext(patch.object(gate, "game_table", side_effect=lambda k: self.tables.get(k, {})))
        self.enterContext(patch.object(gate, "weapon_record", side_effect=lambda uid, weapon, now: {"weaponID": weapon}))
        gate.DB.add_avatar({
            "roleid": "1001",
            "teamExp": 8,
            "items": {"13": 4},
            "pub_info": {"teamLevel": 1},
            "weapons": {"equipped": {"weaponID": "original"}},
            "equips": {"one": {"slot": "equipped"}},
        })
        gate.DB.add_avatar({"roleid": "1002", "teamExp": 3})
        self.store = Store(gate.DB)
        self.refreshed = []
        # A real session: upstream's give() reads the season stage and tells triumphs, quests and others of what came.
        self.session = wire_free_session(gate, self.store.roles["1001"], b"A")
        self.notices = self.session.sent
        self.session.log = lambda *args: self.notices.append(("log", args))
        props = self.session.combat.props
        self.session.combat.props = lambda: self.refreshed.append(self.store.writes) or props()
        self.rewards = self.session.rewards
        roles = {"one": {"equips": {}}}
        props_at_login = self.rewards.props({"Role_roleData": roles, "Backpack_weaponData": {}})
        self.session.weapons = props_at_login["Backpack_weaponData"]
        self.store.save()  # what the login itself notes in the record (the season) is not what these tests look at
        self.store.writes = 0
        self.notices.clear()

    def item_notices(self):
        return [args for kind, args in self.notices if kind == "entity_call" and args[0].startswith("Item.OnReceive")]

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
        self.store.roles["1002"]["teamExp"] += 1
        self.store.save()
        self.assertEqual(self.store.saved["1001"], before_roles["1001"])
        self.assertEqual(self.store.saved["1002"]["teamExp"], 4)

        # Retry commits once and refreshes combat props strictly after the save (write 2; upstream's season part then
        # saves the XP above the top team level by itself).
        self.rewards.give("limited")
        self.assertGreaterEqual(self.store.writes, 2)
        self.assertEqual(len(self.refreshed), 1)
        self.assertGreaterEqual(self.refreshed[0], 2)
        self.assertEqual(self.store.roles["1001"]["items"]["13"], 5)
        self.assertEqual(len(self.store.roles["1001"]["weapons"]), 2)
        self.assertEqual(self.store.roles["1001"]["rewardCounts"]["lifeCounts"]["7"][0], 1)
        self.assertEqual(self.store.roles["1001"]["teamLevel"], 2)
        self.assertEqual(self.store.saved["1001"]["teamLevel"], 2)
        self.assertEqual(len(self.item_notices()), 1)

        # A repeated give at the exhausted limit gives nothing and shows nothing. (The fork also skipped the disk write;
        # upstream's callers count on it that give() saves, so the merged give() always does.)
        after_roles = deepcopy(self.store.roles)
        self.notices.clear()
        self.rewards.give("limited")
        self.assertEqual(self.store.roles, after_roles)
        self.assertEqual(self.item_notices(), [])

    def test_zero_quantity_fractional_drops_do_not_pollute_latest_or_save(self):
        before_roles = deepcopy(self.store.roles)
        self.assertEqual(self.rewards.give("fractional"), {"fractional": {self.module.BAG_OTHER: {}}})
        book = self.store.roles["1001"].pop("triumphs", None)  # upstream's Triumphs open their own record: no reward in it
        self.assertFalse(book and (book.get("done") or book.get("ready")))
        self.assertEqual(self.store.roles, before_roles)
        self.assertNotIn("latestItems", self.store.roles["1001"])
        self.assertNotIn("16", self.store.roles["1001"]["items"])
        # Nothing came, so nothing is shown. As in upstream, give() still saves and repeats the (empty) list of new items.
        self.assertEqual(self.item_notices(), [])
        self.assertFalse(self.rewards.moved)
        for kind, args in self.notices:
            self.assertEqual((kind, args), ("set_props", (b"A", {"Backpack_latestItems": []})))

    def test_missing_mod_table_entry_skips_cleanly_without_aborting_other_drops(self):
        self.rewards.give("missing_mod_and_mat")
        self.assertEqual(self.store.writes, 1)
        self.assertEqual(self.store.roles["1001"]["items"]["13"], 5)
        self.assertEqual(self.store.roles["1001"].get("mods", {}), {})
        self.assertTrue(any(n[0] == "log" and "item 18" in n[1][0] for n in self.notices))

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
        weapons = [r for r in self.store.roles["1001"]["weapons"].values() if r["weaponID"] == "fixture"]
        self.assertEqual(len(weapons), 1)
        weapons[0]["perkList"].append(999)
        self.assertEqual(self.tables["ItemData"]["14"]["perk"], [41, 42])


if __name__ == "__main__":
    unittest.main()
