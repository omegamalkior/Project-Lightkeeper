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

## Playing the touch controls with a keyboard

With `--touch-keys` some keys are fingers on the game's touch buttons, each its own finger, so one can walk, turn (drag
with the mouse), jump and shoot at the same time. It is a stopgap until the game's own PC controls work (issue #17).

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
