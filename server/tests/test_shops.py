"""Offline regression checks for server/shops.py atomicity, validation, caps, and limits."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from _gate_fixture import forget_server_modules, wire_free_session


def make_tables():
    return {
        "VendorType": {
            "110": {"showType": "BuyInFishingShop", "scheduleID": 1},
            "200": {"showType": "BuyInGeneralShop"},
            "999": {"showType": "EventShop", "eventNo": 42},
        },
        "VendorItem": {
            "11020": {"shop": 110, "currency": 2500017, "currencyNum": 10, "itemId": 5810001, "count": 5, "purchaseLimit": 2, "refreshType": 2},
            "20001": {"shop": 200, "currency": 1001, "currencyNum": 25, "itemId": 2001, "count": 2, "purchaseLimit": 3, "refreshType": 1},
            "20002": {"shop": 200, "currency": 1001, "currencyNum": 15, "itemId": 3001, "count": 1, "purchaseLimit": -1},
            "20003": {"shop": 200, "currency": 1001, "currencyNum": 0, "itemId": 2001, "count": 1, "purchaseLimit": 1, "refreshType": 1},
            "20004": {"shop": 200, "currency": 1001, "currencyNum": 10, "itemId": 4001, "count": 1, "purchaseLimit": -1},
            "20005": {"shop": 200, "currency": 1001, "currencyNum": 10, "itemId": 4002, "count": 1, "purchaseLimit": -1},
            "20006": {"shop": 200, "currency": 1001, "currencyNum": 10, "itemId": 4003, "count": 1, "purchaseLimit": 2, "refreshType": 1},
            "20007": {"shop": 200, "currency": 1001, "currencyNum": 10, "itemId": 2002, "count": 1, "purchaseLimit": 3, "refreshType": 1},
            "20008": {"shop": 200, "currency": 1001, "currencyNum": 5, "itemId": 2003, "count": 3, "purchaseLimit": -1},
            "20090": {"shop": 200, "currency": 1001, "currencyNum": -100, "itemId": 2001, "count": 1, "purchaseLimit": -1},
            "20091": {"shop": 200, "currency": 1001, "currencyNum": True, "itemId": 2001, "count": 1, "purchaseLimit": -1},
            "20092": {"shop": 200, "currency": 1001, "currencyNum": 10, "itemId": 2001, "count": 0, "purchaseLimit": -1},
            "20093": {"shop": 200, "currency": 1001, "currencyNum": 10, "itemId": 2001, "count": -1, "purchaseLimit": -1},
            "20094": {"shop": 200, "currency": 9999999, "currencyNum": 1, "itemId": 2001, "count": 1, "purchaseLimit": -1},
            "20095": {"shop": 200, "purchaseLimit": -1},
            "20096": {"shop": 200, "currency": 1001, "currencyNum": 10, "itemId": 8888, "count": 1, "purchaseLimit": -1},
        },
        "ItemData": {
            "1001": {"itemType": 1, "possessItemLimit": 999999},
            "2001": {"itemType": 2, "possessItemLimit": 10},
            "2002": {"itemType": 2, "directUse": True, "clsParam": {"itemDict": {"2001": 2}}, "possessItemLimit": 99},
            "2003": {"itemType": 2, "possessItemLimit": 0},  # 0 means unlimited in Rewards.add()
            "2500017": {"itemType": 2, "possessItemLimit": 999999},
            "5810001": {"itemType": 2, "possessItemLimit": 999},
            "3001": {"itemType": 3},
            "4001": {"itemType": 4, "weaponItemID": 4001, "perk": [11, 22]},
            "4002": {"itemType": 4},
            "4003": {"itemType": 4},
            "8888": {"itemType": 99},
        },
        "ItemTypeData": {
            "1": {"itemClass": "glimmer"},
            "2": {"itemClass": "material"},
            "3": {"itemClass": "dressGhost"},
            "4": {"itemClass": "weapon"},
            "99": {"itemClass": "unsupported"},
        },
        "ItemClassData": {
            "glimmer": {"bagType": 20},
            "material": {"bagType": 40},
            "weapon": {"bagType": 30},
        },
        "RoleTeamLevelData": {"1": {"exp": 100}, "15": {"exp": 500}},
        "WeaponLevelAttr": {"3": {"1": {}, "10": {}, "20": {}}},
        "WeaponData": {
            "w_shop": {"itemID": 4001},
            "w_random": {"itemID": 4002},
        },
    }


class ShopsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.save = self.root / "gate_db.json"
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(self.save)))
        self.enterContext(patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        forget_server_modules()
        import gate
        import rewards
        import shops
        self.gate = gate
        self.rewards = rewards
        self.shops = shops
        self.tables = make_tables()
        self.enterContext(patch.object(gate, "game_table", side_effect=lambda name: self.tables.get(name, {})))
        self.enterContext(patch.object(rewards.combat, "table", side_effect=lambda name: self.tables.get(name, {})))
        self._clear_caches()
        self.db = gate.DB
        self.db.add_avatar({
            "roleid": "1000000001",
            "name": "Buyer",
            "teamLevel": 15,
            "items": {"1001": 100, "2500017": 30},
        })

    def _clear_caches(self):
        for fn in (self.rewards.entry, self.rewards.items, self.rewards.team_levels, self.rewards._weapons_by_item):
            fn.cache_clear()

    def make_session(self):
        # A real session: the purchase runs through upstream's parts (season rank, triumphs, quests) as in the game.
        avatar = self.gate.DB.avatars()["1000000001"]
        session = wire_free_session(self.gate, avatar, b"1000000001")
        notices = session.sent
        session.log = lambda *a: notices.append(("log", a))
        props = session.rewards.props({"Role_roleData": {}, "Backpack_weaponData": {}})
        session.weapons = props["Backpack_weaponData"]
        return session, notices

    def test_successful_wallet_and_material_purchases_persist_and_order_notices(self):
        session, notices = self.make_session()
        session.shops.buy(200, 20001, 2)
        reopened = self.gate.GateDb(self.save)
        av = reopened.avatars()["1000000001"]
        self.assertEqual(av["items"]["1001"], 50)
        self.assertEqual(av["items"]["2001"], 4)
        self.assertEqual(av["bought"]["20001"][0], 2)
        kinds = [n[0] if n[0] != "entity_call" else n[1][0] for n in notices]
        buy_idx = kinds.index("ShopVendor.BuyResult")
        recv_idx = kinds.index("Item.OnReceiveItems")
        self.assertLess(buy_idx, recv_idx)
        self.assertIn(("entity_call", ("ShopVendor.BuyResult", 200, 20001, 2, True, 0)), notices)

        # Material-for-material purchase (Fishing Association Makeshift Bait offer 11020)
        notices.clear()
        session.shops.buy(110, 11020, 2)
        av2 = self.gate.GateDb(self.save).avatars()["1000000001"]
        self.assertEqual(av2["items"]["2500017"], 10)
        self.assertEqual(av2["items"]["5810001"], 10)
        self.assertEqual(av2["bought"]["11020"][0], 2)
        # Third bundle exceeds weekly purchaseLimit=2 -> rejected with no state change
        notices.clear()
        before = self.save.read_bytes()
        session.shops.buy(110, 11020, 1)
        self.assertEqual(self.save.read_bytes(), before)
        self.assertEqual(notices, [("entity_call", ("ShopVendor.BuyResult", 110, 11020, 1, False, 0))])

    def test_failed_save_rolls_back_currency_bags_limits_wardrobe_and_weapons(self):
        session, notices = self.make_session()
        # Give wardrobe offer 20002 a life limit to verify bought tracking too
        self.tables["VendorItem"]["20002"] = dict(self.tables["VendorItem"]["20002"], purchaseLimit=1, refreshType=4)
        self._clear_caches()
        before_bytes = self.save.read_bytes()
        before_items = copy.deepcopy(session.avatar["items"])
        before_bags = copy.deepcopy(session.rewards.bags)
        before_weapons = copy.deepcopy(session.weapons)

        # Test rollback across wallet->material, material->material, wardrobe, and weapon purchases
        for shop, goods, times in ((200, 20001, 1), (110, 11020, 1), (200, 20002, 1), (200, 20004, 1)):
            with self.subTest(shop=shop, goods=goods):
                notices.clear()
                with patch.object(os, "replace", side_effect=OSError("disk full")):
                    with self.assertRaisesRegex(OSError, "disk full"):
                        session.shops.buy(shop, goods, times)
                self.assertEqual(self.save.read_bytes(), before_bytes)
                self.assertEqual(session.avatar["items"], before_items)
                self.assertNotIn("bought", session.avatar)
                self.assertNotIn("wardrobe", session.avatar)
                self.assertNotIn("weapons", session.avatar)
                self.assertEqual(session.rewards.bags, before_bags)
                self.assertEqual(session.weapons, before_weapons)
                self.assertFalse(session.rewards.moved)
                self.assertEqual(notices, [])

        # Retry after disk recovers succeeds cleanly with full balance intact (wardrobe + fixed weapon + scaled weapon)
        session.shops.buy(200, 20002, 1)
        session.shops.buy(200, 20004, 1)
        session.shops.buy(200, 20005, 1)
        av = self.gate.GateDb(self.save).avatars()["1000000001"]
        self.assertEqual(av["items"]["1001"], 65)
        self.assertIn("3001", av["wardrobe"])
        self.assertEqual(av["bought"]["20002"][0], 1)
        self.assertEqual(len(av["weapons"]), 2)
        self.assertEqual(len(session.weapons), 2)
        levels = sorted(w["level"] for w in av["weapons"].values())
        self.assertEqual(levels, [1, 10])

    def test_possess_item_limit_and_ungrantable_items_reject_without_charging(self):
        session, notices = self.make_session()
        # possessItemLimit=0 (unlimited, offer 20008 -> 3x item 2003) must succeed cleanly!
        session.shops.buy(200, 20008, 2)
        self.assertEqual(self.gate.GateDb(self.save).avatars()["1000000001"]["items"]["2003"], 6)
        self.assertEqual(self.gate.GateDb(self.save).avatars()["1000000001"]["items"]["1001"], 90)

        # Bring stackable item 2001 (possessItemLimit=10) to 9
        session.avatar["items"]["2001"] = 9
        session.rewards.bags[self.rewards.BAGS[40]][2001] = 9
        self.gate.DB.save()
        before_bytes = self.save.read_bytes()
        before_items = copy.deepcopy(session.avatar["items"])

        # Buying 2 units (offer 20001, count=2) at 9/10 would clamp 1 unit -> must reject without charging!
        notices.clear()
        session.shops.buy(200, 20001, 1)
        self.assertEqual(self.save.read_bytes(), before_bytes)
        self.assertEqual(session.avatar["items"], before_items)
        self.assertNotIn("bought", session.avatar)
        self.assertEqual(notices, [("entity_call", ("ShopVendor.BuyResult", 200, 20001, 1, False, 0))])

        # Free 1-unit offer (20003, count=1) fits exactly to 10/10
        notices.clear()
        session.shops.buy(200, 20003, 1)
        self.assertEqual(self.gate.GateDb(self.save).avatars()["1000000001"]["items"]["2001"], 10)

        # Unlock wardrobe ghost 3001 once (offer 20002, purchaseLimit=-1); second buy must reject without charging!
        session.shops.buy(200, 20002, 1)
        self.assertEqual(session.avatar["items"]["1001"], 75)

        # At 10/10 cap, direct stackable AND directUse bundle (20007 -> 2x 2001) AND missing-WeaponData weapon (20006)
        # AND already-owned wardrobe item (20002) must all reject cleanly without charging currency or consuming limits!
        before_bytes = self.save.read_bytes()
        before_items = copy.deepcopy(session.avatar["items"])
        before_bought = copy.deepcopy(session.avatar["bought"])
        for goods in (20001, 20007, 20006, 20002):
            with self.subTest(goods=goods):
                notices.clear()
                session.shops.buy(200, goods, 1)
                self.assertEqual(self.save.read_bytes(), before_bytes)
                self.assertEqual(session.avatar["items"], before_items)
                self.assertEqual(session.avatar["bought"], before_bought)
                self.assertEqual(
                    [n for n in notices if n[0] != "log"],
                    [("entity_call", ("ShopVendor.BuyResult", 200, goods, 1, False, 0))],
                )

    def test_invalid_times_malformed_rows_and_negative_price_exploits_rejected(self):
        session, notices = self.make_session()
        before_bytes = self.save.read_bytes()
        before_items = copy.deepcopy(session.avatar["items"])
        bad_calls = [
            (200, 20001, True),
            (200, 20001, False),
            (200, 20001, 0),
            (200, 20001, -1),
            (200, 20001, 1.5),
            (200, 20001, "1"),
            (200, 20001, None),
            (True, 20001, 1),
            (0, 20001, 1),
            (-1, 20001, 1),
            (200, True, 1),
            (200, 0, 1),
            (200, -1, 1),
            (None, 77777, 1),
            (200, 20090, 1),  # negative currencyNum exploit
            (200, 20091, 1),  # bool currencyNum
            (200, 20092, 1),  # zero count
            (200, 20093, 1),  # negative count
            (200, 20094, 1),  # unknown currency (would KeyError in pay)
            (200, 20095, 1),  # missing fields
            (200, 20096, 1),  # item does not fit any bag
            (110, 20001, 1),  # wrong shop for goods
        ]
        for shop, goods, times in bad_calls:
            with self.subTest(shop=shop, goods=goods, times=times):
                notices.clear()
                session.shops.buy(shop, goods, times)
                self.assertEqual(self.save.read_bytes(), before_bytes)
                self.assertEqual(session.avatar["items"], before_items)
                self.assertNotIn("bought", session.avatar)
                self.assertEqual(notices, [("entity_call", ("ShopVendor.BuyResult", shop, goods, times, False, 0))])

    def test_free_offer_and_missing_or_malformed_tables_handled_safely(self):
        session, notices = self.make_session()
        # Free offer (currencyNum=0) succeeds without touching currency balance
        session.shops.buy(200, 20003, 1)
        av = self.gate.GateDb(self.save).avatars()["1000000001"]
        self.assertEqual(av["items"]["1001"], 100)
        self.assertEqual(av["items"]["2001"], 1)

        # Missing VendorType / VendorItem tables do not crash open(), props(), or buy()
        self.tables = {}
        self._clear_caches()
        notices.clear()
        session.shops.open()
        self.assertIn(("set_props", (b"1000000001", {"ShopVendor_openShopData": {}, "ShopVendor_shopRefreshData": {}})), notices)
        self.assertIn(("entity_call", ("ShopVendor.ReceiveGoodsInfo", {})), notices)
        notices.clear()
        session.shops.buy(200, 20001, 1)
        self.assertEqual(notices, [("entity_call", ("ShopVendor.BuyResult", 200, 20001, 1, False, 0))])

        # Malformed VendorType / VendorItem rows (including bool shop=True & leading-zero keys) skipped safely
        self.tables = {
            "VendorType": {"bad": {"showType": "X"}, "0": {"showType": "Z"}, "01": {"showType": "Z"},
                           "1": {"showType": "One"}, "110": "not-a-dict", "200": {"showType": "OK"}},
            "VendorItem": {"bad": {"shop": 200}, "0200": {"shop": 200}, "20000": {"shop": True},
                           "20001": "not-a-dict", "20002": {"missing_shop": 1}, "20003": {"shop": 200}},
        }
        notices.clear()
        session.shops.open()
        self.assertIn(("entity_call", ("ShopVendor.ReceiveGoodsInfo", {20003: {}})), notices)

    def test_buy_uses_o1_count_without_rebuilding_all_bought_records(self):
        session, _ = self.make_session()
        with patch.object(session.shops, "bought", side_effect=AssertionError("buy() must not scan all bought records")):
            session.shops.buy(200, 20001, 1)
        self.assertEqual(self.gate.GateDb(self.save).avatars()["1000000001"]["bought"]["20001"][0], 1)

    def test_fishing_bait_has_one_ledger_the_shop_sells_and_the_pond_uses(self):
        """The fork's own FishingShop (a second purchase ledger that had to be guarded against the shop's) went with
        upstream's fishing.py. What it protected still has to hold: bait is sold once, counted once, and the pond
        takes it from the stack the shop filled."""
        import fishing
        self.assertFalse(hasattr(fishing, "FishingShop"))
        session, notices = self.make_session()
        session.shops.buy(110, 11020, 2)
        saved = self.gate.GateDb(self.save).avatars()["1000000001"]
        self.assertEqual(saved["items"]["5810001"], 10)
        self.assertEqual(saved["items"]["2500017"], 10)
        self.assertEqual(saved["bought"], {"11020": [2, self.shops.period(self.shops.WEEK)]})
        self.assertNotIn("bait", saved.get("fishing", {}))  # no second count of what he bought

        # The weekly limit of the offer is the only limit, and it holds.
        before = self.save.read_bytes()
        notices.clear()
        session.shops.buy(110, 11020, 1)
        self.assertEqual(self.save.read_bytes(), before)
        self.assertEqual(notices, [("entity_call", ("ShopVendor.BuyResult", 110, 11020, 1, False, 0))])

        # upstream's pond uses the bought stack, one bait for a catch, and lets go of the bait when it runs out
        pond = session.fishing
        pond.saved["bait"] = 5810001
        pond.use_bait(True)
        self.assertEqual(session.avatar["items"]["5810001"], 9)
        self.assertEqual(session.rewards.bags[self.rewards.BAGS[40]][5810001], 9)
        self.assertEqual(pond.saved["bait"], 5810001)
        for _ in range(9):
            pond.use_bait(True)
        self.assertNotIn("5810001", session.avatar["items"])
        self.assertEqual(pond.saved["bait"], 0)
        pond.saved["bait"] = 5810001
        pond.use_bait(True)  # nothing left: no negative stack
        self.assertNotIn("5810001", session.avatar["items"])

    def test_bought_skips_malformed_saved_entries_and_handles_rollover(self):
        session, _ = self.make_session()
        current_day = self.shops.period(self.shops.DAY)
        session.avatar["bought"] = {
            "20001": [2, current_day],
            "11020": [1, 0],  # stale period
            "not_a_number": [1, current_day],
            "020003": [1, current_day],  # leading zero rejected
            "0": [1, current_day],
            "20002": "corrupt",
            "20003": [True, current_day],
        }
        counts = session.shops.bought()
        self.assertEqual(counts["dailyRecord"], {20001: 2})
        self.assertEqual(counts["weekRecord"], {})
        self.assertEqual(counts["lifeRecord"], {})


if __name__ == "__main__":
    unittest.main()
