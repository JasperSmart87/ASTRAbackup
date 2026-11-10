"""Fresh-read budget, locus grounding, and read sufficiency.

Does not touch a live tree unless called with --patch. live_gaps and
file_arrival stay inside the patched functions: those modules already import
each other.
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

MEMORY = "1aeedf8ea40bfb5587b18c9956de4485f8f3de3b15b3d1ee66a923a54ce6d706"
LIVE_GAPS = "382ddfefec544a8ae1dd859fb54b1f9b7d17dcdc5e0e535262d6a02779a52662"
FILE_ARRIVAL = "336eba8e19138ef5eb2c0011f261bc7014d4d5d2c989774a7798aaeccd626cdd"
FILE_TOOLS = "7f244cc28a3038703d64866426d32e6b386e0e56f970354f098e86a55ff5b1bd"
RESEARCH_REQUEST = "fcd54d081ac8aeb6f97049a0211888cf1d9e41303f7d500821ff955d216e4137"
DAILY_AGENDA = "10876fd64cf432fcb629ef39be21a55355d0b1ed4d4b1a1745dfa93ccb010c61"
DREAM_EXEC = "1e1ed174dfef4fe7ec0a203c8dbf33f78369c8e22685dc53cebbccf80f840a54"
RESEARCH_AWAKE = "3cd87bfc615fc5968e5ca9cea0f967a1f5a474436b5796e6f500ab20405d4788"
ACTIVITY_REVIEW = "d02d9dee78f10835e65b514fafd33d116e9bfebde816738cd9b89c1f374a9e58"

OLD_WIDE = (
    "(os.environ.get('ASTRA_ACTION_CLAIM_GROUND', '0').strip() == '1' "
    "or os.environ.get('ASTRA_CLAIM_ATTEMPT_MATCH', '0').strip() == '1')"
)
NEW_WIDE = (
    "(os.environ.get('ASTRA_ACTION_CLAIM_GROUND', '0').strip() == '1' "
    "or os.environ.get('ASTRA_CLAIM_ATTEMPT_MATCH', '0').strip() == '1' "
    "or os.environ.get('ASTRA_CLAIM_LOCUS_GROUND', '0').strip() == '1' "
    "or os.environ.get('ASTRA_READ_SUFFICIENCY', '0').strip() == '1')"
)
REVIEW_GATE = (
    "on(GROUND) or os.environ.get(\"ASTRA_CLAIM_ATTEMPT_MATCH\", \"0\").strip() == \"1\""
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


def _live_memory() -> str:
    follow = _load(
        REPO / "staging" / "file_follow" / "integrate" / "apply_file_follow.py",
        "apply_file_follow_for_read_ground",
    )
    fixes = _load(
        REPO / "staging" / "live_fixes" / "integrate" / "apply_live_fixes.py",
        "apply_live_fixes_for_read_ground",
    )
    source = (REPO / "staging" / "file_follow" / "vendor" / "memory_agent_arrival.py").read_text(encoding="utf-8")
    followed = follow._patch_memory(source)
    if _sha(followed.encode("utf-8")) != "ad912797e09081fcbfbf9a924ac2a29f490505b297e2735fca0e3765a2219185":
        raise SystemExit("file-follow memory preimage drifted")
    text = fixes._patch_memory(followed)
    if _sha(text.encode("utf-8")) != MEMORY:
        raise SystemExit(f"live memory preimage drifted: {_sha(text.encode('utf-8'))}")
    return text


def _live_arrival() -> str:
    follow = _load(
        REPO / "staging" / "file_follow" / "integrate" / "apply_file_follow.py",
        "apply_file_follow_arrival_for_read_ground",
    )
    source = (REPO / "staging" / "file_follow" / "vendor" / "file_arrival.py").read_text(encoding="utf-8")
    text = follow._patch_arrival(source)
    if _sha(text.encode("utf-8")) != FILE_ARRIVAL:
        raise SystemExit(f"live file_arrival preimage drifted: {_sha(text.encode('utf-8'))}")
    return text


def _checked(name: str, digest: str) -> None:
    path = {
        "live_gaps.py": REPO / "staging" / "live_fixes" / "live_gaps.py",
        "research_awake.py": REPO / "staging" / "research_awake" / "research_awake.py",
    }[name]
    got = _sha(path.read_bytes())
    if got != digest:
        raise SystemExit(f"{name} preimage drifted: {got}")


def _activity_lf() -> None:
    awake = _load(
        REPO / "staging" / "research_awake" / "integrate" / "apply_research_awake.py",
        "apply_research_awake_for_read_ground",
    )
    raw = (REPO / "staging" / "research_awake" / "vendor" / "activity_review.py").read_bytes()
    patched = awake._patch_review(raw.decode("utf-8").replace("\r\n", "\n"))
    if _sha(patched.encode("utf-8")) != ACTIVITY_REVIEW:
        raise SystemExit("activity_review LF hash drifted")
    crlf = patched.replace("\n", "\r\n").encode("utf-8")
    if _sha(crlf.replace(b"\r\n", b"\n")) != ACTIVITY_REVIEW:
        raise SystemExit("activity_review CRLF normalization drifted")


HELPERS = '''
_FRESH = "ASTRA_REPLY_FRESH_READ_FIRST"
_FRESH_LOCUS = re.compile(
    r"\\b(?:Section|Proposition|Theorem|Lemma|Equation|pages?)\\s+\\d+(?:\\.\\d+)*\\b",
    re.I,
)
_FRESH_ID = re.compile(r"\\b\\d{4}\\.\\d{4,5}(?:v\\d+)?\\b", re.I)


def _fresh_read_first():
    return os.environ.get(_FRESH, '0').strip() == '1'


def _fresh_flat(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return ' '.join(_fresh_flat(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return ' '.join(_fresh_flat(item) for item in value)
    return ''


def _fresh_success(receipt):
    return bool(isinstance(receipt, dict) and receipt.get('success')
                and _tool_name(receipt) in ('read_document', 'read_url'))


def _fresh_ids(receipt):
    ids = {item.lower() for item in _FRESH_ID.findall(_receipt_json(receipt))}
    result = receipt.get('result') if isinstance(receipt.get('result'), dict) else {}
    args = receipt.get('arguments') if isinstance(receipt.get('arguments'), dict) else {}
    for raw in (args.get('path'), args.get('url'), result.get('path'), result.get('final_url')):
        if not isinstance(raw, str) or not raw:
            continue
        stem = raw.replace('\\\\', '/').rsplit('/', 1)[-1].rsplit('.', 1)[0]
        if len(stem) >= 4:
            ids.add(stem.lower())
    return ids


def _fresh_competes(receipt, dialogue):
    if not _fresh_success(receipt):
        return False
    text = _fresh_flat(dialogue)
    if not text or not _FRESH_LOCUS.search(text):
        return False
    return any(re.search(r'\\b' + re.escape(item) + r'\\b', text, re.I) for item in _fresh_ids(receipt))


def _read_floor(receipt, dialogue):
    """Chars of this read that must survive while a prior claim about the same document remains."""
    if not _fresh_read_first() or not _fresh_competes(receipt, dialogue):
        return 0
    result = receipt.get('result') if isinstance(receipt.get('result'), dict) else {}
    body = str(result.get('text') or result.get('description') or '')
    return len(body) or len(_receipt_json(receipt))


'''

CAP = '''def _cap_receipt(receipt, limit=REPLY_RECEIPT_CHARS, floor=0):
    """A model view of one receipt of at most about limit characters; the journal keeps the full one.

    ASTRA_REPLY_FRESH_READ_FIRST: a this-turn read_document or read_url is not cut
    below a prior dialogue claim about the same document. The kept text is the tail.
    """
    text = _receipt_json(receipt)
    if len(text) <= limit:
        return receipt
    if _fresh_read_first() and floor and _fresh_success(receipt):
        keep = max(int(floor), limit)
        if len(text) <= keep:
            return receipt
        result = receipt.get('result') if isinstance(receipt.get('result'), dict) else {}
        body = str(result.get('text') or result.get('description') or '')
        if body:
            view = {**receipt, 'result': {**result, 'text': body[-keep:]}}
            if len(_receipt_json(view)) <= keep + 800:
                return view
        return receipt
    for cap, items in ((800, 8), (400, 6), (200, 4), (100, 3), (60, 2), (30, 1)):
        view = _shrink_value(receipt, cap, items)
        if len(_receipt_json(view)) <= limit:
            return view
    keep = max(40, limit - 160)
    return {'tool': _tool_name(receipt), 'success': bool(receipt.get('success')),
            'excerpt': text[:keep] + ' ' + _cut_mark(len(text) - keep, 'chars'),   # audit F3
            'note': 'Full result kept in the turn journal.'}
'''

DEEP_FIRST = '''    if _fresh_read_first():
        # file_arrival imports live_gaps, which imports file_arrival.
        import file_arrival as _fa_reads
        _reads = _fa_reads.turn_reads(receipts)
        if any(_fresh_competes(r, work.get('recent_dialogue')) for r in _reads):
            work.pop('recent_dialogue', None)
            ok, q_new, s_new = attempt('dialogue-trimmed')
            if ok:
                return done(q_new, s_new)
        elif work.get('recent_dialogue'):
            work['recent_dialogue'] = _deep_tail(work['recent_dialogue'])
            ok, q_new, s_new = attempt('dialogue')
            if ok:
                return done(q_new, s_new)
    if isinstance(work.get('tool_results'), list):
        _left = work.get('recent_dialogue')
        _floors = {}
        if _fresh_read_first():
            _floors = {_fa_reads.document_key(r): _read_floor(r, _left) for r in _fa_reads.turn_reads(receipts)}
        work['tool_results'] = [_cap_receipt(
            r, REPLY_SUMMARY_CHARS,
            floor=_floors.get(_fa_reads.document_key(r), 0) if _fresh_read_first() else 0,
        ) for r in work['tool_results']]
'''

OFFER = '''            if conversation and receipts:
                # Continue the native answer already generated after the tool.
                # Re-querying here used to replace it with a second full answer.
                body_answer = content
                _another_round = _own_end or round_index < max_rounds + (1 if _wrapup else 0)
                if (_another_round and not _sufficiency_offered and daily
                        and __import__('os').environ.get('ASTRA_READ_SUFFICIENCY', '0').strip() == '1'
                        and isinstance(content, str) and content.strip()):
                    # file_arrival imports live_gaps, which imports file_arrival.
                    import file_arrival as _fa_suf
                    if (_fa_suf.assess(content, receipts, question=user_text) == 'unsupported'
                            and _fa_suf.unread_document(receipts)):
                        _sufficiency_offered = True
                        _file_names = set(TOOL_GROUPS.get('files') or ())
                        _have = {t['function']['name'] for t in active_daily}
                        active_daily = list(active_daily) + [
                            t for t in daily.get('schema') or []
                            if t['function']['name'] in _file_names and t['function']['name'] not in _have]
                        history.append({'role': 'assistant', 'content': content})
                        body_answer = None
                        continue
            break
'''


def _patch_memory(text: str) -> str:
    if text.count(OLD_WIDE) != 5:
        raise SystemExit(f"patch anchor not unique: claim gates ({text.count(OLD_WIDE)})")
    text = text.replace(OLD_WIDE, NEW_WIDE)
    text = _once(
        text,
        "def _cap_receipt(receipt, limit=REPLY_RECEIPT_CHARS):\n"
        "    \"\"\"A model view of one receipt of at most about limit characters; the journal keeps the full one.\"\"\"\n"
        "    text = _receipt_json(receipt)\n"
        "    if len(text) <= limit:\n"
        "        return receipt\n"
        "    for cap, items in ((800, 8), (400, 6), (200, 4), (100, 3), (60, 2), (30, 1)):\n"
        "        view = _shrink_value(receipt, cap, items)\n"
        "        if len(_receipt_json(view)) <= limit:\n"
        "            return view\n"
        "    keep = max(40, limit - 160)\n"
        "    return {'tool': _tool_name(receipt), 'success': bool(receipt.get('success')),\n"
        "            'excerpt': text[:keep] + ' ' + _cut_mark(len(text) - keep, 'chars'),   # audit F3\n"
        "            'note': 'Full result kept in the turn journal.'}\n",
        HELPERS + CAP,
        "cap receipt",
    )
    text = _once(
        text,
        "    if isinstance(work.get('tool_results'), list):\n"
        "        work['tool_results'] = [_cap_receipt(r, REPLY_SUMMARY_CHARS) for r in work['tool_results']]\n",
        DEEP_FIRST,
        "dialogue before results",
    )
    text = _once(
        text,
        "        work['tool_results'] = [_cap_receipt(r, 200) for r in work['tool_results'][-3:]]\n",
        "        _left = work.get('recent_dialogue')\n"
        "        _floors = {}\n"
        "        if _fresh_read_first():\n"
        "            import file_arrival as _fa_reads\n"
        "            _floors = {_fa_reads.document_key(r): _read_floor(r, _left) for r in _fa_reads.turn_reads(receipts)}\n"
        "        work['tool_results'] = [_cap_receipt(r, 200, floor=(_floors.get(_fa_reads.document_key(r), 0) if _fresh_read_first() else 0)) for r in work['tool_results'][-3:]]\n",
        "collapsed floor",
    )
    text = _once(
        text,
        "        initial, draft_conflict, action_states = _fa_ground.prepare_revision(\n"
        "            initial, draft_conflict, action_states, receipts)\n",
        "        initial, draft_conflict, action_states = _fa_ground.prepare_revision(\n"
        "            initial, draft_conflict, action_states, receipts, question=user_text)\n",
        "question",
    )
    text = _once(
        text,
        "    body_answer = None\n",
        "    body_answer = None\n"
        "    _sufficiency_offered = False\n",
        "one pass",
    )
    return _once(
        text,
        "            if conversation and receipts:\n"
        "                # Continue the native answer already generated after the tool.\n"
        "                # Re-querying here used to replace it with a second full answer.\n"
        "                body_answer = content\n"
        "            break\n",
        OFFER,
        "offer fetch",
    )


ARRIVAL_HELPERS = '''
LOCUS = "ASTRA_CLAIM_LOCUS_GROUND"
SUFFICIENCY = "ASTRA_READ_SUFFICIENCY"
_LOCUS = re.compile(
    r"\\b(Section|Proposition|Theorem|Lemma|Equation|pages?)\\s+(\\d+(?:\\.\\d+)*)\\b",
    re.I,
)
_ARXIV = re.compile(r"\\b\\d{4}\\.\\d{4,5}(?:v\\d+)?\\b", re.I)
_DETAIL = ("proof", "theorem", "figure", "equation", "lemma", "proposition")
_SUMMARY_Q = re.compile(r"\\b(?:summar(?:y|ise|ize)|abstract|overview)\\b", re.I)
_PERMISSION = re.compile(
    r"\\b(?:would you like me to|shall I|should I|do you want me to)\\b"
    r".{0,80}\\b(?:inspect|fetch|read|open|download)\\b"
    r".{0,40}\\b(?:pdf|paper|document|file)\\b",
    re.I,
)


def _review_on() -> bool:
    return on(GROUND) or any(
        os.environ.get(name, "0").strip() == "1"
        for name in ("ASTRA_CLAIM_ATTEMPT_MATCH", LOCUS, SUFFICIENCY)
    )


def _flat(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(_flat(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(_flat(item) for item in value)
    return ""


def _loci(text: str) -> set[tuple[str, str]]:
    return {(match.group(1).lower(), match.group(2)) for match in _LOCUS.finditer(text or "")}


_TURN_READS = {"read_document", "read_url", "fetch_file"}


def turn_reads(receipts: list[Any]) -> list[Any]:
    """read_document, read_url, and fetch_file receipts already on this turn.

    The same objects the tools appended. Nothing is copied into another store.
    """
    return [
        row for row in receipts or []
        if isinstance(row, dict) and row.get("success") is True and _tool_name(row) in _TURN_READS
    ]


def document_key(receipt: dict) -> str:
    """One id for an abstract page, its PDF, and the read of that PDF."""
    found = _ARXIV.search(_flat(receipt)[:20000])
    if found:
        return found.group(0).lower()
    args = receipt.get("arguments") if isinstance(receipt.get("arguments"), dict) else {}
    for raw in (args.get("url"), args.get("path")):
        if isinstance(raw, str) and raw.strip():
            return raw.strip().lower()
    return _tool_name(receipt)


def _turn_read_text(receipts: list[Any]) -> str:
    parts = []
    for receipt in turn_reads(receipts):
        if _tool_name(receipt) not in {"read_document", "read_url"}:
            continue
        parts.append(_flat(receipt.get("result")))
    return "\\n".join(parts)


def _locus_conflict(draft: str, receipts: list[Any]) -> bool:
    read = _turn_read_text(receipts)
    draft_loci = _loci(draft)
    read_loci = _loci(read)
    if not draft_loci or not read_loci:
        return False
    return any(item not in read_loci for item in draft_loci)


def unread_document(receipts: list[Any]) -> str:
    """A document URL in this turn's read_url or web_search that was not fetched or read."""
    # live_gaps imports file_arrival from inside its own helpers.
    import live_gaps

    links: list[str] = []
    covered = "\\n".join(
        _flat(row)[:20000] for row in turn_reads(receipts) if _tool_name(row) in {"fetch_file", "read_document"}
    )
    for receipt in receipts or []:
        if not isinstance(receipt, dict) or receipt.get("success") is not True:
            continue
        if _tool_name(receipt) not in {"read_url", "web_search"}:
            continue
        url = live_gaps.document_url(_flat(receipt)[:20000])
        if url:
            links.append(url)
    folded = covered.lower()
    for url in links:
        token = _ARXIV.search(url)
        key = token.group(0).lower() if token else url.lower()
        if key in folded or url.lower() in folded:
            continue
        return url
    return ""


def _missing_ask(question: str, read: str) -> bool:
    if not str(question or "").strip():
        return False
    asked = _loci(question)
    if _SUMMARY_Q.search(question) and not asked:
        return False
    have = _loci(read)
    if any(item not in have for item in asked):
        return True
    for word in _DETAIL:
        pattern = r"\\b" + word + r"s?\\b"
        if re.search(pattern, question, re.I) and not re.search(pattern, read, re.I):
            return True
    return False


def _covers_ask(draft: str, question: str) -> bool:
    asked = _loci(question)
    if asked and all(item in _loci(draft) for item in asked):
        return True
    for word in _DETAIL:
        pattern = r"\\b" + word + r"s?\\b"
        if re.search(pattern, question, re.I) and re.search(pattern, draft, re.I):
            return True
    return False


def _read_insufficient(draft: str, receipts: list[Any], question: str) -> bool:
    read = _turn_read_text(receipts)
    if not _missing_ask(question, read) or not unread_document(receipts):
        return False
    if _PERMISSION.search(draft or ""):
        return True
    return not _covers_ask(draft or "", question)


def _offered(receipts: list[Any]) -> bool:
    """The revision fetch is a real fetch_file receipt on this turn's list."""
    return any(_tool_name(row) == "fetch_file" for row in turn_reads(receipts))


'''


def _patch_arrival(text: str) -> str:
    text = text.replace(
        f"if not ({REVIEW_GATE})",
        "if not _review_on()",
    )
    text = _once(
        text,
        "    if draft_conflict or not (on(GROUND) or os.environ.get(\"ASTRA_CLAIM_ATTEMPT_MATCH\", \"0\").strip() == \"1\"):\n",
        "    if draft_conflict or not _review_on():\n",
        "prepare gate",
    )
    if text.count("if not _review_on()") < 3 or "draft_conflict or not _review_on()" not in text:
        raise SystemExit("patch anchor missing: review gates")
    text = _once(
        text,
        "def unsupported(draft: str, receipts: list[Any], *, workspace: str = \"\") -> bool:\n",
        ARRIVAL_HELPERS + "def unsupported(draft: str, receipts: list[Any], *, workspace: str = \"\") -> bool:\n",
        "helpers",
    )
    text = _once(
        text,
        "def assess(draft: str, receipts: list[Any], *, prior: list[Any] | None = None, workspace: str = \"\") -> str:\n",
        "def assess(draft: str, receipts: list[Any], *, prior: list[Any] | None = None, workspace: str = \"\", question: str = \"\") -> str:\n",
        "assess question",
    )
    text = _once(
        text,
        "        if live_gaps.attempt_blocked(draft, list(receipts or [])):\n"
        "            return \"unsupported\"\n"
        "    if not on(GROUND):\n",
        "        if live_gaps.attempt_blocked(draft, list(receipts or [])):\n"
        "            return \"unsupported\"\n"
        "    if os.environ.get(LOCUS, \"0\").strip() == \"1\" and _locus_conflict(draft, receipts):\n"
        "        return \"unsupported\"\n"
        "    if os.environ.get(SUFFICIENCY, \"0\").strip() == \"1\" and _read_insufficient(draft, receipts, question):\n"
        "        return \"unsupported\"\n"
        "    if not on(GROUND):\n",
        "locus and sufficiency",
    )
    text = _once(
        text,
        "def prepare_revision(initial, draft_conflict, action_states, receipts):\n",
        "def prepare_revision(initial, draft_conflict, action_states, receipts, question=\"\", offered=False):\n",
        "prepare signature",
    )
    text = _once(
        text,
        "    status = assess(initial if isinstance(initial, str) else \"\", receipts)\n",
        "    status = assess(initial if isinstance(initial, str) else \"\", receipts, question=question)\n",
        "assess call",
    )
    text = _once(
        text,
        "        _log_decision(\"supported\")\n"
        "        return initial, draft_conflict, action_states\n"
        "    _log_decision(\"unsupported\")\n"
        "    record = None\n",
        "        _log_decision(\"supported\")\n"
        "        return initial, draft_conflict, action_states\n"
        "    if (offered or _offered(receipts)) and not _locus_conflict(initial if isinstance(initial, str) else \"\", receipts):\n"
        "        return initial, draft_conflict, action_states\n"
        "    _log_decision(\"unsupported\")\n"
        "    record = None\n",
        "one revision",
    )
    text = _once(
        text,
        "    return initial, {\n"
        "        \"tool\": \"read_document\" if record else \"\",\n",
        "    _document = \"\"\n"
        "    if os.environ.get(SUFFICIENCY, \"0\").strip() == \"1\" and _read_insufficient(\n"
        "            initial if isinstance(initial, str) else \"\", receipts, question):\n"
        "        _document = unread_document(receipts)\n"
        "    return initial, {\n"
        "        \"tool\": \"fetch_file\" if _document else (\"read_document\" if record else \"\"),\n",
        "offer tool",
    )
    text = _once(
        text,
        "        \"acted\": record is not None,\n"
        "        \"record\": record.get(\"result\") if isinstance(record, dict) else None,\n"
        "    }, action_states\n",
        "        \"acted\": record is not None,\n"
        "        \"record\": record.get(\"result\") if isinstance(record, dict) else None,\n"
        "        \"document\": _document,\n"
        "    }, action_states\n",
        "document",
    )
    text = _once(
        text,
        "def revise_once(draft: str, receipts: list[Any], *, reword: Callable[..., str] | None, act: Callable[[], Any] | None = None, workspace: str = \"\") -> dict[str, Any]:\n",
        "def revise_once(draft: str, receipts: list[Any], *, reword: Callable[..., str] | None, act: Callable[[], Any] | None = None, workspace: str = \"\", question: str = \"\") -> dict[str, Any]:\n",
        "revise question",
    )
    text = text.replace(
        "assess(draft, receipts, workspace=workspace)",
        "assess(draft, receipts, workspace=workspace, question=question)",
    )
    return text.replace(
        "assess(text, current, workspace=workspace)",
        "assess(text, current, workspace=workspace, question=question)",
    )


def _patch_awake(text: str) -> str:
    return _once(
        text,
        "import logging\n"
        "import os\n"
        "from typing import Any, Callable\n",
        "import os\n"
        "from typing import Any, Callable\n",
        "drop logging import",
    ).replace(
        "log = logging.getLogger(\"research_awake\")\n"
        "log.setLevel(logging.INFO)\n",
        "class _AwakeLog:\n"
        "    \"\"\"Same words as before. log.get_logger is what the other tags write to astra.log.\"\"\"\n"
        "\n"
        "    def _sink(self):\n"
        "        return __import__(\"log\").get_logger(\"RESEARCH_AWAKE\")\n"
        "\n"
        "    def _text(self, msg: str, args: tuple[Any, ...]) -> str:\n"
        "        return msg % args if args else msg\n"
        "\n"
        "    def info(self, msg: str, *args: Any) -> None:\n"
        "        self._sink().info(self._text(msg, args))\n"
        "\n"
        "    def warning(self, msg: str, *args: Any) -> None:\n"
        "        self._sink().warning(self._text(msg, args))\n"
        "\n"
        "\n"
        "log = _AwakeLog()\n",
        1,
    )


def _patch_awake_step(text: str) -> str:
    text = _once(
        text,
        "    consumed = 0\n"
        "    verdict = None\n"
        "    verify_line = \"\"\n"
        "    for receipt in receipts or []:\n",
        "    consumed = 0\n"
        "    verdict = None\n"
        "    verify_line = \"\"\n"
        "    _read_step = set()\n"
        "    for receipt in receipts or []:\n",
        "one step set",
    )
    return _once(
        text,
        "        if name in RESEARCH_TOOLS:\n"
        "            query = str(arguments.get(\"query\") or arguments.get(\"url\") or arguments.get(\"topic\") or \"\")\n"
        "            if research_request.consume(query=query, summary=str(receipt.get(\"result\") or \"\")[:300], tags=[\"awake\"]):\n"
        "                consumed += 1\n"
        "                log.info(\"[RESEARCH-AWAKE] consumed a step on %s\", name)\n",
        "        _charge = name in RESEARCH_TOOLS\n"
        "        if name in (\"read_url\", \"fetch_file\", \"read_document\"):\n"
        "            # file_arrival imports live_gaps, which imports file_arrival.\n"
        "            import file_arrival as _fa_step\n"
        "            _key = _fa_step.document_key(receipt)\n"
        "            if _key in _read_step:\n"
        "                _charge = False\n"
        "            elif name in RESEARCH_TOOLS:\n"
        "                _read_step.add(_key)\n"
        "        if _charge:\n"
        "            query = str(arguments.get(\"query\") or arguments.get(\"url\") or arguments.get(\"topic\") or \"\")\n"
        "            if research_request.consume(query=query, summary=str(receipt.get(\"result\") or \"\")[:300], tags=[\"awake\"]):\n"
        "                consumed += 1\n"
        "                log.info(\"[RESEARCH-AWAKE] consumed a step on %s\", name)\n",
        "one research step",
    )


def _patch_request_reuse(text: str) -> str:
    """A claim that already has an open request keeps that chain. Dream and awake both spend it."""
    return _once(
        text,
        "    depth = max(1, min(12, depth))\n"
        "    state = {\n"
        "        \"open\": True,\n"
        "        \"topic\": str(topic or \"\").strip(),\n",
        "    depth = max(1, min(12, depth))\n"
        "    topic_s = str(topic or \"\").strip()\n"
        "    existing = read()\n"
        "    same_claim = {item.upper() for item in re.findall(r\"\\bC\\d+\\b\", topic_s, flags=re.I)} & {\n"
        "        item.upper() for item in re.findall(r\"\\bC\\d+\\b\", str(existing.get(\"topic\") or \"\"), flags=re.I)}\n"
        "    if same_claim and is_open():\n"
        "        try:\n"
        "            grown = int(existing.get(\"max_steps\") or depth)\n"
        "        except (TypeError, ValueError):\n"
        "            grown = depth\n"
        "        if depth > grown:\n"
        "            existing[\"remaining\"] = _remaining(existing) + (depth - grown)\n"
        "            existing[\"max_steps\"] = depth\n"
        "        try:\n"
        "            _atomic_write(STATE_PATH, existing)\n"
        "        except OSError as _e:\n"
        "            print(f\"[research_request] could not write {STATE_PATH}: {_e}\", flush=True)\n"
        "        return existing\n"
        "    state = {\n"
        "        \"open\": True,\n"
        "        \"topic\": topic_s,\n",
        "reuse open claim",
    )


def patch_text(name: str, text: str) -> str:
    if name == "memory_agent.py":
        return _patch_memory(text)
    if name == "file_arrival.py":
        return _patch_arrival(text)
    if name == "research_awake.py":
        return _patch_awake_step(_patch_awake(text))
    if name == "research_request.py":
        return _patch_request_reuse(text)
    raise SystemExit(f"{name} is not patched from a live anchor")


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    _checked("live_gaps.py", LIVE_GAPS)
    _checked("research_awake.py", RESEARCH_AWAKE)
    _activity_lf()
    awake_manifest = json.loads((REPO / "staging" / "research_awake" / "MANIFEST.json").read_text(encoding="utf-8"))
    for name, digest in (
        ("research_request.py", RESEARCH_REQUEST),
        ("daily_agenda.py", DAILY_AGENDA),
        ("dream_exec.py", DREAM_EXEC),
        ("research_awake.py", RESEARCH_AWAKE),
        ("activity_review.py", ACTIVITY_REVIEW),
    ):
        if awake_manifest["files"][name]["target_sha256"] != digest:
            raise SystemExit(f"awake target drifted for {name}")
    memory = _patch_memory(_live_memory())
    arrival = _patch_arrival(_live_arrival())
    awake = _patch_awake_step(_patch_awake((REPO / "staging" / "research_awake" / "research_awake.py").read_text(encoding="utf-8")))
    awake_apply = _load(
        REPO / "staging" / "research_awake" / "integrate" / "apply_research_awake.py",
        "apply_research_awake_request_for_read_ground",
    )
    request_live = awake_apply._patch_request((REPO / "research_request.py").read_text(encoding="utf-8"))
    if _sha(request_live.encode("utf-8")) != RESEARCH_REQUEST:
        raise SystemExit(f"research_request preimage drifted: {_sha(request_live.encode('utf-8'))}")
    request_text = _patch_request_reuse(request_live)
    ast.parse(memory)
    ast.parse(arrival)
    ast.parse(awake)
    ast.parse(request_text)
    patched = out / "patched"
    patched.mkdir(parents=True, exist_ok=True)
    blobs = {
        "memory_agent.py": memory.encode("utf-8"),
        "file_arrival.py": arrival.encode("utf-8"),
        "research_awake.py": awake.encode("utf-8"),
        "research_request.py": request_text.encode("utf-8"),
    }
    for name, blob in blobs.items():
        (patched / name).write_bytes(blob)
    (patched / "live_gaps.py").write_bytes((REPO / "staging" / "live_fixes" / "live_gaps.py").read_bytes())
    manifest = {
        "package": "read-ground",
        "applied": False,
        "switches_default": "off",
        "switches": ["ASTRA_REPLY_FRESH_READ_FIRST", "ASTRA_CLAIM_LOCUS_GROUND", "ASTRA_READ_SUFFICIENCY"],
        "files": {
            "memory_agent.py": {"preimage_sha256": MEMORY, "target_sha256": _sha(blobs["memory_agent.py"]), "patched": True},
            "file_arrival.py": {"preimage_sha256": FILE_ARRIVAL, "target_sha256": _sha(blobs["file_arrival.py"]), "patched": True},
            "research_awake.py": {"preimage_sha256": RESEARCH_AWAKE, "target_sha256": _sha(blobs["research_awake.py"]), "patched": True,
                                  "note": "Logger only. The research behaviour is unchanged."},
            "live_gaps.py": {"preimage_sha256": LIVE_GAPS, "patched": False, "note": "Post live-fixes. Checked, not written."},
            "file_tools.py": {"preimage_sha256": FILE_TOOLS, "patched": False, "note": "Checked, not written."},
            "research_request.py": {
                "preimage_sha256": RESEARCH_REQUEST,
                "target_sha256": _sha(blobs["research_request.py"]),
                "patched": True,
                "note": "Awake-research target. A second request for an open claim reuses that chain.",
            },
            "daily_agenda.py": {"preimage_sha256": DAILY_AGENDA, "patched": False, "note": "Awake-research target. Checked, not written."},
            "dream_exec.py": {"preimage_sha256": DREAM_EXEC, "patched": False, "note": "Awake-research target. Checked, not written."},
            "activity_review.py": {
                "preimage_sha256": ACTIVITY_REVIEW,
                "normalize_newlines": True,
                "patched": False,
                "note": "CRLF on disk. The installer compares the LF-normalized hash. Checked, not written.",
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
        raise SystemExit("usage: apply_read_ground.py OUT_DIR | apply_read_ground.py --patch LIVE_FILE [MANIFEST]")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
