# One-off source-bound audit; no configuration edits

This short additive source patch is for the exact incumbent a96 deployment,
never the pending clean-cutover configuration. Requires explicit approval
before redeploying: exact incumbent instance/service and original volume
verified independently; held variable/config patches left unmerged and
unchanged; existing single poller/source/ledger/route preserved. Restoring
the original a96 source afterwards must likewise avoid promoting held
configuration. Needing a start/redeploy does not grant that authority.

The background startup child is started directly alongside the existing
boot, never awaited before the poller. It refuses any app or raw deployment
DB_PATH other than the incumbent documented exact literal /data/risegram.db
(no default path, symlink, alternative copy, or path values printed).
It requires normal SQLite schema names/typed columns and verifies the
opened main path + inode; live committed WAL view only. The live Railway
runtime path and original volume are not yet independently confirmed here.
A mismatch safely skips with no query or reservation.

The eight approved-for-review candidate indices 999..992 are source-bound;
only those complete 10,000-slot bins are derived internally. Log marker
FLYGRAM_SQLITE_AUDIT_V1 contains ordinal + per-table overlap row counts,
without candidate bounds, input values, usernames, phones, secrets or rows.
Errors are generic. Child timeout is bounded; a child failure cannot block
the existing API/poller. One audit per startup only. No new route, Telegram
API call, configuration, random allocation, SQL migration, reservation,
or cutover. Even all-zero counts must be rechecked under dual write locks
when separately approved to reserve. Synthetic CI alone does not verify
live state.
