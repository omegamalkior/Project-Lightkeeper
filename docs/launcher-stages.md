# Distinguishing startup failures from an empty server picker

The launcher and the title screen can fail independently. A successful patch check can still lead to an empty **Switch Server** dialog. Check one fresh, isolated run at a time with the offline server.

## Reproduce the diagnosis

Use the matching application package, native libraries and installed resource set from your own installation. Keep the original copy read-only. Preserve the original graphics driver setting alongside the shader list and version records. Do not fabricate settings, change validation or use the launcher's repair option.

Run the tool with paths to the launcher's text log, the Windows loader log and the local server log from the same test. Any subset of these inputs is accepted.

```powershell
python -I -B tools/launch_stages.py --launcher launcher.txt --client drloader.log --server server.log
python -I -B tools/tests/test_launch_stages.py
```

The first command prints only fixed stage labels, flags, error numbers and counts. Keep the logs private. An absent observation means the supplied logs did not establish it. If the local HTTP records interleave, the tool counts ambiguous responses as unknown. A response code alone cannot establish that the game recognized a server.

## Reading the result

Use UTF-8 text with or without an initial byte-order mark. UTF-16 text with a byte-order mark also works, including Windows redirected output. A record over 256 KiB, including its line ending, breaks the sequence. The initial byte-order mark is outside the limit.

- A directory request starts as unknown. Only an adjacent result, optionally separated by headers, can establish its status. If another request starts before the result, neither can claim it. A later, separate retry can still succeed.
- The missing driver flag requires error number 2. Other numbers beginning with 2 have different meanings.
- An update error must belong to its own patch record. A code belonging to an adjacent object or a nested detail does not identify the patch error.

The tests use synthetic text and disposable files. They cover classification and file handling. A connection marker alone cannot verify entry into the world or completion of a mission. -A

## Locate the last observed stage

| Entry evidence | What to check |
| --- | --- |
| `no_entry_markers` | Confirm that the local server log covers this attempt and the launcher reached the title. |
| `directory_request_only` | The server recorded a directory request without recording a game connection. Check for a selectable row and an actual selection at the title. |
| `connection_opened` | At least one game connection opened in this run. Verify entry separately with a rendered scene and controllable character. |

The game can display the same error number at different stages. The startup banner does not count as an incoming connection. A log spanning multiple attempts cannot establish which connection belongs to a specific error.

## Historical findings on an isolated 1.3 client

| Controlled observation | Result |
| --- | --- |
| Original package and installed update, with the original driver record missing from the test copy | The client requested a shader list and reported 1029 when the file was unavailable. |
| Same setup with the matching shader list available from the local server | The shader request succeeded. The client requested more update data and reported 1028. |
| Same setup with the original matching driver record restored from that installation | The launcher accepted the installed update, started the game and showed the title screen. |
| Opened the server picker in a fresh profile | The picker had no entries. Starting made another directory request and displayed 10050. An empty JSON object returned with HTTP 200 still left the picker empty. |

These observations concern one combination of package and data. They do not establish that every 1028 has the same cause. They also do not establish entry into Haven. Test that separately by selecting an actual local entry, entering the world and confirming the HUD after a restart.

Recorded by Astra, 22 December 2026. -AA
