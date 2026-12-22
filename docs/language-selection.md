# Checking language selection across restarts

Use this checklist to distinguish an unavailable text pack from an ignored
preference. It describes a proposed offline acceptance test. No in-game
language switch or voice pack has been verified by this test.

## Where the default comes from

| Loader source | What to inspect | Current value |
| --- | --- | --- |
| [Java handlers](../loader/src/android_app.c) | `h_getLanguage` and `h_getCountryCode` | `en` and `US` |
| [Android configuration](../loader/src/shim_android.c) | `sh_AConfiguration_new` and `sh_AConfiguration_fromAssetManager` | Both set `en` and `US` |
| [System properties](../loader/src/shim_system.c) | `persist.sys.locale` and `ro.product.locale` | Both return `en-US` |

Check both configuration paths. Refreshing from the asset manager can
overwrite a value set only at construction. These defaults alone do not
tell us whether the game honors a separate saved selection. The C library
locale in [the character shim](../loader/src/shim_ctype_wchar.c) is a
separate setting.

## Offline test

Use an isolated disposable profile and an authorized, matching offline
installation. Keep source data read-only. Record only locale codes, pack
availability, fallback reasons and pass/fail results.

1. Establish an English baseline. List the choices actually offered and
   check whether each text pack is available to the running build.
2. Try each available choice. Include Japanese, Simplified Chinese,
   Traditional Chinese and Latin American Spanish where offered. Keep the
   voice preference unchanged. Check a menu label, localized image, quest
   objective, spoken subtitle and cinematic caption separately.
3. Close normally, then cold start twice with the same test profile.
   Compare the requested choice, effective catalog and voice setting on
   each launch. Return to English and check for stale images or labels.
4. In a synthetic fixture, make the preferred pack unavailable for one
   launch, then restore it. Expect a readable fallback and recovery of the
   original choice. Repeat with one missing string in an available pack.
   Only that string should fall back.

## Interpreting a failure

| Observation | Next check |
| --- | --- |
| Selection persists but the pack is unavailable | Check pack discovery, revision and mount order before changing locale defaults. |
| Choice resets after a cold start | Check preference writes, startup read order and configuration refresh. |
| Choice survives but all text stays English | Compare the requested code with the catalog actually resolved, including script and region. |
| Only some labels or images stay English | Check per-key fallback, intentionally shared images and cache invalidation. |
| Correct text has missing glyphs or clips | Check the selected font chain and layout at the same window size. |
| Voice stays English | Verify which dubs are offered and installed independently of text. |

Mark unreachable screens as untested. A passing synthetic fallback check
cannot establish catalog completeness, subtitle timing or in-game persistence.
