"""3 Dec 2026 latency fix: skip the model self-check when no line is a body claim; one log line per model call."""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import receipt_self_check as rsc  # noqa: E402
import llm_calllog as cl  # noqa: E402

REVIEW = ("Yes, treat them differently. If REVIEW marks an answer unsupported, I dig for more evidence first. "
          "That keeps me from guessing twice.")
BODY = "I am standing at the middle of the room."


def _live(monkeypatch):
    monkeypatch.setenv("ASTRA_RECEIPT_SELF_CHECK", "1")
    monkeypatch.setenv("ASTRA_SELF_CHECK_BODY_LINES", "1")
    monkeypatch.setattr(rsc, "last_text_in", lambda *a, **k: None)
    monkeypatch.setattr(rsc, "live_carrying", lambda: "")
    monkeypatch.setattr(rsc, "live_place", lambda: "the middle of the room")
    monkeypatch.setattr(rsc, "live_pose", lambda: "standing")
    monkeypatch.setattr(rsc, "detect_endpoint_constraints", lambda *a, **k: "")
    monkeypatch.setattr(rsc, "_default_log", lambda *a: None)


def _marks(n, mark="unsupported"):
    return '{"marks":[%s],"rewrite":"%s"}' % (
        ",".join('{"n":%d,"mark":"%s","why":"x"}' % (i, mark) for i in range(1, n + 1)),
        "I am standing at the middle of the room. I'm not holding anything now.")


class Q:
    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    def __call__(self, *a, **k):
        self.calls += 1
        return self.reply


def test_nonbody_draft_skips_the_model_call(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_SKIP_NONBODY", "1")
    q = Q(_marks(3))
    out, info = rsc.finalise(REVIEW, [], query=q, live_fetch=False)
    assert q.calls == 0
    assert out == REVIEW
    assert info["skipped"] == "no body-claim line"


def test_switch_off_calls_the_model_as_before(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_SKIP_NONBODY", "0")
    q = Q(_marks(3))
    out, _ = rsc.finalise(REVIEW, [], query=q, live_fetch=False)
    assert q.calls == 1
    assert out == REVIEW


def test_same_words_with_and_without_the_skip(monkeypatch):
    _live(monkeypatch)
    drafts = [REVIEW, "Thank you.", "Hello Chrissy, good to hear your voice. Tell me about your day?"]
    for d in drafts:
        for reply in (_marks(2), _marks(2, "supported"), '{"marks":[]}', "not json"):
            monkeypatch.setenv("ASTRA_SELF_CHECK_SKIP_NONBODY", "1")
            on, _ = rsc.finalise(d, [], query=Q(reply), live_fetch=False)
            monkeypatch.setenv("ASTRA_SELF_CHECK_SKIP_NONBODY", "0")
            off, _ = rsc.finalise(d, [], query=Q(reply), live_fetch=False)
            if reply != "not json":      # an unparseable check used to swap her reply; the skip keeps her words
                assert on == off, (d, reply)
            assert on == d


def test_a_body_claim_line_still_gets_the_full_check(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_SKIP_NONBODY", "1")
    q = Q(_marks(2, "supported"))
    rsc.finalise(BODY + " I like it here.", [], query=q, live_fetch=False)
    assert q.calls == 1


def test_skip_needs_body_lines_switch(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_BODY_LINES", "0")
    monkeypatch.setenv("ASTRA_SELF_CHECK_SKIP_NONBODY", "1")
    q = Q(_marks(1, "supported"))
    rsc.finalise(REVIEW, [], query=q, live_fetch=False)
    assert q.calls == 1


class _Comps:
    def create(self, **kw):
        return types.SimpleNamespace(usage=types.SimpleNamespace(prompt_tokens=950, completion_tokens=150))


def _client():
    return types.SimpleNamespace(chat=types.SimpleNamespace(completions=_Comps()))


def test_calllog_line_has_caller_tokens_ms_and_no_text(monkeypatch, tmp_path):
    p = tmp_path / "llm_calls.log"
    monkeypatch.setattr(cl, "_path", lambda: str(p))
    monkeypatch.delenv("ASTRA_LLM_CALLLOG", raising=False)
    c = cl.wrap_client(_client())
    assert cl.wrap_client(c) is c                      # idempotent
    c.chat.completions.create(messages=[{"role": "user", "content": "SECRET WORDS"}])
    line = p.read_text().strip()
    assert "caller=test_latency_selfcheck.test_calllog_line_has_caller_tokens_ms_and_no_text" in line, line
    assert "prompt=950 out=150 ms=" in line
    assert "SECRET" not in line
    assert len(p.read_text().splitlines()) == 1        # wrapped once, logged once


def test_calllog_off_and_never_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(cl, "_path", lambda: str(tmp_path / "no" / "such" / "dir" / "x.log"))
    c = cl.wrap_client(_client())
    r = c.chat.completions.create()                     # unwritable path: the call still returns
    assert r.usage.prompt_tokens == 950
    monkeypatch.setenv("ASTRA_LLM_CALLLOG", "0")
    p = tmp_path / "off.log"
    monkeypatch.setattr(cl, "_path", lambda: str(p))
    c.chat.completions.create()
    assert not p.exists()


def test_calllog_error_is_logged_and_reraised(monkeypatch, tmp_path):
    p = tmp_path / "e.log"
    monkeypatch.setattr(cl, "_path", lambda: str(p))
    monkeypatch.delenv("ASTRA_LLM_CALLLOG", raising=False)
    bad = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(
        create=lambda **k: (_ for _ in ()).throw(RuntimeError("boom")))))
    cl.wrap_client(bad)
    try:
        bad.chat.completions.create()
        assert False
    except RuntimeError:
        pass
    assert "kind=error" in p.read_text()


def test_calllog_cap_truncates(monkeypatch, tmp_path):
    p = tmp_path / "big.log"
    p.write_bytes(b"x" * 100 + b"\n")
    monkeypatch.setattr(cl, "_path", lambda: str(p))
    monkeypatch.setattr(cl, "_CAP", 50)
    cl.record("a.b", 1, 2, __import__("time").perf_counter())
    assert p.stat().st_size < 200
