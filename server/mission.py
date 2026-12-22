"""Haven trial adapter from fixes/haven-dialogue, using the shared progress writer."""
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re

from progress.checkpoint import set_reward_equipped
from progress.world import read_position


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


def session_class(gate, mission):
    class MissionSession(gate.GateSession):
        """Use the real avatar DB and payload. Keep trial state outside the client roster."""
        role = None
        position = None

        def prepare_progress(self, role):
            super().prepare_progress(role)
            gate.DB.resume_mission(role, mission)

        def avatar_login(self, roleid):
            role = str(roleid)
            self.prepare_progress(role)
            self.role = role
            self.position = None
            super().avatar_login(roleid)

        def progress(self):
            if self.role is None:
                raise ValueError("No active trial character.")
            return gate.DB.profile.read(self.role).system("missions").get(mission.key, {})

        def entity_call(self, name, *args, eid=None):
            if (name == "OnTeleportIn" and len(args) >= 3 and args[0] == 100101
                    and self.role is not None and eid == getattr(self, "avatar_id", None)):
                checkpoint = self.progress().get("position")
                if checkpoint is not None:
                    args = (*args[:2], checkpoint, *args[3:])
            return super().entity_call(name, *args, eid=eid)

        def playable_character(self, saved):
            record = saved.system("missions").get(mission.key, {})
            if record.get("equipped") and record.get("unlocked") == mission.reward:
                return mission.reward
            return super().playable_character(saved)

        def on_game_update_pos_info(self, fields):
            # The objective marker owns trial resume. Never race it with the
            # free-roam autosave while walking between objectives.
            if self.role is not None and getattr(self, "avatar_id", None):
                self.position = read_position(gate.pb_parse, fields, self.avatar_id)

        on_update_pos_info = on_game_update_pos_info

        def _commit(self, record):
            return gate.DB.save_mission(self.role, mission, record)

        def accept(self):
            if self.role is None or self.progress():
                return False
            return self._commit({"step": 0})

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
                return self._commit(record)
            record.pop("line", None)
            record.update(step=step+1)
            if step+1 == len(mission.steps):
                record.update(unlocked=mission.reward, equipped=True, target=mission.target)
            return self._commit(record)

        def equip(self, enabled):
            record = self.progress()
            if record.get("unlocked") != mission.reward or type(enabled) is not bool:
                return False
            if enabled != record.get("equipped"):
                return set_reward_equipped(gate.DB.profile, self.role, mission, enabled)
            return True

    return MissionSession
