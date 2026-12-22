import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from clean_relaunch import start_fresh_bot

class FreshPolling(unittest.IsolatedAsyncioTestCase):
    async def test_queue_and_webhook_guards(self):
        for flag, url, count, active in [
            ('0', '', 0, False), ('1', 'https://example.invalid', 0, False),
            ('1', '', 1, False), ('1', '', 0, True)
        ]:
            bot = Mock(get_webhook_info=AsyncMock(return_value=SimpleNamespace(
                url=url, pending_update_count=count)))
            dp = Mock(start_polling=AsyncMock(), resolve_used_update_types=Mock(return_value=['message']))
            ready = asyncio.Event()
            with patch.dict(os.environ, FLYGRAM_FRESH_POLLING=flag):
                task = asyncio.create_task(start_fresh_bot(bot, dp, ready))
                await asyncio.sleep(0)
                dp.start_polling.assert_not_called()
                ready.set()
                await asyncio.sleep(0)
                self.assertEqual(dp.start_polling.await_count, int(active))
                bot.delete_webhook.assert_not_called()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
