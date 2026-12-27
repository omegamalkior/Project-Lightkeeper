"""Run with python -I tools/test_cordon_bests.py. Uses synthetic scores and no game files."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
with patch.dict(sys.modules, {name: Mock() for name in ("combat", "gate", "season")}):
    import cordon


class PersonalBests(unittest.TestCase):
    def setUp(self):
        self.session = Mock(avatar={})
        self.session.characters.role = "one"
        self.game = cordon.Cordon(self.session)
        cordon.period = Mock(return_value=1)
        cordon.grades = Mock(return_value=[100, 200, 300])
        cordon.combat.table.return_value = {}
        cordon.gate.DB.save.reset_mock()

    def finish(self, score, tower=1, level=1):
        self.game.wish = tower, level
        self.game.count = Mock(return_value=score)
        return self.game.won()

    def test_existing_save_and_relogin(self):
        tower = self.game.state()["towers"]["1"]
        tower["passed"] = 2
        self.assertTrue(self.finish(210))
        cordon.gate.DB.save.assert_called_once()
        self.session.avatar = json.loads(json.dumps(self.session.avatar))
        self.game = cordon.Cordon(self.session)
        self.session.characters.role = "two"
        for score in (100, 210):
            self.finish(score)
            self.assertEqual(self.game.state()["towers"]["1"]["best"]["1"], {"score": 210, "role": "one"})
        self.finish(300)
        self.assertEqual(self.game.state()["towers"]["1"]["best"]["1"], {"score": 300, "role": "two"})
        self.assertNotIn("best", self.game.levels()[1])

    def test_failed_run(self):
        self.assertFalse(self.finish(99))
        self.assertNotIn("best", self.game.state()["towers"]["1"])
        cordon.gate.DB.save.assert_not_called()

    def test_towers_stages_and_cycles(self):
        self.finish(120)
        self.finish(250, tower=2)
        self.finish(320, level=12)
        towers = self.game.state()["towers"]
        self.assertEqual(towers["1"]["best"]["1"]["score"], 120)
        self.assertEqual(towers["1"]["best"]["12"]["score"], 320)
        self.assertEqual(towers["2"]["best"]["1"]["score"], 250)
        cordon.period.return_value = 2
        for tower in self.game.state()["towers"].values():
            self.assertNotIn("best", tower)


if __name__ == "__main__":
    unittest.main()
