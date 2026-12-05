"""A bounded, current sensory account of Astra's simulated body.

No new physiology or feeling is invented here. Existing renderer measurements
and internal simulation estimates are made available to native cognition.
"""
import contextvars
import copy
import math
import os
import time

FRESH_SECONDS = 10.0


# ---- batch 20261013-2310-bodyroom ----
def posture_settled_on():
    """ASTRA_POSTURE_SETTLED (default 1): carry the renderer's settled posture, its since time and any
    transition. 0 = the posture is the per-frame name only, as before."""
    return os.environ.get('ASTRA_POSTURE_SETTLED', '1') != '0'


def words_on():
    """ASTRA_BODY_WORDS (default 1): normalized_reading also says the level in words, and the grounded
    present shows words instead of decimals. 0 = numbers only, as before."""
    return os.environ.get('ASTRA_BODY_WORDS', '1') != '0'


def turn_snapshot_on():
    """ASTRA_BODY_TURN_SNAPSHOT (default 1): one body reading per turn, shared by her prompt and read_body.
    0 = every read is live, as before."""
    return os.environ.get('ASTRA_BODY_TURN_SNAPSHOT', '1') != '0'


# Word bands. A level is said the way a person would; the exact value stays in read_body.
_BANDS = {
    'available energy reserve': ((.05, 'nearly empty'), (.25, 'low'), (.6, 'middling'), (.9, 'good'), (1.01, 'full')),
    'current effort': ((.1, 'at ease'), (.35, 'light effort'), (.65, 'working'), (.9, 'hard work'), (1.01, 'straining')),
    'joint fatigue': ((.2, 'fresh'), (.5, 'a little tired'), (.8, 'tired'), (.95, 'very tired'), (1.01, 'at its limit')),
    'valence': ((-.5, 'low'), (-.15, 'a bit low'), (.15, 'even'), (.5, 'good'), (1.01, 'bright')),
    'arousal': ((-.4, 'very calm'), (.15, 'calm'), (.5, 'alert'), (.8, 'keyed up'), (1.01, 'highly charged')),
    'curiosity': ((.1, 'not curious'), (.3, 'quietly curious'), (.6, 'curious'), (1.01, 'very curious')),
}


def level_words(value, quantity):
    """A level in words for a known quantity, or None when the value or the quantity is unknown."""
    bands = _BANDS.get(quantity)
    if not bands or not _number(value):
        return None
    for top, word in bands:
        if value < top:
            return word
    return bands[-1][1]


def held_words(seconds):
    """How long a posture has been held, said roughly."""
    if not _number(seconds) or seconds < 0:
        return None
    if seconds < 10: return 'just now'
    if seconds < 60: return 'for under a minute'
    if seconds < 120: return 'for about a minute'
    if seconds < 3600: return f'for about {int(round(seconds / 60))} minutes'
    hours = seconds / 3600
    return 'for about an hour' if hours < 1.5 else f'for about {int(round(hours))} hours'


_TURN = contextvars.ContextVar('astra_body_turn', default=None)


def begin_turn():
    """Start one turn's body snapshot (ASTRA_BODY_TURN_SNAPSHOT). Returns a token for end_turn."""
    return _TURN.set({'packet': None, 'taken_at': None, 'world': None, 'world_taken': False})


def end_turn(token):
    _TURN.reset(token)


def turn_read():
    """The turn's one body reading: the first call reads live and keeps it; later calls in the same turn
    get the same reading, marked with its age. Outside a turn, or with the switch off, a live read."""
    turn = _TURN.get()
    if not turn_snapshot_on() or turn is None:
        return read()
    if turn['packet'] is None:
        turn['packet'] = read()
        turn['taken_at'] = time.time()
    packet = copy.deepcopy(turn['packet'])
    packet['turn_snapshot'] = {'shared_by': 'her prompt and read_body in this turn',
                               'age_s': round(time.time() - turn['taken_at'], 2)}
    return packet


def turn_world():
    """The turn's one room view (world_state.room_view), taken once with the body snapshot."""
    turn = _TURN.get()
    import world_state  # noqa: PLC0415
    if not turn_snapshot_on() or turn is None:
        return world_state.room_view()
    if not turn['world_taken']:
        turn['world'] = world_state.room_view()
        turn['world_taken'] = True
    return copy.deepcopy(turn['world'])


def turn_packet():
    """The snapshot already taken this turn, or None (for checks after the reply; never reads)."""
    turn = _TURN.get()
    return copy.deepcopy(turn['packet']) if turn and turn['packet'] is not None else None


def _dict(value):
    return value if isinstance(value,dict) else {}


def _list(value):
    return value if isinstance(value,list) else []


def _number(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def _numbers(value, keys=None):
    if not isinstance(value,dict): return {}
    keys = keys if keys is not None else list(value)[:32]
    return {key:round(value[key],4) for key in keys if _number(value.get(key))}


def _fresh(state, now):
    stamp=state.get('ts')
    age=now-stamp if _number(stamp) else None
    return {'available':bool(state.get('present')) and age is not None and 0 <= age <= FRESH_SECONDS,
            'sampled_at':stamp if _number(stamp) else None,
            'publisher_id':state.get('publisher_id'),
            'age_s':round(age,2) if age is not None else None}


def _change(state, now, keys):
    history=state.get('history')
    if not isinstance(history,list): return {}
    earlier=next((row for row in reversed(history) if isinstance(row,dict) and _number(row.get('ts'))
                  and 0 <= now-row['ts'] <= FRESH_SECONDS and row['ts'] < state['ts']),None)
    if not earlier: return {}
    current={**_dict(state.get('flat')),**_dict(state.get('intero')),**state}
    deltas={key:round(current[key]-earlier[key],4) for key in keys
            if _number(current.get(key)) and _number(earlier.get(key))
            and abs(current[key]-earlier[key]) >= 0.0001}
    return {'over_s':round(state['ts']-earlier['ts'],2),'delta':deltas}


def read():
    import proprioception
    import interoception
    return from_states(proprioception.read(),interoception.read(),time.time())


def learning_view(schema):
    """Measured action estimates. Renderer narration is not evidence."""
    schema=_dict(schema)
    version=schema.get('measurementVersion')
    risk_meaning=('Risk is mean normalized balance-margin deficit; peak_risk is the worst sample, not injury probability.'
                  if _number(version) and version in (2,3,4,5,6) else
                  'Risk comes from older or unrecognized measurement rules. Do not compare it with the current mean balance-margin measure.')
    def rows(items):
        result=[]
        for row in _list(items)[:10]:
            if not isinstance(row,dict) or not isinstance(row.get('id'),str): continue
            if not _number(row.get('times')) or row['times'] <= 0: continue
            error=_dict(row.get('prediction_error'))
            result.append({'action':row['id'][:40],
                **_numbers(row,('effort','risk','times')),
                'prediction_error':_numbers(error,('samples','effort_error_ema','risk_error_ema')),
                **({'starting_posture':row['starting_posture'][:40]}
                   if isinstance(row.get('starting_posture'),str) else {})})
        return result
    last=_dict(schema.get('lastLearning'))
    latest=None
    if isinstance(last.get('id'),str):
        latest={'action':last['id'][:40],
            'starting_posture':str(last.get('starting_posture','unknown'))[:40],
            **_numbers(last,('seconds','coverage','age_s')),
            'updated':last.get('updated') is True,
            'completed':last.get('completed') is True,
            **{key:_numbers(last.get(key),('effort','risk','peak_risk')) for key in ('predicted','observed','error')}}
    return {'measurement_version':schema.get('measurementVersion') if _number(schema.get('measurementVersion')) else None,
            'retired_estimate_count':schema['retiredEstimateCount'] if _number(schema.get('retiredEstimateCount')) else 0,
            'pooled_estimates':rows(schema.get('known')),
            'current_posture_estimates':rows(schema.get('contextual')),
            'last_episode':latest,
            'meaning':'Effort is estimated peak effort during a pose, not current effort. '+risk_meaning+' Retired estimates use older measurement rules and are not current predictions. Errors are measured before updating the estimate. Practice counts alone do not establish accuracy. These observations are not isolated causal effects.'}


def from_states(skeleton, internal, now):
    skeleton=skeleton if isinstance(skeleton,dict) else {}
    internal=internal if isinstance(internal,dict) else {}
    motor=_fresh(skeleton,now)
    inside=_fresh(internal,now)
    if motor['available']:
        posture=_dict(skeleton.get('posture'))
        support=_dict(skeleton.get('support'))
        motor.update(posture={'name':str(posture.get('name','unknown'))[:40],
                              **_numbers(posture,('height','lean','twist','side','hip_height','trunk_upright')),
                              **(_settled(posture, now) if posture_settled_on() else {})},
            load=_numbers(skeleton,('effort','effortRaw','effortUnclamped','tone','comSpeed','reachMiss')),
            fatigue=_numbers(skeleton.get('fatigue')),
            support={**_numbers(support,('left','right','margin','xcomMargin','contactCount')),
                     'stable':support.get('stable') if isinstance(support.get('stable'),bool) else None,
                     'on':support.get('on') if support.get('on') in ('her feet','the floor','unknown') else None},
            joints={str(key)[:40]:_numbers(value,('at','rate','strain'))
                    for key,value in list(_dict(skeleton.get('joints')).items())[:24]},
            prediction=_numbers(skeleton.get('efference'),('agency','predictedness','confidence','unanswered')))
        motor['recent_change']=_change(skeleton,now,('effort','tone','comSpeed','margin'))
        motor['self_contact']=[{key:str(item[key])[:40] for key in ('hand','region') if key in item}
                               for item in _list(skeleton.get('selfTouch'))[:4] if isinstance(item,dict)]
        motor['learning']=learning_view(skeleton.get('schema'))
        if os.environ.get('ASTRA_BODY_STATE_VIEW', '0') == '1' and isinstance(skeleton.get('hands'), dict):   # fix176
            motor['hands']=__import__('move_intent').hands_packet(skeleton.get('hands'), now)
        motor['joint_loads']={'raw_geometry':_numbers(skeleton.get('hold')),
                              'after_estimated_support':_numbers(skeleton.get('holdLoad'))}
        # Rename the historical score: it measures prediction, not action authorship.
        if 'agency' in motor['prediction']:
            motor['prediction']['prediction_accuracy']=motor['prediction'].pop('agency')
    if inside['available']:
        inside.update(levels=_numbers(internal.get('intero')),
                      regulation=_numbers(internal,('sleepPressure','alertness','worn','thermalComfort')))
        inside['recent_change']=_change(internal,now,('energy','muscle','vestibular','sleepPressure'))
        if isinstance(internal.get('thermalFrom'),str):
            inside['thermal_source']=internal['thermalFrom'][:40]
    # A server-recorded input has its own timestamp. It remains evidence of
    # contact even when physiological renderer samples are unavailable.
    import tactile_contact
    inside['recent_contact']=[shown for item in _list(internal.get('contacts'))[-4:]
                             if (shown:=tactile_contact.project(item,now)) is not None]
    return {'skeletal':motor,'internal':inside,
        'scales':{'effort_and_fatigue':'Normalized simulation values: 0 is the lower bound; 1 is the upper bound. Values near 1 are near the maximum, not moderate.',
                  'internal_levels':'energy is simulated reserve; muscle is activation, not joint fatigue; vestibular is motion/tilt, not alertness. Alertness is a separate regulation field.',
                  'deltas':'Change since the stated earlier sample; not a rate or an explanation of cause.'},
        'provenance':{'skeletal':'Renderer geometry and simulated effort/fatigue estimates.',
                      'internal':'Internal body simulation; values are not human medical measurements.',
                      'interpretation':'Measurements do not establish subjective feeling. Prediction accuracy does not identify who chose an action.'}}


def _settled(posture, now):
    """The renderer's settled posture (astra_proprioception settlePosture), when it sent one."""
    out = {}
    if isinstance(posture.get('settled'), str):
        out['settled'] = posture['settled'][:40]
        if _number(posture.get('since')) and posture['since'] <= now + 5:
            out['since'] = posture['since']
            out['held_s'] = round(max(0.0, now - posture['since']), 1)
        out['transition'] = posture['transition'][:40] if isinstance(posture.get('transition'), str) else None
    return out


def compact(packet):
    motor,inside=packet['skeletal'],packet['internal']
    result={'skeletal_available':motor['available'],'internal_available':inside['available']}
    if motor['available']:
        fatigue=motor.get('fatigue',{})
        result.update(posture=motor['posture']['name'],age_s=motor['age_s'],
            effort=motor['load'].get('effort'),balance_stable=motor['support'].get('stable'),
            fatigue_highest=dict(sorted(fatigue.items(),key=lambda item:item[1],reverse=True)[:2]))
        result['fatigue_scale']={joint:normalized_reading(value,'joint fatigue')
                                for joint,value in result['fatigue_highest'].items()}
        result['effort_scale']=normalized_reading(result['effort'],'current effort')
        if motor.get('recent_change',{}).get('delta'):
            result['body_change']=motor['recent_change']
        learned=motor.get('learning',{})
        if learned.get('pooled_estimates') or learned.get('measurement_version'):
            result['body_learning']={'reported_actions':len(learned['pooled_estimates']),
                'current_posture_estimates':len(learned.get('current_posture_estimates',[])),
                'measurement_version':learned.get('measurement_version'),
                'retired_estimates':learned.get('retired_estimate_count',0),
                'detail':'read_body with detail learning gives learned costs and prediction errors.'}
    if inside['available']:
        result['internal_age_s']=inside['age_s']
        result['internal_levels']={key:inside['levels'][key] for key in ('energy','muscle','vestibular') if key in inside['levels']}
        if 'energy' in inside['levels']:
            result['energy_reserve']=normalized_reading(inside['levels']['energy'],'available energy reserve')
    if inside.get('recent_contact'): result['recent_contact']=inside['recent_contact'][-1:]
    return result


def normalized_reading(value, quantity):
    """Explain proximity to simulation bounds, without choosing an action."""
    position=('unknown' if not _number(value) or not 0 <= value <= 1 else
              'near lower bound' if value <= .05 else
              'near upper bound' if value >= .95 else 'between bounds')
    words = level_words(value, quantity) if words_on() else None
    return {'quantity':quantity,'value':value,'scale_position':position,
            **({'words':words} if words else {}),
            'lower_bound':0,'upper_bound':1,
            'bound_band':.05,
            'meaning':('Lower reserve means less energy available, not less energy demand. '
                       'A rise is more simulated reserve available, not expenditure, metabolic activity or stress.'
                       if quantity=='available energy reserve' else
                       'Current effort is separate from accumulated joint fatigue. Only values within the bound band are near a limit.'
                       if quantity=='current effort' else
                       'Upper bound means maximum simulated fatigue, not moderate fatigue.')}


def compare(before, after, requested_at):
    """Observed changes during an action; neither authorship nor causality."""
    if any(before[c].get('publisher_id') != after[c].get('publisher_id') for c in ('skeletal','internal')):
        return {'status':'publisher_changed','changes':{},'readings':[], 'sample_times':{},
                'cause_established':False,'interpretation':'A different vessel supplied the body reading. These samples cannot establish a response by the same body.'}
    result={'status':'awaiting_fresh_feedback' if any(before[c]['available'] for c in ('skeletal','internal')) else 'unavailable_baseline',
            'changes':{},'readings':[],'sample_times':{},'cause_established':False,
            'interpretation':'Changes observed during the command interval. They do not prove that the command caused them.'}
    old_motor,new_motor=before['skeletal'],after['skeletal']
    old_version=_dict(old_motor.get('learning')).get('measurement_version')
    new_version=_dict(new_motor.get('learning')).get('measurement_version')
    if (old_motor['available'] and new_motor['available'] and old_version != new_version
            and (_number(old_version) or _number(new_version))):
        return {**result, 'status':'measurement_changed',
                'measurement_versions':{'before':old_version,'after':new_version},
                'interpretation':'The body measurement rules changed during this interval. Do not compare load, fatigue or internal levels across that change. Read current state separately; a new command needs a new baseline.'}
    for channel in ('skeletal','internal'):
        old,new=before[channel],after[channel]
        if not (old['available'] and new['available'] and _number(requested_at)
                and old['sampled_at'] <= requested_at < new['sampled_at']):
            continue
        changes={}
        for group in ('load','fatigue','levels','regulation'):
            delta={key:round(value-old[group][key],4) for key,value in new.get(group,{}).items()
                   if key in old.get(group,{}) and abs(value-old[group][key]) >= 0.0001}
            if delta: changes[group]=delta
            for key,change in delta.items():
                result['readings'].append({'signal':f'{channel}.{group}.{key}',
                    'before':old[group][key],'after':new[group][key],'change':change})
        if channel == 'skeletal':
            for key,old_value,new_value in (
                ('posture',old['posture']['name'],new['posture']['name']),
                ('balance_stable',old['support']['stable'],new['support']['stable'])):
                if old_value != new_value: changes[key]={'before':old_value,'after':new_value}
        result['changes'][channel]=changes
        result['sample_times'][channel]={'before':old['sampled_at'],'after':new['sampled_at']}
        result.setdefault('intervals',{})[channel]={
            'baseline_before_request_s':round(requested_at-old['sampled_at'],3),
            'sample_after_request_s':round(new['sampled_at']-requested_at,3),
            'sample_span_s':round(new['sampled_at']-old['sampled_at'],3)}
        result['status']='observed'
    return result


def feedback_view(feedback):
    """Explicit before/after values for the model; raw deltas remain in storage."""
    if not feedback or 'readings' not in feedback:
        return feedback
    preferred=('skeletal.load.effort','skeletal.load.tone','skeletal.load.comSpeed',
               'internal.levels.muscle','internal.levels.vestibular','internal.levels.energy')
    rows=feedback['readings']
    selected=[row for signal in preferred for row in rows if row['signal']==signal]
    selected += [row for row in rows if '.fatigue.' in row['signal']][:2]
    states={key:value for key,value in feedback.get('changes',{}).get('skeletal',{}).items()
            if key in ('posture','balance_stable')}
    return {k:v for k,v in feedback.items() if k not in ('changes','readings','interpretation')} | {
        'selected_measurements':selected,'state_changes':states,'causal_status':'unknown',
        'meaning':'Each change equals after minus before. A negative change is a decrease, not a negative body level. Measurements alone do not identify causes.'}


def command_feedback(command, sensations, cancelled=lambda:False):
    """Wait for telemetry once, then retain that command's observation interval."""
    if command.get('body_feedback',{}).get('status') == 'observed':
        return command['body_feedback'],sensations
    before=command.get('body_before')
    if not before:
        return None,sensations
    anchor=command.get('dispatched_at',command['requested_at'])
    if anchor is None:
        return {'status':'awaiting_dispatch','changes':{},'sample_times':{},'cause_established':False,
                'interpretation':'No body dispatch has been recorded. Current body changes are not feedback from this queued command.'},sensations
    feedback=compare(before,sensations,anchor)
    deadline=time.monotonic()+5.0
    while (feedback['status']=='awaiting_fresh_feedback' and not cancelled()
           and 0 <= time.time()-command['requested_at'] <= FRESH_SECONDS
           and time.monotonic() < deadline):
        time.sleep(.1)
        sensations=read()
        feedback=compare(before,sensations,anchor)
    if feedback['status']=='observed':
        command['body_feedback']=feedback
    return feedback,sensations
