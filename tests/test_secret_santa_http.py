"""Exercise the real polling worker over loopback HTTP; never use a real bot."""
import asyncio
from contextlib import AsyncExitStack
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestServer

import secret_santa as store_module
import secret_santa_bot as worker_module

BOT_ID = 900001
TOKEN = f"{BOT_ID}:test-credential-not-real"
BOT_NAME = "santa_fixture_bot"
GROUP = -1000000000042
OWNER, ALICE, BORIS, CAROL, OUTSIDER, UNLISTED = 10, 101, 102, 103, 104, 106
DRAW = worker_module.stamp("2026-12-24T13:00Z")
DEADLINE = worker_module.stamp("2026-12-25T18:00Z")


class StageScopeTests(unittest.TestCase):
    def test_stage_scope_requires_both_ids_and_rejects_wrong_sign(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                worker_module.stage_scope()
            os.environ["FLYGRAM_SANTA_STAGE_GROUPS"] = str(GROUP)
            with self.assertRaises(ValueError):
                worker_module.stage_scope()
            os.environ["FLYGRAM_SANTA_STAGE_USERS"] = f"{OWNER},{ALICE}"
            self.assertTrue(worker_module.stage_scope().allows(ALICE, GROUP))
            self.assertFalse(worker_module.stage_scope().allows(BORIS, GROUP))
            os.environ["FLYGRAM_SANTA_STAGE_USERS"] = str(GROUP)
            with self.assertRaises(ValueError):
                worker_module.stage_scope()


class BotGateway:
    """Subset of the native wire schema used by this worker."""

    def __init__(self):
        self.sequence = 0
        self.offset = 0
        self.pending = []
        self.attempts = []
        self.delivered = []
        self.polls = 0
        self.rate_limited_assignment = False
        self.lost_reminder_reply = False

    def update(self, sender, target, text):
        self.sequence += 1
        self.pending.append({"update_id": self.sequence, "message": {
            "message_id": self.sequence,
            "chat": {"id": target, "type": "supergroup" if target == GROUP else "private"},
            "from": {"id": sender, "first_name": f"User {sender}", "is_bot": False},
            "text": text,
        }})
        return self.sequence

    async def handle(self, request):
        operation = request.match_info["operation"]
        params = await request.json()
        if operation == "getMe":
            return self.ok({"id": BOT_ID, "first_name": "Santa Fixture", "username": BOT_NAME, "is_bot": True})
        if operation == "getUpdates":
            if params["allowed_updates"] != ["message"]:
                return web.json_response({"ok": False}, status=400)
            self.polls += 1
            self.offset = max(self.offset, params["offset"])
            self.pending = [update for update in self.pending if update["update_id"] >= self.offset]
            if not self.pending:
                await asyncio.sleep(.01)
            return self.ok(self.pending[:params["limit"]])
        if operation == "sendMessage":
            self.attempts.append(params)
            body = params["text"]
            if params["chat_id"] == ALICE and "ваш получатель" in body and not self.rate_limited_assignment:
                self.rate_limited_assignment = True
                return web.json_response({"ok": False, "error_code": 429,
                                          "parameters": {"retry_after": 3}}, status=429)
            if params["chat_id"] == BORIS and "срок подарка" in body and not self.lost_reminder_reply:
                # Commit to the gateway, then fail to return a usable Bot API
                # response: delivery is uncertain for the polling worker.
                self.lost_reminder_reply = True
                self.delivered.append(params)
                return web.Response(status=502, text="gateway response lost")
            self.delivered.append(params)
            return self.ok({"message_id": len(self.delivered)})
        return web.json_response({"ok": False}, status=404)

    @staticmethod
    def ok(result):
        return web.json_response({"ok": True, "result": result})


class PollingHTTPTests(unittest.IsolatedAsyncioTestCase):
    live_roles = False
    async def asyncSetUp(self):
        self.contexts = AsyncExitStack()
        await self.contexts.__aenter__()
        self.addAsyncCleanup(self.contexts.__aexit__, None, None, None)
        self.folder = self.contexts.enter_context(tempfile.TemporaryDirectory())
        self.path = Path(self.folder) / "santa.sqlite3"
        self.now = DRAW - 120
        self.gateway = BotGateway()
        self.roles = {OWNER: "creator", ALICE: "member", BORIS: "member", CAROL: "member"}
        self.role_calls = []
        if self.live_roles:
            await self.init_postgres()

        async def roles(group, ids):
            self.assertEqual(group, GROUP)
            self.role_calls.append(frozenset(ids))
            if self.live_roles:
                return await worker_module.membership(group, ids)
            return {actor: self.roles[actor] for actor in ids if actor in self.roles}

        async def label(actor):
            if self.live_roles:
                return await worker_module.recipient_label(actor)
            return f'<a href="tg://user?id={actor}">Test {actor}</a>'

        app = web.Application()
        app.router.add_post("/bot" + TOKEN + "/{operation}", self.gateway.handle)
        server = await self.contexts.enter_async_context(TestServer(app))
        base = str(server.make_url("/")).rstrip("/")
        clock = SimpleNamespace(time=lambda: self.now)
        constructor = worker_module.SantaBot
        self.contexts.enter_context(patch.object(worker_module, "config", return_value=(TOKEN, base, self.path)))
        self.contexts.enter_context(patch.object(store_module, "time", clock))
        self.contexts.enter_context(patch.object(worker_module, "time", clock))
        scope = worker_module.StageScope(frozenset({GROUP}), frozenset({OWNER, ALICE, BORIS, CAROL, OUTSIDER}))
        self.contexts.enter_context(patch.object(worker_module, "stage_scope", return_value=scope))
        self.contexts.enter_context(patch.object(worker_module, "SantaBot",
                                                  side_effect=lambda store, api, scope: constructor(store, api, roles, label, scope)))
        self.task = self.start_worker()
        self.contexts.push_async_callback(self.stop_worker)

    def start_worker(self):
        return asyncio.create_task(worker_module.run())

    async def stop_worker(self):
        self.task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await self.task

    async def until(self, predicate):
        async with asyncio.timeout(5):
            while not predicate():
                if self.task.done():
                    self.task.result()
                    self.fail("Polling task stopped before predicate")
                await asyncio.sleep(.01)

    async def command(self, actor, target, text):
        update_id = self.gateway.update(actor, target, text)
        await self.until(lambda: self.gateway.offset > update_id)

    async def advance(self, now):
        before = self.gateway.polls
        self.now = now
        await self.until(lambda: self.gateway.polls >= before + 2)

    def messages_to(self, user, marker, *, attempts=False):
        rows = self.gateway.attempts if attempts else self.gateway.delivered
        return [row for row in rows if row["chat_id"] == user and marker in row["text"]]

    def notices(self):
        with sqlite3.connect(self.path) as db:
            return dict(db.execute("SELECT (user_id || ':' || kind),state FROM santa_notice ORDER BY user_id"))

    async def participant_left(self, actor):
        del self.roles[actor]

    async def test_group_to_private_delivery_and_reminder_over_http(self):
        create = "/santa_create 50 2026-12-24T13:00Z 2026-12-25T18:00Z"
        await self.command(UNLISTED, UNLISTED, "/santa_ready")
        await self.command(OWNER, GROUP - 1, create)
        self.assertEqual(self.gateway.attempts, [], "out-of-scope accounts and groups receive no replies")
        await self.command(ALICE, GROUP, create)
        self.assertEqual(len(self.messages_to(GROUP, "только администратор")), 1)
        await self.command(OWNER, GROUP, create)
        self.assertEqual(len(self.messages_to(GROUP, "Участие добровольное")), 1)
        await self.command(ALICE, GROUP, "/santa_join")
        self.assertEqual(len(self.messages_to(GROUP, "/santa_ready боту")), 1)
        for actor in (ALICE, BORIS, CAROL):
            await self.command(actor, actor, "/santa_ready")
            await self.command(actor, GROUP, "/santa_join")
        await self.command(ALICE, GROUP, "/santa_join")
        self.assertEqual(len(self.messages_to(GROUP, "Вы уже участвуете.")), 1)
        await self.command(OWNER, GROUP, "/santa_draw")
        self.assertEqual(len(self.messages_to(GROUP, "Розыгрыш доступен с даты")), 1)

        await self.participant_left(CAROL)  # Left the group after opting in.
        await self.advance(DRAW)
        await self.command(OWNER, GROUP, f"/santa_draw@{BOT_NAME}")
        self.assertIn(frozenset({OWNER, ALICE, BORIS, CAROL}), self.role_calls)
        self.assertEqual(len(self.messages_to(GROUP, "распределено 2")), 1)
        self.assertFalse(self.messages_to(GROUP, "tg://user?id="))
        self.assertFalse(self.messages_to(CAROL, "ваш получатель"))
        self.assertEqual(len(self.messages_to(ALICE, "ваш получатель", attempts=True)), 1)
        self.assertEqual(self.notices()[f"{ALICE}:assignment"], "queued")

        # The scheduled retry, assignments, pending reminders and opt-ins all
        # recover from the same on-disk database, not memory in the worker.
        await self.stop_worker()
        self.task = self.start_worker()
        await self.advance(DRAW + 2)
        self.assertEqual(len(self.messages_to(ALICE, "ваш получатель", attempts=True)), 1)
        await self.advance(DRAW + 3)
        for actor, recipient in ((ALICE, BORIS), (BORIS, ALICE)):
            [assignment] = self.messages_to(actor, "ваш получатель")
            self.assertTrue(assignment["protect_content"])
            self.assertEqual(assignment["parse_mode"], "HTML")
            self.assertIn(f"tg://user?id={recipient}", assignment["text"])
            self.assertNotIn(f"tg://user?id={actor}", assignment["text"])
        self.assertEqual(len(self.messages_to(ALICE, "ваш получатель", attempts=True)), 2)
        await self.command(OWNER, GROUP, "/santa_draw")
        self.assertEqual(len(self.messages_to(GROUP, "распределено 2")), 1)

        await self.command(ALICE, GROUP, "/santa_my 1")
        self.assertFalse(self.messages_to(GROUP, "ваш получатель"))
        await self.command(OUTSIDER, OUTSIDER, "/santa_my 1")
        self.assertEqual(len(self.messages_to(OUTSIDER, "нет назначения")), 1)

        await self.advance(DEADLINE - 86401)
        self.assertEqual(len(self.messages_to(BORIS, "срок подарка")), 0)
        await self.advance(DEADLINE - 86400)
        self.assertTrue(self.gateway.lost_reminder_reply)
        self.assertEqual(self.notices()[f"{BORIS}:reminder"], "unknown")
        for actor in (ALICE, BORIS):
            [reminder] = self.messages_to(actor, "срок подарка")
            self.assertTrue(reminder["protect_content"])
            self.assertRegex(reminder["text"], re.escape("/santa_my 1"))
        await self.advance(DEADLINE - 3600)
        self.assertEqual(len(self.messages_to(BORIS, "срок подарка", attempts=True)), 1)
        await self.command(BORIS, BORIS, "/santa_my 1")
        self.assertEqual(len(self.messages_to(BORIS, f"tg://user?id={ALICE}")), 2)

@unittest.skipUnless(os.getenv("FLYGRAM_SANTA_POSTGRES_FIXTURE") == "1", "disposable PostgreSQL fixture not selected")
class PostgresPollingHTTPTests(PollingHTTPTests):
    """Identical Bot API scenario using the real membership and name SQL."""
    live_roles = True
    # Fixed dedicated local fixture; do not accept an external DSN.
    # Credentials below are only used by the ephemeral CI service.
    writer_dsn = "host=127.0.0.1 port=54329 dbname=santa_e2e user=santa_fixture_owner password=santa_fixture_owner_only"
    reader_dsn = "host=127.0.0.1 port=54329 dbname=santa_e2e user=santa_fixture_bot password=santa_fixture_bot_only"

    async def init_postgres(self):
        import psycopg
        self.contexts.enter_context(patch.dict(os.environ, {"RISEGRAM_LEDGER_DSN": self.reader_dsn}))
        async with await psycopg.AsyncConnection.connect(self.writer_dsn) as conn:
            marker = await (await conn.execute(
                "SELECT current_database(), to_regclass('public.santa_e2e_fixture_marker') IS NOT NULL"
            )).fetchone()
            self.assertEqual(marker, ("santa_e2e", True))
            self.assertEqual(conn.info.server_version // 10000, 18)
            await conn.execute("UPDATE channel_members SET status='active' WHERE channel_id=42 AND user_id=%s", (CAROL,))
        self.assertEqual(await worker_module.membership(GROUP, [OWNER, ALICE, BOT_ID, 105, OUTSIDER]),
                         {OWNER: "creator", ALICE: "member"})  # bot, tombstone, outsider excluded
        self.assertEqual(await worker_module.membership(GROUP - 1, [OWNER]), {})  # broadcast, not group
        self.assertEqual(await worker_module.membership(GROUP - 2, [OWNER]), {})  # deleted group
        self.assertIn("&lt;Alice &amp; Friends&gt;", await worker_module.recipient_label(ALICE))
        self.assertIn("недоступен", await worker_module.recipient_label(105))
        async with await psycopg.AsyncConnection.connect(self.reader_dsn) as read_only:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                await read_only.execute("UPDATE channel_members SET role='admin' WHERE false")
            await read_only.rollback()

    async def participant_left(self, actor):
        import psycopg
        async with await psycopg.AsyncConnection.connect(self.writer_dsn) as conn:
            await conn.execute("UPDATE channel_members SET status='left' WHERE channel_id=42 AND user_id=%s", (actor,))
        self.assertNotIn(actor, await worker_module.membership(GROUP, [actor]))
