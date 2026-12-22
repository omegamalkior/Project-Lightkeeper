# Destiny Rising: PC port (native loader)

Date: 2026-12-21. Client 1.3.61482375. Import data comes from `tools/elfdeps.py` (output kept locally, not in the repo).

## Idea
No recompiling and no rewriting the engine: the APK already contains **`libGame.so` compiled for x86_64**. The port is a Windows program (a "loader") that:
1. Loads the game's x86_64 ELF `.so` files into memory (custom ELF loader).
2. Resolves their Android imports with our own implementations on top of Windows (a "bionic shim").
3. Provides a minimal fake JVM/JNI to call the game's ~120 native methods and answer its calls to Java.
4. Delivers a window, Vulkan, audio and input from Win32.

Each user supplies their own APK and data (`dump/`). The repo will contain only our own code.

## What libGame.so needs (measured)
| Subsystem | Imports | Implementation on Windows |
|---|---|---|
| libc / libm / pthread | ~560 | Bionic shim on top of the CRT and Win32 (threads, mutex, condvars, files, time) |
| EGL | 19 | Only if GLES is used. Prefer Vulkan; fallback to ANGLE |
| Vulkan (dlopen `libvulkan.so`) | — | Real Windows Vulkan; translate `vkCreateAndroidSurfaceKHR` → `vkCreateWin32SurfaceKHR` |
| libandroid | 35 | `ANativeWindow` (HWND), `AAssetManager` (reads the APK zip), `ALooper`, `AInputQueue` (Win32 events), `ASensor` (empty), `AConfiguration` |
| OpenSL ES / AAudio (dlopen) | 6 + dlopen | Implement AAudio (small API) on top of WASAPI/miniaudio |
| liblog | 2 | Redirect to console/file: our main debugging tool |
| libNgSocialNet.so | NEEDED | NetEase social SDK: stub |

- C++: **libc++ is linked statically** (no `_Z` imports), which simplifies the shim a lot.
- Java: libGame looks up very few system classes (`Context`, `ApplicationInfo`, `AudioManager`, `AudioTrack`, `Build`, `ClassLoader`) plus its own `com/netease/messiah/*`.
- Input: includes **paddleboat** (Google's controller/keyboard/mouse library), so the engine already has code paths for mouse, keyboard and gamepad.
- Entry points: `MessiahNativeActivity.Native*` (lifecycle and surface), `Platform.*`, `Channel.*` (NetEase SDK login/payments, to be replaced with our own login).

## Not loaded
`libunisec.so` (anti-tamper), `libybuaxz.so` (environment detection), crash reporters, Discord, CC voice, ccplayer (in-game video: revisit later), push, camera. Java loads them; our loader does not. The loader **will never connect to the official servers**: it will only point to our server emulator.

## Technical obstacles
1. **ABI**: the .so files use the System V convention; Windows uses Microsoft x64. Every shim function is compiled with `__attribute__((sysv_abi))` (clang), and every call from us into the game too. Requires **clang/LLVM**, not MSVC.
2. **TLS via `fs`**: ~134,700 `fs:0x28` reads (stack canary) and ~7,800 other `fs` accesses. On x64 Windows the `fs` base cannot be set from user mode.
   - Plan: rewrite `fs:` → `gs:` (prefix 0x64 → 0x65) at load time. `gs:0x28` on Windows is `NT_TIB.ArbitraryUserPointer`, a free per-thread slot, so the canary works unchanged.
   - The other ~7,800 accesses need analysis with a disassembler (bionic TLS slots: `fs:0` = self, etc.). Android minSdk 26 normally uses emulated TLS (function calls), so `thread_local` should not depend on `fs`.
3. **Java expectations**: anything the engine asks of Java (paths, screen size, language, network) will be answered by our fake JNI.

## M1 status: COMPLETE (2026-12-21)
`loader/` (C17 + clang, ~3,000 lines). Command: `loader\run.ps1`. Log: `runtime\drloader.log`.

Result: `libNgSocialNet.so` and `libGame.so` load in ~0.2 s and **all 3,565 constructors** run without crashing.

| | libGame.so | libNgSocialNet.so |
|---|---|---|
| Relocations applied | 829,757 | 16,770 |
| Imports: shim / other lib / weak NULL / stub | 503 / 10 / 4 / 113 | 175 / 0 / 0 / 29 |
| `fs:0x28`→`gs:0x28` patches | 134,592 | 2,283 |
| `fs:0`→`gs:0x30` patches | 7 | 0 |
| Constructors | 3,544 | 21 |

Verified along the way:
- **C++ exceptions work** inside the game (throw → libunwind via `dl_iterate_phdr` → libc++abi).
- The game already writes its own logs (`GRP - register_coder…`) through stdout → our log.
- None of the 142 stubs was called during initialization. `runtime\stubs.tsv` lists them.

Loader components (`loader/src`):
- `elf.c`: ELF64 mapping, RELA relocations, symbol resolution (shim → other lib → weak NULL → stub), runtime fs→gs patch, protections.
- `stubs.c`: dynamically generated thunks that log every call to an unimplemented function (`--strict` aborts).
- `asm_sysv.S`: SysV variadic entry points (printf/scanf/log), setjmp/longjmp.
- `shim_*.c`: bionic on Win32: memory/mmap, strings, stdlib, math, ctype/UTF-32 wchar, printf engine over SysV va_list, stdio, fd/files/directories/stat with Linux layouts, pthreads (bionic sizes and static initializers), time, dl*, syscall (futex, getrandom, open…), properties.
- `vfs.c`: Android paths → `runtime\{internal,external,obb,sdcard,rootfs}` (overridable in `runtime\vfs.ini`) + synthetic `/proc` and `/sys` files and `/dev/urandom`.
- `crash.c`: crash handler that symbolizes against the game's exports and scans the stack.

Known simplifications (revisit if they cause trouble):
- `thread_local` destructors (`__cxa_thread_atexit_impl`) are not run; signals are never delivered.
- RELRO is not write-protected; errorcheck mutexes behave as recursive.
- Creating a file below a missing folder creates the folder: a dump may lack folders that Android creates for every app.
- `long double` is calculated as `double`: `%Lf` and `strtold` keep 53 bits. On Android x86_64 it is an IEEE binary128 in an SSE register, not an x87 number.

## M2 status: COMPLETE (2026-12-21)

Goal met: the Messiah engine starts, opens its packages from the APK (`Resources.mpk`, `Engine.mpk` + `.mpkinfo`), starts Python and runs its scripts (`XYQ [Info]: … init_script`). The patch checker `MChecker.py` reads `LocalData/Patch/Patch.meta` and the 381,469-entry `mpk_info` from the copied data, and writes its own log in `LocalData/Log/LauncherLog-*.txt`.

How the game starts (found in the native code; the Java layer is packed and was **not** unpacked):
- `libGame.so` exports `ANativeActivity_onCreate`: the activity is a `NativeActivity`, and its event thread is a `native_app_glue`-style `ALooper` loop.
- `NativeOnStart` / `NativeOnResume` / `NativeOnSurface*` only act once a global is set from that thread (`0x76fcf00`, written at `libGame+0x3d358a0`).
- Order the driver (`android_app.c`) follows:
  1. `NativeRegisterClass`/`NativeRegisterActivity`.
  2. `NativeRegisterClass` of the 15 `com/netease/messiah/*` classes.
  3. `ANativeActivity_onCreate`.
  4. `onStart` → `onResume` → `onNativeWindowCreated` (placeholder window, 1920×1080) → `onWindowFocusChanged`.

**Where it stops (start of M3):** the render factory asks for the `"es2"` backend (OpenGL ES) after `dlopen(libvulkan.so)` and `dlopen(libGLESv3.so)` fail. It gets NULL and the engine dereferences it (`libGame+0x5c73610`). `GraphicConfig.ini` is empty, so the backend is chosen by probing. Giving it a `libvulkan` should take the Vulkan path.

Added in M2:
- **Overlay VFS** (`vfs.c`, `shim_fs.c`):
  - Reads come from `runtime\` (writable layer) or else from `dump\` (read-only layer: `dump\internal\…`, `dump\data\…`, `dump\apk`).
  - Writes go to `runtime\`. Lazy copy-on-write: a dump file opened O_RDWR is read in place and only copied on its first real write. Essential, because the game opens the `Patch*.mpk` files (~2.8 GB each) O_RDWR without writing.
  - Directory listings merge both layers. Deleting something that only exists in the dump is ignored (logged). Verified: `dump\` was not modified; `runtime\` takes 40 MB.
  - `vfs.ini` accepts `/prefix = upper | lower`. Options `--dump-root` and `--apk`.
- **Fake JNI** (`jni.c`, `jni.h`):
  - All 234 JNIEnv slots (those not implemented are logging stubs) and a JavaVM.
  - Objects (instance, class, string, array, buffer), per-object and static fields, and `RegisterNatives` recorded.
  - `Call*Method` in plain, V and A forms; the variadic ones are asm thunks in `asm_sysv.S`.
  - Unknown Java methods return neutral values and are logged with their arguments. At exit, a report lists every method looked up and its call count.
  - Handlers so far:
    - `Context`: paths, assets, `ApplicationInfo`, `ClassLoader`, `getSystemService`.
    - Static `Build`/`Build$VERSION` fields.
    - `X.getInstance()` singletons.
    - `MessiahNativeActivity.getAppFileDirectory()` → `/storage/emulated/0/Android/data/com.netease.g108na/files`, `getDeviceInfo`, `getDensityDpi`, `obbMpkExists`=false.
    - `Platform.getBatteryLevel()` (in percent), `isBatteryCharging()`, `isLowPowerMode()`: the PC's own battery.
    - `Platform.getDeviceInfo()`: `brand#model#Android version`. The scripts split it at `#` and look for the model in their lists of known devices (graphics level, frame rates, notch, tablet layout). The engine keeps the answer in a 256-byte buffer, and while that is empty it asks again every time.
    - Accepted without effect: analytics, floating windows and similar calls to `Channel`, `Push` and `Dump`.
- **APK** (`apk.c`): our own ZIP reader plus inflate. `AAssetManager`/`AAsset`/`AAssetDir`; `AAsset_openFileDescriptor64` gives an fd to `/data/app/com.netease.g108na/base.apk` + offset.
- **Android NDK** (`shim_android.c`):
  - `ALooper` with real fd polling (pipes, eventfd).
  - `AConfiguration` (en/US).
  - Placeholder `ANativeWindow`; sensors absent.
- **eventfd / epoll / poll** over our fds. Before, a stub `epoll_wait` made the game's event loop spin with 19 million calls.
  - The game's asio loops register their descriptors edge-triggered (`EPOLLET`). Two threads run one: `io_manager` (the game server's socket) and `MainThread`. Reported as level-triggered, the wake-up eventfd (never read) and a writable socket are always ready, so both threads spun, together with 20 million `epoll_wait` calls in 10 s. `epoll_wait` now reports a change once, and again after the descriptor was used, re-armed or not ready.
  - asio's timers rely on the timeout of `epoll_wait`, so its deadline must be exact. With `GetTickCount64` (steps of about 15.6 ms), timeouts of 4.5 ms took 8.3 ms and the frames came less evenly.
- **Network disabled by design** (`shim_net.c`):
  - `socket`/`connect`/`getaddrinfo`/`gethost*` fail and are logged with the host name; address conversions work.
  - So far only `gethostbyname(127.0.0.1)` was observed. In an earlier run, a launcher script tried `GetServerTime` via `urlopen` and failed cleanly.
- **Diagnostics**:
  - `crash_dump_threads()`, called at the end of the run window, shows where every thread is. It only copies registers and stack while a thread is suspended and logs after resuming it: the thread may hold the log's lock.
  - The crash handler also dumps the memory below `rsp`; that is how the `"es2"` name came out.
  - New tools: `tools/riprefs.py` (who references a global), `tools/callers.py` (who calls an address), `tools/dis.py` (annotated disassembly).

New options: `--run-seconds N` (default 30), `--no-run` (M1 behavior only).

### `toupper_l` / `tolower_l` (2026-12-21)
libc++'s `ctype<char>::do_toupper` calls `toupper_l` (`libGame.so+0x637cb1b` in client 1.0.55905540).
It was not implemented, so it returned 0 for every character: 551 calls in a 90 s emulator run, the
first ones during the constructors. Both functions now do the ASCII conversion that `toupper` and
`tolower` already did. In the same run afterwards, no unimplemented import is called.

## M3 status (2026-12-21): complete, the launcher renders

With `run.ps1 --run-seconds 90 --capture-frame 4500` the engine draws the full launcher with Vulkan at ~57 fps: background, Ghost, the "Repair Game" button and the "Engine activation timed out" dialog. That dialog appears because networking is cut off (`GetServerTime` is refused); unblocking it belongs to M5. Several consecutive runs exit with code 0.

- **Window** (`window.c`): an HWND on its own thread with a message pump and per-monitor DPI. `ANativeWindow_getWidth/Height` return the real client area. When minimized, the last size is kept (a 0x0 size made the engine throw `std::out_of_range`).
- **Vulkan bridge** (`vulkan.c`, `asm_sysv.S`):
  - Every function handed to the game is a generated stub that converts SysV to MS (`vk_bridge_int`/`vk_bridge_float`). Callbacks into the game go the other way, through `vk_bridge_rev`.
  - `VK_KHR_android_surface` becomes `vkCreateWin32SurfaceKHR` on our HWND. Extensions and layers that do not exist on Windows are filtered out.
  - The system's implicit layers are disabled inside the process; `--vk-layers` keeps them.
  - Swapchain: identity transform, opaque alpha, and `TRANSFER_SRC` added so frames can be captured.
- **The silent crash (0xC0000005 with no VEH)**: the engine reserves stack frames larger than 256 KB without stack probes. On Linux the whole stack is mapped; on Windows it only grows page by page through the guard page. The write landed beyond the guard and the kernel could not deliver the exception.
  - Fix: thread stacks (4 MB minimum) and the main thread's stack (16 MB) are **fully committed** when created.
  - Diagnosed with `--debug`, a small built-in debugger (`debugger.c`) that relaunches the loader as a debuggee and logs first-chance exceptions with registers and stack (`runtime/debugger.log`).
- **Fallback marker**: if a run dies during Vulkan start-up, the engine writes `LocalData/vulkan-initialize-failed-fallback.tag` and tries GLES on the next start. There is no GLES on PC, so the loader deletes that marker at start-up.
- **Corrupt PSO cache (intermittent `std::out_of_range: basic_string` abort, or a fall back to the `"es2"` backend)**: the engine deletes and rewrites `PSOCache/HistoryCache.txt` from several threads. When a deleted file was recreated, the overlay removed its whiteout before the new copy existed, so for an instant the dump's copy showed through again. On top of that, `open` without `O_TRUNC` copied-on-write that old copy, so the PSO list parser (`libGame+0x5c5b440`, `substr(len-16)`) got mixed lines. It failed in 8 runs out of 10.
  - Fix: recreated files keep their whiteout (the upper layer wins anyway). Copy-up goes to a temporary file followed by an atomic rename. Result: 18 clean runs out of 18.
  - Found with `--probe-list LIB+0xOFF`, a one-shot breakpoint that dumps the `std::list<std::string>` pointed to by `rbx` and lets the game continue, and with `--break-sym __cxa_throw`, which shows the exception type.
- **New options**: `--debug`, `--capture-frame N` (saves frame N to `runtime/frame_N.bmp`), `--break-sym SYM` (puts an int3 on a symbol to get the stack at that point), `--trace-vk`, `--vk-layers`, `--width`/`--height`.

## M4 status (2026-12-21): input done; audio implemented and tested separately

- **Input** (`input.c`, `window.c`):
  - The engine uses the classic NativeActivity API. It gets an `AInputQueue` through `onInputQueueCreated`, attaches it to its `ALooper` and reads with `AInputQueue_getEvent`/`finishEvent`. The queue wakes the looper with a semaphore-mode eventfd: one count per pending event.
  - The **mouse acts as a finger** on a touch screen (`AINPUT_SOURCE_TOUCHSCREEN`): press = DOWN, drag = MOVE, release = UP. If mouse capture is lost, the finger is lifted.
  - The **wheel** is a mouse scroll event (`ACTION_SCROLL`, `AXIS_VSCROLL`).
  - The **keyboard** is translated to `AKEYCODE_*` (Esc = BACK, Enter, arrows = DPAD, letters, digits, F1-F12...). Alt+F4 still closes the window.
  - Verified with real and simulated clicks: the launcher responds. "Repair Game" opens its dialog, and CANCEL/CONFIRM work.
  - **Careful:** confirming "Repair Game" would make the game delete its resources (in `runtime`, with whiteouts).
- **Audio** (`audio_sl.c`): the sound engine is **Wwise** (`g_pAKPluginList`, Opus `_AK`).
  - On Android, Wwise tries AAudio first. We do not provide it, so it uses **OpenSL ES**: `slCreateEngine`, output mix, audio player and buffer queue, implemented on top of `waveOut`. Each `Enqueue` copies the buffer, and one thread per player calls the game's callback when Windows finishes playing it.
  - 16-bit PCM and float (`PCM_EX`) are accepted. Without an audio device, buffers are consumed in real time, silently.
  - **Wwise does not initialize in the launcher**: it starts in the game itself. `--test-audio` exercises the backend the way the game would (SysV calls through the vtables, refilling from the callback): 15 buffers, 440 Hz tone, OK.
- **New options**: `--tap SEC,X,Y` (simulated tap, repeatable; quote it in PowerShell), `--test-audio`, `--probe-list LIB+0xOFF`.
- Unimplemented imports: 30 (down from 57). None is called.
- **Pending for when Wwise starts**: check the game's real sound. The text keyboard (`MessiahEditText`) and gamepads (`paddleboat` registers gamepad/mouse/keyboard callbacks; unused for now) are also still to do.

## M5 status (2026-12-21, in progress): the client talks to our server

- **Loader networking** (`shim_net.c`). **Off** by default. With `--server PORT`:
  - Sockets are real Winsock sockets, but **loopback only**.
  - Every host name resolves to a fake IP `127.77.x.y`; the map is written to the log.
  - TCP connections to those IPs are redirected to the emulator (`127.0.0.1:PORT`), preceded by the line `DRLOADER host port`.
  - TCP connections to literal public IPs (the game servers come from the client's own server list) are redirected the same way, as `DRLOADER <ip> <port>`. Nothing leaves the machine.
  - Any other `connect`/`sendto` outside loopback (including UDP to public IPs) is refused and logged. "Any interface" `bind`s become loopback binds.
  - Supports non-blocking connect, `poll`/`epoll`/`select`, `FIONBIO`, `SO_ERROR`, `sendmsg`/`recvmsg` and `getaddrinfo`/`gethostbyname` (with bionic's structures).
- **Server** (`server/drserver.py`; start it with `tools\venv\Scripts\python.exe -I server\drserver.py --port 47000`):
  - Listens on 127.0.0.1 only and logs everything to `runtime/server.log`. **That log is private**: it may contain session data.
  - Has **its own CA** (`runtime/server_pki/`) and issues a certificate per SNI.
  - Installs the CA as `runtime/rootfs/usr/local/ssl/cert.pem`, the default path the game's OpenSSL reads. Only our `runtime` layer is touched.
- **Observed client flow:**
  1. `GET https://mgbnaeast-g108na.unisdk.easebar.com/g108naxx2gb/sdk/server_time` (urllib, **does not verify the certificate**). `{"code":0, "time":…}` is enough.
  2. `GET https://who.nie.easebar.com/` (IP geolocation, **verifies** the certificate). A 404 does not bother it.
  3. "Engine activation": waits for `Channel.NativeOnInitialized(env, channel)`, which the Java SDK sends at start-up on Android. `sdk.c` calls it after the lifecycle, `isInitialized()` returns `true`, and the UDID is local and random (`runtime/sdk_udid.txt`). **Solved: the timeout no longer appears.**
  4. Device checks: `getAvailableSize()` (in **KB**), `getNetworkType()` = 1 (WiFi), `getCountryCode` = US, `getLanguage` = en.
  5. Login video: `CCLive.StartLiveWithLocalVideo("Video/Login/login_part1_in.mp4")`, pending.
  6. **Patches (Orbit, the SDK downloader, `com.netease.download`).** How it works:
     - The launcher calls `Channel.initOrbit()` and then `downloadExtendFunc({"methodId":"download", "rammode":"true", "downloadid":…, "downfile":[{"targeturl":…, "filepath":…}]})`.
     - `sdk.c` fetches each `targeturl` from the emulator (`net_local_http_get` in `shim_net.c`, loopback only) and reports it with `Channel.NativeOnDownloadFinish(env, channel, json, size, byte[])`.
     - The engine dispatches on the **`type`** field (mandatory: without it, it aborts with "Member not exist"):
       - `"task"` = one file. It reads `code`, `downloadid`, `finished` and `filepath`; the bytes go in the `byte[]`.
       - `"job"` or `"global"` = end of the request. It is forwarded to the launcher's callback; we use `filepath: "__DOWNLOAD_END__"`.
     - The other fields and the error codes come from the plain (not packed) Java SDK classes (`classes3-6.dex`), in `DownloadListenerProxy`: `code` 0 = success, 11 = connection error.
     - The server serves `g108na.update.easebar.com/pl/Global_<x>` from the dump's copy `LocalData/Patch/<x>`. `runtime/server_content/<host>/<path>` takes precedence. `Global_patch_forbidden.txt` → 404, as it should.
     - Result: **"patchmd5 version equal, skip patch ^_^"** → refresh-repository → shaders → **start-gameplay**.
     - **The in-game download centre** uses the same call after the title screen when the copy lacks optional packs, but with `"type":"patch"` and, instead of `downfile`, `"downlist":{"filelist":".../LocalData/Patch/orbit.txt", "size":…, "count":…}` and a `rooturl`. The list names archives (`Global/big2_…`) that only the CDN has. Answered as a finished job, the game finds them missing and asks again at once, 100 to 300 times a second (a full log and a busy CPU). `sdk.c` leaves these requests open.
     - **Optional packs** (voices, text languages, skins, story missions, ...). The game keeps the size of every pack in `LocalData/Patch/DownloadCenterInfo/<patch>/tag_size.txt` and the finished ones in `PackageTags_Has_Down.txt` next to it. Even a copy with everything from the download centre lacks some, and once the official servers close they cannot be downloaded any more (issue #23). `tools/packs.py` lists what your copy lacks.
  7. **Game start.** Script errors arrive through `Dump.PostInfoWithIdentifier` and are now logged in full (`sdk: game report`). Two loader bugs were fixed:
     - `localtime(0)` failed west of UTC (1969), because the CRT rejects dates before 1970. It raised `OSError EINVAL` in `Client/Public/Utils/TimeUtil.py`. `shim_time.c` now uses its own calendar arithmetic with Windows' time-zone rules; it also adds `timegm`.
     - `getFrameRate()` returned 0 (`ZeroDivisionError` in `GameConfig.ApplyFrameLimit`). It now returns the monitor's real refresh rate. `getTotalMemory()` returns RAM in MB.
  8. **TITLE SCREEN** ("Tap Anywhere to Start", NA server, version 202512181845 | 202612152206) after ~30 s. On the way the game:
     - calls `Channel.startEnvironment`, `setPropStr` and `setPropInt`;
     - opens a connection to `s.q.easebar.com:21308` (the server speaks first; not answered yet);
     - requests `whoami-ipv4.easebar.com/v7` (404);
     - calls **`Channel.login()`**;
     - opens the announcements WebView (`g108na-announcement.h5.easebar.com`, not implemented).
  9. **Login.** When the title screen is tapped:
     - The game calls `Channel.login()`. `sdk.c` answers the way the SDK does, from another thread: `Channel.NativeOnLogin(env, ch)` and then `NativeOnLoginDoneWithDetail(env, ch, 0)`. It is a local account, with no NetEase account involved.
     - **Loader bug fixed:** `close()` did not remove the fd from `epoll` sets. When the same number was reused, `EPOLL_CTL_ADD` returned EEXIST and asio closed the new socket without connecting. That is why the engine's HTTP requests after the first one never went out. `shim_fs.c` (`epoll_forget`) now does what Linux does.
     - The game requests `GET https://sm-g108-25he8v5o-prod-ws.nie.easebar.com:12104/xyq_service/login-server/auth?ns=6001&sauth_json=` (the "xyq_service"; `ns` 6001 = NA).
     - `LoginManager.OnXyqServerLogined` reads `sauth`, `token` and `pos` from the reply. With no `pos`, the queue screen appears ("Waiting to enter NA. 1 Lightbearers ahead of you"). With `pos: 0` it goes straight to `DoLoginGameServer2`.
     - The fields come from `tools/pycode.py`, which finds the live Python code objects in memory by their `co_qualname` and lists `co_consts`/`co_names`. It is read-only and does not decompile. In NetEase's build (Python 3.11+) the `str` header is 56 bytes.
     - **Word filter.** For character names and most text fields, the game calls `Channel.reviewNickName(name, id)` or `Channel.reviewWords(text, level, channel, id)`. It expects the result through `Channel.NativeOnReviewResult(env, ch, id, json)`, with `code` and `message`. The codes are in `ReviewWordsResultCode` (read with `tools/pycode.py --dict`): 200 passed, 201 intercept, 202 shield, 206 replace (by `message`), 207 warning, 100 error. `sdk.c` lets everything pass. The scripts (`EnSDKManager`) send one `reviewWords` request at a time, so a missing answer blocks every later one.
  10. **Gate (next phase).** `GetServerIpPort` takes the game server's IP from the client's server list (34.86.93.193, ports 4502/4504/4505/4506).
      - The client tries **UDP** first (KCP: there are `kcp_*` and `fec_*` options) and then TCP.
      - First TCP message from the client: **6 bytes `02 00 00 00 00 00`**. It then waits ~25 s for a reply and closes.
      - The protocol is NetEase's own (asiocore / `AsioGateClientMgr`, module `Core.RPC.mobilecommon`).
      - **Traffic captures of a real session** (the owner's own account, on an Android emulator, with Windows' built-in `pktmon` filtered to the game server). The captures themselves are private and not in the repo.
        - `pktmon etl2pcap` formats nothing on this Windows build (error 0x490, missing manifest). `tools/etwpkt.py` reads the `.etl` through the ETW consumer API (`OpenTrace`/`ProcessTrace`, which also decompresses) and extracts the raw IPv4 packets. `tools/pktflows.py` summarizes flows and `tools/tcpstreams.py` reassembles TCP connections.
        - The first capture was useless: a game accelerator/VPN on the user's side tunneled all traffic, encrypted. The second one was made without it.
      - **Real session (login, Haven, the Jiangshi Metro public space):**
        - The gate was **UDP port 4504 on another address**, not the IP in the client's list; the server or routing picks the address. There is also a UDP latency ping to `34.86.93.193:9999`: the client sends `n+<ms>` plus text padding and the server echoes it.
        - **4-step handshake**, 30-byte datagrams `conv(4) step(2) data(24)`:
          - C `ff00` (zeros)
          - S `ff00` + session id (4) + cookie (20)
          - C `0001` + id
          - S `0002` + id + cookie2 (20)
          - C `0003` + id + cookie2 with byte 17 incremented
          - S `0004` + 10 bytes
        - **KCP** with the standard 24-byte header `conv(4) cmd frg wnd(2) ts sn una len`, several segments per datagram. `conv` changes a few bits by direction and packet: it carries flags.
          - `0x51` = push
          - `0x56` = ack
          - `0x55` = ack list (u32 sns)
          - `0x83`/`0x84`/`0x86` = probes and window, as in the original KCP
          - `0x85`/`0x87` = a large segment split into an FEC group: `conv cmd group(2) idx(2) piece`. Joining the pieces except the last one (parity) gives back the segment.
          - `0xa8`/`0xb8` unidentified.
        - **Plain messages at the start:**
          - C sn0: `02 00 00 00 00 00`
          - S sn0: `07 00 00 00 00 00 08 b2 c2 b0 02`
          - C sn1: 265 bytes starting with `05 01 00 00 01 00 0a 80 02`, i.e. a 9-byte header + **256 = one RSA-2048 block**. Almost certainly the session key exchange.
        - After that everything is **encrypted**. The first messages of both sides share bytes (`?? 88 32 64 9? 57`), which points to a stream cipher with the same key in both directions.
        - `libGame.so` has no plain RSA keys (no PEM or DER); look for the key in memory or in the scripts.
        - Plan for the emulator: speak this KCP, and have **our** loader use a public key of our own, only on the local connection. The live service is not touched.
        - Tools: `tools/udpdump.py` (datagrams) and `tools/kcpdump.py` (handshake, segments, FEC, messages by sn).
    11. **The gate, emulated (first working session).** Everything below was found in the client
        (protobuf descriptors in `libGame.so`, live Python code objects, disassembly), not in the capture.
        - **Protocol definitions**: `libGame.so` embeds the serialized `.proto` files.
          `tools/protodesc.py lib.so client_gate.proto common.proto` prints them: `IGateService`
          (client → server: `seed_request`, `session_key`, `connect_server`, `entity_message`, …) and
          `IGateClient` (server → client: `seed_reply`, `session_key_ok`, `connect_reply`,
          `create_entity`, …), package `mobile.server`.
        - **RPC frame** on the KCP message stream: `u32 length` (of what follows) + `u16 method index`
          (position of the method in its service) + protobuf body. The capture's openings decode as
          `seed_request()`, `seed_reply(SessionSeed{seed})` and `session_key(EncryptString{256 bytes})`.
        - **Login key**: `Client/Core/RPC/AsioGateClient.py` passes an RSA public key (PEM, from the
          connection settings `clientconf['loginkey']`) to the native `asiocore.set_login_key(key, ispub)`.
          With `--server`, `loader/src/gate_key.c` replaces that method's entry in asiocore's Python
          method table (found by name at run time; the game's code is not patched) with a function that
          gives the native encrypter **the emulator's** public key, fetched over loopback from
          `http://drloader.local/gate-login-key`. The emulator creates the key pair in
          `runtime/server_pki/gate_login.*`. The official key is never used or stored.
        - **Session key**: `SessionKey{random_padding_header, session_key, seed, random_padding_tail,
          crypto}` encrypted with RSA **OAEP**. The key is 20 bytes; with `crypto` 0 both directions
          use **RC4** with that key (each direction its own state), covering whole RPC frames.
        - **conv words**: `AsioGateClient.__init__` calls `asiocore.set_kcp_sync_magic(679942943, 1675735946)`.
          The native code keeps H = magic1 | 0x80000001 (handshake), C = H & ~1 (data) and the mask
          M = magic2 | 1; a peer's conv is accepted when `((conv ^ H or C) & M) == 0`. The other bits
          are random, which is why the conv seemed to "change by packet". Conv bit 0 marks
          handshake/control datagrams (byte 4 = state, byte 5 = step).
        - **UDP redirect** (`shim_net.c`): datagrams to a public IPv4 (or IPv4-mapped IPv6) address or
          a fake host go to the emulator's UDP port with a 6-byte prefix naming the intended
          destination; replies carry it back and the game sees the original sender. The latency
          probe to port 9999 is echoed.
        - **Result**: on one port configuration the full chain works: handshake → `seed_request` →
          `seed_reply` → `session_key` (decrypted, seed matches) → `session_key_ok` → `connect_server`
          (RC4-decrypted, a fresh `clientid`) → our `connect_reply(CONNECTED)`.
        - **Session options come from the server.** The 4 bytes after the step in the server's `ff00`
          and `0002` replies are an option word, not a session id (client handler near
          `libGame.so+0x3e94850`): bit 2 = enforce encryption (seed/session key/RC4), bit 6 = an FEC
          setup, bits 7 and 29 other connection flags, bit 0 a socket flag. With random bytes there
          every session came out different (plain, FEC frames `0x13`, a 1-byte-wnd "short head", or
          silence). The emulator now sends the real server's word `a727c206`; every session is then
          encrypted, on any port, and reaches `connect_reply`.
        - The client's own connection settings (`LoginUtils.CONNECT_CONFIG`, read live with
          `tools/pycode.py PID kcp_short_head --dict`): `enforce_encryption` True, `zipped_channel` 3,
          `protocol` KCP, `unreliable` False, `fec`/`fec_xorc`/`fec_dynamic` True, `msgpack` True,
          `kcp_short_head` False, `connected_timeout` 10.
        - **Next: the game layer.** After `connect_reply` the client waits for the server to create
          its first entity. `mb_gate_client::create_entity` builds a native entity
          (`libGame.so+0x3f04f00`) and then calls the Python handler `create_entity(md5, index, eid,
          info)` (same signature as `AsioGateClient.destroy_entity`). The class naming (`Md5OrIndex`)
          and the `info` encoding (msgpack is on) are not known yet: the emulator can send a test
          entity with `DRGATE_ENTITY=<class>` (`DRGATE_ENTITY_MD5=raw|hex`). The game's Python log is
          silent in release builds, and its bytecode uses **remapped opcodes** (see step 12).

12. **Reading the client's Python (opcode table).** The game embeds CPython **3.11.2** (paths in
    the binary) with NetEase's own opcode numbers. Rebuilt in three steps, all from the user's copy:
    - `tools/pydump.py PID runtime/pycode_all.json` dumps every live code object (~73,000 after
      login: qualname, file, consts, names, locals, bytecode, exception table). The dump holds the
      game's scripts in compiled form and stays in `runtime/`.
    - `tools/opmap.py runtime/pycode_all.json dump/apk/lib/x86_64/libGame.so runtime/opmap.json
      --py311 <any CPython 3.11>`: the frozen standard library (importlib, os, codecs, encodings,
      ...) and the `Lib/*.py` modules are CPython's own sources, so compiling them with 3.11 and
      pairing instruction by instruction gives the numbering (~4,000 functions, 93 opcodes, no
      conflicts). The interpreter's `_PyOpcode_Caches`/`_PyOpcode_Deopt` arrays (found as the
      256-byte tables that agree with it) list the 110 base opcodes and the specialised families;
      the 16 the stdlib never uses (match, async for, except*, ...) are named from their handlers
      in the computed-goto table `opcode_targets` (evidence in the tool). The table is generated,
      not committed.
    - `tools/pydis.py runtime/pycode_all.json runtime/opmap.json PATTERN [--file]` disassembles
      like `dis` (consts, names, locals, jumps, exception table); specialised instructions show as
      their base opcode with `*`.
    - `tools/tables.py runtime/pycode_all.json [NAME ...]` prints the game's data tables
      (`Client/Data/*.py`: spaces, map pins, items, weapons, quests, shops, seasons, ...) as JSON.
      Each module passes one bytes constant to `taggeddict`; the format is described in the tool.
      The tables name the ids and fields that the client expects from the server. The game loads
      some of them only when it needs them. Like the dump, the output stays in `runtime/`.
    Findings so far: `AsioGateClient.connect_reply` only sets `status` (`ST_CONNECTED` when the
    type is `REPLYTYPE_CONNECTED`). `AsioGateClient` has **no Python `create_entity`**: the native
    gate client builds the entity from the classes registered with `asiocore.regist_class(name,
    cls)` (done by `AsioArea.InitClassAsioProperties` from each class's `OnEntityClassRegistered`)
    and then calls `on_create_entity(entity)`. The account entity class is `Account`
    (`Client/Login/Account.py`; `Init` stores `Game.PlayerAccount` and sends
    `ReqClientRecorderUploadRate`). Sending `create_entity` with type md5 = `"Account"` or
    `md5("Account")` does nothing: see step 13.
13. **The account entity and entity RPCs** (2026-12-22). Found with a new loader option,
    `--trace-at LIB+0xOFF[@N]` (repeatable): it plants an `int3`, logs the registers, what they
    point to and the return addresses for the first N hits, and re-arms itself with the trap flag.
    - **Compressed channel.** After sending `connect_server` the client calls
      `enable_compressor(True)` (`AsioGateClient.on_server_connected`); from then on every message,
      both ways, is one zstd stream for the whole session, flushed at each message, and RC4 is
      applied on top. Bit 5 (0x20) of the session options word sent in the handshake selects it.
      Without it the client silently drops every reply after `connect_server`.
    - **Ids are text**: a base64 BSON ObjectId (16 characters), like the client id. Binary ids raise
      `UnicodeDecodeError` in the client.
    - The client's gate handler is `AsioGateFirstClient`, which has no `create_entity`: the account
      comes with **`area_create_entity`** (`AreaCreateEntityMsg`: name = class name `"Account"`, id,
      guid, `type = CT_GLOBAL` (1), `nospace`). `CT_ENTITY` needs a loaded space (lambda at
      `libGame.so+0x349c6f0`); a global entity goes straight to the class lookup and creation
      (`+0x33d6660`), and `Account.Init` runs.
    - **Entity RPCs.** The client calls server methods with frame method `0x8000`, whose body is a
      frame of `IGameService` (`entity_method`, index 9, `AreaMessage`); the server calls client
      methods with `IGateClient.entity_method` (`AreaMessage` with type `MT_GAME_CLIENT`). The method
      is `Md5OrIndex.index` (zigzag varint): `low31(md5(name + salt)[-4:])` read big endian
      (`Client/Core/RPC/RpcIndex.py`), and both salts (`SEND_RPC_SALT`, `RECV_RPC_SALT`) are `"0"`.
      Arguments are a msgpack array in `smsgpack` (field 11, `isarray` set). `server/mpack.py` is
      a small msgpack codec; `tools/rpcnames.py` hashes every identifier in the code dump into
      `runtime/rpc_names.json` so the emulator log names the client's calls.
    - First exchange: `Account.Init` sends `ReqClientRecorderUploadRate()`, the emulator answers
      `RefreshClientRecorderUploadRate(0)`, with no script errors. The login screen then waits on
      "Loading...": the account still needs the server's login replies (`OnLogin`,
      `GameDBAvatarsRet`, ...). `DRGATE_ENTITY` picks the first entity (default `Account`; `none` stops after the handshake).
14. **Login, character creation and the player entity** (2026-12-22).
    - **Link keepalive.** The client drops a link that receives nothing for ~5 s (timer at
      `libGame.so+0x3db4870`: per-link last-receive time against a timeout). The real server is
      never that quiet; the emulator repeats the ack of the last segment after 1 s of silence.
      With traffic flowing, the client's step-0000 control datagram comes every 5 s, identical
      within a session (a heartbeat); the emulator echoes it with bit 2 set, like the real
      server's own (whether that is needed is not confirmed).
    - **Account login** follows the client: `AllowLoginNow(timestamp, zone, isFullLogin)` (the
      zone is a pytz name and sets the server time zone; schedule-based components fail without
      it), the client answers `LoginSAuth(...)` with the login server's token, the server replies
      `OnLogin(sdkUid, token, aid:int)` and `GameDBAvatarsRet({roleid: info}, username)`. A new
      player gets an unfinished character (`login_step` M2Done), for which the client opens the
      full role screen (body, face, hair, name). An empty dict does that only in client 1.3: with
      isFullLogin, 1.4 asks for a character without a name by itself (`'noName': True`), and
      without isFullLogin it opens only the name screen (issue #29).
      `AccountName.FetchNames(sex, onlyRandom, lang)` is answered with
      `RefreshRandomNewName(usedNames, randomNames, registerName)` (our own generator).
    - **Character creation**: `ReqCreateAvatar(prefabID, name, faceData)` ->
      `OnCreateAvatarResult(0, roleId)`; roleId is a ten-digit int in RPCs and a str in the list.
      With isFullLogin, `faceData["uid"]` is the unfinished character to complete.
      Characters are kept in `runtime/gate_db.json`; the list entries need `pub_info`
      (`teamLevel`, `region`, `name`, `lastOnline`; for the role screen also `bodyType`, `voice`,
      `pronoun`) and `region`. With a finished character listed the
      client calls `ReqAvatarLogin(uid)` -> `OnLoginAvatarResult(0, uid, "")`, and waits for the
      player entity: `area_create_entity` of class `PlayerAvatar`. It is created, its components
      start and it calls the server (`System.ClientKeepAlive`, `ClientPing`, privacy, QoS, ...).
    - **Property encoding** (`PropItem`): `PropValue` -> int (`ivalue`), float (`fvalue`,
      `dvalue`), str (`svalue`, bytes with `isbyte`) (`+0x3ee1a30`); a `PropItem` with `oper` 45 is
      a dict (its `dict.item` entries carry the key in `name`), 44 a list (`+0x3ee1aa0`).
      `AreaCreateEntityMsg.param` becomes the `bdict` argument of `init_from_dict`, which the
      Python side ignores. Entity properties travel in `props` (`AoiProp.props`) and are applied
      by `+0x3012f30` before `init_from_dict`; that function switches on `oper`. The assigning
      opers are typed: **6 int, 7 float, 8 str** (an int sent with 8 arrives as a str), 9 an
      `area_list`, 10 an `area_map`; 0 is ignored, 1/2 also create a list/map, 3/4/11 do not
      store the value. The elements of a list or map need an oper too (`+0x30201b0`): 34 int, 35
      float, 36 str, 37 list, 38 map. `IGateClient.update_aoi_props` (`AoiProp`) changes
      properties later, and the client's listeners run.
      With typed values the player entity initialises with no errors. The schema of `PlayerAvatar` (live dict of property
      types: `charid`/`name`/`account` PStr, `uid`/`aid`/`level`/`bodyType`/`voice` PInt,
      component properties prefixed `Equip_`, `Weapon_`, ...) shows the character id is `uid`
      and the model is `charid` (a `BaseModel.Data` key; empty -> `KeyError ''` in the dress and
      audio components).
    - **Login step**: `LoginManager.OnUnDoneAvatarLogin` reads the list's `login_step`
      (`UConst.AvatarLoginStep`: M1 10, M2 20, M2Done 29 = role screen, Done 30); 0 is logged as
      unknown. The emulator does not emulate the tutorial steps: a character is M2Done until its
      creation and Done from then on.
    - **Entering a map** (`DRGATE_SPACENO`, default 100101, the Tower; 0 = stay at the
      character list): the server calls `PlayerAvatar.OnTeleportIn(spaceno, spaceid, position,
      direction, pitchAngle, exData)`; `spaceid` must be an entity id (base64 ObjectId),
      `TeleportIn` itself is not an RPC. The spawn point (`DRGATE_SPAWN`, default `-31,6,110`)
      is a position the client recorded in that space; (0,0,0) is under water. The client then
      sends `update_pos_info`, `State.EnterState('Teleport')`, `SetSpaceChangeFinished`,
      `Space.OnTeleportDone`, `AvatarLogin.OnLoginProcessComplete`, ... and shows the season
      screen and then the HUD in Haven.
    - **Crash after entering (fixed)**: a few seconds in, the process crashed reading
      `fs:[0x28]` inside a 565 KB block of code that the game maps itself (an ELF loaded by its
      own loader at `libGame+0x3785930`, header wiped) and makes executable with `mprotect`.
      `fs:[0x28]` is bionic's stack canary; on Windows `fs` is not set up, so the same rewrite
      the loader applies to every library (`fs:` -> `gs:`, `elf_patch_fs_range`) is now applied
      in `sh_mprotect` to non-ELF memory that becomes executable. Nothing in that code is
      skipped or changed otherwise. `--crash-dump-alloc` saves the private allocation a crash
      happens in (`runtime/crash_alloc.bin`) for this kind of diagnosis.
    - **Player properties needed in the world**: `hp`/`maxhp`/`shield`/`maxshield` (floats;
      `MainBloodNewUI.SetHpProgress` divides by `maxhp`) and `Reliquary_nowReliquaryID`
      (`DRGATE_RELIQUARY`, default 108; `NewDoubleJumpAdapterComponent` looks it up in
      `ReliquaryData`).
    - **Current role**: `Role_roleID`, the `RoleData` key of the playable character: `"h"` plus
      the reliquary id (`h108` for 108; the `g…` entries are trial roles). Without it the Ghost
      menu's CHARACTERS button opened the list with `roleID ''` and failed in
      `CharacterListUI.UpdateCurRoleReliquaryRedDot` (`TypeError 'NoneType' object is not
      subscriptable`); with it the character screen shows Estela. Weapons still show "Loading"
      (no inventory yet). The tables were read with `tools/tables.py` (`RoleData`,
      `ReliquaryData`). `DRGATE_PROPS` (a JSON object) adds or replaces player properties, for
      experiments like this one.
    - **Weapons on the character screen**: the screen's two weapon cards read
      `Equip_weaponUid` (slot -> weapon uid; slots `UConst.EQUIP_SLOT_KINETIC` "kinetic" and
      `EQUIP_SLOT_ENERGY` "energy"), `Backpack_weaponData` (uid -> weapon record: `uid`, `weaponID`
      (a `WeaponData` key), `level`, `exp`, `enhanceLevel`, `fixPerk`, `masterWorkPerk`,
      `catalystPerk`, `gotTime`, `isNew`, `isFocus`, `isSpare`, `equipTime`, `bulletNum`,
      `bulletNumMask`, `ammoNum`, `score`, `dyeColor`, `perkList`, `canSelectFixPerkList`,
      `canSelectPerkList`, `enhanceCost`, `moduleDict`, `perkLevel`, `resonancePerk`,
      `exoticResonance`, `perkEchoLevel`) and `Role_roleData[roleId]` (`roleId`, `primeLevel`,
      `equips`, `dresses`, `level`, `exp`, `score`, ...; weapons are put on a role with
      `Backpack.PutOn(uid, roleID)`). These are map properties, which reach the client since the
      element opers 34-38 (PR #35). `gate.loadout` gives the role the weapons of its trial version in
      `RoleData` (`g108`: `Slot1Weapon` `aw02b03`, `Slot2Weapon` `aw16b01`; `WeaponData.energyType`
      1 kinetic, 2 energy), or those two without the user's tables. The screen then shows Estela
      with a pulse rifle and a machine gun at level 1, and she is listed as owned.
    - **Season**: `Season_seasonID` (`DRGATE_SEASON`, default 6, Season of Revival). Without it the
      player stays in the pre-season, whose title picture is missing (a white box; issue #27). The
      season's start screen comes back after every login and travel while
      `Season_showedSeasonID` is lower. The client calls `Season.SetShowedSeason` when it opens
      the screen; the emulator keeps that with the character (`showedSeasonID`) and changes the
      property in the client.
    - **Fast travel** (issue #34): a tap on the radar opens the map, and FAST TRAVEL on a pin calls
      `Map.InteractPin(pin)`, a key of the table `DestinationMapData`. The emulator answers with
      `OnTeleportIn` to the pin's `transportSpace` and position, which works from any place to any
      other. It reads them from the user's own table (step 12); without it the button does nothing:
      `tools/tables.py runtime/pycode_all.json DestinationMapData --out runtime/tables`.
    - **The people of a place** (issue #36) belong to its level scripts, `serverSpaceEvents` in the
      table `SpaceData`. Bystanders (`OfflineStaticNpcData`) and sounds are made by the client
      itself, for every script in the player's map property `joinEtsData` ({script: 1};
      `OfflineObjMgr.CreateStaticEntity`). Characters (`Ets2Data/NpcEtsExportData`) are entities of
      the server: `area_create_entity` with class `Npc`, type `CT_ENTITY`, a position and the
      `spaceid` of the last `OnTeleportIn`, sent after `Space.OnTeleportDone`. Their looks, name and
      icon are the `Property` of `BasePrefab/NpcPrefab`; without `charid` the client raises
      `KeyError ''`. `rotation` is [0, degrees, 0], 0 = north. No table says where they look. The
      client drops them at the next travel.
      About a second later the client asks for their states (`State.GetStateDataFromClient(id)`).
      The answer is `State.SyncStateData(player id, state data)` on the character. In the state
      `Interact`, `showWeapon` and `idleAnim` apply; without it they stand as if they held a rifle.
      The emulator needs these tables in `runtime/tables`: `DestinationMapData SpaceData
      BasePrefab/NpcPrefab Ets2Data/NpcEtsExportData`. A dump made in Haven has all four.
    - **Fresh setups**: client calls arrive by index, so the names of every `cs_*` handler are
      registered at start-up; before, without `runtime/rpc_names.json`, `LoginSAuth` was never
      handled and the client showed error 10050 (issue #1).
    - **Emulator UDP on Windows**: keepalives sent to a client that has exited come back as ICMP
      port unreachable; with the default `SIO_UDP_CONNRESET` the next receive fails and asyncio's
      proactor stops reading the socket, so the next run hung at "Loading..." on the title
      screen. The gate socket now has that report switched off (`gate.udp_socket`).
    - **Pings.** Entity RPCs to a component use the client-side component name: the client
      calls `System.ClientPing(ts, rtt)` and is answered with `PlayerSystem.ClientPong(ts)`
      (`PlayerSystemComponent.IsTimeOut`). Once in a space the client also sends the gate
      method 26 `ping` (`Ping{clientid, entityid, stamp}`, every 2 s); the emulator echoes it
      through `IGateClient.ping`. Without that echo the HUD shows no latency and, after a
      while, "Network unstable. Please try again. Error Code: 11250" (BACK / RETRY). With it
      the HUD shows 1 ms and the game stays in Haven with no errors.

## Milestones
- **M0, Toolchain**: LLVM/clang + CMake + Ninja.
- **M1, Loader**: map the ELF, relocations, imports resolved by stubs that **log every call**, `fs`→`gs` rewrite. Goal: run `libGame`'s constructors without crashing.
- **M2, Engine init**: fake JNI + lifecycle (`NativeRegisterClass`, `NativeOnStart`, `NativeOnSurfaceCreated`), AAssetManager over the APK, data paths pointing to `dump/data`. Goal: engine logs showing it loads scripts/packages.
- **M3, Image**: HWND + Vulkan. Goal: the first frame / splash.
- **M4, Input and audio**.
- **M5, Login and server emulator**: replace `Channel` (SDK) with an offline login, then emulate the gate.
