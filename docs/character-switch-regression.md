# Keep the active character and primary weapon in sync

## Reproduced offline

Combining the equipment login path from `fixes/persistent-equipment`
(`2bf6d4ab0`) with the reward override from `fixes/haven-dialogue`
(`82d289951`) can select character B while retaining character A's
primary weapon. This is a cross-branch regression case. Neither a
merged build nor visible client behavior was tested.

In `server/gate.py`, `avatar_login` reads the weapon using the initial
character before calling `area_create`. The wrapper in
`server/mission.py` then replaces the character in the outgoing
properties. The saved weapon lookup for B returns the expected value.
Rewriting saved equipment would address the wrong layer.

## Regression recipe

Use a disposable database and intercept avatar creation in memory.
Give one role two eligible characters A and B with distinct primary
weapons. Start on A. For each row, reopen the database in a fresh
process and compare the in-memory primary to the existing equipment
lookup for the role and the **final** outgoing character.

| Action before reload | Final character | Expected weapon | Observed weapon |
| --- | --- | --- | --- |
| Initial login | A | A's | A's |
| Complete the reward and select B | B | B's | A's |
| Deselect B | A | A's | A's |
| Simulate a failed save while selecting B | A | A's | A's |
| Select B again successfully | B | B's | A's |

Repeat with no weapon for B and a separate role carrying a third
weapon. Both B rows still returned A's weapon instead of empty.
The separate role retained its own weapon throughout.

## Integration contract

Resolve the eligible character once, including any reward override,
before looking up equipment. Use that decision for both the outgoing
character and the primary. Reuse the existing role and character
lookup. No second equipment store or save migration is needed for
this check. Verify weapon compatibility separately at grant time.

Keep a failed change from replacing the previous selection. Check
the same invariant when a temporary override expires. A client test
is still needed to validate the visible weapon and active abilities.
