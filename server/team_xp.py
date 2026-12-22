"""Offline Team XP. No client messages, network access or account-wide state."""
import argparse
import json
import os
from pathlib import Path
import tempfile


# Local balancing values, not recovered live-game rates. Store the rate per role
# so that changing the default cannot reprice XP already earned.
XP_PER_LEVEL = int(os.environ.get("DRGATE_TEAM_XP_PER_LEVEL", "100"))
MISSION_XP = int(os.environ.get("DRGATE_MISSION_XP", "100"))
if XP_PER_LEVEL <= 0 or MISSION_XP <= 0:
    raise ValueError("Team XP settings must be positive")


def positive(value):
    return type(value) is int and value > 0


def _costs(team):
    """Use a role's saved rules before considering the local configuration."""
    if "xp_costs" in team:
        costs = team["xp_costs"]
    else:
        source = os.environ.get("DRGATE_TEAM_XP_CURVE")
        if "xp_per_level" in team or not source:
            return None
        costs = json.loads(Path(source).read_text(encoding="utf-8-sig"))
    if not isinstance(costs, list) or not costs or not all(map(positive, costs)):
        raise ValueError("Expected one positive integer XP cost per level transition")
    return costs


def _rate(team, level, costs):
    if not positive(level):
        raise ValueError("Invalid Team Level")
    if costs is None:
        rate = team.get("xp_per_level", XP_PER_LEVEL)
        if not positive(rate):
            raise ValueError("Invalid saved XP rate")
        return rate
    if level > len(costs) + 1:
        raise ValueError("Team Level exceeds the supplied XP curve")
    return costs[level - 1] if level <= len(costs) else None


def award(data, role, reward_id, amount):
    """Return a new save or the original object if this reward already paid."""
    if not isinstance(reward_id, str) or not reward_id.strip() or not positive(amount):
        raise ValueError("Expected a stable reward ID and positive integer XP")
    avatar = data["avatars"][role]
    teams = data.get("team_progress", {})
    team = teams.get(role, {})
    receipts = team.get("receipts", {})
    if reward_id in receipts:
        return data
    info = avatar.get("pub_info", {})
    level = info.get("teamLevel", 1)
    costs = _costs(team)
    rate = _rate(team, level, costs)
    xp = team.get("xp", 0)
    if type(xp) is not int or xp < 0 or (rate is not None and xp >= rate):
        raise ValueError("Invalid saved team progression")
    xp += amount
    if costs is None:
        gained, xp = divmod(xp, rate)
        level += gained
    else:
        # The final configured level has no outgoing transition. Keep surplus
        # XP there without granting additional levels or converting rewards.
        while rate is not None and xp >= rate:
            xp -= rate
            level += 1
            rate = _rate(team, level, costs)
    if level > 0x7fffffff:
        raise OverflowError("Team level outside the supported integer range")
    updated = dict(avatar, pub_info=dict(info, teamLevel=level))
    progress = dict(team, xp=xp, xp_per_level=rate,
                    receipts={**receipts, reward_id: amount})
    if costs is not None:
        progress["xp_costs"] = costs
    return dict(data, avatars={**data["avatars"], role: updated},
                team_progress={**teams, role: progress})


def settle(data):
    """The local mission producer writes its unlock only on the final step.

    Changing equipment, replaying a checkpoint or reloading cannot pay twice.
    The reward identity excludes the selected character and the payout amount.
    """
    for role, missions in data.get("local_missions", {}).items():
        if role not in data["avatars"]:
            continue
        for key, record in missions.items():
            if (key and positive(record.get("step")) and positive(record.get("unlocked"))
                    and type(record.get("equipped")) is bool and positive(record.get("target"))):
                data = award(data, role, "mission:" + key, MISSION_XP)
    return data


def read(path):
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return None


def commit(path, snapshot, data):
    """Serialize writers and reject stale snapshots, including unrelated saves."""
    payload = json.dumps(data, indent=1).encode("utf-8")
    path = Path(path)
    # Keep the sidecar in place. Closing the handle releases the OS lock even
    # after a crash. Removing it could let a third writer lock a different file.
    with open(str(path) + ".lock", "a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if read(path) != snapshot:
            raise RuntimeError("Save changed on disk. Reload before retrying.")
        tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        try:
            with tmp:
                tmp.write(payload)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        except BaseException:
            Path(tmp.name).unlink(missing_ok=True)
            raise
    return payload


def main():
    parser = argparse.ArgumentParser(description="Inspect an offline save or settle completed missions.")
    parser.add_argument("save", type=Path)
    parser.add_argument("--settle", action="store_true", help="credit completed local missions once")
    args = parser.parse_args()
    snapshot = args.save.read_bytes()
    saved = json.loads(snapshot)
    data = settle(saved) if args.settle else saved
    # Validate the complete report before persisting or reporting any payment.
    lines = []
    for index, (role, avatar) in enumerate(data["avatars"].items(), 1):
        level = avatar.get("pub_info", {}).get("teamLevel", 1)
        team = data.get("team_progress", {}).get(role, {})
        rate = _rate(team, level, _costs(team))
        xp = team.get("xp", 0)
        progress = f"{xp}/{rate}" if rate is not None else f"{xp} (at cap)"
        lines.append(f"Role {index}: Team Level {level}, XP {progress}, claims {len(team.get('receipts', {}))}")
    if data is not saved:
        commit(args.save, snapshot, data)
    for line in lines:
        print(line)


if __name__ == "__main__":
    main()
