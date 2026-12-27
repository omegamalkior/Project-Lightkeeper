# The season (Ghost menu)

`server/season.py`. The page is that of the seasons from the fourth on; its component in the client is `SeasonS4`. What it shows is in the
client's tables: 383 quests for season 7, in ten phases and four kinds (Activeness, Challenges, Experience, Upgrades).

| Table | |
|---|---|
| `SeasonQuestDataS4` | the quests: `phaseID`, `questTypeID`, `questExp` (their points), `rewardID`, `targetID` |
| `TargetListenData` | what a quest waits for. Some consist of others (`subTargets`) |
| `SeasonQuestRewardDataS4` | what there is for so many points of a kind |
| `SeasonLevelDataS4` | the experience and the reward of each level |
| `SeasonPhaseDataS4` | what a phase needs before the next one, and from which day on |

## Quests

- The client works out the state of a quest from three properties: `SeasonS4_questListenTargets` (`{quest: how far it is}`),
  `SeasonS4_questFinishs` (its reward waits) and `SeasonS4_questGotRewards` (it has been claimed). It shows the quests of the phases so far.
- The points of a kind are `SeasonS4_activeScale`, `challengeScale`, `experienceScale` and `cultivateScale`. They come with the reward of a
  quest ("Seasonal Quest Progress"). `...ScaleRewards` are the claimed rewards for them.
- Calls: `SeasonS4.GetQuestReward(quests)`, `SeasonS4.GetAllQuestReward()` (CLAIM ALL), `SeasonS4.GetQuestScaleRewardBatch(kind, rewards)`.
  The answers `ReceiveQuestRewardBatch`, `ReceiveAllQuestReward` and `ReceiveQuestScaleRewardBatch` make the page show the new state.
- "Adventures" are the strikes, operations, raids and the Legendary Campaign (`gamePlayGroup` 1), "Casual activities" those of
  `SeasonCasualGamepalyData` (5), and fishing.

## Level

Season XP comes from the rewards of the quests (item class `seasonExpS4`), and team XP becomes Season XP at the highest team level, 120.

## Casual points

Races, fishing and the like give 10 points each, a few times a day (`SeasonCasualGamepalyData`: `addValue`, `maxValue`), up to 100 in a week.
`Season_casualDailyValue` `{gameplayType: points}`, `Season_casualValue`, `Season_casualReward`; `Season.GiveAllCasualReward()` claims.

## Phases

`SeasonS4_seasonPhase`. The next one needs a level of the season (`phaseUpPhaseLevel`) and a day: `phaseUpTimeMin` for who has reached a floor
of The Expanse, else `phaseUpTimeMax`. In the client the player does that step himself, on a page of its own. Nobody has seen the call of
that page, so our server goes on by itself, on the later day.

## The Battle Pass

`server/battlepass.py`. Two in a season: `BattlePassSeasonData` (`seasonID`), the second from `SeasonData.partTwoTime` on. Properties of the
component `Seasonpass`:

| Property | |
|---|---|
| `seasonID`, `posterShow` | the pass, and whether he has seen its poster; without this the page always begins with it (`Seasonpass.PosterShowed()`) |
| `exp`, `level` | all his XP; the client works out the level itself, a hundred XP for each |
| `targetData` `{quest: n}` | how far a quest is (`BattlePassTaskData`, `TargetListenData`) |
| `taskData` `{quest: n}` | how often its reward can be claimed; -1: it has been, for good |
| `weekTaskRecived` `{quest: n}` | how often a weekly quest was claimed this week: they begin anew each time |
| `weekExp`, `weekExpLimit` | the XP from weekly quests, and its limit. The XP of the act's quests is another item, without one (`weekLimit` 0) |
| `freeReward`, `advReward` | the levels whose reward waits for him, in the free and in the premium row (`BattlePassRewardData`) |
| `fullLvRewardCounts`, `fullLvAdvRewardCounts` | the chests for levels above 50, free (`seasonChestRewards`) and premium (`advSeasonChestRewards`) |
| `advState` | `UConst.BattlePassState`: 0 no premium pass, 1 premium, 2 premium Plus |
| `advUnlockShow` | whether the premium row has been shown opening (`Seasonpass.SetAdvUnlockShow()`) |
| `shopUnlockState` | the last pass whose "unlocked" screen he has seen (`Seasonpass.SetShopUnlockState(state)`); as long as it is behind `advState` the screen comes back each time that the page opens, and he cannot leave it |

`Seasonpass.ReceiveAllTaskReward(type)` claims all quests of a type (0: of the act, 1: weekly), `ReceiveRewardAll()` the levels,
`ReceiveFullReward()` the chests. `BuyLevel(n)` (BUY RANK) gives n levels, up to level 50. It was never sold for money: a level
costs 100 Lumia Leaves in the client's own table (`CostData`, `bp_level_up`). That its XP does not count for the weekly limit is ours.

The limit is ours: 1200 for each week of the act so far. The only one that we know, 10800, is from a recording in the ninth week of an act.
That the free row has chests above level 50 is from the tables; the rules in the game speak of them only for the premium pass.

### The premium pass

It was sold for money; here it costs Lumia Leaves (item 2200001). `BattlePassSeasonData` names the three goods:

| Column | | Leaves |
|---|---|---|
| `premiumSell` (1013) | premium | 500 |
| `collectionSell` (1014) | premium Plus: also `sAdvRewards`, with 1000 XP (ten levels) | 1000 |
| `diffSell` (1016) | from premium to Plus; the page asks for it in the place of `collectionSell` when he has the first | 500 |

The page calls `Recharge.CheckRechargeValid(rechargeID, productID, 0)` before it opens a payment, and only opens it when the server answers with
`RechargeValidBack`. The server never does: it takes the leaves and gives the pass there and then, or refuses with `ShopCenter.BuyResult`
(4: not enough, 7: he has it, 8: not for sale). The game does not ask "are you sure?" before that call, because the payment did.

The prices on the buttons are those of the store, in money. `hotfix.prices()` puts ours in the place of `UIRechargeUtils.GetRechargeData`
for these three goods. They come some five seconds after the window opens: the page first waits for the store, which the loader does not answer.

`RewardControlData` allows `sAdvRewards` and the reward of each level once for a pass (`rewardCounts` in the save). To try a purchase again with the
same save, take those counts out too: otherwise he pays and gets nothing.

Ours are the prices, and that a pass that is bought late also gives the premium rewards of the levels that he had already reached.
The premium row gives 300 leaves back at level 1.

## What is ours, and not there yet

- What has to happen so many times is counted from the beginning of the season on, for the quests of later phases too.
- A day of the season is one on which the player logs in.
- Quests that need something the server does not have stay open.
  The same goes for the quests of the Battle Pass (Iron Bar, Adept difficulty).
- The weekly cap of the team XP.
