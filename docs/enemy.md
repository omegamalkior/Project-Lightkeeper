# Offline enemy patrol

Use a local unpacked Estela_Quest01_RSR layout (.etsb or decoded .json).
No layout, models or game files are included. Run from the repository root.

```sh
python -I -B server/enemy.py "path/to/Estela_Quest01_RSR.json" --window
```

The viewer uses Python with Tk. Move with WASD or the arrow keys. Watch the
patrol, enter the dotted detection circle and move away during the warning
to dodge. Click the enemy to shoot. Space pauses, R resets and Escape exits.
Losing focus pauses the encounter.

## Reproduce the check

Use Python 3.14 for the existing server modules.

```sh
python -I -B server/enemy.py "path/to/Estela_Quest01_RSR.etsb"
python -I -B -m unittest discover -s server/tests
```

The check exercises Lightkeeper's entity creation for a player and a monster
with an in-memory outbox. It waits for the patrol to reach every waypoint,
approaches, checks that melee reaches player health, deliberately misses,
then fires through a local test method until the enemy dies. The viewer
uses the same encounter directly. Neither command starts a network server.

## What comes from the layout

The loader selects one War Beast with perception and target selection fields
and follows its patrolPath link to MonsterAIPath nodes. It reads the placement,
AI type, update interval and initial stat ratios. The test activates the enemy
explicitly. The original mission trigger and AI behavior tree remain unverified.

The test loops the points in order with straight-line movement. Detection
uses distance alone. A hit also attracts attention. Once alerted the enemy
pursues until one side falls. Test settings in layout units include a 7.5
detection radius, 1.7 melee reach and speeds of 2.4 on patrol, 4 in pursuit
and 6 for the player. A strike checks range again after 0.6 seconds and
recovers for 1.1 seconds. Base health is 100 with 25 shield. Base melee
damage is 15. A shot does 30 damage with a 0.28 second delay between shots.

These are experimental rules. The viewer uses geometric markers and
top-down aiming without terrain, obstacles or line of sight. The local
shot method is specific to this check. Native client spawning, rendering,
movement replication and client hit events still require an in-game test.
