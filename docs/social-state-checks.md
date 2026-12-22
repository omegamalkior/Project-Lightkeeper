# Social state across restarts

## Local social tool

Run from the repository root with Python 3. The example uses invented role
IDs and a new database in an existing local directory. Keep the database
outside version control. Use the same path across invocations. Never point
it at an existing character store. Read the invitation ID from the second
profile before joining (1 below assumes an empty database).

```sh
python server/social.py --db ../example-social.sqlite3 101 request 202
python server/social.py --db ../example-social.sqlite3 202 accept 101
python server/social.py --db ../example-social.sqlite3 101 create "Example"
python server/social.py --db ../example-social.sqlite3 101 invite 202
python server/social.py --db ../example-social.sqlite3 202 show
python server/social.py --db ../example-social.sqlite3 202 join 1
python server/social.py --db ../example-social.sqlite3 101 promote 202
python server/social.py --db ../example-social.sqlite3 202 show
```

The same operations are available as `social.perform(path, actor, action, arg)`.
IDs are positive decimal strings. Each successful call commits a transaction
and returns the acting profile's view. Invalid actions raise ValueError.
The tool trusts the operator to choose IDs and does not authenticate them
or look them up. It is for local use only. No game menu or server request
calls this tool yet. A future adapter must supply the actual acting role,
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

Run `python -B -m unittest discover -s server/tests -p test_social.py -v`.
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
