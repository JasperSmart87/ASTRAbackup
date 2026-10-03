"""Person continuity and consent tests against temporary records, never live biographies."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from flask import Flask
import numpy as np
from PIL import Image

import people
import person_memory as memory
import voices
import astra_faces
from people_api import blueprint


class PersonMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for target, value in (("people.STATE_PATH", str(root/'people.json')),
                              ("people.BASE", str(root)),
                              ("person_memory.MEDIA_ROOT", root/'media'),
                              ("voices.STATE_PATH", str(root/'voices.json'))):
            p = patch(target, value); p.start(); self.addCleanup(p.stop)
        self.person = memory.introduce('Alex', 'Alex Example')
        self.identity = self.person['person_id']
        self.app = Flask(__name__, template_folder=str(Path(__file__).parents[1]/'templates'))
        self.app.register_blueprint(blueprint)
        self.client = self.app.test_client()

    def test_id_survives_reload_and_encounter(self):
        memory.encounter(self.identity, 'We discussed painting.', 'introduced themselves')
        self.assertEqual(memory.profile('Alex')['person_id'], self.identity)
        self.assertEqual(memory.profile(self.identity)['encounters'][0]['summary'], 'We discussed painting.')

    def test_corrupt_people_file_cannot_be_replaced_by_a_new_profile(self):
        target = Path(people.STATE_PATH)
        original = target.read_bytes()
        target.write_text('{broken', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'unreadable'):
            memory.introduce('Morgan')
        self.assertEqual(target.read_text(), '{broken')
        target.write_bytes(original)
        self.assertEqual(memory.profile(self.identity)['canonical_name'], 'Alex')

    def test_unlink_keeps_people_separate_and_retains_both_histories(self):
        alias = memory.introduce('AlexOnline')
        self.assertTrue(people.link('AlexOnline', 'Alex'))
        memory.unlink(self.identity, 'AlexOnline')
        self.assertEqual(people.resolve('AlexOnline'), 'AlexOnline')
        self.assertEqual(memory.profile('AlexOnline')['person_id'], alias['person_id'])
        self.assertNotIn('AlexOnline', memory.profile('Alex').get('aliases', []))

    def test_profile_delete_removes_its_media_centroid_and_link_only(self):
        other = memory.introduce('Morgan')
        memory.introduce('AlexOnline')
        people.link('AlexOnline', 'Alex')
        data = people._load()
        paths = []
        for name in ('Alex', 'Morgan'):
            sample = memory._save_sample(data[name], 'voice', b'isolated reference', '.wav')
            paths.append(memory.MEDIA_ROOT/sample['path'])
        memory._commit(data)
        voices._save({'Alex': {'centroid': [1]}, 'Morgan': {'centroid': [2]}})
        with self.assertRaises(ValueError):
            memory.delete_profile(self.identity, 'wrong person')
        self.assertTrue(paths[0].exists())
        result = memory.delete_profile(self.identity, self.identity)
        self.assertEqual(result['deleted'], 'Alex')
        self.assertFalse(paths[0].exists())
        self.assertTrue(paths[1].exists())
        self.assertNotIn('AlexOnline', people._load())
        self.assertEqual(voices._load(), {'Morgan': {'centroid': [2]}})
        self.assertEqual(memory.profile(other['person_id'])['canonical_name'], 'Morgan')
        with self.assertRaises(ValueError):
            memory.profile(self.identity)

    def test_delete_stops_before_changes_when_voice_store_is_corrupt(self):
        Path(voices.STATE_PATH).write_text('{broken', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Voice state is unreadable'):
            memory.delete_profile(self.identity, self.identity)
        self.assertEqual(memory.profile(self.identity)['canonical_name'], 'Alex')
        self.assertEqual(Path(voices.STATE_PATH).read_text(), '{broken')

    def test_name_collision_does_not_merge(self):
        with self.assertRaises(ValueError): memory.introduce('alex')
        self.assertEqual(len(memory.list_profiles()), 1)

    def test_no_biometrics_without_permission(self):
        with self.assertRaises(ValueError): memory.enroll_face(self.identity, b'fake')
        with self.assertRaises(ValueError): memory.enroll_voice(self.identity, b'fake')
        self.assertFalse(memory.permitted(self.identity, 'voice'))

    def test_correction_changes_recalled_fact_keeps_provenance(self):
        memory.remember(self.identity, 'Likes loud music.', 'like')
        memory.correct_fact(self.identity, 0, 'Prefers quiet music.')
        biography = people.biography('Alex', about='like')
        self.assertIn('Prefers quiet music.', biography)
        self.assertNotIn('Likes loud music.', biography)
        facts = memory.profile(self.identity)['facts']
        self.assertEqual(len(facts), 2)
        self.assertTrue(facts[0]['superseded_at'])

    def test_face_enrollment_saves_jpeg_and_revocation_removes_it(self):
        memory.consent(self.identity, 'face', True)
        stream = io.BytesIO(); Image.new('RGB', (64,64), 'white').save(stream, format='PNG')
        backend = type('Backend', (), {'face_locations': lambda s,r: [1],
                    'face_encodings': lambda s,r,b: [np.ones(128)]})()
        with patch.object(astra_faces, '_lib', return_value=backend):
            sample = memory.enroll_face(self.identity, stream.getvalue())
        path = memory.MEDIA_ROOT/sample['path']
        self.assertTrue(path.exists())
        with Image.open(path) as saved:
            self.assertEqual(saved.format, 'JPEG')
        memory.consent(self.identity, 'face', False)
        self.assertFalse(path.exists()); self.assertEqual(memory.face_references(), [])

    def test_multiface_photo_rejected(self):
        memory.consent(self.identity, 'face', True)
        stream=io.BytesIO(); Image.new('RGB',(64,64)).save(stream,format='JPEG')
        backend=type('Backend', (), {'face_locations':lambda s,r:[1,2]})()
        with patch.object(astra_faces,'_lib',return_value=backend), self.assertRaises(ValueError):
            memory.enroll_face(self.identity,stream.getvalue())

    def test_voice_reference_and_centroid_revoked_together(self):
        memory.consent(self.identity,'voice',True)
        sample=io.BytesIO()
        with wave.open(sample,'wb') as wav:
            wav.setparams((1,2,16000,0,'NONE','not compressed'))
            audio=(np.sin(np.arange(48000)*0.04)*3000).astype('<i2')
            wav.writeframes(audio.tobytes())
        vector=np.ones(256,dtype=np.float32)/16
        with patch.object(voices,'embed',return_value=vector):
            stored=memory.enroll_voice(self.identity,sample.getvalue())
        path=memory.MEDIA_ROOT/stored['path']
        self.assertTrue(path.exists()); self.assertIn('Alex',voices.known_voices())
        memory.consent(self.identity,'voice',False)
        self.assertFalse(path.exists()); self.assertNotIn('Alex',voices.known_voices())

    def test_visible_person_does_not_label_unknown_voice(self):
        with patch.object(voices,'wav_from_file',return_value=np.ones(40000)), \
             patch.object(voices,'embed',return_value=np.ones(256)), \
             patch.object(voices,'identify',return_value=(None,0.3)), \
             patch.object(voices,'enroll') as enroll:
            self.assertIsNone(voices.who_spoke('sample.wav','Alex')[0])
            enroll.assert_not_called()

    def test_local_ui_and_same_origin_boundary(self):
        self.assertEqual(self.client.get('/people').status_code,200)
        self.assertEqual(self.client.get('/api/people').status_code,200)
        self.assertEqual(self.client.post('/api/people',json={'name':'Other'},
                          headers={'Origin':'https://unrelated.example'}).status_code,403)
        self.assertEqual(self.client.get('/api/people',environ_base={'REMOTE_ADDR':'10.1.1.2'}).status_code,403)

    def test_api_consent_requires_boolean(self):
        response=self.client.post('/api/people/'+self.identity+'/consent',
                                  json={'modality':'voice','allowed':'yes'})
        self.assertEqual(response.status_code,400)

    def test_bad_uploads_return_actionable_errors(self):
        for modality in ('face', 'voice'):
            memory.consent(self.identity, modality, True)
            response = self.client.post('/api/people/'+self.identity+'/'+modality,
                data={'file': (io.BytesIO(b'not valid media'), 'bad.bin')})
            self.assertEqual(response.status_code, 400)
            self.assertIn('error', response.get_json())

    def test_json_array_is_rejected(self):
        self.assertEqual(self.client.post('/api/people', json=[]).status_code, 400)

    def test_voice_write_failure_is_reported(self):
        with patch.object(voices.os, 'replace', side_effect=OSError('disk unavailable')):
            with self.assertRaises(OSError):
                voices.enroll('Alex', np.ones(256, dtype=np.float32)/16)

    def test_followup_uses_corrected_preference(self):
        memory.remember(self.identity, 'loud music', 'like')
        memory.correct_fact(self.identity, 0, 'quiet music')
        self.assertIn('quiet music', memory.next_question(self.identity))
        self.assertNotIn('loud music', memory.next_question(self.identity))

    def test_migration_preserves_creator_and_does_not_invent_consent(self):
        data=people._load();data['Jasper']={'name':'Jasper','facts':[{'text':'Creator'}],
                  'face_reference':{'consent':'explicit user confirmation'}}
        memory._commit(data);memory.migrate()
        self.assertTrue(memory.permitted('Jasper','face'))
        self.assertFalse(memory.permitted('Alex','face'))
        self.assertEqual(memory.profile('Jasper')['facts'][0]['text'],'Creator')


if __name__=='__main__': unittest.main()
