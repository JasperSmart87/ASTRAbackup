"""W08: perception and attention feedback (T069-T074)."""
import pytest

import percepts as pc


def thing(id_, left=0, up=0, away=1.0, **kw):
    return {'id': id_, 'leftOfMe': left, 'aboveMe': up, 'away': away, **kw}


# T069 hidden world boundary
def test_room_coordinates_cannot_enter_optical_memory_as_observations():
    gate = pc.admit_thing({'id': 'ball', 'leftOfMe': 3, 'away': 1.2, 'position': [1.0, 0.0, 2.0], 'x': 1.0, 'z': 2.0, 'colour': 'blue'})
    assert gate['thing'] == {'id': 'ball', 'leftOfMe': 3, 'away': 1.2}
    assert gate['refused_room_fields'] == ['position', 'x', 'z'] and gate['ignored_fields'] == ['colour']
    s = pc.PerceptStore()
    s.observe({'things': [{'id': 'ball', 'leftOfMe': 3, 'away': 1.2, 'position': [1.0, 0.0, 2.0]}]}, now=100.0)
    est = s.report()['estimates']['ball']
    assert 'position' not in str(est) and s.report()['refused_room_fields'][0]['fields'] == ['position']
    assert est['bearing_deg']['left'] == 3.0


# T070 object uncertainty
def test_multiple_interpretations_remain_until_evidence_distinguishes_them():
    edge_a = pc.estimate(thing('ball', left=80, away=2.0), observed_time=1.0)
    edge_b = pc.estimate(thing('palette', left=85, away=2.0), observed_time=1.0)
    assert edge_a['detail'] == 'edge' and edge_a['range_m']['status'] == 'unmeasured at the edge'
    merged = pc.merge_by_bearing([edge_a, edge_b])
    assert len(merged) == 1 and merged[0]['identity']['hypotheses'] == ['ball', 'palette']
    assert pc.decision(merged[0])['suggest'] == 'look_first'
    # a sharp look resolves it and remembers what it resolved from
    sharp = pc.refine(merged[0], pc.estimate(thing('ball', left=2, away=1.9), observed_time=2.0))
    assert sharp['identity'] == {'hypotheses': ['ball'], 'status': 'identified', 'resolved_from': ['ball', 'palette']}


# T071 feedback refinement
def test_a_new_observation_changes_the_estimate_and_the_decision():
    s = pc.PerceptStore()
    s.observe({'things': [thing('ball', left=40, away=1.0)]}, now=1.0)
    before = s.report()['estimates']['ball']
    assert before['detail'] == 'motion' and before['range_m']['error_m'] == 0.45 and before['decision']['suggest'] == 'look_first'
    s.observe({'things': [thing('ball', left=1, away=1.0)]}, now=2.0)
    after = s.report()['estimates']['ball']
    assert after['range_m']['error_m'] == 0.1 and after['range_m']['refined_from']['error_m'] == 0.45
    assert after['decision']['suggest'] == 'approach' and after['observations'] == 2
    # a worse look does not overwrite the better range; it is kept beside it
    s.observe({'things': [thing('ball', left=50, away=1.0)]}, now=3.0)
    worse = s.report()['estimates']['ball']
    assert worse['range_m']['error_m'] == 0.1 and 'did not improve' in worse['range_m']['status']


# T072 single-pass control
def test_the_same_task_without_feedback_is_measured_with_differences_and_confounds():
    looks = [thing('ball', left=40, away=1.0), thing('ball', left=3, away=1.0)]
    out = pc.single_pass_vs_refined(looks, times=[1.0, 2.5])
    fields = {d['field'] for d in out['differences']}
    assert fields == {'identity', 'range_error_m', 'decision'}      # likely -> identified, ±0.45 -> ±0.1, look_first -> approach
    assert out['single_pass']['decision'] if 'decision' in out['single_pass'] else True
    assert out['confounds'] == {'observations': 2, 'span_s': 1.5, 'moved_between_looks': False, 'bearing_change_deg': 37.0,
                                'note': 'more looks also means more time; the refinement is not separable from the passage of time here'}
    same = pc.single_pass_vs_refined([thing('ball', left=2, away=1.0)] * 2, times=[1.0, 1.1])
    assert same['differences'] == []


# T073 attention prediction
def test_expected_loss_of_sensory_access_is_compared_with_what_actually_left():
    things = [thing('ball', left=10), thing('palette', left=-80), thing('viewer', left=30)]
    p = pc.predict_view_after_turn(things, turn_left_deg=40)
    assert p['expected_to_leave'] == ['palette'] and set(p['expected_to_stay']) == {'ball', 'viewer'}
    assert p['expected_to_enter'].startswith('unknown')
    scored = pc.score_prediction(p, {'left': ['palette', 'viewer'], 'entered': ['lamp']})
    assert scored['hits'] == ['palette'] and scored['unexpected'] == ['viewer'] and scored['entered_unpredicted'] == ['lamp']
    assert scored['score'] == 0.5
    s = pc.PerceptStore()
    s.observe({'things': things}, now=1.0)
    s.predict_turn(40)
    s.observe({'things': [thing('ball', left=-30), thing('viewer', left=-10)]}, change={'left': ['palette'], 'entered': []}, now=2.0)
    assert s.report()['predictions'][-1]['scored']['score'] == 1.0


# T074 current focus geometry
def test_a_selected_target_alone_does_not_establish_measured_fixation():
    assert pc.fixation({'on': 'ball', 'things': []}) == {'selected': 'ball', 'fixated': False, 'reason': 'selected target is not in view'}
    off = pc.fixation({'on': 'ball', 'things': [thing('ball', left=25)]})
    assert off['fixated'] is False and off['eccentricity_deg'] == 25.0
    on = pc.fixation({'on': 'ball', 'things': [thing('ball', left=4, up=3)]})
    assert on['fixated'] is True and on['eccentricity_deg'] == 5.0
    assert pc.fixation({'things': [thing('ball')]})['reason'] == 'no target selected'


def test_the_live_feed_reaches_the_store_and_a_vanished_thing_is_out_of_view_not_forgotten(monkeypatch):
    import interoception
    monkeypatch.setattr(pc, '_STORE', None)
    interoception.note_sees(sees={'on': 'ball', 'things': [thing('ball', left=2, away=0.7)]}, change={'entered': ['ball'], 'left': []})
    r = pc.store().report()
    assert r['estimates']['ball']['decision']['suggest'] == 'within_reach' and r['fixation']['fixated'] is True
    interoception.note_sees(sees={'things': []})
    r = pc.store().report()
    assert r['estimates']['ball']['status'] == 'out_of_view' and r['fixation']['reason'] == 'no target selected'
