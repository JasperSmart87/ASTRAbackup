"""ASTRA_BODY_DONE_FAILED (body package unit 1, Wren 16 Nov 2026; Jasper approved, only "1" turns it on).

A short body command answers with one word first: done, failed: <reason>, or not done: <reason>. Astra, 10:47 GMT
16 Nov, asked what "done" should mean: "'Actually arrived' best captures it: the command succeeds only when the
action is fully executed and confirmed by my body's feedback." When a move cannot happen she wants the exact
reason, and alternatives where there are any. So: done only on the body's own end report; a walk or reach still
under way is "not done yet"; a name that fits more than one thing is not guessed (nothing is sent) and the
candidates are named: "not done: ..., tell me which". The full body text is kept under "details".
Off: every caller is unchanged."""
import os
import re

_GOAL = re.compile(r'goal set', re.I)
_GAVE_UP = re.compile(r'replaced|dropped|gave up|no route|cannot|can.t', re.I)
_ENDED_OK = ('touch', 'use_end', 'released', 'arrived')


def on():
    return os.environ.get('ASTRA_BODY_DONE_FAILED', '0').strip() == '1'


def _short(text, n=220):
    t = ' '.join(str(text or '').split())
    return t if len(t) <= n else t[:n - 3] + '...'


def verdict(res):
    """('done' | 'failed' | 'not done', one plain line) for a pad result."""
    if not isinstance(res, dict):
        return 'failed', 'failed: the body gave no result'
    text = res.get('text')
    if res.get('ambiguous'):
        return 'not done', f"not done: {res.get('ambiguity')}, tell me which"
    if res.get('ended'):
        for e in reversed(res.get('end_events') or []):
            kind = e.get('event')
            line = _short(e.get('text') or kind)
            if kind == 'blocked' or (kind == 'goal' and _GAVE_UP.search(line)):
                return 'failed', 'failed: ' + line
            if kind in _ENDED_OK or kind == 'goal':
                return 'done', 'done: ' + line
    if res.get('queued') is False or res.get('completion_status') == 'rejected':
        return 'failed', 'failed: ' + _short(text or res.get('outcome') or 'the body did not take it')
    if res.get('waited_s') is not None or _GOAL.search(str(text or '')):
        return 'not done', ('not done yet: it started, but the body has not reported that it finished; '
                            'it may still be going')
    if res.get('outcome') == 'done' or res.get('completion_status') == 'completed':
        said = (res.get('body_result') or {}).get('said') if isinstance(res.get('body_result'), dict) else None
        return 'done', 'done' + (': ' + _short(said) if said else '')
    return 'not done', 'not done yet: the body has not confirmed it' + (f' ({_short(text)})' if text else '')


def finish(res):
    """The pad result with the one-word answer first; the body's own words stay under 'details'."""
    if not on() or not isinstance(res, dict):
        return res
    word, line = verdict(res)
    out = dict(res)
    out['result'] = word
    out['details'] = res.get('text')
    out['text'] = line
    if word == 'failed' or res.get('ambiguous'):
        out['ok'] = False        # result_outcome then records the call as failed, in these words
        out['fact'] = line
    return out


def mark_outcome(result):
    """world_state.command_outcome: the same three words beside completion_status."""
    if not on() or not isinstance(result, dict):
        return result
    status = result.get('completion_status')
    if status == 'completed':
        word, line = 'done', 'done'
    elif status == 'rejected':
        word, line = 'failed', 'failed: the body reported ' + str(result.get('outcome'))
    else:
        word, line = 'not done', 'not done yet: the body has not confirmed it finished'
    return {**result, 'verdict': word, 'verdict_line': line}
