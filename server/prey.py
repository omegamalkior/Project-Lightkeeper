"""Morgran's Prey (Activities > Adventures, docs/prey.md): five rounds of a minute and a half against waves of enemies. In each one the player needs
a number of points. Before it he chooses one of two mutators, which make the enemies harder and worth more, and they all stay.

What the live server did with the mutators is known only by what the client says about each: that is done here for some of them
(EFFECTS), and how much it is, where the text has no number, is ours.

Tables of the client: MutatorDungeonConfData (rounds, seconds, points), MutatorsData, MutatorMonsterScoreData and MutatorPlaySkillScoreData (what a
kill is worth), and the level scripts of the waves, one for each of the three areas (Mutator_JSC_corridor), and one more for its bosses. They have
the groups, their places and their order. Who belongs to a group only its name says (KINDS)."""
import functools
import json
import math
import os
import random
import re
import time

import combat
import gate
import ground
import missions

TYPE = 7  # ActivityRuleData.gameplayType
ENTITY = "MutatorDataEntity"
AREAS = "corridor", "factory", "lake"  # by the last digit of MutatorDungeonConfData.normalRegionsID
WAVES = "Mutator_JSC_"
BOX = "关底宝箱"
CHOOSE, SHOWN = 20.0, 9.0  # seconds that the client counts down for him to choose, and shows what he has got before he goes to the enemies
DRAWN = 2.0  # seconds until the window has drawn another mutator
READY = 6.0  # seconds until a round begins; ours
STREAK = 8.0  # seconds between two special kills of a streak (KILL_STREAK_TIME of the client)
CROWD, LEFT = 18, 3  # so many enemies at the same time, and so few are left when the next group comes; ours
ALONE = 3  # the points are for a fireteam of three: one player needs a third of them; ours
BESIDE = 14.0  # metres: from where he comes to an area the enemies can walk to places that are so near; ours
MISSED = -1.0
SPECIAL = 1, 2, 3, 4, 5  # MutatorPlaySkillScoreData: in the air, precise, with a signature ability, unscathed, with the Super
AIRBORNE, PRECISE, SIGNATURE, UNSCATHED, SUPER = SPECIAL
UNHURT = 5.0  # seconds without a wound for an unscathed kill; ours
AGAIN, OTHER = 1, 2  # Mutator.SelectRetry
EASY = 3  # MutatorsData.mutatorCatagory of those on the left; the harder ones are on the right
STYLES = {"": 4, "近战": 2, "狙击": 2, "精英": 2, "飞行": 1}  # how the enemies of a round fight, and how often each is; ours

# The mutators that do something here, by their number in MutatorsData. Base enemies are the common ones, powerful the others
RAMPAGE, BLAST, PULSE, MANIA, GLASS, HELMET, IMPACT, NUKE, INJECTION = 1001, 1002, 1006, 1007, 1021, 1024, 1101, 1105, 1106
DIZZY, GROWTH, GENES, SICK, ENTANGLED, ALARM, CHAMELEON, LYSIS, ARMOR, SWEET = 1014, 1107, 1108, 1115, 1117, 1118, 1119, 1120, 1121, 1122
EFFECTS = (RAMPAGE, BLAST, PULSE, MANIA, GLASS, HELMET, IMPACT, NUKE, INJECTION, DIZZY, GROWTH, GENES, SICK, ENTANGLED, ALARM, CHAMELEON, LYSIS,
           ARMOR, SWEET)
BOOMS = {BLAST: (0.3, 4.0, 100.0), MANIA: (1.5, 5.0, 150.0), NUKE: (3.0, 9.0, 250.0)}  # seconds, metres, damage; ours but for the 1.5

# The words in the name of a group, by race: who that is, and how many. The first that fits. Names of the makers are left as they are
KINDS = {
    "Fallen": (("狙击", "Vandal_WireRifle", 2), ("长矛", "Wretch_Spear", 3), ("劫匪", "Dreg_Pistol", 3), ("暴徒", "Marauder_Blade", 2),
               ("小队", "Dreg_Pistol", 4), ("飞机", "Shank_Pistol", 3), ("近战", "Captain_Blade", 1), ("精英", "Captain_Rifle", 1),
               ("", "Vandal_Rifle", 3)),
    "Cabal": (("狙击", "Psion_SniperRifle", 2), ("狗", "WarBeast_Default", 3), ("盾哥", "Phalanx_SlugRifle", 2), ("机枪", "Colossus_HeavySlugThrower", 1),
              ("火枪", "Incendior_MagmaThrower", 1), ("刀哥|近战", "Gladiator_Cleaver", 1), ("百夫长", "Centurion_Bolter", 1), ("炮台", "Scorpius_Default", 1),
              ("士兵", "Legionary_SlugRifle", 3), ("精英", "Centurion_BFG", 1), ("", "Legionary_SlugRifle", 3)),
    "Hive": (("狙击", "Acolyte_SoulfireRifle", 2), ("怨魂|狗", "Thrall_Default", 3), ("自爆", "Thrall_Cursed", 2), ("女巫", "Wizard_Default", 1),
             ("死灵|眼睛", "Shrieker_Default", 1), ("欧哥", "Ogre_Default", 1), ("盾哥|刀哥|近战", "Knight_Cleaver", 1), ("骑士", "Knight_Splinter", 1),
             ("精英", "Knight_Boomer", 1), ("", "Acolyte_Shredder", 3))}
ORDER = "第一波|引入", "第二波|主要", "循环"  # the waves of a place, by the name of what they are in


def conf(gameplay):
    return combat.table("MutatorDungeonConfData").get(str(gameplay), {})


@functools.lru_cache(None)
def script(name):
    try:
        with open(os.path.join(missions.LEVELS, name + ".json"), encoding="utf-8") as f:
            return json.load(f)["Entities"]
    except OSError:
        return {}


def dungeon(gameplay):
    """That of an activity which can be played here: its data entity is the common one (the hardest forms have another), and the waves are there."""
    rule = combat.table("ActivityRuleData").get(str(gameplay), {})
    place = next(iter(rule.get("dungeonList") or []), None) if rule.get("gameplayType") == TYPE and conf(gameplay) else None
    if combat.table("DungeonData").get(str(place), {}).get("dataEntity") != ENTITY:
        return None
    return place if missions.script(place) and all(script(WAVES + area) and script(f"{WAVES}{area}_boss") for area in AREAS) else None


def scripts():
    """For DRGATE_LEVELS (enemies.py)."""
    return [name for area in AREAS for name in (WAVES + area, f"{WAVES}{area}_boss")] + ["Mutator_Iron_Total"]


def names(things, thing):
    """What a thing is called, and all that it is in, from the inside."""
    found = []
    while thing:
        found.append(thing["Edit"].get("editName") or "")
        thing = things.get(thing["Edit"].get("parent"))
    return found


def who(race, name):
    """The enemies of a group: their prefabs."""
    kind, number = next((kind, number) for words, kind, number in KINDS[race] if re.search(words, name))
    known = combat.table("BasePrefab/MonsterPrefab")
    ranks = ("Elite", "Normal") if "精英" in name else ("Normal", "Elite")
    forms = [form for form in (f"Common_{race}_{kind}_{rank}" for rank in ranks) if form in known]
    return forms[:1] * (1 if "精英" in name else number)


@functools.lru_cache(None)
def groups(area, boss=False):
    """The groups of an area: {(race, style): {place: [[(prefabs, spot, direction)] for each wave]}}. Those with "洋葱" belong to a mutator."""
    things, found = script(f"{WAVES}{area}_boss" if boss else WAVES + area), {}
    for thing in things.values():
        if thing["Type"] != "BatchSpawn" or not missions.place(thing):
            continue
        name, *around = names(things, thing)
        inside = " ".join(around)
        race = next((race for race in KINDS if race in inside), None)
        number = next((at for at, words in enumerate(ORDER) if re.search(words, around[0] if around else "")), None)
        if not race or number is None or "洋葱" in name:
            continue
        style = next((style for style in STYLES if style and f"{race}{style}" in inside), "")
        place = name.split("-")[0] if not boss else ""
        waves = found.setdefault((race, style), {}).setdefault(place, [[], [], []])
        waves[number].append((who(race, name), tuple(missions.place(thing)), missions.turn(things, thing)))
    return found


@functools.lru_cache(None)
def lanes(area):
    """Where the enemies of an area can walk."""
    things = [thing for name in (WAVES + area, f"{WAVES}{area}_boss") for thing in script(name).values()]
    return ground.lanes([missions.place(thing) for thing in things if thing["Type"] in ("BatchSpawn", "Monster") and missions.place(thing)],
                        [[node["Property"]["node"] for node in thing["Property"].get("nodeList") or ()] for thing in things
                         if thing["Type"] == "MonsterAIPath"])


def bosses(area):
    """{race: (prefab, spot, direction)}"""
    things = script(f"{WAVES}{area}_boss")
    return {race: (thing["PrefabID"], tuple(missions.place(thing)), missions.turn(things, thing)) for thing in things.values()
            if thing["Type"] == "Monster" for race in KINDS if f"_{race}_" in thing.get("PrefabID", "")}


def start(place):
    """Where he begins: (place, direction)."""
    things = missions.script(place)
    return next((tuple(missions.place(thing)), math.radians(missions.turn(things, thing))) for thing in things.values()
                if thing["Type"] == missions.BORN)


def tier(prefab):
    """How great an enemy is, as the tables of points call it."""
    number = combat.table("BasePrefab/MonsterPrefab").get(prefab, {}).get("numericTier", 1)
    return number, combat.table("MonsterRank").get(str(number), {}).get("Property", {}).get("rank", "Normal")


def way_in(place, area, before):
    """Where he comes to an area from another one: (position, direction). The points are called "复活点 1-2": 1 is the lake, 2 the corridor,
    3 the factory."""
    things, numbers = missions.script(place), {"lake": "1", "corridor": "2", "factory": "3"}
    points = {re.sub("[^0-9-]", "", thing["Edit"].get("editName") or ""): thing for thing in things.values() if thing["Type"] == "ProcessRebornPoint"}
    fits = [thing for name, thing in sorted(points.items()) if name.endswith("-" + numbers[area])]
    thing = points.get(f"{numbers.get(before)}-{numbers[area]}") or random.choice(fits)
    return tuple(missions.place(thing)), math.radians(missions.turn(things, thing))


def offers(chosen):
    """The two mutators that he can choose from before a round: an easy one and a harder one. Which ones the live server had in its groups is not
    known: here it is those that do something (EFFECTS), without those that do not go with the ones he has."""
    table = combat.table("MutatorsData")
    out = {*chosen, *(int(other) for one in chosen for other in table[str(one)].get("conflict") or ())}
    found = [one for one in EFFECTS if str(one) in table and one not in out and not set(chosen) & set(table[str(one)].get("conflict") or ())]
    random.shuffle(found)
    found.sort(key=lambda one: table[str(one)].get("mutatorCatagory") != EASY)
    return [found[0], found[-1]] if len(found) > 1 else []


class Prey:
    """The run of a session's player."""
    box = BOX

    def __init__(self, session):
        self.session = session
        self.leave()

    def leave(self):
        self.gameplay, self.data, self.plan, self.until = None, None, None, 0.0
        self.round, self.score, self.most, self.chosen, self.offer = 0, 0, 0, [], []
        self.special, self.streak, self.last, self.running = AIRBORNE, 0, 0.0, False
        self.vote, self.sure, self.taught = None, False, set()  # taught: the areas where the enemies know their way
        self.waves, self.stock = [], []  # the groups that are still to come in this round, and all of them
        self.calm()

    def calm(self):
        """Nothing goes on that a mutator has begun."""
        self.soon = []  # (when, what, *with what)
        self.born, self.struck_at, self.dizzy = {}, {}, set()  # enemy -> since when, when it was hit last; those that a blow has hit
        self.colours = {}  # enemy -> (the element that does not hurt it, since when)
        self.sick, self.healed = 0.0, 0.0  # until when nothing heals him; when the enemies were healed last

    def run(self):
        """The properties of its data entity, for the beginning."""
        return {"curRound": 0, "maxRound": conf(self.session.strikes.gameplay)["maxRound"], "roundDuration": self.seconds, "curScore": 0,
                "maxScore": self.goal, "lastRoundMaxScore": 0, "curKillStreakLevel": 0, "killStreakTime": 0.0,
                "roundStartTime": 0.0, "roundEndTime": 0.0, "curMutator1": 0, "curMutator2": 0,
                "curMutator3": 0, "mutatorsChoseTime": MISSED, "retryChoseTime": MISSED,
                "mutator1List": [], "mutator2List": [], "mutator3List": [], "confirmList": [], "againList": [], "changeAgainList": [],
                "selectedMutators": []}

    @property
    def seconds(self):
        return float(conf(self.session.strikes.gameplay).get("roundDuration", 90))

    @property
    def goal(self):
        """The points that a round needs."""
        return conf(self.session.strikes.gameplay)["maxScore"][0] // ALONE

    def tell(self, **props):
        self.session.set_props(self.data, props)

    def lists(self, name, values):
        """The client only listens to a list when one of its elements changes."""
        mine = self.shown.setdefault(name, [])
        while mine and mine != values[:len(mine)]:
            self.session.list_pop(self.data, name, len(mine) - 1)
            mine.pop()
        for value in values[len(mine):]:
            self.session.list_append(self.data, name, value)
            mine.append(value)

    def begin(self, data):
        self.leave()
        self.gameplay, self.data, self.shown = self.session.strikes.gameplay, data, {}
        self.special = random.choice(SPECIAL)
        self.session.set_props(self.session.avatar_id, {"Mutator_playSkillScoreID": self.special})
        self.plan, self.until = self.game(), time.monotonic() + 3.0

    def tick(self, now):
        if self.plan and now >= self.until:
            self.until = now + next(self.plan, math.inf)
        for event in [event for event in self.soon if event[0] <= now]:
            self.soon.remove(event)
            event[1](*event[2:])
        if GENES in self.chosen and now > self.healed + 0.5:
            self.healed = now
            for enemy in self.session.enemies.alive():
                if self.base(enemy) and now - self.struck_at.get(enemy.eid, -math.inf) < 3:
                    self.mend(enemy.eid, 0.05)

    # ---- the course ----
    def game(self):
        rounds, area, place = conf(self.gameplay)["maxRound"], None, self.session.dungeon
        for self.round in range(1, rounds + 1):
            before, area = area, random.choice([one for one in AREAS if one != area])
            spot = way_in(place, area, before)
            yield from self.choose()
            yield from self.play(area, self.round == rounds, spot)
            while self.score < self.most:
                yield from self.ask()
                yield from self.play(area, self.round == rounds, spot)
        while self.session.combat.dead:
            yield 0.5
        self.session.teleport(*start(place))  # where the chest is
        yield 3.0
        self.session.strikes.won()

    def choose(self):
        """He gets one of two mutators. If he does not say which, it is the first."""
        self.offer = offers(self.chosen)
        if not self.offer:
            return
        self.vote, self.sure = None, False
        for name in ("mutator1List", "mutator2List", "confirmList"):
            self.lists(name, [])
        self.tell(curMutator1=self.offer[0], curMutator2=self.offer[1], curRound=self.round, curScore=0, maxScore=self.goal)
        self.tell(mutatorsChoseTime=time.time())
        end = time.monotonic() + CHOOSE
        while not self.sure and time.monotonic() < end:
            yield 0.2
        yield from self.chose(self.offer[self.vote or 0])
        self.tell(mutatorsChoseTime=MISSED)

    def chose(self, mutator):
        self.chosen = [*self.chosen, mutator]
        self.session.log(f"prey: round {self.round}, mutators {self.chosen}")
        self.lists("selectedMutators", self.chosen)  # the window shows it, then all of them, and closes
        yield SHOWN

    def ask(self):
        """The round is lost: he tries it again with the same mutators, or gets another one, by chance, for the last of them."""
        self.vote, self.sure = None, False
        for name in ("againList", "changeAgainList", "confirmList"):
            self.lists(name, [])
        self.tell(retryChoseTime=time.time())
        end = time.monotonic() + CHOOSE
        while not self.sure and time.monotonic() < end:
            yield 0.2
        others = offers(self.chosen[:-1])
        if self.vote == OTHER and others:
            self.chosen = [*self.chosen[:-1], next(one for one in others if one != self.chosen[-1])]
            self.lists("selectedMutators", self.chosen)
        self.tell(retryChoseTime=MISSED)
        if self.vote == OTHER:  # the window draws the new one, and only goes on when it hears of it once more
            yield DRAWN
            self.session.list_put(self.data, "selectedMutators", len(self.chosen) - 1, self.chosen[-1])
        yield SHOWN

    def select(self, number):
        """What he has tapped in the window."""
        self.vote, me = number, self.session.avatar_id.decode()
        for place, name in enumerate(("mutator1List", "mutator2List")):
            self.lists(name, [me] if place == number else [])

    def select_again(self, number):
        """The same after a lost round."""
        self.vote, me = number, self.session.avatar_id.decode()
        for place, name in ((AGAIN, "againList"), (OTHER, "changeAgainList")):
            self.lists(name, [me] if place == number else [])

    def confirm(self):
        self.sure = True
        if self.vote != OTHER:
            self.lists("confirmList", [self.session.avatar_id.decode()])

    def play(self, area, boss, spot):
        """One round. In the live game he flies to the area; here he is brought there."""
        self.score, self.most, self.streak = 0, self.goal, 0
        self.tell(curRound=self.round, curScore=0, maxScore=self.most, curKillStreakLevel=0)
        self.tell(roundEndTime=time.time())  # the client says which round comes, and opens the page with the points
        while self.session.combat.dead:
            yield 0.5
        self.session.back = spot
        self.session.teleport(*spot)
        self.prepare(area, boss)
        # Stand-in for the ammunition box until its placement and interaction are known.
        supply = self.session.rewards.supply(spot[0])
        yield READY
        self.tell(roundStartTime=time.time())
        end, self.running = time.monotonic() + self.seconds, True
        while self.score < self.most and time.monotonic() < end:
            self.reinforce()
            yield 0.5
        self.running, self.waves = False, []
        self.session.rewards.remove(supply)
        self.calm()
        for enemy in self.session.enemies.alive():
            self.session.enemies.vanish(enemy)
        self.session.log(f"prey: round {self.round}: {self.score} of {self.most}")
        self.tell(roundEndTime=time.time())
        yield 3.0

    def prepare(self, area, boss):
        """Who comes in this round: one race in one style, in both places of the area in turn, again and again."""
        found = groups(area, boss)
        if area not in self.taught:
            self.taught.add(area)
            for a, b in [*lanes(area), *((self.session.back[0], a) for a, _ in lanes(area) if math.dist(a, self.session.back[0]) < BESIDE)]:
                self.session.enemies.ground.learn(a, b, 1)
        kinds = list(found)
        race, style = random.choices(kinds, [STYLES[style] for _, style in kinds])[0]
        places = list(found[race, style].values())
        self.waves = [group for number in range(len(ORDER)) for place in places for group in place[number]]
        if boss:
            prefab, spot, yaw = bosses(area)[race]
            self.waves.insert(0, ([prefab], spot, yaw))
        self.stock = list(self.waves)
        self.session.log(f"prey: {area}, {race} {list(STYLES).index(style)}, {len(self.waves)} groups")

    def reinforce(self):
        number = len(self.session.enemies.alive())
        while number < CROWD:
            if not self.waves:
                if number > LEFT:
                    break
                self.waves = [group for group in self.stock if not missions.is_boss(group[0])]
            prefabs, spot, yaw = self.waves.pop(0)
            for prefab, place, turned in missions.stand(prefabs, spot, yaw):
                self.come(prefab, place, turned)
            number += len(prefabs)
        self.session.enemies.hunt()

    def come(self, prefab, place, turned):
        for enemy in self.session.enemies.come("prey", [prefab], place, math.radians(turned), None, {}).members:
            self.born[enemy.eid] = time.monotonic()

    # ---- the mutators ----
    def base(self, enemy):
        """Whether it is a common enemy. The others are the powerful ones."""
        return tier(enemy.prefab_id)[1] == "Normal"

    def has(self, *mutators):
        return self.running and any(mutator in self.chosen for mutator in mutators)

    def near(self, monster, radius):
        """Other enemies there."""
        return self.session.nine.gifts.near(self.session.places[monster], radius, monster)

    def mend(self, monster, share):
        session, most = self.session, self.session.full.get(monster, 0.0)
        if 0 < session.monsters.get(monster, 0) < most:
            session.monsters[monster] = min(most, session.monsters[monster] + share * most)
            session.set_props(monster, {"hp": session.monsters[monster]})

    def taken(self, monster, enemy, amount, weak, how):
        """What is left of a hit of the player's, or becomes of it. how: the id of the weapon, or the number of the skill."""
        if not self.running or how is None:
            return amount
        gun, now = isinstance(how, str), time.monotonic()
        amount *= (2.0 if self.has(GLASS) else 1.0) * (1.5 if self.has(ARMOR) else 1.0) / (2.5 if self.has(ENTANGLED) else 1.0)
        if self.has(HELMET):
            amount *= 0.6 if weak else 1.3
        if self.has(SWEET) and gun:
            amount *= 1.6 if weak else 0.6
        if not self.base(enemy):
            if self.has(INJECTION) and self.near(monster, 8.0):
                amount *= 0.5
            if self.has(DIZZY):
                if not gun and self.session.abilities.place(how) == "activeSkill_3":
                    self.dizzy.add(monster)
                amount *= 1.0 if monster in self.dizzy else 0.25
            if self.has(CHAMELEON):
                role = combat.table("RoleData").get(self.session.characters.role, {})
                element = (combat.table("WeaponData").get(how, {}) if gun else role).get("elementType")
                kind, since = self.colours.get(monster, (None, -math.inf))
                if element and kind == element:
                    amount = 0.0
                elif element and now - since > 5:
                    self.colours[monster] = element, now
        return min(amount, 0.25 * self.session.full[monster]) if self.has(ARMOR) else amount

    def struck(self, monster, amount, how):
        """A hit was that hard."""
        if self.running and how is not None:
            now, before = time.monotonic(), self.struck_at.get(monster, -math.inf)
            self.struck_at[monster], enemy = now, self.session.enemies.find(monster)
            if self.has(ENTANGLED):
                self.session.nine.gifts.blast(self.session.places[monster], 8.0, amount, monster)
            if self.has(PULSE) and enemy and self.base(enemy) and now - before > 1:
                self.session.nine.gifts.blast(self.session.places[monster], 8.0, 0.3 * amount, monster)
                self.hurt(enemy, 8.0, 40.0)

    def rampaging(self, enemy):
        """Common enemies at or below half health, while Rampage is active."""
        return (self.has(RAMPAGE) and 0 < self.session.monsters.get(enemy.eid, 0) <= self.session.full.get(enemy.eid, 0) / 2
                and self.base(enemy))

    def harder(self, enemy):
        """How much more an enemy hurts him."""
        if not self.running:
            return 1.0
        if self.has(SICK):
            self.sick = time.monotonic() + 5.0
        more = 1.8 if self.has(GLASS) else 1.0
        if self.rampaging(enemy):
            return more * 1.3
        if self.base(enemy):
            return more
        age = time.monotonic() - self.born.get(enemy.eid, time.monotonic())
        return more * (0.7 if self.has(IMPACT) else 1.0) * (1 + 0.2 * min(5, age // 10) if self.has(GROWTH) else 1.0)

    def ends(self, enemy):
        """What a mutator makes of the death of an enemy."""
        monster, base, session = enemy.eid, self.base(enemy), self.session
        if self.has(ALARM):
            for other in self.near(monster, 10.0):  # in the live game they get a shield
                self.soon.append((time.monotonic() + 1.0, self.mend, other, 0.25))
        if self.has(SICK):  # in the live game they leave something that heals him
            self.sick = 0.0
            session.combat.heal(0.1 * session.combat.full["hp"])
        for mutator in (BLAST, MANIA) if base else (NUKE,):
            if self.has(mutator):
                self.soon.append((time.monotonic() + BOOMS[mutator][0], self.boom, enemy, *BOOMS[mutator][1:]))
        race = next((race for race in KINDS if race in enemy.prefab_id), None)
        if self.has(LYSIS) and not base and race:
            for prefab, place, turned in missions.stand(who(race, ""), session.places[monster], 0.0):
                self.soon.append((time.monotonic() + 1.0, self.come, prefab, place, turned))

    def boom(self, enemy, radius, damage):
        """What is left of an enemy goes off (as combat.burst does it)."""
        session, eid = self.session, enemy.eid
        if eid not in session.guids or session.position is None:
            return
        session.entity_call("Audio.PlaySkillEventByServer", combat.BLAST_SOUND, eid=eid)
        session.set_attr(eid, ["BuffLite_syncBuffData", combat.BLAST_CID], {
            "buffID": combat.BLAST_BUFF, "stackNum": 1, "casterID": eid.decode(), "cid": combat.BLAST_CID, "buffLevel": 1}, gate.PROP_AMAP)
        session.entity_call("Behavior.HandleWFExplodeShake", combat.BLAST_SHAKE, list(enemy.pos), radius, 2.0, eid=eid)
        self.hurt(enemy, radius, damage)

    def hurt(self, enemy, radius, damage):
        """The player is hurt if he is near an enemy."""
        session, away = self.session, math.dist(self.session.position, enemy.pos)
        if away < radius:
            prefab = combat.table("BasePrefab/MonsterPrefab").get(enemy.prefab_id, {})
            session.combat.wound(enemy, damage * (1 - away / radius / 2) * combat.strength(prefab, session.combat.scene, session.combat.level), None)

    # ---- the points ----
    def specially(self, weak, how):
        """Whether a kill was of the kind that brings more points in this run."""
        if self.special == AIRBORNE:
            return not self.session.landed
        if self.special == PRECISE:
            return weak
        if self.special == UNSCATHED:
            return time.monotonic() - self.session.combat.hurt > UNHURT
        place = None if how is None or isinstance(how, str) else self.session.abilities.place(how)
        return place == "superAbility" if self.special == SUPER else place in ("activeSkill_1", "activeSkill_2")

    def killed(self, enemy, weak, how):
        """The player has killed an enemy."""
        if not self.running:
            return
        now, data, more = time.time(), conf(self.gameplay), {}
        number, rank = tier(enemy.prefab_id)
        points = combat.table("MutatorMonsterScoreData")[str(data["monsterScoreConfID"])]["rankScores"].get(rank, 50)
        if self.specially(weak, how):
            special = combat.table("MutatorPlaySkillScoreData")[str(self.special)]
            self.streak = self.streak + 1 if now - self.last < STREAK else 1
            level, self.last = sum(self.streak > n for n in special["killStreakNums"]), now
            points += special["playKillScore"] * special["scoreRatios"][level]
            self.tell(curKillStreakLevel=level, killStreakTime=now)
            more = {"SkillScoreID": self.special}
        self.score += int(points * (1 + sum(combat.table("MutatorsData")[str(one)].get("mutatorScore", 0.0) for one in self.chosen)))
        self.tell(curScore=self.score)
        self.session.entity_call("Mutator.SyncMutatorScoreInfo", {"InfoType": 0, "RankTier": number, **more}, eid=self.session.avatar_id)
        self.ends(enemy)


class Handlers:
    """The client's calls about Morgran's Prey, for GateSession."""
    def cs_Mutator__SelectMutator(self, eid, number, *rest):
        self.prey.select(number)

    def cs_Mutator__SelectRetry(self, eid, number, *rest):
        self.prey.select_again(number)

    def cs_Gameplay__SetMutatorWish(self, eid, gameplay, wish, *rest):
        self.highs.wish(gameplay, wish)

    def cs_Mutator__ConfirmSelect(self, eid, *rest):
        self.prey.confirm()
