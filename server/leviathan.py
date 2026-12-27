"""Showdown on the Leviathan (Activities > Season, docs/leviathan.md): the raid of Season 7, in four parts that are activities of their own.

The level scripts (SCRIPTS) have the places of everything, and their folders say what belongs to which part. The groups of enemies are
named after who is in them (KINDS). What one has to do in each part comes from the texts of the client and from a video of a run
(docs/leviathan.md says which). The numbers are ours: they are for one player, where the live game had six."""
import functools
import math
import random
import time

import combat
import gate
import ground
import missions
import orbs

TYPE, ENTITY = 999, "RaidLeviathanDataEntity"  # ActivityRuleData.gameplayType
SCRIPTS = "LeviathanFlagship", "LeviathanFlagship3"  # the second one is that of the Normal Fair Play Mode
PROW, NARROW, CORNERED, ENDGAME = 1, 2, 3, 4  # the last digit of the dungeon
FOLDERS = {PROW: "Part1", NARROW: "Part3", CORNERED: "Part4", ENDGAME: "Part2"}  # what belongs to them in the level script
TITLES = {PROW: "1843771231", NARROW: "553828879", CORNERED: "1011863071", ENDGAME: "1834716581"}
ARC, SOLAR, VOID = ELEMENTS = 1, 2, 3  # as in fragmentNumMap
NAMES = {ARC: "电弧", SOLAR: "烈日", VOID: "虚空"}
CRYSTAL = {ARC: 3565, SOLAR: 3566, VOID: 3567}  # BuffInfo: the player has a crystal of this element
WARD = {ARC: 3548, SOLAR: 3550, VOID: 3552}  # the same: an enemy cannot be hurt, and looks like that
GAZE, INTERDICT = 3572, 3575  # Leviathan's Gaze, and "he cannot take another crystal"
# The device's level data names no model, and the client cannot make it without one: the shape without a model of legacy.SHAPE. Its size is ours
SHAPE = {"charid": "s3127", "configureRBData": True, "shapeType": 1, "shapeArgs": [2.0, 0.0, 0.0], "shapeOffset": [0.0, 0.6, 0.0],
         "scaleVec3": [1.0, 1.0, 1.0]}
MOTES = {9200030: ARC, 9200031: SOLAR, 9200032: VOID}  # ItemData: "Leviathan Drop"

# The texts of the client
LIGHT, SEEK, ORBS, BREAK, BOSS = "3529324140", "347924342", "4094074977", "979977417", "1244168356"
BEAST, DEVICE, SIX, STOKE = "760034292", "4218335861", "3304286664", "1469089162"
DIMS, APPEARED, SEWERS, SHIELD = "de00039", "de00033", "de00036", "de00035"  # MessageData

SHOWN, WARNED = 9.0, 5.0  # seconds that the braziers show their element, and after how many the client says that they go out; from the video
GAZES, MOST_GAZE, PAIN = 4.5, 10, 90.0  # seconds from one stack to the next, from the video; the most (BuffInfo), and what more costs him (ours)
WARM, REACH, TOUCH = 9.0, 4.5, 3.0  # metres: so near a fire helps against the gaze, one is at a brazier, and one picks up a crystal; ours
SEES, HIGH, LATE = 55.0, 30.0, 45.0  # metres: so near enemies come; seconds without any after which the next ones come to him; ours
CROWD, ALONE = 14, 0.5  # so many enemies at the same time, and so much of their damage for one player; ours
AROUND = 8.0  # metres: so near an area is no place where one has to be; ours
FULL, EACH = 9, 3  # motes for a brazier, and what an enemy leaves: 3 in the video, the other one is ours
AROUND_DEVICE = 14.0  # metres: enemies as near as that wear the device down; ours
WEARS = 5.0  # seconds in which the device loses one hundredth while there are enemies around it; ours
FIRES = {ARC: "e32407", SOLAR: "e32517", VOID: "e32519"}

# Who a group is, by its name: the first that fits. Those with two words for how strong they are are at the end
KINDS = (("火枪", "Incendior_MagmaThrower"), ("狙击", "Psion_SniperRifle"), ("枪", "Legionary_SlugRifle"), ("盾", "Phalanx_SlugRifle"),
         ("刀哥", "Gladiator_Cleaver"), ("十夫长", "Centurion_Bolter"), ("百夫长", "Centurion_BFG"), ("蝎子", "Scorpius_Default"),
         ("狗子", "WarBeast_Default"), ("高速勇士", "Centurion_BFG_Shinka_AOE"), ("触手", None))
TENTACLE = "DC_Cabal_Ahamkara_Tentacle"

# The six braziers. In the Prow they are where the script has a fire at the beginning ("初火"), in the Endgame where a Scorpius stands on each
BRAZIERS = {
    PROW: ((875.7, -117.7, -1617.1), (890.5, -117.7, -1617.1), (875.7, -117.7, -1586.9), (890.5, -117.7, -1586.9),
           (868.0, -116.4, -1744.3), (898.2, -116.4, -1744.4)),
    ENDGAME: ((919.8, -74.0, -1815.3), (844.6, -74.0, -1815.3), (890.6, -74.0, -1798.7), (875.3, -74.0, -1798.7),
              (858.6, -74.0, -1801.4), (905.8, -74.0, -1801.4))}
# Where the crystals lie. The script has them all in one place: in the video they are hidden. These are ours, at other things of the script:
# at both ends of the lower corridor, where the two cannons lead, and on the stairs at the sides
HIDDEN = {PROW: (((883.5, -138.3, -1650.0), (883.5, -138.3, -1733.0)), ((873.7, -120.1, -1698.1), (893.3, -120.1, -1653.8)),
                 ((857.7, -108.2, -1756.3), (908.6, -108.2, -1756.3))),
          ENDGAME: ((889.3, -93.1, -1787.9), (884.2, -84.7, -1991.8), (940.2, -85.7, -1806.6), (828.8, -85.7, -1802.8),
                    (969.6, -130.7, -1778.9), (800.4, -130.7, -1776.9))}
SEWER, CENTRE = (884.2, -84.7, -1991.8), (884.4, -79.2, -1809.0)  # the crystal down there, and the device
STANDS = {SOLAR: (897.4, -56.0, -1878.8), ARC: (898.4, -10.8, -1898.1), VOID: (872.6, -57.1, -1875.0), None: (868.1, -10.9, -1898.1)}


def part(place):
    return place % 10


def shut(place):
    """The areas where one has to turn back or dies that the client shall not watch in this part. Those that the script does not have from the
    start belong to single parts, but it does not say to which: we leave out the ones that a player or an enemy of this part comes near."""
    number, folder = part(place), FOLDERS[part(place)]
    crystals = [spot for group in HIDDEN.get(number, ()) for spot in (group if isinstance(group[0], tuple) else (group,))]
    spots = [*BRAZIERS.get(number, ()), *(STANDS.values() if number == NARROW else ()), *crystals, start(place)[0],
             *(missions.place(thing) for path, (_, thing) in paths(place).items() if path.startswith(f"战斗/{folder}/Monster"))]
    things = missions.script(place)
    return {key for name in combat.table("DungeonData").get(str(place), {}).get("startEvent", [])
            for key, area in combat.table("Ets2Data/OfflineLandMineData").get(name, {}).items()
            if things.get(key, {}).get("Edit", {}).get("isStartEntity") is False
            and any(missions.inside({**area, "scaleXYZ": [size + AROUND for size in area["scaleXYZ"]]}, spot) for spot in spots)}


def raid(place):
    """Whether a dungeon is a part of this raid."""
    return missions.names(place)[:1] in ([one] for one in SCRIPTS)


def dungeon(gameplay):
    """That of an activity, if we have its level script."""
    rule = combat.table("ActivityRuleData").get(str(gameplay), {})
    place = next(iter(rule.get("dungeonList") or []), None) if rule.get("gameplayType") == TYPE else None
    return place if place and raid(place) and missions.script(place) else None


def scripts():
    """For DRGATE_LEVELS (enemies.py)."""
    return [*SCRIPTS]


@functools.lru_cache(None)
def paths(place):
    """{the names of the folders and its own: (key, thing)}. Two parts have the same names."""
    things, found = missions.script(place), {}
    for key, thing in things.items():
        names, at = [], thing
        while at:
            names.append(at["Edit"].get("editName") or "")
            at = things.get(at["Edit"].get("parent"))
        found["/".join(names[::-1])] = key, thing
    return found


@functools.lru_cache(None)
def who(name):
    """The enemy that a group is named after."""
    kind = next((kind for word, kind in KINDS if word in name), "Legionary_SlugRifle")
    if kind is None or "Shinka" in kind:
        return "Common_Cabal_" + kind if kind else TENTACLE
    tier = "Head" if name.startswith("H") or "双倍" in name else "Elite" if "E" in name or "黄血" in name else "Normal"
    known = combat.table("BasePrefab/MonsterPrefab")
    if kind == "Psion_SniperRifle" and tier == "Head":
        return "M13_Cabal_Psion_SniperRifle_Head"
    return next(prefab for prefab in (f"Common_Cabal_{kind}_{level}" for level in (tier, "Elite", "Head", "Normal")) if prefab in known)


@functools.lru_cache(None)
def people(place, folder):
    """Everybody in a folder: [(name, prefab, spot, direction)]."""
    things = missions.script(place)
    return [(name.rsplit("/", 1)[1], thing.get("PrefabID") or who(name.rsplit("/", 1)[1]), tuple(missions.place(thing)),
             math.radians(missions.turn(things, thing))) for name, (_, thing) in paths(place).items()
            if name.startswith(f"战斗/{FOLDERS[part(place)]}/{folder}") and thing["Type"] in ("BatchSpawn", "Monster")]


def start(place):
    """Where he begins: (place, direction)."""
    x, y, z, yaw, *_ = combat.table("DungeonData")[str(place)]["bornPos"]["2"]
    return (x, y, z), yaw


class Leviathan:
    """The run of a session's player."""
    def __init__(self, session):
        self.session, self.orb = session, None
        self.leave()

    def leave(self):
        if self.orb:
            self.orb.put_away()
        self.data, self.plan, self.until, self.place = None, None, 0.0, None
        self.fires, self.lit = {}, {}  # brazier -> the entity of its fire; -> the element that it burns with
        self.crystals = {}  # entity -> (element, spot)
        self.held = None  # the element of the crystal or the energy that he carries
        self.gaze, self.stares = 0, math.inf  # how often he has been looked at, and when that happens again
        self.wards = {}  # enemies with a shield: id -> (enemy, element)
        self.motes, self.filled = {}, {}  # those that he carries; those in a brazier of the Narrow Encounter
        self.orb = None  # the orb of the Narrow Encounter
        self.to_come, self.quiet = [], 0.0  # enemies that wait until he is near; since when nobody has been there
        self.tasks, self.device, self.health, self.wears = [], None, 100, math.inf

    @property
    def harder(self):
        """What a hit of an enemy counts."""
        return ALONE if self.data else 1.0

    @property
    def box(self):
        """The name of the chest."""
        return f"{FOLDERS[part(self.session.dungeon)].lower()}通关宝箱"

    def run(self):
        """The properties of its data entity, for the beginning."""
        return {"avatarFragmentData": {self.session.avatar_id.decode(): {"fragmentNumMap": dict.fromkeys(ELEMENTS, 0)}}}

    def begin(self, data):
        self.leave()
        self.data, self.place = data, self.session.dungeon
        self.session.back = start(self.place)
        spots = [spot for _, _, spot, _ in people(self.place, "")]
        for a, b in ground.lanes([start(self.place)[0], *spots]):
            self.session.enemies.ground.learn(a, b, 1)
        self.plan = {PROW: self.prow, NARROW: self.narrow, CORNERED: self.cornered, ENDGAME: self.endgame}[part(self.place)]()
        self.until = time.monotonic() + 1.0

    def tick(self, now):
        if self.orb:
            self.orb.tick(now)
        if self.plan and now >= self.until:
            self.until = now + next(self.plan, math.inf)
        if self.data and self.session.position is not None and not self.session.combat.dead:
            self.take()
            self.stare(now)
            if now > self.wears and any(math.dist(enemy.pos, CENTRE) < AROUND_DEVICE for enemy in self.session.enemies.alive()):
                self.wears = now + WEARS
                self.wear()

    # ---- what stands there ----
    def make(self, name, spot=None, **props):
        """A thing of the level script, or the same somewhere else."""
        things = missions.script(self.place)
        key, thing = paths(self.place)[f"战斗/{FOLDERS[part(self.place)]}/{name}"]
        return self.session.create_in_space(thing["Type"], {**missions.ids(things, key), **props}, spot or missions.place(thing))

    def near(self, spot, metres):
        return math.dist(self.session.position, spot) < metres

    def tell(self, *texts, at=None):
        """What he has to do now. at: with a mark in the world."""
        for number in range(max(len(self.tasks), len(texts))):
            if number < len(self.tasks):
                self.session.entity_call("Task.EndEtsTaskNode", self.tasks[number], True, eid=self.session.avatar_id)
        self.tasks = [f"leviathan{next(self.session.combat.numbers)}" for _ in texts]
        for node, text in zip(self.tasks, texts):
            title = TITLES[part(self.place)]
            self.session.entity_call("Task.StartEtsTaskNode", node, 1, {
                "taskTitle": title, "nodeTitle": title, "nodeDesc": text, "style1_type": "Text", "guideModType": int(bool(at)),
                "targetType": 1, "position": list(at or self.session.position), "shapeType": 1, "range": 0.1}, {}, eid=self.session.avatar_id)

    def say(self, message):
        self.session.entity_call("ShowTipsByMessageID", message, eid=self.session.avatar_id)

    def buff(self, eid, number, stacks=1):
        """The client shows it. 0 stacks: not any more."""
        me = self.session.avatar_id.decode()
        if stacks > 1:  # it has the buff already
            self.session.set_attr(eid, ["BuffLite_syncBuffData", number, "stackNum"], stacks, gate.PROP_INT)
            return
        for name, value in (("syncBuffData", {"cid": number, "buffID": number, "buffLevel": 1, "stackNum": stacks, "casterID": me}),
                            ("detailBuffData", {"cid": number, "maxStackNum": 10, "startTime": time.time(), "endTime": -1.0, "duration": -1.0,
                                                "effectInterval": 1.0, "targetID": eid.decode()})):
            self.session.set_attr(eid, ["BuffLite_" + name, number], value if stacks else None)

    def ward(self, enemy, element, on=True):
        """Nothing hurts an enemy, until somebody comes with the energy of this element."""
        self.session.strikes.protect(enemy, on)
        self.buff(enemy.eid, WARD[element], int(on))

    # ---- fires ----
    def burn(self, brazier, spot, element, name="大火"):
        """A brazier burns with another flame, or not at all (element 0)."""
        if brazier in self.fires:
            self.session.remove_entity(self.fires.pop(brazier))
        if element:
            twin = brazier % 2 and part(self.place) != NARROW
            self.fires[brazier] = self.make(self.flame(element, name) + ("1" if twin else ""), spot)

    def flame(self, element, name):
        return f"机制/{NAMES[element]}系/{NAMES[element]}{name}" if part(self.place) == NARROW else f"机制/{NAMES[element]}{name}"

    def glows(self):
        """The places of the fires that burn."""
        spots = BRAZIERS.get(part(self.place)) or [*STANDS.values()]
        return [spots[brazier] for brazier in self.fires if self.lit.get(brazier)] if part(self.place) != CORNERED else [
            missions.place(paths(self.place)[f"战斗/Part4/场景模型特效{number}"][1]) for number in ("", 1, 2)]

    def stare(self, now):
        """Leviathan's Gaze grows, unless he is near a fire. With ten stacks it hurts."""
        if now < self.stares or self.session.strikes.done:
            return
        self.stares = now + GAZES
        if any(self.near(spot, WARM) for spot in self.glows()):
            self.calm()
            return
        if self.gaze == MOST_GAZE:
            self.session.combat.wound(None, PAIN, None)
        self.gaze = min(MOST_GAZE, self.gaze + 1)
        self.buff(self.session.avatar_id, GAZE, self.gaze)

    def calm(self):
        if self.gaze:
            self.gaze = 0
            self.buff(self.session.avatar_id, GAZE, 0)

    # ---- crystals ----
    def lay(self, element, spot, twin=""):
        name = "机制/最终电弧水晶" if element == ARC and part(self.place) == ENDGAME else f"机制/{NAMES[element]}水晶{twin}"
        self.crystals[self.make(name, spot)] = element, spot

    def take(self):
        """He walks over a crystal. He can only have one."""
        for eid, (element, spot) in [*self.crystals.items()]:
            if not self.held and self.near(spot, TOUCH):
                del self.crystals[eid]
                self.session.remove_entity(eid)
                self.carry(element)

    def carry(self, element):
        me, had, self.held = self.session.avatar_id, self.held, element
        for number in (CRYSTAL[had], INTERDICT) if had else ():
            self.buff(me, number, 0)
        for number in (CRYSTAL[element], INTERDICT) if element else ():
            self.buff(me, number)

    def remember(self):
        """The six braziers show for a moment which crystal each needs. Returns that."""
        elements = [*ELEMENTS, *ELEMENTS]
        random.shuffle(elements)
        spots = BRAZIERS[part(self.place)]
        for brazier, (spot, element) in enumerate(zip(spots, elements)):
            self.burn(brazier, spot, element, "初火")
        yield WARNED
        self.say(DIMS)
        yield SHOWN - WARNED
        for brazier, spot in enumerate(spots):
            self.burn(brazier, spot, 0)
        return elements

    def light(self, elements):
        """He stands at a brazier with the right crystal."""
        for brazier, spot in enumerate(BRAZIERS[part(self.place)]):
            if self.held == elements[brazier] and brazier not in self.lit and self.near(spot, REACH):
                self.lit[brazier] = self.held
                self.burn(brazier, spot, self.held)
                self.carry(None)
                self.calm()
                self.session.log(f"leviathan: {len(self.lit)} braziers burn")

    # ---- enemies ----
    def crowd(self, folder):
        """They come when he is near."""
        self.to_come += people(self.place, folder)
        self.quiet = time.monotonic()

    def come(self, name, prefab, spot, yaw):
        return self.session.enemies.come(name, [prefab], spot, yaw, None, {}).members[0]

    def beaten(self):
        """Whether all of them are dead. Twice a second."""
        session, now = self.session, time.monotonic()
        room = CROWD - len(session.enemies.alive(["leviathan"]))
        for one in sorted(self.to_come, key=lambda one: math.dist(one[2], session.position))[:max(0, room)]:
            name, prefab, spot, yaw = one
            if math.dist(spot, session.position) < SEES and abs(spot[1] - session.position[1]) < HIGH:
                self.to_come.remove(one)
                self.come("leviathan", prefab, spot, yaw)
        alive = session.enemies.alive(["leviathan"])
        if alive:
            self.quiet = now
            session.enemies.hunt()
        elif self.to_come and now > self.quiet + LATE:  # he does not find them
            name, prefab, _, yaw = self.to_come.pop(0)
            self.come("leviathan", prefab, session.position, yaw)
        return not alive and not self.to_come

    def killed(self, enemy):
        """The player has killed an enemy."""
        if self.data and part(self.place) == NARROW and not self.session.strikes.done:
            stand = min((one for one in STANDS if one), key=lambda one: math.dist(STANDS[one], enemy.pos))
            item = next(item for item, element in MOTES.items() if element == stand)
            for number in range(EACH):
                turn = math.tau * (number + random.random()) / EACH
                self.session.rewards.lay(item, (enemy.pos[0] + 1.5 * math.sin(turn), enemy.pos[1], enemy.pos[2] + 1.5 * math.cos(turn)))

    # ---- the four parts ----
    def prow(self):
        """Six braziers, and six crystals of the same elements, which are there when the enemies are dead."""
        self.tell(LIGHT)
        elements = yield from self.remember()
        self.stares = time.monotonic() + GAZES
        left = random.sample(range(6), 6)
        for folder, spots in zip(("MonsterT0/上长廊", "MonsterT0/下长廊", "MonsterT0/下半山腰"), HIDDEN[PROW]):
            self.crowd(folder)
            while not self.beaten():
                self.light(elements)
                yield 0.5
            for spot in spots:
                self.lay(elements[left.pop()], spot, "1" if spot is spots[1] else "")
            self.say(APPEARED)
        while len(self.lit) < 6:
            self.light(elements)
            yield 0.3
        yield from self.won()

    def narrow(self):
        """Enemies leave motes. A brazier that is full of them gives the energy that breaks the shield of one of four enemies."""
        self.tell(ORBS)
        extra = random.choice(ELEMENTS)
        elements = {number: element or extra for number, element in enumerate(STANDS)}
        spots, me = [*STANDS.values()], self.session.avatar_id.decode()
        for number, element in elements.items():
            self.burn(number, spots[number], element, "初火")
            self.lit[number], self.filled[number] = element, 0
        self.motes, self.stares = dict.fromkeys(ELEMENTS, 0), time.monotonic() + GAZES
        crowd = people(self.place, "MonsterT0")
        guarded, shields = [one for one in crowd if one[0].startswith("Head")], random.sample([*elements.values()], 4)
        self.to_come, self.wards = [one for one in crowd if one not in guarded], {}
        for (_, prefab, spot, yaw), element in zip(guarded, shields):
            enemy = self.come("warded", prefab, spot, yaw)
            self.wards[enemy.eid] = enemy, element
            self.ward(enemy, element)
        told = False
        while self.session.enemies.alive(["warded"]):
            if self.beaten():
                self.crowd("MonsterT0/左边" if random.random() < 0.5 else "MonsterT0/右边")
                self.to_come = [one for one in self.to_come if not one[0].startswith("Head")]
            for number, element in elements.items():
                if self.near(spots[number], REACH):
                    if self.motes[element]:
                        self.filled[number] += self.motes[element]
                        self.motes[element] = 0
                        self.session.set_attr(self.data, ["avatarFragmentData", me, "fragmentNumMap", element], 0, gate.PROP_INT)
                        self.burn(number, spots[number], element, "小火" if self.filled[number] < FULL / 2 else "中火")
                        self.calm()
                    if self.filled[number] >= FULL and not self.orb and any(shield == element for _, shield in self.wards.values()):
                        self.filled[number] -= FULL
                        self.burn(number, spots[number], element, "大火")
                        self.orb = orbs.Orb(self.session, element, spots[number], self.strike)
                        if not told:
                            told = True
                            self.tell(ORBS, BREAK)
            yield 0.4
        yield from self.won()

    def pick(self, item):
        """He has walked over a mote."""
        if self.data and self.motes:
            element = MOTES[item]
            self.motes[element] += 1
            self.session.set_attr(self.data, ["avatarFragmentData", self.session.avatar_id.decode(), "fragmentNumMap", element],
                                  self.motes[element], gate.PROP_INT)

    def share(self, enemy):
        return self.session.monsters.get(enemy.eid, 0.0) / self.session.full.get(enemy.eid, 1.0)

    def use(self, eid):
        """He has used something."""
        if self.orb and eid == self.orb.eid:
            self.orb.take()

    def fallen(self):
        """He has died: the orb that he carried is back at its brazier."""
        if self.orb and self.orb.own:
            self.orb.lie(self.orb.home)

    def strike(self, eid):
        """The orb has hit an enemy. Says whether that has broken his shield."""
        enemy, element = self.wards.get(eid, (None, None))
        if not enemy or element != self.orb.element:
            return False
        del self.wards[eid]
        self.ward(enemy, element, False)
        self.orb = None
        return True

    def cornered(self):
        """Dadaak cannot be hurt from half of his health on, until the war beast is dead."""
        for number in ("", 1, 2):
            self.make(f"场景模型特效{number}")
        _, *beast = next(one for one in people(self.place, "MonsterT0") if "WarBeast_Default_Boss" in one[1])
        _, *chief = next(one for one in people(self.place, "MonsterT0") if "MiniBoss" in one[1])
        self.tell(BOSS, at=chief[1])
        self.stares = time.monotonic() + GAZES
        self.crowd("MonsterT0/第1波")
        boss = self.come("boss", *chief)
        while self.share(boss) > 0.5:
            self.beaten()
            yield 0.4
        self.session.strikes.protect(boss, True)
        self.tell(BEAST, at=beast[1])
        dog = self.come("beast", *beast)
        self.crowd("MonsterT0/第2波")
        while self.share(dog) > 0:
            self.beaten()
            yield 0.4
        self.session.strikes.protect(boss, False)
        self.tell(BOSS, at=boss.pos)
        waves = ["第3波", "第4波", "第5波"]
        while self.share(boss) > 0:
            if self.beaten() and waves:
                self.crowd("MonsterT0/" + waves.pop(0))
            yield 0.4
        yield from self.won()

    def endgame(self):
        """Zau'ul. From two thirds of his health on nothing hurts him until there is a crystal from the sewers, and from one third on until the
        six braziers burn."""
        _, *chief = next(one for one in people(self.place, "Monster") if "Centurion_BFG_Boss" in one[1])
        self.tell(BOSS, at=chief[1])
        self.stares = time.monotonic() + GAZES
        waves = ["第一波", "第二波", "第三波"]
        self.crowd("Monster/中间/" + waves[0])
        boss = self.come("boss", *chief)

        def fight(until):
            nonlocal waves
            while self.share(boss) > until:
                if self.beaten():
                    waves = waves[1:] + waves[:1]
                    self.crowd("Monster/中间/" + waves[0])
                yield 0.4

        yield from fight(2 / 3)
        self.session.strikes.protect(boss, True)
        self.device = self.make("机制/0506爬塔保护装置", Status_state=2, maxhp=100.0, hp=99.9,
                                finalValue={"maxHP": 100.0}, **SHAPE)
        self.session.set_props(self.device, {"hp": 100.0})  # its display follows the changes
        self.wears = time.monotonic() + WEARS
        self.say(SEWERS)
        self.tell(DEVICE, SEEK, at=SEWER)
        self.crowd("Monster/里面")
        while not self.beaten():
            yield 0.4
        self.lay(SOLAR, SEWER)
        while not (self.held and self.near(CENTRE, REACH)):
            self.beaten()
            yield 0.4
        self.carry(None)
        self.calm()
        elements = yield from self.remember()
        self.session.strikes.protect(boss, False)
        self.tell(DEVICE, BOSS, at=boss.pos)
        yield from fight(1 / 3)
        self.session.strikes.protect(boss, True)
        self.tell(DEVICE, SIX)
        self.say(APPEARED)
        self.crowd("Monster/两侧斜坡")
        for number, (spot, element) in enumerate(zip(HIDDEN[ENDGAME], random.sample(elements, 6))):
            self.lay(element, spot)
        while len(self.lit) < 6:
            self.light(elements)
            self.beaten()
            yield 0.4
        self.wears = math.inf
        self.session.strikes.protect(boss, False)
        self.tell(STOKE, at=boss.pos)
        yield from fight(0)
        yield from self.won()

    def wear(self):
        """The device has been hit."""
        self.health = max(0, self.health - 1)
        self.session.set_props(self.device, {"hp": float(self.health)})
        if not self.health:
            self.plan = None
            self.finish()
            self.session.strikes.lost()

    def finish(self):
        self.stares, self.wears, self.to_come = math.inf, math.inf, []
        self.tell()
        self.carry(None)
        if self.orb:
            self.orb = self.orb.remove()
        self.calm()

    def won(self):
        self.finish()
        while self.session.combat.dead:
            yield 0.5
        yield 1.0
        self.session.strikes.won()
