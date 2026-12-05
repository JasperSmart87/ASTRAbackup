"""pad_wait_pkg (Wren, 11 Nov 2026; ASTRA_PAD_WAIT_RESULT, only "1").

Her pad tool in chat and awake turns (daily_tools 'pad') answers at once with "goal set ... the body walks there",
so a chat turn ended before the walk or reach did and she said "I am now holding crystal2" with nothing in her hand
(09:23 GMT). With this on, a pad command that starts a walk or a reach waits up to ASTRA_PAD_WAIT_S seconds
(default 30) for the body's own events in the controller log and adds them, word for word, to the result.
Free-time mind beats call body_pad.world_pad directly and do not wait. Off: daily_tools is unchanged."""
import json
import os
import re
import time

_WAITS = re.compile(r'goal set|\bpick\b|\bgrab\b|\br1\b|\btake\b|\bx\s+\w', re.I)
_END = ('touch', 'blocked', 'use_end', 'released')


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return None


def _new_events(path, start):
    try:
        with open(path, 'rb') as f:
            f.seek(start)
            raw = f.read()
    except OSError:
        return []
    out = []
    for line in raw.decode('utf-8', 'replace').splitlines():
        try:
            r = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(r, dict) and r.get('kind') == 'event' and r.get('event') != 'earlier':
            out.append(r)
    return out


def finished(evs, has_action):
    """True once the body has said how the command ended."""
    for e in evs:
        k, t = e.get('event'), str(e.get('text') or '')
        if k in _END:
            return True
        if k == 'goal' and re.search(r'replaced|dropped|ended|gave up', t):
            return True
        if k == 'arrived' and not has_action:
            return True
    return False


def describe(evs, waited, cap):
    if evs:
        parts = [str(e.get('at_gmt') or '')[11:19] + ' GMT ' + str(e.get('text') or e.get('event')) for e in evs[-6:]]
        line = ' Then the body reported: ' + '; '.join(parts) + '.'
    else:
        line = ''
    if waited >= cap:
        line += ' After %d s the body had not reported an end yet; whatever was started is still going.' % cap
    return line


def late_on():
    return os.environ.get('ASTRA_PAD_LATE_ANSWER', '0').strip() == '1'


def late_answer(res, sleep=time.sleep, clock=time.time, outcome=None):
    """ASTRA_PAD_LATE_ANSWER: when the page has not answered within world_state's wait, say so at once with the time,
    as Astra asked (16 Nov: "tell me immediately that it hasn't responded"). No extra waiting, nothing is re-sent."""
    if not late_on() or not isinstance(res, dict):
        return res
    cmd = res.get('command')
    if res.get('body_result') or res.get('outcome') is not None or not isinstance(cmd, dict) or not cmd.get('command_id'):
        return res
    at = time.strftime('%H:%M:%S', time.localtime(clock()))
    out = dict(res, no_answer_at=at, ended=False)
    out['text'] = (res.get('text') or '').rstrip() + (f' Body page not responding as of {at} (local time). '
                                                      'The command was not re-sent and I did not keep waiting.')
    try:   # padlate_pkg (ASTRA_PAD_LATE_FOLLOWUP): keep watching for the page's late answer
        import body_pad  # noqa: PLC0415
        if body_pad.late_watch(res):
            out['text'] = out['text'].replace(' and I did not keep waiting.', '.') + body_pad.late_note()
    except Exception:  # noqa: BLE001
        pass
    out['_told_now'] = True
    return out

def run(send, inputs, sleep=time.sleep, clock=time.time):
    import body_pad
    path = body_pad.log_path()
    start = _size(path)
    _t_send = time.time()
    res = send(inputs)
    if isinstance(res, dict) and os.environ.get('ASTRA_LOOK_CLOSE_REPLY', '0').strip() == '1' and body_pad.is_close_look(inputs):
        _r = body_pad.wait_close_reply(_t_send, sleep=sleep)   # ASTRA_LOOK_CLOSE_REPLY: sent or refused, with the time
        if _r:
            return dict(res, text=_r, look_close=_r)
    if late_on() and isinstance(res, dict):
        if res.get('queued') is False:   # ASTRA_PAD_LATE_ANSWER: nothing was sent, so nothing to wait for
            return res
        res = late_answer(res, sleep=sleep, clock=clock)
        if res.pop('_told_now', False):   # told at once; no event wait either
            return res
    text = str(inputs or '')
    if start is None or not isinstance(res, dict) or not _WAITS.search(text + ' ' + str(res.get('text') or '')):
        return res
    try:
        cap = max(3, min(60, int(os.environ.get('ASTRA_PAD_WAIT_S', '30'))))
    except ValueError:
        cap = 30
    has_action = bool(re.search(r'\b(?:and\s+)?(?:pick|take|grab|touch|sit|use|read|lie)\b', text, re.I)) and 'go ' in text.lower()
    t0 = clock()
    evs = []
    while clock() - t0 < cap:
        evs = _new_events(path, start)
        if finished(evs, has_action):
            break
        sleep(0.5)
    waited = clock() - t0
    res = dict(res)
    res['text'] = (res.get('text') or '') + describe(evs, waited if not finished(evs, has_action) else 0, cap)
    res['waited_s'] = round(waited, 1)
    if os.environ.get('ASTRA_BODY_DONE_FAILED', '0').strip() == '1':   # body package unit 1
        res['ended'] = finished(evs, has_action)
        res['end_events'] = [{'event': e.get('event'), 'text': e.get('text')} for e in evs[-6:]]
    return res
