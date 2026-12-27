"""The steps of a quest that take more than a walk or a talk (docs/quests.md): enemies to defeat, things to use, films, calls, places
to hold. The client shows what to do and where. The server puts there what the step names, counts, and says when it is done.

Where the things and the enemies are is in the client's tables (PyNeedEtsData). What sets off what in a level script is not, and
neither is who comes in a fight. So this is ours: a step that waits for a signal or a counter goes on when the player is there, and
in a fight there are soldiers of the race that lives in the place."""
import asyncio
import functools
import json
import math
import os
import random

import combat
import duels
import enemies
import handbook
import seen

PAUSE = 4.0  # seconds until a step goes on that nothing more is known about
AROUND = 25.0  # metres: so near the player has to be for that, if the step does not say it (guideCircleRadius)
AT_ONCE = 6  # so many enemies of a quest fight at the same time; the others come when these are dead
HOLD = 5  # percent for each second that the player holds a place
LONGEST = 240.0  # seconds: a film that the client says nothing about is over then
FILM, VIDEO = 0, 1  # Movie_curMovie.movieType
ALL = 1  # UConst.TaskMonsterKillNumType: all the enemies of these spots
PEOPLE = "Npc", "AvatarNpc"
INTERACT = 99  # InteractData: "Interact"
TASK_INTERACT, TASK_INTERACT_EX = 2, 6  # UConst.InteractUIChoiceEnum: with the text of the step, or that of an InteractData entry
TOLD = {"ChangeEquip", "Gachaed", "ShopBuy"}  # events that the server tells the quests (Quests.event)
NOWHERE = [0.0, 0.0, 0.0], [1.0, 1.0, 1.0]
ANYWHERE, SOMEBODY = 0, 2  # UConst.TaskTargetPosType: the player only has to be in the place; he has to get to somebody or something


@functools.lru_cache(None)
def level(script):
    """The entities of a level script by their key, if we have it (runtime/levels)."""
    try:
        with open(os.path.join(enemies.LEVELS, script + ".json"), encoding="utf-8") as f:
            return json.load(f)["Entities"]
    except OSError:
        return {}


def things(reference):
    """{key: {"entityType", "position"}} of all that a step names in one place: {"name": level script, "entity": [keys]}."""
    known = combat.table("Ets2Data/PyNeedEtsData").get((reference or {}).get("name"), {})
    return {key: known[key] for key in (reference or {}).get("entity") or [] if key in known}


def spot(param):
    """Where a step happens, as far as the script of the quest says it, or None."""
    position = param.get("position") if param.get("position") not in (None, *NOWHERE) else None
    if position and param.get("targetType") != SOMEBODY:  # then the position is a leftover
        return position
    added = [each.get("target") for each in param.get("autoAddInteract_cfgs") or []]
    for reference in [param.get(name) for name in ("target", "npc", "entSpawn", "targetRadar", "guideTargetEntity", "moveNpc")] + added:
        for thing in things(reference).values():
            return thing["position"]
    return position or next((param[name] for name in ("guideTargetPosition", "guideCirclePosition") if param.get(name) not in (None, *NOWHERE)), None)


class Step:
    """What the server does while the player is at a step. This one is for the kinds that nothing more is known about."""
    background = False  # whether it also goes on when the player follows another quest

    def __init__(self, quests, quest, node_id, node):
        self.quests, self.session, self.quest, self.node_id = quests, quests.session, quest, node_id
        self.kind, self.param = node["Type"], node["Param"]
        self.things = {}  # what the player can use in this step: entity id -> its key

    def later(self, seconds, what):
        """what() after some seconds, if the player is still at this step."""
        asyncio.get_running_loop().call_later(seconds, lambda: self.quests.work.get(self.quest) is self and what())

    def begin(self):
        """The player is at the step, in the right place."""
        self.later(PAUSE, self.wait)

    def wait(self):
        self.done() if self.ready() else self.later(1.0, self.wait)

    def ready(self):
        return self.near()

    def near(self):
        """The player is where the step happens, if we know where."""
        place = spot(self.param)
        return place is None or math.dist(place, self.session.position) < max(AROUND, self.param.get("guideCircleRadius") or 0)

    def owned(self, item):
        return self.session.avatar.get("items", {}).get(str(item), 0)

    def custom(self):
        """What the client shows of it (customData)."""
        return {}

    def tell(self):
        self.quests.update(self.quest)

    def done(self):
        self.quests.finish(self.quest, self.node_id)

    def choice(self):
        """What the player can do with a thing or a character of the step."""
        number = self.param.get("interactID")
        return {"uiType": TASK_INTERACT_EX, "interactID": number} if number else {"uiType": TASK_INTERACT}

    def used(self, eid):
        """He has done it."""


class Use(Step):
    """Use something, or ask somebody (TaskInteract)."""
    background = True

    def __init__(self, *args):
        super().__init__(*args)
        self.keys, self.count = [], 0  # what he has used already, if each only counts once; how often he has used something

    def begin(self):
        for key, thing in things(self.param.get("target")).items():
            eid = self.quests.character(f"{self.param['target']['name']}_{key}")  # one more choice for somebody who is there anyway
            if not eid and thing["entityType"] not in PEOPLE:
                eid = self.quests.make(self.quest, self.param["target"]["name"], key, thing, (self.param.get("interactID") or INTERACT, ""))
            if eid:
                self.things[eid] = key
        self.quests.offer()
        if not self.things:
            self.session.log(f"quest {self.quest}: there is nothing to use, it goes on without it")
            super().begin()

    def custom(self):
        return {"TaskInteract_num": self.count, "TaskInteract_done": self.keys}

    def used(self, eid):
        key = self.things[eid]
        if self.param.get("interactOnlyOnce"):
            del self.things[eid]
            self.keys.append(key)
        self.count += 1
        if self.count >= int(self.param.get("num") or 1) or not self.things:
            return self.done()
        self.tell()


class Deliver(Use):
    """Bring something to somebody (TaskDeliverItems). He takes it when the player talks to him."""
    def begin(self):
        self.param = {**self.param, "target": self.param.get("npc")}
        super().begin()

    def custom(self):
        return {}

    def used(self, eid):
        for item in self.param.get("fixedID2Num") or []:
            self.session.rewards.pay(item["id"], min(item["num"], self.owned(item["id"])))
        self.session.rewards.tell()
        self.done()


class Fight(Step):
    """Defeat enemies (TaskKillMonster)."""
    def __init__(self, *args):
        super().__init__(*args)
        self.killed, self.total, self.here, self.to_come = 0, 0, [], []

    def begin(self):
        spawn, race = self.param.get("entSpawn"), self.race()
        for key, thing in things(spawn).items():
            known = level(spawn["name"]).get(key, {})
            named = [known["PrefabID"]] if known.get("Type") == "Monster" and known.get("PrefabID") else None
            prefabs = named or seen.crew(key) or self.soldiers(race, key, thing)
            self.to_come.append((prefabs, thing["position"]))
        spots, self.total = list(self.to_come), sum(len(prefabs) for prefabs, _ in self.to_come)
        if spots and self.param.get("numType") != ALL:  # so many of them, however many there are
            self.total = int(self.param.get("num") or 1)
            while sum(len(prefabs) for prefabs, _ in self.to_come) < self.total:
                self.to_come += spots
        if not spots:
            self.session.log(f"quest {self.quest}: nobody knows who fights here, it goes on without them")
            return super().begin()
        self.tell()
        self.look()

    def race(self):
        """Who lives here: in a map that belongs to a destination or looks like it, or else as the step says."""
        spaces = combat.table("SpaceData")
        alias = spaces.get(str(self.session.spaceno), {}).get("alias")
        found = next((race for number, race in enemies.RACES.items() if spaces.get(str(number), {}).get("alias") == alias), self.param.get("race"))
        return found if found in enemies.SOLDIERS else next(iter(enemies.SOLDIERS))

    def soldiers(self, race, key, thing):
        kinds = random.Random(key).choices(enemies.SOLDIERS[race], k=1 if thing["entityType"] == "Monster" else 3)
        return [f"Common_{race}_{kind}_Normal" for kind in kinds]

    def look(self):
        """Twice a second: who is dead, and who comes next."""
        alive = [eid for eid in self.here if self.session.monsters.get(eid, 0) > 0]
        self.killed, self.here, before = self.killed + len(self.here) - len(alive), alive, self.killed
        if self.killed != before:
            self.tell()
        if self.killed >= self.total:
            return self.later(1.0, self.done)
        for wave in sorted(self.to_come, key=lambda wave: math.dist(wave[1], self.session.position)):
            prefabs, position = wave
            # there is always somebody to go to, however far away he is
            if not self.here or len(self.here) + len(prefabs) <= AT_ONCE and math.dist(position, self.session.position) < enemies.NEAR:
                self.to_come.remove(wave)
                group = self.session.enemies.come(None, prefabs, position, random.uniform(-math.pi, math.pi), None, {})
                self.here += [enemy.eid for enemy in group.members]
        self.later(0.5, self.look)

    def custom(self):
        return {"TaskKillMonsterNew_killCnt": min(self.killed, self.total), "TaskKillMonsterNew_total": self.total}


class Film(Step):
    """A film, or a video (TaskPlayTimelineMovie, TaskPlayVideo). The client says when it is over."""
    @property
    def name(self):
        return self.param.get("video" if self.kind == "TaskPlayVideo" else "movie")

    def begin(self):
        if not self.name:
            return super().begin()
        if not self.session.settled:  # behind the loading screen the client says at once that it is over
            return self.later(0.5, self.begin)
        self.session.play_movie(self.name, VIDEO if self.kind == "TaskPlayVideo" else FILM)
        self.later(LONGEST, self.done)


class Call(Step):
    """Somebody calls the player (TaskCommunication). The client says when he has heard all of it."""
    background = True

    @property
    def name(self):
        return self.param.get("id")

    def begin(self):
        if not self.quests.ring(self.name):
            super().begin()


class Hold(Step):
    """Hold a place (TaskOccupy)."""
    degree = 0

    def begin(self):
        self.later(1.0, self.wait)

    def ready(self):
        if self.near():
            self.degree = min(100, self.degree + HOLD)
            self.tell()
        return self.degree >= (self.param.get("occupyDegree") or 100)

    def custom(self):
        return {"TaskOccupy_degree": self.degree}


class Listen(Step):
    """Wait for something that happens elsewhere (TaskTargetListen, TargetListenData)."""
    background = True

    def begin(self):
        target = self.param.get("targetID")
        self.event = handbook.wanted(target).get("listenEvent") if target else None
        if self.event == "Gachaed":
            self.session.draws.treat()
        if self.event not in TOLD:
            super().begin()

    def ready(self):
        target = self.param.get("targetID")
        if not target or not handbook.possible(target):
            self.session.log(f"quest {self.quest}: nothing tells about {self.event} yet, it goes on without it")
            return True
        return self.session.handbook.count(target) >= handbook.wanted(target).get("targetValue", 1)


class Guide(Step):
    """The client shows how something works (TaskGuideComplete). We only have the lesson with the cards, the others count as seen."""
    def ready(self):
        return self.param.get("guideID") != duels.LAST_GUIDE or self.session.duels.learned


class Mission(Step):
    """Win a mission (TaskGamePlaySuccess). One that we do not have yet counts as won: at its entrance (LAUNCH), or after a moment."""
    background = True

    def begin(self):
        if self.quests.playable(self.param):
            return
        entrance = any(things(added.get("target")) for added in self.param.get("autoAddInteract_cfgs") or [])
        self.session.log(f"quest {self.quest}: mission {self.param.get('gamePlayID')} is not there yet, it goes on without it"
                         + " once the player has launched it" * entrance)
        if not entrance:
            self.later(PAUSE, functools.partial(self.quests.pass_mission, self.quest, self.param))


KINDS = {"TaskInteract": Use, "TaskDeliverItems": Deliver, "TaskKillMonster": Fight, "TaskPlayTimelineMovie": Film, "TaskPlayVideo": Film,
         "TaskCommunication": Call, "TaskOccupy": Hold, "TaskTargetListen": Listen, "TaskGuideComplete": Guide,
         "TaskGamePlaySuccess": Mission}
OTHERS = "TaskTalk", "TaskTeleport", "TaskNewbie", "TaskFinishNode", "TaskTargetPos", "TaskItemNum"  # Quests does them, or the client
