"""Verify the armed seal on the closing incumbent handle (no new connection)."""
import asyncio
import json
import os
from pathlib import Path
import sqlite3
import stat
import time

from incumbent_number_seal import EXPECTED_DB, EXPECTED_GENERATION, INDEX
from fresh_number_fence import FENCE, SQLITE_TABLES, catalog_digest

MARKER="FLYGRAM_SQLITE_SEAL_VERIFY_V2"
_done=False
_running=False
_attempts=0


def capture(configured):
    if (_done or _running or _attempts>=2 or configured!=EXPECTED_DB or
        (os.getenv("DB_PATH") or "").strip()!=EXPECTED_DB):
        return None
    try:
        path=Path(configured)
        if not path.is_absolute() or path.resolve(strict=True)!=path:
            return None
        st=path.stat()
        if not stat.S_ISREG(st.st_mode):
            return None
        return str(path),st.st_dev,st.st_ino
    except OSError:
        return None


async def _rows(db,sql,params=()):
    cursor=await db.execute(sql,params)
    try:
        return [tuple(row) for row in await cursor.fetchall()]
    finally:
        await cursor.close()


async def _verified_view(db,identity,canonical=None):
    if db.in_transaction:
        raise ValueError("incumbent transaction is not ours")
    path,dev,ino=identity
    for suffix in ("-wal","-shm"):
        side=Path(path+suffix)
        if not side.is_file() or side.resolve(strict=True)!=side:
            raise ValueError("ordinary connection did not hold WAL sidecars")
    if await _rows(db,"PRAGMA database_list") != [(0,"main",path)]:
        raise ValueError("unexpected main database")
    now=Path(path).stat()
    if (now.st_dev,now.st_ino)!=(dev,ino):
        raise ValueError("opened incumbent identity changed")

    # These are connection-local settings. The original context manager closes
    # this handle immediately afterwards. Do not turn query_only back off.
    await _rows(db,"PRAGMA query_only=ON")
    if await _rows(db,"PRAGMA query_only") != [(1,)]:
        raise ValueError("read-only statement fence missing")
    await _rows(db,"PRAGMA busy_timeout=150")
    await _rows(db,"PRAGMA trusted_schema=OFF")
    deadline=time.monotonic()+0.8
    await db.set_progress_handler(lambda:int(time.monotonic()>deadline),1000)
    snapshot=False
    try:
        lo="7986"+f"{INDEX*10000:07d}"
        hi="7986"+f"{INDEX*10000+9999:07d}"
        def matches(value):
            digits="".join(x for x in str(value or "") if "0"<=x<="9")
            return len(digits)==11 and lo<=digits<=hi
        await db.create_function("fg_verify_match",1,matches,deterministic=True)
        await _rows(db,"BEGIN")
        snapshot=True

        tables={r[0] for r in await _rows(db,"SELECT name FROM sqlite_master WHERE type='table'")}
        guards=await _rows(db,"SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name GLOB ? ORDER BY name",(FENCE+"_*",))
        names={f"{FENCE}_{t}_{k}" for t in SQLITE_TABLES for k in ("ins","upd")}
        state="mismatch"
        if FENCE not in tables and not guards:
            state="missing"
        elif FENCE in tables and {name for name,_ in guards}==names:
            cols=[r[1] for r in await _rows(db,f"PRAGMA table_info({FENCE})")]
            if cols==["generation","low","high","digest"] and await _rows(
              db,f"SELECT generation,low,high,digest FROM {FENCE}")==[
                (EXPECTED_GENERATION,lo,hi,catalog_digest(guards))]:
                state="exact"

        if canonical is not None:
            registry,expected_guards=canonical
            exact_registry=await _rows(db,"SELECT type,sql FROM sqlite_master WHERE name=?",(FENCE,))
            if exact_registry != [("table",registry)] or guards != expected_guards:
                state="mismatch"

        counts=[]
        for table,(columns,kind) in SQLITE_TABLES.items():
            if table not in tables:
                raise ValueError("schema mismatch")
            descriptor={r[1]:r[2].upper() for r in await _rows(db,f"PRAGMA table_info({table})")}
            if any(descriptor.get(x)!="TEXT" for x in (*columns,*((kind,) if kind else ()))):
                raise ValueError("schema mismatch")
            condition="("+" OR ".join(f"fg_verify_match({col})" for col in columns)+")"
            if kind:
                condition=f"lower({kind})='number' AND "+condition
            counts.append((await _rows(db,f"SELECT count(*) FROM {table} WHERE {condition}"))[0][0])
        if state=="exact" and any(counts):
            state="mismatch"
        finish=Path(path).stat()
        if (finish.st_dev,finish.st_ino)!=(dev,ino) or time.monotonic()>deadline:
            raise ValueError("snapshot no longer proved")
        return {"block_index":INDEX,"status":state,"overlap_counts":counts}
    finally:
        await db.set_progress_handler(None,0)
        if snapshot:
            # Never commit or roll back app work. The only transaction here is
            # the explicitly opened read snapshot on the closing handle.
            await db.rollback()


async def before_close(db,identity,log):
    global _attempts,_running,_done
    if identity is None or _running or _done or _attempts>=2 or db.in_transaction:
        return
    from incumbent_connection_apply import ENABLED, before_close as apply
    if ENABLED:
        await apply(db,identity,log)
        return
    _running=True
    _attempts+=1
    try:
        async with asyncio.timeout(1.2):
            result=await _verified_view(db,identity)
        _done=True
        log.info("%s %s",MARKER,json.dumps(result,separators=(",",":")))
    except (ValueError,TypeError,OSError,sqlite3.Error,TimeoutError):
        if _attempts>=2:
            log.info("%s unavailable",MARKER)
    finally:
        _running=False
