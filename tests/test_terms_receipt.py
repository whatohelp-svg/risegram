import os
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import database as db
import terms_policy


class TermsReceipts(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, db, "DB_PATH", db.DB_PATH)
        db.DB_PATH = os.path.join(folder.name, "terms.sqlite")
        await db.init_db()

    async def test_reused_revision_requires_fresh_consent_and_preserves_history(self):
        await db.execute(
            "INSERT INTO rg_terms_acceptance(tg_id,version,document_hash,accepted_at) VALUES(?,?,?,?)",
            (11, terms_policy.VERSION, "earlier-document-digest", db.now()),
        )
        self.assertFalse(await terms_policy.accepted(11))
        with patch.object(terms_policy, "safe_send", AsyncMock()):
            await terms_policy.confirm(object(), 11)
        self.assertTrue(await terms_policy.accepted(11))
        self.assertFalse(await terms_policy.accepted(12))
        await terms_policy.accept(11)
        rows = await db.fetchall("SELECT version, document_hash FROM rg_terms_acceptance WHERE tg_id=?", (11,))
        self.assertEqual({(r["version"], r["document_hash"]) for r in rows}, {
            (terms_policy.VERSION, "earlier-document-digest"),
            (terms_policy.RECEIPT_REVISION, terms_policy.DIGEST),
        })

    async def test_exact_existing_receipt_still_valid_without_reacceptance(self):
        await db.execute(
            "INSERT INTO rg_terms_acceptance(tg_id,version,document_hash,accepted_at) VALUES(?,?,?,?)",
            (18, terms_policy.VERSION, terms_policy.DIGEST, db.now()),
        )
        self.assertTrue(await terms_policy.accepted(18))
        await terms_policy.accept(18)
        self.assertEqual(await db.scalar("SELECT count(*) FROM rg_terms_acceptance WHERE tg_id=?", (18,)), 1)

    def test_latest_button_fits_callback_data_and_is_hash_bound(self):
        uid = 9223372036854775807
        markup = terms_policy.markup(uid)
        callbacks = [button.callback_data for row in markup.inline_keyboard for button in row if button.callback_data]
        self.assertTrue(callbacks)
        self.assertIn(f"terms:accept:{terms_policy.RECEIPT_REVISION}:{uid}", callbacks)
        self.assertNotIn(f"terms:accept:{terms_policy.VERSION}:{uid}", callbacks)
        self.assertTrue(all(len(raw.encode()) <= 64 for raw in callbacks))
