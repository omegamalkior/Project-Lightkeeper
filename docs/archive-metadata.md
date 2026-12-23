# Check an archive before counting it

Two copies of a recording can end on different record boundaries. Counting both
can inflate the number of independent runs. Keeping only the shorter copy can
discard evidence. Check local classic PCAP files before deciding which copies
to retain.

```powershell
python -I tools/archive_metadata.py reference.pcap
python -I tools/archive_metadata.py reference.pcap candidate.pcap
```

The tool opens only the named regular files, unbuffered and read-only. It checks
classic PCAP 2.4 file and record headers, seeking past the declared record bodies.
It reports byte and record counts, the number of records stored shorter than their
original lengths, and the first-to-last timestamp span in nanoseconds. That span
does not measure launch time. A clean file boundary cannot establish that a run
finished or reached a particular screen.

| Comparison | Exit | Interpretation |
|---|---|---|
| Single valid file | 0 | The supported header and boundary checks passed. |
| `same_headers` | 0 | Both header sequences match. Body contents can differ. |
| `candidate_extends` | 0 | The candidate contains the same header sequence followed by more records. |
| `candidate_shorter` | 1 | The reference continues beyond the candidate. |
| `different_headers` | 1 | The files disagree before either sequence ends. Review separately. |
| Unsupported, invalid, changed or unreadable input | 2 | No partial report is emitted. |

Recordings must be stationary during inspection. The tool checks size, file
identity and modification time for changes. PCAPNG is unsupported. A file with
no records or a final timestamp earlier than its first is rejected.

Keep all recordings private. Matching headers are insufficient proof that two
files contain the same data. Keep both copies until an independent check
establishes which copy is needed. This command never modifies either file.

Run the synthetic regression suite without any recordings or game installation.

```powershell
python -I tools/tests/test_archive_metadata.py -v
```
