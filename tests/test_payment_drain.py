import ast
import asyncio
from dataclasses import FrozenInstanceError, replace
import os
from pathlib import Path
import sqlite3
import types
import unittest
from unittest.mock import AsyncMock, patch

from payment_drain_readiness_fixture import (
    Generation, Observation, OldSQLiteCounts, review_readiness, synthetic_sqlite_counts,
)

ROOT = Path(__file__).resolve().parent.parent


def bot_function(name, scope):
    source = ROOT / "bot.py"
    module = ast.parse(source.read_text())
    fn, = [node for node in module.body if isinstance(node, ast.AsyncFunctionDef) and node.name == name]
    fn.decorator_list = []  # no running dispatcher or Bot API
    snippet = ast.parse("from __future__ import annotations")
    snippet.body.append(fn)
    exec(compile(snippet, str(source), "exec"), scope)
    return scope[name]


class PaymentFenceTest(unittest.IsolatedAsyncioTestCase):
    async def test_invoice_creation_fenced_before_database_or_platform(self):
        class FakeWalletError(ValueError):
            pass
        request = types.SimpleNamespace(send_invoice=AsyncMock())
        fn = bot_function("send_stars_invoice", {
            "economy": types.SimpleNamespace(WalletError=FakeWalletError),
        })
        with patch.dict(os.environ, {"FLYGRAM_OLD_PAYMENT_DRAIN": "1"}):
            with self.assertRaises(FakeWalletError):
                await fn(request, 1, title="fixture", description="fixture", payload="synthetic", stars=1, label="fixture")
        request.send_invoice.assert_not_awaited()

    async def test_precheckout_refused_including_owner_before_any_account_lookup(self):
        fn = bot_function("on_pre_checkout", {})
        ready = asyncio.Event()
        ready.set()
        query = types.SimpleNamespace(from_user=types.SimpleNamespace(id=42), answer=AsyncMock())
        with patch.dict(os.environ, {"FLYGRAM_OLD_PAYMENT_DRAIN": "1"}):
            await fn(query, ledger_ready=ready)
        self.assertFalse(query.answer.await_args.kwargs["ok"])

    def test_paid_and_recovery_handlers_have_no_drain_guard(self):
        module = ast.parse((ROOT / "bot.py").read_text())
        for name in ("on_paid", "recover_wallet_jobs", "complete_risestars_order"):
            node, = [n for n in module.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name]
            text = ast.unparse(node)
            self.assertNotIn("old_payment_drain_active", text)
            self.assertNotIn("FLYGRAM_OLD_PAYMENT_DRAIN", text)


class ReadinessFixtureTest(unittest.TestCase):
    def sample(self):
        g = Generation(42, "old-deploy", "sqlite-A", "native-A")
        first = Observation(g, "fence-case", 1000, OldSQLiteCounts(0,0,0,0), 0,0,0,0,140,50,
                            True, True, True, True, 1)
        final = replace(first, captured_unix=1075, old_consumer_count=0)
        return g, first, final

    def test_sqlite_snapshot_counts_unknown_and_inflight_states_without_writes(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.executescript("""
            CREATE TABLE purchases(status text);
            CREATE TABLE native_wallet_jobs(status text);
            CREATE TABLE native_game_results(id int);
            CREATE TABLE market_listings(status text);
            INSERT INTO purchases VALUES ('done'),('refunded'),('processing'),('failed'),('unknown');
            INSERT INTO native_wallet_jobs VALUES ('pending'),('declined'),('done');
            INSERT INTO native_game_results VALUES (1);
            INSERT INTO market_listings VALUES ('active'),('sold'),('cancelled'),('processing');
        """)
        changes = conn.total_changes
        self.assertEqual(synthetic_sqlite_counts(conn), OldSQLiteCounts(3,1,1,1))
        self.assertEqual(conn.total_changes, changes)

    def test_unknown_checkout_coverage_late_provider_update_and_failed_receipt_all_block(self):
        g, first, final = self.sample()
        for final_with_issue in (
            replace(final, accepted_checkout_coverage_proven=False),
            replace(final, unclosed_accepted_checkouts=None),
            replace(final, pending_provider_updates=None),
            replace(final, max_seen_old_update=141),
            replace(final, paid_event_sequence=51),
            replace(final, sqlite=OldSQLiteCounts(1,0,0,0)),
            replace(final, unknown_platform_charges=1),
            replace(final, old_consumer_count=1),
        ):
            with self.subTest(issue=final_with_issue):
                out = review_readiness(g, "fence-case", 990, first, final_with_issue, 1080)
                self.assertTrue(out.blockers)
                self.assertIsNone(out.evidence_digest)

    def test_sealed_evidence_is_bound_to_exact_pair_and_fence(self):
        g, first, final = self.sample()
        out = review_readiness(g, "fence-case", 990, first, final, 1080)
        self.assertEqual(out.blockers, ())
        self.assertEqual(len(out.evidence_digest), 64)
        self.assertEqual(out, review_readiness(g, "fence-case", 990, first, final, 1081))
        self.assertIsNone(review_readiness(g, "wrong-fence", 990, first, final, 1080).evidence_digest)
        self.assertIsNone(review_readiness(g, "fence-case", 990, first, final, 2000).evidence_digest)
        other = replace(g, native_ledger_generation="native-B")
        self.assertIsNone(review_readiness(other, "fence-case", 990, first, final, 1080).evidence_digest)
        with self.assertRaises(FrozenInstanceError):
            final.pending_provider_updates = 1
