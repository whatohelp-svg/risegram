"""Disposable runner fixture; no production targets or credentials."""
import ast
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

archive=Path(sys.argv[1]).resolve()
fixture=Path("/data/risegram.db")
assert not fixture.exists()
tree=ast.parse((archive/"verify"/"database.py").read_text())
schema=next(n.value for n in tree.body if isinstance(n,ast.Assign) and getattr(n.targets[0],"id",None)=="SCHEMA")

def launch(tag,module):
    marker={
      "audit":"FLYGRAM_SQLITE_AUDIT_V1",
      "arm":"FLYGRAM_SQLITE_SEAL_V1",
      "verify":"FLYGRAM_SQLITE_SEAL_VERIFY_V1",
    }[tag]
    code=f"import asyncio,logging,{module} as exact; logging.basicConfig(level=logging.INFO); asyncio.run(exact.run_once('/data/risegram.db',logging.getLogger('fixture')))"
    beginning=time.monotonic()
    p=subprocess.run([sys.executable,"-c",code],cwd=archive/tag,env={
        **os.environ,"DB_PATH":str(fixture),"PYTHONPATH":""},
        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=8,check=True)
    lines=[s.partition(marker+" ")[2] for s in p.stdout.splitlines() if marker+" " in s]
    assert len(lines)==1,(tag,p.stdout)
    s=lines[0]
    status=json.loads(s).get("status","audit_only") if s.startswith("{") else s
    print(tag,status,round(time.monotonic()-beginning,3))
    return status

writer=sqlite3.connect(fixture)
for stmt in ast.literal_eval(schema):
    writer.execute(stmt)
writer.commit()
writer.execute("PRAGMA journal_mode=WAL")
writer.execute("PRAGMA wal_autocheckpoint=0")
writer.execute("INSERT INTO users(name) VALUES('fixture-only')")
writer.commit()
assert launch("audit","startup_sqlite_number_audit")=="audit_only"
assert launch("verify","incumbent_number_seal")=="missing"
writer.execute("BEGIN IMMEDIATE")
assert launch("arm","incumbent_number_seal")=="unavailable; verify before retry"
assert launch("verify","incumbent_number_seal")=="missing"
writer.rollback()
assert launch("arm","incumbent_number_seal")=="verified"
assert launch("verify","incumbent_number_seal")=="exact"
assert launch("arm","incumbent_number_seal")=="unavailable; verify before retry"
assert launch("verify","incumbent_number_seal")=="exact"
writer.close()
assert not Path(str(fixture)+"-wal").exists()
assert not Path(str(fixture)+"-shm").exists()
assert launch("audit","startup_sqlite_number_audit")=="unavailable"
assert launch("arm","incumbent_number_seal")=="unavailable; verify before retry"
assert launch("verify","incumbent_number_seal")=="unavailable"
writer=sqlite3.connect(fixture)
assert writer.execute("PRAGMA journal_mode").fetchone()==("wal",)
writer.execute("SELECT count(*) FROM users").fetchone()
assert launch("verify","incumbent_number_seal")=="exact"
writer.close()
