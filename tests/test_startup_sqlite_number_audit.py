import ast
import asyncio
from pathlib import Path
import json
import logging
import os
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock,Mock,patch

import startup_sqlite_number_audit as subject

def exact_schema(c):
    t=ast.parse(Path("database.py").read_text())
    a=next(n for n in t.body if isinstance(n,ast.Assign) and getattr(n.targets[0],"id",None)=="SCHEMA")
    for sql in ast.literal_eval(a.value):
        c.execute(sql)
    c.commit()

class ReadOnlyTests(unittest.TestCase):
    def test_all_eight_indices_from_current_wal_without_result_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=root/"original.db"
            with sqlite3.connect(p) as writer:
                exact_schema(writer)
                writer.execute("PRAGMA journal_mode=WAL")
                writer.execute("PRAGMA wal_autocheckpoint=0")
                writer.execute("INSERT INTO users(name,phone) VALUES(?,?)",("SyntheticPrivateName","+7 (986) 999-00-00"))
                writer.execute("INSERT INTO legacy_numbers(phone_digits) VALUES(?)",("79869980001",))
                writer.commit()
                before=p.read_bytes()
                result=subject.audit(str(p),expected=str(p),root=root)
                self.assertEqual([e["block_index"] for e in result["candidates"]],list(range(999,991,-1)))
                self.assertEqual(result["candidates"][0]["overlap_row_counts"]["users"],1)
                self.assertEqual(result["candidates"][1]["overlap_row_counts"]["legacy_numbers"],1)
                self.assertEqual(subject._validate_result(json.dumps(result)),result)
                self.assertEqual(p.read_bytes(),before)
                self.assertNotIn("SyntheticPrivateName",json.dumps(result))
                self.assertNotIn("79869980001",json.dumps(result))
                self.assertFalse(writer.execute("SELECT name FROM sqlite_master WHERE name LIKE 'flygram_reserved_%'").fetchall())
                with self.assertRaises(ValueError):subject.audit(str(p))
                writer.execute("ALTER TABLE legacy_numbers RENAME TO absent")
                writer.commit()
                with self.assertRaises(ValueError):subject.audit(str(p),expected=str(p),root=root)

class StartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_identity_mismatch_skips_without_launching_or_logging_path(self):
        logger=Mock()
        with patch.object(subject.asyncio,"create_subprocess_exec",new=AsyncMock()) as sub:
            await subject.run_once("/data/not-original.db",logger)
            sub.assert_not_awaited()
        logger.info.assert_called_once_with("FLYGRAM_SQLITE_AUDIT_V1 skipped")

    async def test_timeout_kills_only_audit_and_is_not_fatal(self):
        logger=Mock()
        proc=SimpleNamespace(returncode=None,communicate=AsyncMock(side_effect=TimeoutError),
                             kill=Mock(),wait=AsyncMock())
        with patch.dict(os.environ,{"DB_PATH":subject.EXPECTED_DB}), patch.object(
             subject.asyncio,"create_subprocess_exec",new=AsyncMock(return_value=proc)):
            await subject.run_once(subject.EXPECTED_DB,logger)
        proc.kill.assert_called_once()
        logger.info.assert_called_once_with("FLYGRAM_SQLITE_AUDIT_V1 unavailable")

    def test_existing_single_poller_call_unchanged(self):
        text=Path("bot.py").read_text()
        ast.parse(text)
        self.assertEqual(text.count("await dp.start_polling("),1)
        self.assertIn("await dp.start_polling(bot, ledger_ready=ready, allowed_updates=dp.resolve_used_update_types())",text)
        self.assertIn("sqlite_audit_task = asyncio.create_task",text)
        self.assertIn("await bot.delete_webhook(drop_pending_updates=False)",text)
