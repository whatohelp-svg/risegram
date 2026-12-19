"""Fixture child process: no network, host config, production actor, or credentials."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

# Explicit repo is passed by the CI parent when spawning this fixture.
repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo))
import config
import gift_drops as drops
from native_admin_support_metadata import AUDIT_SCHEMA
from native_drop_visibility import NativeDropVisibility, NativePrincipal, OwnerBinding, VisibilityConflict, VisibilityDenied


def fixture_session(actor):
    # The parent sealed pipe carries only values from the real native session
    # gate. Explicit identities and session references below are synthetic.
    return (actor.user_id in native_ids and
            actor.session_reference in ("mtproto_fixture_0000000000000309", "mtproto_fixture_000000000000030a",
                                        "mtproto_fixture_000000000000030b"))


def reply(value):
    print(json.dumps(value, ensure_ascii=True, separators=(",", ":")), flush=True)


if len(sys.argv) != 3 or any(not s.isascii() or not s.isdecimal() or len(s) > 19 for s in sys.argv[1:]):
    raise SystemExit("fixture requires exactly two synthetic native actor IDs")
native_ids = tuple(map(int, sys.argv[1:]))
if min(native_ids) <= 0 or native_ids[0] == native_ids[1]:
    raise SystemExit("distinct positive fixture IDs required")

with tempfile.TemporaryDirectory(prefix="flygram-paired-drop-") as work:
    path = Path(work) / "drop-fixture.sqlite3"
    config.DB_PATH = str(path)
    config.is_owner_telegram = lambda x: x in (201, 202)
    with sqlite3.connect(path) as db:
        db.executescript(drops.SCHEMA)
        db.executescript("""
          CREATE TABLE users(tg_id INTEGER PRIMARY KEY,banned INTEGER,risestars INTEGER);
          CREATE TABLE telegram_links(telegram_chat_id INTEGER PRIMARY KEY,tg_id INTEGER);
          CREATE TABLE flygram_native_admin_owner_attestations(
                  native_user_id INTEGER PRIMARY KEY, telegram_chat_id INTEGER NOT NULL UNIQUE,
                  local_account_id INTEGER NOT NULL UNIQUE, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)));
                CREATE TABLE telegram_active_accounts(telegram_chat_id INTEGER PRIMARY KEY,tg_id INTEGER);
          CREATE TABLE support_tickets(id INTEGER PRIMARY KEY,status TEXT,tg_id INTEGER,message TEXT,created_at TEXT NOT NULL DEFAULT '2026-12-19 07:00:00');
          CREATE TABLE support_console_meta(ticket_id INTEGER PRIMARY KEY,priority INTEGER,assigned_to INTEGER);
          CREATE TABLE scam_requests(id INTEGER PRIMARY KEY,status TEXT,label TEXT,target TEXT,reason TEXT);
          INSERT INTO support_tickets(id,status,tg_id,message) VALUES
            (1,'open',999,'PRIVATE TEXT'),(2,'open',998,'PRIVATE TEXT'),
            (3,'answered',997,'PRIVATE TEXT'),(4,'closed',996,'PRIVATE TEXT');
          INSERT INTO support_console_meta VALUES(1,1,995),(3,1,994);
          INSERT INTO scam_requests VALUES
            (1,'pending','SCAM','PRIVATE TARGET','PRIVATE REASON'),
            (2,'pending','FAKE','PRIVATE TARGET','PRIVATE REASON'),
            (3,'pending','OTHER','PRIVATE TARGET','PRIVATE REASON'),
            (4,'unpaid','FAKE','PRIVATE TARGET','PRIVATE REASON');
          CREATE TABLE fixture_holds(id INTEGER PRIMARY KEY,state TEXT);
          INSERT INTO users VALUES(1,0,1000),(2,0,1200);
          INSERT INTO telegram_links VALUES(201,1),(202,2);
          INSERT INTO telegram_active_accounts VALUES(201,1),(202,2);
          INSERT INTO fixture_holds VALUES(1,'processing');
          INSERT INTO rg_gift_catalog(gift_id,title) VALUES('fixture','Canned synthetic gift');
          INSERT INTO rg_gift_drops(id,gift_id,price_stars,supply,sold,starts_at,enabled)
            VALUES(6,'fixture',16,12,1,'2026-12-01 00:00:00',1),(12,'fixture',18,20,0,'2026-12-01 00:00:00',0);
        """)
        db.executescript(AUDIT_SCHEMA)
        db.executemany("INSERT INTO flygram_native_admin_owner_attestations VALUES(?,?,?,1)",
                       [(native_ids[0],201,1),(native_ids[1],202,2)])
    grants = {"support_summary"}
    bridge = NativeDropVisibility(path=path, exact_owner_bindings={
        native_ids[0]: OwnerBinding(201, 1), native_ids[1]: OwnerBinding(202, 2),
    }, session_is_live=fixture_session,
        queue_view_is_granted=lambda actor, scope: actor.user_id == native_ids[0] and scope in grants)

    # These debug operations are pipe-only fixture controls. The reserved
    # native parser does not expose them and every QA worker path is disabled.
    for line in sys.stdin:
        try:
            if len(line) > 2048:
                reply({"ok": False})
                continue
            req = json.loads(line)
            op = req["operation"]
            if op == "fixture.inspect" and set(req) == {"operation"}:
                with sqlite3.connect(path) as db:
                    state = [list(row) for row in db.execute("SELECT id,enabled,visibility_version FROM rg_gift_drops ORDER BY id")]
                    audit = db.execute("SELECT count(*) FROM rg_gift_visibility_audit").fetchone()[0]
                    holds = [list(row) for row in db.execute("SELECT * FROM fixture_holds")]
                    balances = [list(row) for row in db.execute("SELECT risestars FROM users ORDER BY tg_id")]
                reply({"ok": True, "state": state, "audit": audit, "holds": holds, "balances": balances})
            elif op == "fixture.web-toggle-twice" and set(req) == {"operation"}:
                if not drops.toggle_drop(12) or not drops.toggle_drop(12):
                    raise RuntimeError("fixture web toggles failed")
                reply({"ok": True})
            elif op == "fixture.swap-queue-grant" and set(req) == {"operation"}:
                grants.clear()
                grants.update(("moderation_summary", "support_metadata"))
                reply({"ok": True})
            elif op == "fixture.support-page" and set(req) == {"operation"}:
                with sqlite3.connect(path) as db:
                    db.executemany("""INSERT INTO support_tickets(id,status,tg_id,message)
                        VALUES(?,'open',999,'PRIVATE BULK')""", [(ident,) for ident in range(10, 35)])
                    db.execute("UPDATE support_console_meta SET assigned_to=994 WHERE ticket_id=1")
                reply({"ok": True})
            elif op == "fixture.inspect-support-audit" and set(req) == {"operation"}:
                with sqlite3.connect(path) as db:
                    rows = db.execute("SELECT ticket_id FROM flygram_native_support_metadata_audit ORDER BY id").fetchall()
                reply({"ok": True,"reads":[row[0] for row in rows]})
            elif op == "fixture.disable-support-audit" and set(req) == {"operation"}:
                with sqlite3.connect(path) as db:
                    db.execute("""CREATE TRIGGER refuse_read_audit BEFORE INSERT ON flygram_native_support_metadata_audit
                                   BEGIN SELECT RAISE(ABORT, 'synthetic audit failure'); END;""")
                reply({"ok": True})
            elif op == "fixture.break-moderation-schema" and set(req) == {"operation"}:
                with sqlite3.connect(path) as db:
                    db.execute("DROP TABLE scam_requests")
                reply({"ok": True})
            elif op == "fixture.revoke-owner" and set(req) == {"operation"}:
                with sqlite3.connect(path) as db:
                    db.execute("UPDATE flygram_native_admin_owner_attestations SET enabled=0 WHERE native_user_id=?",
                               (native_ids[0],))
                reply({"ok": True})
            elif op == "support_open_tickets" and set(req) in ({"operation", "native_id", "session"},
                                                                    {"operation", "native_id", "session", "before_id"}):
                out = bridge.support_open_tickets(NativePrincipal(req["native_id"], req["session"]),
                                                  before_id=req.get("before_id"))
                reply({"ok": True, "result": out})
            elif op == "support_ticket_metadata" and set(req) == {"operation", "native_id", "session", "ticket_id"}:
                out = bridge.support_ticket_metadata(NativePrincipal(req["native_id"], req["session"]),
                                                     ticket_id=req["ticket_id"])
                reply({"ok": True, "result": out})
            elif op in ("support_summary", "moderation_summary") and set(req) == {"operation", "native_id", "session"}:
                payload = bridge.queue_summary(NativePrincipal(req["native_id"], req["session"]), scope=op)
                reply({"ok": True, "result": payload})
            elif op == "capability" and set(req) == {"operation", "native_id", "session"}:
                payload = bridge.check_ready(NativePrincipal(req["native_id"], req["session"]))
                reply({"ok": True, "result": payload})
            elif op == "list" and set(req) in ({"operation", "native_id", "session"},
                                                  {"operation", "native_id", "session", "before_id"}):
                out = bridge.list_drafts(NativePrincipal(req["native_id"], req["session"]),
                                         before_id=req.get("before_id"))
                reply({"ok": True, "result": out})
            elif op == "details" and set(req) == {"operation", "native_id", "session", "drop_id"}:
                out = bridge.draft_details(NativePrincipal(req["native_id"], req["session"]), drop_id=req["drop_id"])
                reply({"ok": True, "result": out})
            elif op == "prepare" and set(req) == {"operation", "native_id", "session", "drop_id", "enabled"}:
                out = bridge.prepare(NativePrincipal(req["native_id"], req["session"]),
                                     drop_id=req["drop_id"], enabled=req["enabled"])
                out["drop"]["drop_id"] = str(out["drop"]["drop_id"])
                reply({"ok": True, "result": out})
            elif op == "confirm" and set(req) == {"operation", "native_id", "session", "confirmation_id"}:
                out = bridge.confirm(NativePrincipal(req["native_id"], req["session"]),
                                     confirmation_id=req["confirmation_id"])
                out["drop_id"] = str(out["drop_id"])
                reply({"ok": True, "result": out})
            else:
                reply({"ok": False})
        except (VisibilityConflict, VisibilityDenied, LookupError, ValueError, TypeError, sqlite3.DatabaseError):
            reply({"ok": False})
