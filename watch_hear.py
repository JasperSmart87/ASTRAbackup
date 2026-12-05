"""Hear the video while Watch is on. Loopback / Stereo Mix, not her mic.

Law: watch_law.py. Hear writes heard and mouth. Hear does not write picture.
Loopback Hz is converted to Whisper Hz before STT.
"""
from __future__ import annotations

import os
import sys
import queue
import threading
import time
from typing import Any, Optional

try:
    import numpy as np
    HAS_NP = True
except ImportError:
    HAS_NP = False
    np = None  # type: ignore

try:
    import pyaudiowpatch as pyaudio
    HAS_PA = True
    HAS_LOOPBACK_FLAG = True
except ImportError:
    try:
        import pyaudio
        HAS_PA = True
        HAS_LOOPBACK_FLAG = False
    except ImportError:
        HAS_PA = False
        HAS_LOOPBACK_FLAG = False
        pyaudio = None  # type: ignore

from log import get_logger
from watch_law import WHISPER_HZ, to_whisper_pcm

log = get_logger("WATCHHEAR")

RATE = WHISPER_HZ
CHUNK = 1024
SILENCE = 0.0035
MIN_S = 0.55
MAX_S = float(os.environ.get("ASTRA_WATCH_HEAR_MAX_S", "6.0"))
# She went deaf while transcribing: _flush ran inside the capture loop,
# so every second of STT was a second of loopback thrown away unread
# (live 2026-08-23, roughly alternate sentences missing). Capture now
# only captures; a worker thread transcribes from a bounded queue, and
# falling behind is LOGGED in seconds, never silent.  The default is large
# enough to absorb a slow local decode burst without throwing away a sentence;
# operators can still lower it with ASTRA_WATCH_HEAR_QUEUE on constrained
# machines.
HEAR_QUEUE_N = int(os.environ.get("ASTRA_WATCH_HEAR_QUEUE", "32"))
OVERLAP_S = float(os.environ.get("ASTRA_WATCH_HEAR_OVERLAP_S", "0.65"))

_stop = threading.Event()
_thread: Optional[threading.Thread] = None
_worker: Optional[threading.Thread] = None
_q: Optional["queue.Queue"] = None
_dropped_s = [0.0]
_warned = False
_tiny = None
_heard_hook = None
_source_lock = threading.Lock()
_source_state = {'mode':'off', 'status':'off'}


def source_status():
    with _source_lock:
        return dict(_source_state)


def _set_source(state, session_id, stopped):
    import watch_memory
    if stopped.is_set() or watch_memory.session_id() != session_id:
        return
    with _source_lock:
        _source_state.clear()
        _source_state.update(state)
    watch_memory.set_audio_source(state, expected_session=session_id)


def find_loopback(pa) -> list:
    """Candidate capture devices. Headphones often need 'PC Speaker', not Stereo Mix."""
    env = os.environ.get("ASTRA_WATCH_LOOPBACK_INDEX", "").strip()
    if env.isdigit():
        return [int(env)]
    # Prefer the loopback for the output Windows is actually using.
    preferred = None
    try:
        preferred = int(pa.get_default_wasapi_loopback()['index'])
    except (AttributeError, OSError, LookupError, KeyError, TypeError, ValueError):
        pass
    ranked = []
    n = pa.get_device_count()
    for i in range(n):
        try:
            info = pa.get_device_info_by_index(i)
        except Exception:
            continue
        if int(info.get("maxInputChannels") or 0) < 1:
            continue
        name = str(info.get("name") or "").lower()
        score = 0
        if info.get("isLoopbackDevice"):
            score = 6
            if "headphone" in name:
                score = 8
        elif "stereo mix" in name or "loopback" in name:
            score = 3
        elif "pc speaker" in name or "wave out" in name or "what u hear" in name:
            score = 2
        elif any(k in name for k in ("cable output", "vb-audio", "voicemeeter")):
            score = 4
        if score:
            ranked.append((score, i))
    ranked.sort(key=lambda x: -x[0])
    result = [i for _s, i in ranked]
    return ([preferred] + [i for i in result if i != preferred]) if preferred is not None else result


def _her_mouth_playing() -> bool:
    """True only while Piper is in the headphones. Mic off is not this."""
    try:
        import app as _app  # noqa: PLC0415
        if bool(getattr(getattr(_app, "mouth", None), "_playing", False)):
            return True
        until = getattr(_app, "_EARS_MUTE_UNTIL", [0.0])
        return time.time() < float(until[0] or 0.0)
    except Exception:
        return False


def set_heard_hook(fn) -> None:
    """Called with one soundtrack sentence. None clears it."""
    global _heard_hook
    _heard_hook = fn


def start(ears=None, hwnd=0) -> None:
    global _thread, _worker, _q, _stop
    stop()
    if not HAS_NP:
        log.info("[WATCH HEAR] no pyaudio/numpy — cannot hear the video")
        return
    _stop = threading.Event()
    _q = queue.Queue(maxsize=max(2, HEAR_QUEUE_N))
    _dropped_s[0] = 0.0
    import watch_memory
    sid = watch_memory.session_id()
    hwnd = int(hwnd or watch_memory.snapshot().get('hwnd') or 0)
    _worker = threading.Thread(target=_stt_worker, args=(ears, _stop, _q, sid), daemon=True)
    _worker.start()
    if hwnd and sys.platform == 'win32':
        _thread = threading.Thread(target=_process_loop, args=(ears, _stop, _q, hwnd, sid), daemon=True)
    elif HAS_PA:
        _set_source({'mode':'computer_output', 'status':'listening',
                     'label':'computer playback output; not isolated to one window'}, sid, _stop)
        _thread = threading.Thread(target=_loop, args=(ears, _stop, _q), daemon=True)
    else:
        _set_source({'mode':'unavailable', 'status':'unavailable', 'error':'No audio capture backend'}, sid, _stop)
        return
    _thread.start()


def stop() -> None:
    global _thread, _heard_hook, _worker, _q
    _heard_hook = None
    if _music_sense_on() and os.environ.get("ASTRA_MUSIC_TEMPO_STEADY", "0") == "1":   # watch_music2_pkg
        try:
            import music_sense as _ms_r  # noqa: PLC0415
            _ms_r.steady_reset()
        except Exception as _sre:  # noqa: BLE001
            log.debug("[WATCH HEAR] steady tempo reset skipped: " + str(_sre)[:120])
    _stop.set()
    t = _thread
    _thread = None
    if t is not None:
        t.join(timeout=1.5)
    w = _worker
    _worker = None
    q = _q
    if q is not None:
        try:
            q.put_nowait(None)
        except queue.Full as _qe:
            log.debug("[WATCH HEAR] stop: sentinel not queued, "
                      "worker still chewing a segment: " + str(_qe))
    if w is not None:
        w.join(timeout=2.0)
    _q = None
    with _source_lock:
        _source_state.clear()
        _source_state.update(mode='off', status='off')


def _enqueue(parts, rate: int, target_queue=None, source=None, capture=None) -> None:
    """Hand a finished segment to the STT worker. Never blocks capture."""
    q = target_queue if target_queue is not None else _q
    if q is None or not parts:
        return
    item = (list(parts), rate, time.time(), source, capture)
    while True:
        try:
            q.put_nowait(item)
            return
        except queue.Full:
            try:
                old = q.get_nowait()
            except queue.Empty:
                continue
            if old is not None:
                lost = sum(int(p.size) for p in old[0]) / float(old[1] or 1)
                _dropped_s[0] += lost
                log.warning("[WATCH HEAR] behind: dropped "
                            + str(round(lost, 1)) + "s (total "
                            + str(round(_dropped_s[0], 1)) + "s)")
                # The log is useful to the operator but disappears before the
                # Watch narrative is built. Keep the interval as explicit
                # uncertainty so later speech is not joined across it.
                try:
                    import watch_memory
                    captured_at = float(old[2]) if len(old) > 2 else time.time()
                    old_source = old[3] if len(old) > 3 else None
                    sid = watch_memory.session_id()
                    watch_memory.note_audio_gap(
                        captured_at - lost, captured_at,
                        "The Watch audio queue dropped this soundtrack segment before transcription; "
                        "no reliable transcript is available.",
                        expected_session=sid, source=old_source)
                except Exception as e:  # noqa: BLE001
                    log.debug("[WATCH HEAR] could not persist dropped-audio gap: "
                              + str(e)[:120])


def _stt_worker(ears, stopped=None, source_queue=None, session_id=None) -> None:
    """One consumer: transcription happens here, never in the capture loop."""
    stopped = stopped if stopped is not None else _stop
    q = source_queue if source_queue is not None else _q
    if ears is not None and getattr(ears,'model',None) is not None and os.environ.get('ASTRA_WATCH_ROLLING_ASR','1') != '0':
        from watch_asr import RollingWatchASR
        ears = RollingWatchASR(ears)
    while not stopped.is_set():
        if q is None:
            return
        try:
            item = q.get(timeout=0.5)
        except queue.Empty:
            continue
        if item is None:
            return
        try:
            if stopped.is_set():
                return
            metadata = {'captured_at':item[2]} if len(item) > 2 else {}
            if len(item) > 3 and item[3] is not None:
                metadata['source'] = item[3]
            if len(item) > 4 and item[4] is not None:
                metadata['capture'] = item[4]
            if session_id is not None:
                metadata['session_id'] = session_id
            _flush(item[0], item[1], ears, cancelled=stopped.is_set, **metadata)
        except Exception as e:  # noqa: BLE001
            log.warning("[WATCH HEAR] stt worker: " + str(e)[:120])


def _process_loop(ears, stopped, target_queue, hwnd, sid):
    """Never widen a selected application's capture to computer-wide sound."""
    if _audio_pid_fix_on():   # watch_audio_pid_pkg
        return _process_loop_pid_fix(ears, stopped, target_queue, hwnd, sid)
    from process_audio import ProcessAudioStream
    while not stopped.is_set():
        try:
            with ProcessAudioStream(hwnd, stopped=stopped) as stream:
                source = dict(stream.source, mode='selected_application', status='listening',
                    label='selected application audio; other tabs in the same application may be included')
                _set_source(source, sid, stopped)
                log.info('[WATCH HEAR] selected application pid='+str(source['pid']))
                error = _capture(stream, stream.rate, stream.channels, stopped, target_queue, source)
                if error and not stopped.is_set():
                    raise OSError(error)
        except Exception as error:
            if not stopped.is_set():
                _set_source({'mode':'selected_application', 'status':'unavailable', 'error':str(error)[:250]}, sid, stopped)
                log.warning('[WATCH HEAR] selected application: '+str(error)[:250])
        stopped.wait(2)


def _audio_pid_fix_on() -> bool:
    """watch_audio_pid_pkg: ASTRA_WATCH_AUDIO_PID_FIX (only "1")."""
    return os.environ.get("ASTRA_WATCH_AUDIO_PID_FIX", "0") == "1"


AUDIO_FALLBACK_S = float(os.environ.get("ASTRA_WATCH_AUDIO_FALLBACK_S", "60") or 60)


def _system_fallback(ears, stopped, target_queue, sid, from_pid) -> None:
    """Computer playback output for AUDIO_FALLBACK_S, labelled as not isolated; then the window is retried."""
    sub = threading.Event()
    def until():
        end = time.monotonic() + AUDIO_FALLBACK_S
        while not stopped.wait(0.25) and time.monotonic() < end:
            pass
        sub.set()
    threading.Thread(target=until, name='watch-hear-fallback', daemon=True).start()
    _set_source({'mode':'computer_output', 'status':'listening', 'fallback_from_pid':from_pid,
                 'label':'computer playback output (the selected application gave only silence); not isolated to one window'},
                sid, stopped)
    try:
        _loop(ears, sub, target_queue)
    finally:
        sub.set()


def _process_loop_pid_fix(ears, stopped, target_queue, hwnd, sid):
    """watch_audio_pid_pkg. A Store-app window is heard through the app process that owns its
    CoreWindow, not ApplicationFrameHost. If a candidate gives only digital silence the next one is
    tried; only a frame-hosted window whose every candidate is silent falls back, for a bounded,
    labelled time, to computer playback output. A failed capture still never widens."""
    from process_audio import ProcessAudioStream
    candidate = 0
    while not stopped.is_set():
        silent = None
        try:
            with ProcessAudioStream(hwnd, stopped=stopped, candidate=candidate) as stream:
                source = dict(stream.source, mode='selected_application', status='listening',
                    label='selected application audio; other tabs in the same application may be included')
                _set_source(source, sid, stopped)
                log.info('[WATCH HEAR] selected application pid=' + str(source['pid'])
                         + ' (' + str(source.get('process_name')) + '; window process '
                         + str(source.get('window_process')) + '; candidate '
                         + str(source['candidate'] + 1) + ' of ' + str(source['candidates']) + ')')
                error = _capture(stream, stream.rate, stream.channels, stopped, target_queue, source)
                if stream.silent and not stopped.is_set():
                    silent = stream.source
                elif error and not stopped.is_set():
                    raise OSError(error)
        except Exception as error:
            candidate = 0
            if not stopped.is_set():
                _set_source({'mode':'selected_application', 'status':'unavailable', 'error':str(error)[:250]}, sid, stopped)
                log.warning('[WATCH HEAR] selected application: '+str(error)[:250])
        if silent is not None and not stopped.is_set():
            if silent['candidate'] + 1 < silent['candidates']:
                candidate += 1
                log.warning('[WATCH HEAR] pid=' + str(silent['pid']) + ' gave only silence; trying the next process of this window (candidate '
                            + str(candidate + 1) + ' of ' + str(silent['candidates']) + ')')
                continue
            candidate = 0
            if silent.get('frame_hosted') and HAS_PA:
                log.warning('[WATCH HEAR] every process of this window gave only silence; switching to computer playback output (not isolated) for '
                            + str(int(AUDIO_FALLBACK_S)) + ' s, then retrying the window')
                _system_fallback(ears, stopped, target_queue, sid, silent['pid'])
                log.info('[WATCH HEAR] fallback over; retrying the selected window')
                continue
        stopped.wait(2)


def _loop(ears, stopped=None, target_queue=None) -> None:
    global _warned
    stopped = stopped if stopped is not None else _stop
    pa = pyaudio.PyAudio()
    idxs = find_loopback(pa)
    if not idxs:
        if not _warned:
            log.info("[WATCH HEAR] no loopback device. Headphones: enable "
                     "Stereo Mix or the Realtek 'PC Speaker' recording "
                     "device. Or set ASTRA_WATCH_LOOPBACK_INDEX.")
            _warned = True
        pa.terminate()
        return
    stream = None
    rate = RATE
    ch = 2
    opened = None
    last_err = ""
    for idx in idxs:
        try:
            info = pa.get_device_info_by_index(idx)
        except Exception:
            continue
        name = str(info.get("name") or idx)
        max_ch = int(info.get("maxInputChannels") or 2)
        want_rate = int(info.get("defaultSampleRate") or 48000)
        for try_ch in (2, 1):
            if try_ch > max_ch:
                continue
            for try_rate in (want_rate, 48000, 44100, 16000):
                try:
                    stream = pa.open(
                        format=pyaudio.paInt16,
                        channels=try_ch,
                        rate=int(try_rate),
                        input=True,
                        input_device_index=idx,
                        frames_per_buffer=CHUNK,
                    )
                    rate = int(try_rate)
                    ch = try_ch
                    opened = name
                    break
                except Exception as e:
                    last_err = str(e)[:120]
                    stream = None
            if stream is not None:
                break
        if stream is not None:
            break
    if stream is None:
        log.info("[WATCH HEAR] open failed: " + last_err
                 + " — headphones often need playback on Speakers, "
                 "or enable Recording > PC Speaker.")
        pa.terminate()
        return
    log.info("[WATCH HEAR] on device " + str(opened)
             + " rate=" + str(rate) + " ch=" + str(ch))
    _capture(stream, rate, ch, stopped, target_queue)
    try:
        stream.stop_stream()
        stream.close()
    finally:
        pa.terminate()
    log.info("[WATCH HEAR] off")


def _capture(stream, rate, ch, stopped, target_queue, source=None):
    import uuid
    capture_id = str(uuid.uuid4())
    sample_end = 0
    def enqueue(parts):
        size = sum(part.size for part in parts)
        _enqueue(parts,rate,target_queue,source,
                 {'id':capture_id,'rate':rate,'start':sample_end-size,'end':sample_end})
    buf = []
    voiced = False
    quiet_n = 0
    need_quiet = int(rate / CHUNK * 0.45)
    max_n = int(rate / CHUNK * MAX_S)
    mute_hold = 0
    peak_rms = 0.0
    last_rms_log = time.time()
    def flush_tail():
        """Keep reconnect tails while the session remains active.

        Explicit stop cancels pending decode and attribution; it does not
        continue processing a captured tail after observation was stopped.
        """
        if not buf:
            return
        duration = sum(part.size for part in buf) / float(rate or 1)
        if duration >= MIN_S and not stopped.is_set():
            enqueue(buf)

    try:
        while not stopped.is_set():
            raw = stream.read(CHUNK, exception_on_overflow=False)
            pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            if ch > 1:
                pcm = pcm.reshape(-1, ch).mean(axis=1)
            sample_end += pcm.size
            rms = float(np.sqrt(np.mean(pcm * pcm)))
            if rms > peak_rms:
                peak_rms = rms
            now = time.time()
            mute = not bool((source or {}).get('excludes_astra')) and _her_mouth_playing()
            if now - last_rms_log >= 8.0:
                tag = " voiced" if peak_rms >= SILENCE else " too quiet"
                if mute:
                    tag = tag + " (her mouth)"
                log.info("[WATCH HEAR] rms=" + str(round(peak_rms, 4)) + tag)
                peak_rms = 0.0
                last_rms_log = now
            if mute:
                buf = []
                voiced = False
                mute_hold = int(rate / CHUNK * 0.5)
                continue
            if mute_hold > 0:
                mute_hold -= 1
                buf = []
                voiced = False
                continue
            if rms >= SILENCE:
                voiced = True
                quiet_n = 0
                buf.append(pcm)
            elif voiced:
                quiet_n += 1
                buf.append(pcm)
                if quiet_n >= need_quiet:
                    if not stopped.is_set():
                        enqueue(buf)
                    buf = []
                    voiced = False
                    quiet_n = 0
            if len(buf) >= max_n:
                if not stopped.is_set():
                    enqueue(buf)
                # mid-speech hard cut: carry a little tail so the word
                # under the knife survives into the next segment
                keep = int(rate / CHUNK * OVERLAP_S)
                buf = buf[-keep:] if keep > 0 else []
                quiet_n = 0
    except Exception as e:
        log.debug("[WATCH HEAR] loop: " + str(e))
        return str(e)
    finally:
        flush_tail()
    return ''


def _tiny_whisper():
    """Watch captions: tiny.en, not the mic's base model."""
    global _tiny
    if _tiny is not None:
        return _tiny
    try:
        from faster_whisper import WhisperModel  # noqa: PLC0415
        log.info("[WATCH HEAR] Whisper tiny.en int8 (Watch only)")
        _tiny = WhisperModel("tiny.en", device="cpu", compute_type="int8")
    except Exception as e:
        log.debug("[WATCH HEAR] tiny.en skip: " + str(e)[:120])
        _tiny = False
    return _tiny if _tiny is not False else None


def _music_sense_on() -> bool:
    """watch_music_pkg: ASTRA_WATCH_MUSIC_SENSE (only "1"). Off: music_sense is never imported."""
    return os.environ.get("ASTRA_WATCH_MUSIC_SENSE", "0") == "1"


def _to_16k(pcm, rate: int):
    """Adapter. The law is watch_law.to_whisper_pcm."""
    return to_whisper_pcm(pcm, rate)


def _whisper_tiny(pcm, rate: int) -> str:
    model = _tiny_whisper()
    if model is None or pcm is None:
        return ""
    x, _r = _to_16k(pcm, rate)
    if _music_sense_on():   # watch_music_pkg: low-confidence segments are dropped, not kept as heard
        import music_sense as _ms  # noqa: PLC0415
        return _ms.gated_transcribe(model, x, label="tiny") or ""
    try:
        segs, _info = model.transcribe(
            x, language="en", beam_size=1,
            condition_on_previous_text=False, vad_filter=True,
        )
        return " ".join(s.text for s in segs).strip()
    except Exception:
        return ""


def _flush(parts, rate: int, ears, session_id=None, captured_at=None, source=None, capture=None, cancelled=None) -> None:
    is_cancelled = cancelled if callable(cancelled) else _stop.is_set
    if is_cancelled():
        return
    captured_at = time.time() if captured_at is None else captured_at
    heard_hook = _heard_hook
    if not parts:
        return
    x = np.concatenate(parts)
    dur = float(x.size) / float(rate)
    if dur < MIN_S:
        return
    x, stt_rate = _to_16k(x, rate)
    text = ""
    emotion = ""
    event = ""
    src = ""
    gap_reason = ""
    weak_asr = False
    try:
        import sense_voice as _sv  # noqa: PLC0415
        hit = _sv.decode(x, rate=stt_rate) if _sv.available() else None
    except Exception:
        hit = None
    if hit:
        text = str(hit.get("text") or "")
        emotion = str(hit.get("emotion") or "")
        event = str(hit.get("event") or "")
        if event == "speech":
            event = ""
        if event and not text:
            text = "[" + event + "]"
        if text:
            src = "sense"
    if not text and ears is not None and hasattr(ears, "transcribe_pcm"):
        try:
            if hasattr(ears,'transcribe_watch_pcm'):
                import watch_memory
                text = str(ears.transcribe_watch_pcm(x,rate=stt_rate,captured_at=captured_at,
                    source=source,capture=capture,
                    source_changed_at=watch_memory.snapshot().get('source_changed_at')) or '')
            else:
                text = str(ears.transcribe_pcm(x, rate=stt_rate) or "")
        except Exception:
            text = ""
        if text:
            src = "base"
    if not text:
        text = _whisper_tiny(x, stt_rate)
        if text:
            src = "tiny"
    # watch_music_pkg ASTRA_WATCH_MUSIC_SENSE: a real sound tagger (music_sense, YAMNet on the CPU) says what
    # the clip is. Off: _msense is False, _mtag stays None and every line below runs as before.
    _msense = _music_sense_on()
    _mtag = None
    _mdesc = ""
    if _msense:
        try:
            import music_sense as _ms  # noqa: PLC0415
            _mtag = _ms.tag(x)
            if _mtag and (_mtag.get("event") in ("music", "singing") or (text and _mtag.get("lyrics"))):
                if _ms.tempo_steady_on():   # watch_music2_pkg: one running tempo/key per track, not per clip
                    import watch_memory as _wm_t  # noqa: PLC0415
                    _track = (session_id, _wm_t.snapshot().get('source_changed_at'))
                    _mdesc = _ms.describe_text(_ms.steady(_ms.describe(x, rate=stt_rate), track=_track))
                else:
                    _mdesc = _ms.describe_text(_ms.describe(x, rate=stt_rate))
        except Exception as _mse:  # noqa: BLE001
            log.debug("[WATCH HEAR] sound tagger skipped: " + str(_mse)[:120])
            _mtag = None
        if _mtag and _mtag.get("laughter_confirmed") and not event:
            event = "laughter"
    if not text and _msense:
        if _mtag:
            if _mtag.get("laughter_confirmed"):
                event = "laughter"
                text = "[laughter]"
            elif _mtag.get("event") in ("singing", "music"):
                event = str(_mtag["event"])
                text = "[" + event + ((": " + _mdesc) if _mdesc else "") + "]"
            elif _mtag.get("noise"):
                event = "noise"
                text = "[" + str(_mtag["noise"]) + "]"
        else:
            # no tagger: the envelope guess may still say a sound happened, never that it was laughter
            try:
                from ears import guess_non_speech  # noqa: PLC0415
                noise = guess_non_speech(x, rate=stt_rate)
            except Exception:
                noise = None
            if noise in ("laughter", "an animal", "a noise"):
                event = "noise"
                text = "[noise]"
    elif not text:
        try:
            from ears import guess_non_speech  # noqa: PLC0415
            noise = guess_non_speech(x, rate=stt_rate)
        except Exception:
            noise = None
        if noise in ("laughter", "an animal", "a noise"):
            event = "laughter" if noise == "laughter" else "noise"
            text = "[" + event + "]"
    if is_cancelled():
        return
    if text and not str(text).startswith("["):
        try:
            import watch_memory as _wm  # noqa: PLC0415
            if not (source or {}).get('excludes_astra') and _wm.is_own_line(text, captured_at=captured_at):
                log.info("[WATCH HEAR] skip own voice")
                return
            if _wm.is_weak_heard(text):
                # A short line can be perfectly valid dialogue ("No", a name,
                # or the end of a sentence).  Treat it as lower-confidence
                # evidence instead of deleting it and manufacturing an audio
                # gap.  Repetition/filler checks still remain available to
                # callers that need a speak-worthiness gate.
                weak_asr = True
                # Keep the historical "skip weak STT" marker in the source
                # and logs for operators, but skip only the speak-aloud gate;
                # the transcript itself is retained as uncertain evidence.
                log.info("[WATCH HEAR] skip weak STT gate; retain: " + str(text)[:60])
        except Exception as _we:  # noqa: BLE001
            log.debug("[WATCH HEAR] watch_memory own/weak-line filter "
                      "unavailable, line kept as heard: " + str(_we)[:120])
    if not text and not event:
        try:
            import watch_memory as _wm_gap  # noqa: PLC0415
            _wm_gap.note_audio_gap(
                captured_at - dur, captured_at,
                gap_reason or ("No reliable transcript returned for this captured soundtrack segment; "
                               "it may be silence, music, or an ASR miss."),
                expected_session=session_id, source=source)
        except Exception as _ge:  # noqa: BLE001
            log.debug("[WATCH HEAR] could not persist no-transcript gap: "
                      + str(_ge)[:120])
        return
    _voice_name = ""
    import watch_memory as _session_memory
    if session_id is not None and _session_memory.session_id() != session_id:
        return
    try:
        # Watch listens for people she KNOWS (Jasper, 2026-08-24):
        # his voice in a video is still his voice. Higher bar than
        # the live mic -- compressed audio and music bleed earn
        # scepticism: confident-or-silent, never a guessed name.
        import voices as _vv  # noqa: PLC0415
        import person_memory
        allowed = {profile["canonical_name"] for profile in person_memory.list_profiles()
                   if profile.get("biometric_consent", {}).get("voice") is True}
        _emb = _vv.embed(x)
        if is_cancelled():
            return
        _nm, _sc = _vv.identify(_emb, allowed_names=allowed)
        if _nm and _sc >= 0.86 and person_memory.permitted(_nm, "voice"):
            _voice_name = str(_nm)
    except Exception as _ve:  # noqa: BLE001
        log.debug("[WATCH HEAR] voice id skipped, speaker stays "
                  "unnamed: " + str(_ve)[:120])
    if is_cancelled():
        return
    try:
        import tone as _tone  # noqa: PLC0415
        sample = _tone.measure(x, rate=stt_rate, text=text)
        if _voice_name:
            sample["voice"] = _voice_name
        if emotion:
            sample["label"] = (str(sample.get("label") or "") + " " + emotion).strip()
        if event and event not in ("speech", "noise"):
            sample["label"] = (str(sample.get("label") or "") + " " + event).strip()
        if weak_asr:
            sample["audio_quality"] = "weak_asr"
            sample["label"] = (str(sample.get("label") or "") + " uncertain").strip()
        _tone.learn(sample, speaker=_voice_name)
    except Exception:
        sample = {"label": emotion or event}
    _lyric = False
    if _msense and _mtag and text and not str(text).startswith("[") and _mtag.get("lyrics"):
        # watch_music_pkg: words over music or singing are lyrics as heard by speech recognition: uncertain
        _lyric = True
        sample["audio_quality"] = "lyrics, uncertain"
        sample["label"] = (str(sample.get("label") or "") + " lyrics, uncertain"
                           + ((" (" + _mdesc + ")") if _mdesc else "")).strip()
    if is_cancelled():
        return
    if text or event:
        sample['captured_at'] = captured_at
        sample['source'] = source
        sample['duration_s'] = dur
        sample['kind'] = 'sound_event' if not text or (event and text == '['+event+']') else 'transcript'
        tag = str(sample.get("label") or event or "")
        log.info("[WATCH HEAR] " + (src + " " if src else "")
                 + (text or event)[:80]
                 + ((" [" + tag + "]") if tag else ""))
        try:
            import watch_memory as _wm  # noqa: PLC0415
            if not _wm.note_heard(text or ("[" + event + "]"), sample, expected_session=session_id):
                return
        except Exception as _ne:  # noqa: BLE001
            log.debug("[WATCH HEAR] heard line not written to watch_memory: "
                      + str(_ne)[:120])
        # Laughter on screen teaches her what others find funny:
        # tie it to the line spoken just before it.
        try:
            if ((_mtag is not None and bool(_mtag.get("laughter_confirmed"))) if _msense   # watch_music_pkg
                    else "laugh" in (str(event or "") + " " + str(text or "")).lower()):
                import humour as _hmo  # noqa: PLC0415
                import watch_memory as _wm2  # noqa: PLC0415
                _live = _wm2.snapshot()
                _heard = list(_live.get("heard") or [])
                _trig = ""
                for _row in reversed(_heard[:-1]):
                    _t = str(_row.get("text") or "")
                    if _t and not _t.startswith("["):
                        _trig = _t
                        break
                _who = _voice_name or "someone on screen"
                _hmo.note_theirs(
                    _who, _trig,
                    "watch:" + str(_live.get("title") or "")[:40])
                if _voice_name and _trig:
                    import people as _ppl  # noqa: PLC0415
                    _ppl.note_fact(_voice_name,
                                   "laughed at: " + _trig[:120],
                                   source="observed", category="humour")
        except Exception as _le:  # noqa: BLE001
            log.debug("[WATCH HEAR] laughter not tied back to a line: "
                      + str(_le)[:120])
        try:
            import waking_mind as _wmk  # noqa: PLC0415
            _wmk.note_sound("watch-speech")
        except Exception as _ke:  # noqa: BLE001
            log.debug("[WATCH HEAR] waking_mind sound nudge skipped: "
                      + str(_ke)[:120])
        hook = heard_hook
        line = str(text or "").strip()
        if _lyric and line and not line.startswith("["):
            line = "(lyrics, uncertain) " + line
        if hook and line and not line.startswith("["):
            try:
                threading.Thread(target=hook, args=(line,), daemon=True).start()
            except Exception as _he:  # noqa: BLE001
                log.debug("[WATCH HEAR] heard-hook thread not started: "
                          + str(_he)[:120])
