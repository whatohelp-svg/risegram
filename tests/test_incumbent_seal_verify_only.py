import ast
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import AsyncMock,Mock,patch
import incumbent_number_seal as reader
from fresh_number_fence import FENCE,NumberBlock,install_sqlite

G="a"*32
B=NumberBlock(G,"79869990000","79869999999")

def schema(c):
    t=ast.parse(Path("database.py").read_text())
    n=next(x for x in t.body if isinstance(x,ast.Assign) and getattr(x.targets[0],"id",None)=="SCHEMA")
    for sql in ast.literal_eval(n.value):
        c.execute(sql)
    c.commit()

class ReadOnlyState(unittest.TestCase):
    def test_absent_exact_and_bad_catalog_using_same_live_wal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=root/"old.db"
            with sqlite3.connect(p) as old:
                schema(old)
                old.execute("PRAGMA journal_mode=WAL")
                old.execute("PRAGMA wal_autocheckpoint=0")
                args=dict(expected=str(p),root=root,generation=G)
                old.execute("INSERT INTO users(name,phone_digits) VALUES(?,?)",("PrivateFixture",B.low))
                old.commit()
                missing=reader.verify(str(p),**args)
                self.assertEqual(missing["status"],"missing")
                self.assertEqual(missing["overlap_counts"][0],1)
                self.assertNotIn(B.low,str(missing))
                self.assertNotIn("PrivateFixture",str(missing))
                old.execute("DELETE FROM users")
                old.commit()
                install_sqlite(old,B)
                before=p.read_bytes()
                self.assertEqual(reader.verify(str(p),**args)["status"],"exact")
                self.assertEqual(p.read_bytes(),before)
                args["generation"]="b"*32
                self.assertEqual(reader.verify(str(p),**args)["status"],"mismatch")
                args["generation"]=G
                old.execute(f"DROP TRIGGER {FENCE}_users_ins")
                old.commit()
                self.assertEqual(reader.verify(str(p),**args)["status"],"mismatch")

    def test_default_mismatched_path_or_unsanitized_result_refused(self):
        with self.assertRaises(ValueError):reader.verify("/data/not-incumbent.db")
        with self.assertRaises(ValueError):reader._sanitize(b'{"block_index":999,"status":"exact","generation":"bad"}')

class Boot(unittest.IsolatedAsyncioTestCase):
    async def test_path_mismatch_does_not_launch(self):
        logger=Mock()
        with patch.object(reader.asyncio,"create_subprocess_exec",new=AsyncMock()) as start:
            await reader.run_once("/data/wrong.db",logger)
        start.assert_not_awaited()
        logger.info.assert_called_once_with("%s unavailable",reader.MARKER)

    def test_no_apply_or_existing_bot_order_change(self):
        source=Path("incumbent_number_seal.py").read_text()
        self.assertNotIn("install_sqlite",source)
        self.assertNotIn('mode=rw',source)
        boot=Path("bot.py").read_text()
        self.assertEqual(boot.count("await dp.start_polling("),1)
        self.assertIn("await dp.start_polling(bot, ledger_ready=ready, allowed_updates=dp.resolve_used_update_types())",boot)
