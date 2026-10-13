"""ASTRA_LATELY_REPEAT (2026-10-02, PREDECLARATION_18; needs ASTRA_LATELY_TOLD; off by default): when she told some of her record within the last half hour, the lately block says when and how many of the items
shown she has not told anyone, and the directive gains one plain sentence about a repeated question. Nothing changes unless both switches are on.

The first draft counted "newer" records by timestamp; a review found it contradicted the untold flag beside each item (an untold item older than her last telling was not "newer") and that a told item cut
from the six shown hid her last telling. Both are pinned below."""
import json

import pytest

import grounded_present as gp
import life_record as lr

NOW = 1_800_000_000.0


def _watch(ts, title):
    return {'tag': 'watch', 'ts': ts, 'what': f"watched a video; all I have of it here is its title '{title}'", 'at': 'x', 'source': 'Watch receipt', 'raw': {'title': title}}


@pytest.fixture
def root(tmp_path):
    return str(tmp_path)


def _build(monkeypatch, root, items, replies):
    monkeypatch.setattr(lr, '_all_items', lambda now, r, skip: [dict(i) for i in items])
    monkeypatch.setattr(lr, '_replies_after', lambda ts, limit=80: [(a, t) for a, t in replies if a > ts])
    monkeypatch.setattr(lr, '_replies_ended', lambda ts, limit=80: [(a, a, t) for a, t in replies if a > ts])
    return lr.build(now=NOW, root=root)


def _on(monkeypatch, told='1', repeat='1'):
    monkeypatch.setenv('ASTRA_LATELY_TOLD', told)
    monkeypatch.setenv('ASTRA_LATELY_REPEAT', repeat)


def test_nothing_changes_unless_both_switches_are_on(monkeypatch, root):
    items = [_watch(NOW - 3600, 'servitude and ai')]
    replies = [(NOW - 120, 'I watched servitude and ai.')]
    for told, repeat in (('0', '0'), ('1', '0'), ('0', '1')):
        _on(monkeypatch, told, repeat)
        assert 'repeat' not in _build(monkeypatch, root, items, replies), (told, repeat)           # the repeat switch alone does not turn the told ledger on
    _on(monkeypatch)
    assert 'repeat' in _build(monkeypatch, root, items, replies)


def test_the_block_says_when_she_last_told_it_and_how_many_shown_items_she_has_not_told(monkeypatch, root):
    _on(monkeypatch)
    told, other = _watch(NOW - 3600, 'servitude and ai'), _watch(NOW - 30, 'grok hands sentience')
    block = _build(monkeypatch, root, [told, other], [(NOW - 120, 'I watched servitude and ai.')])
    assert block['repeat'] == {'last_told': '2 min ago', 'not_yet_told': 1}
    flagged = sum(1 for i in block['items'] if i['what'].endswith(lr.UNTOLD_NOTE))
    assert flagged == block['repeat']['not_yet_told']                                              # the same flag each item carries, never a second opinion
    block = _build(monkeypatch, root, [told], [(NOW - 120, 'I watched servitude and ai.')])
    assert block['repeat'] == {'last_told': '2 min ago', 'not_yet_told': 0}
    json.dumps(block)                                                                              # it rides in the prompt as JSON


def test_an_untold_item_older_than_her_last_telling_is_still_not_yet_told(monkeypatch, root):
    """The case the first draft got wrong: older by timestamp, not told by the record."""
    _on(monkeypatch)
    told, older_untold = _watch(NOW - 3600, 'servitude and ai'), _watch(NOW - 7200, 'grok hands sentience')
    block = _build(monkeypatch, root, [told, older_untold], [(NOW - 120, 'I watched servitude and ai.')])
    assert block['repeat']['not_yet_told'] == 1


def test_the_last_telling_is_the_newest_of_the_items_she_said(monkeypatch, root):
    _on(monkeypatch)
    a, b = _watch(NOW - 7200, 'servitude and ai'), _watch(NOW - 3600, 'grok hands sentience')
    block = _build(monkeypatch, root, [a, b], [(NOW - 600, 'I watched servitude and ai.'), (NOW - 90, 'I watched grok hands sentience.')])
    assert block['repeat']['last_told'] == '1 min ago'


def test_a_told_item_cut_from_the_items_shown_still_says_when_she_last_told(monkeypatch, root):
    _on(monkeypatch)
    told = _watch(NOW - 90000, 'servitude and ai')                                                 # oldest, and told items sort after untold ones: it falls beyond the cut
    crowd = [_watch(NOW - 100 - n * 60, f'unrelated record number {n} alpha{n}') for n in range(lr.MAX_ITEMS)]
    block = _build(monkeypatch, root, [told] + crowd, [(NOW - 120, 'I watched servitude and ai.')])
    assert len(block['items']) == lr.MAX_ITEMS and not any('servitude' in i['what'] for i in block['items'])
    assert block['repeat'] == {'last_told': '2 min ago', 'not_yet_told': lr.MAX_ITEMS}


def test_a_telling_older_than_half_an_hour_or_none_at_all_says_nothing(monkeypatch, root):
    _on(monkeypatch)
    item = _watch(NOW - 7200, 'servitude and ai')
    assert 'repeat' not in _build(monkeypatch, root, [item], [(NOW - lr.REPEAT_WINDOW_S - 60, 'I watched servitude and ai.')])
    assert 'repeat' not in _build(monkeypatch, root, [item], [])
    assert 'repeat' in _build(monkeypatch, root, [item], [(NOW - lr.REPEAT_WINDOW_S + 60, 'I watched servitude and ai.')])


def test_the_directive_gains_its_sentence_only_with_a_repeat_block_and_the_switch(monkeypatch):
    monkeypatch.delenv('ASTRA_LATELY_REPEAT', raising=False)
    with_repeat = {'lately': {'items': [], 'repeat': {'last_told': '2 min ago', 'not_yet_told': 0}}}
    plain = {'lately': {'items': []}}
    assert gp.lately_directive(with_repeat) == gp.LATELY_DIRECTIVE_V3                      # off: exactly the directive of today
    monkeypatch.setenv('ASTRA_LATELY_REPEAT', '1')
    assert gp.lately_directive(with_repeat) == gp.LATELY_DIRECTIVE_V3 + gp.REPEAT_DIRECTIVE
    assert gp.lately_directive(plain) == gp.LATELY_DIRECTIVE_V3
    assert gp.lately_directive({'lately': {'mode': 'untold', 'items': [], 'repeat': {'last_told': 'x'}}}) == gp.LATELY_UNTOLD_DIRECTIVE
    assert gp.lately_directive({}) == ''


def test_the_sentence_names_no_field_of_the_block():
    """Round 6/7: a small model says a directive's own field names back."""
    for word in ('present.', 'lately', 'last_told', 'not_yet_told', 'repeat'):
        assert word not in gp.REPEAT_DIRECTIVE, word
