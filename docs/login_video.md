# Videos (CCLive)

The launcher's title video, the prologue's narrated intro and the other videos of the game go through one
Java class, `com.netease.messiah.CCLive`. The loader plays them: `loader/src/cclive.c` is the Java side and
`loader/src/video_player.c` the player. Studied on client **1.0.55905540** (the launcher) and **1.3.61482375** (the
rest); addresses are of the latter.

## How the engine plays a video

1. The script sets the loop count and asks for a file, such as `Video/Login/starmap_open.mp4`.
   `CCLiveManager`'s tick (`+0x3457f10`) starts it once two things hold: no video is running, and **no file is
   open**. It then opens the file in the game's packages and calls
   `StartLiveWithLocalVideo(path, int, boolean, boolean, json)`. The meaning of the numbers is not known.
2. The player reads the file through the engine: `NativeOnGetSize()`, `NativeOnRead(long pos, byte[] to,
   int offset, int length)` and `NativeOnClose()`.
3. Each picture goes to `NativeOnFrameRawData(y, yStride, u, uStride, v, vStride, width, height)` (`+0x35dc420`), the
   planes in direct ByteBuffers. The engine copies them, makes RGB with the **BT.601 full range** formula and
   updates its texture, on any thread.
4. Messages go to `OnNotify(String)`; the scripts search the text for words.

| Word | Who looks for it |
|---|---|
| `prepare`, `buffer`, `finish`, `error`, `save:` | the game on Android (`CCLiveMsgCls`); on Windows it looks for `onPlayPrepare`, `onPlayCompleted`... |
| `onPlayCompleted` | the launcher, at the end of the first title video |
| `open`, `buffer:100` | the launcher, for the looping one |

If no message comes for 10 seconds, the game takes the video for finished (`VideoEndGuarantee`).

## What the loader does

- It reads the whole file and closes it at once. Before, nothing closed it, so **after the title video no
  other could start**: the looping title video never came and the intro of the prologue stayed black.
- Media Foundation decodes it (H.264 and whatever else Windows can). It is looked up at run time, since the N
  editions of Windows lack it. Without it, or if a file cannot be decoded, the video is reported as finished.
- Pictures are shown by the clock and skipped if they are over 100 ms late. Sound goes to waveOut from a
  thread of its own. Colours are converted from the usual BT.709 or BT.601 studio range.
- `StopLive` or another start ends the video that is playing.

Seen in a run: `login_part1_in.mp4` (2500x1080, 4 s) and `login_part1_loop.mp4` (10 s, looping) on the
title, and `starmap_open.mp4` (1920x1080, 119.55 s, with sound): 3586 pictures, none skipped.
