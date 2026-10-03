"""Append-only per-session Watch evidence, separate from bounded live context."""
import json
import base64
import re
from pathlib import Path
import threading
_lock=threading.RLock()


def folder(session):
    import watch_memory
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',str(session)):
        raise ValueError('Invalid Watch session id')
    return Path(watch_memory.EVENTS_PATH).parent/'watch_timelines'/str(session)


def append(session, event, frames=None):
    with _lock:
        target=folder(session);target.mkdir(parents=True,exist_ok=True)
        row=dict(event)
        if frames:
            import time
            prefix=str(time.time_ns())
            row['frames']=[]
            for i,frame in enumerate(frames):
                name=f'{prefix}-{i}.jpg'
                (target/name).write_bytes(base64.b64decode(frame['b64']))
                row['frames'].append({'file':name,'at':frame['at']})
        with (target/'timeline.jsonl').open('a',encoding='utf-8') as fh:
            fh.write(json.dumps(row,ensure_ascii=False)+'\n')
        return row


def read(session, offset=0, limit=12):
    path=folder(session)/'timeline.jsonl'
    rows=[]
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            try:rows.append(json.loads(line))
            except ValueError:continue
    rows.sort(key=lambda row:float(row.get('at') or 0))
    offset=max(0,int(offset));limit=max(1,min(24,int(limit)))
    selected=rows[offset:offset+limit]
    return {'session_id':session,'events':selected,'total_events':len(rows),
            'next_offset':offset+limit if offset+limit<len(rows) else None,
            'guidance':'Ordered captured evidence, not a complete video transcript. Visual entries are model interpretations of the referenced frames. Audio remains separately sourced. Do not invent actions across gaps.'}


def all_events(session):
    path=folder(session)/'timeline.jsonl'
    if not path.exists():return []
    result=[]
    for line in path.read_text(encoding='utf-8').splitlines():
        try:result.append(json.loads(line))
        except ValueError:continue
    return sorted(result,key=lambda r:float(r.get('at') or 0))
