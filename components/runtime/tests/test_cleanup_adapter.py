import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from lagrange_runtime import cleanup

class CleanupAdapterTests(unittest.TestCase):
    def test_apply_requires_explicit_enable(self):
        self.assertEqual(cleanup.run({'cleanup':{'enabled':True}},apply=True)['reason'],'cleanup_apply_not_enabled')
    def test_relocated_wrapper_no_fleet_lock(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); home=root/'home'
            config=dict(root=str(root/'facility'),codex_home=str(home),backend_socket=str(home/'app-server-control/app-server-control.sock'),history_socket=str(root/'history.sock'),cleanup={'enabled':True})
            with patch.object(cleanup,'process_persona',return_value={'candidate_groups':1,'results':{},'unresolved_deletes':0}) as call:
                result=cleanup.run(config)
                self.assertEqual(result['status'],'passed'); self.assertFalse(call.call_args.kwargs['apply'])
                self.assertEqual(call.call_args.args[0]['mqelite']['closed_days'],3)
                self.assertNotIn('shared_backup_lock',call.call_args.args[1])
    def test_pending_day_blocks_only_affected_history(self):
        import json
        from datetime import date
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/'coverage.json'; file.write_text(json.dumps({'schema':1,'days':{'2026-01-01':{'status':'pending'}}}))
            source=object.__new__(cleanup.CoverageSource)
            source.config={'coverage_file':str(file),'mqelite':{'timezone':'Europe/London','day_boundary':'03:00'}}
            history=SimpleNamespace(segments=[SimpleNamespace(thread_id='old'),SimpleNamespace(thread_id='other')],coverage=SimpleNamespace(available_from_unix_ns=1))
            source.history=SimpleNamespace(fetch_segments_with_coverage=lambda *args:history)
            with patch.object(cleanup.LiveSource,'collect',return_value=({},{})), patch.object(cleanup,'required_days',side_effect=lambda segments,tid,*args:{date(2026,1,1) if tid=='old' else date(2026,1,2)}):
                _,protected=source.collect()
            self.assertEqual(protected,{'old':['laptop_source_coverage_pending']})
