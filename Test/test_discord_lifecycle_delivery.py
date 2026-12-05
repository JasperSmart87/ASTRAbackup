"""Bridge shutdown and private delivery, using only fictional scratch state."""
from pathlib import Path
import json
import sys
import tempfile
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import astra_discord as bridge
import dialogue_context as routing
import discord_state as state


def drive(operation):
    try:
        operation.send(None)
    except StopIteration as done:
        return done.value
    finally:
        operation.close()
    raise AssertionError('fixture unexpectedly requested an event loop')


def scope(*, private=True, audience=('301',), channel='401'):
    return routing.normalize({'kind':'discord','channel_id':channel,
        'guild_id':'' if private else '201','private':private,
        'audience_ids':list(audience) if private else []})


class Fixture(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.addCleanup(patch.stopall)
        patch.object(state,'DIR',str(self.folder)).start()
        patch.object(state,'_cfg',side_effect=lambda key,default:default).start()
        patch.object(state,'_book',return_value={}).start()
        patch.object(bridge,'_log').start()
        patch.object(bridge.time,'time',return_value=2000.0).start()
        patch.object(state,'dm_on',return_value=True).start()
        patch.object(state,'_private_stop_problem',return_value='').start()
        patch.object(bridge,'_reply_reference',return_value='fictional reference').start()
        bridge._ACT_SENT.clear();bridge._DM_SENT.clear()
        state.set_channels([{'id':'101','name':'general','guild_id':'201'}])
        self.sent=[]
        async def send(text,**kwargs):
            self.sent.append((text,kwargs))
            return NS(id=800)
        self.channel=NS(id=401,recipient=NS(id=301),guild=None,send=send)
        self.public_channel=NS(id=101,guild=NS(id=201),send=send)
        self.client=NS(user=NS(id=999),get_channel=lambda cid:
            self.channel if cid==self.channel.id else self.public_channel if cid==101 else None)

    def inbox(self,*,private=True,audience=('301',),channel='401',identity='501'):
        route=scope(private=private,audience=audience,channel=channel)
        value={'id':identity,'channel_id':channel,'guild_id':route['guild_id'],
            'author_id':'301','author':'same display','channel':'DM' if private else 'general',
            'text':'fictional input','ts':1900.0,'is_dm':private,'audience_ids':list(audience),
            'dialogue_context':route}
        state.append_inbox(value)
        return route

    def reply(self,*,typed=True,private=True,audience=('301',),channel='401',timestamp=1900):
        route=self.inbox(private=private,audience=audience,channel=channel)
        metadata={'channel_id':channel,'guild_id':route['guild_id']}
        if typed: metadata['dialogue_context']=route
        action=state._queue('reply','501','fictional reply',channel='DM' if private else 'general',**metadata)
        action['ts']=timestamp
        return action

    def failure(self,action):
        value=state.status_of([action['oid']])[action['oid']]
        self.assertEqual(value['status'],'failed',value)
        self.assertEqual(self.sent,[])
        return value['reason']


class DeliveryTest(Fixture):
    def test_legacy_private_reply_cannot_send_to_flat_public_channel(self):
        self.inbox()
        action=state._queue('reply','501','fictional private reply',channel='general',channel_id='101')
        drive(bridge.deliver(self.client,action))
        self.assertIn('routing disagrees',self.failure(action))

    def test_private_reply_respects_dm_off(self):
        action=self.reply()
        with patch.object(state,'dm_on',return_value=False):
            drive(bridge.deliver(self.client,action))
        self.assertIn('switched off',self.failure(action))

    def test_private_reply_refuses_long_downtime(self):
        action=self.reply(timestamp=1000)
        drive(bridge.deliver(self.client,action))
        self.assertIn('too long for a private message',self.failure(action))

    def test_current_private_group_audience_must_match(self):
        action=self.reply(audience=('301','302'))
        self.channel.recipients=[NS(id=301),NS(id=303)]
        del self.channel.recipient
        drive(bridge.deliver(self.client,action))
        self.assertIn('routing disagrees',self.failure(action))

    def test_matching_legacy_private_reply_remains_usable(self):
        action=self.reply(typed=False)
        drive(bridge.deliver(self.client,action))
        self.assertEqual(len(self.sent),1)
        self.assertEqual(state.status_of([action['oid']])[action['oid']]['status'],'sent')

    def test_matching_typed_public_reply_remains_usable(self):
        action=self.reply(private=False,channel='101')
        self.channel.id=101;self.channel.guild=NS(id=201)
        drive(bridge.deliver(self.client,action))
        self.assertEqual(len(self.sent),1)

    def test_legacy_short_target_is_not_delivery_proof(self):
        action=self.reply(typed=False)
        action['target']='01'
        drive(bridge.deliver(self.client,action))
        self.assertIn('routing disagrees',self.failure(action))

    def test_legacy_flat_mismatch_is_not_credited_to_private_scope(self):
        action=self.reply(typed=False)
        action['channel_id']='101'
        self.assertFalse(state._action_in_context(action,scope()))

    def test_private_reply_freshness_and_off_rechecked_after_lookup(self):
        for changed in ('clock','off','stop'):
            with self.subTest(changed=changed):
                action=self.reply()
                self.client.get_channel=lambda cid:None
                async def fetch(cid):
                    if changed=='clock': bridge.time.time.return_value=3000
                    if changed=='off': state.dm_on.return_value=False
                    if changed=='stop': state._private_stop_problem.return_value='asked me to stop'
                    return self.channel
                self.client.fetch_channel=fetch
                drive(bridge.deliver(self.client,action))
                self.failure(action)
                bridge.time.time.return_value=2000
                state.dm_on.return_value=True;state._private_stop_problem.return_value=''

    def test_private_reply_invalid_or_future_time_refuses(self):
        for value in (True,float('nan'),float('inf'),-1,2001,'not a time'):
            with self.subTest(value=value):
                action=self.reply(timestamp=value)
                drive(bridge.deliver(self.client,action))
                self.assertIn('private message',self.failure(action))

    def test_private_group_optout_applies_to_every_recipient(self):
        action=self.reply(audience=('301','302'))
        self.channel.recipients=[NS(id=301),NS(id=302)];del self.channel.recipient
        with patch.object(state,'_private_stop_problem',side_effect=lambda uid:'asked me to stop' if uid=='302' else ''):
            drive(bridge.deliver(self.client,action))
        self.assertIn('asked me to stop',self.failure(action))

    def test_private_dm_rechecks_age_after_user_lookup(self):
        action=state._queue('dm','301','fictional dm',channel='DM')
        self.client.get_user=lambda uid:None
        async def fetch(uid):
            bridge.time.time.return_value=3000
            return NS(id=uid,bot=False,send=self.channel.send)
        self.client.fetch_user=fetch
        drive(bridge.deliver(self.client,action))
        self.assertIn('too long for a private message',self.failure(action))

    def test_confirmed_delivery_repair_does_not_send_again(self):
        action=self.reply()
        bridge._ACT_SENT[action['oid']]='800'
        with patch.object(state,'dm_on',return_value=False):
            drive(bridge.deliver(self.client,action))
        self.assertEqual(self.sent,[])
        self.assertEqual(state.status_of([action['oid']])[action['oid']]['status'],'sent')


class ShutdownTest(Fixture):
    nonce='a'*32
    def beat(self,**changes):
        value={'pid':123,'ts':2000.0,'instance_id':self.nonce}
        value.update(changes)
        (self.folder/'bridge.json').write_text(json.dumps(value),encoding='utf-8')

    def test_fresh_exact_instance_consumes_only_once(self):
        self.beat()
        receipt=state.request_bridge_shutdown()
        self.assertTrue(receipt['requested'])
        self.assertEqual(receipt['instance_id'],self.nonce)
        self.assertTrue(state.take_bridge_shutdown(self.nonce,pid=123))
        self.assertFalse(state.take_bridge_shutdown(self.nonce,pid=123))

    def test_successor_and_pid_reuse_do_not_consume_request(self):
        self.beat();state.request_bridge_shutdown()
        self.assertFalse(state.take_bridge_shutdown('b'*32,pid=123))
        self.assertFalse(state.take_bridge_shutdown(self.nonce,pid=124))
        self.assertTrue(state.take_bridge_shutdown(self.nonce,pid=123))

    def test_old_legacy_missing_or_invalid_heartbeat_cannot_target(self):
        values=({'ts':1989},{'ts':2001},{'ts':True},{'ts':float('nan')},
                {'pid':True},{'pid':0},{'instance_id':''},{'instance_id':'../bridge'})
        self.assertFalse(state.request_bridge_shutdown()['requested'])
        for change in values:
            with self.subTest(change=change):
                self.beat(**change)
                self.assertFalse(state.request_bridge_shutdown()['requested'])

    def test_repeat_request_preserves_same_receipt_bytes(self):
        self.beat()
        first=state.request_bridge_shutdown()
        paths=list(self.folder.glob('bridge-stop-*.json'))
        self.assertEqual(len(paths),1)
        before=paths[0].read_bytes()
        again=state.request_bridge_shutdown()
        self.assertEqual(first,again)
        self.assertEqual(paths[0].read_bytes(),before)

    def test_expired_and_future_request_refuse_without_ack(self):
        self.beat();state.request_bridge_shutdown()
        request=next(self.folder.glob('bridge-stop-*.json'))
        value=json.loads(request.read_text())
        for timestamp in (1939,2001,True):
            value['ts']=timestamp;request.write_text(json.dumps(value),encoding='utf-8')
            with self.subTest(timestamp=timestamp):
                self.assertFalse(state.take_bridge_shutdown(self.nonce,pid=123))
        value['ts']=float('inf');request.write_text(json.dumps(value),encoding='utf-8')
        with self.assertRaises(state.DiscordStateError):
            state.take_bridge_shutdown(self.nonce,pid=123)
        self.assertEqual(list(self.folder.glob('*.ack.json')),[])

    def test_corrupt_request_preserved_and_cannot_stop(self):
        self.beat();state.request_bridge_shutdown()
        request=next(self.folder.glob('bridge-stop-*.json'))
        request.write_bytes(b'{"private content":')
        with self.assertRaises(state.DiscordStateError):
            state.take_bridge_shutdown(self.nonce,pid=123)
        self.assertEqual(request.read_bytes(),b'{"private content":')

    def test_watcher_closes_once_and_reconnect_never_resets(self):
        events=[]
        async def close(): events.append('closed')
        inbound=NS(stop=lambda:events.append('inbound stopped'))
        life=bridge._BridgeLifecycle(NS(close=close),inbound,self.nonce)
        with patch.object(state,'take_bridge_shutdown',return_value=True) as take:
            self.assertTrue(drive(life.check()))
            self.assertTrue(drive(life.check()))
            take.assert_called_once()
        self.assertEqual(events,['inbound stopped','closed'])

    def test_watcher_unreadable_request_logs_only_exception_class(self):
        async def close(): self.fail('unexpected close')
        life=bridge._BridgeLifecycle(NS(close=close),NS(stop=lambda:None),self.nonce)
        with patch.object(state,'take_bridge_shutdown',side_effect=state.DiscordStateError('secret content')):
            self.assertFalse(drive(life.check()))
        self.assertNotIn('secret',str(bridge._log.call_args))

    def test_prelogin_start_checks_shutdown_before_original_start(self):
        events=[]
        async def start(*args,**kwargs): events.append('login')
        async def close(): events.append('closed')
        client=NS(start=start,close=close)
        life=bridge._install_lifecycle(client,NS(stop=lambda:events.append('stop')),self.nonce)
        with patch.object(state,'take_bridge_shutdown',return_value=True):
            drive(client.start('fictional credential'))
        self.assertTrue(life.closing)
        self.assertEqual(events,['stop','closed'])

    def test_pump_checks_shutdown_before_reading_outbox(self):
        async def check(): return True
        with patch.object(state,'queued') as queued:
            drive(bridge.pump(NS(),lifecycle=NS(check=check)))
        queued.assert_not_called()

    def test_pending_lookup_cannot_send_after_shutdown_latches(self):
        action=self.reply()
        self.client.get_channel=lambda cid:None
        closing=[False]
        async def check(): return closing[0]
        async def fetch(cid):
            closing[0]=True
            return self.channel
        self.client.fetch_channel=fetch
        drive(bridge.deliver(self.client,action,lifecycle=NS(check=check)))
        self.assertEqual(self.sent,[])
        self.assertEqual(state.status_of([action['oid']])[action['oid']]['status'],'queued')

    def test_heartbeat_carries_lifetime_nonce_without_changing_legacy_signature(self):
        with patch.object(bridge,'_BRIDGE_INSTANCE',self.nonce):
            bridge.beat()
        self.assertEqual(json.loads((self.folder/'bridge.json').read_text())['instance_id'],self.nonce)

    def test_idle_watcher_checks_without_gateway_ready(self):
        events=[]
        async def close(): events.append('closed')
        async def sleep(seconds): events.append(seconds)
        life=bridge._BridgeLifecycle(NS(close=close),NS(stop=lambda:events.append('stop')),self.nonce)
        with patch.object(state,'take_bridge_shutdown',side_effect=[False,True]), \
             patch.object(bridge.asyncio,'sleep',side_effect=sleep):
            drive(life.run())
        self.assertEqual(events,[0.5,'stop','closed'])

    def test_start_installs_watcher_before_login_and_cleans_it_on_error(self):
        events=[]
        async def start(*args,**kwargs):
            events.append('login')
            raise ValueError('synthetic login failure')
        async def close(): events.append('closed')
        class Task:
            def done(self): return False
            def cancel(self): events.append('cancel')
        def create(operation):
            events.append('watcher');operation.close()
            return Task()
        async def gather(*args,**kwargs): events.append('gather')
        client=NS(start=start,close=close)
        life=bridge._install_lifecycle(client,NS(stop=lambda:events.append('stop')),self.nonce)
        with patch.object(state,'take_bridge_shutdown',return_value=False), \
             patch.object(bridge.asyncio,'create_task',side_effect=create), \
             patch.object(bridge.asyncio,'gather',side_effect=gather):
            with self.assertRaises(ValueError): drive(client.start('fictional credential'))
        self.assertTrue(life.closing)
        self.assertEqual(events,['watcher','login','stop','cancel','gather'])

    def test_gateway_completion_drains_closing_watcher_without_cancelling(self):
        events=[]
        class Task:
            def done(self): return False
            def cancel(self): raise AssertionError('SDK cleanup was cancelled')
        watcher=Task()
        async def start():
            life.closing=True  # Shutdown watcher has entered client.close.
            events.append('gateway returned')
        async def close(): pass
        def create(operation):
            operation.close()
            return watcher
        async def wait_for(operation,timeout):
            self.assertIs(operation,watcher)
            self.assertEqual(timeout,5.0)
            events.append('cleanup drained')
        client=NS(start=start,close=close)
        life=bridge._install_lifecycle(client,NS(stop=lambda:events.append('stop')),self.nonce)
        with patch.object(state,'take_bridge_shutdown',return_value=False), \
             patch.object(bridge.asyncio,'create_task',side_effect=create), \
             patch.object(bridge.asyncio,'shield',side_effect=lambda task:task), \
             patch.object(bridge.asyncio,'wait_for',side_effect=wait_for):
            drive(client.start())
        self.assertEqual(events,['gateway returned','stop','cleanup drained'])

    def test_bounded_close_drain_timeout_leaves_sdk_cleanup_uncancelled(self):
        class Task:
            def done(self): return False
            def cancel(self): raise AssertionError('SDK cleanup was cancelled')
        watcher=Task()
        async def start(): life.closing=True
        async def close(): pass
        def create(operation):
            operation.close()
            return watcher
        async def wait_for(operation,timeout):
            self.assertIs(operation,watcher)
            self.assertEqual(timeout,5.0)
            raise bridge.asyncio.TimeoutError()
        client=NS(start=start,close=close)
        life=bridge._install_lifecycle(client,NS(stop=lambda:None),self.nonce)
        with patch.object(state,'take_bridge_shutdown',return_value=False), \
             patch.object(bridge.asyncio,'create_task',side_effect=create), \
             patch.object(bridge.asyncio,'shield',side_effect=lambda task:task), \
             patch.object(bridge.asyncio,'wait_for',side_effect=wait_for):
            drive(client.start())
        self.assertTrue(life.closing)
        bridge._log.assert_called_with('bridge close still pending after bounded drain')

    def test_concurrent_publication_and_consumption_are_create_only(self):
        self.beat()
        # Independent process-like callers bypass the process RLock, while
        # exercising the real atomic hard-link/O_EXCL filesystem operations.
        class NoLock:
            def __enter__(self): pass
            def __exit__(self,*args): pass
        receipts=[];errors=[]
        def request():
            try: receipts.append(state.request_bridge_shutdown())
            except Exception as exc: errors.append(type(exc).__name__)
        with patch.object(state,'_LOCK',NoLock()):
            threads=[threading.Thread(target=request) for _ in range(8)]
            for thread in threads: thread.start()
            for thread in threads: thread.join(5)
        self.assertEqual(errors,[])
        self.assertEqual(len(receipts),8)
        self.assertTrue(all(row['requested'] for row in receipts))
        self.assertEqual(len({row['request_id'] for row in receipts}),1)
        consumed=[]
        def consume(): consumed.append(state.take_bridge_shutdown(self.nonce,pid=123))
        threads=[threading.Thread(target=consume) for _ in range(8)]
        for thread in threads: thread.start()
        for thread in threads: thread.join(5)
        self.assertEqual(sum(consumed),1)

    def test_combined_main_close_always_closes_client_after_voice_error(self):
        events=[]
        class Client:
            def __init__(self,**kwargs): pass
            def event(self,callback): return callback
            async def close(self): events.append('client closed')
            def run(self,*args,**kwargs):
                with self_test.assertRaises(ValueError): drive(self.close())
        class Thread:
            def __init__(self,*args,**kwargs): pass
            def start(self): pass
            def join(self,*args): pass
        async def voice_stop():
            events.append('voice shutdown')
            raise ValueError('synthetic voice failure')
        self_test=self
        inbound=NS(run=lambda:None,stop=lambda:events.append('inbound stopped'))
        sdk=NS(Client=Client,Intents=NS(default=lambda:NS()))
        with patch.dict(sys.modules,{'discord':sdk}), \
             patch.dict(bridge.os.environ,{'ASTRA_DISCORD':'1','ASTRA_DISCORD_TOKEN':'fictional'}), \
             patch.object(bridge.sys,'argv',['fixture']), \
             patch.object(bridge,'_try_lock',return_value=77),patch.object(bridge,'_unlock'), \
             patch.object(state,'bridge_beat',return_value={}),patch.object(state,'bridge_alive',return_value=False), \
             patch.object(bridge,'_channels',return_value=[]),patch.object(bridge,'open_log',return_value=''), \
             patch.object(bridge,'_build_inbound',return_value=inbound), \
             patch.object(bridge.threading,'Thread',Thread):
            self.assertEqual(bridge.main(voice_factory=lambda client:NS(shutdown=voice_stop)),0)
        self.assertEqual(events[:2],['voice shutdown','client closed'])
        self.assertIn('inbound stopped',events)


if __name__=='__main__': unittest.main()
