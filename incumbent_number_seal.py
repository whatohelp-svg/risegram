"""Startup verification only. No write path, config knobs or retry."""
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

from fresh_number_fence import FENCE,SQLITE_TABLES,catalog_digest,sqlite_guard_rows
from startup_sqlite_number_audit import EXPECTED_DB,_configured_path

INDEX=999
EXPECTED_GENERATION="af5a1206bf6d4e20b99248b8a4bfcc92"
MARKER="FLYGRAM_SQLITE_SEAL_VERIFY_V1"
STATES=("exact","missing","mismatch")

def verify(raw,*,expected=EXPECTED_DB,root=Path("/data"),generation=EXPECTED_GENERATION):
    if raw!=expected:
        raise ValueError
    p=_configured_path(raw,root)
    first=p.stat()
    lo="7986"+f"{INDEX*10000:07d}"
    hi="7986"+f"{INDEX*10000+9999:07d}"
    deadline=time.monotonic()+2.5
    def within(value):
        digits="".join(ch for ch in str(value or "") if "0"<=ch<="9")
        return len(digits)==11 and lo<=digits<=hi
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=0.35)) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("PRAGMA trusted_schema=OFF")
        c.create_function("v_reserved_match",1,within,deterministic=True)
        c.set_progress_handler(lambda:int(time.monotonic()>deadline),1000)
        c.execute("BEGIN")
        identity=c.execute("PRAGMA database_list").fetchall()
        final=p.stat()
        if identity!=[(0,"main",str(p))] or (first.st_dev,first.st_ino)!=(final.st_dev,final.st_ino):
            raise ValueError
        tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        names={f"{FENCE}_{table}_{suffix}" for table in SQLITE_TABLES for suffix in ("ins","upd")}
        guards=sqlite_guard_rows(c)
        if FENCE not in tables and not guards:
            state="missing"
        elif FENCE not in tables or {name for name,_ in guards}!=names:
            state="mismatch"
        else:
            columns=[r[1] for r in c.execute(f"PRAGMA table_info({FENCE})")]
            state="mismatch"
            if columns==["generation","low","high","digest"]:
                marker=c.execute(f"SELECT generation,low,high,digest FROM {FENCE}").fetchall()
                if marker==[(generation,lo,hi,catalog_digest(guards))]:
                    state="exact"
        counts=[]
        for table,(columns,kind) in SQLITE_TABLES.items():
            if table not in tables:
                raise ValueError
            shape={r[1]:r[2].upper() for r in c.execute(f"PRAGMA table_info({table})")}
            fields=(*columns,*((kind,) if kind else ()))
            if any(shape.get(field)!="TEXT" for field in fields):
                raise ValueError
            condition="("+" OR ".join(f"v_reserved_match({field})" for field in columns)+")"
            if kind:
                condition=f"lower({kind})='number' AND "+condition
            counts.append(c.execute(f"SELECT count(*) FROM {table} WHERE {condition}").fetchone()[0])
        if state=="exact" and any(counts):
            state="mismatch"
        return {"block_index":INDEX,"status":state,"overlap_counts":counts}

def _sanitize(raw):
    if len(raw)>3072:
        raise ValueError
    obj=json.loads(raw)
    if (type(obj) is not dict or set(obj)!={"block_index","status","overlap_counts"}
        or obj["block_index"]!=INDEX or obj["status"] not in STATES
        or type(obj["overlap_counts"]) is not list or len(obj["overlap_counts"])!=len(SQLITE_TABLES)
        or any(type(n) is not int or n<0 for n in obj["overlap_counts"])):
        raise ValueError
    return obj

async def run_once(configured,log):
    if configured!=EXPECTED_DB or (os.getenv("DB_PATH") or "").strip()!=EXPECTED_DB:
        log.info("%s unavailable",MARKER)
        return
    child=None
    try:
        child=await asyncio.create_subprocess_exec(sys.executable,str(Path(__file__).resolve()),
            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
        data,_=await asyncio.wait_for(child.communicate(),timeout=4)
        if child.returncode!=0:
            raise ValueError
        log.info("%s %s",MARKER,json.dumps(_sanitize(data),separators=(",",":")))
    except Exception:
        log.info("%s unavailable",MARKER)
    finally:
        if child is not None and child.returncode is None:
            try:child.kill()
            except ProcessLookupError:pass
            try:await asyncio.wait_for(child.wait(),0.5)
            except (TimeoutError,ProcessLookupError):pass

if __name__=="__main__":
    try:
        if len(sys.argv)!=1:
            raise ValueError
        output=verify((os.getenv("DB_PATH") or "").strip())
        print(json.dumps(output,separators=(",",":")))
    except (OSError,ValueError,sqlite3.Error):
        raise SystemExit(1) from None
