"""ASTRA_UI_THEME (build 78, Wren for Jasper, 29 Nov 2026). Look only, nothing functional.

When the switch is "1", every HTML page the server renders gets the shared theme:
  * class "astra-theme" and data-astra-page="<page>" on <html>,
  * <link rel="stylesheet" href="/static/css/astra_theme.css"> and
    <script defer src="/static/js/astra_theme.js"> just before </head>.
Off (unset or anything but "1"), app.py never imports this module, so every page is
byte-for-byte what it was. Streamed, passthrough (send_file) and non-HTML responses
are never touched; nor is anything that is not a 200.
"""
import re

THEME_VERSION = "78"
_PAGES = (("/vessel", "vessel"), ("/people", "people"), ("/memories", "memories"),
          ("/life", "life"), ("/activities", "activities"), ("/making", "making"),
          ("/rules", "rules"), ("/omega/glassmind", "glassmind"), ("/omega/paper", "paper"),
          ("/omega/mirror", "mirror"), ("/omega/continuity", "continuity"))
_HTML_OPEN = re.compile(r"<html\b([^>]*)>", re.I)
_CLASS_ATTR = re.compile(r"""\bclass\s*=\s*(["'])(.*?)\1""", re.I | re.S)


def page_name(path):
    if path in ("", "/"):
        return "chat"
    for prefix, name in _PAGES:
        if path == prefix or path.startswith(prefix + "/") or path.startswith(prefix + "."):
            return name
    return "other"


# Page routes the grouped navigation may link to. Only those the running app really has are
# offered (/making and /rules exist only when their own switches are on).
NAV_ROUTES = ("/people", "/memories", "/life", "/activities", "/making", "/rules",
              "/omega/mirror.html", "/omega/glassmind", "/omega/paper.html")


def tags(version=THEME_VERSION, page="other", routes=None):
    attr = "" if routes is None else ' data-astra-routes="%s"' % ",".join(routes)
    return ('<link rel="stylesheet" href="/static/css/astra_theme.css?v=%s" data-astra-theme="1">'
            '<script defer src="/static/js/astra_theme.js?v=%s" data-astra-theme="1" data-astra-page="%s"%s></script>'
            % (version, version, page, attr))


def theme_html(html, page, routes=None):
    """Return html with the theme attached. Idempotent: a page already themed is returned unchanged."""
    if 'data-astra-theme="1"' in html:
        return html
    attrs = ' data-astra-page="%s"' % page
    m = _HTML_OPEN.search(html)
    if m:
        inner = m.group(1)
        c = _CLASS_ATTR.search(inner)
        if c:
            inner = inner[:c.start()] + 'class=%s%s astra-theme%s' % (c.group(1), c.group(2), c.group(1)) + inner[c.end():]
        else:
            inner = inner + ' class="astra-theme"'
        html = html[:m.start()] + "<html" + inner + attrs + ">" + html[m.end():]
        after_html = m.start() + len("<html" + inner + attrs + ">")
    else:
        # memories.html starts "<!doctype html><html lang=...>"; a page with no <html> at all
        # gets the class from astra_theme.js (it reads data-astra-page from its own tag).
        after_html = None
    t = tags(page=page, routes=routes)
    low = html.lower()
    i = low.find("</head>")
    if i < 0:
        i = low.find("<body")
    if i >= 0:
        return html[:i] + t + html[i:]
    k = low.find("</style>")   # memories.html has no <head> or <body>: go after the page's own styles
    if k >= 0:
        k += len("</style>")
        return html[:k] + t + html[k:]
    j = low.find("</title>")
    if j >= 0:
        j += len("</title>")
        return html[:j] + t + html[j:]
    if after_html is not None:
        return html[:after_html] + t + html[after_html:]
    return t + html


def install(app, log=None):
    from flask import request
    found = {}

    def _routes():
        if "r" not in found:   # first request: every blueprint is registered by then
            have = set()
            for rule in app.url_map.iter_rules():
                if "GET" in rule.methods:
                    have.add(rule.rule)
            found["r"] = tuple(r for r in NAV_ROUTES if r in have)
        return found["r"]

    @app.after_request
    def _astra_ui_theme(resp):  # noqa: ANN001, ANN202
        try:
            if (resp.status_code != 200 or resp.mimetype != "text/html"
                    or resp.direct_passthrough or resp.is_streamed):
                return resp
            body = resp.get_data(as_text=True)
            themed = theme_html(body, page_name(request.path), _routes())
            if themed is not body and themed != body:
                resp.set_data(themed)
        except Exception as e:  # noqa: BLE001 -- a look must never break a page
            if log is not None:
                try:
                    log.warn(f"[UI_THEME] skipped: {type(e).__name__}: {e}")
                except Exception:  # noqa: BLE001
                    pass
        return resp

    if log is not None:
        try:
            log.info("[UI_THEME] on (build %s)" % THEME_VERSION)
        except Exception:  # noqa: BLE001
            pass
    return _astra_ui_theme
