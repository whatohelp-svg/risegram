import asyncio
import concurrent.futures
from pathlib import Path
import random
import tempfile
import time
import unittest

from secret_santa import SantaError, SantaStore, pairs_for
from secret_santa_bot import BotAPIError, SantaBot, parse_message, stamp


GROUP = -1_000_000_000_015
NOW = 1_800_000_000


def update(actor, chat, text, private=False, **other):
    return {"message": {"chat": {"type": "private" if private else "supergroup", "id": chat},
                        "from": {"id": actor, "is_bot": False}, "text": text, **other}}


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "santa.sqlite3"
        self.store = SantaStore(self.path)
        self.store.setup()
        self.event = self.store.create(GROUP, 99, 25, NOW + 1, NOW + 90_000, NOW)

    def enroll(self, *ids):
        for person in ids:
            self.store.opt_in(person)
            self.store.join(GROUP, person, NOW)

    def test_consent_budget_dates_and_idempotent_entry(self):
        with self.assertRaises(SantaError):
            self.store.join(GROUP, 1, NOW)
        self.enroll(1)
        self.assertFalse(self.store.join(GROUP, 1, NOW))
        with self.assertRaises(SantaError):
            self.store.create(GROUP, 99, 25, NOW + 2, NOW + 10, NOW)
        with self.assertRaises(SantaError):
            self.store.create(GROUP - 1, 99, 0, NOW + 2, NOW + 1, NOW)
        with self.assertRaises(SantaError):
            self.store.join(GROUP, 2, NOW + 1)
        self.store.opt_out(1)
        self.assertFalse(self.store.leave(GROUP, 1))

    def test_drawing_atomic_and_persistent(self):
        self.enroll(1, 2, 3)
        with self.assertRaises(SantaError):
            self.store.draw_candidates(GROUP, NOW)
        event, roster = self.store.draw_candidates(GROUP, NOW + 1)
        with self.assertRaises(SantaError):
            self.store.draw(GROUP, event, roster, {1}, NOW + 1)
        self.assertIsNone(self.store.assignment(self.event, 1))
        self.assertTrue(self.store.leave(GROUP, 3))
        with self.assertRaises(SantaError):
            self.store.draw(GROUP, event, roster, {1, 2}, NOW + 1)
        event, roster = self.store.draw_candidates(GROUP, NOW + 1)
        self.assertEqual(self.store.draw(GROUP, event, roster, {1, 2}, NOW + 1), 2)
        with self.assertRaises(SantaError):
            self.store.draw(GROUP, event, roster, {1, 2}, NOW + 1)
        restarted = SantaStore(self.path)
        restarted.setup()
        self.assertEqual(restarted.assignment(event, 1)["recipient_id"], 2)
        self.assertEqual(restarted.assignment(event, 2)["recipient_id"], 1)
        self.assertIsNone(restarted.assignment(event, 3))

    def test_group_cancellation_and_limits(self):
        self.enroll(1, 2)
        self.store.cancel(GROUP)
        self.assertIsNone(self.store.status(GROUP, NOW))
        self.assertIsNone(self.store.claim(NOW + 1))
        with self.assertRaises(SantaError):
            self.store.draw_candidates(GROUP, NOW + 1)

    def test_notifications_single_claim_retry_and_no_post_deadline_send(self):
        self.enroll(1, 2)
        event, roster = self.store.draw_candidates(GROUP, NOW + 1)
        self.store.draw(GROUP, event, roster, roster, NOW + 1)
        with concurrent.futures.ThreadPoolExecutor(4) as executor:
            results = list(executor.map(lambda _: SantaStore(self.path).claim(NOW + 1), range(8)))
        got = [row for row in results if row]
        self.assertEqual([(1, "assignment"), (2, "assignment")],
                         sorted((row["user_id"], row["kind"]) for row in got))
        self.store.finish(event, 1, "assignment", "queued", NOW + 4)
        self.assertIsNone(self.store.claim(NOW + 3))
        self.assertEqual(self.store.claim(NOW + 4)["user_id"], 1)
        self.store.opt_out(1)
        self.store.opt_in(1)  # do not resurrect prior pending reminder
        self.assertEqual(self.store.claim(NOW + 3600)["user_id"], 2)
        self.assertIsNone(self.store.claim(NOW + 90_000))

    def test_derangements_and_formats(self):
        rng = random.Random(1817)
        outcomes = set()
        for _ in range(500):
            assignment = pairs_for([1, 2, 3, 4], rng)
            self.assertEqual(set(assignment), set(assignment.values()))
            self.assertTrue(all(giver != recipient for giver, recipient in assignment.items()))
            outcomes.add(tuple(assignment.values()))
        self.assertEqual(len(outcomes), 9)  # includes double swaps, not just cycles
        self.assertEqual(stamp("2026-12-20T00:00Z"), 1797724800)
        with self.assertRaises(SantaError):
            stamp("2026-02-30T00:00Z")


class BotTests(unittest.IsolatedAsyncioTestCase):
    async def test_permissions_private_fallback_and_message_scope(self):
        class Fake:
            def __init__(self):
                self.sent = []
            async def send(self, target, text, **options):
                self.sent.append((target, text, options))

        async def roles(group, ids):
            self.assertEqual(GROUP, group)
            return {i: "admin" if i == 99 else "member" for i in ids}

        async def label(recipient):
            return f"Участник {recipient}"

        with tempfile.TemporaryDirectory() as folder:
            store = SantaStore(Path(folder) / "santa.sqlite3")
            store.setup()
            future = time.time_ns() // 10**9 + 100
            api = Fake()
            bot = SantaBot(store, api, roles, label)
            await bot.single(update(1, GROUP, "/santa_cancel"), "santabot")
            self.assertIn("администратор", api.sent[-1][1])
            await bot.single(update(1, 1, "/santa_ready", True), "santabot")
            self.assertTrue(api.sent[-1][2]["private"])
            await bot.single(update(2, 2, "/santa_ready", True), "santabot")
            event = store.create(GROUP, 99, 7, future, future + 7200, future - 2)
            store.join(GROUP, 1, future - 1)
            store.join(GROUP, 2, future - 1)
            eid, roster = store.draw_candidates(GROUP, future)
            store.draw(GROUP, eid, roster, roster, future)
            await bot.single(update(1, GROUP, f"/santa_my {event}"), "santabot")
            self.assertNotIn("Участник 2", "\n".join(entry[1] for entry in api.sent))
            await bot.single(update(1, 1, f"/santa_my {event}", True), "santabot")
            self.assertIn("Участник 2", api.sent[-1][1])
            await bot.single(update(3, 3, f"/santa_my {event}", True), "santabot")
            self.assertIn("нет назначения", api.sent[-1][1])
            self.assertIsNone(parse_message(update(1, GROUP, "/santa_draw@otherbot"), "santabot"))
            self.assertIsNone(parse_message(update(1, GROUP, "/santa_draw", sender_chat={"id": GROUP}), "santabot"))

    async def test_ambiguous_delivery_is_not_retried(self):
        class UnknownAPI:
            def __init__(self):
                self.sends = 0
            async def send(self, target, text, **options):
                self.sends += 1
                raise BotAPIError(0)

        with tempfile.TemporaryDirectory() as folder:
            store = SantaStore(Path(folder) / "santa.sqlite3")
            store.setup()
            now = int(time.time())
            event = store.create(GROUP, 99, 7, now - 1, now + 7200, now - 3)
            for user in (1, 2):
                store.opt_in(user)
                store.join(GROUP, user, now - 2)
            _, roster = store.draw_candidates(GROUP, now)
            store.draw(GROUP, event, roster, roster, now)
            api = UnknownAPI()
            bot = SantaBot(store, api)
            self.assertTrue(await bot.deliver_one())
            self.assertTrue(await bot.deliver_one())
            self.assertFalse(await bot.deliver_one())
            self.assertEqual(api.sends, 2)
            self.assertIsNotNone(store.assignment(event, 1))
