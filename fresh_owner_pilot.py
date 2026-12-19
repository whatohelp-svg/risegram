"""Opt-in fresh owner sidecar routes; old bot startup/ledger stay untouched."""
import os
from pathlib import Path
import re

import psycopg
from psycopg.conninfo import conninfo_to_dict

from fresh_owner_journal import FreshOwnerJournal, install_native_ingress_test
from fresh_owner_miniapp import OwnerMiniApp, install_test_routes
from fresh_owner_outbound import OwnerOTPOutbound

PILOT_PATH = "/flygram-fresh-owner/v1/consent"
PILOT_INGRESS = "/internal/flygram-fresh-owner/v1/native-delivery"


async def install_if_enabled(app, bot, verify, terms_revision, env=None):
    env = os.environ if env is None else env
    if env.get("FLYGRAM_FRESH_OWNER_ONLY_PILOT") != "1":
        return False
    generation = env.get("FLYGRAM_FRESH_REALM_GENERATION", "")
    phone = env.get("FLYGRAM_FRESH_OWNER_PHONE_DIGITS", "")
    origin = env.get("FLYGRAM_FRESH_OWNER_ORIGIN", "")
    directory = env.get("FLYGRAM_FRESH_OWNER_JOURNAL_DIR", "")
    dsn = env.get("FLYGRAM_FRESH_OWNER_REALM_RO_DSN", "")
    key = env.get("FLYGRAM_FRESH_OWNER_OTP_KEY", "")
    try:
        if (not re.fullmatch(r"[0-9a-f]{32}", generation) or not re.fullmatch(r"[0-9]{7,20}", phone)
                or not os.path.isabs(directory) or not key or len(key.encode()) < 32
                or key == env.get("MTPROTO_OTP_SECRET", "")):
            return False
        params = conninfo_to_dict(dsn)
        if params.get("dbname") != "flygram_fresh" or params.get("sslmode") != "verify-full":
            return False
        owner = int(env["FLYGRAM_FRESH_OWNER_TELEGRAM_ID"])
        expected_bot = int(env["FLYGRAM_FRESH_OWNER_BOT_ID"])
        if owner <= 0 or expected_bot <= 0 or bot.id != expected_bot:
            return False

        async def realm_ok():
            try:
                async with await psycopg.AsyncConnection.connect(
                    dsn, connect_timeout=3, options="-c default_transaction_read_only=on -c statement_timeout=2000"
                ) as conn:
                    cursor = await conn.execute(
                        "SELECT current_database(),generation FROM flygram_relaunch.realm WHERE singleton=true")
                    return await cursor.fetchone() == ("flygram_fresh", generation)
            except (OSError, psycopg.Error):
                return False

        if not await realm_ok():
            return False
        confirmed = await bot.get_me(request_timeout=4)
        chat = await bot.get_chat(owner, request_timeout=4)
        if (confirmed.id != expected_bot or (confirmed.username or "").lower() != "flygramauthbot"
                or chat.id != owner or chat.type != "private"):
            return False
        journal = FreshOwnerJournal(Path(directory),generation=generation,owner=owner,allowed_terms=terms_revision)
        sender = OwnerOTPOutbound(bot,owner_id=owner,bot_id=expected_bot)
        flow = OwnerMiniApp(origin=origin,generation=generation,owner=owner,recipient=phone,
            terms_version=terms_revision,verify_init_data=verify,accept_terms=None,journal=journal,
            outbound=sender,path=PILOT_PATH,realm_check=realm_ok)
    except Exception:
        # Never halt the existing bot/payments or leak connection details.
        return False
    install_test_routes(app,flow,path=PILOT_PATH)
    install_native_ingress_test(app,flow,fresh_signing_key=key.encode(),path=PILOT_INGRESS,
                                realm_check=realm_ok)
    return True
