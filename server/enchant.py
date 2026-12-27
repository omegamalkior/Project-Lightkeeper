"""Relic Enchantment (Ghost menu, docs/enchant.md): each of the three elements has four shards for the Super and for both signature abilities, and
all characters of that element have them. An Enchantment Stone puts another shard in the place of one of them; the player keeps it, or not.

Tables of the client: ReliquaryEnchantModuleData (the shards by season: element, quality, numbers, and columns with weights) and ItemData (the
stones: clsParam says which season and which column), ConstData (RELIQUARY_ENCHANT_...). No recording has this page in use.
Saved in avatar["enchant"], and the stones in avatar["stones"]."""
import collections
import functools
import random
import time

import combat
import gate
import relics
import rewards

ELEMENTS = (1, 2, 3)  # Arc, Solar, Void
SLOTS = {"superAbility": 1, "activeSkill_1": 21, "activeSkill_2": 22}  # UConst.ReliquarySlotID, by Abilities.place
COUNT, FIRST = 4, (30001, 30002, 30003)  # ConstData.RELIQUARY_ENCHANT_SLOT_COUNT, _INIT_MODULE
ALIKE = {3: (0.01, 100), 4: (0.05, 500), 5: (0.1, 1000), 6: (0.2, 2000)}  # _EXTRA_VALUE_RATIO, _SCORE: when all four have this quality
COST = "ReliquaryEnchantment_cost"
LEVEL = 100  # Team Level (the "?" of the page)
# What a shard does, by its skillID. ALWAYS: more damage of this ability. The others are for 8 seconds after its use: more damage of some
# abilities, or maybe more for the next one
ALWAYS = 2811
EVERY, SIGNATURE, SUPER = (1, 21, 22), (21, 22), (1,)
AFTER = {3136: EVERY, 3140: SIGNATURE, 3144: SUPER}
NEXT = {3152: EVERY, 3153: SIGNATURE, 3154: SUPER}


@functools.lru_cache(None)
def shards():
    """{number: its row}"""
    return {int(number): row for rows in combat.table("ReliquaryEnchantModuleData").values() for number, row in rows.items()}


def new_stone(item):
    """A stone has one shard from the beginning: of its season and its quality, by the weights in its column. The tables do not say how many a
    stone has; the Power that a recording shows for a new player fits one in each place."""
    row = gate.game_table("ItemData").get(str(item), {})
    kind = row.get("clsParam") or {}
    column = f"weight{kind['isExtra']}" if kind.get("isExtra") else "weight"
    found = {number: shard.get(column, 0) for number, shard in shards().items()
             if shard["group"] == kind.get("group", 1) and shard["quality"] == row.get("quality")}
    if not any(found.values()):
        return None
    return {"itemID": item, "modules": random.choices([*found], [*found.values()]), "getTime": int(time.time())}


class Enchant:
    """That of a session's player."""
    def __init__(self, session):
        self.session = session
        self.after = collections.defaultdict(list)  # {(its slot, its place there): [(until, for which slots, how much)]}
        self.next = []  # the same, for the next ability alone
        self.now = {}  # {slot: what the last use of this ability has got from that}
        self.role = None  # whose uses these are

    @property
    def state(self):
        """data: {element: {slot: [{quality, modules}]}}; pending: {element: what the player has not decided about}"""
        return self.session.avatar.setdefault("enchant", {"pending": {}, "data": {str(element): {
            str(slot): [{"quality": 3, "modules": [FIRST[element - 1]]} for _ in range(COUNT)] for slot in SLOTS.values()} for element in ELEMENTS}})

    @property
    def open(self):
        return self.session.avatar.get("teamLevel", 1) >= LEVEL

    def props(self):
        """For the login. The stones are in Rewards.props."""
        return {"ReliquaryEnchantment_enchantData": {int(element): {int(slot): places for slot, places in slots.items()}
                                                     for element, slots in self.state["data"].items()},
                "ReliquaryEnchantment_pendingEnchantRefines": {int(element): one for element, one in self.state["pending"].items()}}

    # ---- the page ----
    def refine(self, uid, element):
        """A stone goes into one of the twelve places. It and the Glimmer are gone, whatever the player decides afterwards."""
        stone, me = self.session.avatar.get("stones", {}).get(uid), self.session.avatar_id
        if not self.open or not stone or element not in ELEMENTS or str(element) in self.state["pending"]:
            return
        if not self.session.rewards.spend(relics.price(COST)):
            return
        self.session.rewards.lose(rewards.STONE, uid)
        self.session.rewards.tell()
        slot, place = random.choice([(slot, place) for slot in SLOTS.values() for place in range(COUNT)])
        one = {"slotID": slot, "slotIndex": place, "newQuality": shards()[stone["modules"][0]]["quality"],
               "newModules": stone["modules"]}
        self.state["pending"][str(element)] = one
        gate.DB.save()
        self.session.set_attr(me, ["ReliquaryEnchantment_pendingEnchantRefines", element], one, gate.PROP_AMAP)
        self.session.entity_call("ReliquaryEnchantment.OnStartEnchantRefineRes", element, eid=me)
        self.session.log(f"enchantment: element {element}, slot {slot}, place {place}: {stone['modules']}")

    def decide(self, element, keep):
        one, me = self.state["pending"].pop(str(element), None), self.session.avatar_id
        if not one:
            return
        if keep:
            places = self.state["data"][str(element)][str(one["slotID"])]
            places[one["slotIndex"]] = {"quality": one["newQuality"], "modules": one["newModules"]}
            self.session.set_attr(me, ["ReliquaryEnchantment_enchantData", element, one["slotID"]], places)
        gate.DB.save()
        self.session.set_attr(me, ["ReliquaryEnchantment_pendingEnchantRefines", element], None)
        self.session.entity_call("ReliquaryEnchantment.OnConfirmEnchantRefineRes", element, bool(keep), eid=me)
        self.session.relics.measure(self.session.characters.role)

    # ---- what the shards do ----
    def element(self, role):
        return combat.table("ReliquaryData").get(role[1:], {}).get("elementType")

    def slot(self, slot):
        """The four places of an ability of the character whom he plays."""
        return self.state["data"].get(str(self.element(self.session.characters.role)), {}).get(str(slot), []) if self.open else []

    def working(self, slot):
        """(its place, the shard) of each one of the character's own element; those of another one do nothing."""
        element = self.element(self.session.characters.role)
        return [(place, shards()[number]) for place, one in enumerate(self.slot(slot)) for number in one["modules"]
                if number in shards() and shards()[number]["element"] == element]

    def cast(self, place):
        """He uses his Super or a signature ability."""
        slot, now = SLOTS.get(place), time.monotonic()
        if self.role != self.session.characters.role:
            self.role = self.session.characters.role
            self.after.clear()
            self.next.clear()
            self.now.clear()
        if not slot:
            return
        self.now[slot] = sum(much for until, slots, much in self.next if until > now and slot in slots)
        self.next = [one for one in self.next if one[0] > now and slot not in one[1]]
        for number, shard in self.working(slot):
            skill, more = int(shard["skillID"]), shard.get("params") or {}
            if skill in AFTER:
                running = self.after[slot, number]
                running[:] = [one for one in running if one[0] > now][-int(more["maxStack"]) + 1:] if more["maxStack"] > 1 else []
                running.append((now + more["duration"], AFTER[skill], shard["value"][0]))
            elif skill in NEXT and random.random() < more["prob"]:
                self.next.append((now + more["duration"], NEXT[skill], shard["value"][0]))

    def factor(self, place):
        """How much stronger an ability is."""
        slot, now = SLOTS.get(place), time.monotonic()
        if not slot:
            return 1.0
        alike = ALIKE.get(min([one["quality"] for one in self.slot(slot)], default=0), (0, 0))[0]
        always = sum(shard["value"][0] for _, shard in self.working(slot) if int(shard["skillID"]) == ALWAYS)
        after = sum(much for running in self.after.values() for until, slots, much in running if until > now and slot in slots)
        return 1 + alike + always + after + self.now.get(slot, 0)

    def power(self, role):
        """What the shards add to the Power of a character (ScoreUtils.CalEnchantScore)."""
        found = 0
        for places in self.state["data"].get(str(self.element(role)), {}).values() if self.open else ():
            found += sum(shards().get(number, {}).get("baseScore", 0) for one in places for number in one["modules"])
            found += ALIKE.get(min(one["quality"] for one in places), (0, 0))[1]
        return int(found)


class Handlers:
    """The client's calls about the page, for GateSession."""
    def cs_ReliquaryEnchantment__StartEnchantRefine(self, eid, uid, element, *rest):
        self.enchant.refine(uid, element)

    def cs_ReliquaryEnchantment__ConfirmEnchantRefine(self, eid, element, keep, *rest):
        self.enchant.decide(element, keep)
