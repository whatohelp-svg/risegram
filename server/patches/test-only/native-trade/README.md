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

The second checkpoint executes the CI-only HTTP approval fixture (no route is
registered in FlyGram). The actor is injected by the test transport and is
never accepted from JSON. A disposable row represents the revision,
participants, consent and final durable receipt. Tests exercise disabled,
missing actor, unrelated actor, malformed body, stale revision, erasure of
old consent, rollback after both native gift and GRAM writes, and simultaneous
final approvals committing one native result and replaying one receipt.

This establishes concurrency of final approvals for one fixture offer. It does
not validate production actor extraction, creation/edit/cancellation API,
offer expiry, approval proof binding, or interaction with competing native
wallet and gift operations across different offers. Do not deploy this code.

The proposal slice keeps immutable PostgreSQL draft rows (ownership occurrence
and GRAM terms bound to a revision). It proves creation retries, edit and
cancellation authorization, cancellation replay, stale/late refusal, and
that only the immutable approved revision settles. The separate native-router
checkpoint uses the pinned router's currentUserID and actual auth key/session
context accessors, with synthetic transport contexts, to reject actor IDs in
a request. No production actor-transport route or screen is wired, and the
router test does not perform real MTProto authentication.
