from self_mod_review import review_item
import ast
from pathlib import Path
from flask import Flask, request, jsonify


def _action(tmp_path):
    source = Path(__file__).resolve().parents[1] / 'app.py'
    node = next(n for n in ast.parse(source.read_text(encoding='utf-8')).body
                if isinstance(n, ast.FunctionDef) and n.name == 'api_whitelist_action')
    node.decorator_list = []
    namespace = {'__file__': str(tmp_path / 'app.py'), 'request': request, 'jsonify': jsonify}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), namespace)
    return namespace['api_whitelist_action']


def test_api_refuses_diagnostic_approval_without_changing_files(tmp_path):
    queue = tmp_path / 'tools' / 'whitelist_requests.txt'
    queue.parent.mkdir()
    original = 'THRESHOLD HER OWN DATA CANNOT DEFEND:\nReview config.py.'
    queue.write_text(original, encoding='utf-8')
    action = _action(tmp_path)
    with Flask(__name__).test_request_context(json={'action':'approve','index':0,'target':'config.py'}):
        response, status = action()
        assert status == 400
        assert 'diagnostic finding' in response.get_json()['error']
    assert queue.read_text(encoding='utf-8') == original
    assert not (queue.parent / 'approved_whitelist.json').exists()


def test_api_refuses_stale_item_identity(tmp_path):
    queue = tmp_path / 'tools' / 'whitelist_requests.txt'
    queue.parent.mkdir()
    queue.write_text('Request access to tools/example.py.', encoding='utf-8')
    action = _action(tmp_path)
    with Flask(__name__).test_request_context(json={'action':'dismiss','index':0,'review_id':'old-item'}):
        response, status = action()
        assert status == 409
        assert 'changed' in response.get_json()['error']
    assert queue.read_text(encoding='utf-8') == 'Request access to tools/example.py.'


def test_diagnostic_cannot_be_approved_even_if_it_mentions_a_source_file():
    row = review_item('THRESHOLD HER OWN DATA CANNOT DEFEND:\nReview config.py.',0)
    assert row['kind'] == 'diagnostic'
    assert not row['can_approve']


def test_permission_request_keeps_its_target_and_content_identity():
    row = review_item('Request access to tools/example.py for a proposed repair.',2)
    assert row['kind'] == 'permission'
    assert row['can_approve']
    assert row['target'] == 'tools/example.py'
    assert row['index'] == 2
    assert row['id'] == review_item(row['text'],7)['id']
    assert row['id'] != review_item(row['text']+' Changed.',2)['id']
