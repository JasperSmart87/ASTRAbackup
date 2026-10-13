"""Read the actual guarded native input in behavioral prompt tests."""
import json
from odysseus_vendor.prompt_security import GUARD_OPEN, GUARD_CLOSE


def source_text(kwargs):
    return '\n'.join(str(m.get('content') or '') for m in kwargs.get('history') or [])


def source_data(kwargs,label):
    for message in kwargs.get('history') or []:
        text=str(message.get('content') or '')
        if GUARD_OPEN not in text or GUARD_CLOSE not in text: continue
        assert message['role']=='user'
        block=text.split(GUARD_OPEN,1)[1].split(GUARD_CLOSE,1)[0]
        payload=json.loads(block.split('\n',2)[2].strip())
        for item in payload:
            if item.get('source')==label: return item['data']
    raise AssertionError('Expected guarded native data source missing: '+label)


def application_context(kwargs):
    assert 'Application context (data): ' not in kwargs['system']
    return source_data(kwargs,'Application context (data)')
