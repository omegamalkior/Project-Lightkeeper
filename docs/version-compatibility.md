# Android Build and Patch Compatibility

Use **1.3.61482375** (x86_64) as the primary offline control build. Record the Android `versionName`/`versionCode`, CPU ABI, engine build ID (`assets/__version`), and installed patch ID (`LocalData/Patch/pkgversion`; keep `LocalData/Patch/orbit.txt` separate as the optional-pack download list, see [`port.md`](port.md)) separately. Matching the APK version alone does not guarantee that a saved `LocalData/Patch/` directory matches the client's engine build.

Public store listings (Google Play `com.netease.g108na`, Apple App Store `id1593326563`), storefront country, loader language settings ([`language-selection.md`](language-selection.md)), and client typing notes ([`text_input.md`](text_input.md)) do not establish server region, active hotfix, catalog completeness, or update completion.

## Compatibility matrix

| Android build | Engine / installed patch | Observed offline stage | Notes & next check |
| --- | --- | --- | --- |
| 1.0.55905540 | Unknown / unknown | [Issue 1](https://github.com/KIexster/Project-Lightkeeper/issues/1) reported a fresh-setup login failure (fixed upstream in `3dc99a4e`) and a later Haven report. | Verify on an identified revision with a matched package and patch set before attributing behavior to 1.0. |
| 1.3.61482375, x86_64 | `202512181845` / `202612152206` | Primary verified offline control. Clears patch check and Error 10050 (via `server/drserver.py`'s local `/viper.txt` RFC 5737 loopback redirect), reaches title (`Server: NA` from that local list, not a store region), and completes local login and Gate UDP/KCP handshake through character creation. | Continue validating Haven world entry and restart repeatability on clean disposable `runtime/` folders; compare cold vs. preserved Vulkan driver records if 1028/1029 recur. |
| 1.4.64158322, x86_64 | `202608201744` / matching 1.4 patch required | Mixing a 1.3 `LocalData/Patch/` dump (`pkgversion` starting `202512181845`) with the 1.4 base (`202608201744`) triggers `new_package=True` and launcher error `1028`; completion callbacks for 38 reconstructed chunks did not clear it. | Requires a matched 1.4 (`202608201744`) `LocalData/Patch/` dump and merged asset-pack splits before testing offline 1.4 startup; do not treat reconstructed blocks as equivalent. |
| 1.4.64158322, ARM64-only sets | Unverified / unverified | Package inspection only. No `lib/x86_64/libGame.so` present. | Incompatible with `drloader` unless paired with the matching x86_64 ABI split. |

## Monolithic vs. split APK layout

- **1.3.61482375 (monolithic APK)**: `base.apk` contains `assets/Engine.mpk`, `assets/Engine.mpkinfo`, `assets/Resources.mpk`, `assets/Resources.mpkinfo`, and all 32 `lib/x86_64/*.so` libraries. If a staged `dump/apk/lib/x86_64/` folder only contains `libGame.so` and `libNgSocialNet.so`, extract the remaining `lib/x86_64/*.so` entries from `base.apk` into a disposable `--lib-dir` if audio/video/helper libraries are needed.
- **1.4.64158322 (split APKs)**: `base.apk` holds `assets/Engine.mpk`, while `assets/Resources.mpk` and additional resource packs live in separate asset-pack splits, and `lib/x86_64/*.so` lives in the x86_64 ABI split. Inspect every split (package counts alone do not prove x86_64 support, and ZIP entries establish presence only), merge required asset-pack splits into the APK passed to `--apk`, and extract `lib/x86_64/*.so` into `--lib-dir`.

## Offline verification checklist

1. Follow [`CONTRIBUTING.md`](../CONTRIBUTING.md). Keep `dump/` read-only and use a fresh disposable `runtime/` directory per test run. Keep `dump/internal/` empty unless specifically testing saved local state so no personal account tokens are exposed. Confirm that each asset index (`.mpkinfo`) and archive (`.mpk`) opened for reads refer to the same archive; a mixed pair previously caused a resource crash before patch testing.
2. Verify that `assets/__version` inside the APK and `LocalData/Patch/pkgversion` in the patch directory share the same engine prefix (for example, `202512181845` for 1.3) and that `patchlist_android64_emulator.txt` matches `patchlistMd5`. Keep mapping revisions such as `202608141115` separate from installed patch IDs; an incremental pack requires its original base. Do not mix patch dumps across engine generations or treat optional language packs as a complete update.
3. Ensure stale writable indexes under `runtime/` cannot shadow a replaced lower-layer archive when switching builds; start from an empty disposable `runtime/` when changing game versions. Error codes (`1028`, `1029`, `10050`) alone do not identify a root cause without stage and index evidence (see [`picker-evidence.md`](picker-evidence.md)).
4. Run the offline eligibility preflight regression suite (`python -I -B tools/eligibility/test_current_preflight.py`) when updating inventory or split-layout rules in [`tools/eligibility/current_preflight.py`](../tools/eligibility/current_preflight.py).
5. Record the build version, source commit, cold vs. repeat start, furthest stage reached (package open, patch check, title, local login, Gate handshake, Haven world entry, HUD, restart), and any error code. Keep all game assets, profiles, and raw logs private.

<!-- -AA / -G -->
