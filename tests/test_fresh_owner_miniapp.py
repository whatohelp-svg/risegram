import ast
import asyncio
import hashlib
import hmac
import json
from pathlib import Path
from types import SimpleNamespace
import time
import unittest
from urllib.parse import parse_qsl, urlencode

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from fresh_owner_miniapp import Delivery, OwnerMiniApp, PATH, install_test_routes

TOKEN = "100:synthetic-fixture-only"
ORIGIN = "https://fresh.example.invalid"
OWNER = 101
PHONE = "88870000123"

# Exercise the exact bundled production Telegram initData verifier without
# starting the monolith, loading secrets, or importing its DB integrations.
src = Path("api.py").read_text()
node = next(x for x in ast.parse(src).body if isinstance(x, ast.FunctionDef)
            and x.name == "_miniapp_telegram_id")
namespace = dict(config=SimpleNamespace(BOT_TOKEN=TOKEN), time=time,
                 hmac=hmac, hashlib=hashlib, json=json, parse_qsl=parse_qsl)
exec(compile(ast.Module(body=[node], type_ignores=[]), "api.py", "exec"), namespace)
verify = namespace["_miniapp_telegram_id"]


def signed(uid=OWNER, stamp=None, query="webapp-1", bot_token=TOKEN):
    fields = {"auth_date": str(int(time.time()) if stamp is None else stamp),
              "user": json.dumps({"id": uid}), "query_id": query}
    key = hmac.digest(b"WebAppData", bot_token.encode(), "sha256")
    fields["hash"] = hmac.digest(key, "\n".join(f"{k}={v}" for k,v in sorted(fields.items())).encode(), "sha256").hex()
    return urlencode(fields)


class BotOutbound:
    def __init__(self):
        self.calls = []
        self.fail_code = False

    async def invite(self, uid, url):
        self.calls.append(("invite", uid, url))

    async def code(self, uid, code):
        self.calls.append(("code", uid, code))
        if self.fail_code:
            raise TimeoutError


class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = BotOutbound()
        self.consents = []
        async def consent(*args):
            self.consents.append(args)
            return True
        self.current = [time.time()]
        self.owner = OwnerMiniApp(origin=ORIGIN, generation="fresh-42", owner=OWNER,
                recipient=PHONE, terms_version="v2026-12", verify_init_data=verify,
                accept_terms=consent, outbound=self.bot, clock=lambda: self.current[0])
        app = web.Application(client_max_size=16384)
        install_test_routes(app, self.owner)
        self.http = TestClient(TestServer(app))
        await self.http.start_server()
        self.addAsyncCleanup(self.http.close)

    async def issue(self, *, generation="fresh-42", recipient=PHONE, name="id-1"):
        return await self.owner.issue(Delivery(generation, recipient, name, "000987", self.current[0]+100))

    def token(self):
        return self.bot.calls[-1][2].split("#c=")[1]

    async def post(self, token, *, data=None, consent=True, origin=ORIGIN):
        return await self.http.post(PATH, headers={"Origin": origin}, json={
            "challenge": token, "init_data": signed() if data is None else data,
            "consent": consent})

    async def test_form_no_code_and_no_cache(self):
        response = await self.http.get(PATH)
        self.assertEqual(response.status, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertNotIn("000987", await response.text())

    async def test_owner_consent_racing_replay(self):
        self.assertTrue(await self.issue())
        token = self.token()
        replies = await asyncio.gather(self.post(token), self.post(token), self.post(token))
        self.assertEqual(sorted(r.status for r in replies), [200, 410, 410])
        for reply in replies:
            self.assertNotIn("000987", await reply.text())
        self.assertEqual(self.consents, [("fresh-42", OWNER, "v2026-12")])
        self.assertEqual(self.bot.calls[-1], ("code", OWNER, "000987"))
        self.assertFalse(await self.issue())

    async def test_other_owner_other_bot_no_consent_origin_stale(self):
        await self.issue()
        token = self.token()
        for opts in (dict(data=signed(99)), dict(data=signed(bot_token="200:fake")),
                     dict(data=signed(stamp=int(time.time())-1)), dict(data=""),
                     dict(consent=False), dict(origin="https://wrong.example.invalid")):
            self.assertEqual((await self.post(token, **opts)).status, 403)
        self.assertEqual(self.consents, [])
        self.assertEqual(len(self.bot.calls), 1)

    async def test_expired_wrong_generation_wrong_phone(self):
        self.assertFalse(await self.issue(generation="old"))
        self.assertFalse(await self.issue(recipient="88870000124"))
        await self.issue()
        token = self.token()
        self.current[0] += 101
        self.assertEqual((await self.post(token)).status, 403)
        self.assertEqual(self.consents, [])

    async def test_outbound_failure_is_not_retried_and_query_cannot_be_rebound(self):
        self.bot.fail_code = True
        await self.issue()
        token = self.token()
        self.assertEqual((await self.post(token)).status, 503)
        self.assertEqual((await self.post(token)).status, 410)
        self.assertTrue(await self.issue(name="id-2"))
        self.assertEqual((await self.post(self.token())).status, 403)
        self.assertEqual(len(self.consents), 1)
