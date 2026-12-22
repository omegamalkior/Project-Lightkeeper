# Completion storage check

Run with Python 3.12 from the repository root.

    python -I server/tests/test_completion_storage.py -v

The test isolates GateDb to avoid opening the default database. It only uses
disposable characters. The legacy store at 7c415f8 replaces the whole character
when add_avatar receives an existing ID. A synthetic partial replacement erased
the omitted completion fields. The only caller found on that revision creates
characters, so this is a storage hazard, not evidence of a live reset.

## Partial writes

Use completion_update.update_completion only with a transactional store and
an existing permanent completion record. The caller supplies a trusted role,
field and nested mapping of absolute nonnegative counts or boolean flags.
The helper preserves omitted fields and unknown siblings. It rejects unknown
paths and invalid leaf values. Never use it for event deltas, revocable goals,
current inventory, seasonal resets or untrusted input.

A repeated or older value is a no-op. On stale-write rejection, reopen and
revalidate the operation. Do not retry by replacing a character. An absent
transaction API causes a refusal before any write. The module has no production
caller in this branch and introduces no database fields.

## Verification

On 7c415f8 the merge test passed and the integration check reported a skip
after reproducing the legacy loss and checking the refusal. On the fork's
fixes/economy-save-safety storage at 058d257 both checks passed. Duplicate
creation was rejected. A partial claim update survived a fresh Python read,
a repeated update did nothing, and a stale writer could not erase the claim.
The second character remained separate. No game process was started.

## Still to verify in an integrated build

- Replay one qualifying event before and after restarting. Expect one counter
  increment. A distinct event reaching the threshold should unlock once.
- Discover two distinct items, remove one and reload. Check the collection
  view against history and the inventory view against current holdings.
- Complete the last requirement of a group. Repeat the claim after restart.
  Check for one grant and one score change, with the earned state still visible.

The fixture has no production schema. Snapshot tests do not exercise event
deduplication, unlock conditions, user interface refresh or game restarts.

## Unified profile integration

CompletionProfile wraps an existing player_state.Profile. Bind a role and a
trusted set of existing permanent record names. The apply method merges the
requested fields in one Profile.transact call. The read method returns detached
values from the loaded profile. Reopen the profile after a stale write.
No records are created and no default database is opened by this adapter.

    python -I -B server/tests/test_completion_profile.py -v

The integration test requires the unified profile implementation. It reports a
skip if player_state is absent. Against the local unified save implementation
the test verified all-or-nothing updates, simulated write failure, read isolation,
stale writer rejection, a fresh process read and duplicate or older snapshots.
The test uses synthetic fields. Neither the unified save implementation nor a
gameplay caller is included in this change.

## Published shared saves

Use SharedCompletion with progress.Profile from review/saves at 790bd0e.
This is a separate interface from the unpublished player_state experiment.
Supply an existing role and a trusted set of permanent section names. The
owner must initialize those sections and their fields before applying updates.
Use a stable receipt unique across the role's completion events. A successful
update stores the receipt and all changed sections together. A no-op does not
consume a new receipt. After a conflict, reopen and revalidate before retry.

This branch includes the shared library. From the repository root, run

    python -I -B server/tests/test_shared_completion.py -v

The combined storage suite passed 22 checks. Two checks skipped because
they require the experimental player_state module or the older transactional
character store. The shared library passed atomic updates, failure rollback,
stale writers, detached reads, role isolation and receipt replay in a fresh
Python process. The legacy replacement hazard is still reproducible in the
separate character store. The game runtime does not call this adapter or
display its values. No game restart was tested.
