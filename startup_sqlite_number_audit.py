"""Approved-startup-only bounded incumbent SQLite audit; never reserves."""
import asyncio
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time
from contextlib import closing

TABLES={
 "users": (("phone","phone_digits"),None),
 "verified_peer_links": (("phone_digits",),None),
 "admin_account_deletions": (("phone_digits",),None),
 "rg_phone_changes": (("old_phone","new_phone"),None),
 "legacy_numbers": (("phone_digits",),None),
 "user_nft_inventory": (("value",),"item_type"),
 "market_listings": (("value",),"item_type"),
 "reservations": (("value",),"kind"),
}
EXPECTED_DB="/data/risegram.db"
BLOCK_INDICES=tuple(range(999,991,-1))

def plan():
    return [(idx,"7986"+f"{idx*10000:07d}","7986"+f"{idx*10000+9999:07d}")
            for idx in BLOCK_INDICES]

def _configured_path(raw, root):
    if not raw:
        raise ValueError("explicit configured DB path required")
    p=Path(raw)
    if (not p.is_absolute() or not p.is_relative_to(root) or p.resolve(strict=True)!=p or
        not stat.S_ISREG(p.stat().st_mode)):
        raise ValueError("configured DB is not a regular file on original volume")
    # A hot WAL database requires live sidecars. Never use immutable=1, which
    # can silently read a stale main DB and miss existing occupied assignments.
    with p.open("rb") as f:
        header=f.read(100)
    if len(header)!=100 or not header.startswith(b"SQLite format 3\0"):
        raise ValueError("invalid configured SQLite")
    if header[18:20]==b"\x02\x02":
        for suffix in ("-wal","-shm"):
            side=Path(str(p)+suffix)
            if not side.is_file() or side.resolve(strict=True)!=side:
                raise ValueError("live WAL snapshot unavailable")
    return p

def audit(raw_path, *, expected=EXPECTED_DB, root=Path("/data")):
    if raw_path!=expected:
        raise ValueError("incumbent identity not proved")
    ranges=plan()
    p=_configured_path(raw_path,root)
    original=p.stat()
    deadline=time.monotonic()+2
    def matches(value,lo,hi):
        digits="".join(ch for ch in str(value or "") if "0"<=ch<="9")
        return len(digits)==11 and lo<=digits<=hi
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=0.25)) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("PRAGMA trusted_schema=OFF")
        c.enable_load_extension(False)
        c.create_function("audit_match",3,matches,deterministic=True)
        c.set_progress_handler(lambda: int(time.monotonic()>deadline),1000)
        c.execute("BEGIN")
        ident=c.execute("PRAGMA database_list").fetchall()
        opened=p.stat()
        if (len(ident)!=1 or ident[0][1:]!=("main",str(p)) or
            (opened.st_dev,opened.st_ino)!=(original.st_dev,original.st_ino)):
            raise ValueError("open incumbent identity mismatch")
        table_set={row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not set(TABLES)<=table_set:
            raise ValueError("required original schema absent")
        results=[]
        for table,(columns,condition) in TABLES.items():
            columns_and_kinds={row[1]:row[2].upper() for row in c.execute(f"PRAGMA table_info({table})")}
            for col in (*columns,*((condition,) if condition else ())):
                if columns_and_kinds.get(col)!="TEXT":
                    raise ValueError("expected incumbent column absent")
        for ordinal,lo,hi in ranges:
            counts={}
            for table,(columns,condition) in TABLES.items():
                predicate="("+" OR ".join(f"audit_match({column},?,?)" for column in columns)+")"
                if condition:
                    predicate=f"lower({condition})='number' AND "+predicate
                counts[table]=c.execute(f"SELECT count(*) FROM {table} WHERE {predicate}",
                                         (lo,hi)*len(columns)).fetchone()[0]
            results.append({"block_index":ordinal,"overlap_row_counts":counts})
        return {"mode":"audit_only","candidates":results}

def _eligible(configured, env):
    return configured==EXPECTED_DB and (env.get("DB_PATH") or "").strip()==EXPECTED_DB

def _validate_result(raw):
    if len(raw)>8192:
        raise ValueError("unexpected audit record")
    d=json.loads(raw)
    if type(d) is not dict or set(d)!={"mode","candidates"} or d["mode"]!="audit_only":
        raise ValueError("unexpected audit record")
    candidates=d["candidates"]
    if type(candidates) is not list or len(candidates)!=len(BLOCK_INDICES):
        raise ValueError("unexpected audit candidates")
    for i,row in zip(BLOCK_INDICES,candidates):
        if (type(row) is not dict or set(row)!={"block_index","overlap_row_counts"}
                or row["block_index"]!=i or type(row["overlap_row_counts"]) is not dict
                or set(row["overlap_row_counts"])!=set(TABLES)
                or any(type(n) is not int or n<0 for n in row["overlap_row_counts"].values())):
            raise ValueError("unexpected audit count")
    return d


async def run_once(configured, log):
    if not _eligible(configured,os.environ):
        log.info("FLYGRAM_SQLITE_AUDIT_V1 skipped")
        return
    proc=None
    try:
        proc=await asyncio.create_subprocess_exec(
            sys.executable,str(Path(__file__).resolve()),stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
        raw,_=await asyncio.wait_for(proc.communicate(),timeout=3.5)
        if proc.returncode!=0:
            raise ValueError("audit subprocess declined")
        payload=_validate_result(raw)
        log.info("FLYGRAM_SQLITE_AUDIT_V1 %s",json.dumps(payload,separators=(",",":")))
    except Exception:
        log.info("FLYGRAM_SQLITE_AUDIT_V1 unavailable")
    finally:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(),timeout=0.5)
            except (TimeoutError,ProcessLookupError):
                pass


def main():
    try:
        raw=os.getenv("DB_PATH","").strip()
        if not _eligible(raw,os.environ):
            raise ValueError("original incumbent not proved")
        print(json.dumps(audit(raw),separators=(",",":")))
    except (OSError,sqlite3.Error,ValueError):
        raise SystemExit(1) from None

if __name__=="__main__":
    main()
