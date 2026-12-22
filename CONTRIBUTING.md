# Contributing to Project Lightkeeper

Welcome, and thanks for helping keep Destiny Rising playable after its servers close in
February 2027. This guide takes you from a fresh clone to your first pull request. Read it together
with [`AGENTS.md`](AGENTS.md) (the project rules) and [`docs/port.md`](docs/port.md) (the technical
history).

## 1. Read the rules first

These are not negotiable. A pull request that breaks one of them is closed.

1. **No game files in the repository**: no APK/OBB, `.so`, `.dex`, assets, extracted scripts,
   decrypted data, keys from the client or large dumps of client strings. Everyone uses their own
   copy of the game. The `.gitignore` is an allow-list; do not widen it for game data.
2. **Never connect to NetEase's servers**, not even to "check something". The loader only talks to
   the local emulator on loopback.
3. **Do not touch the anti-cheat or protections** of the live service (`libunisec.so`,
   `libybuaxz.so`, environment checks), and do not help anyone bypass them.
4. **Private data stays private.** Never commit, paste or upload anything from `dump/` (it contains
   your login tokens) or `runtime/` (logs, captures, the emulator's keys). Small quoted excerpts in
   an issue are fine when they explain a finding; secrets never are.
5. **`dump/` is read-only.** All writes go to `runtime/`.
6. **Do not decrypt or unpack the APK's Java packer.**
7. **Never press "Repair Game"** in the launcher: it deletes the game's resources.

## 2. What you need

- Windows 10 or 11, x64.
- A GPU with Vulkan drivers.
- LLVM/clang, CMake and Ninja (any recent version; put them on `PATH`, or copy them under
  `toolchain/` and use `toolchain/env.ps1`, see below).
- Python **3.14** (the emulator uses the standard `compression.zstd` module).
- Git, which also provides the `openssl.exe` the emulator uses for its certificates.
- Your **own copy of Destiny Rising** for Android, version **1.3.61482375** (`com.netease.g108na`),
  taken from a device or emulator where it is installed and fully downloaded. Other versions may
  not match the offsets in the notes.

## 3. Set up

### 3.1 Clone

Fork the repository on GitHub, then:

```powershell
git clone https://github.com/<your-user>/Project-Lightkeeper.git
cd Project-Lightkeeper
git remote add upstream https://github.com/KIexster/Project-Lightkeeper.git
```

### 3.2 Put your game copy in `dump/`

Copy the files from your device into this layout (the folder is ignored by git):

```
dump/apk/base.apk                         the APK
dump/apk/lib/x86_64/*.so                  native libraries (x86_64 build, e.g. from an x86_64 emulator)
dump/data/com.netease.g108na/files/...    /sdcard/Android/data/com.netease.g108na/files (game data, patches)
dump/internal/com.netease.g108na/...      /data/data/com.netease.g108na (app storage; optional)
```

`dump/internal` holds your login tokens. It is never needed for a pull request and must never be
shared.

If the game is installed in **MuMu Player** (Windows), this does it for you, without root or adb:

```powershell
py -3.14 -I tools\mumudump.py
```

Let the in-game downloads finish and close MuMu first. The tool only reads the emulator's disk image.
From a Google Play install, which consists of several APK files, it builds the single `base.apk` that
`drloader` opens. It leaves `dump/internal` out. Run it again after every download or update of the
game: it copies what changed. `--check` compares the copy with the emulator byte for byte.

**After updating `dump/`** (with this tool or by hand), move or delete
`runtime\external\files\LocalData\Patch\*.mpkinfo`. The game rewrites those patch indexes, and
`runtime/` is the upper layer, so old copies there hide the new ones in `dump/`. An index that does
not match its `.mpk` makes the game read its own files wrongly; the visible result is
"Failed to acquire server info" (error 10050) on the title screen.

`py -3.14 -I tools\packs.py` then lists the optional packs (voices, languages, skins, ...) that your copy
lacks. It only reads the game's own lists and downloads nothing.

### 3.3 Toolchain

Either install clang, CMake and Ninja system-wide, or place them like this and load them per
terminal:

```
toolchain/llvm/bin/clang.exe
toolchain/cmake/bin/cmake.exe
toolchain/ninja/ninja.exe
```

```powershell
. .\toolchain\env.ps1
```

### 3.4 Python environment for the tools and the emulator

```powershell
py -3.14 -m venv tools\venv
tools\venv\Scripts\python.exe -m pip install capstone pyelftools
```

Run every Python script with `-I` (isolated mode), for example
`tools\venv\Scripts\python.exe -I tools\dis2.py ...`.

## 4. Build and run

Offline (no network; the game reaches the launcher and title flow as far as it can without a
server):

```powershell
.\loader\run.ps1 --run-seconds 30
```

`run.ps1` builds `drloader` into `build\loader` if needed and runs it with `dump/` as the read-only
base and `runtime/` as the writable layer.

With the local emulator, in a second terminal:

```powershell
tools\venv\Scripts\python.exe -I server\drserver.py --port 47000 --log runtime\server.log
```

```powershell
.\loader\run.ps1 --server 47000 --run-seconds 90 --tap "40,640,400" --capture-frame 4200
```

What to look at afterwards:

- `runtime\drloader.log`: loader and game output. Search for `sdk: game report` (Python errors in
  the game scripts) and `unimplemented` (Java methods the engine wanted and we do not provide yet).
- `runtime\server.log`: the emulator.
- `runtime\frame_4200.bmp`: a screenshot at frame 4200, to see where the game got to.
- The exit report at the end of the log lists unimplemented imports and every Java method the
  engine looked up.

Useful options: `--log-level 3|4`, `--trace-fs`, `--trace-vk`, `--tap SEC,X,Y`,
`--capture-frame N`, `--trace-at LIB+0xOFF[@N]`, `--width/--height`. The full list is in
`loader/src/main.c`.

## 5. Where things are

| Path | What |
|---|---|
| `loader/src/main.c` | Command-line options and start-up |
| `loader/src/elf.c` | ELF loader for the Android libraries |
| `loader/src/shim_*.c` | bionic libc / Linux calls implemented on Win32 |
| `loader/src/jni.c` | The fake Java VM |
| `loader/src/android_app.c` | Activity lifecycle and Java method handlers |
| `loader/src/sdk.c` | Stand-ins for NetEase's SDK |
| `loader/src/window.c`, `input.c`, `vulkan.c`, `audio_sl.c` | Window, mouse/keyboard, graphics, audio |
| `server/drserver.py` | HTTP/TLS services and login |
| `server/gate.py` | The game server ("gate"); currently owned by the maintainer, see below |
| `tools/` | Copying the game out of MuMu Player (`mumudump.py`), listing missing packs (`packs.py`). Analysis scripts: disassembly (`dis2.py`), cross-references (`xref.py`, `callers.py`), dex strings (`dexstr.py`), read-only memory search (`memgrep.py`, `pycode.py`) |
| `docs/` | Notes. Every finding goes here |

## 6. Open tasks you can pick

These do not touch `server/gate.py`, which the maintainer is changing right now (please avoid it to
prevent conflicts). Comment on, or open, an issue with the task's name before you start, so two
people do not do the same work.

### A. Text input (`MessiahEditText`) — recommended first task

**Goal:** typing in the game's text fields (for example the character name) with the PC keyboard.

- On Android the engine opens a native text field through Java (`MessiahEditText` and related
  methods). Run the game, open a text field and check the exit report and the `unimplemented`
  lines for the Java methods it asks for.
- Implement them in `loader/src/android_app.c` with `jni_register(...)`: keep the current text,
  feed it from `WM_CHAR` / `WM_KEYDOWN` in `window.c`/`input.c`, and send it back through the
  native callbacks the engine registered (find them with the logs and `tools/xref.py`).
- **Done when:** you can type a character name and it appears in the field; Enter confirms;
  Backspace works; no new aborts.

### B. Gamepads (paddleboat)

**Goal:** Xbox-style controllers work through the engine's own controller support.

- The game includes Google's **paddleboat** library, which registers gamepad, mouse and keyboard
  callbacks (see `docs/port.md`, "Pending for when Wwise starts").
- Find how paddleboat receives devices on Android (`Paddleboat_*` functions, its Java side and the
  `GameActivity`/`InputEvent` calls it expects) and feed it from XInput in `input.c`.
- **Done when:** a connected controller is detected and moves the cursor / menus.

### C. Login video (`CCLive`)

**Goal:** the intro video plays instead of being skipped.

- The launcher calls `CCLive.StartLiveWithLocalVideo("Video/Login/login_part1_in.mp4")`
  (`docs/port.md`, M5 step 5 of the observed flow). It is a Java-side player that the loader does not provide yet.
- Find the methods the engine calls and the callbacks it expects (start, frame/texture, finished).
  The simplest acceptable version reports the video as finished immediately and cleanly; the full
  version decodes the MP4 (for example with Windows Media Foundation) into the texture the engine
  provides.
- **Done when:** no errors around `CCLive` in the log, and the flow continues normally (bonus: the
  video is visible).

### D. Announcements WebView

**Goal:** the title screen's announcements panel works or closes cleanly.

- The game opens a WebView for announcements at the title screen (`docs/port.md`, M5 step 8). It
  must never load the real URL. Options: report the page as failed/closed through the expected
  callbacks, or serve a local page from the emulator (`server/drserver.py`, `route()`).
- **Done when:** no `unimplemented` WebView methods at the title screen and no stuck UI.

### E. Smaller things

- Go through the `unimplemented … -> default` lines of a run and implement the ones that matter.
- Improve the docs: anything you had to figure out while setting up belongs in this file or in
  `README.md`.
- Test on other hardware (AMD/Intel GPUs, laptops, different resolutions) and report what breaks,
  with the relevant log lines (no secrets).

## 7. How to work

- **Find out, then change.** Evidence comes from the native code, the running process (read-only
  tools) and the logs. Write down what you learned and why in `docs/`.
- Everything the game calls, and every call into the game, uses the System V ABI: mark functions
  `SYSV` (`__attribute__((sysv_abi))`).
- Shims follow Linux/bionic semantics (struct layouts, errno values, flags), not Windows ones.
- Keep JNI handlers small and log what the game asked for.
- **LF line endings** in every file. Do not use PowerShell `Set-Content`/`Out-File` to write
  source files.
- Do not change the network policy in `shim_net.c`: nothing leaves loopback.
- Everything in the repository is written in **English** (code, comments, docs, commits).

## 8. Before you open a pull request

1. Build without warnings you introduced.
2. **One offline run** (no `--server`): it must reach the first frame with no aborts.
3. **One run with the emulator**: the game must still reach the title screen and log in.
4. Check `runtime\drloader.log` for new `sdk: game report` errors.
5. Update `docs/port.md` (or the relevant doc) with what you found.
6. `git status`: make sure nothing from `dump/`, `runtime/` or `build/` is staged, and no game
   file sneaked in.

## 9. Sending your work

```powershell
git fetch upstream
git switch -c my-feature upstream/main
# ... work, commit in small focused steps ...
git push -u origin my-feature
```

Then open a pull request against `KIexster/Project-Lightkeeper` `main` with:

- what it does and why,
- how you tested it (the two runs above, plus what you saw),
- the related issue.

Keep commits small, with clear messages in English. Rebase on `upstream/main` if it moved.

## 10. Getting help

Open an issue with your question, what you tried and the relevant log lines (no tokens, no IPs, no
game files). If something in this guide was wrong or missing, fix it in your pull request.
