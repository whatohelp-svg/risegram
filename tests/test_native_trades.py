"""Run on an isolated local PostgreSQL instance with FLYGRAM_TEST_PG_DSN."""
import asyncio
import os
import unittest
from pathlib import Path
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
        host = config.get("host", "")
        if (config.get("hostaddr") or config.get("service") or os.getenv("PGHOSTADDR") or os.getenv("PGSERVICE")
                or "," in host or not host.startswith("/tmp/") or not Path(host).resolve().is_relative_to("/tmp")):
            raise ValueError("provide one local /tmp Unix socket, never a production DSN")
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
        self.fail_settlement = False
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
        if self.fail_settlement:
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
        self.fail_settlement = True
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


    async def hold_and_race(self, opponent, first_trade=None):
        entered, release = asyncio.Event(), asyncio.Event()

        async def pause_after_asset_updates(conn, trade_id, rev, initiator, recipient, terms):
            await self.settle(conn, trade_id, rev, initiator, recipient, terms)
            entered.set()
            await asyncio.wait_for(release.wait(), timeout=5)

        first = Trades(self.conn, pause_after_asset_updates)
        async with await psycopg.AsyncConnection.connect(self.dsn, row_factory=dict_row, autocommit=True) as other:
            await self.set_path(other)
            async with await psycopg.AsyncConnection.connect(self.dsn, row_factory=dict_row, autocommit=True) as observer:
                primary = asyncio.create_task(first.approve(first_trade or self.trade_id, 20, 1))
                contender = None
                try:
                    await asyncio.wait_for(entered.wait(), timeout=5)
                    contender = asyncio.create_task(opponent(Trades(other, self.settle)))
                    # Observe the lock wait on a third real connection before releasing the winner.
                    # This avoids a timing-dependent test that merely runs equivalent requests in sequence.
                    async with asyncio.timeout(5):
                        while True:
                            cursor = await observer.execute(
                                "SELECT %s=ANY(pg_blocking_pids(%s)) AS blocked",
                                (self.conn.info.backend_pid, other.info.backend_pid),
                            )
                            if (await cursor.fetchone())["blocked"]:
                                break
                            if contender.done():
                                self.fail("contender returned before waiting for the native row lock")
                            await asyncio.sleep(.01)
                finally:
                    release.set()
                    tasks = [primary] if contender is None else [primary, contender]
                    results = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=5)
                return results

    async def test_two_simultaneous_final_approvals_replay_one_receipt(self):
        await self.trades.create(self.trade_id, 10, 20, Terms((gift1,), (gift2,), 5))
        await self.trades.approve(self.trade_id, 10, 1)
        first, replay = await self.hold_and_race(lambda trades: trades.approve(self.trade_id, 20, 1))
        self.assertEqual(first, replay)
        self.assertEqual(first["state"], "completed")
        self.assertEqual(self.calls, 1)
        self.assertEqual(await self.state(), ([20, 10], [95, 35]))

    async def test_cancellation_while_settling_does_not_undo_commit(self):
        await self.trades.create(self.trade_id, 10, 20, Terms((gift1,), (gift2,), 5))
        await self.trades.approve(self.trade_id, 10, 1)
        first, contender = await self.hold_and_race(lambda trades: trades.cancel(self.trade_id, 10, 1))
        self.assertEqual(first["state"], "completed")
        self.assertIsInstance(contender, TradeError)
        self.assertEqual(self.calls, 1)
        self.assertEqual(await self.state(), ([20, 10], [95, 35]))

    async def test_competing_trade_cannot_send_the_same_ownership_occurrence(self):
        rival = uuid4()
        for trade_id in (self.trade_id, rival):
            await self.trades.create(trade_id, 10, 20, Terms((gift1,), (gift2,), 5))
            await self.trades.approve(trade_id, 10, 1)
        first, contender = await self.hold_and_race(lambda trades: trades.approve(rival, 20, 1))
        self.assertEqual(first["state"], "completed")
        self.assertIsInstance(contender, TradeError)
        self.assertEqual((await self.trades.get(rival, 10))[0]["state"], "open")
        self.assertEqual(len(await self.trades.history(20)), 1)
        self.assertEqual(await self.state(), ([20, 10], [95, 35]))
