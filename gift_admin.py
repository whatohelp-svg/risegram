"""Owner-only Telegram collectible drop editor for the FlyGram bot."""
from __future__ import annotations

import asyncio
import math
from datetime import datetime, timedelta, timezone

import aiohttp
from aiogram.types import CallbackQuery, Message

import config
import database as db
import gift_drops as gifts
from ui import btn, esc, kb, show

ALMATY = timezone(timedelta(hours=5))
PAGE = 12
DROP_PAGE = 8

async def screen(event, page=0):
    rows, count = await asyncio.to_thread(gifts.catalog, max(0, page), PAGE)
    pages=max(1, math.ceil(count/PAGE))
    page=min(max(0,page),pages-1)
    if not rows and count:
        rows, count = await asyncio.to_thread(gifts.catalog,page,PAGE)
    if hasattr(event, "gift_catalog"):
        return event.gift_catalog(rows, count, page, pages)
    start=page*PAGE
    text=(f"🎁 <b>Telegram NFT — каталог FlyGram</b>\n"
          f"Коллекций: <b>{count}</b> · страница {page+1}/{pages}\n\n"
          "Выбери подарок. 4 столбца × 3 строки.\n\n")
    text+="\n".join(f"<code>{start+i+1:03}</code> {esc(r['title'])}" for i,r in enumerate(rows))
    grid=[]
    for i in range(0,len(rows),4):
        grid.append([btn(f"{start+j+1:03}",f"adm:localgift:pick:{rows[j]['gift_id']}",
                         style=("primary","success","danger")[(start+j)%3])
                     for j in range(i,min(i+4,len(rows)))])
    nav=[]
    if page>0: nav.append(btn("‹",f"adm:localgifts:{page-1}",style="primary"))
    nav.append(btn(f"{page+1}/{pages}","adm:noop"))
    if page+1<pages: nav.append(btn("›",f"adm:localgifts:{page+1}",style="primary"))
    grid.append(nav)
    if config.is_owner_telegram(getattr(getattr(event, "from_user", None), "id", 0)):
        grid.append([btn("Выдать обычный подарок", "adm:localgift:standard")])
    grid += [[btn("🔄 Обновить список", "adm:localgift:refresh"),
              btn("📦 Управлять дропами","adm:localgift:list")],
             [btn("↩️ Админка","adm:home")]]
    await show(event,text,kb(*grid))

async def my_drops(event, page=0):
    count = await asyncio.to_thread(gifts.count_admin_drops)
    pages = max(1, math.ceil(count / DROP_PAGE))
    page = min(max(0, int(page)), pages - 1)
    items = await asyncio.to_thread(gifts.list_admin_drops, DROP_PAGE, page * DROP_PAGE)
    text = (f"📦 <b>Дропы FlyGram</b>\n"
            f"Всего создано: <b>{count}</b> · страница {page+1}/{pages}\n\n")
    if not items:
        text += "Пока дропов нет."
    buttons = []
    for g in items:
        text += (f"#{g['id']} {esc(g['title'])} · {g['sold']}/{g['supply']} · "
                 f"{g['price_stars']} ⭐ · {'🟢' if g['enabled'] else '🔴'}\n")
        buttons.append(btn(f"#{g['id']}", f"adm:localgift:detail:{g['id']}:{page}"))
    rows = [buttons[i:i+4] for i in range(0, len(buttons), 4)]
    nav = []
    if page > 0:
        nav.append(btn("‹ Назад", f"adm:localgift:list:{page-1}", style="primary"))
    nav.append(btn(f"{page+1}/{pages}", "adm:noop"))
    if page + 1 < pages:
        nav.append(btn("Далее ›", f"adm:localgift:list:{page+1}", style="primary"))
    await show(event, text, kb(*rows, nav,
                               [btn("🎁 Каталог", "adm:localgifts:0")],
                               [btn("↩️ Админка", "adm:home")]))


async def drop_detail(event, drop_id, page=0):
    g = await asyncio.to_thread(gifts.get_admin_drop, drop_id)
    if not g:
        return await my_drops(event, page)
    enabled = bool(g["enabled"])
    text = (f"📦 <b>Дроп #{g['id']}</b>\n"
            f"🎁 {esc(g['title'])}\n"
            f"Продано: {g['sold']} / {g['supply']}\n"
            f"Цена: {g['price_stars']} RiseStars\n"
            f"Статус: {'🟢 Активен' if enabled else '🔴 Остановлен'}\n\n"
            "Покупки продолжают учитываться сервером — данные дропа не удаляются")
    from native_drops import ASSETS
    template = ASSETS.get(g["gift_id"])
    upgrade_rows = []
    if config.CLEAN_RELAUNCH_BOOT:
        import json
        published = json.loads(await db.get_meta(f"rg-app-drop-{drop_id}") or "{}")
        if not g.get("publish_requested"):
            label = "Ожидает подтверждения владельца"
            if enabled:
                upgrade_rows.append([btn("Опубликовать этот дроп", f"adm:localgift:queue:{drop_id}")])
        elif await db.get_meta(f"fresh-drop-status-{drop_id}") == "failed":
            label = "Ошибка публикации. Повтор через 90 секунд."
        elif published.get("enabled"):
            label = "Опубликован"
        else:
            label = "Ожидает старта или публикации" if enabled else "Остановлен"
        text += "\nВ приложении: " + label
    text += "\n\n✨ Улучшение: " + ("разрешено" if g["can_upgrade"] else "запрещено")
    if not g["can_upgrade"] and template and template[1]:
        upgrade_rows.append([btn("✨ Разрешить улучшение", f"adm:localgift:enableupgrade:{g['id']}:{page}", style="success")])
    await show(event, text, kb(
        *upgrade_rows,
        [btn("🔴 Остановить" if enabled else "🟢 Возобновить",
             f"adm:localgift:toggle:{g['id']}:{page}",
             style="danger" if enabled else "success")],
        [btn("‹ К списку", f"adm:localgift:list:{page}", style="primary")],
    ))


async def choose_upgrade(event,state,allow):
    data=await state.get_data()
    if not data.get("gift_id") or "qty" not in data or "price" not in data:
        return await show(event,"Сессия устарела. Начни заново.",kb([btn("Каталог","adm:localgifts:0")]))
    from native_drops import ASSETS
    template = ASSETS.get(data["gift_id"])
    if allow and not (template and template[1]):
        return await show(event, "Для этой коллекции пока нет моделей улучшения. Дроп не создан.",
                          kb([btn("Назад в каталог", "adm:localgifts:0")]))
    await state.update_data(upgrade=bool(allow))
    await show(event,
         "🕐 <b>Когда открыть продажи?</b>\nВремя по Петропавловску и Алматы (UTC+5)",
         kb([btn("🚀 Сразу","adm:localgift:when:now",style="success"),
             btn("🗓 По расписанию","adm:localgift:when:later",style="primary")],
            [btn("✖️ Отмена","adm:localgifts:0",style="danger")]))

async def confirmation(event,state):
    data=await state.get_data()
    gift=await asyncio.to_thread(gifts.gift_info,data.get("gift_id",""))
    if not gift:return await show(event,"Подарок не найден",kb([btn("Назад","adm:localgifts:0")]))
    start=data.get("starts_at")
    human="сразу" if not start else datetime.strptime(start,"%Y-%m-%d %H:%M:%S").replace(
       tzinfo=timezone.utc).astimezone(ALMATY).strftime("%d.%m.%Y %H:%M")
    await show(event,
      f"📋 <b>Проверь дроп</b>\n\n"
      f"🎁 {esc(gift['title'])}\n"
      f"📦 Количество: <b>{data['qty']}</b>\n"
      f"⭐ Цена: <b>{data['price']}</b> RiseStars\n"
      f"✨ Улучшение: <b>{'разрешено' if data.get('upgrade') else 'запрещено'}</b>\n"
      f"🕐 Старт: <b>{human}</b>\n\n"
      "⚠️ Это внутренние подарки FlyGram, не NFT сети TON",
      kb([btn("✅ Создать дроп","adm:localgift:publish",style="success")],
         [btn("✖️ Отмена","adm:localgifts:0",style="danger")]))

async def on_callback(call,state,parts):
    route=parts[1]
    if route=="localgifts":
        await state.clear()
        try:page=int(parts[2])
        except (ValueError,IndexError):page=0
        return await screen(call,page)
    sub=parts[2] if len(parts)>2 else ""
    if sub in ("standard", "give", "deliver"):
        import direct_gifts
        return await direct_gifts.callback(call, state, parts)
    if sub == "queue":
        if not config.is_owner_telegram(call.from_user.id):
            return await call.answer("Только владелец", show_alert=True)
        gid = int(parts[3])
        await db.execute("UPDATE rg_gift_drops SET publish_requested=1 WHERE id=? AND enabled=1", (gid,))
        return await drop_detail(call, gid)
    if sub=="pick":
        slug=parts[3] if len(parts)>3 else ""
        gift=await asyncio.to_thread(gifts.gift_info,slug)
        if not gift:return await call.answer("Подарок не найден",show_alert=True)
        await state.set_state("Adm:input")
        await state.set_data({"act":"localgift_qty","gift_id":slug})
        if hasattr(call, "gift_editor"):
            from native_drops import ASSETS
            return call.gift_editor(gift, bool(ASSETS.get(slug, (None, None))[1]))
        return await show(call,f"🎁 <b>{esc(gift['title'])}</b>\n\n"
             "📦 Введи количество подарков в дропе (от 1 до 2 147 483 647)",
             kb(*([[btn("Выдать без дропа","adm:localgift:give")]]
                 if config.is_owner_telegram(call.from_user.id) else []),
                 [btn("Отмена","adm:localgifts:0",style="danger")]))
    if sub=="upgrade":
        return await choose_upgrade(call,state,len(parts)>3 and parts[3]=="1")
    if sub=="when":
        if len(parts)>3 and parts[3]=="now":
            await state.update_data(starts_at=None)
            return await confirmation(call,state)
        await state.update_data(act="localgift_time")
        await state.set_state("Adm:input")
        return await show(call,"🗓 Введи дату начала в формате <code>2026-11-22 20:00</code>\n"
            "Часовой пояс UTC+5 (Алматы/Петропавловск)",
            kb([btn("Отмена","adm:localgifts:0",style="danger")]))
    if sub=="publish":
        data=await state.get_data()
        if not all(k in data for k in ("gift_id","qty","price","upgrade","starts_at")):
            return await show(call,"Сессия устарела",kb([btn("Каталог","adm:localgifts:0")]))
        from native_drops import ASSETS
        if data["gift_id"] not in ASSETS:
            return await show(call, "Для этого подарка нет исходной анимации.", kb([btn("Каталог","adm:localgifts:0")]))
        try:
            drop_id=await asyncio.to_thread(gifts.create_drop,data["gift_id"],
                 int(data["price"]),int(data["qty"]),data["starts_at"],data["upgrade"])
        except (ValueError,TypeError) as e:
            return await call.answer(str(e),show_alert=True)
        await db.log_admin_action(config.OWNER_ID,f"Создан дроп #{drop_id}: {data['gift_id']}")
        await state.clear()
        return await show(call,f"✅ <b>Дроп #{drop_id} создан</b>\n"
            "Публикация в каталоге приложения FlyGram поставлена в очередь",
            kb([btn("📦 Дропы","adm:localgift:list")],[btn("🎁 Каталог","adm:localgifts:0")]))
    if sub=="list":
        await state.clear()
        try: page = int(parts[3])
        except (ValueError, IndexError): page = 0
        return await my_drops(call, page)
    if sub=="detail":
        try: drop_id = int(parts[3])
        except (ValueError, IndexError): return
        try: page = int(parts[4])
        except (ValueError, IndexError): page = 0
        return await drop_detail(call, drop_id, page)
    if sub=="enableupgrade":
        try:
            drop_id = int(parts[3])
            page = int(parts[4]) if len(parts)>4 else 0
            changed = await asyncio.to_thread(gifts.enable_upgrade, drop_id)
        except (ValueError, IndexError) as exc:
            return await call.answer(str(exc), show_alert=True)
        if changed:
            await db.log_admin_action(config.OWNER_ID, f"Разрешено улучшение дропа #{drop_id}")
        return await drop_detail(call, drop_id, page)
    if sub=="toggle":
        try: drop_id = int(parts[3])
        except (ValueError, IndexError): return
        try: page = int(parts[4])
        except (ValueError, IndexError): page = 0
        ok = await asyncio.to_thread(gifts.toggle_drop, drop_id)
        if ok: await db.log_admin_action(config.OWNER_ID, f"Переключён дроп #{drop_id}")
        return await drop_detail(call, drop_id, page)
    if sub=="refresh":
        try:
            timeout=aiohttp.ClientTimeout(total=12)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(gifts.CATALOG_SOURCE) as response:
                    response.raise_for_status()
                    rows=await response.json(content_type=None)
            if not isinstance(rows,list) or len(rows)<100:
                raise ValueError("Каталог не прошёл проверку")
            count=await asyncio.to_thread(gifts.seed_catalog,rows)
        except (aiohttp.ClientError,asyncio.TimeoutError,ValueError,TypeError) as e:
            return await show(call,f"⚠️ Не удалось обновить каталог: {esc(str(e))}",
                 kb([btn("Каталог","adm:localgifts:0")]))
        await db.log_admin_action(config.OWNER_ID,f"Обновлён каталог Telegram NFT: {count}")
        await state.clear()
        return await screen(call,0)

async def on_input(message,state,data):
    act=data.get("act")
    text=(message.text or "").strip()
    async def retry(error):
        await message.answer("❌ "+esc(error),reply_markup=kb([btn("Отмена","adm:localgifts:0")]))
    if act=="localgift_qty":
        if not text.isdigit() or not 1<=int(text)<=2**31-1:
            return await retry("Количество от 1 до 2 147 483 647")
        await state.update_data(act="localgift_price",qty=int(text))
        return await message.answer("⭐ Введи цену одного подарка в RiseStars (1–2 147 483 647)",
             reply_markup=kb([btn("Отмена","adm:localgifts:0")]))
    if act=="localgift_price":
        if not text.isdigit() or not 1<=int(text)<=2**31-1:
            return await retry("Цена от 1 до 2 147 483 647 RiseStars")
        from native_drops import ASSETS
        template = ASSETS.get(data["gift_id"])
        if template and not template[1]:
            await state.update_data(price=int(text))
            return await choose_upgrade(message, state, False)
        await state.update_data(act="localgift_upgrade",price=int(text))
        return await message.answer("✨ Разрешить улучшение купленного подарка?",
           reply_markup=kb([btn("✅ Можно","adm:localgift:upgrade:1",style="success"),
                            btn("❌ Нельзя","adm:localgift:upgrade:0",style="danger")]))
    if act=="localgift_time":
        try:
            local=datetime.strptime(text,"%Y-%m-%d %H:%M").replace(tzinfo=ALMATY)
            dt=local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            if dt < gifts.utc_now():
                raise ValueError("Дата уже прошла")
        except ValueError:
            return await retry("Нужна будущая дата формата 2026-11-22 20:00")
        await state.update_data(starts_at=dt,act="localgift_confirm")
        return await confirmation(message,state)
