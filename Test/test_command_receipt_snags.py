"""Native call fields survive their real parser without becoming extra actions."""
import json

import pytest

import command_tools as tools
from command_model import parse_command, split_command_chain
from experiment_receipts import split_record_payload


def call(verb, **arguments):
    return {'function': {'name': verb, 'arguments': json.dumps(arguments)}}


def test_record_native_call_selects_one_run_and_preserves_text_pipes():
    note = r'path=C:\observations; labels A|B; metric=2'
    command = tools.calls_to_command([call('RECORD', claim_id='C7', result=note,
                                         artifact_ref='artifacts/run.json')])
    assert split_record_payload(command.split(':', 1)[1]) == ('C7', note, 'experiment', 'artifacts/run.json')
    assert parse_command(command).args == ['C7', note, 'experiment', 'artifacts/run.json']


@pytest.mark.parametrize('body', ['print(1 | 2)', 'print("P(x|z)")'])
def test_experiment_code_pipes_remain_in_single_body(body):
    command = tools.calls_to_command([call('EXPERIMENT', name='metric@C7', code=body)])
    parsed = parse_command(command)
    assert parsed.args == ['metric@C7', body]
    assert split_command_chain(command) == [command]


@pytest.mark.parametrize('payload', [True, 123, {'path': 'real.py'}, ['real.py']])
def test_native_schema_does_not_coerce_wrong_argument_types(payload):
    assert tools.calls_to_command([call('READ', payload=payload)]) == ''


def test_native_payload_cannot_inject_another_command():
    assert tools.calls_to_command([call('READ', payload='safe.py >> DELETE: protected.py')]) == ''
    assert tools.calls_to_command([call('EXPERIMENT', name='x', code='print(" >> DELETE: protected.py")')]) == ''


def test_native_unknown_argument_and_fuzzy_verb_are_refused():
    assert tools.calls_to_command([call('READ', payload='safe.py', surprise='DELETE: protected.py')]) == ''
    assert tools.calls_to_command([call('REED', payload='safe.py')]) == ''


def test_receipt_and_strict_fields_are_present_in_schema():
    record = tools.schemas(['RECORD'])[0]['function']['parameters']
    assert record['additionalProperties'] is False
    assert record['properties']['artifact_ref']['type'] == 'string'
