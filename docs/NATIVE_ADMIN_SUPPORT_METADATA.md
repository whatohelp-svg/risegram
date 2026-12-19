# Isolated QA: authoritative support ticket metadata

The per-owner QA status `can_read_support_ticket_metadata` is independent
of both summary capabilities. Use the same exact trusted native bot and
session, with persisted owner attestation. Denied/unavailable is not empty.
Endpoints are inside the typed reserved bot RPC; all writes to the source
ticket, user, and support staff tables remain unavailable.

| Method | Body | `result` |
|---|---|---|
| `flygram.admin.support.v1.open` | `{}` or `{"before_id":"15"}` | `{version:1,view:"support_open_tickets",items:[...],next_cursor:"15"}` |
| `flygram.admin.support.v1.detail` | `{"ticket_id":"1"}` | `{version:1,view:"support_ticket_metadata",ticket:{...}}` |

Both use the `{ok:true,result:...}` success envelope; a malformed,
unauthorized, stale/non-open or inaccessible request fails generically.
The list is a read-only page of up to 20 currently open tickets, in
descending ID order. The cursor is exclusive, canonical decimal text or
null. A ticket includes exactly `ticket_id` (positive int64 as decimal
string), `status` ("open"), `priority` and `assigned` (booleans), and
`created_at` (UTC ISO timestamp, null if the authoritative timestamp is
invalid). Neither SQL projection reads message/note text or requester IDs,
and only an assigned/not-assigned boolean leaves the database.

Successful detail has a dedicated, durable minimal audit event (authenticated
native actor, exact ticket ID, UTC access time). It is written atomically
with the metadata selection under the same attestation snapshot. If the
audit fails, no detail is returned. No list/failed detail audit row is
created. No message is sent, ticket is changed or closed, or live table
introduced. No contact identity, messages, private notes, staff IDs,
archived detail, assignments or reply actions are supported by these methods.
Those require separate audited privileges, purpose-built safe rendering,
and true isolated server+Android verification before use.
