# FlyGram history reset: aggregate-only operator impact review

The SQL is an assessment, not an execution plan. Run it only after verifying the
exact deployed FlyGram build, pinned upstream migrations and patched schema,
using an approved read-only role on the intended source or isolated restore.
No endpoint, credentials, DSN, production IDs or mutation commands are supplied.
Use a clean psql invocation with local customizations disabled and tuples-only,
quiet output. The file opens one repeatable-read, read-only transaction with
statement/lock deadlines and rolls it back. Stop on any psql error, unknown
schema/missing column, timeouts or alias mismatch; do not relax the scope. It
returns one JSON object and never returns message bodies, internal IDs, phone
numbers, wallet details, usernames other than the three approved aliases, or
session credentials. PostgreSQL reads only the named metadata required to group
and classify rows; body columns are not selected.

## Inputs and buckets

- Current active peer username registry must resolve `chat` and `group` to one
  live megagroup and `rise_gram` to one distinct live broadcast. No title guesses,
  dormant names, or OR fallback. Missing/duplicate/wrong type yields STOP and
  all candidate reports empty. No identity targets are printed.
- Channel buckets are mutually exclusive first blocking reason, not total counts
  for overlapping risks. Linked discussion, monoforum, forum/communities,
  gift-linked messages/assets, allocated scheduling, missing/protected creator,
  missing genesis, and collectible or profile dependencies on non-kept peers
  take precedence. Count visible non-genesis rows and kept active memberships.
  An eligible-looking non-kept peer is **review only**: separately inventory
  channels' economy, paid posts, invite/boost and ownership dependencies before
  authorizing any closure. Neither explicit membership nor a creator row is
  permission to take over an account or its session.
- Normal private messages are grouped unordered by participants. Report mailbox
  row counts, not unique logical-message counts. If either mailbox has a gift
  alias (including a prior deleted box), a bot/support/login/security/unknown
  endpoint, a service message, pending schedule, or self/Saved Messages, block
  that entire pair from the ordinary history plan. Scheduled-only pairs with
  no visible current history are not reported or changed. Legacy non-user peer
  regimes, secret chats, business connections, bot/local SQLite, web-only
  state and externally stored media are not authorized by this report.
- Authorizations, sessions, users, profiles, members, roles, collectibles,
  balances, contacts, messages, receipts and audit rows are never changed.
  Channel deletions in native flows do not physically erase logs or references.
  A new replay can have the same aggregate counts but different underlying
  identities; this is not an execution manifest or a safety stamp.

## Verification and guarded next stage

The separate branch CI creates minimal synthetic PostgreSQL tables, exercises
current checks and alias drift inside its ephemeral service, and stops. It
does not prove the production schema or authorize any deployment. The native
history rehearsal from the earlier task demonstrates the native service on
synthetic identities, not a global administrative command.

For a future writer implement a non-public, capability-scoped operator
command with independent review and an idempotent audit receipt. Build a
private, immutable per-peer manifest outside this aggregate report. Require
the observed owner/scope in storage and lock, native creator authority for
channel operations, an explicit privileged service path for both private
mailboxes, stop on remaining gift/dependency/reference risks, and recheck the
manifest in the transaction. No user-session impersonation, raw SQL cascading,
reset of PTS/allocators, or new public endpoint is implied. Rehearse guarded
mutation on an isolated restore with native update dispatch, Redis and real
client reconnection; verify the two retained identities, genesis, member and
role state, both private mailboxes and all protected app data. Only a later
approved plan could enable execution.
