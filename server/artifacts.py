"""Artifacts: what a character wears besides his weapons, one in each of four places (docs/upgrades.md).

The client shows them and what they bring, and asks for one to be put on, taken off or refined. The server notes who wears
what (artifactDict in Role_roleData) and tells the client what it comes to for the character that the player is now:
- Artifact_effectAttr: the points of each attribute. The client makes numbers of them itself, such as how fast he reloads;
- Artifact_skillLevel and Artifact_suitSkillLevel: the levels of the skills that the artifacts and their attributes have;
- how much health and shield he has (combat.py).
Tables: ArtifactModuleLaunchData (what an artifact is), ArtifactAttrLaunchData (the attributes), ArtifactLevelExpLaunchData
(what a gear level counts for the Power), ArtifactStarLevelUpData (refining), ArtifactS5SuitData, and those which say what many
points together bring, for the highest gear level that he wears: ArtifactS4LevelUpData for the skills of the artifacts,
ArtifactS4AttrLevelUpData for those of the attributes, ArtifactS4ClassLevelExpData for the artifact class."""
import collections
import math
import random

import combat
import gate
import relics
import rewards

SLOTS = 1, 2, 3, 4  # ArtifactTools.ArtifactSlotEnum
# What the attributes change (attributeLogicID, the numbers of AttributeData): how much health, shield, and how fast it comes back;
# the damage of Primary and Power weapons, of all abilities, of the two of a character, of Supers, and of an element (elementType);
# how much healing does; and how much less a hit hurts: every one, one from afar, one from nearby
HEALTH, SHIELD, RECOVERY = 1201, 1202, 1460
PRIMARY, POWER, ABILITIES, SIGNATURE, SUPERS = 1264, 1266, 1461, 1421, 1422
ELEMENTS = {1: 1406, 2: 1408, 3: 1407}  # Arc, Solar, Void
HEALING, TOUGH, FAR, CLOSE = 1285, 1281, 1337, 1339
LOCKED = 1  # ArtifactTools.ArtifactTagEnum
SUIT_LEVELS = {2: 1, 4: 5}  # so many artifacts of a suit: the level of its skill (UConst.ArtifactSuitSkillLevel)
# Refining: Glimmer for each point; and above this gear level only a part of the points comes back
# (ARTIFACT_ENHANCE_GLIMMER_RATIO, ARTIFACT_ENHANCE_REVERT_LEVEL, ARTIFACT_ENHANCE_REVERT_BACK_RATE)
GLIMMER, PRICE, FULL_REFUND, REFUND = 2000001, 0.5, 60, 0.7


def module(artifact):
    """What kind of artifact it is."""
    return combat.table("ArtifactModuleLaunchData").get(str(artifact["id"]), {})


def star(artifact, level=None):
    """What a refinement level of this artifact costs and brings."""
    table = combat.table("ArtifactStarLevelUpData").get(str(module(artifact).get("quality")), {}).get(str(artifact["level"]), {})
    return table.get(str(artifact["enLevel"] if level is None else level), {})


def attributes(artifact, which="randAttr"):
    """{attribute: points} of an artifact, in the order of the transfer pages."""
    return dict(sorted(rewards.numbers(artifact[which]).items()))


def refund(artifact):
    """What comes back of the points that refining has cost (ArtifactTools.GetProvideExpByStrengthen)."""
    spent = artifact["enExp"] + sum(star(artifact, level).get("exp", 0) for level in range(1, artifact["enLevel"] + 1))
    return spent * (1 if artifact["level"] <= FULL_REFUND else REFUND)


def points(worn):
    """The attributes of these artifacts together: {attribute: points} (EquipUtils.GetArtifactEffectAttrAllNew)."""
    total = collections.Counter()
    for artifact in worn:
        for attr, number in artifact["randAttr"].items():
            total[int(attr)] += int(number * (1 + star(artifact).get("atrAddRatio", 0)))
    return total


def reached(table, gear, value, name="value"):
    """How far so many points go: the level, and what it says there."""
    levels = combat.table(table).get(str(gear), {})
    level = sum(data[name] <= value for data in levels.values())
    return level, levels.get(str(level), {})


def bonus(attr, number, team_level):
    """What so many points of an attribute bring, for each thing that it changes: {thing: share} (ArtifactComponent.
    ChangePropertyParam). For some of them every point counts less than the one before, and less after team level 80."""
    data = combat.table("ArtifactAttrLaunchData").get(str(attr), {})
    found = {thing: data["value_PVE"][n] + data["value_PVE_Incremental"][n] * (number - 1) for n, thing in enumerate(data.get("attributeLogicID") or ())}
    for n, thing in enumerate(data.get("defAttributeLogicID") or ()):
        found[thing] = data["formulaX"][n] * number / (0.55 * number + 1.15 * max(team_level - 80, 0) + 90)
    return {thing: round(share, 4) for thing, share in found.items()}


def suit_skill(artifact):
    return combat.table("ArtifactS5SuitData").get(str(module(artifact).get("slotID")), {}).get(str(artifact.get("suitID")), {}).get("skillID")


def skills(worn):
    """The levels of what these artifacts can do: {skill: level}, with those of their attributes."""
    gear, total = max((artifact["level"] for artifact in worn), default=0), points(worn)
    levels = {module(artifact).get("skillID"): reached("ArtifactS4LevelUpData", gear, sum(total.values()))[0] for artifact in worn}
    for attr, number in total.items():
        levels[combat.table("ArtifactAttrLaunchData").get(str(attr), {}).get("skillID")] = reached("ArtifactS4AttrLevelUpData", gear, number)[0]
    levels.pop(None, None)
    return levels


def suits(worn):
    """The same for the suits, which need at least two artifacts."""
    count = collections.Counter(suit_skill(artifact) for artifact in worn if artifact.get("suitID"))
    return {skill: max(level for least, level in SUIT_LEVELS.items() if number >= least) for skill, number in count.items() if number >= min(SUIT_LEVELS)}


class Artifacts:
    """Those that a session's characters wear. Saved in avatar["roles"], next to their levels (relics.py)."""
    def __init__(self, session):
        self.session = session

    @property
    def owned(self):
        return self.session.avatar.setdefault("artifacts", {})

    def places(self, role):
        """What a character wears: {place: uid}, the place as text (characters.pack)."""
        return self.session.relics.saved(role).get("artifactDict", {})

    def worn(self, role):
        return [self.owned[uid] for uid in self.places(role).values() if uid in self.owned]

    def wearers(self, uid):
        """Which characters wear it, and where."""
        return [(role, int(place)) for role in self.session.relics.levels for place, other in self.places(role).items() if other == uid]

    @property
    def tags(self):
        """Those that the player has locked, or marked as something to throw away: {uid: tag}."""
        return self.session.avatar.setdefault("artifactTags", {})

    def kept(self, uid):
        """Whether it must not be used up."""
        return bool(self.wearers(uid)) or self.tags.get(uid) == LOCKED

    def tag(self, uid, tag=0):
        """The player has locked it, or marked it as something to throw away, or neither (0)."""
        if uid in self.owned and tag != self.tags.get(uid, 0):
            self.tags[uid] = tag
            if not tag:
                del self.tags[uid]
            gate.DB.save()
            self.session.set_attr(self.session.avatar_id, ["Backpack_artifactTag", uid], tag or None)

    # ---- what the client knows ----
    def props(self, role=None):
        """At the login, and when something about the character that the player is has changed."""
        worn = self.worn(role or self.session.characters.role)
        return {"Artifact_effectAttr": dict(points(worn)), "Artifact_skillLevel": skills(worn), "Artifact_suitSkillLevel": suits(worn)}

    def login(self):
        """What the client needs to know besides."""
        return {**self.props(), "Backpack_artifactTag": dict(self.tags), "Artifact_attrRandResult": dict(self.offers)}

    def become(self):
        """The player is another character now, or this one wears something else."""
        session = self.session
        session.set_props(session.avatar_id, {**self.props(), **session.combat.grow()})

    def set(self, role, place, uid):
        places = self.session.relics.saved(role).setdefault("artifactDict", {})
        if uid:
            places[str(place)] = uid
        else:
            places.pop(str(place), None)
        self.session.set_attr(self.session.avatar_id, ["Role_roleData", role, "artifactDict", place], uid)

    def answer(self, role, call, *args):
        gate.DB.save()
        if role == self.session.characters.role:
            self.become()
        self.session.relics.measure(role)
        self.session.entity_call("Artifact." + call, role, *args, eid=self.session.avatar_id)
        self.session.handbook.check()

    # ---- on and off ----
    def put_on(self, role, things):
        """A character wears these now, and nobody else does: {place: uid}. Returns what was there before."""
        before = {}
        for place, uid in things.items():
            if role in self.session.relics.levels and uid in self.owned and module(self.owned[uid]).get("slotID") == place:
                for other, there in self.wearers(uid):
                    self.set(other, there, None)
                before[place] = self.places(role).get(str(place), "")
                self.set(role, place, uid)
        return before

    def put_off(self, role, *things):
        """And these no longer: their places. Returns what was there."""
        before = {place: self.places(role)[str(place)] for place in things if role in self.session.relics.levels and str(place) in self.places(role)}
        for place in before:
            self.set(role, place, None)
        return before

    # ---- refining ----
    def refined(self, artifact, things):
        """What these things, {item or uid: how many}, make of an artifact (EquipUtils.GetArtifactEnhanceResult): its new level,
        the points towards the next one, the price, and the points that are too many."""
        level, exp, price, had = artifact["enLevel"], artifact["enExp"], collections.Counter(), self.session.avatar.get("items", {})
        given = {thing: number if thing in self.owned else min(number, had.get(str(thing), 0)) for thing, number in things.items()}
        # Dust first, the small one before the big one, then the other artifacts, those of the lowest gear level first
        pile = [(size, item) for size, item in rewards.dust_sizes() if item in given]
        pile += [(rewards.worth(self.owned[uid])[0], uid) for uid in sorted(self.owned.keys() & given, key=lambda uid: self.owned[uid]["level"])]
        while True:
            step = star(artifact, level + 1)
            material, needed = step.get("additionalMaterials", (None, 0))
            if (level >= step.get("starMaxLevel", 0) or self.session.relics.team_level < step.get("teamLevel", 0)
                    or given.get(material, 0) < price[material] + needed):
                return level, 0, +price, exp
            for size, thing in pile:
                number = min(math.ceil(max(step["exp"] - exp, 0) / size), given[thing] - price[thing])
                price.update({thing: number, GLIMMER: int(number * size * PRICE)})
                exp += number * size
            if exp < step["exp"]:
                return level, exp, +price, 0
            price[material] += needed
            level, exp = level + 1, exp - step["exp"]

    def refine(self, uid, things):
        """The player makes an artifact better with dust and with other ones for the same place, which nobody wears."""
        artifact, belongings = self.owned.get(uid), self.session.rewards
        place = artifact and module(artifact).get("slotID")
        things = {thing: number for thing, number in things.items() if number > 0 and (thing not in self.owned or (
            thing != uid and module(self.owned[thing]).get("slotID") == place and not self.kept(thing)))}
        if not artifact:
            return
        level, exp, price, rest = self.refined(artifact, things)
        used = self.owned.keys() & price
        if price and belongings.spend({thing: number for thing, number in price.items() if thing not in used}):
            for other in used:
                belongings.lose(rewards.ARTIFACT, other)
            belongings.tell()
            self.change(uid, enLevel=level, enExp=exp)
            if rest:
                belongings.give(ArtifactEquipLevelOver=rewards.dust(rest))  # UConst.RoleAddSrc
            self.session.entity_call("Artifact.StrengthenArtifactRes", uid, eid=self.session.avatar_id)

    def unrefine(self, uid):
        """He takes it back, and gets dust for it."""
        artifact = self.owned.get(uid)
        if artifact and (exp := refund(artifact)):
            self.change(uid, enLevel=0, enExp=0)
            self.session.rewards.give(ArtifactRevertRefine=rewards.dust(rewards.rounded(exp)))
            self.session.entity_call("Artifact.RevertRefineCB", uid, eid=self.session.avatar_id)

    # ---- transfers: they use up another artifact, of the same kind and just as rare ----
    @property
    def offers(self):
        """What the player has not decided about yet: {uid: [one of its attributes, the one that would take its place]}."""
        return self.session.avatar.setdefault("artifactOffers", {})

    def use_up(self, uid, other):
        """The player pays with that other artifact, and with what CostData says. Returns what it was."""
        kinds = [module(self.owned[each]) for each in (uid, other) if each in self.owned]
        if uid == other or len({(kind["templateID"], kind["quality"]) for kind in kinds}) != 1 or len(kinds) < 2 or self.kept(other):
            return None
        if not self.session.rewards.spend(relics.price(f"artifact_transfer_{kinds[0]['quality']}")):  # ArtifactTransferData
            return None
        gone = self.session.rewards.lose(rewards.ARTIFACT, other)
        self.session.rewards.tell()
        return gone

    def other_attribute(self, uid, other):
        """ATTRIBUTE TRANSFER. The client says "one not-repeated attribute at random": one that only the other artifact has takes the
        place of one that only this one has, and its points. The player looks at it and decides."""
        mine, theirs = [set(attributes(self.owned[each])) if each in self.owned else set() for each in (uid, other)]
        if mine != theirs and self.use_up(uid, other):
            self.offers[uid] = [random.choice(sorted(mine - theirs)), random.choice(sorted(theirs - mine))]
            gate.DB.save()
            self.session.set_attr(self.session.avatar_id, ["Artifact_attrRandResult", uid], self.offers[uid])
            self.session.entity_call("Artifact.TransferArtifactRes", uid, eid=self.session.avatar_id)

    def decide(self, uid, take):
        if offer := self.offers.pop(uid, None):
            self.session.set_attr(self.session.avatar_id, ["Artifact_attrRandResult", uid], None)
            old, new = offer if take else (0, 0)
            self.change(uid, **{name: {new if attr == old else attr: number for attr, number in attributes(self.owned[uid], name).items()}
                                for name in ("randAttr", "fixAttr")})

    def other_points(self, uid, other, refined):
        """POINT TRANSFER: the points of the other one, in their order, on the attributes of this one (as
        CharacterArtifactTransferPointUI shows it). refined: also those on top of its own ones (fixAttr)."""
        if gone := self.use_up(uid, other):
            names, on_top = attributes(self.owned[uid]), gone if refined else self.owned[uid]
            own = [attributes(gone, "fixAttr").get(attr, 0) for attr in attributes(gone)]
            more = [number - attributes(on_top, "fixAttr").get(attr, 0) for attr, number in attributes(on_top).items()]
            self.change(uid, randAttr={attr: a + b for attr, a, b in zip(names, own, more)}, fixAttr={attr: a for attr, a in zip(names, own) if a})
            self.session.entity_call("Artifact.TransferArtifactRes", uid, eid=self.session.avatar_id)

    def change(self, uid, **what):
        """Something about an artifact is different now, and with it the character who wears it."""
        self.owned[uid].update(what)
        for name, value in what.items():
            self.session.set_attr(self.session.avatar_id, ["Backpack_artifactFragmentData", uid, name], value)
        gate.DB.save()
        for role, _ in self.wearers(uid):
            if role == self.session.characters.role:
                self.become()
            self.session.relics.measure(role)
        self.session.handbook.check()

    # ---- what they bring ----
    def bonuses(self, role=None):
        """What all the attributes of what he wears bring: {thing: share}."""
        found = collections.Counter()
        for attr, number in points(self.worn(role or self.session.characters.role)).items():
            found.update(bonus(attr, number, self.session.relics.team_level))
        return found

    # ---- Power ----
    def power(self, role):
        """What they count for the Power of a character (ScoreUtils.CalArtifactScoreNew)."""
        worn, total = self.worn(role), points(self.worn(role))
        gear = max((artifact["level"] for artifact in worn), default=0)
        kinds, attrs = combat.table("ArtifactLevelExpLaunchData"), combat.table("ArtifactAttrLaunchData")
        together = reached("ArtifactS4LevelUpData", gear, sum(total.values()))[1].get("power", 0)
        return (sum(kinds.get(str(module(artifact).get("quality")), {}).get(str(artifact["level"]), {}).get("power", 0) + together for artifact in worn)
                + sum(int(number * attrs.get(str(attr), {}).get("power", 1)) for attr, number in total.items())
                + sum(reached("ArtifactS4AttrLevelUpData", gear, number)[1].get("power", 0) for number in total.values())
                + sum(combat.table("ArtifactS4LevelUpData").get(str(gear), {}).get(str(level), {}).get("power", 0) for level in suits(worn).values())
                + self.artifact_class(worn).get("power", 0))

    def artifact_class(self, worn=None):
        """All the points together make a class, from a certain team level on: more health, shield, defence and damage."""
        worn, least = self.worn(self.session.characters.role) if worn is None else worn, combat.table("ArtifactGildExpData").get("1", {}).get("teamLevel", 0)
        if not worn or self.session.relics.team_level < least:
            return {}
        return reached("ArtifactS4ClassLevelExpData", max(artifact["level"] for artifact in worn), sum(points(worn).values()), "attrValue")[1]


class Handlers:
    """The client's calls on the Artifacts page, for GateSession."""
    def cs_Artifact__PutOnArtifactFragment(self, eid, role, place, uid, *rest):
        if before := self.artifacts.put_on(role, {place: uid}):
            self.artifacts.answer(role, "PutOnRefresh", place, uid, before[place])

    def cs_Artifact__PutOnArtifactFragmentQuick(self, eid, role, things, *rest):
        if before := self.artifacts.put_on(role, things):
            self.artifacts.answer(role, "PutOnAllRefresh", {place: things[place] for place in before})

    def cs_Artifact__PutOffArtifactFragment(self, eid, role, place, *rest):
        if before := self.artifacts.put_off(role, place):
            self.artifacts.answer(role, "PutOffRefresh", place, before[place])

    def cs_Artifact__PutOffArtifactFragmentQuick(self, eid, role, *rest):
        if self.artifacts.put_off(role, *SLOTS):
            self.artifacts.answer(role, "PutOffAllRefresh")

    def cs_Artifact__RefineArtifact(self, eid, uid, things, *rest):
        self.artifacts.refine(uid, things)

    def cs_Artifact__RevertRefine(self, eid, uid, *rest):
        self.artifacts.unrefine(uid)

    def cs_Artifact__RandAttrID(self, eid, uid, other, *rest):
        self.artifacts.other_attribute(uid, other)

    def cs_Artifact__RandAttrIDConfirm(self, eid, uid, take, *rest):
        self.artifacts.decide(uid, take)

    def cs_Artifact__TransferAttr(self, eid, uid, other, refined=False, *rest):
        self.artifacts.other_points(uid, other, refined)

    def cs_Backpack__SetArtifactTag(self, eid, uid, tag, *rest):
        self.artifacts.tag(uid, tag)
