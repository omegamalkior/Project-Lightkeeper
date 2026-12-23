"""Offline regression checks for PR #58 inventory bags, Item.UseItem, wardrobe/duel, and gear(). -G"""
from copy import deepcopy
import importlib.util
import itertools
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))

from progress.game import CharacterStore


def load_rewards(db, *, weapon_levels=None):
    tables = {
        "ItemData": {
            "100": {"itemType": 10},  # glimmer wallet
            "110": {"itemType": 11, "possessItemLimit": 99},  # sticker (bag 110)
            "200": {"itemType": 20, "clsParam": {"reward": "choice_box"}, "possessItemLimit": 99},  # choice box
            "201": {"itemType": 20, "clsParam": {"reward": "drop_box"}, "possessItemLimit": 99},  # RewardDrop choice box
            "202": {"itemType": 20, "directUse": True, "clsParam": {"reward": "cyclic_a"}},  # cyclic bundle
            "203": {"itemType": 20, "directUse": True, "clsParam": {"itemDict": {"110": 2}}},  # itemDict bundle
            "300": {"itemType": 30},  # weapon
            "400": {"itemType": 40},  # dressGhost wardrobe
            "401": {"itemType": 41},  # dressRole ornament
            "402": {"itemType": 42, "clsParam": {"cardID": 77}},  # duel card
            "403": {"itemType": 42, "clsParam": {}},  # malformed duel card missing cardID
            "500": {"itemType": 50},  # unknown / unsupported class
        },
        "ItemTypeData": {
            "10": {"itemClass": "glimmer"},
            "11": {"itemClass": "sticker"},
            "20": {"itemClass": "consume"},
            "30": {"itemClass": "weapon"},
            "40": {"itemClass": "dressGhost"},
            "41": {"itemClass": "dressRole"},
            "42": {"itemClass": "destinyCard"},
            "50": {"itemClass": "unsupported"},
        },
        "ItemClassData": {
            "glimmer": {"bagType": 20},
            "sticker": {"bagType": 110},
            "consume": {"bagType": 50},
            "weapon": {"bagType": 30},
            "unsupported": {"bagType": 999},
        },
        "WeaponData": {"w_shop": {"itemID": 300, "energyType": 1}},
        "WeaponLevelAttr": {"3": weapon_levels if weapon_levels is not None else {"1": {}, "10": {}, "20": {}}},
        "RoleTeamLevelData": {"1": {"exp": 100}, "15": {"exp": 500}},
        "RewardDetail": {
            "choice_box": {
                "1": {"dropID": "110", "dropWeight": 2},
                "2": {"dropID": "400", "dropWeight": 1},
            },
            "drop_box": {
                "1": {"dropID": "pool_a", "dropWeight": 1},
                "2": {"dropID": "missing_pool", "dropWeight": 1},
            },
            "cyclic_a": {"1": {"dropID": "202", "dropWeight": 1}},
        },
        "RewardDrop": {
            "pool_a": {"a": {"itemID": 300, "item_count": 1, "weight": 1}},
        },
        "RewardControlData": {},
    }
    ids = itertools.count(1)
    gate_stub = SimpleNamespace(
        DB=db,
        game_table=lambda key: tables.get(key, {}),
        object_id=lambda: next(ids).to_bytes(4, "big"),
        weapon_record=lambda uid, weapon, now: {"uid": uid, "weaponID": weapon, "level": 1, "isNew": 0},
    )
    spec = importlib.util.spec_from_file_location("pr58_rewards", SERVER / "rewards.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, gate=gate_stub, combat=SimpleNamespace(table=gate_stub.game_table)):
        spec.loader.exec_module(mod)
    return mod


class InventoryPR58Test(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "characters.json"
        self.db = CharacterStore(self.path)
        self.db.add_avatar({
            "roleid": "11",
            "name": "Hero",
            "teamLevel": 15,
            "items": {"100": 50, "200": 2, "201": 1},
            "wardrobe": {"400": 1700000000, "99999": 1700000001},  # includes unknown ID 99999
        })
        self.mod = load_rewards(self.db)
        self.open_session()

    def open_session(self, db=None, mod=None):
        if db is not None:
            self.db = db
        if mod is not None:
            self.mod = mod
        self.notices = []
        self.logs = []
        avatar = self.db.avatars()["11"]
        session = SimpleNamespace(
            avatar_id=b"me",
            avatar=avatar,
            weapons={},
            spaceno=100201,
            set_attr=lambda *args: self.notices.append(("set_attr", args)),
            set_props=lambda *args: self.notices.append(("set_props", args)),
            entity_call=lambda *args, **kw: self.notices.append(("entity_call", args)),
            log=lambda msg: self.logs.append(msg),
            combat=SimpleNamespace(props=lambda: {}),
        )
        rw = self.mod.Rewards(session)
        props = rw.props({"Backpack_weaponData": {}, "Role_roleData": {}})
        session.weapons = props["Backpack_weaponData"]
        self.session = session
        self.rewards = rw
        self.props = props
        self.notices.clear()
        self.logs.clear()
        return props

    def test_props_loads_sticker_bag_and_skips_unknown_wardrobe_id(self):
        self.assertIn("Backpack_bagSticker", self.props)
        self.assertEqual(self.props["Dress_ghostBag"], {400: 1700000000})
        self.assertEqual(self.props["DestinyCard_cardBackData"], {0: {"new": 0}})

    def test_fits_covers_stickers_bundles_weapons_and_rejects_malformed_duel(self):
        for item in (100, 110, 200, 202, 203, 300, 400, 401, 402, self.mod.RARE_WEAPON, self.mod.LEGENDARY_WEAPON):
            self.assertTrue(self.mod.fits(item), f"Expected fits({item}) True")
        self.assertFalse(self.mod.fits(403))
        self.assertFalse(self.mod.fits(500))

    def test_use_blocks_negative_choice_exploit_and_rolls_back_atomically(self):
        before = self.path.read_bytes()
        # Negative + oversized weights summing to number=1 must be rejected!
        for bad_how in ({"index": {"1": 100, "2": -99}}, {"index": {"1": True}}, {"index": {"1": 0}},
                        {"index": []}, "not_a_dict"):
            self.rewards.use(200, 1, bad_how)
        self.rewards.use(200, 0, {})
        self.rewards.use(200, -1, {})
        self.rewards.use(200, True, {})
        # Invalid RewardDrop pool in choice must fail before paying.
        self.rewards.use(201, 1, {"index": {"2": 1}})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.session.avatar["items"], {"100": 50, "200": 2, "201": 1})
        self.assertEqual(self.notices, [])

        # Save failure during use() must roll back BOTH paid item AND granted sticker/wardrobe, with 0 RPCs!
        before_bags = deepcopy(self.rewards.bags)
        with patch.object(os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.rewards.use(200, 1, {"index": {"1": 1}})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.session.avatar["items"], {"100": 50, "200": 2, "201": 1})
        self.assertEqual(self.rewards.bags, before_bags)
        self.assertFalse(self.rewards.moved)
        self.assertEqual(self.notices, [])

        # Retry succeeds atomically and survives reopen!
        self.rewards.use(200, 1, {"index": {"1": 1}})
        self.assertTrue(any(k == "entity_call" and a[0] == "Item.OnUseItem" for k, a in self.notices))
        reopened = CharacterStore(self.path).avatars()["11"]
        self.assertEqual(reopened["items"]["200"], 1)
        self.assertEqual(reopened["items"]["110"], 2)

    def test_use_choice_reward_drop_and_shop_weapon_level_and_gear_fallback(self):
        # Choice referencing RewardDrop pool grants weapon at scaled team gear level (10 for teamLevel=15).
        self.rewards.use(201, 1, {"index": {"1": 1}})
        weapons = list(self.session.avatar["weapons"].values())
        self.assertEqual(len(weapons), 1)
        self.assertEqual(weapons[0]["level"], 10)

        # Shop purchase with weaponLevel=None scales to self.gear() (never None!).
        self.rewards.give(BuyInShop={(300, None): 1})
        # Shop purchase with explicit weaponLevel=20 uses 20.
        self.rewards.give(BuyInShop={(300, 20): 1})
        levels = sorted(w["level"] for w in self.session.avatar["weapons"].values())
        self.assertEqual(levels, [10, 10, 20])

        # Higher-only table uses lowest valid table level; empty table falls back to 1; new_weapon(None) -> 1.
        mod_high = load_rewards(self.db, weapon_levels={"50": {}})
        self.open_session(mod=mod_high)
        self.assertEqual(self.rewards.gear(), 50)
        mod_empty = load_rewards(self.db, weapon_levels={})
        self.open_session(mod=mod_empty)
        self.assertEqual(self.rewards.gear(), 1)
        self.assertEqual(mod_empty.new_weapon(300, None)["level"], 1)

    def test_pay_rejects_negative_and_unknown_bag_and_wardrobe_rolls_back(self):
        self.assertFalse(self.rewards.pay(100, -5))
        self.assertFalse(self.rewards.pay(100, True))
        self.assertFalse(self.rewards.pay(500, 1))
        self.assertFalse(self.rewards.pay(500, 0))
        self.assertEqual(self.session.avatar["items"]["100"], 50)

        # Malformed DUEL item is skipped cleanly without mutating avatar["wardrobe"].
        self.rewards.give(BuyInShop={(403, None): 1})
        self.assertNotIn("403", self.session.avatar["wardrobe"])

        # Failed save during wardrobe/duel grant rolls back avatar["wardrobe"] cleanly!
        self.notices.clear()
        before = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.rewards.give(BuyInShop={(401, None): 1, (402, None): 1})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.session.avatar["wardrobe"], {"400": 1700000000, "99999": 1700000001})
        self.assertEqual(self.notices, [])

        # Successful wardrobe + duel grant persists and survives reopen!
        self.rewards.give(BuyInShop={(401, None): 1, (402, None): 1})
        reopened = CharacterStore(self.path).avatars()["11"]
        self.assertIn("401", reopened["wardrobe"])
        self.assertIn("402", reopened["wardrobe"])

        # Cyclic directUse bundle terminates safely without RecursionError.
        out = self.mod.unpacked({(202, None): 1}, 1)
        self.assertEqual(out, {})


if __name__ == "__main__":
    unittest.main()
