"""FlyIris runs on the private native FlyGram Bot API. Never log token-bearing URLs."""
import asyncio
import json
import logging
import time

from aiohttp import ClientSession, ClientTimeout

import config
import iris_moderation as iris
import native_economy as economy

ADMIN = "http://risegram-mtproto.railway.internal:2599"
API = "http://risegram-mtproto.railway.internal:8081"
OWNER = 1780243200
USERNAME = "FlyIrisBot"
LOG = logging.getLogger("flygram.flyiris")
HELP = """🌸 FlyIris · Помощник групп FlyGram

Добавьте @FlyIrisBot в супергруппу и дайте ему право блокировать участников.

⚠️ /warn @имя причина · /warnings · /unwarn · /clearwarn
🔇 /mute @имя 15м причина · /unmute
🚫 /ban @имя 1д причина · /unban
📌 /rules · /setrules текст · /stats

Вместо @имени можно ответить на сообщение. Сроки указывайте в минутах, часах или днях. Без срока мут длится час, бан действует до отмены."""
ACTIONS = {"mute":"🔇 Мут", "unmute":"🔊 Мут снят", "ban":"🚫 Бан", "unban":"✅ Бан снят",
           "warn":"⚠️ Варн", "unwarn":"✅ Варн снят", "clearwarn":"✅ Варны сняты", "warnings":"⚠️ Варны"}


async def identity():
    async with economy.transaction() as conn:
        owner = await (await conn.execute("""SELECT u.id FROM users u JOIN peer_usernames p
            ON p.peer_id=u.id AND p.peer_type='user' AND p.active AND p.username_lower='owner'
            WHERE u.id=%s AND u.deleted_at IS NULL AND NOT u.is_bot AND NOT u.support""", (OWNER,))).fetchone()
        if not owner:
            raise RuntimeError("Owner unavailable")
        row = await (await conn.execute("""SELECT u.id,b.owner_user_id,b.token_secret
            FROM users u LEFT JOIN bots b ON b.bot_user_id=u.id
            WHERE lower(u.username)=%s AND u.deleted_at IS NULL""", (USERNAME.lower(),))).fetchone()
        if row and (row["owner_user_id"] != OWNER or not row["token_secret"]):
            raise RuntimeError("Identity mismatch")
        return row


async def provision(session):
    if config.MTPROTO_ADMIN_API_URL != ADMIN or not config.MTPROTO_ADMIN_API_TOKEN:
        raise RuntimeError("Expected private FlyGram service")
    row = await identity()
    if not row:
        async with session.post(ADMIN + "/v1/bots/create", allow_redirects=False,
                headers={"Authorization": "Bearer " + config.MTPROTO_ADMIN_API_TOKEN},
                json={"command_id":"fly15-flyiris-create-v1", "actor":"flygram-owner",
                      "reason":"Restore FlyIris native group helper", "owner_user_id":OWNER,
                      "name":"FlyIris", "username":USERNAME}) as response:
            if response.status != 200 or (await response.json()).get("status") != "completed":
                raise RuntimeError("Create failed")
        row = await identity()
    if not row:
        raise RuntimeError("Bot unavailable")
    return row["id"], f"{row['id']}:{row['token_secret']}"


async def call(session, token, method, **params):
    async with session.post(f"{API}/bot{token}/{method}", json=params, allow_redirects=False) as response:
        data = await response.json(content_type=None)
        if not data.get("ok"):
            if method == "sendMessage" and response.status in (400, 403):
                LOG.warning("FlyIris cannot reply in this chat")
                return None
            raise RuntimeError("Bot API unavailable")
        return data["result"]


async def reply(message, token):
    sender = message.get("from") or {}
    if sender.get("is_bot") or not sender.get("id") or message.get("sender_chat"):
        return
    text = (message.get("text") or "").strip()
    if not text or message.get("date", 0) < time.time()-600:
        return
    word = text.split()[0].lower()
    cmd, _, suffix = word.lstrip("/").partition("@")
    if suffix and suffix != USERNAME.lower():
        return
    private = message["chat"]["type"] == "private"
    if cmd in ("start", "help", "помощь") and (word.startswith("/") or private):
        return HELP
    if cmd not in iris.ACTIONS and word.split("@")[0] not in ("/rules", "/setrules", "/stats"):
        return HELP if private else None
    if message["chat"]["type"] != "supergroup":
        return "Эта команда работает в супергруппе FlyGram. /help"
    response = await iris.moderate("Bearer " + token, {
        "chat_id": message["chat"]["id"], "message_id": message["message_id"], "user_id": sender["id"], "text": message["text"]})
    data = json.loads(response.body)
    if response.status >= 500 or response.status == 401:
        raise RuntimeError("Moderation unavailable")
    if not data.get("ok"):
        return data.get("error", "Действие недоступно")
    if "text" in data:
        return data["text"]
    action = data["action"]
    if action not in ACTIONS:
        return
    parts = [f"{ACTIONS[action]} · {data['target']}"]
    if "count" in data:
        parts.append(f"Активных предупреждений — {data['count']}")
    if action in ("mute", "ban", "warn"):
        parts.append(f"Срок — {data['duration']} сек." if data["duration"] else "Без срока")
        parts.append("Причина — " + data["reason"])
    return "\n".join(parts)


async def run(ready):
    await ready.wait()
    async with ClientSession(timeout=ClientTimeout(total=50), trust_env=False) as session:
        while True:
            try:
                uid, token = await provision(session)
                me = await call(session, token, "getMe")
                if me["id"] != uid or me["username"].lower() != USERNAME.lower():
                    raise RuntimeError("Identity mismatch")
                iris.BOT = uid
                LOG.info("FlyIris getMe verified")
                offset = 0
                first = True
                while True:
                    updates = await call(session, token, "getUpdates", offset=offset, limit=30,
                                         timeout=0 if first else 25)
                    if first:
                        LOG.info("FlyIris polling ready")
                        first = False
                    for update in updates:
                        message = update.get("message") or {}
                        answer = await reply(message, token)
                        if answer:
                            await call(session, token, "sendMessage", chat_id=message["chat"]["id"],
                                       text=answer, disable_web_page_preview=True)
                        offset = update["update_id"] + 1
            except Exception as error:
                LOG.warning("FlyIris retrying (%s)", type(error).__name__)
                await asyncio.sleep(20)


async def worker(app):
    if not config.CLEAN_RELAUNCH_BOOT:
        yield
        return
    task = asyncio.create_task(run(app["ledger_ready"]))
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
