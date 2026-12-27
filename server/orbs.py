"""Orbs that the player carries and throws: those of the Narrow Encounter of the Leviathan (leviathan.py), and slag (courses.py). The client makes
the throw by itself, with its own aim, and says where the orb is and what it hits (MissileEntity). docs/leviathan.md has more."""
import math
import time

import strikes

FORM = "10016"  # SkillLiteTransformData: he holds the orb, and the fire button throws it (skill 210026)
LOOKS = {1: "s5742", 2: "s5743", 3: "s5744"}  # element -> model: SunshinePrefabData, LeviathanFlagshipBallArc, ...Solar and ...Void
BULLET = 587  # the prefab: what flies
TARGETS = ["RaidSeductionHitTarget", "Monster"]  # what it stops at. The prefab: only the first, the targets of the older raid; enemies are ours
BACK = 15.0  # seconds that an orb lies somewhere before it is back where it came from; ours. The client shows them
SLAG = "genakurongzha"  # SunshinePrefabData: the slag of The Foundry. Its form is 10012, its bullet 581
MIDDLE = 0.8  # metres: so near to the middle of a Shield Core it has hit it; ours
HIGHER = 1.0  # metres: an orb lies so much above the ground; ours


class Orb:
    """One orb. hit: called with the id of an enemy that it hits, says whether that uses it up."""
    form, kind = FORM, "RaidSeductionFragment"

    def __init__(self, session, element, home, hit):
        self.session, self.element, self.home, self.hit = session, element, home, hit
        self.until = math.inf
        self.eid, self.own, self.flies = None, None, False  # own: the slot of the weapon he had, while he carries it
        self.lie(home)

    def lie(self, spot):
        """It is there, and can be taken."""
        self.remove()
        away = spot != self.home
        self.until = time.monotonic() + BACK if away else math.inf
        self.eid = self.session.create_in_space(self.kind, self.props(away), (spot[0], spot[1] + HIGHER, spot[2]))

    def props(self, away):
        """away: it is not where it came from."""
        return {"charid": LOOKS[self.element], "MissileEntity_trueBulletID": BULLET, "MissileEntity_lockAndHit": True,
                "MissileEntity_isLockAvatar": True, "MissileEntity_filterEntityTypeList": TARGETS, "GuideUI_visible": 1,
                "GuideUI_template": "GH2Ball",
                "refreshCountdown": time.time() + BACK if away else 0.0, **strikes.usable(186, 0, None, pickUpLiteTransformID=int(self.form))}

    def remove(self):
        self.put_away()
        if self.eid:
            self.session.remove_entity(self.eid)
        self.eid, self.flies = None, False

    def put_away(self):
        """His hands are empty again."""
        if self.own:
            strikes.disarm(self.session, self.form, self.own)
            self.own = None

    def take(self):
        if not self.own and not self.flies:
            self.until = math.inf
            self.own = strikes.arm(self.session, self.form, self.eid, {"belongEtsName": "", "entityType": self.kind, "entityKey": ""})

    def fly(self, spot):
        """The client says where it is, several times a second: the first time he has just thrown it."""
        if self.own:
            self.flies, self.until = True, time.monotonic() + BACK
            self.put_away()
            self.session.set_props(self.eid, {"Interact_carryOwnerID": ""})

    def land(self, spot=None, enemy=None):
        """It has hit something. Nowhere: it has fallen out of the place."""
        if enemy and self.hit(enemy):
            self.remove()
        else:
            self.lie((spot[0], spot[1] - HIGHER, spot[2]) if spot else self.home)

    def tick(self, now):
        if now > self.until:
            self.lie(self.home)


class Slag(Orb):
    """What some Cabal of The Foundry leave. Thrown at a Shield Core or a Stabilizer it breaks that."""
    form, kind = "10012", "InteractMissileEntity"

    def fly(self, spot):
        """Now and then it ends in the middle of what he aims at, and the client does not call that a hit. spots: what there is, set by courses.py."""
        super().fly(spot)
        for thing, place in list(self.spots.items()):
            if self.eid and math.hypot(spot[0] - place[0], spot[2] - place[2]) < MIDDLE and self.hit(thing):
                self.remove()

    def props(self, away):
        return {"charid": "s3127", "sunshinePrefabID": SLAG, "MissileEntity_trueBulletID": 581, "MissileEntity_lockAndHit": True,
                "MissileEntity_filterEntityTypeList": ["Destructible"], "GuideUI_visible": 1, **strikes.usable(
                    10007, 0, None, pickUpLiteTransformID=int(self.form))}
