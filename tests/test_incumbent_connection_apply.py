import asyncio
import contextlib
import json
import sqlite3
from unittest.mock import Mock

import aiosqlite
import pytest

import incumbent_connection_apply as apply
from test_incumbent_connection_verify import configured, build
from fresh_number_fence import FENCE

def status(logger):
    marker,payload=logger.info.call_args.args[1:]
    assert marker==apply.MARKER
    result=json.loads(payload)
    assert set(result)=={"block_index","status"} and result["block_index"]==999
    return result["status"]

@pytest.fixture
def armed(configured,monkeypatch):
    p,source=configured
    monkeypatch.setattr(apply,"ENABLED",True)
    monkeypatch.setattr(apply,"_attempted",False)
    logger=Mock()
    connect=build(source,"connect",dict(contextlib=contextlib,aiosqlite=aiosqlite,DB_PATH=str(p),log=logger))
    async def exercise():
        async with connect() as existing:
            await existing.execute("SELECT count(*) FROM users")
    return p,logger,exercise

def fence_names(db):
    return db.execute("SELECT name FROM sqlite_master WHERE name GLOB ?",(FENCE+"*",)).fetchall()

def test_apply_exact_open_once_repeat_blocks_writers(armed,monkeypatch):
    p,logger,exercise=armed
    opened=[]
    real=aiosqlite.connect
    def count(*args,**kw):
        opened.append(1)
        return real(*args,**kw)
    monkeypatch.setattr(aiosqlite,"connect",count)
    asyncio.run(exercise())
    assert status(logger)=="applied_exact" and len(opened)==1
    asyncio.run(exercise())
    assert logger.info.call_count==1
    monkeypatch.setattr(apply,"_attempted",False)
    asyncio.run(exercise())
    assert status(logger)=="already_exact"
    with contextlib.closing(sqlite3.connect(p)) as db:
        assert len(fence_names(db))==17
        with pytest.raises(sqlite3.IntegrityError,match="reserved number fence"):
            db.execute("UPDATE users SET phone='+7 986 999-00-00'")
        db.execute("UPDATE users SET phone='+7 986 111-00-00'")
        db.commit()

@pytest.mark.parametrize("case,expected",[("overlap","overlap"),("partial","mismatch"),("lock","busy"),("ddl","database")])
def test_refuses_without_leaving_new_fence(armed,monkeypatch,case,expected):
    p,logger,exercise=armed
    with contextlib.closing(sqlite3.connect(p)) as db:
        if case=="overlap":
            db.execute("UPDATE users SET phone='+7 986 999-00-00'")
            db.commit()
        elif case=="partial":
            db.execute(f"CREATE TABLE {FENCE}(dummy TEXT)")
            db.commit()
        elif case=="lock":
            db.execute("BEGIN IMMEDIATE")
        elif case=="ddl":
            real=apply._rows
            writes=0
            async def fail_after_partial(handle,sql,params=()):
                nonlocal writes
                if sql.startswith("CREATE TRIGGER"):
                    writes+=1
                    if writes==3:
                        raise sqlite3.OperationalError("synthetic failure containing private fixture")
                return await real(handle,sql,params)
            monkeypatch.setattr(apply,"_rows",fail_after_partial)
        asyncio.run(exercise())
        assert status(logger)==expected
        assert len(fence_names(db))==(1 if case=="partial" else 0)
        assert "private fixture" not in logger.info.call_args.args[2]

def test_verification_uncertainty_never_claims_exact(armed,monkeypatch):
    p,logger,exercise=armed
    async def uncertain(*a,**kw):
        raise sqlite3.OperationalError("synthetic post-commit failure")
    monkeypatch.setattr(apply,"_verified_view",uncertain)
    asyncio.run(exercise())
    assert status(logger)=="verify_required"
    with contextlib.closing(sqlite3.connect(p)) as db:
        assert len(fence_names(db))==17
