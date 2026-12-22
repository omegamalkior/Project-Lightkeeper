"""Pure producer and HUD tests. The fixtures deliberately reproduce the old reselection."""
import copy
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import haven_chest as chest
from loot import grant_primary_once, ProfileRewards, TeamRewards


class LegacyWriter:
    """Test double only. No game files, protocol or disk access."""
    def __init__(self):
        self.data = {"avatars": {"11": {}, "22": {}}}
        self.writes = 0

    def grant_and_equip_primary(self, role, character, copy_id, definition):
        state = self.data.setdefault("equipment_v1", {}).setdefault(role, {})
        state.setdefault("weapons", {})[copy_id] = definition
        state.setdefault("primary", {})[str(character)] = copy_id
        self.writes += 1

    def award_team_xp(self, role, key, amount):
        team = self.data.setdefault("team_progress", {}).setdefault(role, {})
        team.setdefault("receipts", {})[key] = amount
        team["xp"] = team.get("xp", 0) + amount
        self.writes += 1


class RewardTests(unittest.TestCase):
    def setUp(self):
        self.db = LegacyWriter()
        self.page = bytearray(chest.PAGE.size)
        now = time.monotonic()
        self.actor = chest.Visit("11", b"actor", chest.HAVEN, now, now, chest.LANDING)
        self.sessions = {1: self.actor}
        self.hud = chest.Chest(TeamRewards(self.db), self.sessions, self.page)
        self.hud.tick()

    def press(self, version=None):
        chest.WORD.pack_into(self.page, 4, self.hud.version if version is None else version)
        self.hud.tick()

    def test_retry_after_swap_never_reaches_old_equip_handler(self):
        self.assertTrue(grant_primary_once(self.db, 11, 10, "a", 401))
        self.assertTrue(grant_primary_once(self.db, 11, 10, "b", 401))
        for character in (10, 20):
            self.assertFalse(grant_primary_once(self.db, 11, character, "a", 401))
        state = self.db.data["equipment_v1"]["11"]
        self.assertEqual(state["weapons"], {"a": 401, "b": 401})
        self.assertEqual(state["primary"], {"10": "b"})
        self.assertEqual(self.db.writes, 2)
        self.assertTrue(grant_primary_once(self.db, 22, 10, "a", 401))

    def test_missing_or_conflicting_award_never_announced(self):
        grant_primary_once(self.db, 11, 10, "a", 401)
        for args in [(11, 10, "a", 402), (11, 10, "", 401), (11, 10, "a", True),
                     (11, 0, "a", 401), (99, 10, "a", 401)]:
            with self.assertRaises(ValueError):
                grant_primary_once(self.db, *args)
        with patch.object(self.db, "grant_and_equip_primary", return_value=None):
            with self.assertRaises(RuntimeError):
                grant_primary_once(self.db, 11, 10, "b", 402)
        self.assertEqual(self.db.writes, 1)

    def test_fresh_movement_and_one_present_player_are_required(self):
        self.assertEqual(self.hud.state[1], chest.READY)
        self.sessions[2] = copy.copy(self.actor)
        self.press()
        self.assertEqual(self.hud.state[1], chest.HIDDEN)
        del self.sessions[2]
        for change in ({"chest_space": 0}, {"chest_position": (900, 0, 0)},
                       {"chest_position": (float("nan"), 0, 0)}, {"avatar_id": b""},
                       {"chest_seen": 0.0}, {"chest_position": None}, {"chest_role": "33"}):
            with patch.multiple(self.actor, **change):
                self.press()
                self.assertEqual(self.hud.state[1], chest.HIDDEN)
        self.assertEqual(self.db.writes, 0)

    def test_role_switch_and_reused_mapping_invalidate_previous_clicks(self):
        old = self.hud.version
        self.actor.chest_role = "22"
        self.press(old)
        self.assertEqual(self.db.writes, 0)
        self.press()
        self.actor.chest_role = "11"
        self.hud.tick()
        old = self.hud.version
        self.hud = chest.Chest(TeamRewards(self.db), self.sessions, self.page)
        self.hud.tick()
        self.press(old)
        self.assertEqual(set(self.db.data["team_progress"]), {"22"})
        self.press()
        for _ in range(20):
            self.press()
        self.assertEqual(self.db.writes, 2)

    def test_save_failure_allows_retry_and_reopens_with_stored_amount(self):
        with patch.object(self.db, "award_team_xp", side_effect=OSError("test disk full")):
            self.press()
        self.assertEqual(self.hud.state[1], chest.RETRY)
        self.assertEqual(self.db.writes, 0)
        self.press()
        self.assertEqual(self.hud.state[1], chest.OPENED)
        restored = LegacyWriter()
        restored.data = copy.deepcopy(self.db.data)
        with patch.object(chest, "XP", 99):
            self.hud = chest.Chest(TeamRewards(restored), self.sessions, self.page)
            self.hud.tick()
            self.press()
        self.assertEqual(self.hud.state[1:], (chest.OPENED, 100))
        self.assertEqual(restored.writes, 0)

    def test_failed_or_corrupt_receipt_cannot_trigger_another_grant(self):
        with patch.object(self.db, "award_team_xp", return_value=False):
            self.press()
        self.assertEqual(self.hud.state[1], chest.STALE)
        for bad in (None, 0, True, "100", -1):
            self.db.data["team_progress"] = {"11": {"receipts": {chest.RECEIPT: bad}}}
            self.press()
            self.assertEqual(self.hud.state[1], chest.STALE)
        self.assertEqual(self.db.writes, 0)

    def test_standalone_profile_stages_credit_and_amount_together(self):
        profile, draft = Mock(), Mock()
        amounts = {}
        draft.system.return_value = amounts
        profile.apply_once.side_effect = lambda role, section, key, change: change(draft)
        credit = Mock(return_value=False)
        store = ProfileRewards(profile, credit)
        self.assertFalse(store.award("11", chest.RECEIPT, 100))
        self.assertEqual(amounts, {})
        credit.return_value = True
        self.assertTrue(store.award("11", chest.RECEIPT, 100))
        credit.assert_called_with(draft, 100)
        self.assertEqual(amounts, {chest.RECEIPT: 100})


if __name__ == "__main__":
    unittest.main()
