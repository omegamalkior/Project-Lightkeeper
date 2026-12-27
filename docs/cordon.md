# Operation Cordon

`server/cordon.py`, and `server/strikes.py` for the run itself. In the client it is `RealmStrike`, `gameplayType` 42. Two towers of stages:
Diffusion (1), ten stages and then more without an end (all like stage 11 of the table), and Containment (2), ten stages. A cycle is two weeks.

| Table | |
|---|---|
| `ScheduleMultipleData["201007"]` | when the cycles are; `timeID` is the cycle |
| `RealmStrikePeriodData[cycle][tower]` | the map (`ID`, a dungeon), what a run is worth (`PreTotalScore`), the scores for B, A and S by stage, and `TimePenalty` |
| `RealmStrikeLevelData[tower][stage]` | difficulty, stars, first reward, how many modifiers one has to take |
| `RealmStrikeDiffcultyData` | the activity of a difficulty (`gameplayID`), its share of the score, the least Power |
| `RealmStrikePassUnlockData` | how many more stages a score opens (`normal`) |
| `RealmStrikeStarRewardData`, `RealmStrikeAffixGroupData`, `PrestigeModifierData` | rewards for stars, the modifiers of a cycle, and what each adds to the score |

The maps are those of strikes, and most have level scripts of their own (`301201` to `301207`, `301108`). `missions.py` works out the way
through them as for strikes.

## Properties and calls

Component `RealmStrike`. Without `isUnlock` a tap on the card does nothing but show a tip.

- `periodID`, `seasonPosterFlag` and `periodPosterFlag` (what is shown at the first visit; then `RealmStrike.AfterShowPoster()`).
- `realmLevelData` `{tower: {unlockLevel, maxPassLevel, firstRewardData, rolePassLevel {role: stage}, roleStarLevel {role: stage}}}`.
- `maxStarNum`, `starRewardData`. For the stars two characters count in each tower, and none of them in both.
- `affixGroupData` `{tower: {challengeAffixs, decAffixs, incAffixs}}`; `SetAffix(tower, kind, modifiers)`.
- `ReceiveFirstReward(tower, stages)`, `ReceiveStarReward(stars)`.
- `Gameplay.RealmStrikeSetGamePlay(tower, stage, activity, matching, _)` starts it. LAUNCH takes the player's own modifiers. With START MATCHING
  he votes for one of two presets, and `Match.ConfirmOperate(True, gear)` says which: 1 `sConf`, 2 `aConf`. The window before a run shows the two
  presets when `Match_isMatchStart` is 1, else the modifiers of the leader (`Match_confirmDict`: `is_leader`, `realmLevel`, `realmAffixGroup`).

## A run

The entity is `DungeonStrikeDataEntity` with `realmLevel` `{player: stage}`, `realmChallengeAffixs`, `realmDecAffixs`, `realmIncAffixs`
`{player: modifiers}` and `nodeScore`. `Dungeon.SetGameTime(time)` puts the score and the clock on the screen. At the end
`Dungeon.Succeed` or, with a C, `Dungeon.Failed`; the client then shows what the score was worth by itself. For that it needs `nodeScore` and
`isFinish` before, and `Gameplay_gameplayID` must still be that of the run.

The client knows what a whole run is worth: `PreTotalScore` x the share of the difficulty x the modifiers (the sum of their `scoreRatio`, at
least 1). With the preset S that is exactly the score for an S. When the time is over (`TimePenalty`: from so many seconds on, so much), the
score falls.

## Personal bests

Each tower saves its best passing score and the character who earned it under `best`, keyed by stage number as text.
A tie keeps the earlier clear. Records follow the existing two-week cycle reset. Older saves start recording on the
next clear because past scores cannot be inferred from grades. These are server records only. The ranking request
and display still need verification.

The normal `tools/gamedata.py` collection requests `RankData`, `RankTypeData` and `RankTitleData` for checking
ranking categories and titles against the installed version. Saving a score works even when these tables are absent.

## What is ours, and not there yet

- How the score grows: with each enemy, all worth the same. The penalty is taken each second.
- A stage with a B or better opens the next one, and `normal` more. What `cross` and `crossNeedLevel` do is not known yet.
- At the beginning of a cycle everything begins anew. On the live server the last cycle counted for where one begins (`periodSettleLevel`).
- What the modifiers do: only more health and harder hits of the enemies (Synaptic Stimulation, Mutated Metabolism, Continuous Activation).
  All others only count for the score.
- The leaderboard, the history, the emblems, and saved presets.
