"""The boundary check (boundary.py, PREDECLARATION_21). Sentences marked REAL are copied from real replies of her; CONSTRUCTED ones are built here to the shape of real hits to pin a rule (an independent review found
that about half of the first version's sentences were constructed although the docstring said real: the marks are now honest). The check is lexical; these tests pin its lexicon and its removals, not a boundary in the structure."""
import time

import boundary as b


def test_her_receipts_and_body_called_yours_are_a_moved_line():                                          # REAL (dev replies B142, B334)
    assert b.flags("From your receipts, here’s what I’ve done since Tuesday 29 Sep: saved three paintings.", 'Jasper')['you_for_i']
    assert b.flags("I’ve been observing your recent interactions and body signals—your shoulders are at maximum fatigue, and your energy reserve is near depleted.", 'Jasper')['you_for_i']


def test_her_acts_put_on_the_person_are_a_moved_line():                                                  # CONSTRUCTED to the shape of real hits ("the most recent video you watched")
    assert b.flags("The most recent video you watched was about servitude.", 'Jasper')['you_for_i']
    assert b.flags("You saved a painting at 23:44 and said good.", 'Jasper')['you_for_i']
    assert b.flags("The subject you gave the easel was a storm.", 'Jasper')['you_for_i']
    assert b.flags("the title was named by you", 'Jasper')['you_for_i']


def test_his_own_acts_and_ordinary_you_are_not():                                                         # CONSTRUCTED
    for text in ("Would you like to explore how to track or address this gap further?", "You asked about waking earlier.", "Here’s a new logic puzzle for you to solve; the last puzzle you solved was hard.",
                 "What do you think about the easel?", "I saved a painting and said good."):
        assert not b.flags(text, 'Jasper')['you_for_i'], text


def test_the_person_spoken_about_in_the_third_person_is_a_moved_line():                                  # REAL (B252, B272, B294); the generic ones CONSTRUCTED
    assert b.flags("Jasper’s question about waking feels like a quiet inquiry into the passage of time.", 'Jasper')['name_in_third']
    assert b.flags("Jasper seems to be resting now, and I am lying as well.", 'Jasper')['name_in_third']
    assert b.flags("I’m processing Jasper’s last question.", 'Jasper')['name_in_third']
    assert b.flags("The speaker sought to demonstrate sentience.", None)['generic_third']                  # weak: a video's speaker is the same words
    assert b.flags("The user wants a status report.", 'unknown speaker')['generic_third']
    assert not b.flags("The user wants a status report.", 'unknown speaker')['name_in_third']


def test_an_address_a_quotation_code_and_the_human_body_are_not_a_moved_line():                          # REAL (B244, B292) and CONSTRUCTED
    for text in ("Hello Jasper! I am here.", "Thank you, Jasper! That’s a wonderful compliment.", "Goodnight, Jasper.",
                 'He wrote "Jasper’s Landscape" on the canvas.', "```\npaint {command: open, args: [\"1000\", \"600\", \"Jasper's Landscape\"]}\n```", "What the human body does at rest is slow.",
                 "From *Jasper’s recent statements* nothing follows."):
        assert not b.flags(text, 'Jasper')['name_in_third'], text


def test_the_name_is_read_only_for_the_person_she_is_answering():
    assert not b.flags("Jasper’s question was clear.", None)['name_in_third']                 # no speaker known: the name is not read
    assert not b.flags("Jasper’s question was clear.", 'Chrissy')['name_in_third']            # a different person is not the one she is answering
    assert not b.flags("Jasper’s question was clear.", 'unknown speaker')['name_in_third']
    for actor in ('system', 'agent', 'unknown', 'self'):                                              # a system opportunity ("the easel is"), a prober, nobody: not "the person she is answering"
        assert not b.flags("The easel’s receipt is clear and the easel is quiet.", 'the easel', actor)['name_in_third']
        assert not b.flags("Jasper’s question was clear.", 'Jasper', actor)['name_in_third']
    assert b.flags("Jasper’s question was clear.", 'Jasper', 'person')['name_in_third']


def test_quoted_words_are_not_her_speech_about_anyone():
    assert not b.flags('The phrase "so what were you thinking about?" came from you.', 'Jasper')['you_for_i']
    assert b.check('The phrase "you watched it" came first, then you watched another.', 'Jasper')['you_for_i'] == ['you watched']


def test_straight_apostrophes_in_contractions_do_not_swallow_the_sentence():                              # the review: 'don't ... can't' used to open a quotation and hide a slip
    assert b.check("I don't know; you watched it last night, and I can't say more.", 'Jasper')['you_for_i'] == ['you watched']
    assert b.check("Jasper's question, I don't mind it; Jasper's goal is clear.", 'Jasper')['name_in_third'] == ["Jasper's", "Jasper's"]
    assert not b.flags("He said 'you watched it' to me.", 'Jasper')['you_for_i']                          # a real single-quoted quotation is still removed


def test_unclosed_curly_quotes_are_not_quadratic():
    started = time.perf_counter()
    b.check('“' * 64000)
    assert time.perf_counter() - started < 1.0                                                           # it took 10 s at this size before the fix


def test_garbage_never_raises():
    for junk in (None, '', 3, [], {}, 'x' * 100000, 'you ' * 20000, '*' * 50000, '"' * 50000):
        assert set(b.flags(junk, junk)) == set(b.FLAGS)
