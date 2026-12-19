"""Isolated parity checks: no real MTProto session, server, or native SQL."""
import sqlite3
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import config
import gift_drops as gifts
from native_drop_visibility import NativeDropVisibility, NativePrincipal, OwnerBinding, VisibilityConflict, VisibilityDenied


class DropVisibilityTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "fixture.sqlite3"
        self.enterContext(patch.object(config, "DB_PATH", str(self.path)))
        self.enterContext(patch.object(config, "is_owner_telegram", side_effect=lambda actor: actor in (201, 202)))
        self.now = 10
        self.owner = NativePrincipal(101, "session_owner_fixture_a")
        self.other = NativePrincipal(102, "session_owner_fixture_b")
        self.switched = NativePrincipal(101, "session_owner_switched")
        self.unlisted = NativePrincipal(103, "session_guest_fixture_a")
        self.live = {self.owner, self.other, self.switched, self.unlisted}
        with sqlite3.connect(self.path) as conn:
            conn.executescript(gifts.SCHEMA)
            conn.executescript("""
                CREATE TABLE users(tg_id INTEGER PRIMARY KEY,banned INTEGER,risestars INTEGER);
                CREATE TABLE telegram_links(telegram_chat_id INTEGER PRIMARY KEY,tg_id INTEGER);
                CREATE TABLE flygram_native_admin_owner_attestations(
                  native_user_id INTEGER PRIMARY KEY, telegram_chat_id INTEGER NOT NULL UNIQUE,
                  local_account_id INTEGER NOT NULL UNIQUE, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)));
                CREATE TABLE telegram_active_accounts(telegram_chat_id INTEGER PRIMARY KEY,tg_id INTEGER);
                CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE payment_holds_fixture(id INTEGER PRIMARY KEY,state TEXT);
                INSERT INTO users VALUES(1,0,1000),(2,0,1200),(3,0,1500);
                INSERT INTO telegram_links VALUES(201,1),(202,2);
                INSERT INTO flygram_native_admin_owner_attestations VALUES(101,201,1,1),(102,202,2,1);
                INSERT INTO telegram_active_accounts VALUES(201,1);
                INSERT INTO payment_holds_fixture VALUES(13,'processing');
                INSERT INTO rg_gift_catalog(gift_id,title) VALUES('fixture','Fixture gift');
                INSERT INTO rg_gift_drops(id,gift_id,price_stars,supply,sold,starts_at,enabled)
                VALUES(6,'fixture',16,12,1,'2026-12-01 00:00:00',1),(12,'fixture',17,13,0,'2026-12-01 00:00:00',0);
                INSERT INTO rg_gift_instances VALUES(1,6,'fixture',3,1,0,'2026-12-01');
                INSERT INTO rg_gift_orders VALUES('existing-order',3,6,1,16,'2026-12-01');
            """)
        self.bridge = self.restart()
        self.before = self.sensitive_state()

    def restart(self):
        return NativeDropVisibility(path=self.path,
            exact_owner_bindings={101: OwnerBinding(201, 1), 102: OwnerBinding(202, 2)},
            session_is_live=lambda actor: actor in self.live, clock=lambda: self.now)

    def rows(self, sql, values=()):
        with sqlite3.connect(self.path) as conn:
            return conn.execute(sql, values).fetchall()

    def write(self, sql, values=()):
        with sqlite3.connect(self.path) as conn:
            return conn.execute(sql, values).rowcount

    def sensitive_state(self):
        return [self.rows(q) for q in ("SELECT * FROM users", "SELECT * FROM payment_holds_fixture",
                                      "SELECT * FROM rg_gift_catalog", "SELECT * FROM rg_gift_instances",
                                      "SELECT * FROM rg_gift_orders")]

    def read(self, drop=6):
        return self.rows("SELECT enabled,visibility_version FROM rg_gift_drops WHERE id=?", (drop,))[0]

    def intent(self, *, drop=6, enabled=False, actor=None):
        return self.bridge.prepare(actor or self.owner, drop_id=drop, enabled=enabled)["confirmation_id"]

    def test_prepare_is_read_only_and_confirm_commits_one_exact_audit(self):
        before = self.path.read_bytes()
        token = self.intent()
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(self.read(), (1, 0))
        result = self.bridge.confirm(self.owner, confirmation_id=token)
        self.assertEqual(result, {"drop_id":6,"enabled":False,"version":1,"source":"bot_sqlite","native_publication":"pending"})
        self.assertEqual(self.read(), (0, 1))
        self.assertEqual(self.read(12), (0, 0))
        self.assertEqual(self.sensitive_state(), self.before)
        self.assertEqual(self.rows("""SELECT drop_id,native_user_id,local_owner_chat_id,local_account_id,
            enabled_before,enabled_after,version_after FROM rg_gift_visibility_audit"""), [(6,101,201,1,1,0,1)])
        self.assertEqual(self.restart().confirm(self.owner, confirmation_id=token), result)
        self.assertEqual(self.rows("SELECT count(*) FROM rg_gift_visibility_audit"), [(1,)])

    def test_explicit_resume_uses_selected_authoritative_draft_only(self):
        prepared = self.bridge.prepare(self.other, drop_id=12, enabled=True)
        self.assertEqual(prepared["drop"]["collection_id"], "fixture")
        self.assertFalse(prepared["drop"]["enabled"])
        self.assertEqual(self.read(12), (0, 0))
        self.assertTrue(self.bridge.confirm(self.other, confirmation_id=prepared["confirmation_id"])["enabled"])
        self.assertEqual(self.read(12), (1, 1))
        self.assertEqual(self.read(), (1, 0))

    def test_unlisted_actor_inactive_session_and_owner_switch_denied(self):
        with self.assertRaises(VisibilityDenied):
            self.intent(actor=self.unlisted)
        token = self.intent()
        with self.assertRaises(VisibilityDenied):
            self.bridge.confirm(self.switched, confirmation_id=token)
        with self.assertRaises(VisibilityDenied):
            self.bridge.confirm(self.other, confirmation_id=token)
        self.live.remove(self.owner)
        with self.assertRaises(VisibilityDenied):
            self.bridge.confirm(self.owner, confirmation_id=token)
        self.live.add(self.owner)
        self.write("UPDATE telegram_active_accounts SET tg_id=3 WHERE telegram_chat_id=201")
        with self.assertRaises(VisibilityDenied):
            self.bridge.confirm(self.owner, confirmation_id=token)
        self.assertEqual(self.read(), (1, 0))
        self.assertFalse(self.rows("SELECT * FROM rg_gift_visibility_audit"))

    def test_persisted_owner_attestation_is_required_and_revocation_blocks_commit(self):
        token = self.intent()
        self.write("UPDATE flygram_native_admin_owner_attestations SET enabled=0 WHERE native_user_id=101")
        with self.assertRaises(VisibilityDenied):
            self.bridge.confirm(self.owner, confirmation_id=token)
        self.assertEqual(self.read(), (1, 0))
        with self.assertRaises(VisibilityDenied):
            self.bridge.list_drafts(self.owner)
        self.write("DROP TABLE flygram_native_admin_owner_attestations")
        with self.assertRaises(VisibilityDenied):
            self.intent(actor=self.other)

    def test_banned_or_unlinked_owners_denied_even_if_native_session_live(self):
        self.write("UPDATE users SET banned=1 WHERE tg_id=1")
        with self.assertRaises(VisibilityDenied):
            self.intent()
        self.write("UPDATE users SET banned=0 WHERE tg_id=1")
        self.write("DELETE FROM telegram_links WHERE telegram_chat_id=201")
        with self.assertRaises(VisibilityDenied):
            self.intent()

    def test_existing_web_toggle_invalidates_confirmation_even_after_two_toggles(self):
        token = self.intent()
        self.assertTrue(gifts.toggle_drop(6))
        self.assertTrue(gifts.toggle_drop(6))
        self.assertEqual(self.read(), (1, 2))
        with self.assertRaisesRegex(VisibilityConflict, "draft changed"):
            self.bridge.confirm(self.owner, confirmation_id=token)
        self.assertFalse(self.rows("SELECT * FROM rg_gift_visibility_audit"))

    def test_no_unconfirmed_or_expired_write_and_no_native_gift_id_alias(self):
        with self.assertRaises(VisibilityConflict):
            self.intent(drop=9000000000000114)
        with self.assertRaises(VisibilityConflict):
            self.intent(enabled=0)
        token = self.intent()
        with self.assertRaises(VisibilityConflict):
            self.restart().confirm(self.owner, confirmation_id=token)
        self.now += 100
        with self.assertRaisesRegex(VisibilityConflict, "expired"):
            self.bridge.confirm(self.owner, confirmation_id=token)
        self.assertEqual(self.read(), (1, 0))

    def test_receipt_failure_rolls_back_shared_write(self):
        token = self.intent()
        self.write("""CREATE TRIGGER no_receipt BEFORE INSERT ON rg_gift_visibility_audit
                       BEGIN SELECT RAISE(ABORT, 'fixture failure'); END;""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.bridge.confirm(self.owner, confirmation_id=token)
        self.assertEqual(self.read(), (1, 0))
        self.assertFalse(self.rows("SELECT * FROM rg_gift_visibility_audit"))

    def test_existing_operational_hold_blocks_resume_and_web_toggle(self):
        token = self.intent()
        self.write("INSERT INTO meta VALUES('flygram-pause-approved-nine-offers-v1','fixture')")
        with self.assertRaises(VisibilityConflict):
            self.bridge.confirm(self.owner, confirmation_id=token)
        self.assertFalse(gifts.toggle_drop(6))
        self.assertEqual(self.read(), (1, 0))

    def test_sqlite_v1_visibility_migration_and_existing_behavior(self):
        with sqlite3.connect(self.path) as conn:
            conn.execute("ALTER TABLE rg_gift_drops DROP COLUMN visibility_version")
        with patch.object(gifts, "seed_catalog"):
            gifts.setup()
        self.assertEqual(self.read(), (1, 0))
        self.assertTrue(gifts.toggle_drop(6))
        self.assertEqual(self.read(), (0, 1))
