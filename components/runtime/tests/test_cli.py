import contextlib
import io
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from lagrange_runtime import cli, install
from lagrange_runtime.common import atomic_json


class CliTests(unittest.TestCase):
    def test_status_preserves_maintenance_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cfg = install.default_config(root)
            path = root / 'deployment.json'
            atomic_json(path, cfg)
            atomic_json(root / 'state/maintenance.json', {'status': 'pending', 'consumed_sequence': 0})
            with patch('lagrange_runtime.runtime.command', return_value={'status': 'passed'}):
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    result = cli.main(['--config', str(path), 'status'])
            self.assertEqual(result, 1)
            self.assertEqual(json.loads(stream.getvalue())['status'], 'pending')

    def test_verify_supplies_imports_to_every_test_process(self):
        with patch.object(install, 'verify_package', return_value='fixture'), patch.object(cli.subprocess, 'run') as run:
            run.return_value.returncode = 0
            self.assertEqual(cli.verify()['status'], 'passed')
            self.assertEqual(run.call_count, 3)
            for call in run.call_args_list:
                self.assertIn(str(install.PACKAGE / 'vendor/mqelite/src'), call.kwargs['env']['PYTHONPATH'])
                self.assertEqual(call.kwargs['env']['PYTHONDONTWRITEBYTECODE'], '1')


if __name__ == '__main__':
    unittest.main()
