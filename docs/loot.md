# Retry-safe rewards and a Haven chest

This branch contains two reward producers, a one-chest controller, an optional
Windows HUD and offline tests. The host supplies the active role, movement
events and save writer. The stock server on main does not supply those hooks.
No automatic grants, save migration or changes to the gate are included.

## Keep equipment selections on retry

An older combined build selected an existing weapon when the same award was
replayed. Collecting A, then B, then retrying A could switch the player back
to A. At an award site that already has a trusted local primary weapon writer,
call the following after checking character eligibility.

~~~python
from loot import grant_primary_once

created = grant_primary_once(db, role_id, character_id, copy_id, definition)
~~~

The copy ID identifies one award throughout its life. Distinct copies of the
same definition need different IDs. A replay returns False before the old
grant-and-equip handler can change the current selection. A conflicting
definition fails. Continue to use the equipment handler for intentional swaps.
The storage provider must serialize writes and reject stale snapshots.

## Connect the chest

The server should keep one Visit per active local player. Create or replace it
when the role, avatar or space changes. Update last_seen from the server's
monotonic clock. Set chest_position and chest_seen only from a validated,
absolute position update for that avatar. Clear the position on invalidation
and remove disconnected players. Keep the same Visit object between updates.

~~~python
from haven_chest import Visit, open_chest
from loot import TeamRewards

visits = {}
panel = open_chest(TeamRewards(db), visits, port)
# When an avatar enters a space
visits[player] = Visit(str(role), avatar_id, space, now, 0.0, None)
# On a validated position update
visit = visits[player]
visit.last_seen = visit.chest_seen = now
visit.chest_position = xyz
~~~

Run panel.run() as an asyncio task for the lifetime of that local server.
Cancel and await the task at shutdown. On Windows, set
LIGHTKEEPER_HAVEN_CHEST=1 for the loader and use --server with that same
local port. Start the host first. The control stays hidden without a fresh
position in Haven or if more than one active player could own it.
Click the chest or press F9. The control sends only the displayed prompt
version. The host checks eligibility again and chooses the payout.

The graphic, four-unit radius at the default landing, and 100 Team XP are
local trial choices. The panel is a game-window overlay. There is no native
3D prop, inventory item, original loot table or inferred drop probability.

## Choose one save provider

* TeamRewards(db) uses the combined build's existing role list and
  award_team_xp writer. XP and the receipt chest:haven:arrival share a save.
* ProfileRewards(profile, credit) works with the separate review/saves
  progress library. Use a registered role. The synchronous credit(draft,
  amount) callback must stage XP only in that draft and return True.
  apply_once commits the credit, amount and receipt together.

Use only one provider for a profile. Never credit a second save from inside
an edit callback. On a stale writer, reopen and revalidate before retrying.
After a restart the control displays the stored amount, even if the local
balance setting changes later.

## Reproduce the checks

Run the isolated fixture suite from the repository root.

    python -I -B server/tests/test_loot.py -v

For real file replacement across three processes, also supply the server
directory of a separate checkout of review/saves. This creates a disposable
profile, interrupts a write, retries, then reopens twice and replays the claim.
After each process exits, the parent reopens the profile, checks both roles
and compares the complete file with the first successful save. A launch
that produces no save or rewrites the profile on startup fails the check.

    python -I -B server/tests/loot_restart.py ../saves/server

The combined build was also exercised separately with synthetic position
packets, two roles, a changed playable character, a lost confirmation,
a stale writer and a hidden Windows control. The native game client
stopped at server selection. A real in-world claim remains unverified.
