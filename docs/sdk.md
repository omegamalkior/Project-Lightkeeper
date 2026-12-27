# NetEase SDK and start-up services: what the local server has to answer

On a phone, the game reaches NetEase's account and patch services through a Java SDK ("UniSDK").
The loader does not run that SDK: `loader/src/sdk.c` takes its place. This page lists what the
client asks for between start-up and login, what answers it today, and which official services need
no replacement.

Evidence levels used below:

- **Code**: read in this repository, or observed in the runs recorded in `docs/port.md` (M5).
- **Saved reply**: read in a copy of the official service's replies made in December 2026 by
  LilBigJP. The copy is not in the repository, because it is game data.
- **Not verified**: reported to us, but not confirmed by either of the above.

## Summary

| Need | Answered by | State |
|---|---|---|
| SDK initialised, device id | `sdk.c` | Works (Code) |
| Server time | `drserver.py`, `route()` | Works (Code) |
| Patch check | `drserver.py`, from the user's `dump/` | Works (Code) |
| Server list | `drserver.py`, `route()` | Answered; not seen in the game yet (Code) |
| Account login | `sdk.c`, a local account | Works (Code) |
| Login server and queue | `drserver.py`, `route()` | Works (Code) |
| Word filter | `sdk.c`, everything passes | Works (Code) |
| IP lookup (`who.nie`, `whoami-ipv4`) | 404 | The client carries on (Code) |
| Optional resource packs | request left open | Cannot be downloaded offline (Code) |
| Announcements | `didFailLoading` | No content, see `docs/webview.md` (Code) |

## Start-up

The Java SDK reports `Channel.NativeOnInitialized` by itself. `sdk_started()` makes that call, and
`isInitialized()` returns true. The device id (`getPropStr("UDID")`) is random, created once per
installation and kept in `runtime/sdk_udid.txt`.

`GET https://mgbnaeast-g108na.unisdk.easebar.com/g108naxx2gb/sdk/server_time` is answered with the
current time. `{"code": 0, "time": <unix seconds>}` is enough.

## Patch check

The launcher downloads through `Channel.downloadExtendFunc`. `sdk.c` fetches each URL from the local
server and reports it with `NativeOnDownloadFinish` (message format: `docs/port.md`, M5 step 6).

The server answers `g108na.update.easebar.com/pl/Global_<name>` with the user's own
`LocalData/Patch/<name>`. A file at `runtime/server_content/<host>/<path>` takes precedence.

`Global_patchmd5_android64_emulator.txt` decides whether there is anything to patch:

| Line | Content | Evidence |
|---|---|---|
| 1 | Patch version, for example `202612152206` | Saved reply |
| 2 | MD5 of `patchlist_android64_emulator.txt` | Saved reply: matches the saved list |
| 3, 4 | Two more version numbers | Meaning not verified |
| rest | JSON: preview channels and an `@metadata@` block | Saved reply |

Because the server returns the copy that the game itself saved, the versions are equal and the
launcher skips patching ("patchmd5 version equal, skip patch"). The full patch list is therefore not
requested from the CDN in this flow. `Global_patch_forbidden.txt` gets a 404. The official file holds
lists of blocked GPUs, CPUs and devices (Saved reply), and the client starts without it (Code).

## Server list

The title screen requests `https://g108na.update.easebar.com/viper.txt`, and tapping it requests the
list again (`GetRemoteServerList`). Any answer but 200 is `HTTP_ERROR`: the client shows "Failed to
acquire server info. Please check the network environment and try again. Error Code: 10050" and goes on
with the list in its own save (`LocalData/Save/Config`), so the login still works.

The list has one server per line and nine fields with a space between them:

| Field | Example | Use |
|---|---|---|
| 1 | `US` | Region (assumed from the value) |
| 2, 3 | `1`, `0` | The client's log text calls them the status |
| 4 | `NA` | Name on the title screen |
| 5 | `6001` | Host number, `ns` in the login below |
| 6 | `local` | Branch, only for the client's reports |
| 7 | `34.86.93.193:4500:8:1:11` | First port, number of ports, step, zone; several with commas |
| 8, 9 | `America`, `6001` | Meaning not verified |

## Login

1. The game calls `Channel.login()`. `sdk.c` answers from another thread with `NativeOnLogin` and
   then `NativeOnLoginDoneWithDetail(0)`. This is a local account. No password, NetEase account or
   official token is involved.
2. The game requests `/xyq_service/login-server/auth?ns=6001&sauth_json=` (`ns` 6001 is NA).
   `sauth_json` is empty with our SDK stand-in.
3. `LoginManager.OnXyqServerLogined` reads three fields of the reply:

| Field | Our value | Use |
|---|---|---|
| `pos` | `0` | Place in the queue. 0 enters directly; without it the queue screen stays |
| `token` | random, made for each login | Only our game server sees it |
| `sauth` | `"local"` | Only our game server sees it |

The game server is a separate subject: see `docs/port.md`, M5 step 10 onwards.

## Official services that need no replacement

None of these appears in the start-up and login flow recorded in `docs/port.md`. `drserver.py` has no
route for them and answers 404.

| Service | What it returned | Why it is not needed |
|---|---|---|
| Account API (`sdk-os.mpsdk.easebar.com`) | JSON with `code` and, for the configuration, `game_config`: the sign-in methods and their buttons (Saved reply) | The Java SDK is its client, and the loader replaces that SDK |
| Orbit configuration (`impression.update.easebar.com`) | Alternative CDN hosts and their addresses (Saved reply) | `sdk.c` replaces the downloader |
| `dns.update.easebar.com/hdserver` | Base64 JSON with the address lists `mainland` and `oversea` (Saved reply) | The loader resolves every name to loopback. Two of the three `oversea` addresses are the ones the Orbit configuration gives for NetEase's HTTP DNS, so this looks like a list of DNS servers, not game servers |
| Legal texts (`protocol.unisdk.easebar.com`) | Agreement texts and button labels (Saved reply) | Shown by the Java SDK (Not verified) |
| Feature configuration (`g0.gsf.easebar.com`) | `{}` in both saved files (Saved reply) | No content |
| APK updates (`unifix.easebar.com`) | "no target version" for this client (Saved reply) | There is no update to install |

If a later client version does ask the local server for one of them, `runtime/server.log` shows the
request followed by `-> 404 (unknown endpoint)`. Add the route then, with the fields that the client
reads.
