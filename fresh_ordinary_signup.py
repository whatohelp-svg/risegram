"""Unwired fresh ordinary signup grant fixture; only an explicit number pool."""
import asyncio
from contextlib import closing
import hashlib
import re
import sqlite3
import time
from urllib.parse import parse_qs

from aiohttp import web

SIGNUP = "/qa/fresh-ordinary/v1/register"
DENY = {"Cache-Control":"no-store"}
DECIMAL = re.compile(r"[0-9]{7,20}")


class FreshOrdinaryJournal:
    def __init__(self, path, *, generation, terms):
        self.path, self.generation, self.terms = path, generation, terms
        with closing(self._open()) as c, c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS fresh_realm (slot INTEGER PRIMARY KEY CHECK(slot=1),
              generation TEXT NOT NULL, revision TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS available (number TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS signup (tg_id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL,
              document TEXT NOT NULL, accepted_at INTEGER NOT NULL, launch TEXT NOT NULL UNIQUE,
              FOREIGN KEY(number) REFERENCES available(number));
            CREATE TABLE IF NOT EXISTS issued (delivery_id TEXT PRIMARY KEY, tg_id INTEGER NOT NULL,
              issued_at INTEGER NOT NULL, FOREIGN KEY(tg_id) REFERENCES signup(tg_id));
            """)
            c.execute("INSERT OR IGNORE INTO fresh_realm VALUES (1,?,?)",(generation,terms))
            self._check(c)

    def _open(self):
        c = sqlite3.connect(self.path, timeout=2)
        c.execute("PRAGMA foreign_keys=ON")
        return c

    def _check(self,c):
        if c.execute("SELECT generation,revision FROM fresh_realm WHERE slot=1").fetchone() != (self.generation,self.terms):
            raise ValueError("fresh signup realm mismatch")

    def provision_fixture_range(self, numbers):
        """Operator-authorized independent number inventory is mandatory in real staging."""
        if not numbers or not all(isinstance(n,str) and DECIMAL.fullmatch(n) for n in numbers):
            raise ValueError("exact virtual numbers required")
        with closing(self._open()) as c, c:
            self._check(c)
            c.executemany("INSERT INTO available VALUES (?)",[(x,) for x in numbers])

    def _accept(self, uid, launch, now):
        with closing(self._open()) as c,c:
            c.execute("BEGIN IMMEDIATE")
            self._check(c)
            if c.execute("SELECT 1 FROM signup WHERE tg_id=? OR launch=?",(uid,launch)).fetchone():
                return None
            row=c.execute("SELECT number FROM available WHERE number NOT IN (SELECT number FROM signup) ORDER BY number LIMIT 1").fetchone()
            if not row:
                return None
            c.execute("INSERT INTO signup VALUES (?,?,?,?,?)",(uid,row[0],self.terms,now,launch))
            return row[0]

    def _authorize_delivery(self, fresh_generation, number, delivery_id, now):
        """Only after independent native signer/realm verification, never browser input."""
        if fresh_generation != self.generation or not DECIMAL.fullmatch(number) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}",delivery_id):
            return None
        with closing(self._open()) as c,c:
            c.execute("BEGIN IMMEDIATE")
            self._check(c)
            row=c.execute("SELECT tg_id FROM signup WHERE number=? AND document=?",(number,self.terms)).fetchone()
            if not row:
                return None
            ack=c.execute("INSERT OR IGNORE INTO issued VALUES (?,?,?)",(delivery_id,row[0],now)).rowcount
            return row[0] if ack==1 else None

    async def accept(self,*args):
        return await asyncio.to_thread(self._accept,*args)

    async def authorize_delivery(self,*args):
        return await asyncio.to_thread(self._authorize_delivery,*args)


def mount_registration_fixture(app, journal, *, origin, verify_telegram, verify_private, clock=time.time):
    async def register(request):
        def reply(status,**fields):
            return web.json_response(fields,status=status,headers=DENY)
        if request.headers.get("Origin")!=origin or request.content_type!="application/json":
            return reply(403,ok=False)
        try:
            body=await request.json()
            if not isinstance(body,dict) or set(body)!={"consent","init_data"} or body["consent"] is not True:
                return reply(403,ok=False)
            raw=body["init_data"]
            if not isinstance(raw,str) or len(raw)>8192:
                return reply(403,ok=False)
            # This is the bundled bot-token verifier. Only inspect launch fields after it passes.
            uid=verify_telegram(raw)
            if type(uid) is not int or not 0<uid<2**63:
                return reply(403,ok=False)
            fields=parse_qs(raw,strict_parsing=True,max_num_fields=64)
            if fields["start_param"]!=["flygram_fresh_register"] or not 0<=clock()-int(fields["auth_date"][0])<90:
                return reply(403,ok=False)
            if not await verify_private(uid):
                return reply(403,ok=False)
            launch=hashlib.sha256(bytes.fromhex(fields["hash"][0])).hexdigest()
            number=await journal.accept(uid,launch,int(clock()))
            return reply(200,ok=True,phone="+"+number) if number else reply(409,ok=False)
        except (KeyError,TypeError,ValueError,sqlite3.Error):
            return reply(403,ok=False)
    app.router.add_post(SIGNUP,register)
