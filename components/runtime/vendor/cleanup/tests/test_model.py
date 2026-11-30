import unittest
from dataclasses import replace
from cleanup.model import Thread, observe_archives, build_plan, execute_plan

NOW = 1_000_000


def plan(items, protected=None):
    threads = {t.id: t for t in items}
    ledger = observe_archives(threads, {}, NOW - 300_000)
    return build_plan(threads, ledger, NOW, protected or {})


class RetentionTests(unittest.TestCase):
    def test_three_day_boundary(self):
        t = Thread('root', True, 'm')
        ts = {'root': t}
        s = observe_archives(ts, {}, NOW)
        self.assertEqual(build_plan(ts, s, NOW + 259199, {}).order, [])
        self.assertEqual(build_plan(ts, s, NOW + 259200, {}).order, ['root'])

    def test_unarchive_and_rearchive_reset(self):
        t = Thread('root', True, 'm')
        s = observe_archives({'root': t}, {}, NOW)
        s = observe_archives({'root': replace(t, archived=False)}, s, NOW + 10)
        s = observe_archives({'root': t}, s, NOW + 20)
        self.assertEqual(s['root']['first_seen'], NOW + 20)

    def test_changed_file_and_clock_reversal_reset(self):
        t = Thread('root', True, 'm')
        s = observe_archives({'root': t}, {}, NOW)
        changed = observe_archives({'root': replace(t, archive_marker='n')}, s, NOW+20)
        self.assertEqual(changed['root']['first_seen'], NOW+20)
        self.assertEqual(observe_archives({'root': t}, s, NOW-1)['root']['first_seen'], NOW-1)


class DependencyTests(unittest.TestCase):
    def test_fork_chain_leaf_first(self):
        p = plan([Thread('root', True, 'r'), Thread('fork', True, 'f', references=('root',)),
                  Thread('leaf', True, 'l', references=('fork',))])
        self.assertEqual(p.order, ['leaf', 'fork', 'root'])

    def test_active_fork_protects_all_ancestors(self):
        p = plan([Thread('root', True, 'r'), Thread('fork', True, 'f', references=('root',)),
                  Thread('leaf', False, 'l', references=('fork',)), Thread('peer', True, 'p')])
        self.assertEqual(p.order, ['peer'])
        self.assertIn('retained_reference', p.reasons['root'])

    def test_young_fork_protects_parent(self):
        ts = {t.id: t for t in [Thread('root', True, 'r'), Thread('fork', True, 'f', references=('root',))]}
        ledger = {'root': {'marker': 'r', 'first_seen': 0}, 'fork': {'marker': 'f', 'first_seen': NOW}}
        self.assertEqual(build_plan(ts, ledger, NOW, {}).order, [])

    def test_main_and_mq_protection(self):
        p = plan([Thread('main', True, 'm'), Thread('old', True, 'o')],
                 {'main': ['current_main'], 'old': ['mqelite_release_unavailable']})
        self.assertEqual(p.order, [])

    def test_nested_agents_one_group(self):
        p = plan([Thread('root', True, 'r'), Thread('a', False, 'a', parent='root', internal=True),
                  Thread('a1', False, 'b', parent='a', internal=True)])
        self.assertEqual(p.order, ['root'])
        self.assertEqual(p.groups['root'], {'root', 'a', 'a1'})

    def test_external_fork_of_internal_protects_group(self):
        p = plan([Thread('root', True, 'r'), Thread('a', True, 'a', parent='root', internal=True),
                  Thread('fork', False, 'f', references=('a',))])
        self.assertEqual(p.order, [])

    def test_active_child_protects_group(self):
        p = plan([Thread('root', True, 'r'), Thread('a', True, 'a', parent='root', internal=True, idle=False)])
        self.assertEqual(p.order, [])

    def test_cycles_and_ancestors_stay_out(self):
        p = plan([Thread('a', True, 'a', references=('b',)),
                  Thread('b', True, 'b', references=('a', 'root')), Thread('root', True, 'r')])
        self.assertEqual(p.order, [])

    def test_orphan_protected_without_blocking_peer_or_referenced_ancestor(self):
        p = plan([Thread('a', True, 'a', internal=True, parent='missing', references=('ancestor',)),
                  Thread('child', False, 'c', internal=True, parent='a'),
                  Thread('ancestor', True, 'r'), Thread('peer', True, 'p')])
        self.assertEqual(p.order, ['peer'])
        self.assertEqual(p.groups['a'], {'a', 'child'})
        self.assertIn('orphaned_internal', p.reasons['a'])
        self.assertIn('retained_reference', p.reasons['ancestor'])

    def test_spawn_cycle_still_rejected(self):
        with self.assertRaises(ValueError):
            plan([Thread('a', True, 'a', internal=True, parent='b'),
                  Thread('b', True, 'b', internal=True, parent='a')])

    def test_recheck_error_is_not_reported_as_delete(self):
        p = plan([Thread('root', True, 'r')])
        def recheck(_):
            raise ValueError('metadata changed')
        result = execute_plan(p, lambda _: self.fail('must not delete'), recheck)
        self.assertEqual(result, {'root': 'recheck_failed:ValueError'})

    def test_failure_blocks_parent_not_peer(self):
        p = plan([Thread('root', True, 'r'), Thread('fork', True, 'f', references=('root',)), Thread('peer', True, 'p')])
        calls = []
        def delete(tid):
            calls.append(tid)
            if tid == 'fork':
                raise TimeoutError()
        result = execute_plan(p, delete, lambda _: True)
        self.assertEqual(calls, ['fork', 'peer'])
        self.assertEqual(result['root'], 'blocked_by_failed_reference')

    def test_recheck_prevents_delete(self):
        p = plan([Thread('root', True, 'r')])
        result = execute_plan(p, lambda _: self.fail('must not delete'), lambda _: False)
        self.assertEqual(result['root'], 'changed_since_plan')


if __name__ == '__main__':
    unittest.main()
