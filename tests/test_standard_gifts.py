import unittest
from unittest.mock import AsyncMock, patch
import standard_gifts as gifts


class CatalogTest(unittest.IsolatedAsyncioTestCase):
    async def test_standard_prices_preflight_and_repeat(self):
        with patch.object(gifts, "apply_command", new_callable=AsyncMock) as send:
            self.assertEqual(await gifts.publish(None, set()), 11)
            calls = [c.args for c in send.await_args_list]
            self.assertEqual([c[3] for c in calls], ["preview"] * 11 + ["create"] * 11)
            self.assertEqual([c[4]["stars"] for c in calls[11:]], [15]*2 + [25]*2 + [50]*4 + [100]*3)
            self.assertEqual([c[4]["convert_stars"] for c in calls[11:]], [13]*2 + [21]*2 + [43]*4 + [85]*3)
            self.assertTrue(all(c[4]["enabled"] and not c[4]["limited"] for c in calls))
            self.assertEqual(len({c[5]["file"] for c in calls}), 11)
            self.assertEqual(await gifts.publish(None, {c[1]+"-create" for c in calls}), 0)
            self.assertEqual(len(gifts.plan({"Love Heart"})), 10)
            self.assertEqual(send.await_count, 22)

    async def test_failed_preview_writes_nothing(self):
        with patch.object(gifts, "apply_command", new_callable=AsyncMock, side_effect=ValueError) as send:
            with self.assertRaises(ValueError):
                await gifts.publish(None, set())
            self.assertEqual(send.await_args.args[3], "preview")
