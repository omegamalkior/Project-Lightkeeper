"""Synthetic single-target contact checks. No player profile, game data or sockets."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from patrol import DirectHits, Encounter, Patrol


class PatrolAimTest(unittest.TestCase):
    def setUp(self):
        route = ((10, 0, 0), (12, 0, 0))
        layout = Patrol("test", route[0], route, .5, 1, 1, 1, 1)
        self.world = Encounter(layout, (0, 0, 0))
        self.hits = DirectHits()

    def fire(self, direction, contact=(10, 0, 0)):
        data = dict(attackerID="a", bulletuid="one", bulletID=1, harmID="sample",
                    harmType=1, groupID=1, startPos=self.world.player.position,
                    harmPos=contact, direction=direction, emitTime=0,
                    hitSwordDefendShield=False, crossShields=[])
        return self.hits.accept(data, b"a", self.world)

    def test_impossible_direction_cannot_spend_a_shot(self):
        for aim in [(0.001, 0, 1), (1, 1, 0), (1, 0, .2), (0, 0, 0), (-1, 0, 0)]:
            with self.subTest(aim=aim):
                self.assertFalse(self.fire(aim))
        self.assertEqual((self.world.enemy.hp, self.world.enemy.shield), (100, 25))
        self.assertTrue(self.fire((10, 0, 0)))
        self.assertEqual((self.world.enemy.hp, self.world.enemy.shield), (95, 0))

    def test_side_graze(self):
        self.world.player.position = (0, .7, .851)
        self.assertFalse(self.fire((1, 0, 0), (10, .7, .85)))
        self.world.player.position = (0, .7, .849)
        self.assertTrue(self.fire((1, 0, 0), (10, .7, .849)))

    def test_upper_cap(self):
        self.world.player.position = (0, 2.26, 0)
        self.assertFalse(self.fire((1, 0, 0), (10, 2.2, 0)))
        self.world.player.position = (0, 2.24, 0)
        self.assertTrue(self.fire((1, 0, 0), (10, 2.24, 0)))

    def test_vertical_shot(self):
        self.world.player.position = (11, 5, 0)
        self.assertFalse(self.fire((0, -1, 0), (10, 2.2, 0)))
        self.world.player.position = (10, 5, 0)
        self.assertTrue(self.fire((0, -1, 0), (10, 2.2, 0)))

    def test_elevated_translated_target(self):
        self.world.player.position = (-34, 7, 2)
        self.world.enemy.position = (-34, 9, -8)
        self.assertFalse(self.fire((0, 0, -1), (-34, 10, -8)))
        self.assertTrue(self.fire((0, 3, -10), (-34, 10, -8)))

    def test_aim_alone_does_not_override_a_miss(self):
        self.assertFalse(self.fire((1, 0, 0), (8, 0, 0)))
        self.assertTrue(self.fire((1, 0, 0), (9.2, 0, 0)))


if __name__ == "__main__":
    unittest.main()
