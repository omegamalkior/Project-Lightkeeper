"""Pure rules shared by the offline mission, XP and Haven panel adapters.

Each caller supplies a definition loaded by the local server. The save never
defines its own completion threshold or reward. No client data is bundled.
"""
import math


def checkpoint(mission, record):
    """Return an independent checkpoint after checking its revision and location."""
    if (not mission.steps or len(mission.points) != len(mission.steps)
            or len(mission.conversations) != len(mission.steps)
            or not isinstance(mission.key, str) or not mission.key.strip()):
        raise ValueError("Incomplete mission definition.")
    if type(record) is not dict:
        raise ValueError("Invalid mission record.")
    if not record:
        return {}  # No objective accepted yet.
    step = record.get("step")
    if type(step) is not int or not 0 <= step <= len(mission.steps):
        raise ValueError("Unexpected mission checkpoint.")
    done = step == len(mission.steps)
    line = record.get("line", 0)
    if type(line) is not int or not 0 <= line <= (0 if done else len(mission.conversations[step])):
        raise ValueError("Invalid conversation checkpoint.")
    if done:
        # Older completions omitted the target. An explicit value must match.
        target = record.get("target", mission.target)
        if (type(mission.reward) is not int or mission.reward <= 0 or
                type(mission.target) is not int or mission.target <= 0 or
                type(record.get("unlocked")) is not int or record["unlocked"] != mission.reward or
                type(record.get("equipped")) is not bool or
                type(target) is not int or target != mission.target):
            raise ValueError("Inconsistent reward record.")
    elif any(k in record for k in ("unlocked", "equipped", "target")):
        raise ValueError("Incomplete mission has a reward.")
    if step or line:
        xyz = record.get("position")
        marker = mission.points[step if line else step-1]
        if (not isinstance(xyz, list) or len(xyz) != 3 or
                not all(type(v) in (int, float) and abs(v) <= 3.4028234663852886e38 for v in xyz) or
                not math.isfinite(marker.radius) or not 0 <= math.dist(xyz, marker.xyz) <= marker.radius):
            raise ValueError("Invalid saved position.")
        return dict(record, position=xyz.copy())
    if set(record) != {"step"}:
        raise ValueError("Invalid acceptance checkpoint.")
    return record.copy()


def login_character(mission, record, starting):
    """The character shown at login must also own the selected equipment."""
    state = checkpoint(mission, record)
    return mission.reward if state.get("equipped") else starting


def settle(data, mission, award, amount, *, roleid=None):
    """Hand eligible records to the role's existing one-time receipt writer."""
    roles = data.get("local_missions", {})
    if mission is None or not isinstance(roles, dict):
        return data
    for role in (roles if roleid is None else (str(roleid),)):
        records = roles.get(role)
        if role not in data["avatars"] or not isinstance(records, dict) or mission.key not in records:
            continue
        try:
            record = checkpoint(mission, records[mission.key])
        except ValueError:
            continue
        if record.get("step") == len(mission.steps):
            data = award(data, role, "mission:" + mission.key, amount)
    return data


def confirm(session, mission, step):
    """Consume the single action associated with an already checked panel version."""
    state = session.progress()
    if type(step) is not int or step != state.get("step", 0):
        return False
    if step == len(mission.steps):
        return session.equip(not state["equipped"])
    return session.interact(step, read_line=True)
