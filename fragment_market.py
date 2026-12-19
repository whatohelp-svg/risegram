"""FlyGram Fragment's read-only view of native gifts and account-private price watches."""

from dataclasses import asdict, dataclass
import json
import logging
import re

from aiohttp import web
import psycopg

import database as db
import native_economy

LOG = logging.getLogger(__name__)
MAX_PRICE = 999_000_000_000  # Matches server/patches/gift-prices.patch.
PAGE_SIZE = 20
MAX_WATCHES = 10
RARITIES = {"permille", "uncommon", "rare", "epic", "legendary"}

# Use the native market tables and visibility rules; never mirror prices or
# ownership into the legacy username/number marketplace. Only FlyGram Stars
# listings are shown; the TON economy is not part of Fragment.
ACTIVE_GIFTS = """
    SELECT u.id AS gift_id, u.slug, u.title, u.num AS number,
           m.name AS model, m.rarity_kind AS rarity, m.rarity_permille,
           p.name AS pattern, b.name AS backdrop, l.amount AS price
    FROM star_gift_listings l
    JOIN unique_star_gifts u ON u.id = l.unique_gift_id
    JOIN star_gift_collectible_models m ON m.id = u.model_attribute_id
    JOIN star_gift_collectible_patterns p ON p.id = u.pattern_attribute_id
    JOIN star_gift_collectible_backdrops b ON b.id = u.backdrop_attribute_id
    WHERE l.currency = 'XTR' AND NOT l.suspended
      AND NOT u.burned AND u.owner_address = ''
      AND NOT EXISTS (
          SELECT 1 FROM users seller
          WHERE l.seller_peer_type = 'user' AND seller.id = l.seller_peer_id
            AND seller.deleted_at IS NOT NULL
      )
"""

def number(value, upper, low=1):
    if value is None or value == "":
        return None
    if type(value) not in (int, str) or (
        isinstance(value, str) and not re.fullmatch(r"[0-9]{1,13}", value)
    ):
        raise ValueError("bad_filter")
    result = int(value)
    if not low <= result <= upper:
        raise ValueError("bad_filter")
    return result


@dataclass(frozen=True)
class GiftFilter:
    model: str = ""
    number: int | None = None
    min_price: int | None = None
    max_price: int | None = None
    rarity: str = ""
    max_permille: int | None = None

    @classmethod
    def parse(cls, data):
        if not hasattr(data, "get"):
            raise ValueError("bad_filter")
        model = data.get("model", "")
        rarity = data.get("rarity", "")
        if (
            not isinstance(model, str) or len(model) > 100
            or any(not char.isprintable() for char in model)
            or not isinstance(rarity, str) or rarity and rarity not in RARITIES
        ):
            raise ValueError("bad_filter")
        query = cls(
            model.strip().lower(), number(data.get("number"), 2**31 - 1),
            number(data.get("min_price"), MAX_PRICE), number(data.get("max_price"), MAX_PRICE),
            rarity, number(data.get("max_permille"), 1000, low=0),
        )
        if query.min_price is not None and query.max_price is not None and query.min_price > query.max_price:
            raise ValueError("bad_filter")
        if query.max_permille is not None and query.rarity and query.rarity != "permille":
            raise ValueError("bad_filter")
        return query


async def search(gift_filter, offset):
    filters = ["true"]
    args = []
    if gift_filter.model:
        # strpos treats % and _ literally instead of as SQL wildcards.
        filters.append("strpos(lower(model), %s) > 0")
        args.append(gift_filter.model)
    for field, statement in [
        ("number", "number = %s"),
        ("min_price", "price >= %s"),
        ("max_price", "price <= %s"),
        ("rarity", "rarity = %s"),
        ("max_permille", "rarity_permille <= %s"),
    ]:
        value = getattr(gift_filter, field)
        if value is not None and value != "":
            filters.append(statement)
            args.append(value)
    where = " AND ".join(filters)
    # Query text above is static; only parameter values come from the user.
    async with native_economy.transaction() as connection:
        await connection.execute("SET TRANSACTION READ ONLY")
        await connection.execute("SET LOCAL statement_timeout = '3s'")
        result = await connection.execute(
            f'WITH gifts AS ({ACTIVE_GIFTS}) SELECT * FROM gifts WHERE {where} '
            'ORDER BY price, gift_id LIMIT %s OFFSET %s', (*args, PAGE_SIZE + 1, offset),
        )
        rows = await result.fetchall()
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE


async def list_watches(user_id):
    return await db.fetchall(
        "SELECT id, criteria FROM fragment_wishlist WHERE tg_id=? ORDER BY id DESC", (user_id,),
    )


async def add_watch(user_id, gift_filter):
    criteria = json.dumps(asdict(gift_filter), sort_keys=True, ensure_ascii=False)
    async with db.connect() as connection:
        await connection.execute("PRAGMA foreign_keys=ON")
        await connection.execute("BEGIN IMMEDIATE")
        async with connection.execute(
            "SELECT id FROM fragment_wishlist WHERE tg_id=? AND criteria=?", (user_id, criteria),
        ) as query:
            existing = await query.fetchone()
        if existing:
            return existing["id"]
        async with connection.execute(
            "SELECT COUNT(*) FROM fragment_wishlist WHERE tg_id=?", (user_id,),
        ) as query:
            count = (await query.fetchone())[0]
        if count >= MAX_WATCHES:
            raise ValueError("too_many_watches")
        cursor = await connection.execute(
            "INSERT INTO fragment_wishlist (tg_id, criteria) VALUES (?, ?)", (user_id, criteria),
        )
        watch_id = cursor.lastrowid
        await cursor.close()
        await connection.commit()
        return watch_id


async def matching_offers(watches):
    if not watches:
        return {}
    watch_data = json.dumps([dict(json.loads(row["criteria"]), id=row["id"]) for row in watches])
    async with native_economy.transaction() as connection:
        await connection.execute("SET TRANSACTION READ ONLY")
        await connection.execute("SET LOCAL statement_timeout = '3s'")
        result = await connection.execute(
            f"""WITH gifts AS ({ACTIVE_GIFTS})
                SELECT w.id AS watch_id, matched.*
                FROM jsonb_to_recordset(%s::jsonb) AS w(
                    id bigint, model text, number integer, min_price bigint,
                    max_price bigint, rarity text, max_permille integer
                )
                JOIN LATERAL (
                    SELECT * FROM gifts g
                    WHERE (w.model = '' OR strpos(lower(g.model), w.model) > 0)
                      AND (w.number IS NULL OR g.number = w.number)
                      AND (w.min_price IS NULL OR g.price >= w.min_price)
                      AND g.price <= w.max_price
                      AND (w.rarity = '' OR g.rarity = w.rarity)
                      AND (w.max_permille IS NULL OR g.rarity_permille <= w.max_permille)
                    ORDER BY g.price, g.gift_id LIMIT 1
                ) matched ON true
            """, (watch_data,),
        )
        rows = await result.fetchall()
    return {item.pop("watch_id"): item for item in rows}


def routes(current_user):
    def response(data, status=200):
        return web.json_response(data, status=status, headers={"Cache-Control": "private, no-store"})

    def failure(reason, status=400):
        return response({"ok": False, "error": reason}, status)

    def gated(handler):
        async def run(request):
            user = await current_user(request)
            if not user:
                return failure("unauthorized", 401)
            if not await db.is_feature_on("market"):
                return failure("market_disabled", 403)
            return await handler(request, int(user["tg_id"]))
        return run

    @gated
    async def gifts(request, _user_id):
        try:
            gift_filter = GiftFilter.parse(request.query)
            offset = number(request.query.get("offset"), 2000, low=0) or 0
        except ValueError:
            return failure("bad_filter")
        try:
            items, has_more = await search(gift_filter, offset)
        except (psycopg.Error, KeyError) as error:
            LOG.warning("Fragment listings unavailable (%s)", type(error).__name__)
            return failure("fragment_unavailable", 503)
        next_offset = offset + PAGE_SIZE if has_more and offset + PAGE_SIZE <= 2000 else None
        return response({"ok": True, "items": items, "next_offset": next_offset})

    @gated
    async def wishlist(_request, user_id):
        rows = await list_watches(user_id)
        available = True
        try:
            matches = await matching_offers(rows)
        except (psycopg.Error, KeyError) as error:
            LOG.warning("Fragment wishlist quotes unavailable (%s)", type(error).__name__)
            matches, available = {}, False
        watches = [dict(id=row["id"], criteria=json.loads(row["criteria"]), match=matches.get(row["id"])) for row in rows]
        return response({"ok": True, "watches": watches, "matches_available": available})

    @gated
    async def add(request, user_id):
        # Existing portal sends a small JSON body; reject large criteria early.
        if request.content_length is None or request.content_length > 4096:
            return failure("bad_filter")
        try:
            gift_filter = GiftFilter.parse(await request.json())
        except (ValueError, TypeError):
            return failure("bad_filter")
        if not gift_filter.max_price or not any((
            gift_filter.model, gift_filter.number, gift_filter.rarity, gift_filter.max_permille is not None,
        )):
            return failure("wishlist_criteria_required")
        try:
            watch_id = await add_watch(user_id, gift_filter)
        except ValueError:
            return failure("too_many_watches", 409)
        return response({"ok": True, "id": watch_id})

    @gated
    async def remove(request, user_id):
        try:
            watch_id = number(request.match_info["watch_id"], 2**63 - 1)
        except ValueError:
            return failure("bad_filter")
        await db.execute("DELETE FROM fragment_wishlist WHERE id=? AND tg_id=?", (watch_id, user_id))
        # Idempotent, and no indication whether another user's watch exists.
        return response({"ok": True})

    return [
        web.get("/api/fragment/gifts", gifts),
        web.get("/api/fragment/wishlist", wishlist),
        web.post("/api/fragment/wishlist", add),
        web.post("/api/fragment/wishlist/{watch_id}/remove", remove),
    ]
