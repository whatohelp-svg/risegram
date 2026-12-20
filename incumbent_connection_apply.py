"""One-shot source-armed SQLite seal; no configuration or new database handle."""
import json
from pathlib import Path
import sqlite3
import time

from incumbent_connection_verify import (
    EXPECTED_GENERATION, INDEX, _rows, _verified_view,
)
from fresh_number_fence import FENCE, SQLITE_TABLES, NumberBlock, _sqlite_where, catalog_digest

# Arm only in a separate approved, reviewed one-line source commit.
ENABLED = False
MARKER = "FLYGRAM_SQLITE_SEAL_APPLY_V3"
_attempted = False


class Reject(Exception):
    pass


def _guards(block):
    result = []
    for table, (columns, kind) in SQLITE_TABLES.items():
        where = _sqlite_where(block, columns, kind, "NEW.")
        changed = ", ".join(columns + ((kind,) if kind else ()))
        for suffix, op in (("ins", "INSERT"), ("upd", f"UPDATE OF {changed}")):
            name = f"{FENCE}_{table}_{suffix}"
            result.append((name, f"CREATE TRIGGER {name} BEFORE {op} ON {table} "
                                 f"WHEN {where} BEGIN SELECT RAISE(ABORT, 'FlyGram reserved number fence'); END"))
    return sorted(result)


REGISTRY_SQL = f"CREATE TABLE {FENCE}(generation TEXT NOT NULL, low TEXT NOT NULL, high TEXT NOT NULL, digest TEXT NOT NULL)"


async def _check_identity(db, identity):
    path, dev, ino = identity
    if await _rows(db, "PRAGMA database_list") != [(0, "main", path)]:
        raise Reject("identity")
    if await _rows(db, "PRAGMA journal_mode") != [("wal",)]:
        raise Reject("identity")
    now = Path(path).stat()
    if (now.st_dev, now.st_ino) != (dev, ino):
        raise Reject("identity")
    for suffix in ("-wal", "-shm"):
        side = Path(path+suffix)
        if not side.is_file() or side.resolve(strict=True) != side:
            raise Reject("identity")


async def _locked_state(db, block, guards, marker):
    catalog = await _rows(db,
        "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name GLOB ? ORDER BY name",
        (FENCE + "_*",))
    registry = await _rows(db, "SELECT type,sql FROM sqlite_master WHERE name=?", (FENCE,))
    exact = False
    if registry or catalog:
        if registry != [("table", REGISTRY_SQL)] or catalog != guards:
            raise Reject("mismatch")
        if await _rows(db, f"SELECT generation,low,high,digest FROM {FENCE}") != [marker]:
            raise Reject("mismatch")
        exact = True
    for table, (columns, kind) in SQLITE_TABLES.items():
        if await _rows(db, "SELECT type FROM sqlite_master WHERE name=?", (table,)) != [("table",)]:
            raise Reject("schema")
        descriptor = {r[1]: r[2].upper() for r in await _rows(db, f"PRAGMA table_info({table})")}
        if any(descriptor.get(c) != "TEXT" for c in (*columns, *((kind,) if kind else ()))):
            raise Reject("schema")
        where = "(" + " OR ".join(f"fg_apply_match({col})" for col in columns) + ")"
        if kind:
            where = f"lower({kind})='number' AND " + where
        if await _rows(db, f"SELECT EXISTS(SELECT 1 FROM {table} WHERE {where})") != [(0,)]:
            raise Reject("overlap")
    return exact


async def before_close(db, identity, log):
    global _attempted
    if not ENABLED or identity is None or _attempted or db.in_transaction:
        return
    _attempted = True
    status = "unavailable"
    phase = "preflight"
    owned = False
    progress = False
    deadline = time.monotonic() + 0.8
    try:
        await _check_identity(db, identity)
        if await _rows(db, "PRAGMA query_only") != [(0,)]:
            raise Reject("readonly")
        await _rows(db, "PRAGMA busy_timeout=150")
        await _rows(db, "PRAGMA trusted_schema=OFF")
        block = NumberBlock(EXPECTED_GENERATION, "7986"+f"{INDEX*10000:07d}",
                            "7986"+f"{INDEX*10000+9999:07d}")
        def matches(value):
            digits = "".join(x for x in str(value or "") if "0" <= x <= "9")
            return len(digits) == 11 and block.low <= digits <= block.high
        await db.create_function("fg_apply_match", 1, matches, deterministic=True)
        await db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        progress = True
        phase = "transaction"
        # Ownership is established before enqueueing BEGIN, so finally can safely
        # queue rollback on cancellation too. No application transaction exists.
        owned = True
        await _rows(db, "BEGIN IMMEDIATE")
        await _check_identity(db, identity)
        guards = _guards(block)
        marker = (block.generation, block.low, block.high, catalog_digest(guards))
        existed = await _locked_state(db, block, guards, marker)
        if not existed:
            await _rows(db, REGISTRY_SQL)
            for _, sql in guards:
                await _rows(db, sql)
            await _rows(db, f"INSERT INTO {FENCE} VALUES (?,?,?,?)", marker)
        await _check_identity(db, identity)
        if time.monotonic() >= deadline:
            raise Reject("deadline")
        phase = "commit_or_verify"
        status = "verify_required"
        if existed:
            await db.rollback()
        else:
            await db.commit()
        owned = False
        await db.set_progress_handler(None, 0)
        progress = False
        # Verify on the same handle, in the proven read-only snapshot path;
        # canonical guard SQL and registry are checked inside that snapshot too.
        verified = await _verified_view(db, identity, canonical=(REGISTRY_SQL, guards))
        if verified["status"] != "exact":
            raise Reject("verify_after_commit")
        status = "already_exact" if existed else "applied_exact"
    except Reject as exc:
        status = str(exc) if phase != "commit_or_verify" else "verify_required"
    except sqlite3.Error as exc:
        code = getattr(exc, "sqlite_errorcode", 0) or 0
        status = ("verify_required" if phase == "commit_or_verify" else
                  "busy" if (code & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) else
                  "deadline" if (code & 255) == sqlite3.SQLITE_INTERRUPT else "database")
    except (ValueError, TypeError, OSError):
        status = "verify_required" if phase == "commit_or_verify" else "unavailable"
    finally:
        try:
            if progress:
                await db.set_progress_handler(None, 0)
            if owned:
                await db.rollback()
        except sqlite3.Error:
            status = "verify_required"
        log.info("%s %s", MARKER, json.dumps({"block_index": INDEX, "status": status}, separators=(",", ":")))
