"""ASTRA_EVIDENCE_FAILED_FACTS: plain facts in her reply evidence about tool calls that failed and calls repeated
with the same arguments. Before, the reply evidence kept only the latest result per tool, so a failed attempt
could vanish behind other results and she could report it as done or as an empty folder."""
import json
import os

_SKIP = {'select_tools', 'finish_task', 'model_generation', 'calculation_request', 'decision_budget',
         'evidence_recording'}
_HIDDEN_ARGS = {'action', 'person', 'quote'}
_RESULT_WORDS = ('fact', 'refused', 'error', 'reason', 'message')


def on():
    return os.environ.get('ASTRA_EVIDENCE_FAILED_FACTS', '0').strip() == '1'


def _name_args(row):
    args = row.get('arguments')
    call = row.get('call')
    name = (args.get('action') if isinstance(args, dict) else None) or (
        call.get('name') if isinstance(call, dict) else None)
    shown = row.get('tool_arguments')
    if not isinstance(shown, dict):
        shown = args if isinstance(args, dict) else None
    if shown is None and isinstance(call, dict):
        raw = call.get('arguments')
        if isinstance(raw, str):
            try:
                raw = json.loads(raw) if raw.strip() else {}
            except ValueError:
                pass
        shown = raw
    if isinstance(shown, dict):
        shown = {k: v for k, v in shown.items() if k not in _HIDDEN_ARGS}
    return name, shown


def _args_text(shown, cap=160):
    if shown in (None, {}, ''):
        return 'with no arguments'
    text = shown if isinstance(shown, str) else json.dumps(shown, ensure_ascii=False, sort_keys=True,
                                                            separators=(',', ':'), default=str)
    return 'with ' + (text if len(text) <= cap else text[:cap] + '...')


def _error(row):
    err = row.get('error')
    if isinstance(err, str) and err.strip():
        return err.strip()[:240]
    result = row.get('result')
    if isinstance(result, dict):
        for k in _RESULT_WORDS:
            v = result.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()[:240]
    return 'no reason was given'


def _own_word(row):
    """ASTRA_REPLY_TOOL_WORDS: a result that names its own outcome ('failed', 'not done') keeps that word."""
    if os.environ.get('ASTRA_REPLY_TOOL_WORDS', '0').strip() != '1':
        return None
    res = row.get('result')
    word = res.get('result') if isinstance(res, dict) else None
    return word if word in ('failed', 'not done') else None


def facts(receipts, limit=8):
    """One plain sentence per tool call (same tool, same arguments) that failed or was repeated."""
    groups = {}
    for row in receipts or ():
        if not isinstance(row, dict) or row.get('success') not in (True, False):
            continue
        name, shown = _name_args(row)
        if not isinstance(name, str) or not name or name in _SKIP:
            continue
        key = (name, _args_text(shown, cap=100000))
        g = groups.setdefault(key, {'name': name, 'args': _args_text(shown), 'tries': 0, 'failed': 0,
                                    'last_ok': None, 'error': None})
        g['tries'] += 1
        g['last_ok'] = row.get('success') is True
        if row.get('success') is False:
            g['failed'] += 1
            g['error'] = _error(row)
            g['word'] = _own_word(row)
    out = []
    for g in groups.values():
        if not g['failed'] and g['tries'] < 2:
            continue
        head = f"{g['name']} {g['args']}"
        repeat = f" It was called {g['tries']} times with exactly the same arguments." if g['tries'] > 1 else ''
        if g['failed'] and not g['last_ok']:
            times = '' if g['failed'] == 1 else f" ({g['failed']} times)"
            if g.get('word'):   # ASTRA_REPLY_TOOL_WORDS: the tool's own word and words
                out.append(f"{head} was {g['word'].upper()}{times}. The tool's own words: \"{g['error']}\".{repeat} "
                           f"Say plainly that it was {g['word']}, and give the tool's words as they are.")
                continue
            out.append(f"{head} FAILED{times}: {g['error']}.{repeat} This attempt did not succeed and returned "
                       "nothing to report: it is not a result, not a success, and not an empty file or folder. "
                       "Say plainly that it failed.")
        elif g['failed']:
            out.append(f"{head} failed {g['failed']} time(s) before a later identical call succeeded.{repeat}")
        else:
            out.append(f"{head} ran {g['tries']} times with exactly the same arguments; the repeats were the "
                       "same request, not new evidence.")
    return out[-limit:]


_OWNED = __import__('re').compile(
    r"\b(?:fail(?:s|ed|ure)?|couldn['’]?t|could not|can['’]?t|cannot|unable|not able|wasn['’]?t able|"
    r"not found|no (?:such )?file|doesn['’]?t exist|does not exist|isn['’]?t there|is not there|missing|"
    r"error|didn['’]?t work|did not work|refused|wrong path|not done)\b", __import__('re').I)


def unresolved(receipts):
    """Calls whose last identical attempt failed and that no later call of the same tool made good."""
    rows = [r for r in receipts or () if isinstance(r, dict) and r.get('success') in (True, False)]
    out = []
    for i, row in enumerate(rows):
        if row.get('success') is not False:
            continue
        name, shown = _name_args(row)
        if not isinstance(name, str) or not name or name in _SKIP or name == 'lookup_loop':
            continue
        if any(_name_args(later)[0] == name and later.get('success') is True for later in rows[i + 1:]):
            continue
        if name not in out:
            out.append(name)
    return out


def draft_conflict(draft, receipts):
    """A draft that is silent about a still-failed call this turn gets the receipt finalizer's one rewrite."""
    if not isinstance(draft, str) or not draft.strip():
        return None
    failed = unresolved(receipts)
    if not failed or _OWNED.search(draft):
        return None
    return {'tool': failed[-1], 'operation': '', 'reason': 'unreported_failure',
            'call_state': 'failed', 'effect_state': 'failed'}
