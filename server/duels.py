"""Shadowshaper Duels, the card game of Haven, against one of the characters (docs/duels.md): the way in and out, the decks, the level and the
rewards. The rules are in cards.py. The order of the messages and their times follow a recording of one duel."""
import collections
import functools
import random
import time

import cards
import combat
import gate
import rewards
import strikes

GAMEPLAY = 8000101  # ActivityRuleData: against a character
AGAINST_NPC = 2  # UConst.DestinyCardGameType PVE
WIN, LOSE, DRAW = 1, 2, 3  # UConst.DestinyCardResult
ENDED = 15  # UConst.ActivityStateEnum, after the last card
HIGH, NORMAL = "Card_Reward_Daily_High", "Card_Reward_Daily_Normal"  # three better rewards a day, then seven others (RewardControlData)
XP = 1400005  # the item; its class is destinyCardExp
FAR, LESS = 2, 0.5  # a character so many levels below the player gives only that much XP (DestinyCardConstData.NPC_EXP_DECAY_...)
LEFT = 1  # UConst.DestinyCardConst.LEAVE_GAME_PLAYER_OP
SETTING = 0.3  # seconds until the table is there, and the longest that we wait for the client: it says when it has shown what we sent
PATIENCE = {"opening": 12.0, "start": 10.0, "fight": 12.0, "end": 12.0}  # a little more than UConst.DestinyCardRound.NextStateTimeOut
TURN = 70.0  # seconds that the player has (the same table)
PAUSE = 1.0  # between two cards of a character
EMBLEM = "emblem_47012"  # the picture next to the player's name; his own is not here yet
STARTER = "Starting Deck"
# The first duel with Wu Ming is a lesson: the client says what to do (GuideInfo 332 to 346), both play fixed cards, and these come in a fixed
# order (DestinyCardConstData.NEWBIE_...). For each round what he does, then the player: a guide, a card with its row and place, or both. He
# plays by himself, the player when the guide is there. A guide with True is about the target of the card before
TEACHER, LESSON = "hn10_1", 4  # UConst.DestinyCardGameType NEWBIE
STEPS = (((332, (10140, 0, 0), 333), (334, 335, (336, 10141), 337)),
         (((10141, 0, 1),), ((338, 10142), (339, True), 340)),
         (((10151, 0, 2),), (341, (342, 10127), (343, True))),
         (((10126, 0, 0),), ((344, 10126),)),
         (((10119, 0, 3),), ((345, 10128),)),
         (((10110, 1, 0),), ((346, 10129),)))
FIRST = (10140, 10141, 10151, 10126, 10119, 10110), (10110, 10123, 10119, 10141, 10140, 10142, 10127, 10126, 10128, 10129)
LAST_GUIDE = 346  # a quest waits for it (steps.Guide)
READING = 20.0  # seconds for a guide that wants nothing (GuideInfo.svrTimeOut)


def table(name):
    return combat.table("DestinyCard" + name)


@functools.lru_cache(None)
def starting():
    """The cards that everybody has: the only deck of DestinyCardGroupData with initDeck. Without that table, those with initCard, and one twice."""
    for deck in table("GroupData").values():
        if deck.get("initDeck"):
            return deck["cardGroup"]
    first = sorted(int(card) for card, row in table("Data").items() if row.get("initCard"))
    return first + first[-1:]


def stacked(first):
    """The deck that everybody has, with these cards on top."""
    rest = collections.Counter(starting()) - collections.Counter(first)
    return [*first, *rest.elements()]


def deck_of(number):
    """The deck of a character. It is in a table that the client only loads when one looks at it (LINEUP)."""
    return table("GroupData").get(str(number), {}).get("cardGroup") or starting()


class Duels:
    """The duels of a session's player. Saved in avatar["duels"]: his level, his decks, whom he has beaten."""
    def __init__(self, session):
        self.session = session
        self.people = {}  # entity id -> (prefabID, mapDataID) of the characters who are here
        self.game = self.what = None  # cards.Table; what comes next
        self.index = self.shown = 0  # of the last effects that we sent, and that the client has shown
        self.when = self.latest = 0.0  # not before, and at the latest
        self.id, self.foe, self.against, self.first = "", "", (None, 0), ""
        self.lesson, self.steps, self.guide = False, None, 0  # what is left of the lesson in this turn; the guide that the player reads

    @property
    def saved(self):
        saved = self.session.avatar.setdefault("duels", {})
        if not saved:
            saved.update(level=1, xp=0, using=1, decks={"1": self.deck(1, STARTER, list(starting()))}, won=[], claimed=[], seen=[])
        return saved

    @property
    def learned(self):
        """He has won the first duel with Wu Ming, the lesson."""
        return TEACHER in self.saved["won"]

    @staticmethod
    def deck(number, name, group, cover=0):
        return {"deckID": number, "deckName": name, "deckCover": cover, "deckBack": 0, "cardGroup": group, "lastEditTime": time.time()}

    def owned(self):
        """The cards he has: {number: he has not looked at it yet}"""
        won = [rewards.entry("ItemData", item).get("clsParam", {}).get("cardID") for item in self.session.avatar.get("wardrobe", {})]
        return {**{card: card not in self.saved["seen"] for card in won if card}, **dict.fromkeys(starting(), False)}

    def props(self):
        """From the login on."""
        saved = self.saved
        return {"DestinyCard_level": saved["level"], "DestinyCard_exp": saved["xp"], "DestinyCard_usingDeck": saved["using"],
                "DestinyCard_deckGroup": {int(number): deck for number, deck in saved["decks"].items()},
                "DestinyCard_cardData": {card: {"cardID": card, "new": new} for card, new in self.owned().items()},
                "DestinyCard_levelReward": dict.fromkeys(saved["claimed"], 1), "DestinyCard_npcRecord": dict.fromkeys(saved["won"], 1)}

    def call(self, name, *args):
        self.session.entity_call("DestinyCard." + name, *args, eid=self.session.avatar_id)

    # ---- the way to the table ----
    def meet(self, eid, npc, prefab):
        """This character is here."""
        self.people[eid] = npc["prefabID"], npc["mapDataID"] or prefab["Property"].get("mapDataID")

    def start(self, eid, difficulty):
        """The player challenges one of the characters."""
        prefab, place = self.people.get(eid, (None, None))
        row = table("NPCDiffData").get(place, {}).get(str(difficulty))
        mine = self.saved["decks"].get(str(self.saved["using"]), {}).get("cardGroup", [])
        beaten = difficulty == 1 or f"{place}_{difficulty - 1}" in self.saved["won"]
        if self.game or not row or not beaten or row["levelLimit"] > self.saved["level"] or len(mine) != cards.DECK:
            self.session.log(f"no duel with {place} ({difficulty}): {len(mine)} cards in the deck, level {self.saved['level']}")
            return
        me, foe = self.me, gate.base64.b64encode(gate.object_id()).decode()
        self.lesson = f"{place}_{difficulty}" == TEACHER and not self.learned
        begins = {1: True, 0: False}.get(row["playerFirst"], random.random() < 0.5)  # -1: a coin decides
        players = [me, foe] if begins else [foe, me]
        decks = {me: mine, foe: deck_of(row["deckID"])} if not self.lesson else {foe: stacked(FIRST[0]), me: stacked(FIRST[1])}
        self.game = cards.Table(table("Data"), players, decks, stacked=self.lesson)
        self.id, self.foe, self.against, self.first = gate.base64.b64encode(gate.object_id()).decode(), foe, (place, difficulty), players[0]
        self.eid, self.row, self.looks = eid, row, combat.table("BasePrefab/NpcPrefab").get(prefab, {})
        self.index = self.shown = 0
        self.session.strikes.state(GAMEPLAY, strikes.STARTING)
        self.go_to("table", SETTING)

    @property
    def me(self):
        return self.session.avatar_id.decode()

    def go_to(self, what, pause=0.0, patience=None):
        self.what, now = what, time.monotonic()
        self.when, self.latest = now + pause, now + (patience or pause)

    def sit_down(self, again=False):
        """The table as it is. again: the client has lost it."""
        game, session, deck = self.game, self.session, self.saved["decks"][str(self.saved["using"])]
        role = session.characters.role
        foe = {"name": self.row["npcName"], "icon": self.looks.get("npcHeadIcon", ""), "portrait": self.looks.get("npcPortrait", ""),
               "cardImg": self.looks.get("npcCardImg", ""), "level": self.row["levelLimit"], "npcMapID": self.against[0],
               "prefabID": self.looks.get("PrefabID", ""), "roleID": "", "deckInfo": {"deckCover": 0, "deckBack": 0, "deckFace": {}}}
        me = {"name": session.avatar.get("name", ""), "icon": EMBLEM + "_s", "cardImg": EMBLEM + "_l", "level": self.saved["level"],
              "portrait": combat.table("RoleData").get(role, {}).get("roleCardPortrait", ""), "npcMapID": "", "prefabID": "", "roleID": role,
              "deckInfo": {"deckCover": deck["deckCover"], "deckBack": deck["deckBack"], "deckFace": deck.get("deckFace", {})}}
        sides = {player: {"playerID": player, **who, "ownCard": [self.card(unit) for unit in game.hands[player]], "disCard": list(game.gone[player]),
                          "fightArea": [[self.card(unit) for unit in row] for row in game.rows[player]], "backCard": random.sample(
                              game.decks[player], len(game.decks[player])), "energy": game.energy[player], "specialEffect": {}}
                 for player, who in ((self.foe, foe), (self.me, me))}
        self.call("SyncGameData", {
            "finished": False, "roundstate": 0 if not game.turn else 2, "playEffectIndex": self.index, "playMode": 0,
            "gameType": LESSON if self.lesson else AGAINST_NPC, "fightCardID": game.uid, "combatDict": sides, "firstPlayer": self.first,
            "curRound": max(1, game.round), "roundOwner": game.turn,
            "roundStartTime": time.time() if again else 0.0, "roundFighting": again, "selectTargetData": {},
            "roundHistory": [{"playerID": player, "cardList": list(played)} for player, played in game.history] if again else []}, again)

    @staticmethod
    def card(unit):
        return {"casterID": unit.caster, "ownerID": unit.owner, "id": unit.uid, "cardID": unit.card, "curHP": unit.hp, "buffID": unit.buff,
                "isSuppress": int(unit.suppressed), "canBeSuppressed": 1, "dead": 0, "lastingState": int(unit.lasting), "shield": unit.shield,
                "lastingRounds": max(unit.rounds.values(), default=-1)}

    # ---- the turns ----
    def show(self):
        """What has happened on the table goes to the client, which says when it has shown it."""
        effects, self.game.out = self.game.out, []
        self.index += 1
        self.call("PlayEffect", self.index, effects)

    def seen(self, index):
        self.shown = max(self.shown, index)

    def tick(self, now):
        """Ten times a second."""
        if not self.game or now < self.when or self.shown < self.index and now < self.latest and self.what != "wait":
            return
        game, turn = self.game, self.game.turn
        if self.what == "table":
            self.session.strikes.state(GAMEPLAY, strikes.PLAYING)
            self.sit_down()
            self.show()
            self.go_to("start", patience=PATIENCE["opening"])
        elif self.what == "start":
            game.start(self.first if turn is None else game.other(turn))
            self.show()
            self.go_to("fight", patience=PATIENCE["start"])
        elif self.what == "fight":
            game.fight(turn)
            self.show()
            if self.lesson:
                self.steps = list(STEPS[game.round - 1][turn == self.me])
                self.go_to("lesson", patience=PATIENCE["fight"])
            elif turn == self.me:
                self.go_to("wait", TURN)
            else:
                self.go_to("play", patience=PATIENCE["fight"])
        elif self.what == "play":
            move = game.think(turn, self.against[1])
            if move:
                game.play(turn, *move)
                self.show()
                self.go_to("play", PAUSE, PATIENCE["fight"])
            else:
                self.end()
        elif self.what in ("lesson", "guide"):
            self.close_guide()
            self.teach()
        elif self.what == "wait":  # he has taken too long
            self.end()

    def teach(self):
        """The next step of the lesson."""
        game, mine = self.game, self.game.turn == self.me
        if not self.steps:
            if mine:
                self.go_to("wait", TURN)
            else:
                self.end()
            return
        step = self.steps.pop(0)
        if not mine and isinstance(step, tuple):
            card, x, y = step
            game.play(game.turn, next(unit.uid for unit in game.hands[game.turn] if unit.card == card), x, y)
            self.show()
            self.go_to("lesson", PAUSE, PATIENCE["fight"])
            return
        self.guide = step[0] if isinstance(step, tuple) else step
        self.session.set_props(self.session.avatar_id, {"Guide_tutor": self.guide})
        self.session.entity_call("Guide.TriggerGuide", self.guide, eid=self.session.avatar_id)
        if isinstance(step, tuple):
            self.go_to("wait", TURN)
        else:
            self.go_to("guide", READING)

    def guided(self, guide):
        """The player has read a guide, or done what it says."""
        if self.game and guide == self.guide:
            self.guide = 0
            self.session.set_props(self.session.avatar_id, {"Guide_tutor": 0})
            if self.what == "guide":
                self.go_to("lesson", patience=PATIENCE["fight"])

    def close_guide(self):
        """He has done what the guide wanted: a card, or the end of his turn. The client leaves that to us."""
        if self.guide:
            self.session.entity_call("Guide.OnGuideFinish", self.guide, eid=self.session.avatar_id)
            self.guided(self.guide)

    def end(self):
        """The turn is over, and perhaps the duel."""
        game = self.game
        if game.turn == self.me:
            self.call("OnRoundFightingChanged")
        game.end(game.turn)
        self.show()
        if game.over:
            self.result()
        else:
            self.go_to("start", patience=PATIENCE["end"])

    def use(self, uid, x, y, aim):
        """The player plays a card."""
        game = self.game
        if not game or self.what != "wait" or game.turn != self.me:
            self.call("UseCardFail", cards.FINISHED if not game else cards.NOT_YOURS, {})
            return
        wrong = game.play(self.me, uid, x, y, aim)
        if isinstance(wrong, int):
            self.call("UseCardFail", wrong, {})
        else:
            self.show()
            self.close_guide()
            if self.lesson and self.steps:
                self.go_to("lesson", patience=PATIENCE["fight"])

    def not_this_one(self):
        """He does not want to pick a target after all: the card goes back to his hand."""
        if self.game and self.what == "wait":
            self.game.tell("CancelSelectTarget", playerID=self.me)
            self.show()

    def enough(self):
        if self.game and self.game.turn == self.me and self.what in ("wait", "guide"):
            self.close_guide()
            self.end()

    # ---- the end ----
    def result(self, gives_up=False):
        game, session, place, difficulty = self.game, self.session, *self.against
        mine, his = game.score(self.me), game.score(self.foe)
        won = WIN if mine > his and not gives_up else LOSE if mine < his or gives_up else DRAW
        self.what, role = "over", combat.table("RoleData").get(session.characters.role, {})
        self.call("OnResult", {
            "gameID": self.id, "gameType": LESSON if self.lesson else AGAINST_NPC,
            "firstPlayerID": self.first, "surrenderPlayerID": self.me * gives_up, "playerData": {
                self.foe: {"result": {WIN: LOSE, LOSE: WIN}.get(won, DRAW), "score": his, "opponentID": self.me, "npcMapDataID": place,
                           "difficulty": difficulty, "level": self.row["levelLimit"], "name": self.row["npcName"],
                           "icon": self.looks.get("npcHeadIcon", ""), "portrait": self.looks.get("npcPortrait", ""),
                           "cardImg": self.looks.get("npcCardImg", "")},
                self.me: {"result": won, "score": mine, "opponentID": self.foe, "uid": int(session.avatar["roleid"]), "level": self.saved["level"],
                          "name": session.avatar.get("name", ""), "icon": EMBLEM + "_s", "portrait": role.get("roleCardPortrait", ""),
                          "cardImg": EMBLEM + "_l"}}})
        session.strikes.state(GAMEPLAY, ENDED)
        done = session.avatar.setdefault("finished", {})
        done[str(GAMEPLAY)] = done.get(str(GAMEPLAY), 0) + 1
        session.set_attr(session.avatar_id, ["Gameplay_finishGameplays", GAMEPLAY], done[str(GAMEPLAY)], gate.PROP_INT)
        if won == WIN:
            self.reward(f"{place}_{difficulty}")
            session.season.won(GAMEPLAY, float("inf"))
        session.season.happened("CardGamePlayFinished", gameType=LESSON if self.lesson else AGAINST_NPC, result=won)
        gate.DB.save()

    def reward(self, beaten):
        """What there is for a win: XP some times a day, and now and then a card, once from each character and difficulty."""
        saved, session, more = self.saved, self.session, {}
        base, level = table("LevelData").get(str(saved["level"]), {}).get("pveExp", 1), self.row["levelLimit"]
        if saved["level"] - level >= FAR and level < max(row["levelLimit"] for rows in table("NPCDiffData").values() for row in rows.values()):
            base *= LESS
        for name in (HIGH, NORMAL):
            if session.rewards.allowed(name):
                amount = sum(drop["dropWeight"] for drop in combat.table("RewardDetail").get(name, {}).values())
                more[name] = collections.Counter({(XP, None): int(amount * base)})
                break
        if beaten not in saved["won"]:
            saved["won"].append(beaten)
            session.set_attr(session.avatar_id, ["DestinyCard_npcRecord", beaten], 1)
        session.rewards.give(*(name for name, chance in self.row["rewardDict"].items() if random.random() < chance), **more)

    def stand_up(self, reason=LEFT):
        """He leaves the table, before the end too: then he has lost."""
        if self.game:
            self.game = self.what = None
            self.session.strikes.state(0, strikes.IDLE)
            self.call("CloseGameUI", self.id, reason)

    def again(self):
        eid, (_, difficulty) = self.eid, self.against
        self.game = self.what = None
        self.start(eid, difficulty)

    def leave(self):
        """The player travels."""
        self.people, self.game, self.what = {}, None, None

    # ---- his level ----
    def learn(self, number):
        saved, levels = self.saved, table("LevelData")
        saved["xp"] += number
        while str(saved["level"] + 1) in levels and saved["xp"] >= levels[str(saved["level"])]["exp"]:
            saved["xp"] -= levels[str(saved["level"])]["exp"]
            saved["level"] += 1
        self.session.set_props(self.session.avatar_id, {"DestinyCard_level": saved["level"], "DestinyCard_exp": saved["xp"]})

    def claim(self, level):
        """The reward of a level."""
        saved, row = self.saved, table("LevelData").get(str(level), {})
        if row.get("reward") and level <= saved["level"] and level not in saved["claimed"]:
            saved["claimed"].append(level)
            self.session.set_attr(self.session.avatar_id, ["DestinyCard_levelReward", level], 1)
            self.session.rewards.give(*row["reward"])

    # ---- the decks ----
    def most(self):
        """So many decks he may have at his level."""
        return max((row.get("groupNum") or 0 for level, row in table("LevelData").items() if int(level) <= self.saved["level"]), default=1)

    def change(self, number, **fields):
        """Something of a deck is different."""
        if deck := self.saved["decks"].get(str(number)):
            deck.update(fields, lastEditTime=time.time())
            for name in (*fields, "lastEditTime"):
                self.session.set_attr(self.session.avatar_id, ["DestinyCard_deckGroup", number, name], deck[name])
            gate.DB.save()

    def new_deck(self, number, wanted):
        decks = self.saved["decks"]
        if str(number) in decks or len(decks) >= self.most():
            return
        group = self.valid(wanted.get("cardGroup", [])) or self.suggested()
        decks[str(number)] = self.deck(number, str(wanted.get("deckName", ""))[:40], group, wanted.get("deckCover", 0))
        self.session.set_attr(self.session.avatar_id, ["DestinyCard_deckGroup", number], decks[str(number)])
        gate.DB.save()

    def suggested(self):
        """A new deck is not empty: the live server puts 15 cards into it. In the recording they were the better ones; how it chose is ours."""
        mine = [card for card in self.owned() for _ in range(2)]
        random.shuffle(mine)
        return self.valid(sorted(mine, key=lambda card: -table("Data").get(str(card), {}).get("quality", 0)), len(mine))[:cards.DECK]

    def valid(self, group, most=cards.SAVED):
        """Only cards that he has, and not more of them than one may have."""
        owned, kept, kinds = self.owned(), collections.Counter(), collections.Counter()
        for card in group[:most]:
            quality = table("Data").get(str(card), {}).get("quality")
            if card in owned and kept[card] < cards.ALIKE.get(quality, 2) and kinds[quality] < cards.RARE.get(quality, cards.SAVED):
                kept[card] += 1
                kinds[quality] += 1
        return list(kept.elements())

    def choose(self, number):
        if len(self.saved["decks"].get(str(number), {}).get("cardGroup", [])) == cards.DECK:
            self.saved["using"] = number
            self.session.set_props(self.session.avatar_id, {"DestinyCard_usingDeck": number})
            gate.DB.save()

    def drop(self, number):
        if str(number) in self.saved["decks"] and number != self.saved["using"]:
            del self.saved["decks"][str(number)]
            self.session.set_attr(self.session.avatar_id, ["DestinyCard_deckGroup", number], None)
            gate.DB.save()

    def look_at(self, card):
        """A card is not new any more."""
        if self.owned().get(card):
            self.saved["seen"].append(card)
            self.session.set_attr(self.session.avatar_id, ["DestinyCard_cardData", card, "new"], False)


class Handlers:
    """The client's calls about the duels, for GateSession."""
    def cs_NpcDestinyCard__StartCardGame(self, eid, difficulty, *rest):
        self.duels.start(eid, difficulty)

    def cs_DestinyCard__ClientPlayEffectEnd(self, eid, index, *rest):
        self.duels.seen(index)

    def cs_DestinyCard__UseCard(self, eid, place, uid, x, y, aim=None, *rest):
        self.duels.use(uid, x, y, aim)

    def cs_DestinyCard__CancelSelectTarget(self, eid, *rest):
        self.duels.not_this_one()

    def cs_DestinyCard__RequestRoundEnd(self, eid, *rest):
        self.duels.enough()

    def cs_DestinyCard__PlayerLeaveGame(self, eid, *rest):
        self.duels.stand_up()

    def cs_DestinyCard__PlayerSurrenderGame(self, eid, *rest):
        if self.duels.game and self.duels.what != "over":
            self.duels.result(True)

    def cs_DestinyCard__PlayerRestartGame(self, eid, *rest):
        if self.duels.game:
            self.duels.again()

    cs_DestinyCard__PlayAgain = cs_DestinyCard__PlayerRestartGame

    def cs_DestinyCard__GameReconnect(self, eid, *rest):
        if self.duels.game:
            self.duels.sit_down(True)

    def cs_DestinyCard__GetLevelReward(self, eid, level, *rest):
        self.duels.claim(level)

    def cs_DestinyCard__NewDeck(self, eid, number, wanted, *rest):
        self.duels.new_deck(number, wanted)

    def cs_DestinyCard__DelDeck(self, eid, number, *rest):
        self.duels.drop(number)

    def cs_DestinyCard__SetBattleDeck(self, eid, number, *rest):
        self.duels.choose(number)

    def cs_DestinyCard__EditDeckCard(self, eid, number, group, *rest):
        self.duels.change(number, cardGroup=self.duels.valid(group))

    def cs_DestinyCard__EditDeckName(self, eid, number, name, *rest):
        self.duels.change(number, deckName=str(name)[:40])

    def cs_DestinyCard__EditDeckCover(self, eid, number, card, *rest):
        self.duels.change(number, deckCover=card)

    def cs_DestinyCard__EditDeckBack(self, eid, number, back, *rest):
        self.duels.change(number, deckBack=back)

    def cs_DestinyCard__EditDeckFace(self, eid, number, card, face, *rest):
        faces = self.duels.saved["decks"].get(str(number), {}).get("deckFace", {})
        self.duels.change(number, deckFace={**faces, card: face})

    def cs_DestinyCard__CancelCardNewState(self, eid, card, *rest):
        self.duels.look_at(card)
