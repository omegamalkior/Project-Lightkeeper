# The daily commissions

Those of Jiangshi and the Red Sea Rift. `server/commissions.py`, tested by `tools/test_commissions.py`. **Not tried in the game yet.**

Read from the scripts of the client (`DailyTaskComponent`, `InteractPlayerComponent`) and its tables:

- `BasicDailyTaskData`: 21 groups of two basic commissions in the same part of a destination. `DailyTaskLibData`: all of them, basic (`taskType` 1) and
  special (2), with their rewards. Each is a quest (`taskData_<id>`, `docs/quests.md`): go there, defeat somebody, and open a chest after a special one.
- `ActivityTierData` 10 and `GameRewardControlData` 8: three better rewards a day (`highRewardID`).
- `DestData.dailytaskNpcID`: Mu Ying and Shira give them out. Their choice is 78 of `InteractData`; the client hides it when none are left.

`tools/gamedata.py` makes the first two tables. A copy made before this page needs it once more; without them nobody offers commissions.

| Property | What |
|---|---|
| `DailyTask_leftDailyTaskCount` | how many are left today |
| `DailyTask_basicTaskGroup`, `DailyTask_specialTaskGroup` | the group that he has, 0: none. Both are keys of `BasicDailyTaskData`: the client looks there for the part of the map |

| Call | What |
|---|---|
| `DailyTask.ReceiveTask(destination)` | he asks for some. The client asks him first if he has others |
| `DailyTask.SetSpecifyDest(destination)` | the same from the map |

A commission can come again, so it is not one of the finished quests (`Task_finishedTaskRecord`). One that he gives up for others leaves the screen with
`Task.TaskFailure(quest)`. The reward comes before the quest goes: if it fails, or its table is missing, the quest stays at its last step and is tried again at the next arrival.

`DailyTaskComplete` (`destID`, `roleID`, `isSpecial`) tells the quests of the season and the Battle Pass.

## What is ours

- That a day has one group of two and then a special one, which makes three. The tables only have the groups, the special ones and the number.
- Which group and which special one it is: any of the destination, but not the same group twice in a row.
- All three give the better reward. He follows the first one at once, and the next one after it.
- What he has not finished stays for the next day.

## Not there yet

- The exploration rewards of the parts of a destination (`BubbleExplorationData`), and side quests that are not in the tables.
- The count of better rewards on the page of the activities (`Gameplay_highRewardDict` 8) does not go down.
