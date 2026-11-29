import tempfile
from pathlib import Path
from unittest.mock import patch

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
        app = web.Application()
        app["bot"] = self.bot
        panel.install(app)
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

    async def test_login_requires_private_linked_admin(self):
        self.assertEqual((await self.post("login", {"code":panel.issue_code(987654)})).status,403)
        self.assertEqual((await self.client.post("/admin/login", json={"code":"guess"})).status,403)
