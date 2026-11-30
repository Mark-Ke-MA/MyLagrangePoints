import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lagrange_runtime import common, diagnostics, log_retention


class LoadReductionTests(unittest.TestCase):
    def test_snapshot_can_skip_fsync_but_durable_default_keeps_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'state.json'
            with patch.object(common.os, 'fsync') as sync:
                common.atomic_json(path, {'a': 1}, durable=False)
                sync.assert_not_called()
                self.assertEqual(json.loads(path.read_text()), {'a': 1})
                common.atomic_json(path, {'a': 2})
                sync.assert_called_once()

    def test_retention_preserves_tail_and_active_append_descriptor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'logs').mkdir()
            log = root / 'logs/gui.log'
            log.write_bytes(b'old\n' * 100 + b'recent\n' * 10)
            fd = os.open(log, os.O_WRONLY | os.O_APPEND)
            try:
                result = log_retention.maintain(root, limit=200, keep=70)
                self.assertIn('gui.log', result)
                self.assertLessEqual((root / 'logs/gui.log.previous').stat().st_size, 70)
                self.assertIn(b'recent\n', (root / 'logs/gui.log.previous').read_bytes())
                os.write(fd, b'after\n')
                self.assertEqual(log.read_bytes(), b'after\n')
                self.assertEqual(log_retention.maintain(root, limit=200, keep=70), {})
            finally:
                os.close(fd)

    def test_retention_never_follows_log_symlink_or_touches_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'logs').mkdir()
            target = root / 'state.json'; target.write_bytes(b'x' * 500)
            (root / 'logs/gui.log').symlink_to(target)
            result = log_retention.maintain(root, limit=200, keep=70)
            self.assertIn('error', result['gui.log'])
            self.assertEqual(target.read_bytes(), b'x' * 500)

    def test_health_expires_after_multiple_sampling_intervals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'state').mkdir()
            common.atomic_json(root / 'state/runtime.json', {'status': 'passed', 'supervisor_pid': 1})
            common.atomic_json(diagnostics.report_path(root), {'schema': 1, 'status': 'passed',
                               'supervisor_pid': 1, 'sampled_at': 1000})
            self.assertEqual(diagnostics.read_status(root, now=1060)['status'], 'passed')
            self.assertEqual(diagnostics.read_status(root, now=1091)['code'], 'diagnostics_stale')
