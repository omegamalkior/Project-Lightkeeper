"""The passcodes of the prison: a big screen shows a sign, and of the terminals below it only the one whose own screen shows the same is right
(docs/strikes.md, "Passcodes"). A step of a course with the key `code` has one."""
import itertools
import math
import random

import missions
import strikes

# Status_state (UConst.SceneEntityStatus): the client shows a sign when it is RIGHT or WAITS
RIGHT, WRONG, WAITS = 2, 3, 4
IDENTIFYING, UNIDENTIFIED = 5, 7  # of a terminal: the ring around its button is blue or red
OUTSIDE, INSIDE = (1, 2, 3, 4), (2, 3, 4, 5)  # UConst.GraphicTagType: a sign is one of these with one of those in it
INNER, OUTER, WHOLE = 1, 2, 3  # UConst.HalfPatternFlagEnum: what of it the screen of a terminal shows
DARK, BRIGHT = 0, 11  # halfFlag of the big screen: which of the two parts shine
INTERACT = 99  # InteractData: "Interact"
NEARER = 1.0  # metres: where the level script puts it, the sign is behind the big screen; ours
MISMATCH = "gt01206"  # MessageData: only the raid has one
AGAIN = 3.0  # seconds until a terminal that was wrong can be used again; ours


class Code:
    """One that is still to be entered. screens: the names of the big one and of the sign on it, terminals: (its name, that of its own
    screen) of each. halves: every terminal shows only a part, and two of them make the sign."""
    def __init__(self, session, screens, terminals, halves=False):
        self.session, self.halves, self.things = session, halves, missions.script(session.dungeon)
        self.by = {thing["Edit"].get("editName"): key for key, thing in self.things.items()}
        if halves:
            some = len(terminals) // 2
            signs = [(sign, 0, OUTER) for sign in random.sample(OUTSIDE, some)] + [(0, sign, INNER) for sign in random.sample(INSIDE, some)]
            right, sign = {signs[0], signs[-1]}, (signs[0][0], signs[-1][1])
        else:
            signs = [(*sign, WHOLE) for sign in random.sample([*itertools.product(OUTSIDE, INSIDE)], len(terminals))]
            right, sign = {signs[0]}, signs[0][:2]
        random.shuffle(signs)
        self.all, self.done, self.wrong, self.taken = [], False, set(), set()
        back, front = screens
        self.back = self.put(back, None, Status_state=WAITS)
        self.sign = self.put(front, self.nearer(front, [name for name, _ in terminals]), graphicTag=sign[0], graphicPointTag=sign[1],
                             halfFlag=DARK, Status_state=WAITS)
        self.terminals = {}  # entity id -> the entity id of its screen
        self.right = set()  # those that are still to be used
        for (name, screen), one in zip(terminals, signs):
            shown = self.put(screen, None, graphicTag=one[0], graphicPointTag=one[1], halfPatternFlag=one[2], Status_state=WAITS)
            eid = self.put(name, None, Status_state=IDENTIFYING, **strikes.usable(INTERACT, 0, None))
            self.terminals[eid] = shown
            if one in right:
                self.right.add(eid)

    def nearer(self, name, others):
        """A little nearer to those who look at it from the terminals."""
        spot = missions.place(self.things[self.by[name]])
        middle = [sum(axis) / len(others) for axis in zip(*(missions.place(self.things[self.by[other]]) for other in others))]
        far = math.dist(spot[::2], middle[::2])
        return [a + (b - a) / far * NEARER * (axis != 1) for axis, (a, b) in enumerate(zip(spot, middle))]

    def put(self, name, spot, **props):
        key = self.by[name]
        thing = self.things[key]
        eid = self.session.create_in_space(thing["Type"], {
            **missions.ids(self.things, key), "charid": thing["Property"]["charid"], **props}, spot or missions.place(thing))
        self.all.append(eid)
        return eid

    def use(self, eid):
        """He enters what this one shows. Whether the passcode is complete now."""
        if eid not in self.terminals or self.done:
            return False
        session, screen = self.session, self.terminals[eid]
        if eid in self.right:
            self.right.discard(eid)
            self.taken.add(eid)
            session.set_props(screen, {"Status_state": RIGHT, "acceptCounts": 2})
            self.done = not self.right
            if self.done:
                session.set_props(self.back, {"Status_state": RIGHT})
                session.set_props(self.sign, {"Status_state": RIGHT, "halfFlag": BRIGHT, "acceptCounts": 2})
        elif eid not in self.wrong and eid not in self.taken:
            self.wrong.add(eid)
            session.set_props(screen, {"Status_state": WRONG})
            session.set_props(eid, {"Status_state": UNIDENTIFIED})
            if self.halves:
                session.entity_call("ShowTipsByMessageID", MISMATCH, eid=session.avatar_id)
            session.later(AGAIN, session.step, lambda: self.clear(eid, screen))
        return self.done

    def clear(self, eid, screen):
        self.wrong.discard(eid)
        if screen in self.session.guids:
            self.session.set_props(screen, {"Status_state": WAITS})
            self.session.set_props(eid, {"Status_state": IDENTIFYING})

    def remove(self):
        for eid in self.all:
            if eid in self.session.guids:
                self.session.remove_entity(eid)
