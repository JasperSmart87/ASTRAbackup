"""ASTRA_MODEL_LABEL_REAL (Wren, 27 Oct 2026; only "1" turns it on): log text only.

The start-up and completion log lines name the alias the model is asked for
("mistralai/ministral-3-3b"). llama-server answers to that alias whatever file it
loaded, so the lines read "3B" while the 8B is serving. With the switch on they
add the GGUF file llama-server was started with. Nothing here changes the alias
that is sent, the server command, or any request; no network call is made.
Every function returns plain text and never raises.
"""
import os
import re

SWITCH = "ASTRA_MODEL_LABEL_REAL"
_cache = {}


def on():
    return os.environ.get(SWITCH, "0").strip() == "1"


def _from_state(ms):
    """The -m path in server-state.json (what the running llama-server was started with)."""
    try:
        cmd = (ms._read_state() or {}).get("command") or []
        if isinstance(cmd, list) and "-m" in cmd:
            return str(cmd[cmd.index("-m") + 1])
    except Exception:  # noqa: BLE001
        pass
    return ""


def served_file(base_url):
    """Basename of the GGUF behind base_url when it is this app's llama-server; '' when not known."""
    key = str(base_url or "")
    if key in _cache:
        return _cache[key]
    name = ""
    try:
        import model_server as ms  # noqa: PLC0415
        if ms.enabled() and ms.owns(base_url):
            name = re.split(r"[\\/]", str(_from_state(ms) or ms.gguf()))[-1]
    except Exception:  # noqa: BLE001 -- a label never breaks a call
        name = ""
    if name:
        _cache[key] = name
    return name


def model_text(alias, base_url):
    """'<file> (alias <alias>)' when the served file is known, else the alias as before."""
    name = served_file(base_url)
    return "%s (alias %s)" % (name, alias) if name else str(alias)


def bound_line(base_url, alias):
    name = served_file(base_url)
    if not name:
        return "Neural interface bound to %s (model: %s; served file not known here)" % (base_url, alias)
    return "Neural interface bound to %s (serving %s; requests use the alias %s)" % (base_url, name, alias)


def link_line(mode, repeng, architect, vision, base_url, alias):
    mode = str(mode or "api").strip().lower()
    if mode == "local":
        return ("[APP] Neural link mode: local (in-process CUDA) | repeng=%s (CPU steerer) | "
                "architect=%s (loaded in-process) | vision=%s (loaded in-process)" % (repeng, architect, vision))
    name = served_file(base_url)
    served = ("llama-server at %s serving %s as alias %s" % (base_url, name, alias) if name
              else "server at %s, model %s (served file not known here)" % (base_url, alias))
    return ("[APP] Neural link mode: %s (replies: %s) | repeng=%s (CPU steerer, loaded in both modes) | "
            "architect=%s (not loaded in api mode; read only as file metadata and by training tools) | "
            "vision=%s (not loaded in api mode; sight goes to the server)" % (mode, served, repeng, architect, vision))
