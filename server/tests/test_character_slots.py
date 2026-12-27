"""Offline slot changes with synthetic characters and weapon records. -A"""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

SERVER = Path(__file__).resolve().parents[1]
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))

from progress import Conflict
from progress.game import CharacterStore, GameProfile

from _session_fixture import make_session, serve_tables, use_loop, use_server


class CharacterSlotTest(unittest.TestCase):
    def setUp(self):
        self.gate = gate = use_server(self)
        spaces = {"1": {}, "2": {"NonCombatArea": True}}
        serve_tables(self, gate, {"ReliquaryData": {"41": {"weaponID": "special"}}, "SpaceData": spaces,
                                  "WeaponData": {uid: {"itemID": uid} for uid in "ABC"}})
        use_loop(self)
        # A store without transactions: the characters save through its save() then, and undo what a failed one left
        self.db = gate.DB = SimpleNamespace(save=Mock())
        self.save = gate.DB.save
        self.weapons = {uid: gate.weapon_record(uid, uid.upper(), 0) for uid in ("a", "b", "c")}
        self.view = {"Weapon_usingSlot": "energy", "Backpack_weaponData": self.weapons, "Role_roleData": {
            "h41": {"equips": {"kinetic": "a", "energy": "b"}},
            "h42": {"equips": {"kinetic": "c"}},
            "h43": {"equips": {}},
            "h44": {"equips": {"energy": "missing"}}}}

        def update(me, path, value):
            target = self.view
            for key in path[:-1]:
                target = target.setdefault(key, {})
            if value is None:
                target.pop(path[-1], None)
            else:
                target[path[-1]] = value

        # A real session of the server: every part that a change of character or weapon tells is there. What it would send
        # goes into the view, as the client would keep it; its own handling of ammunition is a model of three lines
        self.drawn = []
        self.actor = s = make_session(gate, {"roleid": "11", "role": "h41"}, weapons=self.weapons,
                                      ammo={"energy": "b"}, slot="energy", spaceno=1, arrived=True)
        s.set_attr, s.set_props, s.entity_call = update, lambda me, fields: self.view.update(fields), Mock()
        s.arm, s.draw = lambda: s.ammo.update(s.equipped), lambda slot: self.drawn.append(s.ammo[slot])
        for part, names in ((s.abilities, ("leave", "become", "hold")), (s.quests, ("event",))):
            for name in names:
                setattr(part, name, Mock(wraps=getattr(part, name)))

        def take_weapon(slot, uid):
            s.equipped[slot] = uid, s.weapons[uid]["weaponID"]
            if s.ammo:
                s.ammo[slot] = s.equipped[slot]
                if slot == s.slot:
                    s.draw(slot)

        s.take = take_weapon
        self.chars = s.characters
        self.chars.role = "h41"
        self.chars.ready(self.view)  # the login (avatar_login): the characters first, then what the other parts know of them
        self.view.update(**s.relics.props(self.view), **s.artifacts.login(), **s.wardrobe.props(self.view))

    def log_in(self, store):
        """The server's own store, with the player's character in it as a login leaves it: the parts have their records of
        him, and all of it is saved."""
        self.gate.DB = store
        self.actor.avatar = store.avatars()["11"]
        self.actor.relics.measure(tell=False)
        store.save()

    def test_shorter_loadout_then_back(self):
        original = dict(self.view["Equip_weaponUid"])
        self.chars.take("h42")
        self.assertEqual(self.view["Equip_weaponUid"], {"kinetic": "c"})
        self.assertEqual(self.actor.equipped, {"kinetic": ("c", "C")})
        self.assertNotEqual(self.actor.slot, "energy")
        self.assertNotEqual(self.view["Weapon_usingSlot"], "energy")
        self.assertEqual(self.drawn, [("c", "C")])
        self.chars.take("h41")
        self.assertEqual(self.view["Equip_weaponUid"], original)
        self.assertEqual(self.actor.equipped["energy"], ("b", "B"))
        self.assertEqual(self.save.call_count, 2)

    def test_empty_then_rearmed(self):
        self.chars.take("h43")
        self.assertEqual(self.view["Equip_weaponUid"], {})
        self.assertEqual(self.actor.equipped, {})
        self.assertEqual(self.actor.ammo, {})
        self.assertEqual(self.actor.slot, "")
        self.assertEqual(self.view["Weapon_usingSlot"], "")
        self.assertEqual(self.drawn, [])
        self.actor.abilities.become.assert_called_once_with("h43", None)
        self.chars.take("h42")
        self.assertEqual(self.drawn, [("c", "C")])

    def test_missing_record_is_not_a_weapon(self):
        self.assertEqual(self.view["Role_roleData"]["h44"]["equips"], {})
        self.chars.take("h44")
        self.assertEqual(self.view["Equip_weaponUid"], {})
        self.assertEqual(self.drawn, [])

    def test_noncombat_stays_unarmed(self):
        self.actor.spaceno = 2
        self.actor.ammo.clear()
        self.chars.take("h43")
        self.chars.take("h42")
        self.assertEqual(self.actor.ammo, {})
        self.assertEqual(self.drawn, [])
        self.assertEqual(self.view["Equip_weaponUid"], {"kinetic": "c"})

    def test_before_area_arrival_waits_to_arm(self):
        self.actor.arrived = False
        del self.actor.spaceno
        self.actor.ammo.clear()
        self.chars.take("h43")
        self.chars.take("h42")
        self.assertEqual(self.actor.ammo, {})
        self.assertEqual(self.drawn, [])

    def test_switching_in_transit_does_not_draw(self):
        self.actor.arrived = False
        self.chars.take("h42")
        self.assertEqual(self.actor.ammo, {})
        self.assertEqual(self.drawn, [])

    def test_unchanged_equipment_stays_on_its_own_card(self):
        self.chars.take("h42")
        self.assertEqual(self.view["Role_roleData"]["h41"]["equips"], {"kinetic": "a", "energy": "b"})
        self.assertEqual(self.view["Role_roleData"]["h42"]["equips"], {"kinetic": "c"})
        # only the choice is saved, no weapon moves to another card (the other parts keep records of their own in the avatar)
        self.assertEqual((self.actor.avatar["roleid"], self.actor.avatar["role"]), ("11", "h42"))
        self.assertNotIn("equips", self.actor.avatar)

    def test_current_and_unknown_characters_do_nothing(self):
        old = dict(self.view["Equip_weaponUid"])
        self.chars.take("h41")
        self.chars.take("h99")
        self.assertEqual(self.view["Equip_weaponUid"], old)
        self.save.assert_not_called()
        self.actor.abilities.leave.assert_not_called()

    def test_single_character_entry_drops_previous_roster(self):
        self.actor.avatar = {"roleid": "22"}
        self.chars.props(22, "h41", alone=True)
        self.chars.take("h42")
        self.assertEqual(self.chars.role, "h41")
        self.assertEqual(self.chars.equips, {})
        self.assertEqual(self.actor.equipped, {})
        self.assertEqual(self.actor.ammo, {})
        self.assertEqual(self.actor.slot, "")
        self.save.assert_not_called()

    def test_checkpoint_ammo_survives_only_for_its_owner(self):
        self.chars.props(11, "h41", alone=True)
        self.actor.ammo = {"kinetic": "checkpoint"}
        self.actor.slot = "kinetic"
        self.chars.props("11", "h41", alone=True)
        self.assertEqual(self.actor.ammo, {"kinetic": "checkpoint"})
        self.assertEqual(self.actor.slot, "kinetic")
        self.actor.avatar = {"roleid": "22"}
        self.chars.props(22, "h41", alone=True)
        self.assertEqual(self.actor.ammo, {})
        self.assertEqual(self.actor.slot, "")

    def test_profile_selection_changes_both_views_together(self):
        play = {"character": 41, "other": "keep"}
        def transact(uid, edit):
            self.assertEqual(uid, "11")
            fields = {"avatar": self.actor.avatar.copy(), "play": play.copy()}
            self.assertTrue(edit(SimpleNamespace(system=fields.__getitem__)))
            self.actor.avatar.update(fields["avatar"])
            play.update(fields["play"])
            return True
        self.db.profile = SimpleNamespace(transact=Mock(side_effect=transact))
        self.chars.take("h42")
        self.assertEqual(self.actor.avatar["role"], "h42")
        self.assertEqual(play, {"character": 42, "other": "keep"})
        self.db.profile.transact.assert_called_once()
        self.save.assert_not_called()

    def test_rejected_selection_keeps_character_and_equipment(self):
        self.db.profile = SimpleNamespace(transact=Mock(return_value=False))
        self.chars.take("h42")
        self.assertEqual(self.chars.role, "h41")
        self.assertEqual(self.actor.avatar["role"], "h41")
        self.assertEqual(self.actor.equipped["energy"], ("b", "B"))
        self.actor.abilities.leave.assert_not_called()
        self.save.assert_not_called()

    def test_failed_save_does_not_leave_a_partial_switch(self):
        for present in (True, False):
            with self.subTest(present=present):
                if not present:
                    self.actor.avatar.pop("role")
                previous = self.actor.avatar.copy()
                self.save.side_effect = OSError("write failed")
                with self.assertRaises(OSError):
                    self.chars.take("h42")
                self.assertEqual(self.chars.role, "h41")
                self.assertEqual(self.actor.avatar, previous)
                self.actor.abilities.leave.assert_not_called()

    def test_equip_transfer_from_active_into_empty_slot_clears_slot_and_draws_remaining(self):
        self.actor.ammo = {"kinetic": ("a", "A"), "energy": ("b", "B")}
        self.actor.slot = self.view["Weapon_usingSlot"] = "kinetic"
        self.chars.equip("h43", "kinetic", "a")
        self.assertEqual(self.chars.equips["h43"], {"kinetic": "a"})
        self.assertEqual(self.chars.equips["h41"], {"energy": "b"})
        self.assertEqual(self.view["Role_roleData"]["h43"]["equips"], {"kinetic": "a"})
        self.assertEqual(self.view["Role_roleData"]["h41"]["equips"], {"energy": "b"})
        self.assertEqual(self.view["Equip_weaponUid"], {"energy": "b", "superability": "11h41relic"})
        self.assertEqual(self.actor.equipped, {"energy": ("b", "B")})
        self.assertEqual(self.actor.ammo, {"energy": ("b", "B")})
        self.assertEqual(self.actor.slot, "")
        self.assertEqual(self.view["Weapon_usingSlot"], "")
        self.assertEqual(self.drawn, [("b", "B")])
        self.assertEqual(self.actor.avatar["equips"], {"h43": {"kinetic": "a"}, "h41": {"kinetic": ""}})
        # once for the weapons, before anybody is told, and once more for the highest Power that the character has had
        # (Relics.measure)
        self.assertEqual(self.save.call_count, 2)
        self.actor.quests.event.assert_called_once_with("ChangeEquip", itemID="A")

    def test_equip_transfer_last_weapon_leaves_active_unarmed_and_rearms_only_in_combat(self):
        self.chars.take("h42")
        self.drawn.clear()
        self.save.reset_mock()
        self.actor.abilities.hold.reset_mock()  # the new character has taken his weapon into his hands
        self.actor.slot = self.view["Weapon_usingSlot"] = "kinetic"
        self.chars.equip("h43", "kinetic", "c")
        self.assertEqual(self.chars.equips["h42"], {})
        self.assertEqual(self.actor.equipped, {})
        self.assertEqual(self.actor.ammo, {})
        self.assertEqual(self.actor.slot, "")
        self.assertEqual(self.view["Weapon_usingSlot"], "")
        self.assertEqual(self.drawn, [])
        self.actor.abilities.hold.assert_called_once_with(None)
        # Re-equipping an empty active character in a non-combat area stays unarmed.
        self.actor.spaceno = 2
        self.chars.equip("h42", "kinetic", "a")
        self.assertEqual(self.actor.equipped, {"kinetic": ("a", "A")})
        self.assertEqual(self.actor.ammo, {})
        self.assertEqual(self.drawn, [])
        # Transfer away again, then re-equip in a combat area to arm and draw.
        self.chars.equip("h41", "kinetic", "a")
        self.actor.spaceno = 1
        self.chars.equip("h42", "kinetic", "a")
        self.assertEqual(self.actor.ammo, {"kinetic": ("a", "A")})
        self.assertEqual(self.drawn, [("a", "A")])

    def test_equip_save_failure_and_rejection_keep_roster_and_client_unchanged(self):
        for present in (True, False):
            with self.subTest(present=present):
                if present:
                    self.actor.avatar["equips"] = {"h41": {"kinetic": "a"}}
                else:
                    self.actor.avatar.pop("equips", None)
                before_avatar = deepcopy(self.actor.avatar)
                before_equips = {r: dict(slots) for r, slots in self.chars.equips.items()}
                before_equipped = dict(self.actor.equipped)
                self.actor.entity_call.reset_mock()
                self.actor.quests.event.reset_mock()
                self.save.side_effect = OSError("write failed")
                with self.assertRaises(OSError):
                    self.chars.equip("h42", "kinetic", "a")
                self.assertEqual(self.chars.equips, before_equips)
                self.assertEqual(self.actor.equipped, before_equipped)
                self.assertEqual(self.actor.avatar, before_avatar)
                self.actor.entity_call.assert_not_called()
                self.actor.quests.event.assert_not_called()
        self.save.side_effect = None
        self.save.reset_mock()
        self.db.profile = SimpleNamespace(transact=Mock(return_value=False))
        self.chars.equip("h42", "kinetic", "a")
        self.assertEqual(self.chars.equips["h41"]["kinetic"], "a")
        self.assertEqual(self.chars.equips["h42"]["kinetic"], "c")
        self.actor.entity_call.assert_not_called()
        self.actor.quests.event.assert_not_called()
        self.save.assert_not_called()

    def test_equip_ignores_unknown_missing_and_unchanged(self):
        self.chars.equip("h99", "kinetic", "a")
        self.chars.equip("h41", "kinetic", "missing")
        self.chars.equip("h41", "kinetic", "a")
        self.save.assert_not_called()
        self.actor.entity_call.assert_not_called()
        self.actor.quests.event.assert_not_called()

    def test_equip_persists_with_character_store_rejects_conflict_and_recovers_previous(self):
        with tempfile.TemporaryDirectory() as folder:
            disk = Path(folder) / "gate_db.json"
            store = self.gate.GateDb(str(disk))
            store.add_avatar({"roleid": "11", "role": "h41"})
            self.log_in(store)
            self.actor.ammo = {"kinetic": ("a", "A"), "energy": ("b", "B")}
            self.actor.slot = self.view["Weapon_usingSlot"] = "kinetic"
            before = disk.read_bytes()
            self.chars.equip("h43", "kinetic", "a")
            reopened = CharacterStore(disk)
            self.assertEqual(reopened.avatars()["11"]["equips"], {"h43": {"kinetic": "a"}, "h41": {"kinetic": ""}})
            recovered = Path(folder) / "recovered.json"
            GameProfile.recover_to(disk, recovered)
            self.assertEqual(recovered.read_bytes(), before)
            # Competing writer invalidates the stale session before another swap.
            peer = CharacterStore(disk)
            peer.award_team_xp("11", "peer-event", 25)
            after_peer = disk.read_bytes()
            self.actor.entity_call.reset_mock()
            self.actor.quests.event.reset_mock()
            with self.assertRaises(Conflict):
                self.chars.equip("h42", "kinetic", "a")
            self.assertEqual(disk.read_bytes(), after_peer)
            self.assertEqual(self.chars.equips["h43"], {"kinetic": "a"})
            self.assertEqual(self.chars.equips["h42"], {"kinetic": "c"})
            self.actor.entity_call.assert_not_called()
            self.actor.quests.event.assert_not_called()

    def test_duplicate_carriers_clear_extra_holders_without_recreating_duplicates(self):
        # Legacy duplicate: h41, h42 and h44 all hold "a". Equipping "a" on h42 clears h41 and h44.
        self.chars.equips["h42"]["kinetic"] = "a"
        self.chars.equips["h44"]["kinetic"] = "a"
        self.actor.ammo = {"kinetic": ("a", "A"), "energy": ("b", "B")}
        self.actor.slot = self.view["Weapon_usingSlot"] = "kinetic"
        self.chars.equip("h42", "kinetic", "a")
        self.assertEqual(self.chars.equips["h42"], {"kinetic": "a"})
        self.assertEqual(self.chars.equips["h41"], {"energy": "b"})
        self.assertEqual(self.chars.equips["h44"], {})
        self.assertEqual(self.actor.avatar["equips"],
                         {"h42": {"kinetic": "a"}, "h41": {"kinetic": ""}, "h44": {"kinetic": ""}})
        # Triple duplicate swap: only the first prior holder receives h42's previous weapon "c".
        self.chars.equips["h41"]["kinetic"] = "a"
        self.chars.equips["h44"]["kinetic"] = "a"
        self.chars.equips["h42"]["kinetic"] = "c"
        self.actor.entity_call.reset_mock()
        self.chars.equip("h42", "kinetic", "a")
        self.assertEqual(self.chars.equips["h42"], {"kinetic": "a"})
        self.assertEqual(self.chars.equips["h41"], {"kinetic": "c", "energy": "b"})
        self.assertEqual(self.chars.equips["h44"], {})
        self.assertEqual(
            [c.args for c in self.actor.entity_call.call_args_list],
            [("Role.SwitchRoleEquip", "h42", "kinetic", "c", "a"),
             ("Role.SwitchRoleEquip", "h41", "kinetic", "a", "c"),
             ("Role.SwitchRoleEquip", "h44", "kinetic", "a", None)],
        )

    def test_switch_and_equip_succeed_when_profile_already_matches_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            disk = Path(folder) / "gate_db.json"
            store = self.gate.GateDb(str(disk))
            store.add_avatar({"roleid": "11", "role": "h41",
                              "equips": {"h43": {"kinetic": "a"}, "h41": {"kinetic": ""}}})
            store.profile.transact("11", lambda d: (d.system("play").__setitem__("character", 41), True)[1])
            self.log_in(store)
            # Simulates DRGATE_RELIQUARY=42 login when disk already holds role=h41, character=41.
            self.chars.role = "h42"
            self.chars.wear()
            before = disk.read_bytes()
            self.chars.take("h41")
            self.assertEqual(self.chars.role, "h41")
            self.assertEqual(disk.read_bytes(), before)
            # Equip when disk already holds the exact target assignments must still apply locally.
            self.chars.equip("h43", "kinetic", "a")
            self.assertEqual(self.chars.equips["h43"], {"kinetic": "a"})
            self.assertEqual(self.chars.equips["h41"], {"energy": "b"})
            self.assertEqual(disk.read_bytes(), before)

    def test_malformed_saved_equips_recovers_and_rolls_back_cleanly(self):
        self.actor.avatar["equips"] = {"h41": None, "h42": {"kinetic": "c"}}
        self.save.side_effect = OSError("disk full")
        with self.assertRaises(OSError):
            self.chars.equip("h42", "kinetic", "a")
        self.assertEqual(self.actor.avatar["equips"], {"h41": None, "h42": {"kinetic": "c"}})
        self.save.side_effect = None
        self.chars.equip("h42", "kinetic", "a")
        self.assertEqual(self.actor.avatar["equips"], {"h42": {"kinetic": "a"}, "h41": {"kinetic": "c"}})


if __name__ == "__main__":
    unittest.main()
