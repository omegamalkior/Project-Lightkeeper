# Enemy state during travel

The server can receive a late hit after a player leaves one area and before
the next area finishes loading. Dropping patrol groups alone left the old
projectiles active during that interval. It also left old monster IDs in
the state lookup, which could still answer that a departed enemy was alive.

`Enemies.leave()` now discards pending enemy shots and clears the previous
targets as soon as travel starts. It retires IDs from the monster registry
so it covers direct spawns as well as groups. The player and other entities
keep their IDs. A delayed removal finds no old ID to announce in the new
area. Shot numbers keep increasing so a late report cannot consume a new shot.

Run the isolated checks from the repository root with Python 3.14.

```sh
python -I -m unittest discover -s server/tests -p 'test_enemy_travel.py' -v
```

These checks use synthetic actors and exercise the server's cleanup and
damage methods. They do not launch a client or measure gameplay performance.
