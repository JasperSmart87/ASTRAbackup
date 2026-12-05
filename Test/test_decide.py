"""ASTRA_DECIDE_SHADOW (Wren, 27 Oct 2026): decide.ask never raises or blocks; the hooks change nothing."""
import json
import os
import sys
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import decide  # noqa: E402


@pytest.fixture
def clean(monkeypatch, tmp_path):
    for k in ("ASTRA_DECIDE_SHADOW", "ASTRA_SLOT_PIN", "ASTRA_DECIDE_OFFER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ASTRA_OWN_MODEL_SERVER", "1")
    monkeypatch.setattr(decide, "LOG_DIR", str(tmp_path / "decide"))
    monkeypatch.setattr(decide, "_sys_tokens", None)
    decide._seen.clear(); decide._values.clear()
    return tmp_path


def _on(monkeypatch):
    monkeypatch.setenv("ASTRA_DECIDE_SHADOW", "1")
    monkeypatch.setenv("ASTRA_SLOT_PIN", "1")


class FakeServer:
    """Stands in for decide._http: /slots, /tokenize (1 token per 4 chars), /v1/chat/completions."""
    def __init__(self, busy=False, py=0.9, sleep=0.0, fail=None):
        self.busy, self.py, self.sleep, self.fail, self.bodies = busy, py, sleep, fail, []

    def __call__(self, url, body=None, timeout=1.0):
        if self.fail:
            raise self.fail
        if url.endswith("/slots"):
            return [{"id": 0, "is_processing": True}, {"id": 1, "is_processing": self.busy}]
        if url.endswith("/tokenize"):
            return {"tokens": [0] * (len(body["content"]) // 4)}
        self.bodies.append(body)
        if self.sleep:
            time.sleep(self.sleep)
        import math
        return {"choices": [{"logprobs": {"content": [{"top_logprobs": [
            {"token": "Yes", "logprob": math.log(self.py)}, {"token": "No", "logprob": math.log(1 - self.py)}]}]}}],
            "timings": {"prompt_n": 12}}


@pytest.mark.parametrize("val", [None, "0", "true", "yes", " 2", "on"])
def test_only_1_turns_it_on(clean, monkeypatch, val):
    monkeypatch.setenv("ASTRA_SLOT_PIN", "1")
    if val is None:
        monkeypatch.delenv("ASTRA_DECIDE_SHADOW", raising=False)
    else:
        monkeypatch.setenv("ASTRA_DECIDE_SHADOW", val)
    assert decide.on() is False


def test_off_returns_none_without_a_call(clean, monkeypatch):
    fake = FakeServer(); monkeypatch.setattr(decide, "_http", fake)
    assert decide.ask("x", "Is it?") is None
    assert decide.shadow("web", "x", "q") is False
    assert fake.bodies == []


def test_pin_off_means_off(clean, monkeypatch):
    monkeypatch.setenv("ASTRA_DECIDE_SHADOW", "1")
    fake = FakeServer(); monkeypatch.setattr(decide, "_http", fake)
    assert decide.ask("x", "Is it?") is None and fake.bodies == []


def test_not_her_server(clean, monkeypatch):
    _on(monkeypatch); monkeypatch.setenv("ASTRA_OWN_MODEL_SERVER", "0")
    assert decide.ask_full("x", "q")["status"] == "not her server"


def test_on_asks_slot_1_one_token(clean, monkeypatch):
    _on(monkeypatch); fake = FakeServer(py=0.8); monkeypatch.setattr(decide, "_http", fake)
    r = decide.ask_full("Mia: hi Astra", "Is this addressed to Astra?")
    assert r["status"] == "ok" and abs(r["p"] - 0.8) < 1e-9
    b = fake.bodies[0]
    assert b["id_slot"] == 1 and b["max_tokens"] == 1 and b["temperature"] == 0 and b["logprobs"] is True
    assert all(isinstance(m["content"], str) for m in b["messages"])     # text only


def test_slot_1_busy_is_none(clean, monkeypatch):
    _on(monkeypatch); fake = FakeServer(busy=True); monkeypatch.setattr(decide, "_http", fake)
    r = decide.ask_full("x", "q")
    assert r["p"] is None and r["status"] == "slot busy" and fake.bodies == []


@pytest.mark.parametrize("exc", [OSError("refused"), TimeoutError("timed out"), ValueError("bad"), KeyError("x")])
def test_never_raises(clean, monkeypatch, exc):
    _on(monkeypatch); monkeypatch.setattr(decide, "_http", FakeServer(fail=exc))
    r = decide.ask_full("x", "q")
    assert r["p"] is None          # /slots failing counts as busy


def test_bad_reply_never_raises(clean, monkeypatch):
    _on(monkeypatch)
    def bad(url, body=None, timeout=1.0):
        if url.endswith("/slots"):
            return [{"id": 1, "is_processing": False}]
        if url.endswith("/tokenize"):
            return {"tokens": [1, 2]}
        return {"choices": []}
    monkeypatch.setattr(decide, "_http", bad)
    assert decide.ask("x", "q") is None


def test_not_yes_no_is_none(clean, monkeypatch):
    _on(monkeypatch)
    def other(url, body=None, timeout=1.0):
        if url.endswith("/slots"):
            return [{"id": 1, "is_processing": False}]
        if url.endswith("/tokenize"):
            return {"tokens": [1]}
        return {"choices": [{"logprobs": {"content": [{"top_logprobs": [{"token": "Maybe", "logprob": -0.01}]}]}}]}
    monkeypatch.setattr(decide, "_http", other)
    assert decide.ask_full("x", "q")["status"] == "not yes/no"


def test_prompt_cap_enforced(clean, monkeypatch):
    _on(monkeypatch); fake = FakeServer(); monkeypatch.setattr(decide, "_http", fake)
    state = "HEAD " + ("word " * 20000) + " TAIL"
    r = decide.ask_full(state, "Is it long?")
    assert r["status"] == "ok"
    sys_t = len(decide.SYS) // 4
    user = fake.bodies[0]["messages"][1]["content"]
    assert len(user) // 4 + sys_t <= decide.MAX_PROMPT_TOKENS - decide.TEMPLATE_MARGIN
    assert user.startswith("Text:\nHEAD") and "TAIL" in user and user.endswith("Question: Is it long?")


def test_timeout_bounds_the_call(clean, monkeypatch):
    _on(monkeypatch); monkeypatch.setattr(decide, "_http", FakeServer())
    t = time.monotonic(); r = decide.ask_full("x", "q", timeout=0.0)
    assert r["p"] is None and time.monotonic() - t < 0.5


def test_shadow_is_fire_and_forget_and_logs(clean, monkeypatch):
    _on(monkeypatch); monkeypatch.setattr(decide, "_http", FakeServer(sleep=0.5))
    t = time.monotonic()
    assert decide.shadow("web", "find the latest papers on sleep", decide.Q_WEB, code=True, key="k1") is True
    assert time.monotonic() - t < 0.05
    assert decide.shadow("web", "find the latest papers on sleep", decide.Q_WEB, code=True, key="k1") is False  # dedupe
    decide._q.join()
    v = decide.peek("k1"); assert v and v["status"] == "ok"
    files = os.listdir(decide.LOG_DIR); assert len(files) == 1
    rec = json.loads(open(os.path.join(decide.LOG_DIR, files[0])).read().splitlines()[0])
    assert rec["kind"] == "web" and rec["code"] is True and rec["p"] is not None
    assert [t.name for t in threading.enumerate()].count("astra-decide-shadow") == 1


def test_full_queue_drops(clean, monkeypatch):
    _on(monkeypatch)
    gate = threading.Event()
    def slow(url, body=None, timeout=1.0):
        gate.wait(5); return FakeServer()(url, body, timeout)
    monkeypatch.setattr(decide, "_http", slow)
    ok = [decide.shadow("t", "s%d" % i, "q") for i in range(decide.QUEUE_MAX + 10)]
    assert ok.count(False) >= 9          # dropped, never waited
    gate.set(); decide._q.join()


# ------------------------------------------------------------ hooks change nothing
TEXTS = ["can you look up the latest research on sleep", "what is the capital of France", "how are you today",
         "paint me a picture of the sea", "open my notebook", "let's play sokoban", "check main.py please",
         "search my memories for Tom", "are you awake?", "fact-check this: https://example.org", ""]


def test_hooks_do_not_change_memory_agent(clean, monkeypatch):
    import memory_agent as ma
    seen = []
    monkeypatch.setattr(decide, "shadow", lambda *a, **k: seen.append(a[0]) or True)
    monkeypatch.setattr(decide, "_http", FakeServer())
    base = [(ma._wants_web_search_rules(t), sorted(ma.requested_tool_names(t)), sorted(ma.requested_tool_names(t, include_body=False))) for t in TEXTS]
    _on(monkeypatch)
    on = [(ma.wants_web_search(t), sorted(ma.requested_tool_names(t)), sorted(ma.requested_tool_names(t, include_body=False))) for t in TEXTS]
    assert base == on
    assert "web" in seen and "tool" in seen


def test_hook_errors_are_swallowed(clean, monkeypatch):
    import memory_agent as ma
    _on(monkeypatch)
    def boom(*a, **k): raise RuntimeError("x")
    monkeypatch.setattr(decide, "shadow_web", boom); monkeypatch.setattr(decide, "shadow_tools", boom)
    assert ma.wants_web_search("search the web for cats") is True
    assert "web_search" in ma.requested_tool_names("search the web for cats")


def test_literature_kept_unchanged(clean, monkeypatch):
    import literature as lit
    papers = [{"title": "Sleep spindles and memory", "abstract": "sleep memory consolidation", "doi": "10.1/a"},
              {"title": "Tax law", "abstract": "nothing", "doi": "10.1/b"},
              {"title": "Memory in sleep", "abstract": "spindles", "doi": "10.1/c"}]
    monkeypatch.setattr(lit, "_openalex", lambda q, n: [dict(p) for p in papers])
    monkeypatch.setattr(lit, "_crossref", lambda q, n: [])
    monkeypatch.setattr(lit, "_europepmc", lambda q, n: [])
    monkeypatch.setattr(lit, "_fill_abstracts", lambda ps: 0)
    monkeypatch.setattr(lit, "_save_cache", lambda *a, **k: None, raising=False)
    got = []
    monkeypatch.setattr(decide, "shadow", lambda *a, **k: got.append(k.get("code")) or True)
    off = lit._search_inner("sleep memory spindles", 5, False, {})
    _on(monkeypatch)
    on = lit._search_inner("sleep memory spindles", 5, False, {})
    assert off == on and len(got) == 3 and got.count(True) == len(on)


def test_receipts_hook_reads_only(clean, monkeypatch):
    _on(monkeypatch)
    rec = []
    monkeypatch.setattr(decide, "shadow", lambda *a, **k: rec.append((a, k)) or True)
    receipts = [{"arguments": {"action": "web_search"}, "success": True, "result": {"results": [1]}},
                {"call": {"name": "paint"}, "success": False, "error": "no canvas"}]
    snap = json.dumps(receipts)
    decide.shadow_receipts("hi", receipts)
    assert json.dumps(receipts) == snap
    assert [k["meta"]["tool"] for a, k in rec] == ["web_search", "paint"]
    assert [k["code"] for a, k in rec] == [True, False]


def _room_fn():
    """app._discord_room_block on its own (app.py is too large to import in a test)."""
    import ast, types, time as _t
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    node = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "_discord_room_block")
    ns = {"os": os, "time": _t}
    exec(compile(ast.Module([node], []), "app.py", "exec"), ns)
    return ns["_discord_room_block"]


def test_room_block_unchanged(clean, monkeypatch):
    import types
    now = time.time()
    rows = [{"id": "1", "ts": now - 60, "author": "Mia", "text": "Tom did you see the match", "channel": "gen"},
            {"id": "2", "ts": now - 30, "author": "Tom", "text": "yes it was great", "channel": "gen"}]
    row = {"id": "3", "ts": now - 5, "author": "Mia", "text": "Astra what do you think?", "channel": "gen", "mentions_me": True}
    ds = types.SimpleNamespace(
        _first_ids=lambda: set(), _author_by_id=lambda: {}, _my_sent_ids=lambda: set(), inbox=lambda: rows + [row],
        in_context=lambda r, c: True, _line=lambda r, n, *a: "%s: %s" % (r["author"], r["text"]),
        own_lines=lambda *a, **k: [], names_in=lambda rs, context=None: [(r["author"], False) for r in rs],
        _person_label=lambda r: r.get("author") or "?")
    monkeypatch.setitem(sys.modules, "discord_state", ds)
    monkeypatch.setitem(sys.modules, "astra_discord", types.SimpleNamespace(defang_override=lambda s: s))
    fn = _room_fn()
    got = []
    monkeypatch.setattr(decide, "shadow", lambda *a, **k: got.append((a, k)) or True)
    off = fn(row, "ctx", "Mia")
    _on(monkeypatch)
    on = fn(row, "ctx", "Mia")
    assert off == on and got
    names = [k["meta"]["name"] for a, k in got]
    assert "Astra" in names and "Tom" in names and "Mia" not in names
    assert all("-> me" not in a[1] for a, k in got)
    assert got[0][1]["meta"]["mentions_me"] is True


def test_label_export_merge(clean, monkeypatch, tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import decide_label as dl
    d = tmp_path / "logs"; d.mkdir()
    monkeypatch.setattr(dl, "LOG_DIR", str(d)); monkeypatch.setattr(dl, "LABELS", str(d / "labels.jsonl"))
    recs = [{"kind": "addr", "key": "a1", "question": "q", "state": "s", "p": 0.9, "meta": {"name": "Astra", "mentions_me": True}},
            {"kind": "addr", "key": "a2", "question": "q", "state": "s", "p": 0.2, "meta": {"name": "Astra", "reply_to_author": "Tom"}},
            {"kind": "receipt", "key": "r1", "question": "q", "state": "s", "p": 0.7, "code": False},
            {"kind": "web", "key": "w1", "question": "q", "state": "s", "p": None}]
    (d / "shadow-20261027.jsonl").write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    out = tmp_path / "l.csv"
    dl.main(["export", "--out", str(out)])
    import csv
    rows = list(csv.DictReader(open(out)))
    assert [r["proxy_label"] for r in rows] == ["1", "0", "0"]
    rows[2]["label"] = "1"
    with open(out, "w", newline="") as fh:
        w = csv.DictWriter(fh, dl.COLS); w.writeheader(); w.writerows(rows)
    dl.main(["merge", str(out), "--use-proxy"])
    lab = {json.loads(l)["key"]: json.loads(l) for l in open(d / "labels.jsonl")}
    assert lab["r1"]["label"] == 1 and lab["r1"]["source"] == "hand" and lab["a2"]["label"] == 0
