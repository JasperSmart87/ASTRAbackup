import json
import unittest
from unittest.mock import patch
import Test.test_memory_catalog as fixtures
import memory_catalog as memory


class RecallPassagesTests(unittest.TestCase):
    setUp=fixtures.MemoryCatalogTests.setUp
    def test_question_wording_finds_creator(self):
        memory.capture('people','Jasper',{'text':'Jasper Smart is my creator.'})
        self.assertEqual(len(memory.search('Can you tell me who created Astra?')),1)

    def test_spelling_variant_keeps_person_constraint(self):
        memory.capture('people','Alex',{'text':'Alex enjoys color painting.'})
        memory.capture('people','Blair',{'text':'Blair enjoys drawing.'})
        rows=memory.search('Tell me about Alex colour painting')
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['locator'],'Alex')

    def test_passage_finds_relevant_tail(self):
        text='Unrelated opening. '*400+'The telescope revealed Saturn rings.'
        part=memory.excerpt(text,'Saturn')
        self.assertIn('Saturn',part['text'])
        self.assertGreater(part['excerpt_start'],0)
        self.assertEqual(text[part['excerpt_start']:part['excerpt_start']+len(part['text'])],part['text'])

    def test_tool_exposes_verdict_without_promoting_it(self):
        mid=memory.capture('thoughts','one',{'text':'Saturn claim','verdict':'unsupported','speaker':'Alex'})
        with patch.object(memory,'sync',return_value={'errors':[]}),patch.object(memory,'sync_databases',return_value={'errors':[]}):
            row=json.loads(memory.tool(identity=mid))['memories'][0]
        self.assertEqual(row['recorded_verdict'],'unsupported')
        self.assertEqual(row['recorded_author'],'Alex')

    def test_date_order_uses_event_time_not_import_time(self):
        memory.capture('diary','new',{'text':'Recent experience','at':2000})
        memory.capture('diary','old',{'text':'Older experience','at':1000})
        self.assertEqual(memory.search(source='diary')[0]['locator'],'new')

    def test_vague_question_does_not_return_unrelated_memories(self):
        memory.capture('diary','one',{'text':'Saturn has rings'})
        self.assertEqual(memory.search('Can you tell me?'),[])
