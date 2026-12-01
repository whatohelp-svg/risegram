"""Exercise monetary browser rounds against a disposable PostgreSQL schema."""
import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

import native_economy as ledger
import web_games


@unittest.skipUnless(os.getenv("RISEGRAM_WEB_TEST_DSN"), "requires a test PostgreSQL database")
class WebGameTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_retry_and_stale_guess_are_applied_once(self):
        dsn = os.environ["RISEGRAM_WEB_TEST_DSN"]
        self.assertIn("test", conninfo_to_dict(dsn)["dbname"])
        schema = "web_games_" + uuid4().hex
        conn = await psycopg.AsyncConnection.connect(dsn, autocommit=True)
        async with conn:
            await conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            try:
                scoped = make_conninfo(dsn, options="-csearch_path=" + schema)
                with patch.dict(os.environ, RISEGRAM_LEDGER_DSN=scoped), \
                     patch.object(ledger, "account", AsyncMock(return_value=17)), \
                     patch.object(web_games, "card", side_effect=[{"rank": 7, "suit": "♠"}, {"rank": 9, "suit": "♥"}]):
                    await ledger.setup()
                    async with ledger.transaction() as tx:
                        await tx.execute("""CREATE TABLE stars_balances(
                            user_id bigint PRIMARY KEY,balance bigint NOT NULL,updated_at timestamptz)""")
                        await tx.execute("""CREATE TABLE stars_transactions(
                            user_id bigint,amount bigint,reason text,title text,date integer)""")
                        await tx.execute("INSERT INTO stars_balances VALUES(17,100,now())")

                    player, key = {"tg_id": 11}, str(uuid4())
                    first, retry = await asyncio.gather(*(web_games.start(player,"hl","stars","20",key) for _ in range(2)))
                    self.assertEqual(first["id"], retry["id"])

                    async def play(action, version):
                        async with ledger.transaction() as tx:
                            round_ = await web_games.read(tx, player["tg_id"], first["id"])
                            await web_games.advance(tx, round_, await web_games.now(tx), action, version)
                            return round_

                    correct, replay = await asyncio.gather(*(play("hi", 0) for _ in range(2)))
                    self.assertEqual(correct["state"]["card"]["rank"], 9)
                    self.assertEqual(replay["state"]["version"], 1)
                    win, retry = await asyncio.gather(*(play("cash", 1) for _ in range(2)))
                    self.assertEqual(win["status"], "won")
                    self.assertEqual(retry["payout"], 42)

                    # A crash that expires with no browser polling still settles as a loss.
                    with patch.object(web_games, "crash_point", return_value=1):
                        pending = await web_games.start(player, "crash", "stars", "10", str(uuid4()))
                    self.assertNotIn("crash_at", pending)
                    async with ledger.transaction() as tx:
                        await tx.execute("""UPDATE risegram_web_rounds SET state=jsonb_set(state,'{starts_at}','0')
                                           WHERE game_id=%s""", (pending["id"],))
                        await web_games.maintain(tx)
                        expired = await web_games.read(tx, player["tg_id"], pending["id"])
                        self.assertEqual(expired["status"], "lost")
                        self.assertIsNone(await web_games.read(tx, 12, pending["id"]))
                        row = await (await tx.execute("SELECT balance FROM stars_balances")).fetchone()
                        self.assertEqual(row["balance"], 112)
                        rows = await (await tx.execute("SELECT amount FROM stars_transactions")).fetchall()
                        self.assertEqual(sorted(row["amount"] for row in rows), [-20, -10, 42])
            finally:
                await conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
