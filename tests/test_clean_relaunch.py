import ast
import asyncio
import os
import pathlib
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

from clean_relaunch import validate_clean_boot


ROOT = pathlib.Path(__file__).resolve().parent.parent
FRESH = "/data/flygram_fresh.db"
SYNTHETIC = "postgresql://fixture@127.0.0.1/flygram_fresh"


def function(path, name, scope):
    module = ast.parse((ROOT / path).read_text())
    fn, = [node for node in ast.walk(module) if isinstance(node, ast.AsyncFunctionDef) and node.name == name]
    exec(compile(ast.Module(body=[fn], type_ignores=[]), path, "exec"), scope)
    return scope[name], fn


class CleanRelaunchTest(unittest.IsolatedAsyncioTestCase):
    def test_clean_boot_rejects_old_sqlite_wrong_ledger_and_restore_combination(self):
        for path, dsn, restore in (
            ("/data/risegram.db", SYNTHETIC, "0"),
            (FRESH, "postgresql://fixture@127.0.0.1/risegram_live", "0"),
            (FRESH, SYNTHETIC, "1"),
            (FRESH, "missing explicit dbname", "0"),
        ):
            with self.subTest(path=path, restore=restore):
                with patch.dict(os.environ, {"RISEGRAM_LEDGER_DSN": dsn, "RISEGRAM_NEON_RESTORE_ON_START": restore}):
                    with self.assertRaises(RuntimeError):
                        validate_clean_boot(True, path)
        with patch.dict(os.environ, {"RISEGRAM_LEDGER_DSN": SYNTHETIC, "RISEGRAM_NEON_RESTORE_ON_START": "0"}):
            validate_clean_boot(True, FRESH)
        validate_clean_boot(False, "/ignored-by-default")

    async def test_clean_wrapper_schedules_nothing_historical(self):
        async def unexpected_task():
            self.fail("unexpected task")
        fake_bot = types.SimpleNamespace(main=AsyncMock())
        fake_config = types.SimpleNamespace(CLEAN_RELAUNCH_BOOT=True, DB_PATH=FRESH)
        def unexpected_schedule(coroutine, **kwargs):
            coroutine.close()
            self.fail(f"legacy startup task was scheduled: {kwargs}")
        fn, _ = function("run.py", "run_with_backup", {
            "asyncio": types.SimpleNamespace(create_task=unexpected_schedule),
            "bot": fake_bot,
        })
        legacy = types.SimpleNamespace(report_inventory_async=unexpected_task, run_async=unexpected_task)
        with patch.dict(sys.modules, {"config": fake_config, "safe_db_backup_once": legacy}):
            with patch.dict(os.environ, {"RISEGRAM_LEDGER_DSN": SYNTHETIC, "RISEGRAM_NEON_RESTORE_ON_START": "0", "RISEGRAM_BACKUP_ON_START": "1"}):
                await fn()
        fake_bot.main.assert_awaited_once()

    async def test_clean_native_services_publish_only_role_catalog_after_readiness(self):
        prepare = AsyncMock()
        fake_config = types.SimpleNamespace(CLEAN_RELAUNCH_BOOT=True)
        def unexpected_schedule(coroutine, **kwargs):
            coroutine.close()
            self.fail("clean startup launched a historical writer")
        fn, _ = function("bot.py", "run_native_services", {
            "asyncio": types.SimpleNamespace(create_task=unexpected_schedule),
            "prepare_ledger": prepare,
            "config": fake_config,
        })
        ready = asyncio.Event()
        publish = AsyncMock()
        with patch.dict("sys.modules", {"role_marks": types.SimpleNamespace(bootstrap=publish)}):
            await fn(object(), ready)
        publish.assert_awaited_once()
        prepare.assert_awaited_once()
        self.assertTrue(ready.is_set())

    def test_existing_bot_token_polling_is_only_in_normal_branch(self):
        _, main = function("bot.py", "main", {})
        guarded, = [n for n in ast.walk(main) if isinstance(n, ast.If)
                    and ast.unparse(n.test) == "config.CLEAN_RELAUNCH_BOOT"]
        def has_poll(nodes):
            return any(isinstance(a, ast.Attribute) and a.attr == "start_polling"
                       for node in nodes for a in ast.walk(node))
        self.assertFalse(has_poll(guarded.body))
        self.assertTrue(has_poll(guarded.orelse))
