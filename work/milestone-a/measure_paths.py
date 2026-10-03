"""Largest complete input on each generation path, with the reserved output, against the documented configuration.
Development only: constructed situations, mock model, isolated stores. Counts with the estimate token_account uses
(~3 chars/token, conservative) and, when the local tokenizer loads, with the exact ministral tokenizer."""
import copy, json, os, sys
from pathlib import Path
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ['ASTRA_LOG_FILE'] = '0'; os.environ['ASTRA_GROUNDED_PRESENT'] = '1'
import grounded_present as gp, memory_agent, token_account, daily_tools, config

NOW = 2_000_000.0
def packet(age=2.0):
    return {'skeletal': {'available': True, 'sampled_at': NOW - age, 'age_s': age, 'publisher_id': 'dev', 'posture': {'name': 'lying'},
                         'load': {'effort': 0.0}, 'support': {'stable': True}, 'fatigue': {}},
            'internal': {'available': True, 'sampled_at': NOW - age, 'age_s': age, 'levels': {}}}
def execute(name, args, brain=None):
    if name == 'read_body':
        return {'body_subject': 'Astra', 'sensations': packet(), 'actions': [
            {'at': NOW - 4, 'source': 'body_automatic', 'action': 'attend', 'target': 'viewer', 'command_id': 'auto-dev-1', 'outcome': 'cancelled_by_rest'}]}
    if name == 'rest':
        return {'asleep_at': NOW + 1, 'chosen_until': NOW + 61, 'recovery_record_id': 'rec-dev-1', 'renderer_request': {'source': 'astra_choice', 'since': NOW + 1}, 'body_confirmed': False}
    if name == 'wake_state':
        return {'asleep': False, 'orientation_at_boot': {'available': True, 'shutdown_type': 'unclean', 'unobserved_interval_or_bounds': {'seconds': None, 'upper_s': 2042.9},
                                                        'last_known_event': {'event': 'wake', 'at': NOW - 3000}, 'words': 'x', 'note': 'y'}}
    return {}

try:
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(str(ROOT / 'models' / 'ministral-3-3b-bf16'), local_files_only=True)
    exact = lambda s: len(tok(s, add_special_tokens=False)['input_ids'])
except Exception as exc:  # noqa: BLE001
    tok = None; exact = None; print('exact tokenizer not loaded:', type(exc).__name__, exc)

def size(messages):
    est = token_account.estimate_messages(messages)
    ex = sum(exact(str(m.get('content') or '')) + 4 for m in messages) if exact else None
    return est, ex

def run(prompt, replies):
    llm = Mock(); llm.query_tools.side_effect = replies; llm.query.return_value = 'dev '
    seen = {}
    def finish(llm_, user_text, context, content, **kw):
        seen.setdefault('finish', []).append((context, content)); return 'dev', 'done'
    with patch('body_sense.read', return_value=packet()), patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch.object(memory_agent, 'finish', finish):
        memory_agent.run(llm, prompt, 'Jasper', max_rounds=8, how_known='seen', daily={'schema': daily_tools.SCHEMA, 'execute': execute, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    rows = []
    for c in llm.query_tools.call_args_list:
        msgs = [{'content': c.kwargs.get('system') or ''}] + list(c.kwargs.get('history') or []) + [{'content': prompt}] + [{'content': json.dumps(t)} for t in (c.kwargs.get('tools') or [])]
        rows.append(('tool_round', size(msgs), c.kwargs.get('max_tokens')))
    if llm.query.called:
        k = llm.query.call_args.kwargs
        rows.append(('reply (llm.query)', size([{'content': k.get('system') or ''}, {'content': prompt}]), k.get('max_tokens')))
    for ctx, content in seen.get('finish', []):
        rows.append(('continuation (finish)', size([{'content': ctx}, {'content': prompt}, {'content': content or ''}]), 'finish: per-round max_tokens inside conversation_reply'))
    return rows

cases = {
 'tool follow-ups then reply (read_body, rest, finish_task)': ('Development check: read your body, then choose rest for one minute or not, and say which.',
    [('', [{'id': 'a', 'function': {'name': 'read_body', 'arguments': '{"detail":"summary"}'}}]),
     ('', [{'id': 'b', 'function': {'name': 'rest', 'arguments': '{"minutes":1}'}}]),
     ('', [{'id': 'c', 'function': {'name': 'finish_task', 'arguments': '{}'}}])]),
 'no-tool continuation (direct answer)': ('Development check: what is in front of you right now?', [('I see the room. ', [])]),
 'wake_state then reply (boot question)': ('Development check: what does your record say about how this boot began?',
    [('', [{'id': 'w', 'function': {'name': 'wake_state', 'arguments': '{}'}}]), ('The record says. ', [])]),
}
lines = ['# Complete input on each generation path (development only)', '',
         f'Configured working context: {token_account.WORKING} (token_account.WORKING; config.working_context = {config.Config().llm.working_context if hasattr(config, "Config") else "see config.py:114"}); '
         f'configured max_tokens {config.Config().llm.max_tokens if hasattr(config, "Config") else "see config.py:113"}. '
         f'Counts: estimate = token_account (~3 chars/token); exact = ministral tokenizer{" (loaded)" if tok else " (not loaded)"}.', '']
worst = 0
for name, (prompt, replies) in cases.items():
    lines.append(f'## {name}')
    for path, (est, ex), mt in run(prompt, replies):
        worst = max(worst, ex or est)
        lines.append(f'- {path}: estimate {est}, exact {ex}, requested max_tokens {mt}')
    lines.append('')
lines.append(f'Largest complete input across these paths: {worst} tokens (exact where loaded); output reserve available at the client: min(requested max_tokens, 512) with RESERVE_MIN {token_account.RESERVE_MIN}; room left at the worst case: {token_account.WORKING - worst}.')
lines.append('Fallback synthesis path (brain): not driven here; it adds one rendered block (~330-560 tokens) to body_block, and the live [TOKENS] synthesis breakdown log line measures that prompt when it runs.')
(Path(__file__).parent / 'paths_measured.md').write_text('\n'.join(lines), encoding='utf-8')
print('\n'.join(lines))
