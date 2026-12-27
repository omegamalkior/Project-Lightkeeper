# One program to play: `lightkeeper.exe`

`launcher/` is a small Rust program that replaces the two terminals. A double click opens a window
with the options and the saves. **Play** starts the server, waits until it is ready, starts the game, and stops the
server when you close the game. Errors after that appear in a message box.

## The window

It is in Spanish if Windows is, and in English otherwise; **Settings** has the choice, which also counts for the error
messages. This is not the language of the game. What you choose is kept in `runtime\launcher.ini`.

There are four pages: **Play** (what is there and what is missing, and the button), **Saves**, **Graphics** and
**Settings**.

### The first start

While `dump\` lacks the game, **Play** asks for the player's own copy of it. The program neither has nor downloads it.

- **The APK** is copied to `dump\apk\base.apk`, and its x86_64 libraries are taken out into `dump\apk\lib\x86_64` with the
  `tar.exe` of Windows. An APK without them is refused. That of a phone, or the `base.apk` of a Google Play install, which
  is only a part, may lack them.
- **The data folder**, `Android\data\com.netease.g108na`, is about 20 GB, so it is not copied:
  `dump\data\com.netease.g108na` becomes a link (a junction) to it. The loader only reads there. The folder has to stay
  where it is; if it is gone, the program asks again. It has to be on a disk of this computer, and to hold patches
  (`files\LocalData\Patch\*.mpk`), so the game must have downloaded its files. A folder above it can be chosen too.

Nothing is deleted: what is in the way in `dump\` gets a name that ends in `.old1`, and the patch indexes that the game
wrote for other data go to `runtime\old-patch-indexes` (see `CONTRIBUTING.md`, 3.2). Settings can change the link, but
not a real folder in `dump\`. `tools\mumudump.py` is still the way for a game in MuMu Player.

The files that the emulator needs for people, enemies and shops are another step: `tools\gamedata.py`.

### Settings and saves

- **Graphics:** the resolution, up to 1920x1080, 2K (2560x1440) and 4K (3840x2160), and full screen, which is a window
  without borders. The window and full screen each have their own resolution; full screen starts with that of the
  monitor. The game can draw more, or less, than the screen has: then the launcher passes `--draw-size` (see
  `window.md`), also for a window that would not fit. With a loader without that option only the sizes that fit can be
  chosen, and full screen has that of the monitor. Alt+Enter changes between both in the game, and keeps `--draw-size`.
- **Graphics, upscaler:** none, FSR 3.1, FSR 1, SGSR or DLSS (`drloader --upscale MODE`). See below.
- **Graphics, frame generation:** off by default, and marked as experimental (`drloader --frame-generation`, see
  `frame_generation.md`). Only with FSR 3.1: with another upscaler it is grey, and the choice is kept but not passed on.
  The loader turns it on and off by itself while one plays; the page says between which frame rates, from the rate of the
  main monitor (`frame_gen_policy.h` has the limits), or that a monitor of less than 120 Hz is not enough. A loader
  without the option makes it grey too. `--frame-generation-always` is for tests, and not offered.
- **Controls:** the game's own mouse and keyboard controls (`--mouse`, see `mouse.md`), or its touch controls
  (`--touch-keys`, see `window.md`).
- **Saves:** you play with the selected one. You can make a new one, back up, delete and restore.

The main save is `runtime\gate_db.json`, the one that `drserver.py` uses by itself. The others are
`runtime\saves\NAME.json`; the server gets the chosen one in `DRGATE_DB`. Backups are
`runtime\saves\backups\NAME\TIME.json` (`gate_db` for the main one). The window never removes a save: **Delete** moves
it to the backups, and **Restore** first moves there what the save has now. Backups are small and are never deleted; you
can do that by hand. A save holds what the server knows (characters, items, progress); the settings of the game itself
are the same for all.

The server keeps the save in its memory and writes all of it again, so backing up, deleting and restoring are refused
while the window of a game is open or the port of the server is taken.

The **upscalers** and their **qualities** are `UPSCALERS` and `QUALITIES` in `launcher/src/settings.rs`; together they
make the mode, such as `fsr3-balanced` (see `upscaling.md`). The program looks for the names of the modes in the
loader that was built: one that is there can be chosen, and the others are grey. So a new loader is enough to turn one
on, if it uses these names. A slider has the qualities, with the size at which the game then draws: performance (half
of the width and of the height), balanced (0.6), quality (two thirds) and, only for FSR 3.1, native. Another upscaler
keeps the quality if it has it. Two of FSR 3.1 have their own text: performance makes at most 1.7 times the size that is
drawn (1632x918 on a 1920x1080 screen) and the game enlarges the rest, and native only smooths the edges and is heavier
than no upscaler (`fsr3.md`). No loader has a mode of DLSS yet (2026-12-25), and the launcher does not check whether the
card can do it. A choice that the loader does not know is kept, but not passed on.

Tab, Enter and Escape work too: Enter plays from the first page.

The design is that of the launcher of [Project Solstice](https://github.com/KIexster/ProjectSolstice) (GPL-3.0): the bar
with the pages, the panels, the buttons in four corners, the field of dots that the mouse moves, and the opening. The
code is new, and the colours are those of `images/banner.webp`: black, blue and white. The lettering
(`launcher/assets/wordmark.png`) is cut out of that banner.

## Build

With Rust (`rustup`, the stable MSVC toolchain):

```powershell
cargo build --release --manifest-path launcher\Cargo.toml
```

The program is `launcher\target\release\lightkeeper.exe`. It looks for the project's folder upwards from where it is, so
it works anywhere inside it; from elsewhere, use `--root`. It has no dependencies besides the standard library and
Windows itself.

It does not build the loader. After you change or update `loader/`, build it as before (`loader\run.ps1`, or
`cmake --build build\loader`).

## Options

| Option | What |
|---|---|
| `--play` | start the game at once, with what was chosen in the window the last time |
| `--root DIR` | the project's folder |
| `--port N` | the port of the server; without it 47000, or a free one if that is taken |
| `--check` | only look whether everything is there |
| `--no-dialogs` | errors go to the terminal and the log only |
| `--touch` | only the mouse, as a finger, as with `loader\run.ps1` |
| anything else | goes to `drloader`: `--fullscreen`, `--width 1920`, `--touch-keys`, ... |

Options for the game (the last two rows) also start it at once, and win over what was chosen in the window. The
`DRGATE_...` variables of its environment reach the server; `DRGATE_DB` only without the window, which chooses the save.

## How it works

- The window draws itself: `ui.rs` has the pages and gets events, `canvas.rs` draws with GDI+, `backdrop.rs` makes the
  field of dots, and `window.rs` is the only part that knows the window of Windows. `game.rs` puts the copy of
  the game in its place, and `pick.rs` is the dialog of Windows to choose it. So the tests press the buttons
  without one.

- It needs `build\loader\drloader.exe`, the copy of the game in `dump\`, and a Python with `compression.zstd` (3.14):
  that of `tools\venv`, `py -3.14` or `python`, in this order. It lists all that is missing at once.
- `py.exe`, and the `python.exe` of a virtual environment, only start another process. The launcher asks for the real
  one (`sys._base_executable`), so that the process it stops is the server. The server only uses the standard library.
- The server opens its UDP port last, when its keys are ready. That is the sign that it is ready.
- Server and game are in a job object of Windows: they end with the launcher, also when it is killed. Stopping the
  server at any time is safe for the save, which is written to a second file that then replaces the first.
- Only one launcher runs at a time. It does not notice a game that was started by hand on the same `runtime\`.
- Its log is `runtime\launcher.log`, and the output of the server `runtime\server.out.txt`.

## Tests

`cargo test --manifest-path launcher\Cargo.toml` checks the options, `launcher.ini`, the saves (new, delete, restore,
broken files, names), the search for the folder and the choice of the port.

On 2026-12-24 the program ran with the real server and a stand-in for `drloader` that asks the server for its key:
normal end, an error of the game, a server that dies, a taken port, a second launcher, and a launcher that is killed (no
server stays behind).

The tests also press the buttons of the window, with made-up saves. To look at the pages, set `LIGHTKEEPER_PICTURES` to a
folder: they write pictures there. `cargo test --release speed -- --ignored --nocapture` measures the drawing: about 5 ms
a picture on a Ryzen 7 5800XT.

On 2026-12-25 the first start was done in the real window, for an empty `dump\`: the APK (about 6 s for 423 MB; the copy
and the libraries were the same as those made by hand), the dialogs, and the link to the data folder.

Not tested yet: the game itself started from the window, the game with a linked data folder, and a screen with a scale other than 100 %.
