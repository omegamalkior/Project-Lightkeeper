"""Weapons get better: stars (Star Tier), gear level (infusion) and mods, on the weapon's page (docs/upgrades.md).

The client shows what a step costs and what it brings, and asks for it. The server takes the price and changes the record of the
weapon in Backpack_weaponData, or of the mod in Backpack_weaponModuleData. What the numbers mean in a fight is in combat.better and in
Weaponry.extra, and for the Power in relics.weapon_power and Weaponry.power.
Tables: WeaponStarAcquisitionData (what a star costs and brings), WeaponStarData (which gear level it needs), GunTypeData,
WeaponLevelData (how much a gear level takes, and what a weapon of it is worth), WeaponModuleData, WeaponModuleRefiningCostData, CostData."""
import collections
import math

import catalysts
import combat
import gate
import relics
import rewards

GLIMMER = 2000001
NORMAL = 80  # NORMAL_WEAPON_LEVEL: above it, stars cost and bring something else, and the gear level needs all five of them
PEELED = {"5": {GLIMMER: 0.9}, "6": {GLIMMER: 0.9}}  # ENHANCE_PEELOFF_REFUND_RATIO: by quality, how much of the Glimmer comes back
CORE, ABOVE = "weaponInfusionExp", 4502102  # what else than weapons raises the gear level; and the one that is for levels above 80
PRICE = 0.8  # WEAPON_INFUSION_GLIMMER_RATIO: Glimmer for each point
# What the mods change (AttributeData), as far as the server counts it: the damage of every hit, of one on the body, of a precise one
# and of an explosion; against common enemies and elites, and against all that are stronger; and from up to 15 metres, up to 30, and
# from farther away. (The last three as the texts have it: the client's names for the first and the last are the other way round)
EVERY, BODY, PRECISE, EXPLOSION, LOW, HIGH, CLOSE, HALFWAY, FAR = 1410, 1428, 1427, 1409, 1439, 1440, 1433, 1443, 1434
ELITE = 2  # MonsterPrefab.numericTier
RACES = {"Fallen": 1113, "Cabal": 1111}  # and against these


def quality(weapon):
    return str(rewards.entry("ItemData", rewards.item_of("weapons", weapon)).get("quality"))


def role(weapon):
    """What the weapon is for, such as piercing: the place in the lists of prices (EquipUtils.GetWeaponRole)."""
    data = combat.table("WeaponData").get(weapon["weaponID"], {})
    return data.get("weaponRole") or combat.table("GunTypeData").get(str(data.get("gunType")), {}).get("weaponRole", 0)


def stars(weapon, first, last):
    """What these stars cost together: {item: how many} (CharacterWeaponTools.GetEnhanceMaterialList)."""
    names = [combat.table("WeaponStarAcquisitionData").get(quality(weapon), {}).get(str(star), {}).get("cost" if weapon["level"] <= NORMAL else "seasonCost", ())
             for star in range(first, last + 1)]
    return relics.price(*(name[role(weapon) - 1] for name in names if role(weapon) <= len(name)))


def cores(weapon):
    """Those that raise the gear level of this weapon: {item: how many points one is} (EquipUtils.GetInfusionItems)."""
    return {item: rewards.entry("ItemData", item)["clsParam"]["weaponExp"] for item, (cls, *_) in rewards.items().items()
            if cls == CORE and item != ABOVE and str(rewards.entry("ItemData", item).get("quality")) == quality(weapon)}


def gear_levels(weapon):
    """What each gear level from its own on needs and is worth: {level: data}."""
    return {int(level): data for level, data in sorted(combat.table("WeaponLevelData").get(quality(weapon), {}).items(), key=lambda pair: int(pair[0]))
            if int(level) >= weapon["level"]}


def most_stars(weapon):
    """So many are allowed at its gear level (CharacterWeaponTools.GetMaxEnhanceLevel)."""
    return max((data["level"] for data in combat.table("WeaponStarData").values() if weapon["level"] >= data["equipLevel"]), default=0)


def kind(mod):
    """What a mod is."""
    return combat.table("WeaponModuleData").get(str(mod["id"]), {})


def adept(mod):
    """A weapon can have only one of these."""
    return kind(mod).get("quality") == rewards.GOLDEN and kind(mod).get("rare")


def perks(mod):
    """What a mod does: [(data of WeaponModuleSkillData, the name of a list in it, which of its numbers this mod has)]."""
    rows = combat.table("WeaponModuleSkillData").get(str(kind(mod).get("skillID")), {}).values()
    return [(row, key, value) for row in rows for key, value in zip(("value1", "value2"), mod["skillValues"]) if key in row]


def mod_power(mod):
    """What a mod counts (ScoreUtils.GetWeaponModuleScore)."""
    return mod["refining"] * (sum(row["eachPower"][value] for row, _, value in perks(mod))
                              + sum(combat.table("WeaponModuleAttrData").get(str(attr), {}).get("power", 0) for attr in mod["attr"]))


def changes(mods):
    """What these mods change: {attribute: how much} (AttributeComponent.OnWeaponModuleChanged)."""
    total = collections.Counter()
    for mod in mods:
        for row, key, value in perks(mod):
            if key == "value1":
                total.update(dict.fromkeys(row.get("attrID", ()), row[key][value] * mod["refining"]))
        for data in (combat.table("WeaponModuleAttrData").get(str(attr), {}) for attr in mod["attr"]):
            total[data.get("attrID")] += data.get("eachValue", 0) * mod["refining"]
    return total


class Weaponry:
    """What a session's player does with his weapons."""
    def __init__(self, session):
        self.session = session

    def props(self):
        """For the login: what the client needs to know besides the weapons and mods themselves (rewards.py)."""
        return {"WeaponModule_refiningLevel": rewards.numbers(self.levels), "Backpack_weaponModuleTag": dict(self.tags)}

    def mine(self, uid):
        """The record of a weapon in his bag."""
        return self.session.weapons.get(uid) if uid in self.session.rewards.bags.get("bagWeapon", {}) else None

    def change(self, uid, **what):
        """Something about a weapon is different now. The database keeps it, also when it is one that a character began with."""
        session, weapon = self.session, self.session.weapons[uid]
        weapon.update(what)
        session.avatar.setdefault("weapons", {})[uid] = weapon
        for name, value in what.items():
            session.set_attr(session.avatar_id, ["Backpack_weaponData", uid, name], value)
        gate.DB.save()
        session.relics.measure(*(who for who, equips in session.characters.equips.items() if uid in equips.values()))
        session.handbook.check()

    def lock(self, uid, on):
        """The player does not want to lose it by accident, or he does not mind any more."""
        if self.mine(uid):
            self.change(uid, isFocus=bool(on))

    def free(self, uid):
        """Whether it may be used up: nobody wears it, and it is not locked."""
        return not any(uid in equips.values() for equips in self.session.characters.equips.values()) and not self.session.weapons[uid]["isFocus"]

    # ---- gear level ----
    def infused(self, weapon, things):
        """What these things, {uid or item: how many}, make of a weapon (EquipUtils.GetWeaponInfusionResult): its new level, the points
        towards the next one, the price with the weapons that are used up, and the points that are too many."""
        level, exp, price, team = weapon["level"], weapon["exp"], collections.Counter(), self.session.avatar.get("teamLevel", 1)
        given = {item: min(things.get(item, 0), self.session.avatar.get("items", {}).get(str(item), 0)) for item in cores(weapon)}
        # Other weapons of the same rarity, each with a higher gear level than this one has by then, the lowest first; then the cores
        guns = sorted((gun for gun in map(self.mine, things) if gun and self.free(gun["uid"]) and quality(gun) == quality(weapon)
                       and gun["level"] > level), key=lambda gun: gun["level"])
        for level, data in gear_levels(weapon).items():
            if ("exp" not in data or team < data.get("teamLevel", 0) or gate.SEASON < data.get("seasonID", 0)
                    or level >= NORMAL and (weapon["enhanceLevel"] < 5 or NORMAL < level != weapon["level"])):
                return level, 0, price, exp
            while exp < data["exp"] and guns and guns[0]["level"] > level:
                gun = guns.pop(0)
                points = next(iter(gear_levels(gun).values()))["infusionExp"]
                exp, price = exp + points, price + collections.Counter({gun["uid"]: 1, GLIMMER: int(points * PRICE)})
            for item, points in cores(weapon).items():
                number = min(math.ceil((data["exp"] - exp) / points), given[item] - price[item])
                if number > 0:
                    exp, price = exp + number * points, price + collections.Counter({item: number, GLIMMER: int(number * points * PRICE)})
            if exp < data["exp"]:
                break
            exp -= data["exp"]
        return level, exp, price, 0

    def infuse(self, uid, things):
        """The player gives other weapons, or cores, for a higher gear level."""
        weapon = self.mine(uid)
        level, exp, price, rest = self.infused(weapon, rewards.numbers(things)) if weapon else (0, 0, {}, 0)
        used = [thing for thing in price if isinstance(thing, str)]
        if price and self.session.rewards.spend({item: number for item, number in price.items() if item not in used}):
            for other in used:
                self.session.rewards.lose(rewards.WEAPON, other)
            # Up into the highest gear level of this season, and the stars begin anew (WeaponElevationUtils._GetTargetEnhanceLvAfterElevation)
            anew = level > max(NORMAL, weapon["level"]) and gate.SEASON < gear_levels(weapon)[level].get("seasonID", 0)
            self.change(uid, level=level, exp=exp, **({"enhanceLevel": 1} if anew else {}))
            self.session.rewards.tell()
            back = {(item, None): rest // points for item, points in cores(weapon).items() if rest >= points}
            if back:
                self.session.rewards.give(WeaponEquipLevelOver=collections.Counter(back))  # UConst.RoleAddSrc

    # ---- mods ----
    @property
    def mods(self):
        return self.session.avatar.setdefault("mods", {})

    def fitted(self, weapon):
        """The mods in a weapon: {slot: record}."""
        return {int(slot): self.mods[mod] for slot, mod in weapon.get("moduleDict", {}).items() if mod in self.mods}

    def power(self, weapon):
        """What a weapon counts, with its mods, its resonance and its catalyst."""
        return (relics.weapon_power(weapon) + sum(map(mod_power, self.fitted(weapon).values()))
                + self.session.resonance.power(weapon) + self.session.catalysts.power(weapon["weaponID"]))

    def extra(self, weapon, prefab_id, away, precise, explosion):
        """How much more a hit of this weapon hurts, thanks to its mods, its resonance and its catalyst. That the bonuses are added up is ours."""
        prefab = combat.table("BasePrefab/MonsterPrefab").get(prefab_id, {})
        more, rank = changes(self.fitted(weapon).values()), prefab.get("numericTier", 1)
        more.update(self.session.resonance.changes(weapon["weaponID"]))
        facts = [name for name, true in ((catalysts.PRECISE, precise), (catalysts.BLAST, explosion), (catalysts.HIGH, rank > ELITE),
                                         (catalysts.CLOSE, away <= combat.NEAR)) if true]
        attributes = (EVERY, EXPLOSION if explosion else PRECISE if precise else BODY, LOW if rank <= ELITE else HIGH,
                      CLOSE if away <= combat.NEAR else HALFWAY if away <= combat.FAR else FAR, RACES.get(prefab.get("Property", {}).get("race")))
        return sum(more[one] for one in attributes) + self.session.catalysts.extra(weapon["weaponID"], *facts)

    def fits(self, weapon, slot, mod):
        """Whether the mod belongs into this slot of this kind of weapon."""
        data, others = kind(mod), [other for place, other in self.fitted(weapon).items() if place != slot]
        gun = combat.table("WeaponData").get(weapon["weaponID"], {}).get("gunType")
        return data.get("slot") == slot and gun in data.get("weaponType", [gun]) and not (adept(mod) and any(map(adept, others)))

    def fit(self, uid, slot, mod):
        """The player puts a mod into a weapon, or takes it out ("")."""
        weapon, session = self.mine(uid), self.session
        if not weapon or mod and not (mod in self.mods and self.fits(weapon, slot, self.mods[mod])):
            return
        before = weapon["moduleDict"].pop(slot, None)
        if mod:
            weapon["moduleDict"][slot] = mod
        for other in {before, mod} & self.mods.keys():  # a mod knows the weapons that it is in
            using = self.mods[other]["usingWeapon"] = [gun for gun in self.mods[other]["usingWeapon"] if gun != uid] + [uid] * (other == mod)
            session.set_attr(session.avatar_id, ["Backpack_weaponModuleData", other, "usingWeapon"], using)
        session.set_attr(session.avatar_id, ["Backpack_weaponData", uid, "moduleDict", slot], mod or None)
        self.change(uid)
        session.entity_call("WeaponModule.WeaponEquippedModuleChanged", uid, slot, eid=session.avatar_id)

    @property
    def levels(self):
        """How far the mods of each kind are refined: {number in WeaponModuleData, as text: level}."""
        return self.session.avatar.setdefault("modLevels", {})

    def refine(self, number, level, same):
        """The player refines all his mods of one kind. The last levels also take some of these mods (same: their uids)."""
        session, data = self.session, kind({"id": number})
        mods = {uid: mod for uid, mod in self.mods.items() if mod["id"] == number}
        table = combat.table("WeaponModuleRefiningCostData").get(str(data.get("quality")), {})
        steps = [table.get(str(step), {}) for step in range(self.levels.get(str(number), 1) + 1, level + 1)]
        if not steps or not all(session.conditions.unlocked(step.get("conditionID")) for step in steps):
            return
        need = sum(step.get("sameModuleNum", 0) for step in steps)
        used = [uid for uid in dict.fromkeys(same) if uid in mods and self.unused(uid)][:need]
        price = relics.price(*(step["costExpert" if data.get("rare") else "cost"] for step in steps))
        if len(used) == need < len(mods) and session.rewards.spend(price):
            for uid in used:
                session.rewards.lose(rewards.MOD, uid)
            self.levels[str(number)] = level
            for uid in mods.keys() - {*used}:
                mods[uid]["refining"] = level
                session.set_attr(session.avatar_id, ["Backpack_weaponModuleData", uid, "refining"], level)
            session.set_attr(session.avatar_id, ["WeaponModule_refiningLevel", number], level)  # the page waits for this
            session.rewards.tell()
            gate.DB.save()
            session.relics.measure()
            session.handbook.check()

    def empty(self, uid):
        """A weapon is about to go. Its mods stay."""
        for slot in [*self.session.weapons[uid]["moduleDict"]]:
            self.fit(uid, slot, "")

    @property
    def tags(self):
        """The mods that the player has locked: {uid: tag}."""
        return self.session.avatar.setdefault("modTags", {})

    def tag(self, uid, tag=0):
        """The player has locked a mod, or not any more (0)."""
        if uid in self.mods and tag != self.tags.get(uid, 0):
            self.tags[uid] = tag
            if not tag:
                del self.tags[uid]
            gate.DB.save()
            self.session.set_attr(self.session.avatar_id, ["Backpack_weaponModuleTag", uid], tag or None)

    def unused(self, uid):
        """Whether this mod may be used up: it is in no weapon, and not locked."""
        return not self.mods[uid]["usingWeapon"] and uid not in self.tags

    # ---- stars ----
    def enhance(self, uid, star):
        weapon = self.mine(uid)
        if weapon and weapon["enhanceLevel"] < star <= most_stars(weapon):
            price = stars(weapon, weapon["enhanceLevel"] + 1, star)
            if price and self.session.rewards.spend(price, make=True):
                self.change(uid, enhanceLevel=star)

    def peel_off(self, uid):
        """The player takes all of them back, and gets what they have cost, but not all of the Glimmer (EquipUtils.GetEnhancePeelOffReturn)."""
        weapon = self.mine(uid)
        if weapon and weapon["enhanceLevel"]:
            back, share = stars(weapon, 1, weapon["enhanceLevel"]), PEELED.get(quality(weapon), {})
            self.change(uid, enhanceLevel=0)
            self.session.rewards.give(EhancePeelOff=collections.Counter(
                {(item, None): round(number * share.get(item, 1)) for item, number in back.items()}))  # spelled like this


class Handlers:
    """The client's calls on the weapon's page, for GateSession."""
    def cs_WeaponEnhance__EnhanceWeapon(self, eid, uid, materials, star, *rest):
        self.weaponry.enhance(uid, star)

    def cs_WeaponEnhance__PeelOffWeaponEnhance(self, eid, uid, *rest):
        self.weaponry.peel_off(uid)

    def cs_WeaponEnhance__InfusionWeapon(self, eid, uid, things, *rest):
        self.weaponry.infuse(uid, things)

    def cs_WeaponModule__SetWeaponModule(self, eid, uid, slot, mod, *rest):
        self.weaponry.fit(uid, slot, mod)

    def cs_WeaponModule__RefiningResult(self, eid, number, level, same=None, *rest):
        self.weaponry.refine(number, level, same or ())

    def cs_Backpack__FocusItem(self, eid, uid, on, *rest):
        self.weaponry.lock(uid, on)

    def cs_Backpack__SetWeaponModuleTag(self, eid, uid, tag, *rest):
        self.weaponry.tag(uid, int(tag))
