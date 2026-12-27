# Fishing

At six ponds: one in Haven, three in Jiangshi, two in the Red Sea Rift. `server/fishing.py` has them. Client 1.4.64158322.

The client does almost all of it by itself: the cast, the float, reeling in, the fish that is shown (`PlayerFishComponent`). The server says
at which pond the player is, when something bites and what, and keeps what he has.

## What the client has

| Table | What is in it |
|---|---|
| `ClanFishData` | all 93 that can be on the hook: in which ponds (`fishPonds`), how rare (`rarityType`, 10 to 60) and how likely within that (`fishWeight`), how long until it bites (`fishingTimeRange`), its size, the experience it brings, what one gets for it (`sellItems`). `kind`: 1 a fish, 2 the same fish in another colour, 3 an easier one for beginners (both with the number of the fish as `facadeId`), 100 a thing, 101 a weapon, from 1000 on for an event. `liftRodType`: 1 one pull is enough, 2 one has to reel it in, 3 the same with a second part |
| `ClanFishRodData`, `ClanFishBaitData` | the ten rods and nine baits. `rarityRatio`: how much each adds to the chance of a rarity (-999: never). `durability`: a rod lasts for so many catches. `addFishWeights`: a bait can draw certain fish |
| `ClanFishLevelData` | 75 levels: the experience for the next one, and a reward each |
| `ClanFishSkillData` | the 20 abilities, for points (item 2500024) that come with the levels |
| `ClanFishProgressData` | the rewards for so many kinds of fish |
| `ClanFishPondData` | the ponds. `fixPondLevel`: those with 1 are only open with an ability (buff 7); the client checks that itself |
| `DestinationMapData` | where the ponds are on the map (`fishPondId`) |
| `ClanFishCommonData` | the numbers that belong to no table. Most of the constants in `server/fishing.py` are from there |

The ponds are entities of the class `FishPondEntity` in the level scripts `Haven_Fishing`, `JSM_Fishing_Ice`, `JSM_Fishing_Rocket` and
`RedSea_Human_Fishing`. Two properties are only from the server: `fishPondId`, and `fishingPosList`, the places where the float can land, a list of
`{"pos": [x, y, z], "radius": r}`. The client throws it to the nearest one, up to `radius` in front of it or behind it. A recording of the live game has the
list of the pond in Haven: five places at 3.7 m, each with a radius of 2.5 m. All floats there lie at 3.815 m, so the server answers with the height of the
water.

## From the cast to the catch

`Fish_state` (`UConst.GuildFishState`) says how far he is. Only the server changes it.

| State | | What the client does then |
|---|---|---|
| 0 | nothing | with `Fish_inFishingPondEntityId` (the entity id of a pond) it offers *Fish*, which opens the choice of rod and bait: `Fish.ReqEnterFishTransform(rod, bait)` |
| 1 | he holds his rod | the button throws the float: `Fish.ReqEnterFishing(x, y, z)`. It waits for `Fish.RespEnterFishing(True, x, y, z)`, and wants to know what will bite (`Fish_curWaitFishingFishId`) and where the float lies (`Fish_curFishingPos`) |
| 2 | the float is in the water | nothing; he can pull too early |
| 3 | something bites | the float moves `Fish_fishBitesCount` times, `Fish_fishBitesOneTime` seconds each; after that he has to pull: `Fish.ReqLiftRod(result, scores)` |
| 4 | he reels it in | the game with the two buttons, then `Fish.ReqLiftRod` once more |
| 6 | he has it | with `Fish.RespFishingSuccess(fish, {"first", "sizeFirst", "size", "count", "fishId", "fishPondId"})` it shows the fish: whether it is a new species, or his heaviest one so far, how many kg, and how many there are. Right after that he is at 1 again |

`result` (`GuildFishLiftRodResult`): 1 too early, 2 too late, 3 and 4 it got away; 10 and 11 it is on the hook; 12 and 13 he has it. From 2, 3 or 4 back to 1 means
that the fish is gone. `Fish.ReqExitFishTransform()` puts the rod away; the client also sends that whenever he travels.

## The rest

| Property | |
|---|---|
| `Fish_fishRods` | his rods: uid (a number) -> `{"id", "uid", "durability", "time"}` |
| `Fish_curHoldingRodUID`, `Fish_curHoldingRodId`, `Fish_curFishBaitId` | the rod and the bait that he took last; the client offers them again. With 0 it says that there is none left, and opens the choice |
| `Fish_hadFishes` | what he has caught: fish -> `{"firstTime", "historyCount", "historyMaxSize", "hadOtherColor", "isClick"}`. `isClick`: he has looked at it in the notes; the client then calls `Fish.ReqClickFishRedDot(fish)` |
| `Fish_level`, `Fish_exp` | his level, and the experience since then |
| `Fish_gainLevelData` | the levels whose reward he has got: a set of bits. Those are not changed as a property, but with the call `Fish.BitsetAutoSyncFunc("gainLevelData", level - 1, True)` |
| `Fish_addLoopLevelCount`, `Fish_hadGainLoopLevelCount` | above the last level: how many extra rewards there are, and how many of them he has got |
| `Fish_activeSkills` | his abilities: number -> `{}`, the client only looks at the numbers |
| `Fish_hadAcquireProgressIndex` | the last reward of `ClanFishProgressData` that he has got |
| `Fish_nestingInfo` | baiting spots: pond -> until when. For 20 minutes rarer fish come there |

| Call | |
|---|---|
| `Fish.ReqSellFish({fish: how many})` | he sells some; answered with the tokens and `Fish.RespSellFishSuccess()`. The client's screen for that (`ExchangeFishUI`) does not work any more: it looks for columns that `ClanFishData` does not have now. In the live game Pandora-7 does not offer it either |
| `Fish.ReqGainLevelRewards(level)`, `Fish.ReqGainLoopLevelRewards()` | the reward of a level; the extra ones |
| `Fish.ReqActiveSkill(ability)`, `Fish.ReqSkillReset()` | he learns an ability; he forgets all of them and has his points back |
| `Fish.ReqAcquireProgressRewards()` | the rewards for so many kinds of fish |
| `Fish.ReqNesting(pond)` | he makes a baiting spot, for one item 5850001 |

Some goods of the fishing shop are locked until a fishing level (`VendorItem.conditionID` -> `UnlockConditionData` -> `TargetListenData`, event `FishLevelUp`).
The client only asks whether the condition is met: docs/upgrades.md, *Conditions*.

## The rules

From the tables, the client's texts and `ClanFishCommonData`:

- The first ten are fixed (`FIX_FISH_ID_BY_COUNT`): easy ones, and an uncommon one as the third.
- After that the bait and the rod say how likely each rarity is: the sum of their `rarityRatio`, never less than 0, and more with a baiting spot or an ability.
  Within a rarity, `fishWeight` counts, plus the bait's `addFishWeights`. `ClanFishPondLevelData` has such numbers too, but one of them is 10000, so they cannot
  be in use.
- One in a hundred (`SPECIAL_FISH_RATIO`) is a thing or a weapon instead. Those of an event only come with its bait.
- A caught fish costs a bait and one use of the rod, and brings the experience of the table. One that gets away costs the bait, but not when he has pulled too
  early.
- The abilities do what their texts say. Of two for the same thing, the better one counts (`GetFishSkillBuffValueById`).

Ours, because the client has nothing about it: the weight of a fish within its `sizeRange` (who does it well gets a bigger one: the client sends a score with each
pull), how near to the water one has to be, and where the floats land in Jiangshi and in the Red Sea Rift: those places in the water are measured by eye.
