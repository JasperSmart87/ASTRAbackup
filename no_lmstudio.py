"""no_lmstudio.py -- ASTRA_NO_LMSTUDIO: nothing in this app process talks to LM Studio's port 1234 (Wren, 3 Nov 2026).

Jasper, 3 Nov 2026: "remove every leftover LM Studio path so nothing can ever make it load a model".
Only an exact "1" turns it on; anything else and install() does nothing (the old behaviour, untouched).

install(), called by app.py right after the local-model pins and BEFORE model_server.boot() and `import config`:
  1. ASTRA_LLM_URL unset or on port 1234 -> her own server's address (model_server.base_url(), 127.0.0.1:8089/v1).
     config.py, astra_tools/brush.py, embedder.py, capacity.py, token_account.py and every child process that reads
     ASTRA_LLM_URL then get her own server, not the old localhost:1234 default. OPENAI_BASE_URL / OPENAI_API_BASE are
     re-pointed only when they are already set to port 1234 (never created).
  2. Every outgoing TCP connection to port 1234 from this process (socket.socket.connect / connect_ex, which requests,
     httpx/openai, urllib and asyncio all use) is refused before a byte is sent: ConnectionRefusedError, so callers
     take their own existing "server not reachable" path. Each refusal is written as one plain fact
     "[SM lmstudio guard 1234] connection to port 1234 refused; nothing sent caller=<file:line>" to
     self_map/debug.log (always, rate-limited) and to the app log.
  3. Child Python processes this app starts (her experiments, tools, training) get the same refusal: install() puts
     no_lmstudio_site/ first on PYTHONPATH in this process's environment, and that folder's sitecustomize.py runs
     install(quiet=True) in every child Python at start-up (switch on only). So a script with localhost:1234 written
     into it is refused too, and the refusal is written the same way.
Not covered: programs that are not Python, Python started with -I/-E or with a cleared environment, and anything
started outside this app (a script Jasper runs by hand from his own console).
Never uninstalls or touches LM Studio. Never raises into app.py.
"""
from __future__ import annotations

import logging
import os
import socket
import sys
import traceback

SWITCH = "ASTRA_NO_LMSTUDIO"
PORT = 1234
OWN_URL = "http://127.0.0.1:8089/v1"
log = logging.getLogger("astra.no_lmstudio")
_STATE = {"installed": False, "refused": 0, "url_was": None, "url_now": None}
_ORIG = {}
_HERE = os.path.dirname(os.path.abspath(__file__))
SITE_DIR = os.path.join(_HERE, "no_lmstudio_site")


def on() -> bool:
    return os.environ.get(SWITCH, "0") == "1"


def is_1234(url) -> bool:
    s = str(url or "").strip()
    if not s:
        return False
    try:
        from urllib.parse import urlsplit  # noqa: PLC0415
        u = urlsplit(s if "//" in s else "http://" + s)
        return u.port == PORT
    except ValueError:
        return (":%d" % PORT) in s


def own_url() -> str:
    try:
        import model_server  # noqa: PLC0415
        return model_server.base_url()
    except Exception as e:  # noqa: BLE001
        _fact("own server address from model_server unavailable (%s); using %s" % (type(e).__name__, OWN_URL))
        return OWN_URL


def _fact(msg: str, every: float = 0.0, key=None, **kv) -> None:
    try:
        _sm_debug().note("lmstudio guard 1234", msg, every=every, key=key, **kv)
    except Exception as e:  # noqa: BLE001
        print("[no_lmstudio] %s (debug.log unavailable: %s)" % (msg, type(e).__name__), flush=True)


def _sm_debug():
    """sm_debug from this folder; in a child process whose sys.path lacks her folder, loaded by file path."""
    try:
        import sm_debug  # noqa: PLC0415
        return sm_debug
    except ImportError:
        import importlib.util  # noqa: PLC0415
        spec = importlib.util.spec_from_file_location("sm_debug", os.path.join(_HERE, "sm_debug.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules.setdefault("sm_debug", mod)
        return mod


def guard_children() -> bool:
    """no_lmstudio_site first on PYTHONPATH in this process's environment (children inherit it). Idempotent."""
    if not os.path.isfile(os.path.join(SITE_DIR, "sitecustomize.py")):
        _fact("child guard folder missing (%s); child Python processes are not covered" % SITE_DIR)
        return False
    parts = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    if os.path.normcase(SITE_DIR) not in [os.path.normcase(p) for p in parts]:
        os.environ["PYTHONPATH"] = os.pathsep.join([SITE_DIR] + parts)
    return True


def _caller() -> str:
    """The innermost frame in her own code (not this file, not a library) that led to the connection."""
    try:
        frames = traceback.extract_stack()[:-3]
        lib = os.path.dirname(os.__file__)
        own = [f for f in frames if f.filename.startswith(_HERE) and not f.filename.endswith("no_lmstudio.py")
               and os.sep + ".venv" + os.sep not in f.filename and "site-packages" not in f.filename]
        notlib = [f for f in frames if not f.filename.startswith(lib) and "site-packages" not in f.filename
                  and not f.filename.endswith("no_lmstudio.py")]
        f = (own or notlib or frames)[-1]
        return "%s:%d" % (os.path.relpath(f.filename, _HERE) if f.filename.startswith(_HERE) else os.path.basename(f.filename),
                          f.lineno)
    except Exception:  # noqa: BLE001
        return "?"


def _blocked(address) -> bool:
    try:
        return isinstance(address, tuple) and len(address) >= 2 and int(address[1]) == PORT
    except (TypeError, ValueError):
        return False


def _refuse(address):
    _STATE["refused"] += 1
    who = _caller()
    host = str(address[0])[:60] if isinstance(address, tuple) else "?"
    _fact("connection to port 1234 refused; nothing sent", every=10.0, key=who, caller=who, host=host,
          refused_total=_STATE["refused"])
    if _STATE["refused"] <= 3 or _STATE["refused"] % 100 == 0:
        log.warning("[NO_LMSTUDIO] connection to port 1234 refused (caller %s); nothing sent", who)
    return ConnectionRefusedError(111, "port 1234 (LM Studio) is not used: ASTRA_NO_LMSTUDIO=1")


def _connect(self, address):
    if _blocked(address):
        raise _refuse(address)
    return _ORIG["connect"](self, address)


def _connect_ex(self, address):
    if _blocked(address):
        _refuse(address)
        return 111
    return _ORIG["connect_ex"](self, address)


def point_env() -> dict:
    """ASTRA_LLM_URL unset or on 1234 -> her own server. Returns {var: (was_1234_or_unset, now)} without values of
    anything else."""
    done = {}
    cur = os.environ.get("ASTRA_LLM_URL")
    if not cur or is_1234(cur):
        new = own_url()
        os.environ["ASTRA_LLM_URL"] = new
        done["ASTRA_LLM_URL"] = ("unset" if not cur else "port 1234", new)
    for var in ("OPENAI_BASE_URL", "OPENAI_API_BASE"):
        v = os.environ.get(var)
        if v and is_1234(v):
            os.environ[var] = own_url()
            done[var] = ("port 1234", os.environ[var])
    return done


def install(quiet: bool = False, children: bool = True) -> bool:
    """Switch on: re-point the address and refuse port 1234 in this process (and, children=True, in the Python
    processes it starts). quiet=True (child processes): no "installed" line. Off: nothing. Never raises."""
    if not on():
        return False
    try:
        changed = point_env()
        if not _STATE["installed"]:
            _ORIG["connect"] = socket.socket.connect
            _ORIG["connect_ex"] = socket.socket.connect_ex
            socket.socket.connect = _connect
            socket.socket.connect_ex = _connect_ex
            _STATE["installed"] = True
        kids = guard_children() if children else False
        for var, (was, now) in changed.items():
            _fact("%s was %s; now her own server %s" % (var, was, now))
        if not quiet:
            _fact("installed: connections to port 1234 from this process are refused", pid=os.getpid(),
                  child_python=("covered" if kids else "not covered"))
        log.info("[NO_LMSTUDIO] on: port 1234 refused in this process; ASTRA_LLM_URL=%s", os.environ.get("ASTRA_LLM_URL"))
        return True
    except Exception as e:  # noqa: BLE001
        try:
            _sm_debug().exc("lmstudio guard 1234", "install", e)
        except Exception:  # noqa: BLE001
            print("[no_lmstudio] install failed: %s" % type(e).__name__, file=sys.stderr, flush=True)
        return False


def uninstall() -> None:
    """For tests: the original socket methods back."""
    if _STATE["installed"]:
        socket.socket.connect = _ORIG["connect"]
        socket.socket.connect_ex = _ORIG["connect_ex"]
        _STATE["installed"] = False


def directive_text(body: str) -> str:
    """The capability-gap directive's embedding example without LM Studio: her in-process nomic embedder instead of
    an HTTP call to localhost:1234 (switch on only; the rest of the text is unchanged)."""
    if not on() or not isinstance(body, str):
        return body
    old = ("      # Use the LM Studio embedder via HTTP:\n"
           "      import requests\n"
           "      def embed(texts):\n"
           "          r = requests.post('http://localhost:1234/v1/embeddings',\n"
           "                            json={'model': 'text-embedding-nomic-embed-text-v1.5',\n"
           "                                   'input': texts})\n"
           "          return np.array([d['embedding'] for d in r.json()['data']])\n")
    new = ("      # Use my local nomic embedder (in-process, no server; the same model as embedder.py):\n"
           "      from sentence_transformers import SentenceTransformer\n"
           "      _st = SentenceTransformer(os.environ.get('ASTRA_EMBED_LOCAL_MODEL', 'nomic-ai/nomic-embed-text-v1.5'),\n"
           "                                trust_remote_code=True, device='cpu')\n"
           "      def embed(texts):\n"
           "          return np.array(_st.encode(list(texts)))\n")
    out = body.replace(old, new)
    out = out.replace("(LM Studio nomic-embed-text)", "(my local nomic-embed-text, in-process)")
    out = out.replace("embed text using the LM Studio API", "embed text with my local nomic embedder")
    if out != body:
        _fact("capability-gap directive: LM Studio embedding example replaced by the local embedder")
    return out
