# Upscaling: `--upscale` and `--render-option`

Both are off by default; without them the loader does nothing new.

```powershell
.\loader\run.ps1 --server 47000 --fullscreen --upscale sgsr-quality
.\loader\run.ps1 --server 47000 --render-option ScreenScale=0.8 --render-option EnableSGSR=on
```

`--upscale MODE` draws the world with fewer pixels and turns on the engine's own SGSR (Snapdragon GSR), which scales and
sharpens in one step. The HUD keeps the full size. The `fsr1-*` modes do the same, but the loader gives the driver AMD's
FSR 1 in the place of the SGSR shader. The `fsr3-*` modes put AMD's FSR 3.1 in the place of the engine's temporal scaler
(`docs/fsr3.md`). An unknown mode ends the loader with an error that lists the modes.

| Mode | `ScreenScale` | At 1920x1080 | Tried with the game |
|---|---|---|---|
| `sgsr-quality` | 0.6667 | 1280x720 | yes, with the same two values given through `--render-option` |
| `sgsr-balanced` | 0.6 | 1152x648 | yes, 11 s |
| `sgsr-performance` | 0.5 | 960x540 | yes, 11 s |
| `fsr1-quality` | 0.6667 | 1280x720 | yes, one run |
| `fsr1-balanced`, `fsr1-performance` | 0.6, 0.5 | 1152x648, 960x540 | yes, 11 s each |
| `fsr3-quality` | 0.6667 | 1280x720 | yes, two runs: `docs/fsr3.md` |
| `fsr3-balanced`, `fsr3-performance` | 0.6, 0.5 | 1152x648, 960x540 | yes, 11 s each |
| `fsr3-native` | 1 | 1920x1080: smooth edges only, costs more than normal | yes, 11 s: `docs/fsr3.md` |

`--sharpen` adds RCAS, the sharpening half of FSR 1, to the `fsr1-*` modes, and FSR 3.1's own to the `fsr3-*` ones. With FSR 1 it costs about five times more (below), so it
is off by default, and it has not been tried with the game. If the engine's shader is not the expected one, SGSR stays and the log says so.

`--render-option NAME=VALUE` (repeatable) sets any plain option of the engine's `RenderOptions`: a number, or `on`/`off`.
`NAME=?` only writes the value to the log, also when it changes. It is for tests. If a name is given twice, also through `--upscale`, the later one counts.

The GPU load of all modes, from one run, is in `docs/fsr3.md` ("All modes in one run").

`--upscale-next MODE` (repeatable) is for tests: each window message `WM_APP+65` goes on to the next of these modes, to compare several in one
run; `none` is the normal picture. The `fsr3-*` modes must come first, because FSR 3.1 follows what the game makes from
the start. SGSR and FSR 1 cannot be in the same run: the shader is replaced when it is made.

**State on 2026-12-25: tried with the game, five runs in Haven (below).** The options are accepted and stay, and the
internal size really changes. SGSR and our FSR 1 both work: FSR 1 has the cleaner edges, SGSR looks crisper and costs a bit
less. With the engine's own FSR options only the sharpening runs, not EASU.

## How the values get to the engine

Client 1.3.61482375, addresses in `libGame.so`.

- `MRender.SetRenderOption(name, value)` (`0x34ffbf0`) looks the name up in the description of `RenderOptions`
  (variable `0x81617a0`), makes text of the value with `__str__` and stores what the option's type reads from the text.
- The object is in the engine (variable `0x7ae0880`) at `+0xc0`. `ScreenScale` is one of its fields too, at `+0x14`.
- For each option the engine (`+0x7d0`) keeps a list of values with a priority and a tag, and the highest priority counts
  (`0x3500400`). `SetRenderOption` has priority 0. `SetRenderOptionByTag` (`0x34ff240`) gives its own, through
  `0x34ff630(manager, option, text, priority, tag)`, which needs no Python.
- The game's `RenderOption.py` sets its values again whenever a setting or the place changes. Ours has priority 255 and
  tag 250, so it should stay.

`render_options.c` finds that function by its code, not by its address. If the code is not there exactly once, it says so
and sets nothing. No code of the game is changed. The values go in on the main thread after the first picture, and the
log tells for each one:

```
render options: ScreenScale = 0.6667 accepted (float, was 1, now 0.6667)
render options: the engine has no option "..."
render options: the game changed ScreenScale; it no longer has the value 0.6667
```

"Accepted" means that the engine's object holds the value afterwards. It does not mean that something on the screen uses it.

## What the engine does with them

Read in the code; the runs below agree with it where they could tell:

| Option | Offset | Who reads it |
|---|---|---|
| `ScreenScale` | `0x14` | several places, among them the last pass, `TextureToScreen` |
| `EnableMergeAMDFSRSharpen` | `0x158` | `0x5b914c0`, for the last pass. Needs `ScreenScale` below 1 and no SGSR. Turns on the shader variant `MergeFSRSharpen`, whose constant `fsrCon0` is the one of RCAS (sharpness 0.5) |
| `EnableSGSR` | `0x134` | the same function. Needs `ScreenScale` below 1. Snapdragon GSR, which scales and sharpens in one step; wins over the FSR sharpening |
| `EnableTemporalUpsampling` | `0x25a` | `0x2e6bcf0`, only if the option at `+0` is off; also the constants of the frame |
| `EnableAMDFSR`, `EnableAMDFSREASU`, `EnableAMDFSRSharpen` | `0x150`-`0x152` | nobody found |

- **The scaling half of FSR 1 (EASU) does not run.** With all four FSR options accepted, no shader with `fsrCon1` was made.
  Its switch is the byte `+0x32b` of the last pass. `0x2cd6ef7` hands it to the shader as the variant `FSR`, and
  `0x2cd7cd3` fills `fsrCon0` to `fsrCon3` if it is on. It is set to 0 when the pass is made, and no other write was found.
- If that byte is on, `0x5b915e7` turns the sharpening in the same pass (`MergeFSRSharpen`) off.
- The shader for SGSR was not in the local caches before. After the run it is in `compiled.vlk` of the test copy, so the
  game gets variants that are missing. Where from was not looked at, nor whether it could get `FSR`.

## FSR 1 in the place of SGSR (`fsr1.c`, `loader/shaders/`)

FSR 1 is EASU (scaling) and then RCAS (sharpening). The code is AMD's own, unchanged (MIT, see `NOTICE.md`); `fsr1.frag` only
connects it to the resources of the SGSR shader. `loader/shaders/build.ps1` checks AMD's files, compiles and validates both
versions and writes `loader/src/fsr1_spv.h`. It is needed only after a change of the shader.

- The SGSR shader has one texture (set 1, binding 1, `SourceLinear0`), one block of 16 bytes (set 1, binding 0, `sgsrParam0`:
  width, height, 1/width, 1/height of the source), the texture coordinates at location 0 and one colour out. EASU needs no more.
- `fsr1.c` finds it in `vkCreateShaderModule` by the name `sgsrParam0`, checks exactly that interface and gives the driver
  ours. No memory of the game is changed. If the check fails or the driver refuses ours, the game's shader is used.
- `vk_watch.c` still counts the replaced shader as "SGSR"; the line "FSR 1 (...) takes the place of the SGSR shader" tells.
- RCAS needs the neighbours in the scaled picture, and SGSR and the HUD share one pass, so nothing can be put between them.
  With `--sharpen` the shader computes EASU five times instead.
- **Not used: the engine's EASU.** The loader would have to write `+0x32b` in the pass before each setup. The variant may not
  exist, and the engine then does not sharpen in that pass.

Measured without the game (`loader/tests/fsr1_image_test.c`, a pattern of our own, 1280x720 to 1920x1080, RX 5700 XT):

| Shader | PSNR against the full-size pattern | GPU time per picture |
|---|---|---|
| plain enlargement (bilinear) | 30.66 dB | 0.02 ms |
| SGSR | 31.55 dB | 0.04 ms |
| FSR 1, EASU | 33.76 dB | 0.18 ms |
| FSR 1, EASU and RCAS | 34.04 dB | 0.96 ms |

At 120 fps a picture has 8.3 ms. SGSR saved about 10 points of load, roughly 0.8 ms, so RCAS done this way would probably use
up the whole saving. EASU alone gives most of the quality for about 2 points. The pattern is only lines and edges, so this
does not say how the game looks. `fsr1_test.c` checks the replacement: the game's shader and valid ones are accepted, eight
wrong ones refused, and damaged code does not crash.

## Before a test with the game

The server reads the game files from `dump` in its own folder. Without it, it answers 404 for the patch list and the game stays
at "Network error: 1004" (one run on 2026-12-25 was lost to this; it says nothing about upscaling). Ask the server for the
patch list first. Use few captures: each one stops the game for about 0.63 s and pulls the average load down.

Not tried yet: `--sharpen`, all the `balanced` and `performance` modes, and FSR 1 in moving pictures (its only capture is a standing one).

## Runs with the game, 2026-12-25

Client 1.3.61482375, RX 5700 XT, 1920x1080 full screen at 120 Hz, local emulator, a copy of a save, one run of 132 s each.
Same taps, standing in Haven until 106 s, then `--walk 106,130`. Load is the 3D engine use of the game's process, sampled
every 2 s: standing at 94-104 s (5 samples), running at 108-128 s (9 or 10 samples). The load is the median, because some
samples fall in the stop of a capture; the averages given before (14.9 % for SGSR) were too low for that reason.

| Run | World drawn at | Seen in the passes | Load standing / running | Median frame | Detail |
|---|---|---|---|---|---|
| normal | 1920x1080 | none of the upscalers | 25.0 % / 24.3 % | 8.3 ms | 31.1, 34.0, 14.5 |
| `ScreenScale=0.6667` and the four FSR options (an earlier `fsr1-quality`, now removed) | 1280x720 | RCAS once per frame, EASU never | 15.8 % / 15.8 % | 8.3 ms | 21.0, 22.6, 9.5 |
| `ScreenScale=0.6667`, `EnableTSAA`, `EnableTemporalUpsampling` | 1280x720 | one more pass at 1920x1080 | 16.9 % / 16.7 % | 8.3 ms | 8.9, 9.7, 4.8 |
| `ScreenScale=0.6667`, `EnableSGSR` | 1280x720 | SGSR once per frame | 16.2 % / 16.1 % | 8.3 ms | 26.5, 30.0, 11.1 |
| `--upscale fsr1-quality` (EASU, `fsr1.c`) | 1280x720 | our shader once per frame, counted as SGSR | 17.3 % / 17.5 % | 8.3 ms | not measured with the same areas |

"Detail" is the standard deviation of a Laplacian over three areas of the standing picture. Sharpening raises it too, so it
is only a help next to looking at the pictures.

- All options were accepted, and none changed afterwards. No game reports and no crash. In the normal run the options could
  not be read: the length of a name was read as 64 bits, but it is 32 bits followed by the hash. Fixed before the second run.
- FSR mode: stair steps on diagonal edges and foliage, thin lines on the far stairs lost.
- Temporal: smooth edges but clearly blurred. No double images in the two moving pictures, which is not enough to rule out
  trails. `JitterOffset` read 0 at 20 s, before the world was loaded. Jitter and motion vectors were found later (`docs/fsr3.md`).
- SGSR: the cleanest edges of these three runs and closest to normal; some fine detail turns into blotches (hair, leaves).
- FSR 1 (EASU): the log says that it took the place of the SGSR shader, once in the whole run. Passes and sizes are those of the
  SGSR run, no game reports, no crash, no frame over 25 ms after 104 s. The colours match the normal picture; which texture the
  shader reads was not traced, only that the 1280x720 pictures are there.
- FSR 1 against SGSR, one standing picture each: diagonal stone edges are smooth where SGSR has small steps, and hair and leaves
  look more natural, without SGSR's blotches. It is softer, and SGSR seems crisper at first sight. Both lose the thin lines on
  the far stairs. Likeness to the normal picture where nothing moves (PSNR, SGSR / FSR 1): carved stone 34.4 / 36.3, floor
  35.5 / 37.5, steps 42.5 / 44.0, wall 43.0 / 43.2, far stairs 26.6 / 26.7 dB.
- The HUD is as sharp in all of them: it is drawn at 1920x1080 after the scaling.
- All runs sit at the limit of 120 fps, so there is no gain in fps to see on this PC. The load depends on the clock of the
  GPU, which was not recorded, so the saving is approximate.
- After loading (from 45 s) each run has exactly three frames over 40 ms, of 631 to 640 ms. They are the three `--capture-at`
  pictures: each ends within 1 ms of the line "captured to". **The test itself made them, not the game.** `capture()` waits for
  the GPU and then reads and writes the picture on the thread that presents. Which part is slow was not measured; the likely
  one is reading 8 MB byte by byte from memory that was not asked for as cached.

With `--perf`, `vk_watch.c` writes these to the log: render target sizes, passes per frame by size, and how often a pipeline
with the constants of EASU, RCAS or SGSR is bound.

## Test without the game

`loader/tests/render_options_test.c` runs the real code against a stand-in engine: the command line, a missing or double
match of the code, unknown options, values that the scripts set again, and an engine that refuses. From the repository root:

```powershell
clang loader/tests/render_options_test.c -o build/render_options_test.exe
.\build\render_options_test.exe
```
