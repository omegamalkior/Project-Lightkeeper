# Quests

How the quests work, and how `server/quests.py` runs them. The story goes from **The City of Light** (10001), the quest after the
prologue, to 10223; the side quests and those of the characters follow the same rules. First found with client 1.3.61482375, the
rest with 1.4.64158322.

## The client has the quests, the server has the progress

Every quest has a script in the client, `Universal.UData.TaskFlowData.taskData_<id>`: its steps (`NodeData`), what each
one waits for (`Type`, `Param`), its texts, and the next one (`Output.__out__`). The client shows a step, draws its mark on
the map and notices some of what the player does. The server says which step it is, does what the step needs, and gives the
rewards. So a quest does not have to be programmed: the server follows the script.

`TaskData` lists the 432 quests, `TaskGroupData` their chapters.

## Getting the scripts from your own copy

They are game data: they stay below `runtime/` and are never committed. `tools/gamedata.py` makes them with everything else that the
server needs; its second step (`DRGATE_LEVELS=1`, about eight minutes) makes the client load them all. Client 1.4 has 430 of the 432:
10000 and 20307 do not load. Without the script of a quest the server says so in its log and the player does not get it; nothing else
changes.

## Who gets which quest

All of this is in the client. A player gets a quest when

- `TaskData[id].Formal` is 1 and its script says `autoGet`, and
- the quests or steps of `frontTask` are done: `"10157"` is a quest, `"10157:6"` its step with `idx` 6, and
- his team level is at least `level`, `condition` (`UnlockConditionData`) is met, and he has the character of `roleLock`.

`TaskData` has these for some, the script (`TaskData` in it) for all. The recording of a new account agrees: it gets 10001 and 20306
at the start. Two quests (20218, 20220) wait for one that is not in the game; the Handbook asks for them, so they come with its chapter.
Without `TaskData.json` only the quests in `postTask` of the last one follow.

20820 has no `autoGet`, so neither it nor the seven after it (20821-20827) ever come. What gave it to the player is not known.

## What the server sends

| What | How |
|---|---|
| The quests the player has | `Task_taskData[id]` = `{taskID, taskAcceptStatus: 2, firstShow, finishIdxs, nodeMap: {node: {nodeID, customData}}}` |
| The quest on the screen | `Task_topTask`, and `Task.OnTopTaskChange(old, new, asked)`: the client has no listener for the property, and without the call it goes on showing quests by their weight. `Task.SetTopTask(id)` when the player follows another one; `asked` is `True` then |
| Finished quests | `Task_finishedTaskRecord[id]` = `{taskID}`: a record, a number is an error |
| A quest is over | `Task.TaskSuccess(id)`; without it its line stays on the screen until another quest takes its place |
| "Primary Quest Start" | `Task.AcceptTask(id)` |
| Who is where, for the marks on the map | `RadarMap.RefreshNpcData(place, {level script: {entity: {taskID, pos}}})`, when the client asks with `Task.GetNpcPosData(place)` |
| A step begins, changes, ends | `Task.StartTaskNodeFromServer(id, node, {customData}, isRecover, firstRun)`, `UpdateTaskNodeFromServer(id, node, {customData})`, `EndTaskNodeFromServer(id, node, 0)` |

`finishIdxs` holds the `idx` of the finished steps. After a login or a travel, the server starts the current step again with
`isRecover`. The client reports with `Task.TryFinishTaskNode(id, node, data)`; the server believes it only for the kinds that the
client is meant to report.

Nothing of this may come while the client loads another place. The line of a quest that begins then stays on the screen for good, below
that of the next one, and a character who is created then never works: error reports until the game is closed. So a quest that begins
on the way waits until the player has arrived (`Quests.loading`).

## The steps

`server/steps.py` has a class for each kind that the server does something for. How often each one is in the 430 scripts:

| Step | How often | Done when |
|---|---|---|
| `TaskActivate`, `TaskDelay` | 759 | at once; the server passes over them (the client fails with KeyError on the first one) |
| `TaskTargetPos` | 922 | the client reports that the player is there. `targetType` 0: anywhere in the place, 1: at `position`, 2: at `target`, whatever `position` says. With `node_phaseNotifyAvatar` it asks him first: "Switch to the above character and launch Story Quest: Hero's Trial I?" |
| `TaskTalk` | 726 | the conversation is over |
| `TaskTeleport` | 470 | the server has moved the player. With `node_phaseNotifyAvatar` or `needConfirm` the client asks him first and reports his yes. `customData.TaskTeleport_flag` 1: nothing happens until he taps on the line of the quest |
| `TaskInteract` | 400 | the player has used things, or asked somebody, `num` times. `interactOnlyOnce`: each thing once. `customData.TaskInteract_num`, `TaskInteract_done` (keys) |
| `TaskKillMonster` | 293 | `num` enemies are dead, or with `numType` 1 all of them. `customData.TaskKillMonsterNew_killCnt`, `TaskKillMonsterNew_total` |
| `TaskCommunication` | 76 | the player has heard the call |
| `TaskPlayTimelineMovie`, `TaskPlayVideo` | 55 | the client reports the end of the film (`Movie.PlayMontageOver`, `Movie.PlayVideoOver`) |
| `TaskGamePlaySuccess` | 55 | the mission is won. `autoAddInteract_cfgs` is the way in ("Start Mission") |
| `TaskNewbie` | 28 | `achievementType` 1: the player has reached chapter `num` of the Handbook (below); otherwise his team level is `num`. `customData.TaskNewbie_value` is how far he is |
| `TaskTargetListen` | 25 | the event of `TargetListenData[targetID]` has happened often enough, such as `ChangeEquip` with a certain item. The server counts (`customData.targetProcess`); with `waitHud` 1 the client reports back at the main screen |
| `TaskOccupy` | 18 | the player has held the place: `customData.TaskOccupy_degree`, 0 to 100 |
| `TaskDeliverItems` | 12 | he has brought the items to somebody |
| `TaskItemNum` | 9 | the client reports that he has so many of an item |
| `TaskGuideComplete` | 8 | the client reports that its lesson is over |
| `TaskFinishNode` | | the end |

The other kinds (`TaskWaitEtsSignal` 209, `TaskEtsVarCheck`, `TaskEntityAttrCheck`, `TaskRadarMonitor`, `TaskMonitorHp` ...) wait for
something that happens in a level script. The client has the names of these signals, but not what sets them off. They go on when the
player has been near the place of the step for a moment; that is ours.

**The quest that the player follows.** Films, fights, journeys and conversations that begin by themselves only go on for this one, or
in steps with `ex_stillRun`. Things to use, calls and missions also count for the others. That is ours too: otherwise a side quest
would carry the player away from the story.

### Conversations

`Interact.PreGetInteractChoiceList` asks for the choices of a character. Each is `{uiType: 1, id: dialog, fromType: 2,
taskID, taskNodeID, interactData}`. When the player picks one, the client calls `Dialog.PlayDialog(dialog)` on the
character. The conversation starts when it appears in the map `Dialog_dialogData` (`{id, fromType, taskID, taskNodeID,
entityID}`); there is no RPC for it. `Dialog.FinishDialog(dialog, skipped)` ends it, then the server removes it from the
map, once: deleting a missing key is an error report. With `skipNpc` in the step nobody has to be asked: the server begins the
conversation by itself, after 1 s (ours). It waits until the loading screen is gone (`Space.OnTeleportDoneSec`), and so does a film:
behind the loading screen the client reports at once that the film is over.

**The name of a conversation.** `dialogID` in a step is only a key. The table `Data.DialogFlowData.DialogData` has the name for it
(`{key: {"id": "PrimaryQuest_Chapter00_PQ01_01_Int_Radegast"}}`), and the server has to send the name: then the whole scene plays, with its
cameras, lines and choices. With the key the client finds nothing and ends the conversation after exactly 2.0 s
(`NoFindDialogFinish`). 692 of the 726 talks are in the table. The client only loads it when it looks up what one can do with a
character.

### People, places and things

The characters of a quest are in `NpcEtsExportData`. The key is the name of the level script and of the entity, and the same one can
be in several scripts at different spots, so both parts of the reference in a step count. Nobody may be in two spots at a time: then
the client does not draw the one of the quest and offers no conversation. So there is one of each (`Quests.everybody`): he is where the
step of the followed quest has him, or else that of another one, or else in his usual place, and he answers for all quests that want
something from him. In 10001 Radegast stands on the viewing platform; the recording of docs/prologue.md shows him there too (24:30).
There he uses the standing pose of `NpcPrefab`; the seated one belongs to his throne. A new player gets that quest before the
characters of the place are created (`Quests.prepare`).

Things and spots for enemies are in `PyNeedEtsData[script][key]` (`{entityType, position}`).

| Number in a step | What |
|---|---|
| 1001-1004 | Haven, Jiangshi, the Red Sea Rift, Ceres: anywhere in it. Its maps are 100101, 100201-100208 and so on |
| four digits, such as 6033 | a copy of such a place that is only there for the quest (`SpaceData`, the same `alias`) |
| six digits, such as 602605 | a dungeon (`DungeonData`) |

The player travels through the open world by himself. To a place that is only there for a quest, and out of it, the server brings him.
`ex_switch_roleID` is the character that such a step goes on with: the client asks the player, and the server changes to him if the
player has him.

### Fights

`entSpawn` names the spots. Who comes there is only in the level script. Where we have it and it names an enemy, that one comes.
For a group that is in a recording of the live game, those that were seen there come (`CREWS` in `server/seen.py`, by the key of the group);
otherwise soldiers of the race that lives there (ours). At most six at a time, the others when these are dead (ours).

### Missions

`TaskGamePlaySuccess` waits for a mission (`ActivityRuleData`). The server has "Unsheathed", and makes the other missions of
the story, of the characters and the strikes from their level scripts ([missions.md](missions.md), [strikes.md](strikes.md)). A strike
counts for a quest at any difficulty. Anything else, or a mission whose level script is missing, is passed over: at its entrance the player taps
`LAUNCH` and it counts as won; without an entrance it does so after a moment. The log says which.

### SKIP

The button beside a quest calls `Task.PassTask(id)`. The client shows it when `TaskPassData[id]` has the `idx` of one of the next steps,
but not at the steps of `TaskNotPassData[id]`: missions and chapters of the Handbook. The server goes on to the first of these steps and
counts it as done as well, since they are the last ones before a mission, a chapter of the Handbook or the end of the quest. That
reading is ours; what the live server answers is not known.

### Calls

`CommunicationData[id].btIdx` is the number of a call. `Communication_unlockTimeRecord[number]` = time makes it ring,
`Communication.FinishCommunicationDialog(id)` says that the player has heard it, and then its bit in `rewardRecord` is set.

## The City of Light, step by step

Viewing platform; talk to Radegast (reward: Cognitum Carbine and 500 Glimmer); equip the carbine; talk to him again;
travel to the city gate; "Unsheathed", whose screen opens at the gate. `LAUNCH` there calls a method we have no name for
(index 1773534942) on the entity of the gate, with `(100100, "M2")`. Mission M2 is dungeon 601901: docs/unsheathed.md. Once
it is won, the player gets `RewardDetail["Mission_M2"]`, the step `TaskGamePlaySuccess` ends, and the next quest, 10002 "A
Great Expedition", brings him to the market of Haven.

Left out, here and in the other quests: `ex_delItems` (the broken starting rifle is not taken away), `ex_unLockNewFuncs`
(everything is unlocked already) and `ets_switch` (switches in level scripts). In the recording, which is of another version, Bazinet
is visited before the weapons screen, and Radegast is at the gate at the end.

## A Great Expedition, step by step

| Step | What happens |
|---|---|
| `TaskTeleport` | to the market of Haven |
| `TaskTargetPos`, twice | walk up to the door of the Archives |
| `TaskTalk` | talk to Radegast at the door |
| `TaskDelay`, `TaskTalk` with `skipNpc` | the second conversation, which begins by itself |
| `TaskTeleport` | into the Archives; `ex_unLockNewFuncs` "80032_..." opens the Handbook |
| `TaskNewbie`, "Radiant Path: New Light" | claim the prologue in the Handbook, until chapter 2 is reached |

**People.** After the first talk Radegast and Kevarrh stand inside (`SCENES`): the level script moves them with switches that the
client names but does not explain, so which step moves them is taken from the recording. Kevarrh stands 2.5 m beside the place where
the player arrives and looks at Radegast, not at the player. That is what the client's own level script says.

## Who is away

The story hides people and things, and brings them back. In the level script a character has the names of switches (`TaskBehavior.invisibleKeys`).
The client hides him while one of these names is in the player's `Blackboard_blackboard["task"]["customData"]`, whatever its value is. It only
looks when `Blackboard_blackboardValueForClientNotify` changes.

| In a step | |
|---|---|
| `bbListDel`, then `bbList` | names that go and come when it begins. Those with `deleteOnTaskFinish` go with the end of the quest |
| `bbListDelEnd` | names that go when it ends |

| Name | Who | |
|---|---|---|
| `View_X _off`, `PQ_Gate_Off` | Xûr, and the gate to the Realm of the IX in Haven | on from the beginning, as recorded; 10164 takes them away |
| `Xur1_Off`, `Xur2_Off`, `Xur3_Off` | the places where Xûr is during 10164 | 10164 |
| `PQ_M_OFF`, `PQ_R_OFF` | Morgran and Radegast at the throne | 10165, and Morgran in 20312 |
| `Agan_OFF`, `JSM_MY_OFF` | Agan the dog and Mu Ying in Jiangshi | from 10154 on; she comes back in the same quest, he in 20301 |
| `Saladin_Hide` | Saladin | 20703 |
| `PQ7-OFF1`, `PQ7-OFF2`, `Maru_Off1`, `Maru_Off2`, `GH_off`, `JG16_OFF` | bystanders and things | 10202, 210404, 210303, 20302 |

The server keeps them in `runtime/gate_db.json` (`switches`). In a save from before that they follow from the quests that the player
has done. It leaves out the names of somebody whom a quest needs in his usual place at the moment: that is ours.

## The Handbook

`HandBookChapterData` has the 23 chapters: their targets, the rewards of each target and of the chapter. `TargetListenData` says which
event a target waits for. `server/handbook.py` follows both, so a later chapter works without new code if its events are known
(`COUNTED`: levels, weapons with their stars and mods, artifacts, upgrades of the characters, won missions, rewards of the bounties).
The story waits for the chapters, so a target that a chapter cannot do without (`mustTargets`) and that nothing counts yet, such as a
mode that is missing, is done when its chapter begins. That is ours; the log says "nothing counts yet for targets".

| Property | What |
|---|---|
| `HandBook_chapterLevel` | the chapter the player is at |
| `HandBook_listenTargets` | `{target: count}`: the targets that are not done, of all chapters |
| `HandBook_targetRewardData` | done, the reward is not claimed. A target in neither has been claimed |
| `HandBook_chapterRewardData` | chapters that are over, the reward is not claimed |
| `HandBook_trainingScore` | New Light XP |

The client asks with `HandBook.ReceiveTargetReward(target)`, `ReceiveMultiTargetReward([targets])` and
`ReceiveChapterReward(chapter)`. The chapter goes up before its reward is shown: when that window closes, the client announces the
chapter of `HandBook_chapterLevel` as "New chapter unlocked".

The prologue has two targets: 120051, the second conversation of this quest, and 120167, a weapon of Gear Lv.5 in use. One that is
already in use counts at once. The Ghost menu shows the card of the Handbook only while the season (function 2049) is locked, so the
server locks it during `TaskNewbie`.

**Lists.** The client's listeners of a list property do not run when the whole list is sent again, so the CLAIM button stayed. They do
when an element is added or taken away. From the native code (the switch at `libGame.so+0x3012ff6`), the `oper` of a change in a list:

| `oper` | What |
|---|---|
| 12 | empty the list |
| 14-18 | insert an int, float, string, list, map |
| 20-24 | append one, the same kinds |
| 25 | take one away |
| 26, 27 | extend, assign (no listener ran with 27) |
| 29-33 | replace one, the same kinds |

If `HandBookChapterData.json` is missing, the log says so and the quest goes on without the Handbook.

### What somebody says on the way

The level scripts also begin lines without a conversation: somebody talks while the player walks or fights. The scripts of the quests do
not have them. Those of Ikora's quests are from a recording (`LINES` in `server/seen.py`): the step, how many seconds after
its start, and the name of the line. A line is only said if the quest is still at that step.

## Ikora's story

The quests 20802 to 20806. One player's run through them was recorded, and compared with ours: the order of the steps is the one that
the client's scripts have. From the recording come the enemies in the quests 20803 and 20805, the lines above, and the mission in 20805.

**"Conspiracy"** (dungeon 604201, level script `Ikora_Quest03_AR`) has a course of its own, `server/ikora.py`: her Phoenix leads the player over
the void to three altars. At each he defeats those who come, and then holds the place while Ikora reads the runes.

- The stones on which he crosses are parts of the level (`03_ikora_stone00` to `06`). The live server showed them one after the other: an entry for
  each in `SceneLevelVisibleData` of a `DungeonDataEntity`, with `state` 2 (`UConst.SceneLevelShowType`: 1 hides, 2 shows). In our client they are
  there from the start, and the entry changes neither the pictures nor where he lands. So we leave it out.
  Where a level is not there from the start, it does work: [missions.md](missions.md), "Parts of a map that come later".
- The music is `music_ikora` with the pieces `play_ikora_quest03_section01` and so on, each at the step where it was heard.
- The lines are `side_char_Ikora_quest03_01` and so on.
- From the recording: the enemies and their groups, the order of the goals with their texts, the lines, the music, and when each comes.
  From the level script: the places. Ours: how near he has to come to a goal, and where he stands again after a fall.
- Not there: the Phoenix itself, which flies ahead, the runes that light up, and stones that only appear when he comes.

## What is ours, and what is missing

- Ours: who comes in a fight that nobody has recorded, how many at a time and where from; that a step which waits for a signal goes on
  when the player is there;
  that a place is held after 20 s; that only the followed quest brings the player somewhere; a mission that is not there counts as won; a player
  who has nothing for the draw that a quest wants gets what it costs.
- The switches of the level scripts: doors, machines and characters that should change with a step stay as they are. Who stands where
  after a step (`SCENES`) is only known for 10002.
- A step can go on in several ways (choices in a conversation). Only the first is followed, and the log says so.
- Quest 20820 and the seven after it.
- Calls that come by themselves (`unlockCond` in `CommunicationData`), without a quest.
- Training ranks (the hall itself is there, [training.md](training.md)): the Handbook shows "20/0" where the recording has "0/346".
- The events of many targets of the later chapters.
