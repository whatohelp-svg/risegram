import unittest
from unittest.mock import AsyncMock, patch
import direct_gifts
import native_drops


class GiftDelivery(unittest.IsolatedAsyncioTestCase):
    async def test_ordinary_gift_never_creates_offer(self):
        with patch.object(direct_gifts, "standard", AsyncMock(return_value=[{"gift_id":4}])), \
             patch.object(native_drops, "apply_command", AsyncMock()) as apply:
            await direct_gifts.grant(dict(gid=4, recipient=123, nonce="test"))
        calls = [c.args for c in apply.await_args_list]
        self.assertEqual([c[2] for c in calls], ["/v1/gifts/give"]*2)
        self.assertTrue(calls[0][4]["dry_run"])
        self.assertEqual(calls[1][4], dict(gift_id=4, user_id=123, upgrade=False))

    async def test_nft_private_offer_closes_on_error(self):
        with patch.object(native_drops, "original", AsyncMock(return_value=b"test")), \
             patch.object(native_drops, "pool_material", AsyncMock(return_value=({},{}))), \
             patch.object(native_drops, "apply_command", AsyncMock(side_effect=[
                 {"gift_id": 18}, {}, {}, ValueError("missing recipient"), {}])) as apply:
            with self.assertRaises(ValueError):
                await direct_gifts.grant(dict(slug="plushpepe", title="Test", recipient=123, nonce="test"))
        calls = [c.args for c in apply.await_args_list]
        self.assertTrue(calls[0][4]["support_only"])
        self.assertFalse(calls[0][4]["enabled"])
        self.assertEqual(calls[-1][4],dict(gift_id=18,enabled=False))

    async def test_only_explicit_fresh_drops(self):
        with patch.object(native_drops.config, "MTPROTO_ADMIN_API_TOKEN", "fixture"), \
             patch.object(native_drops.drops, "list_admin_drops", return_value=[
                 dict(id=i, gift_id="plushpepe", publish_requested=i==2) for i in (1,2)]), \
             patch.object(native_drops, "publish", AsyncMock()) as publish, \
             patch.object(native_drops.db, "get_meta", AsyncMock(return_value="ok")), \
             patch.object(native_drops.asyncio, "sleep", AsyncMock(side_effect=StopAsyncIteration)):
            with self.assertRaises(StopAsyncIteration):
                await native_drops.fresh_worker()
            publish.assert_awaited_once()
            self.assertEqual(publish.await_args.args[2]["id"], 2)

    def test_resume_abandoned_pool_without_recreating_offer(self):
        key, action = "rg-app-drop-13", "full-pool-v1"
        row = dict(collectible_revision_id=None,status="running",stale=False)
        choose = lambda: native_drops.next_pool_action(row,key,action,10)
        self.assertEqual(choose(),action)
        row["stale"] = True
        self.assertEqual(choose(),action+"-resume")
        row.update(collectible_revision_id=42,published=key+"-"+action+"-resume",
                   supply_total=10,pool_status="published")
        self.assertIsNone(choose())
        row["supply_total"] = 4
        with self.assertRaises(ValueError):
            choose()
        with self.assertRaises(ValueError):
            native_drops.next_pool_action(None,key,action,10)
