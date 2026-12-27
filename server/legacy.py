"""Legacy (Activities > Adventures, docs/legacy.md): clusters and enemies leave detritus. The player picks it up and brings it to the
Sentinel's Piece in the middle of the square. With some of it a portal opens there, to a room with a boss, who has much more. When he has brought
all that is needed, there is a chest.

The level script (Legacy_Sewer_mix) has the clusters, the places of the enemies, the rooms, the portals, the thieves and the chests, and by
"怪物范例" which enemies there are. How much something leaves, and what comes when, is from a recording of the Arc form."""
import asyncio
import functools
import math
import random
import re
import time

import combat
import enemies
import gate
import gifts
import ground
import missions
import prey

TYPE = 9  # ActivityRuleData.gameplayType
ENTITY = "LegacyDataEntity"
BEFORE, COLLECTING, AFTER, OVER = range(4)  # UConst.LegacyDungeonStatus
ITEM = 9200014  # detritus on the ground
MOST = 60  # so much he can carry (ItemData.pickupCap)
STORE = "巨像碎片"  # the Sentinel's Piece that he brings it to
ENTRANCE, CAMP = "入口雷达", "复活点2"  # where the square begins, and where he comes back to life there
POINTS = {1: (35, 180), 2: (50, 230)}  # with how much the portal opens, and how much he needs, by difficulty (ConstData.LEGACY_SCORE_THRES)
WORTH = {"Normal": 1, "Elite": 6, "boss": 10, "thief": 5, "cluster": 3}  # what they leave. The boss does it twice: at half of his health, and dead
WAIT, FEW = 3.2, 5  # so many seconds after no more than so many enemies are left, others come. Once the portal was open: after the last one
SOLDIERS, LEADERS, LATER, GUARDS = 8, 1, 4, 3  # in a wave, with one of them a sniper; the elites in it, later on, and in a room
FIRST, NEW, GROWN = 2, 2, 4  # clusters at first, with each wave, and with each once the portal was open; in a room all of its places have one
OPEN = 75.0  # seconds that the portal is open
THIEVES, LOOT = 2, (9.5, 15.0)  # so many at a time. While they are there two more clusters come, after so many seconds
STEALS = 1.5  # seconds until a thief has taken one more; ours
NEAR, INTO, AWAY = 6.0, 2.5, 15.0  # metres: from the Sentinel's Piece, a portal, and the chest; ours
STARTED, ENTRY, RAID, SAFE = "ts01055", "ts01083", "ts01077", "ts01078"  # messages
SCRIPT = "TID_ETS_Legacy_Sewer_mix_NOD."  # what to do, on the left of the screen
FIND = {"text": SCRIPT + "vk38WWMxdDn4eLFoUc5ZRU", "title": "TID_ReusableTerms_7t"}
FILL = {"text": SCRIPT + "FZZxXirQ2BUKKJWJYhJnkN", "title": "TID_ReusableTerms_6e"}
SIDES, ROOMS = {"L": "1|WL", "M": "2|WM", "R": "3|WR"}, ("RL", "RM", "RR")  # of the square; the numbers are those of the clusters
# Where he comes into a room, back out of it, and to the chest: (spot, direction). That of RR, WAY_BACK and END are recorded; for the other
# two rooms it is what stands there
ENTRIES = {"RL": "普通-Hive-RL-1", "RM": "精英-Hive-RM-3", "RR": ((-155.3, 13.6, 109.1), 0.11)}
WAY_BACK, END = ((-34.4, 12.0, -47.1), 6.15), ((-37.1, 12.0, -18.7), 3.27)
# How a cluster looks, and how it breaks (BaseModel "Legacy晶簇"), and its element (RoleData.elementType). Which kind it is only its name says
LOOKS = {"电弧": ("e30915", "e30916", 1), "烈日": ("e30919", "e30920", 2), "虚空": ("e30923", "e30924", 3),
         "光能": (None, None, None)}
PURE = {"charid": "s4140", "sunshinePrefabID": "Legacywuxianzhishuijing"}  # the one without an element has a model of its own
SHAPE = {"charid": "s3127", "configureRBData": True, "shapeType": 1, "shapeArgs": [0.64, 0.0, 0.0], "shapeOffset": [0.0, 0.1, 0.0],
         "scaleVec3": [1.0, 1.0, 1.0], "canBeHarmedByMelee": True, "playDestroyEffectOnBroken": True}  # that of the clusters without a prefab
ACTIVE, BROKEN = 2, 3  # Status_state (UConst.SceneEntityStatus)
RACES = {"fallen": "Fallen", "cabal": "Cabal", "hive": "Hive"}  # ActivityRuleData.challengeInfoNew: names of the level script
ELEMENTS = {"arc": "电弧", "solar": "烈日", "void": "虚空"}
LIGHT = "光能"
SORTS = "普通", "狙击", "精英", "头目"  # kinds of groups
SOFT = 0.1  # a cluster has so much of the health of a soldier


def dungeon(gameplay):
    """That of an activity, if we have its level script."""
    rule = combat.table("ActivityRuleData").get(str(gameplay), {})
    place = next(iter(rule.get("dungeonList") or []), None) if rule.get("gameplayType") == TYPE else None
    return place if combat.table("DungeonData").get(str(place), {}).get("dataEntity") == ENTITY and missions.script(place) else None


def scripts():
    """For DRGATE_LEVELS (enemies.py)."""
    return missions.names(320101)


def folders(things, thing):
    """What it is in, from the inside."""
    while thing := things.get(thing["Edit"].get("parent")):
        yield thing["Edit"].get("editName") or ""


@functools.lru_cache(None)
def things(place):
    """{name: (type, spot, direction in degrees, prefab, what it is in)}"""
    all_ = missions.script(place)
    return {thing["Edit"].get("editName"): (thing["Type"], missions.place(thing), missions.turn(all_, thing), thing.get("PrefabID"),
                                            " ".join(folders(all_, thing))) for thing in all_.values() if missions.place(thing)}


@functools.lru_cache(None)
def who(place, race):
    """Which enemies there are of each sort: {sort: prefabs}."""
    found = {sort: [] for sort in SORTS}
    for name, (kind, _, _, prefab, around) in things(place).items():
        if kind == "Monster" and f"{race} 怪物范例" in around:
            found[next((sort for sort in ("精英", "头目") if sort in name), "狙击" if re.search("狙击|辅助", name) else "普通")].append(prefab)
    found["狙击"] = found["狙击"] or found["普通"]
    return found


@functools.lru_cache(None)
def groups(place, race, area):
    """The groups of a side of the square, or of a room: {sort: [(spot, direction)]}."""
    found = {sort: [] for sort in SORTS}
    for name, (kind, spot, turn, _, _) in things(place).items():
        if kind == "BatchSpawn" and re.fullmatch(rf"({'|'.join(SORTS)})-{race}-{area}-\d+", name):
            found[name[:2]].append((tuple(spot), turn))
    return found


@functools.lru_cache(None)
def clusters(place, area):
    """Those of a side of the square, or of a room: {spot: [names]}. At each spot there is one for each element, and one without."""
    found = {}
    for name, (kind, spot, *_) in things(place).items():
        if kind == "LegacyDestructibleCrystal" and re.fullmatch(rf"({'|'.join(LOOKS)})水晶-({SIDES.get(area, area)})-\d+", name):
            found.setdefault(tuple(round(v) for v in spot), []).append(name)
    return found


def start(place):
    """Where he begins: (place, direction)."""
    return next((tuple(spot), math.radians(turn)) for kind, spot, turn, *_ in things(place).values() if kind == missions.BORN)


class Legacy:
    """The run of a session's player."""
    def __init__(self, session):
        self.session = session
        self.leave()

    def leave(self):
        self.data, self.plan, self.until = None, None, 0.0
        self.place, self.race, self.stage, self.side = None, None, BEFORE, None  # side: of the last wave
        self.carried, self.stored, self.most = 0, 0, 0  # most: what he has ever had
        self.clusters = {}  # entity -> [spot, element, health]
        self.kind = LIGHT  # that of the clusters with an element
        self.boss, self.halved, self.inside = None, False, False
        self.thieves = {}  # who steals -> [the area where, when he takes more (None: he is not there yet)]
        self.stolen, self.loot, self.quiet = 0, [], None  # loot: when a cluster comes; quiet: since when there are few enemies

    @property
    def rule(self):
        return combat.table("ActivityRuleData").get(str(self.session.strikes.gameplay), {})

    @property
    def points(self):
        return POINTS.get(self.rule.get("difficulty"), POINTS[1])

    @property
    def box(self):
        """The name of the chest."""
        return f"关底宝箱-{self.race}-1"

    def run(self):
        """The properties of its data entity, for the beginning."""
        return {"stage": BEFORE, "roomAvailable": 1, "stageTimeout": 0, "stealing": 0, "collect": 0, "totalCollect": 0,
                "maxCollect": 0, "collectorID": "", "effectLvl": 0, "stolenNumber": 0}

    def tell(self, **props):
        self.session.set_props(self.data, props)

    def begin(self, data):
        self.leave()
        self.data, self.place = data, self.session.dungeon
        info = self.rule.get("challengeInfoNew") or [*RACES, *ELEMENTS]  # an activity has one race and one element, a playlist more, in this order
        self.race, self.kind = random.choice(list(zip([RACES[name] for name in info if name in RACES],
                                                      [ELEMENTS[name] for name in info if name in ELEMENTS])))
        self.plan, self.until = self.game(), time.monotonic() + 1.0

    def tick(self, now):
        if self.plan and now >= self.until:
            self.until = now + next(self.plan, math.inf)

    def spot(self, name):
        return tuple(things(self.place)[name][1])

    def near(self, name, metres):
        return self.session.position is not None and math.dist(self.session.position, self.spot(name)) < metres

    # ---- the course ----
    def game(self):
        session, strikes = self.session, self.session.strikes
        for a, b in ground.lanes([spot for kind, spot, *_ in things(self.place).values() if kind in ("BatchSpawn", "Monster", missions.BORN)]):
            session.enemies.ground.learn(a, b, 1)
        strikes.create("DropItemCollectEntity", STORE, Status_state=ACTIVE)
        self.tell(collectorID=strikes.things[STORE].decode())
        session.back = start(self.place)
        for spot, turn in self.first():
            self.come([who(self.place, self.race)["普通"][0]] * 2, spot, turn)
        self.grow(clusters(self.place, "O"), FIRST)
        strikes.tell(FIND)
        while not self.stored:  # it begins with the first detritus that he brings
            yield 0.3
            if self.near(CAMP, 25.0):
                session.back = self.spot(CAMP), math.radians(things(self.place)[CAMP][2])
            self.bring()
        self.stage = COLLECTING
        self.tell(stage=COLLECTING)
        self.notify(STARTED)
        strikes.tell_done()
        self.show()
        yield 1.0
        strikes.tell(FILL)
        self.wave(LEADERS, NEW)
        yield from self.collect(lambda: self.stored >= self.points[0], FEW, LEADERS, NEW)
        if self.stored < self.points[-1]:
            yield 1.4
            yield from self.visit(random.choice(ROOMS))
            waves = 0
            while self.stored < self.points[-1]:
                self.wave(LATER, GROWN)
                yield from self.collect(lambda: self.stored >= self.points[-1] or self.idle(0))
                waves += 1
                if waves % 2 and self.stored and self.stored < self.points[-1]:
                    self.raid()
        self.stage = OVER
        self.clear()
        self.show()
        strikes.tell_done()
        self.tell(stage=AFTER, stealing=0)
        self.tell(stage=OVER)
        session.log(f"legacy: {self.stored} stored")
        while session.combat.dead:
            yield 0.5
        yield 1.5
        strikes.won()
        if not self.near("结尾是否传送判定范围", AWAY):
            yield 2.7
            yield from self.transmat(*END)

    def first(self):
        """The two groups that stand there when he arrives."""
        return [(tuple(spot), turn) for name, (kind, spot, turn, *_) in things(self.place).items()
                if kind == "BatchSpawn" and re.fullmatch(rf"初始怪-{self.race}-\d", name)]

    def notify(self, message):
        self.session.entity_call("ScreenNotify", message, eid=self.session.avatar_id)

    def idle(self, few):
        """Whether there have been only a few enemies for some time."""
        if len(self.session.enemies.alive()) - len(self.thieves) > few:
            self.quiet = None
        elif self.quiet is None:
            self.quiet = time.monotonic()
        return self.quiet is not None and time.monotonic() > self.quiet + WAIT

    def collect(self, enough, few=None, leaders=0, new=0):
        """He brings detritus until it is enough. few: with no more than so many enemies the next wave comes."""
        while not enough():
            if few is not None and self.idle(few):
                self.wave(leaders, new)
            self.session.enemies.hunt()
            self.steal(time.monotonic())
            if not self.inside:
                self.bring()
            yield 0.3

    def bring(self):
        if self.carried and self.near(STORE, NEAR) and not self.session.combat.dead:
            self.store()

    def come(self, prefabs, spot, turn):
        for prefab, place, turned in missions.stand(prefabs, spot, turn):
            self.session.enemies.come("legacy", [prefab], place, math.radians(turned), None, {})

    def wave(self, leaders, new, room=None):
        """Enemies on another side of the square, or in a room, and clusters."""
        self.quiet = None
        if not room:
            self.side = random.choice([side for side in SIDES if side != self.side])
        area = room or self.side
        found, kinds, soldiers = groups(self.place, self.race, area), who(self.place, self.race), SOLDIERS
        for spot, turn in found["狙击"][:1]:
            self.come([random.choice(kinds["狙击"])], spot, turn)
            soldiers -= 1
        spots = random.sample(found["普通"], len(found["普通"]))
        for number, (spot, turn) in enumerate(spots):
            self.come(random.choices(kinds["普通"], k=len(range(number, soldiers, len(spots)))), spot, turn)
        spots = found["精英"] + (found["头目"] if not room else [])
        for spot, turn in random.sample(spots, min(leaders, len(spots))):
            self.come([random.choice(kinds["精英"])], spot, turn)
        self.grow(clusters(self.place, area), new)

    def transmat(self, spot, yaw):
        session = self.session
        session.entity_call("SFX.PlayScreenEffectByServer", "teleportScreenEffect", "e30248", -1, eid=session.avatar_id)
        yield 0.5
        session.teleport(spot, yaw)
        yield 1.5

    def visit(self, room):
        """The portal opens for a time, to a room with a boss. The one in the room brings him back whenever he wants."""
        session, before, until = self.session, self.session.back, time.monotonic() + OPEN
        entry = ENTRIES[room]
        if isinstance(entry, str):
            entry = self.spot(entry), math.radians(things(self.place)[f"传送门范围{room}"][2])
        for enemy in session.enemies.alive():
            session.enemies.vanish(enemy)
        self.portal("M", True)
        self.portal(room, True)
        self.tell(stageTimeout=int(time.time() + OPEN), roomAvailable=1)
        self.notify(ENTRY)
        session.log(f"legacy: room {room}")
        name = random.choice([name for name, (kind, _, _, prefab, _) in things(self.place).items()
                              if kind == "Monster" and re.fullmatch(rf"首领.+-{room}-\d", name) and f"_{self.race}_" in prefab])
        _, spot, turn, prefab, _ = things(self.place)[name]
        self.boss, self.halved = session.enemies.come("legacy", [prefab], spot, math.radians(turn), None, {}).members[0], False
        self.wave(GUARDS, math.inf, room)
        while self.stored < self.points[-1] and (self.inside or self.boss and time.monotonic() < until):
            if self.near(f"传送门范围{room}" if self.inside else "传送门范围M", INTO):
                self.inside = not self.inside
                session.back = entry if self.inside else before
                yield from self.transmat(*(entry if self.inside else WAY_BACK))
                if not self.inside and not self.boss:
                    break
            if self.boss is None:
                self.tell(roomAvailable=0)
                self.portal("M", False)
            self.steal(time.monotonic())
            self.session.enemies.hunt()
            if not self.inside:
                self.bring()
            yield 0.3
        self.tell(roomAvailable=0)
        self.portal("M", False)
        self.portal(room, False)
        self.boss, self.inside, session.back = None, False, before
        self.clear()

    def portal(self, name, on):
        for number in (1, 2, 3):
            effect, strikes = f"传送门特效{name}{number}", self.session.strikes
            if on:
                strikes.create("SceneEffect", effect)
            elif effect in strikes.things:
                self.session.remove_entity(strikes.things.pop(effect))

    def clear(self):
        """He goes to another place, or it is over: nobody stays here."""
        for eid in [*self.clusters]:
            self.shatter(eid)
        for enemy in self.session.enemies.alive():
            self.session.enemies.vanish(enemy)
        self.thieves_gone()

    def grow(self, places, number):
        """New clusters where there are none."""
        taken = {spot for spot, *_ in self.clusters.values()}
        free = [spot for spot in places if spot not in taken]
        for spot in random.sample(free, min(number, len(free))):
            names, strikes = places[spot], self.session.strikes
            # The recorded run in the first difficulty had only those without an element. That the other one has both is ours
            kinds = (LIGHT, self.kind) if self.rule.get("difficulty") == 2 else (LIGHT,)
            name = random.choice([name for name in names if name[:2] in kinds] or names)
            idle, breaks, element = LOOKS[name[:2]]
            health = SOFT * combat.health(who(self.place, self.race)["普通"][0], self.session.combat.scene, self.session.combat.level)
            strikes.create("LegacyDestructibleCrystal", name, Status_state=ACTIVE, maxhp=health, hp=health, camp=3, **{
                **SHAPE, **(PURE if element is None else {"canReportIdleEffectID": idle, "customDestroyEffect": breaks})})
            self.clusters[strikes.things.pop(name)] = [spot, element, health]

    def hit(self, eid, damage):
        """Whether the player has hit a cluster. One with an element needs the same: the client says so. damage: a function; None: it was an
        ability, and that is enough."""
        if eid not in self.clusters:
            return False
        cluster = self.clusters[eid]
        spot, element, health = cluster
        gear = damage and self.session.equipped.get(self.session.slot)
        if element in (None, gifts.element(self.session, gear and gear[1])):
            cluster[2] = health = health - damage(who(self.place, self.race)["普通"][0]) if damage else 0.0
            if health <= 0:
                self.leave_there(WORTH["cluster"], spot)
                self.shatter(eid)
            else:
                self.session.set_props(eid, {"hp": health})
        return True

    def shatter(self, eid):
        del self.clusters[eid]
        self.session.set_props(eid, {"hp": 0.0, "Status_state": BROKEN})
        asyncio.get_running_loop().call_later(3, self.session.remove_entity, eid)

    # ---- the thieves ----
    def raid(self):
        """Two thieves go to the Sentinel's Piece and take from it, until they are killed."""
        found = [name for name, (_, _, _, prefab, around) in things(self.place).items()
                 if "偷块怪" in around and f"_{self.race}_" in (prefab or "")]
        areas = [name for name, (kind, *_) in things(self.place).items() if kind == "LegacyThiefArea"]
        for name, area in zip(random.sample(found, min(THIEVES, len(found))), areas):
            _, spot, turn, prefab, _ = things(self.place)[name]
            thief = self.session.enemies.come("thief", [prefab], spot, math.radians(turn), None, {}).members[0]
            thief.led = True
            self.thieves[thief] = [area, None]
            self.session.strikes.create("LegacyThiefArea", area)
        self.loot = [time.monotonic() + seconds for seconds in LOOT]
        self.notify(RAID)

    def steal(self, now):
        session = self.session
        if self.boss and not self.halved and session.monsters.get(self.boss.eid, 0) < session.full.get(self.boss.eid, 0) / 2:
            self.halved = True
            self.leave_there(WORTH["boss"], self.boss.pos)
        if self.loot and self.thieves and now >= self.loot[0]:
            del self.loot[0]
            self.grow(clusters(self.place, "T"), 1)
        for thief, state in self.thieves.items():
            area, again = state
            if again is None:
                at = self.spot(area)
                if math.dist(thief.pos, at) < 2.0:
                    session.set_props(session.strikes.things[area], {"Status_state": ACTIVE, "monsterID": thief.eid.decode()})
                    state[1] = now + STEALS
                    self.tell(stealing=1)
                elif not thief.way:  # he has just come, or has seen the player
                    session.enemies.walk(thief, session.enemies.ground.way(thief.pos, at) or [list(at)], enemies.RUN)
            elif now >= again and self.stored:
                state[1], self.stored, self.stolen = now + STEALS, self.stored - 1, self.stolen + 1
                self.tell(collect=self.stored, totalCollect=self.stored + self.carried, stolenNumber=self.stolen)

    def thief_gone(self, thief):
        area, again = self.thieves.pop(thief)
        if area in self.session.strikes.things:
            self.session.remove_entity(self.session.strikes.things.pop(area))
        if again and not any(state[1] for state in self.thieves.values()):
            self.tell(stealing=0)
        if not self.thieves:
            self.stolen, self.loot = 0, []
            self.tell(stealing=0, stolenNumber=0)

    def thieves_gone(self):
        for thief in [*self.thieves]:
            if self.session.monsters.get(thief.eid, 0) > 0:
                self.session.enemies.vanish(thief)
            self.thief_gone(thief)

    # ---- detritus ----
    def leave_there(self, number, spot):
        for _ in range(number):
            turn, away = random.uniform(0, math.tau), random.uniform(0.5, 2.5)
            self.session.rewards.lay(ITEM, (spot[0] + away * math.sin(turn), spot[1], spot[2] + away * math.cos(turn)))

    def killed(self, enemy):
        """The player has killed an enemy."""
        if self.data is None or self.stage not in (BEFORE, COLLECTING):
            return
        if enemy is self.boss:
            self.leave_there(WORTH["boss"] * (1 if self.halved else 2), enemy.pos)
            self.boss = None
        elif enemy in self.thieves:
            self.leave_there(WORTH["thief"] + self.stolen, enemy.pos)
            self.thief_gone(enemy)
            if not self.thieves:
                self.notify(SAFE)
        else:
            self.leave_there(WORTH.get(prey.tier(enemy.prefab_id)[1], WORTH["Elite"]), enemy.pos)

    def pick(self):
        """He has walked over some."""
        if self.stage in (BEFORE, COLLECTING) and self.carried < MOST:
            self.carried += 1
            self.most = max(self.most, self.stored + self.carried)
            self.show()
            self.tell(totalCollect=self.stored + self.carried, maxCollect=self.most)

    def store(self):
        number, self.carried = self.carried, 0
        self.stored += number
        self.show()
        self.tell(collect=self.stored, totalCollect=self.stored)
        self.session.entity_call("OnPlayerStore", self.session.avatar_id.decode(), number, eid=self.data)

    def show(self):
        """How much he carries, on the left of the screen."""
        me, name = self.session.avatar_id, "Task_etsResourceData"
        if self.stage != COLLECTING:
            self.session.set_attr(me, [name, "nodeID"], "", gate.PROP_STR)
            return
        for key, value, oper in (("name", "", gate.PROP_STR), ("icon", combat.table("ItemData")[str(ITEM)]["icon"], gate.PROP_STR),
                                 ("limit", MOST, gate.PROP_INT), ("value", self.carried, gate.PROP_INT), ("nodeID", STORE, gate.PROP_STR)):
            self.session.set_attr(me, [name, key], value, oper)
