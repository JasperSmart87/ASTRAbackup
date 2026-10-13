"""Exercise actual Forge boundaries without importing its autonomous runtime."""
import ast
import builtins
import os
from pathlib import Path
import re
import sys
import threading
import types
from typing import Optional
from unittest.mock import Mock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent


def forge_methods(*names):
    source = ROOT/'artificer.py'
    tree = ast.parse(source.read_text(encoding='utf-8-sig'))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                 and any(isinstance(child, ast.FunctionDef) and child.name == 'write_document'
                         for child in node.body))
    selected = [node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert len(selected) == len(names)
    for node in selected:
        node.decorator_list = []
    namespace = {'os': os, 're': re, 'sys': sys, 'Optional': Optional,
                 'log': Mock(), '_tool_hygiene_errors': lambda *_: None,
                 '_atomic_write_text': lambda path, text: Path(path).write_text(text, encoding='utf-8'),
                 'subprocess': types.SimpleNamespace(run=Mock(), TimeoutExpired=TimeoutError)}
    exec(compile(ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[])), str(source), 'exec'), namespace)
    return namespace


@pytest.mark.parametrize('force', [False, True])
@pytest.mark.parametrize('error', [PermissionError('fixture'), UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'fixture')])
def test_unreadable_existing_document_is_preserved_even_for_forced_rewrite(tmp_path, force, error):
    original = b'original content that cannot currently be read'
    target = tmp_path/'notes.txt'
    target.write_bytes(original)
    scope = forge_methods('write_document')
    writer = Mock()
    scope['_atomic_write_text'] = writer
    fixture = types.SimpleNamespace(lock=threading.Lock(),
        _check_placeholder_filename=lambda *_, **__: None,
        _check_for_placeholders=lambda *_, **__: None,
        _clean_code=lambda value: value,
        _secure_path=lambda _: (str(target), 'notes.txt'),
        _check_write_preservation=Mock())
    with patch.object(builtins, 'open', side_effect=error):
        result = scope['write_document'](fixture, 'notes.txt', 'replacement', force=force)
    assert result.startswith('ERROR: WRITE rejected')
    assert 'unchanged' in result
    assert target.read_bytes() == original
    writer.assert_not_called()
    fixture._check_write_preservation.assert_not_called()


def test_readable_document_still_accepts_valid_write(tmp_path):
    target = tmp_path/'notes.txt'
    target.write_text('old', encoding='utf-8')
    scope = forge_methods('write_document')
    fixture = types.SimpleNamespace(lock=threading.Lock(),
        _check_placeholder_filename=lambda *_, **__: None,
        _check_for_placeholders=lambda *_, **__: None,
        _clean_code=lambda value: value,
        _secure_path=lambda _: (str(target), 'notes.txt'),
        _check_write_preservation=lambda *args: None)
    assert scope['write_document'](fixture, 'notes.txt', 'replacement').startswith('SUCCESS:')
    assert target.read_text(encoding='utf-8') == 'replacement'


def test_unreadable_existing_instrument_is_not_overwritten_or_selftested(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_TOOL_GATE', '1')
    directory = tmp_path/'astra_tools'
    directory.mkdir()
    target = directory/'fixture.py'
    target.write_text('original = True\n', encoding='utf-8')
    scope = forge_methods('_guarded_tool_write')
    writer = Mock()
    scope['_atomic_write_text'] = writer
    with patch.object(builtins, 'open', side_effect=PermissionError('fixture')):
        result = scope['_guarded_tool_write'](object(), str(target), 'replacement = True\n')
    assert result.startswith('ERROR: instrument write rejected')
    assert target.read_text(encoding='utf-8') == 'original = True\n'
    writer.assert_not_called()
    scope['subprocess'].run.assert_not_called()


def test_prior_instrument_backup_failure_rejects_before_replacement(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_TOOL_GATE', '1')
    directory = tmp_path/'astra_tools'
    directory.mkdir()
    target = directory/'fixture.py'
    target.write_text('original = True\n', encoding='utf-8')
    scope = forge_methods('_guarded_tool_write')
    writer = Mock(side_effect=PermissionError('fixture'))
    scope['_atomic_write_text'] = writer
    result = scope['_guarded_tool_write'](object(), str(target), 'replacement = True\n')
    assert 'prior version could not be saved' in result
    assert target.read_text(encoding='utf-8') == 'original = True\n'
    assert writer.call_args_list == [((str(target)+'.prev', 'original = True\n'),)]
    scope['subprocess'].run.assert_not_called()


def test_actually_new_instrument_still_accepts_valid_source(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_TOOL_GATE', '1')
    directory = tmp_path/'astra_tools'
    directory.mkdir()
    target = directory/'fixture.py'
    scope = forge_methods('_guarded_tool_write')
    assert scope['_guarded_tool_write'](object(), str(target), 'answer = 42\n') is None
    assert target.read_text(encoding='utf-8') == 'answer = 42\n'


def test_page_text_removes_script_and_style_bodies_without_network():
    html = '<p>Visible</p><SCRIPT type="text/javascript">secret script</SCRIPT ><style>.hidden { color:red; }</style><p>tail &amp; text</p>'
    response = types.SimpleNamespace(headers={'Content-Type': 'text/html'}, text=html, raise_for_status=Mock())
    requests = types.SimpleNamespace(get=Mock(return_value=response))
    scope = forge_methods('_fetch_page_text')
    with patch.dict(sys.modules, {'requests': requests}):
        text = scope['_fetch_page_text'](object(), 'https://fixture.invalid/article')
    assert text == 'Visible tail & text'
    assert 'secret' not in text and 'color' not in text


def test_script_named_ordinary_html_tag_is_not_removed_as_executable_block():
    response = types.SimpleNamespace(headers={'Content-Type': 'text/html'},
        text='<scripture>ordinary text</scripture><p>visible</p>', raise_for_status=Mock())
    scope = forge_methods('_fetch_page_text')
    with patch.dict(sys.modules, {'requests': types.SimpleNamespace(get=Mock(return_value=response))}):
        assert scope['_fetch_page_text'](object(), 'https://fixture.invalid') == 'ordinary text visible'
