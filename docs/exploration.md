# The exploration of the destinations

The map shows how much of an area has been explored, with a reward at 80, 180 and 300 points. **The server does not have it yet.** This is what is
known, and what is missing. Read from the scripts (`DestinationComponent`, `ExplorationModel`) and the tables of an older client (seasons 0 to 6).

## The points

- `ExplorationEntryData`: what there is to find in an area (`bubbleID`), and how many of it (`totalNum`). `ExplorationEntryTypeData`: what each one is
  worth (`exploreValue`). In all nine areas the sum is exactly `BubbleExplorationData.maxValue`: 300, or 380 in two areas of the Red Sea Rift.
- `BubbleExplorationData.levelCfg`: the three rewards. All 27 are in the `RewardDetail` of season 7.
- `explorationID` of a row says which entry it counts for:

| `Ets2Data/` | What |
|---|---|
| `DestTreasureBoxData` | chests, also the ones that a puzzle leaves |
| `DestViewPointData` | sights, of which one takes a photo |
| `DestGamePlayData` | the puzzles |
| `DestInteractExplorationData` | who gives the 46 quests of the areas (races, camps and so on), in Jiangshi and the Red Sea Rift |

## What the client expects

- Property `Destination_exploreRecord`: {area: {`finishedEntries`: {entry: how many}, `rewardRecord`: the rewards that he has}}. The client works out
  the points itself. The form of `rewardRecord` is not known. `Destination.viewPointRecord` is a bit set of the sights.
- `Destination.ReceiveExplorationStageReward(area, points)`: he takes one of the three rewards.
- `Destination.OnViewPointPhotoStart`, `…Success`, `…Cancel`, `…Close` (sight).

## What is missing

These chests, sights and people are entities of the server, unlike the chests that the client has by itself (`OfflineTreasureBoxData`; none of them
counts). What they look like and how they behave is in their level scripts, and nobody has loaded those: 78 in the older tables, none of which was in
`runtime/levels`. The quests alone give 60 to 90 points per area, and those who offer them are in the same scripts.

So `server/exploration.py` only names the scripts. `tools/gamedata.py` now asks for the tables, and with `DRGATE_LEVELS=1` the client loads the
scripts. Whoever has made the files before needs both steps once more. **Not tried in the game yet**: season 7 may name them differently.
