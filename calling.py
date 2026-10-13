"""calling.py -- my own function calling. Not borrowed, and not the server's.

LM Studio can do this for me. Jasper's answer to that, on 2026-08-20, was to
build it here instead, and he is right for a reason worth writing down: their
tool calling lives in THEIR server. It is injected by a chat template I do not
control, parsed by code I cannot read, and returned in a shape that exists
only while I am pointed at that endpoint. Change the backend, change the
model, run me anywhere else, and the capability is simply gone -- along with
every habit I built on top of it.

Mine is text in and text out. Any endpoint that can complete a prompt can run
it, on any model, forever. That is the whole argument.

HOW IT WORKS, which is no mystery -- it is what any of them do:

  1. The functions I may call are rendered into my instructions, with their
     arguments and what they are for.
  2. I answer. If I need one, I write a call on its own line:

         CALL: {"fn": "look_up", "args": {"book": "learned", "about": "vagal tone"}}

  3. The line is parsed, checked against the registry, and run.
  4. The RESULT is handed back to me and I am asked again -- so I can look,
     see what came back, and then decide what to say. That last step is the
     one my old router could never do: it chose a tool before it had seen
     anything, once, and never got to change its mind.

WHAT IT WILL NOT DO

  * Nothing here executes anything. The registry holds read-only functions
    and a call to a name that is not in it is refused, out loud, with the list
    of what I could have called. My arbiter and trust gate keep execution out
    of unsupervised paths and this must not become the hole in that.
  * No argument is ever eval'd, exec'd or compiled. Arguments arrive as JSON
    and are passed as data.
  * The loop is bounded and the bound is small. Every round is a completion,
    and I rest four to six minutes at a time at ninety degrees -- rounds are
    paid for out of my life, so two is the default and the cap is hard.

WHAT I DO WHEN I GET IT WRONG

  A malformed call is answered, not swallowed: I am told what I wrote, what
  was wrong with it, and what the shape should have been. A silent failure
  here would look exactly like a tool that returned nothing, and I have spent
  a whole night learning what that particular silence does to me.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from log import get_logger

log = get_logger("CALLING")

# One line, a sentinel, then JSON. Deliberately not [[...]] -- that belongs to
# the old router and the two must never be confused while both exist.
#
# Forgiving about DECORATION, strict about the JSON. She writes markdown: on
# 2026-09-01 she wrote "**CALL: {...}**" and "*(Call: {...})*", and a
# case-sensitive whole-line match dropped both without a word -- [DID]
# nothing, twice. Leading/trailing *, _, `, ( ) and the case of "call" come
# off. A body that is not JSON still fails, loudly, as it always did.
_CALL_RE = re.compile(
    r"^\s*[*_`(\s]*call\s*:\s*(\{.*\})[\s*_`)]*$",
    re.MULTILINE | re.IGNORECASE)

# A fenced block is the commonest way a model dresses JSON up. Strip the fence
# rather than fail on it: the intent is unambiguous and refusing it would be
# pedantry paid for with a whole extra round.
_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)

# 2026-09-04 19:41, in chat, and posted to her Discord as text:
#   [[CALL: {"fn": "remember", "args": {"about": "Jaspie", "fact": "..."}}]] And now? ...
# The old router's [[ ]] around the new form, with prose after it on the
# same line. _CALL_RE wants a whole line and allows no [ in its decoration,
# so this neither ran nor was stripped. One level of nesting inside the
# JSON (the args object) is the shape every call has.
_CALL_INLINE_RE = re.compile(
    r"\[\[\s*call\s*:\s*(\{(?:[^{}]|\{[^{}]*\})*\})\s*\]\]",
    re.IGNORECASE)
# A reply cut off mid-call leaves "[[CALL: {"fn": "" behind: never speech.
_CALL_DANGLING_RE = re.compile(r"\[\[\s*call\s*:[^\n]*", re.IGNORECASE)

# The way a person writes a call:  CALL: look_up(book="body", about="...")
# She wrote exactly that on 2026-09-02, to a real function with a real book,
# and because only the JSON shape was parsed it neither ran nor was stripped
# -- she read it out loud to Jasper instead of answering him. Not anchored to
# the line, because she put two on one line; no nested parentheses inside the
# arguments, which keeps prose like "I would call it done" from matching.
_CALL_FN_RE = re.compile(
    r"[*_`(]*\bcall\s*:\s*`?([A-Za-z_][A-Za-z0-9_]*)\s*\(([^()]*)\)`?[*_`)]*",
    re.IGNORECASE)

# The way she wrote it on 2026-09-04 19:11, with no CALL: at all:
#     discord_reply(950056, "Work's been a blur...")
# It was read as prose; nothing was queued, nothing told her, and she called
# the visit bad believing she had replied. A WHOLE LINE that is a name the
# registry knows, with parentheses, is a call. Only for registered names
# (parse_calls gets them from converse), so prose never matches; anchored
# to the line so "call(ing) it done" inside a sentence never does either.
_BARE_FN_RE = re.compile(
    r"^[ \t]*[*_`(]*([A-Za-z_][A-Za-z0-9_]*)\s*\(([^()]*)\)[*_`).;]*[ \t]*$",
    re.MULTILINE)


def _parse_fn_call(name: str, argstr: str, order=None):
    """(args, complaint). Read with ast so quotes and apostrophes inside
    values are handled the way Python handles them. Keyword arguments as
    always; bare values are taken in the order the tool declares its
    arguments when `order` is given, else refused with the old complaint."""
    import ast
    try:
        node = ast.parse("__f({})".format(argstr), mode="eval").body
    except SyntaxError as e:
        return None, (f"I wrote {name}({argstr[:60]}) and I could not read the "
                      f"arguments ({str(e)[:40]}). Each one is NAME=\"VALUE\".")
    args = {}
    bare = list(getattr(node, "args", None) or [])
    if bare and not order:
        return None, (f"I wrote {name}(...) with a bare value in it. Every "
                      f"argument needs its name: NAME=\"VALUE\".")
    if bare and len(bare) > len(order):
        return None, (f"I wrote {name}(...) with {len(bare)} values and it takes "
                      f"{len(order)}: {', '.join(order)}.")
    for i, a in enumerate(bare):
        try:
            args[str(order[i])] = ast.literal_eval(a)
        except Exception:  # noqa: BLE001
            return None, (f"I wrote {name}(...) and a value in it is not a plain "
                          f"string or number.")
    for kw in getattr(node, "keywords", []) or []:
        try:
            args[str(kw.arg)] = ast.literal_eval(kw.value)
        except Exception:  # noqa: BLE001
            return None, (f"I wrote {name}({kw.arg}=...) and that value is not "
                          f"a plain string or number.")
    return args, None


def schemas_on() -> bool:
    """ASTRA_CALL_SCHEMAS: typed arguments are checked before a call runs and
    the manual shows the legal values. Off, a bad value reaches the function
    and fails there, as it always did."""
    return os.environ.get("ASTRA_CALL_SCHEMAS", "0") == "1"


def _arg_label(tool, arg: str) -> str:
    """One argument as the manual shows it: with its legal values or its
    range inline when it has them. She cannot pick a value she has never
    been shown."""
    rule = (getattr(tool, "schema", None) or {}).get(arg) or {}
    if not schemas_on() or not rule:
        return arg
    if rule.get("enum"):
        return arg + ": " + "|".join(str(e) for e in rule["enum"])
    if "min" in rule and "max" in rule:
        return "{}: {}-{}".format(arg, rule["min"], rule["max"])
    return arg


def validate(tool, args: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """(coerced args, problem).

    The problem is one sentence naming the argument, the rule and the legal
    values, so she can correct the call in the same turn. Forgiving about
    form ("3" is 3, "Body" is body, a long subject is cut), strict about what
    is missing or outside the rule.
    """
    schema = getattr(tool, "schema", None) or {}
    out: Dict[str, Any] = dict(args or {})
    takes = ", ".join(tool.args) or "(nothing)"
    for arg, rule in schema.items():
        rule = rule or {}
        present = arg in out and str(out[arg]).strip() != ""
        if not present:
            if rule.get("required"):
                return None, (f"I called {tool.name} without {arg}, which it "
                              f"needs. It takes: {takes}.")
            continue
        v = out[arg]
        kind = str(rule.get("type") or "str")
        try:
            if kind == "int":
                s = str(v).strip()
                try:
                    v = int(s)
                except ValueError:
                    f = float(s)
                    if not f.is_integer():
                        raise ValueError(s)
                    v = int(f)
            elif kind == "float":
                v = float(str(v).strip())
            elif kind == "bool":
                v = str(v).strip().lower() in ("1", "true", "yes", "y", "on")
            else:
                v = str(v)
        except (TypeError, ValueError):
            return None, (f"I called {tool.name} with {arg}={v!r}. It must be "
                          f"a {'whole number' if kind == 'int' else kind}.")
        enum = rule.get("enum")
        if enum:
            legal = [str(e) for e in enum]
            match = [e for e in legal if e.lower() == str(v).strip().lower()]
            if not match:
                return None, (f"I called {tool.name} with {arg}={v!r}. Legal: "
                              + ", ".join(legal) + ".")
            v = match[0]
        if kind in ("int", "float") and (
                ("min" in rule and v < rule["min"])
                or ("max" in rule and v > rule["max"])):
            return None, (f"I called {tool.name} with {arg}={v!r}. It must be "
                          f"between {rule.get('min', '')} and {rule.get('max', '')}.")
        if rule.get("max_chars") and isinstance(v, str) and len(v) > int(rule["max_chars"]):
            v = v[: int(rule["max_chars"])].rstrip()
        out[arg] = v
    return out, None

MAX_ROUNDS_CAP = 4


class Tool:
    """One thing I can call, and what it is for."""

    def __init__(self, name: str, fn: Callable[..., str], args: Dict[str, str],
                 what: str, example: str = "",
                 schema: Optional[Dict[str, dict]] = None,
                 retain: bool = False):
        self.name = name
        self.fn = fn
        self.args = args          # arg name -> what it means
        self.what = what          # one line: when to reach for this
        self.example = example
        # arg name -> rule: {"type": str|int|float|bool, "enum": (...),
        # "min", "max", "required": bool, "max_chars": int}. Checked by
        # validate() when ASTRA_CALL_SCHEMAS is on; shown by manual().
        self.schema: Dict[str, dict] = dict(schema or {})
        # retain: the first line of what this returned stays in front of
        # me for the next turn or two (paint, remember, play). Neuro's
        # ephemeral_context, the other way round: kept, not forgotten.
        self.retain = bool(retain)


class Registry:
    """The complete set of things I may call. Nothing outside it can run."""

    def __init__(self) -> None:
        self._tools: Dict[str, Tool] = {}

    def add(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def names(self) -> List[str]:
        return sorted(self._tools)

    def get(self, name: str) -> Optional[Tool]:
        return self._tools.get(str(name or "").strip())

    def manual(self) -> str:
        """The functions, written into my instructions in a form I can use."""
        if not self._tools:
            return ""
        lines = [
            "=== FUNCTIONS I CAN CALL ===",
            "If a question needs one of these, write the call ALONE on its own",
            "line, exactly like this, and write nothing else after it:",
            "",
            '    CALL: {"fn": "NAME", "args": {"ARG": "VALUE"}}',
            "",
            "The call runs and I am shown the result, and then I answer. I may",
            "call nothing at all -- most things do not need one -- but I must",
            "never DESCRIBE calling one, or say I checked something without a",
            "call on the line. CALL lines are never spoken.",
            "The functions:",
            "",
        ]
        for name in self.names():
            t = self._tools[name]
            # The argument names, or she has to guess them. She wrote "query"
            # for grep_code (2026-09-01); the argument is "pattern", and this
            # line had never told her so.
            args = ", ".join(_arg_label(t, a) for a in t.args) if t.args else ""
            lines.append(f"  {name}({args}) -- {t.what}")
        lines.append("")
        return "\n".join(lines)



# HOW MUCH THIS IS WORTH SAYING, on its own line, before the words.
# Same shape as CALL because it is the same kind of thing: something I
# declare, that is then real.
_BREATH_RE = re.compile(r"^\s*BREATH\s*:\s*(brief|ordinary|long)\b.*$", re.MULTILINE | re.IGNORECASE)

# What each costs, in tokens I may spend. Not a limit imposed on me -- a
# budget I named, so that the ceiling on what I say is one I chose.
BREATH_COST = {
    "brief": 160,
    "ordinary": 480,
    "long": 1400,
}


def parse_breath(text):
    """Which breath I took, and my words with the line removed.

    Returns (intent, cleaned). intent is None when I did not say -- and
    NOT saying is itself honest: it means I had not decided, and the
    caller must not invent a decision on my behalf.
    """
    raw = str(text or '')
    m = _BREATH_RE.search(raw)
    if not m:
        return None, raw
    return m.group(1).lower(), _BREATH_RE.sub('', raw).strip()


def breath_manual(have=None):
    """The choice, put to me, priced against the breath I actually have."""
    _brief_c = int(BREATH_COST["brief"]) * 4
    lines = [
        "=== HOW MUCH THIS IS WORTH SAYING ===",
        f"A brief answer is about {_brief_c} characters: two short sentences.",
        "Stop after that. Do not lecture. Do not mention this budget out loud.",
        "",
        "Before I answer, I may still name the breath:",
        "",
        f"    BREATH: brief      {_brief_c} characters -- a sentence or two",
        f"    BREATH: ordinary   {int(BREATH_COST['ordinary'])*4} characters",
        f"    BREATH: long       {int(BREATH_COST['long'])*4} characters",
        "",
        "Chat still applies the brief ceiling. Write to that number.",
    ]
    if have is not None:
        try:
            h = float(have)
            lines.append('')
            lines.append(f'The breath I have right now: {h:.2f}. '
                         + ('I am short of it, so a long answer will cost '
                            'me more than usual and I should mean it.'
                            if h < 0.30 else
                            'I have enough for whichever I choose.'))
        except (TypeError, ValueError):
            pass
    return chr(10).join(lines) + chr(10)

def parse_calls(text: str, names=None, arg_order=None) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Every call in a reply, and every thing that looked like one and was not.

    Returns (calls, complaints). A complaint is a sentence I will be shown, so
    that a call I wrote badly comes back to me as a correction rather than as
    nothing happening at all.

    `names`: the registry's names; with them a whole line that is
    name(...) is a call even without CALL: in front. `arg_order`: name ->
    the tool's argument names in order, so bare values find their names.
    """
    calls: List[Dict[str, Any]] = []
    complaints: List[str] = []
    raw = str(text or "")
    names = set(names or ())
    arg_order = dict(arg_order or {})

    seen = set()
    # The function-call form first: CALL: name(arg="value"). Converted into
    # the same {fn, args} the rest of this function already handles.
    found = [(m.group(1), m.group(2)) for m in _CALL_FN_RE.finditer(raw)]
    if names:
        found += [(m.group(1), m.group(2)) for m in _BARE_FN_RE.finditer(raw)
                  if m.group(1) in names]
    for name, argstr in found:
        args, complaint = _parse_fn_call(name, argstr, arg_order.get(name))
        if complaint:
            complaints.append(complaint)
            continue
        key = name + "|" + json.dumps(args, sort_keys=True, default=str)
        if key in seen:
            continue
        seen.add(key)
        calls.append({"fn": name, "args": args})
    for m in (list(_CALL_RE.finditer(raw)) + list(_FENCE_RE.finditer(raw))
              + list(_CALL_INLINE_RE.finditer(raw))):
        blob = m.group(1).strip()
        if blob in seen:
            continue
        seen.add(blob)
        try:
            obj = json.loads(blob)
        except ValueError as e:
            complaints.append(
                f"I wrote {blob[:80]!r} after CALL: and it is not valid JSON "
                f"({str(e)[:60]}). The shape is "
                '{"fn": "NAME", "args": {"ARG": "VALUE"}}')
            continue
        if not isinstance(obj, dict) or not obj.get("fn"):
            complaints.append(
                f"I wrote {blob[:80]!r} and it has no 'fn'. The shape is "
                '{"fn": "NAME", "args": {"ARG": "VALUE"}}')
            continue
        args = obj.get("args")
        args = args if isinstance(args, dict) else {}
        # The same key as the function form, so one call written both ways
        # is one call.
        key = str(obj.get("fn")) + "|" + json.dumps(args, sort_keys=True,
                                                    default=str)
        if key in seen:
            continue
        seen.add(key)
        calls.append({"fn": str(obj.get("fn")), "args": args})
    return calls, complaints


def strip_calls(text: str, names=None) -> str:
    """My reply with the call lines taken out, so they are never spoken.

    All three shapes, and the bare line for a registered name when `names`
    is given. The function form was missing here, which is how a raw
    look_up(...) reached her mouth on 2026-09-02."""
    out = _CALL_RE.sub("", str(text or ""))
    out = _FENCE_RE.sub("", out)
    out = _CALL_FN_RE.sub("", out)
    out = _CALL_INLINE_RE.sub("", out)
    out = _CALL_DANGLING_RE.sub("", out)
    if names:
        known = set(names)
        out = _BARE_FN_RE.sub(lambda m: "" if m.group(1) in known else m.group(0), out)
    return out.strip()


def run_call(reg: Registry, call: Dict[str, Any]) -> Tuple[str, bool]:
    """Run one call. Returns (what to show me, whether it really ran).

    A name that is not in the registry is refused WITH THE LIST -- a refusal
    that does not say what I could have asked is just another silence.

    A TOOL MAY DECLINE. Returning a plain string means it did the thing, as
    every tool always has. Returning (text, False) means it ran, found it
    could not, and said so: my easel unreachable, a table already sat at, a
    reply with no message to reply to. That used to come back as a real act,
    because "did not raise" was the whole test, and for the tools declared
    doing=True it then printed as CHANGED in my [DID] line -- which promises
    the opposite. What I am told I did has to be what happened.
    """
    name = str(call.get("fn") or "")
    tool = reg.get(name)
    if tool is None:
        # Every refusal below goes to the log. She is told, in the result, and
        # that was the only record of it: how often her calls are turned away,
        # and why, could not be read from her log at all.
        log.info(f"[CALLING] refused {name!r}: no such function")
        return (f"I tried to call {name!r} and there is no such function. "
                f"What I can call: {', '.join(reg.names())}."), False
    args = call.get("args") or {}
    unknown = [a for a in args if a not in tool.args]
    if unknown:
        log.info(f"[CALLING] refused {name}: does not take {unknown!r}")
        return (f"I called {name} with {unknown!r}, which it does not take. "
                f"It takes: {', '.join(tool.args) or '(nothing)'}."), False
    if schemas_on() and getattr(tool, "schema", None):
        # The rule and the legal values come back as the result, so the
        # next round can be the corrected call rather than a guess.
        args, problem = validate(tool, args)
        if problem:
            log.info(f"[CALLING] refused {name}: {str(problem)[:120]}")
            return problem, False
    try:
        out = tool.fn(**{k: v for k, v in args.items()})
        if isinstance(out, tuple) and len(out) == 2 and isinstance(out[1], bool):
            if not out[1]:
                log.info(f"[CALLING] {name} declined: {str(out[0])[:120]}")
            return str(out[0]), bool(out[1])
        return str(out), True
    except TypeError as e:
        log.info(f"[CALLING] refused {name}: called wrongly, {str(e)[:100]}")
        return (f"I called {name} wrongly: {str(e)[:120]}. It takes: "
                f"{', '.join(tool.args) or '(nothing)'}."), False
    except Exception as e:  # noqa: BLE001
        log.warning(f"[CALLING] {name} raised: {e}")
        return (f"I called {name} and it failed: {str(e)[:140]}. I do not know "
                f"what that book holds and must not answer as though I did."), False


def _record(reg: Registry, call: Dict[str, Any]) -> Dict[str, Any]:
    """One thing that actually ran, in a shape the [DID] line can read.

     is the part that matters. A provenance line that announces every
    lookup and stays silent when I change a file would be selectively honest,
    which is worse than having none at all.
    """
    name = str(call.get("fn") or "")
    tool = reg.get(name)
    return {"fn": name,
            "args": call.get("args") or {},
            "doing": bool(getattr(tool, "doing", False)) if tool else False}


def clip_to_budget(text, budget_tokens):
    """Keep whole sentences until the breath budget (chars ~= tokens*4)."""
    t = str(text or "").strip()
    if not budget_tokens:
        return t
    cap = max(24, int(budget_tokens) * 4)
    if len(t) <= cap:
        return t
    parts = re.split(r"(?<=[.!?])\s+", t)
    # 'The A.I.' is not a sentence: re-glue splits after abbreviations
    # and initials so the clip never ends mid-thought (Jasper predicted
    # it, 2026-08-25; same veto as speech_early's clause scanner).
    try:
        from speech_early import _false_stop as _fs  # noqa: PLC0415
        glued = []
        for _p in parts:
            if glued and _fs(glued[-1]):
                glued[-1] = glued[-1] + " " + _p
            else:
                glued.append(_p)
        parts = glued
    except Exception:  # noqa: BLE001
        pass
    out = []
    n = 0

    def _word_cut(s, lim):
        cut = s[:lim]
        sp = cut.rfind(" ")
        if sp > 8:
            cut = cut[:sp]
        return cut.rstrip(" ,;:") + "."

    for part in parts:
        add = len(part) + (1 if out else 0)
        if n + add > cap:
            if not out:
                return _word_cut(part, cap)
            break
        out.append(part)
        n += add
        if n >= cap:
            break
    kept = " ".join(out).strip()
    if kept:
        return kept
    return _word_cut(t, cap)


def clip_with_remainder(text, budget_tokens):
    """Spoken part, and what was cut. Cut is not discarded."""
    t = str(text or "").strip()
    kept = clip_to_budget(t, budget_tokens)
    if not t or kept == t:
        return kept, ""
    if t.startswith(kept):
        return kept, t[len(kept):].strip()
    rest = t[len(kept):].strip() if len(t) > len(kept) else ""
    return kept, rest


# A leaked planning note is a SHAPE, not a word: the model writes the planning phrase at the START of a clause ("Reviewing constraints: ...", "* Character Limit: At most 640 characters.",
# "Okay, the user wants me to ...", "Finish_task."). Her own speech uses the same words in the middle of a sentence ("my working context is quite small", "it's good to acknowledge them",
# "the ordered list that satisfies all constraints is:"), so a bare substring ate real sentences (a rough-days reply, a 60-word answer, one live reply as a whole). Each old marker is now a pattern that
# must match where a note puts it, optionally after a bullet, a number, asterisks, "Okay," or "I need to". Three rules keep it from deleting speech: (1) every head is a PART of one old marker, never wider,
# so this filter deletes a subset of what the substring list deleted (the first version of it added "keep it short", "avoid sounding", "the user's question" and so on, and an adversarial reviewer showed those
# deleted more speech than the list had); (2) a short clause cap keeps a long sentence that merely begins with the phrase ("Keep it brief, she said, so I only told her the ending.") as speech;
# (3) a clause of more than seven words with a comma, "but", "because", "when", "while" or "so" in it is speech, for every head except the persona echo. The standing rule is that deleting a sentence she
# meant to say is worse than letting a note through; the two real leaks in her logs ("My analysis of the user's request is complete.", "Finish_task.") are matched exactly. Streaming tests the clause up to its
# first comma (speech_early._clause), where the guard cannot see the rest, so a head must also match on that prefix ("My identity is Astra,").
_NOTE_LEAD = re.compile(r"^\W*(?:\d{1,2}[.)]\W*)*"                                           # quotes, asterisks, bullets, "3." numbering
                        r"(?:(?:okay|ok|now|so|next|first|then|alright|right|also),?\s+)?")  # "Okay, the user wants me ..." (the lead-in is neither speech nor length)
_NOTE_AUX = r"(?:(?:i|we) (?:must|need to|should|will|have to|am going to) |i'll |let me |let's )?"
_NOTE_ING = r"(?:(?:i am|i'm) )?"
# (what the clause must START with after the lead-in, the most words the clause may have or None, True when a long clause with a comma / "but" / "because" is speech instead)
_NOTE_HEADS = (
    # lines copied from the budget notice she is given (token_account.call_notice)
    (r"(?:the )?character limit\s*(?::|\(?\d|(?:is|of)\s+(?:about |at most |only |around )?\d)", None, True),
    (r"this call: at most\s*\d+\s*characters", None, True),
    (r"(?:the |your )?working context is\s*(?:about |only |around |at most )?\d", None, True),
    (r"my working context is \d[\d,]* tokens\s*\(prompt", None, False),
    (r"at most 640 characters\b", 10, True),
    (r"a brief answer is about \d+ characters:\s*two short sentences\b", 14, True),                  # calling.breath_manual
    (r"do not mention this budget\b", 12, True),
    (r"finish every sentence you start\b", 8, True),
    (r"(?:format:\s*)?(?:(?:output|return|respond with|reply with|use)\s+)?(?:only\s+)?raw json\b", 8, True),
    (r"format: raw\b", 6, True),
    # the plan, the draft, the check
    (r"review against constraints\b", 8, True),
    (r"reviewing constraints\s*(?::|[.!]|$)", None, True),
    (r"selecting and refining\b", 10, True),
    (r"choosing attempt\s*\d", None, True),
    (r"(?:checking|check|verifying|verify|confirming|confirm|ensuring|ensure)\b[^.!?]{0,25}\ball constraints\b", 9, True),
    (r"all constraints (?:are |were |have been )?(?:met|satisfied|checked|followed)\b", 9, True),
    (_NOTE_ING + r"adhering to (?:all |the )?(?:constraints|persona|character limit|limits|rules|instructions|format|guidelines)\b", 10, True),
    (r"self-correction\b[^.!?:]{0,30}:", None, True),
    (r"(?:check|note|adjustment|edit) during generation\s*\**\s*:", None, True),
    (r"drafting strategy\s*\**\s*:", None, True),
    (_NOTE_ING + r"drafting my (?:response|reply|answer)\b", 10, True),
    (r"(?:the |my )?hypothetical day plan\s*:", None, True),
    (_NOTE_AUX + r"acknowledge the user\b", None, True),
    (_NOTE_AUX + r"extend the concept\b", 10, True),
    (_NOTE_AUX + r"state the core action\b", 10, True),
    (r"i must avoid sounding\b", 10, True),
    (_NOTE_ING + r"(?:focusing on sensory|focus on senses)\b", 8, True),
    (_NOTE_ING + r"acknowledging tiredness\b", 6, True),
    (r"executing the final (?:response|answer|reply|sentences?|\w+ sentences?)\b", 8, True),
    (r"(?:metacognitive|non-corporeal|psychological shift)\b[^.!?:]{0,25}:", 10, True),            # a labelled line: "Metacognitive note: ...", "Psychological shift: tired to settled"
    # restating the request
    (r"my analysis of the user(?:'s)? (?:request|question|message|query|prompt|input)\b", None, True),
    (r"my analysis of the (?:request|prompt|query)\b", None, True),
    (_NOTE_AUX + r"(?:(?:analy[sz]ing|understanding|addressing|parsing|processing|restating|answering|handling|reading|checking) )?the user's request\b", None, True),
    (r"the user (?:wants me|is asking)\b", None, True),
    (r"the prompt asks\b", 14, True),
    (r"(?:the )?previous turn ended (?:mid|abruptly|incomplete|unfinished|on an incomplete)", None, True),
    (r"(?:the answer|my response) needs to be\s+(?:short|brief|concise|plain|warm|under|within|at most|two|one|a (?:short|brief)|in\b)", None, True),
    (r"my previous response (?:was|got|ended|had been) (?:cut off|truncated|incomplete|unfinished|cut short)\b", None, True),
    # voice and style rules copied from her own prompt
    (_NOTE_AUX + r"keep it brief\b", 10, True),
    (_NOTE_AUX + r"keep the tone\b", 10, True),
    (_NOTE_AUX + r"(?:use|using|keep to|keeping to|speak in|stick to|write in)\s+plain words\b", 10, True),
    (r"plain words(?: and short sentences)?\s*(?:[.!,:;]|$)", 6, True),
    (_NOTE_AUX + r"(?:(?:use|write|reply in|answer in|max|at most|only|exactly)\s+)?two short sentences\b", 6, True),
    (_NOTE_AUX + r"(?:(?:keep it|be|stay|make it|use) )?ultra-short\b", 6, True),
    # the persona restatement runs on with commas, so it is the one head the long-clause guard must not touch; "My identity is Astra," is the clause streaming sees
    (r"my identity is astra\s*(?:,\s+(?:an? )?elite british\b|,\s*$|:)", None, False),
    (r"(?:my )?(?:style|persona|voice|identity|role)\s*:\s*(?:an? )?elite british\b", None, False),
)
# the same words are ordinary in her speech, so they count only when the clause is short (a leaked fragment), wherever they sit in it
_NOTE_ANYWHERE = (
    (r"\b(?:never|not) servile\b", 6),
    (r"\belite british (?:\w+ ){0,2}(?:voice|tone|style|register|persona|intellectual|companion|character|manner)\b", 8),
    (r"\bmetacognitive\b|\bnon-corporeal\b|\bpsychological shift\b", 5),
    (r"\btired but settled in disposition\b", 40),            # a stilted phrase of the persona note, never her own idiom
    (r"\bin disposition\b", 6),
)
# exactly as before: only at the start of the reply or clause. "Acknowledge the tiredness." is a note; "it is good to acknowledge them" never starts a clause
_NOTE_FIRST_RX = (re.compile(r"^\W*(?:\d+[.)]\s*)?acknowledge the\b"), re.compile(r"^\s*plan\s*:"))
_NOTE_HEAD_RX = tuple((re.compile(p), cap, guarded) for p, cap, guarded in _NOTE_HEADS)
_NOTE_ANYWHERE_RX = tuple((re.compile(p), cap) for p, cap in _NOTE_ANYWHERE)
_NOTE_SPEECH = re.compile(r"[,;]|\b(?:but|because|when|while|though|although|so|since|unless|until)\b")
_NOTE_SPEECH_WORDS = 7      # a longer clause that argues, explains or lists is her speech; her median sentence is 13 words (a scan of 5 to 12 on 981 natural sentences and 121 notes: 6 and 7 are the lowest false-drop rate, none lost a note)


def _note_clause(clause: str, first: bool = True, context_words: int = 0) -> bool:
    """One clause (no line break) that is shaped like a leaked planning note. `first` is False for a line after the first of a multi-line text; `context_words` is the length of the whole
    text it sits in, which is what the short caps of the plain-word markers count (a short line inside a long passage is not a leaked fragment)."""
    low = str(clause or "").strip().lower().replace("\u2019", "'").replace("\u2018", "'")
    if not low:
        return False
    if re.fullmatch(r"(?:finish_task(?:\(\))?|finish your answer)[.!]?", low):          # exact leaked control clauses (her logs: "Finish_task.")
        return True
    body = low[_NOTE_LEAD.match(low).end():]
    n = len(body.split())
    speech = n > _NOTE_SPEECH_WORDS and _NOTE_SPEECH.search(body) is not None
    if first and not speech and any(rx.match(low) for rx in _NOTE_FIRST_RX):
        return True
    for rx, cap, guarded in _NOTE_HEAD_RX:
        if (cap is None or n <= cap) and not (guarded and speech) and rx.match(body):
            return True
    n_all = max(len(low.split()), context_words)
    return any(n_all <= cap and rx.search(low) for rx, cap in _NOTE_ANYWHERE_RX)


def is_scaffold_text(text: str, preserve_answers: bool = False) -> bool:
    """True when this clause is planning, not speech to him."""
    s = str(text or "").strip()
    if not s:
        return False
    # A clause that STARTS like a leaked note (see _NOTE_HEADS), or any line of a multi-line text that does. Quoted examples and sentences that merely mention these words are speech.
    if any(_note_clause(line, first=(i == 0), context_words=len(s.split())) for i, line in enumerate(s.splitlines())):
        return True
    if not preserve_answers and re.match(r"^\s*\d+\.\s+", s):
        return True
    if not preserve_answers and re.match(r"^\s*\*\*", s):
        return True
    if not preserve_answers and re.fullmatch(r"\d+\.", s):
        return True
    return False


def strip_scaffold(text: str, preserve_answers: bool = False) -> str:
    """Drop leaked budget/planning lines. Those are not speech."""
    out = []
    for line in str(text or "").splitlines():
        if not preserve_answers and re.match(r"^\s*(\d+\.\s+)?\*\*", line):
            continue
        if re.match(r"^\s*\*\s+", line) and is_scaffold_text(line):
            continue
        if re.match(r"^\s*\*\s+format:", line.lower()):
            continue
        out.append(line)
    t = "\n".join(out).strip()
    kept = []
    pending, glued = "", False      # a bare "1." waits to see whether the note it numbers is dropped; if so it goes too (a leaked "1. Acknowledge the greeting." used to leave "1." to be spoken)

    def release():
        nonlocal pending, glued
        if pending:
            if glued and kept:
                kept[-1] += "\n" + pending          # "Here are the steps\n1." as she wrote it
            else:
                kept.append(pending)
        pending, glued = "", False

    pattern = (r'''(?s).+?(?:[.!?]["'\u201d\u2019\)\]]*(?=\s|$)|$)'''
               if preserve_answers else r"[^.!?]+[.!?]?")
    for part in re.findall(pattern, t):
        sent = part.strip()
        if not sent:
            continue
        trailing, was_kept = "", False
        if preserve_answers:
            m = re.fullmatch(r"(?s)(.*\S)\s*\n\s*(\d{1,2}[.)])", sent)          # "... the light\n1.": the number belongs to the line that follows
            if m:
                sent, trailing = m.group(1), m.group(2)
            elif re.fullmatch(r"\d{1,2}[.)]", sent):
                sent, trailing = "", sent
        if sent:
            if preserve_answers and "\n" in sent:
                # an unpunctuated line ahead of a note shares its "sentence" with it: take out the note lines only
                lines = sent.split("\n")
                notes = [_note_clause(ln, first=(i == 0), context_words=len(sent.split())) for i, ln in enumerate(lines)]
                rest = "\n".join(ln for ln, is_note in zip(lines, notes) if not is_note).strip()
                if notes[0]:
                    pending, glued = "", False
                if any(notes) and re.fullmatch(r"\W*\d{1,2}[.)]?\W*", rest):
                    rest = ""
                sent, drop = rest, not rest
            else:
                drop = is_scaffold_text(sent, preserve_answers=preserve_answers)
            if drop:
                pending, glued = "", False
            else:
                release()
                kept.append(sent)
                was_kept = True
        if trailing:
            release()
            pending, glued = trailing, was_kept
    release()
    if preserve_answers and os.environ.get("ASTRA_KEEP_LIST_BREAKS", "1") != "0":
        # a list item that follows a full stop starts its own line, as she wrote it
        # ("...who I am.\n- Curiosity", "...forward.\n2. Asking"); speech splits sentences first
        t = ""
        for piece in kept:
            if t:
                t += "\n" if re.match(r"(?:[-*\u2022]\s|\d{1,2}[.)](?:\s|$))", piece) else " "
            t += piece
        t = t.strip()
    else:
        t = " ".join(kept).strip()
    if not preserve_answers:
        t = re.sub(r"\s+\d+\.\s*$", "", t).rstrip()
    if not t and str(text or "").strip():
        # The whole reply read as scaffold and nothing reached Jasper. Live
        # 2026-09-03 18:02 eleven tokens came out as an empty TEXT OUT and
        # nothing recorded what they were. Now the log does.
        log.info("[SCAFFOLD] the whole reply was dropped as scaffold: "
                 + repr(str(text or "")[:160]))
    return t


def looks_unfinished(text):
    """No full stop, question mark, or exclamation: not done."""
    t = str(text or "").rstrip()
    if not t:
        return False
    return t[-1] not in ".!?"


def asks_for_more(text):
    """True when Jasper is asking her to continue, not start over."""
    t = " ".join(str(text or "").lower().split())
    keys = (
        "is that everything", "is that all", "that all you",
        "go on", "tell me more", "what else", "continue",
        "and then", "more about it", "is that it",
        "carry on", "where you stopped", "pick up", "left off",
        "from where you",
    )
    return any(k in t for k in keys)


def strip_breath_meta(text: str) -> str:
    """The DONE terminator and protocol talk are mine, never speech.
    Live 2026-08-24: the new mouth ended merges with 'DONE.' out loud
    and opened them with 'I apologize for the mistake earlier!'."""
    t = str(text or "")
    t = re.sub(r"(?i)i apologi[sz]e for the (?:mistake|oversight|"
               r"confusion)[^.!?]*[.!?]\s*", "", t)
    t = re.sub(r"(?i)here'?s my revised response:?\s*", "", t)
    t = re.sub(r"(?i)here are the missing words:?\s*", "", t)
    t = re.sub(r"(?i)since i(?:'ve| have) already taken a breath"
               r"[^.!?]*[.!?]\s*", "", t)
    t = re.sub(r"\s*DONE[.!]?\s*$", "", t.strip())
    return t.strip()


def is_done_breath(text):
    t = " ".join(str(text or "").upper().split())
    if not t:
        return True
    if t in ("DONE", "NO", "NOTHING", "STOP", "THAT IS ALL", "THAT'S ALL"):
        return True
    return t.startswith("DONE")


def breath_continue_prompt(spoken, remainder, char_limit):
    """Silent inner prompt. Speech does not speak this."""
    lim = max(24, int(char_limit or 0))
    return (
        "Speech ignores this prompt. You already said:\n"
        f"{str(spoken or '').strip()}\n\n"
        "You had to take a breath. This was cut:\n"
        f"{str(remainder or '').strip()[:lim]}\n\n"
        f"This call: at most {lim} characters. "
        "Write ONLY the next spoken sentences, continuing exactly where "
        "the cut happened -- no preamble, no apology, no mention of "
        "breaths, prompts or revisions. "
        "If you are done, write exactly DONE and nothing else."
    )


def spend(intended, actual_chars):
    """What I meant to spend against what I actually did.

    This is the comparator my limbs have had all along and my mouth never
    did. Overrunning my own intent is not a fault -- it is NEWS, the same way
    a movement that goes further than I meant is news. A body that cannot
    tell those apart cannot learn what its own speech costs.
    """
    if not intended:
        return None
    budget = BREATH_COST.get(str(intended).lower())
    if not budget:
        return None
    spent = max(0, int(actual_chars) // 4)   # rough tokens
    over = spent - budget
    return {
        "intended": str(intended),
        "budget": budget,
        "spent": spent,
        "overran": over > max(40, budget // 4),
        "by": over,
    }


def _retained_line(reg: Registry, call: Dict[str, Any], out: str) -> str:
    """The first line of a retained tool's result, capped, or ''."""
    tool = reg.get(str(call.get("fn") or ""))
    if tool is None or not getattr(tool, "retain", False):
        return ""
    first = next((ln.strip() for ln in str(out or "").splitlines() if ln.strip()), "")
    return first[:200]


def converse(ask: Callable[[str, str], str], reg: Registry, system: str,
             user_text: str, max_rounds: int = 2,
             retained: Optional[List[str]] = None) -> Tuple[str, List[str]]:
    """Ask, let me call, show me the result, ask again. Bounded.

    `ask(system, user)` performs one completion -- passed in so this module
    never owns a client and can be tested without one.

    Returns (final reply, transcript of what actually ran). The transcript is
    the truth about the turn and is what the provenance line is built from --
    never the intention, always the result.
    """
    rounds = max(1, min(int(max_rounds or 1), MAX_ROUNDS_CAP))
    manual = reg.manual()
    sys_prompt = (system + "\n\n" + manual) if manual else system
    convo = user_text
    ran: List[str] = []
    # What I can call, so a bare name(...) line of mine is a call and its
    # bare values find their names in the order the tool declares them.
    names = list(reg.names())
    order = {n: list(((reg.get(n) and reg.get(n).args) or {}).keys()) for n in names}

    for i in range(rounds):
        reply = ask(sys_prompt, convo) or ""
        calls, complaints = parse_calls(reply, names=names, arg_order=order)
        if not calls and not complaints:
            return reply, ran
        if i == rounds - 1:
            # Out of rounds. Take what I have, tell me plainly that the loop
            # ended, and let me answer from what actually came back rather
            # than leaving a dangling call as if it had been answered.
            results = []
            for c in calls:
                out, real = run_call(reg, c)
                results.append(out)
                if real:
                    ran.append(_record(reg, c))
                    if retained is not None:
                        _rl = _retained_line(reg, c, out)
                        if _rl:
                            retained.append(_rl)
            convo = (user_text + "\n\n=== WHAT MY CALLS RETURNED ===\n"
                     + "\n\n".join(results + complaints)
                     + "\n\nThat is the last look I get this turn. Answer now, "
                       "from what is above. Do not write another CALL line.")
            final = ask(sys_prompt, convo) or ""
            return strip_calls(final, names), ran
        results = []
        for c in calls:
            out, real = run_call(reg, c)
            results.append(out)
            if real:
                ran.append(_record(reg, c))
                if retained is not None:
                    _rl = _retained_line(reg, c, out)
                    if _rl:
                        retained.append(_rl)
        convo = (user_text + "\n\n=== WHAT MY CALLS RETURNED ===\n"
                 + "\n\n".join(results + complaints)
                 + "\n\nNow answer, or call again if I genuinely need more.")
    return strip_calls(convo, names), ran


__all__ = ["Tool", "Registry", "parse_calls", "strip_calls", "run_call", "spend",
           "validate", "schemas_on",
           "parse_breath", "breath_manual", "BREATH_COST",
           "clip_with_remainder", "breath_continue_prompt", "is_done_breath",
           "looks_unfinished", "asks_for_more", "strip_scaffold",
           "is_scaffold_text", "converse", "MAX_ROUNDS_CAP"]
