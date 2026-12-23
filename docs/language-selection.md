# Selecting the loader language

From the repository root, pass a language once. For example, to select Japanese
without launching the game, then check the saved choice in a new process, run

```powershell
.\loader\run.ps1 --language ja --show-language
.\loader\run.ps1 --show-language
```

Both should print `ja ja-JP` among the build messages. Launch normally with
`.\loader\run.ps1` to reuse the selection. Omit `--show-language` when
changing the selection and launching in one step.

| Choice | Option | Android locale |
| --- | --- | --- |
| English (default) | `en` | en-US |
| Japanese | `ja` | ja-JP |
| Simplified Chinese | `cn` | zh-CN |
| Traditional Chinese | `hk` | zh-HK |
| Latin American Spanish | `es_la` | es-MX |

The loader accepts the locale tags above as well as `zh-Hans`, `zh-Hant`,
`zh-TW` and `es-419`. The two-letter Android country field uses MX for the
Latin American Spanish option. Each data root has its own
`drloader-language.txt` (plain UTF-8 or UTF-8 with BOM). A missing or
malformed preference defaults to English without rewriting the file; when an
inventory is supplied via `--available-languages` or `--language-patch`,
English must be available in that inventory or launch stops without rewriting
the file. Invalid command-line choices and failed saves stop the launch.

This sets the Android locale presented at startup. It does not download or
mount packs, change voice settings or read back a choice from the game's
own menu. The game may apply its own override. Text rendering and in-game
preference handling still need testing with matching installed resources.

## Offline loader regression

Run `python -I -B loader/tests/language_restart.py build/loader/drloader.exe`
after building. Each check starts a new loader process with a temporary
profile and exits before loading any game data.

## Where the selection is applied

| Loader source | What to inspect |
| --- | --- |
| [Java handlers](../loader/src/android_app.c) | `h_getLanguage` and `h_getCountryCode` |
| [Android configuration](../loader/src/shim_android.c) | `sh_AConfiguration_new` and `sh_AConfiguration_fromAssetManager` |
| [System properties](../loader/src/shim_system.c) | `persist.sys.locale` and `ro.product.locale` |

The three interfaces use [one effective locale](../loader/src/language.c).
The C library locale is a separate setting.

## Traditional Chinese regression

Keep the saved code `hk` and Android locale `zh-HK`. The game-specific
`SystemInterface.getLanguage` response must be `zh_TW`. Returning plain
`zh` produced Simplified Chinese in the updater with either HK or TW as
the Android region. Changing only the game interface fixed the displayed
script in an isolated startup test.

To check for a regression, select `cn`, then `hk` on a separate launch.
Compare the writing on the same updater screen, then restart without
`--language`. Verify the script visually. The locale printed by
`--show-language` alone cannot tell which text the client rendered.
This check covers startup only. Test the in-game menu separately.

## Check the installation before testing the menu

The updater can display a translated message even when the title screen
shows unresolved text IDs. On a second launch the loader can also return
the correct saved locale while the main text catalog is unavailable.

Run this optional check on an offline copy of the patch folder containing
`loadJson.txt`. Keep game data outside the repository.

```powershell
python -I tools/check_language_coverage.py "D:\Copies\Patch"
python -I tools/check_language_coverage.py "D:\Copies\Patch" --language ja
```

The report separates both startup tables from the main catalog. In one
1.3 test installation all five choices had both startup tables, but only
English had a main catalog entry. The other four reached the same title
dialog with text IDs in place of translated labels.

Exit 0 means the requested entries are listed with positive lengths.
Exit 1 means at least one entry is absent or empty. Exit 2 means the
check could not read or interpret the input. The checker looks only at
this manifest. A missing entry does not rule out resources in other
indexes. A listed entry does not prove the pack is intact or mounted.
Use a matching installation with the optional packs installed through
the game's supported download flow. Never combine packs by version
label alone.

Run the synthetic checks with
`python -I tools/tests/test_language_coverage.py`.

## Fall back without losing the preference

Use this only when **one** patch directory describes all active language
packs. Check that the client, installed update and writable overlay match
first. The loader cannot infer which external indexes the client will
mount. A complete index from a different client can be internally consistent.

With Python 3.9+ via `py -3` or `python`, put `--language-patch` first on
**each** checked launch. Use a disposable data root when testing.

```powershell
$packs = "D:\Copies\Patch"
$testRoot = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
.\loader\run.ps1 --language-patch $packs --data-root $testRoot --language ja --show-language
.\loader\run.ps1 --language-patch $packs --data-root $testRoot --show-language
Get-Content (Join-Path $testRoot "drloader-language.txt")
```

The script runs `tools/check_language_coverage.py --verified-codes` on the
directory each time. It checks the size, offset and recorded checksum of
each of the three ranges per language in the corresponding numbered pack.
This adds a Python process and local reads. It does not extract or mount
anything. A native launcher can pass the freshly computed comma-separated
codes to `--available-languages`. Never reuse the list after a restart.

| Japanese requested | Effective loader output | Stored preference |
| --- | --- | --- |
| Both startup tables and main catalog match | `ja ja-JP` | `ja` |
| A range is absent, truncated or differs and English matches | `en en-US` plus a warning | `ja` |
| Japanese is restored before restart | `ja ja-JP` | `ja` |
| Neither Japanese nor English is available, or the index is invalid | Launch stops | Previous file unchanged |

An explicit switch back to English saves `en`. Without a supplied
inventory, the loader keeps its original preference-only behavior. This
allows installations with additional indexes to use their own discovery.
Keep the three observations separate when reporting a result. The file
shows the **preference**, `--show-language` prints the **loader locale**,
and a readable label in the expected language confirms **rendering**
only on the screen checked. A resource ID or fallback string fails that test.

Run the offline loader regression above to exercise selection, cold starts,
a same-size mismatched catalog, missing data, fallback and recovery. Its
fixtures contain invented markers and never load the game.

## In-game acceptance test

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
