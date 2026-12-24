"""Explicit single-run FlyGram owner editions. Never invoked at normal startup."""
import asyncio
import uuid
from aiohttp import ClientSession, ClientTimeout
import config
import native_economy
from native_drops import apply_command
from collectible_pools import pool_material, NAMES

OWNER = 1780243200
EDITIONS = [
    ("plushpepe", "Toading...", "Diamonds", 3, 10),
    ("signetring", "Skibidi", "Star Crown", 4, 3),
]


async def one(conn, sql, args=()):
    row = await (await conn.execute(sql, args)).fetchone()
    if not row:
        raise RuntimeError("Expected edition or owner unavailable")
    return row


async def issue(session, conn, slug, model, pattern, count, rarity):
    key = "fly15-owner-winter-" + slug
    title = NAMES[slug]
    fields, files = await pool_material(None, slug, archived=True)
    artwork = next(m["file_key"] for m in fields["models"] if m["name"] == model)
    result = await apply_command(session, key, "/v1/gifts/import", "create", dict(
        title=title, stars=1000000000, convert_stars=0, availability_total=count,
        limited=True, support_only=True, enabled=False, sort_order=-12000), {"file": files[artwork]})
    gift = int(result["gift_id"])
    await apply_command(session, key, f"/v1/gifts/{gift}/collectibles/publish", "pool", dict(
        fields, upgrade_stars=25, supply_total=count, slug_prefix="flywinter"+slug), files)
    revision = await one(conn, """SELECT r.id FROM star_gift_catalog c JOIN star_gift_collectible_revisions r
        ON r.id=c.collectible_revision_id JOIN star_gift_catalog_revisions a ON a.id=c.active_revision_id
        WHERE c.gift_id=%s AND r.supply_total=%s AND r.status='published' AND a.support_only AND a.title=%s""",
        (gift, count, title))
    attrs = {}
    for kind, name, rate in (("model", model, rarity), ("pattern", pattern, 2), ("backdrop", "Black", 20)):
        row = await one(conn, f"""SELECT id FROM star_gift_collectible_{kind}s
            WHERE collectible_revision_id=%s AND name=%s AND rarity_permille=%s""", (revision["id"], name, rate))
        attrs[kind + "_attribute_id"] = row["id"]

    async def toggle(value):
        await apply_command(session, key, "/v1/gifts/set-enabled", uuid.uuid4().hex,
                            dict(gift_id=gift, enabled=value))

    async def done(cmd):
        return await (await conn.execute("""SELECT 1 FROM star_gift_admin_grant_commands
            WHERE recipient_user_id=%s AND command_key=%s""", (OWNER, "admin-gift:"+cmd))).fetchone()

    opened = False
    try:
        for i in range(count):
            cmd = key + "-piece" + str(i+1)
            if await done(cmd):
                continue
            if not opened:
                await toggle(True)
                opened = True
            body = dict(gift_id=gift, user_id=OWNER, upgrade=True, **attrs)
            for preview in (True, False):
                await apply_command(session, key, "/v1/gifts/give", cmd[len(key)+1:] + ("-preview" if preview else ""),
                                    dict(body, dry_run=preview))
            if not await done(cmd):
                raise RuntimeError("Missing grant receipt")
            print("Issued", title, i+1)
    finally:
        await toggle(False)


async def main():
    if not config.CLEAN_RELAUNCH_BOOT or config.MTPROTO_ADMIN_API_URL != "http://risegram-mtproto.railway.internal:2599":
        raise RuntimeError("Wrong realm")
    async with native_economy.transaction() as conn, ClientSession(timeout=ClientTimeout(total=180),
            headers={"Authorization":"Bearer "+config.MTPROTO_ADMIN_API_TOKEN}) as session:
        await one(conn, """SELECT id FROM users WHERE current_database()='flygram_fresh'
            AND id=%s AND username='owner' AND deleted_at IS NULL AND verified AND NOT is_bot""", (OWNER,))
        for edition in EDITIONS:
            await issue(session, conn, *edition)


if __name__ == "__main__":
    asyncio.run(main())
