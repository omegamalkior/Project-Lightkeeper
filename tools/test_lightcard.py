"""Run with python -I tools/test_lightcard.py. No game files required."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
deps = "bounties bulwark combat cordon enemies gate legacy leviathan missions prey prologue rewards trove"
with patch.dict(sys.modules, {name: Mock() for name in deps.split()}):
    import strikes
    import mutated


class LightCard(unittest.TestCase):
    def setUp(self):
        self.session = Mock(avatar={"items": {"1": 1}, "lightCard": 1}, dungeon=1)
        self.session.strikes.gameplay = 2
        self.game = mutated.Mutated(self.session)
        self.enemy = Mock(prefab_id="common")
        tables = {
            "MutatedShieldGameplayData": {"2": {"mutatedShieldParams": [{"shieldType": 1}]}},
            "MutatedShieldSkillItemData": {"1": {"targetID": 3, "skillID": 4}},
            "TargetListenData": {"3": {"targetValue": 2, "condition": {"damageType": mutated.WEAPON}}},
            "ItemData": {"1": {"name": "Test", "desc": "Two kills"}},
        }
        mutated.combat.table.side_effect = lambda name: tables.get(name, {})
        strikes.course = Mock(return_value=1)
        strikes.rules = Mock(return_value={"enableMutatedShield": True})
        strikes.skills = Mock()
        self.game.begin()
        self.path = ["Task_taskUIControlNodes", "lightcard"]

    def test_kills(self):
        args = self.session.set_attr.call_args.args
        self.assertEqual(args[1], self.path)
        self.assertEqual(args[2]["bbValueList"], [0])
        row = args[2]["startDataJs"]["bbList"][0]
        self.assertEqual((row["style1_type"], row["value"]), (3, 2))
        self.session.set_attr.reset_mock()
        self.game.killed(self.enemy, 123)
        self.session.set_attr.assert_not_called()
        self.game.killed(self.enemy, "gun")
        self.session.set_attr.assert_any_call(self.session.avatar_id, self.path + ["bbValueList"], [1.0])
        self.game.killed(self.enemy, "gun")
        self.session.set_attr.assert_called_with(self.session.avatar_id, self.path, None)
        self.assertTrue(self.game.ready)
        strikes.skills.assert_called_once()

    def test_timeout(self):
        self.game.since = 1
        self.game.on[5] = [100, 100]
        self.session.places = {}
        self.game.tick(2 + mutated.PATIENCE)
        self.session.set_attr.assert_called_with(self.session.avatar_id, self.path, None)
        self.assertTrue(self.game.ready)

    def test_leave(self):
        self.game.leave()
        self.session.set_attr.assert_called_with(self.session.avatar_id, self.path, None)
        strikes.skills.assert_not_called()

    def test_plain_strike(self):
        game = strikes.Strikes.__new__(strikes.Strikes)
        game.session = self.session
        game.tell({"title": "Example", "text": "Example.Step"})
        args = self.session.set_attr.call_args.args
        self.assertEqual(args[1][-1], "Step")
        self.assertEqual(args[2]["startDataJs"]["bbList"][0]["style1_type"], 0)


if __name__ == "__main__":
    unittest.main()
