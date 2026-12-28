import hashlib
import os
import unittest
from unittest.mock import patch

from ops.pg18_transfer import params, Stop, Ingress


class GuardTests(unittest.TestCase):
    @patch.dict(os.environ, {
        'FLYGRAM_AIVEN_REALM_SHA256':'a'*64, 'RISEGRAM_LEDGER_LIMIT':'2',
        'FLYGRAM_AIVEN_ENDPOINT_SHA256':hashlib.sha256(b'test.aivencloud.com:1234').hexdigest(),
        'FLYGRAM_AIVEN_CA':'-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----',
        'FLYGRAM_AIVEN_URL':'postgres://user:fixture@test.aivencloud.com:1234/defaultdb?sslmode=require',
    }, clear=True)
    def test_endpoint(self):
        uri = os.environ['FLYGRAM_AIVEN_URL']
        for value in [uri.replace('test.', 'other.'), uri.replace('1234','4321'),
                      uri.replace('defaultdb','other'), uri+'&hostaddr=127.0.0.1',
                      uri+'&options=unsafe', uri+'&sslrootcert=/tmp/other']:
            with self.assertRaises(Stop):
                params(value, True)
        with self.assertRaises(Stop):
            params("host=ep-test-pooler.example.neon.tech dbname=flygram_fresh",False)
        ok=params(uri,True)
        self.assertEqual(ok["sslmode"], "verify-full")
        self.assertEqual(ok["dbname"], "flygram_fresh")
        del os.environ['FLYGRAM_AIVEN_CA']
        with self.assertRaises(Stop):
            params(uri, True)

    def test_rx_budget(self):
        with patch.object(Ingress,'read',side_effect=[100,140,200,201,99]):
            m=Ingress(100)
            self.assertEqual(m.check(),40)
            with self.assertRaises(Stop):
                m.check(1)
            with self.assertRaises(Stop):
                m.check()
            with self.assertRaises(Stop):
                m.check()
