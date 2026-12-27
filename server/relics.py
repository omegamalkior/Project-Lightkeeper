"""How a character gets stronger: Relic Abilities, the Talent Tree and Ascend, pages of the Characters screen, and his Power
(docs/upgrades.md).

The client shows what a step costs and what it brings, and asks for it. The server looks whether the player can have it,
takes the price and notes it in Role_roleData: a level for each place (levelData), and primeLevel for Ascend. What the
levels mean in a fight is in abilities.py.
Tables: RoleData (the prices of a character's steps, by name) and CostData (what is behind the names), ReliquaryData (which
ability is at which place), RoleTeamLevelData (how far a team level lets an ability grow), TalentUnlockData,
RolePrimeLevelData and RoleFragmentData; for the Power RelicScoreData, TalentScoreData, WeaponLevelAttr, PerkItemData and
WeaponStarAcquisitionData."""
import collections

import characters
import combat
import gate
import rewards

PAGES = 1001, 1009, 2009, 2011, 2014, 2042  # FunOpenData, for the Characters screen (CharacterUtil.FUNC_OPEN_DICT): Overview,
# the Talent Tree, Artifacts, Relic Abilities, the levels of weapons, the Power. The live server opened them one by one
# The places (UConst.ReliquarySlotIDConf), and the field of ReliquaryData that says what is there
SUPER, FIRST, SECOND, AWOKEN, PASSIVE = 1, 21, 22, 25, 31
MASTERY = {41 + n: f"passive2_{n + 1}" for n in range(5)}  # Weapon Mastery: a place for each of its five steps
TRAITS = {51 + n: f"speciality_{n + 1}" for n in range(3)}
TALENTS = {61 + n: f"talent_{n + 1}" for n in range(6)}
HALO = {71 + n: f"halo_{n}" for n in range(7)}  # what comes after the sixth talent. Few characters have it
FIELDS = {SUPER: "superAbility", FIRST: "activeSkill_1", SECOND: "activeSkill_2", 23: "activeSkill_3", 24: "activeSkill_4",
          AWOKEN: "awokeSkill", PASSIVE: "passiveSkill", **MASTERY, **TRAITS, **TALENTS, **HALO}
GROWING = SUPER, FIRST, SECOND  # these have levels; the others are there or not
AT_FIRST = {*GROWING, 23, 24, PASSIVE}  # what everybody has, as in the recording of a new player
MOST, LAST_LEVELS, FOR_LAST = 18, 17, 80  # ConstData.CHARACTER_SKLV_LIMIT; 17 and 18 only from team level 80 on (ReliquaryUtil.ROLE_SKILL_COND)
# What the steps need besides their price: a team level, or the Power that the character once had, a little less for a
# legendary one (ReliquaryUtil.TRAIT_UNLOCK_COND, WEAPON_MASTERY_UNLOCK_COND)
TRAIT_LEVELS = 15, 46, 71
MASTERY_POWER, LESS, MASTERY_LEVELS = (19910, 27530, 33300), 500, (66, 80)
RESETS = 22  # from this chapter of the Handbook on, nobody can take his steps back (condition 85001)
# What the perks of a weapon count for its Power, by their rarity (ConstData.WEAPON_PERK_BASE_SCORE, WEAPON_FEATURE_PERK_BASE_SCORE),
# and a level of one (WEAPON_PERK_ENHANCE_SCORE). Only traits count (PerkItemData.perkType)
PERKS, FEATURES, PERK_LEVEL, TRAIT = {3: 300, 4: 350, 5: 800, 6: 1600}, {3: 100, 4: 130, 5: 500, 6: 500}, 40, 2


def abilities(role, place):
    """What a character has at this place. The first is the one on the button, the others take its place now and then."""
    found = combat.table("ReliquaryData").get(role[1:], {}).get(FIELDS[place]) or []
    return [str(skill) for skill in (found if isinstance(found, list) else [found])]


def place_of(role, skill):
    return next((place for place in FIELDS if str(skill) in abilities(role, place)), None)


def mythic(role):
    """Characters are mythic (UConst.RoleRarity 0) or legendary."""
    return combat.table("RoleData").get(role, {}).get("rarity") == 0


def price(*names):
    """What these steps cost together: {item: how many}."""
    cost = collections.Counter()
    for name in names:
        data = combat.table("CostData").get(name, {})
        cost.update({thing["currency"]: thing["currencyNum"] for thing in data.get("currencyConsume", ())})
        cost.update({thing["resource"]: thing["resourceNum"] for thing in data.get("resourceConsume", ())})
    return cost


def growth(role, low, high):
    """What it costs to bring an ability from one level to another."""
    steps = combat.table("RoleData").get(role, {}).get("skillLvUpCosts", [])
    return price(*(step["skillLvUpCost"] for step in steps[low - 1:high - 1]))


def crystal(role):
    """The item that is this character's Light Crystal."""
    return combat.table("RoleData").get(role, {}).get("constellationItem", 0)


def talent_price(role, number):
    return combat.table("TalentUnlockData").get(str(number + 1), {}).get("legendUnlockCost" if mythic(role) else "mysticUnlockCost", 1)


def weapon_power(weapon):
    """What a weapon counts (ScoreUtils.CalWeaponBaseAndEnhanceScore)."""
    quality = str(rewards.entry("ItemData", rewards.item_of("weapons", weapon)).get("quality"))
    perks = [combat.table("PerkItemData").get(perk, {}) for perk in weapon["perkList"]]
    star = combat.table("WeaponStarAcquisitionData").get(quality, {}).get(str(weapon["enhanceLevel"]), {})
    return (combat.table("WeaponLevelAttr").get(quality, {}).get(str(weapon["level"]), {}).get("score", 0)
            + FEATURES.get(combat.table("PerkItemData").get(weapon["masterWorkPerk"], {}).get("rarity"), 0)
            + sum(PERKS.get(perk.get("rarity"), 0) for perk in perks if perk.get("perkType") == TRAIT) + PERK_LEVEL * sum(weapon["perkLevel"])
            + star.get("enhanceScore" if weapon["level"] <= 80 else "seasonEnhanceScore", 0))


class Relics:
    """Those of a session's characters. Saved in avatar["roles"], where tools/character.py puts those of a recording too."""
    def __init__(self, session):
        self.session = session
        self.levels = {}  # role -> {place: level}

    @property
    def team_level(self):
        return self.session.avatar.get("teamLevel", 1)

    def saved(self, role):
        return self.session.avatar.setdefault("roles", {}).setdefault(role, {})

    def level(self, skill):
        """The level of an ability that the player has now; 1 for all that has none."""
        role = self.session.characters.role
        place = place_of(role, skill)
        return max(1, self.levels.get(role, {}).get(FIRST if place == AWOKEN else place, 1))  # UConst.ReliquaryAwokeSkillFollowSID

    def number(self, role, places):
        """How many of these places are unlocked."""
        return sum(self.levels[role][place] > 0 for place in places)

    # ---- what the client knows ----
    def props(self, props):
        """For the login: fills in Role_roleData, and gives the other properties."""
        for role, data in props["Role_roleData"].items():
            relic = data.setdefault("reliquaryData", {})
            self.levels[role] = relic["levelData"] = {**{place: int(place in AT_FIRST) for place in FIELDS}, **relic.get("levelData", {})}
            relic.setdefault("skillConf", {})
            data.setdefault("artifactDict", {})
            relic["reliquaryID"] = int(role[1:])
        self.measure(tell=False)
        for role, data in props["Role_roleData"].items():
            data["maxScore"] = self.saved(role).get("maxScore", 0)  # 0 without the tables
        return {"Role_starRoleList": list(self.session.avatar.get("stars", [])),
                "Reliquary_nowReliquaryDataDict": {"skillActiveLevelData": self.active(self.session.characters.role)},
                "Reliquary_specialityItemDict": {role: self.crystals(role) for role in characters.everybody() if self.crystals(role)}}

    def active(self, role):
        """The levels as they count in a fight: {ability: level}."""
        return {skill: level for place, level in self.levels.get(role, {}).items() if place in FIELDS for skill in abilities(role, place)}

    def become(self, role):
        """The player is this character from now on."""
        self.session.set_attr(self.session.avatar_id, ["Reliquary_nowReliquaryDataDict", "skillActiveLevelData"], self.active(role))

    def set(self, role, levels):
        """{place: level}"""
        session, me = self.session, self.session.avatar_id
        for place, level in levels.items():
            self.levels[role][place] = level
            self.saved(role).setdefault("reliquaryData", {}).setdefault("levelData", {})[str(place)] = level
            session.set_attr(me, ["Role_roleData", role, "reliquaryData", "levelData", place], level)
            for skill in abilities(role, place) if role == session.characters.role else ():
                session.set_attr(me, ["Reliquary_nowReliquaryDataDict", "skillActiveLevelData", skill], level)
        self.measure(role)

    def answer(self, call, *args):
        """The page shows that it is done."""
        gate.DB.save()
        self.session.entity_call("Role." + call, *args, eid=self.session.avatar_id)
        self.session.handbook.check()

    # ---- a step further ----
    def grow(self, role, skill, target):
        """An ability or the Super, up to this level (0: one more)."""
        place = place_of(role, skill) if role in self.levels else None
        if place not in GROWING:
            return
        level = self.levels[role][place]
        target = target or level + 1
        limit = min(combat.table("RoleTeamLevelData").get(str(self.team_level), {}).get("skillLevel", 1),
                    MOST if self.team_level >= FOR_LAST else LAST_LEVELS - 1)
        if level < target <= limit and self.pay(growth(role, level, target)):
            self.set(role, {place: target})
            self.answer("RoleSkillUp", role, skill, target)

    def pay(self, cost):
        """Nothing is free: without a price there is a table missing."""
        return bool(cost) and self.session.rewards.spend(cost, make=True)

    def buy(self, role, places, number, name):
        """One of these places, for a price that RoleData has under a name."""
        if not self.pay(price(combat.table("RoleData").get(role, {}).get(name))):
            return False
        self.set(role, {[*places][number]: 1})
        return True

    def master(self, role, step):
        """Weapon Mastery, one step after the other."""
        if role not in self.levels or step not in range(len(MASTERY)) or step != self.number(role, MASTERY):
            return
        if step < len(MASTERY_POWER):
            ready = self.saved(role).get("maxScore", 0) >= MASTERY_POWER[step] - (0 if mythic(role) else LESS)
        else:
            ready = self.team_level >= MASTERY_LEVELS[step - len(MASTERY_POWER)]
        if ready and self.buy(role, MASTERY, step, f"weaponMasteryUpCost{step + 1}"):
            self.answer("RolePassiveSkill2Unlock", role, step)

    def trait(self, role, number):
        if role in self.levels and number in range(len(TRAITS)) and not self.levels[role][[*TRAITS][number]] and (
                self.team_level >= TRAIT_LEVELS[number]) and self.buy(role, TRAITS, number, f"traitUnlockCost{number + 1}"):
            self.answer("RoleSpecialityUnlock", role, number)

    def talent(self, role, number):
        """A talent, for Light Crystals of this character: again one after the other."""
        if role not in self.levels or number not in range(len(TALENTS)) or number != self.number(role, TALENTS):
            return
        if self.session.rewards.spend({crystal(role): talent_price(role, number)}):
            self.set(role, {[*TALENTS][number]: 1})
            if number == len(TALENTS) - 1:
                self.halo(role, 0)
            self.answer("RoleTalentUnlock", role, number)

    def halo(self, role, number):
        """What comes after the talents. The first step is free, and comes with the sixth talent."""
        places = [place for place in HALO if abilities(role, place)]
        if role in self.levels and number in range(len(places)) and number == self.number(role, places) and (
                self.number(role, TALENTS) == len(TALENTS)) and self.session.rewards.spend({crystal(role): int(number > 0)}):
            self.set(role, {places[number]: 1})
            self.answer("RoleHaloUnlock", role, number)

    def ascend(self, role, common):
        """Ascend, for the condensate of this character. common: where that is not enough, the universal one takes its place."""
        session, kinds, level = self.session, combat.table("RoleFragmentData"), self.saved(role).get("primeLevel", 0) + 1
        left, cost = combat.table("RolePrimeLevelData").get(str(level), {}).get("fragment", 0), {}
        if role not in self.levels or not mythic(role) or not left:
            return
        own = [int(item) for item, data in kinds.items() if data.get("roleId") == role]
        for item in own + [int(item) for item, data in kinds.items() if common and "roleId" not in data]:
            cost[item] = min(left, session.avatar.get("items", {}).get(str(item), 0))
            left -= cost[item]
        if not left and session.rewards.spend(cost):
            self.saved(role)["primeLevel"] = level
            gate.DB.save()
            session.set_attr(session.avatar_id, ["Role_roleData", role, "primeLevel"], level)

    # ---- and back ----
    def reset(self, role, places, call, *args):
        """The player takes these steps back, and has all that they cost."""
        if role not in self.levels or self.session.handbook.level() >= RESETS:
            return
        levels, data, back = self.levels[role], combat.table("RoleData").get(role, {}), collections.Counter()
        for place in places:
            if place in GROWING:
                back += growth(role, 1, levels[place])
            elif levels[place]:
                name = f"traitUnlockCost{place - min(TRAITS) + 1}" if place in TRAITS else f"weaponMasteryUpCost{place - min(MASTERY) + 1}"
                back += price(data.get(name))
        if back:
            self.set(role, {place: int(place in GROWING) for place in places if levels[place] != int(place in GROWING)})
            self.answer(call, role, *args)
            self.session.rewards.give(RoleSkillLevelReset={(item, None): number for item, number in back.items()})

    # ---- Light Crystals ----
    def crystals(self, role):
        return self.session.avatar.get("items", {}).get(str(crystal(role)), 0)

    def wanted(self, role):
        """How many more of his crystals are of use."""
        levels = self.levels.get(role) or dict.fromkeys(FIELDS, 0)
        left = sum(talent_price(role, n) for n, place in enumerate(TALENTS) if not levels[place])
        return left + sum(not levels[place] for place in [*HALO][1:] if abilities(role, place)) - self.crystals(role)

    # ---- Power ----
    def power(self, role, board=True):
        """The number over a character (CharacterUtil.GetRoleScore): his team level, weapons, abilities, talents and artifacts. board: and
        Emanare."""
        session, levels, table = self.session, self.levels[role], combat.table("RelicScoreData")
        weapons = [session.weapons[uid] for uid in session.characters.equips.get(role, {}).values() if uid in session.weapons]
        column = "legendTalentRating" if mythic(role) else "mysticTalentRating"
        talents = [0, *(n + 1 for n, place in enumerate(TALENTS) if levels[place])]
        return (combat.table("RoleTeamLevelData").get(str(self.team_level), {}).get("score", 0) + sum(map(session.weaponry.power, weapons))
                + sum(table.get(str(levels[place]), {}).get("activeScore", 0) for place in GROWING)
                + table.get(str(levels[PASSIVE]), {}).get("passiveScore", 0)
                + sum(table.get("1", {}).get("specialityScore", 0) for place in TRAITS if levels[place])
                + table.get(str(self.number(role, MASTERY)), {}).get("weaponMateryScore", 0)
                + sum(combat.table("TalentScoreData").get(str(n), {}).get(column, 0) for n in talents) + session.artifacts.power(role)
                + session.enchant.power(role)
                + (session.emanare.power() if board else 0))

    def measure(self, *roles, tell=True):
        """The highest Power that these characters have had: it opens Weapon Mastery, and the Handbook asks for it."""
        for role in roles or self.levels:
            power = self.power(role)
            if power > self.saved(role).get("maxScore", 0):
                self.saved(role)["maxScore"] = power
                if tell:
                    self.session.set_attr(self.session.avatar_id, ["Role_roleData", role, "maxScore"], power)


class Handlers:
    """The client's calls on these pages, for GateSession."""
    def cs_Role__SetStarRole(self, eid, role, on, *rest):
        """The star on the Overview page: his favorites come first in the list."""
        stars = self.avatar.setdefault("stars", [])
        if on and role in self.relics.levels and role not in stars:
            self.list_append(self.avatar_id, "Role_starRoleList", role)
            stars.append(role)
        elif not on and role in stars:
            self.list_pop(self.avatar_id, "Role_starRoleList", stars.index(role))
            stars.remove(role)
        gate.DB.save()

    def cs_Dress__SetHelmetShowFlag(self, eid, role, on, *rest):
        """The character with or without the helmet, on the same page."""
        if role in self.relics.levels:
            self.relics.saved(role)["showHelmet"] = bool(on)
            gate.DB.save()
            self.set_attr(self.avatar_id, ["Role_roleData", role, "showHelmet"], bool(on))

    def cs_Reliquary__TrySkillLevelUp(self, eid, role, skill, target=0, *rest):
        self.relics.grow(role, skill, target)

    def cs_Reliquary__UnlockPassiveSkill2(self, eid, role, step, *rest):
        self.relics.master(role, step)

    def cs_Reliquary__UnlockSpecialNode(self, eid, role, number, *rest):
        self.relics.trait(role, number)

    def cs_Reliquary__UnlockTalentNode(self, eid, role, number, *rest):
        self.relics.talent(role, number)

    def cs_Reliquary__UnlockHaloNode(self, eid, role, number, *rest):
        self.relics.halo(role, number)

    def cs_RolePrime__UpgradePrime(self, eid, role, common=False, *rest):
        self.relics.ascend(role, common)

    def cs_Reliquary__ReqSkillLevelReset(self, eid, role, skill, *rest):
        if place_of(role, skill) in GROWING:
            self.relics.reset(role, [place_of(role, skill)], "RoleSkillReset", skill)

    def cs_Reliquary__ResetPassiveSkill2(self, eid, role, *rest):
        self.relics.reset(role, MASTERY, "RolePassiveSkill2Reset")

    def cs_Reliquary__ResetSpecialNode(self, eid, role, number, *rest):
        if number in range(len(TRAITS)):
            self.relics.reset(role, [[*TRAITS][number]], "RoleSpecialReset", number)

    def cs_Reliquary__RequestResetAllSkill(self, eid, role, *rest):
        self.relics.reset(role, [*GROWING, *MASTERY, *TRAITS], "RoleAllSkillReset")
