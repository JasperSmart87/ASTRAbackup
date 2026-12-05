"""One-time ingest of past conversations.jsonl and diary pages into spectrum values.

Idempotent. Writes only spectrum state (spectrum_state.json / spectrum.jsonl)
in the directory given by --spectrum-dir or ASTRA_SPECTRUM_DIR. Never writes
the conversation or diary files.

Default is dry-run: still writes to the given spectrum directory, so point
that at a copy or a temp folder. Use --apply with a spectrum directory you
are willing to update (typically the live spectrum dir after a later
approved restart — not this staging pass).

Value decay uses each example's original timestamp as `at`. Additions are
applied oldest-first so later scores decay from those times. seed_archived_values
runs first (also idempotent).

Examples from conversations are tagged source=social; diary pages are
source=private. Tests, planning labels, and explicit opt-outs are skipped.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import spectrum as sp


def _parse_at(value: Any, fallback: Optional[float] = None) -> Optional[float]:
    if value is None or value == "":
        return fallback
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _date_to_at(date_str: str) -> Optional[float]:
    import time as _time
    try:
        return _time.mktime(_time.strptime(str(date_str)[:10], "%Y-%m-%d"))
    except Exception:
        return None


def example_id(origin: str, at: Optional[float], text: str, extra: str = "") -> str:
    raw = "%s|%s|%s|%s" % (origin, at if at is not None else "", sp._norm_text(text), extra)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


def _skip_reason(text: str, how: str = "", meta: Optional[Dict[str, Any]] = None) -> Optional[str]:
    if sp.has_explicit_opt_out(text, meta):
        return "opt_out"
    if sp.is_testing_text(text) or sp.is_planning_text(text) or sp.carries_testing_label(text, how=how):
        return "test_or_planning"
    try:
        import her_choice
        if her_choice.is_check(text):
            return "test_or_planning"
    except Exception:
        if (text or "").lstrip().lower().startswith("wren check:"):
            return "test_or_planning"
    return None



def _is_value_candidate(sentence: str) -> bool:
    """Same length/question gate as spectrum.value_prefilter; any phrasing."""
    return sp.value_prefilter(sentence)


def _classify_candidate(sentence: str) -> tuple:
    """Return ('keep', sentence), ('candidate_drop', sentence), or ('ignore', sentence)."""
    if not _is_value_candidate(sentence):
        return "ignore", sentence
    if sp.is_value_line(sentence):
        return "keep", sentence
    return "candidate_drop", sentence


def _sample_lines(lines, n: int = 5, seed: int = 17):
    unique = []
    seen = set()
    for line in lines:
        key = sp._norm_text(line)
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(line)
    if len(unique) <= n:
        return unique
    import random
    rng = random.Random(seed)
    return rng.sample(unique, n)


def collect_conversation_examples(path: Path) -> Dict[str, Any]:
    rows = _read_jsonl(path)
    found: List[Dict[str, Any]] = []
    dropped: List[str] = []
    skipped = {"opt_out": 0, "test_or_planning": 0, "not_astra": 0}
    astra_rows = 0
    for i, row in enumerate(rows):
        sender = str(row.get("sender") or row.get("role") or "").strip().lower()
        if sender in ("assistant", "astra"):
            sender = "astra"
        if sender != "astra":
            skipped["not_astra"] += 1
            continue
        astra_rows += 1
        text = str(row.get("text") or "")
        how = str(row.get("how") or row.get("how_known") or "")
        why = _skip_reason(text, how, row)
        # A testing/planning label skips the whole turn. An opt-out mark on one
        # sentence does not drop the other sentences in the same turn.
        if why == "test_or_planning":
            skipped[why] = skipped.get(why, 0) + 1
            continue
        at = _parse_at(row.get("at"))
        private = sp.is_private_thought({"how": how, "kind": row.get("kind") or "", "source": row.get("source") or ""})
        source = sp.SOURCE_PRIVATE if private else sp.SOURCE_SOCIAL
        for sentence in sp.split_sentences(text):
            why_s = _skip_reason(sentence, how, row)
            if why_s:
                skipped[why_s] = skipped.get(why_s, 0) + 1
                continue
            kind_c, _ = _classify_candidate(sentence)
            if kind_c == "candidate_drop":
                dropped.append(sentence)
                continue
            if kind_c != "keep":
                continue
            found.append({
                "text": sentence,
                "at": at,
                "source": source,
                "kind": "conversations",
                "example_id": example_id("conversations", at, sentence, str(i)),
                "speaker": str(row.get("speaker") or "conversation"),
                "place": str(row.get("place") or ""),
                "day": str(row.get("day") or ""),
                "conversation": str(row.get("place") or row.get("conversation") or ""),
            })
    return {
        "path": str(path),
        "rows_read": len(rows),
        "astra_rows": astra_rows,
        "examples": found,
        "dropped": dropped,
        "skipped": skipped,
    }


def collect_diary_examples(path: Path) -> Dict[str, Any]:
    rows = _read_jsonl(path)
    found: List[Dict[str, Any]] = []
    dropped: List[str] = []
    skipped = {"opt_out": 0, "test_or_planning": 0}
    for i, row in enumerate(rows):
        text = str(row.get("text") or "")
        how = "diary"
        why = _skip_reason(text, how, row)
        if why == "test_or_planning":
            skipped[why] = skipped.get(why, 0) + 1
            continue
        at = _parse_at(row.get("at"), _date_to_at(str(row.get("date") or "")))
        for sentence in sp.split_sentences(text):
            why_s = _skip_reason(sentence, how, row)
            if why_s:
                skipped[why_s] = skipped.get(why_s, 0) + 1
                continue
            kind_c, _ = _classify_candidate(sentence)
            if kind_c == "candidate_drop":
                dropped.append(sentence)
                continue
            if kind_c != "keep":
                continue
            found.append({
                "text": sentence,
                "at": at,
                "source": sp.SOURCE_PRIVATE,
                "kind": "diary",
                "example_id": example_id("diary", at, sentence, str(i)),
                "speaker": "diary",
                "day": str(row.get("date") or ""),
            })
    return {
        "path": str(path),
        "pages_read": len(rows),
        "examples": found,
        "dropped": dropped,
        "skipped": skipped,
    }



def archived_example_times(path: Path) -> Dict[str, float]:
    """Map a normalised archived principle to its original timestamp (read-only)."""
    out: Dict[str, float] = {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return out
    archived = data.get("archived") if isinstance(data, dict) else None
    if not isinstance(archived, dict):
        return out
    for rec in archived.values():
        if not isinstance(rec, dict):
            continue
        label = str(rec.get("label") or rec.get("key") or "")
        # labels may be wrapped in markdown emphasis
        label = label.replace("*", "").strip()
        at = _parse_at(rec.get("last_reinforced") or rec.get("born"))
        if not label or at is None:
            continue
        out[sp._norm_text(label)] = at
        # also index by key
        key = str(rec.get("key") or "")
        if key:
            out[sp._norm_text(key)] = at
    return out


def run_backfill(
    store: sp.SpectrumStore,
    *,
    conversations_path: Optional[Path] = None,
    diary_path: Optional[Path] = None,
    now: Optional[float] = None,
    seed_archived: bool = True,
    values_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Ingest examples into `store`. Caller chooses a copy or a spectrum-only dir."""
    t = float(store.now_fn() if now is None else now)
    convo = {"rows_read": 0, "astra_rows": 0, "examples": [], "skipped": {}, "path": ""}
    diary = {"pages_read": 0, "examples": [], "skipped": {}, "path": ""}
    if conversations_path:
        convo = collect_conversation_examples(Path(conversations_path))
    if diary_path:
        diary = collect_diary_examples(Path(diary_path))
    seed_added = seed_archived_already = 0
    seed_times: Dict[str, float] = {}
    if values_path:
        seed_times = archived_example_times(Path(values_path))
    if seed_archived:
        seed_added = sp.seed_archived_values(store, at=t, times=seed_times or None)
        seed_archived_already = len(sp.ARCHIVED_VALUES) - seed_added
    items = list(convo["examples"]) + list(diary["examples"])
    items.sort(key=lambda r: (float(r["at"]) if r.get("at") is not None else 0.0, r["example_id"]))
    added = 0
    already = 0
    by_source = {sp.SOURCE_SOCIAL: 0, sp.SOURCE_PRIVATE: 0}
    for item in items:
        key = store.add_value(
            item["text"],
            speaker=str(item.get("speaker") or item["source"]),
            at=item.get("at"),
            source=item["source"],
            example_id=item["example_id"],
            kind=item.get("kind") or "",
            conversation=str(item.get("conversation") or ""),
            place=str(item.get("place") or ""),
            day=str(item.get("day") or ""),
        )
        if key:
            added += 1
            by_source[item["source"]] = by_source.get(item["source"], 0) + 1
        else:
            already += 1
    top7 = store.top_values(7, now=t)
    kept_lines = [item["text"] for item in items]
    dropped_lines = list(convo.get("dropped") or []) + list(diary.get("dropped") or [])
    filter_report = {
        "candidates": len(kept_lines) + len(dropped_lines),
        "kept": len(kept_lines),
        "dropped": len(dropped_lines),
        "sample_kept": _sample_lines(kept_lines, 5, seed=17),
        "sample_dropped": _sample_lines(dropped_lines, 5, seed=17),
    }
    return {
        "now": t,
        "conversations": {
            "path": convo.get("path"),
            "rows_read": convo.get("rows_read", 0),
            "astra_rows": convo.get("astra_rows", 0),
            "principles_found": len(convo.get("examples") or []),
            "skipped": convo.get("skipped") or {},
        },
        "diary": {
            "path": diary.get("path"),
            "pages_read": diary.get("pages_read", 0),
            "principles_found": len(diary.get("examples") or []),
            "skipped": diary.get("skipped") or {},
        },
        "seed_archived_added": seed_added,
        "seed_archived_already": seed_archived_already,
        "examples_found": len(items),
        "examples_added": added,
        "examples_already": already,
        "filter": filter_report,
        "examples_added_by_source": by_source,
        "value_clusters": store.value_cluster_count(),
        "top_seven": [
            {"label": lab, "percent": pct, "strength": round(strength, 4)}
            for lab, pct, strength in top7
        ],
    }


def _default_live_paths() -> Dict[str, Path]:
    # Live tree, used only when the caller passes --read-live. This module
    # never writes those files.
    root = Path(os.environ.get("ASTRA_ROOT") or r"C:\Astra\ASTRA-main")
    return {
        "conversations": root / "conversations.jsonl",
        "diary": root / "diary.jsonl",
    }


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest past chats and diary into spectrum values.")
    parser.add_argument("--conversations", default="", help="Path to conversations.jsonl (a copy is preferred).")
    parser.add_argument("--diary", default="", help="Path to diary.jsonl (a copy is preferred).")
    parser.add_argument("--spectrum-dir", default="", help="Directory for spectrum_state.json / spectrum.jsonl.")
    parser.add_argument("--read-live", action="store_true",
                        help="Read the live conversations.jsonl and diary.jsonl (read-only).")
    parser.add_argument("--dry-run", action="store_true", default=True,
                        help="Default. Still writes only to --spectrum-dir; use a temp or copy.")
    parser.add_argument("--apply", action="store_true",
                        help="Write to --spectrum-dir for real (still never writes the logs).")
    parser.add_argument("--no-seed-archived", action="store_true")
    parser.add_argument("--values", default="", help="Optional values.json (read-only) so archived seeds use their original timestamps.")
    parser.add_argument("--now", type=float, default=None, help="Score timestamp (unix seconds). Default: now.")
    parser.add_argument("--output", default="", help="Write the JSON report here (avoids embedder logs on stdout).")
    args = parser.parse_args(list(argv) if argv is not None else None)

    conv = Path(args.conversations) if args.conversations else None
    diary = Path(args.diary) if args.diary else None
    values = Path(args.values) if args.values else None
    if args.read_live:
        live = _default_live_paths()
        conv = conv or live["conversations"]
        diary = diary or live["diary"]
        values = values or (live["conversations"].parent / "values.json")
    if values is None and conv is not None:
        guess = Path(conv).parent / "values.json"
        if guess.is_file():
            values = guess
    if conv is None or diary is None:
        parser.error("provide --conversations and --diary, or --read-live")
    if not conv.is_file():
        parser.error("conversations file not found: %s" % conv)
    if not diary.is_file():
        parser.error("diary file not found: %s" % diary)

    spectrum_dir = (args.spectrum_dir or os.environ.get("ASTRA_SPECTRUM_DIR") or "").strip()
    if not spectrum_dir:
        parser.error("provide --spectrum-dir (a temp or copy directory; never omit this on a dry run)")
    spectrum_dir_p = Path(spectrum_dir)
    spectrum_dir_p.mkdir(parents=True, exist_ok=True)
    os.environ["ASTRA_SPECTRUM_DIR"] = str(spectrum_dir_p)
    os.environ.setdefault("ASTRA_SPECTRUM", "1")

    store = sp.SpectrumStore(directory=spectrum_dir_p)
    report = run_backfill(
        store,
        conversations_path=conv,
        diary_path=diary,
        now=args.now,
        seed_archived=not args.no_seed_archived,
        values_path=values,
    )
    report["dry_run"] = not args.apply
    report["spectrum_dir"] = str(spectrum_dir_p)
    report["mode"] = "apply" if args.apply else "dry-run"
    encoded = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(encoded, encoding="utf-8")
    sys.stdout.write(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
