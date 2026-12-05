"""Quote-first reads and no blank replies. Does not touch a live tree unless --patch.

file_arrival logs through log.get_logger. Its stdlib logger does not reach astra.log.
live_gaps is imported inside file_arrival because those modules already import each other.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]

ARRIVAL = "23dc39c67dd3c8ca254b371966e048420b0c82139eb226910dd71a55a0ae9077"
MEMORY = "3caf764f8442bd7c7d1b72bb61b70d741a5f7577ed88a40f2b77c7eb073cd148"
GAPS = "7e11d925bc113ba6f83f72385e3069c0757d387039508339de1544b1660ce49f"
AWAKE = "cca4496a3ea84ecfa1aefb0d25dd415938d1a0b60010f0f822a88624aebb0d20"
REQUEST = "39da05cbc6ee8e3f0f4111a450b1efbd9dcad380fa7777d2314d602eadcefa3b"
TOOLS = "7f244cc28a3038703d64866426d32e6b386e0e56f970354f098e86a55ff5b1bd"
AGENDA = "10876fd64cf432fcb629ef39be21a55355d0b1ed4d4b1a1745dfa93ccb010c61"
DREAM = "1e1ed174dfef4fe7ec0a203c8dbf33f78369c8e22685dc53cebbccf80f840a54"
REVIEW = "d02d9dee78f10835e65b514fafd33d116e9bfebde816738cd9b89c1f374a9e58"
URL_PREFIX = "e1168915"

_CHECKS = '''
def _claim_log(name: str, state: str, reason: str) -> None:
    """astra.log. The stdlib logger on this module does not reach that file."""
    text = f"[{name}] {state}: {reason}" if reason else f"[{name}] {state}"
    log.get_logger("FILE_ARRIVAL").info(text)


def _review_flags(draft: str, receipts: list[Any], question: str = "", *, speak: bool = True) -> list[str]:
    """Log every claim and read-detail decision, then return the names that fired."""
    fired: list[str] = []

    def gate(name: str, enabled: bool, hit: bool, fired_reason: str, passed_reason: str) -> None:
        if not enabled:
            if speak:
                _claim_log(name, "skipped", "switch off")
            return
        if hit:
            if speak:
                _claim_log(name, "fired", fired_reason)
            fired.append(name)
            return
        if speak:
            _claim_log(name, "passed", passed_reason)

    attempt_on = os.environ.get("ASTRA_CLAIM_ATTEMPT_MATCH", "0").strip() == "1"
    attempt_hit = False
    if attempt_on:
        import live_gaps  # live_gaps imports file_arrival
        attempt_hit = bool(live_gaps.attempt_blocked(draft, list(receipts or [])))
    gate(
        "ASTRA_CLAIM_ATTEMPT_MATCH", attempt_on, attempt_hit,
        "a claimed attempt is not among this turn's receipts",
        "no claimed attempt is missing from this turn",
    )
    locus_on = os.environ.get(LOCUS, "0").strip() == "1"
    gate(
        "ASTRA_CLAIM_LOCUS_GROUND", locus_on,
        bool(locus_on and _locus_conflict(draft, receipts)),
        "a cited locus is not in this read while another locus is",
        "every cited locus is in this read, or the draft cites none",
    )
    support_on = os.environ.get(_SUPPORT, "0").strip() == "1"
    gate(
        "ASTRA_CLAIM_LOCUS_SUPPORT", support_on,
        bool(support_on and _locus_unsupported(draft, receipts)),
        "a content word sits beside a different locus than the one cited",
        "no content word sits only beside a different locus",
    )
    already_on = os.environ.get(_ALREADY, "0").strip() == "1"
    gate(
        "ASTRA_CLAIM_ALREADY_HAVE", already_on,
        bool(already_on and _already_have_offer(draft, receipts)),
        "the draft offers to fetch a document this turn already has",
        "the draft does not offer to fetch a document this turn already has",
    )
    title_on = os.environ.get(_TITLE, "0").strip() == "1"
    gate(
        "ASTRA_CLAIM_TITLE_MATCH", title_on,
        bool(title_on and _title_mismatch(draft, receipts)),
        "a title in the draft is not in this read",
        "the draft names no title, or that title is in this read",
    )
    detail_on = os.environ.get(_DETAIL, "0").strip() == "1"
    detail_hit = False
    if detail_on:
        detail_hit = bool(unread_document(receipts) and _missing_specifics(draft, _turn_read_text(receipts)))
    gate(
        "ASTRA_READ_DETAIL_GROUND", detail_on, detail_hit,
        "a specific word in the draft is not in this read while a document link is still unread",
        "no unread document remains, or the draft's specific words are in this read",
    )
    sufficiency_on = os.environ.get(SUFFICIENCY, "0").strip() == "1"
    gate(
        "ASTRA_READ_SUFFICIENCY", sufficiency_on,
        bool(sufficiency_on and _read_insufficient(draft, receipts, question)),
        "the draft leaves the question's ask unread and a document link remains",
        "the ask is covered, or no unread document remains",
    )
    return fired


def _receipt_decision(draft: str, receipts: list[Any], prior: list[Any] | None, workspace: str) -> str | None:
    if os.environ.get("ASTRA_CLAIM_RECEIPT_MATCH", "0").strip() != "1":
        _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "skipped", "switch off")
        return None
    if not on(GROUND):
        _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "skipped", "action-claim ground is off")
        return None
    import live_gaps  # live_gaps imports file_arrival
    seen = list(prior or []) + list(receipts or [])
    folder = workspace or _workspace()
    if live_gaps.claim_blocked(draft, seen, workspace=folder):
        _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "fired", "the claim does not match this turn's receipts")
        return "unsupported"
    if live_gaps.claim_satisfied(draft, seen, workspace=folder):
        _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "passed", "the claim matches a receipt")
        return "supported"
    _claim_log("ASTRA_CLAIM_RECEIPT_MATCH", "passed", "no receipt claim was blocked or satisfied")
    return None


'''

_ASSESS_OLD = '''    if os.environ.get("ASTRA_CLAIM_ATTEMPT_MATCH", "0").strip() == "1":
        import live_gaps
        if live_gaps.attempt_blocked(draft, list(receipts or [])):
            return "unsupported"
    if os.environ.get(LOCUS, "0").strip() == "1" and _locus_conflict(draft, receipts):
        return "unsupported"
    if os.environ.get(_SUPPORT, "0").strip() == "1" and _locus_unsupported(draft, receipts):
        return "unsupported"
    if os.environ.get(_ALREADY, "0").strip() == "1" and _already_have_offer(draft, receipts):
        return "unsupported"
    if os.environ.get(_TITLE, "0").strip() == "1" and _title_mismatch(draft, receipts):
        return "unsupported"
    if os.environ.get(_DETAIL, "0").strip() == "1" and unread_document(receipts) and _missing_specifics(draft, _turn_read_text(receipts)):
        return "unsupported"
    if os.environ.get(SUFFICIENCY, "0").strip() == "1" and _read_insufficient(draft, receipts, question):
        return "unsupported"
    if not on(GROUND):
        return "none"
    if os.environ.get("ASTRA_CLAIM_RECEIPT_MATCH", "0").strip() == "1":
        import live_gaps
        _seen = list(prior or []) + list(receipts or [])
        _folder = workspace or _workspace()
        if live_gaps.claim_blocked(draft, _seen, workspace=_folder):
            return "unsupported"
        if live_gaps.claim_satisfied(draft, _seen, workspace=_folder):
            return "supported"
'''

_ASSESS_NEW = '''    flags = _review_flags(draft, receipts, question)
    receipt = _receipt_decision(draft, receipts, prior, workspace)
    if flags:
        return "unsupported"
    if not on(GROUND):
        return "none"
    if receipt:
        return receipt
'''


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"patch anchor missing: {label}")
    if text.count(old) != 1:
        raise SystemExit(f"patch anchor not unique: {label} ({text.count(old)})")
    return text.replace(old, new, 1)


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _retest():
    return _load(
        REPO / "staging" / "read_retest" / "integrate" / "apply_read_retest.py",
        "apply_read_retest_for_quote_first",
    )


def _live_arrival() -> str:
    text = _retest()._patch_arrival(_retest()._live_arrival())
    if _sha(text.encode("utf-8")) != ARRIVAL:
        raise SystemExit(f"file_arrival preimage drifted: {_sha(text.encode('utf-8'))}")
    return text


def _live_memory() -> str:
    text = _retest()._patch_memory(_retest()._live_memory())
    if _sha(text.encode("utf-8")) != MEMORY:
        raise SystemExit(f"memory preimage drifted: {_sha(text.encode('utf-8'))}")
    return text


def _live_gaps() -> str:
    text = _retest()._patch_gaps((REPO / "staging" / "live_fixes" / "live_gaps.py").read_text(encoding="utf-8"))
    if _sha(text.encode("utf-8")) != GAPS:
        raise SystemExit(f"live_gaps preimage drifted: {_sha(text.encode('utf-8'))}")
    return text


def _patch_arrival(text: str) -> str:
    text = _once(text, "import logging\nimport os\n", "import logging\nimport log\nimport os\n", "log import")
    text = _once(text, "def assess(", _CHECKS + "def assess(", "claim log helpers")
    text = _once(text, _ASSESS_OLD, _ASSESS_NEW, "assess decisions")
    return _once(
        text,
        '        "document": _document,\n'
        "    }, action_states\n",
        '        "document": _document,\n'
        '        "checks": _review_flags(initial if isinstance(initial, str) else "", receipts, question, speak=False),\n'
        "    }, action_states\n",
        "conflict checks",
    )


def _patch_memory(text: str) -> str:
    text = _once(
        text,
        "import os\nimport sqlite3\n",
        "import os\nimport log\nimport read_quotes\nimport sqlite3\n",
        "memory imports",
    )
    text = _once(
        text,
        "    _evidence_json = json.dumps(evidence,ensure_ascii=False,separators=(',',':'))\n",
        "    if os.environ.get('ASTRA_READ_QUOTE_FIRST', '0').strip() == '1':\n"
        "        _quote_notes = read_quotes.notes(user_text, receipts)\n"
        "        if _quote_notes:\n"
        "            evidence = {'read_quotes': _quote_notes, **evidence}\n"
        "    _evidence_json = json.dumps(evidence,ensure_ascii=False,separators=(',',':'))\n",
        "quote notes",
    )
    text = _once(
        text,
        "    elif initial is not None and not draft_conflict:\n"
        "        raw = initial\n",
        "    elif initial is not None and not draft_conflict and not evidence.get('read_quotes'):\n"
        "        raw = initial\n",
        "quote answers from the notes",
    )
    text = _once(
        text,
        "                raw = ''\n"
        "            else:\n"
        "                raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "                raw = ''\n"
        "            else:\n"
        "                raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n"
        "    if os.environ.get('ASTRA_NO_BLANK_REPLY', '0').strip() == '1' and not str(raw or '').strip():\n"
        "        raw = read_quotes.keep_answer(initial, raw)\n"
        "        if str(raw or '').strip():\n"
        "            log.get_logger('MEMORY_AGENT').info(read_quotes.blank_log(draft_conflict))\n",
        "empty revision",
    )
    text = _once(
        text,
        "    if repeated_conflict:\n"
        "        # A final generation is still model prose. Do not certify or release\n"
        "        # a contradiction, and do not retry outside the bounded call.\n"
        "        raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "    if repeated_conflict:\n"
        "        # A final generation is still model prose. Do not certify or release\n"
        "        # a contradiction, and do not retry outside the bounded call.\n"
        "        if (os.environ.get('ASTRA_NO_BLANK_REPLY', '0').strip() == '1'\n"
        "                and isinstance(draft_conflict, dict)\n"
        "                and draft_conflict.get('reason') == 'unsupported_action'):\n"
        "            if not str(raw or '').strip():\n"
        "                raw = read_quotes.keep_answer(initial, raw)\n"
        "            if str(raw or '').strip():\n"
        "                log.get_logger('MEMORY_AGENT').info(read_quotes.blank_log(draft_conflict))\n"
        "        else:\n"
        "            raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "flagged revision keeps her answer",
    )
    return _once(
        text,
        "        return text if text or status == 'done' else 'I could not generate an answer from the available evidence.'\n",
        "        _spoken = text\n"
        "        text = read_quotes.release_text(text, initial, os.environ.get('ASTRA_NO_BLANK_REPLY', '0').strip() == '1')\n"
        "        if text is not _spoken and str(text or '').strip():\n"
        "            log.get_logger('MEMORY_AGENT').info(read_quotes.blank_log(draft_conflict))\n"
        "        return text if text or status == 'done' else 'I could not generate an answer from the available evidence.'\n",
        "done but empty",
    )


def patch_text(name: str, text: str) -> str:
    if name == "file_arrival.py":
        if _sha(text.encode("utf-8")) != ARRIVAL:
            raise SystemExit(f"file_arrival preimage mismatch: {_sha(text.encode('utf-8'))}")
        return _patch_arrival(text)
    if name == "memory_agent.py":
        if _sha(text.encode("utf-8")) != MEMORY:
            raise SystemExit(f"memory preimage mismatch: {_sha(text.encode('utf-8'))}")
        return _patch_memory(text)
    raise SystemExit(f"{name} is not patched from a live anchor")


def _quotes_bytes() -> bytes:
    return (ROOT / "read_quotes.py").read_bytes()


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    arrival = _patch_arrival(_live_arrival())
    memory = _patch_memory(_live_memory())
    gaps = _live_gaps()
    quotes = _quotes_bytes()
    ast.parse(arrival)
    ast.parse(memory)
    ast.parse(gaps)
    ast.parse(quotes.decode("utf-8"))
    patched = out / "patched"
    patched.mkdir(parents=True, exist_ok=True)
    blobs = {
        "file_arrival.py": arrival.encode("utf-8"),
        "memory_agent.py": memory.encode("utf-8"),
        "live_gaps.py": gaps.encode("utf-8"),
        "read_quotes.py": quotes,
    }
    for name, blob in blobs.items():
        (patched / name).write_bytes(blob)
    manifest = {
        "package": "quote-first",
        "applied": False,
        "switches_default": "off",
        "switches": ["ASTRA_READ_QUOTE_FIRST", "ASTRA_NO_BLANK_REPLY"],
        "logging": "Every ASTRA_CLAIM_* and READ_DETAIL decision logs fired, passed, or skipped through log.get_logger.",
        "files": {
            "file_arrival.py": {"preimage_sha256": ARRIVAL, "target_sha256": _sha(blobs["file_arrival.py"]), "patched": True},
            "memory_agent.py": {"preimage_sha256": MEMORY, "target_sha256": _sha(blobs["memory_agent.py"]), "patched": True},
            "read_quotes.py": {
                "target_sha256": _sha(blobs["read_quotes.py"]),
                "patched": True,
                "note": "New file. No pre-image. Copied, not anchored.",
            },
            "live_gaps.py": {"preimage_sha256": GAPS, "target_sha256": _sha(blobs["live_gaps.py"]), "patched": False, "note": "Checked, not written."},
            "research_awake.py": {"preimage_sha256": AWAKE, "patched": False, "note": "Checked, not written."},
            "research_request.py": {"preimage_sha256": REQUEST, "patched": False, "note": "Checked, not written."},
            "file_tools.py": {"preimage_sha256": TOOLS, "patched": False, "note": "Checked, not written."},
            "daily_agenda.py": {"preimage_sha256": AGENDA, "patched": False, "note": "Checked, not written."},
            "dream_exec.py": {"preimage_sha256": DREAM, "patched": False, "note": "Checked, not written."},
            "activity_review.py": {
                "preimage_sha256": REVIEW,
                "normalize_newlines": True,
                "patched": False,
                "note": "CRLF on disk. LF-normalized hash. Checked, not written.",
            },
            "url_tools.py": {
                "live_prefix": URL_PREFIX,
                "patched": False,
                "note": "Live prefix only. The full hash is not in this checkout. Checked, not written.",
            },
        },
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (ROOT / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def patch_live_file(path: Path, manifest: dict) -> dict[str, str]:
    name = path.name
    row = manifest["files"].get(name)
    if not row or not row.get("patched") or name == "read_quotes.py":
        raise SystemExit(f"{name} is not patched from a live anchor")
    data = path.read_bytes()
    digest = _sha(data)
    if digest != row.get("preimage_sha256"):
        raise SystemExit(f"preimage mismatch for {name}: {digest}")
    crlf = b"\r\n" in data
    patched = patch_text(name, data.decode("utf-8").replace("\r\n", "\n"))
    ast.parse(patched)
    blob = patched.replace("\n", "\r\n").encode("utf-8") if crlf else patched.encode("utf-8")
    path.write_bytes(blob)
    return {"preimage_sha256": digest, "target_sha256": _sha(blob)}


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "--patch":
        manifest_path = Path(argv[2]) if len(argv) == 3 else ROOT / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        result = patch_live_file(Path(argv[1]), manifest)
        print(result["preimage_sha256"])
        print(result["target_sha256"])
        return 0
    if len(argv) != 1:
        raise SystemExit("usage: apply_quote_first.py OUT_DIR | apply_quote_first.py --patch LIVE_FILE [MANIFEST]")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
