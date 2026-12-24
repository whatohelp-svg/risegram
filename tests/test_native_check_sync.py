import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import api
import native_economy


class NativeCheckSyncTest(unittest.IsolatedAsyncioTestCase):
    async def test_issuer_sync_cannot_change_official_check(self):
        local = MagicMock()
        local.commit = AsyncMock()
        local.execute = AsyncMock()
        local.execute.return_value.fetchall.return_value = []
        ledger = MagicMock()
        ledger.execute = AsyncMock()
        ledger.execute.return_value.fetchone.return_value = {"company_name": "FlyGram Developer"}
        with patch.object(api.config, "CLEAN_RELAUNCH_BOOT", True), \
             patch.object(api.config, "MTPROTO_ADMIN_API_URL", "http://fixture.invalid"), \
             patch.object(api.config, "MTPROTO_ADMIN_API_TOKEN", "fixture"), \
             patch.object(api.db, "connect") as db, patch.object(api.db, "get_user") as get_user, \
             patch.object(native_economy, "transaction") as tx, patch.object(api, "ClientSession") as sessions, \
             patch.object(api, "_verification_sync_state", {}), patch.object(api, "_verification_sync_last", {}), \
             patch.object(api, "_verification_sync_locks", {}):
            tx.return_value.__aenter__.return_value = ledger
            db.return_value.__aenter__.return_value = local
            post = sessions.return_value.__aenter__.return_value.post = MagicMock()
            response = post.return_value.__aenter__.return_value
            response.status = 200
            response.json = AsyncMock(return_value={"found": True, "user_id": 123})
            for flag in (False, True):
                get_user.return_value = {"phone": "79999999999", "verified": flag}
                result = await api.sync_mtproto_verification(7, force=True)
                self.assertTrue(result.get("role_preserved"), result)
                self.assertTrue((await api.sync_mtproto_verification(7)).get("cached"))
            self.assertEqual(post.call_count, 2)
            for call in post.call_args_list:
                self.assertTrue(call.args[0].endswith("/resolve-by-phone"))
