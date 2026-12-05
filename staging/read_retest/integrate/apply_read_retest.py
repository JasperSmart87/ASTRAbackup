"""Retest fixes for the live read-ground install. Does not touch a live tree unless --patch.

live_gaps is imported inside file_arrival helpers because those modules already import each other.
The workspace repair in fetch_document has no switch.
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

MEMORY = "ba320c1b91a70525d8e960a67876ce04b44f7b7e83ab0036c88f8df2a3573f7c"
ARRIVAL = "ebb07b5f5c98225d78daa0b4514438176084623a0b3cd89134488eef9da9aae5"
AWAKE = "cca4496a3ea84ecfa1aefb0d25dd415938d1a0b60010f0f822a88624aebb0d20"
REQUEST = "39da05cbc6ee8e3f0f4111a450b1efbd9dcad380fa7777d2314d602eadcefa3b"
GAPS = "382ddfefec544a8ae1dd859fb54b1f9b7d17dcdc5e0e535262d6a02779a52662"
TOOLS = "7f244cc28a3038703d64866426d32e6b386e0e56f970354f098e86a55ff5b1bd"
AGENDA = "10876fd64cf432fcb629ef39be21a55355d0b1ed4d4b1a1745dfa93ccb010c61"
DREAM = "1e1ed174dfef4fe7ec0a203c8dbf33f78369c8e22685dc53cebbccf80f840a54"
REVIEW = "d02d9dee78f10835e65b514fafd33d116e9bfebde816738cd9b89c1f374a9e58"
URL_PREFIX = "e1168915"

WIDE = (
    "(os.environ.get('ASTRA_ACTION_CLAIM_GROUND', '0').strip() == '1' "
    "or os.environ.get('ASTRA_CLAIM_ATTEMPT_MATCH', '0').strip() == '1' "
    "or os.environ.get('ASTRA_CLAIM_LOCUS_GROUND', '0').strip() == '1' "
    "or os.environ.get('ASTRA_READ_SUFFICIENCY', '0').strip() == '1')"
)
WIDER = (
    WIDE[:-1]
    + " or os.environ.get('ASTRA_CLAIM_LOCUS_SUPPORT', '0').strip() == '1' "
    "or os.environ.get('ASTRA_CLAIM_ALREADY_HAVE', '0').strip() == '1' "
    "or os.environ.get('ASTRA_CLAIM_TITLE_MATCH', '0').strip() == '1' "
    "or os.environ.get('ASTRA_READ_DETAIL_GROUND', '0').strip() == '1')"
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"patch anchor missing: {label}")
    if text.count(old) != 1:
        raise SystemExit(f"patch anchor not unique: {label}")
    return text.replace(old, new, 1)


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HELPERS = '''
_SUPPORT = "ASTRA_CLAIM_LOCUS_SUPPORT"
_ALREADY = "ASTRA_CLAIM_ALREADY_HAVE"
_TITLE = "ASTRA_CLAIM_TITLE_MATCH"
_DETAIL = "ASTRA_READ_DETAIL_GROUND"
_CONTENT = re.compile(r"[A-Za-z][A-Za-z0-9]{5,}")
_CONTENT_STOP = {
    "section", "theorem", "lemma", "equation", "contains", "claims", "result", "results",
    "page", "pages", "would", "fetch", "exact", "statement", "verification", "paper",
    "attention", "memory", "runtime", "empirical",
}
_OFFER_HAVE = re.compile(
    r"\\b(?:would you like me to|shall I|should I|do you want me to)\\b"
    r".{0,140}\\b(?:fetch|verify|inspect|read|open|download)\\b",
    re.I,
)
_STAR_TITLE = re.compile(r"\\*([^*]{12,160})\\*")
_QUOTE_TITLE = re.compile(r"[\\"\\u201c]([^\\"\\u201d]{12,160})[\\"\\u201d]")


def _content_words(text: str) -> set[str]:
    return {
        word.lower() for word in _CONTENT.findall(text or "")
        if word.lower() not in _CONTENT_STOP
    }


def _locus_windows(read: str) -> dict[tuple[str, str], str]:
    windows: dict[tuple[str, str], str] = {}
    for match in _LOCUS.finditer(read or ""):
        key = (match.group(1).lower(), match.group(2))
        start = max(0, match.start() - 80)
        piece = read[start:match.end() + 500]
        windows[key] = (windows.get(key, "") + " " + piece).strip()
    return windows


def _locus_unsupported(draft: str, receipts: list[Any]) -> bool:
    """A cited locus that exists, while the sentence's words sit beside a different one."""
    read = _turn_read_text(receipts)
    windows = _locus_windows(read)
    if not windows:
        return False
    title = read[:200].lower()
    for match in _LOCUS.finditer(draft or ""):
        cited = (match.group(1).lower(), match.group(2))
        if cited not in windows:
            continue
        sentence = _clause_around(draft, match.start())
        cited_window = windows[cited].lower()
        for word in _content_words(sentence):
            if word in title or word in cited_window:
                continue
            if any(word in window.lower() for key, window in windows.items() if key != cited):
                return True
    return False


def _clause_around(text: str, index: int) -> str:
    start = max(text.rfind(".", 0, index), text.rfind("\\n", 0, index))
    end = text.find(".", index)
    if end < 0:
        end = len(text)
    return text[start + 1:end]


def _already_have_offer(draft: str, receipts: list[Any]) -> bool:
    if not _OFFER_HAVE.search(draft or ""):
        return False
    return any(_tool_name(row) in {"fetch_file", "read_document"} for row in turn_reads(receipts))


def _claimed_titles(text: str) -> list[str]:
    found = _STAR_TITLE.findall(text or "") + _QUOTE_TITLE.findall(text or "")
    return [re.sub(r"\\s+", " ", item).strip() for item in found if item.strip()]


def _title_mismatch(draft: str, receipts: list[Any]) -> bool:
    claimed = _claimed_titles(draft)
    if not claimed:
        return False
    read = re.sub(r"\\s+", " ", _turn_read_text(receipts)).lower()
    if not read:
        return False
    return any(title.lower() not in read for title in claimed)


def _missing_specifics(draft: str, read: str) -> bool:
    folded = (read or "").lower()
    missing = [
        word.lower() for word in _CONTENT.findall(draft or "")
        if len(word) >= 8 and word.lower() not in _CONTENT_STOP and word.lower() not in folded
    ]
    return bool(missing)


'''


def _patch_arrival_body(text: str) -> str:
    text = text.replace(
        '("ASTRA_CLAIM_ATTEMPT_MATCH", LOCUS, SUFFICIENCY)',
        '("ASTRA_CLAIM_ATTEMPT_MATCH", LOCUS, SUFFICIENCY, _SUPPORT, _ALREADY, _TITLE, _DETAIL)',
    )
    if text.count("_SUPPORT, _ALREADY, _TITLE, _DETAIL") != 1:
        raise SystemExit("patch anchor missing: review switches")
    text = _once(
        text,
        "def _locus_conflict(draft: str, receipts: list[Any]) -> bool:\n",
        HELPERS + "def _locus_conflict(draft: str, receipts: list[Any]) -> bool:\n",
        "retest helpers",
    )
    text = _once(
        text,
        "    if os.environ.get(LOCUS, \"0\").strip() == \"1\" and _locus_conflict(draft, receipts):\n"
        "        return \"unsupported\"\n",
        "    if os.environ.get(LOCUS, \"0\").strip() == \"1\" and _locus_conflict(draft, receipts):\n"
        "        return \"unsupported\"\n"
        "    if os.environ.get(_SUPPORT, \"0\").strip() == \"1\" and _locus_unsupported(draft, receipts):\n"
        "        return \"unsupported\"\n"
        "    if os.environ.get(_ALREADY, \"0\").strip() == \"1\" and _already_have_offer(draft, receipts):\n"
        "        return \"unsupported\"\n"
        "    if os.environ.get(_TITLE, \"0\").strip() == \"1\" and _title_mismatch(draft, receipts):\n"
        "        return \"unsupported\"\n"
        "    if os.environ.get(_DETAIL, \"0\").strip() == \"1\" and unread_document(receipts) and _missing_specifics(draft, _turn_read_text(receipts)):\n"
        "        return \"unsupported\"\n",
        "retest assess",
    )
    return _once(
        text,
        "    if os.environ.get(SUFFICIENCY, \"0\").strip() == \"1\" and _read_insufficient(\n"
        "            initial if isinstance(initial, str) else \"\", receipts, question):\n"
        "        _document = unread_document(receipts)\n",
        "    if os.environ.get(SUFFICIENCY, \"0\").strip() == \"1\" and _read_insufficient(\n"
        "            initial if isinstance(initial, str) else \"\", receipts, question):\n"
        "        _document = unread_document(receipts)\n"
        "    if not _document and os.environ.get(_DETAIL, \"0\").strip() == \"1\":\n"
        "        _draft = initial if isinstance(initial, str) else \"\"\n"
        "        if unread_document(receipts) and _missing_specifics(_draft, _turn_read_text(receipts)):\n"
        "            _document = unread_document(receipts)\n",
        "detail offer",
    )


def _patch_arrival(text: str) -> str:
    text = _patch_arrival_body(text)
    return _once(
        text,
        "    if (offered or _offered(receipts)) and not _locus_conflict(initial if isinstance(initial, str) else \"\", receipts):\n"
        "        return initial, draft_conflict, action_states\n",
        "    _draft = initial if isinstance(initial, str) else \"\"\n"
        "    _still = (\n"
        "        (os.environ.get(_SUPPORT, \"0\").strip() == \"1\" and _locus_unsupported(_draft, receipts))\n"
        "        or (os.environ.get(_ALREADY, \"0\").strip() == \"1\" and _already_have_offer(_draft, receipts))\n"
        "        or (os.environ.get(_TITLE, \"0\").strip() == \"1\" and _title_mismatch(_draft, receipts))\n"
        "        or (os.environ.get(_DETAIL, \"0\").strip() == \"1\" and unread_document(receipts)\n"
        "            and _missing_specifics(_draft, _turn_read_text(receipts)))\n"
        "    )\n"
        "    if (offered or _offered(receipts)) and not _locus_conflict(_draft, receipts) and not _still:\n"
        "        return initial, draft_conflict, action_states\n",
        "fetched draft can still be ungrounded",
    )


def _patch_memory(text: str) -> str:
    if text.count(WIDE) != 5:
        raise SystemExit(f"patch anchor not unique: claim gates ({text.count(WIDE)})")
    return text.replace(WIDE, WIDER)


def _patch_gaps(text: str) -> str:
    return _once(
        text,
        "    import file_tools\n"
        "    saved = file_tools.fetch_file(target, **kwargs)\n",
        "    import file_tools\n"
        "    if not kwargs.get(\"workspace\"):\n"
        "        try:\n"
        "            kwargs[\"workspace\"] = file_tools.workspace_dir()\n"
        "        except Exception:\n"
        "            kwargs[\"workspace\"] = \"\"\n"
        "    if not kwargs.get(\"workspace\"):\n"
        "        return {\"saved\": False, \"fact\": \"workspace was not resolved\"}\n"
        "    saved = file_tools.fetch_file(target, **kwargs)\n",
        "fetch workspace",
    )


def _live_arrival() -> str:
    ground = _load(
        REPO / "staging" / "read_ground" / "integrate" / "apply_read_ground.py",
        "apply_read_ground_for_retest",
    )
    text = ground._patch_arrival(ground._live_arrival())
    if _sha(text.encode("utf-8")) != ARRIVAL:
        raise SystemExit(f"file_arrival preimage drifted: {_sha(text.encode('utf-8'))}")
    return text


def _live_memory() -> str:
    ground = _load(
        REPO / "staging" / "read_ground" / "integrate" / "apply_read_ground.py",
        "apply_read_ground_memory_for_retest",
    )
    text = ground._patch_memory(ground._live_memory())
    if _sha(text.encode("utf-8")) != MEMORY:
        raise SystemExit(f"memory preimage drifted: {_sha(text.encode('utf-8'))}")
    return text


def patch_text(name: str, text: str) -> str:
    if name == "file_arrival.py":
        return _patch_arrival(text)
    if name == "memory_agent.py":
        return _patch_memory(text)
    if name == "live_gaps.py":
        return _patch_gaps(text)
    raise SystemExit(f"{name} is not patched from a live anchor")


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    gaps_src = (REPO / "staging" / "live_fixes" / "live_gaps.py").read_bytes()
    if _sha(gaps_src) != GAPS:
        raise SystemExit("live_gaps preimage drifted")
    arrival = _patch_arrival(_live_arrival())
    memory = _patch_memory(_live_memory())
    gaps = _patch_gaps(gaps_src.decode("utf-8"))
    ast.parse(arrival)
    ast.parse(memory)
    ast.parse(gaps)
    patched = out / "patched"
    patched.mkdir(parents=True, exist_ok=True)
    blobs = {
        "file_arrival.py": arrival.encode("utf-8"),
        "memory_agent.py": memory.encode("utf-8"),
        "live_gaps.py": gaps.encode("utf-8"),
    }
    for name, blob in blobs.items():
        (patched / name).write_bytes(blob)
    manifest = {
        "package": "read-retest",
        "applied": False,
        "switches_default": "off",
        "switches": [
            "ASTRA_CLAIM_LOCUS_SUPPORT",
            "ASTRA_CLAIM_ALREADY_HAVE",
            "ASTRA_CLAIM_TITLE_MATCH",
            "ASTRA_READ_DETAIL_GROUND",
        ],
        "unconditional": "fetch_document supplies workspace before fetch_file. No switch.",
        "files": {
            "file_arrival.py": {"preimage_sha256": ARRIVAL, "target_sha256": _sha(blobs["file_arrival.py"]), "patched": True},
            "memory_agent.py": {"preimage_sha256": MEMORY, "target_sha256": _sha(blobs["memory_agent.py"]), "patched": True},
            "live_gaps.py": {"preimage_sha256": GAPS, "target_sha256": _sha(blobs["live_gaps.py"]), "patched": True,
                             "note": "workspace is passed into fetch_file. No switch."},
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
    if not row or not row.get("patched"):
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
        raise SystemExit("usage: apply_read_retest.py OUT_DIR | apply_read_retest.py --patch LIVE_FILE [MANIFEST]")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
