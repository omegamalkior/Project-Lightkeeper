# Ikora quest integration boundary

This branch provides read-only quest and reward joins plus a per-interaction
conversation handler. It has no overlay, new input shortcut, database, entity
registration or startup hook. Installing these files alone will leave the game
unchanged. An offline client must still demonstrate a native conversation and
a saved award.

## Findings

Checked on 22 December 2026 using a local x86-64 1.3.61482375 installation
and its December 15 content. Recheck the data on other builds. Keep client
content and generated tables outside this repository.

* The chapter target points to task 10157. The predecessor is the completed
  task 10156. Later tasks distinguish full completion from reaching a specific
  index. In particular, the character chain checks index 6. A count of visible
  objective labels cannot establish completion.
* The quest layout contains three NPC placements. Two share a prefab. Use the
  exact placement key from the active objective and the current world entity.
  Choosing the nearest copy can play the wrong conversation.
* The stage table links step 1 to a base of 500 Team XP and 10 Lumia Leaves.
  A similarly named source gives different amounts. The preview helper can
  walk forward through the graph, so a preview alone cannot authorize payment.
* A separate mission bundle contains the formal role item. It has its own
  claim control and other conditional items. No direct link to this bundle
  appeared in the inspected stage rows. Do not infer it from the story amount,
  the last conversation, a trial character or the selected loadout.

## Connections for the journal and world owners

1. Check the predecessor with `has_predecessor`. Apply the remaining admission
   rules independently. After acceptance, wait for a verified active node.
   An empty node map is an expected reason to withhold interaction.
2. Resolve a binding from the matching build's task flow and available dialogue
   resources. Call `Objective.from_journal` with the accepted task map, actual node
   ID, avatar entity ID, journal revision and trusted bindings. Reconstruct
   this snapshot for each event. Invalidate it on any transition. No title
   matching, timeouts or preset node order are used here.
3. Only for an eligible, in-range actor in the correct space, construct one
   `Conversation` with its live entity ID and verified placement key. The NPC
   requests choices and selects a dialogue. Its player records an optional
   line and reports the end, including whether the player skipped it. The
   returned choice arguments and playback data follow the client's interaction
   and dialogue readers. Client-side delivery still needs integration by the
   entity owner. Discard this object on leave, failure to deliver, cancellation
   or reconnect.
4. Use `finish` with a synchronous journal callback. Verify the expected transition
   and revision, including skip policy. Commit once per avatar and revision
   before returning true. The in-memory handler guards against duplicate events
   on this interaction. Durable replay protection belongs to the journal.
5. At an independently proven award transition, `story_grant` matches the live
   node's own index, task stage, detail rows and single-claim control. Keep
   the control receipt and item changes in the same transaction as progress.
   Check replacements, eligibility, inventory capacity and prior claims before
   committing. The result describes base amounts only.
6. Call `role_grant` only after separately proving the bundle trigger. Resolve
   the remaining items before committing anything. Preserve the prior roster
   and equipment. Confirm formal ownership through the ordinary roster both
   immediately and after a clean restart. Existing ownership needs the game's
   duplicate policy.

## Checks

Run from the checkout root with Python 3.12 or newer.

```text
python -I -B -m unittest discover -s server/tests -p test_mission_route.py
python -I -B -m unittest discover -s server/tests -p test_ikora_world.py
```

The tests use synthetic data. They cover acceptance without a node, overlapping
speakers, stale objectives, skip handling, failed commits, replay and unrelated
or conditional grants. The client evidence comes from the task and NPC tables,
task flow manager, native choice and playback consumers, reward configuration
and formal role membership check. The specific quest's loaded flow, dialogue
bindings, unlock transition, save transaction and native restart remain open.

-AA
