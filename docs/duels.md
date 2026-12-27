# Shadowshaper Duels

The card game of Haven, against one of the characters (issue #147). `server/cards.py` has the rules, `server/duels.py` the way in and out, the
decks, the level and the rewards.

Whoever has a card next to the name can be challenged: Mishra, Wu Ming, Lady Skorri, the Speaker and, in the other places, eleven more
(`DestinyCardNPCDiffData`, by `mapDataID`). Each has three difficulties, one after the other, and most want a certain Duelist Level.

## Where it comes from

- **The game's files:** the 129 cards and what they do (`DestinyCardData`), the decks of the characters and the one that everybody begins with
  (`DestinyCardGroupData`), the levels (`DestinyCardLevelData`), who begins (`playerFirst`), the rewards, and the numbers of the rules
  (`UConst.DestinyCardConst`).
- **Recordings** of two duels, against Mishra and against Wu Ming, on their first difficulty: the order of the messages, what is in them, and the
  times. All steps of both come out of `cards.py` in the same way when the same cards are played: the same effects, the same numbers of the cards,
  and 30 to 31 and 28 to 40 at the end. The second one was made after `cards.py` had been written.
- **Ours** is what neither of them says. See below.

`DestinyCardGroupData` is loaded by the client only when it is needed. For the decks of the characters, tap LINEUP on the page of one of them and
then run `tools/gamedata.py`. Without it every character has the deck that everybody begins with.

## The rules

Two rows of seven places for each player, front and back. Six rounds; the energy of a turn is the number of the round. Four cards at the
beginning (the one who began had five in the recording), one more each turn. After the last turn the one with more Power on the table wins.

One plays with exactly 15 cards; up to 20 can be saved. The same card may be there twice, an Exotic one once, and there are at most 3 Exotic and
5 Mythic ones (`DestinyCardConstData`, a class that the client has in memory).

What a card does is in lists that belong together, one entry for each effect:

| List | What |
|---|---|
| `effectList` | `Attack`, `Heal`, `IncreaseHP`, `Summon`, `Eliminate`, `Suppress`, `AddBuff`, `AddShield`, `ChangeCamp`, `DrawCard`, `AuraEffect`, … |
| `effectArgsList` | `target` (`self`, `L1R1`, `sameLine`, `choseOne`, `enemyRandom`, …), `calValue` (`@damage` is the one in `valParams`), `ratio`, and whom it can have: `checkType`, `checkCardID`, `checkBuff`, `checkAffix` |
| `effectStateList` | when: 100 when played, 1 and 2 at the beginning and the end of a turn, 3 when a card is placed, 101 when it gets more Power, 7 when one of the enemy does, 103 when it falls, 105 as long as it lies there, 6 and 16 when damage is dealt and taken, 10 and 13 after that, 17 at a coin toss |
| `effectTypeList` | whose turn or cards that means: 1 his own, 0 the opponent's, 2 of the one who played it |
| `effectLimitList`, `effectEnableConditionList`, `effectConditionList` | the row, a Line or Column of cards, a coin, a type |
| `effectRoundsList`, `effectTimesList` | for how many turns, how often |

The numbers of `effectStateList` have no names in the client. They follow from the descriptions of the cards that have them.

## The messages

| Call | What |
|---|---|
| `NpcDestinyCard.StartCardGame(difficulty)` → | from the client, at the character |
| `DestinyCard.SyncGameData(table, False)` | the whole table: both players, their hands and decks, who begins |
| `DestinyCard.PlayEffect(number, [effects])` | what happens, one after the other. `{effectName, toCardList: [{cardUID, …}], fromCardUID}` or `toPlayerList` |
| `DestinyCard.ClientPlayEffectEnd(number)` → | the client has shown it; then comes the next |
| `DestinyCard.UseCard(place in the hand, cardUID, row, place, target)` → | the player plays a card. If there is something to pick, the answer is the effect `EnterSelectTarget`, and the same call comes again with `{cardUID, x, camp}` |
| `DestinyCard.CancelSelectTarget()` → | he does not want to after all |
| `DestinyCard.RequestRoundEnd()` → | the turn is over; answer `OnRoundFightingChanged()` |
| `DestinyCard.OnResult(result)` | who has won; the page waits until everything is shown |
| `DestinyCard.PlayerSurrenderGame()`, `PlayerRestartGame()` → | the wheel: he gives up (a result with `surrenderPlayerID`), or begins anew |
| `DestinyCard.PlayerLeaveGame()` → | answer `CloseGameUI(id, 1)` |
| `DestinyCard.NewDeck`, `DelDeck`, `EditDeckCard`, `EditDeckName`, `EditDeckCover`, `EditDeckBack`, `EditDeckFace`, `SetBattleDeck`, `CancelCardNewState` → | the page with the decks; the answer is the change in `DestinyCard_deckGroup`, `DestinyCard_usingDeck` or `DestinyCard_cardData` |
| `DestinyCard.GetLevelReward(level)` → | the reward of a Duelist Level |

Effects besides those of the cards: `GameStateChange` (1 the turn begins, 2 he may play, 3 it is over), `EnergyChange`, `UseCard`, `DelCard`,
`UpdateLastingState`, `ChangeShield`, `AuraLeft`, `SpecialEffect` (the next damage or bonus is doubled), `FlipCoin` (`side` 1 is heads).

## The lesson

The first duel with Wu Ming on his first difficulty is a lesson (`gameType` 4). `DestinyCardConstData` in the client has all of it
(`NEWBIE_…`): the order of the cards of both, what he plays, and for each step of the player a guide (`GuideInfo` 332 to 346) and the card that it
is about. With these cards the player wins, 38 to 20.

The server shows a guide with the property `Guide_tutor` and `Guide.TriggerGuide(guide)`. The client says when the player has read one that wants
nothing (`Guide.RecordGuidanceProgress`). Those that want a card or the end of the turn, the server closes: `Guide.OnGuideFinish(guide)`. Without
an answer the lesson goes on after 20 seconds (`svrTimeOut`). The quest "It's Time to D-D-Duel" (20218) goes on when the lesson is won.

## Rewards

For a win: `Card_Reward_Daily_High` three times a day, then `Card_Reward_Daily_Normal` seven times, which is twice and once the `pveExp` of the
level (half of it from characters two levels below the player); and the card of the character and difficulty (`rewardDict`, with its chance),
once each. The first recording had both, and 420 XP on level 3; the second 210 XP on level 3
against a character of level 1. Whether a lost duel gives anything is not known; here it does not.

## Ours

- Which cards a new deck has. It is not empty: the live server puts 15 into it, in the recording ten of them Legendary or better. Here they are the
  best ones that the player has.
- How a character plays. The first one in the recordings put its cards anywhere, a card for the front row into the back row, too, and so does the first
  difficulty here. The second and third try out in their head what a card would do and take what looks best, the third with more tries.
- What several effects do at the same time: first the card itself, then the others in the order of the rows. Fixed damage is added before it is
  doubled. A bonus of a lasting card (`AuraEffect`) does not count as "acquiring a bonus". Not more than 14 effects follow from one card.
- A player who leaves before the end has lost. The picture next to the player's name is always the same one.

## Not there yet

Duels against other players, at the tables, and of the events; the pictures for cards. Not every one of the 129 cards has been looked at in the game.
