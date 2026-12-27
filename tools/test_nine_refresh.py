"""Run with python -I tools/test_nine_refresh.py. Synthetic perk pools only."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
with patch.dict(sys.modules, {name: Mock() for name in "combat gate gifts missions rewards strikes".split()}):
    import nine


class Refresh(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.game = nine.Nine(self.session)
        self.session.nine = self.game
        self.game.tower, self.game.level, self.game.rooms = 1, 1, [1, 2]
        nine.tower = Mock(return_value={"perkpool": [[1], [1]]})
        nine.chaos = Mock(return_value=False)
        self.pool = {str(i): {"weight": i} for i in range(1, 8)}
        tables = {"DungeonCrawlPerkData": {"1": self.pool}, "DungeonCrawlPerkUpData": {}}
        nine.combat.table.side_effect = lambda name: tables.get(name, {})

    def roll(self):
        nine.Handlers.cs_DungeonCrawl__RollPerk(self.session, 0)

    def test_refresh_then_select(self):
        self.game.choose()
        before = self.game.choice
        self.session.set_props.reset_mock()
        self.roll()
        self.assertEqual(len(self.game.choice), 3)
        self.assertTrue(before.keys().isdisjoint(self.game.choice))
        self.session.set_props.assert_called_once_with(self.session.avatar_id, {
            "DungeonCrawl_chosePerks": self.game.choice, "DungeonCrawl_curPerkRollCnt": 1})
        self.game.select(next(iter(before)))
        self.assertFalse(self.game.perks)
        self.game.select(next(iter(self.game.choice)))
        self.assertEqual(len(self.game.perks), 1)
        self.assertFalse(self.game.choice)
        self.assertTrue(self.game.wait)

    def test_no_window_and_limit(self):
        self.roll()
        self.session.set_props.assert_not_called()
        self.game.choose()
        self.roll()
        after = self.game.choice
        self.game.choose()
        self.roll()
        self.assertIs(self.game.choice, after)
        self.game.select(next(iter(after)))
        self.game.wait, self.game.level = None, 2
        self.game.choose()
        self.assertEqual(self.game.rolls, 0)
        self.roll()
        self.assertEqual(self.game.rolls, 1)

    def test_small_pool(self):
        self.game.perks = {str(i): str(i) for i in range(5, 8)}
        self.game.choose()
        before = self.game.choice
        self.roll()
        self.assertEqual(len(before.keys() & self.game.choice.keys()), 2)
        self.assertTrue(self.game.choice.keys().isdisjoint(self.game.perks))

    def test_exhausted_pool(self):
        self.game.perks = {str(i): str(i) for i in range(3, 8)}
        self.game.choose()
        self.roll()
        self.assertEqual(self.game.choice, {"1": "1", "2": "2"})
        self.assertEqual(self.game.rolls, 0)
        self.pool.clear()
        self.roll()
        self.assertEqual(len(self.game.choice), 2)

    def test_better_forms(self):
        """After a room without a pool: two of his own, and a refresh brings the others."""
        with patch.object(nine, "mode", return_value=nine.ORDER), patch.object(nine, "grown", side_effect=lambda root, own=None: root + "+"):
            nine.tower.return_value = {"perkpool": [[-1], [1]]}
            self.game.perks = {str(i): str(i) for i in range(1, 5)}
            self.game.choose()
            before = self.game.choice
            self.assertEqual(len(before), nine.BETTER)
            self.roll()
            self.assertEqual(len(self.game.choice), nine.BETTER)
            self.assertTrue(before.keys().isdisjoint(self.game.choice))


if __name__ == "__main__":
    unittest.main()
