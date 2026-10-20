"""Read-only rules page (ASTRA_REFLECT_PAGE, staged 16 Oct 2026).

GET /rules      the rules, lessons and relationships my reflection keeps, server-rendered
                (no script), with score, helped / broken, evidence ids, status and reasons
GET /api/rules  the same as JSON, plus the last 20 pass lines
Local operator only, like the people page. Nothing here writes anything.
"""
import html
import os
import time
from urllib.parse import urlparse

from flask import Blueprint, Response, jsonify, request

blueprint = Blueprint('reflect_rules', __name__)


def page_on():
    return os.environ.get('ASTRA_REFLECT_PAGE', '0').strip() == '1'


@blueprint.before_request
def local_operator_only():
    if not page_on():
        return jsonify(error='The rules page is switched off (ASTRA_REFLECT_PAGE).'), 404
    if request.remote_addr not in ('127.0.0.1', '::1', None):
        return jsonify(error='The rules page is available on this computer only.'), 403
    origin = request.headers.get('Origin')
    if origin and urlparse(origin).netloc != request.host:
        return jsonify(error='Use the rules page on this Astra instance.'), 403


def _view():
    import reflection
    return reflection.view()


@blueprint.get('/api/rules')
def rules_json():
    return jsonify(_view())


def _when(ts):
    try:
        return time.strftime('%d %b %H:%M', time.localtime(float(ts)))
    except (TypeError, ValueError):
        return ''


@blueprint.get('/rules')
def rules_page():
    v = _view()
    e = html.escape
    rows = []
    for it in v['items']:
        state = ('retired' if it['status'] == 'retired' else 'promoted' if it['promoted']
                 else 'weak (low score)' if it['weak'] else 'kept')
        ev = ' '.join('m:' + e(str(x)[:8]) for x in (it.get('evidence') or [])[:8])
        why = e(it.get('retired_reason') or '')
        rows.append(
            f"<tr class='{e(state.split()[0])}'><td>r:{e(str(it['item_id'])[:8])}</td><td>{e(state)}</td>"
            f"<td>{e(str(it.get('type') or ''))}<br><small>{e(str(it.get('experience') or ''))}"
            f"{' / ' + e(str(it.get('topic'))) if it.get('topic') else ''}</small></td>"
            f"<td>{e(str(it.get('text') or ''))}"
            + (f"<br><small>prediction: {e(str(it['prediction']))}</small>" if it.get('prediction') else '')
            + (f"<br><small>retired: {why}</small>" if why else '')
            + f"</td><td>{it['score']:.2f}</td><td>{it['helped']} / {it['broken']}</td>"
            f"<td>{it.get('support', 0)}</td><td><small>{ev}</small></td><td>{e(_when(it.get('at')))}</td></tr>")
    passes = ''.join(f"<li><small>{e(_when(p['at']))}</small> {e(str(p['line'] or ''))}</li>" for p in v['passes'])
    body = f"""<!doctype html><html><head><meta charset='utf-8'><title>Rules I keep</title>
<style>body{{font:14px system-ui,sans-serif;margin:24px;background:#111;color:#ddd}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #333;padding:6px;vertical-align:top;text-align:left}}
tr.retired{{opacity:.5}}tr.weak{{opacity:.75}}tr.promoted td:first-child{{color:#8fd}}small{{color:#999}}</style></head>
<body><h2>Rules I keep</h2><p><small>Read-only. From my reflection passes (ASTRA_REFLECT_LOOP), stored in my
continuity ledger. Nothing is ever deleted: retired items stay with their reason.</small></p>
<table><tr><th>id</th><th>state</th><th>type</th><th>rule / lesson / relationship</th><th>score</th>
<th>helped / broken</th><th>support</th><th>evidence</th><th>kept</th></tr>{''.join(rows) or "<tr><td colspan=9>nothing yet</td></tr>"}</table>
<h3>Passes</h3><ul>{passes or '<li>none yet</li>'}</ul></body></html>"""
    return Response(body, mimetype='text/html')
