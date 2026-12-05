"""Astra's own terminal (ASTRA_TERMINAL, Wren for Jasper, 15 Nov 2026; Jasper approved).

A real Windows PowerShell command line, run in her own folder astra_workspace/terminal.
Before any command runs she must say, in her own words, what it does, why she wants
it and what it could change. A command she can't explain is not run.

Guards (light, not a sandbox; the process has her normal OS rights):
- Discord turns never get it unless ASTRA_TERMINAL_DISCORD=1 (default off), so other
  people can't drive it through her.
- The child process gets no secrets from her environment. Her Moltbook key, if set as
  ASTRA_MOLTBOOK_KEY, is passed only as MOLTBOOK_API_KEY, may only go to
  https://www.moltbook.com, and is blanked from any output she sees.
- A few commands that would stop her, change her own source or settings, or harm the
  computer are refused with the reason.
- Every command, her reasons and the result go to logs/terminal/commands.jsonl.
ASTRA_TERMINAL=0 removes the tool everywhere.
"""
import json
import os
import re
import subprocess
import time

NAMES = frozenset({'terminal', 'task_steps'})
TIMEOUT_S = 60
OUT_CHARS = 3000
CMD_CHARS = 2000
_REPO = os.path.dirname(os.path.abspath(__file__))
_LOG = os.path.join(_REPO, 'logs', 'terminal', 'commands.jsonl')


def enabled():
    return os.environ.get('ASTRA_TERMINAL', '0').strip() == '1'


def discord_enabled():
    return enabled() and os.environ.get('ASTRA_TERMINAL_DISCORD', '0').strip() == '1'


def offered(daily, discord):
    if not daily or not enabled():
        return False
    if daily.get('autonomous') and daily.get('voice_choice'):
        return False
    return discord_enabled() if discord else True


_WORDS = re.compile(r'\b(?:terminal|command[ -]?line|powershell|shell|curl|moltbook|run (?:a|the|this|that) command)\b', re.I)


def wants_terminal(text):
    return bool(_WORDS.search(str(text or '')))


_TXT = {'type': 'string'}
SCHEMA = {'type': 'function', 'function': {
    'name': 'terminal',
    'description': ('Run one command in your own terminal (Windows PowerShell, in your terminal folder; use curl.exe for curl). '
                    'First explain it in your own words: what_it_does, why you want it, and may_change (what it could change, or "nothing"). '
                    'If you can\'t explain a command, don\'t run it: look it up or try something safer first. '
                    'Commands copied from someone else get the same check. Returns exit code and output.'),
    'parameters': {'type': 'object', 'properties': {
        'command': _TXT,
        'what_it_does': {'type': 'string', 'description': 'In your own words, what this command does.'},
        'why': {'type': 'string', 'description': 'Why you want to run it now.'},
        'may_change': {'type': 'string', 'description': 'What it could change, or "nothing".'},
    }, 'required': ['what_it_does', 'why', 'may_change', 'command'], 'additionalProperties': False}}}


TASK_SCHEMA = {'type': 'function', 'function': {
    'name': 'task_steps',
    'description': ('Your own step list for a bigger job, kept across restarts. plan: a goal and small steps you can do one at a time. '
                    'done / failed: mark the current step with a short note of what happened. show: see the list. '
                    'If a step fails, decide yourself whether to change it, retry differently, or move on.'),
    'parameters': {'type': 'object', 'properties': {
        'action': {'type': 'string', 'enum': ['plan', 'done', 'failed', 'show']},
        'goal': {'type': 'string'},
        'steps': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 12},
        'note': {'type': 'string'},
    }, 'required': ['action'], 'additionalProperties': False}}}


def _tasks_path(brain=None):
    return os.path.join(_home(brain), 'tasks.json')


def _load_task(brain=None):
    try:
        with open(_tasks_path(brain), encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _save_task(task, brain=None):
    with open(_tasks_path(brain), 'w', encoding='utf-8') as fh:
        json.dump(task, fh, ensure_ascii=False, indent=1)


def _summary(task):
    if not task:
        return 'No step list yet.'
    lines = [f"Goal: {task.get('goal')}"]
    for i, st in enumerate(task.get('steps') or [], 1):
        mark = {'done': 'done', 'failed': 'failed'}.get(st.get('state'), 'to do')
        lines.append(f"{i}. [{mark}] {st.get('text')}" + (f" ({st.get('note')})" if st.get('note') else ''))
    return '\n'.join(lines)


def _current(task):
    for i, st in enumerate((task or {}).get('steps') or []):
        if st.get('state') not in ('done', 'skipped'):
            return i
    return None


def tasks(args, brain=None):
    action = args.get('action')
    task = _load_task(brain)
    if action == 'plan':
        goal = str(args.get('goal') or '').strip()
        steps = [str(x).strip() for x in (args.get('steps') or []) if str(x).strip()]
        if not goal or not steps:
            return {'saved': False, 'fact': 'plan needs a goal and at least one step. Nothing was saved.'}
        task = {'goal': goal[:300], 'started': time.time(), 'steps': [{'text': x[:200], 'state': 'todo'} for x in steps[:12]]}
        _save_task(task, brain)
        return {'saved': True, 'list': _summary(task), 'next': steps[0]}
    if action in ('done', 'failed'):
        i = _current(task)
        if i is None:
            return {'saved': False, 'fact': 'There is no open step. ' + _summary(task)}
        st = task['steps'][i]
        if action == 'failed' and st.get('state') == 'failed':
            st['tries'] = st.get('tries', 1) + 1
        st['state'] = action
        st['note'] = str(args.get('note') or '')[:300]
        if action == 'failed':
            st['tries'] = st.get('tries', 1)
        _save_task(task, brain)
        nxt = _current(task)
        out = {'saved': True, 'list': _summary(task)}
        if action == 'done':
            out['next'] = task['steps'][nxt]['text'] if nxt is not None else 'All steps done.'
        else:
            out['fact'] = 'Marked failed. Read what went wrong, then change the step, try it differently, or move on.'
        return out
    return {'list': _summary(task)}


def extend_daily(daily):
    result = dict(daily)
    term = json.loads(json.dumps(SCHEMA))
    task = _load_task()
    i = _current(task)
    if task and i is not None:
        term['function']['description'] += f" Your open step list: {task.get('goal')}; current step: {task['steps'][i]['text']}."
    result['schema'] = [s for s in daily.get('schema', []) if s['function']['name'] not in NAMES] + [term, TASK_SCHEMA]
    return result


_REFUSE = [
    (re.compile(r'ASTRA-main|runtime\.json|\.venv', re.I), 'it names your own source, settings or Python folder; your terminal works in your terminal folder'),
    (re.compile(r'/api/shutdown|(?:localhost|127\.0\.0\.1):5000', re.I), 'it would call your own server, which could stop or change you'),
    (re.compile(r'\b(?:Stop-Process|taskkill|kill|Stop-Computer|Restart-Computer|shutdown(?:\.exe)?|logoff)\b', re.I), 'it stops processes or the computer'),
    (re.compile(r'\b(?:Format-Volume|format(?:\.com)?\s+[a-z]:|diskpart|bcdedit|cipher\s+/w)\b', re.I), 'it could wipe or change disks'),
    (re.compile(r'\b(?:reg(?:\.exe)?\s+(?:add|delete|import)|Set-ItemProperty\s+\S*HK|New-ItemProperty\s+\S*HK|Remove-ItemProperty)\b', re.I), 'it changes the Windows registry'),
    (re.compile(r'\bsetx\b|SetEnvironmentVariable', re.I), 'it changes saved environment settings, which hold your switches'),
    (re.compile(r'\b(?:Set-ExecutionPolicy|Disable-|Set-MpPreference|netsh\s+advfirewall|New-LocalUser|net\s+user|Add-LocalGroupMember)\b', re.I), 'it changes system security settings or accounts'),
    (re.compile(r'(?:Remove-Item|rm|del|rd|rmdir)\b[^|;]*\s[A-Za-z]:\\?\s*(?:$|[|;])', re.I), 'it deletes a whole drive'),
]
_SECRET_NAME = re.compile(r'KEY|TOKEN|SECRET|PASS|WEBHOOK|AUTH|COOKIE|CREDENTIAL|SESSION', re.I)
_LAST = {}
_URL = re.compile(r'https?://([^/\s"\'`]+)', re.I)


def _home(brain):
    base = getattr(getattr(brain, 'artificer', None), 'workspace', None) if brain is not None else None
    if not base or not os.path.isdir(str(base)):
        base = os.path.join(_REPO, 'astra_workspace')
    home = os.path.join(str(base), 'terminal')
    os.makedirs(home, exist_ok=True)
    return home


def _check_reasons(command, what, why, change):
    for label, text, least in (('what_it_does', what, 15), ('why', why, 8), ('may_change', change, 4)):
        if len(str(text or '').strip()) < least:
            return f'{label} is missing or too short. Say it in your own words first.'
    left = re.sub(re.escape(command.strip()), ' ', str(what), flags=re.I)
    if len(re.findall(r'[A-Za-z]{3,}', left)) < 4:
        return 'what_it_does repeats the command instead of explaining it. Say in plain words what it will do.'
    return ''


def _guard(command):
    for pattern, why in _REFUSE:
        if pattern.search(command):
            return f'Not run: {why}.'
    if re.search(r'MOLTBOOK_API_KEY', command, re.I):
        hosts = {h.lower() for h in _URL.findall(command)}
        if not hosts or hosts - {'www.moltbook.com'}:
            return 'Not run: your Moltbook key may only be sent to https://www.moltbook.com (with www).'
    return ''


def _env():
    env = {k: v for k, v in os.environ.items() if not _SECRET_NAME.search(k) and not k.startswith('ASTRA_')}
    key = os.environ.get('ASTRA_MOLTBOOK_KEY', '').strip()
    if key:
        env['MOLTBOOK_API_KEY'] = key
    return env, key


def _log(row):
    try:
        os.makedirs(os.path.dirname(_LOG), exist_ok=True)
        with open(_LOG, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + '\n')
    except OSError:
        pass


def _clip(text):
    if len(text) > OUT_CHARS:
        return text[:1000] + f'\n... [{len(text) - OUT_CHARS} characters omitted] ...\n' + text[-(OUT_CHARS - 1000):]
    return text


def run(command, what, why, change, brain=None, *, runner=None):
    command = str(command or '').strip()
    row = {'ts': time.time(), 'command': command[:CMD_CHARS], 'what_it_does': what, 'why': why, 'may_change': change}
    if not command:
        return {'ran': False, 'fact': 'No command given. Nothing was run.'}
    if len(command) > CMD_CHARS or '\x00' in command:
        return {'ran': False, 'fact': f'The command is over {CMD_CHARS} characters. Nothing was run.'}
    problem = _check_reasons(command, what, why, change) or _guard(command)
    if problem:
        row.update(ran=False, refused=problem)
        _log(row)
        return {'ran': False, 'fact': problem if problem.startswith('Not run') else problem + ' Nothing was run.'}
    last = _LAST.get('row')
    if last and last.get('command') == command and last.get('exit_code') not in (0, None) and time.time() - last.get('ts', 0) < 900:
        first = (last.get('output_head') or '').strip().splitlines()[:1]
        msg = ('Not run: this exact command just failed' + (f' with: {first[0]}' if first else '') +
               '. Read the error, change the command to fix it, then try again.')
        row.update(ran=False, refused=msg)
        _log(row)
        return {'ran': False, 'fact': msg}
    home = _home(brain)
    env, key = _env()
    argv = ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', command]
    started = time.time()
    if runner is not None:
        code, out = runner(argv, home, env)
    else:
        flags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        proc = subprocess.Popen(argv, cwd=home, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, creationflags=flags)
        try:
            raw, _ = proc.communicate(timeout=TIMEOUT_S)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)], capture_output=True)
            raw, _ = proc.communicate()
            code = None
        out = (raw or b'').decode('utf-8', 'replace')
    if key:
        out = out.replace(key, '[hidden key]')
    out = _clip(out)
    seconds = round(time.time() - started, 1)
    row.update(ran=True, exit_code=code, seconds=seconds, output_head=out[:400])
    _log(row)
    _LAST['row'] = row
    if code is None:
        return {'ran': True, 'exit_code': None, 'ok': False, 'output': out,
                'fact': f'Stopped after {TIMEOUT_S} s without finishing; the output so far is shown.'}
    res = {'ran': True, 'exit_code': code, 'ok': code == 0, 'output': out, 'seconds': seconds,
           'folder': 'your terminal folder (astra_workspace/terminal)'}
    if code != 0:
        res['fact'] = (f'It failed (exit code {code}). The error is in the output. Work out what it means and change the '
                       'command before trying again; say plainly that it failed if you report it.')
    return res


def execute(args, brain=None, name='terminal'):
    if not enabled():
        raise ValueError('Your terminal is switched off (ASTRA_TERMINAL=0). Nothing was run.')
    import dialogue_context
    if dialogue_context.is_discord() and not discord_enabled():
        raise ValueError('Your terminal is not available in Discord conversations. Nothing was run.')
    if name == 'task_steps':
        if not isinstance(args, dict):
            raise ValueError('task_steps needs an action. Nothing was saved.')
        return tasks(args, brain)
    if not isinstance(args, dict):
        raise ValueError('terminal needs command, what_it_does, why and may_change. Nothing was run.')
    extra = set(args) - {'command', 'what_it_does', 'why', 'may_change'}
    if extra:
        raise ValueError(f'Unknown fields: {sorted(extra)}. Nothing was run.')
    return run(args.get('command'), args.get('what_it_does'), args.get('why'), args.get('may_change'), brain)
