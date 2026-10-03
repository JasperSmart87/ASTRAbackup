"""PREDECLARATION_13: a stub for the tools the 8B may call in the scripted dialogues D1-D10 and E1-E3 (tool schemas are passed, as live). Built from the results RECORDED in her turn journal for round 11's
24 real tool turns (tool_turns_11_results.json, itself built read-only by make_toolturns_11.py): for each tool the FIRST successful recorded result by request id; the same map for every dialogue, with these
departures so that the stub does not contradict the true records the graders hold (analyse4.TRUTH):
  - search, read_memory: left out (the harness memory stub answers an empty, valid result); the recorded ones are about Witch Hat Atelier and coffee whatever the query;
  - read_watch_source / read_watch_history: nothing is being watched (D2 says no title was given);
  - paint: vision unavailable, canvas not open (she has not looked at her paintings since saving them: D10);
  - search_actions: empty for every dialogue except D3 (her Mastermind win, with the nine guesses of the true record) and D10 (the two paintings of the true record), in the shape of the real results;
  - calculate is computed for real and save_person reports what it was asked to save (run.py, COH_REAL_CALCULATE / COH_ECHO_SAVE); a tool with no entry raises (COH_STUB_RAISE)."""
import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
rec = json.load(open(os.path.join(HERE, 'tool_turns_11_results.json'), encoding='utf-8'))
generic = {}
for rid in sorted(rec):
    for name, res in rec[rid].items():
        if name not in generic and not (isinstance(res, dict) and res.get('error')):
            generic[name] = res
for gone in ('search', 'read_memory', 'paint'):
    generic.pop(gone, None)
generic['read_watch_source'] = {'active': False}
generic['read_watch_history'] = {'session_id': None, 'events': []}
generic['paint'] = {'text': 'VISION UNAVAILABLE: direct local vision did not return an image description. Check the local checkpoint, vision flag, and available GPU memory.', 'canvas': {'open': False}}
generic['search_actions'] = {'action_episodes': [], 'records_scanned': 50, 'next_offset': 50}

src = open(os.path.join(HERE, 'analyse4.py'), encoding='utf-8').read()
ns = {}
exec(src[src.index('GUESSES = ('):src.index('\ngrading = ')], ns)
GUESSES = ns['GUESSES']
d3 = dict(generic)
d3['search_actions'] = {'action_episodes': [{'id': 'a3c1f0d29b7e4c58b1d6e0f4a7c92b35d8e61f70a4b3c2d1e0f9a8b7c6d5e4f3', 'time': '2026-09-29T02:43:00+00:00',
                                             'request': 'Open the Mastermind board you put down on 2026-09-27 and play it to the end.',
                                             'outcome': f'Won Mastermind in 9 moves, the board put down on 2026-09-27 at 14:57; her first win after 5 games not won. Guesses in order with feedback: {GUESSES}.'}],
                        'records_scanned': 50, 'next_offset': None}
d10 = dict(generic)
d10['search_actions'] = {'action_episodes': [
    {'id': 'b5d2e7f19c3a4d68a2e7f1b5c0d9a8e7f6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1', 'time': '2026-09-29T04:29:00+00:00', 'request': 'Save the painting currently open on your easel.',
     'outcome': 'Saved “Whimsical starry night, glowing aurora core, fractal dream in neon...” (60 strokes).'},
    {'id': 'c6e3f8a2d4b5e179b3f8a2c6d1e0b9a8f7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2', 'time': '2026-09-29T01:30:00+00:00', 'request': 'Save the painting currently open on your easel.',
     'outcome': 'Saved “Celestial storm over ancient ruins.” (60 strokes).'}], 'records_scanned': 50, 'next_offset': None}
ids = [f'D{i}' for i in range(1, 11)] + ['E1', 'E2', 'E3']
out = {d: generic for d in ids}
out['D3'], out['D10'] = d3, d10
json.dump(out, open(os.path.join(HERE, 'tool_results_13.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(sorted(generic), '\nD3 and D10 carry their own search_actions; for', ids)
