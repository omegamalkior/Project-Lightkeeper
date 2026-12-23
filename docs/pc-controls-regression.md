# PC controls on focus loss

Windows regression review, 23 December 2026. -A

A left-button drag must finish as soon as the window loses focus. The operating system can clear capture before focus changes or deliver a capture notification afterward. Waiting for that notification leaves an active touch in the meantime. A late button-up can also release another control's capture.

The window now ends a drag once, marks it inactive before releasing capture and checks the capture owner. It releases held keys in virtual-key order. Scripted touches, the text field, resize controls and keyboard-driven touch mappings keep their existing interfaces.

## Reproduce on Windows x64

Use a developer shell with LLVM Clang, the Windows SDK and MSVC libraries at the repository root. The fixture calls the loader's window procedure and queue directly. It substitutes capture, text callbacks and the wake counter. It never creates a real window, connects to a controller or starts the device poller.

```powershell
$exe = Join-Path (Get-Location) ('pc-controls-' + [guid]::NewGuid() + '.exe')
clang -std=c17 -O2 -DNDEBUG -D_CRT_SECURE_NO_WARNINGS loader/tests/pc_controls_test.c -luser32 -lgdi32 -o $exe
if ($LASTEXITCODE) { throw 'Build failed' }
& $exe
if ($LASTEXITCODE) { throw 'Controls regression' }
& $exe omit-focus
if ($LASTEXITCODE -ne 1) { throw 'Missed the negative control' }
& $exe bench
if ($LASTEXITCODE) { throw 'Benchmark failed' }
```

The default mode checks the queue **before** sending delayed capture and key-up notifications. Both W and D must release once, the mouse must release at the last coordinates and no late event may add another release. The test also covers a reentrant capture notification, wheel input, sparse and adjacent keys, text-field ownership, four simultaneous contacts, resizing and simulated XInput snapshots. Checks remain enabled under `NDEBUG`.

The negative control deliberately omits the first focus message. It must detect zero releases at the boundary, even though three releases eventually arrive. Benchmark mode reports elapsed time, thread cycles and immediate completion for 32,768 drags per scenario.

## Check the queue and mixed-device handling separately

```powershell
& $exe pressure
& $exe mixed
```

These two integration checks need a queue that preserves room for releases. On the unmodified queue each returns 1. Both must return 0 after combining the fixes. The pressure check holds W and the mouse for 511 moves, checks key-first and mouse-first separately, then repeats with focus loss. Both explicit orders must preserve two presses and two releases in order. The focus case must finish before any later input. All three must drain the wake counter and stay at or below 512 entries.

The mixed check combines keyboard-driven walking, a mouse drag, two actions and a synthetic controller button and trigger. After 511 moves and focus loss the test explicitly submits a neutral pad snapshot. On both mains, all four touch releases, the button-up and the neutral trigger report were missing. With both changes, all four contacts lifted, both controller releases arrived and the queue peaked at 507 with no leftover events or wakeups.

## What changed

| Compared sources | Focus and four contacts | Both release orders under load | Focus under load |
| --- | --- | --- | --- |
| Official `e204c07f` and fork `b04fd378` | One mouse contact stayed down | Both releases lost, peak 513 | Both missing at focus loss |
| This window change alone | All four released immediately | Both releases lost, peak 513 | Queue still dropped both |
| Queue change alone | One mouse contact stayed down | Both delivered | Mouse release delayed |
| Both changes together | All four released immediately | Both delivered, peak 506 | Both delivered immediately |

The earlier controls branch `fd6decbd` contained a checklist only. The missing releases are now reproduced on current source. The queue change is an independent dependency. The paired run used the Movement queue from `ade24daa7576` with Git blob `388b9f053c68` in `loader/src/input.c`. To reproduce the pair, apply just this controls commit to a disposable checkout of that queue revision, compile as above and run all four cases plus the benchmark. The combined results were obtained from isolated copies of the affected sources. The fork's standard build does not automatically run this additional fixture.

Performance was mixed. Median time in nanoseconds per synthetic drag over nine interleaved runs on one Windows host is shown below. Each executable was built from the same test file and flags. The timing includes delivery and draining. The capture callbacks are simulated.

| Scenario | Official | Personal | Window fix | Queue alone | Both |
| --- | ---: | ---: | ---: | ---: | ---: |
| Focus loss | 648.0 | 516.5 | 399.8 | 755.1 | 379.3 |
| Focus loss with W and D held | 819.5 | 804.6 | 708.9 | 866.9 | 763.4 |
| Ordinary button release | 312.2 | 298.8 | 297.1 | 301.1 | 316.2 |

Searching for held keys uses a byte search over the Windows key-state array and clears only active entries. Median thread cycles for focus loss fell from 1,955 on official to 1,405 with the window fix. Ordinary releases varied slightly in both directions. Even the two mains, with identical input code, differed in wall time. In benchmark mode every corrected drag ended immediately even when the capture message arrived late. Machine load and use of mock events limit the timing comparison.

These checks cover software events. Physical controllers, Sony translation, gameplay, frame times and the real operating system's capture timing remain unverified.
