# Verify-only recovery; never retry a reservation

The live armed startup log is an **unknown**, not proof of rollback or success.
This branch replaces the armed child module with a read-only implementation.
The original process/poller, allocator skip shim, route, token/queue, old
ledger and held Railway settings remain unchanged. The exact build-time
generation from the approved candidate is reused privately. The caller may
not override generation, bin, or path from command args. No setting changes.

Prefer authorized Railway SSH/exec into the exact incumbent original
running service, no restart. The existing armed module's explicit
`sqlite --mode verify` operation is read-only when used with the exact
original approved generation; for complete sanitized diagnosis one can
stream the reviewed verify-only module as code (the two import dependencies
are already in the armed image). The incumbent owner web console currently
has no SQL/file/number-seal mode. A Railway connector with no exec transport
cannot serve as that channel. If neither approved SSH nor a running console
is available, explicitly approve **one more short source-only redeploy** of
this exact verify-only SHA on the same volume, with guaranteed no promotion
of held settings (otherwise stop). This audit itself neither restarts
nor contacts a bot; no action was taken here.

The child result is exactly bin index 999, status and ordered counts for
eight fixed original tables. No generation, path, user names, phone
values, raw SQL errors, payloads, or deployment secrets are emitted.
Identity mismatch, corrupt table, timeout, or missing WAL support returns
generic unavailable. Status exact requires all guards+catalog digest+
matching planned marker and zero overlap in a single readonly WAL
snapshot. Missing means neither marker nor its triggers exist; partial
or wrong marker/catalog reports mismatch. Only exact is evidence to
consider the later separately approved paired PostgreSQL seal; any
other status requires investigation, never rerun the armed startup.

The earlier generic message `unavailable; verify before retry` is emitted
inside the armed `run_once` path, not by its outer import failure guard
(which logs unavailable alone). The app's explicit configured path
check likely passed before that message; the child invocation can still
fail on path/inode/WAL schema or masked Python error. The 350 ms SQLite
writer lock could collide with the same boot's second db.init_db(),
or an actual overlap appeared between the prior aggregate read and
the transaction. The 2.5s SQL / 4s subprocess budget can expire after
commit but before digest verification or output. Missing child packaging
is less consistent with the specific parent log since imports succeeded;
only inspect non-secret manifest/build evidence, never dump a credential
or assume a failure side. PG untouched in this task.
