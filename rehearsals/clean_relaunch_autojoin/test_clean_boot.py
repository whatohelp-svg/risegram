"""Run only against a source checkout. No API/database imports, network, or writes."""
from ast import parse, Module
from contextlib import asynccontextmanager
from pathlib import Path
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


class CleanBootTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.executed = []
        self.native_attempts = []
        syntax = parse((ROOT / "native_autojoin.py").read_text())
        names = {"setup","clean_boot","add"}
        subset = [n for n in syntax.body if getattr(n, "name", None) in names]
        async def execute(sql, args=()):
            self.executed.append((sql, args))
        @asynccontextmanager
        async def transaction():
            yield SimpleNamespace(execute=execute)
        def native_call():
            self.native_attempts.append(True)
            raise AssertionError("blocked clean boot tried a native lookup")
        self.namespace = {
            "os": os,
            "economy": SimpleNamespace(transaction=transaction),
            "native": SimpleNamespace(native_session=native_call),
            "owner": lambda actor: None,
            "DEFAULTS": {"group": (3, True), "rise_gram": (6, False)},
        }
        exec(compile(Module(body=subset,type_ignores=[]),"native_autojoin.py","exec"),self.namespace)

    async def test_clean_creates_empty_config_but_never_seeds_legacy_ids(self):
        with patch.dict(os.environ,{"RISEGRAM_LEDGER_DSN":"synthetic","FLYGRAM_CLEAN_RELAUNCH_BOOT":"1"},clear=True):
            await self.namespace["setup"]()
        self.assertEqual(len(self.executed),1)
        self.assertIn("CREATE TABLE IF NOT EXISTS",self.executed[0][0])

    async def test_old_behavior_unchanged_when_flag_absent(self):
        with patch.dict(os.environ,{"RISEGRAM_LEDGER_DSN":"synthetic"},clear=True):
            await self.namespace["setup"]()
        self.assertEqual(len(self.executed),2)
        self.assertIn("INSERT INTO risegram_signup_channels",self.executed[1][0])
        self.assertEqual(self.executed[1][1],("group",3,True,"rise_gram",6,False))

    async def test_clean_stops_add_before_alias_or_native_resolution(self):
        with patch.dict(os.environ,{"FLYGRAM_CLEAN_RELAUNCH_BOOT":"1"},clear=True):
            with self.assertRaisesRegex(ValueError,"отключено"):
                await self.namespace["add"](1,"@chat")
        self.assertEqual(self.native_attempts,[])

    def test_native_stop_precedes_config_lookup_and_legacy_fallback(self):
        source=(ROOT/"server/patches/signup-channels.patch").read_text()
        main = source.split("+\t\tSignupChannels: func(ctx context.Context) ([]rpc.SignupChannel, error) {",1)[1]
        guard = 'if os.Getenv("FLYGRAM_CLEAN_RELAUNCH_BOOT") == "1" {'
        self.assertLess(main.index(guard),main.index("pool.Query(ctx"))
        self.assertIn("return nil, nil",main[main.index(guard):main.index("pool.Query(ctx")])
        self.assertGreater(main.index('pgErr.Code == "42P01"'),main.index("pool.Query(ctx"))
