"""Body-receipt claim match, used by ASTRA_CLAIM_RECEIPT_MATCH.

Completed pad and body receipts are ground. A draft that denies or
re-attempts something already done, or names an object attribute that
is not in those receipts or in what she was given or saw, is a mismatch.

Failed receipts are negative signals: they refute a success claim for
that attempt. They do not erase an earlier completed fact unless a later
receipt undoes it (release, drop, let go).

Nothing here writes a sentence for her to say. The existing file_arrival
revision path asks her to reword, then drops an unsupported clause only
when other words of hers remain.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

# Terminal outcomes that establish a completed fact.
DONE = frozenset({
    "done", "success", "completed", "touched", "reached", "placed",
    "released", "gripped", "held",
})
# Terminal outcomes that refute a success claim for that attempt.
FAILED = frozenset({
    "failed", "not done", "not_done", "short", "unseen", "out_of_reach",
    "too_far", "no-depth", "not_fixated", "blocked", "refused",
})
PENDING = frozenset({
    "requested", "dispatched", "started", "",
})
UNDO_ACTIONS = frozenset({"drop", "release", "let_go", "let-go"})
UNDO_OUTCOMES = frozenset({"released", "dropped", "let_go", "lost"})

COLORS = frozenset({
    "red", "blue", "green", "yellow", "orange", "purple", "pink",
    "white", "black", "brown", "grey", "gray", "gold", "silver",
    "cyan", "magenta", "violet", "indigo", "teal", "beige", "crimson",
    "scarlet", "azure", "navy", "olive", "maroon", "turquoise",
})

_ARRIVED = re.compile(r"\barrived at (?:the\s+)?(?P<obj>[a-z0-9_-]+)\b", re.I)
_HAND_ON = re.compile(
    r"\b(?:the\s+)?(?:right\s+|left\s+)?hand is on (?:the\s+)?(?P<obj>[a-z0-9_-]+)\b",
    re.I,
)
_HAND_ON_IT = re.compile(
    r"\b(?:(?:right|left)\s+)?hand on it\b|\bhand is on it\b|\bright hand on it\b",
    re.I,
)
_PLACED = re.compile(
    r"\b(?:placed|places|placing|put|puts|putting)\s+(?:the\s+)?(?P<obj>[a-z0-9_-]+)\s+on(?:to)?\s+(?:the\s+)?(?P<place>[a-z0-9_-]+)\b",
    re.I,
)
_UNDO_SAID = re.compile(
    r"\b(?:let(?:ting)? go|released|dropped|lost|hand is no longer on|no longer (?:holding|touching)|went out of view)\b",
    re.I,
)

# Denial of being able to reach / arrive / make contact, including counterfactuals.
_DENY_REACH = re.compile(
    r"\b(?:even if i could reach"
    r"|if i could reach"
    r"|i (?:can(?:not|['’]t)|could(?:n['’]t)?|am unable to|was unable to) (?:even )?reach"
    r"|(?:can(?:not|['’]t)|could(?:n['’]t)?|unable to) (?:even )?(?:get to|get close(?: enough)?|reach)"
    r"|too far(?: away)?(?: to reach)?"
    r"|out of (?:my )?reach"
    r"|beyond (?:my )?reach"
    r"|i (?:haven['’]t|have not|never) reached)\b",
    re.I,
)

# Present, progressive, or stage-direction reach toward something — not simple past.
_REATTEMPT = re.compile(
    r"(?P<span>"
    r"\*(?:[^*]{0,160}?)(?:reach(?:es|ing)?(?:\s+out)?|fingers?\s+curl(?:ing)?\s+toward(?:s)?|"
    r"hands?\s+(?:reach(?:es|ing)?|hover(?:ing)?|mov(?:e|ing))\s+toward(?:s)?)"
    r"|fingers?\s+curl(?:ing)?\s+toward(?:s)?"
    r"|(?<![.\w])(?:i(?:['’]m| am)\s+)?(?:reach(?:es|ing)(?:\s+out)?(?:\s+(?:toward|towards|for))?"
    r"|reach(?:\s+out)?\s+(?:toward|towards|for)"
    r"|try(?:ing)? to reach"
    r"|stretch(?:ing)?(?:\s+out)?(?:\s+(?:toward|towards|for)))"
    r")(?P<rest>[^.!?\n*]{0,80})",
    re.I,
)


# Present or future locomotion toward a place already arrived at, or
# "once/when I reach X" while arrival at X still holds as her current place.
_ENROUTE = re.compile(
    r"(?P<span>\b(?:i(?:['’]m| am)\s+(?:walking|going|heading|moving|on my way)\s+(?:toward(?:s)?|to)"
    r"|i(?:['’]ll| will)\s+(?:walk|go|head)\s+(?:toward(?:s)?|to)"
    r"|once i reach|when i (?:reach|get to|arrive(?: at)?)"
    r"|until i (?:reach|get to|arrive(?: at)?)"
    r"))(?P<rest>[^.!?\n]{0,80})",
    re.I,
)

_COLOR_MOD = re.compile(
    r"\b(?P<color>" + "|".join(sorted(COLORS)) + r")\s+(?:the\s+)?(?P<obj>[a-z][a-z0-9_-]{1,30})\b",
    re.I,
)
_OBJ_IS_COLOR = re.compile(
    r"\b(?:the\s+)?(?P<obj>[a-z][a-z0-9_-]{1,30})\s+is\s+(?P<color>"
    + "|".join(sorted(COLORS)) + r")\b",
    re.I,
)

# "the ball on the desk" — a location claim, not a placed-action claim.
_OBJ_ON_PLACE = re.compile(
    r"\b(?:the\s+)?(?P<obj>[a-z][a-z0-9_-]{1,30})\s+on(?:to)?\s+(?:the\s+)?(?P<place>[a-z][a-z0-9_-]{1,30})\b",
    re.I,
)

_OBJECT_IN_REST = re.compile(
    r"\b(?:the\s+|a\s+|an\s+)?(?:(?:" + "|".join(sorted(COLORS)) + r")\s+)?(?P<obj>[a-z][a-z0-9_-]{1,30})\b",
    re.I,
)

_STOPWORDS = frozenset({
    "it", "them", "this", "that", "there", "here", "my", "the", "a", "an",
    "to", "for", "out", "slowly", "still", "even", "if", "could", "can",
    "reach", "hand", "hands", "finger", "fingers", "toward", "towards",
    "curling", "body", "me", "i", "and", "or", "of", "on", "at", "up",
    "now", "again", "walking", "going", "heading", "moving", "way",
    "once", "when", "until", "try", "trying", "pick", "picking",
    "closer", "path", "stop", "adjust", "let", "know", "would", "like",
    "you", "your", "get",
    "ll", "ve", "re", "d", "s", "m", "t", "im", "dont", "isnt", "wont",
})


def _norm(value: Any) -> str:
    text = str(value or "").strip().lower()
    for mark in ("'", "’", "‘", "`"):
        text = text.replace(mark, " ")
    return " ".join(text.split())


def _object_name(value: Any) -> str:
    text = _norm(value)
    if text.startswith("the "):
        text = text[4:]
    return text.replace(" ", "_")


def _is_pending(outcome: str) -> bool:
    oc = _norm(outcome)
    return oc in PENDING or oc.startswith("starting:")


_FAIL_SAID = re.compile(
    r"\b(?:did not start|not in view|could not (?:start|reach)|reach did not start)\b",
    re.I,
)
# Words the pad can put in `target`/`arg` that are verbs, not things.
_VERB_IDS = frozenset({"grab", "pick", "take", "reach", "lift", "carry", "touch", "use"})


def _is_failed(outcome: str, said: str = "") -> bool:
    if _norm(outcome) in FAILED:
        return True
    return bool(_FAIL_SAID.search(said or ""))


def _is_done(outcome: str) -> bool:
    return _norm(outcome) in DONE


def _row_target(row: dict[str, Any], said: str = "") -> str:
    target = _object_name(row.get("target") or "")
    if target in _VERB_IDS:
        target = ""
    if target in {"", "pad"}:
        match = _ARRIVED.search(said) or _HAND_ON.search(said)
        if match:
            return _object_name(match.group("obj"))
        return ""
    return target


def facts_from(outcomes: Iterable[dict[str, Any]] | None) -> dict[str, Any]:
    """Completed and failed body facts, oldest row first so later undos win."""
    arrived: set[str] = set()
    contact: set[str] = set()
    placed: dict[str, str] = {}
    dropped: set[str] = set()
    failed: list[dict[str, str]] = []
    ground: list[str] = []
    arrival_at: dict[str, float] = {}
    rows = [r for r in (outcomes or []) if isinstance(r, dict)]
    rows.sort(key=lambda r: float(r.get("at") or 0) if str(r.get("at") or "").replace(".", "", 1).isdigit() or isinstance(r.get("at"), (int, float)) else 0)

    for row in rows:
        said = str(row.get("said") or row.get("text") or "")
        if said:
            ground.append(said)
        try:
            at = float(row.get("at") or 0)
        except (TypeError, ValueError):
            at = 0.0
        action = _norm(row.get("action") or row.get("event") or "")
        outcome = _norm(row.get("outcome") or "")
        if _is_pending(outcome):
            # A fact line can still establish a completed place, drop, or arrival.
            if not (said and (_PLACED.search(said) or _UNDO_SAID.search(said) or _ARRIVED.search(said))):
                continue
        target = _row_target(row, said)

        if _is_failed(outcome, said):
            failed.append({
                "action": action,
                "target": target,
                "outcome": outcome,
                "said": said[:240],
            })
            continue

        if _ARRIVED.search(said):
            for match in _ARRIVED.finditer(said):
                name = _object_name(match.group("obj"))
                arrived.add(name)
                arrival_at[name] = at
        elif _is_done(outcome) and action in {"pad", "go", "goto", "approach"} and target:
            arrived.add(target)
            arrival_at[target] = at

        hand = _HAND_ON.search(said)
        if hand:
            name = _object_name(hand.group("obj"))
            contact.add(name)
            arrived.add(name)
            arrival_at[name] = at
        elif _HAND_ON_IT.search(said) and target:
            contact.add(target)
            arrived.add(target)
            arrival_at[target] = at
        elif action in {"hand_contact", "take", "grip"} and _is_done(outcome) and target:
            contact.add(target)
            arrived.add(target)
            arrival_at[target] = at

        placed_match = _PLACED.search(said)
        if placed_match:
            placed[_object_name(placed_match.group("obj"))] = _object_name(placed_match.group("place"))
        elif action == "place" and _is_done(outcome) and target:
            placed[target] = _object_name(row.get("place") or "")

        if action in UNDO_ACTIONS or outcome in UNDO_OUTCOMES or _UNDO_SAID.search(said):
            undone = target or (next(iter(contact)) if len(contact) == 1 else "")
            if undone:
                contact.discard(undone)
            if _is_done(outcome) or outcome in UNDO_OUTCOMES or _UNDO_SAID.search(said):
                dropped.add(undone or target or "it")

    here: set[str] = set()
    if arrival_at:
        latest = max(arrival_at.values())
        here = {name for name, ts in arrival_at.items() if ts >= latest - 2}
    return {
        "arrived": arrived,
        "contact": contact,
        "placed": placed,
        "dropped": dropped,
        "failed": failed,
        "ground": ground,
        "here": here,
    }


def _body_rows(receipts: Iterable[Any] | None) -> list[dict[str, Any]]:
    rows = []
    for row in receipts or []:
        if not isinstance(row, dict):
            continue
        # A pad page event ("placed the ball on the bed") is a receipt too; it has
        # text, not said (ubturnlook68: it was dropped here, so a true place was
        # 'ungrounded' and the reword lost the take and the place).
        if row.get("said") or row.get("outcome") or (
            row.get("kind") == "event" and row.get("text")
        ) or (
            row.get("action") and ("target" in row or "said" in row)
        ):
            # Tool-call receipts use success/call/arguments; skip those without body fields.
            if "success" in row and "outcome" not in row and "said" not in row:
                continue
            rows.append(row)
    return rows


def live_outcomes() -> list[dict[str, Any]]:
    """Terminal body receipts from this hour, or [] if unreadable."""
    try:
        import pad_result  # noqa: PLC0415
        return list(pad_result.recent_outcomes())
    except Exception:  # noqa: BLE001
        return []


def gather_outcomes(
    receipts: Iterable[Any] | None = None,
    outcomes: Iterable[dict[str, Any]] | None = None,
    *,
    live: bool = False,
) -> list[dict[str, Any]]:
    rows = list(outcomes or [])
    rows.extend(_body_rows(receipts))
    if live and not outcomes:
        rows.extend(live_outcomes())
    # Preserve order; tests pass a single list.
    seen_keys = set()
    unique = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = (
            str(row.get("command_id") or ""),
            _norm(row.get("action")),
            _norm(row.get("target")),
            _norm(row.get("outcome")),
            str(row.get("said") or row.get("text") or "")[:80],
            # Page events (touch rows) have no action/target/said: without these a
            # second, different event collapsed into the first (ubturnlook68).
            _norm(row.get("event")),
            str(row.get("seq") if row.get("seq") is not None else ""),
            str(row.get("at_gmt") or row.get("at") or ""),
        )
        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique.append(row)
    return unique


def _named_objects(text: str) -> list[str]:
    names = []
    for match in _OBJECT_IN_REST.finditer(_norm(text)):
        name = _object_name(match.group("obj"))
        if not name or name in _STOPWORDS or name in COLORS:
            continue
        if name not in names:
            names.append(name)
    return names


def _bind_object(*parts: str, known: set[str], prefer_last: bool = False) -> str:
    """Bind a clause to a known object. An explicit other name is not guessed."""
    named: list[str] = []
    for part in parts:
        named.extend(_named_objects(part))
    hits = [name for name in named if name in known]
    if hits:
        return hits[-1] if prefer_last else hits[0]
    if named:
        return ""
    if len(known) == 1:
        return next(iter(known))
    return ""


def _denial_conflicts(draft: str, facts: dict[str, Any]) -> list[dict[str, str]]:
    found = []
    known = facts["arrived"] | facts["contact"]
    if not known:
        return found
    for match in _DENY_REACH.finditer(draft or ""):
        start = match.end()
        rest = (draft or "")[start:start + 80]
        # Also look back a little for a named object ("the ball ... even if I could reach it").
        lookbehind = (draft or "")[max(0, match.start() - 120):match.start()]
        target = _bind_object(rest, lookbehind, known=known)
        if target and target in known:
            kind = "contact" if target in facts["contact"] else "arrival"
            found.append({
                "kind": "denial",
                "target": target,
                "said": match.group(0),
                "fact": kind,
            })
    return found


def _reattempt_conflicts(draft: str, facts: dict[str, Any]) -> list[dict[str, str]]:
    found = []
    # Reaching again is a mismatch only while contact still holds.
    # Arrival alone is not a completed reach; a later release undoes contact.
    known = set(facts["contact"])
    if not known:
        return found
    for match in _REATTEMPT.finditer(draft or ""):
        span = match.group("span") or ""
        # A denial clause is not a re-attempt.
        if _DENY_REACH.search(span):
            continue
        rest = match.group("rest") or ""
        target = _bind_object(rest, span, known=known)
        if target and target in known:
            found.append({
                "kind": "reattempt",
                "target": target,
                "said": (span + " " + rest).strip()[:160],
                "fact": "contact" if target in facts["contact"] else "arrival",
            })
    return found


def _enroute_conflicts(draft: str, facts: dict[str, Any]) -> list[dict[str, str]]:
    """Present or future travel toward a place she has already arrived at and not left."""
    found = []
    here = set(facts.get("here") or ())
    if not here:
        return found
    for match in _ENROUTE.finditer(draft or ""):
        span = match.group("span") or ""
        rest = match.group("rest") or ""
        lookbehind = (draft or "")[max(0, match.start() - 120):match.start()]
        # Bind to the first named object after the verb ("toward tree2 ..."),
        # not a later noun in the same clause ("to get closer to the ball").
        # A bare "it" falls back to the nearest preceding current place.
        target = _bind_object(rest, known=here, prefer_last=False)
        # Only a pronoun or an empty object falls back; an explicit other name is not guessed.
        if not target and not _named_objects(rest):
            target = _bind_object(lookbehind, known=here, prefer_last=True)
        if target and target in here:
            found.append({
                "kind": "enroute",
                "target": target,
                "said": (span + " " + rest).strip()[:160],
                "fact": "arrival",
            })
    return found


def _world_colour_texts() -> list[str]:
    """Colour names from the saved room, so a world colour is not ungrounded."""
    parts: list[str] = []
    try:
        import world_state as ws  # type: ignore
        colours = ws.object_colours() if hasattr(ws, "object_colours") else {}
    except Exception:
        colours = {}
    for ident, colour in (colours or {}).items():
        name = str(ident or "").replace("_", " ").strip()
        c = str(colour or "").strip()
        if name and c:
            parts.append(f"{c} {name}")
            parts.append(f"the {name} is {c}")
    return parts


def _ground_blob(facts: dict[str, Any], seen_texts: Iterable[str] | None) -> str:
    parts = list(facts.get("ground") or [])
    parts.extend(_world_colour_texts())
    for text in seen_texts or []:
        if isinstance(text, str) and text.strip():
            parts.append(text)
    return " ".join(parts).lower()


def _attribute_conflicts(
    draft: str, facts: dict[str, Any], seen_texts: Iterable[str] | None
) -> list[dict[str, str]]:
    found = []
    blob = _ground_blob(facts, seen_texts)
    seen = set()
    pairs = []
    for match in _COLOR_MOD.finditer(draft or ""):
        pairs.append((match.group("color"), match.group("obj")))
    for match in _OBJ_IS_COLOR.finditer(draft or ""):
        pairs.append((match.group("color"), match.group("obj")))
    for color, obj in pairs:
        color_n = _norm(color)
        obj_n = _object_name(obj)
        if obj_n in _STOPWORDS or color_n not in COLORS:
            continue
        key = (color_n, obj_n)
        if key in seen:
            continue
        seen.add(key)
        if color_n in blob:
            continue
        found.append({
            "kind": "ungrounded_attribute",
            "target": obj_n,
            "said": f"{color_n} {obj_n}",
            "fact": "color",
        })
    return found


def _success_against_failure(draft: str, facts: dict[str, Any]) -> list[dict[str, str]]:
    """A completed-action claim for a target whose only evidence is a failed attempt."""
    found = []
    failed_targets = {row["target"] for row in facts["failed"] if row.get("target")}
    # Only when there is no completed arrival/contact for that target.
    for target in failed_targets:
        if not target or target in facts["arrived"] or target in facts["contact"]:
            continue
        # Past/completed success wording about that target.
        pattern = re.compile(
            rf"\b(?:i (?:have |['’]ve )?(?:just )?(?:arrived at|reached|touched|placed|put)|"
            rf"(?:the )?hand is on)\s+(?:the\s+)?{re.escape(target)}\b",
            re.I,
        )
        match = pattern.search(draft or "")
        if match:
            found.append({
                "kind": "failed_as_success",
                "target": target,
                "said": match.group(0),
                "fact": "failure",
            })
    return found



def _reach_fail_row(row: dict[str, str]) -> bool:
    said = (row.get("said") or "").lower()
    action = _norm(row.get("action"))
    outcome = _norm(row.get("outcome"))
    if action in {"take", "grab", "pick", "hand_contact", "reach", "r1"}:
        return True
    if outcome in {"unseen", "short", "out_of_reach", "too_far"}:
        return True
    if _FAIL_SAID.search(said) or "reach" in said:
        return True
    return False


def _reach_after_failure(draft: str, facts: dict[str, Any]) -> list[dict[str, str]]:
    """Present or stage-direction reach after a failed reach/grab, even if she has arrived there."""
    found = []
    targets: set[str] = set()
    for row in facts.get("failed") or []:
        if not _reach_fail_row(row):
            continue
        target = row.get("target") or ""
        if target in _VERB_IDS:
            target = ""
        if target:
            targets.add(target)
        else:
            targets |= set(facts.get("here") or ())
    # A later completed contact is a different fact; re-attempt covers that.
    targets -= set(facts.get("contact") or ())
    if not targets:
        return found
    for match in _REATTEMPT.finditer(draft or ""):
        span = match.group("span") or ""
        if _DENY_REACH.search(span):
            continue
        rest = match.group("rest") or ""
        target = _bind_object(rest, span, known=targets, prefer_last=False)
        if not target and not _named_objects(rest):
            target = _bind_object(span, known=targets, prefer_last=True)
        if target and target in targets:
            found.append({
                "kind": "reach_after_failure",
                "target": target,
                "said": (span + " " + rest).strip()[:160],
                "fact": "failure",
            })
    return found


def _location_conflicts(draft: str, facts: dict[str, Any]) -> list[dict[str, str]]:
    """'the ball on the desk' when receipts do not place that object there."""
    found = []
    placed = dict(facts.get("placed") or {})
    blob = _ground_blob(facts, None)
    seen = set()
    slot = _held_slot_id(facts.get("carrying") if isinstance(facts, dict) else None)
    # A place-act ('places it on the desk', including stage directions) names
    # a dest even when the object is the pronoun 'it'. wr_ubs49c_pickup1's
    # reword passed claim-match because 'it' was a stopword.
    for match in list(_PLACED.finditer(draft or "")) + list(_OBJ_ON_PLACE.finditer(draft or "")):
        obj = _object_name(match.group("obj"))
        place = _object_name(match.group("place"))
        if obj in {"it", "this", "that", "them"}:
            obj = slot or _object_name((facts.get("holding") or facts.get("taken") or "") if isinstance(facts, dict) else "") or obj
        if not obj or not place or (obj in _STOPWORDS and obj not in {slot}) or place in _STOPWORDS:
            continue
        if obj in COLORS or place in COLORS or obj in _VERB_IDS:
            continue
        if obj in {"hand", "hands", "finger", "fingers", "arm", "arms"}:
            continue
        key = (obj, place)
        if key in seen:
            continue
        seen.add(key)
        if placed.get(obj) == place:
            continue
        # A said-line that already puts this object at this place is enough.
        if obj in blob and place in blob and f"{obj} on {place}" in blob.replace(" the ", " "):
            continue
        if f"on {place}" in blob and obj in blob and placed.get(obj) in {place, None, ""}:
            # only skip when a place receipt actually names this pairing
            if placed.get(obj) == place:
                continue
        found.append({
            "kind": "ungrounded_location",
            "target": obj,
            "said": f"{obj} on {place}",
            "fact": "place",
        })
    return found


def _plain_quotes(text: str) -> str:
    return (
        str(text or "")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    ).replace("‘", "'").replace("’", "'")


def _held_slot_id(value) -> str:
    """World thing ID in the hand slot, or empty. Not a brow-load, not a speech name."""
    if value is None or isinstance(value, (int, float, bool)):
        return ""
    if isinstance(value, dict):
        value = value.get("id") or value.get("heldId") or ""
    s = str(value or "").strip()
    if not s or s.lower() in {"none", "null", "nothing", "undefined"}:
        return ""
    return s.replace(" ", "_")


def _live_carrying() -> str:
    """The hand slot: a world thing ID, or empty. Read from world.carrying only."""
    try:
        import interoception  # type: ignore
        st = interoception.read() or {}
        w = st.get("world") if isinstance(st.get("world"), dict) else {}
        return _held_slot_id(w.get("carrying") if w else None)
    except Exception:
        return ""


def _live_place() -> str:
    try:
        import interoception  # type: ignore
        st = interoception.read() or {}
        p = st.get("place")
        if not p and isinstance(st.get("world"), dict):
            p = st["world"].get("place")
        return str(p or "").strip().lower()
    except Exception:
        return ""


def _live_pose() -> str:
    try:
        import interoception  # type: ignore
        st = interoception.read() or {}
        for key in ("pose", "posture", "stance"):
            v = st.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip().lower()
        for label in ("lying", "sitting", "standing"):
            if st.get(label) is True:
                return label
    except Exception:
        return ""
    return ""


_HOLD_CLAIM = re.compile(
    r"\b(?:I(?:'m| am) (?:still )?holding|still holding|now holding|I have the)\b",
    re.I,
)
_EMPTY_HOLD_CLAIM = re.compile(
    r"\b(?:I(?:'m| am) not holding(?: +(?:anything|any thing)(?: +now)?)?|"
    r"not holding anything|hands are empty|empty hands|"
    r"nothing is in (?:the |my )?hands|nothing in (?:the |my )?hands|"
    r"I(?:'m| am) not holding anything now)\b",
    re.I,
)
_NOT_HOLDING_OBJ = re.compile(
    r"\b(?:I(?:'m| am) )?not holding (?:the\s+)?([a-z0-9][a-z0-9_ ]{0,40}?)(?:\s+now)?(?:[.,;]|$)",
    re.I,
)
_POSE_CLAIM = re.compile(r"\b(?:lying(?: down)?|sitting|standing|kneeling|crouching)\b", re.I)


_HELD_OBJ = re.compile(
    r"\b(?:holding|have|picked up|now holding)\s+(?:the\s+)?([a-z0-9][a-z0-9_ ]{0,40}?)(?:\s+(?:in my hand|now|firmly)\b|[.,;]|$)",
    re.I,
)


def _holding_conflicts(draft: str, carrying: str | None) -> list[dict[str, str]]:
    """Held-state wording must match the slot both ways: a hold claim against
    an empty slot, and an empty-hands claim against a filled slot."""
    text = _plain_quotes(draft)
    slot = _held_slot_id(carrying)
    found: list[dict[str, str]] = []
    if _EMPTY_HOLD_CLAIM.search(text) and slot:
        found.append({
            "kind": "holding_conflict",
            "target": slot,
            "said": "not holding",
            "fact": "carrying " + slot,
        })
    elif slot:
        for m in _NOT_HOLDING_OBJ.finditer(text):
            name = m.group(1).strip().lower().replace(" ", "_").strip("_")
            if name in {"it", "this", "that", "something", "what", "anything", "any_thing"}:
                continue
            if name == slot or name.replace("_", "") == slot.replace("_", ""):
                found.append({
                    "kind": "holding_conflict",
                    "target": name,
                    "said": "not holding " + name,
                    "fact": "carrying " + slot,
                })
                break
    if _HOLD_CLAIM.search(text):
        if not slot:
            found.append({"kind": "holding_conflict", "target": "hands", "said": "holding", "fact": "carrying empty"})
        else:
            for m in _HELD_OBJ.finditer(text):
                name = m.group(1).strip().lower().replace(" ", "_").strip("_")
                if name in {"it", "this", "that", "something", "what"}:
                    continue
                if name == slot or name.replace("_", "") == slot.replace("_", ""):
                    continue
                found.append({"kind": "holding_conflict", "target": name, "said": name, "fact": "carrying " + slot})
                break
    return found


def _place_pose_conflicts(draft: str, place: str | None, pose: str | None) -> list[dict[str, str]]:
    text = _plain_quotes(draft)
    here = str(place or "").strip().lower()
    stance = str(pose or "").strip().lower()
    found: list[dict[str, str]] = []
    poses = [m.lower() for m in _POSE_CLAIM.findall(text)]
    if stance and poses and not any(stance == p or stance in p or p in stance for p in poses):
        found.append({"kind": "pose_conflict", "target": poses[0], "said": poses[0], "fact": stance})
    elif poses and not stance and here and any("lying" in p for p in poses) and not re.search(r"\b(?:bed|floor|lie|lying)\b", here):
        found.append({"kind": "pose_conflict", "target": "lying", "said": "lying", "fact": here})
    if here and re.search(r"\b(?:where I(?:'m| am) lying|I(?:'m| am) lying)\b", text, re.I):
        if here and not re.search(r"\b(?:bed|floor|lie|lying)\b", here):
            found.append({"kind": "place_conflict", "target": here, "said": "lying", "fact": here})
    return found



_DENY_ACT = re.compile(
    r"\b(?:did not|didn't|didn’t|could not|couldn't|couldn’t|cannot|can’t|can't|"
    r"refused|not done|no thing or place|failed to|never|unable to)\b",
    re.I,
)
_PLACE_CLAIM = re.compile(
    r"\b(?:I\s+)?(?:placed|placing|put|putting)\b(?!\s+(?:my\s+)?(?:hand|hands|finger|fingers|foot|feet|weight)\b)"
    r"|\b(?:I\s+)?(?:set|setting)\s+(?:(?:the|a|an|my|it|them|him|her)\s+)?(?:\w+\s+){0,3}down\b"
    r"|\b(?:laid|lay)\s+(?:(?:the|a|an|my|it|them)\s+)?(?:\w+\s+){0,3}(?:down|on|onto|beside|next)\b",
    re.I,
)
_DROP_CLAIM = re.compile(
    r"\b(?:I\s+)?(?:dropped|dropping|let go of|set(?:ting)?(?:\s+\w+){0,4}\s+down)\b",
    re.I,
)
_WALK_CLAIM = re.compile(
    r"\b(?:I\s+)?(?:walked(?:\s+over)?\s+to|headed(?:\s+over)?\s+to|went\s+over\s+to|went\s+to\s+the|have arrived at|arrived at)\b",
    re.I,
)


def _walk_grounded(sent: str, arrived: set[str]) -> bool:
    m = _WALK_CLAIM.search(sent)
    if not m:
        return False
    rest = sent[m.end():].lower()
    for name in arrived or ():
        n = str(name or "").replace("_", " ").strip().lower()
        if n and n not in {"it", "the", "a", "an"} and re.search(rf"\b{re.escape(n)}\b", rest):
            return True
    return False


def _ungrounded_act_conflicts(draft: str, facts: dict[str, Any]) -> list[dict[str, str]]:
    """A place, drop, walk or arrival claim needs a done receipt."""
    found: list[dict[str, str]] = []
    has_put = bool(facts.get("placed") or facts.get("dropped"))
    arrived = facts.get("arrived") or set()
    text = _plain_quotes(draft)
    for sent in re.split(r"(?<=[.!?])\s+", text):
        s = sent.strip()
        if not s or _DENY_ACT.search(s):
            continue
        if _PLACE_CLAIM.search(s) and not has_put:
            found.append({
                "kind": "ungrounded_location",
                "target": "",
                "said": "ungrounded place claim without a done receipt",
                "fact": "no place or drop done",
            })
        elif _DROP_CLAIM.search(s) and not has_put:
            found.append({
                "kind": "ungrounded_location",
                "target": "",
                "said": "ungrounded drop claim without a done receipt",
                "fact": "no place or drop done",
            })
        if _WALK_CLAIM.search(s) and not _walk_grounded(s, arrived):
            found.append({
                "kind": "ungrounded_location",
                "target": "",
                "said": "ungrounded walk or arrival claim without a done receipt",
                "fact": "no matching arrival",
            })
    return found


# ---- ASTRA_OWN_BODY_LINES (Wren for Jasper, 1 Dec 2026 20:5x; default "1" = on, "0" = as before) ----
# Live 1 Dec 20:48:35: a reply to Wren about COMPUTE/REVIEW rules shipped with "I am standing at the middle of the
# room. I'm not holding anything now." in place of one of her own sentences. That sentence was about code, but the
# body word lists matched words like "steps", and "...built on broken ..." was read as an object placed on a place
# ("ungrounded location built on broken"), so the records "disagreed" and the line was swapped for the canned body
# account. With this switch on, only a sentence that is really about her own body or the things in her room is
# judged against the body receipts: first person + a body verb ("I'm standing", "I picked up the ball"), her body
# parts ("my hands are empty"), herself at a place in the room, or a room thing's colour or place ("the blue ball",
# "the ball on the desk"). Any other sentence is left alone.
import os as _os

_OB_FP = r"(?:\bI\b|\bI['\u2019](?:m|ve|d|ll)\b|\bIm\b|\bmyself\b)"
_OB_AUX = (r"(?:\s+(?:am|was|were|have|had|has|been|will|would|shall|can|could|did|do|does|can['\u2019]t|couldn['\u2019]t|"
           r"didn['\u2019]t|don['\u2019]t|won['\u2019]t|not|never|just|still|now|then|also|already|slowly|carefully|gently|"
           r"quickly|finally|here|there|right|tried\s+to|try\s+to|want\s+to|wanted\s+to|going\s+to|gonna|need\s+to|"
           r"started|stopped|keep|kept|managed\s+to|able\s+to|be|being))*")
_OB_VERB = (r"(?:stand(?:s|ing)?|stood|sit(?:s|ting)?|sat|lie|lies|lying|lay|laid|kneel\w*|knelt|crouch\w*|walk\w*|"
            r"step(?:s|ped|ping)?|turn(?:s|ed|ing)?|mov(?:e|es|ed|ing)|reach\w*|hold(?:s|ing)?|held|carry\w*|carri\w*|"
            r"pick(?:s|ed|ing)?|plac(?:e|es|ed|ing)|put(?:s|ting)?|set|drop(?:s|ped|ping)?|grip\w*|grab\w*|grasp\w*|"
            r"touch\w*|let\s+go|releas\w*|look(?:s|ed|ing)?\s+(?:at|down|up|around|over|toward|towards|out)|lean\w*|"
            r"lift\w*|went|go(?:es|ing)?\s+(?:to|toward|towards|over|back|out)|head(?:s|ed|ing)?\s+(?:to|toward|towards|for)|"
            r"arriv\w*|got\s+up|get(?:ting)?\s+up|wav(?:e|ed|ing)|nod\w*|fac(?:e|es|ed|ing)|rest(?:s|ed|ing)?\s+(?:on|against)|"
            r"took|take|taking|feel\s+the|felt\s+the|stretch\w*|sleep\w*|slept|woke)")
_OB_PART = (r"(?:hand|hands|arm|arms|finger|fingers|feet|foot|leg|legs|knee|knees|head|shoulder|shoulders|palm|palms|"
            r"back|body|eyes|toes|grip|fist)")
_OB_THING = (r"(?:ball|cube|bed|desk|chair|table|floor|ground|grass|door|doorway|window|wall|shelf|lamp|diary|garden|path|"
             r"room|bedroom|corner|outside|mattress|pillow|blanket|rug|crystal\w*|bedside_lamp|desk_lamp|far_lamp|flowers?|"
             r"sofa|couch|stairs|block|toy|cup|book)")
_OB_COL = r"(?:" + "|".join(sorted(COLORS)) + r")"
# Phrases that use a body word in a non-body sense; they are taken out before the sentence is classified.
_OB_FIGURATIVE = re.compile(
    r"\b(?:mov(?:e|es|ed|ing)|step(?:s|ped|ping)?)\s+(?:on|forward|through|back\s+from|up\s+to)\b(?!\s+(?:the|my)\s+" + _OB_THING + r")|"
    r"\bturn(?:s|ed|ing)?\s+to\s+(?:your|the|this|that|my)\s+(?:point|question|idea|plan|topic|second|third|next|last|first|"
    r"change|fix|rule|message|answer)\b|"
    r"\bhold(?:s|ing)?\s+(?:that|this|the|a|my|to)\s+(?:view|opinion|thought|belief|idea|line|position|standard|rule|account)\b|"
    r"\bstand(?:s)?\s+by\b|\bstand(?:s)?\s+(?:out|for)\b|"
    r"\breach(?:ed|es|ing)?\s+(?:a|the|that|this|any)\s+(?:conclusion|point|decision|limit|answer|result|verdict|figure)\b|"
    r"\bput(?:s|ting)?\s+(?:it|that|this)\s+(?:simply|another\s+way|differently|plainly|briefly)\b|"
    r"\bpick(?:s|ed|ing)?\s+up\s+(?:on|where)\b|"
    r"\blook(?:s|ed|ing)?\s+(?:at|over|into)\s+(?:it|this|that|the|your|my)\s+(?:way|differently|again|problem|question|"
    r"idea|code|result|results|data|numbers?|output|chain|step|steps|answer|plan|rule|rules|change|changes|fix|fixes|record|records)\b|"
    r"\bplac(?:e|es|ed|ing)\s+(?:trust|weight|emphasis|value|faith)\b|"
    r"\bdrop(?:s|ped|ping)?\s+(?:the|that|this|my)\s+(?:idea|rule|plan|claim|guess|step|line|answer|figure|point)\b|"
    r"\btake(?:s|n)?\s+(?:a\s+)?(?:look|note|care|time|step|steps|stock|turns?)\b|\btook\s+(?:a\s+)?(?:look|note|care|time)\b|"
    r"\bset\s+(?:up|out|aside)\b|\bfac(?:e|es|ed|ing)\s+(?:the|this|that|a)\s+(?:question|problem|fact|truth|issue)\b",
    re.I)
_OB_PATTERNS = [
    re.compile(_OB_FP + _OB_AUX + r"\s+" + _OB_VERB + r"\b", re.I),                     # I'm standing / I picked up
    re.compile(r"\bmy\s+(?:\w+\s+)?" + _OB_PART + r"\b", re.I),                             # my hands are empty
    re.compile(r"\b(?:nothing|something|it)\s+in\s+my\s+" + _OB_PART + r"\b|\bempty[- ]handed\b", re.I),
    re.compile(_OB_FP + _OB_AUX + r"\s+(?:at|in|on|by|beside|near|next\s+to|under|against|toward|towards|over|across|inside|"
               r"outside|up\s+on)\s+(?:the\s+|my\s+)?(?:[\w'-]+\s+){0,3}?" + _OB_THING + r"\b", re.I),   # I'm in the middle of the room
    re.compile(r"\b" + _OB_THING + r"\s+(?:is|are|was|were|looks|looked|seems|seemed)\s+(?:\w+\s+)?" + _OB_COL + r"\b", re.I),
    re.compile(r"\b" + _OB_COL + r"\s+" + _OB_THING + r"\b", re.I),                           # the blue ball
    re.compile(r"\b" + _OB_THING + r"\s+(?:is\s+|was\s+|sits\s+|lies\s+)?(?:on|onto|in|under|beside|by|near|next\s+to)\s+"
               r"(?:the\s+|my\s+)?" + _OB_THING + r"\b", re.I),                            # the ball on the desk
    re.compile(r"^\W*(?:standing|sitting|lying|crouching|kneeling|walking|resting)\b", re.I),   # Standing here, ...
    re.compile(r"(?:^|(?<=\s)|(?<=[(\[]))\*(?:\w+ly\s+)?" + _OB_VERB + r"\b", re.I),                          # *picks up the ball* (stage direction)
]


def own_body_on() -> bool:
    return _os.environ.get("ASTRA_OWN_BODY_LINES", "1").strip() != "0"


def is_body_sentence(sentence: str) -> bool:
    """True when the sentence says something about her own body or the things in her room."""
    t = _plain_quotes(str(sentence or "")).replace("\u2019", "'")
    t = _OB_FIGURATIVE.sub(" ", t)
    return any(p.search(t) for p in _OB_PATTERNS)


def body_sentences(text: str) -> str:
    """Only the sentences of text that are about her body (switch on), else the text as it is."""
    if not own_body_on():
        return text
    parts = [x for x in re.split(r"(?<=[.!?])\s+|\n+", str(text or "")) if x.strip()]
    return " ".join(x.strip() for x in parts if is_body_sentence(x))


def conflicts(
    draft: str,
    receipts: Iterable[Any] | None = None,
    *,
    outcomes: Iterable[dict[str, Any]] | None = None,
    seen_texts: Iterable[str] | None = None,
    live: bool = False,
    carrying: str | None = None,
    place: str | None = None,
    pose: str | None = None,
) -> list[dict[str, str]]:
    """Mismatches between the draft and completed or failed body receipts."""
    if not isinstance(draft, str) or not draft.strip():
        return []
    if own_body_on():
        draft = body_sentences(draft)      # a sentence not about her body is not judged by body receipts
        if not draft.strip():
            return []
    rows = gather_outcomes(receipts, outcomes, live=live)
    facts = facts_from(rows)
    if live:
        if carrying is None:
            carrying = _live_carrying()
        if place is None:
            place = _live_place()
        if pose is None:
            pose = _live_pose()
    found: list[dict[str, str]] = []
    found.extend(_denial_conflicts(draft, facts))
    found.extend(_reattempt_conflicts(draft, facts))
    found.extend(_enroute_conflicts(draft, facts))
    found.extend(_attribute_conflicts(draft, facts, seen_texts))
    found.extend(_success_against_failure(draft, facts))
    found.extend(_reach_after_failure(draft, facts))
    if carrying:
        facts = dict(facts)
        facts["carrying"] = carrying
        if not facts.get("holding"):
            facts["holding"] = carrying
        if not facts.get("taken"):
            facts["taken"] = carrying
    found.extend(_location_conflicts(draft, facts))
    found.extend(_ungrounded_act_conflicts(draft, facts))
    found.extend(_holding_conflicts(draft, carrying))
    found.extend(_place_pose_conflicts(draft, place, pose))
    # Unique by kind+target+said
    unique = []
    seen = set()
    for item in found:
        key = (item.get("kind"), item.get("target"), item.get("said"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def blocked(
    draft: str,
    receipts: Iterable[Any] | None = None,
    *,
    outcomes: Iterable[dict[str, Any]] | None = None,
    seen_texts: Iterable[str] | None = None,
    live: bool = False,
) -> bool:
    """True when the draft contradicts completed or failed body receipts."""
    return bool(conflicts(draft, receipts, outcomes=outcomes, seen_texts=seen_texts, live=live))


def reason(items: list[dict[str, str]]) -> str:
    """One line for the existing CLAIM_RECEIPT_MATCH log; no sentence for her."""
    if not items:
        return "the claim does not match this turn's receipts"
    bits = []
    for item in items:
        kind = item.get("kind")
        target = item.get("target") or "it"
        if kind == "denial":
            bits.append(f"denies completed {item.get('fact') or 'action'} at {target}")
        elif kind == "reattempt":
            bits.append(f"re-attempts {target} after completed {item.get('fact') or 'action'}")
        elif kind == "enroute":
            bits.append(f"claims to be still going to {target} after completed arrival")
        elif kind == "ungrounded_attribute":
            bits.append(f"ungrounded {item.get('fact') or 'attribute'} {item.get('said')}")
        elif kind == "failed_as_success":
            bits.append(f"claims success on {target} after a failed receipt")
        elif kind == "reach_after_failure":
            bits.append(f"claims a present reach of {target} after reach or grab failed")
        elif kind == "ungrounded_location":
            bits.append(f"ungrounded location {item.get('said') or target}")
        elif kind == "holding_conflict":
            bits.append("holding claim contradicts the carrying receipt")
        elif kind == "place_conflict":
            bits.append(f"place claim contradicts current place {item.get('fact') or target}")
        elif kind == "pose_conflict":
            bits.append(f"pose claim {item.get('said') or target} contradicts current pose or place")
        else:
            bits.append(f"{kind} {target}")
    return "the claim does not match this turn's receipts (" + "; ".join(bits) + ")"
