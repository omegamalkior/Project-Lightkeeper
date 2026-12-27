"""What there is to see on the way through the first mission (docs/prologue.md, "On the way"): marks where to jump, birds that fly up, deer
and a building that falls, the signs that Zev gives, and the button with the words of the mission.

The places are those of the level script. When something happens, and for how long, is from the recording."""
import asyncio
import functools
import math
import time

import combat
import gate
import hotfix
import missions

BIRDS = {  # SceneEffect, by its key in the level script: a flock that he scares up -> where, and how near he has to be
    "UeT9dPkGQN9k5VmsUFobNm": ((-259.7, 124.2, 307.3), 4.0), "36EYaFXUxjs9dcNWfKsY5h": ((-548.4, 101.5, 384.3), 5.0)}
PERCHED, IN_VIEW = ("q6PqLn8BHMPVD6kmVSvGLH", "vtYJdU2xpFNboKCYqC3EbB", "4Xqp6U3tmgRSm8zKqATR9b"), 70.0  # birds that sit there; from how far on: ours
SCENES = {  # TimelineMovieData: a film that repeats its beginning until the player gets there -> where that is, and how near
    "cj_m1_xiaolu001": ((-448.1, 120.0, 180.9), 6.0), "cj_m1_daotache": ((-443.3, 124.1, 214.2), 6.0),
    "cj_m1_xiaolu002": ((-467.5, 121.1, 258.4), 6.0)}
FLOWN = 12.0  # seconds until the birds are gone; ours
NOTICE, THUMB, HEART = (f"icon_ghost_{name}.png" for name in ("Exclamation", "Thumbup", "Heart"))  # what Zev shows: pictures of the client
QUICK_MESSAGE = 50  # PingData
WORDS = "Task_etsKeyWords"  # what the button with the words of the mission shows: NarrativeKeywordData, and 1 for where he is, 2 for where he goes


class Sights:
    def __init__(self, session):
        self.session = session
        self.framed = False  # the client knows what the bubble of a Ghost looks like
        self.forget()

    def forget(self):
        """The player travels. The client drops them by itself."""
        self.sitting = {}  # those that sit there now: {key: entity}
        self.marks = []  # the entities of the marks of this step
        self.scared = set()  # the birds that are gone
        self.scenes = set()  # the films that repeat
        self.told = False  # the button with the words is there

    def effect(self, key):
        """An effect of the level script. createTime: the client leaves out what is over when it hears of it."""
        thing = missions.script(self.session.mission).get(key)
        return thing and self.session.create_in_space("SceneEffect", {
            **missions.ids(missions.script(self.session.mission), key), "createTime": time.time()}, thing["Property"]["position"])

    def remove(self, eid):
        if eid in self.session.guids:
            self.session.remove_entity(eid)

    def mark(self, keys):
        """The marks of this step, instead of those before."""
        for eid in self.marks:
            self.remove(eid)
        self.marks = [eid for key in keys if (eid := self.effect(key))]

    def begin(self, films):
        """Films that show something far away, over and over. The player goes on meanwhile."""
        for film in films:
            self.scenes.add(film)
            self.session.set_attr(self.session.avatar_id, ["Movie_sceneMontageMap", film], {
                "movieID": film, "movieTime": 0.0, "waitNextJump": False, "startDt": time.time()}, gate.PROP_AMAP)

    def pass_by(self, position):
        """The player is there now."""
        for key, (place, near) in BIRDS.items():
            if key not in self.scared and math.dist(position, place) < near:
                self.scared.add(key)
                if birds := self.effect(key):
                    asyncio.get_running_loop().call_later(FLOWN, self.remove, birds)
        for key in PERCHED:
            thing = missions.script(self.session.mission).get(key)
            seen = thing and math.dist(position, thing["Property"]["position"]) < IN_VIEW
            if seen and key not in self.sitting:
                self.sitting[key] = self.effect(key)
            elif not seen and key in self.sitting:
                self.remove(self.sitting.pop(key))
        for film in [film for film in self.scenes if math.dist(position[::2], SCENES[film][0][::2]) < SCENES[film][1]]:
            self.go_on(film)

    def go_on(self, film):
        """The film does not repeat its beginning any more: the rest of it comes."""
        self.scenes.discard(film)
        loop = combat.table("TimelineMovieData").get(film, {}).get("lastLoop", 0.0)
        self.session.set_attr(self.session.avatar_id, ["Movie_sceneMontageMap", film, "movieTime"], loop)

    def over(self, film):
        """Whether it was one of these films that is over."""
        if film not in SCENES:
            return False
        self.scenes.discard(film)
        self.session.set_attr(self.session.avatar_id, ["Movie_sceneMontageMap", film], None)
        return True

    def tip(self, text):
        """What the client shows beside Zev (GhostTipsUI) until it changes."""
        who = self.session.zev.eid.decode() if text else ""
        for field, value in ("content", text), ("fromID", who):
            self.session.set_attr(self.session.avatar_id, ["MainUIControl_ghostTips", field], value)

    def sign(self, image, seconds=None):
        """Zev shows what he thinks. It is the picture that a player of the team can send (PingData, type quickMsg); the client says how long."""
        zev = self.session.zev.eid
        if zev in self.session.guids:
            if not self.framed:
                self.framed = True
                hotfix.send(self.session, hotfix.ghost_bubble((NOTICE, THUMB, HEART)))
            self.session.entity_call("Ping.EnsureAddPingData", zev.decode(), {QUICK_MESSAGE: [{
                "spaceNo": self.session.spaceno, "targetId": zev.decode(), "bubbleId": image}]}, True, eid=self.session.avatar_id)

    def signs(self, signs):
        """signs: (after how many seconds, image, for how many seconds)."""
        for wait, image, seconds in signs:
            self.session.later(wait or 0.1, self.session.step, functools.partial(self.sign, image, seconds))

    def words(self, words):
        """What one can read about in this part of the mission: {NarrativeKeywordData: 0, 1 or 2}."""
        self.told = bool(words)
        self.session.set_props(self.session.avatar_id, {WORDS: [{"word": word, "status": status} for word, status in words.items()]})
