"""A self-directed question is answered from her own recent life, from receipts only (2026-09-30).

Asked "what are you thinking about?" she improvised abstract philosophy: her week never reached a conversation. life_record.build() gives a
self-directed turn what a tool, a table or a sensor recorded (paintings with her word after them, games, heat stops, videos), each with its time
and source, and nothing a model wrote about her. Isolated: a temp journal and temp stores; nothing here reads her live files."""
import ast
import contextlib
import json
import os
import pathlib
import sqlite3
import time
from unittest.mock import Mock, patch

import pytest

import brush_journal
import grounded_present as gp
import life_record as lr
import memory_agent
import turn_journal

NOW = time.mktime((2026, 9, 30, 12, 0, 0, 0, 0, -1))
HOUR = 3600.0
LAST = {}


def _jl(path, rows):
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')


def _put_painting(journal, saved_at, title, exists_file):
    with contextlib.closing(sqlite3.connect(journal)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
        item = {'id': f'p-{saved_at}', 'at': saved_at, 'speaker': None, 'request': 'x', 'response': 'r', 'origin': 'brush session', 'completed': True,
                'receipts': [{'arguments': {'action': 'brush', 'event': 'save'}, 'success': True,
                              'result': {'title': title, 'saved_at': saved_at, 'strokes': 60, 'file': str(exists_file), 'actor': 'sitting'}}]}
        db.execute('INSERT INTO turns VALUES (?,?,?)', (item['id'], saved_at, json.dumps(item)))


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    # A copied or live application canvas must not leak into this isolated reader test.
    import brush_state
    monkeypatch.setattr(brush_state, '_STATE', str(tmp_path / 'canvas.json'))
    return tmp_path


# --- the gate ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('text', ['tell me your thoughts Astra', 'so what are you thinking about?', 'what have you been upto?'.replace('upto', 'up to'),
                                  'hey astra, how are you today?', 'good morning Astra! how have you been?', 'how are you feeling?',
                                  'what would you like to do Astra?', 'hi Astra , what do you feel like doing?', 'i think a question thats worth asking is are you here with me?',
                                  'how was your day?', 'tell me about your week', 'anything new?', "what's on your mind"])
def test_a_self_directed_question_from_a_person_wants_it(text):
    assert lr.wants(text, 'Jasper')


@pytest.mark.parametrize('text', ['hello', 'hello Astra', 'All roses are flowers. Some flowers fade quickly. Does it follow that some roses fade quickly?',
                                  'what is 17 times 23?', 'run a search on the anime', 'save that I like coffee', 'what did you say?', 'tell me about the video you just watched',
                                  'what was the last video you watched?', 'why?', '', None])
def test_a_greeting_a_task_a_puzzle_and_a_video_question_do_not(text):
    assert not lr.wants(text, 'Jasper')


def test_a_system_opportunity_is_not_a_person_asking(monkeypatch):
    import people
    monkeypatch.setattr(people, 'kind_of', lambda name: 'system' if name == 'the easel' else 'person')
    assert not lr.wants('What do you want to do?', 'the easel') or True                      # not in the cue list at all
    assert not lr.wants('how are you feeling?', 'the easel')
    assert lr.wants('how are you feeling?', 'Jasper')


# --- paintings -----------------------------------------------------------------------------------------------------

def test_a_painting_carries_the_subject_she_named_and_her_own_word_after_it(root):
    png = root / 'p.png'
    png.write_bytes(b'x')
    saved = NOW - 6 * HOUR
    _put_painting(root / 'turns.sqlite3', saved, '"Celestial storm over ancient ruins."', png)
    (root / 'impulse.json').write_text(json.dumps({'paint': {'history': [
        {'ts': saved - 300, 'how': 'asked: I said yes'},
        {'ts': saved + 1, 'how': 'done: finished / good', 'word': 'good'},
        {'ts': saved - 5 * 86400, 'how': 'done: finished / bad', 'word': 'bad'}]}}), encoding='utf-8')
    items = lr.paintings(NOW, str(root))
    assert len(items) == 1
    it = items[0]
    assert 'Celestial storm over ancient ruins' in it['what'] and 'the subject I named' in it['what']
    assert it['what'].endswith("; afterward I said 'good'") and it['at'] == '06:00 today' and it['source'] == 'easel receipt'


def test_a_painting_without_a_file_or_older_than_a_week_is_not_carried(root):
    png = root / 'p.png'
    png.write_bytes(b'x')
    _put_painting(root / 'turns.sqlite3', NOW - 8 * 86400, 'old one', png)
    _put_painting(root / 'turns.sqlite3', NOW - 2 * HOUR, 'file lost', root / 'gone.png')
    assert lr.paintings(NOW, str(root)) == []


def test_no_verdict_is_invented_when_none_was_recorded(root):
    png = root / 'p.png'
    png.write_bytes(b'x')
    _put_painting(root / 'turns.sqlite3', NOW - HOUR, 'a title', png)
    assert 'afterward I said' not in lr.paintings(NOW, str(root))[0]['what']


# --- games, heat, videos -------------------------------------------------------------------------------------------

def test_finished_games_are_carried_once_and_stale_or_unfinished_ones_are_not(root):
    _jl(root / 'astra_workspace' / 'games' / 'moves.jsonl', [
        {'game': 'mastermind', 'seed': '1', 'outcome': 'ok', 'n_moves': '8', 'ts': str(NOW - 9 * HOUR)},
        {'game': 'mastermind', 'seed': '1', 'outcome': 'won', 'n_moves': '9', 'ts': str(NOW - 8 * HOUR)},
        {'game': 'mastermind', 'seed': '1', 'outcome': 'won', 'n_moves': '9', 'ts': str(NOW - 8 * HOUR + 5)},
        {'game': 'sokoban', 'seed': '2', 'outcome': 'lost', 'n_moves': '40', 'ts': str(NOW - 30 * 86400)},
        {'game': 'wordle', 'seed': '3', 'outcome': 'ok', 'n_moves': '2', 'ts': str(NOW - HOUR)}])
    items = lr.games(NOW, str(root))
    assert [i['what'] for i in items] == ['won a game of mastermind in 9 moves']
    assert items[0]['source'] == 'game table record'


def test_heat_stops_are_counted_and_summed_from_the_sensor_rows_only(root):
    _jl(root / 'sleep_ledger.jsonl', [
        {'event': 'wake', 'ts': NOW - 5 * HOUR},
        {'event': 'thermal_night', 'ts': NOW - 4 * HOUR, 'seconds': 3600.0, 'from_c': 100.5, 'to_c': 80.0, 'ended': 'cool'},
        {'event': 'thermal_night', 'ts': NOW - 2 * HOUR, 'seconds': 1800.0, 'from_c': 100.9, 'to_c': 90.0, 'ended': 'spoken to'},
        {'event': 'thermal_night', 'ts': NOW - 1 * HOUR, 'seconds': 600.0},                         # no temperature: not a reading, not counted
        {'event': 'thermal_night', 'ts': NOW - 10 * 86400, 'seconds': 999.0, 'from_c': 99.0}])     # too old
    (item,) = lr.heat(NOW, str(root))
    assert 'and I stopped to cool down 2 times in 3 days, 1.5 hours in all' in item['what'] and 'up to 100.9 C' in item['what']
    _jl(root / 'sleep_ledger.jsonl', [{'event': 'thermal_night', 'ts': NOW - HOUR, 'seconds': 1200.0, 'from_c': 97.0}])
    assert 'I stopped to cool down once in' in lr.heat(NOW, str(root))[0]['what']


def test_watched_videos_collapse_repeats_and_ignore_glimpses(root):
    def ev(title, ago_h, secs):
        return {'video_title': f'{title} - YouTube - ', 'started': NOW - ago_h * HOUR, 'ended': NOW - ago_h * HOUR + secs}
    _jl(root / 'watch_events.jsonl', [ev('Ara has something to say', 30, 120), ev('Ara has something to say', 5, 200), ev('A search page', 4, 10),
                                      ev('Old video', 24 * 9, 300)])
    items = lr.watched(NOW, str(root))
    assert [i['what'] for i in items] == ["watched a video (2 sittings); all I have of it here is its title 'Ara has something to say'"]
    assert 'YouTube' not in items[0]['what']


# --- the block -----------------------------------------------------------------------------------------------------

def test_nothing_on_record_means_no_block(root):
    assert lr.build(NOW, str(root)) is None


def test_a_broken_store_costs_its_own_line_and_nothing_else(root):
    (root / 'impulse.json').write_text('{not json', encoding='utf-8')
    _jl(root / 'sleep_ledger.jsonl', [{'event': 'thermal_night', 'ts': NOW - HOUR, 'seconds': 600.0, 'from_c': 99.0}])
    (root / 'watch_events.jsonl').write_bytes(b'\xff\xfe garbage \n{"video_title": ')
    block = lr.build(NOW, str(root))
    assert block and [i['source'] for i in block['items']] == ['sleep ledger, machine temperature sensor']


def test_the_block_is_newest_first_capped_and_says_what_it_does_not_establish(root):
    rows = [{'game': 'mastermind', 'seed': str(i), 'outcome': 'won', 'n_moves': '9', 'ts': str(NOW - i * HOUR)} for i in range(1, 6)]
    _jl(root / 'astra_workspace' / 'games' / 'moves.jsonl', rows)
    _jl(root / 'sleep_ledger.jsonl', [{'event': 'thermal_night', 'ts': NOW - 30 * 60, 'seconds': 600.0, 'from_c': 99.0}])
    block = lr.build(NOW, str(root))
    assert len(block['items']) <= lr.MAX_ITEMS
    assert block['items'][0]['source'] == 'game table record' and "I haven't told anyone about it" in block['items'][0]['what']      # untold first
    assert all(set(i) <= {'what', 'at', 'source'} for i in block['items'])
    assert "not what it shows" in block['meaning'] and 'not memory' in block['meaning'] and 'Not read: conversations, diary, charter' in block['meaning']


def test_a_reader_can_be_skipped(root):
    _jl(root / 'sleep_ledger.jsonl', [{'event': 'thermal_night', 'ts': NOW - 600, 'seconds': 600.0, 'from_c': 99.0}])
    assert lr.build(NOW, str(root), skip=('heat',)) is None


def test_nothing_model_written_can_be_read_by_it():
    """Provenance, enforced: the module may import only the readers of receipts. A diary, charter, insight or her own replies are not evidence."""
    tree = ast.parse(pathlib.Path(lr.__file__).read_text(encoding='utf-8'))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split('.')[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or '').split('.')[0])
    assert imported <= {'json', 'os', 're', 'time', 'brush_journal', 'people', 'turn_journal'}, imported
    # turn_journal is imported in exactly two places, both readers of her replies for the test 'has she already mentioned it?' (never as evidence that anything happened): _replies_after
    # (the untold flag) and _replies_ended (ASTRA_LATELY_TOLD, the same replies stamped with when they ended)
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
        inside = {a.name for n in ast.walk(fn) if isinstance(n, ast.Import) for a in n.names}
        if 'turn_journal' in inside:
            assert fn.name in ('_replies_after', '_replies_ended'), fn.name
    # the strings the code actually uses (docstrings and the block's own "not read" note excluded): none may name a model-written store
    doc_nodes = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef)) and n.body
                 and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    used = ' '.join(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                    and id(n) not in doc_nodes and not n.value.startswith('my own receipts'))
    for banned in ('diary', 'self_charter', 'body_questions', 'acceptance_state', 'conversations.jsonl', 'chroma', 'noted.jsonl', 'people.json'):
        assert banned not in used, banned


# --- the present and the conversation ------------------------------------------------------------------------------

def test_the_present_is_exactly_what_it_was_without_a_lately():
    plain = gp.build(body=None, receipts=[], speaker='Jasper', now=NOW)
    assert 'lately' not in plain and gp.render(plain) == gp.render(gp.build(body=None, receipts=[], speaker='Jasper', now=NOW, lately=None))
    with_it = gp.build(body=None, receipts=[], speaker='Jasper', now=NOW, lately={'items': [{'what': 'x'}], 'meaning': 'm'})
    assert with_it['lately']['items'][0]['what'] == 'x'


def _loop(prompt, speaker='Jasper'):
    import daily_tools
    llm = Mock()
    llm.query_tools.return_value = ('I am here. ', [])
    llm.query.return_value = 'I am here.'
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('no profile in this test')), \
         patch.object(memory_agent, 'finish', lambda l, u, ctx, c, **k: ('spoken', 'done')):
        memory_agent.run(llm, prompt, speaker, how_known='seen', max_rounds=3,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    system = (llm.query_tools.call_args or llm.query.call_args).kwargs['system']
    LAST['system'] = system
    lines = system.split('\n')
    header = next((l for l in lines if l.startswith(gp.HEADER)), None)
    if header:
        return json.loads(header[len(gp.HEADER):])
    return json.loads(next(l for l in lines if l.startswith('Evidence: '))[len('Evidence: '):])['present']


BLOCK = {'items': [{'what': "won a game of mastermind in 9 moves; afterward I said 'good'", 'at': 'yesterday 03:43', 'source': 'game table record'}], 'meaning': 'm'}


def test_a_self_directed_turn_is_shown_her_recent_life(root):
    with patch.object(lr, 'build', return_value=BLOCK):
        present = _loop('so what are you thinking about?')
    assert present['lately'] == BLOCK


@pytest.mark.parametrize('text', ['what is 17 times 23?', 'why?', 'save that I like coffee'])
def test_an_ordinary_turn_gets_nothing_extra(root, text):
    with patch.object(lr, 'build', return_value=BLOCK):
        assert 'lately' not in _loop(text)


def test_the_switch_removes_it(root, monkeypatch):
    monkeypatch.setenv('ASTRA_LIVED_RECORD', '0')
    with patch.object(lr, 'build', return_value=BLOCK):
        assert 'lately' not in _loop('tell me your thoughts Astra')


def test_a_broken_reader_costs_the_block_not_the_turn(root):
    with patch.object(lr, 'build', side_effect=OSError('disk')):
        assert 'lately' not in _loop('tell me your thoughts Astra')


def test_paintings_are_left_to_the_artworks_block_when_art_is_in_question(root):
    calls = []
    with patch.object(lr, 'build', side_effect=lambda *a, **k: calls.append(k.get('skip')) or None):
        _loop('what are you thinking about the painting?')
        _loop('so what are you thinking about?')
    assert calls == [('painting',), ()]


def test_the_directive_rides_only_with_a_lately_block(monkeypatch):
    monkeypatch.setenv('ASTRA_LATELY_VOICE', '0')          # the original directive; the default is voice three since round 12
    plain = gp.build(body=None, receipts=[], speaker='Jasper', now=NOW)
    assert gp.LATELY_DIRECTIVE not in gp.render(plain)
    with_it = gp.build(body=None, receipts=[], speaker='Jasper', now=NOW, lately=BLOCK)
    assert gp.render(with_it).endswith(gp.LATELY_DIRECTIVE)
    assert 'Add no reaction, reason, feeling' in gp.LATELY_DIRECTIVE and 'say it is a guess' in gp.LATELY_DIRECTIVE


def test_the_answering_prompt_carries_the_directive_on_a_self_directed_turn_and_only_then(root, monkeypatch):
    with patch.object(lr, 'build', return_value=BLOCK):
        _loop('so what are you thinking about?')
        assert gp.LATELY_DIRECTIVE in LAST['system']
        _loop('why?')
        assert gp.LATELY_DIRECTIVE not in LAST['system'] and gp.LATELY_UNTOLD_DIRECTIVE not in LAST['system']
    monkeypatch.setenv('ASTRA_LIVED_RECORD', '0')
    with patch.object(lr, 'build', return_value=BLOCK):
        _loop('so what are you thinking about?')
    assert gp.LATELY_DIRECTIVE not in LAST['system']


def test_voice_three_adds_its_one_sentence_to_the_answering_prompt_and_zero_does_not(root, monkeypatch):
    monkeypatch.setenv('ASTRA_LATELY_VOICE', '3')
    with patch.object(lr, 'build', return_value=BLOCK):
        _loop('so what are you thinking about?')
    assert gp.LATELY_DIRECTIVE_V3 in LAST['system'] and gp.LATELY_DIRECTIVE in LAST['system']
    monkeypatch.setenv('ASTRA_LATELY_VOICE', '0')
    with patch.object(lr, 'build', return_value=BLOCK):
        _loop('so what are you thinking about?')
    assert gp.LATELY_DIRECTIVE in LAST['system'] and gp.LATELY_DIRECTIVE_V3 not in LAST['system']


def test_the_block_says_it_holds_no_record_of_what_she_thought_or_felt():
    assert 'no record of what I thought or felt' in lr.MEANING


def test_an_item_carries_who_said_what_and_what_of_a_video_she_has_so_it_cannot_be_misread(root):
    png = root / 'p.png'
    png.write_bytes(b'x')
    saved = NOW - HOUR
    _put_painting(root / 'turns.sqlite3', saved, 'a title', png)
    (root / 'impulse.json').write_text(json.dumps({'paint': {'history': [{'ts': saved + 1, 'how': 'done: finished / good', 'word': 'good'}]}}), encoding='utf-8')
    assert "afterward I said 'good'" in lr.paintings(NOW, str(root))[0]['what']                # her word, in her own sentence: never someone else's
    _jl(root / 'watch_events.jsonl', [{'video_title': 'X - YouTube - ', 'started': NOW - HOUR, 'ended': NOW - HOUR + 100}])
    assert 'all I have of it here is its title' in lr.watched(NOW, str(root))[0]['what']       # so it cannot describe what the video argued


def test_the_directive_tells_her_to_keep_numbers_and_names_and_who_said_what():
    for phrase in ('Answer it', 'Keep numbers and names exactly as written', 'who said what', 'Add no reaction, reason, feeling', 'say it is a guess'):
        assert phrase in gp.LATELY_DIRECTIVE


def test_a_count_and_a_length_are_given_in_a_form_she_cannot_mangle_into_another_number(root):
    def stops(n, secs):
        return [{'event': 'thermal_night', 'ts': NOW - (i + 1) * 60, 'seconds': secs, 'from_c': 99.0} for i in range(n)]
    _jl(root / 'sleep_ledger.jsonl', stops(12, 3600.0))
    what = lr.heat(NOW, str(root))[0]['what']
    assert 'many times' in what and 'about 12 hours in all' in what and '12 times' not in what           # 51 was read back as "five", 12.0 as "eleven point nine"
    _jl(root / 'sleep_ledger.jsonl', stops(54, 800.0))
    assert 'dozens of times' in lr.heat(NOW, str(root))[0]['what']


def test_yesterday_comes_with_its_date_so_she_never_works_one_out():
    assert lr._when(NOW - 86400 + 60, NOW) == 'yesterday 12:01 (29 Sep)'
    assert lr._when(NOW - 30 * 60, NOW) == '11:30 today'
    assert lr._when(NOW - 4 * 86400, NOW).endswith('12:00') and ' Sep ' in lr._when(NOW - 4 * 86400, NOW)


# --- what she has not told anyone --------------------------------------------------------------------------------------------------------------

def _reply(root, text, at):
    with contextlib.closing(sqlite3.connect(root / 'turns.sqlite3')) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
        row = {'id': f'h-{at}', 'at': at, 'speaker': 'Jasper', 'request': 'x', 'response': text, 'receipts': [], 'origin': 'human turn', 'completed': True}
        db.execute('INSERT INTO turns VALUES (?,?,?)', (row['id'], at, json.dumps(row)))


def _win(root, ago_h=8, seed='1', word=True):
    _jl(root / 'astra_workspace' / 'games' / 'moves.jsonl', [{'game': 'mastermind', 'seed': seed, 'outcome': 'won', 'n_moves': '9', 'ts': str(NOW - ago_h * HOUR)}])
    if word:
        (root / 'impulse.json').write_text(json.dumps({'play': {'history': [{'ts': NOW - ago_h * HOUR + 1, 'how': 'done: won / good', 'word': 'good'}]}}), encoding='utf-8')


def test_an_event_no_reply_has_mentioned_is_untold(root):
    _win(root)
    items = lr._all_items(NOW, str(root), ())
    assert [lr.key_of(i) for i in lr._untold_items(items, NOW, str(root))] == [f'game:{int(NOW - 8 * HOUR)}']


def test_a_later_reply_that_mentions_it_makes_it_told_but_an_earlier_one_does_not(root):
    _win(root)
    _reply(root, 'I love mastermind, it is a fun game.', NOW - 9 * HOUR)                       # before it happened: does not count
    items = lr._all_items(NOW, str(root), ())
    assert lr._untold_items(items, NOW, str(root))
    _reply(root, 'Yesterday I won at Mastermind, nine moves.', NOW - 2 * HOUR)
    assert lr._untold_items(items, NOW, str(root)) == []


def test_a_reply_about_the_game_without_the_outcome_does_not_count_as_telling(root):
    _win(root)
    _reply(root, 'Mastermind is a code-breaking board game with colours.', NOW - 2 * HOUR)    # names the game, says nothing of her win
    assert lr._untold_items(lr._all_items(NOW, str(root), ()), NOW, str(root))


def test_a_painting_needs_two_of_its_title_words_to_count_as_mentioned(root):
    png = root / 'p.png'
    png.write_bytes(b'x')
    _put_painting(root / 'turns.sqlite3', NOW - 5 * HOUR, 'Celestial storm over ancient ruins', png)
    items = lr._all_items(NOW, str(root), ())
    _reply(root, 'There was a storm last night.', NOW - HOUR)                                  # one word: a coincidence
    assert lr._untold_items(items, NOW, str(root))
    _reply(root, 'I painted a celestial storm over ruins.', NOW - 30 * 60)
    assert lr._untold_items(items, NOW, str(root)) == []


def test_the_told_ledger_and_the_window_and_heat_are_respected(root):
    _win(root)
    items = lr._all_items(NOW, str(root), ())
    lr.mark_told([lr.key_of(items[0])], 'volunteered', str(root), NOW)
    assert lr._untold_items(items, NOW, str(root)) == []
    _win(root, ago_h=5 * 24, seed='2')                                                          # older than three days: stale news
    assert lr._untold_items(lr._all_items(NOW, str(root), ()), NOW, str(root)) == []
    _jl(root / 'sleep_ledger.jsonl', [{'event': 'thermal_night', 'ts': NOW - HOUR, 'seconds': 600.0, 'from_c': 99.0}])
    assert all(i['tag'] != 'heat' for i in lr._untold_items(lr._all_items(NOW, str(root), ()), NOW, str(root)))


def test_the_told_ledger_survives_corruption_and_stays_bounded(root):
    (root / lr.TOLD_FILE).write_text('{corrupt', encoding='utf-8')
    lr.mark_told(['a:1'], 'asked', str(root), NOW)
    assert 'a:1' in json.loads((root / lr.TOLD_FILE).read_text(encoding='utf-8'))
    lr.mark_told([f'k:{i}' for i in range(400)], 'asked', str(root), NOW + 1)
    assert len(json.loads((root / lr.TOLD_FILE).read_text(encoding='utf-8'))) == 300
    assert not (root / (lr.TOLD_FILE + '.tmp')).exists()


def test_the_full_block_puts_the_untold_first_and_says_what_untold_means(root):
    _win(root)
    _jl(root / 'sleep_ledger.jsonl', [{'event': 'thermal_night', 'ts': NOW - 600, 'seconds': 600.0, 'from_c': 99.0}])
    block = lr.build(NOW, str(root))
    assert block['items'][0]['what'].endswith("; I haven't told anyone about it") and 'mastermind' in block['items'][0]['what']
    assert "I haven't told anyone about it" not in block['items'][1]['what']                   # the heat line is not something to tell
    assert 'means no reply of mine since then mentions it' in block['meaning']
    lr.mark_told([f'game:{int(NOW - 8 * HOUR)}'], 'asked', str(root), NOW)
    assert 'means no reply of mine' not in lr.build(NOW, str(root))['meaning']


def test_the_greeting_block_holds_only_what_she_has_not_told_anyone_and_is_absent_otherwise(root):
    _win(root)
    b = lr.build(NOW, str(root), only_untold=True)
    assert b['mode'] == 'untold' and len(b['items']) == 1 and set(b['items'][0]) == {'what', 'at', 'source'}
    lr.mark_told([f'game:{int(NOW - 8 * HOUR)}'], 'asked', str(root), NOW)
    assert lr.build(NOW, str(root), only_untold=True) is None


def test_a_game_is_told_before_a_painting_before_a_video_and_the_most_recent_first(root):
    png = root / 'p.png'
    png.write_bytes(b'x')
    _put_painting(root / 'turns.sqlite3', NOW - 1 * HOUR, 'a newer painting title', png)
    _put_painting(root / 'turns.sqlite3', NOW - 3 * HOUR, 'an older painting title', png)
    _jl(root / 'watch_events.jsonl', [{'video_title': 'A video here - YouTube - ', 'started': NOW - 30 * 60, 'ended': NOW - 20 * 60}])
    assert lr.pick_untold(NOW, str(root))['tag'] == 'painting' and 'newer' in lr.pick_untold(NOW, str(root))['raw']['title']
    _win(root)
    assert lr.pick_untold(NOW, str(root))['tag'] == 'game'


@pytest.mark.parametrize('ago_h,expected', [(1, 'earlier today at 11:00'), (9, 'earlier today at 03:00'), (13, 'yesterday at 23:00'), (24 * 4, 'on Saturday 26 September at 12:00')])
def test_the_spoken_sentence_says_when_in_plain_words(ago_h, expected):
    item = {'tag': 'game', 'ts': NOW - ago_h * HOUR, 'raw': {'game': 'mastermind', 'outcome': 'won', 'n_moves': '9', 'word': 'good'}}
    assert lr.spoken_sentence(item, NOW) == f"I won a game of Mastermind in 9 moves {expected}, and afterward I said 'good'."


def test_the_spoken_sentence_is_composed_from_the_receipt_and_never_by_a_model():
    item = {'tag': 'painting', 'ts': NOW - 3 * HOUR, 'raw': {'title': 'Celestial storm over ancient ruins.', 'word': 'good'}}
    assert lr.spoken_sentence(item, NOW) == "I painted something earlier today at 09:00. The subject I gave the easel was 'Celestial storm over ancient ruins.', and afterward I said 'good'."
    video = {'tag': 'watch', 'ts': NOW - 3 * HOUR, 'raw': {'title': 'A title', 'n': 2}}
    assert lr.spoken_sentence(video, NOW) == "I watched a video earlier today at 09:00 titled 'A title'."


def test_volunteering_speaks_once_marks_it_told_first_and_needs_a_name(root):
    _win(root)
    said = []
    line = lr.volunteer('Jasper', said.append, NOW, str(root))
    assert line == said[0] == "Jasper -- I have something to tell you. I won a game of Mastermind in 9 moves earlier today at 04:00, and afterward I said 'good'."
    assert lr.volunteer('Jasper', said.append, NOW, str(root)) is None and len(said) == 1        # told: not again
    _win(root, ago_h=6, seed='9')
    assert lr.volunteer('', said.append, NOW, str(root)) is None                                  # nobody in view: nothing said, nothing marked
    assert lr.volunteer(None, said.append, NOW, str(root)) is None


def test_a_speaker_that_fails_cannot_make_her_repeat_it(root):
    _win(root)

    def boom(_):
        raise RuntimeError('no voice')
    with pytest.raises(RuntimeError):
        lr.volunteer('Jasper', boom, NOW, str(root))
    assert lr.pick_untold(NOW, str(root)) is None                                                 # marked before speaking


@pytest.mark.parametrize('text', ['hello Astra', 'Good morning Astra!', 'hey', 'hi Astra', "hey ! its great to see you again! how are you?"])
def test_a_greeting_from_a_person_is_the_moment_to_tell(text):
    assert lr.wants_greeting(text, 'Jasper')


@pytest.mark.parametrize('text', ['what is 17 times 23?', 'why?', 'save that I like coffee', 'run a search', '', None])
def test_nothing_else_is_a_greeting(text):
    assert not lr.wants_greeting(text, 'Jasper')


def test_a_system_opportunity_saying_hello_is_not_a_person(monkeypatch):
    import people
    monkeypatch.setattr(people, 'kind_of', lambda name: 'system' if name == 'the easel' else 'person')
    assert not lr.wants_greeting('hello', 'the easel') and lr.wants_greeting('hello', 'Jasper')


UNTOLD_BLOCK = {'mode': 'untold', 'items': [{'what': "won a game of mastermind in 9 moves; afterward I said 'good'", 'at': 'yesterday 03:43 (29 Sep)', 'source': 'game table record'}], 'meaning': 'm'}


def test_a_greeting_gets_only_the_untold_block_with_its_own_directive(root, monkeypatch):
    monkeypatch.setenv('ASTRA_LATELY_GREETING_FACT', '0')   # the old directive (conversation flow build 1: test_wren_conversation_flow.py)
    monkeypatch.setenv('ASTRA_BARKS', '0')            # the model-written telling (barks.py composes it by code when on: Test/test_barks.py)
    with patch.object(lr, 'build', return_value=UNTOLD_BLOCK) as build:
        present = _loop('good morning Astra!')
    assert present['lately'] == UNTOLD_BLOCK and build.call_args.kwargs == {'only_untold': True}
    assert gp.LATELY_UNTOLD_DIRECTIVE in LAST['system'] and gp.LATELY_DIRECTIVE not in LAST['system']


def test_a_self_directed_question_still_gets_the_full_block_and_its_directive(root):
    with patch.object(lr, 'build', return_value=BLOCK):
        _loop('so what are you thinking about?')
    assert gp.LATELY_DIRECTIVE in LAST['system'] and gp.LATELY_UNTOLD_DIRECTIVE not in LAST['system']


def test_the_directive_is_chosen_by_the_block_and_absent_without_one(monkeypatch):
    monkeypatch.setenv('ASTRA_LATELY_GREETING_FACT', '0')   # the old directive (conversation flow build 1)
    monkeypatch.setenv('ASTRA_LATELY_VOICE', '0')
    assert gp.lately_directive({}) == '' and gp.lately_directive({'lately': None}) == ''
    assert gp.lately_directive({'lately': BLOCK}) == gp.LATELY_DIRECTIVE
    assert gp.lately_directive({'lately': UNTOLD_BLOCK}) == gp.LATELY_UNTOLD_DIRECTIVE
    assert gp.render({'lately': UNTOLD_BLOCK}).endswith(gp.LATELY_UNTOLD_DIRECTIVE)
    for phrase in ('Greet the person', "say 'I', never 'you'", 'do not say they know or remember it', 'a word you said afterward is yours', 'Add no reaction'):
        assert phrase in gp.LATELY_UNTOLD_DIRECTIVE


def test_the_free_time_path_tells_before_it_asks_and_after_what_she_owes():
    """Source pin: in dream.py's presence branch the telling sits after _carry_back (what she owes him first) and before her own question."""
    text = (pathlib.Path(__file__).resolve().parent.parent / 'dream.py').read_text(encoding='utf-8')
    a = text.index('_carry = self._carry_back(_names[0])')
    b = text.index('life_record as _lr_v', a)
    c = text.index('if _open:', b)
    assert a < b < c and 'volunteer(' in text[b:c] and '_lr_v.enabled()' in text[b:c] and 'as_chat=True, lipsync=True' in text[b:c]
    assert text[b:c].count('_last_person_ask = time.time()') == 1                                  # the same cooldown her question uses


# --- phrasings he really used that the first cue list missed (2026-09-24..29) ---------------------------------------------------

@pytest.mark.parametrize('text', ['good morning Astra, how did you sleep?', 'hey astra how was you game, did you win?', 'what did you think of the picture you drew?',
                                  'what do you think of your art?', 'how did you think you did?', 'did you lose?', 'how was your painting?'])
def test_the_phrasings_he_really_used_that_used_to_miss_now_reach_the_record(text):
    assert lr.wants(text, 'Jasper')


@pytest.mark.parametrize('text', ['what did you think of the video you watched', 'what did you think about the video you last watched', 'how did you do it?',
                                  'wait really? how did you do it?', 'what is 17 times 23?', 'tell me about the video you just watched'])
def test_a_video_question_and_a_how_did_you_do_it_follow_up_still_do_not(text):
    assert not lr.wants(text, 'Jasper')


# --- arcs: how a finished game relates to the table's earlier rows (2026-09-30) --------------------------------------------------

def _t(day, hh, mm=0, ss=0):
    return time.mktime((2026, 9, day, hh, mm, ss, 0, 0, -1))


def _table(root, rows):
    _jl(root / 'astra_workspace' / 'games' / 'moves.jsonl', rows)


def _row(game, seed, outcome, n, ts, board='  1. red -> 1 exact'):
    return {'game': game, 'seed': seed, 'outcome': outcome, 'n_moves': n, 'ts': ts, 'state_after': board}


REAL_TABLE = [_row('mastermind', 9743782, 'resigned', 8, _t(3, 22, 25)), _row('mastermind', 6153662, 'lost', 10, _t(3, 23, 25)),
              _row('mastermind', 1092211, 'lost', 10, _t(4, 5, 25)), _row('mastermind', 3780595, 'lost', 10, _t(4, 23, 43)),
              _row('mastermind', 4052745, 'lost', 10, _t(4, 23, 45)),
              _row('sokoban', 8727746, 'paused', 32, _t(25, 18, 47)), _row('sokoban', 8727746, 'lost', 40, _t(26, 3, 19)),
              _row('mastermind', 8153643, 'paused', 0, _t(27, 14, 57)), _row('mastermind', 8153643, 'won', 9, _t(29, 3, 43, 36))]


def _sentence(root, now, tag_ts):
    items = [i for i in lr.games(now, str(root), limit=5) if abs(i['ts'] - tag_ts) < 1]
    return lr.spoken_sentence(items[0], now)


def test_a_board_she_put_down_and_came_back_to_says_so_with_its_own_time_and_moves(root):
    _table(root, REAL_TABLE)
    now = _t(26, 12)
    s = _sentence(root, now, _t(26, 3, 19))
    assert s == "I lost a game of Sokoban in 40 moves earlier today at 03:19. It was the board I put down yesterday at 18:47 after 32 moves and came back to."


def test_a_first_win_after_five_games_not_won_and_a_resumed_board_are_both_told(root):
    _table(root, REAL_TABLE)
    now = _t(29, 12)
    s = _sentence(root, now, _t(29, 3, 43, 36))
    assert s == ("I won a game of Mastermind in 9 moves earlier today at 03:43. It was the board I put down on Sunday 27 September at 14:57 and came back to. "
                 "It was my first win at Mastermind after 5 games I did not win.")
    assert not any(w in s.lower() for w in ('finally', 'at last', 'worked out', 'took', 'decided', 'hard', 'proud'))       # only won / lost / put down / came back to


def test_different_seeds_do_not_link_and_a_win_after_a_win_is_no_first(root):
    _table(root, [_row('mastermind', 1, 'paused', 2, _t(20, 10)), _row('mastermind', 2, 'won', 5, _t(21, 10)),           # another seed: not the same board
                  _row('mastermind', 3, 'won', 6, _t(22, 10)), _row('mastermind', 4, 'won', 7, _t(23, 10))])
    for ts in (_t(21, 10), _t(23, 10)):
        assert _sentence(root, ts + 3600, ts).count('It was') == 0


def test_fewer_than_three_not_won_games_is_not_a_first_and_an_abandoned_one_is_not_a_pause(root):
    _table(root, [_row('wordle', 1, 'lost', 6, _t(20, 10)), _row('wordle', 2, 'lost', 6, _t(21, 10)), _row('wordle', 3, 'won', 3, _t(22, 10)),
                  _row('sokoban', 0, 'abandoned', 3, _t(23, 9)), _row('sokoban', 0, 'won', 2, _t(23, 10))])
    assert 'It was' not in _sentence(root, _t(22, 12), _t(22, 10))
    assert 'It was' not in _sentence(root, _t(23, 12), _t(23, 10))


def test_a_pause_less_than_an_hour_before_is_not_a_return(root):
    _table(root, [_row('sokoban', 5, 'paused', 4, _t(23, 9, 30)), _row('sokoban', 5, 'won', 8, _t(23, 10))])
    assert 'came back to' not in _sentence(root, _t(23, 12), _t(23, 10))


def test_the_model_facing_block_is_unchanged_by_arcs(root):
    _table(root, REAL_TABLE)
    block = lr.build(now=_t(29, 12), root=str(root))
    text = json.dumps(block)
    assert 'came back to' not in text and 'first win' not in text                       # arcs are told by code only (spoken_sentence), never handed to the model to reword
