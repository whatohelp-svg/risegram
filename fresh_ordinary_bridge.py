"""Isolated fresh same-bot OTP and committed receipt bridge; no update consumer."""
from contextlib import closing
import asyncio
import datetime
import hashlib
import hmac
import json
import re
import time

from aiohttp import web

ROOT="/internal/flygram-fresh-ordinary/v1"
HEADERS={"Cache-Control":"no-store"}
DELIVERY=re.compile(r"[A-Za-z0-9_-]{1,128}")
GRANT=re.compile(r"[0-9a-f]{64}")
PHONE=re.compile(r"7986[0-9]{7}")


class PrivateFreshBridge:
    def __init__(self,journal,bot,key,*,clock=time.time):
        self.journal,self.bot,self.key,self.clock=journal,bot,key,clock
        self.generation=journal.block.generation
        self.boot=int(clock())
        self.last=0
        with closing(journal.conn()) as c,c:
            journal.check(c)
            c.executescript("""
              CREATE TABLE IF NOT EXISTS bridge_heartbeat(slot INTEGER PRIMARY KEY CHECK(slot=1), latest INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS bridge_delivery(
                delivery TEXT PRIMARY KEY, grant_id TEXT NOT NULL, phone TEXT NOT NULL, actor INTEGER NOT NULL,
                expiry INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('sending','sent','uncertain')),
                bot_message_id INTEGER);
              CREATE TABLE IF NOT EXISTS bridge_completion(
                grant_id TEXT PRIMARY KEY, delivery TEXT UNIQUE NOT NULL, phone TEXT UNIQUE NOT NULL,
                actor INTEGER NOT NULL UNIQUE,native_user_id INTEGER NOT NULL UNIQUE);
            """)

    async def verify(self,generation):
        now=self.clock()
        return generation==self.generation and self.last>=self.boot and 0<=now-self.last<=35

    def _beat(self,stamp):
        with closing(self.journal.conn()) as c,c:
            c.execute("BEGIN IMMEDIATE")
            self.journal.check(c)
            previous=c.execute("SELECT latest FROM bridge_heartbeat WHERE slot=1").fetchone()
            if stamp<self.boot or (previous and previous[0]>=stamp):
                return False
            c.execute("INSERT INTO bridge_heartbeat VALUES(1,?) ON CONFLICT(slot) DO UPDATE SET latest=excluded.latest",(stamp,))
            return True

    def _reserve(self,identity,phone,expiry):
        with closing(self.journal.conn()) as c,c:
            c.execute("BEGIN IMMEDIATE")
            self.journal.check(c)
            row=c.execute("SELECT actor,launch_digest FROM grant WHERE number=? AND terms=?",
                          (phone,self.journal.terms)).fetchone()
            if not row or not GRANT.fullmatch(row[1]):
                return None
            actor,grant=row
            if c.execute("SELECT 1 FROM bridge_completion WHERE grant_id=?",(grant,)).fetchone():
                return None
            saved=c.execute("INSERT OR IGNORE INTO bridge_delivery VALUES (?,?,?,?,?,'sending',NULL)",
                            (identity,grant,phone,actor,expiry)).rowcount
            return (actor,grant) if saved==1 else None

    def _sent(self,identity,grant,actor,message):
        with closing(self.journal.conn()) as c,c:
            c.execute("BEGIN IMMEDIATE")
            self.journal.check(c)
            return c.execute("UPDATE bridge_delivery SET state='sent',bot_message_id=? WHERE "
              "delivery=? AND grant_id=? AND actor=? AND state='sending' AND expiry>?",
              (message,identity,grant,actor,int(self.clock()))).rowcount==1

    def _uncertain(self,identity):
        with closing(self.journal.conn()) as c,c:
            self.journal.check(c)
            c.execute("UPDATE bridge_delivery SET state='uncertain' WHERE delivery=? AND state='sending'",(identity,))

    def _commit(self,grant,identity,phone,native):
        with closing(self.journal.conn()) as c,c:
            c.execute("BEGIN IMMEDIATE")
            self.journal.check(c)
            row=c.execute("""SELECT g.actor FROM grant g JOIN bridge_delivery d
                  ON d.grant_id=g.launch_digest AND d.phone=g.number AND d.actor=g.actor
                WHERE d.delivery=? AND g.launch_digest=? AND g.number=? AND g.terms=?
                  AND d.state='sent' AND d.bot_message_id IS NOT NULL""",
                (identity,grant,phone,self.journal.terms)).fetchone()
            if not row:
                return False
            exact=(grant,identity,phone,row[0],native)
            prior=c.execute("SELECT grant_id,delivery,phone,actor,native_user_id FROM bridge_completion WHERE grant_id=?",
                           (grant,)).fetchone()
            if prior:
                return prior==exact
            return c.execute("INSERT OR IGNORE INTO bridge_completion VALUES(?,?,?,?,?)",exact).rowcount==1

    async def _signed(self,request):
        if request.content_type!="application/json":
            raise ValueError
        stamp=request.headers.get("X-Telesrv-Timestamp","")
        signature=request.headers.get("X-Telesrv-Signature","")
        if (not re.fullmatch(r"[0-9]{1,12}",stamp) or not 0<=self.clock()-int(stamp)<=60
                or not re.fullmatch(r"sha256=[0-9a-f]{64}",signature)):
            raise ValueError
        raw=bytearray()
        async for chunk in request.content.iter_chunked(2048):
            raw.extend(chunk)
            if len(raw)>12000:
                raise ValueError
        expected="sha256="+hmac.new(self.key,stamp.encode()+b"."+raw,hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature,expected):
            raise ValueError
        data=json.loads(raw)
        if type(data) is not dict or data.get("version")!="1":
            raise ValueError
        return data,int(stamp)

    def mount(self,app,seals):
        def result(s,**content):
            return web.json_response(content,status=s,headers=HEADERS)

        async def heartbeat(request):
            try:
                data,stamp=await self._signed(request)
                if set(data)!={"version","generation"} or data["generation"]!=self.generation or not await seals.valid():
                    return result(403,ok=False)
                if not await asyncio.to_thread(self._beat,stamp):
                    return result(409,ok=False)
                self.last=stamp
                return result(200,ok=True)
            except Exception:
                return result(403,ok=False)

        async def deliver(request):
            identity=None
            try:
                data,_=await self._signed(request)
                if not await self.verify(self.generation) or not await seals.valid():
                    return result(503,accepted=False,retryable=False)
                if (data.get("purpose"),data.get("channel"))!=("login_sms","sms"):
                    return result(403,accepted=False,retryable=False)
                identity,recipient,code=(data[k] for k in ("delivery_id","recipient","code"))
                if not all(isinstance(x,str) for x in (identity,recipient,code)):
                    raise ValueError
                phone=recipient.removeprefix("+")
                if (not PHONE.fullmatch(phone) or not DELIVERY.fullmatch(identity)
                        or identity!=request.headers.get("Idempotency-Key")
                        or not re.fullmatch(r"[0-9]{4,16}",code)):
                    raise ValueError
                expiry_text=data["expires_at"]
                if not isinstance(expiry_text,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",expiry_text):
                    raise ValueError
                expiry=int(datetime.datetime.fromisoformat(expiry_text).timestamp())
                if (type(data["expires_in"]) is not int or data["expires_in"]<1
                        or not 0<expiry-self.clock()<=600):
                    raise ValueError
                matched=await asyncio.to_thread(self._reserve,identity,phone,expiry)
                if not matched:
                    return result(409,accepted=False,retryable=False)
            except Exception:
                return result(403,accepted=False,retryable=False)
            actor,grant=matched
            try:
                message=await self.bot.send_message(actor,"Одноразовый код FlyGram: "+code+
                    ". Никому его не сообщайте.",protect_content=True,request_timeout=5)
                if (message.chat.id!=actor or message.chat.type!="private" or message.message_id<=0
                        or not await asyncio.to_thread(self._sent,identity,grant,actor,message.message_id)):
                    raise ValueError
            except Exception:
                try:
                    await asyncio.to_thread(self._uncertain,identity)
                except Exception:
                    pass
                return result(503,accepted=False,retryable=False)
            return result(200,accepted=True,message_id=f"fg1.{self.generation}.{grant}.{identity}")

        async def completion(request):
            try:
                data,_=await self._signed(request)
                if (set(data)!={"version","generation","grant_id","delivery_id","phone","native_user_id"}
                        or data["generation"]!=self.generation or not await self.verify(self.generation)
                        or not await seals.valid() or not isinstance(data["grant_id"],str)
                        or not isinstance(data["delivery_id"],str) or not isinstance(data["phone"],str)
                        or not GRANT.fullmatch(data["grant_id"])
                        or not DELIVERY.fullmatch(data["delivery_id"]) or not PHONE.fullmatch(data["phone"])
                        or type(data["native_user_id"]) is not int or not 0<data["native_user_id"]<2**63):
                    return result(403,ok=False)
                accepted=await asyncio.to_thread(self._commit,data["grant_id"],data["delivery_id"],data["phone"],data["native_user_id"])
                return result(200,ok=True) if accepted else result(409,ok=False)
            except Exception:
                return result(403,ok=False)
        app.router.add_post(ROOT+"/native-delivery",deliver)
        app.router.add_post(ROOT+"/readiness",heartbeat)
        app.router.add_post(ROOT+"/completion",completion)
