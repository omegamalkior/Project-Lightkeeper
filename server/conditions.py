"""Conditions: what the client waits for before it lets the player do something, "Reach Team Lv. 21" (docs/upgrades.md).

UnlockConditionData says what each of them takes: one of several things (orLogic) or all of them. The client does not look
itself. It has a set of bits, ConditionListen.unlockCondData, and asks it (IsConditionUnlocked); the server sets them.
Like the targets of the Handbook, they are not counted when something happens, but read from what the player has done and owns.
Those that wait for something the server does not have yet (KINDS) are never met."""
import combat
import handbook

WORDS = {"id", "btIndex", "orLogic", "desc", "descSimple", "TEXT_TOKEN", "ALL_TEXT_TOKEN", "jumpID"}  # what it is called, and where to go for it
KINDS = {"teamLevel": lambda session, level: session.avatar.get("teamLevel", 1) >= level,
         "chapterLevel": lambda session, chapter: session.handbook.level() >= chapter,
         "targetID": lambda session, target: session.handbook.count(target) >= handbook.wanted(target).get("targetValue", 1),
         "taskInfo": lambda session, quests: all(handbook.step_done(session, quest, step) for quest, step in
                                                 (quests.items() if isinstance(quests, dict) else [(quests, None)])),
         "gameplayID": lambda session, plays: all(str(play) in session.avatar.get("finished", {}) for play in plays),
         "getRole": lambda session, role: role in session.relics.levels,
         "maxRoleScore": lambda session, power: any(session.relics.saved(role).get("maxScore", 0) >= power for role in session.relics.levels),
         "roleScore": lambda session, wanted: wanted[0] in session.relics.levels and session.relics.power(wanted[0]) >= wanted[1]}


def met(session, condition):
    found = [kind in KINDS and bool(KINDS[kind](session, wanted)) for kind, wanted in condition.items() if kind not in WORDS]
    return bool(found) and (any if condition.get("orLogic") else all)(found)


class Conditions:
    """Those of a session's player."""
    def __init__(self, session):
        self.session, self.waiting = session, None  # those that are not met, as far as the client knows: {number: condition}

    def unlocked(self, number):
        return self.waiting is not None and number not in self.waiting

    def arrive(self):
        """The player stands in a new place. After the login the client knows of nothing yet; the first mission has no use for it."""
        if self.waiting is None and not self.session.beginner:
            self.waiting = {int(number): data for number, data in combat.table("UnlockConditionData").items()}
            self.check()

    def check(self):
        """Something has changed that a condition may wait for. One that was met once stays met."""
        for number in [number for number, data in (self.waiting or {}).items() if met(self.session, data)]:
            del self.waiting[number]
            self.session.entity_call("ConditionListen.BitsetAutoSyncFunc", "unlockCondData", number, True, eid=self.session.avatar_id)
