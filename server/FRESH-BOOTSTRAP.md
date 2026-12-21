# FlyGram clean bootstrap (source candidate, not deployed)

This image still uses the exact upstream migration runner, including its transaction, advisory locks, phone-identity checkpoint, version tracking and subsequent migrations. The first migration alone loads its unchanged canonical seed before creating indexes, constraints and triggers. PostgreSQL validates those constraints when it installs them. It no longer sets the privileged `session_replication_role` GUC. The Docker overlay verifies both the original and the resulting migration digests and fails on drift. Existing initialized databases do not re-run migration 0001.

Guardrails for an independently authorized cutover:

1. Keep the old database, database config, Redis namespace and volume available for rollback. Point a single native instance at a **direct TLS** PostgreSQL connection to the empty new database via a database/schema owner able to create `pg_trgm`; no manual schema-version row.
2. Use a verified empty Redis logical database for native keys and independently isolate other Redis writers; never flush the old cache. Use isolated blob/staging/wallet/portal local paths. Preserve only the existing native presentation/server identity required by released clients, not user sessions, old media pointers, account rows or wallet state. Verify that the exact persisted RSA path configured in the service matches the client identity.
3. Set `FLYGRAM_CLEAN_RELAUNCH_BOOT=1` consistently on native and the Python bot/portal. Pause old periodic workers and do not have two processes poll the same bot token. Leave `FLYGRAM_NATIVE_ADMIN_USER_IDS` unset until both owners have registered anew and their numeric native IDs are independently verified. Establish any official channels and their public aliases by current owner permission, not old numeric IDs.
4. Readiness means clean version `20261121020000`, listener/Redis healthy, synthetic clean login/registration without old data, create channel and public alias lookup, send and retrieve a message and verify media; real OTP delivery is an independent smoke check. Validate public routes and enable consumers as a set with verified auth/bot identity. Revert service/env/routes and Redis selection together if runtime checks fail; never merge fresh user traffic into old data by accident.

Fixtures and tests run on local throwaway PostgreSQL; no live database, actual credential, release, service/bot or deployment is used.

## Exact integration boundaries

The existing bot token is not polled in clean mode. Keep the old production bot responsible for old approved-payment reconciliation, or establish an independently verified identity and drain plan. This candidate does not implement that drain, does not create a new Telegram identity, and cannot establish Telegram ownership or update wallet balances. The clean hold intentionally is not a publicly writable relaunch. With the flag absent, native signup autojoin and Python normal startup/polling paths preserve their prior branch semantics. Existing database migration 0001 is not replayed. This is a scoped source assertion, not production replay evidence.

Set the native flag only after separating Redis, media and other state. The Python side additionally validates `DB_PATH=/data/flygram_fresh.db` (not a symlink), `RISEGRAM_LEDGER_DSN` explicitly names `flygram_fresh`, and historical restore is off. Never retarget the old database or release its preserved volume. Avoid using an old OTP bot unless ownership, safety of routing and in-flight delivery have all been verified.
