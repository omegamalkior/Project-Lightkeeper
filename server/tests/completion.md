# Permanent completion records

This branch contains an adapter and tests. It adds no event handler, UI or
storage backend. No game or server process is needed for these checks.

Run the normal offline suite from the repository root using Python 3.12 or newer.

    python -IB -m unittest discover -s server/tests -p "test_*.py" -v

The discovery suite checks the adapter with a small transaction double. To
check actual persistence, use a second, trusted checkout of the Saves branch
(`review/saves`, tested at `b8ab75c61fe7`). Supply its source directory.

    python -IB server/tests/check_completion_saves.py ../saves/server

The explicit test loads `progress.game.CharacterStore` from that checkout.
It creates its own temporary profiles, checks both transactional interfaces,
injects write failures and reopens a profile in another Python process.
An absent backend is an error. The script takes no existing profile as input.
The quest check interleaves changes to synthetic fields with award writes.
It does not execute quest handlers.

## Caller responsibilities

- Use `SharedCompletion` with an already registered role and a trusted
  mapping of allowed sections to field types. A template value only declares
  the type. New counters begin at zero and new flags at false. A collection
  flag records permanent discovery, independent of current inventory.
- Send complete, validated events with absolute counts and permanent flags.
  Use one stable ID per event across all completion sections for that role.
  Submit all its effects together. Ignore an empty top-level update. An empty
  section or nested object is invalid and cannot reserve an ID.
- The result of `apply` reports whether progress advanced. A valid new ID
  still costs one write when the values stayed the same. Recording it stops
  a changed retry from advancing progress. Known IDs cause no further write.
  Avoid sending an ID for a read or periodic refresh.
- Reopen and revalidate after a stale writer conflict. Do not recover by
  registering the role again. Legacy `CompletionProfile` and
  `update_completion` require a transactional avatar store and do not
  provide event deduplication. Keep each record on one interface.

Passing these checks establishes storage behavior for the supplied backend.
It cannot establish that a live event was produced, a reward was delivered
or a screen showed the saved value.
