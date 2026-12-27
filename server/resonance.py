"""Exotic Resonance (Modify > Exotic Resonance, docs/upgrades.md): three slots of an exotic weapon, each with a tier from 1 to 3, an attribute that
belongs to the weapon and up to four that are rolled. All weapons of the same kind share them.

Tables of the client: WeaponExoticResonanceData (which attribute or talent belongs to a weapon), WeaponExoticStarLevelData (what a tier costs, and
between which shares of its full value an attribute is rolled), WeaponExoticFixStarValue (the share of the one that belongs to the weapon),
WeaponExoticAffixPoolData (the attributes and their weights) and WeaponExoticOtherConfig (the constants below). Saved in avatar["resonance"]."""
import collections
import random

import combat
import gate
import relics
import rewards
import weaponry

HARMONIC, MASTERY, PACT = SLOTS = 1, 2, 3  # UConst.ExoticResonanceSlot
FIRST, MOST, CHANCE, PITY = 1, 4, 0.2, 10  # InitAffixCount, MaxAffixCount, AddAffixChance, PityThreshold
LEVEL = 90  # unlockWeaponLevel, for the second slot
TIERS = 3  # StarLevelCap
WASH, ANCHOR, ANCHORS = "weapon_resonance_wash_slot", 4550006, (0, 1, 3, 6)  # WashTokenSlot01CostID, AnchorItemID, AnchorCost: to keep so many
TALENT = 2500  # talentPerkScore
RESONANCE, ROLLED = "WeaponExoticResonance_exoticResonance", "WeaponExoticResonance_exoticWashTmp"
# Attributes that only swords have (guard, reach, speed, heavy attack); others that suit them, too (handling, draw time, damage against some
# enemies, direct hits); and those of explosions. UConst.GunType
BLADE, ANY, EXPLOSIVE = {209, 211, 219, 220, 2197}, {205, 2111, 2002, 1111, 1113, 1439, 1440, 1410}, {212, 2172, 1409}
SWORD, LAUNCHERS = 12, (13, 14, 15)
NAMES = {1433: weaponry.FAR, 1434: weaponry.CLOSE}  # the texts say this here, and for mods the opposite (weaponry.py)


def weapon_row(weapon):
    return combat.table("WeaponExoticResonanceData").get(weapon, {})


def tier(slot, level):
    return combat.table("WeaponExoticStarLevelData").get(str(slot), {}).get(str(level), {})


def fixed(weapon, slot, level):
    """The attribute that belongs to a weapon; in the third slot it is its talent."""
    row = weapon_row(weapon)
    if slot == PACT:
        return {"affixId": 0, "value": 0.0}
    affix = row["FixedAffixResonanceId" if slot == HARMONIC else "FixedAffixMasteryId"]
    share = combat.table("WeaponExoticFixStarValue").get(str(row.get("WeaponType", 1)), {}).get(f"FixedAffixValue{slot}", {}).get(str(level), 0.0)
    return {"affixId": affix, "value": round(share * combat.table("WeaponExoticAffixPoolData").get(str(affix), {}).get("eachValue", 0.0), 4)}


def fits(affix, weapon):
    """Whether an attribute makes sense for a weapon. The tables do not say it; this choice is ours."""
    gun, attribute = combat.table("WeaponData").get(weapon, {}).get("gunType"), affix["attrID"]
    if gun == SWORD:
        return attribute in BLADE or attribute in ANY
    return attribute not in BLADE and (attribute not in EXPLOSIVE or gun in LAUNCHERS)


def roll(weapon, slot, level, number, taken=()):
    """So many attributes, each of them once."""
    pool = {int(affix): row for affix, row in combat.table("WeaponExoticAffixPoolData").items()
            if slot in row.get("SlotType", ()) and row["weight"] and int(affix) not in taken and fits(row, weapon)}
    found, row = [], tier(slot, level)
    while pool and len(found) < number:
        affix = random.choices([*pool], [row["weight"] for row in pool.values()])[0]
        share = random.uniform(row.get("ValueRangeMin", 1.0), row.get("ValueRangeMax", 1.0))
        found.append({"affixId": affix, "value": round(pool.pop(affix)["eachValue"] * share, 4)})
    return found


class Resonance:
    """That of a session's player."""
    def __init__(self, session):
        self.session = session
        self.known = {}  # {property: the weapons that the client has in it}

    @property
    def state(self):
        """slots: {weapon: {slot, as text: {isUnlocked, starLevel, fixedAffix, randomAffixList}}}; wash: {weapon: {slot: what has been rolled, but not
        taken yet}}; tries: {weapon: {slot: how many rolls since the last one that brought one more}}"""
        return self.session.avatar.setdefault("resonance", {"slots": {}, "wash": {}, "tries": {}})

    def slot(self, weapon, slot):
        return self.state["slots"].get(weapon, {}).get(str(slot))

    def props(self):
        """For the login."""
        return {"WeaponExoticResonance_exoticResonance": {weapon: rewards.numbers(slots) for weapon, slots in self.state["slots"].items()},
                "WeaponExoticResonance_exoticWashTmp": {weapon: {int(slot): {"randomAffixList": rolled} for slot, rolled in slots.items()}
                                                        for weapon, slots in self.state["wash"].items()}}

    def tell(self, name, weapon, slot, value):
        """The listeners of the page run when a slot changes, not when a weapon comes with all of its slots."""
        if weapon not in self.known.setdefault(name, {*(self.state["slots" if name == RESONANCE else "wash"])} - {weapon}):
            self.session.set_attr(self.session.avatar_id, [name, weapon], {}, gate.PROP_AMAP)
            self.known[name].add(weapon)
        self.session.set_attr(self.session.avatar_id, [name, weapon, slot], value, gate.PROP_AMAP)

    def unlock(self, weapon, slot):
        if not weapon_row(weapon) or slot not in SLOTS or self.slot(weapon, slot):
            return
        if slot == MASTERY and max((one["level"] for one in self.session.weapons.values() if one["weaponID"] == weapon), default=0) < LEVEL:
            return
        if self.session.rewards.spend(relics.price(tier(slot, 1)["UpgradeMaterialCostId"])):
            self.keep(weapon, slot, {"isUnlocked": True, "starLevel": 1, "fixedAffix": fixed(weapon, slot, 1),
                                     "randomAffixList": roll(weapon, slot, 1, FIRST)})

    def upgrade(self, weapon, slot):
        """The next tier. What has been rolled stays as it is; only the next rolls can be better."""
        one = self.slot(weapon, slot)
        if one and one["starLevel"] < TIERS and self.session.rewards.spend(relics.price(tier(slot, one["starLevel"] + 1)["UpgradeMaterialCostId"])):
            self.keep(weapon, slot, {**one, "starLevel": one["starLevel"] + 1, "fixedAffix": fixed(weapon, slot, one["starLevel"] + 1)})
            path = [RESONANCE, weapon, slot, "starLevel"]  # the page looks again when this number changes on its own
            self.session.set_attr(self.session.avatar_id, path, one["starLevel"] + 1, gate.PROP_INT)

    def wash(self, weapon, slot, locked):
        """New attributes instead of those that he has not locked, and now and then one more."""
        one = self.slot(weapon, slot)
        if not one:
            return
        have = one["randomAffixList"]
        locked = {index for index in locked if index < len(have)}
        if len(locked) == MOST:
            return
        if not self.session.rewards.spend(relics.price(WASH + str(slot)) + collections.Counter({ANCHOR: ANCHORS[len(locked)]})):
            return
        tries = self.state["tries"].setdefault(weapon, {})
        tries[str(slot)] = tries.get(str(slot), 0) + 1
        more = len(have) < MOST and (random.random() < CHANCE or tries[str(slot)] >= PITY)
        if more:
            tries[str(slot)] = 0
        new = iter(roll(weapon, slot, one["starLevel"], len(have) - len(locked) + more, {have[index]["affixId"] for index in locked}))
        rolled = [have[index] if index in locked else next(new, None) for index in range(len(have) + more)]
        self.state["wash"].setdefault(weapon, {})[str(slot)] = rolled = [*filter(None, rolled)]
        gate.DB.save()
        self.tell(ROLLED, weapon, slot, {"randomAffixList": rolled})
        self.session.season.happened("ExoticResonanceWash", slotType=slot)

    def take(self, weapon, slot):
        """He wants what has been rolled."""
        if rolled := self.state["wash"].get(weapon, {}).pop(str(slot), None):
            self.keep(weapon, slot, {**self.slot(weapon, slot), "randomAffixList": rolled})
            self.session.empty_list(self.session.avatar_id, ROLLED, weapon, slot, "randomAffixList")  # its listener waits for this

    def keep(self, weapon, slot, one):
        self.state["slots"].setdefault(weapon, {})[str(slot)] = one
        gate.DB.save()
        self.tell(RESONANCE, weapon, slot, one)
        self.session.log(f"resonance: {weapon} slot {slot}: {one}")
        self.session.relics.measure()
        self.session.season.check()

    # ---- what it brings ----
    def changes(self, weapon):
        """{attribute: how much} of all the slots of a weapon"""
        total = collections.Counter()
        for one in self.state["slots"].get(weapon, {}).values():
            for affix in (one["fixedAffix"], *one["randomAffixList"]):
                attribute = combat.table("WeaponExoticAffixPoolData").get(str(affix["affixId"]), {}).get("attrID")
                total[NAMES.get(attribute, attribute)] += affix["value"]
        return total

    def power(self, weapon):
        """What the slots add to the Power of a weapon (ScoreUtils.GetExoticResonanceScore)."""
        slots, row, found = self.state["slots"].get(weapon["weaponID"], {}), weapon_row(weapon["weaponID"]), 0.0
        for one in slots.values():
            for affix in (one["fixedAffix"], *one["randomAffixList"]):
                data = combat.table("WeaponExoticAffixPoolData").get(str(affix["affixId"]), {})
                found += affix["value"] / data.get("eachValue", 1.0) * data.get("LightFactor", 0)
        if str(PACT) in slots and row.get("TalentId") in weapon.get("perkList", ()):
            found += TALENT * row.get("TalentStartCof", {}).get(str(slots[str(PACT)]["starLevel"]), 0.0)
        return int(round(found, 4))

    def tiers(self, slot, level):
        """How many weapons have this slot at that tier, for the quests of the season."""
        return sum(slots.get(str(slot), {}).get("starLevel", 0) >= level for slots in self.state["slots"].values())


class Handlers:
    """The client's calls about the page, for GateSession."""
    def cs_WeaponExoticResonance__UnlockExoticSlot(self, eid, weapon, slot, *rest):
        self.resonance.unlock(weapon, slot)

    def cs_WeaponExoticResonance__UpgradeExoticStar(self, eid, weapon, slot, *rest):
        self.resonance.upgrade(weapon, slot)

    def cs_WeaponExoticResonance__WashExoticAffix(self, eid, weapon, slot, locked=(), *rest):
        self.resonance.wash(weapon, slot, locked)

    def cs_WeaponExoticResonance__ApplyExoticWash(self, eid, weapon, slot, *rest):
        self.resonance.take(weapon, slot)
