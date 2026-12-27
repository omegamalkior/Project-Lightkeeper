"""The season: its quests, its level and its stages (Ghost menu, docs/season.md). The page is that of the seasons from the fourth on.

Tables of the client: SeasonQuestDataS4 (the quests: stage, one of four kinds, reward), SeasonQuestRewardDataS4 (what there is for so many
points of a kind), SeasonLevelDataS4, SeasonPhaseDataS4 (what a stage needs, and from when on), and TargetListenData (what a quest waits for).

The client works out the state of a quest from three properties: SeasonS4_questListenTargets (how far it is), questFinishs (its reward can be
claimed) and questGotRewards (it has been). Its reward has points for its kind ("Seasonal Quest Progress").
Most of what they wait for is read from what the player has done and owns, as for the Handbook. What has to happen so many times (COUNTED) is
counted from the beginning of the season on, for the later stages too; that is ours. The quests that wait for something the server does not
have yet stay open."""
import datetime
import functools
import operator
import time

import bounties
import combat
import gate
import handbook
import missions
import rewards

KINDS = {1: "active", 2: "challenge", 3: "experience", 4: "cultivate"}  # UConst.SeasonQuestType, and what their properties are called
ADVENTURES, CASUAL = 1, 5  # gamePlayGroup: strikes and what is like them; the races and other things for in between
FISHING = 33  # the gameplayType that the casual points know it under
COMPARE = {"==": operator.eq, "!=": operator.ne, ">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt}
MINUTE = 60.0
MOST, BUT = ("ghTime", "totalTime", "troveRanking"), "ignoreGamepaly"  # conditions: at most so much; not this activity (the client writes it like that)


@functools.lru_cache(None)
def quests():
    """Those of this season: {quest: its row}."""
    return {int(quest): row for quest, row in combat.table("SeasonQuestDataS4").items() if row["id"] == gate.SEASON}


@functools.lru_cache(None)
def steps():
    """What there is for so many points of a kind: {number: (kind, points, reward)}."""
    return {int(number): (row["questTypeID"], row["scale"], row["rewardID"]) for number, row in combat.table("SeasonQuestRewardDataS4").items()
            if row["id"] == gate.SEASON}


def stage(number):
    return combat.table("SeasonPhaseDataS4").get(str(gate.SEASON), {}).get(str(number), {})


def moment(text):
    """When that is, "[GT]2027-01-04 00:00:00" (UTC-8)."""
    return datetime.datetime.fromisoformat(text[4:] + "-08:00").timestamp()


def group(gameplay):
    """Which kind of activity the quests take it for."""
    kind = combat.table("ActivityRuleData").get(str(gameplay), {}).get("gameplayType")
    return ADVENTURES if kind in missions.TEAMS else CASUAL if str(kind) in combat.table("SeasonCasualGamepalyData") else None


def fits(facts, condition):
    """Whether something that has happened is what a quest waits for. ghTime, totalTime: in so many seconds. troveRanking: at least this place.
    customEnum: name -> what to compare it by, and with what."""
    return all(name in facts and COMPARE[how](facts[name], value) for name, (how, value) in condition.get("customEnum", {}).items()) and all(
        name in facts and (facts[name] <= value if name in MOST else facts[name] in (value if isinstance(value, list) else [value]))
        for name, value in condition.items() if name not in ("customEnum", BUT)) and (
        BUT not in condition or facts.get("gamePlayId") != condition[BUT])


def strong(session, condition):
    """How many characters have, or once had, so much Power, or have it from their weapons or artifacts."""
    part = {"weaponScore": lambda role: sum(session.weaponry.power(session.weapons[uid]) for uid in session.characters.equips.get(role, {}).values()
                                            if uid in session.weapons),
            "artifactScore": session.artifacts.power}.get(condition.get("scoreType"), lambda role: session.relics.saved(role).get("maxScore", 0))
    return sum(part(role) >= condition["score"] for role in session.relics.levels)


def strongest(session, condition):
    roles = [condition["roleId"]] if "roleId" in condition else session.relics.levels
    return max((session.relics.saved(role).get("maxScore", 0) for role in roles if role in session.relics.levels), default=0)


def different(session, condition):
    """How many different weapons of a rarity he has."""
    found = {rewards.item_of("weapons", weapon) for weapon in session.weapons.values()}
    return sum(rewards.entry("ItemData", item).get("quality") == condition.get("quality") for item in found)


# ---- what they wait for: read from what there is, or counted ----
READ = {"SeasonLoginPassDay": lambda season, c: season.state()["days"],
        "SeasonPlaytimeAdd": lambda season, c: int(season.state()["minutes"]),
        "SeasonLevelChange": lambda season, c: season.state()["level"],
        "SeasonStageUp": lambda season, c: season.state()["stage"],
        "BPLevelUp": lambda season, c: season.session.battlepass.level(),
        "FinishSeasonTask": lambda season, c: len(season.state()["ready"]) + len(season.state()["claimed"]),
        "RoleScoreChange": lambda season, c: strongest(season.session, c), "ScoreRoleNum": lambda season, c: strong(season.session, c),
        "EmanarePointActivation": lambda season, c: season.session.emanare.points(),
        "SpecificScoreEmanareRoleCount": lambda season, c: season.session.emanare.stationed(c.get("score", 0)),
        "ExoticResonanceStarUp": lambda season, c: season.session.resonance.tiers(c.get("slotType"), c.get("starLevel", 1)),
        "GotRoleNum": lambda season, c: len(season.session.relics.levels), "OwnItem": lambda season, c: different(season.session, c)}


@functools.lru_cache(None)
def counted():
    """What the quests wait for that has to happen: {target: its row}. Some quests consist of several of these (subTargets)."""
    targets = [quest["targetID"] for quest in quests().values()]
    parts = [int(part) for target in targets for part in handbook.wanted(target).get("subTargets") or ()]
    return {target: handbook.wanted(target) for target in targets + parts if handbook.wanted(target).get("listenEvent") not in (*READ, None)}


class Season:
    """That of a session's player. Saved in avatar["season"]: its number, his stage, level and experience, the quests that are finished (ready)
    and those with a claimed reward, his points by kind, the claimed rewards for those (paid), what has happened how often (counts), on how
    many days he has played (days; day: the last one) and for how many minutes; the casual points of this day by activity (casual) and of
    this week (fun), and the rewards for those that he has had."""
    def __init__(self, session):
        self.session, self.since = session, 0.0
        self.told = {}  # SeasonS4_questListenTargets, as the client has it

    def state(self):
        state = self.session.avatar.setdefault("season", {})
        if state.get("id") != gate.SEASON:
            state.clear()
            state.update(id=gate.SEASON, stage=1, level=1, exp=0, ready=[], claimed=[], points={}, paid=[], counts={}, days=0, day=0, minutes=0,
                         week=0, casual={}, fun=0, had=[])
        if state["week"] != bounties.week():
            state.update(week=bounties.week(), fun=0, had=[])
        if state["day"] != rewards.today():
            state.update(day=rewards.today(), days=state["days"] + 1, casual={})
        return state

    def props(self):
        """For the login."""
        state = self.state()
        casual = {"Season_casualDailyValue": {int(kind): points for kind, points in state["casual"].items()}, "Season_casualValue": state["fun"],
                  "Season_casualReward": list(state["had"])}
        if not quests():
            return casual
        self.told = {quest: self.count(quest) for quest in self.open()}
        found = {"seasonPhase": state["stage"], "seasonLevel": state["level"], "seasonExp": state["exp"], "questListenTargets": dict(self.told),
                 "questFinishs": list(state["ready"]), "questGotRewards": list(state["claimed"]), "questFinishWaits": []}
        for number, name in KINDS.items():
            found[name + "Scale"] = state["points"].get(str(number), 0)
            found[name + "ScaleRewards"] = [step for step in state["paid"] if step in steps() and steps()[step][0] == number]
        return {**casual, **{"SeasonS4_" + name: value for name, value in found.items()}}

    def tell(self, **props):
        self.session.set_props(self.session.avatar_id, {"SeasonS4_" + name: value for name, value in props.items()})

    def open(self):
        """The quests of his stages that are not finished."""
        state = self.state()
        return [quest for quest, row in quests().items() if row["phaseID"] <= state["stage"] and quest not in state["ready"] + state["claimed"]]

    # ---- how far he is ----
    def count(self, quest):
        """At most as often as the quest wants it."""
        want = handbook.wanted(quests()[quest]["targetID"])
        if "subTargets" in want:
            found = sum(self.happened_so_far(int(part)) for part in want["subTargets"])
        elif want.get("listenEvent") in READ:
            found = READ[want["listenEvent"]](self, want.get("condition") or {})
        else:
            found = self.happened_so_far(quests()[quest]["targetID"])
        return min(found, want.get("targetValue", 1))

    def happened_so_far(self, target):
        """Of a part of a quest, only what counts for the whole: some count again and again."""
        found, want = self.state()["counts"].get(str(target), 0), handbook.wanted(target)
        return found if want.get("isSubRepeat") or not want.get("isSub") else min(found, want.get("targetValue", 1))

    def happened(self, event, number=1, **facts):
        """Something that quests may wait for, those of the battle pass too, and Triumphs."""
        self.session.battlepass.happened(event, number, **facts)
        if event not in ("KillMonster", "ReceiveReward"):  # those the Triumphs hear of with more to say about them (killed, rewarded)
            self.session.triumphs.happened(event, number, **facts)
        counts, new = self.state()["counts"], False
        for target, want in counted().items():
            if want["listenEvent"] == event and fits(facts, want.get("condition") or {}):
                counts[str(target)], new = counts.get(str(target), 0) + number, True
        if new:
            self.check()

    def won(self, gameplay, seconds, **facts):
        """He has finished an activity. facts: what there is to say about it besides."""
        row = combat.table("ActivityRuleData").get(str(gameplay), {})
        kind = row.get("gameplayType")
        role = combat.table("RoleData").get(self.session.characters.role, {})
        self.happened("GamePlaySucceed", gamePlayId=gameplay, gamePlayType=kind, gamePlayGroup=group(gameplay), ghTime=seconds,
                      totalTime=seconds, gamePlayDifficulty=row.get("difficulty"), roleID=self.session.characters.role, teamNum=1,
                      roleType=role.get("roleType"), roleElementType=role.get("elementType"), **facts)
        self.happened("CompleteDungeon", gameplayId=gameplay)
        self.play(kind)

    def check(self):
        """Something has changed that quests may wait for."""
        if self.session.triumphs.told is not None:
            self.session.triumphs.check()
        if not quests():
            return
        self.go_on()
        state, me, before = self.state(), self.session.avatar_id, -1
        while before != len(state["ready"]):  # some wait for a number of finished ones
            before = len(state["ready"])
            for quest in self.open():
                count = self.count(quest)
                if count >= handbook.wanted(quests()[quest]["targetID"]).get("targetValue", 1):
                    self.finish(quest)
                elif count != self.told.get(quest):
                    self.told[quest] = count
                    self.session.set_attr(me, ["SeasonS4_questListenTargets", quest], count, gate.PROP_INT)

    def go_on(self):
        """The next stage. It needs a level, and a day: the later one of two, because the earlier one asks for a place that we do not have. The
        client has a page for it where the player does that himself; nobody has seen its call yet, so here it comes by itself."""
        state, row = self.state(), stage(self.state()["stage"])
        if "phaseUpTimeMax" in row and state["level"] >= row["phaseUpPhaseLevel"] and time.time() >= moment(row["phaseUpTimeMax"]):
            state["stage"] += 1
            gate.DB.save()
            self.session.log(f"season: stage {state['stage']}")
            for quest in self.open():
                if quest not in self.told:
                    self.told[quest] = self.count(quest)
                    self.session.set_attr(self.session.avatar_id, ["SeasonS4_questListenTargets", quest], self.told[quest], gate.PROP_INT)
            self.tell(seasonPhase=state["stage"])
            self.session.set_props(self.session.avatar_id, {"Reward_rewardLevel": self.session.rewards.rank})
            self.go_on()

    def finish(self, quest):
        self.session.log(f"season: quest {quest} is finished")
        self.state()["ready"].append(quest)
        gate.DB.save()
        if self.told.pop(quest, None) is not None:  # the client may never have heard of it
            self.session.set_attr(self.session.avatar_id, ["SeasonS4_questListenTargets", quest], None)
        self.session.list_append(self.session.avatar_id, "SeasonS4_questFinishs", quest)

    def tick(self, now):
        """The minutes that he has played."""
        if self.session.arrived and now > self.since + MINUTE:
            self.state()["minutes"] += bool(self.since)
            self.since = now
            self.session.battlepass.tick()
            self.session.research.tick()
            self.check()

    # ---- the casual points: the page of the activities shows them ----
    def play(self, kind):
        """He has raced, fished or something like that. Each of these gives points a few times a day."""
        state, row = self.state(), combat.table("SeasonCasualGamepalyData").get(str(kind))
        if not row or state["casual"].get(str(kind), 0) >= row["maxValue"]:
            return
        state["casual"][str(kind)] = state["casual"].get(str(kind), 0) + row["addValue"]
        state["fun"] = min(state["fun"] + row["addValue"], max(step["value"] for step in combat.table("SeasonCasualRewardData").values()))
        gate.DB.save()
        self.session.set_attr(self.session.avatar_id, ["Season_casualDailyValue", kind], state["casual"][str(kind)], gate.PROP_INT)
        self.session.set_props(self.session.avatar_id, {"Season_casualValue": state["fun"]})

    def claim_casual(self):
        state = self.state()
        new = [row for row in sorted(combat.table("SeasonCasualRewardData").values(), key=lambda row: row["value"])
               if row["value"] <= state["fun"] and row["id"] not in state["had"]]
        for row in new:
            state["had"].append(row["id"])
            self.session.list_append(self.session.avatar_id, "Season_casualReward", row["id"])
        gate.DB.save()
        self.session.rewards.give(*(row["rewardID"] for row in new))

    # ---- his level ----
    def learn(self, number):
        """Season XP: from rewards, and what is too much for the highest team level."""
        state, levels = self.state(), combat.table("SeasonLevelDataS4")
        state["exp"] += number
        while str(state["level"] + 1) in levels and state["exp"] >= levels[str(state["level"])]["exp"]:
            state["exp"] -= levels[str(state["level"])]["exp"]
            state["level"] += 1
            self.session.rewards.give(levels[str(state["level"])].get("reward"))
        gate.DB.save()
        self.tell(seasonExp=state["exp"], seasonLevel=state["level"])
        self.check()

    # ---- the rewards ----
    def claim(self, *wishes):
        state = self.state()
        wishes = [quest for quest in dict.fromkeys(wishes) if quest in state["ready"]]
        for quest in wishes:
            self.session.list_pop(self.session.avatar_id, "SeasonS4_questFinishs", state["ready"].index(quest))
            state["ready"].remove(quest)
            state["claimed"].append(quest)
            self.session.list_append(self.session.avatar_id, "SeasonS4_questGotRewards", quest)
            row = quests()[quest]
            kind = str(row["questTypeID"])
            state["points"][kind] = state["points"].get(kind, 0) + row["questExp"]
            self.tell(**{KINDS[row["questTypeID"]] + "Scale": state["points"][kind]})
        if wishes:
            gate.DB.save()
            self.session.rewards.give(*(quests()[quest]["rewardID"] for quest in wishes))
        return wishes

    def claim_steps(self, *wishes):
        """What there is for his points."""
        state = self.state()
        wishes = [step for step in dict.fromkeys(wishes) if step in steps() and step not in state["paid"] and (
            state["points"].get(str(steps()[step][0]), 0) >= steps()[step][1])]
        for step in wishes:
            state["paid"].append(step)
            self.session.list_append(self.session.avatar_id, "SeasonS4_" + KINDS[steps()[step][0]] + "ScaleRewards", step)
        if wishes:
            gate.DB.save()
            self.session.rewards.give(*(steps()[step][2] for step in wishes))
        return wishes


class Handlers:
    """The client's calls about the season, for GateSession."""
    def cs_Season__GiveAllCasualReward(self, eid, *rest):
        self.season.claim_casual()

    def cs_SeasonS4__GetQuestReward(self, eid, wishes, *rest):
        self.entity_call("SeasonS4.ReceiveQuestRewardBatch", self.season.claim(*wishes), eid=eid)

    def cs_SeasonS4__GetAllQuestReward(self, eid, *rest):
        self.season.claim(*self.season.state()["ready"])
        self.season.claim_steps(*steps())
        self.entity_call("SeasonS4.ReceiveAllQuestReward", eid=eid)

    def cs_SeasonS4__GetQuestScaleRewardBatch(self, eid, kind, wishes, *rest):
        self.entity_call("SeasonS4.ReceiveQuestScaleRewardBatch", kind, self.season.claim_steps(*wishes), eid=eid)
