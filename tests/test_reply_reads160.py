"""Build 81 ASTRA_REPLY_READ_BUDGET: what she read this turn reaches the final reply."""
import os
import sys
import types
from pathlib import Path

import pytest

_TREE = Path(os.environ.get("WR_P80_TREE") or Path(__file__).resolve().parents[1])
if str(_TREE) not in sys.path:
    sys.path.insert(0, str(_TREE))

import memory_agent as ma  # noqa: E402


def read(tool, n, **args):
    return {"success": True, "arguments": {"action": tool, **args},
            "result": {"text": ("lorem ipsum " * (n // 12 + 1))[:n], "path": args.get("path")}}


def other(n):
    return {"success": True, "arguments": {"action": "read_body"}, "result": {"note": "z" * n}}


@pytest.fixture(autouse=True)
def cap_on(monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_RECEIPT_CAP", "1")
    monkeypatch.delenv("ASTRA_REPLY_READ_BUDGET", raising=False)


def text_of(view):
    return view["result"]["text"]


def test_off_is_the_old_cut():
    values = [read("read_document", 6300, path="a", page=1)]
    views = ma._reply_tool_views(values)
    assert len(text_of(views[0])) < 1000


def test_on_page_is_seen_whole(monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_READ_BUDGET", "1")
    one = read("read_document", 6300, path="a", page=1)
    views = ma._reply_tool_views([one])
    assert text_of(views[0]) == one["result"]["text"]


def test_on_budget_is_shared_newest_first(monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_READ_BUDGET", "1")
    values = [read("read_url", 11000, url="u%d" % i) for i in range(4)]
    views = ma._reply_tool_views(values)
    sizes = [len(text_of(v)) for v in views]
    assert sizes[-1] > 5000                      # newest gets the most
    assert sizes[0] >= 1000                      # none is cut to nothing
    assert sum(sizes) < ma.REPLY_READ_CHARS + 4 * 1700
    assert all("trimmed" in text_of(v) or "cut here" in text_of(v) for v in views)


def test_on_keeps_only_newest_reads_and_six_others(monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_READ_BUDGET", "1")
    values = [read("read_url", 500, url="u%d" % i) for i in range(6)] + [other(10) for _ in range(8)]
    picked = ma._reply_pick(values)
    assert sum(1 for r in picked if r["arguments"]["action"] == "read_url") == ma.REPLY_READ_MAX
    assert sum(1 for r in picked if r["arguments"]["action"] == "read_body") == 6
    off = ma._reply_pick(values[:])
    assert len(off) >= 10


def test_off_pick_is_last_six(monkeypatch):
    values = [read("read_url", 500, url="u%d" % i) for i in range(9)]
    assert ma._reply_pick(values) == values[-6:]


def test_other_receipts_keep_the_old_cap(monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_READ_BUDGET", "1")
    views = ma._reply_tool_views([other(9000)])
    assert len(ma._receipt_json(views[0])) <= ma.REPLY_RECEIPT_CHARS


def test_failed_read_is_not_a_read(monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_READ_BUDGET", "1")
    bad = {"success": False, "arguments": {"action": "read_url", "url": "u"}, "result": {"error": "x"}}
    assert not ma._is_read_receipt(bad)


def test_distinct_reads_get_distinct_keys():
    page1 = ma._read_key("read_document", {"action": "read_document", "path": "a", "page": 1}, {})
    page2 = ma._read_key("read_document", {"action": "read_document", "path": "a", "page": 2}, {})
    again = ma._read_key("read_document", {"action": "read_document", "path": "a", "page": 1}, {})
    other_url = ma._read_key("read_url", {"action": "read_url", "url": "u"}, {})
    assert page1 != page2 and page1 == again and other_url != page1


def test_reads_shown_says_whole_or_cut(monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_READ_BUDGET", "1")
    values = [read("read_url", 11000, url="big"), read("read_document", 3000, path="small", page=1)]
    views = ma._reply_tool_views(values)
    shown = {row["source"]: row for row in ma._reads_shown(values, views)}
    assert shown["small"]["whole_text_shown"] is True and shown["small"]["page"] == 1
    assert shown["big"]["whole_text_shown"] is False and shown["big"]["total_chars"] > 7000


def _fake_budget(monkeypatch, limit):
    mod = types.ModuleType("token_account")

    class Over(Exception):
        pass

    mod.TokenBudgetError = Over
    mod.RESERVE_MIN = 1

    def fit(messages, reserve=0):
        if sum(len(m["content"]) for m in messages) > limit:
            raise Over()

    mod.fit_messages = fit
    monkeypatch.setitem(sys.modules, "token_account", mod)


def _evidence():
    results = [read("read_url", 11000, url="u%d" % i) for i in range(3)]
    return {"tool_results": results}


def test_retry_cuts_reads_to_old_cap_before_summaries(monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_READ_BUDGET", "1")
    ev = _evidence()
    ev_json = ma._receipt_json(ev)
    system = "A" * 100 + ev_json
    _fake_budget(monkeypatch, 100 + len(ev_json) // 2)
    out = ma._reply_budget_retry(system, "q", 100, ev, ev_json)
    assert len(out) < len(system)
    assert len(out) > 100 + 3 * 700              # the old per-result cut, not the 300 character summaries


def test_retry_unchanged_with_switch_off(monkeypatch):
    ev = _evidence()
    ev_json = ma._receipt_json(ev)
    system = "A" * 100 + ev_json
    _fake_budget(monkeypatch, 100 + len(ev_json) // 2)
    out = ma._reply_budget_retry(system, "q", 100, ev, ev_json)
    assert len(out) < 100 + 3 * 600              # the 300 character summaries