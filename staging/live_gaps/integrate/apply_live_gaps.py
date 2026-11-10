"""Patch the recorded pre-images. Does not touch a live tree.

dialogue_context.py c1b9b8aa… is not in this checkout and is not patched here.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "vendor" / "live"

PACK = {
    "file_arrival.py": "bae41d392fc98a21afb911e1e4989915fe90f6f9a620a5ede7e484ee69807756",
    "file_tools.py": "0bd4b35ddd1977d9b0c478a445b1369578cce9f0822120d2b7a9db0e0c19f3eb",
    "url_tools.py": "5351dfbbf70ae1c138bf757d22b133ed3e6d84d2fb5f67af1bba8cf3b38ec5f1",
    "learning_progress.py": "532a3cc192666c53b00cddb49975cedbc8b3878f3a908d2889a14e6a064bbdfb",
    "research_loop.py": "d8a65ac6180e016e4ce1d42ca8ee27a80ee7a58c1371ae9979c2da336d963225",
    "dream_exec.py": "893909ffa1de6f97107f415abd5d9492f1048ee579f503aef0aab4b2bdab3284",
    "daily_tools.py": "c4b3cec61b4db23fcf85dc8a1bc67275fd5d324ad407f06b375fdeb4141bbea7",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"patch anchor missing: {label}")
    if text.count(old) != 1:
        raise SystemExit(f"patch anchor not unique: {label}")
    return text.replace(old, new, 1)


def _patch_arrival(text: str) -> str:
    text = _once(
        text,
        "    if raw.startswith(\"inbox/\") or raw == \"inbox\":\n"
        "        import file_tools\n"
        "        full, relative = file_tools.resolve_path(workspace, raw)\n",
        "    if raw.startswith(\"inbox/\") or raw == \"inbox\":\n"
        "        import file_tools\n"
        "        if os.environ.get(\"ASTRA_FILE_PAGE_ARGS\", \"0\").strip() == \"1\":\n"
        "            import live_gaps\n"
        "            found = live_gaps.inbox_basename(workspace, raw)\n"
        "            if found:\n"
        "                return found\n"
        "        full, relative = file_tools.resolve_path(workspace, raw)\n",
        "inbox basename",
    )
    text = _once(
        text,
        "            found = route_read(_path_of(args), workspace, page=_int(args, \"page\", 1), offset=_int(args, \"offset\", 0))\n",
        "            found = route_read(_path_of(args), workspace, page=_int(args, \"page\", 1), offset=_window_start(args))\n",
        "window start call",
    )
    text = _once(
        text,
        "def _path_of(args: Any) -> str:\n",
        "def _window_start(args: Any) -> int:\n"
        "    if os.environ.get(\"ASTRA_FILE_PAGE_ARGS\", \"0\").strip() != \"1\":\n"
        "        return _int(args, \"offset\", 0)\n"
        "    import live_gaps\n"
        "    return live_gaps.window_start(args if isinstance(args, dict) else {})\n\n\n"
        "def _path_of(args: Any) -> str:\n",
        "window start def",
    )
    text = _once(
        text,
        "        return file_tools.read_document(relative, workspace=workspace, page=page, offset=offset)\n",
        "        body = file_tools.read_document(relative, workspace=workspace, page=page, offset=offset)\n"
        "        if os.environ.get(\"ASTRA_FILE_PAGE_ARGS\", \"0\").strip() == \"1\":\n"
        "            import live_gaps\n"
        "            body = live_gaps.decorate_window(body)\n"
        "        return body\n",
        "decorate doc",
    )
    return _once(
        text,
        "    if not on(GROUND):\n"
        "        return \"none\"\n"
        "    verbs = claim_verbs(draft)\n",
        "    if not on(GROUND):\n"
        "        return \"none\"\n"
        "    if os.environ.get(\"ASTRA_CLAIM_RECEIPT_MATCH\", \"0\").strip() == \"1\":\n"
        "        import live_gaps\n"
        "        _seen = list(prior or []) + list(receipts or [])\n"
        "        _folder = workspace or _workspace()\n"
        "        if live_gaps.claim_blocked(draft, _seen, workspace=_folder):\n"
        "            return \"unsupported\"\n"
        "        if live_gaps.claim_satisfied(draft, _seen, workspace=_folder):\n"
        "            return \"supported\"\n"
        "    verbs = claim_verbs(draft)\n",
        "receipt match",
    )


def _patch_tools(text: str) -> str:
    return _once(
        text,
        "    result = {\"path\": relative, \"type\": kind, \"sha256\": digest, \"read\": True, **body}\n"
        "    if os.environ.get(\"ASTRA_FILE_ARRIVAL_EVENT\", \"0\").strip() == \"1\" or os.environ.get(\"ASTRA_FILE_READ_ROUTE\", \"0\").strip() == \"1\":\n",
        "    result = {\"path\": relative, \"type\": kind, \"sha256\": digest, \"read\": True, **body}\n"
        "    if os.environ.get(\"ASTRA_FILE_PAGE_ARGS\", \"0\").strip() == \"1\":\n"
        "        import live_gaps\n"
        "        result = live_gaps.decorate_window(result)\n"
        "    if os.environ.get(\"ASTRA_FILE_ARRIVAL_EVENT\", \"0\").strip() == \"1\" or os.environ.get(\"ASTRA_FILE_READ_ROUTE\", \"0\").strip() == \"1\":\n",
        "decorate read",
    )


def _patch_url(text: str) -> str:
    return _once(
        text,
        "    if result.get('status') != 'read':\n"
        "        raise ValueError('URL was not read: ' + str(result.get('error') or result.get('status')))\n",
        "    if result.get('status') != 'read':\n"
        "        if __import__('os').environ.get('ASTRA_FILE_URL_FETCH', '0').strip() == '1':\n"
        "            import live_gaps\n"
        "            fallen = live_gaps.from_unsupported(result, url)\n"
        "            if fallen is not None:\n"
        "                return fallen\n"
        "        raise ValueError('URL was not read: ' + str(result.get('error') or result.get('status')))\n",
        "url fetch",
    )


def _patch_learning(text: str) -> str:
    return _once(
        text,
        "def parse_criterion(command: str) -> dict[str, Any]:\n"
        "    \"\"\"Her structured clause, or unknown. Absent fields are not filled in.\"\"\"\n"
        "    match = _CLAUSE.search(str(command or \"\").strip())\n",
        "def parse_criterion(command: str) -> dict[str, Any]:\n"
        "    \"\"\"Her structured clause, or unknown. Absent fields are not filled in.\"\"\"\n"
        "    if os.environ.get(\"ASTRA_CLAIM_CRITERION_DEVIATE\", \"0\").strip() == \"1\":\n"
        "        import live_gaps\n"
        "        found = live_gaps.deviate_criterion(command)\n"
        "        if found:\n"
        "            return found\n"
        "    match = _CLAUSE.search(str(command or \"\").strip())\n",
        "parse deviate",
    )


_JUDGE_DEF = re.compile(
    r"^def judge\((?P<args>.*?)\)(?:\s*->\s*[^:]+)?\s*:",
    re.M,
)


def _after_docstring(text: str, def_at: int) -> int:
    """Index of the first body line after a def, skipping one docstring."""
    newline = text.find("\n", def_at)
    if newline < 0:
        raise SystemExit("patch anchor missing: def line end")
    index = newline + 1
    while index < len(text):
        nxt = text.find("\n", index)
        line = text[index:len(text) if nxt < 0 else nxt]
        if line.strip() == "":
            if nxt < 0:
                return len(text)
            index = nxt + 1
            continue
        stripped = line.lstrip()
        if stripped.startswith('"""') or stripped.startswith("'''"):
            quote = stripped[:3]
            opening = index + line.index(quote)
            close = text.find(quote, opening + 3)
            if close < 0:
                raise SystemExit("patch anchor missing: docstring end")
            after = text.find("\n", close + 3)
            return len(text) if after < 0 else after + 1
        return index
    return index


def _patch_research(text: str) -> str:
    """Live judge is annotated and already calls judge_criterion. Deviate sits beside that call."""
    found = list(_JUDGE_DEF.finditer(text))
    if len(found) != 1 or not re.search(r"\bcriterion\b[^=]*=\s*None\b", found[0].group("args")):
        raise SystemExit("patch anchor missing: judge signature")
    call_at = text.find("judge_criterion(", found[0].end())
    if call_at < 0:
        raise SystemExit("patch anchor missing: learning_progress.judge_criterion call")
    call_line = text.rfind("\n", 0, call_at) + 1
    call_indent = len(re.match(r"[ \t]*", text[call_line:]).group(0))
    insert_at = call_line
    scan = call_line
    while scan > found[0].end():
        prev = text.rfind("\n", 0, scan - 1) + 1
        line = text[prev:scan]
        if line.strip():
            indent_n = len(re.match(r"[ \t]*", line).group(0))
            if indent_n < call_indent:
                insert_at = prev
                break
        if prev == 0:
            break
        scan = prev
    indent = re.match(r"[ \t]*", text[insert_at:]).group(0)
    line_at = insert_at
    deviate = (
        f"{indent}if os.environ.get(\"ASTRA_CLAIM_CRITERION_DEVIATE\", \"0\").strip() == \"1\":\n"
        f"{indent}    import live_gaps\n"
        f"{indent}    _deviate = live_gaps.judge_claim(claim_text, measurements)\n"
        f"{indent}    if _deviate is not None:\n"
        f"{indent}        return _deviate\n"
    )
    if "live_gaps.judge_claim(claim_text, measurements)" in text:
        raise SystemExit("research_loop.py already has the deviate judge")
    text = text[:line_at] + deviate + text[line_at:]
    needle = "def auto_cite("
    if text.count(needle) != 1:
        raise SystemExit("patch anchor missing: auto cite")
    start = text.find(needle)
    header_end = text.find("\n", start)
    header = text[start:header_end]
    if "query" not in header or "result" not in header:
        raise SystemExit("patch anchor missing: auto_cite query and result parameters")
    insert_at = _after_docstring(text, start)
    fetch = (
        "    if os.environ.get(\"ASTRA_FILE_RESEARCH_FETCH\", \"0\").strip() == \"1\":\n"
        "        import live_gaps\n"
        "        _fetched = live_gaps.research_fetch(str(query or \"\"))\n"
        "        if _fetched is not None:\n"
        "            result = str(result or \"\") + \"\\n\" + str(_fetched.get(\"fact\") or _fetched)\n"
    )
    text = text[:insert_at] + fetch + text[insert_at:]
    if text.count("def roadmap_grounding(") != 1:
        raise SystemExit("patch anchor missing: roadmap def")
    return _once(
        text,
        "    return \"\\n\".join(parts)\n",
        "    text = \"\\n\".join(parts)\n"
        "    if claim is not None and os.environ.get(\"ASTRA_CLAIM_CRITERION_DEVIATE\", \"0\").strip() == \"1\":\n"
        "        import live_gaps\n"
        "        extra = live_gaps.criterion_prompt(claim)\n"
        "        if extra:\n"
        "            text += \"\\n\" + extra\n"
        "    return text\n",
        "criterion fact",
    )


def _patch_dream(text: str) -> str:
    text = _once(
        text,
        "            if verb == \"SEARCH\":\n"
        "                # Use the correct method name: web_search\n",
        "            if verb == \"SEARCH\":\n"
        "                if os.environ.get(\"ASTRA_FILE_RESEARCH_FETCH\", \"0\").strip() == \"1\":\n"
        "                    import live_gaps as _lg_s\n"
        "                    _fetched = _lg_s.research_fetch(str(payload or \"\"), workspace=getattr(getattr(self.brain, \"artificer\", None), \"workspace\", \"\"))\n"
        "                    if _fetched is not None:\n"
        "                        return _fetched\n"
        "                # Use the correct method name: web_search\n",
        "search fetch",
    )
    text = _once(
        text,
        "            elif verb == \"RESEARCH\":\n"
        "                topic = payload\n",
        "            elif verb == \"RESEARCH\":\n"
        "                topic = payload\n"
        "                if os.environ.get(\"ASTRA_FILE_RESEARCH_FETCH\", \"0\").strip() == \"1\":\n"
        "                    import live_gaps as _lg_r\n"
        "                    _fetched = _lg_r.research_fetch(str(topic or \"\"), workspace=getattr(getattr(self.brain, \"artificer\", None), \"workspace\", \"\"))\n"
        "                    if _fetched is not None:\n"
        "                        return _fetched\n",
        "research fetch",
    )
    text = _once(
        text,
        "                if _verdict and _rl_v is not None:\n"
        "                    if not _rl_v.apply_verdict(paper, resolved_cid, _verdict,\n",
        "                _verify_line = \"\"\n"
        "                if (_verdict == \"supported\"\n"
        "                        and os.environ.get(\"ASTRA_CLAIM_CRITERION_DEVIATE\", \"0\").strip() == \"1\"):\n"
        "                    try:\n"
        "                        import live_gaps as _lg_v\n"
        "                        _verify_line = _lg_v.verify_protocol(_verdict)\n"
        "                        _proj = self.brain.state.load_project()\n"
        "                        _lg_v.tick_project(_proj, _verdict)\n"
        "                        if hasattr(self.brain.state, \"save_project\"):\n"
        "                            self.brain.state.save_project(_proj)\n"
        "                    except Exception as _vte:  # noqa: BLE001\n"
        "                        log.warning(f\"[CLAIM_CRITERION] verify tick skipped: {_vte}\")\n"
        "                if _verdict and _rl_v is not None:\n"
        "                    if not _rl_v.apply_verdict(paper, resolved_cid, _verdict,\n",
        "verify tick",
    )
    return _once(
        text,
        "                           if _verdict else \"\"))\n",
        "                           if _verdict else \"\") + _verify_line)\n",
        "verify protocol",
    )


PATCHERS = {
    "file_arrival.py": _patch_arrival,
    "file_tools.py": _patch_tools,
    "learning_progress.py": _patch_learning,
    "dream_exec.py": _patch_dream,
}
LIVE_PATCHERS = {
    "url_tools.py": _patch_url,
    "research_loop.py": _patch_research,
}


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, patcher in PATCHERS.items():
        data = (LIVE / name).read_bytes()
        digest = _sha(data)
        expected = PACK[name]
        if expected and digest != expected:
            raise SystemExit(f"preimage mismatch for {name}: {digest}")
        crlf = b"\r\n" in data
        text = patcher(data.decode("utf-8").replace("\r\n", "\n"))
        ast.parse(text)
        pre = out / "preimage" / name
        pre.parent.mkdir(parents=True, exist_ok=True)
        pre.write_bytes(data)
        blob = text.replace("\n", "\r\n").encode("utf-8") if crlf else text.encode("utf-8")
        dest = out / "patched" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob)
        files[name] = {
            "preimage_sha256": digest,
            "target_sha256": _sha(blob),
            "patched": True,
        }
    daily = (LIVE / "daily_tools.py").read_bytes()
    daily_sha = _sha(daily)
    if daily_sha != PACK["daily_tools.py"]:
        raise SystemExit(f"preimage mismatch for daily_tools.py: {daily_sha}")
    files["daily_tools.py"] = {
        "preimage_sha256": daily_sha,
        "target_sha256": daily_sha,
        "patched": False,
        "note": "Post file-read live hash. The branch-root daily_tools.py is an older backup.",
    }
    for name, expected in (("url_tools.py", PACK["url_tools.py"]), ("research_loop.py", PACK["research_loop.py"])):
        files[name] = {
            "preimage_sha256": expected,
            "target_sha256": None,
            "patched": True,
            "patched_at_install": True,
            "note": "Anchored patch on the live file. Aborts if the hash or the anchor does not match.",
        }
    files["dialogue_context.py"] = {
        "preimage_sha256": None,
        "target_sha256": None,
        "patched": False,
        "note": "Not in this checkout. Reported prefix c1b9b8aa. The Discord file-tools installer owns that patch.",
    }
    module = (ROOT / "live_gaps.py").read_bytes()
    ast.parse(module.decode("utf-8"))
    (out / "patched" / "live_gaps.py").write_bytes(module)
    files["live_gaps.py"] = {
        "preimage_sha256": None,
        "target_sha256": _sha(module),
        "new": True,
    }
    manifest = {
        "package": "live-gaps",
        "applied": False,
        "switches_default": "off",
        "switches": [PAGE, MATCH, URL_FETCH, RESEARCH_FETCH, "ASTRA_CLAIM_CRITERION_DEVIATE"],
        "preimage_risk": (
            "url_tools.py 5351dfbb… and research_loop.py d8a65ac6… are patched on the "
            "machine from anchors. Those live files are not in this checkout. "
            "The installer aborts without writing if the hash or the anchor does not match. "
            "learning_progress.py is the branch copy. daily_tools.py and dream_exec.py are "
            "the post file-read hashes, not the older repository-root files. "
            "dialogue_context.py was not vendored."
        ),
        "files": files,
    }
    text = json.dumps(manifest, indent=2) + "\n"
    (out / "MANIFEST.json").write_text(text, encoding="utf-8")
    (ROOT / "MANIFEST.json").write_text(text, encoding="utf-8")
    return manifest


# imported names for the manifest literal above — defined here to avoid a forward reference
PAGE = "ASTRA_FILE_PAGE_ARGS"
MATCH = "ASTRA_CLAIM_RECEIPT_MATCH"
URL_FETCH = "ASTRA_FILE_URL_FETCH"
RESEARCH_FETCH = "ASTRA_FILE_RESEARCH_FETCH"
CRITERION = "ASTRA_CLAIM_CRITERION"


def patch_live_file(path: Path) -> dict[str, str]:
    """Patch one live url_tools.py or research_loop.py. Writes only after the anchor matches."""
    name = path.name
    patcher = LIVE_PATCHERS.get(name)
    if patcher is None:
        raise SystemExit(f"{name} is not patched from a live anchor")
    data = path.read_bytes()
    digest = _sha(data)
    expected = PACK[name]
    if digest != expected:
        raise SystemExit(f"preimage mismatch for {name}: {digest} != {expected}")
    crlf = b"\r\n" in data
    text = patcher(data.decode("utf-8").replace("\r\n", "\n"))
    ast.parse(text)
    blob = text.replace("\n", "\r\n").encode("utf-8") if crlf else text.encode("utf-8")
    path.write_bytes(blob)
    return {"preimage_sha256": digest, "target_sha256": _sha(blob)}


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--patch":
        result = patch_live_file(Path(argv[1]))
        print(result["preimage_sha256"])
        print(result["target_sha256"])
        return 0
    if len(argv) != 1:
        raise SystemExit("usage: apply_live_gaps.py OUT_DIR | apply_live_gaps.py --patch LIVE_FILE")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
