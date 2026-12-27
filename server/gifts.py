"""The perks of the Realm of the Nine, the "Gifts of the Nine" (docs/nine.md).

What each one does is from its description, its numbers from GameplayModifierData ("params"). They are asked for by the first form of the perk;
the numbers are those of the form that he has. The names of the numbers in the game: "num" is meant as it is, "cnum" is damage and grows with
the player (DungeonCrawl_perkDamageRatio, which the client multiplies the texts with; that it is how much his weapon has grown is ours).

Ours: that everything which makes a hit stronger is added up, how the comets and arrows find their targets, and all that OURS says."""
import math
import random
import time

import combat
import prologue

ARC, SOLAR, VOID = 1, 2, 3  # elementType
MELEE, SKILLS, SUPER = "activeSkill_3", ("activeSkill_1", "activeSkill_2"), "superAbility"  # Abilities.place
POISON, BURN, CUT, SHOCK, CHAIN = "poison", "burn", "cut", "shock", "chain"  # what an enemy can suffer from
SECOND = 10.0  # what poison and fire cost in a second, for each stack; only in the texts
MOST = 10  # stacks. For the fire as its text says; for the poison ours
QUICK = 0.5  # seconds between two hits, for tp062; from its text
STEP = 1.0  # seconds between two bites of something that goes on hurting
# OURS: seconds until a comet or an arrow is there, how far they reach, how wide the slash is, seconds of a stronger shield
FLIGHT, ARROW, REACH, WIDTH, EXTRA = 0.6, 0.15, 60.0, 2.5, 5.0
# From the texts: the length of the slash, seconds between two arrows, how much sooner the shield comes back (tp326)
SLASH, LEFT, SOONER = 7.0, 0.3, 0.2


def element(session, weapon=None):
    """That of a weapon, or else of what the character does."""
    return (combat.table("WeaponData").get(weapon, {}) if weapon else combat.table("RoleData").get(session.characters.role, {})).get("elementType")


class Mark:
    """Something that an enemy suffers from."""
    def __init__(self, now):
        self.since, self.until, self.stacks, self.next = now, now, 0, now + STEP


class Gifts:
    """Those of a session's player."""
    def __init__(self, session):
        self.session = session
        self.reset()

    def reset(self):
        """A new room."""
        self.marks = {}  # enemy -> kind -> Mark
        self.hits, self.rest = {}, 0.0  # enemy -> (when a skill has hit it last, when a weapon, quick hits); when tp053 has helped last
        self.until = {}  # what goes on for a while: perk -> until when
        self.ready = {}  # what waits for the next hit: perk -> how often, or its numbers
        self.shots, self.after = 0, {}  # hits with a gun, for tp314; perk -> not again before
        self.pools = []  # places that hurt: [until, next, place, radius, damage, what comes at the end]
        self.soon = []  # (when, what to do)
        self.target = None  # the enemy that he has hit last

    # ---- the numbers ----
    @property
    def own(self):
        return self.session.nine.perks

    def one(self, root):
        """The numbers of a perk, if he has it."""
        return (combat.table("GameplayModifierData").get(self.own[root], {}).get("params") or {}) if root in self.own else None

    def ratio(self):
        gear = self.session.equipped.get(self.session.slot) if self.session.slot else None
        return round(combat.better(self.session.weapons.get(gear[0], {"weaponID": gear[1]})), 3) if gear else 1.0

    def lasts(self, root, now=None):
        return self.until.get(root, 0.0) > (now or time.monotonic())

    def has(self, monster, kind, now=None):
        mark = self.marks.get(monster, {}).get(kind)
        return mark if mark and mark.until > (now or time.monotonic()) else None

    def mark(self, monster, kind, seconds, stacks=1):
        now = time.monotonic()
        if self.session.monsters.get(monster, 0) <= 0:
            return Mark(now)
        mark = self.has(monster, kind, now)
        if not mark:
            mark = self.marks.setdefault(monster, {})[kind] = Mark(now)
        mark.until, mark.stacks = now + seconds, min(MOST, mark.stacks + stacks)
        return mark

    # ---- hurting ----
    def alive(self):
        return [monster for monster, hp in self.session.monsters.items() if hp > 0 and self.session.enemies.find(monster)]

    def near(self, place, radius, but=None):
        """The enemies there, the nearest first."""
        found = [(math.dist(place, self.session.places[monster]), monster) for monster in self.alive() if monster != but]
        return [monster for away, monster in sorted(found) if away <= radius]

    def hurt(self, monster, amount):
        """By a perk. That does not wake up the others."""
        if amount > 0 and self.session.monsters.get(monster, 0) > 0:
            x, y, z = self.session.places[monster]
            self.session.damage(monster, {prologue.KEY_HIT_POS: [x, y + 1.0, z]}, amount)

    def blast(self, place, radius, amount, but=None):
        for monster in self.near(place, radius, but):
            self.hurt(monster, amount)

    def aim(self):
        """Whom a comet flies to: the one that he has hit last, or the nearest."""
        if self.session.monsters.get(self.target, 0) > 0:
            return self.target
        return next(iter(self.near(self.session.position, REACH)), None)

    def later(self, seconds, what):
        self.soon.append((time.monotonic() + seconds, what))

    # ---- what he does ----
    def stronger(self, monster, enemy, weak, how):
        """How much harder a hit of his is. how: the id of the weapon, or the number of the skill; None: a perk has done it."""
        if not self.own or how is None:
            return 1.0
        session, now, one, more = self.session, time.monotonic(), self.one, 0.0
        gun, never = isinstance(how, str), -math.inf
        skilled, shot, quick = self.hits.get(monster, (never, never, 0))
        quick = quick + 1 if now - max(skilled, shot) < QUICK else 0
        health = session.monsters[monster] / max(1.0, session.full[monster])
        life, away = session.combat.life["hp"] / session.combat.full["hp"], math.dist(session.position, enemy.pos)
        kind = element(session, how if gun else None)
        if n := one("tp068"):  # on enemies that have more than so much health
            more += n["num_1"] * (health > n["num_0"])
        if n := one("tp317"):  # or less
            more += n["num_1"] * (health < n["num_0"])
        if n := one("tp320"):  # when he has so much health himself
            more += n["num_0"] * (life > n["num_1"])
        if n := one("tp323"):  # for each percent that he has lost
            more += n["num_1"] * int((1 - life) / n["num_0"] + 1e-6)
        if n := one("tp341"):  # on enemies that are near
            more += n["num_1"] * (away <= n["num_0"])
        if (n := one("tp350")) and gun and not weak:
            more += n["num_0"]
        if (n := one("tp080")) and weak:
            more += n["num_0"]
        if (n := one("tp095")) and not gun:
            more += n["num_0"]
        if (n := one("tp441")) and gun and now - skilled < n["num_0"]:  # for so many seconds after a skill has hit it
            more += n["num_1"]
        if (n := one("tp367")) and not gun and now - shot < n["num_1"]:  # and after a weapon has
            more += n["num_0"]
        if (n := one("tp053")) and not weak and now - self.rest >= n["num_0"]:  # the first one after so many seconds
            more, self.rest = more + n["num_1"], now
        if n := one("tp062"):  # for each quick hit before it on the same enemy
            more += n["num_0"] * min(quick, n["num_1"])
        if (n := one("tp071")) and gun and self.lasts("tp071", now):  # after he has reloaded
            more += n["num_0"]
        if (n := one("tp089")) and self.lasts("tp089", now):  # after his Super
            more += n["num_0"]
        if (n := one("tp304")) and gun and self.ready.pop("tp304", None):  # after a precise hit
            more += n["num_0"]
        if (n := one("tp413")) and kind == SOLAR and (fire := self.has(monster, BURN, now)):  # for each second that it burns
            more += n["num_0"] * min(int(now - fire.since), n["num_1"])
        if (n := one("tp428")) and self.has(monster, CUT, now):
            more += n["num_1"]
        if (n := one("tp444")) and kind == ARC and self.has(monster, SHOCK, now):
            more += n["num_1"]
        if (n := one("tp459")) and kind == VOID and self.has(monster, CHAIN, now):
            more += n["num_2"]
        self.hits[monster] = skilled if gun else now, now if gun else shot, quick
        return 1 + more

    def struck(self, monster, amount, weak, how):
        """A hit of his was that hard. What comes of it."""
        if not self.own or how is None:
            return
        session, now, one = self.session, time.monotonic(), self.one
        gun, place, self.target = isinstance(how, str), session.places.get(monster, session.position), monster
        ratio = self.ratio()
        if n := self.ready.pop("tp111", None):  # it pulls the others to it; that they come nearer is not there yet
            radius, seconds, force = n
            hold = (one("tp117") or {}).get("cnum_0", 0) * ratio * force
            end = (one("tp114") or {}).get("cnum_0", 0) * ratio * force * seconds
            self.pools.append([now + seconds, now + STEP, place, radius, hold, end])
        if (n := one("tp050")) and random.random() < n["num_0"]:
            mark = self.mark(monster, POISON, n["num_1"])
            if (more := one("tp211")) and mark.stacks == more["num_0"]:
                self.mark(monster, POISON, n["num_1"], more["num_1"])
        if (n := one("tp407")) and not gun:
            self.burn(monster, n["num_0"], n["num_1"])
        if (n := one("tp410")) and gun and self.lasts("tp410", now) and one("tp407"):
            self.burn(monster, n["num_1"], one("tp407")["num_1"])
        if gun and self.has(monster, SHOCK, now) and (n := one("tp447")):
            self.hurt(monster, n["num_0"] * amount)
        if not gun and self.has(monster, SHOCK, now) and (n := one("tp450")):
            self.blast(place, n["num_0"], n["num_1"] * amount, monster)
        if self.has(monster, CHAIN, now) and (n := one("tp462")) and now >= self.after.get("tp462", 0.0):
            self.after["tp462"] = now + n["num_1"]
            self.blast(place, n["num_2"], n["num_0"] * ratio)
        if (n := one("tp444")) and not gun:
            self.mark(monster, SHOCK, n["num_0"])
        if (n := one("tp459")) and not gun:
            self.mark(monster, CHAIN, n["num_0"])
        if self.ready.get("tp425") and one("tp425"):
            self.ready["tp425"] -= 1
            self.slash(place, ratio)
        if (n := one("tp347")) and not gun and session.abilities.place(how) == MELEE:
            self.hurt(monster, n["num_0"] * ratio)
        if gun:
            self.shots += 1
            if (n := one("tp314")) and self.shots % n["num_0"] == 0:
                self.blast(place, n["num_1"], amount, monster)
            if (n := one("tp311")) and random.random() < n["num_0"]:
                self.load(n["num_1"])
            if weak:
                self.precise(monster, amount, place, now)

    def precise(self, monster, amount, place, now):
        if self.one("tp304"):
            self.ready["tp304"] = True
        if n := self.one("tp307"):
            self.blast(place, n["num_0"] / 2, amount)
        if (n := self.one("tp474")) and now >= self.after.get("tp474", 0.0):
            self.after["tp474"] = now + LEFT
            force, count = n["num_0"], 1
            if n := self.one("tp480"):
                force, count = force * (1 + n["num_0"]), 2
            if n := self.one("tp481"):
                force *= 1 + min(n["num_1"], n["num_0"] * math.dist(self.session.position, place))
            for number in range(count):
                self.later(ARROW * (number + 1), lambda: self.arrow(monster, force * amount))

    def arrow(self, monster, amount):
        if self.ready.pop("tp477", None) and (n := self.one("tp477")):
            amount *= 1 + n["num_0"]
        self.ready["tp477"] = True
        self.hurt(monster, amount)
        if n := self.one("tp484"):
            for other in self.near(self.session.places.get(monster, self.session.position), n["num_0"], monster)[:int(n["num_1"])]:
                self.hurt(other, amount)

    def slash(self, place, ratio):
        """In front of him, towards the one that he has hit."""
        start, reached = self.session.position, []
        away = max(0.1, math.dist(start, place))
        way = [(b - a) / away for a, b in zip(start, place)]
        more = self.one("tp437")
        length, force = (more["num_1"], 1 + more["num_0"]) if more else (SLASH, 1.0)
        for monster in self.near(start, length + WIDTH):
            spot = self.session.places[monster]
            along = max(0.0, min(length, sum((b - a) * d for a, b, d in zip(start, spot, way))))
            if math.dist(spot, [a + d * along for a, d in zip(start, way)]) < WIDTH:
                reached.append(monster)
        for monster in reached:
            if n := self.one("tp428"):
                self.mark(monster, CUT, n["num_0"])
            self.hurt(monster, self.one("tp425")["num_0"] * ratio * force)
        if len(reached) == 1 and (n := self.one("tp434")):
            self.hurt(reached[0], n["num_0"] * ratio)

    def burn(self, monster, stacks, seconds):
        mark = self.mark(monster, BURN, seconds, stacks)
        n = self.one("tp416")
        if n and mark.stacks >= MOST and time.monotonic() >= self.after.get(("tp416", monster), 0.0):  # it goes off
            self.after["tp416", monster] = time.monotonic() + n["cd_num"]
            mark.until, wide, place = 0.0, self.one("tp419"), self.session.places[monster]
            for other in self.near(place, 8.0 * (1 + (wide["num_0"] if wide else 0.0))):
                self.hurt(other, n["num_0"] * self.ratio())
                if self.session.monsters.get(other, 0) <= 0:
                    self.heal((self.one("tp422") or {}).get("num_1", 0.0))
                elif wide and other != monster:
                    self.mark(other, BURN, seconds)

    def heal(self, share):
        if share:
            self.session.combat.heal(share * self.session.combat.full["hp"])

    def shield(self, amount):
        life, full = self.session.combat.life, self.session.combat.full
        if not self.session.combat.dead and life["shield"] < full["shield"]:
            self.session.combat.show(shield=min(full["shield"], life["shield"] + amount))

    def load(self, bullets=None):
        """Bullets from the reserve into the weapon in his hands; None: as many as go in."""
        session = self.session
        if session.slot in session.ammo:
            _, weapon, loaded, reserve = session.ammo[session.slot]
            taken = max(0, min(prologue.magazine(weapon)[0] - loaded, reserve, reserve if bullets is None else int(bullets)))
            if taken:
                session.ammo[session.slot][2:] = loaded + taken, reserve - taken
                session.show_ammo(session.slot)

    def cast(self, place):
        """He uses an ability. place: Abilities.place."""
        if not self.own or place not in (MELEE, SUPER, *SKILLS):
            return
        now, one, super_ = time.monotonic(), self.one, one_more(self, "tp399")
        if place == SUPER:
            for root, number in ("tp089", "num_1"), ("tp399", "num_2"):
                if n := one(root):
                    self.until[root] = now + n[number]
        comets = one("tp209") if place == MELEE else one("tp056")
        if comets:
            count = 1 if place == MELEE else 2 + int((one("tp396") or {}).get("num_0", 0)) + int(super_.get("num_0", 0))
            cost = comets["cnum_1"] + super_.get("cnum_1", 0)
            for number in range(count):
                self.later(FLIGHT + 0.2 * number, lambda: self.hurt(self.aim(), cost * self.ratio()))
        if place == MELEE:
            return
        if n := one("tp380"):
            wide, shield = (one("tp383") or {}).get("num_0", 6.0), self.session.combat.full["shield"]
            wave = n["num_1"] * shield
            for number in range(int(n["num_2"])):
                self.later(number * STEP + 0.1, lambda: self.blast(self.session.position, wide, wave))
        if n := one("tp389"):
            self.shield(n["num_0"] * self.session.combat.life["shield"])
        if n := one("tp410"):
            self.until["tp410"] = now + n["num_0"]
        if one("tp425"):
            self.ready["tp425"] = self.ready.get("tp425", 0) + 1

    def reloaded(self, share):
        """He has reloaded. share: how much was still in the magazine."""
        if n := self.one("tp071"):
            self.until["tp071"] = time.monotonic() + n["num_1"]
        if n := self.one("tp111"):
            radius, seconds, force = n["num_0"], (self.one("tp370") or {}).get("num_0", n["num_1"]), 1.0
            if (more := self.one("tp120")) and share > more["num_0"]:
                force += more["num_1"]
            if (more := self.one("tp123")) and share < more["num_0"]:
                radius, seconds = radius * (1 + more["num_1"]), seconds * (1 + more["num_1"])
            self.ready["tp111"] = radius, seconds, force

    def killed(self, monster, enemy, weak, how):
        """An enemy has died."""
        marks, place, now, one = self.marks.pop(monster, {}), self.session.places.get(monster, enemy.pos), time.monotonic(), self.one
        if not self.own:
            return
        held = {kind for kind, mark in marks.items() if mark.until > now}
        if (n := one("tp440")) and math.dist(self.session.position, enemy.pos) <= n["num_0"]:
            self.heal(n["num_1"])
        if n := one("tp392"):
            self.shield(n["num_0"] * self.session.combat.full["shield"])
        if one("tp310") is not None and weak and isinstance(how, str) or one("tp471") is not None and CHAIN in held:
            self.load()
        if (n := one("tp335")) and POISON in held:
            self.pools.append([now + n["num_2"], now + STEP, place, n["num_0"], n["cnum_1"] * self.ratio(), 0.0])
        if (n := one("tp453")) and SHOCK in held:
            for other in self.near(place, n["num_0"], monster)[:1]:
                self.mark(other, SHOCK, (one("tp444") or {"num_0": 7})["num_0"])
                self.later(ARROW, lambda: self.hurt(other, n["num_1"] * self.ratio()))

    @property
    def guard(self):
        """How much of a hit gets through to him."""
        return 1 - (self.one("tp074") or {}).get("num_0", 0.0) if self.lasts("tp074") else 1.0

    @property
    def rested(self):
        """How long it takes until his shield comes back."""
        return 1 - SOONER if self.one("tp326") is not None else 1.0

    def broken(self):
        """His shield is gone."""
        if self.one("tp074"):
            self.until["tp074"] = time.monotonic() + EXTRA

    def tick(self, now):
        """Ten times a second."""
        if not self.own:
            return
        due, self.soon = [one for one in self.soon if one[0] <= now], [one for one in self.soon if one[0] > now]
        for _, what in due:
            what()
        for pool in list(self.pools):
            until, again, place, radius, amount, end = pool
            if now >= again:
                pool[1] += STEP
                self.blast(place, radius, amount)
            if now >= until and pool in self.pools:
                self.pools.remove(pool)
                self.blast(place, radius, end)
        if any(self.marks.values()):
            self.suffer(now)

    def suffer(self, now):
        """What the poison, the fire and the chains cost."""
        ratio, poison, chains = self.ratio(), self.one("tp332"), self.one("tp468")
        for monster in list(self.marks):
            for kind, mark in list(self.marks.get(monster, {}).items()):
                if now >= mark.next and mark.next <= mark.until + 0.1:
                    mark.next += STEP
                    if kind in (POISON, BURN):
                        self.hurt(monster, SECOND * mark.stacks * ratio)
                    if kind == POISON and poison and random.random() < poison["num_0"]:
                        self.blast(self.session.places[monster], 6.0, SECOND * mark.stacks * ratio, monster)
                    if kind == CHAIN and chains:
                        self.hurt(monster, chains["num_0"] * ratio)
                elif now > mark.until:
                    self.marks.get(monster, {}).pop(kind, None)
        if now >= self.after.get("rest", 0.0):
            self.after["rest"] = now + STEP
            burning, cut = (sum(kind in marks for marks in self.marks.values()) for kind in (BURN, CUT))
            self.heal((self.one("tp422") or {}).get("num_0", 0.0) * (burning > 0) + (self.one("tp431") or {}).get("num_0", 0.0) * cut)


def one_more(gifts, root):
    """The numbers of a perk that is at work for a while."""
    return gifts.one(root) or {} if gifts.lasts(root) else {}
