"""Ikora's quest, between a trusted world/journal and the native UI. -AA

No entity registration, storage, transport, polling, or replacement UI. The world
owner supplies the active node, in-range NPC and verified local dialogue binding.
Player input alone must never create an Objective or authorize a reward.
"""
from collections.abc import Mapping
from dataclasses import dataclass

from mission_route import (StageReward, Unresolved, _exact_int_key, active_stage, claim_control,
                           prerequisites_met)


TASK = 10157
PREVIOUS = 10156
ROLE = "h102"


def has_predecessor(task, finished):
    """Check only the known story link. Admission stays with the journal."""
    # Guide visibility (including notRun) and publication are separate checks.
    if (not isinstance(task, Mapping) or type(task.get("ID")) is not int or
            task["ID"] != TASK or task.get("frontTask") != [str(PREVIOUS)]):
        return False
    return TASK not in finished and prerequisites_met(task, finished, {})


def _text(*values):
    if any(type(v) is not str or not v.strip() for v in values):
        raise Unresolved("Missing or malformed interaction identity")


def _accepted(task_data):
    if not isinstance(task_data, Mapping):
        raise Unresolved("Missing task journal")
    if str(TASK) in task_data:
        raise Unresolved("Duplicate journal task")
    if TASK not in task_data or not _exact_int_key(task_data, TASK):
        raise Unresolved("The quest is not accepted")
    task = task_data[TASK]
    if (not isinstance(task, Mapping) or type(task.get("taskID")) is not int or
            task["taskID"] != TASK or type(task.get("taskAcceptStatus")) is not int or
            task["taskAcceptStatus"] != 2):
        raise Unresolved("The quest is not accepted")
    nodes = task.get("nodeMap")
    if not isinstance(nodes, Mapping):
        raise Unresolved("Missing journal node map")
    return task, nodes


def _current(task_data, node):
    _text(node)
    task, nodes = _accepted(task_data)
    matches = [r for r in nodes.values() if isinstance(r, Mapping) and r.get("nodeID") == node]
    if len(matches) != 1 or matches[0].get("finished", False) is not False:
        raise Unresolved("Expected one active copy of the specified journal node")
    return task


@dataclass(frozen=True)
class StoryGrant:
    stage: StageReward
    control: int


def story_grant(task_data, node, flow_nodes, rewards, details, drop_groups, controls):
    """Read a base grant for an active node. The journal owns proof of completion.

    The caller must commit the event, control receipt and inventory together.
    Never use a reward preview, login, or the mere presence of a node as the event.
    """
    task = _current(task_data, node)
    stage = active_stage(TASK, node, flow_nodes, rewards, details, drop_groups)
    done = task.get("finishIdxs")
    if (not isinstance(done, (list, tuple)) or any(type(v) is not int for v in done) or
            stage.step in done):
        raise Unresolved("Missing completion history or stage already finished")
    if len(stage.sources) != 1:
        raise Unresolved("Multiple sources need a combined policy")
    return StoryGrant(stage, claim_control(stage.sources[0], controls))


@dataclass(frozen=True)
class Objective:
    """Server-owned snapshot. Change revision whenever this objective is replaced."""

    avatar: str
    revision: int
    node: str
    placement: str | None
    dialogue: str
    can_skip: bool = True
    lines: tuple[int, ...] = ()

    @classmethod
    def from_journal(cls, avatar, revision, task_data, node, bindings):
        """bindings maps a verified flow node to its exact (placement, dialogue)."""
        _current(task_data, node)
        pair = bindings.get(node) if isinstance(bindings, Mapping) else None
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise Unresolved("No verified dialogue binding for this node")
        _text(*pair)
        return cls(avatar, revision, node, pair[0], pair[1])

    def __post_init__(self):
        _text(self.avatar, self.node, self.dialogue)
        if self.placement is not None:
            _text(self.placement)
        elif not self.lines:
            raise Unresolved("Scripted playback requires a verified dialogue path")
        if (type(self.can_skip) is not bool or type(self.lines) is not tuple or
                any(type(i) is not int or i <= 0 for i in self.lines) or
                len(self.lines) != len(set(self.lines))):
            raise Unresolved("Invalid playback policy")
        if type(self.revision) is not int or self.revision < 0:
            raise Unresolved("Missing journal revision")


@dataclass(frozen=True)
class FinishedTalk:
    objective: Objective
    npc: str | None
    skipped: bool
    last_line: int | None


class Conversation:
    """One per offered NPC interaction. Discard on exit, cancellation or reconnect.

    Pass a fresh journal snapshot on every call. Delivery is the caller's job.
    This object never advances a quest, pays a reward or treats time as dialogue.
    """

    @classmethod
    def from_world(cls, objective, npc, scene, actor, flow_nodes, npc_export):
        """Validate an active talk against the world owner's in-range actor.

        TaskTalk.Init and TaskNodeBase._AddTaskCheckData use the name and
        entity list in Param.npc. The export is keyed by scene and placement.
        A guide marker, character ID or nearby copy is insufficient.
        """
        _text(scene)
        if (not isinstance(objective, Objective) or not isinstance(actor, Mapping) or
                not isinstance(flow_nodes, Mapping) or not isinstance(npc_export, Mapping)):
            raise Unresolved("Missing world or quest evidence")
        node = flow_nodes.get(objective.node)
        if not isinstance(node, Mapping) or node.get("Type") != "TaskTalk":
            raise Unresolved("Expected a talk node in this task flow")
        params = node.get("Param")
        if not isinstance(params, Mapping):
            raise Unresolved("Missing parameters for this talk node")
        if params.get("skipNpc", False) is not False:
            raise Unresolved("A scripted dialogue cannot be selected on an NPC")
        target = params.get("npc")
        if not isinstance(target, Mapping) or target.get("name") != scene:
            raise Unresolved("Wrong scene for this interaction")
        keys = target.get("entity")
        if not isinstance(keys, (list, tuple)) or objective.placement not in keys:
            raise Unresolved("Placement is not a talk target")
        key, prefab = actor.get("entityKey"), actor.get("prefabID")
        _text(key, prefab)
        record = npc_export.get(f"{scene}_{key}")
        if (actor.get("id", npc) != npc or actor.get("etsName", scene) != scene or
                key != objective.placement or not isinstance(record, Mapping) or
                record.get("etsName") != scene or record.get("entityKey") != key or
                record.get("prefabID") != prefab):
            raise Unresolved("Actor and NPC placement export disagree")
        return cls(objective, npc, key)

    def __init__(self, objective, npc, placement):
        if npc is not None or placement is not None:
            _text(npc, placement)
        if (not isinstance(objective, Objective) or npc == objective.avatar or
                placement != objective.placement):
            raise Unresolved("Wrong NPC placement for this objective")
        self._objective = objective
        self._npc = npc
        self._state = "ready"
        self._last_line = None

    def _check(self, current, sender, expected, state):
        if current != self._objective:
            self._state = "expired"
            raise Unresolved("Stale journal objective")
        if sender != expected or self._state != state:
            raise Unresolved("Wrong actor or interaction phase")

    @classmethod
    def scripted(cls, objective):
        """Create a player-only conversation for a trusted skipNpc node."""
        if not isinstance(objective, Objective) or objective.placement is not None:
            raise Unresolved("A placed NPC requires a native interaction")
        return cls(objective, None, None)

    def begin(self, current):
        """Called by the journal on activation, never by a player choice."""
        if self._npc is not None:
            raise Unresolved("A placed NPC cannot start automatically")
        self._check(current, None, None, "ready")
        self._state = "playing"
        return {"id": current.dialogue, "fromType": 2, "taskID": TASK,
                "taskNodeID": current.node, "actorEntities": []}

    def choices(self, current, sender):
        """An NPC requested choices. A second request may refresh the same offer."""
        if self._npc is None:
            raise Unresolved("A scripted talk offers no NPC choice")
        if self._state == "ready":
            self._check(current, sender, self._npc, "ready")
            self._state = "offered"
        self._check(current, sender, self._npc, "offered")
        # Task dialogue, task origin, normal interaction. Never auto-select it.
        choice = {"uiType": 1, "id": current.dialogue, "fromType": 2,
                  "taskNodeID": current.node, "taskID": TASK, "interactData": {},
                  "hookInteract": 0, "autoInteract": 0}
        return self._npc, [choice], -1

    def select(self, current, sender, dialogue):
        """A native choice was selected via the NPC. Return data for player playback."""
        self._check(current, sender, self._npc, "offered")
        if dialogue != current.dialogue:
            raise Unresolved("Dialogue was never offered")
        self._state = "playing"
        return {"id": dialogue, "fromType": 2, "taskID": TASK,
                "taskNodeID": current.node, "entityID": self._npc, "actorEntities": []}

    def record(self, current, sender, dialogue, line):
        self._check(current, sender, self._objective.avatar, "playing")
        if (dialogue != current.dialogue or type(line) is not int or
                (current.lines and line not in current.lines)):
            raise Unresolved("Wrong dialogue or line")
        self._last_line = line

    def finish(self, current, sender, dialogue, skipped, commit):
        """Offer the journal one event. It decides if a skip or a line is sufficient.

        commit must atomically compare the revision, record the transition once and
        return True on success. A failed write is retryable with the same objective.
        """
        self._check(current, sender, self._objective.avatar, "playing")
        if dialogue != current.dialogue or type(skipped) is not bool:
            raise Unresolved("Wrong dialogue or skip state")
        if skipped and not current.can_skip:
            raise Unresolved("Skipping is disabled for this dialogue")
        event = FinishedTalk(current, self._npc, skipped, self._last_line)
        self._state = "committing"
        try:
            if commit(event) is not True:
                raise Unresolved("Journal did not confirm this interaction")
            self._state = "done"
        finally:
            if self._state == "committing":
                self._state = "playing"


@dataclass(frozen=True)
class RoleGrant:
    """A single item routed to formal ownership, never a login selection."""

    role: str
    item: int
    control: int


def role_grant(authorized_source, details, controls, role, owned):
    """Map only the role part of a separately authorized mission source.

    The source must come from the active quest flow, never a UI / text match.
    The caller retains responsibility for resolving the rest of the bundle and
    committing all rewards together. No gear or duplicate conversion is inferred.
    """
    if (not isinstance(role, Mapping) or role.get("roleId") != ROLE or
            role.get("isFormal") is not True or role.get("temporaryRoleFlag") is not False or
            type(role.get("roleItem")) is not int or role["roleItem"] <= 0 or
            not isinstance(owned, Mapping)):
        raise Unresolved("Expected a verified formal role and the current roster")
    # A selected character can appear before the formal roster is available.
    # Looking for a role key in the enclosing player map would miss every owner.
    if any(field in owned for field in ("Role_roleID", "Reliquary_nowReliquaryID",
                                       "Role_roleData", "roleData", "roleID", "roleId")):
        raise Unresolved("Expected the formal roster itself")
    if ROLE in owned:
        raise Unresolved("Existing role needs the duplicate reward policy")
    control = claim_control(authorized_source, controls)
    if not isinstance(details, Mapping) or not isinstance(details.get(authorized_source), Mapping):
        raise Unresolved("Missing role reward details")
    items = []
    for row in details[authorized_source].values():
        if not isinstance(row, Mapping) or row.get("number") != authorized_source:
            raise Unresolved("Mismatched role reward source")
        if row.get("dropID") == str(role["roleItem"]):
            items.append(row)
    if len(items) != 1:
        raise Unresolved("Expected exactly one role entry")
    item = items[0]
    if (item.get("source") != "Mission_Normal" or item.get("deprecated") is not False or
            type(item.get("dropWeight")) not in (int, float) or item["dropWeight"] != 1 or
            any(k in item for k in ("Rate", "Group", "rankRange", "levelS", "levelE",
                                    "LV", "Weight", "dropCond"))):
        raise Unresolved("Not an unconditional mission role item")
    return RoleGrant(ROLE, role["roleItem"], control)
