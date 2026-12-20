"""Separate one-shot, owner-gated (by the existing console) fallback."""
import asyncio
import sqlite3
from aiohttp import web
from fresh_number_audit import audit
_lock=asyncio.Lock()
_consumed=False

async def run_one(path,candidates):
    global _consumed
    async with _lock:
        if _consumed:
            raise web.HTTPConflict(headers={"Cache-Control":"no-store"})
        _consumed=True
        try:
            result=await asyncio.to_thread(audit,path,candidates)
        except (OSError,ValueError,sqlite3.Error):
            raise web.HTTPServiceUnavailable(headers={"Cache-Control":"no-store"}) from None
        return web.json_response(result,headers={"Cache-Control":"no-store"})
