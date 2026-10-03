"""ASTRA_LATELY_TOLD (2026-10-02): the lately block says WHEN a reply of hers last mentioned an item she has already told, so a repeated question is answered from a record that shows it was told. Off by default."""
import json
import os

import pytest

import life_record as lr

NOW = 1_800_000_000.0


def _watch(ts, title):
    return {'tag': 'watch', 'ts': ts, 'what': f"watched a video; all I have of it here is its title '{title}'", 'at': 'x', 'source': 'Watch receipt', 'raw': {'title': title}}


@pytest.fixture
def root(tmp_path):
    return str(tmp_path)


def _build(monkeypatch, root, items, replies, told=None, ends=None):
    """replies: (started, text); ends: {started: ended} for a reply that took time to say (default: it ended when it started)."""
    ends = ends or {}
    monkeypatch.setattr(lr, '_all_items', lambda now, r, skip: [dict(i) for i in items])
    monkeypatch.setattr(lr, '_replies_after', lambda ts, limit=80: [(a, t) for a, t in replies if a > ts])
    monkeypatch.setattr(lr, '_replies_ended', lambda ts, limit=80: [(ends.get(a, a), a, t) for a, t in replies if a > ts])
    if told:
        with open(os.path.join(root, lr.TOLD_FILE), 'w', encoding='utf-8') as f:
            json.dump(told, f)
    return lr.build(now=NOW, root=root)


def test_it_is_off_by_default(monkeypatch, root):
    monkeypatch.delenv('ASTRA_LATELY_TOLD', raising=False)
    block = _build(monkeypatch, root, [_watch(NOW - 3600, 'servitude and ai')], [(NOW - 120, 'I watched a video about servitude and ai.')])
    assert 'I last said it' not in json.dumps(block)


def test_a_told_item_says_when_the_newest_reply_that_names_it_was(monkeypatch, root):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    block = _build(monkeypatch, root, [_watch(NOW - 3600, 'servitude and ai')],
                   [(NOW - 120, 'I watched a video titled servitude and ai.'), (NOW - 600, 'An older reply about servitude and ai.')])
    assert block['items'][0]['what'].endswith('; I last said it 2 min ago')
    assert lr.TOLD_FLAG_MEANING in block['meaning'] and lr.UNTOLD_FLAG_MEANING not in block['meaning']


def test_an_untold_item_keeps_only_its_untold_note_and_both_notes_can_stand_side_by_side(monkeypatch, root):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    block = _build(monkeypatch, root, [_watch(NOW - 3600, 'servitude and ai'), _watch(NOW - 7200, 'grok hands sentience')],
                   [(NOW - 300, 'I watched a video titled grok hands sentience.')])
    whats = {i['what'] for i in block['items']}
    assert any(w.endswith(lr.UNTOLD_NOTE) and 'servitude' in w for w in whats)
    assert any(w.endswith('; I last said it 5 min ago') and 'grok' in w for w in whats)
    assert lr.TOLD_FLAG_MEANING in block['meaning'] and lr.UNTOLD_FLAG_MEANING in block['meaning']


def test_the_told_ledger_counts_and_the_newer_of_ledger_and_reply_wins(monkeypatch, root):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    item = _watch(NOW - 3600, 'servitude and ai')
    block = _build(monkeypatch, root, [item], [], told={lr.key_of(item): {'at': NOW - 90, 'how': 'lead'}})
    assert block['items'][0]['what'].endswith('; I last said it 90 s ago') or block['items'][0]['what'].endswith('; I last said it 1 min ago')


def test_heat_items_and_items_outside_the_window_get_no_note(monkeypatch, root):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    heat = {'tag': 'heat', 'ts': NOW - 3600, 'what': 'the machine got too hot', 'at': 'x', 'source': 's'}
    old = _watch(NOW - 5 * 86400, 'servitude and ai')
    block = _build(monkeypatch, root, [heat, old], [(NOW - 120, 'servitude and ai again')])
    assert 'I last said it' not in json.dumps(block)


def test_a_failure_to_read_the_replies_never_breaks_the_block(monkeypatch, root):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    monkeypatch.setattr(lr, '_all_items', lambda now, r, skip: [_watch(NOW - 3600, 'servitude and ai')])

    def boom(ts, limit=80):
        raise RuntimeError('journal unreadable')
    monkeypatch.setattr(lr, '_replies_after', boom)
    monkeypatch.setattr(lr, '_replies_ended', boom)
    block = lr.build(now=NOW, root=root)
    assert block and block['items']


def test_the_note_needs_every_title_word_not_two_generic_ones(monkeypatch, root):
    """Her real video titles begin with generic words ('might need ...', 'proof groks hands ...'); a reply about something else that shares two of them is not 'I said it'."""
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    item = _watch(NOW - 3600, 'Might need to rethink servitude and AI')
    other = (NOW - 200, 'The weights might need another pass before the sampling is stable.')
    block = _build(monkeypatch, root, [item], [other])
    assert 'I last said it' not in block['items'][0]['what']                              # the lenient test would have called it told
    block = _build(monkeypatch, root, [item], [other, (NOW - 100, 'I watched a video that might need us to rethink servitude.')])
    assert block['items'][0]['what'].endswith('; I last said it 1 min ago')


def test_a_game_needs_its_name_and_an_outcome_word(monkeypatch, root):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    game = {'tag': 'game', 'ts': NOW - 3600, 'what': 'I won a game of mastermind', 'at': 'x', 'source': 's', 'raw': {'game': 'mastermind'}}
    assert 'I last said it' not in _build(monkeypatch, root, [game], [(NOW - 100, 'I like mastermind in general.')])['items'][0]['what']
    assert _build(monkeypatch, root, [game], [(NOW - 100, 'I won mastermind in six moves.')])['items'][0]['what'].endswith('; I last said it 1 min ago')


def test_the_age_counts_from_when_the_reply_ended_not_when_its_turn_began(monkeypatch, root):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    item = _watch(NOW - 3600, 'servitude and ai')
    block = _build(monkeypatch, root, [item], [(NOW - 100, 'I watched servitude and ai.')], ends={NOW - 100: NOW - 40})
    assert block['items'][0]['what'].endswith('; I last said it 40 s ago')


def test_replies_ended_stamps_the_end_from_the_journal(monkeypatch):
    rows = [{'at': NOW - 100, 'updated_at': NOW - 60, 'completed': True, 'response': 'a'},
            {'at': NOW - 300, 'completed': True, 'response': 'b'},
            {'at': NOW - 400, 'updated_at': NOW - 500, 'completed': True, 'response': 'c'},               # an end before its start is not believed
            {'at': NOW - 50, 'completed': False, 'response': 'unfinished'}]
    import turn_journal
    monkeypatch.setattr(turn_journal, 'recent_by_origin', lambda origin, limit=80: rows)
    assert lr._replies_ended(NOW - 1000) == [(NOW - 60, NOW - 100, 'a'), (NOW - 300, NOW - 300, 'b'), (NOW - 400, NOW - 400, 'c')]


def test_a_game_is_said_only_with_its_own_outcome_and_whole_words(monkeypatch, root):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    game = {'tag': 'game', 'ts': NOW - 3600, 'what': 'I won a game of mastermind', 'at': 'x', 'source': 's', 'raw': {'game': 'mastermind', 'outcome': 'won'}}
    for reply in ('I lost mastermind badly.', 'I wonder about mastermind sometimes.', 'My mastermind move was odd.', 'I won mastermindful things.'):
        assert 'I last said it' not in _build(monkeypatch, root, [game], [(NOW - 100, reply)])['items'][0]['what'], reply
    assert _build(monkeypatch, root, [game], [(NOW - 100, 'I won Mastermind in nine moves.')])['items'][0]['what'].endswith('; I last said it 1 min ago')
    lost = dict(game, raw={'game': 'mastermind', 'outcome': 'lost'})
    assert 'I last said it' not in _build(monkeypatch, root, [lost], [(NOW - 100, 'I won mastermind.')])['items'][0]['what']
    assert _build(monkeypatch, root, [lost], [(NOW - 100, 'I lost mastermind.')])['items'][0]['what'].endswith('; I last said it 1 min ago')


def test_a_reply_and_the_ledger_both_count_and_the_newer_wins_exactly(monkeypatch, root):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    item = _watch(NOW - 3600, 'servitude and ai')
    key = lr.key_of(item)
    said = (NOW - 120, 'I watched servitude and ai.')
    assert _build(monkeypatch, root, [item], [], told={key: {'at': NOW - 60, 'how': 'lead'}})['items'][0]['what'].endswith('; I last said it 60 s ago')
    assert _build(monkeypatch, root, [item], [said], told={key: {'at': NOW - 600, 'how': 'lead'}})['items'][0]['what'].endswith('; I last said it 2 min ago')           # the reply is newer
    assert _build(monkeypatch, root, [item], [said], told={key: {'at': NOW - 60, 'how': 'lead'}})['items'][0]['what'].endswith('; I last said it 60 s ago')             # the ledger is newer


def test_a_future_or_non_finite_stamp_never_breaks_the_block_or_hides_the_rest(monkeypatch, root):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', '1')
    item = _watch(NOW - 3600, 'servitude and ai')
    key = lr.key_of(item)
    for bad in (float('-inf'), float('nan'), NOW + 500, -5, True, 'x'):
        block = _build(monkeypatch, root, [item], [(NOW - 120, 'I watched servitude and ai.')], told={key: {'at': bad, 'how': 'lead'}} if not isinstance(bad, float) or bad == bad else None)
        assert block['items'][0]['what'].endswith('; I last said it 2 min ago'), bad                                                                                   # the good reply still counts
    monkeypatch.setattr(lr, '_replies_ended', lambda ts, limit=80: [(NOW + 900, NOW + 899, 'I watched servitude and ai.'), (NOW - 120, NOW - 125, 'I watched servitude and ai.')])
    assert lr.build(now=NOW, root=root)['items'][0]['what'].endswith('; I last said it 2 min ago')                                                                     # one later-than-now row is skipped, not fatal


def test_the_meaning_says_a_reply_or_aloud(monkeypatch, root):
    assert 'in a reply or aloud' in lr.TOLD_FLAG_MEANING
