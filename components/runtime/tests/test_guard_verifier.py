import unittest
from unittest.mock import patch, MagicMock
from lagrange_runtime import runtime
from mqelite.codex.transport import RpcError


class GuardVerifierTests(unittest.TestCase):
    def run_probe(self, code):
        client = MagicMock()
        def request(method, params):
            if method == 'thread/read':
                return {'thread': {'id': 'test', 'turns': []}}
            raise RpcError(code, 'Protected main cannot be archived or deleted')
        client.request.side_effect = request
        with patch.object(runtime, 'runtime_paths', return_value={'proxy': 'fixture'}), \
             patch.object(runtime, 'binding', return_value={'thread_id': 'test'}), \
             patch.object(runtime, 'health_ready', return_value=True), \
             patch.object(runtime, 'rpc', return_value=client):
            return runtime.verify_live({})

    def test_redacted_expected_error_is_accepted(self):
        self.assertNotIn('Protected main', str(RpcError(-32001, 'Protected main')))
        self.assertEqual(self.run_probe(-32001)['status'], 'passed')

    def test_other_errors_not_misreported_as_guard_success(self):
        with self.assertRaises(RpcError):
            self.run_probe(-32603)
