import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from ops.readiness import ENDPOINTS, probe, verify_archive


class ReadinessTests(unittest.TestCase):
    def test_probe_checks_both_endpoints_even_on_failure(self):
        response = Mock(side_effect=[302, 200])
        self.assertFalse(probe(8, response))
        self.assertEqual([call.args for call in response.call_args_list],
                         [(host, path, 8) for _, host, path in ENDPOINTS])

    def test_probe_transport_error_and_success(self):
        self.assertFalse(probe(1, Mock(side_effect=[TimeoutError(), 200])))
        self.assertTrue(probe(1, Mock(return_value=200)))

    def test_archive_decode_is_local_and_writes_no_output(self):
        with tempfile.TemporaryDirectory() as directory:
            dump = Path(directory, "fixture.dump")
            payload = b"PGDMP local test fixture"
            dump.write_bytes(payload)
            sha = hashlib.sha256(payload).hexdigest()
            runner = Mock(return_value=subprocess.CompletedProcess([], 0))
            self.assertTrue(verify_archive(dump, sha.upper(), 5, runner))
            runner.assert_called_once_with(
                ["pg_restore", "--file=-", "--", str(dump)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=False, timeout=5,
            )
            runner.reset_mock()
            self.assertFalse(verify_archive(dump, "0" * 64, 5, runner))
            self.assertFalse(verify_archive(dump, "invalid", 5, runner))
            runner.assert_not_called()
            runner.return_value = subprocess.CompletedProcess([], 1)
            self.assertFalse(verify_archive(dump, sha, 5, runner))
            runner.side_effect = subprocess.TimeoutExpired("pg_restore", 5)
            self.assertFalse(verify_archive(dump, sha, 5, runner))


if __name__ == "__main__":
    unittest.main()
