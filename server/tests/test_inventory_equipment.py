"""Offline regression checks for live inventory equip, dismantle, and seen boundaries. -G"""
from copy import deepcopy
import importlib.util
import itertools
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from progress import Conflict
from progress.game import CharacterStore


def load_modules(db):
    tables = {
        "RoleData": {"h41": {"isFormal": True, "charid": 101}, "h42": {"isFormal": True, "charid": 102}},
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
    ids = itertools.count(1)
    gate_stub = SimpleNamespace(
        DB=db,
        DEFAULT_PREFAB=1,
        game_table=lambda key: tables.get(key, {}),
        object_id=lambda: next(ids).to_bytes(4, "big"),
        weapon_record=lambda uid, weapon, now: {"uid": uid, "weaponID": weapon, "isNew": 0},
        weapon_slot=lambda weapon: "energy" if tables["WeaponData"].get(weapon, {}).get("energyType", 1) == 2 else "kinetic",
        loadout=lambda roleid, rel: {
            "Backpack_weaponData": {f"{roleid}h{rel}w1": {"uid": f"{roleid}h{rel}w1", "weaponID": "w1", "isNew": 0}},
            "Role_roleData": {f"h{rel}": {"equips": {"kinetic": f"{roleid}h{rel}w1"}}},
        },
    )
    combat_stub = SimpleNamespace(table=gate_stub.game_table)

    def load(name, deps):
        spec = importlib.util.spec_from_file_location(f"inv_eq_{name}", SERVER / (name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, deps):
            spec.loader.exec_module(mod)
        return mod

    rewards_mod = load("rewards", {"gate": gate_stub, "combat": combat_stub})
    chars_mod = load("characters", {"gate": gate_stub, "combat": combat_stub,
                                    "abilities": SimpleNamespace(), "rewards": rewards_mod})
    return gate_stub, chars_mod, rewards_mod


class InventoryEquipmentTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "characters.json"
        self.db = CharacterStore(self.path)
        self.db.add_avatar({
            "roleid": "11",
            "name": "one",
            "weapons": {
                "extra": {"uid": "extra", "weaponID": "w2", "isNew": 1},
            },
            "artifacts": {
                "art1": {"id": 101, "level": 1, "randAttr": {"7": 10}, "isNew": True},
            },
            "mods": {
                "mod1": {"id": 201, "attr": {"1": 1}},
            },
            "latestItems": ["11h41w1", "extra", "art1", "mod1"],
        })
        self.gate, self.chars_mod, self.rewards_mod = load_modules(self.db)
        self.open_session()

    def open_session(self, db=None):
        if db is not None:
            self.db = db
            self.gate.DB = db
        self.notices = []
        self.quest_events = []
        avatar = self.db.avatars()["11"]
        session = SimpleNamespace(
            avatar_id=b"me",
            avatar=avatar,
            weapons={},
            equipped={},
            ammo={},
            slot="kinetic",
            spaceno=1,
            arrived=True,
            abilities=SimpleNamespace(first=lambda *_: {}, leave=Mock(), become=Mock()),
            combat=SimpleNamespace(props=lambda: {}, recover=Mock()),
            quests=SimpleNamespace(event=lambda name, **kw: self.quest_events.append((name, kw))),
            set_attr=lambda *args: self.notices.append(("set_attr", args)),
            set_props=lambda *args: self.notices.append(("set_props", args)),
            entity_call=lambda *args, **kw: self.notices.append(("entity_call", args)),
            log=lambda *args: self.notices.append(("log", args)),
        )

        def take(slot, uid):
            session.equipped[slot] = (uid, session.weapons[uid]["weaponID"])
            session.ammo[slot] = [uid, session.weapons[uid]["weaponID"], 30, 180]
            self.notices.append(("take", slot, uid))

        session.take = take
        session.characters = self.chars_mod.Characters(session)
        session.rewards = self.rewards_mod.Rewards(session)
        props = session.characters.props("11", "h41")
        props.update(session.rewards.props(props))
        session.weapons = props["Backpack_weaponData"]
        session.characters.ready(props)
        session.ammo = {slot: [uid, wid, 10, 50] for slot, (uid, wid) in session.equipped.items()}
        self.session = session
        self.chars = session.characters
        self.rewards = session.rewards
        self.notices.clear()
        self.quest_events.clear()
        return props

    def reopen(self):
        return self.open_session(CharacterStore(self.path))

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
        self.assertIn(("set_props", (b"me", {"Weapon_usingSlot": ""})), self.notices)

        # After reload, h41's cleared slot stays empty instead of resurrecting a duplicate starter.
        reopened = self.reopen()
        self.assertEqual(reopened["Role_roleData"]["h42"]["equips"], {"kinetic": "11h42w1"})
        self.assertEqual(reopened["Role_roleData"]["h41"]["equips"], {})
        self.assertEqual(reopened["Equip_weaponUid"], {})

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
        self.notices.clear()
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
        self.notices.clear()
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
            avatar["artifacts"][f"art{i}"] = {"id": 101, "level": 1, "randAttr": {"7": 10}, "isNew": False}
            self.rewards.bags["bagArtifact"][f"art{i}"] = 1
            avatar["mods"][f"mod{i}"] = {"id": 201, "attr": {"1": 1}}
            self.rewards.bags["bagModule"][f"mod{i}"] = 1
        self.db.save()

        counts = {}
        orig_table = self.gate.game_table

        def counted_table(name):
            counts[name] = counts.get(name, 0) + 1
            return orig_table(name)

        self.gate.game_table = counted_table
        try:
            self.rewards.break_down([*(f"art{i}" for i in range(1, 6)), *(f"mod{i}" for i in range(1, 6))])
        finally:
            self.gate.game_table = orig_table
        self.assertEqual(counts.get("ArtifactModuleLaunchData"), 1)
        self.assertEqual(counts.get("ArtifactLevelExpLaunchData"), 1)
        self.assertEqual(counts.get("WeaponModuleData"), 1)
        self.assertEqual(self.session.avatar["items"], {"13": 20, "21": 15})
        self.assertEqual(self.session.avatar["artifacts"], {})
        self.assertEqual(self.session.avatar["mods"], {})


if __name__ == "__main__":
    unittest.main()
