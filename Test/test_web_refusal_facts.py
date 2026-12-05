"""ASTRA_WEB_REFUSAL_FACTS (Wren, 27 Oct 2026). Each change with the switch off (unset / '0' / other values:
today's behaviour) and on ('1'). Real jurist_evidence / url_tools / artificer / memory_agent / daily_tools with
requests replaced by recorded responses (no network); replays of her 13-27 Oct refused, walled and empty
fetches from Test/fixtures/web_refusal_facts_20261027.json."""
import base64
import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

import artificer
import jurist_evidence as evidence
import memory_agent
import url_tools
import web_refusal_facts as wrf
import replay_web_refusal_facts as replay

SW = 'ASTRA_WEB_REFUSAL_FACTS'
OFF = [None, '0', '', 'true', 'on', '2']
FX = replay.load()['calls']
ROOT = Path(__file__).resolve().parent.parent


def setsw(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(SW, raising=False)
    else:
        monkeypatch.setenv(SW, value)


def rec(status=200, body='', content_type='text/html', **headers):
    return {'status': status, 'headers': {'Content-Type': content_type, **headers},
            'body_b64': base64.b64encode(body.encode() if isinstance(body, str) else body).decode()}


def fetch(record, url='https://site.example/page'):
    with replay.recorded(record, url):
        return evidence.fetch_page(url)


def read(record, url='https://site.example/page'):
    with replay.recorded(record, url):
        return url_tools.read_url(url)


AKAMAI = ('<HTML><HEAD><TITLE>Access Denied</TITLE></HEAD><BODY><H1>Access Denied</H1>You don\'t have permission '
          'to access "http&#58;&#47;&#47;www&#46;hhs&#46;gov&#47;x" on this server.<P>Reference&#32;&#35;18&#46;'
          'c89b3e17&#46;1793091650&#46;4a6b0b1</BODY></HTML>')
ARTICLE = '<html><body><p>' + 'A real article paragraph about interoception and vagal tone. ' * 40 + '</p></body></html>'


# ---------------------------------------------------------------- the switch

@pytest.mark.parametrize('value', OFF)
def test_switch_only_one_turns_it_on(monkeypatch, value):
    setsw(monkeypatch, value)
    assert wrf.on() is False


def test_switch_one_is_on(monkeypatch):
    setsw(monkeypatch, '1')
    assert wrf.on() is True


# ---------------------------------------------------------------- refusals as facts

@pytest.mark.parametrize('value', OFF)
def test_off_403_still_raises_the_same_http_error(monkeypatch, value):
    setsw(monkeypatch, value)
    with pytest.raises(requests.HTTPError, match='403 Client Error: Forbidden for url'):
        fetch(rec(403, AKAMAI))


def test_on_403_names_site_status_akamai_reference_and_routes(monkeypatch):
    setsw(monkeypatch, '1')
    r = fetch(rec(403, AKAMAI), 'https://www.hhs.gov/x')
    assert r['status'] == 'refused' and r['http_status'] == 403 and r['host'] == 'www.hhs.gov'
    assert 'text' not in r
    with pytest.raises(ValueError) as e:
        read(rec(403, AKAMAI), 'https://www.hhs.gov/x')
    msg = str(e.value)
    assert msg.startswith('URL was not read: www.hhs.gov refused the request: HTTP 403 Forbidden.')
    assert "'Access Denied' page from Akamai" in msg and '#18.c89b3e17.1793091650.4a6b0b1' in msg
    assert 'Nothing from the page was read.' in msg
    for route in ('eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi', 'ebi.ac.uk/europepmc/webservices/rest/search',
                  'api.crossref.org/works?query='):
        assert route in msg


def test_on_cloudflare_403_names_cloudflare_and_ray(monkeypatch):
    setsw(monkeypatch, '1')
    r = fetch(rec(403, 'There was a problem providing the content you requested', Server='cloudflare',
                  **{'CF-RAY': 'abc123-IAD'}), 'https://www.sciencedirect.com/science/article/pii/S1364661316301048')
    assert 'Cloudflare' in r['error'] and 'cf-ray abc123-IAD' in r['error']
    assert 'https://api.crossref.org/works?filter=alternative-id:S1364661316301048&rows=1' in r['error']


def test_on_cloudflare_challenge_is_called_a_browser_check(monkeypatch):
    setsw(monkeypatch, '1')
    r = fetch(rec(403, 'Just a moment...', Server='cloudflare', **{'cf-mitigated': 'challenge'}))
    assert 'a Cloudflare challenge (a browser check)' in r['error']


def test_on_429_reports_retry_after_and_401_reports_login(monkeypatch):
    setsw(monkeypatch, '1')
    r = fetch(rec(429, '', **{'Retry-After': '120'}))
    assert 'HTTP 429 Too Many Requests' in r['error'] and 'Retry-After: 120' in r['error']
    r = fetch(rec(401, '', **{'WWW-Authenticate': 'Basic realm="x"'}))
    assert 'HTTP 401 Unauthorized' in r['error'] and 'requires a login (Basic authentication)' in r['error']


def test_on_403_without_markers_says_no_reason_given(monkeypatch):
    setsw(monkeypatch, '1')
    assert 'The response gave no reason.' in fetch(rec(403, ''))['error']


@pytest.mark.parametrize('value', OFF + ['1'])
def test_404_is_not_a_refusal_and_is_unchanged(monkeypatch, value):
    setsw(monkeypatch, value)
    with pytest.raises(requests.HTTPError, match='404 Client Error'):
        fetch(rec(404, 'nope'))


def test_refusal_text_is_facts_not_her_voice(monkeypatch):
    setsw(monkeypatch, '1')
    for r in (fetch(rec(403, AKAMAI)), fetch(rec(203, 'Cookies must be enabled. Enable cookies and reload.'))):
        assert not re.search(r'\b(I|me|my|I\'m|feel|want|should|try)\b', r['error'].split(' Public routes')[0])


# ---------------------------------------------------------------- walls and empty pages

COOKIE = ('<html><body>pubmed.ncbi.nlm.nih.gov Cookies must be enabled Enable cookies for pubmed.ncbi.nlm.nih.gov '
          'and reload this page to continue. HHS Vulnerability Disclosure</body></html>')


@pytest.mark.parametrize('value', OFF)
def test_off_cookie_wall_and_empty_page_still_read(monkeypatch, value):
    setsw(monkeypatch, value)
    assert fetch(rec(203, COOKIE))['status'] == 'read'
    assert fetch(rec(200, '<html><script>x()</script></html>'))['text'] == ''


def test_on_cookie_wall_is_blocked_with_what_it_said_and_pmid_routes(monkeypatch):
    setsw(monkeypatch, '1')
    r = fetch(rec(203, COOKIE), 'https://pubmed.ncbi.nlm.nih.gov/723861/')
    assert r['status'] == 'blocked' and r['reason'] == 'cookie wall' and r['http_status'] == 203
    assert 'Cookies must be enabled' in r['error']
    assert 'efetch.fcgi?db=pubmed&id=723861&rettype=abstract&retmode=text' in r['error']
    assert 'EXT_ID:723861' in r['error']


def test_on_empty_page_is_blocked_with_character_count_and_oembed(monkeypatch):
    setsw(monkeypatch, '1')
    r = fetch(rec(200, '<html><script>x()</script></html>'), 'https://www.youtube.com/watch?v=0sa1KgTuahA')
    assert r['status'] == 'blocked' and r['reason'] == 'no readable text'
    assert '0 characters of text' in r['error']
    assert 'https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v=0sa1KgTuahA&format=json' in r['error']


@pytest.mark.parametrize('phrase', ['Please sign in to continue', 'Checking your browser before accessing',
                                    'Verify you are human'])
def test_on_short_login_or_check_pages_are_blocked(monkeypatch, phrase):
    setsw(monkeypatch, '1')
    assert fetch(rec(200, f'<html><body>{phrase}. ' + 'x ' * 50 + '</body></html>'))['status'] == 'blocked'


def test_on_long_article_that_mentions_cookies_is_still_read(monkeypatch):
    setsw(monkeypatch, '1')
    r = fetch(rec(200, ARTICLE + '<p>This site uses cookies. Enable cookies for the best experience.</p>'))
    assert r['status'] == 'read' and 'vagal tone' in r['text']


def test_build_pack_does_not_count_a_wall_as_a_read_source(monkeypatch):
    setsw(monkeypatch, '1')
    with replay.recorded(rec(203, COOKIE), 'https://pubmed.ncbi.nlm.nih.gov/723861/'):
        pack = evidence.build_pack('claim', 'q', [{'href': 'https://pubmed.ncbi.nlm.nih.gov/723861/'}])
    src = pack.payload['sources'][0]
    assert src['status'] == 'blocked' and 'passages' not in src and 'cookie wall' in src['error']


# ---------------------------------------------------------------- JSON and XML

@pytest.mark.parametrize('ctype', ['application/json', 'text/xml', 'application/xml', 'application/vnd.api+json',
                                   'application/atom+xml', 'image/svg+xml'])
def test_json_xml_unsupported_off_read_on_as_their_own_text(monkeypatch, ctype):
    body = '{"status":"ok","message":{"title":["Interoception"]}}' if 'json' in ctype else \
        '<?xml version="1.0"?><PubmedArticle><ArticleTitle>Interoception</ArticleTitle></PubmedArticle>'
    setsw(monkeypatch, None)
    assert fetch(rec(200, body, ctype))['status'] == 'unsupported_content'
    setsw(monkeypatch, '1')
    r = fetch(rec(200, body, ctype))
    assert r['status'] == 'read' and r['text'] == body and r['links'] == []


def test_short_json_answer_is_not_called_empty(monkeypatch):
    setsw(monkeypatch, '1')
    assert fetch(rec(200, '{"count":0}', 'application/json'))['status'] == 'read'


@pytest.mark.parametrize('value', OFF + ['1'])
def test_pdf_still_unsupported(monkeypatch, value):
    setsw(monkeypatch, value)
    assert fetch(rec(200, '%PDF', 'application/pdf'))['status'] == 'unsupported_content'


# ---------------------------------------------------------------- images

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24"><circle cx="12" cy="12" r="10" fill="#fc3"/></svg>'


def test_image_headers_none_off_browser_like_on(monkeypatch):
    for value, expect in ((None, None), ('0', None), ('1', wrf.IMAGE_HEADERS)):
        setsw(monkeypatch, value)
        seen = []
        with replay.recorded(rec(200, PNG, 'image/png'), 'https://img.example/a.png', seen):
            assert url_tools.image_bytes('https://img.example/a.png')['bytes'] == PNG
        assert seen == [expect]
    assert wrf.IMAGE_HEADERS['User-Agent'].startswith('Mozilla/5.0') and 'image/' in wrf.IMAGE_HEADERS['Accept']


def test_image_403_on_is_a_fact(monkeypatch):
    setsw(monkeypatch, '0')
    with replay.recorded(rec(403, AKAMAI), 'https://www.hhs.gov/x'), pytest.raises(ValueError, match=r'^Image was not fetched: 403 Client Error'):
        url_tools.inspect_image('https://www.hhs.gov/x', 'q', replay.Brain)
    setsw(monkeypatch, '1')
    with replay.recorded(rec(403, AKAMAI), 'https://www.hhs.gov/x'), pytest.raises(ValueError) as e:
        url_tools.inspect_image('https://www.hhs.gov/x', 'q', replay.Brain)
    assert str(e.value).startswith('Image was not fetched: www.hhs.gov refused the request: HTTP 403 Forbidden.')


def test_svg_off_unchanged(monkeypatch):
    setsw(monkeypatch, None)
    monkeypatch.delenv('ASTRA_SOLO_EDIT_ROOM', raising=False)
    with replay.recorded(rec(200, SVG, 'image/svg+xml'), 'https://img.example/a.svg'), \
            pytest.raises(Exception, match='cannot identify image file'):
        url_tools.inspect_image('https://img.example/a.svg', 'q', replay.Brain)
    monkeypatch.setenv('ASTRA_SOLO_EDIT_ROOM', '1')
    with replay.recorded(rec(200, SVG, 'image/svg+xml'), 'https://img.example/a.svg'), \
            pytest.raises(ValueError, match='SVG'):
        url_tools.inspect_image('https://img.example/a.svg', 'q', replay.Brain)


@pytest.mark.parametrize('room', [None, '1'])
def test_svg_on_is_rasterised_and_inspected(monkeypatch, room):
    pytest.importorskip('resvg_py')
    setsw(monkeypatch, '1')
    if room:
        monkeypatch.setenv('ASTRA_SOLO_EDIT_ROOM', room)
    with replay.recorded(rec(200, SVG, 'image/svg+xml'), 'https://img.example/a.svg'):
        r = url_tools.inspect_image('https://img.example/a.svg', 'q', replay.Brain)
    assert r['description'].startswith('fixture observation') and r['image_sha256'] == __import__('hashlib').sha256(SVG).hexdigest()


def test_svg_on_without_resvg_falls_back_to_todays_messages(monkeypatch):
    setsw(monkeypatch, '1')
    monkeypatch.setitem(sys.modules, 'resvg_py', None)
    assert wrf.svg_to_png(SVG) is None
    monkeypatch.setenv('ASTRA_SOLO_EDIT_ROOM', '1')
    with replay.recorded(rec(200, SVG, 'image/svg+xml'), 'https://img.example/a.svg'), pytest.raises(ValueError, match='SVG'):
        url_tools.inspect_image('https://img.example/a.svg', 'q', replay.Brain)


def test_svg_raster_has_white_not_black_background():
    pytest.importorskip('resvg_py')
    from PIL import Image
    import io
    with Image.open(io.BytesIO(wrf.svg_to_png(SVG))) as im:
        assert im.convert('RGB').getpixel((0, 0)) == (255, 255, 255)
        assert im.width == wrf.SVG_WIDTH


# ---------------------------------------------------------------- quiet-time web cap

@pytest.mark.parametrize('value', OFF)
def test_off_daily_web_cap_unchanged(monkeypatch, value):
    setsw(monkeypatch, value)
    monkeypatch.setenv('ASTRA_SOLO_WEB_DAILY', '2')
    monkeypatch.setitem(memory_agent._SOLO_WEB, 'day', '')
    assert [memory_agent._solo_web_take() for _ in range(3)] == [True, True, False]
    assert memory_agent._solo_web_left() == 0


def test_on_no_daily_web_cap(monkeypatch):
    setsw(monkeypatch, '1')
    monkeypatch.setenv('ASTRA_SOLO_WEB_DAILY', '0')
    monkeypatch.setitem(memory_agent._SOLO_WEB, 'day', '')
    assert all(memory_agent._solo_web_take() for _ in range(500))
    assert memory_agent._solo_web_left() > 0


# ---------------------------------------------------------------- schema line

def _read_url_description(value):
    env = {k: v for k, v in os.environ.items() if k != SW}
    if value is not None:
        env[SW] = value
    out = subprocess.run([sys.executable, '-c', 'import json,daily_tools;print(json.dumps([t["function"]["description"] '
                          'for t in daily_tools.SCHEMA if t["function"]["name"]=="read_url"]))'],
                         cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_schema_line_only_with_switch_on():
    off = _read_url_description(None)
    assert off == _read_url_description('0') and len(off) == 1 and wrf.READ_URL_SCHEMA_LINE not in off[0]
    on = _read_url_description('1')
    assert on == [off[0] + wrf.READ_URL_SCHEMA_LINE]


# ---------------------------------------------------------------- research (dream) pages

class _Resp(SimpleNamespace):
    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'{self.status_code} Client Error: Forbidden for url: {self.url}', response=self)


def _research(monkeypatch, pages):
    art = artificer.Artificer.__new__(artificer.Artificer)
    monkeypatch.setattr(artificer.Artificer, '_ddgs_text', lambda self, q, n: [
        {'title': f't{i}', 'href': u, 'body': 'snippet'} for i, u in enumerate(pages)], raising=False)
    monkeypatch.setattr(requests, 'get', lambda url, **kw: pages[url])
    return art.web_research('vagal tone interoception')


PAGES = {'https://www.sciencedirect.com/science/article/pii/S1': _Resp(
             status_code=403, url='https://www.sciencedirect.com/science/article/pii/S1', text='blocked',
             headers={'Content-Type': 'text/html', 'Server': 'cloudflare', 'CF-RAY': 'r1'}),
         'https://pubmed.ncbi.nlm.nih.gov/723861/': _Resp(
             status_code=203, url='https://pubmed.ncbi.nlm.nih.gov/723861/', text=COOKIE,
             headers={'Content-Type': 'text/html'})}


@pytest.mark.parametrize('value', OFF)
def test_off_research_drops_unread_pages_silently(monkeypatch, value):
    setsw(monkeypatch, value)
    out = _research(monkeypatch, PAGES)
    assert 'NOT READ' not in out and 'FULL PAGE CONTENT' in out   # the 153-char cookie wall counted as content


def test_on_research_names_pages_that_refused_and_why(monkeypatch):
    setsw(monkeypatch, '1')
    out = _research(monkeypatch, PAGES)
    assert '--- RESULT PAGES NOT READ ---' in out and 'FULL PAGE CONTENT' not in out
    assert 'https://www.sciencedirect.com/science/article/pii/S1 -- HTTP 403 Forbidden. The refusal came from Cloudflare' in out
    assert 'https://pubmed.ncbi.nlm.nih.gov/723861/ -- cookie wall' in out
    assert 'eutils.ncbi.nlm.nih.gov' in out and 'api.crossref.org' in out


def test_on_research_keeps_read_pages(monkeypatch):
    setsw(monkeypatch, '1')
    pages = {'https://a.example/x': _Resp(status_code=200, url='https://a.example/x', text=ARTICLE,
                                          headers={'Content-Type': 'text/html'})}
    out = _research(monkeypatch, pages)
    assert '=== SOURCE: https://a.example/x ===' in out and 'NOT READ' not in out


# ---------------------------------------------------------------- routes

def test_routes_fill_in_ids_from_the_url():
    r = wrf.routes('https://www.taylorfrancis.com/books/mono/10.4324/9781315757421/structural-equation-modeling')
    assert r[0].endswith('https://api.crossref.org/works/10.4324/9781315757421')
    assert 'efetch' in ' '.join(wrf.routes('https://www.ncbi.nlm.nih.gov/pubmed/123'))
    assert wrf.routes('https://youtu.be/0sa1KgTuahA')[0].endswith('watch?v=0sa1KgTuahA&format=json')


# ---------------------------------------------------------------- replay of her real calls

def _norm(s):
    return re.sub(r'0x[0-9A-Fa-f]+', '0x?', str(s))


@pytest.mark.parametrize('call', FX, ids=[f"{c['turn']}-{c['i']}" for c in FX])
def test_replay_off_gives_what_she_saw(monkeypatch, call):
    monkeypatch.delenv('ASTRA_SOLO_EDIT_ROOM', raising=False)
    out, _ = replay.run(call, '0')
    if call.get('journal_error'):
        assert _norm(out.split(': ', 1)[1]) == _norm(call['journal_error'])
    else:
        assert out.startswith('read:') and call['journal_status'] == 'read'
        assert (call['journal_text'] or '')[:100] in out


@pytest.mark.parametrize('call', FX, ids=[f"{c['turn']}-{c['i']}" for c in FX])
def test_replay_on_no_wall_or_refusal_is_called_read(monkeypatch, call):
    out, seen = replay.run(call, '1')
    url = call['url']
    if call['response']['status'] in wrf.REFUSAL_STATUSES:
        assert f"{wrf.host(url)} refused the request: HTTP {call['response']['status']}" in out
    elif 'pubmed' in url:
        assert 'cookie wall (HTTP 203)' in out and 'id=723861' in out
    elif 'youtube' in url:
        assert '0 characters of text' in out and 'oembed' in out
    elif call['tool'] == 'read_url':          # the SVG, as XML text
        assert out.startswith('read: image/svg+xml')
    elif importlib.util.find_spec('resvg_py'):
        assert out.startswith('inspected:')
    if call['tool'] == 'inspect_url_image':
        assert seen and seen[0] == wrf.IMAGE_HEADERS
