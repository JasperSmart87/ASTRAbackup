"""Provenance for one complete local conversation reply.

The live journal receives hashes only. With explicit opt-in, an in-memory
exact-input packet can be handed to the private review escrow after the reply
passes the journal's completion and attribution checks. Nothing here approves
a training example.
"""
from __future__ import annotations

from contextvars import ContextVar
from copy import deepcopy
import hashlib
import json
import os
import uuid


_CURRENT = ContextVar('astra_persona_context_capture', default=None)
_PROJECTIONS = ('speaker_context', 'recent_dialogue', 'present',
                'model_receipts', 'available_tool_names')


def _sha_json(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def begin(turn_id: str):
    """Scope capture to one journal turn on this thread."""
    state = {'turn_id': str(turn_id), 'native_attempts': 0, 'text_attempts': 0,
             'invalid': False,
             'stage': None, 'anchor': None, 'packet': None,
             'escrow_enabled': os.environ.get('ASTRA_PERSONA_ESCROW') == '1'}
    return _CURRENT.set(state)


def active() -> bool:
    return _CURRENT.get() is not None


def stage(*, path: str, runtime_identity_sha256: str,
          system_template_sha256: str, speaker_context, recent_dialogue,
          present, model_receipts, available_tool_names, user_message: str):
    """Freeze hashes of what the pending generation was shown.

    Exact projections remain in memory only when private escrow is enabled.
    The caller has journaled the present snapshot and receipts separately.
    """
    state = _CURRENT.get()
    if state is None or state['invalid']:
        return
    projections = dict(speaker_context=speaker_context,
                       recent_dialogue=recent_dialogue, present=present,
                       model_receipts=model_receipts,
                       available_tool_names=available_tool_names)
    try:
        hashes = {key: _sha_json(projections[key]) for key in _PROJECTIONS}
    except (TypeError, ValueError):
        state['invalid'] = True
        return
    state['stage'] = {'generation_id': str(uuid.uuid4()), 'path': path,
                      'runtime_identity_sha256': runtime_identity_sha256,
                      'system_template_sha256': system_template_sha256,
                      'projection_hashes': hashes,
                      'user_message_sha256': hashlib.sha256(user_message.encode('utf-8')).hexdigest(),
                      '_user_text': str(user_message)}         # memory only: never in the anchor, the packet or the journal; needed to tell whether a trailing offer was dropped
    state['packet'] = None
    if state['escrow_enabled']:
        try:
            state['stage']['raw_projections'] = deepcopy(projections)
            state['stage']['raw_user_message'] = str(user_message)
        except Exception:  # noqa: BLE001 -- capture is optional
            state['escrow_enabled'] = False


def note_attempt():
    """Track native rounds; only one can itself be a persona reply."""
    state = _CURRENT.get()
    if state is None:
        return
    state['native_attempts'] += 1
    if state['native_attempts'] != 1 or state['text_attempts']:
        state['anchor'] = None
        state['packet'] = None


def note_text_attempt():
    """A single terminal text call may replace a native tool-stage anchor."""
    state = _CURRENT.get()
    if state is None:
        return
    state['text_attempts'] += 1
    state['anchor'] = None
    state['packet'] = None
    if (state['text_attempts'] != 1 or state['stage'] is None
            or state['stage']['path'] != 'secondary_reply'):
        state['invalid'] = True


def _visible_forms(content, user_text):
    """(delivered, historical) visible reply of a complete native DONE, or None. `delivered` is what conversation_reply.finish() speaks now: em dashes written as commas and a
    trailing run of service-desk offers left out (reply_polish). `historical` is the form before 2026-09-30, which anchors journaled earlier still carry."""
    import reply_polish
    from conversation_reply import _DONE, _visible_reply
    if not isinstance(content, str):
        return None
    done = _DONE.search(content)
    if done is None or content[done.end():].strip():
        return None
    historical = _visible_reply(content[:done.start()], plain_ok=False)
    if not historical:
        return None
    delivered = _visible_reply(content[:done.start()])
    if user_text is not None:
        delivered = reply_polish.drop_tail_offer(delivered, str(user_text), keep_one=True)[0]
    return delivered, historical


def _output_hashes(content, user_text=None):
    """Require a complete native DONE whose visible answer is unambiguous; the visible hash is of the DELIVERED reply (user_text is needed to know whether offers were dropped)."""
    forms = _visible_forms(content, user_text)
    if forms is None:
        return None
    return (hashlib.sha256(content.encode('utf-8')).hexdigest(),
            hashlib.sha256(forms[0].encode('utf-8')).hexdigest())


def visible_shas(content, user_text):
    """The visible-reply hashes an anchor over this generation may legitimately carry: the delivered form and the pre-2026-09-30 form (None when the output is not a complete reply)."""
    forms = _visible_forms(content, user_text)
    if forms is None:
        return None
    return {hashlib.sha256(form.encode('utf-8')).hexdigest() for form in forms}


def _anchor(state, messages, tools, content, kind):
    try:
        hashes = _output_hashes(content, state['stage'].get('_user_text'))
    except Exception:  # noqa: BLE001 -- provenance must never break a live reply
        state['invalid'] = True
        return
    if hashes is None:
        return
    try:
        input_hash = _sha_json({'messages': messages, 'tools': tools})
    except (TypeError, ValueError):
        state['invalid'] = True
        return
    stage = state['stage']
    state['anchor'] = {'schema_version': 1, 'turn_id': state['turn_id'],
                       'generation_id': stage['generation_id'],
                       'path': stage['path'],
                       'runtime_identity_sha256': stage['runtime_identity_sha256'],
                       'system_template_sha256': stage['system_template_sha256'],
                       'projection_hashes': stage['projection_hashes'],
                       'user_message_sha256': stage['user_message_sha256'],
                       'input_messages_sha256': input_hash,
                       'generation_output_sha256': hashes[0],
                       'visible_reply_sha256': hashes[1],
                       'generation_output_kind': kind,
                       'context_complete': True}
    if state['escrow_enabled'] and 'raw_projections' in stage:
        try:
            # This packet is scoped to the current turn and never enters the
            # ordinary journal or logs. Storage validates every hash again.
            state['packet'] = {
                **{key: value for key, value in state['anchor'].items()
                   if key != 'projection_hashes'},
                **deepcopy(stage['raw_projections']),
                'user_message': stage['raw_user_message'],
                'input_messages': deepcopy(messages),
                'input_tools': deepcopy(tools),
                'generation_output': content,
            }
        except Exception:  # noqa: BLE001 -- optional capture must not affect reply
            state['packet'] = None


def note_native_result(messages, tools, content, calls):
    """Hash the exact post-fit, locally normalized native input on success."""
    state = _CURRENT.get()
    if (state is None or state['invalid'] or state['native_attempts'] != 1
            or state['text_attempts'] or state['stage'] is None
            or state['stage']['path'] != 'primary_native' or calls):
        return
    _anchor(state, messages, tools, content, 'native_content')


def note_text_result(messages, content):
    """Record a successful local REPLY_SYSTEM generation, never a fallback."""
    state = _CURRENT.get()
    if (state is None or state['invalid'] or state['text_attempts'] != 1
            or state['stage'] is None
            or state['stage']['path'] != 'secondary_reply'):
        return
    _anchor(state, messages, [], content, 'text_content')


def finish_bundle(token):
    state = _CURRENT.get()
    _CURRENT.reset(token)
    if state and not state['invalid'] and (
            (state['text_attempts'] == 1) or
            (state['text_attempts'] == 0 and state['native_attempts'] == 1)):
        return state['anchor'], state['packet']
    return None, None


def finish(token):
    """Compatibility helper for callers that only need the hash-only anchor."""
    return finish_bundle(token)[0]
