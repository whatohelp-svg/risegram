"""Default-off composition for the existing API and Telegram poller.

No native code delivery or account-link completion is manufactured here.
"""
import asyncio
from contextlib import closing
from dataclasses import dataclass
from typing import Awaitable, Callable
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qs

from aiohttp import web
import psycopg
from psycopg.conninfo import conninfo_to_dict

from fresh_number_fence import FENCE, NumberBlock, SQLITE_TABLES, PG_TABLES
from fresh_number_fence import catalog_digest, sqlite_guard_rows, postgres_guard_rows
from fresh_private_start import FreshLauncherProof, PATH, READY_KEY

NATIVE_BRIDGE_KEY = "flygram_fresh_native_registration_bridge"

@dataclass(frozen=True)
class FreshNativeRegistrationBridge:
    # Must check independently signed readiness for the fresh OTP transport
    # and post-signup binding receipt path (native actor + consumed grant).
    verify: Callable[[str], Awaitable[bool]]

CACHE = {"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
         "X-Content-Type-Options":"nosniff"}
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
HOST = re.compile(r"[a-z0-9]+(?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9]+(?:[a-z0-9-]*[a-z0-9])?)+")
FORM = """<!doctype html><html lang=ru><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Новая регистрация FlyGram</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<h1>Новая регистрация FlyGram</h1><p><a href="/terms">Условия использования</a></p>
<form><label><input id=accept type=checkbox required> Принимаю условия</label>
<button>Получить внутренний номер FlyGram</button></form><p id=result role=status></p>
<script src="/fresh-signup/v1/form.js" defer></script></html>"""
SCRIPT = """document.querySelector('form').addEventListener('submit', async e => {
  e.preventDefault();
  const message = document.getElementById('result');
  const button=e.currentTarget.querySelector('button');
  button.disabled=true;
  const nonce = new URLSearchParams(location.hash.slice(1)).get('reg');
  try{
    const r=await fetch('/fresh-signup/v1', {method:'POST',credentials:'omit',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({nonce,consent:document.getElementById('accept').checked,
      init_data:window.Telegram?.WebApp?.initData||''})});
    const data=await r.json();
    message.textContent=r.ok?'Ваш внутренний номер FlyGram: '+data.phone:'Регистрация недоступна. Откройте новую ссылку в личном чате с ботом.';
  }catch(_){message.textContent='Нет подтверждения регистрации.';}
});"""


class OldSealPair:
    def __init__(self, block, sqlite_path, *, native_db, read_native, bridge=None):
        self.block, self.sqlite_path, self.native_db, self.read_native = block, sqlite_path, native_db, read_native
        self.expected=(block.generation,block.low,block.high)
        self.bridge=bridge

    def _sqlite_ok(self):
        url=self.sqlite_path.resolve(strict=True).as_uri()+"?mode=ro"
        with closing(sqlite3.connect(url,uri=True,timeout=1)) as c:
            c.execute("PRAGMA query_only=ON")
            c.execute("BEGIN")
            rows=c.execute(f"SELECT generation,low,high,digest FROM {FENCE}").fetchall()
            catalog=sqlite_guard_rows(c)
            names={f"{FENCE}_{table}_{kind}" for table in SQLITE_TABLES for kind in ("ins","upd")}
            return rows==[(*self.expected,catalog_digest(catalog))] and {name for name,_ in catalog}==names

    async def valid(self):
        try:
            if not await asyncio.to_thread(self._sqlite_ok):
                return False
            db,rows,catalog=await self.read_native()
            return ((self.bridge is None or await self.bridge.verify(self.block.generation) is True)
                and db==self.native_db and db!="flygram_fresh" and
                {name for name,_ in catalog}==set(PG_TABLES) and
                rows==[(*self.expected,catalog_digest(catalog))])
        except (OSError,sqlite3.Error,psycopg.Error,TypeError,ValueError):
            return False


class FreshEnrollment:
    def __init__(self,path,block,terms,*,canary_actor):
        if type(canary_actor) is not int or not 0<canary_actor<2**63:
            raise ValueError("explicit verified canary actor required")
        self.canary_actor=canary_actor
        if path.is_symlink():raise ValueError("unexpected journal symlink")
        self.path,self.block,self.terms=path,block,terms
        self.identity=(block.generation,block.low,block.high,terms)
        with closing(self.conn()) as c,c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS realm (slot INTEGER PRIMARY KEY CHECK(slot=1),
              gen TEXT NOT NULL, low TEXT NOT NULL, high TEXT NOT NULL, terms TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS invite (actor INTEGER PRIMARY KEY,
              digest TEXT NOT NULL UNIQUE, expiry INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS grant (actor INTEGER PRIMARY KEY, number TEXT NOT NULL UNIQUE,
              launch_digest TEXT NOT NULL UNIQUE, terms TEXT NOT NULL, accepted INTEGER NOT NULL);
            """)
            c.execute("BEGIN IMMEDIATE")
            c.execute("CREATE TABLE IF NOT EXISTS canary_actor(slot INTEGER PRIMARY KEY CHECK(slot=1), actor INTEGER NOT NULL)")
            c.execute("INSERT OR IGNORE INTO canary_actor VALUES (1,?)",(self.canary_actor,))
            c.execute("INSERT OR IGNORE INTO realm VALUES (1,?,?,?,?)",self.identity)
            self.check(c)

    def conn(self):
        if self.path.is_symlink():raise ValueError("unexpected journal symlink")
        return sqlite3.connect(self.path,timeout=2)

    def check(self,c):
        if c.execute("SELECT actor FROM canary_actor WHERE slot=1").fetchone()!=(self.canary_actor,):
            raise ValueError("fresh journal actor scope mismatch")
        if c.execute("SELECT 1 FROM grant WHERE actor!=? LIMIT 1",(self.canary_actor,)).fetchone():
            raise ValueError("fresh journal contains non-canary grant")
        if c.execute("SELECT gen,low,high,terms FROM realm WHERE slot=1").fetchone()!=self.identity:
            raise ValueError("fresh journal realm mismatch")

    def invite(self,actor,now):
        if type(actor) is not int or actor!=self.canary_actor:
            return None
        nonce=secrets.token_urlsafe(32)
        with closing(self.conn()) as c,c:
            c.execute("BEGIN IMMEDIATE")
            self.check(c)
            c.execute("DELETE FROM invite WHERE expiry<?",(now,))
            digest=hashlib.sha256(nonce.encode()).hexdigest()
            c.execute("INSERT INTO invite VALUES (?,?,?) ON CONFLICT(actor) DO UPDATE SET digest=excluded.digest,expiry=excluded.expiry",
                      (actor,digest,now+120))
        return nonce

    def accept(self,actor,nonce,launch,now):
        if type(actor) is not int or actor!=self.canary_actor:
            return None
        with closing(self.conn()) as c,c:
            c.execute("BEGIN IMMEDIATE")
            self.check(c)
            digest=hashlib.sha256(nonce.encode()).hexdigest()
            found=c.execute("DELETE FROM invite WHERE actor=? AND digest=? AND expiry>? RETURNING actor",
                            (actor,digest,now)).fetchone()
            if not found:return None
            prior=c.execute("SELECT number FROM grant WHERE actor=? AND terms=?",(actor,self.terms)).fetchone()
            if prior:return prior[0]
            greatest=c.execute("SELECT max(number) FROM grant").fetchone()[0]
            candidate=self.block.low if greatest is None else str(int(greatest)+1)
            if not self.block.low<=candidate<=self.block.high:return None
            c.execute("INSERT INTO grant VALUES (?,?,?,?,?)",(actor,candidate,launch,self.terms,now))
            return candidate

    def grant_for_native_delivery(self, *, canonical_phone, verified_generation):
        """Exact trusted callback seam; no public route, no OTP, no native ID binding."""
        if verified_generation!=self.block.generation or not re.fullmatch(r"7986[0-9]{7}",canonical_phone):
            return None
        with closing(self.conn()) as c:
            self.check(c)
            row=c.execute("SELECT actor FROM grant WHERE number=? AND terms=?",(canonical_phone,self.terms)).fetchone()
            return row[0] if row else None


def mount(app, *, origin, seals, journal, verify, clock=time.time):
    async def private_invite(uid):
        if type(uid) is not int or uid!=journal.canary_actor or not await seals.valid():
            return None
        nonce=await asyncio.to_thread(journal.invite,uid,int(clock()))
        return origin+PATH+"#reg="+nonce if nonce else None

    async def registration(request):
        def answer(status,**data):return web.json_response(data,status=status,headers=CACHE)
        if request.headers.get("Origin")!=origin or request.content_type!="application/json":
            return answer(403,ok=False)
        try:
            raw_body=bytearray()
            async for chunk in request.content.iter_chunked(2048):
                raw_body.extend(chunk)
                if len(raw_body)>10000:return answer(413,ok=False)
            data=json.loads(raw_body)
            if (not isinstance(data,dict) or set(data)!={"init_data","nonce","consent"}
                    or data["consent"] is not True or not isinstance(data["nonce"],str)
                    or not TOKEN.fullmatch(data["nonce"]) or not isinstance(data["init_data"],str)):
                return answer(403,ok=False)
            raw=data["init_data"]
            uid=verify(raw)
            if type(uid) is not int or uid!=journal.canary_actor:
                return answer(403,ok=False)
            fields=parse_qs(raw,strict_parsing=True,max_num_fields=64)
            now=clock()
            # Inline Telegram Mini App launch signs query_id. Neither initData alone nor a bearer nonce suffices.
            if len(fields["query_id"])!=1 or not fields["query_id"][0] or not 0<=now-int(fields["auth_date"][0])<=90:
                return answer(403,ok=False)
            if not await seals.valid():return answer(503,ok=False)
            launch=hashlib.sha256(bytes.fromhex(fields["hash"][0])).hexdigest()
            result=await asyncio.to_thread(journal.accept,uid,data["nonce"],launch,int(now))
            return answer(200,ok=True,phone="+"+result) if result else answer(409,ok=False)
        except (KeyError,ValueError,TypeError,sqlite3.Error,psycopg.Error,OSError):
            return answer(403,ok=False)
    async def page(_):
        if not await seals.valid():
            return web.Response(status=503,headers=CACHE)
        return web.Response(text=FORM,content_type="text/html",headers=CACHE | {
            "Content-Security-Policy":"default-src 'none'; script-src 'self' https://telegram.org; connect-src 'self'; form-action 'none'; base-uri 'none'"})
    async def script(_):
        return web.Response(text=SCRIPT,content_type="application/javascript",headers=CACHE)
    app.router.add_get(PATH,page)
    app.router.add_get(PATH+"/form.js",script)
    app.router.add_post(PATH,registration)
    app[READY_KEY]=FreshLauncherProof(origin,seals.valid,private_invite)


def configured_canary(env):
    raw=env.get("FLYGRAM_FRESH_CANARY_TELEGRAM_ID","")
    if not re.fullmatch(r"[1-9][0-9]{0,18}",raw):
        return None
    actor=int(raw)
    return actor if actor<2**63 else None


async def install_if_enabled(app, *, old_path, verify, terms, bot=None, env=None):
    env=os.environ if env is None else env
    if env.get("FLYGRAM_FRESH_START_ENABLED")!="1" or env.get("FLYGRAM_CLEAN_RELAUNCH_BOOT")=="1":
        return False
    canary_actor=configured_canary(env)
    if bot is None or canary_actor is None:
        return False
    try:
        block=NumberBlock(env["FLYGRAM_FRESH_REALM_GENERATION"],env["FLYGRAM_FRESH_BLOCK_LOW"],env["FLYGRAM_FRESH_BLOCK_HIGH"])
        host=env["RAILWAY_PUBLIC_DOMAIN"].strip().lower()
        journal_dir=Path(env["FLYGRAM_FRESH_ORDINARY_JOURNAL_DIR"])
        dsn=env["FLYGRAM_OLD_NATIVE_SEAL_RO_DSN"]
        params=conninfo_to_dict(dsn)
        native_db=env["FLYGRAM_OLD_NATIVE_SEAL_DATABASE"]
        key=env["FLYGRAM_FRESH_ORDINARY_OTP_KEY"]
        registered_bot=int(env["FLYGRAM_FRESH_ORDINARY_BOT_ID"])
        old_path=Path(old_path).resolve(strict=True)
        if (not HOST.fullmatch(host) or not journal_dir.is_absolute() or
                journal_dir.resolve(strict=True)!=journal_dir or params.get("sslmode")!="verify-full"
                or not native_db or native_db=="flygram_fresh" or params.get("dbname")!=native_db
                or len(key.encode())<32 or key!=key.strip() or key==env.get("MTPROTO_OTP_SECRET","").strip()
                or registered_bot<=0 or bot.id!=registered_bot):
            return False
        journal_path=journal_dir/"flygram-fresh-ordinary.sqlite3"
        if journal_path==old_path or (journal_path.exists() and journal_path.samefile(old_path)):
            return False

        def read_pg():
            with psycopg.connect(dsn, connect_timeout=3,
                  options="-c default_transaction_read_only=on -c statement_timeout=2000") as c:
                c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                db=c.execute("SELECT current_database()").fetchone()[0]
                rows=c.execute(f"SELECT generation,low,high,digest FROM public.{FENCE}").fetchall()
                return db,rows,postgres_guard_rows(c)
        async def remote():
            return await asyncio.to_thread(read_pg)

        old_pair=OldSealPair(block,old_path,native_db=native_db,read_native=remote)
        if not await old_pair.valid():
            return False
        current=await bot.get_me(request_timeout=4)
        if current.id!=registered_bot or (current.username or "").lower()!="flygramauthbot":
            return False
        journal=FreshEnrollment(journal_path,block,terms,canary_actor=canary_actor)
        from fresh_ordinary_bridge import PrivateFreshBridge
        bridge=PrivateFreshBridge(journal,bot,key.encode())
        public_gate=OldSealPair(block,old_path,native_db=native_db,read_native=remote,
                                bridge=FreshNativeRegistrationBridge(bridge.verify))
        bridge.mount(app,old_pair)
        mount(app,origin="https://"+host,seals=public_gate,journal=journal,verify=verify)
        return True
    except Exception:
        # A fresh bridge misconfiguration never halts the incumbent bot.
        return False
