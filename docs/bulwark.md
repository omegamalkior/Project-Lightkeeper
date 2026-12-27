# Bulwark Ops

`server/bulwark.py` has the course, the shop and the buildings, `server/towers.py` what the towers and the enemies do to each other,
and `server/archive.py` which towers the player has.
Activities > Season: a tower defense. Enemies walk along a path to the base, and the player builds towers beside it and shoots, too. In the client it
is `TowerDefense` (`Client/Addons/TowerDefense`), its type (`ActivityRuleData.gameplayType`) is 37.

The nine stages for one player are there (3500101 to 3500109, "Normal"), and the endless one (3500110). Those for a fireteam (3500201 to
3500206) and the "Evolution" one (3500114) are not.

## Where what comes from

| From the files of the game | Worked out from the client's code | Ours |
|---|---|---|
| gold at the beginning, health of the base, how many towers (`TowerDefDungeonConfData`) | what a shot does: the client shows the same numbers on the page of a tower | the gold for an enemy: 50 times its `goldWeight` |
| the rounds: who, how many, and when (`TowerDefWaveConfigData`, `TowerDefMonsterWaveData`), and the race of a stage (`TowerDefensePerkGroupData`) | the pace of the shots | the time to build: 45 seconds before the first round, 30 before the others |
| speed, damage to the base (`TowerDefMonsterConfigData`) and health of the enemies (`MonsterDifficultyConfigData`: `TD_…`, level 1 as the scene `default` has it) | the properties and calls below | that they do not shoot |
| damage, range, targets and prices of the towers and what an upgrade adds (`TowerInternalData`, `TowerExternalData`, `TowerBulletData`) | | |
| the places for the towers and the paths (level scripts `TowerDefense_solo_map…`) | | that all weapons count as new ones, without upgrades |
| which races and which special enemies the endless stage has now (`ScheduleMultipleData` 201005, `TowerDefensePerkGroupData`) | | what the special enemies do in numbers (`OURS` in `towers.py`); the texts only say what it is |
| the chips, how often each kind comes (`shopItemPickData`), and in which rounds there are new ones (`openShop`); a boss is worth one chip (`shopGoldCnt`) | that a chip changes the cards, and that new ones cost 200 | which of the chips there are: 59 to 101 of `TowerShopData`. It has older ones with the same effects, too |
| what an effect does, and how often it comes: from the texts of the towers, chips and effects | | that the enemies get 1.2 times the health with every round after the 15th. From there on the table has the same wave for all rounds |

There is no recording of it yet. That the numbers fit together says a simple count: somebody who only builds, and never shoots, wins the first five
stages and loses the other four in the second or the third round. With all chips he comes to about round 30 of the endless one.

## The data entity

`TowerDefenseDataEntity`, created when the player arrives:

| Property | |
|---|---|
| `curRound`, `maxRound`, `curHp`, `maxHp`, `curTowerCntLimit` | |
| `prepareTime`, `prepareDuration` | server time and seconds: he can build, and the clock runs. SKIP calls `TowerDefense.ConfirmSkipPreparation` |
| `battleStartTime`, `roundDuration` | the round runs. Either these two or the two above are 0 |
| `prepareSkipConfirmList` | who does not want to wait |
| `curMonsterCounts` | `{zone: how many are left}`. With one player there is only zone 1 |
| `batchSpawnInfos`, `batchSpawnRoundInfos` | by the entity from which the enemies come: `{zoneID, position, effectPosOffset, secondPathZoneID}`, and `{hasMonster, round, isHighPressure, affixList, abilityList}`, for the signs over it |
| `avatarTowerDict` | `{player: [the towers that he can build]}`, numbers of `TowerInternalData` |

Of the player: `TowerDefense_goldCnt`, `TowerDefense_towerCnt`, `TowerDefense_zoneID`.

The client asks for the time (`SyncServerTimeCB`, answered with `TickLoopSyncTime(time)`) and for the damage of the towers
(`TowerDefense.GetDamageStatisticsAll` and `GetDamageStatisticsPrepareRound`; the server also tells it by itself, with
`ServerDamageStatisticsTop4`): `{"total": damage, player: [name, character, damage], tower: [number, group, tower, level, damage]}`.

## The towers

`TowerCreator` is a place for one. With `ownerID` it is his, and `curTowerid` is what stands there. Its calls are `CreateTower(number)`,
`UpgradeTower()` and `DestroyTower()`.

A tower is a `BaseTower`: `towerID`, `groupID`, `level`, `ownerID`, `targetIDList`, `beginAttackTime`. The server says whom it aims at, and since
when; the client turns it, lets it shoot and shows the hits, and reports nothing. Only where a grenade goes it has to hear
(`ExplodeOnPos(position, seconds)`).

- `fireMaxNum` shots, `fireAnimTime + fireInterval` apart, and then a pause of `burstFireInterval`.
- A shot does `baseDamage`, divided between the hit and the explosion as `expBulletHitDmgWeight` and `expBulletExplosionDmgWeight` say.
  `level2` and `level3` add to it: 1 the hit, 2 the explosion.

## The effects

All thirty towers do what their texts say, with what each star adds. The effects, from `TowerRichTextLinkData`:

| | |
|---|---|
| Scorch | 50 Solar damage a second for each of up to 10 stacks |
| Scorched Earth | on the ground, 6 metres: 75 Solar damage every 2 seconds, 20 % slower |
| Bleed, Lacerate | 15 and 200 damage a second, and 15 % and 20 % more from everything |
| Jolt | 200 Arc damage to 4 enemies in 10 metres |
| Volatile | 300 Void damage around the enemy, every 2 seconds |
| Slowdown | 35 % slower, twice at most |
| Paralysis, Knockout | it stands still. Bosses and "Unstoppable" enemies do not feel the first one |
| Gravitational Field | pulls those in 7 metres to its middle |
| Shielded, Dark Fog, Invisibility, Warping | what some enemies of a wave have (`monsterAffix`): they take less damage; towers near them do not shoot; towers do not aim at them; nothing hurts them for a moment after a hit. Some towers take it from them, or have an aura against it |
| Accelerated, Protector, Unstoppable, Growing, Breaker, Regeneration, Flying, Blink | what kinds of enemies can do (`monsterAbility`) |

The client shows some of them when the enemy has the buff for it (`BuffInfo`, for tower defense): `BuffLite_syncBuffData` and `BuffLite_detailBuffData`.

The range and the pace of a tower are the only things of a tower that the client has to know: `syncAttrDict`, `{targetRangeInc: metres,
fireSpeedPct: 0.3}`. The signs over the places where the enemies come from show what is in the next round (`affixList`, `abilityList`, names of
`TowerDefMonsterHintData`), and the client explains each one by itself when it comes for the first time.

Not there: what a tower drops (Polymer, the runes of a Foxtrot M1, the slag of a Slag Launcher M33, the explosives of a Double-Clap Dance XF-14, the
charms of a Nocturne XG-4), and what the last star of a Gungnir XR-0 adds.

## The shop ("Chip Decryption")

In the rounds with `openShop` (4, 6, 8, 10, 12, 14). Of the player:

| Property | |
|---|---|
| `TowerDefense_shopItemInfo` | `{shopItem: [{itemID, isValid, isLock}], isFreeChoice}`: the three cards. The client opens the page in the first of these rounds, if they are there by then, and whenever `shopGoldCnt` grows |
| `TowerDefense_shopGoldCnt` | "Remaining decryptions" |
| `TowerDefense_itemList`, `TowerDefense_itemPerkList` | the chips that he has, and their perks |
| `TowerDefense_scheAffixID` | which enemies there are now |

Its calls are `TowerDefense.BuyItem(card)` and `RefreshShopItems()`. A chip that is only for one tower, or for an effect that none of his towers has,
does not come.

The endless stage is over when the base is lost. For every three rounds it gives its reward ("Every 3 rounds grants"); under three it is a defeat.

## The Tower Archive

All of it is in properties of the player, `TowerDefenseOG_…`. The page only looks at a map or a list again when something in it changes.

| Property | |
|---|---|
| `towerData`, `towerBag` | `{tower: its stars}` and `{tower: {stars: how many cards}}`. One begins with the three towers with `isInitial` |
| `treasureCnt`, `gTreasureProgress` | `{1: Research Caches, 2: Advanced Research Caches}`, and the fragments. 100 of them are an advanced one |
| `curGachaResult` | `[[tower, how many]]`: three cards, of which he has to choose one |
| `level`, `exp`, `levelReward`, `levelRepeatReward` | the Bulwark Ops level, 1000 XP each; the levels whose reward waits; how many wait after the last level |
| `weeklyTask`, `towerCollection` | `{task: how far, or -1 when it is done, or -2 when he has had its reward}` |

- **A cache** (`OpenTreasure(kind, …)`) has three cards. `TowerDefGachaWeightData` says how likely each rarity is and how many cards it gives. In one of
  four cases the player chooses one of them (`ChoseGachaLuckyIndex(index)`) and gets 2 to 5 times as many (`TowerCommonData.GACHA_LUCKY_…`). The answer is
  `TowerDefense.ChoseGachaLuckyIndexRes(index, times, cards, fragments)`, with -1 and -1 when there was nothing to choose.
- **Stars** (`TowerUpgrade(tower, stars)`, `TowerUpgradeAll()`): so many cards with the same stars become one with one more, and give some fragments
  (`TowerDefUpgradeData`). In a stage he builds the towers with the best stars that he has.
- **XP**: 250 for a stage, and for every three rounds of the endless one; not more than 15000 in a week (`TowerCommonData`).
- **Rewards**: `GiveLevelReward(level)`, `GiveAllLevelReward()`, `GiveWeeklyTaskReward(task, or 35001 for all rounds of the endless stage)`,
  `GiveTowerCollectionReward(task, or 0 for all)`. What the tasks count is in `TargetListenData` (`TDFinishBattlePhase`).

Ours: that the new card with more stars stays in the bag, so that it counts for the next star, and that cards of a tower with all stars become
fragments (`overflowCnt`), but not before.

## Elemental shields

A wave's `elementShieldIndex` selects a type 1 stage perk's `elementTag`, counting from one.
The shield uses scaled health and the ordinary elite or leader share. Bosses use the leader share as an estimate.
Tower hits use the spell rates for their own element. The separate Shielded affix still reduces damage.
The indexing, boss share and display after spawning need client verification.

## Not there yet

- The proficiency of a tower, and the end of a season, which takes all cards away.
- Polymer to pick up.
- That one sees all effects: those on the ground, and those whose buff has no picture.
- The stages for a fireteam, and "Evolution".
