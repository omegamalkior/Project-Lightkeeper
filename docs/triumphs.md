# The Triumphs, the Seals and their points

Ghost menu. `server/triumphs.py`, tested by `tools/test_triumphs.py`. Read from the scripts of the client (`AchievementComponent`, `AchievementTools`,
`AchieveRequest`) and its tables. **Not tried in the game yet.**

## Where it comes from

- `AchievementData`: the Triumphs. Each belongs to a Seal (`badgeID`) or to a career (`careerID`), and those of a career give points (`achiNum`).
- `TargetListenData`: the number of a Triumph is also that of its target: what it waits for, how often, and how to count it (`handleType`: `addOne` one
  more, `addVar` as many as there were, `cover` and `maxCover` the highest number). Some only count different ones (`deduplication`).
- `subTargets`: some consist of several targets, each with what it is worth. A target can be worth less than nothing: for "seven in a row" a win is 1 and
  a defeat -13. So these go up and down, and never below 0.
- `BadgeTypeData`: the Seals, with their title (`titleItem`), their season, whether they are over (`expired`), and the one that gilds them (`gildedBadge`).
- `CareerAchiNumReward`: what there is for so many points.

`tools/gamedata.py` makes these tables. A copy made before this page needs it once more; without them the page stays empty as before.

## What the client gets

| Property (`Achievement_…`) | What |
|---|---|
| `finishAchiData` | {Triumph: when it was finished} |
| `listenAchiData` | {Triumph: how far}, for those that are open |
| `needReceiveRewardAchi`, `needReceiveRewardAchiNum` | the Triumphs, and the points, whose reward waits |
| `careerAchiNum` | his points |
| `trackingAchis` | those that he follows |
| `finishBadgeData` | his Seals: a set of bits, sent after the arrival (`Achievement.BitsetAutoSyncFunc`) |

Calls: `ReceiveAchievementReward` (a list), `ReceiveAchiNumReward`, `TrackAchievement`, `GetSeasonBadgeFinishNum` (answer: `GetSeasonBadgeFinishNumCB`).

The Triumphs that gild a Seal begin once he has that Seal: before, the client does not show them.

## What is ours

- What can be read from what the player has done and owns counts from before too, as for the Handbook. Everything else counts from now on.
- One gets a Seal, and its title, with the last reward of its Triumphs. The client only says that the server decides it.
- Triumphs give their points when they are finished, not when their reward is claimed. The client adds up those of other players like that.
- The Seals of other seasons are closed, and so are the events that are over.
- He is alone in his team, and its best player.

## Not there yet

- By their conditions, the server can count something for 326 of 586 Triumphs (tables of season 6), and only one of the 38 Seals can be
  completed. The others ask for something that it does not know yet and stay at 0: teams of three or six, friends and commendations, matches of the
  Crucible, the floors of the Expanse, kills with one weapon, the special feats of an activity (`CustomEnumTrigger`), clans.
- The commendations at the end of an activity (`Dungeon.likeDict`).
- The Triumphs on the name card, but for the number of Seals and the points.
