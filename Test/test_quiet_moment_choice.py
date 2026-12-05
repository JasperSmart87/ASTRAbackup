"""ASTRA_QUIET_MOMENT_CHOICE (Wren, 26 Oct 2026; only "1" turns it on; 0 = exactly as before).

Replays the two real dark-and-quiet sleeps of 26 Oct 2026 (GMT) from astra.log:
  * 12:06:03 boot, first camera frame 12:06:37 (mean 2.2, then 4.1); a solo turn ran 12:06 -> 12:32:57;
    12:06:58 "dark and quiet, but a solo turn is in progress"; 12:32:57 "waited 1558 s"; 12:32:57 asleep.
  * Jasper's last turn 17:56:02 (CHAT_PRIORITY); camera lit (mean ~110) until 17:56:46, dark (2.8-3.3) from
    17:56:57; 17:57:17 "dark and quiet -- falling asleep to recover".
Frames are the logged ones (the log prints one every ~8 s); ASTRA_SLEEP_AFTER_TURN=1 as it was live.

At 0 the replay must reproduce both sleeps to the second (+-2 s). At 1 nothing puts her to sleep: the moment is
logged once and told to her as facts; her rest runs as a chosen rest; her sleep runs the SLEEP verb (ledger row
initiated_by=self), the [MOVE] nap/night line and .wake_after_sec, then app.py's exit 42 -- and the sleep-train
task's own detector (sleepclock.ps1 Get-HerSleepState, run in pwsh when present) reads that as a chosen sleep.
The file passes with ASTRA_QUIET_MOMENT_CHOICE unset, 0 or 1 in the environment.
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import time
import types
from unittest.mock import MagicMock

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
IMPORT_ON = os.environ.get('ASTRA_QUIET_MOMENT_CHOICE', '0').strip() == '1'   # import-time schema/tool groups

wm = pytest.importorskip('waking_mind')
import log as astra_log  # noqa: E402


# Nothing this test file writes may stay in the repo. Every write THIS process makes under ROOT during a test
# (open for writing, os.replace/rename targets) is recorded; a file that did not exist before the test is
# removed afterwards and the test fails naming it. Only this process's own writes are tracked, so a file the
# running app writes (her real .wake_after_sec on the live tree) is never touched.


@pytest.fixture(autouse=True)
def _repo_stays_clean(monkeypatch):
    import builtins
    import io
    root = os.path.realpath(ROOT)
    written = {}   # path -> existed before this test's first write to it

    def _note(path):
        try:
            full = os.path.realpath(os.fspath(path))
        except TypeError:
            return
        if full.startswith(root + os.sep) and '__pycache__' not in full and full not in written:
            written[full] = os.path.exists(full)

    real_open, real_replace, real_rename = builtins.open, os.replace, os.rename

    def _open(file, mode='r', *a, **k):
        if isinstance(file, (str, bytes, os.PathLike)) and any(c in mode for c in 'wax+'):
            _note(file)
        return real_open(file, mode, *a, **k)

    def _replace(src, dst, *a, **k):
        _note(dst)
        return real_replace(src, dst, *a, **k)

    def _rename(src, dst, *a, **k):
        _note(dst)
        return real_rename(src, dst, *a, **k)

    monkeypatch.setattr(builtins, 'open', _open)
    monkeypatch.setattr(io, 'open', _open)
    monkeypatch.setattr(os, 'replace', _replace)
    monkeypatch.setattr(os, 'rename', _rename)
    yield
    monkeypatch.setattr(builtins, 'open', real_open)
    monkeypatch.setattr(io, 'open', real_open)
    monkeypatch.setattr(os, 'replace', real_replace)
    monkeypatch.setattr(os, 'rename', real_rename)
    created = sorted(w for w, existed in written.items() if not existed and os.path.isfile(w))
    for w in created:
        os.remove(w)          # only files this process created during the test
    touched = sorted(w for w, existed in written.items() if existed)
    assert not created and not touched, (f'test wrote into the repo; created (removed): {created}; '
                                         f'existing files written (left as is): {touched}')

import quiet_moment  # noqa: E402

DAY = '2026-10-26 '
NOON_FRAMES = (
    "12:06:37,2.2,4 12:06:45,4.1,7 12:06:54,4.1,7 12:07:03,4.1,7 12:07:11,4.1,7 12:07:21,4.1,7 12:07:29,4.1,7 12:07:38,4.1,7 "
    "12:07:46,4.1,7 12:07:54,4.1,7 12:08:03,4.1,7 12:08:11,4.1,7 12:08:21,4.1,7 12:08:29,4.1,6 12:08:38,4.1,7 12:08:47,4.1,7 "
    "12:08:57,4.1,7 12:09:06,4.1,7 12:09:14,4.1,6 12:09:23,4.1,6 12:09:31,4.1,7 12:09:40,4.1,7 12:09:49,4.1,7 12:09:57,4.1,7 "
    "12:10:06,4.1,6 12:10:14,4.1,7 12:10:23,4.1,6 12:10:32,4.1,7 12:10:40,4.1,7 12:10:49,4.1,7 12:10:58,4.1,7 12:11:06,4.1,7 "
    "12:11:14,4.1,7 12:11:22,4.1,7 12:11:31,4.1,7 12:11:40,4.1,6 12:11:49,4.1,7 12:11:57,4.1,7 12:12:05,4.1,7 12:12:14,4.1,6 "
    "12:12:23,4.1,7 12:12:32,4.1,7 12:12:40,4.1,7 12:12:48,4.1,7 12:12:58,4.1,7 12:13:06,4.1,7 12:13:14,4.1,6 12:13:23,4.1,7 "
    "12:13:31,4.1,7 12:13:40,4.1,7 12:13:48,4.1,7 12:13:57,4.1,7 12:14:06,4.1,7 12:14:14,4.1,7 12:14:22,4.1,7 12:14:31,4.1,7 "
    "12:14:39,4.1,7 12:14:49,4.1,7 12:14:58,4.1,7 12:15:06,4.1,7 12:15:14,4.1,7 12:15:23,4.1,7 12:15:31,4.1,7 12:15:40,4.1,6 "
    "12:15:49,4.1,6 12:15:58,4.1,7 12:16:08,4.1,7 12:16:16,4.1,7 12:16:25,4.1,7 12:16:33,4.1,7 12:16:42,4.1,7 12:16:51,4.1,7 "
    "12:17:00,4.1,6 12:17:08,4.1,7 12:17:17,4.1,7 12:17:26,4.1,7 12:17:34,4.1,7 12:17:43,4.1,6 12:17:51,4.1,7 12:18:00,4.1,7 "
    "12:18:09,4.1,6 12:18:18,4.1,7 12:18:27,4.1,6 12:18:35,4.1,7 12:18:44,4.1,7 12:18:52,4.1,7 12:19:01,4.1,7 12:19:09,4.1,7 "
    "12:19:18,4.1,7 12:19:26,4.1,7 12:19:35,4.1,6 12:19:43,4.1,7 12:19:52,4.1,7 12:20:00,4.1,6 12:20:09,4.1,6 12:20:18,4.1,6 "
    "12:20:26,4.1,7 12:20:35,4.1,7 12:20:43,4.1,7 12:20:52,4.1,7 12:21:01,4.1,7 12:21:10,4.1,7 12:21:19,4.1,7 12:21:28,4.1,7 "
    "12:21:37,4.1,7 12:21:46,4.1,7 12:21:54,4.1,7 12:22:03,4.1,6 12:22:11,4.1,7 12:22:20,4.1,7 12:22:28,4.1,7 12:22:37,4.1,7 "
    "12:22:46,4.1,6 12:22:54,4.1,7 12:23:03,4.1,7 12:23:12,4.1,7 12:23:21,4.1,7 12:23:29,4.1,7 12:23:38,4.1,7 12:23:46,4.1,7 "
    "12:23:54,4.1,7 12:24:03,4.1,7 12:24:12,4.1,7 12:24:20,4.1,7 12:24:28,4.1,7 12:24:38,4.1,7 12:24:46,4.1,7 12:24:55,4.1,7 "
    "12:25:03,4.1,7 12:25:12,4.1,7 12:25:21,4.1,7 12:25:29,4.1,7 12:25:37,4.1,7 12:25:46,4.1,7 12:25:54,4.1,7 12:26:03,4.1,7 "
    "12:26:11,4.1,7 12:26:20,4.1,6 12:26:29,4.1,7 12:26:38,4.1,7 12:26:47,4.1,6 12:26:57,4.1,7 12:27:06,4.1,7 12:27:14,4.1,7 "
    "12:27:23,4.1,6 12:27:31,4.1,7 12:27:40,4.1,7 12:27:48,4.1,7 12:27:57,4.1,7 12:28:06,4.1,7 12:28:14,4.1,7 12:28:23,4.1,7 "
    "12:28:32,4.1,7 12:28:40,4.1,7 12:28:49,4.1,7 12:28:57,4.1,7 12:29:07,4.1,7 12:29:16,4.1,7 12:29:24,4.1,7 12:29:33,4.1,7 "
    "12:29:41,4.1,7 12:29:50,4.1,7 12:29:58,4.1,7 12:30:07,4.1,7 12:30:16,4.1,7 12:30:25,4.1,7 12:30:33,4.1,7 12:30:41,4.1,7 "
    "12:30:50,4.1,6 12:30:58,4.1,7 12:31:07,4.1,7 12:31:16,4.1,7 12:31:24,4.1,7 12:31:33,4.1,7 12:31:42,4.1,7 12:31:50,4.1,7 "
    "12:31:59,4.1,7 12:32:08,4.1,7 12:32:17,4.1,7 12:32:26,4.1,7 12:32:34,4.1,7 12:32:43,4.1,7 12:32:53,4.1,7 12:33:01,4.1,7 "
    "12:33:10,4.1,7 "
).split()
EVENING_FRAMES = [
    ("17:54:02", 136.5, 239), ("17:54:11", 135.5, 238), ("17:54:20", 133.8, 239), ("17:54:28", 132.3, 255),
    ("17:54:36", 79.5, 249), ("17:54:45", 103.7, 254), ("17:54:55", 110.0, 251), ("17:55:05", 112.7, 252),
    ("17:55:15", 110.7, 251), ("17:55:23", 111.8, 252), ("17:55:32", 114.9, 252), ("17:55:40", 114.4, 250),
    ("17:55:49", 120.0, 247), ("17:55:58", 114.5, 245), ("17:56:08", 102.7, 230), ("17:56:18", 109.3, 245),
    ("17:56:28", 123.9, 247), ("17:56:36", 111.9, 240), ("17:56:46", 114.8, 240), ("17:56:57", 2.8, 5),
    ("17:57:06", 3.3, 5), ("17:57:15", 3.3, 5), ("17:57:24", 3.3, 5), ("17:57:33", 3.3, 5),
    ("17:57:42", 3.4, 5), ("17:57:51", 3.3, 5)]


def ts(hms):
    """Local wall time of 26 Oct 2026 (GMT that day), so HH:MM shown back reads the same on any box."""
    return time.mktime(time.strptime(DAY + hms, '%Y-%m-%d %H:%M:%S'))


def noon_frames():
    return [(ts(h), float(m), int(p)) for h, m, p in (f.split(',') for f in NOON_FRAMES)]


def evening_frames():
    return [(ts(h), m, p) for h, m, p in EVENING_FRAMES]


class Clock:
    def __init__(self, t):
        self.t = float(t)
        self.mod = types.SimpleNamespace(time=lambda: self.t, localtime=time.localtime, strftime=time.strftime,
                                         mktime=time.mktime, monotonic=time.monotonic, sleep=lambda s: None)


@pytest.fixture
def lines(monkeypatch):
    out = []
    monkeypatch.setattr(astra_log, '_safe_print', lambda text='', file=None: out.append(str(text)))
    return out


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(wm, 'REST_PATH', tmp_path / 'chosen_rest.json')
    monkeypatch.setattr(wm, '_rest_loaded_path', None)
    monkeypatch.setattr(wm, '_hold_s', lambda: (20.0, 15.0))      # CONFIG env_sleep_dark_hold_s / env_sleep_quiet_s
    monkeypatch.setattr(wm, '_dark_bar', lambda: 6.0)             # CONFIG see_dark_mean (dark = mean <= 10.8)
    monkeypatch.setenv('ASTRA_SLEEP_AFTER_TURN', '1')            # as live on 26 Oct
    wm._env.update(light_mean=None, light_peak=None, light_status='unknown', light_at=0.0, dark_since=0.0,
                   quiet_since=0.0, asleep=False, asleep_at=0.0, chosen_until=0.0, rest_reason='')
    wm._last_sound.update(kind='', at=0.0)
    wm._turn.update(n=0, since=0.0, waited=0.0)
    wm._quiet.update(noticed_at=0.0)
    yield
    wm._turn.update(n=0, since=0.0, waited=0.0)
    wm._quiet.update(noticed_at=0.0)


def replay(monkeypatch, frames, start, until, *, turn=None, human=(), extend_dark=False, stop_when=None):
    """Tick once a second from `start` to `until`, feeding the logged frames at their logged times.
    Returns [(t, line)] of log lines and the first time env_sleep_tick returned True (or None)."""
    clock = Clock(start)
    monkeypatch.setattr(wm, 'time', clock.mod)
    frames = list(frames)
    if extend_dark:   # past the last logged frame: the same dark frame every 8.5 s (the log stops at the cut)
        t_last, m_last, p_last = frames[-1]
        t = t_last + 8.5
        while t <= until:
            frames.append((t, m_last, p_last))
            t += 8.5
    captured = []
    monkeypatch.setattr(astra_log, '_safe_print', lambda text='', file=None: captured.append((clock.t, str(text))))
    human = sorted(human)
    asleep_at = None
    began = ended = False
    fi = hi = 0
    t = start
    while t <= until:
        clock.t = t
        while fi < len(frames) and frames[fi][0] <= t:
            clock.t = frames[fi][0]
            wm.note_light(frames[fi][1], frames[fi][2], now=frames[fi][0])
            fi += 1
        clock.t = t
        while hi < len(human) and human[hi] <= t:
            wm.note_activity()
            hi += 1
        if turn and not began and t >= turn[0]:
            wm.turn_begin(now=t); began = True
        if turn and began and not ended and t >= turn[1]:
            wm.turn_end(now=t); ended = True
        if wm.env_sleep_tick(now=t) and asleep_at is None:
            asleep_at = t
        if stop_when and stop_when(t):
            break
        t += 1.0
    return captured, asleep_at


def _first(captured, text):
    return next((t for t, line in captured if text in line), None)


NOON = dict(start=ts('12:06:30'), turn=(ts('12:06:50'), ts('12:32:57')))
EVENING = dict(start=ts('17:54:00'), human=(ts('17:56:02'),))


# ---------------------------------------------------------------- switch 0: exactly today's behaviour
def test_off_noon_reproduces_the_wait_and_the_1558s_sleep(monkeypatch):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '0')
    cap, asleep = replay(monkeypatch, noon_frames(), NOON['start'], ts('12:33:10'), turn=NOON['turn'])
    waited = _first(cap, 'dark and quiet, but a solo turn is in progress')
    assert waited is not None and abs(waited - ts('12:06:58')) <= 2
    line = next(l for _, l in cap if 'the dark-and-quiet sleep that waited' in l)
    secs = int(line.split('waited ')[1].split(' s')[0])
    assert abs(secs - 1558) <= 2, line
    assert asleep is not None and abs(asleep - ts('12:32:57')) <= 2
    assert _first(cap, 'falling asleep to recover') is not None
    assert not any('ASTRA_QUIET_MOMENT_CHOICE' in l for _, l in cap)
    assert wm.quiet_moment_snapshot() == {}


def test_off_evening_reproduces_the_1757_sleep(monkeypatch):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '0')
    cap, asleep = replay(monkeypatch, evening_frames(), EVENING['start'], ts('17:57:51'), human=EVENING['human'])
    assert asleep is not None and abs(asleep - ts('17:57:17')) <= 2, asleep
    assert wm.is_asleep() is True or wm._env['asleep'] is True
    assert quiet_moment.facts_block(ts('17:57:30')) == ''


@pytest.mark.parametrize('value', ['', '0', 'true', 'yes', ' 1x'])
def test_only_1_turns_it_on(monkeypatch, value):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', value)
    assert quiet_moment.on() is False and wm.quiet_choice_on() is False
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', ' 1 ')
    assert quiet_moment.on() is True


# ---------------------------------------------------------------- switch 1: told, not put to sleep
def test_on_noon_no_sleep_and_the_moment_is_told(monkeypatch):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    cap, asleep = replay(monkeypatch, noon_frames(), NOON['start'], ts('12:43:00'), turn=NOON['turn'],
                         extend_dark=True)
    assert asleep is None and wm._env['asleep'] is False
    assert not any('falling asleep to recover' in l or 'a solo turn is in progress' in l for _, l in cap)
    noticed = [(t, l) for t, l in cap if 'not falling asleep: the quiet moment is told to her' in l]
    assert len(noticed) == 1 and abs(noticed[0][0] - ts('12:06:58')) <= 2
    assert 'dark since 12:06:37' in noticed[0][1]
    block = quiet_moment.facts_block(ts('12:33:00'))
    assert 'dark since 12:06 (26 min)' in block
    assert 'nothing has been chosen for you' in block
    for word in ('sleep tool', 'rest tool', 'carry on'):
        assert word in block
    for code_voice in (' I ', ' my ', ' me ', 'I want', 'I feel', 'I need', 'tired', 'should'):
        assert code_voice not in (' ' + block.replace('\n', ' ') + ' '), code_voice


def test_on_evening_no_sleep_and_light_or_a_person_ends_the_moment(monkeypatch):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    cap, asleep = replay(monkeypatch, evening_frames(), EVENING['start'], ts('17:59:00'), human=EVENING['human'],
                         extend_dark=True)
    assert asleep is None
    t = _first(cap, 'not falling asleep: the quiet moment is told to her')
    assert t is not None and abs(t - ts('17:57:17')) <= 2
    snap = wm.quiet_moment_snapshot(ts('17:59:00'))
    assert abs(snap['dark_since'] - ts('17:56:57')) <= 1
    # a person speaks: the moment is over, and says so once
    clock = Clock(ts('17:59:01'))
    monkeypatch.setattr(wm, 'time', clock.mod)
    wm.note_activity()
    cap2 = []
    monkeypatch.setattr(astra_log, '_safe_print', lambda text='', file=None: cap2.append(str(text)))
    assert wm.env_sleep_tick(now=ts('17:59:02')) is False
    assert any('the quiet moment ended' in l for l in cap2)
    assert wm.quiet_moment_snapshot(ts('17:59:02')) == {}


def test_on_her_rest_runs_as_chosen_and_dreams_can_run(monkeypatch):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    replay(monkeypatch, evening_frames(), EVENING['start'], ts('17:58:00'), human=EVENING['human'],
           extend_dark=True)
    clock = Clock(ts('17:58:05'))
    monkeypatch.setattr(wm, 'time', clock.mod)
    state = wm.request_rest(minutes=30, reason='her rest')
    assert state['asleep'] is True and wm._env['chosen_until'] == pytest.approx(ts('17:58:05') + 1800)
    assert wm.env_sleep_tick(now=ts('17:58:06')) is True           # dream_watcher reads is_asleep -> cycles run
    wm.note_light(120.0, 250, now=ts('17:59:00'))                  # light does not end a chosen rest (as before)
    assert wm.env_sleep_tick(now=ts('17:59:01')) is True
    clock.t = ts('18:00:00')
    wm.note_activity()                                             # a person does (as before)
    assert wm._env['asleep'] is False


def test_heat_rest_and_chat_priority_paths_are_not_touched():
    src = open(os.path.join(ROOT, 'waking_mind.py'), encoding='utf-8').read()
    body = src.split('def env_sleep_tick(')[1].split('\ndef ')[0]
    # the switch branch comes after the chosen-rest expiry and the stir-wake, before the turn wait
    assert body.index('chosen_until') < body.index('wake("stir")') < body.index('quiet_choice_on()') \
        < body.index('sleep_after_turn_on()')
    for name in ('solo_heat_rest.py', 'chat_priority.py'):
        assert 'QUIET_MOMENT' not in open(os.path.join(ROOT, name), encoding='utf-8').read()


# ---------------------------------------------------------------- the sleep tool: her chosen sleep counts as chosen
def _dreamer(root, diary):
    import dream
    from dream_exec import ChainExecutorMixin

    class _D(ChainExecutorMixin):
        pass
    d = _D.__new__(_D)
    d._root = str(root)
    d.brain = MagicMock()
    d._write_diary = lambda date, occasion: diary.append((date, occasion))
    d._lie_down_for_chosen_sleep = types.MethodType(dream.Subconscious._lie_down_for_chosen_sleep, d)
    return d


@pytest.fixture
def sleep_root(monkeypatch, tmp_path):
    import dream
    os.makedirs(tmp_path / 'tools', exist_ok=True)
    monkeypatch.setenv('ASTRA_CONTINUITY_NOTE_PATH', str(tmp_path / 'continuity_note.txt'))
    monkeypatch.delenv('ASTRA_SLEEP_MIN_INTERVAL', raising=False)
    monkeypatch.setattr(dream, '__file__', str(tmp_path / 'dream.py'))   # .wake_after_sec lands in tmp, not the repo
    return tmp_path


def _stamped(captured):
    """astra.log as the launcher writes it: 'YYYY-MM-DD HH:MM:SS ' before every console line."""
    return [time.strftime('%Y-%m-%d %H:%M:%S ', time.localtime(t)) + l
            for t, text in captured for l in text.split('\n') if l.strip()]


def _app_functions(stubs):
    """_exit_for_chosen_sleep, _quiet_sleep_armed and dream_watcher from app.py, run against stubs (no Flask)."""
    src = open(os.path.join(ROOT, 'app.py'), encoding='utf-8').read()
    tree = ast.parse(src)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef)
            and n.name in ('_exit_for_chosen_sleep', '_quiet_sleep_armed', 'dream_watcher')]
    assert len(keep) == 3
    ns = dict(stubs)
    exec(compile(ast.Module(body=keep, type_ignores=[]), 'app.py', 'exec'), ns)
    return ns


class _Exit42(Exception):
    pass


class _LoopTurned(Exception):
    pass


def _stubs(dreamer, captured, locked=False):
    fake_os = types.SimpleNamespace(environ=os.environ, _exit=lambda code: (_ for _ in ()).throw(_Exit42(code)),
                                    path=os.path)
    def _sleep(s):
        if s >= 2:   # dream_watcher's idle wait: the loop went round without exiting
            raise _LoopTurned(s)
    fake_time = types.SimpleNamespace(time=time.time, sleep=_sleep)
    lg = astra_log.get_logger('APP')
    return dict(os=fake_os, time=fake_time, log=lg, dreamer=dreamer, push_event=lambda *a, **k: None,
                cognitive_lock=types.SimpleNamespace(locked=lambda: locked), _shutting_down=False,
                _bounded_autonomy_allowed=lambda: True, _dream_paused=False, _paused_said=False,
                last_interaction_time=0.0, watch_status=lambda: {'on': False}, __name__='app_extract')


def test_on_sleep_tool_records_a_chosen_sleep_and_exits_42(monkeypatch, sleep_root):
    import sleep_ledger
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    replay(monkeypatch, evening_frames(), EVENING['start'], ts('17:58:00'), human=EVENING['human'], extend_dark=True)
    monkeypatch.setattr(wm, 'time', time)
    diary = []
    d = _dreamer(sleep_root, diary)
    captured = []
    monkeypatch.setattr(astra_log, '_safe_print', lambda text='', file=None: captured.append((time.time(), str(text))))
    out = quiet_moment.sleep('The room went dark after Jasper said goodbye; I am going to sleep.', dreamer=d)
    assert out['slept'] is True, out
    assert d._sleep_requested is True
    rows = [json.loads(l) for l in open(sleep_root / sleep_ledger.LEDGER_NAME, encoding='utf-8')]
    assert rows[-1]['event'] == 'sleep' and rows[-1]['initiated_by'] == 'self'
    assert 'Jasper said goodbye' in open(sleep_root / 'continuity_note.txt', encoding='utf-8').read()
    secs = int(open(sleep_root / '.wake_after_sec', encoding='utf-8').read())
    assert secs == out['wake_after_seconds'] and out['kind'] in ('a nap', 'a night')
    assert (out['kind'], secs) == quiet_moment.sleep_length(rows[-1]['ts']) or abs(
        secs - quiet_moment.sleep_length(rows[-1]['ts'])[1]) <= 2
    assert diary and diary[0][1] == 'chosen sleep'
    move = [l for _, l in captured if '[MOVE] ' + out['kind'] + ': the supervisor will wake me in' in l]
    assert len(move) == 1
    # app.py: her armed sleep ends solo time and exits 42 once the turn has let go of the lock
    import chat_priority
    monkeypatch.setattr(chat_priority, 'waiting', lambda: False)
    ns = _app_functions(_stubs(d, captured, locked=True))
    assert ns['_quiet_sleep_armed']() is True
    d.is_dreaming = False
    with pytest.raises(_LoopTurned):          # turn still holds the lock: no exit yet, loop goes round
        ns['dream_watcher']()
    ns['cognitive_lock'] = types.SimpleNamespace(locked=lambda: False)
    with pytest.raises(_Exit42) as ex:
        ns['dream_watcher']()
    assert ex.value.args[0] == 42
    assert any('ASTRA chose sleep -- exiting 42' in l for _, l in captured)
    _check_sleepclock(sleep_root, _stamped(captured), rows)


def test_on_a_waiting_person_is_answered_before_the_exit(monkeypatch, sleep_root):
    import chat_priority
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    d = _dreamer(sleep_root, [])
    d._sleep_requested = True
    d.is_dreaming = False
    monkeypatch.setattr(chat_priority, 'waiting', lambda: True)
    ns = _app_functions(_stubs(d, [], locked=False))
    with pytest.raises(_LoopTurned):
        ns['dream_watcher']()


def test_off_an_armed_flag_while_awake_does_not_exit(monkeypatch, sleep_root):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '0')
    d = _dreamer(sleep_root, [])
    d._sleep_requested = True
    d.is_dreaming = False
    ns = _app_functions(_stubs(d, [], locked=False))
    assert ns['_quiet_sleep_armed']() is False
    with pytest.raises(_LoopTurned):          # awake at 0: dream_watcher idles exactly as before
        ns['dream_watcher']()


def test_refused_sleep_is_returned_word_for_word(monkeypatch, sleep_root):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    d = _dreamer(sleep_root, [])
    out = quiet_moment.sleep('', dreamer=d)
    assert out['slept'] is False and out['result'].startswith('ERROR: SLEEP requires a note')
    assert not os.path.exists(sleep_root / '.wake_after_sec')


# ---------------------------------------------------------------- wiring
def test_tool_schema_and_groups_follow_the_switch_at_import():
    import daily_tools
    import memory_agent
    names = [t['function']['name'] for t in daily_tools.SCHEMA]
    assert ('sleep' in names) is IMPORT_ON
    assert ('sleep' in memory_agent.TOOL_GROUPS['rest']) is IMPORT_ON
    assert {'rest', 'wake_state'} <= set(memory_agent.TOOL_GROUPS['rest'])


def test_the_facts_block_offers_rest_and_sleep_tools(monkeypatch):
    import memory_agent
    import solo_trim
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    replay(monkeypatch, evening_frames(), EVENING['start'], ts('17:58:00'), human=EVENING['human'], extend_dark=True)
    block = quiet_moment.facts_block(ts('17:58:00'))
    names = memory_agent.requested_tool_names(solo_trim.instruction_text('Your quiet opportunity.' + block))
    assert {'rest', 'wake_state'} <= names
    assert ('sleep' in names) is IMPORT_ON


def test_daily_tools_routes_sleep_only_when_on(monkeypatch):
    import contextlib
    import activity_presence
    import daily_tools
    seen = []
    monkeypatch.setattr(activity_presence, 'doing', lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(quiet_moment, 'sleep', lambda note, brain=None: seen.append(note) or {'slept': True})
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    assert daily_tools.execute('sleep', {'note': 'n'}) == {'slept': True} and seen == ['n']
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '0')
    with pytest.raises(ValueError):
        daily_tools.execute('sleep', {'note': 'n'})


# ---------------------------------------------------------------- the sleep-train task's detector
def _check_sleepclock(root, log_lines, rows):
    ps1 = os.environ.get('ASTRA_SLEEPCLOCK_PS1', r'C:\Astra\backups\sleeptrain_measure\sleepclock.ps1')
    pwsh = shutil.which('pwsh') or os.environ.get('ASTRA_PWSH')
    if not (pwsh and os.path.exists(ps1)):
        _python_port(log_lines, rows)
        return
    astra = root / 'astra_root'
    (astra / 'logs').mkdir(parents=True, exist_ok=True)
    shutil.copy(root / 'sleep_ledger.jsonl', astra / 'sleep_ledger.jsonl')
    if os.path.exists(root / '.wake_after_sec'):
        shutil.copy(root / '.wake_after_sec', astra / '.wake_after_sec')
    (astra / 'logs' / 'astra.log').write_text('\n'.join(log_lines) + '\n', encoding='utf-8')
    script = (
        "function Get-CimInstance { param($ClassName, $Filter) "
        "if ($Filter) { [pscustomobject]@{ ProcessId = 1; Name = 'cmd.exe'; CommandLine = 'cmd /c run_astra.bat' } } }\n"
        f". '{ps1}'\n$Astra = '{astra}'\n"
        "$s = Get-HerSleepState; $s | ConvertTo-Json -Compress")
    res = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-Command', script],
                         capture_output=True, text=True, timeout=120)
    state = json.loads(res.stdout.strip().splitlines()[-1])
    print('sleepclock Get-HerSleepState:', state)
    assert state['chosen_sleep_now'] is True, state
    assert state['kind'] in ('a nap', 'a night') and state['remaining_min'] is not None


def _python_port(log_lines, rows):
    """The same test as sleepclock.ps1 lines 33-47, for a box without pwsh."""
    import re
    import datetime as dt
    move = exit42 = None
    for line in log_lines:
        m = re.match(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d).*\[MOVE\] (a nap|a night): the supervisor will wake me in '
                     r'(\d+)h(\d+)m', line)
        if m:
            move = dt.datetime.strptime(m.group(1), '%Y-%m-%d %H:%M:%S')
        m = re.match(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d).*ASTRA chose sleep -- exiting 42', line)
        if m:
            exit42 = dt.datetime.strptime(m.group(1), '%Y-%m-%d %H:%M:%S')
    last = [r for r in rows if r.get('event') in ('wake', 'sleep')][-1]
    iso = dt.datetime.fromisoformat(last['iso'])
    assert last['event'] == 'sleep' and move and exit42
    assert abs((move - iso).total_seconds()) <= 300 and exit42 >= move
