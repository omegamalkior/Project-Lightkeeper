"""Check one NPC display per arrival using fictional rows and inert counters. -A"""
import ast
from functools import partial
import math
from pathlib import Path
from types import SimpleNamespace
import unittest


GATE = Path(__file__).resolve().parents[1] / "gate.py"


def arrival_fixture(*, remove_guard=False):
    # Only the display filter and the prefix that calls it. Never import the server.
    methods = [n for n in ast.walk(ast.parse(GATE.read_text(encoding="utf-8")))
               if isinstance(n, ast.FunctionDef)]
    display, = [m for m in methods if m.name == "show_people"]
    create = [m for m in methods if m.name == "create_character"]
    arrival, end = next((m, i) for m in methods for i, n in enumerate(m.body)
                        if isinstance(n, ast.Expr) and ast.unparse(n.value) == "self.show_people()")
    arrival.body = arrival.body[:end+1]
    guard, = [n for n in arrival.body if isinstance(n, ast.If)
              and ast.unparse(n.test) == "self.filled == self.space_id"
              and len(n.body) == 1 and isinstance(n.body[0], ast.Return) and not n.orelse]
    if remove_guard:
        arrival.body.remove(guard)

    def row(prefab, group, key):
        return dict(prefabID=prefab, etsName=group, entityKey=key,
                    position=[0., 0., 0.], mapDataID=None)

    tables = {
        "SpaceData": {"sample": {"serverSpaceEvents": ["active"]}},
        "BasePrefab/NpcPrefab": {"known": {"Property": {}, "Conf": {"loopAnim": None}}},
        "DestinationMapData": {}, "VendorItem": {},
        "Ets2Data/NpcEtsExportData": {
            "first": row("known", "active", "wanted"),
            "second": row("known", "other", "outside"),
            "third": row("missing", "active", "absent"),
        },
    }
    scope = dict(__builtins__={}, math=math, min=min, str=str, dict=dict,
                 game_table=tables.__getitem__, NPC_YAW={},
                 combat=SimpleNamespace(table=tables.__getitem__),
                 NPC_CHOICES={"known": [("example", "option")]},
                 interact_cfg=lambda *fields: fields, npc_moves=lambda *_: {})
    subset = ast.Module(body=[display, *create, arrival], type_ignores=[])
    exec(compile(subset, "<arrival-check>", "exec"), scope)

    created = []

    def record(_, props, position):
        created.append((props["entityKey"], props["Interact_cfgs"]))
        return len(created)

    state = SimpleNamespace(filled=None, people=set(), create_in_space=record,
                            join_scripts=lambda: None,
                            quests=SimpleNamespace(prepare=lambda: None, doubles=set),
                            rewards=SimpleNamespace(new_day=lambda: None))
    if create:
        state.create_character = partial(scope["create_character"], state)
    state.show_people = lambda: scope[display.name](state)
    return scope[arrival.name], state, created


def arrival_counts(*, remove_guard=False):
    arrive, state, created = arrival_fixture(remove_guard=remove_guard)
    counts = []
    for room in ("empty", "a", "a", "b", "b"):
        state.space_id = room
        state.spaceno = "empty" if room == "empty" else "sample"
        arrive(state, None)
        counts.append(len(created))
    return counts, created


class ArrivalTest(unittest.TestCase):
    def test_repeated_arrival_and_new_space(self):
        counts, created = arrival_counts()
        self.assertEqual(counts, [0, 1, 1, 2, 2])
        self.assertEqual(created, [("wanted", [("example", "option")])] * 2)

    def test_control_without_same_space_guard(self):
        counts, _ = arrival_counts(remove_guard=True)
        self.assertEqual(counts, [0, 1, 2, 3, 4])

    def test_quest_character_replaces_the_ambient_copy(self):
        arrive, state, created = arrival_fixture()
        state.spaceno = "sample"
        state.space_id = "a"
        state.quests.doubles = lambda: {"known"}
        arrive(state, None)
        self.assertEqual(created, [])
        state.create_character(dict(prefabID="known", etsName="active", entityKey="new",
                                    position=[0., 0., 0.]), quest=True)
        arrive(state, None)
        self.assertEqual(created, [("new", [])])
        self.assertEqual(len(state.people), 1)


if __name__ == "__main__":
    unittest.main()
