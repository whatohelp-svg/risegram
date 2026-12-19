import ast
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import web
import fresh_owner_pilot as pilot

class SetupTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_off_and_invalid_legacy_environment(self):
        bot=SimpleNamespace(id=100,get_me=AsyncMock(),get_chat=AsyncMock())
        app=web.Application()
        self.assertFalse(await pilot.install_if_enabled(app,bot,lambda _:None,"v1",{}))
        self.assertFalse(await pilot.install_if_enabled(app,bot,lambda _:None,"v1",{"FLYGRAM_FRESH_OWNER_ONLY_PILOT":"1"}))
        bot.get_me.assert_not_awaited()
        self.assertEqual(len(list(app.router.routes())),0)

    async def test_install_only_after_exact_private_identity_and_fresh_realm(self):
        class DummyConn:
            async def __aenter__(self): return self
            async def __aexit__(self,*_): return False
            async def execute(self,sql):
                assert "flygram_relaunch.realm" in sql and "current_database()" in sql
                return SimpleNamespace(fetchone=AsyncMock(return_value=("flygram_fresh","a"*32)))
        with tempfile.TemporaryDirectory() as tmp:
            env=dict(FLYGRAM_FRESH_OWNER_ONLY_PILOT="1",FLYGRAM_FRESH_REALM_GENERATION="a"*32,
                FLYGRAM_FRESH_OWNER_PHONE_DIGITS="88870000123",FLYGRAM_FRESH_OWNER_ORIGIN="https://flygram.fixture.invalid",
                FLYGRAM_FRESH_OWNER_JOURNAL_DIR=tmp,FLYGRAM_FRESH_OWNER_REALM_RO_DSN="dbname=flygram_fresh sslmode=verify-full",
                FLYGRAM_FRESH_OWNER_OTP_KEY="synthetic local fixture independent signer only",
                FLYGRAM_FRESH_OWNER_TELEGRAM_ID="101",FLYGRAM_FRESH_OWNER_BOT_ID="100")
            bot=SimpleNamespace(id=100,get_me=AsyncMock(return_value=SimpleNamespace(id=100,username="flygramauthbot")),
                get_chat=AsyncMock(return_value=SimpleNamespace(id=101,type="group")))
            app=web.Application()
            with patch.object(pilot.psycopg.AsyncConnection,"connect",new=AsyncMock(return_value=DummyConn())):
                self.assertFalse(await pilot.install_if_enabled(app,bot,lambda _:None,"v1",env))
                self.assertEqual(list(Path(tmp).iterdir()),[])
                bot.get_chat.return_value=SimpleNamespace(id=101,type="private")
                self.assertTrue(await pilot.install_if_enabled(app,bot,lambda _:101,"v1",env))
            canonical={r.resource.canonical for r in app.router.routes()}
            self.assertEqual(canonical,{pilot.PILOT_PATH,pilot.PILOT_PATH+".js",pilot.PILOT_INGRESS})
            self.assertTrue((Path(tmp)/"fresh-owner-consent.sqlite3").is_file())

    def test_production_startup_and_old_otp_remain_separate(self):
        source=Path("api.py").read_text()
        ast.parse(source)
        self.assertIn('if os.getenv("FLYGRAM_FRESH_OWNER_ONLY_PILOT") == "1":',source)
        self.assertIn('web.post("/internal/mtproto/otp", h_mtproto_otp_delivery)',source)
