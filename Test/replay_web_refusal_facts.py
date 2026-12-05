"""ASTRA_WEB_REFUSAL_FACTS replay (Wren, 27 Oct 2026): her real web calls that were refused, walled or came back
empty (13-27 Oct, Test/fixtures/web_refusal_facts_20261027.json, read from turn_journal), run again through the
real url_tools / jurist_evidence with the recorded responses, switch off and on. No network.

python Test/replay_web_refusal_facts.py   prints, per call, what she saw (journal), what code gives at 0 and at 1."""
import base64
import io
import json
import os
import socket
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
FIXTURE = HERE / 'fixtures' / 'web_refusal_facts_20261027.json'
SW = 'ASTRA_WEB_REFUSAL_FACTS'


def load():
    return json.loads(FIXTURE.read_text(encoding='utf-8'))


def response(rec, url):
    import requests
    from requests.structures import CaseInsensitiveDict
    r = requests.Response()
    r.status_code = rec['status']
    r.headers = CaseInsensitiveDict(rec.get('headers') or {})
    r.url = url
    r.reason = {401: 'Unauthorized', 403: 'Forbidden', 429: 'Too Many Requests'}.get(rec['status'], 'OK')
    r.raw = io.BytesIO(base64.b64decode(rec.get('body_b64') or ''))
    ct = r.headers.get('Content-Type', '')
    r.encoding = ct.split('charset=')[-1].strip() if 'charset=' in ct else None
    return r


@contextmanager
def recorded(rec, url, seen=None):
    """requests.Session().get -> the recorded response; DNS -> a public address."""
    import requests

    class Session:
        trust_env = True

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, target, **kw):
            if seen is not None:
                seen.append(kw.get('headers'))
            return response(rec, target)

    with patch.object(requests, 'Session', Session), \
            patch.object(socket, 'getaddrinfo', lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))]):
        yield


class Brain:
    class llm:  # noqa: N801
        @staticmethod
        def vision(prompt, b64, max_tokens=0):
            return 'fixture observation of a %d-byte JPEG' % len(base64.b64decode(b64))


def run(call, switch):
    import url_tools
    old = os.environ.get(SW)
    if switch is None:
        os.environ.pop(SW, None)
    else:
        os.environ[SW] = switch
    seen = []
    try:
        with recorded(call['response'], call['url'], seen):
            if call['tool'] == 'read_url':
                r = url_tools.read_url(call['url'])
                out = f"read: {r['content_type']}, {len(r['text'])} chars: {r['text'][:120]!r}"
            else:
                r = url_tools.inspect_image(call['url'], 'What is shown?', Brain)
                out = f"inspected: {r['description']}"
    except Exception as exc:  # noqa: BLE001
        out = f'{type(exc).__name__}: {exc}'
    finally:
        if old is None:
            os.environ.pop(SW, None)
        else:
            os.environ[SW] = old
    return out, seen


def journal(call):
    if call.get('journal_error'):
        return call['journal_error']
    return f"{call.get('journal_status')}: {(call.get('journal_text') or '')[:160]!r}"


def main():
    for call in load()['calls']:
        print('=' * 100)
        print(f"{call['at']} turn {call['turn']} [{call['i']}] {call['tool']} {call['url']}"
              + ('  (response synthetic: ' + call['response'].get('synthetic_why', '') + ')' if call['response'].get('synthetic') else ''))
        print('  journal :', journal(call))
        for sw in ('0', '1'):
            out, _ = run(call, sw)
            print(f'  switch {sw}:', out)


if __name__ == '__main__':
    main()
