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


def _explicit_positive(name: str) -> int:
    raw = os.environ.get(name, "")
    if not raw or len(raw) > 19 or not raw.isascii() or not raw.isdecimal() or raw[0] == "0":
        return 0
    return int(raw)


async def verified_fresh_otp_bot(bot, owner_telegram_id: int) -> int | None:
    """No polling or outbound owner OTP until explicitly proven a different bot."""
    previous = _explicit_positive("FLYGRAM_CLEAN_PREVIOUS_BOT_ID")
    expected = _explicit_positive("FLYGRAM_CLEAN_FRESH_OTP_BOT_ID")
    if previous == 0 and expected == 0:
        return None
    if expected <= 0 or previous <= 0 or expected == previous or _explicit_positive("OWNER_TELEGRAM_ID") != owner_telegram_id:
        raise RuntimeError("Clean owner login requires separate verified bot identities and explicit owner binding")
    me = await bot.get_me()
    if getattr(me, "id", None) != expected or not getattr(me, "is_bot", False):
        raise RuntimeError("Clean owner login token is not the verified fresh bot identity")
    return expected


def clean_terms_callback_allowed(query, owner_telegram_id: int, fresh_bot_id: int, callback: str) -> bool:
    from_user = getattr(query, "from_user", None)
    message = getattr(query, "message", None)
    chat = getattr(message, "chat", None)
    author = getattr(message, "from_user", None)
    return bool(
        getattr(query, "data", None) == callback
        and getattr(from_user, "id", None) == owner_telegram_id
        and getattr(chat, "id", None) == owner_telegram_id
        and getattr(chat, "type", None) == "private"
        and getattr(author, "id", None) == fresh_bot_id
    )


async def poll_clean_owner_terms(bot, ledger_ready, signed_owner_proof, fresh_bot_id, owner_telegram_id, owner_account_id):
    """Separate dispatcher with no payment, command, join or account routers."""
    import time
    from aiogram import Dispatcher
    import terms_policy

    await ledger_ready.wait()
    await signed_owner_proof.wait()
    dp = Dispatcher()
    accept = "terms:accept:" + terms_policy.RECEIPT_REVISION + ":" + str(owner_account_id)

    @dp.callback_query()
    async def owner_terms_only(query):
        if not clean_terms_callback_allowed(query, owner_telegram_id, fresh_bot_id, accept):
            return
        item = terms_policy.PENDING.get(owner_account_id)
        if not item or item[0] < time.monotonic():
            # No outstanding signed new-generation challenge: no consent/write.
            await query.answer("Запросите код заново.", show_alert=True)
            return
        delivered = await terms_policy.confirm(bot, owner_account_id)
        await query.answer("Код отправлен." if delivered else "Запросите код заново.")

    await dp.start_polling(bot, allowed_updates=["callback_query"], handle_signals=False, close_bot_session=False)
