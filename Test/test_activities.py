import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from flask import Flask
import activities
import people
import person_memory
import activity_api
from people_api import blueprint


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for target,value in [('activities.PATH',self.root/'activities.sqlite3'),
                             ('people.STATE_PATH',str(self.root/'people.json')),
                             ('people.BASE',str(self.root))]:
            p=patch(target,value);p.start();self.addCleanup(p.stop)
        self.person=person_memory.introduce('Alex')

    def test_activity_survives_new_python_process(self):
        item=activities.create('Field notebook','Learn about the room','Alex')
        item=activities.change(item['id'],1,'save',notebook='A red cube on the desk.',next_step='Draw the cube')
        activities.change(item['id'],2,'pause')
        code='import activities,json; from pathlib import Path; activities.PATH=Path('+repr(str(activities.PATH))+'); print(json.dumps(activities.get('+repr(item['id'])+')))'
        output=subprocess.check_output([sys.executable,'-c',code],cwd=Path(activities.__file__).parent,text=True)
        restored=json.loads(output)
        self.assertEqual(restored['state'],'paused')
        self.assertEqual(restored['next_step'],'Draw the cube')
        self.assertEqual(restored['notebook'],'A red cube on the desk.')
        self.assertEqual(restored['participants'][0]['id'],self.person['person_id'])
        self.assertEqual(activities.change(item['id'],3,'resume')['state'],'active')

    def test_stale_edit_cannot_overwrite_work(self):
        item=activities.create('Notebook','Try an idea')
        activities.change(item['id'],1,'save',notebook='New work')
        with self.assertRaises(ValueError):
            activities.change(item['id'],1,'save',notebook='Stale work')
        self.assertEqual(activities.get(item['id'])['notebook'],'New work')
        self.assertEqual(len(activities.history(item['id'])),2)

    def test_event_failure_rolls_back_state(self):
        item=activities.create('Notebook','Try an idea')
        original=activities._store
        def failing(db,item,action,actor):
            original(db,item,action,actor)
            raise OSError('simulated failure before transaction commit')
        with patch.object(activities,'_store',side_effect=failing), self.assertRaises(OSError):
            activities.change(item['id'],1,'save',notebook='Must not stick')
        self.assertEqual(activities.get(item['id'])['revision'],1)
        self.assertEqual(len(activities.history(item['id'])),1)

    def test_finish_requires_artifact_and_outcome(self):
        item=activities.create('Notebook','Try an idea')
        with self.assertRaises(ValueError): activities.change(item['id'],1,'finish',outcome='Done')
        done=activities.change(item['id'],1,'finish',notebook='A completed sketch description',outcome='Saved my first draft')
        self.assertEqual(done['state'],'completed')
        with self.assertRaises(ValueError): activities.change(item['id'],2,'save',notebook='Overwrite')

    def test_shared_context_does_not_mix_people(self):
        person_memory.introduce('Blair')
        activities.create('Alex notebook','Shared drawing','Alex')
        activities.create('Blair notebook','Shared writing','Blair')
        self.assertIn('Alex notebook',activities.context('Alex'))
        self.assertNotIn('Blair notebook',activities.context('Alex'))

    def test_history_preserves_old_notebook(self):
        item=activities.create('Notebook','Try an idea')
        activities.change(item['id'],1,'save',notebook='First idea')
        activities.change(item['id'],2,'save',notebook='Revised idea')
        self.assertEqual(activities.history(item['id'])[1]['snapshot']['notebook'],'First idea')

    def test_read_only_context_does_not_create_database(self):
        self.assertEqual(activities.context(),'')
        self.assertFalse(activities.PATH.exists())

    def test_api_roundtrip_and_download(self):
        app=Flask(__name__,template_folder=str(Path(activities.__file__).parent/'templates'))
        app.register_blueprint(blueprint)
        client=app.test_client()
        self.assertEqual(client.get('/activities').status_code,200)
        item=client.post('/api/activities',json={'title':'My notebook','purpose':'Draw'}).get_json()
        saved=client.post('/api/activities/'+item['id'],json={'revision':1,'action':'save','notebook':'Hello'})
        self.assertEqual(saved.status_code,200)
        response=client.get('/api/activities/'+item['id']+'/notebook')
        self.assertIn('Hello',response.get_data(as_text=True))
        self.assertIn('attachment',response.headers['Content-Disposition'])
        self.assertEqual(client.post('/api/activities',json={'title':'No','purpose':'No'},headers={'Origin':'https://foreign.example'}).status_code,403)


if __name__=='__main__': unittest.main()
