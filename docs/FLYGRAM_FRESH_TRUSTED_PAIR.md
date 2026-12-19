# Paired ordinary private OTP and committed native receipt candidate

Both integrations are default off. The single existing bot poller and
incumbent DB/provider/payment handlers are not replaced. Python uses the exact
same local approved bot identity and private actor established by its existing
authenticated /start + signed inline Mini App + explicit Terms flow. SQLite
journals only opaque grant, delivery, actor, expiry/state and confirmed private
message ID; never saves OTP. An ambiguous or interrupted send is terminal for
that delivery, including after restart. No retry or old-provider fallback for
a fresh signup. Native only persists the exact grant/phone/delivery and its local
permanent RPC auth key after the dedicated TLS webhook validates an exact private
ack. Python never sees that key.

Pinned native SignUp commits user, persisted session and outbox in PostgreSQL.
Native worker begins only at `OnServing`, sends a replay-fenced recent signed
heartbeat, reads *committed* pending receipts, and relays only their exact
identity tuple through the same private vetted timestamp/HMAC envelope.
Python verifies that immutable receipt against the already confirmed private
delivery and grant. Exact duplicate receipt acknowledgement is safe; conflicting
user/phone/delivery/generation and not-yet-sent/uncertain deliveries fail.
Only a successful exact acknowledgement marks the native outbox relayed.
No browser/client receipt endpoint, activation flag defaults off, no update poll
changes, old account linkage and no real commands/channels.

## Fail-safe operational order (no step performed in source CI)

1. Independently approve the dedicated native generation/number block, old
   overlap checks and guard rollout; both old SQLite/native stores must
   durably seal the same block before fresh activity. Keep one old bot
   consumer, original DB/ledger/provider/payment jobs untouched. Prepare
   isolated fresh PostgreSQL/Redis/storage with rollback and confirm no old
   identities, credentials or world-readable access leaked.
2. Verify the same Telegram bot ID, private inline Mini App launch/fragment,
   same-host TLS ingress and isolated fresh-only HMAC key (different from
   incumbent). Verify fresh-side SQL roles, receipt schema and exact native
   endpoint, with no publicly trusted caller capability or auth-key disclosure.
   Keep end-user routing and feature flags off during preparation.
3. Boot the distinct fresh native candidate with the dedicated fresh bridge
   settings, then verify a private operator-owned canary through exact native
   OTP/security path, both seals and startup/heartbeat readiness. Confirm one
   real persisted native actor + one matching receipt, replay denial, recovery
   on a fresh runtime restart and old ordinary sign-in/deposits unaffected.
   Existing-account re-login/recovery policies are separate from new signup;
   do not promise that all-client cutover before testing those paths.
4. On mismatch, stop new public entry and route no ordinary traffic into the
   fresh native service. Do not merely disable the fresh native guard while
   leaving that listener publicly reachable. Preserve both ledgers, old queue,
   committed fresh grants/receipts and validated old seals. Safely drain or
   retain exact committed receipt relays; never reopen the block after issuance.
   Default-off incumbent rollback never swaps SQLite, drops its update queue,
   discards deposits or wipes the old DB.

Nothing was deployed, configured, or sent in this integration. CI used
synthetic PostgreSQL, SQLite, loopback HTTPS/API and mock Telegram recipient;
production bot permissions, deployment and actual app/device verification are
still operational gates.

The native image also carries the previously verified strict bootstrap seed
ordering and clean-mode signup no-autojoin guard. These do not provision any
channel or import any old channel/content on a fresh launch.
