"""The wardrobe and the emotes (server/wardrobe.py) without the game: python -I tools/test_wardrobe.py [folder with the tables]"""
import json
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # last: tools/dis.py is not the dis of Python
from simfight import check, done, gate, session

import characters
import combat
import rewards
import rpcguess
import sparrow
import wardrobe


def same(name, got, want):
    if got != want:
        print(f"  {name}: {got!r}, not {want!r}")
    check(name, got == want, True)


DRESSES = combat.table("DressData")


def things(slot, role=None):
    """Items of a slot: those for this character, or for everybody."""
    return [int(n) for n, row in DRESSES.items() if rewards.items().get(int(n), [None])[0] == wardrobe.CLASSES[slot]
            and (role in row["roleId"] if role and row.get("roleId") else not role and not row.get("roleId"))]


WOLF = characters.WOLF
HIM = next(role for role in characters.everybody() if role != WOLF and things("roleDress", role))
CLOTHES, GHOST, SPARROW = things("roleDress", HIM)[0], things("ghost")[0], next(n for n in things("vehicle") if n != sparrow.MINE)
OWNED = [CLOTHES, GHOST, SPARROW, *things("helmet")[:1], *things("teleportEffect")[:1], *things("reliquary", HIM)[:1]]


def player(old=None):
    """A player at the login, with a copy of the properties that the client would have."""
    who = session()
    who.avatar.update(json.loads(json.dumps(old)) if old else {"wardrobe": dict.fromkeys(map(str, OWNED), 1)})
    who.sent, who.characters.role = [], WOLF
    props = {"Role_roleData": {role: {} for role in characters.everybody()}, "Dress_vehicleBag": {}}
    who.wardrobe.props(props)
    props.update(who.sparrow.props(props))
    who.seen = json.loads(json.dumps(props), object_hook=rewards.numbers)

    def set_attr(eid, path, value, oper=None):
        at = who.seen
        for step in path[:-1]:
            at = at.setdefault(step, {})
        if value is None:
            del at[path[-1]]  # deleting what is not there is an error for the client
        else:
            at[path[-1]] = value
    who.set_attr = set_attr
    who.entity_call = lambda name, *args, **kw: who.sent.append((name, *args))
    return who


def role_of(who, role=HIM):
    return who.seen["Role_roleData"][role]


# ---- as it was before ----
me = player()
same("a new player looks as recorded", me.seen["Dress_dressData"], {**sparrow.DRESSES, "vehicle": sparrow.MINE})
same("no outfit is on", role_of(me)["dressSuitIndex"], -1)

# ---- a whole set ----
me.cs_Dress__ChangeMultiPartsDress(b"", HIM, {"roleDress": CLOTHES, "ghost": GHOST, "reliquary": 0, "teleportEffect": 0, "vehicle": SPARROW})
same("he wears it", {slot: role_of(me)["dresses"][slot] for slot in ("roleDress", "ghost", "vehicle")},
     {"roleDress": CLOTHES, "ghost": GHOST, "vehicle": SPARROW})
same("the client goes on", me.sent[-1], ("Dress.OnEquipMultPartsSuccess", HIM))
same("the player is Wolf, who looks as before", me.seen["Dress_dressData"], {**sparrow.DRESSES, "vehicle": sparrow.MINE})
me.characters.role = HIM
me.sparrow.show()
me.wardrobe.show()
same("now he is him", {slot: me.seen["Dress_dressData"][slot] for slot in ("roleDress", "ghost", "vehicle")},
     {"roleDress": CLOTHES, "ghost": GHOST, "vehicle": SPARROW})

# ---- what does not fit ----
me.wardrobe.wear(WOLF, {"roleDress": CLOTHES})
same("clothes of somebody else", role_of(me, WOLF)["dresses"].get("roleDress", 0), 0)
stranger = next(n for n in things("ghost") if n not in OWNED)
me.wardrobe.wear(HIM, {"ghost": stranger, "roleDress": GHOST, "nonsense": 1})
same("what he does not have, or in the wrong place", (role_of(me)["dresses"]["ghost"], role_of(me)["dresses"]["roleDress"]), (GHOST, CLOTHES))
for args in ((HIM, None), ("nobody", {"ghost": 0}), (HIM, {})):
    me.sent.clear()
    me.cs_Dress__ChangeMultiPartsDress(b"", *args)
    same("always an answer", me.sent, [("Dress.OnEquipMultPartsSuccess", args[0])])

# ---- outfits ----
me.cs_DressSuit__SaveSuit(b"", HIM, 2)
same("kept", (role_of(me)["dressSuit2"]["roleDress"], role_of(me)["dressSuit2"]["vehicle"], role_of(me)["dressSuitIndex"]), (CLOTHES, SPARROW, 2))
me.cs_Dress__ChangeMultiPartsDress(b"", HIM, {"roleDress": 0, "ghost": 0, "vehicle": 0, "reliquary": 0, "teleportEffect": 0})
same("all off", (role_of(me)["dresses"]["roleDress"], role_of(me)["dressSuitIndex"]), (0, -1))
same("a Ghost and a Sparrow are always there", (me.seen["Dress_dressData"]["ghost"], me.seen["Dress_dressData"]["vehicle"]),
     (wardrobe.plain(HIM)["ghost"], sparrow.MINE))
me.cs_DressSuit__SwitchSuit(b"", HIM, 2)
same("on again", (role_of(me)["dresses"]["roleDress"], me.seen["Dress_dressData"]["vehicle"], role_of(me)["dressSuitIndex"]), (CLOTHES, SPARROW, 2))
for number in (1, 9, None):
    me.sent.clear()
    me.cs_DressSuit__SwitchSuit(b"", HIM, number)
    same("an empty one: nothing changes, but an answer", (role_of(me)["dressSuitIndex"], me.sent), (2, [("Dress.OnSwitchSchemeSuccess", HIM, number)]))

# ---- one thing at a time ----
for slot, names in wardrobe.GUESSED.items():
    item = next(n for n in OWNED if rewards.items()[n][0] == wardrobe.CLASSES[slot])
    for name in names:
        me.wardrobe.wear(HIM, {slot: 0})
        me.sent.clear()
        getattr(me, "cs_" + name.replace(".", "__"))(b"", item, HIM)
        same(name, (role_of(me)["dresses"][slot], me.sent), (item, [(wardrobe.ANSWERS[slot], item, HIM)]))
me.cs_Ghost__PutOnRoleGhost(b"", GHOST, HIM, True)
same("for everybody", {data["dresses"].get("ghost") for data in me.seen["Role_roleData"].values()}, {GHOST})
me.cs_Vehicle__PutOnRoleVehicle(b"", SPARROW, HIM, False)
same("the Sparrow", me.sent[-1], ("Vehicle.OnRoleVehicleChanged", SPARROW, HIM))

# ---- emotes ----
dance = next(n for n, (cls, *_) in rewards.items().items() if cls == "facialExpression" and str(n) in DRESSES)
me.cs_Emote__ChangeEmoteSlot(b"", HIM, 3, dance)
same("an emote", (role_of(me)["roleEmoteSlots"], me.sent[-1]), ({3: dance}, ("Emote.OnChangeEmoteSlotResult", HIM, 3, dance)))
me.cs_Emote__ChangeEmoteSlot(b"", HIM, 4, CLOTHES)
me.cs_Emote__ChangeEmoteSlot(b"", HIM, 999, dance)
same("no clothes among them, and no such place", role_of(me)["roleEmoteSlots"], {3: dance})
me.cs_Emote__ApplyEmoteToAllRole(b"", HIM)
same("for everybody", all(data["roleEmoteSlots"] == {3: dance} for data in me.seen["Role_roleData"].values()), True)
same("one answer", me.sent[-1], ("Emote.OnApplyEmoteToAllRoleResult", HIM))
for kind in wardrobe.EMOTES:
    same(f"the client has the answers for {kind}", all(hasattr(me, f"cs_Emote__{name}") for name in (f"Change{kind}Slot", f"Apply{kind}ToAllRole")), True)

# a layout, not a mixture: B has 2, A has 3
other = next(role for role in characters.everybody() if role != HIM)
me.cs_Emote__ChangeEmoteSlot(b"", other, 2, dance)
me.cs_Emote__ApplyEmoteToAllRole(b"", HIM)
same("stale places go", role_of(me, other)["roleEmoteSlots"], {3: dance})
me.sent.clear()
me.cs_Emote__ChangeEmoteSlot(b"", HIM, 3, CLOTHES)
same("a refused one: the answer has what is there", me.sent, [("Emote.OnChangeEmoteSlotResult", HIM, 3, dance)])
old = player({**me.avatar, "looks": {}, "roles": {}})
props = {"Role_roleData": {HIM: {"roleEmoteSlots": {1: dance}}, other: {"roleEmoteSlots": {2: dance}}}, "Dress_vehicleBag": {}}
old.wardrobe.props(props)
old.seen = props
old.wardrobe.spread("Emote", HIM)
same("those from the live game are part of it", old.wardrobe.emotes[other]["Emote"], {1: dance})

# ---- which outfit is on ----
for role in (HIM, other):
    me.wardrobe.wear(role, {"vehicle": SPARROW})
    me.wardrobe.keep(role, 1)
me.cs_Vehicle__PutOnRoleVehicle(b"", sparrow.MINE, HIM, True)
same("another Sparrow for everybody: nobody wears his outfit", [role_of(me, role)["dressSuitIndex"] for role in (HIM, other)], [-1, -1])
me.wardrobe.switch(HIM, 1)
same("put on again", (role_of(me)["dressSuitIndex"], role_of(me)["dresses"]["vehicle"]), (1, SPARROW))
me.cs_Vehicle__PutOnRoleVehicle(b"", SPARROW, HIM, False)
same("the same Sparrow changes nothing", role_of(me)["dressSuitIndex"], 1)
unowned = next(n for n in things("vehicle") if n not in (*OWNED, sparrow.MINE))
me.cs_Vehicle__PutOnRoleVehicle(b"", unowned, HIM, False)
me.cs_Dress__PutOnHelmet(b"", 999, HIM)
same("what he does not have changes nothing", (role_of(me)["dresses"]["vehicle"], me.sparrow.items[HIM], role_of(me)["dressSuitIndex"]), (SPARROW, SPARROW, 1))
me.wardrobe.saved(HIM)["outfits"]["1"]["vehicle"] = unowned
me.wardrobe.wear(HIM, {"vehicle": sparrow.MINE})
me.wardrobe.switch(HIM, 1)
same("half an outfit is not that outfit", role_of(me)["dressSuitIndex"], -1)
me.wardrobe.saved(HIM)["outfits"]["1"]["vehicle"] = SPARROW  # as the client has it

# ---- red dots ----
me.sent.clear()
me.cs_Dress__ChangeDressRedDotState(b"", CLOTHES)
me.cs_Dress__ChangeDressRedDotState(b"", CLOTHES)
me.cs_Dress__ChangeDressSuitRedDotState(b"", 14)
bit = rewards.entry("ItemData", CLOTHES)["bitSetIndex"]
dots = [("Dress.BitsetAutoSyncFunc", "dressItemRedDotState", bit, True), ("Dress.BitsetAutoSyncFunc", "dressSuitRedDotState", 14, True)]
same("looked at", me.sent, [("Backpack.BitsetAutoSyncFunc", "itemRedDotState", bit, True), *dots])

# ---- the next login ----
again = player(me.avatar)
same("all of it is saved", {role: {k: v for k, v in data.items() if v} for role, data in again.seen["Role_roleData"].items()},
     {role: {k: v for k, v in data.items() if v} for role, data in me.seen["Role_roleData"].items()})
again.wardrobe.arrive()
again.wardrobe.arrive()
same("and what he has looked at, once", again.sent, dots)

# ---- the real way in ----
same("the names of the calls are known", all(gate.RPC_NAMES.get(gate.rpc_index(name)) == name for names in wardrobe.GUESSED.values() for name in names), True)
same("that of the Sparrow", (gate.rpc_index("Vehicle.PutOnRoleVehicle"), rpcguess.number("Vehicle.PutOnRoleVehicle")), (1567368857,) * 2)
done()
