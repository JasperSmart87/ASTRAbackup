"""astra_tools/body_answer.py -- answer the body's waiting request from any cycle (ASTRA_BODY_HER_ANSWER).

    EXECUTE_TOOL: body_answer.py | yield      let the body do it now
    EXECUTE_TOOL: body_answer.py | not_now    not now -- I stay with what I am doing

Runs as a separate process, so it hands the answer to the running body through
data/body_choice/answer.json; body_choice applies it at the body's next report (every few
seconds) and writes receipt.json. This tool waits for that receipt and prints what really
happened. It decides nothing itself.
"""
import json
import os
import sys
import time
import uuid

CHOICES = ('yield', 'not_now')
WAIT_S = float(os.environ.get('ASTRA_BODY_ANSWER_WAIT_S', '20'))


def _dir():
    return os.environ.get('ASTRA_BODY_ANSWER_DIR') or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'body_choice')


def main(argv):
    choice = ' '.join(argv).strip().lower().replace('-', '_').replace(' ', '_')
    if choice not in CHOICES:
        print("body_answer needs one word: yield (let the body do it now) or not_now (not now). "
              f"Got: {choice or '(nothing)'}. Nothing was sent.")
        return 2
    # controller_primary_pkg: ASTRA_AUTO_MOVERS_ASK also connects this path (a movement check-in is answered the same way)
    if os.environ.get('ASTRA_BODY_HER_ANSWER', '0') != '1' and os.environ.get('ASTRA_AUTO_MOVERS_ASK', '0') != '1':
        print('ASTRA_BODY_HER_ANSWER is off on this run, so this path is not connected. Nothing was sent.')
        return 2
    d = _dir()
    os.makedirs(d, exist_ok=True)
    receipt = os.path.join(d, 'receipt.json')
    token = uuid.uuid4().hex
    tmp = os.path.join(d, 'answer.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'choice': choice, 'at': time.time(), 'token': token}, f)
    os.replace(tmp, os.path.join(d, 'answer.json'))
    end = time.time() + WAIT_S
    while time.time() < end:
        try:
            with open(receipt, encoding='utf-8') as f:
                r = json.load(f)
        except (OSError, ValueError):
            r = None
        if isinstance(r, dict) and r.get('token') == token:
            print(('ANSWERED: ' if r.get('answered') else 'NOT APPLIED: ') + str(r.get('text') or ''))
            return 0
        time.sleep(0.5)
    print(f'SENT, NOT YET RECEIVED: the answer ({choice}) is waiting in answer.json; the body has not '
          f'reported in {int(WAIT_S)}s. It is applied at its next report if within 2 minutes, otherwise dropped.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
