"""Anchored patches for the file-intent and attempt-claim follow-on.

Does not touch a live tree unless called with --patch. Inline imports of
live_gaps and file_arrival stay inside the patched functions: those modules
already import each other, so a top-level import would cycle.
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor"

TOOLS_HASHES = {
    "0bd4b35ddd1977d9b0c478a445b1369578cce9f0822120d2b7a9db0e0c19f3eb",
    "4e134fd63fea269043cd0f586290dfe5a05e6ffe17b7ff59778af196dc42445c",
}
ARRIVAL_HASHES = {
    "70501d286c440563cd27500a57e0758c52f9286c8f0d42d94176beb601d6adb3",
}
MEMORY_HASHES = {
    "72abea8563d096e614455b63f42220eab5f42ec8d1a291aa848a09f4154d2b8c",
    "cad01a96840ddccf2f918aba4ecae31c7619db82e520d6a37305b85593a84d16",
}
LIVE_GAPS_PREIMAGE = "6f7d3c6c23411266e64aeef2b2000c8a17482648767fc4e031cbaf45b3656f75"

FILES_ANCHOR = (
    "    if 'files' in TOOL_GROUPS and __import__('file_tools').wants_files(text):\n"
    "        names.update(TOOL_GROUPS['files'])\n"
)
NARROW = "os.environ.get('ASTRA_ACTION_CLAIM_GROUND', '0').strip() == '1'"
WIDE = (
    "(os.environ.get('ASTRA_ACTION_CLAIM_GROUND', '0').strip() == '1' "
    "or os.environ.get('ASTRA_CLAIM_ATTEMPT_MATCH', '0').strip() == '1')"
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"patch anchor missing: {label}")
    if text.count(old) != 1:
        raise SystemExit(f"patch anchor not unique: {label}")
    return text.replace(old, new, 1)


def _patch_tools(text: str) -> str:
    return _once(
        text,
        "def wants_files(text: str) -> bool:\n"
        "    if not intake_on():\n"
        "        return False\n"
        "    raw = str(text or \"\")\n"
        "    if re.search(r\"https?://\\S+\\.(?:pdf|docx|txt|md|csv|png|jpe?g|webp|gif)\\b\", raw, re.I):\n"
        "        return True\n"
        "    return bool(re.search(r\"\\b(?:inbox|the file you sent|the pdf|this pdf|this docx)\\b\", raw, re.I))\n",
        "def wants_files(text: str) -> bool:\n"
        "    if not intake_on():\n"
        "        return False\n"
        "    raw = str(text or \"\")\n"
        "    if re.search(r\"https?://\\S+\\.(?:pdf|docx|txt|md|csv|png|jpe?g|webp|gif)\\b\", raw, re.I):\n"
        "        return True\n"
        "    if re.search(r\"\\b(?:inbox|the file you sent|the pdf|this pdf|this docx)\\b\", raw, re.I):\n"
        "        return True\n"
        "    # live_gaps is imported here because live_gaps already imports file_tools.\n"
        "    if os.environ.get(\"ASTRA_FILE_INTENT_WIDE\", \"0\").strip() == \"1\":\n"
        "        import live_gaps\n"
        "        if live_gaps.wide_file_intent(raw):\n"
        "            return True\n"
        "    return False\n",
        "wants_files",
    )


def _patch_arrival(text: str) -> str:
    text = _once(
        text,
        "def unsupported(draft: str, receipts: list[Any], *, workspace: str = \"\") -> bool:\n"
        "    if not on(GROUND):\n"
        "        return False\n",
        "def unsupported(draft: str, receipts: list[Any], *, workspace: str = \"\") -> bool:\n"
        "    if not (on(GROUND) or os.environ.get(\"ASTRA_CLAIM_ATTEMPT_MATCH\", \"0\").strip() == \"1\"):\n"
        "        return False\n",
        "unsupported gate",
    )
    text = _once(
        text,
        "    if not on(GROUND):\n"
        "        return \"none\"\n"
        "    if os.environ.get(\"ASTRA_CLAIM_RECEIPT_MATCH\", \"0\").strip() == \"1\":\n",
        "    if os.environ.get(\"ASTRA_CLAIM_ATTEMPT_MATCH\", \"0\").strip() == \"1\":\n"
        "        import live_gaps\n"
        "        if live_gaps.attempt_blocked(draft, list(receipts or [])):\n"
        "            return \"unsupported\"\n"
        "    if not on(GROUND):\n"
        "        return \"none\"\n"
        "    if os.environ.get(\"ASTRA_CLAIM_RECEIPT_MATCH\", \"0\").strip() == \"1\":\n",
        "attempt assess",
    )
    text = _once(
        text,
        "    if not on(GROUND) or draft_conflict:\n"
        "        return initial, draft_conflict, action_states\n",
        "    if draft_conflict or not (on(GROUND) or os.environ.get(\"ASTRA_CLAIM_ATTEMPT_MATCH\", \"0\").strip() == \"1\"):\n"
        "        return initial, draft_conflict, action_states\n",
        "prepare gate",
    )
    text = _once(
        text,
        "    Otherwise her revised text is returned and logged ungrounded. No fixed wording.\n"
        "    \"\"\"\n"
        "    if not on(GROUND):\n"
        "        return None\n",
        "    Otherwise her revised text is returned and logged ungrounded. No fixed wording.\n"
        "    \"\"\"\n"
        "    if not (on(GROUND) or os.environ.get(\"ASTRA_CLAIM_ATTEMPT_MATCH\", \"0\").strip() == \"1\"):\n"
        "        return None\n",
        "settle gate",
    )
    return _once(
        text,
        "    \"\"\"The same one pass the reply hook uses, with the model and the read supplied by the caller.\"\"\"\n"
        "    if not on(GROUND):\n"
        "        return {\"text\": draft, \"decision\": \"off\"}\n",
        "    \"\"\"The same one pass the reply hook uses, with the model and the read supplied by the caller.\"\"\"\n"
        "    if not (on(GROUND) or os.environ.get(\"ASTRA_CLAIM_ATTEMPT_MATCH\", \"0\").strip() == \"1\"):\n"
        "        return {\"text\": draft, \"decision\": \"off\"}\n",
        "revise gate",
    )


def _insert_memory(text: str) -> str:
    text = _once(
        text,
        "    draft_conflict = reply_draft_conflict(initial, action_states)\n",
        "    draft_conflict = reply_draft_conflict(initial, action_states)\n"
        f"    if {WIDE}:\n"
        "        import file_arrival as _fa_ground\n"
        "        initial, draft_conflict, action_states = _fa_ground.prepare_revision(\n"
        "            initial, draft_conflict, action_states, receipts)\n",
        "prepare call",
    )
    text = _once(
        text,
        "    if prepared_complete and draft_conflict:\n"
        "        # The bounded inference is over. A conflicting prepared answer is\n"
        "        # refused, never regenerated or released as a completed action claim.\n"
        "        raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "    if prepared_complete and draft_conflict and not (\n"
        f"            {WIDE}\n"
        "            and isinstance(draft_conflict, dict)\n"
        "            and draft_conflict.get('reason') == 'unsupported_action'):\n"
        "        # The bounded inference is over. A conflicting prepared answer is\n"
        "        # refused, never regenerated or released as a completed action claim.\n"
        "        raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "prepared skip",
    )
    text = _once(
        text,
        "            repair_failed = True\n"
        "            raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "            repair_failed = True\n"
        f"            if ({WIDE}\n"
        "                    and isinstance(draft_conflict, dict)\n"
        "                    and draft_conflict.get('reason') == 'unsupported_action'):\n"
        "                raw = ''\n"
        "            else:\n"
        "                raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "repair skip",
    )
    text = _once(
        text,
        "    if repeated_conflict:\n"
        "        # A final generation is still model prose. Do not certify or release\n"
        "        # a contradiction, and do not retry outside the bounded call.\n"
        "        raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        f"    if {WIDE}:\n"
        "        import file_arrival as _fa_done\n"
        "        _settled = _fa_done.settle_text(raw, receipts, draft_conflict)\n"
        "        if _settled is not None:\n"
        "            raw = _settled\n"
        "            repeated_conflict = False\n"
        "    if repeated_conflict:\n"
        "        # A final generation is still model prose. Do not certify or release\n"
        "        # a contradiction, and do not retry outside the bounded call.\n"
        "        raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "settle call",
    )
    return _once(
        text,
        "                    text, status = finish(llm, user_text, continuation_context, content, **{k: v for k, v in conversation.items() if k not in ('discord_room', 'browser_facts')})\n",
        "                    if (" + WIDE + "\n"
        "                            and __import__('file_arrival').unsupported(content, receipts)):\n"
        "                        return reply(llm, user_text, context, statements, receipts, conversation,\n"
        "                                     initial=content, watch_evidence=live_watch, body_evidence=body_now,\n"
        "                                     affect_snapshot=affect_snapshot,\n"
        "                                     present=(present('reply') if use_present else None)), receipts\n"
        "                    text, status = finish(llm, user_text, continuation_context, content, **{k: v for k, v in conversation.items() if k not in ('discord_room', 'browser_facts')})\n",
        "finish hook",
    )


def _patch_memory(text: str) -> str:
    if text.count(FILES_ANCHOR) != 1:
        raise SystemExit("patch anchor missing: requested_tool_names files group")
    if "ASTRA_CLAIM_ATTEMPT_MATCH" in text:
        raise SystemExit("patch anchor missing: attempt gate already present")
    if NARROW in text:
        if text.count(NARROW) != 5:
            raise SystemExit(f"patch anchor not unique: claim ground gates ({text.count(NARROW)})")
        return text.replace(NARROW, WIDE)
    return _insert_memory(text)


def _normalise(data: bytes) -> tuple[str, bool]:
    return data.decode("utf-8").replace("\r\n", "\n"), b"\r\n" in data


def _encode(text: str, crlf: bool) -> bytes:
    return text.replace("\n", "\r\n").encode("utf-8") if crlf else text.encode("utf-8")


def patch_text(name: str, text: str) -> str:
    if name == "file_tools.py":
        return _patch_tools(text)
    if name == "file_arrival.py":
        return _patch_arrival(text)
    if name == "memory_agent.py":
        return _patch_memory(text)
    raise SystemExit(f"{name} is not patched from a live anchor")


def patch_live_file(path: Path) -> dict[str, str]:
    name = path.name
    allowed = {
        "file_tools.py": TOOLS_HASHES,
        "file_arrival.py": ARRIVAL_HASHES,
        "memory_agent.py": MEMORY_HASHES,
    }.get(name)
    if allowed is None:
        raise SystemExit(f"{name} is not patched from a live anchor")
    data = path.read_bytes()
    digest = _sha(data)
    if digest not in allowed:
        extra = ""
        if name == "memory_agent.py":
            extra = " Expected 72abea8563d096e614455b63f42220eab5f42ec8d1a291aa848a09f4154d2b8c or cad01a96840ddccf2f918aba4ecae31c7619db82e520d6a37305b85593a84d16."
        raise SystemExit(f"preimage mismatch for {name}: {digest}.{extra}")
    text, crlf = _normalise(data)
    patched = patch_text(name, text)
    ast.parse(patched)
    blob = _encode(patched, crlf)
    path.write_bytes(blob)
    return {"preimage_sha256": digest, "target_sha256": _sha(blob)}


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict[str, object]] = {}
    module = (ROOT / "live_gaps.py").read_bytes()
    ast.parse(module.decode("utf-8"))
    (out / "patched" / "live_gaps.py").parent.mkdir(parents=True, exist_ok=True)
    (out / "patched" / "live_gaps.py").write_bytes(module)
    files["live_gaps.py"] = {
        "preimage_sha256": LIVE_GAPS_PREIMAGE,
        "target_sha256": _sha(module),
        "patched": True,
    }
    specs = (
        ("file_tools.py", VENDOR / "file_tools.py", TOOLS_HASHES),
        ("file_tools.py", VENDOR / "file_tools_paged.py", TOOLS_HASHES),
        ("file_arrival.py", VENDOR / "file_arrival.py", ARRIVAL_HASHES),
        ("memory_agent.py", VENDOR / "memory_agent.py", MEMORY_HASHES),
        ("memory_agent.py", VENDOR / "memory_agent_arrival.py", MEMORY_HASHES),
    )
    seen: dict[str, list[dict[str, str]]] = {}
    for name, source, allowed in specs:
        data = source.read_bytes()
        digest = _sha(data)
        if digest not in allowed:
            raise SystemExit(f"vendored preimage mismatch for {source.name}: {digest}")
        patched = patch_text(name, data.decode("utf-8"))
        ast.parse(patched)
        blob = patched.encode("utf-8")
        seen.setdefault(name, []).append({"preimage_sha256": digest, "target_sha256": _sha(blob)})
        dest_name = source.name if source.name != name else name
        (out / "patched" / dest_name).write_bytes(blob)
    for name, rows in seen.items():
        files[name] = {
            "accepted_preimage_sha256": [row["preimage_sha256"] for row in rows],
            "target_sha256": [row["target_sha256"] for row in rows],
            "patched_at_install": True,
        }
    manifest = {
        "package": "file-follow",
        "applied": False,
        "switches_default": "off",
        "switches": ["ASTRA_FILE_INTENT_WIDE", "ASTRA_CLAIM_ATTEMPT_MATCH"],
        "memory_agent_preimage": (
            "72abea8563d096e614455b63f42220eab5f42ec8d1a291aa848a09f4154d2b8c "
            "is the post file-read memory_agent.py in this checkout. Lines 495-496 "
            "are the wants_files call. cad01a96840ddccf2f918aba4ecae31c7619db82e520d6a37305b85593a84d16 "
            "is that file after the file-arrival memory patch; those two lines are unchanged. "
            "Any other hash aborts before a file is written."
        ),
        "files": files,
    }
    text = json.dumps(manifest, indent=2) + "\n"
    (out / "MANIFEST.json").write_text(text, encoding="utf-8")
    (ROOT / "MANIFEST.json").write_text(text, encoding="utf-8")
    return manifest


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--patch":
        result = patch_live_file(Path(argv[1]))
        print(result["preimage_sha256"])
        print(result["target_sha256"])
        return 0
    if len(argv) != 1:
        raise SystemExit("usage: apply_file_follow.py OUT_DIR | apply_file_follow.py --patch LIVE_FILE")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
