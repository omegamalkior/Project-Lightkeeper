"""The enemies of a place (issue #42): they stand at their places, patrol, turn to the player when they see
him, and shoot (combat.py).

Their places are in the level scripts of the place (SpaceData, serverSpaceEvents), which tools/livetable.py
saves from the running game to runtime/levels. A single enemy (Monster) has its prefab there. A group
(BatchSpawn) only has a place: who belongs to it was known to the live server alone, so SOLDIERS is a guess.

The server decides what an enemy does and tells the client:
- it walks: State.HandleFromRPC(MOVE_NORMAL, the path), its position ten times a second, then IDLE;
- it looks at the player: the properties targetID and faceType. The upper body follows by itself, at most
  90 degrees; the legs follow yawAngle.
The client tells the server what an enemy can see (Perception.UpdateCandidateDataPacked)."""
import json
import math
import os
import random
import re
import struct
import time

import combat
import gate
import quests

LEVELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime", "levels")
IDLE, MOVE_NORMAL = 5, 180  # StateCmdType
FACE_DIRECTION, FACE_ENTITY = 0, 1  # UConst.FaceTypeEnum
IN_SIGHT, IN_FOCUS = 4, 2  # PackedCandidateData (1: the player is invisible)
CAMPS = {"Fallen": 3, "Cabal": 4, "Hive": 5, "Vex": 6}  # UConst.CampRelation (2: the player)

RACES = {1002: "Fallen", 1003: "Cabal"}  # the first four digits of a place: Jiangshi, the Red Sea
SOLDIERS = {"Fallen": ["Dreg_Pistol", "Dreg_Pistol", "Vandal_Rifle", "Wretch_Spear"],
            "Cabal": ["Legionary_SlugRifle", "Legionary_SlugRifle", "Phalanx_SlugRifle"]}
SNIPERS = {"Fallen": "Vandal_WireRifle", "Cabal": "Psion_SniperRifle"}
ARMED = [*{f"Common_{race}_{kind}_Normal" for race in SOLDIERS for kind in [*SOLDIERS[race], SNIPERS[race]]},
         "Destination_Cabal_Centurion_BFG_MiniBoss_RS", "Common_Fallen_Shank_Pistol_Normal"]  # DRGATE_LEVELS: all that shoot

NEAR, FAR = 100.0, 130.0  # metres from the player where a group appears and disappears
WALK, RUN, TURN = 1.5, 7.0, math.radians(20)  # metres a second (RUN: from a door to its post); the most that the legs turn in one step
STEP = 0.1  # seconds between two positions (UConst.NONPLAYER_SYN_INTERVAL)
FORGET = 6.0  # seconds without seeing the player until a group goes on
RETURN, UNSEEN = 180.0, 60.0  # seconds until a group that was killed is back, and how far away the player must be; ours
_VEC3 = struct.Struct("<BfBfBf")
_TAG_FLOAT = struct.Struct("<Bf")


_UNSET = object()


class Enemy:
    def __init__(self, eid, prefab_id, pos, yaw, fight, gun=_UNSET):
        self.eid, self.prefab_id, self.pos, self.yaw = eid, prefab_id, pos, yaw
        self.perception = (combat.table("BasePrefab/MonsterPrefab").get(prefab_id) or {}).get("Perception") or {}
        self.gun = combat.gun(prefab_id, fight.scene, fight.level) if gun is _UNSET else gun
        self.shot = self.shots = 0  # of a burst
        self.warns, self.warnings = False, 0  # it misses on purpose, and how often it will
        self.shoots = 0.0  # when it shoots again
        self.to = None  # where it is walking to
        self.post = None  # the same, while it comes from a door
        self.wait = math.inf  # when it goes on; it cannot walk before the client has asked for its states
        self.sees, self.turning = 0, False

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
        self.back = 0.0  # when it can come back after the player has killed it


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
        self._by_id = {}  # eid -> Enemy for O(1) lookups on hits, perception, and state sync
        self.safe = None  # where no enemy saw the player the last time
        self.since, self.scripts = 0.0, []  # DRGATE_LEVELS
        self.last_tick = time.monotonic()

    def leave(self):
        """The player travels. The client drops the enemies by itself."""
        # A hit may arrive before the next map's arrival callback.
        session = self.session
        session.combat.bullets.clear()
        session.combat.enemies.clear()
        departed = set(session.monsters)
        for group in self.groups:
            for enemy in group.members:
                departed.add(enemy.eid)
        full = getattr(session, "full", None)
        in_space = getattr(session, "in_space", None)
        for eid in departed:
            session.monsters.pop(eid, None)
            if full is not None:
                full.pop(eid, None)
            session.places.pop(eid, None)
            session.guids.pop(eid, None)
            if in_space is not None:
                in_space.pop(eid, None)
        self.groups = []
        self._by_id.clear()

    def arrive(self):
        self.since, self.safe = time.monotonic(), self.session.position
        self.groups += level_groups(self.session.spaceno) if combat.table("BasePrefab/MonsterPrefab") else []
        if os.environ.get("DRGATE_LEVELS") == "1" and not getattr(self.session, "dungeon", False):
            quest_mgr = getattr(self.session, "quests", None)
            if quest_mgr is not None and not quests.script(quests.FIRST):
                quest_mgr.load(quests.FIRST)
            self.scripts = ARMED + sorted({script for spaceno, place in combat.table("SpaceData").items()
                                           if int(spaceno) // 100 in RACES for script in place.get("serverSpaceEvents", [])})

    def load_level(self):
        """DRGATE_LEVELS=1: the client loads the level scripts of all places and the skills of the enemies one by one,
        so that tools/gamedata.py can save them. It loads a script for an entity that names it, and a skill for an enemy
        that has it: here far below the player."""
        name, (x, y, z) = self.scripts.pop(), self.session.position
        if name in ARMED:
            self.session.create_monster(name, (x, y - 60, z))
        else:
            looks = next(iter(combat.table("BasePrefab/NpcPrefab").values()), {}).get("Property", {})
            self.session.create_in_space("Npc", dict(looks, belongEtsName=name, entityKey="none"), (x, y - 60, z))

    def find(self, eid):
        """The enemy with this entity id, or None."""
        if not self.groups:
            return None
        enemy = self._by_id.get(eid)
        if enemy is not None:
            return enemy
        for group in self.groups:
            for e in group.members:
                if e.eid == eid:
                    self._by_id[eid] = e
                    return e
        return None

    def add(self, prefab_id, position, yaw=0.0, *hp, door=None):
        """An enemy of a mission. It comes only once, and from its door if it has one."""
        group = Group([prefab_id], position, math.radians(yaw))
        group.once = True
        enemy = self.enemy(prefab_id, door or position, group.yaw, *hp)
        enemy.post = list(position) if door else None
        group.members.append(enemy)
        self.groups.append(group)
        self._by_id[enemy.eid] = enemy
        return enemy.eid

    def enemy(self, prefab_id, position, yaw, *hp):
        # Validate weapon lookup before allocating an entity in the scene.
        fight = self.session.combat
        weapon = combat.gun(prefab_id, fight.scene, fight.level)
        eid = self.session.create_monster(prefab_id, position, math.degrees(yaw), *hp)
        return Enemy(eid, prefab_id, list(position), yaw, fight, weapon)

    def create(self, group):
        n = len(group.prefabs)
        scene, level = self.session.combat.scene, self.session.combat.level
        staged = []
        for i, prefab_id in enumerate(group.prefabs):
            prefab = combat.table("BasePrefab/MonsterPrefab").get(prefab_id)
            if prefab is None:
                continue
            x, y, z = group.points[0]
            if n > 1:  # around the point
                x, z = x + 2 * math.sin(math.tau * i / n), z + 2 * math.cos(math.tau * i / n)
            hp = combat.health(prefab_id, scene, level)
            combat.gun(prefab_id, scene, level)
            camp = CAMPS.get((prefab.get("Property") or {}).get("race"), 3)
            staged.append((prefab_id, [x, y, z], hp, camp))
        for prefab_id, pos, hp, camp in staged:
            enemy = self.enemy(prefab_id, pos, group.yaw, hp, camp)
            group.members.append(enemy)
            self._by_id[enemy.eid] = enemy

    def remove(self, group):
        for e in group.members:
            self._by_id.pop(e.eid, None)
            self.session.remove_entity(e.eid)
        group.members, group.alert = [], False

    def ready(self, eid):
        """The client has the states of an enemy: from now on it can walk."""
        # The first state request can arrive after this enemy has died.
        if self.session.monsters.get(eid, 0) <= 0:
            return
        if enemy := self.find(eid):
            enemy.wait = time.monotonic() + random.uniform(2, 8)
            if enemy.post:
                self.walk(enemy, enemy.post, "Chase")

    def walk(self, enemy, to, mode="Patrol"):
        # A repeated ready notification for the same post is still one run.
        if enemy.to != to:
            enemy.walk_started = time.monotonic()
        enemy.to = to
        enemy.yaw = math.atan2(to[0] - enemy.pos[0], to[2] - enemy.pos[2])
        self.session.set_props(enemy.eid, {"focusDir": enemy.yaw})  # the upper body looks ahead
        self.session.entity_call("State.HandleFromRPC", MOVE_NORMAL, {"exArgs": {"path": [to]}, "moveMode": mode}, eid=enemy.eid)

    def stop(self, enemy):
        enemy.to, enemy.post, enemy.wait = None, None, time.monotonic() + random.uniform(4, 12)
        self.session.entity_call("State.HandleFromRPC", IDLE, {}, eid=enemy.eid)

    def notice(self, group, alert):
        """The group sees the player, or has lost sight of the player."""
        group.alert = alert
        monsters = getattr(self.session, "monsters", None)
        for e in group.members:
            if monsters is not None and monsters.get(e.eid, 0) <= 0:
                continue
            if alert and e.to and not e.post:
                self.stop(e)
            if alert and e.gun:
                e.warnings = random.randint(*e.gun.warnings)
            self.session.set_props(e.eid, {"targetID": self.session.avatar_id.decode(), "faceType": FACE_ENTITY} if alert else
                                   {"targetID": "", "faceType": FACE_DIRECTION, "focusDir": e.yaw})

    def tick(self):
        """Ten times a second."""
        player, now, moved = self.session.position, time.monotonic(), []
        if player is None:
            self.last_tick = None
            return
        previous = self.last_tick
        if previous is None or now > previous:
            self.last_tick = now
        if self.scripts and now - self.since > 10:  # before, a change of joinEtsData throws them out again
            self.load_level()
        monsters = self.session.monsters
        dead = self.session.combat.dead
        hidden, changed, expired = True, False, None
        for group in self.groups:
            away = math.dist(player, group.points[0])
            members = group.members
            if not members:
                if not group.once and away < NEAR and now > group.back and (away > UNSEEN or not group.back):
                    self.create(group)
                    members = group.members
                if not members:
                    hidden = hidden and away > UNSEEN / 2
                    if group.alert:
                        if now - group.changed > FORGET:
                            self.notice(group, False)
                            changed = True
                    else:
                        group.changed = now
                    continue
            here = [e for e in members if e.eid in monsters]
            if len(here) != len(members):
                for e in members:
                    if e.eid not in monsters:
                        self._by_id.pop(e.eid, None)
            if not here:  # the player has killed them all
                group.back = now + RETURN
                if group.once:
                    if expired is None:
                        expired = []
                    expired.append(group)
            group.members = here
            if not group.once and here and away > FAR:
                if group.alert:
                    changed = True
                self.remove(group)
            alive = [e for e in group.members if monsters[e.eid] > 0]
            seen = [e.notices(player) for e in alive if e.sees & IN_SIGHT and not dead]
            hidden = hidden and not seen and away > UNSEEN / 2
            if bool(seen) == group.alert:
                group.changed = now
            elif now - group.changed > min(seen, default=FORGET):
                self.notice(group, bool(seen))
                changed = True
            for e in alive:
                if e.to:
                    # A door can open between polls. Count only active time
                    # since this walk started, never time outside the scene.
                    if previous is not None:
                        elapsed = now - max(previous, e.walk_started)
                        if elapsed > 0:
                            moved.append(self.advance(e, elapsed))
                elif group.alert:
                    self.turn(e, player)
                    if seen and e.sees & IN_SIGHT:
                        self.session.combat.shoot(e, math.dist(player, e.pos), now)
                elif group.patrol and now > e.wait:
                    x, y, z = random.choice(group.points)
                    self.walk(e, [x + random.uniform(-2, 2), y, z + random.uniform(-2, 2)])
        if expired:
            for group in expired:
                if group.alert:
                    changed = True
                self.groups.remove(group)
        if hidden and not dead:
            self.safe = player
        if not changed and any(monsters.get(e.eid, 0) <= 0 for e in self.session.combat.enemies):
            changed = True
        if changed:
            self.session.combat.watch([
                e for group in self.groups if group.alert for e in group.members
                if monsters.get(e.eid, 0) > 0
            ])
        if moved:
            self.session.call("update_aoi_info", b"".join(gate.pb_field(1, info) for info in moved), quiet=True)

    def advance(self, enemy, elapsed=STEP):
        """One step on its way; returns the PositionInfo."""
        way = math.dist(enemy.pos, enemy.to)
        speed = RUN if enemy.post else WALK
        stride = speed * elapsed
        if way > stride + 1e-8:  # clock rounding must not add another tick at the destination
            fraction = stride / way
            x, y, z = enemy.pos
            tx, ty, tz = enemy.to
            enemy.pos = [x + (tx - x) * fraction, y + (ty - y) * fraction, z + (tz - z) * fraction]
        else:
            enemy.pos = enemy.to
            self.stop(enemy)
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


def position_info(guid, pos, yaw, speed):
    """PositionInfo {guid, pos, dir, speed, stamp}. The stamp is a clock in ms, of which only 15 bits count."""
    return (gate.pb_field(1, guid) + gate.pb_field(4, _VEC3.pack(13, pos[0], 21, pos[1], 29, pos[2])) +
            gate.pb_field(5, _TAG_FLOAT.pack(13, yaw)) + _TAG_FLOAT.pack(53, speed) +
            gate.pb_field(7, int(time.time() * 1000) % 0x8000))
