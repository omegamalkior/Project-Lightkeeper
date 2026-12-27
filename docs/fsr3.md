# FSR 3.1 (AMD) as an upscaler

State: `--upscale fsr3-*` (off by default) works in the game: `fsr3-quality` in two runs, the other three for 11 seconds each in one run.
`fsr3-quality` **does not save GPU load** (below), and `fsr3-native` costs more than the normal picture. Frame generation: `docs/frame_generation.md`.
Why FSR 3.1 and what the engine offers: `docs/upscaling.md`.

## What is here

- `loader/fsr3/amd/`: AMD's code from the FidelityFX SDK 1.1.4 (MIT, `NOTICE.md`), only the files that are used.
- `loader/fsr3/fsr3_vk.cpp`, `fsr3_vk.h` and `ffx_vk.cpp`: the upscaler on a small Vulkan backend of our own under AMD's `ffx_fsr3upscaler.cpp`. AMD's backend serves
  all its effects and wants its own shader compiler; ours has the few things this effect uses. It works on a device that
  belongs to somebody else (the game's).
- `loader/shaders/build_fsr3.py`: compiles AMD's nine passes with `glslc`, checks them with `spirv-val` and writes
  `loader/fsr3/fsr3_spv.h` with the bindings by name. One variant: colour after tone mapping, depth with near = 1, vectors at
  the size of the world and without jitter.
- `loader/tests/fsr3_test.cpp`, `fsr3_scene.comp`: the test below. `cmake --build build/loader --target fsr3_test`.

## Conventions, checked with the test

- Jitter in pixels of the world: the point seen at the centre of pixel p is `p + 0.5 - jitter`. With the sign turned: -6 dB.
- Vectors are "where it was minus where it is". With the sign turned -5 dB in movement, without vectors -7 dB.
- A new scene needs `reset`.

## Measured without the game

RX 5700 XT, 1280x720 to 1920x1080, 160 frames of a scene of our own (thin wires, a fence, leaves, bricks, a turning fan, a moving
ball), against the same scene at 1920x1080 with 64 samples per pixel. PSNR in dB, average of the last 16 frames of each part.
"4x" means that the 1280x720 picture had 4 samples per pixel, which is better than the game's SMAA: the best case for scalers
that see one frame only.

| Scaler | Still | Camera moves | Only objects move | GPU time |
|---|---|---|---|---|
| drawn at 1920x1080, no antialiasing | 30.4 | 30.3 | 30.3 | - |
| SGSR | 26.3 | 26.2 | 26.2 | 0.06 ms |
| SGSR, 4x | 28.0 | 27.9 | 27.9 | 0.06 ms |
| FSR 1 (EASU) | 27.4 | 27.2 | 27.2 | 0.17 ms |
| FSR 1 (EASU), 4x | 29.0 | 29.0 | 29.0 | 0.17 ms |
| the engine's temporal scaler | 19.8 to 28.2 | 21.8 to 26.9 | 21.8 to 27.5 | 0.15 ms |
| FSR 3.1 | 32.5 | 28.9 | 30.8 | 0.88 ms |
| FSR 3.1 with sharpening 0.5 | **33.2** | **29.2** | **31.3** | 0.95 ms |
| FSR 3.1 with the game's 4 jitter positions | 31.1 | 28.8 | 30.3 | 0.88 ms |

- The gain is large in a still picture and small while the whole picture moves: there it is level with FSR 1 on a perfectly
  smoothed input, and about 1.7 dB better than FSR 1 on the same input.
- FSR 3.1 costs about 0.7 ms more than FSR 1. At 120 fps a frame has 8.3 ms.
- AMD recommends 18 jitter positions at this scale; the game has 4. That costs about 1.4 dB in a still picture, less in movement.
- With validation on, AMD's `luma_instability` pass names the format rgba8 for a texture that its own C++ makes as RGBA16F.
  `build_fsr3.py` compiles it with rgba16f; the pictures are the same on this GPU.
- The engine's scaler was run locally with the game's own shader (not in the repository). Its three blend settings were not read
  from the game, so nine combinations were tried; the range is what they gave. The ones that keep the picture calm are the
  blurry ones. It reads the new frame with a plain bilinear filter and does not take the jitter out, which fits the blur seen in
  the game.

## Finding the game's textures (`--dump-frame SEC`, `loader/src/frame_dump.c`)

Seen in the runs of 2026-12-25 (`EnableTemporalUpsampling`, SMAA off): the engine's temporal scaler
is one draw at 1920x1080 right after tone mapping, and the vectors have a pass of their own at 1280x720 (R16G16F and D32S8) that
only moving objects write. So everything FSR 3.1 needs can be found from these two passes:

| Needed | Where |
|---|---|
| colour | the scaler's set 1, binding 1 (`sScreenSampler`) |
| depth, near = 1 | the depth attachment of the pass of the vectors |
| vectors of objects | the first attachment of that pass; 9 or more means "not a moving object" |
| vectors of the camera | from the scaler's constants: `CameraPos`, `vWBasisX/Y/Z`, `lastViewProjTex` and binding 4, the distance |
| jitter | the constants, `cJitterSamples` |
| output | the first attachment of the scaler's pass |

- The scaler is known by the names in its shader; images, views, passes and descriptor sets are followed from their creation
  (`vk_follow.c`, shared with `fsr3_game.c`). Render targets are made with "can be copied" added, only with these options.
- After SEC seconds (repeatable, up to 4 times) it copies these pictures of three frames in a row to `runtime/frames`. They are
  pictures of the game: they stay on the user's computer.
- `python -I tools/check_vectors.py runtime/frames/0.json` looks every pixel up in the frame before it, with several readings of the
  vectors and the jitter (sign, axis, with or without the camera). The right reading gives the smallest difference. It also gives
  the angle of the lens and the near and far planes, which FSR 3.1 asks for. The camera must be moving.
- `loader/tests/frame_dump_test.cpp` draws our scene with the same passes and checks all of it without the game
  (`--target frame_dump_test`): the tool finds the right reading, 60 degrees, near 0.1 and far 500, as drawn, and Vulkan's
  validation layer has no complaints.

### Read from the game (2026-12-25, `ScreenScale=0.6667`, two times three frames in a row, the player running)

- The vectors, the jitter and the camera read as in the table in the four pairs of frames: the tool says OK. The vectors of
  objects are the whole movement (camera included), in texture coordinates, was minus is, without jitter.
- The distance goes along the view and is 1 at the far plane: 1500 units. Near is 0.04, the angle 62.5 degrees.
- Moving objects cover 7.5 to 8.3 % of the pixels. The rest has the value 10.
- The engine's blend settings: 0.999 and 0.001, and 0.671 for the still picture.
- `TAASamples` is 4. The type `ETAASamples` also has `8X` and `16X`.
- No image can be written by compute shaders. The output alternates between two images, B10G11R11 like the colour.

## In the game (`loader/src/fsr3_game.c`)

| Mode | Scale | At 1920x1080 | Tested in the game |
|---|---|---|---|
| `fsr3-quality` | 0.6667 | 1280x720 | yes, one run |
| `fsr3-balanced` | 0.6 | 1152x648 | yes, 11 s |
| `fsr3-performance` | 0.5 | 960x540, see below | yes, 11 s |
| `fsr3-native` | 1 | 1920x1080 | yes, 11 s |

A mode sets `EnableTSAA`, `EnableTemporalUpsampling` and `EnableVBuffer` on, `EnableSMAA` and `EnableSGSR` off, `JitterOffset` 0.25 and
`TAASamples` 16X, so the engine makes everything for its temporal scaler. Then, per frame:

1. After the pass of the vectors, they are copied: the engine may use that image for something else later.
2. The scaler's one draw is left out.
3. When its pass ends, `fsr3_inputs.comp` joins the vectors of the camera and of objects, and makes depth with near = 1 from the distance.
4. FSR 3.1 runs, into an image of our own, which is copied to the pass's target. The HUD is drawn later, at full size, as before.
5. What the engine had bound for compute is bound again.

With `fsr3-performance` the output is not 1920x1080 but 1632x918, which the engine then enlarges, so it is softer than it could be: for its
temporal scaler the engine makes a target of at most 1.7 times the world's size (`0x4da4e26`). Seen in the game too. At 0.6 and above the limit
does not count. It is a constant in the game's code, so it stays as it is.

`--sharpen` adds RCAS at 0.5. The history is dropped at the start, after half a second without a frame, and when the camera jumps
more than 10 units.

The jitter must be known when the commands are recorded, so the constants are read where the game has them mapped. That they were
already complete then is checked: for the first 300 frames the GPU copies the jitter that it really gets, and it is compared 16 frames
later. In the run with the game all of them were right.

### When something does not fit

- One frame (sizes, an image or constants that are not as expected): the engine's own scaler draws it.
- From the start or for good: `EnableTSAA`, `EnableTemporalUpsampling` and `EnableVBuffer` go off, `EnableSMAA` and `EnableSGSR` on, and FSR 1 scales
  from the same size (`docs/upscaling.md`). The log says `render options: FSR 1 in the place of FSR 3.1 (...)`. `fsr3-native` goes back to the normal picture instead: the same options with
  the values the game had (SMAA on, SGSR off). It happens on the game's main thread. Before, that thread looked only when some input
  came, so the fall-back waited for a key or a touch. With a failure forced in a test build, FSR 1 was on 21 ms later, without input. The reasons: the GPU lacks the storage
  formats, FSR 3.1 cannot be made or reports an error, the engine's scaler does not fit for 600 frames, the constants change after
  being read 5 times, or the loader was built without a C++ compiler.
- Not noticed: a client whose temporal scaler has other names. Then the engine's own scaler stays.

### `fsr3-native`: only smooth edges

The world is drawn at the full size, and FSR 3.1 takes the place of SMAA. It costs more than the normal picture and saves nothing. AMD asks for
8 jitter positions times the square of the scale, so this mode sets `TAASamples` 8X; 16 positions measured the same.

Does the engine run its temporal scaler when nothing is scaled? Yes, by its code (client 1.3.61482375) and in the game, where FSR 3.1 ran from 1920x1080 to 1920x1080:

- `0x2e6bcf0` says whether the upsampling is on: the option at `+0` off and `EnableTemporalUpsampling` on. The scale is not looked at.
- `0x4da4dc0` builds the pass. It notes whether `ScreenScale` is below 1, but with the upsampling on it takes the same path without asking for
  that. The target then has the size of the window. The pass itself (`0x4d82990`) does not read that note.
- `0x4d7647d` turns the pass on with `0x2e6bd00`, which reads `EnableTSAA` and others, not the scale.
- `0x2e6b980` makes the jitter. With the upsampling on it is a Halton series of `TAASamples` positions, whatever the scale.

If the pass does not come after all, the log lacks `fsr3: FSR 3.1 in the place of the engine's scaler`, and the picture has no smooth edges, because
SMAA is off.

Measured with our scene as above, RX 5700 XT, 1920x1080. SMAA was not measured, as it is not in the repository: it works on a picture with one
sample per pixel, so expect it between the first two rows.

| Picture | Still | Camera moves | Only objects move | GPU time |
|---|---|---|---|---|
| 1 sample per pixel | 30.4 | 30.3 | 30.3 | - |
| 4 samples per pixel | 37.4 | 37.3 | 37.4 | - |
| `fsr3-native` | **37.9** | 32.4 | 36.2 | 1.41 ms |
| `fsr3-native`, sharpening 0.5 | 36.5 | 32.4 | 35.9 | 1.48 ms |
| `fsr3-quality`, for comparison | 32.5 | 28.9 | 30.8 | 0.89 ms |

Still, it is as good as 4 samples per pixel; while the camera moves it is softer. 1.41 ms is 17 % of a frame at 120 fps.

### All modes in one run

2026-12-25, Haven, 1920x1080, RX 5700 XT, screen of 120 Hz, 11 s per mode. GPU load of the game (3D engine), average of 2 to 5 readings of one second:

| Mode | World to output | Standing | Running | Place |
|---|---|---|---|---|
| `fsr3-native` | 1920x1080 to 1920x1080 | 41 % | 40 % | A |
| `fsr3-quality` | 1280x720 to 1920x1080 | 26 % | 27 % | B |
| `fsr3-balanced` | 1152x648 to 1920x1080 | 24 % | 24 % | C |
| `fsr3-performance` | 960x540 to 1632x918 | 22 % | 22 % | D |
| `fsr1-performance` | 960x540 to 1920x1080 | 17 % | 17 % | E |
| `fsr1-balanced` | 1152x648 to 1920x1080 | 19 % | 19 % | E |
| `sgsr-balanced` | 1152x648 to 1920x1080 | 18 % | 17 % | E |
| `sgsr-performance` | 960x540 to 1920x1080 | 15 % | 15 % | E |
| normal | 1920x1080 | 28 % | 28 % | E |

- All ran at 120 fps, the limit of the screen, apart from one frame of about 0.65 s when a picture was saved. The HUD kept the full size.
- The character did not come back to the same place, so only the rows with the same letter compare exactly. At place A the normal picture took
  about 25 % in an earlier run, so `fsr3-native` costs about 16 points more.
- At place E, FSR 1 has clean but soft edges, and at 0.5 it loses fine detail. SGSR is crisper, with visible steps on slanted edges, more so
  at 0.5. The normal picture has more detail than all four. The FSR 3.1 modes were not compared with it at the same place.
- `fsr1-performance` was reached through the forced fall-back. SGSR and FSR 1 were in one run thanks to a test build that keeps both shaders.
- Not measured: ghosting in fast movement, fights, other places, other graphics cards.

### Tested without the game

- `frame_dump_test` with `FSR3=1`: our scene through all of it, at the four sizes, and with the size changing while it runs, no complaint of the validation layer. With `FSR3=late`
  the constants change after the draw, and it goes over to FSR 1. `render_options_test` checks the options of both ways.
- `REPLAY=FILE`: the frames saved from the game, back and forth, 40 frames, so that the history fills. Edges and fine detail are cleaner than
  with the engine's scaler, and less jagged than with FSR 1 on the same frames. Those frames have no SMAA, so this is worse for FSR 1
  than the game is. In the frames in their real order the player is clean; backwards the vectors of objects are only approximate.

### Run with the game, 2026-12-25

`fsr3-quality`, RX 5700 XT, 1920x1080 at 120 Hz, the same taps, save and walk as the runs in `docs/upscaling.md`.

| Run | Load standing / running | Frames per second |
|---|---|---|
| normal, 1920x1080 | 25.0 % / 24.3 % | 120 (the limit) |
| SGSR | 16.2 % / 16.1 % | 120 |
| FSR 1 | 17.3 % / 17.5 % | 120 |
| FSR 3.1 | 26.0 % / 26.3 % (averages) | 120 |

- FSR 3.1 stayed from the first frame of the world (35.9 s) to the end: no frame left to the engine's scaler, no error, no game
  report. All seven options were accepted, `TAASamples` 16X too. The only frames over 40 ms after loading are the five captures.
- **The load is that of drawing at 1920x1080.** Compared with FSR 1 it is about 9 points more, some 0.7 ms at 120 fps, as measured in our
  own program. That cost is fixed, and Haven is light to draw. A heavier scene, or a higher resolution, may still gain; not measured.
  The clock of the GPU was not recorded.
- Standing: the smoothest edges of the three scalers and natural hair, more detail in leaves and flowers than FSR 1, without SGSR's
  steps and blotches. Softer than SGSR and than the normal picture, which is still the best. The thin lines on the far stairs are lost
  in all three.
- Running: no trails behind the player in two times three frames in a row nor in two captures. The walk does not end at the same place in
  every run, so the running pictures are not of the same view, and there is none with FSR 1.
- The HUD is as sharp as without scaling. The pond and the waterfall look normal in one picture; their movement was not judged.
- Not seen: particles, combat, menus over the world, teleports, and the change of scene itself (the first capture is 4 s after it).
