import ast
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from urllib.parse import parse_qsl, urlencode

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg

from fresh_number_fence import NumberBlock,FENCE,install_sqlite,install_postgres,uninstall_postgres,postgres_guard_rows
from fresh_private_start import PATH,READY_KEY,verified_proof
from fresh_ordinary_runtime import FreshEnrollment,OldSealPair,mount,install_if_enabled,configured_canary
from test_fresh_number_fence import sqlite_schema

BLOCK=NumberBlock("a"*32,"79869998000","79869998002")
ORIGIN="https://flygram.fixture.invalid"
TOKEN="100:synthetic-fixture-only"

def verification():
    node=next(n for n in ast.parse(Path("api.py").read_text()).body
              if isinstance(n,ast.FunctionDef) and n.name=="_miniapp_telegram_id")
    scope=dict(config=SimpleNamespace(BOT_TOKEN=TOKEN),time=time,hmac=hmac,hashlib=hashlib,
               json=json,parse_qsl=parse_qsl)
    exec(compile(ast.Module(body=[node],type_ignores=[]),"api.py","exec"),scope)
    return scope[node.name]

def sign(uid):
    attach={"user":json.dumps({"id":uid}),"auth_date":str(int(time.time())),"query_id":f"synthetic-{uid}"}
    data="\n".join(f"{k}={v}" for k,v in sorted(attach.items()))
    key=hmac.digest(b"WebAppData",TOKEN.encode(),"sha256")
    attach["hash"]=hmac.digest(key,data.encode(),"sha256").hex()
    return urlencode(attach)

class CompositionTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_real_native_bridge_never_mounts_when_flag_enabled(self):
        a=web.Application()
        self.assertFalse(await install_if_enabled(a,old_path="not-even-opened",verify=verification(),
                            terms="qa",env={"FLYGRAM_FRESH_START_ENABLED":"1"}))
        self.assertFalse(list(a.router.routes()))

    async def test_private_launch_and_terms_require_both_real_fences_and_actor(self):
        with tempfile.TemporaryDirectory() as folder:
            dsn=os.environ["FLYGRAM_QA_PG_DSN"]
            self.assertEqual(dsn,"postgresql://fixture:fixture-only@127.0.0.1:5432/flygram_fence_qa?sslmode=disable")
            path=Path(folder)/"incumbent-fixture.sqlite3"
            old=sqlite3.connect(path)
            self.addCleanup(old.close)
            sqlite_schema(old)
            with psycopg.connect(dsn,autocommit=True) as pg:
                async def read_pg():
                    try:
                        return (pg.execute("SELECT current_database()").fetchone()[0],
                                pg.execute(f"SELECT generation,low,high,digest FROM public.{FENCE}").fetchall(),
                                postgres_guard_rows(pg))
                    except psycopg.Error:
                        return "",[],[]
                proof=OldSealPair(BLOCK,path,native_db="flygram_fence_qa",read_native=read_pg)
                self.assertFalse(await proof.valid())
                install_sqlite(old,BLOCK)
                self.assertFalse(await proof.valid())
                install_postgres(pg,BLOCK)
                try:
                    self.assertTrue(await proof.valid())
                    journal=FreshEnrollment(Path(folder)/"new.sqlite3",BLOCK,"qa-exact-current-terms",canary_actor=101)
                    app=web.Application()
                    mount(app,origin=ORIGIN,seals=proof,journal=journal,verify=verification())
                    proof_obj=verified_proof(app,{"FLYGRAM_FRESH_START_ENABLED":"1",
                                                "RAILWAY_PUBLIC_DOMAIN":"flygram.fixture.invalid"})
                    self.assertIs(proof_obj,app[READY_KEY])
                    self.assertTrue(await proof_obj.ready())
                    invite=await proof_obj.invite(101)
                    token=invite.split("#reg=")[1]
                    async with TestClient(TestServer(app)) as http:
                        async def attempt(uid,yes=True):
                            return await http.post(PATH,headers={"Origin":ORIGIN},json={
                                "nonce":token,"consent":yes,"init_data":sign(uid)})
                        self.assertEqual((await attempt(101,False)).status,403)
                        self.assertIsNone(await proof_obj.invite(102))
                        self.assertEqual((await attempt(102)).status,403)
                        accepted=await attempt(101)
                        self.assertEqual(await accepted.json(),{"ok":True,"phone":"+"+BLOCK.low})
                        self.assertEqual((await attempt(101)).status,409)
                        self.assertEqual(journal.grant_for_native_delivery(canonical_phone=BLOCK.low,verified_generation=BLOCK.generation),101)
                        self.assertIsNone(journal.grant_for_native_delivery(canonical_phone=BLOCK.low,verified_generation="old"))
                        self.assertEqual(old.execute("SELECT count(*) FROM users").fetchone(),(0,))
                        old.execute(f"DROP TRIGGER {FENCE}_users_ins")
                        old.commit()
                        self.assertFalse(await proof_obj.ready())
                        self.assertIsNone(await proof_obj.invite(101))
                        self.assertEqual((await attempt(101)).status,503)
                finally:
                    # No native number was issued in this fixture. All rows are disposed afterwards.
                    uninstall_postgres(pg,BLOCK,never_issued=True)

    async def test_missing_actor_and_noncanonical_id_fail_before_mount(self):
        from unittest.mock import AsyncMock
        for raw in ("", "0", "-101", "0101", " 101", "9223372036854775808", "١٠١"):
            env={"FLYGRAM_FRESH_START_ENABLED":"1","FLYGRAM_FRESH_CANARY_TELEGRAM_ID":raw}
            self.assertIsNone(configured_canary(env))
            app=web.Application()
            bot=AsyncMock()
            self.assertFalse(await install_if_enabled(app,old_path="never-opened",verify=verification(),
                            terms="qa",bot=bot,env=env))
            self.assertNotIn(READY_KEY,app)
            bot.get_me.assert_not_called()
        self.assertEqual(configured_canary({"FLYGRAM_FRESH_CANARY_TELEGRAM_ID":"101"}),101)

    async def test_journal_cannot_rebind_to_different_actor_after_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"scope.sqlite3"
            FreshEnrollment(path,BLOCK,"qa",canary_actor=101)
            with self.assertRaises(ValueError):
                FreshEnrollment(path,BLOCK,"qa",canary_actor=102)
            self.assertIsNotNone(FreshEnrollment(path,BLOCK,"qa",canary_actor=101).invite(101,1))
