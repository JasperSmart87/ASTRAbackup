"""Solo tool fixes (Wren, 20 Oct 2026; Jasper asked 13:55 BST to fix what flagged up; staged only, default off).

Three switches, each '1' to turn on; unset = today's behaviour exactly (AST off-identity in TEST_RESULTS.txt):

ASTRA_FINISH_FIELDS            update_activity finish: the schema says which fields finish needs, and a finish that
                               lacks one fails with the facts -- which fields came, which is empty or too long.
                               Nothing is filled in for her: evidence is a quoted tool result, outcome is her own
                               account; one is never copied into the other (12:29 turn: 6 rejections that only said
                               "Outcome must be text of 1 to 2000 characters." while evidence was given each time).
ASTRA_COMPLETED_ACTIVITY_FACTS a completed activity says so first, with when, revision, verdict, and that its entries
                               stay readable; a repeat of the finish that already applied says it already applied
                               (13:01 turn: the same finish sent twice got "revision 7 is stale", then "This activity
                               is completed. Start a new activity..."). The stale-revision note ends in a fact, not an
                               instruction. A successful finish says the activity is complete and that finish_task
                               ends the turn when she chooses -- nothing stops the turn for her.
ASTRA_TOOLCALL_PARSE_RECOVER   a tool call whose arguments are not valid JSON (cut off mid-string at the 600-token
                               reply limit, 13:33 turn) is not run, gets a plain receipt, and its arguments are
                               replaced by {} in the replayed history: llama-server parses every replayed tool call
                               and answers 500 for the whole request otherwise (common/chat.cpp func_args_not_string),
                               which is what ended the 13:33 turn. The next round may use up to 1200 reply tokens.
                               If that 500 still arrives, the history is cleaned and the round is retried once.
ASTRA_FINISH_FIELDS_SHORT      (Wren, 20 Oct 2026 21:40; Jasper) with ASTRA_FINISH_FIELDS: the finish paragraph added to
                               update_activity's description is one short line naming the fields finish needs; the
                               wording that repeated the per-field descriptions (outcome's 1-2000 characters, verdict's
                               pass/fail/unverified) is left to those fields. Fields, enums and required are unchanged.
                               Unset or 0 = the full paragraph, as before.
Nothing here raises out of the formatting helpers except the deliberate ValueError of check_finish_fields.
"""
import json
import os
import re
import time

SWITCHES = ('ASTRA_FINISH_FIELDS', 'ASTRA_COMPLETED_ACTIVITY_FACTS', 'ASTRA_TOOLCALL_PARSE_RECOVER')
OUTCOME_MAX = 2000
EVIDENCE_MAX = 600
RECOVERY_BUDGET = 1200
MAX_500_RECOVERIES = 3
LEAK_SWITCH = 'ASTRA_SOLO_LEAKED_CALL'
_LEAK_HEAD = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)\[ARGS\]')
_LEAK_TAIL = ('</s>', '<|im_end|>', '[/TOOL_CALLS]', '[/THINK]')


def leaked_on():
    """ASTRA_SOLO_LEAKED_CALL (2 Dec 2026, default on, 0 = off): see leaked_call."""
    return os.environ.get(LEAK_SWITCH, '1').strip() != '0'


def leaked_call(content, allowed):
    """12:34:40 GMT 2 Dec 2026: her quiet-choice turn ended with the plain reply
    'I will pause this turn for now and rest briefly.[/THINK]rest[ARGS]{"minutes": 30}' -- the model wrote its tool call
    as text, llama-server returned no tool call, so nothing ran, no receipt was made, and the turn closed as her own ending.
    local_runtime decodes only '[TOOL_CALLS]name[ARGS]{json}'. This reads that same shape from the END of a solo reply:
    NAME[ARGS]{json object} with nothing after the object but an end marker, NAME one of the tools offered this turn
    (allowed). Returns (prose before the call, call dict in the shape the model client returns) or None. Nothing is guessed:
    no match, an unknown name, JSON that does not parse, a non-object, or any words after the object -> None, as before."""
    text = content if isinstance(content, str) else ''
    if '[ARGS]' not in text:
        return None
    allowed = set(allowed or ())
    for m in _LEAK_HEAD.finditer(text):
        name = m.group(1)
        if name not in allowed:
            continue
        rest = text[m.end():].lstrip()
        try:
            args, end = json.JSONDecoder().raw_decode(rest)
        except ValueError:
            continue
        if not isinstance(args, dict):
            continue
        tail = rest[end:].strip()
        while tail:
            for mark in _LEAK_TAIL:
                if tail.endswith(mark):
                    tail = tail[:-len(mark)].strip()
                    break
            else:
                break
        if tail:
            continue
        prose = text[:m.start()]
        for mark in ('[TOOL_CALLS]', '[/THINK]', '[THINK]'):
            prose = prose.replace(mark, ' ')
        prose = re.sub(r'[ \t]+', ' ', prose).strip()
        return prose, {'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args, ensure_ascii=False)}}
    return None
_PARSE_500 = re.compile(r'Failed to parse tool call arguments as JSON', re.I)


def on(switch):
    return os.environ.get(switch, '0').strip() == '1'


def _when(ts):
    try:
        t = time.localtime(float(ts))
        return time.strftime('%d %b %H:%M', t) + (' BST' if t.tm_isdst > 0 else ' GMT')
    except Exception:  # noqa: BLE001
        return 'an unrecorded time'


def _given(value):
    return isinstance(value, str) and bool(value.strip())


# --------------------------------------------------------------- ASTRA_FINISH_FIELDS
FINISH_TEXT = (' Fields for action finish: identity, revision, outcome (my own account of the result, 1 to 2000 '
               'characters) and a notebook that already has text. With a check, verdict too: pass also needs evidence '
               '(a quote of a tool result from this turn, up to 600 characters); fail also needs a new next_step; '
               'unverified needs neither. evidence and outcome are separate fields; one does not stand in for the other.')

FINISH_TEXT_SHORT = (' Fields for action finish: identity, revision, outcome, and a notebook that already has text; '
                     'with a check, verdict too (evidence: up to 600 characters from this turn, separate from outcome).')


def _finish_text():
    return FINISH_TEXT_SHORT if os.environ.get('ASTRA_FINISH_FIELDS_SHORT', '0').strip() == '1' else FINISH_TEXT


def finish_schema(schema):
    """Add the finish field list to update_activity's description and outcome's own description (in place)."""
    for tool in schema:
        f = tool.get('function') or {}
        if f.get('name') != 'update_activity':
            continue
        if FINISH_TEXT not in f.get('description', '') and FINISH_TEXT_SHORT not in f.get('description', ''):
            f['description'] = f.get('description', '') + _finish_text()
        props = f.get('parameters', {}).get('properties', {})
        if 'outcome' in props:
            props['outcome'] = dict(props['outcome'], description=(
                'With action finish, required: my account of the result, 1 to 2000 characters.'))
    return schema


def finish_gaps(args, current, checking):
    """Facts about a finish call's fields: (received, problems). Empty problems = nothing missing here."""
    received, problems = [], []
    for key in ('verdict', 'outcome', 'evidence', 'check', 'notebook', 'next_step'):
        v = args.get(key)
        if v is None:
            continue
        if isinstance(v, str):
            received.append(f'{key} ({len(v.strip())} characters)' if key != 'verdict' else f'verdict "{v}"')
        else:
            received.append(f'{key} (not text)')
    outcome = args.get('outcome')
    if outcome is None or (isinstance(outcome, str) and not outcome.strip()):
        problems.append('outcome was ' + ('not given' if outcome is None else 'empty'))
    elif not isinstance(outcome, str):
        problems.append('outcome was not text')
    elif len(outcome.strip()) > OUTCOME_MAX:
        problems.append(f'outcome was {len(outcome.strip())} characters; the limit is {OUTCOME_MAX}')
    notebook = args.get('notebook')
    if not _given(notebook) and not _given((current or {}).get('notebook')):
        problems.append('the notebook has no text yet')
    if checking:
        verdict = args.get('verdict') or 'unverified'
        evidence = args.get('evidence')
        if verdict == 'pass' and not _given(evidence):
            problems.append('verdict pass came without evidence')
        if isinstance(evidence, str) and len(evidence.strip()) > EVIDENCE_MAX:
            problems.append(f'evidence was {len(evidence.strip())} characters; the limit is {EVIDENCE_MAX}')
        if verdict == 'fail':
            ns = args.get('next_step')
            if not _given(ns) or ns.strip() == str((current or {}).get('next_step') or '').strip():
                problems.append('verdict fail came without a new next_step')
    return received, problems


def check_finish_fields(args, current, checking=None):
    """Raise ValueError with the facts when a finish call lacks a field; return None otherwise."""
    if checking is None:
        checking = os.environ.get('ASTRA_ACTIVITY_CHECK', '0').strip() == '1'
    received, problems = finish_gaps(args, current, checking)
    if not problems:
        return None
    rev = args.get('revision')
    raise ValueError('Nothing was saved; the activity is unchanged' + (f' at revision {rev}' if isinstance(rev, int) else '')
                     + '. Finish needs outcome (my account of the result, 1 to 2000 characters)'
                     + (' and, with verdict pass, evidence' if checking else '') + '. '
                     + '; '.join(problems) + '. Received: ' + (', '.join(received) or 'no finish fields') + '.')


# ---------------------------------------------------- ASTRA_COMPLETED_ACTIVITY_FACTS
def completed_message(item, revision=None, action=None, outcome=None):
    when = _when(item.get('updated_at'))
    rev = item.get('revision')
    verdict = item.get('verdict')
    same = (action == 'finish' and _given(outcome)
            and ' '.join(str(outcome).split()) == ' '.join(str(item.get('outcome') or '').split()))
    head = (f'This finish was already applied: the activity was completed at {when} (revision {rev}'
            if same else f'This activity was completed at {when} (revision {rev}')
    head += (f', verdict {verdict})' if verdict else ')')
    stale = (f' The call named revision {revision}.' if isinstance(revision, int) and revision != rev else '')
    if os.environ.get('ASTRA_ACTIVITY_NEXT_STEP', '0').strip() == '1':
        # The old text said "a new activity" without naming the tool, and she wrote into the finished notebook again
        # (10 edits in one turn, 28 Nov). The next step is named.
        return (head + '. Completed activities take no edits, so nothing was changed.' + stale
                + ' Its notebook and outcome stay readable with read_activity. To carry on this work, create_activity'
                  ' (title, purpose, solo or shared) starts a new notebook; put the next step and what was learned there.')
    return (head + '. Completed activities take no edits, so nothing was changed.' + stale
            + ' Its notebook and outcome stay readable with read_activity, and further work can go in a new activity.')


def no_match_message(name, matches=0):
    """No saved activity has this id or title. Old text unless ASTRA_ACTIVITY_NEXT_STEP is 1 and nothing matched."""
    old = 'List activities and choose an ID. A title must match exactly one notebook.'
    if os.environ.get('ASTRA_ACTIVITY_NEXT_STEP', '0').strip() != '1' or matches != 0:
        return old
    return (f"No saved activity has the id or title {str(name)[:60]!r}. list_activities shows the saved ids and titles; "
            'create_activity (title, purpose, solo or shared) starts a new notebook.')


def conflict_hint(item, revision):
    notebook = str(item.get('notebook') or '')
    excerpt = notebook if len(notebook) <= 400 else notebook[:120] + ' ... ' + notebook[-260:]
    return (f"The activity changed: revision {revision} is stale; current_revision is {item['revision']}. "
            f'My edit was not applied. Current notebook ({len(notebook)} characters): "{excerpt}". '
            f"Current next_step: \"{str(item.get('next_step') or '')[:160]}\". "
            f"An update_activity with revision {item['revision']} would apply; a save replaces the whole notebook, "
            'an append keeps it.')


def finished_note(item):
    try:
        if isinstance(item, dict) and item.get('state') == 'completed':
            return dict(item, note=(f"Completed at {_when(item.get('updated_at'))}, revision {item.get('revision')}"
                                    + (f", verdict {item['verdict']}" if item.get('verdict') else '')
                                    + '. It takes no more edits. finish_task ends this turn whenever I choose.'))
    except Exception:  # noqa: BLE001
        pass
    return item


# ------------------------------------------------------ ASTRA_TOOLCALL_PARSE_RECOVER
_UNREADABLE = {}


def _why(error):
    msg = getattr(error, 'msg', '') or str(error)
    low = msg.lower()
    if 'unterminated string' in low:
        return 'missing closing quote'
    if "expecting ',' delimiter" in low:
        return 'missing comma or closing bracket'
    if 'expecting value' in low:
        return 'a value is missing'
    if 'expecting property name' in low:
        return 'an object key is missing'
    return msg[:80] or 'unreadable'


def mark_unreadable(calls):
    """Before history keeps these calls: replace arguments that are not valid JSON with '{}' (so the replay
    parses) and remember the raw text by object id for the receipt. Returns how many were marked."""
    n = 0
    for call in calls or ():
        _UNREADABLE.pop(id(call), None)
        f = call.get('function') if isinstance(call, dict) else None
        if not isinstance(f, dict):
            continue
        raw = f.get('arguments', '{}')
        if not isinstance(raw, str):
            continue
        try:
            json.loads(raw or '{}')
        except json.JSONDecodeError as error:
            _UNREADABLE[id(call)] = {'raw': raw, 'why': _why(error), 'name': f.get('name')}
            f['arguments'] = '{}'
            n += 1
    return n


def unreadable(call):
    return id(call) in _UNREADABLE


def note_finish(calls, finish_reason, limit):
    """ASTRA_SOLO_EDIT_ROOM: remember how the generation that produced these unreadable calls stopped."""
    for call in calls or ():
        info = _UNREADABLE.get(id(call))
        if info is not None:
            info['finish_reason'], info['limit'] = finish_reason, limit


def unreadable_receipt(call):
    info = _UNREADABLE.pop(id(call), None) or {'raw': '', 'why': 'unreadable', 'name': None}
    raw = info['raw']
    tail = raw[-40:].replace('\n', ' ')
    name = info.get('name') or 'tool'
    if info.get('finish_reason') == 'length':   # ASTRA_SOLO_EDIT_ROOM: cut off at the reply limit, not bad JSON
        return {'call': {'name': name, 'arguments_characters': len(raw), 'arguments_tail': tail},
                'success': False, 'unreadable_arguments': True, 'finish_reason': 'length',
                'error': __import__('solo_edit_room').length_error(info.get('limit'), len(raw), tail)}
    return {'call': {'name': name, 'arguments_characters': len(raw), 'arguments_tail': tail},
            'success': False, 'unreadable_arguments': True,
            'error': (f"My last tool call couldn't be read: its arguments weren't valid JSON ({info['why']}; "
                      f'they end after {len(raw)} characters with "{tail}"). Nothing was run.')}


def is_parse_500(error):
    code = getattr(error, 'status_code', None)
    return (code in (None, 500)) and bool(_PARSE_500.search(str(error)))


def clean_history(history):
    """Replace every replayed tool-call arguments string that is not valid JSON with '{}'. Returns the count."""
    n = 0
    for m in history or ():
        for call in (m.get('tool_calls') or []) if isinstance(m, dict) else []:
            f = call.get('function') if isinstance(call, dict) else None
            if isinstance(f, dict) and isinstance(f.get('arguments'), str):
                try:
                    json.loads(f['arguments'] or '{}')
                except json.JSONDecodeError:
                    f['arguments'] = '{}'
                    n += 1
    return n


def recover_parse_500(error, receipts, history, round_index, alternate=True):
    """The model server refused the request over unreadable tool-call JSON. At most once per round and
    MAX_500_RECOVERIES per turn: clean the history, add a plain note, mark the receipt; True = retry the round."""
    if not is_parse_500(error) or not receipts:
        return False
    done = [r for r in receipts if r.get('parse_recovered_round') is not None]
    if len(done) >= MAX_500_RECOVERIES or any(r.get('parse_recovered_round') == round_index for r in done):
        return False
    cleaned = clean_history(history)
    receipts[-1]['parse_recovered_round'] = round_index
    receipts[-1]['history_calls_cleaned'] = cleaned
    if alternate:
        history.append({'role': 'assistant', 'content': ''})
    history.append({'role': 'user', 'content': (
        "My last tool call couldn't be read: its arguments weren't valid JSON (missing closing quote). Nothing was run."
        if cleaned or 'closing quote' in str(error) or 'invalid string' in str(error) else
        "My last tool call couldn't be read: its arguments weren't valid JSON. Nothing was run.")})
    return True


def wants_bigger_budget(receipts):
    return bool(receipts) and bool(receipts[-1].get('unreadable_arguments')
                                   or receipts[-1].get('parse_recovered_round') is not None)
