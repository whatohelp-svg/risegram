"""Owner-managed MTProto signup channels shared by the bot and the native server."""
import os
import re

from aiohttp import ClientError

import config
import native_economy as economy
import nft_username_admin as native

DEFAULTS = {"group": (3, True), "rise_gram": (6, False)}
MAX_CHANNELS = 12


def clean_boot():
    return os.environ.get("FLYGRAM_CLEAN_RELAUNCH_BOOT") == "1"


async def setup():
    if not os.environ.get("RISEGRAM_LEDGER_DSN"):
        return
    async with economy.transaction() as conn:
        await conn.execute("""CREATE TABLE IF NOT EXISTS risegram_signup_channels(
            alias text PRIMARY KEY, channel_id bigint CHECK(channel_id>0),
            is_group boolean NOT NULL, enabled boolean NOT NULL DEFAULT true)""")
        if clean_boot():
            # Do not seed old peer IDs into a fresh generation.
            return
        await conn.execute("""INSERT INTO risegram_signup_channels(alias,channel_id,is_group)
            VALUES (%s,%s,%s),(%s,%s,%s) ON CONFLICT(alias) DO NOTHING""",
            tuple(value for alias, channel in DEFAULTS.items() for value in (alias, *channel)))


def alias_from(raw):
    alias = raw.strip().lower().removeprefix("@").removeprefix("https://t.me/").removeprefix("t.me/").rstrip("/")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", alias):
        raise ValueError("Укажите @имя публичной группы или канала FlyGram.")
    return alias


def owner(actor):
    if not config.is_owner_telegram(actor):
        raise ValueError("Автовступление настраивает только владелец.")


async def channels(actor):
    owner(actor)
    async with economy.transaction() as conn:
        return await (await conn.execute("SELECT * FROM risegram_signup_channels ORDER BY alias")).fetchall()


async def add(actor, raw):
    owner(actor)
    if clean_boot():
        raise ValueError("Автовступление отключено для новой базы.")
    alias = alias_from(raw)
    try:
        async with native.native_session() as session:
            async with session.get(native.base() + "/v1/channels/resolve-username", params={"username": alias}) as response:
                if response.status != 200:
                    raise ValueError("Сервер FlyGram не подтвердил адрес пространства.")
                result = await response.json(content_type=None)
    except (ClientError, TimeoutError) as exc:
        raise ValueError("Сервер FlyGram временно недоступен.") from exc
    if not result.get("found") or not (result.get("megagroup") or result.get("broadcast")):
        raise ValueError("Публичная группа или канал с таким именем не найдены в FlyGram.")
    channel_id = int(result["channel_id"])
    group = bool(result["megagroup"])
    if alias in DEFAULTS and DEFAULTS[alias][1] != group:
        raise ValueError("Это имя закреплено за другим типом пространства.")

    async with economy.transaction() as conn:
        await conn.execute("LOCK TABLE risegram_signup_channels IN SHARE ROW EXCLUSIVE MODE")
        current = await (await conn.execute("SELECT alias,channel_id,enabled FROM risegram_signup_channels")).fetchall()
        if any(row["channel_id"] == channel_id and row["alias"] != alias and row["enabled"] for row in current):
            raise ValueError("Это пространство уже добавлено под другим именем.")
        if sum(row["enabled"] for row in current if row["alias"] != alias) >= MAX_CHANNELS:
            raise ValueError(f"Можно включить до {MAX_CHANNELS} пространств.")
        await conn.execute("""INSERT INTO risegram_signup_channels(alias,channel_id,is_group,enabled)
            VALUES (%s,%s,%s,true)
            ON CONFLICT (alias) DO UPDATE SET channel_id=excluded.channel_id,is_group=excluded.is_group,enabled=true""",
            (alias, channel_id, group))
    return alias


async def disable(actor, raw):
    owner(actor)
    alias = alias_from(raw)
    async with economy.transaction() as conn:
        query = ("UPDATE risegram_signup_channels SET enabled=false WHERE alias=%s" if alias in DEFAULTS
                 else "DELETE FROM risegram_signup_channels WHERE alias=%s")
        cursor = await conn.execute(query, (alias,))
        if not cursor.rowcount:
            raise ValueError("Этого пространства нет в списке.")
    return alias
