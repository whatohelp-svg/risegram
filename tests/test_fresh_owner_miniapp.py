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

import sqlite3
import tempfile
from datetime import datetime, timezone
from fresh_owner_journal import FreshOwnerJournal, INGRESS, install_native_ingress_test

KEY = b"synthetic fixture fresh key, no credentials"
OLD_KEY = b"synthetic fixture previous key, no credentials"

class DurableTests(Tests):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.owner.journal = FreshOwnerJournal(self.folder, generation=self.owner.generation,
                                               owner=OWNER, allowed_terms=self.owner.terms_version)
        self.old_file = self.folder / "previous-ledger.sqlite3"
        self.old_file.write_bytes(b"immutable synthetic old ledger")
        await self.restart()

    async def restart(self):
        self.owner.pending = None
        self.owner.issued = {}
        self.owner.seen_queries = {}
        self.owner.journal = FreshOwnerJournal(self.folder, generation=self.owner.generation,
                                               owner=OWNER, allowed_terms=self.owner.terms_version)
        app = web.Application(client_max_size=16384)
        install_test_routes(app, self.owner)
        install_native_ingress_test(app, self.owner, fresh_signing_key=KEY, clock=lambda: self.current[0])
        self.http = TestClient(TestServer(app))
        await self.http.start_server()
        self.addAsyncCleanup(self.http.close)

    async def native(self, *, key=KEY, name="i-1", purpose="login_sms", phone=PHONE, delta=0, mismatch=False, expired=False):
        expires_at = datetime.fromtimestamp(self.current[0]+(-1 if expired else 90), timezone.utc)
        raw = json.dumps({"version":"1", "purpose":purpose, "channel":"sms",
                          "recipient":"+"+phone, "delivery_id":name, "code":"000987",
                          "expires_at":expires_at.strftime("%Y-%m-%dT%H:%M:%SZ"), "expires_in":90}).encode()
        stamp = str(int(self.current[0])+delta)
        sig = "sha256="+hmac.new(key, stamp.encode()+b"."+raw, hashlib.sha256).hexdigest()
        return await self.http.post(INGRESS, data=raw, headers={
            "X-Telesrv-Timestamp":stamp, "X-Telesrv-Signature":sig,
            "Idempotency-Key":"mismatch" if mismatch else name})

    async def test_real_path_rejects_old_signer_old_phone_and_nondelivery(self):
        for opts, status in [(dict(key=OLD_KEY),401),(dict(delta=-61),401),
                             (dict(phone="88870000124"),409),(dict(purpose="change_phone"),400),
                             (dict(mismatch=True),400),(dict(expired=True),400)]:
            self.assertEqual((await self.native(**opts)).status, status)
        self.assertEqual(self.bot.calls, [])
        self.assertEqual(self.old_file.read_bytes(), b"immutable synthetic old ledger")

    async def test_two_endpoints_race_and_restart(self):
        generated = await asyncio.gather(self.native(), self.native())
        self.assertEqual(sorted(r.status for r in generated), [200,409])
        self.assertEqual(len(self.bot.calls), 1)
        token = self.token()
        signed_data = signed()
        replies = await asyncio.gather(self.post(token, data=signed_data), self.post(token,data=signed_data))
        self.assertEqual(sorted(r.status for r in replies), [200,410])
        await self.restart()
        self.assertEqual((await self.native()).status,409)
        self.assertEqual((await self.native(name="i-2")).status,200)
        self.assertEqual((await self.post(self.token(), data=signed_data)).status,503)
        self.assertEqual(len([entry for entry in self.bot.calls if entry[0]=="code"]),1)
        with sqlite3.connect(self.owner.journal.path) as c:
            self.assertEqual(c.execute("SELECT terms,count(*) FROM consent").fetchone(),("v2026-12",1))
        self.assertNotIn(b"000987", self.owner.journal.path.read_bytes())
        self.assertEqual(self.old_file.read_bytes(),b"immutable synthetic old ledger")

    async def test_store_rejects_wrong_realm(self):
        with self.assertRaises(ValueError):
            FreshOwnerJournal(self.folder, generation="old", owner=OWNER, allowed_terms="v2026-12")

    # Skip inheriting the original source-only tests; they are already discovered under Tests.
    test_form_no_code_and_no_cache = None
    test_owner_consent_racing_replay = None
    test_other_owner_other_bot_no_consent_origin_stale = None
    test_expired_wrong_generation_wrong_phone = None
    test_outbound_failure_is_not_retried_and_query_cannot_be_rebound = None

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from fresh_owner_outbound import OwnerOTPOutbound

class AiogramLoopbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_official_client_uses_send_message_only(self):
        received = []
        async def send_message(request):
            form = await request.post()
            received.append(dict(form))
            return web.json_response({"ok": True, "result": {"message_id":len(received),
                   "date":1700000000,"chat":{"id":OWNER,"type":"private"},"text":form["text"]}})
        app = web.Application()
        app.router.add_post("/bot"+TOKEN+"/sendMessage", send_message)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        api = TelegramAPIServer.from_base(str(server.make_url("/")).rstrip("/"), is_local=True)
        async with Bot(TOKEN, session=AiohttpSession(api=api)) as client:
            with self.assertRaises(ValueError):
                OwnerOTPOutbound(client, owner_id=OWNER, bot_id=200)
            sender = OwnerOTPOutbound(client, owner_id=OWNER, bot_id=100)
            with self.assertRaises(ValueError):
                await sender.code(999, "000987")
            url = ORIGIN+PATH+"#c=synthetic"
            await sender.invite(OWNER,url)
            await sender.code(OWNER,"000987")
        self.assertEqual([item["chat_id"] for item in received], [str(OWNER)]*2)
        self.assertEqual([item["protect_content"] for item in received], ["true","true"])
        self.assertEqual(json.loads(received[0]["reply_markup"])["inline_keyboard"][0][0]["web_app"]["url"],url)
        self.assertNotIn("000987",received[0]["text"])
        self.assertIn("000987",received[1]["text"])
