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
          CREATE TABLE fixture_holds(id INTEGER PRIMARY KEY,state TEXT);
          INSERT INTO users VALUES(1,0,1000),(2,0,1200);
          INSERT INTO telegram_links VALUES(201,1),(202,2);
          INSERT INTO telegram_active_accounts VALUES(201,1),(202,2);
          INSERT INTO fixture_holds VALUES(1,'processing');
          INSERT INTO rg_gift_catalog(gift_id,title) VALUES('fixture','Canned synthetic gift');
          INSERT INTO rg_gift_drops(id,gift_id,price_stars,supply,sold,starts_at,enabled)
            VALUES(6,'fixture',16,12,1,'2026-12-01 00:00:00',1),(12,'fixture',18,20,0,'2026-12-01 00:00:00',0);
        """)
        db.executemany("INSERT INTO flygram_native_admin_owner_attestations VALUES(?,?,?,1)",
                       [(native_ids[0],201,1),(native_ids[1],202,2)])
    bridge = NativeDropVisibility(path=path, exact_owner_bindings={
        native_ids[0]: OwnerBinding(201, 1), native_ids[1]: OwnerBinding(202, 2),
    }, session_is_live=fixture_session)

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
            elif op == "capability" and set(req) == {"operation", "native_id", "session"}:
                bridge.check_ready(NativePrincipal(req["native_id"], req["session"]))
                reply({"ok": True})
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
        except (VisibilityConflict, VisibilityDenied, LookupError, ValueError, TypeError):
            reply({"ok": False})
