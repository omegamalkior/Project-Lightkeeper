"""Run with python -I tools/test_mutated_drops.py. Uses synthetic reward and activity tables."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
deps = "anomaly archive artifacts combat emanare enchant gate legacy leviathan playercard strikes trove"
mocks = {name: Mock() for name in deps.split()}
mocks["archive"].CLASSES = mocks["playercard"].CLASSES = ()  # rewards.py unpacks them when it is imported
with patch.dict(sys.modules, mocks):
    import mutated
    import rewards


class OwnerDrops(unittest.TestCase):
    def setUp(self):
        rewards.entry.cache_clear()
        self.session = Mock(avatar={}, dungeon=10)
        self.session.strikes.gameplay = 1
        mutated.strikes.course.return_value = 10
        mutated.strikes.rules.return_value = {"enableMutatedShield": True}
        self.params = {"dropID": "pool"}
        tables = {"MutatedShieldGameplayData": {"1": {"mutatedShieldParams": [self.params]}}}
        mutated.combat.table = tables.get
        self.tables = {"RewardDrop": {"pool": {"a": {"itemID": 42}, "b": {"itemID": 99, "weight": 0}}},
                       "RewardDetail": {"reward": {"a": {"dropID": "42"}}}}
        self.tables["ItemData"] = {"42": {"itemArgs": {"reward": "pickup"}}}
        rewards.leviathan.MOTES = rewards.trove.DATA = ()
        rewards.gate.game_table.side_effect = self.tables.get
        self.loot = self.session.rewards = rewards.Rewards(self.session)
        self.loot.lay, self.loot.give = Mock(), Mock()
        self.game = mutated.Mutated(self.session)
        self.enemy = Mock(eid=2, pos=[1, 2, 3])
        self.game.on[2] = [0, 100]

    def test_broken_shield_after_card_completion(self):
        self.game.ready = True
        self.game.killed(self.enemy, "gun")
        self.loot.lay.assert_called_once_with(42, self.enemy.pos)
        self.loot.give.assert_not_called()

    def test_collectible_pool(self):
        self.loot.session, self.loot.ground = self.session, {}
        self.session.avatar_id = b"player"
        del self.loot.lay
        with patch.object(rewards.asyncio, "get_running_loop"), patch.object(rewards.gate, "object_id", return_value=b"a"):
            self.game.killed(self.enemy, "gun")
        # The pickup stays on the ground until its reward is saved (_claim); only then it is gone.
        self.loot._claim = Mock(side_effect=lambda reward, uid: self.loot.ground.pop(uid))
        self.loot.pick_up("61")
        self.loot.pick_up("61")
        self.loot._claim.assert_called_once_with("pickup", "61")

    def test_inventory_pool(self):
        self.tables["ItemData"]["42"] = {}
        self.tables["RewardDrop"]["pool"]["a"].update(item_count=3, isSpaceDrop=True)
        self.loot.session = self.session
        self.loot.tell = self.loot.put = self.loot.latest = Mock()
        del self.loot.give
        rewards.archive.CLASSES = rewards.playercard.CLASSES = ()
        with patch.object(rewards, "items", return_value={42: ("card", 50, 99)}), patch.object(rewards.Rewards, "rank", 1):
            self.game.killed(self.enemy, "gun")
        self.assertEqual(self.session.avatar["items"], {"42": 3})
        self.loot.lay.assert_not_called()

    def test_direct_reward_without_card(self):
        self.params["dropID"] = "reward"
        self.game.killed(self.enemy, None)
        self.loot.give.assert_called_once_with("reward")
        self.loot.lay.assert_not_called()

    def test_unrelated_or_missing(self):
        self.game.killed(Mock(eid=3), None)
        self.session.dungeon = 11
        self.game.killed(self.enemy, None)
        self.session.dungeon = 10
        for value in (None, [], "unknown"):
            self.params["dropID"] = value
            self.game.killed(self.enemy, None)
        self.loot.lay.assert_not_called()
        self.loot.give.assert_not_called()


if __name__ == "__main__":
    unittest.main()
