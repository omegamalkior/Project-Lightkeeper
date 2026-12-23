# Haven fishing inventory

These modules provide the local fishing inventory adapter, a read-only price
importer, and the ticketed menu backend on the shared `GateDb` (`CharacterStore`)
writer. An owner of the shared server code still needs to connect character login,
inventory selections and the in-world update loop, and the optional Win32 loader
title-bar menu remains separate on `feature/haven-fishing`. A stock server does
not open a fishing session on its own.

## What was verified

The retained client tables identify an individual token payout for each of
93 catch IDs. The sale preview uses the item's sell reward. The inventory
can submit multiple kinds in one sale. Use the numeric ID, since different
items can have the same translated name and a different payout. Four sellable
items had no English name in the checked catalog.

The Fishing Association's token offer for Makeshift Bait gives five pieces
for ten Angler Tokens and allows two bundles per weekly period. Both the
numeric offer and the [September](https://media.dotesports.com/wp-content/uploads/2025/09/destiny-rising-fishing-exchange-1024x576.jpg)
and [October](https://theriagames.com/wp-content/uploads/2025/10/Screenshot-2025-10-08-181719.png)
2025 shop images support that interpretation. The Glimmer offer and the other
baits have separate prices or requirements. The adapter rejects them.

The Fish Trade hand-in screen checks a weekly limit of 10,000 Angler Tokens.
The ordinary inventory sale uses a different operation. The available evidence
does not show whether both share a counter. The optional local weekly ceiling
rejects a whole basket that would go over it. Spending cannot refill this
allowance. The token holding limit is a separate check.

## Prepare a private price file

Use Python 3.14 and a locally supplied, already readable compact fish table.
Choose a new output file outside the repository.

```sh
python -I -B tools/fishing_rates.py /path/to/ClanFishData.pyc /path/to/trial/rates.json
```

The importer reads only the price data and checks the record ID, reward
shape, currency and positive unit amount. It never imports or runs the input.
It refuses unsupported layouts and existing output files. Keep the original
table, labels, resulting prices and saves private.

Use `--weekly-cap 10000` to opt into a conservative offline rule based on the
hand-in value. Without that option the importer supplies no weekly earnings
ceiling. The weekly bundle limit still applies. Set `--week N` to an increasing
nonnegative period number for a manual reset. Otherwise the last saved period
continues. A higher period resets only the counters, on the next successful
trade. A lower period is rejected. There is no guessed reset time or time zone.

## Integrate the adapter

Use a new disposable save and one private folder per local run. A trusted
completion handler may call `FishingShop.record_catch` for a confirmed fish
with a stable receipt ID. Never accept grants, prices or a role from menu
input. There is no catch generator or automatic shop unlock.

1. After validating the local character, Haven location and access to the shop,
   create `FishingMenu(db, role, folder, catalog)` from `server/fishing_menu.py`.
   Give it the owner's database and role. The optional catalog is a local
   English localization JSON file. Use `rates.json` in the folder or point
   `LIGHTKEEPER_FISHING_RATES` at an external policy. Missing payouts disable
   sales for the affected items.
2. When paired with the separate optional Win32 loader menu on
   `feature/haven-fishing`, setting `LIGHTKEEPER_FISHING_DIR` to the same
   absolute folder enables **Fishing inventory** in the title-bar menu. The
   default loader has no extra menu. Only the server owns the save.
3. Pass a verified inventory selection to `propose_sale({item_id: quantity})`
   or an offer to `propose_purchase(shop_id, offer_id, bundles)`. These calls
   prepare a quote. They cannot spend or grant anything. A one-use selection
   confirms a pending quote in the window. This avoids automatic charges on
   repeated requests without a unique transaction ID.
4. Call `poll()` only for the active role when the normal local update loop
   runs. Stop using the old instance when the role changes. Each offer is
   bound to the inventory version that produced it. A successful call returns
   the operation and quantity. Refresh from `owned_items()` after a commit.
   Do not show a successful trade on a refused or failed save.

By default the role's existing `equipment_v1` entry holds stack counts in `items`.
The `fishing` entry stores period, earnings, bundle usage and receipts. Trades
preserve weapon copies, primary selection and unrelated item stacks. A new
angler has empty `weapons` and `primary` maps until a real equipment grant.
Reading the menu creates neither a save nor an equipment grant.

An older fishing-only save can lack those two maps. When the fishing branch
can already read that save, the next successful transaction fills in the
missing maps. A stricter reader can reject an older record before fishing
runs. That case requires migration by the shared save owner. Invalid maps
are never overwritten. A single missing map also blocks the trade. A rejected
replacement offer invalidates the earlier confirmation. Ordinary menu choices
stay usable when the user has no pending confirmation.

### Stores with a separate reward inventory

Some server versions maintain item counts on the avatar. A trusted host
can pass `fishing_inventory.RewardStacks(store)` to both `FishingMenu` and
`FishingShop` operations **only** when the store has atomic `transact`
support and the host has verified the origin of the saved reward items.
Never select this mode from client input or use character creation fields
as evidence of ownership. A plain save method is insufficient.

In this mode the avatar's `items` hold fish, tokens and bait. The role's
existing equipment record keeps the limits and receipts in the same
transaction. The adapter refuses a fishing stack in the other inventory.
It never combines balances or migrates conflicting records. A trusted save
owner must resolve any conflict before another trade. This adapter does
not install a server handler or send inventory updates to a client.

Legacy prototype balances move only on the first successful transaction. An
ambiguous second balance is rejected. Direct calls to `sell_stacks` and `buy_makeshift`
require stable receipt IDs. Reload after a stale write and retry with the same
ID only after revalidating ownership and the period.

## Verification

Run `python -I -B -m unittest discover -s server/tests` from the root. Tests
use temporary saves and synthetic prices. They cover mixed baskets, invalid
requests, insufficient funds, failed writes, interrupted refreshes, stale
offers, replay, two roles, reset and reload.

A separate offline check used the compiled Windows reader and writer with
the equipment branch's grant and swap methods. Another local check imported
all 93 prices and sold two five-token fish, bought one bundle and reloaded
with five bait and zero tokens. The test started with owned fish.

The game window registered the menu in an isolated trial. Two earlier runs
stopped at the first graphics presentation with the option disabled and
enabled. No in-world sale, live inventory refresh, fishing minigame or vendor
unlock has been demonstrated.
