"""Loss-preserving corpus checks, exclusively on temporary fixture files."""
import builtins
from concurrent.futures import ThreadPoolExecutor
import json
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
import corpus


def good(path, **values):
    arguments = dict(path=str(path), context='synthetic repair context',
        final_command='FORGE: fixture.py | print(17)', outcome='SUCCESS: measured 17',
        advantage=.25, verdict='confirmed', reward=.8)
    arguments.update(values)
    return corpus.harvest_arc(**arguments)


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv('ASTRA_CORPUS_HARVEST', '1')
    monkeypatch.setenv('ASTRA_CORPUS_ADV_MIN', '.15')
    monkeypatch.setenv('ASTRA_CORPUS_VERB_GATE', '1')


def test_unreadable_prior_corpus_never_replaced(tmp_path):
    path=tmp_path/'corpus.jsonl'; original=b'{"dedup":"historic"}\n'
    path.write_bytes(original)
    real_open=builtins.open
    def denied(file, mode='r', *args, **kwargs):
        if Path(file)==path and mode.startswith('r'):
            raise PermissionError('fixture denied prior corpus')
        return real_open(file,mode,*args,**kwargs)
    with patch.object(corpus, 'open', denied, create=True), patch.object(corpus, '_durable_replace') as replace:
        assert good(path) is None
        replace.assert_not_called()
        with pytest.raises(PermissionError): corpus._atomic_append(str(path), '{"new":1}')
        replace.assert_not_called()
    assert path.read_bytes()==original


def test_malformed_historical_bytes_remain_identical(tmp_path):
    path=tmp_path/'corpus.jsonl'; original=b'bad historical byte \xff\xfe'
    path.write_bytes(original)
    assert good(path)
    assert path.read_bytes().startswith(original+b'\n')
    assert json.loads(path.read_bytes().splitlines()[-1])['outcome']=='SUCCESS: measured 17'


def test_concurrent_distinct_writers_and_duplicate_writers_keep_all_records(tmp_path):
    path=tmp_path/'corpus.jsonl'; workers=16; barrier=threading.Barrier(workers)
    def distinct(index):
        barrier.wait()
        return good(path, context=f'synthetic context {index}')
    with ThreadPoolExecutor(max_workers=workers) as pool:
        assert all(pool.map(distinct, range(workers)))
    rows=[json.loads(line) for line in path.read_text().splitlines()]
    assert len(rows)==len({row['dedup'] for row in rows})==workers
    barrier=threading.Barrier(workers)
    def duplicate(index):
        barrier.wait()
        return good(path, context='same fresh context')
    with ThreadPoolExecutor(max_workers=workers) as pool:
        result=list(pool.map(duplicate,range(workers)))
    assert sum(value is not None for value in result)==1
    assert corpus.count_records(str(path))==workers+1


@pytest.mark.parametrize('value', [float('nan'),float('inf'),float('-inf'),True])
def test_nonfinite_advantage_and_reward_are_not_training_rows(tmp_path,value):
    path=tmp_path/'corpus.jsonl'
    assert good(path,advantage=value) is None
    assert good(path,reward=value) is None
    assert not path.exists()


@pytest.mark.parametrize('outcome', ['UNKNOWN', '', 'ERROR: it said SUCCESS before failing',
    'not a SUCCESS result', 'FAILURE: SUCCESS template',
    'Step 2 [EXPERIMENT]: print("SUCCESS") -> ERROR: traceback',
    'SUCCESS: first step\n[CHAIN HALTED] second step failed',
    'SUCCESS: first step -> ERROR: second step', 'SUCCESSFUL guess'])
def test_unknown_or_failed_envelopes_cannot_pass_confirmed_verdict(tmp_path,outcome):
    path=tmp_path/'corpus.jsonl'
    assert good(path,outcome=outcome) is None
    assert not path.exists()


@pytest.mark.parametrize('outcome', ['SUCCESS', 'SUCCESS: measured 17', 'SUCCESS. File saved',
    'SUCCESS [SHADOW_MERGE]: evaluated', '[EXPERIMENT] SUCCESS: measured 17',
    'Step 7 [EXPERIMENT]: EXPERIMENT: fixture | print(17) -> SUCCESS: measured 17'])
def test_actual_success_envelopes_remain_compatible(tmp_path,outcome):
    assert good(tmp_path/'corpus.jsonl',outcome=outcome)


def test_nonfinite_threshold_cannot_bypass_advantage_gate(tmp_path,monkeypatch):
    assert not corpus.is_curated('SUCCESS',.25,'confirmed',adv_min=float('nan'))
    monkeypatch.setenv('ASTRA_CORPUS_ADV_MIN','nan')
    assert good(tmp_path/'corpus.jsonl',advantage=.05) is None
