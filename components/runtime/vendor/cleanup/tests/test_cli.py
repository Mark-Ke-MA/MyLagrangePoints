import json
from pathlib import Path
import tempfile
import time
import unittest
from cleanup.cli import process_persona
from cleanup.model import Thread
from cleanup.storage import write_json, lock
from cleanup.storage import load_config
from cleanup.cli import main


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = dict(state_dir=self.temp.name, mqelite_source='unused')
        self.persona = dict(name='synthetic')
        self.calls = []
        outer = self
        class Source:
            def __init__(self, *args):
                self.threads = {
                    'root': Thread('root', True, 'r'),
                    'fork': Thread('fork', True, 'f', references=('root',)),
                    'main': Thread('main', False, 'm')}
            def collect(self):
                return dict(self.threads), {'main': ['current_main']}
            def delete(self, tid):
                outer.calls.append(tid)
                del self.threads[tid]
            def verify_absent(self, members, paths):
                assert not (set(members) & set(self.threads))
            def close(self):
                pass
        self.source = Source

    def age(self):
        directory = Path(self.temp.name) / 'synthetic'
        directory.mkdir()
        write_json(directory/'state.json', {'archives': {
            'root': {'first_seen': time.time()-300000, 'marker': 'r'},
            'fork': {'first_seen': time.time()-300000, 'marker': 'f'}}, 'pending': {}})

    def test_plan_never_deletes(self):
        self.age()
        summary = process_persona(self.persona, self.config, self.source)
        self.assertEqual(summary['candidate_groups'], 2)
        self.assertEqual(self.calls, [])

    def test_partial_failure_is_persisted_and_peer_continues(self):
        self.age()
        base = self.source
        outer = self
        class Source(base):
            def __init__(self, *args):
                super().__init__(*args)
                self.threads['peer'] = Thread('peer',True,'p')
            def delete(self, tid):
                if tid == 'fork':
                    outer.calls.append(tid)
                    del self.threads[tid]
                    raise TimeoutError('response lost after server deletion')
                super().delete(tid)
        path = Path(self.temp.name)/'synthetic/state.json'
        state = json.loads(path.read_text())
        state['archives']['peer'] = dict(marker='p',first_seen=time.time()-300000)
        write_json(path,state)
        summary = process_persona(self.persona,self.config,Source,apply=True)
        self.assertEqual(self.calls,['fork','peer'])
        self.assertEqual(summary['unresolved_deletes'],1)
        pending = json.loads(path.read_text())['pending']['fork']
        self.assertEqual(pending['ancestors'],['root'])

    def test_nested_fork_applied_leaf_first(self):
        self.age()
        base = self.source
        class Source(base):
            def __init__(self,*args):
                super().__init__(*args)
                self.threads['leaf'] = Thread('leaf',True,'l',references=('fork',))
        path = Path(self.temp.name)/'synthetic/state.json'
        state=json.loads(path.read_text())
        state['archives']['leaf']=dict(marker='l',first_seen=time.time()-300000)
        write_json(path,state)
        process_persona(self.persona,self.config,Source,apply=True)
        self.assertEqual(self.calls,['leaf','fork','root'])

    def test_apply_fork_then_root(self):
        self.age()
        summary = process_persona(self.persona, self.config, self.source, apply=True)
        self.assertEqual(self.calls, ['fork', 'root'])
        self.assertEqual(summary['results'], {'deleted': 2})
        self.assertEqual(summary['unresolved_deletes'], 0)

    def test_new_reference_between_plan_and_apply(self):
        self.age()
        base = self.source
        class Source(base):
            def collect(self):
                if hasattr(self, 'collected'):
                    self.threads['new'] = Thread('new', False, 'n', references=('fork',))
                self.collected = True
                return super().collect()
        summary = process_persona(self.persona, self.config, Source, apply=True)
        self.assertEqual(self.calls, [])
        self.assertIn('changed_since_plan', summary['results'])

    def test_pending_delete_never_retried(self):
        self.age()
        path = Path(self.temp.name)/'synthetic/state.json'
        state = json.loads(path.read_text())
        state['pending']['fork'] = {'ancestors': ['root']}
        write_json(path, state)
        summary = process_persona(self.persona, self.config, self.source, apply=True)
        self.assertEqual(self.calls, [])
        self.assertEqual(summary['unresolved_deletes'], 1)

    def test_lock_excludes_second_run(self):
        path = Path(self.temp.name)/'test.lock'
        with lock(path):
            with self.assertRaises(BlockingIOError):
                with lock(path):
                    self.fail('second lock acquired')

    def test_example_apply_disabled(self):
        example = Path(__file__).resolve().parents[1] / 'examples/config.json'
        with self.assertRaisesRegex(ValueError, 'apply disabled'):
            main(['apply', '--config', str(example)])

    def test_runtime_state_overlap_rejected(self):
        example = Path(__file__).resolve().parents[1] / 'examples/config.json'
        config = json.loads(example.read_text())
        config['state_dir'] = config['personas'][0]['home']
        path = Path(self.temp.name)/'bad.json'
        write_json(path, config)
        with self.assertRaisesRegex(ValueError, 'separate'):
            load_config(path)


if __name__ == '__main__':
    unittest.main()
