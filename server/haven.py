"""What there is in Haven besides its people and the football (issue #72, docs/haven.md): the bounty board and the archives, benches
and chairs, arcade machines, a cat, chickens, flags, birds, and the names of its places. All of it stands in the client's level
scripts (runtime/levels, made by tools/gamedata.py from the user's own copy), but the client only shows what the server creates.
What one can do with a thing is not in the scripts: that is from recordings of the live game, or from what the client calls."""
import asyncio
import random
import time

import combat
import gate
import rewards
import strikes

HAVEN = 100101
SEAT, ARCADE, CAT, ANIMAL, EFFECT = "InteractDressEntity", "GameArcadeEntity", "InteractDressPairEntity", "HarmlessAnimal", "SceneEffect"
# Which things of a level script there are, by class. Of the others the recordings do not show whether they were there
THINGS = {
    "NewHaven_npcLayout": ("InteractEntity", "NarrativeEntity", EFFECT, "SceneModelEffect"),  # the last one: the gate to the Realm of the IX
    "Haven_LvCtrl": ("POILandmineMgr",),
    "Haven_Flag": ("SceneModelEffect",),
    "FootBall": (SEAT, ARCADE, ANIMAL),
    "Haven_collection": (CAT,),
}
SIT, SEATED, PET = 157, 6409902, 148  # InteractData; and how one sits then (dressID)
READY = 1 << 20  # Status_state of something that can be used
LIKES = "tagBodyType", "tagColorType", "tagPlaceType"  # ClanFishData: a fish can be of up to three types
THANKS = "Treasure_cat_fish"  # RewardDetail: for the right fish
# What the player can do with a thing: the choice (InteractData), the screen it opens (PanelJumpLogic), what the client checks
# first (kind, number), and more of its properties
USABLE = {
    "领主赏金栏": (178, "Bounty", (12, "Bounty"), {"Interact_visibleWhenOpen": 1, "Status_state": READY}),  # the bounty board
    "档案放映终端": (7, "DataTimelineUI", (20, "21004"), {}),  # the film archive
}


def usable(choice, panel="", condition=None, more={}):
    cfg = gate.interact_cfg(choice, panel)
    cfg["interactCondList"] = [{"interactCondType": condition[0], "conditionID": condition[1], "failTips": "", "stageConditionID": -1}
                               ] if condition else []
    return {"Interact_num": 1, "Interact_cfgs": [cfg], **more}


class Haven:
    """The things around a session's player."""
    def __init__(self, session):
        self.session = session
        self.leave()

    def leave(self):
        """The player travels. The client drops everything by itself."""
        self.used = {}  # entity id of something that one player at a time can use -> what the level script says about it

    def arrive(self):
        """The player stands in a new place."""
        self.leave()
        if self.session.spaceno != HAVEN:
            return
        for script, classes in THINGS.items():
            try:
                level = strikes.level(script)
            except OSError:
                self.session.log(f"haven: the level script {script} is missing in runtime/levels (tools/gamedata.py makes it)")
                continue
            things = {key: thing for key, thing in level.things.items() if thing["Type"] in classes}
            if CAT in classes:  # of the cats, one comes, every day another one
                things = dict([random.Random(rewards.today()).choice(sorted(things.items()))]) if things else {}
                self.session.set_props(self.session.avatar_id, {"Destination_catExtraItemObtained": self.session.avatar.get("catFed") == rewards.today()})
            for key, thing in things.items():
                self.create(level, key, thing)

    def create(self, level, key, thing):
        name, cls = thing["Edit"]["editName"], thing["Type"]
        props = {"belongEtsName": level.script, "instanceID": key, "entityKey": key, "createTime": time.time(),
                 "rotation": list(level.turn(thing))}
        if name in USABLE:
            props.update(usable(*USABLE[name]))
        elif cls == SEAT:
            props.update(usable(SIT), dressID=SEATED)
        elif cls == CAT:
            props.update(usable(PET), index=0)
        elif cls == EFFECT and thing["Property"].get("randomMax"):  # birds that fly by now and then
            props.update(random=1, time=3.0, scale=thing["Edit"]["localScale"])
        if cls in (SEAT, ARCADE, CAT):
            props["currentUseAvatarID"] = ""
        eid = self.session.create_in_space(cls, props, level.place(thing))
        if "currentUseAvatarID" in props:
            self.used[eid] = thing["Property"]
        if "random" in props:
            self.play(eid, thing["Property"], self.session.space_id)

    def play(self, eid, rules, space):
        """The effect once more, and again after a while."""
        if self.session.space_id != space:
            return
        now, wait = time.time(), random.uniform(rules["randomMin"], rules["randomMax"])
        self.session.set_props(eid, {"createTime": now, "nextPlayTime": now + wait})
        asyncio.get_running_loop().call_later(wait, self.play, eid, rules, space)

    def use(self, eid):
        """The player takes a seat, a place at an arcade machine or a cat. The client does the rest."""
        if eid in self.used:
            self.session.set_props(eid, {"currentUseAvatarID": self.session.avatar_id.decode()})

    def pet(self, eid):
        """The player pets the cat: in one of several ways (InteractDressPairData)."""
        self.session.set_props(eid, {"index": random.choice(self.used[eid]["succDresses"])})

    def feed(self, eid, fish):
        """He gives the cat a fish. Every day it likes another type; the client says which one when it is the wrong fish, and he has that
        one back. For the right one there is a present, once a day."""
        session, me, fishes = self.session, self.session.avatar_id, combat.table("ClanFishData")
        want = random.Random(rewards.today()).choice(sorted({data[like] for data in fishes.values() for like in LIKES if data.get(like)}))
        likes = want in [fishes.get(str(fish), {}).get(like) for like in LIKES] and session.rewards.pay(fish, 1)
        session.entity_call("Destination.CommitFishResult", likes, fish, want, eid=me)
        session.set_props(eid, {"index": random.choice(self.used[eid]["succDresses" if likes else "failDresses"])})
        if likes:
            session.rewards.tell()
            session.avatar["catFed"] = rewards.today()
            session.set_props(me, {"Destination_catExtraItemObtained": True})
            session.rewards.give(THANKS)

    def free(self, eid):
        if eid in self.used:
            self.session.set_props(eid, {"currentUseAvatarID": "", **({"index": 0} if "succDresses" in self.used[eid] else {})})


class Handlers:
    """The client's calls about these things, for GateSession."""
    def cs_EnterGameArcade(self, eid, *rest):
        self.haven.use(eid)

    def cs_LeaveGameArcade(self, eid, *rest):
        self.haven.free(eid)

    def cs_AvatarLeaveDress(self, eid, *rest):
        """He gets up from his seat, or the cat has enough."""
        self.haven.free(eid)

    def cs_CommitFish(self, eid, fish=0, *rest):
        """He has chosen a fish for the cat, or 0: he only pets it."""
        if "succDresses" in self.haven.used.get(eid, {}):
            self.haven.feed(eid, fish) if fish else self.haven.pet(eid)
