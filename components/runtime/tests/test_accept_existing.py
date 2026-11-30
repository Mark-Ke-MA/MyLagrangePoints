"""Batch-control tests; no launchd, backend, model, or production paths used."""
from contextlib import ExitStack, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

PACKAGE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('accept_existing_fixture', PACKAGE / 'accept_existing.py')
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)


class ExistingBatchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name).resolve(); self.root = self.home / '.system-codex-test'
        for folder in ('config', 'state'): (self.root / folder).mkdir(parents=True, exist_ok=True)
        self.config = A.install.default_config(self.root)
        (self.root / 'config/deployment.json').write_text(json.dumps(self.config))
        self.events = []; self.generation = 1
        self.written = {'status':'passed','days':[{'status':'passed','events':2}]}
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        def mock(obj, name, **kwargs): return self.stack.enter_context(patch.object(obj, name, **kwargs))
        mock(A.Path, 'home', return_value=self.home)
        mock(A.runtime, 'synthetic', side_effect=lambda cfg: None)
        mock(A.install, 'verify_package', return_value='synthetic-release')
        mock(A.subprocess, 'check_output', return_value='synthetic-process\n')
        mock(A.subprocess, 'run', side_effect=self.offline)
        mock(A.install, 'service', side_effect=self.service)
        mock(A.install, 'install', side_effect=lambda *args: self.passed('upgrade'))
        mock(A.runtime, 'prepare', side_effect=lambda cfg: self.passed('runtime_prepare'))
        mock(A.memory, 'prepare', side_effect=lambda cfg: self.passed('memory_prepare'))
        mock(A.mcp_config, 'install', side_effect=lambda cfg: self.passed('mcp_install'))
        mock(A.runtime, 'binding', side_effect=self.binding)
        mock(A.runtime, 'status', return_value={'status':'passed','visibility':{'status':'passed'}})
        mock(A.runtime, 'verify_live', side_effect=lambda cfg: self.passed('guard'))
        mock(A.memory, 'run', side_effect=self.memory)
        mock(A, 'mcp_search', side_effect=self.recall)
        mock(A.cleanup_probe, 'run', side_effect=lambda cfg: self.passed('cleanup_protocol'))
        mock(A, 'stopped', return_value=True)
        mock(A, 'wait', side_effect=self.wait)
        mock(A.runtime, 'command', side_effect=self.command)
        mock(A, 'installed', side_effect=self.installed)
        import mqelite.codex.history as history
        self.history = SimpleNamespace(fetch_segments_with_coverage=self.history_fetch)
        mock(history, 'UnixMainHistoryTransport', return_value=object())
        mock(history, 'MainHistoryClient', return_value=self.history)

    def passed(self, event):
        self.events.append(event); return {'status':'passed'}
    def offline(self, *args, **kwargs):
        self.events.append('offline'); return SimpleNamespace(returncode=0)
    def service(self, cfg, action): return self.passed('service_' + action)
    def installed(self, root, *args):
        if args == ('runtime', 'prepare'): return self.passed('runtime_prepare')
        if args == ('memory-prepare',): return self.passed('memory_prepare')
        if args == ('services', 'load'): return self.passed('service_load')
        if args == ('runtime', 'rotate'): return self.command(self.config, 'rotate')
        raise AssertionError('unexpected installed command: ' + repr(args))
    def binding(self, cfg): return {'generation':self.generation,'thread_id':f'main-{self.generation}'}
    def memory(self, cfg):
        self.events.append('memory'); return self.written
    def recall(self, cfg):
        self.events.append('recall'); return {'status':'passed','hits':1,'source_tier':'indexed','truncated':False}
    def wait(self, check, seconds=90):
        if not check(): raise TimeoutError('synthetic readiness failure')
    def command(self, cfg, command):
        self.events.append(command)
        if command == 'rotate':
            self.assertEqual(json.loads((self.root/'state/batch-rotation.json').read_text())['status'],'intent')
            self.generation += 1
            return {'status':'pending','code':'runtime_starting'}
        return {'status':'passed'}
    def history_fetch(self, *args):
        self.events.append('history')
        return SimpleNamespace(coverage=SimpleNamespace(available_from_unix_ns=1),
                              segments=[SimpleNamespace(thread_id='main-1'),SimpleNamespace(thread_id='main-2')])
    def run_main(self):
        with redirect_stdout(io.StringIO()): return A.main()
    def report(self): return json.loads((self.root/'diagnostics/acceptance-latest.json').read_text())

    def test_upgrade_memory_rotate_and_restore_launchd_order(self):
        self.assertEqual(self.run_main(),0)
        self.assertEqual(self.events, ['offline','service_unload','upgrade','runtime_prepare','memory_prepare',
            'mcp_install','service_load','guard','memory','recall','cleanup_protocol','service_unload','rotate','history','history',
            'stop','service_load','guard','recall'])
        report=self.report(); self.assertEqual(report['status'],'passed')
        self.assertFalse(report['daily_memory_enabled'])
        self.assertEqual(report['stages']['rotation']['main_after']['generation'],2)
        self.assertEqual(json.loads((self.root/'state/batch-rotation.json').read_text())['status'],'completed')

    def test_failed_memory_stops_before_rotation_and_records_error(self):
        self.written={'status':'blocked','reason':'synthetic_missing_source','days':[]}
        self.assertEqual(self.run_main(),1)
        self.assertNotIn('rotate',self.events)
        self.assertFalse((self.root/'state/batch-rotation.json').exists())
        report=self.report(); self.assertEqual(report['status'],'blocked')
        self.assertEqual(report['stage'],'memory')
        self.assertIn('synthetic_missing_source',report['error']['detail'])
        self.assertEqual(self.events.count('service_load'),1)

    def test_existing_rotation_intent_rejects_replay_before_mutations(self):
        ledger=self.root/'state/batch-rotation.json'; ledger.write_text('{"status":"intent"}')
        with self.assertRaisesRegex(ValueError,'ledger already exists'): self.run_main()
        self.assertEqual(self.events,[])
        self.assertEqual(ledger.read_text(),'{"status":"intent"}')
        self.assertFalse((self.root/'diagnostics/acceptance-latest.json').exists())

    def test_completed_rotation_ledger_also_rejects_replay(self):
        (self.root/'state/batch-rotation.json').write_text('{"status":"completed"}')
        with self.assertRaisesRegex(ValueError,'ledger already exists'): self.run_main()
        self.assertEqual(self.events,[])

    def test_rotate_exception_preserves_intent_and_error(self):
        original=self.installed
        def fail(root, *args):
            if args==('runtime','rotate'):
                self.events.append('rotate'); raise RuntimeError('synthetic transport interrupted')
            return original(root,*args)
        with patch.object(A,'installed',side_effect=fail):
            self.assertEqual(self.run_main(),1)
        self.assertEqual(json.loads((self.root/'state/batch-rotation.json').read_text())['status'],'intent')
        self.assertIn('synthetic transport interrupted',self.report()['error']['detail'])
        self.assertEqual(self.events.count('rotate'),1)
