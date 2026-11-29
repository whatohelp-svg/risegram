"""Browser transport for the bot's admin routers, with isolated per-login FSM."""
import asyncio
import html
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
ASSETS = Path(__file__).with_name("admin_site")
output = ContextVar("web_admin_output")
codes = {}
sessions = {}


def panel_url():
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN") or urlsplit(config.WEBAPP_URL).netloc
    return f"https://{domain}/admin" if domain else ""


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
    screen: dict = field(default_factory=lambda: {"text": "", "buttons": []})


def buttons(rows):
    return [{"label": b.text, "action": b.callback_data} for row in rows for b in row
            if (b.callback_data or "").startswith(("adm:", "poststars:", "tst:"))]


class BrowserMessage(Message):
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
    async def answer(self, text=None, **kwargs):
        if text:
            output.get()["notice"] = text
        return True


async def account(actor):
    user = await db.get_by_telegram(actor)
    if not user:
        raise web.HTTPForbidden()
    if actor != config.OWNER_TELEGRAM_ID:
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


async def login(request):
    data = await payload(request)
    expire()
    item = codes.pop(str(data.get("code", "")).strip().lower(), None)
    if not item:
        raise web.HTTPUnauthorized()
    user = await account(item[0])
    token = secrets.token_urlsafe(32)
    sessions[token] = Session(item[0], int(user["tg_id"]))
    response = web.json_response({"ok": True})
    response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite="Strict",
                        max_age=3600, path="/")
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
    if not session:
        raise web.HTTPUnauthorized()
    async with session.lock:
        if sessions.get(token) is not session or session.deadline <= time.monotonic():
            raise web.HTTPUnauthorized()
        actor = session.actor
        user = await account(actor)
        if int(user["tg_id"]) != session.account_id:
            sessions.pop(token, None)
            raise web.HTTPUnauthorized()
        owner = actor == config.OWNER_TELEGRAM_ID
        mode = data.get("mode")
        if mode == "logout":
            sessions.pop(token, None)
            response = web.json_response({"ok": True})
            response.del_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="Strict")
            return response
        bot = request.app["bot"]
        fsm = FSMContext(session.storage, StorageKey(bot.id, actor, actor))
        nav = navigation(owner, 0)
        result = {}
        if mode == "overview":
            result.update(await dashboard())
            nav = navigation(owner, result["stats"]["scam_pending"])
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
        result.update(screen=session.screen, nav=nav, revision=session.revision, owner=owner,
                      input=await fsm.get_state() in input_states)
        return web.json_response(result)


def install(app):
    async def asset(request):
        name = request.path.rsplit("/", 1)[-1]
        return web.FileResponse(ASSETS / (name if name in ("panel.css","panel.js") else "index.html"))

    async def headers(request, response):
        if request.path == "/admin" or request.path.startswith("/admin/"):
            response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"})
    app.on_response_prepare.append(headers)
    for path in ("/admin", "/admin/", "/admin/panel.css", "/admin/panel.js"):
        app.router.add_get(path, asset)
    app.router.add_post("/admin/login", login)
    app.router.add_post("/admin/console", console)
