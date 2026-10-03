"""verify_improvements.py -- does this ASTRA install actually work?

A real, runnable health check. Every check RUNS something and reports what it
actually observed; nothing here asserts success by assumption. Written to be
safe on a cold machine: LM Studio being down is reported as a WARN, not a crash,
and no check ever modifies her state.

    python verify_improvements.py            # everything
    python verify_improvements.py --quick    # skip the live LM Studio calls
    python verify_improvements.py --json     # machine-readable report

Exit codes:
    0  all checks passed (warnings allowed)
    1  at least one check FAILED
    2  the script could not run at all

History: the original file of this name was deleted by an AI session while
QUICK_START.md still told the reader to run it. This is a rebuild, and it checks
the things this project has actually got wrong before -- dead absolute paths, a
model id that is not served, LF line endings in .bat launchers, the embedder
silently falling back to LM Studio, and sources that do not compile.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
RESULTS = []


def record(name, status, detail=""):
    RESULTS.append({"check": name, "status": status, "detail": str(detail)})
    return status


def _print_row(r):
    colour = {PASS: "  OK  ", WARN: " WARN ", FAIL: " FAIL "}[r["status"]]
    line = "[{}] {:<34} {}".format(colour, r["check"], r["detail"])
    sys.stdout.buffer.write(line.encode("utf-8", "replace") + b"\n")
    sys.stdout.flush()


def check(name):
    """Decorator: run a check, turn any exception into a FAIL rather than a crash."""
    def deco(fn):
        def run(*a, **kw):
            try:
                status, detail = fn(*a, **kw)
            except Exception as e:  # noqa: BLE001 - a broken check must not hide the others
                status, detail = FAIL, "{}: {}".format(type(e).__name__, e)
            record(name, status, detail)
            _print_row(RESULTS[-1])
            return status
        return run
    return deco


# ---------------------------------------------------------------- interpreter
@check("python version")
def c_python():
    v = sys.version_info
    ok = v[:2] >= (3, 9)
    return (PASS if ok else FAIL), "{}.{}.{} ({})".format(v[0], v[1], v[2], sys.executable)


@check("running inside .venv")
def c_venv():
    inside = os.path.normcase(sys.prefix).startswith(os.path.normcase(os.path.join(ROOT, ".venv")))
    if inside:
        return PASS, sys.prefix
    return WARN, "sys.prefix={} (expected {}\\.venv) -- run via .venv\\Scripts\\python.exe".format(
        sys.prefix, ROOT)


# ---------------------------------------------------------------- dependencies
CORE = [("openai", "openai"), ("chromadb", "chromadb"), ("ddgs", "ddgs"), ("flask", "Flask")]
OPTIONAL = [
    ("faster_whisper", "faster-whisper"), ("pyaudio", "PyAudio"),
    ("cv2", "opencv-python"), ("PIL", "pillow"), ("wmi", "WMI"),
    ("numpy", "numpy"), ("scipy", "scipy"), ("sklearn", "scikit-learn"),
    ("matplotlib", "matplotlib"), ("sympy", "sympy"), ("ripser", "ripser"),
    ("sentence_transformers", "sentence-transformers"), ("einops", "einops"),
    ("torch", "torch"),
]


def _try_import(mod):
    import importlib
    try:
        return importlib.import_module(mod), None
    except Exception as e:  # noqa: BLE001
        return None, "{}: {}".format(type(e).__name__, e)


@check("core dependencies")
def c_core_deps():
    missing = [pkg for mod, pkg in CORE if _try_import(mod)[0] is None]
    if missing:
        return FAIL, "missing: " + ", ".join(missing)
    return PASS, "{} core packages import".format(len(CORE))


@check("optional dependencies")
def c_optional_deps():
    missing = [pkg for mod, pkg in OPTIONAL if _try_import(mod)[0] is None]
    if missing:
        return WARN, "not installed (each is guarded): " + ", ".join(missing)
    return PASS, "all {} optional packages import".format(len(OPTIONAL))


@check("torch / CUDA")
def c_torch():
    torch, err = _try_import("torch")
    if torch is None:
        return WARN, "torch not installed -- local model paths unavailable ({})".format(err)
    if not torch.cuda.is_available():
        return WARN, "{} (CPU only -- fine for api mode, not for ASTRA_LLM_MODE=local)".format(
            torch.__version__)
    return PASS, "{} | {}".format(torch.__version__, torch.cuda.get_device_name(0))


# ---------------------------------------------------------------- her wiring
@check("config imports")
def c_config():
    sys.path.insert(0, ROOT)
    from config import CONFIG
    return PASS, "model={} vision={}".format(CONFIG.llm.model, CONFIG.llm.vision_model)


@check("core + vision use one model")
def c_one_model():
    sys.path.insert(0, ROOT)
    from config import CONFIG
    m, v = CONFIG.llm.model, CONFIG.llm.resolved_vision_model()
    if m == v:
        return PASS, "both on {}".format(m)
    return WARN, "core={} but vision={} (two models = LM Studio JIT eviction risk)".format(m, v)


@check("token budget fits her prompt")
def c_budget():
    sys.path.insert(0, ROOT)
    from config import CONFIG
    wc, mt = CONFIG.llm.working_context, CONFIG.llm.max_tokens
    # Her synthesis prompt measured ~2390 tokens on 2026-08-31.
    if wc < 3000:
        return FAIL, ("working_context={} is below her ~2390-token synthesis prompt; "
                      "replies clip to filler or empty. max_tokens={}".format(wc, mt))
    return PASS, "working_context={} max_tokens={}".format(wc, mt)


@check("embeddings run in-process")
def c_embedder():
    sys.path.insert(0, ROOT)
    import embedder as _e
    if os.environ.get("ASTRA_EMBED_LOCAL", "1") != "1":
        return WARN, "ASTRA_EMBED_LOCAL is off -- embeddings go to LM Studio"
    st, err = _try_import("sentence_transformers")
    if st is None:
        return FAIL, ("sentence-transformers missing, so ASTRA_EMBED_LOCAL=1 silently falls "
                      "back to LM Studio -- that second model triggers JIT eviction of her "
                      "chat model. pip install sentence-transformers einops")
    if _try_import("einops")[0] is None:
        return FAIL, "einops missing -- nomic's trust_remote_code load fails and falls back"
    return PASS, "sentence-transformers + einops present; loader will run in-process"


@check("no dead absolute paths")
def c_paths():
    dead = ("ASTRA_virgin_start_FINAL", "grok\\worktrees", "grok/worktrees")
    hits = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames
                       if d not in {".venv", "runs", "face_recognition-master", ".git",
                                    "__pycache__", "astra_workspace", "node_modules"}]
        for fn in filenames:
            if not fn.endswith((".py", ".bat", ".ps1")):
                continue
            p = os.path.join(dirpath, fn)
            if os.path.abspath(p) == os.path.abspath(__file__):
                continue  # this file NAMES the dead paths in order to hunt them

            try:
                txt = io.open(p, encoding="utf-8", errors="replace").read()
            except Exception:
                continue
            for line_no, line in enumerate(txt.splitlines(), 1):
                if line.lstrip().startswith(("#", "rem ", "REM ", "::")):
                    continue  # a comment recording history is not a live path
                if any(d in line for d in dead):
                    hits.append("{}:{}".format(os.path.relpath(p, ROOT), line_no))
    if hits:
        return FAIL, "live references to moved trees: " + ", ".join(hits[:5])
    return PASS, "no live references to the old tree locations"


@check(".bat launchers are CRLF")
def c_crlf():
    bad = []
    for fn in os.listdir(ROOT):
        if not fn.endswith(".bat"):
            continue
        raw = io.open(os.path.join(ROOT, fn), "rb").read()
        if raw.count(b"\n") and raw.count(b"\r\n") != raw.count(b"\n"):
            bad.append(fn)
    if bad:
        return FAIL, ("LF-only .bat files -- cmd.exe seeks by byte offset after goto and "
                      "will execute mangled lines: " + ", ".join(bad))
    return PASS, "all .bat files use CRLF"


@check("all sources compile")
def c_compile():
    import compileall
    import re
    skip = re.compile(r"(venv|face_recognition-master|astra_workspace|astra_archives|"
                      r"astra_memories|node_modules|pytest-cache|__pycache__|"
                      r"_synthesis_prompt_thin)")
    ok = compileall.compile_dir(ROOT, maxlevels=2, quiet=2, rx=skip)
    return (PASS if ok else FAIL), "compileall over the tree" if ok else "see output above"


# ---------------------------------------------------------------- live server
@check("LM Studio reachable")
def c_server():
    sys.path.insert(0, ROOT)
    from config import CONFIG
    import urllib.request
    url = CONFIG.llm.base_url.rstrip("/") + "/models"
    try:
        with urllib.request.urlopen(url, timeout=6) as r:
            ids = [m["id"] for m in json.loads(r.read().decode("utf-8")).get("data", [])]
    except Exception as e:  # noqa: BLE001
        return WARN, "not reachable at {} ({}) -- start LM Studio".format(url, type(e).__name__)
    want = CONFIG.llm.model
    if want not in ids:
        return FAIL, "serving {} but config wants '{}'".format(ids, want)
    return PASS, "{} serving '{}'".format(CONFIG.llm.base_url, want)


@check("live text completion")
def c_text():
    sys.path.insert(0, ROOT)
    from config import CONFIG
    from llm import LLMClient
    c = LLMClient(CONFIG)
    if not c.probe():
        return WARN, "probe() false -- server down, skipping"
    t0 = time.time()
    out = c.query("Reply with exactly: OK", system="You are a test harness. Obey literally.",
                  temp=0.1, max_tokens=16, allow_type_fallback=False)
    if not (out or "").strip():
        return FAIL, "empty completion -- check working_context vs prompt size"
    if "CACHED" in (out or ""):
        return FAIL, "served a CACHED reply: the model was unloaded mid-call"
    return PASS, "{!r} in {:.1f}s".format(out.strip()[:40], time.time() - t0)


@check("live vision completion")
def c_vision():
    sys.path.insert(0, ROOT)
    from config import CONFIG
    from llm import LLMClient
    Image, _ = _try_import("PIL.Image")
    if Image is None:
        return WARN, "pillow missing -- cannot build a test image"
    import base64
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (220, 30, 30)).save(buf, format="JPEG")
    c = LLMClient(CONFIG)
    if not c.probe():
        return WARN, "server down, skipping"
    desc = c.vision("What single colour fills this image? One word.",
                    base64.b64encode(buf.getvalue()).decode("ascii"),
                    temp=0.1, max_tokens=32)
    if not (desc or "").strip():
        return FAIL, "vision returned nothing"
    if "UNAVAILABLE" in desc or "SYSTEM ERROR" in desc:
        return FAIL, desc[:120]
    if "red" not in desc.lower():
        return WARN, "answered {!r} for a solid-red image".format(desc.strip()[:60])
    return PASS, "{!r}".format(desc.strip()[:60])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--quick", action="store_true", help="skip live LM Studio calls")
    ap.add_argument("--json", action="store_true", help="emit a JSON report")
    args = ap.parse_args()

    sys.stdout.buffer.write(b"\n=== ASTRA install verification ===\n")
    sys.stdout.buffer.write("root: {}\n\n".format(ROOT).encode("utf-8", "replace"))

    for fn in (c_python, c_venv, c_core_deps, c_optional_deps, c_torch,
               c_config, c_one_model, c_budget, c_embedder,
               c_paths, c_crlf, c_compile):
        fn()
    if not args.quick:
        for fn in (c_server, c_text, c_vision):
            fn()

    fails = [r for r in RESULTS if r["status"] == FAIL]
    warns = [r for r in RESULTS if r["status"] == WARN]
    line = "\n{} checks: {} passed, {} warned, {} FAILED\n".format(
        len(RESULTS), len(RESULTS) - len(fails) - len(warns), len(warns), len(fails))
    sys.stdout.buffer.write(line.encode("utf-8", "replace"))
    if fails:
        sys.stdout.buffer.write(b"\nFAILED:\n")
        for r in fails:
            sys.stdout.buffer.write("  - {}: {}\n".format(
                r["check"], r["detail"]).encode("utf-8", "replace"))

    if args.json:
        sys.stdout.buffer.write(
            (json.dumps({"results": RESULTS,
                         "passed": len(RESULTS) - len(fails) - len(warns),
                         "warned": len(warns), "failed": len(fails)}, indent=1)
             + "\n").encode("utf-8", "replace"))
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(2)
