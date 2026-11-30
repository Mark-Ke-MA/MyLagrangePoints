"""GUI content contract: speech, visible presentations, and date isolation."""
import unittest
from test_memory_adapter import row, voice_rows, NS
from mqelite.codex.laptop import transcript_events


def promotion(stamp='2026-10-20T12:00:03+00:00'):
    return row('bem_item_promoted', stamp, id='display', turn_id='turn1',
               item_id='visible', presentation={'type': 'inline_markdown'})


def visible():
    return {'type': 'response_item', 'payload': {
        'type': 'message', 'id': 'visible', 'role': 'assistant',
        'content': [{'type': 'output_text', 'text': '::codex-realtime-inline{}\nVisible explanation'}]}}


class VoiceContentTests(unittest.TestCase):
    def read(self, rows, start='2026-10-20T00:00:00+00:00', end='2026-10-21T00:00:00+00:00', **kw):
        return transcript_events(rows, namespace='n', start=NS(start), end=NS(end), **kw)

    def test_auxiliary_does_not_require_speech_fields_or_extend_lifecycle(self):
        diagnostics = {}
        rows = voice_rows() + [{'type': 'realtime_item', 'payload': {'type': 'ui_future_event'}}]
        self.assertEqual(len(self.read(rows, diagnostics=diagnostics)), 3)
        self.assertEqual(diagnostics, {'ui_future_event': 1})

    def test_presented_text_is_resolved_once_not_backend_coordination(self):
        rows = voice_rows() + [promotion(), promotion('2026-10-20T12:00:04+00:00'), visible()]
        events = self.read(rows)
        self.assertEqual(len(events), 4)
        self.assertEqual([e.content for e in events if e.message_type == 'text'], ['Visible explanation'])

    def test_missing_or_conflicting_presented_content_is_real_gap(self):
        with self.assertRaisesRegex(Exception, 'presented message missing'):
            self.read(voice_rows() + [promotion()])
        changed = visible()
        changed['payload']['content'][0]['text'] = 'Different'
        with self.assertRaisesRegex(Exception, 'conflicting'):
            self.read(voice_rows() + [promotion(), visible(), changed])

    def test_old_bad_speech_and_missing_presentation_do_not_block_next_day(self):
        old = voice_rows()
        old[1]['payload']['role'] = 'invalid'
        old += [promotion()]
        self.assertEqual(self.read(old, '2026-10-21T00:00:00+00:00', '2026-10-22T00:00:00+00:00'), ())
        today = [row('realtime_session_started', '2026-10-21T12:00:00+00:00', realtime_session_id='today'),
                 row('transcript_segment', '2026-10-21T12:00:01+00:00', realtime_session_id='today', id='t', role='user', text='Today'),
                 row('realtime_session_closed', '2026-10-21T12:00:02+00:00', realtime_session_id='today', outcome='ended')]
        self.assertEqual([e.content for e in self.read(old + today, '2026-10-21T00:00:00+00:00', '2026-10-22T00:00:00+00:00')], ['Today'])

    def test_cross_day_session_retains_boundaries_but_filters_content(self):
        rows = [row('realtime_session_started', '2026-10-20T23:59:00+00:00'),
                row('transcript_segment', '2026-10-20T23:59:30+00:00', id='a', role='user', text='Before'),
                row('transcript_segment', '2026-10-21T00:00:30+00:00', id='b', role='assistant', text='After'),
                row('realtime_session_closed', '2026-10-21T00:01:00+00:00', outcome='ended')]
        self.assertEqual([e.content for e in self.read(rows)], ['Before'])
        self.assertEqual([e.content for e in self.read(rows, '2026-10-21T00:00:00+00:00', '2026-10-22T00:00:00+00:00')], ['After'])
        with self.assertRaisesRegex(Exception, 'not normally closed'):
            self.read(rows[:-1])

    def test_conflicting_transcript_still_blocks_relevant_day(self):
        rows = voice_rows() + [row('transcript_segment', '2026-10-20T12:00:01+00:00', id='s1', role='user', text='Conflict')]
        with self.assertRaisesRegex(Exception, 'conflicting'):
            self.read(rows)


if __name__ == '__main__':
    unittest.main()
