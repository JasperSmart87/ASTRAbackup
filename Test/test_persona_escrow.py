"""Private exact-input staging is opt-in, attributable, and fail closed."""
from __future__ import annotations

import hashlib
import json

import pytest

import persona_context_capture as capture
import persona_escrow


def _packet(turn_id):
    token = capture.begin(turn_id)
    try:
        capture.stage(path='primary_native',
                      runtime_identity_sha256='a' * 64,
                      system_template_sha256='b' * 64,
                      speaker_context={'speaker': 'Jasper'},
                      recent_dialogue={'exchanges': []},
                      present={'generation': 1}, model_receipts=[],
                      available_tool_names=['read_body'],
                      user_message='Private user question')
        capture.note_attempt()
        capture.note_native_result(
            [{'role': 'system', 'content': 'Private system secret'},
             {'role': 'user', 'content': 'Private user question'}],
            [{'function': {'name': 'read_body'}}], 'A reply.\nDONE', [])
    finally:
        return capture.finish_bundle(token)


def test_opt_in_private_encrypted_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_PERSONA_ESCROW', '1')
    anchor, context = _packet('16e23eaa-4e82-4565-b850-823e92180e4f')
    assert context['input_messages'][0]['content'] == 'Private system secret'
    directory = tmp_path / 'private'
    path = persona_escrow.store_record(anchor, context, directory=directory)
    assert path.parent == directory
    raw = path.read_bytes()
    assert b'Private system secret' not in raw
    assert b'Private user question' not in raw
    record = persona_escrow.read_record(path)
    assert record['anchor'] == anchor
    assert record['context'] == context
    assert record['context']['generation_output'] == 'A reply.\nDONE'
    assert 'privacy_screened' not in context
    with pytest.raises(FileExistsError):
        persona_escrow.store_record(anchor, context, directory=directory)


def test_default_is_off_and_incomplete_or_changed_input_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv('ASTRA_PERSONA_ESCROW', raising=False)
    anchor, packet = _packet('edc7d114-2668-4244-9211-2799973343ba')
    assert anchor is not None and packet is None
    monkeypatch.setenv('ASTRA_PERSONA_ESCROW', '1')
    anchor, packet = _packet('edc7d114-2668-4244-9211-2799973343ba')
    packet['input_messages'][0]['content'] = 'Changed secret'
    with pytest.raises(ValueError, match='input differs'):
        persona_escrow.store_record(anchor, packet, directory=tmp_path / 'private')
    assert not (tmp_path / 'private').exists()
    token = capture.begin('90dbf8b7-d3f7-43ae-98e1-8d5652b97455')
    try:
        capture.stage(path='primary_native',
                      runtime_identity_sha256='a' * 64,
                      system_template_sha256='b' * 64,
                      speaker_context={}, recent_dialogue={}, present={},
                      model_receipts=[], available_tool_names=[], user_message='Q')
        capture.note_attempt()
        capture.note_native_result([{'role': 'user', 'content': 'Q'}], [], 'Partial', [])
    finally:
        assert capture.finish_bundle(token) == (None, None)


def test_private_directory_refuses_broad_permissions_and_tampered_cipher(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_PERSONA_ESCROW', '1')
    anchor, context = _packet('832b8684-a5bb-4d84-937e-5263df04c790')
    path = persona_escrow.store_record(anchor, context, directory=tmp_path / 'private')
    wrapper = json.loads(path.read_text(encoding='utf-8'))
    wrapper['sha256'] = hashlib.sha256(b'other').hexdigest()
    path.write_text(json.dumps(wrapper), encoding='utf-8')
    with pytest.raises(ValueError, match='hash differs'):
        persona_escrow.read_record(path)
    if persona_escrow.os.name == 'nt':
        monkeypatch.setattr(persona_escrow, '_verify_windows',
                            lambda _path: (_ for _ in ()).throw(PermissionError('broad')))
        with pytest.raises(PermissionError):
            persona_escrow.read_record(path)


def test_escrow_failure_does_not_override_a_reply_anchor(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_PERSONA_ESCROW', '1')
    anchor, context = _packet('590268a7-2b40-40ea-a06f-477d87e5dd89')
    monkeypatch.setattr(persona_escrow, '_lock_windows',
                        lambda _path: (_ for _ in ()).throw(PermissionError('no ACL')))
    if persona_escrow.os.name == 'nt':
        with pytest.raises(PermissionError):
            persona_escrow.store_record(anchor, context, directory=tmp_path / 'private')
    assert anchor['visible_reply_sha256'] == hashlib.sha256(b'A reply.').hexdigest()
