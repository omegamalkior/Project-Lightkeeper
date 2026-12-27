"""The page of Shifting Gates (Activities > Season, docs/shifting_gates.md): the rank, the Season Rank with its levels, the weekly challenges and the
Talent Deck.

Tables of the client: TroveRankData (the ranks: from which score on, what a place in a match is worth), TroveSeasonLevelData (the levels of the
Season Rank), TroveTaskData (the challenges in four groups; TargetListenData says what each waits for) and TroveCardData (the cards).
Saved in avatar["research"]."""
import functools
import random
import time

import bounties
import combat
import gate
import handbook
import prologue
import season

GAMES, TUTORIAL = 20, 7000102  # ActivityRuleData: gameplayType, and the one that does not count (ignoreGamepaly)
PROCESS, FINISHED, RECEIVED = 0, 1, 2  # UConst.BPTaskState
FIRST = 1001, 2001, 3001  # the cards that cost nothing. A new player in a recording has these three
DECKS, SLOTS = 4, (0, 0, 0, 5)  # so many decks; the level of the Season Rank that opens each place in them (TROVE_CARD_SLOT_UNLOCK_LEVEL)
# What a challenge wants that nobody can do here: friends, or other players to hurt
OTHERS = "teamFriendNum", "isAvatar"
# The cards. How much they do is in their texts (cardDes)
JUNGLE, REMUNERATION, SPIRITS, CLAMOR, ACCUMULATION, EXCITATION = 1001, 1002, 1004, 1005, 1006, 1008
RESERVOIR, EXTRA, HEART, PIRATE, SECOND, PRECAUTIONS = 3002, 3003, 3005, 3006, 3007, 3008
STORED, EXTRA_AGAIN = 30, 20.0  # so much Data at once for ACCUMULATION; seconds until EXTRA works again
ZONE = 25.0  # metres around a detector that are its zone; ours


@functools.lru_cache(None)
def ranks():
    return {row["rank"]: row for row in combat.table("TroveRankData").values()}


@functools.lru_cache(None)
def levels():
    return {int(level): row for level, row in combat.table("TroveSeasonLevelData").items()}


@functools.lru_cache(None)
def challenges():
    """{group: [(challenge, its weight)]}, without those that need others."""
    found = {}
    for row in combat.table("TroveTaskData").values():
        if not any(name in OTHERS for name in handbook.wanted(row["taskID"]).get("condition") or {}):
            found.setdefault(row["groupID"], []).append((row["taskID"], row["weight"]))
    return found


class Research:
    """That of a session's player."""
    def __init__(self, session):
        self.session = session
        self.passives = set()
        self.begin()

    def begin(self):
        """A match begins: what the cards remember."""
        self.stores = self.kills = 0  # for ACCUMULATION and EXCITATION
        self.saved, self.next = False, 0.0  # SECOND has worked; when EXTRA works again (time.monotonic())

    def state(self):
        state = self.session.avatar.setdefault("research", {})
        if state.get("season") != gate.SEASON:  # a new season: a lower rank to begin with, and the cards stay
            rank = ranks().get(state.get("rank"), {}).get("resetRank", 1)
            state.update(season=gate.SEASON, rank=rank, score=ranks().get(rank, {}).get("minScore", 0), top=rank, row=0, ready=[],
                         level=0, exp=0, rewards=[])
            state.setdefault("best", rank)
            state.setdefault("emblems", 0)
            state.setdefault("cards", list(FIRST))
            state.setdefault("decks", [{"cards": [FIRST[0], 0, 0, 0]}] + [{"cards": [0] * len(SLOTS)} for _ in range(DECKS - 1)])
            state.setdefault("deck", 0)
        if state.get("week") != bounties.week():
            state["week"] = bounties.week()
            state["tasks"] = {str(random.choices(*zip(*group))[0]): [PROCESS, 0] for _, group in sorted(challenges().items())}
        return state

    def props(self):
        """For the login, and when a new week begins."""
        state = self.state()
        found = {"rank": state["rank"], "rankScore": state["score"], "maxRank": state["best"], "rankRewards": list(state["ready"]),
                 "seasonLevel": state["level"], "seasonExp": state["exp"], "rewards": list(state["rewards"]), "seasonTask": {},
                 "weeklyTask": {int(task): done for task, (done, _) in state["tasks"].items()},
                 "targetData": {int(task): count for task, (_, count) in state["tasks"].items()},
                 "point": state["emblems"], "case": state["deck"], "cardBag": {card: {"cardID": card} for card in state["cards"]},
                 "cardPages": self.decks(), "talentCases": {deck: {"index": deck} for deck in range(DECKS)}}
        return {"Trove_" + name: value for name, value in found.items()}

    def decks(self):
        return {number: {"index": number, "name": "", **deck} for number, deck in enumerate(self.state()["decks"])}

    def tell(self, **props):
        gate.DB.save()
        self.session.set_props(self.session.avatar_id, {"Trove_" + name: value for name, value in props.items()})

    def tick(self):
        """Now and then: a week can end while he plays."""
        before = self.session.avatar.get("research", {}).get("week")
        if self.state()["week"] != before:
            self.tell(**{name[len("Trove_"):]: value for name, value in self.props().items() if name in ("Trove_weeklyTask", "Trove_targetData")})

    # ---- the challenges ----
    def happened(self, event, number=1, **facts):
        """Something in a match that a challenge may wait for."""
        facts = {"gamePlayType": GAMES, "gamePlayId": self.session.strikes.gameplay, **facts}
        for task, one in self.state()["tasks"].items():
            want = handbook.wanted(task)
            if one[0] != PROCESS or want.get("listenEvent") != event or not season.fits(facts, want.get("condition") or {}):
                continue
            one[1] = min(want.get("targetValue", 1), one[1] + number)
            self.session.set_attr(self.session.avatar_id, ["Trove_targetData", int(task)], one[1], gate.PROP_INT)
            if one[1] >= want.get("targetValue", 1):
                one[0] = FINISHED
                self.session.log(f"shifting gates: challenge {task} is done")
                self.session.set_attr(self.session.avatar_id, ["Trove_weeklyTask", int(task)], FINISHED, gate.PROP_INT)
                gate.DB.save()

    def counted(self, number, *names):
        """So many of something that the challenges, and the quests of the season and the battle pass, only know by a name."""
        self.happened("CustomEnumTrigger", number, **dict.fromkeys(names, number))
        self.session.season.happened("CustomEnumTrigger", number, **dict.fromkeys(names, number))

    def claim_tasks(self):
        found = []
        for task, one in self.state()["tasks"].items():
            if one[0] == FINISHED:
                one[0] = RECEIVED
                found.append(combat.table("TroveTaskData")[task]["rewardID"])
                self.session.set_attr(self.session.avatar_id, ["Trove_weeklyTask", int(task)], RECEIVED, gate.PROP_INT)
        gate.DB.save()
        if found:
            self.session.rewards.give(*found)

    # ---- the rank ----
    def won(self, place=1):
        """A match is over. place: from 1 on. What the place is worth is in the table, and so is more for one win after the other; that
        both are added up is ours."""
        state = self.state()
        if row := ranks().get(state["rank"]):
            state["row"] = state["row"] + 1 if place == 1 else 0
            streak = row["streakScore"][min(state["row"], len(row["streakScore"])) - 1] if state["row"] else 0
            state["score"] = max(0, state["score"] + row["baseScore"][place - 1] + streak)
            state["rank"] = max(rank for rank, one in ranks().items() if one["minScore"] <= state["score"])
            for rank in range(state["top"] + 1, state["rank"] + 1):
                if "reward" in ranks().get(rank, {}):
                    state["ready"].append(rank)
                    self.session.list_append(self.session.avatar_id, "Trove_rankRewards", rank)
            state["top"], state["best"] = max(state["top"], state["rank"]), max(state["best"], state["rank"])
            self.session.log(f"shifting gates: score {state['score']}, rank {state['rank']}")
            self.tell(rankScore=state["score"], rank=state["rank"], maxRank=state["best"])
        self.happened("GamePlaySucceed", troveRanking=place, teamFriendNum=0)

    def claim_ranks(self):
        state = self.state()
        found = [ranks()[rank]["reward"] for rank in state["ready"]]
        while state["ready"]:
            state["ready"].pop()
            self.session.list_pop(self.session.avatar_id, "Trove_rankRewards", len(state["ready"]))
        gate.DB.save()
        if found:
            self.session.rewards.give(*found)

    # ---- the Season Rank ----
    def learn(self, more):
        state = self.state()
        state["exp"] += more
        while (row := levels().get(state["level"])) and state["level"] + 1 in levels() and state["exp"] >= row["exp"]:
            state["exp"] -= row["exp"]
            state["level"] += 1
            if "reward" in levels()[state["level"]]:
                state["rewards"].append(state["level"])
                self.session.list_append(self.session.avatar_id, "Trove_rewards", state["level"])
        self.tell(seasonLevel=state["level"], seasonExp=state["exp"])

    def claim_levels(self, level):
        """level: 0 for all of them."""
        state = self.state()
        found = [one for one in state["rewards"] if level in (0, one)]
        for one in found:
            self.session.list_pop(self.session.avatar_id, "Trove_rewards", state["rewards"].index(one))
            state["rewards"].remove(one)
        gate.DB.save()
        if found:
            self.session.rewards.give(*[levels()[one]["reward"] for one in found])

    # ---- the Talent Deck ----
    def emblems(self, more):
        """Research Emblems: what cards cost."""
        self.state()["emblems"] += more
        self.tell(point=self.state()["emblems"])

    def unlock(self, card):
        state, row = self.state(), combat.table("TroveCardData").get(str(card))
        if row and card not in state["cards"] and row["cost"] <= state["emblems"]:
            state["cards"].append(card)
            state["emblems"] -= row["cost"]
            self.tell(point=state["emblems"])
            self.session.set_attr(self.session.avatar_id, ["Trove_cardBag", card], {"cardID": card}, gate.PROP_AMAP)

    def put(self, deck, slot, card):
        """card: 0 to take out the one that is there."""
        state = self.state()
        if not (0 <= deck < DECKS and 0 <= slot < len(SLOTS)) or state["level"] < SLOTS[slot] or card and card not in state["cards"]:
            return
        cards = state["decks"][deck]["cards"]
        for place, before in enumerate(cards):
            if place == slot or before == card:  # it cannot be there twice
                cards[place] = card if place == slot else 0
                self.session.set_attr(self.session.avatar_id, ["Trove_cardPages", deck, "cards", place], cards[place], gate.LIST_PUT)
        gate.DB.save()
        if deck == state["deck"]:
            self.sync_cards()

    def name(self, deck, name):
        if 0 <= deck < DECKS:
            self.state()["decks"][deck]["name"] = str(name)[:20]
            gate.DB.save()
            self.session.set_attr(self.session.avatar_id, ["Trove_cardPages", deck, "name"], str(name)[:20])

    def choose(self, deck):
        if 0 <= deck < DECKS:
            self.state()["deck"] = deck
            self.tell(case=deck)
            self.sync_cards()

    def sync_cards(self, leaving=False):
        """Only add passive skill records. A missing FireType would otherwise replace the shoot button."""
        match, abilities = self.session.trove, self.session.abilities
        wanted = set()
        if not leaving and match.data and not match.lesson:
            state = self.state()
            cards = state["decks"][state["deck"]]["cards"]
            rows, info = combat.table("TroveCardData"), combat.table("SkillLite/SkillInfo")
            wanted = {skill for card in cards if card and card in state["cards"]
                      for skill in rows.get(str(card), {}).get("addSkills", ())
                      if str(skill) in info and "FireType" not in info[str(skill)]}
        # Ordinary character and weapon skills are managed by Abilities.hold.
        normal = abilities.known.get("SkillLite_skillData", {})
        wanted.difference_update(normal)
        for skill in sorted(self.passives - wanted):
            if skill not in normal:
                abilities.set("SkillLite_skillData", skill, value=None)
        self.passives.intersection_update(wanted)
        new = wanted - self.passives
        if new:
            records = prologue.skills(sorted(new)).get("SkillLite_skillData", {})
            for skill in sorted(new):
                if skill in records:
                    abilities.set("SkillLite_skillData", skill, value=records[skill])
                    self.passives.add(skill)

    def has(self, card):
        """Whether he plays with a card: in a match that counts."""
        state, match = self.state(), self.session.trove
        return bool(match.data and not match.lesson) and card in state["decks"][state["deck"]]["cards"]

    def scanned(self):
        """Whether he is in the zone of a detector."""
        return any(self.session.trove.near(spot, ZONE) for spot in self.session.trove.detector.spots())

    # ---- what the cards do ----
    def more(self):
        """How much more Data an enemy leaves."""
        return self.has(JUNGLE) + (self.has(REMUNERATION) and self.session.trove.quests.busy)

    def stronger(self, enemy):
        """What the player's hits are multiplied with. The parts are added up; that is ours."""
        if not self.session.trove.data:
            return 1.0
        match = self.session.trove
        return (1.0 + 0.10 * (self.has(SPIRITS) and self.scanned()) + 0.04 * self.stores * self.has(ACCUMULATION)
                + 0.15 * (self.has(CLAMOR) and any(enemy is one.boss for one in match.hunt.all))
                + 0.03 * self.kills * (self.has(EXCITATION) and match.quests.busy))

    @property
    def guard(self):
        """What the hits of enemies are multiplied with."""
        match = self.session.trove
        if not match.data:
            return 1.0
        return (1.0 - 0.05 * (self.has(HEART) and self.scanned()) - 0.10 * (self.has(PIRATE) and match.hunt.until is not None)
                - 0.03 * self.has(PRECAUTIONS) * ((match.carried >= 30) + (match.carried >= 50)))

    def shield(self, share):
        """The live game has a second bar for this. Here it fills up his own shield."""
        self.session.nine.gifts.shield(share * self.session.combat.full["shield"])

    def killed(self):
        self.happened("CommonKill")
        if not self.session.trove.quests.busy:
            self.kills = 0
        else:  # the text does not say what makes the stacks
            self.kills = min(5, self.kills + 1)
        if self.has(RESERVOIR):
            self.shield(0.01)

    def stored(self, number, double):
        self.counted(number, "troveCollectProgress", "troveCollectCount")
        if double:
            self.counted(number, "troveCollectCountDouble")
        if number >= STORED:
            self.stores = min(3, self.stores + 1)

    def nucleus(self):
        """He has picked one up."""
        if self.has(EXTRA) and time.monotonic() > self.next:
            self.next = time.monotonic() + EXTRA_AGAIN
            self.shield(0.15)

    def broken(self):
        """His shield is gone."""
        if self.has(SECOND) and self.session.trove.hunt.inside and not self.saved:
            self.saved = True
            self.shield(0.5)


class Handlers:
    """The client's calls about the page, for GateSession."""
    def cs_Trove__GetAllTaskReward(self, eid, *rest):
        self.research.claim_tasks()

    def cs_Trove__GetTroveRankReward(self, eid, *rest):
        self.research.claim_ranks()

    def cs_Trove__GetSeasonLevelReward(self, eid, level, *rest):
        self.research.claim_levels(level)

    def cs_Trove__UnlockCard(self, eid, card, *rest):
        self.research.unlock(card)

    def cs_Trove__SetCard(self, eid, deck, slot, card, *rest):
        self.research.put(deck, slot, card)

    def cs_Trove__SetCardName(self, eid, deck, name, *rest):
        self.research.name(deck, name)

    def cs_Trove__ChangeCardCase(self, eid, deck, *rest):
        self.research.choose(deck)
