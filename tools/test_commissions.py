"""The daily commissions (server/commissions.py) without the game: python -I tools/test_commissions.py [folder with the tables]

The player walks and shoots by himself here: we say that he is where a step wants him, and that the enemies who come are dead."""
import json
import os
import random
import sys
import types

sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # last: tools/dis.py is not the dis of Python
from simfight import check, done, gate, session

import commissions
import combat
import quests
import rewards
import steps

GROUPS, LIB, DAY = combat.table("BasicDailyTaskData"), combat.table("DailyTaskLibData"), [100]
if not GROUPS or not LIB:
    sys.exit("BasicDailyTaskData and DailyTaskLibData are missing: tools/gamedata.py makes them.")
rewards.today = lambda: DAY[0]
waiting = []
steps.Step.later = lambda step, seconds, what: waiting.append((step, what))


def same(name, got, want):
    if got != want:
        print(f"  {name}: {got!r}, not {want!r}")
    check(name, got == want, True)


def player(old=None, place=100201):
    who = session()
    who.avatar.update(json.loads(json.dumps(old)) if old else {"questsDone": {"10001": 1}, "topTask": 0})
    who.spaceno, who.space_id, who.filled, who.settled, who.mission = place, "s", "s", True, None
    who.sent, who.given, who.told, who.fought, who.made = [], [], {}, 0, []
    who.entity_call = lambda name, *args, **kw: who.sent.append((name, *args))
    who.rewards.give = lambda *names, **more: who.given.extend(names)
    who.season.happened = lambda event, number=1, **facts: who.given.append((event, facts))
    who.told["Task_taskData"] = {}

    def set_attr(eid, path, value, oper=None):
        if path[0] == "Task_taskData":
            if value is None:
                del who.told[path[0]][path[1]]  # deleting what is not there is an error for the client
            else:
                who.told[path[0]][path[1]] = value
        if path[0] == "Task_finishedTaskRecord":
            who.sent.append(("finished for good", path[1]))
    who.set_attr = set_attr
    who.set_props = lambda eid, props: who.told.update(props)
    who.quests.look = lambda: None  # the story is not what we look at
    who.quests.props()
    who.told.update(who.commissions.props())

    who.create_in_space = lambda kind, props, position, *rest, **more: who.made.append(kind) or f"thing{len(who.made)}".encode()
    who.remove_entity = lambda eid: None

    def come(monster, prefabs, position, *rest):
        who.fought += len(prefabs)
        return types.SimpleNamespace(members=[types.SimpleNamespace(eid=object()) for _ in prefabs])  # nobody of them is in who.monsters: dead
    who.enemies.come = come
    return who


def written(who, act):
    """Everything that is written to the file during act(): what a server that stops then would find."""
    found, patched = [], gate.DB.save
    del gate.DB.save  # the real one (simfight has put it away)
    gate.DB.write = lambda: found.append(json.loads(json.dumps(who.avatar)))
    try:
        act()
    finally:
        gate.DB.save = patched
        del gate.DB.write
    return found


def paying(who):
    """A reward that saves in the middle, as team XP and others do."""
    def give(*rewards, **more):
        who.avatar["bag"] = who.avatar.get("bag", 0) + 1
        gate.DB.save()
    return give


def play(who, quest):
    """All steps of a quest, as the client reports them, or as the server sees them."""
    for _ in range(400):
        if str(quest) not in who.quests.active():
            return True
        node = who.quests.node(quest)
        who.position = steps.spot(node["Param"]) or who.position
        if node["Type"] in quests.BY_CLIENT:
            who.quests.reported(quest, who.quests.active()[str(quest)]["node"])
        elif node["Type"] == "TaskInteract":
            who.quests.finish(quest, who.quests.active()[str(quest)]["node"])
        else:
            now, waiting[:] = waiting[:], []
            for step, what in now:
                if who.quests.work.get(step.quest) is step:
                    what()
    return False


def dots(who):
    return tuple(who.told["DailyTask_" + name] for name in ("leftDailyTaskCount", "basicTaskGroup", "specialTaskGroup"))


same("every group can be played", [n for dest in (1002, 1003) for n in commissions.groups(dest)].__len__(), len(GROUPS))
for dest, place in ((1002, 100201), (1003, 100301)):
    random.seed(dest)
    waiting.clear()
    me = player(place=place)
    same("three are left, and he has none", dots(me), (3, 0, 0))
    me.cs_DailyTask__ReceiveTask(b"", dest)
    group = me.told["DailyTask_basicTaskGroup"]
    first, second = GROUPS[str(group)]["tasks"]
    same("a group of this destination", (GROUPS[str(group)]["destID"], sorted(me.told["Task_taskData"])), (dest, sorted((first, second))))
    same("he follows the first one", me.avatar["topTask"], first)

    # ---- he does the first one, and logs out and in ----
    same("it can be done", play(me, first), True)
    same("there was somebody to fight", me.fought > 0, True)
    same("its reward, and what others hear", me.given[-2:], [LIB[str(first)]["highRewardID"],
                                                              ("DailyTaskComplete", {"destID": dest, "roleID": "h104", "isSpecial": 0})])
    same("on with the second one", (dots(me), me.avatar["topTask"]), ((2, group, 0), second))
    same("it can come again", (str(first) in me.quests.finished(), ("finished for good", first) in me.sent), (False, False))
    me = player(me.avatar, place)
    same("the next login", dots(me), (2, group, 0))
    me.quests.arrive()

    # ---- the special one ----
    same("the second one", play(me, second), True)
    special, = me.avatar["commissions"]["quests"]
    same("a special one follows", (dots(me), LIB[str(special)]["taskType"], LIB[str(special)]["destID"]), ((1, 0, group), 2, dest))
    same("the client has a group for its map", str(me.told["DailyTask_specialTaskGroup"]) in GROUPS, True)
    same("it can be done too", play(me, special), True)
    same("with something to open at the end", len(me.made) > 0, True)
    same("it was special", me.given[-1][1]["isSpecial"], 1)
    same("all three are done", (dots(me), me.told["Task_taskData"]), ((0, 0, 0), {}))
    me.cs_DailyTask__ReceiveTask(b"", dest)
    same("no more today", (dots(me), me.quests.active()), ((0, 0, 0), {}))
    DAY[0] += 1
    me.commissions.arrive()
    same("tomorrow", dots(me), (3, 0, 0))

# ---- others instead, and what is not there ----
me.cs_DailyTask__ReceiveTask(b"", 1003)
before = me.avatar["commissions"]["quests"][:]
me.sent.clear()
me.cs_DailyTask__SetSpecifyDest(b"", 1002)
same("others instead", (sorted(me.told["Task_taskData"]), dots(me)[0]), (sorted(me.avatar["commissions"]["quests"]), 3))
same("the old ones leave the screen", [call for call in me.sent if call[0] == "Task.TaskFailure"], [("Task.TaskFailure", quest) for quest in before])
for nonsense in (1001, None, "x", 9):
    me.cs_DailyTask__ReceiveTask(b"", nonsense)
same("nothing to have there", dots(me)[0], 3)
me.avatar["commissions"]["done"] = 2
me.cs_DailyTask__ReceiveTask(b"", 1002)
same("not more than are left", len(me.avatar["commissions"]["quests"]), 1)

# ---- every one of them, once ----
stuck = []
for quest in sorted({q for row in GROUPS.values() for q in row["tasks"]} | {*commissions.specials(1002), *commissions.specials(1003)}):
    waiting.clear()
    who = player(place=100201 if LIB[str(quest)]["destID"] == 1002 else 100301)
    who.commissions.begin(1, 0, [quest])
    if not play(who, quest):
        stuck.append((quest, who.quests.node(quest)["Type"]))
same("each can be played to the end", stuck, [])

# ---- what goes wrong costs nobody a commission ----
def saved(who):
    return json.loads(json.dumps(who.avatar))


def fail(*names, **more):
    raise ValueError("no reward")


saves, gate.DB.save = [], lambda *args: saves.append(saved(who))
who = player(place=100201)
who.cs_DailyTask__ReceiveTask(b"", 1002)
quest = who.avatar["topTask"]
who.rewards.give = fail
same("a reward that fails: the quest stays", (play(who, quest), dots(who)[0], quest in who.avatar["commissions"]["quests"]), (False, 3, True))
who = player(saves[-1], 100201)
same("also after the next login", (str(quest) in who.quests.active(), who.commissions.holds(quest)), (True, True))
saves.clear()
who.quests.arrive()
same("which gives it", (who.given[0], str(quest) in who.quests.active(), dots(who)[0]), (LIB[str(quest)]["highRewardID"], False, 2))
same("nothing is saved in between", [each for each in saves if str(quest) not in each["quests"] and each["commissions"]["done"] != 1], [])
who.quests.arrive()
same("and only once", who.given.count(LIB[str(quest)]["highRewardID"]), 1)

who = player(place=100201)
who.cs_DailyTask__ReceiveTask(b"", 1002)
quest = who.avatar["topTask"]
who.rewards.give = paying(who)
saves = written(who, lambda: play(who, quest))
same("the reward and the end of the quest are saved at once",
     {(one.get("bag", 0), str(quest) in one["quests"], quest in one["commissions"]["quests"], one["commissions"]["done"]) for one in saves},
     {(0, True, True, 0), (1, False, False, 1)})

usual = combat.table
for lost, paid in (("BasicDailyTaskData", True), ("DailyTaskLibData", False)):
    waiting.clear()
    who = player(place=100201)
    who.cs_DailyTask__ReceiveTask(b"", 1002)
    old, quest = saved(who), who.avatar["topTask"]
    combat.table = lambda name: {} if name == lost else usual(name)
    who = player(old, 100201)
    same(f"without {lost}", (play(who, quest), bool(who.given), who.commissions.holds(quest)), (paid, paid, not paid))
    combat.table = usual
    who = player(saved(who), 100201)
    who.quests.arrive()
    same(f"{lost} is back", str(quest) in who.quests.active(), False)

who = player(place=100201)
who.cs_DailyTask__ReceiveTask(b"", 1002)
old = who.avatar["commissions"]["quests"][:]
real = quests.script
quests.script = lambda quest: {} if quest in old else real(quest)
who.cs_DailyTask__ReceiveTask(b"", 1002)
same("others for some without a script", [quest for quest in old if str(quest) in who.quests.active()], [])
quests.script = real

# ---- who gives them out (DestData.dailytaskNpcID: jm04 and rr03) ----
for place in (100202, 100301):
    who, offers = player(place=place), []
    who.duels.meet = lambda *args: None
    who.create_in_space = lambda kind, props, *rest: offers.append([cfg["interactID"] for cfg in props["Interact_cfgs"]]) or b"npc%d" % len(offers)
    who.show_people()
    same("somebody offers them", sum(commissions.CHOICE[0] in choices for choices in offers) > 0, True)

# ---- an ordinary quest is finished for good, as before ----
who = player()
quest = int(next(q for q in LIB if quests.script(int(q))))
who.quests.accept(quest)
play(who, quest)
same("an ordinary quest", (str(quest) in who.quests.finished(), who.given, dots(who)), (True, [], (3, 0, 0)))
done()
