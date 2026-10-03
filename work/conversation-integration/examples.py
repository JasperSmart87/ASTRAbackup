"""Before/after assembled-input examples for the conversation-integration repair (development only: fixture profile,
mock model, temp stores; nothing put to her). Writes examples.md beside this file."""
import json, os, sys
from pathlib import Path
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ['ASTRA_LOG_FILE'] = '0'
import memory_agent, person_memory, token_account, conversation_reply as cr

NOW = 2_000_000.0
PROFILE = {'canonical_name': 'Jasper', 'full_name': 'Jasper Smart', 'person_id': 'p-dev',
           'facts': [{'text': 'Jasper asks about dreams and sleep as a way to open up shared reflection, not just personal recounts', 'source': 'conversation', 'at': NOW - 90000},
                     {'text': 'when I asked about "does attention change my vagal tone", said: "sure, it can be made up of many things"', 'source': 'testimony', 'at': NOW - 80000},
                     {'text': 'Jasper avoids forced comparisons and engages more openly when asked directly', 'source': 'conversation', 'at': NOW - 60000},
                     {'text': 'Jasper likes tea', 'source': 'testimony', 'at': NOW - 50000}],
           'encounters': [{'at': NOW - 3600, 'evidence': 'assumed, by sight', 'summary': 'what have you been up to?'},
                          {'at': NOW - 0.05, 'evidence': 'assumed, by sight', 'summary': 'so what were you thinking about?'}]}
QUESTION = 'so what were you thinking about?'

def old_context():
    """What the speaker context carried before part 1: the four facts ranked by resemblance to the message."""
    import memory_catalog
    facts = [dict(f, index=i) for i, f in enumerate(PROFILE['facts'])]
    words = memory_catalog.query_words(QUESTION)
    facts.sort(key=lambda f: (sum(w in f['text'].lower() for w in words), f['at']), reverse=True)
    return {'name': 'Jasper', 'how_known': 'seen', 'record': {'person': 'Jasper', 'person_id': 'p-dev', 'full_name': 'Jasper Smart',
            'facts': [{k: f[k] for k in ('text', 'index', 'source', 'at')} for f in facts[:4]], 'total_facts': 4}}

def new_context_and_read():
    with patch.object(person_memory, 'profile', lambda who: PROFILE), \
         patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('dev', 'done')):
        llm = Mock(); llm.query_tools.return_value = ('dev ', [])
        memory_agent.run(llm, QUESTION, 'Jasper', how_known='seen', conversation={'emit': lambda s: None})
        system = llm.query_tools.call_args.kwargs['system']
        ctx = json.loads(system.split('Application context (data): ', 1)[1].split('\n', 1)[0])['speaker_context']
        read = memory_agent.execute({'action': 'read_person', 'person': 'Jasper'}, QUESTION)
    return ctx, read

old = old_context(); new, read = new_context_and_read()
out = ['# Conversation integration: what reaches the model, before and after (development only)', '',
       f'Question: "{QUESTION}" from Jasper (fixture profile of 4 facts, 2 encounters, the second being this message).', '',
       '## Part 1: the automatic speaker context', '', 'Before (every turn, chosen by resemblance to the message):', '```json',
       json.dumps(old, indent=1, ensure_ascii=False), '```', f'~{token_account.estimate(json.dumps(old))} tokens.', '',
       'After (identity only):', '```json', json.dumps(new, indent=1, ensure_ascii=False), '```', f'~{token_account.estimate(json.dumps(new))} tokens.', '',
       'An explicit read_person on the same question now returns:', '```json', json.dumps(read, indent=1, ensure_ascii=False, default=str), '```',
       'The message being answered is under current_turn, not among encounter_records; the facts carry their scope.', '',
       '## Part 2: continuation reasons and limits', '',
       '| situation | before | after |', '|---|---|---|',
       '| model writes DONE | ends | ends (status done, native) |',
       '| output ends mid-sentence (held draft) | continues, no bound | a possible cut-off only (the client returns text alone): continues within the budget, reason possible_cut_off |',
       '| complete sentences, no DONE (status missing) | continues, no bound, until DONE or a verbatim repeat | one status repair asks "is it finished?": DONE ends (native); MORE + next sentences continues inside the same budget (reason more_remains, no reset); neither, after the repair, ends as complete_without_done (controller-ended; completeness not certified either way) |',
       '| budget exhausted | (no budget on this path) | status limit (controller-ended, text stands) |',
       '| verbatim repeat, empty output, failure, cancel | repeated_output, empty_output, generation_failed, interrupted | unchanged |',
       '', f'Recorded per turn (response_timing conversation.completion): completion, chunks, rounds, budget, reasons, native_completion. Default budget now: {cr.continuation_budget()}.',
       '', 'Control-flow counterfactual, not an observation: the greeting of 2026-09-16 19:41 (first content complete, no DONE) would under the new rule have been asked once whether it was finished; unless it answered MORE, it would have ended after two generations with status complete_without_done, its delivered text standing.', '',
       '## Part 3: the easel invitation', '']
import app
out += ['Before: "You have a brush: a canvas you can lay strokes on, look at, and save as a picture. Do you want to paint something right now? Answer with just yes or no."', '',
        'After (no canvas open): "' + app.easel_invitation(False) + '"', '', 'After (canvas open): "' + app.easel_invitation(True) + '"', '',
        f'Tools offered in the choice turn (unchanged, by design a choice stage): {sorted(memory_agent.requested_tool_names(app.easel_invitation(False)))}.']
(Path(__file__).parent / 'examples.md').write_text('\n'.join(out), encoding='utf-8')
print('examples written; old ctx', token_account.estimate(json.dumps(old)), 'new ctx', token_account.estimate(json.dumps(new)))
