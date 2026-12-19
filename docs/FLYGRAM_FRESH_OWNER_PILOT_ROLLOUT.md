# Fresh owner cutover pilot (staging branch only)

This candidate composes the existing isolated owner flow into the real aiohttp
API runner and exact owned native Docker overlay. The old site and native
sender behave as before when FLYGRAM_FRESH_OWNER_ONLY_PILOT is absent. This
candidate never reads/acknowledges Telegram updates, changes webhooks, refunds,
or substitutes the old provider for a fresh request.

## Decision before any deployment

Choose an owner-only pilot (ordinary logins on the *fresh native* service are
denied during the pilot), or keep the old service unchanged and wait for a
fresh ordinary signup/Terms lane. Ordinary registration on the fresh realm
cannot safely share the old provider: the old site handler looks up the
recipient, bot chat link and Terms in its global old SQLite. Swapping that DB
path would separate old pending payments/deposits from their original ledger.
There is no safe all-users flip here. The old bot must keep its single original
poller and original SQLite/ledger until separately reconciled and approved.

For an approved pilot only:

1. Keep the old native/old bot/SQLite/Redis/blob/ledger destinations intact.
   Build the pinned candidate as a distinct fresh native runtime. Do not
   replace the installed old workspace or switch live routing for everyone.
2. Verify separately the fresh PostgreSQL target `flygram_fresh`, independent
   Redis, blob/identity handling, and backup/rollback plan. Provision one
   operator-controlled `flygram_relaunch.realm` marker row (`singleton`
   boolean true, unique, and `generation` matching the same exact 32 hex
   characters on both sides). Neither setup path creates that table.
   The old host uses a separate certificate-verified read-only fresh connection
   only for that marker; official old DB globals remain unchanged.
3. Verify exact actual Telegram bot identity/private owner recipient before
   activation. Prepare a dedicated native ingress signer unavailable to the
   old process; no credential is supplied by this repo. Use enable flag only
   on the existing HTTPS bot/API host intended to serve the new sidecar route
   and on the separate fresh native service. Native also requires clean boot
   flag and no email login. Fresh native sends to
   `/internal/flygram-fresh-owner/v1/native-delivery` over HTTPS only. Existing
   ordinary `/internal/mtproto/otp` remains as-is. Durable consent is confined
   to an explicit fresh journal directory, with exactly displayed current
   Terms revision bound. Use one pilot host replica; nonce/code are in RAM
   and duplicate logged delivery is not retried across restarts.
4. Test actual owner Telegram client launch (fragment + signed initData),
   native signup and new account proof without owner roles. If failure,
   disable both pilot flags and leave the old deployment/queue untouched.
   Only after the reserved native account ID is independently verified can
   owner privileges be reviewed. Do not autojoin or create channels.

CI here checks the owned overlay builds and its routing gates; no production
activation, absolute end-to-end with live Telegram/Android, nor ordinary
fresh signup claimed. See earlier 50508012082 for native executable + PG18 +
mock Telegram integration on the upstream pin.
