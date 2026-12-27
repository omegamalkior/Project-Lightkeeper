"""What traits, Weapon Mastery, Ascend and the talents that wait for something do in a fight (docs/upgrades.md). The talents that always make one
ability stronger or sooner are in talents.py.

The numbers are in SkillLiteParamData ("308_p3_01"). Which of them a skill uses is in SkillInfo (TEXT_TOKEN): the name does not always say it, the
third talent of Ikora has "102_t6_01". When they count is from the English texts of the game, as the Destinypedia has them.

Ours: that everything that makes a hit stronger is added up, but for the part of Weapon Mastery, which multiplies it; that this part is not shown as a
hit of its own; and all that OURS says."""
import math
import time

import abilities
import combat
import relics
import weaponry

NEVER = -math.inf
ONE, TWO, SUPER = "activeSkill_1", "activeSkill_2", "superAbility"  # Abilities.place
SIGNATURES = ONE, TWO
IKORA, GWYNN, TAN, ATTAL, ESTELA, HIDDEN = "h102", "h103", "h104", "h105", "h108", "h115"
JOLDER, MARU, FINNALA, RESOLUTE = "h204", "h206", "h207", "h211"  # the last one is the second Kabr
SIORRA, JAREN, NING, WOLF, HELHEST, UMEKO, TARIQ, EFRIDEET = "h301", "h303", "h305", "h308", "h309", "h310", "h311", "h312"
# Their skills that something depends on
SUNSET, SUNRISE, SHIFT, SIDETRICK, SALVO, DRONES = 1814, 1813, 1815, 1627, 2805, (1055, 1060)
# Seconds that the texts say and no number does: how long Ascend counts after what it waits for, the curse of Siorra ("Corrupt"), the damage
# resistance of Jaren, how fast hits have to follow each other
SPIRIT, SHIFTED, OVERSHIELD, CORRUPT, RESISTS, PULLED, ROW = 6.0, 6.0, 6.0, 8.0, 8.0, 15.0, 5.0
# OURS: how long Resonance (Maru) and Competitive Advantage (Efrideet) last without another hit. A hit that he takes ends them; Jolder has Rage from
# such a hit until her health comes back
FADES = 10.0
# character: the numbers of Weapon Mastery for each of its five steps. It is so much of the shot
MASTERY = {
    GWYNN: ("103_g1_03", "103_g1_04", "103_g1_05", "103_g1_05", "103_g1_06"),
    NING: ("305_g1_02", "305_g1_07", "305_g1_08", "305_g1_08", "305_g1_15"),
    WOLF: ("308_g1_01", "308_g1_02", "308_g1_03", "308_g1_03", "308_g1_05"),
    HELHEST: ("309_g1_03", "309_g1_04", "309_g1_05", "309_g1_05", "309_g1_06"),
    UMEKO: ("310_g1_01", "310_g1_02", "310_g1_03", "310_g1_03", "310_g1_07"),
    SIORRA: ("301_g1_01", "301_g2_01", "301_g3_01", "301_g3_01", "301_g5_01"),
}
SWORD = ("301_g1_02", "301_g2_02", "301_g3_02", "301_g3_02", "301_g5_02")  # Siorra's for a sword
# character: [(which talent, the effect (spell) that hurts more, by how much)]
SPELLS = {
    GWYNN: [(3, 2065, "103_t3_01"), (5, 871, "103_t5_01")],  # Void Dance, and the Void Spirits that it sends
    TAN: [(4, 1218, "104_t4_01")],  # Sunset
}
# character: {the skill whose hit leaves something on the enemy: for how many seconds}
MARKS = {
    ESTELA: {2029: "@108_a2_04"},  # Misfortune
    SIORRA: {979: CORRUPT, 951: CORRUPT},
    UMEKO: {737: "@310_a1_04", 481: "@310_s1_04"},  # Shadow's Curse
    EFRIDEET: {855: "@312_a2_04"},  # a javelin
}
RESISTANCE = TAN, JOLDER, RESOLUTE, HELHEST, TARIQ  # Ascend makes hits weaker for these, too


def number(name, level=1):
    return abilities.number("@" + name, level) or 0.0


class Traits:
    """Those of the character that a session's player is."""
    def __init__(self, session):
        self.session = session
        self.many = 1  # how many enemies this hit reaches
        self.reset()

    def reset(self):
        """He comes to another place, is another character or dies."""
        self.role = self.session.characters.role
        self.until = {}  # what -> until when it holds
        self.marks = {}  # enemy -> until when he has the mark of MARKS
        self.row = {}  # enemy -> [hits of the Super in a row, when the last one was]
        self.extended = self.stacks = 0  # seconds that Gwynn has won; shots of Ning Fei
        self.given = {}  # which ability -> the share of its energy that this use has given back
        self.dusk = None  # whether Tan-2 is in Duskstar; not known until she uses one of the two
        self.song = []  # [when Mint heals again, until when]

    # ---- what he has ----
    @property
    def usable(self):
        """In Bulwark Ops everybody is the same, as with the perks. Somebody else now: nothing of the one before holds."""
        if self.role != self.session.characters.role:
            self.reset()
        return not self.session.beginner and not self.session.bulwark.data

    def level(self, place):
        return self.session.relics.levels.get(self.role, {}).get(place, 0)

    def talent(self, role, which):
        """Whether he is this character and has it: 1 to 6. The same for the traits: 1 to 3."""
        return self.role == role and self.level([*relics.TALENTS][which - 1]) > 0

    def trait(self, role, which):
        return self.role == role and self.level([*relics.TRAITS][which - 1]) > 0

    @property
    def mastery(self):
        """How many steps of Weapon Mastery he has."""
        return sum(self.level(place) > 0 for place in relics.MASTERY)

    @property
    def prime(self):
        """His level of Ascend."""
        return self.session.relics.saved(self.role).get("primeLevel", 0)

    def holds(self, what):
        return self.until.get(what, NEVER) > time.monotonic()

    def start(self, what, seconds):
        self.until[what] = max(self.until.get(what, NEVER), time.monotonic() + seconds)

    def marked(self, monster):
        return self.marks.get(monster, NEVER) > time.monotonic()

    def burns(self, monster):
        return monster in self.session.abilities.fires

    # ---- how hard hits are ----
    def rises(self, monster):
        """Whether Ascend counts now, for a hit of this enemy."""
        if self.role == WOLF:
            return self.burns(monster)
        return self.marked(monster) if self.role == SIORRA else self.holds("ascend")

    def always(self, monster):
        """How much more everything that he does hurts."""
        more = number(f"{self.role[1:]}_prime_1", self.prime) if self.prime and self.rises(monster) else 0.0
        if self.trait(WOLF, 3) and self.burns(monster) and self.tier(monster) >= weaponry.ELITE:  # Bane of the Mighty
            more += number("308_p3_01")
        if self.talent(TAN, 1) and self.dusk:  # Condensed Glow
            more += number("104_t1_02")
        if self.talent(ATTAL, 6) and self.holds("fusion"):  # Light Fusion
            more += number("105_t6_01")
        if self.talent(NING, 2):  # Phantom Strike: his first hit ends the invisibility
            if self.holds("hidden") and not self.holds("seen"):
                del self.until["hidden"]
                self.until["seen"] = time.monotonic() + number("305_t3_03")
            more += number("305_t3_02") * self.holds("seen")
        return more

    def tier(self, monster):
        enemy = self.session.enemies.find(monster)
        return combat.table("BasePrefab/MonsterPrefab").get(enemy.prefab_id, {}).get("numericTier", 1) if enemy else 1

    def gun(self, monster, weapon):
        """How much harder a hit with a weapon is."""
        return (1 + self.always(monster)) * (1 + self.shot(monster, weapon)) if self.usable else 1.0

    def shot(self, monster, weapon):
        """The part of Weapon Mastery."""
        step, names = self.mastery, MASTERY.get(self.role)
        if not step or not names:
            return 0.0
        if self.role == SIORRA and abilities.info(abilities.shots(weapon)[0]).get("clsName") == "SkillSword":
            names = SWORD
        ready = {GWYNN: self.holds("piercing"), NING: self.stacks > 0, WOLF: self.burns(monster), HELHEST: self.holds("overclocked")}
        if not ready.get(self.role, self.marked(monster)):
            return 0.0
        return number(names[step - 1]) + number("309_t3_02") * self.talent(HELHEST, 3)

    def skill(self, monster, skill, spell):
        """The same for an ability. spell: its effect that has hit."""
        if not self.usable:
            return 1.0
        more = 1 + self.always(monster)
        for which, one, name in SPELLS.get(self.role, ()):
            if one == spell and self.talent(self.role, which):
                more *= 1 + number(name)
        if self.session.abilities.place(skill) == SUPER:
            if self.trait(IKORA, 2):  # Engulfing Supernova
                more *= 1 + min(self.many * number("102_p2_01"), number("102_p2_02"))
            if self.trait(NING, 2):  # Acme of Perfection
                hits, last = self.row.get(monster, (0, NEVER))
                hits = hits + 1 if time.monotonic() - last < ROW else 0
                self.row[monster] = hits, time.monotonic()
                more *= 1 + min(hits * number("305_p3_01"), number("305_p3_02"))
        return more

    @property
    def guard(self):
        """How much of a hit gets through to him."""
        if not self.usable:
            return 1.0
        less = number(f"{self.role[1:]}_prime_2", self.prime) if self.prime and self.role in RESISTANCE and self.holds("ascend") else 0.0
        if self.talent(TAN, 1) and self.dusk is False:
            less += number("104_t1_03")
        return 1 - less

    @property
    def healing(self):
        """How much more health he gets when something heals him."""
        return number("103_t4_01") if self.usable and self.talent(GWYNN, 4) else 0.0  # Void Wave

    # ---- what happens ----
    def cast(self, skill, place):
        """He uses an ability. place: Abilities.place."""
        if not self.usable:
            return
        role, now = self.role, time.monotonic()
        self.given.pop(place, None)
        if place in SIGNATURES or place == SUPER:
            if role == NING:
                self.stacks = min(int(number("305_g1_04")), self.stacks + int(number("305_g1_01")))
            if self.trait(HIDDEN, 2):  # Light's Convergence: an Overshield
                self.start("ascend", OVERSHIELD)
        if role == TAN and skill in (SUNSET, SUNRISE):
            self.dusk = skill == SUNSET
        elif role == TAN and skill == SHIFT:
            self.dusk = None if self.dusk is None else not self.dusk
            self.start("ascend", SHIFTED)
        elif role == GWYNN and place in SIGNATURES:
            self.until["piercing"], self.extended = now + number("103_g1_07"), 0
        elif role == GWYNN and place == SUPER:  # it brings Void Spirits
            self.start("ascend", SPIRIT)
        elif role == ATTAL and place == SUPER and self.trait(ATTAL, 1):  # Song of Peace
            self.song = [now + number("105_p1_02"), now + number("105_p1_04")]
        elif role == ATTAL and place == TWO and self.session.abilities.form:
            self.start("fusion", number("105_t6_02"))
        elif role == ESTELA and place == TWO:  # an illusion
            self.start("ascend", number("108_t4_01" if self.talent(ESTELA, 3) else "108_a1_06"))
        elif role == RESOLUTE and place == ONE:  # a barrier
            self.start("ascend", number("211_a1_03"))
        elif role == JAREN and place == TWO:
            self.start("ascend", RESISTS)
            self.start("odds", number("303_t2_02"))
        elif role == NING and skill == SIDETRICK:  # a clone, next to whom he is faster
            self.start("ascend", number("305_a1_04"))
            self.until["hidden"] = now + number("305_t3_01")
            self.until["seen"] = NEVER
        elif role == HELHEST and skill in DRONES:
            self.start("ascend", number("309_a1_03"))
        elif role == HELHEST and skill == SALVO:
            self.start("overclocked", number("309_g1_01"))

    def struck(self, monster, base):
        """A hit with a weapon, after its damage. base: what the bullet does by itself."""
        if not self.usable:
            return
        self.stacks = max(0, self.stacks - 1)
        if self.role == GWYNN and self.mastery >= 4 and self.holds("piercing") and self.extended < number("103_g1_08"):
            self.extended += 1
            self.until["piercing"] += 1
        self.drain(monster, base)

    def landed(self, monster, skill, base):
        """A hit with an ability, after its damage. base: its number."""
        if not self.usable:
            return
        seconds = MARKS.get(self.role, {}).get(skill)
        if seconds:
            self.marks[monster] = time.monotonic() + abilities.number(seconds) + (
                number("312_t4_02") - number("312_a2_04") if self.talent(EFRIDEET, 4) else 0.0)
        place = self.session.abilities.place(skill)
        if self.role == TARIQ and place == TWO:  # it pulls them
            self.start("ascend", PULLED)
        elif self.role == MARU and place in (ONE, TWO, SUPER) or self.role == EFRIDEET and place == TWO:
            self.start("ascend", FADES)
        elif self.trait(HIDDEN, 2):
            self.start("ascend", OVERSHIELD)
        if self.trait(JAREN, 2):  # Light's Requite
            self.session.combat.heal(base * number("303_p2_01"))
        self.drain(monster, base)

    def drain(self, monster, base):
        """A hit that gives him health."""
        share = 0.0
        if self.talent(SIORRA, 2) and self.marked(monster):  # Hungry Blade
            share = number("301_p1_01")
        elif self.talent(ESTELA, 1) and self.marked(monster):  # Battle for Battle
            share = number("108_t1_01")
        elif self.talent(JAREN, 2) and self.holds("odds"):  # Against the Odds
            share = number("303_t2_03")
        self.session.combat.heal(base * share)

    def killed(self, monster, how):
        """how: the id of the weapon, or the number of the skill; None: something else."""
        fight, skills = self.session.combat, self.session.abilities
        marked, usable = self.marked(monster), self.usable
        self.marks.pop(monster, None)
        self.row.pop(monster, None)
        if not usable:
            return
        place = skills.place(how) if isinstance(how, int) else None
        if self.role == GWYNN:  # a Void Spirit
            self.start("ascend", SPIRIT)
        if self.talent(SIORRA, 2) and marked:
            fight.heal(number("301_p1_02") * fight.full["hp"])
        if self.talent(EFRIDEET, 1) and marked:  # Lightning Recovery
            fight.heal(number("312_t1_01"))
            skills.refund(855, number("312_t1_02"))
        if self.trait(FINNALA, 1) and place == ONE:  # Unending Stream
            skills.refund(how, self.give(place, number("207_p1_01"), number("207_p1_02")))
        if self.trait(NING, 1) and place == ONE:  # Mind Meld
            skills.refund(SIDETRICK, number("305_t4_01"))
        if self.trait(MARU, 3) and place == SUPER and skills.form:  # Final Wish
            tier = self.tier(monster)
            share = number("206_p3_01" if tier < weaponry.ELITE else "206_p3_02" if tier == weaponry.ELITE else "206_p3_03")
            skills.prolong(self.give(place, share, number("206_p3_04")))

    def give(self, place, share, most):
        """A share of the energy, but not more than so much for one use."""
        share = max(0.0, min(share, most - self.given.get(place, 0.0)))
        self.given[place] = self.given.get(place, 0.0) + share
        return share

    def hurt(self):
        """An enemy has hurt him."""
        if self.role == JOLDER:
            self.until["ascend"] = time.monotonic() + combat.HEALTH_AFTER
        elif self.role in (MARU, EFRIDEET):
            self.until.pop("ascend", None)

    def tick(self, now):
        """Ten times a second."""
        if not self.usable:
            return
        if self.until.get("hidden", math.inf) <= now:  # nobody was hit: it counts from here on
            self.until["seen"] = self.until.pop("hidden") + number("305_t3_03")
        if self.song and now >= self.song[0]:
            self.session.combat.heal(number("105_p1_03"))
            self.song[0] += number("105_p1_02")
            if self.song[0] > self.song[1] + 0.01:
                self.song = []
