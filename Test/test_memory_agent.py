import tempfile,json
from pathlib import Path
import unittest
from unittest.mock import patch
import people,person_memory,memory_agent


class MemoryAgentTests(unittest.TestCase):
    def test_compacted_history_retains_newest_workspace_measurements(self):
        def receipt(strokes):
            return {'arguments': {'action': 'inspect_workspace'}, 'success': True, 'result': {
                'objects': [{'id': 'notebooks', 'state': {'notebook': 'Old narrative'}},
                            {'id': 'easel', 'state': {'title': 'Current canvas', 'stroke_count': strokes}}]}}
        summary = memory_agent._action_summary([receipt(30), receipt(3),
            {'arguments': {'action': 'read_activity'}, 'success': True,
             'result': {'id': 'notes', 'revision': 7, 'notebook': 'Old canvas has 30 strokes'}}])
        self.assertNotIn('objects', summary[0]['effect'])
        self.assertEqual(summary[1]['effect']['objects'][0]['state']['stroke_count'], 3)
        self.assertNotIn('Old narrative', json.dumps(summary))

    def test_action_recall_pages_past_simulated_wins(self):
        def row(i, outcome=None):
            return {'id': str(i), 'time_label': 'test', 'payload': {'actions': [
                {'tool': 'game', 'success': True, 'arguments': {'action': 'simulate'},
                 'result': {'state': {'game': 'sokoban', 'outcome': outcome, 'moves': 2},
                            'simulation': {'would_win': True, 'moves': ['right', 'right']}}}]}}
        first = [row(i) for i in range(50)]
        with patch('memory_catalog.search', side_effect=[first, [row(50, 'won')]]) as search:
            page = memory_agent.execute({'action': 'search_actions', 'outcome': 'won'}, '')
            self.assertEqual(page['action_episodes'], [])
            self.assertEqual(page['next_offset'], 50)
            page = memory_agent.execute({'action': 'search_actions', 'outcome': 'won', 'offset': 50}, '')
            self.assertEqual(page['action_episodes'][0]['id'], '50')
            self.assertIsNone(page['next_offset'])
            self.assertEqual(search.call_args.kwargs['offset'], 50)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name)
        for target,value in [('people.STATE_PATH',str(root/'people.json')),('people.BASE',str(root))]:
            p=patch(target,value);p.start();self.addCleanup(p.stop)
        # 22 Oct 2026 (Wren, Jasper approved): every test here gets a scratch turn journal. Brain.think journals the turn, so
        # test_brain_keeps_direct_answer_without_entering_old_persona wrote 'hello Astra, who am i?' into her LIVE journal on each
        # run (07:40:13 and 07:42:15 today), and her paint wanting then quoted it as her last conversation.
        import turn_journal
        p=patch.object(turn_journal,'PATH',root/'turn_journal.sqlite3');p.start();self.addCleanup(p.stop)
        person_memory.introduce('Rowan')

    def test_save_requires_quote_from_user(self):
        with self.assertRaises(ValueError):memory_agent.execute({'action':'save_person','person':'Rowan','text':'Invented','quote':'not said'},'Hello there')
        self.assertEqual(person_memory.profile('Rowan')['facts'],[])

    def test_correction_retains_original_and_evidence(self):
        memory_agent.execute({'action':'save_person','person':'Rowan','text':'Likes bassoon','quote':'bassoon'},'I like bassoon')
        memory_agent.execute({'action':'correct_person','person':'Rowan','index':0,'text':'Likes oboe','quote':'oboe'},'I prefer oboe now')
        facts=person_memory.profile('Rowan')['facts']
        self.assertTrue(facts[0]['superseded_at'])
        self.assertEqual(facts[1]['evidence_quote'],'oboe')
        self.assertEqual(facts[1]['recorded_by'],'Astra memory tool')

    def test_no_model_call_means_no_write(self):
        class Model:
            def query_tools(self,*args,**kwargs):return 'Hello',[]
            def query(self,*args,**kwargs):return 'Hello'
        answer,receipts=memory_agent.run(Model(),'Hello','Rowan')
        self.assertEqual(answer,'Hello');self.assertEqual(receipts,[])
        self.assertEqual(person_memory.profile('Rowan')['facts'],[])

    def test_disk_failure_does_not_claim_save(self):
        with patch.object(person_memory,'_commit',side_effect=OSError('disk unavailable')),self.assertRaises(OSError):
            memory_agent.execute({'action':'save_person','person':'Rowan','text':'Likes oboe','quote':'oboe'},'I like oboe')

    def test_no_scripted_memory_bypass_in_brain(self):
        source=(Path(__file__).parents[1]/'brain.py').read_text(encoding='utf-8')
        self.assertNotIn('grounded_memory_turn.respond',source)
        self.assertIn('memory_agent.run(self.llm',source)

    def test_model_write_keeps_original_turn_and_speaker_context(self):
        class Model:
            def query_tools(self,*args,**kwargs):
                return '',[{'function':{'name':'save_person','arguments':json.dumps({'person':'Rowan','text':'Rowan likes oboe'})}}]
            def query(self,prompt,**kwargs):
                self.final_context=kwargs['system']
                return 'Recorded.'
        model=Model()
        answer,receipts=memory_agent.run(model,'I like oboe.','Rowan')
        self.assertEqual(answer,'Recorded.')
        self.assertTrue(receipts[0]['result']['saved'])
        self.assertEqual(person_memory.profile('Rowan')['facts'][0]['evidence_quote'],'I like oboe.')
        self.assertIn('Rowan',model.final_context)

    def test_search_includes_current_person_without_waiting_for_catalog(self):
        memory_agent.execute({'action':'save_person','person':'Rowan','text':'Likes oboe','quote':'oboe'},'I like oboe')
        with patch.object(memory_agent.memory_catalog,'search',return_value=[]):
            result=memory_agent.execute({'action':'search','text':'instrument','person':'Rowan'},'What instrument?')
        self.assertEqual(result['person_record']['facts'][0]['text'],'Likes oboe')

    def test_bounded_reads_preserve_fact_indices_for_corrections(self):
        for index in range(12):
            text='Likes oboe' if index==0 else f'Event {index}'
            memory_agent.execute({'action':'save_person','person':'Rowan','text':text,'quote':text},text)
        first=memory_agent.execute({'action':'read_person','person':'Rowan'},'oboe')
        second=memory_agent.execute({'action':'read_person','person':'Rowan','offset':first['next_offset']},'oboe')
        self.assertEqual(first['facts'][0]['index'],0)
        self.assertEqual(len(first['facts']),8)
        self.assertEqual(len({f['index'] for f in first['facts']+second['facts']}),12)

    def test_failed_model_write_cannot_generate_success_claim(self):
        class Model:
            def query_tools(self,*args,**kwargs):
                return '',[{'function':{'name':'correct_person','arguments':json.dumps({'person':'Rowan','index':99,'text':'Changed'})}}]
            def query(self,*args,**kwargs):raise AssertionError('Must not generate a success claim after failure')
        answer,receipts=memory_agent.run(Model(),'Please correct that.','Rowan')
        self.assertIn('could not confirm',answer)
        self.assertEqual(person_memory.profile('Rowan')['facts'],[])

    def test_unknown_speaker_cannot_write_to_model_chosen_profile(self):
        person_memory.introduce('Astra')
        class Model:
            def query_tools(self,*args,**kwargs):
                return '',[{'function':{'name':'save_person','arguments':json.dumps({'person':'Astra','text':'Likes trees'})}}]
            def query(self,*args,**kwargs):return 'What is your name?\nDONE'
        answer,receipts=memory_agent.run(Model(),'I like trees.','')
        self.assertEqual(person_memory.profile('Astra')['facts'],[])
        self.assertFalse(receipts[0]['success'])
        self.assertIn('name',answer)

    def test_model_cannot_override_identified_speaker(self):
        person_memory.introduce('Astra')
        class Model:
            def query_tools(self,*args,**kwargs):
                return '',[{'function':{'name':'save_person','arguments':json.dumps({'person':'Astra','text':'Likes trees'})}}]
            def query(self,*args,**kwargs):return 'Saved.'
        memory_agent.run(Model(),'I like trees.','Rowan')
        self.assertEqual(person_memory.profile('Astra')['facts'],[])
        self.assertEqual(person_memory.profile('Rowan')['facts'][0]['text'],'Likes trees')

    def test_empty_generation_never_delegates_to_persona(self):
        class Model:
            def query_tools(self,*args,**kwargs):return '',[]
            def query(self,*args,**kwargs):return ''
        answer,receipts=memory_agent.run(Model(),'Who am I?','')
        self.assertIsNotNone(answer)

    def test_other_capabilities_require_explicit_delegation(self):
        class Model:
            def query_tools(self,*args,**kwargs):
                return '',[{'function':{'name':'use_other_tools','arguments':'{}'}}]
        answer,receipts=memory_agent.run(Model(),'Open a file','Rowan')
        self.assertIsNone(answer)
        self.assertEqual(receipts[0]['action'],'use_other_tools')

    def test_brain_keeps_direct_answer_without_entering_old_persona(self):
        from brain import Brain
        from unittest.mock import Mock
        class Model:
            def query_tools(self,*args,**kwargs):return 'What is your name?',[]
            def query(self,*args,**kwargs):return 'What is your name?\nDONE'
        mind=Brain.__new__(Brain)
        mind.llm=Model()
        mind._maybe_handle_override=lambda text:None
        mind._history_snapshot=lambda:[]
        mind._record_turn=Mock()
        answer,status=mind.think('hello Astra, who am i?',speaker='',how_known='could not tell',speak_early=False)
        self.assertEqual(answer,'What is your name?')
        self.assertEqual(status,'MEMORY_TOOLS')
        mind._record_turn.assert_called_once()

    def test_no_tool_draft_cannot_bypass_identity_evidence(self):
        class Model:
            def query_tools(self,*args,**kwargs):return 'Is this philosophical?',[]
            def query(self,prompt,**kwargs):
                # 20261020-2000: directives now follow the Evidence line (body-state wording etc.); the evidence is
                # still that one JSON line, so parse up to its end instead of to the end of the system text.
                self.evidence=json.loads(kwargs['system'].split('\nEvidence: ',1)[1].split('\n',1)[0])
                return 'Generated answer'
        model=Model()
        # 2026-09-16: the conversation evidence is the journal's recent dialogue (each exchange labelled by who spoke),
        # not the speaker's own statements; another speaker's words can never be attributed to this speaker. An empty
        # temp journal here: no exchange at all, and the old key is gone.
        import tempfile, turn_journal
        from unittest.mock import patch
        with patch.object(turn_journal, 'PATH', Path(tempfile.mkdtemp()) / 'turns.sqlite3'):
            answer,_=memory_agent.run(model,'Who am I?','Rowan',how_known='assumed, by sight',
                recent=[{'role':'user','content':'My name is Other','speaker':'Other'}])
        self.assertEqual(answer,'Generated answer')
        self.assertEqual(model.evidence['current_speaker']['name'],'Rowan')
        self.assertEqual(model.evidence['current_speaker']['how_known'],'assumed, by sight')
        self.assertNotIn('recent_user_statements', model.evidence)
        self.assertEqual(model.evidence['recent_dialogue']['exchanges'],[])
        self.assertFalse(model.evidence['personal_fact_saved'])
