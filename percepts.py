"""percepts.py -- perceptual estimates with their uncertainty, refined by looking (W08).

Her eyes report in her own terms: degrees off her axis, metres away, whether
a thing is moving. That is what arrives here. The room's coordinates never
do: a field that names a position in the room is a fact about the engine,
not something she saw, and it is dropped at the door with a note.

An estimate keeps its uncertainty. A thing seen at the edge of the field is
"something at that bearing" with the identities that could be there, not a
crisp object; a sharp look narrows it. Range grows less certain with distance
and eccentricity. A later observation refines the earlier estimate and both
are kept, so the single-pass answer can be compared with the refined one and
the difference measured, with its confounds named.

Attention is modelled as a prediction: turning the head by so many degrees
should take these things out of the field and bring those in; what actually
left and entered is compared and scored. A selected target is not a fixation;
fixation needs the thing in view, sharp, and near the axis.
"""
from __future__ import annotations

import collections
import math
import threading
import time
from typing import Any, Dict, List, Optional

# Mirrors static/js/astra_sight.mjs: eccentricity bands in degrees.
FOVEA, PARAFOVEA, PERIPHERY, FIELD = 2.5, 10.0, 60.0, 100.0
EGOCENTRIC_FIELDS = frozenset(('id', 'leftOfMe', 'aboveMe', 'away', 'moving', 'couldLookBack', 'detail'))
ROOM_FIELDS = frozenset(('position', 'x', 'y', 'z', 'world', 'coords', 'pos', 'matrix', 'quaternion'))
FIXATION_DEGREES = 10.0


def detail_from(thing: Dict[str, Any]) -> str:
    d = thing.get('detail')
    if d in ('sharp', 'motion', 'edge'):
        return d
    ecc = math.hypot(float(thing.get('leftOfMe') or 0), float(thing.get('aboveMe') or 0))
    return 'sharp' if ecc <= PARAFOVEA else ('motion' if ecc <= PERIPHERY else 'edge')


def admit_thing(thing: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only what an eye produces. Room coordinates are refused and named (T069)."""
    kept = {k: thing[k] for k in EGOCENTRIC_FIELDS if k in thing}
    refused = sorted(k for k in thing if k in ROOM_FIELDS or (k not in EGOCENTRIC_FIELDS and isinstance(thing[k], (list, tuple))))
    unknown = sorted(k for k in thing if k not in EGOCENTRIC_FIELDS and k not in refused)
    return {'thing': kept, 'refused_room_fields': refused, 'ignored_fields': unknown}


def estimate(thing: Dict[str, Any], *, observed_time: float, source: str = 'vessel_sight') -> Dict[str, Any]:
    """One estimate from one look. Identity and range carry their uncertainty."""
    t = admit_thing(thing)['thing']
    detail = detail_from(t)
    ecc = math.hypot(float(t.get('leftOfMe') or 0), float(t.get('aboveMe') or 0))
    away = t.get('away') if isinstance(t.get('away'), (int, float)) else None
    if detail == 'sharp':
        identity = {'hypotheses': [str(t.get('id'))], 'status': 'identified'}
        range_err = (0.05 + 0.05 * away) if away is not None else None
    elif detail == 'motion':
        identity = {'hypotheses': [str(t.get('id'))], 'status': 'likely; seen in the periphery, not looked at'}
        range_err = (0.2 + 0.25 * away) if away is not None else None
    else:
        identity = {'hypotheses': [str(t.get('id'))], 'status': 'uncertain: a shape at the edge of my field'}
        range_err = None
    return {'id_reported': str(t.get('id')), 'identity': identity, 'detail': detail,
            'bearing_deg': {'left': float(t.get('leftOfMe') or 0), 'up': float(t.get('aboveMe') or 0), 'eccentricity': round(ecc, 1)},
            'range_m': {'value': away, 'error_m': round(range_err, 2) if range_err is not None else None,
                        'status': 'measured' if away is not None and range_err is not None else ('unmeasured at the edge' if away is not None else 'unknown')},
            'moving': bool(t.get('moving')), 'observed_time': observed_time, 'source': source, 'source_category': 'simulation',
            'observations': 1}


def refine(prior: Optional[Dict[str, Any]], new: Dict[str, Any]) -> Dict[str, Any]:
    """A later look narrows an earlier estimate; the prior is kept beside it (T071).
    Identity: hypotheses are the union until a sharp look picks one. Range: the
    smaller error wins, the other is kept as prior."""
    if prior is None:
        return dict(new, prior=None)
    try:
        import research
        if research.sham('percept_refinement'):
            # W13 sham: the path runs and the prior is carried, but nothing narrows.
            return dict(new, observations=prior.get('observations', 1) + 1, sham=True,
                        prior={k: prior[k] for k in ('identity', 'range_m', 'detail', 'observed_time', 'observations')})
        if research.ablated('percept_refinement'):
            return dict(new, prior=None, ablated=True)
    except ImportError:
        pass
    hyps = list(dict.fromkeys(prior['identity']['hypotheses'] + new['identity']['hypotheses']))
    if new['detail'] == 'sharp':
        identity = {'hypotheses': [new['id_reported']], 'status': 'identified'}
        if hyps != [new['id_reported']]:
            identity['resolved_from'] = hyps          # only when something was open
    elif prior['identity']['status'] == 'identified' and prior['id_reported'] == new['id_reported']:
        identity = {'hypotheses': [prior['id_reported']], 'status': 'identified earlier; now in the periphery'}
    else:
        identity = {'hypotheses': hyps, 'status': 'uncertain: more than one thing could be at that bearing' if len(hyps) > 1 else new['identity']['status']}
    pr, nr = prior['range_m'], new['range_m']
    if nr['error_m'] is not None and (pr['error_m'] is None or nr['error_m'] <= pr['error_m']):
        rng = dict(nr, refined_from=pr)
    elif pr['error_m'] is not None:
        rng = dict(pr, status=pr['status'] + '; latest look did not improve it', latest=nr)
    else:
        rng = nr
    out = dict(new, identity=identity, range_m=rng, observations=prior.get('observations', 1) + 1,
               prior={k: prior[k] for k in ('identity', 'range_m', 'detail', 'observed_time', 'observations')})
    return out


def merge_by_bearing(estimates: List[Dict[str, Any]], *, within_deg: float = 15.0) -> List[Dict[str, Any]]:
    """Two uncertain shapes near one bearing are one open question with two
    hypotheses, not two facts (T070)."""
    out: List[Dict[str, Any]] = []
    for e in estimates:
        if e['detail'] != 'edge':
            out.append(e)
            continue
        near = next((o for o in out if o['detail'] == 'edge' and abs(o['bearing_deg']['left'] - e['bearing_deg']['left']) <= within_deg), None)
        if near is None:
            out.append(e)
        else:
            near['identity'] = {'hypotheses': list(dict.fromkeys(near['identity']['hypotheses'] + e['identity']['hypotheses'])),
                                'status': 'uncertain: more than one thing could be at that bearing'}
    return out


def decision(est: Dict[str, Any]) -> Dict[str, Any]:
    """What an estimate licenses. Downstream of refinement, so a better look
    changes it (T071)."""
    if est['identity']['status'] != 'identified' or len(est['identity']['hypotheses']) > 1:
        return {'suggest': 'look_first', 'why': 'identity is not settled'}
    r = est['range_m']
    if r['error_m'] is None:
        return {'suggest': 'look_first', 'why': 'range is unmeasured'}
    if r['value'] is not None and r['value'] - r['error_m'] <= 0.8 <= r['value'] + r['error_m']:
        return {'suggest': 'look_first', 'why': f"reach is ambiguous within ±{r['error_m']} m"}
    return {'suggest': 'approach' if r['value'] > 0.8 else 'within_reach', 'why': 'identity and range are settled'}


def single_pass_vs_refined(looks: List[Dict[str, Any]], *, times: List[float]) -> Dict[str, Any]:
    """The same task answered from the first look alone and from all looks.
    The difference is reported with its confounds (T072)."""
    if not looks:
        return {'single_pass': None, 'refined': None, 'differences': [], 'confounds': {}}
    first = estimate(looks[0], observed_time=times[0])
    est = None
    for look, at in zip(looks, times):
        est = refine(est, estimate(look, observed_time=at))
    diffs = []
    if first['identity'] != est['identity']:
        diffs.append({'field': 'identity', 'single_pass': first['identity'], 'refined': est['identity']})
    if first['range_m'].get('error_m') != est['range_m'].get('error_m'):
        diffs.append({'field': 'range_error_m', 'single_pass': first['range_m'].get('error_m'), 'refined': est['range_m'].get('error_m')})
    d1, d2 = decision(first), decision(est)
    if d1 != d2:
        diffs.append({'field': 'decision', 'single_pass': d1, 'refined': d2})
    return {'single_pass': first, 'refined': est, 'differences': diffs,
            'confounds': {'observations': len(looks), 'span_s': round(times[-1] - times[0], 3),
                          'moved_between_looks': any(l.get('moving') for l in looks[1:]),
                          'bearing_change_deg': round(abs(float(looks[-1].get('leftOfMe') or 0) - float(looks[0].get('leftOfMe') or 0)), 1),
                          'note': 'more looks also means more time; the refinement is not separable from the passage of time here'}}


# ---------------------------------------------------------------- attention as prediction (T073, T074)

def predict_view_after_turn(things: List[Dict[str, Any]], *, turn_left_deg: float) -> Dict[str, Any]:
    """If I turn by this much, these should leave my field and these stay.
    Things I cannot see now cannot be predicted to enter: they are unknown."""
    leave, stay = [], []
    for t in things:
        new_ecc = abs(float(t.get('leftOfMe') or 0) - turn_left_deg)
        (leave if new_ecc > FIELD else stay).append(str(t.get('id')))
    return {'turn_left_deg': turn_left_deg, 'expected_to_leave': leave, 'expected_to_stay': stay,
            'expected_to_enter': 'unknown: what is outside my field is not known to me'}


def score_prediction(prediction: Dict[str, Any], change: Dict[str, Any]) -> Dict[str, Any]:
    """Compare with what the eyes reported (entered/left). Hits and misses, no smoothing."""
    left = set(str(x) for x in (change.get('left') or []))
    exp = set(prediction['expected_to_leave'])
    return {'predicted_left': sorted(exp), 'actually_left': sorted(left),
            'hits': sorted(exp & left), 'missed': sorted(exp - left), 'unexpected': sorted(left - exp),
            'entered_unpredicted': sorted(str(x) for x in (change.get('entered') or [])),
            'score': (len(exp & left) / len(exp | left)) if (exp | left) else None}


def fixation(sees: Dict[str, Any]) -> Dict[str, Any]:
    """Selected target ≠ fixation. Fixation is the target in view, sharp, within
    FIXATION_DEGREES of the axis, measured from the same report (T074)."""
    on = sees.get('on')
    things = {str(t.get('id')): t for t in (sees.get('things') or []) if isinstance(t, dict)}
    if not on:
        return {'selected': None, 'fixated': False, 'reason': 'no target selected'}
    t = things.get(str(on))
    if t is None:
        return {'selected': on, 'fixated': False, 'reason': 'selected target is not in view'}
    ecc = math.hypot(float(t.get('leftOfMe') or 0), float(t.get('aboveMe') or 0))
    if detail_from(t) != 'sharp' or ecc > FIXATION_DEGREES:
        return {'selected': on, 'fixated': False, 'eccentricity_deg': round(ecc, 1), 'reason': 'in view but not on the axis'}
    return {'selected': on, 'fixated': True, 'eccentricity_deg': round(ecc, 1), 'reason': 'in view, sharp, within fixation angle'}


# ---------------------------------------------------------------- live store (fed by note_sees)

class PerceptStore:
    def __init__(self, keep: int = 32):
        self._lock = threading.Lock()
        self.estimates: Dict[str, Dict[str, Any]] = {}
        self.refused: collections.deque = collections.deque(maxlen=keep)
        self.predictions: collections.deque = collections.deque(maxlen=keep)
        self.last_sees: Optional[Dict[str, Any]] = None
        self.last_fixation: Dict[str, Any] = {}

    def observe(self, sees: Optional[Dict[str, Any]], change: Optional[Dict[str, Any]] = None, *, now: Optional[float] = None) -> Dict[str, Any]:
        now = time.time() if now is None else now
        if not isinstance(sees, dict):
            return {'estimates': 0}
        try:
            import commissioning
            if not commissioning.allowed('retained_recording'):
                return {'estimates': 0, 'skipped': 'retained_recording is off'}      # W14: nothing kept
            if not commissioning.allowed('sensing_sight'):
                return {'estimates': 0, 'skipped': 'sensing_sight is off'}           # the privacy switch
        except ImportError:
            pass
        try:
            import research
            if research.branch_sight_ablated():
                return {'estimates': 0, 'skipped': 'sight_admission ablated on this research branch'}
        except ImportError:
            pass
        with self._lock:
            seen_ids = set()
            for raw in (sees.get('things') or []):
                if not isinstance(raw, dict) or raw.get('id') is None:
                    continue
                gate = admit_thing(raw)
                if gate['refused_room_fields']:
                    self.refused.append({'id': raw.get('id'), 'fields': gate['refused_room_fields'], 'at': now,
                                         'note': 'room coordinates are engine facts, not observations; dropped'})
                new = estimate(gate['thing'], observed_time=now)
                self.estimates[new['id_reported']] = refine(self.estimates.get(new['id_reported']), new)
                seen_ids.add(new['id_reported'])
            for pid, est in self.estimates.items():
                if pid not in seen_ids and est.get('status') != 'out_of_view':
                    est['status'] = 'out_of_view'
                    est['last_seen'] = est['observed_time']
            for pid in seen_ids:
                self.estimates[pid].pop('status', None)
            if change and self.predictions:
                last = self.predictions[-1]
                if last.get('scored') is None:
                    last['scored'] = score_prediction(last['prediction'], change)
                    if __import__('os').environ.get('ASTRA_SIGHT_PREDICT', '0') == '1':   # selfmap_r26: the score into the log
                        try:
                            import self_map as _smp  # noqa: PLC0415
                            _smp.sight_score(last['scored'])
                        except Exception as _sme:  # noqa: BLE001
                            import sm_debug  # noqa: PLC0415
                            sm_debug.exc('sight pred', 'percepts score', _sme)
                    if __import__('os').environ.get('ASTRA_VIEW_PREDICT', '1') == '1':
                        try:
                            from log import get_logger  # noqa: PLC0415
                            _s = last['scored']
                            get_logger('PERCEPTS').info(
                                f"[PERCEPTS] scored my view prediction: hits={_s['hits']} missed={_s['missed']} "
                                f"unexpected={_s['unexpected']} score={_s['score']}")
                        except Exception:  # noqa: BLE001
                            from silent_log import note as _sn
                            _sn('percepts.observe.score_log', 254, tb=True)
            self.last_sees = sees
            self.last_fixation = fixation(sees)
            return {'estimates': len(seen_ids), 'refused': len(self.refused), 'fixation': self.last_fixation}

    def predict_turn(self, turn_left_deg: float) -> Dict[str, Any]:
        with self._lock:
            things = (self.last_sees or {}).get('things') or []
            p = {'at': time.time(), 'prediction': predict_view_after_turn(things, turn_left_deg=turn_left_deg), 'scored': None}
            self.predictions.append(p)
            if __import__('os').environ.get('ASTRA_SIGHT_PREDICT', '0') == '1':   # selfmap_r26: into the self-map log
                try:
                    import self_map as _smp  # noqa: PLC0415
                    _smp.sight_prediction(p['prediction'], p['at'])
                except Exception as _sme:  # noqa: BLE001
                    import sm_debug  # noqa: PLC0415
                    sm_debug.exc('sight pred', 'percepts prediction', _sme)
            return p

    def report(self) -> Dict[str, Any]:
        with self._lock:
            return {'estimates': {k: {'identity': v['identity'], 'detail': v['detail'], 'range_m': v['range_m'],
                                      'bearing_deg': v['bearing_deg'], 'observations': v['observations'],
                                      'status': v.get('status', 'in_view'), 'decision': decision(v)}
                                  for k, v in self.estimates.items()},
                    'fixation': dict(self.last_fixation), 'refused_room_fields': list(self.refused)[-5:],
                    'predictions': [dict(p) for p in list(self.predictions)[-5:]]}


_STORE: Optional[PerceptStore] = None


def store() -> PerceptStore:
    global _STORE
    if _STORE is None:
        _STORE = PerceptStore()
    return _STORE
