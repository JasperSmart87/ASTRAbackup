"""Real agent storage/API behavior using scratch records, never live biographies or optics."""
import concurrent.futures
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
import dialogue_context
import people
import person_memory as memory
from people_api import blueprint


class AgentRepresentationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / 'people.json'
        self.patcher = patch.object(people, 'STATE_PATH', str(self.path))
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.scope = dialogue_context.use({'kind': 'local'})
        self.scope.__enter__()
        self.addCleanup(self.scope.__exit__, None, None, None)
        self.app = Flask(__name__)
        self.app.register_blueprint(blueprint)
        self.app.testing = True
        self.client = self.app.test_client()

    def seed(self, data):
        self.path.write_text(json.dumps(data), encoding='utf-8')

    def agent(self, name='Sol', phrases=None):
        record = memory.introduce_agent(name)
        if phrases is not None:
            memory.set_agent_representation(record['person_id'], phrases)
        return record

    def test_registration_creates_stable_agent_without_physical_evidence(self):
        first = self.agent()
        second = memory.introduce_agent('sOL')
        self.assertEqual(first['person_id'], second['person_id'])
        entry = people._load()['Sol']
        self.assertEqual(entry['kind'], 'agent')
        for key in ('token', 'sightings', 'last_seen', 'first_met', 'biometric_consent', 'face_reference', 'voice_samples'):
            self.assertNotIn(key, entry)
        self.assertEqual(first['representation']['observation']['status'], 'unregistered')

    def test_existing_agent_metadata_and_unrelated_records_survive(self):
        before = {'Sol': {'kind': 'agent', 'person_id': 'old-id', 'facts': [{'text': 'retained'}]},
                  'Other': {'kind': 'person', 'unfamiliar_data': [1, 2]}}
        self.seed(before)
        self.assertEqual(memory.introduce_agent('Sol')['person_id'], 'old-id')
        self.assertEqual(people._load(), before)

    def test_other_kinds_cannot_be_reclassified(self):
        for kind in ('person', 'system', 'self', 'discord'):
            with self.subTest(kind=kind):
                self.seed({'Sol': {'kind': kind, 'evidence': [1]}})
                original = self.path.read_bytes()
                with self.assertRaises(ValueError):
                    self.agent('sOL')
                self.assertEqual(self.path.read_bytes(), original)

    def test_identity_alias_is_canonical_and_collision_checked(self):
        sol = memory.introduce_agent('Sol', ['Solar'])
        self.assertEqual(memory.agent_representation('sOLAR')['person_id'], sol['person_id'])
        self.agent('Claude')
        with self.assertRaises(ValueError):
            memory.introduce_agent('Claude', ['SOLAR'])
        self.assertEqual(len(memory.list_agents()), 2)

    def test_legacy_link_uses_primary_and_does_not_merge_records(self):
        self.seed({'Sol': {'kind': 'agent', 'person_id': 'one', 'aliases': ['Solar']},
                   'Solar': {'kind': 'agent', 'same_as': 'Sol', 'private_note': 'keep'}})
        people.set_token('solar', ['silver fox statue'])
        self.assertEqual(people.token_phrases(), {'silver fox statue': 'Sol'})
        self.assertEqual(people._load()['Solar']['private_note'], 'keep')
        self.assertNotIn('token', people._load()['Solar'])

    def test_ambiguous_identity_refuses_registration_and_representation(self):
        self.seed({'Sol': {'kind': 'agent'}, 'SOL': {'kind': 'agent'}})
        original = self.path.read_bytes()
        with self.assertRaises(ValueError): self.agent('Sol')
        with self.assertRaises(ValueError): people.set_token('sol', ['red fox statue'])
        self.assertEqual(self.path.read_bytes(), original)

    def test_register_names_and_phrases_are_bounded_plain_strings(self):
        for name in (True, '', 'x' * 61, 'bad\nname'):
            with self.subTest(name=name), self.assertRaises(ValueError): self.agent(name)
        self.agent()
        for phrases in ([True], ['fox'], ['x' * 61], ['red\nfox'], ['!!!!'], ['red fox'] * 9, {}):
            with self.subTest(phrases=phrases), self.assertRaises(ValueError):
                people.set_token('Sol', phrases)

    def test_phrase_normalization_deduplicates_without_invented_sightings(self):
        self.agent()
        people.set_token('Sol', [' Silver  Fox Statue ', 'silver fox statue'])
        context = people.token_context('sol')
        self.assertEqual(context['phrases'], ['silver fox statue'])
        self.assertEqual(context['observation']['status'], 'not_observed')
        self.assertEqual(context['observation']['seen'], 0)
        self.assertIsNone(context['observation']['last_at'])

    def test_exact_and_overlapping_object_collision_preserve_previous_bytes(self):
        self.agent('Claude', ['teddy bear'])
        self.agent('Sol')
        for phrase in ('Teddy Bear', 'brown teddy bear', 'teddy'):
            original = self.path.read_bytes()
            with self.subTest(phrase=phrase), self.assertRaises(ValueError):
                people.set_token('Sol', [phrase])
            self.assertEqual(self.path.read_bytes(), original)

    def test_legacy_ambiguous_tokens_are_preserved_but_never_counted(self):
        self.seed({'Sol': {'kind': 'agent', 'token': {'phrase': 'teddy'}},
                   'Claude': {'kind': 'agent', 'token': {'phrases': ['brown teddy']}}})
        original = self.path.read_bytes()
        self.assertEqual(people.token_phrases(), {})
        self.assertEqual(people.notice_tokens('A brown teddy sits on the desk.'), [])
        self.assertEqual(self.path.read_bytes(), original)

    def test_legacy_case_normalization_and_word_boundaries(self):
        self.seed({'Sol': {'kind': 'agent', 'token': {'phrase': 'Teddy'}}})
        self.assertEqual(people.notice_tokens('A teddylike cushion is here.'), [])
        self.assertEqual(people.notice_tokens('A TEDDY is on the desk.'), ['Sol'])

    def test_one_agent_is_counted_once_per_positive_camera_description(self):
        self.agent('Sol', ['silver fox statue', 'fox statue'])
        before = people._load()['Sol'].copy()
        with patch('people.time.time', return_value=100):
            self.assertEqual(people.notice_tokens('The silver fox statue, a fox statue, is on the desk.'), ['Sol'])
        entry = people._load()['Sol']
        self.assertEqual(entry['token']['seen'], 1)
        self.assertEqual(entry['token']['last_at'], 100)
        for key in ('sightings', 'last_seen', 'hours', 'last_spoke', 'biometric_consent'):
            self.assertEqual(entry.get(key), before.get(key))

    def test_absent_uncertain_quoted_and_failed_camera_text_never_counts(self):
        self.agent('Sol', ['silver fox statue'])
        descriptions = ('No silver fox statue is visible.', "There isn't a silver fox statue here.",
                        'The silver fox statue is not visible.', 'The silver fox statue is gone.',
                        'The silver fox statue was removed.', 'Perhaps a silver fox statue is there.',
                        "I don't see the silver fox statue.", "I didn't see a silver fox statue.",
                        'That object resembles a silver fox statue.', 'The silver fox statue is obscured.',
                        'Previously, a silver fox statue was here.', 'A label says "silver fox statue".',
                        'ERROR: silver fox statue camera failure.', 'VISION UNAVAILABLE: silver fox statue')
        original = self.path.read_bytes()
        with patch.dict('os.environ', {'ASTRA_TOKEN_HEDGED_OK': '0'}):
            for text in descriptions:
                with self.subTest(text=text): self.assertEqual(people.notice_tokens(text), [])
        self.assertEqual(self.path.read_bytes(), original)
        # ASTRA_TOKEN_HEDGED_OK on: never a clear sighting; only the two hedges are tentative.
        with patch.dict('os.environ', {'ASTRA_TOKEN_HEDGED_OK': '1'}):
            tentative = [t for t in descriptions if people.notice_tokens(t, detail=True)]
            self.assertEqual(tentative, ['Perhaps a silver fox statue is there.',
                                         'That object resembles a silver fox statue.'])
            self.assertTrue(all(people.notice_tokens(t) == [] for t in descriptions))

    def test_legacy_conflict_cannot_be_reported_as_fresh_symbolic_evidence(self):
        self.seed({'Sol': {'kind': 'agent', 'token': {'phrase': 'teddy', 'last_at': 100, 'seen': 1}},
                   'Claude': {'kind': 'agent', 'token': {'phrase': 'brown teddy'}}})
        self.assertEqual(people.token_context('Sol', now=101)['observation']['status'], 'invalid')
        self.assertEqual(memory.agent_representation('Sol')['observation']['status'], 'invalid')

    def test_agent_id_corruption_refuses_create_without_rewriting(self):
        self.seed({'Sol': {'kind': 'agent', 'person_id': True}})
        original = self.path.read_bytes()
        with self.assertRaises(ValueError): self.agent('Sol')
        self.assertEqual(self.path.read_bytes(), original)

    def test_malformed_agent_identity_aliases_refuse_before_any_commit(self):
        self.seed({'Sol': {'kind': 'agent', 'aliases': True}})
        original = self.path.read_bytes()
        with self.assertRaises(ValueError): self.agent('Sol')
        self.assertEqual(self.path.read_bytes(), original)

    def test_malformed_unrelated_aliases_cannot_be_silently_ignored_for_new_identity(self):
        self.seed({'Other': {'kind': 'person', 'aliases': 'Sol'}})
        original = self.path.read_bytes()
        with self.assertRaises(ValueError): self.agent('Sol')
        self.assertEqual(self.path.read_bytes(), original)

    def test_negative_other_object_clause_does_not_block_positive_token(self):
        self.agent('Sol', ['silver fox statue'])
        self.assertEqual(people.notice_tokens('No teddy bear is visible. A silver fox statue sits on the desk.'), ['Sol'])

    def test_contradictory_alias_clauses_are_refused(self):
        self.agent('Sol', ['silver fox statue', 'fox statue'])
        self.assertEqual(people.notice_tokens('A silver fox statue is here. The fox statue is not visible.'), [])

    def test_fresh_stale_future_and_missing_observations_are_distinct(self):
        self.seed({'Sol': {'kind': 'agent', 'token': {'phrase': 'silver fox statue', 'seen': 2, 'last_at': 100}}})
        self.assertEqual(people.token_context('Sol', now=101)['observation']['status'], 'fresh')
        self.assertEqual(people.token_context('Sol', now=281)['observation']['status'], 'stale')
        self.assertEqual(people.token_context('Sol', now=99)['observation']['status'], 'invalid')
        self.assertIn('does not establish', people.token_context('Sol', now=281)['limits'][1])

    def test_changing_or_clearing_representation_preserves_history_without_reusing_old_sighting(self):
        self.seed({'Sol': {'kind': 'agent', 'token': {'phrase': 'silver fox statue', 'seen': 3, 'last_at': 100}}})
        with patch('people.time.time', return_value=110): people.set_token('Sol', ['blue dragon figurine'])
        self.assertEqual(people.token_context('Sol', now=111)['observation']['status'], 'not_observed')
        self.assertEqual(people.token_context('Sol', now=111)['observation']['seen'], 3)
        with patch('people.time.time', return_value=112): people.set_token('Sol', [])
        context = people.token_context('Sol', now=113)
        self.assertEqual(context['observation']['status'], 'unregistered')
        self.assertEqual(people._load()['Sol']['token']['last_at'], 100)

    def test_corrupted_book_is_not_replaced(self):
        self.path.write_text('{broken', encoding='utf-8')
        with self.assertRaises(ValueError): self.agent()
        self.assertEqual(self.path.read_text(), '{broken')

    def test_corrupted_token_metadata_refuses_updates_and_claims(self):
        self.seed({'Sol': {'kind': 'agent', 'token': ['broken']}})
        original = self.path.read_bytes()
        with self.assertRaises(ValueError): people.set_token('Sol', ['silver fox statue'])
        self.assertEqual(people.token_context('Sol')['observation']['status'], 'invalid')
        self.assertEqual(self.path.read_bytes(), original)

    def test_failed_atomic_replace_preserves_prior_book_and_cleans_temporary(self):
        self.agent()
        original = self.path.read_bytes()
        with patch('people.os.replace', side_effect=OSError('synthetic disk refusal')):
            with self.assertRaises(OSError): people.set_token('Sol', ['silver fox statue'])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.glob('.people-*.tmp')), [])

    def test_failed_registration_is_not_returned_as_success(self):
        with patch('people.os.replace', side_effect=OSError('synthetic disk refusal')):
            with self.assertRaises(OSError): self.agent()
        self.assertFalse(self.path.exists())

    def test_concurrent_identity_registration_and_object_collision_are_atomic(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            records = list(pool.map(memory.introduce_agent, ['Sol', 'SOL', 'sol', 'sOL']))
        self.assertEqual(len({record['person_id'] for record in records}), 1)
        self.agent('Claude')
        def save(identity):
            try:
                people.set_token(identity, ['red fox statue'])
                return True
            except ValueError:
                return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(save, ['Sol', 'Claude'])), 1)

    def test_discord_cannot_read_register_or_count_household_tokens(self):
        self.agent('Sol', ['silver fox statue'])
        remote = {'kind': 'discord', 'guild_id': '1', 'channel_id': '2', 'private': False, 'audience_ids': []}
        original = self.path.read_bytes()
        with dialogue_context.use(remote):
            self.assertEqual(people.token_context('Sol'), {})
            self.assertEqual(people.token_phrases(), {})
            self.assertEqual(people.notice_tokens('A silver fox statue sits here.'), [])
            self.assertEqual(memory.list_agents(), [])
            with self.assertRaises(ValueError): self.agent('Other')
            with self.assertRaises(ValueError): people.set_token('Sol', [])
        self.assertEqual(self.path.read_bytes(), original)

    def test_agent_is_not_exposed_as_a_human_or_permitted_biometrics(self):
        self.agent()
        self.assertEqual(memory.list_profiles(), [])
        for modality in ('face', 'voice'):
            with self.assertRaises(ValueError): memory.consent('Sol', modality, True)
            self.assertFalse(memory.permitted('Sol', modality))
        self.assertNotIn('biometric_consent', people._load()['Sol'])

    def test_symbolic_meaning_never_establishes_speaker_or_body_presence(self):
        self.agent('Sol', ['silver fox statue'])
        people.notice_tokens('A silver fox statue is here.')
        context = people.token_context('Sol')
        self.assertIn('not a physical sighting', context['meaning'])
        self.assertIn('attribution', context['meaning'])
        self.assertEqual(people.saw('Sol'), 0)
        self.assertNotIn('last_spoke', people._load()['Sol'])

    def test_api_native_create_get_save_clear_and_restart_readback(self):
        created = self.client.post('/api/agents', json={'name': 'Sol'})
        self.assertEqual(created.status_code, 201)
        identity = created.json['person_id']
        route = '/api/agents/' + identity + '/representation'
        self.assertEqual(self.client.post(route, json={'phrases': ['silver fox statue']}).status_code, 200)
        self.assertEqual(self.client.get(route).json['phrases'], ['silver fox statue'])
        self.assertEqual(self.client.get('/api/agents').json['agents'][0]['person_id'], identity)
        self.assertEqual(self.client.get('/api/people').json['people'], [])
        self.assertEqual(memory.agent_representation('Sol')['phrases'], ['silver fox statue'])
        self.assertEqual(self.client.post(route, json={'phrases': []}).json['observation']['status'], 'unregistered')

    def test_api_requires_loopback_and_same_origin(self):
        for path in ('/api/agents', '/api/agents/Sol/representation'):
            self.assertEqual(self.client.get(path, environ_base={'REMOTE_ADDR': '192.0.2.1'}).status_code, 403)
            self.assertEqual(self.client.post(path, json={'name': 'Sol'}, headers={'Origin': 'https://outside.example'}).status_code, 403)
        self.assertFalse(self.path.exists())

    def test_api_invalid_payload_and_collision_cannot_change_state(self):
        self.agent('Claude', ['teddy bear'])
        self.agent('Sol')
        original = self.path.read_bytes()
        route = '/api/agents/Sol/representation'
        for payload in ([], {}, {'phrases': 'teddy'}, {'phrases': ['teddy bear']}):
            self.assertEqual(self.client.post(route, json=payload).status_code, 400)
        self.assertEqual(self.path.read_bytes(), original)

    def test_api_storage_failure_returns_error_and_no_acknowledgement(self):
        self.agent()
        original = self.path.read_bytes()
        with patch('people.os.replace', side_effect=OSError('synthetic disk refusal')):
            response = self.client.post('/api/agents/Sol/representation', json={'phrases': ['red fox statue']})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('phrases', response.json)
        self.assertEqual(self.path.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
