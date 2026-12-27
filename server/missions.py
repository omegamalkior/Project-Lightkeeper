"""What the stories of the missions share (prologue.py, unsheathed.py), and a story for the missions that nobody has written down.

The client knows what stands in a mission and where (its level script), who fights there and how many there are of each kind
(DungeonMonstersData), and the films (TimelineMovieData). It does not know the course: what comes when. plan() works it out from the
names that the makers gave to things: their return points are numbered, and many groups of enemies say the part of the mission they
belong to, their wave or their kind ("4-第二波近战2": part 4, second wave, fists). So the places, the enemies, their numbers and the
films are the game's. The order is the game's as far as the names tell it; where they do not, it goes along the way through the level.
Who stands in which group is ours, and so is that the player is brought on where we find no way: lifts, gates and machines are missing."""
import collections
import functools
import importlib
import heapq
import itertools
import json
import math
import os
import re
import statistics

import combat
import seen

LEVELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime", "levels")
FIGHT, GO = "TID_ReusableTerms_a4", "TID_ReusableTerms_wn"  # "Defeat the combatants.", "Go to the indicated location.", in every language
KINDS = 17, 29, 30  # ActivityRuleData.gameplayType: of the story; of the characters
TEAMS = 1, 5, 6, 8, 18, 27, 34, 35, 38, 42, 46  # the same: strikes, operations, raids, their hard forms, and hard missions
CORDON = 42  # Operation Cordon. Its map changes with the weeks (RealmStrikePeriodData)
CELL = 5.0  # metres: of the things that stand closer together only one counts for the way
HOP = 90.0  # metres: a level has something every few metres; where there is nothing for so long, there is no way
CLIMB = 1.0  # how steep the way up may be, and STEP metres more
STEP = 6.0
ONTO = 5.0  # metres: so near he has to come to a pad or a gate
TOGETHER = 30.0  # metres: groups of the same wave that are not farther apart are one fight
CLOSE = 26.0  # metres: so near the player has to be for the fight to begin
MOST = 9  # so many enemies come at once
APART = 45.0  # metres of way between two return points that matter
MANY = 0.6  # so many of the names have to say something for it to count
GAPS, ASTRAY = 3, 2.0  # numbers that leave out so many others were given with care: 10, 20, 30; unless the way gets so many times as long
DETOUR = 60.0  # metres: a return point with a number that would mean such a detour was added later
LONE = 100.0  # metres
SHORTEST, FARTHEST, WIDE = 2.0, 600.0, 3.4  # metres: of the way of a platform; how wide one is that somebody can stand on
RAILS = 1.17
BEND = 0.06  # so much longer the way of a platform can be than the straight one
FALL = 40.0  # metres below everything else: the player has fallen out of the level
BOSSES, ARENA = 5, 110.0  # MonsterPrefab.numericTier from which on one is a boss; metres around the last one: who comes there after him helps him
NEARBY, DEEP = 120.0, 80.0  # metres: what is not farther from a stretch of the way, and not deeper, tells how deep it goes there
BELOW = "LandmineByVolume", "EmptyEntity"  # entity types that do not: the areas where one dies lie below, and these are only folders
FIRST_HELP, LAST_HELP = 0.85, 0.2  # they come when he has less than so much of his health. That is ours
# Not enemies that one can put on the ground, the parts of a tank (its base is the enemy), and those who only watch
EXTRAS = re.compile("Skiff|Ship|Airship|Harvester|Dummy|Test|Drop|Cheer|_Child|Rideau|Fake")
RETURN, STORED = re.compile("复活|出生|[Rr]evive|[Rr]eborn|\\[RP\\]"), re.compile("存盘")  # not those for a mission that was broken off
MARK, LAND = re.compile("位置标记|位置记录"), 60.0  # places that the makers marked, to begin there; metres: who is taken to a fight comes there
# Entity types: where the player comes back, where he begins, and what throws him somewhere
POINTS, BORN, PAD = ("ProcessRebornPoint", "RebornPoint"), "BornPoint", "ParabolaLauncherPad"
WAY, RIDDEN = "MonsterAIPath", re.compile("玩家路径|路径-玩家")  # entity type and names of the ways that he rides
GATE = "VexGate"  # and the gates of the Vex. The client throws him by itself, but asks the server to take him through a gate
THROWS = PAD, "CabalManCannonPad"
MOVING = "MovingPlatformEntity", "DynamicPlatformEntity"
# Those that somebody has recorded or filmed: the module with the story() of each (courses.py)
WRITTEN = {604201: "ikora", 601301: "rescue", 602001: "revelations", 601401: "bounty", 601801: "trespassers", 601601: "chase", 602601: "minerescue",
           602401: "labyrinth", 602701: "desperado", 602901: "armageddon"}
STRIKES = {200101: "breakin", 200201: "menace", 200301: "tabernacle", 210101: "powercut", 210201: "hack", 210301: "lift", 300205: "fulminator",
           300206: "fulminator", 300208: "fulminator", 300501: "nexus", 300601: "foundry", 300602: "foundry"}
RIDE, SWING, STAY = "ride", "swing", "stay"  # what a platform does: it carries him, it goes to and fro, or it only has to be there
RAIL = re.compile("轨道")
LIFT, HOPS, SCENERY = re.compile("电梯"), re.compile("跳跳乐|循环"), re.compile("表演|怪物|定位用|掉落|封门|Boss$")
CHEST = "UniversalTreasureBox"  # what waits at the end of a strike, an operation or a raid
ACTORS = re.compile("样本|测试|演员|表演用|不开AI|父对象|引用对象|观众|至暗|开场表演")  # who only plays a part, or none at all; who watches; the hard form
# The name of a film says whose it is, "iec_m7_outro_new", "iec_tan2_intro_new", "gc_iec_m12_boss", and of which quest, "iec_jaren_quest003"
FILM = re.compile(r"(?:^|_)iec_(?:gp_)?([a-z]+\d*)(?:_quest0*(\d+))?", re.I)
AIR = re.compile("飞船|下跳|跳下|空投")  # they come from above: by ship, or they jump
PART = re.compile(r"^(\d{1,2})(?=[^\d号])|^\D+?_(\d{1,2})_|段(\d)")
# "approach", "enter", "encounter", "below", "void", "memory", "crossing", "shadow", "underground": in this order, and what divides them
STAGES = "接近", "进入", "遭遇", "地下", "空洞", "回忆", "穿越", "黑影", "地底"
STAGE, WITHIN = re.compile(f"^({'|'.join(STAGES)})(?:刷怪|原型)"), re.compile(r"(?:房|段|岛|跳跃)(\d)")
BOSS = re.compile("[Bb]oss|BOSS")
FOLDER = re.compile(r"^(?:ECT-)?(\d+)(?=\D)|^\D*_(\d+)$|^(\d+)怪物$")
WAVE = re.compile(r"第([零一二三四五六七八九\d])[波批]|波(\d)|^\D+?_\d{1,2}_(\d)(?=_|$)")
MORE = re.compile("补怪")  # reinforcements
# The same in operations and raids: "floor 2", "F2", "P2", "Part2", "room 2", "cage 2-", "direction 2"; "wave 3-1", "cage 3-1"
SECTION = re.compile(r"([一二三四五六七八九\d])楼|^F(\d)|^P(\d)|^Part(\d)|^房间(\d)|^刷怪笼(\d)-|方向(\d)")
TURN = re.compile(r"波次(\d)|刷怪(\d)-|怪物?(\d)-")
PHASE = re.compile(r"阶段\D?(\d+)")  # "phase 3": a return point that belongs to a part, and is not somewhere else
HINTS = [(re.compile(name), re.compile(prefab)) for name, prefab in (  # what a group is called -> who can stand in it
    ("狙击|[Ss]niper", "WireRifle|Sniper|LineRifle"), ("魔眼", "Servitor"), ("队长", "Captain"), ("自爆|爆炸", "Exploder|Cursed|Fanatic"),
    ("侦察机|飞机|[Ss]hank", "Shank"), ("[Dd]reg|手枪|呆逼", "Dreg"), ("[Vv]andal|枪兵|rif|射击|远程", "Vandal|Rifle|Shredder|Acolyte"),
    ("近战|突进|wre|冲锋", "Wretch|Marauder|Thrall|Blade|Cleaver|Gladiator"), ("骑士|审判官", "Knight"), ("虫瘤", "Ogre"),
    ("侍僧|仆从|祈祷", "Acolyte"), ("怨魂|奴仆|爬", "Thrall"), ("巫师|女巫", "Wizard"), ("尖啸", "Shrieker"),
    ("女妖", "Harpy"), ("米诺陶", "Minotaur"), ("高等", "Hobgoblin"), ("九头蛇", "Hydra"), ("炮台", "Scorpius|Cyclops"),
    ("哥布林|Vex|vex", "Goblin"), ("盾|方阵|Phalanx", "Phalanx"), ("百夫长|十夫长", "Centurion"), ("战兽|狗", "[Ww]ar[Bb]east"),
    ("喷子|狂热|Shotgun", "Incendior|Shotgun|Flame"), ("角斗士", "Gladiator"), ("装甲兵", "Colossus"), ("灵能", "Psion"),
    ("军团|士兵|Legionary|Cabal|cabal", "Legionary"))]
DIGITS = {sign: number for number, sign in enumerate("零一二三四五六七八九")}


def some(number, prefab, place, yaw):
    """A group: side by side, 1.5 m apart."""
    x, y, z = place
    across = [(i - (number - 1) / 2) * 1.5 for i in range(number)]
    return [(prefab, (x + a * math.cos(math.radians(yaw)), y, z - a * math.sin(math.radians(yaw))), yaw) for a in across]


def stand(kinds, spot, yaw):
    """A group around its point."""
    return [(kind, (spot[0] + 1.6 * math.cos(turned) * ring, spot[1], spot[2] + 1.6 * math.sin(turned) * ring), yaw)
            for number, kind in enumerate(kinds) for turned, ring in [(number * 2.4, math.sqrt(number))]]


# ---- what the client knows of a mission ----
def place(thing):
    return thing.get("Property", {}).get("position") or thing["Edit"].get("localPosition")


def turn(things, thing):
    """Degrees. Directions are relative to the parent."""
    yaw = 0.0
    while thing:
        yaw, thing = yaw + (thing["Edit"].get("localDirection") or (0.0, 0.0, 0.0))[1], things.get(thing["Edit"].get("parent"))
    return yaw


def names(dungeon):
    """Its level scripts."""
    return combat.table("DungeonData").get(str(dungeon), {}).get("startEvent", [])


@functools.lru_cache(None)
def script(dungeon):
    """All that stands in a mission, from its level scripts: {key: entity}. script: which one it is from."""
    found = {}
    for name in names(dungeon):
        try:
            with open(os.path.join(LEVELS, name + ".json"), encoding="utf-8") as f:
                found.update({key: {**thing, "script": name} for key, thing in json.load(f)["Entities"].items()})
        except OSError:
            pass
    return found


@functools.lru_cache(None)
def dungeons(kinds=KINDS + TEAMS):
    """Those of the missions of the story and of the characters, and of the strikes and what is like them. The client's tables have
    a few more, but their map was never published."""
    places, spaces = combat.table("DungeonData"), combat.table("SpaceData")
    return {dungeon for rules in combat.table("ActivityRuleData").values() if rules.get("gameplayType") in kinds
            for dungeon in rules.get("dungeonList", []) + ([tower["ID"] for cycle in combat.table("RealmStrikePeriodData").values()
                                                            for tower in cycle.values()] if rules["gameplayType"] == CORDON else [])
            if not spaces.get(str(places.get(str(dungeon), {}).get("spaceno")), {}).get("notPublished")}


def scripts(kinds=KINDS + TEAMS):
    """The level scripts of all of them."""
    return [name for dungeon in sorted(dungeons(kinds)) for name in names(dungeon)]


def kinds():
    """Enemies of the missions that have all skills of the others between them, for DRGATE_LEVELS (enemies.py)."""
    left, found = {kind: {*itertools.chain(*combat.named(kind))} for dungeon in dungeons()
                   for kind in combat.table("DungeonMonstersData").get(str(dungeon), {}).get("monsters", {}) if not EXTRAS.search(kind)}, []
    while any(left.values()):
        found.append(max(sorted(left), key=lambda kind: len(left[kind])))
        done = left.pop(found[-1])
        left = {kind: names - done for kind, names in left.items()}
    return found


def films(dungeon):
    """The films of a mission in their order: (the one at the beginning, those in between, those at the end). A place has also those of other
    missions that lead there, and of quests. Of a strike only the first one is known, and strikes.py shows it."""
    if dungeon not in dungeons(KINDS):
        return [], [], []
    data = combat.table("DungeonData").get(str(dungeon), {})
    title = data.get("name", "") if re.search("[A-Za-z]", data.get("name", "")) else "".join(data.get("startEvent", []))
    title = title.lower().replace("-", "")
    people = "".join(thing["PrefabID"] for thing in script(dungeon).values() if thing["Type"] == "Npc").lower()
    names = []
    for name, film in combat.table("TimelineMovieData").items():
        whose, quest = (FILM.search(name) or re.match("()()", "")).groups()
        if whose and film.get("spaceno") == data.get("spaceno") and film.get("movieType") == 1 and film.get("movieTime") and (
                re.search(whose.lower() + r"(?!\d)", title + " " + people)) and (not quest or re.search(rf"q(?:uest)?0*{quest}(?!\d)", title)):
            names.append(name)  # those without a length were never finished
    names = sorted(names, key=lambda name: (BOSS.search(name) is not None, [
        int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]))
    names = [name for name in names if name + "_new" not in names]
    first = [name for name in names if re.search("intro|previously", name) and not BOSS.search(name)]
    last = [name for name in names if re.search("outro|outor", name, re.I)]
    return first[:1], [name for name in names if name not in first + last], last


def show(story, between, marks):
    """Puts the films in between into the story. Where one leaves the player (endPos) the way goes on after it. marks: places that start one,
    "[R]IEC播放". One with "boss" in its name comes when he gets to the boss. The others are spread over the fights. That is ours."""
    goes, fights = ([at for at, step in enumerate(story) if kind in step] for kind in ("go", "fight"))
    marks, spots, low = list(marks), {}, 0
    for film in between:
        end = combat.table("TimelineMovieData")[film].get("endPos")
        if end or marks:
            spot = end or marks.pop(0)
            spots[film] = min(goes, key=lambda at: math.dist(story[at]["at"], spot)) + (0 if end else 1)
        elif BOSS.search(film):
            spots[film] = max(fights, key=lambda at: (rank(kind for kind, *_ in story[at]["enemies"]), at))
    known = dict(spots)
    for found, group in itertools.groupby(between, key=known.__contains__):
        group = list(group)
        if found:
            low = known[group[-1]]
            continue
        high = next((known[film] for film in between[between.index(group[-1]):] if film in known), len(story))
        inside = [at + 1 for at in fights if low <= at < high] or [low]
        spots.update({film: inside[math.ceil(len(inside) * number / (len(group) + 1)) - 1] for number, film in enumerate(group, 1)})
    for film in reversed(sorted(between, key=spots.get)):
        story.insert(spots[film], {"movie": film})
    return story


# ---- the way through it ----
def ids(things, key):
    """The properties of an entity by which the client knows what it is in the level script, and its directions."""
    x, _, z = things[key]["Edit"].get("localDirection") or (0.0, 0.0, 0.0)
    return {"entityKey": key, "instanceID": key, "belongEtsName": things[key]["script"], "rotation": [x, turn(things, things[key]), z],
            "scale": things[key]["Edit"].get("localScale") or 1.0}


@functools.lru_cache(None)
def ways(dungeon):
    """What carries the player over a gap: launch pads and gates. {key: (its place, where it leads, the direction there)}"""
    found = {}
    for key, thing in script(dungeon).items():
        to = thing["Property"].get("endPos") if thing["Type"] in THROWS else thing["Edit"].get("endTargetPos") if thing["Type"] == GATE else None
        if to and any(to):
            found[key] = tuple(place(thing)), tuple(to), math.radians(thing["Edit"].get("direction") or 0.0)
    return found


@functools.lru_cache(None)
def platforms(dungeon):
    """What moves: {key: (RIDE, SWING or STAY, its stops)}. A level script has where a platform begins, and for the map where it ends
    (positionNavEnd). What it does in between is ours."""
    things, found = script(dungeon), {}
    people = [place(thing) for thing in things.values() if thing["Type"] in ("BatchSpawn", *POINTS) and place(thing)]
    for key, thing in things.items():
        name, own = thing["Edit"].get("editName") or "", thing["Property"]
        if thing["Type"] not in MOVING or not place(thing) or SCENERY.search(name):
            continue
        start, end = tuple(place(thing)), tuple(own.get("positionNavEnd") or ())
        away = math.dist(start, end) if any(end) else 0.0
        if not SHORTEST < away < FARTHEST:
            if thing["Edit"].get("isStartEntity"):
                found[key] = STAY, [start]
            continue
        upright = math.hypot(end[0] - start[0], end[2] - start[2]) < SHORTEST
        size = sorted(own.get("mapExportSize") or (0.0, 0.0, 0.0))
        if HOPS.search(name):
            found[key] = SWING, [start, end]
        elif not upright or LIFT.search(name) or end[1] > start[1] and size[1] > WIDE:
            found[key] = RIDE, [start, end]
        else:  # a floor that comes up or down somewhere in between: it is where the others are
            level = min(people, key=lambda spot: min(math.dist(spot, start), math.dist(spot, end)), default=end)[1]
            found[key] = STAY, [start if thing["Edit"].get("isStartEntity") else min((start, end), key=lambda spot: abs(spot[1] - level))]
    model = {key: things[key]["Property"].get("charid") for key in found}
    for key in list(found):  # one that begins near the way of another like it, and ends there as well, is its next stop
        how, begin, end = found[key][0], found[key][1][0], found[key][1][-1]
        for other, (kind, stops) in found.items():
            if key != other and how == kind == RIDE and model[key] == model[other] and math.dist(end, stops[-1]) < ONTO and (
                    math.dist(begin, stops[0]) > SHORTEST) and detour(begin, begin, stops[0], stops[-1]) < max(
                    SHORTEST, BEND * math.dist(stops[0], stops[-1])):
                del found[key]
                stops.insert(1, begin)
                stops.sort(key=lambda stop, start=stops[0]: math.dist(stop, start))
                break
    return found


@functools.lru_cache(None)
def rails(dungeon, start, end):
    """The way of a platform between two stops. Some run on rails with bends, and all along those stand areas where one dies. In between it
    goes straight."""
    if math.dist(start, end) < HOP:
        return [end]
    spots = [start, *(tuple(place(thing)) for thing in script(dungeon).values() if RAIL.search(thing["Edit"].get("editName") or "")), end]
    spots[1:-1] = [(x, start[1], z) for x, y, z in spots[1:-1] if abs(y - start[1]) < STEP] if abs(end[1] - start[1]) < STEP else []
    far, open_, before = {0: 0.0}, [(0.0, 0)], {}
    while open_:  # some short hops are better than a long one: RAILS is just enough for the map that has rails
        so_far, at = heapq.heappop(open_)
        for other, spot in enumerate(spots) if so_far <= far[at] else ():
            cost = so_far + sum(abs(a - b) for a, b in zip(spots[at], spot)) ** RAILS  # they run along the axes
            if other != at and cost < far.get(other, math.inf):
                far[other], before[other] = cost, at
                heapq.heappush(open_, (cost, other))
    way = [len(spots) - 1]
    while before[way[0]]:
        way.insert(0, before[way[0]])
    return bends([start, *(spots[at] for at in way)])[1:]


def bends(way):
    """The same way without the points that are not real bends."""
    if len(way) < 3:
        return way
    (x, _, z), (u, _, w) = way[0], way[-1]
    long = math.hypot(u - x, w - z) or 1.0
    off, at = max((abs((u - x) * (z - c) - (x - a) * (w - z)) / long, at) for at, (a, _, c) in enumerate(way[1:-1], 1))
    return [way[0], way[-1]] if off < STEP + 2 else bends(way[:at + 1])[:-1] + bends(way[at:])


def middles(thing, stops):
    """How far it is from the place of a platform to where one stands on it, at each of its stops. It can turn on its way."""
    first, last = (tuple(thing["Property"].get(name) or (0.0, 0.0, 0.0)) for name in ("mapExportOffset", "mapExportOffsetEnd"))
    return [first] * (len(stops) - 1) + [last if len(stops) > 1 else first]


def shifted(spot, way):
    """A place, and so far away from it."""
    return tuple(a + b for a, b in zip(spot, way))


def number(pattern, text):
    found = re.search(pattern, text)
    sign = next(group for group in found.groups() if group) if found else None
    return DIGITS[sign] if sign in DIGITS else sign and int(sign)


def detour(start, end, before, after):
    """Metres that it takes to go from before to after by way of these two spots (in between, the way is the same everywhere)."""
    return math.dist(before, start) + (math.dist(end, after) - math.dist(before, after) if after else 0.0)


def route(start, spots, team=False):
    """The return points in the order in which the player comes to them. spots: {key: (name, folder, place)}. They are numbered, or their
    folders are. One that was added later has a high number, but stands where it belongs, sometimes with others."""
    phases = {key: number(PHASE, name) for key, (name, _, _) in spots.items()}
    if team and len(spots) > 2 and sum(phase is not None for phase in phases.values()) >= MANY * len(spots):
        return sorted((key for key in spots if phases[key] is not None), key=phases.get)
    folders = {key: number(FOLDER, folder) for key, (_, folder, _) in spots.items()}
    named = sum(folder is not None for folder in folders.values()) >= MANY * len(spots)
    numbers = {key: number(r"(\d+)", name) or 0 for key, (name, _, _) in spots.items()}
    bosses = {key for key, (name, _, _) in spots.items() if BOSS.search(name)}
    if bosses and min(map(numbers.get, bosses)) > min((numbers[key] for key in spots if key not in bosses), default=0):
        bosses = set()  # they are numbered with the others; else they come last
    order = sorted(spots, key=lambda key: ((99 if folders[key] is None else folders[key]) if named else 0, key in bosses, numbers[key]))
    if named:
        return order
    better = shorter(start, spots, order)
    if max(numbers.values(), default=0) > GAPS * len(spots) and length(start, spots, order) < ASTRAY * length(start, spots, better):
        return order
    return better


def length(start, spots, order):
    """Metres of the way along these points."""
    points = [start, *(spots[key][2] for key in order)]
    return sum(math.dist(*pair) for pair in zip(points, points[1:]))


def shorter(start, spots, order):
    """The same points, but those that were added later are where they belong."""
    for _ in spots:
        best, points = (DETOUR, None), [tuple(start), *(tuple(spots[key][2]) for key in order), None]
        for size in range(1, min(6, len(order)) + 1):
            for at in range(1, len(order) - size + 2):
                saved = detour(points[at], points[at + size - 1], points[at - 1], points[at + size])
                rest = points[:at] + points[at + size:]
                for to in range(1, len(rest)) if saved > best[0] else ():
                    gain = saved - detour(points[at], points[at + size - 1], rest[to - 1], rest[to])
                    if gain > best[0]:
                        best = gain, (at - 1, size, to - 1)
        if not best[1]:
            break
        at, size, to = best[1]
        block, order = order[at:at + size], order[:at] + order[at + size:]
        order[to:to] = block
    return order


def along(points, spot):
    """How far it is to a spot, in metres along the points of the way, and how many of these are behind it."""
    best, behind = None, 0.0
    for at, point in enumerate(points):
        after = points[at + 1] if at + 1 < len(points) else None
        aside = detour(spot, spot, point, after)
        if best is None or aside < best[0]:
            best = aside, behind + min(math.dist(point, spot), math.dist(point, after) if after else math.inf), at
        behind += math.dist(point, after) if after else 0.0
    return best[1:]


class Ground:
    """Where one can walk, as far as the things of a level tell it. rides: he does not walk, and gets everywhere. jumps: [(place, where it
    leads)] of what carries him over a gap."""
    def __init__(self, spots, rides=False, jumps=()):
        spots = [*spots, *(end for _, end in jumps)]
        self.nodes, self.rides = list({tuple(round(v / CELL) for v in spot): tuple(spot) for spot in spots}.values()), rides
        self.jumps = {(self.near(start), self.near(end)): start for start, end in jumps}

    def near(self, spot):
        return min(range(len(self.nodes)), key=lambda at: math.dist(self.nodes[at], spot))

    @functools.cached_property
    def paths(self):
        """{node: [(metres, node)]}: from there to these."""
        found = collections.defaultdict(list)
        for a, (x, y, z) in enumerate(self.nodes):
            for b, (u, v, w) in enumerate(self.nodes):
                flat = math.hypot(u - x, w - z)
                if a != b and flat <= HOP and v - y <= CLIMB * flat + STEP:
                    found[a].append((math.dist(self.nodes[a], self.nodes[b]), b))
        for a, b in self.jumps:
            found[a].append((math.dist(self.nodes[a], self.nodes[b]), b))
        return found

    @functools.lru_cache(None)
    def reach(self, start):
        """{node: (metres from this one, the node before it)}"""
        far, open_ = {start: (0.0, None)}, [(0.0, start)]
        while open_:
            so_far, at = heapq.heappop(open_)
            for length, other in self.paths[at] if so_far <= far[at][0] else ():
                if other not in far or so_far + length < far[other][0]:
                    far[other] = so_far + length, at
                    heapq.heappush(open_, (far[other][0], other))
        return far

    def way(self, start, end):
        """The jumps on the way: the places of the pads and gates that he takes, or None if there is no way."""
        if self.rides:
            return []
        far, at, found = self.reach(self.near(start)), self.near(end), []
        if at not in far:
            return None
        while at is not None:
            before = far[at][1]
            if (before, at) in self.jumps:
                found.insert(0, self.jumps[before, at])
            at = before
        return found

    def floor(self, spot):
        """The ground below somebody who comes from above."""
        below = [y for x, y, z in self.nodes if math.hypot(x - spot[0], z - spot[2]) < 25 and y < spot[1] - 2]
        return (spot[0], statistics.median(below), spot[2]) if below else spot


# ---- who is there, and when ----
def order(groups, points, bosses=None):
    """The groups of enemies in the order in which they come: [(part of the mission, wave, metres of way, points behind it, key)].
    groups: {key: (name, folder, place)}. bosses: of an operation or a raid, which of them. There each comes at the end of his part (ours)."""
    far = {key: along(points, spot) for key, (_, _, spot) in groups.items()}
    parts = {key: next((part for part in (stage(name), number(PART, name), number(FOLDER, folder)) if part is not None), None)
             for key, (name, folder, _) in groups.items()}
    if bosses is not None:
        sections = {key: next((part for part in (number(SECTION, name), number(SECTION, folder)) if part is not None), None)
                    for key, (name, folder, _) in groups.items()}
        if sum(part is not None for part in sections.values()) >= MANY * len(groups):
            for key in bosses:  # one without a number belongs to the part that is nearest
                if sections[key] is None:
                    sections[key] = sections[min((other for other in groups if sections[other] is not None and other not in bosses),
                                                 key=lambda other: math.dist(groups[other][2], groups[key][2]))]
            groups, parts = {key: ("第9波" if key in bosses else f"第{number(TURN, name) or 0}波", folder, spot)
                             for key, (name, folder, spot) in groups.items()}, sections
    known = {key: part for key, part in parts.items() if part is not None}
    if len(known) < MANY * len(groups):  # it goes along the way
        return sorted((round(far[key][0] / TOGETHER), wave(groups[key][0]), *far[key], key) for key in groups)
    middle = {part: statistics.median(far[key][0] for key in known if known[key] == part) for part in {*known.values()}}
    found = []
    for key, (name, _, spot) in groups.items():
        part = known.get(key)
        if part is None:  # it belongs to the one beside it, or comes in between
            beside = min(known, key=lambda other: math.dist(groups[other][2], spot))
            part = (known[beside] if math.dist(groups[beside][2], spot) < TOGETHER
                    else max((number for number, at in middle.items() if at <= far[key][0]), default=-1) + 0.5)
        found.append((part, wave(name), *far[key], key))
    return sorted(found)


def stage(name):
    """The part of a mission that a group belongs to, if its name says it with one of the words of STAGES."""
    found = STAGE.search(name)
    return STAGES.index(found[1]) * 10 + (number(WITHIN, name) or 9) if found else None


def wave(name):
    """A fight can have several waves."""
    found = number(WAVE, name)
    return found if found is not None else 99 if MORE.search(name) else 0


def fits(kind, name):
    """What the name of a group says about who stands in it: True, or None if it says nothing."""
    said = [prefab.search(kind) for hint, prefab in HINTS if hint.search(name)]
    return None if not said else any(said)


def spread(kinds, groups):
    """Who stands in each group: {group: [prefabs]}. groups: {group: its name}, in the order in which they come."""
    found = {group: [] for group in groups}
    for kind, number_ in sorted(kinds.items()):
        fit = [group for group, name in groups.items() if fits(kind, name)] or [group for group, name in groups.items() if fits(kind, name) is None]
        for at in range(number_):
            into = min(fit or groups, key=lambda group: len(found[group]))
            if len(found[into]) < MOST:
                found[into].append(kind)
    return found


@functools.lru_cache(None)
def listed(dungeon):
    """How many of each kind fight in a dungeon (DungeonMonstersData). Harder forms often have no list: then it is that of a dungeon with the
    same level scripts, or in the same space."""
    lists, places = combat.table("DungeonMonstersData"), combat.table("DungeonData")
    mine = places.get(str(dungeon), {})
    alike = [key for field in ("startEvent", "spaceno") for key, data in places.items() if mine.get(field) and data.get(field) == mine[field]]
    return next((lists[key]["monsters"] for key in (str(dungeon), *alike) if lists.get(key, {}).get("monsters")), {})


def cast(dungeon, things, groups, alone, names):
    """Everybody in a mission: {group or single enemy: [prefabs]}. The numbers are those of DungeonMonstersData. groups and alone come in
    the order in which the player meets them."""
    known = combat.table("BasePrefab/MonsterPrefab")
    kinds = collections.Counter({kind: number_ for kind, number_ in listed(dungeon).items() if kind in known and not EXTRAS.search(kind)})
    unknown = not kinds
    who = {key: crew for key in groups if (crew := seen.crew(key))}  # those that somebody has recorded
    kinds = collections.Counter({kind: number_ for kind, number_ in (kinds - collections.Counter(itertools.chain(*who.values()))).items()})
    groups = [key for key in groups if key not in who]
    for key in reversed(alone):  # of somebody who is there only once, but stands in several places, the last one counts
        kind = things[key]["PrefabID"]
        if kinds[kind] > 0 or unknown:
            who[key] = [kind]
            kinds[kind] -= 1
    left = {kind: number_ for kind, number_ in kinds.items() if number_ > 0}
    if groups:
        who.update(spread({kind: number_ for kind, number_ in left.items() if not is_boss([kind])}, {key: names[key] for key in groups}))
    # Bosses without a place of their own wait in the last groups, one in each. The one with the shortest name is the real one, the others are
    # his earlier forms ("..._Boss_Init"), or "stage1" and "stage2"
    there = {kind for people in who.values() for kind in people}
    for kind, key in zip(sorted({kind for kind in left if is_boss([kind])} - there, key=lambda kind: (-len(kind), kind))[::-1], groups[::-1]):
        who[key].insert(0, kind)
    return {key: people for key, people in who.items() if people}


def origin(things, placed, names, born):
    """Where the player begins: (place, direction). A mission that he rides through begins with his way. Another one begins at its BornPoint, if
    it has one: DungeonData.bornPos (born) is sometimes that of the mission that it is a copy of."""
    ways = sorted((number(r"(\d+)$", names[key]) or 0, [node["Property"]["node"] for node in things[key]["Property"].get("nodeList") or []])
                  for key in placed if things[key]["Type"] == WAY and RIDDEN.search(names[key]))
    if ways and len(ways[0][1]) > 1:
        first, then = ways[0][1][:2]
        return tuple(first), math.atan2(then[0] - first[0], then[2] - first[2])
    points = [key for key in placed if things[key]["Type"] == BORN]
    return (placed[points[0]], math.radians(turn(things, things[points[0]]))) if points else (tuple(born[:3]), born[3])


def rank(kinds):
    """How great the greatest of these enemies is: 1 for a common one, 5 for a small boss, 6 for a boss."""
    return max((combat.table("BasePrefab/MonsterPrefab").get(kind, {}).get("numericTier", 1) for kind in kinds), default=0)


def is_boss(kinds):
    return rank(kinds) >= BOSSES


def last_boss(fights, who, placed):
    """The mission ends with the last of its great bosses, if nothing but his arena comes after him: (the fights up to his, those that become
    his help)."""
    ranks = [rank(kind for key in fight["keys"] for kind in who[key]) for fight in fights]
    if max(ranks) < BOSSES:
        return fights, []
    at = max(at for at, rank_ in enumerate(ranks) if rank_ == max(ranks))
    keys, after = fights[at]["keys"], fights[at + 1:]
    keys.sort(key=lambda key: -rank(who[key]))  # he is the first one (Prologue: the help looks at his health)
    if any(math.dist(placed[key], placed[keys[0]]) > ARENA for fight in after for key in fight["keys"]):
        return fights, []
    return fights[:at + 1], after


def ending(fights, who, placed, chests):
    """A strike, an operation or a raid ends with its great boss, wherever he stands. If there are several, he is the one at the chest. That
    is ours. One who is the last already stays there."""
    ranks = [rank(kind for key in fight["keys"] for kind in who[key]) for fight in fights]
    greatest = [fight for fight, rank_ in zip(fights, ranks) if rank_ == max(ranks)]
    if fights[-1] in greatest or max(ranks) < BOSSES:
        return fights
    far, at = min((min((math.dist(placed[fight["keys"][0]], chest) for chest in chests), default=math.inf), at) for at, fight in enumerate(greatest))
    if len(greatest) > 1 and far > ARENA:
        return fights
    return [fight for fight in fights if fight is not greatest[at]] + [{**greatest[at], "behind": max(fight["behind"] for fight in fights)}]


@functools.lru_cache(None)
def plan(dungeon):
    """The story of a mission, as prologue.Prologue runs it, or [] if it is none or we have no level script of it."""
    if dungeon in WRITTEN:
        return importlib.import_module(WRITTEN[dungeon]).story()
    if dungeon in STRIKES:  # each form has its own level script: in a harder one some of the enemies are others
        return importlib.import_module(STRIKES[dungeon]).story(dungeon)
    things, data = script(dungeon) if dungeon in dungeons() else {}, combat.table("DungeonData").get(str(dungeon), {})
    space = combat.table("SpaceData").get(str(data.get("spaceno")), {})  # enableCallVehicle: there he can call his Sparrow
    where = space.get("location")
    if not things or not where:
        return []
    placed = {key: tuple(place(thing)) for key, thing in things.items() if place(thing) and any(place(thing))}
    names = {key: things[key]["Edit"].get("editName") or key for key in placed}
    about = {key: (names[key], names.get(things[key]["Edit"].get("parent")) or things.get(things[key]["Edit"].get("parent"), {}).get(
        "Edit", {}).get("editName") or "", spot) for key, spot in placed.items()}
    returns = {key: about[key] for key in placed if RETURN.search(names[key]) and not STORED.search(names[key])}
    returns = {key: spot for key, spot in returns.items() if things[key]["Type"] in POINTS} or returns
    known = combat.table("BasePrefab/MonsterPrefab")
    fighters = {key: about[key] for key in placed if not ACTORS.search(names[key] + about[key][1]) and (
        things[key]["Type"] == "BatchSpawn" or things[key]["Type"] == "Monster" and things[key].get("PrefabID") in known
        and not EXTRAS.search(things[key]["PrefabID"]))}
    team = dungeon not in dungeons(KINDS)
    bosses = {key for key in fighters if is_boss([things[key].get("PrefabID")])} if team else set()
    homes = [spot for _, folder, spot in fighters.values() if folder]
    if len(homes) > MANY * len(fighters):  # who stands far away from all others, and in no folder, was only forgotten there
        fighters = {key: one for key, one in fighters.items() if one[1] or key in bosses or min(math.dist(one[2], home) for home in homes) < LONE}
    if not fighters:
        return []
    rides = not space.get("enableCallVehicle") and any(things[key]["Type"] == WAY and RIDDEN.search(names[key]) for key in placed)
    ground = Ground(placed.values(), rides, [(start, end) for start, end, _ in ways(dungeon).values()] + [
        pair for key, (how, stops) in platforms(dungeon).items() if how == RIDE
        for pair in itertools.pairwise(map(shifted, stops, middles(things[key], stops)))])
    start, yaw = origin(things, placed, names, data.get("bornPos", {}).get("2", where[0]))
    back = route(start, returns, team)
    course = order(fighters, [start, *(placed[key] for key in back)], bosses if team else None)
    if any(stage(names[key]) is not None for key in fighters):  # the return points belong to the parts as well
        beside = {key: min(course, key=lambda group: math.dist(placed[group[-1]], placed[key]))[0] for key in back}
        back.sort(key=beside.get)
        course = [(part, wave_, far, max(sum(beside[key] < part for key in back), min(sum(beside[key] <= part for key in back), behind)), group)
                  for part, wave_, far, behind, group in course]
    who = cast(dungeon, things, [key for *_, key in course if things[key]["Type"] == "BatchSpawn"],
               [key for *_, key in course if things[key]["Type"] == "Monster"], names)
    fights = []
    for part, number_, _, behind, key in course:
        if key not in who:
            continue
        last = fights[-1] if fights else None
        if last and last["when"] == (part, number_) and math.dist(placed[last["keys"][0]], placed[key]) < TOGETHER and (
                sum(len(who[other]) for other in last["keys"]) + len(who[key]) <= MOST) and (
                sum(is_boss(who[other]) for other in (*last["keys"], key)) < 2):  # one boss after the other
            last["keys"].append(key)
        else:
            fights.append({"when": (part, number_), "keys": [key], "behind": behind})

    def crowd(fight):
        """The enemies of a fight, each around his point. Who comes from above stands below."""
        return [enemy for key in fight["keys"] for enemy in stand(who[key], ground.floor(placed[key]) if AIR.search(names[key]) else placed[key],
                                                                 turn(things, things[key]))]

    fights, helpers = last_boss(fights, who, placed)
    if bosses and not helpers:
        fights = ending(fights, who, placed, [placed[key] for key in placed if things[key]["Type"] == CHEST])
    # where there is ground for certain; some enemies are in the air
    firm = [start, *(placed[key] for key in placed if key in returns or MARK.search(names[key])), *(
        tuple(thing["Property"]["endPos"]) for thing in things.values() if thing["Type"] == PAD and thing["Property"].get("endPos"))]
    story = [{"go": GO, "at": start, "range": 30, "back": (start, yaw)}]
    at, passed, since = start, 0, 0.0
    for fight in fights:
        to = placed[fight["keys"][0]]
        while passed < fight["behind"]:  # the return points before it
            key, passed = back[passed], passed + 1
            since += math.dist(at, placed[key])
            if since > APART and math.dist(placed[key], to) > 8:
                spot = placed[key], math.radians(turn(things, things[key]))
                story += stretch(ground, start, at, {"go": GO, "at": spot[0], "range": 9, "back": spot})
                at, since = placed[key], 0.0
        enemies = crowd(fight)
        to = enemies[0][1]
        land = min((spot for spot in firm if math.dist(spot, to) < LAND), key=lambda spot: math.dist(spot, to), default=to)
        near = CLOSE if not any(kind in enemies[0][0] for kind in combat.FLYERS) else max(CLOSE, math.dist(land, to) + 5)
        story += stretch(ground, start, at, {"go": GO, "at": to, "range": near, "land": (land, math.atan2(to[0] - land[0], to[2] - land[2]))})
        story.append({"fight": FIGHT, "enemies": enemies})
        at, since = to, since + math.dist(at, to)
    if helpers:
        story[-1]["help"] = [(FIRST_HELP - (FIRST_HELP - LAST_HELP) * number_ / max(1, len(helpers) - 1), crowd(fight))
                             for number_, fight in enumerate(helpers)]
    at, spots = start, [placed[key] for key in placed if things[key]["Type"] not in BELOW]
    for goal in story:
        if "go" in goal:  # who is so far below all that is around the way there has fallen out of the level
            low = min(at[1], goal["at"][1])
            goal["floor"] = min([low, *(spot[1] for spot in spots if spot[1] > low - DEEP and aside(spot, at, goal["at"]) < NEARBY)]) - FALL
            at = goal["at"]
            if rides:
                goal["ride"] = True
    first, between, last = films(dungeon)
    marks = [placed[key] for key in placed if things[key]["Type"] == "SpaceRadar" and "IEC" in names[key]]
    return [{"movie": film} for film in first] + show(story, between, marks) + [{"movie": film} for film in last]


def aside(spot, start, end):
    """Metres on the map between a spot and the straight line from one place to another."""
    (x, _, z), (u, _, w), (v, _, q) = spot, start, end
    length = (v - u) ** 2 + (q - w) ** 2
    along = min(1.0, max(0.0, ((x - u) * (v - u) + (z - w) * (q - w)) / length)) if length else 0.0
    return math.hypot(x - u - along * (v - u), z - w - along * (q - w))


def inside(area, spot):
    """Whether a place is in an area (OfflineLandMineData): a box, or something round. The size goes from the middle to the sides."""
    (x, y, z), yaw = (a - b for a, b in zip(spot, area["position"])), area["direction"]
    (wide, high, deep), box = area["scaleXYZ"], not area.get("shapeType")
    along, across = x * math.sin(yaw) + z * math.cos(yaw), x * math.cos(yaw) - z * math.sin(yaw)
    return abs(y) < high and (abs(across) < wide and abs(along) < deep if box else math.hypot(x, z) < wide)


@functools.lru_cache(None)
def shut(dungeon):
    """The areas of a mission that the client shall not watch, such as those where one dies or has to turn back. Some are there from the
    start. We do not know when the others come, and leave them out, as well as those that the way leads into."""
    things, story = script(dungeon), plan(dungeon)
    spots = [step["at"] for step in story if "go" in step] + [place for step in story for _, place, _ in step.get("enemies", [])]
    return {key for name in combat.table("DungeonData").get(str(dungeon), {}).get("startEvent", [])
            for key, area in combat.table("Ets2Data/OfflineLandMineData").get(name, {}).items()
            if not things.get(key, {}).get("Edit", {}).get("isStartEntity") or any(inside(area, spot) for spot in spots)} if story else set()


def begin(dungeon):
    """Where the player begins: (place, direction). The first place of the map (SpaceData) is not always one where one can stand."""
    return next((step["back"] for step in plan(dungeon) if "back" in step), None)


def stretch(ground, start, at, goal):
    """The next stretch of the way: the pads and gates on it, and its end. Where there is no way the player is brought there (take). There is
    one from the start: the makers have put him there, though the level often has nothing between it and the first fight."""
    jumps = ground.way(at, goal["at"])
    if jumps is None and at != start:
        there = goal.get("back") or goal["land"]
        return [{"take": there, "back": there, **goal}]
    return [*({"go": GO, "at": jump, "range": ONTO} for jump in jumps or []), goal]
