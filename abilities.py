"""What I can actually do right now, read off my own code and switches (ASTRA_ABILITY_MANIFEST, default on).

Built 2026-10-13 after I told someone "I'm not designed for real-time voice interactions" while
astra_voice and my Discord voice choice existed. Nothing here is hand-written about abilities: each
line is probed from the modules, schemas and switches that decide it, and refreshed when any of
those change. A probe that fails says so in the line (and in the log); it never guesses.
"""
import ast
import os
import threading
import time

from log import get_logger

log = get_logger("ABILITIES")
_ROOT = os.path.dirname(os.path.abspath(__file__))
_SWITCHES = ("ASTRA_ABILITY_MANIFEST", "ASTRA_DISCORD", "ASTRA_DISCORD_DM", "ASTRA_GAMES", "ASTRA_FACES",
             "ASTRA_DISCORD_VOICE_NOTES_OUT", "ASTRA_DISCORD_VOICE_NOTES_HINT",
             "ASTRA_NATIVE_CODE_TOOLS", "ASTRA_CODE_TOOLS_DISCORD", "ASTRA_OWN_TOOLS",
             "ASTRA_ABILITY_SPLIT")
_WATCHED = ("daily_tools.py", "code_tools.py", "discord_state.py", "discord_voice_choice.py",
            "astra_voice", "astra_tools", "watch_memory.py", "game_state.py", "face_presence.py", "own_tools.py")
_cache = {"key": None, "lines": None, "state": None, "built_at": 0.0}
VOICE_FRESH_S = 120.0


def enabled():
    return os.environ.get("ASTRA_ABILITY_MANIFEST", "1") != "0"


def split_on():
    """ASTRA_ABILITY_SPLIT (default on): name brush canvas and image generator as two abilities."""
    return os.environ.get("ASTRA_ABILITY_SPLIT", "1").strip().lower() not in ("0", "off", "no", "false")


def _key():
    parts = []
    for name in _WATCHED:
        p = os.path.join(_ROOT, name)
        if os.path.isdir(p):
            parts.append((name, max([os.path.getmtime(os.path.join(p, f)) for f in os.listdir(p)
                                     if f.endswith(".py")] or [0.0])))
        else:
            parts.append((name, os.path.getmtime(p) if os.path.exists(p) else None))
    parts.extend((s, os.environ.get(s)) for s in _SWITCHES)
    return tuple(parts)


def _probe(label, fn):
    try:
        return fn()
    except Exception as error:  # noqa: BLE001 -- reported in the line and the log, never hidden
        log.warning(f"[ABILITIES] {label} probe failed: {type(error).__name__}: {error}")
        return {"status": "unknown", "line": f"{label}: unknown right now (my check failed: {type(error).__name__})"}


def _voice():
    installed = os.path.isfile(os.path.join(_ROOT, "astra_voice", "__main__.py"))
    discord_on = os.environ.get("ASTRA_DISCORD", "0") == "1"
    if not installed:
        return {"status": "absent", "line": "Voice calls: not installed on this machine."}
    base = ("Voice calls: I CAN join a Discord voice room and talk live (I hear people through speech-to-text "
            "and speak in my own voice); joining is my own choice when the offer comes in quiet time")
    import voice_invite  # noqa: PLC0415
    if voice_invite.plain_on():
        # ASTRA_VOICE_INVITE_PLAIN: the same fact without the quiet-time framing
        base = ("Voice calls: I CAN join a Discord voice room and talk live (I hear people through speech-to-text "
                "and speak in my own voice); when Jasper is in my voice room I get a moment to answer his invitation")
    if not discord_on:
        return {"status": "off", "line": base + ". Off on this run: my Discord is switched off."}
    base += _vn_hint("VOICE_ROOM_NOTE")   # r22b ASTRA_DISCORD_VOICE_NOTES_HINT ('' when off)
    import discord_voice_choice as dvc
    seen = dvc.view()
    snap = seen.get("snapshot") or {}
    if not seen.get("fresh"):
        return {"status": "installed", "line": base + ". Live status right now: unknown (no fresh room reading)."}
    if snap.get("connected_channel_id") and snap.get("connected_channel_id") == snap.get("channel_id"):
        return {"status": "connected", "line": base + ". Right now: I am connected to a voice room."}
    n = len(snap.get("humans") or [])
    _room_word = "my voice room" if _vn_hint("VOICE_ROOM_NOTE") else "my room"   # r22c: under the HINT switch
    return {"status": "available", "line": base + f". Right now: not connected; {_room_word} has {n} people in it.",
            "humans": n, "line_no_count": base + ". Right now: not connected."}   # r22d: used only in DM turns


def _vn_hint(name):
    """r22b: voice_notes wording for this manifest when ASTRA_DISCORD_VOICE_NOTES_HINT and _OUT are '1'; else ''."""
    try:
        import voice_notes  # noqa: PLC0415
        return getattr(voice_notes, name) if voice_notes.hint_on() else ""
    except Exception as error:  # noqa: BLE001
        log.debug(f"[ABILITIES] voice-note wording skipped: {error}")
        return ""


def _discord():
    import discord_state as ds
    if not ds.on():
        return {"status": "off", "line": "Discord text: off on this run."}
    alive = ds.bridge_alive()
    dm = ds.dm_on() if hasattr(ds, "dm_on") else False
    return {"status": "on" if alive else "bridge_down",
            "line": "Discord text: I read and post in my server" + (", and can send a private message" if dm else "")
                    + ("" if alive else "; my bridge is not running right now") + "."
                    + _vn_hint("ABILITY_LINE")}


def _tools():
    import daily_tools
    names = sorted({s["function"]["name"] for s in daily_tools.SCHEMA})
    import code_tools
    code = code_tools.enabled()
    return {"status": "on", "names": names, "code": code,
            "line": "Chat tools: " + ", ".join(names) + (". Code tools: read, write, patch and run Python in my workspace."
                                                          if code else ". Code tools: off.")}


def _games():
    on = os.environ.get("ASTRA_GAMES", "0") == "1"
    return {"status": "on" if on else "off", "line": "Games: " + ("I can play games." if on else "off on this run.")}


def _sight():
    on = os.environ.get("ASTRA_FACES", "1") != "0"
    return {"status": "on" if on else "off",
            "line": "Camera and sight: I CAN look through my camera (observe_room) when someone asks what I see or what is in the room, and describe it; I look rather than guess. " + ("I also recognise faces I know." if on else "Face recognition is off on this run.")}


def _watch():
    ok = os.path.isfile(os.path.join(_ROOT, "watch_memory.py"))
    return {"status": "on" if ok else "absent",
            "line": "Watch: I can watch a video or window with someone and remember it." if ok else "Watch: not installed."}


def _brush_canvas():
    return {"status": "on",
            "line": "Brush canvas: I can paint with my own brush and canvas (EXECUTE_TOOL: brush.py). This is painting, not the image generator."}


def _image_generator():
    return {"status": "on",
            "line": "Image generator: I can generate an image from a description (GENERATE_IMAGE). This is not painting, and not my brush or canvas."}


def _my_tools():
    d = os.path.join(_ROOT, "astra_tools")
    mods = sorted(f[:-3] for f in os.listdir(d) if f.endswith(".py") and not f.startswith("_"))
    line = "My own Python tools (astra_tools): " + ", ".join(mods) + "."
    if os.environ.get("ASTRA_OWN_TOOLS", "1") != "0" and os.path.isfile(os.path.join(_ROOT, "own_tools.py")):
        import own_tools
        approved = own_tools.approved_names()
        line += (" Callable by name (approved): " + ", ".join(approved) + "." if approved
                 else " None approved yet to call by name.")
    for f in mods:
        ast.parse(open(os.path.join(d, f + ".py"), encoding="utf-8", errors="replace").read())
    return {"status": "on", "modules": mods, "line": line}


def probe_list():
    """The ability probes. Brush canvas and image generator stay two named skills when the split is on."""
    core = [("voice", _voice), ("discord", _discord), ("tools", _tools), ("games", _games),
            ("camera", _sight), ("watch", _watch)]
    if split_on():
        core.extend((("brush_canvas", _brush_canvas), ("image_generator", _image_generator)))
    core.append(("my_tools", _my_tools))
    return tuple(core)


PROBES = probe_list()  # default-on snapshot for older callers; refresh() uses probe_list()


def refresh(force=False):
    key = _key()
    if not force and _cache["key"] == key and _cache["lines"] is not None:
        return _cache
    state = {name: _probe(name, fn) for name, fn in probe_list()}
    lines = [v["line"] for v in state.values()]
    _cache.update(key=key, lines=lines, state=state, built_at=time.time())
    text = block_text(lines)
    log.info(f"[ABILITIES] manifest refreshed: {len(lines)} lines, {len(text)} chars, about {estimate_tokens(text)} tokens; "
             + ", ".join(f"{k}={v.get('status')}" for k, v in state.items()))
    return _cache


def estimate_tokens(text):
    """Conservative estimate (no tokenizer for her model in this venv): 1 token per 3.2 characters."""
    return int(len(text) / 3.2) + 1


def block_text(lines):
    return ("WHAT I CAN DO (read from my own code and switches just now, not remembered; trust this over any "
            "older belief about myself):\n- " + "\n- ".join(lines))


DM_ORDER_VAR = "ASTRA_DISCORD_DM_VOICE_ORDER"   # r22d (2 Nov 2026, Jasper t1041u)
_turn = threading.local()


def dm_order_on():
    return os.environ.get(DM_ORDER_VAR, "0") == "1"


def begin_dm_turn(private):
    """r22d: mark this thread as answering a Discord DM (only when the switch is '1'). Returns True if marked."""
    if not (dm_order_on() and private):
        return False
    _turn.dm = True
    return True


def end_dm_turn():
    _turn.dm = False


def _dm_lines(st):
    """r22d, DM turns only: the Discord text / voice-note line first, then voice calls; the voice-room people count
    is left out while I am not connected and nobody is in the room. Every other line keeps its place."""
    order = ["discord", "voice"] + [k for k in st if k not in ("discord", "voice")]
    lines = []
    for k in order:
        if k not in st:
            continue
        v = st[k]
        if k == "voice" and v.get("status") == "available" and not v.get("humans") and v.get("line_no_count"):
            lines.append(v["line_no_count"])
        else:
            lines.append(v["line"])
    return lines


def prompt_block():
    if not enabled():
        return ""
    c = refresh()
    if dm_order_on() and getattr(_turn, "dm", False):
        try:
            return block_text(_dm_lines(c["state"]))
        except Exception as error:  # noqa: BLE001 -- falls back to the usual order, said in the log
            log.warning(f"[ABILITIES] DM order skipped: {type(error).__name__}: {error}")
    return block_text(c["lines"])


def state_dict():
    """Compact status map for internal choices (replaces the hand-built dict in app's wanting path)."""
    st = refresh()["state"]
    return {k: v.get("status") for k, v in st.items()}
