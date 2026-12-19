import ast
import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import web, ClientError
from aiohttp.test_utils import TestServer
from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.types import CallbackQuery, Message, PreCheckoutQuery, Update

from fresh_private_start import COMMAND, PATH, READY_KEY, FreshLauncherProof, FreshPrivateStart, verified_proof

BOT="100:synthetic-fixture-only"
OWNER=101
ORIGIN="https://flygram.fixture.invalid"
USER={"id":OWNER,"is_bot":False,"first_name":"Synthetic"}
CHAT={"id":OWNER,"type":"private"}
WHEN=int(datetime.now(timezone.utc).timestamp())


def nodes(source):
    return {node.name:node for node in ast.parse(source).body if isinstance(node,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef))}


class LauncherTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ui=[]
        self.ready=asyncio.Event()
        self.ready.set()
        self.launch_ready=asyncio.Event()
        app=web.Application()
        async def fake_api(request):
            args=dict(await request.post())
            name=request.match_info['method']
            self.ui.append((name,args))
            if name=="answerPreCheckoutQuery":
                return web.json_response({"ok":True,"result":True})
            if name!="sendMessage":
                return web.json_response({"ok":False,"error_code":404,"description":"not a permitted loopback fixture call"},status=404)
            return web.json_response({"ok":True,"result":{
                "message_id":len(self.ui),"date":WHEN,"chat":CHAT,"text":args["text"],
            }})
        app.router.add_post("/bot"+BOT+"/{method}",fake_api)
        self.http=TestServer(app)
        await self.http.start_server()
        self.addAsyncCleanup(self.http.close)
        api=TelegramAPIServer.from_base(str(self.http.make_url("/")).rstrip("/"),is_local=True)
        self.bot=Bot(BOT,session=AiohttpSession(api=api))
        self.addAsyncCleanup(self.bot.session.close)
        self.db=SimpleNamespace(
            get_or_create_user=AsyncMock(side_effect=lambda *_: {"tg_id":OWNER,"banned":0}),
            get_meta=AsyncMock(return_value=None), is_admin=AsyncMock(return_value=False),
            add_purchase=AsyncMock(return_value=1), execute=AsyncMock(), shown_username=lambda *_:"synthetic",
        )
        self.invoice=AsyncMock(side_effect=lambda *_:({"tg_id":OWNER,"banned":0},"qa:order"))
        module=ModuleType("terms_policy")
        module.accepted=AsyncMock(return_value=True)
        module.purchase_accepted=AsyncMock(return_value=True)
        select=nodes(Path("bot.py").read_text())
        parts=[select[k] for k in ("GuardMiddleware","_reply_block","cmd_start","on_pre_checkout","on_paid")]
        for part in parts:
            part.decorator_list=[]
        self.launcher=FreshPrivateStart(enabled=True)
        env=dict(BaseMiddleware=BaseMiddleware, Message=Message, CallbackQuery=CallbackQuery,
                 PreCheckoutQuery=PreCheckoutQuery, Bot=Bot, FSMContext=object, asyncio=asyncio,time=time,
                 Flow=SimpleNamespace(support_message=SimpleNamespace(state="support-fixture"),
                                      panel_search=SimpleNamespace(state="panel-fixture")),
                 _fresh_private_start=self.launcher, db=self.db, config=SimpleNamespace(is_owner_telegram=lambda _:False,OWNER_ID=OWNER),
                 recovery=SimpleNamespace(pending_for_local=AsyncMock(return_value=False)),sqlite3=sqlite3,
                 native_wallet=AsyncMock(return_value={}),sync_collectible_usernames=AsyncMock(),
                 sync_mtproto_verification=AsyncMock(),ClientError=ClientError,TimeoutError=TimeoutError,
                 economy=SimpleNamespace(WalletError=RuntimeError), _last_click={},
                 main_text=AsyncMock(return_value="existing legacy start"),main_kb=lambda:None,
                 invoice_account=self.invoice,validate_order=AsyncMock(return_value=None),
                 deliver_order=AsyncMock(return_value=(True,"test","fixture","existing receipt")),
                 kb=lambda *_:None,btn=lambda *_:None)
        exec(compile(ast.Module(body=parts,type_ignores=[]),"bot.py","exec"),env)
        self.patch=patch.dict(sys.modules,{"terms_policy":module})
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.dp=Dispatcher()
        self.dp.message.outer_middleware(env["GuardMiddleware"]())
        router=Router()
        router.message.register(env["on_paid"],F.successful_payment)
        router.message.register(env["cmd_start"],F.text.startswith("/start"))
        router.pre_checkout_query.register(env["on_pre_checkout"])
        self.dp.include_router(router)
        async def synthetic_ticket(uid):
            return ORIGIN+PATH+"#reg="+"a"*43
        self.proof=FreshLauncherProof(ORIGIN,self.launch_ready.is_set,synthetic_ticket)

    async def feed(self,kind,inner,*,proof=True):
        raw={"update_id":len(self.ui)+1,kind:inner}
        return await self.dp.feed_update(self.bot,Update.model_validate(raw),
            ledger_ready=self.ready,fresh_launcher_proof=self.proof if proof else None)

    async def command(self,text,**extra):
        return await self.feed("message",{"message_id":1,"date":WHEN,"chat":CHAT,"from":USER,
            "text":text,"entities":[{"type":"bot_command","offset":0,"length":6}],**extra})

    async def test_default_off_exact_command_preserves_legacy_and_normal_start_unchanged(self):
        self.launcher.enabled=False
        await self.command(COMMAND)
        self.assertEqual(self.ui[0][1]["text"],"existing legacy start")
        self.assertEqual(self.db.get_or_create_user.await_count,1)
        self.launcher.enabled=True
        await self.command("/start")
        self.assertEqual(self.ui[1][1]["text"],"existing legacy start")
        self.assertEqual(self.db.get_or_create_user.await_count,2)

    async def test_exact_enabled_before_legacy_and_ready_only(self):
        self.launch_ready.set()
        await self.command(COMMAND)
        await self.command(COMMAND)
        self.db.get_or_create_user.assert_not_awaited()
        self.assertEqual(len(self.ui),1)
        import json
        button=json.loads(self.ui[0][1]["reply_markup"])["inline_keyboard"][0][0]
        self.assertEqual(button["web_app"]["url"],ORIGIN+PATH+"#reg="+"a"*43)
        self.launch_ready.clear()
        self.launcher.last.clear()
        await self.command(COMMAND)
        self.db.get_or_create_user.assert_not_awaited()
        self.assertNotIn("reply_markup",self.ui[1][1])

    async def test_no_shadowing_variants_or_foreign_chat(self):
        self.launch_ready.set()
        await self.command("/start flygram_fresh extra")
        await self.command("/start flygram_fresh",entities=[])
        self.assertEqual([row[1]["text"] for row in self.ui],["existing legacy start","existing legacy start"])
        group=Message.model_validate({"message_id":1,"date":WHEN,"chat":{"id":-300,"type":"group"},
            "from":USER,"text":COMMAND,"entities":[{"type":"bot_command","offset":0,"length":6}]})
        self.assertFalse(await self.launcher.handle(group,self.proof))

    async def test_exact_actual_payment_handlers_still_run_under_launch_flag(self):
        self.launch_ready.set()
        specimen={"id":"check-fixture","currency":"XTR","from":USER,"total_amount":1,"invoice_payload":"qa:order"}
        await self.feed("pre_checkout_query",specimen)
        self.assertEqual(self.ui[0][0],"answerPreCheckoutQuery")
        self.assertEqual(self.ui[0][1]["ok"],"true")
        self.ready.clear()
        await self.feed("message",{"message_id":2,"date":WHEN,"chat":CHAT,"from":USER,
            "successful_payment":{"currency":"XTR","total_amount":1,"invoice_payload":"qa:order",
                                  "telegram_payment_charge_id":"fake-charge","provider_payment_charge_id":""}})
        self.assertEqual(self.ui[1][1]["text"],"existing receipt")
        self.db.add_purchase.assert_awaited_once()
        self.db.get_or_create_user.assert_not_awaited()
        self.assertEqual(self.invoice.await_count,2)
        self.assertEqual(self.launcher.last,{})

    async def test_proof_is_local_opt_in_exact_and_mounted(self):
        app=web.Application()
        env={"FLYGRAM_FRESH_START_ENABLED":"1","RAILWAY_PUBLIC_DOMAIN":"flygram.fixture.invalid"}
        self.assertIsNone(verified_proof(app,env))
        app[READY_KEY]=self.proof
        self.assertIsNone(verified_proof(app,env))
        async def local(request): return web.Response(text="fixture")
        app.router.add_get(PATH,local)
        self.assertIsNone(verified_proof(app,{}))
        self.assertIsNone(verified_proof(app,{**env,"RAILWAY_PUBLIC_DOMAIN":"elsewhere.fixture.invalid"}))
        self.assertIs(verified_proof(app,env),self.proof)

    def test_deployed_start_and_payment_source_anchors_unchanged(self):
        base=subprocess.check_output(["git","show","a96f1c1d41ca908e02d428121c555719e3b0c5e2:bot.py"],text=True)
        old,new=nodes(base),nodes(Path("bot.py").read_text())
        for symbol in ("cmd_start","on_startup","on_paid","on_pre_checkout","invoice_account","run_native_services","deliver_order"):
            self.assertEqual(ast.dump(old[symbol]),ast.dump(new[symbol]),symbol)
        source=Path("bot.py").read_text()
        self.assertEqual(source.count("await dp.start_polling("),1)
        self.assertIn("allowed_updates=dp.resolve_used_update_types()",source)
        self.assertIn("await bot.delete_webhook(drop_pending_updates=False)",source)
