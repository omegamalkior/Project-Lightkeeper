"""Missions that somebody has recorded or filmed: ikora.py from a recording, rescue.py from a video (docs/missions.md). Each has a list of steps
of its own, which prologue.Prologue runs. Besides what that knows, a step can have:

  lines   what one hears: (after how many seconds, DialogData key)
  chat    a conversation that fills the screen (DialogData key); goes on when it is over
  people  characters of the level script (Npc) who stand there from here on, instead of those before: Script.people. They do not fight
  tune    a piece of music: (bank, piece)
  around  enemies that are there while he goes somewhere. He need not kill them
  shows   enemies whom nothing hurts. They are gone with the step
  stands  the same, but they do nothing: they see nobody
  levels  parts of the map that the client keeps hidden until it is told to show them. That takes it some seconds: so name them a step
          before he goes there
  breaks  things of the level script that are to be shot (Script.smash): with the last one the step is over, or after its time
  starts  the share of its health that the first enemy of a fight begins with
  until   a fight that is over when the first enemy has only this share left: he flees
  wards   (share, enemies, DialogData key or None): when the first one has no more than this, others come, and nothing hurts him until
          they are dead. With a share of 1 they are there from the start
  weak    names of his weak spots (MonsterWeakSpotData): one of them, by chance, is open. Until it breaks, nothing else hurts him. Goes with until
  core    the name of the one that is open for the whole step
  cries   (share, DialogData key): what one hears then
  code    a passcode that he is to enter (Script.enter, codes.py)
  unmarked  the objective has no mark in the world
  sets    things of the level script that are there from here on, or change: (key, Status_state, None, GONE or properties) of each (Script.sets)
  bursts  what one sees when something is broken: {its key: (key of an effect,)}, or (key of a warning, key of the hot ground that is there
          then). It stays hot, and hurts (Script.bursts)
  message what appears for some seconds at the top of the screen (MessageData key)
  zone    a place that he is to capture: (key of the script, seconds that he has to stand in it) (Script.capture)
  slag    words in the names of the enemies that leave slag, which he can throw at what is to be broken (orbs.Slag)
  key     the Access Key that he is to take (Script.pick). He has it until a step with `loses`"""
import asyncio
import math
import random
import time

import chase
import codes
import combat
import contracts
import gate
import missions
import orbs
import prologue
import seen
import strikes
import walker

READY = 2  # Status_state of a place to capture
CLOSED, THERE, BROKEN = 1, 2, 3  # Status_state (UConst.SceneEntityStatus)
TOWER = "s4383"  # BaseModel: that of the cores of Fulminator
WEAPON = "InteractWeaponEntity"
PILLAR = "DynamicPillar"  # the client shows it only if it has seen it closed first
LOOKS = ("shapeType", "shapeArgs", "shapeOffset", "scaleVec3", "configureRBData", "customDestroyEffect", "destroyWhenBroken",
         "ignoredByMonster", "canBeExplode", "materialIDOnDestroy")
CARRY = "10008"  # SkillLiteTransformData: he carries a power cell with a shield
CELL = "Raid1BarrierBattery"  # SunshinePrefabData, as the level script says
ACCESS, GRAB = 1000028, 41  # BuffLiteData: he has the Access Key; InteractData: "Take", the client itself asks for it at a RaidHopeKey
SHAPE = ("translation", "position", "rotation", "direction")  # what create_in_space says
# What some enemies leave for that: so their prefabs are called -> (the form, what it is while it lies there, what the button says (InteractData),
# its mark, how many hits break a thing). The Scorch Cannon, and the prism of the Nexus. The last number is ours; in the video each of the lenses
# cost about as many. The marks are as there: the one of GuideIconData for a rocket launcher, and a green one (with a hand in it there)
ARMS = {"Vandal_Cannon": ("10004", "raid1huojiantong(kezhudongtuichu)", 1014, {"GuideUI_template": "Raidrocket"}, 1),
        "Strike3_Vex_Minotaur": ("10009", "LaserPrism", 70, {"GuideUI_style": 1, "GuideUI_offset": [0, 2.4, 0]}, 8)}
SPIN = [0.0, 0.0, 45.0]  # degrees a second: the beams in the tunnel of the Nexus, as in the video
GONE = -1  # for the key `sets`: it is not there any more
VOLTAGE, EVERY = 150.0, 0.5  # what a high-voltage line costs him, how often (seconds); ours, like the lid of The Pit
HOT, WARNING, WIDE = 110.0, 1.5, 10.0  # what hot ground costs him every time (100 to 130 in the video), seconds until then, metres
LONG = 240  # seconds, then he goes on although some of it is still there
SHOW = 2  # UConst.SceneLevelShowType
FLAGS = ("playSoundEffect", "is3DSoundEffect", "forceNotHLOD", "customSoundEffectType", "delayHide", "onlyPhysic", "selfIsTransitionLevel",
         "coverMaterialCategory", "needVexWarning")
DEEP = 25.0  # so far below the lower end of a stretch he has fallen


class Script:
    """Makes the steps, from the names in the level script of a mission."""
    def __init__(self, mission, title):
        self.things, self.title = missions.script(mission), title
        self.by = {thing["Edit"].get("editName"): thing for thing in self.things.values()}
        self.keys = {name: key for key, thing in self.things.items() if (name := thing["Edit"].get("editName"))}

    def spot(self, name):
        return tuple(missions.place(self.by[name])) if isinstance(name, str) else name

    def back(self, name):
        return self.spot(name), math.radians(missions.turn(self.things, self.by[name]))

    def way(self, text, to, near=8, since=None, **more):
        """He goes to a place. since: where he comes back after a fall."""
        low = min(self.spot(to)[1], self.spot(since)[1] if since else math.inf)
        return {"quest": self.title, "go": text, "at": self.spot(to), "range": near, "floor": low - DEEP,
                **({"back": self.back(since)} if since else {}), **more}

    def group(self, name, *kinds):
        """Those who stand at a place: these, or who was seen there."""
        kinds = kinds or seen.crew(self.keys[name]) or [self.by[name]["PrefabID"]]
        return missions.stand(kinds, self.spot(name), missions.turn(self.things, self.by[name]))

    def fight(self, text, *groups, **more):
        """groups: names, or (name, kind, kind, ...)."""
        return {"quest": self.title, "fight": text, "enemies": [enemy for group in groups for enemy in self.group(
            *(group if isinstance(group, tuple) else (group,)))], **more}

    def people(self, script, *names):
        """names: of characters, or (name, place) for one who is somewhere else by now."""
        found = []
        for name in names:
            name, spot = name if isinstance(name, tuple) else (name, name)
            if name in self.by:
                found.append({"prefabID": self.by[name]["PrefabID"], "etsName": script, "entityKey": self.keys[name], "mapDataID": "",
                              "position": self.spot(spot), "yaw": missions.turn(self.things, self.by[name])})
        return found

    def stay(self, text, at, seconds, *lines, **more):
        return {"quest": self.title, "hold": seconds, "text": text, "at": self.spot(at), "waves": [], "lines": lines, **more}


    def smash(self, text, kind, look, *names, seconds=LONG, **more):
        """He is to destroy these things. kind: an enemy that has as much health as each of them. look: their model, a BaseModel key: the live
        server sent it, the level script does not say it."""
        return {**self.stay(text, names[0], seconds), "breaks": [(self.keys[name], self.by[name]["Type"], self.spot(name)) for name in names],
                "kind": kind, "look": look, **more}


    def fetch(self, text, name, since, **more):
        """He is to take a power cell that is there, and carries it in the next steps, as long as they have `brings`."""
        return {**self.stay(text, name, LONG), "cell": (self.keys[name], self.by[name]["Type"], self.spot(name)), "back": self.back(since), **more}

    def sets(self, **states):
        """For the key `sets`. states: {name: Status_state, None if it has none, GONE, or a dict with other properties}."""
        return [(self.keys[name], state) for name, state in states.items()]

    def about(self, words, name, near):
        """For `sets`, too: all effects near a place whose names begin so. Many have the same name."""
        return [(key, None) for key, thing in self.things.items() if thing["Type"] == "SceneEffect" and
                (thing["Edit"].get("editName") or "").startswith(words) and math.dist(missions.place(thing), self.spot(name)) < near]

    def bursts(self, **names):
        """For the key `bursts`. names: {thing: (effect,) or (warning, hot ground)}."""
        return {self.keys[name]: tuple(self.keys[one] for one in shows) for name, shows in names.items()}

    def pick(self, text, name, since, **more):
        """He is to take the Access Key."""
        return {**self.stay(text, name, LONG), "key": self.keys[name], "back": self.back(since), **more}

    def capture(self, text, name, seconds, **more):
        """He is to stand at a place so long. It takes longer if he leaves it in between."""
        return {**self.stay(text, name, LONG), "zone": (self.keys[name], seconds), "unmarked": True, **more}

    def enter(self, text, screens, terminals, halves=False, **more):
        """He is to enter a passcode (codes.py)."""
        return {**self.stay(text, terminals[0][0], LONG), "code": (screens, terminals, halves), "unmarked": True, **more}


class Acts:
    """What such a step has besides what the stories of the missions know, for a session's player."""
    def __init__(self, session):
        self.session, self.step, self.wards, self.cries, self.guards = session, {}, [], [], set()
        self.here = []  # the characters
        self.left = None  # who has fled
        self.things = {}  # what is to be shot: its health
        self.spots = {}  # and where it is
        self.open, self.bears = None, 0.0  # the weak spot of the boss that is open, and how much more it takes until it breaks
        self.ride = None  # behind Radegast (chase.py)
        self.code = None  # the passcode that he is to enter (codes.py)
        self.cell, self.own, self.fell = None, None, False  # the power cell; the slot of the weapon he had; he died with it in his hands
        self.cannons, self.cannon, self.mine = {}, None, None  # entity -> (key of the script, name in ARMS); the one he has, its slot
        self.scene, self.key = {}, None  # what `sets` has put there: key of the script -> entity; the Access Key that lies there
        self.zone = None  # what he captures (contracts.Point)
        self.slag = []  # what lies there or flies (orbs.Slag)
        self.keyed = False  # he has the Access Key
        self.hot, self.breaks = [], {}  # places that are hot; what is to be shot -> its key
        self.shock = 0.0  # when high voltage hurts him again
        self.data = None  # the entity that says which parts of the map are there

    def begin(self, step):
        session, before, self.step, self.guards = self.session, self.step, step, set()
        if "chat" in before and session.spoken == before["chat"]:  # it took too long
            session.hush()
        if self.left in session.monsters:
            session.remove_entity(self.left)
        self.left = None
        if self.ride:
            self.ride.over()
        self.ride = chase.Ride(session) if "chase" in step else None
        self.wards, self.cries = list(step.get("wards", ())), list(step.get("cries", ()))
        for wait, line in step.get("lines", ()):
            session.later(wait, session.step, lambda line=line: session.say(line))
        if "chat" in step:
            session.hush()
            session.say(step["chat"])
        if "unmarked" in step:  # the objective is only the words
            session.end_node()
            session.start_node(prologue.NODE_KILL_MONSTER, step["quest"], step["text"], killType=2, num=1, prefabIDs=[])
        if "message" in step:
            session.entity_call("ShowTipsByMessageID", step["message"], eid=session.avatar_id)
        for key, state in step.get("sets", ()):
            self.set(key, state)
        if self.key:  # it took him too long: without it he cannot go on
            self.take()
        if "key" in step:
            self.key = self.set(step["key"], None, **strikes.usable(GRAB, 0, None))
        self.zone = None
        if "zone" in step:
            self.claim(*step["zone"])
        if "loses" in step:
            self.lose()
        if self.code:
            self.code.remove()
        self.code = codes.Code(session, *step["code"]) if "code" in step else None
        if self.cell and "brings" not in step:
            self.put_down()
        if "breaks" not in step:  # they are there for that. What the script gives him for some time he keeps
            self.clear(keep=self.cannon and self.lasts(self.cannon) > 0)
        if "cell" in step:
            key, cls, spot = step["cell"]
            self.cell = session.create_in_space(cls, {
                **missions.ids(missions.script(session.dungeon), key), "sunshinePrefabID": CELL,
                **strikes.usable(84, 200045, (), pickUpLiteTransformID=int(CARRY))}, spot)
        if "people" in step:
            for eid in self.here:
                if eid in session.guids:
                    session.remove_entity(eid)
            self.here = [eid for npc in step["people"] if (eid := session.create_character(npc, True))]
        if self.data is None and any("levels" in step for step in session.story):  # long before the first part: else it stays hidden
            self.data = session.create_in_space("DungeonDataEntity", {"dungeonNo": session.dungeon}, session.position)
        self.show(step.get("levels", ()))
        self.lay(step)
        if "around" in step:
            session.reinforce(step["around"])
        for what in {"shows", "stands"} & step.keys():
            before = set(session.helpers)
            session.reinforce(step[what])
            for monster in set(session.helpers) - before:
                enemy = session.enemies.find(monster)
                session.strikes.protect(enemy, True)
                enemy.led = what == "stands"
                if missions.is_boss([enemy.prefab_id]):
                    self.bar(monster)
        if "tune" in step:
            session.entity_call("Audio.PlayAudioByBank", *step["tune"], [], False, session.spaceno, eid=session.avatar_id)
        if "fight" in step and session.fight and missions.is_boss([session.enemies.find(session.fight[0]).prefab_id]):
            self.bar(session.fight[0])
        if "starts" in step and session.fight:
            boss = session.fight[0]
            session.monsters[boss] = step["starts"] * session.full[boss]
            session.set_props(boss, {"hp": session.monsters[boss]})
        if session.fight and self.wards and self.wards[0][0] >= 1:
            self.guard()
        self.open = random.choice(step["weak"]) if "weak" in step else step.get("core")
        if self.open and session.fight:
            boss = session.fight[0]
            self.bears = combat.weak_spots(session.enemies.find(boss).prefab_id)[self.open]["healthRate"] * session.full[boss]
            session.later(2.0, session.step, lambda: boss in session.guids and session.set_attr(
                boss, ["WeakSpot_weakSpotData", self.open, "state"], walker.OPEN))

    def bar(self, boss):
        """His health is at the top of the screen. The client must know him first."""
        session = self.session
        if not session.enemies.find(boss).walker:  # that one does it by itself
            session.later(1.5, session.step, lambda: boss in session.guids and session.entity_call(
                "SetMonsterHpUI", walker.BAR, 0, [1], [boss.decode()], eid=session.avatar_id))

    def closed(self, monster):
        """The weak spots of an enemy that are none now."""
        if not self.open or monster not in self.session.fight[:1]:
            return ()
        return combat.weak_spots(self.session.enemies.find(monster).prefab_id).keys() - {self.open}

    def struck(self, monster, enemy, hit, amount):
        """What a hit costs a boss with such a weak spot. Without a hit it is something that kills him in any case."""
        if not self.open or monster not in self.session.fight[:1]:
            return amount
        here = not hit or combat.spot(enemy.prefab_id, hit.get(combat.KEY_HIT_PART)) == self.open
        if "core" in self.step:
            return amount * (1 + combat.weak_spots(enemy.prefab_id)[self.open]["hitRatio"]) if here and hit else amount
        self.bears -= amount if here else 0.0
        if self.bears > 0 or not here:
            return 0.0
        self.session.set_attr(monster, ["WeakSpot_weakSpotData", self.open, "state"], walker.BROKEN)
        return self.session.monsters[monster] - self.step["until"] * self.session.full[monster]

    def use(self, eid):
        """He has used something. The power cell is a weapon that he holds instead of his own, and it protects those around him."""
        session = self.session
        for one in self.slag:
            if eid == one.eid and not any(other.own for other in self.slag) and not self.own and not self.cannon:
                one.take()
        if self.code and self.code.use(eid):
            session.later(1.5, session.step, session.held)
        if self.key and eid == self.key:
            self.take()
            session.held()
        if eid in self.cannons and not self.cannon and not self.own:
            key, arm = self.cannons[eid]
            self.mine = strikes.arm(session, ARMS[arm][0], eid, {"belongEtsName": missions.script(session.dungeon)[key]["script"],
                                                           "entityType": WEAPON, "entityKey": key}, loaded=True)
            if self.mine:
                self.cannon = eid
                session.ammo[strikes.HAND][3] = 0  # there is nothing in reserve
                session.show_ammo(strikes.HAND)
                session.set_props(eid, {"visible": False, "GuideUI_visible": 0})
                if self.lasts(eid) > 0:
                    asyncio.get_running_loop().call_later(self.lasts(eid), self.expire, eid)
        if eid == self.cell and not self.own:
            self.drop()
            key = self.step["cell"][0]
            self.own = strikes.arm(session, CARRY, eid, {"belongEtsName": missions.script(session.dungeon)[key]["script"],
                                                         "entityType": self.step["cell"][1], "entityKey": key})
            session.held()

    def claim(self, key, seconds):
        """The place that he is to capture, with its mark. The client shows the bar when he is in it."""
        eid = self.set(key, READY, unitType=3, Interact_num=1, Interact_cfgs=[], prefabShaderDataList=[], CProgress_refreshTime=time.time(),
                       GuideUI_template="Occupation", GuideUI_avatars=[self.session.avatar_id.decode()], GuideUI_offset=[0, 1.0, 0],
                       GuideUI_style=-1, GuideUI_visible=1, GuideUI_stamp=time.time())
        self.zone = contracts.Point(self, eid, missions.place(missions.script(self.session.dungeon)[key]), seconds)
        self.session.later(0.2, self.session.step, self.hold)

    def near(self, spot, far):
        return bool(self.session.position) and math.dist(self.session.position, spot) < far

    def back(self):
        """Slag that has lain somewhere for a while is back where it came from."""
        for one in self.slag:
            one.tick(time.monotonic())
        if self.slag:
            self.session.later(1.0, self.session.step, self.back)

    def hold(self):
        """Whether he has it now is asked five times a second."""
        session = self.session
        if self.zone and self.zone.tick(time.monotonic()):
            session.set_props(self.zone.eid, {"Status_enabled": 0, "GuideUI_visible": 0})
            self.zone = None
            session.later(1.5, session.step, session.held)
        elif self.zone:
            session.later(0.2, session.step, self.hold)

    def set(self, key, state, **more):
        """Something of the level script is there, or changes."""
        session, thing = self.session, missions.script(self.session.dungeon)[key]
        if state == GONE:
            eid = self.scene.pop(key, None)
            if eid in session.guids:
                session.remove_entity(eid)
            return None
        now = state if isinstance(state, dict) else {"Status_state": state, "changeStatusTime": time.time()} if state else {}
        if self.scene.get(key) in session.guids:
            session.set_props(self.scene[key], now)
        else:
            known = {name: value for name, value in thing["Property"].items() if value not in (None, "", [], {}) and name not in SHAPE}
            if thing["Type"] == "FilterDoor":  # the script does not say what lets one through
                known["canPassBuffID"] = ACCESS
            if thing["Type"] == "LaserEntity":  # beams that turn
                known.update(MovingEnt_curRot=missions.ids(missions.script(session.dungeon), key)["rotation"], MovingEnt_speed=1.0,
                             MovingEnt_rotationBeginTime=time.time(), MovingEnt_rotationPerSecond=SPIN, MovingEnt_needSyncRotate=0,
                             Status_state=THERE)
            self.scene[key] = session.create_in_space(thing["Type"], {
                **known, **missions.ids(missions.script(session.dungeon), key), **now, **more}, missions.place(thing))
        return self.scene[key]

    def take(self):
        """He has the Access Key now."""
        session, eid = self.session, self.key
        self.key = None
        if eid in session.guids:
            session.remove_entity(eid)
        session.leviathan.buff(session.avatar_id, ACCESS)
        self.keyed = True

    def put_down(self):
        """It is where it belongs, or lost."""
        session = self.session
        if self.own:
            strikes.disarm(session, CARRY, self.own)
        if self.cell in session.guids:
            session.remove_entity(self.cell)
        self.cell = self.own = None

    def touched(self):
        """High voltage. The client says it all the time while he is in it without a power cell."""
        now = time.monotonic()
        if self.scene and now > self.shock:
            self.shock = now + EVERY
            self.session.combat.wound(None, VOLTAGE, None)

    def heat(self, warning, shows):
        """The ground gets hot there."""
        if self.session.acts is self:
            self.set(warning, GONE)
            self.set(shows, None)
            self.hot.append(missions.place(missions.script(self.session.dungeon)[shows]))
            if len(self.hot) == 1:
                self.scorch()

    def scorch(self):
        """It hurts him as long as he stands on it."""
        session = self.session
        if session.acts is self and time.monotonic() - session.last_seen < 60:
            x, y, z = session.position
            if any(math.hypot(x - at[0], z - at[2]) < WIDE and abs(y - at[1]) < DEEP / 5 for at in self.hot):
                session.combat.wound(None, HOT, None)
            asyncio.get_running_loop().call_later(EVERY, self.scorch)

    def leave(self, monster, arm):
        """Where an enemy with such a weapon has died it lies, if the level script has any. arm: its name in ARMS."""
        session = self.session
        script = missions.script(session.dungeon) if session.dungeon else {}
        keys = [key for key, thing in script.items() if thing["Type"] == WEAPON]
        if keys:
            form, looks, number, mark, _ = ARMS[arm]
            taken = {key for key, _ in self.cannons.values()}
            key = next((key for key in keys if key not in taken), keys[0])
            self.cannons[session.create_in_space(WEAPON, {
                **missions.ids(script, key), "sunshinePrefabID": looks,
                "GuideUI_visible": 1, **mark, **strikes.usable(number, 0, None, pickUpLiteTransformID=int(form))},
                session.enemies.find(monster).pos)] = key, arm

    def lasts(self, eid):
        """For how many seconds he can keep such a weapon, as the level script says, or -1."""
        return missions.script(self.session.dungeon)[self.cannons[eid][0]]["Interact"].get("pickedLifeTm", -1)

    def expire(self, eid):
        if eid == self.cannon:
            self.drop()

    def fired(self):
        """An empty one is gone, as its bullet settings (noneBulletDestroy) say."""
        if self.cannon and self.session.slot == strikes.HAND and self.session.ammo[strikes.HAND][2] <= 0:
            asyncio.get_running_loop().call_later(1, self.expire, self.cannon)

    def drop(self):
        """He has his own weapon in his hands again."""
        if self.cannon:
            eid, self.cannon = self.cannon, None
            strikes.disarm(self.session, ARMS[self.cannons.pop(eid)[1]][0], self.mine)
            if eid in self.session.guids:
                self.session.remove_entity(eid)

    def clear(self, keep=False):
        """None of these weapons is there any more, and no slag. keep: but the one he has."""
        mine = {self.cannon: self.cannons[self.cannon]} if keep else {}
        if not keep:
            self.drop()
        for one in self.slag:
            one.remove()
        self.slag = []
        for eid in self.cannons.keys() - mine.keys():
            if eid in self.session.guids:
                self.session.remove_entity(eid)
        self.cannons = mine

    def over(self):
        """He leaves the mission: with his own weapon, and without what he has found."""
        self.clear()
        if self.cell:
            self.put_down()
        self.lose()

    def lose(self):
        """The Access Key is gone."""
        if self.keyed:
            self.keyed = False
            self.session.leviathan.buff(self.session.avatar_id, ACCESS, 0)

    def dead(self):
        """He has died: the power cell is back at its place, and he has to get it once more."""
        self.drop()
        for one in self.slag:
            if one.own:
                one.lie(one.home)
        if self.own:
            self.put_down()
            self.fell = True

    def revived(self):
        if self.ride:
            self.ride.revived()
        if self.fell:
            self.fell = False
            story, step = self.session.story, self.session.step
            self.session.next_step(max(number for number in range(step) if "cell" in story[number]))

    def lay(self, step):
        """What he is to shoot. Things that he did not get before are gone."""
        session = self.session
        for eid in self.things:
            session.remove_entity(eid)
        self.things = {}
        self.spots.clear()
        script = missions.script(session.dungeon)
        for key, cls, spot in step.get("breaks", ()):
            health = combat.health(step["kind"], session.combat.scene, session.combat.level)
            known = {name: value for name, value in script[key]["Property"].items() if name in LOOKS}
            eid = session.create_in_space(cls, {**missions.ids(script, key), **known, "charid": step["look"],
                                                "Status_state": CLOSED if cls == PILLAR else THERE,
                                                "maxhp": health, "hp": health, "camp": 3}, spot)
            self.things[eid] = health
            self.spots[eid] = spot
            self.breaks[eid] = key
            if cls == PILLAR:
                session.later(3.0, session.step, lambda eid=eid: eid in self.things and session.set_props(eid, {"Status_state": THERE}))

    def hit(self, thing, damage):
        """Whether the player has hit such a thing. damage: a function, or None for an ability: that is enough."""
        if thing not in self.things:
            return False
        session = self.session
        if damage and self.cannon:
            cost = combat.health(self.step["kind"], session.combat.scene, session.combat.level) / ARMS[self.cannons[self.cannon][1]][4] + 1.0
        else:
            cost = damage(self.step["kind"]) if damage else self.things[thing]
        health = self.things[thing] = self.things[thing] - cost
        if health > 0:
            session.set_props(thing, {"hp": health})
        else:
            del self.things[thing]
            self.spots.pop(thing, None)
            session.set_props(thing, {"hp": 0.0, "Status_state": BROKEN})
            shows = self.step.get("bursts", {}).get(self.breaks.pop(thing, None))
            if shows:
                self.set(shows[0], None)
                if len(shows) > 1:
                    asyncio.get_running_loop().call_later(WARNING, self.heat, *shows)
            if self.step["look"] != TOWER:  # that one stands there broken
                asyncio.get_running_loop().call_later(3, session.remove_entity, thing)
            if not self.things:
                session.later(1.0, session.step, session.held)
        return True

    def show(self, levels):
        """The live server did this for the stones of Ikora's mission. Most fields are about how a part appears: with 0 it is simply there."""
        for name in levels:
            self.session.set_attr(self.data, ["SceneLevelVisibleData", name], {
                **dict.fromkeys(("materialAdditionalTime", "vexWarningTime", "delayTime"), 0.0), **dict.fromkeys(FLAGS, 0),
                "startHideTime": time.time(), "state": SHOW, "soundEffectPosition": [0.0, 0.0, 0.0], "afterPerformRealLevelName": "",
                "transitionalPerformLevelName": ""}, gate.PROP_AMAP)

    def guard(self):
        """Others come, and protect him."""
        _, others, line = self.wards.pop(0)
        self.session.strikes.protect(self.session.enemies.find(self.session.fight[0]), True)
        before = set(self.session.helpers)
        self.session.reinforce(others)
        self.guards = set(self.session.helpers) - before
        if line:
            self.session.say(line)

    def hurt(self, monster, hp):
        """The first enemy of a fight has only so much health left. Returns how much he keeps."""
        session = self.session
        if monster not in session.fight[:1] or not self.step.keys() & {"until", "wards", "cries"}:
            return hp
        full = session.full[monster]
        while self.cries and hp <= self.cries[0][0] * full:
            session.say(self.cries.pop(0)[1])
        if self.wards and hp <= self.wards[0][0] * full:
            hp = self.wards[0][0] * full
            self.guard()
        elif "until" in self.step and hp <= self.step["until"] * full:
            hp = self.step["until"] * full
            session.strikes.protect(session.enemies.find(monster), True)
            self.left = monster
            session.later(1.5, session.step, session.held)
        return hp

    def gone(self, monster):
        """An enemy is dead."""
        enemy = self.session.enemies.find(monster)
        for arm in ARMS:
            if enemy and arm in enemy.prefab_id:
                self.leave(monster, arm)
        if enemy and any(kind in enemy.prefab_id for kind in self.step.get("slag", ())):
            self.slag.append(orbs.Slag(self.session, 0, tuple(enemy.pos), lambda thing: self.hit(thing, None)))
            self.slag[-1].spots = self.spots
            self.session.later(1.0, self.session.step, self.back)
        if monster in self.guards:
            self.guards.discard(monster)
            if not self.guards and self.session.fight:
                self.session.strikes.protect(self.session.enemies.find(self.session.fight[0]), False)
