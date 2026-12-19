# FlyGram 14.4: internal collectible trade coordinator

This is a disabled-by-default PostgreSQL coordinator, not a shipped trade UI or an
implementation for real TON. No application startup calls this migration. No
public API routes are registered.

- Each trade has two authenticated native account IDs and a UUID. Create retry
  with the same ID must match the original immutable terms.
- Each gift is identified by its native unique gift ID and its current owner's
  saved message reference. A new ownership occurrence is not the old offer.
- GRAM side payment is signed integer units (1 GRAM = 1,000,000,000 units).
- Every offer edit is a new immutable revision and resets both approvals.
- Cancellation and settlement require the displayed revision. No assets are
  reserved while open. Two approvals of that same revision trigger settlement
  in the same database transaction as completion. Errors roll back the second
  approval and any asset writes. Retried completion does not settle again.
- Offer reads and completed history are scoped to the two participants.
  Recover display number/model/rarity from the native catalog using the approved
  references, never trust client-provided display attributes.

## Required before enabling

The stock market inventory uses SQLite while native GRAM lives in PostgreSQL.
Do not route an atomic trade through the market's two-store reconciliation.
Native MTProto's existing user gift transfer itself creates/commits a
transaction and also updates service messages, saved gift references,
collections, and command receipts. Calling it twice, or only updating owner
columns, would not be atomic or would corrupt native lifecycle state.

Implement a native settlement adapter accepting the caller's transaction, using
the native gift lifecycle and internal GRAM ledger methods without any inner
commit or RPC. Lock native accounts, gifts and balances in a consistent order;
revalidate both active users, each ownership occurrence, native gift eligibility
(cooldown, resale/auction status, restrictions and fees), and available funds
under those locks. The adapter must write transfer records/messages and ledger
entries in that same transaction and emit client notifications only after commit
(for example through an outbox). Use a deterministic receipt keyed by trade and
revision. Then add authenticated endpoints and an explicit confirmation UI
showing complete terms with the revision. Verify rollback/races against the
real schema and gift lifecycle in staging before enabling it.

The PostgreSQL tests use fixture assets, not real users, wallets or gifts:
`FLYGRAM_TEST_PG_DSN='host=/tmp/… dbname=postgres' python -m unittest discover -s tests -p test_native_trades.py -v`.
The test runner intentionally refuses network DSNs.
