# Ikora quest integration boundary

This branch resolves objectives, native dialogue inputs and reward candidates
from owner-supplied data. It does not register entities, run a server, write a
journal or alter startup. Installing it alone leaves gameplay unchanged.

## Evidence

Checked 22 December 2026 against the local 1.3.61482375 title-screen tables
and a separately archived quest flow. The task table matches across the two
inputs. Embedded prerequisites differ for some later quests. Recheck those
on the target build. Keep game files and generated tables outside the repo.

* Task 10157 requires the completed predecessor 10156. Guide visibility,
  release, admission and progress are independent checks. In particular,
  the client reads `notRun` in its guide display logic.
* The directed path places a scripted join **before** handbook preparation.
  Following numeric index order would exchange those two steps. The character
  chain can check the join index while the quest is still active.
* The arrival objective refers to an entity. The regular scene and quest
  scene have distinct placements for the same speaker. The client can use
  live or radar coordinates. The static point stored beside this target lies
  outside the configured radius of the exported entity.
* Two actors share a prefab. A character name, guide position or nearest
  actor cannot identify the correct interaction. The two manual choices sit
  between scripted exchanges. The dialogue catalog maps a resource reference
  to a playback name. Two unreachable line IDs also occur in the following
  script. Check reachability within the current script.
* The stage preview and the formal role bundle use separate claim controls.
  A nonformal cinematic also references the role source. Checking only the
  source or the quest ID can allow duplicate awards. Equipment depends on
  reward level and subsequent seasonal adjustments.

## Integrating with the journal and world

1. Use `has_predecessor` for the story link and apply the remaining admission
   rules separately. `route(flow)` walks the directed edges and verifies each
   inbound link. `active_step(flow, task_data)` requires the accepted task,
   one current node and a complete list of earlier indices. Individual rows
   may omit their numeric indices. When present, the
   active node's `idx` and the sole value of `currentNodeIdxs` must each match
   the route. The journal may omit old rows or retain them in any order.
   Each retained finished row must identify a distinct earlier objective.
   Check any supplied index against that objective before displaying a marker
   or planning a grant. A later objective can have a lower numeric index.
   The server's `Quests.record` format omits `finished` on a single current
   node keyed by its own ID with a `customData` mapping. Its history and any
   supplied indices still have to match. A map with multiple nodes requires
   explicit boolean states throughout. Branching quests need another policy.
2. For arrival, pass `arrival_target` the current position map keyed by scene
   and placement. The map must include world updates. Never substitute the
   static position field on an entity target. The world owner still needs
   to verify space, trigger state and player presence before advancing.
3. Rebuild `talk_objective` from the current journal revision, task flow,
   dialogue catalog and local script mappings for each event. For a placed
   NPC, use `Conversation.from_world` with a verified in-range actor, scene,
   flow nodes and NPC export. Send the result of `choices` to the player and
   use `select` on the same NPC. For a scripted exchange, only the journal can
   initiate `Conversation.scripted(objective).begin(objective)`. Retain the
   conversation object for callbacks. Cancel on failed delivery, actor exit,
   disconnect or objective change.
4. Player callbacks may `record` a reachable line and `finish` the dialogue.
   The synchronous commit callback must recheck the avatar, revision, active
   node, skip policy and event evidence. A failed write is retryable. A
   successful write must prevent replay across reconnects.
5. Use `stage_preview` only to identify the current stage. At the independently
   verified join event use `join_bundle` to resolve a formal role, supplies
   and one level-dependent weapon. Both helpers take the avatar's existing
   claim controls. Pass the trusted formal roster itself as `owned`.
   `Role_roleID` identifies the selection. Neither that field nor an enclosing
   player map establishes ownership. A display can include preloaded roles
   or only the selected role. Neither view proves which grants were earned.
   Wait for the inventory owner to verify the roster, even if it is empty.
   The inventory owner must validate the full bundle, replacements, seasonal
   level, capacity and existing ownership. Commit the roster, items, receipt
   and progress together at the join, before the preparation objective.
   A completion-only checkpoint cannot represent this transition. Reopen
   before preparation and check that replay pays nothing and leaves other
   characters unchanged. Existing ownership needs a separate conversion rule.
6. Use `preparation` for the chapter hint. Use `chapter_review` with trusted
   sets of completed and claimed target IDs, the current handbook level and
   the set of chapters still awaiting a reward. Its output lists incomplete
   targets, completed targets awaiting a claim and the separate chapter state.
   Verify the actual finish event and the next quest. Restart both before and
   after the final objective and confirm no second payout.

## Avoid a circular chapter wait

The local target listener links chapter credit to the successful join step.
Waiting for the whole quest to finish before crediting that target could
block the final preparation objective. A second listener checks a separate
tutorial's debrief. Equipment checks distinguish the general weapon from
the role-specific one. The strike condition requires multiple successes.

`HandBookComponent.GetMustTaskAllFinished` checks unfinished targets.
`GetChapterRewardCanReceive` separately checks each required target's claim.
`GetChapterRewardReceived` checks advancement beyond that chapter and the
absence of a pending chapter award. Keep those three states distinct.
Optional entries never block this checklist. Each required target has a
separate control in the reviewed data. Do not invent a claim control for
the chapter reward or infer eligibility from a UI jump.

## Checks

Run these from the checkout root with Python 3.12 or newer.

```text
python -I -B -m unittest discover -s server/tests -p test_mission_route.py
python -I -B -m unittest discover -s server/tests -p "test_ikora_*.py"
```

The tests use synthetic fixtures. On 23 December, a local compatibility
check also ran the current server journal writer on a fictional linear
route and resolved all three records after in-memory reloads. -A

An earlier local check paired the actual first
objective with an in-memory admission fixture. Later journal states were
simulated. The metadata resolved both speakers, all four dialogue paths and
one equipment band per supported reward level. Neither check demonstrates
client playback, a durable transaction or a completed native quest.

-AA
