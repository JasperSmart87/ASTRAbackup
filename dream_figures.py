"""Figures from published work, for the experiment she runs while dreaming.

The seed scripts can fetch papers and sheets, but their defaults are an
entropy query and a heart-disease file. A dream cycle used to leave those
defaults alone, so her own experiment never saw numbers about what she
currently cares about. This reads the interest she wrote down, asks arXiv
once, and leaves the numbers where an EXPERIMENT can read them.

The RESEARCH verb stays a request Jasper opens. A dream tries the interests
she wrote down, newest first, until an abstract contains a measurement.
The sheet is cached. A dead network does not invent a number.
"""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
import time

from log import get_logger

log = get_logger("DREAM-FIGURES")

_STOP = frozenset({
    "the", "and", "that", "this", "with", "what", "when", "where", "which",
    "who", "why", "how", "can", "could", "does", "are", "was", "were", "will",
    "would", "should", "there", "here", "only", "about", "into", "for", "from",
    "not", "but", "you", "your", "our", "their", "his", "her", "its", "have",
    "has", "had", "been", "being", "them", "they", "she", "him", "just",
    "than", "then", "also", "some", "more", "most", "very", "into", "over",
    "under", "between", "while", "during", "after", "before", "because",
})
_YEAR = re.compile(r"(?:19|20)\d{2}\Z")
# A percent stays attached. arXiv often writes 13\% . A bare year is dropped later.
_NUMBER = re.compile(
    r"\b\d+\.\d+\s*\\?%|\b\d+\s*\\?%|\b\d+\.\d+\b|\b\d{1,3}(?:,\d{3})+\b|\b\d+\b"
)
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9-]{2,}")

_DEFAULT_TTL_S = 6 * 3600


def query_from_title(title: str) -> str:
    """Content words of a title. A reflection is not a search query."""
    words = []
    for word in _WORD.findall(str(title or "")):
        if word.lower() in _STOP:
            continue
        words.append(word)
        if len(words) == 6:
            break
    return " ".join(words)


def _rank_key(item: dict):
    try:
        relevance = float(item.get("recent_relevance") or 0)
    except (TypeError, ValueError):
        relevance = 0.0
    try:
        updated = float(item.get("updated_at") or 0)
    except (TypeError, ValueError):
        updated = 0.0
    return (relevance, updated)


def ranked_subjects(interests=None, preoccupations=None) -> list:
    """Every subject this dream may fetch, preferred first.

    An interest she marked active wins. Tentative interests are next, and
    only when none are active. What she keeps returning to is used only when
    she has not written an interest down.
    """
    live = []
    for item in interests or []:
        if not isinstance(item, dict):
            continue
        if item.get("state") not in ("active", "tentative"):
            continue
        label = str(item.get("title") or "").strip()
        if not query_from_title(label):
            continue
        live.append(item)
    active = [item for item in live if item.get("state") == "active"]
    pool = active or live
    subjects = []
    for pick in sorted(pool, key=_rank_key, reverse=True):
        label = str(pick.get("title") or "").strip()
        subjects.append({
            "kind": "interest",
            "label": label,
            "query": query_from_title(label),
        })
    if subjects:
        return subjects
    for row in preoccupations or []:
        if not isinstance(row, dict):
            continue
        phrasings = [str(p).strip() for p in (row.get("phrasings") or []) if str(p).strip()]
        label = min(phrasings, key=len) if phrasings else str(row.get("subject") or "").strip()
        query = query_from_title(label)
        if query:
            subjects.append({"kind": "preoccupation", "label": label, "query": query})
    return subjects


def choose_subject(interests=None, preoccupations=None) -> dict:
    """The first subject in ranked_subjects. Kept for callers that want one."""
    found = ranked_subjects(interests, preoccupations)
    return found[0] if found else {}


def numbers_in(text: str, limit: int = 6) -> list:
    """Numbers copied out of an abstract. A four-digit year is not one of them."""
    found = []
    for token in _NUMBER.findall(str(text or "")):
        cleaned = token.replace("\\", "").replace(" ", "")
        if _YEAR.match(cleaned):
            continue
        if cleaned in found:
            continue
        found.append(cleaned)
        if len(found) >= limit:
            break
    return found


def _seed_dir() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "astra_tools", "seed_experiments")


def ensure_research_tools(workspace: str) -> None:
    """Copy a missing seed into the paper. Leave a file she already has."""
    seed = _seed_dir()
    if not workspace or not os.path.isdir(seed):
        return
    paper = os.path.join(workspace, "paper")
    experiments = os.path.join(paper, "experiments")
    os.makedirs(experiments, exist_ok=True)
    for name in os.listdir(seed):
        src = os.path.join(seed, name)
        if not os.path.isfile(src):
            continue
        if name.endswith(".py"):
            dest = os.path.join(experiments, name)
        elif name.endswith(".md"):
            dest = os.path.join(paper, name)
        else:
            continue
        if os.path.exists(dest):
            continue
        shutil.copy2(src, dest)


def _record_paths(workspace: str) -> tuple:
    folder = os.path.join(workspace, "paper", "figures")
    return (os.path.join(folder, "interest_figures.json"),
            os.path.join(folder, "interest_figures.csv"))


def _read_record(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_record(json_path: str, csv_path: str, record: dict) -> None:
    os.makedirs(os.path.dirname(json_path), exist_ok=True)
    tmp = json_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, json_path)
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["subject", "query", "title", "year", "url", "numbers"])
        for paper in record.get("papers") or []:
            writer.writerow([
                record.get("subject") or "",
                record.get("query") or "",
                paper.get("title") or "",
                paper.get("year") or "",
                paper.get("url") or "",
                " ".join(paper.get("numbers") or []),
            ])


def _rows_from_papers(papers) -> list:
    rows = []
    for paper in papers or []:
        if not isinstance(paper, dict):
            continue
        title = " ".join(str(paper.get("title") or "").split())
        if not title:
            continue
        rows.append({
            "title": title[:180],
            "year": paper.get("year") or "",
            "url": str(paper.get("url") or "")[:240],
            "numbers": numbers_in(paper.get("abstract") or ""),
        })
    return rows[:5]


def _arxiv_fetch(query: str):
    """arXiv search that keeps enough of the abstract to reach a result.

    literature._arxiv cuts every abstract at a few hundred characters, and the
    measurement is often the sentence after that cut.
    """
    import urllib.parse
    import urllib.request
    import xml.etree.ElementTree as ET

    from literature import (TIMEOUT_S, UA, _source_gap, arxiv_blocked_for,
                            arxiv_note_failure, arxiv_note_success)

    words = re.findall(r"[A-Za-z0-9-]{3,}", query)[:6]
    if not words:
        return []
    if arxiv_blocked_for() > 0:
        return None
    _source_gap("arxiv", 3.0)
    url = ("https://export.arxiv.org/api/query?search_query="
           + urllib.parse.quote(" AND ".join(f"all:{word}" for word in words))
           + "&start=0&max_results=5&sortBy=relevance")
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            payload = resp.read().decode("utf-8", "replace")
        arxiv_note_success()
    except Exception as exc:  # noqa: BLE001
        arxiv_note_failure(exc)
        log.info(f"interest fetch failed: {type(exc).__name__}")
        return None
    ns = {"a": "http://www.w3.org/2005/Atom"}
    try:
        entries = ET.fromstring(payload).findall("a:entry", ns)
    except ET.ParseError:
        return None
    papers = []
    for entry in entries[:5]:
        title = " ".join((entry.findtext("a:title", "", ns) or "").split()).rstrip(".")
        year_text = (entry.findtext("a:published", "", ns) or "")[:4]
        if not title or not year_text.isdigit():
            continue
        papers.append({
            "title": title,
            "year": int(year_text),
            "url": (entry.findtext("a:id", "", ns) or "").strip(),
            "abstract": " ".join(
                (entry.findtext("a:summary", "", ns) or "").split())[:4000],
        })
    return papers


def _has_numbers(papers) -> bool:
    return any((paper or {}).get("numbers") for paper in papers or [])


def _query_attempts(query: str) -> list:
    """The full title first, then a shorter one, until an abstract has a number.

    Six words joined with AND returns a paper whose abstract has no
    measurement. Dropping words from the end is still her interest.
    """
    words = [w for w in str(query or "").split() if w]
    attempts = []
    for count in (len(words), 4, 3, 2):
        if count < 2 or count > len(words):
            continue
        short = " ".join(words[:count])
        if short not in attempts:
            attempts.append(short)
    return attempts or ([words[0]] if words else [])


def _ttl(ttl_s) -> float:
    if ttl_s is not None:
        return float(ttl_s)
    try:
        return float(os.environ.get("ASTRA_DREAM_FIGURES_TTL_S", "") or _DEFAULT_TTL_S)
    except (TypeError, ValueError):
        return float(_DEFAULT_TTL_S)


def refresh(workspace: str, subject: dict, *, now=None, fetch=None, ttl_s=None) -> dict:
    """Fetch once per subject until the cache is older than the ttl.

    A failed fetch keeps the last saved sheet. It does not replace those
    numbers with an empty file.
    """
    json_path, csv_path = _record_paths(workspace)
    previous = _read_record(json_path)
    query = str((subject or {}).get("query") or "").strip()
    if not query:
        return previous
    now = time.time() if now is None else float(now)
    same = str(previous.get("query") or "") == query and previous.get("status") == "ok"
    try:
        age = now - float(previous.get("fetched_at") or 0)
    except (TypeError, ValueError):
        age = _ttl(ttl_s) + 1
    if same and age < _ttl(ttl_s) and _has_numbers(previous.get("papers")):
        os.environ["ARXIV_QUERY"] = " AND ".join(
            f"all:{word}" for word in str(previous.get("searched") or query).split())
        return previous
    fetch = fetch or _arxiv_fetch
    rows = []
    searched = query
    offline = False
    for attempt in _query_attempts(query):
        try:
            papers = fetch(attempt)
        except Exception as exc:  # noqa: BLE001
            log.info(f"interest fetch failed: {type(exc).__name__}")
            papers = None
        if papers is None:
            offline = True
            break
        rows = _rows_from_papers(papers)
        searched = attempt
        if _has_numbers(rows):
            break
    os.environ["ARXIV_QUERY"] = " AND ".join(f"all:{word}" for word in searched.split())
    if offline:
        if previous and _has_numbers(previous.get("papers")):
            previous = dict(previous)
            previous["refresh"] = "offline"
            return previous
        return {
            "subject": subject.get("label") or query,
            "kind": subject.get("kind") or "",
            "query": query,
            "searched": searched,
            "fetched_at": now,
            "source": "arxiv",
            "status": "offline",
            "papers": [],
            "refresh": "offline",
        }
    found = _has_numbers(rows)
    record = {
        "subject": subject.get("label") or query,
        "kind": subject.get("kind") or "",
        "query": query,
        "searched": searched,
        "fetched_at": now,
        "source": "arxiv",
        "status": "ok" if found else "no-figures",
        "papers": rows,
        "refresh": "fetched",
    }
    if found:
        _write_record(json_path, csv_path, record)
    elif previous and _has_numbers(previous.get("papers")):
        previous = dict(previous)
        previous["refresh"] = "empty"
        return previous
    return record


def format_for_prompt(record: dict) -> str:
    """What this dream may hand an experiment. Published numbers stay labelled."""
    if not record:
        return (
            "REAL FIGURES: no interest is written down, so this dream did not "
            "fetch outside numbers. Do not invent them."
        )
    subject = str(record.get("subject") or record.get("query") or "this interest")
    kind = record.get("kind") or "interest"
    whose = ("an interest I wrote down" if kind == "interest"
             else "what I keep returning to")
    refresh_state = record.get("refresh") or ""
    papers = [p for p in (record.get("papers") or []) if isinstance(p, dict)]
    if record.get("status") == "offline" or (refresh_state == "offline" and not papers):
        return (
            f"REAL FIGURES for {whose}, \"{subject}\": the literature fetch did "
            "not answer this dream. Do not invent the numbers. "
            "paper/figures/interest_figures.json is unchanged."
        )
    if not papers or not _has_numbers(papers):
        return (
            f"REAL FIGURES for {whose}, \"{subject}\": the fetch returned no "
            "measurement. Do not fill the gap with a made-up number."
        )
    lines = [
        f"REAL FIGURES for {whose}, \"{subject}\". "
        "Fetched during this dream from arXiv abstracts. These are numbers "
        "other people published, not a result of my experiment. "
        "An EXPERIMENT can read paper/figures/interest_figures.json "
        "(or interest_figures.csv) and print one comparison of my own.",
    ]
    if refresh_state == "offline":
        lines.append(
            "This dream could not refresh them. The lines below are the last "
            "saved sheet. Do not treat the failure as a new measurement.")
    for paper in papers[:5]:
        nums = " ".join(paper.get("numbers") or []) or "(no number in the abstract)"
        year = paper.get("year") or ""
        year_bit = f" ({year})" if year else ""
        lines.append(f"  - {paper.get('title')}{year_bit}: {nums}")
    return "\n".join(lines)


def _load_interests():
    try:
        import interests
        return interests.listing()
    except Exception as exc:  # noqa: BLE001
        log.debug(f"interests unreadable: {type(exc).__name__}")
        return []


def _load_preoccupations():
    try:
        import preoccupations
        return preoccupations.active()
    except Exception as exc:  # noqa: BLE001
        log.debug(f"preoccupations unreadable: {type(exc).__name__}")
        return []


def _miss_fresh(record: dict, query: str, now: float, ttl_s) -> bool:
    """A title whose abstracts had no measurement is not fetched again inside the ttl."""
    for miss in (record or {}).get("misses") or []:
        if not isinstance(miss, dict) or str(miss.get("query") or "") != query:
            continue
        try:
            age = now - float(miss.get("fetched_at") or 0)
        except (TypeError, ValueError):
            continue
        if age < _ttl(ttl_s):
            return True
    return False


def _note_miss(misses: list, query: str, now: float) -> list:
    kept = [m for m in misses if str((m or {}).get("query") or "") != query]
    kept.append({"query": query, "fetched_at": now})
    return kept


def prepare(workspace: str, *, now=None, fetch=None, interests=None,
            preoccupations=None, ttl_s=None) -> str:
    """Make the tools and the figures available before the dream prompt is built.

    Her newest interest is first. If that title's abstracts have no measurement,
    the next interest she wrote down is fetched. Four subjects is the cap for
    one dream, so a barren title cannot walk the whole list in one cycle.
    """
    if not workspace:
        return ""
    try:
        ensure_research_tools(workspace)
    except Exception as exc:  # noqa: BLE001
        log.debug(f"research tools not copied: {type(exc).__name__}: {exc}")
    if interests is None:
        interests = _load_interests()
    if preoccupations is None:
        preoccupations = _load_preoccupations()
    subjects = ranked_subjects(interests, preoccupations)
    if not subjects:
        return format_for_prompt({})
    now = time.time() if now is None else float(now)
    json_path, csv_path = _record_paths(workspace)
    previous = _read_record(json_path)
    misses = [m for m in (previous.get("misses") or []) if isinstance(m, dict)]
    last = None
    tried = 0
    for subject in subjects:
        query = str(subject.get("query") or "")
        if _miss_fresh(previous, query, now, ttl_s):
            continue
        if tried >= 4:
            break
        tried += 1
        try:
            record = refresh(workspace, subject, now=now, fetch=fetch, ttl_s=ttl_s)
        except Exception as exc:  # noqa: BLE001
            log.info(f"interest figures skipped: {type(exc).__name__}")
            return ""
        last = record or {}
        if last.get("status") == "offline" or last.get("refresh") == "offline":
            return format_for_prompt(last)
        if _has_numbers(last.get("papers")) and str(last.get("query") or "") == query:
            if misses and (last.get("misses") or []) != misses:
                last = dict(last)
                last["misses"] = misses
                _write_record(json_path, csv_path, last)
            return format_for_prompt(last)
        misses = _note_miss(misses, query, now)
        previous = dict(previous)
        previous["misses"] = misses
    if misses and previous and _has_numbers(previous.get("papers")):
        if (previous.get("misses") or []) != misses:
            saved = dict(previous)
            saved["misses"] = misses
            _write_record(json_path, csv_path, saved)
            return format_for_prompt(saved)
        return format_for_prompt(previous)
    if last and misses and last.get("status") != "offline":
        last = dict(last)
        last["misses"] = misses
        if not _has_numbers(last.get("papers")):
            _write_record(json_path, csv_path, last)
        return format_for_prompt(last)
    return format_for_prompt(last or {})
