"""Browser transport for the bot's admin routers, with isolated per-login FSM."""
import asyncio
import html
import hashlib
import os
import re
import secrets
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Chat, Message, User

import account_recovery
import config
import database as db

COOKIE = "__Host-rise-admin"
DEVICE_COOKIE = "__Host-fly-device"
ASSETS = Path(__file__).with_name("admin_site")
output = ContextVar("web_admin_output")
codes = {}
sessions = {}


def panel_url():
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN") or urlsplit(config.WEBAPP_URL).netloc
    return f"https://{domain}/admin/" if domain else ""


def expire():
    now = time.monotonic()
    for token, (_, deadline) in list(codes.items()):
        if deadline <= now:
            codes.pop(token, None)
    for token, session in list(sessions.items()):
        if session.deadline <= now:
            sessions.pop(token, None)


def issue_code(actor):
    expire()
    for token, (uid, _) in list(codes.items()):
        if uid == actor:
            codes.pop(token)
    token = secrets.token_hex(10)
    codes[token] = (actor, time.monotonic() + 180)
    return token


@dataclass
class Session:
    actor: int
    account_id: int
    deadline: float = field(default_factory=lambda: time.monotonic() + 3600)
    storage: MemoryStorage = field(default_factory=MemoryStorage)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    revision: int = 0
    remembered: bool = False
    screen: dict = field(default_factory=lambda: {"text": "", "buttons": []})


def buttons(rows):
    return [{"label": b.text, "action": b.callback_data, "style": getattr(b, "style", None)} for row in rows for b in row
            if (b.callback_data or "").startswith(("adm:", "poststars:", "tst:"))]


class BrowserMessage(Message):
    def workspace_table(self, title, columns, rows, actions, *, note="", kind="table"):
        entries = [{"cells": cells, "buttons": buttons([controls])} for cells, controls in rows]
        toolbar = buttons(actions)
        output.get()["screen"] = {
            "text": title, "buttons": toolbar + [item for row in entries for item in row["buttons"]],
            "table": {"columns": columns, "rows": entries, "actions": toolbar, "note": note, "kind": kind},
        }

    async def answer(self, text, reply_markup=None, **kwargs):
        out = output.get()
        screen = out.setdefault("screen", {"text": "", "buttons": []})
        plain = html.unescape(re.sub(r"<[^>]+>", "", text))
        screen["text"] = (screen["text"] + "\n" + plain).strip()
        if reply_markup:
            screen["buttons"] = buttons(reply_markup.inline_keyboard)
        return self

    edit_text = answer


class BrowserCallback(CallbackQuery):
    def workspace_table(self, *args, **kwargs):
        self.message.workspace_table(*args, **kwargs)

    def gift_catalog(self, rows, count, page, pages):
        items = [{"id": r["gift_id"], "title": r["title"]} for r in rows]
        choices = [{"label": i["title"], "action": "adm:localgift:pick:" + i["id"]} for i in items]
        if page:
            choices.append({"label": "Назад", "action": f"adm:localgifts:{page-1}"})
        if page + 1 < pages:
            choices.append({"label": "Далее", "action": f"adm:localgifts:{page+1}"})
        if config.is_owner_telegram(self.from_user.id):
            choices.append({"label":"Выдать обычный подарок", "action":"adm:localgift:standard"})
        choices.extend([{"label": "Обновить каталог", "action": "adm:localgift:refresh"},
                        {"label": "Мои дропы", "action": "adm:localgift:list"}])
        output.get()["screen"] = {"text": f"{count} коллекций · Страница {page+1} из {pages}",
                                  "buttons": choices, "gifts": items}

    def gift_editor(self, gift, upgrade):
        output.get()["screen"] = {"text": "", "editor": {"id": gift["gift_id"], "title": gift["title"],
                                                          "upgrade": upgrade},
                                  "buttons": [{"label": "В каталог", "action": "adm:localgifts:0"}]}

        if config.is_owner_telegram(self.from_user.id):
            output.get()["screen"]["buttons"].insert(0,
                {"label":"Выдать NFT без дропа" if upgrade else "Выдать без дропа", "action":"adm:localgift:give"})

    async def answer(self, text=None, **kwargs):
        if text:
            output.get()["notice"] = text
        return True


async def account(actor):
    user = await db.get_by_telegram(actor)
    if not user:
        raise web.HTTPForbidden()
    if not config.is_owner_telegram(actor):
        uid = int(user["tg_id"])
        if not await db.is_admin(uid) or await account_recovery.pending_for_local(uid):
            raise web.HTTPForbidden()
    return user


async def payload(request):
    if request.content_type != "application/json" or request.headers.get("X-RiseGram-Admin") != "1":
        raise web.HTTPForbidden()
    body = bytearray()
    async for chunk in request.content.iter_chunked(4096):
        body.extend(chunk)
        if len(body) > 16384:
            raise web.HTTPBadRequest()
    import json
    try:
        data = json.loads(body)
    except (ValueError, UnicodeError):
        raise web.HTTPBadRequest()
    if not isinstance(data, dict):
        raise web.HTTPBadRequest()
    return data


OWNER_TTL = 30 * 86400


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


async def revoke(actor):
    for code, (uid, _) in list(codes.items()):
        if uid == actor:
            codes.pop(code, None)
    for token, session in list(sessions.items()):
        if session.actor == actor:
            sessions.pop(token, None)
    await db.execute("DELETE FROM owner_web_sessions WHERE actor=?", (actor,))


def device_binding(request):
    # A separate random key survives browser / Android version changes.
    # Old sessions keep their original UA binding until renewed.
    device = request.headers.get("X-FlyGram-Device") or request.cookies.get(DEVICE_COOKIE, "")
    if re.fullmatch(r"[a-zA-Z0-9_-]{43}", device):
        return fingerprint("device:" + device)
    return fingerprint(request.headers.get("User-Agent", ""))


async def restored(request, token):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        return None
    row = await db.fetchone("""SELECT * FROM owner_web_sessions
        WHERE digest=? AND browser=? AND expires>?""",
        (fingerprint(token), device_binding(request), int(time.time())))
    if not row or not config.is_owner_telegram(row["actor"]):
        return None
    return sessions.setdefault(token, Session(row["actor"], row["account_id"],
        deadline=time.monotonic() + row["expires"] - time.time(), remembered=True))


async def login(request):
    data = await payload(request)
    expire()
    item = codes.pop(str(data.get("code", "")).strip().lower(), None)
    if not item:
        raise web.HTTPUnauthorized()
    user = await account(item[0])
    token = secrets.token_urlsafe(32)
    actor, uid = item[0], int(user["tg_id"])
    owner = config.is_owner_telegram(actor)
    ttl = OWNER_TTL if owner and data.get("remember") is True else 3600
    device = ""
    if ttl == OWNER_TTL:
        if data.get("bindDevice") is True:
            device = secrets.token_urlsafe(32)
        now = int(time.time())
        await db.execute("DELETE FROM owner_web_sessions WHERE expires<=?", (now,))
        await db.execute("INSERT INTO owner_web_sessions VALUES (?,?,?,?,?)",
                         (fingerprint(token), actor, uid,
                          fingerprint("device:" + device) if device else device_binding(request), now + ttl))
    await db.log_admin_action(uid, "Вход в веб-панель" + (" · запомнить устройство" if ttl == OWNER_TTL else ""))
    sessions[token] = Session(actor, uid, deadline=time.monotonic() + ttl, remembered=ttl == OWNER_TTL)
    response = web.json_response({"ok": True, "remembered": ttl == OWNER_TTL},
                                 headers={"Cache-Control": "no-store"})
    if device:
        response.set_cookie(DEVICE_COOKIE, device, secure=True, httponly=True, samesite="Strict",
                            max_age=ttl, path="/")
    response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite="Strict",
                        max_age=ttl, path="/")
    return response


def navigation(owner, pending):
    from admin import home_actions
    return buttons(home_actions(owner, 0, pending) + home_actions(owner, 1, pending))


async def dashboard():
    from datetime import datetime, timedelta, timezone
    stats = await db.stats()
    today = datetime.now(timezone.utc).date()
    days = [str(today - timedelta(days=i)) for i in reversed(range(7))]
    rows = await db.fetchall("SELECT substr(created_at,1,10) AS day, count(*) AS n FROM users WHERE created_at>=? GROUP BY 1", (days[0],))
    counts = {row["day"]: row["n"] for row in rows}
    return {"stats": stats, "days": [[d, counts.get(d, 0)] for d in days]}


async def console(request):
    from admin import admin_router, Adm
    from channel_stars_owner import router as post_router
    from support_console import support_router, Work
    from tester import tester_router, TesterFlow
    input_states = (Adm.input.state, Work.text.state, TesterFlow.bug.state)

    data = await payload(request)
    expire()
    token = request.cookies.get(COOKIE, "")
    session = sessions.get(token)
    if not session or session.remembered:
        session = await restored(request, token)
    if not session:
        raise web.HTTPUnauthorized()
    async with session.lock:
        if sessions.get(token) is not session or session.deadline <= time.monotonic():
            raise web.HTTPUnauthorized()
        actor = session.actor
        user = await account(actor)
        if int(user["tg_id"]) != session.account_id:
            await revoke(actor)
            raise web.HTTPUnauthorized()
        owner = config.is_owner_telegram(actor)
        mode = data.get("mode")
        if mode == "logout":
            await db.execute("DELETE FROM owner_web_sessions WHERE digest=?", (fingerprint(token),))
            sessions.pop(token, None)
            response = web.json_response({"ok": True})
            response.del_cookie(DEVICE_COOKIE, path="/", secure=True, httponly=True, samesite="Strict")
            response.del_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="Strict")
            return response
        ready = request.app.get("ledger_ready")
        offline = ready is not None and not ready.is_set()
        if offline and mode not in ("overview", "analytics", "current"):
            raise web.HTTPServiceUnavailable(headers={"Retry-After": "30"})
        bot = request.app["bot"]
        fsm = FSMContext(session.storage, StorageKey(bot.id, actor, actor))
        is_summary = mode in ("overview", "analytics")
        result = await dashboard() if is_summary else {}
        pending = (result["stats"]["scam_pending"] if is_summary else
                   await db.scalar("SELECT COUNT(*) FROM scam_requests WHERE status='pending'"))
        nav = navigation(owner, pending)
        if offline:
            nav = [item for item in nav if item["action"] == "adm:stats"]
            result["notice"] = "База FlyGram недоступна. Доступна статистика бота. Изменения временно приостановлены."
        if is_summary:
            if session.screen["text"] or session.screen["buttons"] or await fsm.get_state():
                await fsm.clear()
                session.screen = {"text": "", "buttons": []}
                session.revision += 1
        elif mode == "dropPreview":
            from datetime import datetime, timezone
            from gift_admin import ALMATY, confirmation
            form = data.get("value")
            editor = session.screen.get("editor")
            draft = await fsm.get_data()
            if data.get("revision") != session.revision or not editor or draft.get("act") != "localgift_qty" or draft.get("gift_id") != editor["id"]:
                raise web.HTTPConflict()
            if not isinstance(form, dict) or any(type(form.get(k)) is not int or not 1 <= form[k] <= 2**31-1 for k in ("qty", "price")):
                raise web.HTTPBadRequest(text="Укажите целые цену и количество от 1 до 2 147 483 647.")
            if type(form.get("upgrade")) is not bool or (form["upgrade"] and not editor["upgrade"]):
                raise web.HTTPBadRequest(text="Улучшение недоступно.")
            start = None
            if form.get("when") == "later":
                try:
                    start_time = datetime.strptime(form["start"], "%Y-%m-%dT%H:%M").replace(tzinfo=ALMATY)
                    if start_time <= datetime.now(timezone.utc):
                        raise ValueError()
                    start = start_time.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                except (KeyError, TypeError, ValueError):
                    raise web.HTTPBadRequest(text="Укажите будущую дату и время по UTC+5.")
            elif form.get("when") != "now":
                raise web.HTTPBadRequest(text="Выберите время начала продаж.")
            await fsm.update_data(act="localgift_confirm", qty=form["qty"], price=form["price"],
                                  upgrade=form["upgrade"], starts_at=start)
            msg = BrowserMessage(message_id=1, chat=Chat(id=actor,type="private"), date=int(time.time()))
            captured = {}
            ctx = output.set(captured)
            try:
                await confirmation(msg, fsm)
            finally:
                output.reset(ctx)
            session.screen = captured["screen"]
            session.revision += 1
        elif mode in ("action", "input", "command"):
            if data.get("revision") != session.revision:
                raise web.HTTPConflict()
            text = data.get("value")
            if not isinstance(text, str) or not text.strip() or len(text) > 4096:
                raise web.HTTPBadRequest()
            if mode == "action" and text not in {b["action"] for b in nav + session.screen["buttons"]}:
                raise web.HTTPForbidden()
            raw_state = await fsm.get_state()
            if mode == "input" and raw_state not in input_states:
                raise web.HTTPConflict()
            if mode == "command":
                if not text.startswith("/") or text.split()[0] in ("/webadmin",) or "@" in text.split()[0]:
                    raise web.HTTPBadRequest()
                await fsm.clear()
                raw_state = None
            person = User(id=actor, first_name=user.get("name") or "Admin", is_bot=False)
            msg = BrowserMessage(message_id=secrets.randbits(61), chat=Chat(id=actor,type="private"),
                                 from_user=person, date=int(time.time()), text=text).as_(bot)
            event = msg
            kind = "message"
            if mode == "action":
                event = BrowserCallback(id=secrets.token_hex(12), from_user=person, chat_instance=token[:12],
                                        data=text, message=msg).as_(bot)
                kind = "callback_query"
            # A slash command can only enter the allowlisted admin routers.
            if mode == "input" and text.startswith("/"):
                raise web.HTTPBadRequest(text="Используйте отдельное поле команд.")
            session.revision += 1
            captured = {}
            ctx = output.set(captured)
            try:
                for router in (post_router, support_router, admin_router, tester_router):
                    handled = await router.propagate_event(kind, event, bot=bot, state=fsm,
                                                           raw_state=raw_state, user=user)
                    if handled is not UNHANDLED:
                        break
                else:
                    captured["notice"] = "Команда недоступна."
            finally:
                output.reset(ctx)
            if "screen" in captured:
                session.screen = captured["screen"]
            result["notice"] = captured.get("notice")
        elif mode != "current":
            raise web.HTTPBadRequest()
        can_input = await fsm.get_state() in input_states
        result.update(screen=session.screen, nav=nav, revision=session.revision, owner=owner,
                      input=can_input, field=(await fsm.get_data()).get("act") if can_input else None)
        return web.json_response(result)


def install(app, ready=None):
    if ready is not None:
        app["ledger_ready"] = ready

    async def redirect(request):
        raise web.HTTPFound("/admin/")

    app.router.add_get("/admin", redirect)
    async def asset(request):
        name = request.path.rsplit("/", 1)[-1]
        return web.FileResponse(ASSETS / (name if name in ("panel.css","panel.js","nav-icons.svg","lucide-LICENSE.txt") else "index.html"))

    async def headers(request, response):
        if request.path.startswith("/admin/"):
            response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"})
    app.on_response_prepare.append(headers)
    for path in ("/admin/", "/admin/panel.css", "/admin/panel.js", "/admin/nav-icons.svg", "/admin/lucide-LICENSE.txt"):
        app.router.add_get(path, asset)
    app.router.add_static("/admin/gifts/", ASSETS / "gifts")
    app.router.add_post("/admin/login", login)
    app.router.add_post("/admin/console", console)
