"""ASTRA_FIT_SHED_TOOLS (default on, Wren 2026-12-01): when her whole input does not fit, give up tool room first.

Before: odysseus_evidence.query_tools shortened tool annotations, then gave up with _ContextCapacityError, and the
chat got the generic "That did not go through on my side" line. Her records (application evidence) were cut to make
room before any tool was left out.

Now, only when the normal fit fails, or (first round, before any tool call) had to cut her evidence or drop older
history, this tries, in order:
  1. leave out offered tool schemas she is least likely to need this round (never the core body/turn tools and never
     a tool the message names or one already used this turn), largest first, as few as possible;
  2. fold exact repeated paragraphs in the system text (redundancy only; the first copy stays).
Her identity, records and the person's message are never cut here. If nothing fits, the original error is raised.
Off (ASTRA_FIT_SHED_TOOLS=0): exactly the old behaviour.
"""
from __future__ import annotations

import json
import os
import re

CORE_TOOLS = frozenset({'pad', 'read_body', 'finish_task', 'select_tools', 'body_choice', 'look_at_myself',
                        'my_feelings_about', 'probe_myself', 'discord_voice'})
_MIN_PARAGRAPH = 80


def on() -> bool:
    return os.environ.get('ASTRA_FIT_SHED_TOOLS', '1') != '0'


def tool_name(tool) -> str:
    try:
        return str(tool['function']['name'])
    except (KeyError, TypeError):
        return ''


def _size(tool) -> int:
    return len(json.dumps(tool, ensure_ascii=False))


def used_in(history) -> set:
    """Tool names already called in this turn's history: an ongoing task keeps its tools."""
    names = set()
    for message in history or []:
        if isinstance(message, dict):
            for call in message.get('tool_calls') or []:
                try:
                    names.add(str(call['function']['name']))
                except (KeyError, TypeError):
                    pass
    return names


def sheddable(tools, prompt, keep=()) -> list:
    """Names that may be left out this round, largest schema first. Core tools, tools the message names and
    tools already used in this turn stay."""
    text = str(prompt or '')
    keep = set(keep or ())
    out = []
    for tool in tools or []:
        name = tool_name(tool)
        if not name or name in CORE_TOOLS or name in keep:
            continue
        if re.search(r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])', text):
            continue
        out.append((_size(tool), name))
    return [name for _, name in sorted(out, key=lambda item: (-item[0], item[1]))]


def fold_repeats(system: str) -> str:
    """Drop exact repeats of paragraphs (blank-line separated, >= 80 chars). The first copy stays in place."""
    text = str(system or '')
    parts = re.split(r'(\n\s*\n)', text)
    seen = set()
    kept = []
    i = 0
    while i < len(parts):
        chunk = parts[i]
        sep = parts[i + 1] if i + 1 < len(parts) else ''
        key = chunk.strip()
        if len(key) >= _MIN_PARAGRAPH and key in seen:
            i += 2
            continue
        if len(key) >= _MIN_PARAGRAPH:
            seen.add(key)
        kept.append(chunk + sep)
        i += 2
    return ''.join(kept)


def _quality(fitted):
    """Higher is better: no evidence cap and no dropped history first."""
    cap = fitted.get('evidence_char_cap')
    return (0 if fitted.get('dropped_groups') else 1, float('inf') if cap is None else cap)


def improve(fit, tools, system, prompt, fitted=None, error=None, log=None, keep=()):
    """fit(tools, system) -> fitted or raises. Returns (fitted, tools, system, note) or None when nothing better fits.

    fitted/error: the result of the normal path (one of them is set)."""
    if not on():
        return None
    if fitted is not None and fitted.get('evidence_char_cap') is None and not fitted.get('dropped_groups'):
        return None
    order = sheddable(tools, prompt, keep)
    best = None
    best_key = _quality(fitted) if fitted is not None else None
    perfect = (1, float('inf'))

    def attempt(candidate_tools, candidate_system, dropped, folded):
        nonlocal best, best_key
        try:
            result = fit(candidate_tools, candidate_system)
        except Exception as exc:   # only capacity errors are expected; anything else keeps the old path
            if type(exc).__name__ != '_ContextCapacityError':
                raise
            return False
        key = _quality(result)
        if best_key is None or key > best_key:
            best, best_key = (result, candidate_tools, candidate_system, (list(dropped), folded)), key
        return key == perfect

    for k in range(1, len(order) + 1):
        dropped = set(order[:k])
        kept = [t for t in tools if tool_name(t) not in dropped]
        if attempt(kept, system, order[:k], False):
            break
    else:
        folded = fold_repeats(system)
        if folded != system:
            for k in range(0, len(order) + 1):
                dropped = set(order[:k])
                kept = [t for t in tools if tool_name(t) not in dropped]
                if attempt(kept, folded, order[:k], True):
                    break
    if best is None:
        return None
    result, kept_tools, used_system, (dropped, folded) = best
    note = (f'[FIT_SHED] left out tools {dropped or "none"}'
            + (' and folded repeated paragraphs' if folded else '')
            + f'; evidence cap {(fitted or {}).get("evidence_char_cap", "n/a") if fitted else "failed"} -> '
              f'{result.get("evidence_char_cap")}, dropped history {result.get("dropped_groups")}, '
              f'input ~{result.get("estimated_input_tokens")} of budget {result.get("budget")}')
    if log:
        try:
            log(note)
        except Exception:
            pass
    return result, kept_tools, used_system, note


# ---------------------------------------------------------------------------------------------------------------
# ASTRA_FIT_MEASURED (default on, needs ASTRA_FIT_SHED_TOOLS on): count with her own model's tokenizer before
# anything is cut. The fitters estimate 3 characters per token; her prose measures about 4.3 (19:5x, 1 Dec), so
# long English input was refused or cut while about a quarter of the real window stood empty. When the estimate
# says "does not fit", the uncut input is tokenized once by her own llama-server (/tokenize); if the real count
# plus the answer room and a safety margin fits the server's context, it goes out whole, with every tool.
# No tokenizer (another server, error, timeout): this step is skipped and the steps above run as before.
# ---------------------------------------------------------------------------------------------------------------
MEASURE_MARGIN = 256          # template/tool rendering and rounding headroom, in real tokens
MEASURE_FACTOR = 1.03


def measured_on() -> bool:
    return on() and os.environ.get('ASTRA_FIT_MEASURED', '1') != '0'


def _root(llm):
    try:
        url = str(llm.cfg.llm.base_url)
    except AttributeError:
        return ''
    try:
        import model_server
        if not model_server.owns(url):
            return ''
    except Exception:
        return ''
    url = url.rstrip('/')
    return url[:-3] if url.endswith('/v1') else url


def real_context(working: int) -> int:
    try:
        import model_server
        n = int(model_server.loaded_ctx()[0] or 0)
    except Exception:
        n = 0
    return min(n, int(working)) if n > 0 else int(working)


def count_tokens(llm, text: str, timeout: float = 5.0):
    """Real token count from her own llama-server, or None."""
    root = _root(llm)
    if not root:
        return None
    try:
        import urllib.request
        req = urllib.request.Request(root + '/tokenize', data=json.dumps({'content': text}).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return len(json.loads(response.read().decode('utf-8', 'replace')).get('tokens') or [])
    except Exception:
        return None


def _wire_text(fitted, tools) -> tuple:
    messages = [{'role': 'system', 'content': fitted['system']}] + list(fitted['history'] or [])
    parts = []
    for m in messages:
        parts.append(str(m.get('role') or ''))
        parts.append(str(m.get('content') or ''))
        if m.get('tool_calls'):
            parts.append(json.dumps(m['tool_calls'], ensure_ascii=False))
    parts.append(json.dumps(tools or [], ensure_ascii=False))
    return '\n'.join(parts), messages


def measured(fit_wide, tools, llm, want, working, prompt, keep=(), allow_shed=True, counter=None, log=None):
    """fit_wide(tools) -> uncut fitted. Returns (fitted, tools, estimate_window, note) or None.

    estimate_window: the window, in the fitters' own estimate units, that holds this exact uncut input; the
    downstream fitter uses it (token_account.measured_working) so it does not cut what was measured to fit."""
    if not measured_on():
        return None
    counter = counter or (lambda text: count_tokens(llm, text))
    limit = real_context(working) - max(int(want), 192) - MEASURE_MARGIN
    order = sheddable(tools, prompt, keep) if allow_shed else []
    for k in range(0, len(order) + 1):
        dropped = set(order[:k])
        kept = [t for t in tools if tool_name(t) not in dropped]
        try:
            fitted = fit_wide(kept)
        except Exception as exc:
            if type(exc).__name__ != '_ContextCapacityError':
                raise
            return None
        if fitted.get('evidence_char_cap') is not None or fitted.get('dropped_groups'):
            return None   # an explicit input budget still cuts: leave it to the estimate path
        text, messages = _wire_text(fitted, kept)
        real = counter(text)
        if real is None:
            return None
        real_total = int(real * MEASURE_FACTOR) + 8 * len(messages)
        if real_total <= limit:
            import token_account
            est = token_account.estimate_messages(messages) + token_account.estimate(json.dumps(kept))
            window = est + 320 + max(int(want), 512) + 64
            note = (f'[FIT_MEASURED] whole input sent: real ~{real_total} tokens of {limit} usable '
                    f'(estimate said ~{est}); tools left out {order[:k] or "none"}')
            if log:
                try:
                    log(note)
                except Exception:
                    pass
            return fitted, kept, window, note
    return None
