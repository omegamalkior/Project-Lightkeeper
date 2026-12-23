"""Atomic world box collection, cooldown, and reward payout checks. Synthetic data only. -G"""
import asyncio
from copy import deepcopy
import itertools
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]


def synthetic_tables():
    return {
        "Ets2Data/OfflineTreasureBoxData": {
            "101": {"removePickedAvatarTime": -1, "entityRewardIndex": 1},
            "102": {"removePickedAvatarTime": -1, "entityRewardIndex": 2},
            "103": {"removePickedAvatarTime": -1, "entityRewardIndex": 99},
            "201": {"removePickedAvatarTime": 600, "entityRewardIndex": 1},
            "202": {"removePickedAvatarTime": 600, "entityRewardIndex": 99},
        },
        "DestBoxRewardData": {
            "1": {"rewardID": "drop"},
            "2": {"rewardID": "uncapped"},
        },
        "RewardControlData": {"7": {"drop": {"limit": 1, "refreshType": 0}}},
        "RewardDetail": {
            "drop": {
                "a": {"dropID": "11", "dropWeight": 4},
                "b": {"dropID": "12", "dropWeight": 1, "LV": 1},
                "c": {"dropID": "13", "dropWeight": 3},
            },
            "uncapped": {
                "a": {"dropID": "11", "dropWeight": 4},
                "b": {"dropID": "12", "dropWeight": 1, "LV": 1},
            },
        },
        "ItemData": {
            "11": {"itemType": 1},
            "12": {"itemType": 2},
            "13": {"itemType": 3, "possessItemLimit": 5},
        },
        "ItemTypeData": {
            "1": {"itemClass": "teamLevelExp"},
            "2": {"itemClass": "weapon"},
            "3": {"itemClass": "material"},
        },
        "ItemClassData": {"weapon": {"bagType": 30}, "material": {"bagType": 40}},
        "WeaponData": {"fixture": {"itemID": 12}},
        "RoleTeamLevelData": {"1": {"exp": 10}, "2": {"exp": 50}},
    }


class BoxCollectionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "characters.json"
        self.enterContext(patch.dict(os.environ))
        for key in list(os.environ):
            if key.startswith(("DRGATE_", "LIGHTKEEPER_")):
                del os.environ[key]
        os.environ["DRGATE_DB"] = str(self.path)
        self.enterContext(patch.object(sys, "path", [str(SERVER), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        for name in ("gate", "abilities", "characters", "combat", "enemies", "prologue", "quests", "rewards"):
            sys.modules.pop(name, None)

        import gate
        import rewards

        self.gate = gate
        self.rewards_mod = rewards
        self.tables = synthetic_tables()
        self.enterContext(patch.object(gate, "game_table", side_effect=lambda name: self.tables.get(name, {})))
        self.enterContext(patch.object(gate, "weapon_record", side_effect=lambda uid, weapon, now: {"weaponID": weapon}))
        ids = itertools.count(1)
        self.enterContext(patch.object(gate, "object_id", side_effect=lambda: next(ids).to_bytes(4, "big")))

        self.initial_avatars = {
            "A": {
                "roleid": "A",
                "teamExp": 8,
                "showedSeasonID": 17,
                "items": {"13": 4},
                "pub_info": {"teamLevel": 1, "voice": 2, "bodyType": 3},
                "weapons": {"equipped": {"weaponID": "original"}},
                "equips": {"one": {"slot": "equipped"}, "two": {"slot": "starter"}},
            },
            "B": {"roleid": "B", "teamExp": 3, "equips": {"one": {"slot": "starter"}}},
        }
        self.path.write_text(json.dumps({"avatars": self.initial_avatars}), encoding="utf-8")
        gate.DB = gate.GateDb(str(self.path))
        gate.DB.save()
        self.initial_avatars = deepcopy(self.read_disk())

        self.writes = 0
        self.interrupt = False
        self.fail_on_write = None
        real_replace = os.replace

        def guarded_replace(src, dst):
            is_primary = Path(dst).resolve() == self.path
            if is_primary and (self.interrupt or self.fail_on_write == self.writes + 1):
                raise OSError("before replace")
            real_replace(src, dst)
            if is_primary:
                self.writes += 1

        self.enterContext(patch.object(os, "replace", side_effect=guarded_replace))
        self.scheduled = []
        self.loop = SimpleNamespace(call_later=lambda delay, fn, *args: self.scheduled.append((delay, fn, args)))
        self.enterContext(patch.object(asyncio, "get_running_loop", return_value=self.loop))
        self.open_session("A")

    def open_session(self, role_key="A"):
        self.notices = []
        self.refreshed = []
        avatar = self.gate.DB.data["avatars"][role_key]
        session = SimpleNamespace(
            avatar=avatar,
            avatar_id=role_key.encode(),
            set_attr=lambda *args: self.notices.append(("set_attr", *args)),
            set_props=lambda *args: self.notices.append(("set_props", *args)),
            entity_call=lambda *args, **kwargs: self.notices.append(("entity_call", *args)),
            log=lambda *args: self.notices.append(("log", *args)),
            combat=SimpleNamespace(props=lambda: self.refreshed.append(self.writes) or {}),
        )
        session.rewards = self.rewards_mod.Rewards(session)
        roles = {"one": {"equips": {}}, "two": {"equips": {}}}
        props = session.rewards.props({
            "Role_roleData": roles,
            "Backpack_weaponData": {"starter": {"weaponID": "base"}},
        })
        session.weapons = props["Backpack_weaponData"]
        self.session = session
        return session

    def interact(self, key, kind=1):
        self.gate.GateSession.cs_Destination__OnInteractDestEntity(self.session, self.session.avatar_id, key, kind)

    def reopen(self, role_key="A"):
        self.gate.DB = self.gate.GateDb(str(self.path))
        return self.open_session(role_key)

    def read_disk(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["avatars"]

    def test_permanent_box_commits_collection_and_reward_in_one_save(self):
        self.interact(102)
        self.interact(102)
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.refreshed, [1])
        record_idx = next(
            i for i, n in enumerate(self.notices)
            if n[0] == "set_attr" and n[2] == ["Destination_offlineBoxRecord", 102]
        )
        receive_idx = next(
            i for i, n in enumerate(self.notices)
            if n[0] == "entity_call" and n[1] == "Item.OnReceiveItems"
        )
        self.assertLess(record_idx, receive_idx)
        self.assertEqual(sum(n[0] == "entity_call" and n[1] == "Item.OnReceiveItems" for n in self.notices), 1)

        self.reopen("A")
        self.interact(102)
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.notices, [])
        disk = self.read_disk()
        a = disk["A"]
        self.assertEqual(a["collected"], [102])
        self.assertEqual((a["teamLevel"], a["teamExp"], a["pub_info"]["teamLevel"]), (2, 2, 2))
        self.assertEqual(len(a["weapons"]), 2)
        self.assertEqual(a["equips"], self.initial_avatars["A"]["equips"])
        self.assertEqual(disk["B"], self.initial_avatars["B"])

    def test_permanent_box_never_splits_collection_and_payout_across_two_saves(self):
        # On a split-save implementation, write #1 persists `collected` and write #2
        # fails, permanently consuming the butterfly/chest with zero payout.
        self.fail_on_write = 2
        self.interact(101)
        self.assertEqual(self.writes, 1)
        disk_a = self.read_disk()["A"]
        self.assertEqual(disk_a["collected"], [101])
        self.assertEqual((disk_a["teamLevel"], disk_a["teamExp"], len(disk_a["weapons"])), (2, 2, 2))
        self.assertEqual(disk_a["items"], {"13": 5})

    def test_permanent_box_save_failure_rolls_back_collection_and_isolates_other_role(self):
        before_bytes = self.path.read_bytes()
        before_roles = deepcopy(self.gate.DB.data["avatars"])
        self.interrupt = True
        with self.assertRaisesRegex(OSError, "before replace"):
            self.interact(101)
        self.assertEqual(self.path.read_bytes(), before_bytes)
        self.assertEqual(self.writes, 0)
        self.assertEqual(self.gate.DB.data["avatars"], before_roles)
        self.assertNotIn("collected", self.session.avatar)
        self.assertEqual((self.refreshed, self.notices), ([], []))

        # Another role saving after A's failed attempt must not persist A's collection or reward.
        self.interrupt = False
        self.gate.DB.data["avatars"]["B"]["teamExp"] += 1
        self.gate.DB.save()
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.read_disk()["A"], before_roles["A"])

        self.interact(101)
        self.interact(101)
        self.assertEqual(self.writes, 2)
        self.assertEqual(self.refreshed, [2])
        disk = self.read_disk()
        self.assertEqual(disk["A"]["collected"], [101])
        self.assertEqual((disk["A"]["teamLevel"], disk["A"]["teamExp"], len(disk["A"]["weapons"])), (2, 2, 2))
        self.assertEqual(disk["A"]["items"], {"13": 5})
        self.assertEqual(disk["B"]["teamExp"], 4)

    def test_permanent_box_failure_restores_existing_collected_list(self):
        self.session.avatar["collected"] = [55]
        self.gate.DB.save()
        self.writes = 0
        self.interrupt = True
        with self.assertRaisesRegex(OSError, "before replace"):
            self.interact(102)
        self.assertEqual(self.session.avatar["collected"], [55])
        self.assertEqual(self.writes, 0)
        self.interrupt = False
        self.interact(102)
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.read_disk()["A"]["collected"], [55, 102])

    def test_permanent_box_notice_failure_after_save_cannot_double_pay(self):
        def fail_record(*args):
            if args[1] == ["Destination_offlineBoxRecord", 102]:
                raise OSError("display failed")
            self.notices.append(("set_attr", *args))

        self.session.set_attr = fail_record
        with self.assertRaisesRegex(OSError, "display failed"):
            self.interact(102)
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.session.avatar["collected"], [102])
        self.assertTrue(set(self.session.avatar["weapons"]).issubset(self.session.weapons))

        self.session.set_attr = lambda *args: self.notices.append(("set_attr", *args))
        self.interact(102)
        self.assertEqual(self.writes, 1)
        disk = self.read_disk()
        self.assertEqual(disk["A"]["collected"], [102])
        self.assertEqual(len(disk["A"]["weapons"]), 2)

    def test_permanent_box_without_reward_or_at_limit_still_persists_collection(self):
        # Missing reward definition still persists collected atomically.
        self.interrupt = True
        with self.assertRaisesRegex(OSError, "before replace"):
            self.interact(103)
        self.assertNotIn("collected", self.session.avatar)
        self.assertEqual(self.notices, [])
        self.interrupt = False
        self.interact(103)
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.read_disk()["A"]["collected"], [103])
        self.assertTrue(any(n[0] == "set_attr" and n[2] == ["Destination_offlineBoxRecord", 103] for n in self.notices))

        # Exhausted reward limit still persists collected in one save without paying.
        self.session.avatar.setdefault("rewardCounts", {}).setdefault("lifeCounts", {})["7"] = [1, 0]
        self.notices.clear()
        self.interact(101)
        self.assertEqual(self.writes, 2)
        disk_a = self.read_disk()["A"]
        self.assertEqual(disk_a["collected"], [101, 103])
        self.assertEqual((len(disk_a["weapons"]), disk_a["teamExp"], disk_a["items"]), (1, 8, {"13": 4}))
        self.assertEqual(sum(n[0] == "entity_call" and n[1] == "Item.OnReceiveItems" for n in self.notices), 0)

    def test_respawning_box_defers_cooldown_until_save_succeeds(self):
        before = deepcopy(self.gate.DB.data["avatars"])
        self.interrupt = True
        with self.assertRaisesRegex(OSError, "before replace"):
            self.interact(201)
        self.assertEqual(self.writes, 0)
        self.assertEqual(self.gate.DB.data["avatars"], before)
        self.assertEqual(self.notices, [])
        self.assertEqual(self.scheduled, [])

        self.interrupt = False
        self.interact(201)
        self.assertEqual(self.writes, 1)
        self.assertEqual(len(self.scheduled), 1)
        self.assertEqual(self.scheduled[0][0], 600)
        cd_idx = next(
            i for i, n in enumerate(self.notices)
            if n[0] == "set_attr" and n[2] == ["Destination_normalBoxCDData", 201]
        )
        receive_idx = next(
            i for i, n in enumerate(self.notices)
            if n[0] == "entity_call" and n[1] == "Item.OnReceiveItems"
        )
        self.assertLess(cd_idx, receive_idx)

    def test_respawning_box_without_reward_sets_cooldown_with_no_write(self):
        self.interact(202)
        self.assertEqual(self.writes, 0)
        self.assertEqual(len(self.scheduled), 1)
        self.assertEqual(self.scheduled[0][0], 600)
        self.assertTrue(any(n[0] == "set_attr" and n[2] == ["Destination_normalBoxCDData", 202] for n in self.notices))

    def test_non_box_kind_and_unknown_key_ignored(self):
        self.interact(101, kind=2)
        self.interact(999, kind=1)
        self.assertEqual(self.writes, 0)
        self.assertEqual(self.notices, [])
        self.assertEqual(self.scheduled, [])
        self.assertNotIn("collected", self.session.avatar)


if __name__ == "__main__":
    unittest.main()
