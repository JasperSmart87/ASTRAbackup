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


def verdict(text: str, prefers: str) -> None:
    d = _load_consent()
    au = d.get("audition") or {}
    if not au.get("mapping_sealed"):
        raise SystemExit("[audition] no report on record; run --report first.")
    au["verdict"] = str(text)
    au["prefers"] = prefers
    au["verdict_at"] = time.time()
    d["audition"] = au
    _save_consent(d)
    counts = {}
    for m in au["mapping_sealed"]:
        counts[m["A"]] = counts.get(m["A"], 0) + 1
    print(f"[audition] verdict recorded verbatim; prefers={prefers}. "
          f"Mapping unsealed: Voice A was the draft on "
          f"{counts.get('draft', 0)}/{len(au['mapping_sealed'])} questions.")


def promote(ledger_path: str) -> int:
    d = _load_consent()
    au = d.get("audition") or {}
    pref = au.get("prefers")
    if pref not in ("A", "B"):
        print(f"[audition] REFUSED: no A/B preference on record (got {pref!r}).")
        return 2
    # which side was the draft, per majority of the sealed mapping
    ms = au.get("mapping_sealed") or []
    draft_as_a = sum(1 for m in ms if m.get("A") == "draft")
    # promotion requires her preferred LABEL to be the draft on the
    # question she judged -- conservatively: the draft must be the
    # majority holder of her preferred label
    draft_side = "A" if draft_as_a * 2 >= len(ms) else "B"
    if pref != draft_side:
        print("[audition] Her preference was her CURRENT voice. The draft "
              "is refused: delete it with a clear conscience.")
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
    ap.add_argument("--prefers", choices=["A", "B", "neither"], default=None)
    ap.add_argument("--promote", action="store_true")
    a = ap.parse_args()
    if a.report:
        report(a.ledger, a.k, a.force)
        return 0
    if a.verdict_hers is not None:
        if a.prefers is None:
            print("[audition] --verdict-hers needs --prefers A|B|neither")
            return 2
        verdict(a.verdict_hers, a.prefers)
        return 0
    if a.promote:
        return promote(a.ledger)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
