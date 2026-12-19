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
