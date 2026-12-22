# Field journal example

This standalone example exercises role-specific progress with original rules.
Three observations unlock Patient observer. Two distinct species complete the
collection. Both together earn Field researcher. Names ignore case and outer
whitespace. Reuse the same observation ID for retries.

    python -I -B server/tests/test_field_journal.py -v

The tests use disposable directories. They cover both unlock orders, a failed
write and retry, another role, and a duplicate after reopening in a fresh
interpreter. They compare the generated HTML before and after restart.
No game integration, browser rendering or game restart is tested.

To create a static example page, run the following with server on the import
path in a disposable workspace.

    from pathlib import Path
    from tempfile import TemporaryDirectory
    from field_journal import observe, render
    from progress import Profile

    with TemporaryDirectory() as folder:
        profile = Profile(folder)
        profile.register("example")
        for number, bird in enumerate(("Robin", "Wren", "Robin"), 1):
            observe(profile, "example", str(number), bird)
        page = render(Profile(folder), "example")
        with Path("journal.html").open("x", encoding="utf-8") as output:
            output.write(page)
