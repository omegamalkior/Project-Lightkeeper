# Frame generation

`--frame-generation`, off by default. AMD's frame interpolation (FidelityFX SDK 1.1.4) makes a picture between two of
the game, and the loader presents both. It needs a mode `--upscale fsr3-*`, which has the depth, the vectors and the picture without the interface.
AMD's own swapchain is not used, because it would take the place of the one that `vk_draw_size.c` and the repair of failed acquires (`docs/window.md`)
work with.

## When it is on (`loader/src/frame_gen_policy.h`)

Two pictures a frame hold the game at half the rate of the screen, and each frame is seen later. So it is only of use where the game makes fewer
frames than the screen shows, but at least 60:

- it starts after 2 s at 72 frames a second or more, below 92 % of the rate of the screen (110 at 120 Hz); 72 because making the pictures costs time;
- it stops below 57 for a second (or 50 for half a second). 57 and not 60, because at 120 Hz the game never makes more than 60 with it;
- it stops when the game could fill the screen by itself again;
- a start that does not hold for 5 s doubles the wait before the next one, up to a minute, and asks for more frames (5 % more than it had) for the next 3 minutes.
  That time doubles with each start in a row that fails, up to 48 minutes; another quality or size of the picture begins anew;
- it stops in menus, loads and without data from the upscaler. Menus are found by comparing 16 rows of the picture with and without the interface: less
  than 40 % equal is a menu (or the two have other colours, which only the game can tell);
- no made picture after a cut: another place, more than 3 m or 25 degrees in a frame, or 100 ms;
- never on a screen below 120 Hz, nor without FIFO.

`--frame-generation-always` is for tests: also where the game fills the screen. The log says when it goes on and off and why, and every 10 s the frames
made and shown. `--capture-at` also saves `frame_N_made.bmp` and `frame_N_scene.bmp` (without the interface).

## How it is shown (`loader/src/frame_gen.c`)

All on the thread and the queue of the game's present. The frame of the game is copied; the made picture goes into the image that the game acquired and is
presented; then one more image is acquired for the frame, and presented.

**Images must be presented in the order they were acquired in.** The first version acquired one more for the made picture and presented it before the
game's. No error, but 240 presents a second on a screen of 120 Hz: half of the pictures were never seen.

If something fails, the game's own present goes on as without it, and it stays off. If the copy of the frame itself cannot be submitted, the game is
told that its swapchain is out of date and makes a new one.

`loader/tests/frame_gen_test.c` checks all this with the loader's own window and Vulkan code in a small window, without the game: the rules alone; 60 frames and
120 pictures a second; a made picture 1.0 of 255 away from the true one; cuts, menus, slow and fast frames; with and without `--draw-size`; and with `--troubles` 8
changes of the window and three failures of the driver. No messages of the validation layer.

```powershell
cmake --build build/loader --target frame_gen_test
.\build\loader\frame_gen_test.exe
.\build\loader\frame_gen_test.exe --troubles
```

## In the game

2026-12-25, RX 5700 XT, 120 Hz, full screen 1920x1080, `fsr3-quality`, the emulator, three runs. Haven, with `--frame-generation-always`, because there the
game makes 120 frames a second by itself.

- 60 frames a second and 120 shown, standing and running in circles, none late in 10 s (0 of 601). Frame times: median 16.7 ms, 99 % 16.8 ms.
- The picture of the upscaler and the final one are equal in 82 to 84 % of the pixels, the rest being the interface: the colours are the same. One queue.
- Texts of the interface in the made pictures are the same as in the frame, pixel by pixel. Characters are whole. The outline of the character
  and the edges of the screen that come into view in a turn are a little dirty.
- Use of the card: 27 % against 25 % standing, 28 % against 27 % running. So 60 frames and 60 made ones cost no less than 120 frames of the game.
- Off by itself on the title screen (the game makes 60 there, below the 72) and in the menu (START), 1 s after it opens. No errors of the game.
- **A window made smaller in the middle of a run:** it stays off until the window has its first size again. The engine goes on drawing at the first
  size, so the picture without the interface is of another size than the window.
- `--capture-at` stops the game for 0.6 s for each picture; the first version took that for a slow game and went off, so the made ones were not saved.
- Not measured: the delay of the controls in the game. In the small window (below) it was 9 to 17 ms more. Not tried: the start by itself in a place with 72 to 110
  frames a second, 4K, places with fights.

KIexster also played it by hand, with it forced, without it, and in the normal mode drawing at 3840x2160 on the same screen, and saw nothing wrong. In the last
one it was ready (world 2560x1440, 327 MB) but did not start in the 24 s that the world was on the screen, as in the run at 4K below: the game filled the screen.

### By itself, drawing at 4K

2026-12-25, one run in Haven with `--frame-generation`, 3840x2160 shown on 1920x1080 at 120 Hz, the quality changed during the run:

| Quality | Frames a second | Card in use | Frame generation |
|---|---|---|---|
| `fsr3-quality` (world 2560x1440) | 120 | 85 % | off: the game fills the screen |
| `fsr3-native` (world 3840x2160), standing | 78 to 80 | 97 % | on by itself 1.9 s after the change, off 0.5 s later at 44 frames a second |
| `fsr3-native`, running | 74 to 77 | 97 % | off |
| `fsr3-quality` again | 120 | 89 % | off: the game fills the screen |

So the start by itself works, but it does not hold there: a frame took 12.5 ms with the card full, the made picture 7 ms more (below), and 60 frames a
second leave 16.7. By that sum the game needs about 103 frames a second without it at 4K on this card, and above 110 it is off as not needed. The 72 of the rule
fit 1080p (2 ms). The rule does not know the card, so it tries, and that costs half a second of fewer frames. The first version tried again every 3 minutes;
now it becomes rare (above; only tested without the game). Not seen in the game yet: a place where it starts by itself and stays on.

Window message `WM_APP+66` turns it off and on again, for comparisons.

## How evenly the pictures come (`loader/tests/pace_test.cpp`)

2026-12-25, RX 5700 XT, screen of 120 Hz, a small window, FIFO as in the game, no interpolation: only plain colours, and time spent by the processor or the
card in place of a game. With "two", each frame is presented twice, one after the other on the same thread and queue. 4 s per line. The time of a
picture is that of the fence of the acquire that gets its image back.

**This is not quite the time on the screen.** Windows composes a small window, and lets go of a picture when it has taken it. One frame of 10 ms gave
10.1 ms between two, which a screen of 120 Hz cannot show. So the lines at the full rate tell that no picture was missing or late; the one below it only
tells when the pictures were handed over; and the delay lacks what Windows adds.

| Case | Made / shown a second | Time between two pictures, median and worst | From the start of a frame until it is taken |
|---|---|---|---|
| one, light | 121 / 121 | 8.3 / 8.6 ms | 33 ms |
| two, light, 3 images | 60 / 121 | 8.3 / 8.6 ms | 42 ms |
| two, light, 4 images | 61 / 121 | 8.3 / 8.6 ms | 50 ms |
| two, 14 ms of processor, 4 images | 60 / 121 | 8.3 / 8.5 ms | 50 ms |
| two, 6 to 14 ms, now and then 12 more, 4 images | 60 / 121 | 8.3 / 14.3 ms, 2 of 417 late | 50 ms |
| two, 20 ms of processor, 4 images | 49 / 98 | in pairs: 0.1 and 20 ms | 61 ms |

- FIFO alone keeps the pace while the game makes 60 frames a second or more: no thread and no second queue are needed. It also holds the
  game at half the rate of the screen.
- Below that the two pictures are handed over together, so they cannot be spread evenly. How it looks on the screen was not measured. Either it is off
  when a frame takes longer than two refreshes, or the second picture needs a thread that holds it back.
- 9 to 17 ms more delay than without, and 3 images are enough. It does not count the interpolation itself, which is not measured yet.
- Not tested: full screen, the real load of the game, other screens.

```powershell
cmake --build build/loader --target pace_test
.\build\loader\pace_test.exe
```

## Three real frames

Of two sets of three consecutive frames saved from the game (`docs/fsr3.md`, 1280x720 to 1920x1080, while turning), the middle one was made from the
other two and compared with the true one. The first and the last are 21 pixels of movement apart, twice what two neighbours are. The vectors of the
moving objects were added up over both steps.

| Set | First again | Mix of both | Made |
|---|---|---|---|
| 0 | 22.2 dB, 8.9 % wrong | 23.6 dB, 6.2 % | 24.6 dB, 4.7 % |
| 1 | 24.1 dB, 6.9 % | 25.5 dB, 4.0 % | 28.6 dB, 1.7 % |

Characters and walls are whole; the edges of characters, where the background comes out from behind them, are a little dirty. In set 0 the camera did not
move evenly (0.05 and 0.17 m), so the true frame is not the one half way, and part of the difference is that.

## What is here

- `loader/fsr3/amd/`: 46 more files of the FidelityFX SDK 1.1.4 (MIT, `NOTICE.md`): optical flow and frame interpolation.
- `loader/fsr3/ffx_vk.cpp`, `ffx_vk.h`: the small Vulkan backend that was in `fsr3_vk.cpp`, now shared. New in it: buffers, copies and integer formats. The
  numbers of `fsr3_test` are the same as before.
- `loader/fsr3/framegen_vk.cpp`, `framegen_vk.h`: optical flow and interpolation on it. One call for each picture of the game.
- `loader/fsr3/FidelityFX/gpu/opticalflow/ffx_opticalflow_callbacks_hlsl.h`: ours and empty. AMD's code includes that header and uses nothing of it.
- `loader/shaders/build_fsr3.py` also writes `loader/fsr3/framegen_spv.h` (17 passes).
- In AMD's GLSL the only sampler of the interpolation is the linear one, at the place where its C++ puts the point one: `ffx_vk_start(linear_first)`.

## Quality, time and memory without the game (`loader/tests/framegen_test.cpp`)

RX 5700 XT, our own scene at 60 frames a second with a fixed interface on top, depth and vectors at 1280x720, picture 1920x1080. The made picture is
compared with the scene drawn at that very moment. "Wrong": pixels more than 40 of 255 away in some colour. Average of 12 pictures.

| Movement | World: last picture again | World: made | Interface, with the picture without it | Interface, without that picture |
|---|---|---|---|---|
| walk | 26.4 dB, 3.0 % wrong | 32.6 dB, 0.5 % | 44.0 dB, 0.0 % | 24.4 dB, 5.7 % |
| run sideways | 20.6 dB, 9.0 % | 30.9 dB, 0.8 % | 31.8 dB, 1.0 % | 23.2 dB, 3.9 % |
| turn 45 degrees a second | 19.5 dB, 12.6 % | 32.5 dB, 0.3 % | 30.3 dB, 1.3 % | 19.4 dB, 10.4 % |
| turn 180 degrees a second | 16.1 dB, 25.3 % | 28.9 dB, 1.6 % | 31.7 dB, 1.0 % | 17.8 dB, 16.7 % |

- **It needs the picture without the interface.** With it, texts are as sharp as the true ones (99 to 100 %); without it they break up and slide with
  the world in every turn, and are not readable.
- Labels that follow something of the world stay where the newer picture has them: they move at half the rate.
- Thin things in front of something far away (leaves) get edges that are not clean.
- Time on the card: 1.9 to 2.0 ms at 1080p, 6.8 to 7.5 ms at 4K (depth and vectors 2560x1440). Memory: 57 MB and 217 MB.
- **A cut to another place has to be told (`reset`).** AMD's detection compares how much of each brightness there is; between two places with alike
  colours it saw nothing, and the made picture was a mix of the two.
- No messages of the validation layer.

```powershell
cmake --build build/loader --target framegen_test
glslc loader/tests/fsr3_scene.comp -o build/scene.spv
.\build\loader\framegen_test.exe build\scene.spv OUTPUT_FOLDER 2560 1440 3840 2160
```
