import json
import sqlite3
import unittest

from native_admin_queue_summary import moderation_summary, support_summary


class QueueSummaryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE support_tickets (id INTEGER PRIMARY KEY, status TEXT, tg_id INTEGER, message TEXT);
            CREATE TABLE support_console_meta (ticket_id INTEGER PRIMARY KEY, priority INTEGER, assigned_to INTEGER);
            CREATE TABLE scam_requests (id INTEGER PRIMARY KEY, status TEXT, label TEXT, target TEXT, reason TEXT);
        """)

    def protect(self):
        allowed = {
            ("support_tickets", "id"), ("support_tickets", "status"),
            ("support_console_meta", "ticket_id"), ("support_console_meta", "priority"),
            ("scam_requests", "status"), ("scam_requests", "label"),
        }
        self.db.execute("PRAGMA query_only=ON")
        self.db.set_authorizer(lambda op, table, column, *_: (
            sqlite3.SQLITE_DENY if op == sqlite3.SQLITE_READ and (table, column) not in allowed else sqlite3.SQLITE_OK
        ))

    def test_empty_and_strict_column_allowlist(self):
        self.protect()
        self.assertEqual(support_summary(self.db), {
            "version": 1, "view": "support_summary", "open": 0, "priority_open": 0, "answered": 0, "closed": 0,
        })
        self.assertEqual(moderation_summary(self.db), {
            "version": 1, "view": "moderation_summary", "pending_total": 0, "pending_scam": 0, "pending_fake": 0,
        })
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("SELECT message FROM support_tickets").fetchall()

    def test_only_approved_aggregate_fields(self):
        self.db.executescript("""
            INSERT INTO support_tickets VALUES
                (1,'open',101,'PRIVATE ONE'), (2,'open',102,'PRIVATE TWO'),
                (3,'answered',103,'PRIVATE THREE'), (4,'closed',104,'PRIVATE FOUR'),
                (5,'draft',105,'PRIVATE DRAFT');
            INSERT INTO support_console_meta VALUES (1,1,301), (3,1,302), (99,1,303);
            INSERT INTO scam_requests VALUES
                (1,'pending','SCAM','PRIVATE TARGET','PRIVATE REASON'),
                (2,'pending','FAKE','PRIVATE TARGET','PRIVATE REASON'),
                (3,'approved','SCAM','PRIVATE TARGET','PRIVATE REASON'),
                (4,'unpaid','FAKE','PRIVATE TARGET','PRIVATE REASON'),
                (5,'pending','OTHER','PRIVATE TARGET','PRIVATE REASON');
        """)
        self.protect()
        support = support_summary(self.db)
        moderation = moderation_summary(self.db)
        self.assertEqual(support, {
            "version": 1, "view": "support_summary", "open": 2, "priority_open": 1, "answered": 1, "closed": 1,
        })
        self.assertEqual(moderation, {
            "version": 1, "view": "moderation_summary", "pending_total": 3, "pending_scam": 1, "pending_fake": 1,
        })
        self.assertNotIn("PRIVATE", json.dumps([support, moderation]))

    def test_missing_authoritative_schema_is_not_an_empty_queue(self):
        self.db.execute("DROP TABLE support_console_meta")
        with self.assertRaises(sqlite3.OperationalError):
            support_summary(self.db)


if __name__ == "__main__":
    unittest.main()
