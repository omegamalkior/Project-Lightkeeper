"""Offline Team XP. No client messages, network access or account-wide state."""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path


# Local balancing values, not recovered live-game rates. Store the rate per role
# so that changing the default cannot reprice XP already earned.
XP_PER_LEVEL = int(os.environ.get("DRGATE_TEAM_XP_PER_LEVEL", "100"))
MISSION_XP = int(os.environ.get("DRGATE_MISSION_XP", "100"))
if XP_PER_LEVEL <= 0 or MISSION_XP <= 0:
    raise ValueError("Team XP settings must be positive")


def positive(value):
    return type(value) is int and value > 0


def level_costs(levels):
    """Extract paid transitions from rewards.team_levels(), excluding the cap."""
    if (not isinstance(levels, dict) or len(levels) < 2
            or not all(map(positive, levels)) or max(levels) != len(levels)):
        raise ValueError("Expected consecutive Team Levels starting at one")
    try:
        costs = [levels[i]["exp"] for i in range(1, len(levels))]
    except (KeyError, TypeError) as exc:
        raise ValueError("Missing Team Level transition cost") from exc
    if not all(map(positive, costs)):
        raise ValueError("Expected one positive integer XP cost per level transition")
    return costs


def _costs(team, levels=None):
    """Keep a role's saved rules, then prefer the caller's current level table."""
    if "xp_costs" in team:
        costs = team["xp_costs"]
    elif "xp_per_level" in team:
        return None
    elif levels is not None:
        return level_costs(levels)
    else:
        source = os.environ.get("DRGATE_TEAM_XP_CURVE")
        if not source:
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
        if rate is not None and not positive(rate):
            raise ValueError("Invalid saved XP rate")
        return rate
    if level > len(costs) + 1:
        raise ValueError("Team Level exceeds the supplied XP curve")
    return costs[level - 1] if level <= len(costs) else None


def _mission_paid(data, role, reward_id):
    """A previously paid import may have only the shared mission receipt."""
    if not reward_id.startswith("mission:") or "lightkeeper_progress" not in data:
        return False
    journal = data["lightkeeper_progress"]
    if (not isinstance(journal, dict) or journal.get("format") != "lightkeeper-progress"
            or type(journal.get("version")) is not int or journal["version"] != 1):
        raise ValueError("Unsupported mission journal")
    try:
        receipts = journal["roles"][role]["receipts"]
    except (KeyError, TypeError) as exc:
        raise ValueError("Missing role receipts") from exc
    if not isinstance(receipts, dict) or not isinstance(receipts.get("missions", {}), dict):
        raise ValueError("Invalid mission receipts")
    missions = receipts.get("missions", {})
    key = reward_id.removeprefix("mission:")
    if key not in missions:
        return False
    if missions[key] is not True:
        raise ValueError("Invalid mission receipt")
    return True


def save_mission_with_xp(profile, role, definition, record, *, imported_claim=None, levels=None):
    """Optional progress.checkpoint adapter. The store owns validation and commit."""
    from progress.checkpoint import save_checkpoint

    def credit(draft):
        # save_checkpoint calls this only for a new claim and has already
        # reserved its journal entry. Check the older XP receipt as well.
        avatar = draft.system("avatar")
        key = avatar["roleid"]
        if str(role) != key:
            raise ValueError("Mismatched Team XP owner")
        team = draft.system("team")
        current = {"avatars": {key: avatar}, "team_progress": {key: team}}
        updated = award(current, key, "mission:" + definition.key, MISSION_XP, levels=levels)
        if updated is not current:
            saved = updated["avatars"][key]
            for field in ("teamLevel", "teamExp", "pub_info"):
                avatar[field] = saved[field]
            team.update(updated["team_progress"][key])
        return True

    return save_checkpoint(profile, role, definition, record, credit,
                           imported_claim=imported_claim)


def balance(avatar, team):
    """Current rewards write both avatar fields. Legacy saves only have the ledger."""
    info = avatar.get("pub_info", {})
    if ("xp_costs" not in team and team.get("xp_per_level", 0) is None
            and ("teamLevel" not in avatar or "teamExp" not in avatar)):
        raise ValueError("A native cap requires a complete current Team XP balance")
    # Never splice two conflicting snapshots or sum their XP. A complete
    # current pair can legitimately be newer than the last mission receipt.
    if ("teamLevel" in avatar) != ("teamExp" in avatar) and team:
        if (("teamLevel" in avatar and avatar["teamLevel"] != info.get("teamLevel", 1))
                or ("teamExp" in avatar and avatar["teamExp"] != team.get("xp", 0))):
            raise ValueError("Inconsistent partial Team XP balance")
    level = avatar.get("teamLevel", info.get("teamLevel", 1))
    xp = avatar.get("teamExp", team.get("xp", 0))
    if not positive(level) or type(xp) is not int or xp < 0:
        raise ValueError("Invalid saved team progression")
    # An initial roster can show its default level before the first credit.
    public = info.get("teamLevel", level)
    if not positive(public) or (public != level and (team or public != 1)):
        raise ValueError("Conflicting saved Team Levels")
    return level, xp


def award(data, role, reward_id, amount, *, levels=None):
    """Return a new save or the original object if this reward already paid."""
    if not isinstance(reward_id, str) or not reward_id.strip() or not positive(amount):
        raise ValueError("Expected a stable reward ID and positive integer XP")
    avatar = data["avatars"][role]
    if avatar.get("roleid", role) != role:
        raise ValueError("Mismatched Team XP owner")
    teams = data.get("team_progress", {})
    team = teams.get(role, {})
    receipts = team.get("receipts", {})
    if reward_id in receipts or _mission_paid(data, role, reward_id):
        return data
    level, xp = balance(avatar, team)
    costs = _costs(team, levels)
    rate = _rate(team, level, costs)
    if rate is not None and xp >= rate:
        raise ValueError("Invalid saved team progression")
    xp += amount
    if costs is None and rate is not None:
        gained, xp = divmod(xp, rate)
        level += gained
    else:
        # The native cap can have no saved curve. Both types of cap have
        # no outgoing rate, so keep their surplus without advancing.
        while rate is not None and xp >= rate:
            xp -= rate
            level += 1
            rate = costs[level - 1] if level <= len(costs) else None
    if level > 0x7fffffff:
        raise OverflowError("Team level outside the supported integer range")
    # The roster reader provides defaults only if the entire public object
    # is absent. A level-only object would suppress the other defaults.
    info = {**avatar.get("pub_info", {}), "teamLevel": level}
    if "name" not in info:
        info["name"] = avatar.get("name", "")
    if "region" not in info:
        info["region"] = avatar.get("region", 0)
    if "lastOnline" not in info:
        info["lastOnline"] = avatar["lastOnline"] if "lastOnline" in avatar else int(time.time())
    updated = avatar.copy()
    updated["teamLevel"] = level
    updated["teamExp"] = xp
    updated["pub_info"] = info
    progress = team.copy()
    progress["xp"] = xp
    progress["xp_per_level"] = rate
    progress["receipts"] = {**receipts, reward_id: amount}
    if costs is not None:
        progress["xp_costs"] = costs
    return {**data, "avatars": {**data["avatars"], role: updated},
            "team_progress": {**teams, role: progress}}


def settle(data, mission=None, *, roleid=None, levels=None):
    """Only the mission adapter can determine which saved steps are final."""
    if mission is None:
        return data
    from haven_state import settle as validated_settlement

    def credit(current, role, key, amount):
        return award(current, role, key, amount, levels=levels)

    return validated_settlement(data, mission, credit, MISSION_XP, roleid=roleid)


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
    parser.add_argument("--archive", type=Path, default=os.getenv("LIGHTKEEPER_HAVEN_TRIAL") or None,
                        help="trusted definition source for the optional mission adapter")
    args = parser.parse_args()
    snapshot = args.save.read_bytes()
    saved = json.loads(snapshot)
    data = saved
    if args.settle:
        if "lightkeeper_progress" in saved:
            parser.error("Use the shared checkpoint writer for managed profiles")
        if not args.archive:
            parser.error("--settle requires a mission definition via --archive")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            from mission import load_archive
            data = settle(saved, load_archive(args.archive))
        except ModuleNotFoundError as exc:
            if exc.name not in ("mission", "haven_state", "progress"):
                raise
            parser.error("--settle requires the optional mission and checkpoint adapters")
    # Validate the complete report before persisting or reporting any payment.
    lines = []
    for index, (role, avatar) in enumerate(data["avatars"].items(), 1):
        team = data.get("team_progress", {}).get(role, {})
        level, xp = balance(avatar, team)
        rate = _rate(team, level, _costs(team))
        progress = f"{xp}/{rate}" if rate is not None else f"{xp} (at cap)"
        lines.append(f"Role {index}: Team Level {level}, XP {progress}, claims {len(team.get('receipts', {}))}")
    if data is not saved:
        commit(args.save, snapshot, data)
    for line in lines:
        print(line)


if __name__ == "__main__":
    main()
