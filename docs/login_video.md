# Login video (CCLive)

From client **1.0.55905540**, 2026-12-22: the logs, the native code and the names and constants of the
launcher's scripts (`tools/pydump.py`; the bytecode was not disassembled). Java side in
`loader/src/cclive.c`. **The video is not played**: it is reported as finished.

## What the launcher does

- `PatcherUI.initCClive` (`LauncherMod/PatchUI.py`) asks for `Login/login_part1_in.mp4`, played once.
  In Java that is `SetEnableMediaCodec`, `SetLogEnable`, `SetLoopCount(1)` and
  `StartLiveWithLocalVideo("Video/Login/login_part1_in.mp4", ...)`. The integer it passes changes in
  every run and looks uninitialised; the meaning of the two booleans is not known.
- The player answers through `CCLive.OnNotify(String)` (`+0x3671ec0`), which hands the text to the
  script's callback.
- `firstVideoCallback` looks for `onPlayCompleted` in the text (`finish` and `Error` are among its
  constants too), closes the player and refers to `Login/login_part1_loop.mp4` with 999999 loops.
- `secondVideoCallback` looks for `open` and `buffer:100`. They probably make the picture visible, so the
  loader never sends them: there is no picture to show.

## What the loader does

- A video with a loop count of 1 gets `onPlayCompleted` 50 ms later, from a thread of its own.
- Any other loop count is accepted and nothing is reported. The launcher's still background stays.
- `StopLive` or another start cancels a report that has not been sent yet.

## Seen in a run

The launcher calls `StopLive` as soon as it gets the message. Before, that came about 11 seconds after
the start. It then did **not** ask for the looping video, and the reason is not known: the file may be
missing from this copy (`PatcherUI.playVideo` checks that it exists).

## To play it for real

Frames would go in through `NativeOnFrameRawData` (`+0x4ad21e0`) and `NativeOnGetSize`; neither has
been studied.
