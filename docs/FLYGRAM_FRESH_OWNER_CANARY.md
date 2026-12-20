# Private FlyGram clean-start operator canary (source only)

Do not use this branch for public rollout. The single configured Telegram actor
is independently verified before operations and comes only from a private
operator setting, not the app account's display name or caller request. The
existing bot and one incumbent poller are unchanged. Without the typed canary
actor and existing opt-in setting no onboarding routes mount. Both the exact
private Telegram invite and the signed Mini App Terms request require this
actor. The disposable fresh journal is durably pinned to this actor; it rejects
an actor change or a journal with another actor's grants. Never reconfigure this
journal to test a second person.

| Runtime | Prerequisites |
|---|---|
| Existing bot/portal (same service, same old poller and volume) | Current original `DB_PATH`, provider, bot token, owner and ledger unchanged; `FLYGRAM_CLEAN_RELAUNCH_BOOT` must not be set to 1 here. Code overlay must preserve latest V3/steady-state verifier and live paths. Dedicated settings: `FLYGRAM_FRESH_START_ENABLED=1`, `FLYGRAM_FRESH_CANARY_TELEGRAM_ID`, exact existing verified `FLYGRAM_FRESH_ORDINARY_BOT_ID`, current `RAILWAY_PUBLIC_DOMAIN` TLS, separate canonical absolute `FLYGRAM_FRESH_ORDINARY_JOURNAL_DIR` on persistent volume, `FLYGRAM_OLD_NATIVE_SEAL_DATABASE=risegram_live`, independently read-only `FLYGRAM_OLD_NATIVE_SEAL_RO_DSN` TLS verify-full; its role needs only the live seal registry SELECT and Postgres catalog reads. |
| Both | Exact already-sealed `FLYGRAM_FRESH_REALM_GENERATION` and `FLYGRAM_FRESH_BLOCK_LOW/HIGH`; matching dedicated `FLYGRAM_FRESH_ORDINARY_OTP_KEY` (at least 32 bytes, not existing OTP secret). |
| Separate native canary runtime | Exact trusted native image and server target; `FLYGRAM_CLEAN_RELAUNCH_BOOT=1`, `FLYGRAM_FRESH_NATIVE_COMPLETION=1`, `TELESRV_POSTGRES_DSN` explicitly DB flygram_fresh, TLS verified, matching persisted generation realm marker before migrations; isolated Redis ACL/namespace plus persistent isolated blobs/wallet and RSA identity. `FLYGRAM_FRESH_ORDINARY_OTP_URL` exactly the incumbent HTTPS host plus `/internal/flygram-fresh-ordinary/v1/native-delivery`. Native boot also requires its configured standard webhook provider/separate URL and key, not the dedicated fresh values; outside the reserved block it still delegates to the standard provider. |
| Canary Android app | Point only a dedicated installed test client to independently verified isolated host/port/DC and that runtime's pinned non-test RSA fingerprint. No production APK config, domain/DNS switch, or old public client reroute. Restrict network ingress to the operator test client (or fail closed for all non-reserved numbers on the disposable listener before exposing it), because the native outside-block provider is still callable. |

No public Railway docs/config review can establish that an unused isolated
runtime or traffic fence already exists. Reuse only a runtime previously
confirmed idle, isolated from incumbent routes/data, with adequate existing
capacity; an active incumbent native process cannot bring up both realms by
changing just one PostgreSQL DSN. Do not allocate paid capacity without approval.
Use owner-proven canary identity and an explicitly approved narrow activation
only after actual configuration review. Never promote a held environment patch
just to run the canary; if settings cannot be applied independently, stop.

The bot bridge `OldSealPair` opens the original SQLite with `mode=ro` on
startup and on demand. This should be verified on the actual incumbent service
because WAL sidecars can disappear when no normal handle holds them; unlike V2/V3
startup verification it does not reuse an incumbent handle. If startup/readiness
fails, keep routes disabled and use scoped read-only lifecycle review; never open
a new writer just to create sidecars or skip the live seal checks.

Canary success: exact approved private `/start flygram_fresh`, Mini App explicitly
accepts current Terms, bound native test client signs up, native completion and
private delivery acknowledgement correlate, restart recovers the exact durable
receipt, old app sign-in/site/poller/deposits unchanged. Stop on any ambiguity;
do not unseal or reset any consumed grant.
