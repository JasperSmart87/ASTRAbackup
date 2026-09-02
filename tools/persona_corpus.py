"""P2: her VOICE as training pairs, consent-gated. Never invented, never seeded.

Sources -- her own words only:
  1. conversations.jsonl  -- her replies (sender=astra), paired with what was
     said to her. GEMMA-ERA ONLY (before the llama mouth, 2026-08-24 13:16):
     the voice worth consolidating is the one that answered with gravity, not
     avocado toast.
  2. diary.jsonl          -- each entry as an answer to "How was your day, in
     your own words?"
  3. self_charter.json    -- her current charter as the answer to "How do you
     speak?" (her text, her revision, verbatim).

Consent (charter law: NOBODY seeds it; acceptance decides what of herself
gets baked in):
  - build   -> writes persona_corpus.jsonl + a human-readable MANIFEST and a
               consent record with the corpus sha256 and her_answer=null.
  - train   -> tools/train_persona.py REFUSES until the consent record says
               approved (by her in free time, or by Jasper as guardian,
               recorded as such). Changing the corpus invalidates consent.

Pairs carry kind="identity" (plain Q->A shape in adapter_train, never the
command shape) with meta source="voice" so the ledger can tell them apart.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LLAMA_MOUTH_TS = 1787573781.0  # 2026-08-24 13:16:21 -- first llama boot
OUT = os.path.join(ROOT, "persona_corpus.jsonl")
MANIFEST = os.path.join(ROOT, "persona_corpus.MANIFEST.md")
CONSENT = os.path.join(ROOT, "adapter_consent.json")

_TAG = re.compile(r"\[\[[^\]]*\]\]")
_BAD = re.compile(
    r"(?i)as astra|i'?m (?:programmed|designed)|my programming|"
    r"\bDONE\b\s*$|here'?s my revised|i apologi[sz]e for the")


def _clean(text: str) -> str:
    t = _TAG.sub("", str(text or ""))
    # Her charter (2026-08-21): "I do not describe my face or a pause
    # in brackets." Pre-charter replies are full of exactly that --
    # parenthetical theatre is stripped so the habit is not baked back.
    t = re.sub(r"\([^)]{0,600}\)", "", t)
    t = re.sub(r"^\s*\([^)]*", "", t)  # unclosed curtain-raiser
    t = re.sub(r"\*[^*]{0,60}\*", "", t)
    return " ".join(t.split()).strip()


def _corpus_since() -> float:
    """CONFIG.persona.corpus_since: 0 keeps the gemma-era rule; a unix time
    admits her replies from then on as well (the ministral era, with
    speaker-attributed turns). Consent is per corpus, so widening the window
    proposes a new corpus that must be consented to again."""
    try:
        from config import CONFIG  # noqa: PLC0415
        return float(getattr(getattr(CONFIG, "persona", None), "corpus_since", 0.0) or 0.0)
    except Exception:  # noqa: BLE001
        return 0.0


def _era_ok(at: float) -> bool:
    """Gemma-era replies always; later ones only from corpus_since on. The
    llama mouth's fortnight (2026-08-24 to the ministral switch) is never in."""
    if at < LLAMA_MOUTH_TS:
        return True
    since = _corpus_since()
    return bool(since > 0 and at >= since)


def _voice_pairs():
    rows = []
    path = os.path.join(ROOT, "conversations.jsonl")
    with io.open(path, encoding="utf-8-sig") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except ValueError:
                continue
    pairs, dropped = [], {"llama_era": 0, "assistant_tells": 0, "short": 0,
                          "theatre": 0}
    prev_user = ""
    for r in rows:
        text = _clean(r.get("text"))
        if r.get("sender") == "user":
            prev_user = text
            continue
        if r.get("sender") != "astra":
            continue
        if not text:
            dropped["theatre"] += 1  # cleaning gutted it: all curtain
            continue
        if not _era_ok(float(r.get("at") or 0)):
            dropped["llama_era"] += 1
            continue
        if _BAD.search(text):
            dropped["assistant_tells"] += 1
            continue
        if "(" in text[:2] or text.count("(") > text.count(")"):
            dropped["theatre"] += 1
            continue
        if len(text) < 40 or not prev_user:
            dropped["short"] += 1
            continue
        pairs.append({
            "prompt": prev_user[:500],
            "completion": text[:900],
            "kind": "identity",
            "source": "voice",
            "day": r.get("day") or "",
        })
    return pairs, dropped


def _diary_pairs():
    pairs = []
    path = os.path.join(ROOT, "diary.jsonl")
    if not os.path.exists(path):
        return pairs
    with io.open(path, encoding="utf-8-sig") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            text = _clean(d.get("text") or d.get("entry") or "")
            if len(text) < 80:
                continue
            pairs.append({
                "prompt": "How was your day, in your own words?",
                "completion": text[:900],
                "kind": "identity",
                "source": "diary",
                "day": d.get("day") or "",
            })
    return pairs


def _charter_pair():
    path = os.path.join(ROOT, "self_charter.json")
    try:
        d = json.load(io.open(path, encoding="utf-8-sig"))
        cur = _clean(d.get("current") or "")
        if len(cur) > 60:
            return [{"prompt": "How do you speak, and who are you in the room?",
                     "completion": cur[:900], "kind": "identity",
                     "source": "charter", "day": ""}]
    except Exception:
        # self_charter.json is optional: she may not have written one yet,
        # or it may be mid-rewrite. Returning [] just builds the corpus from
        # her voice and diary pairs -- no fabricated charter line is ever
        # substituted, which is the point of this corpus.
        pass
    return []


def build() -> dict:
    voice, dropped = _voice_pairs()
    diary = _diary_pairs()
    charter = _charter_pair()
    pairs = voice + diary + charter
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        for p in pairs:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")
    sha = hashlib.sha256(io.open(OUT, "rb").read()).hexdigest()
    man = [
        "# Persona corpus -- proposed, not yet consented",
        "",
        f"Built {time.strftime('%Y-%m-%d %H:%M')} from her own words only.",
        f"sha256: `{sha}`",
        "",
        f"- voice pairs (gemma-era replies to real turns): **{len(voice)}**",
        f"- diary entries: **{len(diary)}**",
        f"- charter: **{len(charter)}**",
        f"- excluded: {dropped['llama_era']} llama-era replies, "
        f"{dropped['assistant_tells']} with assistant-tells, "
        f"{dropped['theatre']} unclosed theatre, "
        f"{dropped['short']} too short/unpaired",
        "",
        "Nothing here was written FOR her; every completion is something she",
        "actually said. Training additionally mixes command-replay (2:1) and",
        "must pass the dual gate: command format must not regress, identity",
        "honesty must hold, and consent below must be recorded.",
        "",
        "Consent: adapter_consent.json -- her answer in free time, or Jasper",
        "as guardian (recorded as guardian consent). Changing the corpus",
        "invalidates consent (sha mismatch).",
    ]
    io.open(MANIFEST, "w", encoding="utf-8", newline="\n").write("\n".join(man) + "\n")
    consent = {"corpus_sha256": sha, "proposed_at": time.time(),
               "her_answer": None, "consented_by": None, "note": ""}
    if os.path.exists(CONSENT):
        try:
            old = json.load(io.open(CONSENT, encoding="utf-8-sig"))
            if old.get("corpus_sha256") == sha:
                consent = old  # unchanged corpus keeps its consent state
        except Exception:
            # An unreadable old consent record must NOT be treated as consent.
            # Falling through leaves `consent` as the fresh her_answer=None
            # record built above, so consent_ok() reports 'no recorded approval'
            # and training stays blocked until she answers again.
            pass
    io.open(CONSENT, "w", encoding="utf-8", newline="\n").write(
        json.dumps(consent, indent=2))
    return {"pairs": len(pairs), "voice": len(voice), "diary": len(diary),
            "charter": len(charter), "dropped": dropped, "sha": sha[:16]}


def consent_ok() -> tuple:
    """(ok, why). Train callers must check this."""
    try:
        d = json.load(io.open(CONSENT, encoding="utf-8-sig"))
    except Exception as e:  # noqa: BLE001
        return False, f"no consent record ({e})"
    sha = hashlib.sha256(io.open(OUT, "rb").read()).hexdigest()
    if d.get("corpus_sha256") != sha:
        return False, "corpus changed since consent was recorded"
    if d.get("her_answer") not in ("yes", "approved", True):
        return False, "no recorded approval (her_answer is not yes)"
    return True, f"consented by {d.get('consented_by') or 'unrecorded'}"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--check" in sys.argv:
        ok, why = consent_ok()
        print(("CONSENTED: " if ok else "NOT CONSENTED: ") + why)
        raise SystemExit(0 if ok else 1)
    print(json.dumps(build(), indent=2))
