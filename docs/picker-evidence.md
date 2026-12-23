# Reviewing a post-update world selector

Use `tools/verify_picker_evidence.py` to check a single reviewed observation.
It accepts normalized facts in memory. It opens no files, connects to no
service and makes no release or launch decision.

Run the synthetic checks from the repository root.

```sh
python -I -B -m unittest discover -s server/tests -p test_picker_evidence.py -v
```

## Inputs

Pass `review(expected, reads, attempt, events)` the following inputs.

- `expected` maps item labels to `ExpectedIndex(generation, size, records)`.
  Use the complete, independently checked inventory for the eligible release
  and content selection. Pass `None` if that inventory is unknown.
- `reads` maps those same labels to `IndexRead` observations. Check archive and
  index presence independently. Record the measured index size and bytes read,
  or `None` for an unavailable measurement. Compare the declared count and
  decoded count with the expected record count. Only supply zero invalid
  records after the index verifier checked record contents and bounds.
  Matching counts alone cannot establish file identity or integrity.
- `attempt` is an opaque label for one reviewed attempt on that exact install.
  Bind each index observation and event to that label. Give retries separate
  labels and review them separately.
- `events` contains ordered `(attempt, label)` pairs. These labels are for
  the reviewer. They are not a client log format.

Missing samples and an empty sequence both leave the picker unverified.
Use the explicit `empty` label only for a reviewed screen. Do not supply
a mapping or set in place of an ordered sequence. After a restart, give
the new review its own attempt label, index observations and events.

| Label | Required evidence |
| --- | --- |
| `begin` | First record of this attempt |
| `updated` | Explicit confirmation that this update completed |
| `1028`, `10050` | The exact observed error code |
| `empty` | A reviewed selector with no choices |
| `warning` | A warning with no confirmed numeric error |
| `retained` | A selected choice remained after reopening the selector |
| `end` | Explicit final marker for the complete observation |

Never add an end marker just because the available records stop. A clean
process exit, archive presence or a short wait does not prove an update
completed. Preserve an interrupted record as incomplete.

## Results

`issues` describes inventory discrepancies. `complete` describes only the
observation stream. `codes` retains directly observed codes from that attempt,
including those seen before an interruption. `picker` stays `unverified` if
the evidence is incomplete, out of sequence or inconsistent.

An empty selector can accompany error 10050. In that case the more specific
code is reported. An empty selector alone never implies that code. A retained
choice does not establish world entry, a root cause or the absence of later errors.

<!-- -A -->
