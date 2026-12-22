# Completion storage check

Run from the repository root with Python 3.12.

    python -I server/tests/test_completion_storage.py -v

The check isolates GateDb from the module initialization that opens the default
database. It uses a temporary file and two synthetic characters. On the reviewed
main revision, writing an identical snapshot twice preserved the counter and
unlock flag, discovery history distinct from items held, and a claimed flag.
Two fresh Python processes read those fields before and after an unrelated
name update. The second character stayed separate. The existing reader emitted
a ResourceWarning because its input file is opened without a context manager.

GateDb.add_avatar replaces an entire character. A partial replacement can
discard omitted progress. Preserve existing fields when updating a character
and settle account versus character scope before choosing where progress lives.
The initial avatar properties in avatar_login do not forward arbitrary fields.

## Still to verify in an integrated build

- Replay one qualifying event before and after restarting. Expect one counter
  increment. A distinct event reaching the threshold should unlock once.
- Discover two distinct items, remove one and reload. Check the collection
  view against history and the inventory view against current holdings.
- Complete the last requirement of a group. Repeat the claim after restart.
  Check for one grant and one score change, with the earned state still visible.

The fixture has no production schema. Repeated snapshot writes do not exercise
event deduplication, unlock conditions, user interface refresh or game restarts.
