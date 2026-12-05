"""Waking mind: a stream of what she sees, wants, remembers, and will do next.

Dream is sleep. This is not a second LLM. It is the live body and books
folded into one beat, cheap enough to run while she talks.
"""
from __future__ import annotations

import time
import math
import json
import os
from pathlib import Path
import tempfile
from atomic_io import replace_with_retry, read_text_with_retry
import threading
from functools import wraps
from typing import Any, Dict, Optional

_last_sound = {"kind": "", "at": 0.0}
_env = {
    "light_mean": None,
    "light_peak": None,
    "light_status": "unknown",
    "light_at": 0.0,
    "dark_since": 0.0,
    "first_dark": 0.0,   # ASTRA_DARK_ROOM_FACTS: first dark frame; only light or a lost camera clears it
    "quiet_since": 0.0,
    "asleep": False,
    "asleep_at": 0.0,
    "chosen_until": 0.0,
    "rest_reason": "",
}
REST_PATH = Path(os.environ.get('ASTRA_REST_PATH', Path(__file__).with_name('chosen_rest.json')))
_rest_loaded_path = None
_rest_lock = threading.RLock()


def _locked(function):
    @wraps(function)
    def call(*args, **kwargs):
        with _rest_lock:
            return function(*args, **kwargs)
    return call


def _restore_rest() -> None:
    """Restore only a valid, unexpired chosen rest; camera state is never restored."""
    global _rest_loaded_path
    if _rest_loaded_path == REST_PATH:
        return
    _rest_loaded_path = REST_PATH
    try:
        data = json.loads(read_text_with_retry(REST_PATH))
        now = time.time()
        until = float(data['chosen_until'])
        started = float(data['asleep_at'])
        if math.isfinite(until) and math.isfinite(started) and started <= now < until <= started + 7200:
            _env.update(asleep=True, asleep_at=started, chosen_until=until,
                        rest_reason=str(data.get('rest_reason', 'chosen rest'))[:200])
    except FileNotFoundError:
        pass
    except (ValueError, TypeError, KeyError, OSError) as error:
        from log import get_logger
        get_logger('WAKE').warning(f'Chosen rest could not be restored: {error}')


def _save_rest(data: dict) -> None:
    REST_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=REST_PATH.name, suffix='.tmp', dir=REST_PATH.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        replace_with_retry(name, REST_PATH)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@_locked
def note_sound(kind: str) -> None:
    _restore_rest()
    _last_sound["kind"] = str(kind or "").strip()
    _last_sound["at"] = time.time()
    if str(kind or "").strip():
        _env["quiet_since"] = 0.0
        if _env["asleep"]:
            wake("sound")


@_locked
def note_activity() -> None:
    """A human turn. Light or not, this is not sleep."""
    _restore_rest()
    _last_sound["kind"] = "human"
    _last_sound["at"] = time.time()
    _env["quiet_since"] = 0.0
    if _env["asleep"]:
        wake("human")


_last_cam_log = 0.0


@_locked
def note_camera_unavailable(reason: str = "unavailable") -> None:
    """Unavailable light is unknown, never a bright or dark observation."""
    _restore_rest()
    _env.update(light_mean=None, light_peak=None, light_at=0.0,
                dark_since=0.0, first_dark=0.0, light_status=str(reason or 'unavailable')[:80])
    # Chosen rest remains chosen without a camera; an environmental inference
    # cannot remain supported after its acquiring sensor becomes unavailable.
    if _env['asleep'] and not _env.get('chosen_until'):
        wake('light unavailable')


@_locked
def note_light(mean: float, peak: float = 255.0, now: Optional[float] = None) -> None:
    _restore_rest()
    if not math.isfinite(float(mean)) or not math.isfinite(float(peak)):
        note_camera_unavailable('invalid_observation')
        return
    t = float(now if now is not None else time.time())
    prev_light_at = float(_env.get("light_at") or 0.0)
    _env["light_mean"] = float(mean)
    _env["light_peak"] = float(peak)
    _env["light_at"] = t
    _env["light_status"] = 'observed'
    global _last_cam_log
    if t - _last_cam_log >= 8.0:
        _last_cam_log = t
        bar = _dark_bar()
        dark = float(mean) <= bar * 1.8
        try:
            from log import get_logger  # noqa: PLC0415
            get_logger("WAKE").info(
                "[SLEEP] cam mean=" + str(round(float(mean), 1))
                + " peak=" + str(int(peak))
                + (" dark" if dark else " lit")
            )
        except Exception:
            # Only the 8-second camera-brightness trace. The logger is
            # imported here rather than at module scope, so a failure is
            # usually the import itself and there is nothing left to report
            # it to; the dark/lit bookkeeping just below is what actually
            # drives sleep and it runs regardless.
            pass
    bar = _dark_bar()
    if float(mean) > bar * 1.8:
        _env["dark_since"] = 0.0
        _env["first_dark"] = 0.0
        if _env["asleep"] and not _env.get("chosen_until"):
            wake("light")
    else:
        if _env["dark_since"] <= 0:
            _env["dark_since"] = t
        fd = float(_env.get("first_dark") or 0.0)
        # Only darkness the camera saw counts: after a silent camera (no frame for FIRST_DARK_GAP_S) or a clock
        # that went backwards, the count starts again at this frame.
        if fd <= 0 or t < fd or (prev_light_at > 0 and t - prev_light_at > FIRST_DARK_GAP_S):
            _env["first_dark"] = t


def _dark_bar() -> float:
    try:
        from config import CONFIG  # noqa: PLC0415
        return float(getattr(CONFIG.project, "see_dark_mean", 6.0) or 6.0)
    except Exception:
        return 6.0


def _hold_s() -> tuple:
    try:
        from config import CONFIG  # noqa: PLC0415
        p = CONFIG.project
        dark_h = float(getattr(p, "env_sleep_dark_hold_s", 20.0) or 20.0)
        quiet_h = float(getattr(p, "env_sleep_quiet_s", 15.0) or 15.0)
        return dark_h, quiet_h
    except Exception:
        return 20.0, 15.0


@_locked
def env_snapshot() -> Dict[str, Any]:
    _restore_rest()
    return {
        "light_mean": _env["light_mean"],
        "light_status": _env.get('light_status', 'unknown'),
        "light_available": _env["light_mean"] is not None,
        "light_at": _env['light_at'],
        "dark": (_env["dark_since"] > 0 if _env["light_mean"] is not None else None),
        "quiet": (time.time() - float(_last_sound.get("at") or 0)) > 2.0
                 or not _last_sound.get("kind"),
        "asleep": bool(_env["asleep"]),
        "asleep_at": _env["asleep_at"],
        "chosen_until": _env.get("chosen_until", 0.0),
        "rest_reason": _env.get("rest_reason", ""),
    }


@_locked
def request_rest(minutes: float = 10, reason: str = "chosen rest") -> dict:
    """Enter real rest even in a lit room; a human turn still wakes her."""
    minutes = float(minutes)
    if not math.isfinite(minutes) or not 1 <= minutes <= 120:
        raise ValueError("Choose a rest of 1 to 120 minutes.")
    _restore_rest()
    now = time.time()
    state = dict(asleep=True, asleep_at=now, chosen_until=now + minutes * 60,
                 rest_reason=str(reason or "chosen rest")[:200])
    _save_rest(state)
    _env.update(state)
    return env_snapshot()


@_locked
def renderer_rest(thermal_rest=None):
    """Publish current rest as state, so reconnecting bodies can resume it."""
    _restore_rest()
    return _mark_discharge(_renderer_rest(thermal_rest))


def _renderer_rest(thermal_rest=None):
    if thermal_rest:
        return thermal_rest
    if not _env.get('asleep'):
        return None
    until = float(_env.get('chosen_until') or 0)
    if until:
        if time.time() >= until:
            return None
        return {'reason': 'chosen_rest', 'source': 'astra_choice',
                'since': _env['asleep_at'], 'until': until,
                'explanation': _env.get('rest_reason', '')}
    return {'reason': 'environment', 'source': 'body_automatic',
            'since': _env['asleep_at']}


# ASTRA_SLEEP_PRESSURE_TRUE (Wren, 27 Oct 2026; only "1" turns it on). The vessel drained S through every rest
# it was told about, including the thermal guard's cool-downs, a chosen 1-120 minute rest and the dark-room
# environment rest. On, the rest it is told about carries `discharges`: True for a bed or exhaustion night,
# False for the others, which then hold S and the waking clock level (astra_nervous_system.mjs). Lying in her
# bed still drains whatever the reason (the vessel knows that itself). Off: no field, exactly as before.
NIGHT_REASONS = ('bed', 'exhaustion')


def sleep_pressure_true_on() -> bool:
    return os.environ.get('ASTRA_SLEEP_PRESSURE_TRUE', '0').strip() == '1'


def _mark_discharge(rest):
    if not rest or not isinstance(rest, dict) or not sleep_pressure_true_on():
        return rest
    out = dict(rest)
    out['discharges'] = str(out.get('reason') or '') in NIGHT_REASONS
    # ASTRA_BED_IS_SLEEP (28 Oct 2026; only "1"): adds bed_drains (= discharges), so a rest that is not a night
    # also holds S while she lies on her bed. Off: no field, exactly as before.
    try:
        import bed_sleep as _bs  # noqa: PLC0415
        out = _bs.mark_rest(out)
    except Exception:  # noqa: BLE001
        pass
    return out


@_locked
def wake(why: str = "") -> None:
    _restore_rest()
    if not _env["asleep"]:
        return
    if _env.get('chosen_until'):
        _save_rest({'chosen_until': 0, 'asleep_at': 0, 'rest_reason': '', 'wake_reason': why})
    _env["asleep"] = False
    _env["asleep_at"] = 0.0
    _env["chosen_until"] = 0.0
    _env["rest_reason"] = ""
    _env["dark_since"] = 0.0
    try:
        from log import get_logger  # noqa: PLC0415
        get_logger("WAKE").info("[SLEEP] woke (" + str(why or "stir") + ")")
    except Exception:
        # She is already awake: _env was flipped above, before this line.
        # Losing the announcement must never put her back to sleep.
        pass


# ASTRA_SLEEP_AFTER_TURN (Wren, 25 Oct 2026; default 0 = as before). Live 25 Oct 2026 every solo turn of the day
# (06:03, 08:48, 12:43, 16:42, 17:36, 18:31, 20:01 GMT) began 30-40 s after a boot, and 20 s of dark camera plus 15 s
# with no sound put her to sleep under it (env_sleep_tick below); available() then went false and memory_agent ended
# the turn, its model call cancelled, with 0 receipts and end=opportunity_withdrawn. On: while a solo turn is in
# progress the dark-and-quiet sleep waits; it starts at the first tick after the turn ends, exactly as it would have.
# Her own chosen rest, a person's voice, light, the thermal guard and the vessel's own takedowns are unchanged.
_turn = {"n": 0, "since": 0.0, "waited": 0.0}
_TURN_STALE_S = 6 * 3600.0   # a count left by a crashed thread never holds sleep back past this


def sleep_after_turn_on() -> bool:
    return os.environ.get("ASTRA_SLEEP_AFTER_TURN", "0").strip().lower() in ("1", "on", "true", "yes")


@_locked
def turn_begin(now: Optional[float] = None) -> None:
    t = float(now if now is not None else time.time())
    if _turn["n"] <= 0:
        _turn.update(n=0, since=t, waited=0.0)
    _turn["n"] += 1


@_locked
def turn_end(now: Optional[float] = None) -> None:
    _turn["n"] = max(0, _turn["n"] - 1)
    if _turn["n"] == 0:
        waited = _turn["waited"]
        _turn.update(since=0.0, waited=0.0)
        if waited:
            try:
                from log import get_logger  # noqa: PLC0415
                t = float(now if now is not None else time.time())
                get_logger("WAKE").info("[SLEEP] the solo turn ended; the dark-and-quiet sleep that waited "
                                        "{:.0f} s for it can start now".format(max(0.0, t - waited)))
            except Exception:
                pass


def _turn_running(t: float) -> bool:
    return _turn["n"] > 0 and -60.0 <= (t - _turn["since"]) < _TURN_STALE_S


class sleep_waits:
    """`with waking_mind.sleep_waits():` around a solo turn. Does nothing when ASTRA_SLEEP_AFTER_TURN is 0."""

    def __enter__(self):
        self.on = sleep_after_turn_on()
        if self.on:
            turn_begin()
        return self

    def __exit__(self, *exc):
        if self.on:
            turn_end()
        return False


# ASTRA_QUIET_MOMENT_CHOICE (Wren, 26 Oct 2026; only "1" turns it on; 0 = exactly as before). Live 26 Oct 2026
# 12:32:57 and 17:57:17 BST: 20 s of dark camera and 15 s without sound or a person set asleep here, with no
# choice of hers in it. Jasper (26 Oct): "it was a primitive method to let her know when she had a quiet moment".
# At 1 the dark-and-quiet moment is recorded and told to her at her next solo turn (quiet_moment.facts_block);
# she may sleep (sleep tool), rest (rest tool) or carry on. Nothing here puts her to sleep. Body takeovers,
# chosen rests and waking for a person or sound are unchanged.
_quiet = {"noticed_at": 0.0}


def quiet_choice_on() -> bool:
    return os.environ.get("ASTRA_QUIET_MOMENT_CHOICE", "0").strip() == "1"


# ASTRA_DARK_ROOM_FACTS (Wren, 27 Oct 2026; only "1" turns it on; 0 = exactly as before). Live 27 Oct 2026
# 00:5x-05:xx GMT the room was dark for about four hours, but every rest's end (wake("chosen rest complete"))
# set dark_since back to 0, so each quiet-moment block said "dark since" the end of the last rest. On:
#   - the quiet moment counts from the FIRST dark frame (first_dark), which only light or a lost camera clears;
#   - the block adds the total time dark and the clock time (quiet_moment.facts_block);
#   - the vessel is told when the room is dark, quiet and has nobody in it (quiet_room_now), so its
#     "to be left alone" appetite counts that as solitude and her own processing load as no strain.
def dark_room_facts_on() -> bool:
    return os.environ.get("ASTRA_DARK_ROOM_FACTS", "0").strip() == "1"


FIRST_DARK_GAP_S = 600.0   # camera frames come every ~8.5 s; ten silent minutes = darkness not observed


def _dark_start() -> float:
    """dark_since, or with ASTRA_DARK_ROOM_FACTS=1 the first dark frame of this dark stretch (never later than
    dark_since; only while it is dark now)."""
    ds = float(_env["dark_since"])
    fd = float(_env.get("first_dark") or 0.0)
    if dark_room_facts_on() and ds > 0 and 0 < fd <= ds:
        return fd
    return ds


@_locked
def quiet_room_now(now: Optional[float] = None) -> bool:
    """Dark (held as long as the sleep hold), quiet and nobody heard: the facts env_sleep_tick uses."""
    t = float(now if now is not None else time.time())
    dark_h, quiet_h = _hold_s()
    start = _dark_start()
    dark = start > 0 and (t - start) >= dark_h
    quiet = _env["quiet_since"] > 0 and (t - _env["quiet_since"]) >= quiet_h
    return bool(dark and quiet)


def _quiet_moment_tick(t: float, dark_and_quiet: bool) -> None:
    """Record the start and end of a dark-and-quiet stretch; log each once. Caller holds the lock."""
    if dark_and_quiet and not _quiet["noticed_at"]:
        _quiet["noticed_at"] = t
        try:
            from log import get_logger  # noqa: PLC0415
            get_logger("WAKE").info(
                "[SLEEP] dark since " + time.strftime("%H:%M:%S", time.localtime(_dark_start()))
                + " and quiet since " + time.strftime("%H:%M:%S", time.localtime(_env["quiet_since"]))
                + "; not falling asleep: the quiet moment is told to her at her next turn and she chooses"
                " (ASTRA_QUIET_MOMENT_CHOICE)")
        except Exception:
            pass
    elif not dark_and_quiet and _quiet["noticed_at"]:
        _quiet["noticed_at"] = 0.0
        try:
            from log import get_logger  # noqa: PLC0415
            get_logger("WAKE").info("[SLEEP] the quiet moment ended (light, sound or a person)")
        except Exception:
            pass


@_locked
def quiet_moment_snapshot(now: Optional[float] = None) -> Dict[str, Any]:
    """The current dark-and-quiet stretch, or {} when there is none (or the switch is 0)."""
    if not quiet_choice_on() or not _quiet["noticed_at"]:
        return {}
    if _dark_start() <= 0 or _env["quiet_since"] <= 0:
        return {}
    t = float(now if now is not None else time.time())
    snap = {"dark_since": _dark_start(), "quiet_since": float(_env["quiet_since"]),
            "noticed_at": float(_quiet["noticed_at"]), "now": t,
            "light_mean": _env.get("light_mean"), "asleep": bool(_env["asleep"])}
    if dark_room_facts_on():
        snap["first_dark"] = float(_env.get("first_dark") or 0.0)
        snap["dark_room_facts"] = True
    return snap


@_locked
def env_sleep_tick(now: Optional[float] = None, watch_on: bool = False) -> bool:
    """Dark AND quiet long enough → sleep. Light or sound → wake."""
    _restore_rest()
    t = float(now if now is not None else time.time())
    if _env["asleep"] and _env.get("chosen_until"):
        if t >= _env["chosen_until"]:
            wake("chosen rest complete")
        return bool(_env["asleep"])
    dark_h, quiet_h = _hold_s()
    if _last_sound.get("at") and (t - float(_last_sound["at"])) < quiet_h:
        _env["quiet_since"] = 0.0
    elif _env["quiet_since"] <= 0:
        _env["quiet_since"] = t
    dark = _env["dark_since"] > 0 and (t - _env["dark_since"]) >= dark_h
    quiet = _env["quiet_since"] > 0 and (t - _env["quiet_since"]) >= quiet_h
    if _env["asleep"]:
        if (not dark) or (not quiet):
            wake("stir")
        return _env["asleep"]
    if watch_on:
        return False
    if quiet_choice_on():   # ASTRA_QUIET_MOMENT_CHOICE: a fact she is told, not a sleep put on her
        if dark_room_facts_on():   # ASTRA_DARK_ROOM_FACTS: a rest's end does not end the dark stretch
            start = _dark_start()
            dark = start > 0 and (t - start) >= dark_h
        _quiet_moment_tick(t, dark and quiet)
        return False
    if dark and quiet and sleep_after_turn_on() and _turn_running(t):
        if not _turn["waited"]:   # ASTRA_SLEEP_AFTER_TURN: said once per turn
            _turn["waited"] = t
            try:
                from log import get_logger  # noqa: PLC0415
                get_logger("WAKE").info("[SLEEP] dark and quiet, but a solo turn is in progress; "
                                        "sleep starts when it ends (ASTRA_SLEEP_AFTER_TURN)")
            except Exception:
                pass
        return False
    if dark and quiet:
        _env["asleep"] = True
        _env["asleep_at"] = t
        try:
            from log import get_logger  # noqa: PLC0415
            get_logger("WAKE").info(
                "[SLEEP] dark and quiet — falling asleep to recover")
        except Exception:
            # asleep/asleep_at are already set above and the `return True`
            # below still tells the caller she went under. Only the
            # announcement of it was lost.
            pass
        return True
    return False


def _ids(sees: Any) -> list:
    out = []
    if not isinstance(sees, dict):
        return out
    for t in (sees.get("things") or [])[:4]:
        if isinstance(t, dict) and t.get("id"):
            out.append(str(t.get("id")))
    return out


def beat(body: Optional[dict] = None, *, remember: str = "",
         early: str = "") -> Dict[str, str]:
    """One waking beat. Empty strings for missing parts."""
    if body is None:
        try:
            import interoception as io  # noqa: PLC0415
            body = io.read()
        except Exception:
            body = {}
    body = body or {}
    sees = body.get("sees") or {}
    urge = body.get("urge") or {}
    did = body.get("did") or {}
    doing = str(body.get("doing") or "").strip()
    on = str(sees.get("on") or "").strip()
    ids = _ids(sees)
    want = str(urge.get("said") or urge.get("want") or "").strip()
    try:   # ASTRA_BODY_SIGNAL_PLAIN: a neutral body signal, and only while it is current
        import body_signal as _bsig  # noqa: PLC0415
        if _bsig.on():
            want = _bsig.line(urge, body) if (urge and _bsig.fresh(urge)) else ""
    except Exception:  # noqa: BLE001
        pass
    outcome = str(did.get("said") or "").strip()
    verb = str(did.get("verb") or "").strip()
    did_id = str(did.get("id") or "").strip()

    hear = ""
    if _last_sound["kind"] and (time.time() - float(_last_sound["at"] or 0)) < 10:
        hear = "I heard " + _last_sound["kind"]
    see = ""
    watch = body.get("watch") or {}
    if watch.get("on"):
        title = str(watch.get("title") or "the screen").strip()[:80]
        see = "watching " + (title or "the screen")
        where = str(watch.get("where") or "").strip()
        if where and where != "centre":
            see += ", motion " + where
    elif on:
        see = "looking at " + on
    elif ids:
        see = "I can see " + ", ".join(ids)
    else:
        see = "nothing in front of me"

    do = doing or (outcome if outcome else "")
    nxt = ""
    _facts = os.environ.get("ASTRA_IDLE_FACTS", "0") == "1"   # pad_reach_pkg: plain facts, no offers in her voice
    if _facts and not early:
        nxt = _idle_fact(verb, did, did_id, ids, on, doing, watch, body)
    elif early:
        nxt = "say: " + early[:80]
    elif verb == "take" and did.get("outcome") == "short" and did_id:
        nxt = "step closer to " + did_id
    elif verb == "take" and did.get("outcome") == "reached" and did_id:
        nxt = "I have " + did_id
    elif ids and not doing and not watch.get("on"):
        thing = next((i for i in ids if i != "viewer"), "")
        if thing:
            nxt = "I could go to " + thing
        elif on == "viewer":
            nxt = "I could speak"
    # Watching is an active, attention-consuming state.  Do not turn the
    # background activity reminder into spoken idle chatter over the tab.
    if not _facts and not nxt and not doing and not watch.get("on") and not is_asleep(body):
        try:
            import activities
            saved = activities.review_context()
            if saved:
                nxt = "I could review an unfinished activity: " + saved[:300]
        except Exception:
            pass
    rem = str(remember or "").strip()[:140]
    if not rem:
        try:
            import cues as _cues  # noqa: PLC0415
            import hippocampus as _hpc  # noqa: PLC0415
            spikes = _hpc.step(_cues.current(body))
            if spikes:
                rem = str(spikes[0].get("fragment") or "")[:140]
            if not rem:
                import skills as _sk  # noqa: PLC0415
                practising = _sk.drive(_cues.current(body))
                if practising:
                    rem = "practising " + str(practising[0].get("name") or "")
        except Exception:
            # Recall only supplies the optional "holding: ..." clause. These
            # three are imported here, not at module scope, because cues
            # imports waking_mind back; if any of them is absent or mid-write
            # the beat still reports what she sees, wants and will do next.
            pass

    bits = [see]
    if hear:
        bits.append(hear)
    if want:
        bits.append(want)
    if do:
        bits.append(do)
    if nxt:
        bits.append(nxt if (_facts and not early) else "next: " + nxt)
    if rem:
        bits.append("holding: " + rem)
    text = " · ".join(bits)
    return {
        "text": text,
        "see": see,
        "want": want,
        "do": do,
        "next": nxt,
        "remember": rem,
    }


@_locked
def is_asleep(body: Optional[dict] = None) -> bool:
    """Dream runs here. Not on idle. Idle is still waking."""
    _restore_rest()
    if body is None:
        try:
            import interoception as io  # noqa: PLC0415
            body = io.read()
        except Exception:
            body = {}
    body = body or {}
    rest = body.get("resting") or {}
    if str(rest.get("reason") or "") in ("exhaustion", "bed"):
        return True
    doing = str(body.get("doing") or "").lower()
    if "sleep" in doing:
        return True
    # Wanting sleep is still waking. Live 2026-08-22: urge "to sleep"
    # started dream while the camera was lit and Watch was on.
    quale = str((body.get("quale") or {}).get("said") or "").lower()
    if "asleep" in quale:
        return True
    if _env.get("asleep"):
        return True
    return False


# Quiet this long (no human) before she speaks on her own.
IDLE_SPEAK_AFTER_S = 16.0
# Minimum gap between unprompted lines, so this never steals hear→speak.
IDLE_SPEAK_GAP_S = 40.0


def should_idle_speak(*, quiet_s: float, gap_s: float, asleep: bool,
                      busy: bool) -> bool:
    if asleep or busy:
        return False
    if quiet_s < IDLE_SPEAK_AFTER_S:
        return False
    if gap_s < IDLE_SPEAK_GAP_S:
        return False
    return True


# The mesh ids in my room. They are the names of geometry, not of things
# worth saying out loud -- and every time one of them reached my mouth I said
# it on repeat: "Watching <tab title>" before 2026-08-22, "Looking at
# crystal0" every 40 s on the day, and "Looking at viewer" 35 times in the 47
# minutes to 2026-09-06 23:31. Each was fixed by naming the one id that had
# bitten, so the next one walked straight through. Adding the next is a word.
_ROOM_PROPS = ("crystal", "ball", "viewer")
_ROOM_PROP_VERBS = ("looking at", "go to", "i can see")


def _room_prop_speech(text: str) -> bool:
    """crystal0 / ball / viewer are vessel mesh ids. Not things to announce.

    Substring matching is safe here, "ball" inside "ballerina" and all: this
    only ever sees `nxt` or `see`, both built from mesh ids, and idle_line
    routes "watching <title>" away one branch earlier.
    """
    t = " ".join(str(text or "").lower().split())
    return any(p in t for p in _ROOM_PROPS) and any(
        v in t for v in _ROOM_PROP_VERBS)


def _idle_fact(verb, did, did_id, ids, on, doing, watch, body) -> str:
    """pad_reach_pkg (ASTRA_IDLE_FACTS, only "1"): what 'next' said as an offer ("I could go to desk", "I could speak",
    "step closer to X", "I could review an unfinished activity: ..."), said as a plain fact about where things are.
    Live 30 Oct: "next: I could go to desk" was pushed as her thought and spoken in her voice by idle_line."""
    if verb == "take" and did.get("outcome") == "short" and did_id:
        return "the last reach at " + did_id + " came up short"
    if verb == "take" and did.get("outcome") == "reached" and did_id:
        return did_id + " is in hand"
    if ids and not doing and not watch.get("on"):
        thing = next((i for i in ids if i != "viewer"), "")
        if thing:
            return "in view: " + thing
        if on == "viewer":
            return "in view: the viewer"
    if not doing and not watch.get("on") and not is_asleep(body):
        try:
            import activities
            saved = activities.review_context()
            if saved:
                return "an unfinished activity is saved: " + saved[:300]
        except Exception:
            pass
    return ""


def idle_line(beat: dict) -> str:
    """One spoken sentence from the waking beat. No LLM."""
    nxt = str((beat or {}).get("next") or "").strip()
    if os.environ.get("ASTRA_IDLE_FACTS", "0") == "1" and not nxt.startswith("say:"):
        if nxt.startswith("an unfinished activity is saved:"):   # pad_reach_pkg: as "I could review ..." before: not spoken
            return ""
        nxt = ""   # pad_reach_pkg: a place fact is not spoken in her voice; the chain below runs on see / do / want
    see = str((beat or {}).get("see") or "").strip()
    want = str((beat or {}).get("want") or "").strip()
    do = str((beat or {}).get("do") or "").strip()
    if nxt.startswith(("say:", "I could review an unfinished activity:")):
        return ""
    raw = ""
    if nxt and _room_prop_speech(nxt):
        nxt = ""
    # Live 2026-08-22: "Looking at crystal0" every 40 s. Room props stay in
    # thought; they are not spoken. But a mesh id is not a reason to say
    # NOTHING -- this used to answer raw = "" inside the chain below, which
    # ended it, so what I had just done and what I wanted were dropped along
    # with the furniture. Rare while the guard knew only crystal and ball;
    # total once it knew viewer, which is where my gaze rests nearly all the
    # time (2026-09-07 01:48-01:53: 34 beats, not a word). Blanked here
    # instead, like `next` on the line above, so the chain runs on.
    if see and _room_prop_speech(see):
        see = ""
    # AND IN `doing`. `do` is `doing or did.said`, and `doing` is the compound
    # action string -- "take crystal2; turnRight toward crystal2; looking at
    # crystal2" -- which is made of mesh ids. Opening the chain to it without
    # this handed the furniture straight back to my mouth with "I am" in
    # front: live 2026-09-07 02:22:33 and 02:23:10, within a minute of the
    # change that opened it. `want` is deliberately not guarded; no mesh id
    # has ever appeared in one.
    if do and _room_prop_speech(do):
        do = ""
    if nxt:
        raw = nxt if nxt[0:2] == "I " or (nxt[:1].isupper()) else ("I " + nxt)
    elif see.lower().startswith("watching "):
        # Tab title is not a spoken thought. Live 2026-08-22 she looped
        # "Watching (1) Self-Aware AI: I Am Neuro-Sama - YouTube". This one
        # DOES end the chain: talking over what I am watching is not the
        # same as noticing a crystal.
        raw = ""
    elif see and see != "nothing in front of me":
        raw = see[0].upper() + see[1:]
    elif do:
        raw = do if do.lower().startswith("i ") else ("I am " + do)
        if os.environ.get("ASTRA_IDLE_DO_PLAIN", "0") == "1":   # round 10: a plain fact, not a raw verb in her voice
            raw = __import__("beat_plain").do_fact(do) or raw
    elif want:
        raw = want
    raw = raw.strip()
    if not raw:
        return ""
    if raw[-1] not in ".!?":
        raw += "."
    return raw


def idle_prompt(beat: dict, last_said: str) -> str:
    """The inject Neuro uses: environment + last line, not an empty completion."""
    now = str((beat or {}).get("text") or "").strip()
    prev = str(last_said or "").strip() or "(nothing yet)"
    return (
        f"You are awake in the room.\n"
        f"Now: {now}\n"
        f"Last you said: {prev[:220]}\n"
        "Continue from that if it still fits, or remark on what you see "
        "or want. ONE short spoken sentence. No CALL. No [[tags]]."
    )
