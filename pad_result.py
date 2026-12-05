"""pad_result.py -- pad_result_pkg (Wren, 30 Oct 2026; round 2 of Jasper's 09:23 GMT loop). Plain facts only.

Seen 09:36-09:44 GMT after round 1: "go tree5 and pick" every 30-60 s. Each time the page said "pick tree5
started", her body reached, and the renderer's own receipt (world_state body_actions) recorded "take tree5: short"
(09:40:36, 09:41:29, 09:42:08); at 09:36:37 "hand_contact bed: unseen". Her beat never carried those results:
mind_beat.body_lines has no 'what came of it' line, and the page's 'did' slot is not in the beat. So she pressed
again without knowing. This module only reads those receipts and says them; nothing here stops or changes a choice.

ASTRA_BEAT_HAND_RESULT  (ON only when exactly "1") one beat-tail line: the results of hand and use actions since the
                        previous beat, from body_actions (read-only), with the page's own words for the newest one
                        when its 'did' report matches.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

VERBS = ('take', 'hand_contact', 'sit', 'lie', 'sleep', 'open', 'close', 'switch', 'read', 'write', 'push', 'use',
         'pick', 'fill', 'drop')
NO_RESULT = ('requested', 'dispatched', '')
OWN = ('astra_choice', 'pad', 'pad_goal', 'checkin_yield')
MAX_SHOWN = 4
LOOKBACK_S = 120.0
SCAN = 120   # newest receipts scanned


def on() -> bool:
    return os.environ.get('ASTRA_BEAT_HAND_RESULT', '0') == '1'


def _gmt(t: float) -> str:
    return time.strftime('%H:%M:%S', time.gmtime(t))


def receipts(limit: int = SCAN) -> List[Dict[str, Any]]:
    """The newest body_actions receipts, read-only; [] when the database cannot be read."""
    try:
        import sqlite3  # noqa: PLC0415
        import world_state  # noqa: PLC0415
        db = sqlite3.connect('file:' + str(world_state.PATH) + '?mode=ro', uri=True, timeout=2)
        try:
            rows = db.execute('SELECT at, data FROM body_actions ORDER BY rowid DESC LIMIT ?', (limit,)).fetchall()
        finally:
            db.close()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for at, data in rows:
        try:
            d = json.loads(data)
            d['at'] = float(at)
            out.append(d)
        except Exception:  # noqa: BLE001
            continue
    return out


def last_did() -> Optional[Dict[str, Any]]:
    try:
        import world_state  # noqa: PLC0415
        with world_state.LOCK:
            did = world_state._BODY.get('did')
        return did if isinstance(did, dict) else None
    except Exception:  # noqa: BLE001
        return None


def results(rows: List[Dict[str, Any]], since: float, did: Optional[Dict[str, Any]] = None,
            until: Optional[float] = None) -> List[str]:
    """Plain result phrases, oldest first: '09:42:08 take tree5: short (reach: stopped 12 cm short)'."""
    picked = []
    for r in rows:
        a, tgt, oc = str(r.get('action') or ''), str(r.get('target') or ''), str(r.get('outcome') or '')
        if (a not in VERBS or oc in NO_RESULT or not tgt or r['at'] <= since
                or (until is not None and r['at'] > until + 1)):
            continue
        picked.append(r)
    picked.sort(key=lambda r: r['at'])
    # one hand_contact is one reach: its take (and the head turn) at the same moment is the same thing
    hc = [(r['target'], r['at']) for r in picked if r.get('action') == 'hand_contact']
    picked = [r for r in picked if not (r.get('action') == 'take' and any(t == r['target'] and abs(a - r['at']) < 2 for t, a in hc))]
    out = []
    for r in picked[-MAX_SHOWN:]:
        s = f"{_gmt(r['at'])} {r['action']} {r['target']}: {r['outcome']}"
        if r.get('source') not in OWN:
            s += f" (source: {str(r.get('source') or 'unknown')[:30]})"
        told = False
        if did and str(did.get('id')) == r['target'] and str(did.get('outcome')) == r['outcome'] and did.get('said'):
            try:
                close = abs(float(did.get('at') or 0) - r['at']) < 3
            except (TypeError, ValueError):
                close = False
            if close:
                s += f" ({str(did['said'])[:120]})"
                told = True
        if (not told and os.environ.get('ASTRA_HAND_FEEL_KEPT', '0') == '1' and r.get('action') == 'hand_contact'
                and isinstance(r.get('said'), str) and r['said']):   # pad_reach_pkg: the page's own words kept with the row
            s += f" ({r['said'][:160]})"
        out.append(s)
    return out


# round 3 (pad_at_near_pkg). Seen 09:59:54-10:01:15 GMT: "switch far_lamp: short" twice, sent from 2.6 m while
# sitting; the receipt carried no reason, so the line said only "short".
SHORT = ('short', 'unseen', 'out_of_reach', 'too_far')


def dist_on() -> bool:
    return os.environ.get('ASTRA_HAND_RESULT_DIST', '0') == '1'


def _room() -> Optional[Dict[str, Any]]:
    try:
        import place_facts  # noqa: PLC0415
        r = place_facts.live_room()
        return r if isinstance(r, dict) else None
    except Exception:  # noqa: BLE001
        return None


def with_distance(got: List[str], room: Optional[Dict[str, Any]]) -> List[str]:
    """Append '(far_lamp is 2.6 m away now)' to short/unseen results, from the live room report; unchanged when unknown."""
    if not room:
        return got
    dist = {}
    for t in room.get('things') or []:
        if isinstance(t, dict) and isinstance(t.get('distance_m'), (int, float)):
            dist[str(t.get('id'))] = float(t['distance_m'])
    out = []
    for s in got:
        try:
            head = s.split(':', 3)
            rest = s[len(':'.join(head[:3])) + 1:].strip()
            tgt = head[2].split(' ', 2)[-1].strip()
            oc = rest.split(' ', 1)[0]
        except Exception:  # noqa: BLE001
            out.append(s)
            continue
        if oc in SHORT and tgt in dist:
            s += f" ({tgt} is {dist[tgt]:.1f} m away now)"
        out.append(s)
    return out


def hand_line(last_at: Optional[float], now: Optional[float] = None) -> str:
    """'' or 'Hand and use results since the last beat (body report): ...'."""
    now = time.time() if now is None else now
    since = last_at if last_at else now - LOOKBACK_S
    since = max(since, now - 600)
    got = results(receipts(), since, last_did(), now)
    if not got:
        return ''
    if dist_on():
        got = with_distance(got, _room())
    return 'Hand and use results since the last beat (body report): ' + '; '.join(got) + '.'

# Recent body outcomes for her turn context (successes and failures).
# Lookback is one hour (was 20 min): a long test or aftercare turn otherwise
# dropped earlier done receipts (fix9 aftercare 23:16 omitted a 39 min touch
# and a 31 min arrival). Cap 24 (was 8). Not gated
# on ASTRA_BEAT_HAND_RESULT: that switch only adds a beat-tail hand_line, and
# results() also skipped action=='pad', so pad done/failed never reached her.
PENDING_OUTCOMES = ('requested', 'dispatched', 'started', '')
RECENT_LIMIT = 24
RECENT_LOOKBACK_S = 3600.0


def recent_outcomes(limit: int = RECENT_LIMIT, since_s: float = RECENT_LOOKBACK_S,
                    now: Optional[float] = None, rows: Optional[List[Dict[str, Any]]] = None
                    ) -> List[Dict[str, Any]]:
    """Newest-first terminal body_actions, including pad. Each item is the row's
    own action, target, outcome, said, command_id, and source — not canned text."""
    now = time.time() if now is None else now
    if rows is None:
        rows = receipts(limit=SCAN)
    picked = []
    for r in rows:
        oc = str(r.get('outcome') or '')
        if oc in PENDING_OUTCOMES or oc.lower().startswith('starting:'):
            continue
        try:
            at = float(r.get('at') or 0)
        except (TypeError, ValueError):
            continue
        if at <= now - since_s:
            continue
        said = r.get('said')
        item = {'at_gmt': _gmt(at), 'action': str(r.get('action') or ''),
                'target': str(r.get('target') or ''), 'outcome': oc,
                'command_id': str(r.get('command_id') or ''),
                'source': str(r.get('source') or '')}
        if isinstance(said, str) and said:
            item['said'] = said[:400]
        picked.append((at, item))
    picked.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in picked[:max(1, min(40, limit))]]

