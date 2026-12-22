# Haven integration and developer index

**22 December 2026.** A fresh offline profile reached the title screen and the local subtitle panel connected. Dismissing the warning left the server field empty. No player creation or map-entry event followed. This is the first open step in the client journey. The same build and patch labels on another installation do not establish the same starting state.

This review fixes three handoffs. The trial adapter resolves the primary weapon for the character it actually sends to the client. A single validator determines eligibility for both login and mission XP. A versioned prompt can either advance dialogue or change the character for the next login. Choose one panel transport per checkout.

The default fork branch lacks the optional trial, equipment and XP implementations. The [shared code](../server/haven_state.py) and [unit tests](../server/tests/test_haven_state.py) live directly on this review branch. Small patches below connect the optional features on their own revisions. This review leaves the reserved gate and protocol files unchanged. Checking out this branch alone does not turn on those features.

## Reproduce the fixes

Run the standalone checks here with Python 3.14.

```powershell
python -IB -m unittest discover -s server/tests -v
```

Use a clean disposable checkout of **one** tested revision per row. Pick the matching patch. Each dialogue variant already includes a trial. The acceptance revision descends from the file-based dialogue branch, so applying both versions would duplicate the input and save paths.

| Target snapshot | Patch | Checked behavior |
| --- | --- | --- |
| [Shared panel](https://github.com/omegamalkior/Project-Lightkeeper/tree/82d2899514e8f8884883160697247eaa9bc4e73c) | [dialogue.patch](integration/dialogue.patch) | Versioned F8, checkpoint restoration, failed writes, previous profile selection and switching back |
| [Explicit acceptance](https://github.com/omegamalkior/Project-Lightkeeper/tree/e712fdd8d2c1008f261a04c2acf9b4ada795dee9) | [accepted-dialogue.patch](integration/accepted-dialogue.patch) | Accept once per role, finish each line, reject stale actions and restore the companion |
| [Team XP](https://github.com/omegamalkior/Project-Lightkeeper/tree/9e567795a99b9687b8acd294e445af0187726c6d) | [xp.patch](integration/xp.patch) | Validate against a trusted definition, credit a legacy completion once and preserve the per-role rate |
| [Equipment](https://github.com/omegamalkior/Project-Lightkeeper/tree/c52f6496564c57d14a4386a6ae727a9e924fd3cc) | [equipment-test.patch](integration/equipment-test.patch) | Include the XP module in the equipment fixture only when installed. The character correction is in each dialogue patch. |

For example, from this review checkout with an unused copy of the shared panel revision in a sibling directory, run the following. The copy step places one new source file in the disposable target. Keep the target free of real profiles.

```powershell
$target = (Resolve-Path ../trial-check).Path
$patch = (Resolve-Path docs/integration/dialogue.patch).Path
git -C $target apply --check --whitespace=error $patch
if ($LASTEXITCODE) { throw "Wrong target or conflicting work" }
$rules = Join-Path $target server/haven_state.py
if (Test-Path $rules) { throw "Use a fresh target" }
Copy-Item server/haven_state.py -Destination $rules
git -C $target apply --whitespace=error $patch
if ($LASTEXITCODE) { throw "Patch did not apply" }
python -IB -m unittest discover -s "$target/server/tests" -v
```

With the matching local data already present, set `LIGHTKEEPER_HAVEN_TRIAL` to its root and run **one** corresponding archive test. The shared panel uses `python -IB server/tests/test_haven_dialogue.py`. The acceptance build uses `python -IB server/tests/test_haven.py $env:LIGHTKEEPER_HAVEN_TRIAL`. Run these from the target. The test scripts use temporary saves. No archive files belong in the repository.

For a local build that already includes the shared panel, equipment, team XP and map entry, the [combined check](../tools/verify_haven_integration.py) accepts its server directory. It requires those features to be present and does not assemble branches or touch a player profile.

```powershell
python -IB tools/verify_haven_integration.py ../assembled/server
```

Only settle XP with the matching definition. In a combined trial, `team_xp.py --settle` requires the archive option or the trial environment variable. A normal save cannot infer completion from positive fields alone. Old valid records missing only the target can use the known target. Existing receipts prevent repeat grants. The local trial reward and XP values are provisional. They do not establish the original game's complete payout.

### Progress package handoff

The [progress package](https://github.com/omegamalkior/Project-Lightkeeper/tree/790bd0ed053cfbc182bff4d925a6fb0b227ec799/server/progress) owns a separate profile format. Keep its writer separate from the older trial database. When importing a known legacy completion, pass the existing claim status to the profile writer. A previous claim consumes the receipt without calling the credit callback. An explicitly unclaimed completion receives one credit. Never assume an unknown claim is unpaid. Do not run both writers against the same profile.

A separate [comparison test](../tools/verify_progress_handoff.py) creates temporary records and checks both validators. Run `python -IB tools/verify_progress_handoff.py ../progress-check/server` from the review checkout. The argument points to the server directory of the progress revision. This is a compatibility test. It does not migrate a profile.

## Evidence and next checks

| Scope | Observed result | Remaining check |
| --- | --- | --- |
| Shared rules | Six focused tests and two base format tests passed. A second Windows host checked legacy claims, save failure, replay and per-character selection. | Confirm the same data in the live HUD. Counts from different suites overlap. |
| Four target snapshots | Both trial scripts passed. The XP target passed 19 discovered tests and equipment passed 14. | Recheck the patch with the exact revision before applying it to newer work. |
| Earlier isolated combined checkout | The old implementation sent the new character with the starter weapon. The corrected checkout passed 38 regressions, four archive phases and a separate four-case restart check. | This is one locally assembled checkout. No combined branch was published. |
| Windows client | The loader rendered offline. Two silent local-server runs reached the selection warning. The second attached the panel and returned to the title screen after confirmation. | A fresh profile still needs a usable offline world selection. A successful HTTP reply alone did not populate the field. |

1. Reproduce an offline world selection on a clean profile. Require a visible selection, avatar creation, map entry and a controllable Haven HUD on the same build.
2. Reach a marker, confirm the correct objective and restart mid-conversation. Check the same location, line and active character. Exercise combat separately where the objective requires it.
3. Complete the mission once. Check the actual reward, primary slot and team progress in the client. Quit both processes, reopen the same disposable profile, switch characters and verify no second payout. Check an independent role as a control.

## Coverage

Each comparison pins the reviewed work relative to fork main at the time of review. A linked CI result covers that revision's own workflow. Some links point to a shared dependency where the named workstream has no standalone implementation. Local observations and review notes are labeled separately from playable behavior. Update these rows as evidence changes.

### Original workstreams

| Workstream | Comparison and CI | Verified evidence | Dependency or open check |
| --- | --- | --- | --- |
| Bug audit | [fixes/input-and-audio-queues](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...f3c0ae79afb2d8eb18f2aaf5544567787dbcf8e1) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51015984824) | Queue regressions and archive-read fixes are published. | Check the package actually used for each read before investigating a map crash. |
| Fork sync | [main](https://github.com/omegamalkior/Project-Lightkeeper/commit/7c415f891d9438bea9a546201b04fc92b9ff08aa) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51010376570) | The fork carries its own Windows workflow and tests. | Record the exact fork tip. Keep the sync branch independent of gameplay changes. |
| Build and CI | [main](https://github.com/omegamalkior/Project-Lightkeeper/commit/7c415f891d9438bea9a546201b04fc92b9ff08aa) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51010376570) | The workflow compiles the loader and runs offline checks. Branch-specific tests vary. | Keep archive-backed tests explicit. A successful build cannot demonstrate world entry. |
| Single mission | [review/one-shot](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...ebcbddd9a0c9baaa58331eb9efb91b047d4ea28d) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51015534422) | Stage diagnostics distinguish patch errors from the empty server picker. Matching version labels still gave a blank selection. | Get an actual avatar into Haven, then complete and repeat the trial after restart. |
| File preservation | [review/file-preservation](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...b9db47039dcb6ab5be0323ccf82810ec81128f53) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51014847453) | A local verifier distinguishes patch damage from absent files. | Validate the chosen installed revision without publishing or combining archives. |
| Mission and world checklist | [feature/ikora-acceptance](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...e712fdd8d2c1008f261a04c2acf9b4ada795dee9) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013929149) | One trial has an executable acceptance path. The wider mission list is an inventory. | Link further objectives to verified completion events and payouts. |
| Combat and AI | [feature/in-game-patrol](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...38e73fc71e9bb2009d086286f995c97d96abc17a) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013806170) | The opt-in patrol rejects a shot whose path misses the target. | Confirm a real hit changes health and advances the intended objective. |
| Inventory and equipment | [fixes/persistent-equipment](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...c52f6496564c57d14a4386a6ae727a9e924fd3cc) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51014718014) | Per-character primary selection survives reload. The integrated test reproduced a stale weapon before the fix. | Resolve the final character and check the matching weapon in the actual HUD. |
| World transitions | [fixes/map-specific-spawns](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...99c4f01c75464b1b140f8d3734a85809e9aedb8b) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51012448090) | Map-specific spawn tests pass. Unknown positions skip travel. | Record entry into a second area, return to Haven and verify checkpoint restoration. |
| NPCs and dialogue | [fixes/haven-dialogue](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...82d2899514e8f8884883160697247eaa9bc4e73c) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013443211) | The shared panel passed approach, resume, handoff and completion checks. | Choose one input owner. Verify proximity and one action per prompt on the client. |
| Progression and talents | [features/team-xp](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...9e567795a99b9687b8acd294e445af0187726c6d) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51014728451) | Offline receipts, XP carry and role isolation have tests. Avatar level remains separate. | Require the same completion validator for the trial and XP. Talent changes need independent coverage. |
| Co-op | [feature/haven-coop](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...f9555c9723603e8863d22de4aebc940c7c6615cc) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51012446919) | The fork has a Haven co-op experiment. Separate saves alone prove only isolation. | Demonstrate two simultaneous players and a shared objective without shared balances. |
| Economy and vendors | [feature/haven-fishing](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...e4c98489387cad1a51c73d1c035b06922584480b) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51012446947) | The isolated fishing and offer path persists a balance across reload. | Verify stock, inventory and balance together through a real vendor screen. |
| Cinematics | [review/cinematics](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...240bbd482ad3fa17bf9ffe8d65a3540bb9d9c825) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013930830) | Diagnostics distinguish missing login media from missing callbacks. | Check completion and skip each return player control once. |
| Events and scheduling | [feature/offline-event-scheduling](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...2a92b30b3957d33b46cbaaca09fd715c283d9878) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51011394064) | Local windows, rotations and entry persistence have an implementation. | Test expiry across a restart with one claim and one stock reset. |
| Native launcher | [review/launcher](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...f4bd42c3ffceed1fc314944db1043ef62a36a8c6) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013253411) | The launcher notes include a reproducible local port conflict. | Separate first frame, selectable server, active avatar and playable world timings. |
| Loot and rewards | [fixes/persistent-equipment](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...c52f6496564c57d14a4386a6ae727a9e924fd3cc) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51014718014) | The equipment branch separates retries from a deliberate swap. It covers one item type. | Verify a full reward transaction with bag capacity and replay after restart. |
| Movement and vehicles | [fixes/controller-releases](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...fb934ec382b4306abb870a334191c905ec9ee015) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51015785378) | A controller queue change preserves partial stick and trigger releases. A native vehicle ride remains unverified. | Check walk, stop, mount and dismount after map entry. |
| PC and controller input | [review/controls](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...fd6decbd4e0ad971e46d49a3ffd4cb845b98ee99) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013783860) | The review describes release handling and device gaps. | Verify focus changes and physical controller support in gameplay. |
| Save and reload | [review/saves](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...790bd0ed053cfbc182bff4d925a6fb0b227ec799) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51015511085) | The separate progress package stages a checkpoint, receipt and reward callback in one transaction. | Use one writer per profile. Check mission, weapon and XP together before and after process exit. |
| Menus and HUD | [feature/in-game-patrol](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...38e73fc71e9bb2009d086286f995c97d96abc17a) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013806170) | A related patrol can change health values. The title screen renders. | Observe the client health bar and reward UI against saved state. |

### Additional systems

| Workstream | Comparison and CI | Verified evidence | Dependency or open check |
| --- | --- | --- | --- |
| Audio | [review/audio](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...b374cb78732e11ecfce06ac59a8f58291026c6e2) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013214912) | A silent pre-mix measurement tool is available. | Confirm event-level callback coverage independently of output level. |
| Graphics | [review/graphics](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...b2e951a9c0e5e1c2a9ca33fa73736f2ae8b54ede) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013456500) | Capture validation documents two rendering configurations. | Recheck the HUD and targeting after reaching a world. |
| Objective scripting | Local observation | Local review identified journal fields and prerequisite checks. | Verify the objective identifier and test eligible and ineligible avatars. |
| Roster and switching | [review/roster](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...1827c14e033a11633925efbfa8e08a00e8fc8184) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51014704502) | The independent roster review describes the same stale weapon issue. | Keep the character presented to the player consistent with the equipment lookup. |
| Tutorial resume | [fixes/tutorial-resume](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...f8f5ef509e7472c7675c1725ad7a9c926aa2016e) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51014728344) | An opt-in route connects local completion and tutorial checkpoints. | Confirm role selection and the transition to free play before enabling by default. |
| Competitive modes | [review/pvp](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...83e477b548e0320ee5dbb57da94647ecde514c9d) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51014993924) | An offline match handler has isolated coverage. | Connect real combat events, player state and the results screen. |
| AI teammates | Local observation | A local checklist review is underway. No playable companion behavior was verified. | Demonstrate a companion following the player and contributing to an objective. |
| Display modes | Local observation | A local title screen was observed in the display test. | Verify HUD bounds and aiming alignment at each target aspect ratio. |
| Achievements | [review/achievements](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...331dd757756d9ed890aa48787af5e3880bc84cc7) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51015306473) | A transaction path preserves permanent completion fields. | Verify completion and reward state survive the same failed write. |
| Social and clans | [review/social](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...ca38f47821053ba785b3c4451ddef98a7375f264) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51014593108) | The developer notes cover two-profile social state and membership. | Verify consistent state from both players after reconnect. |
| Localization | [review/localization](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...84d19cbe87391c887fb361a5a28a70e610855513) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51014864622) | The loader can persist language choices. | Verify visible translations and text layout in gameplay. |
| Stability | [review/stability](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...9763629e8f480ca615ead72b393476849b65f167) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51012649033) | The documented checks cover worker cleanup and mapping capacity. | Repeat a full scene change and return while measuring resource use. |
| Version compatibility | [review/versions](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...cd23f903688664daebc8f1a8deaf59adea0922d7) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51012900044) | The compatibility notes separate package, patch and startup stages. | Keep the successful package and graphics settings paired with the tested loader. |
| Death and respawn | Local observation | An isolated patrol remained at zero health and stopped advancing its clock. | Confirm recovery on a clock that continues after defeat. |
| World interactions | Local observation | The timed trial advances near markers. Leaving or losing position interrupts progress. | Test a deliberate interaction independently of the proximity timer. |
| Appearance | Local observation | The appearance review has no confirmed in-world result. | Check cosmetics per character across switching and reloading. |

### Related comparisons

| Work | Comparison and CI | Scope |
| --- | --- | --- |
| Accepted trial base | [features/haven-dialogue](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...759c31367731fd2f32925340a44c793acf592f58) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013928998) | Earlier file-based trial. Already in the explicit acceptance branch. Use only one of the two dialogue transports. |
| Player level | [fixes/restore-avatar-level](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...feb7f755057dd573cb02445a67a01adb2010a633) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51012446455) | Restores the player entity level independently of team XP. |
| Safe transactions | [fixes/economy-save-safety](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...058d257bfc3fe6ea3fa760c298c1377e7d5328e7) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51012449298) | Use the staged write implementation to prevent a failed update from leaking into the next successful save. |
| Installed patch | [fixes/installed-patch](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...99fcf871dcf0e72bed9e807a1532e17882a12878) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51013443238) | Restore the matching graphics setting. A successful patch phase still precedes world selection. |
| Practice and damage | [feature/offline-practice-target](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...33bea25c8562214ff4e5b72621245809ea8bf65c) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51012448998) | Single-target fixture for the longer patrol path. |
| Patrol base | [feature/offline-enemy-patrol](https://github.com/omegamalkior/Project-Lightkeeper/compare/7c415f891d9438bea9a546201b04fc92b9ff08aa...bf92896403e988ba3f371c6b14172ebef3b40002) · [CI success](https://github.com/omegamalkior/Project-Lightkeeper/actions/runs/51012448223) | Linked patrol and damage checks below the opt-in map variant. |
