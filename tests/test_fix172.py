"""fix172 (Wren for Jasper, 30 Nov 2026): each switch off = as before, on = the new behaviour."""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import receipt_self_check as rsc  # noqa: E402
import chat_priority as cp  # noqa: E402
import chat_send_robust as csr  # noqa: E402

FACES = ("I would like to remember the faces of the people I meet. "
         "I'd ask first, and I'd stop if they hesitated.")


def _parsed(draft, marks, rewrite="I lie here on the garden path. My hands hold only air."):
    p = rsc.parse_check('{"marks": %s, "rewrite": "%s"}' % (marks, rewrite), draft)
    assert p["parse_ok"]
    return p


def test_body_lines_off_is_unchanged(monkeypatch):
    monkeypatch.delenv("ASTRA_SELF_CHECK_BODY_LINES", raising=False)
    p = _parsed(FACES, '[{"n":1,"mark":"contradicted","why":"holding nothing"}]')
    assert rsc.scope_to_body_lines(p, FACES, {}, lambda *a: None) is None
    assert p["weak"]


def test_wish_line_is_not_judged_by_body(monkeypatch):
    monkeypatch.setenv("ASTRA_SELF_CHECK_BODY_LINES", "1")
    p = _parsed(FACES, '[{"n":1,"mark":"contradicted","why":"holding nothing"},'
                       '{"n":2,"mark":"unsupported","why":"no one met"}]')
    logs = []
    out = rsc.scope_to_body_lines(p, FACES, {}, lambda k, v: logs.append((k, v)))
    assert out == FACES
    assert not p["weak"]
    assert any(k == "scoped" for k, _ in logs)


def test_only_weak_body_line_is_replaced(monkeypatch):
    monkeypatch.setenv("ASTRA_SELF_CHECK_BODY_LINES", "1")
    monkeypatch.setattr(rsc, "rewrite_from_summary", lambda state, outcomes=None: "My hands are empty.")
    draft = "I am holding the red ball. I would love to remember faces."
    p = _parsed(draft, '[{"n":1,"mark":"contradicted","why":"holding nothing"},'
                       '{"n":2,"mark":"unsupported","why":"no faces seen"}]')
    out = rsc.scope_to_body_lines(p, draft, {}, lambda *a: None)
    assert out == "My hands are empty. I would love to remember faces."


def test_all_body_draft_runs_as_before(monkeypatch):
    monkeypatch.setenv("ASTRA_SELF_CHECK_BODY_LINES", "1")
    draft = "I picked up the ball. I am standing at the desk."
    p = _parsed(draft, '[{"n":1,"mark":"contradicted","why":"no grip"}]')
    assert rsc.scope_to_body_lines(p, draft, {}, lambda *a: None) is None
    assert p["weak"]


def test_finalise_keeps_answer_end_to_end(monkeypatch):
    monkeypatch.setenv("ASTRA_SELF_CHECK_BODY_LINES", "1")
    monkeypatch.setenv("ASTRA_RECEIPT_SELF_CHECK", "1")
    monkeypatch.setattr(rsc, "is_body_row", lambda r: True)
    monkeypatch.setattr(rsc, "last_text_in", lambda *a, **k: None)
    monkeypatch.setattr(rsc, "pack_receipts", lambda rows: "pose: lying; place: garden path; holding: nothing")
    monkeypatch.setattr(rsc, "live_carrying", lambda: "")
    monkeypatch.setattr(rsc, "live_place", lambda: "garden path")
    monkeypatch.setattr(rsc, "live_pose", lambda: "lying")
    monkeypatch.setattr(rsc, "body_state", lambda *a, **k: {})
    monkeypatch.setattr(rsc, "body_state_summary", lambda *a, **k: "I am on the garden path. Now holding: nothing.")
    monkeypatch.setattr(rsc, "lookdown_from_rows", lambda rows: "")
    monkeypatch.setattr(rsc, "gated_candidate", lambda text, *a, **k: text)
    monkeypatch.setattr(rsc, "detect_endpoint_constraints", lambda *a, **k: "")
    raw = ('{"marks":[{"n":1,"mark":"contradicted","why":"holding nothing"}],'
           '"rewrite":"I lie here on the garden path. My hands hold only air."}')
    out, info = rsc.finalise(FACES, [{"x": 1}], query=lambda *a, **k: raw, live_fetch=False)
    assert out == FACES
    monkeypatch.setenv("ASTRA_SELF_CHECK_BODY_LINES", "0")
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "0")   # keep-words (1 Dec) also off = the oldest behaviour
    out2, _ = rsc.finalise(FACES, [{"x": 1}], query=lambda *a, **k: raw, live_fetch=False)
    assert "garden path" in out2          # switch off: the old behaviour (the reword ships)


def test_own_stacks_sees_a_blocked_thread():
    ev = threading.Event()

    def holder_waits_here():
        ev.wait(5)
    t = threading.Thread(target=holder_waits_here, name="solo-holder")
    t.start()
    try:
        time.sleep(0.1)
        st = cp.own_stacks(root=os.path.dirname(os.path.abspath(__file__)))
        assert any("holder_waits_here" in " ".join(rows) for rows in st.values())
    finally:
        ev.set()
        t.join()


def test_lock_wait_dump_only_while_waiting(monkeypatch):
    dumps = []
    monkeypatch.setattr(cp, "_lock_wait_dump", lambda waited: dumps.append(waited))
    monkeypatch.setenv("ASTRA_LOCK_WAIT_STACK", "1")
    monkeypatch.setenv("ASTRA_LOCK_WAIT_STACK_S", "0.3")
    c = cp.arrive()
    time.sleep(0.9)
    cp.admitted(c)
    assert len(dumps) == 1
    time.sleep(0.6)
    dumps.clear()
    c = cp.arrive()
    cp.admitted(c)          # admitted at once: no dump
    time.sleep(0.9)
    assert dumps == []


def test_lock_wait_off_starts_nothing(monkeypatch):
    monkeypatch.delenv("ASTRA_LOCK_WAIT_STACK", raising=False)
    before = {t.name for t in threading.enumerate()}
    c = cp.arrive()
    cp.admitted(c)
    assert "astra-lock-wait-watch" not in ({t.name for t in threading.enumerate()} - before)


def test_seen_before_and_inject():
    csr._seen.clear()
    assert csr.seen_before("abc", now=1000.0) is False
    assert csr.seen_before("abc", now=1001.0) is True
    assert csr.seen_before("abc", now=1000.0 + csr.KEEP_S + 5) is False
    assert csr.seen_before("", now=1.0) is False
    html = "<html><body><p>x</p></body></html>"
    once = csr.inject(html)
    assert once.count('data-astra-send="1"') == 1 and csr.inject(once) == once


def test_flask_dedupe_and_script():
    flask = __import__("pytest").importorskip("flask")
    app = flask.Flask("t172")
    calls = []

    @app.route("/chat", methods=["POST"])
    def chat():
        calls.append(flask.request.get_json(silent=True))
        return flask.jsonify({"status": "success", "response": "hi"})

    @app.route("/")
    def index():
        return "<html><body>chat</body></html>"
    csr._seen.clear()
    csr.install(app)
    c = app.test_client()
    assert c.post("/chat", json={"text": "hello", "client_id": "k1"}).get_json()["response"] == "hi"
    assert c.post("/chat", json={"text": "hello", "client_id": "k1"}).get_json()["duplicate"] is True
    assert c.post("/chat", json={"text": "hello"}).get_json()["response"] == "hi"     # no id: as before
    assert len(calls) == 2
    assert 'astra_chat_send_robust.js' in c.get("/").get_data(as_text=True)
