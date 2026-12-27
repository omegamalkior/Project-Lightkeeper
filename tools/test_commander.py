"""Run with python -I tools/test_commander.py. Uses synthetic tables and no game files."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
with patch.dict(sys.modules, {name: Mock() for name in ("bounties", "combat", "gate", "rewards")}):
    import commander
    import highs


class Collection(unittest.TestCase):
    def setUp(self):
        self.session = Mock(avatar={}, avatar_id=1)
        self.session.rewards.rank = 10
        self.session.highs = highs.Highs(self.session)
        self.commander = commander.Commander(self.session)
        self.week = 1
        highs.PERIODS[2] = lambda: self.week
        self.ways = dict(default=dict(rewardID="plain"), weekly=dict(count=2, rewardID="bonus"),
                         first_replace=dict(rewardID="first"))
        self.tables = tables = {
            "DeployActionData": {"1": dict(finalGameplayID=2)},
            "ActivityRuleData": {"2": dict(gameplayType=3)},
            "ActivityTierData": {"3": dict(highRewardId=4)},
            "GameRewardControlData": {"4": dict(period=2, periodCountDict={"10": 3})},
            "GameplayRewardData": {"2": dict(Normal=self.ways)},
        }
        commander.combat.table = tables.__getitem__
        commander.rewards.ENERGY = "E"
        commander.rewards.cost.return_value = 5
        commander.rewards.roll.return_value = 7
        self.teams = self.commander.state()["teams"]
        self.saved = []
        self.session.rewards.give.side_effect = self.payout

    def payout(self, reward, **kwargs):
        self.assertEqual(kwargs, dict(times=1.1, E5=7))
        self.saved.append((reward, len(self.teams), self.session.highs.left(4)))

    def collect(self):
        self.teams.append(dict(gameplay=1, end=0, share=1.1))
        self.commander.finish(len(self.teams) - 1)

    def test_batch(self):
        self.teams.extend(dict(gameplay=1, end=end, share=1.1) for end in (0, float("inf"), 0))
        self.commander.finish(0, 0, 1, 2, -1, 9)
        self.assertEqual(self.saved, [("bonus", 2, 1), ("plain", 1, 1)])
        self.assertEqual(self.teams[0]["end"], float("inf"))

    def test_reset_and_rank(self):
        self.collect()
        self.collect()
        self.week += 1
        self.collect()
        self.session.rewards.rank = 1
        self.week += 1
        self.collect()
        self.assertEqual([r for r, _, _ in self.saved], ["bonus", "plain", "bonus", "plain"])

    def test_rotating_playlist(self):
        self.tables["ActivityRuleData"]["1"] = dict(gamePlayListRotate=[2])
        self.ways["choose2"] = dict(rewardID="selected")
        self.session.rewards.rank = 1
        self.collect()
        self.session.highs.wish(1, "choose2")
        self.assertEqual(highs.playlist(2), "1")
        self.session.highs.wish(1, "first_replace")
        self.session.highs.wish(1, "choose3")
        self.collect()
        self.assertEqual(self.saved, [("plain", 0, 0), ("selected", 0, 0)])

    def test_shared_wish(self):
        self.ways["week_choose2"] = self.ways.pop("weekly")
        self.session.avatar["wishes"] = {"2": "choose2"}
        self.assertEqual(self.session.highs.way(2), (self.ways["first_replace"], False))
        self.collect()
        self.week += 1
        self.session.avatar["finished"] = {"2": True}
        self.assertTrue(self.session.highs.way(2)[1])
        self.session.highs.take(2)
        self.collect()
        self.assertEqual(self.saved, [("bonus", 0, 1), ("plain", 0, 1)])


if __name__ == "__main__":
    unittest.main()
