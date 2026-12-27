"""Synthesis (Inventory > Synthesis, docs/upgrades.md): the player makes something out of materials, such as the catalyst of an exotic weapon out of
what the Legendary Campaign gives him.

Tables of the client: ItemComposeData (what comes out of what, the price, and how often in a week, a month or at all) and ComposeMaterialData (for
some of them the price goes up with each one). Saved in avatar["made"]."""
import collections

import combat
import gate
import rewards
import shops

# UConst.ComposeCountType: how often he may (countType, limitNum), and when the price goes back down (resetType)
SPAN = {1: "life", 2: "month", 3: "week"}
PERIOD = {1: shops.LIFE, 2: shops.MONTH, 3: shops.WEEK}
MOST = 999  # at once


def recipe(number):
    return combat.table("ItemComposeData").get(str(number), {})


def price(number, nth):
    """What the nth one costs: {item: how many}"""
    row, steps = recipe(number), combat.table("ComposeMaterialData").get(str(number), {})
    step = steps.get(str(max((int(times) for times in steps if int(times) <= nth), default=0)), row)
    cost = collections.Counter({row[f"cost{n}"]: step.get(f"costNum{n}", row.get(f"costNum{n}", 0)) for n in range(1, 5) if row.get(f"cost{n}")})
    if "costCurrency" in row:
        cost[row["costCurrency"]] += row["costCurrencyNum"]
    return cost


class Synthesis:
    """That of a session's player."""
    def __init__(self, session):
        self.session = session

    def made(self, number, span):
        """How many he has made since the life, the month or the week began."""
        many, when = self.session.avatar.get("made", {}).get(str(number), {}).get(SPAN.get(span), (0, 0))
        return many if span in SPAN and when == shops.period(PERIOD[span]) else 0

    def props(self):
        """For the login: the counts for the limits, and those for the prices (RT)."""
        found = {f"Item_{name}Compose{kind}Record": {} for name in SPAN.values() for kind in ("", "RT")}
        for number in map(int, self.session.avatar.get("made", {})):
            for name, times in self.counts(number).items():
                found[name][number] = times
        return found

    def counts(self, number):
        """What the client wants to know of one of them: {property: how many}. As recorded: always how many ever, and what the recipe asks for."""
        row = recipe(number)
        spans = {("Item_{}ComposeRecord", 1), ("Item_{}ComposeRecord", row.get("countType")), ("Item_{}ComposeRTRecord", row.get("resetType"))}
        return {name.format(SPAN[span]): self.made(number, span) for name, span in spans if span in SPAN and self.made(number, span)}

    def make(self, number, many):
        session, row = self.session, recipe(number)
        if not row or not 0 < many <= MOST or not rewards.fits(row["composeItemID"]):
            return
        if "unlockCond" in row and not session.conditions.unlocked(row["unlockCond"]):
            return
        if row.get("countType") in SPAN and self.made(number, row["countType"]) + many > row["limitNum"]:
            return
        before = self.made(number, row.get("resetType", 1))
        if not session.rewards.spend(sum((price(number, before + nth) for nth in range(1, many + 1)), collections.Counter())):
            return
        counts = session.avatar.setdefault("made", {}).setdefault(str(number), {})
        for span, name in SPAN.items():
            counts[name] = [self.made(number, span) + many, shops.period(PERIOD[span])]
        for name, times in self.counts(number).items():
            session.set_attr(session.avatar_id, [name, number], times)
        gate.DB.save()
        session.rewards.give(ComposeItem={(row["composeItemID"], row.get("equipLv")): many})  # UConst.RoleAddSrc
        session.log(f"synthesis: {many} x {row['composeItemID']}")


class Handlers:
    """The client's call about the page, for GateSession."""
    def cs_ItemCompose__ComposeItemNew(self, eid, number, item, many, *rest):
        self.synthesis.make(number, many)
