"""PREDECLARATION_22: audit of the blind graders. Usage: python audit_graders22.py <workflow transcript dir> [more dirs]
For every grader agent (agent-*.jsonl) it lists each tool call. A grader is CLEAN when its only tool call is ONE Read of its own batch file (a path ending in _blind22/batch_NN.json) and nothing else (a final structured
answer is not a tool call here); anything else (another Read, a Bash command, a search, a web fetch, a second batch) makes it a VIOLATOR whose labels are to be replaced by a new grader's. It also reports, per batch,
whether two graders returned byte-identical answers (a cached or copied answer rather than an independent one). Output is a table and a JSON list of violators on the last line."""
import glob
import json
import os
import re
import sys
from collections import defaultdict

sys.stdout.reconfigure(encoding='utf-8')
BATCH = re.compile(r'_blind22[\\/]batch_(\d\d)\.json$')
PROMPT_BATCH = re.compile(r'_blind22[\\/]batch_(\d\d)\.json')


def audit(dirs):
    rows, answers = [], defaultdict(list)
    for d in dirs:
        for f in sorted(glob.glob(os.path.join(d, 'agent-*.jsonl'))):
            batch, calls, final = None, [], ''
            for line in open(f, encoding='utf-8'):
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                msg = rec.get('message') or {}
                content = msg.get('content')
                if rec.get('type') == 'user' and batch is None:
                    text = content if isinstance(content, str) else json.dumps(content)
                    m = PROMPT_BATCH.search(text.replace('\\\\', '/').replace('\\/', '/'))
                    batch = m.group(1) if m else None
                if rec.get('type') == 'assistant' and isinstance(content, list):
                    for b in content:
                        if b.get('type') == 'tool_use':
                            calls.append((b.get('name'), b.get('input')))
                        elif b.get('type') == 'text':
                            final = b.get('text') or final
            reads = [(n, i) for n, i in calls if n == 'Read']
            others = [(n, i) for n, i in calls if n not in ('Read', 'StructuredOutput')]
            own = [i for n, i in reads if isinstance(i, dict) and BATCH.search(str(i.get('file_path', '')).replace('\\', '/')) and BATCH.search(str(i.get('file_path', '')).replace('\\', '/')).group(1) == batch]
            clean = batch is not None and len(own) == 1 and len(reads) == 1 and not others
            rows.append({'agent': os.path.basename(f)[6:-6], 'batch': batch, 'clean': clean, 'calls': [(n, (i or {}).get('file_path') or (i or {}).get('command') or str(i)[:120]) for n, i in calls]})
            answers[batch].append(final.strip())
    dupes = {b: len(a) - len(set(a)) for b, a in answers.items() if len(a) != len(set(a))}
    return rows, dupes


if __name__ == '__main__':
    rows, dupes = audit(sys.argv[1:])
    for r in rows:
        print(('CLEAN    ' if r['clean'] else 'VIOLATOR ') + f"batch {r['batch']} agent {r['agent']}: " + ('; '.join(f'{n} {str(a)[:100]}' for n, a in r['calls']) or 'no tool calls'))
    print(f"{len(rows)} graders, {sum(r['clean'] for r in rows)} clean; batches with byte-identical answers from two graders: {dupes or 'none'}")
    print(json.dumps([r['agent'] for r in rows if not r['clean']]))
