# Haven fishing transactions

This is an opt-in local server component. It does not connect the game menus.
Existing characters are untouched unless trusted code calls the component.

## What the offer covers

The [September 2025 shop](https://media.dotesports.com/wp-content/uploads/2025/09/destiny-rising-fishing-exchange-1024x576.jpg)
and [October 2025 shop](https://theriagames.com/wp-content/uploads/2025/10/Screenshot-2025-10-08-181719.png)
both show five Makeshift Bait for ten Angler Tokens, with two purchases per week.
Only this offer is implemented. Neither screenshot establishes the final build's rates.
The separate Glimmer offer and locked items remain out of scope.

The English catalog identifies the currency and bait. It describes selling fish
from Consumables and warns of a weekly earnings limit. Achievement goals are
cumulative. They do not establish the value of a single fish. The
[sale screen](https://media.dotesports.com/wp-content/uploads/2025/09/destiny-rising-fish-sell-1024x576.jpg)
has zero selected. No verified per-stack payout or numeric earnings cap was found.

## Integration boundary

Use FishingShop in server/fishing.py with GateDb. Only a trusted completion
handler may record_catch. Supply a stable stack identifier that preserves any
relevant variant. Do not group catches by translated name. For sell, configure
verified positive integer payouts by stack and a weekly_cap on the server.
Without both, the transaction fails before consuming anything. Sales over
the cap are rejected in full until an explicit forfeiture flow is verified.
buy_makeshift checks funds and stock and delivers one bundle atomically.

The caller supplies the owning role, a stable unique event ID for each action
and a monotonically increasing server week index. A committed replay returns
False. Reusing an ID for a different action raises ValueError. Reload and
revalidate after a stale write. Reuse the original event ID when retrying.

The per-character fishing balance is provisional. Before connecting a client,
establish ownership scope, reset time and the real inventory representation,
then use one source of truth for both bag and shop. Verify the native request,
response and inventory refresh before enabling a menu. Never accept rewards,
prices, calendar periods or grants directly from a client.

Run `python -I -B -m unittest discover -s server/tests` from the repository root.
Test fish and payout amounts are synthetic. Tests use temporary saves exclusively.
