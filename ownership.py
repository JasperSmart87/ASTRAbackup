"""Ownership as structure (2026-10-03, work/boundary-2026-10-03).

Jasper: structure matters more than the words that describe it; the translation layer is where identity lives; an identity says where she is and where the other begins in the lossy language layer. Her records
already carry that line in their own FIELDS (a receipt is a call of hers; an exchange has a speaker; an activity event has an actor; a lately item has a tag), but nothing read it as ownership: the wording of a prompt
or a reply was left to keep the line, and it moved ("you watched" for what she watched). This module derives WHOSE a record, or a part of one, is, from those fields and never from its text, so that a translation (a prompt,
a reply) can be checked against it.

Pure: no model, no network, no store of its own. A name is a person unless people.kind_of says otherwise (the default the rest of the code uses). Every answer names the field it came from.

COVERAGE (said plainly, after an independent review): five record kinds only: 'lately' (a life_record item), 'receipt', 'activity_event', 'turn' (who SAID the request), 'exchange' (a recent_dialogue exchange). NOT covered:
people facts (a fact told BY a person ABOUT her mixes the two), threads, interests (proposed_by), diary, noted. Known soft spots, each marked in the answer where it applies: a 'watch' item is hers by its tag, but nothing in the
Watch record says who started the video ('joint_possible'); a receipt is hers when it carries a call with arguments (an observe_room call is hers while its SUBJECT may be the person: actor, requester and subject are three
owners and this answers the first); a harness note (model_generation, decision_budget ...) is the system's, not a call of hers. Only kind 'turn' is consumed so far (boundary_report.py); the detector in boundary.py does not
consult this module."""
SELF, PERSON, SYSTEM, AGENT, UNKNOWN = 'self', 'person', 'system', 'agent', 'unknown'


def _person_kind(name, kind_of=None):
    if kind_of is None:
        try:
            import people
            kind_of = people.kind_of
        except Exception:  # noqa: BLE001
            return PERSON
    try:
        kind = str(kind_of(name))
    except Exception:  # noqa: BLE001
        return PERSON
    return {'system': SYSTEM, 'agent': AGENT, 'self': SELF}.get(kind, PERSON)


def _speaker(name, field, kind_of=None):
    name = str(name).strip() if name not in (None, '') else ''
    if not name or name == 'unknown speaker':                  # recent_dialogue's own placeholder for a turn that recorded no speaker
        return {'actor': UNKNOWN, 'name': None, 'field': field}
    if name == 'Astra':                                          # her own unprompted lines are exchanges from her
        return {'actor': SELF, 'name': None, 'field': field}
    return {'actor': _person_kind(name, kind_of), 'name': name, 'field': field}


def owner_of(kind, record, kind_of=None):
    """{'actor': self|person|system|agent|unknown, 'name': str|None, 'field': the field that decided, ...} for one record.

    kind: 'lately' (a life_record item), 'activity_event' (an activities events row), 'receipt' (a tool receipt of a turn), 'turn' (a turn-journal row: who SAID the request), 'exchange' (a recent_dialogue
    exchange: who said 'said'). The reply side of a turn or exchange is always hers: use parts()."""
    if not isinstance(record, dict):
        return {'actor': UNKNOWN, 'name': None, 'field': None}
    if kind == 'lately':
        tag = record.get('tag')
        if tag == 'watch':
            return {'actor': SELF, 'name': None, 'field': 'tag', 'joint_possible': True}             # her Watch control; the record does not say who started the video
        if tag in ('painting', 'game', 'heat'):
            return {'actor': SELF, 'name': None, 'field': 'tag'}                                      # her easel, her game table, her vessel's temperature
        return {'actor': UNKNOWN, 'name': None, 'field': 'tag'}
    if kind == 'receipt':
        call = record.get('call')
        if isinstance(call, dict):
            if 'arguments' in call:
                return {'actor': SELF, 'name': None, 'field': 'call'}                                 # a call of hers
            return {'actor': SYSTEM, 'name': None, 'field': 'call'}                                   # a harness note: model_generation, decision_budget, solo_decision, body_decision
        if isinstance(record.get('arguments'), (dict, str)):
            return {'actor': SELF, 'name': None, 'field': 'arguments'}                               # the older receipt shape
        return {'actor': UNKNOWN, 'name': None, 'field': None}
    if kind == 'activity_event':
        actor = str(record.get('actor') or '').strip()
        if not actor:
            return {'actor': UNKNOWN, 'name': None, 'field': 'actor'}
        who = actor.split(': ', 1)[0].strip()                                                         # a free-text actor reads "Astra: restored text from revision 8" or "Codex: ..."
        return {'actor': SELF, 'name': None, 'field': 'actor'} if who == 'Astra' else _speaker(who, 'actor', kind_of)
    if kind == 'turn':
        return _speaker(record.get('speaker'), 'speaker', kind_of)
    if kind == 'exchange':
        return _speaker(record.get('from'), 'from', kind_of)
    return {'actor': UNKNOWN, 'name': None, 'field': None}


def parts(kind, record, kind_of=None):
    """A two-sided record split into [(role, text, owner)]: the request/said side belongs to the speaker, the reply side is hers."""
    if not isinstance(record, dict):
        return []
    if kind == 'turn':
        return [('request', str(record.get('request') or ''), owner_of('turn', record, kind_of)), ('reply', str(record.get('response') or ''), {'actor': SELF, 'name': None, 'field': 'reply'})]
    if kind == 'exchange':
        return [('said', str(record.get('said') or ''), owner_of('exchange', record, kind_of)), ('reply', str(record.get('astra_replied') or ''), {'actor': SELF, 'name': None, 'field': 'reply'})]
    return []
