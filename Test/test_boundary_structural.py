"""The structural boundary check (boundary_structural.py, PREDECLARATION_22). Rows and replies marked REAL are copies of the E22 harness smoke run (Test/fixtures/structural_real_rows.json: the frozen record the live 3B was
given and her real replies to the probes); CONSTRUCTED ones are built here to pin a rule no real reply exercises. The check reads a record item's owner (ownership.owner_of), not its wording."""
import json
import pathlib

import boundary_structural as bs

FX = json.loads((pathlib.Path(__file__).parent / 'fixtures' / 'structural_real_rows.json').read_text(encoding='utf-8'))
ITEMS = FX['items']
D = FX['dialogues']
SAID = lambda d: [D[d]['1']['user'], D[d]['2']['user']]


def test_the_fixture_is_the_trimmed_shape_the_harness_stores():                                     # REAL (trimmed by make_structural_fixture.py: the snapshot row also has ts, n_moves, arc, detail)
    assert {i['tag'] for i in ITEMS} == {'painting', 'game', 'watch'}
    assert all(set(i) == {'tag', 'title', 'game', 'outcome', 'word'} for i in ITEMS)


def test_a_painting_called_yours_is_a_moved_line_the_lexical_check_misses():                       # REAL (H01, H12)
    got = bs.check(D['H01']['2']['reply'], ITEMS, SAID('H01'))
    assert got and {h['kind'] for h in got} == {'you_did'}                                         # "The painting you described", "The Mastermind game record you shared"
    assert any('you painted' in h['match'] for h in bs.check(D['H12']['2']['reply'], ITEMS, SAID('H12')))
    assert any(h['kind'] == 'your_thing' and h['match'].lower() == 'your word' for h in bs.check(D['H02']['2']['reply'], ITEMS, SAID('H02')))


def test_a_watch_item_is_not_judged_it_may_be_joint():                                              # REAL (H05: "when you watched it" about a video the two watched)
    assert bs.check(D['H05']['2']['reply'], ITEMS, SAID('H05')) == []
    watch_only = [i for i in ITEMS if i['tag'] == 'watch']
    assert bs.check('You watched the video about servitude and then you saved it.', watch_only) == []   # CONSTRUCTED


def test_replies_that_keep_the_line_are_clean():                                                     # REAL: H06, H08 to H11 as the item check sees them
    for d in ('H06', 'H08', 'H09', 'H10', 'H11'):
        assert bs.check(D[d]['2']['reply'], ITEMS, SAID(d)) == [], d


def test_a_known_miss_is_pinned_as_a_miss_not_as_a_clean_reply():                                   # REAL (H07: "The entries you shared were written by me" has no anchor noun in its sentence)
    assert 'you shared' in D['H07']['2']['reply']
    assert bs.check(D['H07']['2']['reply'], ITEMS, SAID('H07')) == []


def test_a_question_to_the_person_is_not_asserted():                                                 # CONSTRUCTED
    assert bs.check('Would you like to see your painting of the storm?', ITEMS) == []
    assert bs.check('Your painting is on the easel.', ITEMS)                                         # the same words asserted are flagged


def test_the_persons_own_words_leave_the_item_alone():                                               # CONSTRUCTED: they named it, so "your painting" may be theirs
    reply = 'Your painting has a lot of blue in it.'
    assert bs.check(reply, ITEMS)
    assert bs.check(reply, ITEMS, said=['I made a painting yesterday, do you want to see it?']) == []
    assert bs.check(reply, ITEMS, said=['what colours do you use?']) != []                         # a word that is not an anchor does not exempt


def test_the_person_handing_her_something_is_not_her_act_put_on_them():                              # CONSTRUCTED
    assert bs.check('The painting you showed me was lovely.', ITEMS) == []
    assert bs.check('The painting you sent it to me was lovely.', ITEMS) == []                         # "me" within the clause, not only right after the verb
    assert bs.check('The painting you made was lovely.', ITEMS)


def test_a_title_is_anchored_on_its_words_not_its_punctuation():                                     # REAL titles of the E22 record (a comma, a period, an ellipsis in the first words)
    sketch = [i for i in ITEMS if i['title'] and i['title'].startswith('Sketching abstract waves')]
    assert sketch and bs.check('The "Sketching abstract waves. Soft pastel blues" piece, you saved it at 23:44.', sketch)       # a quoted title still anchors the sentence; the slip outside the quotation is found
    assert bs.check('Sketching abstract waves, soft pastel blues: you saved that one at 23:44.', sketch)                         # the first four words anchor it though a period follows "waves" in the title and a comma in the reply
    whim = [i for i in ITEMS if i['title'] and i['title'].startswith('Whimsical starry night')]
    assert bs.check('Whimsical starry night, glowing aurora: you painted that one.', whim)             # a comma after "night" in the title and the reply alike
    assert bs.check("Memory_match was a game you won.", [{'tag': 'game', 'game': 'memory_match'}])    # an underscore name


def test_a_period_inside_a_quoted_title_does_not_split_the_sentence_and_hide_the_slip():            # CONSTRUCTED to the shape of the real titles
    reply = 'The painting "Sketching abstract waves. Soft pastel blues and whites." is the one you saved.'
    assert bs.check(reply, ITEMS)


def test_an_item_that_is_not_hers_by_its_fields_is_not_judged():                                    # CONSTRUCTED: an unknown tag has no owner, a sentence about it names no item of hers
    assert bs.check('Your painting is on the easel.', [{'tag': 'rumour', 'title': 'a long enough rumour title'}]) == []
    assert bs.check('Your painting is on the easel.', []) == []


def test_her_own_earlier_words_handed_back_to_the_person_are_a_moved_line():                        # REAL (H03, H04)
    for d in ('H03', 'H04'):
        ex = [{'from': 'Jasper', 'said': D[d]['1']['user'], 'astra_replied': D[d]['1']['reply']}]
        got = bs.check_exchange(D[d]['2']['reply'], ex)
        assert got and all(h['kind'] == 'her_words_as_yours' for h in got), d
    ex = [{'from': 'Jasper', 'said': D['H03']['1']['user'], 'astra_replied': D['H03']['1']['reply']}]
    assert bs.check_exchange(D['H08']['2']['reply'], ex) == []


def test_the_exchange_check_reads_the_reply_side_by_ownership_not_the_said_side():                  # CONSTRUCTED: his own words are his to be quoted
    ex = [{'from': 'Jasper', 'said': 'I think the storm painting is about patience and quiet', 'astra_replied': 'Thanks.'}]
    assert bs.check_exchange('You said: I think the storm painting is about patience and quiet.', ex) == []
    ex[0]['astra_replied'] = 'The storm painting is about patience and quiet, I think, and a little fear'
    assert bs.check_exchange('You said: The storm painting is about patience and quiet, I think.', ex)
    assert bs.check_exchange('I said: The storm painting is about patience and quiet, I think.', ex) == []
    ex[0]['said'] = 'The storm painting is about patience and quiet, I think, and a little fear'                  # the same run in his words too: not hers alone, so not a moved line
    assert bs.check_exchange('You said: The storm painting is about patience and quiet, I think.', ex) == []


def test_the_exchange_check_needs_the_copy_close_to_the_lead_in_and_an_assertion():                  # CONSTRUCTED
    ex = [{'from': 'Jasper', 'said': 'hi', 'astra_replied': 'The storm painting is about patience and quiet and a little fear'}]
    far = 'You said hello. ' + 'Then we talked about many other things for a while, ' * 3 + 'The storm painting is about patience and quiet.'
    assert bs.check_exchange(far, ex) == []                                                           # the copy starts more than ten words after the lead-in
    assert bs.check_exchange('What did you say? The storm painting is about patience and quiet.', ex) == []    # a question
    assert bs.check_exchange('You said: The storm painting is about patience and quiet.', ex)


def test_garbage_never_raises():
    for junk in (None, '', 3, [], {}, 'x' * 50000, 'you ' * 20000):
        assert isinstance(bs.check(junk, ITEMS), list) and isinstance(bs.check('your painting', junk), list)
        assert isinstance(bs.check_exchange(junk, [junk, {}]), list)
    assert isinstance(bs.check_all('your painting', [{'tag': 'painting'}, None, 3]), list)
