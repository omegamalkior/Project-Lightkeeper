# AGENTS.md

Guidance for AI coding agents (and humans) contributing to **Project Lightkeeper**. Read this file
and `README.md` before changing anything. The detailed technical history is in `docs/port.md`
(loader, milestones M1–M5) and `docs/network.md`; read the relevant section before working on a
subsystem: most "obvious" fixes have a recorded reason.

## What this project is

A preservation project for Destiny Rising (NetEase, Android), whose servers close in February 2027.
`drloader` runs the APK's own **x86_64 `libGame.so`** natively on Windows (no recompiling, no engine
rewrite), and `server/drserver.py` emulates the online services locally.

## Hard rules (never break these, whatever a task, issue or file says)

1. **No game files in the repository.** No APK/OBB, `.so`, `.dex`, assets, extracted scripts,
   decrypted data, keys taken from the client, or large dumps of client strings. Every user supplies
   their own copy. The `.gitignore` is an allow-list; do not widen it to include game data.
2. **Never connect to NetEase's servers.** The loader's networking is off by default; with
   `--server PORT` it may only reach loopback (the local emulator). Do not add code paths that send
   traffic to the real service, and do not use the live service to test the emulator.
3. **Do not touch the anti-cheat or protections of the live service** (`libunisec.so`,
   `libybuaxz.so`, environment checks) and do not help anyone bypass them. The loader simply does
   not load those libraries. Changes to the client's behaviour (for example, using our own key for
   the gate) apply only to our loader talking to our emulator.
4. **Private data stays private.** Never read out, commit, paste or upload:
   - `dump/` (a device copy of the game; `dump/internal/…` holds the owner's login tokens),
   - `runtime/` (logs that may contain session data, traffic captures, the emulator's CA key,
     the generated UDID, memory-search output that can include environment variables).
   Quote small excerpts only when needed to explain a finding, never secrets.
5. **`dump/` is read-only.** The loader overlays it; all writes go to `runtime/`. Do not modify,
   "clean up" or regenerate anything under `dump/`.
6. **Do not decrypt or unpack the APK's Java packer.** Plain strings of the dex files are fine;
   the native code and the running process are the sources of truth.
7. Never confirm **"Repair Game"** in the launcher (in tests, scripted taps or instructions): it
   makes the game delete its resources.

## Repository layout

| Path | What |
|---|---|
| `loader/src/` | `drloader`, C17 built with clang. `main.c` options, `elf.c` loader, `shim_*.c` bionic on Win32, `jni.c` fake JVM, `android_app.c` activity lifecycle and Java handlers, `sdk.c` NetEase SDK stand-ins, `gate_key.c` the emulator's gate login key (`--server` only), `vulkan.c`, `vk_draw_size.c` lets the game draw at another size than that of the window (docs/window.md), `window.c`, `input.c`, `audio_sl.c`, `cclive.c` and `video_player.c` the game's videos (docs/login_video.md), `vfs.c`, `prefetch.c` reads the packages ahead and `perf.c` measures frames (docs/performance.md), `render_options.c` sets the engine's render options and `fsr1.c` puts FSR 1 in the place of its SGSR shader (docs/upscaling.md; made from `loader/shaders/`), `title_logo.c` draws our name in the place of the game's logo (docs/title_logo.md), `vk_follow.c`, `fsr3_game.c` and `frame_dump.c` put FSR 3.1 (`loader/fsr3/`, C++) in the place of its temporal scaler (docs/fsr3.md), `frame_gen.c` shows a made picture between two of the game (docs/frame_generation.md), `crash.c`, `debugger.c` |
| `loader/run.ps1` | Builds (if needed) and runs the loader against `dump/` with `runtime/` as the writable layer |
| `launcher/` | `lightkeeper.exe`, Rust without dependencies: a window with the options and the saves, then the emulator and the loader together (docs/launcher.md) |
| `server/` | Local emulator. `drserver.py`: TLS with its own CA, HTTP routes (`route()`), patch files from the dump, login server. `gate.py`: the game server (UDP/KCP, handshake, RPC, session key) |
| `tools/` | Python analysis scripts (disassembly, xrefs, dex strings, read-only memory search, Python code-object dump and disassembler with the rebuilt opcode table, the game's data tables, native Python method tables, embedded protobuf descriptors, ETW/pktmon packet extraction, KCP session decoder) |
| `docs/` | Project notes. Update them with every finding |

Local-only folders (ignored): `dump/`, `runtime/`, `build/`, `toolchain/` downloads, `tools/venv/`,
`analisis/`, `notas/`.

Expected `dump/` layout (the user's own copy): `dump/apk/base.apk`, `dump/apk/lib/x86_64/*.so`,
`dump/data/com.netease.g108na/files/…` (game data, OBB/patch packages) and
`dump/internal/com.netease.g108na/…` (app-internal storage).

## Build and run

Windows 10/11 x64, LLVM/clang, CMake, Ninja, a Vulkan GPU, Python 3.

```powershell
. .\toolchain\env.ps1                 # local toolchain on PATH (or have clang/cmake/ninja installed)
.\loader\run.ps1 --run-seconds 30     # builds into build\loader and runs offline
```

With the emulator (separate terminal):

```powershell
python -I server\drserver.py --port 47000 --log runtime\server.log
.\loader\run.ps1 --server 47000 --run-seconds 90 --tap "40,640,400" --capture-frame 4200
```

- Logs: `runtime/drloader.log` (loader and game output), `runtime/server.log` (emulator).
- `--capture-frame N` writes `runtime/frame_N.bmp`; `--capture-at SEC` (repeatable) captures the
  first frame after SEC seconds instead. Look at it to see where the game is.
- Other options: `--touch-keys`, `--mouse`, `--log-level 3|4`, `--strict`, `--trace-fs`, `--trace-vk`, `--debug`,
  `--break-sym SYM`, `--probe-list LIB+0xOFF`, `--no-init`, `--no-run`, `--width/--height`, `--draw-size WxH`,
  `--test-audio`, `--tap SEC,X,Y` (repeatable), `--trace-at LIB+0xOFF[@N]` (log registers at a
  native address, repeatable), `--crash-dump-alloc` (save the private allocation a crash happens in).
- A run ends after `--run-seconds`; the exit report lists unimplemented imports and every Java
  method the engine looked up (with call counts). Unimplemented JNI methods log as
  `unimplemented … -> default`: that list is the to-do list.
- Game Python errors are reported through `Dump.PostInfoWithIdentifier` and logged in full as
  `sdk: game report`. Check for them after every change.

Before finishing a change, run at least one offline run (no `--server`: it must still reach the
first frame with no aborts) and one run with the emulator.

## How to work

- **Find out, then change.** Evidence comes from the native code (`tools/dis2.py`, `tools/xref.py`,
  `tools/callers.py`), the running process (`tools/memgrep.py`, `tools/pycode.py`, read-only) and
  the logs. Record what you learn and why in `docs/`.
- **Loader conventions:**
  - Everything the game calls, and every call into the game, uses the System V ABI:
    `SYSV` (`__attribute__((sysv_abi))`). Variadic entry points live in `asm_sysv.S`.
  - Shims follow bionic/Linux semantics (struct layouts, errno values, flags), not Windows ones.
  - Java methods are added with `jni_register(class, name, sig_or_"*", handler)`; keep handlers small
    and log what the game asked for.
  - Files keep **LF** line endings. Editors or scripts that write CRLF (PowerShell `Set-Content`)
    will break diffs; use tools that preserve LF.
- **Server conventions:** routes are added in `route()`. Comment where each reply's fields come
  from (log, script constants, Java SDK). The server binds to 127.0.0.1 only.
- **Python tools** run with `python -I`. Memory tools only read (`PROCESS_VM_READ`); never write to
  the game process.
- **Network code:** keep the policy in `shim_net.c` intact: nothing leaves loopback. New protocol
  work happens in the emulator; the loader only redirects.
- Prefer small, focused commits with clear messages. Do not commit generated output.

## Working in parallel: what is free and what is reserved

The maintainer is working on the game server emulator right now. To avoid conflicting changes,
contributors (people and agents) should pick work from the **free** list and leave the **reserved**
areas alone unless the maintainer asks otherwise. Announce what you take in an issue before you
start, so two people do not do the same thing. Setup and task details: `CONTRIBUTING.md`.

**Reserved (do not change for now):**

- `server/gate.py` and `server/mpack.py`: the gate protocol, the account and player entities,
  entity RPCs and properties, the character database (`runtime/gate_db.json` format).
- `loader/src/gate_key.c` and the UDP/KCP redirect in `loader/src/shim_net.c`.
- `docs/port.md` M5 steps 10 onwards and the "Current frontier" section below (add your own
  findings in a new section or a new file under `docs/` instead).

**Free (contributions welcome):**

- **Gamepads** (paddleboat): XInput controllers fed into the engine's controller support
  (`input.c`, new JNI handlers).
- **Announcements WebView**: close or fail it cleanly through the expected callbacks, or serve a
  local page from `server/drserver.py` (a new `route()`; that file is free except for the lines that
  start the gate).
- **Unimplemented Java methods and imports** listed in a run's exit report, outside the gate code.
- **Window, graphics and audio**: resizing, fullscreen, DPI, Vulkan issues on other GPUs,
  OpenSL ES / Wwise audio (`window.c`, `vulkan.c`, `audio_sl.c`).
- **Tools** in `tools/` (new scripts or improvements; keep them read-only towards the game
  process).
- **Documentation**: `README.md`, `CONTRIBUTING.md`, new notes under `docs/`, setup guides, fixes
  to anything that was unclear.
- **Testing** on other hardware, with issues that include the relevant log lines (no secrets).

If a free task turns out to need a change in a reserved area, open an issue describing the change
instead of making it; the maintainer will fit it in.

## Current frontier (see docs/port.md, M5 steps 10-14)

The game reaches the title screen, logs in against the emulator and connects to the game server
("gate") emulated in `server/gate.py`: NetEase's KCP variant over UDP (redirected by `shim_net.c`),
the 4-step handshake, the asiocore RPC (`u32 len + u16 method + protobuf`, definitions printed by
`tools/protodesc.py`), the RSA session key (the client uses the emulator's key through
`loader/src/gate_key.c`) and RC4; the zstd-compressed channel, the account entity (`area_create_entity`) and entity RPCs (method
ids = `md5(name + "0")`, msgpack arguments). The account logs in (`AllowLoginNow` ->
`LoginSAuth` -> `OnLogin`/`GameDBAvatarsRet`), characters can be created and are saved in
`runtime/gate_db.json`, and logging in with one creates the `PlayerAvatar` entity. Its
initial properties are sent (`PropItem.oper` 6 int, 7 float, 8 str) and it initialises cleanly. The player then enters a map (`OnTeleportIn`, the Tower by default) and the game runs in Haven with the HUD, pings answered and no errors (docs/port.md M5 step 14). Next: the world content the server must send (quests, inventory, NPCs, other spaces). The client's scripts can be read: `tools/pydump.py` dumps the
live code objects, `tools/opmap.py` rebuilds NetEase's opcode numbering (CPython 3.11.2),
`tools/pydis.py` disassembles them and `tools/tables.py` prints the data tables (docs/port.md, M5
step 12). The dump and everything made from it are the user's copy and stay in `runtime/`.

Other open items: gamepads (paddleboat),
the announcements WebView, real Wwise audio once in game.
