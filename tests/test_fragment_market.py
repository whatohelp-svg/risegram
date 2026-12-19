import json
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg

import database as db
import fragment_market as fragment


class FragmentFilters(unittest.TestCase):
    def test_filters_are_typed_and_bounded(self):
        self.assertEqual(fragment.GiftFilter.parse({
            "model": " Aqua%", "number": "22", "max_price": 2000, "max_permille": "0",
        }), fragment.GiftFilter(model="aqua%", number=22, max_price=2000, max_permille=0))
        for body in (
            [], {"number": "1 OR 1=1"}, {"number": -1}, {"number": True}, {"model": ["cat"]},
            {"model": "x" * 110}, {"rarity": []}, {"rarity": "unknown"}, {"max_price": "nan"},
            {"max_price": "999000000001"}, {"min_price": 2000, "max_price": 1000},
            {"rarity": "rare", "max_permille": 10}, {"max_permille": 1001},
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                fragment.GiftFilter.parse(body)


class FragmentHTTP(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, db, "DB_PATH", db.DB_PATH)
        db.DB_PATH = os.path.join(folder.name, "fragment.sqlite")
        await db.init_db()
        self.users = {str(i): await db.get_or_create_user(i, f"Tester {i}", None) for i in (101, 102)}

        async def current_user(req):
            return self.users.get(req.headers.get("Authorization"))

        app = web.Application()
        app.add_routes(fragment.routes(current_user))
        self.client = await self.enterAsyncContext(TestClient(TestServer(app)))
        self.path = "/api/fragment/wishlist"
        self.one = {"Authorization": "101"}
        self.two = {"Authorization": "102"}

    async def test_private_idempotent_watches(self):
        self.assertEqual((await self.client.get(self.path)).status, 401)
        self.assertEqual((await self.client.post(self.path, headers=self.one, json={"max_price": 100})).status, 400)
        criteria = {"model": "Aqua", "max_price": 1200}
        first = await (await self.client.post(self.path, headers=self.one, json=criteria)).json()
        repeat = await (await self.client.post(self.path, headers=self.one, json=criteria)).json()
        self.assertEqual(first, repeat)
        watch_id = first["id"]
        with patch.object(fragment, "matching_offers", new=AsyncMock(return_value={
            watch_id: {"slug": "sample-333", "price": 900},
        })) as match:
            mine = await self.client.get(self.path, headers=self.one)
            self.assertIn("no-store", mine.headers["Cache-Control"])
            self.assertEqual((await mine.json())["watches"][0]["match"]["price"], 900)
            match.assert_awaited_once()

        remove = f"{self.path}/{watch_id}/remove"
        await self.client.post(remove, headers=self.two)
        self.assertEqual(await fragment.list_watches(self.users["102"]["tg_id"]), [])
        self.assertEqual(len(await fragment.list_watches(self.users["101"]["tg_id"])), 1)
        await self.client.post(remove, headers=self.one)
        self.assertEqual(await fragment.list_watches(self.users["101"]["tg_id"]), [])

    async def test_wishlist_cap_and_ledger_outage_preserve_saved_rules(self):
        for watch in range(fragment.MAX_WATCHES + 1):
            response = await self.client.post(self.path, headers=self.one, json={
                "number": watch + 1, "max_price": 1500,
            })
            self.assertEqual(response.status, 200 if watch < fragment.MAX_WATCHES else 409)

        with patch.object(fragment, "matching_offers", new=AsyncMock(side_effect=psycopg.OperationalError)):
            response = await self.client.get(self.path, headers=self.one)
            body = await response.json()
        self.assertEqual(response.status, 200)
        self.assertFalse(body["matches_available"])
        self.assertEqual(len(body["watches"]), fragment.MAX_WATCHES)

    async def test_search_passes_filters_and_has_bounded_pagination(self):
        path = "/api/fragment/gifts"
        self.assertEqual((await self.client.get(path, headers=self.one, params={"number": "0"})).status, 400)
        with patch.object(fragment, "search", new=AsyncMock(return_value=([{"number": 3}], True))) as search:
            response = await self.client.get(path, headers=self.one, params={"number": "3", "offset": "20"})
            self.assertEqual((await response.json())["next_offset"], 40)
            search.assert_awaited_once_with(fragment.GiftFilter(number=3), 20)


@unittest.skipUnless(os.environ.get("RISEGRAM_WEB_TEST_DSN"), "requires isolated test PostgreSQL")
class FragmentPostgresQuery(unittest.IsolatedAsyncioTestCase):
    async def test_native_listing_visibility_search_and_watch(self):
        # Use temporary tables on one explicit local connection. No persistent
        # schema or marketplace records are touched even if the test fails.
        from contextlib import asynccontextmanager
        from psycopg.rows import dict_row

        conn = await psycopg.AsyncConnection.connect(
            os.environ["RISEGRAM_WEB_TEST_DSN"], row_factory=dict_row, autocommit=True,
        )
        async with conn:
            await conn.execute("""
                CREATE TEMP TABLE unique_star_gifts (
                    id bigint, slug text, title text, num integer, model_attribute_id bigint,
                    pattern_attribute_id bigint, backdrop_attribute_id bigint, burned boolean, owner_address text
                );
                CREATE TEMP TABLE star_gift_listings (
                    unique_gift_id bigint, currency text, amount bigint, suspended boolean,
                    seller_peer_type text, seller_peer_id bigint
                );
                CREATE TEMP TABLE star_gift_collectible_models (
                    id bigint, name text, rarity_kind text, rarity_permille integer
                );
                CREATE TEMP TABLE star_gift_collectible_patterns (id bigint, name text);
                CREATE TEMP TABLE star_gift_collectible_backdrops (id bigint, name text);
                CREATE TEMP TABLE users (id bigint, deleted_at timestamptz);
                INSERT INTO star_gift_collectible_models VALUES
                    (1, 'Aqua Plush', 'permille', 5), (2, 'Aqua% Plush', 'rare', NULL);
                INSERT INTO star_gift_collectible_patterns VALUES (1, 'Glass');
                INSERT INTO star_gift_collectible_backdrops VALUES (1, 'Ocean');
                INSERT INTO users VALUES (900, now());
                INSERT INTO unique_star_gifts
                    SELECT i, 'gift-' || i, 'Gift', i, CASE WHEN i=2 THEN 2 ELSE 1 END,
                           1, 1, i=7, CASE WHEN i=8 THEN 'address' ELSE '' END
                    FROM generate_series(1, 8) i;
                INSERT INTO star_gift_listings
                    SELECT i, CASE WHEN i=4 THEN 'TON' ELSE 'XTR' END,
                           CASE WHEN i=2 THEN 1500 WHEN i=3 THEN 1800 ELSE 500 END,
                           i=5, 'user', CASE WHEN i=6 THEN 900 ELSE 901 END
                    FROM generate_series(1, 8) i;
            """)

            @asynccontextmanager
            async def temp_transaction():
                async with conn.transaction():
                    yield conn

            with patch.object(fragment.native_economy, "transaction", temp_transaction):
                rows, more = await fragment.search(fragment.GiftFilter(), 0)
                self.assertFalse(more)
                self.assertEqual([row["number"] for row in rows], [1, 2, 3])
                rows, _ = await fragment.search(fragment.GiftFilter(model="aqua%", rarity="rare"), 0)
                self.assertEqual([row["number"] for row in rows], [2])
                rows, _ = await fragment.search(fragment.GiftFilter(number=3, max_price=1700), 0)
                self.assertEqual(rows, [])
                rows, _ = await fragment.search(fragment.GiftFilter(max_permille=5), 0)
                self.assertEqual([row["number"] for row in rows], [1, 3])
                watches = [
                    {"id": 1, "criteria": json.dumps({
                        "model": "aqua", "max_price": 1600, "min_price": 600, "rarity": "",
                    })},
                    {"id": 2, "criteria": json.dumps({"model": "", "number": 5, "max_price": 5000, "rarity": ""})},
                ]
                matches = await fragment.matching_offers(watches)
                self.assertEqual(set(matches), {1})
                self.assertEqual(matches[1]["number"], 2)
