# Isolated same-bot fresh signup launcher (default off)

Production-shaped source: `Procfile` => `python run.py` => `await bot.main()`.
`bot.main()` constructs the same Dispatcher, installs the same message/callback
outer GuardMiddleware, registers the same startup handler, and starts the
same sole poller with the same allowed_update resolution after API setup.
The original startup keeps `delete_webhook(drop_pending_updates=False)`
unchanged; the added launcher neither invokes it nor adds a poller.
Shutdown still cancels native-service tasks, closes API runner and bot session;
old payment/precheckout/startup/shutdown handler source is unchanged.

Before GuardMiddleware's first legacy account lookup/allocation, the new
exact private Telegram command entity `/start flygram_fresh` (no variants,
forwarding/bot/chat impersonation) is intercepted only with
`FLYGRAM_FRESH_START_ENABLED=1`. Ordinary `/start` and payment updates follow
the original code. A same-host inline Telegram `web_app` launcher is sent only
when the local API runner actually mounted GET `/fresh-signup/v1`, the
certificate public origin exactly matches the configured Railway DNS host,
and that endpoint supplied a fresh-only `FreshLauncherProof` whose live
readiness check is true. Before that, the exact opted-in command fails closed
with a message and does not allocate an old user. Script never reads the old
ledger for the fresh launcher; rate limiting is in-memory and bounded.

This branch only prepares the launcher. The ordinary fresh grant endpoint
does not yet set the typed readiness proof in a real app, and the old number
seals have not been applied. Keep the flag off until the same sealed range,
fresh consent/Telegram identity, actual private Bot API ability, exact domain,
native routing and client signup are independently verified. CI is entirely
loopback with synthetic identities and stubbed payment persistence.
