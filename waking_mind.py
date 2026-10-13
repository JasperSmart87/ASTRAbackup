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
                dark_since=0.0, light_status=str(reason or 'unavailable')[:80])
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
        if _env["asleep"] and not _env.get("chosen_until"):
            wake("light")
    elif _env["dark_since"] <= 0:
        _env["dark_since"] = t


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
    if early:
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
    if not nxt and not doing and not watch.get("on") and not is_asleep(body):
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
        bits.append("next: " + nxt)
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


def idle_line(beat: dict) -> str:
    """One spoken sentence from the waking beat. No LLM."""
    nxt = str((beat or {}).get("next") or "").strip()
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
