"""Run on an isolated local PostgreSQL instance with FLYGRAM_TEST_PG_DSN."""
import asyncio
import os
import unittest
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from native_trades import GiftRef, Terms, TradeError, Trades, setup


gift1 = GiftRef(1, 101)
gift2 = GiftRef(2, 202)


class TermsTest(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(Terms((gift1,), (), -50).gram_units, -50)
        self.assertEqual(Terms((), (gift1,), 50).gram_units, 50)
        for args in [((gift1,), (), 0), ((gift1,), (GiftRef(1, 9),), 0), ((gift1, gift1), (gift2,), 0),
                     ((), (), 10), ((True,), (gift2,), 0), ((gift1,), (gift2,), True),
                     ((gift1,), (gift2,), 2**63), ([gift1], (gift2,), 0)]:
            with self.subTest(args=args), self.assertRaises(TradeError):
                Terms(*args)


@unittest.skipUnless(os.getenv("FLYGRAM_TEST_PG_DSN"), "requires a local PostgreSQL test instance")
class PostgreSQLTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dsn = os.environ["FLYGRAM_TEST_PG_DSN"]
        config = conninfo_to_dict(self.dsn)
        if config.get("hostaddr") or config.get("service") or not config.get("host", "").startswith("/tmp/"):
            raise ValueError("provide a local /tmp Unix socket, never a production DSN")
        self.schema = "flygram_test_" + uuid4().hex
        self.conn = await psycopg.AsyncConnection.connect(self.dsn, row_factory=dict_row, autocommit=True)
        self.addAsyncCleanup(self.conn.close)
        await self.conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addAsyncCleanup(self.conn.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))
        await self.set_path(self.conn)
        await setup(self.conn)
        await self.conn.execute("CREATE TABLE fixture_gifts(id bigint PRIMARY KEY, owner bigint NOT NULL, msg_id int NOT NULL)")
        await self.conn.execute("INSERT INTO fixture_gifts VALUES (1,10,101),(2,20,202)")
        await self.conn.execute("CREATE TABLE fixture_balances(owner bigint PRIMARY KEY, amount bigint NOT NULL CHECK(amount>=0))")
        await self.conn.execute("INSERT INTO fixture_balances VALUES (10,100),(20,30)")
        self.calls = 0
        self.fail = False
        self.trades = Trades(self.conn, self.settle)
        self.trade_id = uuid4()

    async def set_path(self, conn):
        await conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))

    async def settle(self, conn, trade_id, revision, initiator, recipient, terms):
        self.calls += 1
        for gift, source, dest in sorted(
                [(i, initiator, recipient) for i in terms.offered]
                + [(i, recipient, initiator) for i in terms.requested], key=lambda leg: leg[0].unique_id):
            result = await conn.execute("""UPDATE fixture_gifts SET owner=%s,msg_id=msg_id+1000
                WHERE id=%s AND owner=%s AND msg_id=%s""",
                (dest, gift.unique_id, source, gift.owner_message_id))
            if result.rowcount != 1:
                raise TradeError("not owned")
        if terms.gram_units:
            await conn.execute("UPDATE fixture_balances SET amount=amount-%s WHERE owner=%s",
                               (terms.gram_units, initiator))
            await conn.execute("UPDATE fixture_balances SET amount=amount+%s WHERE owner=%s",
                               (terms.gram_units, recipient))
        if self.fail:
            raise TradeError("injected failure after all asset updates")

    async def state(self):
        gifts = await (await self.conn.execute("SELECT owner FROM fixture_gifts ORDER BY id")).fetchall()
        balances = await (await self.conn.execute("SELECT amount FROM fixture_balances ORDER BY owner")).fetchall()
        return [i["owner"] for i in gifts], [i["amount"] for i in balances]

    async def test_change_clears_approvals_and_history_is_private(self):
        await self.trades.create(self.trade_id, 10, 20, Terms((gift1,), (gift2,)))
        self.assertTrue((await self.trades.approve(self.trade_id, 10, 1))["initiator_approved"])
        revised = await self.trades.revise(self.trade_id, 20, 1, Terms((gift1,), (gift2,), 5))
        self.assertFalse(revised["initiator_approved"] or revised["recipient_approved"])
        with self.assertRaises(TradeError):
            await self.trades.approve(self.trade_id, 20, 1)
        with self.assertRaises(TradeError):
            await self.trades.get(self.trade_id, 30)
        self.assertEqual((await self.trades.approve(self.trade_id, 20, 2))["state"], "open")
        self.assertEqual((await self.trades.approve(self.trade_id, 10, 2))["state"], "completed")
        self.assertEqual((await self.trades.history(10))[0]["gram_units"], 5)
        self.assertEqual(await self.trades.history(30), [])
        self.assertEqual(await self.state(), ([20, 10], [95, 35]))

    async def test_injected_failure_rolls_back_every_asset_and_second_approval(self):
        await self.trades.create(self.trade_id, 10, 20, Terms((gift1,), (gift2,), 50))
        await self.trades.approve(self.trade_id, 10, 1)
        self.fail = True
        with self.assertRaises(TradeError):
            await self.trades.approve(self.trade_id, 20, 1)
        self.assertEqual(await self.state(), ([10, 20], [100, 30]))
        trade, _ = await self.trades.get(self.trade_id, 20)
        self.assertEqual(trade["state"], "open")
        self.assertFalse(trade["recipient_approved"])
        self.assertEqual((await self.trades.cancel(self.trade_id, 20, 1))["state"], "cancelled")
        with self.assertRaises(TradeError):
            await self.trades.approve(self.trade_id, 20, 1)
        self.assertEqual(await self.state(), ([10, 20], [100, 30]))

    async def test_concurrent_approvals_and_retry_settle_once(self):
        terms = Terms((gift1,), (gift2,), -10)
        await self.trades.create(self.trade_id, 10, 20, terms)
        async with await psycopg.AsyncConnection.connect(self.dsn, row_factory=dict_row, autocommit=True) as other:
            await self.set_path(other)
            concurrent = Trades(other, self.settle)
            await asyncio.gather(self.trades.approve(self.trade_id, 10, 1),
                                 concurrent.approve(self.trade_id, 20, 1))
            self.assertEqual((await concurrent.approve(self.trade_id, 20, 1))["state"], "completed")
        self.assertEqual(self.calls, 1)
        self.assertEqual(await self.state(), ([20, 10], [110, 20]))
        self.assertEqual((await self.trades.create(self.trade_id, 10, 20, terms))["state"], "completed")
        with self.assertRaises(TradeError):
            await self.trades.create(self.trade_id, 10, 20, Terms((gift1,), (gift2,), -9))
        with self.assertRaises(TradeError):
            await self.trades.cancel(self.trade_id, 10, 1)
