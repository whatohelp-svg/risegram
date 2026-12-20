# Incumbent number reservation on the existing SQLite connection

This branch is **unarmed**. It preserves the source-only V2 verifier by default.
Only after explicit approval of the original SQLite reservation, review a
separate one-line change to enable the V3 apply path. Never promote the held
Railway change or alter runtime variables. This branch neither touches
PostgreSQL nor activates the fresh generation.

V3 runs once per process on the first eligible normal completed connection
before its ordinary close. No automatic fallback/retry inside that process.
Ensure the rollout targets a single incumbent deployment; a process restart
would re-arm a literal armed build. Do not leave that build as steady state.

Inside a bounded immediate transaction, V3 checks the original file and schema,
the eight incumbent tables for overlap, and literal canonical SQL for already
installed guards. It creates all sixteen triggers and the registry together or
rolls back. Success requires a second read-only snapshot on the same closing
handle and gives `applied_exact` or `already_exact`. Logs include only the block
index and categorical status. After confirmed success return to the reviewed
verify-only source without reverting the database. Keep fresh issuance off
until independently re-verifying the original SQLite and separately applying
and proving the native PostgreSQL seal.

No marker, busy, mismatch, overlap, deadline, schema, unavailable, or
verify_required: leave PostgreSQL and fresh issuance untouched; recover only by
independent read-only verification, not another apply. Stop at the last
verified state.
