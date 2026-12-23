# NPC arrival and subtitle checks

The arrival tests read the current display methods and the arrival prefix through
the display call. Fictional rows and inert callbacks stand in for the map and
character store. Repeating an arrival in the same space must create no extra
character. Removing the guard in memory gives a failing control. A matching quest
override must suppress the ambient copy, then accept one explicitly supplied
replacement. The test cannot establish that a specific map supplies the replacement.

The subtitle publisher and reader are optional components. This branch leaves
the release entry points, window handler and timers unchanged. It does not turn
on a panel. A trial needs a progress provider, a selected character, and a reader
and publisher using the same page layout. The checks supply those inputs locally.

A confirmation is valid only for the displayed page, objective and character. A changed
selection, an unfinished write or an invalid caption must invalidate stale text.
A rejected save revision requires reopening from fresh progress. Retrying a
storage error is a separate action. If a progress provider reports an invalid
checkpoint on read, the panel clears the caption. Unexpected write errors
still surface.

The process-exit test starts a publisher with fictional text and hands its
last page to a fresh publisher. It checks that a queued or delayed confirmation
cannot advance the reopened line. It does not open a database.

## Repeat the checks

Run from the repository root with Python 3.12 or later.

```powershell
python -I -B -m unittest discover -s server/tests -p 'test_*.py' -v
```

On Windows with Clang, build the reader check in a fresh temporary directory.
It substitutes inert window calls and a private page. It never opens a window,
starts a timer, reads input or loads a player profile.

```powershell
@'
from pathlib import Path
from subprocess import CREATE_NO_WINDOW, run
from tempfile import TemporaryDirectory
with TemporaryDirectory() as folder:
    exe = Path(folder) / "reader-check.exe"
    run(["clang", "-std=c17", "-O2", "-DUNICODE", "-D_UNICODE",
         "-D_CRT_SECURE_NO_WARNINGS", "-DWIN32_LEAN_AND_MEAN",
         "loader/tests/haven_panel_test.c", "-o", exe],
        check=True, creationflags=CREATE_NO_WINDOW)
    run([exe], check=True, creationflags=CREATE_NO_WINDOW)
'@ | python -I -B -
```

Expect the Python suite to finish with `OK` and the reader to print
`reader failures=0`. Neither result proves native dialogue, audio, rendering
or game persistence. Those require a separate end-to-end test.

-A
