"""The Realm of the Nine: towers of rooms that one player goes through alone (DungeonCrawl in the client; docs/nine.md).

Tables of the client: DungeonCrawlData (the towers), DungeonCrawlGroupConfData (which pool of rooms each level has), DungeonCrawlLevelData (the
rooms of a pool), DungeonCrawlPerkData and DungeonCrawlPerkUpData (the pools of perks, and what a perk becomes when he takes it once more),
GameplayRewardData. Each room is a dungeon with a level script of its own: where he begins, the groups of enemies in waves, and the portal that
leads on. Who stands in them is worked out as in the missions (missions.cast).

A room is over when all its enemies are dead. Then the portal opens. On the way through it he chooses one of three perks, and is in the next
room. After the last one, with the boss, there is a hall where he gets his rewards."""
import functools
import math
import random
import re
import time

import combat
import gate
import gifts
import missions
import rewards
import strikes
import zones

# UConst.GameplayType: "Singularity: Order", twelve towers; "Singularity: Chaos", of which each run is another one; "The Expanse", four rows of
# twelve towers (DCRoleTowerData), each harder than the one before it
ORDER, CHAOS, EXPANSE = 2, 3, 4
NOW = "101"  # AbyssTowerData, by the time from which on: the towers of The Expanse that the client shows (DCHelper.GetAbyssTowerData)
ANY = 9991  # the pool of the rooms that are not fixed there (AbyssChallengeEnvData.customLevel)
DATA = "LabyrinthDataEntity"  # what has the state of a run
FIGHTING, CLEARED = 1, 2  # its stage (UConst.Dungeon)
OUTSIDE, INSIDE, CHOOSING, MOVING = -1, 0, 4, 5  # DungeonCrawl_teleportState (UConst.DCTeleportState)
OPEN = 2  # a portal (UConst.SpaceStateEffectType)
BOSS, CAPTURES = 9, (4, 44)  # UConst.DCLevelType: rooms where he captures something (zones.py)
# The chests in the hall: how their names begin (first clear, silver, gold), the kind of reward (GameplayRewardData), and how good one has to be.
# Each is there three times in the level script, "can be opened", "cannot" and "is open"
CHESTS = ("首通", "Normal", 0), ("银", "DC_BasicTower_Silver", 1), ("金", "DC_BasicTower_Gold", 2)
READY, SHUT, EMPTY = "可打开", "不能开", "已打开"
# Chaos: after some of the rooms there is a hall (levelRewardConf). In the last one is a chest; its names for Normal, Heroic and Adept. The
# script has two and three for the harder ones; why, we do not know. Then he can leave, begin again, or go to a boss, if the portal is there
DEGREES = "普通宝箱", "英雄宝箱1", "大师宝箱1"
TO_BOSS, TO_ROOM = "BOSS", "普通关"  # the two portals in it
DOORS = {"ExitDungeonEntity": 137, "DCChaosAgainEntity": 108}  # what they are used with (InteractData: "Leave", "tower, reset")
LIT = 2 << 16  # Status_state: the effect in the second one is on
BOSS_ODDS = 0.5, 0.25, 0.5  # ConstData.DC_CHAOS_BOSS_*: at first, so much more each time that he is not there, so much less when he was
CHOICES, BETTER = 3, 2  # perks to choose from: new ones, or after the rooms without a pool (-1) better forms of his own; both recorded
REFRESHES = 1  # per window, pending client verification
TIME, RAGE = 1, 2  # taskArgs (UConst.DCTaskArgs): seconds until the enemies are enraged, and from then on until he dies
FURY = 2.0  # so much harder they hit then. The client says it: "boosting combatant damage by 100%"
CROWD = 14  # enemies at a time. Of a greater wave the others come when these are dead; that is ours
SOLID = 40.0  # metres below everything in a room: there he has fallen out of it
PORTAL = "DungeonCrawlPortal"
SETUP = re.compile(r"塔\d+定制|【.*?】")  # "made for tower 1", "difficulty 4 only"
SCRAPPED = re.compile("作废|不刷|少刷|深渊|仅难度")  # groups that are not there any more, or only in other towers
# The wave of a group: "2-Knight", "cage 2-4", "second wave of melee 1", "22". "45-L-soldiers" come when the boss has 45 percent left
WAVE = re.compile(r"第?([一二三四五六])波|刷怪笼(\d)[-_]|(\d{1,3})(?=\D|$)")
SIGNS = {sign: number for number, sign in enumerate("零一二三四五六")}


def mode(gameplay):
    """Which of the three it is. None: none, or we do not have it."""
    found = combat.table("ActivityRuleData").get(str(gameplay), {}).get("gameplayType")
    if found == EXPANSE:
        return EXPANSE if str(gameplay) in expanse() and combat.table("AbyssChallengeEnvData") else None
    return found if found in (ORDER, CHAOS) else None


def expanse():
    return combat.table("AbyssTowerData").get(NOW, {})


@functools.lru_cache(None)
def tower(gameplay):
    """What the tables say about a tower. For The Expanse with what is different there: AbyssTowerData, and its row of AbyssChallengeEnvData."""
    data = combat.table("DungeonCrawlData").get(str(gameplay))
    if mode(gameplay) != EXPANSE:
        return data if mode(gameplay) else None
    more = expanse()[str(gameplay)]
    env = combat.table("AbyssChallengeEnvData")[str(more["challengeEnvs"][0])]
    fixed = {one["customLevel"]: one["customLevelPool"] for one in env["customLevel"]}
    perks = iter(env["perkpool"])  # one for each level but those with a fixed room
    return {**data, **more, "env": env["envID"], "pools": [fixed.get(level, ANY) for level in range(1, max(fixed) + 1)],
            "startPerkpool": [env["startPerkpool"]], "perkpool": [[-1 if level in fixed else next(perks, -1)] for level in range(1, max(fixed) + 1)],
            "scenes": [scene for scene, count in more["combatSceneId"] for _ in range(count)]}


def chaos(gameplay):
    return mode(gameplay) == CHAOS


def degree(gameplay):
    """How difficult Chaos is, from 0 to 2, as its scene says."""
    scene = re.match(r"Chaos(\d)", combat.table("ActivityRuleData")[str(gameplay)].get("combatSceneId", ""))
    return min(len(DEGREES), int(scene[1]) if scene else 1) - 1


def pause(gameplay, level):
    """The hall after a room of Chaos or The Expanse, or None. The one after the last room is endHall."""
    if mode(gameplay) == ORDER or level >= len(pools(gameplay)):
        return None
    return tower(gameplay)["levelRewardConf"].get(str(level), (None, None))[1]


def pools(gameplay):
    """The pool of rooms of each level. The last one is that of the boss."""
    data, groups = tower(gameplay), combat.table("DungeonCrawlGroupConfData")
    if "pools" in data:
        return data["pools"]
    return [pool for group in data["groupList"] for pool in groups[str(group)]["lpool"]] + [data["boosLpool"]]


def rooms(pool):
    return combat.table("DungeonCrawlLevelData").get(str(pool), {})


def draw(gameplay):
    """The rooms of a run. None of them comes twice, if there are enough; that is ours. In a tower of The Expanse they are always the same: it has
    a seed in the table. What the game drew with it we do not know."""
    found, dice = [], random.Random(tower(gameplay).get("seed"))
    for pool in pools(gameplay):
        good = {room: row for room, row in rooms(pool).items() if row["isUse"]} or rooms(pool)
        good = {room: row for room, row in good.items() if (pool, int(room)) not in found} or good
        found.append((pool, int(dice.choices(list(good), [row["weight"] for row in good.values()])[0])))
    return found


def wave(name):
    """In which wave a group comes. 1 if its name does not say it."""
    found = WAVE.match(SETUP.sub("", name).strip(" -"))
    if not found:
        return 1
    sign, cage, number = found.groups()
    if sign:
        return SIGNS[sign]
    number = cage or number
    return int(number[0]) if len(number) < 3 and number == found.string else int(number)


def parted(people):
    """A wave, in parts that are not too great."""
    count = math.ceil(len(people) / CROWD)
    return [people[at::count] for at in range(count)]


def crew(room):
    """Who stands in which group: ({group: kinds}, their names)."""
    things = missions.script(room)
    names = {key: thing["Edit"].get("editName") or key for key, thing in things.items()}
    groups = [key for key, thing in things.items() if thing["Type"] == "BatchSpawn" and missions.place(thing) and not SCRAPPED.search(names[key])]
    return missions.cast(room, things, sorted(groups, key=lambda key: (wave(names[key]), names[key])), [], names)


@functools.lru_cache(None)
def plan(room):
    """What happens in a room, as the story of a mission (prologue.Prologue): one fight for each wave. The waves in the room of a boss are his
    help, and come when he has lost some of his health."""
    things = missions.script(room)
    row = next((rows[str(room)] for rows in combat.table("DungeonCrawlLevelData").values() if str(room) in rows), None)
    if not row or not things:
        return []
    placed = {key: tuple(missions.place(thing)) for key, thing in things.items() if missions.place(thing) and any(missions.place(thing))}
    names = {key: things[key]["Edit"].get("editName") or key for key in placed}
    known = combat.table("BasePrefab/MonsterPrefab")
    groups = [key for key in placed if things[key]["Type"] == "BatchSpawn" and not SCRAPPED.search(names[key])]
    alone = [key for key in placed if things[key]["Type"] == "Monster" and things[key].get("PrefabID") in known]
    order = sorted(groups, key=lambda key: (wave(names[key]), names[key]))
    who = missions.cast(room, things, order, sorted(alone, key=lambda key: missions.rank([things[key]["PrefabID"]])), names)
    waves = {}
    for key, kinds in who.items():
        number = 0 if missions.is_boss(kinds) else wave(names[key])
        waves.setdefault(number, []).extend(missions.stand(kinds, placed[key], missions.turn(things, things[key])))
    start = entrance(room)
    if not start:
        return []
    floor = min(y for _, y, _ in placed.values()) - SOLID
    if row["levelType"] in CAPTURES and zones.points(room):
        return [{"go": missions.GO, "at": start[0], "range": 30, "back": start, "floor": floor}, {"zone": room}]
    story = [{"go": missions.GO, "at": start[0], "range": 30, "back": start, "floor": floor}]
    fights = [people for number in sorted(waves) for people in parted(waves[number])]
    if not fights:
        return []
    if row["levelType"] == BOSS and 0 in waves:
        helpers = fights[1:]
        first, last = missions.FIRST_HELP, missions.LAST_HELP
        return [*story, {"fight": missions.FIGHT, "enemies": fights[0], "help": [
            (first - (first - last) * number / max(1, len(helpers) - 1), people) for number, people in enumerate(helpers)]}]
    return story + [{"fight": missions.FIGHT, "enemies": people} for people in fights]


def entrance(room):
    """Where he begins in a room: (place, direction)."""
    things = missions.script(room)
    return next(((tuple(missions.place(thing)), math.radians(missions.turn(things, thing))) for thing in things.values()
                 if thing["Type"] == missions.BORN), None)


def scripts():
    """The level scripts of all rooms that the towers can have, for DRGATE_LEVELS (enemies.py)."""
    towers = [key for key in combat.table("DungeonCrawlData") if tower(key)]
    found = {int(room) for key in towers for pool in pools(key) for room in rooms(pool)} | {tower(key)["endHall"] for key in towers}
    found |= {pause(key, level) for key in towers for level in range(1, len(pools(key)))} - {None}
    return [name for room in sorted(found) for name in missions.names(room)]


def grown(root, own):
    """What the perk is when he takes it: the next form of the one that he has. None if there is no better one."""
    forms = combat.table("DungeonCrawlPerkUpData").get(root, {}).get("perkList") or [root]
    at = forms.index(own) + 1 if own in forms else 0
    return forms[at] if at < len(forms) else None


class Nine:
    """The run of a session's player. Saved in avatar["nine"]: by tower the best one ("records"), and what he wants to go on with later
    ("progress")."""
    def __init__(self, session):
        self.session, self.gifts = session, gifts.Gifts(session)
        self.leave()

    def leave(self):
        """He is not in a tower any more."""
        self.tower, self.rooms, self.level = None, [], 0  # level: from 1 on. The hall at the end is one more than there are rooms
        self.perks, self.choice, self.rolls = {}, {}, 0  # root -> the form that he has; what he can choose from
        self.total, self.deaths, self.revives = 0.0, 0, 0  # seconds in the rooms before, with those for each death
        self.data, self.portal, self.started, self.wait, self.done = None, None, 0.0, None, False
        self.late = False  # the time was up, and he is not back yet
        self.zone = None  # what he captures in this room (zones.Zone)
        # Chaos: he is in the hall after a room; the portal to the boss is there; he has begun again
        self.halt, self.boss, self.again = False, True, False
        self.chests, self.doors = {}, {}  # entity -> what is in it; entity -> its class
        self.gifts.reset()

    def saved(self, name):
        return self.session.avatar.setdefault("nine", {}).setdefault(name, {})

    def records(self):
        return self.saved("records")

    def progress(self):
        """For the client: where he can go on."""
        return {int(key): {"curLevel": one["level"]} for key, one in self.saved("progress").items()}

    def today(self):
        """The perks that one has in Chaos from the start: two, as the page shows, from the pools 901 and 999 (startPerkpool). Others each day;
        which ones is ours."""
        found, day = [], int(time.time() // 86400)
        for pool in "901", "999":
            some = sorted(set(combat.table("DungeonCrawlPerkData").get(pool, {})) - set(found))
            found += [random.Random(day).choice(some)] if some else []
        return found

    def props(self):
        """For the login."""
        found = {"record": {int(key): dict(one) for key, one in self.records().items()}, "teleportState": OUTSIDE, "perkChoseTime": 0.0,
                 "chosePerks": {}, "hasPerks": {}, "affixPerks": {}, "syncProgress": self.progress(), "curPerkRollCnt": 0,
                 "chaosDailyPerk": self.today(), "perkDamageRatio": 1.0,
                 "abyssRecord": self.climbed(), "abyssEnvDict": {int(key): tower(int(key))["env"] for key in expanse() if mode(key)}}
        return {"DungeonCrawl_" + name: value for name, value in found.items()}

    def tell(self, **props):
        self.session.set_props(self.session.avatar_id, {"DungeonCrawl_" + name: value for name, value in props.items()})

    def known(self, gameplay):
        """Whether we have what is needed for a tower."""
        return bool(tower(gameplay)) and all(any(plan(int(room)) for room in rooms(pool)) for pool in pools(gameplay))

    @property
    def room(self):
        """The dungeon that he is in or goes to."""
        if self.halt:
            return pause(self.tower, self.level)
        return self.rooms[self.level - 1][1] if self.level <= len(self.rooms) else tower(self.tower)["endHall"]

    @property
    def scene(self):
        """CombatSceneData: how hard this room is."""
        if self.tower is None:
            return None
        data = tower(self.tower)
        if "scenes" in data:
            return data["scenes"][min(self.level, len(data["scenes"])) - 1]
        if chaos(self.tower):
            scene = combat.table("ActivityRuleData")[str(self.tower)].get("combatSceneId", "")
            third = 2 if self.again else min(2, (self.level - 1) // 3)
            return data["chaosCombatSceneID"][degree(self.tower)][third] if re.fullmatch(r"Chaos[123]-1", scene) else scene
        return data["bossCombatSceneId"] if self.level >= len(self.rooms) else data.get(f"combatSceneId_{self.level}")

    # ---- from room to room ----
    def begin(self, gameplay, again=False):
        """He goes into a tower. The perks of its first pool are his from the start. again: he goes on where he has left it."""
        self.leave()
        data = tower(gameplay)
        self.tower, self.rooms, self.revives = int(gameplay), draw(gameplay), data["reviveTime"]
        if chaos(gameplay):
            self.perks = {root: root for root in self.today()}
        else:
            for pool in data.get("startPerkpool", []):
                self.perks.update({root: root for root in combat.table("DungeonCrawlPerkData").get(str(pool), {})})
        before = self.saved("progress").pop(str(gameplay), None) if again else None
        if before:
            self.rooms, self.perks = [tuple(one) for one in before["rooms"]], dict(before["perks"])
            self.total, self.deaths, self.revives = before["total"], before["deaths"], before["revives"]
            self.again = before.get("again", False)
        self.forget(gameplay)
        self.tell(hasPerks=self.perks, chosePerks={}, perkChoseTime=0.0)
        self.go(before["level"] if before else 1, bool(before and before.get("halt")))

    def keep(self):
        """He leaves, and wants to go on later, from the beginning of this room."""
        if self.tower and self.level <= len(self.rooms):
            self.saved("progress")[str(self.tower)] = {"level": self.level, "rooms": self.rooms, "perks": self.perks, "total": self.total,
                                                       "deaths": self.deaths, "revives": self.revives, "halt": self.halt, "again": self.again}
            gate.DB.save()
            self.tell(syncProgress=self.progress())

    def forget(self, gameplay):
        self.saved("progress").pop(str(gameplay), None)
        gate.DB.save()
        self.tell(syncProgress=self.progress())

    def go(self, level, halt=False):
        session, me = self.session, self.session.avatar_id.decode()
        self.level, self.data, self.portal, self.started, self.wait, self.done = level, None, None, 0.0, None, False
        self.late, self.halt, self.chests, self.doors, self.zone = False, halt, {}, {}, None
        self.gifts.reset()
        session.set_props(session.avatar_id, {"Dungeon_dgNo": self.room})
        session.enter_dungeon(self.room, entrance(self.room), gameplayID=self.tower, isMatchEnter=level == 1,
                              matchData={"gameplayID": self.tower, "avatarData": {me: {"id": me, "roleID": session.characters.role}}})

    def arrive(self):
        """He stands in a new place."""
        if self.tower is None:
            return
        if self.session.dungeon != self.room:
            self.tell(teleportState=OUTSIDE, hasPerks={}, chosePerks={}, perkChoseTime=0.0)
            self.leave()
            return
        inside, end = self.level <= len(self.rooms), len(self.rooms) - 1  # end: the last room before the boss
        data = tower(self.tower)
        groups = [list(one) for one in self.rooms] if "pools" in data else data["groupList"]
        if self.halt and self.level == end and chaos(self.tower):
            self.boss = self.luck()
        self.data = self.session.create_in_space(DATA, {
            "gameplayID": self.tower, "towerID": self.tower, "dungeonNo": self.room, "curLevel": self.level, "groupList": groups,
            "initReviveTime": data["reviveTime"], "reviveTime": self.revives, "totalTime": self.total, "taskArgs": self.limits(),
            "chaosLevel": self.level, "chaosDifficulty": degree(self.tower) + 1 if chaos(self.tower) else 0,
            "stage": FIGHTING, "startTime": 0.0, "endTime": time.time() + 1e6, "isDungeonStart": True, "playerAvatarCnt": 1,
            "avatarInfo": {self.session.avatar_id.decode(): self.session.strikes.player()}}, self.session.position)
        if any("zone" in step for step in plan(self.room)):
            self.zone = zones.Zone(self, self.room, zones.phases(self.room, lambda: crew(self.room), wave))
        last = self.halt and self.level == end and chaos(self.tower)
        self.furnish(last, inside)
        self.tell(teleportState=INSIDE, perkDamageRatio=self.gifts.ratio())
        self.session.entity_call("Match.MatchLoaded", eid=self.session.avatar_id)  # the loading screen closes
        if not inside or last:
            self.won()
        elif self.halt and mode(self.tower) == EXPANSE:
            self.earn()

    def furnish(self, last, inside):
        """The portal of the room, and in the halls of Chaos the ways out. last: it is the one before the boss."""
        things, after = missions.script(self.room), self.after()
        on, sign = mode(self.tower) != ORDER, (TO_BOSS if last else TO_ROOM) if self.halt and chaos(self.tower) else ""
        for key, thing in things.items():
            name, spot, ids = thing.get("Edit", {}).get("editName") or "", missions.place(thing), missions.ids(things, key)
            if thing["Type"] in DOORS and (last or not inside):
                eid = self.session.create_in_space(thing["Type"], {**ids, "Status_state": LIT, **strikes.usable(DOORS[thing["Type"]], 0, None)}, spot)
                self.doors[eid] = thing["Type"]
            elif thing["Type"] == PORTAL and (inside or on) and sign in name and (self.boss or not last):
                self.portal = self.session.create_in_space(PORTAL, {
                    **ids, "isEnable": OPEN if self.halt or not inside else 0, "nextLevelPoolNo": after[0], "nextDungeonNo": after[1]}, spot)

    def luck(self):
        """Whether the portal to the boss is there. He sees him more often when he was not there before."""
        first, more, less = BOSS_ODDS
        odds = self.saved("chaos").get("odds", first)
        there = random.random() < odds
        self.saved("chaos")["odds"] = max(0.0, odds - less) if there else min(1.0, odds + more)
        return there

    def after(self):
        """The next room: its pool and its dungeon."""
        hall = tower(self.tower)["endHall"]
        if not self.halt and (rest := pause(self.tower, self.level)):
            return rest, rest
        return self.rooms[self.level] if self.level < len(self.rooms) else (hall, hall)

    def limits(self):
        """The two countdowns of this room."""
        row = rooms(self.rooms[self.level - 1][0])[str(self.room)] if self.level <= len(self.rooms) and not self.halt else {}
        return {TIME: row["taskArgs"]["timeLimit"], RAGE: row["rageArgs"]["timeLimit"]} if row.get("taskArgs") and row.get("rageArgs") else {}

    @property
    def harder(self):
        """How much harder the enemies hit."""
        return FURY if self.started and not self.done and time.time() - self.started > self.limits().get(TIME, math.inf) else 1.0

    def start(self):
        """He has touched the screen: the time runs."""
        if self.data and not self.started:
            self.started, self.late = time.time(), False
            self.session.set_props(self.data, {"startTime": self.started, "levelStartTime": self.started})

    def cleared(self):
        """All enemies of the room are dead."""
        if self.done:
            return
        self.start()  # if he has not touched the screen yet: without a beginning the client counts from 1970
        self.done, now = True, time.time()
        self.total += now - self.started
        self.session.log(f"realm of the nine: tower {self.tower}, room {self.level} of {len(self.rooms)} is done")
        self.session.set_props(self.data, {"endTime": now})
        self.session.set_props(self.data, {"stage": CLEARED})
        if mode(self.tower) == EXPANSE:
            level, seconds = self.saved("expanse").get(str(self.tower), (0, math.inf))
            if self.level > level or self.level == level and self.total < seconds:
                self.saved("expanse")[str(self.tower)] = [self.level, self.total]
                gate.DB.save()
                self.tell(abyssRecord=self.climbed())
        if self.portal:
            self.session.set_props(self.portal, {"isEnable": OPEN})
        else:
            self.choose()

    def died(self):
        """It costs time, and one of so many tries."""
        if self.tower is None or not self.data:
            return
        times = tower(self.tower).get("dieAddTime") or [0.0]
        self.total += times[min(self.deaths, len(times) - 1)]
        self.deaths += 1
        self.revives -= 1
        self.session.set_props(self.data, {"totalTime": self.total, "reviveTime": max(0, self.revives)})
        if self.revives < 0:
            self.session.log("realm of the nine: lost")
            self.session.strikes.over = True
            self.session.entity_call("Dungeon.Failed", self.session.strikes.result(self.total, False), eid=self.session.avatar_id)

    # ---- the perks ----
    def offers(self, previous=()):
        """Three new ones of the perks of this level. After a room without a pool of its own: two of his, one step better.
        previous: those that he does not want, which only come again if there are not enough others."""
        found, levels = {}, tower(self.tower).get("perkpool") or [[]]
        if mode(self.tower) == ORDER and not self.halt and levels[self.level - 1:self.level] == [[-1]]:
            better = {root: form for root, own in self.perks.items() if (form := grown(root, own))}
            return {root: better[root] for root in sorted(better, key=lambda root: (root not in previous, random.random()))[-BETTER:]}
        for pool in [] if self.halt or self.again else levels[:1] if chaos(self.tower) else levels[self.level - 1:self.level]:
            for one in pool:
                for root, row in combat.table("DungeonCrawlPerkData").get(str(one), {}).items():
                    if mode(self.tower) == ORDER and (root in self.perks or row.get("frontPerk", root) not in {root, *self.perks}):
                        continue
                    if form := grown(root, self.perks.get(root)):
                        found[root] = form, row["weight"]
        # Prefer new options. A small pool can reuse old ones to fill the remaining slots.
        def priority(root):
            return root not in previous, random.random() ** (1 / max(1, found[root][1]))
        roots = sorted(found, key=priority)[-CHOICES:]
        return {root: found[root][0] for root in roots}

    def choose(self):
        """He flies through the portal. The window with the perks opens, if there are any after this room."""
        if self.tower is None or self.choice or self.wait or self.level > len(self.rooms):
            return
        self.rolls = 0
        self.choice = self.offers()
        if self.choice:
            self.tell(teleportState=CHOOSING, chosePerks=self.choice, curPerkRollCnt=0)
            self.tell(perkChoseTime=time.time())
        else:
            self.move()

    def refresh(self):
        """Replace the current offer without restarting the selection timer."""
        if not self.choice or self.rolls >= REFRESHES:
            return
        choices = self.offers(self.choice)
        if not choices or choices == self.choice:
            return
        self.choice = choices
        self.rolls += 1
        self.tell(chosePerks=choices, curPerkRollCnt=self.rolls)

    def select(self, root):
        if root in self.choice:
            self.perks[root] = self.choice[root]
            self.session.set_attr(self.session.avatar_id, ["DungeonCrawl_hasPerks", root], self.perks[root])
            self.move()

    def move(self):
        self.choice = {}
        self.tell(perkChoseTime=0.0, chosePerks={}, teleportState=MOVING)
        self.wait = time.monotonic() + 1.0

    def tick(self, now):
        """Ten times a second."""
        self.gifts.tick(now)
        if self.zone and self.zone.tick(now):
            self.zone = None
            for enemy in self.session.enemies.alive():
                self.session.enemies.vanish(enemy)
            self.cleared()
        if self.wait and now > self.wait:
            if not self.halt and pause(self.tower, self.level):
                self.go(self.level, True)
            else:
                self.go(self.level + 1)
        elif self.started and not self.done and not self.session.combat.dead and (
                time.time() - self.started > sum(self.limits().values() or [math.inf])):
            self.session.log("realm of the nine: the time is up")
            self.started, self.late = 0.0, True
            self.session.combat.show(hp=0.0, shield=0.0)
            self.session.combat.die(None, self.session.back or entrance(self.room))
        elif self.late and not self.session.combat.dead:
            self.start()  # he is back, and so are the countdowns

    # ---- the end ----
    def won(self):
        """He is in the hall. The faster he was the more he gets: once for the first time, for silver and for gold, and something each time."""
        session, ways = self.session, combat.table("GameplayRewardData").get(str(self.tower), {})
        if chaos(self.tower):
            self.through(ways)
            return
        if mode(self.tower) == EXPANSE:
            session.log(f"realm of the nine: tower {self.tower} won in {self.total:.0f} s")
            session.set_props(self.data, {"stage": CLEARED, "isFinish": 1})
            session.entity_call("Dungeon.Succeed", session.strikes.result(self.total), eid=session.avatar_id)
            self.earn()
            session.season.won(self.tower, self.total)
            session.quests.won_strike(self.tower)
            return
        limits, seconds, best = tower(self.tower).get("scoreTime") or [0.0, 0.0], self.total, self.records().get(str(self.tower))
        score = sum(seconds <= limit for limit in limits[:2])  # 2: gold, 1: silver
        found = [(ways.get(kind, {}).get("default" if best or worth else "first_replace") or {}).get("rewardID") for _, kind, worth in CHESTS]
        self.records()[str(self.tower)] = {"levelRecord": len(self.rooms), "finishScore": max(score, (best or {}).get("finishScore", 0)),
                                           "finishTime": min(seconds, (best or {}).get("finishTime", math.inf))}
        gate.DB.save()
        session.log(f"realm of the nine: tower {self.tower} won in {seconds:.0f} s")
        session.set_attr(session.avatar_id, ["DungeonCrawl_record", self.tower], self.records()[str(self.tower)], gate.PROP_AMAP)
        session.set_props(self.data, {"stage": CLEARED, "isFinish": 1})
        session.entity_call("Dungeon.Succeed", session.strikes.result(seconds), eid=session.avatar_id)
        for (sign, kind, worth), reward in zip(CHESTS, found):
            self.chest(sign, kind, reward, SHUT if score < worth else EMPTY if not reward or self.had(reward) else READY)
        session.season.won(self.tower, seconds)
        session.quests.won_strike(self.tower)

    def earn(self):
        """The chest in a hall of The Expanse, one for every third room and one behind the boss. Each is his only once."""
        level = min(self.level, len(self.rooms))
        ways = combat.table("GameplayRewardData").get(str(self.tower), {}).get("Normal", {})
        reward = ways.get(f"abyss_lv_{level}", {}).get("rewardID")
        self.chest("", "Normal", reward, EMPTY if not reward or self.had(reward) else READY)

    def climbed(self):
        """For the client: how far he has come in the towers of The Expanse, [level, 0, seconds]. Those that are not in it are closed: he needs
        the one before."""
        found, best = {}, self.saved("expanse")
        for row in combat.table("DCRoleTowerData").values():
            for gameplay in row["gameplayList"]:
                level, seconds = best.get(str(gameplay), (0, 0.0))
                found[gameplay] = [level, 0, seconds]
                if not mode(gameplay) or level < len(pools(gameplay)):
                    break
        return found

    def through(self, ways):
        """The same for Chaos: he is in its last hall, or behind the boss."""
        session = self.session
        session.set_props(self.data, {"stage": CLEARED, "isFinish": 1})
        self.chest(DEGREES[degree(self.tower)] if self.halt else "", "Normal", ways["Normal"]["default"]["rewardID"], READY)
        if self.halt:
            session.log(f"realm of the nine: tower {self.tower} won in {self.total:.0f} s")
            session.season.won(self.tower, self.total)
            session.quests.won_strike(self.tower)

    def once_more(self):
        """He begins again, with other rooms. The game says: with the abilities that he has, there are no more gifts of the Nine, and the enemies
        do not become stronger."""
        if self.tower and chaos(self.tower) and (self.halt or self.level > len(self.rooms)):
            self.rooms, self.again, self.total = draw(self.tower), True, 0.0
            self.go(1)

    def had(self, reward):
        """Whether he can never have it again."""
        control, most, refresh = rewards.limit(reward) or (None, 0, None)
        return rewards.COUNTS.get(refresh) == "lifeCounts" and self.session.rewards.counts("lifeCounts").get(str(control), (0,))[0] >= most

    def chest(self, sign, kind, reward, state):
        """One in the hall. Without the level script he gets what is in it at once."""
        session, things = self.session, missions.script(self.room)
        key = next((key for key, thing in things.items() if thing["Type"] == missions.CHEST and (
            name := thing["Edit"].get("editName") or "").startswith(sign) and (state in name or mode(self.tower) != ORDER)), None)
        if key is None:
            if state == READY:
                session.rewards.won(self.tower, reward)
            return
        props = {**strikes.CHEST, "gameplayRewardType": kind, "GuideUI_avatars": [session.avatar_id.decode()]} if state == READY else {
            "Status_state": strikes.OPENED if state == EMPTY else strikes.CLOSED}
        eid = session.create_in_space(missions.CHEST, {**missions.ids(things, key), **props}, missions.place(things[key]))
        if state == READY:
            self.chests[eid] = reward, f"{things[key]['script']}_{key}"
            session.set_attr(session.avatar_id, ["Dungeon_canPickReward", self.chests[eid][1]], [eid.decode()])

    def use(self, eid):
        """He opens a chest, or uses a way out of a hall of Chaos."""
        if eid in self.doors:
            self.session.log("realm of the nine: " + self.doors[eid])
            if self.doors[eid] == "DCChaosAgainEntity":
                self.once_more()
            else:
                self.session.strikes.exit()
            return
        if eid in self.chests:
            reward, name = self.chests.pop(eid)
            self.session.set_props(eid, {"Status_state": strikes.OPENED, "GuideUI_visible": 0})
            self.session.set_attr(self.session.avatar_id, ["Dungeon_canPickReward", name], None)
            self.session.rewards.won(self.tower, reward, eid)


class Handlers:
    """The client's calls about the Realm of the Nine, for GateSession."""
    def cs_TimeStart(self, eid, *rest):
        self.nine.start()

    def cs_DungeonCrawl__StartPerkChose(self, eid, *rest):
        self.nine.choose()

    def cs_DungeonCrawl__EnterPortal(self, eid, portal, *rest):
        self.nine.choose()

    def cs_DungeonCrawl__RollPerk(self, eid, *rest):
        self.nine.refresh()

    def cs_DungeonCrawl__SelectPerk(self, eid, root, *rest):
        self.nine.select(root)

    def cs_DungeonCrawl__OnPlayerExitDungeon(self, eid, later=False, *rest):
        if later:
            self.nine.keep()
        self.strikes.exit()

    def cs_DungeonCrawl__RestoreProgress(self, eid, gameplay, *rest):
        self.strikes.match(gameplay, again=True)

    def cs_DungeonCrawl__ClearProgress(self, eid, gameplay, *rest):
        self.nine.forget(gameplay)

    def cs_DungeonCrawl__ChaosAgain(self, eid, *rest):
        self.nine.once_more()

    def cs_DungeonCrawl__ExitToHaven(self, eid, *rest):
        self.strikes.exit()
