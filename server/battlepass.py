"""The battle pass: its quests, its XP and the rewards of its two rows (Ghost menu, docs/season.md).

Tables of the client: BattlePassSeasonData (the passes: two in a season), BattlePassRewardData (the rewards of the 50 levels),
BattlePassTaskData (the quests: weekly ones, and those of the whole act) and TargetListenData (what a quest waits for).

The client works out the level from the XP, a hundred for each. Property taskData says how often a quest's reward can be claimed; -1: it has
been, for good. A weekly quest begins anew each time it is finished (weekTaskRecived: how often it was claimed this week).
The premium row was sold for money: here it costs Lumia Leaves (PRICES). See season.py for what the server does not have yet; quests that wait for it stay open."""
import functools
import time

import bounties
import combat
import draws
import gate
import handbook
import hotfix
import season

ACT, WEEKLY = 0, 1  # BattlePassTools.TaskType: Challenge ("Act Quests"), Weekly
XP = 100  # for a level (BattlePassConstantData.Levelupexp)
WEEK_XP = 1200  # more for each week of an act. Ours: a recording had 10800, in the ninth week of its act
CLAIMED = -1
NORMAL, ADV, S_ADV = 0, 1, 2  # UConst.BattlePassState: no premium pass, the premium one, and the collection, which has sAdvRewards as well
UPGRADE = "upgrade"  # from the premium pass to the collection
PRICES = {ADV: 500, S_ADV: 1000, UPGRADE: 500}  # in Lumia Leaves. Ours. What is not in here is not for sale
SELLS = {"premiumSell": ADV, "collectionSell": S_ADV, "diffSell": UPGRADE}  # BattlePassSeasonData: what the client calls them when it buys
LACK_MONEY, BUY_LIMIT, OFF_SALE = 4, 7, 8  # UConst.ShopCenterErrorEnum


def act():
    """(the pass of these weeks, since when). Each season has two acts."""
    passes = sorted(int(key) for key, row in combat.table("BattlePassSeasonData").items() if row.get("seasonID") == gate.SEASON)
    row = combat.table("SeasonData").get(str(gate.SEASON), {})
    if len(passes) < 2 or "partTwoTime" not in row:
        return gate.SEASON_PASS, time.time()
    begins = [season.moment(row[name]) for name in ("startTime", "partTwoTime")]
    later = time.time() >= begins[1]
    return passes[later], begins[later]


def number():
    return act()[0]


def limit():
    """How much XP the weekly quests can have given in this act by now."""
    return WEEK_XP * max(1, bounties.week() - (int(act()[1] - 4 * 3600) // 86400 - 4) // 7 + 1)


@functools.lru_cache(None)
def quests():
    return {int(quest): row for quest, row in combat.table("BattlePassTaskData").items()}


def levels():
    return combat.table("BattlePassRewardData").get(str(number()), {})


def goods():
    """What is sold of this pass: {the client's number for it: ADV, S_ADV or UPGRADE}."""
    row = combat.table("BattlePassSeasonData").get(str(number()), {})
    return {row[name]: kind for name, kind in SELLS.items() if name in row}


def level_cost():
    """What a level costs, as the client says: (the currency, how many). None without that table."""
    for cost in combat.table("CostData").get("bp_level_up", {}).get("currencyConsume") or ():
        return int(cost["currency"]), cost["currencyNum"]


class BattlePass:
    """That of a session's player. Saved in avatar["pass"]: its number (id), his XP (exp) and that of the weekly quests (gained), whether he has seen
    the poster, how far his quests are (counts), how often their rewards can be claimed (ready) and were claimed this week (rounds), and the
    levels whose reward waits for him (free); full: the chests for levels above the last one. The premium pass: which one he has (adv), the levels
    whose reward waits (paid), its own chests (more), and what the client has shown him of it: that the row is
    open (shown), and the screen for the pass that he has (screen)."""
    def __init__(self, session):
        self.session = session
        self.priced = False  # the client knows our prices

    def state(self):
        state = self.session.avatar.setdefault("pass", {})
        if state.get("id") != number():
            state.clear()
            state.update(id=number(), exp=0, gained=0, week=bounties.week(), poster=False, counts={}, ready={}, rounds={}, free=[], full=0)
        for name, value in dict(adv=NORMAL, paid=[], more=0, shown=False, screen=NORMAL).items():  # not in what was saved before it was for sale
            state.setdefault(name, value)
        if state["week"] != bounties.week():  # what can be claimed stays; that is ours
            weekly = {str(quest) for quest, row in quests().items() if row["type"] == WEEKLY}
            state.update(week=bounties.week(), rounds={}, counts={quest: n for quest, n in state["counts"].items() if quest not in weekly})
        return state

    def level(self):
        return self.state()["exp"] // XP

    def props(self):
        """For the login, and when a new week or a new pass begins."""
        state = self.state()
        found = {"seasonID": state["id"], "exp": state["exp"], "level": self.level(), "weekExp": state["gained"], "weekExpLimit": limit(),
                 "posterShow": state["poster"], "freeReward": list(state["free"]), "advReward": list(state["paid"]), "advState": state["adv"],
                 "advUnlockShow": state["shown"], "shopUnlockState": state["screen"],
                 "fullLvRewardCounts": state["full"], "fullLvAdvRewardCounts": state["more"],
                 "weekTaskRecived": {int(quest): n for quest, n in state["rounds"].items()},
                 "targetData": {quest: state["counts"].get(str(quest), 0) for quest in quests()},
                 "taskData": {quest: state["ready"].get(str(quest), 0) for quest in quests()}}
        return {"Seasonpass_" + name: value for name, value in found.items()} if quests() else {}

    def tell(self, **props):
        self.session.set_props(self.session.avatar_id, {"Seasonpass_" + name: value for name, value in props.items()})

    def change(self, name, quest, value):
        self.session.set_attr(self.session.avatar_id, ["Seasonpass_" + name, quest], value, gate.PROP_INT)

    def tick(self):
        """Now and then: a week or an act can end while he plays."""
        if not self.priced:
            self.priced = True
            hotfix.send(self.session, hotfix.prices({key: PRICES[kind] for key, kind in goods().items() if kind in PRICES}))
        before = self.session.avatar.get("pass", {})
        before = before.get("id"), before.get("week")
        state = self.state()
        if before != (state["id"], state["week"]):
            gate.DB.save()
            self.session.set_props(self.session.avatar_id, self.props())

    # ---- the quests ----
    def happened(self, event, times=1, **facts):
        """Something that quests may wait for."""
        state = self.state()
        for quest, row in quests().items():
            want, key = handbook.wanted(quest), str(quest)
            over = row["type"] == ACT and state["ready"].get(key)
            if over or want.get("listenEvent") != event or not season.fits(facts, want.get("condition") or {}):
                continue
            count, goal = state["counts"].get(key, 0) + times, want.get("targetValue", 1)
            if count >= goal:
                done, left = (1, goal) if row["type"] == ACT else divmod(count, goal)
                state["ready"][key], count = state["ready"].get(key, 0) + done, left
                self.session.log(f"battle pass: quest {quest} is finished")
            state["counts"][key] = count
            gate.DB.save()
            self.change("targetData", quest, count)
            if state["ready"].get(key):
                self.change("taskData", quest, state["ready"][key])

    def claim(self, kind):
        """The rewards of all finished quests of a kind."""
        state, found = self.state(), []
        for quest, row in quests().items():
            key, times = str(quest), state["ready"].get(str(quest), 0)
            if row["type"] != kind or times <= 0:
                continue
            found += [row["rewardID"]] * times
            state["ready"][key] = CLAIMED if kind == ACT else 0
            if kind == WEEKLY:
                state["rounds"][key] = state["rounds"].get(key, 0) + times
                self.change("weekTaskRecived", quest, state["rounds"][key])
            self.change("taskData", quest, state["ready"][key])
        gate.DB.save()
        if found:
            self.session.rewards.give(*found)

    # ---- the levels ----
    def learn(self, item, more):
        """Battle Pass XP. There are two items for it: what comes from the weekly quests has a limit."""
        state = self.state()
        if (combat.table("ItemData").get(str(item), {}).get("clsParam") or {}).get("weekLimit", 1):
            more = min(more, max(0, limit() - state["gained"]))
            state["gained"] += more
        self.gain(more)

    def gain(self, more):
        """So much XP, and the levels that come with it."""
        state = self.state()
        before, chests, more_chests = self.level(), state["full"], state["more"]
        state["exp"] += more
        now = self.level()
        for level in range(before + 1, now + 1):
            if "FreeReward" in levels().get(str(level), {}):
                state["free"].append(level)
                self.session.list_append(self.session.avatar_id, "Seasonpass_freeReward", level)
            elif level > len(levels()):
                state["full"] += 1
        if state["adv"]:
            self.paid_row(before + 1, now)
        gate.DB.save()
        self.tell(exp=state["exp"], weekExp=state["gained"], **({"level": now} if now != before else {}),
                  **({"fullLvRewardCounts": state["full"]} if state["full"] != chests else {}),
                  **({"fullLvAdvRewardCounts": state["more"]} if state["more"] != more_chests else {}))
        self.session.season.check()

    def paid_row(self, first, last):
        """He has reached these levels, and has the premium pass."""
        state = self.state()
        for level in range(first, last + 1):
            if "UpgradeReward" in levels().get(str(level), {}):
                state["paid"].append(level)
                self.session.list_append(self.session.avatar_id, "Seasonpass_advReward", level)
            elif level > len(levels()):
                state["more"] += 1

    def claim_levels(self, *, chests_only=False):
        state, row = self.state(), combat.table("BattlePassSeasonData")[str(number())]
        found = [row["seasonChestRewards"]] * state["full"] + [row.get("advSeasonChestRewards")] * state["more"]
        for name, prop, reward in () if chests_only else (("free", "freeReward", "FreeReward"), ("paid", "advReward", "UpgradeReward")):
            found += [levels()[str(level)][reward] for level in state[name]]
            while state[name]:
                state[name].pop()
                self.session.list_pop(self.session.avatar_id, "Seasonpass_" + prop, len(state[name]))
        for name, prop in ("full", "fullLvRewardCounts"), ("more", "fullLvAdvRewardCounts"):
            if state[name]:
                state[name] = 0
                self.tell(**{prop: 0})
        gate.DB.save()
        if found:
            self.session.rewards.give(*found)

    def seen(self):
        """He has seen the poster of this pass."""
        self.state()["poster"] = True
        gate.DB.save()
        self.tell(posterShow=True)

    # ---- the premium pass ----
    def buy(self, key):
        """He buys it with Lumia Leaves. The levels that he has reached already give their premium reward as well; that is ours."""
        state, kind = self.state(), goods()[key]
        price, wrong = PRICES.get(kind), None
        if state["adv"] != (ADV if kind == UPGRADE else NORMAL):
            wrong = BUY_LIMIT
        elif price is None:
            wrong = OFF_SALE
        elif not self.session.rewards.pay(draws.LEAF, price):
            wrong = LACK_MONEY
        self.session.log(f"battle pass: {kind} for {price} Lumia Leaves" + (f" refused ({wrong})" if wrong else ""))
        if wrong:
            self.session.entity_call("ShopCenter.BuyResult", 0, 1, False, wrong, eid=self.session.avatar_id)  # says why
            return
        if not state["adv"]:
            self.paid_row(1, self.level())
        state["adv"] = ADV if kind == ADV else S_ADV
        gate.DB.save()
        self.tell(fullLvAdvRewardCounts=state["more"])
        self.tell(advState=state["adv"])  # last: the page shows now what is open
        extra = combat.table("BattlePassSeasonData")[str(state["id"])].get("sAdvRewards")
        if state["adv"] == S_ADV and extra:
            self.session.rewards.give(extra)

    def buy_levels(self, number):
        """BUY RANK: so many levels more, up to the last one of the table. The XP for them does not count for the week."""
        cost, wrong = level_cost(), None
        if not isinstance(number, int) or not 0 < number <= len(levels()) - self.level():
            wrong = BUY_LIMIT
        elif not cost:
            wrong = OFF_SALE
        elif not self.session.rewards.pay(cost[0], cost[1] * number):
            wrong = LACK_MONEY
        self.session.log(f"battle pass: {number} levels" + (f" refused ({wrong})" if wrong else f" for {cost[1] * number} x item {cost[0]}"))
        if wrong:
            self.session.entity_call("ShopCenter.BuyResult", 0, 1, False, wrong, eid=self.session.avatar_id)
        else:
            self.gain(number * XP)

    def shown(self):
        """He has seen that the premium row is open."""
        self.state()["shown"] = True
        gate.DB.save()
        self.tell(advUnlockShow=True)

    def screen(self, kind):
        """He has seen the screen that says which pass he has now. Without this it comes back each time that the page opens."""
        self.state()["screen"] = kind
        gate.DB.save()
        self.tell(shopUnlockState=kind)


class Handlers:
    """The client's calls about the battle pass, for GateSession."""
    def cs_Seasonpass__PosterShowed(self, eid, *rest):
        self.battlepass.seen()

    def cs_Seasonpass__ReceiveAllTaskReward(self, eid, kind, *rest):
        self.battlepass.claim(kind)

    def cs_Seasonpass__ReceiveRewardAll(self, eid, *rest):
        self.battlepass.claim_levels()

    def cs_Seasonpass__ReceiveFullReward(self, eid, *rest):
        self.battlepass.claim_levels(chests_only=True)

    def cs_Seasonpass__BuyLevel(self, eid, number, *rest):
        self.battlepass.buy_levels(number)

    def cs_Seasonpass__SetAdvUnlockShow(self, eid, *rest):
        self.battlepass.shown()

    def cs_Seasonpass__SetShopUnlockState(self, eid, kind, *rest):
        self.battlepass.screen(kind)

    def cs_Recharge__CheckRechargeValid(self, eid, key, *rest):
        """The client asks this before it opens the payment (RechargeComponent._SendPaymentRequest), and goes on only after RechargeValidBack.
        That never comes here: nothing is sold for money."""
        if str(key) in goods():
            self.battlepass.buy(str(key))
