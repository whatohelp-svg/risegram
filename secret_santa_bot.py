"""Opt-in polling worker for a dedicated native FlyGram bot, not Telegram."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from html import escape
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientSession, ClientTimeout

from secret_santa import SantaError, SantaStore

LOG = logging.getLogger(__name__)
CHANNEL_PREFIX = 1_000_000_000_000
GROUP_COMMANDS = {"santa_create", "santa_join", "santa_leave", "santa_status", "santa_draw", "santa_cancel"}
PRIVATE_COMMANDS = {"santa_ready", "santa_stop", "santa_my"}
ADMIN_COMMANDS = {"santa_create", "santa_draw", "santa_cancel"}


@dataclass(frozen=True)
class StageScope:
    groups: frozenset
    users: frozenset

    def allows(self, actor, group=None):
        return actor in self.users and (group is None or group in self.groups)


def stage_scope():
    """14.4 staging only: fail closed before polling without an exact allowlist."""
    def ids(key, *, group):
        raw = os.environ.get(key, "").strip()
        values = raw.split(",")
        if not raw or len(values) > 200 or any(not re.fullmatch(r"-?[1-9][0-9]{0,18}", s.strip()) for s in values):
            raise ValueError("Secret Santa requires explicit staging groups and test users")
        out = frozenset(int(s.strip()) for s in values)
        if not all(-2**63 < n < -CHANNEL_PREFIX if group else 0 < n < 2**63 for n in out):
            raise ValueError("Invalid staging group or user ID")
        return out

    return StageScope(ids("FLYGRAM_SANTA_STAGE_GROUPS", group=True),
                      ids("FLYGRAM_SANTA_STAGE_USERS", group=False))


class BotAPIError(Exception):
    def __init__(self, code, retry_after=None):
        super().__init__(f"Native Bot API failed ({code})")
        self.code = code
        self.retry_after = retry_after


class NativeBot:
    def __init__(self, session, base, token):
        self.session = session
        self.url = f"{base}/bot{token}"

    async def call(self, method, **params):
        try:
            async with self.session.post(f"{self.url}/{method}", json=params, allow_redirects=False) as response:
                payload = await response.json()
                if response.status == 200 and payload.get("ok") is True:
                    return payload["result"]
                wait = (payload.get("parameters") or {}).get("retry_after")
                if type(wait) is not int or not 1 <= wait <= 3600:
                    wait = None
                raise BotAPIError(response.status, wait)
        except (ClientError, TimeoutError, ValueError, KeyError, TypeError):
            # Do not chain exceptions containing the token-bearing request URL.
            raise BotAPIError(0) from None

    async def send(self, target, text, *, private=False, html=False):
        params = {"parse_mode": "HTML"} if html else {}
        return await self.call("sendMessage", chat_id=target, text=text, protect_content=private, **params)


def stamp(text):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}Z", text):
        raise SantaError("Формат даты: ГГГГ-ММ-ДДTЧЧ:ММZ, время UTC.")
    try:
        return int(datetime.strptime(text, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc).timestamp())
    except (ValueError, OverflowError):
        raise SantaError("Некорректная дата.") from None


def when(value):
    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%d.%m.%Y %H:%M UTC")


def parse_message(update, bot_name):
    msg = update.get("message") or {}
    actor = msg.get("from") or {}
    chat = msg.get("chat") or {}
    actor_id, chat_id = actor.get("id"), chat.get("id")
    if (type(actor_id) is not int or not 0 < actor_id < 2**63 or type(chat_id) is not int
            or actor.get("is_bot") or msg.get("sender_chat") or msg.get("forward_origin")):
        return None
    tokens = (msg.get("text") or "").split()
    if not tokens:
        return None
    command, _, suffix = tokens[0].partition("@")
    command = command.removeprefix("/")
    if not tokens[0].startswith("/") or (suffix and suffix.casefold() != bot_name.casefold()):
        return None
    if chat.get("type") == "private" and chat_id == actor_id and command in PRIVATE_COMMANDS:
        return chat_id, actor_id, command, tokens[1:], True
    if (chat.get("type") == "supergroup" and -2**63 < chat_id < -CHANNEL_PREFIX
            and command in GROUP_COMMANDS):
        return chat_id, actor_id, command, tokens[1:], False
    return None


async def membership(group, ids):
    # The pinned native Bot API lacks getChatMember; consult authoritative
    # active megagroup membership read-only, never trust a role from an update.
    from native_economy import transaction
    async with transaction() as conn:
        await conn.execute("SET TRANSACTION READ ONLY")
        await conn.execute("SET LOCAL statement_timeout='5s'")
        rows = await (await conn.execute("""SELECT m.user_id,m.role FROM channel_members m
            JOIN channels c ON c.id=m.channel_id JOIN users u ON u.id=m.user_id
            WHERE c.id=%s AND c.megagroup AND NOT c.deleted
              AND m.status='active' AND u.deleted_at IS NULL AND NOT u.is_bot
              AND m.user_id=ANY(%s)""", (-group - CHANNEL_PREFIX, list(ids)))).fetchall()
        return {r["user_id"]: r["role"] for r in rows}


async def recipient_label(recipient):
    from native_economy import transaction
    async with transaction() as conn:
        await conn.execute("SET TRANSACTION READ ONLY")
        await conn.execute("SET LOCAL statement_timeout='5s'")
        row = await (await conn.execute("SELECT username,first_name FROM users WHERE id=%s AND deleted_at IS NULL",
                                        (recipient,))).fetchone()
        if not row:
            return f"недоступен сейчас (ID {recipient})"
        name = " ".join((row["first_name"] or "").split())[:100]
        username = row["username"]
        suffix = f" (@{username})" if username and re.fullmatch(r"[a-zA-Z0-9_]{1,64}", username) else ""
        return f'<a href="tg://user?id={int(recipient)}">{escape((name or "Участник") + suffix)}</a>'


class SantaBot:
    def __init__(self, store, api, roles=membership, label=recipient_label, scope=None):
        self.store, self.api, self.roles, self.label, self.scope = store, api, roles, label, scope

    async def single(self, update, bot_name):
        parsed = parse_message(update, bot_name)
        if not parsed:
            return
        chat, actor, cmd, args, private = parsed
        if self.scope is not None and not self.scope.allows(actor, None if private else chat):
            return
        try:
            message = await self.handle(chat, actor, cmd, args, private)
        except SantaError as exc:
            message = str(exc)
        await self.api.send(chat, message, private=private, html=private and cmd == "santa_my")

    async def handle(self, chat, actor, cmd, args, private):
        call = asyncio.to_thread
        if private:
            if cmd == "santa_ready" and not args:
                await call(self.store.opt_in, actor)
                return "Личные уведомления включены. В группе отправьте /santa_join. Чтобы отключить уведомления: /santa_stop."
            if cmd == "santa_stop" and not args:
                await call(self.store.opt_out, actor)
                return "Личные уведомления выключены. Вы вышли из ещё не разыгранных мероприятий."
            if cmd == "santa_my" and len(args) == 1 and re.fullmatch(r"[1-9][0-9]{0,17}", args[0]):
                data = await call(self.store.assignment, int(args[0]), actor)
                if not data or (self.scope is not None and not self.scope.allows(actor, data["group_id"])):
                    raise SantaError("Для вас нет назначения в этом мероприятии.")
                label = await self.label(data["recipient_id"])
                return f"Тайный Санта №{data['id']}: ваш получатель — {label}. Бюджет до {data['budget']} GRAM. Срок: {when(data['deadline'])}."
            raise SantaError("Доступны /santa_ready, /santa_stop и /santa_my НОМЕР.")
        member = (await self.roles(chat, [actor])).get(actor)
        if not member:
            raise SantaError("Команда доступна только участникам группы.")
        if cmd in ADMIN_COMMANDS and member not in ("creator", "admin"):
            raise SantaError("Эту команду может выполнить только администратор группы.")
        if cmd == "santa_create":
            if len(args) != 3 or not re.fullmatch(r"[1-9][0-9]{0,6}", args[0]):
                raise SantaError("Формат: /santa_create БЮДЖЕТ ЖЕРЕБЬЁВКА СРОК. Даты в ГГГГ-ММ-ДДTЧЧ:ММZ (UTC).")
            draw, deadline = stamp(args[1]), stamp(args[2])
            event = await call(self.store.create, chat, actor, int(args[0]), draw, deadline)
            return (f"Тайный Санта №{event}. Бюджет до {args[0]} GRAM, жеребьёвка с {when(draw)}, "
                    f"подарки до {when(deadline)}. Сначала /santa_ready в личке бота, потом /santa_join здесь. "
                    "Участие добровольное, автоматических списаний нет.")
        if args:
            raise SantaError("Эта команда не принимает аргументы.")
        if cmd == "santa_join":
            return "Вы участвуете." if await call(self.store.join, chat, actor) else "Вы уже участвуете."
        if cmd == "santa_leave":
            return "Вы вышли." if await call(self.store.leave, chat, actor) else "Вы не записаны."
        if cmd == "santa_cancel":
            await call(self.store.cancel, chat)
            return "Мероприятие отменено."
        if cmd == "santa_draw":
            event, candidates = await call(self.store.draw_candidates, chat)
            live = await self.roles(chat, [actor, *candidates])
            if live.get(actor) not in ("creator", "admin"):
                raise SantaError("Права администратора больше не действуют.")
            count = await call(self.store.draw, chat, event, candidates, candidates & live.keys())
            return (f"Тайный Санта №{event}: распределено {count}. "
                    f"Уведомления отправляются лично. Проверить: /santa_my {event} в личке бота.")
        data = await call(self.store.status, chat)
        if not data:
            return "Нет действующего мероприятия."
        state = "Жеребьёвка проведена" if data["state"] == "drawn" else "Запись открыта / ожидается жеребьёвка"
        return (f"Тайный Санта №{data['id']}: {state}. Участников: {data['participants']}. "
                f"Бюджет: до {data['budget']} GRAM. Жеребьёвка с {when(data['draw_at'])}; срок {when(data['deadline'])}.")

    async def deliver_one(self):
        notice = await asyncio.to_thread(self.store.claim)
        if not notice:
            return False
        event, actor, kind = notice["event_id"], notice["user_id"], notice["kind"]
        if self.scope is not None and not self.scope.allows(actor, notice["group_id"]):
            await asyncio.to_thread(self.store.finish, event, actor, kind, "unknown")
            return True
        text = (f"Тайный Санта №{event}: назначения готовы. Отправьте /santa_my {event} в этот личный чат."
                if kind == "assignment" else
                f"Тайный Санта №{event}: срок подарка {when(notice['deadline'])}. Ваш получатель: /santa_my {event}.")
        html = False
        if kind == "assignment":
            try:
                data = await asyncio.to_thread(self.store.assignment, event, actor)
                if data:
                    label = await self.label(data["recipient_id"])
                    text = (f"Тайный Санта №{event}: ваш получатель — {label}. "
                            f"Бюджет до {data['budget']} GRAM; срок {when(data['deadline'])}.")
                    html = True
            except Exception:
                # Even if display metadata is unavailable, private recovery
                # via /santa_my still works once membership storage is online.
                pass
        state, retry_at = "sent", None
        try:
            await self.api.send(actor, text, private=True, html=html)
        except BotAPIError as exc:
            # A timeout/split response could mean delivery. Never replay it.
            # Only retry an explicit rate-limit rejection marked with a delay.
            if exc.code == 429 and exc.retry_after is not None:
                state, retry_at = "queued", int(time.time()) + exc.retry_after
            else:
                state = "unknown"
        await asyncio.to_thread(self.store.finish, event, actor, kind, state, retry_at)
        return True


def config():
    token = os.environ.get("FLYGRAM_SANTA_BOT_TOKEN", "").strip()
    base = os.environ.get("MTPROTO_BOT_API_URL", "").rstrip("/")
    path = Path(os.environ.get("FLYGRAM_SANTA_DB", "/data/flygram-santa.sqlite3"))
    parsed = urlsplit(base)
    if (not re.fullmatch(r"[1-9][0-9]{0,18}:[A-Za-z0-9_-]{12,200}", token)
            or parsed.scheme != "http" or not parsed.hostname or not parsed.hostname.endswith(".railway.internal")
            or parsed.port != 8081 or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise ValueError("Secret Santa requires dedicated native bot and trusted private Bot API address")
    # No extra bill, no default unmounted ephemeral storage.
    if not path.is_absolute() or not path.parent.is_dir():
        raise ValueError("Secret Santa requires an existing persistent folder")
    return token, base, path


async def run():
    token, base, path = config()
    scope = stage_scope()
    store = SantaStore(path)
    await asyncio.to_thread(store.setup)
    async with ClientSession(timeout=ClientTimeout(total=25), trust_env=False) as session:
        api = NativeBot(session, base, token)
        me = await api.call("getMe")
        name = me.get("username")
        if not me.get("is_bot") or not name or str(me.get("id")) != token.split(":")[0]:
            raise ValueError("Unexpected native bot identity")
        bot = SantaBot(store, api, scope=scope)
        offset = 0
        while True:
            try:
                for _ in range(10):
                    if not await bot.deliver_one():
                        break
                updates = await api.call("getUpdates", offset=offset, timeout=10, limit=50, allowed_updates=["message"])
                for update in updates:
                    try:
                        await bot.single(update, name)
                    except BotAPIError as exc:
                        # Do not replay a group side effect if the reply failed.
                        LOG.warning("Secret Santa reply was not confirmed (%d)", exc.code)
                    offset = max(offset, update["update_id"] + 1)
            except BotAPIError as exc:
                LOG.warning("Secret Santa polling unavailable (%d)", exc.code)
                await asyncio.sleep(max(10, exc.retry_after or 0))
            except Exception:
                # Never emit raw exceptions with transport or database credentials.
                LOG.warning("Secret Santa work deferred; check storage and read-only membership connection")
                await asyncio.sleep(15)


if __name__ == "__main__":
    asyncio.run(run())
