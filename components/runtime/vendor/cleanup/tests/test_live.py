from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from cleanup.live import LiveSource
from cleanup.model import Thread, build_plan, observe_archives


class LiveTests(TestCase):
    def test_explicit_memory_opt_out_keeps_main_and_reference_protection(self):
        source = LiveSource.__new__(LiveSource)
        source.config = dict(name='tester', home='/synthetic', mqelite=False)
        source.history = Mock()
        source.history.fetch_segments_with_coverage.return_value = SimpleNamespace(
            coverage=SimpleNamespace(available_from_unix_ns=0, prior_history_complete=True),
            segments=[SimpleNamespace(thread_id='old'), SimpleNamespace(thread_id='main')])
        source.rpc = Mock()
        source.rpc.request.side_effect = lambda method, params: dict(thread=dict(
            id=params['threadId'], status=dict(type='idle')))
        threads = dict(old=Thread('old', True, 'old'), main=Thread('main', False, 'main'),
                       fork=Thread('fork', False, 'fork', references=('old',)))
        with patch('cleanup.live.scan', return_value=threads), patch('cleanup.live.load_evidence') as reader:
            actual, protection = source.collect()
        reader.assert_not_called()
        self.assertEqual(protection, {'main': ['current_main']})
        ledger = observe_archives(actual, {}, 0)
        plan = build_plan(actual, ledger, 300000, protection)
        self.assertIn('retained_reference', plan.reasons['old'])
        del actual['fork']
        plan = build_plan(actual, ledger, 300000, protection)
        self.assertEqual(plan.order, ['old'])
        self.assertIn('current_main', plan.reasons['main'])
