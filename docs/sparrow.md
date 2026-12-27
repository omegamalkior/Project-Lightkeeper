# The Sparrow

`server/sparrow.py`. Client 1.4.64158322.

The client drives it by itself: speed, steering, hovering, sounds (`SparrowVehicle`, table `VehicleParams`). The server puts it into the place, says who sits
on it, and decides what it can take.

## Calling it

One pulls the stick up, past *Sprint* to the Sparrow, and lets go (`CombatMoveUI._CallVehicle`); with a keyboard there is a key, and the Ghost menu has a button.
The client offers it where `SpaceData.enableCallVehicle` says so (in Jiangshi and in the Red Sea Rift, not in Haven), and does nothing when something is in the
way less than three metres in front of him, or when he has called one just before. Then it calls `Vehicle.Summon({"charid", "summonPos", "summonDir"})`: which
one (`v1020`, or that of `DressData.vehicleID` for what he has chosen, `Dress_dressData["vehicle"]`), where he stands and 0.8 m higher, and in which direction
(radians).

The server answers with an entity of the class `SparrowVehicle`:

| Property | |
|---|---|
| `charid` | which one: its row in `VehicleParams` and in `BaseModel` |
| `rotation` | degrees |
| `ownerID`, `driverID`, `passengerID` | entity ids: whose it is, and who sits on it |
| `isFirstBorn` | the owner gets on as soon as the client has loaded it |
| `hp`, `maxhp`, `finalValue["maxHP"]` | what it can take. The client shows the bar as soon as it is not full, and without a maximum it shows an empty one |

The player has `Vehicle_summonVehicleID` and `Vehicle_steerVehicleID`: the one he has called, and the one he sits on.

## Riding

| Call | |
|---|---|
| `Vehicle.Steer(id)` | he wants to get on. The client does it when `driverID` changes, and says so with `State.Handle(97)` |
| `State.Handle(107)`, `State.Handle(108)` | he speeds up; he is slower again |
| `Vehicle.UnSteer(id)` | he wants to get off (the jump button), and waits. When `driverID` changes, that takes only other players off (`VehicleBase._OnSteerVehicle`). For himself the server has to call `State.Handle(98, {"vehicleID": id})`, and 108 before that if he is still fast |
| `Vehicle.ProlongLife()` | he begins to get on again: it must not vanish now |
| `Vehicle.UnSummon(True)` | he travels with the map |
| `SyncByClient({...})` | from the Sparrow, a few times a second: how it leans and steers, for other players |

While he rides, the position messages are those of the Sparrow, with its entity id. There are none of the player.

## What it can take, and whom it hits

The Sparrow of the client leaves these columns of `VehicleParams` out (`VehicleBase.InitVehicleParams`), so they are for the server: `vehicleHP` (1500 for
all), `takeHarm` (1 for all), `damage`, `harmMulti` and `harmRange`.

- A bullet hits the player or the Sparrow, a blow can hit both: the client's report names their entity ids. It costs the Sparrow as much as it would cost
  him. Without health, the client throws him off, and the server takes it away.
- An enemy that comes nearer than `harmRange` (2 m) while the Sparrow is fast loses `damage` times `harmMulti` (2000 for the first one). The client reports
  nothing about that. How the two numbers belong together, how fast that is, and that it happens once a second are ours.
- When nobody sits on it, it stays for `maxIdleTime` (10 s).

Which one a character rides he can choose before a race ([races.md](races.md)).

Not there yet: a second player on the back seat (`Vehicle.Ride`, `UnRide`), and the choice of another Sparrow in the wardrobe.
