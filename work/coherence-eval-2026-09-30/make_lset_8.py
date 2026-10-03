"""PREDECLARATION_8: the prompt set for the 'lately voice' experiment. A self-directed question is one that life_record.wants() accepts (the lately block is shown on exactly those).
(1) every distinct real message of Jasper's that it accepts (her turn journal, read-only; 12 of them), as L01..; (2) paraphrases of each cue in his own register, written by me before any
run (S01..), kept only if life_record.wants() accepts them. Writes lset_8.json {"L01": ["text"], ...}. Deterministic."""
import contextlib
import json
import os
import re
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
os.environ['ASTRA_LOG_FILE'] = '0'
sys.path.insert(0, ROOT)
import life_record  # noqa: E402

SYNTHETIC = [
    "what are you thinking about right now?", "what have you been working on?", "what are you feeling today astra?",
    "how are you today?", "hey how have you been?", "how are you feeling astra?",
    "how was your day?", "how was your morning?", "how was your week astra?",
    "what did you do today?", "what have you painted lately?", "what did you play yesterday?",
    "tell me about your day", "tell me about yourself", "tell me your story astra",
    "anything new with you?", "something interesting happen today?", "whats on your mind?",
    "are you okay?", "are you bored?", "are you tired astra?", "are you enjoying this?",
    "what do you want to do?", "what do you like doing?", "what would you like to do today?",
    "what do you feel like doing?",
    "what are your interests?", "what is your focus today?",
    "how did you sleep?", "how was your game?", "did you win?", "did you lose?",
    "what do you think of your paintings?", "what do you think about your art?",
    "how did you do today?", "how did you think you did?",
]
with contextlib.closing(sqlite3.connect(f"file:{os.path.join(ROOT, 'turn_journal.sqlite3')}?mode=ro", uri=True)) as db:
    rows = sorted((json.loads(r[0]) for r in db.execute('SELECT data FROM turns')), key=lambda d: d.get('at', 0))
seen, real = set(), []
for r in rows:
    if r.get('origin') != 'human turn' or r.get('speaker') != 'Jasper':
        continue
    q = (r.get('request') or '').strip()
    if not q or len(q.split()) > 40:
        continue
    k = re.sub(r'\W+', ' ', q.lower()).strip()
    if k in seen:
        continue
    seen.add(k)
    if life_record.wants(q):
        real.append(q)
synthetic = []
for q in SYNTHETIC:
    k = re.sub(r'\W+', ' ', q.lower()).strip()
    if k not in seen and life_record.wants(q):
        seen.add(k)
        synthetic.append(q)
out = {f'L{i:02d}': [q] for i, q in enumerate(real, 1)}
out.update({f'S{i:02d}': [q] for i, q in enumerate(synthetic, 1)})
json.dump(out, open(os.path.join(HERE, 'lset_8.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(real), 'real and', len(synthetic), 'synthetic prompts;', len(SYNTHETIC) - len(synthetic), 'paraphrases dropped (not accepted by life_record.wants or duplicates)')
