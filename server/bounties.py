"""The bounties: small tasks with a reward each, on the board in Haven and in the Ghost menu (docs/bounties.md).

Tables of the client: BountyTypeData (the two kinds: how many there are, for how many days, and what one gives), BountyTaskData
(groups of bounties: how likely each is, and from which team level on), TargetListenData (what a bounty waits for, and how
often), BountyCondStringData (what its insertCond can be, such as an element), BountyWeekRewardData, and BountySeasonRewardData
(the levels of the reputation).

The client works out what it shows from the player's properties (BountyComponent). Which bounties the live server chose is not
known: the recordings have none. PICKED is ours, and so is that only those come which this server can count."""
import functools
import math
import random
import time

import combat
import enemies
import gate
import rewards

HIGH, COMMON = 1, 2  # the kinds: high-value ones, and common ones
PRACTICE = {str(HIGH): 10, str(COMMON): 3}  # proficiency for who he is, as in the recordings
# The groups they are taken from: one for each high-value bounty of a day (the next one if there is nothing left in the first), and
# all of the common ones together
PICKED = {HIGH: (("101",), ("102",), ("201",), ("202", "999")), COMMON: (("9997", "9998", "9999"),)}
WEAPON, ABILITY, MELEE = 1, 2, 1  # damageType, damageType, skillSlot
STRIKE, ADVENTURES = 8, 1  # gamePlayType, and the gamePlayGroup it is in: ADVENTURE in the menu (ActivityGroupData)
DAY = 86400


def table(name):
    return combat.table("Bounty" + name)


def wanted(task):
    return combat.table("TargetListenData").get(str(task), {})


def parts(task):
    """What counts for this bounty. A few of them have several, and one is enough: "any strike, or ..."."""
    return [wanted(part) for part in wanted(task).get("subTargets", {})] or [wanted(task)]


def left_of_day():
    """Seconds until the next day begins (rewards.today)."""
    return DAY - (time.time() - 4 * 3600) % DAY


def week():
    """The number of the week. It begins on Monday at 4:00 (SystemScheduleControlData: bounty_weekly)."""
    return (rewards.today() - 4) // 7


# ---- what happens: which facts there are about it, and so which conditions of a bounty can be checked ----
KILL = {"monsterType", "hitWeak", "damageType", "weaponEnergyType", "weaponType", "elementType", "roleType", "roleElementType", "skillSlot",
        "victimDebuff", "distance", "inEntityNear", "inAir"}
KNOWN = {"KillMonster": KILL, "CommonKill": KILL, "MakeDamage": KILL,  # CommonKill would count other players too
         "FastKill": KILL | {"killNum", "limitTime"}, "SingleSuperKill": KILL | {"killNum"},
         "GamePlaySucceed": {"gamePlayType", "gamePlayGroup", "roleType", "roleElementType"}}


def holds(name, want, fact):
    """Whether a condition holds."""
    if name == "distance":
        return fact >= want
    if name == "inEntityNear":  # no further away than that
        return fact <= want["Monster"]
    return name in ("killNum", "limitTime") or fact == want  # those are for Bounties.happened


@functools.lru_cache(None)
def countable(group, task):
    """Whether this server can count what the bounty waits for."""
    extra = {table("TaskData")[group][task].get("insertCond")} - {None, "none"}
    races = {*enemies.RACES.values(), None}
    for part in parts(task):
        asked = part.get("condition", {})
        if {*asked} | extra <= KNOWN.get(part.get("listenEvent"), set()) and asked.get("monsterType") in races and \
                asked.get("gamePlayType", STRIKE) == STRIKE and asked.get("gamePlayGroup", ADVENTURES) == ADVENTURES:
            return part.get("listenEvent") in KNOWN
    return False


class Bounties:
    """Those of a session's player. Saved in avatar["bounties"]: the open ones and how far he is (open), those whose reward waits
    for him (ready), the last day of each (until), its insertCond (with) and how often he can still swap it for another one (swaps);
    how many more common ones he can do today (left), and the day that this is for; how many he has done this week, and which of
    its rewards he has got (paid); and his reputation (xp), with the levels whose reward he has got."""
    def __init__(self, session):
        self.session = session
        self.last = {}  # bounty -> when he defeated the last ones, for several in a row
        self.super = 0  # how many he has defeated in this Super
        self.hurt, self.sent = False, 0.0  # whether there is damage that the client has not been told of, and when it was told last

    def state(self):
        return self.session.avatar.setdefault("bounties", {
            "open": {}, "ready": [], "until": {}, "with": {}, "swaps": {}, "left": 0, "day": 0, "week": 0, "done": 0, "paid": [], "xp": 0, "levels": []})

    # ---- which ones there are ----
    def new_day(self):
        """The bounties of today, if it is another day than the last time."""
        state, today = self.state(), rewards.today()
        if state["day"] == today or not table("TaskData"):
            return False
        for key in [key for key in state["open"] if state["until"][key] < today]:
            self.drop(key)
        for key in state["ready"]:  # a reward does not run out; ours
            state["until"][key] = max(today, state["until"][key])
        kinds, state["day"] = table("TypeData"), today
        state["left"] = kinds[str(COMMON)]["receiveNum"]
        if state["week"] != week():
            state.update(week=week(), done=0, paid=[])
        for groups in PICKED[HIGH]:
            self.add(HIGH, groups)
        self.fill()
        return True

    def fill(self):
        """As many common ones as there are at a time."""
        state, most = self.state(), table("TypeData")[str(COMMON)]["listenNum"]
        while len([key for key in [*state["open"], *state["ready"]] if key[0] == str(COMMON)]) < min(most, state["left"]):
            if not self.add(COMMON, *PICKED[COMMON]):
                break

    def add(self, kind, groups, swaps=1):
        """One more: as likely as the table says, but none that he has already."""
        state, level = self.state(), self.session.avatar.get("teamLevel", 1)
        have = {key.split("_")[4] for key in [*state["open"], *state["ready"]]}
        for few in [groups] if kind == COMMON else [[group] for group in groups]:
            choices = [{**task, "group": group, "task": number} for group in few for number, task in table("TaskData").get(group, {}).items()
                       if number not in have and task.get("unlockLevel", 0) <= level and countable(group, number)]
            if choices:
                break
        else:
            return None
        task = rewards.weighted(choices, "taskWeight")
        # what the client takes apart (BountyComponent._GenData): kind, character and priority (it does nothing with them), group, number
        key = f"{kind}_0_{len(state['open'])}_{task['group']}_{task['task']}"
        state["open"][key], state["swaps"][key] = 0, swaps
        state["until"][key] = rewards.today() + table("TypeData")[str(kind)]["remainDay"] - 1
        if task.get("insertCond", "none") != "none":
            state["with"][key] = random.choice(self.fitting(task["insertCond"], task["task"]))
        return key

    def drop(self, key):
        state = self.state()
        for name in ("open", "until", "with", "swaps"):
            state[name].pop(key, None)
        self.last.pop(key, None)

    def swap(self, key):
        """He does not like this one, and gets another one instead, for the same time. How often is ours: once."""
        state, kind, group = self.state(), int(key[0]), key.split("_")[3]
        if key not in state["open"] or state["swaps"].get(key, 0) < 1:
            return
        new = self.add(kind, next(groups for groups in PICKED[kind] if group in groups), state["swaps"][key] - 1)
        if new:
            state["until"][new] = state["until"][key]
            self.drop(key)
            gate.DB.save()
            self.tell("targetTimeData", "bountyInsertCond", "bountyRefreshNum", "listenTargets")

    def fitting(self, name, task):
        """What the insertCond of a bounty can be: of the weapons, only what one of his can do."""
        choices = [int(value) for value in table("CondStringData")[name] if int(value)]
        if name == "weaponType" or name == "elementType" and wanted(task).get("condition", {}).get("damageType") == WEAPON:
            field = {"weaponType": "gunType"}.get(name, name)
            mine = {combat.table("WeaponData").get(weapon["weaponID"], {}).get(field) for weapon in self.session.weapons.values()}
            choices = [value for value in choices if value in mine] or choices
        return choices

    # ---- what the client knows ----
    def props(self):
        """From the login on."""
        if not table("TaskData"):
            return {}
        self.new_day()
        gate.DB.save()
        return {"Bounty_" + name: value for name, value in self.all().items()}

    def all(self):
        state, today = self.state(), rewards.today()
        level, levels = self.level()
        return {"targetTimeData": {key: until - today + 1 for key, until in state["until"].items()},
                "bountyInsertCond": dict(state["with"]), "bountyRefreshNum": dict(state["swaps"]),
                "rewardTargets": list(state["ready"]), "listenTargets": dict(state["open"]),
                "leftExtraCount": state["left"], "weekFinishCount": state["done"], "weekRewardData": list(state["paid"]),
                "bountyExp": state["xp"], "bountyLevel": level, "seasonRewardData": list(state["levels"])}

    def tell(self, *names):
        """What has changed. The client looks at everything again when an entry of listenTargets or rewardTargets changes, not when
        all of it is replaced (BountyComponent.ParseData)."""
        me, values = self.session.avatar_id, {"Bounty_" + name: value for name, value in self.all().items() if name in names or not names}
        self.session.set_props(me, values)
        if values.get("Bounty_listenTargets"):
            self.session.set_map(me, "Bounty_listenTargets", values["Bounty_listenTargets"])
        elif "Bounty_listenTargets" in values:
            self.session.empty_map(me, "Bounty_listenTargets")

    def level(self):
        """The level of his reputation, and all the levels there are."""
        levels = {int(level): data["bountyExp"] for level, data in table("SeasonRewardData").get(str(gate.SEASON), {}).items()}
        return max([level for level, xp in levels.items() if xp <= self.state()["xp"]], default=0), levels

    # ---- what he does ----
    def facts(self, enemy, weak, how):
        """What the conditions of bounties may ask about a hit. how: the id of the weapon, or the number of the skill."""
        session = self.session
        role, gun = combat.table("RoleData").get(session.characters.role, {}), combat.table("WeaponData").get(how, {})
        away = math.dist(session.position, enemy.pos)
        return {"monsterType": combat.table("BasePrefab/MonsterPrefab")[enemy.prefab_id]["Property"].get("race"), "hitWeak": int(weak),
                "damageType": WEAPON if gun else ABILITY, "weaponEnergyType": gun.get("energyType"), "weaponType": gun.get("gunType"),
                "elementType": gun.get("elementType") if gun else role.get("elementType"), "roleType": role.get("roleType"),
                "roleElementType": role.get("elementType"), "skillSlot": MELEE if session.abilities.place(how) == "activeSkill_3" else None,
                "victimDebuff": int(enemy.eid in session.abilities.fires), "distance": away, "inEntityNear": away,
                "inAir": int(not session.landed)}

    def hit(self, enemy, amount, weak, how, dead):
        """He has hurt an enemy, or defeated it."""
        if not self.state()["open"]:
            return
        facts = self.facts(enemy, weak, how)
        self.happened("MakeDamage", facts, amount)
        if dead:
            self.super += self.session.abilities.place(how) == "superAbility"
            for event in ("KillMonster", "CommonKill", "FastKill", "SingleSuperKill"):
                self.happened(event, facts)

    def won(self, activity):
        """He has played an activity to its end (ActivityRuleData)."""
        role = combat.table("RoleData").get(self.session.characters.role, {})
        self.happened("GamePlaySucceed", {"gamePlayType": activity.get("gameplayType"), "gamePlayGroup": ADVENTURES,
                                          "roleType": role.get("roleType"), "roleElementType": role.get("elementType")})

    def happened(self, event, facts, amount=1):
        state, changed, done = self.state(), False, []
        for key in state["open"]:
            group, task = key.split("_")[3:]
            for part in parts(task):
                asked = dict(part.get("condition", {}))
                if key in state["with"]:
                    asked[table("TaskData")[group][task]["insertCond"]] = state["with"][key]
                if part.get("listenEvent") == event and all(holds(name, want, facts.get(name)) for name, want in asked.items()) and \
                        self.enough(key, event, asked):
                    state["open"][key] += amount
                    changed = True
                    break
            if state["open"][key] >= wanted(task).get("targetValue", 1):
                done.append(key)
        for key in done:  # it is in both for a moment: then the client says that it is done
            self.session.log(f"bounties: {key} is done")
            state["ready"].append(key)
            self.session.list_append(self.session.avatar_id, "Bounty_rewardTargets", key)
            del state["open"][key]
        if changed and event == "MakeDamage" and not done:
            self.hurt = True
        elif changed:
            gate.DB.save()
            self.tell("listenTargets")

    def tick(self, now):
        """Ten times a second. A new day can begin while he plays, or he has just finished the first mission; and the damage he does
        is told only once a second."""
        if not self.session.avatar_id or self.session.beginner:
            return
        if self.new_day():
            gate.DB.save()
            self.tell()
        elif self.hurt and now > self.sent + 1:
            self.hurt, self.sent = False, now
            self.tell("listenTargets")

    def enough(self, key, event, asked):
        """Several at once: within a few seconds, or in one Super."""
        if event == "SingleSuperKill":
            return self.super == asked["killNum"]
        if event == "FastKill":
            now = time.monotonic()
            times = self.last[key] = [t for t in self.last.get(key, []) if now - t <= asked["limitTime"]] + [now]
            if len(times) < asked["killNum"]:
                return False
            times.clear()
        return True

    # ---- the rewards ----
    def claim(self, key):
        state = self.state()
        if key not in state["ready"]:
            return
        self.session.list_pop(self.session.avatar_id, "Bounty_rewardTargets", state["ready"].index(key))
        state["ready"].remove(key)
        self.drop(key)
        state["done"] += 1
        if key[0] == str(COMMON):
            state["left"] -= 1
            self.fill()
        gate.DB.save()
        self.tell()
        self.session.rewards.give(table("TypeData")[key[0]]["rewardID"])
        self.session.handbook.receive(table("TypeData")[key[0]]["rewardID"])
        self.session.characters.practise(PRACTICE.get(key[0], 0))

    def learn(self, number):
        """More reputation: an item of a reward (rewards.py)."""
        self.state()["xp"] += number
        self.tell("bountyExp", "bountyLevel")

    def claim_week(self, number):
        """What there is for so many bounties in a week."""
        state, reward = self.state(), table("WeekRewardData").get(str(number))
        if reward and state["done"] >= number and number not in state["paid"]:
            state["paid"].append(number)
            gate.DB.save()
            self.session.list_append(self.session.avatar_id, "Bounty_weekRewardData", number)
            self.session.rewards.give(reward["rewardID"])

    def claim_level(self, level):
        """What there is for a level of the reputation."""
        state = self.state()
        if 0 < level <= self.level()[0] and level not in state["levels"]:
            state["levels"].append(level)
            gate.DB.save()
            self.session.list_append(self.session.avatar_id, "Bounty_seasonRewardData", level)
            self.session.rewards.give(table("SeasonRewardData")[str(gate.SEASON)][str(level)]["rewardID"])


class Handlers:
    """The client's calls about the bounties, for GateSession."""
    def cs_Bounty__ReceiveTargetReward(self, eid, key, *rest):
        self.bounties.claim(key)

    def cs_Bounty__RefreshBounty(self, eid, key, *rest):
        self.bounties.swap(key)

    def cs_Bounty__ReceiveWeekReward(self, eid, number, *rest):
        self.bounties.claim_week(number)

    def cs_Bounty__ReceiveSeasonReward(self, eid, level, *rest):
        self.bounties.claim_level(level)
