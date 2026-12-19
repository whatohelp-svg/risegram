# Native trade storage checkpoint

This is a CI-only overlay; no production Dockerfile, app endpoint, flag or
migration includes it. The workflow verifies the owned Dockerfile's native
upstream pin and instruments the native upstream lifecycle fixture. The only
database is the runner's disposable PostgreSQL service.

The test uses real native gift and authorized internal GRAM store methods on
one supplied outer PostgreSQL transaction. It checks owner-side references,
receipt replay, both service message pairs, ledger rows and balances; the
outer rollback must remove all of them. The native lifecycle's ordinary
standalone transfer is left unchanged and runs after the checkpoint. All
fixtures are synthetic; no on-chain or production actions take place.

This checkpoint is not a production settlement adapter or API. The separate
Python coordinator fixture suite covers concurrent lost-response replays,
cancellation and contention between offers. Native concurrent gift/GRAM
settlement, a durable trade consent adapter and end-to-end authorization are
still required before enabling trades.
