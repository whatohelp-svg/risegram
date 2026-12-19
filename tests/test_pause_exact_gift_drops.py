import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import config
import gift_drops
import pause_exact_gift_drops as op


class PauseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "flygram-fixture.sqlite3"
        self.enterContext(patch.object(config, "DB_PATH", str(self.path)))
        self.other = frozenset(range(8000, 8018))
        self.enabled = self.other | op.TARGET_NATIVE_IDS
        self.imports = {op.publication(i): (gid,) for i, gid in op.TARGETS.items()}
        self.posts = []
        with sqlite3.connect(self.path) as db:
            db.executescript(gift_drops.SCHEMA)
            db.executescript("""CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE gift_hold_fixture(id INTEGER PRIMARY KEY,gift_id INTEGER,state TEXT);
                CREATE TABLE users(tg_id INTEGER PRIMARY KEY, risestars INTEGER);
                INSERT INTO users VALUES (12,3000);
                INSERT INTO gift_hold_fixture VALUES (1,9000000000000114,'processing');""")
            for i in (*op.TARGETS, *range(100, 118)):
                slug = f"fixture-{i}"
                db.execute("INSERT INTO rg_gift_catalog(gift_id,title) VALUES(?,?)", (slug, f"Test {i}"))
                db.execute("""INSERT INTO rg_gift_drops(id,gift_id,price_stars,supply,sold,starts_at,can_upgrade)
                    VALUES(?,?,100,25,1,'2026-12-01 00:00:00',1)""", (i, slug))
                if i in op.TARGETS:
                    self.write_meta(db, op.worker_key(i), {"id":op.TARGETS[i], "enabled":True, "version":7, "full_pool":True})
            db.execute("INSERT INTO rg_gift_instances VALUES(1,6,'fixture-6',12,1,0,'2026-12-01')")
            db.execute("INSERT INTO rg_gift_orders VALUES('existing-1',12,6,1,100,'2026-12-01')")
        self.baseline = self.non_visibility()

    @staticmethod
    def write_meta(db, key, body):
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(body)))

    async def probe(self):
        return op.NativeState(dict(self.imports), frozenset(self.enabled))

    async def record(self, drop):
        # Every visible native side effect occurs after the atomic SQLite pause.
        self.assertEqual(self.enabled_sqlite_targets(), 0)
        self.posts.append(drop)
        self.enabled = self.enabled - {op.TARGETS[drop]}

    async def run_batch(self, action=None):
        return await op.pause(self.path, self.probe, approval=op.APPROVAL,
                              admin=SimpleNamespace(disable=action or self.record))

    def enabled_sqlite_targets(self):
        with sqlite3.connect(self.path) as db:
            marks = ",".join("?" for _ in op.TARGETS)
            return db.execute(f"SELECT count(*) FROM rg_gift_drops WHERE enabled=1 AND id IN ({marks})",
                              tuple(op.TARGETS)).fetchone()[0]

    def non_visibility(self):
        with sqlite3.connect(self.path) as db:
            return [
                db.execute(sql).fetchall() for sql in (
                    "SELECT id,gift_id,price_stars,supply,sold,starts_at,ends_at,can_upgrade FROM rg_gift_drops ORDER BY id",
                    "SELECT id,enabled FROM rg_gift_drops WHERE id>=100 ORDER BY id",
                    "SELECT * FROM rg_gift_catalog ORDER BY gift_id",
                    "SELECT * FROM rg_gift_instances ORDER BY id",
                    "SELECT * FROM rg_gift_orders",
                    "SELECT * FROM gift_hold_fixture",
                    "SELECT * FROM users",
                )
            ]

    async def test_default_plan_is_read_only_and_clear(self):
        before = self.path.read_bytes()
        planned = await op.pause(self.path, self.probe)
        self.assertEqual(planned["target_enabled"], sorted(op.TARGET_NATIVE_IDS))
        self.assertEqual(planned["other"], sorted(self.other))
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaises(op.PauseError):
            await op.pause(self.path, self.probe, approval="yes", admin=SimpleNamespace(disable=self.record))
        self.assertEqual(self.posts, [])

    async def test_exact_visibility_then_no_replay_and_no_toggle(self):
        result = await self.run_batch()
        self.assertEqual(result, {"other": sorted(self.other), "target_enabled": [], "phase": "verified"})
        self.assertEqual(self.posts, list(op.TARGETS))
        self.assertEqual(await self.run_batch(), result)
        self.assertEqual(self.posts, list(op.TARGETS))
        self.assertEqual(self.non_visibility(), self.baseline)
        self.assertFalse(gift_drops.toggle_drop(6))
        self.assertEqual(self.enabled_sqlite_targets(), 0)
        with op.local_db(self.path) as db:
            state = op._read_meta(db, op.worker_key(6))
            self.assertEqual(state, {"id": op.TARGETS[6], "enabled": False, "version": 8, "full_pool": True})
        self.assertTrue(gift_drops.toggle_drop(100))  # unrelated admin behavior unchanged

    async def test_mismatched_original_or_worker_metadata_is_fail_closed(self):
        self.imports[op.publication(6)] = (op.TARGETS[6], op.TARGETS[6])
        with self.assertRaisesRegex(op.PauseError, "Immutable"):
            await self.run_batch()
        self.imports[op.publication(6)] = (op.TARGETS[6],)
        with sqlite3.connect(self.path) as db:
            self.write_meta(db, op.worker_key(6), {"id": op.TARGETS[8], "enabled":True, "version":7})
        with self.assertRaisesRegex(op.PauseError, "Local"):
            await self.run_batch()
        self.assertEqual(self.posts, [])
        self.assertEqual(self.enabled_sqlite_targets(), len(op.TARGETS))

    async def test_lost_ack_then_resume_reads_native_and_does_not_replay(self):
        async def lose_ack(i):
            await self.record(i)
            if i == 8:
                raise op.PauseError("simulated committed request with lost response")
        with self.assertRaisesRegex(op.PauseError, "lost response"):
            await self.run_batch(lose_ack)
        self.assertEqual(self.posts, [6, 8])
        self.assertEqual(self.enabled_sqlite_targets(), 0)
        with op.local_db(self.path) as db:
            self.assertEqual(op._read_meta(db, op.BATCH)["phase"], "paused-local")
        self.assertEqual((await self.run_batch())["phase"], "verified")
        self.assertEqual(self.posts, list(op.TARGETS))
        self.assertEqual(self.non_visibility(), self.baseline)

    async def test_changed_non_target_visibility_mid_batch_halts(self):
        async def unrelated_drift(i):
            await self.record(i)
            self.enabled = (self.enabled - {8000}) | {9000}
        with self.assertRaisesRegex(op.PauseError, "Other catalog"):
            await self.run_batch(unrelated_drift)
        self.assertEqual(self.posts, [6])
        self.assertEqual(self.enabled_sqlite_targets(), 0)
        with self.assertRaisesRegex(op.PauseError, "Other catalog"):
            await self.run_batch()
        self.assertEqual(self.posts, [6])

    async def test_success_response_without_native_state_change_halts(self):
        noop = AsyncMock()
        with self.assertRaisesRegex(op.PauseError, "still enables"):
            await self.run_batch(noop)
        noop.assert_awaited_once_with(6)
        self.assertEqual(self.enabled_sqlite_targets(), 0)

    async def test_no_native_replay_if_catalog_reenabled_after_final_receipt(self):
        await self.run_batch()
        self.enabled = self.enabled | {op.TARGETS[6]}
        with self.assertRaisesRegex(op.PauseError, "re-enabled externally"):
            await self.run_batch()
        self.assertEqual(self.posts, list(op.TARGETS))


class PublisherTests(unittest.IsolatedAsyncioTestCase):
    async def test_batch_marker_skips_even_a_stale_enabled_row_without_assets(self):
        import native_drops
        pending = AsyncMock(return_value='{"phase":"paused-local"}')
        fetch = AsyncMock(side_effect=AssertionError("must not fetch assets"))
        mutate = AsyncMock(side_effect=AssertionError("batch owns native visibility"))
        with patch.object(native_drops.db, "get_meta", pending), patch.object(native_drops, "asset", fetch), \
             patch.object(native_drops, "apply_command", mutate):
            await native_drops.publish(None, None, {"id": 6, "enabled": 1})
        pending.assert_awaited_once_with(op.BATCH)
        fetch.assert_not_called()
        mutate.assert_not_called()


class WireTests(unittest.IsolatedAsyncioTestCase):
    async def test_typed_disable_only_no_redirect_and_exact_ack(self):
        seen = []
        class Response:
            status = 200
            details = {"gift_id": str(op.TARGETS[6]), "enabled": False}
            async def json(self):
                return {"status": "completed", "details": self.details}
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                return False
        response = Response()
        def post(url, **fields):
            seen.append((url, fields))
            return response
        session = SimpleNamespace(post=post)
        with self.assertRaises(op.PauseError):
            op.NativeGiftAdmin(session, "https://outside.invalid")
        c = op.NativeGiftAdmin(session, "http://risegram-mtproto.railway.internal:2599")
        await c.disable(6)
        [(url, options)] = seen
        self.assertTrue(url.endswith("/v1/gifts/set-enabled"))
        self.assertFalse(options["allow_redirects"])
        self.assertEqual(options["json"]["enabled"], False)
        self.assertEqual(options["json"]["command_id"], op.pause_receipt(6))
        self.assertEqual(options["json"]["gift_id"], op.TARGETS[6])
        response.details = {"gift_id": str(op.TARGETS[8]), "enabled": False}
        with self.assertRaisesRegex(op.PauseError, "not verified"):
            await c.disable(6)
