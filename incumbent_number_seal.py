"""Exact incumbent plan for source-bound bin 999. Default startup is read-only."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

import fresh_number_fence as fence
from startup_sqlite_number_audit import EXPECTED_DB,_configured_path,audit

INDEX=999
EXPECTED_PG="risegram_live"
# Only an independently reviewed one-line commit after explicit approval may
# set the already-verified fresh realm generation here. Never source this
# from Railway staged variables. No startup removal mode.
ARMED_STARTUP_GENERATION="af5a1206bf6d4e20b99248b8a4bfcc92"
MARKER="FLYGRAM_SQLITE_SEAL_V1"

def block(generation,idx=INDEX):
    return fence.NumberBlock(generation,"7986"+f"{idx*10000:07d}","7986"+f"{idx*10000+9999:07d}")

def sqlite_seal(raw,generation,mode,*,expected=EXPECTED_DB,root=Path("/data"),unissued=False):
    if raw!=expected:
        raise ValueError("unverified SQLite scope")
    p=_configured_path(raw,root)
    identity=p.stat()
    expected_block=block(generation)
    mode_flag="ro" if mode=="verify" else "rw"
    with closing(sqlite3.connect(p.as_uri()+"?mode="+mode_flag,uri=True,timeout=0.35)) as c:
        actual=c.execute("PRAGMA database_list").fetchall()
        stat=p.stat()
        if actual!=[(0,"main",str(p))] or (stat.st_dev,stat.st_ino)!=(identity.st_dev,identity.st_ino):
            raise ValueError("unverified opened file")
        stop=time.monotonic()+2.5
        c.set_progress_handler(lambda:int(time.monotonic()>stop),1000)
        if mode=="apply":
            fence.install_sqlite(c,expected_block)
        elif mode=="remove":
            if not _sqlite_verified(c,expected_block):
                raise ValueError("not exact SQLite seal")
            fence.uninstall_sqlite(c,expected_block,never_issued=unissued)
            return True
        c.execute("PRAGMA query_only=ON")
        return _sqlite_verified(c,expected_block)

def _sqlite_verified(c,b):
    catalog=fence.sqlite_guard_rows(c)
    exact={f"{fence.FENCE}_{t}_{k}" for t in fence.SQLITE_TABLES for k in ("ins","upd")}
    return {name for name,_ in catalog}==exact and c.execute(
        f"SELECT generation,low,high,digest FROM {fence.FENCE}").fetchall()==[
        (b.generation,b.low,b.high,fence.catalog_digest(catalog))]

def _pg_verified(c,b):
    catalog=fence.postgres_guard_rows(c)
    return {name for name,_ in catalog}==set(fence.PG_TABLES) and c.execute(
        f"SELECT generation,low,high,digest FROM public.{fence.FENCE}").fetchall()==[
        (b.generation,b.low,b.high,fence.catalog_digest(catalog))]

def pg_operation(dsn,host,generation,mode,*,unissued=False):
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict
    b=block(generation)
    cfg=conninfo_to_dict(dsn)
    if (not host or "," in host or cfg.get("host")!=host or cfg.get("hostaddr") or
        "-pooler" in host or cfg.get("dbname")!=EXPECTED_PG or cfg.get("sslmode")!="verify-full"):
        raise ValueError("unverified native scope")
    with psycopg.connect(dsn,autocommit=True,connect_timeout=4) as c:
        actual=c.execute("SELECT current_database(),pg_is_in_recovery()").fetchone()
        if actual!=(EXPECTED_PG,False):
            raise ValueError("unverified native primary")
        if mode=="preflight":
            counts=[]
            with c.transaction():
                c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                c.execute("SET LOCAL statement_timeout='3s'")
                for table in fence.PG_TABLES:
                    q=sql.SQL("""SELECT count(*) FROM {}
                    CROSS JOIN (SELECT '7986'||lpad((%s*10000)::text,7,'0') AS a,
                                       '7986'||lpad((%s*10000+9999)::text,7,'0') AS b) block
                    WHERE length(regexp_replace(coalesce(phone,''),'[^0-9]','','g'))=11
                    AND regexp_replace(coalesce(phone,''),'[^0-9]','','g') BETWEEN block.a AND block.b""").format(
                        sql.Identifier("public",table))
                    counts.append(c.execute(q,(INDEX,INDEX)).fetchone()[0])
            return {"block_index":INDEX,"mode":"preflight","overlap_counts":counts}
        if mode=="apply":
            fence.install_postgres(c,b,bin_index=INDEX)
        if mode=="remove":
            if not _pg_verified(c,b):
                raise ValueError("not exact native seal")
            fence.uninstall_postgres(c,b,never_issued=unissued)
            return {"block_index":INDEX,"mode":"remove","status":"completed"}
        if not _pg_verified(c,b):
            raise ValueError("seal not proved")
        return {"block_index":INDEX,"mode":mode,"status":"verified"}

async def run_once(configured,log):
    if configured!=EXPECTED_DB or (os.getenv("DB_PATH") or "").strip()!=EXPECTED_DB:
        log.info("%s skipped",MARKER)
        return
    process=None
    try:
        process=await asyncio.create_subprocess_exec(sys.executable,str(Path(__file__).resolve()),"startup",
                   stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
        raw,_=await asyncio.wait_for(process.communicate(),4)
        if process.returncode!=0 or len(raw)>4096:
            raise ValueError("startup child failed")
        payload=json.loads(raw)
        if ARMED_STARTUP_GENERATION is None:
            from startup_sqlite_number_audit import _validate_result
            _validate_result(raw)
            payload={"block_index":INDEX,"mode":"preflight",
                     "overlap_counts":list(payload["candidates"][0]["overlap_row_counts"].values())}
        elif payload!={"block_index":INDEX,"mode":"apply","status":"verified"}:
            raise ValueError("unknown write outcome")
        log.info("%s %s",MARKER,json.dumps(payload,separators=(",",":")))
    except Exception:
        log.info("%s unavailable; verify before retry",MARKER)
    finally:
        if process is not None and process.returncode is None:
            try:process.kill()
            except ProcessLookupError:pass
            try:await asyncio.wait_for(process.wait(),0.5)
            except (TimeoutError,ProcessLookupError):pass

def main():
    p=argparse.ArgumentParser()
    p.add_argument("storage",choices=("startup","postgres","sqlite"))
    p.add_argument("--mode",choices=("preflight","apply","verify","remove"))
    p.add_argument("--generation")
    p.add_argument("--expected-host")
    p.add_argument("--attest-unissued",action="store_true")
    args=p.parse_args()
    try:
        raw=(os.getenv("DB_PATH") or "").strip()
        if args.storage=="startup":
            if args.mode is not None or args.generation is not None:
                raise ValueError("startup cannot accept override")
            if ARMED_STARTUP_GENERATION is None:
                output=audit(raw)
            elif sqlite_seal(raw,ARMED_STARTUP_GENERATION,"apply"):
                output={"block_index":INDEX,"mode":"apply","status":"verified"}
            else:raise ValueError("unknown seal outcome")
        elif args.storage=="sqlite":
            if args.mode=="preflight":
                output=audit(raw)
            elif args.mode in ("apply","verify","remove") and args.generation and sqlite_seal(
                raw,args.generation,args.mode,unissued=args.attest_unissued):
                output={"block_index":INDEX,"mode":args.mode,"status":"verified"}
            else:raise ValueError("unknown seal outcome")
        else:
            if not args.mode or not args.generation:
                raise ValueError("missing approved scope")
            output=pg_operation(os.environ["FLYGRAM_APPROVED_OLD_NATIVE_DSN"],args.expected_host,
                                args.generation,args.mode,unissued=args.attest_unissued)
        print(json.dumps(output,separators=(",",":")))
    except Exception:
        print('{"block_index":999,"status":"unavailable_verify_before_retry"}')
        raise SystemExit(1) from None

if __name__=="__main__":
    main()
