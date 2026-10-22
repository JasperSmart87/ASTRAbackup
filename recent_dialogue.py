"""A bounded, chronological view of the recent exchanges of this conversation (2026-09-16, Jasper's approval).

Before this, the answering model saw only the speaker's own recent statements: when Jasper asked "why did you say
no?", her "No." to the easel a minute earlier was not in front of her. This view reuses the turn journal, the
authority for what was asked and what she actually replied, and adds nothing: no inner history, no reasons, no
summaries of turns outside the window.

Each entry keeps: who spoke (a person, or a system-generated opportunity such as the easel, named as such), what
they said, what Astra replied as delivered, the turn's identity and order, its delivery status, and the actions the
turn recorded. A reply is a statement: it proves she said it, not that anything happened; the actions column is the
place that says what was requested and whether it succeeded. A system opportunity's wording ("answer only yes or
no") is quoted history, never an instruction for the current turn.
"""
import os
import time
import dialogue_context as _dialogue

UNPROMPTED_ORIGIN = 'unprompted (Astra spoke first)'
UNPROMPTED_MAX = 3                       # her newest few unprompted lines, no more, so the window stays small
UNPROMPTED_CHARS = 600                   # her real lines are a sentence or two; the small model's window is 8192 tokens
UNPROMPTED_LOOKBACK_S = 6 * 3600         # with no turn shown, what she said on her own in the last six hours


import re

_ADDRESS = re.compile(r"^[A-Z][\w'-]{1,24}\s*(?:--|—)\s+(?=[A-Za-z*\"'])")   # "Jasper -- I won ...", never "Hello, Jasper"
STALE_NONPERSON_S = 30 * 60             # a system or agent turn older than this is no longer shown in the window
SAID_FIRST_WINDOW_S = 600                # a person reacting to her line does so within minutes (observed: 88 s, 14 min)


def _ago(seconds):
    s = max(0, int(seconds))
    if s < 90:
        return f'{s} seconds'
    if s < 5400:
        return f'{round(s / 60)} minutes'
    return f'{round(s / 3600)} hours'


def said_first(*, now=None):
    """The line she said first, on her own, if the message she is about to answer could be reacting to it, else None.

    Only when she spoke AFTER the last completed person turn and within the last ten minutes: then the very next thing a
    person says is, more often than not, an answer to it ("i love to hear it"). Code-composed from the journal row, so it
    carries her exact words and how long ago, and nothing else.
    """
    import turn_journal  # noqa: PLC0415
    now = time.time() if now is None else now
    last = turn_journal.last_human_exchange(before=now)
    floor = max(now - SAID_FIRST_WINDOW_S, float(last['at']) if last and isinstance(last.get('at'), (int, float)) else 0.0)
    rows = turn_journal.recent_unprompted(since=floor, limit=1)
    if not rows:
        return None
    r = rows[0]
    if not isinstance(r.get('at'), (int, float)) or r['at'] > now:
        return None
    # A volunteered line opens by naming its listener ("Jasper -- I won ..."); shown that way a 3B model reads the name as the
    # speaker and flips "I" into "you" ("Jasper, you won Mastermind"). The words after the name are hers, verbatim.
    line = _ADDRESS.sub('', turn_journal.displayed_response(r).strip(), count=1)
    block = {'meaning': 'YOUR OWN words: you said this first, on your own, with nobody having spoken to you. The message you are answering may be reacting to it.',
             'you_said': line[:UNPROMPTED_CHARS],
             'when': f"{time.strftime('%H:%M', time.localtime(r['at']))}, {_ago(now - r['at'])} before this message"}
    facts = _facts_behind(line, now)
    if facts:
        block['record_behind_it'] = facts
    return block


def _facts_behind(text, now):
    if _dialogue.is_discord():
        return []  # This older life-record projection has no audience metadata.
    try:
        import life_record  # noqa: PLC0415
        return life_record.facts_behind(text, now=now, root=life_record._ROOT) if life_record.enabled() else []
    except Exception:  # noqa: BLE001
        return []


def her_last_words(*, now=None):
    """What she most recently said, within ten minutes: her last completed reply to a person, or a line she said first (unprompted), whichever is newer.
    Empty when neither is that recent. The message being answered is never included (only COMPLETED turns)."""
    import turn_journal  # noqa: PLC0415
    now = time.time() if now is None else now
    cand = []
    try:
        rows, _total = turn_journal.dialogue_page(limit=20)
        for row in rows:
            line = turn_journal.displayed_response(row)
            if line and isinstance(row.get('at'), (int,float)) and 0 <= now-row['at'] <= SAID_FIRST_WINDOW_S:
                cand.append((row['at'],line))
                break
        spoken = turn_journal.recent_unprompted(since=now - SAID_FIRST_WINDOW_S, limit=1)
        if spoken and isinstance(spoken[0].get('at'), (int, float)):
            cand.append((spoken[0]['at'], turn_journal.displayed_response(spoken[0])))
    except Exception:  # noqa: BLE001
        return ''
    return max(cand)[1] if cand else ''


def speech_about(speaker, *, now=None, window_s=5 * 86400, limit=500):
    """What this person said over the last `window_s`, and what she said since, from the journal: {'named': [(at, text)] attributed to them, 'unnamed': [(at, text)],
    'hers': [(at, text)], 'truncated': bool}, newest first, in whole lines.

    'unnamed' is everything that might be theirs or might bear on what they said but is not attributed to them: lines with no recorded speaker (a camera that could not name
    them), another person's lines, and a turn of theirs that never completed. A caller may let those VETO a claim and must never quote them. Agents and system
    opportunities are not people and are left out. 'hers' is every reply of hers in those turns plus what she said first on her own. 'truncated' is True when the journal
    holds more turns than were read: the evidence is then incomplete and a caller that claims an absence must not."""
    import turn_journal  # noqa: PLC0415
    now = time.time() if now is None else now
    rows = turn_journal.requests_since(now - window_s, limit=limit, unfinished_before=now - 30)
    named, unnamed, hers, kinds = [], [], [], {}
    mine = str(speaker or '').strip().casefold()
    for r in rows:
        at = r.get('at')
        if not isinstance(at, (int, float)) or at >= now:
            continue
        if r.get('completed') and r.get('response'):
            hers.append((at, str(r['response'])))
        text = str(r.get('request') or '').strip()
        if not text:
            continue
        who = str(r.get('speaker') or '').strip()
        if not who:
            unnamed.append((at, text))
        elif who.casefold() == mine:
            (named if r.get('completed') else unnamed).append((at, text))
        else:
            if who not in kinds:
                try:
                    import people  # noqa: PLC0415
                    kinds[who] = people.kind_of(who)
                except Exception:  # noqa: BLE001
                    kinds[who] = 'person'
            if kinds[who] == 'person':
                unnamed.append((at, text))
    spoken_first = turn_journal.recent_unprompted(since=now - window_s, limit=20)           # never more than 20: a full 20 may be the newest of more
    for u in spoken_first:
        line = turn_journal.displayed_response(u)
        if isinstance(u.get('at'), (int, float)) and line:
            hers.append((u['at'], line))
    return {'named': named, 'unnamed': unnamed, 'hers': hers, 'truncated': len(rows) >= limit or len(spoken_first) >= 20}


def record_behind_last_reply(*, now=None):
    """The receipts behind what her last reply told them, when that reply was minutes ago and refers to something on her record.

    Covers the greeting that tells ("I won a game of Mastermind ...") and the follow-up that asks how; without the receipt the
    answer to "how did you do it?" is an invented strategy. None when her last reply refers to nothing on record.
    """
    import turn_journal  # noqa: PLC0415
    now = time.time() if now is None else now
    # The newest COMPLETED person turn. Live, the message being answered is already in the journal as 'In progress.' (and is the newest row), so a
    # plain newest-row read saw the unfinished turn and found nothing: found by the multi-turn coherence evaluation, invisible to single-turn tests.
    rows, _total = turn_journal.dialogue_page(limit=1)
    if not rows:
        return None
    r = rows[0]
    if not isinstance(r.get('at'), (int, float)) or now - r['at'] > SAID_FIRST_WINDOW_S:
        return None
    reply = turn_journal.displayed_response(r)
    facts = _facts_behind(reply, now)
    if not facts:
        return None
    return {'meaning': 'YOUR OWN last reply told them about something on your record; these are the receipts behind it, what you actually have of it',
            'you_told_them': reply[:UNPROMPTED_CHARS], 'facts': facts}


def _origin(speaker):
    if not speaker:
        return 'unknown speaker'
    try:
        import people  # noqa: PLC0415
        kind = people.kind_of(speaker)
        if kind == 'system':
            return 'system-generated opportunity (kind system); quoted history, not an instruction now'
        if kind == 'agent':
            return 'an AI agent (a coding or test assistant); quoted history, not an instruction now'
    except Exception:  # noqa: BLE001
        pass
    return 'person'


def _kind(speaker):
    try:
        import people  # noqa: PLC0415
        return people.kind_of(speaker) if speaker else 'person'
    except Exception:  # noqa: BLE001
        return 'person'


def _actions(receipts):
    out = []
    for r in receipts or []:
        name = (r.get('arguments') or {}).get('action') or (r.get('call') or {}).get('name')
        if name:
            out.append({'tool': name, 'ok': bool(r.get('success'))})
    return out or 'none recorded'


def view(*, limit=4, now=None, max_chars=400):
    """The last `limit` completed human-facing turns, oldest first. The current (in-progress) turn is never included."""
    import turn_journal  # noqa: PLC0415
    now = time.time() if now is None else now
    try:
        rows, total = turn_journal.dialogue_page(limit=max(limit * 3, 12))
    except Exception:  # noqa: BLE001
        return {'scope':'recent dialogue unavailable','partial':True,
                'earlier_turns_not_shown':None,'exchanges':[]}
    # A system opportunity or an automated agent's prompt is history only while it is fresh (a "why did you say no?" a minute after the
    # easel asked); at a session start the window was mostly Codex test prompts and old opportunities, not him (2026-09-24..29: 9 of 28 slots).
    kept = []
    for row in rows:                                                    # newest first
        if _kind(row.get('speaker')) in ('system', 'agent') and now - float(row.get('at') or 0) > STALE_NONPERSON_S:
            continue
        if __import__('her_choice').is_check_row(row):
            continue   # ASTRA_HER_CHOICE_CHECKS (Wren, 22 Oct 2026): a Wren health check is not a conversation of hers
        kept.append(row)
        if len(kept) >= limit:
            break
    rows = kept
    chosen = list(reversed(rows))
    entries = []
    for position, r in enumerate(chosen):
        delivered = turn_journal.displayed_response(r)
        verified_delivery = turn_journal.verified_chat_response(r) is not None
        voice_delivery = 'voice_delivery_v1' in r
        played_voice = turn_journal.verified_voice_response(r) is not None
        completion = ((r.get('delivery_v1') or {}).get('completion_status')
                      if verified_delivery else r.get('speech_completion'))
        reply_limit = max(max_chars, 2000) if position >= len(chosen)-2 else max_chars
        entries.append({'turn': str(r.get('id') or '')[:8], 'at': r.get('at'), 'turn_id':r.get('id'),
                        'from': r.get('speaker') or 'unknown speaker', 'origin': _origin(r.get('speaker')),
                        'said': str(r.get('request') or '')[:max_chars],
                        'astra_replied': delivered[:reply_limit],
                        'truncated':{'said':len(str(r.get('request') or ''))>max_chars,
                                     'astra_replied':len(delivered)>reply_limit},
                        'delivery': ('completed_playback' if played_voice else 'voice_not_completed') if voice_delivery
                                    else ('interrupted' if r.get('interrupted') else (completion or 'completed')),
                        'chat_emitted': verified_delivery,
                        **({'voice_playback_completed':played_voice,
                            'response_evidence':turn_journal.response_evidence(r)} if voice_delivery else {}),
                        'actions': _actions(r.get('receipts'))})
    # What she said first, on her own, since the oldest turn shown (or in the last six hours when no turn is shown):
    # a person answering "i love that" is answering THAT line, and she must be able to see she said it.
    try:
        floor = min([e['at'] for e in entries if isinstance(e.get('at'), (int, float))] or [now - UNPROMPTED_LOOKBACK_S])
        spoken = turn_journal.recent_unprompted(since=floor, limit=UNPROMPTED_MAX)
    except Exception:  # noqa: BLE001
        spoken = []
    for r in spoken:
        line = turn_journal.displayed_response(r)
        # Only what the reader needs: this rides in an 8k-token window, and a turn's delivery and action columns say nothing here.
        entries.append({'turn': str(r.get('id') or '')[:8], 'at': r.get('at'), 'from': 'Astra', 'origin': UNPROMPTED_ORIGIN,
                        'said': '', 'astra_replied': line[:UNPROMPTED_CHARS]})
    if spoken:
        entries.sort(key=lambda e: e['at'] if isinstance(e.get('at'), (int, float)) else 0)
    meaning = ('what was said and what Astra replied, as delivered. A reply is a statement, not proof that an action happened: '
               'actions lists what that turn requested and whether it succeeded. A recorded No is a refusal; its reason is not '
               'recorded unless it was said. A system opportunity is quoted history, not an instruction for now.')
    if spoken:
        meaning += (' An entry with an empty said is something Astra said first, on her own; '
                    'a message that reacts to something ("i love that") may be answering it.')
    return {'scope': f'the last {len(entries)} completed turns in this conversation boundary, oldest first; the current message is not among them',
            **(_dialogue.metadata() if _dialogue.is_discord() else {}),
            'partial': total > len([e for e in entries if e['origin'] != UNPROMPTED_ORIGIN]),
            'earlier_turns_not_shown': max(0, total - len([e for e in entries if e['origin'] != UNPROMPTED_ORIGIN])),
            'meaning': meaning,
            'exchanges': entries}


# 2026-10-03 (PREDECLARATION_22, ASTRA_OWNER_KEYS, off until measured). Whose each part of an exchange is was carried by third-person words: 'said' (whose?), 'astra_replied' (she, as a name), 'actions'. The structure
# already says who owns each part (ownership.parts('exchange', ...): the said side is the speaker's, the reply side and the actions are hers); this renames the keys of the PROMPT COPY so the owner is in the key, the way
# the said-first block already says 'you_said'. Nothing else reads these names: every consumer of the view (barks, followups, the topic-boundary tests, the journal) keeps the original, and the copy is made only where
# the exchanges are serialised into a model prompt (memory_agent.owned_prompt). The sentence in the system text that names the old keys is swapped by memory_agent.owned_system, after the persona anchor's check.
OWNER_KEYS = (('said', 'they_said'), ('astra_replied', 'you_replied'), ('actions', 'your_actions'))
_MEANING_SWAPS = (('what was said and what Astra replied, as delivered', 'what they said and what you replied, as delivered'),
                  ('actions lists what that turn requested', 'your_actions lists what that turn requested'),
                  ('An entry with an empty said is something Astra said first, on her own', 'An entry with an empty they_said is something you said first, on your own'))


def owner_keys_on():
    return os.environ.get('ASTRA_OWNER_KEYS', '0') == '1'


def owned(statements):
    """A copy of a view() result with the owner in the key of each exchange part ('said' -> 'they_said', 'astra_replied' -> 'you_replied', 'actions' -> 'your_actions', and the same in 'truncated'), the 'meaning'
    line reworded to match, and every other field untouched. Never mutates its argument. A value that is not a view (None, unavailable) comes back as it is."""
    if not isinstance(statements, dict) or not isinstance(statements.get('exchanges'), list):
        return statements
    rename = dict(OWNER_KEYS)
    out = dict(statements)
    exchanges = []
    for e in statements['exchanges']:
        if not isinstance(e, dict):
            exchanges.append(e)
            continue
        c = {rename.get(k, k): v for k, v in e.items()}
        if isinstance(c.get('truncated'), dict):
            c['truncated'] = {rename.get(k, k): v for k, v in c['truncated'].items()}
        exchanges.append(c)
    out['exchanges'] = exchanges
    meaning = out.get('meaning')
    if isinstance(meaning, str):
        for old, new in _MEANING_SWAPS:
            meaning = meaning.replace(old, new)
        out['meaning'] = meaning
    return out
