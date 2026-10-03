"""Inspect saved live inputs without changing the running Watch session."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import watch_memory as wm

folder = Path(__file__).parent
results = []
for prefix in ('playing13', 'playing14', 'source21'):
    saved = json.loads((folder/(prefix+'-evidence.json')).read_text(encoding='utf-8'))
    with patch.object(wm, 'snapshot', return_value=saved['session']), \
         patch.object(wm, 'time', SimpleNamespace(time=lambda:saved['at'])):
        packet = wm.conversation_evidence()
        source = wm.read_source()
    row = {'case':prefix, 'source':source, 'packet':packet,
           'opening_title':saved['session']['title']}
    results.append(row)
    print(json.dumps({'case':prefix, 'current_source':source['window_title'],
        'image_status':packet['image_observation']['status'],
        'image_age_s':packet['image_observation']['age_seconds'],
        'audio_clips':len(packet['audio_transcripts'])}))
(folder/'freshness-live-replays.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
