import asyncio
import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import time
import unittest
from urllib.parse import urlencode

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from fresh_ordinary_signup import SIGNUP, FreshOrdinaryJournal, mount_registration_fixture
from test_fresh_owner_miniapp import ORIGIN, TOKEN, verify

FIXTURE_ONE="99990000001"
FIXTURE_TWO="99990000002"

def signed(uid, *, launch="flygram_fresh_register", stamp=None):
    fields={"user":json.dumps({"id":uid}),"start_param":launch,
            "auth_date":str(int(time.time()) if stamp is None else stamp)}
    secret=hmac.new(b"WebAppData",TOKEN.encode(),hashlib.sha256).digest()
    check="\n".join(f"{k}={v}" for k,v in sorted(fields.items()))
    fields["hash"]=hmac.new(secret,check.encode(),hashlib.sha256).hexdigest()
    return urlencode(fields)

class TestFreshOrdinary(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.db=Path(t.name)/"fresh-ordinary.sqlite3"
        self.old=Path(t.name)/"fixture-previous.sqlite3"
        self.old.write_bytes(b"synthetic old ledger is fully outside fresh scope")
        self.journal=FreshOrdinaryJournal(self.db,generation="fresh-fixture",terms="current-exact-doc")
        self.journal.provision_fixture_range([FIXTURE_ONE,FIXTURE_TWO])
        self.private={101,102}
        async def verify_private(uid):
            return uid in self.private
        app=web.Application(client_max_size=16384)
        mount_registration_fixture(app,self.journal,origin=ORIGIN,verify_telegram=verify,verify_private=verify_private)
        self.client=TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def signup(self,uid,*,consent=True,data=None,**extra):
        return await self.client.post(SIGNUP,headers={"Origin":ORIGIN},json={
            "init_data":signed(uid) if data is None else data,"consent":consent,**extra})

    async def test_exact_telegram_owner_receives_allocated_fresh_number(self):
        first=await self.signup(101)
        self.assertEqual(first.status,200)
        self.assertEqual(await first.json(),{"ok":True,"phone":"+"+FIXTURE_ONE})
        self.assertEqual((await self.signup(101)).status,409)
        second=await self.signup(102)
        self.assertEqual(await second.json(),{"ok":True,"phone":"+"+FIXTURE_TWO})
        self.assertIsNone(await self.journal.authorize_delivery("old",FIXTURE_ONE,"old-id",int(time.time())))
        self.assertIsNone(await self.journal.authorize_delivery("fresh-fixture","99990000000","foreign",int(time.time())))
        self.assertEqual(await self.journal.authorize_delivery("fresh-fixture",FIXTURE_TWO,"sms-1",int(time.time())),102)
        restarted=FreshOrdinaryJournal(self.db,generation="fresh-fixture",terms="current-exact-doc")
        self.assertIsNone(await restarted.authorize_delivery("fresh-fixture",FIXTURE_TWO,"sms-1",int(time.time())))
        self.assertEqual(await restarted.authorize_delivery("fresh-fixture",FIXTURE_ONE,"sms-2",int(time.time())),101)
        self.assertEqual(self.old.read_bytes(),b"synthetic old ledger is fully outside fresh scope")

    async def test_refuses_forged_owner_missing_consent_and_missing_private_access(self):
        for uid,opts in [(103,{}),(101,{"consent":False}),(101,{"phone":"+79860000000"}),
                         (101,{"data":signed(101, launch="another-mini-app")}),
                         (101,{"data":signed(101, stamp=int(time.time())-120)}),
                         (101,{"data":signed(101).replace("%20101","%20102") + "&hash=bad"})]:
            self.assertEqual((await self.signup(uid,**opts)).status,403)
        self.assertIsNone(await self.journal.authorize_delivery("fresh-fixture",FIXTURE_ONE,"sms-3",int(time.time())))

    async def test_racing_duplicate_acceptance_and_finite_number_pool(self):
        replies=await asyncio.gather(self.signup(101),self.signup(101),self.signup(102))
        self.assertEqual(sorted(r.status for r in replies),[200,200,409])
        self.private.add(104)
        self.assertEqual((await self.signup(104)).status,409)
