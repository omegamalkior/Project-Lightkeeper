"""What the towers of Bulwark Ops do to the enemies, and what these do against it (bulwark.py, docs/bulwark.md).

The client shows how a tower turns and shoots, but what comes of it was known to the live server alone. Its numbers are in the texts of the client:
those of the towers (TowerInternalData.desc: every star adds a line), of their effects (TowerRichTextLinkData), of the chips (TowerShopData) and of
the enemies (TowerDefMonsterHintData); some are in its TowerCommonData. Where there is no number, it is ours, and it stands at OURS.

A tower is named by its group: 101 to 108 are Arc, 201 to 208 Solar, 301 to 308 Void, 401 to 406 the best ones."""
import math
import random
import time

import combat

HIT, BLAST = 1, 2  # what a level of a tower adds (TowerInternalData.level2): the ids of TowerAttrData. And what a shot does
ARC, SOLAR, VOID = 1, 2, 3  # elementType
SCORCH, BLEED, LACERATE, VOLATILE, SLOW, PARALYSIS, KNOCKOUT, MARK, TRACE, WEAK = (
    "scorch", "bleed", "lacerate", "volatile", "slow", "paralysis", "knockout", "mark", "trace", "weak")  # what an enemy can suffer from
JOLT, EARTH, GRAVITY, ELECTRIC = "jolt", "earth", "gravity", "electric"  # what else hurts; the last three lie on the ground
# From the texts. Scorch: 50 a second for each of up to 10 stacks. Bleed 15 and Lacerate 200 a second. Volatile: 300 around it, every 2 seconds.
# Scorched Earth: 75 every 2 seconds, 20 % slower. Jolt: 200 to 4 enemies in 10 metres. Slowdown: 35 % for each of up to 2 stacks
OVER_TIME = {SCORCH: (50.0, 1.0, SOLAR), BLEED: (15.0, 1.0, None), LACERATE: (200.0, 1.0, None)}  # damage, every so many seconds, element
STACKS = {SCORCH: 10, SLOW: 2}
BURST, BURSTS, BURST_WIDE = 300.0, 2.0, 3.0
BURNT, BITE, EARTH_WIDE, EARTH_SLOW = 75.0, 2.0, 6.0, 0.2
SHOCK, SHOCKED, SHOCK_WIDE = 200.0, 4, 10.0
SLOWER, PULL = 0.35, 7.0  # by a stack of Slowdown; metres of a Gravitational Field
USUAL = 6.0  # seconds of most effects
AROUND = 30.0  # metres: an aura
# TowerCommonData. A Gladiator grows every 10 seconds, three times, by a fifth. A Minotaur jumps 8 metres, once in 10 seconds
GROW, GROWS, GROWN, JUMP, JUMPS = 10.0, 3, 0.2, 8.0, 10.0
CONTROL = SLOW, PARALYSIS, GRAVITY  # what bosses, "Unstoppable" and the first ("Head") of a race do not feel; for Slowdown only the first two
BUFFS = {SCORCH: 2911, PARALYSIS: 2910, SLOW: 2905, LACERATE: 3059, MARK: 3024,
         "shield": 1201, "fog": 2924, "protect": 2763, "blink": 2966}  # what it looks like (BuffInfo). The others have no picture there
# OURS. A tower in fog does not shoot. Who is shielded takes half. Who warps is safe for a second, and then not for three. A Servitor keeps those
# around it safe. Wizards get back 5 % every 3 seconds for a while after a hit. The shield of a Knight is half as much as its health, and without
# it, it is half as fast. How long a Gravitational Field and a knockout last, how fast it pulls, how far the shots without a radius in the table reach
FOG, SHIELDED, SAFE, UNSAFE, KEEPS = 8.0, 0.5, 1.0, 3.0, 10.0
HEALS, HEALING, ARMOR, TIRED = 0.05, 5.0, 0.5, 0.5
PULLS, PULLED, OUT, BOMBED, BOUNCED, FAR = 4.0, 3.0, 2.0, 8.0, 4.0, 0.5


def table(name):
    return combat.table(name)


def chip(perk):
    """The numbers of a chip (GameplayModifierData)."""
    return table("GameplayModifierData").get(perk, {}).get("params") or {}


class Tower:
    def __init__(self, eid, creator, number, place):
        self.eid, self.creator, self.number, self.place, self.level = eid, creator, number, place, 1
        self.data = table("TowerInternalData")[str(number)]
        self.bullet = table("TowerBulletData").get(str(self.data["bulletID"]), {})
        self.group, self.star, self.element = self.data["groupID"], self.data["star"], self.bullet.get("elementType")
        self.targets, self.began, self.shot = [], 0.0, 0  # whom it aims at, since when, and how many shots it has fired since
        self.fired, self.on, self.same = 0, None, 0  # all shots; whom the last one hit, and how many in a row
        self.dealt, self.before = 0.0, 0.0  # all damage that it has done, and what it was when this round began
        self.reach, self.pace = self.data["targetRange"], 1.0  # with what chips and auras add
        self.again = {}  # what it does only once in so many seconds: when it can again
        self.synced = {}  # what the client knows of it

    def more(self, attribute):
        return self.data.get(f"level{self.level}", {}).get(str(attribute), 0)

    @property
    def damage(self):
        """Of the shot, and of its explosion (_GetBaseDamageAttr and _GetExplodeDamageAttr of the client)."""
        hit, blast = self.bullet.get("expBulletHitDmgWeight", 0.0), self.bullet.get("expBulletExplosionDmgWeight", 0.0)
        whole = self.data["baseDamage"]
        return (whole * hit / (hit + blast) if blast else whole) + self.more(HIT), whole * blast / (hit + blast) + self.more(BLAST) if blast else 0.0

    def when(self, shot):
        """Seconds until its next shot: some one after the other, and a pause (TDUtil.GetShootAllProcessTime)."""
        cool, most = self.data["fireAnimTime"] + self.data["fireInterval"], self.data["fireMaxNum"]
        return (shot // most * (most * cool + self.data["burstFireInterval"]) + shot % most * cool) / self.pace

    def every(self, name, seconds, now):
        """Whether it can do something again."""
        if now < self.again.get(name, 0.0):
            return False
        self.again[name] = now + seconds
        return True

    @property
    def worth(self):
        """What it has cost so far."""
        return sum(self.data["uplevelCnt"][str(level)] for level in range(1, self.level + 1))


class Effect:
    """Something that an enemy suffers from. by: the tower that it is from."""
    def __init__(self):
        self.until, self.stacks, self.next, self.by = 0.0, 0, 0.0, None


class Foe:
    """An enemy on its way. data: that of TowerDefMonsterConfigData."""
    def __init__(self, enemy, data, affix):
        self.enemy, self.data, self.affix, self.can = enemy, data, affix, data.get("monsterAbility") or ()
        self.effects = {}
        self.hurt, self.safe, self.jumped = -math.inf, 0.0, 0.0  # when it was hit last; until when nothing hurts it; when it has jumped last
        self.first, self.grown, self.next = 0.0, 0, None  # its health at the beginning; how often it has grown; when it grows or heals next

    def has(self, name, now):
        return name in self.effects and now < self.effects[name].until


class Field:
    """Something on the ground: Scorched Earth, a Gravitational Field, the electric field of a Muskrat."""
    def __init__(self, kind, one, place, until, wide):
        self.kind, self.by, self.place, self.until, self.wide, self.next = kind, one, list(place), until, wide, 0.0

    def holds(self, enemy):
        return math.dist(enemy.pos, self.place) < self.wide


class Fight:
    """The part of a run that is about the fight. bulwark: a bulwark.Bulwark."""
    def __init__(self, bulwark):
        self.bulwark, self.session = bulwark, bulwark.session
        self.chips = []  # the perks that he has
        self.fields = []

    @property
    def now(self):
        return self.bulwark.now

    def has(self, perk, name="ratio"):
        return chip(perk).get(name, 0.0) if perk in self.chips else 0.0

    # ---- the towers around ----
    def aura(self, group, place):
        """The stars of the best tower of a group that a place is near to, or 0."""
        return max((one.star for one in self.bulwark.towers.values() if one.group == group and
                    math.dist(one.place, place) <= AROUND * (1.5 if group == 406 and one.star >= 4 else 1.0)), default=0)

    def adjust(self, one):
        """What chips and auras make of a tower. The client needs to know its range and its pace."""
        base, near = one.data["targetRange"], lambda group: self.aura(group, one.place)
        speed, otter, stone = near(103), near(303), near(406)
        faster = self.has("tdn045") + (0.25 if speed >= 4 else 0.15 if speed >= 2 else 0.0) + (0.5 if speed and "tdn062" in self.chips else 0.0) + (
            0.15 if stone >= 2 else 0.0)
        wider = (8.0 if otter >= 4 else 5.0 if otter >= 2 else 0.0) + base * (
            self.has("tdn044") + (0.3 if otter and "tdn078" in self.chips else 0.0) + (0.15 if stone >= 2 else 0.0) + (
                0.3 if one.group == 104 and "tdn063" in self.chips else 0.0))
        one.reach, one.pace = base + wider, 1.0 + faster
        return {name: value for name, value in {"targetRangeInc": wider, "fireSpeedPct": faster}.items() if value}

    def blind(self, one):
        """Whether a tower stands in the fog around an enemy."""
        return any(foe.affix == "fog" and math.dist(foe.enemy.pos, one.place) < FOG for foe in self.bulwark.walking.values()) and not any(
            self.aura(group, one.place) for group in (203, 305, 406))

    def seen(self, enemy):
        """Whether towers can aim at an enemy."""
        return self.bulwark.walking[enemy].affix != "invisibility" or any(self.aura(group, enemy.pos) for group in (103, 303, 406))

    def last(self, one, foe):
        """Whether a tower that chooses by what an enemy has rather takes the others."""
        return foe.has(MARK, self.now) if one.group == 306 else foe.affix != "shield"

    def force(self, one, kind, element):
        """How much stronger something is that comes from a tower."""
        near = lambda group: self.aura(group, one.place)  # noqa: E731
        final = {2: 0.1, 3: 0.1, 4: 0.16}.get(near(203), 0.0) + (0.2 if near(203) and "tdn070" in self.chips else 0.0)
        own = 0.15 if near(406) >= 2 else 0.0
        if element == ARC:
            own += self.has("tdn047") + (0.0 if near(105) < 2 else 0.5 if "tdn064" in self.chips else 0.2)
        elif element == SOLAR:
            own += self.has("tdn046") + (0.15 if near(205) >= 2 else 0.0)
        elif element == VOID:
            own += self.has("tdn048") + (0.0 if near(305) < 2 else 0.5 if "tdn080" in self.chips else 0.15) + (0.25 if near(308) >= 2 else 0.0)
        part = self.has("tdn041") if kind == HIT else self.has("tdn042") if kind == BLAST else self.has("tdn043")
        part += {SCORCH: self.has("tdn052"), EARTH: self.has("tdn055"), VOLATILE: self.has("tdn057")}.get(kind, 0.0)
        part += 0.2 if kind in (JOLT, VOLATILE) and near(403) >= 2 else 0.0
        return (1.0 + own) * (1.0 + part) * (1.0 + final) * (1.15 if element in (ARC, VOID) and kind in (HIT, BLAST) and near(403) else 1.0)

    def weakness(self, enemy, foe, kind, element):
        """How much more of something from a tower an enemy takes."""
        more, times, near = 0.0, 1.0, lambda group: self.aura(group, enemy.pos)
        fields = {field.kind: field for field in self.fields if field.holds(enemy)}
        if element == SOLAR and near(208) >= 2:
            more += 0.2
        if element in (ARC, SOLAR) and foe.has(TRACE, self.now):
            more += 0.2
        if element == VOID:
            more += (0.2 if near(308) and "tdn083" in self.chips else 0.0) + (1.0 if GRAVITY in fields and "tdn059" in self.chips else 0.0)
        if kind in (JOLT, BLEED) and near(105) >= 4:
            more += 0.2
        if kind in (VOLATILE, BLEED, LACERATE) and foe.has(MARK, self.now) and foe.effects[MARK].by.star >= 2:
            more += 1.0 if "tdn081" in self.chips else 0.25
        if ELECTRIC in fields:
            star = fields[ELECTRIC].by.star
            more += 0.25 if element == ARC and star >= 4 else 0.0
            times *= 1.0 if kind != JOLT else (3.0 if star >= 2 else 1.0) + self.has("tdn067")
        if kind == VOLATILE and near(308) >= 4:
            times *= 3.0
        return (1.0 + more) * times

    # ---- what hurts ----
    def hurt(self, one, enemy, damage, kind=HIT, element=None):
        """Damage from a tower, which counts for it."""
        before, foe = self.session.monsters.get(enemy.eid, 0), self.bulwark.walking.get(enemy)
        if damage and before > 0 and foe:
            amount = damage * self.force(one, kind, element) * self.weakness(enemy, foe, kind, element)
            self.session.damage(enemy.eid, {}, amount, tower_element=element or 0)
            one.dealt += before - max(0.0, self.session.monsters.get(enemy.eid, 0))
            if self.dead(enemy):
                self.fallen(one, enemy, foe)

    def dead(self, enemy):
        return self.session.monsters.get(enemy.eid, 0) <= 0

    def around(self, place, wide, but=()):
        """The enemies there, the nearest first."""
        found = [(math.dist(enemy.pos, place), i, enemy) for i, enemy in enumerate(self.bulwark.walking) if enemy not in but]
        return [enemy for away, _, enemy in sorted(found) if away < wide]

    def inflict(self, one, enemy, name, seconds=USUAL, stacks=1):
        foe, now = self.bulwark.walking.get(enemy), self.now
        if not foe or enemy.immune or self.dead(enemy) or (name in CONTROL and self.firm(foe, name, one)):
            return
        if name == PARALYSIS:
            seconds = seconds * (1.0 + self.has("tdn051")) + (2.0 if self.aura(403, one.place) >= 4 else 0.0)
        if name == SCORCH and self.aura(208, enemy.pos) >= 4:
            stacks += 2
        effect = foe.effects.setdefault(name, Effect())
        if now >= effect.until:
            effect.stacks, effect.next = 0, now + (BURSTS if name == VOLATILE else OVER_TIME[name][1] if name in OVER_TIME else 0.0)
        most = int(self.has("tdn053", "addLevel")) if name == SCORCH else 0
        effect.stacks, effect.until, effect.by = min(effect.stacks + stacks, most or STACKS.get(name, 1)), max(effect.until, now + seconds), one
        self.show(enemy, name, effect.until - now, effect.stacks)

    def firm(self, foe, name, one):
        """Whether an enemy does not feel such a thing."""
        if one and self.aura(403, one.place) >= 4 and name != SLOW:
            return False
        return "unstoppable" in foe.can or foe.data["rank"] == "Boss" or foe.data["rank"] == "Head" and name != SLOW

    def show(self, enemy, name, seconds, stacks=1):
        """How that looks. The client takes it away by itself."""
        if not (buff := BUFFS.get(name)):
            return
        now, me = time.time(), self.session.avatar_id.decode()
        self.session.set_attr(enemy.eid, ["BuffLite_syncBuffData", buff], {
            "cid": buff, "buffID": buff, "buffLevel": 1, "stackNum": stacks, "casterID": me})
        self.session.set_attr(enemy.eid, ["BuffLite_detailBuffData", buff], {
            "cid": buff, "maxStackNum": 30, "startTime": now, "endTime": now + seconds, "duration": seconds, "effectInterval": 1.0,
            "targetID": enemy.eid.decode()})

    def hide(self, enemy, name):
        for data in "BuffLite_syncBuffData", "BuffLite_detailBuffData":
            self.session.set_attr(enemy.eid, [data, BUFFS[name]], None)

    def jolt(self, one, enemy):
        """Lightning that jumps from an enemy to those around it."""
        many = SHOCKED + int(self.has("tdn050", "addTarget")) + (2 if self.aura(403, one.place) >= 2 else 0)
        for other in self.around(enemy.pos, SHOCK_WIDE)[:many]:
            self.hurt(one, other, SHOCK, JOLT, ARC)

    def lay(self, one, kind, place, seconds=USUAL, wide=EARTH_WIDE):
        if kind == GRAVITY:
            seconds, wide = PULLS + (2.0 if self.aura(403, one.place) >= 4 else 0.0), PULL * (1.0 + self.has("tdn058", "addRange"))
        self.fields.append(Field(kind, one, place, self.now + seconds, wide))

    def burst(self, one, enemy):
        """A volatile enemy goes off."""
        wide = BURST_WIDE + (2.0 if self.aura(403, one.place) >= 2 else 0.0)
        for other in self.around(enemy.pos, wide):
            self.hurt(one, other, BURST, VOLATILE, VOID)

    def fallen(self, one, enemy, foe):
        """An enemy has died from a tower."""
        if foe.has(VOLATILE, self.now) and "tdn056" in self.chips:
            for other in self.around(enemy.pos, self.has("tdn056", "range"), (enemy,))[:1]:
                self.inflict(foe.effects[VOLATILE].by, other, VOLATILE)
        if one.group == 404 and one.star >= 2:  # its next shot comes at once
            one.began -= one.data["burstFireInterval"] / one.pace * 2 / 3

    # ---- a shot ----
    def shoot(self, one, now):
        """One shot of a tower at those that it aims at."""
        one.fired += 1
        bullet, (hit, blast), targets = one.bullet, one.damage, [enemy for enemy in one.targets if not self.dead(enemy)]
        if not targets:
            return
        first = targets[0]
        one.on, one.same = first, one.same + 1 if one.on is first else 1
        big = one.group == 105 and one.fired % 3 == 0  # a larger grenade
        near, wide = list(first.pos), bullet.get("expBulletExplosionRadius", 0.0) + (2.0 if big else 0.0)
        if bullet.get("targetType") == "Scene":  # the client does not know where such a shot goes
            for enemy in targets:
                self.session.entity_call("ExplodeOnPos", list(enemy.pos), math.dist(enemy.pos, one.place) / bullet["bulletSpeed"], eid=one.eid)
        reached = []  # (enemy, share of the hit, whether the explosion reaches it)
        if bullet.get("useCenterAOE"):
            reached = [(enemy, 1.0, False) for enemy in self.around(one.place, 8.0 if one.group == 307 else one.reach)]
        elif bullet.get("penBulletWidth"):  # a beam goes through
            reached = [(enemy, 1.0, False) for enemy in self.line(one, first, bullet["penBulletWidth"])]
        elif bullet.get("fanShapeAngle"):  # the closer, the more
            reached = [(enemy, 1.0 - (1.0 - FAR) * math.dist(enemy.pos, one.place) / one.reach, False)
                       for enemy in self.fan(one, first, bullet["fanShapeAngle"])]
        elif bullet.get("ricoBulletMaxCount"):
            reached, there = [(first, 1.0, False)], first
            for _ in range(bullet["ricoBulletMaxCount"]):
                others = self.around(there.pos, bullet["ricoBulletSearchRadius"], (there,))
                if not others:
                    break
                there = others[0]
                reached.append((there, 1.0 if "tdn079" in self.chips else bullet["ricoBulletDmgDecayRatio"], False))
        elif one.group == 402:  # an orb that bounces
            for bounce in range(bullet["bounceHitCount"]):
                reached += [(enemy, 1.0, False) for enemy in self.around(near, BOUNCED)]
                self.lay(one, GRAVITY if (one.fired + bounce) % 2 else EARTH, near)
        elif one.group == 401:
            reached = [(enemy, 1.0, False) for enemy in self.around(near, BOMBED)]
        elif one.group == 308:
            reached = [(enemy, 1.0, False) for enemy in self.around(near, wide)]
        elif one.data["fireMode"] == "RandomTarget":
            less = 0.0 if "tdn071" in self.chips else one.data["DecayRatio"]  # for one that it hits again
            first = random.choice(targets)
            if one.shot % one.data["fireMaxNum"] == 1:
                one.again = {}
            one.again[first] = one.again.get(first, 0) + 1
            reached = [(first, 1.0 - less * (one.again[first] - 1), False)]
        else:
            for enemy in targets:
                others = self.around(enemy.pos, wide) if blast else []
                reached += [(other, 1.0 if other is enemy else 0.0, other in others) for other in {enemy, *others}]
            if one.group == 207 and "tdn074" in self.chips:  # one more beam
                reached += [(enemy, 1.0, False) for enemy in self.around(one.place, one.reach, targets)[:1]]
            if one.group == 405 and one.star >= 4:
                reached += [(enemy, 0.5 ** (i + 1), False) for i, enemy in enumerate(self.around(one.place, one.reach, targets)[:2])]
        for enemy, share, blown in reached:
            foe = self.bulwark.walking.get(enemy)
            if foe and not self.dead(enemy):
                times = self.better(one, enemy, foe) * (1.3 if big else 1.0)
                self.hurt(one, enemy, hit * share * times, HIT, one.element)
                self.hurt(one, enemy, blast * times if blown else 0.0, BLAST, one.element)
                self.touch(one, enemy, foe, enemy in targets, now, big)
        self.after(one, first, near, now)

    def line(self, one, to, wide):
        away = max(0.1, math.dist(one.place, to.pos))
        way = [(b - a) / away for a, b in zip(one.place, to.pos)]
        for enemy in list(self.bulwark.walking):
            along = sum((b - a) * d for a, b, d in zip(one.place, enemy.pos, way))
            if 0 < along <= one.reach and math.dist(enemy.pos, [a + d * along for a, d in zip(one.place, way)]) < wide / 2 + 0.5:
                yield enemy

    def fan(self, one, to, angle):
        aim = math.atan2(to.pos[0] - one.place[0], to.pos[2] - one.place[2])
        for enemy in self.around(one.place, one.reach):
            side = math.atan2(enemy.pos[0] - one.place[0], enemy.pos[2] - one.place[2]) - aim
            if abs((side + math.pi) % math.tau - math.pi) <= math.radians(angle / 2):
                yield enemy

    def better(self, one, enemy, foe):
        """How much more a shot of a tower does to certain enemies."""
        group, star, now = one.group, one.star, self.now
        burning = any(field.kind == EARTH and field.holds(enemy) for field in self.fields)
        held, share = foe.has(SLOW, now), self.session.monsters.get(enemy.eid, 0) / max(1.0, self.session.full.get(enemy.eid, 1.0))
        if group == 104:
            weak = star >= 2 and share < (0.5 if "tdn063" in self.chips else 0.35)
            return (1.2 if weak else 1.0) * (1.2 if star >= 4 and foe.has(PARALYSIS, now) else 1.0)
        if group == 106 and "tdn065" in self.chips:
            return 1.0 + 0.1 * one.again.get("shields", 0)
        if group == 204 and star >= 4:
            return 1.3 if held or burning or foe.has(BLEED, now) or foe.has(LACERATE, now) else 1.0
        if group == 207:  # it grows with every hit on the same one
            faster = 2 if star >= 2 and foe.has(SCORCH, now) else 1
            return min(2.0, 1.0 + (one.same - 1) * faster / one.data["fireMaxNum"]) * (1.3 if star >= 4 and burning else 1.0)
        if group == 307 and star >= 2:
            return 1.35 if held else 1.0
        return 1.0

    def touch(self, one, enemy, foe, aimed, now, big):
        """What a shot of a tower does besides damage, to each enemy that it reaches. aimed: it was for this one."""
        group, star, chance = one.group, one.star, random.random()
        share = self.session.monsters.get(enemy.eid, 0) / max(1.0, self.session.full.get(enemy.eid, 1.0))
        if group in (106, 206, 406) and foe.affix == "shield":
            foe.affix = None
            self.hide(enemy, "shield")
            one.again["shields"] = one.again.get("shields", 0) + 1
            if group == 206 and "tdn073" in self.chips:
                self.inflict(one, enemy, WEAK, 3.0)
        if group == 406 and foe.affix == "warp":
            foe.affix = None
        if group == 101 and star >= 2 and one.fired % ((4 if star >= 4 else 10) - int(self.has("tdn060", "decCount"))) == 0:
            self.jolt(one, enemy)
        elif group == 102 and aimed and one.fired % 3 == 0:
            self.inflict(one, enemy, SLOW)
        elif group == 104 and (star >= 2 and share < (0.5 if "tdn063" in self.chips else 0.35) or star >= 4 and foe.has(PARALYSIS, now)):
            self.jolt(one, enemy)
        elif group == 105 and big:
            self.inflict(one, enemy, PARALYSIS, 3.0)
        elif group == 106 and star >= 2 and aimed and one.fired % 3 == 0:
            self.inflict(one, enemy, BLEED)
        elif group == 107:
            if aimed and one.fired % 3 == 0:
                self.jolt(one, enemy)
            if aimed and star >= 2 and one.fired % 6 == 0:
                self.inflict(one, enemy, KNOCKOUT, OUT)
            if star >= 4 and (foe.has(SLOW, now) or foe.has(PARALYSIS, now)):
                self.hurt(one, enemy, 0.5 * sum(one.damage), HIT, ARC)
            if "tdn066" in self.chips and share < 0.25 and foe.data["rank"] != "Boss" and chance < 0.25:
                self.hurt(one, enemy, 1e9)
        elif group == 202 and chance < 0.25:
            self.inflict(one, enemy, SCORCH)
        elif group == 204 and star >= 2 and chance < 0.25:
            self.inflict(one, enemy, SCORCH)
        elif group == 205 and (aimed or "tdn072" in self.chips):
            self.inflict(one, enemy, SCORCH, stacks=2)
        elif group == 206:
            if star >= 2 and chance < 0.15:
                self.inflict(one, enemy, BLEED)
            if star >= 4 and random.random() < 0.15:
                self.inflict(one, enemy, SLOW)
        elif group == 207 and one.same == one.data["fireMaxNum"]:
            self.inflict(one, enemy, KNOCKOUT, OUT)
        elif group == 301 and star >= 2 and aimed and one.every(VOLATILE, (5.0 if star >= 4 else 10.0) - self.has("tdn076", "decTimerTrigger"), now):
            self.inflict(one, enemy, VOLATILE)
        elif group == 304:
            if star >= 2 and now < one.again.get("volatile until", 0.0):
                self.inflict(one, enemy, VOLATILE)
            if star >= 4:
                one.again[enemy] = one.again.get(enemy, 0) + 1
                if one.again[enemy] > 1:
                    self.inflict(one, enemy, SLOW)
                if one.again[enemy] > 2:
                    self.inflict(one, enemy, KNOCKOUT, OUT)
        elif group == 306:
            self.inflict(one, enemy, MARK, 15.0)
        elif group == 307:
            if "tdn082" in self.chips:
                self.burst(one, enemy)
            if now < one.again.get("volatile until", 0.0):
                self.inflict(one, enemy, VOLATILE)
        elif group == 308 and "tdn083" in self.chips:
            self.inflict(one, enemy, VOLATILE)
        elif group == 401:
            self.inflict(one, enemy, TRACE, 8.0)
        elif group == 402 and star >= 4:
            for name in SCORCH, VOLATILE:
                if foe.has(name, now):
                    self.inflict(one, enemy, name, 600.0, 0)
        elif group == 404:
            if math.dist(enemy.pos, one.place) < 10.0:
                self.inflict(one, enemy, SLOW)
            if star >= 4 and chance < 0.25:
                random.choice((lambda: self.jolt(one, enemy), lambda: self.inflict(one, enemy, SCORCH), lambda: self.inflict(one, enemy, VOLATILE)))()
        elif group == 405:
            self.inflict(one, enemy, LACERATE if foe.has(BLEED, now) else BLEED)
        if foe.has(TRACE, now) and group != 401 and foe.effects[TRACE].by.star >= 2:
            if one.element == ARC:
                self.inflict(foe.effects[TRACE].by, enemy, SCORCH, stacks=2)
            elif one.element == SOLAR:
                self.jolt(foe.effects[TRACE].by, enemy)

    def after(self, one, first, place, now):
        """What a shot leaves behind."""
        group, star = one.group, one.star
        if group == 108:
            self.lay(one, ELECTRIC, place, 7.0, one.bullet["expBulletExplosionRadius"])
        elif group == 201:
            if random.random() < {2: 0.25, 3: 0.25, 4: 0.5}.get(star, 0.0) or "tdn068" in self.chips and one.same == 1:
                self.lay(one, EARTH, place)
        elif group == 208:
            self.lay(one, EARTH, place)
        elif group == 302 and one.every(GRAVITY, 15.0 - self.has("tdn077", "decTimerTrigger"), now):
            self.lay(one, GRAVITY, place)
        elif group == 308:
            self.lay(one, GRAVITY, place)
        elif group in (304, 307):
            one.again = {name: value for name, value in one.again.items() if isinstance(name, str)}
            if (group == 307 or star >= 2) and one.every(VOLATILE, 15.0 if group == 304 else 10.0 - self.has("tdn082", "decTimerTrigger"), now):
                one.again["volatile until"] = now + one.when(1) + 0.5  # the next shot

    # ---- the enemies ----
    def come(self, enemy, foe, times):
        foe.first = self.session.full[enemy.eid] * times
        if times > 1.0:
            self.health(enemy, foe.first, foe.first)
        if "breaker" in foe.can:
            self.health(enemy, foe.first * (1.0 + ARMOR), foe.first * (1.0 + ARMOR))
        if foe.affix in BUFFS:
            self.show(enemy, foe.affix, 600.0)

    def tick(self, now):
        walking = self.bulwark.walking
        for field in [field for field in self.fields if now >= field.until]:
            self.fields.remove(field)
            grenade = next((one for one in self.bulwark.towers.values() if one.group == 306 and one.star >= 4 and
                            math.dist(one.place, field.place) < one.reach), None) if field.kind == GRAVITY else None
            for enemy in self.around(field.place, field.wide) if grenade else ():
                self.hurt(grenade, enemy, grenade.damage[1], BLAST, VOID)
        for field in self.fields:
            if field.kind == EARTH and now >= field.next:
                field.next = now + BITE
                for enemy in self.around(field.place, field.wide):
                    self.hurt(field.by, enemy, BURNT, EARTH, SOLAR)
                    if "tdn075" in self.chips and self.aura(208, enemy.pos):
                        self.inflict(field.by, enemy, SCORCH, stacks=2)
            elif field.kind == GRAVITY:
                if due := now >= field.next:
                    field.next = now + 0.5
                for enemy in [enemy for enemy in self.around(field.place, field.wide) if due and not self.firm(walking[enemy], GRAVITY, field.by)]:
                    if (away := math.dist(enemy.pos, field.place)) > 1.0:
                        self.session.enemies.put(enemy, [a + (b - a) * min(1.0, PULLED * 0.5 / away) for a, b in zip(enemy.pos, field.place)])
                    if self.aura(305, enemy.pos) >= 4 and not walking[enemy].has(BLEED, now):
                        self.inflict(field.by, enemy, BLEED)
            elif field.kind == ELECTRIC:
                for enemy in self.around(field.place, field.wide):
                    if walking[enemy].effects.get(field) is None:  # it has just come in
                        walking[enemy].effects[field] = Effect()
                        self.inflict(field.by, enemy, PARALYSIS, 3.0)
        for enemy, foe in list(walking.items()):
            for name in (SCORCH, BLEED, LACERATE):
                effect = foe.effects.get(name)
                if effect and effect.next <= now < effect.until:
                    damage, gap, element = OVER_TIME[name]
                    effect.next += gap
                    self.hurt(effect.by, enemy, damage * effect.stacks, name, element)
            effect = foe.effects.get(VOLATILE)
            if effect and effect.next <= now < effect.until and not self.dead(enemy):
                effect.next += BURSTS
                self.burst(effect.by, enemy)
        servitors = [enemy for enemy, foe in walking.items() if "protect" in foe.can]
        for enemy, foe in walking.items():
            kept = any(other is not enemy and math.dist(other.pos, enemy.pos) < KEEPS for other in servitors)
            if kept != ("protect" in foe.effects):
                if kept:
                    foe.effects["protect"] = Effect()
                    self.show(enemy, "protect", 600.0)
                else:
                    del foe.effects["protect"]
                    self.hide(enemy, "protect")
            enemy.immune = kept or now < foe.safe
            self.live(enemy, foe, now)
            if enemy.way:
                self.move(enemy, foe, now)

    def move(self, enemy, foe, now):
        """How fast it is, and whether something pulls it."""
        pull = next((field for field in self.fields if field.kind == GRAVITY and field.holds(enemy) and not self.firm(foe, GRAVITY, field.by)), None)
        speed = foe.data["moveSpeed"]
        if "breaker" in foe.can and self.session.monsters[enemy.eid] < foe.first:  # its shield is gone
            speed *= TIRED
        if any(field.kind == EARTH and field.holds(enemy) for field in self.fields) and not self.firm(foe, SLOW, None):
            speed *= 1.0 - EARTH_SLOW * (1.0 + self.has("tdn054"))
        if foe.has(SLOW, now):
            speed *= 1.0 - SLOWER * foe.effects[SLOW].stacks
        if foe.has(PARALYSIS, now) or foe.has(KNOCKOUT, now) or pull:
            speed = 0.0
        enemy.speed = speed

    def live(self, enemy, foe, now):
        """What an enemy does from time to time."""
        if "grow" in foe.can and foe.grown < GROWS:
            foe.next = foe.next or now + GROW
            if now >= foe.next:
                foe.next, foe.grown = now + GROW, foe.grown + 1
                more = GROWN * foe.first
                self.health(enemy, self.session.monsters[enemy.eid] + more, self.session.full[enemy.eid] + more)
        elif "recovery" in foe.can and now >= (foe.next or 0.0):
            health, full = self.session.monsters[enemy.eid], self.session.full[enemy.eid]
            if now < foe.hurt + HEALING and health < full:
                foe.next = now + 3.0  # BuffInfo 2953: GapTime
                self.health(enemy, min(full, health + HEALS * full), full)

    def health(self, enemy, health, full):
        self.session.monsters[enemy.eid], self.session.full[enemy.eid] = health, full
        self.session.set_props(enemy.eid, {"hp": health, "maxhp": full, "finalValue": {"maxHP": full}})

    def jump(self, enemy):
        """It is suddenly some metres further on its way."""
        left, place = JUMP, enemy.pos
        self.show(enemy, "blink", 1.5)
        while left > 0 and enemy.way:
            away = math.dist(place, enemy.way[0])
            if away > left or len(enemy.way) == 1:  # not into the base
                share = min(1.0, left / max(away, 0.01)) * (0.9 if len(enemy.way) == 1 else 1.0)
                place = [a + (b - a) * share for a, b in zip(place, enemy.way[0])]
                break
            left, place = left - away, list(enemy.way.pop(0))
        self.session.enemies.put(enemy, place)

    def taken(self, enemy, amount):
        """An enemy is hit, by a tower or by the player: what is left of it, or becomes of it."""
        if not (foe := self.bulwark.walking.get(enemy)):
            return amount
        now = self.now
        foe.hurt = now
        if foe.affix == "warp" and now >= foe.safe + UNSAFE and not foe.has(MARK, now) and not any(
                field.kind == ELECTRIC and field.holds(enemy) for field in self.fields):
            foe.safe = now + SAFE
        if "blink" in foe.can and now >= foe.jumped + JUMPS and enemy.way:
            foe.jumped = now
            self.jump(enemy)
        more = 0.15 + self.has("tdn049") if foe.has(BLEED, now) or foe.has(LACERATE, now) else 0.0
        more += (0.2 if foe.has(LACERATE, now) else 0.0) + (0.05 if foe.has(MARK, now) else 0.0) + (1.0 if foe.has(WEAK, now) else 0.0)
        return amount * (1.0 + more) * (SHIELDED if foe.affix == "shield" else 1.0)
