"""ASTRA_WEB_REFUSAL_FACTS (Wren, 27 Oct 2026; Jasper approved building it 08:41 GMT; default off).

One switch, '1' turns it on; unset or anything else = today's behaviour exactly. What it changes (from the
13-27 Oct turn_journal web receipts):

1. A page that refuses the request (HTTP 401, 403, 429) is reported as a fact: which site refused, the
   status, and why when the response says (an Akamai or Cloudflare block page, a Retry-After time, a login
   requirement), plus public routes that exist for the same kind of material (NCBI E-utilities, Europe PMC
   REST, Crossref API, YouTube oEmbed), filled in with the page's own PMID, DOI or PII when the URL has one.
   Each route is an ordinary URL that read_url opens.
2. A page that comes back as a cookie wall, a login wall, a browser check, or with no readable text is
   marked 'blocked' (not read) instead of 'read'. The 26 Oct PubMed cookie wall and the 27 Oct blank
   YouTube page were both recorded as read.
3. Image fetches send a browser User-Agent and image Accept header (they sent none).
4. read_url / fetch_page also read JSON and XML (application/json, application/xml, text/xml, +json,
   +xml), returned as their own text, so the API routes above can be read.
5. SVG images are rasterised to PNG with resvg_py for inspect_url_image (when resvg_py is installed;
   without it the ASTRA_SOLO_EDIT_ROOM / Pillow behaviour stands).
6. Research page fetches (artificer.web_research, used by dream research) name the result pages that were
   not read and the reason, instead of dropping them silently.
7. The ASTRA_SOLO_WEB_DAILY quiet-time cap on web_search / read_url does not apply.

Nothing here writes her wants, reasons, feelings or choices; every text is a fact about a response.
"""
import html
import os
import re
from urllib.parse import quote, urlsplit

SWITCH = 'ASTRA_WEB_REFUSAL_FACTS'
REFUSAL_STATUSES = (401, 403, 429)
EMPTY_CHARS = 80            # same floor build_pack uses for insufficient_text
WALL_MAX_CHARS = 1500       # wall phrases only count on a page this short; long pages that mention cookies are pages
SVG_WIDTH = 1024

BROWSER_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')
IMAGE_HEADERS = {'User-Agent': BROWSER_UA,
                 'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
                 'Accept-Language': 'en-GB,en;q=0.9'}
TEXT_TYPES = ('application/json', 'application/xml', 'text/xml')

READ_URL_SCHEMA_LINE = (' Also reads JSON and XML (public APIs). A page that refuses the request or shows only a'
                        ' wall is reported as not read, with the reason the response gave.')

_STATUS_NAMES = {401: 'Unauthorized', 403: 'Forbidden', 429: 'Too Many Requests'}

_WALLS = (
    ('cookie wall', re.compile(r'cookies? (must|need to) be enabled|enable cookies|cookies are (disabled|required)', re.I)),
    ('browser check', re.compile(r'just a moment\.\.\.|checking (if the site connection is secure|your browser)|'
                                 r'verify (that )?you are (a )?human|are you a robot|captcha|enable javascript and cookies', re.I)),
    ('login wall', re.compile(r'(sign|log) ?in to (continue|view|read|access)|please (sign|log) ?in\b|'
                              r'you must be logged in', re.I)),
    ('access-denied page', re.compile(r"access denied|you don't have permission to access", re.I)),
)


def on():
    return os.environ.get(SWITCH, '').strip() == '1'


def host(url):
    try:
        return urlsplit(str(url)).hostname or str(url)
    except ValueError:
        return str(url)


def accepts(content_type):
    """JSON / XML content types fetch_page reads as text when the switch is on."""
    ct = (content_type or '').lower()
    return ct in TEXT_TYPES or ct.endswith('+json') or ct.endswith('+xml')


def _header(headers, name):
    try:
        return str((headers or {}).get(name) or '')
    except Exception:  # noqa: BLE001
        return ''


def why(status, headers, body):
    """What the response itself says about the refusal; '' when it says nothing."""
    body = html.unescape(str(body or '')[:20000])
    server = _header(headers, 'Server').lower()
    akamai = ('akamai' in server or 'ak_p' in _header(headers, 'Server-Timing') or 'edgesuite.net' in body
              or bool(re.search(r'Reference\s*#\d+\.[0-9a-f]+\.', body)))
    parts = []
    if 'cloudflare' in server or _header(headers, 'CF-RAY'):
        ray = _header(headers, 'CF-RAY')
        kind = 'a Cloudflare challenge (a browser check)' if _header(headers, 'cf-mitigated').lower() == 'challenge' \
            else 'Cloudflare, the service in front of the site'
        parts.append(f'The refusal came from {kind}' + (f' (cf-ray {ray})' if ray else '') + '.')
    elif akamai:
        ref = re.search(r'Reference\s*#([0-9a-f.]+)', body)
        parts.append("The refusal was an 'Access Denied' page from Akamai, the network in front of the site"
                     + (f' (reference #{ref.group(1).rstrip(".")})' if ref else '') + '.')
    if status == 429:
        retry = _header(headers, 'Retry-After')
        parts.append('The site asked for no more requests for now' + (f' (Retry-After: {retry}).' if retry else '.'))
    if status == 401:
        auth = _header(headers, 'WWW-Authenticate')
        parts.append('The page requires a login' + (f' ({auth.split()[0]} authentication).' if auth.strip() else '.'))
    if not parts:
        for label, rx in _WALLS:
            if rx.search(body):
                parts.append(f'The response was {_a(label)}.')
                break
    return ' '.join(parts)


def routes(url):
    """Public routes for the same material; concrete when the URL carries a PMID, DOI, PII or video id."""
    u = str(url or '')
    out = []
    pmid = re.search(r'pubmed\.ncbi\.nlm\.nih\.gov/(\d+)', u) or re.search(r'ncbi\.nlm\.nih\.gov/pubmed/(\d+)', u)
    doi = re.search(r'\b(10\.\d{4,9}/[^\s?#&]+)', u)
    pii = re.search(r'/pii/([A-Z0-9]+)', u, re.I)
    yt = re.search(r'(?:youtube\.com/watch\?(?:[^#]*&)?v=|youtu\.be/)([\w-]{6,})', u)
    if pmid:
        p = pmid.group(1)
        out.append(f'this abstract from NCBI E-utilities: https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id={p}&rettype=abstract&retmode=text')
        out.append(f'its Europe PMC record: https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID:{p}%20AND%20SRC:MED&format=json&resultType=core')
    if doi:
        d = doi.group(1).rstrip('/.')
        parts = d.split('/')
        # a book URL continues past the DOI with a title slug; Crossref DOIs are prefix/suffix
        d = '/'.join(parts[:2]) if len(parts) > 2 and not re.search(r'\d', parts[2]) else d
        out.append(f'this DOI\'s record from Crossref: https://api.crossref.org/works/{quote(d, safe="/.()-_;:")}')
        out.append(f'Europe PMC by DOI: https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI:%22{quote(d, safe="/.")}%22&format=json&resultType=core')
    if pii and not doi:
        out.append(f'this article\'s record from Crossref by its PII: https://api.crossref.org/works?filter=alternative-id:{pii.group(1)}&rows=1')
    if yt:
        out.append(f'this video\'s title and channel from YouTube oEmbed: https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={yt.group(1)}&format=json')
    out.append('PubMed search: https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&term=WORDS&retmode=json '
               '(then efetch.fcgi?db=pubmed&id=PMID&rettype=abstract&retmode=text)')
    out.append('Europe PMC search (abstracts, many full texts): https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=WORDS&format=json&resultType=core')
    out.append('Crossref search (article metadata by title words): https://api.crossref.org/works?query=WORDS&rows=5')
    return out


def _routes_text(url):
    return (' Public routes that exist (read_url opens each; WORDS = search words joined with +): '
            + '; '.join(routes(url)) + '.')


def _a(label):
    return ('an ' if label[:1] in 'aeiou' else 'a ') + label


def refused(url, status, headers=None, body=''):
    """Fetch result for a refused request: not read, with the facts."""
    name = _STATUS_NAMES.get(status, '')
    reason = why(status, headers, body)
    text = (f'{host(url)} refused the request: HTTP {status}{" " + name if name else ""}. '
            + (reason or 'The response gave no reason.') + ' Nothing from the page was read.')
    return {'status': 'refused', 'http_status': status, 'host': host(url), 'final_url': url,
            'reason': reason or None, 'error': text + _routes_text(url)}


def wall(text, content_type='text/html'):
    """'cookie wall' / 'login wall' / ... / 'no readable text' when a fetched page is not the page; else None."""
    t = str(text or '').strip()
    ct = (content_type or '').lower()
    if ct and ct not in ('text/html', 'application/xhtml+xml'):
        return None             # an API's short JSON/XML answer is an answer
    if len(t) < EMPTY_CHARS:
        for label, rx in _WALLS:
            if rx.search(t):
                return label
        return 'no readable text'
    if len(t) <= WALL_MAX_CHARS:
        for label, rx in _WALLS:
            if rx.search(t):
                return label
    return None


def blocked(url, label, text, http_status=None):
    t = re.sub(r'\s+', ' ', str(text or '')).strip()
    if label == 'no readable text':
        said = (f'{host(url)} answered' + (f' (HTTP {http_status})' if http_status else '')
                + f' but the page had {len(t)} characters of text once its markup was removed'
                + (f': "{t}"' if t else '') + '.')
    else:
        said = (f'{host(url)} answered with {_a(label)}' + (f' (HTTP {http_status})' if http_status else '')
                + f', not the page: "{t[:240]}".')
    return {'status': 'blocked', 'http_status': http_status, 'host': host(url), 'final_url': url,
            'reason': label, 'error': said + ' Nothing from the page was read.' + _routes_text(url)}


def short(result):
    """One-line reason for a research list: 'HTTP 403 Forbidden (Cloudflare ...)'."""
    if not isinstance(result, dict):
        return str(result)[:200]
    if result.get('status') == 'refused':
        s = result.get('http_status')
        return f'HTTP {s} {_STATUS_NAMES.get(s, "")}'.strip() + (f'. {result["reason"]}' if result.get('reason') else '')
    if result.get('status') == 'blocked':
        return str(result.get('reason') or 'blocked')
    return str(result.get('error') or result.get('status') or 'not read')[:200]


def http_error_result(url, exc):
    """A requests HTTPError with a 401/403/429 response -> refused(); else None."""
    resp = getattr(exc, 'response', None)
    status = getattr(resp, 'status_code', None)
    if status not in REFUSAL_STATUSES:
        return None
    try:
        body = resp.text[:20000]
    except Exception:  # noqa: BLE001
        body = ''
    return refused(getattr(resp, 'url', None) or url, status, getattr(resp, 'headers', {}), body)


def is_svg(raw, content_type=''):
    head = bytes(raw[:2048]).lstrip().lower()
    return 'svg' in (content_type or '').lower() or head.startswith(b'<svg') or (
        head.startswith(b'<?xml') and b'<svg' in head) or b'<svg' in head[:600]


def svg_to_png(raw):
    """PNG bytes from SVG bytes via resvg_py; None when resvg_py is not installed."""
    try:
        import resvg_py  # noqa: PLC0415
    except ImportError:
        return None
    return bytes(resvg_py.svg_to_bytes(svg_string=bytes(raw).decode('utf-8', 'replace'), width=SVG_WIDTH,
                                         background='#ffffff'))   # transparent -> white, not RGB black


# research fetches: url -> short reason, read by artificer.web_research right after its own fetch
_LAST = {}


def note_research(url, reason):
    if len(_LAST) > 200:
        _LAST.clear()
    _LAST[url] = reason


def take_research(url):
    return _LAST.pop(url, None)
