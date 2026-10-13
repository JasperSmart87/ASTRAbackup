"""Retained mirror and delivery failures, with scratch files and fake transports."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import io
import json
import threading
import time
from types import SimpleNamespace

import pytest

import discord_state as ds
import astra_discord as bridge


@pytest.fixture(autouse=True)
def mirror(tmp_path, monkeypatch):
    monkeypatch.setattr(ds, 'DIR', str(tmp_path / 'discord'))
    monkeypatch.setenv('ASTRA_DISCORD', '1')
    monkeypatch.setattr(ds, '_cfg', lambda key, default: default)
    monkeypatch.setattr(bridge, '_log', lambda text: None)
    return tmp_path / 'discord'


def message(i=1, **extra):
    row = dict(id=str(i), channel='general', channel_id='777', author='Fixture',
               author_id='42', text='hello', ts=time.time(), is_dm=False)
    row.update(extra)
    ds.append_inbox(row)
    return row


@pytest.mark.parametrize('filename,reader', [('inbox.jsonl', ds.inbox), ('outbox.jsonl', ds.queued)])
@pytest.mark.parametrize('bad', ['{"broken":', '[]', '{"ts": NaN}'])
def test_corrupt_retained_rows_are_visible_and_cannot_replay(mirror, filename, reader, bad):
    mirror.mkdir()
    (mirror / filename).write_text(bad + '\n', encoding='utf-8')
    with pytest.raises(RuntimeError, match=filename.replace('.', r'\.')):
        reader()


def test_corrupt_watermarks_cannot_be_overwritten(mirror):
    mirror.mkdir()
    path = mirror / 'seen.json'
    before = '{"general":'
    path.write_text(before, encoding='utf-8')
    with pytest.raises(RuntimeError, match='seen'):
        ds.mark_seen('general', time.time())
    assert path.read_text(encoding='utf-8') == before


@pytest.mark.parametrize('value', [True, float('nan'), float('inf'), -1, 'yesterday'])
def test_invalid_watermarks_do_not_claim_messages_were_read(mirror, value):
    mirror.mkdir()
    (mirror / 'seen.json').write_text(json.dumps({'general': value}), encoding='utf-8')
    with pytest.raises(RuntimeError, match='seen'):
        ds.seen()


def test_unreadable_state_is_not_missing_state(monkeypatch):
    monkeypatch.setattr(io, 'open', lambda *args, **kwargs: (_ for _ in ()).throw(PermissionError('fixture')))
    with pytest.raises(RuntimeError, match='inbox'):
        ds.inbox()


def test_missing_state_is_an_empty_new_mirror():
    assert ds.inbox() == [] and ds.queued() == [] and ds.seen() == {}


def test_damaged_terminal_record_never_reveals_older_queued_act(mirror):
    ds.set_channels([dict(id='777', name='general')])
    ds.post('general', 'one')
    with (mirror / 'outbox.jsonl').open('a', encoding='utf-8') as fh:
        fh.write('{"status":"sent",')
    with pytest.raises(RuntimeError):
        ds.queued()


def test_unterminated_valid_jsonl_row_gets_a_separator(mirror):
    mirror.mkdir()
    path = mirror / 'inbox.jsonl'
    path.write_text(json.dumps(dict(id='1', text='first', ts=1)), encoding='utf-8')
    message(2)
    assert [r['id'] for r in ds.inbox()] == ['1', '2']


def test_partial_jsonl_tail_is_preserved_instead_of_appended_to(mirror):
    mirror.mkdir()
    path = mirror / 'inbox.jsonl'
    before = '{"id":"1"'
    path.write_text(before, encoding='utf-8')
    with pytest.raises(RuntimeError):
        message(2)
    assert path.read_text(encoding='utf-8') == before


def test_dashboard_reports_unknown_counts_for_damaged_state(mirror):
    mirror.mkdir()
    (mirror / 'outbox.jsonl').write_text('{', encoding='utf-8')
    result = ds.summary()
    assert 'outbox.jsonl' in result['state_error']
    assert result['new'] is None and result['queued'] is None and result['seen_total'] is None


def test_repeated_sent_marks_keep_payload_and_count_one_act():
    ds.set_channels([dict(id='777', name='general')])
    ds.post('general', 'one')
    row = ds.queued()[0]
    ds.mark(row['oid'], 'sent', sent_id='999')
    ds.mark(row['oid'], 'sent', sent_id='999')
    latest = ds.status_of([row['oid']])[row['oid']]
    assert latest['text'] == 'one' and latest['sent_id'] == '999'
    assert ds.outbox()[-1]['text'] == 'one'
    assert ds._posts_last_hour() == 1


def test_historical_partial_receipt_keeps_original_act_identity():
    row = message()
    ds.reply(row['id'], 'one')
    oid = ds.queued()[0]['oid']
    ds._append_jsonl(ds._p('outbox.jsonl'), dict(oid=oid, status='sent', ts=time.time()))
    assert ds.queued() == [] and ds.answered_ids() == {row['id']}
    assert any('one' in line for _, line in ds.own_lines('general'))
    assert ds._posts_last_hour() == 1


def test_ambiguous_channel_name_cannot_pick_a_different_servers_channel():
    ds.set_channels([dict(id='777', name='general'), dict(id='888', name='general')])
    assert 'more than one channel' in ds.post('general', 'one')
    assert ds.queued() == []
    assert 'queued' in ds.post('888', 'two')
    assert ds.queued()[0]['channel_id'] == '888'


def test_sent_act_cannot_be_relabeled_as_failed():
    ds.set_channels([dict(id='777', name='general')])
    ds.post('general', 'one')
    oid = ds.queued()[0]['oid']
    ds.mark(oid, 'sent')
    with pytest.raises(ValueError):
        ds.mark(oid, 'failed', 'late storage error')
    assert ds.status_of([oid])[oid]['status'] == 'sent'


def test_reply_and_post_share_one_atomic_cap(monkeypatch):
    row = message()
    ds.set_channels([dict(id='777', name='general')])
    monkeypatch.setattr(ds, '_cfg', lambda key, default: 1 if key == 'max_posts_per_hour' else default)
    original = ds._posts_last_hour
    def slow():
        result = original()
        time.sleep(.04)
        return result
    monkeypatch.setattr(ds, '_posts_last_hour', slow)
    barrier = threading.Barrier(2)
    def call(fn):
        barrier.wait(timeout=2)
        return fn()
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(call, lambda: ds.reply(row['id'], 'reply'))
        b = pool.submit(call, lambda: ds.post('general', 'post'))
        results = [a.result(timeout=3), b.result(timeout=3)]
    assert len(ds.queued()) == 1
    assert sum('cap' in r for r in results) == 1


def test_page_beyond_oldest_does_not_wrap_to_a_newer_page():
    for i in range(4):
        message(i + 1)
    assert 'nothing that far back' in ds.page('general', offset=5)


def test_deferred_reads_keep_exact_same_timestamp_dm_ids(mirror):
    first = message(1, ts=10, channel='DM', is_dm=True, author_id='42')
    second = message(2, ts=10, channel='DM', is_dm=True, author_id='43')
    report = ds.new_text(limit=1, mark=False)
    assert isinstance(report, str) and report.shown_ids == (first['id'],)
    assert len(ds.new_messages()) == 2
    assert not (mirror / 'read_ids.json').exists()
    ds.mark_read_ids(report.shown_ids)
    assert [r['id'] for r in ds.new_messages()] == [second['id']]


def test_failed_render_cannot_mark_unread_messages(monkeypatch, mirror):
    message()
    monkeypatch.setattr(ds, 'render', lambda rows: (_ for _ in ()).throw(RuntimeError('fixture renderer')))
    with pytest.raises(RuntimeError, match='renderer'): ds.new_text()
    assert len(ds.new_messages()) == 1 and not (mirror / 'read_ids.json').exists()


def test_exact_read_ids_preserve_legacy_watermark_bytes(mirror):
    message(1, ts=10)
    path = mirror / 'seen.json'
    before = '{ "old-channel" : 9 }\n'
    path.write_text(before, encoding='utf-8')
    ds.mark_read_ids(['1'])
    assert path.read_text(encoding='utf-8') == before
    assert ds.summary()['read_tracking']['legacy_channel_watermarks'] is True


def test_unknown_ids_do_not_invent_read_evidence(mirror):
    message()
    with pytest.raises(ValueError): ds.mark_read_ids(['unknown'])
    assert not (mirror / 'read_ids.json').exists()


def test_damaged_exact_read_evidence_is_not_reset(mirror):
    message()
    path = mirror / 'read_ids.json'
    path.write_text('{', encoding='utf-8')
    with pytest.raises(RuntimeError, match='read_ids'): ds.mark_read_ids(['1'])
    assert path.read_text(encoding='utf-8') == '{'


def test_delayed_new_ids_are_not_hidden_by_legacy_dm_watermark(mirror):
    message(1, ts=10, channel='DM', is_dm=True)
    ds.mark_seen('DM', 10)
    before = (mirror / 'seen.json').read_bytes()
    message(2, ts=10, channel='DM', is_dm=True, author_id='43')
    message(3, ts=9, channel='DM', is_dm=True, author_id='44')
    assert [r['id'] for r in ds.new_messages()] == ['3', '2']
    assert ds._read_ids() == set()
    scope = json.loads((mirror / 'legacy_read_scope.json').read_text(encoding='utf-8'))
    assert scope == dict(mode='legacy_channel_estimate', message_ids=['1'])
    assert (mirror / 'seen.json').read_bytes() == before


def test_deferred_report_never_freezes_legacy_estimates_as_a_read_side_effect(mirror):
    message(1, ts=10)
    (mirror / 'seen.json').write_text('{"general":10}', encoding='utf-8')
    report = ds.new_text(mark=False)
    assert report.shown_ids == ('1',)
    assert not (mirror / 'legacy_read_scope.json').exists()
    assert not (mirror / 'read_ids.json').exists()


def test_concurrent_migration_cannot_replace_an_earlier_legacy_scope(mirror):
    path = mirror / 'legacy_read_scope.json'
    first = dict(mode='legacy_channel_estimate', message_ids=['old'])
    ds._write_json_once(str(path), first)
    ds._write_json_once(str(path), dict(mode='legacy_channel_estimate', message_ids=['old', 'late']))
    assert json.loads(path.read_text(encoding='utf-8')) == first
    assert list(mirror.glob('*.tmp')) == []


@pytest.mark.parametrize('kind', ['reply', 'post', 'react'])
def test_successful_transport_is_not_failed_or_repeated_when_receipt_write_fails(monkeypatch, kind):
    row = dict(oid='fixture-' + kind, kind=kind, channel_id='777', channel='general', target='1', text='hi')
    calls, marks = [], []
    class Channel:
        async def send(self, *args, **kwargs):
            calls.append('send'); return SimpleNamespace(id='88')
        async def fetch_message(self, target): return self
        async def add_reaction(self, text): calls.append('react')
    client = SimpleNamespace(get_channel=lambda cid: Channel())
    def broken_mark(oid, status, *args, **kwargs):
        marks.append(status)
        raise OSError('fixture receipt write failure')
    monkeypatch.setattr(ds, 'mark', broken_mark)
    if hasattr(bridge, '_ACT_SENT'):
        bridge._ACT_SENT.pop(row['oid'], None)
    async def run():
        await bridge.deliver(client, row)
        await bridge.deliver(client, row)
    asyncio.run(run())
    assert len(calls) == 1 and 'failed' not in marks and marks.count('sent') >= 2


def test_pump_recovers_after_visible_state_error(monkeypatch):
    attempts, delivered = [], []
    def queued():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError('fixture unreadable outbox')
        return [dict(oid='repaired')]
    async def deliver(client, row): delivered.append(row['oid'])
    async def pause(delay):
        if len(attempts) >= 2: raise asyncio.CancelledError()
    monkeypatch.setattr(ds, 'queued', queued)
    monkeypatch.setattr(bridge, 'deliver', deliver)
    monkeypatch.setattr(bridge.asyncio, 'sleep', pause)
    with pytest.raises(asyncio.CancelledError): asyncio.run(bridge.pump(None))
    assert delivered == ['repaired']


def test_newer_stop_request_blocks_reply_to_an_older_private_message():
    older = message(1, is_dm=True, channel='DM', ts=time.time() - 60)
    message(2, is_dm=True, channel='DM', text='please stop messaging me')
    assert 'stop' in ds.reply(older['id'], 'one more thought').lower()
    assert ds.queued() == []


@pytest.mark.parametrize('kind', ['dm', 'reply'])
def test_withdrawal_during_user_or_channel_lookup_prevents_private_send(monkeypatch, kind):
    message(1, is_dm=True, channel='DM', ts=time.time() - 60)
    row = ds._queue(kind, '42' if kind == 'dm' else '1', 'one more thought', channel='DM',
                    channel_id='' if kind == 'dm' else '777')
    calls = []
    class Destination:
        bot = False
        async def send(self, *args, **kwargs): calls.append('send'); return SimpleNamespace(id='99')
    async def fetch(target):
        message(2, is_dm=True, channel='DM', text='please stop messaging me')
        return Destination()
    client = SimpleNamespace(user=SimpleNamespace(id=999), get_user=lambda uid: None,
                             get_channel=lambda cid: None, fetch_user=fetch, fetch_channel=fetch)
    asyncio.run(bridge.deliver(client, row))
    assert calls == []
    result = ds.status_of([row['oid']])[row['oid']]
    assert result['status'] == 'failed' and 'stop' in result['reason'].lower()


def test_equal_timestamp_latest_stop_is_not_lost():
    stamp = time.time()
    message(1, is_dm=True, channel='DM', ts=stamp, text='hi Astra')
    message(2, is_dm=True, channel='DM', ts=stamp, text='please stop messaging me')
    assert 'stop' in ds._private_stop_problem('42').lower()


def test_private_off_switch_is_rechecked_after_awaited_lookup(monkeypatch):
    row = ds._queue('dm', '42', 'hi', channel='DM')
    calls = []
    class Destination:
        bot = False
        async def send(self, *args, **kwargs): calls.append('send')
    async def fetch(uid):
        monkeypatch.setenv('ASTRA_DISCORD_DM', '0')
        return Destination()
    client = SimpleNamespace(user=SimpleNamespace(id=999), get_user=lambda uid: None, fetch_user=fetch)
    asyncio.run(bridge.deliver(client, row))
    assert calls == [] and ds.status_of([row['oid']])[row['oid']]['status'] == 'failed'


def test_corrupt_answer_evidence_holds_inbound_without_a_brain_turn(mirror):
    row = message()
    path = mirror / 'outbox.jsonl'
    path.write_text('{', encoding='utf-8')
    now, calls = [time.time()], []
    inbound = bridge.Inbound(clock=lambda: now[0], post=lambda r: calls.append(r['id']) or dict(answered=True, queued=True),
                             mine=lambda: set(), log=lambda text: None)
    assert inbound.put(row, 'mention') == 'queued'
    inbound.step()
    assert calls == [] and inbound.pending_ids() == [row['id']]
    path.write_text('', encoding='utf-8')
    now[0] += bridge.ERROR_DELAYS_S[0]
    inbound.step()
    assert calls == [row['id']]


def test_settlement_timeout_uses_monotonic_clock(monkeypatch):
    stamps = iter([0.0, .3])
    monkeypatch.setattr(ds, 'time', SimpleNamespace(monotonic=lambda: next(stamps), sleep=lambda seconds: None))
    monkeypatch.setattr(ds, 'status_of', lambda ids: {'one': dict(status='queued')})
    assert ds.settled(['one'], timeout=.2) == {'one': dict(status='queued')}
