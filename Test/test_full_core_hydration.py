"""Full Vessel/Persona source regressions with isolated metadata and fake vectors."""
from contextlib import closing
import importlib.util
import json
import sqlite3
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
if not (ROOT / 'vessel.py').exists():
    ROOT = ROOT.parent


def load_module(name, modules):
    spec = importlib.util.spec_from_file_location('bounded_' + name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class BoundedCollection:
    """Represents a huge archive; reject every unbounded read explicitly."""
    def __init__(self, records):
        self.records = records
        self.reads = []
        self.updates = []
        self.archive_size = 2_000_000

    def get(self, *, ids=None, limit=None):
        assert ids is not None or limit is not None, 'Unbounded vector archive read'
        assert ids is None or len(ids) <= 10, 'Unbounded ID window'
        assert limit is None or 0 < limit <= 10, 'Unbounded fallback window'
        self.reads.append({'ids': ids, 'limit': limit})
        selected = ids if ids is not None else list(self.records)[:limit]
        selected = [identity for identity in selected if identity in self.records]
        return {'ids': selected,
                'documents': [self.records[identity]['document'] for identity in selected],
                'metadatas': [dict(self.records[identity]['metadata']) for identity in selected]}

    def update(self, *, ids, metadatas):
        self.updates.extend(ids)
        for identity, metadata in zip(ids, metadatas):
            self.records[identity]['metadata'] = dict(metadata)


class HydrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'catalog.sqlite3'
        self.catalog = types.ModuleType('memory_catalog')
        self.catalog.PATH = self.path
        self.catalog.capture = Mock()
        config = types.ModuleType('config')
        config.CONFIG = types.SimpleNamespace(memory=Mock(), temp=Mock())
        log = types.ModuleType('log')
        log.get_logger = Mock(return_value=Mock())
        chroma = types.ModuleType('chroma_runtime')
        chroma.create_client = Mock()
        chroma.ChromaEmbeddingAdapter = Mock()
        embedder = types.ModuleType('embedder')
        embedder.LocalEmbedder = Mock()
        self.modules = {'memory_catalog': self.catalog, 'config': config, 'log': log,
                        'chroma_runtime': chroma, 'embedder': embedder,
                        'interlocutor_trust': None, 'trust_gate': None}
        self.module_patch = patch.dict(sys.modules, self.modules)
        self.module_patch.start()
        self.addCleanup(self.module_patch.stop)
        self.vessel_module = load_module('vessel', self.modules)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript('''CREATE TABLE memories (
              id TEXT PRIMARY KEY,source TEXT,locator TEXT,text TEXT,payload TEXT,
              tags TEXT,occurred_at REAL,indexed_at REAL,current INTEGER);
              CREATE INDEX memory_current_source ON memories(source,id) WHERE current<>0;''')

    def seed(self, identity, stamp, *, source='vessel', current=1, metadata=None, indexed=9_999_999):
        metadata = metadata or {'status': 'TRUE', 'timestamp': stamp, 'source': 'System'}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO memories VALUES (?,?,?,?,?,?,?,?,?)',
                       (identity, source, identity, 'preserved ' + identity,
                        json.dumps(metadata), '[]', stamp, indexed, current))

    def vessel(self, records=None):
        vessel = self.vessel_module.Vessel.__new__(self.vessel_module.Vessel)
        vessel.max_working_capacity = 3
        vessel._lock = threading.RLock()
        vessel.working_memory = []
        vessel._working_records = []
        vessel.collection = BoundedCollection(records) if records is not None else None
        return vessel

    def test_large_catalog_selects_actual_recent_events_without_unbounded_vectors(self):
        vector_records = {}
        with closing(sqlite3.connect(self.path)) as db, db:
            for number in range(2000):
                identity = 'v' + str(number)
                metadata = {'status': 'TRUE', 'timestamp': number + 1, 'source': 'System'}
                db.execute('INSERT INTO memories VALUES (?,?,?,?,?,?,?,?,?)',
                           (identity, 'vessel', identity, 'preserved ' + identity,
                            json.dumps(metadata), '[]', number + 1, 8_000_000, 1))
                vector_records[identity] = {'document': 'preserved ' + identity, 'metadata': metadata}
        self.seed('unknown-event', None, indexed=99_000_000)
        self.seed('other-source', 88_000_000, source='body.json')
        self.seed('superseded', 99_000_000, current=0)
        vessel = self.vessel(vector_records)
        vessel._hydrate_working_memory()
        self.assertEqual([row['id'] for row in vessel._working_records], ['v1999', 'v1998', 'v1997'])
        self.assertEqual(vessel.collection.reads, [{'ids': ['v1999', 'v1998', 'v1997'], 'limit': None}])
        self.assertEqual(len(vessel.collection.records), 2000)
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM memories').fetchone()[0], 2003)
            plan = db.execute('EXPLAIN QUERY PLAN SELECT locator,text,payload,occurred_at FROM memories '
                              'WHERE source=? AND current<>0 ORDER BY occurred_at DESC,indexed_at DESC,id LIMIT ?',
                              ('vessel', 3)).fetchall()
        self.assertTrue(any('memory_current_source' in row[3] for row in plan))

    def test_selected_vectors_keep_latest_adjudication_and_correction_history(self):
        self.seed('corrected', 20, metadata={'status': 'TRUE', 'timestamp': 20})
        canonical = {'status': 'FALSE', 'timestamp': 21, 'jurist_history': '[{"verdict":"FALSE"}]',
                     'continuity_protected': True}
        vessel = self.vessel({'corrected': {'document': 'original claim', 'metadata': canonical}})
        vessel._hydrate_working_memory()
        self.assertEqual(vessel._working_records[0]['metadata'], canonical)
        self.assertEqual(vessel.working_memory, ['original claim'])
        self.catalog.capture.assert_not_called()

    def test_only_selected_legacy_reflections_are_repaired_with_prior_verdict_retained(self):
        reflection = {'status': 'TRUE', 'type': 'INTERNAL_REFLECTION', 'timestamp': 50,
                      'summary': 'Subjective internal reflection.'}
        self.seed('recent-reflection', 50, metadata=reflection)
        self.seed('old-reflection', 1, metadata=reflection)
        records = {identity: {'document': 'reflection ' + identity, 'metadata': dict(reflection)}
                   for identity in ('recent-reflection', 'old-reflection')}
        vessel = self.vessel(records)
        vessel.max_working_capacity = 1
        vessel._hydrate_working_memory()
        metadata = vessel._working_records[0]['metadata']
        self.assertEqual(metadata['status'], 'RECORDED')
        self.assertEqual(metadata['claim_truth'], 'UNVERIFIED')
        self.assertEqual(metadata['reflection_prior_status'], 'TRUE')
        self.assertEqual(metadata['reflection_prior_summary'], 'Subjective internal reflection.')
        self.assertEqual(vessel.collection.updates, ['recent-reflection'])
        self.assertEqual(vessel.collection.records['old-reflection']['metadata']['status'], 'TRUE')
        self.catalog.capture.assert_called_once()

    def test_missing_catalog_fallback_is_bounded_and_preserves_vector_archive(self):
        self.path.unlink()
        records = {str(number): {'document': 'full record ' + str(number), 'metadata': {'status': 'TRUE'}}
                   for number in range(100)}
        vessel = self.vessel(records)
        vessel._hydrate_working_memory()
        self.assertEqual(vessel.collection.reads, [{'ids': None, 'limit': 3}])
        self.assertEqual(len(vessel.working_memory), 3)
        self.assertEqual(len(vessel.collection.records), 100)
        self.assertFalse(self.path.exists(), 'Hydration must not create or rebuild a missing archive')

    def test_unavailable_vectors_use_preserved_catalog_without_invented_timestamp(self):
        reflection = {'status': 'TRUE', 'type': 'INTERNAL_REFLECTION',
                      'summary': 'Subjective internal reflection.'}
        self.seed('unknown', None, metadata=reflection)
        vessel = self.vessel()
        vessel._hydrate_working_memory()
        metadata = vessel._working_records[0]['metadata']
        self.assertNotIn('timestamp', metadata)
        self.assertEqual(metadata['reflection_prior_status'], 'TRUE')
        self.assertEqual(metadata['claim_truth'], 'UNVERIFIED')
        self.catalog.capture.assert_not_called()

    def test_persona_flagged_input_applies_recomputed_gate_to_actual_trait_update(self):
        persona_module = load_module('persona', self.modules)
        persona = persona_module.Persona.__new__(persona_module.Persona)
        traits = {'Steady': {'score': 10.0, 'type': 'core'}}
        persona.state = Mock()
        persona.state.load_traits.return_value = traits
        persona.state.update_traits.side_effect = lambda mutation: mutation(traits)
        persona.llm = Mock()
        persona.llm.query.return_value = '{"exhibited":"Steady","intensity":"Strong","new":null}'
        persona._gate = Mock()
        persona._gate.compute.side_effect = [0.9, 0.1]
        persona._gate.apply_to_boost.side_effect = lambda value, gate: value * gate
        persona._itrust = Mock()
        persona._itrust.scan_input.return_value = (True, 'flagged claim')
        persona._frontier = None
        persona.identity = None
        persona.affect = None
        persona.temp = 0.1
        persona.cfg = types.SimpleNamespace(decay_probability=0.0, boost_strong=10,
                                            boost_medium=5, boost_low=1)
        persona.evaluate_interaction('flagged claim', 'reply', 'fixture')
        self.assertEqual(persona._current_gate, 0.1)
        self.assertEqual(traits['Steady']['score'], 11.0, 'The post-scan gate must reduce this actual boost')
        self.assertEqual(persona._gate.compute.call_count, 2)


if __name__ == '__main__':
    unittest.main()
