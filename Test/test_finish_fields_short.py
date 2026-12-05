"""ASTRA_FINISH_FIELDS_SHORT (20261020-2140): shorter finish paragraph, schema otherwise identical."""
import copy
import json

import solo_tool_fixes as stf


def _schema(monkeypatch, short):
    """update_activity as daily_tools builds it, finish paragraph re-applied with the switch on or off (no reload)."""
    import daily_tools
    base = copy.deepcopy(daily_tools.SCHEMA)
    for t in base:
        fn = t['function']
        if fn['name'] == 'update_activity':
            fn['description'] = fn['description'].replace(stf.FINISH_TEXT, '').replace(stf.FINISH_TEXT_SHORT, '')
    if short:
        monkeypatch.setenv('ASTRA_FINISH_FIELDS_SHORT', '1')
    else:
        monkeypatch.delenv('ASTRA_FINISH_FIELDS_SHORT', raising=False)
    return stf.finish_schema(base)


def _ua(schema):
    return next(t['function'] for t in schema if t['function']['name'] == 'update_activity')


def test_short_keeps_every_field_enum_and_required(monkeypatch):
    full, short = _ua(_schema(monkeypatch, False)), _ua(_schema(monkeypatch, True))
    assert json.dumps(full['parameters'], sort_keys=True) == json.dumps(short['parameters'], sort_keys=True)
    assert stf.FINISH_TEXT in full['description'] and stf.FINISH_TEXT_SHORT not in full['description']
    assert stf.FINISH_TEXT_SHORT in short['description'] and stf.FINISH_TEXT not in short['description']
    assert short['description'] == full['description'].replace(stf.FINISH_TEXT, stf.FINISH_TEXT_SHORT)
    assert len(stf.FINISH_TEXT_SHORT) < len(stf.FINISH_TEXT) / 2
    for word in ('identity', 'revision', 'outcome', 'notebook', 'verdict', 'evidence', '600'):
        assert word in stf.FINISH_TEXT_SHORT


def test_short_applies_once(monkeypatch):
    monkeypatch.setenv('ASTRA_FINISH_FIELDS_SHORT', '1')
    s = [{'type': 'function', 'function': {'name': 'update_activity', 'description': 'x', 'parameters': {'properties': {}}}}]
    stf.finish_schema(stf.finish_schema(s))
    assert s[0]['function']['description'] == 'x' + stf.FINISH_TEXT_SHORT


def test_off_is_the_full_paragraph(monkeypatch):
    monkeypatch.delenv('ASTRA_FINISH_FIELDS_SHORT', raising=False)
    s = [{'type': 'function', 'function': {'name': 'update_activity', 'description': 'x', 'parameters': {'properties': {}}}}]
    stf.finish_schema(s)
    assert s[0]['function']['description'] == 'x' + stf.FINISH_TEXT
