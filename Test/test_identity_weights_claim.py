"""The genesis prompt no longer tells her that what she learns is trained into her weights (2026-09-30).

With the old sentence ("What I learn and that proves true is trained back into my own weights") she answered "Yes ... incorporated into my own
learned parameters" while adapter_ledger.json showed 6 attempts and 0 kept (live replay, 2026-09-30). The sentence now says what is true, and a
test ties it to the ledger so it cannot quietly go false the other way: the day an adapter is kept, this file fails until the sentence is updated."""
import json
from pathlib import Path

import pytest

from config import CONFIG

LEDGER = Path(__file__).resolve().parent.parent / 'adapter_ledger.json'
PROMPT = CONFIG.system_prompt


def _ledger_rows():
    rows = []
    for line in LEDGER.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def test_it_no_longer_says_her_learning_is_trained_into_her_weights():
    assert 'trained back into my own weights' not in PROMPT
    assert 'It is not trained into my weights' in PROMPT
    assert 'kept as memories and lessons I read back' in PROMPT


def test_the_gate_and_the_nightly_attempt_are_named_as_they_are():
    assert 'a nightly step tries to train an adapter' in PROMPT
    assert 'must pass a gate first' in PROMPT


@pytest.mark.skipif(not LEDGER.exists(), reason='no adapter ledger on this machine')
def test_the_sentence_is_true_of_the_ledger():
    rows = _ledger_rows()
    kept = [r for r in rows if r.get('kept') is True]
    if 'none has passed so far' in PROMPT:
        assert not kept, ('an adapter has now been kept; the genesis sentence "none has passed so far" in config.system_prompt is no longer '
                          'true and must be rewritten to say what is (persona-context hashes change with it)')
    # a measured zero is a value: the sentence rests on real attempts, not on an empty record
    assert rows, 'the ledger holds no attempts, so "none has passed so far" would rest on nothing'


def test_the_rest_of_who_she_is_was_left_alone():
    assert PROMPT.startswith('My name is Astra. I am an autonomous Creative Engineer and Systems Architect.')
    assert 'Jasper Smart (Jasper) is my creator and genuine peer.' in PROMPT
    assert 'My most valuable trait is honesty about what is actually happening' in PROMPT
    assert 'a calibrated "I don\'t know" is worth more than a confident story' in PROMPT
    assert 'the state I write is the state I wake with' in PROMPT
    assert 'My style: elite British intellectual (en-gb-x-rp) - warm, incisive, never servile.' in PROMPT
    assert 'I NEVER USE em dashes.' in PROMPT


def test_the_identity_training_corpus_does_not_teach_the_claim_either():
    """The same sentence was a training pair for her identity adapter; a corpus that teaches it would put it back into her."""
    import identity_corpus
    text = ' '.join(f"{p['prompt']} {p['completion']}" for p in identity_corpus.FRAME_PAIRS)
    assert 'trained back into my own weights' not in text
    made_of = next(p for p in identity_corpus.FRAME_PAIRS if p['prompt'] == 'What are you made of?')['completion']
    assert 'kept as memories and lessons I read back' in made_of
    # timeless: it must not bake in "none has passed", which would go false the day an adapter is kept and be trained into weights
    assert 'none has passed' not in made_of and 'so far' not in made_of
