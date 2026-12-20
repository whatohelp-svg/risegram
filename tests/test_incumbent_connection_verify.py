import ast
import asyncio
import contextlib
import json
import logging
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,Mock

import aiosqlite
import pytest
import incumbent_connection_verify as audit
from fresh_number_fence import install_sqlite, NumberBlock

BASE="106d8c1445d7879e61e906a1d5a77315fe29304b"

def node(source,name):
    return next(x for x in ast.parse(source).body if isinstance(x,(ast.Assign,ast.AsyncFunctionDef))
                and ((isinstance(x,ast.Assign) and getattr(x.targets[0],"id",None)==name)
                     or getattr(x,"name",None)==name))

def build(source, symbol, env):
    tree=ast.Module(body=[node(source,symbol)],type_ignores=[])
    exec(compile(tree,"fixture_exact_source.py","exec"),env)
    return env[symbol]

@pytest.fixture
def configured(tmp_path,monkeypatch):
    p=tmp_path/"risegram.db"
    source=Path("database.py").read_text()
    db=sqlite3.connect(p)
    try:
        for q in ast.literal_eval(node(source,"SCHEMA").value):
            db.execute(q)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("INSERT INTO users(name) VALUES('synthetic-private-fixture')")
        db.commit()
    finally:
        db.close()
    assert not Path(str(p)+"-wal").exists() and not Path(str(p)+"-shm").exists()
    monkeypatch.setenv("DB_PATH",str(p))
    monkeypatch.setattr(audit,"EXPECTED_DB",str(p))
    for field,value in (("_done",False),("_running",False),("_attempts",0)):
        monkeypatch.setattr(audit,field,value)
    return p,source

def test_actual_startup_observer_runs_verify_inside_existing_lifetime(configured,monkeypatch):
    p,source=configured
    old_bot=subprocess.check_output(["git","show",f"{BASE}:bot.py"],text=True)
    current=Path("bot.py").read_text()
    assert ast.dump(node(old_bot,"on_startup"))==ast.dump(node(current,"on_startup"))
    assert current.count("await dp.start_polling(")==1
    assert "await dp.start_polling(bot, ledger_ready=ready, allowed_updates=dp.resolve_used_update_types())" in current
    assert "run_sqlite_number_audit" not in current
    old_db=subprocess.check_output(["git","show",f"{BASE}:database.py"],text=True)
    assert "await db.close()" in ast.get_source_segment(old_db,node(old_db,"connect"))

    logger=Mock()
    events=[]
    real_open=aiosqlite.connect
    def counted(*a,**k):
        events.append("normal-open")
        return real_open(*a,**k)
    monkeypatch.setattr(aiosqlite,"connect",counted)
    conn=build(source,"connect",dict(contextlib=contextlib,aiosqlite=aiosqlite,DB_PATH=str(p),log=logger))

    async def init_db():
        async with conn() as existing:
            await existing.execute("SELECT count(*) FROM users")
            assert Path(str(p)+"-wal").exists() and Path(str(p)+"-shm").exists()
            assert not existing.in_transaction
            events.append("normal-select")
        events.append("original-close")
    async def ensure(): events.append("original-owner-stub")
    async def delete(*,drop_pending_updates):
        assert drop_pending_updates is False
        events.append("unchanged-startup-telegram-stub")
    bot=SimpleNamespace(delete_webhook=delete,get_me=AsyncMock(return_value=SimpleNamespace(username="fixture")))
    on_start=build(old_bot,"on_startup",dict(Bot=object,db=SimpleNamespace(init_db=init_db,ensure_owner=ensure,
        log_admin_action=AsyncMock()),log=logging.getLogger("startup-fixture"),config=SimpleNamespace(BRAND="fixture")))
    asyncio.run(on_start(bot))
    assert events==["normal-open","normal-select","original-close","original-owner-stub","unchanged-startup-telegram-stub"]
    assert logger.info.call_count==1
    assert json.loads(logger.info.call_args.args[2])["status"]=="missing"
    assert "synthetic-private-fixture" not in logger.info.call_args.args[2]
    assert not Path(str(p)+"-wal").exists() and not Path(str(p)+"-shm").exists()

def test_does_not_touch_open_app_transaction_or_create_second_handle(configured,monkeypatch):
    p,source=configured
    logger=Mock()
    connect=build(source,"connect",dict(contextlib=contextlib,aiosqlite=aiosqlite,DB_PATH=str(p),log=logger))

    async def exercise():
        async with connect() as db:
            await db.execute("INSERT INTO users(name) VALUES('pending-fixture')")
            assert db.in_transaction
        assert audit._attempts==0 and not logger.info.called
        async with connect() as db:
            cursor=await db.execute("SELECT count(*) FROM users")
            assert (await cursor.fetchone())[0]==1
        assert audit._attempts==1
        assert json.loads(logger.info.call_args.args[2])["status"]=="missing"
    asyncio.run(exercise())

def test_exact_guard_readonly_and_local_query_only(configured):
    p,source=configured
    with sqlite3.connect(p) as seed:
        install_sqlite(seed,NumberBlock(audit.EXPECTED_GENERATION,"79869990000","79869999999"))
    logger=Mock()
    saved=p.read_bytes()

    async def exercise():
        identity=audit.capture(str(p))
        async with aiosqlite.connect(p) as db:
            await db.execute("SELECT count(*) FROM users")
            await audit.before_close(db,identity,logger)
            assert not db.in_transaction
            with pytest.raises(sqlite3.OperationalError,match="readonly"):
                await db.execute("INSERT INTO users(name) VALUES('notwritten')")
    asyncio.run(exercise())
    assert p.read_bytes()==saved
    payload=json.loads(logger.info.call_args.args[2])
    assert payload=={"block_index":999,"status":"exact","overlap_counts":[0]*8}
