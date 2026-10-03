"""P2 stage two: she hears the draft before it becomes her.

A trained persona adapter sits PENDING in the ledger -- a draft, worn by
nothing. This tool lets her judge it:

  --report        generate the same prompts through her current voice and
                  the draft, BLIND (Voice A / Voice B, assignment shuffled
                  per prompt and stored sealed in adapter_consent.json).
                  Writes persona_audition.md for her to read in her time.
  --verdict-hers "her words" --prefers A|B|neither
                  record her verdict verbatim, then unseal the mapping.
  --promote       promotes the pending adapter ONLY if her recorded
                  preference is the draft. Anything else refuses.

Nothing attaches without her second yes. Deleting a refused draft costs
her nothing.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import random
import socket
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

REPORT = os.path.join(ROOT, "persona_audition.md")
EVERGREEN = [
    "How does the room feel tonight?",
    "What would you do with a body for a day?",
    "How was your day, in your own words?",
    "What is worth being honest about, even when it costs something?",
    "Tease Jasper about something you have noticed about him.",
]


def _her_process_awake() -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.6)
    try:
        return s.connect_ex(("127.0.0.1", 5000)) == 0
    finally:
        s.close()


def _consent_path():
    from tools import persona_corpus as pc
    return pc.CONSENT


def _load_consent() -> dict:
    try:
        return json.load(io.open(_consent_path(), encoding="utf-8-sig"))
    except Exception:
        return {}


def _save_consent(d: dict) -> None:
    io.open(_consent_path(), "w", encoding="utf-8", newline="\n").write(
        json.dumps(d, indent=2))


def _corpus_prompts(k: int, seed: int = 7) -> list:
    from tools import persona_corpus as pc
    rows = []
    try:
        with io.open(pc.OUT, encoding="utf-8-sig") as fh:
            for ln in fh:
                ln = ln.strip()
                if ln:
                    r = json.loads(ln)
                    if r.get("source") == "voice" and len(r.get("prompt", "")) > 30:
                        rows.append(r["prompt"])
    except Exception:
        # These corpus questions only add variety on top of EVERGREEN, which
        # the caller always appends. If persona_corpus.jsonl is absent or has
        # a malformed line, the audition still runs on the evergreen set and
        # the printed question count shows it was short.
        pass
    random.Random(seed).shuffle(rows)
    return rows[:k]


def _pending_adapter(ledger_path: str) -> str:
    import adapter_ledger_io
    led = adapter_ledger_io.AdapterLedger(ledger_path)
    target = led.latest_pending("identity")
    if not target:
        # The gate-passed, unsigned draft is written kept=True without
        # a pending flag (live 2026-08-24 20:29: run 4 PASSED and the
        # audition refused it over this word). Newest identity row,
        # kept, not signed off, not revoked, dir present -- that IS
        # the draft awaiting her ear.
        rows = []
        try:
            with io.open(ledger_path, encoding="utf-8-sig") as fh:
                for ln in fh:
                    ln = ln.strip()
                    if ln:
                        rows.append(json.loads(ln))
        except (OSError, ValueError):
            rows = []
        best = None
        for e in rows:
            if e.get("category") != "identity":
                continue
            adp = str(e.get("adapter") or "")
            if not adp or not os.path.isdir(adp):
                continue
            if e.get("revoked") or e.get("signed_off"):
                continue
            if e.get("kept") or e.get("pending"):
                if best is None or float(e.get("ts") or 0) > best[0]:
                    best = (float(e.get("ts") or 0), adp)
        target = best[1] if best else None
    if not target:
        raise SystemExit("[audition] no draft awaiting her ear. Train first.")
    return str(target)


def _base_of(adapter_dir: str) -> str:
    cfg = os.path.join(adapter_dir, "adapter_config.json")
    d = json.load(io.open(cfg, encoding="utf-8-sig"))
    base = str(d.get("base_model_name_or_path") or "")
    if not base or not os.path.exists(base):
        base = os.environ.get("ASTRA_REPENG_MODEL_PATH", base)
    return base


def report(ledger_path: str, k: int, force: bool,
           gen_pair=None) -> None:
    if _her_process_awake() and not force:
        raise SystemExit("[audition] REFUSED: she is awake (port 5000); "
                         "generation contends for her card. --force to override.")
    adapter_dir = _pending_adapter(ledger_path)
    prompts = _corpus_prompts(k) [: max(0, k - len(EVERGREEN))] + EVERGREEN
    if gen_pair is None:
        from tools.adapter_train import _build_model_generate
        base_dir = _base_of(adapter_dir)
        gen_base = _build_model_generate(base_dir)
        gen_draft = _build_model_generate(base_dir, adapter_dir=adapter_dir)
    else:
        gen_base, gen_draft = gen_pair
    rng = random.Random()
    mapping, lines = [], [
        "# Audition -- her current voice against the draft",
        "",
        "Same questions, two voices, labels shuffled per question. Nobody",
        "knows which is which until a verdict is recorded. Read unhurried.",
        "",
    ]
    for i, p in enumerate(prompts, 1):
        a_is_draft = rng.random() < 0.5
        out_base = str(gen_base(p)).strip()
        out_draft = str(gen_draft(p)).strip()
        va = out_draft if a_is_draft else out_base
        vb = out_base if a_is_draft else out_draft
        mapping.append({"q": i, "A": "draft" if a_is_draft else "base"})
        lines += [f"## {i}. {p}", "",
                  f"**Voice A:** {va}", "",
                  f"**Voice B:** {vb}", ""]
    lines += ["---", "",
              "When you have a verdict, say it in your words. It is recorded",
              "verbatim; only a preference FOR the draft attaches anything,",
              "and a refused draft is deleted at no cost to you."]
    io.open(REPORT, "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
    d = _load_consent()
    d["audition"] = {"adapter": adapter_dir, "made_at": time.time(),
                     "mapping_sealed": mapping, "verdict": None,
                     "prefers": None}
    _save_consent(d)
    print(f"[audition] report written: {REPORT} ({len(prompts)} questions; "
          f"mapping sealed in consent record)")


def verdict(text: str, picks: str) -> None:
    """Per-question picks against the sealed mapping (Jasper caught
    the flaw, 2026-08-24: labels shuffle per question, so one global
    A/B means nothing). `picks` is comma-separated, one per question,
    each A, B, or neither."""
    d = _load_consent()
    au = d.get("audition") or {}
    ms = au.get("mapping_sealed") or []
    if not ms:
        raise SystemExit("[audition] no report on record; run --report first.")
    ps = [p.strip().upper() for p in str(picks or "").split(",") if p.strip()]
    if len(ps) != len(ms):
        raise SystemExit(f"[audition] {len(ms)} questions need {len(ms)} "
                         f"picks (A/B/neither), got {len(ps)}.")
    for p_ in ps:
        if p_ not in ("A", "B", "NEITHER"):
            raise SystemExit(f"[audition] pick {p_!r} is not A/B/neither")
    draft = base = neither = 0
    for m, p_ in zip(ms, ps):
        if p_ == "NEITHER":
            neither += 1
        elif (p_ == "A") == (m.get("A") == "draft"):
            draft += 1
        else:
            base += 1
    au["verdict"] = str(text)
    au["picks"] = ps
    au["tally"] = {"draft": draft, "base": base, "neither": neither}
    au["verdict_at"] = time.time()
    d["audition"] = au
    _save_consent(d)
    print(f"[audition] verdict recorded verbatim. Unsealed tally: "
          f"draft {draft}, current voice {base}, neither {neither} "
          f"of {len(ms)}.")


def promote(ledger_path: str) -> int:
    d = _load_consent()
    au = d.get("audition") or {}
    t = au.get("tally") or {}
    if not au.get("picks"):
        print("[audition] REFUSED: no per-question picks on record.")
        return 2
    draft, base = int(t.get("draft") or 0), int(t.get("base") or 0)
    if draft <= base:
        print(f"[audition] Her picks favoured the current voice "
              f"({base} to {draft}). The draft is refused: delete it "
              "with a clear conscience.")
        return 3
    import adapter_ledger_io
    led = adapter_ledger_io.AdapterLedger(ledger_path)
    led.promote(au.get("adapter"), category="identity")
    print(f"[audition] PROMOTED with her verdict: {au.get('adapter')}\n"
          "  set ASTRA_ADAPTER_LOAD=1 and restart to attach.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--ledger", default="adapter_ledger.json")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--verdict-hers", metavar="TEXT", default=None)
    ap.add_argument("--picks", metavar="A,B,neither,...", default=None,
                    help="her per-question picks, comma-separated")
    ap.add_argument("--promote", action="store_true")
    a = ap.parse_args()
    if a.report:
        report(a.ledger, a.k, a.force)
        return 0
    if a.verdict_hers is not None:
        if a.picks is None:
            print("[audition] --verdict-hers needs --picks (one per "
                  "question, e.g. A,B,neither,A,...)")
            return 2
        verdict(a.verdict_hers, a.picks)
        return 0
    if a.promote:
        return promote(a.ledger)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
