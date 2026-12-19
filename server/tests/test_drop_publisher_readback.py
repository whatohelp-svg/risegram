"""Run the existing publisher on a disposable authoritative draft store."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import config
import gift_drops
import native_drops
from native_drop_visibility import NativeDropVisibility, NativePrincipal, OwnerBinding


class NativePublisherReadback(unittest.IsolatedAsyncioTestCase):
    async def test_exact_visibility_publish_and_readback(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(temp) / "qa.sqlite"
        self.enterContext(patch.object(config, "DB_PATH", str(path)))
        self.enterContext(patch.object(config, "is_owner_telegram", side_effect=lambda x: x in (201, 202)))
        self.enterContext(patch.object(config, "MTPROTO_ADMIN_API_URL", "https://isolated.invalid"))
        self.enterContext(patch.dict(native_drops.ASSETS, {"fixture": ("unavailable.tgs", False)}))
        art = self.enterContext(patch.object(native_drops, "asset", new_callable=AsyncMock,
                                            side_effect=AssertionError("existing gift visibility fetched artwork")))
        with sqlite3.connect(path) as conn:
            conn.executescript(gift_drops.SCHEMA)
            conn.executescript("""
                CREATE TABLE users(tg_id INTEGER PRIMARY KEY,banned INTEGER);
                CREATE TABLE telegram_links(telegram_chat_id INTEGER PRIMARY KEY,tg_id INTEGER);
                CREATE TABLE flygram_native_admin_owner_attestations(
                  native_user_id INTEGER PRIMARY KEY, telegram_chat_id INTEGER NOT NULL UNIQUE,
                  local_account_id INTEGER NOT NULL UNIQUE, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)));
                CREATE TABLE telegram_active_accounts(telegram_chat_id INTEGER PRIMARY KEY,tg_id INTEGER);
                CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT);
                INSERT INTO users VALUES(1,0),(2,0);
                INSERT INTO telegram_links VALUES(201,1),(202,2);
                INSERT INTO flygram_native_admin_owner_attestations VALUES(101,201,1,1),(102,202,2,1);
                INSERT INTO telegram_active_accounts VALUES(201,1),(202,2);
                INSERT INTO rg_gift_catalog(gift_id,title) VALUES('fixture','Fixture gift');
                INSERT INTO rg_gift_drops(id,gift_id,price_stars,supply,sold,starts_at,enabled)
                VALUES(6,'fixture',16,12,1,'2026-01-01 00:00:00',1),
                      (12,'fixture',18,20,0,'2026-01-01 00:00:00',0);
            """)
            conn.executemany("INSERT INTO meta VALUES(?,?)", [
                ("rg-app-drop-6", json.dumps(dict(id=9006, enabled=True, version=0))),
                ("rg-app-drop-12", json.dumps(dict(id=9012, enabled=False, version=0))),
            ])

        async def meta_get(key):
            with sqlite3.connect(path) as conn:
                row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
                return row[0] if row else None

        async def meta_set(key, value):
            with sqlite3.connect(path) as conn:
                conn.execute("REPLACE INTO meta VALUES(?,?)", (key, value))

        self.enterContext(patch.object(native_drops.db, "get_meta", side_effect=meta_get))
        self.enterContext(patch.object(native_drops.db, "set_meta", side_effect=meta_set))
        owner = NativePrincipal(101, "fixture_authorization A".replace(" ", "_"))
        bridge = NativeDropVisibility(path=path,
                                      exact_owner_bindings={101: OwnerBinding(201,1),102: OwnerBinding(202,2)},
                                      session_is_live=lambda principal: principal == owner)
        native = {9006:True,9012:False,9999:True}
        commands = {}
        calls = []
        lose_ack = True

        class Reply:
            status = 200
            async def json(self):
                return {"status":"completed","details":{}}
            async def __aenter__(self):
                return self
            async def __aexit__(self, *_):
                return False

        class Catalog:
            def post(self, url, *, json):
                nonlocal lose_ack
                self_test.assertEqual(url, "https://isolated.invalid/v1/gifts/set-enabled")
                command = json["command_id"]
                fields = (json["gift_id"], json["enabled"])
                self_test.assertIn(fields[0], (9006, 9012))
                calls.append(command)
                if command not in commands:
                    native[fields[0]] = fields[1]
                    commands[command] = fields
                else:
                    self_test.assertEqual(commands[command], fields)
                if lose_ack:
                    lose_ack = False
                    raise ConnectionError("synthetic committed command; response lost")
                return Reply()

        self_test = self
        catalog = Catalog()
        for draft_id, flag in [(6,False),(12,True)]:
            token = bridge.prepare(owner, drop_id=draft_id, enabled=flag)["confirmation_id"]
            receipt = bridge.confirm(owner, confirmation_id=token)
            self.assertEqual(receipt["native_publication"], "pending")
            row = gift_drops.get_admin_drop(draft_id)
            if draft_id == 6:
                with self.assertRaises(ConnectionError):
                    await native_drops.publish(catalog, None, row)
                self.assertTrue(json.loads(await meta_get("rg-app-drop-6"))["enabled"])
            await native_drops.publish(catalog, None, row)
            await native_drops.publish(catalog, None, row)
            self.assertIs(json.loads(await meta_get(f"rg-app-drop-{draft_id}"))["enabled"], flag)
            self.assertIs(native[9000+draft_id], flag)
        self.assertEqual(calls, ["rg-app-drop-6-visibility-1","rg-app-drop-6-visibility-1","rg-app-drop-12-visibility-1"])
        self.assertEqual(len(commands), 2)
        self.assertTrue(native[9999])
        art.assert_not_awaited()
