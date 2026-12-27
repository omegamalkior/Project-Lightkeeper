"""What the characters wear, and their emotes (docs/wardrobe.md): the pages of a character for his looks.

Role_roleData has it for each character: dresses {slot: item}, four saved outfits (dressSuit1 to 4) and which of them he wears
(dressSuitIndex), and his emotes {place: item}. Dress_dressData is what one sees: that of the character who the player is now. The Sparrow
is one of the slots, but it has rules of its own (sparrow.py). Saved in avatar["looks"]: {role: {"dresses", "outfits", "outfit", "emotes"}}."""
import combat
import gate
import rewards
import sparrow

DRESS, GHOST, VEHICLE, RELIC, TELEPORT, HELMET = "roleDress", "ghost", "vehicle", "reliquary", "teleportEffect", "helmet"  # UConst.DressSlot
CLASSES = {DRESS: "dressRole", GHOST: "dressGhost", VEHICLE: "dressVehicle", RELIC: "dressRelic", TELEPORT: "teleportEffect", HELMET: "dressHelmet"}
OUTFITS, NONE = (1, 2, 3, 4), -1  # Role.GetDressSuit; dressSuitIndex when he wears none of them (CheckSchemeEquiped)
# The kinds of emotes: the property, the class of the items, and what the client's methods call them (EmoteComponent)
EMOTES = {"Emote": ("roleEmoteSlots", "facialExpression"), "SettleEmote": ("roleSettleEmoteSlots", "facialExpression"),
          "BadgeEmote": ("roleBadgeEmoteSlots", "emoteBadge"), "BubbleEmote": ("roleBubbleEmoteSlots", "emoteBubble")}
PLACES = range(1, 21)  # more than any page has; the numbers are constants of the client (EMOTE_SLOT_MAX_NUM)
# How the client hears that one thing has changed. For the Sparrow and the Ghost we know that the arguments are the item and the character
ANSWERS = {VEHICLE: "Vehicle.OnRoleVehicleChanged", GHOST: "Ghost.OnRoleGhostChanged",
           DRESS: "Dress.OnChangeRoleDressResult", RELIC: "Dress.OnReliquarySkinChange",
           TELEPORT: "Dress.OnRoleTeleportEffectChanged", HELMET: "Dress.OnChangeHelmetResult"}
# The calls for one thing at a time are not in the scripts that we could read. These names are worked out: from that of the Sparrow
# (Vehicle.PutOnRoleVehicle, which fits the number that the client sent) and from the answers. A wrong one is never called
GUESSED = {GHOST: ["Ghost.PutOnRoleGhost"], DRESS: ["Dress.PutOnRoleDress", "Dress.ChangeRoleDress"],
           RELIC: ["Dress.PutOnReliquarySkin", "Dress.PutOnRoleReliquarySkin", "Dress.ChangeReliquarySkin"],
           TELEPORT: ["Dress.PutOnRoleTeleportEffect", "Dress.PutOnTeleportEffect", "Dress.ChangeRoleTeleportEffect"],
           HELMET: ["Dress.PutOnHelmet", "Dress.PutOnRoleHelmet", "Dress.ChangeHelmet"]}


def plain(role):
    """What a character has on when nothing is chosen (GetRoleDefaultGhostItemID)."""
    ghost = combat.table("RoleData").get(role, {}).get("ghostID") or sparrow.DRESSES[GHOST]
    return {DRESS: 0, GHOST: ghost, VEHICLE: sparrow.MINE, RELIC: 0, TELEPORT: 0, HELMET: 0}


def told(args):
    """The character, and the numbers that a call is about, in whatever order they come."""
    return next((one for one in args if isinstance(one, str)), None), [one for one in args if isinstance(one, int) and not isinstance(one, bool)]


class Wardrobe:
    """That of a session's player."""
    def __init__(self, session):
        self.session = session
        self.dresses, self.emotes = {}, {}  # role -> {slot: item}, role -> {kind: {place: item}}
        self.shown, self.arrived = {}, False  # what one sees now

    def saved(self, role):
        return self.session.avatar.setdefault("looks", {}).setdefault(role, {})

    def tell(self, role, *path, value):
        self.session.set_attr(self.session.avatar_id, ["Role_roleData", role, *path], value)

    # ---- the login ----
    def props(self, props):
        """Fills in Role_roleData and Dress_dressData; the Sparrow comes later (Sparrow.props)."""
        for role, data in props["Role_roleData"].items():
            saved = self.session.avatar.get("looks", {}).get(role, {})
            data["dresses"] = {**(data.get("dresses") or {}), **saved.get("dresses", {})}
            self.dresses[role] = data["dresses"]
            data["dressSuitIndex"] = saved.get("outfit", data.get("dressSuitIndex", NONE))
            for number, outfit in saved.get("outfits", {}).items():
                data[f"dressSuit{number}"] = dict(outfit)
            self.emotes[role] = {kind: rewards.numbers(saved.get("emotes", {}).get(kind, data.get(name, {}))) for kind, (name, _) in EMOTES.items()}
            data.update({EMOTES[kind][0]: dict(places) for kind, places in self.emotes[role].items() if places})
        role = self.session.characters.role
        if self.dresses.get(role) or "Dress_dressData" not in props:
            props["Dress_dressData"] = self.look(role)
        self.shown = {**plain(role), **props["Dress_dressData"]}
        return {}

    def arrive(self):
        """The client keeps in two sets of bits what he has looked at; after the login they are empty."""
        if not self.arrived:
            self.arrived = True
            for name in "seenItems", "seenSuits":
                for number in self.session.avatar.get(name, []):
                    self.bit(name, number)

    # ---- clothes ----
    def look(self, role):
        return {**plain(role), **{slot: item for slot, item in self.dresses.get(role, {}).items() if item or slot not in (GHOST, VEHICLE)}}

    def show(self):
        """What one sees of him, without the Sparrow (Sparrow.show)."""
        for slot, item in self.look(self.session.characters.role).items():
            if slot != VEHICLE and self.shown.get(slot) != item:
                self.shown[slot] = item
                self.session.set_attr(self.session.avatar_id, ["Dress_dressData", slot], item)

    def fits(self, role, slot, item):
        """Whether he has it, and this character can wear it there. 0: nothing."""
        if not item or item == plain(role)[slot]:
            return True
        roles = combat.table("DressData").get(str(item), {}).get("roleId")
        return (rewards.items().get(item, [None])[0] == CLASSES[slot] and str(item) in self.session.avatar.get("wardrobe", {})
                and (not roles or role in roles))

    def wear(self, role, dresses, outfit=NONE):
        """He puts these on: {slot: item}, and what does not fit stays off. outfit: the saved one that this is. It is only that if all of it
        fits, and he only takes it off by changing something."""
        whole, changed = True, False
        for slot, item in dresses.items():
            if slot not in CLASSES or not isinstance(item, int) or not self.fits(role, slot, item):
                self.session.log(f"wardrobe: {role} cannot wear {item} as {slot}")
                whole = False
                continue
            item = item or (sparrow.MINE if slot == VEHICLE else 0)
            changed |= item != (self.dresses[role].get(slot) or 0)
            if slot == VEHICLE:
                self.session.sparrow.choose(item, role)
                self.dresses[role][slot] = item
            else:
                self.dresses[role][slot] = self.saved(role).setdefault("dresses", {})[slot] = item
                self.tell(role, "dresses", slot, value=item)
        outfit = outfit if whole else NONE
        if self.worn(role) != outfit and (changed or outfit != NONE):
            self.saved(role)["outfit"] = outfit
            self.tell(role, "dressSuitIndex", value=outfit)
        gate.DB.save()
        self.show()

    def worn(self, role):
        """Which of his outfits he wears."""
        return self.saved(role).get("outfit", NONE)

    def put_on(self, slot, item, role, everybody=False):
        """One thing, for him or for everybody whom it fits."""
        for each in [*self.dresses] if everybody else [role]:
            if each in self.dresses and self.fits(each, slot, item):
                self.wear(each, {slot: item})
        self.session.entity_call(ANSWERS[slot], item, role, eid=self.session.avatar_id)

    # ---- outfits ----
    def keep(self, role, number):
        """What he wears becomes one of his four outfits."""
        if role not in self.dresses or number not in OUTFITS:
            return
        outfit = {**self.look(role), VEHICLE: self.session.sparrow.items.get(role, sparrow.MINE)}
        self.saved(role).setdefault("outfits", {})[str(number)] = outfit
        for slot, item in outfit.items():
            self.tell(role, f"dressSuit{number}", slot, value=item)
        self.wear(role, {}, number)
        self.session.entity_call("Dress.OnSaveSchemeSuccess", role, number, eid=self.session.avatar_id)

    def switch(self, role, number):
        """He puts one of them on. The client waits for the answer behind a locked screen, so there is always one."""
        outfit = self.saved(role).get("outfits", {}).get(str(number)) if role in self.dresses else None
        if outfit:
            self.wear(role, outfit, number)
        self.session.entity_call("Dress.OnSwitchSchemeSuccess", role, number, eid=self.session.avatar_id)

    # ---- emotes ----
    def emote(self, kind, role, place, item):
        """An emote in one of the places of a character; 0 empties it. He can take any of its kind: we do not know which ones are there from
        the beginning (DEFAULT_ROLE_EMOTES)."""
        name, cls = EMOTES[kind]
        if role not in self.dresses or place not in PLACES or item and rewards.items().get(item, [None])[0] != cls:
            self.session.log(f"wardrobe: {role} cannot have {item} in place {place} of {name}")
            item = self.emotes.get(role, {}).get(kind, {}).get(place, 0)
        else:
            self.place(kind, role, place, item)
            gate.DB.save()
        self.session.entity_call(f"Emote.OnChange{kind}SlotResult", role, place, item, eid=self.session.avatar_id)

    def place(self, kind, role, place, item):
        """None: he has not chosen anything there."""
        places = self.emotes[role][kind]
        if item is None:
            places.pop(place, None)
        else:
            places[place] = item
        self.saved(role).setdefault("emotes", {})[kind] = {str(number): one for number, one in places.items()}
        self.tell(role, EMOTES[kind][0], place, value=item)

    def spread(self, kind, role):
        """Everybody gets the emotes of this one, place by place. Where he has chosen none, the client's own come back."""
        places = self.emotes.get(role, {}).get(kind, {})
        for other in self.emotes if role in self.emotes else ():
            for place in {*places, *self.emotes[other][kind]}:
                if self.emotes[other][kind].get(place) != places.get(place):
                    self.place(kind, other, place, places.get(place))
        gate.DB.save()
        self.session.entity_call(f"Emote.OnApply{kind}ToAllRoleResult", role, eid=self.session.avatar_id)

    # ---- what is new ----
    def bit(self, name, number):
        bits = {"seenItems": "dressItemRedDotState", "seenSuits": "dressSuitRedDotState"}[name]
        self.session.entity_call("Dress.BitsetAutoSyncFunc", bits, number, True, eid=self.session.avatar_id)

    def seen(self, name, number):
        """He has looked at it: its red dot goes."""
        known = self.session.avatar.setdefault(name, [])
        if number is not None and number not in known:
            known.append(number)
            gate.DB.save()
            self.bit(name, number)


class Handlers:
    """The client's calls about it, for GateSession."""
    def cs_Dress__ChangeMultiPartsDress(self, eid, role, dresses, *rest):
        """A whole set, or all of it off. The client waits for the answer behind a locked screen."""
        if role in self.wardrobe.dresses and isinstance(dresses, dict):
            self.wardrobe.wear(role, dresses)
        self.entity_call("Dress.OnEquipMultPartsSuccess", role, eid=self.avatar_id)

    def cs_DressSuit__SwitchSuit(self, eid, role, number, *rest):
        self.wardrobe.switch(role, number)

    def cs_Dress__ChangeDressRedDotState(self, eid, item, *rest):
        """The inventory and the wardrobe (DressComponent.IsNew) have a set of bits each."""
        self.rewards.look(item)
        self.wardrobe.seen("seenItems", rewards.entry("ItemData", item).get("bitSetIndex"))

    def cs_Dress__ChangeDressSuitRedDotState(self, eid, suit, *rest):
        self.wardrobe.seen("seenSuits", suit if str(suit).isdigit() else None)

    # ---- worked out, see GUESSED ----
    def cs_DressSuit__SaveSuit(self, eid, *args):
        role, numbers = told(args)
        if role and numbers:
            self.wardrobe.keep(role, numbers[0])


def guess(name, act):
    setattr(Handlers, "cs_" + name.replace(".", "__"), act)


def one_thing(slot):
    def call(self, eid, *args):
        role, numbers = told(args)
        if role and numbers:
            self.wardrobe.put_on(slot, numbers[0], role, any(one is True for one in args))
    return call


def one_emote(kind):
    def call(self, eid, *args):
        role, numbers = told(args)
        if role and len(numbers) > 1:
            self.wardrobe.emote(kind, role, *numbers[:2])
    return call


def all_emotes(kind):
    def call(self, eid, *args):
        self.wardrobe.spread(kind, told(args)[0])
    return call


for _slot, _names in GUESSED.items():
    for _name in _names:
        guess(_name, one_thing(_slot))
for _kind in EMOTES:
    guess(f"Emote.Change{_kind}Slot", one_emote(_kind))
    guess(f"Emote.Apply{_kind}ToAllRole", all_emotes(_kind))
