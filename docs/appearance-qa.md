# Appearance QA: saved character versus active character

A saved character can retain a value that the active character never receives.
Use two checkpoints when testing a look: reopen the save, then inspect the
properties handed to the local actor. Confirm the visible result separately.

## Reproduced offline

The creation, database and login methods match in upstream `208db89` and
fork `7c415f8`. Isolated tests on two Windows hosts produced the same result.
The tests used disposable JSON files, a recording actor factory and no client,
network or real account.

1. In [gate.py](../server/gate.py), isolate `GateDb`, `cs_ReqCreateAvatar`
   and `avatar_login`. Use a new temporary database. Suppress map entry,
   replace outgoing calls with a recorder, and have `area_create` record its
   property dictionary and return a dummy actor ID.
2. Create A with nonzero body type, voice and pronoun values. Include two
   arbitrary fields named `qaAppearance` and `qaWeaponLook`. Create B without
   any of these fields. Reopen the database and select A, B, then A.
3. Compare the saved records with each actor dictionary. A retained the two
   markers on disk. B inherited neither. The three basic options reached A's
   actor and defaulted to zero for B. Neither marker reached either actor.
4. Change the playable character selector with A active. Only the character
   selector changed in the recorded properties. Restore it, edit the markers,
   save and reopen. Repeat after removing the markers. In both cases the actor
   properties matched the original A.

These markers are deliberately unknown fields. Their exclusion is a control,
not a defect or a proposal for client field names. Do not forward arbitrary
creation data to the actor. This test covers one initialization path. It does
not rule out client-local behavior or later updates.

## Next checks, in order

| Case | Acceptance test |
| --- | --- |
| Default and preview | Pick one eligible character and an already available look. Preview, cancel and reopen. The previous look and saved selection must agree. Test reset separately. |
| Commit and reload | Apply one supported change. Compare the selected value, saved record, active model and actual display after changing maps and restarting. Switch A to B and back. B keeps its own look. |
| Compatibility | Try an ineligible character and an incompatible item. Keep the last valid selection. Verify a missing visual falls back safely without deleting the saved choice. |
| Weapon copies | Use two copies of one definition and one unrelated weapon. Test single-copy application separately from explicit group application. Verify scope using stable IDs, including two items with similar display names. |
| Color presets | Cover an empty preset, save, cancelled overwrite and confirmed overwrite. Verify changing a color does not silently replace the underlying ornament. |

At each step compare equipment identities, gameplay stats and inventory before
and after. Use only disposable profiles and already available choices. Exclude
purchases and destructive operations. Record the first boundary that fails.

Start with one reversible appearance change. Establish which component owns
the selection and when the client reads it before adding persistence. If
server state is required, use a validated, typed selection and restore it
after the active character or weapon is resolved. Re-resolve the selected
weapon after a character override, before selecting its finish. Keep previews
temporary. Rendering, live switching and map transitions remain untested.
