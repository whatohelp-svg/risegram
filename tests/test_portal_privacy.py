import os
import tempfile
import unittest
from types import SimpleNamespace

import database as db
import terms_policy


class PortalPrivacy(unittest.IsolatedAsyncioTestCase):
    async def test_subscription_is_separate_and_reversible(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = db.DB_PATH
            self.addCleanup(setattr, db, "DB_PATH", old)
            db.DB_PATH = os.path.join(tmp, "test.db")
            await db.init_db()
            chat = 910000099
            await db.get_or_create_user(chat, "Test", None)
            self.assertNotIn(chat, await db.newsletter_recipients())
            await db.set_newsletter(chat, True)
            await db.set_newsletter(chat, True)
            self.assertEqual((await db.newsletter_recipients()).count(chat), 1)
            await db.set_newsletter(chat, False)
            self.assertNotIn(chat, await db.newsletter_recipients())

    async def test_deletion_and_refund_links(self):
        for path, action in [("/data-requests", "data_request"), ("/refunds", "support")]:
            response = await terms_policy.page(SimpleNamespace(path=path))
            self.assertIn("https://t.me/risegrambot?start=" + action, response.text)
            self.assertEqual(response.status, 200)
