"""The rules of Shadowshaper Duels, the card game of Haven (docs/duels.md). Nothing here knows of the network: a Table holds the cards of both
players, and what happens on it comes out as the list of effects that the client plays (Table.out).

The rules are in the client: how many rows, columns and rounds there are (UConst.DestinyCardConst), and what each card does (DestinyCardData,
effectList and the lists next to it). The order in which things happen is that of a recording, as far as it goes."""
import copy
import random

FRONT, BACK = 0, 1
ROWS, COLUMNS, ROUNDS, HAND, DECK = 2, 7, 6, 4, 15  # UConst.DestinyCardConst; a deck in DestinyCardGroupData has 15 cards
SAVED = 20  # so many may be in one that is saved, but one plays with 15 (DestinyCardConstData, as the next two)
ALIKE, RARE = {6: 1}, {6: 3, 5: 5}  # quality: so often the same card, otherwise twice; so many cards of this quality
MOST = 14  # EFFECT_MAX_COUNT_ONCE: more does not follow from one thing
CHOSEN = "choseOne", "choseLine", "choseOneLR", "choseOneFront", "choseOneBack"  # CLIENT_CHOSE_TYPE: the player picks the target
HELPS = "Heal", "IncreaseHP", "Summon", "DrawCard", "IncHeal", "IncFixedDamage", "BuffListener", "AuraEffect"  # DEFAULT_CAMP "self"
START, END, PLACED, DEALING, ENEMY_GAINS, HURTS, HURT, TAKING, TOSSED = 1, 2, 3, 6, 7, 10, 13, 16, 17  # effectStateList, by what the
PLAYED, GAINS, DIES, ALWAYS = 100, 101, 103, 105  # descriptions of the cards say
OTHERS, OWN, CASTER = 0, 1, 2  # DestinyCardPlayerEnum, effectTypeList: at whose turn, or at whose cards
LINE, COLUMN = 8, 9  # DestinyCardAffix Formation and Column
INSPIRED = 2  # DestinyCardBuffData "Cure": one Power more at the end of its owner's turn
SAME, OTHER_ROW, ANY = 2, 3, -1  # DestinyCardLine
FINISHED, NOT_YOURS, WRONG_STATE, NO_CARD, NO_ENERGY, FULL, WRONG_PLACE = 1, 2, 3, 5, 6, 7, 8  # DestinyCardErrCode


class Unit:
    """A card in a hand or on the table."""
    def __init__(self, uid, card, owner, hp):
        self.uid, self.card, self.owner, self.caster, self.hp = uid, card, owner, owner, hp
        self.x = self.buff = self.shield = self.aura = 0
        self.dead = self.suppressed = self.lasting = False
        self.times, self.rounds, self.had = {}, {}, {}  # by the number of the effect: how often and how long it still works; whom it had this turn


class Table:
    def __init__(self, data, players, decks, rng=random, stacked=False):
        """data: DestinyCardData. players: their two ids, the first one begins. decks: the cards of each. stacked: they come in this order."""
        self.data, self.players, self.rng = data, players, rng
        self.rows = {player: [[], []] for player in players}
        self.decks = {player: list(decks[player]) for player in players}
        self.hands, self.energy, self.heads = {player: [] for player in players}, dict.fromkeys(players, 0), dict.fromkeys(players, 0)
        self.round, self.turn, self.uid, self.out, self.follow, self.tosses, self.chosen, self.double = 0, None, 0, [], 0, {}, None, set()
        self.gone, self.history = {player: [] for player in players}, []  # the numbers of the cards that fell; what was played in each turn
        for player in players:
            if stacked:
                self.decks[player].reverse()
            else:
                rng.shuffle(self.decks[player])
        for player in players:
            for _ in range(HAND + (player == players[0])):  # the one who begins had five in a recording
                self.take(player)

    def __deepcopy__(self, memo):
        """For a player who tries out what a card would do: everything but the tables of the game."""
        twin = Table.__new__(Table)
        memo.update({id(self): twin, id(self.data): self.data, id(self.rng): self.rng})
        twin.__dict__.update({name: copy.deepcopy(value, memo) for name, value in self.__dict__.items()})
        return twin

    def entry(self, unit):
        return self.data[str(unit.card)]

    def other(self, player):
        return self.players[1 - self.players.index(player)]

    def units(self, player):
        return [unit for row in self.rows[player] for unit in row if not unit.dead]

    def everybody(self):
        first = self.turn or self.players[0]
        return self.units(first) + self.units(self.other(first))

    def row(self, unit):
        return self.rows[unit.owner][unit.x]

    def score(self, player):
        return sum(unit.hp for unit in self.units(player))

    def new(self, card, owner):
        self.uid += 1
        return Unit(self.uid, card, owner, self.data[str(card)]["initHP"])

    def take(self, player):
        unit = self.new(self.decks[player].pop(), player)
        self.hands[player].append(unit)
        return unit

    def tell(self, effect, units=(), source=None, **more):
        """An effect for the client. units: [(unit, what else belongs to it)]"""
        told = {"effectName": effect, **more}
        if units:
            told["toCardList"] = [{"cardUID": unit.uid, **rest} for unit, rest in units]
        if source:
            told["fromCardUID"] = source.uid
        self.out.append(told)

    # -- a turn

    def start(self, player):
        """The turn of a player begins: his energy is as much as the number of the round, and what waited for it happens."""
        self.turn, self.follow = player, 0
        self.round += player == self.players[0]
        self.energy[player] = self.round
        self.history.append((player, []))
        self.tell("GameStateChange", state=1, roundOwnerID=player)
        self.tell("EnergyChange", toPlayerList=[{"playerID": player, "energy": self.round, "reset": True}])
        for unit in self.everybody():
            unit.had.clear()
            if unit.caster == player:  # "for 2 turns": those of the opponent, which are between two of his own
                unit.rounds = {number: left - 1 for number, left in unit.rounds.items()}
        self.happens(START, player)
        self.settle()

    def draw(self, player, number=1):
        cards = [self.take(player) for _ in range(min(number, len(self.decks[player])))]
        if cards:
            self.tell("DrawCard", toPlayerList=[{"playerID": player, "cardList": [{"cardID": unit.card, "id": unit.uid} for unit in cards]}])

    def fight(self, player):
        """He draws a card, and may play."""
        self.follow = 0
        self.draw(player)
        self.tell("GameStateChange", state=2)

    def end(self, player):
        self.follow = 0
        self.tell("GameStateChange", state=3)
        self.happens(END, player)
        for unit in self.units(player):
            if unit.buff == INSPIRED and not unit.dead:
                self.heal([unit], 1, unit, buffID=INSPIRED)
        self.settle()

    @property
    def over(self):
        return self.round >= ROUNDS and self.turn == self.players[1]

    # -- a card is played

    def play(self, player, uid, x, y, aim=None):
        """Play a card from the hand. aim: {"cardUID"} or {"x", "camp"}, what the player has picked. Returns None, the number of what is wrong,
        or, if there is something to pick first, what the client needs for that."""
        index = next((i for i, unit in enumerate(self.hands[player]) if unit.uid == uid), None)
        if index is None:
            return NO_CARD
        unit, row = self.hands[player][index], self.rows[player][x] if x in (FRONT, BACK) else None
        if row is None or not 0 <= y <= COLUMNS:
            return WRONG_PLACE
        if len(row) >= COLUMNS:
            return FULL
        if self.entry(unit)["cost"] > self.energy[player]:
            return NO_ENERGY
        self.follow, unit.x = 0, x
        row.insert(min(y, len(row)), unit)  # what it can do depends on where it lies
        effects = list(self.effects(unit, PLAYED))
        limits = [effect["limit"] for effect in effects]
        coin = None
        if any("flipCoin" in limit for limit in limits) and all(self.fits(unit, {**limit, "flipCoin": 0}) for limit in limits):
            coin = self.tosses.get(uid) or self.tosses.setdefault(uid, self.toss(player))
        pick = next((effect for effect in effects if effect["args"].get("target") in CHOSEN and self.fits(unit, effect["limit"], coin)), None)
        choices = self.targets(unit, pick) if pick else []
        row.remove(unit)
        aim = self.picked(pick, player, choices, aim or {})
        if choices and not aim:
            self.tell("EnterSelectTarget", playerID=player, data={"index": index, "cardID": unit.card, "x": x, "y": y, "cardUID": uid,
                                                                 "coinResult": coin and list(coin)})
            return {"unit": unit, "effect": pick, "choices": choices}
        self.energy[player] -= self.entry(unit)["cost"]
        del self.hands[player][index]
        self.history[-1][1].append(unit.card)
        self.put(unit, player, x, y)
        self.tell("UseCard", [(unit, {**self.seat(unit), "index": index})])
        if coin:
            if not choices:  # else the client has shown it already, before he picked
                self.tell("FlipCoin", side=list(coin))
            self.tossed(player, coin)
        self.chosen = aim
        for effect in effects:
            if self.fits(unit, effect["limit"], coin):
                self.work(unit, effect)
        self.placed(unit, player)
        self.settle()
        return None

    def picked(self, effect, player, choices, aim):
        """What the player has picked, as a list of units; [] if that cannot be."""
        if effect and effect["args"]["target"] == "choseLine":
            owner = player if aim.get("camp") == "self" else self.other(player)
            return [unit for unit in choices if (unit.owner, unit.x) == (owner, aim.get("x"))]
        return [unit for unit in choices if unit.uid == aim.get("cardUID")]

    def put(self, unit, owner, x, y):
        unit.owner, unit.x = owner, x
        self.rows[owner][x].insert(y, unit)
        for effect in self.effects(unit):
            if effect["rounds"] > 0:
                unit.rounds[effect["number"]] = effect["rounds"]
            if effect["times"] > 0:
                unit.times[effect["number"]] = effect["times"]
        unit.lasting = self.lasts(unit)

    def seat(self, unit):
        """Where it lies, as the client wants it."""
        rounds = max(unit.rounds.values(), default=0)
        return {"playerID": unit.owner, "cardID": unit.card, "x": unit.x, "y": self.row(unit).index(unit),
                **({"lastingState": 1} if unit.lasting else {}), **({"lastingRounds": rounds} if unit.lasting and rounds else {})}

    def placed(self, unit, by):
        """Others wait for a card like this."""
        self.happens(PLACED, by, passive=unit)

    # -- what the cards can do

    def effects(self, unit, state=None):
        """Those of a card that still work: [{number, name, args, condition, enable, limit, rounds, times, type, state}]"""
        card = self.entry(unit)
        for number, name in enumerate(card.get("effectList") or ()):
            what = {short: card[f"effect{long}List"][number] for short, long in (
                ("args", "Args"), ("condition", "Condition"), ("enable", "EnableCondition"), ("limit", "Limit"), ("rounds", "Rounds"),
                ("times", "Times"), ("type", "Type"), ("state", "State"))}
            if state in (None, what["state"]):
                yield {"number": number, "name": name, **what}

    def active(self, unit, effect):
        """A lasting effect works: the card is not suppressed, lies where it has to, and is not used up."""
        return bool(not unit.dead and not unit.suppressed and unit.rounds.get(effect["number"], 1) > 0 and unit.times.get(effect["number"], 1) > 0 and
                    self.fits(unit, effect["limit"]) and self.fits(unit, effect["enable"]))

    def lasts(self, unit):
        return any(effect["state"] != PLAYED and self.active(unit, effect) for effect in self.effects(unit))

    def value(self, unit, raw):
        """"@damage" is one of the card's valParams."""
        return self.entry(unit)["valParams"].get(raw[1:], 0) if isinstance(raw, str) and raw.startswith("@") else raw

    def fits(self, unit, limit, coin=None):
        """effectLimitList and effectEnableConditionList."""
        for what, wanted in limit.items():
            if what == "posX":
                good = wanted in (ANY, unit.x)
            elif what == "flipCoin":
                good = not wanted or bool(coin and coin[-1])
            elif what == "checkFormation":
                good = self.line(unit) >= self.value(unit, wanted["checkCount"] if isinstance(wanted, dict) else wanted)
            elif what == "checkColumn":
                good = COLUMN in self.affixes(unit) and any(COLUMN in self.affixes(near) for near in self.behind(unit))
            elif what == "checkCount":
                camp = unit.owner if wanted["camp"] == "self" else self.other(unit.owner)
                good = sum(wanted["posX"] in (ANY, one.x) for one in self.units(camp)) >= wanted["count"]
            elif what == "checkAnyType":
                camp = unit.owner if wanted["camp"] == "self" else self.other(unit.owner)
                good = any(self.entry(one)["type"] == wanted["type"] for one in self.units(camp))
            else:
                good = False
            if not good:
                return False
        return True

    def affixes(self, unit):
        return self.entry(unit).get("logicAffixList") or ()

    def line(self, unit):
        """How many cards with the Line affix lie next to each other here (CardMainUINew.CheckCardFormation)."""
        row = self.row(unit)
        if LINE not in self.affixes(unit):
            return 0
        first = last = row.index(unit)
        while first and LINE in self.affixes(row[first - 1]):
            first -= 1
        while last < len(row) - 1 and LINE in self.affixes(row[last + 1]):
            last += 1
        return last - first + 1

    def behind(self, unit):
        """Those directly before or behind it in the other row. Both rows lie centred, so that can be one or two (CheckCardColumn)."""
        own, other = self.row(unit), self.rows[unit.owner][1 - unit.x]
        twice = 2 * own.index(unit) + len(other) - len(own)
        return [other[place] for place in {twice // 2, (twice + 1) // 2} if 0 <= place < len(other) and not other[place].dead]

    def beside(self, unit, left=True, right=True):
        row = self.row(unit)
        place = row.index(unit)
        near = ([row[place - 1]] if left and place else []) + ([row[place + 1]] if right and place < len(row) - 1 else [])
        return [one for one in near if not one.dead]

    def targets(self, unit, effect, event=None):
        """Whom an effect can have. For one that the player picks: those among whom he can pick."""
        args = effect["args"]
        camp = args.get("camp") or ("self" if effect["name"] in (*HELPS, "AddBuff", "AddShield") else "enemy")
        own, enemy = self.units(unit.owner), self.units(self.other(unit.owner))
        others = [one for one in own if one is not unit]
        picks = others + enemy if camp == "all" else others if camp == "self" else enemy
        kind = args.get("target")
        found = {
            "self": lambda: [unit], "L1": lambda: self.beside(unit, right=False), "R1": lambda: self.beside(unit, left=False),
            "L1R1": lambda: self.beside(unit), "sameLine": lambda: [one for one in self.row(unit) if one is not unit and not one.dead],
            "selfAll": lambda: [one for one in own if one is not unit or args.get("includeSelf")],
            "enemyAll": lambda: enemy, "selfRandom": lambda: own, "enemyRandom": lambda: enemy, "enemyRandomLR": lambda: enemy,
            "selfCardColumnNear": lambda: self.behind(unit), "selfEffectColumn": lambda: [unit, *self.behind(unit)],
            "eventTarget": lambda: [event], "eventPassiveParty": lambda: [event], "lastChose": lambda: (self.chosen or [])[:1],
            "choseOneFront": lambda: [one for one in picks if one.x == FRONT], "choseOneBack": lambda: [one for one in picks if one.x == BACK],
        }.get(kind, lambda: picks if kind in CHOSEN else [])()
        return [one for one in found if one and not one.dead and self.matches(one, args)]

    def matches(self, unit, args):
        card, wrong = self.entry(unit), object()
        return not (args.get("checkType", card["type"]) != card["type"] or unit.card not in args.get("checkCardID", [unit.card]) or
                    args.get("checkBuff", unit.buff) != unit.buff or args.get("checkNoBuff", wrong) == unit.buff or
                    "checkAffix" in args and args["checkAffix"] not in self.affixes(unit) or
                    "checkState" in args and unit.hp <= card["initHP"] or  # it has more Power than it began with
                    unit.hp < args.get("checkHPGreater", unit.hp) or unit.hp >= args.get("checkHPLess", unit.hp + 1))

    def number(self, unit, args, target=None):
        """How much an effect does."""
        raw = args.get("calValue", args.get("value", 0))
        own, enemy, more = self.units(unit.owner), self.units(self.other(unit.owner)), args.get("calArgs", {})
        row = self.row(target) if target else []
        left = row[row.index(target) - 1].hp if target and target in row and row.index(target) else 0
        amount = {
            "formationNum": lambda: self.line(unit), "maxHeal": lambda: max((one.hp - self.entry(one)["initHP"] for one in own), default=0),
            "fallenNum": lambda: sum(self.entry(one)["type"] == 2 for one in own), "enemyBackCardNum": lambda: sum(one.x == BACK for one in enemy),
            "enemyFrontCardNum": lambda: sum(one.x == FRONT for one in enemy), "targetHP": lambda: target.hp if target else 0,
            "targetLeftSideHP": lambda: left, "coinHeadsNum": lambda: self.heads[unit.owner],
            "calCardNum": lambda: sum(self.matches(one, more) for one in (own if more.get("camp") == "self" else enemy)),
            "randomRange": lambda: self.rng.randint(more["min"], more["max"]),
        }.get(raw, lambda: self.value(unit, raw))()
        return max(amount, 0 if raw != args.get("value") else amount) * args.get("ratio", 1)

    def work(self, unit, effect, event=None):
        """An effect does what it does."""
        name, args = effect["name"], effect["args"]
        if name == "Summon":
            return self.summon(unit, args)
        if name == "DrawCard":
            return self.draw(unit.owner, args["num"])
        found = self.targets(unit, effect, event)
        kind = args.get("target") or ""
        if kind in CHOSEN:
            found = [one for one in self.chosen or [] if one in found]
        if "Random" in kind:
            if args.get("roundTargetOnce"):
                found = [one for one in found if not unit.had.get((effect["number"], one.uid))]
            found = self.rng.sample(found, min(len(found), args.get("targetCount", 1) if name != "AttackRepeatByDamage" else len(found)))
            for one in found if args.get("roundTargetOnce") else ():
                unit.had[effect["number"], one.uid] = 1
        if kind.endswith("LR"):
            found = [near for one in found for near in (*self.beside(one, right=False), one, *self.beside(one, left=False))]
        if not found and name != "AttackRepeatByDamage":
            return None
        if name == "Attack":
            hurt = self.attack(unit, [(one, self.number(unit, args, one)) for one in found])
            if args.get("lifeSteal") and hurt and not unit.dead:
                self.heal([unit], hurt, unit)
        elif name == "AttackRepeatByDamage":
            self.scatter(unit, found, self.number(unit, args))
        elif name == "Heal":
            self.heal(found, self.number(unit, args, found[0]), unit)
        elif name == "IncreaseHP":
            self.grow([(one, self.number(unit, args, one)) for one in found], unit)
        elif name == "Eliminate":
            self.destroy(unit, found)
        elif name == "Suppress":
            self.suppress(unit, found)
        elif name == "AddBuff":
            for one in found:
                one.buff = args["buffID"]
            self.tell(name, [(one, {"buffID": one.buff}) for one in found], unit)
        elif name == "AddShield":
            for one in found:
                one.shield = 1
            self.tell("ChangeShield", [(one, {"value": 1}) for one in found], unit)
        elif name == "ChangeCamp":
            for one in found:
                self.move(unit, one, args["changeCampArgs"])
        return None

    # -- what happens then

    def happens(self, state, by, passive=None, active=None):
        """Something that lasting effects wait for. by: the player whose turn, card or coin it is. passive, active: whom it happened to, and
        who did it."""
        for unit in self.everybody():
            for effect in self.effects(unit, state):
                mine = unit.caster if effect["type"] == CASTER else unit.owner
                if (mine == by) == (effect["type"] != OTHERS) and self.follow < MOST and self.active(unit, effect) and self.when(
                        unit, effect, passive, active):
                    self.follow += 1
                    self.work(unit, effect, passive)

    def when(self, unit, effect, passive=None, active=None):
        """effectConditionList"""
        parties, condition = {"passiveParty": passive, "activeParty": active, "self": unit}, effect["condition"]
        for what, wanted in condition.items():
            one = parties.get(wanted.get("target")) if isinstance(wanted, dict) else passive
            if what == "flipCoin":
                good = self.flip(unit.owner)
            elif one is None:
                good = False
            elif what == "ignoreSelf":
                good = one is not unit
            elif what == "posX":
                good = one.x == (unit.x if wanted == SAME else wanted) and (wanted != SAME or one.owner == unit.owner)
            elif what == "checkType":
                good = self.entry(one)["type"] == wanted["type"]
            elif what == "checkAffix":
                good = wanted["affix"] in self.affixes(one)
            elif what == "checkNearSelf":
                good = one in self.beside(unit)
            elif what == "checkColumnNearSelf":
                good = one in self.behind(unit)
            else:
                good = what == "checkRoundTriggerCount"
            if not good:
                return False
        if limit := condition.get("checkRoundTriggerCount"):  # last: it counts
            key = effect["number"], parties[limit["target"]].uid
            unit.had[key] = unit.had.get(key, 0) + 1
            return unit.had[key] <= limit["count"]
        return True

    def once(self, player, name):
        """The next damage or bonus is doubled ("IncDamage", "IncHeal"): used up now."""
        for unit in self.units(player):
            for effect in self.effects(unit):
                if effect["name"] == name and self.active(unit, effect):
                    unit.times[effect["number"]] -= 1
                    self.signs()
                    return 2
        return 1

    def fixed(self, state, active, passive):
        """So much more damage, or less, by lasting effects of the active party (DEALING) or the passive one (TAKING)."""
        side = active.owner if state == DEALING else passive.owner
        return sum(self.number(unit, effect["args"]) for unit in self.units(side) for effect in self.effects(unit, state)
                   if effect["name"] == "IncFixedDamage" and self.active(unit, effect) and self.when(unit, effect, passive, active))

    def attack(self, unit, blows):
        """blows: [(target, how much)]. Returns how much they took away."""
        blows, told = [(one, value) for one, value in blows if value > 0], []
        if not blows:
            return 0
        times = self.once(unit.owner, "IncDamage")
        for one, value in blows:
            value = max(0, (value + self.fixed(DEALING, unit, one)) * times + self.fixed(TAKING, unit, one))
            if one.shield and value:
                one.shield, value, blocked = 0, 0, {"shield": -1}
            else:
                blocked = {}
            one.hp -= value
            told.append((one, {"value": -value, **blocked}))
        self.tell("Attack", told, unit)
        for one, rest in told:
            if rest["value"] and one.hp > 0:
                self.happens(HURT, one.owner, passive=one, active=unit)
        if any(rest["value"] for _, rest in told):
            self.happens(HURTS, unit.owner, passive=told[0][0], active=unit)
        return -sum(rest["value"] for _, rest in told)

    def scatter(self, unit, found, amount):
        """So many points of damage, each on somebody at random."""
        blows = {}
        for _ in range(amount):
            left = [one for one in found if one.hp > blows.get(one, 0)]
            if not left:
                break
            one = self.rng.choice(left)
            blows[one] = blows.get(one, 0) + 1
        self.attack(unit, list(blows.items()))

    def heal(self, found, amount, unit, **more):
        """More Power. Others wait for that, and it can be doubled."""
        if amount <= 0 or not found:
            return
        amount *= self.once(unit.owner, "IncHeal")
        self.grow([(one, amount) for one in found], unit, "Heal", **more)
        for one in found:
            self.happens_to(one)

    def happens_to(self, one):
        """One has got more Power: that is for himself, and for those of the enemy who wait for it."""
        for effect in self.effects(one, GAINS):
            if self.active(one, effect) and self.follow < MOST:
                self.follow += 1
                self.work(one, effect, one)
        self.happens(ENEMY_GAINS, one.owner, passive=one)

    def grow(self, amounts, unit, name="IncreaseHP", **more):
        amounts = [(one, amount) for one, amount in amounts if amount]
        for one, amount in amounts:
            one.hp += amount
        if amounts:
            self.tell(name, [(one, {"value": amount, **more}) for one, amount in amounts], unit, **more)

    def destroy(self, unit, found):
        for one in found:
            blocked = one.shield and one is not unit
            one.shield, one.hp = 0, one.hp if blocked else 0
            self.tell("Eliminate", [(one, {"shield": -1} if blocked else {})], unit)

    def suppress(self, unit, found):
        """It loses what it has more than it began with, its buff and its lasting effects."""
        told = []
        for one in found:
            if one.shield or self.guarded(one):
                told.append((one, {"shield": -1} if one.shield else {"protect": 1}))
                one.shield = 0
                continue
            less = min(0, self.entry(one)["initHP"] - one.hp)
            one.hp, one.buff, one.aura, one.suppressed = one.hp + less, 0, 0, True
            told.append((one, {"value": less, "buffID": 0}))
        self.tell("Suppress", told, unit)

    def guarded(self, one):
        return any(effect["name"] == "AuraEffectSetCanBeSuppressed" and self.active(unit, effect) and one in self.targets(unit, {
            **effect, "args": {"camp": "self", **effect["args"]}}) for unit in self.units(one.owner) for effect in self.effects(unit, ALWAYS))

    def move(self, unit, one, where):
        """To the other player, or to the other row, somewhere in it."""
        owner = one.owner if where["camp"] == "self" else self.other(one.owner)
        x = 1 - one.x if where["x"] == OTHER_ROW else where["x"]
        row, fromx, fromy, before = self.rows[owner][x], one.x, self.row(one).index(one), one.owner
        if len(row) >= COLUMNS or one.hp <= 0:
            return
        self.row(one).remove(one)
        one.owner, one.x, y = owner, x, self.rng.randint(0, len(row))
        row.insert(y, one)
        if owner != before:  # as in a recording
            self.tell("UpdateLastingState", [(one, {"playerID": owner, "state": 0})])
            self.tell("UpdateLastingState", [(one, {"playerID": owner, "state": int(one.lasting)})])
        self.tell("ChangeCamp", [(one, {"fromX": fromx, "fromY": fromy, "fromPlayer": before, "toPlayer": owner, "x": x, "y": y})], unit)

    def summon(self, unit, args):
        """Cards that come on their own: on the right, then on the left of it, as in a recording, or into the enemy's front row."""
        came = []
        for side in ("selfR", "selfL", "enemyF"):
            what = args.get(side, {})
            for _ in range(what.get("num", 0)):
                owner, x = (self.other(unit.owner), FRONT) if side == "enemyF" else (unit.owner, unit.x)
                row, card = self.rows[owner][x], what.get("card")
                if len(row) >= COLUMNS or side != "enemyF" and unit not in row:
                    break
                if card is None:  # any that a player can have, too
                    card = self.rng.choice(sorted(int(key) for key, one in self.data.items() if one.get("visibleInDeck") and self.matches(
                        Unit(0, int(key), owner, one["initHP"]), what["calArgs"])))
                new = self.new(card, owner)
                self.put(new, owner, x, self.rng.randint(0, len(row)) if side == "enemyF" else row.index(unit) + (side == "selfR"))
                came.append((new, self.seat(new)))
        if came:
            self.tell("Summon", came, unit)
            for one, _ in came:
                self.placed(one, unit.owner)

    def toss(self, player):
        """A coin, and once more if it is tails and somebody can have that: [0 or 1, ...], 1 is heads."""
        coin = [self.rng.randint(0, 1)]
        if not coin[0] and any(effect["name"] == "ReflipCoin" and self.active(unit, effect) for unit in self.units(player)
                               for effect in self.effects(unit)):
            coin.append(self.rng.randint(0, 1))
        return coin

    def flip(self, player):
        coin = self.toss(player)
        self.tell("FlipCoin", side=list(coin))
        self.tossed(player, coin)
        return coin[-1]

    def tossed(self, player, coin):
        self.heads[player] += sum(coin)
        for _ in coin:
            self.happens(TOSSED, player)

    def settle(self):
        """Those without Power leave, which can cost others theirs, and what lasts is looked at again."""
        for _ in range(MOST):
            self.auras()
            fallen = [unit for unit in self.everybody() if unit.hp <= 0]
            if not fallen:
                break
            for unit in fallen:
                for effect in self.effects(unit, DIES):
                    if self.active(unit, effect):
                        self.work(unit, effect)
                unit.dead = True
            self.tell("DelCard", [(unit, {"playerID": unit.owner, "x": unit.x}) for unit in fallen])
            for unit in fallen:
                self.row(unit).remove(unit)
                self.gone[unit.owner].append(unit.card)
        self.signs()

    def signs(self):
        """What the client shows on the cards: whether something of theirs still lasts, and that the next damage or bonus is doubled."""
        double = {(player, effect["name"]) for player in self.players for unit in self.units(player) for effect in self.effects(unit)
                  if effect["name"] in ("IncDamage", "IncHeal") and self.active(unit, effect)}
        for player, name in double ^ self.double:
            self.tell("SpecialEffect", specialKey=name, toPlayerList=[{"playerID": player}], enable=(player, name) in double)
        self.double = double
        for unit in self.everybody():
            if unit.lasting != self.lasts(unit):
                unit.lasting = not unit.lasting
                self.tell("UpdateLastingState", [(unit, {"playerID": unit.owner, "state": int(unit.lasting)})])

    def auras(self):
        """The Power that lasts only as long as the card that gives it."""
        due = {}
        for unit in self.everybody():
            for effect in self.effects(unit, ALWAYS):
                if effect["name"] in ("AuraEffect", "BuffListener") and self.active(unit, effect):
                    amount = self.number(unit, effect["args"])
                    if effect["name"] == "BuffListener":
                        amount *= sum(self.matches(one, effect["args"]["checkArgs"]) for one in self.units(unit.owner))
                    for one in self.targets(unit, effect):
                        due[one] = due.get(one, 0) + amount * (not one.suppressed)
        for name, better in (("IncreaseHP", True), ("AuraLeft", False)):
            changed = [(one, due.get(one, 0) - one.aura) for one in self.everybody() if one.hp > 0 and due.get(one, 0) != one.aura]
            # nobody falls because of that
            changed = [(one, more if better else max(more, 1 - one.hp)) for one, more in changed if (more > 0) == better]
            for one, _ in changed:
                one.aura = due.get(one, 0)
            for one, more in changed:
                self.grow([(one, more)], one, name)

    # -- for a player who is not there

    def moves(self, player):
        """What he could play now: [(uid, x, y)]"""
        return [(unit.uid, x, y) for unit in self.hands[player] if self.entry(unit)["cost"] <= self.energy[player]
                for x in (FRONT, BACK) if len(self.rows[player][x]) < COLUMNS for y in range(len(self.rows[player][x]) + 1)]

    def think(self, player, clever):
        """One of the characters plays a card, or None if he can play no more. clever: 1 to 3, the difficulty. The first plays just anything, as
        in a recording. The others try out what they could do; the second one does not always do the best. That is ours."""
        moves = self.moves(player)
        if not moves:
            return None
        self.rng.shuffle(moves)
        best = None
        for uid, x, y in moves[:1] if clever < 2 else moves[:40] if clever > 2 else moves[:6]:
            twin = copy.deepcopy(self)
            twin.rng, before = random.Random(0), self.score(player) - self.score(self.other(player))
            wants = twin.play(player, uid, x, y)
            aims = [self.aim(player, one) for one in wants["choices"]] if isinstance(wants, dict) else [{}] if wants is None else []
            for aim in [self.rng.choice(aims)] if clever < 2 and aims else aims:
                there = copy.deepcopy(self)
                there.rng = random.Random(0)
                there.play(player, uid, x, y, aim)
                gain = there.score(player) - there.score(self.other(player)) - before
                if best is None or gain > best[0]:
                    best = gain, (uid, x, y, aim)
        return best and best[1]

    def aim(self, player, unit):
        return {"cardUID": unit.uid, "x": unit.x, "camp": "self" if unit.owner == player else "enemy"}
