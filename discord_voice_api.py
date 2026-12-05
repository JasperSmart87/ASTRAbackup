"""Discord speech enters the same Brain and memory as native conversation.

Kept separate from the audio environment: the Flask app requires only stdlib
and its existing dependencies. Only a live bridge call can submit a turn.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import re
import threading
from collections import OrderedDict
from urllib.parse import urlsplit
import os as _os          # ASTRA_VOICE_TURN_PRIORITY / ASTRA_VOICE_TURN_TRACE (Wren, 21 Oct 2026)
import time as _time
import traceback as _traceback

from flask import Blueprint, jsonify, request

import discord_voice_state as state
import turn_journal as journal
from discord_voice_text import cap_reply, cap_chars
from log import get_logger
from env_switch import switch_on
from astra_voice.latency_fix import APP_CANCELS, latency_fix_on, poll_lock, valid_cancel_token

log = get_logger("VOICE_TURN")


def _switch(name):
    """Wren switches default off: unset or 0 = exactly the old behaviour.

    Truthy values are 1/on/yes/true (shared via env_switch.switch_on).
    """
    return switch_on(name)


def _turn_lock_wait_s():
    """ASTRA_VOICE_TURN_PRIORITY (Wren, 21 Oct 2026; Jasper approved 11:00). How long one voice line waits for
    the cognitive lock. The bridge (astra_voice/runtime.py:request_turn) retries an explicit 'busy' for 15 s; one
    wait of 15.5 s covers that whole window in a single request, so the bridge sees at most one 'busy' and stops
    at its own deadline. ASTRA_VOICE_TURN_LOCK_WAIT_S overrides (0.2 .. 30 s)."""
    try:
        value = float(_os.environ.get('ASTRA_VOICE_TURN_LOCK_WAIT_S', '15.5'))
    except ValueError:
        value = 15.5
    if not math.isfinite(value):
        value = 15.5
    return max(0.2, min(30.0, value))


def _local_request():
    try:
        if not ipaddress.ip_address(request.remote_addr or "").is_loopback:
            return False
    except ValueError:
        return False
    origin = request.headers.get("Origin")
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme not in ("http", "https") or parsed.netloc != request.host:
            return False
    return True


def create_voice_blueprint(*, get_brain, ensure_ready, cognitive_lock, root, reply_allowed):
    blueprint = Blueprint("discord_voice", __name__)
    receipts = OrderedDict()
    receipts_lock = threading.Lock()
    deliveries = OrderedDict()

    def voice_context():
        runtime = state.read(root=root)
        return {'kind':'discord', 'guild_id':str(runtime.get('guild_id') or ''),
                'channel_id':str(runtime.get('channel_id') or ''), 'private':False, 'audience_ids':[]}

    def authenticated_context(token,session,context):
        return state.authenticated(token,session,root=root) and voice_context() == context

    def saved_turn(binding, turn_id):
        event = binding['event']
        delivery = event['voice_delivery_v1']
        status = delivery.get('status')
        result = {'turn_id':turn_id, 'reply':'', 'spoken_reply':''}
        if journal.verified_voice_response(event) is not None:
            result['status'] = 'already_delivered'
        elif status == 'approved':
            result.update(status='answered', reply=str(event.get('response') or '').strip(),
                          spoken_reply=delivery['approved_text'], verdict=delivery.get('verdict',''))
        else:
            result['status'] = 'processing' if status == 'pending' else str(status or 'failed')
        return result

    @blueprint.get("/api/discord/voice/status")
    def voice_status():
        return jsonify(state.status(root=root))

    @blueprint.post("/api/discord/voice/stop")
    def voice_stop():
        if not _local_request():
            return jsonify(error="local control required"), 403
        queued = state.queue_stop(root=root)
        return jsonify(queued=queued, status="stopping" if queued else "offline")

    @blueprint.post("/api/discord/voice/turn")
    def voice_turn():
        if request.content_length is not None and request.content_length > 16384:
            return jsonify(error="speech turn too large"), 413
        body = request.get_json(silent=True)
        if not _local_request() or not isinstance(body, dict):
            return jsonify(error="local JSON request required"), 403
        session = body.get("session_id")
        if not isinstance(session,str) or not re.fullmatch(r'[A-Za-z0-9:_-]{1,96}',session):
            return jsonify(error='invalid voice session'), 400
        token = request.headers.get("X-Astra-Voice", "")
        if not state.authenticated(token, session, root=root):
            return jsonify(error="voice call expired or unauthorized"), 403
        uid, guild, channel = (str(body.get(key) or "") for key in ("user_id", "guild_id", "channel_id"))
        if not all(re.fullmatch(r"[1-9][0-9]{0,19}", value) for value in (uid, guild, channel)):
            return jsonify(error="invalid platform identity"), 400
        runtime = state.read(root=root)
        if guild != str(runtime.get("guild_id")) or channel != str(runtime.get("channel_id")):
            return jsonify(error="voice channel changed"), 409
        turn_id, text = body.get("turn_id"), body.get("text")
        name = body.get("name")
        said = body.get("said_to")
        if (not isinstance(turn_id, str) or not re.fullmatch(r"[A-Za-z0-9:_-]{1,96}", turn_id)
                or not isinstance(text, str) or not text.strip() or len(text) > 4000
                or not isinstance(name, str) or not name.strip() or len(name) > 80
                or not isinstance(said, dict)):
            return jsonify(error="invalid speech turn"), 400
        try:
            confidence = float(said.get("confidence", 0))
        except (TypeError, ValueError):
            confidence = float("nan")
        if said.get("who") != "astra" or not math.isfinite(confidence) or not 0.5 <= confidence <= 0.9:
            return jsonify(error="utterance is not addressed to Astra"), 400
        import voice_lean
        try:
            call_lines = voice_lean.clean_lines(body.get("recent_call"))
        except ValueError:
            return jsonify(error="invalid recent call lines"), 400
        try:
            fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True, allow_nan=False).encode()).hexdigest()
        except (TypeError, ValueError):
            return jsonify(error="invalid speech values"), 400
        key = (session, turn_id)
        context = {'kind':'discord', 'guild_id':guild, 'channel_id':channel,
                   'private':False, 'audience_ids':[]}
        with receipts_lock:
            try:
                bound = journal.voice_binding(session,turn_id,context=context)
            except Exception as exc:
                return jsonify(error=type(exc).__name__), 503
            if not authenticated_context(token,session,context):
                return jsonify(error='voice call expired or changed room'), 403
            if bound:
                if bound['fingerprint'] != fingerprint:
                    return jsonify(error='turn id reused with changed content'), 409
                saved = saved_turn(bound,turn_id)
                return jsonify(saved), 202 if saved['status'] == 'processing' else 200
            previous = receipts.get(key)
            if previous:
                if previous[0] != fingerprint:
                    return jsonify(error="turn id reused with changed content"), 409
                if previous[1] is None:
                    return jsonify(status="processing"), 202
                if previous[1].get('spoken_reply'):
                    return jsonify(error='voice journal binding unavailable',status='failed',
                                   reply='',spoken_reply='',turn_id=turn_id), 503
                return jsonify(previous[1])
            receipts[key] = (fingerprint, None)
            while len(receipts) > 256:
                old_key = next((k for k, v in receipts.items() if v[1] is not None), None)
                if old_key is None:
                    receipts.pop(key, None)
                    return jsonify(status="busy"), 202
                receipts.pop(old_key)
        # ASTRA_VOICE_TURN_PRIORITY: a voice line counts as a waiting human (chat_priority, as /chat does), so a
        # solo or paint turn yields at its next check, and the line waits long enough to get in. Off: 0.2 s, as before.
        _prio = _switch('ASTRA_VOICE_TURN_PRIORITY')
        _prio_counted = False
        _wait = 0.2
        _asked = _time.monotonic()
        _cancel_token = valid_cancel_token(body.get("cancel_token")) if latency_fix_on() else None
        if _prio:
            import chat_priority as _chat_prio  # noqa: PLC0415
            _prio_counted = _chat_prio.arrive()
            _wait = _turn_lock_wait_s()
        try:
            if _cancel_token:
                _state = poll_lock(cognitive_lock, _wait, lambda: APP_CANCELS.is_cancelled(_cancel_token))
                _got = _state == "ok"
                if _state == "superseded":
                    with receipts_lock:
                        receipts.pop(key, None)
                    if _cancel_token:
                        APP_CANCELS.finish(_cancel_token)
                    log.info(f"[VOICE_TURN] line {turn_id} superseded while waiting for the cognitive lock")
                    return jsonify(status="superseded", reply="", spoken_reply="", turn_id=turn_id)
            else:
                _got = cognitive_lock.acquire(timeout=_wait)
        finally:
            if _prio:
                _chat_prio.admitted(_prio_counted)
        if not _got:
            with receipts_lock:
                receipts.pop(key, None)
            if _prio:
                log.warning(f"[VOICE_TURN] line {turn_id} unanswered: busy -- the cognitive lock was still held after "
                            f"{_time.monotonic() - _asked:.1f}s (another turn or activity had it); the bridge may retry")
            return jsonify(status="busy"), 202
        if _prio and _time.monotonic() - _asked >= 1.0:
            log.info(f"[VOICE_TURN] line {turn_id} waited {_time.monotonic() - _asked:.1f}s for the cognitive lock")
        if _cancel_token and APP_CANCELS.is_cancelled(_cancel_token):
            cognitive_lock.release()
            with receipts_lock:
                receipts.pop(key, None)
            APP_CANCELS.finish(_cancel_token)
            log.info(f"[VOICE_TURN] line {turn_id} superseded after acquiring the cognitive lock")
            return jsonify(status="superseded", reply="", spoken_reply="", turn_id=turn_id)
        result = {"status": "failed", "reply": "", "spoken_reply": "", "turn_id": turn_id}
        capture = None
        brain = None
        try:
            if not authenticated_context(token,session,context):
                result["status"] = "expired"
            else:
                # A different blueprint/process may have completed admission
                # while this request was waiting for the shared cognition lock.
                bound = journal.voice_binding(session,turn_id,context=context)
                if bound:
                    if bound['fingerprint'] != fingerprint:
                        return jsonify(error='turn id reused with changed content'), 409
                    if not authenticated_context(token,session,context):
                        result['status']='expired'
                    else:
                        result=saved_turn(bound,turn_id)
                    return jsonify(result), 202 if result['status'] == 'processing' else 200
                ensure_ready()
                brain = get_brain()
                if brain is None:
                    raise RuntimeError("Brain unavailable")
                import people
                from astra_discord import defang_override
                speaker = people.register_discord(uid, name)
                if not speaker:
                    raise RuntimeError("Platform identity could not be registered")
                if not authenticated_context(token,session,context):
                    result["status"] = "expired"
                    return jsonify(result)
                import given_names
                if given_names.every_line_on():
                    # ASTRA_LEARN_NAMES_EVERY_LINE: the earlier call lines too ("My name is Morgan" she
                    # asked about, or skipped), each for the account filed under that display name.
                    given_names.observe_lines(call_lines or [], current=(name, text))
                if given_names.on():
                    given_names.observe(speaker, text, others=[l.get("name") for l in (call_lines or [])
                                                                if l.get("who") == "him" and l.get("name") != name],
                                        where="Discord voice")
                how = ("on Discord voice, account " + uid + ", channel " + channel
                       + "; transcribed speech; addressed to me is a guess, confidence " + str(confidence)
                       + given_names.how_known_note(speaker))
                admitted_text = defang_override(text)
                with journal.voice_input(session_id=session, turn_id=turn_id, context=context,
                        speaker=speaker, request=admitted_text, fingerprint=fingerprint) as capture:
                    voice_turn_ctx = voice_lean.payload(call_lines)
                    voice_turn_ctx['previous'] = voice_lean.recent(session) if voice_lean.no_repeat_on() else []
                    voice_turn_ctx['speaker'], voice_turn_ctx['speaker_display'] = speaker, name
                    import voice_heard  # noqa: PLC0415 -- WAK-44: what her ears noticed, and arrivals
                    voice_turn_ctx['session'] = session
                    try:   # WAK-44: people enrolled before ECAPA get their print from their consented samples (once)
                        import voices as _voices  # noqa: PLC0415
                        if _voices.backend() == 'ecapa':
                            _voices._migrate_once()
                    except Exception:  # noqa: BLE001
                        pass
                    _heard = voice_heard.clean_heard(body.get('heard'))
                    if _heard:
                        voice_turn_ctx['heard'] = _heard
                    _arrived = voice_heard.clean_arrived(body.get('arrived'))
                    if _arrived:
                        voice_turn_ctx['arrived'] = voice_heard.arrivals(_arrived)
                    if voice_lean.group_roster_on():
                        # ASTRA_GROUP_ROSTER: everyone in the call and why this line is taken as said to me
                        voice_turn_ctx['roster'] = voice_lean.clean_roster(body.get('roster'))
                        voice_turn_ctx['said_reason'] = str(said.get('reason') or '')[:60]
                    if given_names.on():
                        voice_turn_ctx['speaker_called'] = given_names.called(speaker)
                        voice_turn_ctx['call_lines_called'] = given_names.relabel(voice_turn_ctx['call_lines'])
                    if voice_lean.repair_on():
                        # ASTRA_VOICE_REPAIR (Wren, 19 Oct 2026; default 0 = skipped): his correction as a soft
                        # interrupt, and this call's covered topics (per session id = per call)
                        voice_lean.repair(voice_turn_ctx, session, text)
                    if __import__('her_way').on('ASTRA_VOICE_HOLD_REST'):   # audit E1: the rest of her last reply, held
                        voice_turn_ctx['held'] = voice_lean.held(session)
                    with voice_lean.use(voice_turn_ctx):
                        def _turn_cancelled():
                            if not authenticated_context(token, session, context):
                                return True
                            return bool(_cancel_token and APP_CANCELS.is_cancelled(_cancel_token))
                        reply, verdict = brain.think(admitted_text, speaker=speaker, how_known=how, speak_early=False,
                                                    cancelled=_turn_cancelled,
                                                    dialogue_context=context)
                if _cancel_token and APP_CANCELS.is_cancelled(_cancel_token):
                    composed = str(reply or '')
                    result.update(status="superseded", reply="", spoken_reply="")
                    log.info(f"[VOICE_TURN] line {turn_id} superseded during or after thinking")
                    try:
                        journal.approve_voice(capture, composed_response=composed, spoken_text='',
                                              status='cancelled',
                                              authenticated=lambda: authenticated_context(token,session,context))
                    except Exception:
                        pass
                    return jsonify(result)
                composed = str(reply or '')
                reply = composed.strip()
                if voice_lean.gen_tokens_max():
                    reply = voice_lean.drop_unfinished(reply)   # ASTRA_VOICE_GEN_TOKENS: no half sentence at the budget
                result["status"] = "answered"
                result["verdict"] = str(verdict or "")[:32]
                __import__('voice_heard').note_threads(speaker, how, text, body.get('heard_as'))   # WAK-44
                if (reply and reply_allowed(reply)
                        and not (__import__('group_social').join_in_voice_on()
                                 and __import__('group_social').is_silence(reply))):   # ASTRA_JOIN_IN_VOICE: she chose silence
                    result["reply"] = reply
                    result["spoken_reply"] = cap_chars(cap_reply(reply))   # ASTRA_VOICE_SPOKEN_CAP (120 chars)
                    people.spoke(speaker)
                    if __import__('her_way').on('ASTRA_VOICE_HOLD_REST'):   # audit E1
                        voice_lean.hold(session, reply, result["spoken_reply"])
                    if voice_lean.no_repeat_on():
                        voice_lean.remember(session, result["spoken_reply"])
                    if voice_lean.repair_on():
                        voice_lean.note_reply(session, reply, result["spoken_reply"])   # ASTRA_VOICE_REPAIR: what was never heard
                approval = journal.approve_voice(capture, composed_response=composed,
                    spoken_text=result['spoken_reply'], status='approved' if result['spoken_reply'] else 'not_spoken',
                    verdict=verdict, authenticated=lambda: authenticated_context(token,session,context))
                if approval['status'] == 'cancelled' or not authenticated_context(token,session,context):
                    result.update(status="expired", reply="", spoken_reply="")
        except Exception as exc:
            # The bridge gets no private exception text and never retries an unknown thought.
            result["error"] = type(exc).__name__
            result.update(status='failed', reply='', spoken_reply='')
            if _switch('ASTRA_VOICE_TURN_TRACE'):
                # ASTRA_VOICE_TURN_TRACE (Wren, 21 Oct 2026): the full traceback goes to her own log; the bridge
                # still gets only the type name, so the reply shape is unchanged. Off: nothing logged, as before.
                log.error(f"[VOICE_TURN] line {turn_id} failed while thinking ({type(exc).__name__}); "
                          f"nothing was spoken\n{_traceback.format_exc()}")
            if capture and capture.get('journal_id'):
                try:
                    journal.approve_voice(capture, composed_response='', spoken_text='', status='failed',
                        authenticated=lambda: authenticated_context(token,session,context))
                except Exception:
                    if _switch('ASTRA_VOICE_TURN_TRACE'):
                        log.warning(f"[VOICE_TURN] line {turn_id}: the failed turn could not be closed in the journal "
                                    f"(it stays pending and unplayed)\n{_traceback.format_exc()}")
                    pass  # A durable pending row stays unplayed and cannot start another thought.
        finally:
            if (brain is not None and capture and capture.get('journal_id')
                    and getattr(brain,'_active_turn_journal_id',None) == capture['journal_id']):
                brain._active_turn_journal_id = None
            cognitive_lock.release()
            if _cancel_token:
                APP_CANCELS.finish(_cancel_token)
            with receipts_lock:
                receipts[key] = (fingerprint, result)
            if _prio and result.get('status') not in ('answered', 'already_delivered', 'processing'):
                log.warning(f"[VOICE_TURN] line {turn_id} unanswered: {result.get('status')}"
                            + (f" ({result['error']})" if result.get('error') else '')
                            + (' -- the call ended or changed room while I was thinking'
                               if result.get('status') == 'expired' else ''))
            elif _prio and result.get('status') == 'answered' and not result.get('spoken_reply'):
                log.info(f"[VOICE_TURN] line {turn_id} answered but nothing to speak (empty, or not a reply of mine)")
        try:   # WAK-44: a voice she chose to remember, after the person's yes: the bridge sends its audio
            _reqs = __import__('voice_heard').take_requests(session)
            if _reqs:
                result = dict(result, remember=_reqs)
        except Exception:  # noqa: BLE001
            pass
        return jsonify(result)

    @blueprint.post("/api/discord/voice/remember")
    def voice_remember():
        """WAK-44: the in-memory audio of one voice she chose to remember, for a ticket her remember_voice issued
        after the person's yes in this call. Saved through person_memory.enroll_voice (consent re-checked there)."""
        if request.content_length is None or request.content_length > 1_600_000:
            return jsonify(error="voice sample too large"), 413
        body = request.get_json(silent=True)
        if not _local_request() or not isinstance(body, dict):
            return jsonify(error="local JSON request required"), 403
        session = body.get("session_id")
        if not isinstance(session, str) or not re.fullmatch(r'[A-Za-z0-9:_-]{1,96}', session):
            return jsonify(error='invalid voice session'), 400
        token = request.headers.get("X-Astra-Voice", "")
        if not state.authenticated(token, session, root=root):
            return jsonify(error="voice call expired or unauthorized"), 403
        ticket, voice, b64 = body.get("ticket"), body.get("voice"), body.get("wav_b64")
        if (not isinstance(ticket, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", ticket)
                or not isinstance(voice, str) or not re.fullmatch(r"voice [0-9]{1,3}", voice)
                or not isinstance(b64, str)):
            return jsonify(error="invalid remember request"), 400
        import base64
        import binascii
        try:
            wav = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            return jsonify(error="invalid audio encoding"), 400
        import voice_heard  # noqa: PLC0415
        out = voice_heard.redeem(session, ticket, voice, wav)
        return jsonify(out), (200 if out.get("status") in ("saved", "not_saved") else 409)

    @blueprint.post("/api/discord/voice/cancel")
    def voice_cancel():
        """ASTRA_VOICE_LATENCY_FIX: mark an in-flight turn superseded. No-op if the switch is off."""
        if request.content_length is not None and request.content_length > 4096:
            return jsonify(error="cancel too large"), 413
        body = request.get_json(silent=True)
        if not _local_request() or not isinstance(body, dict):
            return jsonify(error="local JSON request required"), 403
        session = body.get("session_id")
        if not isinstance(session, str) or not re.fullmatch(r'[A-Za-z0-9:_-]{1,96}', session):
            return jsonify(error='invalid voice session'), 400
        token = request.headers.get("X-Astra-Voice", "")
        if not state.authenticated(token, session, root=root):
            return jsonify(error="voice call expired or unauthorized"), 403
        cancel_token = valid_cancel_token(body.get("cancel_token"))
        if not cancel_token:
            return jsonify(error="invalid cancel token"), 400
        if not latency_fix_on():
            return jsonify(accepted=True, cancelled=False, reason="switch_off")
        APP_CANCELS.cancel(cancel_token)
        log.info(f"[VOICE_TURN] cancel accepted for token ending {cancel_token[-12:]}")
        return jsonify(accepted=True, cancelled=True)

    @blueprint.post("/api/discord/voice/hold")
    def voice_hold():
        """ASTRA_VOICE_FIRST (3 Dec 2026): someone in her call is talking or waiting for her reply; for `seconds`
        (0..60) her background model work (solo turns, dream) waits or yields to the call. Never drops it."""
        if request.content_length is not None and request.content_length > 1024:
            return jsonify(error="hold too large"), 413
        body = request.get_json(silent=True)
        if not _local_request() or not isinstance(body, dict):
            return jsonify(error="local JSON request required"), 403
        session = body.get("session_id")
        if not isinstance(session, str) or not re.fullmatch(r'[A-Za-z0-9:_-]{1,96}', session):
            return jsonify(error='invalid voice session'), 400
        token = request.headers.get("X-Astra-Voice", "")
        if not state.authenticated(token, session, root=root):
            return jsonify(error="voice call expired or unauthorized"), 403
        seconds = body.get("seconds")
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            return jsonify(error="seconds must be a number"), 400
        import chat_priority as _cp_hold  # noqa: PLC0415
        if not _cp_hold.voice_first_on():
            return jsonify(accepted=True, held=0.0, reason="switch_off")
        held = _cp_hold.voice_hold(seconds)
        return jsonify(accepted=True, held=held)

    @blueprint.post("/api/discord/voice/delivery")
    def voice_delivery():
        if request.content_length is not None and request.content_length > 16384:
            return jsonify(error="playback receipt too large"), 413
        body = request.get_json(silent=True)
        if not _local_request() or not isinstance(body, dict):
            return jsonify(error="local JSON request required"), 403
        session = body.get("session_id")
        token = request.headers.get('X-Astra-Voice','')
        if not isinstance(session,str) or not re.fullmatch(r'[A-Za-z0-9:_-]{1,96}',session):
            return jsonify(error='invalid voice session'), 400
        if not state.authenticated(token, session, root=root):
            return jsonify(error="voice call expired or unauthorized"), 403
        turn_id = body.get("turn_id")
        if not isinstance(turn_id, str) or not re.fullmatch(r"[A-Za-z0-9:_-]{1,96}", turn_id):
            return jsonify(error="invalid playback turn"), 400
        key = (session, turn_id)
        delivery_context = voice_context()
        text, frames, seconds = body.get("text"), body.get("audio_frames"), body.get("seconds")
        valid = (body.get("finished") is True and body.get("delivery_status") == "finished"
                 and isinstance(text, str) and bool(text.strip())
                 and isinstance(frames, int) and not isinstance(frames, bool) and 0 < frames <= 1500
                 and isinstance(seconds, (int, float)) and not isinstance(seconds, bool)
                 and math.isfinite(seconds) and 0 < seconds <= 30)
        if not valid:
            return jsonify(error="unverified completed playback"), 400
        # A completion may record only the exact speech approved for this turn.
        # Frame reads prove local playback completion, not a listener hearing it.
        with receipts_lock:
            if not authenticated_context(token,session,delivery_context):
                return jsonify(error='voice call expired or unauthorized'), 403
            try:
                bound = journal.voice_binding(session,turn_id,context=delivery_context)
            except Exception as exc:
                return jsonify(error=type(exc).__name__, accepted=False), 503
            if (not bound or bound['event']['voice_delivery_v1'].get('status') not in ('approved','completed')
                    or text != bound['event']['voice_delivery_v1'].get('approved_text')):
                return jsonify(error="playback has no matching approved turn"), 409
            fingerprint = (text, frames, float(seconds))
            previous = deliveries.get(key)
            if previous:
                if previous[0] != fingerprint:
                    return jsonify(error="playback receipt changed"), 409
                return jsonify(previous[1])
            # The source sends one 20 ms PCM frame per successful read. Keep
            # recorded duration tied to those reads instead of accepting an
            # unrelated duration as completed speech evidence.
            if not math.isclose(float(seconds), frames * 0.02, rel_tol=0, abs_tol=1e-6):
                return jsonify(error="playback duration does not match audio frames"), 400
            receipt = {"delivery_id": "discord:" + session + ":" + turn_id,
                       "delivery_status": "finished", "finished": True,
                       "seconds": float(seconds), "text": text}
            try:
                completed = journal.complete_voice(session_id=session,turn_id=turn_id,context=delivery_context,
                    text=text,frames=frames,seconds=seconds,
                    authenticated=lambda: authenticated_context(token,session,delivery_context))
                claim = journal.voice_learning(completed['journal_id'],context=delivery_context,claim=True)
                if claim['claimed']:
                    import skills
                    brain = get_brain()
                    learned = skills.observe_completed_speech(text, receipt, attempted=False,
                                                             vessel=getattr(brain, "vessel", None))
                    journal.voice_learning(completed['journal_id'],context=delivery_context,result=learned)
                elif claim.get('status') == 'completed':
                    learned = claim['result']
                else:
                    # Playback is recorded even if an interrupted process left
                    # familiarity uncertain. Do not invent or repeat credit.
                    learned = {'accepted':False,'status':'observation_uncertain','executed_attempt':False}
            except PermissionError:
                return jsonify(error='voice call expired or unauthorized', accepted=False), 403
            except ValueError:
                return jsonify(error='playback receipt changed', accepted=False), 409
            except Exception as exc:
                return jsonify(error=type(exc).__name__, accepted=False), 503
            if not learned.get("accepted") and not learned.get("duplicate") and learned.get('status') != 'observation_uncertain':
                return jsonify(learned), 503
            result = {"accepted": True, "turn_id": turn_id,
                      "learning": learned, "delivery_id": receipt["delivery_id"]}
            deliveries[key] = (fingerprint, result)
            while len(deliveries) > 256:
                deliveries.popitem(last=False)
        return jsonify(result)

    return blueprint
