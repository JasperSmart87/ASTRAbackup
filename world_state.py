"""Durable room entities and events. Body observations are temporary evidence."""
import json
import math
from pathlib import Path
import sqlite3
import sqlite_conn  # sqlitewal_pkg
import threading
import time
from contextlib import contextmanager

PATH = Path(__file__).with_name('world.sqlite3')
HAND_SLOT_PATH = Path(__file__).with_name('hand_slot.json')
LOCK = threading.RLock()
_BODY = {}
# Event-driven body receipts: a take give-up or completion sets this
# so command() and late_loop return as soon as the result exists.
_RECEIPT = threading.Event()
_HAND = {}  # last recalled hold + poses, also on disk at HAND_SLOT_PATH
# ---- ASTRA_ROOM_REAL (batch 20261013-2310-bodyroom) ----
# Her room is drawn in astra_room.mjs (bed, desk, lamps, windows, French doors, garden, sky) and her sight
# already ranks it, but this module knew two objects. With the switch on, the renderer's world body report
# carries `room` (astra_vessel_glb.roomReport): which of her things are in sight, where each is, the daylight,
# lamps and openings. It is temporary evidence like the rest of _BODY -- nothing is written to world.sqlite3,
# and nothing here names a position: every position comes from the live scene. 0 = the room is ignored.
import os
ROOM_ACTIONS = {'look_out_window': 'attend', 'sit_on_bed': 'sit', 'go_to_desk': 'approach'}
_ROOM_ZONES = ('bedroom', 'garden', 'doorway')   # doorway: ASTRA_ROOM_ZONE_FIX renderer (sent only with that switch on)


# ASTRA_WORLD_REFUSAL_WARN (batch 20261013-2345-animroom, default 1): app.py calls this when observe() refuses the
# renderer's world report. A warning at most once a minute, with the error type and this module's own message
# only (never the report itself). 0 = debug only, as before.
_REFUSAL = {'at': 0.0, 'suppressed': 0}


def refusal_warn(error, now=None):
    if os.environ.get('ASTRA_WORLD_REFUSAL_WARN', '1') == '0':
        return False
    import log_bridge  # noqa: PLC0415
    now = time.time() if now is None else now
    if now - _REFUSAL['at'] < 60:
        _REFUSAL['suppressed'] += 1
        return False
    extra = f" ({_REFUSAL['suppressed']} more since the last warning)" if _REFUSAL['suppressed'] else ''
    _REFUSAL.update(at=now, suppressed=0)
    log_bridge.logger('WORLD').warning(f'[WORLD] renderer world report refused: {type(error).__name__}: {str(error)[:120]}{extra}')
    return True


def room_view_fresh_s():
    """ASTRA_ROOM_VIEW_FRESH_10S (default 1): a room report counts as live for 40 s,
    matching body_telemetry.LEASE_SECONDS, so one late 25 s interoception abort
    does not drop body_live. The env name is historical. 0 = the old 5 s."""
    return 40.0 if os.environ.get('ASTRA_ROOM_VIEW_FRESH_10S', '1') != '0' else 5.0


def eyes_wording_on():
    """ASTRA_ROOM_ROUTING (default 1): her own space is what she sees with her own eyes; the camera is the real
    world. Same switch as memory_agent's camera/own-room split. 0 = the room view without this wording."""
    return os.environ.get('ASTRA_ROOM_ROUTING', '1') != '0'


def _own_eyes():
    return {'seen_with': 'my own eyes (my own space)',
            'meaning': _room_meaning(('My own space, as I see it with my own eyes right now. Only these things are known to be '
                        'there. This is not my camera: my camera shows the real world.'))}


def zone_fix_on():
    """ASTRA_ROOM_ZONE_FIX (batch 20261013-2345-animroom, default 1): the doorway is named as the doorway, and in
    the garden the bedroom's furniture is said to be back inside rather than 'across the room'. 0 = as before."""
    return os.environ.get('ASTRA_ROOM_ZONE_FIX', '1') != '0'


def room_on():
    return os.environ.get('ASTRA_ROOM_REAL', '1') != '0'


# ---- room batch (astra_room_stage). Each OFF unless its env var is exactly 1; off, room_view is unchanged. ----
def felt_on():
    """ASTRA_ROOM_FELT: what her hands and feet last felt and what it did (the report's felt / noticed, sent by
    the page under ASTRA_ROOM_MATERIALS) go into her room view."""
    return os.environ.get('ASTRA_ROOM_FELT', '0') == '1'


def moon_on():
    """ASTRA_ROOM_MOON: the real moon phase (the report's `moon`) goes into her room view."""
    return os.environ.get('ASTRA_ROOM_MOON', '0') == '1'


def weather_on():
    """ASTRA_ROOM_WEATHER: her real local weather (room_weather.py cache) goes into `outside`."""
    return os.environ.get('ASTRA_ROOM_WEATHER', '0') == '1'


def _weather_words():
    try:
        import room_weather  # noqa: PLC0415
        return room_weather.outside_words()
    except Exception:
        return None


def _short_list(value, n=3, size=100):
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > n or not all(isinstance(v, str) and 1 <= len(v) <= size for v in value):
        raise ValueError('Invalid room felt list.')
    return list(value)


def _finite(n, limit):
    return not isinstance(n, bool) and isinstance(n, (int, float)) and math.isfinite(n) and abs(n) <= limit


def _sanitize_measured_gaze(gaze, allowed=None):
    """Keep finite gaze errors in [0, 180] degrees. Drop anything else.

    A single out-of-range glance (a held ball under the nose can measure
    past 180 deg, or go negative) must not refuse the whole body report.
    That refusal dropped body_live for minutes after a floor take, and a
    later place was rejected as 'body is not live' / 'where she is is
    unknown' while the vessel was still posting interoception.
    """
    if not isinstance(gaze, dict):
        return {}
    out = {}
    for k, v in gaze.items():
        if not isinstance(k, str) or not (1 <= len(k) <= 40):
            continue
        if allowed is not None and k not in allowed:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            continue
        out[k] = float(min(180.0, max(0.0, v)))
    return out


_LAST_REACH_FP = None


def _write_reach_posture(row):
    """Append one reach-posture trace row to logs/reach_posture.jsonl and astra.log.

    A sticky client snapshot (same t, n, tag, id) is not written again.
    """
    if not isinstance(row, dict):
        return
    global _LAST_REACH_FP
    fp = (row.get('t'), row.get('n'), row.get('tag'), row.get('id'))
    if fp == _LAST_REACH_FP:
        return
    _LAST_REACH_FP = fp
    try:
        path = Path(__file__).resolve().parent.joinpath('logs', 'reach_posture.jsonl')
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(row, ensure_ascii=False, default=str)
        if len(line) > 4000:
            line = line[:4000]
        with path.open('a', encoding='utf-8') as f:
            f.write(line + '\n')
        try:
            import log_bridge  # noqa: PLC0415
            log_bridge.logger('REACH_POSTURE').info(line[:800])
        except Exception:
            pass
    except Exception:
        pass



def _hold_or_arrival_text(text) -> bool:
    s = str(text or "")
    return ("now holding" in s.lower()) or ("placed the" in s.lower()) or ("arrived" in s.lower())


def _keep_pad_events(pe):
    """Keep the newest events, and never drop a hold or place arrival from this report."""
    evs = [e for e in pe if isinstance(e, dict)]
    slim = []
    for e in evs:
        slim.append({'seq': e.get('seq'), 'kind': str(e.get('kind') or '')[:20], 'text': str(e.get('text') or '')[:600],
                     'wall': e.get('wall')})
    kept = slim[-32:]
    have = {(x.get('seq'), x.get('text')) for x in kept}
    extra = [x for x in slim if (x.get('seq'), x.get('text')) not in have and _hold_or_arrival_text(x.get('text'))]
    return (extra + kept)[-40:]


def _valid_pose(value):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    try:
        pose = [float(n) for n in value]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(n) and abs(n) <= 100 for n in pose):
        return None
    return pose


# Monotonic vessel build. Pose and settle writes from an older or
# missing gen are refused so a stale tab cannot move the world.
SERVING_VESSEL_BUILD_GEN = 80
class StaleVesselBuild(ValueError):
    """A body or settle write came from a vessel older than the one serving."""


def reported_vessel_build_gen(data):
    if not isinstance(data, dict):
        return None
    raw = data.get('vessel_build_gen')
    if raw is None and isinstance(data.get('world_body'), dict):
        raw = data['world_body'].get('vessel_build_gen')
    try:
        if raw is None or isinstance(raw, bool):
            return None
        return int(raw)
    except (TypeError, ValueError):
        return None


def stale_vessel_build(data):
    gen = reported_vessel_build_gen(data)
    return gen is None or gen < SERVING_VESSEL_BUILD_GEN


# Re-entrancy guards: adopt_pending_restore used to call _sync_entity_poses,
# which called recalled_hand, which called adopt_pending_restore again. That
# loop held LOCK across file I/O, starved /api/world and observe, and left
# 779-frame stacks after the ubturnlook54 apply.
_SYNCING = False
_ADOPTING = False

# body_commands is a pending queue; body_actions is a history log. Both must
# stay bounded so a wake or a json_extract cannot scan hundreds of thousands
# of rows under LOCK.
BODY_COMMANDS_CAP = 256
BODY_ACTIONS_CAP = 10000


def _current_held_id():
    """Read the in-memory held id only. Does not adopt, sync, or touch disk."""
    rec = _HAND if isinstance(_HAND, dict) else {}
    held = rec.get("heldId") if rec.get("heldId") is not None else rec.get("held")
    if held is None or held == "":
        return None
    return str(held)


def _sync_entity_poses(room):
    """Write live room-thing poses onto the durable entity rows the snapshot uses.

    Never calls recalled_hand or adopt_pending_restore: those call back into
    this function. Pending restore and held id are read once, and file I/O
    happens before LOCK is taken.
    """
    global _SYNCING
    if not isinstance(room, dict):
        return 0
    if _SYNCING:
        return 0
    things = room.get('things') or []
    pending = None
    try:
        pending = read_pending_restore()
    except Exception:
        pending = None
    n = 0
    _SYNCING = True
    try:
        with LOCK:
            held = _current_held_id()
            with database() as db:
                for th in things:
                    if not isinstance(th, dict):
                        continue
                    identity = th.get('id')
                    pose = _valid_pose(th.get('position'))
                    if not identity or pose is None:
                        continue
                    # A restore never pins a currently held object: the pose must
                    # follow the hand. Unheld restored poses still reject a
                    # non-matching report until the restore is confirmed.
                    if pending and identity in (pending.get('ids') or []) and not pending.get('confirmed'):
                        if not (held and str(held) == str(identity)):
                            if not _pose_near((pending.get('poses') or {}).get(identity), pose):
                                continue
                    row = db.execute('SELECT state FROM entities WHERE id=?', (identity,)).fetchone()
                    if not row:
                        continue
                    item = json.loads(row['state'])
                    old = item.get('position')
                    if old == pose or _valid_pose(old) == pose:
                        continue
                    item['position'] = pose
                    db.execute('UPDATE entities SET state=? WHERE id=?', (json.dumps(item), identity))
                    n += 1
    finally:
        _SYNCING = False
    return n


def _remember_hand(data):
    """Persist the hand slot and movable poses so a clean shutdown can restore them."""
    if not isinstance(data, dict) or 'held' not in data and 'heldId' not in data and 'poses' not in data:
        return False
    held = data.get('held')
    if held is None:
        held = data.get('heldId')
    if held is not None:
        held = str(held).strip() or None
        if held and len(held) > 40:
            held = held[:40]
    poses = {}
    raw = data.get('poses') if isinstance(data.get('poses'), dict) else {}
    for key, value in raw.items():
        pose = _valid_pose(value)
        if isinstance(key, str) and 1 <= len(key) <= 40 and pose:
            poses[key] = pose
    felt = data.get('felt') if isinstance(data.get('felt'), dict) else {}
    clean_felt = {}
    for key in ('texture', 'contact', 'pressure', 'tempC', 'weightKg'):
        if key in felt and felt[key] not in (None, ''):
            clean_felt[key] = felt[key] if key in ('texture', 'contact') else felt[key]
    rec = {'heldId': held, 'felt': clean_felt, 'poses': poses, 'at': time.time()}
    try:
        adopt_pending_restore()
    except Exception:
        pass
    body = data.get('position') if isinstance(data, dict) else None
    with LOCK:
        pending = None
        prev = dict(_HAND) if _HAND else None
        if not prev:
            try:
                prev = json.loads(HAND_SLOT_PATH.read_text(encoding='utf-8'))
            except Exception:
                prev = None
        disk_pending = None
        try:
            disk_pending = read_pending_restore()
        except Exception:
            disk_pending = None
        if isinstance(prev, dict) and isinstance(prev.get('restore'), dict) and not prev['restore'].get('confirmed'):
            pending = prev
        protect = disk_pending
        if not protect and pending:
            tag0 = pending.get('restore') if isinstance(pending.get('restore'), dict) else {}
            protect = {
                "reason": tag0.get("reason"),
                "ids": list(tag0.get("ids") or []),
                "poses": {k: (pending.get("poses") or {}).get(k) for k in (tag0.get("ids") or [])},
                "at": tag0.get("at"),
                "applied": tag0.get("applied"),
            }
        # A live hold report may omit the held pose for one tick.
        # Do not wipe the last in-map pose or leave heldId with no pose:
        # repair_hand_hold used to treat a missing pose as a wake drop.
        prev_poses_merge = (prev or {}).get("poses") if isinstance((prev or {}).get("poses"), dict) else {}
        if held and held not in rec["poses"]:
            old_held = _xyz_pose(prev_poses_merge.get(held))
            if old_held and not pose_off_map(old_held, body):
                rec["poses"][held] = old_held
        confirm = restore_packet_confirms(data, protect)
        pending_ids = list((protect or {}).get('ids') or [])
        if protect and not confirm:
            prev_poses = (protect.get('poses') if isinstance(protect.get('poses'), dict) else {}) or {}
            if pending and isinstance(pending.get('poses'), dict):
                for k, v in pending['poses'].items():
                    prev_poses.setdefault(k, v)
            keys = pending_ids or list(prev_poses)
            for key in keys:
                if held and str(key) == str(held):
                    continue
                old_pose = prev_poses.get(key)
                if old_pose:
                    rec['poses'][key] = old_pose
            tag = dict((pending.get('restore') if pending and isinstance(pending.get('restore'), dict) else None)
                       or (protect and {
                           "reason": protect.get("reason"),
                           "ids": protect.get("ids"),
                           "at": protect.get("at"),
                           "applied": protect.get("applied"),
                       }) or {})
            if protect.get("applied") or (pending and (pending.get("restore") or {}).get("applied")):
                tag["applied"] = True
            rec['restore'] = tag
        elif confirm:
            rec['restore'] = dict((pending.get('restore') if pending and isinstance(pending.get('restore'), dict) else None) or (protect and {
                "reason": protect.get("reason"),
                "ids": protect.get("ids"),
                "at": protect.get("at"),
            }) or {})
            rec['restore']['applied'] = True
            rec['restore']['confirmed'] = True
        # An unheld thing keeps its own measured pose. Never substitute
        # her feet or root, including a report that happens to land there.
        prev_poses = (pending or prev or {}).get('poses') if isinstance((pending or prev or {}).get('poses'), dict) else {}
        if body is not None:
            feet = floor_pose_near(body)
            for key, pose in list(rec['poses'].items()):
                if held and key == held:
                    continue
                if not pose or len(pose) != 3:
                    continue
                if abs(pose[0] - feet[0]) <= 0.02 and abs(pose[2] - feet[2]) <= 0.02 and abs(pose[1] - feet[1]) <= 0.05:
                    old_pose = prev_poses.get(key)
                    if old_pose:
                        rec['poses'][key] = old_pose
                    else:
                        rec['poses'].pop(key, None)
        _HAND.clear()
        _HAND.update(rec)
        try:
            HAND_SLOT_PATH.write_text(json.dumps(rec), encoding='utf-8')
        except Exception:
            return False
        confirmed = isinstance(rec.get('restore'), dict) and rec['restore'].get('confirmed')
    if confirmed:
        try:
            path = pending_restore_path()
            if path.is_file():
                path.unlink()
        except Exception:
            pass
    return True



# A held thing must sit with the body (y ~ hand height, xz on the map). A
# mid-air or off-map pose is never restored as a hold.
HOLD_Y_MIN_M = 0.0
HOLD_Y_MAX_M = 2.4
MAP_RADIUS_M = 18.0
HOLD_NEAR_BODY_M = 1.25
FLOOR_Y_M = 0.05


def _xyz_pose(value):
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            x, y, z = float(value[0]), float(value[1]), float(value[2])
        except (TypeError, ValueError):
            return None
        if all(math.isfinite(n) for n in (x, y, z)):
            return [x, y, z]
    return None


def pose_off_map(pose, body=None):
    p = _xyz_pose(pose)
    if not p:
        return True
    if p[1] < -0.05 or p[1] > 2.5:
        return True
    if math.hypot(p[0], p[2]) > MAP_RADIUS_M:
        return True
    if body is not None:
        try:
            if isinstance(body, dict):
                bx = float(body.get("x"))
                bz = float(body.get("z"))
            elif len(body) == 2:
                bx, bz = float(body[0]), float(body[1])
            else:
                bx, bz = float(body[0]), float(body[2])
        except (TypeError, ValueError, IndexError):
            bx = bz = None
        if bx is not None and bz is not None and all(map(math.isfinite, (bx, bz))):
            if math.hypot(p[0] - bx, p[2] - bz) > 16:
                return True
    return False


def floor_pose_near(body):
    bx = bz = 0.0
    if isinstance(body, dict):
        try:
            bx = float(body.get("x") or 0)
            bz = float(body.get("z") or 0)
        except (TypeError, ValueError):
            bx = bz = 0.0
    elif isinstance(body, (list, tuple)) and len(body) >= 2:
        try:
            bx = float(body[0])
            bz = float(body[2] if len(body) > 2 else body[1])
        except (TypeError, ValueError):
            bx = bz = 0.0
    if not math.isfinite(bx) or abs(bx) > MAP_RADIUS_M:
        bx = 0.0
    if not math.isfinite(bz) or abs(bz) > MAP_RADIUS_M:
        bz = 0.0
    return [round(bx, 3), FLOOR_Y_M, round(bz, 3)]


FRESH_TAKE_VERIFY_S = 8
_PROCESS_WAKE_AT = time.time()


def mark_process_wake(now=None):
    """Record a real process wake so mid-session recalls are not treated as one."""
    global _PROCESS_WAKE_AT
    _PROCESS_WAKE_AT = time.time() if now is None else now
    return _PROCESS_WAKE_AT


def _as_float_time(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def hold_is_fresh(rec, now=None):
    """A verified fresh take (flag or recent at) must not be dropped by any path."""
    now = time.time() if now is None else now
    if not isinstance(rec, dict):
        return False
    if rec.get("fresh_take") or rec.get("freshTake"):
        return True
    at = _as_float_time(rec.get("verified_at") or rec.get("verifiedAt") or rec.get("at"))
    if at is None:
        return False
    return 0 <= (now - at) <= FRESH_TAKE_VERIFY_S


def hold_is_this_session(rec, now=None, wake_at=None):
    at = _as_float_time((rec or {}).get("at")) if isinstance(rec, dict) else None
    if at is None:
        return False
    wake_at = _PROCESS_WAKE_AT if wake_at is None else wake_at
    return at >= (wake_at - 1.0)


def _hold_trace(decision, **fields):
    """Trace a hold repair decision. Detailed lines follow ASTRA_HOLD_TRACE (default on)."""
    payload = {
        "decision": decision,
        "gen": SERVING_VESSEL_BUILD_GEN,
        "caller": fields.pop("caller", None),
        "on_wake": fields.pop("on_wake", None),
        "fresh": fields.pop("fresh", None),
        "this_session": fields.pop("this_session", None),
        "held": fields.pop("held", None),
        "pose": fields.pop("pose", None),
        "body": fields.pop("body", None),
        "receipt_age_s": fields.pop("receipt_age_s", None),
        "pending_restore": fields.pop("pending_restore", None),
        "why": fields.pop("why", None),
    }
    payload.update(fields)
    try:
        line = json.dumps(payload, default=str, separators=(",", ":"))
    except Exception:
        line = str(payload)
    raw = os.environ.get("ASTRA_HOLD_TRACE", "1")
    trace_on = str(raw).strip().lower() not in ("0", "false", "no", "off")
    if trace_on:
        try:
            import logging
            logging.getLogger("HOLD_TRACE").info("[HOLD_TRACE] %s", line)
        except Exception:
            pass
        try:
            path = Path(HAND_SLOT_PATH).with_name("hold_trace.jsonl")
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:
            pass
    return payload


def repair_hand_hold(hold, body=None, *, on_wake=False, caller=None, now=None, apply_drop=True):
    """Make carrying, heldId and poses agree.

    A verified fresh hold is never dropped by any path. A mid-session
    recall or snapshot must not treat a missing or one-tick off-map pose
    as a wake. A real wake (explicit on_wake, or a hold written before
    this process started) still releases an unverified off-map hold.
    Snapshot must pass apply_drop=False so a GET cannot release the slot.
    Returns (hold, repair) where repair is None or a dict.
    """
    rec = dict(hold or {}) if isinstance(hold, dict) else {}
    held = rec.get("heldId")
    if held is None:
        held = rec.get("held")
    held = (str(held).strip() or None) if held is not None else None
    poses = dict(rec.get("poses") or {}) if isinstance(rec.get("poses"), dict) else {}
    repair = None
    now = time.time() if now is None else now
    # Unheld poses are left as measured. Never write her feet or root
    # onto a thing she is not holding, even if it is far from her.
    for key in list(poses):
        if key == held:
            continue
        if not _xyz_pose(poses.get(key)):
            poses.pop(key, None)
    if held:
        pose = poses.get(held)
        bad = pose_off_map(pose, body)
        if bad:
            fresh = hold_is_fresh(rec, now)
            session = hold_is_this_session(rec, now)
            at = _as_float_time(rec.get("at"))
            age = None if at is None else (now - at)
            wake = bool(on_wake) or not session
            pending = None
            try:
                pending = read_pending_restore()
            except Exception:
                pending = rec.get("restore")
            if fresh or (session and not on_wake):
                rec["heldId"] = held
                rec["held"] = held
                # Do not publish a proven off-map pose; keep last in-map if any.
                if _xyz_pose(pose) and pose_off_map(pose, body):
                    poses.pop(held, None)
                rec["poses"] = poses
                repair = {
                    "action": "keep",
                    "why": "fresh hold" if fresh else "mid-session hold; missing or off-map pose is not a wake drop",
                    "id": held,
                    "pose": _xyz_pose(pose),
                    "fresh": fresh,
                    "this_session": session,
                }
                _hold_trace(
                    "keep_fresh" if fresh else "keep_session",
                    caller=caller, on_wake=on_wake, fresh=fresh,
                    this_session=session, held=held, pose=_xyz_pose(pose),
                    body=body, receipt_age_s=age, pending_restore=pending,
                    why=repair["why"], apply_drop=apply_drop,
                )
                return rec, repair
            if not apply_drop:
                rec["heldId"] = held
                rec["poses"] = poses
                _hold_trace(
                    "snapshot_skip_drop",
                    caller=caller, on_wake=on_wake, fresh=fresh,
                    this_session=session, held=held, pose=_xyz_pose(pose),
                    body=body, receipt_age_s=age, pending_restore=pending,
                    why="read path must not release a hold",
                )
                return rec, {
                    "action": "keep",
                    "why": "read path must not release a hold",
                    "id": held,
                    "pose": _xyz_pose(pose),
                }
            said = f"dropped the {held} (hold could not be verified on wake)"
            rec["heldId"] = None
            rec["held"] = None
            rec["poses"] = poses
            rec["felt"] = {}
            repair = {
                "action": "drop",
                "why": "held pose off-map or mid-air on a real wake; hold released, measured pose kept",
                "id": held,
                "pose": _xyz_pose(pose),
                "said": said,
            }
            _hold_trace(
                "wake_drop",
                caller=caller, on_wake=on_wake, fresh=fresh,
                this_session=session, held=held, pose=_xyz_pose(pose),
                body=body, receipt_age_s=age, pending_restore=pending,
                why=repair["why"],
            )
            return rec, repair
        rec["heldId"] = held
        rec["poses"] = poses
        return rec, repair
    rec["heldId"] = None
    rec["poses"] = poses
    return rec, repair


def _log_hold_repair(repair):
    if not repair:
        return
    try:
        import logging
        logging.getLogger("HOLD_INVARIANT").info(
            "[HOLD_INVARIANT] %s %s %s",
            repair.get("action"),
            repair.get("id") or "",
            repair.get("why") or "",
        )
    except Exception:
        pass
    if repair.get("action") == "drop" and repair.get("said"):
        try:
            bp = __import__("body_pad")
            if hasattr(bp, "log_hold_place_line"):
                bp.log_hold_place_line(repair["said"])
        except Exception:
            pass
        try:
            _store_action_sources({
                "did": {
                    "verb": "drop",
                    "id": repair.get("id"),
                    "source": "hold_invariant",
                    "outcome": "done",
                    "said": repair["said"],
                }
            }, None)
        except Exception:
            pass


def recalled_hand(apply_drop=True, caller="recalled_hand", on_wake=False):
    """The last saved hand slot and poses, for snapshot and page restore after a wake."""
    try:
        adopt_pending_restore()
    except Exception:
        pass
    with LOCK:
        if _HAND:
            rec = dict(_HAND)
        else:
            try:
                rec = json.loads(HAND_SLOT_PATH.read_text(encoding='utf-8'))
            except Exception:
                return {}
            if not isinstance(rec, dict):
                return {}
            _HAND.update(rec)
            rec = dict(rec)
    body = None
    try:
        with LOCK:
            pos = _BODY.get('position')
        body = pos
    except Exception:
        body = None
    fixed, repair = repair_hand_hold(
        rec, body, on_wake=on_wake, caller=caller, apply_drop=apply_drop,
    )
    if apply_drop and repair and repair.get('action') == 'drop':
        try:
            with LOCK:
                _HAND.clear()
                _HAND.update(fixed)
                HAND_SLOT_PATH.write_text(json.dumps(fixed), encoding='utf-8')
        except Exception:
            pass
        _log_hold_repair(repair)
    return fixed


RESTORE_AFTER_SETTLE_BUG = "restore after settle bug"
# A side-process restore must still reach the serving _HAND. The pending
# file sits beside hand_slot.json so a later observe cannot miss it.
RESTORE_POSE_NEAR_M = 0.05


def pending_restore_path():
    return Path(HAND_SLOT_PATH).with_name("pending_restore.json")


def _pose_near(a, b, tol=RESTORE_POSE_NEAR_M):
    a = _valid_pose(a)
    b = _valid_pose(b)
    if not a or not b:
        return False
    return math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) <= tol


def _read_json_file(path):
    try:
        rec = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None
    return rec if isinstance(rec, dict) else None


def _write_pending_restore(rec):
    path = pending_restore_path()
    tag = rec.get("restore") if isinstance(rec, dict) else None
    if not isinstance(tag, dict) or tag.get("confirmed") or not tag.get("ids"):
        try:
            if path.is_file():
                path.unlink()
        except Exception:
            pass
        return None
    poses = rec.get("poses") if isinstance(rec.get("poses"), dict) else {}
    pending = {
        "reason": tag.get("reason"),
        "ids": list(tag.get("ids") or []),
        "poses": {k: poses[k] for k in (tag.get("ids") or []) if _valid_pose(poses.get(k))},
        "at": tag.get("at") or rec.get("at") or time.time(),
        "applied": bool(tag.get("applied")),
        "confirmed": False,
        "serving_gen": SERVING_VESSEL_BUILD_GEN,
    }
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(pending), encoding="utf-8")
    tmp.replace(path)
    return pending


def read_pending_restore():
    """The unfinished restore on disk: the pending file, or a hand-slot tag."""
    disk = _read_json_file(pending_restore_path())
    if isinstance(disk, dict) and not disk.get("confirmed") and (disk.get("ids") or disk.get("poses")):
        return disk
    slot = _read_json_file(HAND_SLOT_PATH)
    if not isinstance(slot, dict):
        return None
    tag = slot.get("restore")
    if not isinstance(tag, dict) or tag.get("confirmed") or not tag.get("ids"):
        return None
    poses = slot.get("poses") if isinstance(slot.get("poses"), dict) else {}
    return {
        "reason": tag.get("reason"),
        "ids": list(tag.get("ids") or []),
        "poses": {k: poses.get(k) for k in (tag.get("ids") or []) if _valid_pose(poses.get(k))},
        "at": tag.get("at") or slot.get("at"),
        "applied": False,
        "serving_gen": tag.get("serving_gen"),
    }


def restore_packet_confirms(data, pending):
    """A current-gen observe may close a pending restore only when its poses match.

    A leftover restore_applied flag, a stale or wrong-gen packet, or a
    report that still shows the old pose must not confirm (and must not
    revert) the restore.
    """
    if not pending or not isinstance(data, dict):
        return False
    if stale_vessel_build(data):
        return False
    poses = data.get("poses") if isinstance(data.get("poses"), dict) else {}
    want = pending.get("poses") if isinstance(pending.get("poses"), dict) else {}
    ids = list(pending.get("ids") or want.keys())
    if not ids:
        return False
    if not all(_pose_near(want.get(i), poses.get(i)) for i in ids if _valid_pose(want.get(i))):
        return False
    applied_at = data.get("restore_applied_at")
    tag_at = pending.get("at")
    if applied_at is not None and tag_at is not None:
        try:
            if abs(float(applied_at) - float(tag_at)) <= 1.0:
                return True
        except (TypeError, ValueError):
            pass
    return bool(data.get("restore_applied")) or all(
        _pose_near(want.get(i), poses.get(i)) for i in ids if _valid_pose(want.get(i))
    )


def adopt_pending_restore():
    """Copy a pending restore from disk into the serving _HAND.

    An out-of-process restore_unheld_poses writes the pending file and
    hand_slot.json; the serving process may still have a stale _HAND.
    Call this before observe, snapshot, and recalled_hand so the restore
    wins over the next body report. Must not re-enter: syncing entity
    poses after an adopt must not call back into this function.
    """
    global _ADOPTING
    if _ADOPTING:
        return dict(_HAND) if _HAND else None
    import logging
    pending = read_pending_restore()
    if not pending:
        return None
    poses = {k: _valid_pose(v) for k, v in (pending.get("poses") or {}).items()}
    poses = {k: v for k, v in poses.items() if v}
    if not poses:
        return None
    adopted = False
    _ADOPTING = True
    try:
        return _adopt_pending_restore_inner(pending, poses)
    finally:
        _ADOPTING = False


def _adopt_pending_restore_inner(pending, poses):
    import logging
    adopted = False
    with LOCK:
        cur = dict(_HAND) if _HAND else (_read_json_file(HAND_SLOT_PATH) or {})
        if not isinstance(cur, dict):
            cur = {}
        tag = cur.get("restore") if isinstance(cur.get("restore"), dict) else {}
        already = (
            bool(_HAND)
            and not tag.get("applied")
            and set(tag.get("ids") or []) >= set(pending.get("ids") or [])
            and all(_pose_near((cur.get("poses") or {}).get(k), poses[k]) for k in poses)
        )
        if already:
            return dict(_HAND)
        merged = dict(cur.get("poses") or {})
        held_now = cur.get("heldId") if cur.get("heldId") is not None else cur.get("held")
        for k, v in poses.items():
            if held_now and str(k) == str(held_now):
                continue
            merged[k] = v
        rec = {
            "heldId": cur.get("heldId") if cur.get("heldId") is not None else cur.get("held"),
            "held": cur.get("heldId") if cur.get("heldId") is not None else cur.get("held"),
            "felt": cur.get("felt") if isinstance(cur.get("felt"), dict) else {},
            "poses": merged,
            "at": time.time(),
            "restore": {
                "reason": pending.get("reason"),
                "ids": list(pending.get("ids") or list(poses)),
                "at": pending.get("at") or time.time(),
                "applied": True,
                "confirmed": False,
            },
        }
        _HAND.clear()
        _HAND.update(rec)
        try:
            HAND_SLOT_PATH.write_text(json.dumps(rec), encoding="utf-8")
        except Exception:
            pass
        adopted = True
    if adopted:
        try:
            _write_pending_restore(rec)
        except Exception:
            pass
        try:
            _sync_entity_poses({"things": [{"id": k, "position": v} for k, v in poses.items()]})
        except Exception:
            pass
        try:
            logging.getLogger("WORLD_STATE").info(
                "[pending-restore] adopted reason=%s ids=%s applied=True", pending.get("reason"), list(poses)
            )
        except Exception:
            pass
        return rec
    return None


def mark_restore_applied(pending=None):
    pending = pending or read_pending_restore()
    with LOCK:
        rec = dict(_HAND) if _HAND else (_read_json_file(HAND_SLOT_PATH) or {})
        if not isinstance(rec, dict):
            rec = {}
        tag = dict(rec.get("restore") or {}) if isinstance(rec.get("restore"), dict) else {}
        if pending:
            tag.setdefault("reason", pending.get("reason"))
            tag.setdefault("ids", pending.get("ids"))
            tag.setdefault("at", pending.get("at"))
        tag["applied"] = True
        rec["restore"] = tag
        rec["at"] = time.time()
        _HAND.clear()
        _HAND.update(rec)
        try:
            HAND_SLOT_PATH.write_text(json.dumps(rec), encoding="utf-8")
        except Exception:
            pass
    try:
        path = pending_restore_path()
        if path.is_file():
            path.unlink()
    except Exception:
        pass
    return rec



def backup_hand_slot(dest):
    """Copy the durable hand-slot file aside before a state edit."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = HAND_SLOT_PATH
    if src.is_file():
        dest.write_bytes(src.read_bytes())
        return dest
    dest.write_text("{}", encoding="utf-8")
    return dest


def restore_unheld_poses(poses, reason=None, backup_dir=None, in_process=False):
    """Edit durable unheld poses through the same path a wake uses.

    Backs up hand_slot.json first when backup_dir is given. Writes the
    poses onto the hand slot and, when present, the entity rows. Does
    not invent a take, place or drop receipt, and does not change heldId.
    """
    import logging
    reason = reason or RESTORE_AFTER_SETTLE_BUG
    backup_path = None
    if backup_dir:
        backup_path = backup_hand_slot(Path(backup_dir) / "hand_slot.json")
    current = recalled_hand() or {}
    held = current.get("heldId")
    if held is None:
        held = current.get("held")
    held = (str(held).strip() or None) if held is not None else None
    merged = dict(current.get("poses") or {}) if isinstance(current.get("poses"), dict) else {}
    written = {}
    lines = []
    raw = poses if isinstance(poses, dict) else {}
    for key, value in raw.items():
        if not isinstance(key, str) or not (1 <= len(key) <= 40):
            continue
        if held and key == held:
            continue
        pose = _valid_pose(value)
        if not pose:
            continue
        old = merged.get(key)
        merged[key] = pose
        written[key] = pose
        lines.append(
            "%s %s to [%s, %s, %s] (was %s)"
            % (key, reason, pose[0], pose[1], pose[2], old)
        )
    rec = {
        "heldId": held,
        "held": held,
        "felt": current.get("felt") if isinstance(current.get("felt"), dict) else {},
        "poses": merged,
        "at": time.time(),
        "restore": {
            "reason": reason,
            "ids": list(written),
            "at": time.time(),
            "applied": bool(in_process),
            "confirmed": False,
        },
    }
    with LOCK:
        _HAND.clear()
        _HAND.update(rec)
        try:
            HAND_SLOT_PATH.write_text(json.dumps(rec), encoding="utf-8")
        except Exception:
            return {"ok": False, "written": {}, "lines": [], "backup": str(backup_path) if backup_path else None}
    try:
        _sync_entity_poses({"things": [{"id": k, "position": v} for k, v in written.items()]})
    except Exception:
        pass
    try:
        _write_pending_restore(rec)
    except Exception:
        pass
    log = logging.getLogger("WORLD_STATE")
    for line in lines:
        try:
            log.info("[%s] %s", reason, line)
        except Exception:
            pass
    return {"ok": True, "written": written, "lines": lines, "backup": str(backup_path) if backup_path else None, "restore": rec.get("restore"), "in_process": bool(in_process)}


def _clean_room(room):
    """Validate the renderer's room report; raise ValueError on anything malformed (nothing is stored then)."""
    if not isinstance(room, dict):
        raise ValueError('Invalid room report.')
    ident = lambda v: isinstance(v, str) and 1 <= len(v) <= 40
    zone = room.get('zone')
    if zone not in _ROOM_ZONES:
        raise ValueError('Invalid room zone.')
    things = room.get('things', [])
    if not isinstance(things, list) or len(things) > 40:
        raise ValueError('Invalid room things.')
    clean_things = []
    for t in things:
        if (not isinstance(t, dict) or not ident(t.get('id')) or not isinstance(t.get('position'), list)
                or len(t['position']) != 3 or not all(_finite(n, 100) for n in t['position'])
                or not _finite(t.get('distance_m'), 200)):
            raise ValueError('Invalid room thing.')
        uses = t.get('uses', [])
        if not isinstance(uses, list) or not all(ident(u) for u in uses):
            raise ValueError('Invalid room thing uses.')
        clean_things.append({'id': t['id'], 'kind': str(t.get('kind') or 'thing')[:20],
                             'position': [float(n) for n in t['position']], 'distance_m': float(t['distance_m']),
                             'uses': uses[:6]})
    visible = room.get('visible', [])
    if not isinstance(visible, list) or len(visible) > 12 or not all(ident(v) for v in visible):
        raise ValueError('Invalid room visibility.')
    gaze = _sanitize_measured_gaze(room.get('gaze_error_degrees', {}))
    daylight = room.get('daylight')
    if daylight is not None and not (_finite(daylight, 1) and daylight >= 0):
        raise ValueError('Invalid daylight.')
    flags = {}
    for key in ('openings', 'lamps'):
        value = room.get(key, {})
        if not isinstance(value, dict) or any(not ident(k) or type(v) is not bool for k, v in value.items()):
            raise ValueError(f'Invalid room {key}.')
        flags[key] = dict(value)
    extra = {}
    for key in ('felt', 'noticed'):   # room batch: sent only under ASTRA_ROOM_MATERIALS
        v = _short_list(room.get(key))
        if v:
            extra[key] = v
    if os.environ.get('ASTRA_BODY_PAD', '0') == '1' and os.environ.get('ASTRA_BODY_PAD_HUD', '0') == '1':
        hud = room.get('hud')          # body_controller_pkg: sent only under ASTRA_BODY_PAD_HUD; ignored when off
        if isinstance(hud, list) and hud and all(isinstance(x, str) for x in hud):
            extra['hud'] = [x[:400] for x in hud[:14]]
    if os.environ.get('ASTRA_BODY_PAD', '0') == '1':   # body_controller_pkg v2: her goal (her words) and controller events
        pg = room.get('pad_goal')
        if isinstance(pg, dict) and isinstance(pg.get('words'), str):
            extra['pad_goal'] = {k: pg.get(k) for k in ('words', 'reason', 'target', 'action', 'state', 'left_m', 'eta_s', 'blocked', 'for_s')}
        pe = room.get('pad_events')
        if isinstance(pe, list):
            extra['pad_events'] = _keep_pad_events(pe)
    if os.environ.get('ASTRA_STOP_LOG', '0') == '1':   # ASTRA_STOP_LOG (16 Nov 2026): the page's measured stops, for the log only
        ps = room.get('pad_stops')
        if isinstance(ps, list):
            _ok = ('id', 'by', 'goal', 'speed', 'buffer_ms', 'waited_ms', 'ease_planned_m', 'ease_m', 'ease_ms', 'how',
                   'from', 'to', 'got_ms', 'start_ms', 'still_ms')
            extra['pad_stops'] = [{k: (v if isinstance(v, (int, float, dict)) or v is None else str(v)[:120])
                                   for k, v in s.items() if k in _ok} for s in ps[-6:] if isinstance(s, dict)]
    if os.environ.get('ASTRA_PAD_LOOK_NO_HUD', '0') == '1':   # body_fix_r20: her body heading in degrees (sent only under it)
        hd = room.get('heading_deg')
        if _finite(hd, 360):
            extra['heading_deg'] = float(hd)
    moon = room.get('moon')            # room batch: sent only under ASTRA_ROOM_MOON
    if moon is not None:
        if not isinstance(moon, str) or not 1 <= len(moon) <= 40:
            raise ValueError('Invalid room moon.')
        extra['moon'] = moon
    return {'zone': zone, 'things': clean_things, 'visible': list(visible), 'gaze_error_degrees': dict(gaze),
            'daylight': daylight, 'sky_clock': room.get('sky_clock') if room.get('sky_clock') in ('real', 'pinned') else None,
            'on_bed': room.get('on_bed') is True, **flags, **extra}


def _daylight_words(day):
    if day is None: return None
    if day < .05: return 'night: dark outside'
    if day < .35: return 'dusk or dawn: low light outside'
    if day < .8: return 'daylight, softening'
    return 'full daylight outside'


def _room_meaning(base):
    """ASTRA_REAL_SKY_FACT: name the real weather/sun/moon in the room's meaning (both wordings: 'Her simulated room'
    and, under ASTRA_ROOM_ROUTING, 'My own space'). Off -> base, unchanged."""
    if os.environ.get('ASTRA_REAL_SKY_FACT') != '1':
        return base
    try:
        import real_sky  # noqa: PLC0415
        return real_sky.room_meaning(base)
    except Exception:
        return base


def _name(identity):
    return identity.replace('_', ' ')


def _recent_body_outcomes():
    """Terminal body_actions (success and failure) for her turn context. [] if unreadable."""
    try:
        import pad_result  # noqa: PLC0415
        return pad_result.recent_outcomes()
    except Exception:  # noqa: BLE001
        return []


def room_view():
    """Where she is and what is around her, in words, from the live room report. Not live -> says so."""
    if not room_on():
        return None
    import body_telemetry
    with LOCK:
        body = dict(_BODY)
    room = body.get('room')
    age = time.time() - body.get('at', 0)
    live = bool(room) and 0 <= age < room_view_fresh_s() and (not body.get('publisher_id') or body['publisher_id'] == body_telemetry.owner())
    if not live:
        out = {'status': 'not live: where she is is unknown'}
        recents = _recent_body_outcomes()
        if recents:
            out['recent_body_outcomes'] = recents
        try:
            import body_pad  # noqa: PLC0415
            _late = body_pad.late_facts()
            if _late:
                out['late_body_answers'] = _late
        except Exception:  # noqa: BLE001
            pass
        return out
    things = sorted(room['things'], key=lambda t: t['distance_m'])
    inside = [t for t in things if t['kind'] not in ('sky', 'tree', 'plants', 'ground', 'place')]
    nearest = inside[0] if inside else None
    where = 'in the garden' if room['zone'] == 'garden' else 'in her bedroom'
    if zone_fix_on() and room['zone'] == 'doorway':
        where = 'in the doorway between her bedroom and the garden'
    if room['on_bed']:
        where += ', on the bed'
    elif nearest and nearest['distance_m'] <= 1.2:
        where += f", by the {_name(nearest['id'])}"
    if zone_fix_on() and room['zone'] == 'garden':
        outdoors = [t for t in things if t['kind'] in ('tree', 'plants')]
        near = ([f"the {_name(t['id'])} ({'within reach' if t['distance_m'] <= .8 else 'a few steps away' if t['distance_m'] <= 2.5 else 'further out'})"
                 for t in outdoors[:3]]
                + [f"the {_name(t['id'])} (back inside the bedroom, about {round(t['distance_m'])} m away)" for t in inside[:2]])
    else:
        near = [f"the {_name(t['id'])} ({'within reach' if t['distance_m'] <= .8 else 'a few steps away' if t['distance_m'] <= 2.5 else 'across the room'})"
                for t in inside[:4]]
        if os.environ.get('ASTRA_REACH_TRUE', '0') == '1':   # fix_r25: the mirror glass is out of hand reach
            near = [n.replace('(within reach)', '(close, but the hand cannot reach the glass)')
                    if n.startswith('the mirror (') else n for n in near]
    outside = _daylight_words(room['daylight'])
    if weather_on():
        wx = _weather_words()
        if wx:
            outside = f'{wx}; {outside}' if outside else wx
    batch = {}
    if felt_on():
        if room.get('felt'):
            batch['felt'] = list(room['felt'])
        if room.get('noticed'):
            batch['noticed'] = list(room['noticed'])
    if moon_on() and room.get('moon'):
        batch['moon'] = room['moon']
    if os.environ.get('ASTRA_BODY_PAD', '0') == '1':   # body_controller_pkg
        try:
            import body_pad  # noqa: PLC0415
            batch['controller'] = body_pad.summary()   # repeat_fix_r17: SUMMARY itself when ASTRA_PAD_SLOT_NAMES is off
            if body_pad.primary_on():   # controller_primary_pkg (ASTRA_PAD_PRIMARY): how the body moves, said plainly
                batch['moves_by'] = body_pad.room_fact()   # place_facts_pkg: ASTRA_PAD_FACT_TRUE -> the true sentence
            _seen = body_pad.seen_fact()   # v2 TOUCHPAD (ASTRA_BODY_PAD_VISION): None when off or none
            if _seen:
                batch['looked_closely'] = {'seen': _seen.get('label'), 'at_gmt': time.strftime('%H:%M', time.gmtime(_seen.get('at') or 0)),
                                           'text': _seen.get('text')}
            _g = body_pad.goal_fact(room.get('pad_goal'))   # v2: her goal and reason exactly as she wrote them
            if _g:
                batch['goal'] = _g
            _ev = room.get('pad_events') or []
            body_pad.log_events(_ev, room.get('pad_goal'))   # ASTRA_BODY_PAD_LOG (no-op when off)
            _shown = body_pad.events_for_batch(_ev)
            if _shown:
                batch['controller_events'] = _shown
            _late = body_pad.late_facts()   # padlate_pkg (ASTRA_PAD_LATE_FOLLOWUP): late answers after a 'no answer'
            if _late:
                batch['late_body_answers'] = _late
            recents = _recent_body_outcomes()
            if recents:
                batch['recent_body_outcomes'] = recents
            if body_pad.hud_on() and room.get('hud'):
                batch['hud'] = {'seen': 'with my own eyes (HUD in my own-eyes view; not my camera)',
                                'lines': list(room['hud'])}
        except Exception:  # noqa: BLE001
            pass
    if 'recent_body_outcomes' not in batch:
        recents = _recent_body_outcomes()
        if recents:
            batch['recent_body_outcomes'] = recents
    thing_poses = {t['id']: t['position'] for t in things if t.get('id') and t.get('position')}
    return {'status': 'live', 'source': 'renderer room report (astra_room.mjs scene), age %.1f s' % age,
            'where': where, 'near': near,
            'in_sight': [_name(v) for v in room['visible']],
            'outside': outside,
            'lamps_on': [_name(k) for k, v in room['lamps'].items() if v],
            'open': [_name(k) for k, v in room['openings'].items() if v],
            'thing_poses': thing_poses,
            'meaning': _room_meaning('Her simulated room as the renderer draws it now. Only these things are known to be there.'),
            **batch,
            **(_own_eyes() if eyes_wording_on() else {})}


def _room_thing(identity):
    with LOCK:
        room = (_BODY.get('room') or {})
    return next((t for t in room.get('things', []) if t['id'] == identity), None)


COLOURS = {'blue': '#356cce', 'green': '#27845c', 'red': '#c44949',
           'yellow': '#dfbc42', 'brown': '#b07a4a', 'white': '#eeeeee'}


def _init_schema(db):   # sqlitewal_pkg: once per process (ASTRA_SQLITE_WAL); every open when off
    db.execute('CREATE TABLE IF NOT EXISTS entities (id TEXT PRIMARY KEY, state TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, at REAL, entity TEXT, kind TEXT, data TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS body_actions (event_id TEXT PRIMARY KEY, at REAL, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS body_commands (command_id TEXT PRIMARY KEY, requested_at REAL, data TEXT NOT NULL)')
    db.execute('CREATE INDEX IF NOT EXISTS body_actions_at ON body_actions(at)')
    db.execute('CREATE INDEX IF NOT EXISTS body_commands_requested_at ON body_commands(requested_at)')
    for identity, kind, position, extra in [
            ('ball', 'editable object', [1.15, 1.15, .75], {'colour': 'brown', 'actions': ['colour']}),
            ('palette', 'colour tool', [.85, 1.08, .75], {'colours': COLOURS, 'actions': ['inspect']})]:
        state = {'id': identity, 'kind': kind, 'position': position, 'revision': 0, **extra}
        db.execute('INSERT OR IGNORE INTO entities VALUES (?,?)', (identity, json.dumps(state)))
    db.commit()


@contextmanager
def database():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_conn.connect(PATH, timeout=10, init=_init_schema)   # sqlitewal_pkg (schema and seed rows once)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def entities():
    with LOCK, database() as db:
        return [json.loads(r['state']) for r in db.execute('SELECT state FROM entities ORDER BY id')]


def object_colours():
    """Durable thing colours from the saved room, id to colour name."""
    out = {}
    try:
        for item in entities():
            if not isinstance(item, dict):
                continue
            ident = str(item.get('id') or '').strip()
            colour = item.get('colour')
            if ident and isinstance(colour, str) and colour.strip():
                out[ident] = colour.strip().lower()
    except Exception:
        return {}
    return out



def _store_action_sources(data, publisher):
    """Write action_sources into body_actions. Safe to call even when the rest of
    the world report will be refused (bad visible list, room, position, …)."""
    actions = data.get('action_sources', [])
    if not actions:
        return
    if not isinstance(actions, list) or len(actions) > 40:
        raise ValueError('Invalid body action records.')
    clean = []
    for event in actions:
        if not isinstance(event, dict) or not isinstance(event.get('event_id'), str) or not 1 <= len(event['event_id']) <= 100:
            raise ValueError('Invalid body action ID.')
        at = event.get('at')
        if type(at) not in (int, float) or not math.isfinite(at) or at > time.time() + 5:
            raise ValueError('Invalid body action time.')
        source = event.get('source', 'unknown')
        if source not in __import__('body_labels').accepted():   # ASTRA_BODY_LABELS: + pad, pad_goal, pointer, checkin_yield
            source = 'unknown'
        if publisher and not event['event_id'].startswith(publisher+':'):
            raise ValueError('Action event belongs to a different publisher.')
        clean.append({'event_id': event['event_id'], 'at': at, 'source': source,'publisher_id':publisher,
                      **{key: str(event.get(key) or '')[:180] for key in
                         ('action', 'reason', 'target', 'command_id', 'outcome')}})
        if (os.environ.get('ASTRA_PAD_SAID_KEPT', '0') == '1' and clean[-1]['action'] == 'pad'
                and isinstance(event.get('said'), str)):   # pad_said_pkg: the body's own pad readback, kept with its row
            clean[-1]['said'] = event['said'][:1200]
        elif (os.environ.get('ASTRA_HAND_FEEL_KEPT', '0') == '1' and clean[-1]['action'] == 'hand_contact'
                and isinstance(event.get('said'), str)):   # pad_reach_pkg: the feel line (or short line), kept with its row
            clean[-1]['said'] = event['said'][:400]
        elif (os.environ.get('ASTRA_UB_STALL_ESCAPE', '0').strip() == '1' and clean[-1]['action'] == 'body_escape'
                and isinstance(event.get('said'), str) and event['said'].strip()):   # build 79: a stall-escape event keeps its plain words (never a command id)
            clean[-1]['said'] = event['said'][:400]
            clean[-1]['command_id'] = ''
        elif (clean[-1]['action'] in ('take', 'place', 'drop', 'fill', 'push')
                and clean[-1]['outcome'] not in ('', 'dispatched', 'requested')
                and isinstance(event.get('said'), str) and event['said'].strip()):
            # ubturnlook71: a refused or failed verb keeps its reason with its row.
            clean[-1]['said'] = event['said'][:400]
    if not clean:
        return
    trimmed = 0
    with LOCK, database() as db:
        db.executemany('INSERT OR IGNORE INTO body_actions VALUES (?,?,?)',
                       [(e['event_id'], e['at'], json.dumps(e)) for e in clean])
        trimmed = _trim_table(db, "body_actions", "at", BODY_ACTIONS_CAP)
    if trimmed:
        _log_queue_trim("body_actions", trimmed, BODY_ACTIONS_CAP, "insert over cap")


def observe(data):
    """Called by the local renderer, never by the model's action tools."""
    import body_telemetry
    publisher=body_telemetry.publisher_id(data)
    if stale_vessel_build(data):
        raise StaleVesselBuild(
            "stale vessel build gen=%s serving=%s" % (reported_vessel_build_gen(data), SERVING_VESSEL_BUILD_GEN)
        )
    # Viewer panes never write canonical poses. body_live and last_body_action
    # follow the body iframe only, so a rail heartbeat cannot keep a lease
    # without refreshing this observation (the 08:35:40 age-107 s drop).
    if not body_telemetry.is_body_driver_packet(data):
        raise ValueError('viewer panes cannot post body poses')
    # Receipts first: a refused pose/room packet must not drop command outcomes.
    # Otherwise command()/late_loop wait out and the outbox never sees the done.
    _store_action_sources(data, publisher)
    position = data.get('position')
    # ASTRA_WORLD_GARDEN_REACH (default 1): the garden runs to z = -16 m (astra_room.mjs makeGround,
    # ROOM 6: z0 = -(3 + 13)), so the old 10 m limit refused every report once she walked out past
    # z = -10. The limit is 25 m (still a sanity bound) and a refusal says what was sent.
    # 0 = 10 m and the bare message, exactly as before.
    _reach = 25 if os.environ.get('ASTRA_WORLD_GARDEN_REACH', '1') != '0' else 10
    if not isinstance(position, list) or len(position) != 2 or any(
            isinstance(n, bool) or not isinstance(n, (float, int)) or not math.isfinite(n) or abs(n) > _reach for n in position):
        if _reach == 10:
            raise ValueError('Invalid body position.')
        raise ValueError(f'Invalid body position: {str(position)[:60]} (each coordinate must be a finite number within {_reach} m).')
    visible = data.get('visible', [])
    if not isinstance(visible, list) or any(n not in ('ball', 'palette') for n in visible):
        raise ValueError('Invalid visible objects.')
    gaze = _sanitize_measured_gaze(data.get('gaze_error_degrees', {}), allowed=('ball', 'palette'))
    rendered = data.get('rendered', {})
    if not isinstance(rendered, dict) or any(k not in ('ball', 'palette') or type(v) is not int or v < 0
                                             for k, v in rendered.items()):
        raise ValueError('Invalid rendered revisions.')
    # Log pad events from this report before the room copy is trimmed, so a
    # hold or place arrival cannot fall out of a last-8 window before room_view
    # would have written the jsonl.
    try:
        adopt_pending_restore()
    except Exception:
        pass
    if room_on() and isinstance(data.get('room'), dict):
        try:
            __import__('body_pad').log_events(data['room'].get('pad_events'), data['room'].get('pad_goal'))
        except Exception:
            pass
        try:
            bp = __import__('body_pad')
            did = data.get('did') or {}
            if isinstance(did, dict) and str(did.get('outcome') or '').lower() not in (
                    'refused', 'failed', 'blocked', 'waiting', 'timeout', 'cancelled'):   # ubturnlook67
                bp.log_hold_place_line(did.get('said') or did.get('text'))
            for e in (data['room'].get('pad_events') or []):
                if isinstance(e, dict):
                    bp.log_hold_place_line(e.get('text') or e.get('said'))
        except Exception:
            pass
    with LOCK:
        room = _clean_room(data['room']) if room_on() and 'room' in data else None
        _BODY.clear()
        _BODY.update(at=time.time(), publisher_id=publisher, position=position, visible=visible,
                     gaze_error_degrees=gaze,
                     attention=data.get('attention'), rendered=rendered,
                     did=data.get('did'), **({'room': room} if room is not None else {}))
    if isinstance(data.get('did'), dict) and data.get('did'):
        _RECEIPT.set()
    try:
        _write_reach_posture(data.get('reach_posture'))
    except Exception:
        pass
    if room is not None:
        try:
            _sync_entity_poses(room)
        except Exception:
            pass
    try:
        _remember_hand(data)
    except Exception:
        pass
    try:
        rec = recalled_hand(apply_drop=False, caller="observe")
        body = data.get('position') if isinstance(data, dict) else None
        fixed, repair = repair_hand_hold(rec, body, caller="observe", apply_drop=True)
        if repair and repair.get('action') == 'drop':
            with LOCK:
                _HAND.clear()
                _HAND.update(fixed)
                try:
                    HAND_SLOT_PATH.write_text(json.dumps(fixed), encoding='utf-8')
                except Exception:
                    pass
            if repair.get('pose') and repair.get('id'):
                try:
                    _sync_entity_poses({'things': [{'id': repair['id'], 'position': repair['pose'], 'distance_m': 0.3, 'kind': 'thing', 'uses': []}]})
                except Exception:
                    pass
            _log_hold_repair(repair)
        elif repair and repair.get('action') == 'keep':
            with LOCK:
                _HAND.clear()
                _HAND.update(fixed)
                try:
                    HAND_SLOT_PATH.write_text(json.dumps(fixed), encoding='utf-8')
                except Exception:
                    pass
    except Exception:
        pass
    if room is not None and room.get('pad_stops') and os.environ.get('ASTRA_STOP_LOG', '0') == '1':   # ASTRA_STOP_LOG
        try:
            __import__('body_pad').log_stops(room['pad_stops'])
        except Exception:  # noqa: BLE001
            pass
    if room is not None and os.environ.get('ASTRA_PLACE_FACTS', '0') == '1':   # place_facts_pkg: records only, never raises
        __import__('place_facts').note_room(room)


def body_history(limit=8, command_id=None, since=0, publisher_id=None):
    with LOCK, database() as db:
        where = ' WHERE at >= ?' + (' AND json_extract(data, \'$.command_id\') = ?' if command_id else '')
        args = (since, command_id) if command_id else (since,)
        if publisher_id:
            where += ' AND json_extract(data, \'$.publisher_id\') = ?'
            args += (publisher_id,)
        return [json.loads(r['data']) for r in db.execute(
            'SELECT data FROM body_actions' + where + ' ORDER BY at DESC, rowid DESC LIMIT ?',
            args + (max(1, min(40, limit)),))]


# One body_live clock: last successful observe() (or the request-thread
# stamp that observe uses) from the role=body driver. Hung interoception
# POSTs must not miss this stamp; snapshot must not also key off the
# telemetry lease (owner()), which is a second clock.
HUNG_POST_TIMEOUT_S = 8.0


def hung_post_should_retry(started_at, now=None, timeout_s=None):
    """A POST that has been in flight this long is aborted and retried so it
    cannot lapse owner() or miss observe()."""
    if started_at is None:
        return False
    now = time.time() if now is None else now
    timeout_s = HUNG_POST_TIMEOUT_S if timeout_s is None else timeout_s
    return (now - started_at) >= timeout_s


def touch_body_driver_observe(data, publisher=None, now=None):
    """Stamp the single body_live clock from an admitted body-driver packet.

    Called on the request thread so a hung side-effect worker or a
    view_stale heartbeat cannot refresh the lease without observe freshness.
    Does not write poses; observe() still does that. Viewers are refused.
    """
    import body_telemetry
    if not isinstance(data, dict) or not body_telemetry.is_body_driver_packet(data):
        raise ValueError('viewer panes cannot post body poses')
    publisher = publisher or body_telemetry.publisher_id(data)
    now = time.time() if now is None else now
    with LOCK:
        _BODY['at'] = now
        if publisher:
            _BODY['publisher_id'] = publisher
    return now


def snapshot():
    with LOCK:
        body = dict(_BODY)
        age = time.time() - body.get('at', 0) if body.get('at') else None
        # One clock: last successful body-driver observe stamp. Do not also
        # require publisher_id == body_telemetry.owner() — that second clock
        # went false at 08:35:40 (age 107 s) and later flickered at age 15 s
        # when a hung POST lapsed the lease.
        live = age is not None and 0 <= age < room_view_fresh_s()
    # entities(), recalled_hand(), and room_view() take their own short
    # locks and may touch disk. Holding LOCK across them lets a restore
    # confirm or adopt block /api/world and starve observe.
    objects = entities()
    for item in objects:
        identity = item['id']
        item['visible'] = live and identity in body.get('visible', [])
        item['gaze_error_degrees'] = body.get('gaze_error_degrees',{}).get(identity) if item['visible'] else None
        item['focused'] = bool(item['visible'] and body.get('attention')==identity
            and item['gaze_error_degrees'] is not None and item['gaze_error_degrees'] <= 10)
        item['distance_m'] = (round(math.hypot(item['position'][0] - body['position'][0],
                                             item['position'][2] - body['position'][1]), 2)
                             if live and isinstance(body.get('position'), (list, tuple)) and len(body['position']) >= 2
                             else None)
        item['rendered_revision'] = body.get('rendered', {}).get(identity) if live else None
    hold = recalled_hand(apply_drop=False, caller="snapshot")
    body_xz = body.get('position')
    hold, repair = repair_hand_hold(
        hold, body_xz, caller="snapshot", apply_drop=False,
    )
    # A world GET must not release the slot or write a drop receipt.
    if isinstance(hold, dict):
        poses = hold.get('poses') or {}
        held = hold.get('heldId')
        for item in objects:
            ident = item.get('id')
            pose = poses.get(ident) if ident in poses else item.get('position')
            # Only a thing's own measured pose is published. Never her feet.
            if ident in poses and poses[ident]:
                item['position'] = poses[ident]
    return {'objects': objects, 'body_live': live, 'body_age_s': round(age, 2) if age is not None else None,
            'publisher_id':body.get('publisher_id'),
            'attention': body.get('attention') if live else None,
            'last_body_action': body.get('did') if live else None,
            **({'room': room_view()} if room_on() else {}),
            **({'hand_hold': hold} if hold else {}),
            'source': 'Saved room state; visibility and distance come from the live renderer.'}


def apply_colour(identity, colour, revision):
    with LOCK, database() as db:
        row = db.execute('SELECT state FROM entities WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('Unknown world object.')
        item = json.loads(row['state'])
        if 'colour' not in item.get('actions', []):
            raise ValueError('This object cannot be coloured.')
        if colour not in COLOURS:
            raise ValueError('The palette does not contain that colour.')
        if type(revision) is not int:
            raise ValueError('Supply the integer revision returned by inspect. No edit was made.')
        if revision != item['revision']:
            raise ValueError('The object changed. Inspect its current revision before editing.')
        world = snapshot()
        observed = next(o for o in world['objects'] if o['id'] == identity)
        if not world['body_live']:
            raise ValueError('The body is not live. The object was not changed.')
        if not observed['visible'] or world['attention'] != identity:
            raise ValueError('Look at the object before colouring it.')
        distance = math.hypot(item['position'][0] - _BODY['position'][0], item['position'][2] - _BODY['position'][1])
        if distance > .8:
            raise ValueError('The object is out of reach. Approach it first.')
        palette = next(o for o in world['objects'] if o['id'] == 'palette')
        if palette['distance_m'] > .8:
            raise ValueError('The palette is out of reach. Move closer to the colour tool.')
        item['colour'] = colour
        item['revision'] += 1
        db.execute('UPDATE entities SET state=? WHERE id=?', (json.dumps(item), identity))
        event = {'before': json.loads(row['state']), 'after': item, 'actor': 'Astra world tool',
                 'body_evidence': dict(_BODY), 'tool': 'palette'}
        db.execute('INSERT INTO events(at,entity,kind,data) VALUES (?,?,?,?)',
                   (time.time(), identity, 'colour', json.dumps(event)))
        return {'object': item, 'saved': True, 'rendered': False,
                'text': f"Saved {colour} on {identity}, revision {item['revision']}. Waiting for the renderer to confirm."}


def _command_family(cid):
    """vi… shared prefix: a pad command and its take/place steps share a family."""
    if not cid:
        return ""
    s = str(cid)
    tail = s.rsplit("-", 1)
    if len(tail) == 2 and tail[1].isdigit():
        return tail[0]
    return s


def receipt_is_take_give_up(row):
    """A take that ended this turn (give-up / out of reach) is terminal for a dependent pad command."""
    if not isinstance(row, dict):
        return False
    verb = row.get('action') or row.get('verb')
    if verb not in ('take', 'hand_contact', 'pick'):
        return False
    if row.get('givenUpThisTurn'):
        return True
    outcome = row.get('outcome')
    if outcome in ('out-of-reach', 'never-saw-it', 'lost'):
        return True
    return False


def note_body_receipt(did, actions=None, publisher=None):
    """Record a terminal body receipt immediately, without waiting for a full observe POST.

    Sets last_body_action and wakes command() / late_loop waiters. Does not
    stamp body_live freshness — only the driver observe clock does that.
    """
    if not isinstance(did, dict) or not did:
        return False
    with LOCK:
        _BODY['did'] = dict(did)
        if publisher and not _BODY.get('publisher_id'):
            _BODY['publisher_id'] = publisher
    if actions:
        try:
            _store_action_sources({"action_sources": actions, "publisher": publisher or did.get("publisher")})
        except Exception:
            pass
    else:
        try:
            event = {
                "event_id": "receipt-" + str(did.get("command_id") or did.get("at") or time.time()),
                "action": did.get("verb") or did.get("action"),
                "target": did.get("id") or did.get("target"),
                "source": did.get("source") or "body_receipt",
                "command_id": did.get("command_id"),
                "outcome": did.get("outcome"),
                "said": did.get("said"),
                "at": did.get("at") or time.time(),
                "publisher": publisher or did.get("publisher"),
            }
            if event["action"]:
                _store_action_sources({"action_sources": [event], "publisher": event.get("publisher")})
        except Exception:
            pass
    _RECEIPT.set()
    return True


def wait_body_receipt(timeout_s=0.2):
    """Wait until a body receipt arrives, or timeout_s as a backstop only."""
    timeout_s = 0.05 if timeout_s is None else max(0.0, float(timeout_s))
    return _RECEIPT.wait(timeout=timeout_s)


def command_outcome(command, current=None):
    """Resolve an exact command from durable outcomes, even after did changes."""
    current = snapshot() if current is None else current
    identity, action = command['target'], command['action']
    publisher=command.get('publisher_id')
    records = body_history(limit=40, command_id=command.get('command_id'), since=command['requested_at'],publisher_id=publisher) if command.get('command_id') else []
    did = current.get('last_body_action') or {}
    if not isinstance(did,dict): did={}
    if (command.get('command_id') and did.get('command_id') == command['command_id'] and did.get('at',0) >= command['requested_at']
            and (not publisher or current.get('publisher_id')==publisher)):
        records.insert(0, {**did, 'action':did.get('verb'), 'target':did.get('id')})
    records.sort(key=lambda row:row.get('at',0),reverse=True)
    matching=[row for row in records if row.get('action')==action and row.get('target')==identity]
    dispatches=[row['at'] for row in matching if row.get('outcome')=='dispatched']
    dispatched_at=min(dispatches) if dispatches else None
    # 'started' is in-progress (unified slot start). 'unseen' still means not in view
    # unless the said line is a start receipt; those must not end the wait, or a later
    # done never closes the outbox (reconcile is only called when this wait ends).
    _pending = (None, '', 'requested', 'dispatched', 'started')
    def _is_pending(row):
        o = row.get('outcome')
        if o in _pending:
            return True
        if o == 'unseen' and str(row.get('said') or '').lower().startswith('starting:'):
            return True
        return False
    cid = command.get('command_id')
    # Same command_id is enough: a done can land with target 'pad' while an
    # earlier requested row used the thing name, and the wait must still end.
    terminal = next((row for row in records if not _is_pending(row) and (
                     (row.get('action') == action and row.get('target') == identity)
                     or (cid and row.get('command_id') == cid))), None)
    _final = command.get('goal_final') if (cid and action in PAD_OPS and pad_goal_close_on()) else ''
    if _final:
        terminal = _pad_goal_terminal(records, cid, _final)
    if terminal is None:
        fam = _command_family(cid)
        for row in records:
            at = row.get('at') or 0
            if at < command.get('requested_at', 0):
                continue
            rf = _command_family(row.get('command_id'))
            if fam and rf and fam == rf and receipt_is_take_give_up(row):
                terminal = row
                break
    if terminal is None:
        return _bd_mark({'movement_completed':False,'outcome':None,'completion_status':'pending','dispatched_at':dispatched_at})
    outcome = terminal['outcome']
    obj = next((o for o in current.get('objects',[]) if o['id'] == identity), {})
    current_confirms = bool(current.get('body_live') and (not publisher or current.get('publisher_id')==publisher) and (
        (action == 'attend' and outcome == 'looked' and obj.get('focused') is True) or
        (action == 'approach' and outcome == 'arrived' and obj.get('distance_m') is not None and obj['distance_m'] <= .8)))
    # A later change in position or attention cannot undo a recorded completion.
    complete = (action,outcome) in (('attend','looked'),('approach','arrived')) or (
        room_on() and (action, outcome) == ('sit', 'done')) or (
        action in HAND_OPS and outcome == 'touched') or (
        action in PAD_OPS and outcome == 'done') or (
        action in OBJECT_VERBS and outcome == 'done') or (
        # ASTRA_HAND_TAKE_DONE: a hand_contact command whose body row is a take/place/... the body reports done is
        # finished. It read 'rejected' ("failed: the body reported done") and she took a taken ball for a failure.
        os.environ.get('ASTRA_HAND_TAKE_DONE', '0').strip() == '1' and action in HAND_OPS and outcome == 'done'
        and str(terminal.get('action') or terminal.get('verb') or '') in OBJECT_VERBS)   # body_controller_pkg: only reachable when ASTRA_BODY_PAD is on
    # ubturnlook73: a place or take the body reports done is completed, and a walk the body
    # reports as waiting is still pending. Both used to read 'rejected' / 'failed', so a
    # finished place was shown to her as a failure and she repeated it (wr_ubs71_place1, 29 min).
    if complete:
        status = 'completed'
    elif outcome in ('looked', 'arrived'):
        status = 'unconfirmed'
    elif action in OBJECT_VERBS and outcome in ('waiting', 'started'):
        status = 'pending'
    else:
        status = 'rejected'
    return _bd_mark({'movement_completed':complete,'outcome':outcome,'body_result':terminal,
            'current_state_confirms':current_confirms,
            'dispatched_at':dispatched_at,
            'completion_status':status})


def _bd_mark(result):
    """ASTRA_BODY_DONE_FAILED: done / failed / not done beside completion_status. Off: unchanged."""
    if os.environ.get('ASTRA_BODY_DONE_FAILED', '0').strip() != '1':
        return result
    import body_done
    return body_done.mark_outcome(result)



def _trim_table(db, table, time_col, keep):
    """Delete oldest rows so table has at most keep. Returns deleted count. Caller holds the db."""
    keep = max(0, int(keep))
    try:
        n = db.execute("SELECT COUNT(*) AS n FROM %s" % table).fetchone()[0]
    except Exception:
        return 0
    n = int(n or 0)
    if n <= keep:
        return 0
    db.execute(
        "DELETE FROM %s WHERE rowid NOT IN (SELECT rowid FROM %s ORDER BY %s DESC, rowid DESC LIMIT ?)"
        % (table, table, time_col),
        (keep,),
    )
    return n - keep


def _log_queue_trim(table, deleted, kept, reason, boot_id=None, gen=None):
    import logging
    try:
        logging.getLogger("WORLD_STATE").info(
            "[compact-queue] table=%s deleted=%s kept_cap=%s reason=%s boot=%s gen=%s",
            table, deleted, kept, reason, boot_id, gen,
        )
    except Exception:
        pass


def compact_world_queues(reason, boot_id=None, gen=None, actions_keep=None, commands_keep=None):
    """Cap persisted command and action tables with a logged reason.

    Called at wake and when an insert would grow past the cap, so a backlog
    cannot build up again and a later wake cannot iterate or serialize it.
    """
    reason = str(reason or "queue over cap").strip() or "queue over cap"
    actions_keep = BODY_ACTIONS_CAP if actions_keep is None else actions_keep
    commands_keep = BODY_COMMANDS_CAP if commands_keep is None else commands_keep
    actions_deleted = 0
    commands_deleted = 0
    with LOCK, database() as db:
        try:
            db.execute("CREATE INDEX IF NOT EXISTS body_actions_at ON body_actions(at)")
            db.execute("CREATE INDEX IF NOT EXISTS body_commands_requested_at ON body_commands(requested_at)")
        except Exception:
            pass
        actions_deleted = _trim_table(db, "body_actions", "at", actions_keep)
        commands_deleted = _trim_table(db, "body_commands", "requested_at", commands_keep)
    if actions_deleted:
        _log_queue_trim("body_actions", actions_deleted, actions_keep, reason, boot_id, gen)
    if commands_deleted:
        _log_queue_trim("body_commands", commands_deleted, commands_keep, reason, boot_id, gen)
    return {
        "ok": True,
        "reason": reason,
        "actions_deleted": actions_deleted,
        "commands_deleted": commands_deleted,
        "actions_keep": actions_keep,
        "commands_keep": commands_keep,
    }


def expire_queued_body_commands(reason, boot_id=None, gen=None):
    """Cancel queued body commands left from a previous boot or gen.

    Called at wake / process start so a leftover pad command cannot run
    after a restart. One DELETE, a short sample of cancelled ids, a
    summary log, then compact body_actions so the history log cannot
    stay huge. Does not log every id and does not hold LOCK across logging.
    """
    import logging
    reason = str(reason or "previous boot ended").strip() or "previous boot ended"
    expired = []
    expired_n = 0
    with LOCK, database() as db:
        try:
            expired_n = int(db.execute("SELECT COUNT(*) AS n FROM body_commands").fetchone()[0] or 0)
        except Exception:
            expired_n = 0
        if expired_n:
            for row in db.execute(
                "SELECT command_id, requested_at, data FROM body_commands ORDER BY requested_at, rowid LIMIT 8"
            ):
                try:
                    data = json.loads(row["data"]) if row["data"] else {}
                except Exception:
                    data = {}
                if not isinstance(data, dict):
                    data = {}
                expired.append({
                    "command_id": row["command_id"],
                    "requested_at": row["requested_at"],
                    "action": data.get("action"),
                    "target": data.get("target"),
                })
            db.execute("DELETE FROM body_commands")
    log = logging.getLogger("WORLD_STATE")
    if expired_n:
        try:
            log.info(
                "[expire-commands] cancelled %s queued command(s): %s boot=%s gen=%s sample=%s",
                expired_n, reason, boot_id, gen, [item.get("command_id") for item in expired],
            )
        except Exception:
            pass
    compact = compact_world_queues(reason, boot_id=boot_id, gen=gen)
    return {
        "ok": True,
        "expired": expired,
        "expired_count": expired_n,
        "reason": reason,
        "boot_id": boot_id,
        "gen": gen,
        "compact": compact,
    }


def read_command(command_id=None):
    """Read a stored attempt without issuing, retrying, or adopting it this turn."""
    if command_id is not None and (not isinstance(command_id,str) or not 1 <= len(command_id) <= 100):
        raise ValueError('command_id must be a nonempty string of at most 100 characters.')
    with LOCK, database() as db:
        row = db.execute('SELECT data FROM body_commands WHERE command_id=?', (command_id,)).fetchone() if command_id else db.execute(
            'SELECT data FROM body_commands ORDER BY requested_at DESC, rowid DESC LIMIT 1').fetchone()
        stored = json.loads(row['data']) if row else None
        if not stored and command_id is None:
            row = db.execute("""SELECT json_extract(data,'$.command_id') AS id
                FROM body_actions WHERE json_extract(data,'$.source')='astra_choice'
                AND json_extract(data,'$.action') IN ('attend','approach')
                AND json_extract(data,'$.target') IN ('ball','palette')
                AND json_extract(data,'$.command_id') NOT IN ('','null')
                GROUP BY json_extract(data,'$.command_id') ORDER BY MIN(at) DESC LIMIT 1""").fetchone()
            command_id = row['id'] if row else None
        rows = [] if stored or command_id is None else [json.loads(row['data']) for row in db.execute(
            "SELECT data FROM body_actions WHERE json_extract(data,'$.command_id')=? ORDER BY at",(command_id,))]
    origin = 'saved_request'
    if not stored:
        # Older versions stored renderer events but not the request. Retain that
        # distinction: an observed dispatch time is not a known request time.
        rows = [r for r in rows if r.get('action') in ('attend','approach') and r.get('target') in ('ball','palette')]
        identities = {(r.get('action'),r.get('target'),r.get('publisher_id'),r.get('source')) for r in rows}
        if len(identities) != 1:
            candidates = []
            if command_id and not identities:
                with LOCK, database() as db:
                    candidates = [row['id'] for row in db.execute("""SELECT id, MAX(at) AS last_at FROM (
                        SELECT command_id AS id, requested_at AS at FROM body_commands
                        UNION ALL SELECT json_extract(data,'$.command_id') AS id, at FROM body_actions
                        WHERE json_extract(data,'$.action') IN ('attend','approach')
                        AND json_extract(data,'$.source')='astra_choice'
                    ) WHERE instr(id,?)=1 GROUP BY id ORDER BY last_at DESC LIMIT 4""",(command_id,))]
            return {'read_only':True,'found':False,'command_id':command_id,
                    'reason':'ambiguous_command_records' if identities else 'no_saved_command',
                    'completion_status':'unknown','movement_completed':None,
                    'candidate_command_ids':candidates,
                    'candidate_records':[read_command(candidate) for candidate in candidates],
                    'movement_requested_now':False,
                    'interpretation':'No exact record was resolved. This does not prove that an action failed or never happened. Candidates are not selected; read the full requested ID to check.'}
        action,target,publisher,source = next(iter(identities))
        stored = {'command_id':command_id,'action':action,'target':target,'publisher_id':publisher,
                  'source':source,'requested_at':None}
        origin = 'renderer_events_only'
    current = snapshot()
    result = command_outcome({**stored,'requested_at':stored.get('requested_at') or 0},current)
    if result['completion_status']=='pending' and (not current.get('body_live') or
            (stored.get('publisher_id') and stored['publisher_id'] != current.get('publisher_id'))):
        result = {**result,'completion_status':'unconfirmed',
                  'observation_limit':'No fresh matching publisher. Missing completion evidence does not prove failure.'}
    return {'read_only':True,'found':True,'historical_command':stored,'record_source':origin,
            **result,'movement_requested_now':False,
            'current_observation':{'body_live':current.get('body_live',False),
                'publisher_id':current.get('publisher_id'),
                'same_publisher':bool(stored.get('publisher_id') and stored['publisher_id']==current.get('publisher_id')),
                'attention':current.get('attention'),
                'recorded_action_state_observed_now':result.get('current_state_confirms',False)},
            'interpretation':'This reads a saved attempt. Historical completion does not establish current attention or posture. No new action was requested.'}


OBJECT_VERBS = ('take', 'place', 'drop', 'fill', 'push')   # ubturnlook73: a body 'done' for these is a completed action
# ubturnlook75: a pad goal whose last step is an object verb closes only on that verb's own 'done'
# (or the learned slot's done for it), or on a hard failure. Progress lines in between -- a walk's
# "already at ball, then pick", the take before a place -- no longer end the wait as if finished.
PAD_GOAL_HARD = ('failed', 'refused', 'off', 'out-of-reach', 'out_of_reach', 'never-saw-it', 'lost', 'blocked')
_VERB_NORM = {'pick': 'take', 'pick_up': 'take', 'grab': 'take', 'take': 'take',
              'place': 'place', 'put': 'place', 'put_down': 'place',
              'drop': 'drop', 'let_go': 'drop', 'fill': 'fill', 'push': 'push'}


def pad_goal_close_on():
    """ASTRA_PAD_GOAL_CLOSE (ubturnlook75, default on; "0" restores build 74)."""
    return os.environ.get('ASTRA_PAD_GOAL_CLOSE', '1').strip() != '0'


def verb_norm(verb):
    return _VERB_NORM.get(str(verb or '').strip().lower(), '')


def pad_goal_final(payload):
    """The object verb that finishes a pad goal chain ('take', 'place', ...), or '' when the
    chain does not end on an object verb (a walk, a sit, a touch). Any object, any surface."""
    if not isinstance(payload, dict) or not isinstance(payload.get('goal'), dict):
        return ''
    goal = payload['goal']
    chain = [goal] + [g for g in (goal.get('following') or []) if isinstance(g, dict) and not g.get('control')]
    return verb_norm(chain[-1].get('action')) if chain else ''


def _pad_goal_terminal(records, cid, final):
    """ubturnlook75: the row that ends a pad goal: its final verb done, else a hard failure, else None."""
    mine = [row for row in records if row.get('command_id') == cid]
    done = next((row for row in mine if row.get('outcome') == 'done' and (
                 verb_norm(row.get('action') or row.get('verb')) == final or verb_norm(row.get('goalDone')) == final)), None)
    if done is not None:
        return done
    return next((row for row in mine if row.get('outcome') in PAD_GOAL_HARD), None)
HAND_OPS = ('hand_contact', 'touch_self')   # object_touch_pkg: checked in object_touch.world_hand before they get here
PAD_OPS = ('pad',)   # body_controller_pkg: checked in body_pad.world_pad before it gets here (ASTRA_BODY_PAD)


_SM_EFFECTS = {"mtime": None, "model": None, "fitting": False}


_SM_REFIT_S = 1800.0


def _sm_effects_refit(p):
    """effects_outcomes_r27 (ASTRA_EFFECT_OUTCOMES): start one background refit when the saved fit has no result classes
    or is older than _SM_REFIT_S. The command in hand goes on with the fit it has. Never raises."""
    import threading
    import self_map  # noqa: PLC0415
    import sm_debug  # noqa: PLC0415
    try:
        if _SM_EFFECTS["fitting"]:
            return False
        m = _SM_EFFECTS["model"] or {}
        try:
            age = time.time() - os.path.getmtime(p)
        except OSError:
            return False   # no fit yet: _sm_effects_model already starts the first one
        if m.get("outcomes_version") == 1 and age < _SM_REFIT_S:
            return False
        _SM_EFFECTS["fitting"] = True
        sm_debug.line("effect model", "refit started (background)", reason=("no result classes" if m.get("outcomes_version") != 1 else "fit is %d s old" % age))

        def _fit():
            try:
                import effects  # noqa: PLC0415
                model = effects.fit()
                self_map._atomic_json("effects_fit.json", model)
                sm_debug.line("effect model", "refit saved", cases=model.get("cases"), results=model.get("result_totals"),
                              review=len(model.get("review") or []))
            except Exception as e:  # noqa: BLE001
                sm_debug.exc("effect model", "background refit", e)
            finally:
                _SM_EFFECTS["fitting"] = False
        threading.Thread(target=_fit, name="effects-refit", daemon=True).start()
        return True
    except Exception as e:  # noqa: BLE001
        _SM_EFFECTS["fitting"] = False
        sm_debug.exc("effect model", "_sm_effects_refit", e)
        return False


def _sm_sub_outcomes(command, result):
    """effects_outcomes_r27: the parts of this command the body logged on their own (take / touch / hand_contact rows
    with a terminal outcome, other action than the command's), by command id, else in its time window. Read only."""
    try:
        t0 = float(command.get('requested_at') or 0)
        rows = body_history(limit=40, since=t0)
        main = command.get('action')
        out = []
        for r in sorted(rows, key=lambda row: row.get('at', 0)):
            if r.get('action') in (None, '', main) or r.get('outcome') in (None, '', 'requested', 'dispatched'):
                continue
            cid = r.get('command_id')
            if cid and cid != command.get('command_id'):
                continue
            out.append({'action': r.get('action'), 'target': r.get('target'), 'outcome': r.get('outcome'),
                        'said': str(r.get('said') or '')[:160], 'by': 'command_id' if cid else 'time'})
        return out[:6]
    except Exception as e:  # noqa: BLE001
        import sm_debug  # noqa: PLC0415
        sm_debug.exc('episode close', '_sm_sub_outcomes', e)
        return []


def _sm_effects_model():
    """selfmap_r26 ASTRA_EFFECT_MODEL: the last saved fit (self_map/effects_fit.json); a missing fit starts one in the
    background and this command goes on without it."""
    import threading
    import self_map  # noqa: PLC0415
    import sm_debug  # noqa: PLC0415
    p = os.path.join(self_map.data_dir(), "effects_fit.json")
    try:
        m = os.path.getmtime(p)
        if m != _SM_EFFECTS["mtime"]:
            with open(p, encoding="utf-8") as f:
                _SM_EFFECTS["model"] = json.load(f)
            _SM_EFFECTS["mtime"] = m
            sm_debug.line("effect model", "loaded effects_fit.json", cases=(_SM_EFFECTS["model"] or {}).get("cases"))
    except OSError:
        if not _SM_EFFECTS["fitting"]:
            _SM_EFFECTS["fitting"] = True
            sm_debug.line("effect model", "no effects_fit.json yet; fitting in the background (this command goes on without it)")

            def _fit():
                try:
                    import effects  # noqa: PLC0415
                    os.makedirs(self_map.data_dir(), exist_ok=True)
                    self_map._atomic_json("effects_fit.json", effects.fit())
                    sm_debug.line("effect model", "background fit saved")
                except Exception as e:  # noqa: BLE001
                    sm_debug.exc("effect model", "background fit", e)
            threading.Thread(target=_fit, name="effects-fit", daemon=True).start()
    except ValueError as e:
        sm_debug.exc("effect model", "read effects_fit.json", e)
    if os.environ.get('ASTRA_EFFECT_OUTCOMES', '0') == '1':   # effects_outcomes_r27: a fit without result classes, or
        _sm_effects_refit(p)                                    # older than 30 min, is refitted in the background
    return _SM_EFFECTS["model"]


def _sm_episode_open(command, world, obj):
    """selfmap_r26 ASTRA_SELF_EPISODES: the command, the prediction made before it, and the body before. Never raises;
    never changes the command."""
    try:
        import self_map  # noqa: PLC0415
        pred = None
        if os.environ.get('ASTRA_EFFECT_MODEL', '0') == '1':
            import effects  # noqa: PLC0415
            pred = effects.predict(_sm_effects_model(), command['action'], command['target'])
            if pred:
                pred = {**pred, 'from': 'effect model'}
        if pred is None:
            pred = self_map.predict_outcome(command['action'], command['target'])
            if pred:
                pred = {**pred, 'from': 'earlier episodes'}
        view = None
        try:
            import percepts  # noqa: PLC0415
            ps = getattr(percepts.store(), 'predictions', None) or []
            if ps and time.time() - float(ps[-1].get('at') or 0) < 5:
                view = ps[-1].get('prediction')
        except Exception as e:  # noqa: BLE001
            import sm_debug  # noqa: PLC0415
            sm_debug.exc('episode open', 'percepts view', e)
            view = None
        before = {'distance_m': obj.get('distance_m') if isinstance(obj, dict) else None,
                  'body_live': bool((world or {}).get('body_live'))}
        self_map.episode_open(command.get('command_id'), command.get('action'), command.get('target'),
                              prediction={**(pred or {'outcome': None, 'from': 'nothing yet'}), 'view': view},
                              before=before, t=command.get('requested_at'))
    except Exception as e:  # noqa: BLE001
        import sm_debug  # noqa: PLC0415
        sm_debug.exc('episode open', '_sm_episode_open', e)


def _sm_episode_close(command, result):
    try:
        import self_map  # noqa: PLC0415
        self_map.episode_close(command.get('command_id'),
                               {k: result.get(k) for k in ('movement_completed', 'outcome', 'body_result',
                                                           'completion_status', 'dispatched_at')})
        if os.environ.get('ASTRA_EFFECT_OUTCOMES', '0') == '1':   # effects_outcomes_r27: the parts that fell short too
            self_map.episode_subs(command.get('command_id'), _sm_sub_outcomes(command, result))
    except Exception as e:  # noqa: BLE001
        import sm_debug  # noqa: PLC0415
        sm_debug.exc('episode close', '_sm_episode_close', e)


def record_command_receipt(event):
    """Write a server-side terminal body_actions row when the body page never claimed
    the command. Uses only the failure already known here; does not invent a page outcome."""
    if not isinstance(event, dict) or not isinstance(event.get('event_id'), str):
        return
    at = event.get('at', time.time())
    payload = dict(event)
    payload['at'] = at
    trimmed = 0
    with LOCK, database() as db:
        db.execute('INSERT OR IGNORE INTO body_actions VALUES (?,?,?)',
                   (payload['event_id'], at, json.dumps(payload)))
        trimmed = _trim_table(db, "body_actions", "at", BODY_ACTIONS_CAP)
    if trimmed:
        _log_queue_trim("body_actions", trimmed, BODY_ACTIONS_CAP, "insert over cap")


def _unclaimed_command_result(row, req, started, action, identity, reason):
    """Honest failed receipt when dispatch did not reach a live publisher (or was not live)."""
    import action_outbox
    cmd_id = row.get('command_id') or ('outbox:' + req['request_id'])
    command = {'command_id': cmd_id, 'action': action, 'target': identity,
               'publisher_id': row.get('recipient_publisher'),
               'source': 'astra_choice', 'deliberate_model_choice': True,
               'requested_at': started, 'request_id': req['request_id'],
               'reason': 'Astra selected the native world tool in this turn.'}
    trimmed = 0
    with LOCK, database() as db:
        db.execute('INSERT OR IGNORE INTO body_commands VALUES (?,?,?)',
                   (command['command_id'], started, json.dumps(command)))
        trimmed = _trim_table(db, "body_commands", "requested_at", BODY_COMMANDS_CAP)
    if trimmed:
        _log_queue_trim("body_commands", trimmed, BODY_COMMANDS_CAP, "insert over cap")
    text = reason if str(reason).endswith('.') else str(reason) + '.'
    record_command_receipt({
        'event_id': 'local:' + req['request_id'],
        'at': time.time(),
        'source': 'astra_choice',
        'publisher_id': command.get('publisher_id') or '',
        'action': action,
        'target': identity,
        'command_id': command['command_id'],
        'outcome': 'failed',
        'said': text[:1200],
    })
    try:
        action_outbox.reconcile(req['request_id'])
    except Exception:  # noqa: BLE001
        pass
    return {'queued': False, 'completed': False, 'outcome': 'failed',
            'completion_status': 'failed', 'command': command, 'text': text,
            'world': snapshot()}



# Seek verbs that walk to or grasp a thing. If the hand slot already holds
# that same world thing ID, do not dispatch again (the body's distance to
# the thing's last-known place can look far even when it is in the hand).
_SEEK_HELD = ('approach', 'take', 'hand_contact', 'touch')


def _slot_id(value) -> str:
    """World thing ID from the hand slot or an identity, or empty."""
    if value is None or isinstance(value, (int, float, bool)):
        return ""
    if isinstance(value, dict):
        value = value.get("id") or value.get("heldId") or ""
    s = str(value or "").strip()
    if not s or s.lower() in {"none", "null", "nothing", "undefined"}:
        return ""
    return s.replace(" ", "_")


def already_holding_identity(action, identity, carrying):
    """Refusal text if this seek targets the ID already in the hand, else None."""
    if action not in _SEEK_HELD:
        return None
    held = _slot_id(carrying)
    ident = _slot_id(identity)
    if held and ident and held.lower() == ident.lower():
        name = held.replace("_", " ")
        return f"already holding the {name}. No movement was requested."
    return None


def _live_held_slot() -> str:
    try:
        import receipt_self_check  # type: ignore
        return receipt_self_check.live_carrying() or ""
    except Exception:
        pass
    try:
        import interoception  # type: ignore
        st = interoception.read() or {}
        w = st.get("world") if isinstance(st.get("world"), dict) else {}
        return _slot_id(w.get("carrying"))
    except Exception:
        return ""



def locative_place_dest(text=None):
    """Dest surface from this turn's locative ('put it on the desk' -> desk)."""
    try:
        import body_pad
        src = text if text is not None else body_pad.current_turn_user_text()
        parsed = body_pad.parse_command_chain(src) if src else {}
    except Exception:
        parsed, src = {}, text or ""
    goals = []
    if isinstance(parsed, dict):
        for key in ("goals", "segments", "commands", "chain"):
            if isinstance(parsed.get(key), list):
                goals = parsed[key]
                break
        if not goals and parsed.get("action") == "place" and parsed.get("target"):
            goals = [parsed]
    for g in goals:
        if not isinstance(g, dict):
            continue
        if str(g.get("action") or "").lower() == "place":
            dest = str(g.get("target") or "").strip().lower().replace(" ", "_")
            if dest and dest not in {"it", "this", "that", "them", "here", "there"}:
                return dest
    import re
    m = re.search(
        r"\b(?:put|place|places|placing)\b[^.!?]{0,80}?\b(?:on|onto|in|into|at)\s+(?:the\s+)?([a-z][a-z0-9_-]*)",
        str(src or ""),
        re.I,
    )
    if m:
        dest = m.group(1).lower().replace(" ", "_")
        if dest not in {"it", "this", "that", "them", "here", "there", "the"}:
            return dest
    return ""


def place_dest_identity(identity, carrying=None):
    """Place identity is the dest surface. If the caller named the held thing, use the locative dest."""
    ident = str(identity or "").strip().lower().replace(" ", "_")
    if ident in {"it", "this", "that", "them"}:
        ident = ""
    held = str(carrying if carrying is not None else _live_held_slot() or "").strip().lower().replace(" ", "_")
    if ident and ident != held:
        return ident
    dest = locative_place_dest()
    return dest or ident


# ASTRA_PLACE_FLOOR_DROP: "put it on the floor" is a drop. The floor is never a room thing, so place resolved the locative
# 'floor' from the request, raised "floor is not in the live room report" about a word she never typed, and she repeated the
# call (28 times in 7 days, 10 in one turn). The floor now means drop, and a not-found error lists what IS in the report.
_FLOOR_WORDS = frozenset({'floor', 'the_floor', 'ground', 'the_ground'})


def _floor_drop_on():
    return os.environ.get('ASTRA_PLACE_FLOOR_DROP', '0').strip() == '1'


def _is_floor(identity):
    return str(identity or '').strip().lower().replace(' ', '_') in _FLOOR_WORDS


def _not_in_room(identity):
    base = f'{identity} is not in the live room report. Inspect the world for what is there.'
    if not _floor_drop_on():
        return base
    with LOCK:
        room = (_BODY.get('room') or {})
    ids = [str(t.get('id')) for t in room.get('things', []) if t.get('id')]
    return (f'{identity} is not in the live room report. ' + ('Things in it: ' + ', '.join(ids[:40]) + '. ' if ids else '')
            + 'To put what is in my hand on the floor, use drop; place takes one of those surfaces.')


def command(action, identity, payload=None):
    """Deliver an existing body intent. Delivery is not completion."""
    try:   # fix178 ASTRA_AGENCY_WORKSHOP: an open trial may delay or turn this move (workshop copies only)
        import agency_workshop as _aw  # noqa: PLC0415
        if _aw.on():
            payload = _aw.perturb(action, identity, payload)
    except Exception:  # noqa: BLE001
        pass
    import urllib.request
    room_thing = None
    if (action in HAND_OPS or action in PAD_OPS) and payload is not None:
        pass
    elif action == 'take':
        pass   # fix49: native world.take; the vessel already has this verb
    elif action == 'drop':
        pass   # release the held slot onto the floor; the vessel already has this verb
    elif action == 'place':
        # identity is the dest surface (same IDs as d.place(destId)), not the held thing.
        if room_on() and identity not in ('ball', 'palette'):
            room_thing = _room_thing(identity)
            if room_thing is None:
                if _floor_drop_on() and _is_floor(identity):
                    action, identity = 'drop', ''
                else:
                    raise ValueError(_not_in_room(identity))
    elif room_on() and identity not in ('ball', 'palette') and action in ('attend', 'approach', 'sit'):
        room_thing = _room_thing(identity)
        if room_thing is None:
            raise ValueError(_not_in_room(identity))
        if action == 'sit' and 'sit' not in room_thing['uses']:
            raise ValueError(f'{identity} is not something to sit on.')
    elif action not in ('attend', 'approach') or identity not in ('ball', 'palette'):
        raise ValueError('Unknown world movement.')
    world = snapshot()
    import action_outbox
    import body_telemetry
    owner = body_telemetry.owner()
    held_msg = already_holding_identity(action, identity, _live_held_slot())
    if held_msg:
        return {'queued': False, 'completed': False, 'already_holding': True, 'world': world,
                'text': held_msg}
    if not held_msg and action == 'pad':   # ASTRA_BODY_RELEASE: a pad pick-up of what is already in the hand starts no walk
        try:
            import body_release  # noqa: PLC0415
            held_msg = body_release.pad_already_holding(payload, _live_held_slot())
        except Exception:  # noqa: BLE001
            held_msg = None
        if held_msg:
            return {'queued': False, 'completed': False, 'already_holding': True, 'world': world,
                    'text': held_msg}
    if action == 'place':
        dest = place_dest_identity(identity, _live_held_slot())
        if dest and dest != str(identity or "").strip().lower().replace(" ", "_"):
            identity = dest
            if room_on() and identity not in ('ball', 'palette'):
                room_thing = _room_thing(identity)
                if room_thing is None:
                    if _floor_drop_on() and _is_floor(identity):
                        action, identity = 'drop', ''
                    else:
                        raise ValueError(_not_in_room(identity))
    obj = room_thing
    if obj is None and not (action in HAND_OPS or action in PAD_OPS or action == 'drop'):
        obj = next((o for o in world['objects'] if o['id'] == identity), None)
    if world['body_live'] and action == 'approach' and obj and obj.get('distance_m') is not None and obj['distance_m'] <= .8:
        return {'queued': False, 'completed': False, 'already_in_reach': True, 'world': world,
                'text': f'{identity} is already within reach at {obj["distance_m"]} m. No movement was requested.'}
    # W05: the request is durable before it is sent, preconditions are checked
    # at dispatch, and the send is bracketed so a crash on either side of it
    # leaves an honest row (queued, or unconfirmed with candidates), never a
    # blind re-send under a new id.
    started = time.time()
    req = action_outbox.request(action, identity, source='astra_choice', authorisation='native_choice',
                                publisher_id=world.get('publisher_id'), ownership_epoch=body_telemetry.epoch(),
                                expiry_s=30, reason='Astra selected the native world tool', now=started,
                                **({'payload': payload} if payload else {}))
    delivery = {}
    def _send(op):
        nonlocal delivery
        payload = {**op, 'hold': (op['hold'] if action in PAD_OPS and op.get('hold') else 15 if action == 'attend' else 8)}
        req_http = urllib.request.Request('http://127.0.0.1:5000/vessel/command',
            data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req_http, timeout=5) as response:
            delivery = json.load(response)
        return (delivery.get('intents') or [{}])[0]
    def _no_send(op):
        raise RuntimeError('not sent: no live body publisher')
    if not world['body_live'] or not owner:
        # A mid-turn check-in stall is often a few seconds; wait briefly for a
        # fresh publisher before treating the body as gone (ASTRA_BODY_CLAIM_WAIT_S).
        if body_telemetry.wait_for_fresh_claim():
            world = snapshot()
            owner = body_telemetry.owner()
    if not world['body_live'] or not owner:
        row = action_outbox.dispatch(req['request_id'], _no_send, live=world, epoch=body_telemetry.epoch(), now=started)
        reason = (body_telemetry.no_body_driver_reason()
                  if (not world['body_live'] or not owner)
                  else 'No live body publisher claimed this command. No movement was requested.')
        if row.get('reason_last'):
            reason = f"No movement was requested: {row['reason_last']}."
        return _unclaimed_command_result(row, req, started, action, identity, reason)
    row = action_outbox.dispatch(req['request_id'], _send, live=world, epoch=body_telemetry.epoch(), now=started)
    if row['status'] != 'dispatched' or not row.get('recipient_publisher'):
        reason = f"No movement was requested: {row.get('reason_last') or 'no live body publisher claimed this command'}."
        return _unclaimed_command_result(row, req, started, action, identity, reason)
    delivered = {'id': row.get('command_id'), 'recipient_publisher': row.get('recipient_publisher')}
    command = {'command_id': delivered.get('id'), 'action': action, 'target': identity,
               'publisher_id':delivered.get('recipient_publisher'),
               'source': 'astra_choice', 'deliberate_model_choice': True,
               'requested_at': started, 'request_id': req['request_id'],
               'reason': 'Astra selected the native world tool in this turn.'}
    if action in PAD_OPS and pad_goal_close_on():   # ubturnlook75: stored with the command, so a late read closes the same way
        _gf = pad_goal_final(payload)
        if _gf:
            command['goal_final'] = _gf
    if command['command_id']:
        trimmed = 0
        with LOCK, database() as db:
            db.execute('INSERT OR IGNORE INTO body_commands VALUES (?,?,?)',
                       (command['command_id'],started,json.dumps(command)))
            trimmed = _trim_table(db, "body_commands", "requested_at", BODY_COMMANDS_CAP)
        if trimmed:
            _log_queue_trim("body_commands", trimmed, BODY_COMMANDS_CAP, "insert over cap")
    if os.environ.get('ASTRA_SELF_EPISODES', '0') == '1':   # selfmap_r26: the episode opens (a record only)
        _sm_episode_open(command, world, obj)
    try:   # fix176 ASTRA_MOVE_INTENT: the move is logged with her words (if any) and the body before
        import move_intent as _mi  # noqa: PLC0415
        _mi.announce(command)
    except Exception:  # noqa: BLE001
        pass
    deadline = time.monotonic() + (pad_answer_s() if action in PAD_OPS else 10)   # body_controller_pkg: a pad op runs up to 10 s; padlate_pkg: ASTRA_PAD_ANSWER_S
    result = {'movement_completed':False,'outcome':None,'completion_status':'pending','dispatched_at':None}
    _brw_t0 = time.monotonic()   # ASTRA_BODY_RECEIPT_FAST (Wren for Jasper, 4 Dec 2026): a person never waits behind this loop
    _brw_cut = None
    while time.monotonic() < deadline:
        current = snapshot()
        result = command_outcome(command, current)
        if result['completion_status'] != 'pending':
            if os.environ.get('ASTRA_SELF_EPISODES', '0') == '1':   # selfmap_r26: the outcome joins the episode
                _sm_episode_close(command, result)
            try:
                action_outbox.reconcile(req['request_id'])
                action_outbox.reconcile()   # also close other running rows that now have a terminal receipt
            except Exception:  # noqa: BLE001
                pass
            try:   # fix176 ASTRA_MOVE_INTENT: expected vs what happened, back in the tool result
                result = {**result, **__import__('move_intent').settle(command, result)}
            except Exception:  # noqa: BLE001
                pass
            return {'queued':True, 'completed':result['movement_completed'], 'command':command,
                    **result, 'world':current,
                    'text':f"The body reported {result['outcome']}; completion status: {result['completion_status']}."}
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            import body_receipt_wait as _brw  # noqa: PLC0415
            _brw_cut = _brw.should_stop(time.monotonic() - _brw_t0)
        except Exception:  # noqa: BLE001
            _brw_cut = None
        if _brw_cut:
            break
        # Event-driven: wake as soon as a receipt is posted; 0.2 s is only a backstop poll.
        wait_body_receipt(min(0.2, remaining))
        _RECEIPT.clear()
    try:
        action_outbox.reconcile()   # close any running rows whose terminal receipt arrived after an earlier wait
    except Exception:  # noqa: BLE001
        pass
    try:   # fix176 ASTRA_MOVE_INTENT: no answer in time is 'unclear', never a match
        result = {**result, **__import__('move_intent').settle(command, result)}
    except Exception:  # noqa: BLE001
        pass
    _brw_text = f'Requested {action} {identity}. Inspect the live world to check the result.'
    _brw_extra = {}
    if _brw_cut:   # ASTRA_BODY_RECEIPT_FAST: delivered and still pending; told plainly, never dropped or re-sent
        import body_receipt_wait as _brw  # noqa: PLC0415
        _el = time.monotonic() - _brw_t0
        _brw_text = _brw.note(action, identity, _el, _brw_cut)
        _brw_extra = {'body_wait_cut': _brw_cut}
        _brw.log_cut(action, identity, _el, _brw_cut)
    return {'queued': True, 'completed': False, 'command': command, 'delivery': delivery, **result, **_brw_extra,
            'text': _brw_text}



def pad_answer_s():
    """padlate_pkg (Wren for Jasper, 16 Nov 2026): how long a pad command waits for the body page's answer.
    ASTRA_PAD_ANSWER_S, default 30 (the page takes about 14 s to pick a command up; the old wait was 14 s), 5-120."""
    try:
        return max(5.0, min(120.0, float(os.environ.get('ASTRA_PAD_ANSWER_S', '30'))))
    except ValueError:
        return 30.0


def _nearest_window():
    with LOCK:
        room = (_BODY.get('room') or {})
    openings = [t for t in room.get('things', []) if t['id'] in ('window_left', 'window_right', 'door')]
    if not openings:
        raise ValueError('No window is in the live room report.')
    return min(openings, key=lambda t: t['distance_m'])['id']


def tool(action, identity='ball', colour=None, revision=None, hand=None, part=None, inputs=None):
    if action == 'pad':   # body_controller_pkg: offered only under ASTRA_BODY_PAD
        import body_pad
        if not body_pad.on():
            return {'queued': False, 'text': 'the controller is not switched on on this run. Nothing was sent.'}
        return body_pad.world_pad(inputs)
    if action in ('touch', 'touch_self'):   # object_touch_pkg: offered only under ASTRA_HAND_CONTACT / ASTRA_TOUCH_REACHABLE
        import object_touch
        return object_touch.world_hand(action, identity, hand=hand, part=part)
    if action == 'inspect':
        snap = snapshot()
        try:   # ASTRA_OBJECT_PROFILES: the catalogue facts for what the room report lists ({} untouched when off)
            import object_profiles
            if object_profiles.on():
                snap = object_profiles.annotate(snap)
        except Exception:  # noqa: BLE001
            pass
        return snap
    if room_on() and action in ROOM_ACTIONS:
        # ASTRA_ROOM_REAL: the three room actions are the body verbs the vessel already has (VESSEL_ACTIONS).
        target = {'look_out_window': _nearest_window, 'sit_on_bed': lambda: 'bed', 'go_to_desk': lambda: 'desk'}[action]()
        result = command(ROOM_ACTIONS[action], target)
        result['room_action'] = {'asked': action, 'sent': ROOM_ACTIONS[action], 'target': target}
        return result
    if action == 'colour':
        return apply_colour(identity, colour, revision)
    return command(action, identity)
