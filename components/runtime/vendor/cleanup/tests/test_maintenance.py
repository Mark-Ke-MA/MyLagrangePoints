import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from cleanup.storage import lock

PROJECT = Path(__file__).resolve().parents[1]


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        config = json.loads((PROJECT / 'examples/config.json').read_text())
        config.update(personas=[], state_dir=str(self.root / 'state'),
                      shared_backup_lock=str(self.root / 'shared.lock'))
        self.config = self.root / 'config.json'
        self.config.write_text(json.dumps(config))
        self.shared = config['shared_backup_lock']
        self.marker = self.root / 'called'
        # The real backup wrapper runs beside a synthetic backup script only.
        copy = self.root / 'Projects/CodexGlobalCleanup'
        (copy / 'cleanup').mkdir(parents=True)
        for name in ('__init__.py', 'storage.py'):
            shutil.copyfile(PROJECT / 'cleanup' / name, copy / 'cleanup' / name)
        shutil.copyfile(PROJECT / 'backup_with_lock.py', copy / 'backup_with_lock.py')
        backup = copy.parent / 'CodexGlobalBackup'
        backup.mkdir()
        (backup / 'backup.sh').write_text('print called > "$PWD/called"\nexit 7\n')
        self.backup = [sys.executable, str(copy / 'backup_with_lock.py'), '--config', str(self.config)]
        self.maintenance = [sys.executable, str(PROJECT / 'maintenance.py'), '--config', str(self.config),
                            '--', sys.executable, '-c', "from pathlib import Path; Path('called').touch()"]

    def invoke(self, command, cwd=None):
        return subprocess.run(command, cwd=cwd or self.root, capture_output=True, text=True, timeout=10)

    def test_busy_lock_blocks_backup_cleanup_and_owner_command(self):
        with lock(self.shared):
            backup = self.invoke(self.backup)
            maintenance = self.invoke(self.maintenance)
            cleanup = self.invoke([sys.executable, '-m', 'cleanup.cli', 'plan', '--config', str(self.config)], PROJECT)
        self.assertEqual(backup.returncode, 1, backup.stderr)
        self.assertIn('lock busy', backup.stdout)
        self.assertEqual(maintenance.returncode, 1, maintenance.stderr)
        self.assertIn('command was not started', maintenance.stdout)
        self.assertEqual(json.loads(cleanup.stdout)['reason'], 'BlockingIOError')
        self.assertFalse(self.marker.exists())
        self.assertFalse((self.root / 'state/last-run.json').exists())

    def test_backup_exit_code_propagated_and_lock_released(self):
        result = self.invoke(self.backup)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertTrue(self.marker.exists())
        with lock(self.shared):
            pass

    def test_owner_command_runs_when_lock_available(self):
        result = self.invoke(self.maintenance)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.marker.exists())
        with lock(self.shared):
            pass


if __name__ == '__main__':
    unittest.main()
