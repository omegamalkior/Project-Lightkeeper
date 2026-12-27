"""Operation Cordon: two towers of stages, on the maps of strikes (RealmStrike in the client, gameplayType 42; docs/cordon.md).

Tables of the client: ScheduleMultipleData (the cycles, two weeks each), RealmStrikePeriodData (which map a tower has in a cycle, and what
score is good there), RealmStrikeLevelData and RealmStrikeDiffcultyData (the stages), RealmStrikePassUnlockData (how far a score takes him),
RealmStrikeStarRewardData, RealmStrikeAffixGroupData and PrestigeModifierData (the modifiers).

strikes.py plays a run. This is what is around it: the stages that are open, the stars and the rewards, and the score. The client knows what a
whole run is worth, with its modifiers, and shows it before (RealmStrikeTools.EstimateScoreAndLevel). How the score grows on the way there is
ours: with each enemy, and all are worth the same. From a certain time on it falls again, each second."""
import itertools
import math
import time

import combat
import gate
import season

TYPE = 42  # UConst.GameplayType.RealmStrike
SCHEDULE = "201007"  # UConst.ScheduleIDEnum.REALM_STRIKE
DIFFUSION, CONTAINMENT = 1, 2  # the towers
STAGES = 10  # of a tower; after them the first one goes on without an end, and each stage from 11 on is like stage 11
STAR_ROLES = 2  # so many characters count for the stars of a tower (ConstData.REALMSTRIKE_LEVEL_STAR_ROLE), each in one of them
GEARS = {1: ("sConf", "incAffixsConf1"), 2: ("aConf", "incAffixsConf2")}  # RealmStrikeAffixGear: the two presets that one can vote for
# What some modifiers do to the enemies: how much more health they have, and how much harder they hit. The page tells it. The others only count
# for the score so far
HARDER = {3001: (1.1, 1.1), 3003: (1.3, 1.2), 1102: (1.2, 1.0)}
LONGER = 1113  # they hit harder for every minute that the battle lasts, by a tenth, up to twice as hard
SLOTS = {"incAffixs": 3, "decAffixs": 1, "challengeAffixs": 3}  # RealmStrikeTools.EnumAffixKey, and how many of each


def period():
    """The cycle of these weeks."""
    now, found = time.time(), 0
    for row in combat.table("ScheduleMultipleData").get(SCHEDULE, {}).values():
        if season.moment(row["startTime"]) <= now:
            found = max(found, row["timeID"])
    return found


def conf(tower):
    return combat.table("RealmStrikePeriodData").get(str(period()), {}).get(str(tower), {})


def tower_of(gameplay):
    return next((int(key[0]) for key, row in combat.table("RealmStrikeDiffcultyData").items() if row["gameplayID"] == int(gameplay)), None)


def dungeon(gameplay):
    """The map of an activity in this cycle."""
    return conf(tower_of(gameplay)).get("ID")


def perks(gameplay):
    """What the enemies of an activity have in this cycle, like ActivityRuleData.challengeInfoNew."""
    return conf(tower_of(gameplay)).get("challengePerk", {}).get(str(gameplay), ())


def stage(tower, level):
    """A stage, with its difficulty."""
    row = combat.table("RealmStrikeLevelData").get(str(tower), {}).get(str(min(level, STAGES + 1)), {})
    return {**row, **combat.table("RealmStrikeDiffcultyData").get(row.get("levelDifficulty"), {})}


def penalty(tower, seconds):
    """What he has lost after so long."""
    steps = sorted((int(start), rate) for start, rate in conf(tower).get("TimePenalty", {}).items())
    return sum(rate * max(0.0, min(seconds, end) - start) for (start, rate), end in zip(steps, [*(start for start, _ in steps[1:]), math.inf]))


def grades(tower, level):
    """The scores for a B, an A and an S (GameplayUtil.GetRealmStrikeGearScore)."""
    whole, level = conf(tower)["PreTotalScore"] * stage(tower, level)["levelScoreRatio"], min(level, STAGES + 1)
    return [int(whole * max(rate for start, rate in conf(tower)["Score" + grade].items() if level >= int(start))) for grade in "BAS"]


def last(tower):
    """The last stage that can be open."""
    return math.inf if tower == DIFFUSION else STAGES


class Cordon:
    """What a session's player has done there. Saved in avatar["cordon"]: the cycle (period), whether he has seen its beginning (seen), by
    tower the stage that is open (open), the last one he has cleared (passed), the stages whose first reward he has had (first), and how far
    each character got (roles) and got stars (stars); the star rewards that he has had (paid), and the modifiers that he has chosen."""
    def __init__(self, session):
        self.session = session
        self.wish = DIFFUSION, 1  # the tower and the stage that he wants to play, or plays
        self.with_, self.score, self.sent = {}, 0, 0.0  # with these modifiers; what the client has been told, and when
        self.facts = {}  # about the last run, for quests

    def state(self):
        state = self.session.avatar.setdefault("cordon", {})
        if state.get("period") != period():
            state.clear()
            state.update(period=period(), seen=False, paid=[], towers={str(tower): {"open": 1, "passed": 0, "first": [], "roles": {}, "stars": {}}
                                                                       for tower in (DIFFUSION, CONTAINMENT)},
                         modifiers={str(tower): {name: [0] * number for name, number in SLOTS.items()} for tower in (DIFFUSION, CONTAINMENT)})
        return state

    def stars(self):
        """As the client counts them (GameplayUtil.GetRealmStrikeStarNum): two characters for each tower, nobody twice."""
        towers = {tower: self.state()["towers"][str(tower)]["stars"] for tower in (DIFFUSION, CONTAINMENT)}
        roles = {role for stars in towers.values() for role in stars}
        worth = {tower: {role: stage(tower, level).get("levelStarNum", 0) for role, level in stars.items()} for tower, stars in towers.items()}
        few = {tower: sorted(roles, key=lambda role: -worth[tower].get(role, 0))[:2 * STAR_ROLES] for tower in towers}
        return max((sum(worth[DIFFUSION].get(role, 0) for role in one) + sum(sorted((
            worth[CONTAINMENT].get(role, 0) for role in few[CONTAINMENT] if role not in one), reverse=True)[:STAR_ROLES])
            for one in itertools.combinations([*few[DIFFUSION], None, None], STAR_ROLES)), default=0)

    def levels(self):
        return {int(tower): {"unlockLevel": it["open"], "maxPassLevel": it["passed"], "firstRewardData": list(it["first"]),
                             "rolePassLevel": dict(it["roles"]), "roleStarLevel": dict(it["stars"])} for tower, it in self.state()["towers"].items()}

    def props(self):
        """For the login, and when a new cycle begins."""
        if not conf(DIFFUSION):
            return {}
        state = self.state()
        found = {"isUnlock": True, "periodID": state["period"], "maxStarNum": self.stars(), "realmLevelData": self.levels(),
                 "starRewardData": list(state["paid"]), "roleHistory": {}, "periodHistory": [], "seasonPosterFlag": state["seen"],
                 "periodPosterFlag": state["seen"], "affixGroupData": {int(tower): it for tower, it in state["modifiers"].items()},
                 "singleAffixTemplate": {DIFFUSION: [], CONTAINMENT: []}, "teamAffixTemplate": {DIFFUSION: [], CONTAINMENT: []},
                 "plaqueLevel": 0, "plaqueMaxLevel": 0}
        return {"RealmStrike_" + name: value for name, value in found.items()}

    def tell(self, **props):
        self.session.set_props(self.session.avatar_id, {"RealmStrike_" + name: value for name, value in props.items()})

    def seen(self):
        self.state()["seen"] = True
        gate.DB.save()
        self.tell(seasonPosterFlag=True, periodPosterFlag=True)

    # ---- the rewards ----
    def claim_first(self, tower, levels):
        """The first rewards of stages."""
        it, found = self.state()["towers"][str(tower)], []
        for level in dict.fromkeys(levels):
            if 0 < level <= it["passed"] and level not in it["first"]:
                it["first"].append(level)
                found.append(stage(tower, level).get("firstReward"))
        if found:
            gate.DB.save()
            self.session.set_attr(self.session.avatar_id, ["RealmStrike_realmLevelData", tower], self.levels()[tower], gate.PROP_AMAP)
            self.session.rewards.give(*filter(None, found))

    def claim_stars(self, wishes):
        state, rows, found = self.state(), combat.table("RealmStrikeStarRewardData").get(str(period()), {}), []
        for number in dict.fromkeys(wishes):
            if number <= self.stars() and str(number) in rows and number not in state["paid"]:
                state["paid"].append(number)
                self.session.list_append(self.session.avatar_id, "RealmStrike_starRewardData", number)
                found.append(rows[str(number)]["rewardID"])
        if found:
            gate.DB.save()
            self.session.rewards.give(*found)

    # ---- the modifiers ----
    def choose(self, tower, kind, modifiers):
        """He takes modifiers for his runs."""
        chosen = self.state()["modifiers"].get(str(tower), {})
        if kind in chosen:
            chosen[kind] = list(modifiers)[:SLOTS[kind]]
            gate.DB.save()
            self.session.set_attr(self.session.avatar_id, ["RealmStrike_affixGroupData", tower], chosen, gate.PROP_AMAP)

    def preset(self, gear):
        """He has voted for one of the two presets, before a match."""
        if gear in GEARS:
            group, (hard, own) = combat.table("RealmStrikeAffixGroupData").get(str(conf(self.wish[0]).get("modifierGroup")), {}), GEARS[gear]
            self.with_ = {"challengeAffixs": group[hard][0], "decAffixs": group[hard][1], "incAffixs": group[own]}

    # ---- a run ----
    def wishes(self):
        """What the window before a run shows of him as the leader of the fireteam."""
        return {"is_leader": True, "realmLevel": self.wish[1], "realmAffixGroup": self.with_}

    def modifiers(self, kind):
        """Those that count at his stage."""
        most = {"challengeAffixs": "challengeAffixNum", "decAffixs": "decAffixNum", "incAffixs": "incAffixNum"}[kind]
        return [modifier for modifier in self.with_.get(kind, [])[:stage(*self.wish).get(most, 0)] if modifier]

    def run(self):
        """The properties of the entity that has the state of a run."""
        me = self.session.avatar_id.decode()
        return {"realmLevel": {me: self.wish[1]}, "nodeScore": 0, "realmChallengeAffixs": self.modifiers("challengeAffixs"),
                "realmDecAffixs": self.modifiers("decAffixs"), "realmIncAffixs": {me: self.modifiers("incAffixs")}}

    def begin(self):
        """The clock starts, and the score is on the screen."""
        self.score, self.sent = 0, 0.0
        self.session.entity_call("Dungeon.SetGameTime", self.session.strikes.started, eid=self.session.avatar_id)

    def whole(self):
        """What the run is worth."""
        table = combat.table("PrestigeModifierData")
        more = sum(table.get(str(one), {}).get("scoreRatio", 0) for kind in ("challengeAffixs", "decAffixs") for one in self.modifiers(kind))
        return int(conf(self.wish[0])["PreTotalScore"] * stage(*self.wish)["levelScoreRatio"] * max(1, more))

    def count(self, over=False):
        """The score now. over: the boss is dead, that is all of it."""
        strikes = self.session.strikes
        enemies = sum(len(step["enemies"]) for step in self.session.story if "enemies" in step)
        done = 1.0 if over else min(1.0, strikes.kills / max(1, enemies))
        return max(0, int(self.whole() * done - penalty(self.wish[0], time.time() - strikes.started)))

    def tick(self, now):
        if self.session.strikes.started and now > self.sent + 1:
            score, self.sent = self.count(), now
            if score != self.score:
                self.score = score
                self.session.set_props(self.session.strikes.data, {"nodeScore": score})

    def harder(self):
        """How much more health the enemies have, and how much harder they hit."""
        if not self.session.strikes.cordon:
            return 1.0, 1.0
        found = [HARDER[modifier] for kind in ("challengeAffixs", "decAffixs") for modifier in self.modifiers(kind) if modifier in HARDER]
        longer = LONGER in self.modifiers("challengeAffixs") and time.time() - self.session.strikes.started
        return math.prod(health for health, _ in found), math.prod(hits for _, hits in found) * (1 + min(1.0, longer // 60 / 10))

    def won(self):
        """The boss is dead. Returns whether the score is enough."""
        (tower, level), role, score = self.wish, self.session.characters.role, self.count(over=True)
        self.score, self.sent = score, math.inf
        self.session.set_props(self.session.strikes.data, {"nodeScore": score})
        grade = "CBAS"[sum(score >= needed for needed in grades(tower, level))]
        self.facts = {"realmStrikeLevel": level, "realmStrikeScoreLevel": grade}
        far, it = combat.table("RealmStrikePassUnlockData").get(grade, {}), self.state()["towers"][str(tower)]
        self.session.log(f"operation cordon: tower {tower}, stage {level}, score {score}: {grade}")
        first, before = level > it["passed"], it["open"]
        if grade != "C":
            best = it.setdefault("best", {})
            if str(level) not in best or score > best[str(level)]["score"]:
                best[str(level)] = {"score": score, "role": role}
            it["passed"], it["open"] = max(it["passed"], level), max(it["open"], min(last(tower), level + 1 + far.get("normal", 0)))
            it["roles"][role] = max(it["roles"].get(role, 0), level)
            if far.get("starRecord"):
                it["stars"][role] = max(it["stars"].get(role, 0), level)
            gate.DB.save()
        self.tell(isFirstPass=first and grade != "C", addLevel=it["open"] - before, maxStarNum=self.stars())
        self.session.set_attr(self.session.avatar_id, ["RealmStrike_realmLevelData", tower], self.levels()[tower], gate.PROP_AMAP)
        return grade != "C"


class Handlers:
    """The client's calls about Operation Cordon, for GateSession."""
    def cs_Gameplay__RealmStrikeSetGamePlay(self, eid, tower, level, gameplay, matching, *rest):
        """START MATCHING, or LAUNCH with his own modifiers. Who does not vote gets the preset S; that is ours."""
        if level <= self.cordon.state()["towers"].get(str(tower), {}).get("open", 0):
            self.cordon.wish, self.cordon.with_ = (tower, level), self.cordon.state()["modifiers"][str(tower)]
            if matching:
                self.cordon.preset(1)
            self.strikes.match(gameplay, matching)

    def cs_RealmStrike__AfterShowPoster(self, eid, *rest):
        self.cordon.seen()

    def cs_RealmStrike__ReceiveFirstReward(self, eid, tower, levels, *rest):
        self.cordon.claim_first(tower, levels)

    def cs_RealmStrike__ReceiveStarReward(self, eid, wishes, *rest):
        self.cordon.claim_stars(wishes)

    def cs_RealmStrike__SetAffix(self, eid, tower, kind, modifiers, *rest):
        self.cordon.choose(tower, kind, modifiers)
