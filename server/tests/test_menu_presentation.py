"""Check the properties a character card and health bars receive, without a client.

With synthetic player data and stub dependencies, the checkout builds the role
list, picks the active equipment and publishes changes to the health fields.
These checks make no assertions about rendered pixels or input handling.
"""
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]


def load_module(name, **dependencies):
    spec = importlib.util.spec_from_file_location(name, SERVER / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, dependencies):
        spec.loader.exec_module(module)
    return module


def equipment(owner, number):
    role = f"h{number}"
    slots = {"kinetic": f"{owner}-{role}-a"}
    if number == 11:
        slots["energy"] = f"{owner}-{role}-b"
    return {
        "Role_roleData": {role: {"roleId": role, "equips": slots}},
        "Backpack_weaponData": {uid: {"uid": uid, "weaponID": "item-" + uid}
                                for uid in slots.values()},
    }


class PresentationTests(unittest.TestCase):
    def setUp(self):
        self.tables = {
            "RoleData": {"h11": {"isFormal": True, "charid": 101},
                         "h12": {"isFormal": True, "charid": 102}},
            "RoleTeamLevelData": {"3": {"baseHp": 80, "baseShield": 120},
                                  "4": {"baseHp": 95, "baseShield": 145}},
        }
        gate = SimpleNamespace(game_table=lambda name: self.tables.get(name, {}),
                               loadout=equipment, DEFAULT_PREFAB=999)
        self.combat = load_module("combat", gate=gate)
        self.characters = load_module("characters", gate=gate, combat=self.combat,
                                      abilities=SimpleNamespace(), rewards=SimpleNamespace())
        self.player = SimpleNamespace(avatar={"teamLevel": 3, "role": "h11"},
                                      abilities=SimpleNamespace(first=lambda *_: {}))

    def test_selection_and_missing_slot_on_reopen(self):
        cards = self.characters.Characters(self.player)
        for n, appearance in [(11, 101), (12, 102), (11, 101)]:
            with self.subTest(selected=n):
                role = f"h{n}"
                props = cards.props("7", role)
                self.player.weapons = props["Backpack_weaponData"]
                cards.ready(props)
                self.assertEqual(props["Role_roleID"], role)
                self.assertEqual(props["Reliquary_nowReliquaryID"], n)
                self.assertEqual(props["charid"], appearance)
                self.assertEqual(set(props["Role_roleData"]), {"h11", "h12"})
                expected = {"kinetic": f"7-{role}-a"}
                if n == 11:
                    expected["energy"] = "7-h11-b"
                self.assertEqual(props["Equip_weaponUid"], expected)
                self.assertEqual(props["Role_roleData"][role]["equips"], expected)
                for uid in expected.values():
                    self.assertEqual(self.player.weapons[uid]["uid"], uid)

    def test_single_character_view_excludes_other_gear(self):
        props = self.characters.Characters(self.player).props("7", "h12", alone=True)
        self.assertEqual(set(props["Role_roleData"]), {"h12"})
        self.assertEqual(set(props["Backpack_weaponData"]), {"7-h12-a"})

    def test_unequipped_card_clears_previous_selection(self):
        cards = self.characters.Characters(self.player)
        initial = cards.props("7", "h11")
        self.player.weapons = initial["Backpack_weaponData"]
        cards.ready(initial)
        self.assertIn("kinetic", self.player.equipped)
        props = cards.props("7", "h12")
        self.player.weapons = props["Backpack_weaponData"]
        props["Role_roleData"]["h12"]["equips"].clear()
        cards.ready(props)
        self.assertEqual(props["Equip_weaponUid"], {})
        self.assertEqual(self.player.equipped, {})
        self.assertIn("7-h11-a", self.player.weapons)

    def test_bar_values_and_partial_updates(self):
        updates = []
        self.player.avatar_id = object()
        self.player.set_props = lambda who, change: updates.append((who, change.copy()))
        bars = self.combat.Combat(self.player)
        initial = bars.props("h11")
        self.assertEqual((initial["hp"], initial["shield"]), (80, 120))
        self.assertEqual((initial["maxhp"], initial["maxshield"]), (80, 120))
        self.assertEqual(initial["finalValue"]["maxHP"], 80)
        self.assertEqual(initial["finalValue"]["maxShield"], 120)
        bars.show(shield=0)
        bars.show(hp=35)
        self.assertEqual(updates, [(self.player.avatar_id, {"shield": 0}),
                                   (self.player.avatar_id, {"hp": 35})])
        self.assertEqual((bars.life["hp"], bars.life["shield"]), (35, 0))
        self.assertEqual((initial["hp"], initial["shield"]), (80, 120))
        self.player.avatar["teamLevel"] = 4
        refreshed = bars.props("h11")
        self.assertEqual((refreshed["maxhp"], refreshed["maxshield"]), (95, 145))
        self.assertEqual(refreshed["finalValue"]["maxHP"], 95)
        self.assertEqual(refreshed["finalValue"]["maxShield"], 145)

    def test_level_up_bar_refresh_preserves_active_role_and_dead_state(self):
        self.tables["RoleData"]["h308"] = {"isFormal": True, "charid": 100,
                                           "hpAutoRecover": 50.0, "shieldAutoRecover": 125.0}
        self.tables["RoleData"]["h12"].update(hpAutoRecover=88.0, shieldAutoRecover=210.0)
        self.player.characters = SimpleNamespace(role="h12")
        self.player.avatar["role"] = "h12"
        bars = self.combat.Combat(self.player)
        bars.props("h12")
        self.assertEqual(bars.recovery, {"hp": 88.0, "shield": 210.0})
        self.player.avatar["teamLevel"] = 4
        bars.dead = True
        refreshed = bars.props()
        self.assertEqual(bars.recovery, {"hp": 88.0, "shield": 210.0})
        self.assertEqual((refreshed["hp"], refreshed["shield"]), (0.0, 0.0))
        self.assertEqual((refreshed["maxhp"], refreshed["maxshield"]), (95.0, 145.0))
        self.assertEqual(refreshed["finalValue"], {"maxHP": 95.0, "maxShield": 145.0})
        # Without characters, fall back to avatar role, then Wolf default.
        del self.player.characters
        bars.dead = False
        alive = bars.props()
        self.assertEqual(bars.recovery, {"hp": 88.0, "shield": 210.0})
        self.assertEqual((alive["hp"], alive["shield"]), (95.0, 145.0))
        self.player.avatar.pop("role")
        bars.props()
        self.assertEqual(bars.recovery, {"hp": 50.0, "shield": 125.0})


if __name__ == "__main__":
    unittest.main()
