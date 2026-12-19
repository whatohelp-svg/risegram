from contextlib import closing
from datetime import datetime, timezone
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
from unittest.mock import AsyncMock

from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
import psycopg
from fresh_ordinary_bridge import PrivateFreshBridge,ROOT
from fresh_ordinary_runtime import OldSealPair,FreshEnrollment,FreshNativeRegistrationBridge,mount
from fresh_number_fence import NumberBlock,FENCE,postgres_guard_rows,install_postgres,uninstall_postgres,install_sqlite
from fresh_private_start import PATH,READY_KEY
from test_fresh_composed_ordinary import ORIGIN,verification,sign
from test_fresh_number_fence import sqlite_schema

KEY=b"synthetic fixture fresh bridge independent secret"
BLOCK=NumberBlock("e"*32,"79869996000","79869996002")

class PairingTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_ack_and_committed_receipt_with_real_dual_fences(self):
        dsn=os.environ["FLYGRAM_QA_PG_DSN"]
        self.assertEqual(dsn,"postgresql://fixture:fixture-only@127.0.0.1:5432/flygram_fence_qa?sslmode=disable")
        with tempfile.TemporaryDirectory() as tmp:
            old_path=Path(tmp)/"fixture-old.sqlite3"
            with closing(sqlite3.connect(old_path)) as old,psycopg.connect(dsn,autocommit=True) as pg:
                sqlite_schema(old)
                install_sqlite(old,BLOCK)
                install_postgres(pg,BLOCK)
                try:
                    async def native_seal():
                        return (pg.execute("SELECT current_database()").fetchone()[0],
                          pg.execute(f"SELECT generation,low,high,digest FROM public.{FENCE}").fetchall(),
                          postgres_guard_rows(pg))
                    old_pair=OldSealPair(BLOCK,old_path,native_db="flygram_fence_qa",read_native=native_seal)
                    journal=FreshEnrollment(Path(tmp)/"fixture-fresh.sqlite3",BLOCK,"exact-terms-fixture")
                    bot=SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(
                        chat=SimpleNamespace(id=101,type="private"),message_id=17)))
                    now=[time.time()]
                    clock=lambda:now[0]
                    bridge=PrivateFreshBridge(journal,bot,KEY,clock=clock)
                    gated=OldSealPair(BLOCK,old_path,native_db="flygram_fence_qa",read_native=native_seal,
                                      bridge=FreshNativeRegistrationBridge(bridge.verify))
                    app=web.Application()
                    bridge.mount(app,old_pair)
                    mount(app,origin=ORIGIN,seals=gated,journal=journal,verify=verification(),clock=clock)
                    async with TestClient(TestServer(app)) as http:
                        async def native(path,fields,*,key=KEY,headers=None):
                            raw=json.dumps({"version":"1",**fields}).encode()
                            ts=str(int(clock()))
                            digest=hmac.new(key,ts.encode()+b"."+raw,hashlib.sha256).hexdigest()
                            return await http.post(ROOT+path,data=raw,headers={
                                "Content-Type":"application/json","X-Telesrv-Timestamp":ts,
                                "X-Telesrv-Signature":"sha256="+digest,**(headers or {}),
                            })
                        self.assertEqual((await http.get(PATH)).status,503)
                        self.assertEqual((await native("/readiness",{"generation":BLOCK.generation},key=b"legacy-fixture-key")).status,403)
                        self.assertEqual((await native("/readiness",{"generation":"old"})).status,403)
                        self.assertEqual((await native("/readiness",{"generation":BLOCK.generation})).status,200)
                        self.assertEqual((await native("/readiness",{"generation":BLOCK.generation})).status,409)
                        self.assertTrue(await app[READY_KEY].ready())
                        invitation=await app[READY_KEY].invite(101)
                        self.assertIsNotNone(invitation)
                        consent=await http.post(PATH,headers={"Origin":ORIGIN},json={
                            "init_data":sign(101),"nonce":invitation.split("#reg=")[1],"consent":True})
                        self.assertEqual(await consent.json(),{"ok":True,"phone":"+"+BLOCK.low})
                        expiration=datetime.fromtimestamp(clock()+90,timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                        delivery={"purpose":"login_sms","channel":"sms","recipient":"+"+BLOCK.low,
                                  "delivery_id":"synthetic-1","code":"000987","expires_at":expiration,"expires_in":90}
                        headers={"Idempotency-Key":"synthetic-1"}
                        self.assertEqual((await native("/native-delivery",delivery,key=b"wrong-test-key",headers=headers)).status,403)
                        a=await native("/native-delivery",delivery,headers=headers)
                        self.assertEqual(a.status,200)
                        result=await a.json()
                        self.assertNotIn("000987",str(result))
                        _,generation,grant,delivery_id=result["message_id"].split(".")
                        self.assertEqual((generation,delivery_id),(BLOCK.generation,"synthetic-1"))
                        self.assertEqual(bot.send_message.await_args.args[0],101)
                        self.assertEqual((await native("/native-delivery",delivery,headers=headers)).status,409)
                        receipt={"generation":generation,"grant_id":grant,"delivery_id":delivery_id,
                                 "phone":BLOCK.low,"native_user_id":9876543211}
                        self.assertEqual((await native("/completion",{**receipt,"auth_key_id":12})).status,403)
                        self.assertEqual((await native("/completion",{**receipt,"delivery_id":"unissued"})).status,409)
                        self.assertEqual((await native("/completion",receipt)).status,200)
                        self.assertEqual((await native("/completion",receipt)).status,200)
                        self.assertEqual((await native("/completion",{**receipt,"native_user_id":7})).status,409)

                        # Next private user still needs a true acknowledgement; an ambiguous
                        # send may not create a tuple, be replayed, or acquire a completion.
                        invitation2=await app[READY_KEY].invite(102)
                        r=await http.post(PATH,headers={"Origin":ORIGIN},json={"init_data":sign(102),
                            "nonce":invitation2.split("#reg=")[1],"consent":True})
                        self.assertEqual(r.status,200)
                        phone2=(await r.json())["phone"]
                        bot.send_message.side_effect=TimeoutError
                        delivery2={**delivery,"delivery_id":"synthetic-2","recipient":phone2}
                        hdr2={"Idempotency-Key":"synthetic-2"}
                        self.assertEqual((await native("/native-delivery",delivery2,headers=hdr2)).status,503)
                        self.assertEqual((await native("/native-delivery",delivery2,headers=hdr2)).status,409)
                        self.assertEqual(bot.send_message.await_count,2)
                        now[0]+=40
                        self.assertFalse(await app[READY_KEY].ready())
                        self.assertEqual((await http.get(PATH)).status,503)
                        restarted=PrivateFreshBridge(journal,bot,KEY,clock=clock)
                        self.assertFalse(await restarted.verify(BLOCK.generation))
                        self.assertFalse(restarted._beat(int(clock())-40))
                        self.assertIsNone(restarted._reserve("synthetic-2",phone2[1:],int(clock())+60))
                    with closing(journal.conn()) as c:
                        self.assertEqual(c.execute("SELECT native_user_id FROM bridge_completion").fetchall(),[(9876543211,)])
                        self.assertEqual(c.execute("SELECT count(*) FROM bridge_delivery WHERE state='uncertain'").fetchone(),(1,))
                    self.assertNotIn(b"000987",journal.path.read_bytes())
                    self.assertEqual(old.execute("SELECT count(*) FROM users").fetchone(),(0,))
                finally:
                    uninstall_postgres(pg,BLOCK,never_issued=True) # no actual native user in this fixture
