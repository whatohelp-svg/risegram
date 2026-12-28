import asyncio
import hashlib
import os
import unittest
from unittest.mock import patch, MagicMock

import clean_relaunch
import ledger_connection


class TestEndpoint(unittest.TestCase):
    @patch.dict(os.environ, {
        'FLYGRAM_AIVEN_REALM_SHA256':'a'*64, 'RISEGRAM_LEDGER_LIMIT':'2',
        'FLYGRAM_AIVEN_ENDPOINT_SHA256':hashlib.sha256(b'test.aivencloud.com:1234').hexdigest(),
        'FLYGRAM_AIVEN_CA':'-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----',
        'FLYGRAM_AIVEN_URL':'postgres://user:fixture@test.aivencloud.com:1234/defaultdb?sslmode=require',
    }, clear=True)
    @patch('psycopg.connect')
    def test_reject_other_database_before_connect(self, dial):
        validate = lambda: clean_relaunch.validate_clean_boot(True, "/data/flygram_fresh.db")
        uri = os.environ['FLYGRAM_AIVEN_URL']
        for bad in [uri.replace('test.', 'other.'), uri.replace('1234','4321'),
                    uri.replace('defaultdb','other'), uri+'&hostaddr=127.0.0.1',
                    uri+'&service=elsewhere']:
            with patch.dict(os.environ, FLYGRAM_AIVEN_URL=bad), self.assertRaises(RuntimeError):
                validate()
        with self.assertRaises(RuntimeError):
            clean_relaunch.validate_clean_boot(False, "/data/flygram_fresh.db")
        dial.assert_not_called()
        db = dial.return_value.__enter__.return_value
        db.execute.return_value.fetchone.return_value=(False,)
        with self.assertRaises(RuntimeError):
            validate()
        self.assertNotIn("RISEGRAM_LEDGER_DSN", os.environ)
        db.execute.return_value.fetchone.return_value=(True,)
        validate()
        self.assertIn("sslmode=verify-full", os.environ["RISEGRAM_LEDGER_DSN"])
        self.assertEqual(dial.call_args.kwargs['dbname'], "flygram_fresh")


class TestBound(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_limit_and_recovery(self):
        active = peak = 0
        async def run(i):
            nonlocal active,peak
            async with ledger_connection.connect("synthetic"):
                active+=1
                peak=max(peak,active)
                try:
                    await asyncio.sleep(0.005)
                    if i==4:
                        raise ValueError('simulated rollback')
                finally:
                    active-=1
        with patch.object(ledger_connection, '_limit', 2), patch.object(
                ledger_connection.psycopg.AsyncConnection,'connect') as connect:
            connect.return_value=MagicMock()
            out=await asyncio.gather(*(run(i) for i in range(36)),return_exceptions=True)
            self.assertEqual(peak,2)
            self.assertEqual(sum(isinstance(x,ValueError) for x in out),1)
            self.assertEqual(out.count(None),35)
            self.assertEqual(active,0)
