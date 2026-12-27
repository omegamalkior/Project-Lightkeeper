"""The other players: whoever is in the same place is an entity of the class Avatar for this client.

Once a second (tick) we compare who is there with who is shown. So coming, going, travelling and a lost connection are one case. In between, what
changes about a player goes on to those who see him: where he is, and the properties in PUBLIC. Nothing else about him leaves the server.

DRGATE_GHOST=1: somebody who does not exist walks in front of the player, to look at this with one client."""
import base64
import copy
import math
import os
import time
import types

import chat
import gate

# What others may know. Role_roleData and Backpack_weaponData, with all that he owns, are not among it
PUBLIC = ("name", "uid", "charid", "bodyType", "level", "pronoun", "voice", "hp", "maxhp", "shield", "maxshield", "camp", "Role_roleID", "Role_lastFormalRoleId",
          "Reliquary_nowReliquaryID", "Head_faceID", "Head_faceCreateData", "Dress_dressData", "Equip_weaponUid",
          "Equip_showWeaponItems", "Weapon_usingSlot")
SILENT = 15  # seconds without a word: he is gone. The client says something every few seconds; ours
EVERY = 1.0  # seconds
LONG = 4000  # characters of what a client says about one thing it does; more than that goes to nobody. Ours
IDLE = {"activeStateKeys": ["LowerIdle", "UpperIdle"], "activeStateParams": {}, "suspendStateKeys": [], "suspendStateParams": {}}

ALONE = "Loading", "Teleport", 329, 241, 61, 33  # states and commands of the arrival: nobody else has anything to do with it


class Others:
    def __init__(self, session):
        self.session, self.public, self.shown, self.next = session, {}, {}, 0.0  # shown: entity id: session of the player
        self.ghost = None

    def login(self, props):
        self.public = {name: copy.deepcopy(props[name]) for name in PUBLIC if name in props}
        # The client shows a player only when he has his weapon. For others, it takes it from these two (EquipComponent.GetEquipDataByUID)
        self.public["Equip_showWeaponItems"] = {**{slot: self.weapon(uid) for slot, uid in props.get("Equip_weaponUid", {}).items() if self.weapon(uid)},
                                                **self.public.get("Equip_showWeaponItems", {})}

    def weapon(self, uid):
        """What others see of a weapon."""
        found = getattr(self.session, "weapons", {}).get(uid) or {}
        return {"weaponID": found["weaponID"], "dyeColor": found.get("dyeColor", 0)} if found.get("weaponID") else None

    def reset(self):
        """The client drops everything of a place by itself when it leaves it."""
        for eid in self.shown:
            self.session.guids.pop(eid, None)
        self.shown = {}

    def there(self, now):
        """The players in the same place: {entity id: session}."""
        me, found = self.session, {}
        for one in list(getattr(me.proto, "sessions", {}).values()):
            if self.together(one, now):
                found[one.avatar_id] = one
        if os.environ.get("DRGATE_GHOST"):
            self.ghost = self.ghost or ghost(me)
            found[self.ghost.avatar_id] = self.ghost
        return found

    def tick(self, now):
        me = self.session
        if not (me.avatar_id and me.settled):
            return
        if self.ghost and self.ghost.avatar_id in self.shown:
            self.ghost.walk(now)
            self.place(self.ghost, 1.5)
        if now < self.next:
            return
        self.next = now + EVERY
        there = self.there(now)
        for eid in [eid for eid, one in self.shown.items() if there.get(eid) is not one]:
            self.hide(eid)
        for eid in [eid for eid in there if eid not in self.shown]:
            self.show(eid, there[eid])

    def show(self, eid, one):
        self.shown[eid] = one
        self.session.create_in_space("Avatar", copy.deepcopy(one.others.public), one.position, eid)
        self.place(one, 0.0)

    def hide(self, eid):
        self.shown.pop(eid, None)
        self.session.remove_entity(eid)

    def again(self, eid):
        """The client has lost him: once more, but as he is and where he is now."""
        one = self.shown.get(eid)
        if one:
            self.hide(eid)
            if one is self.ghost or self.together(one):
                self.show(eid, one)
        return bool(one)

    def place(self, one, speed):
        import enemies  # it needs gate, which has this module
        self.session.call("update_aoi_info", gate.pb_field(1, enemies.position_info(
            self.session.guids[one.avatar_id], one.position, one.yaw, speed)), quiet=True)

    def watching(self):
        """Those who see this player. Between two ticks one of them may have left already."""
        me = self.session
        return [one for one in list(getattr(me.proto, "sessions", {}).values())
                if one is not me and one.others.shown.get(me.avatar_id) is me and self.together(one)]

    def seen(self):
        """The players that he sees."""
        return [one for one in self.shown.values() if one is not self.ghost and self.together(one)]

    def together(self, one, now=None):
        """Whether another player is here: still connected, on his feet, and in the same place."""
        me, now = self.session, time.monotonic() if now is None else now
        return bool(one is not me and not one.over and one in getattr(me.proto, "sessions", {}).values() and now - one.last_seen < SILENT and one.avatar_id and one.others.public
                    and one.arrived and me.arrived and one.avatar.get("roleid") != me.avatar.get("roleid") and chat.place(one) == chat.place(me))

    def moved(self, speed):
        for one in self.watching():
            one.others.place(self.session, speed)

    def does(self, call, what, *rest):
        """A jump, a sprint, a shot: the client says what its player does (EntityState), and has a call for each to say it of somebody else."""
        if not isinstance(what, (int, str)) or not all(isinstance(more, (dict, type(None))) for more in rest) or len(repr((what, rest))) > LONG:
            return
        if self.session.settled and what not in ALONE:
            for one in self.watching():
                one.entity_call(call, what, *rest, eid=self.session.avatar_id)

    def changed(self, props):
        """The server has changed properties of this player."""
        props = {name: copy.deepcopy(value) for name, value in props.items() if name in PUBLIC}
        self.public.update(props)
        for one in self.watching() if props else ():
            one.set_props(self.session.avatar_id, props)

    def changed_at(self, path, value, oper):
        """The same for one field inside of a property."""
        if path[0] not in PUBLIC or oper not in (None, gate.PROP_AMAP):  # the others are for lists, which none of them has
            return
        if path[0] == "Equip_weaponUid" and len(path) == 2 and self.weapon(value):  # first what it is
            self.changed_at(["Equip_showWeaponItems", path[1]], self.weapon(value), gate.PROP_AMAP)
        if len(path) == 1:
            self.public[path[0]] = copy.deepcopy(value)
        else:
            at = self.public.setdefault(path[0], {})
            for name in path[1:-1]:
                at = at.setdefault(name, {})
            if value is None:
                at.pop(path[-1], None)
            else:
                at[path[-1]] = copy.deepcopy(value)
        for one in self.watching():
            one.set_attr(self.session.avatar_id, path, value, oper)


class Handlers:
    """What the player does, for GateSession. State.Handle is in sparrow.py."""
    def cs_State__EnterState(self, eid, state, *rest):
        self.others.does("State.EnterStateFromRPC", state, *rest or ({},))

    def cs_State__LeaveState(self, eid, state, *rest):
        self.others.does("State.LeaveStateFromRPC", state)

    def cs_State__SuspendState(self, eid, state, *rest):
        self.others.does("State.SuspendStateFromRPC", state)

    def cs_State__ResumeState(self, eid, state, *rest):
        self.others.does("State.ResumeStateFromRPC", state)

    def cs_State__HandleByList(self, eid, commands, *rest):
        for command in commands if isinstance(commands, (list, tuple)) else ():
            self.others.does("State.HandleFromRPC", command)


def ghost(me):
    """Somebody who looks like the player and walks to and fro in front of where he stands now."""
    x, y, z = me.position
    ahead, aside = (math.sin(me.yaw), math.cos(me.yaw)), (math.cos(me.yaw), -math.sin(me.yaw))
    one = types.SimpleNamespace(avatar_id=base64.b64encode(gate.object_id()), position=(x, y, z), yaw=0.0,
                                others=types.SimpleNamespace(public={**me.others.public, "name": "Test Guardian", "uid": 1}))

    def walk(now):
        way = now * 1.5 % 10  # metres: five there, five back
        side = (way if way < 5 else 10 - way) - 2.5
        one.position = x + 2 * ahead[0] + side * aside[0], y, z + 2 * ahead[1] + side * aside[1]
        one.yaw = me_yaw + (math.pi / 2 if way < 5 else -math.pi / 2)
    me_yaw = me.yaw
    walk(0.0)
    one.walk = walk
    return one
