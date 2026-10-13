import unittest
from unittest.mock import patch
import face_presence


class PresenceTests(unittest.TestCase):
    def setUp(self):
        face_presence._last_poll=0
        face_presence._last_names=None
        face_presence._linked_name=None
        face_presence._matched_at=0

    def test_blank_frame_holds_the_last_single_match_within_the_gap(self):
        # ASTRA_SPEAKER_BLANK_HOLD (2026-10-08, default on): a working-camera frame with no face keeps the last
        # single named match for GAP_SECONDS after it was seen, and says so; past the gap it clears.
        with patch.dict('os.environ',{'ASTRA_SPEAKER_BLANK_HOLD':'1'}):
            face_presence.link({'names':['Jasper'],'at':100})
            gap=face_presence.link({'names':[],'at':103})
            self.assertEqual(gap['speaker_how'],'assumed, by sight (last seen 3s ago, not in frame now)')
            self.assertEqual(face_presence.speaker_from_presence(gap,104),
                             ('Jasper','assumed, by sight (last seen 4s ago, not in frame now)'))
            gap=face_presence.link({'names':[],'at':120})
            self.assertEqual(face_presence.speaker_from_presence(gap,120)[0],'Jasper')
            expired=face_presence.link({'names':[],'at':131})
            self.assertIsNone(face_presence.speaker_from_presence(expired,131)[0])
            self.assertEqual(expired['speaker_how'],'could not tell')

    def test_unfamiliar_face_or_camera_failure_ends_the_blank_frame_hold(self):
        with patch.dict('os.environ',{'ASTRA_SPEAKER_BLANK_HOLD':'1'}):
            for breaker,camera_ok in (({'names':['someone unfamiliar'],'at':101},True),
                                      ({'names':['Jasper','Rowan'],'at':101},True),
                                      ({'names':[],'at':101},False)):
                face_presence.link({'names':['Jasper'],'at':100})
                face_presence.link(breaker,camera_ok=camera_ok)
                gap=face_presence.link({'names':[],'at':102})
                self.assertIsNone(face_presence.speaker_from_presence(gap,102)[0])
                self.assertEqual(gap['speaker_how'],'could not tell')

    def test_blank_frame_clears_current_identity_with_the_hold_off(self):
        with patch.dict('os.environ',{'ASTRA_SPEAKER_BLANK_HOLD':'0'}):
            face_presence.link({'names':['Jasper'],'at':100})
            gap=face_presence.link({'names':[],'at':103})
            self.assertIsNone(face_presence.speaker_from_presence(gap,104)[0])
            self.assertEqual(gap['speaker_how'],'could not tell')
            gap=face_presence.link({'names':[],'at':120})
            self.assertIsNone(face_presence.speaker_from_presence(gap,120)[0])
            expired=face_presence.link({'names':[],'at':131})
            self.assertIsNone(face_presence.speaker_from_presence(expired,131)[0])

    def test_unfamiliar_or_multiple_faces_clear_link_immediately(self):
        for names in [['someone unfamiliar'],['Jasper','someone unfamiliar'],['Jasper','Rowan']]:
            face_presence.link({'names':['Jasper'],'at':100})
            current=face_presence.link({'names':names,'at':101})
            self.assertIsNone(face_presence.speaker_from_presence(current,101)[0])

    def test_different_known_face_switches_identity(self):
        face_presence.link({'names':['Jasper'],'at':100})
        current=face_presence.link({'names':['Rowan'],'at':102})
        self.assertEqual(face_presence.speaker_from_presence(current,102)[0],'Rowan')

    def test_camera_failure_and_stale_poll_cannot_reuse_identity(self):
        current=face_presence.link({'names':['Jasper'],'at':100})
        self.assertIsNone(face_presence.speaker_from_presence(current,109)[0])
        failed=face_presence.link({'names':[],'at':101},camera_ok=False)
        self.assertIsNone(face_presence.speaker_from_presence(failed,101)[0])

    def _typed_chat_during_detector_gap(self, hold):
        import ast
        from pathlib import Path
        tree=ast.parse((Path(__file__).parents[1]/'app.py').read_text(encoding='utf-8'))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='resolve_speaker')
        with patch.dict('os.environ',{'ASTRA_SPEAKER_BLANK_HOLD':hold}):
            face_presence.link({'names':['Jasper'],'at':100})
            scope={'last_face_seen':face_presence.link({'names':[],'at':103})}
            exec(compile(ast.Module(body=[node],type_ignores=[]),'app speaker resolver','exec'),scope)
            with patch('face_presence.time.time',return_value=104):
                return scope['resolve_speaker']('')

    def test_app_attributes_typed_chat_during_detector_gap_as_held_sight(self):
        # ASTRA_SPEAKER_BLANK_HOLD on: the blank poll 3 s after his match keeps him, worded as not in frame now.
        self.assertEqual(self._typed_chat_during_detector_gap('1'),
                         ('Jasper','assumed, by sight (last seen 4s ago, not in frame now)'))

    def test_app_does_not_attribute_typed_chat_during_detector_gap_with_the_hold_off(self):
        self.assertEqual(self._typed_chat_during_detector_gap('0'),(None,'could not tell'))

    def test_fresh_match_and_absence_clear_the_old_identity(self):
        with patch('astra_faces.identify',return_value=[('Jasper',True)]):
            result=face_presence.poll(object(),now=100)
        self.assertEqual(result['names'],['Jasper'])
        with patch('astra_faces.identify',return_value=[]):
            self.assertEqual(face_presence.poll(object(),now=103)['names'],[])

    def test_poll_is_throttled(self):
        with patch('astra_faces.identify',return_value=[]) as identify:
            face_presence.poll(object(),now=100)
            self.assertIsNone(face_presence.poll(object(),now=101))
            self.assertEqual(identify.call_count,1)

    def test_failed_camera_clears_identity(self):
        self.assertEqual(face_presence.poll(None,now=100)['names'],[])
