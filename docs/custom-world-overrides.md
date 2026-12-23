# Local Server List (`/viper.txt`) and `server_content` Overrides

This note documents how `server/drserver.py` resolves local override files and the built-in
`/viper.txt` server-list fallback, and how they differ from publisher-documented server options.

## Publisher boundary vs. local emulator

- **Publisher-supported options**: NetEase's official launch FAQ and regional server notices cover
  only the four online regional servers (NA, LATAM, APAC, EMEA), with shared sign-in across
  NA/LATAM and APAC/EMEA. There is no publisher-supported custom world selection, private server
  hosting, or catalog import.
- **Keep independent signals separate**:
  - A loader or device language setting (`docs/language-selection.md`) does **not** select or prove
    server region eligibility.
  - Reaching a title or updater screen does **not** prove update completion
    (`docs/picker-evidence.md`, `docs/version-compatibility.md`).
  - Space numbers (such as `100101`) identify in-game destinations, not server-directory entries
    (`docs/offline-events.md`).
- **Local emulator scope**: Everything below applies **only** when running `drloader --server PORT`
  against `server/drserver.py` on `127.0.0.1`. Nothing leaves loopback.

## `drserver.py` request precedence (`route()`)

For each incoming HTTP/HTTPS request on `127.0.0.1`, `server/drserver.py` evaluates routes in this
order (hostnames are matched case-insensitively):

1. **`runtime/server_content/<host>/<path>` (`GET` only, excluding `drloader.local`)**:
   - Highest precedence for CDN and server-list files (including `/viper.txt` and `/pl/Global_*`).
   - Paths are strictly confined under `runtime/server_content/<host>/`: invalid hosts (`..`, `/`,
     `\`, `:`, NUL) and path escapes (`..`, backslashes, drive letters, NUL) are rejected.
   - Internal `drloader.local` endpoints (`/gate-login-key`, `/offline-events`) are never shadowed
     by `runtime/server_content/`.
2. **`dump/data/com.netease.g108na/files/LocalData/Patch/<name>` (`GET` only)**:
   - Matched when the host is a valid `*.update.easebar.com` subdomain and the path starts with
     `/pl/Global_<name>` (strictly confined under `LocalData/Patch/`).
3. **Built-in `/viper.txt` loopback fallback (`GET` only)**:
   - Matched when the host is a valid `*.update.easebar.com` subdomain, the path is `/viper.txt`
     (query string ignored), and no `runtime/server_content/<host>/viper.txt` override exists.
   - Returns `200 text/plain; charset=utf-8` with:
     ```text
     America 1 1 NA 6001 publish_gb 192.0.2.1:4502:1:1:11 America
     ```
4. **Built-in JSON / PEM endpoints**:
   - `*/sdk/server_time` (ticks optional `--events` calendar if enabled)
   - `drloader.local` `GET /offline-events` (when `--events` is enabled)
   - `drloader.local` `/gate-login-key`
   - `*/login-server/auth`
5. **Fallback**: `404 Not Found`.

## `/viper.txt` override format and `shim_net.c` IP rule

`LocalConfig.pyc` / `LoginUtils.GetRemoteServerList` parses `/viper.txt` as 8 space-separated
fields:

```text
REGION_NAME ONLINE_FLAG ONLINE_NUM NAME HOSTNUM BRANCH IP:PORT:COUNT:STEP:ZONE SERVER_REGION
```

- **Line endings**: Use strict LF-only text with **no `\r` (CR)** and **no trailing newline**.
- **Gate IP requirement (`loader/src/shim_net.c`)**: Do **not** use `127.0.0.1` (or any `127.x.x.x`
  address) in a local `runtime/server_content/<host>/viper.txt` override. `shim_net.c`
  (`udp_redirect_target` and `sh_connect`) treats raw `127.x.x.x` as direct loopback and **skips**
  wrapping Gate UDP/TCP traffic to `drserver.py` on `--server PORT`. Use a non-routable RFC 5737
  TEST-NET IPv4 address instead (`192.0.2.1`, `198.51.100.1`, or `203.0.113.1`), which `shim_net.c`
  redirects strictly to `127.0.0.1:PORT` with zero external traffic.

## Verification

Run the offline regression suite from the repository root using Python 3.14:

```powershell
python -I -B -m unittest discover -s server/tests -p test_viper_fallback.py -v
```

<!-- -G -->
