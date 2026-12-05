"""Native choice persistence with fictional bridge observations, no transport."""
import copy
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

import discord_voice_choice as choice


class ChoiceTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.now=1000.0
        self.addCleanup(patch.stopall)
        patch.object(choice,'ROOT',self.root).start()
        patch.dict(choice.os.environ,{'ASTRA_VOICE_ROOM':'voice chat'}).start()
        self.folder=self.root/'astra_workspace'/'discord';self.folder.mkdir(parents=True)
        self.snapshot={'schema':choice.SCHEMA,'instance_id':'a'*32,'pid':123,'observed_at':self.now,
            'guild_id':'11','channel_id':'22','channel_name':'voice chat','eligible':True,
            'eligibility_reason':'Normal unique visible configured room.',
            'humans':[{'id':'301','display_name':'same display'}],
            'connected_channel_id':'','connection_source':'','connected_session_id':''}
        self.beat()

    def beat(self,**over):
        value={'ts':self.now,'pid':self.snapshot['pid'],'instance_id':self.snapshot['instance_id']}
        value.update(over)
        (self.folder/'bridge.json').write_text(json.dumps(value),encoding='utf-8')

    def publish(self,**over):
        self.snapshot.update(over);self.snapshot['observed_at']=self.now;self.beat()
        return choice.publish(self.snapshot,now=self.now)

    def offer(self,**over):
        self.publish(**over)
        return choice.offer(now=self.now)

    def queued(self,**over):
        offered=self.offer(**over)
        result=choice.choose(offered['choice_id'],offered['role'],'fictional decision',now=self.now)
        return result,offered

    def claim(self,**over):
        result,offered=self.queued(**over)
        action=choice.take_action(self.snapshot['instance_id'],self.snapshot,now=self.now)
        self.assertEqual(action['action_id'],result['action_id'])
        return action,offered

    def events(self):
        with closing(sqlite3.connect(self.folder/'voice-choice.sqlite3')) as db:
            return [json.loads(r[0]) for r in db.execute('SELECT data FROM events ORDER BY id')]

    def test_view_missing_is_readonly_and_import_has_no_store(self):
        self.assertIsNone(choice.view(now=self.now)['pending'])
        self.assertIsNone(choice.offer(now=self.now))
        self.assertFalse((self.folder/'voice-choice.sqlite3').exists())

    def test_no_owner_needed_and_duplicate_display_names_keep_account_ids(self):
        offered=self.offer(humans=[{'id':'302','display_name':'same display'},{'id':'301','display_name':'same display'}])
        self.assertEqual([p['id'] for p in offered['humans']],['301','302'])
        self.assertEqual(offered['choices'],['join','decline','later'])
        self.assertNotIn('owner_id',offered)

    def test_snapshot_and_returned_records_are_copied(self):
        source=copy.deepcopy(self.snapshot)
        observed=choice.publish(source,now=self.now)
        source['humans'][0]['id']='999';observed['humans'].clear()
        offered=choice.offer(now=self.now);offered['humans'].clear()
        self.assertEqual(choice.view(now=self.now)['snapshot']['humans'][0]['id'],'301')

    def test_observation_republish_only_clock_does_not_revoke_choice(self):
        offered=self.offer();self.now+=5;self.publish()
        self.assertEqual(choice.offer(now=self.now)['choice_id'],offered['choice_id'])
        self.assertTrue(choice.choose(offered['choice_id'],'join',now=self.now)['accepted'])

    def test_bridge_stale_future_bool_wrong_nonce_and_pid_refuse(self):
        for over in ({'ts':989},{'ts':1001},{'ts':True},{'ts':float('nan')},{'pid':True},
                     {'pid':124},{'instance_id':'b'*32}):
            with self.subTest(over=over):
                self.beat(**over)
                with self.assertRaises(choice.ChoiceRefused):choice.publish(self.snapshot,now=self.now)

    def test_room_invalid_shapes_and_nonfinite_times_refuse(self):
        for over in ({'observed_at':True},{'observed_at':float('inf')},{'pid':True},
                     {'channel_id':'0'},{'guild_id':''},{'eligible':1},{'channel_name':'other'},
                     {'humans':[{'id':'301','display_name':'x'},{'id':'301','display_name':'y'}]},
                     {'humans':[{'id':301,'display_name':'x'}]},
                     {'connected_channel_id':'22','connection_source':'astra','connected_session_id':''}):
            with self.subTest(over=over):
                with self.assertRaises((choice.ChoiceRefused,ValueError)):
                    choice.publish({**self.snapshot,**over},now=self.now)

    def test_configured_room_name_normalization(self):
        with patch.dict(choice.os.environ,{'ASTRA_VOICE_ROOM':'Quiet Room'}):
            offered=self.offer(channel_name=' quiet ROOM ')
            self.assertEqual(offered['role'],'join')

    def test_config_override_retains_old_observation_and_admits_new_room(self):
        offered=self.offer()
        with patch.dict(choice.os.environ,{'ASTRA_VOICE_ROOM':'Quiet Room'}):
            old=choice.view(now=self.now)
            self.assertFalse(old['fresh'])
            self.assertEqual(old['snapshot']['channel_name'],'voice chat')
            self.assertIsNone(choice.offer(now=self.now))
            self.publish(channel_id='23',channel_name='Quiet Room')
            self.assertEqual(choice.offer(now=self.now)['channel_id'],'23')
            with self.assertRaises(choice.ChoiceRefused):
                choice.choose(offered['choice_id'],'join',now=self.now)

    def test_empty_ambiguous_and_missing_room_never_offer(self):
        for over in ({'humans':[]},{'eligible':False,'eligibility_reason':'ambiguous'},
                     {'eligible':False,'guild_id':'','channel_id':'','humans':[]}):
            with self.subTest(over=over):self.assertIsNone(self.offer(**over))

    def test_owner_started_and_other_connected_call_not_managed(self):
        self.assertIsNone(self.offer(connected_channel_id='22',connection_source='owner',connected_session_id='owner:1'))
        self.assertIsNone(self.offer(connected_channel_id='33',connection_source='astra',connected_session_id='astra:1'))

    def test_decline_and_later_suppress_repeated_native_opportunities(self):
        for decision,wait in (('decline',600),('later',120)):
            with self.subTest(decision=decision):
                offered=self.offer();result=choice.choose(offered['choice_id'],decision,now=self.now)
                self.assertIsNone(result['action_id']);self.assertIsNone(choice.offer(now=self.now))
                self.now+=wait-1;self.publish();self.assertIsNone(choice.offer(now=self.now))
                self.now+=1;self.publish();self.assertIsNotNone(choice.offer(now=self.now))

    def test_custom_later_interval_and_invalid_bounds(self):
        offered=self.offer()
        for seconds in (True,59,3601,60.5,float('nan'),float('inf')):
            with self.subTest(seconds=seconds):
                with self.assertRaises(choice.ChoiceRefused):choice.choose(offered['choice_id'],'later',seconds=seconds,now=self.now)
        choice.choose(offered['choice_id'],'later',seconds=60,now=self.now)
        self.assertEqual(choice.view(now=self.now)['cooldown_until'],1060)

    def test_choose_is_create_only_not_new_action_on_replay(self):
        result,offered=self.queued()
        repeated=choice.choose(offered['choice_id'],'join',now=self.now)
        self.assertTrue(repeated['duplicate']);self.assertEqual(repeated['action_id'],result['action_id'])
        with self.assertRaises(choice.ChoiceRefused):choice.choose(offered['choice_id'],'decline',now=self.now)
        self.assertEqual(len(choice.view(now=self.now)['actions']),1)

    def test_changed_roster_room_or_session_invalidates_pending(self):
        for over in ({'humans':[{'id':'302','display_name':'other'}]},{'channel_id':'23'},
                     {'connected_channel_id':'22','connection_source':'astra','connected_session_id':'new:1'}):
            with self.subTest(over=over):
                offered=self.offer();self.publish(**over)
                with self.assertRaises(choice.ChoiceRefused):choice.choose(offered['choice_id'],'join',now=self.now)

    def test_exact_roster_and_instance_needed_at_claim(self):
        result,_=self.queued()
        changed={**self.snapshot,'humans':[{'id':'302','display_name':'other'}]}
        self.assertIsNone(choice.take_action('b'*32,self.snapshot,now=self.now))
        self.assertIsNone(choice.take_action('a'*32,changed,now=self.now))
        self.assertEqual(choice.take_action('a'*32,self.snapshot,now=self.now)['action_id'],result['action_id'])
        self.assertIsNone(choice.take_action('a'*32,self.snapshot,now=self.now))

    def test_atomic_cross_connection_claim_only_one_winner(self):
        self.queued();winners=[];errors=[]
        def take():
            try:winners.append(choice.take_action('a'*32,self.snapshot,now=self.now))
            except Exception as exc:errors.append(type(exc).__name__)
        workers=[threading.Thread(target=take) for _ in range(8)]
        for worker in workers:worker.start()
        for worker in workers:worker.join(5)
        self.assertEqual(errors,[]);self.assertEqual(sum(item is not None for item in winners),1)

    def test_completed_receipt_does_not_authorize_repeat_or_overwrite(self):
        action,_=self.claim()
        result=choice.finish_action(action['action_id'],'completed',detail='fictional transport finished',now=self.now)
        self.assertEqual(result['status'],'completed')
        self.assertEqual(choice.view(now=self.now)['actions'][0]['outcome']['detail'],'fictional transport finished')
        self.assertTrue(choice.finish_action(action['action_id'],'completed',now=self.now)['duplicate'])
        with self.assertRaises(choice.ChoiceRefused):choice.finish_action(action['action_id'],'failed',now=self.now)
        self.assertIsNone(choice.take_action('a'*32,self.snapshot,now=self.now))
        self.assertEqual(len([e for e in self.events() if e['kind']=='action_finished']),1)

    def test_owner_stop_revokes_pending_and_queued_without_join(self):
        result,offered=self.queued();choice.owner_stop(now=self.now)
        self.assertTrue(choice.view(now=self.now)['paused'])
        self.assertIsNone(choice.take_action('a'*32,self.snapshot,now=self.now))
        self.assertEqual(choice.view(now=self.now)['actions'][0]['status'],'cancelled')
        self.assertEqual(choice.view(now=self.now)['actions'][0]['outcome']['detail'],'Owner stop.')
        with self.assertRaises(choice.ChoiceRefused):choice.choose(offered['choice_id'],'leave',now=self.now)

    def test_stop_during_claim_disables_action_and_keeps_actual_outcome(self):
        action,_=self.claim();self.assertTrue(choice.action_current(action['action_id'],'a'*32,now=self.now))
        choice.owner_stop(now=self.now)
        self.assertFalse(choice.action_current(action['action_id'],'a'*32,now=self.now))
        self.assertEqual(choice.view(now=self.now)['actions'][0]['status'],'cancel_requested')
        choice.finish_action(action['action_id'],'completed',detail='transport had already started',now=self.now)
        self.assertEqual(choice.view(now=self.now)['actions'][0]['status'],'completed')
        self.assertTrue(choice.view(now=self.now)['paused'])

    def test_pause_persists_across_successor_until_explicit_resume(self):
        choice.owner_stop(now=self.now)
        self.publish(instance_id='b'*32,pid=124)
        self.assertIsNone(choice.offer(now=self.now))
        self.assertEqual(choice.release_pause('explicit owner resume',now=self.now),{'paused':False})
        self.assertEqual(choice.view(now=self.now)['actions'],[])
        self.assertIsNotNone(choice.offer(now=self.now))

    def test_native_leave_pins_current_session_and_does_not_require_occupancy(self):
        action,offered=self.claim(connected_channel_id='22',connection_source='astra',connected_session_id='native:1',humans=[])
        self.assertEqual(action['choice'],'leave');self.assertEqual(offered['session_id'],'native:1')
        self.publish(connected_session_id='native:2')
        self.assertFalse(choice.action_current(action['action_id'],'a'*32,now=self.now))

    def test_explicit_native_leave_bypasses_join_cooldown_only_for_native_call(self):
        offered=self.offer();choice.choose(offered['choice_id'],'decline',now=self.now)
        self.publish(connected_channel_id='22',connection_source='astra',connected_session_id='native:1')
        self.assertIsNone(choice.offer(now=self.now))
        self.assertEqual(choice.offer(role='leave',now=self.now)['role'],'leave')

    def test_expired_unstarted_action_cannot_block_future_opportunities(self):
        result,_=self.queued();self.now+=61;self.publish()
        self.assertIsNone(choice.take_action('a'*32,self.snapshot,now=self.now))
        self.assertEqual(choice.view(now=self.now)['actions'][0]['status'],'cancelled')
        self.assertIsNotNone(choice.offer(now=self.now))

    def test_successor_archives_uncertain_claim_without_replay(self):
        action,_=self.claim();self.publish(instance_id='b'*32,pid=124)
        self.assertEqual(choice.view(now=self.now)['actions'][0]['status'],'abandoned')
        self.assertIsNone(choice.take_action('b'*32,self.snapshot,now=self.now))
        self.assertIsNotNone(choice.offer(now=self.now))
        self.assertFalse(choice.action_current(action['action_id'],'a'*32,now=self.now))

    def test_discovery_does_not_present_or_reserve_choice(self):
        offered=self.offer();again=choice.offer(now=self.now)
        self.assertEqual(offered['choice_id'],again['choice_id'])
        self.assertFalse(any(e['kind']=='presented' for e in self.events()))
        self.assertIsNone(choice.view(now=self.now)['pending']['presentation'])

    def test_no_action_presentation_suppresses_after_expiry_and_restart(self):
        offered=self.offer();choice.mark_presented(offered['choice_id'],'journal:1',now=self.now)
        self.assertIsNone(choice.offer(now=self.now));self.assertEqual(choice.view(now=self.now)['actions'],[])
        self.now+=61;self.publish();self.assertIsNone(choice.offer(now=self.now))
        self.assertIsNone(choice.view(now=self.now)['pending'])
        self.now+=119;self.publish();self.assertIsNotNone(choice.offer(now=self.now))
        self.assertFalse(any(e['kind']=='decided' for e in self.events()))

    def test_presented_choice_can_still_be_chosen_and_presentation_is_create_only(self):
        offered=self.offer();choice.mark_presented(offered['choice_id'],'journal:1',now=self.now)
        self.assertTrue(choice.mark_presented(offered['choice_id'],'journal:1',now=self.now)['duplicate'])
        with self.assertRaises(choice.ChoiceRefused):choice.mark_presented(offered['choice_id'],'journal:2',now=self.now)
        self.assertTrue(choice.choose(offered['choice_id'],'join',now=self.now)['accepted'])

    def test_existing_unreadable_store_bytes_are_preserved(self):
        path=self.folder/'voice-choice.sqlite3';path.write_bytes(b'not an sqlite book')
        before=path.read_bytes()
        with self.assertRaises(choice.ChoiceStateError):choice.publish(self.snapshot,now=self.now)
        with self.assertRaises(choice.ChoiceStateError):choice.view(now=self.now)
        self.assertEqual(path.read_bytes(),before)

    def test_invalid_nested_retained_snapshot_is_not_replaced(self):
        self.publish();path=self.folder/'voice-choice.sqlite3'
        with closing(sqlite3.connect(path)) as db, db:
            state=json.loads(db.execute('SELECT data FROM meta').fetchone()[0]);state['snapshot']['humans']='bad'
            raw=json.dumps(state);db.execute('UPDATE meta SET data=?',(raw,))
        with self.assertRaises(choice.ChoiceStateError):choice.publish(self.snapshot,now=self.now)
        with closing(sqlite3.connect(path)) as db:self.assertEqual(db.execute('SELECT data FROM meta').fetchone()[0],raw)


if __name__=='__main__':unittest.main()
