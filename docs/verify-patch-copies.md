# Verify local patch copies

Use this read-only check on stable copies of the installed update directory. Close the application that writes to the copy first. Each directory should contain its own `loadJson.txt` and the corresponding `Patch.mpk`, `Patch1.mpk` and other numbered packs. Keep the files outside this repository.

```powershell
py -3 -I -B tools/verify_patch_copies.py "D:\Copies\First\Patch" "D:\Copies\Second\Patch"
```

One directory is enough. Pass more to check whether a second installation contains the exact bytes of a damaged record. Use Python 3.9 or later. The script uses the standard library and prints counts only.

## Reading the result

The per-copy counts check every nonempty record at its own offset. A missing or unreadable pack is unavailable. A read that ends early is short. A full-length range of zeroes can still fail its checksum. A file with the same name in another release can also have different contents.

Combined coverage counts each distinct size and MD5 pair once across the supplied manifests. A verified match under a different name can fill a coverage gap. It leaves the damaged copy unchanged. For example, if the first copy has a corrupt record and a second contains the same content intact, combined coverage can be complete while the command still exits with code 1.

| Exit | Meaning |
| --- | --- |
| 0 | Every nonempty record passed in each copy. |
| 1 | At least one record failed in its own copy. |
| 2 | Invalid arguments or a missing, empty, unreadable or unsupported index, or a detected input change. |

The checker handles six-field records with length, pack number, MD5, two metadata fields and byte offset. It skips zero-length placeholders. MD5 serves as a consistency check against the local index. It cannot establish where the files came from. The manifest can omit optional downloads and previous revisions. Complete coverage says nothing about files absent from every supplied index or whether gameplay works.

The checker rejects non-JSON numbers such as `NaN`. Before printing combined coverage it rechecks file identity, size and timestamps. If a change is detected, disregard any earlier per-copy progress and rerun on stable files. This is a best-effort check. A change that preserves all measured metadata or occurs after the final check can go undetected.

## Run the synthetic tests

```powershell
py -3 -I -B tools/tests/test_verify_patch_copies.py
```

The tests create temporary data and cover duplicate content, multiple packs, truncated reads, wrong revisions, invalid input and a good copy alongside a damaged one. They need no client or network.
