# Native admin gift drop visibility: QA bridge, not an enabled route

## Data ownership

Web admin (cookie/session + owner-only gift router) and the bot currently call
`gift_admin` for `adm:localgift:toggle` and update
`gift_drops.rg_gift_drops` on the **existing bot SQLite volume**. That row is
the authoritative drop/draft, including scheduled and unpublished drops.
The current native read surface is PostgreSQL `star_gift_catalog`, which
shows published copies, not drafts; its bigint gift ID is not a SQLite
drop ID. The existing publisher reconciles the authoritative SQLite state
to the native catalog. Do not write PostgreSQL gift visibility directly as
an Android parity action; the publisher can undo such a write and it would
not represent the same web draft.

## Shared action and safety

- `gift_drops._set_drop_visibility_tx` is a shared versioned write for the
  current web/bot toggle and the new typed bridge. A competing web change
  invalidates a preview even if it toggles back to the original value.
- The bridge preview reads SQLite without modifying it. It returns an opaque
  short-lived confirmation token and the exact collection, SQLite ID, title,
  price, sold/total, scheduling and before/after state. No business or audit
  write happens without a separate explicit confirmation.
- Confirmation rechecks live native owner session validity, exact native to
  bot-owner mapping, verified primary link, current web account and owner role,
  banned status, immutable preview data and current hold policy. It uses
  no phone/username lookup, inferred ID alias or supplied actor from a
  client. The same SQLite transaction changes exactly the versioned drop
  `enabled` bit and adds a durable actor/session/intent/audit receipt.
  A replay in the original session returns the receipt without mutation.
- The response reports SQLite state and `native_publication: pending`.
  It does not assert native catalog propagation or modify purchases, gifts
  already issued, stock, balances, holds or other drafts.

## Typed gateway contract

The current `help.getDeepLinkInfo` native admin convention stays
**read-only**. Do not add write commands there, a generic HTTP/URL proxy or
a browser cookie impersonator.

Use a separately reviewed authenticated, non-cacheable typed native request
with exactly two operations (illustrative JSON relay protocol here, not a
route that this branch registers):

```text
PrepareDropVisibility { drop_id: decimal-string-from-authoritative-list, enabled: boolean }
ConfirmDropVisibility { confirmation_id: opaque-string-from-prepare }
```

Before wiring that transport, confirm the same exact two current MTProto
native IDs through the trusted native session context; enforce authentication
and native non-bot / non-deleted / non-frozen checks on **both** calls.
Provision an explicitly verified server-side crosswalk to two distinct
primary bot owner links and local accounts; the bridge requires owner parity
with the web action, not a broad admin role. Pass the principal from the
server, never from JSON. A session reference is a stable non-secret opaque
server identifier for the authenticated native session (not a token/key).
The equivalent private handoff must be authenticated and authorized for
this one typed service only; do not expose a localhost/management credential
to Android or register this on the public web server.

In the Android admin settings, use a fresh SQLite-backed typed draft list
(or detail lookup) before showing an action, display the exact draft and
old/new state in a native confirmation dialog, and send commit only on that
explicit confirmation. Do not show, infer, or auto-apply a mutation until the
typed server capability and verified owner session are available.

**Status:** authoritative mutation, web conflict handling and bridge semantics
are tested on disposable SQLite. A production/native transport, real owner
crosswalk, native catalog propagation and device UI are not verified and
remain blocked. No action, re-enable, credential read or deploy has occurred.
