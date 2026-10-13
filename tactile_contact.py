"""Bounded digital contact events and their gesture meaning; no I/O or physiology."""
import math

RECENT_SECONDS = 180.0
HEAD_KINDS = frozenset({'head_pat','headpat','pat','touch_head','head','touch'})
NONHUMAN = frozenset({'world','self','controller','automatic'})
AFFECT_AXES = ('valence','arousal','curiosity')


def _text(value, limit, default=''):
    return ' '.join(str(value).split())[:limit] if value is not None else default


def _number(value, default=None):
    if isinstance(value, bool):
        return default
    try:
        value = float(value)
        return value if math.isfinite(value) else default
    except (TypeError, ValueError, OverflowError):
        return default


def normalize_affect_feedback(value):
    """Bound server-recorded mood observations; no inference from a request."""
    if not isinstance(value,dict) or value.get('source') != 'server_affect':
        return None
    status=value.get('status')
    if status not in ('applied','failed','unavailable'):
        return None
    result={'source':'server_affect','status':status}
    for group in ('requested_nudge','before','after'):
        values=value.get(group)
        if not isinstance(values,dict):
            continue
        bounded={key:round(values[key],4) for key in AFFECT_AXES
                 if isinstance(values.get(key),(int,float)) and not isinstance(values[key],bool)
                 and math.isfinite(values[key]) and -1 <= values[key] <= 1}
        if bounded:
            result[group]=bounded
    before,after=result.get('before',{}),result.get('after',{})
    changes={key:round(after[key]-before[key],4) for key in AFFECT_AXES if key in before and key in after}
    if changes:
        result['observed_change']=changes
        result['attribution']='State change observed around this contact; settling and concurrent inputs may contribute.'
    return result


def normalize(kind, *, zone='', intensity=.7, valence=None, reward=None,
              by=None, source='vessel_interact', quality=None, affect_feedback=None):
    """A head-pat convention conveys affection; hostile/neutral contact does not.

    Intensity is the existing signal strength, not a new force measurement.
    Valence and explicit hard quality preserve adverse contact semantics.
    Missing identity is unidentified; a display label is not authentication.
    """
    kind = _text(kind,40,'touch').lower() or 'touch'
    zone = _text(zone,40)
    actor = _text(by,40,'unidentified') or 'unidentified'
    strength = max(0.,min(1.,_number(intensity,.7)))
    value = _number(valence)
    value = max(-1.,min(1.,value)) if value is not None else None
    quality = _text(quality,20).lower()
    explicit_pat = kind in {'head_pat','headpat','pat'}
    if not zone and explicit_pat:
        zone = 'head'
    is_head = zone.casefold() == 'head' and kind in HEAD_KINDS
    hard = quality in {'hard','firm','rough','unwelcome'} or kind in {'touch_hard','head_shove'}
    if hard:
        value = -abs(value) if value is not None else -.6 if zone.casefold() == 'head' else -.4
    affectionate = (is_head and strength > 0 and not hard and value != 0
                    and (value is None or value > 0) and actor.casefold() not in NONHUMAN)
    if affectionate:
        kind,quality = 'head_pat','gentle'
        value = .75 if value is None else value
        reward = strength * value if reward is None else _number(reward,0.)
        meaning,meaning_source = 'positive_affection','head_pat gesture convention'
    else:
        # A claimed head_pat with adverse input must not reach its positive
        # affect branch or settle an affection request by its label alone.
        if is_head and explicit_pat and (hard or value is not None and value <= 0):
            kind = 'touch_head'
        quality = 'hard' if hard else 'unwelcome' if value is not None and value < 0 else 'unknown'
        reward = _number(reward,0.)
        meaning,meaning_source = None,None
    reward = max(0.,min(1.,reward))
    if strength <= 0 or hard or value is not None and value <= 0:
        reward = 0.
    result={'kind':kind,'zone':zone,'intensity':round(strength,3),'valence':value,
            'reward':round(reward,3),'by':actor,'source':_text(source,80,'unknown') or 'unknown',
            'quality':quality,'meaning':meaning,'meaning_source':meaning_source}
    feedback=normalize_affect_feedback(affect_feedback)
    if feedback is not None:
        result['affect_feedback']=feedback
    return result


def project(contact, now, *, ttl=RECENT_SECONDS):
    """Project recorded fields; never infer a new intent for historical contacts."""
    if not isinstance(contact,dict):
        return None
    stamp,clock = _number(contact.get('at')),_number(now)
    if stamp is None or clock is None or not 0 <= clock-stamp <= ttl:
        return None
    result = {key:_text(contact[key],80) for key in
              ('event_id','kind','zone','by','source','quality') if isinstance(contact.get(key),str)}
    result.update(at=stamp,age_s=round(clock-stamp,2),evidence='recorded digital contact event')
    result.setdefault('by','unidentified')
    result.setdefault('source','unknown (legacy contact)')
    for key in ('intensity','valence','reward'):
        value=_number(contact.get(key))
        if value is not None:
            result[key]=round(value,3)
    if (contact.get('meaning') == 'positive_affection' and contact.get('meaning_source') == 'head_pat gesture convention'
            and contact.get('quality') == 'gentle' and result.get('valence',0)>0
            and result.get('by','').casefold() not in NONHUMAN):
        result.update(meaning='positive_affection',meaning_source='head_pat gesture convention',
                      interpretation='The recorded head pat conveys positive affection. Its valence and reward are meaningful system response signals; a lasting preference or subjective experience is not established by this event alone.')
    if 'reward' in result:
        result['reward_source']='configured contact response signal'
    feedback=normalize_affect_feedback(contact.get('affect_feedback'))
    if feedback is not None:
        result['affect_feedback']=feedback
    return result


def describe(contact, now, *, ttl=RECENT_SECONDS):
    event=project(contact,now,ttl=ttl)
    if not event:
        return ''
    age=event['age_s']
    when='just now' if age < 20 else f'{int(age)} seconds ago' if age < 60 else f'{int(age//60)} minutes ago'
    actor=event['by']
    where=' on my '+event['zone'] if event.get('zone') else ''
    if event.get('meaning') == 'positive_affection':
        who='Someone' if actor.casefold() in {'person','unidentified','human','owner','user'} else actor+' (as recorded)'
        return f'{who} gave me a gentle head pat, {when}; the gesture conveys positive affection.'
    if actor.casefold() in NONHUMAN:
        return f'Contact from {actor}{where}, {when}.'
    if event.get('kind') == 'gaze':
        return f'Someone looked at me, {when}.'
    return f'Someone touched me{where}, {when}.'
