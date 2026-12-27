"""Iron Commander: three characters go on an operation without the player, and he collects what they have got two hours later (docs/commander.md).

Table of the client: DeployActionData (the operations: what a team should have, the key that it costs, minutes, how much more or less there is).
The team of an operation counts for one, and for one more each if all three together, and if each of them, have the Power that is asked for."""
import time

import combat
import gate
import highs
import rewards

TIMES = 3  # how often a character can go in a day: ConstData.MAX_DEPLOY_ENERGY_NUM
TEAM = 3


def operation(gameplay):
    return combat.table("DeployActionData").get(str(gameplay))


def done(session, gameplay):
    """Whether he has cleared the activity himself, one of a group is enough (GameplayUtil.IsGampelayHadFinished)."""
    rules = combat.table("ActivityRuleData").get(str(gameplay), {})
    some = highs.members(rules) or [gameplay]
    return any(session.avatar.get("finished", {}).get(str(one)) for one in some)


def asked(session, gameplay, by_level, by_stage):
    """A Power that an operation asks for (GameplayUtil._GetDeployNeedScore): by his team level, or by the stage of the season."""
    data, found = operation(gameplay), float("inf")
    for level, power in data.get(by_level, []):
        if level <= session.avatar.get("teamLevel", 1):
            found = power
    season = session.season.state()
    for stage, power in sorted(data.get(by_stage, {}).items(), key=lambda one: int(one[0])):
        if season["level"] > 0 and season["stage"] >= int(stage):
            found = power
    return found


def shown(team):
    """For the client."""
    return {"gameplayID": team["gameplay"], "members": team["members"], "startTime": team["start"], "finishTime": team["end"]}


class Commander:
    """That of a session's player. Saved in avatar["deploy"]: the teams that are away ("teams"), and how often each character has gone today."""
    def __init__(self, session):
        self.session = session

    def state(self):
        state = self.session.avatar.setdefault("deploy", {"teams": [], "day": 0, "gone": {}})
        if state["day"] != rewards.today():
            state.update(day=rewards.today(), gone={})
        return state

    def props(self):
        """For the login."""
        return {"Deploy_curDeployData": self.teams(), "Deploy_roleDeployCount": dict(self.state()["gone"]), "Deploy_maxEnergyNum": TIMES}

    def teams(self):
        return [shown(team) for team in self.state()["teams"]]

    def tell(self, new=None, gone=()):
        """What has changed: a new team, and those that are not away any more. The list on the page only looks again after such a change."""
        gate.DB.save()
        self.session.set_props(self.session.avatar_id, {"Deploy_roleDeployCount": dict(self.state()["gone"])})
        for number in sorted(gone, reverse=True):
            self.session.list_pop(self.session.avatar_id, "Deploy_curDeployData", number)
        if new:
            self.session.list_append(self.session.avatar_id, "Deploy_curDeployData", shown(new))

    def share(self, gameplay, roles):
        """How much of the usual reward they bring."""
        power, data = [self.session.relics.power(role) for role in roles], operation(gameplay)
        met = 1 + (sum(power) >= asked(self.session, gameplay, "sortTotalScore", "seasonTotalScoreDict")) + (
            min(power) >= asked(self.session, gameplay, "sortRoleScore", "seasonRoleScoreDict"))
        return {1: data["wastageFactor"], 2: 1.0, 3: data["overageFactor"]}[met]

    def start(self, gameplay, roles):
        """He sends a team."""
        session, state, data = self.session, self.state(), operation(gameplay)
        away = {role for team in state["teams"] for role in team["members"].split("_")}
        if (not data or session.avatar.get("teamLevel", 1) < data["unlockTeamLevel"] or not done(session, gameplay) or len(set(roles)) != TEAM
                or any(role not in session.relics.levels or role in away or state["gone"].get(role, 0) >= TIMES for role in roles)
                or not session.rewards.pay(data["deployKeyItem"], 1)):
            session.log(f"iron commander: {gameplay} with {roles} is not possible")
            return
        now = time.time()
        for role in roles:
            state["gone"][role] = state["gone"].get(role, 0) + 1
        team = {"gameplay": int(gameplay), "members": "_".join(roles), "start": now, "end": now + 60 * data["totalTime"],
                "share": self.share(gameplay, roles)}
        state["teams"].append(team)
        session.log(f"iron commander: {roles} go to {gameplay}")
        session.rewards.tell()
        self.tell(team)

    def finish(self, *numbers):
        """He takes what these teams have brought."""
        state, now = self.state(), time.time()
        back = {number for number in numbers if 0 <= number < len(state["teams"]) and state["teams"][number]["end"] <= now}
        for number in sorted(back, reverse=True):
            team = state["teams"][number]
            final = operation(team["gameplay"])["finalGameplayID"]
            ways = combat.table("GameplayRewardData").get(str(final), {}).get("Normal", {})
            wishes = self.session.avatar.get("wishes", {})
            wish = wishes.get(str(team["gameplay"])) or wishes.get(highs.playlist(final))
            better = self.session.highs.better(final, ways, wish or "choose1")
            way = better or ways.get(wish) or ways.get("default") or ways.get("choose1") or {}
            # what an activity costs is worth the same, no matter how strong they are
            energy = rewards.ENERGY + str(rewards.cost(final))
            more = rewards.roll(energy, self.session.rewards.rank)
            # give() saves the avatar. Keep unpaid teams and save this team's allowance with its loot.
            state["teams"].pop(number)
            if better:
                self.session.highs.spend(final, better["count"])
            self.session.rewards.give(way.get("rewardID"), times=team["share"], **{energy: more})
            if better:
                self.session.highs.tell()
        self.tell(gone=back)

    def end(self, number):
        """He calls a team back: it brings nothing, but its key and the strength of the characters are his again, as the client says."""
        state = self.state()
        if 0 <= number < len(state["teams"]):
            team = state["teams"].pop(number)
            for role in team["members"].split("_"):
                state["gone"][role] = max(0, state["gone"].get(role, 0) - 1)
            self.session.rewards.give(Deploy={(operation(team["gameplay"])["deployKeyItem"], None): 1}, show=False)
            self.tell(gone=[number])


class Handlers:
    """The client's calls about Iron Commander, for GateSession."""
    def cs_Deploy__StartDeploy(self, eid, gameplay, roles, *rest):
        self.commander.start(gameplay, roles.split("_") if isinstance(roles, str) else list(roles))

    def cs_Deploy__FinishDeploy(self, eid, number, *rest):
        self.commander.finish(number)

    def cs_Deploy__FinishAllDeploy(self, eid, *rest):
        self.commander.finish(*range(len(self.commander.state()["teams"])))

    def cs_Deploy__EndDeploy(self, eid, number, *rest):
        self.commander.end(number)
