"""Run real patrol and recovery ticks on a synthetic clock, without a transport."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SERVER = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SERVER), *sys.path]), patch.dict(
        sys.modules, gate=SimpleNamespace(pb_field=lambda *args: b""),
        prologue=SimpleNamespace(KEY_HIT_POS=1)):
    import abilities
    import combat
    import enemies


def ignore(*args, **kwargs):
    pass


def schedules():
    # The server aims for ten calls a second. Simulate the same deadlines
    # observed at different draw rates, plus an actual interruption in polling.
    nominal = list(range(100, 5001, 100))
    yield "nominal", nominal
    for hz in (30, 60, 120, 144):
        yield str(hz), [((ms * hz + 999) // 1000) * 1000 / hz for ms in nominal]
    # Stress callback count directly, independent of the nominal server poll.
    for hz in (15, 144):
        yield f"direct-{hz}", [i * 1000 / hz for i in range(1, 5 * hz + 1)]
    yield "uneven", [ms for ms in range(117, 5000, 117)] + [5000]
    yield "stall", [ms for ms in nominal if not 4100 < ms < 4600]
    yield "repeat", sorted(nominal + [4200, 4200, 4700])


class GameplayClockTests(unittest.TestCase):
    def setUp(self):
        self.origin = self.now = 1000.
        clock = SimpleNamespace(monotonic=lambda: self.now)
        self.enterContext(patch.object(enemies, "time", clock))
        self.enterContext(patch.object(combat, "time", clock))
        self.enterContext(patch.object(enemies, "position_info", lambda *args: b""))

    def scene(self, destination=30.):
        self.now = self.origin
        self.hits = []
        self.actor = SimpleNamespace(eid=b"test", pos=[0., 0., 0.], sees=0, to=None, post=None)
        s = self.scene_data = SimpleNamespace(
            position=(0., 0., 0.), arrived=True, avatar_id=b"player",
            monsters={b"test": 1}, places={}, guids={b"test": 1},
            set_props=ignore, entity_call=ignore, call=ignore, set_attr=ignore,
            damage=lambda *args: self.hits.append(args[-1]))
        s.combat = combat.Combat(s)
        s.combat.life = {"hp": 10., "shield": 4.}
        s.combat.full = {"hp": 100., "shield": 100.}
        s.combat.recovery = {"hp": 10., "shield": 20.}
        s.combat.hurt = self.now
        s.abilities = abilities.Abilities(s)
        group = enemies.Group([], self.actor.pos, 0.)
        group.members.append(self.actor)
        group.once = True
        s.enemies = enemies.Enemies(s)
        s.enemies.groups.append(group)
        if destination is not None:
            s.enemies.walk(self.actor, [destination, 0., 0.])
        return s

    def tick(self, ms):
        self.now = self.origin + ms / 1000
        s = self.scene_data
        s.enemies.tick()
        s.combat.tick(self.now)
        s.abilities.tick(self.now)

    def test_same_elapsed_time(self):
        for label, frames in schedules():
            with self.subTest(schedule=label):
                s = self.scene(destination=300.)
                for ms in frames:
                    self.tick(ms)
                self.assertAlmostEqual(self.actor.pos[0], enemies.WALK * 5)
                self.assertAlmostEqual(s.combat.life["hp"], 35.)
                self.assertAlmostEqual(s.combat.life["shield"], 24.)

    def test_delay_crossing_and_repeated_timestamp(self):
        fight = self.scene().combat
        self.tick(2480)
        self.tick(2550)
        self.assertAlmostEqual(fight.life["hp"], 10.5)
        self.assertEqual(fight.life["shield"], 4.)
        self.tick(3990)
        self.tick(4050)
        self.assertAlmostEqual(fight.life["shield"], 5.)
        before = self.actor.pos[:], fight.life.copy()
        self.tick(4050)
        self.assertEqual((self.actor.pos, fight.life), before)

    def test_stall_does_not_overshoot_or_repeat_effects(self):
        s = self.scene(destination=.4)
        s.abilities.fires[b"test"] = [self.origin + 2, self.origin + 1, 7]
        self.tick(100)
        self.tick(600)
        self.assertIsNone(self.actor.to)
        for ms in (999, 1000, 1000, 1999, 2000, 2000):
            self.tick(ms)
        self.assertIsNone(self.actor.to)
        self.assertEqual(self.actor.pos, [.4, 0., 0.])
        self.assertEqual(self.hits, [7, 7])
        self.assertFalse(s.abilities.fires)

    def test_exact_arrival_does_not_need_an_extra_tick(self):
        self.origin = 1234567.
        self.scene(destination=.4 * enemies.WALK)
        for ms in (100, 200, 300, 399):
            self.tick(ms)
        self.assertIsNotNone(self.actor.to)
        self.tick(400)
        self.assertIsNone(self.actor.to)
        self.assertEqual(self.actor.pos[0], .4 * enemies.WALK)

    def test_sloped_walk_uses_one_distance_for_all_three_axes(self):
        s = self.scene()
        s.enemies.walk(self.actor, [2., -1., 2.])
        self.tick(1000)
        self.assertEqual(self.actor.pos, [1., -.5, 1.])
        self.tick(2000)
        self.assertEqual(self.actor.pos, [2., -1., 2.])
        self.assertIsNone(self.actor.to)

    def test_door_run_only_spends_time_since_ready(self):
        s = self.scene(destination=None)
        speeds = []
        self.enterContext(patch.object(enemies, "position_info",
                                       lambda *args: speeds.append(args[-1]) or b""))
        self.actor.post = [enemies.RUN * .2, 0., 0.]
        self.tick(100)
        self.now = self.origin + .55
        s.enemies.ready(self.actor.eid)
        self.tick(600)
        self.assertAlmostEqual(self.actor.pos[0], enemies.RUN * .05)
        self.tick(600)
        self.assertAlmostEqual(self.actor.pos[0], enemies.RUN * .05)
        self.tick(750)
        self.assertIsNone(self.actor.to)
        self.assertIsNone(self.actor.post)
        self.assertAlmostEqual(self.actor.pos[0], enemies.RUN * .2)
        s.enemies.walk(self.actor, [10., 0., 0.])
        self.tick(850)
        self.assertAlmostEqual(self.actor.pos[0], enemies.RUN * .2 + enemies.WALK * .1)
        self.assertEqual(speeds, [enemies.RUN, enemies.RUN, enemies.WALK])

    def test_repeated_ready_cannot_erase_time_before_the_next_poll(self):
        s = self.scene(destination=None)
        self.actor.post = [20., 0., 0.]
        self.tick(100)
        for ms in (550, 575, 600):
            self.now = self.origin + ms / 1000
            s.enemies.ready(self.actor.eid)
        self.tick(600)
        self.assertAlmostEqual(self.actor.pos[0], enemies.RUN * .05)

    def test_wait_for_first_poll_does_not_move_a_new_runner(self):
        s = self.scene(destination=None)
        self.actor.post = [20., 0., 0.]
        self.now = self.origin + 2
        s.enemies.ready(self.actor.eid)
        self.tick(2000)
        self.assertEqual(self.actor.pos, [0., 0., 0.])
        self.tick(2500)
        self.assertAlmostEqual(self.actor.pos[0], enemies.RUN * .5)

    def test_absence_is_not_a_delayed_update(self):
        s = self.scene()
        self.tick(4200)
        before = self.actor.pos[:], s.combat.life.copy()
        s.position, s.arrived = None, False
        self.tick(4300)
        s.position, s.arrived = (0., 0., 0.), True
        self.tick(9000)
        self.assertEqual((self.actor.pos, s.combat.life), before)
        self.tick(9100)
        self.assertAlmostEqual(self.actor.pos[0], before[0][0] + .1 * enemies.WALK)
        self.assertAlmostEqual(s.combat.life["hp"], before[1]["hp"] + 1.)

    def test_new_hit_restarts_the_delay_and_recovery_stops_at_full(self):
        fight = self.scene().combat
        self.tick(2800)
        fight.hurt = self.now
        before = fight.life.copy()
        self.tick(5300)
        self.assertEqual(fight.life, before)
        self.tick(5350)
        self.assertAlmostEqual(fight.life["hp"], before["hp"] + .5)
        self.tick(30000)
        self.assertEqual(fight.life, fight.full)

    def test_non_monotonic_timestamp_does_not_rewind_or_double_apply(self):
        s = self.scene(destination=300.)
        self.tick(3000)
        before = self.actor.pos[:], s.combat.life.copy()
        self.tick(2900)
        self.assertEqual((self.actor.pos, s.combat.life), before)
        self.tick(3000)
        self.assertEqual((self.actor.pos, s.combat.life), before)
        self.tick(3100)
        self.assertAlmostEqual(self.actor.pos[0], before[0][0] + .1 * enemies.WALK)
        self.assertAlmostEqual(s.combat.life["hp"], before[1]["hp"] + 1.)

    def test_leave_and_dead_level_up_keep_timing_isolated(self):
        s = self.scene(destination=None)
        s.full = {}
        s.in_space = {}
        self.actor.post = [20., 0., 0.]
        self.tick(100)
        s.enemies.leave()
        # Ten seconds of travel gap before a new runner starts off-cycle at 10550 ms.
        runner = SimpleNamespace(eid=b"new", pos=[0., 0., 0.], sees=0, to=None, post=[20., 0., 0.])
        s.monsters[b"new"] = 100.
        s.guids[b"new"] = 2
        grp = enemies.Group([], runner.pos, 0.)
        grp.once = True
        grp.members.append(runner)
        s.enemies.groups.append(grp)
        self.now = self.origin + 10.55
        s.enemies.ready(b"new")
        self.tick(10600)
        self.assertAlmostEqual(runner.pos[0], enemies.RUN * .05)
        # Dead runner must not restart on late ready and must stay still on tick.
        s.monsters[b"new"] = 0.
        self.now = self.origin + 10.65
        s.enemies.ready(b"new")
        self.tick(10700)
        self.assertAlmostEqual(runner.pos[0], enemies.RUN * .05)


class PositionInfoWireTests(unittest.TestCase):
    def test_position_info_wire_format_matches_protobuf_fields(self):
        import struct
        fields = []
        fake_gate = SimpleNamespace(pb_field=lambda n, v: fields.append((n, v)) or b"")
        fixed = SimpleNamespace(time=lambda: 1234.567)
        with patch.object(enemies, "gate", fake_gate), patch.object(enemies, "time", fixed):
            out = enemies.position_info(42, [1.5, -2.25, 3.75], 0.5, 7.0)
        self.assertEqual(out, struct.pack("<Bf", 6 << 3 | 5, 7.0))
        self.assertEqual(fields[0], (1, 42))
        self.assertEqual(fields[1], (4, b"".join(struct.pack("<Bf", i << 3 | 5, v) for i, v in enumerate((1.5, -2.25, 3.75), 1))))
        self.assertEqual(fields[2], (5, struct.pack("<Bf", 1 << 3 | 5, 0.5)))
        self.assertEqual(fields[3], (7, int(1234.567 * 1000) % 0x8000))


if __name__ == "__main__":
    unittest.main()
