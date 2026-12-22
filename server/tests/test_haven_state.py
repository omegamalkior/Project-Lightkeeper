"""Synthetic handoff checks. Requires neither a loader nor a local game archive."""
from pathlib import Path
from types import SimpleNamespace as Obj
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import haven_state as state


class HavenChecks(unittest.TestCase):
    def setUp(self):
        self.trial = Obj(steps=("one", "two"), conversations=(("line",), ()),
                         points=(Obj(xyz=(1, 2, 3), radius=1), Obj(xyz=(5, 6, 7), radius=1)),
                         reward=20, target=30, key="demo")
        self.done = dict(step=2, position=[5, 6, 7], unlocked=20, equipped=True, target=30)
        self.data = dict(avatars={"11": {}, "22": {}},
                         local_missions={"11": {"demo": self.done}, "22": {"demo": self.done.copy()}})

    def test_switch_before_equipment_lookup(self):
        slots = {10: "starter", 20: "ally"}
        def select():
            return slots[state.login_character(self.trial, self.done, 10)]

        self.assertEqual(select(), "ally")
        self.done["equipped"] = False
        self.assertEqual(select(), "starter")
        self.assertEqual(state.login_character(self.trial, {}, 10), 10)

    def test_checkpoint_copy_does_not_edit_the_save(self):
        saved = {"step": 0, "line": 1, "position": [1, 2, 3]}
        read = state.checkpoint(self.trial, saved)
        read["position"][0] = 9
        self.assertEqual(saved["position"][0], 1)

    def test_legacy_missing_target_uses_known_definition_only(self):
        grant = Mock(return_value=self.data)
        del self.done["target"]
        state.settle(self.data, self.trial, grant, 100, roleid=11)
        grant.assert_called_once_with(self.data, "11", "mission:demo", 100)
        self.assertNotIn("target", self.done)
        grant.reset_mock()
        state.settle(self.data, None, grant, 100)
        self.data["local_missions"]["11"] = {"unknown": self.done}
        state.settle(self.data, self.trial, grant, 100, roleid=11)
        grant.assert_not_called()

    def test_reject_invalid_records_consistently(self):
        grant = Mock()
        for update in (dict(step=1, position=[1, 2, 3]), dict(step=True), dict(step=3),
                       dict(equipped=1), dict(line=1), dict(unlocked=21), dict(unlocked=20.0),
                       dict(target=31), dict(target=30.0), dict(position=[1, 2, 3]),
                       dict(position=[5, 6, True]), dict(position=[5, 6, 10**400]),
                       dict(position=[5, 6, float("nan")])):
            with self.subTest(change=update):
                bad = {**self.done, **update}
                self.data["local_missions"]["11"]["demo"] = bad
                with self.assertRaises(ValueError):
                    state.login_character(self.trial, bad, 10)
                self.assertIs(state.settle(self.data, self.trial, grant, 100, roleid=11), self.data)
        grant.assert_not_called()

    def test_definition_and_checkpoint_are_required(self):
        for bad in ({"line": 0}, {"step": 0, "position": [1, 2, 3]}, {"step": 0, "line": 0}):
            with self.assertRaises(ValueError):
                state.checkpoint(self.trial, bad)
        self.assertEqual(state.checkpoint(self.trial, {"step": 0}), {"step": 0})
        for update in (dict(key=""), dict(steps=()), dict(target=0), dict(reward=True),
                       dict(points=()), dict(conversations=())):
            definition = Obj(**{**vars(self.trial), **update})
            with self.assertRaises(ValueError):
                state.checkpoint(definition, self.done)
        self.trial.points[-1].radius = float("nan")
        with self.assertRaises(ValueError):
            state.checkpoint(self.trial, self.done)

    def test_one_action_per_prompt(self):
        session = Mock()
        session.progress.return_value = {"step": 0}
        self.assertFalse(state.confirm(session, self.trial, 1))
        session.interact.assert_not_called()
        state.confirm(session, self.trial, 0)
        session.interact.assert_called_once_with(0, read_line=True)
        session.equip.assert_not_called()
        session.progress.return_value = self.done
        state.confirm(session, self.trial, 2)
        session.equip.assert_called_once_with(False)
        self.assertEqual(session.interact.call_count, 1)


if __name__ == "__main__":
    unittest.main()
