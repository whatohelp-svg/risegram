import sqlite3
import unittest

from native_admin_support_metadata import AUDIT_SCHEMA, open_detail, open_page, schema_ready


class SupportMetadataTests(unittest.TestCase):
    def test_projection_cannot_read_private_columns(self):
        db = self.enterContext(__import__("contextlib").closing(sqlite3.connect(":memory:")))
        db.row_factory = sqlite3.Row
        db.executescript("""
          CREATE TABLE support_tickets(id INTEGER PRIMARY KEY,status TEXT,created_at TEXT,tg_id INTEGER,message TEXT);
          CREATE TABLE support_console_meta(ticket_id INTEGER PRIMARY KEY,priority INTEGER,assigned_to INTEGER,note TEXT);
          INSERT INTO support_tickets VALUES(1,'open','2026-12-19 07:00:00',99,'PRIVATE'),
            (2,'answered','2026-12-19 08:00:00',99,'PRIVATE'),(3,'open','not a timestamp',99,'PRIVATE');
          INSERT INTO support_console_meta VALUES(1,1,88,'PRIVATE NOTE');
        """)
        self.assertFalse(schema_ready(db))
        db.executescript(AUDIT_SCHEMA)
        self.assertTrue(schema_ready(db))
        readable = {
            ("support_tickets",col) for col in ("id","status","created_at")
        } | {("support_console_meta",col) for col in ("ticket_id","priority","assigned_to")}
        db.set_authorizer(lambda op, table, col, *_: sqlite3.SQLITE_DENY
                          if op == sqlite3.SQLITE_READ and (table, col) not in readable
                          else sqlite3.SQLITE_OK)
        self.assertEqual(open_page(db, None), {"version":1,"view":"support_open_tickets",
            "items":[{"ticket_id":"3","status":"open","priority":False,"assigned":False,"created_at":None},
                     {"ticket_id":"1","status":"open","priority":True,"assigned":True,"created_at":"2026-12-19T07:00:00Z"}],
            "next_cursor":None})
        self.assertIsNone(open_detail(db, 2))
        self.assertEqual(open_detail(db, 1)["ticket"]["ticket_id"], "1")
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("SELECT message FROM support_tickets").fetchone()
