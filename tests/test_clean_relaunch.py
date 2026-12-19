import ast
import asyncio
import os
import pathlib
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

from clean_relaunch import (validate_clean_boot, verified_fresh_otp_bot,
                            clean_terms_callback_allowed, poll_clean_owner_terms)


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

    async def test_clean_native_services_leave_only_ledger_readiness(self):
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
        await fn(object(), ready)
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


    async def test_optional_fresh_bot_is_identity_checked_before_polling(self):
        fake = types.SimpleNamespace(get_me=AsyncMock(return_value=types.SimpleNamespace(id=902, is_bot=True)))
        env = {"FLYGRAM_CLEAN_PREVIOUS_BOT_ID": "901", "FLYGRAM_CLEAN_FRESH_OTP_BOT_ID": "902", "OWNER_TELEGRAM_ID": "42"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(await verified_fresh_otp_bot(fake, 42), 902)
        for wrong in [{**env, "FLYGRAM_CLEAN_FRESH_OTP_BOT_ID": "901"},
                      {**env, "OWNER_TELEGRAM_ID": "99"},
                      {**env, "FLYGRAM_CLEAN_FRESH_OTP_BOT_ID": "903"}]:
            with patch.dict(os.environ, wrong, clear=True):
                with self.assertRaises(RuntimeError):
                    await verified_fresh_otp_bot(fake, 42)
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(await verified_fresh_otp_bot(fake, 42))

    def test_owner_terms_callback_checks_private_chat_actual_actor_and_exact_revision(self):
        N = types.SimpleNamespace
        callback = "terms:accept:revision.fixture:1"
        exact = N(data=callback, from_user=N(id=42), message=N(chat=N(id=42,type="private"),from_user=N(id=902)))
        self.assertTrue(clean_terms_callback_allowed(exact, 42, 902, callback))
        self.assertFalse(clean_terms_callback_allowed(exact, 43, 902, callback))
        self.assertFalse(clean_terms_callback_allowed(exact, 42, 901, callback))
        self.assertFalse(clean_terms_callback_allowed(exact, 42, 902, callback+"-old"))
        exact.message.chat.type = "group"
        self.assertFalse(clean_terms_callback_allowed(exact, 42, 902, callback))

    async def test_owner_only_polling_waits_for_ledger_and_signed_owner_proof(self):
        dp = types.SimpleNamespace(start_polling=AsyncMock(), callback_query=lambda: (lambda fn: fn))
        ready, proof = asyncio.Event(), asyncio.Event()
        bot = object()
        with patch.dict(sys.modules, {
            "aiogram": types.SimpleNamespace(Dispatcher=lambda: dp),
            "terms_policy": types.SimpleNamespace(RECEIPT_REVISION="test-only")
        }):
            polling = asyncio.create_task(poll_clean_owner_terms(bot, ready, proof, 902, 42, 1))
            await asyncio.sleep(0)
            dp.start_polling.assert_not_awaited()
            ready.set()
            await asyncio.sleep(0)
            dp.start_polling.assert_not_awaited()
            proof.set()
            await asyncio.wait_for(polling, timeout=1)
        dp.start_polling.assert_awaited_once_with(
            bot, allowed_updates=["callback_query"], handle_signals=False, close_bot_session=False
        )
