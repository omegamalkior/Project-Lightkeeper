"""Offline regression checks for the reward pickup boundary. No client or server needed."""
import itertools
import json
from copy import deepcopy
import unittest
from unittest.mock import patch

from _session_fixture import DiskStore, make_session, use_server

# Invented, deterministic tables. No server startup, profiles or game data.
TABLES = {
    "ItemData": {"10": {"itemArgs": {"reward": "drop"}},
                 "11": {"itemType": 1}, "12": {"itemType": 2},
                 "13": {"itemType": 3, "possessItemLimit": 5},
                 "14": {"weaponItemID": 12, "perk": [41, 42]},
                 "15": {"itemArgs": {"reward": "fixed"}}},
    "ItemTypeData": {"1": {"itemClass": "teamLevelExp"},
                     "2": {"itemClass": "weapon"}, "3": {"itemClass": "material"}},
    "ItemClassData": {"weapon": {"bagType": 30}, "material": {"bagType": 40}},
    "WeaponData": {"fixture": {"itemID": 12}},
    # Level 3 only keeps level 2 from being the top one: XP above the top level goes to the season (its own save)
    "RoleTeamLevelData": {"1": {"exp": 10}, "2": {"exp": 50}, "3": {"exp": 90}},
    "DestBoxRewardData": {"1": {"rewardID": "drop"}},
    "RewardControlData": {"7": {"drop": {"limit": 1, "refreshType": 0}}},
    "RewardDetail": {"fixed": {"a": {"dropID": "14", "dropWeight": 1}},
                     "drop": {"a": {"dropID": "11", "dropWeight": 4},
                              "b": {"dropID": "12", "dropWeight": 1, "LV": 1},
                              "c": {"dropID": "13", "dropWeight": 3}}},
}
ROLES = {"A": {"roleid": "A", "teamExp": 8, "showedSeasonID": 17, "items": {"13": 4},
               "pub_info": {"teamLevel": 1, "voice": 2, "bodyType": 3},
               "weapons": {"equipped": {"weaponID": "original"}},
               "equips": {"one": {"slot": "equipped"}, "two": {"slot": "starter"}}},
         "B": {"roleid": "B", "teamExp": 3, "equips": {"one": {"slot": "starter"}}}}


class Pickups(unittest.TestCase):
    def setUp(self):
        self.gate = gate = use_server(self, tables=deepcopy(TABLES))
        import rewards

        self.module = rewards
        self.enterContext(patch.object(gate, "weapon_record", side_effect=lambda uid, weapon, now: {"weaponID": weapon}))
        ids = itertools.count(1)
        self.enterContext(patch.object(gate, "object_id", side_effect=lambda: next(ids).to_bytes(4, "big")))
        self.store = DiskStore(self, gate, deepcopy(ROLES))
        self.other = deepcopy(self.store.roles["B"])
        self.open_role()
        self.rewards.ground["first"] = 10

    def open_role(self):
        session = make_session(self.gate, self.store.roles["A"])
        self.notices = session.sent
        self.rewards = session.rewards
        roles = {"one": {"equips": {}}, "two": {"equips": {}}}
        props = self.rewards.props({"Role_roleData": roles,
                                    "Backpack_weaponData": {"starter": {"weaponID": "base"}}})
        session.weapons = props["Backpack_weaponData"]
        self.assertEqual({r: entry["equips"] for r, entry in roles.items()}, session.avatar["equips"])

    def received(self):
        return self.rewards.session.calls("Item.OnReceiveItems")

    def saved_roles(self):
        return self.store.disk()

    def check_credit(self):
        self.store.reopen()
        self.open_role()
        self.rewards.pick_up("first")  # a delayed request after the restart
        a = self.store.roles["A"]
        self.assertEqual((a["teamLevel"], a["teamExp"], a["pub_info"]["teamLevel"]), (2, 2, 2))
        self.assertEqual((a["showedSeasonID"], a["pub_info"]["voice"], a["pub_info"]["bodyType"]), (17, 2, 3))
        self.assertEqual(a["items"], {"13": 5})
        self.assertEqual(a["rewardCounts"]["lifeCounts"]["7"][0], 1)
        self.assertEqual(len(a["weapons"]), 2)
        self.assertEqual(a["equips"], {"one": {"slot": "equipped"}, "two": {"slot": "starter"}})
        self.assertEqual(self.store.roles["B"], self.other)
        self.assertEqual(self.notices, [])

    def test_success_duplicate_and_reopen(self):
        self.rewards.pick_up("first")
        self.rewards.pick_up("first")
        self.assertEqual(len(self.received()), 1)
        self.check_credit()
        self.assertEqual(self.store.writes, 1)

    def test_fixed_perks_on_pickup_and_direct_grant(self):
        self.rewards.ground["fixed"] = 15
        self.rewards.pick_up("fixed")
        self.rewards.pick_up("fixed")
        self.rewards.give("fixed")
        self.store.reopen()
        self.open_role()
        weapons = self.store.roles["A"]["weapons"]
        found = [(r["level"], r["perkList"]) for r in weapons.values() if r["weaponID"] == "fixture"]
        self.assertEqual(found, [(1, [41, 42]), (1, [41, 42])])
        self.assertEqual(self.store.writes, 2)

    def test_full_stack_keeps_its_count_without_blocking_other_rewards(self):
        self.store.roles["A"]["items"]["13"] = 5
        self.open_role()
        self.rewards.open_box({"entityRewardIndex": 1})
        self.check_credit()
        self.assertEqual(self.store.writes, 1)

    def test_interrupted_save_keeps_drop_without_partial_award(self):
        before = json.dumps(self.store.roles, sort_keys=True)
        saved = self.store.saved
        grids = json.dumps(self.rewards.bags, sort_keys=True)
        self.store.interrupt = True
        with self.assertRaisesRegex(OSError, "before replace"):
            self.rewards.pick_up("first")
        self.assertEqual(self.store.saved, saved)
        self.assertEqual(self.rewards.ground, {"first": 10})
        self.assertEqual(json.dumps(self.store.roles, sort_keys=True), before)
        self.assertEqual(json.dumps(self.rewards.bags, sort_keys=True), grids)
        self.assertEqual(set(self.rewards.session.weapons), {"starter", "equipped"})
        self.assertFalse(self.rewards.moved)
        self.assertEqual(self.notices, [])
        self.store.interrupt = False
        self.rewards.pick_up("first")
        self.rewards.pick_up("first")
        self.check_credit()
        self.assertEqual(self.store.writes, 1)

    def test_failure_after_save_cannot_reopen_drop(self):
        def fail(*args, **kwargs):
            if self.store.writes:
                raise OSError("notification failed")

        self.rewards.session.set_attr = self.rewards.session.set_props = fail
        with self.assertRaisesRegex(OSError, "notification failed"):
            self.rewards.pick_up("first")
        self.assertNotIn("first", self.rewards.ground)
        self.rewards.pick_up("first")
        self.check_credit()
        self.assertEqual(self.store.writes, 1)

    def test_failed_cache_update_cannot_reopen_an_uncapped_drop(self):
        class BrokenCache(dict):
            def update(self, other):
                raise RuntimeError("cannot update weapon cache")

        session = self.rewards.session
        session.weapons = BrokenCache(session.weapons)
        with patch.object(self.module, "limit", return_value=None):
            try:
                self.rewards.pick_up("first")
            except RuntimeError as error:
                self.assertEqual(str(error), "cannot update weapon cache")
            self.assertEqual(self.store.writes, 1)
            session.weapons = dict(session.weapons)
            self.rewards.pick_up("first")
        self.assertEqual(self.store.writes, 1)
        self.assertNotIn("first", self.rewards.ground)
        self.assertEqual(len(self.saved_roles()["A"]["weapons"]), 2)

    def test_limited_box_and_reopen(self):
        box = {"entityRewardIndex": 1}
        self.rewards.open_box(box)
        self.check_credit()
        self.rewards.open_box(box)
        self.check_credit()
        self.assertEqual(self.store.writes, 1)

    def test_capped_box_still_persists_a_day_change(self):
        box = {"entityRewardIndex": 1}
        self.rewards.open_box(box)
        self.check_credit()
        daily = self.store.roles["A"]["rewardCounts"]["dailyCounts"]
        daily["5"] = [1, self.module.today() - 1]
        self.store.save()  # yesterday's count is in the file (the store writes nothing when nothing differs from it)
        self.assertEqual(self.store.writes, 2)
        self.assertIn("5", self.saved_roles()["A"]["rewardCounts"]["dailyCounts"])
        self.rewards.open_box(box)
        self.assertEqual(self.saved_roles()["A"]["rewardCounts"]["dailyCounts"], {})
        self.check_credit()
        self.assertEqual(self.store.writes, 3)

    def test_interrupted_box_has_no_partial_credit(self):
        box = {"entityRewardIndex": 1}
        before = deepcopy(self.store.roles)
        self.store.interrupt = True
        with self.assertRaises(OSError):
            self.rewards.open_box(box)
        self.assertEqual(self.store.roles, before)
        self.assertEqual(self.notices, [])
        self.store.interrupt = False
        self.rewards.open_box(box)
        self.check_credit()

    def test_roll_failure_preserves_old_counters_and_existing_bag_changes(self):
        avatar = self.rewards.session.avatar
        counts = avatar["rewardCounts"]["dailyCounts"]
        counts["5"] = [1, self.module.today() - 1]
        self.rewards.moved[40].append(99)
        before = deepcopy(avatar)
        with patch.object(self.module, "roll", side_effect=ValueError("invalid drop")):
            with self.assertRaisesRegex(ValueError, "invalid drop"):
                self.rewards.pick_up("first")
        self.assertIs(avatar["rewardCounts"]["dailyCounts"], counts)
        self.assertEqual(avatar, before)
        self.assertEqual(self.rewards.moved, {40: [99]})
        self.assertEqual(self.rewards.ground, {"first": 10})
        self.assertEqual(self.notices, [])
        self.assertEqual(self.store.writes, 0)

    def test_unlimited_drop_survives_two_failures_and_unrelated_save(self):
        # No reward limit to mask a duplicate. Only the ground ID can suppress it.
        before = deepcopy(self.store.roles)
        with patch.object(self.module, "limit", return_value=None):
            self.store.interrupt = True
            for _ in range(2):
                with self.assertRaises(OSError):
                    self.rewards.pick_up("first")
            self.store.interrupt = False
            self.store.roles["A"]["equips"]["one"]["slot"] = "starter"
            before["A"]["equips"]["one"]["slot"] = "starter"
            self.store.save()
            self.assertEqual(self.saved_roles(), before)
            self.rewards.pick_up("first")
            self.rewards.pick_up("first")
        self.store.reopen()
        self.open_role()
        self.rewards.pick_up("first")
        a = self.store.roles["A"]
        self.assertEqual((a["teamLevel"], a["teamExp"], len(a["weapons"])), (2, 2, 2))
        self.assertEqual(a["equips"], before["A"]["equips"])
        self.assertEqual(self.store.roles["B"], self.other)
        self.assertEqual(self.store.writes, 2)

    def test_unknown_expired_and_ammo(self):
        ammo = []
        self.rewards.session.more_ammo = ammo.append
        self.rewards.remove("first")
        self.rewards.pick_up("first")
        self.rewards.pick_up("unknown")
        self.rewards.ground["empty"] = 0
        self.rewards.pick_up("empty")
        self.rewards.ground["second"] = self.module.HEAVY_AMMO
        self.rewards.pick_up("second")
        self.rewards.pick_up("second")
        self.assertEqual(ammo, [3])
        self.assertEqual(self.rewards.ground, {})
        self.assertEqual(self.store.writes, 0)


if __name__ == "__main__":
    unittest.main()
