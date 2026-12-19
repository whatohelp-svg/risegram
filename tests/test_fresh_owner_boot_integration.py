"""Boot the opt-in native OTP boundary, default off; no production services."""
import ast
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer

from fresh_owner_journal import INGRESS, FreshOwnerJournal, install_native_ingress_test
from fresh_owner_miniapp import PATH, OwnerMiniApp, install_test_routes
from fresh_owner_outbound import OwnerOTPOutbound
from test_fresh_owner_miniapp import ORIGIN, OWNER, PHONE, TOKEN, verify, signed


def trusted_startup_gate():
    node = next(x for x in ast.parse(Path("api.py").read_text()).body
                if isinstance(x,ast.FunctionDef) and x.name=="startup_gate")
    namespace = dict(web=web, PORTAL_FILES=(), PUBLIC_DOCUMENTS=("/terms",))
    exec(compile(ast.Module(body=[node],type_ignores=[]),"api.py","exec"),namespace)
    return namespace["startup_gate"]


def terms():
    constants = {}
    for statement in ast.parse(Path("terms_policy.py").read_text()).body:
        if isinstance(statement,ast.Assign) and isinstance(statement.targets[0],ast.Name):
            name = statement.targets[0].id
            if name in ("VERSION", "TEXT"):
                constants[name] = ast.literal_eval(statement.value)
    document = constants["TEXT"]
    return constants["VERSION"]+"."+hashlib.sha256(document.encode()).hexdigest()[:16], document


def make_isolated_app(ready, journal_dir, *, enabled, supplied_realm, bot=None):
    app = web.Application(client_max_size=16384,middlewares=[trusted_startup_gate()(ready)])
    async def legacy(request):
        return web.json_response({"legacy":True})
    app.router.add_post("/legacy-fixture",legacy)
    if not enabled:
        return app
    if supplied_realm!="fresh-42" or bot is None:
        raise ValueError("exact fresh test realm and outbound transport required")
    version, text = terms()
    async def terms_page(request):
        return web.Response(text=text,headers={"Cache-Control":"no-store"})
    app.router.add_get("/terms",terms_page)
    journal = FreshOwnerJournal(journal_dir,generation=supplied_realm,owner=OWNER,allowed_terms=version)
    flow = OwnerMiniApp(origin=ORIGIN,generation=supplied_realm,owner=OWNER,recipient=PHONE,
        terms_version=version,verify_init_data=verify,accept_terms=None,journal=journal,
        outbound=OwnerOTPOutbound(bot,owner_id=OWNER,bot_id=100))
    install_test_routes(app,flow)
    install_native_ingress_test(app,flow,fresh_signing_key=b"synthetic fixture fresh key, no credentials")
    return app


class BootTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir=Path(temp.name)
        self.ready=asyncio.Event()

    async def test_off_has_only_legacy_and_wrong_realm_cannot_boot(self):
        with self.assertRaises(ValueError):
            make_isolated_app(self.ready,self.dir,enabled=True,supplied_realm="old")
        app=make_isolated_app(self.ready,self.dir,enabled=False,supplied_realm="old")
        self.ready.set()
        async with TestClient(TestServer(app)) as http:
            self.assertEqual(await (await http.post("/legacy-fixture")).json(),{"legacy":True})
            self.assertEqual((await http.post(INGRESS)).status,404)
            self.assertEqual((await http.get(PATH)).status,404)
        self.assertEqual(list(self.dir.iterdir()),[])

    async def test_exact_go_webhook_to_current_terms_and_private_bot(self):
        calls=[]
        async def fake_telegram(request):
            form=dict(await request.post())
            calls.append(form)
            return web.json_response({"ok":True,"result":{
                "message_id":len(calls),"date":1700000000,"chat":{"id": OWNER,"type":"private"},
                "text":form["text"]}})
        bot_app=web.Application()
        bot_app.router.add_post("/bot"+TOKEN+"/sendMessage",fake_telegram)
        async with TestServer(bot_app) as bot_server:
            transport=TelegramAPIServer.from_base(str(bot_server.make_url("/")).rstrip("/"),is_local=True)
            async with Bot(TOKEN,session=AiohttpSession(api=transport)) as bot:
                app=make_isolated_app(self.ready,self.dir,enabled=True,supplied_realm="fresh-42",bot=bot)
                async with TestClient(TestServer(app)) as http:
                    async def native(mode,realm):
                        child=await asyncio.create_subprocess_exec(os.environ["FLYGRAM_QA_NATIVE_BIN"],mode,realm,
                            str(http.make_url(INGRESS)),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                        output,_=await asyncio.wait_for(child.communicate(),5)
                        return child.returncode,output.strip()
                    self.assertNotEqual((await native("owner","fresh-42"))[0],0)
                    self.assertEqual(calls,[])
                    self.ready.set()
                    self.assertEqual(await native("off","old"),(0,b"ordinary-fixture"))
                    self.assertEqual(await native("ordinary","fresh-42"),(0,b"ordinary-fixture"))
                    self.assertNotEqual((await native("owner","old"))[0],0)
                    self.assertEqual(calls,[])
                    self.assertEqual(await native("owner","fresh-42"),(0,b"native-go-boot-qa"))
                    self.assertEqual(len(calls),1)
                    button=json.loads(calls[0]["reply_markup"])["inline_keyboard"][0][0]["web_app"]["url"]
                    self.assertTrue(button.startswith(ORIGIN+PATH+"#c="))
                    token=button.split("#c=",1)[1]
                    self.assertEqual(await (await http.get("/terms")).text(),terms()[1])
                    data=dict(init_data=signed(),challenge=token,consent=False)
                    self.assertEqual((await http.post(PATH,json=data,headers={"Origin":ORIGIN})).status,403)
                    self.assertEqual(len(calls),1)
                    data["consent"]=True
                    response=await http.post(PATH,json=data,headers={"Origin":ORIGIN})
                    self.assertEqual(response.status,200)
                    self.assertEqual(await response.json(),{"ok":True})
                    self.assertEqual((await http.post(PATH,json=data,headers={"Origin":ORIGIN})).status,410)
                    self.assertEqual([row["chat_id"] for row in calls],[str(OWNER),str(OWNER)])
                    self.assertNotIn("000987",calls[0]["text"])
                    self.assertIn("000987",calls[1]["text"])
        with sqlite3.connect(self.dir/"fresh-owner-consent.sqlite3") as c:
            self.assertEqual(c.execute("SELECT generation,owner,allowed_terms FROM realm").fetchone(),
                             ("fresh-42",OWNER,terms()[0]))
            self.assertEqual(c.execute("SELECT delivery_id,terms FROM consent").fetchone(),
                             ("native-go-boot-qa",terms()[0]))
