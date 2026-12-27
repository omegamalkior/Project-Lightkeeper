"""Offline regression tests for PR #58 rewards integration (pay, use, unpacked, place, gear). Synthetic data only. -G"""
from copy import deepcopy
import itertools
import unittest
from unittest.mock import patch

from _session_fixture import DiskStore, make_session, use_server


def synthetic_tables():
    tables = {
        "ItemData": {
            "11": {"itemType": 1},
            "12": {"itemType": 2},
            "13": {"itemType": 3, "possessItemLimit": 99},
            "16": {"itemType": 4},
            "20": {"itemType": 5, "clsParam": {"reward": "choice_box"}},
            "21": {"itemType": 5, "clsParam": {"reward": "random_box"}},
            "22": {"itemType": 5, "clsParam": "not_a_dict"},
            "30": {"itemType": 5, "directUse": True, "clsParam": {"reward": "cycle_a"}},
            "31": {"itemType": 5, "directUse": True, "clsParam": {"reward": "cycle_b"}},
            "32": {"itemType": 5, "directUse": True, "clsParam": {"reward": "good_bundle"}},
            "33": {"itemType": 5, "directUse": True, "clsParam": {"itemDict": {"13": 2, "bad": 5, "16": -3}}},
            "40": {"itemType": 6},
            "41": {"itemType": 7, "clsParam": {"cardID": 701}},
            "42": {"itemType": 7},
            "43": {"itemType": 8},
        },
        "ItemTypeData": {
            "1": {"itemClass": "teamLevelExp"},
            "2": {"itemClass": "weapon"},
            "3": {"itemClass": "material"},
            "4": {"itemClass": "glimmer"},
            "5": {"itemClass": "consume"},
            "6": {"itemClass": "dressGhost"},
            "7": {"itemClass": "destinyCard"},
            "8": {"itemClass": "dressRole"},
        },
        "ItemClassData": {
            "weapon": {"bagType": 30},
            "material": {"bagType": 40},
            "consume": {"bagType": 50},
            "glimmer": {"bagType": 20},
        },
        "WeaponData": {"fixture": {"itemID": 12}},
        "WeaponLevelAttr": {"3": {"5": {}, "10": {}}},
        # Level 3 only keeps level 2 from being the top one: XP above the top level goes to the season (its own save)
        "RoleTeamLevelData": {"1": {"exp": 10}, "2": {"exp": 50}, "3": {"exp": 90}},
        "RewardControlData": {},
        "RewardDetail": {
            "choice_box": {
                "1": {"dropID": "13", "dropWeight": 2},
                "2": {"dropID": "16", "dropWeight": 5},
                "3": {"dropID": "11", "dropWeight": 4},
                "4": {"dropID": 16, "dropWeight": 3},
                "bad": {"dropID": "not_a_number", "dropWeight": 1},
            },
            "random_box": {
                "1": {"dropID": "11", "dropWeight": 4},
                "2": {"dropID": "13", "dropWeight": 2},
            },
            "cycle_a": {"1": {"dropID": "31", "dropWeight": 1}},
            "cycle_b": {"1": {"dropID": "30", "dropWeight": 1}},
            "good_bundle": {"1": {"dropID": "13", "dropWeight": 3}},
        },
    }
    return tables


ROLES = {
    "A": {
        "roleid": "A",
        "teamExp": 8,
        "items": {"13": 5, "16": 100, "20": 2, "21": 1},
        "pub_info": {"teamLevel": 1},
        "weapons": {"equipped": {"weaponID": "original"}},
        "equips": {"one": {"slot": "equipped"}},
    },
    "B": {"roleid": "B", "teamExp": 3},
}


class PR58RewardsTests(unittest.TestCase):
    def setUp(self):
        self.tables = synthetic_tables()
        self.gate = gate = use_server(self, tables=self.tables)
        import rewards

        self.module = rewards
        self.enterContext(patch.object(gate, "weapon_record", side_effect=lambda uid, weapon, now: {"weaponID": weapon}))
        ids = itertools.count(1)
        self.enterContext(patch.object(gate, "object_id", side_effect=lambda: next(ids).to_bytes(4, "big")))
        self.store = DiskStore(self, gate, deepcopy(ROLES))
        self.refreshed = []
        self.session = make_session(gate, self.store.roles["A"], spaceno=100201)
        self.notices = self.session.sent
        self.session.combat.props = lambda: self.refreshed.append(self.store.writes) or {"hp": 100.0}
        self.rewards = self.session.rewards
        roles = {"one": {"equips": {}}}
        props = self.rewards.props({"Role_roleData": roles, "Backpack_weaponData": {}})
        self.session.weapons = props["Backpack_weaponData"]

    def test_pay_rejects_negative_bool_non_int_and_uncountable_items(self):
        before = deepcopy(self.store.roles["A"])
        before_bags = deepcopy(self.rewards.bags)
        for bad in (-1, -50, True, False, 1.5, "1", None):
            self.assertFalse(self.rewards.pay(16, bad))
            self.assertFalse(self.rewards.pay(13, bad))
        # Unknown item or weapon (not in WALLET/BAGS) must return False without mutating or raising KeyError.
        self.store.roles["A"]["items"]["99999"] = 5
        self.store.roles["A"]["items"]["12"] = 5
        self.assertFalse(self.rewards.pay(99999, 1))
        self.assertFalse(self.rewards.pay(12, 1))
        self.assertEqual(self.store.roles["A"]["items"]["99999"], 5)
        self.assertEqual(self.store.roles["A"]["items"]["12"], 5)
        self.store.roles["A"]["items"].pop("99999")
        self.store.roles["A"]["items"].pop("12")
        # Insufficient balance and zero payment leave state untouched.
        self.assertFalse(self.rewards.pay(16, 101))
        self.assertTrue(self.rewards.pay(16, 0))
        self.assertEqual(self.store.roles["A"], before)
        self.assertEqual(self.rewards.bags, before_bags)
        self.assertEqual(self.notices, [])

        # Zero payment on an avatar without an items dict does not create one.
        b_rew = make_session(self.gate, self.store.roles["B"], b"B").rewards
        self.assertTrue(b_rew.pay(16, 0))
        self.assertNotIn("items", self.store.roles["B"])

    def test_use_rejects_negative_chosen_dupe_exploit_and_malformed_inputs(self):
        before = deepcopy(self.store.roles["A"])
        before_bags = deepcopy(self.rewards.bags)
        # 10x dupe exploit: sum([10, -9]) == 1 == number.
        self.rewards.use(20, 1, {"index": {"1": 10, "2": -9}})
        self.assertEqual(self.store.writes, 0)
        self.assertEqual(self.store.roles["A"], before)
        # Zero / bool / float / malformed how / malformed index / non-digit dropID / bad clsParam.
        self.rewards.use(20, 1, {"index": {"1": 1, "2": 0}})
        self.rewards.use(20, 1, {"index": {"1": True}})
        self.rewards.use(20, 1, {"index": {"1": 1.0}})
        self.rewards.use(20, True, {"index": {"1": 1}})
        self.rewards.use(20, "1", {"index": {"1": 1}})
        self.rewards.use(20, 1, ["not", "a", "dict"])
        self.rewards.use(20, 1, {"index": ["not", "a", "dict"]})
        self.rewards.use(20, 1, {"index": {"bad": 1}})
        self.rewards.use(22, 1, {})
        self.assertEqual(self.store.roles["A"], before)
        self.assertEqual(self.rewards.bags, before_bags)
        self.assertEqual(self.store.writes, 0)
        self.assertFalse(any(n[0] in ("set_attr", "set_props", "entity_call") for n in self.notices))

    def test_use_commits_pay_and_grant_atomically_with_full_rollback_on_save_failure(self):
        before = deepcopy(self.store.roles)
        before_bags = deepcopy(self.rewards.bags)
        self.store.interrupt = True
        with self.assertRaisesRegex(OSError, "before replace"):
            self.rewards.use(20, 1, {"index": {"3": 1}})
        self.assertEqual(self.store.roles, before)
        self.assertEqual(self.rewards.bags, before_bags)
        self.assertFalse(self.rewards.moved)
        self.assertEqual((self.refreshed, self.notices), ([], []))

        # Another role saving must not leak A's failed use().
        self.store.interrupt = False
        self.store.roles["B"]["teamExp"] += 1
        self.store.save()
        self.assertEqual(self.store.disk()["A"], before["A"])

        # Retry succeeds in one save, deducts item 20 once, grants level-up XP once, orders notices cleanly.
        self.rewards.use(20, 1, {"index": {"3": 1}})
        self.assertEqual(self.store.writes, 2)
        self.assertEqual(self.refreshed, [2])
        a = self.store.disk()["A"]
        self.assertEqual(a["items"]["20"], 1)
        self.assertEqual((a["teamLevel"], a["teamExp"]), (2, 2))
        calls = [n[1] for n in self.notices if n[0] == "entity_call"]
        self.assertIn("Item.OnUseItem", calls)
        self.assertIn("Item.OnReceiveItems", calls)
        self.assertLess(calls.index("Item.OnUseItem"), calls.index("Item.OnReceiveItems"))

    def test_unpacked_breaks_cycles_and_keeps_sibling_bundles(self):
        # Direct/mutual cycles must terminate cleanly without RecursionError.
        cyclic = self.module.unpacked({(30, None): 2}, 1)
        self.assertEqual(cyclic, {})
        # Non-cyclic sibling drops of the same bundle must both unpack.
        siblings = self.module.unpacked({(32, None): 2}, 1)
        self.assertEqual(siblings, {(13, None): 6})
        # itemDict ignores non-digit keys and non-positive counts.
        mixed = self.module.unpacked({(33, None): 2}, 1)
        self.assertEqual(mixed, {(13, None): 4})

    def test_place_props_fits_and_wardrobe_rollback_on_malformed_and_valid_items(self):
        # Login props() must survive unknown, wrong-class, and broken-clsParam wardrobe entries.
        self.store.roles["A"]["wardrobe"] = {
            "40": 1000,
            "41": 1001,
            "42": 1002,  # duel card missing clsParam
            "43": 1003,  # dressRole ornament
            "99999": 1004,  # unknown item
            "13": 1005,  # material (not wardrobe)
        }
        props = self.rewards.props({"Role_roleData": {"one": {"equips": {}}}, "Backpack_weaponData": {}})
        self.assertEqual(props["Dress_ghostBag"], {40: 1000})
        self.assertEqual(props["DestinyCard_cardData"], {701: {"cardID": 701}})
        self.assertEqual(props["Dress_dressBag"], {43: {"time": 1003}})
        self.assertFalse(self.module.fits(42))
        self.assertTrue(self.module.fits(41))
        self.assertTrue(self.module.fits(40))

        # Broken duel card in a reward must not pollute avatar["wardrobe"].
        self.store.roles["A"]["wardrobe"] = {"40": 1000}
        self.rewards.give(broken_card={(42, None): 1})
        self.assertEqual(self.store.roles["A"]["wardrobe"], {"40": 1000})

        # Valid wardrobe grant rolls back cleanly when save fails.
        self.store.interrupt = True
        with self.assertRaisesRegex(OSError, "before replace"):
            self.rewards.give(valid_card={(41, None): 1})
        self.assertEqual(self.store.roles["A"]["wardrobe"], {"40": 1000})

        # First unlock succeeds; duplicate unlock preserves timestamp and emits no extra set_attr/OnReceiveItems; corrupt wardrobe in props() is ignored.
        self.store.interrupt = False
        self.notices.clear()
        self.rewards.give(valid_card={(41, None): 3})
        first_since = self.store.roles["A"]["wardrobe"]["41"]
        self.assertIn(("entity_call", "Item.OnReceiveItems", {"valid_card": {self.module.BAG_OTHER: {41: 1}}}), self.notices)
        self.notices.clear()
        self.rewards.give(dup_card={(41, None): 2})
        self.assertEqual(self.store.roles["A"]["wardrobe"]["41"], first_since)
        self.assertFalse(any(n[0] in ("set_attr", "entity_call") for n in self.notices))
        self.store.roles["A"]["wardrobe"] = "corrupt_non_dict"
        corrupt_props = self.rewards.props({"Role_roleData": {"one": {"equips": {}}}, "Backpack_weaponData": {}})
        self.assertEqual(corrupt_props["Dress_ghostBag"], {})
        # Integer dropID in RewardDetail is accepted by use().
        self.store.roles["A"]["wardrobe"] = {"40": 1000}
        self.rewards.use(20, 1, {"index": {"4": 1}})
        self.assertEqual(self.store.roles["A"]["items"]["16"], 103)

    def test_gear_handles_missing_none_non_digit_and_high_min_levels(self):
        # All WeaponLevelAttr["3"] levels (5, 10) > teamLevel (1): returns min(levels) == 5, no ValueError.
        self.assertEqual(self.rewards.gear(), 5)
        self.tables["WeaponLevelAttr"]["3"] = {"bad": {}, "7": {}}
        self.assertEqual(self.rewards.gear(), 7)
        self.tables["WeaponLevelAttr"]["3"] = {}
        self.assertEqual(self.rewards.gear(), 1)
        self.tables["WeaponLevelAttr"]["3"] = None
        self.assertEqual(self.rewards.gear(), 1)


if __name__ == "__main__":
    unittest.main()
