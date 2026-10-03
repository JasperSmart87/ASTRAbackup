"""ASTRA_LATELY_VOICE (2026-10-01, PREDECLARATION_8): the directive that rides with her 'lately' block, and the shorter meaning in the block, behind a switch (0 = the original).

On his real self-directed questions the 8B read the original directive back ("Here is what present.lately records about your recent days, with when:"). The variant names no internal field and
lists no exclusions. Nothing in the block, the records or the cues changes, and no sentence is composed for her."""
import grounded_present as gp
import life_record

BLOCK = {'items': [{'what': "watched a video; all I have of it here is its title 'X'", 'at': 'Tue 29 Sep 21:05', 'source': 'Watch receipt'}], 'meaning': 'm'}


def test_voice_three_is_the_default_and_zero_is_the_original_directive(monkeypatch):
    monkeypatch.delenv('ASTRA_LATELY_VOICE', raising=False)
    assert gp.lately_directive({'lately': BLOCK}) == gp.LATELY_DIRECTIVE_V3          # default since round 12
    monkeypatch.setenv('ASTRA_LATELY_VOICE', '0')
    assert gp.lately_directive({'lately': BLOCK}) == gp.LATELY_DIRECTIVE
    assert 'present.lately' in gp.lately_directive({'lately': BLOCK})


def test_the_variant_names_no_internal_field_and_lists_no_exclusion(monkeypatch):
    for value in ('1', '2'):
        monkeypatch.setenv('ASTRA_LATELY_VOICE', value)
        text = gp.lately_directive({'lately': BLOCK})
        assert text == gp.LATELY_DIRECTIVE_V1
        assert 'present.' not in text and 'Add no' not in text and 'ordering' not in text and 'with when' not in text.lower().replace('with the day or time', '')
        assert 'first person' in text and 'friend' in text and 'guessing' in text


def test_the_untold_greeting_and_an_empty_block_are_not_touched(monkeypatch):
    monkeypatch.setenv('ASTRA_LATELY_VOICE', '1')
    assert gp.lately_directive({'lately': {'mode': 'untold', 'items': [{}]}}) == gp.LATELY_UNTOLD_DIRECTIVE
    assert gp.lately_directive({}) == '' and gp.lately_directive({'lately': None}) == ''


def test_the_render_carries_the_chosen_directive(monkeypatch):
    monkeypatch.setenv('ASTRA_LATELY_VOICE', '1')
    assert gp.render({'lately': BLOCK}).endswith(gp.LATELY_DIRECTIVE_V1)
    monkeypatch.setenv('ASTRA_LATELY_VOICE', '0')
    assert gp.render({'lately': BLOCK}).endswith(gp.LATELY_DIRECTIVE)


def test_the_short_meaning_only_in_arm_two_and_it_keeps_the_guard_that_matters(monkeypatch, tmp_path):
    assert 'I have no record of what I thought or felt' in life_record.MEANING_SHORT and "not what it shows" in life_record.MEANING_SHORT
    assert len(life_record.MEANING_SHORT) < len(life_record.MEANING)
    monkeypatch.setattr(life_record, '_all_items', lambda now, root, skip: [{'tag': 'watch', 'ts': 1.0, 'what': 'w', 'at': 'x', 'source': 's'}])
    monkeypatch.setattr(life_record, '_untold_items', lambda items, now, root: [])
    monkeypatch.setattr(life_record, '_strip', lambda item: None)
    for value, expect in (('0', life_record.MEANING), ('1', life_record.MEANING), ('2', life_record.MEANING_SHORT), ('3', life_record.MEANING)):
        monkeypatch.setenv('ASTRA_LATELY_VOICE', value)
        assert life_record.build(now=2.0, root=str(tmp_path))['meaning'] == expect


def test_voice_three_is_the_original_directive_plus_one_sentence_about_who_did_it(monkeypatch):
    monkeypatch.setenv('ASTRA_LATELY_VOICE', '3')
    text = gp.lately_directive({'lately': BLOCK})
    assert text == gp.LATELY_DIRECTIVE_V3 and text.startswith(gp.LATELY_DIRECTIVE)
    assert text[len(gp.LATELY_DIRECTIVE):].strip() == "These are records of what you did, not of what the person asking did: say 'I' for them, never 'you'."
    assert 'did none of it' not in text
    assert gp.render({'lately': BLOCK}).endswith(gp.LATELY_DIRECTIVE_V3)
    assert gp.lately_directive({'lately': {'mode': 'untold', 'items': [{}]}}) == gp.LATELY_UNTOLD_DIRECTIVE


def test_an_unknown_voice_value_falls_back_to_the_original(monkeypatch):
    monkeypatch.setenv('ASTRA_LATELY_VOICE', '9')
    assert gp.lately_directive({'lately': BLOCK}) == gp.LATELY_DIRECTIVE
