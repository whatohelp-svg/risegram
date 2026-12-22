"""Fail-closed preflight for the initial clean-generation cutover hold."""
import os
from pathlib import Path
from psycopg.conninfo import conninfo_to_dict

_FRESH_SQLITE = Path("/data/flygram_fresh.db")


def validate_clean_boot(enabled: bool, sqlite_path: str) -> None:
    if not enabled:
        return
    if os.getenv("RISEGRAM_NEON_RESTORE_ON_START") == "1":
        raise RuntimeError("Clean relaunch and historical restore cannot both run")
    if Path(sqlite_path) != _FRESH_SQLITE or _FRESH_SQLITE.resolve() != _FRESH_SQLITE or _FRESH_SQLITE.is_symlink():
        raise RuntimeError("Clean relaunch requires the separate /data/flygram_fresh.db path")
    try:
        settings = conninfo_to_dict(os.environ.get("RISEGRAM_LEDGER_DSN", ""))
    except Exception:
        raise RuntimeError("Clean relaunch requires a valid explicit fresh native ledger setting") from None
    if settings.get("dbname") != "flygram_fresh" or settings.get("service"):
        raise RuntimeError("Clean relaunch expects the explicit flygram_fresh ledger")


registration_state = "held"


async def start_fresh_bot(bot, dispatcher, ready):
    """Never delete a webhook, discard old messages or start a historical job."""
    global registration_state
    import asyncio
    import logging
    log = logging.getLogger(__name__)
    if os.getenv("FLYGRAM_FRESH_POLLING") != "1":
        await asyncio.Future()
    await ready.wait()
    try:
        info = await bot.get_webhook_info()
    except Exception as exc:
        registration_state = "unavailable"
        log.warning("Fresh registration held (%s)", type(exc).__name__)
        await asyncio.Future()
        return
    if info.url or info.pending_update_count != 0:
        registration_state = "held"
        log.warning("Fresh registration held for webhook or pending updates")
        await asyncio.Future()
        return
    log.info("Fresh registration polling enabled")
    registration_state = "starting"
    async def mark_started(**kwargs):
        global registration_state
        registration_state = "polling"
    dispatcher.startup.register(mark_started)
    try:
        await dispatcher.start_polling(bot, ledger_ready=ready,
                                       allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        registration_state = "stopped"
