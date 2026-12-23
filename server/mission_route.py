"""Read-only rules for task prerequisites and explicit stage rewards. -AA

Inputs are ordinary mappings from the caller's local data. No journal mutations,
currency writes, script execution or network access occur in this module.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
import re


class Unresolved(ValueError):
    """A caller must supply a different table or an authoritative game rule."""


def positive(value):
    if type(value) is not int or value <= 0:
        raise Unresolved("Expected a positive integer")
    return value


def _exact_int_key(container, key):
    for existing in container:
        if existing == key:
            return type(existing) is int
    return False


def _row(table, key):
    if not isinstance(table, Mapping):
        raise Unresolved("Missing table")
    if type(key) is int:
        has_int = key in table
        has_str = str(key) in table
        if has_int and has_str:
            raise Unresolved(f"Duplicate numeric key {key}")
        if has_int:
            if not _exact_int_key(table, key):
                raise Unresolved(f"Invalid numeric key {key}")
            row = table[key]
        elif has_str:
            row = table[str(key)]
        else:
            row = None
    else:
        row = table.get(key)
    if not isinstance(row, Mapping):
        raise Unresolved(f"Missing record for {key}")
    return row


@dataclass(frozen=True)
class Requirement:
    task: int
    node: int | None = None

    @classmethod
    def parse(cls, token):
        if type(token) is not str or not re.fullmatch(r"[1-9][0-9]*(?::[0-9]+)?", token):
            raise Unresolved("Invalid predecessor reference")
        task, sep, node = token.partition(":")
        return cls(int(task), int(node) if sep else None)

    def satisfied(self, finished, active_nodes):
        # IsTaskFinish accepts a fully finished task even for a node-specific link.
        if self.task in finished and _exact_int_key(finished, self.task):
            return True
        if self.node is None or self.task not in active_nodes or not _exact_int_key(active_nodes, self.task):
            return False
        nodes = active_nodes[self.task]
        return self.node in nodes and any(type(n) is int and n == self.node for n in nodes)


def prerequisites(task):
    if not isinstance(task, Mapping):
        raise Unresolved("Missing task")
    values = task.get("frontTask", ())
    if not isinstance(values, (tuple, list)):
        raise Unresolved("Expected a list of prerequisite references")
    return tuple(Requirement.parse(x) for x in values)


def prerequisites_met(task, finished, active_nodes):
    """Match the client's frontTask check, separate from general eligibility.

    Tasks with no predecessor need their own admission path. An empty list of
    references cannot establish that a story transition has been completed.
    """
    refs = prerequisites(task)
    return bool(refs) and all(r.satisfied(finished, active_nodes) for r in refs)


@dataclass(frozen=True)
class BaseItem:
    item_id: int
    count: int


@dataclass(frozen=True)
class StageReward:
    task_id: int
    step: int
    sources: tuple[str, ...]
    items: tuple[BaseItem, ...]

    @property
    def receipt(self):
        """Stable within one avatar. Never derive identity from amounts or equipment."""
        return f"task/{self.task_id}/step/{self.step}"


def _direct_item(row, source, drop_groups, *, ignore=()):
    if row.get("number") != source or row.get("deprecated", False) is not False:
        raise Unresolved("Wrong or inactive reward source")
    ref = row.get("dropID")
    if type(ref) is not str or not re.fullmatch(r"[1-9][0-9]*", ref):
        raise Unresolved("Reward needs a drop resolver")
    if ref in drop_groups or int(ref) in drop_groups:
        raise Unresolved("A drop group outranks a numeric item reference")
    if "Rate" in row or "Group" in row:
        raise Unresolved("Conditional or grouped reward")
    if any(key in row and key not in ignore
           for key in ("rankRange", "levelS", "levelE", "LV", "Weight", "dropCond")):
        raise Unresolved("Reward depends on a condition or a selection")
    count = row.get("dropWeight")
    if (type(count) not in (int, float) or count <= 0 or
            (type(count) is float and (not isfinite(count) or not count.is_integer()))):
        raise Unresolved("Expected a fixed whole quantity")
    return BaseItem(int(ref), int(count))


def resolve_stage(task_id, step, task_rewards, details, drop_groups):
    """Resolve a single stage, following its explicit source list or failing closed.

    Only direct base amounts are returned. A non-deterministic row rejects the
    entire stage so a partial list can never be mistaken for a complete grant.
    """
    positive(task_id)
    positive(step)
    if not isinstance(drop_groups, Mapping):
        raise Unresolved("The drop-group index is required")
    stage = _row(_row(task_rewards, task_id), step)
    if positive(stage.get("ID")) != task_id or positive(stage.get("step")) != step:
        raise Unresolved("Mismatched task or stage")
    sources = stage.get("reward")
    if (not isinstance(sources, (list, tuple)) or not sources or
            any(type(s) is not str or not s.strip() for s in sources)):
        raise Unresolved("No explicit reward sources")
    if len(set(sources)) != len(sources):
        raise Unresolved("Repeated source needs a separate rule")
    items = []
    for source in sources:
        records = _row(details, source)
        if not records:
            raise Unresolved("Empty reward source")
        for entry in records.values():
            if not isinstance(entry, Mapping):
                raise Unresolved("Invalid reward entry")
            items.append(_direct_item(entry, source, drop_groups))
    return StageReward(task_id, step, tuple(sources), tuple(items))


def active_stage(task_id, node_id, node_data, task_rewards, details, drop_groups):
    """Resolve only the current node's own Param.idx, never a later preview.

    The caller supplies the active journal node and that task's NodeData.
    The node ID, its idx, and the ordinal of a visible objective are distinct.
    """
    if type(node_id) is not str or not node_id.strip():
        raise Unresolved("Missing journal node")
    node = _row(node_data, node_id)
    step = positive(_row(node, "Param").get("idx"))
    return resolve_stage(task_id, step, task_rewards, details, drop_groups)


def claim_control(source, controls):
    """Find a single non-refreshing, single-claim control for this source.

    A caller must commit against the returned control in its avatar ledger.
    Recurring, pooled or ambiguous grants need an explicit policy elsewhere.
    """
    if not isinstance(controls, Mapping) or type(source) is not str or not source:
        raise Unresolved("Missing reward control data")
    found = None
    for key, group in controls.items():
        if not isinstance(group, Mapping):
            raise Unresolved("Malformed control group")
        if source not in group:
            continue
        row = _row(group, source)
        control = positive(row.get("controlId"))
        if (type(key) not in (str, int) or str(key) != str(control) or
                row.get("number") != source or found is not None or len(group) != 1):
            raise Unresolved("Ambiguous or shared control")
        if (positive(row.get("controlNum")) != 1 or positive(row.get("limit")) != 1 or
                type(row.get("refreshType")) is not int or row["refreshType"] != 0):
            raise Unresolved("Unsupported reward policy")
        found = control
    if found is None:
        raise Unresolved("No claim control for this source")
    return found
