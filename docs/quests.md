# Quests

How the story quests work, and how `server/quests.py` runs them. First used for **The City of Light** (10001), the
quest after the prologue. Client 1.3.61482375.

## The client has the quests, the server has the progress

Every quest has a script in the client, `Universal.UData.TaskFlowData.taskData_<id>`: its steps (`NodeData`), what each
one waits for (`Type`, `Param`), its texts, and the next one (`Output.__out__`). The client shows a step, draws its mark on
the map and notices when the player has done it. The server says which step it is, and gives the rewards. So a quest does
not have to be programmed: the server follows the script.

`TaskData` lists the 432 quests, `TaskGroupData` their chapters, `postTask` in a script the quest that follows.

## Getting the scripts from your own copy

They are game data: they stay below `runtime/` and are never committed. `tools/tables.py` cannot decode them, the running
game has them as soon as the player gets the quest:

1. Start the emulator with `DRGATE_CONSOLE` set to a file, use a save you do not need, and wait until you are in Haven.
2. Append the line `["quest", 10001]` to that file. The client shows the quest's name.
3. `python -I tools/livetable.py PID Universal.UData.TaskFlowData.taskData_10001 --out runtime/tables/taskData_10001.json`
4. Restart the emulator. The other tables come from `tools/tables.py`: `TargetListenData`, `Ets2Data/NpcEtsExportData`,
   `Ets2Data/PyNeedEtsData`, `BasePrefab/NpcPrefab`, and those for the rewards (docs/port.md). `TargetListenData` is one of
   the big tables: older dumps cut it off.

Without the script, the server says so in its log and there is no quest; nothing else changes.

## What the server sends

| What | How |
|---|---|
| The quests the player has | `Task_taskData[id]` = `{taskID, taskAcceptStatus: 2, firstShow, finishIdxs, nodeMap: {node: {nodeID, customData}}}` |
| The quest on the screen | `Task_topTask` |
| Finished quests | `Task_finishedTaskRecord[id]` |
| "Primary Quest Start" | `Task.AcceptTask(id)` |
| A step begins, changes, ends | `Task.StartTaskNodeFromServer(id, node, {customData}, isRecover, firstRun)`, `UpdateTaskNodeFromServer(id, node, {customData})`, `EndTaskNodeFromServer(id, node, 0)` |

`finishIdxs` holds the `idx` of the finished steps. After a login or a travel, the server starts the current step again with
`isRecover`. The client reports with `Task.TryFinishTaskNode(id, node, data)`.

| Step | Done when |
|---|---|
| `TaskActivate`, `TaskDelay` | at once; the server passes over them (the client fails with KeyError on the first one) |
| `TaskTargetPos` | the client reports that the player is there |
| `TaskTalk` | the conversation is over |
| `TaskTargetListen` | the event of `TargetListenData[targetID]` has happened often enough, such as `ChangeEquip` with a certain item. The server counts (`customData.targetProcess`); with `waitHud` 1 the client reports back at the main screen |
| `TaskTeleport` | the server moves the player |
| `TaskGamePlaySuccess` | a mission is won: **not yet**. `autoAddInteract_cfgs` is the way in ("Start Mission") |
| `TaskFinishNode` | the end; the quests in `postTask` begin |

### Conversations

`Interact.PreGetInteractChoiceList` asks for the choices of a character. Each is `{uiType: 1, id: dialog, fromType: 2,
taskID, taskNodeID, interactData}`. When the player picks one, the client calls `Dialog.PlayDialog(dialog)` on the
character. The conversation starts when it appears in the map `Dialog_dialogData` (`{id, fromType, taskID, taskNodeID,
entityID}`); there is no RPC for it. `Dialog.FinishDialog(dialog, skipped)` ends it, then the server removes it from the
map, once: deleting a missing key is an error report.

**The two dialogs of 10001 are not in this client** (`Data.DialogFlowData.<id>`): without the file, the client ends a
conversation after exactly 2.0 s (`NoFindDialogFinish`), and Radegast says nothing. Other dialogs play, choices included.
Its level script `PQ-C0-01` does not load either. The optional packs that this copy lacks are only cosmetics and
languages, so it is not one of those. Whether another client version has them is open.

### People

The characters of a quest are in `NpcEtsExportData`, under the quest's level script. In 10001 Radegast stands on the
viewing platform; the recording of docs/prologue.md shows him there too (24:30). There he uses the standing pose of
`NpcPrefab`; the seated one belongs to his throne. While a quest has him elsewhere, the throne stays empty: with
both of them created, the client does not draw the one of the quest and offers no conversation. So a new player gets the
quest before the characters of the place are created (`Quests.prepare`).

## The City of Light, step by step

Viewing platform; talk to Radegast (reward: Cognitum Carbine and 500 Glimmer); equip the carbine; talk to him again;
travel to the city gate; "Unsheathed", whose screen opens at the gate. `LAUNCH` there calls a method we have no name for
(index 1773534942) on the entity of the gate, with `(100100, "M2")`. Mission M2 is dungeon 601901; the emulator does not
have it yet, so the quest stops here.

Left out: `ex_delItems` (the broken starting rifle is not taken away), `ex_unLockNewFuncs` (everything is unlocked
already), `ets_switch` (switches in level scripts), `Task.GetNpcPosData` (not answered). In the recording, which is of
another version, Bazinet is visited before the weapons screen, and Radegast is at the gate at the end.
