"""The Triumphs (Ghost menu, docs/triumphs.md), and the Seals and points that they add up to.

Tables of the client: AchievementData (the Triumphs: each belongs to a Seal, badgeID, or to a career, careerID, where it gives points, achiNum),
BadgeTypeData (the Seals: title, season, and which Seal gilds which), CareerAchiNumReward (what there is for so many points) and TargetListenData,
where the number of a Triumph says what it waits for.

The client gets five properties: Achievement_finishAchiData (when each was finished), listenAchiData (how far the others are),
needReceiveRewardAchi and needReceiveRewardAchiNum (the rewards that wait) and careerAchiNum (the points). The Seals that he has are a set of
bits. As for the Handbook, what can be read from what the player has done and owns is read; the rest is counted from now on."""
import functools
import time

import combat
import gate
import handbook
import rewards
import season

DONE = "Achievement_"
ADD, MOST = "addVar", ("cover", "maxCover")  # TargetListenData.handleType: add the number, or keep the highest one. addOne: one more
WORLD = 100000  # the numbers of the places in the open world are higher: 100201 is part of the destination 1002


def table():
    return combat.table("AchievementData")


@functools.lru_cache(None)
def triumphs():
    return {int(number): row for number, row in table().items() if row.get("isPublish")}


@functools.lru_cache(None)
def seals():
    return {int(number): row for number, row in combat.table("BadgeTypeData").items()}


@functools.lru_cache(None)
def parts_of(seal):
    return [number for number, row in triumphs().items() if row.get("badgeID") == seal]


@functools.lru_cache(None)
def gilds():
    """{a Seal that gilds another: that one}."""
    return {row["gildedBadge"]: seal for seal, row in seals().items() if row.get("gildedBadge") in seals()}


@functools.lru_cache(None)
def steps():
    """What there is for so many points."""
    return {int(points): row["rewardNo"] for points, row in combat.table("CareerAchiNumReward").items()}


def parts(number):
    """The targets that a Triumph consists of: {target: what it is worth}. One has the name of a fact instead: that belongs to its own event."""
    return {int(part): worth for part, worth in (handbook.wanted(number).get("subTargets") or {}).items() if part.isdigit()}


@functools.lru_cache(None)
def rows():
    """The Triumphs for so many in a row: {target: [(Triumph, what it is worth there)]}. What breaks the row is worth less than nothing, more
    than the whole row (seven wins: a win 1, a defeat -13), so these go up and down, and never below 0."""
    found = {}
    for number in triumphs():
        if min(parts(number).values(), default=0) < 0:
            for part, worth in parts(number).items():
                found.setdefault(part, []).append((number, worth))
    return found


@functools.lru_cache(None)
def listening():
    """{event: the targets that wait for it}, with those that a Triumph consists of (subTargets)."""
    found = {}
    for target in sorted({*triumphs(), *(part for number in triumphs() for part in parts(number))}):
        if event := handbook.wanted(target).get("listenEvent"):
            found.setdefault(event, []).append(target)
    return found


# ---- what can be read ----
def collected(session, quality):
    """How many different weapons of a rarity he has ever had."""
    return sum(rewards.entry("ItemData", item).get("quality") == quality for item in session.avatar.get("acquired", []))


READ = {"TeamLevelChange": lambda session, c: session.avatar.get("teamLevel", 1),
        "ChapterLevelChange": lambda session, c: session.handbook.level(),
        "BPLevelUp": lambda session, c: session.battlepass.level(),
        "GotRoleNum": lambda session, c: len(session.relics.levels),
        "GotNewRole": lambda session, c: int(c.get("roleId") in session.relics.levels),
        "RoleProficiencyLevelChange": lambda session, c: session.avatar.get("roles", {}).get(c.get("roleID"), {}).get("proficiencyLevel", 0),
        "SkillLevelUp": handbook.grown,
        "WeaponStarUp": lambda session, c: sum(weapon["enhanceLevel"] >= c["level"] for weapon in session.weapons.values()),
        "AcquireNewEquip": lambda session, c: collected(session, c.get("equipQuality")),
        "FinishTask": lambda session, c: int(c.get("idType") == "task" and str(c["idValue"]) in session.avatar.get("questsDone", {})),
        "TaskStepSuccess": lambda session, c: handbook.step_done(session, c["taskID"], c["stepIdx"]),
        "GamePlaySucceed": handbook.won}


class Triumphs:
    """Those of a session's player. Saved in avatar["triumphs"]: when each was finished (done), the ones whose reward waits (ready), the Seals
    he has, the points whose reward he has had (paid), what he follows (tracked), what has happened how often (counts), and with what (seen)
    where only different ones count."""
    def __init__(self, session):
        self.session = session
        self.told = None  # Achievement_listenAchiData, as the client has it; None: it has not been told yet
        self.bits = False  # whether the client has the bits of the Seals
        self.waiting = []  # Achievement_needReceiveRewardAchiNum, as the client has it

    def state(self):
        return self.session.avatar.setdefault("triumphs", {"done": {}, "ready": [], "seals": [], "paid": [], "tracked": [], "counts": {}, "seen": {}})

    # ---- how far he is ----
    def possible(self, number):
        """Whether he can work on it now: not in a Seal that is over (expired), of another season or not yet to be gilded, nor at an event that
        is not on. The client does not show progress for these either."""
        row = triumphs()[number]
        if when := row.get("scheduleID"):
            times = combat.table("ScheduleData").get(str(when), {})
            if not times.get("IsAlwaysOn") and not (
                    "endTime" in times and season.moment(times["startTime"]) <= time.time() < season.moment(times["endTime"])):
                return False
        if (seal := row.get("badgeID")) is None:
            return True
        its = seals().get(seal, {})
        return not its.get("expired") and its.get("seasonID", gate.SEASON) == gate.SEASON and (
            seal not in gilds() or gilds()[seal] in self.state()["seals"])

    def open(self):
        done = self.state()["done"]
        return [number for number in triumphs() if str(number) not in done and self.possible(number)]

    def so_far(self, target):
        """How often a target has happened."""
        want, state = handbook.wanted(target), self.state()
        if "deduplication" in want:
            return len(state["seen"].get(str(target), ()))
        read = READ.get(want.get("listenEvent"), lambda *_: 0)(self.session, want.get("condition") or {})
        return max(read, state["counts"].get(str(target), 0))

    def count(self, number):
        """At most as often as it is wanted."""
        found = 0
        for part, worth in parts(number).items():
            one = handbook.wanted(part)
            found += worth * (self.so_far(part) if one.get("isSubRepeat") else min(self.so_far(part), one.get("targetValue", 1)))
        if not parts(number) or min(parts(number).values()) < 0:
            found = self.so_far(number)
        return min(found, handbook.wanted(number).get("targetValue", 1))

    def happened(self, event, number=1, **facts):
        """Something that Triumphs may wait for."""
        state, new = self.state(), False
        for target in listening().get(event, ()):
            want, key = handbook.wanted(target), str(target)
            if not season.fits(facts, want.get("condition") or {}):
                continue
            if "deduplication" in want:
                which = next((value for name, value in facts.items() if name.lower() == want["deduplication"].lower()), None)
                seen = state["seen"].setdefault(key, [])
                if which is not None and which not in seen:
                    seen.append(which)
                    new = True
                continue
            for row, worth in rows().get(target, ()):
                state["counts"][str(row)] = max(0, state["counts"].get(str(row), 0) + worth)
            before, how = state["counts"].get(key, 0), want.get("handleType")
            state["counts"][key] = max(before, number) if how in MOST else before + (number if how == ADD else 1)
            new = True
        if new:
            self.check()

    def killed(self, enemy, weak):
        """He has killed an enemy."""
        look = combat.table("BasePrefab/MonsterPrefab").get(enemy.prefab_id, {}).get("Property", {}) if enemy else {}
        facts = {"monsterType": look.get("race"), "monsterRank": look.get("rank"), "hitWeak": int(bool(weak))}
        if enemy:
            facts["monsterId"] = enemy.prefab_id
        if self.session.strikes.data:
            facts.update(played(self.session.strikes.gameplay))
        elif self.session.spaceno and self.session.spaceno > WORLD:
            facts["destID"] = self.session.spaceno // 100
        self.happened("KillMonster", **facts)

    def received(self, item, number):
        row = rewards.entry("ItemData", item)
        self.happened("ReceiveItem", number, itemID=item, itemType=row.get("itemType"), quality=row.get("quality"))
        self.happened("ReceivedItem", number, itemID=item)

    def rewarded(self, reward):
        """He has got a reward. It has a source in RewardDetail, such as the butterflies of a place."""
        self.happened("ReceiveReward", rewardNo=reward, spaceNo=self.session.spaceno)
        for source in {row.get("source") for row in rewards.entry("RewardDetail", reward).values() if isinstance(row, dict)} - {None}:
            self.happened("ReceiveReward", source=source, spaceNo=self.session.spaceno)

    def check(self):
        """Something has changed that Triumphs may wait for. What was finished before the client knows of any (told) comes with the login."""
        state, finished = self.state(), []
        for number in self.open():
            count = self.count(number)
            if count >= handbook.wanted(number).get("targetValue", 1):
                state["done"][str(number)] = int(time.time())
                state["ready"].append(number)
                finished.append(number)
            elif self.told is not None and count != self.told.get(number):
                self.told[number] = count
                self.change("listenAchiData", number, count)
        if not finished:
            return
        gate.DB.save()
        self.session.log(f"triumphs: {finished} finished")
        if self.told is None:
            return
        for number in finished:
            if self.told.pop(number, None) is not None:
                self.change("listenAchiData", number, None)
            self.session.list_append(self.session.avatar_id, DONE + "needReceiveRewardAchi", number)
            self.change("finishAchiData", number, state["done"][str(number)])
        before, now = self.waiting, self.points_ready()
        self.waiting = now
        self.session.set_props(self.session.avatar_id, {DONE + "careerAchiNum": self.points()})
        for points in now[len(before):]:
            self.session.list_append(self.session.avatar_id, DONE + "needReceiveRewardAchiNum", points)

    # ---- what the client knows ----
    def change(self, name, key, value):
        self.session.set_attr(self.session.avatar_id, [DONE + name, key], value, None if value is None else gate.PROP_INT)

    def points(self):
        return sum(triumphs().get(int(number), {}).get("achiNum", 0) for number in self.state()["done"])

    def points_ready(self):
        """The rewards for points that wait for him."""
        return [points for points in sorted(steps()) if points <= self.points() and points not in self.state()["paid"]]

    def props(self):
        """For the login."""
        if not triumphs():
            return {}
        self.told, state = None, self.state()
        self.check()
        self.told = {number: self.count(number) for number in self.open()}
        self.waiting = self.points_ready()
        found = {"finishAchiData": {int(number): when for number, when in state["done"].items()}, "listenAchiData": dict(self.told),
                 "needReceiveRewardAchi": list(state["ready"]), "needReceiveRewardAchiNum": list(self.waiting), "careerAchiNum": self.points(),
                 "trackingAchis": list(state["tracked"])}
        return {DONE + name: value for name, value in found.items()}

    def arrive(self):
        """After the login the client has an empty set of bits."""
        if not self.bits:
            self.bits = True
            for seal in self.state()["seals"]:
                self.bit(seal)

    def bit(self, seal):
        self.session.entity_call("Achievement.BitsetAutoSyncFunc", "finishBadgeData", seal, True, eid=self.session.avatar_id)

    # ---- the rewards ----
    def claim(self, *wishes):
        """The rewards of these. The last one of a Seal brings the Seal and its title. Only what he has got is ticked off: he can ask again if
        giving it fails."""
        state = self.state()
        wishes = [number for number in dict.fromkeys(wishes) if number in state["ready"]]
        if not wishes:
            return
        full, titles = [], {}
        for seal in {triumphs()[number].get("badgeID") for number in wishes if number in triumphs()} - {None, *state["seals"]}:
            if all(str(number) in state["done"] and (number in wishes or number not in state["ready"]) for number in parts_of(seal)):
                full.append(seal)
                if title := seals().get(seal, {}).get("titleItem"):
                    titles[title, None] = 1
        with gate.DB.whole():
            self.session.rewards.give(*(triumphs()[number]["finishReward"] for number in wishes if number in triumphs()),
                                      **({"Achievement": titles} if titles else {}))
            for number in wishes:
                self.session.list_pop(self.session.avatar_id, DONE + "needReceiveRewardAchi", state["ready"].index(number))
                state["ready"].remove(number)
            for seal in full:
                state["seals"].append(seal)
                self.session.log(f"triumphs: Seal {seal}")
                self.bit(seal)
            gate.DB.save()
        if full:
            self.check()  # now he can gild it

    def claim_points(self, points):
        if points not in self.points_ready():
            return
        with gate.DB.whole():
            self.session.rewards.give(steps()[points])
            self.session.list_pop(self.session.avatar_id, DONE + "needReceiveRewardAchiNum", self.waiting.index(points))
            self.waiting.remove(points)
            self.state()["paid"].append(points)
            gate.DB.save()

    def track(self, number, on):
        """He follows one, or no longer."""
        tracked = self.state()["tracked"]
        if on and number in triumphs() and number not in tracked:
            tracked.append(number)
            self.session.list_append(self.session.avatar_id, DONE + "trackingAchis", number)
        elif not on and number in tracked:
            self.session.list_pop(self.session.avatar_id, DONE + "trackingAchis", tracked.index(number))
            tracked.remove(number)
        gate.DB.save()


def played(gameplay):
    """What Triumphs ask about an activity."""
    row = combat.table("ActivityRuleData").get(str(gameplay), {})
    return {"gamePlayId": gameplay, "gamePlayType": row.get("gameplayType"), "gamePlayDifficulty": row.get("difficulty")}


class Handlers:
    """The client's calls about the Triumphs, for GateSession."""
    def cs_Achievement__ReceiveAchievementReward(self, eid, wishes, *rest):
        self.triumphs.claim(*wishes)

    def cs_Achievement__ReceiveAchiNumReward(self, eid, points, *rest):
        self.triumphs.claim_points(points)

    def cs_Achievement__TrackAchievement(self, eid, number, on, *rest):
        self.triumphs.track(number, on)

    def cs_Achievement__GetSeasonBadgeFinishNum(self, eid, seal, *rest):
        """How many players have a Seal, and of how many: here there is only this one."""
        self.entity_call("Achievement.GetSeasonBadgeFinishNumCB", seal, int(seal in self.triumphs.state()["seals"]), 1, eid=eid)
