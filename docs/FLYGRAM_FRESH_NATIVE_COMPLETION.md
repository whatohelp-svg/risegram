# Opt-in native completion for the ordinary signup candidate

The existing native auth flow verifies SMS and consumes its one-time signup
marker; only then may the configured reserved-range committer run. Outside
the sealed ordinary range the original auth code runs unchanged. In-range
missing/wrong receipt, wrong generation, unrelated native authorization key,
expired delivery, or SQL error fails closed; no fallback to ordinary signup.
After consumed marker + failed commit, request a new code rather than trying to
restore the marker.

The native preflight is disabled by default and checks fresh boot, exact fresh
database and TLS peer verification, generation before migrations and isolated
configured HTTPS webhook path. Existing pinned Auth/User/Authorization stores,
permanent-key checks and update-baseline logic are reused. User and persisted
auth-key→user session binding and idempotent completion row share one outer
PostgreSQL transaction. Receipt contains only existing internal grant/delivery,
generation, phone, native actor and auth-key IDs locally; the native key ID must
never be emitted to an external bridge. No owner/balance/payment privileges.

The supplied SQL is not wired as a runtime migration. Before a later rollout,
operator-approved fresh-only RBAC/schema and a trusted native egress writer
must materialize exact grant+delivery receipts after an acknowledged send to
the signed grant's Telegram private recipient (and retain the *originating*
native auth key ID locally using the existing `rpc.AuthKeyIDFrom(ctx)`; never
trust an HTTP-supplied key or disclose it). No live egress is added here. The
public Python capability still needs that physically real verified bridge and
a signed durable receipt relay; it must remain unmounted until both exist.
The terminal receipt table is an outbox, not an enabled receiver. Downstream
may consume only idempotent committed generation/grant/delivery/native-user
bindings; it may not infer completion from a phone lookup.

QA uses exact pinned native service and disposable PG18. The test sender
observes synthetic SMS codes in-memory, never prints them. Fake upstream
delivery receipts are staged only in the fixture to exercise the real
post-verification and rollback paths. No deployment or production writes.
