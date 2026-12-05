"""Find-in-document, ask-coverage, two-column headings, and quote verification.

Each part is behind its own ASTRA_* switch (default off). Logging goes
through log.get_logger as [ASTRA_*] fired / passed / skipped.
"""
from __future__ import annotations

import os
import re
import unicodedata
from typing import Any, Iterable

FIND = "ASTRA_FIND_IN_DOCUMENT"
ASK_COVER = "ASTRA_READ_ASK_COVER"
HEADINGS = "ASTRA_READ_HEADING_COLUMNS"
QUOTE_VERIFY = "ASTRA_QUOTE_VERIFY"
NAME_VERIFY = "ASTRA_REPLY_NAME_VERIFY"
QUOTE_FIND_HITS = "ASTRA_QUOTE_FIND_HITS"
FRESH_PASSAGES = "ASTRA_REPLY_FRESH_PASSAGES"
NEIGHBOUR = "ASTRA_FIND_NEIGHBOUR"
SYMBOL_ALIAS = "ASTRA_FIND_SYMBOL_ALIAS"
RANK_ASK = "ASTRA_FIND_RANK_ASK"
CAPTIONS = "ASTRA_FIND_CAPTIONS"
HEADING_CARRY = "ASTRA_READ_HEADING_CARRY"
LOCUS_REQUIRED = "ASTRA_REPLY_LOCUS_REQUIRED"
TURN_QUESTION = "ASTRA_TURN_QUESTION"
EXPAND = "ASTRA_FIND_EXPAND"
EARNED_ABSENCE = "ASTRA_REPLY_EARNED_ABSENCE"

# Numbered section like 3.2 or 3.2. (trailing dot is common in these PDFs).
# Starts at a line, or after a wide column gap, so two-column pypdf/pdftotext
# lines are visible.
_HEADING = re.compile(
    r"(?:^|(?<=\n)|(?<=[ \t]{2}))"
    r"(\d+(?:\.\d+)+)\.?"
    r"[ \t]+"
    r"([A-Z][A-Za-z][^\n]{0,90})",
    re.M,
)
_ARXIV = re.compile(r"\b(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
_ABS = re.compile(r"https?://(?:www\.)?arxiv\.org/abs/(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
_PDF = re.compile(r"https?://(?:www\.)?arxiv\.org/pdf/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?", re.I)
# Quoted spans: straight, curly, or markdown *"..."*.
_QUOTED = re.compile(
    r'(?:\*\s*)?(?P<q>["“”])(?P<body>.+?)(?P=q)(?:\s*\*)?',
    re.S,
)
_STOP = {
    "about", "above", "after", "again", "being", "could", "document", "every",
    "exactly", "first", "from", "have", "paper", "please", "section", "should",
    "their", "there", "these", "those", "through", "where", "which", "while",
    "would", "pages", "page", "what", "when", "that", "this", "with", "into",
    "added", "does", "your", "tell", "read", "arxiv", "https", "http", "www",
    "org", "abs", "pdf", "the", "and", "for", "are", "was", "were", "its",
}
_LIGATURES = {
    "ﬁ": "fi",
    "ﬂ": "fl",
    "ﬀ": "ff",
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "ﬆ": "st",
    "–": "-",
    "—": "-",
    "−": "-",
    "ǫ": "ε",
    "ϵ": "ε",
    "𝜀": "ε",
    "ϵ": "ε",
    "∊": "ε",
}

# pypdf often emits Latin o-ogonek (U+01EB) for ε, and micro-sign for μ.
_SYMBOL_FOLD = {
    "ǫ": "ε",  # LATIN SMALL LETTER O WITH OGONEK
    "ǫ": "ε",
    "ϵ": "ε",
    "𝜀": "ε",
    "∊": "ε",
    "ϵ": "ε",
    "ɛ": "ε",
    "ε": "ε",
    "µ": "μ",
    "μ": "μ",
    "𝛽": "β",
    "β": "β",
    "𝜆": "λ",
    "λ": "λ",
    "𝜎": "σ",
    "σ": "σ",
    "𝛾": "γ",
    "γ": "γ",
    "𝜃": "θ",
    "θ": "θ",
    "𝛼": "α",
    "α": "α",
    "𝛿": "δ",
    "δ": "δ",
    "𝜋": "π",
    "π": "π",
}
_SYMBOL_NAMES = {
    "epsilon": "ε",
    "beta": "β",
    "lambda": "λ",
    "sigma": "σ",
    "gamma": "γ",
    "mu": "μ",
    "theta": "θ",
    "alpha": "α",
    "delta": "δ",
    "pi": "π",
}
_MARK_LETTERS = set(_SYMBOL_NAMES.values()) | {"ε"}

# Integer or dotted numbered headings. A colon after the number is an
# algorithm/list step, not a section title.
_HEADING_INT = re.compile(
    r"(?:^|(?<=\n)|(?<=[ \t]{2}))"
    r"(\d+(?:\.\d+)*)\.?"
    r"(?!:)"
    r"[ \t]+"
    r"([A-Z][A-Za-z][^\n]{0,90})",
    re.M,
)

_CAPTION = re.compile(
    r"(?im)^[ \t]*((?:Algorithm|Figure|Table|Fig\.?|Eq(?:uation)?\.?|Appendix)\s+\d+[A-Za-z]?)\s*[:.]?\s*.*$"
)
_FOOTNOTE = re.compile(r"(?m)^(?P<n>\d+)(?P<body>[A-Z][^\n]{10,})")

_TURN_ASK = ""


def on(name: str) -> bool:
    return os.environ.get(name, "0").strip() == "1"


def _logger():
    try:
        import log
        return log.get_logger("READ_FIND")
    except Exception:
        class _Quiet:
            def info(self, *args, **kwargs):
                return None
        return _Quiet()


def log_state(switch: str, state: str, reason: str = "") -> None:
    text = f"[{switch}] {state}: {reason}" if reason else f"[{switch}] {state}"
    _logger().info(text)


def set_turn_ask(text: str = "") -> None:
    """Remember this turn's question so a short tool query can still use its terms."""
    global _TURN_ASK
    if not str(text or "").strip():
        _TURN_ASK = ""
        return
    begin_turn_question(text, source="user")


def turn_ask() -> str:
    return _TURN_ASK


def begin_turn_question(text: str = "", *, source: str = "user") -> str:
    """Hold the original user text once for this turn. Tool or sub-questions do not replace it."""
    global _TURN_ASK
    raw = str(text or "")
    if not on(TURN_QUESTION):
        if source == "user":
            _TURN_ASK = raw
        log_state(TURN_QUESTION, "skipped", "switch off")
        return _TURN_ASK
    if source != "user":
        log_state(TURN_QUESTION, "skipped", "ignored a non-user question")
        return _TURN_ASK
    if not raw.strip():
        log_state(TURN_QUESTION, "skipped", "no user question on this turn")
        return _TURN_ASK
    if _TURN_ASK == raw:
        log_state(TURN_QUESTION, "passed", "this turn's user question is already held")
        return _TURN_ASK
    _TURN_ASK = raw
    log_state(TURN_QUESTION, "passed", "this turn's user question is held for ranking and the finalizer")
    return _TURN_ASK


def current_question(question: str = "") -> str:
    """The original user question when it is held, otherwise the value the caller passed."""
    ask = turn_ask()
    given = str(question or "")
    if on(TURN_QUESTION) and ask.strip():
        return ask
    if given.strip():
        return given
    return ask


def resolve_question(question: str = "", *, log: bool = True) -> str:
    """Prefer the original user question when a later stage saw a tool or empty prompt."""
    ask = turn_ask()
    given = str(question or "")
    got = current_question(question)
    if not log:
        return got
    if not on(TURN_QUESTION):
        return got
    if ask.strip() and given.strip() and given.strip() != ask.strip():
        log_state(TURN_QUESTION, "fired", "replaced a non-user question with this turn's user question")
        return got
    if ask.strip():
        return got
    if given.strip():
        log_state(TURN_QUESTION, "skipped", "no stored turn question")
        return got
    log_state(TURN_QUESTION, "skipped", "no user question")
    return got


def normalize_text(text: str) -> str:
    """Whitespace, PDF ligatures, and ε/ǫ folded for comparison."""
    raw = unicodedata.normalize("NFKC", str(text or ""))
    for src, dst in _LIGATURES.items():
        raw = raw.replace(src, dst)
    if on(SYMBOL_ALIAS):
        for src, dst in _SYMBOL_FOLD.items():
            raw = raw.replace(src, dst)
    if on(EXPAND) or on(SYMBOL_ALIAS):
        # PDF glue: "setG = 32" and "GroupNorm" become readable tokens.
        raw = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", raw)
    # Hyphenation at a line break: "to-\nkens" -> "tokens".
    raw = re.sub(r"-\s*\n\s*", "", raw)
    raw = re.sub(r"\s+", " ", raw)
    return raw.strip()


def heading_matches(text: str) -> list[tuple[re.Match[str], str]]:
    """Numbered headings, including mid-line two-column and wrapped titles."""
    found: list[tuple[re.Match[str], str]] = []
    pattern = _HEADING_INT if on(HEADING_CARRY) else _HEADING
    for match in pattern.finditer(text or ""):
        title = _title_of(match, text or "")
        if not title:
            continue
        # Drop table-like "73.2  70.4" (no real heading words).
        if not re.search(r"[A-Za-z]{3,}", title):
            continue
        found.append((match, title))
    return found


def _title_of(match: re.Match[str], full: str) -> str:
    title = match.group(2)
    # The other column often follows a wide gap on the same line.
    title = re.split(r"[ \t]{2,}", title, maxsplit=1)[0].strip()
    # Drop a mid-line body that starts without a wide gap, e.g. "Shortcuts We".
    title = re.split(
        r"\s+(?=(?:We|The|This|Let|A |An |To |In |For |If |Here |Our |It )\b)",
        title,
        maxsplit=1,
    )[0].strip()
    if title.endswith("-"):
        after = full[match.end():]
        nxt = after.lstrip("\n")
        first = nxt.split("\n", 1)[0].lstrip()
        cont = re.split(r"[ \t]{2,}", first, maxsplit=1)[0].strip()
        # A wrapped heading continuation is short and not a new numbered head.
        if cont and not re.match(r"\d+(?:\.\d+)+", cont):
            # Keep the compound hyphen: "Batch-" + "Normalized..." .
            title = title + cont
    return re.sub(r"\s+", " ", title).strip(" .")


def heading_sections(full: str, *, log: bool = False) -> list[tuple[int, str, str, str]]:
    """Same shape as read_quotes._sections: (start, number, heading, body)."""
    text = full or ""
    matches = heading_matches(text)
    if not matches:
        if log and on(HEADINGS) and (text or "").strip():
            log_state(HEADINGS, "fired", "no numbered headings in this text")
        elif log and not on(HEADINGS):
            log_state(HEADINGS, "skipped", "switch off")
        return []
    if log and on(HEADINGS):
        log_state(HEADINGS, "passed", f"{len(matches)} numbered heading(s)")
    elif log and not on(HEADINGS):
        log_state(HEADINGS, "skipped", "switch off")
    sections: list[tuple[int, str, str, str]] = []
    for index, (match, title) in enumerate(matches):
        end = matches[index + 1][0].start() if index + 1 < len(matches) else len(text)
        number = match.group(1)
        heading = f"{number} {title}".strip()
        sections.append((match.start(), number, heading, text[match.start():end]))
    return sections


def nearest_heading(text: str, offset: int = 0) -> str:
    sections = heading_sections(text)
    current = ""
    for start, _number, heading, _body in sections:
        if start <= offset:
            current = heading
        else:
            break
    if current:
        return current
    # Text before the first heading on this page belongs to the previous
    # page's last heading; do not jump forward to the next section.
    if on(HEADING_CARRY):
        return ""
    # If the passage is the whole page, use the last heading that started
    # before the midpoint, or the first heading on the page.
    return sections[0][2] if sections else ""


def ask_terms(question: str) -> dict[str, Any]:
    """Key terms of the question: section numbers plus distinctive words."""
    text = question or ""
    numbers = [
        token for token in re.findall(r"\b\d+(?:\.\d+)+\b", text)
        if not _ARXIV.fullmatch(token)
    ]
    percent = re.findall(r"\b\d+%\b", text)
    # Keep symbols written as a letter or as their word name.
    marks = []
    folded = text
    if on(SYMBOL_ALIAS):
        folded = normalize_text(text)
        for name, letter in _SYMBOL_NAMES.items():
            if re.search(rf"\b{name}\b", text, re.I) or letter in folded:
                if letter not in marks:
                    marks.append(letter)
        for letter in _MARK_LETTERS:
            if letter in folded and letter not in marks:
                marks.append(letter)
    else:
        if re.search(r"[εǫϵ𝜀]", text) or re.search(r"\bepsilon\b", text, re.I):
            marks.append("ε")
    words = [
        token.lower()
        for token in re.findall(r"[A-Za-z][A-Za-z0-9\-]{3,}", text)
        if token.lower() not in _STOP
    ]
    # Standalone letters in the question ("G", "y", "v") are key terms.
    for letter in re.findall(r"\b[A-Za-z]\b", text):
        low = letter.lower()
        if low not in words and low not in _STOP:
            words.append(low)
    # Plain integers and decimals in the question, once arxiv ids and URLs are removed.
    scrubbed = _ARXIV.sub(" ", text)
    scrubbed = re.sub(r"https?://\S+", " ", scrubbed)
    for token in re.findall(r"\b\d+(?:\.\d+)?\b", scrubbed):
        if token not in numbers and not _ARXIV.fullmatch(token):
            numbers.append(token)
    return {"numbers": numbers, "percent": percent, "marks": marks, "words": words}


def ask_covered(question: str, read: str, find_hits: Iterable[Any] | None = None) -> bool:
    """True when the question's key terms, or a find hit, appear in the read."""
    if find_hits:
        for hit in find_hits:
            if isinstance(hit, dict) and (hit.get("text") or hit.get("passage") or hit.get("hits")):
                return True
            if isinstance(hit, str) and hit.strip():
                return True
    terms = ask_terms(question)
    folded = normalize_text(read).lower()
    if not folded:
        return False
    # A named section / dotted number must actually appear in what was read.
    for number in terms["numbers"]:
        if number.lower() in folded:
            break
    else:
        if terms["numbers"]:
            return False
    for item in terms["percent"]:
        if item.lower() in folded:
            break
    else:
        if terms["percent"] and not terms["numbers"]:
            return False
    if terms["marks"]:
        if "ε" not in normalize_text(read) and "epsilon" not in folded:
            # If a section number already matched, still require the symbol
            # when the question asked about it.
            if terms["numbers"]:
                return False
    # Distinctive words: at least one (besides generic paper words) should appear
    # when no section number was given; with a section number, the number is enough
    # together with any mark check above.
    if not terms["numbers"] and not terms["percent"] and not terms["marks"]:
        hits = sum(1 for word in terms["words"] if word in folded)
        return hits >= 1
    if terms["numbers"]:
        return True
    if terms["percent"]:
        return True
    if terms["marks"] and ("ε" in normalize_text(read) or "epsilon" in folded):
        return True
    return False


def _pdf_url(doc: str) -> str:
    raw = str(doc or "").strip()
    found = _ABS.search(raw) or _PDF.search(raw) or _ARXIV.search(raw)
    if not found:
        return raw
    arxiv_id = found.group(1) if found.lastindex else found.group(0)
    return f"https://arxiv.org/pdf/{arxiv_id}.pdf"


def _arxiv_id(doc: str) -> str:
    found = _ABS.search(doc or "") or _PDF.search(doc or "") or _ARXIV.search(doc or "")
    return found.group(1) if found else ""


def _pages_from_path(path: str) -> dict[int, str]:
    from pypdf import PdfReader
    reader = PdfReader(path)
    pages: dict[int, str] = {}
    for index, page in enumerate(reader.pages, start=1):
        pages[index] = page.extract_text() or ""
    return pages


def _inbox_path(workspace: str, arxiv_id: str) -> str:
    if not workspace or not arxiv_id:
        return ""
    inbox = os.path.join(workspace, "inbox")
    if not os.path.isdir(inbox):
        return ""
    needle = arxiv_id.lower()
    hits: list[str] = []
    for root, _dirs, files in os.walk(inbox):
        for name in files:
            if needle in name.lower() and name.lower().endswith(".pdf"):
                hits.append(os.path.join(root, name))
    if not hits:
        return ""
    hits.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return hits[0]


def _resolve_pages(
    doc: str,
    *,
    pages: dict[int, str] | None = None,
    workspace: str = "",
    receipts: list[Any] | None = None,
    fetch: bool = True,
) -> tuple[dict[int, str], str]:
    if pages:
        return pages, "given"
    raw = str(doc or "").strip()
    if raw and os.path.isfile(raw):
        return _pages_from_path(raw), raw
    if workspace and raw:
        joined = raw if os.path.isabs(raw) else os.path.join(workspace, raw)
        if os.path.isfile(joined):
            return _pages_from_path(joined), joined
    arxiv_id = _arxiv_id(raw)
    saved = _inbox_path(workspace, arxiv_id) if arxiv_id else ""
    if saved:
        return _pages_from_path(saved), saved
    # A receipt may already have a saved path.
    for row in receipts or []:
        if not isinstance(row, dict):
            continue
        blob = str(row)
        if arxiv_id and arxiv_id not in blob.lower():
            continue
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        path = result.get("path") or (row.get("arguments") or {}).get("path")
        if isinstance(path, str):
            full = path if os.path.isabs(path) else os.path.join(workspace or "", path)
            if os.path.isfile(full):
                return _pages_from_path(full), full
    if fetch and (_ABS.search(raw) or _PDF.search(raw) or _ARXIV.search(raw)):
        try:
            import file_tools
            url = _pdf_url(raw)
            payload = file_tools.fetch_file(url, workspace=workspace)
            path = str(payload.get("path") or "")
            full = path if os.path.isabs(path) else os.path.join(workspace or "", path)
            if os.path.isfile(full):
                return _pages_from_path(full), full
        except Exception:
            return {}, ""
    return {}, ""


def _windows(text: str, size: int = 500, step: int = 240) -> list[tuple[int, str]]:
    raw = text or ""
    if len(raw) <= size:
        return [(0, raw)]
    out = []
    start = 0
    while start < len(raw):
        out.append((start, raw[start:start + size]))
        start += step
    return out


def _question_text(question: str = "") -> str:
    if on(TURN_QUESTION) or on(RANK_ASK) or on(EXPAND):
        return current_question(question)
    if question and str(question).strip():
        return str(question)
    return ""


def _merged_terms(query: str, question: str = "") -> dict[str, Any]:
    terms = ask_terms(query or "")
    extra = ""
    if on(EXPAND) or on(RANK_ASK) or on(TURN_QUESTION):
        extra = _question_text(question)
    if extra and extra.strip() and extra.strip() != (query or "").strip():
        more = ask_terms(extra)
        for key in ("numbers", "percent", "marks", "words"):
            for item in more[key]:
                if item not in terms[key]:
                    terms[key].append(item)
    return terms


def _score(query: str, text: str, question: str = "") -> int:
    terms = _merged_terms(query, question)
    folded = normalize_text(text).lower()
    folded_raw = normalize_text(text)
    score = 0
    for number in terms["numbers"]:
        if number.lower() in folded:
            score += 8
    for item in terms["percent"]:
        if item.lower() in folded:
            score += 6
    if re.search(r"\bpercent(?:age)?s?\b", (question or query or ""), re.I) and re.search(r"\b\d+%", text or ""):
        score += 6
    if terms["marks"]:
        hit = False
        for mark in terms["marks"]:
            if mark in folded_raw:
                hit = True
                break
            for name, letter in _SYMBOL_NAMES.items():
                if letter == mark and name in folded:
                    hit = True
                    break
        if hit:
            score += 10
    for word in terms["words"]:
        if word in folded:
            score += 2
        # Word aliases for symbols ("epsilon" vs ε already handled via marks).
        if on(SYMBOL_ALIAS) and word in _SYMBOL_NAMES:
            if _SYMBOL_NAMES[word] in folded_raw:
                score += 8
    # Direct phrase help.
    needle = normalize_text(query).lower()
    if len(needle) >= 8 and needle in folded:
        score += 10
    return score


def _caption_windows(text: str) -> list[tuple[int, str, str]]:
    """Algorithm / figure / table caption blocks, kept as whole units."""
    raw = text or ""
    found: list[tuple[int, str, str]] = []
    matches = list(_CAPTION.finditer(raw))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else min(len(raw), match.start() + 700)
        # Include a little of the preceding line so "In the algorithm, ε is..." stays with Algorithm 1.
        start = match.start()
        prev = raw.rfind("\n", 0, start)
        if prev != -1 and start - prev < 400:
            start = max(0, raw.rfind("\n", 0, max(0, prev - 1)) + 1) if prev > 80 else start
            # walk back one short paragraph
            earlier = raw.rfind("\n\n", 0, match.start())
            if earlier != -1 and match.start() - earlier <= 500:
                start = earlier + 2
        body = raw[start:end].strip()
        if body:
            found.append((start, match.group(1), body))
    return found


def _footnote_weight(text: str) -> int:
    """Footnotes are kept, but a window that is mostly a footnote is not preferred."""
    raw = text or ""
    if not on(CAPTIONS):
        return 0
    notes = list(_FOOTNOTE.finditer(raw))
    if not notes:
        return 0
    covered = sum(len(m.group(0)) for m in notes)
    if covered >= max(1, int(len(raw) * 0.6)):
        return -3
    return 0


def _carried_heading(pages: dict[int, str], page_no: int, offset: int, local: str) -> str:
    if local and local.strip():
        return local
    if not on(HEADING_CARRY):
        return local
    carried = ""
    for prev in sorted(n for n in pages if n < page_no):
        heading = nearest_heading(pages[prev], len(pages[prev]))
        if heading:
            carried = heading
    if not carried:
        return local
    return carried


def find_in_document(
    doc: str,
    query: str,
    *,
    pages: dict[int, str] | None = None,
    workspace: str = "",
    receipts: list[Any] | None = None,
    fetch: bool = True,
    limit: int = 5,
    question: str = "",
) -> dict[str, Any]:
    """Search every page and return the top passages with page and heading."""
    if not on(FIND) and pages is None:
        # Tests may call the function directly; the tool wrapper checks the switch.
        pass
    ask = _question_text(question)
    if on(SYMBOL_ALIAS):
        log_state(SYMBOL_ALIAS, "passed", "symbol and word aliases are folded for scoring")
    elif query or ask:
        log_state(SYMBOL_ALIAS, "skipped", "switch off")
    if on(RANK_ASK) and ask and ask.strip() != (query or "").strip():
        log_state(RANK_ASK, "passed", "scoring uses the tool query and the turn question")
    elif on(RANK_ASK):
        log_state(RANK_ASK, "skipped", "no turn question besides the tool query")
    if on(EXPAND) and ask and ask.strip() != (query or "").strip():
        log_state(EXPAND, "passed", "the tool query and the user-question terms are merged across every page")
    elif on(EXPAND) and (query or ask):
        log_state(EXPAND, "passed", "every page is in the candidate pool")
    elif on(EXPAND):
        log_state(EXPAND, "skipped", "no query or turn question")
    if on(HEADING_CARRY):
        log_state(HEADING_CARRY, "passed", "headings carry across pages and integer section titles are visible")
    else:
        log_state(HEADING_CARRY, "skipped", "switch off")
    loaded, source = _resolve_pages(
        doc, pages=pages, workspace=workspace, receipts=receipts, fetch=fetch,
    )
    if not loaded:
        log_state(FIND, "fired", "no pages could be searched")
        return {"doc": doc, "query": query, "hits": [], "fact": "No pages could be searched."}
    ranked: list[dict[str, Any]] = []
    for page_no, text in loaded.items():
        sections = heading_sections(text, log=False)
        if not sections:
            sections = [(0, "", "", text)]
        elif sections[0][0] > 0:
            sections = [(0, "", "", text[:sections[0][0]])] + list(sections)
        for start, _number, heading, body in sections:
            for offset, window in _windows(body):
                score = _score(query, window, ask)
                score += _footnote_weight(window)
                if score <= 0:
                    continue
                local = heading or nearest_heading(text, start + offset)
                ranked.append({
                    "page": page_no,
                    "heading": _carried_heading(loaded, page_no, start + offset, local),
                    "text": window.strip(),
                    "score": score,
                })
        if on(CAPTIONS):
            caps = _caption_windows(text)
            for start, label, body in caps:
                score = _score(query, body, ask) + 4
                if score <= 0:
                    continue
                local = nearest_heading(text, start)
                ranked.append({
                    "page": page_no,
                    "heading": _carried_heading(loaded, page_no, start, local) or label,
                    "text": body.strip(),
                    "score": score,
                    "caption": label,
                })
        # Also score the whole page so a heading-free page can still hit.
        page_score = _score(query, text, ask)
        if page_score > 0 and not any(h["page"] == page_no for h in ranked):
            ranked.append({
                "page": page_no,
                "heading": _carried_heading(loaded, page_no, 0, nearest_heading(text, 0)),
                "text": (text[:500]).strip(),
                "score": page_score,
            })
    if on(NEIGHBOUR):
        ranked.extend(_neighbour_passages(loaded, query, ask))
    elif query:
        log_state(NEIGHBOUR, "skipped", "switch off")
    cap_n = sum(1 for item in ranked if item.get("caption"))
    if on(CAPTIONS):
        if cap_n:
            log_state(CAPTIONS, "passed", f"{cap_n} caption passage(s) scored")
        else:
            log_state(CAPTIONS, "fired", "no caption passages scored")
    else:
        log_state(CAPTIONS, "skipped", "switch off")
    ranked.sort(key=lambda item: (-int(item["score"]), int(item["page"])))
    # Dedup near-identical windows.
    hits: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()

    def _take(item: dict[str, Any]) -> bool:
        key = (item["page"], normalize_text(item["text"])[:80])
        if key in seen:
            return False
        seen.add(key)
        hits.append({k: item[k] for k in ("page", "heading", "text")})
        return True

    # When the question names a symbol or "algorithm", keep a hit that actually
    # contains it, even if a later section heading scored higher.
    if on(NEIGHBOUR):
        reserved = _priority_hits(ranked, query, ask)
        for item in reserved:
            _take(item)
            if len(hits) >= limit:
                break
    if on(EXPAND):
        reserved = _question_priority(ranked, query, ask)
        for item in reserved:
            _take(item)
            if len(hits) >= limit:
                break
        if reserved:
            log_state(EXPAND, "passed", f"{len(reserved)} question-matching passage(s) reserved from the full page pool")
    for item in ranked:
        if len(hits) >= limit:
            break
        _take(item)
    state = "passed" if hits else "fired"
    reason = f"{len(hits)} passage(s) from {source or doc}"
    log_state(FIND, state, reason)
    return {"doc": doc, "query": query, "source": source, "hits": hits}


def _neighbour_passages(pages: dict[int, str], query: str, question: str = "") -> list[dict[str, Any]]:
    """Windows that straddle a page break, so a sentence just before the next section is visible."""
    extra: list[dict[str, Any]] = []
    numbers = sorted(pages)
    for prev, nxt in zip(numbers, numbers[1:]):
        tail = pages[prev][-500:]
        head = pages[nxt][:400]
        text = tail + "\n" + head
        score = _score(query, text, question)
        if score <= 0:
            continue
        heading = nearest_heading(pages[prev], max(0, len(pages[prev]) - 10)) or nearest_heading(pages[nxt], 0)
        heading = _carried_heading(pages, prev, max(0, len(pages[prev]) - 10), heading)
        extra.append({"page": prev, "heading": heading, "text": text.strip(), "score": score + 2})
    return extra


def _priority_hits(ranked: list[dict[str, Any]], query: str, question: str = "") -> list[dict[str, Any]]:
    terms = _merged_terms(query, question)
    want_marks = list(terms.get("marks") or [])
    want_alg = bool(re.search(r"\balgorithm\b", (question or query or ""), re.I))
    picked: list[dict[str, Any]] = []
    for item in ranked:
        folded = normalize_text(item.get("text") or "")
        low = folded.lower()
        hit = False
        for mark in want_marks:
            if mark in folded:
                hit = True
            for name, letter in _SYMBOL_NAMES.items():
                if letter == mark and name in low:
                    hit = True
        if hit:
            picked.append(item)
            break
    if want_alg:
        for item in ranked:
            if re.search(r"\balgorithm\b", item.get("text") or "", re.I):
                if item not in picked:
                    picked.append(item)
                break
    return picked


def _question_priority(ranked: list[dict[str, Any]], query: str, question: str = "") -> list[dict[str, Any]]:
    """Keep passages that match the question's distinctive terms, from any page, before the top cut."""
    scored: list[tuple[int, dict[str, Any]]] = []
    for item in ranked:
        overlap = _question_overlap(item.get("text") or "", query, question)
        if overlap >= 3:
            scored.append((overlap, item))
    scored.sort(key=lambda pair: -pair[0])
    picked: list[dict[str, Any]] = []
    seen: set[int] = set()
    for _overlap, item in scored:
        page = int(item.get("page") or 0)
        if page in seen and len(picked) >= 2:
            continue
        seen.add(page)
        picked.append(item)
        if len(picked) >= 3:
            break
    return picked


def _question_overlap(text: str, query: str, question: str = "") -> int:
    terms = _merged_terms(query, question)
    folded = normalize_text(text)
    low = folded.lower()
    score = 0
    for mark in terms.get("marks") or []:
        if mark in folded:
            score += 5
        for name, letter in _SYMBOL_NAMES.items():
            if letter == mark and name in low:
                score += 5
    for number in (terms.get("numbers") or []) + (terms.get("percent") or []):
        if number.lower() in low:
            score += 4
    for word in terms.get("words") or []:
        if not word:
            continue
        if len(word) == 1:
            if re.search(rf"(?<![A-Za-z]){re.escape(word)}(?![A-Za-z])", low):
                score += 2
        elif word in low:
            score += 1
    ask = (question or query or "").lower()
    if re.search(r"\bdefault\b", ask) and re.search(r"\bdefault\b", low) and re.search(r"[A-Za-z]\s*=\s*\d+", folded):
        score += 5
    return score


_META_ALREADY = re.compile(
    r"(no new fetch needed|already confirmed(?:\s+in\s+(?:this turn['’]s|my earlier)\s+logs)?"
    r"|matches the quote I read earlier|already fetched (?:this|the) paper)",
    re.I,
)


def meta_without_detail(draft: str, question: str, receipts: list[Any] | None = None) -> bool:
    """True when the draft only claims the answer is already confirmed, with no locus or detail."""
    if not on(FRESH_PASSAGES):
        log_state(FRESH_PASSAGES, "skipped", "switch off")
        return False
    if not _META_ALREADY.search(draft or ""):
        log_state(FRESH_PASSAGES, "passed", "the draft is not a bare already-confirmed claim")
        return False
    hits = find_hits_from_receipts(receipts)
    # Also count quote-first passages if the caller stashed them on receipts via text.
    if not hits:
        try:
            import read_quotes
            notes = read_quotes.notes(question, receipts or [])
            for doc in (notes or {}).get("documents") or []:
                hits.extend(doc.get("quotes") or [])
        except Exception:
            pass
    if not hits:
        log_state(FRESH_PASSAGES, "skipped", "no this-turn passages")
        return False
    has_locus = bool(re.search(r"\b(?:section|§)\s*\d+(?:\.\d+)*\b|\b\d+\.\d+\b", draft or "", re.I))
    hay = normalize_text("\n".join(str(h.get("text") or "") for h in hits)).lower()
    words = ask_terms(question)["words"]
    draft_fold = normalize_text(draft or "").lower()
    overlap = [w for w in words if w in draft_fold and w in hay]
    # A page mention alone is not a section locus; equation/term overlap is detail.
    has_detail = len(overlap) >= 2 or any(tok in draft_fold for tok in ("y =", "ε", "epsilon", "β1", "beta"))
    if has_locus and has_detail:
        log_state(FRESH_PASSAGES, "passed", "the draft uses this turn's passages with a locus and detail")
        return False
    log_state(FRESH_PASSAGES, "fired", "already-confirmed claim has no locus or detail while passages exist")
    return True



_ASK_LOCUS = re.compile(
    r"\b(?:section|sections|page|pages|figure|figures|fig\.?|table|tables|equation|equations|eq\.?|appendix)\b",
    re.I,
)
_DRAFT_LOCUS = re.compile(
    r"\b(?:section|§)\s*\d+(?:\.\d+)*\b|\b\d+\.\d+\b|\b(?:page|pages|p\.)\s*\d+\b|"
    r"\b(?:figure|fig\.?|table|eq(?:uation)?\.?)\s*\d+\b|§\s*\d+",
    re.I,
)


def notes_loci(receipts: list[Any] | None, question: str = "") -> list[dict[str, Any]]:
    """Loci attached to this turn's supporting passages."""
    found: list[dict[str, Any]] = []
    try:
        import read_quotes
        notes = read_quotes.notes(question, receipts or [])
    except Exception:
        notes = None
    for doc in (notes or {}).get("documents") or []:
        for quote in doc.get("quotes") or []:
            section = str(quote.get("section") or "")
            heading = str(quote.get("heading") or "")
            page = quote.get("page")
            text = str(quote.get("text") or "")
            if section or (heading and re.match(r"\d+", heading)) or isinstance(page, int):
                found.append({"section": section or None, "heading": heading or None, "page": page, "text": text})
            elif _DRAFT_LOCUS.search(heading + " " + text):
                found.append({"section": section or None, "heading": heading or None, "page": page, "text": text})
    if not found:
        for hit in find_hits_from_receipts(receipts):
            heading = str(hit.get("heading") or "")
            section = ""
            match = re.match(r"(\d+(?:\.\d+)*)", heading)
            if match:
                section = match.group(1)
            if section or heading or hit.get("page"):
                found.append({"section": section or None, "heading": heading or None, "page": hit.get("page"), "text": hit.get("text")})
    return found


def locus_missing(draft: str, question: str, receipts: list[Any] | None = None) -> bool:
    """True when the question asked for a locus, notes have one, and the draft names none."""
    question = resolve_question(question)
    if not on(LOCUS_REQUIRED):
        log_state(LOCUS_REQUIRED, "skipped", "switch off")
        return False
    if not _ASK_LOCUS.search(question or ""):
        log_state(LOCUS_REQUIRED, "skipped", "the question does not ask for a locus")
        return False
    loci = notes_loci(receipts, question)
    if not loci:
        log_state(LOCUS_REQUIRED, "skipped", "this turn's notes have no locus")
        return False
    if _DRAFT_LOCUS.search(draft or ""):
        log_state(LOCUS_REQUIRED, "passed", "the draft names a locus from the notes")
        return False
    log_state(LOCUS_REQUIRED, "fired", "the question asked for a locus that is in the notes, but the draft names none")
    return True


def find_hits_from_receipts(receipts: list[Any] | None) -> list[dict[str, Any]]:

    hits: list[dict[str, Any]] = []
    for row in receipts or []:
        if not isinstance(row, dict) or row.get("success") is not True:
            continue
        arguments = row.get("arguments") if isinstance(row.get("arguments"), dict) else {}
        call = row.get("call") if isinstance(row.get("call"), dict) else {}
        name = arguments.get("action") or call.get("name") or ""
        if name != "find_in_document":
            continue
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        for hit in result.get("hits") or []:
            if isinstance(hit, dict):
                hits.append(hit)
    return hits


def uncovered_document(receipts: list[Any], question: str, *, read_text: str = "") -> str:
    """The turn's paper, when the read does not yet cover the question."""
    hits = find_hits_from_receipts(receipts)
    read = read_text
    if not read:
        try:
            import file_arrival
            read = file_arrival._turn_read_text(receipts)
            # Find passages count as read text for coverage.
            extra = "\n".join(str(h.get("text") or "") for h in hits)
            if extra:
                read = read + "\n" + extra
        except Exception:
            read = ""
    if ask_covered(question, read, hits):
        log_state(ASK_COVER, "passed", "question terms or a find hit are in the read")
        return ""
    doc = _document_in_turn(receipts, question)
    if doc:
        log_state(ASK_COVER, "fired", "question is not covered by the read text")
        return doc
    log_state(ASK_COVER, "skipped", "no document in the turn")
    return ""


def _document_in_turn(receipts: list[Any], question: str = "") -> str:
    found = _ABS.search(question or "") or _ARXIV.search(question or "")
    if found:
        return _pdf_url(found.group(0))
    for row in receipts or []:
        if not isinstance(row, dict):
            continue
        blob = ""
        try:
            import file_arrival
            blob = file_arrival._flat(row)[:20000]
        except Exception:
            blob = str(row)[:20000]
        hit = _ABS.search(blob) or _PDF.search(blob) or _ARXIV.search(blob)
        if hit:
            return _pdf_url(hit.group(0))
        arguments = row.get("arguments") if isinstance(row.get("arguments"), dict) else {}
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        path = result.get("path") or arguments.get("path") or arguments.get("url")
        if isinstance(path, str) and path.strip():
            return path.strip()
    return ""


def quoted_spans(text: str) -> list[re.Match[str]]:
    return list(_QUOTED.finditer(text or ""))


def _receipt_words(receipts: list[Any] | None) -> str:
    """ASTRA_REPLY_TOOL_WORDS: the plain strings this turn's tool calls returned (result fields and errors)."""
    out = []
    for r in receipts or []:
        if not isinstance(r, dict):
            continue
        if isinstance(r.get("error"), str):
            out.append(r["error"])
        res = r.get("result")
        if isinstance(res, dict):
            out.extend(v for v in res.values() if isinstance(v, str))
    return "\n".join(out)


_EXAMPLE_LEAD = re.compile(
    r"(?:\be\.\s?g\.?|\bi\.\s?e\.?|\bfor (?:example|instance)|\bsuch as|\bsomething like|\bwords like|\bphrases? like"
    r"|\b(?:would|could|might|should|to|I'd|I would|I['’]ll|I will|I can|let me) (?:say|hear|be told|read)|\blike)\s*[,:]?\s*[(\[]?\s*$",
    re.I,
)


# ASTRA_QUOTE_OWN_EXAMPLE, wider (16 Nov 2026, Jasper 16:06): her own template or instruction after a colon lead-in
# ("confirm with:", "reply with:", "say:", "type:", "try:"), not a report verb ("says:", "said:", "wrote:").
_COLON_LEAD = re.compile(
    r"\b(?:confirm|reply|respond|answer|say|type|write|send|ask|try|use|phrase(?: it)?|word(?: it)?|put(?: it)?|tell (?:me|him|her|them|us|it)"
    r"|template|format|pattern|prompt|wording)(?:\s+(?:it|this|that|back|something|me|him|her|them|us))?"
    r"(?:\s+(?:with|as|like|using|by saying))?\s*:\s*[(\[]?\s*$",
    re.I,
)
# A lead that attributes the words to a source is a claim, even with an instruction verb ("the page says to reply with:").
_CLAIM_LEAD = re.compile(
    r"\b(?:paper|document|doc|file|article|page|tool|source|study|report|book|text|email|message|site|website|post|note|"
    r"result|output|log|it|he|she|they|author|writer|jasper|wren)\s+(?:says?|said|tells?|told|reads?|read|states?|stated|"
    r"writes?|wrote|asks?|asked|instructs?|instructed|suggests?|suggested|recommends?|recommended)\b",
    re.I,
)


def own_example(text: str, start: int) -> bool:
    """ASTRA_QUOTE_OWN_EXAMPLE: a quote led by an example or hypothetical marker is Astra's own illustration of what
    something could look like, not a claim that a document or tool said it, so the quote checker leaves it alone.
    Also her own templates after a colon lead-in ("confirm with:", "reply with:", "say:"), unless the lead attributes
    the words to a source."""
    if os.environ.get("ASTRA_QUOTE_OWN_EXAMPLE", "0").strip() != "1":
        return False
    lead = (text or "")[max(0, start - 40):start]
    if _EXAMPLE_LEAD.search(lead):
        return True
    if _COLON_LEAD.search(lead):
        wide = (text or "")[max(0, start - 90):start]
        sent = re.split(r"[.!?\n]\s", wide)[-1]
        return not _CLAIM_LEAD.search(sent)
    return False

def verify_reply(text: str, receipts: list[Any] | None, *, read_text: str = "") -> str:
    """Remove or unquote spans that are not in this turn's read text."""
    if not on(QUOTE_VERIFY):
        log_state(QUOTE_VERIFY, "skipped", "switch off")
        return text
    if not (text or "").strip():
        log_state(QUOTE_VERIFY, "skipped", "empty reply")
        return text
    haystack = read_text
    if not haystack:
        try:
            import file_arrival
            haystack = file_arrival._turn_read_text(receipts or [])
        except Exception:
            haystack = ""
        extra = "\n".join(str(h.get("text") or "") for h in find_hits_from_receipts(receipts))
        if extra:
            haystack = haystack + "\n" + extra
    if os.environ.get("ASTRA_REPLY_TOOL_WORDS", "0").strip() == "1":
        # ASTRA_REPLY_TOOL_WORDS: words a tool returned this turn may be quoted back exactly
        haystack = (haystack or "") + "\n" + _receipt_words(receipts)
    folded = normalize_text(haystack)
    if not folded:
        # Nothing was read, so any quotation of a paper is unverified.
        folded = ""
    kept = text
    removed = 0
    unquoted = 0
    # Walk from the end so offsets stay valid.
    for match in reversed(quoted_spans(text)):
        body = match.group("body")
        if not body.strip():
            continue
        if normalize_text(body) and normalize_text(body) in folded:
            continue
        if own_example(text, match.start()):
            # ASTRA_QUOTE_OWN_EXAMPLE: her own illustration (e.g. / for example / something like), not a claim about a source
            continue
        words = re.findall(r"\S+", body)
        # A substantial quotation of a document is dropped. A short marked
        # phrase is unquoted so incidental punctuation is not invented evidence.
        if len(body) >= 40 or len(words) >= 6:
            kept = kept[:match.start()] + kept[match.end():]
            removed += 1
        else:
            kept = kept[:match.start()] + body + kept[match.end():]
            unquoted += 1
    kept = re.sub(r"[ \t]+\n", "\n", kept)
    kept = re.sub(r"\n{3,}", "\n\n", kept).strip()
    if removed or unquoted:
        log_state(
            QUOTE_VERIFY,
            "fired",
            f"removed {removed} unverified quote(s), unquoted {unquoted}",
        )
    else:
        log_state(QUOTE_VERIFY, "passed", "every quoted span is in the read text")
    return kept


_DOC_FRAME = re.compile(
    r"\b(?:the|this|that)\s+(?:paper|document|article|essay|docx|file|text|work)\b"
    r"|\b(?:paper|document|article)\s+(?:clarifies|says|states|discusses|mentions|"
    r"argues|describes|notes|explains|claims|shows|identifies|proposes|concludes|"
    r"distinguishes)\b",
    re.I,
)
_OWN_FRAME = re.compile(
    r"\b(?:in my (?:own )?(?:view|opinion|words)|as I see it|I think|I believe|"
    r"I would add|I['’]d add)\b",
    re.I,
)
_PROPER_NAME = re.compile(
    r"\b([A-Z][A-Za-z]+(?:[-'][A-Za-z]+)*)(?:\s+[A-Z][A-Za-z]+(?:[-'][A-Za-z]+)*)*"
)
_GENERIC_TAIL = {"like", "based", "style", "type", "related", "shaped"}
# Leftover label from an earlier path; never inserted now, and stripped if a draft still has it.
_OLD_MARK = re.compile(
    r"\s*\(my own addition, not a name used in the document\)",
    re.I,
)
_INITIAL_PREFIX = re.compile(
    r"^[\s>*•\-–—*(\[]*(?:\d{1,3}[.)])?\s*(?:\*\*|__|\*)?$",
)
_COMMON = {
    "a", "an", "the", "this", "that", "these", "those", "there", "then", "than",
    "if", "in", "on", "at", "to", "for", "from", "with", "without", "and", "but",
    "or", "so", "as", "of", "by", "its", "it", "my", "your", "our", "their", "his",
    "her", "i", "i've", "i'll", "i'm", "i'd", "we", "we'll", "please", "section",
    "page", "pages", "chapter", "figure", "table", "equation", "theorem", "lemma",
    "proposition", "abstract", "introduction", "conclusion", "references",
    "appendix", "version", "available", "accessed", "also", "after", "before",
    "when", "while", "where", "what", "which", "who", "why", "how", "just",
    "only", "even", "still", "here", "some", "such", "both", "each", "every",
    "other", "another", "more", "most", "many", "few", "all", "no", "not", "yes",
    "do", "does", "did", "done", "has", "have", "had", "is", "are", "was", "were",
    "be", "been", "being", "can", "could", "should", "would", "may", "might",
    "must", "will", "shall", "let", "like", "unlike", "including", "about",
    "into", "over", "under", "between", "among", "through", "during", "part",
    "parts", "first", "second", "third", "finally", "later", "early", "new",
    "old", "large", "small", "modern", "further", "next", "last", "same",
    "different", "document", "paper", "file", "contents", "reply", "discord",
    "english", "french", "latin", "since", "because", "although", "however",
    "therefore", "thus", "instead", "rather", "whether", "within",
    "note", "notes", "noted", "key", "removed", "added", "clarified", "kept",
    "changed", "change", "changes", "revised", "deleted", "inserted", "updated",
    "replaced", "named", "mentioned", "see", "compare", "versus", "warning",
    "important", "summary", "result", "results", "output", "input", "response",
    "question", "answer", "comment", "comments", "remark", "remarks", "aside",
    "added", "adding", "clarification", "clarifies", "removed", "removing",
}


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", str(text or "").strip())
    return [part for part in parts if part.strip()]


def _attributed_sentences(text: str) -> list[str]:
    """Sentences that report what the document says, not opinions already framed as hers."""
    out: list[str] = []
    follow = False
    for sentence in _sentences(text):
        if _OWN_FRAME.search(sentence):
            follow = False
            continue
        if _DOC_FRAME.search(sentence) or follow:
            out.append(sentence)
            follow = True
            continue
        follow = False
    return out


def _name_forms(span: str) -> list[str]:
    forms = [span]
    if "-" in span:
        head, tail = span.split("-", 1)
        if tail.lower() in _GENERIC_TAIL and head and head[0].isupper():
            forms.append(head)
    return forms


def _is_initial_capital(sentence: str, start: int) -> bool:
    prefix = sentence[:start]
    return bool(_INITIAL_PREFIX.fullmatch(prefix))


def _is_common_token(token: str) -> bool:
    return token.lower().strip("*_~`") in _COMMON


def _candidate_names(sentence: str) -> list[str]:
    found: list[str] = []
    for match in _PROPER_NAME.finditer(sentence or ""):
        span = re.sub(r"\s+", " ", match.group(0)).strip()
        parts = [bit for bit in span.split(" ") if bit and not _is_common_token(bit)]
        if not parts:
            continue
        if (
            len(parts) == 1
            and _is_initial_capital(sentence, match.start())
            and _is_common_token(match.group(1))
        ):
            continue
        cleaned = " ".join(parts)
        if not any(len(re.sub(r"[^A-Za-z]", "", bit)) >= 3 and not _is_common_token(bit) for bit in parts):
            continue
        if cleaned not in found:
            found.append(cleaned)
    return found


def _name_in_read(name: str, folded: str) -> bool:
    for form in _name_forms(name):
        token = normalize_text(form)
        if token and re.search(rf"\b{re.escape(token)}\b", folded):
            return True
    return False


def _sentence_denies_name(sentence: str, name: str) -> bool:
    """True when this sentence says the document does not mention or name that word."""
    for form in _name_forms(name):
        esc = re.escape(form)
        patterns = (
            rf"(?:does\s+not|doesn['’]t|did\s+not|never)\s+(?:explicitly\s+)?"
            rf"(?:name|mention|reference|discuss|include|contain|say|use|cite|refer(?:s)?\s+to)\b.{{0,80}}{esc}",
            rf"{esc}.{{0,80}}(?:does\s+not|doesn['’]t|did\s+not|never)\s+(?:explicitly\s+)?"
            rf"(?:name|mention|reference|discuss|include|contain|say|use|cite|appear)",
            rf"no(?:t)?\s+(?:explicit\s+)?(?:mention|reference|citation|discussion)\s+of\s+.{{0,40}}{esc}",
            rf"{esc}.{{0,80}}(?:is|does)\s+not\s+(?:in|appear|mentioned|named|used|found|present)",
            rf"{esc}.{{0,40}}does\s+not\s+appear",
            rf"(?:no|not|never)\s+(?:explicit\s+)?mention(?:ed)?\s+(?:of\s+)?{esc}",
        )
        for pattern in patterns:
            if re.search(pattern, sentence or "", re.I | re.S):
                return True
    return False


def missing_attributed_names(text: str, read_text: str) -> list[str]:
    """Proper names attributed to the document but not in this turn's read. Denials are skipped."""
    folded = normalize_text(read_text)
    missing: list[str] = []
    if not folded:
        return missing
    for sentence in _attributed_sentences(text):
        for name in _candidate_names(sentence):
            if _sentence_denies_name(sentence, name):
                continue
            if _name_in_read(name, folded):
                continue
            if name not in missing:
                missing.append(name)
    return missing


def _strip_old_marks(text: str) -> str:
    cleaned = _OLD_MARK.sub("", text or "")
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r" {2,}", " ", cleaned)
    return cleaned.strip()


def _drop_unsupported_sentences(text: str, read_text: str) -> tuple[str, list[str]]:
    """Drop sentences that still attribute an unsupported name, when other sentences remain."""
    missing = missing_attributed_names(text, read_text)
    if not missing:
        return text, []
    kept: list[str] = []
    hit: list[str] = []
    for part in _sentences(text):
        present = [
            name for name in missing
            if any(form in part for form in _name_forms(name))
            and not _sentence_denies_name(part, name)
        ]
        if present:
            hit.extend(present)
            continue
        kept.append(part)
    if not kept or not hit:
        return text, []
    seen: list[str] = []
    for name in hit:
        if name not in seen:
            seen.append(name)
    return " ".join(kept).strip(), seen


def verify_names(
    text: str,
    receipts: list[Any] | None,
    *,
    read_text: str = "",
    reword: Any = None,
) -> str:
    """One revision from the passages, or drop the leftover sentence. Never inserts marker text."""
    if not on(NAME_VERIFY):
        log_state(NAME_VERIFY, "skipped", "switch off")
        return text
    if not (text or "").strip():
        log_state(NAME_VERIFY, "skipped", "empty reply")
        return text
    text = _strip_old_marks(text)
    haystack = read_text
    if not haystack:
        try:
            import file_arrival
            haystack = file_arrival._turn_read_text(receipts or [])
        except Exception:
            haystack = ""
        extra = "\n".join(str(h.get("text") or "") for h in find_hits_from_receipts(receipts))
        if extra:
            haystack = haystack + "\n" + extra
    if not normalize_text(haystack):
        log_state(NAME_VERIFY, "skipped", "no this-turn read text")
        return text
    missing = missing_attributed_names(text, haystack)
    if not missing:
        log_state(NAME_VERIFY, "passed", "every attributed name is in this turn's read text, or only appears in a denial")
        return text
    for name in missing:
        log_state(
            NAME_VERIFY,
            "fired",
            f"{name} is attributed to the document but is not in this turn's read text",
        )
    revised = text
    if callable(reword):
        try:
            attempt = reword(text, list(missing), haystack)
        except Exception:
            attempt = ""
        if str(attempt or "").strip():
            revised = _strip_old_marks(str(attempt))
    leftover = missing_attributed_names(revised, haystack)
    if not leftover:
        log_state(NAME_VERIFY, "passed", "a revision removed or grounded the unsupported name(s)")
        return revised
    dropped, names = _drop_unsupported_sentences(revised, haystack)
    if names and dropped != revised:
        log_state(
            NAME_VERIFY,
            "fired",
            "dropped the sentence that still attributed " + ", ".join(names),
        )
        return dropped
    log_state(
        NAME_VERIFY,
        "fired",
        "left the reply unchanged and inserted no marker; still attributed "
        + ", ".join(leftover),
    )
    return revised


def tool_schema() -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": "find_in_document",
            "description": (
                "Search every page of a fetched or saved document and return the "
                "top passages with their page and nearest numbered heading. "
                "doc may be an inbox path, an arXiv id, or an /abs or /pdf URL; "
                "the PDF behind an /abs link is fetched if it is not already saved."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "doc": {"type": "string"},
                    "query": {"type": "string"},
                },
                "required": ["doc", "query"],
                "additionalProperties": False,
            },
        },
    }


REPEAT_HINT = (
    "This exact lookup was already attempted this turn. Use its existing result, "
    "find_in_document on the paper, a new page offset, a different source, or finish. "
    "Do not repeat it."
)


_ABSENCE_CLAIM = re.compile(
    r"(?:"
    r"does\s+not\s+(?:explicitly\s+)?(?:state|mention|give|specify|provide|include|contain|say)|"
    r"doesn['’]t\s+(?:explicitly\s+)?(?:state|mention|give|specify|provide|include|contain|say)|"
    r"did\s+not\s+(?:state|mention|give|specify|provide)|"
    r"n(?:o|ot)\s+(?:explicit\s+)?(?:mention|statement|value|figure)|"
    r"not\s+(?:explicitly\s+)?(?:stated|mentioned|given|specified|provided)|"
    r"no\s+(?:explicit\s+)?(?:mention|statement|value)|"
    r"standard\s+implementations?"
    r")",
    re.I,
)


def absence_claimed(draft: str) -> bool:
    return bool(_ABSENCE_CLAIM.search(draft or ""))


def scan_document(question: str, receipts: list[Any] | None = None, *, pages: dict[int, str] | None = None) -> list[dict[str, Any]]:
    """Exhaustive scan of the whole document text for the question's key terms and symbols."""
    question = _question_text(question)
    loaded = pages or {}
    source = ""
    if not loaded:
        doc = _document_in_turn(receipts or [], question)
        if doc:
            loaded, source = _resolve_pages(doc, receipts=receipts, fetch=True)
    hits: list[dict[str, Any]] = []
    if not loaded:
        return hits
    terms = ask_terms(question)
    if not any(terms[k] for k in ("marks", "numbers", "percent", "words")):
        return hits
    for page_no, text in loaded.items():
        for offset, window in _windows(text, size=500, step=240):
            overlap = _question_overlap(window, question, question)
            if overlap < 3 and not any(m in normalize_text(window) for m in (terms.get("marks") or [])):
                continue
            if overlap <= 0:
                continue
            hits.append({
                "page": page_no,
                "heading": nearest_heading(text, offset) or _carried_heading(loaded, page_no, offset, ""),
                "text": window.strip(),
                "score": overlap,
            })
    hits.sort(key=lambda item: (-int(item["score"]), int(item["page"])))
    unique: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    for item in hits:
        key = (item["page"], normalize_text(item["text"])[:80])
        if key in seen:
            continue
        seen.add(key)
        unique.append({k: item[k] for k in ("page", "heading", "text")})
        if len(unique) >= 5:
            break
    return unique


def absence_records(question: str, receipts: list[Any] | None = None, *, pages: dict[int, str] | None = None) -> list[dict[str, Any]]:
    """Synthetic find receipts for passages that contradict an absence claim."""
    hits = scan_document(question, receipts, pages=pages)
    if not hits:
        return []
    doc = _document_in_turn(receipts or [], question) or ""
    return [{
        "arguments": {"action": "find_in_document", "doc": doc, "query": question},
        "tool_arguments": {"doc": doc, "query": question},
        "call": {"name": "find_in_document"},
        "result": {"doc": doc, "query": question, "hits": hits, "source": "earned_absence"},
        "success": True,
    }]


def earned_absence(draft: str, question: str, receipts: list[Any] | None = None, *, pages: dict[int, str] | None = None) -> bool:
    """True when an absence or 'standard implementations' claim is contradicted by the document."""
    question = resolve_question(question)
    if not on(EARNED_ABSENCE):
        log_state(EARNED_ABSENCE, "skipped", "switch off")
        return False
    if not absence_claimed(draft or ""):
        log_state(EARNED_ABSENCE, "passed", "the draft does not claim the document omits the ask")
        return False
    hits = scan_document(question, receipts, pages=pages)
    if hits:
        log_state(EARNED_ABSENCE, "fired", f"an absence claim is contradicted by {len(hits)} passage(s); revise from them")
        return True
    log_state(EARNED_ABSENCE, "passed", "absence claim allowed; no matching terms in the document")
    return False
