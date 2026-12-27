"""The characters that the player can be: Wolf, Ikora and the others (CHARACTERS in the menu).

On the live server he got them one by one, from the draws (draws.py). Here everybody has all of them.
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


def pack(value):
    """A property for the database. That is JSON, where the keys of a map are texts: one that is a number becomes "7", and a
    text that looks like a number "'7"."""
    if isinstance(value, dict):
        return {("'" + key if key.lstrip("-").isdigit() or key[:1] == "'" else key) if isinstance(key, str) else str(key): pack(more)
                for key, more in value.items()}
    return [pack(more) for more in value] if isinstance(value, (list, tuple)) else value


def unpack(value):
    if isinstance(value, dict):
        return {key[1:] if key[:1] == "'" else int(key) if key.lstrip("-").isdigit() else key: unpack(more) for key, more in value.items()}
    return [unpack(more) for more in value] if isinstance(value, list) else value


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
        return {"Role_roleID": self.role, "Role_lastFormalRoleId": self.role, "Reliquary_nowReliquaryID": int(self.role[1:]),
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
        self.role, avatar = role, self.session.avatar
        # Wolf's face, as the player has made it on the role screen: one sees it in Haven. The client needs both, or none
        face = {"Head_faceID": avatar["faceId"], "Head_faceCreateData": avatar["faceCreateData"]} if avatar.get("faceCreateData") else {}
        # kept, roles: of a character that comes from the live game (tools/character.py)
        props = {**face, **({} if alone else unpack(avatar.get("kept", {}))), **self.looks(), "Backpack_weaponData": {}, "Role_roleData": {}}
        for each in [role] if alone else {role: None, **everybody()}:
            gear = gate.loadout(roleid, int(each[1:]))
            gear["Role_roleData"][each].update({"proficiency": 0, "proficiencyLevel": 1, **unpack(avatar.get("roles", {}).get(each, {}))})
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

    def practise(self, more):
        """More proficiency for who he is now: what an activity costs, when he gets its reward (rewards.py), and a little for a bounty."""
        if not more:
            return
        data = self.session.relics.saved(self.role)
        data["proficiency"] = data.get("proficiency", 0) + more
        steps = combat.table("RoleProficiencyData").values()
        data["proficiencyLevel"] = max(1, sum(step["activeScore"] <= data["proficiency"] for step in steps))
        gate.DB.save()
        for name in ("proficiency", "proficiencyLevel"):
            self.session.set_attr(self.session.avatar_id, ["Role_roleData", self.role, name], data[name])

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
            target = int(role[1:])

            def choose(draft):
                draft.system("avatar")["role"] = role
                draft.system("play")["character"] = target
                return True

            if profile.transact(avatar["roleid"], choose):
                return True
            if avatar.get("role") == role and hasattr(profile, "read"):
                return profile.read(avatar["roleid"]).system("play").get("character") == target
            return False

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
        session.relics.become(role)
        session.artifacts.become()
        session.sparrow.show()
        session.wardrobe.show()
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

    def _save_equips(self, updates, slot):
        """Persist weapon slot assignments before changing the live roster or client."""
        avatar = self.session.avatar
        saved_updates = tuple((other, "" if mine is None else mine) for other, mine in updates)

        def apply(equips):
            for other, value in saved_updates:
                slots = equips.get(other)
                if not isinstance(slots, dict):
                    slots = equips[other] = {}
                slots[slot] = value

        profile = getattr(gate.DB, "profile", None)
        if hasattr(profile, "transact"):
            def commit(draft):
                saved = draft.system("avatar")
                equips = saved.get("equips")
                if not isinstance(equips, dict):
                    equips = saved["equips"] = {}
                apply(equips)
                return True

            if profile.transact(avatar["roleid"], commit):
                return True
            equips = avatar.get("equips")
            return isinstance(equips, dict) and all(
                isinstance(equips.get(other), dict) and equips[other].get(slot) == value
                for other, value in saved_updates
            )

        present = "equips" in avatar
        existing = avatar.get("equips")
        if isinstance(existing, dict):
            previous = {other: (dict(existing[other]) if isinstance(existing[other], dict) else existing[other])
                        for other, _ in saved_updates if other in existing}
            missing = [other for other, _ in saved_updates if other not in existing]
            equips = existing
        else:
            previous = existing
            missing = None
            equips = avatar["equips"] = {}
        apply(equips)
        try:
            gate.DB.save()
        except Exception:
            if not present:
                avatar.pop("equips", None)
            elif missing is None:
                avatar["equips"] = previous
            else:
                for other in missing:
                    equips.pop(other, None)
                equips.update(previous)
            raise
        return True

    def equip(self, role, slot, uid):
        """A weapon for one of them. If another one carries it, he gets the old one for it."""
        session, me = self.session, self.session.avatar_id
        if role not in self.equips or uid not in session.weapons:
            return
        old = self.equips[role].get(slot)
        others = [r for r, worn in self.equips.items() if r != role and worn.get(slot) == uid]
        if old == uid and not others:
            return
        updates = ((role, uid), *((r, old if i == 0 and old != uid else None) for i, r in enumerate(others)))
        if not self._save_equips(updates, slot):
            return
        for other, mine in updates:
            if other == role and old == uid:
                continue
            if mine is None:
                self.equips[other].pop(slot, None)
            else:
                self.equips[other][slot] = mine
            session.set_attr(me, ["Role_roleData", other, "equips", slot], mine)
            if other == self.role:
                session.set_attr(me, ["Equip_weaponUid", slot], mine)
                if mine is None:
                    session.equipped.pop(slot, None)
                    session.ammo.pop(slot, None)
                    if session.slot == slot:
                        session.slot = ""
                        session.set_props(me, {"Weapon_usingSlot": ""})
                        if session.ammo:
                            session.draw(next(iter(session.ammo)))
                    if not session.equipped and hasattr(session.abilities, "hold"):
                        session.abilities.hold(None)
                else:
                    was_empty = not session.equipped
                    session.take(slot, mine)
                    if (was_empty and getattr(session, "arrived", False) and not session.ammo
                            and getattr(session, "spaceno", None)
                            and not combat.table("SpaceData").get(str(session.spaceno), {}).get("NonCombatArea")):
                        session.arm()
                        session.draw(slot)
            session.entity_call("Role.SwitchRoleEquip", other, slot, old if other == role else uid, mine, eid=me)
        session.relics.measure(role)
        gate.DB.save()  # the equips are saved before (_save_equips); this keeps what measure() has found
        session.quests.event("ChangeEquip", itemID=rewards.item_of("weapons", session.weapons[uid]))
        session.handbook.check()
