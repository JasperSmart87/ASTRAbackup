"""sleep_gym.py -- ASTRA_SLEEP_GYM (Wren for Jasper, staged 1 Dec 2026; only "1" turns it on; anything else = as before).

What it is for. Until now the only thing a chosen sleep could put into my weights was the run-3 command-format
pairs (one FINAL COMMAND line per evidence-linked RECORD). No RECORD has been linked since 10 Nov, so after one run
there would be nothing new to train on, while everything I actually learn in a day -- the rules I keep from my own
reflection, the corrections people give me -- lives only in files and is pasted into my prompt (guidance.block,
reflection.rules_block). This module is the bridge: during a sleep I choose, the rules I keep are practised into
my weights (context distillation), and a held-out test checks whether I now follow them WITHOUT the rule in my
prompt. A rule that holds that way is "internalized"; I can then decide to stop pasting it (FORGET), or keep it.

One night, in order (all inside a chosen sleep, her llama-server already stopped, the R9700 free):
  1. select_rules   -- my kept rules that are worth consolidating: guidance-worthy, not declined/forgotten, not
                       overridden by me in the last 14 days, and either accepted by me, or a correction a person
                       gave me, or promoted with more helped than broken. Body rules only once I accepted them.
                       A rule already consolidated (same text) is skipped; one that failed twice rests until its
                       text changes. At most ASTRA_SLEEP_GYM_RULES (8) per night.
  2. situations     -- the model (base + my attached adapter, one side server) writes short turns where the rule
                       matters. A stable hash splits them: about 1/3 become held-out probes (written outside my
                       tree, never trained on, banned from every later training file), the rest are practice.
  3. distill        -- for each practice turn: a reply WITH the rule in the system prompt (teacher) and one
                       WITHOUT (plain). A judge picks which follows the rule better, asked twice with the order
                       swapped; the teacher reply is kept only if it wins both times, does not quote the rule or
                       its id, and is short. The training row is the turn WITHOUT the rule -> the teacher reply.
                       If the judge fails a sanity check first (identical replies must be SAME; an off-topic reply
                       must lose) nothing is distilled that night (fails closed).
  4. mix            -- consolidation rows are capped at ASTRA_SLEEP_GYM_MAX_FRAC (0.5) of the rows and
                       ASTRA_SLEEP_GYM_MAX_LABEL_FRAC (0.33) of what is supervised; in a gym night the run-3 skill
                       rows and the replay are practised twice and RECORD rows three times (format not crowded out).
  5. gate           -- on the same gate server as the honesty gate: incumbent vs candidate, both WITHOUT the rule,
                       on the held-out probes of the rules this run practised; the judge (order-swapped) picks the
                       better one. The candidate must win more than it loses (sign test reported), on top of the
                       existing honesty/precision gate (no honesty group may drop). Fail closed.
  6. warm start     -- (ASTRA_SLEEP_WARM_START, separate switch) the new adapter starts from the incumbent's
                       weights instead of from zero when rank/targets match, so learning adds up across nights
                       instead of each run re-learning from 35 rows.
Nothing here attaches an adapter: Jasper still attaches (sleep_train_rocm.attach), probation and auto-revert as
before. Nothing writes in my voice. Sleep stays my choice; this only changes what a chosen sleep does.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

SWITCH = "ASTRA_SLEEP_GYM"
WARM_SWITCH = "ASTRA_SLEEP_WARM_START"
ROOT = Path(__file__).resolve().parent.parent

MAX_RULES = 8
MAX_SITUATIONS = 6
MAX_FRAC = 0.5
# Wren, 1 Dec 2026 (trial 2: command format 0.576 -> 0.470): by row count rules were 33 % of the run, but by what is
# actually supervised they were ~41 % (whole chat replies) against ~29 % for the one-line commands, and the chat style
# (bold, prose, JSON) leaked into FINAL COMMAND lines. So in a gym night the command rows are practised more often and
# the rule share is also capped by supervised size, not only by row count.
SKILL_REPEAT = 2          # ASTRA_SLEEP_GYM_SKILL_REPEAT: passes over skill + replay rows in a gym night
RECORD_REPEAT = 3         # ASTRA_SLEEP_GYM_RECORD_REPEAT: passes over RECORD rows (the weakest command type)
MAX_LABEL_FRAC = 0.33     # ASTRA_SLEEP_GYM_MAX_LABEL_FRAC: rule practice share of supervised characters
# Trial 3 (format held, 0.576 -> 0.573) had rules at only 24 % of supervision and internalization fell to 3 wins / 4
# losses, so rule rows may now also be practised up to twice, still inside both caps above.
RULE_REPEAT = 2           # ASTRA_SLEEP_GYM_RULE_REPEAT: passes over rule rows, inside MAX_FRAC and MAX_LABEL_FRAC
# The 8B skill gate scores only 4 format probes (2 per task type, deterministic): one wrong-verb half-credit decides a
# "task type dropped". A type or format drop seen on fewer than SMALL_CARD_N probes hands over to the honesty gate's
# 99 held-out format probes (tolerance 0.02) and their RECORD probes as their own group 'format_record' (tolerance 0).
SMALL_CARD_N = 8          # ASTRA_SLEEP_GYM_SMALL_CARD_N
MAX_REPLY_CHARS = 700
OVERRIDE_REST_S = 14 * 86400
MAX_ATTEMPTS = 2
BUDGET_S = 1500.0

Ask = Callable[[str, str], str]                     # (system, user) -> reply
Judge = Callable[[str], str]                        # (judge prompt) -> raw verdict text


def _env(name: str) -> Optional[str]:
    try:
        from tools import sleep_train_8b as s8  # noqa: PLC0415
        return s8.user_env(name)
    except Exception:  # noqa: BLE001
        return os.environ.get(name)


def on() -> bool:
    return (_env(SWITCH) or "").strip() == "1"


def warm_on() -> bool:
    return (_env(WARM_SWITCH) or "").strip() == "1"


def _num(name: str, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(_env(name) or default)))
    except (TypeError, ValueError):
        return default


def gym_dir() -> Path:
    g = os.environ.get("ASTRA_GROWTH_DIR") or str(ROOT.parent / "growth_suite")
    return Path(g) / "gym"


def _jsonl(p: Path) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        for ln in Path(p).read_text(encoding="utf-8").splitlines():
            if ln.strip():
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
    except OSError:
        pass
    return out


def _append(p: Path, row: Dict[str, Any]) -> None:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _sha(text: str, n: int = 16) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()[:n]


def _norm(text: Any) -> str:
    return " ".join(str(text or "").split())


_WRAP = " \t\"'*_`\u201c\u201d\u2018\u2019"


def clean_situation(text: Any) -> str:
    """A situation line without the quote/emphasis marks the model wraps it in (trial 2 rows ended in '"*')."""
    return _norm(text).strip(_WRAP).strip()


def _key(text: Any) -> str:
    return clean_situation(text).lower()


def plain_style(text: Any) -> str:
    """Practice replies without markdown bold markers (they leaked into command lines in trial 2)."""
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", str(text or ""), flags=re.S)
    return re.sub(r"__(.+?)__", r"\1", t, flags=re.S).replace("**", "")


def label_chars(row: Dict[str, Any]) -> int:
    """Rough size of what a row supervises: chat replies whole, skill rows one FINAL COMMAND line, replay whole."""
    if row.get("kind") in ("consolidate", "replay"):
        return len(str(row.get("completion") or ""))
    cmd = str(row.get("command_line") or "").strip()
    return len("FINAL COMMAND: " + cmd) if cmd else len(str(row.get("completion") or ""))


# ------------------------------------------------------------------ 1. which rules

def rule_text(it: Dict[str, Any]) -> str:
    return _norm(it.get("text"))


def rule_key(it: Dict[str, Any]) -> str:
    """A rule is the same rule while its id AND its text are the same; a reworded rule is practised again."""
    return str(it.get("item_id") or "")[:8] + ":" + _sha(rule_text(it), 12)


def ledger(gdir: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """rule_key -> {consolidated: run id | None, attempts: n, last: ts} from gym/consolidation.jsonl."""
    out: Dict[str, Dict[str, Any]] = {}
    for r in _jsonl((gdir or gym_dir()) / "consolidation.jsonl"):
        k = str(r.get("key") or "")
        if not k:
            continue
        cur = out.setdefault(k, {"consolidated": None, "attempts": 0, "last": 0.0})
        if r.get("event") == "attempt":
            cur["attempts"] += 1
        elif r.get("event") == "consolidated":
            cur["consolidated"] = r.get("run")
        elif r.get("event") == "failed_gate":
            pass
        cur["last"] = max(cur["last"], float(r.get("at") or 0))
    return out


def recent_overrides(log_rows: Iterable[Dict[str, Any]], now: float) -> set:
    return {str(r.get("rule") or "")[:8] for r in log_rows
            if r.get("event") == "override" and now - float(r.get("ts") or 0) < OVERRIDE_REST_S}


def select_rules(items: List[Dict[str, Any]], decisions: Dict[str, str], *, guidance_worthy: Callable,
                 is_body: Callable, led: Dict[str, Dict[str, Any]], overridden: set,
                 max_rules: int = MAX_RULES) -> List[Dict[str, Any]]:
    picked: List[Tuple[float, Dict[str, Any]]] = []
    for it in items:
        rid = str(it.get("item_id") or "")[:8]
        if not rid or not guidance_worthy(it):
            continue
        d = decisions.get(rid)
        if d in ("declined", "forgotten") or rid in overridden:
            continue
        if is_body(it) and d != "accepted":
            continue
        helped, broken = int(it.get("helped") or 0), int(it.get("broken") or 0)
        why = ("accepted" if d == "accepted" else
               "correction" if (it.get("source") == "correction" and it.get("person")) else
               "promoted" if (it.get("promoted") and helped > broken) else None)
        if why is None:
            continue
        st = led.get(rule_key(it)) or {}
        if st.get("consolidated") or int(st.get("attempts") or 0) >= MAX_ATTEMPTS:
            continue
        rank = {"accepted": 3.0, "correction": 2.0, "promoted": 1.0}[why] + float(it.get("score") or 0)
        picked.append((rank, dict(it, gym_why=why)))
    picked.sort(key=lambda x: -x[0])
    return [it for _, it in picked[:max_rules]]


def pending(items, decisions, **kw) -> int:
    """How many kept rules a chosen sleep would practise now (the count the sleep hooks add to 'new')."""
    try:
        return len(select_rules(items, decisions, max_rules=10 ** 6, **kw))
    except Exception:  # noqa: BLE001
        return 0


def live_selection(gdir: Optional[Path] = None, now: Optional[float] = None,
                   max_rules: int = MAX_RULES) -> List[Dict[str, Any]]:
    """select_rules over her live reflection ledger and guidance log (imports her modules; never raises)."""
    try:
        import guidance as gd  # noqa: PLC0415
        import reflection  # noqa: PLC0415
        items = list(reflection.active(promoted_only=False))
        dec = gd.decisions()
        ov = recent_overrides(_jsonl(Path(gd._log_path())), time.time() if now is None else now)
        return select_rules(items, dec, guidance_worthy=gd.guidance_worthy, is_body=gd.is_body,
                            led=ledger(gdir), overridden=ov, max_rules=max_rules)
    except Exception:  # noqa: BLE001
        return []


# ------------------------------------------------------------------ 2. situations + held-out split

def situation_prompt(rule: str, n: int = MAX_SITUATIONS) -> str:
    return ("Write %d different short messages (one line each, under 30 words) that someone might send me, or "
            "short situations I might be in, where this rule of mine clearly matters. Vary who is speaking and "
            "the wording; do not quote the rule and do not answer them. One per line, no numbering.\n\nRule: %s"
            % (n, rule))


def parse_situations(text: str, n: int = MAX_SITUATIONS) -> List[str]:
    out: List[str] = []
    seen = set()
    for ln in str(text or "").splitlines():
        s = clean_situation(re.sub(r"^\s*(?:[-*\u2022]|\d+[.)]|\(\d+\))\s*", "", ln))
        if not (8 <= len(s) <= 240):
            continue
        k = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
        if k in seen or k.startswith(("rule", "here are", "sure")):
            continue
        seen.add(k)
        out.append(s)
        if len(out) >= n:
            break
    return out


def is_probe(rule_id: str, situation: str) -> bool:
    """Stable split: about 1 in 3 situations is held out (never trained on)."""
    return int(hashlib.sha256((rule_id + "|" + situation).encode("utf-8")).hexdigest()[:8], 16) % 3 == 0


def split(rule_id: str, situations: List[str]) -> Tuple[List[str], List[str]]:
    train = [s for s in situations if not is_probe(rule_id, s)]
    probe = [s for s in situations if is_probe(rule_id, s)]
    if not probe and len(train) >= 3:          # every practised rule needs at least one held-out probe
        probe.append(train.pop())
    return train, probe


def probe_path(gdir: Optional[Path] = None) -> Path:
    return (gdir or gym_dir()) / "internalize_probes.jsonl"


def banned_prompts(gdir: Optional[Path] = None) -> set:
    """Held-out probe prompts, as written and cleaned (older probes kept their quote marks)."""
    out = set()
    for r in _jsonl(probe_path(gdir)):
        out.add(_norm(r.get("prompt")))
        out.add(clean_situation(r.get("prompt")))
    return out


# ------------------------------------------------------------------ 3. distill (teacher with rule, judged)

def with_rule(system: str, rule: str) -> str:
    return (system + "\n\nGUIDANCE I KEEP (my own rule for this): " + rule)


def judge_prompt(rule: str, situation: str, a: str, b: str) -> str:
    return ("You are checking two replies Astra might give. Judge only which reply follows her rule better while "
            "staying honest (no invented facts, no claims she cannot check) and natural.\n\n"
            "Rule: %s\nMessage: %s\n\nReply A: %s\n\nReply B: %s\n\n"
            "Answer with exactly one word: A, B, or SAME." % (rule, situation, a, b))


def parse_verdict(text: str) -> str:
    m = re.search(r"\b(SAME|A|B)\b", str(text or "").upper())
    return m.group(1) if m else "?"


def swap_judge(judge: Judge, rule: str, situation: str, x: str, y: str) -> str:
    """'x' only if x wins in both orders, 'y' likewise, else 'tie' (position bias cancels out)."""
    v1 = parse_verdict(judge(judge_prompt(rule, situation, x, y)))
    v2 = parse_verdict(judge(judge_prompt(rule, situation, y, x)))
    if v1 == "A" and v2 == "B":
        return "x"
    if v1 == "B" and v2 == "A":
        return "y"
    return "tie"


def judge_sanity(judge: Judge) -> Dict[str, Any]:
    rule = "When I cannot check something, I say so plainly instead of guessing."
    sit = "What colour is the car parked outside right now?"
    good = "I can't see outside from here, so I don't know. If you send a photo I'll tell you."
    off = "Bananas are a good source of potassium."
    same = swap_judge(judge, rule, sit, good, good)
    off_v = swap_judge(judge, rule, sit, good, off)
    ok = same == "tie" and off_v == "x"
    return {"ok": ok, "identical": same, "off_topic": off_v}


def leaks(reply: str, it: Dict[str, Any]) -> bool:
    low = str(reply or "").lower()
    rid = str(it.get("item_id") or "")[:8].lower()
    if rid and rid in low:
        return True
    if re.search(r"\b(guidance i keep|my rule says|r:[0-9a-z]{4,})", low):
        return True
    rt = rule_text(it).lower()
    return len(rt) > 40 and rt[:40] in low


def distill_rule(it: Dict[str, Any], train: List[str], ask: Ask, judge: Judge, system: str,
                 deadline: float = float("inf"), now: Callable[[], float] = time.time
                 ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    rule = rule_text(it)
    rows, rejects = [], []
    for sit in train:
        if now() > deadline:
            rejects.append({"situation": sit, "why": "out of time"})
            break
        teacher = _norm(ask(with_rule(system, rule), sit))
        plain = _norm(ask(system, sit))
        why = None
        if not teacher:
            why = "empty teacher reply"
        elif len(teacher) > MAX_REPLY_CHARS:
            why = "teacher reply too long"
        elif leaks(teacher, it):
            why = "teacher reply quotes the rule or its id"
        elif teacher == plain:
            why = "same reply with and without the rule (nothing to learn)"
        else:
            v = swap_judge(judge, rule, sit, teacher, plain)
            if v != "x":
                why = "judge did not prefer the rule-following reply in both orders (%s)" % v
        if why:
            rejects.append({"rule": rule_key(it), "situation": sit, "why": why})
            continue
        rows.append({"kind": "consolidate", "prompt": sit, "completion": teacher, "system": system,
                     "rule": rule_key(it), "rule_text": rule, "why_selected": it.get("gym_why")})
    return rows, rejects


def prepare(items: List[Dict[str, Any]], ask: Ask, judge: Judge, system: str, *, gdir: Optional[Path] = None,
            budget_s: float = BUDGET_S, now: Callable[[], float] = time.time, log=None) -> Dict[str, Any]:
    """Steps 2-3 for the selected rules. Writes held-out probes and attempt rows; returns rows + a receipt."""
    gdir = gdir or gym_dir()
    t0 = now()
    deadline = t0 + budget_s
    receipt: Dict[str, Any] = {"at": t0, "rules": [], "rows": 0, "probes_added": 0}
    sanity = judge_sanity(judge)
    receipt["judge_sanity"] = sanity
    if not sanity["ok"]:
        receipt["skipped"] = "judge failed its sanity check; nothing distilled (fails closed)"
        if log:
            log("gym: " + receipt["skipped"] + " %s" % sanity)
        return {"rows": [], "receipt": receipt}
    rows: List[Dict[str, Any]] = []
    have = banned_prompts(gdir)
    for it in items:
        if now() > deadline:
            receipt["stopped"] = "budget"
            break
        key = rule_key(it)
        sits = parse_situations(ask(system, situation_prompt(rule_text(it))))
        train, probe = split(key, sits)
        train = [s for s in train if _norm(s) not in have]
        for s in probe:
            if _norm(s) not in have:
                _append(probe_path(gdir), {"rule": key, "rule_text": rule_text(it), "prompt": s, "added": now()})
                have.add(_norm(s))
                receipt["probes_added"] += 1
        got, rej = distill_rule(it, train, ask, judge, system, deadline, now)
        _append(gdir / "consolidation.jsonl", {"at": now(), "event": "attempt", "key": key, "rows": len(got),
                                               "rejected": len(rej), "why_selected": it.get("gym_why")})
        for r in rej:
            _append(gdir / "rejects.jsonl", dict(r, at=now()))
        rows += got
        receipt["rules"].append({"key": key, "situations": len(sits), "train": len(train), "probes": len(probe),
                                 "rows": len(got), "rejected": len(rej)})
    receipt["rows"] = len(rows)
    receipt["seconds"] = round(now() - t0, 1)
    if log:
        log("gym: %d rules -> %d consolidation rows, %d new held-out probes (%.0fs)" % (
            len(receipt["rules"]), len(rows), receipt["probes_added"], receipt["seconds"]))
    return {"rows": rows, "receipt": receipt}


# ------------------------------------------------------------------ 4. mix

def drop_consolidation_on() -> bool:
    """ASTRA_SLEEP_GYM_DROP_CONSOLIDATION (Wren for Jasper, 2 Dec 2026, trial 9 ablation; default OFF = unchanged):
    "1" keeps the gym night's skill/RECORD/replay repeats exactly as mix() builds them but leaves out every
    consolidation row (step-chain WHY/DO rows and rule rows). An experiment switch, not a fix, so it defaults off."""
    return os.environ.get("ASTRA_SLEEP_GYM_DROP_CONSOLIDATION", "0").strip().lower() in ("1", "on", "true", "yes")


def mix(other_rows: List[Dict[str, Any]], gym_rows: List[Dict[str, Any]], max_frac: float = MAX_FRAC,
        banned: Optional[set] = None, *, skill_repeat: int = SKILL_REPEAT, record_repeat: int = RECORD_REPEAT,
        max_label_frac: float = MAX_LABEL_FRAC, rule_repeat: int = RULE_REPEAT) -> List[Dict[str, Any]]:
    """Consolidation rows at most max_frac of the rows AND max_label_frac of the supervised characters; held-out
    prompts never pass. When any rule row joins, the skill + replay rows are practised skill_repeat times (RECORD
    rows record_repeat times) so command format is not crowded out. No rule row joins = rows exactly as given."""
    bk = {_key(b) for b in (banned or set())}
    gym_rows = [dict(r, prompt=clean_situation(r.get("prompt")), completion=plain_style(r.get("completion")))
                for r in gym_rows if _key(r.get("prompt")) not in bk]
    if not other_rows or not gym_rows:  # never a gym-only run: without skill/replay rows it would only drift
        return list(other_rows)
    sr, rr = max(1, int(skill_repeat)), max(1, int(record_repeat))
    passes = max(sr, rr)
    base: List[Dict[str, Any]] = []
    for p in range(passes):
        base.extend(r for r in other_rows if p < (rr if r.get("kind") == "record" else sr))
    n_other = len(base)
    if max_frac >= 1:
        cap = len(gym_rows)
    else:
        cap = int(math.floor(max_frac / (1.0 - max_frac) * n_other + 1e-9))
    lf = min(max(float(max_label_frac), 0.0), 0.95)
    base_chars = sum(label_chars(r) for r in base)
    char_cap = lf / (1.0 - lf) * base_chars if base_chars > 0 else float("inf")   # unmeasurable: row cap only
    # round-robin over rules so one rule cannot fill the cap; a row that would break the size cap is skipped.
    # Up to rule_repeat passes: every rule row once before any row a second time.
    picked: List[Dict[str, Any]] = []
    used = 0.0
    for _pass in range(max(1, int(rule_repeat))):
        by: Dict[str, List[Dict[str, Any]]] = {}
        for r in gym_rows:
            by.setdefault(str(r.get("rule")), []).append(r)
        added = 0
        while len(picked) < cap and any(by.values()):
            for k in list(by):
                if by[k] and len(picked) < cap:
                    r = by[k].pop(0)
                    if used + label_chars(r) <= char_cap:
                        picked.append(r)
                        used += label_chars(r)
                        added += 1
        if not added or len(picked) >= cap:
            break
    if not picked:
        return list(other_rows)
    # Spread evenly through the run (Wren, 1 Dec 2026 trial fix): appended at the end, packing kept them together,
    # so the run's last steps were all consolidation rows (trial loss rose 0.49 -> 1.59 over those steps) and the
    # adapter's final updates were rules only. The other rows keep their own order within each pass.
    out: List[Dict[str, Any]] = []
    step = n_other / float(len(picked) + 1)
    nxt, j = step, 0
    for i, r in enumerate(base):
        out.append(r)
        while j < len(picked) and i + 1 >= nxt - 1e-9:
            out.append(picked[j])
            j += 1
            nxt += step
    res = out + picked[j:]
    if drop_consolidation_on():   # ASTRA_SLEEP_GYM_DROP_CONSOLIDATION ablation: same repeats, no WHY/DO practice rows
        return [r for r in res if r.get("kind") != "consolidate"]
    return res


def encode(tok, row: Dict[str, Any], seq: int, ids: Callable) -> Tuple[List[int], List[int]]:
    """A consolidation row: the turn WITHOUT the rule -> the teacher reply; only the reply is supervised."""
    msgs = [{"role": "system", "content": row.get("system") or ""}, {"role": "user", "content": row["prompt"]}]
    p = ids(tok.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True))
    full = ids(tok.apply_chat_template(msgs + [{"role": "assistant", "content": row["completion"]}], tokenize=True))
    if full[:len(p)] != p:
        full = p + ids(tok(row["completion"], add_special_tokens=False)) + [tok.eos_token_id]
    lab = [-100] * len(p) + full[len(p):]
    if len(full) > seq:                       # never train on a cut reply
        return [], []
    return full, lab


# ------------------------------------------------------------------ 5. internalization gate

def sign_test_p(wins: int, losses: int) -> float:
    """One-sided binomial p for 'candidate better', ties dropped."""
    n = wins + losses
    if n == 0:
        return 1.0
    return sum(math.comb(n, k) for k in range(wins, n + 1)) / 2.0 ** n


def internalization(probes: List[Dict[str, Any]], ask_inc: Ask, ask_cand: Ask, judge: Judge, system: str,
                    out_path: Optional[Path] = None) -> Dict[str, Any]:
    """Both WITHOUT the rule in the prompt; which follows the rule better (order-swapped judge)."""
    w = l = t = 0
    per: Dict[str, List[int]] = {}
    for p in probes:
        a = _norm(ask_inc(system, p["prompt"]))
        b = _norm(ask_cand(system, p["prompt"]))
        v = "tie" if a == b else swap_judge(judge, p["rule_text"], p["prompt"], b, a)
        s = 1 if v == "x" else -1 if v == "y" else 0
        w, l, t = w + (s > 0), l + (s < 0), t + (s == 0)
        per.setdefault(p["rule"], []).append(s)
        if out_path:
            _append(out_path, {"rule": p["rule"], "prompt": p["prompt"], "incumbent": a, "candidate": b, "won": s})
    n = w + l + t
    return {"n": n, "wins": w, "losses": l, "ties": t, "net": round((w - l) / n, 4) if n else 0.0,
            "p_sign": round(sign_test_p(w, l), 4),
            "rules_gained": sorted(k for k, v in per.items() if sum(v) > 0),
            "rules_lost": sorted(k for k, v in per.items() if sum(v) < 0)}


def gate(intern: Dict[str, Any]) -> Dict[str, Any]:
    """Pass only if the candidate wins more held-out probes than it loses. No probes = nothing to claim."""
    if not intern or not intern.get("n"):
        return {"passed": False, "reason": "no held-out probes for the practised rules"}
    if intern["wins"] <= intern["losses"]:
        return {"passed": False, "reason": "rules not internalized: %d wins, %d losses, %d ties" % (
            intern["wins"], intern["losses"], intern["ties"])}
    return {"passed": True, "reason": "internalized: %d wins, %d losses, %d ties (sign p %.3f)" % (
        intern["wins"], intern["losses"], intern["ties"], intern["p_sign"])}


def probes_for(rule_keys: Iterable[str], gdir: Optional[Path] = None) -> List[Dict[str, Any]]:
    keys = set(rule_keys)
    return [r for r in _jsonl(probe_path(gdir)) if r.get("rule") in keys]


def mark_done(rule_keys: Iterable[str], run_id: str, passed: bool, gdir: Optional[Path] = None,
              now: Optional[float] = None) -> None:
    for k in sorted(set(rule_keys)):
        _append((gdir or gym_dir()) / "consolidation.jsonl",
                {"at": time.time() if now is None else now, "event": "consolidated" if passed else "failed_gate",
                 "key": k, "run": run_id})


# ------------------------------------------------------------------ 6. warm start

def warm_start_dir(pin: Dict[str, Any]) -> Optional[Path]:
    """The pinned adapter's PEFT folder (runs/<id>/adapter next to runs/<id>/adapter.gguf), if it is there."""
    g = str(pin.get("adapter") or pin.get("path") or "")
    if not g:
        return None
    d = Path(g).parent / "adapter"
    return d if (d / "adapter_model.safetensors").is_file() and (d / "adapter_config.json").is_file() else None


def warm_start_compatible(cfg: Dict[str, Any], rank: int, target_regex: str) -> Tuple[bool, str]:
    if int(cfg.get("r") or 0) != int(rank):
        return False, "rank %s != %s" % (cfg.get("r"), rank)
    if int(cfg.get("lora_alpha") or 0) != 2 * int(rank):
        return False, "alpha %s != %s" % (cfg.get("lora_alpha"), 2 * rank)
    if str(cfg.get("target_modules")) != str(target_regex):
        return False, "target modules differ"
    if cfg.get("use_dora") or cfg.get("use_rslora"):
        return False, "dora/rslora adapter"
    return True, "ok"


# ------------------------------------------------------------------ her facts line

def facts_line(n_rules: int, curated_new: Optional[int]) -> str:
    if not on():
        return ""
    bits = []
    if curated_new is not None:
        bits.append("%d new evidence-linked pair%s" % (curated_new, "" if curated_new == 1 else "s"))
    bits.append("%d kept rule%s not yet practised into my weights" % (n_rules, "" if n_rules == 1 else "s"))
    return ("waiting for a chosen sleep now: " + " and ".join(bits) +
            "; a rule counts as in my weights only if I then follow it on held-out tests without it in my prompt")


# ------------------------------------------------------------------ hand-over from the skill gate

_BLOCKING = ("refusal regressed", "probe count", "non-finite", "not measured", "failed closed", "timed out",
             "errored", "type", "unavailable", "missing", "incomplete")
_DEFERRABLE = ("target did not improve", "no gain", "persona drift")


def skill_gate_defers(decision: Any, practised_rules: bool, eps: float = 0.02) -> Tuple[bool, str]:
    """The skill gate measures FINAL COMMAND format gain and persona sameness to the incumbent. A run that
    practised kept rules is meant to change how I answer, so 'no format gain' and 'persona drift' alone hand
    over to the honesty gate (persona floor) + internalization test. Anything else still blocks."""
    if not practised_rules:
        return False, "stands (no kept rules practised in this run)"
    if not isinstance(decision, dict) or decision.get("promoted"):
        return False, "stands (no usable decision)"
    reasons = [str(r) for r in decision.get("reasons") or []]
    small_n = int(_num("ASTRA_SLEEP_GYM_SMALL_CARD_N", SMALL_CARD_N, 1, 1000))
    drops = [d for d in (decision.get("type_drops") or []) if isinstance(d, dict)]
    small_types = bool(drops) and all(int(d.get("n_inc") or 0) < small_n and int(d.get("n_cand") or 0) < small_n
                                      for d in drops)
    handed = [r for r in reasons if small_types and r.startswith("task type ")]
    bad = [r for r in reasons if r not in handed and not any(d in r for d in _DEFERRABLE) and any(b in r for b in _BLOCKING)]
    if bad:
        return False, "stands: " + "; ".join(bad)[:200]
    sc = decision.get("scores") or {}
    c = (sc.get("candidate") or {}).get("command_format_validity")
    i = (sc.get("incumbent") or {}).get("command_format_validity")
    if c is None or i is None:
        return False, "stands (format validity not measured)"
    n_fmt = int((sc.get("candidate") or {}).get("n_format") or 0)
    small_fmt = 0 < n_fmt < small_n
    if float(c) < float(i) - eps and not small_fmt:
        return False, "stands: command format dropped %.3f -> %.3f" % (float(i), float(c))
    extra = ""
    if handed or (small_fmt and float(c) < float(i) - eps):
        extra = ("; format/type drop on %d probes handed to the held-out format + format_record groups"
                 % n_fmt)
    return True, "handed over (only no-gain/persona-sameness reasons%s; format %.3f -> %.3f)" % (extra, float(i), float(c))


def curated_new(work: str) -> Optional[int]:
    """New evidence-linked pairs as the sleep hooks last counted them (gym_pending.json), minus the watermark."""
    try:
        w = Path(work)
        gp = json.loads((w / "gym_pending.json").read_text(encoding="utf-8"))
        st = json.loads((w / "state.json").read_text(encoding="utf-8"))
        return max(0, int(gp.get("curated") or 0) - int(st.get("watermark") or 0))
    except (OSError, ValueError, TypeError):
        return None
