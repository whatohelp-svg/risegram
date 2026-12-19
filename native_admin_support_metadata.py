"""QA read-only support ticket metadata; no text, identity, notes or actions."""
from datetime import datetime
import sqlite3

_LIMIT = 20

_OPEN = """SELECT t.id,t.created_at,
  COALESCE(m.priority=1,0) AS priority, COALESCE(m.assigned_to>0,0) AS assigned
  FROM support_tickets t LEFT JOIN support_console_meta m ON m.ticket_id=t.id
  WHERE t.status='open' AND t.id>0"""

_PAGE = _OPEN + " AND (? IS NULL OR t.id<?) ORDER BY t.id DESC LIMIT 21"
_DETAIL = _OPEN + " AND t.id=?"

AUDIT_SCHEMA = """
CREATE TABLE flygram_native_support_metadata_audit (
  id INTEGER PRIMARY KEY,
  native_user_id INTEGER NOT NULL,
  ticket_id INTEGER NOT NULL,
  accessed_at TEXT NOT NULL
)
"""


def schema_ready(conn):
    try:
        conn.execute("EXPLAIN " + _PAGE, (None, None)).fetchone()
        conn.execute("SELECT native_user_id,ticket_id,accessed_at FROM flygram_native_support_metadata_audit LIMIT 0")
    except sqlite3.DatabaseError:
        return False
    return True


def _metadata(row):
    value = row["created_at"]
    try:
        stamp = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        if stamp.strftime("%Y-%m-%d %H:%M:%S") != value:
            raise ValueError("non-canonical stored date")
        created = stamp.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, TypeError):
        created = None
    return {"ticket_id":str(row["id"]), "status":"open", "priority":bool(row["priority"]),
            "assigned":bool(row["assigned"]), "created_at":created}


def open_page(conn, before_id):
    records = conn.execute(_PAGE, (before_id, before_id)).fetchall()
    items = [_metadata(row) for row in records[:_LIMIT]]
    return {"version":1, "view":"support_open_tickets", "items":items,
            "next_cursor":items[-1]["ticket_id"] if len(records)>_LIMIT else None}


def open_detail(conn, ticket_id):
    row = conn.execute(_DETAIL, (ticket_id,)).fetchone()
    if row is None:
        return None
    return {"version":1, "view":"support_ticket_metadata", "ticket":_metadata(row)}
