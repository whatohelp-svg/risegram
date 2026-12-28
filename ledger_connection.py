"""Bound concurrent direct PostgreSQL sessions in the single-loop bot process."""
import asyncio
import os
from contextlib import asynccontextmanager

import psycopg

_limit = int(os.getenv('RISEGRAM_LEDGER_LIMIT', '0'))
if _limit < 0:
    raise ValueError('RISEGRAM_LEDGER_LIMIT must be nonnegative')
_gate = None
_loop = None


@asynccontextmanager
async def connect(dsn, **kwargs):
    global _gate, _loop
    if not _limit:
        async with await psycopg.AsyncConnection.connect(dsn, **kwargs) as db:
            yield db
        return
    loop = asyncio.get_running_loop()
    if loop is not _loop:
        _gate = asyncio.BoundedSemaphore(_limit)
        _loop = loop
    gate = _gate
    try:
        await asyncio.wait_for(gate.acquire(), timeout=kwargs.get('connect_timeout', 8))
    except asyncio.TimeoutError as exc:
        raise psycopg.OperationalError('Ledger connection queue is full') from exc
    try:
        async with await psycopg.AsyncConnection.connect(dsn, **kwargs) as db:
            yield db
    finally:
        gate.release()
