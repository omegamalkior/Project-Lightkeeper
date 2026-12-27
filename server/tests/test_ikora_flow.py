"""Synthetic fixtures only. No server, game, player profile or save files. -AA"""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from _session_fixture import make_session, serve_tables, use_loop, use_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ikora_flow import (active_step, arrival_target, chapter_review, join_bundle,
                        preparation, route, stage_preview, talk_objective)
from ikora_world import PREVIOUS, ROLE, TASK, Conversation, Objective
from mission_route import BaseItem, Unresolved


def quest():
    def node(kind, before, after, **params):
        return {"Type": kind, "PreNode": [before] if before else [],
                "Output": {"__out__": [after]} if after else {}, "Param": params}

    # Neither the insertion order nor the numbers form the progression path.
    return {
        "TaskID": TASK, "isSample": False, "StartNodeID": "start", "FinishNodeID": "end",
        "TaskData": {"taskID": TASK, "frontTask": [str(PREVIOUS)]},
        "NodeData": {
            "end": node("TaskFinishNode", "prepare", None),
            "prepare": node("TaskNewbie", "join", "end", idx=3, achievementType=1, num=8),
            "start": node("TaskActivate", None, "talk"),
            "join": node("TaskTalk", "talk", "prepare", idx=7, skipNpc=True,
                         npc={"name": "", "entity": []}, actorEntities=[], dialogID="b",
                         reward=["team"], TaskComponentList=["TaskRewardComponent"],
                         ex_reward_times=[]),
            "talk": node("TaskTalk", "start", "join", idx=2, skipNpc=False,
                         npc={"name": "room", "entity": ["chair"]}, actorEntities=[],
                         dialogID="a"),
        },
    }


def book(key="talk", done=()):
    return {TASK: {"taskID": TASK, "taskAcceptStatus": 2, "finishIdxs": list(done),
                   "nodeMap": {key: {"nodeID": key, "finished": False}}}}


def script(ref, name, skip):
    def line(key, index, *links):
        return {"id": key, "readableID": index, "nextDialogs": links}

    return {"Data": {"id": name, "uuid": ref, "canSkip": skip, "startDialog": "alpha"},
            "Dialogs": {"unused": line("unused", 1), "beta": line("beta", 4),
                        "alpha": line("alpha", 9, "beta")},
            "id2uuid": {1: "unused", 4: "beta", 9: "alpha"}}


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.flow = quest()
        self.nodes = self.flow["NodeData"]
        self.catalog = {"a": {"id": "chat"}, "b": {"id": "second"}}
        self.scripts = {"chat": script("a", "chat", True), "second": script("b", "second", False)}

    def resolve(self, data=None):
        return talk_objective("player", 7, book() if data is None else data,
                              self.flow, self.catalog, self.scripts)

    def test_directed_order_including_a_lower_index_after_the_reward(self):
        self.assertEqual([step.index for step in route(self.flow)], [2, 7, 3])
        self.assertEqual(active_step(self.flow, book("prepare", [7, 2])).index, 3)
        with self.assertRaises(Unresolved):
            self.resolve(book("prepare", [2, 7]))

    def arrival_data(self):
        first = self.nodes["talk"]
        first["Type"] = "TaskTargetPos"
        first["Param"] = dict(idx=2, targetType=2, shapeType=1, range=5,
                              target={"name": "market", "entity": ["desk"]},
                              position=(100, 200, 300))

    def test_first_objective_requires_agreement_with_supplied_indices(self):
        self.arrival_data()
        placement = {("market", "desk"): [1, 2, 3]}
        for index, current in ((7, [2]), (2, [7]), (7, [7]), (2, [2, 7]),
                               (2, []), (None, [2]), (2, None), (2.0, [2]), (2, [2.0])):
            data = book()
            row = data[TASK]
            row["nodeMap"]["talk"]["idx"] = index
            row["currentNodeIdxs"] = current
            with self.subTest(index=index, current=current), self.assertRaises(Unresolved):
                arrival_target(data, self.flow, placement)

    def test_current_and_legacy_journals_resolve_the_same_step(self):
        for key, done, index in (("talk", [], 2), ("join", [2], 7), ("prepare", [2, 7], 3)):
            data = book(key, done)
            expected = active_step(self.flow, data)
            row = data[TASK]
            row["currentNodeIdxs"] = [index]
            self.assertEqual(active_step(self.flow, data), expected)
            row["nodeMap"][key]["idx"] = index
            before = deepcopy(data)
            self.assertEqual(active_step(self.flow, data), expected)
            self.assertEqual(data, before)
            del row["currentNodeIdxs"]
            self.assertEqual(active_step(self.flow, data), expected)

    @staticmethod
    def current_record(key, history):
        # The active-only writer names the sole node and supplies customData.
        data = book(key, history)
        data[TASK]["firstShow"] = True
        data[TASK]["nodeMap"][key] = {"nodeID": key, "customData": {}}
        return data

    def test_active_only_record_survives_resume(self):
        for key, done, idx in (("talk", [], 2), ("join", [2], 7), ("prepare", [2, 7], 3)):
            row = self.current_record(key, done)
            before = deepcopy(row)
            with self.subTest(key=key):
                self.assertEqual(active_step(self.flow, row).index, idx)
                if key != "prepare":
                    self.assertEqual(self.resolve(row).node, key)
                self.assertEqual(row, before)

    def test_omitted_state_requires_an_unambiguous_active_only_record(self):
        current = {"nodeID": "join", "customData": {}}
        for problem, nodes, history in (
            ("missing", {"join": {"nodeID": "join"}}, [2]),
            ("malformed", {"join": dict(current, customData=[])}, [2]),
            ("wrong key", {"talk": current}, [2]),
            ("extra", {"join": current, "talk": {"nodeID": "talk", "finished": True}}, [2]),
            ("null", {"join": dict(current, finished=None)}, [2]),
            ("stale", {"join": current}, []),
            ("index", {"join": dict(current, idx=2)}, [2]),
        ):
            row = book("join", history)
            row[TASK]["firstShow"] = True
            row[TASK]["nodeMap"] = nodes
            with self.subTest(problem=problem), self.assertRaises(Unresolved):
                active_step(self.flow, row)

    def test_active_only_record_still_requires_one_accepted_task(self):
        for field, value in (("taskID", str(TASK)), ("taskAcceptStatus", 2.0),
                             ("taskAcceptStatus", 0), ("finishIdxs", [True])):
            row = self.current_record("join", [2])
            row[TASK][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(Unresolved):
                active_step(self.flow, row)
        row = self.current_record("talk", [])
        row[str(TASK)] = deepcopy(row[TASK])
        with self.assertRaises(Unresolved):
            active_step(self.flow, row)
        with self.assertRaises(Unresolved):
            active_step(self.flow, {float(TASK): self.current_record("talk", [])[TASK]})

    def test_join_refuses_a_stale_first_objective_index(self):
        data = book("join", [2])
        data[TASK]["currentNodeIdxs"] = [2]
        with self.assertRaises(Unresolved):
            active_step(self.flow, data)

    def test_entity_target_uses_current_placement_instead_of_node_position(self):
        self.arrival_data()
        current = {("market", "desk"): [1, 2, 3], ("hall", "desk"): [8, 9, 10]}
        anchor = arrival_target(book(), self.flow, current)
        self.assertEqual((anchor.scene, anchor.placement), ("market", "desk"))
        self.assertEqual((anchor.center, anchor.radius), ((1, 2, 3), 5))
        current["market", "desk"][0] = 6
        self.assertEqual(anchor.center[0], 1)
        self.assertEqual(arrival_target(book(), self.flow, current).center[0], 6)

    def test_missing_entity_never_falls_back_to_an_unrelated_point(self):
        self.arrival_data()
        for current in ({}, {("hall", "desk"): [1, 2, 3]},
                        {("market", "desk"): [True, 2, 3]},
                        {("market", "desk"): [1, float("nan"), 3]}):
            with self.subTest(current=current), self.assertRaises(Unresolved):
                arrival_target(book(), self.flow, current)
        for changes in ({"range": 0}, {"shapeType": 0}, {"targetType": 1}):
            self.arrival_data()
            self.nodes["talk"]["Param"].update(changes)
            with self.assertRaises(Unresolved):
                arrival_target(book(), self.flow, {("market", "desk"): [1, 2, 3]})

    def test_rejects_malformed_or_ambiguous_paths(self):
        for output in ({}, {"__out__": ["join", "end"]}, {"__out__": ["talk"]},
                       {"__out__": ["join"], "__fail__": []}, {"__out__": ["unknown"]}):
            self.nodes["talk"]["Output"] = output
            with self.subTest(output=output), self.assertRaises(Unresolved):
                route(self.flow)

    def test_rejects_disconnected_or_inconsistent_nodes(self):
        for change in ({"PreNode": ["other"]}, {"Param": {"idx": 2}}, {"Type": "TaskActivate"}):
            flow = quest()
            flow["NodeData"]["join"].update(change)
            with self.subTest(change=change), self.assertRaises(Unresolved):
                route(flow)
        self.nodes["unused"] = {}
        with self.assertRaises(Unresolved):
            route(self.flow)

    def test_rejects_mismatched_versions_and_sample_tasks(self):
        for changes in ({"TaskID": 1}, {"isSample": True}, {"TaskData": {"taskID": TASK}},
                        {"TaskData": {"taskID": 1, "frontTask": [str(PREVIOUS)]}}):
            with self.subTest(changes=changes), self.assertRaises(Unresolved):
                route(dict(self.flow, **changes))

    def test_rejects_skipped_objectives_and_duplicate_history(self):
        for seen in ([], [2, 2], [2, 7], [1], [True]):
            with self.subTest(seen=seen), self.assertRaises(Unresolved):
                self.resolve(book("join", seen))

    def test_excludes_finished_nodes_and_rejects_ambiguous_current_state(self):
        data = book("join", [2])
        old = {"nodeID": "talk", "finished": True}
        data[TASK]["nodeMap"]["talk"] = old
        self.assertEqual(self.resolve(data).node, "join")
        for value in (False, 0, None):
            old["finished"] = value
            with self.assertRaises(Unresolved):
                self.resolve(data)

    def test_manual_binding_cannot_resurrect_a_finished_node(self):
        stale = book()
        stale[TASK]["nodeMap"]["talk"]["finished"] = True
        with self.assertRaises(Unresolved):
            Objective.from_journal("player", 1, stale, "talk", {"talk": ("chair", "chat")})
        with self.assertRaises(Unresolved):
            Objective("player", 1, "talk", "chair", "chat", True, (1, 1))

    def test_manual_choice_resolves_the_playback_name_and_skips_unlinked_lines(self):
        obj = self.resolve()
        self.assertEqual((obj.dialogue, obj.lines), ("chat", (9, 4)))
        with self.assertRaises(Unresolved):
            Conversation.scripted(obj)
        actor = {"entityKey": "chair", "etsName": "room", "prefabID": "person"}
        talk = Conversation.from_world(obj, "npc", "room", actor, self.nodes,
                                       {"room_chair": actor})
        with self.assertRaises(Unresolved):
            talk.begin(obj)
        choice = talk.choices(obj, "npc")[1][0]
        self.assertEqual(talk.select(obj, "npc", choice["id"])["entityID"], "npc")
        with self.assertRaises(Unresolved):
            talk.record(obj, "player", "chat", 1)
        talk.record(obj, "player", "chat", 4)
        talk.finish(obj, "player", "chat", False, lambda e: e.last_line == 4)

    def test_scripted_playback_has_no_npc_choice_and_cannot_be_skipped(self):
        obj = self.resolve(book("join", [2]))
        talk = Conversation.scripted(obj)
        with self.assertRaises(Unresolved):
            talk.choices(obj, None)
        payload = talk.begin(obj)
        self.assertNotIn("entityID", payload)
        self.assertEqual(payload["id"], "second")
        with self.assertRaises(Unresolved):
            talk.begin(obj)
        events = []

        def commit(event):
            events.append(event)
            return True

        with self.assertRaises(Unresolved):
            talk.finish(obj, "player", "second", True, commit)
        talk.finish(obj, "player", "second", False, commit)
        with self.assertRaises(Unresolved):
            talk.finish(obj, "player", "second", False, commit)
        self.assertEqual(len(events), 1)
        self.assertIsNone(events[0].npc)

    def test_scripted_line_keys_survive_json_reload(self):
        data = book("join", [2])
        before = self.resolve(data)
        self.scripts = json.loads(json.dumps(self.scripts))
        restored = self.resolve(data)
        self.assertEqual(restored, before)
        self.assertEqual(restored.lines, (9, 4))
        self.assertIsNone(restored.placement)

    def test_reject_ambiguous_line_keys_and_recover_after_refresh(self):
        data = book("join", [2])
        for issue in ("different", "same", "float", "boolean", "padded"):
            item = self.scripts["second"] = script("b", "second", False)
            lookup = item["id2uuid"]
            if issue in ("different", "same"):
                lookup["9"] = "beta" if issue == "different" else "alpha"
            elif issue == "float":
                lookup[9.0] = lookup.pop(9)
            elif issue == "boolean":
                del lookup[1]
                item["Dialogs"]["beta"]["readableID"] = 1
                lookup[True] = lookup.pop(4)
            else:
                lookup["09"] = lookup.pop(9)
            with self.subTest(issue=issue), self.assertRaises(Unresolved):
                self.resolve(data)
        self.scripts["second"] = script("b", "second", False)
        self.assertEqual(self.resolve(data).lines, (9, 4))

    def test_unlinked_lines_do_not_change_the_scripted_path(self):
        item = self.scripts["second"]
        item["id2uuid"]["1"] = "other-unreachable"
        self.assertEqual(self.resolve(book("join", [2])).lines, (9, 4))

    def test_reject_wrong_script_or_branching_dialogue(self):
        for field, value in (("uuid", "b"), ("id", "other"), ("startDialog", "absent"),
                             ("canSkip", 1)):
            self.scripts["chat"] = script("a", "chat", True)
            self.scripts["chat"]["Data"][field] = value
            with self.subTest(field=field), self.assertRaises(Unresolved):
                self.resolve()
        for links in (("alpha",), ("beta", "unused"), ("missing",), None):
            self.scripts["chat"] = script("a", "chat", True)
            self.scripts["chat"]["Dialogs"]["alpha"]["nextDialogs"] = links
            with self.subTest(links=links), self.assertRaises(Unresolved):
                self.resolve()

    def test_reject_ambiguous_target_or_line_translation(self):
        self.scripts["chat"]["id2uuid"][9] = "unused"
        with self.assertRaises(Unresolved):
            self.resolve()
        self.scripts["chat"] = script("a", "chat", True)
        self.nodes["talk"]["Param"]["npc"]["entity"].append("extra")
        with self.assertRaises(Unresolved):
            self.resolve()
        self.nodes["join"]["Param"]["npc"]["name"] = "wrong"
        with self.assertRaises(Unresolved):
            self.resolve(book("join", [2]))

    def test_malformed_completed_target_cannot_hide_a_chapter_error(self):
        for targets in ([1, 1], [True], [0]):
            chapters = {7: {"id": 7, "mustTargets": targets}}
            with self.assertRaises(Unresolved):
                preparation(book("prepare", [2, 7]), self.flow, chapters, {1}, set())

    def test_handbook_progress_distinguishes_tasks_from_the_chapter_claim(self):
        data = book("prepare", [2, 7])
        chapters = {7: {"id": 7, "mustTargets": [11, 12], "optionTargets": [13]}}
        missing = preparation(data, self.flow, chapters, {11, 13}, set())
        self.assertEqual((missing.outstanding, missing.target_level), ((12,), 8))
        self.assertFalse(preparation(data, self.flow, chapters, {11, 12}, set()).chapter_claimed)
        ready = preparation(data, self.flow, chapters, {11, 12}, {7})
        self.assertTrue(ready.chapter_claimed)
        self.assertFalse(ready.outstanding)
        self.nodes["prepare"]["Param"]["achievementType"] = 4
        with self.assertRaises(Unresolved):
            preparation(data, self.flow, chapters, {11, 12}, {7})


class ChapterTests(unittest.TestCase):
    def setUp(self):
        self.chapter = {7: {"id": 7, "mustTargets": [10, 11, 12, 13],
                            "optionTargets": [14], "chapterReward": "chapter"}}
        self.listeners, self.controls = {}, {}
        for key, event, condition in (
                (10, "TaskStepSuccess", {"taskID": TASK, "stepIdx": 7}),
                (11, "EquipCondWeaponNum", {"equipLv": 5}),
                (12, "EquipCondWeaponNum", {"equipLv": 6, "roleID": "example"}),
                (13, "GamePlaySucceed", {"gamePlayId": 123})):
            source = f"goal-{key}"
            counter = "maxCover" if "equipLv" in condition else "addOne"
            self.listeners[key] = dict(id=key, condition=condition, isSub=False, judgeType=">=",
                                       targetValue=2 if key == 13 else 1, listenEvent=event,
                                       handleType=counter, targetReward=source)
            self.controls[key] = {source: dict(number=source, controlId=key, controlNum=1,
                                               limit=1, refreshType=0)}
        self.all = {10, 11, 12, 13}

    def inspect(self, **progress):
        state = dict(completed=self.all, claimed=self.all, chapter_level=8, pending_chapters=set())
        return chapter_review(book("prepare", [2, 7]), quest(), self.chapter,
                              self.listeners, self.controls, **dict(state, **progress))

    def test_join_step_counts_before_the_quest_finishes(self):
        result = self.inspect(completed={10, 11}, claimed={10}, chapter_level=7)
        self.assertEqual(result.incomplete, (12, 13))
        self.assertEqual(result.awaiting_claim, (11,))
        self.assertFalse(result.chapter_received)
        self.assertEqual(dict(result.goals[0].conditions), {"taskID": TASK, "stepIdx": 7})
        self.assertEqual(dict(result.goals[2].conditions), {"equipLv": 6, "roleID": "example"})
        self.assertEqual(result.goals[-1].quantity, 2)

    def test_target_and_chapter_receipts_are_independent(self):
        self.assertFalse(self.inspect(chapter_level=7).chapter_received)
        self.assertFalse(self.inspect(pending_chapters={7}).chapter_received)
        result = self.inspect(pending_chapters={9})
        self.assertTrue(result.chapter_received)
        self.assertEqual(result.chapter_source, "chapter")
        self.assertEqual([g.control for g in result.goals], sorted(self.all))

    def test_circular_requirement_or_wrong_step_is_unresolved(self):
        for index in (3, 17, "7", True):
            self.listeners[10]["condition"]["stepIdx"] = index
            with self.subTest(index=index), self.assertRaises(Unresolved):
                self.inspect()

    def test_claims_require_consistent_target_evidence(self):
        for progress in ({"completed": {10}}, {"claimed": {10}},
                         {"claimed": None}, {"pending_chapters": {True}}, {"chapter_level": 6}):
            with self.subTest(progress=progress), self.assertRaises(Unresolved):
                self.inspect(**progress)

    def test_rejects_unknown_conditions_and_duplicate_control_references(self):
        source = self.listeners[13]
        for change in ({"condition": {"gamePlayId": 123, "mode": "unknown"}},
                       {"handleType": "maxCover"}, {"listenEvent": "StartActivity"},
                       {"targetReward": "goal-11"}, {"targetReward": "unlisted"},
                       {"targetValue": 0}, {"isSub": True}):
            self.listeners[13] = dict(source, **change)
            with self.subTest(change=change), self.assertRaises(Unresolved):
                self.inspect()


class RewardTests(unittest.TestCase):
    def setUp(self):
        self.flow = quest()
        self.join = book("join", [2])
        self.role = {"roleId": ROLE, "isFormal": True, "temporaryRoleFlag": False, "roleItem": 101}
        self.controls = {i: {s: {"number": s, "controlId": i, "controlNum": 1, "limit": 1,
                                  "refreshType": 0}} for i, s in [(51, "team"), (52, "story")]}
        common = {"number": "team", "source": "Mission_Normal", "deprecated": False,
                  "noCostCull": False, "dropWeight": 1}
        weapon = dict(common, dropID="103", source="Mission_High")
        self.items = {1: dict(common, dropID="101"), 2: dict(common, dropID="102", dropWeight=3),
                      3: dict(weapon, rankRange=[1, 3], LV=9),
                      4: dict(weapon, levelS=4, levelE=10, LV=12)}
        self.details = {"team": self.items,
                        "story": {1: dict(common, number="story", dropID="104")}}

    def plan(self, level=1, **kwargs):
        args = dict(task_data=self.join, flow=self.flow, details=self.details,
                    controls=self.controls, drop_groups={}, role=self.role, owned={},
                    reward_level=level, claimed_controls=set())
        return join_bundle(**dict(args, **kwargs))

    def test_inconsistent_finished_rows_block_the_join_plan(self):
        for node, index in (("prepare", 3), ("other", 8), ("talk", 3), ("talk", 2.0),
                            ("talk", None), (None, 2)):
            data = book("join", [2])
            data[TASK]["currentNodeIdxs"] = [7]
            rows = data[TASK]["nodeMap"]
            rows["join"]["idx"] = 7
            rows[node] = {"nodeID": node, "finished": True, "idx": index}
            with self.subTest(node=node, index=index), self.assertRaises(Unresolved):
                self.plan(task_data=data)

    def test_duplicate_finished_node_cannot_substitute_for_two_predecessors(self):
        data = book("prepare", [7, 2])
        rows = data[TASK]["nodeMap"]
        rows["first"] = {"nodeID": "talk", "finished": True, "idx": 2}
        rows["second"] = dict(rows["first"])
        with self.assertRaises(Unresolved):
            active_step(self.flow, data)

    def test_finished_rows_can_be_sparse_unordered_or_without_an_index(self):
        data = book("prepare", [7, 2])
        rows = data[TASK]["nodeMap"]
        for name, entry in (("join", {"nodeID": "join", "finished": True}),
                            ("talk", {"nodeID": "talk", "idx": 2, "finished": True})):
            rows[name] = entry
            before = deepcopy(data)
            self.assertEqual(active_step(self.flow, data).index, 3)
            self.assertEqual(data, before)

    def test_resolve_one_inclusive_band_and_keep_fixed_supplies(self):
        snapshot = deepcopy(self.details)
        for level, base in ((1, 9), (3, 9), (4, 12), (10, 12)):
            with self.subTest(level=level):
                grant = self.plan(level)
                self.assertEqual(grant.base_level, base)
                self.assertEqual(grant.weapon, BaseItem(103, 1))
                self.assertEqual(grant.supplies, BaseItem(102, 3))
                self.assertEqual(grant.role.control, 51)
        self.assertEqual(self.details, snapshot)

    def test_no_partial_bundle_for_an_unknown_level_or_overlap(self):
        for level in (False, 0, 11, "1", 1.0):
            with self.assertRaises(Unresolved):
                self.plan(level)
        self.items[4]["levelS"] = 3
        with self.assertRaises(Unresolved):
            self.plan(3)

    def test_selection_or_nested_roster_cannot_authorize_a_join(self):
        for player in ({"Role_roleID": ROLE}, {"Role_roleID": "other"},
                       {"Reliquary_nowReliquaryID": 4},
                       {"Role_roleData": {ROLE: {}}},
                       {"Role_roleID": "other", "Role_roleData": {ROLE: {}}},
                       {"roleData": {ROLE: {}}}, {"roleId": ROLE}, {"roleID": "other"}):
            with self.subTest(player=player):
                before = deepcopy(player)
                with self.assertRaises(Unresolved):
                    self.plan(owned=player)
                self.assertEqual(player, before)

    def test_only_the_formal_roster_with_the_joining_role_blocks_a_repeat(self):
        roster = {"other": {}}
        self.assertEqual(self.plan(owned=roster), self.plan(owned={}))
        roster[ROLE] = {}
        with self.assertRaises(Unresolved):
            self.plan(owned=roster)

    def test_role_payment_requires_active_component_and_fresh_control(self):
        for changes in ({"task_data": book()}, {"task_data": book("prepare", [2, 7])},
                        {"claimed_controls": {51}}, {"claimed_controls": None},
                        {"owned": {ROLE: {}}}, {"drop_groups": {"101": {}}},
                        {"drop_groups": {103: {}}}):
            with self.subTest(changes=changes), self.assertRaises(Unresolved):
                self.plan(**changes)
        self.flow["NodeData"]["join"]["Param"]["TaskComponentList"] = []
        with self.assertRaises(Unresolved):
            self.plan()

    def test_unsupported_or_missing_items_fail_the_whole_bundle(self):
        original = deepcopy(self.items[4])
        for extra in ({"LV": 0}, {"dropID": "104"}, {"dropCond": 1}, {"dropWeight": 2},
                      {"deprecated": True}, {"Rate": 1}, {"noCostCull": True}):
            self.items[4] = dict(original, **extra)
            with self.subTest(extra=extra), self.assertRaises(Unresolved):
                self.plan(5)
        self.items[4] = original
        del self.items[2]
        with self.assertRaises(Unresolved):
            self.plan()

    def test_story_and_join_have_separate_sources_and_receipts(self):
        rewards = {TASK: {2: {"step": 2, "ID": TASK, "reward": ["story"]}}}
        args = (book(), self.flow, rewards, self.details, {}, self.controls)
        self.assertEqual(stage_preview(*args, {51}).control, 52)
        with self.assertRaises(Unresolved):
            stage_preview(*args, {52})
        self.assertEqual(self.plan(claimed_controls={52}).role.control, 51)
        with self.assertRaises(Unresolved):
            stage_preview(self.join, *args[1:], set())


class QuestsIntegrationTests(unittest.TestCase):
    """Verify read-only resolvers against server/quests.py records across JSON reloads. -G

    The real quest engine on a real session (no transport) and the real character store in a temporary folder."""

    def setUp(self):
        self.flow = quest()
        self.catalog = {"a": {"id": "chat"}, "b": {"id": "second"}}
        self.scripts = {"chat": script("a", "chat", True), "second": script("b", "second", False)}
        self.gate = use_server(self)
        self.tables = serve_tables(self, self.gate, {
            f"taskData_{TASK}": self.flow,
            "DialogData": {"Data": self.catalog},  # the client knows a conversation by its name
            "Ets2Data/NpcEtsExportData": {"room_chair": {"prefabID": "n1", "etsName": "room", "entityKey": "chair",
                                                         "position": [0.0, 0.0, 0.0]}},
            # the Handbook has chapters, so the TaskNewbie step waits for chapter 8 instead of passing by itself
            "HandBookChapterData": {str(level): {} for level in range(1, 9)},
        })
        self.loop = use_loop(self)
        saved = {"roleid": "A", "quests": {}, "questsDone": {str(PREVIOUS): 1}, "topTask": TASK}
        self.db_path.write_text(json.dumps({"avatars": {"A": saved}}), encoding="utf-8")
        self.fail_save = False
        real_replace = os.replace

        def guarded_replace(src, dst):
            if self.fail_save and Path(dst).resolve() == self.db_path:
                raise OSError("synthetic write failure")
            real_replace(src, dst)

        self.enterContext(patch.object(os, "replace", side_effect=guarded_replace))
        self.open_session()

    def open_session(self):
        """A new session on what is on disk: the player stands in Haven, next to the character of the first step."""
        import quests
        self.gate.DB = self.gate.GateDb(str(self.db_path))
        self.session = make_session(self.gate, self.gate.DB.avatars()["A"])
        self.session.filled = self.session.space_id  # he has arrived: the client gets the steps
        self.session.settled, self.session.position = True, (0.0, 0.0, 0.0)
        self.q = self.session.quests
        self.q.people = {b"npc": "room_chair"}
        quests.script.cache_clear()

    def on_disk(self):
        return json.loads(self.db_path.read_text(encoding="utf-8"))["avatars"]["A"]

    def test_quests_record_and_json_reload_end_to_end(self):
        self.assertTrue(self.q.take(TASK))
        record = {TASK: self.q.record(TASK)}
        self.assertEqual(active_step(self.flow, record).index, 2)
        first = talk_objective("player", 1, record, self.flow, self.catalog, self.scripts)
        self.assertEqual((first.node, first.placement, first.dialogue, first.lines),
                         ("talk", "chair", "chat", (9, 4)))

        # Advance through Quests.talk / Quests.talked, then reload session & tables via JSON.
        self.q.talk("chat", b"npc")
        self.assertEqual(self.q.talks, {"chat"})
        self.q.talked("chat")
        self.assertEqual(self.on_disk()["quests"][str(TASK)], {"node": "join", "done": [2]})
        flow = json.loads(json.dumps(self.flow))
        catalog = json.loads(json.dumps(self.catalog))
        scripts = json.loads(json.dumps(self.scripts))
        self.tables[f"taskData_{TASK}"] = flow
        self.open_session()

        record = {TASK: self.q.record(TASK)}
        self.assertEqual(active_step(flow, record).index, 7)
        second = talk_objective("player", 2, record, flow, catalog, scripts)
        self.assertEqual((second.node, second.placement, second.dialogue, second.can_skip, second.lines),
                         ("join", None, "second", False, (9, 4)))

        # Verify join_bundle resolves on the reloaded Quests.record output.
        rt = RewardTests()
        rt.setUp()
        bundle = join_bundle(record, flow, rt.details, rt.controls, {}, rt.role, {}, 4, set())
        self.assertEqual((bundle.step.node, bundle.role.control, bundle.base_level), ("join", 51, 12))

        # Save failure on Quests.finish must roll back cleanly so active_step stays on "join".
        before = self.db_path.read_bytes()
        self.fail_save = True
        with self.assertRaises(OSError):
            self.q.finish(TASK, "join")
        self.fail_save = False
        self.assertEqual(self.db_path.read_bytes(), before)
        self.assertEqual(active_step(flow, {TASK: self.q.record(TASK)}).index, 7)
        self.assertEqual(self.session.calls("Task.EndTaskNodeFromServer"), [])  # the client was told nothing

        # Retry advances to "prepare" (index 3 < 7); reload and verify preparation().
        self.q.finish(TASK, "join")
        self.assertEqual(self.session.calls("Task.EndTaskNodeFromServer"), [(TASK, "join", 0)])
        self.open_session()
        record = {TASK: self.q.record(TASK)}
        self.assertEqual(active_step(flow, record).index, 3)
        prep = preparation(record, flow, {7: {"id": 7, "mustTargets": [11, 12]}}, {11}, set())
        self.assertEqual((prep.target_level, prep.previous_chapter, prep.outstanding), (8, 7, (12,)))
        with self.assertRaises(Unresolved):
            preparation(record, flow, {7.0: {"id": 7, "mustTargets": [11, 12]}}, {11}, set())

        # Finishing the final objective records completion and clears active tracking.
        self.q.finish(TASK, "prepare")
        self.assertNotIn(str(TASK), self.q.active())
        self.assertEqual(self.session.avatar["questsDone"][str(TASK)], 1)
        self.assertFalse(self.session.avatar.get("topTask"))  # upstream follows "no quest" (0) when no other one is left
        done = self.on_disk()
        self.assertNotIn(str(TASK), done["quests"])
        self.assertEqual(done["questsDone"][str(TASK)], 1)
        self.assertFalse(done.get("topTask"))


if __name__ == "__main__":
    unittest.main()
