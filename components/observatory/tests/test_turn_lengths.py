import builtins
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).parents[1]))
import turn_lengths as m


def row(role, text='正文', day='2026-10-01', hour=12, ordinal=0, precision='second'):
    return (day, ordinal, role, f'{day}T{hour:02}:00:00Z', precision, 'text', m.char_count(text))


class TurnTests(unittest.TestCase):
    def test_consecutive_blocks_and_trailing_cutoff(self):
        result = m.reconstruct([row('assistant'), row('user', '你 好'), row('user', '？'),
                                row('assistant', '用户\n好。'), row('assistant', '嗯'),
                                row('user'), row('assistant')])
        self.assertEqual(len(result['points']), 1)
        point = result['points'][0]
        self.assertEqual((point['user_chars'], point['assistant_chars'], point['total_chars']), (3, 5, 8))
        self.assertEqual((point['user_messages'], point['assistant_messages']), (2, 2))
        self.assertEqual(result['quality']['cutoff_messages'], 3)
        self.assertEqual(m.char_count('字\t\n \u3000!🙂'), 3)

    def test_gaps_and_bad_timestamps_never_bridge(self):
        result = m.reconstruct([row('user'), row('assistant', day='2026-10-03'),
                               row('user', day='2026-10-03'),
                               row('assistant', day='2026-10-03', precision='day'),
                               row('user', day='2026-10-03'), row('assistant', day='2026-10-03'),
                               row('user', day='2026-10-03')])
        self.assertEqual(len(result['points']), 1)
        self.assertEqual(result['quality']['gaps'], 1)
        self.assertEqual(result['quality']['invalid_messages'], 1)
        self.assertEqual(result['quality']['cutoff_messages'], 5)

    def test_known_empty_day_and_cross_midnight(self):
        result = m.reconstruct([row('user', hour=23),
                               ('2026-10-02', None, None, None, None, None, 0),
                               row('assistant', day='2026-10-03'), row('user', day='2026-10-03')])
        self.assertEqual(len(result['points']), 1)
        self.assertEqual(result['quality']['gaps'], 0)
        self.assertEqual(result['quality']['known_empty_days'], 1)
        self.assertEqual(result['points'][0]['memory_date'], '2026-10-01')

    def test_missing_naive_interrupted_and_backwards(self):
        for timestamp in (None, 'bad', '2026-10-01T12:00:00'):
            self.assertIsNone(m.instant(timestamp, 'second'))
        broken = list(row('assistant'))
        broken[5] = 'text_untimed_interrupted'
        result = m.reconstruct([row('user'), tuple(broken), row('assistant'),
                               row('user', hour=14), row('assistant', hour=13), row('user')])
        self.assertEqual(result['points'], [])
        self.assertEqual(result['quality']['cutoff_messages'], 6)

    def test_wal_copy_source_readonly_and_no_content_export(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source'
            source.mkdir()
            index = source / 'recall.sqlite3'
            with closing(sqlite3.connect(index)) as writer:
                writer.execute('PRAGMA journal_mode=WAL')
                writer.execute('PRAGMA wal_autocheckpoint=0')
                writer.executescript('''CREATE TABLE documents(id INTEGER PRIMARY KEY,persona_id TEXT,memory_date TEXT);
                    CREATE TABLE excerpts(document_id INTEGER, ordinal INTEGER, role TEXT,
                    timestamp TEXT,time_precision TEXT,message_type TEXT,content TEXT);''')
                writer.execute("INSERT INTO documents VALUES(1,'system','2026-10-01')")
                writer.execute("INSERT INTO documents VALUES(2,'system','2026-10-02')")
                for i, role in enumerate(('user', 'assistant', 'user')):
                    writer.execute('INSERT INTO excerpts VALUES(?,?,?,?,?,?,?)',
                                   (1, i, role, '2026-10-01T12:00:00Z', 'second', 'text', 'PRIVATE_CANARY'))
                writer.commit()
                before = {p.name: p.read_bytes() for p in source.iterdir()}
                real_open = builtins.open
                real_connect = sqlite3.connect
                opens = []

                def guarded_open(file, mode='r', *args, **kwargs):
                    if Path(file).parent == source:
                        self.assertEqual(mode, 'rb')
                        opens.append(Path(file).name)
                    return real_open(file, mode, *args, **kwargs)

                def guarded_connect(database, *args, **kwargs):
                    self.assertNotIn(str(source), str(database))
                    return real_connect(database, *args, **kwargs)

                # Path.open uses io.open, so guard that entry point as well.
                with patch('io.open', guarded_open), patch.object(m.sqlite3, 'connect', guarded_connect):
                    rows, copied = m.numeric_records(index, root / 'scratch', 'system', '2026-10-03')
                self.assertEqual(set(opens), {'recall.sqlite3', 'recall.sqlite3-wal'})
                self.assertEqual(before, {p.name: p.read_bytes() for p in source.iterdir()})
                self.assertGreater(copied, 0)
                self.assertEqual(len(rows), 4)  # Includes uncheckpointed WAL and explicit empty day.
                self.assertNotIn('PRIVATE_CANARY', str(rows))
                self.assertEqual(m.reconstruct(rows)['points'][0]['total_chars'], 28)
                result = m.measure('system', index, root / 'cache', '2026-10-03')
                self.assertEqual(result['daily_user_counts'], [('2026-10-01', 2), ('2026-10-02', 0)])
                self.assertFalse(result['cache_hit'])
                with patch.object(m, 'numeric_records') as scan:
                    hit = m.measure('system', index, root / 'cache', '2026-10-03')
                scan.assert_not_called()
                self.assertTrue(hit['cache_hit'])
                self.assertEqual(hit['copied_bytes'], 0)
                self.assertNotIn('PRIVATE_CANARY', str(hit))
                changed_day = m.measure('system', index, root / 'cache', '2026-10-02')
                self.assertFalse(changed_day['cache_hit'])
                self.assertEqual(changed_day['source_days'], 1)
                self.assertEqual(before, {p.name: p.read_bytes() for p in source.iterdir()})

    def test_source_mutation_rejects_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'recall.sqlite3'
            source.write_bytes(b'not a database')
            initial = m.signature(source)
            with patch.object(m, 'signature', side_effect=[initial, [None, None]]):
                with self.assertRaisesRegex(RuntimeError, 'source_changed_during_copy'):
                    m.numeric_records(source, root / 'scratch', 'system', '2026-10-03')


if __name__ == '__main__':
    unittest.main()
