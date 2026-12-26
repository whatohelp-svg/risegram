import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase
from aiogram import Bot

import config
import database as db
import web_admin as panel


class AdminWebsite(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.object(db, "DB_PATH", str(Path(self.tmp.name) / "test.sqlite"))
        patcher.start()
        self.addCleanup(patcher.stop)
        await db.init_db()
        await db.ensure_owner()
        self.bot = Bot("123456789:fake-test-token")
        self.addAsyncCleanup(self.bot.session.close)
        import asyncio
        from api import startup_gate
        self.ready = asyncio.Event()
        self.ready.set()
        app = web.Application(middlewares=[startup_gate(self.ready)])
        app["bot"] = self.bot
        panel.install(app, self.ready)
        return app

    async def post(self, path, data):
        h = {"X-RiseGram-Admin": "1"}
        if getattr(self, "cookie", None):
            h["Cookie"] = self.cookie
        return await self.client.post("/admin/"+path, json=data, headers=h)

    async def test_login_navigation_and_session(self):
        self.assertEqual((await self.client.get("/admin/")).status, 200)
        self.assertEqual((await self.post("console", {"mode":"overview"})).status, 401)
        code = panel.issue_code(config.OWNER_TELEGRAM_ID)
        response = await self.post("login", {"code":code})
        self.assertEqual(response.status, 200)
        self.cookie = f"{panel.COOKIE}={response.cookies[panel.COOKIE].value}"
        self.assertEqual((await self.post("login", {"code":code})).status, 401)
        overview = await (await self.post("console", {"mode":"overview"})).json()
        self.assertEqual(len(overview["days"]), 7)
        self.assertIn("adm:localgifts:0", {b["action"] for b in overview["nav"]})
        async def act(value, revision=0):
            return await self.post("console", {"mode":"action","value":value,"revision":revision})
        self.assertEqual((await act("adm:delconfirm:madeup")).status, 403)
        screen = await (await act("adm:stats")).json()
        self.assertIn("Игроков", screen["screen"]["text"])
        self.assertEqual((await act("adm:stats")).status, 409)
        users = await (await act("adm:users:0",1)).json()
        self.assertIn("Игроки", users["screen"]["text"])
        self.assertEqual((await self.post("console", {"mode":"logout"})).status, 200)
        self.assertEqual((await self.post("console", {"mode":"current"})).status, 401)

    async def test_panel_during_ledger_outage(self):
        self.ready.clear()
        for path in ("/admin", "/admin/", "/admin/panel.js", "/admin/panel.css", "/admin/nav-icons.svg"):
            self.assertEqual((await self.client.get(path)).status, 200)
        self.assertEqual((await self.post("console", {"mode": "overview"})).status, 401)
        response = await self.post("login", {"code": panel.issue_code(config.OWNER_TELEGRAM_ID)})
        self.cookie = f"{panel.COOKIE}={response.cookies[panel.COOKIE].value}"
        overview = await (await self.post("console", {"mode": "overview"})).json()
        self.assertIn("База FlyGram", overview["notice"])
        self.assertEqual([b["action"] for b in overview["nav"]], ["adm:stats"])
        self.assertEqual((await self.post("console", {"mode": "action", "value": "adm:maint"})).status, 503)
        self.assertEqual((await self.post("console", {"mode": "logout"})).status, 200)

    async def test_only_configured_owner_during_outage(self):
        from types import SimpleNamespace
        from aiogram.types import Message
        from bot import GuardMiddleware

        guard = GuardMiddleware()
        self.ready.clear()
        actor = SimpleNamespace(id=config.OWNER_TELEGRAM_ID, is_bot=False, username=None, full_name="User")
        event = AsyncMock(spec=Message)
        event.chat = SimpleNamespace(type="private")
        event.from_user = actor
        event.successful_payment = None
        event.answer = AsyncMock()
        for event.text in ("/owner", "/admin"):
            await guard(AsyncMock(), event, {"state": AsyncMock(), "ledger_ready": self.ready})
            self.assertIn("GOD MODE", event.answer.await_args.args[0])
            keyboard = event.answer.await_args.kwargs["reply_markup"].inline_keyboard
            self.assertIn("adm:users:0", [b.callback_data for row in keyboard for b in row])
        self.assertEqual(event.answer.await_count, 2)
        from admin import screen_user
        linked = await panel.account(actor.id)
        await screen_user(event, linked["tg_id"], offline=True)
        self.assertIn("Регистрация", event.answer.await_args.args[0])
        self.assertEqual((await panel.account(actor.id))["tg_id"], config.OWNER_ID)
        actor.id = 7545864418
        actor.username = "uglywav"
        event.text = "/owner"
        await guard(AsyncMock(), event, {"ledger_ready": self.ready})
        self.assertIn("доступна владельцам", event.answer.await_args.args[0])

        with patch.object(config, "COOWNER_TELEGRAM_ID", actor.id):
            await guard(AsyncMock(), event, {"state": AsyncMock(), "ledger_ready": self.ready})
            self.assertIn("GOD MODE", event.answer.await_args.args[0])
            self.assertNotEqual((await panel.account(actor.id))["tg_id"], config.OWNER_ID)
            self.assertEqual((await panel.account(config.OWNER_TELEGRAM_ID))["tg_id"], config.OWNER_ID)
            self.assertFalse(config.is_owner_telegram(actor.id + 1))
        with self.assertRaises(web.HTTPForbidden):
            await panel.account(actor.id)

    async def test_login_requires_private_linked_admin(self):
        self.assertEqual((await self.post("login", {"code":panel.issue_code(987654)})).status,403)
        self.assertEqual((await self.client.post("/admin/login", json={"code":"guess"})).status,403)

    async def test_admin_cannot_grant_currency_or_delete_accounts(self):
        import admin
        from aiogram.fsm.context import FSMContext
        from aiogram.fsm.storage.base import StorageKey

        actor = 812345678
        user = await db.get_or_create_user(actor, "Administrator", "ordinary_admin")
        await db.add_admin(user["tg_id"], "ordinary_admin", config.OWNER_ID)
        login = await self.post("login", {"code": panel.issue_code(actor)})
        token = login.cookies[panel.COOKIE].value
        self.cookie = f"{panel.COOKIE}={token}"
        overview = await (await self.post("console", {"mode": "analytics"})).json()
        routes = {b["action"] for b in overview["nav"]}
        for forbidden in ("adm:grant", "adm:delphone", "adm:purgephone", "adm:g:1:stars", "adm:g:1:gram"):
            self.assertNotIn(forbidden, routes)
            result = await self.post("console", {"mode": "action", "value": forbidden, "revision": 0})
            self.assertEqual(result.status, 403)
        fsm = FSMContext(panel.sessions[token].storage, StorageKey(self.bot.id, actor, actor))
        await fsm.set_state(admin.Adm.input)
        await fsm.set_data({"act": "g_amount", "uid": user["tg_id"], "cur": "stars"})
        with patch.object(db, "add_balance", new_callable=AsyncMock) as credit:
            result = await self.post("console", {"mode": "input", "value": "100", "revision": 0})
            self.assertIn("Только владелец", (await result.json())["screen"]["text"])
            await admin.apply_balance(self.bot, user["tg_id"], "gram", 100, "forged", actor=actor)
            credit.assert_not_awaited()

    async def test_maintenance_preview_changes_nothing_until_switch(self):
        login = await self.post("login", {"code": panel.issue_code(config.OWNER_TELEGRAM_ID)})
        self.cookie = f"{panel.COOKIE}={login.cookies[panel.COOKIE].value}"
        await db.set_meta("maintenance", "0")
        result = await self.post("console", {"mode": "action", "value": "adm:maint", "revision": 0})
        table = (await result.json())["screen"]["table"]
        self.assertEqual(table["kind"], "switches")
        self.assertEqual(await db.get_meta("maintenance"), "0")
        action = table["rows"][0]["buttons"][0]["action"]
        result = await self.post("console", {"mode": "action", "value": action, "revision": 1})
        self.assertEqual(result.status, 200)
        self.assertEqual(await db.get_meta("maintenance"), "1")

    async def test_web_gift_form_publishes_only_after_confirmation(self):
        import gift_drops
        with patch.object(config, "DB_PATH", db.DB_PATH):
            gift_drops.setup()
            login = await self.post("login", {"code":panel.issue_code(config.OWNER_TELEGRAM_ID)})
            self.cookie = f"{panel.COOKIE}={login.cookies[panel.COOKIE].value}"
            async def submit(mode, value, revision):
                return await self.post("console", {"mode":mode, "value":value, "revision":revision})
            first = await (await submit("action", "adm:localgifts:0", 0)).json()
            gift = first["screen"]["gifts"][0]
            self.assertEqual((await self.client.get("/admin/gifts/"+gift["id"]+".webp")).status, 200)
            editor = await (await submit("action", "adm:localgift:pick:"+gift["id"], 1)).json()
            self.assertEqual(editor["screen"]["editor"]["title"], gift["title"])
            form = dict(price=75, qty=10, upgrade=False, when="later", start="2001-01-01T10:00")
            self.assertEqual((await submit("dropPreview", form, 2)).status, 400)
            form["start"] = "2099-06-29T10:00"
            preview = await (await submit("dropPreview", form, 2)).json()
            self.assertIn("adm:localgift:publish", {b["action"] for b in preview["screen"]["buttons"]})
            self.assertEqual(gift_drops.count_admin_drops(), 0)
            self.assertEqual((await submit("action", "adm:localgift:publish", 3)).status, 200)
            self.assertEqual((await submit("action", "adm:localgift:publish", 3)).status, 409)
            row = gift_drops.list_admin_drops()[0]
            self.assertEqual((row["price_stars"],row["supply"],row["starts_at"]), (75,10,"2099-06-29 05:00:00"))

    async def test_native_mark_navigation_without_writes(self):
        login = await self.post("login", {"code":panel.issue_code(config.OWNER_TELEGRAM_ID)})
        self.cookie = f"{panel.COOKIE}={login.cookies[panel.COOKIE].value}"
        state = await (await self.post("console", {"mode":"overview"})).json()
        for action in ("adm:vermenu","adm:verpick:grant","adm:verinput:grant:developer",
                       "adm:risks","adm:risk:group:SCAM:on","adm:riskclear","adm:risk:channel:FAKE:off"):
            available = {b["action"] for b in state["nav"] + state["screen"]["buttons"]}
            self.assertIn(action, available)
            response = await self.post("console", {"mode":"action","value":action,"revision":state["revision"]})
            self.assertEqual(response.status,200)
            state = await response.json()
            if action.startswith(("adm:verinput:","adm:risk:")):
                self.assertTrue(state["input"])
                state = await (await self.post("console", {"mode":"overview"})).json()

    async def test_device_cookie_survives_browser_updates(self):
        actor = config.OWNER_TELEGRAM_ID
        response = await self.post("login", {"code": panel.issue_code(actor), "remember": True, "bindDevice": True})
        self.assertTrue((await response.json())["remembered"])
        token = response.cookies[panel.COOKIE].value
        device = response.cookies[panel.DEVICE_COOKIE].value
        panel.sessions.pop(token)
        headers = {"X-RiseGram-Admin": "1", "User-Agent": "upgraded", "Cookie": f"{panel.COOKIE}={token}"}
        async def check():
            return await self.client.post("/admin/console", json={"mode":"current"}, headers=headers)
        self.assertEqual((await check()).status, 401)
        headers["Cookie"] += f"; {panel.DEVICE_COOKIE}={device}"
        self.assertEqual((await check()).status, 200)
        await panel.revoke(actor)
        self.assertEqual((await check()).status, 401)

    async def test_trusted_owner_restart_and_revocation(self):
        actor = config.OWNER_TELEGRAM_ID
        response = await self.post("login", {"code": panel.issue_code(actor), "remember": True})
        cookie = response.cookies[panel.COOKIE]
        self.assertEqual(int(cookie["max-age"]), 30 * 86400)
        self.cookie = f"{panel.COOKIE}={cookie.value}"
        panel.sessions.pop(cookie.value)
        self.assertEqual((await self.post("console", {"mode":"current"})).status, 200)
        await panel.revoke(actor)
        self.assertEqual((await self.post("console", {"mode":"current"})).status, 401)

    async def test_direct_gift_preview_and_double_submit(self):
        import gift_drops
        import direct_gifts
        with patch.object(config, "DB_PATH", db.DB_PATH), \
             patch("support_console.resolve", AsyncMock(return_value=456)), \
             patch("support_console.native_label", AsyncMock(return_value="@test")), \
             patch.object(direct_gifts, "grant", AsyncMock()) as grant:
            gift_drops.setup()
            response = await self.post("login", {"code":panel.issue_code(config.OWNER_TELEGRAM_ID)})
            self.cookie = f"{panel.COOKIE}={response.cookies[panel.COOKIE].value}"
            async def step(mode, text, revision):
                r = await self.post("console", dict(mode=mode,value=text,revision=revision))
                self.assertEqual(r.status, 200)
                return (await r.json())["screen"]
            gifts = await step("action", "adm:localgifts:0", 0)
            gid = next(g["id"] for g in gifts["gifts"] if g["id"] in direct_gifts.native_drops.ASSETS
                       and direct_gifts.native_drops.ASSETS[g["id"]][1])
            await step("action", "adm:localgift:pick:"+gid, 1)
            await step("action", "adm:localgift:give", 2)
            screen = await step("input", "@test", 3)
            grant.assert_not_awaited()
            confirm = screen["buttons"][0]["action"]
            self.assertTrue(confirm.startswith("adm:localgift:deliver:"))
            await step("action", confirm, 4)
            self.assertEqual((await self.post("console", dict(mode="action",value=confirm,revision=4))).status,409)
            grant.assert_awaited_once()
            self.assertEqual(grant.await_args.args[0]["recipient"],456)
            self.assertEqual(gift_drops.count_admin_drops(),0)

    async def test_regular_admin_not_remembered(self):
        actor = 8123481
        u = await db.get_or_create_user(actor, "Test", "tester")
        await db.add_admin(u["tg_id"], "tester", config.OWNER_ID)
        response = await self.post("login", {"code":panel.issue_code(actor),"remember":True})
        self.assertEqual(int(response.cookies[panel.COOKIE]["max-age"]),3600)
        self.assertEqual(await db.scalar("SELECT COUNT(*) FROM owner_web_sessions"),0)

    async def test_webadmin_during_pending_fsm_skips_wallet(self):
        from types import SimpleNamespace
        from aiogram.types import Message
        from bot import GuardMiddleware

        event = AsyncMock(spec=Message)
        event.chat = SimpleNamespace(type="private")
        event.from_user = SimpleNamespace(id=config.OWNER_TELEGRAM_ID, is_bot=False, username=None, full_name="Test")
        event.successful_payment = None
        event.text = "/webadmin"
        event.answer = AsyncMock()
        state = AsyncMock()
        with patch("bot.native_wallet", AsyncMock()) as wallet:
            await GuardMiddleware()(AsyncMock(), event, {"state":state, "ledger_ready":self.ready})
        state.clear.assert_awaited_once()
        wallet.assert_not_awaited()
        self.assertTrue(event.answer.await_args.kwargs["protect_content"])
        self.assertIn("Код входа", event.answer.await_args.args[0])
