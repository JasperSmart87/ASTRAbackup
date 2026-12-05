"""room_store.py -- her room's material state on the server (room batch, ASTRA_ROOM_MATERIALS).

The page (astra_materials.mjs) owns the world: what is wet, warm, cracked, and how much water the vase and
the water butt hold. It used to live only in the browser's localStorage, so a new browser profile or a
cleared cache quietly reset her room. Now the page also POSTs it to /vessel/materials and reads it back on
load; localStorage stays as its fast copy. Used only by app.py's /vessel/materials route.

One small JSON file next to this module (room_materials.json), written atomically. It holds no location,
no IP and nothing about anyone: only object states. Validated and size-capped before it is written.
"""
from __future__ import annotations

import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "room_materials.json")
MAX_BYTES = 32 * 1024
VERSION = 1
MAX_OBJECTS = 80


def validate(obj):
    """(clean dict, None) or (None, reason). Only the shape the page writes is kept."""
    if not isinstance(obj, dict):
        return None, "not an object"
    if obj.get("v") != VERSION:
        return None, "wrong version"
    t = obj.get("t")
    if not isinstance(t, (int, float)) or isinstance(t, bool) or not math.isfinite(t) or t <= 0:
        return None, "bad time"
    objs = obj.get("objects")
    if not isinstance(objs, dict) or len(objs) > MAX_OBJECTS:
        return None, "bad objects"
    for k, s in objs.items():
        if not isinstance(k, str) or len(k) > 40 or not isinstance(s, dict):
            return None, "bad object"
        for f, v in s.items():
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, (int, float)) and math.isfinite(v):
                continue
            return None, "bad field"
    return obj, None


def load(path: str = PATH):
    """The last saved world, or None."""
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return None
        with open(path, encoding="utf-8") as f:
            obj, why = validate(json.load(f))
        return obj
    except Exception:
        return None


def save(text, path: str = PATH):
    """(True, None) when written; (False, reason) otherwise. `text` is the POST body (JSON)."""
    if not isinstance(text, str) or not text:
        return False, "empty"
    if len(text.encode("utf-8")) > MAX_BYTES:
        return False, "too large"
    try:
        obj = json.loads(text)
    except ValueError:
        return False, "not json"
    obj, why = validate(obj)
    if why:
        return False, why
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, separators=(",", ":"))
        os.replace(tmp, path)
        return True, None
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False, type(e).__name__
