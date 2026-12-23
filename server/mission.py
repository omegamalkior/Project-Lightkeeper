"""Local, data-driven objective and reward adapter. No game assets are stored here. -AA"""
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import struct


def clean(text):
    text = re.sub(r"^ffdd44|#(?:c?[a-fA-F0-9]{6}|cend|E|bold|bend)", "", text)
    return " ".join(text.split())


@dataclass(frozen=True)
class Point:
    xyz: tuple
    radius: float
    name: str


@dataclass(frozen=True)
class Mission:
    key: str
    title: str
    steps: tuple
    summaries: tuple
    points: tuple
    reward: int
    name: str
    conversations: tuple
    target: int
    guide_lines: tuple = ()

    @property
    def lines(self):
        return sum(map(len, self.conversations))


def load_archive(root):
    """Resolve the local text and layout at runtime. Fail closed if they don't match."""
    root = Path(root)
    if (root / "decoded-configs").is_dir():
        configs, layouts = root / "decoded-configs", root / "decoded-prefabs"
    else:
        configs, layouts = root / "configs", root / "prefabs-json"
    text = json.loads((configs / "GameConfig/LangExData/en/en.json").read_bytes())
    entities = json.loads((layouts / "Client/Ets_bin/NPQ-D1-07.json").read_bytes())["Entities"]
    title_key = "BUAdGxFDbsoM57NfsTs4Ga"
    prefix = "TID_TSK_NOD."
    title = text[prefix + title_key + ".Data.taskTitle"]
    nodes = {k.split(".")[1]: clean(text[k[:-9]+"nodeDesc"])
             for k, v in text.items() if k.startswith(prefix) and k.endswith(".nodeTitle") and v == title}
    order = ("PnMNYdxFfMKp4z4uNzMWJM", "kvcuxJcabEtpzFoBABSvBb", "PTXDRAtSMZ5gnGDqjUKx6Z",
             "Pf9H7AF6xPHr32iZxCRAvV", "2xjYtMyk77F4uqP63UrXWa")
    if set(nodes) != set(order):
        raise ValueError("The archived objectives do not match this quest revision.")
    steps = tuple(nodes[n] for n in order)
    groups = ("00_Pop_Ikora", "01_Int_Radegast", "02_Int_Ikora", "03_Int_Ikora")
    base = "PrimaryQuest_Chapter01_PQ07_"
    target, = [int(key.split(".")[2]) for key, value in text.items()
               if key.startswith("TID_CA.TargetListenData.") and key.endswith(".desc")
               and title in value and "Complete primary quest" in value]
    summaries = tuple(clean(text["TID_CA.MovieSummaryData."+base+g+".movieSummary"]) for g in groups[1:])
    npcs = []
    starts = []
    for ent in entities.values():
        if ent["Edit"].get("parent"):
            raise ValueError("Expected world-space coordinates.")
        xyz = tuple(ent["Property"]["position"])
        if len(xyz) != 3 or not all(math.isfinite(a) for a in xyz):
            raise ValueError("Invalid local marker.")
        if ent["Type"] == "BornPoint":
            starts.append(Point(xyz, 3.0, "Throne room"))
        elif ent["Type"] == "Npc":
            name = text["TID_CA.NpcPrefab."+ent["PrefabID"]+".Property.name"].title()
            npcs.append(Point(xyz, float(ent["Interact"]["radarRange"]), name))
    start, = starts
    speaker, = [p for p in npcs if p.name.casefold() in steps[2].casefold()]
    ally = sorted((p for p in npcs if p.name.casefold() in steps[3].casefold()),
                  key=lambda p: math.dist(p.xyz, speaker.xyz))
    near, far = ally
    if math.dist(near.xyz, speaker.xyz) >= math.dist(far.xyz, speaker.xyz) or near.name not in steps[4]:
        raise ValueError("Unexpected quest cast.")
    role, = [int(m[1]) for k in text if
             (m := re.fullmatch(r"TID_CA\.GMCommandData\.Role: "+re.escape(near.name)+r"-(\d+)\.cmdName", k))]
    if f"TID_CA.ReliquaryData.{role}.powerTeamDes" not in text:
        raise ValueError("No matching playable role found.")
    # The archive groups lines into scenes but sorts by opaque keys. These speaker
    # assignments and sequences are a reading of the dialogue, not a recovered script.
    readings = (
        ("I9Bt5y", "RSQ7ix", "I2aRHA"),
        ("RJKmX5", "IdaR8g", "RXrLrg", "Ii4fKu", "RKRGhH", "IUrZ3m", "RjMo9U",
         "RM75Ys", "RkVAQv", "IwJ46f", "WceiiL", "R5JbaU", "RxrEBZ"),
        ("IJwdHB", "W35guC", "INtjSQ", "Wh555T", "IYxuMG"),
        ("IkPuXa", "W2XyC9"),
    )
    actors = {"I": near.name, "R": speaker.name, "W": "Wolf"}
    conversations = [()]
    for group, reading in zip(groups, readings, strict=True):
        scene = [(k.split(".")[-2][:5], clean(v)) for k,v in text.items()
                 if k.startswith("TID_DIALOG."+base+group+".") and k.endswith(".content")]
        lines = dict(scene)
        if (len(scene) != len(lines) or set(lines) != {ref[1:] for ref in reading}
                or not all(lines.values())):
            raise ValueError("The archived dialogue does not match this quest revision.")
        conversations.append(tuple((actors[ref[0]], lines[ref[1:]]) for ref in reading))
    # Order is inferred from the numbered conversation groups. The original trigger
    # volumes are unknown. Use the markers' radar ranges for local interaction.
    # Contextual barks are local fallbacks, not recovered mission conditions.
    def bark(kind):
        key = "TID_DIALOG.System_NpcVO_RADEGAST_NpcInteract_" + kind + "."
        candidates = sorted(k for k in text if k.startswith(key) and k.endswith(".content"))
        return clean(text[candidates[0]]) if candidates else ""

    guide_lines = tuple(bark(kind) for kind in ("Idle", "Greeting", "Goodbye"))
    return Mission(title_key, title, steps, summaries, (start, near, speaker, far, far),
                   role, near.name, tuple(conversations), target, guide_lines)


def read_position(gate, fields, avatar):
    """Accept only complete absolute coordinates for the current avatar."""
    if fields.get(1) != [avatar] or 2 not in fields:
        return None
    try:
        info = gate.pb_parse(fields[2][0])
        if info.get(9, [avatar]) != [avatar] or 4 not in info:
            return None
        pos = gate.pb_parse(info[4][0])
        for code, keys in (("<d", (4, 5, 6)), ("<f", (1, 2, 3))):
            if all(i in pos for i in keys):
                xyz = tuple(struct.unpack(code, pos[i][0])[0] for i in keys)
                if all(math.isfinite(v) for v in xyz):
                    return xyz
    except (ValueError, TypeError, IndexError, struct.error):
        pass
    return None


def session_class(gate, mission):
    class RosterSession(gate.GateSession):
        """Resolve a validated mission choice before the native character builder."""
        _pending_choice = None

        def avatar_login(self, roleid):
            if not hasattr(self, "characters"):
                return super().avatar_login(roleid)
            try:
                avatar = gate.DB.avatars()[self.role]
                # Select before the synchronous builder makes the roster, equipment,
                # appearance, abilities and combat state. Preserve Characters.take's
                # original choice when the temporary override ends.
                choice = self._roster_choice(avatar)
                if choice is not None and choice != avatar.get("role"):
                    self._pending_choice = avatar, "role" in avatar, avatar.get("role")
                    avatar["role"] = choice
                return super().avatar_login(roleid)
            except Exception:
                # A partially built character may still belong to the previous role.
                self.role = None
                self._primary_weapon = None
                raise
            finally:
                self._restore_choice()

        def _restore_choice(self):
            if self._pending_choice is None:
                return
            avatar, had_role, previous = self._pending_choice
            self._pending_choice = None
            if had_role:
                avatar["role"] = previous
            else:
                avatar.pop("role", None)

        def _roster_choice(self, avatar):
            if avatar.get("login_step") == gate.LOGIN_STEP_M1 or os.environ.get("DRGATE_RELIQUARY"):
                return None
            record = self.progress()
            if record.get("equipped") and record.get("unlocked") == mission.reward:
                selected = mission.reward
            elif "role" not in avatar and hasattr(gate.DB, "profile"):
                selected = gate.DB.profile.read(self.role).system("play").get("character")
            else:
                return None
            if type(selected) is int and f"h{selected}" in gate.characters.everybody():
                return f"h{selected}"

        @property
        def primary_weapon(self):
            # Inventory's copy ID and definition are separate from the roster's
            # weapon records. Follow subsequent native character switches too.
            if not hasattr(self, "characters"):
                return self._primary_weapon
            if self.role is None or not hasattr(gate.DB, "primary_weapon"):
                return None
            if self.avatar.get("login_step") == gate.LOGIN_STEP_M1:
                return None
            return gate.DB.primary_weapon(self.role, int(self.characters.role[1:]))

        @primary_weapon.setter
        def primary_weapon(self, value):
            self._primary_weapon = value

    class MissionSession(RosterSession):
        """Use the real avatar DB and payload. Keep trial state outside the client roster."""
        role = None
        position = None

        def avatar_login(self, roleid):
            role = str(roleid)
            if role not in gate.DB.avatars():
                raise ValueError("Select an existing trial character.")
            self.role = role
            self.position = None
            super().avatar_login(roleid)

        def progress(self):
            if self.role is None:
                raise ValueError("No active trial character.")
            record = gate.DB.data.get("local_missions", {}).get(self.role, {}).get(mission.key, {})
            step = record.get("step", 0)
            if type(step) is not int or not 0 <= step <= len(mission.steps):
                raise ValueError("Unexpected mission checkpoint. The save was left alone.")
            done = step == len(mission.steps)
            line = record.get("line", 0)
            if type(line) is not int or not 0 <= line <= (0 if done else len(mission.conversations[step])):
                raise ValueError("Invalid conversation checkpoint. The save was left alone.")
            if done != (record.get("unlocked") == mission.reward) or (
                    done and (type(record.get("equipped")) is not bool or
                              record.get("target", mission.target) != mission.target)) or (
                    not done and any(k in record for k in ("unlocked", "equipped", "target"))):
                raise ValueError("Inconsistent reward record. The save was left alone.")
            if step or line:
                xyz = record.get("position")
                marker = mission.points[step if line else step-1]
                if (not isinstance(xyz, list) or len(xyz) != 3 or
                    not all(type(v) in (int,float) and math.isfinite(v) for v in xyz) or
                    math.dist(xyz, marker.xyz) > marker.radius):
                    raise ValueError("Invalid saved position. The save was left alone.")
            return record.copy()

        def entity_call(self, name, *args, eid=None):
            if (name == "OnTeleportIn" and len(args) >= 3 and args[0] == 100101
                    and self.role is not None and eid == getattr(self, "avatar_id", None)):
                checkpoint = self.progress().get("position")
                if checkpoint is not None:
                    args = (*args[:2], checkpoint, *args[3:])
            return super().entity_call(name, *args, eid=eid)

        def area_create(self, cls, props=None):
            # The builder has consumed the choice. Restore the saved selection
            # before delegating, including before any quest or world callbacks.
            self._restore_choice()
            if cls == "PlayerAvatar" and self.role is not None and props is not None:
                if "uid" in props and str(props["uid"]) != self.role:
                    raise ValueError("Avatar does not belong to the selected role.")
                # A full roster has already been assembled for the selected character.
                if hasattr(self, "characters"):
                    return super().area_create(cls, props)
                record = self.progress()
                if record.get("equipped") and record.get("unlocked") == mission.reward:
                    props = dict(props, Reliquary_nowReliquaryID=mission.reward)
                    # Equipment-enabled login already loaded the default character.
                    # Replace that selection even when the reward has an empty slot.
                    if hasattr(gate.DB, "primary_weapon"):
                        self.primary_weapon = gate.DB.primary_weapon(self.role, mission.reward)
            return super().area_create(cls, props)

        def on_game_update_pos_info(self, fields):
            if self.role is not None and getattr(self, "avatar_id", None):
                if fields.get(1) == [self.avatar_id]:
                    self.position = read_position(gate, fields, self.avatar_id)

        on_update_pos_info = on_game_update_pos_info

        def _commit(self, record):
            # One atomic GateDb.save for the checkpoint and award together.
            all_records = gate.DB.data.get("local_missions", {})
            records = dict(all_records.get(self.role, {}))
            records[mission.key] = record
            previous = gate.DB.data
            gate.DB.data = {**previous, "local_missions": {**all_records, self.role: records}}
            try:
                gate.DB.save()
            except Exception:
                gate.DB.data = previous
                raise

        def interact(self, step, *, read_line=False):
            record = self.progress()
            if type(step) is not int or not 0 <= step < len(mission.steps) or step != record.get("step", 0):
                return False
            target = mission.points[step]
            if self.position is None or math.dist(self.position, target.xyz) > target.radius:
                return False
            record.update(position=list(self.position))
            if read_line and record.get("line", 0) < len(mission.conversations[step]):
                record["line"] = record.get("line", 0)+1
                self._commit(record)
                return True
            record.pop("line", None)
            record.update(step=step+1)
            if step+1 == len(mission.steps):
                record.update(unlocked=mission.reward, equipped=True, target=mission.target)
            self._commit(record)
            return True

        def equip(self, enabled):
            record = self.progress()
            if record.get("unlocked") != mission.reward or type(enabled) is not bool:
                return False
            if enabled != record.get("equipped"):
                record["equipped"] = enabled
                self._commit(record)
            return True

    return MissionSession
