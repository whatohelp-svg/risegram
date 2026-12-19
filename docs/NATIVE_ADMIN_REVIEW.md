# Android owner panel: server review and first read-only slice

This is an unshipped review build. Existing Telegram-bot and web routes,
owner roles, cookies and remote-admin token behavior are unchanged.

The native service defaults to no access. Only the server operator can
configure `FLYGRAM_NATIVE_ADMIN_USER_IDS` with exactly two distinct active
native user IDs verified independently for the two approved accounts. Do not
commit the value, put it in the APK, infer IDs from external Telegram handles,
or reuse the bot/web owner configuration. An invalid, incomplete or empty
value denies everyone. The gate resolves the authenticated native
connection on each request and denies non-members, deleted users, bots and
frozen accounts. All supported reads share a small rate limit per configured
slot; the private server audit records the slot and operation, not credentials,
records, usernames or media identifiers.

## First native operations

Both operations use existing `help.getDeepLinkInfo` with an exact reserved
path: no new client identity header, HTTP login, web cookie, or arbitrary
command dispatcher. Unrecognized paths and unauthorized calls preserve the
standard empty response. Call explicitly from the authenticated admin UI; do
not advertise these as public links or cache their responses across accounts.

- `flygram.admin.v1/status` returns a versioned read-only capability.
- `flygram.admin.v1/drops` optionally followed by `/<next_before>` returns
  up to 20 native-published FlyGram drops, including disabled publications.
  The list does not include bot SQLite draft rows not yet published to native
  PostgreSQL. View title, price, cap, remaining stock, state, and (when valid)
  a preview gift ID. Resolve previews from the existing native public gift
  catalog's document, not a new public asset URL. A disabled, sold-out, or
  missing catalog preview must display an unavailable state rather than an
  unrelated picture. A richer collection preview and bot drafts are pending.

- `flygram.admin.v1/drop-preview/<gift_id>/<quantity>/<price>/<upgrade>/<starts_at>/<revision>`
  reads the authenticated operator's proposed settings against one existing
  visible native catalog gift. Price and quantity are integers from 1 through
  2,147,483,647, matching web validation. Upgrade is 0 or 1 and is permitted
  only with an eligible, non-exhausted published collectible revision.
  Starts-at is 0 (immediate) or a strictly future UTC Unix timestamp in
  seconds. Convert web-style UTC+5 input in the UI before calling.
  Revision is 0 for the first preview; thereafter pass the exact response
  revision (native catalog and collectible revision), which rejects stale
  preview requests. Preview is an estimate, not approval or a publication
  receipt; the API creates no server draft. It does not select from bot-only
  draft assets or fetch media over a new URL. The status response advertises
  this scoped operation with `can_preview_drops:true`.

The only SQL for the panel is a bounded, read-only SELECT against the existing native
catalog. This change includes no schema migrations or operations that mutate
users, gifts, stock, balances, settings, or auth. It does not enable the
panel on any running service.

## Existing web action inventory and parity requirements

The public web UI is served under `/admin/`. `POST /admin/login` consumes a
single-use bot code and establishes an HttpOnly/SameSite cookie.
`POST /admin/console` takes `overview`, `analytics`, `current`, `dropPreview`,
`action`, `input`, `command`, or `logout`; it serializes server-side state
and dispatches to the existing channel-Stars, support, admin and tester
routers. This Android review neither reuses that session nor mimics its
command mode. Current sections from `admin.py:home_actions`:

| Web actions | Android backend status / needed next |
|---|---|
| Users, analytics, logs, purchases, market | Pending dedicated per-resource read projections, redaction and auditing; no whole-table export |
| Gifts, catalogue selection, exact preview, stock/price/schedule/upgrade preview, create drop, enable upgrade, stop/resume | Native publications read-only in this change. Read-only form preview for existing visible native assets is implemented. Bot-only drafts need a narrowly scoped authorized read projection from owner-side SQLite plus image permission. Writes need typed prepare/confirm actions bound to revision and actor. |
| Verifications, NFT usernames, bans, assign/remove SCAM/FAKE, SCAM reviews | Pending typed identity actions with consistent exact target checks, audit and explicit operator confirmation. |
| Currency, mass compensation, post Stars | Pending idempotent, bound confirmation with balance/ledger invariants and audited receipts; not exposed. |
| Restoration, recoverable deletion, permanent deletion, number moves, lookup by username | Pending strict target and permissions checks with separate irreversible-operation confirmation; not exposed. |
| Support, testers, functions, tasks, broadcast, maintenance and autojoin | Pending separate least-privilege scopes, message preview/receipt and auditing; not exposed. |
| Admins and database menu | Prefer keeping role changes, backups and destructive database work on trusted operator surfaces. Never expose raw SQL, backup keys, DSNs or production editing to the phone. |

Before any enablement: confirm both owner logins and ordinary/anonymous
denial on a non-production server, test logout and account switching,
exercise cursor/pagination and unavailable previews against a mock catalog,
then review audit behavior. Full web parity is not delivered by this patch.
