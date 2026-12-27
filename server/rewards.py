"""What the player owns, and the rewards that add to it.

The client has all the tables of the rewards, because it shows previews of them (runtime/tables, tools/tables.py):
- DestBoxRewardData: which reward a chest or butterfly gives (entityRewardIndex in OfflineTreasureBoxData);
- RewardDetail: the drops of a reward. dropID is an item, or a list in RewardDrop from which one is picked at a
  time; dropWeight says how many; LV is the gear level of an artifact;
- RewardControlData: how often a player can have a reward, on one day or at all;
- ItemData, ItemTypeData, ItemClassData: what an item is, and in which bag it lies;
- RoleTeamLevelData: the team XP that a level takes;
- Artifact..., WeaponModule..., PerkDropData: what artifacts, weapon mods and weapons can be like, and what an
  artifact is worth;
- CombatSceneData: what the enemies of a place leave behind (rewardDrop).

Most things are only a number: {item: how many}. Weapons, artifacts and weapon mods are records, each with an id of
its own (uid). The character in the database keeps them. The client gets them as properties, and shows what has been
added when it gets Item.OnReceiveItems."""
import asyncio
import collections
import functools
import math
import random
import time

import anomaly
import archive
import artifacts
import combat
import emanare
import enchant
import gate
import legacy
import leviathan
import playercard
import trove

BAGS = {20: "bagCurrency", 40: "bagGrowMaterial", 50: "bagConsumeItem", 80: "bagPropTask", 110: "bagSticker", 120: "bagRoleFragment"}  # UConst.BackpackStruct
WALLET = "glimmer", "primaryCurrency", "secondaryCurrency"  # UConst.ItemClass.CURRENCY_ITEM: Glimmer, Lumia Leaf, Silver
TEAM_XP = "teamLevelExp"
TRAINING = "trainingScore"  # New Light XP, for the Handbook
REPUTATION = "bountyExp"  # for the bounties
SEASON_XP = "seasonExpS4"
PASS_XP = "battlePassExp"
ROD = "fishRod"
WEAPON, ARTIFACT, MOD, GEM, STONE = 30, 70, 100, 130, 140  # bags with records: the name in the database, the property, UConst.SendItemType
RECORDS = {WEAPON: ("weapons", "Backpack_weaponData", "bagWeapon", 2),
           ARTIFACT: ("artifacts", "Backpack_artifactFragmentData", "bagArtifact", 3),
           MOD: ("mods", "Backpack_weaponModuleData", "bagModule", 7),
           GEM: ("gems", "Backpack_gemData", "bagGem", 9),  # of Emanare
           STONE: ("stones", "ReliquaryEnchantment_enchantEssenceBag", "bagEnchant", None)}  # of Relic Enchantment; shown like any other item
BAG_OTHER = 1  # UConst.SendItemType of everything else
# Engrams for weapons and artifacts of a certain gear level. In their bag they are called item_level (as in a recording), and LEVELS tells the
# client which levels came
ENGRAM, LEVELS = 90, 1002
BEFORE_SEASON = 8  # the highest reward level before those of the season
ENERGY = "Energy_Reward_"  # and what an activity costs (cost): XP and Glimmer that it gives on top (ConstData.FOCUS__EXTRA_REWARD)
# What the screen at the end of a run lists (Dungeon_rewardInfo): the names of its two parts as in a recording, and of what is in them
RUN, COST = "Strike_Normal", "Focus_reward"
LISTS = {BAG_OTHER: "itemDict", 2: "equipData", 3: "artifactData", 7: "moduleData"}
# The classes of the engrams from which one takes what one likes: in the inventory, and at Bazinet's in Haven, only weapons that one has had
CHOICE, DECRYPTION = "equipLvCrystalChoose", "equipLvCrystalDecode"
CRYSTAL = "talentItem"  # the class of the Light Crystals; the Talent Tree looks for them in a property of its own
# What the player has once: the class of the item, and the property that says since when (as in a recording)
WARDROBE = {"dressGhost": "Dress_ghostBag", "dressVehicle": "Dress_vehicleBag", "dressRelic": "Dress_reliquarySkinBag",
            "dressHelmet": "Dress_helmetBag", "dressWeapon": "Equip_acquiredWeaponSkins", "teleportEffect": "Dress_teleportEffectBag",
            "facialExpression": "Emote_emoteBag", "emoteBubble": "Emote_bubbleBag", "emoteBadge": "Emote_badgeBag"}
ORNAMENT = "dressRole"  # how a character looks: the same, but with more to it (Dress_dressBag)
# Cards for duels, other pictures for them, and their backs: the property, and the number in clsParam
DUEL = {"destinyCard": ("DestinyCard_cardData", "cardID"), "destinyCardFace": ("DestinyCard_cardFaceData", "cardFaceID"),
        "destinyCardBack": ("DestinyCard_cardBackData", "cardBackID")}
DUEL_XP = "destinyCardExp"
GATES_XP, EMBLEM = "troveExp", "troveTalent"  # Shifting Gates: XP of its Season Rank, and Research Emblems
# The classes that always have a place (fits). A card of the duels needs its number as well
_FIT_CLASSES = frozenset((*WALLET, *WARDROBE, *archive.CLASSES, *playercard.CLASSES, ORNAMENT, TEAM_XP, TRAINING, SEASON_XP, PASS_XP, ROD,
                          DUEL_XP))
_MAX_UNPACK_DEPTH = 16
COUNTS = {0: "lifeCounts", 1: "dailyCounts"}  # UConst.RewardRefreshType
LATEST = 30  # places under LATEST ACQUISITIONS in the inventory
# Bundles that the live server opened by itself ("Random Destination Weapon"). For the legendary one the game has a list
# for each place (by the first four digits of its number); for the rare one we take every rare weapon except the two
# broken ones that a new player starts with
RARE_WEAPON, LEGENDARY_WEAPON, BROKEN = 5200130, 5200131, (30001402, 31013402)
LEGENDARY = {1002: "Weapon_legend_explore_JSM", 1003: "Weapon_legend_explore_RS"}
# RewardDrop has lists with one piece of heavy ammunition, and how likely it is: from 0.1 (Battle_01) to 1. The client
# does not know which enemy has which one, so this choice is ours
HEAVY_AMMO, AMMO_DROPS = 9000003, {"Normal": "Battle_01", "Elite": "Battle_02"}
# What an artifact becomes when it is dismantled: ItemData.itemType of Artifactual Dust, the name of the reward; only the
# golden ones (UConst.ItemQuality) have their rewardID as well
DUST, DUST_REWARD, GOLDEN = 461, "Decomposition_Module_S4", 6


@functools.lru_cache(None)
def entry(table, key):
    """One entry of a table that is too big to be read for every reward."""
    return gate.game_table(table).get(str(key), {})


@functools.lru_cache(None)
def items():
    """{item: (its class, its bag, how many of it a player can have)}"""
    types, classes = gate.game_table("ItemTypeData"), gate.game_table("ItemClassData")
    result = {}
    for item, data in gate.game_table("ItemData").items():
        cls = types.get(str(data.get("itemType")), {}).get("itemClass")
        result[int(item)] = cls, classes.get(cls, {}).get("bagType"), data.get("possessItemLimit", 999999999)
    return result


@functools.lru_cache(None)
def team_levels():
    return {int(level): data for level, data in gate.game_table("RoleTeamLevelData").items()}


def reward_level(level, stage=1):
    """That of a team level: 1 to 8, and from team level 81 on those of the season's stages, 101 to 110 (RewardLevelCfg)."""
    found = [int(rank) for rank, data in gate.game_table("RewardLevelCfg").items()
             if data["teamLevel"] <= level and data.get("seasonLevel", 1) <= stage]
    row = team_levels().get(level)
    return max(found, default=row.get("rewardLevel", 1) if isinstance(row, dict) else 1)


@functools.lru_cache(None)
def cost(gameplay):
    """The Energy that an activity costs in the live game (ActivityUIHelper.GetPinnacleBonusCostByGameplayID)."""
    ways = combat.table("GameplayRewardData").get(str(gameplay), {}).values()
    return next((way["focusFactor"] for kinds in ways for way in kinds.values() if way.get("focusFactor")), 0)


def limit(reward):
    """(controlId, how often, RewardRefreshType) of a reward; None if a player can always have it."""
    for control, rewards in gate.game_table("RewardControlData").items():
        if reward in rewards:
            return int(control), rewards[reward]["limit"], rewards[reward]["refreshType"]


@functools.lru_cache(None)
def _weapons_by_item():
    found = {}
    for weapon, data in combat.table("WeaponData").items():
        if "itemID" in data:
            found.setdefault(data["itemID"], (weapon, data))
    return found


@functools.lru_cache(None)
def _artifacts_by_item():
    found = {}
    for data in gate.game_table("ArtifactModuleLaunchData").values():
        if "itemID" in data:
            found.setdefault(data["itemID"], data)
    return found


@functools.lru_cache(None)
def _artifacts_by_id():
    found = {}
    for data in gate.game_table("ArtifactModuleLaunchData").values():
        if "id" in data:
            found.setdefault(data["id"], data)
    return found


@functools.lru_cache(None)
def _mods_by_item():
    found = {}
    for data in gate.game_table("WeaponModuleData").values():
        if "itemID" in data:
            found.setdefault(data["itemID"], data)
    return found


@functools.lru_cache(None)
def _mods_by_id():
    found = {}
    for data in gate.game_table("WeaponModuleData").values():
        if "id" in data:
            found.setdefault(data["id"], data)
    return found


@functools.lru_cache(None)
def _mod_attrs_by_pool():
    pools = collections.defaultdict(list)
    for attr in gate.game_table("WeaponModuleAttrData").values():
        pools[attr["attrPoolID"]].append(attr)
    return dict(pools)


@functools.lru_cache(None)
def _rare_weapons():
    return [{"itemID": int(item)} for item, data in gate.game_table("ItemData").items()
            if data.get("itemType") in (300, 310) and data.get("quality") == 3 and int(item) not in BROKEN]


def today():
    """The number of the day. A day begins at 4:00 (SystemScheduleControlData: refreshTime 240, in minutes)."""
    return int(time.time() - 4 * 3600) // 86400


def weighted(choices, weight="weight"):
    return random.choices(choices, [choice.get(weight, 1) for choice in choices])[0]


def drops_at(reward, rank):
    """The rows of a reward for a reward level, as RewardManager chooses them."""
    def inside(drop):
        low, high = drop.get("rankRange") or (drop.get("levelS", rank), drop.get("levelE", rank))
        return "dropID" in drop and not drop.get("deprecated") and low <= rank <= high
    return [drop for drop in entry("RewardDetail", reward).values() if inside(drop)]


def roll(reward, rank, times=1.0):
    """What a reward holds this time at this reward level: {(item, gear level): how many}. times: so much of it. Some have nothing for the
    levels of the season, such as the Normal strikes: then it is what the highest one before them gives, which is ours."""
    drops, groups = [], collections.defaultdict(list)
    for drop in drops_at(reward, rank) or drops_at(reward, min(rank, BEFORE_SEASON)):
        if "Group" in drop:
            groups[drop["Group"]].append(drop)
        elif random.random() < drop.get("Rate", 1.0):
            drops.append(drop)
    drops += [weighted(group, "Weight") for group in groups.values()]
    found = collections.Counter()
    for drop in drops:
        number, gear = int(drop["dropWeight"] * times + random.random()), drop.get("LV")  # 0.15: in 15 of 100 cases
        if drop["dropID"].isdigit():
            found[int(drop["dropID"]), gear] += number
        elif picks := list(entry("RewardDrop", drop["dropID"]).values()):
            for pick in (weighted(picks) for _ in range(number)):
                found[pick["itemID"], gear] += pick["item_count"]
    return +found


def unpacked(things, rank, _seen=frozenset(), _depth=0):
    """The same things, but with what is in the bundles that the live server opens by itself (directUse)."""
    found = collections.Counter()
    for (item, gear), number in things.items():
        if type(number) is not int or number <= 0:
            continue
        data = entry("ItemData", item)
        inside = data.get("clsParam") if data.get("directUse") else None
        if isinstance(inside, dict) and "reward" in inside:
            sub = inside["reward"]
            if sub in _seen or _depth >= _MAX_UNPACK_DEPTH:
                continue
            next_seen = _seen | {sub}
            for _ in range(number):
                found += unpacked(roll(sub, rank), rank, next_seen, _depth + 1)
        elif isinstance(inside, dict) and "dropId" in inside:
            found += decrypted(item, gear, number)
        elif isinstance(inside, dict) and isinstance(inside.get("itemDict"), dict):
            for i, n in inside["itemDict"].items():
                if (type(i) is int or (isinstance(i, str) and i.isdigit())) and type(n) is int and n > 0:
                    found[int(i), None] += n * number
        else:
            found[item, gear] += number
    return found


def decrypted(item, gear, number, chosen={}, had=()):
    """What so many engrams hold: {(item, gear level): how many}. chosen: {key in RewardDrop: how many}, where the player has the choice.
    "Has a higher chance of granting an unacquired weapon": twice the chance, if he has not had it (had), is our guess."""
    picks, found = entry("RewardDrop", (entry("ItemData", item).get("clsParam") or {}).get("dropId")), collections.Counter()
    likely = [dict(pick, weight=pick["weight"] * (1 if pick["itemID"] in had else 2)) for pick in picks.values()]
    for pick, times in [(picks[key], times) for key, times in chosen.items()] or [(weighted(likely), 1) for _ in range(number)]:
        found[pick["itemID"], gear] += pick["item_count"] * times
    return found


def new_artifact(item, gear):
    """An artifact with as many attributes as its quality allows (ArtifactTools.GetAttrNumByQuality), from the ones
    of its slot. Their size depends on the gear level."""
    data = _artifacts_by_item().get(item)
    if data is None:  # such as an artifact of the player's choice
        return None
    gear = gear or 1
    sizes = [s for s in gate.game_table("ArtifactAttrIntervalRandomData").values() if s["level"] <= gear]
    if not sizes:
        return None
    pool = list(entry("ArtifactAttrPoolLaunchData", data["attrPoolID"]).values())
    size = max(sizes, key=lambda s: s["level"])
    attrs = {}
    target = min(max(0, data["quality"] - 2), len({p["attributeID"] for p in pool}))
    while len(attrs) < target:
        value = round(random.gauss(size["mid"], size["std"]))
        attrs.setdefault(weighted(pool)["attributeID"], min(max(value, size["low"]), size["high"]))
    return {"id": data["id"], "exp": 0, "level": gear, "enExp": 0, "enLevel": 0, "isNew": True, "lockFlag": False,
            "randAttr": attrs, "fixAttr": {}, "gotTime": int(time.time()), "suitID": 0}


def new_mod(item):
    """A weapon mod: a perk, whose values are indexes into the ones of WeaponModuleSkillData, and an attribute from
    each of its pools."""
    data = _mods_by_item().get(item)
    if data is None:
        return None
    perk = next(iter(entry("WeaponModuleSkillData", data["skillID"]).values()), {})
    drop_weight = perk.get("dropWeight")
    values = ([int(random.choices(*zip(*drop_weight.items()))[0]) for key in ("value1", "value2") if key in perk]
              if drop_weight else [])
    pools = _mod_attrs_by_pool()
    return {"id": data["id"], "skillNum": 1, "skillValues": values, "refining": 1,
            "attr": {weighted(pools[pool])["id"]: 1 for pool in data["attrPool"] if pools.get(pool)},
            "traitLevel": 0, "traitPerk": "", "getTime": int(time.time()), "usingWeapon": []}


def new_weapon(item, gear):
    """A weapon with random perks, one from each group of its AccPerk (PerkDropData)."""
    weapon, data = _weapons_by_item().get(item, (None, {}))
    if weapon is None:
        return None
    gear = gear if type(gear) is int and gear > 0 else 1
    groups = [entry("PerkDropData", key).get("PerkDropGroup") for key, _ in data.get("AccPerk", [])]
    perks = [weighted(group)["perkID"] for group in groups if group]
    return dict(gate.weapon_record("", weapon, int(time.time())), level=gear, perkList=perks, isNew=1)


def item_of(saved, record, *, lookup=None):
    """The number in ItemData of a weapon, an artifact, a mod, a gem or an Enchantment Stone."""
    if saved == "stones":
        return record["itemID"]
    if saved == "gems":
        return record["id"]
    if saved == "weapons":
        return combat.table("WeaponData").get(record["weaponID"], {}).get("itemID")
    if lookup is not None:
        return lookup.get(record["id"], {}).get("itemID")
    index = _artifacts_by_id() if saved == "artifacts" else _mods_by_id()
    return index.get(record["id"], {}).get("itemID")


def worth(artifact, *, modules=None, levels=None):
    """What the level and the attributes of an artifact are worth in dust (EquipUtils.GetArtifactBreakDownExp), and its
    quality."""
    if modules is not None:
        quality = modules.get(artifact["id"], {}).get("quality", 0)
    else:
        quality = _artifacts_by_id().get(artifact["id"], {}).get("quality", 0)
    level_table = gate.game_table("ArtifactLevelExpLaunchData") if levels is None else levels
    level = level_table.get(str(quality), {}).get(str(artifact["level"]), {})
    attrs = [int(points * entry("ArtifactAttrLaunchData", a).get("power", 1)) for a, points in artifact["randAttr"].items()]
    return rounded(level.get("power", 0) + sum(attrs) + int(artifacts.refund(artifact))), quality


@functools.lru_cache(None)
def dust_sizes():
    """The kinds of dust that there are, the smallest first: [(what one is worth, item)]."""
    return sorted((data["clsParam"]["exp"], int(item)) for item, data in gate.game_table("ItemData").items() if data.get("itemType") == DUST)


def rounded(exp):
    """As much as can be paid in dust."""
    return math.ceil(exp / 10) * 10


def dust(exp):
    """So much of it in the three kinds that there are: {(item, None): how many}."""
    found = collections.Counter()
    for size, item in reversed(dust_sizes()):
        found[item, None], exp = divmod(exp, size)
    return +found


@functools.lru_cache(None)
def ways(item):
    """How the client makes this material of others (ItemUtil.SmartCheckCostMachine): [(what it takes, how many come out)]. A
    chest that has it to choose from, a recipe, and something that is dismantled into it."""
    found = []
    for access in entry("ItemData", item).get("accessData2", ()):
        jump = entry("PanelJumpLogic", access.get("access")).get("Target", {})
        chest = jump.get("data") if jump.get("key") == "BackpackSwitchItemID" else None
        drops = entry("RewardDetail", (entry("ItemData", chest).get("clsParam") or {}).get("reward")).values()
        found += [({chest: 1}, int(drop["dropWeight"])) for drop in drops if drop.get("dropID") == str(item)]
    for recipe in gate.game_table("ItemComposeData").values():
        if recipe["composeItemID"] == item and "limitNum" not in recipe and "costNum1" in recipe:
            found.append(({recipe["cost1"]: recipe["costNum1"], recipe.get("costCurrency", 0): recipe.get("costCurrencyNum", 0)}, 1))
    for other, data in gate.game_table("ItemData").items():
        drops = entry("RewardDetail", data["rewardID"]).values() if data.get("itemType") == entry("ItemData", item).get("itemType") and "rewardID" in data else ()
        found += [({int(other): 1}, int(drop["dropWeight"])) for drop in drops if drop.get("dropID") == str(item)]
    return found


def make_up(had, cost):
    """What the player has (a Counter) after he has made what he lacks for this price, as far as he can."""
    have = had.copy()
    for item, number in cost.items():
        for takes, gives in ways(item) if have[item] < number else ():
            times = min(math.ceil((number - have[item]) / gives), *((have[i] - cost[i]) // n for i, n in takes.items() if n))
            if times > 0:
                have[item] += times * gives
                have.subtract({i: n * times for i, n in takes.items()})
    return have


def fits(item):
    """Whether there is a place for this item (Rewards.give)."""
    cls, bag, _ = items().get(item, (None, None, 0))
    if cls in DUEL:
        params = entry("ItemData", item).get("clsParam")
        return isinstance(params, dict) and params.get(DUEL[cls][1]) is not None
    if cls in _FIT_CLASSES or bag in BAGS or bag == ENGRAM or bag in RECORDS or item in (RARE_WEAPON, LEGENDARY_WEAPON):
        return True
    data = entry("ItemData", item)
    inside = data.get("clsParam") if data.get("directUse") else None
    return bool(data.get("weaponItemID")
                or (isinstance(inside, dict) and ("reward" in inside or "dropId" in inside or "itemDict" in inside)))


def numbers(d):
    """The database is JSON: its keys are texts."""
    return {int(k) if isinstance(k, str) and k.isdigit() else k: v for k, v in d.items()}


def bag_property(grids):
    return {"grids": grids, "sortMode": 3, "usedCapacity": len(grids)}


_MISSING = object()


def _grown(session):
    """The team level has risen: what the client shows of it, and what waits for it."""
    session.set_props(session.avatar_id, session.combat.props())
    session.highs.tell()
    session.relics.measure()
    session.handbook.check()
    session.quests.grown()


class _ClaimUpdates:
    """Collect new weapons and UI changes until a chest or ground reward has been saved. later: what may give rewards of its
    own (Season XP, a new team level). It waits until the client knows of ours, or it would get our older numbers last."""
    __slots__ = ("player", "avatar", "avatar_id", "weapons", "changes", "later")

    def __init__(self, player):
        self.player = player
        self.avatar = player.avatar
        self.avatar_id = player.avatar_id
        self.weapons = {}
        self.changes = []
        self.later = []

    def __getattr__(self, name):
        return getattr(self.player, name)

    def set_attr(self, *args):
        self.changes.append((self.player.set_attr, args))

    def set_props(self, *args):
        self.changes.append((self.player.set_props, args))

    def refresh_level(self):
        _grown(self.player)


class Rewards:
    """The belongings of a session's player."""
    def __init__(self, session):
        self.session = session
        self.bags = {}  # what the client knows to be in them: {name: {item or uid: how many}}
        self.moved = collections.defaultdict(list)  # what came or went since we last said so: {bag: [item or uid]}
        self.ground = {}  # what lies there: uid -> item
        self.archived = set()  # the weapons that the client knows he has had
        self.run = {}  # what he has got where he is, for the screen at the end: Dungeon_rewardInfo
        self.first = set()  # the weapons that the characters began with; those that are lost are noted in avatar["gone"]
        self._undo = None

    def _remember(self, mapping, key):
        # A claim needs only the entries it changes, even in a large inventory.
        if self._undo is not None:
            self._undo.append((mapping, key, mapping.get(key, _MISSING)))

    @property
    def rank(self):
        return reward_level(self.session.avatar.get("teamLevel", 1), self.session.season.state()["stage"])

    def counts(self, kind):
        """How often the player has had the rewards with a limit: {controlId: (times, the day of the last one)}."""
        return self.session.avatar.setdefault("rewardCounts", {}).setdefault(kind, {})

    def new_day(self, tell=True):
        """Forget the daily counts of another day. The client holds on to the map in its property (RewardComponent.Init),
        so we may change its entries, but not replace it."""
        counts = self.counts("dailyCounts")
        for control in [control for control, (_, day) in counts.items() if day != today()]:
            self._remember(counts, control)
            del counts[control]
            if tell:
                self.session.set_attr(self.session.avatar_id, ["Reward_dailyCounts", int(control)], None)

    def props(self, gear):
        """The properties for the login. gear: those of the weapons that every character begins with (gate.loadout)."""
        avatar = self.session.avatar
        for uid, stone in [*avatar.get("stones", {}).items()]:  # the first ones had a uid that the inventory cannot read (add_record)
            if "_" not in uid:
                stone["uid"] = f"{stone['itemID']}_{uid}"
                avatar["stones"][stone["uid"]] = avatar["stones"].pop(uid)
                avatar["latestItems"] = [stone["uid"] if thing == uid else thing for thing in avatar.get("latestItems", [])]
        weapons = {uid: weapon for uid, weapon in gear["Backpack_weaponData"].items()
                   if not {uid, weapon["weaponID"]} & {*avatar.get("gone", [])}}  # those he has dismantled
        self.first = {*weapons}
        for role, equips in avatar.get("equips", {}).items():
            if role not in gear["Role_roleData"]:
                continue
            for slot, uid in equips.items():
                if uid == "":
                    gear["Role_roleData"][role]["equips"].pop(slot, None)
                elif uid in weapons or uid in avatar.get("weapons", {}):
                    gear["Role_roleData"][role]["equips"][slot] = uid
        wallet, bags = {}, {name: {} for name in BAGS.values()}
        for item, number in numbers(avatar.get("items", {})).items():
            cls, bag, _ = items().get(item, (None, None, 0))
            if cls in WALLET:
                wallet[item] = number
            elif bag in BAGS:
                bags[BAGS[bag]][item] = number
        bags["bagCrystal"] = dict(avatar.get("engrams", {}))
        props = {"Currency_currencyData": wallet, "Backpack_latestItems": avatar.get("latestItems", []),
                 "TeamLevel_level": avatar.get("teamLevel", 1), "TeamLevel_exp": avatar.get("teamExp", 0),
                 "TeamLevel_openLevel": max(team_levels(), default=1), "Reward_rewardLevel": self.rank}
        for saved, name, bag, _ in RECORDS.values():
            records = {**(weapons if saved == "weapons" else {}), **avatar.get(saved, {})}
            props[name] = {uid: {k: numbers(v) if isinstance(v, dict) else v for k, v in record.items()}
                                         for uid, record in records.items()}
            bags[bag] = dict.fromkeys(records, 1)
        for uid, weapon in props["Backpack_weaponData"].items():
            weapon.update({name: weapon[name] or perk for name, perk in gate.weapon_record(uid, weapon["weaponID"], 0).items() if name in ("fixPerk", "masterWorkPerk")})
            if uid in avatar.get("weapons", {}):  # one record from now on: what changes in it is saved
                avatar["weapons"][uid] = weapon
        props.update({"Backpack_" + bag: bag_property(grids) for bag, grids in bags.items()})
        props.update({name: {} for name in WARDROBE.values()}, Dress_dressBag={}, DestinyCard_cardData={}, DestinyCard_cardFaceData={},
                     DestinyCard_cardBackData={0: {"new": 0}})
        raw_wardrobe = avatar.get("wardrobe", {})
        for item, since in (numbers(raw_wardrobe).items() if isinstance(raw_wardrobe, dict) else ()):
            if placed := self.place(item, since):
                name, key, value = placed
                props[name][key] = value
        self.bags = bags
        self.new_day(tell=False)
        props.update({"Reward_" + kind: {int(control): times for control, (times, _) in self.counts(kind).items()}
                      for kind in COUNTS.values()})
        return props

    def open_box(self, box):
        """The player has opened a chest or touched a butterfly (OfflineTreasureBoxData)."""
        self.save_box(box)()

    def save_box(self, box, *, save_step=False):
        """Persist a staged box collection and its reward in one save, then let the caller order notices."""
        reward = entry("DestBoxRewardData", box.get("entityRewardIndex")).get("rewardID")
        rewards = (reward,) if reward else ()
        if not (save_step or rewards):
            return lambda end_step=None: end_step() if end_step is not None else None
        claim = self._commit_claim(rewards, save_step=save_step)
        return lambda end_step=None: self._publish_claim(*claim, end_step=end_step)

    def won(self, gameplay, reward, box=None, more=()):
        """He has got the reward of an activity, from this chest: that, what its cost is worth, and proficiency of his character. The screen at
        the end lists it all. more: other rewards from the same chest."""
        session, price = self.session, cost(gameplay)
        if price:
            session.characters.practise(price)
            session.entity_call("Dungeon.GameplayAddProficiency", price, 0, eid=session.avatar_id)
        got = self.give(reward, *more, *[ENERGY + str(price)] * (price > 0), box=box)
        for name, shown in got.items():
            kinds = self.run.setdefault(COST if name.startswith(ENERGY) else RUN, {})
            for kind, things in filter(lambda one: one[1] and one[0] in LISTS, shown.items()):
                saved = next((saved for saved, _, _, number in RECORDS.values() if number == kind), None)
                new = things if saved is None else {uid: session.avatar[saved][uid].get("level", 1) for uid in things}
                kinds[LISTS[kind]] = dict(collections.Counter(kinds.get(LISTS[kind], {})) + collections.Counter(new))
        session.set_props(session.avatar_id, {"Dungeon_rewardInfo": self.run})
        session.set_props(session.avatar_id, {"Dungeon_rewardDone": 1})

    def left(self):
        """He has left the place, so the list is empty again."""
        self.run = {}
        self.session.set_props(self.session.avatar_id, {"Dungeon_rewardInfo": {}, "Dungeon_rewardDone": 0})

    def give(self, *rewards, show=True, times=1.0, box=None, **more):
        """Roll these rewards, keep what they hold and show it. more: {reward: what it holds as well}. times: see roll. box: the chest that it
        comes from. Returns what he has got, as the client is told: {reward: {UConst.SendItemType: the things}}."""
        # Others count on it that this saves (commander.py)
        return self._publish_claim(*self._commit_claim(rewards, more=more, times=times, save_step=True), show=show, box=box)

    def _collect(self, rewards, more, times=1.0):
        session, avatar, got = self.session, self.session.avatar, {}
        found = collections.defaultdict(collections.Counter, more)
        for reward in filter(self.allowed, rewards):
            found[reward] += roll(reward, self.rank, times)
        for reward, things in found.items():
            shown = got[reward] = collections.defaultdict(list, {BAG_OTHER: collections.Counter()})
            for (item, gear), number in unpacked(things, self.rank).items():
                if number <= 0:
                    continue
                cls, bag, most = items().get(item, (None, None, 0))
                if bag != WEAPON:  # see add_record
                    session.triumphs.received(item, number)
                if item in (RARE_WEAPON, LEGENDARY_WEAPON):
                    picks = [(WEAPON, *self.random_weapon(item)) for _ in range(number)]
                    shown[RECORDS[WEAPON][3]] += filter(None, [self.add_record(*pick) for pick in picks])
                elif weapon := entry("ItemData", item).get("weaponItemID"):  # a certain weapon, with certain perks
                    picks = [self.add_record(WEAPON, weapon, gear or 1, entry("ItemData", item).get("perk")) for _ in range(number)]
                    shown[RECORDS[WEAPON][3]] += filter(None, picks)
                elif bag == STONE:
                    shown[BAG_OTHER][item] += len([*filter(None, [self.add_record(bag, item, gear) for _ in range(number)])])
                elif bag in RECORDS:
                    level = self.gear() if bag == WEAPON and (type(gear) is not int or gear <= 0) else gear
                    shown[RECORDS[bag][3]] += filter(None, [self.add_record(bag, item, level) for _ in range(number)])
                elif cls == TEAM_XP:
                    self.team_xp(number)
                    shown[BAG_OTHER][item] += number
                elif cls == TRAINING:
                    session.handbook.learn(number)
                    shown[BAG_OTHER][item] += number
                elif cls == SEASON_XP:
                    session.later.append((session.season.learn, (number,)))  # its levels have rewards
                    shown[BAG_OTHER][item] += number
                elif cls == PASS_XP:
                    session.battlepass.learn(item, number)
                    shown[BAG_OTHER][item] += number
                elif cls == REPUTATION:
                    session.bounties.learn(number)
                    shown[BAG_OTHER][item] += number
                elif cls == DUEL_XP:
                    session.duels.learn(number)
                    shown[BAG_OTHER][item] += number
                elif cls in (GATES_XP, EMBLEM):
                    (session.research.learn if cls == GATES_XP else session.research.emblems)(number)
                    shown[BAG_OTHER][item] += number
                elif cls == ROD:
                    for _ in range(number):
                        session.fishing.add_rod(item)
                    shown[BAG_OTHER][item] += number
                elif cls in archive.CLASSES:
                    session.archive.receive(item, number)
                    shown[BAG_OTHER][item] += number
                elif cls in playercard.CLASSES:
                    session.playercard.receive(item)
                    shown[BAG_OTHER][item] += number
                elif bag == ENGRAM:
                    level = gear or self.gear()
                    self.engrams(item, level, number)
                    self.latest(item)
                    shown[BAG_OTHER][item] += number
                    levels = shown.setdefault(LEVELS, {}).setdefault(item, {})
                    levels[level] = levels.get(level, 0) + number
                elif cls in WALLET or bag in BAGS:
                    shown[BAG_OTHER][item] += self.add(cls, bag, item, number, most)
                elif cls in WARDROBE or cls in DUEL or cls == ORNAMENT:
                    raw_wardrobe = avatar.get("wardrobe")
                    key_str = str(item)
                    if isinstance(raw_wardrobe, dict) and key_str in raw_wardrobe:
                        continue
                    since = int(time.time())
                    placed = self.place(item, since)
                    if placed is None:
                        session.log(f"reward {reward}: {number} x item {item} ({cls}) left out")
                        continue
                    if not isinstance(raw_wardrobe, dict):
                        self._remember(avatar, "wardrobe")
                        raw_wardrobe = avatar["wardrobe"] = {}
                    self._remember(raw_wardrobe, key_str)
                    raw_wardrobe[key_str] = since
                    name, key, value = placed
                    session.set_attr(session.avatar_id, [name, key], value)
                    shown[BAG_OTHER][item] += 1
                else:
                    session.log(f"reward {reward}: {number} x item {item} ({cls}) left out")
        return got

    def _announce(self, got, show=True, box=None):
        if not got and not self.moved:
            return {}
        session, avatar = self.session, self.session.avatar
        session.set_props(session.avatar_id, {"Backpack_latestItems": avatar.get("latestItems", [])})
        self.tell()
        for reward in got:
            session.triumphs.rewarded(reward)
        got = {reward: {kind: dict(+things) if kind == BAG_OTHER else things for kind, things in shown.items()}
               for reward, shown in got.items()}
        if show and any(things for shown in got.values() for things in shown.values()):
            if box:
                session.entity_call("Item.OnReceiveBoxItems", box.decode(), got, eid=session.avatar_id)
            else:
                session.entity_call("Item.OnReceiveItems", got, eid=session.avatar_id)
        return got

    def allowed(self, reward):
        """Count a reward that has a limit; False when the player has had it too often."""
        control, most, refresh = limit(reward) or (None, 0, None)
        if kind := COUNTS.get(refresh):
            self.new_day()
            counts = self.counts(kind)
            times = counts.get(str(control), (0,))[0] + 1
            if times > most:
                return False
            self._remember(counts, str(control))
            counts[str(control)] = [times, today()]
            self.session.set_attr(self.session.avatar_id, ["Reward_" + kind, control], times)
        return True

    def place(self, item, since):
        """Where something of the wardrobe is kept: the property, the key and the value."""
        cls = items().get(item, (None,))[0]
        if cls in DUEL:
            name, number = DUEL[cls]
            params = entry("ItemData", item).get("clsParam")
            if not isinstance(params, dict) or number not in params:
                return None
            key = params[number]
            return name, key, {"cardID": key} if number == "cardID" else {"new": 1}
        if cls == ORNAMENT:
            return "Dress_dressBag", item, {"time": since}
        if cls in WARDROBE:
            return WARDROBE[cls], item, since
        return None

    def add(self, cls, bag, item, number, most):
        """More of something that is only a number. Returns how many fit."""
        owned = self.session.avatar.setdefault("items", {})
        had = owned.get(str(item), 0)
        if most <= 0 or had < most:
            self._remember(owned, str(item))
            owned[str(item)] = had + number if most <= 0 else min(had + number, most)
            if cls in WALLET:
                self.session.set_attr(self.session.avatar_id, ["Currency_currencyData", item], owned[str(item)])
                self.moved[bag].append(item)
            else:
                self.put(bag, BAGS[bag], item, owned[str(item)])
            self.latest(item)
        return owned.get(str(item), 0) - had

    def engrams(self, item, level, number):
        """So many more engrams, or fewer. False if he does not have them."""
        owned, name = self.session.avatar.setdefault("engrams", {}), f"{item}_{level}"
        left = owned.get(name, 0) + number
        if left < 0:
            return False
        self._remember(owned, name)
        owned[name] = left
        self.put(ENGRAM, "bagCrystal", name, left or None, item)
        if not left:
            del owned[name]
        return True

    def pay(self, item, number):
        """The player gives so many of something away. False if he does not have them."""
        if type(number) is not int or number < 0:
            return False
        cls, bag, _ = items().get(item, (None, None, 0))
        if cls not in WALLET and bag not in BAGS:
            return False
        if not number:
            return True
        owned = self.session.avatar.get("items")
        key = str(item)
        had = owned.get(key, 0) if isinstance(owned, dict) else 0
        if type(had) is not int or had < number:
            return False
        left = had - number
        self._remember(owned, key)
        if left:
            owned[key] = left
        else:
            owned.pop(key, None)
        if cls in WALLET:
            self.session.set_attr(self.session.avatar_id, ["Currency_currencyData", item], left)
        else:
            self.put(bag, BAGS[bag], item, left or None)
        return True

    def spend(self, cost, make=False):
        """The player pays: {item: how many}. False, and he keeps everything, if he does not have it all. make: what is missing
        may be made of other things ("Auto-Compensate Materials" on the pages for upgrades, which show what it will be)."""
        had = collections.Counter(numbers(self.session.avatar.get("items", {})))
        cost = collections.Counter({int(item): number for item, number in cost.items()})
        have = make_up(had, cost) if make else had
        if any(have[item] < number for item, number in cost.items()):
            return False
        have = have - cost
        for item in had | have:
            if have[item] < had[item]:
                self.pay(item, had[item] - have[item])
            elif have[item] > had[item]:
                self.add(*items()[item][:2], item, have[item] - had[item], items()[item][2])
        self.tell()
        return True

    def use(self, item, number, how):
        """The player opens chests or bundles in the inventory. how: what he takes, where he has the choice ({"index":
        {key in RewardDetail: how many}})."""
        if isinstance(how, dict) and "equipLvInfo" in how:
            return self.decrypt(item, number, how)
        params = entry("ItemData", item).get("clsParam")
        reward = params.get("reward") if isinstance(params, dict) else None
        chosen = how.get("index") if isinstance(how, dict) else None
        if chosen is None:
            chosen = {}
        drops = entry("RewardDetail", reward)
        def _valid_drop(row):
            if not isinstance(row, dict):
                return False
            did, weight = row.get("dropID"), row.get("dropWeight")
            if type(weight) not in (int, float) or weight <= 0:
                return False
            if (type(did) is int and did > 0) or (isinstance(did, str) and did.isdigit()):
                return True
            return isinstance(did, str) and bool(did) and bool(entry("RewardDrop", did))

        valid_chosen = (
            isinstance(chosen, dict)
            and (not chosen or (
                all(type(times) is int and times > 0 for times in chosen.values())
                and sum(chosen.values()) == number
                and {str(i) for i in chosen} <= {*drops}
                and all(_valid_drop(drops[str(i)]) for i in chosen)
            ))
        )
        if type(number) is not int or number < 1 or not isinstance(how, dict) or not drops or not valid_chosen:
            self.session.log(f"cannot open {number} x item {item}: {how}")
            return
        found = collections.Counter()
        for index, times in chosen.items():
            drop = drops[str(index)]
            did, weight, gear = drop["dropID"], int(drop["dropWeight"]), drop.get("LV")
            amount = weight * times
            if amount <= 0:
                continue
            if type(did) is int or (isinstance(did, str) and did.isdigit()):
                found[int(did), gear] += amount
            else:
                picks = list(entry("RewardDrop", did).values())
                for pick in (weighted(picks) for _ in range(amount)):
                    found[pick["itemID"], gear] += pick["item_count"]
        for _ in range(0 if chosen else number):
            found += roll(reward, self.rank)
        claim = self._commit_claim(
            (),
            more={"OpenChooseBoxItem": found},
            save_step=True,
            stage=lambda draft: draft.pay(item, number),
        )
        if claim is None:
            return
        self._publish_claim(
            *claim,
            end_step=lambda: self.session.entity_call("Item.OnUseItem", {item: number}, True, eid=self.session.avatar_id),
        )

    def decrypt(self, item, number, how):
        """He opens engrams of one level: {"equipLvInfo": {item: {level: how many}}, "index": {key in RewardDrop: how many}}."""
        data = entry("ItemData", item)
        cls = items().get(item, [None])[0]
        choice = cls in (CHOICE, DECRYPTION)
        chosen = {str(key): times for key, times in (how.get("index") or {}).items()} if choice else {}
        picks, levels = entry("RewardDrop", (data.get("clsParam") or {}).get("dropId")), (how["equipLvInfo"] or {}).get(item, {})
        if type(number) is not int or number < 1 or len(levels) != 1 or not picks or choice and (
                min(chosen.values(), default=0) < 1 or sum(chosen.values()) != number or not {*chosen} <= {*picks} or
                cls == DECRYPTION and any(picks[key]["itemID"] not in self.session.avatar.get("acquired", ()) for key in chosen)):
            self.session.log(f"cannot open {number} x engram {item}: {how}")
            return
        level, = levels
        found = decrypted(item, level, number, chosen, self.session.avatar.get("acquired", ()))
        claim = self._commit_claim((), more={"OpenChooseBoxItem": found}, save_step=True,
                                   stage=lambda draft: draft.engrams(item, level, -number))
        if claim is not None:
            self._publish_claim(
                *claim,
                end_step=lambda: self.session.entity_call("Item.OnUseItem", {item: number}, True, eid=self.session.avatar_id),
            )

    def gear(self):
        """The gear level of something new: the highest one that fits the team level."""
        raw = combat.table("WeaponLevelAttr").get("3")
        levels = ([int(level) for level in raw if type(level) is int or (isinstance(level, str) and level.isdigit())]
                  if isinstance(raw, dict) else [])
        if not levels:
            return 1
        team = self.session.avatar.get("teamLevel", 1)
        cap = max(1, team if type(team) is int else 1)
        return max((n for n in levels if n <= cap), default=min(levels))

    def add_record(self, bag, item, gear, perks=None):
        saved, name, grids, _ = RECORDS[bag]
        record = {WEAPON: new_weapon, ARTIFACT: new_artifact, MOD: lambda item, gear: new_mod(item),
                  GEM: lambda item, gear: emanare.new_gem(item), STONE: lambda item, gear: enchant.new_stone(item)}[bag](item, gear)
        if record is None:
            self.session.log(f"item {item}: nothing about it in runtime/tables (WeaponData, ArtifactModuleLaunchData)")
            return None
        if perks:
            record["perkList"] = list(perks)
        if bag == MOD:
            record["refining"] = self.session.weaponry.levels.get(str(record["id"]), 1)
        # The inventory reads off the uid of an Enchantment Stone what it is (BagMainUI.CreateEnchantItemData)
        record["uid"] = uid = (f"{item}_" if bag == STONE else "") + gate.object_id().hex()
        records = self.session.avatar.setdefault(saved, {})
        self._remember(records, uid)
        records[uid] = record
        if bag == WEAPON:
            self.session.weapons[uid] = record
            self.acquired(item)
            self.session.triumphs.received(item, 1)
        self.session.set_attr(self.session.avatar_id, [name, uid], record)
        self.put(bag, grids, uid, 1)
        self.latest(uid)
        return uid

    def acquired(self, item):
        """He has had this weapon: the archive shows it, and Bazinet can decrypt it. The client has a set of bits for each."""
        known = self.session.avatar.setdefault("acquired", [])
        if item not in known:
            known.append(item)
        if item not in self.archived and "bitSetIndex" in entry("ItemData", item):
            self.archived.add(item)
            for name in "Equip.acquiredEquipItems", "Item.itemHasReceived":
                component, bits = name.split(".")
                self.session.entity_call(component + ".BitsetAutoSyncFunc", bits, entry("ItemData", item)["bitSetIndex"], True,
                                         eid=self.session.avatar_id)

    def look(self, item, level=None):
        """He has looked at something in the inventory, so that it is not new any more: a set of bits, and for engrams a list."""
        number, looked = entry("ItemData", item).get("bitSetIndex"), self.session.avatar.setdefault("looked", [])
        mark = number * 1000 + level if number and level else number
        if mark is not None and mark not in looked:
            looked.append(mark)
            gate.DB.save()
            self.looked(mark)

    def looked(self, mark):
        if mark >= 1000000:  # as in a recording: 2061110 is level 110 of number 2061
            self.session.list_append(self.session.avatar_id, "Backpack_equipLvRedDotItemList", mark)
        else:
            self.session.entity_call("Backpack.BitsetAutoSyncFunc", "itemRedDotState", mark, True, eid=self.session.avatar_id)

    def arrive(self):
        """The player stands in a new place. After the login the client knows of no weapon that he has had, and nothing that he has looked at."""
        if not self.archived:
            for mark in self.session.avatar.get("looked", []):
                self.looked(mark)
            for item in [*self.session.avatar.get("acquired", []), *(item_of("weapons", w) for w in self.session.weapons.values())]:
                self.acquired(item)

    def put(self, bag, name, thing, number, item=None):
        """So many of it are in that bag now; None: it is gone. item: what it is, if the bag has another name for it."""
        grids = self.bags.setdefault(name, {})
        self._remember(grids, thing)
        if number is None:
            grids.pop(thing, None)
        else:
            grids[thing] = number
        self.session.set_attr(self.session.avatar_id, ["Backpack_" + name, "grids", thing], number)
        self.session.set_attr(self.session.avatar_id, ["Backpack_" + name, "usedCapacity"], len(grids))
        if items().get(thing, [None])[0] == CRYSTAL:
            self.session.set_attr(self.session.avatar_id, ["Reliquary_specialityItemDict", entry("ItemData", thing)["clsParam"]["roleID"]], number or 0)
        self.moved[bag].append(item or thing)

    def tell(self):
        """The inventory looks at the bags again when we say what has changed in them."""
        if self.moved:
            self.session.entity_call("Backpack.BagItemChanged", dict(self.moved), eid=self.session.avatar_id)
            self.moved.clear()

    def lose(self, bag, uid):
        """A weapon, an artifact or a mod is gone. Returns what it was."""
        saved, name, grids, _ = RECORDS[bag]
        avatar = self.session.avatar
        if bag == ARTIFACT:
            self.session.artifacts.tag(uid)
        elif bag == WEAPON:
            self.session.weaponry.empty(uid)
        elif bag == MOD:
            self.session.weaponry.tag(uid)
        avatar["latestItems"] = [thing for thing in avatar.get("latestItems", []) if thing != uid]
        self.put(bag, grids, uid, None)
        self.session.set_attr(self.session.avatar_id, [name, uid], None)
        if uid in self.first:
            avatar.setdefault("gone", []).append(uid)
        record = avatar.setdefault(saved, {}).pop(uid, None)
        return self.session.weapons.pop(uid) if bag == WEAPON else record

    def break_down(self, uids):
        """The player dismantles weapons and mods for what ItemData says (rewardID), and artifacts for dust."""
        if not uids:
            return
        session, avatar = self.session, self.session.avatar
        unique = list(dict.fromkeys(uids))
        targets = []
        for bag, (saved, name, grids, _) in RECORDS.items():
            free = {WEAPON: session.weaponry.free, ARTIFACT: lambda uid: not session.artifacts.kept(uid), MOD: session.weaponry.unused,
                    GEM: session.emanare.unused, STONE: lambda uid: True}[bag]
            found = [(bag, saved, name, grids, uid) for uid in unique
                     if uid in self.bags.get(grids, ())
                     and (uid in session.weapons if bag == WEAPON else uid in avatar.get(saved, {}))
                     and free(uid)]
            for *_, uid in found:  # as in lose: a tag goes, and the mods of a weapon stay (and may go with it). They save by themselves
                if bag == ARTIFACT:
                    session.artifacts.tag(uid)
                elif bag == WEAPON:
                    session.weaponry.empty(uid)
                elif bag == MOD:
                    session.weaponry.tag(uid)
            targets += found
        if not targets:
            return
        updates, draft = self._draft()
        maps = [avatar] + [avatar[key] for key in ("rewardCounts", "pub_info") if key in avatar]
        undo = [(mapping, mapping.copy()) for mapping in maps]
        removed_weapons = []
        try:
            artifact_modules = artifact_levels = mod_table = None
            if any(bag == ARTIFACT for bag, *_ in targets):
                artifact_modules = {}
                for row in gate.game_table("ArtifactModuleLaunchData").values():
                    if "id" in row:
                        artifact_modules.setdefault(row["id"], row)
                artifact_levels = gate.game_table("ArtifactLevelExpLaunchData")
            if any(bag == MOD for bag, *_ in targets):
                mod_table = {}
                for row in gate.game_table("WeaponModuleData").values():
                    if "id" in row:
                        mod_table.setdefault(row["id"], row)
            dismantle_rewards, exp = [], 0
            for bag, saved, name, grids, uid in targets:
                owned = avatar.setdefault(saved, {})
                draft._remember(owned, uid)
                record = owned.pop(uid, None)
                if bag == WEAPON:
                    record = session.weapons[uid]
                    removed_weapons.append(uid)
                    if uid in self.first:  # one that a character began with
                        avatar["gone"] = [*avatar.get("gone", []), uid]
                more, quality = (worth(record, modules=artifact_modules, levels=artifact_levels)
                                 if bag == ARTIFACT else (0, GOLDEN))
                exp += more
                if quality == GOLDEN:
                    lookup = artifact_modules if bag == ARTIFACT else (mod_table if bag == MOD else None)
                    dismantle_rewards.append(entry("ItemData", item_of(saved, record, lookup=lookup)).get("rewardID"))
                draft.put(bag, grids, uid, None)
                updates.set_attr(session.avatar_id, [name, uid], None)
            removed = {uid for *_, uid in targets}
            if "latestItems" in avatar:
                avatar["latestItems"] = [thing for thing in avatar["latestItems"] if thing not in removed]
            got = draft._collect(list(filter(None, dismantle_rewards)), {DUST_REWARD: dust(exp)} if exp else {})
            gate.DB.save()
        except Exception:
            for mapping, key, previous in reversed(draft._undo):
                if previous is _MISSING:
                    mapping.pop(key, None)
                else:
                    mapping[key] = previous
            for mapping, previous in undo:
                mapping.clear()
                mapping.update(previous)
            raise
        for uid in removed_weapons:
            session.weapons.pop(uid, None)
        self._publish_claim(updates, draft.moved, got)

    def random_weapon(self, bundle):
        """Which weapon it is, and its gear level."""
        picks = (_rare_weapons() if bundle == RARE_WEAPON
                 else list(entry("RewardDrop", LEGENDARY.get(self.session.spaceno // 100, "Weapon_Legend")).values()))
        return weighted(picks)["itemID"], self.gear()

    # ---- what the enemies leave behind ----
    def leave(self, prefab_id, position):
        """An enemy has been killed there. The place says what it can have, and how likely that is."""
        rank = "Normal" if combat.table("BasePrefab/MonsterPrefab").get(prefab_id, {}).get("numericTier", 1) == 1 else "Elite"
        chances = combat.table("CombatSceneData").get(self.session.combat.scene, {}).get("rewardDrop", {}).get(rank, {})
        for name, chance in chances.items():
            if random.random() < chance:
                if picks := list(entry("RewardDrop", name).values()):
                    self.lay(weighted(picks)["itemID"], position)
                else:
                    self.give(name)
        self.leave_ammo(rank, position)

    def owner_drop(self, name, position):
        """Mutated Shield owner loot. Follow the same two table forms as combat scene drops."""
        picks = [row for row in entry("RewardDrop", name).values() if row.get("itemID") and row.get("weight", 1) > 0]
        if picks:
            pick = weighted(picks)
            item, count = pick["itemID"], pick.get("item_count", 1)
            # Only ground objects with a pickup handler can be collected. Cards go straight to inventory.
            if (item in (HEAVY_AMMO, legacy.ITEM, anomaly.NUCLEUS) or item in leviathan.MOTES or item in trove.DATA
                    or (entry("ItemData", item).get("itemArgs") or {}).get("reward")):
                for _ in range(count):
                    self.lay(item, position)
            elif count > 0:
                self.give(**{str(name): collections.Counter({(item, None): count})})
        elif entry("RewardDetail", name):
            self.give(name)

    def leave_ammo(self, rank, position):
        for ammo in entry("RewardDrop", AMMO_DROPS[rank]).values():
            if random.random() < ammo.get("weight", 1.0):
                self.lay(ammo["itemID"], position)

    def supply(self, position):
        """One guaranteed heavy ammo pickup. The caller may remove it when the round ends."""
        return self.lay(HEAVY_AMMO, position)

    def lay(self, item, position):
        """Something lies on the ground: an engram, or ammunition. The client throws it up and tells us when the
        player walks over it (SpaceDropComponent)."""
        uid, seconds = gate.object_id().hex(), entry("ItemData", item).get("destroyTime", 90)
        x, y, z = position
        self.ground[uid] = item
        self.session.set_attr(self.session.avatar_id, ["SpaceDrop_dropData", uid], {
            "itemID": item, "pos": [x, y + 1.0, z], "owner": self.session.avatar_id.decode(),
            "destroyTime": time.time() + seconds})
        asyncio.get_running_loop().call_later(seconds, self.remove, uid)
        return uid

    def remove(self, uid):
        """It is gone. Returns what it was."""
        item = self.ground.pop(uid, None)
        if item:
            self.session.set_attr(self.session.avatar_id, ["SpaceDrop_dropData", uid], None)
        return item

    def pick_up(self, uid):
        item = self.ground.get(uid, _MISSING)
        if item is _MISSING:
            return
        if not item:
            self.remove(uid)
        elif item == HEAVY_AMMO:
            self.remove(uid)
            self.session.more_ammo(3)
        elif item == legacy.ITEM:
            self.remove(uid)
            self.session.legacy.pick()
        elif item in leviathan.MOTES:
            self.remove(uid)
            self.session.leviathan.pick(item)
        elif item in trove.DATA or item == anomaly.NUCLEUS:
            self.remove(uid)
            self.session.trove.pick(item)
        else:  # it stays on the ground until its reward is saved
            self._claim((entry("ItemData", item).get("itemArgs") or {}).get("reward"), uid)

    def _claim(self, reward, uid=_MISSING):
        self._publish_claim(*self._commit_claim((reward,)), uid=uid)

    def _draft(self):
        """A copy of these belongings that notes what it changes (_remember), and tells the client nothing until that is saved."""
        updates = _ClaimUpdates(self.session)
        draft = Rewards(updates)
        draft.bags, draft.archived, draft.first, draft.run, draft.ground = self.bags, self.archived, self.first, self.run, self.ground
        draft._undo = []
        return updates, draft

    def _commit_claim(self, rewards, *, more=None, times=1.0, save_step=False, stage=None):
        updates, draft = self._draft()

        # save() serializes the live avatar. Keep the small top-level maps and
        # their identities. The draft tracks individual counts and bag entries.
        avatar = self.session.avatar
        maps = [avatar] + [avatar[key] for key in ("rewardCounts", "pub_info", "bought") if key in avatar]
        undo = [(mapping, mapping.copy()) for mapping in maps]

        def rollback():
            for mapping, key, previous in reversed(draft._undo):
                if previous is _MISSING:
                    mapping.pop(key, None)
                else:
                    mapping[key] = previous
            for mapping, previous in undo:
                mapping.clear()
                mapping.update(previous)

        try:
            if stage is not None and not stage(draft):
                rollback()
                return None
            got = draft._collect(rewards, more or {}, times)
            # An exhausted limit can still expire old daily counters.
            if save_step or got or updates.changes:
                gate.DB.save()
        except Exception:
            rollback()
            raise

        return updates, draft.moved, got

    def _publish_claim(self, updates, moved, got, *, uid=_MISSING, end_step=None, show=True, box=None):
        # A failed cache update or notification cannot undo an on-disk grant.
        try:
            if updates.weapons:
                self.session.weapons.update(updates.weapons)
            for bag, things in moved.items():
                self.moved[bag].extend(things)
            if end_step is not None:
                end_step()
        finally:
            if uid is not _MISSING:
                self.remove(uid)
        for send, args in updates.changes:
            send(*args)
        for call, args in updates.later:
            call(*args)
        return self._announce(got, show, box)

    def put_on(self, uid, role):
        """The player takes another weapon into one of the two slots."""
        weapon = self.session.weapons.get(uid, {}).get("weaponID")
        if weapon is None:
            return
        if role in self.session.characters.equips:
            self.session.characters.equip(role, gate.weapon_slot(weapon), uid)

    def seen(self, uid):
        """The player has looked at a new artifact or weapon in the inventory: its red dot goes."""
        for saved, name in (("artifacts", "artifactFragmentData"), ("weapons", "weaponData")):
            record = self.session.avatar.get(saved, {}).get(uid)
            if record and record["isNew"]:  # it tells us twice
                previous = record["isNew"]
                record["isNew"] = type(previous)(0)
                try:
                    gate.DB.save()
                except Exception:
                    record["isNew"] = previous
                    raise
                if saved == "weapons" and uid in self.session.weapons:
                    self.session.weapons[uid]["isNew"] = record["isNew"]
                self.session.set_attr(self.session.avatar_id, ["Backpack_" + name, uid, "isNew"], record["isNew"])

    def latest(self, thing):
        old = [i for i in self.session.avatar.get("latestItems", []) if i != thing]
        self.session.avatar["latestItems"] = old[1 - LATEST:] + [thing]

    def team_xp(self, number):
        if type(number) is not int or number <= 0:
            return
        avatar = self.session.avatar
        levels = team_levels()
        start = avatar.get("teamLevel", 1)
        level, xp = start, avatar.get("teamExp", 0) + number
        while level + 1 in levels:
            row = levels.get(level)
            cost = row.get("exp") if isinstance(row, dict) else None
            if type(cost) is not int or cost <= 0 or xp < cost:
                break
            level, xp = level + 1, xp - cost
        over = None
        if level + 1 not in levels:  # at the highest team level it is XP of the season
            xp, over = 0, xp
        more = level > start
        avatar.update(teamLevel=level, teamExp=xp)
        avatar.setdefault("pub_info", {})["teamLevel"] = level  # for the character list
        if over is not None:
            # After the team XP is taken: learn() saves, and what it saved with the old team XP
            # would be given to the season again after a stop, or by a reward of the season level.
            if self._undo is not None:
                self.session.later.append((self.session.season.learn, (over,)))
            else:
                self.session.season.learn(over)
        self.session.set_props(self.session.avatar_id, {"TeamLevel_level": level, "TeamLevel_exp": xp,
                                                        "Reward_rewardLevel": self.rank})
        if more:
            # Computing these properties also resets health. Wait for the save.
            if self._undo is not None:
                self.session.later.append((self.session.refresh_level, ()))
            else:
                _grown(self.session)
