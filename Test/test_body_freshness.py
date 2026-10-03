import json
from unittest.mock import patch
import proprioception


def test_old_or_future_skeleton_is_not_reported_as_current(tmp_path):
    path = tmp_path/'body.json'
    with patch.object(proprioception, 'STATE_PATH', path), patch.object(proprioception.time, 'time', return_value=1000):
        for stamp in (1, 2000, None):
            path.write_text(json.dumps({'present': True, 'ts': stamp, 'posture': {'name': 'standing'}}))
            state = proprioception.read()
            assert not state['present']
            assert state['stale']
            assert proprioception.report() == ''
        path.write_text(json.dumps({'present': True, 'ts': 999, 'posture': {'name': 'standing'}}))
        assert proprioception.read()['present']
        assert not proprioception.read()['stale']
