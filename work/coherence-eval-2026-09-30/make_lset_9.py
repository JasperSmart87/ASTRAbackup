"""PREDECLARATION_9: the prompts for the 'lately lead' experiment = only the prompts on which the rule can fire (barks._OPEN accepts them), because on every other prompt all three arms take the
same path. (1) the prompts of lset_8.json that barks._OPEN accepts (2 of his real questions and 10 paraphrases, keeping their ids); (2) 17 further paraphrases of the open cues in his own register,
written by me before any run (T01..), kept only if barks._OPEN accepts them and they are not duplicates. Writes lset_9.json. Deterministic."""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
os.environ['ASTRA_LOG_FILE'] = '0'
sys.path.insert(0, ROOT)
import barks  # noqa: E402

NEW = [
    "what have you been up to?", "so what have you been up to lately?", "hey, what are you up to today?", "what have you been working on?", "what have you been thinking about?",
    "tell me your thoughts", "tell me about your week", "tell me your story", "anything new?", "anything interesting happen today?", "whats on your mind astra?", "whats new with you?",
    "how was your weekend?", "how was your evening?", "what did you get up to yesterday?", "what have you been painting lately?", "what have you been playing?",
]
old = json.load(open(os.path.join(HERE, 'lset_8.json'), encoding='utf-8'))
out, seen = {}, set()
norm = lambda s: re.sub(r'\W+', ' ', s.lower()).strip()
for k, v in old.items():
    if len(v[0].split()) <= barks._OPEN_MAX_WORDS and barks._OPEN.search(v[0]):
        out[k] = v
        seen.add(norm(v[0]))
n = 0
for q in NEW:
    if norm(q) not in seen and len(q.split()) <= barks._OPEN_MAX_WORDS and barks._OPEN.search(q):
        n += 1
        out[f'T{n:02d}'] = [q]
        seen.add(norm(q))
json.dump(out, open(os.path.join(HERE, 'lset_9.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(out), 'prompts (', sum(k.startswith('L') for k in out), 'real,', sum(k.startswith('S') for k in out), 'earlier paraphrases,', n, 'new paraphrases ); dropped from the new list:', len(NEW) - n)
