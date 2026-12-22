# Social state across restarts

## Current evidence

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
