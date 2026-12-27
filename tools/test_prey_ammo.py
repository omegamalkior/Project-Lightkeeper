"""Run with python -I tools/test_prey_ammo.py. No local game data required."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
deps = "anomaly archive artifacts combat emanare enchant gate ground legacy leviathan missions playercard trove"
mocks = {name: Mock() for name in deps.split()}
mocks["archive"].CLASSES = mocks["playercard"].CLASSES = ()  # rewards.py unpacks them when it is imported
with patch.dict(sys.modules, mocks):
    import prey
    import rewards


class Supply(unittest.IsolatedAsyncioTestCase):
    async def test_pickup_and_retry(self):
        session = Mock(avatar_id=b"player")
        session.combat.dead = False
        session.enemies.alive.return_value = []
        drops = session.rewards = rewards.Rewards.__new__(rewards.Rewards)
        drops.session, drops.ground = session, {}
        rewards.leviathan.MOTES = rewards.trove.DATA = ()
        game = prey.Prey(session)
        game.prepare = Mock()
        spot = ([2, 3, 4], 0)
        with patch.object(prey, "conf", return_value={"maxScore": [30], "roundDuration": 0}), \
                patch.object(rewards, "entry", return_value={}), patch.object(rewards.gate, "object_id", side_effect=[b"a", b"b"]):
            session.combat.dead = True
            first = game.play("lake", False, spot)
            self.assertEqual(next(first), 0.5)
            self.assertFalse(drops.ground)
            session.combat.dead = False
            self.assertEqual(next(first), prey.READY)
            self.assertEqual(drops.ground, {"61": rewards.HEAVY_AMMO})
            self.assertEqual(session.set_attr.call_args.args[2]["pos"], [2, 4, 4])
            drops.pick_up("61")
            drops.pick_up("61")
            session.more_ammo.assert_called_once_with(3)
            list(first)
            retry = game.play("lake", False, spot)
            self.assertEqual(next(retry), prey.READY)
            self.assertEqual(drops.ground, {"62": rewards.HEAVY_AMMO})
            list(retry)
            self.assertFalse(drops.ground)
            session.more_ammo.assert_called_once_with(3)


if __name__ == "__main__":
    unittest.main()
