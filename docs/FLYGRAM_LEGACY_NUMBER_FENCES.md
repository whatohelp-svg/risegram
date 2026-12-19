# Old allocator number reservation draft, default off

This code is not imported by runtime or assigned a real range. The QA data are
synthetic digit strings, not ownership of public telecommunications numbers.
Calling the migration explicitly installs local DB guards under a write lock;
a single old overlap causes the local transaction to roll back. Fence registry
and guards are durable. Ordinary old sign-in reads and outside-block updates
continue. The optional allocator seam skips the block rather than relying on
the rejection; deliberately not wired to incumbent startup in this draft.

* Old SQLite uses `BEGIN IMMEDIATE` and SQL triggers on every enumerated number
  write surface (users, phone changes, legacy numbers, verified links, pending
  deletions, number-typed NFT/listing/reservation  writes). Historical matches
  are conservatively treated as occupied. Triggers do not modify deposits or
  the old Telegram payment consumer.
* Old pinned native PostgreSQL locks `public.users` and
  `public.collectible_phones` for existing-overlap scans and validated CHECK
  constraints in one transaction. Protects canonical and formatted equivalents
  at authoritative persistence including direct native sign-up/phone updates.
  Native ephemeral auth challenges do not themselves allocate and cannot
  override these final-storage constraints.
* There is no cross-database atomic transaction. Keep fresh issuance disabled
  until both independent stores have matching sealed generation + range and
  exact zero-overlap checks under their locks. No missing store or table may be
  skipped. Inventory other deployed import/automation jobs before real
  activation, including replica SQLite volumes or separate native databases,
  should they exist. None are inferred to be absent by these tests.
* Removal requires exact original marker and an externally verified proof of
  no fresh issuance. A false administrative attestation is not a safe rollback.
  Once fresh accounts have numbers, keep both old exclusions; never reopen a
  reserved block while fresh identities still exist.

After a separately approved seal, use the existing single bot consumer:
a narrowly scoped private `/start` payload can return official inline
`web_app` before old `GuardMiddleware.get_or_create_user`; keep ordinary
`/start`, precheckout and successful payment untouched. Register page, origin,
exact signed Telegram identity/private write access, current Terms and fresh
grant store must all be independently verified. No real startup or messages
in this draft; no automatic commands/channels or owner grants.
