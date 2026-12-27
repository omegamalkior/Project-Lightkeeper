"""Fishing trades on the real session and the real GateDb: nothing is taken that is not paid for, a refused request
changes nothing, and a save that fails loses nothing. Invented tables and a disposable save only."""
from copy import deepcopy
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from _session_fixture import make_session, serve_tables, use_loop, use_server

FISH, UNPRICED, FIRST = 5800001, 5800002, 5808001  # FIRST: what upstream lets bite first (fishing.FIRST_TEN)
TOKEN, POINT, BAIT, GIFT_BAIT, FEED, ROD, STONE = 2500017, 2500020, 5810001, 5810003, 5850001, 2800105, 4100001
TOKEN_LIMIT = 100
HAVEN_POND = 1


def synthetic_tables():
    fish = {"kind": 1, "rarityType": 1, "liftRodType": 1, "sizeRange": [1.0, 2.0], "standardScore": 100, "exp": 10,
            "weekLimitCount": 0, "limitAllCount": 0, "fishingTimeRange": [2.0, 2.0], "fishWeight": 1, "fishPonds": [HAVEN_POND]}
    return {
        "ItemData": {
            str(FISH): {"itemType": 580}, str(UNPRICED): {"itemType": 580}, str(FIRST): {"itemType": 580},
            str(TOKEN): {"itemType": 250, "possessItemLimit": TOKEN_LIMIT}, str(POINT): {"itemType": 250},
            str(BAIT): {"itemType": 581}, str(GIFT_BAIT): {"itemType": 581}, str(FEED): {"itemType": 581},
            str(ROD): {"itemType": 280}, str(STONE): {"itemType": 410},
        },
        "ItemTypeData": {"580": {"itemClass": "fish"}, "581": {"itemClass": "fishBait"}, "250": {"itemClass": "fishToken"},
                         "280": {"itemClass": "fishRod"}, "410": {"itemClass": "material"}},
        "ItemClassData": {"fish": {"bagType": 50}, "fishBait": {"bagType": 50}, "fishToken": {"bagType": 20},
                          "material": {"bagType": 40}},
        "ClanFishData": {
            str(FISH): {**fish, "sellItems": {str(TOKEN): 7}},
            str(UNPRICED): dict(fish),
            str(FIRST): {**fish, "sellItems": {str(TOKEN): 3}},
        },
        "ClanFishRodData": {str(ROD): {"durability": 2, "weaponID": "rod01", "rarityRatio": {"1": 1}}},
        "ClanFishBaitData": {str(BAIT): {"rarityRatio": {"1": 1}}, str(GIFT_BAIT): {"rarityRatio": {"1": 1}}},
        "ClanFishLevelData": {"1": {"exp": 10, "rewardID": "fishing_level_1"}, "2": {"exp": 30, "rewardID": "fishing_level_2"},
                              "3": {"exp": 60}},
        "ClanFishSkillData": {"1": {"consumeItems": {str(POINT): 1}, "buffs": []},
                              "2": {"preId": 1, "consumeItems": {str(POINT): 2}, "buffs": []}},
        "RewardDetail": {"fishing_level_1": {"a": {"dropID": str(POINT), "dropWeight": 2}},
                         "fishing_level_2": {"a": {"dropID": str(POINT), "dropWeight": 1}}},
    }


class FishingTests(unittest.TestCase):
    def setUp(self):
        self.gate = gate = use_server(self)
        import fishing

        self.fishing_mod = fishing
        self.tables = serve_tables(self, gate, synthetic_tables())
        use_loop(self)
        gate.DB = gate.GateDb(str(self.db_path))
        gate.DB.add_avatar({"roleid": "a", "items": {str(FISH): 9, str(UNPRICED): 2, str(STONE): 4}})
        gate.DB.add_avatar({"roleid": "b", "items": {str(FISH): 1}})

        self.writes = 0
        self.interrupt = False
        real_replace = os.replace

        def guarded_replace(src, dst):
            primary = Path(dst).resolve() == self.db_path
            if primary and self.interrupt:
                raise OSError("before replace")
            real_replace(src, dst)
            self.writes += primary

        self.enterContext(patch.object(os, "replace", side_effect=guarded_replace))
        self.open_session()
        gate.DB.save()  # what the login adds to a character (GateDb.avatars, Rewards.props) is in the file from here on
        self.other = deepcopy(self.read_disk()["b"])
        self.writes = 0

    def open_session(self):
        self.session = session = make_session(self.gate, self.gate.DB.avatars()["a"], b"a")
        session.rewards.props({"Role_roleData": {}, "Backpack_weaponData": {}})  # the bags, as the login fills them
        self.pond = session.fishing
        self.items = session.avatar["items"]
        session.sent.clear()
        return session

    def reopen(self):
        self.gate.DB = self.gate.GateDb(str(self.db_path))
        return self.open_session()

    def read_disk(self):
        return json.loads(self.db_path.read_text(encoding="utf-8"))["avatars"]

    def sell(self, basket):
        self.session.cs_Fish__ReqSellFish(self.session.avatar_id, basket)

    def sold(self):
        return len(self.session.calls("Fish.RespSellFishSuccess"))

    def assert_untouched(self, before, writes):
        self.assertEqual(self.session.avatar, before)
        self.assertEqual(self.read_disk()["a"], before)
        self.assertEqual(self.writes, writes)
        self.assertEqual(self.session.sent, [])

    def fail_save(self, action):
        """The save of this action fails: he has what he had, in memory and in the file, and nothing of it was a success."""
        self.gate.DB.save()  # from a saved state: what was only in memory (the empty fishing record) is not ours to keep
        before, disk, writes = deepcopy(self.session.avatar), self.db_path.read_bytes(), self.writes
        self.interrupt = True
        with self.assertRaisesRegex(OSError, "before replace"):
            action()
        self.interrupt = False
        self.assertEqual(self.session.avatar, before)
        self.assertIs(self.session.avatar, self.gate.DB.avatars()["a"])
        self.assertIs(self.session.avatar["items"], self.items)
        self.assertEqual(self.db_path.read_bytes(), disk)
        self.assertEqual(self.writes, writes)

    # ---- selling ----
    def test_sale_takes_the_fish_and_pays_the_table_price_in_one_save(self):
        self.sell({FISH: 2})
        self.assertEqual((self.items[str(FISH)], self.items[str(TOKEN)]), (7, 14))
        self.assertEqual((self.writes, self.sold()), (1, 1))
        self.assertIn(({"SellFish": {1: {TOKEN: 14}}},), self.session.calls("Item.OnReceiveItems"))
        disk = self.read_disk()
        self.assertEqual((disk["a"]["items"][str(FISH)], disk["a"]["items"][str(TOKEN)]), (7, 14))
        self.assertEqual(disk["b"], self.other)

        self.reopen()
        self.assertEqual((self.items[str(FISH)], self.items[str(TOKEN)]), (7, 14))
        self.sell({FISH: 7})
        self.assertNotIn(str(FISH), self.items)
        self.assertEqual(self.items[str(TOKEN)], 63)
        self.sell({FISH: 1})  # he has none left: a repeated request is not a second payment
        self.assertEqual(self.read_disk()["a"]["items"][str(TOKEN)], 63)
        self.assertEqual((self.writes, self.sold()), (2, 1))

    def test_refused_sales_take_nothing_pay_nothing_and_write_nothing(self):
        before, writes = deepcopy(self.session.avatar), self.writes
        baskets = [
            {UNPRICED: 1},  # a fish without a price
            {STONE: 1}, {TOKEN: 1}, {123: 1}, {"unknown": 1}, {None: 1},  # no fish at all
            {FISH: 10}, {FISH: 0}, {FISH: -1}, {FISH: True}, {FISH: 1.5}, {FISH: "2"}, {FISH: None}, {FISH: [1]},
            {}, None, [FISH], "5800001", 7,
        ]
        for basket in baskets:
            with self.subTest(basket=basket):
                self.sell(basket)
                self.assert_untouched(before, writes)

    def test_mixed_basket_pays_exactly_for_what_it_takes(self):
        self.sell({FISH: 3, UNPRICED: 2, STONE: 4, FIRST: 1, "unknown": 5})
        disk = self.read_disk()["a"]["items"]
        self.assertEqual(disk, {str(FISH): 6, str(UNPRICED): 2, str(STONE): 4, str(TOKEN): 21})
        self.assertEqual((self.writes, self.sold()), (1, 1))

    def test_failed_save_of_a_sale_loses_neither_fish_nor_tokens(self):
        self.fail_save(lambda: self.sell({FISH: 2}))
        self.assertEqual(self.sold(), 0)
        self.session.sent.clear()
        self.sell({FISH: 2})
        self.assertEqual(self.read_disk()["a"]["items"], {str(FISH): 7, str(UNPRICED): 2, str(STONE): 4, str(TOKEN): 14})
        self.assertEqual((self.writes, self.sold()), (1, 1))

    def test_tokens_that_do_not_fit_are_never_forfeited(self):
        self.items[str(TOKEN)] = TOKEN_LIMIT - 10
        self.gate.DB.save()
        before, writes = deepcopy(self.session.avatar), self.writes
        self.sell({FISH: 2})  # 14 tokens, room for 10
        self.assert_untouched(before, writes)
        self.sell({FISH: 1, FIRST: 1})  # the first one fits; there is no second fish to lose
        self.sell({FISH: 9})  # 63 tokens: all of them or none
        self.assertEqual(self.read_disk()["a"]["items"], {str(FISH): 8, str(UNPRICED): 2, str(STONE): 4, str(TOKEN): TOKEN_LIMIT - 3})
        self.assertEqual(self.sold(), 1)

    def test_a_price_in_something_he_cannot_hold_sells_nothing(self):
        self.tables["ClanFishData"][str(FISH)]["sellItems"] = {"999": 7}  # not in ItemData
        before, writes = deepcopy(self.session.avatar), self.writes
        self.sell({FISH: 2})
        self.assert_untouched(before, writes)

    # ---- from the first visit to the catch ----
    def stand_at_the_pond(self):
        session, pond = self.session, self.pond
        height, places, _ = self.fishing_mod.WATER[HAVEN_POND]
        session.position = (places[0][0], height, places[0][1])
        session.ammo, session.slot = {}, 1
        pond.ponds = {b"pond": HAVEN_POND}  # as arrive() makes it from the level script
        pond.tick(0.0)

    def hook(self):
        """He casts and pulls when it bites. FIRST comes out of the water with the first pull."""
        session = self.session
        session.cs_Fish__ReqEnterFishing(session.avatar_id, 1.0, 2.0, 3.0)
        self.assertEqual(self.pond.state, self.fishing_mod.WAITS)
        self.pond.tick(self.pond.next)
        self.assertEqual(self.pond.state, self.fishing_mod.BITES)
        session.cs_Fish__ReqLiftRod(session.avatar_id, self.fishing_mod.HOOKED[0], {"score": 100})

    def test_first_visit_gives_one_rod_once_and_a_catch_costs_one_bait(self):
        self.stand_at_the_pond()
        self.pond.tick(0.1)
        saved = self.session.avatar["fishing"]
        self.assertEqual([rod["id"] for rod in saved["rods"].values()], [ROD])
        self.assertEqual(self.items[str(GIFT_BAIT)], 3)
        self.assertEqual(self.pond.pond, b"pond")

        session = self.session
        session.cs_Fish__ReqEnterFishTransform(session.avatar_id, 1, GIFT_BAIT)
        self.assertEqual(self.pond.state, self.fishing_mod.HOLDS)
        self.hook()
        self.assertEqual(self.pond.state, self.fishing_mod.CATCHES)
        disk = self.read_disk()["a"]
        self.assertEqual((disk["items"][str(FIRST)], disk["items"][str(GIFT_BAIT)]), (1, 2))
        self.assertEqual(disk["fishing"]["fish"][str(FIRST)]["historyCount"], 1)
        self.assertEqual(disk["fishing"]["rods"]["1"]["durability"], 1)
        self.assertEqual((disk["fishing"]["level"], disk["fishing"]["xp"]), (2, 0))
        self.assertEqual(len(session.calls("Fish.RespFishingSuccess")), 1)

        # a second pull for the same bite is not a second fish
        session.cs_Fish__ReqLiftRod(session.avatar_id, self.fishing_mod.HOOKED[0], {"score": 100})
        self.assertEqual(self.read_disk()["a"]["items"][str(FIRST)], 1)

        self.reopen()
        self.stand_at_the_pond()  # no second gift after a restart
        self.assertEqual(len(self.session.avatar["fishing"]["rods"]), 1)
        self.assertEqual(self.items[str(GIFT_BAIT)], 2)

    def test_no_cast_without_a_rod_or_without_bait(self):
        self.stand_at_the_pond()
        session, before = self.session, self.items.get(str(FIRST), 0)
        session.cs_Fish__ReqEnterFishTransform(session.avatar_id, 1, BAIT)  # he has no such bait
        session.cs_Fish__ReqEnterFishTransform(session.avatar_id, 7, GIFT_BAIT)  # nor such a rod
        self.assertEqual(self.pond.state, self.fishing_mod.IDLE)
        session.cs_Fish__ReqEnterFishing(session.avatar_id, 1.0, 2.0, 3.0)
        self.assertEqual(session.calls("Fish.RespEnterFishing")[-1][0], False)
        session.cs_Fish__ReqLiftRod(session.avatar_id, self.fishing_mod.HOOKED[0], {"score": 100})
        self.assertEqual(self.items.get(str(FIRST), 0), before)
        self.assertEqual(self.items[str(GIFT_BAIT)], 3)

    def test_failed_save_of_a_catch_keeps_the_bait_and_the_rod(self):
        self.stand_at_the_pond()
        session = self.session
        session.cs_Fish__ReqEnterFishTransform(session.avatar_id, 1, GIFT_BAIT)
        self.fail_save(self.hook)
        saved = session.avatar["fishing"]
        self.assertIs(self.pond.saved, saved)
        self.assertEqual((self.items[str(GIFT_BAIT)], saved["rods"]["1"]["durability"], saved["fish"]), (3, 2, {}))
        self.assertNotIn(str(FIRST), self.items)

    # ---- what he pays for at the pond ----
    def test_abilities_cost_their_points_once_and_nothing_when_refused(self):
        session = self.session
        self.items[str(POINT)] = 2
        self.gate.DB.save()
        before, writes = deepcopy(session.avatar), self.writes
        for skill in (2, 99, "1", None):  # its first one is missing; unknown ones
            with self.subTest(skill=skill):
                session.cs_Fish__ReqActiveSkill(session.avatar_id, skill)
                self.assertEqual(self.items[str(POINT)], 2)
                self.assertEqual(session.avatar.get("fishing", {}).get("abilities", []), [])
                self.assertEqual(self.writes, writes)

        self.fail_save(lambda: session.cs_Fish__ReqActiveSkill(session.avatar_id, 1))
        self.assertEqual(self.items[str(POINT)], 2)
        self.assertEqual(session.avatar.get("fishing", {}).get("abilities", []), [])

        session.cs_Fish__ReqActiveSkill(session.avatar_id, 1)
        session.cs_Fish__ReqActiveSkill(session.avatar_id, 1)  # he has it already
        session.cs_Fish__ReqActiveSkill(session.avatar_id, 2)  # two points, he has one
        disk = self.read_disk()["a"]
        self.assertEqual((disk["items"][str(POINT)], disk["fishing"]["abilities"]), (1, [1]))

        session.cs_Fish__ReqSkillReset(session.avatar_id)
        disk = self.read_disk()["a"]
        self.assertEqual((disk["items"][str(POINT)], disk["fishing"]["abilities"]), (2, []))
        self.assertEqual(before["items"][str(POINT)], 2)

    def test_baiting_spot_costs_its_feed_only_where_he_stands(self):
        session = self.session
        self.items[str(FEED)] = 1
        self.gate.DB.save()
        writes = self.writes
        session.cs_Fish__ReqNesting(session.avatar_id, HAVEN_POND)  # he is at no pond
        self.pond.ponds, self.pond.pond = {b"pond": HAVEN_POND}, b"pond"
        session.cs_Fish__ReqNesting(session.avatar_id, 2)  # another pond than his
        self.assertEqual((self.items[str(FEED)], self.writes), (1, writes))

        self.fail_save(lambda: session.cs_Fish__ReqNesting(session.avatar_id, HAVEN_POND))
        self.assertEqual(self.items[str(FEED)], 1)
        self.assertEqual(session.avatar.get("fishing", {}).get("fed", {}), {})

        session.cs_Fish__ReqNesting(session.avatar_id, HAVEN_POND)
        session.cs_Fish__ReqNesting(session.avatar_id, HAVEN_POND)  # nothing left to pay with
        disk = self.read_disk()["a"]
        self.assertNotIn(str(FEED), disk["items"])
        self.assertEqual([*disk["fishing"]["fed"]], [str(HAVEN_POND)])
        self.assertEqual(self.writes, writes + 1)

    def test_level_reward_is_paid_once_and_survives_a_failed_save(self):
        session = self.session
        self.pond.saved["level"] = 1
        self.gate.DB.save()
        session.cs_Fish__ReqGainLevelRewards(session.avatar_id, 2)  # above his level
        session.cs_Fish__ReqGainLevelRewards(session.avatar_id, 3)  # a level without a reward
        session.cs_Fish__ReqGainLevelRewards(session.avatar_id, 99)
        self.assertNotIn(str(POINT), self.items)
        self.assertEqual(self.pond.saved["claimed"], [])

        self.fail_save(lambda: session.cs_Fish__ReqGainLevelRewards(session.avatar_id, 1))
        self.assertEqual(self.pond.saved["claimed"], [])
        self.assertNotIn(str(POINT), self.items)

        session.cs_Fish__ReqGainLevelRewards(session.avatar_id, 1)
        session.cs_Fish__ReqGainLevelRewards(session.avatar_id, 1)
        disk = self.read_disk()["a"]
        self.assertEqual((disk["items"][str(POINT)], disk["fishing"]["claimed"]), (2, [1]))

        self.reopen()
        self.session.cs_Fish__ReqGainLevelRewards(self.session.avatar_id, 1)  # a late request after a restart
        self.assertEqual(self.read_disk()["a"]["items"][str(POINT)], 2)
        self.assertEqual(self.read_disk()["b"], self.other)


if __name__ == "__main__":
    unittest.main()
