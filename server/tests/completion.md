# Permanent completion records

`completion_update.py` and `completion_profile.py` provide monotonic partial
updates and atomic permanent claim helpers on top of `server/progress/`. They
add no event handler, UI or separate storage writer. No game client or server
process is needed for these checks.

Run the offline suite from the repository root using Python 3.14:

```sh
python -IB -m unittest discover -s server/tests -p "test_*.py" -v
```

`server/tests/test_completion.py` exercises both the pure adapter contract and
real `progress.Profile` / `progress.game.CharacterStore` / `GameProfile`
persistence, including rollback, injected write failures, cross-process reopen,
interleaved quest/season saves, recovery and atomic claim-plus-credit commits.

## Caller responsibilities

- Use `SharedCompletion` with an already registered role and a trusted mapping
  of allowed sections to field types. Template values declare types only; new
  counters begin at zero and new flags at `False`. A collection flag records
  permanent discovery independently of current inventory.
- Send complete, validated events with absolute counts and permanent flags.
  Use one stable ID per event across all completion sections for that role and
  submit all its effects together. Empty nested sections are invalid and never
  reserve a receipt.
- `apply()` returns whether progress advanced. A valid new receipt still costs
  one durable write when values did not change, preventing a conflicting retry
  from advancing progress later. Known receipts perform no write. Do not pass a
  receipt for reads or periodic refreshes.
- Reopen and revalidate after `Conflict`. Never recover by registering the role
  again. Legacy `CompletionProfile` and `update_completion` require a
  transactional avatar store and do not deduplicate events.

## Permanent claim with a reward

For a **new, already qualified** claim, call `record.claim_reward` once with
the tuple path to a declared boolean flag, one stable string `receipt`, a
positive integer `amount`, and a draft-only `credit(draft, amount)` callback
that returns `True` on success.

By default (`rewards=None`), `claim_reward` runs directly inside one
`progress.Profile.apply_once` transaction with no external payout dependency.
An optional `ProfileRewards`-compatible wrapper may still be passed via
`rewards=...`.

Both paths refuse without crediting when:

- the permanent flag is already set,
- the `completion` or payout receipt is already recorded,
- the payout ledger already contains an entry for `receipt` even if its receipt
  marker is missing, or
- the `credit` callback returns anything other than `True` or raises.

Pre-existing partial records are preserved untouched for explicit
reconciliation. Passing these tests verifies offline storage behavior only; it
does not verify live gameplay triggers, eligibility rules or client UI.
