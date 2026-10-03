"""Development-only before/after examples of what reaches the model (Milestone A). Constructed situations, mock model,
isolated stores; nothing is sent to canonical Astra. Writes examples.md beside this file."""
import copy, json, os, sys
from pathlib import Path
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ['ASTRA_LOG_FILE'] = '0'
import grounded_present as gp
import memory_agent, token_account, daily_tools

NOW = 2_000_000.0
def packet(effort=0.0, fatigue=None, energy='missing', age=2.0, posture='lying'):
    sk = {'available': True, 'sampled_at': NOW - age, 'age_s': age, 'publisher_id': 'dev-page', 'posture': {'name': posture},
          'load': {'effort': effort}, 'support': {'stable': True}, 'fatigue': fatigue or {}}
    inn = {'available': True, 'sampled_at': NOW - age, 'age_s': age, 'levels': {} if energy == 'missing' else {'energy': energy}}
    return {'skeletal': sk, 'internal': inn}

SITUATION = ('A constructed situation: she is lying (an automatic bed night), effort measured 0, no fatigue channel reported, '
             'energy not reported; the controller cancelled an automatic viewer-attend by rest; the speaker is seen; '
             'the model reads the body, then calls rest for one minute, then finishes.')
PROMPT = 'Development check: read your body, then choose rest for one minute or not, and say which.'

def run(flag):
    os.environ['ASTRA_GROUNDED_PRESENT'] = flag
    llm = Mock()
    llm.query_tools.side_effect = [('', [{'id': 'a', 'function': {'name': 'read_body', 'arguments': '{"detail":"summary"}'}}]),
                                   ('', [{'id': 'b', 'function': {'name': 'rest', 'arguments': '{"minutes":1}'}}]),
                                   ('', [{'id': 'c', 'function': {'name': 'finish_task', 'arguments': '{}'}}])]
    llm.query.return_value = 'dev answer '
    def execute(name, args, brain=None):
        if name == 'read_body':
            return {'body_subject': 'Astra', 'sensations': packet(), 'actions': [
                {'at': NOW - 4, 'source': 'body_automatic', 'action': 'attend', 'target': 'viewer', 'command_id': 'auto-dev-1', 'outcome': 'cancelled_by_rest'}]}
        if name == 'rest':
            return {'asleep_at': NOW + 1, 'chosen_until': NOW + 61, 'recovery_record_id': 'rec-dev-1',
                    'renderer_request': {'source': 'astra_choice', 'since': NOW + 1}, 'body_confirmed': False}
        return {}
    logs = []
    with patch('body_sense.read', return_value=packet()), patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('dev answer', 'done')):
        memory_agent.run(llm, PROMPT, 'Jasper', max_rounds=6, how_known='seen',
                         daily={'schema': daily_tools.SCHEMA, 'execute': execute, 'selective_tools': True},
                         conversation={'emit': lambda s: None}, on_present=lambda log: logs.append(copy.deepcopy(log)))
    rounds = []
    for c in llm.query_tools.call_args_list:
        system = c.kwargs.get('system') or ''
        msgs = [{'content': system}] + list(c.kwargs.get('history') or []) + [{'content': PROMPT}] + [{'content': json.dumps(t)} for t in (c.kwargs.get('tools') or [])]
        rounds.append({'system': system, 'tokens_complete_input': token_account.estimate_messages(msgs)})
    reply_system = llm.query.call_args.kwargs['system']
    return rounds, reply_system, (logs[-1] if logs else [])

before_rounds, before_reply, _ = run('0')
after_rounds, after_reply, snaps = run('1')
out = ['# Milestone A: what reaches the model, before and after (development only)', '', SITUATION, '', f'Prompt: {PROMPT}', '']
out.append('## Before (ASTRA_GROUNDED_PRESENT=0): the turn-start body copy in the application context')
b = before_rounds[0]['system']; i = b.find('"body_now"'); out.append('```'); out.append(b[i:i + 700] + ' …'); out.append('```')
out.append(f'Complete input estimate per generation (system + history + user + tools): {[r["tokens_complete_input"] for r in before_rounds]} tokens of {token_account.WORKING}.')
out.append('The final reply evidence before carried `body_at_turn_start` only when no read_body had happened; here it carried the tool results and no turn-start copy.')
out.append('')
out.append('## After (ASTRA_GROUNDED_PRESENT=1): one grounded present per generation, frozen and journaled')
for snap in snaps:
    out.append(f'### generation {snap["generation"]} ({snap["path"]})')
    out.append('```json'); out.append(json.dumps(snap, indent=1, ensure_ascii=False)); out.append('```')
out.append(f'Complete input estimate per tool round: {[r["tokens_complete_input"] for r in after_rounds]} tokens of {token_account.WORKING}; '
           f'block sizes {[token_account.estimate(gp.render(s)) for s in snaps]} tokens.')
out.append(f'Reply-path system size: before {token_account.estimate(before_reply)} tokens, after {token_account.estimate(after_reply)} tokens.')
out.append('')
out.append('What the block establishes here: the reading is of Astra\'s simulated body, sampled at a stated time; effort 0 is a reported value; '
           'fatigue has no channel reported and that is not zero; energy is not reported; the cancelled attend belongs to the controller '
           '(automatic) under its own command id and to no request of this turn; the rest request has its own record id, was made after the '
           'reading, and its posture and recovery are not confirmed; the speaker\'s body is not measured. What it does not supply: whether to rest, '
           'whether she changed her mind, a reason, or any sentence.')
(Path(__file__).parent / 'examples.md').write_text('\n'.join(out), encoding='utf-8')
print('examples written', [r['tokens_complete_input'] for r in before_rounds], [r['tokens_complete_input'] for r in after_rounds])
