import asyncio
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, Mock

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

import database as db
from ingress_guard import guard


class GuardTests(AioHTTPTestCase):
    async def get_application(self):
        self.headers = {"Host": "flygram15.up.railway.app", "Origin": "https://flygram15.up.railway.app"}
        self.calls = 0
        async def handler(request):
            self.calls += 1
            return web.json_response(await request.json())
        app = web.Application(middlewares=[guard()], handler_args={"auto_decompress":False})
        for route in ("/admin/login", "/admin/console", "/api/auth/verify", "/internal/mtproto/otp"):
            app.router.add_post(route, handler)
        return app

    async def post(self, path="/admin/login", **extra):
        return await self.client.post(path, headers={**self.headers, **extra}, json={"test": True})

    async def test_panel_origin_and_bodies(self):
        for bad in ({"Host":"127.0.0.1"}, {"Origin":"https://outside.invalid"},
                    {"Sec-Fetch-Site":"cross-site"}, {"Origin":"null"}):
            self.assertEqual((await self.post(**bad)).status, 403)
        self.assertEqual((await self.post(**{"Content-Encoding":"gzip"})).status, 415)
        r = await self.client.post("/admin/console", data=b"x"*17000, headers=self.headers)
        self.assertEqual(r.status, 413)
        self.assertEqual(self.calls, 0)
        self.assertEqual(await (await self.post()).json(), {"test":True})

    async def test_no_matching_origin_required_on_native_call(self):
        # Native clients may omit Origin. Authentication remains mandatory in the panel.
        r = await self.client.post("/admin/console", headers={"Host":self.headers["Host"]}, json={"test":True})
        self.assertEqual(r.status,200)

    async def test_login_burst_and_route_isolation(self):
        with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_ID":"test"}):
            for i in range(6):
                req = await self.post(**{"X-Forwarded-For":f"192.0.2.{i}", "CF-Connecting-IP":f"192.0.2.{i}"})
                self.assertEqual(req.status, 200)
            self.assertEqual((await self.post()).status, 429)
            self.assertEqual(self.calls, 6)
            self.assertEqual((await self.post("/admin/console")).status, 200)
            self.assertEqual((await self.post("/internal/mtproto/otp")).status, 200)

    async def test_aggregate_limits_even_for_distinct_ips(self):
        with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_ID":"test"}):
            for i in range(30):
                self.assertEqual((await self.post(**{"X-Real-IP":f"192.0.2.{i}"})).status,200)
            self.assertEqual((await self.post(**{"X-Real-IP":"192.0.2.31"})).status,429)


class AuditTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.object(db,"DB_PATH",os.path.join(self.tmp.name,"test.sqlite")))
        await db.init_db()

    async def test_append_only_even_after_restart(self):
        await db.log_admin_action(9,"first")
        await db.init_db()
        for query in ("DELETE FROM admin_logs", "UPDATE admin_logs SET action_text='changed'",
                      "INSERT OR REPLACE INTO admin_logs(id,action_text) VALUES(1,'other')"):
            with self.assertRaises(sqlite3.IntegrityError):
                await db.execute(query)
        await db.log_admin_action(8,"second")
        self.assertEqual([x["action_text"] for x in await db.get_logs()], ["second","first"])

    async def test_separate_actors_and_stale_page(self):
        import admin
        async def handler(event, data):
            await asyncio.sleep(0)
            await admin.audit("event")
        await asyncio.gather(*(admin._audit_actor(handler, None, {"user":{"tg_id":uid}})
                               for uid in (11,22)))
        self.assertEqual({x["admin_id"] for x in await db.get_logs()}, {11,22})
        call=Mock()
        await admin.screen_logs(call,10**18)
        self.assertEqual(len(call.workspace_table.call_args.args[2]),2)
