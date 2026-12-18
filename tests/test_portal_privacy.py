import os
import tempfile
import unittest
from types import SimpleNamespace

import database as db
import terms_policy


class PortalPrivacy(unittest.IsolatedAsyncioTestCase):
    async def test_subscription_is_separate_and_reversible(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = db.DB_PATH
            self.addCleanup(setattr, db, "DB_PATH", old)
            db.DB_PATH = os.path.join(tmp, "test.db")
            await db.init_db()
            chat = 910000099
            await db.get_or_create_user(chat, "Test", None)
            self.assertNotIn(chat, await db.newsletter_recipients())
            await db.set_newsletter(chat, True)
            await db.set_newsletter(chat, True)
            self.assertEqual((await db.newsletter_recipients()).count(chat), 1)
            await db.set_newsletter(chat, False)
            self.assertNotIn(chat, await db.newsletter_recipients())

    async def test_deletion_and_refund_links(self):
        for path, action in [("/data-requests", "data_request"), ("/refunds", "support")]:
            response = await terms_policy.page(SimpleNamespace(path=path))
            self.assertIn("https://t.me/flygramauthbot?start=" + action, response.text)
            self.assertEqual(response.status, 200)

    async def test_private_controls_work_before_login_and_during_maintenance(self):
        from unittest.mock import AsyncMock, patch
        from aiogram.types import Message
        import bot

        import asyncio
        offline = asyncio.Event()
        guard = bot.GuardMiddleware()
        state = AsyncMock()
        handler = AsyncMock()
        message = AsyncMock(spec=Message)
        message.answer = AsyncMock()
        message.chat = SimpleNamespace(type="private")
        message.from_user = SimpleNamespace(id=100, is_bot=False)
        message.text = "/start unsubscribe"
        with patch.object(db, "set_newsletter", new_callable=AsyncMock) as preference:
            await guard(handler, message, {"state": state, "ledger_ready": offline})
            preference.assert_awaited_once_with(100, False)
        message.text = "/start data_request"
        await guard(handler, message, {"state": state, "ledger_ready": offline})
        state.set_state.assert_awaited_once_with(bot.Flow.support_message)
        message.text = "Хочу удалить данные профиля"
        state.get_state.return_value = bot.Flow.support_message.state
        account = {"tg_id": 111, "username": "test"}
        with patch.object(db, "get_by_telegram", AsyncMock(return_value=account)), \
             patch.object(db, "create_support_ticket", AsyncMock(return_value=12)) as create, \
             patch.object(bot, "safe_send", AsyncMock(return_value=True)):
            await guard(handler, message, {"state": state, "ledger_ready": offline})
            create.assert_awaited_once_with(111, message.text)
            self.assertIn("#12", message.answer.await_args.args[0])
        message.text = "/code"
        message.successful_payment = None
        await guard(handler, message, {"state": state, "ledger_ready": offline})
        self.assertIn("/support", message.answer.await_args.args[0])
        checkout = AsyncMock()
        await bot.on_pre_checkout(checkout, ledger_ready=offline)
        self.assertFalse(checkout.answer.await_args.kwargs["ok"])
        handler.assert_not_awaited()

    async def test_public_documents_during_ledger_outage(self):
        import asyncio
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        import api

        ready = asyncio.Event()
        app = web.Application(middlewares=[api.startup_gate(ready)])
        app.router.add_get("/refunds", terms_policy.page)
        app.router.add_get("/health", api.h_health)
        async with TestClient(TestServer(app)) as client:
            self.assertEqual((await client.get("/refunds")).status, 200)
            self.assertEqual((await client.get("/health")).status, 503)
            ready.set()
            self.assertEqual((await client.get("/health")).status, 200)

    async def test_erasure_requests_require_a_session_and_do_not_delete_accounts(self):
        import asyncio
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        from unittest.mock import AsyncMock, patch
        import api

        with tempfile.TemporaryDirectory() as tmp:
            self.addCleanup(setattr, db, "DB_PATH", db.DB_PATH)
            db.DB_PATH = os.path.join(tmp, "test.db")
            await db.init_db()
            user = await db.get_or_create_user(120003, "Test", None)
            app = web.Application(middlewares=[api.startup_gate(asyncio.Event())])
            app.router.add_post("/api/privacy/request-erasure", api.h_request_erasure)
            async with TestClient(TestServer(app)) as client:
                path = "/api/privacy/request-erasure"
                self.assertEqual((await client.post(path)).status, 401)
                with patch.object(db, "get_session_user", AsyncMock(return_value=user)):
                    async def request():
                        return await (await client.post(path, headers={"Authorization": "Bearer test"})).json()
                    first, second = await asyncio.gather(request(), request())
                    self.assertEqual(first["ticket"], second["ticket"])
                    self.assertEqual((await db.get_support_ticket(first["ticket"]))["tg_id"], user["tg_id"])
                    self.assertIsNotNone(await db.get_user(user["tg_id"]))
