"""bot.py — основной бот FlyGram: авторизация, магазин (Telegram Stars), номера, NFT, игры.

Запуск:  python bot.py
Админка: владелец /owner, администраторы и тестеры /admin.
"""
from __future__ import annotations

import asyncio
import os
from urllib.parse import urlsplit
import logging
import math
import re
import secrets
import sqlite3
import time

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery

import config
import database as db
import gift_drops
import native_economy as economy
import donat_native as native_shop
import psycopg
from admin import admin_router
from support_console import support_router
import account_recovery as recovery
from aiohttp import ClientError
from api import native_wallet, client_wallet_line, prepare_ledger, start_api, sync_collectible_usernames, sync_mtproto_verification
from ui import back_row, btn, cancel_kb, esc, fmt_num, kb, safe_send, show

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("risegram")

router = Router(name="main")
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{3,31}$")
CHANNEL_RE = re.compile(r"^[a-z][a-z0-9_]{3,31}$")


class Flow(StatesGroup):
    custom_stars = State()
    gift_target = State()
    verify_channel = State()
    native_chat_target = State()
    hold_target = State()
    native_chat_username = State()
    scam_target = State()
    scam_reason = State()
    number_custom = State()
    nft_name = State()
    transfer_target = State()
    transfer_amount = State()
    game_bet = State()
    market_price = State()
    support_message = State()
    panel_search = State()
    migrate_number = State()


# ═══════════════════════════ защита, бан, техработы ═════════════════════════

_last_click: dict[int, float] = {}


async def _reply_block(event, text: str) -> None:
    if isinstance(event, CallbackQuery):
        await event.answer(text, show_alert=True)
    else:
        await event.answer(text)


class GuardMiddleware(BaseMiddleware):
    """Регистрирует пользователя, режет спам, проверяет бан и техработы, сбрасывает FSM при нажатии кнопок."""

    async def __call__(self, handler, event, data):
        tg_user = getattr(event, "from_user", None)
        if tg_user is None or tg_user.is_bot:
            return await handler(event, data)
        ready = data.get("ledger_ready")
        offline = ready is not None and not ready.is_set()
        if isinstance(event, Message) and event.chat.type != "private" and offline:
            return
        if isinstance(event, Message) and event.chat.type != "private":
            return await handler(event, data)
        is_cb = isinstance(event, CallbackQuery)
        if is_cb:
            t = time.monotonic()
            if t - _last_click.get(tg_user.id, 0.0) < 0.3:
                await event.answer("Не так быстро 🙂")
                return
            _last_click[tg_user.id] = t
            if len(_last_click) > 20000:
                _last_click.clear()
        if isinstance(event, Message) and event.chat.type == "private":
            command = (event.text or "").strip()
            state = data.get("state")
            # Handle security commands before the wallet, ledger and any pending FSM input.
            action = command.split(" ", 1)[0].split("@", 1)[0].lower()
            if action in ("/webadmin", "/webout") and not event.successful_payment:
                import web_admin
                if action == "/webout":
                    await web_admin.revoke(tg_user.id)
                    return await event.answer("Коды и сеансы веб-панели отозваны.")
                if config.is_owner_telegram(tg_user.id):
                    await db.get_or_create_user(tg_user.id, tg_user.full_name or "User", tg_user.username)
                try:
                    await web_admin.account(tg_user.id)
                except web_admin.web.HTTPForbidden:
                    return await event.answer("Нет доступа к веб-панели для выбранного аккаунта.")
                if state:
                    await state.clear()
                from admin import web_admin_login
                return await web_admin_login(event)
            if command in ("/unsubscribe", "/start unsubscribe"):
                await db.set_newsletter(tg_user.id, False)
                return await event.answer("Рассылка новостей отключена. Коды входа и чеки приходят отдельно.")
            if command in ("/support", "/start support", "/start data_request") and state:
                await state.clear()
                await state.set_state(Flow.support_message)
                return await event.answer(
                    "Опишите, какие данные или аккаунт вы хотите удалить. Не присылайте пароль или код. /cancel — отмена."
                    if command.endswith("data_request") else "Напишите вопрос в поддержку. /cancel — отмена.")
            if offline and state and command == "/start":
                await state.clear()
            if state and await state.get_state() == Flow.support_message.state:
                if command == "/cancel":
                    await state.clear()
                    return await event.answer("Обращение отменено.")
                if command and not command.startswith("/"):
                    account = await db.get_by_telegram(tg_user.id)
                    if not account and offline:
                        account = await db.get_or_create_user(tg_user.id, tg_user.full_name or "User", tg_user.username)
                    if account:
                        return await msg_support(event, state, account)
        if offline:
            if isinstance(event, Message) and event.successful_payment:
                # A receipt can arrive for an invoice approved before the outage.
                return await on_paid(event)
            state = data.get("state")
            panel_command = "" if is_cb else command.partition(" ")[0].partition("@")[0]
            if is_cb and (not isinstance(event.message, Message) or event.message.chat.type != "private"):
                return await event.answer()
            action = (event.data or "") if is_cb else ""
            searching = (not is_cb and not panel_command.startswith("/") and state
                         and await state.get_state() == Flow.panel_search.state)
            if panel_command in ("/owner", "/admin", "/webadmin") or action.startswith("adm:") or searching:
                from web_admin import account
                from aiohttp.web import HTTPForbidden
                import admin
                if panel_command == "/owner" and not config.is_owner_telegram(tg_user.id):
                    return await event.answer("Эта команда доступна владельцам FlyGram.")
                if config.is_owner_telegram(tg_user.id) and not is_cb:
                    await db.get_or_create_user(tg_user.id, tg_user.full_name or "User", tg_user.username)
                try:
                    user = await account(tg_user.id)
                except HTTPForbidden:
                    return await _reply_block(event, "Вход в панель доступен администраторам FlyGram.")
                if panel_command == "/webadmin":
                    return await admin.web_admin_login(event)
                if searching:
                    await state.clear()
                    await state.update_data(panel_query=command[:128])
                    return await admin.screen_users(event, 0, command[:128])
                if is_cb:
                    await event.answer()
                if panel_command or action in ("adm:home", "adm:home:0", "adm:home:1"):
                    if state:
                        await state.clear()
                    return await admin.home_screen(event, user, int(action == "adm:home:1"), offline=True)
                if action == "adm:usearch":
                    await state.set_state(Flow.panel_search)
                    return await show(event, "Введите @юзернейм, имя или номер игрока.", kb(admin.home_row()))
                if re.fullmatch(r"adm:users:[0-9]{1,8}", action):
                    query = (await state.get_data()).get("panel_query", "") if state else ""
                    return await admin.screen_users(event, int(action.split(":")[2]), query)
                if re.fullmatch(r"adm:u:[0-9]{1,18}", action):
                    return await admin.screen_user(event, int(action.split(":")[2]), offline=True)
                read_pages = {"buys": admin.screen_buys, "buy": admin.screen_buy, "logs": admin.screen_logs,
                              "mkt": admin.screen_market, "nfts": admin.screen_nfts, "scam": admin.screen_scam}
                page_match = re.fullmatch(r"adm:(\w+):([0-9]{1,18})", action)
                if page_match and page_match[1] in read_pages:
                    return await read_pages[page_match[1]](event, int(page_match[2]))
                read_sections = {"adm:stats": admin.screen_stats, "adm:feat": admin.screen_features,
                                 "adm:tasks": admin.screen_tasks, "adm:testers": admin.screen_testers,
                                 "adm:legacy": admin.screen_legacy}
                if config.is_owner_telegram(tg_user.id):
                    read_sections["adm:admins"] = admin.screen_admins
                if action in read_sections:
                    return await read_sections[action](event)
                if action == "adm:noop":
                    return
                return await show(event, "Для этого действия требуется подключение к базе FlyGram.", kb(admin.home_row()))
            if action == "menu:support" and state:
                await event.answer()
                return await cb_support(event, state)
            public_actions = {"menu:main", "menu:number", "menu:help", "menu:more", "menu:purchases",
                              "accounts:list", "menu:settings"}
            if (action in public_actions or panel_command == "/start" or action.startswith("terms:")):
                user = await db.get_or_create_user(tg_user.id, tg_user.full_name or "User", tg_user.username)
                if not config.is_owner_telegram(tg_user.id):
                    if user.get("banned") or await recovery.pending_for_local(int(user["tg_id"])):
                        return await _reply_block(event, "Аккаунт ограничен. Обратитесь в /support.")
                    if await db.get_meta("maintenance") == "1" and not await db.is_admin(int(user["tg_id"])):
                        return await _reply_block(event, "Идут технические работы.")
                if state:
                    await state.clear()
                if action == "menu:settings":
                    await event.answer()
                    return await settings_screen(event, user)
                if action == "menu:main" or panel_command == "/start":
                    import terms_policy
                    if is_cb:
                        await event.answer()
                    if not await terms_policy.accepted(int(user["tg_id"])):
                        return await show(event, terms_policy.PROMPT, terms_policy.markup())
                    return await show(event, await main_text(user, offline=True), main_kb())
                if not action.startswith("terms:"):
                    await event.answer()
                data["user"] = user
                return await handler(event, data)
            if is_cb:
                return await event.answer("Раздел временно недоступен. Поддержка доступна по /support.", show_alert=True)
            import terms_policy
            return await show(event,
                "FlyGram работает в ограниченном режиме. Вход и операции с балансом временно недоступны. "
                "Чтобы написать в поддержку, отправьте /support.",
                kb([btn("Написать в поддержку", "menu:support")],
                                [btn("Открыть сайт", url=terms_policy.BASE)],
                                [btn("Правила проекта", url=terms_policy.RULES_URL)]))

        user = await db.get_or_create_user(tg_user.id, tg_user.full_name or "User", tg_user.username)
        data["user"] = user
        # A recoverable admin deletion remains attached to the *same* account.
        # Don't auto-provision a new identity or allow ordinary bot actions while
        # the server has the account frozen. Pending paid invoices still settle.
        if (not config.is_owner_telegram(tg_user.id) and
                not (isinstance(event, Message) and event.successful_payment) and
                await recovery.pending_for_local(int(user["tg_id"]))):
            await _reply_block(event, "♻️ Аккаунт ожидает удаления. Обратитесь к администрации для восстановления")
            return
        try:
            wallet = await native_wallet(user)
        except (ClientError, TimeoutError):
            wallet = None
        user.update(wallet or {"risestars": None, "gram_balance": None})
        try:
            await sync_collectible_usernames(int(user["tg_id"]))
            await sync_mtproto_verification(int(user["tg_id"]))
        except Exception:
            logging.getLogger("risegram.bot").debug("FlyGram account sync deferred", exc_info=True)
        if isinstance(event, Message) and event.successful_payment:
            # Деньги уже списаны Telegram: товар выдаём всегда, даже при бане или техработах,
            # иначе человек заплатил бы и ничего не получил (и возврата тоже не было бы).
            result = await handler(event, data)
            try:
                await sync_collectible_usernames(int(user["tg_id"]))
                await sync_mtproto_verification(int(user["tg_id"]), force=True)
            except Exception:
                logging.getLogger("risegram.bot").debug("post-payment FlyGram sync deferred", exc_info=True)
            return result
        is_admin = config.is_owner_telegram(tg_user.id) or await db.is_admin(int(user["tg_id"]))
        data["is_admin"] = is_admin
        if user.get("banned") and not is_admin and not (is_cb and (event.data or "").startswith("accounts:")):
            await _reply_block(event, "❌ Ваш аккаунт заблокирован.")
            return
        if not is_admin and await db.get_meta("maintenance") == "1":
            await _reply_block(event, "🛠 Технические работы. Загляните позже.")
            return
        if is_cb and not (event.data or "").startswith("adm:"):
            state = data.get("state")
            if state:
                await state.clear()
        try:
            return await handler(event, data)
        except economy.WalletError as exc:
            return await _reply_block(event, str(exc))
        finally:
            try:
                await sync_collectible_usernames(int(user["tg_id"]))
            except Exception:
                logging.getLogger("risegram.bot").debug("collectible username post-handler sync deferred", exc_info=True)
            if is_cb:
                try:
                    await event.answer()
                except Exception:  # уже отвечали
                    pass


async def need_feature(event, name: str) -> bool:
    if await db.is_feature_on(name):
        return True
    text = "🔒 Раздел временно отключён."
    if isinstance(event, CallbackQuery):
        await event.answer(text, show_alert=True)
    else:
        await event.answer(text)
    return False


# ═══════════════════════════ главное меню ═══════════════════════════════════


async def badges(user: dict) -> str:
    parts = []
    if user.get("verified_risegram"):
        parts.append("☑️ Верификация FlyGram")
    if user.get("verified_major"):
        parts.append("💠 Верификация Major")
    if await db.fetchone("SELECT 1 AS x FROM purchased_profile_marks WHERE tg_id=? AND issuer='risegramclub'", (user["tg_id"],)):
        parts.append("🟢 FlyGram Club · платная метка")
    role = await db.account_role(int(user["tg_id"]))
    if role:
        parts.append("🛡 " + role)
    labels = set(await db.risk_labels(user.get("username"))) | set(await db.risk_labels(user.get("active_username")))
    if "SCAM" in labels or await db.is_scam_target(user.get("username")) or await db.is_scam_target(user.get("active_username")):
        parts.append("⚠️ SCAM")
    if "FAKE" in labels:
        parts.append("⚠️ FAKE")
    return (" · " + " · ".join(parts)) if parts else ""


async def main_text(user: dict, *, offline=False) -> str:
    balance = "Баланс приложения временно недоступен" if offline else await client_wallet_line(user)
    return (
        f"💼 <b>{config.BRAND}</b>\n\n"
        f"📞 <b>Номер:</b> <code>{esc(user['phone'])}</code>\n"
        f"👤 <b>Аккаунт:</b> {esc(user.get('name') or 'User')} · ID <code>{user['rise_id']}</code>{await badges(user)}\n"
        f"{balance}\n"
        f"Выберите действие ниже или откройте приложение."
    )


def webapp_button(style: str | None = "primary"):
    if config.WEBAPP_URL:
        return btn("📱 Открыть приложение", web_app=config.WEBAPP_URL, style=style)
    return btn("📱 Открыть приложение", "menu:webapp", style=style)


def local_miniapp_url() -> str:
    """Always prefer the public HTTPS domain of this Railway service."""
    raw = (os.environ.get("RAILWAY_PUBLIC_DOMAIN") or "").strip()
    domain = raw.split("/", 1)[0]
    if domain and "/" not in domain and ":" not in domain:
        return f"https://{domain}/miniapp"
    if config.WEBAPP_URL.startswith("https://"):
        origin = urlsplit(config.WEBAPP_URL)
        if origin.hostname:
            return f"{origin.scheme}://{origin.netloc}/miniapp"
    return ""


def main_kb():
    return kb(
        [btn("🔒 Код входа", "menu:code", style="primary"), btn("📞 Мой номер", "menu:number")],
        [btn("👥 Мои аккаунты", "accounts:list"), btn("💎 Донат", "donat:hub")],
        [btn("📱 Открыть приложение", web_app=local_miniapp_url(), style="primary")] if local_miniapp_url() else [webapp_button("primary")],
        [btn("🕒 Мои покупки", "menu:purchases"), btn("ℹ️ Как это работает", "menu:help")],
        [btn("🆘 Поддержка", "menu:support"), btn("Правила проекта", url="https://flygram15.up.railway.app/rules")],
        [btn("⚙️ Настройки", "menu:settings"), btn("✨ Ещё", "menu:more")],
    )


@router.message(Command("credits"))
async def cmd_credits(message: Message):
    await message.answer("FlyGram · данные коллекционных моделей: @GiftChanges / api.changes.tg")


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, user: dict):
    await state.clear()
    import terms_policy
    if not await terms_policy.accepted(int(user["tg_id"])):
        return await show(message,terms_policy.PROMPT,terms_policy.markup())
    if (message.text or "").split(maxsplit=1)[1:] == ["games"]:
        await games_hub(message, user)
        return
    await message.answer(await main_text(user), reply_markup=main_kb())


@router.callback_query(F.data == "menu:main")
async def cb_main(call: CallbackQuery, user: dict):
    import terms_policy
    if not await terms_policy.accepted(int(user["tg_id"])):
        return await show(call,terms_policy.PROMPT,terms_policy.markup())
    await show(call, await main_text(user), main_kb())


async def accounts_menu(event, user: dict):
    for account in await db.accounts_for_telegram(event.from_user.id):
        await db.reconcile_number_accounts(account['tg_id'])
    rows = await db.accounts_for_telegram(event.from_user.id)
    text = "👥 <b>Мои аккаунты</b>\n\nКаждый номер — отдельный аккаунт FlyGram.\n"
    buttons = []
    for account in rows:
        label = f"{account['phone']} (@{account['username'] or '—'})"
        mark = "🟢 " if account["tg_id"] == user["tg_id"] else ""
        text += f"\n{mark}{esc(label)} · ID <code>{account['rise_id']}</code>"
        buttons.append([btn((mark + label)[:60], f"accounts:select:{account['tg_id']}")])
    buttons.append([btn("➕ Создать аккаунт с выданным номером", "my:items")])
    await show(event, text, kb(*buttons, back_row()))


@router.message(Command("accounts"))
@router.callback_query(F.data == "accounts:list")
async def cb_accounts(event, user: dict):
    await accounts_menu(event, user)


@router.callback_query(F.data.startswith("accounts:select:"))
async def accounts_select(call: CallbackQuery, state: FSMContext):
    raw = call.data.rsplit(":", 1)[-1]
    if not raw.isdigit() or not await db.select_telegram_account(call.from_user.id, int(raw)):
        return await call.answer("Аккаунт не найден", show_alert=True)
    await state.clear()
    account = await db.get_user(int(raw))
    if account.get("banned"):
        return await call.answer("Аккаунт заблокирован", show_alert=True)
    await cb_main(call, account)


@router.callback_query(F.data == "menu:webapp")
async def cb_webapp(call: CallbackQuery):
    await call.answer("Приложение пока не подключено. Владелец ещё не указал ссылку.", show_alert=True)




@router.message(Command("support"))
async def cmd_support(message: Message, state: FSMContext):
    await state.set_state(Flow.support_message)
    await message.answer("🆘 <b>Поддержка FlyGram</b>\n\nНапишите вопрос одним сообщением (до 3000 символов)\n/cancel — отмена")


@router.callback_query(F.data == "menu:support")
async def cb_support(call: CallbackQuery, state: FSMContext):
    await state.set_state(Flow.support_message)
    await show(call, "🆘 <b>Поддержка FlyGram</b>\n\nНапишите вопрос одним сообщением (до 3000 символов)\n/cancel — отмена", kb([btn("🏠 Меню", "menu:main")]))


@router.message(StateFilter(Flow.support_message), F.text)
async def msg_support(message: Message, state: FSMContext, user: dict):
    content = (message.text or "").strip()
    if not content or len(content) > 3000:
        await message.answer("❌ Вопрос должен содержать от 1 до 3000 символов")
        return
    ticket_id = await db.create_support_ticket(int(user["tg_id"]), content)
    await state.clear()
    note = (f"🆘 <b>Тикет #{ticket_id}</b>\n"
            f"От: {esc(db.shown_username(user))} · ID <code>{user['tg_id']}</code>\n\n"
            f"{esc(content)}\n\nОтветить: <code>/reply {ticket_id} ваш ответ</code>")
    delivered = await safe_send(message.bot, config.OWNER_ID, note)
    if not delivered:
        log.warning("Support ticket %s saved but owner notification could not be delivered", ticket_id)
    await message.answer(f"✅ Обращение #{ticket_id} зарегистрировано\nОтвет придёт сюда от бота FlyGram", reply_markup=main_kb())

# ─── код входа и номер ──────────────────────────────────────────────────────


async def code_screen(event, user: dict, *, refresh_local: bool = False):
    if not await need_feature(event, "auth_numbers"):
        return
    import terms_policy
    if not await terms_policy.accepted(int(user["tg_id"])):
        return await show(event,terms_policy.PROMPT,terms_policy.markup())
    row = await db.get_active_code(user["tg_id"])
    if row is None and refresh_local and not config.API_SECRET:
        # API не подключено — выдаём код прямо из бота (как в старой версии)
        await db.issue_auth_code(user["tg_id"])
        row = await db.get_active_code(user["tg_id"])
    text = f"🔒 <b>Код входа</b>\n\n📞 Номер: <code>{esc(user['phone'])}</code>\n"
    if row:
        left = max(1, int((_parse_ts(row["expires_at"]) - time.time()) // 60) + 1)
        text += f"Ваш код: <code>{esc(row['code'])}</code>\nДействует ещё около {left} мин. Никому его не сообщайте."
    else:
        text += "Кода пока нет. Запросите вход по этому номеру в приложении — код придёт сюда."
    markup = kb(
        [btn("🔄 Код входа", "menu:code:refresh", style="primary"), btn("📞 Мой номер", "menu:number")],
        [btn("🏠 Меню", "menu:main")],
    )
    await show(event, text, markup)


def _parse_ts(s: str) -> float:
    import calendar
    import time as _t

    return calendar.timegm(_t.strptime(s, "%Y-%m-%d %H:%M:%S"))


@router.message(Command("terms"))
async def cmd_terms(message: Message):
    import terms_policy
    await show(message,terms_policy.PROMPT,terms_policy.markup())


@router.message(Command("rules"))
async def cmd_rules(message: Message):
    import terms_policy
    return await message.answer("Правила проекта FlyGram", reply_markup=kb([btn("Открыть правила", url=terms_policy.RULES_URL)]))


@router.callback_query(F.data.startswith("purchase_terms:"))
async def cb_purchase_terms(call:CallbackQuery,user:dict):
    import terms_policy
    uid=int(user["tg_id"])
    if call.data=="purchase_terms:decline:"+terms_policy.PURCHASE_VERSION:
        return await show(call,"Покупка отменена. Средства не списаны.",kb(back_row("menu:main")))
    if call.data!="purchase_terms:accept:"+terms_policy.PURCHASE_VERSION:
        return await call.answer("Редакция изменилась. Открой магазин заново",show_alert=True)
    if await db.telegram_chat_id(uid)!=call.from_user.id:
        return await call.answer("Не удалось подтвердить аккаунт",show_alert=True)
    await terms_policy.accept_purchase(uid)
    return await show(call,"✅ Условия покупки приняты. Выбери товар заново — повторно принимать условия не нужно.",kb([btn("Донат","donat:hub"),btn("Маркет","market:hub")],back_row("menu:main")))


@router.callback_query(F.data.startswith("terms:"))
async def cb_terms(call:CallbackQuery,user:dict):
    import terms_policy
    parts = call.data.split(":")
    if len(parts) not in (3,4) or parts[2] != terms_policy.VERSION:
        return await call.answer("Редакция изменилась. Открой /terms",show_alert=True)
    uid = int(user["tg_id"])
    if len(parts) == 4:
        if not parts[3].isdigit():
            return await call.answer("Аккаунт не найден",show_alert=True)
        uid = int(parts[3])
    if await db.telegram_chat_id(uid) != call.from_user.id:
        return await call.answer("Не удалось подтвердить аккаунт",show_alert=True)
    if parts[1] == "decline":
        terms_policy.PENDING.pop(uid,None)
        return await show(call,"Вход отменён. Чтобы продолжить позже, открой /terms.",kb(back_row("menu:main")))
    if parts[1] != "accept":
        return await call.answer("Неизвестное действие",show_alert=True)
    sent=await terms_policy.confirm(call.bot,uid)
    if sent:
        return await show(call,"✅ Условия приняты. Код отправлен отдельным сообщением.",kb([btn("Код входа","menu:code")],back_row("menu:main")))
    await show(call,await main_text(user),main_kb())


@router.message(Command("code"))
async def cmd_code(message: Message, user: dict):
    await code_screen(message, user, refresh_local=True)


@router.callback_query(F.data == "menu:code")
async def cb_code(call: CallbackQuery, user: dict):
    await code_screen(call, user, refresh_local=True)


@router.callback_query(F.data == "menu:code:refresh")
async def cb_code_refresh(call: CallbackQuery, user: dict):
    await code_screen(call, user, refresh_local=True)


@router.callback_query(F.data == "menu:number")
async def cb_number(call: CallbackQuery, user: dict):
    if not await need_feature(call, "auth_numbers"):
        return
    text = f"📞 <b>Ваш номер</b>\n\n<b>Номер:</b> <code>{esc(user['phone'])}</code>"
    await show(call, text, kb([btn("🔒 Код входа", "menu:code", style="primary")], [btn("🏠 Меню", "menu:main")]))


# ─── помощь и настройки ─────────────────────────────────────────────────────

HELP_TEXT = (
    "ℹ️ <b>Как это работает</b>\n\n"
    "1. Откройте «Мой номер» — бот покажет ваш номер.\n"
    f"2. В приложении {config.BRAND} запросите вход по этому номеру.\n"
    "3. Код придёт сюда.\n\n"
    "💎 В разделе «Донат» — RiseStars, верификация, метки SCAM, номера +888 и NFT-юзернеймы. "
    "Оплата звёздами Telegram.\n"
    "Всё купленное действует внутри экосистемы FlyGram, а не в официальном Telegram.\n\n"
    "/start — меню\n/shop — донат\n/code — код входа\n"
    f"/doxnumber — номер +1 с бонусом {config.CURRENCY_NAME}\n/migrate — привязать старый номер\n"
    "/top — топ игроков\n/bonus — ежедневный бонус\n/games — Crash Rocket и Хай-Лоу\n/market — маркет\n/send — перевод"
)


@router.callback_query(F.data == "menu:help")
async def cb_help(call: CallbackQuery):
    await show(call, HELP_TEXT, kb(back_row()))


GIFT_VALUE_MODES={"stars":"Stars ⭐","telegram":"Как в Telegram · ₽","real":"Настоящие рубли · ₽"}

async def sync_gift_value_mode(user,mode):
    from support_console import native_for_local
    nid=await native_for_local(int(user["tg_id"]))
    if not nid:
        raise economy.WalletError("Сначала войдите в клиент FlyGram по своему номеру")
    async with economy.transaction() as conn:
        await conn.execute("""INSERT INTO risegram_gift_value_preferences(user_id,mode)
            VALUES(%s,%s) ON CONFLICT(user_id) DO UPDATE SET mode=excluded.mode,updated_at=now()""",(nid,mode))

async def settings_screen(event, user: dict):
    mode=user.get("gift_mode") or "stars"
    if mode not in GIFT_VALUE_MODES:
        mode="stars"
    cur=GIFT_VALUE_MODES[mode]
    text=(
        "⚙️ <b>Настройки</b>\n\n"
        f"<b>Ценность подарков</b>\nСейчас: <b>{cur}</b>\n\n"
        "Stars: цена в RiseStars ⭐\n"
        f"Как в Telegram: 100 ⭐ ≈ {fmt_num(config.TG_RUB_PER_100_STARS)} ₽\n"
        f"Настоящие рубли: 100 ⭐ ≈ {fmt_num(config.REAL_RUB_PER_100_STARS,2)} ₽\n\n"
        "Настройка применяется к оценке подарков, которые вы просматриваете в своём аккаунте. "
        "Цены покупки и балансы не меняются. Рублёвые значения расчётные, не сумма вывода.\n"
        "Закройте и откройте окно ценности подарка заново."
    )
    mark=lambda m:btn(("✓ " if mode==m else "")+GIFT_VALUE_MODES[m],f"set:gift:{m}",style="primary" if mode==m else None)
    await show(event,text,kb([mark("stars")],[mark("telegram"),mark("real")],[btn("Подписаться на новости", "newsletter:subscribe")],[btn("Отписаться от новостей", url="https://t.me/flygramauthbot?start=unsubscribe")],back_row()))

@router.callback_query(F.data == "newsletter:subscribe")
async def subscribe_news(call: CallbackQuery):
    await db.set_newsletter(call.from_user.id, True)
    await show(call, "Вы подписались на новости. Отключить рассылку можно командой /unsubscribe.", kb(back_row("menu:settings")))


@router.callback_query(F.data=="menu:settings")
async def cb_settings(call:CallbackQuery,user:dict):
    try:
        await sync_gift_value_mode(user,user.get("gift_mode") if user.get("gift_mode") in GIFT_VALUE_MODES else "stars")
    except (economy.WalletError,psycopg.Error,ClientError,TimeoutError):
        await call.answer("Синхронизация настройки пока недоступна")
    await settings_screen(call,user)

@router.callback_query(F.data.startswith("set:gift:"))
async def cb_set_gift(call:CallbackQuery,user:dict):
    mode=call.data.split(":")[-1]
    if mode not in GIFT_VALUE_MODES:
        return
    try:
        await sync_gift_value_mode(user,mode)
        await db.set_gift_mode(user["tg_id"],mode)
    except (economy.WalletError,psycopg.Error,ClientError,TimeoutError) as exc:
        return await call.answer("Не удалось синхронизировать. Войдите в клиент и повторите.",show_alert=True)
    user["gift_mode"]=mode
    await settings_screen(call,user)


# ─── «Ещё» и профиль ────────────────────────────────────────────────────────


@router.callback_query(F.data == "menu:more")
async def cb_more(call: CallbackQuery):
    await show(
        call,
        "✨ <b>Ещё</b>\n\nПрофиль, игры, задания и другие разделы:",
        kb(
            [btn("👤 Профиль", "more:profile"), btn("🗂 Мои NFT и номера", "my:items")],
            [btn("🎮 Игры", "games:hub", style="success"), btn("🏆 Топ", "more:top")],
            [btn("🎯 Задания", "more:tasks"), btn("🛒 Маркет", "market:hub", style="success")],
            [btn("💸 Перевод", "more:send")],
            [btn("🎁 Бонус", "more:bonus")],
            back_row(),
        ),
    )


@router.callback_query(F.data == "more:profile")
async def cb_profile(call: CallbackQuery, user: dict):
    nft_u = len(await db.list_nft(user["tg_id"], "username"))
    nft_n = len(await db.list_nft(user["tg_id"], "number"))
    text = (
        "👤 <b>Профиль</b>\n\n"
        f"Имя: {esc(user.get('name'))}\n"
        f"Юзернейм: {esc(db.shown_username(user))}{await badges(user)}\n"
        f"Telegram ID: <code>{user['tg_id']}</code>\n"
        f"{config.BRAND} ID: <code>{user['rise_id']}</code>\n"
        f"Номер: <code>{esc(user['phone'])}</code>\n\n"
        f"{await client_wallet_line(user)}\n"
        f"🏷 NFT-юзернеймов: {nft_u} · 📞 номеров: {nft_n}\n"
        f"📅 В экосистеме с {esc((user.get('created_at') or '')[:10])}"
    )
    await show(call, text, kb([btn("🗂 Мои NFT и номера", "my:items")], back_row("menu:more")))


# ═══════════════════════════ донат: хаб ═════════════════════════════════════


async def send_stars_invoice(bot: Bot, chat_id: int, *, title: str, description: str, payload: str, stars: int, label: str):
    import terms_policy
    # All callers pass an explicit local account ID, not a delivery chat.
    linked=await db.get_user(chat_id)
    if not linked:
        raise economy.WalletError("Аккаунт оплаты не найден")
    uid=int(linked["tg_id"])
    if not await terms_policy.purchase_accepted(uid):
        await safe_send(bot,uid,terms_policy.PURCHASE_PROMPT,terms_policy.purchase_markup())
        raise economy.WalletError("Примите условия покупки, затем повторите выбор товара")
    chat_id=await db.telegram_chat_id(uid)
    if not chat_id:
        raise economy.WalletError("Аккаунт оплаты не привязан")
    if len(f"acct:{uid}:{payload}".encode()) > 128:
        raise economy.WalletError("Слишком длинный идентификатор покупки")
    await bot.send_invoice(
        chat_id=chat_id,
        title=title[:32],
        description=description[:255],
        payload=f"acct:{uid}:{payload}",
        currency="XTR",
        prices=[LabeledPrice(label=label[:32], amount=stars)],
    )


def parse_int(text: str) -> int | None:
    # пробелы, подчёркивания, запятые и неразрывные пробелы (в т.ч. узкие) — просто разделители тысяч
    t = (text or "").replace(" ", "").replace("_", "").replace(",", "").replace("\u00a0", "").replace("\u202f", "")
    return int(t) if t.isdigit() else None


async def donat_hub(event):
    if not await need_feature(event, "store"):
        return
    text = (
        f"💎 <b>Донат {config.BRAND}</b>\n\n"
        f"Скидка {config.DONATION_DISCOUNT}% на покупки в этом разделе. Цены округлены до целых звёзд.\n\n"
        "Оплата звёздами Telegram, выдача — сразу после оплаты.\n\n"
        f"⭐ {config.CURRENCY_NAME} — пополнение баланса\n"
        "💠 Major — платный статус аккаунта\n"
        "📣 Каналы и группы — NFT-юзернеймы и платные метки\n"
        "☑️ Официальная галочка FlyGram — только после проверки\n"
        "⚠️ SCAM/FAKE — бесплатное обращение в модерацию\n"
        "📞 Номера +888 — анонимный номер\n"
        "🏷 NFT-юзернеймы аккаунта — коллекционное @имя\n\n"
        "<i>Покупки действуют внутри FlyGram, не в официальном Telegram.</i>"
    )
    await show(
        event,
        text,
        kb(
            [btn(f"⭐ {config.CURRENCY_NAME}", "rs:self"), btn("✅ Верификация", "donat:verify")],
            [btn("📣 Для групп и каналов", "donat:chats"), btn("📞 Номера +888", "donat:numbers")],
            [btn("⚠️ Сообщить о SCAM/FAKE", "donat:scam")],
            [btn("🏷 NFT-юзернеймы", "donat:nft")],
            [webapp_button("primary")],
            back_row(),
        ),
    )


@router.message(Command("shop"))
async def cmd_shop(message: Message, state: FSMContext):
    await state.clear()
    await donat_hub(message)


@router.callback_query(F.data == "donat:hub")
async def cb_donat(call: CallbackQuery):
    await donat_hub(call)


# ═══════════════════════════ RiseStars ══════════════════════════════════════


async def rs_screen(event, user: dict, target_id: int = 0):
    if not await need_feature(event, "store"):
        return
    target = user if target_id in (0, user["tg_id"]) else await db.get_user(target_id)
    if not target:
        await show(event, "❌ Игрок не найден.", kb(back_row("donat:hub")))
        return
    tid = 0 if target["tg_id"] == user["tg_id"] else target["tg_id"]
    rate = config.RISESTARS_PER_STAR
    text = (
        f"⭐ <b>{config.CURRENCY_NAME}</b>\n\n"
        f"Скидка {config.DONATION_DISCOUNT}%. Итоговая цена указана рядом с каждым пакетом.\n"
        f"Зачисление на {esc(db.shown_username(target))}.\n\n"
        "Выберите количество или введите своё:"
    )

    def pack(p: int):
        stars = p // rate
        return btn(f"⭐ {fmt_num(p)} · {fmt_num(config.donation_price(stars))} ⭐", f"rs:pack:{stars}:{tid}", style="primary" if p == 10_000 else None)

    packs = config.RISESTARS_PACKS
    rows = [[pack(p) for p in packs[i:i + 2]] for i in range(0, len(packs), 2)]
    rows.append([btn("✏️ Своё количество", f"rs:custom:{tid}", style="success")])
    rows.append([btn("👥 Зачислить другому", "rs:gift")])
    rows.append(back_row("donat:hub"))
    await show(event, text, kb(*rows))


@router.callback_query(F.data == "rs:self")
async def cb_rs_self(call: CallbackQuery, user: dict):
    await rs_screen(call, user)


async def send_rs_invoice(bot: Bot, payer: dict, stars: int, target_id: int) -> str | None:
    """None — счёт отправлен, иначе текст ошибки."""
    if stars < 1 or stars > config.MAX_STARS_PER_INVOICE:
        return f"Допустимо от 1 до {fmt_num(config.MAX_STARS_PER_INVOICE)} ⭐ за раз."
    target = await db.get_user(target_id)
    if not target or target.get("banned"):
        return "Получатель не найден."
    amount = stars * config.RISESTARS_PER_STAR
    chat_id = await db.telegram_chat_id(payer["tg_id"])
    if chat_id is None:
        return "Сначала откройте личный чат с ботом и привяжите аккаунт."
    await send_stars_invoice(
        bot,
        payer["tg_id"],
        title=f"{fmt_num(amount)} {config.CURRENCY_NAME}",
        description=f"Пополнение {config.CURRENCY_NAME} в {config.BRAND} для {db.shown_username(target)}.",
        payload=f"rs:{stars}:{target_id}",
        stars=config.donation_price(stars),
        label=f"{config.CURRENCY_NAME} x{fmt_num(amount)}",
    )
    return None


@router.callback_query(F.data.startswith("rs:pack:"))
async def cb_rs_pack(call: CallbackQuery, user: dict):
    if not await need_feature(call, "store"):
        return
    _, _, stars_s, tid_s = call.data.split(":")
    stars, tid = int(stars_s), int(tid_s) or user["tg_id"]
    if stars * config.RISESTARS_PER_STAR not in config.RISESTARS_PACKS:
        await call.answer("Пакет недоступен.", show_alert=True)
        return
    err = await send_rs_invoice(call.bot, user, stars, tid)
    await call.answer(err or "Счёт отправлен ниже ⬇️", show_alert=bool(err))


@router.callback_query(F.data.startswith("rs:custom:"))
async def cb_rs_custom(call: CallbackQuery, user: dict, state: FSMContext):
    if not await need_feature(call, "store"):
        return
    tid = int(call.data.split(":")[2]) or user["tg_id"]
    await state.set_state(Flow.custom_stars)
    await state.update_data(target=tid)
    await show(
        call,
        f"✏️ <b>Своё количество</b>\n\nОтправьте число {config.CURRENCY_NAME} (от {fmt_num(config.MIN_CUSTOM_RISESTARS)}). "
        f"Цена со скидкой {config.DONATION_DISCOUNT}% будет указана в счёте.",
        cancel_kb("rs:self"),
    )


@router.message(StateFilter(Flow.custom_stars), F.text)
async def msg_rs_custom(message: Message, state: FSMContext, user: dict):
    n = parse_int(message.text)
    if n is None or n < config.MIN_CUSTOM_RISESTARS:
        await message.answer(f"Введите целое число не меньше {fmt_num(config.MIN_CUSTOM_RISESTARS)}.")
        return
    stars = (n + config.RISESTARS_PER_STAR - 1) // config.RISESTARS_PER_STAR
    data = await state.get_data()
    err = await send_rs_invoice(message.bot, user, stars, int(data.get("target") or user["tg_id"]))
    if err:
        await message.answer("❌ " + err)
        return
    await state.clear()


@router.callback_query(F.data == "rs:gift")
async def cb_rs_gift(call: CallbackQuery, state: FSMContext):
    if not await need_feature(call, "store"):
        return
    await state.set_state(Flow.gift_target)
    await show(
        call,
        "👥 <b>Зачислить другому</b>\n\nОтправьте @юзернейм или ID игрока. Он должен хотя бы раз запустить бота.",
        cancel_kb("rs:self"),
    )


@router.message(StateFilter(Flow.gift_target), F.text)
async def msg_rs_gift(message: Message, state: FSMContext, user: dict):
    target = await db.find_user(message.text)
    if not target or target.get("banned"):
        await message.answer("❌ Игрок не найден. Он должен запустить бота. Попробуйте ещё раз:")
        return
    await state.clear()
    await rs_screen(message, user, target["tg_id"])


# ═══════════════════════════ верификация «Мажор» ════════════════════════════


async def is_chat_admin(bot: Bot, name: str, uid: int) -> bool | None:
    """True/False — результат проверки, None — бот не может проверить (не состоит в чате)."""
    try:
        m = await bot.get_chat_member(f"@{name}", uid)
    except (TelegramBadRequest, TelegramForbiddenError):
        return None
    return m.status in ("creator", "administrator")


@router.callback_query(F.data == "donat:chats")
async def cb_native_chat_shop(call: CallbackQuery):
    if not await need_feature(call, "store"):
        return
    await show(call,
        "📣 <b>Донат для групп и каналов FlyGram</b>\n\n"
        f"🏷 NFT-юзернейм — {config.CHANNEL_NFT_PRICE} ⭐\n"
        f"💠 Major — {config.CHANNEL_MAJOR_PRICE} ⭐\n"
        f"🟢 FlyGram — {config.CHANNEL_RISEGRAM_PRICE} ⭐\n\n"
        "Платные метки обозначаются как коммерческие — они не равны официальной галочке\n"
        "Только создатель чата может оформить покупку",
        kb(
            [btn("👥 Для группы", "chatshop:kind:group")],
            [btn("📣 Для канала", "chatshop:kind:channel")],
            back_row("donat:hub"),
        ))


@router.callback_query(F.data.startswith("chatshop:kind:"))
async def cb_native_chat_kind(call: CallbackQuery):
    kind = call.data.split(":")[-1]
    if kind not in native_shop.KINDS or not await need_feature(call, "store"):
        return
    await show(call, "Выбери товар для " + ("группы" if kind == "group" else "канала") + ":",
        kb(
            [btn(f"🏷 NFT-юзернейм · {config.CHANNEL_NFT_PRICE} ⭐", f"chatshop:pick:{kind}:name")],
            [btn(f"💠 Major · {config.CHANNEL_MAJOR_PRICE} ⭐", f"chatshop:pick:{kind}:major")],
            [btn(f"🟢 FlyGram (платная метка) · {config.CHANNEL_RISEGRAM_PRICE} ⭐",
                 f"chatshop:pick:{kind}:risegram")],
            back_row("donat:chats"),
        ))


@router.callback_query(F.data.startswith("chatshop:pick:"))
async def cb_native_chat_pick(call: CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    if len(parts) != 4 or parts[2] not in native_shop.KINDS or parts[3] not in ("name", "major", "risegram"):
        return
    if not await need_feature(call, "store"):
        return
    await state.set_state(Flow.native_chat_target)
    await state.set_data({"native_kind": parts[2], "native_product": parts[3]})
    await show(call, "Отправь существующий @юзернейм или числовой ID "
               "своей группы/канала в FlyGram\n\n"
               "Проверка идёт по базе FlyGram — создатель чата обязан совпасть с покупателем",
               cancel_kb("donat:chats"))


async def chat_shop_invoice(bot: Bot, uid: int, kind: str, channel_id: int,
                            product: str, name: str = ""):
    if product == "name":
        payload, price, title = (f"cg:{kind}:{channel_id}:{name}",
                                 config.CHANNEL_NFT_PRICE, "NFT для чата FlyGram")
    else:
        price = config.CHANNEL_MAJOR_PRICE if product == "major" else config.CHANNEL_RISEGRAM_PRICE
        payload, title = f"vb:{kind}:{channel_id}:{product}", f"Метка {product} для чата"
    chat_id = await db.telegram_chat_id(uid)
    if chat_id is None:
        raise native_shop.NativePurchaseError("Нет связи с Telegram-ботом оплаты")
    await send_stars_invoice(bot, uid, title=title, stars=price,
        payload=payload, label="FlyGram · чат", description=(
            f"{'NFT @'+name if product=='name' else 'Коммерческая метка '+product} "
            f"для {kind} #{channel_id} в FlyGram"
        ))


@router.message(StateFilter(Flow.native_chat_target), F.text)
async def msg_native_chat_target(message: Message, state: FSMContext, user: dict):
    data = await state.get_data()
    kind, product = data.get("native_kind"), data.get("native_product")
    if kind not in native_shop.KINDS or product not in ("name", "major", "risegram"):
        await state.clear()
        return await message.answer("Сессия устарела — открой донат снова")
    try:
        peer = await native_shop.validate_chat_owner(int(user["tg_id"]), kind, message.text)
    except (native_shop.NativePurchaseError, OSError, psycopg.Error) as exc:
        return await message.answer("❌ " + esc(str(exc)[:200]))
    channel_id = peer["channel_id"]
    await state.update_data(channel_id=channel_id)
    if product == "name":
        await state.set_state(Flow.native_chat_username)
        return await message.answer(f"✅ Владелец чата <code>{channel_id}</code> подтверждён\n"
            "Отправь новый свободный @юзернейм (4–32 символа)")
    await state.clear()
    try:
        await chat_shop_invoice(message.bot, int(user["tg_id"]), kind, channel_id, product)
    except Exception:
        log.exception("Native chat invoice failed")
        return await message.answer("❌ Счёт не создан — проверь настройки оплаты")
    await message.answer("✅ Счёт на платную метку отправлен")


@router.message(StateFilter(Flow.native_chat_username), F.text)
async def msg_native_chat_username(message: Message, state: FSMContext, user: dict):
    data = await state.get_data()
    kind, channel_id = data.get("native_kind"), data.get("channel_id")
    if kind not in native_shop.KINDS or not channel_id:
        await state.clear()
        return await message.answer("Сессия устарела — открой донат снова")
    try:
        name = await native_shop.check_chat_username(message.text)
        await native_shop.validate_chat_owner(int(user["tg_id"]), kind, str(channel_id))
    except (native_shop.NativePurchaseError, OSError, psycopg.Error) as exc:
        return await message.answer("❌ " + esc(str(exc)[:200]))
    await state.clear()
    try:
        await chat_shop_invoice(message.bot, int(user["tg_id"]), kind,
                                int(channel_id), "name", name)
    except Exception:
        log.exception("Native username invoice failed")
        return await message.answer("❌ Счёт не создан — попробуй снова")
    await message.answer(f"✅ Счёт на NFT @{esc(name)} отправлен")


@router.callback_query(F.data == "verify:club")
async def cb_verify_club(call: CallbackQuery, user: dict):
    if not await need_feature(call, "verification"):
        return
    if await db.fetchone("SELECT 1 FROM purchased_profile_marks WHERE tg_id=? AND issuer='risegramclub'", (user["tg_id"],)):
        return await call.answer("FlyGram Club уже приобретён", show_alert=True)
    if not await db.get_meta("native_issuer:risegramclub"):
        return await call.answer("Метка пока готовится на сервере", show_alert=True)
    target = await db.telegram_chat_id(user["tg_id"])
    if target is None:
        return await call.answer("Сначала свяжи Telegram с ботом", show_alert=True)
    await send_stars_invoice(call.bot, user["tg_id"], title="FlyGram Club · аккаунт",
        description="Платная косметическая метка FlyGram Club. Не официальная верификация",
        payload=f"vc:a:{user['tg_id']}",
        stars=config.ACCOUNT_RISEGRAM_CLUB_PRICE, label="FlyGram Club")
    await call.answer("Счёт отправлен")


@router.callback_query(F.data == "verify:official")
async def official_verification_application(call: CallbackQuery):
    await show(call, "☑️ <b>Официальная галочка FlyGram</b>\n\n"
        "Не продаётся — модерация проверяет подлинность аккаунта или канала\n"
        "Отправь запрос через «Поддержка» и укажи ссылку на профиль и основания",
        kb([btn("🆘 Написать в поддержку", "menu:support")], back_row("donat:verify")))


@router.callback_query(F.data == "donat:verify")
async def cb_verify_hub(call: CallbackQuery):
    if not await need_feature(call, "verification"):
        return
    await show(
        call,
        "✅ <b>Верификация</b>\n\nВыберите вид верификации:",
        kb([btn(f"💎 Мажор · {config.VERIFY_PRICE} ⭐", "verify:major", style="primary")],
           [btn(f"✦ Hold · {config.HOLD_PRICE} RiseStars", "verify:hold", icon="6901269596978431599")],
           [btn(f"🟢 FlyGram Club · {config.ACCOUNT_RISEGRAM_CLUB_PRICE} ⭐", "verify:club")],
           [btn("☑️ Официальная галочка · заявка", "verify:official")], back_row("donat:hub")),
    )


async def show_hold_offer(event, user, kind, pid, label):
    import hold_shop
    balance=await hold_shop.preview(user,kind,pid)
    token=secrets.token_hex(8)
    await show(event,f"✦ <b>Hold</b>\n{esc(label)}\n\nЦена: <b>{config.HOLD_PRICE} RiseStars</b>\nБаланс: {balance} ⭐\nПосле покупки: {balance-config.HOLD_PRICE} ⭐\n\nКосметическая метка, не официальная галочка.",
        kb([btn(f"Купить · {config.HOLD_PRICE} RiseStars",f"hold:buy:{kind}:{pid}:{token}",style="success")],back_row("verify:hold")))


@router.callback_query(F.data == "verify:hold")
async def cb_hold_hub(call: CallbackQuery):
    if not await need_feature(call,"verification"):
        return
    await show(call,f"✦ <b>Hold · {config.HOLD_PRICE} RiseStars</b>\n\nБелая розетка со звездой. Покупка за внутренние звёзды FlyGram.\nСуществующие метки не заменяются.",
        kb([btn("Мой аккаунт","hold:pick:account")],
           [btn("Моя группа","hold:pick:group"),btn("Мой канал","hold:pick:channel")],back_row("donat:verify")))


@router.callback_query(F.data.startswith("hold:pick:"))
async def cb_hold_pick(call: CallbackQuery,state: FSMContext,user: dict):
    if not await need_feature(call,"verification"):
        return
    import hold_shop
    kind=call.data.split(":")[-1]
    if kind not in hold_shop.KINDS:
        return
    if kind=="account":
        try:
            uid=await hold_shop.actor(user)
            return await show_hold_offer(call,user,kind,uid,"Мой аккаунт")
        except economy.WalletError as exc:
            return await call.answer(str(exc),show_alert=True)
    await state.set_state(Flow.hold_target)
    await state.set_data({"kind":kind})
    await show(call,"Введите @юзернейм своей группы или канала FlyGram",cancel_kb("verify:hold"))


@router.message(StateFilter(Flow.hold_target),F.text)
async def msg_hold_target(message: Message,state: FSMContext,user: dict):
    import hold_shop
    kind=(await state.get_data()).get("kind")
    if kind not in ("group","channel"):
        await state.clear()
        return
    try:
        uid=await hold_shop.actor(user)
        pid=await hold_shop.resolve(uid,kind,message.text)
        await show_hold_offer(message,user,kind,pid,message.text.strip())
        await state.clear()
    except economy.WalletError as exc:
        await message.answer("❌ "+esc(str(exc)),reply_markup=cancel_kb("verify:hold"))


@router.callback_query(F.data.startswith("hold:buy:"))
async def cb_hold_buy(call: CallbackQuery,user: dict):
    import terms_policy
    if not await terms_policy.purchase_accepted(int(user["tg_id"])):
        return await show(call,terms_policy.PURCHASE_PROMPT,terms_policy.purchase_markup())
    if not await need_feature(call,"verification"):
        return
    import hold_shop
    m=re.fullmatch(r"hold:buy:(account|group|channel):([1-9][0-9]{0,18}):([0-9a-f]{16})",call.data)
    if not m:
        return await call.answer("Устаревший счёт",show_alert=True)
    try:
        applied=await hold_shop.purchase(user,m[1],int(m[2]),m[3])
        await show(call,f"✅ Hold приобретён за {config.HOLD_PRICE} RiseStars" if applied else "✅ Эта покупка уже проведена. Повторного списания нет.",kb(back_row("donat:verify")))
    except economy.WalletError as exc:
        await call.answer(str(exc),show_alert=True)
    except Exception:
        log.exception("Hold purchase failed")
        await call.answer("Покупка не подтверждена. Проверь профиль и баланс.",show_alert=True)


@router.callback_query(F.data == "verify:major")
async def cb_verify_major(call: CallbackQuery):
    if not await need_feature(call, "verification"):
        return
    p = config.VERIFY_PRICE
    await show(
        call,
        "💎 <b>Мажор</b>\n\nГалочка статуса рядом с именем: в профиле, топе и приложении FlyGram. "
        "Действует внутри экосистемы, в официальном Telegram галочки не будет.\n\nВыберите, что верифицировать:",
        kb(
            [btn(f"👤 Аккаунт · {p} ⭐", "verify:account", style="success")],
            [btn(f"📣 Канал или группа · {p} ⭐", "donat:chats")],
            back_row("donat:verify"),
        ),
    )


@router.callback_query(F.data == "verify:account")
async def cb_verify_account(call: CallbackQuery, user: dict):
    if not await need_feature(call, "verification"):
        return
    if user.get("verified_major"):
        await call.answer("Метка Major уже есть ✅", show_alert=True)
        return
    await send_stars_invoice(
        call.bot,
        user["tg_id"],
        title="Мажор · аккаунт",
        description="Статус «Мажор» для вашего аккаунта в FlyGram.",
        payload=f"vm:a:{user['tg_id']}",
        stars=config.VERIFY_PRICE,
        label="Мажор · аккаунт",
    )
    await call.answer("Счёт отправлен ниже ⬇️")


@router.callback_query(F.data == "verify:channel")
async def cb_verify_channel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb_native_chat_shop(call)


@router.message(StateFilter(Flow.verify_channel), F.text)
async def msg_verify_channel(message: Message, state: FSMContext, user: dict):
    name = db.norm_username(message.text)
    if not CHANNEL_RE.match(name):
        await message.answer("❌ Нужен корректный @юзернейм (латиница, цифры, _; от 4 символов). Ещё раз:")
        return
    if await db.fetchone("SELECT 1 AS x FROM verified_entities WHERE target=?", (name,)):
        await message.answer("✅ Этот чат уже верифицирован.")
        await state.clear()
        return
    ok = await is_chat_admin(message.bot, name, user["tg_id"])
    if ok is None:
        await message.answer("❌ Не могу проверить чат. Добавьте бота администратором и отправьте юзернейм снова:")
        return
    if not ok and user["tg_id"] != config.OWNER_ID:
        await message.answer("❌ Вы не администратор этого чата.")
        await state.clear()
        return
    await state.clear()
    await send_stars_invoice(
        message.bot,
        user["tg_id"],
        title="Мажор · канал или группа",
        description=f"Статус «Мажор» для @{name} в FlyGram.",
        payload=f"vm:c:{name}",
        stars=config.VERIFY_PRICE,
        label=f"Мажор · @{name}"[:32],
    )


# ═══════════════════════════ метка SCAM ═════════════════════════════════════


@router.callback_query(F.data == "donat:scam")
async def cb_scam_hub(call: CallbackQuery):
    if not await need_feature(call, "scam_labels"):
        return
    await show(
        call,
        "⚠️ <b>Пожаловаться на SCAM / FAKE</b>\n\nЗаявка бесплатна. "
        "Нужна проверяемая причина, окончательное решение принимает модерация.",
        kb(
            [btn("⚠️ SCAM аккаунт", "scam:account:SCAM"),
             btn("🎭 FAKE аккаунт", "scam:account:FAKE")],
            [btn("⚠️ SCAM чат", "scam:channel:SCAM"),
             btn("🎭 FAKE чат", "scam:channel:FAKE")],
            back_row("donat:hub"),
        ),
    )


@router.callback_query(F.data.regexp(r"^scam:(account|channel):(SCAM|FAKE)$"))
async def cb_scam_kind(call: CallbackQuery, state: FSMContext):
    if not await need_feature(call, "scam_labels"):
        return
    _, kind, label = call.data.split(":")
    await state.set_state(Flow.scam_target)
    await state.update_data(kind=kind, label=label)
    what = "аккаунта" if kind == "account" else "канала или группы"
    await show(call, f"⚠️ Отправьте @юзернейм {what}, который нужно пометить.", cancel_kb("donat:scam"))


@router.message(StateFilter(Flow.scam_target), F.text)
async def msg_scam_target(message: Message, state: FSMContext, user: dict):
    name = db.norm_username(message.text)
    if not CHANNEL_RE.match(name):
        await message.answer("❌ Нужен корректный @юзернейм. Ещё раз:")
        return
    mine = {db.norm_username(user.get("username")), db.norm_username(user.get("active_username"))} - {""}
    if name in mine or name in config.RESERVED_USERNAMES:
        await message.answer("❌ Этот юзернейм пометить нельзя.")
        return
    report_label = (await state.get_data()).get("label", "SCAM")
    if await db.fetchone("SELECT 1 AS x FROM scam_requests WHERE target=? AND label=? AND status IN ('pending','approved')", (name, report_label)):
        await message.answer("ℹ️ На этот юзернейм уже есть заявка или метка.")
        await state.clear()
        return
    await state.update_data(target=name)
    await state.set_state(Flow.scam_reason)
    await message.answer(
        f"Кратко опишите, почему @{esc(name)} {'выдаёт себя за другого' if report_label=='FAKE' else 'мошенничает'} (10–300 символов). Это увидит модератор:",
        reply_markup=cancel_kb("donat:scam"),
    )


@router.message(StateFilter(Flow.scam_reason), F.text)
async def msg_scam_reason(message: Message, state: FSMContext, user: dict):
    reason = (message.text or "").strip()
    if not 10 <= len(reason) <= 300:
        await message.answer("Нужно от 10 до 300 символов.")
        return
    data = await state.get_data()
    await state.clear()
    kind, target = data.get("kind", "account"), data.get("target")
    if not target:
        await message.answer("Сессия устарела, начните заново: /shop")
        return
    label = data.get("label", "SCAM")
    rid = await db.create_scam_request(user["tg_id"], kind, target, reason, 0, label=label)
    await db.execute("UPDATE scam_requests SET status='pending' WHERE id=? AND status='unpaid'", (rid,))
    await message.answer(f"✅ Жалоба {label} #{rid} на @{esc(target)} передана в модерацию бесплатно",
                         reply_markup=kb([btn("💎 Донат", "donat:hub")]))
    await safe_send(message.bot, config.OWNER_ID,
        f"⚠️ Новая жалоба {label} #{rid} на @{esc(target)}: {esc(reason)}")


# ═══════════════════════════ номера +888 ════════════════════════════════════


def number_price(fmt: str) -> int:
    return config.NUMBER_FORMATS[fmt]["price"] if fmt in config.NUMBER_FORMATS else config.CUSTOM_NUMBER_PRICE


def number_valid(fmt: str, digits: str) -> bool:
    if not digits.isdigit() or not digits.startswith("888"):
        return False
    rest = digits[3:]
    if fmt in config.NUMBER_FORMATS:
        f = config.NUMBER_FORMATS[fmt]
        return rest.startswith(f["prefix"]) and len(rest) == len(f["prefix"]) + f["digits"]
    if fmt == "c":
        return config.CUSTOM_NUMBER_MIN_DIGITS <= len(rest) <= config.CUSTOM_NUMBER_MAX_DIGITS
    return False


async def pick_free_number(fmt: str, uid: int) -> str | None:
    for _ in range(60):
        d = db.gen_888_digits(fmt)
        if not await db.number_taken(d) and not await db.reserved_by_other("number", d, uid):
            return d
    return None


@router.callback_query(F.data == "donat:numbers")
async def cb_numbers(call: CallbackQuery, user: dict):
    if not await need_feature(call, "auth_numbers"):
        return
    fa, fb = config.NUMBER_FORMATS["a"], config.NUMBER_FORMATS["b"]
    text = (
        "📞 <b>Анонимные номера +888</b>\n\n"
        "Купленный номер станет вашим текущим номером в боте, коды входа будут приходить сюда.\n\n"
        f"🔁 Аккаунт {esc(db.shown_username(user))} будет перенесён на новый номер. Старый номер сохранится в «Мои NFT и номера».\n\n"
        "Выберите формат или задайте свои цифры:"
    )
    await show(
        call,
        text,
        kb(
            [btn(f"💎 {fa['title']} · {fa['price']} ⭐", "num:fmt:a", style="success")],
            [btn(f"📞 {fb['title']} · {fb['price']} ⭐", "num:fmt:b", style="primary")],
            [btn(f"✏️ Свой номер · {config.CUSTOM_NUMBER_PRICE} ⭐", "num:custom")],
            back_row("donat:hub"),
        ),
    )


def number_offer(fmt: str, digits: str):
    price = number_price(fmt)
    text = (
        "📞 <b>Номер на покупку</b>\n\n"
        f"<code>{esc(db.fmt_number(digits))}</code>\n"
        f"Цена: <b>{price} ⭐</b>\n\n"
        "После оплаты это станет вашим текущим номером, а коды входа придут в этого бота."
    )
    rows = [[btn(f"✅ Купить · {price} ⭐", f"num:buy:{fmt}:{digits}", style="success")]]
    if fmt in config.NUMBER_FORMATS:
        rows.append([btn("🎲 Другой номер", f"num:fmt:{fmt}")])
    else:
        rows.append([btn("✏️ Другие цифры", "num:custom")])
    rows.append(back_row("donat:numbers"))
    return text, kb(*rows)


@router.callback_query(F.data.startswith("num:fmt:"))
async def cb_num_fmt(call: CallbackQuery, user: dict):
    if not await need_feature(call, "auth_numbers"):
        return
    fmt = call.data.split(":")[2]
    if fmt not in config.NUMBER_FORMATS:
        return
    d = await pick_free_number(fmt, user["tg_id"])
    if not d:
        await call.answer("Свободных номеров этого формата не осталось.", show_alert=True)
        return
    text, markup = number_offer(fmt, d)
    await show(call, text, markup)


@router.callback_query(F.data == "num:custom")
async def cb_num_custom(call: CallbackQuery, state: FSMContext):
    if not await need_feature(call, "auth_numbers"):
        return
    await state.set_state(Flow.number_custom)
    await show(
        call,
        f"✏️ <b>Свой номер</b>\n\nОтправьте {config.CUSTOM_NUMBER_MIN_DIGITS}–{config.CUSTOM_NUMBER_MAX_DIGITS} цифр после +888, "
        f"например <code>7777</code>. Цена {config.CUSTOM_NUMBER_PRICE} ⭐.",
        cancel_kb("donat:numbers"),
    )


@router.message(StateFilter(Flow.number_custom), F.text)
async def msg_num_custom(message: Message, state: FSMContext, user: dict):
    raw = message.text.strip()
    d = db.digits_of(raw)
    if raw.startswith("+888"):
        d = d[3:]
    full = "888" + d
    if not number_valid("c", full):
        await message.answer(
            f"❌ Нужно {config.CUSTOM_NUMBER_MIN_DIGITS}–{config.CUSTOM_NUMBER_MAX_DIGITS} цифр. Ещё раз:"
        )
        return
    if await db.number_taken(full) or await db.reserved_by_other("number", full, user["tg_id"]):
        await message.answer("❌ Этот номер занят. Попробуйте другой:")
        return
    await state.clear()
    text, markup = number_offer("c", full)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("num:buy:"))
async def cb_num_buy(call: CallbackQuery, user: dict):
    if not await need_feature(call, "auth_numbers"):
        return
    _, _, fmt, digits = call.data.split(":")
    if not number_valid(fmt, digits):
        await call.answer("Номер недоступен.", show_alert=True)
        return
    if await db.number_taken(digits) or not await db.reserve("number", digits, user["tg_id"]):
        await call.answer("Номер уже занят.", show_alert=True)
        return
    price = number_price(fmt)
    await send_stars_invoice(
        call.bot,
        user["tg_id"],
        title="Номер +888",
        description=f"Анонимный номер {db.fmt_number(digits)}. Создайте отдельный аккаунт из инвентаря.",
        payload=f"nm:{fmt}:{digits}",
        stars=price,
        label=db.fmt_number(digits)[:32],
    )
    await call.answer(f"Счёт отправлен. Номер зарезервирован на {config.RESERVE_MINUTES} мин.", show_alert=True)


# ═══════════════════════════ NFT-юзернеймы ══════════════════════════════════


def valid_username(name: str) -> bool:
    return bool(NAME_RE.match(name)) and "__" not in name and not name.endswith("_")


def nft_price(name: str) -> int:
    return config.NFT_PRICE_SHORT if len(name) <= 4 else config.NFT_PRICE_LONG


@router.callback_query(F.data == "donat:nft")
async def cb_nft(call: CallbackQuery, state: FSMContext):
    if not await need_feature(call, "nft_usernames"):
        return
    await state.set_state(Flow.nft_name)
    await show(
        call,
        "🏷 <b>NFT-юзернеймы</b>\n\nКоллекционный @username на ваш аккаунт.\n\n"
        f"4 буквы — {config.NFT_PRICE_SHORT} ⭐\n5 и больше — {config.NFT_PRICE_LONG} ⭐\n\n"
        "Отправьте желаемый юзернейм, например <code>@nova</code>.\n\n🚫 Юзернеймы с «rise» (rise, risegram, risestars и всё, что начинается на rise) купить нельзя.",
        cancel_kb("donat:hub"),
    )


@router.message(StateFilter(Flow.nft_name), F.text)
async def msg_nft_name(message: Message, state: FSMContext, user: dict):
    name = db.norm_username(message.text)
    if not valid_username(name):
        await message.answer(
            f"❌ Юзернейм: {config.NFT_MIN_LEN}–{config.NFT_MAX_LEN} символов, латиница, цифры и _, "
            "начинается с буквы, без «__» и «_» в конце. Ещё раз:"
        )
        return
    if config.is_reserved_username(name):
        await message.answer("🚫 Этот юзернейм зарезервирован, его купить нельзя. Введите другой:")
        return
    if await db.username_taken(name) or await db.reserved_by_other("username", name, user["tg_id"]):
        await message.answer(f"❌ @{esc(name)} занят или зарезервирован. Попробуйте другой:")
        return
    await state.clear()
    price = nft_price(name)
    await message.answer(
        f"🏷 <b>@{esc(name)}</b> свободен!\nЦена: <b>{price} ⭐</b>\n\n"
        "После оплаты он станет вашим активным юзернеймом в FlyGram.",
        reply_markup=kb(
            [btn(f"✅ Купить · {price} ⭐", f"nft:buy:{name}", style="success")],
            [btn("✏️ Другой юзернейм", "donat:nft")],
            back_row("donat:hub"),
        ),
    )


@router.callback_query(F.data.startswith("nft:buy:"))
async def cb_nft_buy(call: CallbackQuery, user: dict):
    if not await need_feature(call, "nft_usernames"):
        return
    name = call.data.split(":", 2)[2]
    if not valid_username(name):
        await call.answer("Недопустимый юзернейм.", show_alert=True)
        return
    if await db.username_taken(name) or not await db.reserve("username", name, user["tg_id"]):
        await call.answer("Юзернейм уже занят.", show_alert=True)
        return
    await send_stars_invoice(
        call.bot,
        user["tg_id"],
        title=f"NFT @{name}"[:32],
        description=f"Коллекционный юзернейм @{name} в FlyGram.",
        payload=f"nu:{name}",
        stars=nft_price(name),
        label=f"@{name}"[:32],
    )
    await call.answer(f"Счёт отправлен. Юзернейм зарезервирован на {config.RESERVE_MINUTES} мин.", show_alert=True)


# ═══════════════════════════ оплата ═════════════════════════════════════════


async def expected_price(payload: str) -> int | None:
    kind, *a = payload.split(":")
    try:
        if kind == "rs":
            base_price = int(a[0])
            return config.donation_price(base_price) if 1 <= base_price <= config.MAX_STARS_PER_INVOICE else None
        if kind == "vm":
            return config.VERIFY_PRICE
        if kind == "vc":
            return config.ACCOUNT_RISEGRAM_CLUB_PRICE if len(a)==2 and a[0]=="a" else None
        if kind == "cg":
            return config.CHANNEL_NFT_PRICE
        if kind == "vb":
            return (config.CHANNEL_MAJOR_PRICE if a[2] == "major"
                    else config.CHANNEL_RISEGRAM_PRICE if a[2] == "risegram" else None)
        if kind == "sc":
            return None  # warning marks cannot be bought
        if kind == "nm":
            return number_price(a[0])
        if kind == "nu":
            return nft_price(a[0])
    except (IndexError, ValueError):
        return None
    return None


async def validate_order(uid: int, payload: str, total: int) -> str | None:
    """Текст ошибки для pre_checkout или None, если заказ можно оплатить."""
    user = await db.get_user(uid)
    if not user or (user.get("banned") and uid != config.OWNER_ID):
        return "Аккаунт недоступен."
    exp = await expected_price(payload)
    if exp is None or exp != total:
        return "Счёт устарел. Откройте магазин заново: /shop"
    kind, *a = payload.split(":")
    if kind in ("rs", "vm", "vc", "sc", "nm", "nu", "cg", "vb") and not await db.is_feature_on(
        {"rs": "store", "vm": "verification", "vc": "verification", "sc": "scam_labels", "nm": "auth_numbers", "nu": "nft_usernames",
         "cg": "nft_usernames", "vb": "verification"}[kind]
    ):
        return "Раздел временно отключён."
    try:
        if kind == "rs":
            if not await db.get_user(int(a[1])):
                return "Получатель не найден."
        elif kind == "vc":
            if a[0] != "a" or int(a[1]) != uid:
                return "Некорректный владелец метки"
            if await db.fetchone("SELECT 1 AS x FROM purchased_profile_marks WHERE tg_id=? AND issuer='risegramclub'", (uid,)):
                return "Метка FlyGram Club уже приобретена"
            if not await db.get_meta("native_issuer:risegramclub"):
                return "Метка ещё не настроена на сервере"
        elif kind == "vm":
            if a[0] != "a":
                return "Старый счёт канала недоступен. Выберите покупку заново."
            if user.get("verified_major"):
                return "У аккаунта уже есть метка Major."
        elif kind in ("cg", "vb"):
            peer_kind, peer_id = a[0], int(a[1]) if kind == "cg" else int(a[1])
            await native_shop.validate_chat_owner(uid, peer_kind, str(peer_id))
            if kind == "cg":
                await native_shop.check_chat_username(a[2])
            elif a[2] not in ("major", "risegram"):
                return "Неверная метка"
        elif kind == "sc":
            req = await db.get_scam_request(int(a[1]))
            if not req or req["status"] != "unpaid" or req["requester_id"] != uid:
                return "Заявка не найдена или уже оплачена."
        elif kind == "nm":
            if not number_valid(a[0], a[1]) or await db.number_taken(a[1]) or await db.reserved_by_other("number", a[1], uid):
                return "Номер уже занят."
        elif kind == "nu":
            if not valid_username(a[0]) or await db.username_taken(a[0]) or await db.reserved_by_other("username", a[0], uid):
                return "Юзернейм уже занят."
    except native_shop.NativePurchaseError as exc:
        return str(exc)[:180]
    except (IndexError, ValueError):
        return "Счёт повреждён."
    except (OSError, psycopg.Error) as exc:
        log.warning("Native shop precheckout unavailable: %s", type(exc).__name__)
        return "Сервер FlyGram недоступен — повторите покупку позже"
    return None


async def invoice_account(chat_id: int, payload: str):
    if payload.startswith("acct:"):
        parts = payload.split(":", 2)
        if len(parts) != 3:
            return None, payload
        _, uid, original = parts
        if uid.isdigit() and await db.telegram_chat_id(int(uid)) == chat_id:
            return await db.get_user(int(uid)), original
        return None, original
    return await db.get_primary_by_telegram(chat_id), payload


@router.pre_checkout_query()
async def on_pre_checkout(q: PreCheckoutQuery, ledger_ready: asyncio.Event | None = None):
    if ledger_ready is not None and not ledger_ready.is_set():
        return await q.answer(ok=False, error_message="Оплата временно недоступна. Попробуйте позже.")
    # На техработах оплату не принимаем: pre_checkout не проходит через GuardMiddleware, поэтому проверяем здесь.
    if not config.is_owner_telegram(q.from_user.id) and await db.get_meta("maintenance") == "1":
        await q.answer(ok=False, error_message="Технические работы. Оплатите чуть позже.")
        return
    linked, original_payload = await invoice_account(q.from_user.id, q.invoice_payload)
    if not linked or linked.get("banned"):
        await q.answer(ok=False, error_message="Аккаунт покупки недоступен.")
        return
    import terms_policy
    if not await terms_policy.purchase_accepted(int(linked["tg_id"])):
        await q.answer(ok=False,error_message="Примите условия покупки в @flygramauthbot и повторите оплату")
        return
    err = await validate_order(linked["tg_id"], original_payload, q.total_amount)
    if err:
        await q.answer(ok=False, error_message=err)
    else:
        await q.answer(ok=True)


async def deliver_order(bot: Bot, uid: int, payload: str, stars: int, charge: str) -> tuple[bool, str, str, str]:
    """Выдаёт покупку. Возвращает (успех, тип, описание, текст пользователю)."""
    kind, *a = payload.split(":")
    me = await db.get_user(uid)
    if kind == "rs":
        n, target = int(a[0]), int(a[1])
        amount = n * config.RISESTARS_PER_STAR
        if await db.add_balance(target, "risestars", amount, key="invoice:"+charge) is None:
            return False, "risestars", "Получатель не найден", ""
        t = await db.get_user(target)
        if target == uid:
            return True, "risestars", f"{fmt_num(amount)} {config.CURRENCY_NAME}", (
                f"✅ Оплата прошла успешно! Зачислено <b>{fmt_num(amount)} {config.CURRENCY_NAME}</b>."
            )
        await safe_send(bot, target, f"🎁 {esc(db.shown_username(me))} подарил(а) вам <b>{fmt_num(amount)} {config.CURRENCY_NAME}</b>!")
        return True, "risestars", f"{fmt_num(amount)} {config.CURRENCY_NAME} → {db.shown_username(t)}", (
            f"✅ Оплата прошла успешно! {esc(db.shown_username(t))} получил(а) <b>{fmt_num(amount)} {config.CURRENCY_NAME}</b>."
        )
    if kind == "vc":
        if a[0] != "a" or int(a[1]) != uid:
            return False, "verify", "Некорректная метка", ""
        await native_shop.issue_profile_club(uid, charge)
        return True, "profile_club", "FlyGram Club · аккаунт", (
            "✅ Выдана платная косметическая метка FlyGram Club (не официальная верификация)"
        )
    if kind == "cg":
        peer_kind, peer_id, name = a[0], int(a[1]), a[2]
        await native_shop.issue_chat_username(uid, peer_kind, peer_id, name, charge)
        return True, "native_chat_username", f"NFT @{name} · {peer_kind} {peer_id}", (
            f"✅ NFT @{esc(name)} выдан чату <code>{peer_id}</code> в FlyGram"
        )
    if kind == "vb":
        peer_kind, peer_id, issuer = a[0], int(a[1]), a[2]
        await native_shop.native_chat_issuer(uid, peer_kind, peer_id, issuer, charge)
        label = "Major" if issuer == "major" else "FlyGram"
        return True, "native_chat_label", f"Платная метка {label} · {peer_id}", (
            f"✅ Коммерческая метка {label} назначена чату <code>{peer_id}</code> "
            "(не официальная верификация)"
        )
    if kind == "vm":
        if a[0] != "a":
            return False, "verify", "Устаревшая оплата метки для чата", ""
        await db.set_verification(uid, "major", True)
        await sync_mtproto_verification(uid, force=True)
        return True, "verify", "Major · аккаунт", "✅ Платная метка <b>Major</b> назначена вашему аккаунту FlyGram."
    if kind == "sc":
        rid = int(a[1])
        if not await db.mark_scam_paid(rid, charge):
            return False, "scam", "Заявка уже оплачена", ""
        req = await db.get_scam_request(rid)
        await safe_send(
            bot,
            config.OWNER_ID,
            f"⚠️ <b>Заявка SCAM #{rid}</b>\nЦель: @{esc(req['target'])} ({esc(req['kind'])})\n"
            f"От: {esc(db.shown_username(me))} (<code>{uid}</code>)\nПричина: {esc(req['reason'])}",
            kb([btn("✅ Подтвердить", f"adm:scam:ok:{rid}", style="success"), btn("❌ Отклонить и вернуть ⭐", f"adm:scam:no:{rid}", style="danger")]),
        )
        return True, "scam", f"Метка SCAM · @{req['target']} (заявка #{rid})", (
            f"✅ Оплата прошла. Заявка <b>#{rid}</b> на @{esc(req['target'])} отправлена модерации. "
            "Если метку не подтвердят, звёзды вернутся автоматически."
        )
    if kind == "nm":
        fmt, digits = a[0], a[1]
        if not await db.grant_number_to_user(uid, digits, stars, True):
            await db.release("number", digits)
            return False, "number", "Номер уже занят", ""
        await db.release("number", digits)
        return True, "number", db.fmt_number(digits), (
            f"✅ Номер <code>{esc(db.fmt_number(digits))}</code> теперь ваш. Отдельный аккаунт доступен в «Мои аккаунты»."
        )
    if kind == "nu":
        name = a[0]
        if not valid_username(name) or await db.username_taken(name) or not await db.add_nft(uid, "username", name, stars):
            await db.release("username", name)
            return False, "nft_username", "Юзернейм уже занят", ""
        # Purchasing another NFT username must not deactivate previously enabled aliases.
        await db.execute(
            "UPDATE user_nft_inventory SET is_active=1 WHERE tg_id=? AND item_type='username' AND value=?",
            (uid, name),
        )
        await db.execute(
            "UPDATE users SET active_username=COALESCE(active_username, ?) WHERE tg_id=?",
            (name, uid),
        )
        await db.release("username", name)
        return True, "nft_username", f"NFT @{name}", f"✅ Юзернейм <b>@{esc(name)}</b> теперь ваш и выбран активным."
    return False, "unknown", "Неизвестный товар", ""


async def complete_risestars_order(bot, order):
    ok, kind, desc, message = await deliver_order(bot, order["tg_id"], order["payload"], order["price_xtr"], order["charge_id"])
    if ok:
        updated = await db.execute("UPDATE purchases SET item_type=?,item_desc=?,status='done' WHERE id=? AND status='processing'",
                                   (kind, desc, order["id"]))
        if updated:
            await safe_send(bot, order["tg_id"], message)


@router.message(F.successful_payment)
async def on_paid(message: Message):
    sp = message.successful_payment
    linked, payload = await invoice_account(message.from_user.id, sp.invoice_payload)
    if not linked:
        await message.bot.refund_star_payment(user_id=message.from_user.id, telegram_payment_charge_id=sp.telegram_payment_charge_id)
        return await message.answer("Аккаунт покупки недоступен. Звёзды возвращены.")
    user = linked
    uid, stars, charge = user["tg_id"], sp.total_amount, sp.telegram_payment_charge_id
    try:  # запись ДО выдачи: повторная доставка апдейта не выдаст товар второй раз
        pid = await db.add_purchase(uid, "pending", "В обработке", stars, charge, payload, "processing")
    except sqlite3.IntegrityError:
        return
    if payload.startswith("rs:"):
        try:
            await complete_risestars_order(message.bot, await db.get_purchase(pid))
        except Exception:
            log.exception("RiseStars credit deferred for order %s", pid)
            await message.answer("Платёж получен. Зачисление RiseStars обрабатывается.")
        return
    try:
        ok, itype, desc, text = await deliver_order(message.bot, uid, payload, stars, charge)
    except Exception:
        log.exception("deliver_order failed uid=%s payload=%s", uid, payload)
        ok, itype, desc, text = False, "error", "Ошибка выдачи", ""
    if ok:
        await db.execute("UPDATE purchases SET item_type=?, item_desc=?, status='done' WHERE id=?", (itype, desc, pid))
        await message.answer(text, reply_markup=kb([btn("🏠 Меню", "menu:main")]))
        if uid != config.OWNER_ID:
            await safe_send(
                message.bot,
                config.OWNER_ID,
                f"💳 <b>Покупка</b>: {esc(desc)}\nОт: {esc(db.shown_username(user))} (<code>{uid}</code>) · {stars} ⭐",
            )
        return
    try:
        telegram_id = await db.telegram_chat_id(uid)
        if telegram_id is None:
            raise RuntimeError("account has no Telegram payment link")
        await message.bot.refund_star_payment(user_id=telegram_id, telegram_payment_charge_id=charge)
        status, note = "refunded", "Не удалось выдать покупку, поэтому звёзды возвращены на ваш счёт Telegram."
    except Exception:
        log.exception("refund failed uid=%s charge=%s", uid, charge)
        status, note = "failed", "Не удалось выдать покупку, а возврат не прошёл автоматически. Напишите владельцу — вернём вручную."
        await safe_send(message.bot, config.OWNER_ID, f"🚨 Не удалось вернуть ⭐: uid <code>{uid}</code>, charge <code>{esc(charge)}</code>, {stars} ⭐, {esc(payload)}")
    await db.execute("UPDATE purchases SET item_type=?, item_desc=?, status=? WHERE id=?", (itype, desc, status, pid))
    await message.answer(f"⚠️ {note}", reply_markup=kb([btn("🏠 Меню", "menu:main")]))


# ═══════════════════════════ покупки, мои NFT и номера ══════════════════════

STATUS_ICON = {"done": "✅", "refunded": "↩️", "failed": "⚠️", "processing": "⏳"}


@router.callback_query(F.data == "menu:purchases")
async def cb_purchases(call: CallbackQuery, user: dict):
    rows = await db.list_purchases(user["tg_id"], 10)
    text = "🕒 <b>Мои покупки</b>\n\n"
    if not rows:
        text += "Покупок пока нет."
    else:
        for p in rows:
            text += f"{STATUS_ICON.get(p['status'], '•')} {esc(p['item_desc'])} — {p['price_xtr']} ⭐ · {esc((p['created_at'] or '')[:10])}\n"
    await show(call, text, kb(back_row()))


ITEMS_SHOWN = 30  # сколько юзернеймов и номеров показывать списком: у Telegram лимит 4096 символов на сообщение


async def items_screen(event, user: dict):
    nums = await db.list_nft(user["tg_id"], "number")
    names = await db.list_nft(user["tg_id"], "username")
    text = "🗂 <b>Мои NFT и номера</b>\n\n"
    rows = []
    listed = await db.listed_item_ids(user["tg_id"])
    if not nums and not names:
        text += "Пока пусто. Купить можно в разделе «Донат»."
    if names:
        text += "<b>Юзернеймы</b>\n"
        active_count = sum(1 for n in names if n.get("is_active"))
        text += f"Активно: {active_count} из {len(names)} — ограничений по количеству нет\n"
        for n in names[:ITEMS_SHOWN]:
            on = bool(n.get("is_active"))
            lock = " 🛒 на маркете" if n["id"] in listed else ""
            text += f"{'🟢' if on else '⚪'} @{esc(n['value'])}{lock}\n"
            if n["id"] not in listed:
                action = "Отключить" if on else "Использовать"
                rows.append([btn(f"{action} @{n['value']}", f"my:un:{n['id']}")])
        if len(names) > ITEMS_SHOWN:
            text += f"…и ещё {len(names) - ITEMS_SHOWN}\n"
        if active_count:
            rows.append([btn("Отключить все NFT-юзернеймы", "my:un:0")])
        text += "\n"
    if nums:
        text += "<b>Номера</b>\n"
        for n in nums[:ITEMS_SHOWN]:
            on = user.get("phone_digits") == n["value"]
            lock = " 🛒 на маркете" if n["id"] in listed else ""
            text += f"{'🟢' if on else '⚪'} <code>{esc(db.fmt_number(n['value']))}</code>{lock}\n"
            if not on and n["id"] not in listed:
                rows.append([btn(f"Создать аккаунт {db.fmt_number(n['value'])}", f"my:ph:{n['id']}")])
        if len(nums) > ITEMS_SHOWN:
            text += f"…и ещё {len(nums) - ITEMS_SHOWN}\n"
    rows.append([btn("🛒 Маркет", "market:hub")])
    await show(event, text, kb(*rows[:20], back_row("menu:more")))


@router.callback_query(F.data == "my:items")
async def cb_items(call: CallbackQuery, user: dict):
    await items_screen(call, user)


@router.callback_query(F.data.startswith("my:un:"))
async def cb_my_username(call: CallbackQuery, user: dict):
    item_id = int(call.data.split(":")[2])
    if item_id == 0:
        await db.execute("UPDATE user_nft_inventory SET is_active=0 WHERE tg_id=? AND item_type='username'", (user["tg_id"],))
        await db.set_active_username(user["tg_id"], None)
    else:
        it = await db.get_nft(item_id)
        if not it or it["tg_id"] != user["tg_id"] or it["item_type"] != "username":
            await call.answer("Не найдено.", show_alert=True)
            return
        ok, _ = await db.set_nft_username_active(user["tg_id"], item_id, not bool(it.get("is_active")))
        if not ok:
            await call.answer("NFT не найден или выставлен на маркете.", show_alert=True)
            return
    user = await db.get_user(user["tg_id"])
    await items_screen(call, user)


@router.callback_query(F.data.startswith("my:ph:"))
async def cb_my_phone(call: CallbackQuery, user: dict):
    it = await db.get_nft(int(call.data.split(":")[2]))
    if not it or it["tg_id"] != user["tg_id"] or it["item_type"] != "number":
        await call.answer("Не найдено.", show_alert=True)
        return
    if await db.listing_for_item(it["id"]):
        await call.answer("Номер выставлен на маркете. Сначала снимите лот.", show_alert=True)
        return
    account = await db.activate_number_account(call.from_user.id, user["tg_id"], it["id"])
    if not account:
        return await call.answer("Номер уже связан с аккаунтом или недоступен", show_alert=True)
    await show(call, "✅ Создан отдельный аккаунт <code>" + esc(account["phone"]) +
        "</code>\nСтарый аккаунт, его галочки, подарки и баланс не изменены. Войдите с новым номером в FlyGram.",
        kb([btn("Мои аккаунты", "accounts:list"), btn("Меню", "menu:main")]))


# ═══════════════════════════ /doxnumber и /migrate ══════════════════════════


@router.message(Command("doxnumber"))
async def cmd_doxnumber(message: Message, user: dict):
    if not await need_feature(message, "auth_numbers"):
        return
    if user.get("dox_claimed"):
        await message.answer("ℹ️ Бонусный номер +1 уже получен.")
        return
    for _ in range(40):
        d = db.gen_us_digits()
        if not await db.number_taken(d):
            break
    else:
        await message.answer("Не удалось подобрать номер, попробуйте позже.")
        return
    if await db.claim_dox_bonus(user["tg_id"], d):
        await db.reconcile_number_accounts(user["tg_id"])
        await message.answer(
            f"🇺🇸 Ваш номер <code>{esc(db.fmt_number(d))}</code> выдан в инвентарь, бонус <b>{fmt_num(config.DOXNUMBER_BONUS)} {config.CURRENCY_NAME}</b> зачислен.\n"
            "Новый аккаунт доступен в «Мои аккаунты».",
            reply_markup=kb([btn("🏠 Меню", "menu:main")]),
        )
    else:
        await message.answer("❌ Не получилось выдать номер, попробуйте ещё раз.")


@router.message(Command("migrate"))
async def cmd_migrate(message: Message, state: FSMContext):
    if not await need_feature(message, "auth_numbers"):
        return
    await state.set_state(Flow.migrate_number)
    await message.answer(
        "🔁 <b>Привязать старый номер</b>\n\nОтправьте номер из прошлой версии FlyGram. "
        "Привязка работает только для номеров, которые владелец заранее добавил в список переноса.",
        reply_markup=cancel_kb("menu:main"),
    )


@router.message(StateFilter(Flow.migrate_number), F.text)
async def msg_migrate(message: Message, state: FSMContext, user: dict):
    d = db.digits_of(message.text)
    if not db.valid_login_digits(d):
        await message.answer("❌ Введите номер полностью.")
        return
    await state.clear()
    if await db.claim_legacy_number(d, user["tg_id"]):
        await message.answer(f"✅ Номер <code>{esc(db.fmt_number(d))}</code> добавлен в инвентарь. Отдельный аккаунт доступен в «Мои аккаунты».")
    else:
        await message.answer("❌ Номер не найден в списке переноса или уже привязан.")


# ═══════════════════════════ топ, бонус ══════════════════════════


async def top_screen(event):
    if not await need_feature(event, "top"):
        return
    rows = await db.top_users(10)
    medals = ["🥇", "🥈", "🥉"] + ["▫️"] * 7
    text = f"🏆 <b>Топ-10 по {config.CURRENCY_NAME}</b>\n\n"
    if not rows:
        text += "Пока никого нет."
    for i, r in enumerate(rows):
        mark = " ✅" if r.get("verified") else ""
        text += f"{medals[i]} {esc(db.shown_username(r))}{mark} — <b>{fmt_num(r['risestars'])}</b>\n"
    await show(event, text, kb(back_row("menu:more")))


@router.message(Command("top"))
async def cmd_top(message: Message):
    await top_screen(message)


@router.callback_query(F.data == "more:top")
async def cb_top(call: CallbackQuery):
    await top_screen(call)


async def bonus_do(event, user: dict):
    if not await need_feature(event, "bonus"):
        return
    ok, wait = await db.claim_daily_bonus(user["tg_id"])
    if ok:
        text = (
            f"🎁 Бонус получен: <b>+{fmt_num(config.DAILY_BONUS_RISESTARS)} {config.CURRENCY_NAME}</b> и "
            f"<b>+{fmt_num(config.DAILY_BONUS_GRAM, 2)} 💎</b>.\nСледующий — через 24 часа."
        )
    else:
        text = f"⏳ Бонус уже получен. Следующий через {wait}."
    await show(event, text, kb(back_row("menu:more")))


@router.message(Command("bonus"))
async def cmd_bonus(message: Message, user: dict):
    await bonus_do(message, user)


@router.callback_query(F.data == "more:bonus")
async def cb_bonus(call: CallbackQuery, user: dict):
    await bonus_do(call, user)


# ═══════════════════════════ задания ════════════════════════════════════════


@router.callback_query(F.data == "more:tasks")
async def cb_tasks(call: CallbackQuery, user: dict):
    if not await need_feature(call, "tasks"):
        return
    tasks = await db.list_tasks()
    text = "🎯 <b>Задания</b>\n\n"
    rows = []
    if not tasks:
        text += "Заданий пока нет."
    for t in tasks:
        done = await db.task_claimed(t["id"], user["tg_id"])
        full = bool(t["max_claims"]) and t["claims_count"] >= t["max_claims"]
        mark = "✅" if done else ("🚫" if full else "🎯")
        text += f"{mark} <b>{esc(t['title'])}</b> — {fmt_num(t['reward'])} {config.CURRENCY_NAME}\n"
        if not done and not full:
            rows.append([btn(f"Открыть: {t['title'][:28]}", f"task:{t['id']}")])
    await show(call, text, kb(*rows[:15], back_row("menu:more")))


@router.callback_query(F.data.regexp(r"^task:\d+$"))
async def cb_task_open(call: CallbackQuery, user: dict):
    t = await db.get_task(int(call.data.split(":")[1]))
    if not t or not t["active"]:
        await call.answer("Задание недоступно.", show_alert=True)
        return
    text = f"🎯 <b>{esc(t['title'])}</b>\n\n{esc(t['description'])}\n\nНаграда: <b>{fmt_num(t['reward'])} {config.CURRENCY_NAME}</b>"
    rows = []
    if t["channel"]:
        rows.append([btn("📣 Перейти", url=f"https://t.me/{t['channel']}")])
    rows.append([btn("✅ Проверить", f"task:check:{t['id']}", style="success")])
    await show(call, text, kb(*rows, back_row("more:tasks")))


@router.callback_query(F.data.startswith("task:check:"))
async def cb_task_check(call: CallbackQuery, user: dict):
    t = await db.get_task(int(call.data.split(":")[2]))
    if not t:
        await call.answer("Задание недоступно.", show_alert=True)
        return
    if t["channel"]:
        try:
            m = await call.bot.get_chat_member(f"@{t['channel']}", user["tg_id"])
            subscribed = m.status not in ("left", "kicked")
        except (TelegramBadRequest, TelegramForbiddenError):
            await call.answer("Не могу проверить подписку: бот должен быть админом канала.", show_alert=True)
            return
        if not subscribed:
            await call.answer("Вы ещё не подписаны.", show_alert=True)
            return
    ok, reason, reward = await db.claim_task(t["id"], user["tg_id"])
    if not ok:
        await call.answer(reason, show_alert=True)
        return
    await show(call, f"🎉 Задание выполнено! Начислено <b>{fmt_num(reward)} {config.CURRENCY_NAME}</b>.", kb(back_row("more:tasks")))


# ═══════════════════════════ переводы ═══════════════════════════════════════


async def send_start(event, state: FSMContext):
    if not await need_feature(event, "transfers"):
        return
    await state.set_state(Flow.transfer_target)
    await show(
        event,
        f"💸 <b>Перевод {config.CURRENCY_NAME}</b>\n\nОтправьте @юзернейм или ID получателя.",
        cancel_kb("menu:more"),
    )


@router.message(Command("send"))
async def cmd_send(message: Message, state: FSMContext):
    await send_start(message, state)


@router.callback_query(F.data == "more:send")
async def cb_send(call: CallbackQuery, state: FSMContext):
    await send_start(call, state)


@router.message(StateFilter(Flow.transfer_target), F.text)
async def msg_transfer_target(message: Message, state: FSMContext, user: dict):
    t = await db.find_user(message.text)
    if not t or t.get("banned"):
        await message.answer("❌ Игрок не найден. Ещё раз:")
        return
    if t["tg_id"] == user["tg_id"]:
        await message.answer("❌ Нельзя переводить самому себе.")
        return
    await state.update_data(to=t["tg_id"])
    await state.set_state(Flow.transfer_amount)
    await message.answer(
        f"Кому: {esc(db.shown_username(t))}\nВаш баланс: <b>{fmt_num(user['risestars'])}</b>\n"
        f"Минимум {fmt_num(config.TRANSFER_MIN)}. Введите сумму:",
        reply_markup=cancel_kb("menu:more"),
    )


@router.message(StateFilter(Flow.transfer_amount), F.text)
async def msg_transfer_amount(message: Message, state: FSMContext, user: dict):
    try:
        amount = round(float(message.text.replace(" ", "").replace(",", ".")), 2)
    except ValueError:
        await message.answer("Введите число.")
        return
    if not math.isfinite(amount) or amount < config.TRANSFER_MIN:
        await message.answer(f"Минимальная сумма — {fmt_num(config.TRANSFER_MIN)}.")
        return
    data = await state.get_data()
    to = data.get("to")
    await state.clear()
    ok, err = await db.transfer_risestars(user["tg_id"], to, amount, config.TRANSFER_FEE_PERCENT, key=f"transfer:{message.chat.id}:{message.message_id}")
    if not ok:
        await message.answer("❌ " + err)
        return
    await message.answer(f"✅ Переведено <b>{fmt_num(amount)} {config.CURRENCY_NAME}</b>.", reply_markup=kb([btn("🏠 Меню", "menu:main")]))
    await safe_send(message.bot, to, f"💸 {esc(db.shown_username(user))} отправил(а) вам <b>{fmt_num(amount)} {config.CURRENCY_NAME}</b>.")


# ═══════════════════════════ Игры: Crash Rocket и Хай-Лоу ═══════════════════
# Ставки: 💎 Gram или ⭐ RiseStars. Это внутренние валюты экосистемы, вывода денег нет.
# Шансы честные и открытые: возврат игроку ≈ 96% (house edge задаётся в config.py).

async def games_hub(event, user: dict):
    if not await need_feature(event, "games"):
        return
    url = local_miniapp_url().removesuffix("/miniapp") or "https://flygram15.up.railway.app"
    await show(
        event,
        "🎮 <b>Игровой зал</b>\n\nCrash Rocket и Хай-Лоу доступны на сайте FlyGram.",
        kb([btn("🎮 Открыть игры", url=url + "/games/", style="primary")],
           [btn("🎁 Ежедневный бонус", "more:bonus")], back_row("menu:more")),
    )


@router.message(Command("games"))
async def cmd_games(message: Message, state: FSMContext, user: dict):
    await state.clear()
    await games_hub(message, user)


@router.callback_query(F.data == "games:hub")
async def cb_games(call: CallbackQuery, user: dict):
    await games_hub(call, user)


@router.callback_query(F.data.startswith("game:pick:"))
async def cb_game_pick(call: CallbackQuery, user: dict):
    await games_hub(call, user)


@router.callback_query(F.data.startswith("game:bet:"))
async def cb_game_bet(call: CallbackQuery, user: dict, state: FSMContext):
    await state.clear()
    await games_hub(call, user)


@router.message(StateFilter(Flow.game_bet), F.text)
async def msg_game_bet(message: Message, state: FSMContext, user: dict):
    await state.clear()
    await games_hub(message, user)


@router.callback_query(F.data.startswith(("crash:cash:", "hl:go:", "hl:cash:")))
async def cb_legacy_game(call: CallbackQuery, user: dict):
    await games_hub(call, user)


# ═══════════════════════════ Маркет (за RiseStars) ══════════════════════════
# Игроки продают друг другу NFT-юзернеймы и анонимные номера +888. Цены в RiseStars,
# комиссия берётся с продавца. Покупка — одна транзакция в базе (деньги, предмет, лот).


def item_label(item_type: str, value: str) -> str:
    return f"@{value}" if item_type == "username" else db.fmt_number(value)


def item_kind(item_type: str) -> str:
    return "NFT-юзернейм" if item_type == "username" else "Анонимный номер +888"


def seller_label(L: dict) -> str:
    name = L.get("seller_active") or L.get("seller_username")
    tag = "@" + db.norm_username(name) if name else f"id{L['seller_id']}"
    return tag + (" ✅" if L.get("seller_verified") else "")


def rs_text(x: float) -> str:
    return f"{fmt_num(x)} RiseStars"


async def market_hub(event, user: dict):
    if not await need_feature(event, "market"):
        return
    n_names = await db.market_count("username")
    n_nums = await db.market_count("number")
    mine = len(await db.my_listings(user["tg_id"]))
    text = (
        "🛒 <b>Маркет</b>\n\n"
        "Игроки продают друг другу NFT-юзернеймы и анонимные номера +888 за RiseStars.\n"
        f"Комиссия {fmt_num(config.MARKET_FEE_PERCENT)}% удерживается с продавца.\n\n"
        f"Ваш баланс: <b>{rs_text(user['risestars'])}</b>"
    )
    await show(
        event,
        text,
        kb(
            [btn(f"🏷 Юзернеймы ({n_names})", "market:list:username:0", style="primary"), btn(f"📞 Номера ({n_nums})", "market:list:number:0", style="primary")],
            [btn("➕ Выставить", "market:sell", style="success"), btn(f"📦 Мои лоты ({mine})", "market:mine")],
            back_row("menu:more"),
        ),
    )


@router.message(Command("market"))
async def cmd_market(message: Message, state: FSMContext, user: dict):
    await state.clear()
    await market_hub(message, user)


@router.callback_query(F.data == "market:hub")
async def cb_market_hub(call: CallbackQuery, user: dict):
    await market_hub(call, user)


@router.callback_query(F.data.startswith("market:list:"))
async def cb_market_list(call: CallbackQuery, user: dict):
    if not await need_feature(call, "market"):
        return
    parts = call.data.split(":")
    typ = parts[2]
    page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
    if typ not in ("username", "number"):
        return
    per = config.MARKET_PAGE
    total = await db.market_count(typ)
    rows_db = await db.market_page(typ, per, page * per)
    title = "🏷 Юзернеймы" if typ == "username" else "📞 Номера +888"
    text = f"🛒 <b>{title}</b> ({total}) · сначала дешёвые\n\n"
    rows = []
    for L in rows_db:
        text += f"• {esc(item_label(L['item_type'], L['value']))} — {rs_text(L['price'])} · {esc(seller_label(L))}\n"
        rows.append([btn(f"{item_label(L['item_type'], L['value'])} · {fmt_num(L['price'])} RS", f"market:item:{L['id']}")])
    if not rows_db:
        text += "Пока никто ничего не продаёт."
    nav = []
    if page > 0:
        nav.append(btn("◀️", f"market:list:{typ}:{page - 1}"))
    if (page + 1) * per < total:
        nav.append(btn("▶️", f"market:list:{typ}:{page + 1}"))
    text += "\n<i>RS = RiseStars</i>"
    await show(call, text, kb(*rows, nav, back_row("market:hub")))


@router.callback_query(F.data.regexp(r"^market:item:\d+$"))
async def cb_market_item(call: CallbackQuery, user: dict):
    L = await db.get_listing(int(call.data.split(":")[2]))
    if not L or L["status"] != "active":
        await call.answer("Лот уже продан или снят.", show_alert=True)
        await market_hub(call, user)
        return
    text = (
        f"🛒 <b>{esc(item_label(L['item_type'], L['value']))}</b>\n\n"
        f"Тип: {item_kind(L['item_type'])}\nПродавец: {esc(seller_label(L))}\n"
        f"Цена: <b>{rs_text(L['price'])}</b>\n\nВаш баланс: {rs_text(user['risestars'])}"
    )
    if L["seller_id"] == user["tg_id"]:
        rows = [[btn("🗑 Снять с продажи", f"market:cancel:{L['id']}", style="danger")]]
    else:
        rows = [[btn(f"✅ Купить · {fmt_num(L['price'])} RS", f"market:buy:{L['id']}", style="success")]]
    await show(call, text, kb(*rows, back_row(f"market:list:{L['item_type']}:0")))


@router.callback_query(F.data.regexp(r"^market:buy:\d+$"))
async def cb_market_buy(call: CallbackQuery, user: dict):
    if not await need_feature(call, "market"):
        return
    L = await db.get_listing(int(call.data.split(":")[2]))
    if not L or L["status"] != "active":
        await call.answer("Лот уже продан или снят.", show_alert=True)
        await market_hub(call, user)
        return
    if L["seller_id"] == user["tg_id"]:
        await call.answer("Это ваш лот.", show_alert=True)
        return
    if (user["risestars"] or 0) < L["price"]:
        await call.answer(f"Не хватает RiseStars: нужно {fmt_num(L['price'])}.", show_alert=True)
        return
    await show(
        call,
        f"Купить <b>{esc(item_label(L['item_type'], L['value']))}</b> за <b>{rs_text(L['price'])}</b>?\n"
        "Предмет сразу попадёт в «Мои NFT и номера».",
        kb([btn("✅ Да, купить", f"market:buyok:{L['id']}", style="success")], [btn("✖️ Нет", f"market:item:{L['id']}")]),
    )


@router.callback_query(F.data.regexp(r"^market:buyok:\d+$"))
async def cb_market_buyok(call: CallbackQuery, user: dict):
    import terms_policy
    if not await terms_policy.purchase_accepted(int(user["tg_id"])):
        return await show(call,terms_policy.PURCHASE_PROMPT,terms_policy.purchase_markup())
    if not await need_feature(call, "market"):
        return
    ok, msg, info = await db.buy_listing(user["tg_id"], int(call.data.split(":")[2]))
    if not ok:
        await call.answer(msg, show_alert=True)
        await market_hub(call, user)
        return
    if info["item_type"] == "number":
        await db.reconcile_number_accounts(user["tg_id"])
    label = item_label(info["item_type"], info["value"])
    await show(
        call,
        f"✅ Покупка завершена: <b>{esc(label)}</b> за {rs_text(info['price'])}.\nОткройте «Мои NFT и номера», чтобы выбрать его активным.",
        kb([btn("🗂 Мои NFT и номера", "my:items", style="success")], back_row("market:hub")),
    )
    await safe_send(
        call.bot,
        info["seller_id"],
        f"💰 Ваш лот <b>{esc(label)}</b> куплен за {rs_text(info['price'])}.\n"
        f"Комиссия {rs_text(info['fee'])}, вам зачислено <b>{rs_text(info['payout'])}</b>.",
    )


async def sellable_items(user: dict) -> list[dict]:
    uid = user["tg_id"]
    listed = await db.listed_item_ids(uid)
    active_un = db.norm_username(user.get("active_username"))
    out = []
    for it in await db.list_nft(uid):
        if it["id"] in listed:
            continue
        if it["item_type"] == "username" and it["value"] != active_un:
            out.append(it)
        elif it["item_type"] == "number" and it["value"].startswith("888") and it["value"] != user.get("phone_digits"):
            out.append(it)
    return out


@router.callback_query(F.data == "market:sell")
async def cb_market_sell(call: CallbackQuery, user: dict):
    if not await need_feature(call, "market"):
        return
    items = await sellable_items(user)
    if not items:
        text = (
            "➕ <b>Выставить на продажу</b>\n\nНечего продавать. На маркете можно продать NFT-юзернеймы и номера +888, "
            "кроме активного юзернейма и текущего номера: сначала переключитесь на другой в «Мои NFT и номера»."
        )
        await show(call, text, kb([btn("🗂 Мои NFT и номера", "my:items")], back_row("market:hub")))
        return
    rows = [[btn(f"{item_label(i['item_type'], i['value'])}", f"market:pick:{i['id']}")] for i in items[:15]]
    await show(call, "➕ <b>Выставить на продажу</b>\n\nВыберите предмет:", kb(*rows, back_row("market:hub")))


@router.callback_query(F.data.regexp(r"^market:pick:\d+$"))
async def cb_market_pick(call: CallbackQuery, user: dict, state: FSMContext):
    it = await db.get_nft(int(call.data.split(":")[2]))
    if not it or it["tg_id"] != user["tg_id"]:
        await call.answer("Предмет не найден.", show_alert=True)
        return
    await state.set_state(Flow.market_price)
    await state.update_data(item_id=it["id"])
    await show(
        call,
        f"💰 <b>{esc(item_label(it['item_type'], it['value']))}</b>\n\nВведите цену в RiseStars "
        f"(от {fmt_num(config.MARKET_MIN_PRICE)}). Комиссия маркета {fmt_num(config.MARKET_FEE_PERCENT)}%, "
        f"вы получите {fmt_num(100 - config.MARKET_FEE_PERCENT)}% от цены.",
        cancel_kb("market:sell"),
    )


@router.message(StateFilter(Flow.market_price), F.text)
async def msg_market_price(message: Message, state: FSMContext, user: dict):
    try:
        price = round(float(message.text.replace(" ", "").replace(",", ".")), 2)
    except ValueError:
        await message.answer("Введите число.")
        return
    if not math.isfinite(price):
        await message.answer("Введите число.")
        return
    data = await state.get_data()
    await state.clear()
    ok, msg, lid = await db.create_listing(user["tg_id"], int(data.get("item_id") or 0), price)
    if not ok:
        await message.answer("❌ " + msg, reply_markup=kb(back_row("market:hub")))
        return
    L = await db.get_listing(lid)
    await message.answer(
        f"✅ <b>{esc(item_label(L['item_type'], L['value']))}</b> выставлен за {rs_text(L['price'])}.",
        reply_markup=kb([btn("📦 Мои лоты", "market:mine")], back_row("market:hub")),
    )


@router.callback_query(F.data == "market:mine")
async def cb_market_mine(call: CallbackQuery, user: dict):
    active = await db.my_listings(user["tg_id"])
    sold = await db.my_listings(user["tg_id"], "sold", 5)
    text = "📦 <b>Мои лоты</b>\n\n"
    rows = []
    for L in active:
        text += f"• {esc(item_label(L['item_type'], L['value']))} — {rs_text(L['price'])}\n"
        rows.append([btn(f"🗑 Снять {item_label(L['item_type'], L['value'])}"[:60], f"market:cancel:{L['id']}", style="danger")])
    if not active:
        text += "Активных лотов нет.\n"
    if sold:
        text += "\n<b>Недавно продано</b>\n" + "\n".join(
            f"✅ {esc(item_label(L['item_type'], L['value']))} — {rs_text(L['price'])}" for L in sold
        )
    await show(call, text, kb(*rows[:15], back_row("market:hub")))


@router.callback_query(F.data.regexp(r"^market:cancel:\d+$"))
async def cb_market_cancel(call: CallbackQuery, user: dict):
    L = await db.cancel_listing(user["tg_id"], int(call.data.split(":")[2]))
    await call.answer("Лот снят с продажи." if L else "Лот уже продан или снят.")
    await cb_market_mine(call, user)



# ═══════════════════════════ запуск ═════════════════════════════════════════


@router.message(StateFilter("*"), Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, user: dict):
    await state.clear()
    await message.answer("Отменено.", reply_markup=kb([btn("🏠 Меню", "menu:main")]))


@router.message(F.text & ~F.text.startswith("/"), StateFilter(None))
async def msg_fallback(message: Message, user: dict):
    await message.answer(await main_text(user), reply_markup=main_kb())


async def on_startup(bot: Bot):
    await db.init_db()
    await db.ensure_owner()
    await bot.delete_webhook(drop_pending_updates=False)
    me = await bot.get_me()
    log.info("%s запущен как @%s", config.BRAND, me.username)
    await db.log_admin_action(0, f"Бот запущен (@{me.username})")


async def recover_wallet_jobs(bot):
    while True:
        try:
            for result in await db.fetchall("SELECT game_id FROM native_game_results"):
                await economy.deliver_result(result["game_id"])
            await economy.maintain_games([])
            for job in await db.fetchall("SELECT key FROM native_wallet_jobs WHERE status='pending' ORDER BY rowid"):
                try:
                    await economy.deliver(job["key"])
                except Exception:
                    log.exception("Wallet operation deferred")
            for order in await db.fetchall("SELECT * FROM purchases WHERE status='processing' AND payload LIKE 'rs:%'"):
                try:
                    await complete_risestars_order(bot, order)
                except Exception:
                    log.exception("RiseStars credit deferred for order %s", order["id"])
        except Exception:
            log.exception("Native wallet recovery deferred")
        await asyncio.sleep(20)


async def main():
    from clean_relaunch import validate_clean_boot
    validate_clean_boot(config.CLEAN_RELAUNCH_BOOT, config.DB_PATH)
    if not config.BOT_TOKEN:
        raise SystemExit("BOT_TOKEN не задан. Railway → Variables → BOT_TOKEN (токен из @BotFather).")
    bot = Bot(config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.message.outer_middleware(GuardMiddleware())
    dp.callback_query.outer_middleware(GuardMiddleware())
    from channel_stars_owner import router as channel_stars_router
    dp.include_router(channel_stars_router)
    dp.include_router(support_router)  # explicit owner/support staff ACL
    dp.include_router(admin_router)  # панель /admin и владелец /owner обрабатываются раньше общего меню
    dp.include_router(router)
    if not config.CLEAN_RELAUNCH_BOOT:
        dp.startup.register(on_startup)
    await db.init_db()
    await asyncio.to_thread(gift_drops.setup)

    def seed_nov25_collectors_drop():
        # One administrative release, atomic and restart-safe. No existing
        # catalog entries, sold gifts, or user balances are changed.
        batch = (
            ("plushpepe", 1500, 5),
            ("heartlocket", 1000, 10),
            ("durovscap", 1000, 10),
            ("swisswatch", 500, 20),
            ("astralshard", 350, 25),
        )
        with gift_drops.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""CREATE TABLE IF NOT EXISTS rg_drop_release_batches (
                batch_key TEXT PRIMARY KEY, created_at TEXT NOT NULL)""")
            key = "owner-20261125-collectors-drop-v1"
            if conn.execute("SELECT 1 FROM rg_drop_release_batches WHERE batch_key=?", (key,)).fetchone():
                return
            for slug, price, supply in batch:
                cur = conn.execute("""INSERT INTO rg_gift_drops(gift_id,price_stars,supply,starts_at,can_upgrade)
                    SELECT gift_id,?,?,?,1 FROM rg_gift_catalog WHERE gift_id=? AND active=1""",
                    (price, supply, gift_drops.utc_now(), slug))
                if cur.rowcount != 1:
                    raise ValueError("Missing drop collection: " + slug)
            conn.execute("INSERT INTO rg_drop_release_batches(batch_key,created_at) VALUES(?,?)",
                         (key,gift_drops.utc_now()))
            conn.commit()
            log.info("RG_COLLECTORS_DROP_20261125 seeded: 5 collections, 70 gifts")

    if not config.CLEAN_RELAUNCH_BOOT:
        try:
            await asyncio.to_thread(seed_nov25_collectors_drop)
        except Exception:
            log.exception("Collectors drop seed failed; no partial batch committed")
    ready = asyncio.Event()
    runner = await start_api(bot, ready)
    native_services = asyncio.create_task(run_native_services(bot, ready))
    santa_task = None
    if not config.CLEAN_RELAUNCH_BOOT and os.getenv("FLYGRAM_SANTA_BOT_TOKEN"):
        from secret_santa_bot import run as run_santa

        async def santa_service():
            try:
                await run_santa()
            except Exception:
                log.warning("Optional Secret Santa worker stopped; check its isolated configuration")

        santa_task = asyncio.create_task(santa_service(), name="flygram-secret-santa")
    try:
        if config.CLEAN_RELAUNCH_BOOT:
            from clean_relaunch import start_fresh_bot
            from native_drops import fresh_worker
            async def catalog_service():
                await ready.wait()
                await fresh_worker()
            catalog = asyncio.create_task(catalog_service())
            try:
                await start_fresh_bot(bot, dp, ready)
            finally:
                catalog.cancel()
                await asyncio.gather(catalog, return_exceptions=True)
        else:
            await dp.start_polling(bot, ledger_ready=ready, allowed_updates=dp.resolve_used_update_types())
    finally:
        tasks = [native_services]
        if santa_task is not None:
            tasks.append(santa_task)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if runner:
            await runner.cleanup()
        await bot.session.close()


async def run_native_services(bot, ready):
    retry_delay = 30
    while True:
        try:
            await prepare_ledger()
            break
        except psycopg.OperationalError:
            log.warning("Native ledger unavailable; Telegram support remains online. Retrying in %ss.", retry_delay)
            await asyncio.sleep(retry_delay)
            retry_delay = min(2 * retry_delay, 120)
    ready.set()
    if config.CLEAN_RELAUNCH_BOOT:
        # Publish the role catalog only. No history imports or automatic grants.
        from role_marks import bootstrap as publish_roles
        await publish_roles()
        return
    from issuer_marks import bootstrap
    from native_drops import worker
    recovery_task = asyncio.create_task(recover_wallet_jobs(bot))
    account_deletion_task = asyncio.create_task(recovery.deletion_worker())
    import freeze_appeals
    freeze_appeal_worker = asyncio.create_task(freeze_appeals.worker())
    from owner_replacement_once import run as replace_owner_gifts
    replacement = asyncio.create_task(replace_owner_gifts())
    drop_publisher = asyncio.create_task(worker())
    issuer_setup = asyncio.create_task(bootstrap())
    from appeal_support_once import run as grant_appeal_support
    support_grant = asyncio.create_task(grant_appeal_support())
    from support_branding_once import run as brand_support_account
    support_branding = asyncio.create_task(brand_support_account())
    from gift_catalog import populate_seasonal_catalog
    seasonal = asyncio.create_task(populate_seasonal_catalog())
    from premium_emoji import install_packs
    emoji_import = asyncio.create_task(install_packs())
    try:
        await asyncio.Future()
    finally:
        replacement.cancel()
        recovery_task.cancel()
        account_deletion_task.cancel()
        freeze_appeal_worker.cancel()
        seasonal.cancel()
        emoji_import.cancel()
        issuer_setup.cancel()
        support_grant.cancel()
        support_branding.cancel()
        drop_publisher.cancel()
        await asyncio.gather(replacement, recovery_task, account_deletion_task,
                             freeze_appeal_worker, seasonal, emoji_import, issuer_setup, support_grant,
                             support_branding, drop_publisher, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())
