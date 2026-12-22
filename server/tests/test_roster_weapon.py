"""Offline regression for the Haven override with optional equipment. -AA"""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mission import session_class


class Capture:
    def area_create(self, cls, props):
        return props, getattr(self, "primary_weapon", None)


class RosterWeaponTest(unittest.TestCase):
    def setUp(self):
        self.db = SimpleNamespace()
        gate = SimpleNamespace(GateSession=Capture, DB=self.db)
        self.session = session_class(gate, SimpleNamespace(reward=22))()
        self.session.role = "7"
        self.session.progress = lambda: {"equipped": True, "unlocked": 22}
        self.initial = {"Reliquary_nowReliquaryID": 11}

    def test_final_character_at_creation(self):
        for selected in (("second", 2), None):
            with self.subTest(selected=selected):
                self.session.primary_weapon = ("first", 1)
                self.db.primary_weapon = Mock(return_value=selected)
                props, weapon = self.session.area_create("PlayerAvatar", self.initial)
                self.assertEqual(props, {"Reliquary_nowReliquaryID": 22})
                self.assertEqual(weapon, selected)
                self.db.primary_weapon.assert_called_once_with("7", 22)
                self.assertEqual(self.initial["Reliquary_nowReliquaryID"], 11)

    def test_no_equipment_extension(self):
        props, _ = self.session.area_create("PlayerAvatar", self.initial)
        self.assertEqual(props["Reliquary_nowReliquaryID"], 22)
        self.assertFalse(hasattr(self.session, "primary_weapon"))

    def test_non_avatar_and_unequipped_leave_loadout_alone(self):
        self.db.primary_weapon = Mock()
        self.session.primary_weapon = ("first", 1)
        self.session.area_create("Other", {})
        self.session.progress = lambda: {"equipped": False, "unlocked": 22}
        props, weapon = self.session.area_create("PlayerAvatar", self.initial)
        self.assertEqual((props, weapon), (self.initial, ("first", 1)))
        self.db.primary_weapon.assert_not_called()


if __name__ == "__main__":
    unittest.main()
