import ast
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from incumbent_number_seal import block,sqlite_seal,INDEX,ARMED_STARTUP_GENERATION
from test_fresh_number_fence import sqlite_schema

GEN="a"*32
class PlanTests(unittest.TestCase):
    def test_disabled_source_armed_fixture_only_exact_index(self):
        self.assertIsNone(ARMED_STARTUP_GENERATION)
        b=block(GEN)
        self.assertEqual(INDEX,999)
        self.assertEqual(int(b.high)-int(b.low),9999)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"incumbent-fixture.db"
            with sqlite3.connect(p) as db:
                sqlite_schema(db)
                args={"expected":str(p),"root":Path(tmp)}
                self.assertTrue(sqlite_seal(str(p),GEN,"apply",**args))
                self.assertTrue(sqlite_seal(str(p),GEN,"verify",**args))
                with self.assertRaises(ValueError):sqlite_seal(str(p),GEN,"remove",**args)
                self.assertTrue(sqlite_seal(str(p),GEN,"remove",unissued=True,**args))

    def test_allocator_skips_reserved_and_ordinary_start_unchanged(self):
        b=block(GEN)
        t=ast.parse(Path("database.py").read_text())
        f=next(n for n in t.body if isinstance(n,ast.FunctionDef) and n.name=="_new_phone")
        values=iter([int(b.low[4:]),1])
        ns={"secrets":SimpleNamespace(randbelow=lambda _:next(values))}
        exec(compile(ast.Module(body=[f],type_ignores=[]),"database.py","exec"),ns)
        n=ns["_new_phone"](set(),(b.low,b.high))
        self.assertFalse(b.low<=n<=b.high)
        s=Path("bot.py").read_text()
        self.assertEqual(s.count("await dp.start_polling("),1)
        self.assertIn("await dp.start_polling(bot, ledger_ready=ready, allowed_updates=dp.resolve_used_update_types())",s)
