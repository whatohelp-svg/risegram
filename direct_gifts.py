"""Private FlyGram grants. Only the server-side draft chooses the recipient and gift."""
import asyncio
import logging
import secrets
import time

import aiohttp
import config
import database as db
import gift_drops
import native_drops
import native_economy
from ui import btn, esc, kb, show

log = logging.getLogger(__name__)
back = "adm:localgifts:0"


async def standard(gid=None):
    async with native_economy.transaction() as conn:
        return await (await conn.execute("""SELECT c.gift_id,r.title
            FROM star_gift_catalog c JOIN star_gift_catalog_revisions r ON c.active_revision_id=r.id
            WHERE c.enabled AND NOT r.limited AND NOT r.support_only
            AND (%s::bigint IS NULL OR c.gift_id=%s) ORDER BY r.title""", (gid, gid))).fetchall()


async def grant(draft):
    key = "fg-direct-" + draft["nonce"]
    slug = draft.get("slug")
    upgrade = bool(slug and native_drops.ASSETS[slug][1])
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=420),
            headers={"Authorization": "Bearer " + config.MTPROTO_ADMIN_API_TOKEN}) as service:
        async def send(path, action, fields, files=None):
            return await native_drops.apply_command(service, key, "/v1/gifts/" + path, action, fields, files)

        if slug:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25)) as assets:
                art = await native_drops.original(assets, slug)
                if upgrade:
                    pool, files = await native_drops.pool_material(assets, slug)
            result = await send("import", "base", dict(title=draft["title"], stars=1000000000,
                convert_stars=0, availability_total=1, limited=True, support_only=True,
                enabled=False, sort_order=-12000), {"file": art})
            gid = int(result["gift_id"])
            if upgrade:
                await send(f"{gid}/collectibles/publish", "pool", dict(pool, upgrade_stars=25,
                       supply_total=1, slug_prefix="fg"+draft["nonce"]), files)
        else:
            gid = draft["gid"]
            if not await standard(gid):
                raise ValueError("offer unavailable")
        body = dict(gift_id=gid, user_id=draft["recipient"], upgrade=upgrade)
        attempt = secrets.token_hex(5)
        try:
            if slug:
                await send("set-enabled", "open"+attempt, dict(gift_id=gid, enabled=True))
            await send("give", "preview"+attempt, dict(body, dry_run=True))
            await send("give", "grant", body)
        finally:
            if slug:
                await send("set-enabled", "close"+attempt, dict(gift_id=gid, enabled=False))


async def callback(call, state, parts):
    if not config.is_owner_telegram(call.from_user.id):
        return await call.answer("Только владелец", show_alert=True)
    sub = parts[2]
    if sub == "standard":
        await state.clear()
        rows = [[btn(r["title"], "adm:localgift:give:"+str(r["gift_id"]))] for r in await standard()]
        return await show(call, "Выберите обычный подарок для выдачи", kb(*rows, [btn("Назад", back)]))
    if sub == "give":
        if len(parts) == 4:
            rows = await standard(int(parts[3]))
            if not rows:
                return await call.answer("Подарок недоступен", show_alert=True)
            draft = dict(gid=rows[0]["gift_id"], title=rows[0]["title"])
        else:
            slug = (await state.get_data()).get("gift_id")
            gift = await asyncio.to_thread(gift_drops.gift_info, slug)
            if not gift or slug not in native_drops.ASSETS:
                return await call.answer("Нет анимации этого подарка", show_alert=True)
            draft = dict(slug=slug, title=gift["title"], nft=bool(native_drops.ASSETS[slug][1]))
        await state.set_state("Adm:input")
        await state.set_data(dict(draft, act="direct_target"))
        return await show(call, f"🎁 {esc(draft['title'])} · без дропа\nВведите @имя или ID игрока FlyGram.",
                          kb([btn("Отмена", back)]))
    data = await state.get_data()
    if (data.get("act") != "direct_confirm" or len(parts) != 4 or parts[3] != data["nonce"]
            or data["deadline"] < time.monotonic() or call.from_user.id != data["actor"]):
        return await call.answer("Подтверждение устарело", show_alert=True)
    from support_console import resolve
    if await resolve(data["target"]) != data["recipient"]:
        return await call.answer("Получатель изменился. Выберите заново.", show_alert=True)
    await call.answer()
    actor = await db.get_by_telegram(call.from_user.id)
    receipt = f"direct:{data['nonce']} → {data['recipient']} · {data['title']}"
    if not await db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)",
                            ("direct:"+data["nonce"], "pending")):
        return await show(call, "Заявка уже принята. Проверьте журнал.", kb([btn("Каталог", back)]))
    await state.clear()
    await db.log_admin_action(actor["tg_id"], "Заявка " + receipt)
    try:
        await grant(data)
    except Exception as exc:
        log.warning("Direct grant %s requires review: %s", data["nonce"], type(exc).__name__)
        return await show(call, "Выдача не подтверждена. Сверьте журнал и профиль перед повтором. № " +
                          data["nonce"], kb([btn("Каталог", back)]))
    await db.set_meta("direct:"+data["nonce"], "completed")
    await db.log_admin_action(actor["tg_id"], "Выдано " + receipt)
    await show(call, "Подарок выдан · " + esc(receipt), kb([btn("Каталог", back)]))


async def target(message, state, text, data):
    from support_console import resolve, native_label
    if not config.is_owner_telegram(message.from_user.id):
        await state.clear()
        return await message.answer("Только владелец")
    uid = await resolve(text)
    if not uid:
        return await message.answer("Не найдено. Введите @имя или ID FlyGram.")
    nonce = secrets.token_hex(12)
    await state.update_data(act="direct_confirm", nonce=nonce, recipient=uid, target=text,
                            actor=message.from_user.id, deadline=time.monotonic()+180)
    label = esc(await native_label(uid))
    kind = "NFT со случайными атрибутами" if data.get("nft") else "Обычный подарок"
    await message.answer(f"{kind} · {esc(data['title'])} × 1\nПолучатель {label} · {uid}\nБез оплаты и публичного дропа.",
        reply_markup=kb([btn("Подтвердить выдачу", "adm:localgift:deliver:"+nonce)], [btn("Отмена", back)]))
