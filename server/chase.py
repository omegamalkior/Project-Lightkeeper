"""The second half of the mission "Trespassers" (dungeon 601601, level script `Chase_outdoors`): Radegast drives, and the player sits behind him,
looks back and shoots at who follows them. The client drives everybody along the ways of the level script. What comes where is in its radars, what
is said and how fast they go was read off a video (docs/missions.md)."""
import bisect
import itertools
import math
import time

import combat
import courses
import missions
import prologue
import sparrow

MISSION = 601601
ESCAPE, FALLEN = "2770024687", "3847267593"  # the title and the objective, as numbers (rescue.py)
WAY = "路径-玩家"
SPARROW, DRIVER = "v2002", "n210"  # BaseModel: that of Radegast with two seats, and himself
PIKE, PIKE_LOOKS = "v3004", "v3001"  # MonsterPrefab says the first, BaseModel knows only the second
RIDER, SHANK, AGAIN = "M6_Fallen_Pike_Default_Normal", "M6_Fallen_HeavyShank_Turret_Boss_prototype", "M6_Fallen_HeavyShank_Turret_Boss_prototype_01"
DREG, MARKSMAN, CAPTAIN = "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Vandal_WireRifle_Normal", "Common_Fallen_Captain_Blade_Elite"
FAST, HARD = 20.4, 9.0  # what the client has to be told for 2796 m in 150 s, as in the video; how fast they get there (VehicleParams)
BEHIND = 24.0  # metres that the Shank stays behind them
LOST = 110.0  # who is so far behind does not come any more
KEEPS_UP = 3  # CurveMotionMode.UNIFORM_MOTION: as fast as we say. The live server had M6_SHANK for this, whose distances we do not know
FOLLOWS = 4  # VehicleBehaviorEnum, as in races.py
MONSTER = 3  # who owns the Pike
ACTOR = "原型-boss蒙太奇段"  # the Shank of the film in which one shoots
STARTS = [0.0, 583.0, 1386.0]  # where the level script begins a new part, in metres from the start: from there he goes on if he dies
LONGEST = 400  # seconds


def part(number, *numbers):
    """The Pikes of a part, by the radar that lets them come: {metres: names}"""
    return {metres: [f"段{number}派克{side}" for side in sides.split()] for metres, sides in numbers}


PIKES = {**part(2, (638, "右0"), (745, "左1"), (841, "右1"), (942, "左2 右2"), (1044, "左3 右3"), (1133, "左4 右4"), (1212, "左5 右5")),
         **part(3, (1698, "左1 右1"), (1820, "左2 右2"), (1978, "左3 右3"), (2209, "左4 右4"), (2358, "左5 右5"))}
BESIDE = {700: ("段2狙击1", MARKSMAN), 800: ("段2狙击2", MARKSMAN), 1400: ("段3跳下1", DREG), 1419: ("段3跳下2", DREG), 1573: ("段3跳下3", DREG),
          1590: ("段3跳下4", DREG), 1770: ("段3跳下5", DREG), 1800: ("段3队长1", CAPTAIN), 2042: ("段3跳下6", DREG), 2087: ("段3队长2", CAPTAIN),
          2175: ("段3队长3", CAPTAIN), 2190: ("段3队长4", CAPTAIN), 2277: ("段3跳下7", DREG), 2290: ("段3跳下8", DREG)}
LINES = {60: "1211", 545: "13", 645: "17", 1060: "123", 1530: "124", 2420: "125", 2560: "10"}  # when they are said in the video
SHANKS = {0: (SHANK, "路径-boss段1"), 1510: (AGAIN, "路径-boss段3")}
LOSES = [560, 2530]  # a passage is too narrow for the Shank; the tunnel comes down on it
CAST = 2650  # the film needs its Shank from the start


def story():
    """For missions.plan."""
    c = courses.Script(MISSION, ESCAPE)
    if not c.things:
        return []
    return [
        c.way(FALLEN, "雷达-前半段结束", 25, chase=True, timeout=LONGEST, back=(tuple(c.by[WAY]["Property"]["nodeList"][0]["Property"]["node"]), 0.0)),
        {"movie": "iec_m6_chaseBattle", "quest": ESCAPE, "lines": [(1.0, "camp_ch01_M6_126")]},
        {"movie": "iec_m6_outro_new01"},
        {"movie": "iec_m6_outro_new02"}]


class Ride:
    """The ride of a session's player."""
    def __init__(self, session):
        self.session, self.c = session, courses.Script(MISSION, ESCAPE)
        self.points = self.way(WAY)
        self.metres = [0.0, *itertools.accumulate(math.dist(a, b) for a, b in itertools.pairwise(self.points))]
        self.sparrow = self.shank = self.actor = None
        self.things, self.bar = {}, 1.0  # rider -> his Pike; how much of the bar of the Shank is left
        self.steered = 0.0  # when the Shank was told how fast to go
        self.begin(0.0)
        session.end_node()
        session.start_node(prologue.NODE_KILL_MONSTER, ESCAPE, FALLEN, killType=2, num=1, prefabIDs=[])  # words without a mark
        self.tick()

    def way(self, name):
        return [node["Property"]["node"] for node in self.c.by[name]["Property"]["nodeList"]]

    # ---- from one place on ----
    def begin(self, start):
        """They set off, so many metres from the start of the way."""
        session, me = self.session, self.session.avatar_id.decode()
        self.at, self.since, self.moved = start, time.monotonic(), False
        self.plan = sorted((metres, order, what) for order, (metres, what) in enumerate(self.events()) if metres >= start or metres == 0 == start)
        spot = bisect.bisect_right(self.metres, start) - 1
        (x, y, z), then = self.points[spot], self.points[spot + 1]
        yaw = math.atan2(then[0] - x, then[2] - z)
        numbers = {**sparrow.FIRST, **combat.table("VehicleParams").get(SPARROW, {})}
        self.sparrow = session.create_in_space("DoubleVehicle", {
            "charid": SPARROW, "prefabID": SPARROW, "ownerID": me, "ownerType": 2, "driverID": "", "passengerID": "", "npcDriverCharID": DRIVER,
            "createTime": time.time(), "hp": numbers["vehicleHP"], "maxhp": numbers["vehicleHP"], "finalValue": {"maxHP": numbers["vehicleHP"]},
            "rotation": [0.0, math.degrees(yaw), 0.0]}, (x, y + 0.5, z))
        session.later(1.0, session.step, self.sit)

    def sit(self):
        """The client lets him get on when it learns who the passenger is, and drives them when it is told where to."""
        session, me = self.session, self.session.avatar_id
        if not session.settled:  # behind the loading screen
            session.later(0.5, session.step, self.sit)
            return
        session.set_props(self.sparrow, {"passengerID": me.decode()})
        session.set_props(me, {"Vehicle_summonVehicleID": self.sparrow.decode()})
        session.later(2.0, session.step, self.go)

    def go(self):
        session, me = self.session, self.session.avatar_id
        self.since, self.moved = time.monotonic(), True
        way = self.c.keys[WAY], self.c.things[self.c.keys[WAY]]["script"]
        if self.at:  # from where they are, and not from the start of the way
            session.entity_call("Vehicle.ReAutoPilot", *way, -1, -1, eid=me)
        else:
            session.entity_call("Vehicle.StartAutoPilot", *way, eid=me)
        session.later(0.5, session.step, lambda: session.entity_call("Vehicle.ChangeDoubleVehicleSpeed", FAST, HARD, eid=me))

    def clear(self):
        """Everybody is gone."""
        session = self.session
        for monster in [*session.helpers, self.shank, *self.things.values(), self.sparrow]:
            if monster in session.guids:
                session.remove_entity(monster)
        session.helpers, self.things, self.shank = [], {}, None

    # ---- on the way ----
    def events(self):
        """What happens where: (metres, a function)."""
        for metres, names in PIKES.items():
            for name in names:
                yield metres, lambda name=name: self.pike(name)
        for metres, (name, kind) in BESIDE.items():
            yield metres, lambda name=name, kind=kind: self.session.reinforce(self.c.group("表演刷怪-" + name, kind))
        for metres, line in LINES.items():
            yield metres, lambda line=line: self.session.say("camp_ch01_M6_" + line)
        for metres, (kind, way) in SHANKS.items():
            yield metres, lambda kind=kind, way=way: self.follow(kind, way)
        for metres in LOSES:
            yield metres, self.lose
        yield CAST, self.cast

    def tick(self):
        """Five times a second: how far they are, and what comes next."""
        session = self.session
        session.later(0.2, session.step, self.tick)
        if session.combat.dead:
            self.moved = False
            return
        if not self.moved:
            return
        here = min(range(len(self.points)), key=lambda i: math.dist(self.points[i], session.position))
        if math.dist(self.points[here], session.position) < 60:
            self.at = max(self.at, self.metres[here])
        while self.plan and self.plan[0][0] <= self.at:
            self.plan.pop(0)[2]()
        self.leave()
        if self.shank in session.places and time.monotonic() > self.steered + 1:
            self.steer()

    def metre(self, place):
        """How far along the way of the player somebody is."""
        spot = min(range(len(self.points) - 1), key=lambda i: math.dist(self.points[i], place))
        x, _, z = (b - a for a, b in zip(self.points[spot], self.points[spot + 1]))
        return self.metres[spot] + ((place[0] - self.points[spot][0]) * x + (place[2] - self.points[spot][2]) * z) / (math.hypot(x, z) or 1.0)

    def steer(self):
        """The Shank keeps its distance: the client moves it as fast as it is told."""
        self.steered = time.monotonic()
        gap = self.metre(self.session.position) - self.metre(self.session.places[self.shank])
        speed = min(FAST * 1.5, max(FAST * 0.4, FAST * 0.88 + (gap - BEHIND) * 0.4))
        self.session.set_attr(self.shank, ["Hosting_hostingData", "defaultSpeed"], round(speed, 1))

    def leave(self):
        """Who has stayed behind is gone, and so is the Pike of a dead one."""
        session = self.session
        for monster in session.helpers[:]:
            if monster in session.places and math.dist(session.places[monster], session.position) > LOST:
                session.helpers.remove(monster)
                session.remove_entity(monster)
        for rider in [rider for rider in self.things if session.monsters.get(rider, 0.0) <= 0]:
            session.later(2.0, session.step, lambda pike=self.things.pop(rider): pike in session.guids and session.remove_entity(pike))

    def revived(self):
        """He is on his feet again: they set off once more, from the start of that part."""
        self.clear()
        start = max(metres for metres in STARTS if metres <= self.at)
        spot = bisect.bisect_right(self.metres, start) - 1
        self.session.teleport(tuple(self.points[spot]), 0.0)
        self.begin(start)

    def hosted(self, **more):
        """The player's client moves this enemy, and says where it is."""
        me = self.session.avatar_id.decode()
        return {"Hosting_hostingAvtID": me, "Hosting_candidate": [me], **more}

    def enemy(self, kind, place, then, **props):
        yaw = math.degrees(math.atan2(then[0] - place[0], then[2] - place[2]))
        health = combat.health(kind, self.session.combat.scene, self.session.combat.level)
        eid = self.session.enemies.add(kind, tuple(place), yaw, health, **self.hosted(**props))
        self.session.enemies.find(eid).hosted = True
        return eid

    def pike(self, name):
        """One of them comes, on a Pike of its own."""
        session, points = self.session, self.way("路径-" + name)
        rider = self.enemy(RIDER, *points[:2])
        session.helpers.append(rider)
        health = {**sparrow.FIRST, **combat.table("VehicleParams").get(PIKE_LOOKS, {})}["vehicleHP"]
        self.things[rider] = session.create_in_space("MonsterVehicle", {
            "charid": PIKE_LOOKS, "prefabID": PIKE, "driverID": rider.decode(), "ownerID": rider.decode(), "ownerType": MONSTER, "camp": 3,
            "createTime": time.time(), "hp": health, "maxhp": health, "finalValue": {"maxHP": health, "maxShield": 0.0, "speed": 5.5}}, points[0])
        session.entity_call("Vehicle.SyncMainClientIDByServer", session.avatar_id.decode(), rider.decode(), eid=rider)
        key = self.c.keys["路径-" + name]
        session.later(0.6, session.step, lambda: rider in session.guids and session.entity_call("Vehicle.StartAutoPilot", {
            "pathID": key, "mode": FOLLOWS, "storylineName": self.c.things[key]["script"], "targetID": session.avatar_id.decode()}, eid=rider))

    def follow(self, kind, way):
        """The Shank is behind them. It keeps what health it had left."""
        session, key, points = self.session, self.c.keys[way], self.way(way)
        script = self.c.things[key]["script"]
        self.shank = shank = self.enemy(kind, *points[:2], Hosting_hostingData={
            "defaultSpeed": -1.0, "isPause": 0, "pathID": "", "isServerCtrlDir": 0, "mode": KEEPS_UP, "minSpeed": -1.0, "storylineName": script,
            "maxSpeed": -1.0, "enablePitch": 0})
        session.monsters[shank] *= self.bar
        session.set_props(shank, {"hp": session.monsters[shank]})

        def start():
            for name, value in (("minSpeed", FAST * 0.4), ("maxSpeed", FAST * 1.5), ("defaultSpeed", FAST), ("pathID", key)):
                session.set_attr(shank, ["Hosting_hostingData", name], value)
        session.later(1.0, session.step, lambda: shank in session.guids and start())
        session.acts.bar(shank)

    def lose(self):
        """It cannot follow them any more."""
        if self.shank in self.session.guids:
            self.bar = max(0.3, self.session.monsters.get(self.shank, 0.0) / self.session.full[self.shank])
            self.session.remove_entity(self.shank)
        self.shank = None

    def cast(self):
        """The Shank that is in the film. The player shoots at it there."""
        key, session = self.c.keys[ACTOR], self.session
        kind = self.c.by[ACTOR]["PrefabID"]
        health = combat.health(kind, session.combat.scene, session.combat.level)
        self.actor = session.enemies.add(kind, self.c.spot(ACTOR), missions.turn(self.c.things, self.c.by[ACTOR]), health,
                                         **missions.ids(self.c.things, key))
        session.enemies.find(self.actor).led = True
        session.monsters[self.actor] = health * self.bar
        session.set_props(self.actor, {"hp": health * self.bar})

    def over(self):
        """The film begins: he does not sit there any more."""
        session, me = self.session, self.session.avatar_id
        session.set_props(self.sparrow, {"passengerID": ""})
        session.set_props(me, {"Vehicle_summonVehicleID": ""})
        self.clear()


class Handlers:
    def cs_Hosted__UpdatePosDir(self, eid, pos, yaw, *rest):
        """Where an enemy is that the player's client drives."""
        if enemy := self.enemies.find(eid):
            enemy.pos = self.places[eid] = list(pos)
            enemy.yaw = yaw

    def cs_Hosting__UploadCurveMotionData(self, eid, data, *rest):
        if 0 in data:  # CurveMotionKey: 0 the place, 1 the direction
            self.cs_Hosted__UpdatePosDir(eid, data[0], data.get(1, 0.0))
