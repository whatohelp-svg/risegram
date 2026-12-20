import ast
import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path
import unittest
from fresh_number_audit import audit,plan
from unittest.mock import patch

BLOCKS=json.dumps([["79869997000","79869997009"],["79869998000","79869998009"]])

def schema(c):
    t=ast.parse(Path("database.py").read_text())
    node=next(n for n in t.body if isinstance(n,ast.Assign) and getattr(n.targets[0],"id",None)=="SCHEMA")
    for sql in ast.literal_eval(node.value):
        c.execute(sql)
    c.commit()

class AuditTests(unittest.TestCase):
    def test_exact_readonly_file_and_live_wal_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=root/"original.db"
            with sqlite3.connect(p) as writer:
                schema(writer)
                writer.execute("PRAGMA journal_mode=WAL")
                writer.execute("PRAGMA wal_autocheckpoint=0")
                writer.execute("INSERT INTO users(name,phone) VALUES(?,?)",("SyntheticPrivateName","+7 (986) 999-70-00"))
                writer.execute("INSERT INTO legacy_numbers(phone_digits) VALUES(?)",("79869998001",))
                writer.execute("INSERT INTO reservations(kind,value,tg_id) VALUES('username',?,1)",("79869998002",))
                writer.commit()
                before=hashlib.sha256(p.read_bytes()).digest()
                a=audit(str(p),BLOCKS,root=root)
                self.assertEqual(a["mode"],"audit_only")
                self.assertEqual(a["candidates"][0]["overlap_row_counts"]["users"],1)
                self.assertEqual(a["candidates"][1]["overlap_row_counts"]["legacy_numbers"],1)
                self.assertEqual(a["candidates"][1]["overlap_row_counts"]["reservations"],0)
                self.assertEqual(before,hashlib.sha256(p.read_bytes()).digest())
                self.assertNotIn("SyntheticPrivateName",json.dumps(a))
                self.assertNotIn("79869997000",json.dumps(a))
                self.assertEqual(writer.execute("SELECT count(*) FROM sqlite_master WHERE name LIKE 'flygram_reserved_%'").fetchone(),(0,))
                symlink=root/"link.db"
                symlink.symlink_to(p)
                with self.assertRaises(ValueError):audit(str(symlink),BLOCKS,root=root)

    def test_invalid_plan_and_missing_schema_fail_closed(self):
        with self.assertRaises(ValueError):plan('[["79869997000","79869998000"]]')
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"partial.db"
            with sqlite3.connect(p) as c:c.execute("CREATE TABLE wrong(x)")
            with self.assertRaises(ValueError):audit(str(p),BLOCKS,root=Path(tmp))

class ConsoleFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_shot_and_no_cache(self):
        from aiohttp import web
        from fresh_number_audit_web import run_one
        with patch("fresh_number_audit_web.audit",return_value={"mode":"audit_only","candidates":[]}):
            first=await run_one("never-open-test",BLOCKS)
            self.assertEqual(first.headers["Cache-Control"],"no-store")
            with self.assertRaises(web.HTTPConflict):
                await run_one("never-open-test",BLOCKS)

    def test_owner_gate_before_only_audit_import(self):
        x=Path("web_admin.py").read_text()
        mode=x.index('if mode == "numberSealAudit":')
        end=x.index('if mode == "logout":',mode)
        snippet=x[mode:end]
        self.assertTrue(snippet.index("if not owner")<snippet.index("from fresh_number_audit_web import run_one"))
        self.assertIn('set(data) != {"mode"}',snippet)
