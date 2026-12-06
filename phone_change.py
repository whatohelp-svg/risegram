"""Reconcile a verified native phone change with the linked bot accounts."""
import asyncio
import logging
import time

import psycopg

import account_recovery
import database as db

log = logging.getLogger(__name__)


async def prepare(native_id, target, expires_in):
    if (type(native_id) is not int or not 0 < native_id < 2**63 or not target
            or type(expires_in) is not int or expires_in <= 0):
        return None
    peer = await account_recovery.native_by_id(native_id)
    if not peer or peer["deleted_at"] or peer["is_bot"]:
        return None
    old_phone, new_phone = db.digits_of(peer["phone"]), target["phone_digits"]
    if old_phone == new_phone:
        return None

    async with db.connect() as conn:
        await conn.execute("BEGIN IMMEDIATE")
        same_owner = await (await conn.execute("""
            WITH links AS (SELECT tg_id,telegram_chat_id FROM telegram_links
                UNION SELECT tg_id,telegram_chat_id FROM telegram_subaccounts)
            SELECT src.tg_id FROM users src JOIN links a ON a.tg_id=src.tg_id
            JOIN links b ON b.telegram_chat_id=a.telegram_chat_id
            JOIN users dst ON dst.tg_id=b.tg_id
            WHERE src.phone_digits=? AND dst.phone_digits=? AND dst.tg_id=? AND src.banned=0 AND dst.banned=0
            AND NOT EXISTS (SELECT 1 FROM admin_account_deletions d
                WHERE d.local_id IN (src.tg_id,dst.tg_id) AND d.status IN ('preparing','active','executing'))
        """, (old_phone, new_phone, target["tg_id"]))).fetchone()
        if not same_owner:
            return None
        source_id = int(same_owner["tg_id"])
        conflict = await (await conn.execute("""
            SELECT 1 FROM rg_phone_changes WHERE (native_id=? OR source_id IN (?,?) OR target_id IN (?,?))
            AND NOT (native_id=? AND new_phone=?)
        """, (native_id, source_id, target["tg_id"], source_id, target["tg_id"], native_id, new_phone))).fetchone()
        if conflict:
            return None
        await conn.execute("""
            INSERT INTO rg_phone_changes (native_id,source_id,target_id,old_phone,new_phone,expires_at)
            VALUES (?,?,?,?,?,?) ON CONFLICT(native_id) DO UPDATE SET expires_at=excluded.expires_at
        """, (native_id, source_id, target["tg_id"], old_phone, new_phone, time.time() + min(expires_in, 900)))
        await conn.commit()
    return source_id


async def reconcile(row):
    peer = await account_recovery.native_by_id(row["native_id"])
    current = db.digits_of(peer["phone"]) if peer and not peer["deleted_at"] else ""
    if current != row["new_phone"]:
        if row["expires_at"] + 30 < time.time():
            await db.execute("DELETE FROM rg_phone_changes WHERE native_id=? AND expires_at=?",
                             (row["native_id"], row["expires_at"]))
        return

    source, target = row["source_id"], row["target_id"]
    old, new = row["old_phone"], row["new_phone"]
    async with db.connect() as conn:
        await conn.execute("BEGIN IMMEDIATE")
        pending = await (await conn.execute("SELECT 1 FROM rg_phone_changes WHERE native_id=? AND new_phone=?",
                                            (row["native_id"], new))).fetchone()
        if not pending:
            return
        result = await (await conn.execute("SELECT tg_id,phone_digits FROM users WHERE tg_id IN (?,?)",
                                          (source, target))).fetchall()
        if {item["tg_id"]: item["phone_digits"] for item in result} != {source: old, target: new}:
            log.warning("Phone change mapping requires review for native account %s", row["native_id"])
            return
        # Both numbers stay with their verified bot owner. Native profile and bot source ID stay paired.
        await conn.execute("UPDATE users SET phone_digits=?,phone=? WHERE tg_id=?",
                           (f"swap:{source}", f"swap:{source}", source))
        for uid, digits in ((target, old), (source, new)):
            await conn.execute("UPDATE users SET phone_digits=?,phone=?,auth_code=NULL,auth_code_expires=NULL WHERE tg_id=?",
                               (digits, db.fmt_number(digits), uid))
        await conn.execute("UPDATE auth_codes SET used=1 WHERE tg_id IN (?,?) AND used=0", (source, target))
        await conn.execute("UPDATE verified_peer_links SET phone_digits=? WHERE account_id=? AND peer_id=?",
                           (new, source, row["native_id"]))
        await conn.execute("UPDATE user_nft_inventory SET tg_id=? WHERE tg_id=? AND item_type='number' AND value=?",
                           (source, target, new))
        await conn.execute("UPDATE user_nft_inventory SET tg_id=? WHERE tg_id=? AND item_type='number' AND value=?",
                           (target, source, old))
        await conn.execute("DELETE FROM rg_phone_changes WHERE native_id=?", (row["native_id"],))
        await conn.commit()


async def reconcile_for(phone):
    row = await db.fetchone("SELECT * FROM rg_phone_changes WHERE old_phone=? OR new_phone=?", (phone, phone))
    if row:
        await reconcile(row)


async def worker():
    while True:
        rows = await db.fetchall("SELECT * FROM rg_phone_changes ORDER BY expires_at LIMIT 24")
        for row in rows:
            try:
                await reconcile(row)
            except (psycopg.Error, OSError, account_recovery.RecoveryError):
                log.warning("Could not reconcile native phone change for account %s", row["native_id"])
        await asyncio.sleep(12)


async def monitor(app):
    task = asyncio.create_task(worker())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
