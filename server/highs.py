"""What an activity gives: the better reward that some have a few times a week, or a day (docs/strikes.md), and what the player wishes for in
Morgran's Prey (docs/prey.md).

Tables of the client: ActivityTierData (highRewardId of a kind of activity), GameRewardControlData (how often, by reward level, and for how
long), and GameplayRewardData (weekly: the reward, and how much of the number it takes). The rules are GameplayUtil._GetGameplayNormalRewardImp,
and GetAzrimsPreyReward for the wishes."""
import bounties
import combat
import gate
import rewards

PERIODS = {1: rewards.today, 2: bounties.week}  # UConst.HighRewardType


def control(gameplay):
    """Which number an activity shares with others of its kind."""
    kind = combat.table("ActivityRuleData").get(str(gameplay), {}).get("gameplayType")
    return combat.table("ActivityTierData").get(str(kind), {}).get("highRewardId")


def members(rule):
    """Fixed and rotating activities, as used by Commander and strikes."""
    return rule.get("gamePlayList") or rule.get("gamePlayListRotate") or ()


def playlist(gameplay):
    """The activity that stands for any one of some, this one among them."""
    rules = combat.table("ActivityRuleData")
    for field in ("gamePlayList", "gamePlayListRotate"):
        for name, rule in rules.items():
            if int(gameplay) in (rule.get(field) or ()):
                return name
    return str(gameplay)


class Highs:
    """That of a session's player. Saved in avatar["highs"]: {control: [how many he has had, in which week or day]}, and avatar["wishes"]:
    {playlist: wish}."""
    def __init__(self, session):
        self.session = session

    def left(self, number):
        data = combat.table("GameRewardControlData").get(str(number), {})
        if data.get("period") not in PERIODS:
            return 0
        most = [count for rank, count in sorted((int(k), n) for k, n in data.get("periodCountDict", {}).items()) if rank <= self.session.rewards.rank]
        had, when = self.session.avatar.get("highs", {}).get(str(number), (0, 0))
        return max(0, (most or [0])[-1] - had * (when == PERIODS[data["period"]]()))

    def all(self):
        """Gameplay_highRewardDict: how many there still are."""
        return {int(number): self.left(number) for number in combat.table("GameRewardControlData") if self.left(number)}

    def tell(self):
        self.session.set_props(self.session.avatar_id, {"Gameplay_highRewardDict": self.all()})

    def way(self, gameplay):
        """What an activity gives him now: its row in GameplayRewardData, and whether it is a better one."""
        ways = combat.table("GameplayRewardData").get(str(gameplay), {}).get("Normal", {})
        if "first_replace" in ways and not self.session.avatar.get("finished", {}).get(str(gameplay)):
            return ways["first_replace"], False
        wish = self.session.avatar.get("wishes", {}).get(playlist(gameplay), "choose1")
        better = self.better(gameplay, ways, wish)
        if better:
            return better, True
        return ways.get(wish) or ways.get("default", {}), False

    def better(self, gameplay, ways, wish):
        """The shared limited reward, independent of first clears and ordinary rewards."""
        left = self.left(control(gameplay))
        for key in ("weekly", "week_" + wish):
            if 0 < ways.get(key, {}).get("count", 0) <= left:
                return ways[key]

    def wish(self, gameplay, wish):
        """What he wants from Morgran's Prey: choose1 to choose3. Without a wish the client does not let him in. gameplay: a playlist."""
        rule = combat.table("ActivityRuleData").get(str(gameplay), {})
        if wish in ("choose1", "choose2", "choose3") and any(
                wish in combat.table("GameplayRewardData").get(str(one), {}).get("Normal", {}) for one in members(rule)):
            self.session.avatar.setdefault("wishes", {})[str(gameplay)] = wish
            gate.DB.save()
            self.session.set_attr(self.session.avatar_id, ["Gameplay_mutatorWish", int(gameplay)], wish)

    def spend(self, gameplay, count):
        """Update the allowance in memory so a payout can save both changes together."""
        number = control(gameplay)
        when = PERIODS[combat.table("GameRewardControlData")[str(number)]["period"]]()
        highs = self.session.avatar.setdefault("highs", {})
        had, before = highs.get(str(number), (0, 0))
        highs[str(number)] = [had * (before == when) + count, when]
        return number

    def take(self, gameplay):
        """He has got a better one."""
        number = self.spend(gameplay, self.way(gameplay)[0]["count"])
        gate.DB.save()
        self.tell()
        self.session.log(f"better reward of {gameplay}: {self.left(number)} left")
