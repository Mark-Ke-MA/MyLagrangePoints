"""Reproduce non-cascading backend deletion through the ordinary cleanup path."""
import copy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import time
import unittest

from cleanup.cli import process_persona
from cleanup.model import Thread
from cleanup.recovery import recover
from cleanup.storage import write_json


class Source:
    def __init__(self, *args):
        self.threads = {
            'root': Thread('root', True, 'r'),
            'child': Thread('child', False, 'c', parent='root', internal=True),
            'leaf': Thread('leaf', False, 'l', parent='child', internal=True),
            'main': Thread('main', False, 'm'),
        }
        self.protected = {'main': ['current_main']}
        self.calls = []

    def collect(self):
        return dict(self.threads), copy.deepcopy(self.protected)

    def archive_internal(self, tid):
        self.calls.append(('archive', tid))
        self.threads[tid] = replace(self.threads[tid], archived=True, archive_marker='a-' + tid)

    def delete(self, tid):
        self.calls.append(('delete', tid))
        if not self.threads[tid].archived:
            raise ValueError('backend requires archival before deletion')
        # Deliberately no cascade: deleting a parent never deletes a child.
        del self.threads[tid]

    def verify_absent(self, members, paths):
        if set(members) & set(self.threads):
            raise ValueError('member remains')

    def close(self):
        pass


class GroupDeletionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / 'synthetic'
        self.directory.mkdir()
        self.path = self.directory / 'state.json'
        self.state = {'archives': {'root': {'marker': 'r', 'first_seen': time.time() - 300000}},
                      'pending': {}}
        write_json(self.path, self.state)
        self.source = Source()

    def run_cleanup(self):
        return process_persona({'name': 'synthetic'},
                               {'state_dir': self.temp.name, 'mqelite_source': 'unused'},
                               source_factory=lambda *args: self.source, apply=True)

    def test_non_cascading_backend_deletes_children_then_root(self):
        summary = self.run_cleanup()
        self.assertEqual(self.source.calls, [('archive', 'leaf'), ('delete', 'leaf'),
                                            ('archive', 'child'), ('delete', 'child'),
                                            ('delete', 'root')])
        self.assertEqual(summary['results'], {'deleted': 1})
        self.assertEqual(summary['unresolved_deletes'], 0)
        self.assertEqual(set(self.source.threads), {'main'})
        self.assertEqual(json.loads(self.path.read_text())['pending'], {})

    def test_sixteen_children_are_all_explicitly_deleted(self):
        self.source.threads = {tid: t for tid, t in self.source.threads.items() if not t.internal}
        for n in range(16):
            tid = f'child{n:02}'
            self.source.threads[tid] = Thread(tid, False, tid, parent='root', internal=True)
        summary = self.run_cleanup()
        deletes = [tid for op, tid in self.source.calls if op == 'delete']
        self.assertEqual(len(deletes), 17)
        self.assertEqual(deletes[-1], 'root')
        self.assertEqual(summary['unresolved_deletes'], 0)

    def test_internal_references_also_determine_order(self):
        self.source.threads['sibling'] = Thread('sibling', False, 's', parent='root', internal=True,
                                               references=('leaf',))
        self.run_cleanup()
        deletes = [tid for op, tid in self.source.calls if op == 'delete']
        self.assertLess(deletes.index('sibling'), deletes.index('leaf'))
        self.assertEqual(deletes[-1], 'root')

    def test_timeout_persists_request_and_does_not_delete_root_or_retry(self):
        def fail(tid):
            self.source.calls.append(('delete', tid))
            raise TimeoutError('unknown outcome')
        self.source.delete = fail
        summary = self.run_cleanup()
        pending = json.loads(self.path.read_text())['pending']['root']
        self.assertEqual(pending['recovery_attempts']['leaf'], 'delete_requested')
        self.assertEqual(summary['unresolved_deletes'], 1)
        calls = list(self.source.calls)
        self.run_cleanup()
        self.assertEqual(self.source.calls, calls)
        self.assertIn('root', self.source.threads)

    def test_active_child_prevents_all_operations(self):
        self.source.threads['child'] = replace(self.source.threads['child'], idle=False)
        self.run_cleanup()
        self.assertEqual(self.source.calls, [])

    def test_memory_protected_root_prevents_all_operations(self):
        self.source.protected['root'] = ['mqelite_evidence_unavailable']
        self.run_cleanup()
        self.assertEqual(self.source.calls, [])

    def test_present_root_requires_explicit_recovery_choice(self):
        state = {'archives': {}, 'pending': {'root': {'members': ['root', 'child', 'leaf'], 'paths': []}}}
        with self.assertRaisesRegex(ValueError, 'root still present'):
            recover(self.source, state, 'root', lambda value: None, apply=True)
        result = recover(self.source, state, 'root', lambda value: None,
                         apply=True, allow_present_root=True)
        self.assertEqual(result['status'], 'recovered')

    def test_unarchived_ordinary_root_cannot_be_recovered_by_flag(self):
        self.source.threads['root'] = replace(self.source.threads['root'], archived=False)
        state = {'pending': {'root': {'members': ['root', 'child', 'leaf']}}}
        with self.assertRaisesRegex(ValueError, 'archived ordinary'):
            recover(self.source, state, 'root', lambda value: None,
                    apply=True, allow_present_root=True)
        self.assertEqual(self.source.calls, [])


if __name__ == '__main__':
    unittest.main()
