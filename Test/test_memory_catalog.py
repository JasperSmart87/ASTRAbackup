import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch,MagicMock
import memory_catalog as memory


class MemoryCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for name,value in [('ROOT',self.root),('PATH',self.root/'index.sqlite3'),('SOURCES',('people.json','noted.jsonl'))]:
            p=patch.object(memory,name,value);p.start();self.addCleanup(p.stop)

    def test_tags_time_and_exact_read(self):
        mid=memory.capture('notes','one',{'text':'I studied #astronomy and Saturn','at':1700000000})
        self.assertEqual(memory.search('Saturn',tag='#astronomy',since=1699999999)[0]['id'],mid)
        self.assertEqual(memory.search('Saturn',since=1700000001),[])
        self.assertIn('2023',memory.read(mid)['time_label'])

    def test_changed_source_retains_old_version_and_exact_original(self):
        path=self.root/'people.json'
        first=json.dumps({'Alex':{'facts':[{'text':'Likes loud music','at':1}]}}).encode()
        path.write_bytes(first);memory.sync()
        path.write_text(json.dumps({'Alex':{'facts':[{'text':'Likes loud music','at':1,'superseded_at':2},
                                          {'text':'Prefers quiet music','at':2}]}}),encoding='utf-8')
        memory.sync()
        self.assertEqual(memory.search('loud'),[])
        self.assertTrue(memory.search('loud',history=True))
        self.assertTrue(memory.search('Alex quiet'))
        with memory.database() as db:
            self.assertIn(first,[r[0] for r in db.execute('SELECT bytes FROM snapshots')])

    def test_repeat_import_is_idempotent(self):
        (self.root/'noted.jsonl').write_text('{"text":"painting","at":10}\n',encoding='utf-8')
        memory.sync();first=memory.stats();memory.sync()
        self.assertEqual(first,memory.stats())

    def test_bad_line_is_reported_and_original_retained(self):
        (self.root/'noted.jsonl').write_text('{"text":"painting"}\nBAD\n',encoding='utf-8')
        report=memory.sync()
        self.assertTrue(report['errors']);self.assertTrue(memory.search('painting'))
        self.assertEqual(memory.stats()['source_snapshots'],1)

    def test_unknown_time_is_not_replaced_with_today(self):
        mid=memory.capture('notes','one',{'text':'Old undated memory'})
        self.assertIsNone(memory.read(mid)['occurred_at'])
        self.assertEqual(memory.read(mid)['time_label'],'event time unknown')

    def test_manual_tags_preserve_text(self):
        mid=memory.capture('notes','one',{'text':'An old idea'})
        before=memory.read(mid)['text'];memory.tag_memory(mid,'#science #follow-up')
        self.assertEqual(memory.search(tag='science')[0]['id'],mid)
        self.assertEqual(memory.read(mid)['text'],before)

    def test_safe_query_syntax(self):
        memory.capture('notes','one',{'text':'Saturn'})
        self.assertEqual(memory.search('" OR NOT ; DROP TABLE memories --'),[])
        self.assertEqual(memory.stats()['versions'],1)

    def test_backup_survives_source_change(self):
        memory.capture('notes','one',{'text':'Preserved'})
        saved=self.root/'backup.sqlite3';memory.backup(saved)
        memory.capture('notes','two',{'text':'Later'})
        with patch.object(memory,'PATH',saved):
            self.assertEqual(memory.stats()['versions'],1)
            self.assertTrue(memory.search('Preserved'))

    def test_read_only_chroma_import(self):
        folder=self.root/'astra_memories';folder.mkdir()
        path=folder/'chroma.sqlite3'
        with sqlite3.connect(path) as db:
            db.executescript('CREATE TABLE embeddings(id INTEGER,embedding_id TEXT);CREATE TABLE embedding_metadata(id INTEGER,key TEXT,string_value TEXT,int_value INTEGER,float_value REAL,bool_value INTEGER);')
            db.execute('INSERT INTO embeddings VALUES (1,"legacy")')
            db.execute('INSERT INTO embedding_metadata VALUES (1,"chroma:document","I studied Saturn",NULL,NULL,NULL)')
        db.close()
        original=path.read_bytes();report=memory.sync_databases()
        self.assertEqual(report['errors'],[])
        self.assertEqual(memory.search('Saturn')[0]['locator'],'legacy')
        self.assertEqual(original,path.read_bytes())

    def test_vessel_conflict_never_deletes_collection(self):
        from vessel import Vessel
        vessel=Vessel.__new__(Vessel);vessel.client=MagicMock();vessel.cfg=MagicMock();vessel._embedder=MagicMock()
        vessel.client.get_or_create_collection.side_effect=ValueError('embedding function conflict')
        self.assertIsNone(vessel._open_collection_with_migration())
        vessel.client.delete_collection.assert_not_called()

    def test_vessel_pruning_never_deletes_records(self):
        from vessel import Vessel
        vessel=Vessel.__new__(Vessel);vessel.collection=MagicMock()
        vessel.prune_false_memories()
        vessel.collection.delete.assert_not_called()

    def test_vector_initialization_failure_preserves_original_directory(self):
        from vessel import Vessel
        from types import SimpleNamespace
        directory=self.root/'vectors';directory.mkdir();original=directory/'original.bin';original.write_bytes(b'keep')
        cfg=SimpleNamespace(memory=SimpleNamespace(chroma_path=str(directory),working_capacity=5))
        with patch('vessel.create_client',side_effect=RuntimeError('unavailable')) as client,patch('vessel.LocalEmbedder'):
            vessel=Vessel(cfg)
        self.assertEqual(original.read_bytes(),b'keep')
        self.assertIsNone(vessel.collection)
        self.assertEqual(client.call_count,1)

    def test_archive_survives_missing_vector_store(self):
        from vessel import Vessel
        import threading
        from types import SimpleNamespace
        vessel=Vessel.__new__(Vessel)
        vessel.cfg=SimpleNamespace(salience_initial=1)
        vessel.collection=None;vessel._lock=threading.RLock()
        vessel.working_memory=[];vessel._working_records=[];vessel.max_working_capacity=5
        vessel.add_memory('Saturn has rings',source='test',status='INSIGHT')
        restarted=Vessel.__new__(Vessel);restarted.collection=None
        self.assertIn('Saturn has rings',restarted.search_memory('Saturn'))

    def test_full_conversation_is_preserved_before_display_truncation(self):
        import conversation_log
        content='Long memory. '*1000
        with patch.object(conversation_log,'PATH',str(self.root/'conversation.jsonl')):
            self.assertTrue(conversation_log.record('user',content,'Alex','introduced'))
        row=memory.search('Long',source='conversation_full')[0]
        self.assertEqual(row['text'],content.strip())

    def test_tool_pages_full_text_without_losing_tail(self):
        content='A'*6500
        mid=memory.capture('test','long',{},content)
        with patch.object(memory,'sync',return_value={'errors':[]}),patch.object(memory,'sync_databases',return_value={'errors':[]}):
            first=json.loads(memory.tool(identity=mid))['memories'][0]
            second=json.loads(memory.tool(identity=mid,start=first['next_start']))['memories'][0]
            third=json.loads(memory.tool(identity=mid,start=second['next_start']))['memories'][0]
        self.assertEqual(first['text']+second['text']+third['text'],content)


if __name__=='__main__':unittest.main()
