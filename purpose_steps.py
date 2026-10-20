"""Purpose steps 1 + 2 (Wren, 20 Oct 2026; Jasper 16:21 BST "Make a list and follow it"). Every switch default off.

ASTRA_PURPOSE_SOLO_TOOLS=1  (solo turns only; not voice choices, not the wrap-up round)
  * Tools she has not used lately are not listed each round: search_actions, read_memory, read_exchange,
    create_activity, interests, wake_state (300 solo turns: used 0, 0, 0, 13, 4, 0 times). They stay listed when
    - she used one in her last RECENT_N quiet turns (turn_journal), on an activity offered this turn
      (purpose_tool_counts.json), or in this turn already,
    - select_tools loaded their group this turn, or search ran this turn (read_memory/read_exchange follow it),
    - the turn is a free choice (no eligible activity): create_activity and interests stay (that prompt names them).
    Nothing is disabled: every daily and memory tool still runs if called (memory_agent's `available` is unchanged),
    and select_tools still loads any group.
  * select_tools costs no round once per turn (the round it used is given back), so loading a group is cheap.
  * The per-tool round texts written for chat ("the current user request") read as her own solo step.
ASTRA_PURPOSE_CHAT_RULES=1  (conversation turns: Discord text, local chat, Discord voice)
  * The Watch-history rule line rides only when a Watch tool (read_watch_history / read_watch_source) is offered,
    the adapter/learning-status line only when read_learning_status is offered. Every other SYSTEM line stays.
    EVIDENCE_SCOPE in the identity stays (it qualifies the genesis prompt's training statement).
All functions never raise: on any problem the input comes back unchanged."""
import os
import re
import time

RECENT_N = 20
MOVED = ('search_actions', 'read_memory', 'read_exchange', 'create_activity', 'interests', 'wake_state')
FREE_CHOICE_KEEP = ('create_activity', 'interests')
FREE_CHOICE_MARK = 'No saved solo activity is currently eligible'
QUIET = ('solo activity continuation', 'self-directed quiet choice')
SOLO_WORDING = (
    ('You are Astra executing the current user request. ',
     'You are Astra carrying out your own chosen step in your solo turn; no person is asking. '),
    ('You are Astra using your easel to complete the current user request. ',
     'You are Astra using your easel for your own chosen step in your solo turn; no person is asking. '),
    ('You are Astra answering the current request using body evidence. ',
     'You are Astra using body evidence for your own chosen step in your solo turn. '),
)
WATCH_TOOLS = {'read_watch_history', 'read_watch_source'}
LEARNING_TOOLS = {'read_learning_status'}
_cache = {'at': 0.0, 'names': frozenset()}


def on(switch):
    return os.environ.get(switch, '0').strip() == '1'


def tool_name(r):
    if not isinstance(r, dict):
        return None
    a = r.get('arguments')
    return (a.get('action') if isinstance(a, dict) else None) or (r.get('call') or {}).get('name')


def recent_quiet_tools(n=RECENT_N, journal=None, now=None):
    """Tool names in her last n quiet turns (cached 120 s)."""
    now = time.time() if now is None else now
    if journal is None and now - _cache['at'] < 120:
        return set(_cache['names'])
    try:
        if journal is None:
            import turn_journal as journal  # noqa: PLC0415
        rows = []
        for o in QUIET:
            rows += journal.recent_by_origin(o, n)
        rows = sorted(rows, key=lambda r: -float(r.get('at') or 0))[:n]
        names = {tool_name(r) for row in rows for r in (row.get('receipts') or [])} - {None}
    except Exception:  # noqa: BLE001
        names = set(MOVED)          # unreadable journal: hide nothing
    if journal is not None and getattr(journal, '__name__', '') == 'turn_journal':
        _cache.update(at=now, names=frozenset(names))
    return names


def focal_tools(user_text):
    """Tools I used on the activities offered in this turn (purpose_tool_counts.json, written after each solo turn)."""
    try:
        import purpose_loader  # noqa: PLC0415
        counts = purpose_loader._counts()
        ids = set(re.findall(r'"id": "([0-9a-f-]{36})"', str(user_text or '')))
        return {name for i in ids for name in (counts.get(i) or {})}
    except Exception:  # noqa: BLE001
        return set()


def keep_names(receipts, user_text, groups, recent):
    keep = set(recent) | focal_tools(user_text)
    for r in receipts or []:
        n = tool_name(r)
        keep.add(n)
        if n == 'select_tools':
            g = (r.get('arguments') or {}).get('group')
            keep |= set((groups or {}).get(g, ()))
        if n == 'search':
            keep |= {'read_memory', 'read_exchange'}
    if FREE_CHOICE_MARK in str(user_text or ''):
        keep |= set(FREE_CHOICE_KEEP)
    return keep


def solo_round(system, tools, receipts, user_text, groups, recent=None):
    """(system, tools) for one solo round with the lately-unused tools left unlisted."""
    try:
        recent = recent_quiet_tools() if recent is None else recent
        keep = keep_names(receipts, user_text, groups, recent)
        tools = [t for t in tools if t['function']['name'] not in MOVED or t['function']['name'] in keep]
        for a, b in SOLO_WORDING:
            system = system.replace(a, b)
        return system, tools
    except Exception:  # noqa: BLE001
        return system, tools


def refund_select(round_index, receipts, daily):
    """Give back the round a select_tools call used, once per turn."""
    try:
        if (daily is not None and not daily.get('_purpose_select_refunded') and receipts
                and tool_name(receipts[-1]) == 'select_tools' and receipts[-1].get('success') and round_index > 1):
            daily['_purpose_select_refunded'] = True
            return round_index - 1
    except Exception:  # noqa: BLE001
        pass
    return round_index


def rule_lines(system_text):
    """The SYSTEM lines step 2 scopes: {'watch': line, 'learning': line} (each only if present)."""
    out = {}
    for line in str(system_text or '').split('\n'):
        if 'read_watch_history supplies' in line:
            out['watch'] = line
        elif line.startswith('For adapter or learning status, read_learning_status'):
            out['learning'] = line
    return out


def chat_rules(grounded, system_text, offered):
    """grounded system without the Watch / learning rule line when that tool is not offered this turn."""
    try:
        offered = set(offered or ())
        lines = rule_lines(system_text)
        for key, tools in (('watch', WATCH_TOOLS), ('learning', LEARNING_TOOLS)):
            line = lines.get(key)
            if line and not (offered & tools) and (line + '\n') in grounded:
                grounded = grounded.replace(line + '\n', '', 1)
        return grounded
    except Exception:  # noqa: BLE001
        return grounded
