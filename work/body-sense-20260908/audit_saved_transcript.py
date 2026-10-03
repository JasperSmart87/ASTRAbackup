"""Verify one native reply against both durable conversation stores and its journal."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

folder = Path(__file__).resolve().parent
root = folder.parents[1]
prefix = sys.argv[1]
trial = json.loads((folder / (prefix + '-reply.json')).read_text(encoding='utf-8'))
journal = json.loads((folder / (prefix + '-journal.json')).read_text(encoding='utf-8'))
reply = trial['result']['response']
with sqlite3.connect(root / 'memory_catalog.sqlite3') as db:
    archived = db.execute('SELECT text FROM memories WHERE source=? AND indexed_at>=? AND indexed_at<=?',
                          ('conversation_full', trial['started'], trial['started'] + trial['elapsed_s'] + 2)).fetchall()
lines = [json.loads(line) for line in (root / 'conversations.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
matching = [row for row in lines if trial['started'] <= row['at'] <= trial['started'] + trial['elapsed_s'] + 2
            and row.get('sender') == 'astra']
result = {'characters': len(reply), 'sha256': hashlib.sha256(reply.encode()).hexdigest(),
          'journal_equal': journal['response'] == reply,
          'archive_equal': any(row[0] == reply for row in archived),
          'conversation_equal': any(row['text'] == reply for row in matching)}
(folder / (prefix + '-transcript.json')).write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps(result))
assert result['journal_equal'] and result['archive_equal'] and result['conversation_equal']
