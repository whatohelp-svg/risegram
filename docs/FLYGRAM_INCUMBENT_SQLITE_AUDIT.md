# One-off original SQLite count audit, not reservation

Preferred: use an already authorized Railway SSH CLI session explicitly
targeting the exact incumbent deployment instance on the original /data
volume. Railway documents single-command exec in the running service, no
bot restart: https://docs.railway.com/cli/ssh#run-a-single-command .
Stream the reviewed fresh_number_audit.py script over SSH stdin to
`python3 - --blocks '<approved ordered JSON candidate array>'`; do not copy
the database, dump the environment, or use railway run (local settings only).
No SSH was used in this task and the connected Railway API has no exec tool.

The existing owner console has no arbitrary SQL or file access. Fallback
requires separate explicit approval of a one-off deployment of this exact
reviewed source on the incumbent bot, with the same DB_PATH, old ledger,
volume, token and singular poller. Set FLYGRAM_NUMBER_AUDIT_ENABLED=1 and
FLYGRAM_NUMBER_AUDIT_BLOCKS to the preapproved ordered candidates for that
deployment. The already established private owner session can use POST
/admin/console with the existing X-RiseGram-Admin header and only
{"mode":"numberSealAudit"} (no caller-supplied candidates). Disable/revert
temporary source/config after the one audit; do not provision another
poller or alter webhook/queue/ledger. Default off; no new HTTP route.
No local download/export of sensitive rows is permitted.

Audit uses explicit configured regular /data file, URI mode=ro,
query_only, an existing WAL snapshot where applicable and bounded count
queries. Output has ordinal + per-table overlap counts only; no ID,
username, phone, candidate bounds or secret. Errors are generic. A zero
audit is point-in-time evidence only: it has no seal, grants no inventory
or cutover authority, and must be rechecked under each write lock before
reserving the exact candidate.
