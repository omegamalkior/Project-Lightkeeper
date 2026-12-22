"""Validate trial checkpoints at the boundary between progress and rewards."""
import copy
import math

from .store import check


_CHECKPOINT_FIELDS = {"step", "line", "position", "unlocked", "target", "equipped"}


def validate_checkpoint(definition, record):
    """The producer supplies its own mission definition. It is never serialized."""
    count = len(definition.steps)
    check(count > 0 and len(definition.points) == len(definition.conversations) == count,
          "Incomplete mission definition")
    check(type(record) is dict, "Missing checkpoint")
    step, line = record.get("step"), record.get("line", 0)
    check(type(step) is int and 0 <= step <= count, "Invalid objective")
    done = step == count
    limit = 0 if done else len(definition.conversations[step])
    check(type(line) is int and 0 <= line <= limit, "Invalid dialogue line")
    if done:
        for key, expected in (("unlocked", definition.reward), ("target", definition.target)):
            check(type(expected) is int and expected > 0 and type(record.get(key)) is int
                  and record[key] == expected, "Completion does not match this mission")
        check(type(record.get("equipped")) is bool, "Invalid completion flag")
    else:
        check(not {"unlocked", "target", "equipped"}.intersection(record),
              "An unfinished objective cannot contain an unlock")
    if not step and not line:
        check(set(record) == {"step"}, "Invalid acceptance checkpoint")
        return False
    point = definition.points[step if line else step - 1]
    xyz = record.get("position")
    check(type(xyz) is list and len(xyz) == 3
          and all(type(v) in (float, int) and abs(v) <= 3.4028234663852886e38 for v in xyz)
          and math.isfinite(point.radius) and 0 <= math.dist(xyz, point.xyz) <= point.radius,
          "Checkpoint outside its objective")
    return done


def save_checkpoint(profile, role, definition, record, credit, *, imported_claim=None):
    """Commit a validated checkpoint and its first completion as one transaction.

    The local producer must already have checked objective eligibility. Pass a
    credit(draft) function that updates the other system and returns True.
    For a legacy completion only, explicitly say whether its old receipt exists.
    """
    key = definition.key
    check(type(key) is str and key.strip(), "Missing mission ID")
    saved = copy.deepcopy(record)
    if imported_claim is not None:
        check(type(imported_claim) is bool and type(saved) is dict, "Invalid import")
        # Early trial completions lacked the target. Still require the final
        # objective, location, reward and flag to match the selected definition.
        saved.setdefault("target", definition.target)
    done = validate_checkpoint(definition, saved)
    check(imported_claim is None or done, "Only a completion can import a claim")

    def write(draft):
        missions = draft.system("missions")
        old = missions.get(key)
        if old is not None:
            if imported_claim is not None:
                check(old == saved or old == record, "An import cannot replace existing progress")
            else:
                validate_checkpoint(definition, old)
        if imported_claim is None:
            step = old["step"] if old else 0
            delta = saved["step"] - step
            check(delta in (0, 1), "Cannot skip or rewind an objective")
            if old and not delta:
                check(saved.get("line", 0) >= old.get("line", 0), "Cannot rewind dialogue")
                # Preserve this objective's extras on partial updates. A new
                # objective must not inherit the last room's transient flags.
                for field, value in old.items():
                    if field not in _CHECKPOINT_FIELDS:
                        saved.setdefault(field, value)
        # Replaying a completion must not restore an old equipment choice,
        # position or extension field after a later edit.
        if done and draft.claimed("missions", key):
            check(old is not None and validate_checkpoint(definition, old),
                  "Completion receipt has no valid checkpoint")
            return False
        missions[key] = saved
        if done and draft.claim("missions", key) and imported_claim is not True:
            check(credit(draft) is True, "Completion credit did not succeed")
        return True

    return profile.transact(role, write)


def set_reward_equipped(profile, role, definition, enabled):
    """Change only the selection on a completed mission in the current draft."""
    check(type(enabled) is bool, "Invalid equipment selection")

    def select(draft):
        record = draft.system("missions").get(definition.key)
        check(draft.claimed("missions", definition.key) and validate_checkpoint(definition, record),
              "Mission reward has not been earned")
        if record["equipped"] == enabled:
            return False
        record["equipped"] = enabled
        return True

    return profile.transact(role, select)
