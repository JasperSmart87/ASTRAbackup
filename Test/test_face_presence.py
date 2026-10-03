import unittest
from unittest.mock import patch
import face_presence


class PresenceTests(unittest.TestCase):
    def setUp(self):
        face_presence._last_poll=0
        face_presence._last_names=None
        face_presence._linked_name=None
        face_presence._matched_at=0

    def test_blank_frame_clears_current_identity(self):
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

    def test_app_does_not_attribute_typed_chat_during_detector_gap(self):
        import ast
        from pathlib import Path
        tree=ast.parse((Path(__file__).parents[1]/'app.py').read_text(encoding='utf-8'))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='resolve_speaker')
        face_presence.link({'names':['Jasper'],'at':100})
        scope={'last_face_seen':face_presence.link({'names':[],'at':103})}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'app speaker resolver','exec'),scope)
        with patch('face_presence.time.time',return_value=104):
            name,how=scope['resolve_speaker']('')
        self.assertIsNone(name)
        self.assertEqual(how,'could not tell')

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
