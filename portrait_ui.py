"""portrait_ui.py -- the portrait and its consent status on the People page (build 80, layered on build 78's theme).

Routes (local operator only, exactly like people_api):
  GET  /api/people/portraits                      {mode, people: {<person_id or name>: {status, label, has_portrait}}}
  GET  /api/people/<identity>/portrait            the portrait JPEG (404 when none)
  GET  /api/people/<identity>/portrait/status     status + the last few ledger rows (her exact question, their exact answer)
  POST /api/people/<identity>/portrait/delete     the operator deletes it (recorded as a withdrawal, source "operator")
The /people HTML gets static/css/astra_portrait.css and static/js/astra_portrait.js attached by an after_request, only
when ASTRA_PORTRAIT_CONSENT is on or shadow.  With the switch off app.py never imports this module and nothing changes.
The page's own script is not edited: astra_portrait.js wraps its global refresh() and show().
"""
from __future__ import annotations

import os
from urllib.parse import urlparse

from flask import Blueprint, Response, jsonify, request

import consent_core as core
import portrait_consent as pc

VERSION = "80"
blueprint = Blueprint("portrait_consent", __name__)


@blueprint.before_request
def _local_operator_only():
    if request.remote_addr not in ("127.0.0.1", "::1", None):
        return jsonify(error="The portrait page is available on this computer only."), 403
    origin = request.headers.get("Origin")
    if origin and urlparse(origin).netloc != request.host:
        return jsonify(error="Use the People page on this Astra instance."), 403
    if not pc.on():
        return jsonify(error="Portrait consent is switched off."), 404
    return None


@blueprint.errorhandler(ValueError)
def _invalid(error):
    return jsonify(error=str(error)), 400


def _people_rows():
    import people_folders as pf  # noqa: PLC0415
    book = pf.load_store()
    out = {}
    for fid, slot in pf.plan(book).items():
        entry = book.get(slot["key"]) or {}
        if str(entry.get("kind") or "person") in ("agent", "system", "self"):
            continue
        out[str(entry.get("person_id") or slot["key"])] = slot["key"]
    return out


@blueprint.get("/api/people/portraits")
def portraits():
    rows = {}
    for ident, name in _people_rows().items():
        s = pc.status(name)
        rows[ident] = {"name": name, "status": s.get("status"), "label": s.get("label"), "has_portrait": bool(s.get("has_portrait"))}
    return jsonify(mode=pc.mode(), people=rows)


@blueprint.get("/api/people/<identity>/portrait")
def portrait(identity):
    p = core.find_person(_name_for(identity))
    path = pc.portrait_path(p) if p else ""
    if not p or not os.path.isfile(path):
        return jsonify(error="No portrait."), 404
    try:
        with open(path, "rb") as fh:       # bytes, not send_file: no handle stays open, so a delete can never be blocked by a viewer
            raw = fh.read()
    except OSError:
        return jsonify(error="No portrait."), 404
    resp = Response(raw, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@blueprint.get("/api/people/<identity>/portrait/status")
def portrait_status(identity):
    s = pc.status(_name_for(identity))
    if not s.get("known"):
        return jsonify(error="Person is unknown."), 404
    return jsonify(s)


@blueprint.post("/api/people/<identity>/portrait/delete")
def portrait_delete(identity):
    res = pc.operator_delete(_name_for(identity))
    return jsonify(res)


def _name_for(identity):
    """The page addresses people by person_id (or name); the ledger by name."""
    ident = str(identity or "")
    rows = _people_rows()
    return rows.get(ident, ident)


_CSS = '<link rel="stylesheet" href="/static/css/astra_portrait.css?v=%s" data-astra-portrait="1">' % VERSION
_JS = '<script defer src="/static/js/astra_portrait.js?v=%s" data-astra-portrait="1"></script>' % VERSION


def attach(html: str) -> str:
    """The /people page with the portrait panel attached.  Idempotent."""
    if 'data-astra-portrait="1"' in html:
        return html
    low = html.lower()
    i = low.find("</head>")
    html = (html[:i] + _CSS + html[i:]) if i >= 0 else (_CSS + html)
    low = html.lower()
    j = low.rfind("</body>")
    return (html[:j] + _JS + html[j:]) if j >= 0 else (html + _JS)


def install(app, log=None):
    app.register_blueprint(blueprint)

    @app.after_request
    def _astra_portrait_page(resp):  # noqa: ANN001, ANN202
        try:
            if (request.path.rstrip("/") != "/people" or resp.status_code != 200 or resp.mimetype != "text/html"
                    or resp.direct_passthrough or resp.is_streamed or not pc.on()):
                return resp
            body = resp.get_data(as_text=True)
            out = attach(body)
            if out != body:
                resp.set_data(out)
        except Exception as e:  # noqa: BLE001 -- a panel must never break the page
            if log is not None:
                try:
                    log.warn(f"[PORTRAIT_UI] skipped: {type(e).__name__}: {e}")
                except Exception:  # noqa: BLE001
                    pass
        return resp

    if log is not None:
        try:
            log.info("[PORTRAIT_UI] on (build %s, mode %s)" % (VERSION, pc.mode()))
        except Exception:  # noqa: BLE001
            pass
    return _astra_portrait_page
