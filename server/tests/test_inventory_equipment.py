"""Offline regression checks for live inventory equip, dismantle, and seen boundaries. -G"""
from copy import deepcopy
import itertools
import os
import unittest
from unittest.mock import patch

from _session_fixture import log_in, use_server

from progress import Conflict
from progress.game import CharacterStore

TABLES = {
    # Slot1Weapon: gate.loadout gives each character one starting weapon, "<roleid><role>w1"
    "RoleData": {"h41": {"isFormal": True, "charid": 101, "Slot1Weapon": "w1"},
                 "h42": {"isFormal": True, "charid": 102, "Slot1Weapon": "w1"}},
    "ReliquaryData": {},
    "SpaceData": {"1": {}},
    "ItemData": {
        "12": {"itemType": 2, "rewardID": "dismantle_w"},
        "13": {"itemType": 3, "possessItemLimit": 99},
        "20": {"itemType": 4, "rewardID": "dismantle_a"},
        "21": {"itemType": 461, "clsParam": {"exp": 10}},
        "30": {"itemType": 5, "rewardID": "dismantle_m"},
    },
    "ItemTypeData": {
        "2": {"itemClass": "weapon"},
        "3": {"itemClass": "material"},
        "4": {"itemClass": "artifact"},
        "5": {"itemClass": "module"},
        "461": {"itemClass": "material"},
    },
    "ItemClassData": {
        "weapon": {"bagType": 30},
        "material": {"bagType": 40},
        "artifact": {"bagType": 70},
        "module": {"bagType": 100},
    },
    "WeaponData": {
        "w1": {"itemID": 12, "energyType": 1},
        "w2": {"itemID": 12, "energyType": 1},
        "w3": {"itemID": 12, "energyType": 2},
    },
    "ArtifactModuleLaunchData": {"a1": {"id": 101, "itemID": 20, "quality": 6}},
    "ArtifactLevelExpLaunchData": {"6": {"1": {"power": 20}}},
    "ArtifactAttrLaunchData": {"7": {"power": 1}},
    "WeaponModuleData": {"m1": {"id": 201, "itemID": 30}},
    "RewardDetail": {
        "dismantle_w": {"a": {"dropID": "13", "dropWeight": 2}},
        "dismantle_a": {"a": {"dropID": "13", "dropWeight": 3}},
        "dismantle_m": {"a": {"dropID": "13", "dropWeight": 1}},
    },
    "RewardControlData": {},
    "RoleTeamLevelData": {"1": {"exp": 100}},
}


def artifact(new):
    """A saved artifact with the fields of rewards.new_artifact (an unrefined one of quality 6)."""
    return {"id": 101, "exp": 0, "level": 1, "enExp": 0, "enLevel": 0, "isNew": new, "lockFlag": False,
            "randAttr": {"7": 10}, "fixAttr": {}, "gotTime": 0, "suitID": 0}


def mod():
    """A saved weapon mod with the fields of rewards.new_mod (in no weapon)."""
    return {"id": 201, "skillNum": 1, "skillValues": [], "refining": 1, "attr": {"1": 1}, "traitLevel": 0,
            "traitPerk": "", "getTime": 0, "usingWeapon": []}


class InventoryEquipmentTest(unittest.TestCase):
    def setUp(self):
        self.gate = gate = use_server(self, tables=deepcopy(TABLES))
        self.path = self.db_path
        ids = itertools.count(1)
        self.enterContext(patch.object(gate, "object_id", side_effect=lambda: next(ids).to_bytes(4, "big")))
        self.db = gate.DB = gate.GateDb(str(self.path))
        self.db.add_avatar({
            "roleid": "11",
            "name": "one",
            "role": "h41",
            "weapons": {
                "extra": dict(gate.weapon_record("extra", "w2", 0), isNew=1),
            },
            "artifacts": {"art1": artifact(True)},
            "mods": {"mod1": mod()},
            "latestItems": ["11h41w1", "extra", "art1", "mod1"],
        })
        self.open_session()

    def open_session(self, db=None):
        if db is not None:
            self.db = self.gate.DB = db
        self.quest_events = []
        session = log_in(self.gate, "11", spaceno=1, arrived=True, slot="kinetic")
        self.me = session.avatar_id
        real_event = session.quests.event

        def event(name, **more):
            self.quest_events.append((name, more))
            return real_event(name, **more)

        session.quests.event = event
        session.ammo = {slot: [uid, wid, 10, 50] for slot, (uid, wid) in session.equipped.items()}
        self.session = session
        self.chars = session.characters
        self.rewards = session.rewards
        return session.login_props

    @property
    def notices(self):
        """What the client was told (the server's own log lines are not part of it)."""
        return [entry for entry in self.session.sent if entry[0] != "log"]

    def reopen(self):
        return self.open_session(self.gate.GateDb(str(self.path)))

    def test_equip_failed_save_rolls_back_cache_and_sends_nothing(self):
        before_bytes = self.path.read_bytes()
        before_equips = deepcopy(self.chars.equips)
        before_equipped = deepcopy(self.session.equipped)
        before_ammo = deepcopy(self.session.ammo)
        with patch.object(os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.rewards.put_on("extra", "h41")
        self.assertEqual(self.path.read_bytes(), before_bytes)
        self.assertEqual(self.chars.equips, before_equips)
        self.assertEqual(self.session.equipped, before_equipped)
        self.assertEqual(self.session.ammo, before_ammo)
        self.assertNotIn("equips", self.session.avatar)
        self.assertEqual(self.notices, [])
        self.assertEqual(self.quest_events, [])

        # Retry succeeds and survives reopen.
        self.rewards.put_on("extra", "h41")
        self.assertEqual(self.chars.equips["h41"]["kinetic"], "extra")
        self.assertEqual(self.quest_events, [("ChangeEquip", {"itemID": 12})])
        reopened = self.reopen()
        self.assertEqual(reopened["Role_roleData"]["h41"]["equips"]["kinetic"], "extra")
        self.assertEqual(reopened["Equip_weaponUid"]["kinetic"], "extra")

    def test_equip_stale_conflict_preserves_state_and_skips_noop(self):
        peer = CharacterStore(self.path)
        peer.award_team_xp("11", "peer_xp", 25)
        with self.assertRaises(Conflict):
            self.rewards.put_on("extra", "h41")
        self.assertEqual(self.chars.equips["h41"]["kinetic"], "11h41w1")
        self.assertEqual(self.notices, [])
        self.assertEqual(self.quest_events, [])

        self.reopen()
        before = self.path.read_bytes()
        ammo_before = deepcopy(self.session.ammo)
        # Re-equipping the already-equipped weapon is a no-op (no write, no ammo refill).
        self.rewards.put_on("11h41w1", "h41")
        self.rewards.put_on("missing", "h41")
        self.rewards.put_on("extra", "h99")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.session.ammo, ammo_before)
        self.assertEqual(self.notices, [])
        self.assertEqual(self.quest_events, [])

    def test_equip_swap_between_two_characters_and_empty_slot_reopen(self):
        # Normal two-character swap.
        self.rewards.put_on("11h42w1", "h41")
        self.assertEqual(self.chars.equips["h41"]["kinetic"], "11h42w1")
        self.assertEqual(self.chars.equips["h42"]["kinetic"], "11h41w1")
        reopened = self.reopen()
        self.assertEqual(reopened["Role_roleData"]["h41"]["equips"]["kinetic"], "11h42w1")
        self.assertEqual(reopened["Role_roleData"]["h42"]["equips"]["kinetic"], "11h41w1")

        # Simulate h42 having an empty kinetic slot, then taking active h41's kinetic weapon.
        self.chars.equips["h42"].clear()
        self.rewards.put_on("11h42w1", "h42")
        self.assertEqual(self.chars.equips["h42"]["kinetic"], "11h42w1")
        self.assertNotIn("kinetic", self.chars.equips["h41"])
        self.assertNotIn("kinetic", self.session.equipped)
        self.assertNotIn("kinetic", self.session.ammo)
        self.assertEqual(self.session.slot, "")
        self.assertIn(("set_props", self.me, {"Weapon_usingSlot": ""}), self.notices)

        # After reload, h41's cleared slot stays empty instead of resurrecting a duplicate starter.
        reopened = self.reopen()
        self.assertEqual(reopened["Role_roleData"]["h42"]["equips"], {"kinetic": "11h42w1"})
        self.assertEqual(reopened["Role_roleData"]["h41"]["equips"], {})
        # No weapon in his hands: only the bare hands that every login adds
        self.assertEqual(reopened["Equip_weaponUid"], {self.gate.NO_WEAPON: self.gate.BARE_HANDS})

    def test_break_down_deduplicates_skips_worn_and_rolls_back_on_save_failure(self):
        before_bytes = self.path.read_bytes()
        # Worn or unknown items do nothing and keep latestItems intact.
        self.rewards.break_down(["11h41w1", "nonexistent"])
        self.assertEqual(self.path.read_bytes(), before_bytes)
        self.assertEqual(self.session.avatar["latestItems"], ["11h41w1", "extra", "art1", "mod1"])
        self.assertEqual(self.notices, [])

        # Save failure rolls back avatar, bags, weapons, moved, and sends zero RPCs.
        before_bags = deepcopy(self.rewards.bags)
        before_weapons = set(self.session.weapons)
        with patch.object(os, "replace", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                self.rewards.break_down(["extra", "extra", "art1", "mod1", "11h41w1"])
        self.assertEqual(self.path.read_bytes(), before_bytes)
        self.assertEqual(self.rewards.bags, before_bags)
        self.assertEqual(set(self.session.weapons), before_weapons)
        self.assertFalse(self.rewards.moved)
        self.assertEqual(self.notices, [])
        self.assertEqual(self.session.avatar["latestItems"], ["11h41w1", "extra", "art1", "mod1"])

        # Retry with duplicate UIDs + worn weapon dismantles each unworn item once.
        self.rewards.break_down(["extra", "extra", "art1", "art1", "mod1", "11h41w1"])
        self.assertNotIn("extra", self.session.weapons)
        self.assertIn("11h41w1", self.session.weapons)
        self.assertEqual(self.session.avatar["items"], {"13": 6, "21": 3})
        # Worn weapon remains in latestItems; dismantled items are removed.
        self.assertIn("11h41w1", self.session.avatar["latestItems"])
        self.assertNotIn("extra", self.session.avatar["latestItems"])
        self.assertNotIn("art1", self.session.avatar["latestItems"])
        self.assertNotIn("mod1", self.session.avatar["latestItems"])

        reopened = self.reopen()
        self.assertNotIn("extra", reopened["Backpack_weaponData"])
        self.assertEqual(reopened["Backpack_artifactFragmentData"], {})
        self.assertEqual(reopened["Backpack_weaponModuleData"], {})
        self.assertEqual(self.session.avatar["items"], {"13": 6, "21": 3})

    def test_break_down_starter_weapon_persists_gone_and_rolls_back_on_error(self):
        # Unequip h41's starter so it can be dismantled.
        self.rewards.put_on("extra", "h41")
        self.session.sent.clear()
        before_bytes = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                self.rewards.break_down(["11h41w1"])
        self.assertEqual(self.path.read_bytes(), before_bytes)
        self.assertNotIn("gone", self.session.avatar)
        self.assertIn("11h41w1", self.session.weapons)
        self.assertEqual(self.notices, [])

        self.rewards.break_down(["11h41w1"])
        self.assertEqual(self.session.avatar["gone"], ["11h41w1"])
        reopened = self.reopen()
        self.assertNotIn("11h41w1", reopened["Backpack_weaponData"])

    def test_seen_rolls_back_on_failure_and_syncs_weapon_cache(self):
        before_bytes = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                self.rewards.seen("extra")
            with self.assertRaises(OSError):
                self.rewards.seen("art1")
        self.assertEqual(self.path.read_bytes(), before_bytes)
        self.assertEqual(self.session.avatar["weapons"]["extra"]["isNew"], 1)
        self.assertIs(self.session.avatar["artifacts"]["art1"]["isNew"], True)
        self.assertEqual(self.notices, [])

        self.rewards.seen("extra")
        self.rewards.seen("art1")
        self.assertEqual(self.session.avatar["weapons"]["extra"]["isNew"], 0)
        self.assertEqual(self.session.weapons["extra"]["isNew"], 0)
        self.assertIs(self.session.avatar["artifacts"]["art1"]["isNew"], False)
        self.assertEqual(len(self.notices), 2)

        # Second call is a no-op.
        after_bytes = self.path.read_bytes()
        self.session.sent.clear()
        self.rewards.seen("extra")
        self.rewards.seen("art1")
        self.assertEqual(self.path.read_bytes(), after_bytes)
        self.assertEqual(self.notices, [])

    def test_break_down_batch_reads_tables_once_and_handles_empty_or_partial_bags(self):
        # Empty list and partial bags are safe no-ops.
        before = self.path.read_bytes()
        self.rewards.break_down([])
        saved_bags = self.rewards.bags
        self.rewards.bags = {"bagWeapon": {}}
        self.rewards.break_down(["art1", "mod1"])
        self.rewards.bags = saved_bags
        self.assertEqual(self.path.read_bytes(), before)

        # Add several artifacts and mods and count live game_table reads across a batch dismantle.
        avatar = self.session.avatar
        for i in range(2, 6):
            avatar["artifacts"][f"art{i}"] = artifact(False)
            self.rewards.bags["bagArtifact"][f"art{i}"] = 1
            avatar["mods"][f"mod{i}"] = mod()
            self.rewards.bags["bagModule"][f"mod{i}"] = 1
        self.db.save()

        counts = {}
        orig_table = self.gate.game_table

        def counted_table(name):
            counts[name] = counts.get(name, 0) + 1
            return orig_table(name)

        with patch.object(self.gate, "game_table", side_effect=counted_table):
            self.rewards.break_down([*(f"art{i}" for i in range(1, 6)), *(f"mod{i}" for i in range(1, 6))])
        self.assertEqual(counts.get("ArtifactModuleLaunchData"), 1)
        self.assertEqual(counts.get("ArtifactLevelExpLaunchData"), 1)
        self.assertEqual(counts.get("WeaponModuleData"), 1)
        self.assertEqual(self.session.avatar["items"], {"13": 20, "21": 15})
        self.assertEqual(self.session.avatar["artifacts"], {})
        self.assertEqual(self.session.avatar["mods"], {})


if __name__ == "__main__":
    unittest.main()
