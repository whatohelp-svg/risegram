"""Operator-controlled pause of the nine approved native gift offers only.

Not imported as a startup job. Plan is read-only. Applying is one-way; it
never fetches assets, touches gift instances or uses a toggle/enable action.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

TARGETS = {
    6: 9000000000000114,
    8: 9000000000000116,
    18: 9000000000000127,
    19: 9000000000000128,
    20: 9000000000000129,
    23: 9000000000000132,
    27: 9000000000000135,
    30: 9000000000000138,
    32: 9000000000000172,
}
TARGET_NATIVE_IDS = frozenset(TARGETS.values())
OTHER_OFFERS = 18
BATCH = "flygram-pause-approved-nine-offers-v1"
APPROVAL = "pause-exact-nine-publishers-stopped"
NATIVE_ADMIN_PATH = "/v1/gifts/set-enabled"


class PauseError(RuntimeError):
    pass


@dataclass(frozen=True)
class NativeState:
    # Each immutable import command must resolve to exactly one gift ID.
    imports: dict
    enabled_ids: frozenset


def publication(drop_id):
    return f"rg-app-drop-{drop_id}-create"


def worker_key(drop_id):
    return f"rg-app-drop-{drop_id}"


def pause_receipt(drop_id):
    return f"{BATCH}-{drop_id}"


@contextmanager
def local_db(path, *, write=False):
    uri = Path(path).resolve().as_uri() + ("?mode=rw" if write else "?mode=ro")
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        if write:
            conn.commit()
    finally:
        conn.rollback()
        conn.close()


def _read_meta(conn, key):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    if row is None:
        return None
    try:
        return json.loads(row["value"])
    except (TypeError, ValueError):
        raise PauseError(f"Invalid local metadata: {key}") from None


def _save_meta(conn, key, value):
    conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, json.dumps(value, sort_keys=True, separators=(",", ":"))))


def _states(conn):
    result = {}
    for drop_id, gid in TARGETS.items():
        row = conn.execute("SELECT gift_id,enabled FROM rg_gift_drops WHERE id=?", (drop_id,)).fetchone()
        state = _read_meta(conn, worker_key(drop_id))
        if (row is None or row["enabled"] not in (0, 1) or not isinstance(state, dict)
                or type(state.get("id")) is not int or state["id"] != gid
                or type(state.get("version")) is not int or not 0 <= state["version"] < 2**63 - 1
                or type(state.get("enabled")) is not bool):
            raise PauseError(f"Local drop/worker identity mismatch: {drop_id}")
        result[str(drop_id)] = [row["gift_id"], row["enabled"], state]
    return result


def _plan(snapshot, states, journal):
    """Validate the entire native and SQLite scope before any write."""
    if not isinstance(snapshot, NativeState) or any(
        snapshot.imports.get(publication(drop_id)) != (gid,) for drop_id, gid in TARGETS.items()
    ):
        raise PauseError("Immutable native publication does not match; stop without changing offers")
    other = sorted(snapshot.enabled_ids - TARGET_NATIVE_IDS)
    target_enabled = sorted(snapshot.enabled_ids & TARGET_NATIVE_IDS)
    if len(other) != OTHER_OFFERS:
        raise PauseError(f"Unexpected count of other enabled catalog offers: {len(other)} (expected {OTHER_OFFERS})")
    if journal is None:
        if len(target_enabled) != len(TARGETS) or any(not enabled or not state["enabled"]
                                                      for _, enabled, state in states.values()):
            raise PauseError("Expected all nine offers enabled before this batch")
    else:
        if not isinstance(journal, dict) or journal.get("phase") not in ("paused-local", "verified"):
            raise PauseError("Invalid existing pause batch")
        saved = journal.get("original")
        if not isinstance(saved, dict) or set(saved) != set(states) or journal.get("other") != other:
            raise PauseError("Other catalog visibility or saved batch scope changed")
        if journal["phase"] == "verified" and target_enabled:
            raise PauseError("A verified paused offer was re-enabled externally; no command sent")
        for key, (slug, local_enabled, state) in states.items():
            entry = saved[key]
            if (not isinstance(entry, list) or len(entry) != 3 or not isinstance(entry[2], dict)
                    or local_enabled != 0 or slug != entry[0] or entry[1] != 1
                    or state != (entry[2] if journal["phase"] == "paused-local" else
                                 dict(entry[2], enabled=False, version=entry[2]["version"] + 1))):
                raise PauseError(f"Local drop changed after pause was prepared: {key}")
    return {"other": other, "target_enabled": target_enabled, "phase": journal["phase"] if journal else "unstarted"}


async def native_snapshot():
    # Uses the existing project's read-only ledger route; no assets or edits.
    from native_economy import transaction
    commands = [publication(i) for i in TARGETS]
    async with transaction() as conn:
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        await conn.execute("SET LOCAL statement_timeout='8s'")
        rows = await (await conn.execute("""
            SELECT r.command_id, r.gift_id FROM star_gift_catalog_revisions r
            JOIN star_gift_catalog g ON g.gift_id=r.gift_id
            WHERE r.command_id=ANY(%s) ORDER BY r.command_id,r.id
        """, (commands,))).fetchall()
        enabled = await (await conn.execute(
            "SELECT gift_id FROM star_gift_catalog WHERE enabled ORDER BY gift_id"
        )).fetchall()
    imports = {command: tuple(int(r["gift_id"]) for r in rows if r["command_id"] == command)
               for command in commands}
    return NativeState(imports, frozenset(int(r["gift_id"]) for r in enabled))


class NativeGiftAdmin:
    def __init__(self, session, origin):
        p = urlsplit(origin)
        # Limit the credential-bearing request to the existing private service,
        # with no redirects, path overrides, query parameters or proxy headers.
        if (p.scheme != "http" or p.hostname != "risegram-mtproto.railway.internal" or p.port != 2599
                or p.username or p.password or p.path or p.query or p.fragment
                or origin != "http://risegram-mtproto.railway.internal:2599"):
            raise PauseError("Expected native admin API on the trusted private Railway service")
        self.session, self.origin = session, origin

    async def disable(self, drop_id):
        from aiohttp import ClientError
        gid = TARGETS[drop_id]
        body = {"command_id": pause_receipt(drop_id), "actor": "flygram-operator",
                "reason": "Owner-approved pause of nine Send Gift offers", "gift_id": gid, "enabled": False}
        try:
            async with self.session.post(self.origin + NATIVE_ADMIN_PATH, json=body, allow_redirects=False) as response:
                data = await response.json()
                details = data.get("details")
                if (response.status != 200 or data.get("status") != "completed" or not isinstance(details, dict)
                        or details.get("gift_id") != str(gid) or details.get("enabled") is not False):
                    raise PauseError(f"Native disable not verified for drop {drop_id}; rerun preflight before resuming")
        except (ClientError, TimeoutError, ValueError, AttributeError, TypeError):
            raise PauseError(f"Native response unavailable for drop {drop_id}; inspect before replay") from None


async def pause(path, probe, *, approval=None, admin=None):
    if approval is not None and (approval != APPROVAL or admin is None):
        raise PauseError("Apply requires the exact typed operator acknowledgement and native admin client")
    snapshot = await probe()
    with local_db(path, write=approval is not None) as conn:
        states = _states(conn)
        journal = _read_meta(conn, BATCH)
        plan = _plan(snapshot, states, journal)
        if approval is None or plan["phase"] == "verified":
            return plan
        if journal is None:
            journal = {"phase": "paused-local", "other": plan["other"], "original": states}
            selected = tuple(TARGETS)
            marks = ",".join("?" for _ in selected)
            changed = conn.execute(f"UPDATE rg_gift_drops SET enabled=0 WHERE id IN ({marks}) AND enabled=1",
                                   selected).rowcount
            if changed != len(selected):
                raise PauseError("Atomic SQLite pause did not update exactly nine rows")
            _save_meta(conn, BATCH, journal)
    # SQLite was made authoritative before the first native mutation. Never
    # reopen local sales even if the two stores temporarily disagree.
    for drop_id, gid in TARGETS.items():
        current = await probe()
        with local_db(path) as conn:
            _plan(current, _states(conn), _read_meta(conn, BATCH))
        if gid not in current.enabled_ids:
            continue  # success with a lost response: never replay it
        await admin.disable(drop_id)
        current = await probe()
        with local_db(path) as conn:
            _plan(current, _states(conn), _read_meta(conn, BATCH))
        if gid in current.enabled_ids:
            raise PauseError(f"Native catalog still enables drop {drop_id}; stop with the batch paused locally")
    final = await probe()
    with local_db(path, write=True) as conn:
        states = _states(conn)
        saved = _read_meta(conn, BATCH)
        last = _plan(final, states, saved)
        if last["target_enabled"] or saved is None:
            raise PauseError("Native and SQLite pause are not yet in agreement")
        if saved["phase"] == "paused-local":
            for key, (_, _, state) in states.items():
                _save_meta(conn, worker_key(int(key)), dict(state, enabled=False, version=state["version"] + 1))
            saved["phase"] = "verified"
            _save_meta(conn, BATCH, saved)
    return {"other": last["other"], "target_enabled": [], "phase": "verified"}


def guarded_local_toggle(conn, drop_id):
    """Must be called after BEGIN IMMEDIATE on the same SQLite database."""
    if int(drop_id) not in TARGETS:
        return False
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone():
        return False
    # Even a damaged marker stops mutation rather than reopening the offer.
    return conn.execute("SELECT 1 FROM meta WHERE key=?", (BATCH,)).fetchone() is not None


async def main():
    from aiohttp import ClientSession, ClientTimeout
    import config
    parser = argparse.ArgumentParser(description="Pause exactly nine owner-approved FlyGram native gift offers")
    parser.add_argument("--apply", metavar=APPROVAL, help="Set SQLite, then native visibility; off by default")
    args = parser.parse_args()
    if args.apply is None:
        print(json.dumps(await pause(config.DB_PATH, native_snapshot), sort_keys=True))
        return
    if args.apply != APPROVAL or not config.MTPROTO_ADMIN_API_TOKEN:
        raise SystemExit("Explicit acknowledgement and current private admin credentials required")
    async with ClientSession(timeout=ClientTimeout(total=12), trust_env=False,
                             headers={"Authorization": "Bearer " + config.MTPROTO_ADMIN_API_TOKEN}) as session:
        admin = NativeGiftAdmin(session, config.MTPROTO_ADMIN_API_URL)
        print(json.dumps(await pause(config.DB_PATH, native_snapshot, approval=args.apply, admin=admin),
                         sort_keys=True))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except PauseError as exc:
        raise SystemExit(str(exc)) from None
