"""The enemies of a place (issues #42, #56): they stand at their places and patrol. When they see the player they turn to
him, shoot or strike (combat.py), look for a better place and come closer.

Their places are in the level scripts of the place (SpaceData, serverSpaceEvents), which tools/livetable.py
saves from the running game to runtime/levels. A single enemy (Monster) has its prefab there. A group
(BatchSpawn) only has a place: who belongs to it was known to the live server alone, so SOLDIERS is a guess.

The server decides what an enemy does and tells the client:
- it walks: State.HandleFromRPC(MOVE_NORMAL, the path), its position ten times a second, then IDLE. In a fight
  Behavior_posture says how: MoveF is a walk, in any direction and with the eyes on the player; RunF is a run;
- it looks at the player: the properties targetID and faceType. The upper body follows by itself, at most
  90 degrees; the legs follow yawAngle.
The client tells the server what an enemy can see (Perception.UpdateCandidateDataPacked)."""
import asyncio
import collections
import functools
import json
import math
import os
import random
import re
import struct
import time

import bulwark
import combat
import exploration
import gate
import ground
import haven
import legacy
import leviathan
import missions
import nine
import prey
import races
import training
import trove
import walker

LEVELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime", "levels")
IDLE, ALIVE, BORN_DONE, ENTER_SPACE, MOVE_NORMAL = 5, 49, 52, 146, 180  # StateCmdType
BORN_TYPE, BORN_TO, BORN_EDGE, BORN_FROM, BORN_END = 17, 18, 19, 20, 21  # UConst.BornInfo: how an enemy arrives
FACE_DIRECTION, FACE_ENTITY, FACE_WAY = 0, 1, 5  # UConst.FaceTypeEnum
WALK, RUN = "MoveF", "RunF"  # UConst.PostureType
IN_SIGHT, IN_FOCUS = 4, 2  # PackedCandidateData (1: the player is invisible)
CAMPS = {"Fallen": 3, "Cabal": 4, "Hive": 5, "Vex": 6}  # UConst.CampRelation (2: the player)

RACES = {1002: "Fallen", 1003: "Cabal"}  # the first four digits of a place: Jiangshi, the Red Sea
SOLDIERS = {"Fallen": ["Dreg_Pistol", "Dreg_Pistol", "Vandal_Rifle", "Wretch_Spear"],
            "Cabal": ["Legionary_SlugRifle", "Legionary_SlugRifle", "Phalanx_SlugRifle"]}
SNIPERS = {"Fallen": "Vandal_WireRifle", "Cabal": "Psion_SniperRifle"}
ARMED = [*{f"Common_{race}_{kind}_Normal" for race in SOLDIERS for kind in [*SOLDIERS[race], SNIPERS[race]]},
         "Destination_Cabal_Centurion_BFG_MiniBoss_RS", "Destination_JSC_Fallen_Captain_Rifle_Boss",
         "Common_Fallen_Shank_Pistol_Normal", "M1_Fallen_Walker_Multi_Parent_Base", "Common_NPC_Guerrilla_RedSea"]  # DRGATE_LEVELS: all that shoot or strike

NEAR, FAR = 100.0, 130.0  # metres from the player where a group appears and disappears
TURN = math.radians(20)  # the most that the legs turn in one step
STEP = 0.1  # seconds between two positions (UConst.NONPLAYER_SYN_INTERVAL)
LANDS = 0.5  # seconds before an enemy has arrived from which on we say that it is there
FORGET = 6.0  # seconds without seeing the player until a group goes on
RETURN, UNSEEN = 180.0, 60.0  # seconds until a group that was killed is back, and how far away the player must be; ours
_VEC3 = struct.Struct("<BfBfBf")
_TAG_FLOAT = struct.Struct("<Bf")

# What an enemy does in a fight was known to the live server alone ("AI" in MonsterPrefab only has a name for it). So this
# is ours, after a recording of a strike: a soldier walks two to six metres, now and then, and comes closer until he is
# 10 to 25 metres away, a sniper only steps aside, and who fights with a blade runs to the player.
STEPS, REST, HASTE = (2.0, 6.0), (1.5, 5.0), (0.3, 1.0)  # metres, and seconds until the next ones, of a soldier and of a blade
SOLDIER, SNIPER = (10.0, 25.0), (15.0, 60.0)  # metres from the player, at least and at most
CLOSE = 2.0  # metres: nobody walks closer to the player
LEASH = 40.0  # metres: so far an enemy goes from its post
LOST = 1.5  # seconds without seeing the player until it goes to where he was
LAG = 0.5  # seconds: so old can be what the client says about what an enemy sees
SHIP = 13.0  # metres a second: a Tomb Ship (BaseModel)
CROWD = 6  # DRGATE_LEVELS: so many show their blows at the same time
CONVERSATIONS = "DialogData"  # and this is not a level script


@functools.lru_cache(maxsize=None)
def speeds(prefab_id):
    """Metres a second at which an enemy walks and runs, as fast as its legs move (BaseModel). The live server did the same."""
    look = combat.table("BasePrefab/MonsterPrefab").get(prefab_id, {}).get("Property", {})
    model = combat.table("BaseModel").get(str(look.get("charid")), {}).get("TempProperty", {})
    return {posture: model.get(name, usual) * look.get("scale", 1.0)
            for posture, name, usual in ((WALK, "walkspeed", 1.5), (RUN, "runspeed", 6.5))}


def direction(a, b):
    return math.atan2(b[0] - a[0], b[2] - a[2])


class Enemy:
    def __init__(self, eid, prefab_id, pos, yaw, fight):
        self.eid, self.prefab_id, self.pos, self.yaw = eid, prefab_id, pos, yaw
        prefab = combat.table("BasePrefab/MonsterPrefab").get(prefab_id) or {}
        self.perception = prefab.get("Perception") or {}
        self.sight = self.perception.get("visualAreaRadius", 30.0)  # metres: it does not see any farther
        self.flies = any(kind in prefab_id for kind in combat.FLYERS)
        self.stands = bool(combat.STAND.search(prefab_id))
        self.gun = combat.gun(prefab_id, fight.scene, fight.level)
        self.blows = combat.blows(prefab_id, fight.scene, fight.level)
        self.shot = self.shots = 0  # of a burst
        self.warns, self.warnings = False, 0  # it misses on purpose, and how often it will
        self.shoots = 0.0  # when it shoots or strikes again
        self.again, self.rests = {}, 0.0  # the skills of combat.SECRET come later than that: when each of them, and when the next one
        self.strike = []  # what is still to come of a blow: when, and the call
        self.blade = any(blow.reach <= combat.LEAP for blow in self.blows.values()) or (
            self.gun is None and any(self.blows[name].known for name in combat.secret(prefab_id)[1]))
        passive = (prefab.get("Skill") or {}).get("passiveSkills") or []
        self.bursts = next((name for name in passive if name in combat.BURSTS), None)  # the skill with which it blows itself up
        self.walker = None  # the legs and the core of the one that has them (walker.py)
        self.dazed = 0.0  # until then it does nothing (shields.py)
        self.immune, self.led = False, False  # nothing hurts it; it only does what the boss's part says (strikes.py)
        self.hosted = False  # the player's client moves it (chase.py)
        self.home, self.away = list(pos), False  # its post, and whether a fight has led it away from there
        self.way, self.speed = [], 0.0  # the points that it is still walking to
        self.walk_started = 0.0  # when it set off on this way: it has not walked before that
        self.seeks = False  # it goes to where the player was
        self.post = None  # where it is walking to from a door
        self.waits, self.asked = False, math.inf  # hidden until its time comes, and when the client asked for its states
        self.arrival, self.arrives = None, math.inf  # how it comes (BornInfo) and how many seconds that takes; when it is there
        self.wait = math.inf  # when it goes on; it cannot walk before the client has asked for its states
        self.sees, self.turning = 0, False  # sees: what the client has said (PackedCandidateData)
        self.seen = self.lost = 0.0  # since when it sees the player, or does not see him any more
        self.sure = 0.0  # from when on that is right again, after the player was somewhere else at once
        self.parts = []  # its turrets: they stand where it stands, and shoot by themselves

    @property
    def in_sight(self):
        """Whether it sees the player."""
        return bool(self.sees & IN_SIGHT) and time.monotonic() > self.sure

    def notices(self, player):
        """Seconds until it is sure to have seen the player, as in NonPlayerPerceptionComponent.UpdateCandidateData."""
        kind, area = ("Sensitive", "visualSensitiveAreaRadius") if self.sees & IN_FOCUS else ("", "visualAreaRadius")
        far = min(math.dist(self.pos, player) / self.perception.get(area, 30.0), 1.0)
        times = [self.perception.get(name + kind, [0.5, 1.0]) for name in ("noticeTime", "recognitionTime")]
        return sum((b - a + 1) ** far - 1 + a for a, b in times)


class Group:
    """Enemies that belong together: their prefabs, the points where they stand, and between which they patrol."""
    def __init__(self, prefabs, point, yaw):
        self.prefabs, self.points, self.yaw, self.patrol = prefabs, [point], yaw, False
        self.members, self.alert, self.changed = [], False, 0.0  # changed: when it last saw what alert says
        self.once = False  # it does not come back (the enemies of a mission)
        self.name, self.props = None, {}  # in the level script of a strike; more properties of its enemies
        self.spot = None  # where the player was when one of them saw him last
        self.back, self.rest = 0.0, RETURN  # when it can come back after the player has killed it, and so many seconds later


def level_groups(spaceno):
    """The groups of a place, from its level scripts."""
    race, groups = RACES.get(spaceno // 100), []
    for script in combat.table("SpaceData").get(str(spaceno), {}).get("serverSpaceEvents", []) if race else []:
        path = os.path.join(LEVELS, script + ".json")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            entities = json.load(f)["Entities"]

        def yaw(entity):  # directions are relative to the parent
            turn = 0.0
            while entity:
                turn, entity = turn + entity["Edit"]["localDirection"][1], entities.get(entity["Edit"].get("parent"))
            return math.radians(turn)

        bosses, patrols, others, first = [], [], [], {}
        for e in entities.values():
            name, pos = e["Edit"].get("editName", ""), e.get("Property", {}).get("position")
            if e["Type"] == "Monster":
                bosses.append(Group([e.get("PrefabID")], pos, yaw(e)))
            elif e["Type"] == "BatchSpawn":
                kinds = [SNIPERS[race]] if "狙击" in name else random.Random(name).choices(SOLDIERS[race], k=3)
                group = Group([f"Common_{race}_{kind}_Normal" for kind in kinds], pos, yaw(e))
                if "巡逻" in name:  # patrol
                    patrols.append(group)
                    continue
                # a fight can have several waves (their names end with wave-number); here only the first one
                wave = re.search(r"(\d+)-\d", name)
                area, wave = (name[:wave.start()], int(wave[1])) if wave else (name, 0)
                first[area] = min(wave, first.get(area, wave))
                others.append((area, wave, group))
        for group in bosses + patrols:  # a patrol walks between the points of its boss and soldiers
            group.patrol = True
            group.points += [g.points[0] for g in bosses + patrols if 0 < math.dist(g.points[0], group.points[0]) < 50]
        groups += bosses + patrols + [group for area, wave, group in others if wave == first[area]]
    return groups


class Enemies:
    """The enemies that a session's player can meet."""
    def __init__(self, session):
        self.session, self.groups = session, []
        self.flights = {}  # ships that only fly by: entity id -> (from where, to where, since when)
        self.ground, self.trail = ground.Ground(), collections.deque(maxlen=int(LAG / STEP))  # where the player was a moment ago
        self.safe = None  # where no enemy saw the player the last time
        self.since, self.scripts, self.shown = 0.0, [], {}  # DRGATE_LEVELS: what is still to load; who shows his blows, until when
        self.last_tick = time.monotonic()  # they walk as far as the time since then allows, not a fixed step

    def leave(self):
        """The player travels. The client drops the enemies by itself."""
        # A hit may arrive before the next map's arrival callback: nothing of the old place is left that it could find.
        session = self.session
        session.combat.bullets.clear()
        session.combat.enemies.clear()
        departed = set(session.monsters)
        for group in self.groups:
            for enemy in group.members:
                departed.add(enemy.eid)
        departed.update(enemy.eid for enemy in self.shown)
        full, in_space, parts = getattr(session, "full", None), getattr(session, "in_space", None), getattr(session, "parts", None)
        if parts is not None:  # the turrets go with their tank
            for part in [part for part, (whole, _) in parts.items() if whole in departed]:
                del parts[part]
                departed.add(part)
        for eid in departed:
            session.monsters.pop(eid, None)
            if full is not None:
                full.pop(eid, None)
            session.places.pop(eid, None)
            session.guids.pop(eid, None)
            if in_space is not None:
                in_space.pop(eid, None)
        self.groups, self.shown, self.ground, self.flights = [], {}, ground.Ground(), {}
        self.trail.clear()

    def arrive(self):
        self.since, self.safe = time.monotonic(), self.session.position
        self.groups += level_groups(self.session.spaceno) if combat.table("BasePrefab/MonsterPrefab") else []
        if os.environ.get("DRGATE_LEVELS") == "1":
            armed, scripts = self.session.strikes.needs()
            quests = [*map(int, combat.table("TaskData"))]
            self.scripts = [*dict.fromkeys([*ARMED, *armed, *combat.secrets(), *missions.kinds()]), *dict.fromkeys([
                *scripts, *haven.THINGS, "Haven_Fishing", *races.scripts(), *sorted(
                {script for spaceno, place in combat.table("SpaceData").items()
                 if int(spaceno) // 100 in RACES for script in place.get("serverSpaceEvents", [])}),
                # those of the quests that say which enemy stands at a certain spot
                *(script for script, things in combat.table("Ets2Data/PyNeedEtsData").items()
                  if any(thing["entityType"] == "Monster" for thing in things.values())), *missions.scripts(), *nine.scripts(), *prey.scripts(),
                *legacy.scripts(), *bulwark.scripts(), *leviathan.scripts(), *trove.scripts(), *exploration.scripts(),
                *training.scripts()]),
                *(quests[at:at + 10] for at in range(0, len(quests), 10)), CONVERSATIONS]

    def load_level(self, now):
        """DRGATE_LEVELS=1: the client loads the names of the conversations, the scripts of all quests, the level scripts and the skills
        of the enemies one after the other, so that tools/gamedata.py can save them. It looks up the conversations when it hears what one
        can do with a character, and loads a level script for an entity that names it, and a skill for an enemy that uses it: here far
        below the player, and only a few at a time. When there are many, the client leaves some out."""
        for enemy in [enemy for enemy, until in self.shown.items() if now > until]:
            self.session.remove_entity(enemy.eid)
            del self.shown[enemy]
        if not self.scripts and not self.shown:
            self.session.log("DRGATE_LEVELS: the client has loaded everything. Now run tools/gamedata.py")
        if not self.scripts or len(self.shown) >= CROWD:
            return
        name, (x, y, z) = self.scripts.pop(), self.session.position
        if name == CONVERSATIONS:
            for eid in [*self.session.quests.standing][:1]:
                self.session.entity_call("InteractAvatar.OnReciveInteractChoiceList", eid.decode(), [], 0, eid=self.session.avatar_id)
        elif isinstance(name, list):
            for quest in name:
                self.session.quests.load(quest)
        elif name in combat.table("BasePrefab/MonsterPrefab"):
            enemy, fight = self.enemy(name, (x, y - 60, z), 0.0), self.session.combat
            enemy.blows.update(combat.skills(name, fight.scene, fight.level, combat.named(name)[1]))
            self.shown[enemy] = now + 20
        else:
            looks = next(iter(combat.table("BasePrefab/NpcPrefab").values()), {}).get("Property", {})
            self.session.create_in_space("Npc", dict(looks, belongEtsName=name, entityKey="none"), (x, y - 60, z))

    def find(self, eid):
        """The enemy with this entity id, or None. The turrets of a tank are here, too."""
        return next((e for group in self.groups for one in group.members for e in (one, *one.parts) if e.eid == eid), None)

    def add(self, prefab_id, position, yaw=0.0, *hp, door=None, arrival=None, **props):
        """An enemy of a mission. It comes only once, and from its door if it has one, or as `arrival` says (BornInfo, seconds). The client
        lets it walk and jump from where it is created, not from BORN_FROM. props: more of its properties."""
        group = Group([prefab_id], position, math.radians(yaw))
        group.once = True
        group.members.append(self.enemy(prefab_id, arrival[0][BORN_FROM] if arrival else door or position, group.yaw, *hp, **props))
        group.members[0].post = list(position) if door and not arrival else None
        group.members[0].arrival = arrival
        self.groups.append(group)
        return group.members[0].eid

    def come(self, name, prefabs, point, yaw, arrival, props):
        """A group of a strike. It comes only once. arrival: how it gets to its point (BornInfo), and in how many seconds."""
        group = Group(prefabs, list(point), yaw)
        group.name, group.once, group.props = name, True, props
        self.groups.append(group)
        self.create(group, arrival)
        return group

    def alive(self, names=None):
        """The enemies that are not dead, without the boss, or those that are in these groups of a strike."""
        return [e for group in self.groups for e in group.members
                if (not e.led if names is None else group.name in names) and self.session.monsters.get(e.eid, 0) > 0]

    def enemy(self, prefab_id, position, yaw, *hp, **props):
        # Its gun and blows are looked up before the client hears of it (combat caches them): a table that is broken leaves nothing
        # behind that nobody knows.
        fight = self.session.combat
        combat.gun(prefab_id, fight.scene, fight.level)
        combat.blows(prefab_id, fight.scene, fight.level)
        eid = self.session.create_monster(prefab_id, position, math.degrees(yaw), *hp, **props)
        whole = Enemy(eid, prefab_id, list(position), yaw, fight)
        whole.parts = [Enemy(part, name, whole.pos, yaw, fight) for part, name in self.session.parts_of(eid).items()]
        if walker.built_like(prefab_id):
            whole.walker = walker.Walker(self.session, whole)
        return whole

    def create(self, group, arrival=None):
        n = len(group.prefabs)
        scene, level = self.session.combat.scene, self.session.combat.level
        staged = []  # all that the tables must give is looked up before the first one is created: a group is whole, or not there
        for i, prefab_id in enumerate(group.prefabs):
            prefab = combat.table("BasePrefab/MonsterPrefab").get(prefab_id)
            if prefab is None:
                continue
            x, y, z = group.points[0]
            if n > 1:  # around the point
                x, z = x + 2 * math.sin(math.tau * i / n), z + 2 * math.cos(math.tau * i / n)
            hp = combat.health(prefab_id, scene, level)
            combat.gun(prefab_id, scene, level)
            combat.blows(prefab_id, scene, level)
            staged.append((prefab_id, x, y, z, hp, CAMPS.get((prefab.get("Property") or {}).get("race"), 3)))
        for prefab_id, x, y, z, hp, camp in staged:
            for turn in range(0, 360, 45):  # there is room around it
                self.ground.learn([x, y, z], [x + 3 * math.sin(math.radians(turn)), y, z + 3 * math.cos(math.radians(turn))], 1)
            enemy = self.enemy(prefab_id, arrival[0][BORN_FROM] if arrival else [x, y, z], group.yaw, hp, camp, **group.props)
            enemy.arrival = arrival and ({**arrival[0], BORN_TO: [x, y, z]}, arrival[1])
            group.members.append(enemy)

    def remove(self, group):
        for e in group.members:
            self.session.remove_entity(e.eid)
        group.members, group.alert = [], False

    def states(self, eid):
        """What an enemy is doing when the client starts to show it: the active states, their data, and those that wait."""
        enemy = self.find(eid)
        if enemy is None or enemy.arrival is None:
            return ["LowerIdle", "Alive"], {}, []
        how, seconds = enemy.arrival
        starts = time.time() + self.loads(enemy)
        return ["Born"], {"Born": {**how, BORN_END: starts + seconds, "enterTimeStamp": starts}}, ["LowerIdle"]

    def loads(self, enemy):
        """How much later than now it may begin to arrive."""
        return walker.LOADS if enemy.arrival[0][BORN_TYPE] == walker.BY_SHIP else 0.0

    def waits(self, eid):
        """The client asks for the states of an enemy. Without an answer it stays hidden, with its models loaded."""
        enemy = self.find(eid)
        if enemy and enemy.waits:
            enemy.asked = min(enemy.asked, time.monotonic())
        return bool(enemy and enemy.waits)

    def heads(self, eid, nudge=0.0):
        """The skiff flies where the enemy that it brings looks at that moment. The client has to be told, and passes over a value that it has."""
        enemy = self.find(eid)
        if enemy and enemy.arrival and self.loads(enemy):
            self.session.entity_call("ServerDirctionModify", enemy.yaw + nudge, eid=eid)

    def ship_comes(self):
        """The client has created a thing of its own: the skiff that brings an enemy, if one waits for it."""
        for group in self.groups:
            for enemy in group.members:
                if enemy.arrival and self.loads(enemy) and enemy.arrives < math.inf:
                    enemy.arrives = min(enemy.arrives, time.monotonic() + enemy.arrival[1])

    def arrived(self, enemy):
        """An enemy stands where it was going to."""
        enemy.home = enemy.pos = self.session.places[enemy.eid] = list(enemy.arrival[0][BORN_TO])
        enemy.arrival = None
        for state in (BORN_DONE, ALIVE):
            self.session.entity_call("State.HandleFromRPC", state, {}, eid=enemy.eid)
        if enemy.walker:  # it has come for the player, and does not have to look for him first
            enemy.walker.show_bar(walker.BAR)
            self.look(enemy, enemy.sees | IN_SIGHT)
            for group in (g for g in self.groups if enemy in g.members and not g.alert):
                group.changed = time.monotonic()
                self.notice(group, True)
            enemy.shoots = time.monotonic() + walker.SETTLES

    def ready(self, eid):
        """The client has the states of an enemy: from now on it can walk."""
        enemy = self.find(eid)
        # The first request for its states can come after it has died: a dead one does not set off. (A turret has no hp of its own.)
        if enemy and self.session.monsters.get(eid, 1) > 0:
            enemy.wait = time.monotonic() + random.uniform(2, 8)
            if enemy.arrival:
                enemy.arrives = time.monotonic() + self.loads(enemy) + enemy.arrival[1]
                if enemy.walker:
                    enemy.walker.show_bar(walker.NO_BAR)
            if enemy.post:
                self.walk(enemy, [enemy.post], RUN)
        for enemy in self.shown:
            if enemy.eid == eid:
                start = time.monotonic() + 2  # its model comes a little later
                self.shown[enemy] = start + 3 * len(enemy.blows)
                for i, skill in enumerate(enemy.blows):
                    self.session.combat.strike(enemy, skill, start + 3 * i)

    def look(self, enemy, flags):
        """The client says what an enemy sees."""
        if enemy.waits:
            return
        if (enemy.sees ^ flags) & IN_SIGHT:
            enemy.seen = enemy.lost = time.monotonic()
        enemy.sees = flags

    def fly(self, ship, start, end):
        """A ship sets off."""
        self.flights[ship] = start, end, time.monotonic()

    def flown(self, now):
        """Where the ships are (PositionInfo). At the end of its way each one leaves."""
        for ship, (start, end, since) in list(self.flights.items()):
            share = SHIP * (now - since) / math.dist(start, end)
            if share >= 1 or ship not in self.session.guids:
                del self.flights[ship]
                self.session.remove_entity(ship)
            else:
                yield position_info(self.session.guids[ship], [a + (b - a) * share for a, b in zip(start, end)], direction(start, end), SHIP)

    def walk(self, enemy, way, posture=None):
        """An enemy sets off along these points. posture: of a fight."""
        if enemy.hosted:
            return
        runs, speed = posture == RUN and enemy.way and enemy.speed, speeds(enemy.prefab_id)[posture or WALK]
        if enemy.way != list(way):  # a second call for the same way (the client asks for its states again) is still one walk
            enemy.walk_started = time.monotonic()
        enemy.way, enemy.speed = list(way), speed
        enemy.yaw = direction(enemy.pos, way[0])
        if runs == speed:  # it already runs, only to another place
            self.session.entity_call("SetMoveNavPath", [enemy.pos, *way], eid=enemy.eid)
            return
        # the upper body looks ahead, or in a fight at the player, unless the enemy runs
        self.session.set_props(enemy.eid, {"focusDir": enemy.yaw} if posture is None else
                               {"Behavior_posture": posture, "faceType": FACE_WAY if posture == RUN else FACE_ENTITY})
        self.session.entity_call("State.HandleFromRPC", MOVE_NORMAL, {
            "exArgs": {"path": enemy.way}, "moveMode": "Chase" if posture else "Patrol"}, eid=enemy.eid)

    def stop(self, enemy, alert=False):
        if enemy.post:
            enemy.home = list(enemy.pos)
        rest = (4, 12) if not alert else REST if enemy.gun else HASTE
        enemy.way, enemy.post, enemy.seeks, enemy.wait = [], None, False, time.monotonic() + random.uniform(*rest)
        self.session.entity_call("State.HandleFromRPC", IDLE, {}, eid=enemy.eid)
        if alert:
            self.session.set_props(enemy.eid, {"faceType": FACE_ENTITY})

    def notice(self, group, alert):
        """The group sees the player, or has lost sight of the player."""
        group.alert = alert
        monsters = getattr(self.session, "monsters", None)
        for e in group.members:
            if monsters is not None and monsters.get(e.eid, 0) <= 0:  # dead: it does not stand up or turn to him
                continue
            if e.way and not e.post:
                self.stop(e)
            if alert and e.gun:
                e.warnings = random.randint(*e.gun.warnings)
            if alert and not e.away:
                e.home = e.pos
            for one in (e, *e.parts):
                self.session.set_props(one.eid, {"targetID": self.session.avatar_id.decode(), "faceType": FACE_ENTITY} if alert else
                                       {"targetID": "", "faceType": FACE_DIRECTION, "focusDir": e.yaw})
            if e.wait < math.inf:
                e.wait = time.monotonic() + random.uniform(*(HASTE if e.blade and not e.gun else REST))

    def tick(self):
        """Ten times a second."""
        player, now, moved = self.session.position, time.monotonic(), []
        if player is None:
            self.last_tick = None
            return
        previous = self.last_tick  # None: he was nowhere, and that time does not count
        if previous is None or now > previous:
            self.last_tick = now
        if not self.session.arrived:
            self.lose(now)
        if (self.scripts or self.shown) and now - self.since > 10:  # before, a change of joinEtsData throws them out again
            self.load_level(now)
        for e in self.shown:
            self.session.combat.go_on(e, now)
        self.learn(player, now)
        moved += self.flown(now)
        moved += self.session.zev.tick(player, STEP)
        moved += self.session.militia.tick(now)
        hidden, changed = True, False
        for group in self.groups[:]:
            away = math.dist(player, group.points[0])
            here = [e for e in group.members if e.eid in self.session.monsters]
            if group.members and not here:  # the player has killed them all
                group.back = now + group.rest
                if group.once:
                    self.groups.remove(group)
            group.members = here
            if group.once:
                pass
            elif here and away > FAR:
                changed = changed or group.alert  # those who watched him are gone
                self.remove(group)
            elif not here and away < NEAR and now > group.back and (away > UNSEEN or not group.back):
                self.create(group)
            alive = [e for e in group.members if self.session.monsters[e.eid] > 0]
            for e in alive:
                # The client forgets a player who is farther away than an enemy sees, and does not say so. The 10 metres are
                # for a player who comes: he must not be there for the client already, and not yet for us
                if e.sees and math.dist(e.pos, player) > e.sight + 10:
                    self.look(e, 0)
            seen = [e.notices(player) for e in alive if e.in_sight and not self.session.combat.dead]
            hidden = hidden and not seen and away > UNSEEN / 2
            if seen:
                group.spot = player
            if bool(seen) == group.alert:
                group.changed = now
            elif now - group.changed > min(seen, default=FORGET):
                self.notice(group, bool(seen))
                changed = True
            for e in alive:
                if e.arrival and now > e.arrives - LANDS:  # the client takes this place as soon as it has arrived
                    moved.append(position_info(self.session.guids[e.eid], e.arrival[0][BORN_TO], e.yaw, 0.0))
                if e.arrival and now > e.arrives:
                    self.arrived(e)
                self.session.combat.go_on(e, now)
                for part in e.parts:
                    self.turret(part, e, group.alert and player, now)
                if e.way and previous is not None:
                    # Only the time in which it has walked: since the last tick, and not before it set off (a door can open in between)
                    elapsed = now - max(previous, e.walk_started)
                    if elapsed > 0:
                        moved.append(self.advance(e, group.alert, elapsed))
                if group.alert:
                    self.fight(e, group, player, now)
                elif e.way or now < e.wait:
                    pass
                elif e.away and math.dist(e.pos, e.home) < CLOSE:
                    e.away = False
                elif e.away:  # until it is there: else its post would be where it sees the player again on the way
                    self.walk(e, self.ground.way(e.pos, e.home) or [e.home])
                elif group.patrol:
                    x, y, z = random.choice(group.points)
                    self.walk(e, [[x + random.uniform(-2, 2), y, z + random.uniform(-2, 2)]])
        if hidden and not self.session.combat.dead:
            self.safe = player
        fight = self.session.combat
        watched = [e for group in self.groups if group.alert for one in group.members for e in (one, *one.parts)]
        if not changed and watched != fight.enemies:
            # One that the client reports for is no longer there (its group was killed, or has left): the list is told again. A
            # turret goes with its tank. Not after combat.arrive() or a death, which have emptied the list on purpose
            monsters, parts = self.session.monsters, getattr(self.session, "parts", {})
            changed = any(parts.get(e.eid, (e.eid,))[0] not in monsters for e in fight.enemies)
        if changed:
            fight.watch(watched)
        if moved:
            self.session.call("update_aoi_info", b"".join(gate.pb_field(1, info) for info in moved), quiet=True)

    def lose(self, now):
        """The player is on his way to another spot, or back from the dead: nobody follows him there. What the client has said
        about who sees him is old for a moment."""
        self.trail.clear()
        for group in self.groups:
            for e in group.members:
                e.sure = now + 2 * LAG
                if group.alert and e.way and not e.post:
                    self.stop(e, True)

    def learn(self, player, now):
        """Where one can walk (ground.py)."""
        if self.trail and self.session.landed and math.dist(self.trail[-1], player) < 3:  # more is a teleport
            self.ground.learn(self.trail[-1], player)
        self.trail.append(player)
        then = self.trail[0]
        for e in (e for group in self.groups if group.alert for e in group.members):
            if e.in_sight and now - e.seen > 2 * LAG and random.random() < STEP / LAG and ground.level(e.pos, then):
                self.ground.learn(e.pos, then, 1)

    def fight(self, enemy, group, player, now):
        """What an enemy does when its group has seen the player."""
        sees, away = enemy.in_sight, math.dist(enemy.pos, player)
        if (enemy.strike or enemy.post or enemy.arrival or enemy.led or enemy.dazed or self.session.combat.dead or
                enemy.walker and enemy.walker.busy(now)):
            return
        skill = sees and self.session.combat.blow(enemy, away, now)
        if enemy.way and sees and (skill or away < CLOSE or enemy.seeks and enemy.gun):
            self.stop(enemy, True)
        if skill:
            enemy.yaw = direction(enemy.pos, player)
            self.session.combat.strike(enemy, skill, now)
            return
        if not enemy.way and not enemy.hosted:
            self.turn(enemy, player)
        if enemy.gun and sees and (not enemy.way or enemy.speed == speeds(enemy.prefab_id)[WALK]):
            self.session.combat.shoot(enemy, away, now)
        if now > enemy.wait and not enemy.stands and not enemy.hosted and (enemy.gun and not enemy.way or enemy.blade and not enemy.gun):
            enemy.wait = now + 0.7
            if way := self.charge(enemy, group, player, sees) if enemy.gun is None else self.better(enemy, group, player, sees, now):
                enemy.away, enemy.seeks = True, not sees
                self.walk(enemy, *way)

    def turret(self, part, whole, player, now):
        """The turret of a tank. The client says for each by itself whether it sees him. player: where he is, if they fight."""
        part.pos, away = whole.pos, player and math.dist(whole.pos, player)
        self.session.combat.go_on(part, now)
        if whole.walker and whole.walker.busy(now):
            return
        if not player or part.strike or whole.led or whole.immune or not part.in_sight or self.session.combat.dead:
            return
        if skill := self.session.combat.blow(part, away, now):
            self.session.combat.strike(part, skill, now)
        elif part.gun:
            self.session.combat.shoot(part, away, now)

    def towards(self, enemy, player):
        """The way to a player that an enemy sees: straight ahead. Down from a balcony, or up there, only one that we know."""
        return [player] if enemy.flies or ground.level(enemy.pos, player) else self.ground.way(enemy.pos, player)

    def charge(self, enemy, group, player, sees):
        """The way of an enemy that only strikes: to the player."""
        way = self.towards(enemy, player) if sees else self.ground.way(enemy.pos, group.spot)
        if way and math.dist(enemy.pos, way[-1]) > combat.REACH and (enemy.bursts or self.allowed(enemy, way[-1])):
            return shorter([enemy.pos, *way], -CLOSE), RUN

    def better(self, enemy, group, player, sees, now):
        """The way to a better place for an enemy with a gun, and whether it runs there."""
        away, (least, most) = math.dist(enemy.pos, player), SNIPER if enemy.gun.snipes else SOLDIER
        if not sees or away > most + STEPS[1]:
            way = self.towards(enemy, player) if sees else self.ground.way(enemy.pos, group.spot) if now - enemy.lost > LOST else None
            way = way and shorter([enemy.pos, *way], 2 * STEPS[1])
            while way and self.crowded(enemy, group, way[-1]):  # not all to the same place
                way = shorter([enemy.pos, *way], -2.5) if math.dist(enemy.pos, way[-1]) > 4 else None
            return (way, RUN) if way and self.allowed(enemy, way[-1]) else None
        places = []
        for _ in range(12):
            turn, length = random.uniform(-math.pi, math.pi), random.uniform(STEPS[0], STEPS[1] / 2 if enemy.gun.snipes else STEPS[1])
            x, z = enemy.pos[0] + length * math.sin(turn), enemy.pos[2] + length * math.cos(turn)
            to = [x, self.ground.heights.get((round(x), round(z)), enemy.pos[1]), z]
            if self.ground.knows(enemy.pos, to) and self.allowed(enemy, to) and not self.crowded(enemy, group, to):
                then = math.dist(to, player)
                places.append((max(least - then, then - most, 0.0) + random.random(), to))
        return ([min(places)[1]], WALK) if places else None

    def vanish(self, enemy):
        """An enemy dies because something is over. That is nobody's kill."""
        session = self.session
        session.monsters[enemy.eid] = 0.0
        session.set_props(enemy.eid, {"hp": 0.0})
        session.entity_call("State.Handle", combat.STATE_DIE, {"type": 0, "dir": 0, "zone": "", "elementType": 0}, eid=enemy.eid)
        asyncio.get_running_loop().call_later(6, session.remove_entity, enemy.eid)

    def hunt(self):
        """In some activities they do not stay where they were put, and those that do not see him look for him. Twice a second."""
        for enemy in self.alive():
            enemy.home = list(self.session.position)
            if not enemy.way and not enemy.in_sight and not enemy.strike and not enemy.led and random.random() < 0.1:
                if way := self.ground.way(enemy.pos, self.session.position):
                    self.walk(enemy, way)

    def crowded(self, enemy, group, to):
        """Whether another one stands there, or is on its way there."""
        return any(math.dist(to, e.way[-1] if e.way else e.pos) < 2 for e in group.members if e is not enemy)

    def allowed(self, enemy, to):
        """An enemy does not go too far from its post."""
        return math.dist(to, enemy.home) < LEASH

    def moved(self, eid, pos):
        """An animation has moved an enemy, such as the leap of a blow: the client says where it is now."""
        if enemy := self.find(eid):
            enemy.pos = self.session.places[eid] = pos
            enemy.away = True
            self.ground.learn(pos, pos)

    def put(self, enemy, pos):
        """A skill has taken an enemy to another place."""
        enemy.home = enemy.pos = self.session.places[enemy.eid] = list(pos)
        info = position_info(self.session.guids[enemy.eid], enemy.pos, enemy.yaw, 0.0)
        self.session.call("update_aoi_info", gate.pb_field(1, info), quiet=True)

    def advance(self, enemy, alert, elapsed=STEP):
        """One step on its way, as long as `elapsed` seconds allow; returns the PositionInfo."""
        # Estimate Rampage speed from its damage bonus. Keep the base speed for posture checks and healing.
        speed = enemy.speed * (1.3 if self.session.prey.rampaging(enemy) else 1.0)
        left = speed * elapsed
        while enemy.way and left > 0:
            to = enemy.way[0]
            away, enemy.yaw = math.dist(enemy.pos, to), direction(enemy.pos, to)
            if away > left + 1e-8:  # the rounding of the clock must not cost another tick at the end of the way
                enemy.pos = [a + (b - a) * left / away for a, b in zip(enemy.pos, to)]
            else:
                enemy.pos = list(enemy.way.pop(0))
            left -= away
        if not enemy.way:
            self.stop(enemy, alert)
        self.session.places[enemy.eid] = enemy.pos
        return position_info(self.session.guids[enemy.eid], enemy.pos, enemy.yaw, speed)

    def turn(self, enemy, player):
        """The legs follow when the player is too far to the side for the upper body."""
        to = math.atan2(player[0] - enemy.pos[0], player[2] - enemy.pos[2])
        side = (to - enemy.yaw + math.pi) % math.tau - math.pi
        enemy.turning = abs(side) > (TURN if enemy.turning else math.pi / 3)
        if enemy.turning:
            enemy.yaw += math.copysign(TURN, side)
            self.session.set_props(enemy.eid, {"yawAngle": enemy.yaw})


def shorter(way, length):
    """The first metres of a way, or without the last ones if length is negative. The first point is where the enemy stands."""
    if length < 0:
        length = max(sum(map(math.dist, way, way[1:])) + length, 0.1)
    points = []
    for a, b in zip(way, way[1:]):
        step = math.dist(a, b)
        if step >= length:
            return [*points, [p + (q - p) * length / step for p, q in zip(a, b)]]
        points.append(b)
        length -= step
    return points


def position_info(guid, pos, yaw, speed):
    """PositionInfo {guid, pos, dir, speed, stamp}. The stamp is a clock in ms, of which only 15 bits count."""
    return (gate.pb_field(1, guid) + gate.pb_field(4, _VEC3.pack(13, pos[0], 21, pos[1], 29, pos[2])) +
            gate.pb_field(5, _TAG_FLOAT.pack(13, yaw)) + _TAG_FLOAT.pack(53, speed) +
            gate.pb_field(7, int(time.time() * 1000) % 0x8000))
