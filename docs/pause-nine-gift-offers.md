# Pause the nine owner-approved FlyGram Send Gift drops

This is a **one-way controlled pause**, not an inventory removal. It does
not edit sold counts, balances, orders, holds, gifts already issued, asset
metadata, or the remaining 18 enabled catalog offers.

| SQLite drop | Native gift |
|---:|---:|
| 6 | 9000000000000114 |
| 8 | 9000000000000116 |
| 18 | 9000000000000127 |
| 19 | 9000000000000128 |
| 20 | 9000000000000129 |
| 23 | 9000000000000132 |
| 27 | 9000000000000135 |
| 30 | 9000000000000138 |
| 32 | 9000000000000172 |

## Operator checks

1. Confirm the exact live bot SQLite mount, current native ledger and
   private admin origin in the same Railway environment. Verify the intended
   existing backup and preserve original copies. Never point the operation
   at the recovery volume or tenant. Use the existing protected credentials
   on that environment only; do not pass them in commands or paste logs.
2. Deploy only after approval. Before applying, **quiesce all gift drop
   publishers and other catalog-visibility operators** so older workers
   cannot race the batch with stale rows. Leave the normal customer
   checkout / hold code alone. Do not run a second operator concurrently.
3. Run the read-only preflight on the target, without an apply flag:

   ```sh
   python pause_exact_gift_drops.py
   ```

   Verify each mapping via the original immutable native import command,
   existing SQLite publisher metadata, the nine target rows and the full set
   of exactly 18 other enabled native IDs. The command prints the remaining
   target IDs, the unrelated IDs and the phase; do not proceed on any mismatch.
4. Only at the authorized operator window, once all publishers are confirmed
   paused, invoke the explicit command:

   ```sh
   python pause_exact_gift_drops.py --apply pause-exact-nine-publishers-stopped
   ```

   The tool first pauses all nine local rows atomically. The SQLite marker
   also blocks the patched publisher and existing toggle path for only these
   nine IDs. It then makes explicit false-only native requests on the typed
   private route. Worker state reconciles only after native verification.
   On an uncertain response, rerun read-only preflight before resuming the same
   batch under the same receipt IDs; never flip SQLite flags back. If another
   catalog item's state has changed or any verification fails, stop and
   investigate rather than editing the snapshot. The pause does not cancel
   existing pending purchases or return already purchased assets.
5. Verify phase `verified`, zero remaining target IDs and the identical
   unrelated 18 IDs. Restart only the patched publisher. Check Send Gift
   on a test client after catalog refresh and a known existing gift/hold;
   don't purchase a gift or mutate a real hold to verify this pause. A later
   reactivation requires a separately approved plan; do not delete the batch
   marker or invoke the regular toggle as a shortcut.

Local validation uses disposable SQLite and a fake native operator, never
production:

```sh
python -m unittest discover -s tests -p 'test_pause_exact_gift_drops.py' -v
```
