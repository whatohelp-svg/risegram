# Disposable PG18 sealed history rehearsal

Runs only on its exact branch with sample data, a localhost-only test DSN and
a freshly migrated PostgreSQL 18 service. It overlays Go test files on pinned
`iamxvbaba/gramsrv@18511c2227b3cf4f4006ea3fc63ac10910f55530`.
No runtime files, server endpoint, admin token, credentials to any real service,
operator login instructions, production identifiers or real messages are included.

The earlier native test repeats the bulk, retained identities, visible creation
markers, roles, authorization, protected ordinary gift, balance and audit
assertions on PG18. The additional test uses explicitly capped test-created
scopes (two retained entities and one private pair). It rejects tampering,
both re-sealed wrong scope and stale snapshot, then tests ID/date boundaries,
scope fingerprints, retained aliases and membership, surviving newer
mailboxes/read state, contiguous update cursor, serialized receipts, resume
after a known step and idempotent replay. A committed operation missing its
checkpoint is ambiguous: the test asserts the next attempt stops. CI runs the
aggregate-only impact SQL against this same database after native migrations;
validates the exact synthetic alias shape and never reveals its data.

Two concrete limits are deliberately not disguised: native history deletion
does not expose a single production-wide lock/CAS on the same transaction as
these scope snapshots, and a private `MaxDate` cannot distinguish rows arriving
later with older or same-second timestamps. The fixture tests a re-approved
snapshot with known later arrivals plus denial when an observed snapshot changes;
it does not prove defense against an arrival in the check/write gap. Native
large-channel clears remain page-bounded; no worker should infer success from
an RPC status without verification. A real protected operation needs separately
reviewed locks/barriers or exact row fences, complete dependency inventory,
private receipt/authentication policy, client offline convergence testing and
fresh production authorization. Do not reuse this test as an execution script.
