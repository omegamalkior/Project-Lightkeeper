"""Shifting Gates (Activities > Season, docs/shifting_gates.md; in the client "Trove"): eight minutes in three sectors. Enemies leave Data. The
player picks it up, not more than a certain number, and stores it in one of the Transmission Terminals. Gates lead from one sector to another.

The live game is for six fireteams. Here is one player, and nobody else to take it away from him."""
import functools
import json
import math
import os
import random
import re
import time

import anomaly
import combat
import contracts
import detectors
import gate
import ground
import lesson
import missions
import rewards
import strikes
import surprises

TYPE, ENTITY = 20, "TroveDataEntity"  # ActivityRuleData.gameplayType
ENEMIES = "S2_Trove_monster"  # a level script that no dungeon names
READY, PLAY, FINAL = 30.0, 480.0, 90.0  # ConstData TROVE_READY_TIME, TROVE_PLAY_TIME, and the last of TROVE_STAGE_DISPLAY_TIME: seconds
CAMP = 101  # that of the first fireteam (ActivityRuleData.teamCamp)
SECTORS = {"A": 3, "B": 2, "C": 1}  # letter in the level scripts -> UConst.TroveAreaFlag: Aeronautic Campus, Ice Field, Arcology
DATA = {9200007: 1, 9200017: 4, 9200010: 10}  # what lies on the ground -> how much it is (BuffInfo 1718, InitialStackNum)
PIECE, LARGE = 9200007, 9200010
CARRIED, MOST = 1718, 100  # the buff that counts what he carries, and its MaxStackNum; twice as much at the end (GuideContent 40098)
LOST = 25  # so much a player loses when he dies (TROVE_AVATAR_DEATH_DROP_COUNT)
STORE = 1015  # InteractData "Trove存储器"
FINALE, FULL = "ts01191", "ts01153"  # MessageData: "Final Moments: Double drops"; that he cannot carry more
SCORE = 4009  # what the page with the result calls the Data that a player has stored
ACTIVE = 2  # Status_state
TO_BOSS, TO_DETECTOR, TO_GATE = 1 << 32, 2 << 32, 3 << 32  # the same of a catapult, TROVE_ACTIVE_TO_...: where it throws
WORTH = {"Normal": 1, "Elite": 5}  # the level script: an enemy has the reward Battle_52, one piece, once or five times
PRIZE = 20  # a High-Value Target; ours
RACES = {"A": ("fallen",), "B": ("hive",), "C": ("fallen", "hive")}  # by the High-Value Targets of the sector
GROUP = re.compile(r"[ABC]-(?:[大中]区(?:存)?小队|[大中]区(?:存)?氛围|入口).*?(-[NE])?$")
CROWD, SEES, CLEAR, GONE, AGAIN = 16, 90.0, 16.0, 130.0, 25.0  # so many enemies at the same time; metres: near enough, too near, and too far;
# seconds until a group is there once more. Ours
TARGET = 60.0  # seconds between two High-Value Targets; ours
INTO, HAND = 3.5, 9.0  # metres: into a gate, and from a terminal; ours
FILM = "iec_trove02_intro"  # the client shows it by itself in the first match of a player, and never again
# How good a match was (ConstData): what so much stored Data is worth (TROVE_BLOCK_TO_REWARD), and the first place (TROVE_RANKING_TO_REWARD); from
# so much on he gets the reward of a level (TROVE_SCORE_TO_LEVEL)
STORED, WINNER = ((1, 50), (101, 200), (151, 300), (301, 400), (400, 451), (501, 501), (701, 550)), 400
LEVELS = (0, 1), (200, 2), (400, 3), (700, 4), (900, 5)
TOP, BOX = "出生点主塔2", "宝箱1"  # where the player is at the end, on top of the tower, and the chest there


def dungeon(gameplay):
    """That of an activity, if we have its level scripts."""
    rule = combat.table("ActivityRuleData").get(str(gameplay), {})
    place = next(iter(rule.get("dungeonList") or []), None) if rule.get("gameplayType") == TYPE else None
    if not place or lesson.SCRIPT in missions.names(place):
        return place if place and missions.script(place) else None
    return place if missions.script(place) and enemies() else None


def scripts():
    """For DRGATE_LEVELS (enemies.py)."""
    return [*missions.names(490101), lesson.SCRIPT, ENEMIES, *contracts.LEVEL.values(),
            *(boss[0] for sector in anomaly.BOSSES.values() for boss in sector.values())]


@functools.lru_cache(None)
def enemies():
    """The level script with the enemies: {name: (type, spot, direction in degrees, prefab, folder)}"""
    try:
        with open(os.path.join(missions.LEVELS, ENEMIES + ".json"), encoding="utf-8") as f:
            return listed(json.load(f)["Entities"])
    except OSError:
        return {}


def listed(things):
    return {thing["Edit"].get("editName"): (thing["Type"], tuple(missions.place(thing)), missions.turn(things, thing), thing.get("PrefabID"),
                                            things.get(thing["Edit"].get("parent"), {}).get("Edit", {}).get("editName"))
            for thing in things.values() if missions.place(thing)}


@functools.lru_cache(None)
def names(place):
    """{name: (key, thing)} of the dungeon."""
    return {thing["Edit"].get("editName"): (key, thing) for key, thing in missions.script(place).items()}


@functools.lru_cache(None)
def groups(sector):
    """Where groups of enemies stand: {name: (spot, direction, whether one of them is an elite, how many)}. The level script does not say who."""
    return {name: (spot, turn, name.endswith("-E"), 2 if "氛围" in name else 4)
            for name, (kind, spot, turn, _, _) in enemies().items()
            if kind == "BatchSpawn" and name[0] == sector and not name.endswith("Vex") and GROUP.match(name)}


@functools.lru_cache(None)
def who(race, elite):
    """Enemies of a race, from the examples in the level script."""
    return [prefab for name, (kind, _, _, prefab, folder) in enemies().items()
            if kind == "Monster" and folder == race and ("精英" in name) == elite]


@functools.lru_cache(None)
def targets(sector):
    """The High-Value Targets, without those of an event of the Vex: [(prefab, spot, direction)]"""
    return [(prefab, spot, turn) for name, (kind, spot, turn, prefab, folder) in enemies().items()
            if kind == "Monster" and folder == "HVT" and name[0] == sector and "_Vex_" not in prefab]


@functools.lru_cache(None)
def icons(place):
    """What the map shows, by the thing that it stands for: {key of a thing of the level script: key of the icon}"""
    return {icon["bindEntity"]: key for key, icon in combat.table("Ets2Data/TroveMapIconData").items()
            if place in icon.get("spaceID", []) and icon.get("bindEntity") in missions.script(place)}


def born(place, name):
    things = missions.script(place)
    thing = names(place)[name][1]
    return tuple(missions.place(thing)), math.radians(missions.turn(things, thing))


def start(place):
    """At the bottom of the tower: (place, direction)."""
    if lesson.SCRIPT in missions.names(place):
        return born(place, "出生点 0374")
    x, y, z, yaw, *_ = combat.table("DungeonData")[str(place)]["bornPos"]["1"]
    return (x, y, z), yaw


class Trove:
    """The match of a session's player."""
    PLAY, camp, SECTORS, SCORE, PIECE = PLAY, CAMP, SECTORS, SCORE, PIECE

    def __init__(self, session):
        self.session, self.data = session, None
        self.event = surprises.AMMO  # TroveGameplayEventData: what holds for the whole match
        self.surprises = surprises.Surprises(self)
        self.leave()

    def loading(self):
        """More about the player for the loading screen. The client also takes the event of the match from there; without it its film never ends."""
        self.event = random.choice(surprises.WHOLE)
        return {"camp": CAMP, "troveRank": self.session.research.state()["rank"], "gameplayEvent": self.event}

    def leave(self):
        self.surprises.put_down()
        if self.data:
            self.session.research.sync_cards(leaving=True)
            self.session.set_props(self.session.avatar_id, {"camp": 2, "Trove_areaFlag": 0})
        self.data, self.plan, self.until, self.place = None, None, 0.0, None
        self.sector, self.ends, self.double = None, math.inf, False
        self.carried, self.stored, self.marked = 0, 0, False  # marked: the client has the buff
        self.terminals, self.bank = {}, []  # entity -> spot; their lights
        self.icons = set()  # what the map shows, of the things that come and go
        self.quests, self.detector = contracts.Quests(self), detectors.Detector(self)
        self.hunt, self.surprises = anomaly.Hunt(self), surprises.Surprises(self)
        self.lesson = None  # in the tutorial
        self.pads = {}  # name of a catapult -> [entity, where it throws]
        self.standing, self.gone = {}, {}  # groups that are there; when one is there again
        self.target, self.next = None, math.inf
        self.goal = None  # where the lift has to go

    @property
    def box(self):
        return "宝箱" if self.lesson else BOX

    @property
    def born(self):
        """In the tutorial this is where the gate to the Ice Field leads."""
        return combat.table("DungeonData")[str(self.place)]["bornPos"]["1"]

    @property
    def most(self):
        return MOST * (2 if self.double else 1)

    # ---- the state of the match ----
    def run(self):
        """The properties of its data entity, for the beginning."""
        return {"troveScore": {CAMP: self.score()}}

    def score(self):
        return {"campID": CAMP, "teamScore": self.stored, "preScore": self.carried, "ranking": 1, "blueprints": self.hunt.count}

    def tell_score(self):
        for name in ("preScore", "teamScore", "blueprints"):
            self.session.set_attr(self.data, ["troveScore", CAMP, name], self.score()[name], gate.PROP_INT)

    def more(self):
        """For the page with the result."""
        return {"campRanking": {CAMP: 1}, "teamRanking": 1}

    def extra(self):
        """What is in the chest besides: the reward for how much he has stored. Nobody else is there, so he is always first."""
        points = WINNER + max((worth for least, worth in STORED if self.stored >= least), default=0)
        level = max(level for least, level in LEVELS if points >= least)
        ways = combat.table("GameplayRewardData").get(str(self.session.strikes.gameplay), {}).get("Normal", {})
        self.session.log(f"shifting gates: {self.stored} Data, {points} points, level {level}")
        return [ways[f"trove_lv_{level}"]["rewardID"]] if f"trove_lv_{level}" in ways else []

    def begin(self, data):
        self.leave()
        self.data, self.place = data, self.session.dungeon
        if lesson.SCRIPT in missions.names(self.place):
            self.lesson = lesson.Lesson(self)
            for terminal in ("A", "B"):
                self.make("图标-存储器" + terminal)
            self.banks()
            self.throw()
        self.plan, self.until = self.lesson.course() if self.lesson else self.game(), time.monotonic() + 1.0

    def tick(self, now):
        if self.lesson and self.data:
            self.hunt.tick(now)
        if self.plan and now >= self.until:
            self.until = now + next(self.plan, math.inf)

    def near(self, spot, metres):
        return self.session.position is not None and math.dist(self.session.position, spot) < metres

    # ---- the course ----
    def game(self):
        session, now = self.session, time.time()
        session.set_props(session.avatar_id, {"camp": CAMP})
        self.ends = now + READY + PLAY
        if not session.avatar.get("troveFilm"):
            session.avatar["troveFilm"] = True
            gate.DB.save()
            self.ends += combat.table("TimelineMovieData").get(FILM, {}).get("movieTime", 0.0)
        session.set_props(self.data, {"startTime": self.ends - PLAY, "endTime": self.ends})
        session.back, self.goal = start(self.place), born(self.place, TOP)[0]
        for a, b in ground.lanes([spot for spot, *_ in [*groups("A").values(), *groups("B").values(), *groups("C").values()]]):
            session.enemies.ground.learn(a, b, 1)
        self.furnish()
        session.research.begin()
        session.research.sync_cards()
        self.hunt.begin()
        self.surprises.begin(self.ends - PLAY)
        ways = {tuple(missions.place(names(self.place)[f"Trove传送门{number}"][1])): way  # six gates; which leads where is ours
                for number, way in enumerate(("A1", "A2", "B1", "B2", "C1", "C2"), 1)}
        while not self.sector:
            if time.time() >= self.ends - PLAY:
                way = next((way for spot, way in ways.items() if self.near(spot, INTO + 1.0)), None)
                if way:
                    self.arrive(way)
            self.hunt.tick(time.monotonic())
            yield 0.25
        self.goal, self.next, there = None, time.monotonic() + TARGET / 2, 0.0
        while time.time() < self.ends:
            if not self.double and time.time() > self.ends - FINAL:
                self.finale()
            if not session.combat.dead:
                self.hunt.tick(time.monotonic())
                self.surprises.tick(time.monotonic())
            if not session.combat.dead and not self.hunt.inside:
                self.travel()
                self.people(time.monotonic())
                self.throw()
                self.quests.tick(time.monotonic())
                self.detector.tick(time.monotonic())
                self.home()
                there = 0.0
            elif self.hunt.inside:
                there += 0.4
                if there >= 1.0:  # a second more in the Shifting Shrine
                    there -= 1.0
                    session.research.counted(1, "TroveSurvivalInBossArea")
            yield 0.4
        self.finish()
        while session.combat.dead:
            yield 0.5
        session.back = born(self.place, TOP)
        session.teleport(*session.back)
        yield 2.0
        session.strikes.counts[SCORE] = self.stored
        session.research.won()
        session.strikes.won()

    def furnish(self):
        """The gates, and two of the three terminals of each sector."""
        for name, (key, thing) in names(self.place).items():
            if thing["Type"] in ("TrovePortal", "DoubleRadarPortal"):
                self.make(name, Status_state=ACTIVE)
            elif thing["Type"] == "TroveItemCollectEntity" and not thing["Edit"].get("isStartEntity") and self.icon_of(key):  # else the map shows it
                self.session.list_append(self.data, "hideIcons", self.icon_of(key))

        self.banks()

    def banks(self, third=False):
        """The terminals that are open: two in each sector or, for a while, only the third."""
        for eid in [*self.terminals, *self.bank]:
            self.session.remove_entity(eid)
        self.terminals, self.bank = {}, []
        for name, (key, thing) in names(self.place).items():
            if thing["Type"] == "TroveItemCollectEntity" and bool(thing["Edit"].get("isStartEntity")) != third:
                state = ACTIVE if self.double else 0
                self.terminals[self.make(name, Status_state=state, **strikes.usable(STORE, 0, None))] = tuple(missions.place(thing))
                self.bank += [self.make(other["Edit"]["editName"]) for other in missions.script(self.place).values()
                              if other["Type"] == "TroveGuidePointEntity" and other["Property"].get("bindEntity") == key]

    def throw(self):
        """The catapults: they throw to the Prime Anomaly of the sector, else to the detector if there is one, else to a gate."""
        there = any(one.sector == self.sector and one.state == anomaly.ALIVE for one in self.hunt.all) or self.lesson
        way = TO_BOSS if there else TO_DETECTOR if self.detector.there else TO_GATE
        for name, (_, thing) in names(self.place).items():
            if thing["Type"] == "TroveParabolaLauncherPad":
                if name not in self.pads:
                    self.pads[name] = [self.make(name, charid=thing["Property"]["charid"], Status_state=way), way]
                elif self.pads[name][1] != way:
                    self.pads[name][1] = way
                    self.session.set_props(self.pads[name][0], {"Status_state": way})

    def mark(self, key, shown):
        """The icon of a quest or a detector comes to the map, or goes. key: of TroveMapIconData."""
        if self.data and key and shown != (key in self.icons):
            (self.icons.add if shown else self.icons.discard)(key)
            self.session.set_attr(self.data, ["showIcons", key], 1 if shown else None)

    @property
    def things(self):
        return names(self.place)

    @property
    def points(self):
        """The spots that gates lead to: {key: spot}"""
        return {key: tuple(missions.place(thing)) for key, thing in missions.script(self.place).items() if thing["Type"] == "VirtualCoordinatePoint"}

    @property
    def area(self):
        return SECTORS[self.sector]

    def icon_of(self, key):
        return icons(self.place).get(key)

    def stands(self, pattern):
        """Spots of groups of the level script with the enemies whose names fit."""
        return [spot for name, (kind, spot, *_) in enemies().items() if kind == "BatchSpawn" and pattern.fullmatch(name)]

    def make(self, name, **props):
        things = missions.script(self.place)
        key, thing = names(self.place)[name]
        return self.session.create_in_space(thing["Type"], {**missions.ids(things, key), **props}, missions.place(thing))

    def arrive(self, way):
        """He comes out of a gate."""
        session = self.session
        self.clear()
        self.quests.clear()
        self.detector.clear()
        self.sector = way[0]
        self.detector.arrive(time.monotonic())
        session.log(f"shifting gates: sector {way}")
        session.set_props(session.avatar_id, {"Trove_areaFlag": SECTORS[self.sector]})
        session.back = born(self.place, "出生点" + way)
        self.surprises.arrive()
        session.teleport(*session.back)

    def travel(self):
        """The gates between the sectors: their names say where they lead."""
        for name, (_, thing) in names(self.place).items():
            if thing["Type"] == "DoubleRadarPortal" and self.near(missions.place(thing), INTO) and not self.surprises.closed(name):
                self.arrive(re.search(r"→([ABC]\d)", name)[1])
                return

    def home(self):
        """Where he comes back to life: at the nearest point that is not too near."""
        spots = [tuple(missions.place(thing)) for name, (_, thing) in names(self.place).items()
                 if thing["Type"] == "TroveRebornPoint" and name[0] == self.sector and "团灭" not in name]
        far = [spot for spot in spots if not self.near(spot, 25.0)]
        if far:
            self.session.back = min(far, key=lambda spot: math.dist(spot, self.session.position)), self.session.yaw

    def finale(self):
        """The last part: twice as much of everything, and he can carry twice as much."""
        self.double = True
        self.session.set_props(self.data, {"doubleTime": self.ends})
        for eid in self.terminals:
            self.session.set_props(eid, {"Status_state": ACTIVE})
        self.session.entity_call("ShowTipsByMessageID", FINALE, eid=self.session.avatar_id)
        self.show()

    def finish(self):
        """The time is over: nobody stays, and what he still carries does not count."""
        self.clear()
        self.quests.clear()
        self.detector.clear()
        self.hunt.finish()
        self.surprises.finish()
        self.carried = 0
        self.show()
        for eid in self.terminals:
            self.session.remove_entity(eid)
        self.terminals = {}

    # ---- enemies ----
    def clear(self):
        for group in [*self.session.enemies.groups]:
            if group.name in ("trove", "target"):
                self.remove(group)
        self.standing, self.gone, self.target = {}, {}, None

    def remove(self, group):
        for enemy in group.members:
            self.session.monsters[enemy.eid] = 0.0
        self.session.enemies.remove(group)

    def people(self, now):
        """Groups come where he is, and go when he is far away."""
        session = self.session
        for name, group in [*self.standing.items()]:
            alive = [enemy for enemy in group.members if session.monsters.get(enemy.eid, 0) > 0]
            if not alive:
                del self.standing[name]
                self.gone[name] = now + AGAIN
            elif all(math.dist(enemy.pos, session.position) > GONE for enemy in alive):
                del self.standing[name]
                self.remove(group)
        room = CROWD - len(session.enemies.alive())
        for name, (spot, turn, elite, number) in sorted(groups(self.sector).items(), key=lambda one: math.dist(one[1][0], session.position)):
            if room < number or math.dist(spot, session.position) > SEES:
                break
            if name not in self.standing and now > self.gone.get(name, 0.0) and not self.near(spot, CLEAR):
                races = RACES[self.sector]
                race = races[sum(map(ord, name)) % len(races)]
                kinds = random.sample(who(race, True), int(elite)) + random.choices(
                    [kind for kind in who(race, False) if "Sniper" not in kind and "Rifle" not in kind], k=number - int(elite))
                self.standing[name] = session.enemies.come("trove", kinds, spot, math.radians(turn), None, {})
                room -= number
        if self.event == surprises.AMMO and self.target is None and now > self.next and targets(self.sector):
            prefab, spot, turn = min(targets(self.sector), key=lambda one: abs(math.dist(one[1], session.position) - 35.0))
            self.target = session.enemies.come("target", [prefab], spot, math.radians(turn), None, {}).members[0]

    def guard(self, spot, number):
        """A few enemies stand at a certain spot."""
        race = RACES[self.sector][0]
        kinds = random.choices([kind for kind in who(race, False) if "Sniper" not in kind and "Rifle" not in kind], k=number)
        self.standing[spot] = self.session.enemies.come("trove", kinds, spot, 0.0, None, {})

    def killed(self, enemy):
        """The player has killed an enemy."""
        if not self.data or not self.sector or time.time() > self.ends:
            return
        times = 2 if self.double else 1
        if self.hunt.killed(enemy):
            pass
        elif enemy is self.target:
            self.target, self.next = None, time.monotonic() + TARGET
            self.drop(PRIZE * times, enemy.pos)
            self.session.rewards.lay(rewards.HEAVY_AMMO, enemy.pos)
        else:
            times *= 2 if self.event == surprises.SPLIT else 1
            self.drop(WORTH["Elite" if enemy.prefab_id.endswith("_Elite") else "Normal"] * times + self.session.research.more(), enemy.pos)
        if not self.lesson:
            self.session.research.killed()

    # ---- Data ----
    def drop(self, number, spot, around=(0.5, 2.0)):
        """So much Data falls near a spot. around: at least and at most how many metres away."""
        for item, worth in ((LARGE, DATA[LARGE]), (PIECE, 1)):
            for _ in range(number // worth):
                turn, away = random.uniform(0, math.tau), random.uniform(*around)
                self.session.rewards.lay(item, (spot[0] + away * math.sin(turn), spot[1], spot[2] + away * math.cos(turn)))
            number %= worth

    def pick(self, item):
        """He has walked over some."""
        if item == anomaly.NUCLEUS:
            self.hunt.pick()
        elif self.data and time.time() < self.ends:
            before, self.carried = self.carried, min(self.most, self.carried + DATA[item])
            if self.carried == self.most > before:
                self.session.entity_call("ShowTipsByMessageID", FULL, eid=self.session.avatar_id)
            self.show()

    def show(self):
        """How much he carries: the client counts the stacks of a buff."""
        me, path = self.session.avatar_id, ["BuffLite_syncBuffData", CARRIED]
        if self.marked and self.carried:
            self.session.set_attr(me, ["BuffLite_detailBuffData", CARRIED, "maxStackNum"], self.most, gate.PROP_INT)
            self.session.set_attr(me, [*path, "stackNum"], self.carried, gate.PROP_INT)
        elif self.marked or self.carried:
            self.marked = bool(self.carried)
            for name, value in (("syncBuffData", {"cid": CARRIED, "buffID": CARRIED, "buffLevel": 1, "stackNum": self.carried,
                                                  "casterID": me.decode()}),
                                ("detailBuffData", {"cid": CARRIED, "maxStackNum": self.most, "startTime": time.time(), "endTime": -1.0,
                                                    "duration": -1.0, "effectInterval": 1.0, "targetID": me.decode()})):
                self.session.set_attr(me, ["BuffLite_" + name, CARRIED], value if self.carried else None)
        self.tell_score()

    def use(self, eid):
        """He has used a terminal: all that he carries is stored."""
        if eid in self.terminals and self.carried and self.near(self.terminals[eid], HAND):
            if not self.lesson:
                self.session.research.stored(self.carried, self.double)
            self.stored, self.carried = self.stored + self.carried, 0
            self.show()
        self.quests.use(eid)
        self.surprises.use(eid)
        if self.lesson:
            self.lesson.use(eid)

    def hit(self, eid):
        """Whether the player has hit something of the match that is no enemy."""
        return self.quests.hit(eid) or self.surprises.hit(eid) or self.hunt.hit(eid)

    def fallen(self):
        """He has died: some of his Data lies there."""
        self.hunt.fallen()
        self.surprises.put_down()
        if self.data and self.carried and self.session.position is not None:
            lost = min(LOST, self.carried)
            self.carried -= lost
            self.show()
            self.drop(lost, self.session.position)
