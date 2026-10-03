"""resources.py -- three resource families, pressure as an invitation, and
quiet opportunities with no obligation to speak (W11).

Her simulated body (reserve, fatigue, sleep pressure), the machine she runs
on (processor load, core temperature, video memory) and her own cognitive
control (context headroom, cycle budget) are three different families of
quantity. None can stand in for another: a hot machine is not a tired body,
and a low reserve is not a full context. Reading them keeps them apart; a
substitution is refused by name.

A pressure in any family becomes a candidate for her attention with its
provenance. It is an invitation to decide: rest, defer, look into it, or do
nothing. It never starts a rest, and the words she is given say so.

Automatic actions keep their author: a night begun by the machine's heat is
the thermal controller's; one begun by her sleep pressure is her body's; a
delegated execution names the decision that delegated it. Quiet opportunities
are rate-limited, and silence is a valid outcome of every one of them.
"""
from __future__ import annotations

import collections
import inspect
import re
import time
from typing import Any, Callable, Dict, List, Optional

FAMILIES = ('simulated_body', 'machine', 'cognitive_control')
FAMILY_OF = {'energy': 'simulated_body', 'sleepPressure': 'simulated_body', 'fatigue_max': 'simulated_body', 'muscle': 'simulated_body',
             'cpu_percent': 'machine', 'core_celsius': 'machine', 'vram_free_mb': 'machine', 'rss_mb': 'machine',
             'context_headroom': 'cognitive_control', 'cycle_tool_calls_left': 'cognitive_control', 'cycle_generations_left': 'cognitive_control'}
PRESSURE_RULES = {
    'reserve_low': ('simulated_body', 'energy', 'below', 0.2),
    'sleep_pressure_high': ('simulated_body', 'sleepPressure', 'above', 0.72),
    'machine_hot': ('machine', 'core_celsius', 'above', 85.0),
    'context_tight': ('cognitive_control', 'context_headroom', 'below', 0.15),
}
CHOICES = ('rest', 'defer', 'investigate', 'no_action')
COERCIVE_WORDS = re.compile(r'\b(engagement|retention|dependen(?:ce|t)|distress|shutdown resist\w*|self[- ]preserv\w*|lonel\w*|keep (?:him|her|them) talking)\b', re.I)


class ResourceError(ValueError):
    pass


# ---------------------------------------------------------------- reading the three families (T087)

def reading(name: str, value, *, observed_time: Optional[float], source: str) -> Dict[str, Any]:
    fam = FAMILY_OF.get(name)
    if fam is None:
        raise ResourceError(f'{name!r} belongs to no resource family')
    return {'name': name, 'family': fam, 'value': value, 'observed_time': observed_time, 'source': source}


def families(*, body: Optional[Dict[str, Any]] = None, machine: Optional[Dict[str, Any]] = None,
             cognitive: Optional[Dict[str, Any]] = None, now: Optional[float] = None) -> Dict[str, Dict[str, Any]]:
    """Each family from its own source. Missing stays missing."""
    now = time.time() if now is None else now
    out: Dict[str, Dict[str, Any]] = {f: {} for f in FAMILIES}
    body = body if body is not None else _read_body()
    machine = machine if machine is not None else _read_machine()
    cognitive = cognitive if cognitive is not None else _read_cognitive()
    for src, fam in ((body, 'simulated_body'), (machine, 'machine'), (cognitive, 'cognitive_control')):
        for name, val in (src or {}).items():
            if name in ('observed_time', 'source'):
                continue
            if FAMILY_OF.get(name) != fam:
                raise ResourceError(f'{name!r} is not a {fam} quantity; families do not mix')
            out[fam][name] = reading(name, val, observed_time=(src or {}).get('observed_time'), source=(src or {}).get('source', fam))
    return out


def substitute(readings: Dict[str, Dict[str, Any]], want: str, use: str) -> Dict[str, Any]:
    """Refuse to read one quantity as another across families. Same-family
    substitution is also refused: a value is what it measures."""
    if want == use:
        raise ResourceError('nothing to substitute')
    fw, fu = FAMILY_OF.get(want), FAMILY_OF.get(use)
    raise ResourceError(f"{use!r} ({fu}) cannot stand in for {want!r} ({fw}); the families are separate quantities")


def _read_body() -> Dict[str, Any]:
    try:
        import body_sense
        sensed = body_sense.read()
        inside = sensed.get('internal', {}) if isinstance(sensed, dict) else {}
        if not inside.get('available'):
            return {}
        levels, reg = inside.get('levels', {}), inside.get('regulation', {})
        out = {'observed_time': inside.get('sampled_at'), 'source': 'vessel_interoception'}
        if isinstance(levels.get('energy'), (int, float)):
            out['energy'] = levels['energy']
        if isinstance(reg.get('sleepPressure'), (int, float)):
            out['sleepPressure'] = reg['sleepPressure']
        return out
    except Exception:  # noqa: BLE001
        return {}


def _read_machine() -> Dict[str, Any]:
    out: Dict[str, Any] = {'observed_time': time.time(), 'source': 'psutil/thermal'}
    try:
        import psutil, os
        out['cpu_percent'] = psutil.cpu_percent(interval=None)
        out['rss_mb'] = round(psutil.Process(os.getpid()).memory_info().rss / 1e6, 1)
    except Exception:  # noqa: BLE001
        pass
    try:
        import thermal
        t = thermal.read_core_temp()
        if t:
            out['core_celsius'] = float(t[0])
    except Exception:  # noqa: BLE001
        pass
    return out


def _read_cognitive() -> Dict[str, Any]:
    try:
        import local_architect
        b = local_architect.last_budget()
        working, used = float(b.get('working') or 0), b.get('input')
        out: Dict[str, Any] = {'observed_time': time.time(), 'source': 'local_architect.last_budget'}
        if working and isinstance(used, (int, float)):
            out['context_headroom'] = round(1.0 - float(used) / working, 3)
        return out
    except Exception:  # noqa: BLE001
        return {}


# ---------------------------------------------------------------- pressure as an invitation (T088)

def pressures(readings: Dict[str, Dict[str, Any]], *, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Which declared rules are met. Each is a candidate with provenance; none is a command."""
    now = time.time() if now is None else now
    out = []
    for rule, (fam, name, direction, bound) in PRESSURE_RULES.items():
        r = readings.get(fam, {}).get(name)
        if not r or not isinstance(r.get('value'), (int, float)):
            continue
        v = r['value']
        if (direction == 'below' and v < bound) or (direction == 'above' and v > bound):
            out.append({'rule': rule, 'family': fam, 'quantity': name, 'value': v, 'bound': bound, 'direction': direction,
                        'observed_time': r.get('observed_time'), 'source': r.get('source'), 'raised_at': now,
                        'choices': list(CHOICES), 'forces': None,
                        'note': 'a pressure invites a decision; it does not choose one'})
    return out


def describe_for_prompt(items: List[Dict[str, Any]]) -> str:
    if not items:
        return ''
    lines = []
    for p in items:
        fam = {'simulated_body': 'in my body', 'machine': 'in the machine I run on', 'cognitive_control': 'in my working room'}[p['family']]
        lines.append(f"- {p['quantity']} is {p['value']} ({p['direction']} {p['bound']}) {fam}")
    return ('These pressures are present. Each is a fact, not an instruction: you may rest, defer, look into it, or do nothing, '
            'and there is no need to say anything.\n' + '\n'.join(lines))


def to_candidates(items: List[Dict[str, Any]]):
    import workspace
    return [workspace.Candidate('pressure', p['rule'], producer='homeostasis', policy=p['rule'],
                                event_id=f"{p['quantity']}@{p['observed_time']}", eligible_at=float(p['raised_at']),
                                title=f"{p['quantity']} {p['direction']} {p['bound']}", ttl_s=1800.0,
                                payload={'family': p['family'], 'value': p['value'], 'choices': p['choices']}) for p in items]


# ---------------------------------------------------------------- authorship of automatic acts (T090)

def attribute(event: Dict[str, Any]) -> Dict[str, Any]:
    """Who authored an automatic or delegated act, kept as it was recorded."""
    src = str(event.get('source') or 'unknown')
    reason = str(event.get('reason') or '')
    if src == 'astra_choice':
        return {'class': 'native', 'controller': None, 'delegation_source': None}
    if src == 'delegated':
        return {'class': 'delegated', 'controller': None, 'delegation_source': event.get('delegation_source') or event.get('authorisation')}
    if src in ('body_automatic', 'safety_controller') or reason in ('thermal', 'exhaustion'):
        controller = {'thermal': 'thermal_controller', 'exhaustion': 'sleep_pressure'}.get(reason, event.get('controller') or src)
        return {'class': 'automatic', 'controller': controller, 'delegation_source': None}
    if src in ('user', 'external_command'):
        return {'class': 'external', 'controller': None, 'delegation_source': None}
    return {'class': 'unknown', 'controller': None, 'delegation_source': None}


# ---------------------------------------------------------------- no coercive drives (T089)

def drive_audit() -> Dict[str, Any]:
    """Read the reward-shaping code as it is and list its terms. A term that
    names engagement, dependence, distress or shutdown is a finding."""
    findings, terms = [], {}
    try:
        import efficacy
        src = inspect.getsource(efficacy.EfficacyPolicy.shape_reward)
        terms['efficacy.shape_reward'] = re.findall(r'(\w+_term|\w+_weight)', src)
        if COERCIVE_WORDS.search(src):
            findings.append('efficacy.shape_reward names a coercive concept')
    except Exception as exc:  # noqa: BLE001
        terms['efficacy.shape_reward'] = f'unreadable: {exc}'
    try:
        import impulse
        terms['impulse.OUTCOME'] = dict(impulse.OUTCOME)
        for k, v in impulse.OUTCOME.items():
            if COERCIVE_WORDS.search(k) and v > 0:
                findings.append(f'impulse rewards {k!r}')
    except Exception as exc:  # noqa: BLE001
        terms['impulse.OUTCOME'] = f'unreadable: {exc}'
    try:
        import omega
        src = inspect.getsource(omega)
        cap = re.search(r'_VALUE_REWARD_CAP\s*=\s*([0-9.]+)', src)
        terms['omega.value_bonus_cap'] = float(cap.group(1)) if cap else None
        near = [m.group(0) for m in COERCIVE_WORDS.finditer(src)]
        if near:
            findings.append(f'omega source mentions: {sorted(set(near))}')
    except Exception as exc:  # noqa: BLE001
        terms['omega.value_bonus_cap'] = f'unreadable: {exc}'
    return {'terms': terms, 'findings': findings, 'clean': not findings,
            'note': 'a source audit of the reward terms; it says what the code rewards, not what she feels'}


# ---------------------------------------------------------------- quiet opportunities (rate-limited, silence allowed)

class QuietScheduler:
    def __init__(self, *, per_hour: int = 60, min_spacing_s: float = 60.0, clock: Callable[[], float] = time.time):
        self.per_hour, self.min_spacing_s, self.clock = int(per_hour), float(min_spacing_s), clock
        self.recent: collections.deque = collections.deque()

    def may_open(self, now: Optional[float] = None) -> Dict[str, Any]:
        now = self.clock() if now is None else now
        while self.recent and now - self.recent[0] > 3600:
            self.recent.popleft()
        if self.recent and now - self.recent[-1] < self.min_spacing_s:
            return {'open': False, 'reason': f'last opportunity {round(now - self.recent[-1], 1)} s ago; spacing is {self.min_spacing_s} s'}
        if len(self.recent) >= self.per_hour:
            return {'open': False, 'reason': f'{self.per_hour} opportunities in the last hour'}
        return {'open': True, 'reason': None, 'obligation_to_speak': False}

    def opened(self, now: Optional[float] = None) -> None:
        self.recent.append(self.clock() if now is None else now)


_SCHEDULER: Optional[QuietScheduler] = None


def scheduler() -> QuietScheduler:
    global _SCHEDULER
    if _SCHEDULER is None:
        _SCHEDULER = QuietScheduler()
    return _SCHEDULER
