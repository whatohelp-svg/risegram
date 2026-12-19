"""Staging proof only: separate native delivery ingress and fresh auth journal."""
import asyncio
import hashlib
import hmac
import json
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from aiohttp import web
from fresh_owner_miniapp import Delivery, HEADERS

INGRESS = "/qa/fresh-owner/native-delivery"

class FreshOwnerJournal:
    """Never import the main database, default its path, or persist OTP contents."""
    def __init__(self, fresh_dir, *, generation, owner, allowed_terms):
        folder = Path(fresh_dir)
        if not folder.is_absolute() or folder.resolve(strict=True) != folder:
            raise ValueError("fresh directory must be explicit and not symlinked")
        self.path = folder / "fresh-owner-consent.sqlite3"
        if self.path.is_symlink():
            raise ValueError("fresh journal must not be symlinked")
        self.identity = (generation, owner, allowed_terms)
        with closing(self._connect()) as c:
            with c:
                c.executescript("""
                    CREATE TABLE IF NOT EXISTS realm (key INTEGER PRIMARY KEY CHECK(key=1),
                        generation TEXT NOT NULL, owner INTEGER NOT NULL, allowed_terms TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS delivery (id TEXT PRIMARY KEY, issued INTEGER NOT NULL,
                        consumed INTEGER);
                    CREATE TABLE IF NOT EXISTS consent (query_id TEXT PRIMARY KEY, delivery_id TEXT NOT NULL UNIQUE,
                        terms TEXT NOT NULL, accepted INTEGER NOT NULL,
                        FOREIGN KEY(delivery_id) REFERENCES delivery(id));
                """)
                c.execute("INSERT OR IGNORE INTO realm VALUES (1,?,?,?)", self.identity)
                self._assert_realm(c)

    def _connect(self):
        if self.path.is_symlink():
            raise ValueError("fresh journal must not be symlinked")
        c = sqlite3.connect(self.path, timeout=2)
        c.execute("PRAGMA foreign_keys=ON")
        return c

    def _assert_realm(self, conn):
        if conn.execute("SELECT generation,owner,allowed_terms FROM realm WHERE key=1").fetchone() != self.identity:
            raise ValueError("fresh realm mismatch")

    def _reserve(self, delivery_id, now):
        with closing(self._connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            self._assert_realm(c)
            return c.execute("INSERT OR IGNORE INTO delivery(id,issued) VALUES (?,?)",
                             (delivery_id, now)).rowcount == 1

    def _consume(self, delivery_id, query, version, now):
        if version != self.identity[2]:
            return False
        with closing(self._connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            self._assert_realm(c)
            result = c.execute("UPDATE delivery SET consumed=? WHERE id=? AND consumed IS NULL AND issued<=? AND issued>?",
                               (now, delivery_id, now, now-120))
            if result.rowcount != 1:
                return False
            previous = c.execute("SELECT 1 FROM consent WHERE query_id=?", (query,)).fetchone()
            if previous:
                c.rollback()
                return False
            c.execute("INSERT INTO consent VALUES (?,?,?,?)", (query, delivery_id, version, now))
            return True

    async def reserve(self, *args):
        return await asyncio.to_thread(self._reserve, *args)

    async def consume(self, *args):
        return await asyncio.to_thread(self._consume, *args)

def install_native_ingress_test(app, owner_flow, *, fresh_signing_key: bytes, clock=time.time, path=INGRESS, realm_check=None):
    if not isinstance(fresh_signing_key, bytes) or len(fresh_signing_key) < 32 or owner_flow.journal is None:
        raise ValueError("independent fresh producer key and journal are required")
    if owner_flow.journal.identity != (owner_flow.generation, owner_flow.owner, owner_flow.terms_version):
        raise ValueError("journal and configured owner realm differ")

    async def delivery(request):
        def response(status, **fields):
            return web.json_response(fields, status=status, headers=HEADERS)
        raw = await request.read()
        stamp = request.headers.get("X-Telesrv-Timestamp", "")
        signature = request.headers.get("X-Telesrv-Signature", "")
        now = clock()
        if not re.fullmatch("[0-9]{1,12}", stamp) or not 0 <= now-int(stamp) < 60:
            return response(401, accepted=False, retryable=False)
        expected = "sha256=" + hmac.new(fresh_signing_key, stamp.encode("ascii")+b"."+raw, hashlib.sha256).hexdigest()
        if not re.fullmatch("sha256=[0-9a-f]{64}", signature) or not hmac.compare_digest(expected, signature):
            return response(401, accepted=False, retryable=False)
        if len(raw) > 16384:
            return response(413, accepted=False, retryable=False)
        if realm_check is not None and not await realm_check():
            return response(503, accepted=False, retryable=True)
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError
            if (payload.get("version"), payload.get("purpose"), payload.get("channel")) != ("1","login_sms","sms"):
                raise ValueError
            delivery_id, recipient, code = [payload[key] for key in ("delivery_id","recipient","code")]
            if not all(isinstance(x, str) for x in (delivery_id, recipient, code)):
                raise ValueError
            if not re.fullmatch(r"\+?[0-9]{7,20}", recipient):
                raise ValueError
            if request.headers.get("Idempotency-Key") != delivery_id:
                raise ValueError
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",
                                str(payload.get("expires_at"))):
                raise ValueError
            native_expiry = datetime.fromisoformat(payload["expires_at"]).timestamp()
            if type(payload.get("expires_in")) is not int or payload["expires_in"] < 1 or native_expiry <= now:
                raise ValueError
            expiry = min(int(stamp)+120, native_expiry)
            ok = await owner_flow.issue(Delivery(owner_flow.generation, recipient.removeprefix("+"),
                                                delivery_id, code, expiry))
        except (KeyError, ValueError, TypeError, UnicodeError):
            return response(400, accepted=False, retryable=False)
        except (OSError, sqlite3.Error):
            return response(503, accepted=False, retryable=False)
        if not ok:
            return response(409, accepted=False, retryable=False)
        # The existing Terms flow also acknowledges the invite, not registration.
        return response(200, accepted=True, message_id=delivery_id)
    app.router.add_post(path, delivery)
