"""Shared checks and adapters for the offline mission, XP and Haven panel.

Each caller supplies a definition loaded by the local server. The save never
defines its own completion threshold or reward. No client data is bundled.
"""
import math
import time
from types import SimpleNamespace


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


def _credit(data, role, event, amount, award):
    """Translate the ordinary balance for the receipt writer, then publish both views."""
    player = data["avatars"][role]
    teams = data.get("team_progress", {})
    team = teams.get(role, {})
    if event in team.get("receipts", {}):
        return data
    current = data
    if "teamLevel" in player or "teamExp" in player:
        info = player.get("pub_info", {})
        level = player.get("teamLevel", info.get("teamLevel", 1))
        xp = player.get("teamExp", team.get("xp", 0))
        # The initial roster may supply level one before any XP journal exists.
        # A real journal is stronger evidence. Never reset a paid progression.
        previous = info.get("teamLevel", level)
        if (type(level) is not int or level < 1 or type(xp) is not int or xp < 0
                or type(previous) is not int
                or (previous != level and (team or previous != 1))
                or type(team.get("xp", xp)) is not int or team.get("xp", xp) != xp):
            raise ValueError("Conflicting saved team progression.")
        if info.get("teamLevel") != level or team.get("xp") != xp:
            prepared = dict(player, pub_info=dict(info, teamLevel=level))
            current = dict(data, avatars={**data["avatars"], role: prepared},
                           team_progress={**teams, role: dict(team, xp=xp)})
    updated = award(current, role, event, amount)
    if updated is current:
        return data
    avatar = updated["avatars"][role]
    info = avatar["pub_info"]
    if "name" not in info or "region" not in info or "lastOnline" not in info:
        info = info.copy()
        info.setdefault("name", avatar.get("name", ""))
        info.setdefault("region", avatar.get("region", 0))
        if "lastOnline" not in info:
            info["lastOnline"] = avatar["lastOnline"] if "lastOnline" in avatar else int(time.time())
    row = dict(avatar, pub_info=info)
    balance = updated.get("team_progress", {}).get(role, {})
    if "xp" in balance:
        row.update(teamLevel=info["teamLevel"], teamExp=balance["xp"])
    return dict(updated, avatars={**updated["avatars"], role: row})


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
            data = _credit(data, role, "mission:" + mission.key, amount, award)
    return data


def save_mission(profile, role, mission, record, *, imported_claim=None):
    """Join a GameProfile checkpoint, XP and roster in one store transaction."""
    from progress.checkpoint import save_checkpoint
    import team_xp

    def credit(draft):
        # save_checkpoint already reserved the mission claim. Check the older
        # XP receipt in this role's draft without counting the new reservation.
        avatar, team = draft.system("avatar"), draft.system("team")
        owner = avatar["roleid"]
        if str(role) != owner:
            raise ValueError("Mismatched credit owner.")
        current = {"avatars": {owner: avatar}, "team_progress": {owner: team}}
        updated = _credit(current, owner, "mission:" + mission.key,
                          team_xp.MISSION_XP, team_xp.award)
        if updated is not current:
            paid = updated["avatars"][owner]
            for key in ("pub_info", "teamLevel", "teamExp"):
                avatar[key] = paid[key]
            team.update(updated["team_progress"][owner])
        return True

    return save_checkpoint(profile, role, mission, checkpoint(mission, record), credit,
                           imported_claim=imported_claim)


def _selected(avatar, play, starting):
    if "role" in avatar:
        name = avatar["role"]
        if (not isinstance(name, str) or not name.startswith("h") or not name[1:].isascii()
                or not name[1:].isdecimal() or name[1] == "0"):
            raise ValueError("Invalid saved character.")
        return int(name[1:])
    return play.get("character", starting)


def _roster(public, name):
    """Keep the complete, already restored roster, including upgraded weapons."""
    roles = public.get("Role_roleData")
    weapons = public.get("Backpack_weaponData")
    if not isinstance(roles, dict) or not isinstance(weapons, dict):
        raise ValueError("Incomplete equipment tables.")
    active = roles.get(name)
    if not isinstance(active, dict) or active.get("roleId", name) != name:
        raise ValueError("Missing selected character.")
    equipped = active.get("equips")
    shown = public.get("Equip_weaponUid", equipped)
    if (not isinstance(equipped, dict) or not isinstance(shown, dict)
            or any(shown.get(slot) != uid for slot, uid in equipped.items())
            or any(slot not in equipped and slot != "superability" for slot in shown)
            or any(not isinstance(uid, str) or uid not in weapons for uid in shown.values())):
        raise ValueError("Mismatched equipped weapon.")
    return dict(Role_roleData=roles, Backpack_weaponData=weapons, Equip_weaponUid=shown.copy())


def character_view(snapshot, mission, starting, *, public_fields, saved_fields,
                   loadout, primary_weapon, overrides=None, known_characters=None):
    """Build one ordinary character view from one detached Profile.read result.

    Both field builders receive (snapshot, character). Pass the existing
    loadout(role, character) builder or None for older rows without cards.
    Pass the roster's known role keys to check trial choices and play fallbacks.
    The separate inventory lookup uses only this revision's equipment. Its
    copy IDs are independent of the weapon UIDs in the displayed roster.
    """
    avatar = snapshot.system("avatar")
    role = avatar["roleid"]
    record = snapshot.system("missions").get(mission.key, {})
    initial = _selected(avatar, snapshot.system("play"), starting)
    selected = login_character(mission, record, initial)
    if known_characters is not None and f"h{selected}" not in known_characters:
        # An unavailable trial choice must leave the native character alone.
        selected = initial if "role" in avatar else starting
        if f"h{selected}" not in known_characters:
            raise ValueError("Missing native character.")
    if type(selected) is not int or selected <= 0:
        raise ValueError("Invalid selected character.")

    public = public_fields(snapshot, selected)
    saved = saved_fields(snapshot, selected)
    character = "Reliquary_nowReliquaryID"
    pairing = "Role_roleID"
    cards = "Role_roleData" in public or "Backpack_weaponData" in public
    base = avatar.get("prefabID", "")
    for fields, paired in ((saved, True), (public, pairing in public)):
        if type(fields.get("uid")) is not int or str(fields["uid"]) != role:
            raise ValueError("Mismatched character owner.")
        # A saved prefab describes the base character. The current reader
        # resolves the selected character's own appearance and any fallback.
        if fields.get("charid") != base and not (
                cards and paired and fields.get("charid") == public.get("charid")
                and public.get("charid") and (selected != starting or not base)):
            raise ValueError("Mismatched character appearance.")
        # Older public rows have only an unpaired default character.
        if not paired:
            continue
        if (type(fields.get(character)) is not int or fields[character] != selected
                or fields.get(pairing) != f"h{selected}"):
            raise ValueError("Mismatched character selection.")

    season, shown = "Season_seasonID", "Season_showedSeasonID"
    result = {**public, **saved}
    if cards:
        if pairing not in public:
            raise ValueError("Unpaired roster.")
        result.update(_roster(public, f"h{selected}"))
        for key in ("charid", "bodyType"):
            if key in public:
                result[key] = public[key]
    elif loadout is not None:
        result.update(loadout(role, selected))
    for key in (season, shown):
        if key in public:
            result[key] = public[key]
    for key, value in (overrides or {}).items():
        if (key in result and key != season
                and (type(value) is not type(result[key]) or value != result[key])):
            raise ValueError("Conflicting character fields.")
        result[key] = value
    if (season in result or shown in result) and (
            type(result.get(season)) is not int or result[season] <= 0):
        raise ValueError("Invalid current season.")
    if shown in result and (type(result[shown]) is not int or result[shown] < 0
                            or result[shown] != avatar.get("showedSeasonID", 0)):
        raise ValueError("Mismatched character season marker.")
    if primary_weapon is None:
        return result, None
    equipment = snapshot.system("equipment")
    inventory = SimpleNamespace(data={"equipment_v1": {role: equipment}})
    primary = primary_weapon(inventory, role, selected)
    if cards:
        copy_id = equipment.get("primary", {}).get(str(selected))
        if copy_id is None and primary is None:
            return result, None
        definition = equipment.get("weapons", {}).get(copy_id)
        if (not isinstance(copy_id, str) or not copy_id.strip()
                or type(definition) is not int or definition < 1
                or not isinstance(primary, tuple) or primary != (copy_id, definition)
                or type(primary[1]) is not int):
            raise ValueError("Mismatched saved primary weapon.")
    return result, primary


def confirm(session, mission, step):
    """Consume the single action associated with an already checked panel version."""
    state = session.progress()
    if type(step) is not int or step != state.get("step", 0):
        return False
    if step == len(mission.steps):
        return session.equip(not state["equipped"])
    return session.interact(step, read_line=True)
