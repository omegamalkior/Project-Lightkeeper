"""What the skills of artifacts and of their attributes do in a fight (docs/upgrades.md).

Which ones a character has, and their levels, is in artifacts.py (skills, suits). Their numbers for each level are in SkillLiteParamData
("Artifact_Att_1671_ratio_1"). What a skill does is from its name in SkillInfo and from the notes of its numbers, because we have no English
texts of them: so only those are here where both leave no doubt. The others are listed in docs/upgrades.md.

Ours: that everything which makes a hit stronger is added up, and everything that makes one weaker, and all that OURS says."""
import collections
import math
import time

import abilities
import artifacts
import combat
import weaponry

NEVER = -math.inf
STANDING, MOVING, AIRBORNE = "standing", "moving", "airborne"
# OURS: metres that do not count as moving, seconds without a step until he stands, seconds between two parts of a healing, and how much of a
# hit gets through at least
STILL, STOPPED, STEP, LEAST = 0.1, 0.5, 1.0, 0.2
SNIPER, FARTHER = 20.0, 30.0  # metres, from the notes of 1671
# skill: (when, its number)
STRONGER = {1559: (AIRBORNE, "ratio"), 1562: (STANDING, "ratio_1"), 1567: (MOVING, "ratio")}  # every hit of his
GUNS = {1564: (AIRBORNE, "ratio_2")}  # only those of weapons. That he reloads faster is the client's part
SKILLS = {1565: (MOVING, "ratio")}  # only those of abilities
WEAKER = {1562: (STANDING, "ratio_2"), 1615: (STANDING, "ratio"), 1617: (AIRBORNE, "ratio"), 1677: (MOVING, "ratio")}  # hits that he takes
HEALTH = {1556: -1, 1597: 1, 1593: -1}  # more or less of it in all, and which number says how much
SHIELD = {1556: 1, 1597: -1}
HEALTH_NUMBER, SHIELD_NUMBER = {1556: "ratio_1", 1597: "ratio_2", 1593: "ratio_1"}, {1556: "ratio_2", 1597: "ratio_1"}


class Feats:
    """Those of the character that a session's player is."""
    def __init__(self, session):
        self.session, self.levels = session, {}
        self.counted = True  # whether they counted when his health and shield were worked out
        self.reset()

    def reset(self):
        """He comes to another place."""
        self.place, self.moved = None, NEVER  # where he was, and when he has moved last
        self.until = {}  # skill -> until when it holds
        self.again = {}  # skill -> not before
        self.healing = []  # [when, until when, share of his health]

    def learn(self):
        """He is another character now, or wears something else. A skill that an artifact and a suit have counts once, with the higher level."""
        found, worn = collections.Counter(), self.session.artifacts.worn(self.session.characters.role)
        for levels in artifacts.skills(worn), artifacts.suits(worn):
            for skill, level in levels.items():
                found[int(skill)] = max(found[int(skill)], level)
        self.levels = +found
        for known in self.until, self.again:
            for skill in known.keys() - self.levels.keys():
                del known[skill]
        if 1537 not in self.levels:
            self.healing.clear()

    def number(self, skill, name):
        """One of its numbers at the level that he has; 0 if he does not have it, or if it does not count here."""
        level = self.levels.get(skill, 0) if self.usable else 0
        return abilities.number(f"@Artifact_Att_{skill}_{name}", level) if level else 0.0

    @property
    def usable(self):
        """In Bulwark Ops everybody is the same, as with the perks."""
        return not self.session.beginner and not self.session.bulwark.data

    # ---- how he is ----
    @property
    def state(self):
        if not self.session.landed:
            return AIRBORNE
        return MOVING if time.monotonic() - self.moved < STOPPED else STANDING

    def total(self, which):
        state = self.state
        return sum(self.number(skill, name) for skill, (when, name) in which.items() if when == state)

    def life(self):
        fight = self.session.combat
        return fight.life.get("hp", 0.0) / max(1.0, fight.full.get("hp", 1.0))

    def full(self, health, shield):
        """How much health and shield he has with them."""
        self.counted = self.usable
        return (health * (1 + sum(sign * self.number(skill, HEALTH_NUMBER[skill]) for skill, sign in HEALTH.items())),
                shield * (1 + sum(sign * self.number(skill, SHIELD_NUMBER[skill]) for skill, sign in SHIELD.items())))

    def refit(self):
        """They begin to count, or no longer do: Bulwark Ops begins, or he has left it. He keeps the same share of his health and shield."""
        fight = self.session.combat
        shares = {name: fight.life[name] / max(1.0, most) for name, most in fight.full.items()}
        props = fight.grow()
        fight.life = {name: share * fight.full[name] for name, share in shares.items()}
        self.session.set_props(self.session.avatar_id, {**props, **fight.life})

    # ---- how hard hits are ----
    def always(self):
        """For everything that he does."""
        more = self.total(STRONGER)
        if step := self.number(1618, "ratio_1"):  # for each part of his health that he has lost
            more += self.number(1618, "ratio_2") * int((1 - self.life()) / step + 1e-6)
        return more

    def gun(self, weak, blast, away):
        """How much harder a hit with a weapon is. away: how far from him, in metres."""
        more = self.always() + self.total(GUNS)
        if away >= SNIPER:
            more += self.number(1671, "ratio_2" if away >= FARTHER else "ratio_1")
        if blast:
            more += self.number(1943, "ratio_1")
        else:
            more += -self.number(1664, "ratio_1") if weak else self.number(1664, "ratio_2")
        if self.until.get(1672, NEVER) > time.monotonic():
            more += self.number(1672, "ratio")
        return max(0.0, 1 + more)

    def skill(self):
        """The same for an ability."""
        return 1 + self.always() + self.total(SKILLS)

    @property
    def guard(self):
        """How much of a hit gets through to him."""
        less = self.total(WEAKER) + self.number(1593, "ratio_2")
        if self.until.get(1682, NEVER) > time.monotonic():
            less += self.number(1682, "ratio")
        return max(LEAST, 1 - less)

    # ---- what happens ----
    def heal(self, share):
        self.session.combat.heal(share * self.session.combat.full["hp"])

    def cast(self, place):
        """He uses an ability. place: Abilities.place."""
        if place in ("activeSkill_1", "activeSkill_2") and 1672 in self.levels:
            self.until[1672] = time.monotonic() + self.number(1672, "duration")

    def reloaded(self):
        if 1682 in self.levels:
            self.until[1682] = time.monotonic() + self.number(1682, "duration")

    def killed(self, enemy, how):
        """how: the id of the weapon, or the number of the skill; None: something else."""
        if isinstance(how, int) and self.session.abilities.place(how) in ("activeSkill_1", "activeSkill_2", "superAbility"):
            tier = combat.table("BasePrefab/MonsterPrefab").get(enemy.prefab_id, {}).get("numericTier", 1)
            if share := self.number(1573, "ratio_2" if tier >= weaponry.ELITE else "ratio_1"):
                self.heal(share)

    def hurt(self):
        """A hit has cost him something, and he is still alive."""
        now, life = time.monotonic(), self.life()
        for skill in (1390, 1537):
            if skill in self.levels and life < self.number(skill, "ratio_1") and now >= self.again.get(skill, NEVER):
                self.again[skill] = now + self.number(skill, "cd")
                if skill == 1390:
                    self.heal(self.number(skill, "ratio_2"))
                else:
                    self.healing.append([now + STEP, now + self.number(skill, "duration"), self.number(skill, "ratio_2")])

    def died(self):
        self.until.clear()
        self.healing.clear()

    def tick(self, now):
        """Ten times a second."""
        if self.usable != self.counted:
            self.refit()
        position = self.session.position
        if self.place is None:
            self.place = tuple(position)
        elif math.dist(self.place, position) > STILL:
            self.place, self.moved = tuple(position), now
        for one in self.healing:
            if now >= one[0]:
                one[0] += STEP
                self.heal(one[2])
        self.healing = [one for one in self.healing if one[0] <= one[1] + 0.01]
