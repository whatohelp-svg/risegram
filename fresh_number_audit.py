"""One-shot aggregate audit of the original /data SQLite; never reserves."""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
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
NUMBER=re.compile(r"7986[0-9]{7}")

def plan(raw):
    if not isinstance(raw,str) or len(raw)>500:
        raise ValueError("candidate plan unavailable")
    obj=json.loads(raw)
    if type(obj) is not list or not 1<=len(obj)<=8:
        raise ValueError("invalid candidate plan")
    seen=[]
    for v in obj:
        if (type(v) is not list or len(v)!=2 or
            any(type(x) is not str or not NUMBER.fullmatch(x) for x in v) or
            not 0<=int(v[1])-int(v[0])<10000 or
            any(not (v[1]<lo or hi<v[0]) for lo,hi in seen)):
            raise ValueError("invalid candidate plan")
        seen.append(tuple(v))
    return seen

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

def audit(raw_path, raw_candidates, *, root=Path("/data")):
    ranges=plan(raw_candidates)
    p=_configured_path(raw_path,root)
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
        table_set={row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not set(TABLES)<=table_set:
            raise ValueError("required original schema absent")
        results=[]
        for ordinal,(lo,hi) in enumerate(ranges,1):
            counts={}
            for table,(columns,condition) in TABLES.items():
                predicate="("+" OR ".join(f"audit_match({column},?,?)" for column in columns)+")"
                if condition:
                    predicate=f"lower({condition})='number' AND "+predicate
                counts[table]=c.execute(f"SELECT count(*) FROM {table} WHERE {predicate}",
                                         (lo,hi)*len(columns)).fetchone()[0]
            results.append({"candidate":ordinal,"overlap_row_counts":counts})
        return {"mode":"audit_only","candidates":results}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--blocks",required=True)
    a=parser.parse_args()
    try:
        print(json.dumps(audit(os.getenv("DB_PATH"),a.blocks),separators=(",",":")))
    except (OSError,sqlite3.Error,ValueError):
        print('{"mode":"audit_only","error":"unavailable"}')
        raise SystemExit(1) from None

if __name__=="__main__":
    main()
