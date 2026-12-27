"""Exotic Refinement (Modify > Exotic Refinement, docs/upgrades.md): the catalyst of an exotic weapon and what comes after it. All weapons of the same
kind share it.

Tables of the client: WeaponCatalystNodeData (what a node costs, needs and is worth), WeaponCatalystData (the catalyst of a weapon and the perks of
its nodes) and PerkItemData (what these do). Saved in avatar["catalysts"]."""
import collections

import combat
import gate
import perks
import relics
import rewards

MAIN, FIRST = 1, 1  # UConst.WeaponCatalystConst: the group with the catalyst itself, and its node
OPEN = 30303  # ConstData.CATALYST_UNLOCK_CONDITION
PRECISE, BLAST, HIGH, CLOSE = "precise", "blast", "high", "close"
# Nodes that only make some hits of the weapon stronger, by the first number in their text: what has to be so. perks.py has more
STRONGER = {"ctaw05s01_01": {PRECISE}, "ctaw09s02_01": {PRECISE}, "ctaw10s01": {HIGH}, "ctaw10s02_02": {PRECISE, HIGH}, "ctaw03s01_02": {BLAST},
            "ctaw15s03_02": {BLAST}, "ctaw07s01_01": {CLOSE}}


def group(number):
    return combat.table("WeaponCatalystNodeData").get(str(number), {})


def catalyst(weapon):
    return combat.table("WeaponCatalystData").get(weapon, {})


class Catalysts:
    """Those of a session's player."""
    def __init__(self, session):
        self.session = session

    @property
    def state(self):
        """{weapon: {group, as text: its last node that is unlocked}}"""
        return self.session.avatar.setdefault("catalysts", {})

    def props(self):
        """For the login."""
        return {"WeaponCatalyst_weaponCatalyst": {weapon: rewards.numbers(groups) for weapon, groups in self.state.items()}}

    def node(self, weapon, number):
        return self.state.get(weapon, {}).get(str(number), 0)

    def unlock(self, weapon, number, same):
        """The next node of a group. same: weapons of this kind that he gives for it."""
        session, place = self.session, self.node(weapon, number) + 1
        row = group(number).get(str(place))
        if not row or not catalyst(weapon) or number > 2 and self.node(weapon, number - 1) < len(group(number - 1)):
            return
        if not session.conditions.unlocked(OPEN) or "conditionID" in row and not session.conditions.unlocked(row["conditionID"]):
            return
        need = row.get("sameWeaponNum", 0)
        used = [uid for uid in dict.fromkeys(same or ()) if session.weaponry.mine(uid) and session.weapons[uid]["weaponID"] == weapon
                and session.weaponry.free(uid)][:need]
        price = relics.price(row["costID"]) + collections.Counter({catalyst(weapon)["itemID"]: 1} if (number, place) == (MAIN, FIRST) else {})
        if len(used) < need or not session.rewards.spend(price):
            return
        for uid in used:
            session.rewards.lose(rewards.WEAPON, uid)
        session.rewards.tell()
        if weapon not in self.state:
            session.set_attr(session.avatar_id, ["WeaponCatalyst_weaponCatalyst", weapon], {}, gate.PROP_AMAP)
        self.state.setdefault(weapon, {})[str(number)] = place
        gate.DB.save()
        session.set_attr(session.avatar_id, ["WeaponCatalyst_weaponCatalyst", weapon, number], place, gate.PROP_INT)
        session.entity_call("WeaponCatalyst.OnCatalystNodeUnlock", weapon, number, eid=session.avatar_id)
        session.log(f"catalyst: {weapon} group {number} node {place}")
        session.relics.measure()

    def unlocked(self, weapon):
        """(group, number) of all the nodes that he has"""
        return [(int(number), place) for number, last in self.state.get(weapon, {}).items() for place in range(1, last + 1)]

    def power(self, weapon):
        """What they add to the Power of a weapon (CharacterWeaponTools.GetCatalystPower)."""
        return sum(group(number).get(str(place), {}).get("score", 0) for number, place in self.unlocked(weapon))

    def perks(self, weapon):
        """Those of the nodes that he has. What they do is here (STRONGER) or in perks.py."""
        known = catalyst(weapon)  # of another version of the game it can have fewer than he has unlocked
        return [perk for number, last in self.state.get(weapon, {}).items() for perk in (known.get(f"perks{number}") or [])[:last]]

    def extra(self, weapon, *facts):
        """How much more a hit hurts. facts: PRECISE and so on, what is so for this hit."""
        return sum(perks.numbers(name).get("num_0", 0.0) for name in self.perks(weapon) if name in STRONGER and STRONGER[name] <= {*facts})


class Handlers:
    """The client's call about the page, for GateSession."""
    def cs_WeaponCatalyst__WeaponCatalystUnlock(self, eid, weapon, number, same=(), *rest):
        self.catalysts.unlock(weapon, number, same)
