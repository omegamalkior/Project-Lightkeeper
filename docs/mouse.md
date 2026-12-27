# Mouse and keyboard: the game's own PC controls (`--mouse`)

The game has PC controls with their own key hints. It switches to them when it receives events of a real mouse; the
loader sent the mouse as a finger on a touch screen, so the game stayed with its touch controls (issue #17).

```powershell
.\loader\run.ps1 --server 47000 --mouse
```

`--mouse` is off by default, and excludes `--touch-keys`, which presses the touch controls.

## What the loader sends

| Windows | Android event |
|---|---|
| the mouse moves | source `0x2002` (mouse), `HOVER_MOVE` 7, or `MOVE` 2 while a button is held |
| left, right, middle button | `BUTTON_PRESS` 11 and `BUTTON_RELEASE` 12; the button state (1, 2, 4) is the one after the event |
| the mouse moves while the game holds the cursor | source `0x20004` (relative mouse), `MOVE`; the movement is x, y and axes 27, 28 |
| wheel, keyboard | as before |

- The engine ignores the plain `DOWN` and `UP` of a mouse; only the button events count.
- The game asks for the cursor with `com/netease/messiah/Platform.lockCursor(Z)`. The loader then hides it, keeps it
  in the window and reads the movement as raw input (`WM_INPUT`), without the acceleration of Windows.
- Losing the focus frees the cursor and releases the held buttons. The cursor is caught again with the focus.
  Only a clip that this window made is taken away, and without raw input the cursor is never captured.
- A mouse can report up to 8000 times a second. Movement that the engine has not read yet is added up in one event, so
  movement alone cannot fill the queue (512 events) and lose a button release. Other events can still fill it if the
  engine stops reading.
- `--tap` stays a finger.

## Tests

- Played with client 1.0.55905540 on 2026-12-22, with the first version of this change: PC mode in Haven, with WASD,
  sprint, looking around with the mouse and the key hints on the screen.
- Played with client 1.3.61482375 and the emulator on 2026-12-23, on main `9df5cac` plus this change. The title screen
  takes the click. In Haven the HUD shows the keys (TAB, ALT, ENTER, 1 to 5), the game captures the cursor, and Alt
  frees it. Walking and sprinting work. In Jiangshi the server got bullet impacts, reloads and abilities, and the
  Super; no script errors there. Haven is a place without combat: the guns stay away, with 0 ammo, so test shooting
  elsewhere (`DRGATE_SPACENO=100201`, `DRGATE_SPAWN=-576.21,25.46,276.01`).
- Fireteam (the menu) stops with a script error, `'NoneType' object has no attribute 'teamNo'`, since the emulator has no
  team data. It stays on the screen while the game holds the cursor. That is not about the mouse.
- Alt+Tab while aiming, with the button let go in the other window: back in the game, aiming is off and the mouse turns
  the camera without a click.
- Open: client 1.4, and whether `--mouse` becomes the default.
- `loader/tests/mouse_test.c` sends mouse messages to the real window code and checks the events in the queue:

```powershell
clang loader/tests/mouse_test.c -luser32 -lgdi32 -o build/mouse_test.exe
.\build\mouse_test.exe
```
