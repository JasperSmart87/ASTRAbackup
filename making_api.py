"""Work in progress, live (ASTRA_MAKING_PAGE, staged 16 Oct 2026).

GET /making                      one page: my easel as it stands (refreshed while the page is open),
                                 what I am trying to paint and what I last saw on it, my last
                                 saved paintings, my open notebook, and my latest work moments
GET /api/making                  the same as JSON (read-only)
GET /api/making/painting/<file>  one saved painting (only a file that is in my paintings folder)
Local operator only. Nothing here writes, asks me anything or wakes me.
"""
import os
import time
from urllib.parse import urlparse

from flask import Blueprint, jsonify, render_template, request, send_file

blueprint = Blueprint('making_wip', __name__)
ROOT = os.path.dirname(os.path.abspath(__file__))
BRUSH = os.path.join(ROOT, 'astra_workspace', 'brush')
PAINTINGS = os.path.join(BRUSH, 'paintings')


def page_on():
    return os.environ.get('ASTRA_MAKING_PAGE', '0').strip() == '1'


@blueprint.before_request
def local_operator_only():
    if not page_on():
        return jsonify(error='The making page is switched off (ASTRA_MAKING_PAGE).'), 404
    if request.remote_addr not in ('127.0.0.1', '::1', None):
        return jsonify(error='This page is available on this computer only.'), 403
    origin = request.headers.get('Origin')
    if origin and urlparse(origin).netloc != request.host:
        return jsonify(error='Use this page on this Astra instance.'), 403


def _json(path):
    import json
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _paintings(n=8):
    try:
        files = sorted((f for f in os.listdir(PAINTINGS) if f.lower().endswith('.png')), reverse=True)[:n]
    except OSError:
        return []
    out = []
    for f in files:
        title = f[:-4]
        if len(title) > 16 and title[8] == '_' and title[15] == '_':
            title = title[16:]
        out.append({'file': f, 'title': title.replace('_', ' '),
                    'at': os.path.getmtime(os.path.join(PAINTINGS, f))})
    return out


def snapshot():
    """Everything the page shows, read-only, from the stores the dashboard already reads."""
    import brush_state as bs
    st = bs.canvas() or {}
    cs = _json(os.path.join(BRUSH, 'canvas_state.json'))
    marks = cs.get('marks') or {}
    att = cs.get('attention') or {}
    easel = {'offered': bs.is_offered(), 'open': bool(st), 'sitting': bs.sitting_live(),
             'title': st.get('title') or (cs.get('goal') or {}).get('title') or '',
             'strokes': len(st.get('strokes') or []), 'marks': marks.get('n'),
             'by_shape': marks.get('by_shape') or {}, 'last': marks.get('last') or {},
             'seen': str(att.get('last_description') or '')[:900], 'state_at': cs.get('ts'),
             'has_png': bool(bs.png_path()),
             'png_at': os.path.getmtime(bs.png_path()) if bs.png_path() else None}
    notes, work, project = [], [], ''
    try:
        import timeline as tl
        rows = tl.moments()
        notes = [{'id': m['id'][:8], 'state': m.get('outcome'), 'at': m.get('at'),
                  'text': str((m.get('refs') or {}).get('text') or m.get('what') or '')[:300],
                  'why': str((m.get('refs') or {}).get('why') or '')[:200]} for m in tl.notebook(rows)][-8:][::-1]
        work = [{'id': m['id'][:8], 'kind': m.get('kind'), 'at': m.get('at'), 'outcome': m.get('outcome'),
                 'what': str(m.get('what') or '')[:280]}
                for m in rows if m.get('kind') in ('result', 'trial', 'search', 'record', 'lesson', 'project_start')][-8:][::-1]
        starts = [m for m in rows if m.get('kind') == 'project_start']
        project = str(starts[-1].get('what') or '')[13:220] if starts else ''
    except Exception as exc:  # noqa: BLE001 - the page still shows the easel
        notes = [{'id': '', 'state': 'unavailable', 'at': time.time(), 'text': f'{type(exc).__name__}: {exc}', 'why': ''}]
    return {'at': time.time(), 'easel': easel, 'paintings': _paintings(), 'notebook': notes,
            'work': work, 'project': project}


@blueprint.get('/making')
def making_page():
    return render_template('making.html')


@blueprint.get('/api/making')
def making_json():
    return jsonify(snapshot())


@blueprint.get('/api/making/painting/<path:fname>')
def making_painting(fname):
    if fname not in {p['file'] for p in _paintings(200)}:
        return jsonify(error='No such painting.'), 404
    return send_file(os.path.join(PAINTINGS, fname), mimetype='image/png', max_age=3600)
