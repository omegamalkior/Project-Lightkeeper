# Tutorial mission handoff

This integration is experimental. The main server still starts in Haven.
The mission adapter tested here implements a Haven quest, which does not
establish the identity of either opening mission.

## Integration boundary

Where a local mission session is constructed, the integration owner can use
`tutorial_mission.session_class(gate, mission, spec, introductory_keys)`
in place of `mission.session_class(gate, spec)`. The last argument maps
the M1 and M2 login steps to distinct, verified mission keys. An empty map
leaves ordinary missions alone. Never infer a binding from a title, a
cinematic, the order of files, a map entry or a movement update.

The wrapper delegates interaction validation to the mission implementation.
Only a durable final objective for the character's current stage advances
the checkpoint. If only the journal write survives, the next login with
the same mission recovers the stage before the first character list is
sent, without repeating the interaction or selecting a character.
The role screen remains a separate confirmation. No client message can
choose a stage through this adapter.

## Offline verification

Use Python 3.14 with the mission module from the personal fork's
`feature/ikora-acceptance` revision `d184acb`. From the tutorial checkout,
pass that checkout's server directory as the last argument.

```sh
python -I -B -c "import runpy,sys;sys.path.append(sys.argv.pop());runpy.run_path('server/test_tutorial.py',run_name='__main__')" ../mission-checkout/server
```

Confirm all 14 tests ran with no skips. Without the optional mission module,
the standalone suite runs eight checks and skips six integration tests.
Tests use disposable characters and synthetic objective definitions. They
exercise the mission code and server database without a running client.

## Before changing the default

The archived English login notifications distinguish M1 and M2 endings
from a failed prologue start. The first two are debug descriptions of
disconnect reasons. Test a reconnect at each boundary, including before
character selection. A disconnect alone does not confirm an objective.
The M2 campaign shortcut and the travel objective leading to Haven do
not identify the role-screen acknowledgement. Do not use a cinematic
ending, a character creation result or a generic login as that acknowledgement.

Verify the real mission bindings, entry and resume destinations, and
role-screen callback on a fresh offline character. Confirm that stopping
during dialogue or between saves restores the correct lesson after restart.
Verify that the final handoff enters normal play once. Until those checks
pass, keep the experimental path opt-in with `DRGATE_TUTORIAL=1`.
