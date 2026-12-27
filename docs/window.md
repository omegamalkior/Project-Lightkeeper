# Window handling

The loader starts in a resizable 1280x720 window by default. `--width` and `--height` select a
different initial client size, while `--fullscreen` starts in borderless fullscreen on the current
monitor. Alt+Enter switches between the saved window placement and borderless fullscreen.

The process uses per-monitor DPI awareness v2. A DPI change applies Windows' suggested window
rectangle, keeping the client area sharp when the window moves between monitors.

On a non-zero client-size change, `window.c` updates the dimensions returned by
`ANativeWindow_getWidth` and `ANativeWindow_getHeight`; minimized windows retain the last usable
size. The activity thread then delivers `onNativeWindowResized`. The Vulkan bridge reports an old
swapchain as `VK_ERROR_OUT_OF_DATE_KHR` when its extent differs from the current client area, and
uses the new client extent when the engine creates its replacement swapchain.

## Drawing at another size than that of the window

`--draw-size WxH` (from 320x180 to 7680x4320) makes the game draw at that size, and fits the picture to the window: 4K on
a screen of 1920x1080 for a sharper picture, or less than the screen has for a lighter one. If the shape is another one there are
black bars. Without `--width` and `--height` the window gets the shape of the picture, as large as fits on the screen.

- A swapchain of Windows always has the size of the window. So `vk_draw_size.c` gives the game images of its own as those
  of the swapchain, and at every present copies the picture into the real image, with a linear filter: at exactly half
  the size (4K to 1080p) every pixel is the average of four.
- `ANativeWindow_getWidth` and `_getHeight` and the surface tell the game the size that it draws. Touches, the mouse and
  the wheel are changed from the window to the picture (`in_game` in `window.c`). `--tap` counts in the picture, and
  `--capture-frame` saves it, before it is made smaller.
- The modes of `--upscale` are a part of this size: `fsr3-quality` at 3840x2160 draws the world at 2560x1440.
- With the same size as the window nothing is copied, as before.

### When the size of the window changes

The engine looks at the size of the surface at the start of every frame and makes a new swapchain if it is another one. It acquires
the image late in the frame (`0x2e651eb`), and any result but 0 is a failure for it, also `VK_SUBOPTIMAL_KHR`: it takes image 0,
goes on, and makes a new swapchain ten frames later (`0x2e6528a`). The commands of that frame wait for the semaphore of the
acquire, which a failed acquire never signals, so the `vkDeviceWaitIdle` before the new swapchain (`0x3d01a96`) never ended and
the picture stood still. That could happen at every change of size, if it came in the middle of a frame, and with `--draw-size` it
happened at the second Alt+Enter in the game (2026-12-25). Now `vulkan.c` signals the semaphore itself when an acquire
fails, the present of that frame only waits for its own semaphores, and an image that is only not optimal is a good one.

`loader/tests/draw_size_test.c` runs this code on the real driver with a hidden window, without the game: it draws a pattern
and reads what is shown, with larger, smaller and other shapes, and counts what Vulkan's validation layer says (it needs the
SDK's layer):

```powershell
cmake --build build/loader --target draw_size_test
.\build\loader\draw_size_test.exe
.\build\loader\draw_size_test.exe --resize            # a window that is seen: 40 times Alt+Enter, minimize and restore,
.\build\loader\draw_size_test.exe --resize 3840x2160  # with frames made as the engine makes them
```

2026-12-25, RX 5700 XT, screen of 1920x1080 at 120 Hz: all right, no complaints. In the game, in Haven and in full screen,
3840x2160 and 2560x1440 with `--upscale fsr3-quality` ran at 120 fps, the limit of the screen (median 8.3 ms, 99 % under 9.2 ms),
with the HUD at its usual size and no game reports. At 2560x1440 six Alt+Enter each took about 0.09 s. Not tried: 4K in fights and
other zones, the mouse in a menu, and other graphics cards.

## Playing the touch controls with a keyboard

With `--touch-keys` some keys are fingers on the game's touch buttons, each its own finger, so one can walk, turn (drag
with the mouse), jump and shoot at the same time. It is a stopgap until the game's own PC controls (`--mouse`, see `mouse.md`) are
tested on every client. The two options exclude each other.

| Key | Button |
|---|---|
| W A S D | the stick |
| Space (again in the air: double jump) | jump |
| E | fire |
| F | melee |
| R | reload |
| Q | the other weapon |
| 1, 2 | abilities |
| X | super |

While a text field of the game is open, all keys type there (`docs/text_input.md`).

The buttons are at their default places; if you move them in the game's settings, the keys miss them.

For tests, the window message `WM_APP + 64` captures the next frame into `runtime\`, like `--capture-frame`.
