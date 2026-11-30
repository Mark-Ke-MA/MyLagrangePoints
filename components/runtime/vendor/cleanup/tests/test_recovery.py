import copy
from dataclasses import replace
import unittest

from cleanup.model import Thread
from cleanup.recovery import recover


class FakeSource:
    def __init__(self):
        self.threads = {
            'child': Thread('child', False, 'c', parent='gone', internal=True, paths=('old-child',)),
            'main': Thread('main', False, 'm'),
        }
        self.protected = {'main': ['current_main']}
        self.calls = []

    def collect(self):
        return dict(self.threads), copy.deepcopy(self.protected)

    def verify_absent(self, members, paths):
        if set(members) & set(self.threads):
            raise ValueError('still present')

    def archive_internal(self, tid):
        self.calls.append(('archive', tid))
        self.threads[tid] = replace(self.threads[tid], archived=True, archive_marker='archived-'+tid)

    def delete(self, tid):
        self.calls.append(('delete', tid))
        del self.threads[tid]


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.source = FakeSource()
        self.state = {'archives': {'untouched': {'marker': 'x', 'first_seen': 1}},
                      'pending': {'gone': {'members': ['gone', 'child'], 'ancestors': []}}}
        self.saved = []

    def save(self, state):
        self.saved.append(copy.deepcopy(state))

    def run_recovery(self, apply=True):
        return recover(self.source, self.state, 'gone', self.save, apply=apply)

    def assert_blocked(self):
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertEqual(self.source.calls, [])
        self.assertIn('gone', self.state['pending'])

    def test_plan_has_no_writes_or_mutations(self):
        before = copy.deepcopy(self.state)
        self.assertEqual(self.run_recovery(False)['status'], 'eligible')
        self.assertEqual(self.source.calls, [])
        self.assertEqual(self.saved, [])
        self.assertEqual(self.state, before)

    def test_recovers_only_internal_residue(self):
        self.assertEqual(self.run_recovery()['status'], 'recovered')
        self.assertEqual(self.source.calls, [('archive', 'child'), ('delete', 'child')])
        self.assertEqual(set(self.source.threads), {'main'})
        self.assertEqual(self.state['pending'], {})
        self.assertEqual(self.state['archives']['untouched']['first_seen'], 1)
        self.assertEqual(self.saved[-2]['pending']['gone']['recovery_attempts']['child'], 'deleted_verified')

    def test_ordinary_survivor_not_deleted(self):
        self.source.threads['child'] = replace(self.source.threads['child'], internal=False)
        self.assert_blocked()

    def test_active_survivor_not_deleted(self):
        self.source.threads['child'] = replace(self.source.threads['child'], idle=False)
        self.assert_blocked()

    def test_protected_survivor_not_deleted(self):
        self.source.protected['child'] = ['mqelite_read_window']
        self.assert_blocked()

    def test_root_still_present_never_retried(self):
        self.source.threads['gone'] = Thread('gone', True, 'g')
        self.assert_blocked()

    def test_missing_root_api_uncertain_stops(self):
        def unavailable(*args):
            raise TimeoutError()
        self.source.verify_absent = unavailable
        with self.assertRaises(TimeoutError):
            self.run_recovery()
        self.assertEqual(self.source.calls, [])

    def test_retained_reference_protects_child(self):
        self.source.threads['main'] = replace(self.source.threads['main'], references=('child',))
        self.assert_blocked()

    def test_new_child_outside_original_members_blocks(self):
        self.source.threads['new'] = Thread('new', False, 'n', internal=True, parent='gone')
        self.assert_blocked()

    def test_ancestry_escape_blocks(self):
        self.source.threads['child'] = replace(self.source.threads['child'], parent='unrelated')
        self.assert_blocked()

    def test_nested_children_deleted_first(self):
        self.source.threads['leaf'] = Thread('leaf', False, 'l', parent='child', internal=True)
        self.state['pending']['gone']['members'].append('leaf')
        self.run_recovery()
        self.assertEqual(self.source.calls, [('archive', 'leaf'), ('delete', 'leaf'),
                                             ('archive', 'child'), ('delete', 'child')])

    def test_prior_uncertain_request_never_retried(self):
        self.state['pending']['gone']['recovery_attempts'] = {'child': 'delete_requested'}
        self.assert_blocked()

    def test_timeout_leaves_pending_and_no_automatic_retry(self):
        def fail(tid):
            self.source.calls.append(('delete', tid))
            raise TimeoutError()
        self.source.delete = fail
        with self.assertRaises(TimeoutError):
            self.run_recovery()
        self.assertEqual(self.saved[-1]['pending']['gone']['recovery_attempts']['child'], 'delete_requested')
        before = list(self.source.calls)
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertEqual(self.source.calls, before)

    def test_already_absent_group_verified_and_settled(self):
        del self.source.threads['child']
        self.run_recovery()
        self.assertEqual(self.source.calls, [])
        self.assertEqual(self.state['pending'], {})

    def test_group_change_between_plan_and_apply_blocks(self):
        original = self.source.collect
        count = 0
        def changed():
            nonlocal count
            count += 1
            if count == 2:
                self.source.threads['child'] = replace(self.source.threads['child'], archive_marker='new')
            return original()
        self.source.collect = changed
        self.assert_blocked()

    def test_archive_causing_new_reference_stops_before_delete(self):
        original = self.source.archive_internal
        def archive(tid):
            original(tid)
            self.source.threads['main'] = replace(self.source.threads['main'], references=('child',))
        self.source.archive_internal = archive
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertEqual(self.source.calls, [('archive', 'child')])
        self.assertIn('gone', self.state['pending'])


    def test_present_root_self_reference_orders_children_before_one_identity(self):
        self.source.threads['gone'] = Thread('gone', True, 'g',
            references=('gone',), paths=('root-original', 'root-same-id-copy'))
        self.source.threads['child'] = replace(self.source.threads['child'],
            references=('gone', 'child'))
        self.state['pending']['gone']['paths'] = ['root-original', 'root-same-id-copy', 'old-child']
        verified = []
        original = self.source.verify_absent
        def verify(members, paths):
            verified.append((set(members), set(paths)))
            return original(members, paths)
        self.source.verify_absent = verify
        result = recover(self.source, self.state, 'gone', self.save,
                         apply=True, allow_present_root=True)
        self.assertEqual(result['status'], 'recovered')
        self.assertEqual(self.source.calls, [('archive', 'child'), ('delete', 'child'), ('delete', 'gone')])
        self.assertIn(({'gone'}, {'root-original', 'root-same-id-copy'}), verified)
        self.assertEqual(self.state['pending'], {})
        self.assertIn('main', self.source.threads)

    def test_real_cross_member_cycle_still_blocks_before_requests(self):
        self.source.threads['gone'] = Thread('gone', True, 'g', references=('child',))
        with self.assertRaisesRegex(ValueError, 'remaining dependency cycle'):
            recover(self.source, self.state, 'gone', self.save,
                    apply=True, allow_present_root=True)
        self.assertEqual(self.source.calls, [])
        self.assertIn('gone', self.state['pending'])

    def test_self_reference_does_not_bypass_root_protection(self):
        self.source.threads['gone'] = Thread('gone', True, 'g', references=('gone',))
        self.source.protected['gone'] = ['mqelite_day_missing']
        with self.assertRaisesRegex(ValueError, 'protected'):
            recover(self.source, self.state, 'gone', self.save,
                    apply=True, allow_present_root=True)
        self.assertEqual(self.source.calls, [])


if __name__ == '__main__':
    unittest.main()
