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

import combat
import gate

BAGS = {20: "bagCurrency", 40: "bagGrowMaterial", 50: "bagConsumeItem", 80: "bagPropTask", 110: "bagSticker", 120: "bagRoleFragment"}  # UConst.BackpackStruct
WALLET = "glimmer", "primaryCurrency", "secondaryCurrency"  # UConst.ItemClass.CURRENCY_ITEM: Glimmer, Lumia Leaf, Silver
TEAM_XP = "teamLevelExp"
WEAPON, ARTIFACT, MOD = 30, 70, 100  # bags with records: the name in the database, the property, UConst.SendItemType
RECORDS = {WEAPON: ("weapons", "weaponData", "bagWeapon", 2),
           ARTIFACT: ("artifacts", "artifactFragmentData", "bagArtifact", 3),
           MOD: ("mods", "weaponModuleData", "bagModule", 7)}
BAG_OTHER = 1  # UConst.SendItemType of everything else
# What the player has once: the class of the item, and the property that says since when (as in a recording)
WARDROBE = {"dressGhost": "Dress_ghostBag", "dressVehicle": "Dress_vehicleBag", "dressRelic": "Dress_reliquarySkinBag",
            "dressHelmet": "Dress_helmetBag", "dressWeapon": "Equip_acquiredWeaponSkins", "teleportEffect": "Dress_teleportEffectBag",
            "facialExpression": "Emote_emoteBag", "emoteBubble": "Emote_bubbleBag"}
ORNAMENT = "dressRole"  # how a character looks: the same, but with more to it (Dress_dressBag)
# Cards for duels, other pictures for them, and their backs: the property, and the number in clsParam
DUEL = {"destinyCard": ("DestinyCard_cardData", "cardID"), "destinyCardFace": ("DestinyCard_cardFaceData", "cardFaceID"),
        "destinyCardBack": ("DestinyCard_cardBackData", "cardBackID")}
_FIT_CLASSES = frozenset((*WALLET, *WARDROBE, ORNAMENT, TEAM_XP))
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


def reward_level(level):
    row = team_levels().get(level)
    return row.get("rewardLevel", 1) if isinstance(row, dict) else 1


@functools.lru_cache(None)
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
def _dust_kinds():
    return sorted(((data["clsParam"]["exp"], int(item))
                   for item, data in gate.game_table("ItemData").items() if data.get("itemType") == DUST), reverse=True)


@functools.lru_cache(None)
def _rare_weapons():
    return [{"itemID": int(item)} for item, data in gate.game_table("ItemData").items()
            if data.get("itemType") in (300, 310) and data.get("quality") == 3 and int(item) not in BROKEN]


def today():
    """The number of the day. A day begins at 4:00 (SystemScheduleControlData: refreshTime 240, in minutes)."""
    return int(time.time() - 4 * 3600) // 86400


def weighted(choices, weight="weight"):
    return random.choices(choices, [choice.get(weight, 1) for choice in choices])[0]


def roll(reward, level):
    """What a reward holds this time for a player of this team level: {(item, gear level): how many}."""
    rank = reward_level(level)
    drops, groups = [], collections.defaultdict(list)
    for drop in entry("RewardDetail", reward).values():
        low, high = drop.get("rankRange", (rank, rank))
        if (drop.get("deprecated") or "dropID" not in drop or not low <= rank <= high
                or not drop.get("levelS", level) <= level <= drop.get("levelE", level)):
            continue
        if "Group" in drop:
            groups[drop["Group"]].append(drop)
        elif random.random() < drop.get("Rate", 1.0):
            drops.append(drop)
    drops += [weighted(group, "Weight") for group in groups.values()]
    found = collections.Counter()
    for drop in drops:
        number, gear = int(drop["dropWeight"] + random.random()), drop.get("LV")  # 0.15: in 15 of 100 cases
        if drop["dropID"].isdigit():
            found[int(drop["dropID"]), gear] += number
        elif picks := list(entry("RewardDrop", drop["dropID"]).values()):
            for pick in (weighted(picks) for _ in range(number)):
                found[pick["itemID"], gear] += pick["item_count"]
    return +found


def unpacked(things, level, _seen=frozenset(), _depth=0):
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
                found += unpacked(roll(sub, level), level, next_seen, _depth + 1)
        elif isinstance(inside, dict) and isinstance(inside.get("itemDict"), dict):
            for i, n in inside["itemDict"].items():
                if (type(i) is int or (isinstance(i, str) and i.isdigit())) and type(n) is int and n > 0:
                    found[int(i), None] += n * number
        else:
            found[item, gear] += number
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
    """The number in ItemData of a weapon, an artifact or a mod."""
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
    return math.ceil((level.get("power", 0) + sum(attrs)) / 10) * 10, quality


def dust(exp):
    """So much of it in the three kinds that there are: {(item, None): how many}."""
    found = collections.Counter()
    for size, item in _dust_kinds():
        found[item, None], exp = divmod(exp, size)
    return +found


def fits(item):
    """Whether there is a place for this item (Rewards.give)."""
    cls, bag, _ = items().get(item, (None, None, 0))
    if cls in DUEL:
        params = entry("ItemData", item).get("clsParam")
        return isinstance(params, dict) and params.get(DUEL[cls][1]) is not None
    if cls in _FIT_CLASSES or bag in BAGS or bag in RECORDS or item in (RARE_WEAPON, LEGENDARY_WEAPON):
        return True
    data = entry("ItemData", item)
    inside = data.get("clsParam") if data.get("directUse") else None
    return bool(data.get("weaponItemID") or (isinstance(inside, dict) and ("reward" in inside or "itemDict" in inside)))


def numbers(d):
    """The database is JSON: its keys are texts."""
    return {int(k) if isinstance(k, str) and k.isdigit() else k: v for k, v in d.items()}


def bag_property(grids):
    return {"grids": grids, "sortMode": 3, "usedCapacity": len(grids)}


_MISSING = object()


class _ClaimUpdates:
    """Collect new weapons and UI changes until a chest or ground reward has been saved."""
    __slots__ = ("player", "avatar", "avatar_id", "weapons", "changes")

    def __init__(self, player):
        self.player = player
        self.avatar = player.avatar
        self.avatar_id = player.avatar_id
        self.weapons = {}
        self.changes = []

    def __getattr__(self, name):
        return getattr(self.player, name)

    def set_attr(self, *args):
        self.changes.append((self.player.set_attr, args))

    def set_props(self, *args):
        self.changes.append((self.player.set_props, args))

    def refresh_level(self):
        self.player.set_props(self.avatar_id, self.player.combat.props())


class Rewards:
    """The belongings of a session's player."""
    def __init__(self, session):
        self.session = session
        self.bags = {}  # what the client knows to be in them: {name: {item or uid: how many}}
        self.moved = collections.defaultdict(list)  # what came or went since we last said so: {bag: [item or uid]}
        self.ground = {}  # what lies there: uid -> item
        self._undo = None

    def _remember(self, mapping, key):
        # A claim needs only the entries it changes, even in a large inventory.
        if self._undo is not None:
            self._undo.append((mapping, key, mapping.get(key, _MISSING)))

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
        weapons = {uid: weapon for uid, weapon in gear["Backpack_weaponData"].items()
                   if not {uid, weapon["weaponID"]} & {*avatar.get("gone", [])}}  # those he has dismantled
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
        props = {"Currency_currencyData": wallet, "Backpack_latestItems": avatar.get("latestItems", []),
                 "TeamLevel_level": avatar.get("teamLevel", 1), "TeamLevel_exp": avatar.get("teamExp", 0),
                 "TeamLevel_openLevel": max(team_levels(), default=1), "Reward_rewardLevel": reward_level(avatar.get("teamLevel", 1))}
        for saved, name, bag, _ in RECORDS.values():
            records = {**(weapons if saved == "weapons" else {}), **avatar.get(saved, {})}
            props["Backpack_" + name] = {uid: {k: numbers(v) if isinstance(v, dict) else v for k, v in record.items()}
                                         for uid, record in records.items()}
            bags[bag] = dict.fromkeys(records, 1)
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

    def give(self, *rewards, **more):
        """Roll these rewards, keep what they hold and show it. more: {reward: what it holds as well}."""
        self._publish_claim(*self._commit_claim(rewards, more=more))

    def _collect(self, rewards, more):
        session, avatar, got = self.session, self.session.avatar, {}
        found = collections.defaultdict(collections.Counter, more)
        for reward in filter(self.allowed, rewards):
            if rolled := roll(reward, avatar.get("teamLevel", 1)):
                found[reward] += rolled
        for reward, things in found.items():
            shown = got[reward] = collections.defaultdict(list, {BAG_OTHER: collections.Counter()})
            for (item, gear), number in unpacked(things, avatar.get("teamLevel", 1)).items():
                if number <= 0:
                    continue
                cls, bag, most = items().get(item, (None, None, 0))
                if item in (RARE_WEAPON, LEGENDARY_WEAPON):
                    picks = [(WEAPON, *self.random_weapon(item)) for _ in range(number)]
                    shown[RECORDS[WEAPON][3]] += filter(None, [self.add_record(*pick) for pick in picks])
                elif weapon := entry("ItemData", item).get("weaponItemID"):  # a certain weapon, with certain perks
                    picks = [self.add_record(WEAPON, weapon, gear or 1, entry("ItemData", item).get("perk")) for _ in range(number)]
                    shown[RECORDS[WEAPON][3]] += filter(None, picks)
                elif bag in RECORDS:
                    level = self.gear() if bag == WEAPON and (type(gear) is not int or gear <= 0) else gear
                    shown[RECORDS[bag][3]] += filter(None, [self.add_record(bag, item, level) for _ in range(number)])
                elif cls == TEAM_XP:
                    if type(number) is int and number > 0:
                        self.team_xp(number)
                        shown[BAG_OTHER][item] += number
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

    def _announce(self, got):
        if not got and not self.moved:
            return
        session, avatar = self.session, self.session.avatar
        session.set_props(session.avatar_id, {"Backpack_latestItems": avatar.get("latestItems", [])})
        self.tell()
        got = {reward: {kind: dict(+things) if kind == BAG_OTHER else things for kind, things in shown.items()}
               for reward, shown in got.items()}
        if any(things for shown in got.values() for things in shown.values()):
            session.entity_call("Item.OnReceiveItems", got, eid=session.avatar_id)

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

    def use(self, item, number, how):
        """The player opens chests or bundles in the inventory. how: what he takes, where he has the choice ({"index":
        {key in RewardDetail: how many}})."""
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
            found += roll(reward, self.session.avatar.get("teamLevel", 1))
        claim = self._commit_claim(
            (),
            more={"OpenChooseBoxItem": found} if found else {},
            save_step=True,
            stage=lambda draft: draft.pay(item, number),
        )
        if claim is None:
            return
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
        record = {WEAPON: new_weapon, ARTIFACT: new_artifact, MOD: lambda item, gear: new_mod(item)}[bag](item, gear)
        if record is None:
            self.session.log(f"item {item}: nothing about it in runtime/tables (WeaponData, ArtifactModuleLaunchData)")
            return None
        if perks:
            record["perkList"] = list(perks)
        record["uid"] = uid = gate.object_id().hex()
        records = self.session.avatar.setdefault(saved, {})
        self._remember(records, uid)
        records[uid] = record
        if bag == WEAPON:
            self.session.weapons[uid] = record
        self.session.set_attr(self.session.avatar_id, ["Backpack_" + name, uid], record)
        self.put(bag, grids, uid, 1)
        self.latest(uid)
        return uid

    def put(self, bag, name, thing, number):
        """So many of it are in that bag now; None: it is gone."""
        grids = self.bags.setdefault(name, {})
        self._remember(grids, thing)
        if number is None:
            grids.pop(thing, None)
        else:
            grids[thing] = number
        self.session.set_attr(self.session.avatar_id, ["Backpack_" + name, "grids", thing], number)
        self.session.set_attr(self.session.avatar_id, ["Backpack_" + name, "usedCapacity"], len(grids))
        self.moved[bag].append(thing)

    def tell(self):
        """The inventory looks at the bags again when we say what has changed in them."""
        if self.moved:
            self.session.entity_call("Backpack.BagItemChanged", dict(self.moved), eid=self.session.avatar_id)
            self.moved.clear()

    def break_down(self, uids):
        """The player dismantles weapons and mods for what ItemData says (rewardID), and artifacts for dust."""
        if not uids:
            return
        session, avatar = self.session, self.session.avatar
        worn = {uid for equips in session.characters.equips.values() for uid in equips.values()}
        unique = list(dict.fromkeys(uids))
        targets = [(bag, saved, name, grids, uid)
                   for bag, (saved, name, grids, _) in RECORDS.items()
                   for uid in unique
                   if uid in self.bags.get(grids, ()) and uid not in worn
                   and (uid in session.weapons if bag == WEAPON else uid in avatar.get(saved, {}))]
        if not targets:
            return
        updates = _ClaimUpdates(session)
        draft = Rewards(updates)
        draft.bags = self.bags
        draft._undo = []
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
                    weapon = session.weapons[uid]
                    removed_weapons.append(uid)
                    if record is None:  # one that a character began with
                        record = weapon
                        avatar["gone"] = [*avatar.get("gone", []), uid]
                more, quality = (worth(record, modules=artifact_modules, levels=artifact_levels)
                                 if bag == ARTIFACT else (0, GOLDEN))
                exp += more
                if quality == GOLDEN:
                    lookup = artifact_modules if bag == ARTIFACT else (mod_table if bag == MOD else None)
                    dismantle_rewards.append(entry("ItemData", item_of(saved, record, lookup=lookup)).get("rewardID"))
                draft.put(bag, grids, uid, None)
                updates.set_attr(session.avatar_id, ["Backpack_" + name, uid], None)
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
        for ammo in entry("RewardDrop", AMMO_DROPS[rank]).values():
            if random.random() < ammo.get("weight", 1.0):
                self.lay(ammo["itemID"], position)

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
        if not item or item == HEAVY_AMMO:
            self.remove(uid)
            if item == HEAVY_AMMO:
                self.session.more_ammo(3)
            return

        reward = entry("ItemData", item).get("itemArgs", {}).get("reward")
        self._claim(reward, uid)

    def _claim(self, reward, uid=_MISSING):
        self._publish_claim(*self._commit_claim((reward,)), uid=uid)

    def save_quest_award(self, *rewards):
        """Persist a staged quest step and its awards, then let the caller order the notices."""
        claim = self._commit_claim(rewards, save_step=True)
        return lambda end_step: self._publish_claim(*claim, end_step=end_step)

    def _commit_claim(self, rewards, *, more=None, save_step=False, stage=None):
        updates = _ClaimUpdates(self.session)
        draft = Rewards(updates)
        draft.bags = self.bags
        draft._undo = []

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
            got = draft._collect(rewards, more or {})
            # An exhausted limit can still expire old daily counters.
            if save_step or got or updates.changes:
                gate.DB.save()
        except Exception:
            rollback()
            raise

        return updates, draft.moved, got

    def _publish_claim(self, updates, moved, got, *, uid=_MISSING, end_step=None):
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
        self._announce(got)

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
        more = level > start
        avatar.update(teamLevel=level, teamExp=xp)
        avatar.setdefault("pub_info", {})["teamLevel"] = level  # for the character list
        self.session.set_props(self.session.avatar_id, {"TeamLevel_level": level, "TeamLevel_exp": xp,
                                                        "Reward_rewardLevel": reward_level(level)})
        if more:
            # Computing these properties also resets health. Wait for the save.
            if self._undo is not None:
                self.session.changes.append((self.session.refresh_level, ()))
            else:
                self.session.set_props(self.session.avatar_id, self.session.combat.props())
