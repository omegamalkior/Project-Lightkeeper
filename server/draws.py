"""The draws (DRAW in the menu): characters, cosmetics and materials from a deck of ten cards.

The client has the pools (GachaPoolData), the cards that can be in them (GachaRewardData) and the time when each one is
open (ScheduleData). The server deals the cards. How it answers is read from a recording of the live game
(docs/recordings.md), and the chances are those that the game shows under DETAILS.

A draw takes one of the ten cards, each with the same chance (the game calls them knockout rewards). Besides, there can be
a mythic character: GachaSSRWeightData has the chance for the first draw since the last one, the second, and so on; the
60th is certain. For each card that is gone there is a new one in the next deck, whose turn comes when all ten are gone.

In one pool (isOptional, optionalRoleList) the player says himself which mythic character that is. We keep it open for good."""
import collections
import datetime
import json
import os
import random
import time

import characters
import gate
import hotfix
import relics
import rewards

STANDARD, LIMITED, ORNAMENTS, EVENT = range(4)  # GachaPoolTypeCls: always open; one character for some weeks (also EVENT)
MYTHIC, LEGENDARY, COSMETIC, OTHER = range(4)  # GachaRewardData.tier
DECK, WEEK = 10, 7 * 86400
CHANCES = {LEGENDARY: 11.288, COSMETIC: 32.861, OTHER: 55.851}  # percent: "Weighted Probability (guarantee included)"
CARDS, MYTHICS, FOR_CARD, FOR_MYTHIC, PACKS, _, PARTS = range(1, 8)  # UConst.GachaResultType
FORTUNA_CRYSTAL, FORTUNA_DUST, BRIGHT_DUST, LEAF = 2500018, 2500028, 2500015, 2200001
LEAVES = 180  # the price of a charm, if one has none (GachaUtil.GACHA_ITEM_EXCHANGE_DICT)
CHEAPER, DISCOUNT = 5, 0.8  # a new player gets ten draws for the price of eight, so many times (The Rising Lights)
CHOICE = 180  # after so many draws from The Rising Lights the player can choose a mythic character
CHARACTER = 430  # ItemData.itemType: a character. (431 is his Light Crystal)
HISTORY = 200  # so many draws of a pool are in DRAW HISTORY


def pools():
    """Those that we know how to deal for: {pool: GachaPoolData}. (Ornaments have a counter for luck instead of a deck.)"""
    return {int(pool): data for pool, data in gate.game_table("GachaPoolData").items() if data["type"] != ORNAMENTS and cards(pool)}


def cards(pool):
    """{key: GachaRewardData}"""
    return {int(key): card for key, card in rewards.entry("GachaRewardData", pool).items()}


def choices(pool):
    """The mythic characters that the player can choose from in this pool. Most pools have none: theirs is given."""
    data = rewards.entry("GachaPoolData", pool)
    return data.get("optionalRoleList", []) if data.get("isOptional") else []


def kept():
    """The pool that never closes: the one where the player chooses, unless DRGATE_DRAWS asks for others."""
    timed = {pool: data for pool, data in pools().items() if rewards.entry("ScheduleData", data.get("scheduleID"))}
    wanted = os.environ.get("DRGATE_DRAWS")
    if wanted == "weekly" or wanted and wanted.isdigit() and int(wanted) in timed:
        return None
    return next((pool for pool in sorted(timed) if choices(pool)), None)


def clock():
    """How far the clock of the draws is from ours (System_systemTimeOffsets: each part of the game can have its own time).
    The client takes the times of all pools from this one clock. We keep it in the first week of the pool where the player
    chooses the character, so that this one never closes; no other pool with a limited time is open then.
    DRGATE_DRAWS=1005: this pool, a week before its end. DRGATE_DRAWS=weekly (also without a pool to choose in): the
    pools as they come, and after the last one they come back, each for a week and in the same order."""
    starts, ends, now, wanted = {}, {}, time.time(), os.environ.get("DRGATE_DRAWS")
    for pool, data in pools().items():
        if schedule := rewards.entry("ScheduleData", data.get("scheduleID")):  # "[GT]2026-12-24 04:00:00" (UTC-8)
            starts[pool], ends[pool] = (datetime.datetime.fromisoformat(schedule[name][4:] + "-08:00").timestamp() for name in ("startTime", "endTime"))
    if not ends:
        return 0
    order = sorted(ends, key=ends.get)
    week, into = divmod(now - ends[order[-1]], WEEK)
    if wanted and wanted.isdigit() and int(wanted) in ends:
        return int(ends[int(wanted)] - WEEK - now)
    if free := kept():
        return int(starts[free] + into - now)
    return int(ends[order[int(week) % len(order)]] - WEEK + into - now) if week >= 0 else 0


class Draws:
    """The draws of a session's player."""
    def __init__(self, session):
        self.session = session
        self.offset = 0

    @property
    def state(self):
        """What the character file keeps: decks, counts, parts of the illustrations and so on."""
        return self.session.avatar.setdefault("draws", {})

    def props(self):
        """The properties for the login."""
        if not pools():
            return {}
        state, decks, numbers = self.state, {pool: self.deck(pool) for pool in pools()}, rewards.numbers
        self.offset = clock()
        return {"System_systemTimeOffsets": {"gacha": self.offset},
                "Gacha_poolReward": {pool: deck["cards"] for pool, deck in decks.items()},
                "Gacha_selectReward": {pool: deck["drawn"] for pool, deck in decks.items()},
                "Gacha_postReward": {pool: deck["next"] for pool, deck in decks.items()},
                "Gacha_gachaHistory": numbers(state.get("history", {})),
                "Gacha_treasureCardWeightData": {card: numbers(parts) for card, parts in numbers(state.get("parts", {})).items()},
                "Gacha_cardRewardData": numbers(state.get("cards", {})), "Gacha_poolCollectReward": numbers(state.get("pools", {})),
                "Gacha_optionalSelections": {pool: role for pool in pools() if (role := self.chosen(pool))},
                **self.counts()}

    def open(self):
        """After the login: the pool that never closes says so, where the others have a countdown and dates. (Its end is in the client's tables.)"""
        if pool := kept():
            hotfix.send(self.session, hotfix.long_term(pool))

    def counts(self):
        """The numbers on the screen. standard, featured and events: which draw since the last mythic character is next."""
        counts = rewards.numbers(self.state.get("counts", {}))
        return {"Gacha_standardGachaCount": counts.get(STANDARD, 1), "Gacha_featuredGachaCount": counts.get(LIMITED, 1),
                "Gacha_eventPoolGachaCounts": {pool: counts.get(pool, 1) for pool, data in pools().items() if data["type"] == EVENT},
                "Gacha_standardSelfSelectCount": self.state.get("choice", 0),
                "Gacha_newbie10DrawLeftDiscount": self.state.get("cheaper", CHEAPER),
                "Gacha_newbie30GuaranteeFlag": self.state.get("newbie", True)}

    def deck(self, pool):
        """The ten cards of a pool: those that are left, those that are gone, and the new ones that come for them. (Another
        version of the game can have other cards.)"""
        deck, known = self.state.setdefault("decks", {}).setdefault(str(pool), {"cards": [], "drawn": [], "next": []}), cards(pool)
        deck.update({name: [key for key in keys if key in known] for name, keys in deck.items()})
        while len(deck["cards"]) + len(deck["drawn"]) < DECK:
            deck["cards"].append(self.deal(pool, deck["cards"]))
        return deck

    def deal(self, pool, deck, before=()):
        """The next card for a deck; before: the cards of the deck in use. One of the ten is always a legendary character:
        that is our guess, and with it the averages are what the game says. When the player has everything of a tier, the
        others take its place, and when nothing new is left at all, he gets something again."""
        found = {key: card for key, card in cards(pool).items() if card["tier"] in CHANCES}
        new = [key for key, card in found.items() if self.wanted(card) and not ("preItem" in card and key in (*deck, *before))]
        left = collections.defaultdict(list)
        for key in new or found:
            left[found[key]["tier"]].append(key)
        if any(found[key]["tier"] == LEGENDARY for key in deck):
            chance = (CHANCES[LEGENDARY] * DECK / 100 - 1) / ((DECK - 1) / 2)  # for each card after it, 4.5 on average
        else:
            chance = 1 / (DECK - len(deck))
        others = {tier: weight for tier, weight in CHANCES.items() if tier != LEGENDARY and tier in left}
        legendary = not others or LEGENDARY in left and random.random() < chance
        return random.choice(left[LEGENDARY if legendary else random.choices([*others], [*others.values()])[0]])

    def wanted(self, thing):
        """An ornament is only for a character that the player has (everybody has those of characters.everybody), and nobody
        gets one twice."""
        role = self.role(thing.get("preItem"))
        return str(thing.get("itemID")) not in self.session.avatar.get("wardrobe", {}) and (not role or role in characters.everybody())

    def role(self, item):
        """The character that an item stands for."""
        return (rewards.entry("ItemData", item).get("clsParam") or {}).get("roleID")

    def chosen(self, pool):
        """The mythic character that the player has chosen for a pool, if he can choose there and has done it."""
        role = self.state.get("roles", {}).get(str(pool))
        return role if role in choices(pool) else None

    def select(self, pool, role):
        """He chooses one, or another one later. What he has drawn since the last mythic character still counts."""
        if role in choices(pool):
            self.state.setdefault("roles", {})[str(pool)] = role
            self.session.set_attr(self.session.avatar_id, ["Gacha_optionalSelections", pool], role)
            gate.DB.save()

    def item(self, pool, thing):
        """The item of a card, or of a thing in a random pack. Those with isDynamic... are for the character that the player has chosen."""
        role, found = self.chosen(pool), None
        if role and thing.get("isDynamicRole"):
            found = next((item for item, data in gate.game_table("ItemData").items()
                          if data.get("itemType") == CHARACTER and data.get("clsParam", {}).get("roleID") == role), None)
        elif role and thing.get("isDynamicFragment"):
            found = next((item for item, data in gate.game_table("RoleFragmentData").items() if data.get("roleId") == role), None)
        return int(found or thing.get("itemID", 0))

    def draw(self, pool, multi, leaves=0):
        """The player draws one card or ten. leaves: Lumia Leaves for the charms that he does not have."""
        session, data, times = self.session, pools().get(pool), DECK if multi else 1
        deck = data and self.deck(pool)  # there have to be cards before he pays
        if not deck or choices(pool) and not self.chosen(pool) or not self.pay(data, times, leaves):
            session.log(f"cannot draw {times} x from pool {pool}")
            return
        drawn, parts, result, found = [], [], collections.defaultdict(dict), collections.Counter()
        wardrobe = session.avatar.setdefault("wardrobe", {})
        history, now = self.state.setdefault("history", {}).setdefault(str(pool), []), int(time.time()) + self.offset
        for n in range(1, times + 1):
            key = deck["cards"].pop(random.randrange(len(deck["cards"])))
            deck["drawn"].append(key)
            deck["next"].append(self.deal(pool, deck["next"], deck["cards"] + deck["drawn"]))
            if not deck["cards"]:
                deck.update(cards=deck["next"], drawn=[], next=[])
            drawn.append(key)
            item, number = self.item(pool, cards(pool)[key]), cards(pool)[key]["itemNum"]
            if pack := cards(pool)[key].get("randomItem"):
                item, number = self.unpack(pool, pack)
                result[PACKS][n] = [pack, item, number]
            if self.role(item):
                result[FOR_CARD][n] = self.again(item, 18)
            else:
                result[FOR_CARD][n] = {FORTUNA_DUST: 20}
                if rewards.entry("GachaTreasureCardData", item):
                    parts.append(self.part(item))
                    found.update({(int(i), None): m for things in parts[-1][1:] for i, m in things.items()})
                else:
                    found[item, None] += number
                    if rewards.items().get(item, [None])[0] in (*rewards.WARDROBE, rewards.ORNAMENT):
                        wardrobe.setdefault(str(item), int(time.time()))  # now, so that it does not come again
            history.append(f"{now}_{item}_{number}")
            if mythic := self.mythic(pool, data["type"]):
                item = self.item(pool, cards(pool)[mythic])
                result[MYTHICS][n], result[FOR_MYTHIC][n] = mythic, self.again(item, 36)
                history.append(f"{now}_{item}_1")
            for things in (result[FOR_CARD][n], result[FOR_MYTHIC].get(n, {})):
                found.update({(i, None): m for i, m in things.items()})
        del history[:-HISTORY]
        for name, value in (("poolReward", deck["cards"]), ("selectReward", deck["drawn"]), ("postReward", deck["next"]), ("gachaHistory", history)):
            session.set_attr(session.avatar_id, ["Gacha_" + name, pool], value)
        session.set_props(session.avatar_id, self.counts())
        session.rewards.give(show=False, Gacha=found)
        fields = {field: things if multi else things[1] for field, things in result.items() if things}
        if parts:
            fields[PARTS] = json.dumps(parts if multi else parts[0])
        session.entity_call("Gacha.MultiGachaResult" if multi else "Gacha.SingleGachaResult", pool,
                            {CARDS: drawn if multi else drawn[0], **fields}, eid=session.avatar_id)
        session.quests.event("Gachaed")
        session.season.happened("Gachaed", len(drawn))

    def treat(self):
        """A quest waits for a draw: a player who cannot pay for one gets what it costs."""
        data, owned = next((data for data in pools().values() if data["type"] == STANDARD), None), self.session.avatar.get("items", {})
        if data and owned.get(str(data["currency"]), 0) + owned.get(str(data.get("exchangeCurrency", 0)), 0) < data["currencyNum"]:
            self.session.rewards.give(Quest={(data["currency"], None): data["currencyNum"]})

    def pay(self, data, times, leaves):
        items, owned, price = self.session.rewards, self.session.avatar.get("items", {}), data["currencyNum"] * times
        cheaper = data["type"] == STANDARD and times == DECK and self.state.get("cheaper", CHEAPER)
        if cheaper:
            price = round(price * DISCOUNT)
        price -= leaves // LEAVES
        charm, other = data["currency"], data.get("exchangeCurrency", 0)  # those of an event, and the ones that are as good
        first = min(price, owned.get(str(charm), 0))
        if price < 0 or leaves % LEAVES or price - first > owned.get(str(other), 0) or not items.pay(LEAF, leaves):
            return False
        if cheaper:
            self.state["cheaper"] = cheaper - 1
        return items.pay(charm, first) and (price == first or items.pay(other, price - first))

    def mythic(self, pool, kind):
        """The card of the mythic character that comes with this draw, if there is one."""
        counts, name = self.state.setdefault("counts", {}), str(kind if kind in (STANDARD, LIMITED) else pool)
        early = kind == STANDARD and self.state.get("newbie", True)  # a new player gets the first one within 30 draws
        if kind == STANDARD:
            self.state["choice"] = self.state.get("choice", 0) + 1
        count = counts.get(name, 1)
        if random.random() >= rewards.entry("NewbieNormalSSRWeight" if early else "GachaSSRWeightData", count).get("weight", 1):
            counts[name] = count + 1
            return None
        counts[name] = 1
        if early:
            self.state["newbie"] = False
        return random.choice([key for key, card in cards(pool).items() if card["tier"] == MYTHIC])

    def again(self, item, energy):
        """Everybody has all characters. For another one he gets the character's Light Crystal, as long as the Talent Tree can use
        it, and Fortuna Crystals (18 for a legendary one in the recording; 36 for a mythic one is our guess)."""
        role = self.role(item)
        useful = role in characters.everybody() and relics.crystal(role) and self.session.relics.wanted(role) > 0
        return {**({relics.crystal(role): 1} if useful else {}), FORTUNA_CRYSTAL: energy}

    def unpack(self, pool, pack):
        """What is in a random pack: (item, number)."""
        weights = rewards.entry("GachaRandomGridWeight", pack)["tierWeights"]
        found = [thing for thing in rewards.entry("GachaRandomGridData", pack).values() if weights.get(str(thing["tier"]))]
        found = [*filter(self.wanted, found)] or found  # who has everything gets something again
        tiers = sorted({thing["tier"] for thing in found})
        tier = random.choices(tiers, [weights[str(tier)] for tier in tiers])[0]
        thing = random.choice([thing for thing in found if thing["tier"] == tier])
        return self.item(pool, thing), thing["itemNum"]

    def part(self, card):
        """An illustration has nine parts. A card for it shows one of them, and each time it does, the chance of this part
        halves. Returns [the part, what comes with it, what the player gets because he had it already]."""
        parts = {part: data for part, data in rewards.entry("GachaTreasureCardData", card).items() if int(part) > 0}
        weights = self.state.setdefault("parts", {}).setdefault(str(card), {})
        part = random.choices([*parts], [weights.get(part, data["partWeight"]) for part, data in parts.items()])[0]
        more = {str(BRIGHT_DUST): 50} if part in weights else {}
        weights[part] = max(1, weights.get(part, parts[part]["partWeight"]) // 2)
        self.session.set_attr(self.session.avatar_id, ["Gacha_treasureCardWeightData", card], rewards.numbers(weights))
        return [int(part), parts[part]["partItems"], more]

    def complete(self, card):
        return len(self.state.get("parts", {}).get(str(card), {})) == len(rewards.entry("GachaTreasureCardData", card)) - 1 > 0

    def claim(self, card):
        """The reward for a complete illustration (part -1): cosmetics, and a card for duels. (The names of the rewards are
        those of RoleAddSrcCls in UConst; the client shows them as RewardSourceData says.)"""
        whole = rewards.entry("GachaTreasureCardData", card).get("-1", {})
        if self.complete(card) and self.once("cards", "Gacha_cardRewardData", card):
            self.session.rewards.give(GachaCardSelf={(int(item), None): number for item, number in whole["partItems"].items()},
                                      GachaCardDC={(whole["dcItem"], None): 1} if "dcItem" in whole else {})

    def claim_all(self, pool):
        """The reward for all illustrations of a pool."""
        data = pools().get(pool, {})
        if data.get("treasureCards") and all(map(self.complete, data["treasureCards"])) and self.once("pools", "Gacha_poolCollectReward", pool):
            self.session.rewards.give(GachaCardCollect={(int(item), None): number for item, number in data["collectItems"].items()})

    def once(self, name, prop, key):
        """Note that the player has had a reward. False if he had it already."""
        had = self.state.setdefault(name, {})
        if str(key) in had:
            return False
        had[str(key)] = True
        self.session.set_attr(self.session.avatar_id, [prop, key], True)
        return True

    def choose(self, item):
        """The mythic character of the player's choice."""
        mythics = {card.get("itemID") for pool, data in pools().items() if data["type"] == STANDARD for card in cards(pool).values() if card["tier"] == MYTHIC}
        if self.state.get("choice", 0) >= CHOICE and item in mythics:
            self.state["choice"] -= CHOICE
            self.session.set_props(self.session.avatar_id, self.counts())
            self.session.rewards.give(GachaSelect={(i, None): n for i, n in self.again(item, 36).items()})
