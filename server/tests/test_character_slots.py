"""Offline slot changes with synthetic characters and weapon records. -A"""
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class CharacterSlotTest(unittest.TestCase):
    def setUp(self):
        spaces = {"1": {}, "2": {"NonCombatArea": True}}
        tables = {"RoleData": {}, "ReliquaryData": {"41": {"weaponID": "special"}}, "SpaceData": spaces}
        gate = SimpleNamespace(DB=SimpleNamespace(save=Mock()), DEFAULT_PREFAB=1,
                               loadout=lambda uid, role: {"Backpack_weaponData": {},
                                   "Role_roleData": {f"h{role}": {"equips": {}}}},
                               weapon_record=lambda uid, weapon, now: {"weaponID": weapon})
        with patch.dict(sys.modules, gate=gate, combat=SimpleNamespace(table=tables.__getitem__),
                        abilities=SimpleNamespace(), rewards=SimpleNamespace()):
            module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "characters.py"))
        self.db = gate.DB
        self.save = gate.DB.save
        self.weapons = {uid: {"weaponID": uid.upper()} for uid in ("a", "b", "c")}
        self.view = {"Weapon_usingSlot": "energy", "Backpack_weaponData": self.weapons, "Role_roleData": {
            "h41": {"equips": {"kinetic": "a", "energy": "b"}},
            "h42": {"equips": {"kinetic": "c"}},
            "h43": {"equips": {}},
            "h44": {"equips": {"energy": "missing"}}}}

        def update(me, path, value):
            table, key = path
            if value is None:
                self.view[table].pop(key, None)
            else:
                self.view[table][key] = value

        self.drawn = []
        self.actor = s = SimpleNamespace(
            avatar_id=1, avatar={"roleid": "11", "role": "h41"}, weapons=self.weapons,
            ammo={"energy": "b"}, slot="energy", spaceno=1, arrived=True,
            abilities=SimpleNamespace(first=lambda *args: {}, leave=Mock(), become=Mock()),
            combat=SimpleNamespace(recover=Mock()), set_attr=update, entity_call=Mock(),
            set_props=lambda me, fields: self.view.update(fields),
            arm=lambda: s.ammo.update(s.equipped), draw=lambda slot: self.drawn.append(s.ammo[slot]))
        self.chars = module["Characters"](s)
        self.chars.role = "h41"
        self.chars.ready(self.view)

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
        self.assertEqual(self.actor.avatar, {"roleid": "11", "role": "h42"})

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


if __name__ == "__main__":
    unittest.main()
