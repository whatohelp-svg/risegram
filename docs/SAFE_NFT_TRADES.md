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

## Native adapter handoff for the pinned build

`server/Dockerfile.mtproto` builds external `iamxvbaba/gramsrv` at
`18511c2227b3cf4f4006ea3fc63ac10910f55530` and applies patches maintained in
the FlyGram repo. Keep the future adapter as an owned patch under
`server/patches/`, pinned to that commit and checked by `git apply --check`.
The external submodule is not an owned repository. Do not fork, update its
pin, or enable the adapter as part of the current coordinator branch.

| Boundary | Where it lives | Adapter rule |
| --- | --- | --- |
| Bot market inventory | SQLite `user_nft_inventory`, `market_listings`, `native_wallet_jobs` in `database.py` | Keep separate. IDs there are not `unique_star_gifts.id`. `native_economy.deliver` uses reconciliation, not an atomic cross-store trade. |
| Native collectible | PostgreSQL `unique_star_gifts`, `peer_star_gifts` and `star_gift_user_message_refs` | Unique ID + current owner-side message ID identify the occurrence. Validate both under transaction locks before any mutation. |
| Internal GRAM | Same native PostgreSQL primary: `ton_balances`, `ton_transactions`, native transfer receipts | Use signed integer units and native journal semantics; no TON network, wallet-key action, or second database connection. |
| Consent and outcome | `flygram_trades` and immutable `flygram_trade_revisions` on that same PostgreSQL primary | All state-changing approvals and final native effects must use one transaction. Python code is a tested SQL coordinator/behavioral reference, not an RPC into Go. Implement its contract in native storage or expose a single trusted native transaction entry point owning it end to end; do not run the coordinator and an RPC as two writers. |

### Implementation seam, not yet enabled

1. In native `internal/store/postgres/star_gift_lifecycle.go`, extract the
   private user-to-user branch of `TransferStarGift` into a caller-transaction
   variant. Keep the existing standalone API behavior unchanged. Reuse the
   `privateSendTxHooks` path in `message_send.go` rather than writing owner
   columns directly. `WalletTransferStore.sendGramTransferMessage` already
   demonstrates the safe pattern: clone `MessageStore`, set its `db` and
   `q` to the given `pgx.Tx`/its sqlc queries, rebind
   `pgBoxIDAllocator` when present, and mark user lanes held. An inner
   `Begin/Commit` must be a savepoint, never a separately committed RPC.
   A failure propagates out to roll back every trade leg.
2. Acquire the same ordered participant send lanes used by native transfers
   before borrowing the transaction. Acquire `lockUsersForUpdate` in ascending
   user-ID order before row locks. Re-read and lock the offer and verify the
   submitted version and authenticated participant. Lock/check both users
   active, both recipient block relationships, then validate the gift rows
   in a stable unique-ID ordering with `lockTransferableStarGift` and
   `ensureNoStarGiftMarketConflict`. Require the returned unique ID to match
   the offer in addition to the saved reference. Use the existing lock
   conventions for the wallet rows and avoid taking locks in the reverse
   order of other native gift/wallet writers. Retried serialization failures
   replay the same trade/version and never generate a new offer ID.
3. First rollout: personal user-owned collectibles only, no channel gifts,
   exported/burned gifts, listed or pending offers, or gifts with positive
   transfer fees. Reject any changed cost or eligibility. This avoids
   silently charging RiseStars not in an approved revision. Only add paid
   legs after displaying per-gift fees as immutable approval terms and testing
   both fee paths. A revised offer revokes both previous approvals.
4. For each validated gift, preserve the existing transfer hooks:
   update `unique_star_gifts`, remove source collection membership, create
   normal sender/recipient service actions and local box IDs, update
   `peer_star_gifts`, register the new `star_gift_user_message_refs` entry,
   retire source user messages with `retireUserStarGiftMessagesTx`, and store
   the native transfer command receipt. Use a deterministic per-leg command
   ID derived from trade ID/revision/gift ID; detect unexpected existing or
   partial receipts rather than silently skipping a leg. Wallet card sticker
   removal must use the existing gift lifecycle ownership reconciliation;
   verify both cached and freshly loaded profiles.
5. Extract the internal GRAM posting and receipt/message part of
   `internal/store/postgres/wallet_gram_transfer.go` into a caller-transaction
   helper; do not call `TransferWalletGram` as an independently committing RPC.
   Apply only to the approved payer after verifying the deployment's internal
   transfer capability, starting-grant constraints and native spending
   authorization. Reuse existing one-use authorization at approval without
   storing the raw proof. Persist an expiring approval bound to account,
   trade ID, revision and exact recipient/amount; final settlement rechecks
   those bindings and cannot reuse an approval from another offer or session.
   If this cannot preserve the existing native spending-authorization policy,
   keep GRAM side payments disabled. Use an immutable trade/version settlement
   receipt and keep both wallet postings, their journal, chat actions and the
   completed state in the same transaction.
6. Return success and publish any live updates only after outer commit.
   Durable native message/update events and dispatch outbox entries belong
   inside the transaction. Do not send HTTP, Bot API or push calls in the
   locked section. History should read the immutable completed revision:
   provide native number/model/rarity for stable unique IDs while keeping
   recipient-only fields and authorization data private. Pending offers can
   be cancelled with no asset writes.

### Proof required before the feature flag may be enabled

Use the actual pinned Go server with migrations in an isolated PostgreSQL
instance, synthetic internal accounts and wallet units, never a copied
production DSN. Validate through authenticated test endpoints plus DB/assertion
reads:

- Two bidirectional gifts plus optional GRAM: both current saved-gift refs
  resolve; old source refs no longer let the owner manipulate the item; both
  message boxes and read projections reflect the transfer; GRAM is conserved
  and both history entries and the single settlement receipt agree.
- Fault after each phase: first gift owner write, first gift message and
  reference update, second gift update, sender debit, second journal row,
  and final trade state. After rollback no ownership/ref/collection/receipt,
  balance, message or outbox mutation leaks. Any verified earlier consent
  remains scoped only to its unchanged revision.
- Race two final approvals, duplicate RPC after lost response, cancel vs.
  final approval, revise vs. final approval, competing trades for the same
  gift, ordinary gift transfer or listing during approval, concurrent debit,
  and same unique gift returning to the same owner with a different saved
  message reference. Assets and receipts may move at most once.
- Permission cases: unrelated caller, self trade, inactive/blocked account,
  restricted/resale gift, stale approval, fee/capability change, expired
  payment approval, insufficient balance, and overflow. None may debit or
  transfer. Verify restart, notification replay, cache consistency and
  upgrade from the current schema.
- A feature flag defaults off and guards both UI and native endpoints. Only
  enable in staging first. No user-visible activation, database migration or
  balance movement is part of this branch.

The current test environment verified coordinator SQL and rollbacks using
embedded PostgreSQL fixtures. It could not open Unix sockets for native
PostgreSQL or compile the pinned generated Go RPC package within its memory
limit. This handoff does not claim native message/ownership atomicity was
verified.
