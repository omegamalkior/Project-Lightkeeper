# Retrying a chest reward or a ground pickup

Run the offline checks from the repository root with Python 3.13.

```sh
python -I -B server/tests/test_pickup.py -v
```

The tests use invented items and two disposable roles. They call the reward
methods directly and reload a JSON snapshot. They never start a server or
read a player profile.

## What a successful save means

A ground pickup keeps its ID until the reward has been saved. The grant
tracks the bag entries and counters it changes and delays notifications.
A failed roll or a save error before file replacement restores those entries.
The player can retry while the drop is still present. Once the save succeeds,
a cache or display failure must leave the ID consumed.

A chest uses its configured reward limit. A repeated claim at the limit skips
a redundant save unless a daily counter expired. An unlimited reward remains
repeatable. Ordinary grants and equipment choices keep their existing rules.

## Boundaries

This covers synchronous writes that finish at file replacement. Ground drops
are transient. Reopening checks a delayed request for an absent ID. Recreating
a drop with the same ID falls outside this check. A separate world interaction may
record collection before it calls the reward method. That earlier write and
the reward save are still separate. Test both together before promising that
a chest can always be recovered after a process exit.
