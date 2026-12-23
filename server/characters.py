"""The characters that the player can be: Wolf, Ikora and the others (CHARACTERS in the menu).

On the live server he got them one by one. The way to them (DRAW) is not there yet, so everybody has all of them.
Tables: RoleData (what a character looks like, the weapons he begins with), ReliquaryData (his skills, see abilities.py)."""
import functools
import time

import abilities
import combat
import gate
import rewards

WOLF = "h308"  # the only initRole of RoleData. What he looks like is up to the player


@functools.lru_cache(None)
def everybody():
    """The characters of the game: role -> RoleData. (The others are for a trial or a mission, or were never finished.)"""
    return {role: data for role, data in combat.table("RoleData").items() if role[0] == "h" and data.get("isFormal")} or {WOLF: {}}


def relic(role):
    """What this character takes into his hands for an ability, such as Wolf's sword."""
    return combat.table("ReliquaryData").get(role[1:], {}).get("weaponID")


class Characters:
    """Those of a session's player."""
    def __init__(self, session):
        self.session = session
        self._owner = None
        self.role = WOLF  # who he is now
        self.equips = {}  # role -> {slot: uid of the weapon}

    def looks(self):
        """The properties that say who the player is."""
        avatar, data = self.session.avatar, everybody().get(self.role, {})
        prefab = avatar.get("prefabID") if self.role == WOLF else data.get("charid")
        return {"Role_roleID": self.role, "Reliquary_nowReliquaryID": int(self.role[1:]),
                "charid": prefab or gate.DEFAULT_PREFAB,  # without one (no role screen yet) the player's Audio component fails
                "bodyType": avatar.get("bodyType", 0) if self.role == WOLF else data.get("bodyType", 0)}

    def props(self, roleid, role, alone=False):
        """For the login: who plays, and all of them with their weapons. alone: only that one."""
        # Single-character entry skips ready(). A previous roster must not
        # remain selectable, but the same player's checkpoint can carry ammo.
        owner = str(roleid)
        if (self._owner is not None and owner != self._owner) or (alone and self.equips):
            self.equips = {}
            self.session.equipped = {}
            self.session.ammo = {}
            self.session.slot = ""
        self._owner = owner
        self.role = role
        props = {**self.looks(), "Backpack_weaponData": {}, "Role_roleData": {}}
        for each in [role] if alone else {role: None, **everybody()}:
            gear = gate.loadout(roleid, int(each[1:]))
            for name in ("Backpack_weaponData", "Role_roleData"):
                props[name].update(gear[name])
        return props

    def ready(self, props):
        """The login goes on: which weapon is whose is settled now (Rewards.props), so he can take those of his character."""
        # Rewards may have removed a starting weapon. Keep each card and the
        # active slots consistent with the remaining backpack records.
        self.equips = {}
        for role, data in props["Role_roleData"].items():
            slots = data["equips"]
            for uid in slots.values():
                if uid not in self.session.weapons:
                    slots = {slot: item for slot, item in slots.items() if item in self.session.weapons}
                    data["equips"] = slots
                    break
            self.equips[role] = slots
        weapons = self.wear()
        props["Equip_weaponUid"] = dict(self.equips[self.role])
        props.update(self.session.abilities.first(self.role, next(iter(weapons.values()), None)))
        if relic(self.role):
            uid, record = self.relic()
            props["Backpack_weaponData"] = {**props["Backpack_weaponData"], uid: record}  # but not in his bag
            props["Equip_weaponUid"]["superability"] = uid

    def wear(self):
        """The weapons of the character are the player's now: slot -> weapon."""
        session = self.session
        session.equipped = {slot: (uid, session.weapons[uid]["weaponID"]) for slot, uid in self.equips[self.role].items() if uid in session.weapons}
        return {slot: weapon for slot, (_, weapon) in session.equipped.items()}

    def relic(self):
        uid = f"{self.session.avatar['roleid']}{self.role}relic"
        return uid, gate.weapon_record(uid, relic(self.role), int(time.time()))

    def _save_selection(self, role):
        """Persist the choice before leaving the current character."""
        avatar = self.session.avatar
        profile = getattr(gate.DB, "profile", None)
        if hasattr(profile, "transact"):
            # The shared profile exposes both representations of this choice.
            def choose(draft):
                draft.system("avatar")["role"] = role
                draft.system("play")["character"] = int(role[1:])
                return True

            return profile.transact(avatar["roleid"], choose)

        present, previous = "role" in avatar, avatar.get("role")
        avatar["role"] = role
        try:
            gate.DB.save()
        except Exception:
            if present:
                avatar["role"] = previous
            else:
                avatar.pop("role", None)
            raise
        return True

    def take(self, role):
        """The player is somebody else from now on."""
        session, me = self.session, self.session.avatar_id
        if role == self.role or role not in self.equips:
            return
        if not self._save_selection(role):
            return
        previous, worn = self.role, session.equipped
        session.abilities.leave()
        session.set_props(me, {"Role_preSwitchRoleID": role})
        self.role = role
        weapons = self.wear()
        for slot in worn:
            if slot not in session.equipped:
                session.set_attr(me, ["Equip_weaponUid", slot], None)
        for slot, (uid, _) in session.equipped.items():
            session.set_attr(me, ["Equip_weaponUid", slot], uid)
        if relic(role):
            uid, record = self.relic()
            session.set_attr(me, ["Backpack_weaponData", uid], record)
            session.set_attr(me, ["Equip_weaponUid", "superability"], uid)
        elif relic(previous):
            session.set_attr(me, ["Equip_weaponUid", "superability"], None)
        session.abilities.become(role, next(iter(weapons.values()), None))
        session.combat.recover(role)
        appearance = self.looks()
        if session.slot and session.slot not in session.equipped:
            appearance["Weapon_usingSlot"] = session.slot = ""
        session.set_props(me, appearance)
        session.entity_call("Reliquary.ReliquarySwitchFinish", int(role[1:]), eid=me)
        session.set_props(me, {"Role_preSwitchRoleID": ""})
        armed = bool(session.ammo)
        session.ammo.clear()
        if not session.equipped or not session.arrived:
            return
        # Empty hands also mean empty ammo in a combat area. Use the same
        # area rule as arrival when we switch back to an armed character.
        if not worn and getattr(session, "spaceno", None):
            armed = not combat.table("SpaceData").get(str(session.spaceno), {}).get("NonCombatArea")
        if armed:
            session.arm()
            session.draw(next(iter(session.equipped)))

    def equip(self, role, slot, uid):
        """A weapon for one of them. If another one carries it, he gets the old one for it."""
        session, me, old = self.session, self.session.avatar_id, self.equips[role].get(slot)
        for other, mine in ((role, uid), *((r, old) for r, worn in self.equips.items() if r != role and worn.get(slot) == uid)):
            self.equips[other][slot] = session.avatar.setdefault("equips", {}).setdefault(other, {})[slot] = mine
            session.set_attr(me, ["Role_roleData", other, "equips", slot], mine)
            if other == self.role:
                session.set_attr(me, ["Equip_weaponUid", slot], mine)
                session.take(slot, mine)
            session.entity_call("Role.SwitchRoleEquip", other, slot, uid if mine == old else old, mine, eid=me)
        gate.DB.save()
        session.quests.event("ChangeEquip", itemID=rewards.item_of("weapons", session.weapons[uid]))
