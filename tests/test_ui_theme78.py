"""Build 78: ASTRA_UI_THEME. Run: python -m pytest tests/test_ui_theme78.py (from the staged folder)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from flask import Flask, Response, jsonify, send_file
import ui_theme

PAGE = '<!DOCTYPE html>\n<html lang="en">\n<head><title>t</title><style>:root{--bg:#000}</style></head><body><div id="x"></div></body></html>'


import tempfile
_HTML_FILE = os.path.join(tempfile.mkdtemp(), "plain.html")
with open(_HTML_FILE, "w", newline="") as _f:   # no \r\n translation on Windows: the test compares bytes with PAGE
    _f.write(PAGE)


def _app(themed):
    app = Flask(__name__)
    app.add_url_rule("/", "i", lambda: Response(PAGE, mimetype="text/html"))
    app.add_url_rule("/vessel", "v", lambda: Response(PAGE, mimetype="text/html"))
    app.add_url_rule("/api/x", "j", lambda: jsonify(a=1))
    app.add_url_rule("/stream", "s", lambda: Response((c for c in ["data: 1\n\n"]), mimetype="text/html"))
    app.add_url_rule("/missing", "m", lambda: Response(PAGE, status=404, mimetype="text/html"))
    app.add_url_rule("/file", "f", lambda: send_file(_HTML_FILE, mimetype="text/html"))
    if themed:
        ui_theme.install(app)
    return app


def test_off_is_byte_identical():
    c = _app(False).test_client()
    assert c.get("/").get_data(as_text=True) == PAGE


def test_on_adds_class_page_and_tags_before_head_close():
    out = _app(True).test_client().get("/").get_data(as_text=True)
    assert '<html lang="en" class="astra-theme" data-astra-page="chat">' in out
    assert out.index("astra_theme.css") < out.index("</head>") and out.index("<style>") < out.index("astra_theme.css")
    assert out.count('data-astra-theme="1"') == 2
    assert '<div id="x"></div>' in out


def test_on_page_names_and_existing_class_kept():
    out = _app(True).test_client().get("/vessel").get_data(as_text=True)
    assert 'data-astra-page="vessel"' in out
    assert ui_theme.theme_html('<html class="mode-room"><head></head></html>', "vessel").startswith('<html class="mode-room astra-theme" data-astra-page="vessel">')


def test_idempotent():
    once = ui_theme.theme_html(PAGE, "chat")
    assert ui_theme.theme_html(once, "chat") == once


def test_untouched_responses():
    c = _app(True).test_client()
    assert c.get("/api/x").get_json() == {"a": 1}
    assert "astra_theme" not in c.get("/stream").get_data(as_text=True)
    assert "astra_theme" not in c.get("/missing").get_data(as_text=True)
    r = c.get("/file"); assert r.get_data(as_text=True) == PAGE; r.close()


def test_no_head_no_body_page():
    html = '<!doctype html><html lang="en"><meta charset="utf-8"><title>m</title>\n<style>a{}</style><a href="/">x</a>'
    out = ui_theme.theme_html(html, "memories")
    assert out.index("</style>") < out.index("astra_theme.css") < out.index('<a href="/">')


def test_page_name():
    assert [ui_theme.page_name(p) for p in ("/", "/people", "/omega/paper.html", "/omega/glassmind", "/peoplex", "/vessel")] == \
           ["chat", "people", "paper", "glassmind", "other", "vessel"]


def test_nav_routes_list_only_real_pages():
    app = _app(True)
    app.add_url_rule("/people", "p", lambda: Response(PAGE, mimetype="text/html"))
    app.add_url_rule("/rules", "r", lambda: Response(PAGE, mimetype="text/html"))
    app.add_url_rule("/other", "o", lambda: Response(PAGE, mimetype="text/html"))
    out = app.test_client().get("/people").get_data(as_text=True)
    assert 'data-astra-routes="/people,/rules"' in out          # /making etc. are absent, so not offered
    assert "/other" not in out


def test_nav_routes_attribute_absent_when_not_given_and_off_has_none():
    assert "data-astra-routes" not in ui_theme.theme_html(PAGE, "chat")
    assert "data-astra-routes=\"\"" in ui_theme.theme_html(PAGE, "chat", ())
    assert "astra-routes" not in _app(False).test_client().get("/").get_data(as_text=True)
