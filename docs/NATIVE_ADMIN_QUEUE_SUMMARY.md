# Draft: native owner support and moderation summaries

This proposal is not enabled or advertised. The implementation is a
projected read-only SQLite function with synthetic tests, not an open
RPC or a rendered Android menu. The website remains authoritative for
ticket actions/threads and case review.

| Section | Future independently negotiated capability | Strict v1 summary |
| --- | --- | --- |
| Support | `can_read_support_summary` | `{"version":1,"view":"support_summary","open":0,"priority_open":0,"answered":0,"closed":0}` |
| Moderation | `can_read_moderation_summary` | `{"version":1,"view":"moderation_summary","pending_total":0,"pending_scam":0,"pending_fake":0}` |

Source: current web `support_console.py` and `database.py`. Support
counts `support_tickets.status` with optional authoritative
`support_console_meta.priority` on open tickets; moderation counts only
`scam_requests.status='pending'`, grouping the SCAM/FAKE flags.
An unknown pending label may contribute to the total without a specific
subtotal. Drafts, unpaid and resolved complaints are not pending.
No contact information, text, user/target ID, ticket/case ID, account
identifiers, payments, replies or mutations are returned.

Recommended transport: reuse the vetted sealed native-to-SQLite admin
bridge once reviewed and independently enabled for this scope, with
fixed names `flygram.admin.support.v1.summary` and
`flygram.admin.moderation.v1.summary`; params are exactly `{}`. The
native server must validate the real current principal/session, exact
trusted bridge bot and owner crosswalk for each route across both
services. A capability is false/absent without the scoped bridge and
authoritative source health. Do not reuse the bot/web session cookie,
client-supplied actor, display name, phone-derived account link,
arbitrary command, target URL or user-configurable bot.

No deployment or full ticket/complaint parity is implied. A later
review must run native RPC-level tests for no session, unlisted users,
revoked binding, wrong bot, malformed args, missing schema and read-only
success, then Android may show these sections only with capabilities
affirmatively present. If a source or owner proof is unavailable, fail
closed; never invent zero counts. Use bounded non-negative counts,
session-scoped response epochs and a no-cache view; redact technical
errors and audit the operation but not response fields. Support replies
and complaint decisions require separately scoped actions.

## Isolated paired status and wire

The staging fixture uses the pinned native Go dispatcher with synthetic
transport identities and a sealed, temporary SQLite child process.
`help.getDeepLinkInfo("flygram.admin.v1/status")` grants these booleans
independently, after the same native session, exact active configured bot
identity and exact live SQLite owner attestation. It does not run queue
aggregates to determine availability. Missing schema and disabled view
grants both fail closed. Successful typed response contains only
`{"ok":true,"result":{...strict summary above...}}`. Negative cases are
generic native errors or `{"ok":false}`; callers must never infer zeros.
The two reserved namespaces fail closed for unknown methods without
reaching the stock bot queue or the sealed process; only those two exact
summary methods cross the boundary.
No private row details or writes, account setup, production configuration,
native deployment, or Android device testing are performed.
