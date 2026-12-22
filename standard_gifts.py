"""Restore only missing standard offers on FlyGram's fresh private stack."""
import asyncio
import gzip
import json
import os
from pathlib import Path

from aiohttp import ClientSession, ClientTimeout

import config
import native_economy
from gift_catalog import GIFT_LABELS
from native_drops import apply_command

PRICES = {
    "5170145012310081615": 15,  # Love Heart
    "5170233102089322756": 15,  # Teddy Bear
    "5170250947678437525": 25,  # Gift Box
    "5168103777563050263": 25,  # Red Rose
    "5170144170496491616": 50,  # Birthday Cake
    "5170314324215857265": 50,  # Bouquet of Flowers
    "5170564780938756245": 50,  # Rocket
    "6028601630662853006": 50,  # Champagne Bottle
    "5168043875654172773": 100,  # Trophy
    "5170690322832818290": 100,  # Diamond Ring
    "5170521118301225164": 100,  # Gem
}
ASSETS = Path(__file__).parent / "data" / "standard"


def plan(existing):
    offers = []
    for order, (source, price) in enumerate(PRICES.items()):
        title = GIFT_LABELS[source]
        key = "fly15-standard-" + source
        if title in existing or key + "-create" in existing:
            continue  # Respect previous edits, including deliberately disabled offers.
        data = (ASSETS / (source + ".tgs")).read_bytes()
        animation = json.loads(gzip.decompress(data))
        if not animation.get("layers") or animation["op"] <= animation["ip"]:
            raise ValueError("Invalid standard gift asset: " + title)
        offers.append((key, dict(title=title, stars=price, convert_stars=(85 * price + 50) // 100,
                                 enabled=True, limited=False, sort_order=order), data))
    return offers


async def publish(session, existing):
    offers = plan(existing)
    # Validate the entire set before publishing. Stable command IDs make retries safe.
    for preview in (True, False):
        for key, fields, animation in offers:
            await apply_command(session, key, "/v1/gifts/import", "preview" if preview else "create",
                                dict(fields, dry_run=preview), {"file": animation})
    return len(offers)


async def main():
    if (not config.CLEAN_RELAUNCH_BOOT or not config.MTPROTO_ADMIN_API_TOKEN or
            config.MTPROTO_ADMIN_API_URL != "http://risegram-mtproto.railway.internal:2599" or
            os.getenv("RAILWAY_PROJECT_ID") != "0a1d99c5-16c3-4b06-997a-b4fccae1de02"):
        raise RuntimeError("Expected private FlyGram admin service")
    async with native_economy.transaction() as conn:
        if (await (await conn.execute("SELECT current_database() AS db")).fetchone())["db"] != "flygram_fresh":
            raise RuntimeError("Unexpected catalog database")
        rows = await (await conn.execute("""
            SELECT r.title,r.command_id FROM star_gift_catalog c
            JOIN star_gift_catalog_revisions r ON r.id=c.active_revision_id
            WHERE NOT r.limited AND NOT r.support_only
        """)).fetchall()
    async with ClientSession(timeout=ClientTimeout(total=30), headers={
        "Authorization": "Bearer " + config.MTPROTO_ADMIN_API_TOKEN,
    }) as session:
        count = await publish(session, {v for row in rows for v in row.values()})
        print("Standard catalog imports completed:", count)


if __name__ == "__main__":
    asyncio.run(main())
