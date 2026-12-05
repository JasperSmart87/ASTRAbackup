"""Real motor store operations stay inside temporary fixtures."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

SOURCE=Path(__file__).resolve().parent.parent/'motor_memory.py'


@pytest.fixture
def motor(tmp_path,monkeypatch):
    spec=importlib.util.spec_from_file_location('_motor_store_fixture',SOURCE)
    module=importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules,spec.name,module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module,'BASE',str(tmp_path))
    monkeypatch.setattr(module,'STATE_PATH',str(tmp_path/'motor.json'))
    monkeypatch.setattr(module,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    return module


@pytest.mark.parametrize('original',[b'not json',b'[]',b'{"recipes": []}',b'{"shift":{"moves": []}}',b'{"shift":{"moves":{"wave":{"tried":0,"settled":1}}}}'])
def test_unreadable_or_invalid_history_is_never_replaced_by_new_learning(motor,original):
    path=Path(motor.STATE_PATH)
    path.write_bytes(original)
    event=Mock()
    motor._append_event=event
    motor.note('shift','wave',True)
    assert 'error' in motor.save_recipe('kept',[{'op':'pose','id':'wave'}])
    assert motor.get_recipe('kept')==[]
    assert path.read_bytes()==original
    event.assert_not_called()


def test_permission_failure_does_not_write_empty_history(motor,monkeypatch):
    path=Path(motor.STATE_PATH)
    original=b'{"shift":{"moves":{"wave":{"tried":1,"settled":0}}}}'
    path.write_bytes(original)
    monkeypatch.setattr(motor,'open',Mock(side_effect=PermissionError('fixture')),raising=False)
    assert 'error' in motor.save_recipe('kept',[{'op':'pose','id':'wave'}])
    assert path.read_bytes()==original


def test_new_store_and_existing_association_are_retained_across_recipe_use(motor):
    motor.note('shift','wave',True)
    assert motor.save_recipe('kept',[{'op':'pose','id':'wave'}])['saved']=='kept'
    assert motor.get_recipe('kept')==[{'op':'pose','id':'wave'}]
    stored=json.loads(Path(motor.STATE_PATH).read_text())
    assert stored['shift']['moves']['wave']=={'tried':1,'settled':1}
    assert stored['recipes']['kept']['used']==1


def test_concurrent_recipe_writes_do_not_erase_other_saved_sequences(motor):
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(lambda number:motor.save_recipe(f'kept_{number}',[{'op':'pose','id':'wave'}]),range(30)))
    assert all('saved' in result for result in results)
    stored=json.loads(Path(motor.STATE_PATH).read_text())
    assert len(stored['recipes'])==30
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(lambda _:motor.get_recipe('kept_0'),range(30)))
    assert all(result for result in results)
    stored=json.loads(Path(motor.STATE_PATH).read_text())
    assert stored['recipes']['kept_0']['used']==30
