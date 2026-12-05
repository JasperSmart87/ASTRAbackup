"""astra_tools/touch.py -- put a hand on something from any cycle (object_touch_pkg, ASTRA_TOUCH_REACHABLE).

    EXECUTE_TOOL: touch.py | self <part> <left|right|either>        a hand on a part of the body (ASTRA_TOUCH_SELF)
    EXECUTE_TOOL: touch.py | <thing id in view> <left|right|either> a hand on a thing in her own space (ASTRA_HAND_CONTACT)

Runs as a separate process, so it hands the request to the running server through
data/hand_request/request.json; the server applies it at the body's next report through the same
world-tool path a chat turn uses, and writes receipt.json. This tool waits for that receipt and
prints what really happened. It decides nothing itself. Same pattern as body_answer.py.
"""
import json
import os
import sys
import time
import uuid

HANDS = ('either', 'left', 'right')
WAIT_S = float(os.environ.get('ASTRA_HAND_REQUEST_WAIT_S', '30'))


def _dir():
    return os.environ.get('ASTRA_HAND_REQUEST_DIR') or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'hand_request')


def main(argv):
    words = ' '.join(argv).replace('|', ' ').split()
    if not words:
        print('touch needs: self <part> <left|right|either>, or <thing id> <left|right|either>. Nothing was sent.')
        return 2
    if os.environ.get('ASTRA_TOUCH_REACHABLE', '0') != '1':
        print('ASTRA_TOUCH_REACHABLE is off on this run, so this path is not connected. Nothing was sent.')
        return 2
    is_self = words[0].lower() == 'self'
    if is_self and os.environ.get('ASTRA_TOUCH_SELF', '0') != '1':
        print('ASTRA_TOUCH_SELF is off on this run, so touch self is not connected. Nothing was sent.')
        return 2
    if not is_self and os.environ.get('ASTRA_HAND_CONTACT', '0') != '1':
        print('ASTRA_HAND_CONTACT is off on this run, so touching things is not connected. Nothing was sent.')
        return 2
    d = _dir()
    os.makedirs(d, exist_ok=True)
    receipt = os.path.join(d, 'receipt.json')
    token = uuid.uuid4().hex
    tmp = os.path.join(d, 'request.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'words': words, 'at': time.time(), 'token': token}, f)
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
    print(f"SENT, NO RECEIPT YET: the request ({' '.join(words)}) is waiting in request.json; the body has not "
          f'reported in {int(WAIT_S)}s. It is applied at its next report if within 2 minutes, otherwise dropped.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
