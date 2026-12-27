"""Emanare (Ghost menu, docs/emanare.md): the board of a season. Its nodes are unlocked one after the other from the core in the middle, and make all
characters stronger. In the client it is "PeakBoard".

Tables of the client: PeakBoardData (the nodes of a season and how they hang together), PeakBoardCoreNodeData and PeakBoardAttrNodeData (the levels of
the core and of an attribute: what the next one costs, and what this one brings), PeakBoardRoleNodeData and PeakBoardAssistRoleNodeData (what a
character brings by its Power), PeakBoardGemNodeData and PeakBoardGemEffectData (the gems), PeakBoardEffectData (attribute and number).
What all of it comes to is worked out as in the client (UPropDefine/PeakBoardProperty). Saved in avatar["emanare"], and the gems in avatar["gems"]."""
import collections
import functools
import math
import random
import time

import combat
import gate
import relics

CORE = 1  # ConstData.PEAK_BOARD_CORE_NODE_ID
CENTER, ROLE, ASSISTANT, SKILL, GEM, ATTRIBUTE = 1, 2, 3, 4, 5, 6  # nodeType
# AttributeData: health, shield, Defense and Skill Strength; all attributes of the board; damage of weapons, primary and power ones, of abilities,
# Supers and signature abilities. The others that gems have are the same as those of artifacts
HEALTH, SHIELD, DEFENCE, STRENGTH, WHOLE = 1490, 1491, 1396, 1395, 1489
WEAPONS, PRIMARY, POWER, ABILITIES, SUPERS, SIGNATURE = 1488, 1476, 1477, 1492, 1474, 1475
# The three abilities (nodeSubType of their nodes, and of those for the gems that go with them): the first part of their numbers in SkillLiteParamData
RADIANT, RELIC, PLANTED = 1, 2, 3
PARAMS = {RADIANT: "pb_2848_0", RELIC: "pb_2901_0", PLANTED: "pb_2917_0"}
# Which gem is for which weapon (UConst.GunType): bows, linear fusion rifles, two kinds of grenade launchers, scout rifles, rocket launchers
GUNS = {1: (11, 20), 2: (5,), 3: (13,), 4: (14,), 5: (3,), 6: (15,)}
ELEMENTS = {1: 3, 2: 2, 3: 1}  # and for which element
SIGNATURES = "activeSkill_1", "activeSkill_2"  # Abilities.place
STILL = 0.5  # metres that do not count as moving; ours
NUMBERS = {0: 50, 1: 100, 2: 30}  # how many attributes a new gem has: their weights (ConstData.GEM_ATTR_NUM_WEIGHT)


def nodes():
    """{number: node} of this season"""
    return board(gate.SEASON)


@functools.lru_cache(None)
def board(number):
    return {int(node): row for node, row in combat.table("PeakBoardData").get(str(number), {}).items()}


def steps(node):
    """{level: its row} of a node that has levels."""
    table = {CENTER: "PeakBoardCoreNodeData", ATTRIBUTE: "PeakBoardAttrNodeData", ROLE: "PeakBoardRoleNodeData",
             ASSISTANT: "PeakBoardAssistRoleNodeData"}.get(node["nodeType"])
    return combat.table(table).get(str(node["nodeSubType"]), {}) if table else {}


def effect(name):
    """{attribute: number} of an entry of PeakBoardEffectData."""
    return {one["attr"]: one["num"] for one in combat.table("PeakBoardEffectData").get(name, {}).get("attrConf", ())}


@functools.lru_cache(None)
def gems():
    """{item: (its set, its power)}"""
    return {row[f"itemID_{n}"]: (int(number), row.get(f"power_{n}", 0)) for number, rows in combat.table("PeakBoardGemNodeData").items()
            for row in rows.values() for n in range(3) if f"itemID_{n}" in row}


@functools.lru_cache(None)
def effects():
    """{item: (its set, which of the six)}: what a gem adds to the ability of its set"""
    return {row[f"itemID_{n}"]: (int(number), int(row["id"])) for number, rows in combat.table("PeakBoardGemNodeData").items()
            for row in rows.values() for n in range(3) if f"itemID_{n}" in row}


def number(ability, n):
    return combat.table("SkillLiteParamData").get(PARAMS[ability] + str(n), {}).get("PVEVal", 0.0)


def new_gem(item):
    """A gem with up to two attributes. The table has six steps for each of them, with a weight and the numbers between which it lies; that every
    gem can get each step, whatever its rarity, is ours."""
    if item not in gems():
        return None
    gem = {"id": item, "effectId1": "", "effectValue1": 0.0, "effectId2": "", "effectValue2": 0.0}
    for place in range(1, random.choices(*zip(*NUMBERS.items()))[0] + 1):
        found = {name: row for name, row in combat.table("PeakBoardGemEffectData").items() if row["setID"] == gems()[item][0] and row["pos"] == place
                 and row["attrId"] != combat.table("PeakBoardGemEffectData").get(gem["effectId1"], {}).get("attrId")}
        if found:
            name = random.choices([*found], [row["weight"] for row in found.values()])[0]
            gem[f"effectId{place}"], gem[f"effectValue{place}"] = name, round(random.uniform(found[name]["minValue"], found[name]["maxValue"]), 4)
    return gem


class Emanare:
    """That of a session's player."""
    def __init__(self, session):
        self.session = session
        self.uses = []  # until when each use of a Light ability counts
        self.place, self.since, self.next = None, 0.0, 0.0  # where he stands, since when, and when he gets the next bit of health

    @property
    def state(self):
        """nodes: {number, as text: {level, roleID, gemUid}}; skills: {character: node}"""
        state = self.session.avatar.setdefault("emanare", {})
        if state.get("season") != gate.SEASON:  # a new season has a new board
            state.clear()
            state.update(season=gate.SEASON, nodes={}, skills={})
        return state

    def node(self, number):
        return self.state["nodes"].get(str(number))

    @property
    def core(self):
        return (self.node(CORE) or {"level": 0})["level"]

    def props(self):
        """For the login."""
        return {"PeakBoard_nodeMap": {int(number): {"id": int(number), **node} for number, node in self.state["nodes"].items()},
                "PeakBoard_roleSkill": dict(self.state["skills"])}

    def unused(self, uid):
        """Whether a gem is in no node."""
        return all(node["gemUid"] != uid for node in self.state["nodes"].values())

    def points(self):
        """How many nodes he has unlocked, and brought to another level."""
        return sum(node["level"] for node in self.state["nodes"].values())

    def stationed(self, power):
        """How many characters at nodes have so much Power."""
        return sum(self.session.relics.power(node["roleID"]) >= power for node in self.state["nodes"].values() if node["roleID"])

    def tell(self, number, **changes):
        self.node(number).update(changes)
        for name, value in changes.items():
            self.session.set_attr(self.session.avatar_id, ["PeakBoard_nodeMap", number, name], value, gate.PROP_INT if name == "level" else None)
        self.changed()

    def changed(self):
        gate.DB.save()
        session = self.session
        session.set_props(session.avatar_id, session.combat.grow())
        session.relics.measure(session.characters.role)

    # ---- the nodes ----
    def rise(self, number):
        """Unlock a node, or bring it to the next level."""
        node, have = nodes().get(number), self.node(number)
        if not node:
            return
        row = node
        if have or node["nodeType"] == CENTER:
            row = steps(node).get(str(have["level"]), {}) if have else node
            if have and str(have["level"] + 1) not in steps(node) or have and node["nodeType"] not in (CENTER, ATTRIBUTE):
                return
        elif not any(self.node(other) for other in node.get("linkNode", [CORE])):
            return
        if node["nodeType"] == CENTER:
            if self.session.season.state()["stage"] < row.get("seasonPhase", 0):
                return
        elif row.get("coreNodeLevel", 0) > self.core:
            return
        price = relics.price(row["consumeID"]) if row.get("consumeID") else {}
        if not self.session.rewards.spend(price, make=True):
            return
        for item, paid in price.items():  # quests of the season count what the board has cost
            self.session.season.happened("DeleteItem", paid, itemID=item)
        if have:
            self.tell(number, level=have["level"] + 1)
        else:
            self.state["nodes"][str(number)] = {"level": 1, "roleID": "", "gemUid": ""}
            self.session.set_attr(self.session.avatar_id, ["PeakBoard_nodeMap", number], {"id": number, **self.node(number)}, gate.PROP_AMAP)
            self.changed()
        self.session.log(f"emanare: node {number} has level {self.node(number)['level']}")
        self.session.season.check()

    def station(self, number, role):
        """A character comes to a node, or leaves it (""). Nobody can be at two."""
        if not self.node(number) or nodes()[number]["nodeType"] not in (ROLE, ASSISTANT) or role and role not in self.session.relics.levels:
            return
        for other, node in self.state["nodes"].items():
            if role and node["roleID"] == role and int(other) != number:
                self.tell(int(other), roleID="")
        self.tell(number, roleID=role)

    def exchange(self, one, other):
        if all(self.node(number) and nodes()[number]["nodeType"] in (ROLE, ASSISTANT) for number in (one, other)):
            first, second = self.node(one)["roleID"], self.node(other)["roleID"]
            self.tell(one, roleID=second)
            self.tell(other, roleID=first)

    def inlay(self, number, uid):
        """A gem comes into a node, or out of it ("")."""
        gem = self.session.avatar.get("gems", {}).get(uid)
        if not self.node(number) or nodes()[number]["nodeType"] != GEM or uid and (
                not gem or gems().get(gem["id"], (0,))[0] != nodes()[number]["nodeSubType"]):
            return
        for other, node in self.state["nodes"].items():
            if uid and node["gemUid"] == uid and int(other) != number:
                self.tell(int(other), gemUid="")
        self.tell(number, gemUid=uid)

    def teach(self, number, role):
        """A character uses the ability of this node; the same one again: not any more."""
        if role not in self.session.relics.levels or number and not (self.node(number) and nodes()[number]["nodeType"] == SKILL):
            return
        skills = self.state["skills"]
        if number and skills.get(role) != number:
            skills[role] = number
        else:
            skills.pop(role, None)
        gate.DB.save()
        self.session.set_attr(self.session.avatar_id, ["PeakBoard_roleSkill", role], skills.get(role), gate.PROP_INT if role in skills else None)

    # ---- what it brings ----
    def grade(self, node, role):
        """The level of a node with a character: by his Power, without what the board adds to it."""
        power, grade = self.session.relics.power(role, board=False), 0
        for level in sorted(map(int, steps(node))):
            if power < steps(node)[str(level)].get("score", 0):
                break
            grade = level
        return grade

    def reach(self, node, role):
        """{attribute node near a character: how much of it counts once more}. Characters of the season reach one step further."""
        near = {int(level): found for level, found in node.get("includeNode", {}).items()}
        if not near:
            return {}
        order, grade = sorted(near), self.grade(node, role)
        place = max((n for n, level in enumerate(order) if grade >= level), default=0)
        if role in combat.table("SeasonUpRoleData").get(str(gate.SEASON), {}).get("upRoles", ()):
            place = min(place + 1, len(order) - 1)
        found = {}
        for number in {number for level in order if level <= order[place] for number in near[level]}:
            shares = {int(level): share for level, share in nodes()[number].get("effectNodes", {}).items() if int(level) <= order[place]}
            if self.node(number) and nodes()[number]["nodeType"] == ATTRIBUTE and shares:
                found[number] = shares[max(shares)]
        return found

    def brings(self):
        """{attribute: number} of all the board (GetPeakBoardAttr, GetRoleNodeAdd, GetAttrEffect)."""
        total, plain = collections.Counter(), collections.Counter()
        for number, have in ((int(number), have) for number, have in self.state["nodes"].items() if int(number) in nodes()):
            node, kind = nodes()[number], nodes()[number]["nodeType"]
            if kind in (CENTER, ATTRIBUTE):
                found = effect(steps(node).get(str(have["level"]), {}).get("effectID"))
                total.update(found)
                if kind == ATTRIBUTE:
                    plain.update(found)
            elif kind in (ROLE, ASSISTANT) and have["roleID"] in self.session.relics.levels:
                total.update(effect(steps(node).get(str(self.grade(node, have["roleID"])), {}).get("effectID")))
                for near, share in self.reach(node, have["roleID"]).items():
                    more = effect(steps(nodes()[near]).get(str(self.node(near)["level"]), {}).get("effectID"))
                    total.update({attr: value * share for attr, value in more.items()})
            elif kind == GEM and (gem := self.session.avatar.get("gems", {}).get(have["gemUid"])):
                for place in (1, 2):
                    if row := combat.table("PeakBoardGemEffectData").get(gem[f"effectId{place}"]):
                        total[row["attrId"]] += gem[f"effectValue{place}"]
        for attr, value in plain.items():
            total[attr] += value * total[WHOLE]
        return total

    def power(self):
        """What it adds to the Power of every character (GetPeakBoardPower)."""
        found = 0
        for number, have in self.state["nodes"].items():
            node = nodes().get(int(number), {})
            if node.get("nodeType") in (CENTER, ATTRIBUTE):
                found += steps(node).get(str(have["level"]), {}).get("power", 0)
            elif gem := self.session.avatar.get("gems", {}).get(have["gemUid"]):
                found += gems().get(gem["id"], (0, 0))[1]
        return found


    # ---- the abilities in a fight ----
    @property
    def ability(self):
        """Which of the three the character has whom he plays."""
        number = self.state["skills"].get(self.session.characters.role)
        return nodes()[number]["nodeSubType"] if number in nodes() and self.node(number) else None

    def linked(self):
        """The gems on the board that belong to it."""
        bag = self.session.avatar.get("gems", {})
        found = [effects().get(bag[node["gemUid"]]["id"], (0, 0)) for node in self.state["nodes"].values() if node["gemUid"] in bag]
        return {which for ability, which in found if ability == self.ability}

    def cast(self):
        """A Light ability has been used (that of a Light Ability Card, mutated.py)."""
        if self.ability in (RADIANT, RELIC):
            most = int(number(RELIC, 3)) if self.ability == RELIC else 1
            now = time.monotonic()
            self.uses = [*(until for until in self.uses if until > now), now + number(self.ability, 1)][-most:]

    def lit(self, ability):
        """How often it counts now."""
        return sum(until > time.monotonic() for until in self.uses) if self.uses and self.ability == ability else 0

    def planted(self):
        return self.ability == PLANTED and self.place is not None and time.monotonic() - self.since >= number(PLANTED, 1)

    def guns(self, weapon):
        """How much stronger a weapon is (a row of WeaponData)."""
        if self.lit(RADIANT):
            return number(RADIANT, 2) + sum(number(RADIANT, 2 + gem) for gem in self.linked() if weapon.get("gunType") in GUNS[gem])
        return self.element(weapon.get("elementType"))

    def skills(self, place, element):
        """How much stronger an ability is. place: Abilities.place."""
        times, gems = self.lit(RELIC), self.linked() if self.lit(RELIC) else ()
        kind = number(RELIC, 9) if 6 in gems and place == "superAbility" else number(RELIC, 8) if 5 in gems and place in SIGNATURES else 0.0
        return number(RELIC, 2) * times + kind + self.element(element)

    def element(self, element):
        return sum(number(RELIC, 3 + gem) for gem in self.linked() if ELEMENTS.get(gem) == element) if self.lit(RELIC) else 0.0

    def guard(self, enemy, away):
        """How much of a hit gets through to him."""
        if not self.planted():
            return 1.0
        gems, less = self.linked(), 0.0
        less += number(PLANTED, 5) * (2 in gems and away < combat.NEAR) + number(PLANTED, 6) * (3 in gems and away > combat.FAR)
        boss = combat.table("BasePrefab/MonsterPrefab").get(enemy.prefab_id, {}).get("Property", {}).get("rank") == "Boss"
        return 1 - less - number(PLANTED, 5) * (6 in gems and boss)

    @property
    def healing(self):
        return number(PLANTED, 8) if self.planted() and 5 in self.linked() else 0.0

    def killed(self):
        if self.planted() and 4 in self.linked():
            self.session.combat.heal(number(PLANTED, 7) * self.session.combat.full["hp"])

    def tick(self, now):
        """Ten times a second."""
        if self.place is None or math.dist(self.place, self.session.position) > STILL:
            self.place, self.since = list(self.session.position), now
        elif now > self.next and self.planted():
            self.next = now + number(PLANTED, 3)
            self.session.combat.heal(number(PLANTED, 4 if 1 in self.linked() else 2))


class Handlers:
    """The client's calls about the board, for GateSession."""
    def cs_PeakBoard__ReqNodeLevelUp(self, eid, number, *rest):
        self.emanare.rise(number)

    def cs_PeakBoard__ReqNodeReplaceRole(self, eid, number, role, *rest):
        self.emanare.station(number, role)

    def cs_PeakBoard__ReqNodeExchangeRole(self, eid, one, other, *rest):
        self.emanare.exchange(one, other)

    def cs_PeakBoard__ReqNodeInlayGem(self, eid, number, uid, *rest):
        self.emanare.inlay(number, uid)

    def cs_PeakBoard__ReqAddRoleSkill(self, eid, number, role, *rest):
        self.emanare.teach(number, role)
