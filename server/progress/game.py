"""Bind the shared progress API to the gate's existing character file."""
import copy
import os
from pathlib import Path

from . import Changes, Profile, _id, _validate_role, store
from .checkpoint import save_checkpoint, validate_checkpoint
from .store import check
from .world import position


METADATA = "lightkeeper_progress"
# Keep the original locations used by existing offline handlers. Each field
# has exactly one physical copy and shares the same file replacement.
SECTIONS = {"avatar": "avatars", "missions": "local_missions",
            "team": "team_progress", "equipment": "equipment_v1"}


def _role():
    return {"systems": {}, "characters": {}, "receipts": {}}


def _positive(value):
    return type(value) is int and 0 < value <= 0x7fffffff


def _positive_key(key):
    return (type(key) is str and key.isascii() and key.isdecimal()
            and not key.startswith("0") and _positive(int(key)))


def _check_costs(costs, level):
    check(type(costs) is list and costs and all(map(_positive, costs))
          and _positive(level) and level <= len(costs) + 1, "Invalid saved XP costs")


def _validate_game(game):
    check(type(game) is dict and type(game.get("avatars")) is dict, "Invalid character database")
    avatars = game["avatars"]
    for key, avatar in avatars.items():
        check(type(avatar) is dict and avatar.get("roleid") == key and key.strip(),
              "Mismatched character ID")
        check(type(avatar.get("pub_info", {})) is dict, "Invalid public character information")
        if "bought" in avatar:
            bought = avatar["bought"]
            check(type(bought) is dict, "Invalid shop purchase history")
            for goods, record in bought.items():
                check(_positive_key(goods) and type(record) is list and len(record) == 2
                      and type(record[0]) is int and record[0] >= 0
                      and type(record[1]) is int and record[1] >= 0,
                      "Invalid shop purchase record")
        if "wardrobe" in avatar:
            wardrobe = avatar["wardrobe"]
            check(type(wardrobe) is dict, "Invalid wardrobe record")
            for item, since in wardrobe.items():
                check(_positive_key(item) and type(since) is int and since >= 0,
                      "Invalid wardrobe entry")
    for section in ("local_missions", "team_progress", "equipment_v1"):
        entries = game.get(section, {})
        check(type(entries) is dict, "Invalid saved section")
        for role, entry in entries.items():
            check(role in avatars and type(entry) is dict, "Unowned or invalid saved section")
    for records in game.get("local_missions", {}).values():
        check(all(type(record) is dict for record in records.values()), "Invalid mission record")
    for state in game.get("equipment_v1", {}).values():
        if "weapons" not in state and "primary" not in state:
            # Earlier inventory writers could save only item stacks. Leave
            # both weapon maps absent until a producer needs them.
            items = state.get("items")
            check(type(items) is dict and all(key.strip() and type(count) is int and count >= 0
                                              for key, count in items.items()), "Invalid item-only inventory")
            continue
        weapons, slots = state.get("weapons"), state.get("primary")
        check(type(weapons) is dict and type(slots) is dict, "Invalid equipment record")
        check(all(key.strip() and _positive(value) for key, value in weapons.items()),
              "Invalid weapon definition")
        check(all(type(key) is str and key in weapons for key in slots.values()),
              "Equipped weapon is missing from the bag")
    for role, team in game.get("team_progress", {}).items():
        level = avatars[role].get("pub_info", {}).get("teamLevel")
        check(_positive(level), "Invalid team level")
        avatar = avatars[role]
        check(_positive(avatar.get("teamLevel", level)) and avatar.get("teamLevel", level) == level
              and type(avatar.get("teamExp", team.get("xp"))) is int
              and avatar.get("teamExp", team.get("xp")) == team.get("xp"), "Conflicting saved team totals")
        rate, xp, receipts = team.get("xp_per_level"), team.get("xp"), team.get("receipts")
        if "xp_costs" in team:
            costs = team["xp_costs"]
            _check_costs(costs, level)
            expected = costs[level - 1] if level <= len(costs) else None
            check("xp_per_level" in team and type(rate) is type(expected) and rate == expected,
                  "Saved XP rate disagrees with the team level")
        elif rate is None:
            check("xp_per_level" in team and "teamLevel" in avatar and "teamExp" in avatar,
                  "An unpriced balance requires the current character total")
        else:
            check(_positive(rate), "Invalid saved XP rate")
        check(type(xp) is int and xp >= 0 and (rate is None or xp < rate), "Invalid saved XP")
        check(type(receipts) is dict and all(k.strip() and _positive(v) for k, v in receipts.items()),
              "Invalid XP receipt")


def _native_rate(team, level, rows):
    """Use the current handler's pricing only after it actually changed the balance."""
    check(isinstance(rows, dict), "Invalid team level table")
    row = rows.get(level)
    rate = row.get("exp") if level + 1 in rows and isinstance(row, dict) else None
    check(level + 1 not in rows or _positive(rate), "Invalid active team cost")
    costs = team.get("xp_costs")
    if costs and level <= len(costs) + 1:
        known = costs[level - 1] if level <= len(costs) else None
        if known == rate:
            team["xp_per_level"] = rate
            return
    if costs is None and team.get("xp_per_level") == rate:
        return
    # Migrate an incompatible schedule only if a native award used it.
    # Never extrapolate missing rows or silently reset accumulated XP.
    team.pop("xp_costs", None)
    if (1 < len(rows) and level <= len(rows)
            and all(isinstance(rows.get(i), dict) for i in range(1, len(rows) + 1))):
        costs = [rows[i].get("exp") for i in range(1, len(rows))]
        if all(map(_positive, costs)):
            team["xp_costs"] = costs
    team["xp_per_level"] = rate


def _sync_teams(game, previous, native_levels):
    """Reconcile the gate's level and XP with shared journal edits in one commit."""
    teams = game.get("team_progress", {})
    check(type(teams) is dict and type(game.get("avatars")) is dict, "Invalid team section")
    for role, team in teams.items():
        avatar = game["avatars"].get(role)
        check(type(avatar) is dict and type(avatar.get("pub_info")) is dict and type(team) is dict,
              "Invalid team owner")
        level = avatar.get("pub_info", {}).get("teamLevel")
        check(_positive(level) and type(team.get("xp")) is int, "Invalid team total")
        old = previous.get("team_progress", {}).get(role)
        if old is None:
            prior = previous["avatars"].get(role, {})
            for name, expected in (("teamLevel", level), ("teamExp", team["xp"])):
                active = avatar.get(name, expected)
                check(type(active) is int and active in (prior.get(name), expected),
                      "Conflicting initial team totals")
        else:
            old_level = previous["avatars"][role]["pub_info"]["teamLevel"]
            live_level = avatar.get("teamLevel", old_level)
            live_xp = avatar.get("teamExp", old["xp"])
            check(_positive(live_level) and type(live_xp) is int, "Invalid character total")
            if (live_level, live_xp) == (old_level, old["xp"]) == (level, team["xp"]):
                # Do not stamp the current fields onto an untouched legacy role.
                continue
            # The gate edits the avatar in place. A peer edits the public
            # level and journal instead. Never resolve conflicting edits by
            # silently discarding one side.
            if (live_level, live_xp) != (old_level, old["xp"]):
                check(live_level == level and team["xp"] in (old["xp"], live_xp),
                      "Conflicting team totals")
                if native_levels is not None and team == old:
                    _native_rate(team, level, native_levels())
                elif "xp_costs" in team and level != old_level:
                    costs = team["xp_costs"]
                    _check_costs(costs, level)
                    team["xp_per_level"] = costs[level - 1] if level <= len(costs) else None
                team["xp"] = live_xp
        avatar.update(teamLevel=level, teamExp=team["xp"])


def _prepare_legacy(game):
    # Newly earned items can have integer attribute IDs until the first
    # JSON round trip. Match the existing reader without relaxing Profile's
    # strict key rules elsewhere or collapsing two different keys.
    check(type(game.get("avatars")) is dict, "Invalid character database")
    for avatar in game["avatars"].values():
        check(type(avatar) is dict, "Invalid character record")
        for collection, field in (("artifacts", "randAttr"), ("mods", "attr")):
            records = avatar.get(collection)
            if type(records) is not dict:
                continue
            for record in records.values():
                values = record.get(field) if type(record) is dict else None
                if type(values) is dict and any(type(k) is not str for k in values):
                    check(all(type(k) in (str, int) for k in values), "Invalid attribute key")
                    normalized = {str(k): value for k, value in values.items()}
                    check(len(normalized) == len(values), "Ambiguous attribute keys")
                    record[field] = normalized
    return True


def _validate_play(role):
    world = role["systems"].get("world", {})
    positions = world.get("positions", {})
    check(type(positions) is dict, "Invalid map checkpoints")
    for key, xyz in positions.items():
        check(key.isascii() and key.isdecimal() and _positive(int(key)), "Invalid map ID")
        try:
            position(xyz)
        except ValueError as error:
            raise store.InvalidSave("Invalid map checkpoint") from error
    if "space" in world:
        check(_positive(world["space"]) and str(world["space"]) in positions,
              "Active map has no checkpoint")
    play = role["systems"].get("play", {})
    if "character" in play:
        check(_positive(play["character"]), "Invalid selected character")
    for slot in role["characters"].values():
        if "vitals" in slot:
            values = slot["vitals"]
            check(type(values) is dict and set(values) == {"hp", "maxhp", "shield", "maxshield"}
                  and all(type(v) in (int, float) and 0 <= v <= 3.4028234663852886e38
                          for v in values.values())
                  and 0 < values["hp"] <= values["maxhp"]
                  and values["shield"] <= values["maxshield"] and values["maxshield"] > 0,
                  "Invalid saved health and shield")


class _GameChanges(Changes):
    def __init__(self, data, key):
        super().__init__(data["settings"], data["roles"][key])
        self._game = data["_game"]
        self._key = key

    def system(self, name):
        if name in SECTIONS:
            section = self._game.setdefault(SECTIONS[name], {}).setdefault(self._key, {})
            if name == "team" and not section:
                avatar = self._game["avatars"][self._key]
                info = avatar.setdefault("pub_info", {})
                level = info.setdefault("teamLevel", avatar.get("teamLevel", 1))
                live = avatar.get("teamLevel", level)
                # Before the first journal entry the official roster may
                # still have its initial level of one. Prefer the actual
                # character total only in that unambiguous case.
                check(_positive(level) and _positive(live) and level in (1, live),
                      "Conflicting saved team levels")
                info["teamLevel"] = live
                if "teamExp" in avatar:
                    section["xp"] = avatar["teamExp"]
            return section
        return super().system(name)


class GameProfile(Profile):
    """A single file serves the public Profile API and legacy gameplay handlers."""

    def __init__(self, path, *, native_levels=None):
        self._native_levels = native_levels
        self._open(Path(path).resolve())

    def _publish(self, raw, updated):
        # Older gate handlers retain the roster and individual avatars between
        # actions. Refresh those handles from the validated, reloaded values,
        # never from a draft that a callback can still modify.
        roster = self._data["_game"].get("avatars")
        incoming = updated["_game"]["avatars"]
        if type(roster) is dict:
            for key, saved in incoming.items():
                handle = roster.get(key)
                if type(handle) is dict and handle.get("roleid") == key:
                    handle.clear()
                    handle.update(saved)
                    incoming[key] = handle
            roster.clear()
            roster.update(incoming)
            updated["_game"]["avatars"] = roster
        super()._publish(raw, updated)

    def _retry_season(self):
        """Replay one monotonic marker. Never replay a transaction or merge a whole avatar."""
        baseline = self._decode(self._snapshot)
        for role, row in baseline["_game"]["avatars"].items():
            before = row.get("showedSeasonID", 0)
            requested = self._data["_game"]["avatars"].get(role, {}).get("showedSeasonID", 0)
            if type(before) is int and type(requested) is int and 0 <= before < requested:
                row["showedSeasonID"] = requested
                break
        else:
            raise store.Conflict("Reload before editing newer progress")
        # The one marker must explain every change, including JSON type changes.
        if not store.same_json(baseline, self._data):
            raise store.Conflict("Cannot combine a stale season marker with other changes")

        raw = store.read(self.path)
        latest = self._decode(raw)
        target = latest["_game"]["avatars"].get(role)
        if target is None or latest["revision"] < baseline["revision"]:
            raise store.Conflict("Character or progress generation is no longer available")
        seen = target.get("showedSeasonID", 0)
        check(type(seen) is int and seen >= 0, "Invalid saved season marker")
        self._publish(raw, latest)
        if seen >= requested:
            return False

        def advance(data):
            data["_game"]["avatars"][role]["showedSeasonID"] = requested
            return True

        # Use the same locked comparison once more. A second race is a conflict.
        return self._write(advance, pending_save=True)

    def refresh(self):
        """Reopen a newer complete snapshot at a login boundary, never mid-edit."""
        with self._lock:
            if self._editing:
                raise store.Conflict("Cannot reload while editing")
            raw = store.read(self.path)
            if raw == self._snapshot:
                return False
            check(raw is not None, "Previously saved character file is missing")
            initial = self._decode(self._snapshot)
            if not store.same_json(self._data, initial):
                raise store.Conflict("Unsaved edits cannot be replaced during login")
            updated = self._decode(raw)
            self._publish(raw, updated)
            return True

    @staticmethod
    def _decode(raw):
        game = {"avatars": {}} if raw is None else store.parse(raw)
        _validate_game(game)
        if METADATA in game:
            # Legacy readers expect data to mirror the whole JSON document.
            # Share the nested settings and role sections with the Profile view.
            metadata = game[METADATA]
            check(type(metadata) is dict and "_game" not in metadata, "Invalid progress metadata")
            data = metadata.copy()
        else:
            # No migration writes during import or login. The first actual
            # change carries the metadata and keeps the original as .previous.
            data = store.decode(None, _validate_role)
            data["roles"] = {role: _role() for role in game["avatars"]}
        data["_game"] = game
        store.validate(data, _validate_role, _json_checked=True)
        check(data["roles"].keys() == game["avatars"].keys(), "Progress and roster disagree")
        for role in data["roles"].values():
            check(not SECTIONS.keys() & role["systems"].keys(), "Duplicate gameplay section")
            _validate_play(role)
        return data

    def _encode(self, data, previous):
        game = data["_game"]
        _sync_teams(game, previous["_game"], self._native_levels)
        if METADATA in game:
            existing = game[METADATA]
            check(type(existing) is dict and existing.get("roles") is data["roles"]
                  and existing.get("settings") is data["settings"]
                  and existing.get("format") == store.FORMAT
                  and type(existing.get("version")) is int
                  and existing.get("version") == store.VERSION
                  and type(existing.get("revision")) is int
                  and existing.get("revision") == data["revision"] - 1,
                  "Use the profile API to edit progress metadata")
        else:
            check(data["revision"] == 1, "Cannot remove progress metadata")
        metadata = {k: v for k, v in data.items() if k != "_game"}
        return {**game, METADATA: metadata}

    @staticmethod
    def _view(data, role):
        return _GameChanges(data, _id(role))

    def read(self, role):
        # Return only the selected role's detached data, including its legacy
        # fields. Looking at an absent section must never create it on disk.
        key = _id(role)
        with self._lock:
            saved = copy.deepcopy(self._data["roles"][key])
            for name, section in SECTIONS.items():
                records = self._data["_game"].get(section, {})
                if key in records:
                    saved["systems"][name] = copy.deepcopy(records[key])
            return Changes(copy.deepcopy(self._data["settings"]), saved)

    def register(self, role, *, avatar=None):
        key = _id(role)
        if type(avatar) is not dict or avatar.get("roleid") != key:
            raise ValueError("Register an existing avatar with its matching role ID")

        def add(data):
            if key in data["roles"]:
                raise ValueError("Duplicate avatar ID")
            data["roles"][key] = _role()
            data["_game"]["avatars"][key] = avatar
            return True

        return self._write(add)

    @staticmethod
    def recover_to(source, destination):
        store.recover_file(Path(source).resolve(), Path(destination).resolve(), GameProfile._decode)
        return GameProfile(destination)


def _credit(draft, event, amount, *, first_completion=False, team_levels=None):
    """Use the role's stored costs, including the progression producer's final level."""
    check(type(event) is str and event.strip() and _positive(amount), "Invalid team credit")
    # save_checkpoint reserves the journal entry before calling its credit
    # callback. Outside that callback a journal-only import is already paid.
    if (not first_completion and event.startswith("mission:")
            and draft.claimed("missions", event.removeprefix("mission:"))):
        return False
    team = draft.system("team")
    receipts = team.setdefault("receipts", {})
    if event in receipts:
        return False
    info = draft.system("avatar").setdefault("pub_info", {})
    level = info.get("teamLevel", 1)
    check(_positive(level), "Invalid team level")
    if "xp_per_level" not in team and "xp_costs" not in team:
        source = os.environ.get("DRGATE_TEAM_XP_CURVE") if first_completion else None
        if source or (team_levels is not None and "DRGATE_TEAM_XP_PER_LEVEL" not in os.environ):
            if source:
                costs = store.parse(Path(source).read_bytes())
            else:
                # Only paid transitions have a price. The last row is the cap.
                rows = team_levels()
                check(isinstance(rows, dict) and len(rows) >= 2 and all(map(_positive, rows))
                      and max(rows) == len(rows) and all(isinstance(row, dict) for row in rows.values()),
                      "Invalid team level table")
                costs = [rows[i].get("exp") for i in range(1, len(rows))]
            _check_costs(costs, level)
            team["xp_costs"] = costs
    starting = team.get("xp", 0)
    check(type(starting) is int and starting >= 0, "Invalid existing team XP")
    xp = starting + amount
    if "xp_costs" in team:
        costs = team["xp_costs"]
        check(level > len(costs) or starting < costs[level - 1], "Existing XP exceeds this level cost")
        while level <= len(costs) and xp >= costs[level - 1]:
            xp -= costs[level - 1]
            level += 1
        # A capped role keeps its surplus. Null is a saved state here, not
        # an instruction to switch back to the default rate.
        rate = costs[level - 1] if level <= len(costs) else None
    elif "xp_per_level" in team and team["xp_per_level"] is None:
        # The gate has no outgoing level cost. Carry surplus as it does.
        rate = None
    else:
        rate = team.get("xp_per_level")
        if rate is None:
            rate = int(os.environ.get("DRGATE_TEAM_XP_PER_LEVEL", "100"))
        check(_positive(rate), "Invalid team XP rate")
        check(starting < rate, "Existing XP exceeds this level cost")
        gained, xp = divmod(xp, rate)
        level += gained
    check(_positive(level), "Team level overflow")
    info["teamLevel"] = level
    team.update(xp=xp, xp_per_level=rate)
    receipts[event] = amount
    return True


class CharacterStore:
    """Legacy database access plus a Profile for new feature handlers."""

    def __init__(self, path, *, native_levels=None):
        self.profile = GameProfile(path, native_levels=native_levels)
        self.path = os.fspath(self.profile.path)

    @property
    def data(self):
        return self.profile._data["_game"]

    def avatars(self):
        return self.data["avatars"]

    def add_avatar(self, avatar):
        saved = copy.deepcopy(avatar)
        saved.setdefault("pub_info", {}).setdefault("teamLevel", 1)
        return self.profile.register(saved["roleid"], avatar=saved)

    def transact(self, change):
        """Legacy handlers receive a private copy in the original format."""
        return self.profile._write(lambda draft: change(draft["_game"]))

    def commit_equipment(self, path, snapshot, updated):
        """Route an older equipment producer's (path, snapshot, data) callback through this store.

        Prefer equip_primary and grant_and_equip_primary in new code. The
        producer uses the returned bytes as its next expected snapshot.
        """
        check(Path(path).resolve() == self.profile.path, "Unexpected equipment profile")
        check(type(snapshot) is bytes and type(updated) is dict
              and type(updated.get("equipment_v1")) is dict, "Expected an existing equipment profile")

        def edit(game):
            if self.profile._snapshot != snapshot:
                raise store.Conflict("Reload equipment before editing newer progress")
            owners = game.setdefault("equipment_v1", {})
            for role, proposed in updated["equipment_v1"].items():
                if owners.get(role) == proposed:
                    continue
                current = owners.setdefault(role, {})
                check(type(proposed) is dict and type(proposed.get("weapons")) is dict
                      and type(proposed.get("primary")) is dict, "Invalid equipment update")
                check(current.get("weapons", {}).items() <= proposed["weapons"].items()
                      and current.get("primary", {}).keys() <= proposed["primary"].keys(),
                      "Equipment update would drop owned items or slots")
                current.update(weapons=proposed["weapons"], primary=proposed["primary"])
            # bool and int compare equal in Python but differ on disk.
            check(store.same_json(game, updated),
                  "Equipment update changed unrelated progress")
            return True

        with self.profile._lock:
            self.transact(edit)
            # The older caller keeps updated as its in-memory document. Give
            # it the committed generation only after successful replacement.
            if METADATA in self.data:
                updated[METADATA] = copy.deepcopy(self.data[METADATA])
            return self.profile._snapshot

    def save(self):
        """Compatibility for older code that edits data and then calls save."""
        with self.profile._lock:
            try:
                try:
                    return self.profile._write(lambda data: _prepare_legacy(data["_game"]), pending_save=True)
                except store.StaleWrite:
                    return self.profile._retry_season()
            except BaseException:
                raw = self.profile._snapshot
                self.profile._publish(raw, self.profile._decode(raw))
                raise

    def award_team_xp(self, role, event, amount):
        return self.profile.transact(role, lambda draft: _credit(
            draft, event, amount, team_levels=self.profile._native_levels))

    def primary_weapon(self, role, character):
        equipment = self.data.get("equipment_v1", {}).get(_id(role), {})
        copy_id = equipment.get("primary", {}).get(_id(character))
        if copy_id is not None:
            return copy_id, equipment["weapons"][copy_id]

    def grant_and_equip_primary(self, role, character, copy_id, definition):
        """Persistence adapter for the fork's trusted equipment handler."""
        check(_positive(definition), "Invalid primary definition")
        return self._select_primary(role, character, copy_id, definition)

    def equip_primary(self, role, character, copy_id):
        return self._select_primary(role, character, copy_id, None)

    def _select_primary(self, role, character, copy_id, definition):
        check(_id(role) in self.data["avatars"] and _positive(character), "Unknown role or character")
        check(type(copy_id) is str and copy_id.strip(), "Invalid primary copy")

        def select(draft):
            state = draft.system("equipment")
            weapons = state.setdefault("weapons", {})
            if definition is None:
                check(copy_id in weapons, "Primary not owned by this role")
            elif copy_id in weapons:
                check(weapons[copy_id] == definition, "Conflicting primary receipt")
                return False  # Retrying a grant must not undo a later swap.
            else:
                weapons[copy_id] = definition
            state.setdefault("primary", {})[str(character)] = copy_id
            return True

        return self.profile.transact(role, select)

    def save_mission(self, role, definition, record, *, imported_claim=None):
        event = "mission:" + definition.key

        def credit(draft):
            # Historical builds could credit an unfinished objective. Once
            # the actual final marker validates, close the journal without a
            # second payout or a permanent failure on the existing receipt.
            if event in draft.system("team").get("receipts", {}):
                return True
            amount = int(os.environ.get("DRGATE_MISSION_XP", "100"))
            return _credit(draft, event, amount, first_completion=True,
                           team_levels=self.profile._native_levels)

        return save_checkpoint(self.profile, role, definition, record, credit,
                               imported_claim=imported_claim)

    def resume_mission(self, role, definition):
        """Reconcile an existing validated completion once, never on unrelated saves."""
        saved = self.profile.read(role)
        record = saved.system("missions").get(definition.key)
        if record is None:
            return {}
        paid = "mission:" + definition.key in saved.system("team").get("receipts", {})
        step = record.get("step")
        if (paid and type(step) is int and 0 < step < len(definition.steps)
                and not saved.claimed("missions", definition.key)
                and type(record.get("equipped")) is bool
                and type(record.get("target")) is int and record["target"] == definition.target
                and type(record.get("unlocked")) is int and record["unlocked"] == definition.reward):
            # Only the exact paid-early shape can be repaired. Keep the paid
            # receipt and the validated location, but withhold the unlock.
            partial = {k: v for k, v in record.items() if k not in ("target", "equipped", "unlocked")}
            validate_checkpoint(definition, partial)

            def repair(draft):
                records = draft.system("missions")
                check(records.get(definition.key) == record, "Checkpoint changed during repair")
                records[definition.key] = partial
                return True

            self.profile.transact(role, repair)
            return partial
        if record.get("step") == len(definition.steps) and not saved.claimed("missions", definition.key):
            self.save_mission(role, definition, record, imported_claim=paid)
            record = self.profile.read(role).system("missions")[definition.key]
        validate_checkpoint(definition, record)
        return record
