import json
from pathlib import Path
import tempfile
import unittest
from compression import zstd
from unittest.mock import patch
from cleanup.scan import scan
from cleanup.model import build_plan, observe_archives
from dataclasses import replace


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        (self.home / 'sessions').mkdir()
        (self.home / 'archived_sessions').mkdir()

    def write(self, name, payload, archived=False):
        path = self.home / ('archived_sessions' if archived else 'sessions') / (name + '.jsonl')
        path.write_text(json.dumps({'type': 'session_meta', 'payload': payload}) + '\nNOT JSON CHAT BODY\n')
        return path

    def compress(self, path, keep_plain=False):
        target = path.with_suffix('.jsonl.zst')
        target.write_bytes(zstd.compress(path.read_bytes()))
        if not keep_plain:
            path.unlink()
        return target

    def test_metadata_only_and_both_reference_fields(self):
        self.write('fork', dict(id='f', source='vscode', forked_from_id='p',
            history_base={'thread_id': 'base'}, timestamp='2026-09-07T00:00:00Z'), True)
        t = scan(self.home)['f']
        self.assertEqual(t.references, ('base', 'p'))
        self.assertTrue(t.archived)
        self.assertIsNotNone(t.created_at)

    def test_hidden_agent(self):
        self.write('child', dict(id='c', source={'subagent': {'thread_spawn': {'parent_thread_id': 'p'}}}, parent_thread_id='p'))
        t = scan(self.home)['c']
        self.assertTrue(t.internal)
        self.assertEqual(t.parent, 'p')

    def test_other_agent_with_top_level_parent(self):
        self.write('child', dict(id='c', source={'subagent': {'other': 'synthetic'}}, parent_thread_id='p'))
        t = scan(self.home)['c']
        self.assertTrue(t.internal)
        self.assertEqual(t.parent, 'p')

    def test_unknown_format(self):
        self.write('bad', dict(id='x', source='unrecognized'))
        with self.assertRaises(ValueError):
            scan(self.home)

    def test_compressed_not_silently_omitted(self):
        (self.home / 'sessions/a.jsonl.zst').write_bytes(b'compressed')
        with self.assertRaisesRegex(ValueError, 'compressed'):
            scan(self.home)

    def test_compressed_metadata_matches_plain_and_preserves_file(self):
        path = self.write('fork', dict(id='f', source='appServer', forked_from_id='p',
            history_base={'thread_id': 'base'}, timestamp='2026-09-07T00:00:00Z'), True)
        plain = scan(self.home)['f']
        compressed = self.compress(path)
        before = compressed.read_bytes(), compressed.stat()
        thread = scan(self.home)['f']
        self.assertEqual((thread.id, thread.internal, thread.parent, thread.references,
                          thread.archived, thread.created_at),
                         (plain.id, plain.internal, plain.parent, plain.references,
                          plain.archived, plain.created_at))
        self.assertEqual(thread.paths, (str(compressed),))
        self.assertEqual(before[0], compressed.read_bytes())
        self.assertEqual(before[1].st_mtime_ns, compressed.stat().st_mtime_ns)

    def test_compressed_main_protects_references_and_internal_child(self):
        self.compress(self.write('main', dict(id='main', source='appServer',
            forked_from_id='base'), True))
        self.compress(self.write('child', dict(id='child',
            source={'subagent': {'other': 'test'}}, parent_thread_id='main'), True))
        for tid in ('base', 'peer'):
            self.compress(self.write(tid, dict(id=tid, source='appServer'), True))
        threads = {tid: replace(t, idle=True) for tid, t in scan(self.home).items()}
        plan = build_plan(threads, observe_archives(threads, {}, 0), 300000,
                          {'main': ['current_main']})
        self.assertEqual(plan.order, ['peer'])
        self.assertIn('retained_reference', plan.reasons['base'])

    def test_compressed_and_plain_duplicate_paths_are_both_kept(self):
        plain = self.write('one', dict(id='x', source='appServer'), True)
        compressed = self.compress(plain, keep_plain=True)
        self.assertEqual(set(scan(self.home)['x'].paths), {str(plain), str(compressed)})

    def test_compressed_active_copy_prevents_archived_classification(self):
        self.compress(self.write('active', dict(id='x', source='appServer')))
        self.write('archived', dict(id='x', source='appServer'), True)
        self.assertFalse(scan(self.home)['x'].archived)

    def test_compressed_conflicting_ancestry_still_rejected(self):
        self.write('plain', dict(id='x', source={'subagent': {'other': 'test'}},
                                parent_thread_id='a'))
        self.compress(self.write('compressed', dict(id='x',
            source={'subagent': {'other': 'test'}}, parent_thread_id='b')))
        with self.assertRaisesRegex(ValueError, 'conflicting ancestry'):
            scan(self.home)

    def test_compressed_oversized_metadata_is_bounded(self):
        target = self.home / 'sessions/oversized.jsonl.zst'
        target.write_bytes(zstd.compress(b' ' * (2 * 1024 * 1024 + 1)))
        with self.assertRaisesRegex(ValueError, 'oversized'):
            scan(self.home)

    def test_compressed_incomplete_header_is_rejected(self):
        target = self.home / 'sessions/truncated.jsonl.zst'
        target.write_bytes(zstd.compress(b'{"type":"session_meta"}')[:6])
        with self.assertRaisesRegex(ValueError, 'invalid compressed'):
            scan(self.home)

    def test_concatenated_zstd_frames(self):
        plain = self.write('one', dict(id='x', source='appServer'), True)
        raw = plain.read_bytes()
        target = plain.with_suffix('.jsonl.zst')
        target.write_bytes(zstd.compress(raw[:12]) + zstd.compress(raw[12:]))
        plain.unlink()
        self.assertEqual(scan(self.home)['x'].paths, (str(target),))

    def test_compressed_symlink_is_not_read(self):
        plain = self.write('plain', dict(id='p', source='appServer'))
        (self.home / 'sessions/link.jsonl.zst').symlink_to(plain)
        with self.assertRaisesRegex(ValueError, 'outside session'):
            scan(self.home)

    def test_compressed_metadata_changed_during_read_is_rejected(self):
        path = self.compress(self.write('one', dict(id='x', source='appServer')))
        from cleanup.scan import metadata_line
        def changed(target):
            line = metadata_line(target)
            with target.open('ab') as stream:
                stream.write(b'changed')
            return line
        with patch('cleanup.scan.metadata_line', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'changed during'):
                scan(self.home)

    def test_duplicate_identity(self):
        self.write('one', dict(id='x', source='vscode', history_base={'thread_id':'p'}), True)
        self.write('two', dict(id='x', source='vscode', history_base={'thread_id':'q'}), True)
        for tid in ('p', 'q', 'peer'):
            self.write(tid, dict(id=tid, source='vscode'), True)
        threads = {tid: replace(t, idle=True) for tid, t in scan(self.home).items()}
        self.assertEqual(len(threads['x'].paths), 2)
        plan = build_plan(threads, observe_archives(threads, {}, 0), 300000, {})
        self.assertEqual(set(plan.order), {'x', 'p', 'q', 'peer'})
        self.assertLess(plan.order.index('x'), plan.order.index('p'))
        self.assertLess(plan.order.index('x'), plan.order.index('q'))
        self.assertEqual(plan.reasons['x'], [])
        protected = build_plan(threads, observe_archives(threads, {}, 0), 300000, {'x':['current_main']})
        self.assertEqual(protected.order, ['peer'])
        self.assertIn('retained_reference', protected.reasons['p'])
        self.assertIn('retained_reference', protected.reasons['q'])

    def test_duplicate_with_active_copy_stays_unarchived(self):
        self.write('one', dict(id='x', source='vscode'))
        self.write('two', dict(id='x', source='vscode'), True)
        threads = scan(self.home)
        self.assertFalse(threads['x'].archived)
        self.assertEqual(observe_archives(threads, {}, 0), {})

    def test_duplicate_conflicting_parent(self):
        for name, parent in (('one', 'p'), ('two', 'q')):
            self.write(name, dict(id='x', source={'subagent':{'other':'synthetic'}}, parent_thread_id=parent))
        with self.assertRaisesRegex(ValueError, 'conflicting ancestry'):
            scan(self.home)

    def test_archive_directory_not_created_yet(self):
        (self.home / 'archived_sessions').rmdir()
        self.write('one', dict(id='x', source='vscode'))
        self.assertFalse(scan(self.home)['x'].archived)
        self.assertFalse((self.home / 'archived_sessions').exists())


if __name__ == '__main__':
    unittest.main()
