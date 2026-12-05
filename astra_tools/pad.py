"""astra_tools/pad.py -- the controller from any cycle (controller_primary_pkg, ASTRA_PAD_PRIMARY).

    EXECUTE_TOOL: pad.py | go <thing or place> [to|because|so ... reason] [and pick|touch|sit|open... it]
    EXECUTE_TOOL: pad.py | <inputs>      e.g. ls forward 0.6 for 2 s, rs left 30 degrees, x crystal5, o

The same grammar as the pad tool and [[MOVE: pad ...]] (body_pad.py). Runs as a separate process, so it hands
the inputs to the running server through data/body_pad_request/request.json; the server applies them at the
body's next report through the same world-tool path (world_state.command -> /vessel/command) and writes
receipt.json. This tool waits for that receipt and prints what the body reported. It decides nothing itself.
Same pattern as touch.py and body_answer.py.
"""
import json
import os
import sys
import time
import uuid

WAIT_S = float(os.environ.get('ASTRA_PAD_REQUEST_WAIT_S', '30'))


def _dir():
    return os.environ.get('ASTRA_PAD_REQUEST_DIR') or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'body_pad_request')


def main(argv):
    text = ' '.join(argv).strip()
    if text.startswith('|'):
        text = text[1:].strip()
    if not text:
        print('pad needs inputs, e.g. go window to look outside, or ls forward 0.5 for 2 s. Nothing was sent.')
        return 2
    if os.environ.get('ASTRA_BODY_PAD', '0') != '1' or os.environ.get('ASTRA_PAD_PRIMARY', '0') != '1':
        print('ASTRA_BODY_PAD / ASTRA_PAD_PRIMARY is off on this run, so this path is not connected. Nothing was sent.')
        return 2
    d = _dir()
    os.makedirs(d, exist_ok=True)
    receipt = os.path.join(d, 'receipt.json')
    token = uuid.uuid4().hex
    tmp = os.path.join(d, 'request.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'text': text[:600], 'at': time.time(), 'token': token}, f)
    os.replace(tmp, os.path.join(d, 'request.json'))
    end = time.time() + WAIT_S
    while time.time() < end:
        try:
            with open(receipt, encoding='utf-8') as f:
                r = json.load(f)
        except (OSError, ValueError):
            r = None
        if isinstance(r, dict) and r.get('token') == token:
            print(('SENT: ' if r.get('applied') else 'NOT APPLIED: ') + str(r.get('text') or ''))
            return 0
        time.sleep(0.5)
    print(f"SENT, NO RECEIPT YET: the pad inputs ({text[:200]}) are waiting in request.json; the body has not "
          f'reported in {int(WAIT_S)}s. They are applied at its next report if within 2 minutes, otherwise dropped.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
