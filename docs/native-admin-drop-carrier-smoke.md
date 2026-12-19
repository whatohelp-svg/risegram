# Native gift drop visibility: typed carrier fixture

The pinned gramsrv implements registered `bots.invokeWebViewCustomMethod`.
It derives the viewer from the native request context and resolves the input
bot. The **stock** handler queues an arbitrary custom method and returns
`METHOD_INVALID`, so it must not be used as a working admin operation.
`help.getDeepLinkInfo` remains read-only.

Only the test pins and patches the native source checkout for two reserved
method names on an exact bot ID. The regular application, Dockerfiles,
gateway and service credentials are **unchanged**:

- `flygram.admin.drop-visibility.v1.prepare`
  `{"drop_id":"6","enabled":false}`
- `flygram.admin.drop-visibility.v1.confirm`
  `{"confirmation_id":"opaque-from-prepare"}`

Arguments are bounded, exact and typed. Duplicate/unknown fields, malformed
IDs, unwanted methods, wrong bot, wrong identity, no session and frozen actor
are denied before the fixture bridge. No other operation is relayed, and the
client cannot pass a target URL, shell/bot command, owner ID or session ID.

The actual Go dispatcher is exercised with fabricated native account and
session contexts. It passes only the typed operation to a fixed child
process over a sealed stdin/stdout pipe. The child uses the real tested
SQLite draft/receipt domain with an explicit two-owner synthetic crosswalk,
on a temporary fixture outside any working database. This pairs the native
carrier with authoritative semantics and proves exact draft, same actor /
session, stale version rejection after competing web changes, idempotent
audit, and no changes to payment holds or balances. No auth key, token,
network login, or production request is involved. A successful preview
still reports no write; Go does not access the native gift catalog to modify
visibility.

## What remains before Android can use this

- A reviewed native reserved-method handler genuinely deployed only to an
  isolated QA MTProto server, with the real current user/account-freeze and
  session checks. Bind the opaque session reference to the verified native
  raw origin, canonical authorization and session. Cached canonical
  authorization without a verified raw origin is insufficient, as is the
  client-chosen numeric session ID alone. Bind the bot to a verified dedicated native bot ID in that
  environment; do not expose these methods for other bot instances.
- Verify both exact native owner IDs to the correct **existing primary SQLite
  owner links** and local account IDs from operator evidence. No verified
  crosswalk exists in this fixture for a real owner. Never derive it from
  current phone/username, client-supplied identity, or PostgreSQL gift IDs.
- Replace the test pipe only with a specifically authenticated private
  service channel or a supervised co-located sealed IPC boundary. Verify
  the service origin, versioned typed request, short validity and same
  native session. The fixture is not a deployable service or generic proxy.
- The Android 14.5 code already has generated
  `TL_bots.invokeWebViewCustomMethod` (normally used by bot web views). A
  **native** admin screen can call that generated request without a WebView,
  but only after a typed capability and native-bot verification exist for
  the freshly authenticated account. Use the SQLite-backed draft ID, show
  explicit before/after confirmation, then send the commit; never use the
  read-only PostgreSQL list's gift ID as a write target.
- Exercise on-device with synthetic owners and a separate QA app/backend;
  confirm publisher reconciliation and status. This fixture returns only
  SQLite success with publication pending. Working services are unchanged;
  no actual re-enable or pause has been executed.

## QA authoritative draft list and publisher

`flygram.admin.drop-visibility.v1.list` accepts only `{}` or
`{"before_id":"12"}`. The read-only SQLite snapshot checks the same owner
and live session, exposes up to 20 draft rows descending by their SQLite ID,
and returns `source: "bot_sqlite"` with an exclusive `next_cursor` or null.
Each row contains `drop_id`, `title`, `enabled`, `price_stars`,
`remaining` and `can_change`. Draft IDs are canonical decimal strings
in all QA wire responses; prices and quantities are integers.
No production capability flag is set. A future gated client must require
explicit server `can_read_authoritative_drops` and `can_change_drop_visibility`
under the current authenticated native account, and use the verified
dedicated QA bot's resolved InputUser with access hash, not InputUserSelf.

A separate fixture runs the existing Python publisher against exact SQLite
draft states and a simulated typed catalog endpoint with matching preseeded
publication metadata. It checks no import/assets are requested, same command
receipt is reused after lost acknowledgement, the expected target is
read back and unrelated stock remains untouched. This is not evidence
that a real working native catalog or published offer has changed.

The SQLite boundary additionally requires an explicit durable per-owner
attestation for the exact native ID, primary bot owner chat and local
account. Only the fixtures provision the table and synthetic rows;
missing/revoked attestations fail closed. In production
`verified_peer_links` is derived from phone-linked verification and must
not serve as admin authorization. No live owner attestation was inferred
or created.
