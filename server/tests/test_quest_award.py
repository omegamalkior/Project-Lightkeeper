"""A quest transition and its reward must be durable together. Synthetic data only. -A"""
import json
import runpy
import unittest
from copy import deepcopy
from pathlib import Path


def fixture(file, name):
    cls = runpy.run_path(str(Path(__file__).with_name(file)))[name]
    test = cls()
    test.setUp()
    return test


class QuestAwardTests(unittest.TestCase):
    def setUp(self):
        self.q = fixture("test_quest_transitions.py", "QuestTransitionTests")
        self.loot = fixture("test_pickup.py", "Pickups")
        self.store = self.loot.store
        self.actor = actor = self.loot.rewards.session
        actor.avatar.update(self.q.actor.avatar)
        actor.dungeon, actor.spaceno = False, 1
        actor.quests, actor.rewards = self.q.q, self.loot.rewards
        self.q.actor = self.q.q.session = actor
        self.q.store.save = self.store.save
        self.reward = self.q.graph["NodeData"]["two"]["Param"]
        self.reward["reward"] = ["drop"]
        self.q.start()
        self.q.hit("one")
        self.loot.notices.clear()
        self.store.writes = 0

    def assert_paid_once(self, count=2):
        saved = json.loads(self.store.saved)
        a = saved["A"]
        self.assertEqual(saved["B"], self.loot.other)
        self.assertIn(self.q.key, a["questsDone"])
        self.assertNotIn(self.q.key, a["quests"])
        self.assertEqual(len(a["weapons"]), count)
        self.assertEqual((a["teamLevel"], a["teamExp"], a["pub_info"]["teamLevel"]), (2, 2, 2))
        self.assertEqual(a["rewardCounts"]["lifeCounts"]["7"][0], 1)
        self.assertEqual(a["items"], {"13": 5})

    def test_two_awards_in_first_and_only_write(self):
        self.reward["reward"].append("fixed")
        self.q.hit("two")
        self.q.hit("two")
        self.assertEqual(self.store.writes, 1)
        self.assert_paid_once(3)
        calls = [args[0] for args in self.loot.notices]
        self.assertEqual(calls.count("Item.OnReceiveItems"), 1)
        self.assertLess(calls.index("Task.EndTaskNodeFromServer"), calls.index("Item.OnReceiveItems"))

    def test_save_refused_then_other_character_saves(self):
        refreshed = []
        self.actor.combat.props = lambda: refreshed.append(self.store.writes) or {}
        before = deepcopy(self.store.roles)
        self.store.interrupt = True
        with self.assertRaises(OSError):
            self.q.hit("two")
        self.assertEqual(self.store.roles, before)
        self.assertEqual((refreshed, self.loot.notices), ([], []))
        self.store.interrupt = False
        self.store.roles["B"]["teamExp"] += 1
        self.store.save()
        self.assertEqual(json.loads(self.store.saved)["A"], before["A"])
        self.store.roles["B"] = deepcopy(self.loot.other)
        self.q.hit("two")
        self.assertEqual(refreshed, [2])
        self.assert_paid_once()

    def test_step_notice_failure_does_not_lose_grant(self):
        def notify(name, *args, **kwargs):
            if name == "Task.EndTaskNodeFromServer":
                raise OSError("synthetic display failure")
            self.loot.notice(name, *args, **kwargs)

        self.actor.entity_call = notify
        with self.assertRaisesRegex(OSError, "synthetic display failure"):
            self.q.hit("two")
        self.actor.entity_call = self.loot.notice
        self.q.hit("two")
        self.assertEqual(self.store.writes, 1)
        self.assert_paid_once()
        self.assertTrue(set(self.actor.avatar["weapons"]).issubset(self.actor.weapons))

    def test_exhausted_limit_still_saves_step(self):
        self.actor.avatar["rewardCounts"]["lifeCounts"]["7"] = [1, 0]
        self.q.hit("two")
        a = json.loads(self.store.saved)["A"]
        self.assertEqual(self.store.writes, 1)
        self.assertIn(self.q.key, a["questsDone"])
        self.assertEqual((len(a["weapons"]), a["teamExp"], a["items"]), (1, 8, {"13": 4}))


if __name__ == "__main__":
    unittest.main()
