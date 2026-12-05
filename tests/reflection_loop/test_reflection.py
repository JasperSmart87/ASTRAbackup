"""Reflection loop v1 tests (16 Oct 2026). Temp ledger, temp people book, temp
dirs only (see conftest); her live ledger, logs, notes, paper, Discord and
webhook are never touched."""
import ast
import difflib
import hashlib
import importlib
import json
import logging
import os
import sqlite3
import sys
import time
import types

import pytest

B = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE = os.environ.get("ASTRA_TEST_LIVE", r"C:\Astra\ASTRA-main")
STAGED = os.environ.get("ASTRA_TEST_STAGED", os.path.join(B, "staged"))
if not os.path.isdir(STAGED):
    STAGED = LIVE
ORIG = os.path.join(B, "originals")
NEED_ORIG = pytest.mark.skipif(not os.path.isdir(ORIG), reason="originals\\ only in the staging folder")
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
CHANGED = ("timeline.py", "dream.py", "dream_exec.py", "app.py")
NEW = ("reflection.py", "reflect_api.py", "making_api.py", os.path.join("templates", "making.html"))
SW = ("ASTRA_REFLECT_LOOP", "ASTRA_REFLECT_RECALL", "ASTRA_REFLECT_PAGE", "ASTRA_REFLECT_CLAIMS", "ASTRA_MAKING_PAGE")
KOCH_PROJECT = {"title": "The fractal dimensions of the Koch curve and Sierpinski carpet differ significantly "
                         "under the same point sampling conditions", "claim_id": None}


def load_original(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location("orig_" + name, os.path.join(ORIG, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["orig_" + name] = mod
    spec.loader.exec_module(mod)
    return mod


def _tl():
    import timeline
    return timeline


def _rf():
    import reflection
    return reflection


def _fixture():
    with open(os.path.join(FIX, "koch_reflect.json"), encoding="utf-8") as fh:
        return json.load(fh)["moments"]


def _seed(monkeypatch, moments=None):
    """Write the fixture moments into the temp ledger through timeline.write. Returns {old id: new id}."""
    tl = _tl()
    monkeypatch.setenv("ASTRA_TIMELINE_LESSONS", "1")
    ids = {}
    for m in (moments if moments is not None else _fixture()):
        mid = tl.write(m["kind"], m["what"], numbers=m.get("numbers"), claim_id=m.get("claim_id"),
                       project=m.get("project"), run_id=m.get("run_id"), name=m.get("name"),
                       outcome=m.get("outcome"), refs=m.get("refs"), at=m["at"], max_what=1400)
        assert mid, m["id"]
        ids[m["id"]] = mid
    tl._invalidate()
    return ids


def _m(kind, what, at, **kw):
    return dict(kind=kind, what=what, at=at, id="t" + hashlib.sha1((what + str(at)).encode()).hexdigest()[:10], **kw)


def _trial(name, at, why="timed out at 60s. Process killed."):
    return _m("trial", f"TRIAL {name} attempt 1 failed: ERROR: RUN 'paper/experiments/exp_{name}.py' {why}",
              at, name=name, outcome="failure", numbers=["attempt=1"])


def _result(name, at, nums):
    return _m("result", f"EXPERIMENT {name} ran: " + " | ".join(nums), at, name=name, outcome="success", numbers=nums)


def _own_rows(path):
    db = sqlite3.connect(str(path))
    try:
        return [json.loads(d) for (d,) in db.execute(
            "SELECT data FROM events WHERE dedup_key >= 'tl-reflect:' AND dedup_key < 'tl-reflect;' ORDER BY seq")]
    finally:
        db.close()


def _all_rows(path):
    db = sqlite3.connect(str(path))
    try:
        return db.execute("SELECT count(*) FROM events").fetchone()[0]
    finally:
        db.close()


def _architect_prompt(project, block):
    import dream_prompts as dp
    kw = dict(ego="I am Astra.", inquiry_question=project["title"], hypothesis=project["title"],
              open_questions="(none)", paper_block="(paper)", last_action_result="(none)",
              workspace_files="(files)", stagnation_line="", debugging_line="",
              meta_cognitive_block="", coping_block="", relevant_lessons="", history_block="(history)",
              relevant_tools="", user_voice="None", compass_block="")
    return _tl().inject_research(dp.build_architect_prompt(**kw), block)


def _koch_rule(rf):
    rules = [it for it in rf.state(fresh=True)["items"].values()
             if it["topic"] == "koch" and it["type"] == "rule" and it["source"] == "correction"]
    assert len(rules) == 1, [it["text"] for it in rf.state()["items"].values()]
    return rules[0]


def _first_pass(monkeypatch, **kw):
    ids = _seed(monkeypatch)
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    last = max(m["at"] for m in _fixture())
    s = _rf().run_pass("thermal_rest", now=last + 60, external=False, **kw)
    return ids, s, last + 60


# ---------------------------------------------------------------- staging integrity, old behaviour

@NEED_ORIG
def test_staged_sit_on_current_live_files_and_compile():
    want = {}
    for ln in open(os.path.join(ORIG, "SHA256SUMS.txt"), encoding="utf-8-sig").read().splitlines():
        parts = ln.split()
        if len(parts) == 2:
            want[parts[1]] = parts[0].lower()
    for f in CHANGED:
        h = hashlib.sha256(open(os.path.join(ORIG, f), "rb").read()).hexdigest()
        assert want.get(f) == h, f
        assert hashlib.sha256(open(os.path.join(LIVE, f), "rb").read()).hexdigest() == h, f"{f} changed live since staging"
    for f in NEW:
        assert not os.path.exists(os.path.join(LIVE, f)), f"{f} already exists live"
    for f in CHANGED + NEW[:3]:
        compile(open(os.path.join(STAGED, f), encoding="utf-8").read(), f, "exec")


@NEED_ORIG
def test_staged_edits_only_add_switch_guarded_blocks():
    """No original line is removed or altered; every added block names its switch."""
    for f in CHANGED:
        a = open(os.path.join(ORIG, f), encoding="utf-8").read().splitlines()
        b = open(os.path.join(STAGED, f), encoding="utf-8").read().splitlines()
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            assert tag == "insert", (f, tag, a[i1:i2], b[j1:j2])
            block = "\n".join(b[j1:j2])
            assert ("ASTRA_REFLECT" in block or "ASTRA_MAKING" in block or "_rf_done" in block
                    or "_rules_block" in block or "SW_REFLECT" in block), (f, block)


def test_all_switches_off_is_exactly_the_original(monkeypatch, temp_ledger):
    _seed(monkeypatch)
    tl = _tl()
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    before = _all_rows(temp_ledger)
    rf = _rf()
    assert rf.run_pass("thermal_rest", external=False) is None
    assert rf.rest_pass("thermal_rest", temp_c=70.0) is None
    assert rf.rules_block(KOCH_PROJECT) == ""
    assert rf.before_choice("koch_order9", "koch_curve(9)") is None
    assert _all_rows(temp_ledger) == before                        # nothing written
    new = tl.research_block(KOCH_PROJECT)
    if os.path.isdir(ORIG):
        orig = load_original("timeline")
        assert orig.research_block(KOCH_PROJECT) == new
    assert "RULES I KEEP" not in new


def test_rules_never_enter_the_ordinary_timeline(monkeypatch):
    _seed(monkeypatch)
    tl = _tl()
    n0 = len(tl.moments(fresh=True))
    recall0 = tl.research_block(KOCH_PROJECT)
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    last = max(m["at"] for m in _fixture())
    assert _rf().run_pass("thermal_rest", now=last + 60, external=False)["kept"] >= 2
    tl._invalidate()
    assert len(tl.moments(fresh=True)) == n0
    assert tl.research_block(KOCH_PROJECT) == recall0           # RECALL still off: no rules block
    assert not [m for m in tl.moments(fresh=True) if m.get("kind") in ("rule", "rule_event", "reflection")]


# ---------------------------------------------------------------- the proof

def test_PROOF_koch_rule_drafted_checked_promoted_in_prompt_and_before_choice_and_survives_restart(
        monkeypatch, temp_ledger, caplog):
    caplog.set_level(logging.INFO)
    ids, s, now = _first_pass(monkeypatch)
    rf = _rf()
    # one log line for the pass, with every count
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("[REFLECT] pass")]
    assert len(lines) == 1, lines
    for word in ("read ", "surprises", "drafted ", "kept ", "rejected ", "promoted ", "retired ", "model 0/"):
        assert word in lines[0], (word, lines[0])
    # drafted from the timeouts and Wren's 01:31 lesson, linked to their moments
    rule = _koch_rule(rf)
    assert "4^n" in rule["text"] and "order 5 to 6" in rule["text"], rule["text"]
    lesson_id = ids[[m["id"] for m in _fixture() if m["kind"] == "lesson"][0]]
    assert lesson_id in rule["evidence"]
    for old in ("748b43a2-", "92800ada-", "4f49219c-"):
        oid = [k for k in ids if k.startswith(old[:8])][0]
        assert ids[oid] in rule["evidence"]
    assert rule["limit"] == 6 and rule["person"] == "Wren"
    # passed the check (trusted correction), promoted
    assert not rule["weak"] and rule["score"] >= 0.8 and rule["promoted"]
    rel = [it for it in rf.state()["items"].values() if it["type"] == "relationship" and it["topic"] == "koch"][0]
    assert "order 6" in rel["prediction"] and rel["link"]["how"] == "causes" and rel["link"]["routes"] == 3
    # in the research prompt
    monkeypatch.setenv("ASTRA_REFLECT_RECALL", "1")
    block = _tl().research_block(KOCH_PROJECT)
    assert "RULES I KEEP" in block and "order 5" in block and "4^" in block, block
    assert "r:" + rule["item_id"][:8] in block
    prompt = _architect_prompt(KOCH_PROJECT, block)
    assert "RULES I KEEP" in prompt and "order 5 to 6" in prompt
    # and in the before-choice check for a Koch experiment (held once, then it runs)
    holder = types.SimpleNamespace()
    code = "from astra_tools.fractals import koch_curve\npts = koch_curve(9)\nprint(len(pts))"
    hold = rf.before_choice("koch_order9_check", code, holder=holder)
    assert hold and "CHECK BEFORE I RUN" in hold and "r:" + rule["item_id"][:8] in hold and "4^n" in hold
    assert rf.before_choice("koch_order9_check", code, holder=holder) is None
    assert rf.before_choice("koch_small", "pts = koch_curve(5)", holder=holder) is None
    # restart: modules reloaded, every cache gone
    importlib.reload(sys.modules["timeline"])
    importlib.reload(sys.modules["reflection"])
    import reflection as rf2
    rf2._invalidate()
    monkeypatch.setattr(rf2, "ROOT", os.path.dirname(str(temp_ledger)))
    block2 = sys.modules["timeline"].research_block(KOCH_PROJECT)
    assert "order 5" in block2 and "4^" in block2 and "r:" + rule["item_id"][:8] in block2
    hold2 = rf2.before_choice("koch_order9_check", code, holder=types.SimpleNamespace())
    assert hold2 and "4^n" in hold2
    # a second pass right away reads nothing new and keeps nothing twice
    s2 = rf2.run_pass("thermal_rest", now=now + 30, external=False)
    assert s2["read"] == 0 and s2["kept"] == 0


def test_single_weak_source_is_kept_low_and_not_promoted_until_supported(monkeypatch):
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    monkeypatch.setenv("ASTRA_REFLECT_RECALL", "1")
    t0 = time.time() - 3600
    _seed(monkeypatch, [_trial("menger_depth5", t0)])
    rf = _rf()
    s = rf.run_pass("thermal_rest", now=t0 + 60, external=False)
    assert s["kept"] == 1 and s["weak"] == 1 and s["promoted"] == 0
    it = [i for i in rf.state(fresh=True)["items"].values() if i["topic"] == "menger"][0]
    assert it["weak"] and it["score"] == 0.2 and not it["promoted"] and it["status"] == "active"
    assert "menger" not in rf.rules_block({"title": "menger sponge depth"})
    assert rf.before_choice("menger_depth5", "sponge(5)") is None
    # a second supporting moment later: the same item gains support, passes the check, is promoted
    _seed(monkeypatch, [_trial("menger_depth6", t0 + 120)])
    s2 = rf.run_pass("thermal_rest", now=t0 + 180, external=False)
    assert s2["merged"] == 1 and s2["kept"] == 0 and s2["promoted"] == 1
    it = [i for i in rf.state(fresh=True)["items"].values() if i["topic"] == "menger"][0]
    assert it["support"] == 2 and not it["weak"] and it["promoted"] and it["score"] == 0.5
    assert "menger" in rf.rules_block({"title": "menger sponge depth"})


# ---------------------------------------------------------------- scoring, contradiction, retirement

def test_helped_and_broken_counts_and_retire_with_reason_never_delete(monkeypatch, temp_ledger):
    ids, s, now = _first_pass(monkeypatch)
    rf = _rf()
    rule = _koch_rule(rf)
    _seed(monkeypatch, [_result("koch_small", now + 100, ["order=5 points=1024"]),
                        _trial("koch_order_12", now + 200)])
    s2 = rf.run_pass("thermal_rest", now=now + 300, external=False)
    r = rf.state(fresh=True)["items"][rule["item_id"]]
    assert r["helped"] == 2 and r["broken"] == 0 and r["score"] == 0.9, (s2["line"], r["events"])
    rows_before = _all_rows(temp_ledger)
    _seed(monkeypatch, [_result(f"koch_order9_ok{i}", now + 400 + i, ["order=9 points=262144"]) for i in range(3)])
    s3 = rf.run_pass("thermal_rest", now=now + 500, external=False)
    r = rf.state(fresh=True)["items"][rule["item_id"]]
    assert r["broken"] == 3 and r["status"] == "retired" and "broken 3 times, helped 2" in r["retired_reason"]
    assert rule["item_id"] in s3["retired"]
    assert _all_rows(temp_ledger) > rows_before                    # append-only: retired, not deleted
    assert any(it["item_id"] == rule["item_id"] and it["status"] == "retired" for it in rf.view()["items"])
    monkeypatch.setenv("ASTRA_REFLECT_RECALL", "1")
    assert "r:" + rule["item_id"][:8] not in rf.rules_block(KOCH_PROJECT)


def test_a_draft_cannot_silently_contradict_a_kept_rule(monkeypatch):
    ids, s, now = _first_pass(monkeypatch)
    rf = _rf()
    rule = _koch_rule(rf)
    _seed(monkeypatch, [_trial("koch_again", now + 50), _result("koch_big", now + 60, ["order=9 points=262144"])])
    s2 = rf.run_pass("thermal_rest", now=now + 100, external=False)
    koch = {it["item_id"][:8] for it in rf.state(fresh=True)["items"].values()
            if it["topic"] == "koch" and it.get("limit") == 6}
    assert rule["item_id"][:8] in koch
    assert any(r.startswith("contradicts r:") and r[-8:] in koch for r in s2["rejected"]), s2["rejected"]
    assert "contradicts x" in s2["line"]
    assert rf.state(fresh=True)["items"][rule["item_id"]]["status"] == "active"


def test_a_trusted_correction_retires_the_rule_it_contradicts(monkeypatch):
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    t0 = time.time() - 7200
    _seed(monkeypatch, [_trial("sponge_deep_a", t0), _trial("sponge_deep_b", t0 + 10)])
    rf = _rf()
    rf.run_pass("thermal_rest", now=t0 + 60, external=False)
    old = [i for i in rf.state(fresh=True)["items"].values() if i["topic"] == "sponge"][0]
    assert old["source"] == "pattern" and not old["weak"]
    lesson = _m("lesson", "Wren told me: Correction: sponge runs at deep levels work fine now; the old box counter "
                          "was the problem. | I said: Thank you.", t0 + 100, outcome="corrected",
                refs={"speaker": "Wren", "said_as": "Wren", "channel": "chat"})
    _seed(monkeypatch, [lesson])
    s = rf.run_pass("thermal_rest", now=t0 + 200, external=False)
    st = rf.state(fresh=True)["items"]
    assert st[old["item_id"]]["status"] == "retired"
    assert "contradicted by a correction from Wren" in st[old["item_id"]]["retired_reason"]
    new = [i for i in st.values() if i["topic"] == "sponge" and i["status"] == "active"]
    assert new and new[0]["source"] == "correction" and new[0]["predicts"] == "success"
    assert old["item_id"] in s["retired"]


def test_untrusted_correction_is_not_a_correction(monkeypatch):
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    t0 = time.time() - 7200
    lesson = _m("lesson", "Bob told me: Correction: koch_curve is fine at order 12, use order 12. | I said: ok",
                t0, outcome="corrected", refs={"speaker": "Bob", "channel": "discord"})
    _seed(monkeypatch, [_trial("koch_x", t0 - 10), lesson])
    rf = _rf()
    rf.run_pass("thermal_rest", now=t0 + 60, external=False)
    assert not [i for i in rf.state(fresh=True)["items"].values() if i.get("source") == "correction"]


# ---------------------------------------------------------------- rest only, bounded model, thermal

class _Brain:
    def __init__(self, text="I learned that Wren checks my runs and tells me why."):
        self.calls, self.text = [], text

    def query_lm(self, prompt, system="", temp=0.7):
        self.calls.append(prompt)
        return self.text


def _chats(t0):
    return [_m("chat", f'{who} said: "hello Astra, how was the {what}?" -- I answered: "It was good."', t0 + i,
               outcome="chat", refs={"speaker": who, "channel": "chat"})
            for i, (who, what) in enumerate([("Wren", "koch work"), ("Jasper", "painting"), ("Bob", "game")])]


def test_rest_only_and_bounded_model_calls(monkeypatch):
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    t0 = time.time() - 600
    _seed(monkeypatch, _chats(t0))
    rf = _rf()
    th = types.ModuleType("thermal")
    th.read_core_temp = lambda: (70.0, "test")
    monkeypatch.setitem(sys.modules, "thermal", th)
    assert rf.rest_pass("awake", temp_c=60.0, brain=_Brain()) is None          # not while awake
    hot = _Brain()
    s = rf.rest_pass("thermal_rest", temp_c=86.0, brain=hot)                    # resting hot: no model
    assert s and s["model_calls"] == 0 and hot.calls == []
    assert rf.rest_pass("sleep", temp_c=60.0, brain=_Brain()) is None           # too soon after the last pass
    monkeypatch.setenv("ASTRA_REFLECT_EVERY_MIN", "1")
    _seed(monkeypatch, _chats(time.time() - 300))
    monkeypatch.setattr(rf, "last_pass", lambda: None)
    br = _Brain()
    s2 = rf.rest_pass("sleep", temp_c=60.0, brain=br)
    assert s2["model_calls"] == 2 and len(br.calls) == 2 and s2["model_cap"] == 2  # bounded
    assert "What did this person show me" in br.calls[0]
    kept = [i for i in rf.state(fresh=True)["items"].values() if i["experience"] == "conversation"]
    assert kept and all(i["weak"] for i in kept)                                # one model sentence: weak
    th.read_core_temp = lambda: (88.0, "test")                                  # got hot mid-pass
    _seed(monkeypatch, _chats(time.time() - 100))
    br2 = _Brain()
    s3 = rf.rest_pass("sleep", temp_c=60.0, brain=br2)
    assert br2.calls == [] and s3["kept"] == 0


def _func_from(path, name):
    import textwrap
    src = open(path, encoding="utf-8").read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return textwrap.dedent(" " * node.col_offset + ast.get_source_segment(src, node))
    raise AssertionError(name)


@pytest.mark.parametrize("on", ["0", "1"])
def test_thermal_night_runs_one_pass_only_when_switched_on(monkeypatch, on):
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", on)
    clock = [1000.0]
    fake_time = types.SimpleNamespace(time=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
    temps = iter([86.0, 85.0, 84.0, 83.0, 82.0, 81.0, 79.0])
    th = types.ModuleType("thermal")
    th.read_core_temp = lambda: (next(temps), "test")
    th.set_resting = lambda *a, **k: None
    th.note_rest = lambda *a, **k: None
    sl = types.ModuleType("sleep_ledger")
    sl.append_event = lambda *a, **k: None                       # never her live sleep ledger
    calls = []
    fake_rf = types.ModuleType("reflection")
    fake_rf.rest_pass = lambda ctx, **kw: calls.append((ctx, kw.get("temp_c")))
    monkeypatch.setitem(sys.modules, "thermal", th)
    monkeypatch.setitem(sys.modules, "sleep_ledger", sl)
    monkeypatch.setitem(sys.modules, "reflection", fake_rf)
    monkeypatch.setitem(sys.modules, "app", types.SimpleNamespace(last_human_time=0.0, _shutting_down=False))
    ns = {"time": fake_time, "os": os, "sys": sys, "log": logging.getLogger("test.dream")}
    exec(_func_from(os.path.join(STAGED, "dream.py"), "_thermal_night"), ns)
    me = types.SimpleNamespace(brain=object(), _night_knobs=lambda: {"wake_c": 80.0, "plateau_c": 0.4,
                                                                      "plateau_s": 300.0, "max_s": 7200.0,
                                                                      "tick_s": 20.0})
    ns["_thermal_night"](me, 87.0, "test")
    assert calls == ([("thermal_rest", 84.0)] if on == "1" else [])


def test_bedtime_and_experiment_hooks_are_guarded():
    d = open(os.path.join(STAGED, "dream.py"), encoding="utf-8").read()
    i = d.index('_rf_s.rest_pass("sleep"')
    assert d.rfind('if os.environ.get("ASTRA_REFLECT_LOOP", "0").strip() == "1":', 0, i) > d.index('"chosen sleep")')
    x = open(os.path.join(STAGED, "dream_exec.py"), encoding="utf-8").read()
    j = x.index("_rf_x.before_choice(name")
    assert x.rfind('if os.environ.get("ASTRA_REFLECT_RECALL", "0").strip() == "1":', 0, j) > x.index('elif verb == "EXPERIMENT":')
    assert x.index("[TETHER] experiment origin check failed") < j < x.index('claim_target = None\n                _bm_unbound = ""')


# ---------------------------------------------------------------- other experiences, claims, pages

def test_games_paintings_watch_are_read_from_her_stores(monkeypatch, tdir):
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    rf = _rf()
    now = time.time()
    os.makedirs(os.path.join(tdir, "astra_workspace", "games"))
    with open(os.path.join(tdir, "astra_workspace", "games", "moves.jsonl"), "w", encoding="utf-8") as fh:
        fh.write("\n")
        for seed, outcome in (("1", "won"), ("2", "won")):
            for act, out in (("guess red blue", "ok"), ("consider", "considered"), ("guess red green", outcome)):
                fh.write(json.dumps({"game": "mastermind", "seed": seed, "action": act, "outcome": out,
                                     "ts": str(now - 500)}) + "\n")
    pd = os.path.join(tdir, "astra_workspace", "brush", "paintings")
    os.makedirs(pd)
    open(os.path.join(pd, "20261016_011500_Celestial_storms.png"), "wb").write(b"\x89PNG")
    os.utime(os.path.join(pd, "20261016_011500_Celestial_storms.png"), (now - 300, now - 300))
    with open(os.path.join(tdir, "watch_video_entries.jsonl"), "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"video_key": "k", "title": "A talk about fractals", "last_watched": str(now - 400)}) + "\n")
    exps = rf.gather(now - 3600)
    kinds = {e["kind"] for e in exps}
    assert {"game", "painting", "watch"} <= kinds
    s = rf.run_pass("sleep", now=now, model=lambda p: "I meant a storm and it came out calm, and that felt right.",
                    model_calls=1)
    items = rf.state(fresh=True)["items"].values()
    game = [i for i in items if i["experience"] == "game"][0]
    assert "won 2 of 2" in game["text"] and not game["weak"]
    assert s["model_calls"] == 1
    assert [i for i in items if i["experience"] in ("painting", "watch") and i["weak"]]


def test_prediction_goes_on_the_claims_board_only_when_switched_on(monkeypatch, tdir):
    paper_dir = os.path.join(tdir, "paper")
    ids, s, now = _first_pass(monkeypatch, paper_dir=paper_dir)
    assert not os.path.exists(os.path.join(paper_dir, "claims.json"))            # CLAIMS off
    monkeypatch.setenv("ASTRA_REFLECT_CLAIMS", "1")
    rf = _rf()
    rel = [it for it in rf.state(fresh=True)["items"].values() if it.get("prediction")][0]
    assert rf._claim(rel, paper_dir)
    from paper import Paper
    claims = Paper(paper_dir)._data["claims"]
    assert [c for c in claims if c["text"] == rel["prediction"] and c["status"] == "hypothesis"]
    assert rf._claim(rf.state(fresh=True)["items"][rel["item_id"]], paper_dir) is None   # once only
    assert len(Paper(paper_dir)._data["claims"]) == len(claims)


def _flask_app(bp):
    from flask import Flask
    app = Flask(__name__, template_folder=os.path.join(STAGED, "templates"))
    app.register_blueprint(bp)
    return app


def test_rules_page_and_api_read_only_and_switched(monkeypatch):
    _first_pass(monkeypatch)
    import reflect_api
    c = _flask_app(reflect_api.blueprint).test_client()
    assert c.get("/api/rules").status_code == 404                               # PAGE off
    monkeypatch.setenv("ASTRA_REFLECT_PAGE", "1")
    j = c.get("/api/rules").get_json()
    assert j["items"] and j["passes"] and any("4^n" in it["text"] for it in j["items"])
    h = c.get("/rules")
    assert h.status_code == 200 and b"Rules I keep" in h.data and b"order 5 to 6" in h.data
    assert c.post("/api/rules").status_code == 405
    assert c.get("/api/rules", environ_base={"REMOTE_ADDR": "10.0.0.9"}).status_code == 403


def test_making_page_shows_work_in_progress_read_only(monkeypatch, tdir):
    import brush_state as bs
    import making_api
    brush = os.path.join(tdir, "brush")
    os.makedirs(os.path.join(brush, "paintings"))
    json.dump({"open": True, "title": "Celestial storms", "width": 512, "height": 512,
               "strokes": [{"shape": "wash"}, {"shape": "line"}]}, open(os.path.join(brush, "canvas.json"), "w"))
    json.dump({"marks": {"n": 2, "last": {"shape": "line", "colour": "goldenrod"}},
               "attention": {"last_description": "a purple field with one gold line"},
               "goal": {"title": "Celestial storms"}}, open(os.path.join(brush, "canvas_state.json"), "w"))
    open(os.path.join(brush, "canvas.png"), "wb").write(b"\x89PNG")
    open(os.path.join(brush, "paintings", "20261016_011500_Celestial_storms.png"), "wb").write(b"\x89PNG")
    for k, v in (("_STATE", "canvas.json"), ("_PNG", "canvas.png"), ("_SITTING", "sitting.json"),
                 ("_OFFER", "easel_offered.json")):
        monkeypatch.setattr(bs, k, os.path.join(brush, v))
    monkeypatch.setattr(making_api, "BRUSH", brush)
    monkeypatch.setattr(making_api, "PAINTINGS", os.path.join(brush, "paintings"))
    _seed(monkeypatch, [_trial("koch_x", time.time() - 100)])
    c = _flask_app(making_api.blueprint).test_client()
    assert c.get("/api/making").status_code == 404                              # MAKING off
    monkeypatch.setenv("ASTRA_MAKING_PAGE", "1")
    j = c.get("/api/making").get_json()
    assert j["easel"]["open"] and j["easel"]["strokes"] == 2 and "gold line" in j["easel"]["seen"]
    assert j["paintings"][0]["title"] == "Celestial storms"
    assert j["work"] and j["work"][0]["kind"] == "trial"
    assert c.get("/making").status_code == 200
    assert c.get("/api/making/painting/20261016_011500_Celestial_storms.png").status_code == 200
    assert c.get("/api/making/painting/..%2Fcanvas.json").status_code == 404
    assert c.get("/api/making/painting/../canvas.json").status_code == 404


def test_making_page_js_rules():
    """GET only, textContent only, polls only while visible, nothing written."""
    t = open(os.path.join(STAGED, "templates", "making.html"), encoding="utf-8").read()
    assert "innerHTML" not in t and "method:'POST'" not in t and "method: 'POST'" not in t
    assert "visibilityState" in t and "'use strict'" in t and "fetch('/api/making'" in t
    assert "localStorage" not in t and "eval(" not in t
