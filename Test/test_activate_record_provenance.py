"""Exercise the actual root wrapper without importing boot/queue side effects."""
import ast
from pathlib import Path
import re
from types import SimpleNamespace as Namespace
from unittest.mock import Mock

import pytest


def actual_executor(tmp_path, hint, guard, *, output=None, history=(), behavior=None, novelty=None):
    source=Path(__file__).resolve().parents[1]/'activate.py'
    tree=ast.parse(source.read_text(encoding='utf-8'))
    function=next(node for node in tree.body if isinstance(node,ast.FunctionDef)
                  and node.name=='_wrap_executor')
    commands=[]
    claim={'id':'C7','text':'fixture_exp box_dim=1.5852', 'evidence':[]}
    paper=Namespace(_data={'claims':[claim]})
    dreamer=Namespace(_execute_architect_command=lambda command,*a,**k:
                       commands.append(command) or (output(command) if output else 'SUCCESS: STDOUT measured=17'),
                      _si_reconcile_inflight=lambda:(None,None),
                      _open_paper=lambda:paper,
                      brain=Namespace(artificer=Namespace(workspace=str(tmp_path)),omega=None))
    core=Namespace(dreamer=dreamer,arbiter=Namespace(current=lambda:None),
        force_next_move='',retired_experiments=set(),ran_this_session=set(),
        ran_signatures=set(),ran_signature_names={},tool_facts=[],last_experiment=None,
        pending_reward_clamp=None,pending_reward_cap=None)
    unrecorded={'experiment':'fixture_exp','claim_id':'C7','result_hint':hint}
    scope={'V4Core':object,'__file__':str(tmp_path/'activate.py'),
        'os':__import__('os'),'re':re,'log':Mock(),
        # The real [SILENT] helper; activate.py imports it at module level.
        '_astra_silent_note':__import__('silent_log').note,
        'sanitizer':Namespace(clean_command=lambda command:command),
        '_verb_of':lambda command:str(command).partition(':')[0].upper(),
        '_payload_of':lambda command:str(command).partition(':')[2],
        '_exp_key':lambda value:Path(value).stem,
        '_predict_refusal':lambda core,command:None,
        '_project_history':lambda core:list(history),
        '_novel_from_queue':lambda *a,**k:'',
        '_known_experiment_names':lambda core:set(),
        '_assess_script_on_disk':lambda core,name:None,
        '_assess_latest_artifact':lambda core:None,
        '_experiment_relevance_downgrade':lambda core,parts,**kw:None,
        '_result_quality':behavior.result_quality if behavior else lambda result:None,
        '_mathtext_hint':lambda result:None,
        '_run_path_of':lambda result:'',
        '_track_phantom_files':lambda *a:None,
        '_SILENT_RUN_NOTE':'',
        'v4_state':Namespace(save=lambda core:None),
        'honesty':Namespace(assess_experiment_code=lambda body:None),
        '_bg':behavior or Namespace(harvest_tool_facts=lambda facts,result,**kw:facts),
        '_nov':novelty or Namespace(experiment_body_signature=lambda command:'fixture-signature',
                         should_block_experiment=lambda *a,**k:None,
                         reward_clamp_for=lambda *a:None),
        'continuity':Namespace(take_committed_next_step=lambda *a,**k:None,
            _unrecorded_experiment=lambda *a:unrecorded,
            # The numerical evidence gate accepts the recovered number's shape;
            # it cannot know that the number came from a hypothesis. This is
            # why the executor must not promote that text into a receipt.
            record_handoff_allowed=lambda evidence,command:guard or evidence.strip()=='box_dim=1.5852')}
    exec(compile(ast.Module(body=[function],type_ignores=[]),str(source),'exec'),scope)
    scope['_wrap_executor'](core)
    return core,commands,claim


@pytest.mark.parametrize('hint',['[checkpoint] autonomy=0.75','nan','result from latest experiment'])
def test_hypothesis_number_never_becomes_experiment_receipt(tmp_path,hint):
    core,commands,claim=actual_executor(tmp_path,hint,False)
    requested='EXPERIMENT: next_fixture | print(17)'
    core.dreamer._execute_architect_command(requested)
    assert commands==[requested]
    assert claim['evidence']==[]
    assert all(not command.startswith('RECORD:') for command in commands)
    assert not list(tmp_path.rglob('*'))


def test_valid_actual_result_hint_still_takes_record(tmp_path):
    core,commands,claim=actual_executor(tmp_path,'measured=17 from successful fixture output',True)
    core.dreamer._execute_architect_command('EXPERIMENT: next_fixture | print(17)')
    assert commands==['RECORD: C7 | measured=17 from successful fixture output | experiment']
    assert '1.5852' not in commands[0]
    assert claim['evidence']==[]  # fixture downstream handler only returns receipt
