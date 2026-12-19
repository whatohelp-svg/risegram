"""Local-only QA bridge for an actual MTProto executable client and synthetic OTP."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re

import psycopg
from aiohttp import ClientSession, web
from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer

from fresh_owner_journal import INGRESS
from fresh_owner_miniapp import PATH
from test_fresh_owner_boot_integration import make_isolated_app
from test_fresh_owner_miniapp import ORIGIN, OWNER, TOKEN, signed


async def database_ready():
    dsn = os.environ["FLYGRAM_QA_PG_DSN"]
    if dsn != "postgresql://flyqa:synthetic-only@127.0.0.1:5432/flygram_fresh_qa?sslmode=disable":
        raise ValueError("synthetic fixture database must be loopback and exact")
    async with await psycopg.AsyncConnection.connect(dsn) as conn:
        ready = await (await conn.execute("""
            SELECT current_database(), to_regclass('public.users') IS NOT NULL,
                   to_regclass('public.schema_migrations') IS NOT NULL, realm
            FROM flygram_qa.realm
        """)).fetchone()
        if ready != ("flygram_fresh_qa", True, True, "fresh-42"):
            return False
        return await (await conn.execute(
            "SELECT count(*), bool_and(NOT dirty) FROM public.schema_migrations"
        )).fetchone() == (1, True)


async def main(portfile, journal):
    calls = []
    origin = [None]
    ready = asyncio.Event()

    async def fake_bot(request):
        form=dict(await request.post())
        if form.get("chat_id") != str(OWNER) or len(calls)>=2:
            return web.json_response({"ok":False,"error_code":403,"description":"fixture denied"},status=403)
        calls.append(form)
        return web.json_response({"ok": True, "result": {
            "message_id":len(calls), "date":1700000000, "chat":{"id":OWNER,"type":"private"},
            "text":form["text"],
        }})

    bot_app=web.Application()
    bot_app.router.add_post("/bot"+TOKEN+"/sendMessage",fake_bot)
    bot_runner=web.AppRunner(bot_app,access_log=None)
    await bot_runner.setup()
    botsite=web.TCPSite(bot_runner,"127.0.0.1",0)
    await botsite.start()
    bot_client=Bot(TOKEN,session=AiohttpSession(api=TelegramAPIServer.from_base(
        f"http://127.0.0.1:{bot_runner.addresses[0][1]}",is_local=True)))
    app=make_isolated_app(ready,journal,enabled=True,supplied_realm="fresh-42",bot=bot_client)

    @web.middleware
    async def pg_gate(request, handler):
        if request.path==INGRESS:
            if await database_ready():
                ready.set()
            else:
                ready.clear()
        return await handler(request)
    app.middlewares.insert(0,pg_gate)

    async def finish(request):
        # Host/route exists only on QA loopback and can return only synthetic OTP.
        if not ready.is_set() or len(calls)!=1:
            return web.Response(status=409)
        invite=json.loads(calls[0]["reply_markup"])["inline_keyboard"][0][0]["web_app"]["url"]
        challenge=invite.split("#c=",1)[1]
        async with ClientSession() as http:
            request_data={"init_data":signed(),"challenge":challenge,"consent":False}
            async with http.post(origin[0]+PATH,json=request_data,headers={"Origin":ORIGIN}) as denied:
                if denied.status!=403 or len(calls)!=1:
                    return web.Response(status=409)
            request_data["consent"]=True
            async with http.post(origin[0]+PATH,json=request_data,headers={"Origin":ORIGIN}) as approved:
                if approved.status!=200 or len(calls)!=2:
                    return web.Response(status=409)
        code=re.search(r"код входа FlyGram: ([0-9]{4,16})\.",calls[1]["text"])
        if not code or code[1] in calls[0]["text"]:
            return web.Response(status=409)
        return web.Response(text=code[1])
    app.router.add_post("/fixture-complete-consent",finish)
    runner=web.AppRunner(app,access_log=None)
    await runner.setup()
    server=web.TCPSite(runner,"127.0.0.1",0)
    await server.start()
    origin[0]=f"http://127.0.0.1:{runner.addresses[0][1]}"
    portfile.write_text(origin[0])
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await bot_client.session.close()
        await bot_runner.cleanup()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("address_output",type=Path)
    parser.add_argument("journal",type=Path)
    args=parser.parse_args()
    asyncio.run(main(args.address_output,args.journal))
