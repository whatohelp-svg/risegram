# Clean FlyGram cutover hold

This branch is a startup safety guard, not a deployment or a data migration.
Existing behavior is unchanged unless explicitly started with
FLYGRAM_CLEAN_RELAUNCH_BOOT=1.

With that flag set, the bot requires DB_PATH=/data/flygram_fresh.db,
RISEGRAM_LEDGER_DSN explicitly selecting database flygram_fresh, and no
RISEGRAM_NEON_RESTORE_ON_START=1. It never reads or restores a SQLite backup.
It initializes the separate SQLite schema and its local owner/Telegram link
with no starter NFT usernames, checks/prepares the fresh native ledger
schema, and leaves historical jobs disabled. It does not delete or restore
any data. It does not start Telegram polling, so no old queued payments,
callbacks, or refunds can be processed under the new generation. Public
portal/HTTP and outbound OTP mechanism are distinct from polling.

## Required order for execution after separate approval

1. Record independently reversible old service references. Quiesce public
   writes and both payment/update consumers; do not drop old Telegram
   updates or mutate the old DB or mounted files. Reconcile outstanding
   paid operations only against their original generation. Prefer a new
   confirmed Telegram bot identity for the new generation if feasible.
2. Preserve the old native DB, old bot SQLite, and old Redis unchanged.
   Verify this fresh SQLite path did not exist or contains only this new
   generation. Use fresh Redis DB/service and separate blob/staging, media,
   and wallet state locations. Preserve the established server transport
   identity separately if the current APK expects it; do not copy the whole
   old state mount or Redis into the fresh instance.
3. Keep native admin ID allowlist unset (numeric IDs can repeat on the
   fresh database). Point the fenced native server's TELESRV_POSTGRES_DSN
   and bot's RISEGRAM_LEDGER_DSN at the same new generation/database.
   Verify all linked private native admin API, Bot API, OTP webhook, Web
   proxy and TypeVirt targets use that native stack. Keep public writes
   fenced while proving this. An HTTP health check alone is insufficient.
4. Before polling: prove the native migration version, fresh-generation
   ledger DB identity, transport health and OTP routing independently;
   check test onboarding resolves the same new peer through native lookup
   and bot SQLite delivery link. Confirm the fresh store has no historical
   purchases, wallet jobs or queued old callbacks, and use a verified
   new Telegram bot token or first reconcile and isolate old pending
   updates without purging or replaying them against the new ledger.
5. Keep the clean hold until a separately reviewed release allows only
   fresh registration/polling and retains the historical job guards. Do not
   simply unset this branch's flag: that would re-enable old scripts.
   Verify first account registration privately, then tester separately;
   confirm both exact new identities through authenticated app sessions and
   native lookup before setting the numeric native admin allowlist. Bot's
   SQLite OWNER_ACCOUNT_ID and private Telegram delivery ID are distinct
   from the native MTProto account. Do not use first generated ID or a
   public handle alone as proof of the owner.
6. Only after the new identities have been independently verified and the
   user authorizes release, reopen writes. Creating channels, publishing
   drops, adding role marks, autojoins and changing balances are separate
   actions; none are part of initial staged boot.

Rollback is a coordinated stop and reversal to the original references for
each affected service, not a copied dump, a mixed ledger, or a cache flush.

## Optional isolated owner-OTP route (not an instruction to create or replace a bot)

When the operator has separately approved and verified a distinct Telegram bot
identity, record its public numeric ID as FLYGRAM_CLEAN_FRESH_OTP_BOT_ID and
the old bot's verified public numeric ID as FLYGRAM_CLEAN_PREVIOUS_BOT_ID. Use
the matching new token in the fenced service only. Without both values the hold
remains and no OTP/callback intake is exposed. At runtime getMe() must match
the expected new identity, differ from the previous identity, and
OWNER_TELEGRAM_ID must be explicitly configured and verified independently.

The existing signed native OTP delivery route accepts login only for the fresh
SQLite owner-account/explicit private Telegram link, from the verified native
provider. It rejects change-phone and generic bot API code/session flows during
the hold. Only after local native-ledger readiness and successful signed
owner-specific OTP delivery does a separate Dispatcher start. It sees only
callback updates and accepts exactly the fresh current Terms button for the
verified owner in their private bot chat, with a still-pending signed OTP.
It does not register payment, channel, support, normal startup, or greeting
handlers. The owner must first open the bot chat; action is a real explicit
tap on the current Terms, not a seeded acceptance or bypass.

Retaining the old Telegram bot intentionally does not satisfy this optional
path. Do not start a restricted dispatcher against the current bot merely
because a current queue count is zero: getUpdates offsets can acknowledge
historical events, and invoices issued before freeze may still produce
successful_payment. A separate operational approval must drain old
payments, callbacks and native jobs against the original generation, with
new checkouts fenced, one verified consumer, and no forced offset jump,
purge or dropped updates. A dedicated same-bot release would then need to
prove the retained bot identity, verified complete old-generation drain,
new write fences and clean native readiness before minimal polling. This
branch deliberately does not provide a same-token override.
