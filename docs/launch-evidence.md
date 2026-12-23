# Checking an offline launch

Use separate evidence for file availability, log completion and reaching a
playable scene. A timed run and an early window close can both return zero.
The first presentation message is logged before the presentation call.

## Check an expected inventory

Run `python -I tools/launch_evidence.py DIRECTORY Patch.mpk Patch1.mpk`
with the complete list of expected archive names for the chosen build. The
two names here are an example. Obtain the list independently. Globbing the
indexes already on disk would miss an absent one.

The command opens files read-only. It checks one byte of each archive and
walks every record of each corresponding index. The record layout follows
`tools/mumudump.py` and requires a nonempty sequence of four-byte little-endian
lengths from 1 through 1023, each followed by that many name bytes and a
60-byte trailer. The last record must end at EOF. Each pair has independent
archive and index results and a count of complete records.

Exit 0 means the **supplied** pairs passed this structural check. Exit 1
means at least one failed. Exit 2 means invalid arguments. This cannot verify
a release, expected record count, missing whole records, trailer semantics,
archive contents or matching hotfix. A valid prefix cut at a record boundary
requires an independent manifest to detect. Use stable files. A concurrent
update can invalidate the observation.

## Check records from a timed wrapper

The optional Python functions consume local diagnostic records. The stock
loader does not produce a wrapper journal. The examples below are synthetic.
Keep logs and captures local.

`lifecycle(path, kind=None)` expects one newline-terminated journal. Event
times are monotonic milliseconds from wrapper start. This example shows the
required order for a full launch.

~~~text
0 start
run-kind cold
port 41234
1 server-start
pid 10
2 server-ready
3 loader-start
pid 11
loader-result 0
60 loader-end
server-result 0
61 exit
~~~

A server-only check omits the section from loader-start through loader-end.
Capture the run kind before starting. Use `cold` for a newly prepared
disposable profile, `warm` for a repeat with completed prior setup and
`resume-interrupted` for one resuming unfinished setup. These labels refer
to profile state, not the operating system's disk cache. Pass the kind as an
argument if the journal lacks it. Missing provenance is `unknown`. Never
infer a kind from elapsed time. Keep these cohorts separate in timing reports.

For a client run, pass the returned `stamps` to
`loader_records(loader_log_path, stamps)`. This adds the wrapper start offset
to the loader-relative times and verifies the terminal summary from
`stub_report` plus its declared detail rows. A missing or unfinished summary
is insufficient evidence even after a clean wrapper exit. A crash can also
print a summary. Require both records and review any issues or errors before
using timings. Keep incomplete attempts in the failure counts. A captured
frame number is a reference for separate review, never proof of world entry.

Run the offline tests with `python -I -B tools/tests/test_launch_evidence.py`
on Python 3.11 or newer. Tests use temporary files only and require no game,
network or running server.
