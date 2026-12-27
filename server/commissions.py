"""The daily commissions of Jiangshi and the Red Sea Rift (docs/commissions.md).

A character there gives them out, once a day: two basic ones of a group (BasicDailyTaskData), which are near each other, and after them a
special one (DailyTaskLibData.taskType). Each is a quest like any other (quests.py), but it can come again, and has a reward of its own.
Saved in avatar["commissions"]: {"day", "done": how many today, "group", "special", "quests": those that he still has}."""
import random
import traceback

import combat
import gate
import quests
import rewards

BASIC, SPECIAL = 1, 2  # UConst.DailyTaskType
KIND = "10"  # ActivityTierData: DesDailyTask, whose highRewardId says how many better rewards there are a day
CHOICE = 78, ""  # InteractData: he asks for them. The client only shows it while some are left (InteractCondType.DAILY_TASK_CNT)
MOST = 3  # that number in the older tables (GameRewardControlData.periodCounts)


def table(name):
    return combat.table(name)


def groups(dest):
    """The groups of a destination whose quests we have the scripts of: {number: [quests]}."""
    return {int(number): row["tasks"] for number, row in table("BasicDailyTaskData").items()
            if row["destID"] == dest and row["tasks"] and all(str(q) in table("DailyTaskLibData") and quests.script(q) for q in row["tasks"])}


def specials(dest):
    formal = table("TaskData")
    return [int(q) for q, row in table("DailyTaskLibData").items() if row["taskType"] == SPECIAL and row["destID"] == dest and quests.script(int(q))
            and formal.get(q, {}).get("Formal")]


class Commissions:
    """Those of a session's player."""
    def __init__(self, session):
        self.session = session
        self.shown = {}  # what the client has got

    def state(self):
        state = self.session.avatar.setdefault("commissions", {"day": 0, "done": 0, "group": 0, "special": 0, "quests": []})
        if state["day"] != rewards.today():  # those that he still has stay
            state.update(day=rewards.today(), done=0)
        return state

    def left(self):
        return max(0, MOST - self.state()["done"])

    # ---- what the client knows ----
    def values(self):
        state = self.state()
        return {"DailyTask_leftDailyTaskCount": self.left(), "DailyTask_basicTaskGroup": state["group"] * (not state["special"]),
                "DailyTask_specialTaskGroup": state["group"] * bool(state["special"])}

    def props(self):
        """For the login. A quest that is gone from his list, for whatever reason, is no commission any more."""
        if not table("BasicDailyTaskData"):
            return {}
        state = self.state()
        state["quests"] = [quest for quest in state["quests"] if str(quest) in self.session.avatar.get("quests", {})]
        if not state["quests"]:
            state.update(group=0, special=0)
        self.shown = self.values()
        return dict(self.shown)

    def tell(self):
        """The count goes first: the client looks at it when the group changes (OnBasicTaskGroupChange)."""
        if not table("BasicDailyTaskData"):
            return
        for name, value in self.values().items():
            if self.shown.get(name) != value:
                self.shown[name] = value
                self.session.set_props(self.session.avatar_id, {name: value})

    def arrive(self):
        """It may be another day."""
        self.tell()

    # ---- taking them ----
    def holds(self, quest):
        return quest in self.session.avatar.get("commissions", {}).get("quests", [])

    def take(self, dest):
        """He asks for new ones. If he has some, the client has asked him whether he wants others."""
        known, state = groups(dest), self.state()
        if not known or not self.left() or self.session.quests.away():
            return self.session.log(f"commissions: none for {dest} now")
        busy = {quest for quest in self.session.quests._active_ids() if quest not in state["quests"]}
        free = {number: tasks for number, tasks in known.items() if not busy & {*tasks}}
        number = random.choice([number for number in free if number != state["group"]] or [*free] or [0])
        if not number:
            return
        for quest in state["quests"]:
            self.session.quests.abandon(quest)
        self.begin(number, 0, free[number][:self.left()])

    def begin(self, number, special, tasks):
        state = self.state()
        state.update(group=number, special=special, quests=list(tasks))
        gate.DB.save()
        self.session.log(f"commissions: {tasks} of group {number}")
        for quest in tasks:
            self.session.quests.accept(quest)
        self.tell()
        self.session.quests.track(tasks[0])

    # ---- finishing them ----
    def pay(self, quest):
        """One is done: its reward, before the quest is gone and that is saved (Quests.complete). The better one: there are as many of
        those as commissions. False: it could not be given, and he keeps the quest."""
        reward = table("DailyTaskLibData").get(str(quest), {}).get("highRewardID")
        if reward not in table("RewardDetail"):
            self.session.log(f"commissions: no reward for {quest} in the tables (tools/gamedata.py), it stays open")
            return False
        try:
            self.session.rewards.give(reward)
        except Exception:
            self.session.log(f"commissions: the reward of {quest} failed, it stays open\n{traceback.format_exc()}")
            return False
        state = self.state()
        state["quests"].remove(quest)
        state["done"] += 1
        return True

    def finished(self, quest):
        """It is paid and gone: on with the next one."""
        state, row = self.state(), table("DailyTaskLibData")[str(quest)]
        self.session.season.happened("DailyTaskComplete", destID=row.get("destID"), roleID=self.session.characters.role,
                                     isSpecial=int(row.get("taskType") == SPECIAL))
        if state["quests"]:
            self.session.quests.track(state["quests"][0])
            gate.DB.save()
            return self.tell()
        more = [each for each in specials(row.get("destID")) if str(each) not in self.session.quests.active()]
        if not state["special"] and self.left() and more:
            self.begin(state["group"], 1, [random.choice(more)])
        else:
            state.update(group=0, special=0)
            gate.DB.save()
            self.tell()


class Handlers:
    """The client's calls about them, for GateSession."""
    def cs_DailyTask__ReceiveTask(self, eid, dest, *rest):
        self.commissions.take(dest)

    def cs_DailyTask__SetSpecifyDest(self, eid, dest, *rest):
        """The same from the map."""
        self.commissions.take(dest)
