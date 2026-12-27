"""What a character can do besides shooting: the two abilities, the melee attack and the Super.

The client has all of it and shows it by itself. It wants to know from the server which skills there are and how much
energy they have, and it reports what they hit; what a hit costs and how long a Super lasts is the server's business.
Tables (runtime/tables, tools/tables.py; the last one with tools/livetable.py):
- ReliquaryData: the skills of a character (activeSkill_1 to _3, superAbility). The first of a list is the one on the
  button, the others take its place now and then;
- WeaponData: those of a weapon (weaponSkillLiteID and so on);
- SkillLite/SkillInfo: the button of a skill (FireType) and its recharge time (cd: seconds, or the name of a number);
- SkillLiteParamData: the numbers of the skills;
- SkillLiteTransformData: the Supers that last a while: how long, and the attack that the fire button has in them."""
import functools
import time

import combat
import mutated
import prologue
import surprises

KEY_ID, KEY_PARENT, KEY_SPELL = 1, 3, 11  # USkillLiteContextKey.LogicContextKeyCode
SUPER_ENERGY, SUPER_SHOOT = 10, 60  # UConst.FireTypeEnum.TRANSFORM_POWER and SUPER_POWER_SHOOT: what the buttons of the Super
# and of the shots are while a Super lasts
LATER = 53, 54, 55  # UConst.SECOND_RELIQUARY_FIRETYPE: a second use that the server offers for a moment. Not yet
ABILITY_BUTTONS = 9, 10  # UConst.UIEnum
HEAVY, PARRY = 5, 14  # the same: the heavy blow with a sword and the parry
EXIT_AFTER = 3.0  # seconds the client has to come out of a Super; it finishes a blow first
# The effects (spells) that hurt whom they hit: the number that says how much -> their ids. The others fly, look for a target
# or push. The client's copy of the spells does not say it; it follows from their names and from the descriptions.
HURTS = {spell: "@" + name for name, spells in {
    "common_melee_01": [1194], "common_melee_02": [185], "common_melee_03": [192],  # the fists: Hunter, Warlock, Titan
    "102_a1_03": [48], "102_a2_02": [924, 928], "102_s1_04": [960],  # Ikora: Mini Nova, Satellites, Supernova
    "103_a1_03": [2065], "103_a1_05": [871], "103_a2_03": [170, 759], "103_s1_03": [2064],  # Gwynn: Verdict and her spirits
    "104_a1_02": [1218],  # Tan-2: Sunset
    "105_a1_07": [1028], "105_s1_02": [1897],  # Attal: Arc Missile, Arc Light
    "108_a2_02": [1434], "108_s1_04": [1652],  # Estela
    "109_a2_02": [375],  # Rossi-11: threads
    "115_a1_04": [754], "115_a1_06": [950], "115_a2_11": [944], "115_s1_06": [804],  # Ikora, the Hidden
    "202_a2_02": [1103], "202_s1_06": [1135], "202_s1_02": [1405],  # Kabr
    "204_a1_02": [214], "204_a2_03": [1173],  # Jolder: her shield thrown, and slammed on the ground
    "205_a1_01": [1712], "205_a1_02": [1727], "205_s1_02": [1730], "205_s1_03": [1729],  # Xuan Wei
    "206_a2_02": [947], "206_a2_06": [952], "206_s1_02": [1067, 1107],  # Maru: her cannon
    "207_a2_02": [1572], "207_s1_04": [2173],  # Finnala
    "210_a1_04": [675], "210_s1_01": [664],  # Cassian: his hammer
    "211_a2_02": [748, 905], "211_s1_02": [1090],  # Kabr (211): the end of his beam
    "301_b2_01": [596], "301_s1_01": [404],  # Siorra
    "303_a1_11": [1475, 1622, 1623, 1624, 1625, 1855], "303_a2_09": [1148], "303_s1_08": [189, 1121],  # Jaren: Vows
    "305_a2_04": [940, 1316], "305_s1_04": [426, 427, 1070, 1104],  # Ning Fei: his staff
    "308_a1_04": [1284], "308_a2_03": [1143], "308_s1_04": [1245],  # Wolf: strike, Flames, blow of the Super
    "309_a2_05": [107, 1972], "309_a2_17": [125],  # Helhest
    "310_a1_05": [485], "310_a1_08": [503], "310_s1_05": [296, 459], "310_s1_07": [428, 463],  # Umeko: her shuriken
    "311_a1_01": [661, 662], "311_a2_04": [401], "311_a2_12": [874], "311_s1_09": [688],  # Tariq: his scimitars
    "312_a2_02": [480], "312_a2_03": [557, 656], "312_s1_02": [478], "312_s1_03": [476],  # Efrideet: her javelin
}.items() for spell in spells}
BURNS = {1143: ("@308_a2_05", "@308_a2_04")}  # these set him on fire: what it costs in a second, and how long it lasts
FIRE = 1002  # SkillLite/BuffInfo: how that looks
GROWS = {1245: ("@308_s1_06", "@308_s1_07", "@308_s1_05"), 1729: ("@205_s1_05", "@205_s1_06", 99),
         804: ("@115_s1_08", "@115_s1_09", 10)}  # one after the other costs him more: by how much, at most, and within how many seconds
AGAIN = {1284: 1743}  # the skill is ready again at once if this kills
HEALS = {205: "@105_a2_02", 1147: "@210_a2_02"}  # skills that give the player health: Attal's, Cassian's
SUPER_GUARD = 0.5  # what hits the player in a Super costs him only that much; ours, the game just says "high damage resistance"


@functools.lru_cache(None)
def number(name, level=1):
    """A number of a skill: "@308_a1_01" is one in SkillLiteParamData. What hurts and what heals grows with the level."""
    if isinstance(name, str) and name.startswith("@"):
        data = combat.table("SkillLiteParamData").get(name[1:], {})
        return data.get(f"PVEVal_{level}", data.get("PVEVal", 0.0))
    return name or 0.0


def info(skill):
    return combat.table("SkillLite/SkillInfo").get(str(skill), {})


@functools.lru_cache(None)
def form(skill):
    """What this skill makes of the player, if it is a Super that lasts."""
    return next((t for t in combat.table("SkillLiteTransformData").get("Data", {}).values()
                 if t.get("skillID") == skill and t.get("TransformType") == 1 and t.get("keepEnergy")), None)


@functools.lru_cache(None)
def of(role):
    """The skills of a character, one for each FireType: his way to hit, the two abilities and the Super. {skill: button}"""
    character, buttons, taken = combat.table("ReliquaryData").get(role[1:], {}), {}, set(LATER)
    for name in ("activeSkill_3", "activeSkill_1", "activeSkill_2", "superAbility"):
        skills = character.get(name) or []
        for skill in map(int, skills if isinstance(skills, list) else [skills]):
            if info(skill) and info(skill)["FireType"] not in taken:
                taken.add(info(skill)["FireType"])
                buttons[skill] = info(skill).get("buttonEnum", 0)
    first = [int(character[name][0]) for name in ("activeSkill_1", "activeSkill_2") if character.get(name)]
    for skill in first:  # Tan-2 has three for one button, and which one it is depends on her passive skill
        if buttons.get(skill, 0) < 0:
            buttons[skill] = next(b for b in ABILITY_BUTTONS if b not in buttons.values())
    return buttons or {prologue.MELEE_SKILL: info(prologue.MELEE_SKILL).get("buttonEnum", 0)}


def shots(weapon):
    """The skills of a weapon: to shoot, or those of a sword: a blow, a heavy one and the parry."""
    data = combat.table("WeaponData").get(weapon, {})
    more = [data[name] for name in ("weaponRSkillLiteID", "weaponDefenseSkillLiteID") if data.get(name)]
    return [data.get("weaponSkillLiteID", prologue.SHOOT_SKILL), *more]


class Abilities:
    """Those of a session's player."""
    def __init__(self, session):
        self.session = session
        self.own, self.known = {}, {}  # the skills of the character, and those that the client has got from us
        self.spells, self.skills = {}, {}  # the number of an effect -> its spell, and the skill it comes from
        self.swung, self.blow = 0.0, 1.0  # the last heavy blow with a sword, and how much of a light one it was
        self.fires = {}  # enemy -> until when he burns, when it hurts next, and how much
        self.blows = {}  # enemy -> how many in a row he has got, and when the last one
        self.form, self.until, self.leaving = None, 0.0, False  # the Super he is in, and when it ends
        self.charged = {}  # button -> (its energy, when that was so)

    def set(self, *path, value):
        self.session.set_attr(self.session.avatar_id, list(path), value)

    def first(self, role, weapon):
        """The skills for the login."""
        self.own = of(role)
        self.known = self.session.talents.quicken(prologue.skills([*shots(weapon), *self.own], buttons=self.own))
        return self.known

    def become(self, role, weapon):
        self.own = of(role)
        self.charged.clear()
        self.hold(weapon)

    def hold(self, weapon):
        """The player has this weapon in his hands: its skills and those of the character are the ones he has now."""
        new = self.session.talents.quicken(prologue.skills([*shots(weapon), *self.own], buttons=self.own))
        maps = [(name, new.get(name, {}), self.known.get(name, {})) for name in ("SkillLite_skillData", "Slot_slotData")]
        for name, now, before in maps:
            for key in before:
                if key not in now or now[key]["skillID"] != before[key]["skillID"]:
                    self.set(name, key, value=None)
        for name, now, before in maps:
            for key in now:
                if key not in before or any(now[key].get(part) != before[key].get(part) for part in ("skillID", "rateData")):
                    self.set(name, key, value=now[key])
        self.known = new

    def number(self, name):
        """The same, at the level of the ability that it belongs to (relics.py)."""
        skill = isinstance(name, str) and combat.table("SkillLiteParamData").get(name[1:], {}).get("skillID")
        return number(name, self.session.relics.level(skill) if skill else 1)

    def spell(self, data):
        """An effect of the player begins."""
        if KEY_SPELL in data and KEY_ID in data:
            number, skill = data[KEY_ID], info(self.skills.get(data.get(KEY_PARENT)))
            if skill.get("FireType") == 0:  # the ray of a trace rifle has one, too, but it is a shot
                return
            self.spells[number], self.skills[number] = data[KEY_SPELL], self.skills.get(data.get(KEY_PARENT))
            for known in self.spells, self.skills:
                known.pop(number - 1000, None)  # long gone

    def hit(self, effect, enemy, hit):
        """An enemy was hit. How much of the weapon's damage that costs him: all of it if it was a shot, nothing if it was an
        effect of an ability, because those have their own numbers."""
        spell, skill, now = self.spells.get(effect), info(self.skills.get(effect)), time.monotonic()
        self.session.perks.heavy = skill.get("clsName") == "SkillSword" and skill["FireType"] == HEAVY
        if skill.get("mutatedShieldTag"):
            self.session.mutated.strike(enemy, self.skills[effect])
            return 0.0
        if self.skills.get(effect) in surprises.BLOWS:
            self.session.damage(enemy, hit, surprises.BLOW * surprises.BLOWS[self.skills[effect]], how=self.skills[effect])
            return 0.0
        if spell is None:
            return 1.0
        if skill.get("clsName") == "SkillSword":
            return self.blow if skill["FireType"] == HEAVY else 1.0
        cost = self.number(HURTS.get(spell)) or prologue.FIST_DAMAGE
        if spell in GROWS:
            more, most, seconds = map(self.number, GROWS[spell])
            row, last = self.blows.get(enemy, (0, 0.0))
            row = row + 1 if now - last < seconds else 0
            self.blows[enemy] = row, now
            cost *= 1 + min(row * more, most)
        stronger = self.session.combat.skilled(self.place(self.skills.get(effect)))
        stronger *= self.session.traits.skill(enemy, self.skills.get(effect), spell)
        if spell in HURTS:
            self.session.damage(enemy, hit, cost * stronger, how=self.skills.get(effect))
        self.session.traits.landed(enemy, self.skills.get(effect), cost * (spell in HURTS))
        if spell in AGAIN and self.session.monsters.get(enemy, 0) <= 0:
            self.charge(info(AGAIN[spell]), info(AGAIN[spell])["maxEnergy"])
        if spell in BURNS:
            cost, seconds = map(self.number, BURNS[spell])
            self.burn(enemy, cost * stronger, self.session.talents.burning(spell, seconds), self.skills.get(effect))
        return 0.0

    def burn(self, enemy, cost, seconds, skill):
        now = time.time()
        self.fires[enemy] = [time.monotonic() + seconds, time.monotonic() + 1, cost, skill]
        self.session.set_attr(enemy, ["BuffLite_syncBuffData", FIRE], {
            "cid": FIRE, "buffID": FIRE, "buffLevel": 1, "stackNum": 1, "casterID": self.session.avatar_id.decode()})
        self.session.set_attr(enemy, ["BuffLite_detailBuffData", FIRE], {
            "cid": FIRE, "maxStackNum": 1, "startTime": now, "endTime": now + seconds, "duration": seconds, "effectInterval": 1.0,
            "targetID": enemy.decode()})

    def charge(self, conf, energy):
        """The energy of a skill. From here on the client counts by itself (see prologue.skills)."""
        self.charged[conf["FireType"]] = float(energy), time.monotonic()
        self.set("Slot_slotData", conf["FireType"], "curEnergy", value=float(energy))
        self.set("Slot_slotData", conf["FireType"], "refreshTime", value=time.time())
        self.session.entity_call("Slot.UpdateSlot", [conf["FireType"]], True, eid=self.session.avatar_id)

    def refund(self, skill, share):
        """An ability gets a share of its energy back. What it has by now is what the client has counted since its last use."""
        conf = info(skill)
        slot = self.known.get("Slot_slotData", {}).get(conf.get("FireType"))
        if share and slot and conf["FireType"] in self.charged:  # without a use it is full
            energy, since = self.charged[conf["FireType"]]
            energy += slot["rateData"]["base"]["rate"] * (time.monotonic() - since) + share * slot["maxEnergy"]
            self.charge(conf, min(slot["maxEnergy"], energy))

    def prolong(self, share):
        """The Super that he is in gets a share of its energy back."""
        if share and self.form and not self.leaving:
            now, lasts, full = time.monotonic(), self.form["keepEnergy"], float(self.form["maxEnergy"])
            self.until = min(now + lasts, self.until + share * lasts)
            self.set("Slot_slotData", SUPER_ENERGY, "curEnergy", value=max(0.0, full * (self.until - now) / lasts))
            self.set("Slot_slotData", SUPER_ENERGY, "refreshTime", value=time.time())
            self.session.entity_call("Slot.UpdateSlot", [SUPER_ENERGY], True, eid=self.session.avatar_id)

    def place(self, skill):
        """Which of the character's skills this is (ReliquaryData): activeSkill_3 is his way to hit, superAbility the Super."""
        character = combat.table("ReliquaryData").get(self.session.characters.role[1:], {})
        for name in ("activeSkill_3", "activeSkill_1", "activeSkill_2", "superAbility"):
            skills = character.get(name) or []
            if skill in map(int, skills if isinstance(skills, list) else [skills]):
                return name
        return "superAbility" if self.form and skill in self.form["ReplaceSkills"] else None

    def cast(self, skill, effect):
        """The player uses a skill."""
        conf = info(skill)
        if not self.form and self.place(skill) == "superAbility":
            self.session.bounties.super = 0
            if self.session.trove.data:
                self.session.research.happened("SkillUse", fireType=3)
        self.skills[effect] = skill
        self.skills.pop(effect - 1000, None)
        if not self.form:  # the attacks in a Super are not another one
            self.session.nine.gifts.cast(self.place(skill))
            self.session.enchant.cast(self.place(skill))
            self.session.feats.cast(self.place(skill))
        if not self.form or self.place(skill) in ("activeSkill_1", "activeSkill_2"):
            self.session.traits.cast(skill, self.place(skill))
        if conf.get("useEnergy"):
            self.charge(conf, conf["maxEnergy"] - conf["useEnergy"])
        if conf.get("clsName") == "SkillSword" and conf["FireType"] == HEAVY:
            self.swing()
        self.session.combat.heal(self.number(HEALS.get(skill)))
        self.session.mutated.cast(skill)
        if mutated.tag(skill):
            self.session.emanare.cast()
        if form(skill) and not self.form:
            self.enter(form(skill))

    def swing(self):
        """A heavy blow with a sword. It takes all the energy of the sword (the bar under the crosshair, which is that of the
        parry); if that was full, it hurts much more."""
        parry, now = info(self.known["Slot_slotData"][PARRY]["skillID"]), time.monotonic()
        full = now - self.swung > number(parry["cd"])
        arm, _ = combat.weapon(self.session.ammo[self.session.slot][1])
        self.swung, self.blow = now, arm.get("maxChargedDamageRatioPVE" if full else "maxNonChargedDamageRatioPVE", 1.0)
        self.session.perks.swing(full)
        self.charge(parry, 0.0)

    @property
    def guard(self):
        """How much of a hit gets through to the player."""
        return SUPER_GUARD if self.form else 1.0

    def enter(self, new):
        """The Super begins. A button shows the last skill it was given, so the fire button now has its attack."""
        self.form, self.until = new, time.monotonic() + new["keepEnergy"]
        full = float(new["maxEnergy"])
        self.set("Slot_slotData", SUPER_ENERGY, value={
            "fireType": SUPER_ENERGY, "skillID": 0, "curEnergy": full, "maxEnergy": full, "useEnergy": 0.0,
            "rateData": {"base": {"rate": -full / new["keepEnergy"], "endTime": -1.0}}, "refreshTime": time.time(),
            "disable": False, "forbid": False, "stopRecover": False})
        attacks = prologue.skills(new["ReplaceSkills"])
        for skill in new["ReplaceSkills"]:
            self.set("SkillLite_skillData", skill, value=attacks["SkillLite_skillData"][skill])
            self.set("Slot_slotData", info(skill)["FireType"], value=attacks["Slot_slotData"][info(skill)["FireType"]])
        self.session.set_props(self.session.avatar_id, {"SuperAbility_transformID": new["TransformID"]})

    def tick(self, now):
        """Ten times a second."""
        for enemy, (until, again, cost, skill) in list(self.fires.items()):
            if self.session.monsters.get(enemy, 0) <= 0:  # the client puts out the fires of the dead
                del self.fires[enemy]
            elif now >= again:
                self.fires[enemy][1] += 1
                x, y, z = self.session.places[enemy]
                self.session.damage(enemy, {prologue.KEY_HIT_POS: [x, y + 1.0, z]}, cost, how=skill)
                if again >= until and self.fires.pop(enemy):
                    self.session.set_attr(enemy, ["BuffLite_syncBuffData", FIRE], None)
                    self.session.set_attr(enemy, ["BuffLite_detailBuffData", FIRE], None)
        if self.form and now > self.until + EXIT_AFTER:
            self.leave()
        elif self.form and now > self.until and not self.leaving:
            self.leaving = True
            self.session.set_props(self.session.avatar_id, {"SuperAbility_preExiting": True})

    def leave(self):
        """The Super is over: the client has said so, or did not answer."""
        if self.form:
            old, self.form, self.leaving = self.form, None, False
            self.blows.clear()
            self.session.entity_call("SuperAbility.ExitTransformServer", old["TransformID"], eid=self.session.avatar_id)
            self.session.set_props(self.session.avatar_id, {"SuperAbility_preExiting": False, "SuperAbility_transformID": 0})
            for skill in old["ReplaceSkills"]:
                self.set("SkillLite_skillData", skill, value=None)
                self.set("Slot_slotData", info(skill)["FireType"], value=None)
            self.set("Slot_slotData", SUPER_ENERGY, value=None)
