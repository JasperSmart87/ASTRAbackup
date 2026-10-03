import copy
import pytest
import recovery_memory as memory


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'PATH', tmp_path/'recovery.sqlite3')


def body(at, energy=.1, posture='lying', version=3, available=True):
    return {'skeletal':{'available':available,'sampled_at':at,
                       'publisher_id':'renderer',
                       'posture':{'name':posture},'fatigue':{'rightShoulder':.5},
                       'learning':{'measurement_version':version}},
            'internal':{'available':available,'sampled_at':at,'publisher_id':'renderer','levels':{'energy':energy}}}


def rest(start=100, until=160):
    return {'asleep':True,'asleep_at':start,'chosen_until':until,'rest_reason':'recover'}


def fatigue_joint(view, joint):
    return next(r for r in view['fatigue_observations'] if joint in r['joints'])


def test_compact_fatigue_table_preserves_every_value_time_and_missing_flag():
    before = body(99, 0, 'standing')
    before['skeletal']['fatigue'] = {'rightShoulder': 1, 'leftShoulder': .8}
    memory.start(rest(), before, now=100)
    after = body(105, .2)
    after['skeletal']['fatigue'] = {'rightShoulder': .1, 'neck': .2}
    memory.observe(after, rest(), now=105)
    rows = memory.recent(now=106)
    original = copy.deepcopy(rows)
    expanded = memory.model_view(rows)[0]
    compact = memory.model_view(rows, compact_tables=True)[0]
    table = compact['fatigue_observations']
    decoded = [dict(zip(table['columns'], values)) for values in table['rows']]
    assert decoded == expanded['fatigue_observations']
    assert {k:v for k,v in compact.items() if k != 'fatigue_observations'} == {
        k:v for k,v in expanded.items() if k != 'fatigue_observations'}
    assert rows == original


def test_records_observed_recovery_without_claiming_cause_or_full_recovery():
    identity=memory.start(rest(),body(99,.1,'standing'),now=100)
    memory.observe(body(102,.12),rest(),now=102)
    memory.observe(body(106,.2),rest(),now=106)
    memory.observe(body(106,.2),rest(),now=107)  # Same frame is not another sample.
    memory.observe(body(159,.4),rest(),now=159)
    memory.observe(body(161,.0,'walking'),{},now=161)
    row=memory.recent(now=162)[0]
    assert row['id']==identity
    assert row['status']=='timer_elapsed'
    assert row['sample_count']==3
    assert row['energy_change']==.3
    assert row['latest']['at']==159  # Waking movement is not the rest endpoint.
    assert row['lying_observed_s']==4  # The long observation gap is not filled in.
    assert row['end_sample_gap_s']==1
    assert not row['cause_established']
    view=memory.model_view([row])[0]
    assert view['time_unit']=='seconds' and view['planned_duration_seconds']==60
    assert view['planned_duration_minutes']==1
    assert view['posture_during_record']=={'baseline':'standing','last_observed':'lying'}
    assert view['observation_source']=='Astra body simulation'
    assert view['lying_coverage']['counted_seconds']==4
    assert 'gaps excluded' in view['lying_coverage']['method']
    assert view['lying_coverage']['largest_observed_sample_gap_seconds']==53
    assert view['lying_coverage']['gaps_too_long_to_count_as_lying']==1
    assert view['baseline_provenance']['available'] is True
    assert view['available_simulated_reserve']['change']==.3


@pytest.mark.parametrize('new_version',[2,None])
def test_changed_or_lost_calibration_prevents_comparison(new_version):
    memory.start(rest(),body(99),now=100)
    memory.observe(body(105,.8,version=new_version),rest(),now=105)
    row=memory.recent(now=106)[0]
    assert row['version_changed']
    assert row['energy_change'] is None


def test_stale_and_missing_senses_are_not_zero_or_recovery():
    memory.start(rest(),body(70),now=100)
    memory.observe(body(99,.9,available=False),rest(),now=105)
    memory.observe(body(100,.9),rest(),now=120)
    row=memory.recent(now=121)[0]
    assert row['baseline'] is None
    assert row['baseline_provenance']['available'] is False
    assert 'more than ten seconds old' in row['baseline_provenance']['reason']
    assert row['baseline_provenance']['sample_ages_s']=={'skeletal':30,'internal':30}
    assert row['latest'] is None
    assert row['missing_samples']==2
    assert row['energy_change'] is None


def test_a_later_internal_sample_cannot_be_used_as_the_rest_start_baseline():
    before=body(99)
    before['internal']['sampled_at']=101
    memory.start(rest(),before,now=101)
    row=memory.recent(now=102)[0]
    assert row['baseline'] is None
    assert row['baseline_provenance']['reason']=='a body channel postdated the saved rest start'


def test_interruption_retains_last_rest_sample_and_survives_a_new_connection():
    memory.start(rest(),body(99),now=100)
    memory.observe(body(105,.2),rest(),now=105)
    memory.observe(body(108,0,'walking'),{'asleep':False},now=108)
    row=memory.recent(now=109)[0]
    assert row['status']=='interrupted'
    assert row['latest']['at']==105
    assert row['energy_change']==.1
    assert not row['timer_elapsed']
    memory.observe(body(110,.9),rest(),now=110)
    assert memory.recent(now=111)[0]['latest']==row['latest']


def test_new_rest_closes_prior_episode_and_storage_is_bounded():
    for index in range(30):
        since=100+index
        memory.start(rest(since,since+60),body(since-1),now=since)
    rows=memory.recent(8,now=130)
    assert rows[0]['status']=='observing'
    assert all(row['status']=='replaced' for row in rows[1:])
    with memory._connect() as db:
        assert db.execute('SELECT count(*) FROM episodes').fetchone()[0]==24


def test_input_packet_is_not_mutated_and_empty_fatigue_is_not_zero():
    packet=body(99)
    original=copy.deepcopy(packet)
    memory.start(rest(),packet,now=100)
    after=body(105,.3)
    after['skeletal']['fatigue']={}
    memory.observe(after,rest(),now=105)
    assert packet==original
    row=memory.recent(now=106)[0]
    assert row['latest']['fatigue_reported']=={}
    assert 'not measured zero' in row['meaning']


def test_read_body_exposes_recovery_only_when_requested(monkeypatch):
    import body_sense
    import daily_tools
    from unittest.mock import Mock
    monkeypatch.setattr(memory,'recent',Mock(return_value=[{'id':'saved'}]))
    monkeypatch.setattr(body_sense,'read',lambda:{'skeletal':{'available':False},'internal':{'available':False}})
    assert daily_tools.execute('read_body',{'detail':'recovery'})['recovery_history']==[{'id':'saved'}]
    assert 'recovery_history' not in daily_tools.execute('read_body',{})


def test_model_view_distinguishes_measured_zero_from_missing_and_keeps_full_receipt():
    import memory_agent
    memory.start(rest(),body(99,0),now=100)
    memory.observe(body(105,.2),rest(),now=105)
    rows=memory.recent(now=106)
    original=copy.deepcopy(rows)
    receipt={'success':True,'arguments':{'action':'read_body'},
             'tool_arguments':{'detail':'recovery'},
             'result':{'sensations':{'skeletal':{'available':False},'internal':{'available':False}},
                       'recovery_history':rows}}
    view=memory_agent._model_receipt(receipt)['result']['recovery_history'][0]
    assert view['available_simulated_reserve']['baseline']=={'value':0,'measured':True}
    assert view['available_simulated_reserve']['last_observed']=={'value':.2,'measured':True}
    assert view['lying_coverage']['counted_seconds']==0
    assert view['cause_of_changes_established'] is False
    assert receipt['result']['recovery_history']==original
    rows[0]['baseline']=None
    missing=memory.model_view(rows)[0]['available_simulated_reserve']['baseline']
    assert missing=={'value':None,'measured':False}


def test_recovery_trends_compare_only_joints_reported_at_both_ends():
    before=body(99,0)
    before['skeletal']['fatigue']={'rightShoulder':1,'leftShoulder':.8}
    memory.start(rest(),before,now=100)
    after=body(105,.2)
    after['skeletal']['fatigue']={'rightShoulder':.1,'neck':.2}
    memory.observe(after,rest(),now=105)
    row=memory.recent(now=106)[0]
    assert row['fatigue_changes_reported']=={'rightShoulder':-.9}
    view=memory.model_view([row])[0]
    assert view['available_simulated_reserve']['direction']=='increased'
    assert fatigue_joint(view,'rightShoulder')['change']==-.9
    assert fatigue_joint(view,'rightShoulder')['direction']=='decreased'
    assert fatigue_joint(view,'leftShoulder')['last_value_during_rest'] is None
    memory.observe(body(110,.9,version=None),rest(),now=110)
    row=memory.recent(now=111)[0]
    assert row['fatigue_changes_reported'] is None
    assert memory.model_view([row])[0]['available_simulated_reserve']['direction']=='unavailable'


def test_timer_can_expire_without_another_renderer_packet_or_a_false_recovery_endpoint():
    memory.start(rest(),body(99,0),now=100)
    memory.observe(body(105,.2),rest(),now=105)
    waiting=memory.recent(now=120)[0]
    assert waiting['status']=='observing'
    assert not waiting['observations_current']
    assert waiting['observation_age_s']==15
    ended=memory.recent(now=180)[0]
    assert ended['status']=='timer_elapsed'
    assert ended['latest']['at']==105
    assert ended['end_sample_gap_s']==55
    assert ended['energy_change']==.2
    assert not ended['cause_established']
    assert not ended['observations_current']


def test_rest_does_not_learn_recovery_from_a_different_renderer():
    before,after=body(99,0),body(105,.8)
    for channel in ('skeletal','internal'):
        before[channel]['publisher_id']='first'
        after[channel]['publisher_id']='second'
    memory.start(rest(),before,now=100)
    memory.observe(after,rest(),now=105)
    row=memory.recent(now=106)[0]
    assert row['publisher_changed']
    assert row['energy_change'] is None
    assert row['fatigue_changes_reported'] is None
    after['internal']['publisher_id']='first'
    assert memory._sample(after,106) is None


def test_intermediate_fatigue_survives_omitted_endpoint_and_reopen():
    before=body(99,0)
    before['skeletal']['fatigue']={'rightShoulder':1}
    memory.start(rest(),before,now=100)
    intermediate=body(120,.2)
    intermediate['skeletal']['fatigue']={'rightShoulder':.03}
    memory.observe(intermediate,rest(),now=120)
    endpoint=body(159,.6)
    endpoint['skeletal']['fatigue']={}
    memory.observe(endpoint,rest(),now=159)
    memory.observe(body(161),{},now=161)
    row=memory.recent(now=170)[0]
    assert row['status']=='timer_elapsed' and row['latest']['fatigue_reported']=={}
    assert row['fatigue_changes_reported']=={}
    reading=row['fatigue_observations']['rightShoulder']
    assert reading['last_observed']==.03 and reading['last_observed_at']==120
    assert reading['delta_from_baseline']==-.97
    assert reading['seconds_before_latest_sample']==39 and not reading['in_latest_sample']
    view=memory.model_view([row])[0]
    assert fatigue_joint(view,'rightShoulder')['direction']=='decreased'
    assert view['comparison']['energy_comparable'] and view['comparison']['energy_limits']==[]
    with memory._connect() as db:
        import json
        persisted=json.loads(db.execute('SELECT data FROM episodes').fetchone()[0])
    assert persisted['fatigue_last_observed']['rightShoulder']['value']==.03


def test_missing_channel_is_not_zero_or_unchanged_and_new_channel_has_no_baseline():
    memory.start(rest(),body(99),now=100)
    sample=body(105)
    sample['skeletal']['fatigue']={'neck':.2}
    memory.observe(sample,rest(),now=105)
    view=memory.model_view(memory.recent(now=106))[0]
    assert fatigue_joint(view,'rightShoulder')['last_value_during_rest'] is None
    assert fatigue_joint(view,'rightShoulder')['direction']=='unknown: no later rest reading for this joint'
    assert fatigue_joint(view,'neck')['baseline'] is None and fatigue_joint(view,'neck')['change'] is None
    assert fatigue_joint(view,'neck')['last_value_during_rest']==.2
    assert fatigue_joint(view,'neck')['direction']=='unknown: no baseline for this joint'


@pytest.mark.parametrize('field,value,reason',[('publisher_id',None,'publisher identity unavailable'),
    ('publisher_id','other','publisher changed'),('measurement_version',None,'measurement version unavailable'),
    ('measurement_version',4,'measurement version changed')])
def test_comparison_reports_only_actual_limits(field,value,reason):
    memory.start(rest(),body(99),now=100)
    sample=body(105,.8)
    if field=='publisher_id':
        for channel in ('skeletal','internal'): sample[channel][field]=value
    else:
        sample['skeletal']['learning'][field]=value
    memory.observe(sample,rest(),now=105)
    row=memory.recent(now=106)[0]
    assert row['comparison']['energy_comparable'] is False
    assert reason in row['comparison']['energy_limits']
    assert row['energy_change'] is None
    assert row['fatigue_observations']['rightShoulder']['delta_from_baseline'] is None


def test_legacy_record_does_not_invent_intermediate_values_or_write_on_read():
    import json
    memory.start(rest(),body(99),now=100)
    missing=body(159,.6)
    missing['skeletal']['fatigue']={}
    memory.observe(missing,rest(),now=159)
    with memory._connect() as db, db:
        row=json.loads(db.execute('SELECT data FROM episodes').fetchone()[0])
        row.pop('fatigue_last_observed')
        row.pop('fatigue_tracking_since')
        memory._save(db,row)
        original=db.execute('SELECT data FROM episodes').fetchone()[0]
    view=memory.model_view(memory.recent(now=170))[0]
    assert view['fatigue_history_coverage']=='intermediate observation coverage not established'
    assert fatigue_joint(view,'rightShoulder')['last_value_during_rest'] is None
    with memory._connect() as db:
        assert db.execute('SELECT data FROM episodes').fetchone()[0]==original


def test_model_groups_only_identical_joint_observations():
    baseline=body(99)
    baseline['skeletal']['fatigue']={'rightShoulder':1,'leftShoulder':1,'neck':1}
    memory.start(rest(),baseline,now=100)
    sample=body(110)
    sample['skeletal']['fatigue']={'rightShoulder':.2,'leftShoulder':.2,'neck':.3}
    memory.observe(sample,rest(),now=110)
    view=memory.model_view(memory.recent(now=111))[0]
    assert len(view['fatigue_observations'])==2
    assert fatigue_joint(view,'rightShoulder')['joints']==['rightShoulder','leftShoulder']
    assert fatigue_joint(view,'neck')['last_value_during_rest']==.3
    sample=body(115)
    sample['skeletal']['fatigue']={'rightShoulder':.2}
    memory.observe(sample,rest(),now=115)
    view=memory.model_view(memory.recent(now=116))[0]
    assert len(view['fatigue_observations'])==3
    assert fatigue_joint(view,'rightShoulder')['seconds_after_rest_start']==15
    assert fatigue_joint(view,'leftShoulder')['seconds_after_rest_start']==10


def test_recovery_context_excludes_current_state_but_preserves_raw_receipt():
    import memory_agent
    memory.start(rest(),body(99,0),now=100)
    memory.observe(body(105,.2),rest(),now=105)
    receipt={'success':True,'arguments':{'action':'read_body'},'tool_arguments':{'detail':'recovery'},
             'result':{'sensations':{'skeletal':{'available':False},'internal':{'available':False}},
                       'recovery_history':memory.recent(now=106),'actions':[{'source':'body_automatic'}]}}
    original=copy.deepcopy(receipt)
    view=memory_agent._model_receipt(receipt)['result']
    assert 'actions' not in view
    assert 'sensations' not in view
    assert view['current_state_tool']=='read_body detail summary'
    assert view['recovery_history'][0]['available_simulated_reserve']['change']==.2
    assert view['recovery_history'][0]['comparison']['energy_comparable'] is True
    assert receipt==original


def test_model_history_preserves_each_calibration_version():
    memory.start(rest(), body(99, .1, version=4), now=100)
    memory.observe(body(105, .3, version=4), rest(), now=105)
    memory.observe(body(161, .3, version=4), {}, now=161)
    second=rest(200,260)
    memory.start(second, body(199,.1,version=5), now=200)
    memory.observe(body(205,.3,version=5), second, now=205)
    rows=memory.recent(2,now=206)
    original=copy.deepcopy(rows)
    views=memory.model_view(rows)
    assert views[0]['measurement_versions']=={'baseline':5,'last_observed':5}
    assert views[1]['measurement_versions']=={'baseline':4,'last_observed':4}
    assert all(v['comparison']['samples_comparable'] for v in views)
    assert rows==original
    rows[0]['baseline']['measurement_version']=None
    assert memory.model_view(rows)[0]['measurement_versions']['baseline'] is None
