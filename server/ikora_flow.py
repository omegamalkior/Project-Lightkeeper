"""Read-only joins for an accepted quest. Only use the owner's trusted tables. -AA

No game data, time-based advancement, inventory writes or generated quest nodes.
The journal owns activation and completion. The world owns player proximity.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite

from ikora_world import (PREVIOUS, TASK, Objective, RoleGrant, _accepted, _text,
                         role_grant, story_grant)
from mission_route import BaseItem, Unresolved, _direct_item, _row, claim_control, positive


def _one(items):
    if not isinstance(items, (tuple, list)) or len(items) != 1:
        raise Unresolved("Expected one unambiguous reference")
    _text(items[0])
    return items[0]


@dataclass(frozen=True)
class Step:
    node: str
    index: int
    kind: str


def route(flow):
    """Walk the one supported linear flow. Never sort by index or file order."""
    header = _row(flow, "TaskData")
    if (flow.get("isSample") is not False or positive(flow.get("TaskID")) != TASK or
            positive(header.get("taskID")) != TASK or
            _one(header.get("frontTask")) != str(PREVIOUS)):
        raise Unresolved("Wrong task, sample or prerequisite")
    nodes = _row(flow, "NodeData")
    start, end = flow.get("StartNodeID"), flow.get("FinishNodeID")
    _text(start, end)
    current, expected = start, ()
    seen, indices, steps = set(), set(), []
    while current not in seen:
        seen.add(current)
        node = _row(nodes, current)
        prev = node.get("PreNode")
        if not isinstance(prev, (list, tuple)) or tuple(prev) != expected:
            raise Unresolved("Unexpected incoming edge")
        kind, output = node.get("Type"), _row(node, "Output")
        _text(kind)
        if current == end:
            if kind != "TaskFinishNode" or output or not steps or len(seen) != len(nodes):
                raise Unresolved("Unexpected terminal or disconnected node")
            return tuple(steps)
        if current == start:
            if kind != "TaskActivate":
                raise Unresolved("Missing task activation")
        else:
            index = positive(_row(node, "Param").get("idx"))
            if index in indices or kind in ("TaskActivate", "TaskFinishNode"):
                raise Unresolved("Ambiguous task objective")
            indices.add(index)
            steps.append(Step(current, index, kind))
        if set(output) != {"__out__"}:
            raise Unresolved("Missing or branched task output")
        expected, current = (current,), _one(output["__out__"])
    raise Unresolved("Cyclic task output")


def active_step(flow, task_data):
    """Require an unambiguous active node, even if the map has old finished rows."""
    task, nodes = _accepted(task_data)
    if str(TASK) in task_data:
        raise Unresolved("Duplicate journal task")
    active = None
    retained = {}
    for key, entry in nodes.items():
        if not isinstance(entry, Mapping):
            raise Unresolved("Unknown node state")
        ident = entry.get("nodeID")
        if type(ident) is not str or not ident.strip():
            raise Unresolved("Missing journal node identity")
        # Quests.record names only the current node and omits finished.
        # Mixed maps still require an explicit boolean for every entry.
        if "finished" not in entry and (len(nodes) != 1 or key != ident or
                                        not isinstance(entry.get("customData"), Mapping)):
            raise Unresolved("Ambiguous active-only record")
        finished = entry.get("finished", False)
        if type(finished) is not bool:
            raise Unresolved("Unknown node state")
        if finished:
            if ident in retained:
                raise Unresolved("Duplicate finished objective")
            retained[ident] = entry
        elif active is None:
            active = entry
        else:
            raise Unresolved("Multiple active journal nodes")
    if active is None:
        raise Unresolved("Missing active journal node")
    node = active["nodeID"]
    done = task.get("finishIdxs")
    if not isinstance(done, (list, tuple)) or any(type(i) is not int for i in done):
        raise Unresolved("Unknown objective history")
    earlier = set()
    for step in route(flow):
        if step.node == node:
            if retained or len(earlier) != len(done) or earlier != set(done):
                raise Unresolved("History does not match the active objective")
            # Older snapshots omit one or both indices. Check every supplied
            # value against the linked node, including after a reconnect.
            indices = task.get("currentNodeIdxs", (step.index,))
            if (positive(active.get("idx", step.index)) != step.index or
                    not isinstance(indices, (list, tuple)) or len(indices) != 1 or
                    positive(indices[0]) != step.index):
                raise Unresolved("Journal indices disagree with the active objective")
            return step
        # The journal may keep only some finished rows. Match each retained
        # row by identity before the active step, regardless of numeric order.
        if retained:
            old = retained.pop(step.node, None)
            if old is not None and positive(old.get("idx", step.index)) != step.index:
                raise Unresolved("Finished objective index disagrees with the route")
        earlier.add(step.index)
    raise Unresolved("The journal node is outside the task path")


@dataclass(frozen=True)
class Arrival:
    """An entity anchor for the world owner. It does not prove player presence."""

    step: Step
    scene: str
    placement: str
    center: tuple[float, float, float]
    radius: float


def _finite(value):
    return type(value) in (int, float) and isfinite(value)


def arrival_target(task_data, flow, positions):
    """Resolve a spherical entity target against the world's current positions.

    Supply positions keyed by (scene, placement) after applying any live or
    radar updates. For this target type the static node position is unrelated.
    """
    step = active_step(flow, task_data)
    params = flow["NodeData"][step.node]["Param"]
    if (step.kind != "TaskTargetPos" or positive(params.get("targetType")) != 2 or
            positive(params.get("shapeType")) != 1):
        raise Unresolved("Expected a spherical entity target")
    target = _row(params, "target")
    scene, key = target.get("name"), _one(target.get("entity"))
    _text(scene)
    center = positions.get((scene, key)) if isinstance(positions, Mapping) else None
    radius = params.get("range")
    if (not isinstance(center, (tuple, list)) or len(center) != 3 or
            not all(map(_finite, center)) or not _finite(radius) or radius <= 0):
        raise Unresolved("Unknown entity position or range")
    return Arrival(step, scene, key, tuple(center), radius)


def _dialogue(ref, catalog, scripts):
    """Resolve the resource by catalog ID and retain only reachable readable IDs."""
    _text(ref)
    name = _row(catalog, ref).get("id")
    _text(name)
    script = _row(scripts, name)
    meta, lines, lookup = (_row(script, k) for k in ("Data", "Dialogs", "id2uuid"))
    if meta.get("uuid") != ref or meta.get("id") != name or type(meta.get("canSkip")) is not bool:
        raise Unresolved("Dialogue metadata and task reference disagree")
    key = meta.get("startDialog")
    _text(key)
    seen, ids = set(), {}
    integer_keys = False
    while key not in seen:
        seen.add(key)
        line = _row(lines, key)
        number = positive(line.get("readableID"))
        # The table reader returns decimal string keys after a JSON reload.
        # Require one representation per reached line, even if two agree.
        text = str(number)
        numeric = number in lookup
        if numeric == (text in lookup):
            raise Unresolved("Missing or duplicate dialogue line lookup")
        if line.get("id") != key or lookup[number if numeric else text] != key or number in ids:
            raise Unresolved("Dialogue line lookup disagrees")
        integer_keys |= numeric
        ids[number] = None
        links = line.get("nextDialogs")
        if links in ((), []):
            # Python can match True or 1.0 to integer 1. JSON text keys do
            # not need this scan. Unreachable lines do not affect this path.
            if integer_keys and any(type(k) is not int and k in ids for k in lookup):
                raise Unresolved("Invalid numeric dialogue key")
            return name, meta["canSkip"], tuple(ids)
        key = _one(links)
    raise Unresolved("Cyclic dialogue")


def talk_objective(avatar, revision, task_data, flow, catalog, scripts):
    """Resolve a native talk from the current journal, without a guessed binding."""
    step = active_step(flow, task_data)
    if step.kind != "TaskTalk":
        raise Unresolved("This objective is not a conversation")
    params = flow["NodeData"][step.node]["Param"]
    if params.get("actorEntities") not in ((), []):
        raise Unresolved("This talk requires additional actors")
    npc = _row(params, "npc")
    if params.get("skipNpc") is True and npc.get("name") == "" and npc.get("entity") in ((), []):
        placement = None
    elif params.get("skipNpc") is False:
        _text(npc.get("name"))
        placement = _one(npc.get("entity"))
    else:
        raise Unresolved("Ambiguous dialogue target")
    name, skip, lines = _dialogue(params.get("dialogID"), catalog, scripts)
    return Objective(avatar, revision, step.node, placement, name, skip, lines)


@dataclass(frozen=True)
class Preparation:
    """Handbook evidence for the current hint. Only the journal can complete it."""

    target_level: int
    previous_chapter: int
    outstanding: tuple[int, ...]
    chapter_claimed: bool


def preparation(task_data, flow, chapters, completed_targets, claimed_chapters):
    step = active_step(flow, task_data)
    params = flow["NodeData"][step.node]["Param"]
    if step.kind != "TaskNewbie" or positive(params.get("achievementType")) != 1:
        raise Unresolved("Expected a handbook level objective")
    goal = positive(params.get("num"))
    previous = positive(goal - 1)
    chapter = _row(chapters, previous)
    required = chapter.get("mustTargets")
    if (positive(chapter.get("id")) != previous or
            not isinstance(required, (list, tuple)) or not required):
        raise Unresolved("Missing handbook chapter requirements")
    for data in (completed_targets, claimed_chapters):
        if not isinstance(data, (set, frozenset)) or any(type(k) is not int or k <= 0 for k in data):
            raise Unresolved("Missing handbook progress")
    targets = tuple(map(positive, required))
    if len(set(targets)) != len(targets):
        raise Unresolved("Duplicate chapter requirement")
    missing = tuple(k for k in targets if k not in completed_targets)
    return Preparation(goal, previous, missing, previous in claimed_chapters)


@dataclass(frozen=True)
class Target:
    target: int
    event: str
    conditions: tuple[tuple[str, int | str], ...]
    quantity: int
    source: str
    control: int


@dataclass(frozen=True)
class ChapterReview:
    """Progress and claims are distinct. The chapter award has its own policy."""

    goals: tuple[Target, ...]
    incomplete: tuple[int, ...]
    awaiting_claim: tuple[int, ...]
    chapter_source: str
    chapter_received: bool


def _target(target_id, listeners, controls):
    row = _row(listeners, target_id)
    event, condition = row.get("listenEvent"), _row(row, "condition")
    if (positive(row.get("id")) != target_id or row.get("judgeType") != ">=" or
            row.get("isSub") is not False):
        raise Unresolved("Unsupported target rule")
    if event == "TaskStepSuccess":
        keys = {"taskID", "stepIdx"}
    elif event == "GamePlaySucceed":
        keys = {"gamePlayId"}
    elif event == "EquipCondWeaponNum":
        keys = {"equipLv"}
        if "roleID" in condition:
            _text(condition["roleID"])
            keys.add("roleID")
    else:
        raise Unresolved("Unsupported chapter event")
    expected = "maxCover" if event == "EquipCondWeaponNum" else "addOne"
    if set(condition) != keys or row.get("handleType") != expected:
        raise Unresolved("Unknown chapter condition or counter")
    for key in keys - {"roleID"}:
        positive(condition[key])
    source = row.get("targetReward")
    _text(source)
    return Target(target_id, event, tuple(sorted(condition.items())),
                  positive(row.get("targetValue")), source, claim_control(source, controls))


def chapter_review(task_data, flow, chapters, listeners, controls, *, completed,
                   claimed, chapter_level, pending_chapters):
    """Explain a handbook wait using trusted per-avatar progress and definitions.

    A task jump only opens a page. The step-success listener identifies which
    event gives credit. Never award an objective or inventory from this report.
    """
    state = preparation(task_data, flow, chapters, completed, set())
    previous = state.previous_chapter
    chapter = _row(chapters, previous)
    if positive(chapter_level) < previous:
        raise Unresolved("Earlier handbook chapter still active")
    for ids in (claimed, pending_chapters):
        if not isinstance(ids, (set, frozenset)) or any(type(k) is not int or k <= 0 for k in ids):
            raise Unresolved("Missing or invalid handbook claims")
    goals = tuple(_target(t, listeners, controls) for t in chapter["mustTargets"])
    if len({g.control for g in goals}) != len(goals):
        raise Unresolved("Repeated chapter target claim")
    # A dependency on the entire quest would block the final objective forever.
    local = [dict(g.conditions)["stepIdx"] for g in goals if g.event == "TaskStepSuccess"
             and dict(g.conditions)["taskID"] == TASK]
    if len(local) != 1 or local[0] not in task_data[TASK]["finishIdxs"]:
        raise Unresolved("No distinct earlier quest checkpoint for this chapter")
    if any(g.target in claimed and g.target not in completed for g in goals):
        raise Unresolved("Claim without a completed target")
    waiting = tuple(g.target for g in goals if g.target in completed and g.target not in claimed)
    received = chapter_level > previous and previous not in pending_chapters
    if received and (state.outstanding or waiting):
        raise Unresolved("Chapter claim conflicts with required target history")
    source = chapter.get("chapterReward")
    _text(source)
    return ChapterReview(goals, state.outstanding, waiting, source, received)


def _unclaimed(control, claimed_controls):
    if (not isinstance(claimed_controls, (set, frozenset)) or
            any(type(i) is not int for i in claimed_controls) or control in claimed_controls):
        raise Unresolved("Unknown claim history or existing receipt")


def stage_preview(task_data, flow, rewards, details, drop_groups, controls, claimed_controls):
    """Preview the current task step independently of its component rewards."""
    step = active_step(flow, task_data)
    grant = story_grant(task_data, step.node, flow["NodeData"], rewards, details,
                        drop_groups, controls)
    _unclaimed(grant.control, claimed_controls)
    return grant


@dataclass(frozen=True)
class JoinBundle:
    """One claim. A base level still requires the owner's equipment policy."""

    step: Step
    source: str
    role: RoleGrant
    supplies: BaseItem
    weapon: BaseItem
    base_level: int


def _weapon_option(row, source, drop_groups):
    if "rankRange" in row and "levelS" not in row and "levelE" not in row:
        span = row["rankRange"]
    elif "rankRange" not in row:
        span = (row.get("levelS"), row.get("levelE"))
    else:
        raise Unresolved("Ambiguous equipment range")
    if not isinstance(span, (tuple, list)) or len(span) != 2:
        raise Unresolved("Expected an inclusive equipment range")
    start, end = map(positive, span)
    base = positive(row.get("LV"))
    item = _direct_item({k: v for k, v in row.items()
                         if k not in ("rankRange", "levelS", "levelE", "LV")},
                        source, drop_groups)
    if start > end or item.count != 1:
        raise Unresolved("Invalid equipment row")
    return start, end, item, base


def join_bundle(task_data, flow, details, controls, drop_groups, role, owned,
                reward_level, claimed_controls):
    """Plan the bundle on its own node. A preview never authorizes a payment.

    Use the player's reward level. The owner still must verify the finish event,
    recheck the receipt and commit roster, equipment, supplies and progress once.
    """
    step = active_step(flow, task_data)
    params = flow["NodeData"][step.node]["Param"]
    components = params.get("TaskComponentList")
    if (step.kind != "TaskTalk" or params.get("skipNpc") is not True or
            not isinstance(components, (tuple, list)) or
            components.count("TaskRewardComponent") != 1 or
            params.get("ex_reward_times") not in ((), [])):
        raise Unresolved("No supported join reward at this objective")
    source = _one(params.get("reward"))
    grant = role_grant(source, details, controls, role, owned)
    _unclaimed(grant.control, claimed_controls)
    if not isinstance(drop_groups, Mapping):
        raise Unresolved("Missing drop lookup")
    positive(reward_level)
    supplies, options = [], []
    for row in details[source].values():
        if row.get("deprecated") is not False or row.get("noCostCull") is not False:
            raise Unresolved("Unknown or inactive reward policy")
        if row.get("source") == "Mission_Normal":
            item = _direct_item(row, source, drop_groups)
            if item.item_id != grant.item:
                supplies.append(item)
        elif row.get("source") == "Mission_High":
            options.append(_weapon_option(row, source, drop_groups))
        else:
            raise Unresolved("Unsupported mission reward type")
    matches = [(item, base) for low, high, item, base in options if low <= reward_level <= high]
    if len(supplies) != 1 or len(matches) != 1 or len({r[2] for r in options}) != 1:
        raise Unresolved("Expected supplies and one matching weapon variant")
    weapon, base = matches[0]
    if weapon.item_id in (grant.item, supplies[0].item_id):
        raise Unresolved("Equipment conflicts with another item")
    return JoinBundle(step, source, grant, supplies[0], weapon, base)
