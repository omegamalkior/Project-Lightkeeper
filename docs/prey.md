# Morgran's Prey

`server/prey.py`. Activities > Adventures: five rounds of 90 seconds against waves of enemies. A round needs a number of points. Before each round
the player gets one of two mutators; they all stay until the end, make the enemies harder, and their kills worth more. In the client it is `Mutator`
(`Addons/Mutator`), its type (`ActivityRuleData.gameplayType`) is 7.

The common form is there (dungeons 310101 to 310103, activities 3000101 to 3000402). The hardest one (310105, 310106) has another data entity,
`MutatorHighDifficultyDataEntity`, and other rules: it is not there yet.

## Where what comes from

| From the files of the game | Worked out from the client's code | Ours |
|---|---|---|
| rounds, seconds, points for each rank and for special kills (`MutatorDungeonConfData`, `MutatorMonsterScoreData`, `MutatorPlaySkillScoreData`) | the order of the properties and calls below | which area comes when, which enemies a group has (its name says "snipers" or "dogs": `KINDS`), how many are there at the same time |
| the three areas, the places of all groups, the bosses, the points where the player arrives (level scripts `Mutator_JSC_*`, `Mutator_Iron_Total`) | how the points are added up | how much a mutator does, where the client's text has no number |
| the mutators, what each is worth, and which do not go together (`MutatorsData`) | | a third of the points: the table has them for a fireteam of three |

There is no recording of it yet.

## The data entity

`MutatorDataEntity`, created when the player arrives:

| Property | |
|---|---|
| `mutatorsChoseTime` | server time: the window for choosing opens and counts down 20 seconds. `-1`: nothing to choose |
| `curMutator1`, `curMutator2` | the mutator on the left (an easy one) and the one on the right |
| `mutator1List`, `mutator2List`, `confirmList` | who has chosen which, and who has confirmed (ids of the players) |
| `selectedMutators` | all that he has. When one more comes, the window shows it for 8 seconds, then all of them for 5, and closes |
| `retryChoseTime`, `againList`, `changeAgainList` | the same window after a lost round: try again, or with another mutator |
| `curRound`, `maxRound`, `curScore`, `maxScore` | |
| `roundEndTime` | the client says which round comes, and opens the page with the points |
| `roundStartTime`, `roundDuration` | the clock runs, as long as `roundStartTime` is later than `roundEndTime` |
| `curKillStreakLevel`, `killStreakTime` | 0 to 3, and when the last special kill was. It ends 8 seconds later |

The lists have to be changed element by element (`list_append`, `list_pop`): the client does not notice when a whole list is replaced, and the window
stays open.

Another mutator after a lost round is in `selectedMutators` before `retryChoseTime` becomes `-1`. The window draws it, and stays open until it hears of
the list once more. Who wants one must not be in `confirmList`: the window would look for the points of a mutator that is not drawn yet.

`Mutator_playSkillScoreID` of the player: the kind of kill that brings more points in this run (`MutatorPlaySkillScoreData`: 1 in the air, 2 precise,
3 with a signature ability, 4 unscathed, 5 with the Super).

Calls of the client: `Mutator.SelectMutator(0 left, 1 right)`, `Mutator.SelectRetry(1 again, 2 another mutator)`, `Mutator.ConfirmSelect()`. Call of
the server: `Mutator.SyncMutatorScoreInfo({InfoType: 0, RankTier, SkillScoreID})` for each kill; the client works out the points that it
shows. (`MutatorID`, a list, would add a line for each mutator with a score of its own.)

A kill brings `(rankScores[rank] + playKillScore * scoreRatios[level of the streak]) * (1 + the mutatorScore of all mutators)`.

## The reward

The player says before what he wants (`Gameplay.SetMutatorWish(playlist, "choose1")`, property `Gameplay_mutatorWish` `{playlist: wish}`): without a
wish the client does not let him in. `GameplayRewardData` has a reward for each wish, and in the Heroic form a better one for one time a week
(`week_choose1`).

## The mutators

These do something here. "Powerful" are all but the common enemies.

| | |
|---|---|
| 1001 Rampage | common enemies at half health or below deal 30 % more damage and move faster. We estimate the speed increase at 30 %. Each movement step checks health again so healing can end the boost mid-route. |
| 1002 Deadly Blast, 1007 Self-Detonation Mania | common enemies explode when they die, at once or 1.5 seconds later |
| 1006 Reflective Pulse | common enemies that are hit hurt all within 8 metres |
| 1014 Vertigo Susceptibility | powerful enemies take 75 % less damage until a melee hit |
| 1021 Glass Cannon | all take twice the damage and deal 80 % more |
| 1024 Hardened Helmet, 1122 Sweet Crit | weak spots take less damage and the rest more, or the other way round |
| 1101 Mega Impact | powerful enemies deal less damage (that they push him farther is not there yet) |
| 1105 Detonating Nuke | powerful enemies leave a great explosion |
| 1106 Resistance Injection | powerful enemies take less damage near others |
| 1107 Wild Growth | powerful enemies hurt more and more |
| 1108 Self-healing Gene | common enemies heal after a hit |
| 1115 Anti-heal Rounds | a hit keeps him from healing for a while; a kill heals him |
| 1117 Quantum Entanglement | all take 2.5 times less damage, but the others within 8 metres take it, too |
| 1118 Sound the Alarm | dying enemies heal the others within 10 metres a second later (in the live game that is a shield on top) |
| 1119 Chameleon | a hit makes powerful enemies immune to its element, until 5 seconds later another element hits them |
| 1120 Lysis | powerful enemies split into common ones |
| 1121 Broken Armor | all take more damage, but a single hit has a limit |

## Not there yet

- The window looks for a film for each mutator. That of 1014 (`311`) is not in our files: the client reports an error, and goes on without it.
- The other mutators, among them all that need shields, things on the ground or special enemies, and what the mutators above look like on an enemy
  (the client has buffs for them).
- Walls: the enemies walk from place to place as the level script has them (`lanes`), and the client lets them through what is in between.
- Flying from one area to the next (`ParabolaLauncherPad` "喷气机 1-2"): the player is brought there.
- The exact ammunition box locations and interaction are unknown. For now each attempt, including retries, gets one heavy ammo pickup at the arrival point before the countdown. It uses the usual reserve cap and drop lifetime. Round cleanup removes any leftover pickup.
- The hardest form.
