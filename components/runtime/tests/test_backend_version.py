"""Validate the two reviewed backends without weakening version rejection."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lagrange_runtime import runtime


class BackendVersionTests(unittest.TestCase):
    def test_reviewed_versions_keep_home_and_socket(self):
        with tempfile.TemporaryDirectory() as temp:
            cfg = {'mode': 'synthetic', 'codex_home': temp + '/home',
                   'workspace': temp + '/workspace', 'runtime': {'app': temp + '/App'}}
            for version in ('codex-cli 0.163.0-alpha.11', 'codex-cli 0.169.0-alpha.11.1'):
                with self.subTest(version=version), \
                     patch.object(runtime, 'runtime_paths', return_value={'backend': Path(temp)/'socket'}), \
                     patch.object(runtime.subprocess, 'check_output', return_value=version):
                    args, env, actual = runtime.backend_launch(cfg)
                    self.assertEqual(actual, version)
                    self.assertEqual(env['CODEX_HOME'], cfg['codex_home'])
                    self.assertEqual(args[-3:], ['app-server', '--listen', 'unix://' + temp + '/socket'])

    def test_unreviewed_backend_is_rejected(self):
        with patch.object(runtime, 'runtime_paths', return_value={}), \
             patch.object(runtime.subprocess, 'check_output', return_value='codex-cli 999'):
            with self.assertRaisesRegex(ValueError, 'not validated'):
                runtime.backend_launch({'codex_home': '/synthetic/home'})


if __name__ == '__main__':
    unittest.main()
