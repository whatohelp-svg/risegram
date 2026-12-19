"""Read-only aggregate projections for a future owner-authenticated native bridge.

The caller must authorize the exact native actor/session before using this
module with the authoritative bot SQLite connection. No HTTP/RPC wiring, role
grant, database open, schema mutation, ticket/case details or writes are here.
"""
import sqlite3


_SUPPORT = """
SELECT
    COUNT(CASE WHEN t.status = 'open' THEN 1 END),
    COUNT(CASE WHEN t.status = 'open' AND m.priority = 1 THEN 1 END),
    COUNT(CASE WHEN t.status = 'answered' THEN 1 END),
    COUNT(CASE WHEN t.status = 'closed' THEN 1 END)
FROM support_tickets AS t
LEFT JOIN support_console_meta AS m ON m.ticket_id = t.id
"""

_MODERATION = """
SELECT
    COUNT(*),
    COUNT(CASE WHEN label = 'SCAM' THEN 1 END),
    COUNT(CASE WHEN label = 'FAKE' THEN 1 END)
FROM scam_requests
WHERE status = 'pending'
"""


def support_summary(conn: sqlite3.Connection) -> dict[str, int | str]:
    open_count, priority_open, answered, closed = conn.execute(_SUPPORT).fetchone()
    return {
        "version": 1,
        "view": "support_summary",
        "open": open_count,
        "priority_open": priority_open,
        "answered": answered,
        "closed": closed,
    }


def moderation_summary(conn: sqlite3.Connection) -> dict[str, int | str]:
    pending, scam, fake = conn.execute(_MODERATION).fetchone()
    return {
        "version": 1,
        "view": "moderation_summary",
        "pending_total": pending,
        "pending_scam": scam,
        "pending_fake": fake,
    }


def summary_schema_ready(conn: sqlite3.Connection, view: str) -> bool:
    """Compile the exact projection without scanning data in status."""
    sql = {"support_summary": _SUPPORT, "moderation_summary": _MODERATION}.get(view)
    if sql is None:
        return False
    try:
        conn.execute("EXPLAIN " + sql).fetchone()
    except sqlite3.DatabaseError:
        return False
    return True
