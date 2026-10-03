"""Observe a new native rest episode. Never start, extend, or stop rest."""
import json
from pathlib import Path
import sys
import time

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parents[1]))
import body_sense
import recovery_memory
import turn_journal

prefix = sys.argv[1]
started = time.time()
observations = []
episode_id = None
next_report = started
deadline = started + 300
while time.time() < deadline:
    now = time.time()
    rows = recovery_memory.recent(1, now=now)
    episode = rows[0] if rows and rows[0]['started_at'] >= started - 120 else None
    if episode:
        episode_id = episode['id']
    body = body_sense.read()
    observations.append({'at': now, 'body': body_sense.compact(body), 'episode': episode})
    (folder / (prefix + '-recovery-observations.json')).write_text(
        json.dumps({'monitor_started': started, 'episode_id': episode_id, 'observations': observations}, indent=2),
        encoding='utf-8')
    if now >= next_report:
        print(json.dumps({'elapsed_s': round(now-started, 1), 'episode': episode_id,
                          'status': episode.get('status') if episode else None,
                          'samples': episode.get('sample_count') if episode else None,
                          'lying_s': episode.get('lying_observed_s') if episode else None}), flush=True)
        next_report = now + 20
    if episode and episode['status'] != 'observing':
        print(json.dumps({'terminal_episode': episode}), flush=True)
        break
    reply_path = folder / (prefix + '-reply.json')
    if not episode and reply_path.exists():
        trial = json.loads(reply_path.read_text(encoding='utf-8'))
        turns = [r for r in turn_journal.recent(20) if r['request'] == trial['question'] and r['at'] >= trial['started']]
        if turns and turns[0].get('completed') and not any(
                r.get('success') and r.get('arguments', {}).get('action') == 'rest'
                for r in turns[0]['receipts']):
            print('Native turn completed without a successful rest call. No rest was changed.', flush=True)
            break
    time.sleep(2)
else:
    print('Observation limit reached. No action was changed.', flush=True)
