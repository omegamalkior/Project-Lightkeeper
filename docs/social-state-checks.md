# Social state across restarts

## Optional Windows overlay

Install Python 3 with Tk and put its pythonw.exe on PATH. In PowerShell
set `$env:LIGHTKEEPER_ROLE = '101'` before using the normal loader/run.ps1
launch. Press F7 outside a text field to open Social above the loader
window. While typing, the field keeps the key. Use Escape or Close to
dismiss the panel. Holding F7 cannot reopen it. F8 stays available for
the PC controls mouse toggle.
To disable, remove the variable before the next launch.
Use windowed mode. Exclusive fullscreen and controller navigation are untested.

The operator chooses a local role ID. Use the stable avatar record key
(`roleid`), independent of the current world entity, character and loadout.
The panel reads that value at launch
and does not detect or authenticate the game character. To change roles,
close the panel and launch the loader with the new ID. Use invented IDs for
testing. Both profiles must use
the same checkout and runtime/social.sqlite3. Keep the database private.
With the local tool below, specify this same database to use the same world.

1. As 101, add 202 under Friends. Switch to 202 on a later launch and accept
   under Requests. Refresh reloads changes made by the other role.
2. As 101, create a clan, select 202 in Friends and invite them. As 202,
   join from Requests. Select a member under Clan to see permitted actions.
3. As owner, promote a deputy or transfer ownership. Click destructive
   actions twice to confirm. Editing the target, changing the selection or
   leaving the panel cancels confirmation. On focus return it checks the
   latest state. A failed refresh removes stale
   controls until Refresh succeeds. Closing the panel does not clear state.

The overlay is an original Windows tool. It shares the loader window's
ownership and uses the local store directly. It does not modify character
saves or connect to game services. The widget tests require an isolated
Windows session with LIGHTKEEPER_PANEL_TEST set to 1. To check integration,
verify that F7 opens just one panel when held, F8 still reaches PC controls
and both keys pass through with the role unset. Live gameplay presentation
remains unverified.

### Reopen and focus regression

On an isolated Windows desktop with Tk, run the following from the
repository root in a disposable shell.

```powershell
$env:LIGHTKEEPER_PANEL_TEST = '1'
python -I -B -m unittest discover -s server/tests -p 'test_social*.py' -v
```

Verify that no tests were skipped. The tests reopen both roles before
and after transfer, reject the wrong actor even with identical empty
lists, and exercise a stale Disband confirmation after a same-name clan
is recreated. Panel writes check the displayed role and state inside the
write transaction. If the view changed, review the fresh list and retry.
The separate social database adds a `social_revisions` table on first use.
It tracks changes per role and clan. A new request or membership with the
same IDs still needs a fresh decision, including after a restart. Run the
same version for all writers, since older tools cannot advance these
counters. Existing command-line callers can still perform an action
directly without a displayed view.

On Windows with Clang and the Windows SDK, run the shortcut test from the
repository root. It uses a message-only window and counts launch attempts
without starting another program.

```powershell
New-Item -ItemType Directory -Force build | Out-Null
clang -O2 -D_WIN32_WINNT=0x0A00 -DNTDDI_VERSION=0x0A000004 -DUNICODE -D_UNICODE loader/tests/social_shortcut_test.c -luser32 -lgdi32 -o build/social_shortcut_test.exe
if ($LASTEXITCODE) { throw "Shortcut test build failed" }
& ./build/social_shortcut_test.exe
```

Check that typing survives F7, the disabled shortcut and F8 follow normal
keyboard routing, and one fresh F7 press opens the panel exactly once.

The unit tests use withdrawn widgets. Test native focus separately with
an isolated owner window. Close Social while active and check that focus
returns to the owner. Activate another test window before closing Social
and check that it keeps focus. Do not bring a minimized owner forward.

## Local social tool

Run from the repository root with Python 3. The example uses invented role
IDs and a new database in an existing local directory. Keep the database
outside version control. Use the same path across invocations. Never point
it at an existing character store. Read the invitation ID from the second
profile before joining (1 below assumes an empty database).

```sh
python server/social_state.py --db ../example-social.sqlite3 101 request 202
python server/social_state.py --db ../example-social.sqlite3 202 accept 101
python server/social_state.py --db ../example-social.sqlite3 101 create "Example"
python server/social_state.py --db ../example-social.sqlite3 101 invite 202
python server/social_state.py --db ../example-social.sqlite3 202 show
python server/social_state.py --db ../example-social.sqlite3 202 join 1
python server/social_state.py --db ../example-social.sqlite3 101 promote 202
python server/social_state.py --db ../example-social.sqlite3 202 show
```

The same operations are available as `social_state.perform(path, actor, action, arg)`.
IDs are positive decimal strings. Each successful call commits a transaction
and returns the acting profile's view. Invalid actions raise ValueError.
The tool trusts the operator to choose IDs and does not authenticate them
or look them up. It is for local use only. The optional panel uses this API.
A future game account adapter must supply the actual acting role,
validate target existence and use one stable database path per world.

| Who | Allowed actions |
| --- | --- |
| Anyone | show, request, cancel an outgoing request, accept or decline an incoming request, remove a friend, block or unblock a role |
| No clan | create by name, join or reject by invited clan ID |
| Member | leave |
| Deputy | member actions, invite, revoke an invitation, kick an ordinary member |
| Owner | invite, revoke, kick, promote, demote, transfer ownership or disband. Transfer or disband before leaving. |

Blocking ends the friendship or pending request and cancels invitations
between the pair. Existing membership stays independent. Joining clears
other invitations. Demotion, departure and changes of owner invalidate
affected invitations. Each role belongs to at most one clan.

Run `python -I -B -m unittest discover -s server/tests -p test_social.py -v`.
The tests use disposable databases and launch separate Python processes
for persistence checks. They cover the relationships and ranks below.
Contribution tracking, messaging, payouts and live gameplay are outside
this tool's scope.

## Earlier character storage baseline

At 7c415f8, an isolated check of the character store in
`server/gate.py` saved two synthetic avatars. A second process reopened
both records by role ID and read an extra test field containing a pair of
IDs, two membership labels and two event IDs. After removal of the field
and another save, a third process found both avatars and no test field.

This exercises JSON retention only. The fixture supplied the relationship,
roles and events directly. No client, social operation or permission check
ran. In particular, a generated character name and a default public profile
timestamp cannot establish directory lookup or online presence.

## Acceptance checks for a future implementation

Use a fresh temporary store, two invented role IDs A and B, and a fixed
clock. Give both roles the same display name to catch name-based lookups.
Drive changes through the proposed operations and inspect state after
each restart without injecting expected values. These are proposed local
policies, subject to review.

| Action | Expected observation |
| --- | --- |
| A requests B. B declines, then accepts a fresh request twice. | One friendship visible from both profiles. No pending request. |
| A creates a group and invites B. B accepts, then attempts to remove A. | A remains owner and B remains a member. Denial changes no stored state. |
| Restart and replay the consumed invitation. | One group with two members, no pending invitation and no duplicate entry. |
| Record E1 for A and E2 for B. Replay E2 and restart. | Two distinct contributions, one per role. No payout is part of this test. |
| Transfer ownership to B. A leaves and submits E3. | B owns the group. E3 is rejected. The prior total remains two. A cannot see new group-only events. |
| Restart and open both profiles. | Friendship survives leaving the group. Membership and visibility agree with the previous step. |
| Remove the friendship and block A. A attempts a fresh request. | No request reaches B. Unblocking alone does not restore the friendship. |

Keep map presence, party invitations and persistent memberships separate.
Use identifiers alone for visibility checks. Do not use real contacts or
messages. Coordinate storage changes with the persistence owner before
adding any fields. Keep shared counters independent of reward issuance.
