"""The Tower Archive of Bulwark Ops (docs/bulwark.md): the towers that a player has and their stars, the caches with new cards, the Bulwark Ops level
and the tasks of a week. In the client it is TowerDefenseOG.

Tables of the client: TowerExternalData (the towers), TowerDefUpgradeData (what a star costs), TowerDefenseLevelData and TowerDefenseCollectionData
(rewards), TargetListenData (what the tasks count). The numbers here are those of its TowerCommonData, and of TowerDefGachaWeightData, which the
client only loads when the page of a cache opens."""
import random

import bounties
import combat
import gate

LUCKY, TIMES = 0.25, {2: 75, 3: 15, 4: 7, 5: 3}  # how often one can choose a card for more of it, and how many times it is then (weights)
CARDS = 3  # in a cache
# What each of them is, for a Research Cache and an advanced one: the weights of the rarities from 2 on, how many cards then, and one of the three
# has at least this place in the list (TowerDefGachaWeightData)
CACHES = {1: ((74, 20, 5, 1), ((4, 9), (2, 5), (1, 3), (1, 1)), 1), 2: ((30, 45, 20, 5), ((10, 25), (6, 12), (2, 6), (1, 2)), 2)}
FRAGMENTS = 100  # for an Advanced Research Cache
MORE, EACH, MOST = "Tower_Levelend", 1000, 15000  # what there is after the last level, for so much XP; XP in a week
FINISHED = 250  # XP for a stage, or for three rounds of the endless one
SIMPLE, ADVANCED = 1, 2  # treasureType
PAGES = {35001: range(502001, 502006), 35002: range(502006, 502011)}  # entranceID: its tasks (TowerDefenseEndlessChallengeData)
STARS = 4
DONE, REWARDED = -1, -2  # UConst.LMTaskState. Until then the client gets how far he is
FULL = 500000  # the task for all others of the collection
CLASSES = "towerDefenseExp", "TDTreasureProgress", "towerDefenseTreasure", "towerDefenseCard"  # ItemTypeData


def table(name):
    return combat.table(name)


def published():
    return {int(group): data for group, data in table("TowerExternalData").items() if not data["notPublished"]}


def costs(group):
    """(cards for the next star, fragments that it gives, fragments for a card too many), for each star."""
    data = table("TowerDefUpgradeData")[str(table("TowerExternalData")[str(group)]["rarity"])]
    return data["upgradeCostCnt"], data["upgradeCnt"], data["overflowCnt"]


def draw(kind):
    """The cards of a cache: [[tower, how many]]."""
    weights, counts, least = CACHES[kind]
    picks, towers = random.choices(range(len(weights)), weights, k=CARDS), published()
    if max(picks) < least:
        picks[random.randrange(CARDS)] = least
    return [[random.choice([group for group, tower in towers.items() if tower["rarity"] == pick + 2]), random.randint(*counts[pick])]
            for pick in picks]


def tasks():
    """Those of a week, for rounds that he holds out: {task: its rule (TargetListenData)}."""
    return {number: rule for number in (*range(501001, 501004), *range(502001, 502011)) if (rule := table("TargetListenData").get(str(number)))}


def reward(task):
    """For so many rounds in all (501001 and on), or for a round of the endless stage: 502001 to 502005 for one player, then for a fireteam."""
    return f"Tower_Weekly_Task{task - 501000}" if task < 502000 else f"Tower_Endless{(task - 502001) % 5 + 1}"


class Archive:
    """That of a session's player. Saved in avatar["towers"]."""
    def __init__(self, session):
        self.session, self.cards = session, None  # cards: those of which he has to choose one

    def state(self):
        state = self.session.avatar.setdefault("towers", {
            "stars": {str(group): 1 for group, data in published().items() if data["isInitial"]},  # the best star that he has of a tower
            "cards": {}, "caches": {}, "fragments": 0,  # tower -> star -> how many; kind -> how many
            "xp": 0, "rewarded": 0, "open": [], "more": 0,  # rewards of levels: how far they are counted, which wait, how many after the last
            "week": 0, "tasks": {}, "earned": 0, "collected": []})
        if state["week"] != bounties.week():
            state.update(week=bounties.week(), tasks={}, earned=0)
        return state

    # ---- for the client ----
    def props(self):
        """For the login."""
        return {"TowerDefenseOG_" + name: value for name, value in self.shown().items()} if published() else {}

    def shown(self):
        state, levels = self.state(), len(table("TowerDefenseLevelData"))
        level = min(levels, state["xp"] // EACH)
        return {"towerData": {int(group): star for group, star in state["stars"].items()},
                "towerBag": {int(group): {int(star): count for star, count in cards.items()} for group, cards in state["cards"].items()},
                "treasureCnt": {kind: state["caches"].get(str(kind), 0) for kind in (SIMPLE, ADVANCED)}, "gTreasureProgress": state["fragments"],
                "level": level, "exp": state["xp"] - level * EACH, "totalExp": state["earned"], "maxExp": MOST,
                "levelReward": list(state["open"]), "levelRepeatReward": state["more"], "weeklyTask": self.tasks(),
                "towerCollection": self.collection()}

    def tasks(self):
        return {int(task): value for task, value in self.state()["tasks"].items()}

    def collection(self):
        state, found = self.state(), {}
        for task in table("TowerDefenseCollectionData"):
            most = table("TargetListenData").get(task, {}).get("targetValue", 0)
            if int(task) != FULL:
                found[int(task)] = REWARDED if task in state["collected"] else DONE if len(state["stars"]) >= most else len(state["stars"])
        found[FULL] = REWARDED if str(FULL) in state["collected"] else DONE if all(value == REWARDED for value in found.values()) else 0
        return found

    def tell(self, *names):
        """What has changed. The page only looks at a map or a list again when something in it changes, not when there is another one."""
        gate.DB.save()
        session, me, shown = self.session, self.session.avatar_id, self.shown()
        for name in names:
            prop, value = "TowerDefenseOG_" + name, shown[name]
            if isinstance(value, dict) and value:
                session.set_map(me, prop, value)
            elif isinstance(value, list) and value:  # all but the last one at once
                session.set_props(me, {prop: value[:-1]})
                session.list_append(me, prop, value[-1])
            else:
                session.set_props(me, {prop: value})

    # ---- what he gets ----
    def receive(self, item, number):
        """Something of it in a reward."""
        data, state = table("ItemData").get(str(item), {}), self.state()
        cls, inside = table("ItemTypeData").get(str(data.get("itemType")), {}).get("itemClass"), data.get("clsParam") or {}
        if cls == "towerDefenseExp":
            self.learn(number)
        elif cls == "TDTreasureProgress":
            self.collect(number)
            self.tell("gTreasureProgress", "treasureCnt")
        elif cls == "towerDefenseTreasure":
            kind = str(inside["treasureType"])
            state["caches"][kind] = state["caches"].get(kind, 0) + number
            self.tell("treasureCnt")
        elif cls == "towerDefenseCard":
            self.add(inside["towerID"], number)
            self.tell("towerData", "towerBag", "towerCollection", "gTreasureProgress", "treasureCnt")

    def collect(self, fragments):
        state = self.state()
        state["fragments"] += fragments
        kind = str(ADVANCED)
        state["caches"][kind] = state["caches"].get(kind, 0) + state["fragments"] // FRAGMENTS
        state["fragments"] %= FRAGMENTS

    def add(self, group, number):
        """New cards of a tower. The first one unlocks it. With all stars they become fragments; gives how many."""
        state, key = self.state(), str(group)
        if state["stars"].setdefault(key, 1) >= STARS:
            more = number * costs(group)[2]
            self.collect(more)
            return more
        cards = state["cards"].setdefault(key, {})
        cards["1"] = cards.get("1", 0) + number
        return 0

    def learn(self, xp):
        """XP for the Bulwark Ops level, up to so much in a week."""
        state, levels = self.state(), len(table("TowerDefenseLevelData"))
        xp = min(xp, MOST - state["earned"])
        state["earned"] += xp
        state["xp"] += xp
        while state["rewarded"] < state["xp"] // EACH:
            state["rewarded"] += 1
            if state["rewarded"] <= levels:
                state["open"].append(state["rewarded"])
            else:
                state["more"] += 1
        self.tell("level", "exp", "totalExp", "levelReward", "levelRepeatReward")

    def round(self, gameplay, number):
        """A round of a stage is over: what counts it (TargetListenData)."""
        state = self.state()
        for task, rule in tasks().items():
            asks, had = rule["condition"], state["tasks"].get(str(task), 0)
            if had >= 0 and gameplay in asks.get("gameplayID", ()) and number >= asks.get("round", 0):
                state["tasks"][str(task)] = had + 1 if had + 1 < rule["targetValue"] else DONE
        self.tell("weeklyTask")

    # ---- what he does ----
    def open(self, kind):
        """A cache. Sometimes he can choose one of the cards, and gets more of it."""
        state = self.state()
        if self.cards or state["caches"].get(str(kind), 0) < 1:
            return
        state["caches"][str(kind)] -= 1
        self.tell("treasureCnt")
        cards = draw(kind)
        if random.random() < LUCKY:
            self.cards = cards
            self.session.set_props(self.session.avatar_id, {"TowerDefenseOG_curGachaResult": cards})
        else:
            self.take(cards, -1, -1)

    def choose(self, index):
        if self.cards and 0 <= index < len(self.cards):
            cards, self.cards = self.cards, None
            times = random.choices([*TIMES], TIMES.values())[0]
            cards[index][1] *= times
            for number in reversed(range(len(cards))):  # another list in its place would open the page with the cards again
                self.session.list_pop(self.session.avatar_id, "TowerDefenseOG_curGachaResult", number)
            self.take(cards, index, times)

    def take(self, cards, index, times):
        over = [self.add(group, number) for group, number in cards]
        self.session.log(f"archive: cards {cards}, card {index} {times} times, {over} fragments")
        self.session.entity_call("TowerDefense.ChoseGachaLuckyIndexRes", index, times, cards, over, eid=self.session.avatar_id)
        self.tell("towerData", "towerBag", "towerCollection", "gTreasureProgress", "treasureCnt")

    def rise(self, group, star):
        """Some cards with so many stars become one with one more. The first one makes the tower better. False if he has too few."""
        state, key = self.state(), str(group)
        cards = state["cards"].get(key, {})
        if not 1 <= star < STARS or cards.get(str(star), 0) < costs(group)[0][star - 1]:
            return False
        cards[str(star)] -= costs(group)[0][star - 1]
        cards[str(star + 1)] = cards.get(str(star + 1), 0) + 1
        state["stars"][key] = max(state["stars"][key], star + 1)
        self.collect(costs(group)[1][star - 1])
        return True

    def ascend(self, group, star):
        if self.rise(group, star):
            state = self.state()
            for one in star, star + 1:  # the client shows the new card when it hears of it alone
                self.session.set_attr(self.session.avatar_id, ["TowerDefenseOG_towerBag", group, one], state["cards"][str(group)][str(one)])
            self.session.set_attr(self.session.avatar_id, ["TowerDefenseOG_towerData", group], state["stars"][str(group)])
            self.tell("gTreasureProgress", "treasureCnt")

    def ascend_all(self):
        risen = {}
        for group in [int(key) for key in self.state()["cards"]]:
            for star in range(1, STARS):
                while self.rise(group, star):
                    risen[group] = star + 1
        self.tell("towerData", "towerBag", "gTreasureProgress", "treasureCnt")
        self.session.entity_call("TowerDefenseOG.TowerUpgradeAllCB", risen, eid=self.session.avatar_id)

    def level_reward(self, level=None):
        """That of a level, or all that wait."""
        state = self.state()
        levels = [one for one in state["open"] if level in (None, one)]
        state["open"] = [one for one in state["open"] if one not in levels]
        found = [table("TowerDefenseLevelData")[str(one)]["rewardID"] for one in levels]
        if not levels or level is None:
            found += [MORE] * state["more"]
            state["more"] = 0
        self.give(found)
        self.tell("levelReward", "levelRepeatReward")

    def task_reward(self, task):
        """That of a task of the week, or all for the rounds of the endless stage of a page."""
        state = self.state()
        ready = [int(one) for one, value in state["tasks"].items() if value == DONE and (int(one) == task or int(one) in PAGES.get(task, ()))]
        state["tasks"].update({str(one): REWARDED for one in ready})
        self.give([reward(one) for one in ready])
        self.tell("weeklyTask")

    def collection_reward(self, task):
        """0: all of them."""
        ready = [str(one) for one, value in self.collection().items() if value == DONE and task in (0, one)]
        self.state()["collected"] += ready
        self.give([table("TowerDefenseCollectionData")[one]["rewardID"] for one in ready])
        self.tell("towerCollection")

    def give(self, found):
        if found:
            self.session.rewards.give(*found)


class Handlers:
    """What the client asks for."""
    def cs_TowerDefenseOG__OpenTreasure(self, eid, kind, *rest):
        self.archive.open(kind)

    def cs_TowerDefenseOG__ChoseGachaLuckyIndex(self, eid, index, *rest):
        self.archive.choose(index)

    def cs_TowerDefenseOG__TowerUpgrade(self, eid, group, star, *rest):
        self.archive.ascend(group, star)

    def cs_TowerDefenseOG__TowerUpgradeAll(self, eid, *rest):
        self.archive.ascend_all()

    def cs_TowerDefenseOG__GiveLevelReward(self, eid, level, *rest):
        self.archive.level_reward(level)

    def cs_TowerDefenseOG__GiveAllLevelReward(self, eid, *rest):
        self.archive.level_reward()

    def cs_TowerDefenseOG__GiveWeeklyTaskReward(self, eid, task, *rest):
        self.archive.task_reward(task)

    def cs_TowerDefenseOG__GiveTowerCollectionReward(self, eid, task, *rest):
        self.archive.collection_reward(task)
