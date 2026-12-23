"""Synthetic journal and world inputs. No server, player or game files required. -AA"""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ikora_world import (PREVIOUS, ROLE, TASK, Conversation, FinishedTalk, Objective,
                         RoleGrant, has_predecessor, role_grant, story_grant)
from mission_route import Unresolved


class StoryTests(unittest.TestCase):
    def test_admission_requires_the_whole_previous_task(self):
        task = {"ID": TASK, "frontTask": [str(PREVIOUS)], "Formal": 1, "notRun": 0}
        self.assertTrue(has_predecessor(task, {PREVIOUS}))
        self.assertFalse(has_predecessor(task, set()))
        self.assertFalse(has_predecessor(task, {PREVIOUS, TASK}))
        for changed in ({"frontTask": []}, {"frontTask": [f"{PREVIOUS}:1"]},
                        {"ID": 7}, {"ID": float(TASK)}):
            self.assertFalse(has_predecessor(dict(task, **changed), {PREVIOUS}))

    def test_guide_flags_do_not_change_an_existing_story_link(self):
        link = {"ID": TASK, "frontTask": [str(PREVIOUS)]}
        for fields in ({}, {"notRun": 1}, {"notRun": 0}, {"Formal": 0}):
            task = dict(link, **fields)
            self.assertTrue(has_predecessor(task, {PREVIOUS}))
            self.assertFalse(has_predecessor(task, set()))


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.task = {"taskID": TASK, "taskAcceptStatus": 2, "firstShow": 1,
                     "nodeMap": {}, "finishIdxs": []}
        self.book = {TASK: self.task}
        self.bindings = {"talk": ("west", "speech")}
        self.flow = {"talk": {"Param": {"idx": 2}}, "award": {"Param": {"idx": 4}}}

    def objective(self):
        return Objective.from_journal("player", 4, self.book, "talk", self.bindings)

    def reward(self, node):
        stages = {TASK: {4: {"ID": TASK, "step": 4, "reward": ["base"]}}}
        details = {"base": {1: {"number": "base", "dropID": "17", "dropWeight": 30}}}
        controls = {5: {"base": {"number": "base", "controlId": 5,
                                 "limit": 1, "controlNum": 1, "refreshType": 0}}}
        return story_grant(self.book, node, self.flow, stages, details, {}, controls)

    def test_initial_acceptance_cannot_offer_a_talk_or_grant_items(self):
        with self.assertRaises(Unresolved):
            self.objective()
        with self.assertRaises(Unresolved):
            self.reward("award")

    def test_exact_active_node_and_known_binding_are_required(self):
        self.task["nodeMap"] = {"a": {"nodeID": "talk"}, "b": {"nodeID": "sibling"}}
        self.assertEqual(self.objective(), Objective("player", 4, "talk", "west", "speech"))
        with self.assertRaises(Unresolved):
            self.reward("talk")
        with self.assertRaises(Unresolved):
            self.reward("award")
        for state in (0, 1, 2.0, True, None):
            self.task["taskAcceptStatus"] = state
            with self.assertRaises(Unresolved):
                self.objective()
        self.task["taskAcceptStatus"] = 2
        self.task["nodeMap"]["other"] = {"nodeID": "talk"}
        with self.assertRaises(Unresolved):
            self.objective()
        self.task["nodeMap"].pop("other")
        self.bindings.clear()
        with self.assertRaises(Unresolved):
            self.objective()

    def test_stage_uses_flow_index_and_control_not_dialogue_number(self):
        self.task["nodeMap"] = {"first": {"nodeID": "award"}}
        grant = self.reward("award")
        self.assertEqual((grant.control, grant.stage.step), (5, 4))
        self.assertEqual(grant.stage.items[0].count, 30)
        for finished in ([4], [True], ["4"], None):
            self.task["finishIdxs"] = finished
            with self.assertRaises(Unresolved):
                self.reward("award")

    def test_journal_rejects_float_or_duplicate_string_task_key(self):
        self.task["nodeMap"] = {"a": {"nodeID": "talk"}}
        float_book = {float(TASK): self.task}
        with self.assertRaises(Unresolved):
            Objective.from_journal("player", 4, float_book, "talk", self.bindings)
        dup_book = {TASK: self.task, str(TASK): dict(self.task, nodeMap={})}
        with self.assertRaises(Unresolved):
            Objective.from_journal("player", 4, dup_book, "talk", self.bindings)
        self.task["nodeMap"] = {"first": {"nodeID": "award"}}
        self.book = {TASK: self.task, str(TASK): dict(self.task)}
        with self.assertRaises(Unresolved):
            self.reward("award")
        self.book = {float(TASK): self.task}
        with self.assertRaises(Unresolved):
            self.reward("award")


class WorldTests(unittest.TestCase):
    def setUp(self):
        self.obj = Objective("player", 3, "talk", "west", "speech")
        self.actor = {"id": "npc", "entityKey": "west", "prefabID": "speaker"}
        self.export = {f"room_{side}": {"entityKey": side, "prefabID": "speaker",
                                       "etsName": "room"} for side in ("west", "east")}
        self.target = {"name": "room", "entity": ["west"]}
        self.flow = {"talk": {"Type": "TaskTalk", "Param": {"npc": self.target}}}

    def bind(self):
        return Conversation.from_world(self.obj, "npc", "room", self.actor,
                                       self.flow, self.export)

    def test_targeted_actor_can_offer_the_active_talk(self):
        self.assertEqual(self.bind().choices(self.obj, "npc")[1][0]["id"], "speech")
        self.target["entity"] = ["east", "west"]
        self.assertEqual(self.bind().choices(self.obj, "npc")[0], "npc")

    def test_same_model_cannot_replace_a_specific_actor_or_scene(self):
        for fields in ({"entityKey": "east"}, {"prefabID": "other"}, {"id": "stale"},
                       {"etsName": "other-room"}):
            original = self.actor
            self.actor = dict(original, **fields)
            with self.subTest(fields=fields), self.assertRaises(Unresolved):
                self.bind()
            self.actor = original
        self.target["name"] = "different-room"
        with self.assertRaises(Unresolved):
            self.bind()

    def test_export_must_agree_with_the_live_placement(self):
        for key in ("etsName", "entityKey", "prefabID"):
            original = self.export["room_west"]
            self.export["room_west"] = dict(original, **{key: "other"})
            with self.subTest(key=key), self.assertRaises(Unresolved):
                self.bind()
            self.export["room_west"] = original
        del self.export["room_west"]
        with self.assertRaises(Unresolved):
            self.bind()

    def test_no_inference_from_the_guide_or_another_node_type(self):
        for keys in ([], ["east"], "west", None):
            self.target["entity"] = keys
            with self.subTest(keys=keys), self.assertRaises(Unresolved):
                self.bind()
        self.target["entity"] = ["west"]
        self.flow["talk"]["Type"] = "TaskInteract"
        with self.assertRaises(Unresolved):
            self.bind()
        self.flow["talk"] = {"Type": "TaskTalk", "Param": {"guideTargetEntity": self.target}}
        with self.assertRaises(Unresolved):
            self.bind()


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.obj = Objective("player", 4, "task-node", "west", "speech")
        self.talk = Conversation(self.obj, "npc", "west")
        self.events = []

    def commit(self, event):
        self.events.append(event)
        return True

    def play(self):
        self.talk.choices(self.obj, "npc")
        return self.talk.select(self.obj, "npc", "speech")

    def finish(self, *, sender="player", speech="speech", skipped=False, commit=None):
        self.talk.finish(self.obj, sender, speech, skipped, commit or self.commit)

    def test_offered_interaction_stays_bound_to_the_same_npc(self):
        identity, options, kind = self.talk.choices(self.obj, "npc")
        self.assertEqual((identity, kind), ("npc", -1))
        self.assertEqual(options, [{"id": "speech", "taskNodeID": "task-node", "taskID": TASK,
                                    "uiType": 1, "fromType": 2, "interactData": {},
                                    "hookInteract": 0, "autoInteract": 0}])
        # Refresh after a UI rebuild. Old UI data cannot mutate the authoritative choice.
        options.clear()
        self.assertEqual(self.play(), {"id": "speech", "fromType": 2, "taskID": TASK,
                                       "taskNodeID": "task-node", "entityID": "npc",
                                       "actorEntities": []})
        self.talk.record(self.obj, "player", "speech", 6)
        self.assertFalse(self.events)
        self.finish()
        self.assertEqual(self.events, [FinishedTalk(self.obj, "npc", False, 6)])
        with self.assertRaises(Unresolved):
            self.finish()
        self.assertEqual(len(self.events), 1)

    def test_identical_character_in_a_different_placement_cannot_answer(self):
        for actor, placement in (("npc", "east"), ("player", "west"), ("", "west")):
            with self.assertRaises(Unresolved):
                Conversation(self.obj, actor, placement)
        with self.assertRaises(Unresolved):
            self.talk.choices(self.obj, "other-npc")
        self.talk.choices(self.obj, "npc")
        for actor, name in (("other-npc", "speech"), ("npc", "another")):
            with self.assertRaises(Unresolved):
                self.talk.select(self.obj, actor, name)

    def test_no_default_for_an_unidentified_objective(self):
        for changed in ({"node": ""}, {"dialogue": ""}, {"placement": "  "},
                        {"avatar": None}, {"revision": True}):
            with self.subTest(case=changed), self.assertRaises(Unresolved):
                replace(self.obj, **changed)

    def test_cannot_finish_by_waiting_or_by_selecting_early(self):
        with self.assertRaises(Unresolved):
            self.talk.select(self.obj, "npc", "speech")
        self.talk.choices(self.obj, "npc")
        with self.assertRaises(Unresolved):
            self.finish()
        self.assertFalse(self.events)

    def test_player_messages_must_match_this_conversation(self):
        self.play()
        for actor, name, line in (("npc", "speech", 1), ("player", "other", 1),
                                  ("player", "speech", True)):
            with self.assertRaises(Unresolved):
                self.talk.record(self.obj, actor, name, line)
        for args in ({"sender": "npc"}, {"speech": "other"}, {"skipped": 1}):
            with self.assertRaises(Unresolved):
                self.finish(**args)
        self.assertFalse(self.events)

    def test_replaced_journal_or_different_avatar_invalidates_the_offer(self):
        for changes in ({"revision": 5}, {"avatar": "second"}, {"node": "later"}):
            talk = Conversation(self.obj, "npc", "west")
            talk.choices(self.obj, "npc")
            talk.select(self.obj, "npc", "speech")
            for current in (replace(self.obj, **changes), self.obj):
                with self.assertRaises(Unresolved):
                    talk.finish(current, "player", "speech", False, self.commit)
        self.assertFalse(self.events)

    def test_journal_decides_if_skip_is_allowed(self):
        self.play()
        with self.assertRaises(Unresolved):
            self.finish(skipped=True, commit=lambda event: not event.skipped)
        self.assertFalse(self.events)
        self.finish(skipped=True)
        self.assertEqual(self.events, [FinishedTalk(self.obj, "npc", True, None)])

    def test_retry_after_failed_save_and_block_reentrant_delivery(self):
        def unavailable(event):
            raise OSError("test storage unavailable")

        def nested(event):
            with self.assertRaises(Unresolved):
                self.finish()
            return self.commit(event)

        self.play()
        with self.assertRaises(OSError):
            self.finish(commit=unavailable)
        self.assertFalse(self.events)
        self.finish(commit=nested)
        self.assertEqual(len(self.events), 1)


class UnlockTests(unittest.TestCase):
    def setUp(self):
        self.role = {"roleId": ROLE, "roleItem": 97, "isFormal": True, "temporaryRoleFlag": False}
        self.owned = {"prior": {"isNew": False}}
        self.controls = {7: {"bundle": {"number": "bundle", "controlId": 7,
                                        "controlNum": 1, "limit": 1, "refreshType": 0}}}
        self.item = {"number": "bundle", "dropID": "97", "dropWeight": 1.0,
                     "source": "Mission_Normal", "deprecated": False}
        self.details = {"bundle": {1: self.item, 2: {"number": "bundle", "dropID": "102"}}}

    def grant(self, source="bundle"):
        return role_grant(source, self.details, self.controls, self.role, self.owned)

    def test_route_item_only_and_leave_the_roster_unchanged(self):
        self.assertEqual(self.grant(), RoleGrant(ROLE, 97, 7))
        self.assertEqual(self.owned, {"prior": {"isNew": False}})
        for source in (None, "", "story-xp"):
            with self.assertRaises(Unresolved):
                self.grant(source)

    def test_skip_existing_temporary_or_ambiguous_roles(self):
        self.owned[ROLE] = {"isNew": False}
        with self.assertRaises(Unresolved):
            self.grant()
        self.owned.pop(ROLE)
        self.role["temporaryRoleFlag"] = True
        with self.assertRaises(Unresolved):
            self.grant()
        self.role["temporaryRoleFlag"] = False
        self.details["bundle"][3] = self.item.copy()
        with self.assertRaises(Unresolved):
            self.grant()

    def test_never_route_random_retired_or_non_mission_items(self):
        for change in ({"source": "box"}, {"deprecated": True}, {"Weight": 3},
                       {"dropWeight": 2}, {"dropWeight": True}, {"dropID": "102"},
                       {"rankRange": [1, 3]}, {"number": "different"}):
            self.details["bundle"][1] = dict(self.item, **change)
            with self.subTest(case=change), self.assertRaises(Unresolved):
                self.grant()


if __name__ == "__main__":
    unittest.main()
